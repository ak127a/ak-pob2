#!/usr/bin/env python3
"""PoB2 Coach — local web UI backend.

Serves a small single-page app for:
- selecting/refreshing a Path of Exile 2 character via the `pob2` CLI
- selecting/importing build guides
- chatting with an OpenCode agent (guide + live character context)
- local voice: Whisper via `voxtype` for STT, Piper for TTS
"""

from __future__ import annotations

import html
import html.parser
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = PROJECT_DIR / "coach" / "static"
GUIDES_DIR = PROJECT_DIR / "guides"
CONTEXT_DIR = PROJECT_DIR / "context"
SNAPSHOT_DIR = PROJECT_DIR / "snapshots"
VOICES_DIR = PROJECT_DIR / "voices"
STATE_DIR = Path(os.environ.get("AK_POB2_STATE_DIR", Path.home() / ".local/state/pob2"))
UI_STATE_FILE = STATE_DIR / "ui_state.json"
CHAT_HISTORY_FILE = STATE_DIR / "chat_history.json"
CHAR_CACHE_FILE = STATE_DIR / "characters_cache.json"
POB2_CONFIG_FILE = STATE_DIR / "config.json"
STATE_LOCK = threading.Lock()
_MODELS_CACHE: dict[str, Any] = {"ts": 0.0, "models": []}

BIN_POB2 = PROJECT_DIR / "bin" / "pob2"
PIPER_BIN = PROJECT_DIR / ".venv" / "bin" / "piper"
PIPER_MODEL = VOICES_DIR / "en_US-lessac-medium.onnx"
OPENCODE_BIN = os.environ.get("OPENCODE_BIN") or shutil.which("opencode") or "opencode"
VOXTYPE_BIN = os.environ.get("VOXTYPE_BIN") or shutil.which("voxtype") or "voxtype"
FFMPEG_BIN = os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg") or "ffmpeg"

HOST = os.environ.get("POB2_COACH_HOST", "127.0.0.1")
PORT = int(os.environ.get("POB2_COACH_PORT", "49700"))
DEFAULT_GUIDE = "ice-shot-deadeye-leveling"
CHAT_STALE_SECONDS = 90


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def safe_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_") or "character"


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:80] or "guide"


def load_ui_state() -> dict[str, Any]:
    with STATE_LOCK:
        return read_json(UI_STATE_FILE, {}) or {}


def save_ui_state(state: dict[str, Any]) -> None:
    with STATE_LOCK:
        write_json(UI_STATE_FILE, state)


def load_chat_history() -> list[dict[str, Any]]:
    with STATE_LOCK:
        data = read_json(CHAT_HISTORY_FILE, [])
        return data if isinstance(data, list) else []


def append_chat_messages(new_msgs: list[dict[str, Any]]) -> None:
    with STATE_LOCK:
        data = read_json(CHAT_HISTORY_FILE, [])
        if not isinstance(data, list):
            data = []
        data.extend(new_msgs)
        if len(data) > 120:
            data = data[-120:]
        write_json(CHAT_HISTORY_FILE, data)


def clear_chat_history() -> None:
    with STATE_LOCK:
        write_json(CHAT_HISTORY_FILE, [])


def update_character_cache_entry(character: dict[str, Any]) -> None:
    name = str(character.get("name") or "")
    if not name:
        return
    with STATE_LOCK:
        cache = read_json(CHAR_CACHE_FILE, {}) or {}
        chars = cache.get("characters")
        if not isinstance(chars, list):
            return
        updated = False
        for c in chars:
            if str(c.get("name", "")).casefold() == name.casefold():
                for field in ("class", "level", "league", "experience"):
                    if field in character:
                        c[field] = character[field]
                updated = True
                break
        if updated:
            write_json(CHAR_CACHE_FILE, cache)


def run_cmd(args: list[str], *, timeout: int = 45, input_text: str | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        input=input_text.encode("utf-8") if input_text is not None else None,
        capture_output=True,
        timeout=timeout,
        cwd=str(cwd) if cwd else None,
    )


def list_opencode_models(force: bool = False) -> list[str]:
    now = time.time()
    if not force and _MODELS_CACHE["models"] and now - float(_MODELS_CACHE["ts"]) < 60:
        return list(_MODELS_CACHE["models"])
    try:
        proc = run_cmd([OPENCODE_BIN, "models"], timeout=15)
        if proc.returncode != 0:
            return list(_MODELS_CACHE["models"])
        models: list[str] = []
        seen: set[str] = set()
        for raw in proc.stdout.decode("utf-8", "replace").splitlines():
            line = re.sub(r"\x1b\[[0-9;]*m", "", raw).strip()
            if not line or "/" not in line or " " in line:
                continue
            if line not in seen:
                seen.add(line)
                models.append(line)
        _MODELS_CACHE["ts"] = now
        _MODELS_CACHE["models"] = models
        return list(models)
    except Exception:
        return list(_MODELS_CACHE["models"])


def refresh_characters(force: bool = False) -> tuple[list[dict[str, Any]], str | None]:
    cache = read_json(CHAR_CACHE_FILE, {}) or {}
    now = time.time()
    if not force and cache.get("characters") and now - float(cache.get("timestamp", 0)) < 600:
        return cache["characters"], None
    try:
        proc = run_cmd([str(BIN_POB2), "characters", "--json"], timeout=30)
        if proc.returncode != 0:
            err = (proc.stderr.decode("utf-8", "replace") or proc.stdout.decode("utf-8", "replace")).strip()
            raise RuntimeError(err)
        chars = json.loads(proc.stdout.decode("utf-8"))
        write_json(CHAR_CACHE_FILE, {"timestamp": now, "characters": chars})
        return chars, None
    except Exception as exc:
        msg = str(exc)
        if cache.get("characters"):
            short = "GGG rate limited; showing cached character list." if "429" in msg or "Rate limited" in msg else f"Character list refresh failed; showing cached list. ({msg[:160]})"
            return cache["characters"], short
        raise RuntimeError(msg)


def load_snapshot(name: str) -> dict[str, Any] | None:
    safe = safe_filename(name)
    for candidate in (SNAPSHOT_DIR / f"latest-{safe}.json", SNAPSHOT_DIR / "latest.json"):
        data = read_json(candidate)
        if data and isinstance(data.get("character"), dict) and str(data["character"].get("name", "")).casefold() == name.casefold():
            return data
    return None


def snapshot_summary_path(name: str) -> Path | None:
    safe = safe_filename(name)
    for candidate in (SNAPSHOT_DIR / f"latest-{safe}.md", SNAPSHOT_DIR / "latest.md"):
        if candidate.exists():
            return candidate
    return None


def parse_spirit_reserved(character: dict[str, Any]) -> int:
    total = 0
    for skill in character.get("skills") or []:
        for prop in skill.get("properties") or []:
            if isinstance(prop, dict) and prop.get("name") == "Reservation":
                vals = prop.get("values") or []
                text = " ".join(" ".join(str(x) for x in v) if isinstance(v, list) else str(v) for v in vals)
                if "spirit" in text.lower():
                    m = re.search(r"\d+", text)
                    if m:
                        total += int(m.group(0))
    return total


def summarize_snapshot(payload: dict[str, Any], name: str) -> dict[str, Any]:
    ch = payload.get("character") or {}
    summary_path = snapshot_summary_path(name)
    summary_md = summary_path.read_text(encoding="utf-8") if summary_path and summary_path.exists() else ""
    safe = safe_filename(name)
    json_path = SNAPSHOT_DIR / f"latest-{safe}.json"
    age = int(time.time() - json_path.stat().st_mtime) if json_path.exists() else None
    return {
        "name": ch.get("name"),
        "class": ch.get("class"),
        "level": ch.get("level"),
        "league": ch.get("league"),
        "realm": ch.get("realm"),
        "pulled_at": payload.get("pulled_at"),
        "age_seconds": age,
        "spirit_reserved": parse_spirit_reserved(ch),
        "summary_markdown": summary_md,
        "snapshot_json": str(json_path),
    }


def refresh_character(name: str) -> dict[str, Any]:
    """Refresh one character, falling back to cached snapshot on rate limits."""
    try:
        proc = run_cmd([str(BIN_POB2), "pull", name, "--json"], timeout=45)
        if proc.returncode == 0:
            payload = load_snapshot(name)
            if payload:
                if isinstance(payload.get("character"), dict):
                    update_character_cache_entry(payload["character"])
                return {"refreshed": True, "warning": None, "snapshot": summarize_snapshot(payload, name)}
        err = (proc.stderr.decode("utf-8", "replace") or proc.stdout.decode("utf-8", "replace")).strip()
        raise RuntimeError(err)
    except Exception as exc:
        msg = str(exc)
        payload = load_snapshot(name)
        if payload:
            warning = "GGG API rate limited — showing cached snapshot." if "429" in msg or "Rate limited" in msg else f"Refresh failed; showing cached snapshot. ({msg[:160]})"
            return {"refreshed": False, "warning": warning, "snapshot": summarize_snapshot(payload, name)}
        raise RuntimeError(msg)


def list_guides() -> list[dict[str, Any]]:
    GUIDES_DIR.mkdir(parents=True, exist_ok=True)
    guides: list[dict[str, Any]] = []
    seen: set[str] = set()
    for meta_path in sorted(GUIDES_DIR.glob("*.json")):
        meta = read_json(meta_path)
        if not isinstance(meta, dict):
            continue
        slug = meta.get("slug") or meta_path.stem
        md_path = GUIDES_DIR / f"{slug}.md"
        if not md_path.exists():
            continue
        meta["slug"] = slug
        meta.setdefault("title", slug)
        meta["chars"] = md_path.stat().st_size
        guides.append(meta)
        seen.add(slug)
    for md_path in sorted(GUIDES_DIR.glob("*.md")):
        slug = md_path.stem
        if slug in seen:
            continue
        text = md_path.read_text(encoding="utf-8", errors="replace")
        title = slug
        for line in text.splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
                break
        guides.append({"slug": slug, "title": title, "source_url": "", "imported_at": None, "chars": len(text)})
    return guides


class TextExtractor(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip_depth = 0
        self.block_tags = {"p", "div", "section", "article", "li", "h1", "h2", "h3", "h4", "h5", "br", "tr"}

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in {"script", "style", "noscript", "svg"}:
            self.skip_depth += 1
        elif tag in {"h1", "h2", "h3"}:
            prefix = "#" * int(tag[1])
            self.parts.append(f"\n\n{prefix} ")
        elif tag in self.block_tags:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "svg"} and self.skip_depth:
            self.skip_depth -= 1
        elif tag in self.block_tags:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip_depth == 0:
            self.parts.append(data)


def fetch_url_text(url: str) -> tuple[str, str | None]:
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,text/plain,*/*",
    })
    with urllib.request.urlopen(req, timeout=25) as resp:
        ctype = resp.headers.get("content-type", "")
        body = resp.read(5_000_000).decode("utf-8", "replace")
    if "html" in ctype.lower() or "<html" in body[:1000].lower():
        title = None
        m = re.search(r"<title[^>]*>(.*?)</title>", body, re.I | re.S)
        if m:
            title = html.unescape(re.sub(r"\s+", " ", m.group(1))).strip()
        parser = TextExtractor()
        parser.feed(body)
        text = "".join(parser.parts)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text).strip()
        return text, title
    return body.strip(), None


def import_guide(payload: dict[str, Any]) -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    source_url = str(payload.get("source_url") or "").strip()
    text = str(payload.get("text") or "").strip()
    if not text and source_url:
        try:
            text, fetched_title = fetch_url_text(source_url)
            if not title:
                title = fetched_title or source_url
        except Exception as exc:
            raise RuntimeError(
                f"Could not fetch URL directly ({exc}). If the site uses Cloudflare (e.g. Mobalytics), paste/upload the guide text instead."
            )
    if not text:
        raise RuntimeError("Provide a guide URL or paste/upload guide text.")
    if not title:
        for line in text.splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
                break
    if not title:
        title = source_url or "Imported Guide"
    base_slug = slugify(title)
    slug = base_slug
    n = 2
    while (GUIDES_DIR / f"{slug}.md").exists():
        slug = f"{base_slug}-{n}"
        n += 1
    content = text
    if not content.lstrip().startswith("#"):
        content = f"# {title}\n\n{content}"
    if source_url and source_url not in content[:600]:
        content = f"{content}\n\n---\nSource: {source_url}\n"
    md_path = GUIDES_DIR / f"{slug}.md"
    md_path.write_text(content, encoding="utf-8")
    meta = {
        "slug": slug,
        "title": title,
        "source_url": source_url,
        "imported_at": now_iso(),
        "chars": len(content),
        "preloaded": False,
    }
    write_json(GUIDES_DIR / f"{slug}.json", meta)
    return meta


def guide_info(slug: str) -> dict[str, Any] | None:
    for g in list_guides():
        if g["slug"] == slug:
            return g
    return None


def delete_guide(slug: str) -> None:
    guides = list_guides()
    if len(guides) <= 1:
        raise RuntimeError("Cannot delete the last remaining build guide.")
    target = guide_info(slug)
    if not target:
        raise RuntimeError("Guide not found.")
    md_path = GUIDES_DIR / f"{slug}.md"
    json_path = GUIDES_DIR / f"{slug}.json"
    if md_path.exists():
        md_path.unlink()
    if json_path.exists():
        json_path.unlink()


def sync_context_best_effort(state: dict[str, Any]) -> None:
    try:
        write_context_files(state)
    except Exception:
        pass


def write_context_files(state: dict[str, Any]) -> None:
    CONTEXT_DIR.mkdir(parents=True, exist_ok=True)
    char_name = state.get("character")
    guide_slug = state.get("guide")
    if not char_name:
        raise RuntimeError("No character selected.")
    if not guide_slug:
        raise RuntimeError("No build guide selected.")
    payload = load_snapshot(str(char_name))
    if not payload:
        raise RuntimeError(f"No snapshot for {char_name}. Refresh the character first.")
    sn = summarize_snapshot(payload, str(char_name))
    header = (
        f"# Selected Character: {sn['name']}\n\n"
        f"- Snapshot pulled: {sn['pulled_at']}\n"
        f"- Class: {sn['class']}\n"
        f"- Level: {sn['level']}\n"
        f"- League: {sn['league']}\n"
        f"- Spirit reserved (skills): {sn['spirit_reserved']}\n\n"
        "---\n\n"
    )
    (CONTEXT_DIR / "selected-character.md").write_text(header + (sn["summary_markdown"] or json.dumps(payload, indent=2)), encoding="utf-8")
    guide_md = GUIDES_DIR / f"{guide_slug}.md"
    if not guide_md.exists():
        raise RuntimeError(f"Guide file missing: {guide_slug}")
    guide_meta = guide_info(str(guide_slug)) or {}
    guide_header = (
        f"# Selected Build Guide\n\n"
        f"- Title: {guide_meta.get('title', guide_slug)}\n"
        f"- Source: {guide_meta.get('source_url', '')}\n"
        f"- Slug: {guide_slug}\n\n"
        "---\n\n"
    )
    (CONTEXT_DIR / "selected-guide.md").write_text(guide_header + guide_md.read_text(encoding="utf-8"), encoding="utf-8")


def app_state(warnings: list[str] | None = None) -> dict[str, Any]:
    state = load_ui_state()
    warnings = list(warnings or [])
    chars, char_warn = refresh_characters(force=False)
    if char_warn:
        warnings.append(char_warn)
    guides = list_guides()
    if not guides:
        raise RuntimeError("No guides found in guides/.")
    if not state.get("guide") or not any(g["slug"] == state["guide"] for g in guides):
        state["guide"] = DEFAULT_GUIDE if any(g["slug"] == DEFAULT_GUIDE for g in guides) else guides[0]["slug"]
    if not state.get("character"):
        cfg = read_json(POB2_CONFIG_FILE, {}) or {}
        default = cfg.get("character") or cfg.get("last_character")
        names = {str(c.get("name", "")).casefold() for c in chars}
        if default and str(default).casefold() in names:
            state["character"] = default
        elif chars:
            state["character"] = max(chars, key=lambda c: (int(c.get("level") or 0), str(c.get("name") or ""))).get("name")
    save_ui_state(state)
    snapshot = None
    snap_warn = None
    if state.get("character"):
        payload = load_snapshot(str(state["character"]))
        if payload:
            snapshot = summarize_snapshot(payload, str(state["character"]))
        else:
            try:
                res = refresh_character(str(state["character"]))
                snapshot = res["snapshot"]
                if res.get("warning"):
                    warnings.append(res["warning"])
            except Exception as exc:
                snap_warn = str(exc)
                warnings.append(f"Could not load character snapshot: {exc}")
    if snapshot and state.get("guide"):
        sync_context_best_effort(state)
    selected_guide = guide_info(str(state.get("guide"))) if state.get("guide") else None
    models = list_opencode_models(force=False)
    selected_model = str(state.get("model") or "")
    return {
        "characters": sorted(chars, key=lambda c: (-int(c.get("level") or 0), str(c.get("name") or ""))),
        "selected_character": state.get("character"),
        "snapshot": snapshot,
        "characters_warning": char_warn or snap_warn,
        "guides": sorted(guides, key=lambda g: (0 if g.get("preloaded") else 1, -int(g.get("chars") or 0))),
        "selected_guide": selected_guide,
        "selected_guide_slug": state.get("guide"),
        "models": models,
        "selected_model": selected_model,
        "chat_session_id": state.get("session_id"),
        "messages": load_chat_history(),
        "warnings": warnings,
        "voice": {"stt": "voxtype (whisper base.en)", "tts": "piper en_US-lessac-medium"},
    }


def clean_for_tts(text: str) -> str:
    out = text
    out = re.sub(r"```.*?```", " ", out, flags=re.S)
    out = re.sub(r"`([^`]*)`", r"\1", out)
    out = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", out)
    out = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", out)
    out = re.sub(r"https?://\S+", " ", out)
    out = re.sub(r"^\s{0,3}#{1,6}\s*", "", out, flags=re.M)
    out = re.sub(r"^\s*[-*+]\s+", "", out, flags=re.M)
    out = re.sub(r"^\s*\d+\.\s+", "", out, flags=re.M)
    out = re.sub(r"[*_~|>#]+", " ", out)
    out = re.sub(r"\s+", " ", out).strip()
    if len(out) > 4000:
        cut = out[:4000]
        idx = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        out = cut[: idx + 1] if idx > 1500 else cut + "..."
    return out


def transcribe_blob(raw: bytes, content_type: str) -> str:
    if not raw:
        raise RuntimeError("No audio received.")
    ext = ".webm"
    ctype = (content_type or "").lower()
    if "wav" in ctype:
        ext = ".wav"
    elif "ogg" in ctype:
        ext = ".ogg"
    elif "mp4" in ctype or "m4a" in ctype:
        ext = ".m4a"
    tmpdir = Path(tempfile.mkdtemp(prefix="pob2-audio-"))
    try:
        inp = tmpdir / f"input{ext}"
        inp.write_bytes(raw)
        wav = tmpdir / "audio.wav"
        ff = run_cmd([FFMPEG_BIN, "-y", "-loglevel", "error", "-i", str(inp), "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(wav)], timeout=30)
        if ff.returncode != 0 or not wav.exists():
            raise RuntimeError("Audio conversion failed: " + ff.stderr.decode("utf-8", "replace")[:300])
        vox = run_cmd([VOXTYPE_BIN, "-q", "transcribe", str(wav)], timeout=90)
        if vox.returncode != 0:
            raise RuntimeError("Transcription failed: " + vox.stderr.decode("utf-8", "replace")[:300])
        lines = []
        for line in vox.stdout.decode("utf-8", "replace").splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith(("Loading audio file:", "Audio format:", "Resampling from", "Processing ")):
                continue
            if s.startswith("Transcription completed"):
                continue
            # strip ANSI just in case
            s = re.sub(r"\x1b\[[0-9;]*m", "", s)
            if s.startswith(("202", "INFO", "WARN", "ERROR")):
                continue
            lines.append(s)
        return " ".join(lines).strip()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


DEFAULT_TTS_SPEED = float(os.environ.get("POB2_TTS_SPEED", "1.25"))


def synthesize_tts(text: str, speed: float | None = None) -> bytes:
    clean = clean_for_tts(text)
    if not clean:
        raise RuntimeError("Nothing to speak.")
    if not PIPER_BIN.exists() or not PIPER_MODEL.exists():
        raise RuntimeError("Piper TTS is not installed.")
    spd = DEFAULT_TTS_SPEED if speed is None else float(speed)
    spd = max(0.75, min(1.8, spd))
    length_scale = 1.0 / spd
    sentence_silence = max(0.06, round(0.16 / spd, 3))
    proc = subprocess.run(
        [
            str(PIPER_BIN),
            "-m", str(PIPER_MODEL),
            "--length-scale", f"{length_scale:.3f}",
            "--sentence-silence", f"{sentence_silence:.3f}",
            "-f", "-",
        ],
        input=(clean + "\n").encode("utf-8"),
        capture_output=True,
        timeout=60,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError("Piper failed: " + proc.stderr.decode("utf-8", "replace")[:300])
    return proc.stdout


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("[pob2-coach] " + fmt % args + "\n")

    def send_json(self, obj: Any, status: int = 200) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self.send_json({"error": "Not found"}, 404)
            return
        data = path.read_bytes()
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def read_body(self) -> bytes:
        self._body_read = True
        length = int(self.headers.get("Content-Length") or 0)
        if length > 30_000_000:
            self.close_connection = True
            raise RuntimeError("Request body too large.")
        return self.rfile.read(length) if length else b""

    def drain_unread_body(self) -> None:
        if getattr(self, "_body_read", False):
            return
        self._body_read = True
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if 0 < length <= 1_048_576:
                self.rfile.read(length)
            elif length > 1_048_576:
                self.close_connection = True
        except Exception:
            self.close_connection = True

    def read_json_body(self) -> dict[str, Any]:
        raw = self.read_body()
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path in ("/", "/index.html"):
                self.send_file(STATIC_DIR / "index.html")
            elif path.startswith("/static/"):
                rel = path[len("/static/"):]
                target = (STATIC_DIR / rel).resolve()
                if not str(target).startswith(str(STATIC_DIR.resolve())):
                    self.send_json({"error": "Forbidden"}, 403)
                else:
                    self.send_file(target)
            elif path == "/api/state":
                self.send_json(app_state())
            elif path == "/api/guide":
                qs = urllib.parse.parse_qs(parsed.query)
                slug = (qs.get("slug") or [""])[0].strip()
                meta = guide_info(slug)
                if not meta:
                    self.send_json({"error": "Guide not found."}, 404)
                else:
                    md_path = GUIDES_DIR / f"{slug}.md"
                    self.send_json({
                        "guide": meta,
                        "markdown": md_path.read_text(encoding="utf-8", errors="replace"),
                    })
            elif path == "/api/character/snapshot":
                qs = urllib.parse.parse_qs(parsed.query)
                state = load_ui_state()
                name = (qs.get("name") or [state.get("character") or ""])[0].strip()
                payload = load_snapshot(name) if name else None
                if not payload:
                    self.send_json({"error": "No snapshot available for this character."}, 404)
                else:
                    self.send_json({"snapshot": summarize_snapshot(payload, name)})
            elif path == "/api/health":
                self.send_json({"ok": True, "opencode": OPENCODE_BIN, "piper": PIPER_BIN.exists(), "model": PIPER_MODEL.exists()})
            else:
                self.send_json({"error": "Not found"}, 404)
        except Exception as exc:
            self.send_json({"error": str(exc)}, 500)

    def do_POST(self) -> None:
        self._body_read = False
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/characters/refresh":
                self.read_body()
                chars, warn = refresh_characters(force=True)
                state = app_state([warn] if warn else [])
                self.send_json(state)
                return
            if path == "/api/character/select":
                body = self.read_json_body()
                name = str(body.get("name") or "").strip()
                if not name:
                    raise RuntimeError("Missing character name.")
                state = load_ui_state()
                state["character"] = name
                save_ui_state(state)
                # keep CLI default aligned
                cfg = read_json(POB2_CONFIG_FILE, {}) or {}
                cfg["character"] = name
                write_json(POB2_CONFIG_FILE, cfg)
                warns: list[str] = []
                if not load_snapshot(name):
                    try:
                        res = refresh_character(name)
                        if res.get("warning"):
                            warns.append(res["warning"])
                    except Exception as exc:
                        warns.append(str(exc))
                self.send_json(app_state(warns))
                return
            if path == "/api/character/refresh":
                body = self.read_json_body()
                state = load_ui_state()
                name = str(body.get("name") or state.get("character") or "").strip()
                if not name:
                    raise RuntimeError("No character selected.")
                res = refresh_character(name)
                state["character"] = name
                save_ui_state(state)
                cfg = read_json(POB2_CONFIG_FILE, {}) or {}
                cfg["character"] = name
                write_json(POB2_CONFIG_FILE, cfg)
                state_out = app_state([res["warning"]] if res.get("warning") else [])
                self.send_json(state_out)
                return
            if path == "/api/guides/import":
                body = self.read_json_body()
                meta = import_guide(body)
                state = load_ui_state()
                state["guide"] = meta["slug"]
                save_ui_state(state)
                self.send_json(app_state())
                return
            if path == "/api/guides/select":
                body = self.read_json_body()
                slug = str(body.get("slug") or "").strip()
                if not guide_info(slug):
                    raise RuntimeError("Guide not found.")
                state = load_ui_state()
                state["guide"] = slug
                save_ui_state(state)
                self.send_json(app_state())
                return
            if path == "/api/guides/delete":
                body = self.read_json_body()
                slug = str(body.get("slug") or "").strip()
                delete_guide(slug)
                state = load_ui_state()
                if state.get("guide") == slug:
                    remaining = list_guides()
                    state["guide"] = remaining[0]["slug"] if remaining else None
                    save_ui_state(state)
                self.send_json(app_state())
                return
            if path == "/api/model/select":
                body = self.read_json_body()
                model = str(body.get("model") or "").strip()
                if model:
                    available = list_opencode_models(force=False)
                    if available and model not in available:
                        # Allow custom provider/model strings as long as format looks valid
                        if "/" not in model or any(ch.isspace() for ch in model):
                            raise RuntimeError("Invalid model format (expected provider/model).")
                state = load_ui_state()
                if model:
                    state["model"] = model
                else:
                    state.pop("model", None)
                save_ui_state(state)
                self.send_json(app_state())
                return
            if path == "/api/models/refresh":
                self.read_body()
                list_opencode_models(force=True)
                self.send_json(app_state())
                return
            if path == "/api/chat/new":
                self.read_body()
                state = load_ui_state()
                state.pop("session_id", None)
                state.pop("last_context", None)
                save_ui_state(state)
                clear_chat_history()
                self.send_json({"ok": True})
                return
            if path == "/api/tts":
                body = self.read_json_body()
                text = str(body.get("text") or "")
                raw_speed = body.get("speed")
                speed = float(raw_speed) if raw_speed is not None else None
                wav = synthesize_tts(text, speed=speed)
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(wav)
                return
            if path == "/api/transcribe":
                raw = self.read_body()
                text = transcribe_blob(raw, self.headers.get("Content-Type", ""))
                self.send_json({"text": text})
                return
            if path == "/api/chat":
                self.handle_chat()
                return
            self.drain_unread_body()
            self.send_json({"error": "Not found"}, 404)
        except BrokenPipeError:
            return
        except Exception as exc:
            self.drain_unread_body()
            try:
                self.send_json({"error": str(exc)}, 500)
            except Exception:
                pass
        finally:
            self.drain_unread_body()

    def handle_chat(self) -> None:
        body = self.read_json_body()
        message = str(body.get("message") or "").strip()
        voice = bool(body.get("voice"))
        if not message:
            self.send_json({"error": "Empty message."}, 400)
            return
        state = load_ui_state()
        if not state.get("character") or not state.get("guide"):
            self.send_json({"error": "Select a character and guide first."}, 400)
            return
        # Refresh character if snapshot is stale (>90s); fall back gracefully.
        payload = load_snapshot(str(state["character"]))
        warnings: list[str] = []
        snap_file = SNAPSHOT_DIR / f"latest-{safe_filename(str(state['character']))}.json"
        age = time.time() - snap_file.stat().st_mtime if snap_file.exists() else 1e12
        if not payload or age > CHAT_STALE_SECONDS:
            try:
                res = refresh_character(str(state["character"]))
                if res.get("warning"):
                    warnings.append(res["warning"])
            except Exception as exc:
                if not payload:
                    self.send_json({"error": str(exc)}, 500)
                    return
                warnings.append(f"Using previous snapshot: {exc}")
        try:
            write_context_files(state)
        except Exception as exc:
            self.send_json({"error": str(exc)}, 500)
            return

        cur_ctx = {"character": str(state["character"]), "guide": str(state["guide"])}
        prev_ctx = state.get("last_context")
        ctx_prefix = ""
        if state.get("session_id") and prev_ctx != cur_ctx:
            ctx_prefix = (
                f"[CONTEXT UPDATED: Selected character is now '{cur_ctx['character']}', "
                f"selected build guide is now '{cur_ctx['guide']}'. Re-read context/selected-character.md "
                f"and context/selected-guide.md before answering.]\n\n"
            )
        voice_prefix = "[VOICE — ultra-crisp quick ref, 20-45 words max, answer first, zero fluff/filler] "
        text_prefix = "[QUICK-REF — terse bullets/fragments, zero fluff] "
        prompt = ctx_prefix + ((voice_prefix if voice else text_prefix) + message)
        cmd = [OPENCODE_BIN, "run", "--format", "json", "--auto"]
        selected_model = str(state.get("model") or "").strip()
        if selected_model:
            cmd += ["--model", selected_model]
        session_id = state.get("session_id")
        if session_id:
            cmd += ["--session", str(session_id)]
        else:
            cmd += ["--title", "PoB2 Coach Chat"]
        cmd.append(prompt)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        def sse(obj: Any) -> None:
            payload = ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8")
            self.wfile.write(payload)
            self.wfile.flush()

        for w in warnings:
            sse({"type": "warning", "text": w})
        sse({"type": "status", "status": "thinking"})

        full_text_parts: list[str] = []
        new_session_id = session_id
        stderr_tmp = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(PROJECT_DIR),
                stdout=subprocess.PIPE,
                stderr=stderr_tmp,
                text=True,
                bufsize=1,
                env={**os.environ, "OPENCODE_CLI": "1"},
            )
        except Exception as exc:
            sse({"type": "error", "text": str(exc)})
            return
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("sessionID"):
                    new_session_id = event["sessionID"]
                etype = event.get("type")
                part = event.get("part") or {}
                if etype == "text":
                    txt = part.get("text") or ""
                    if txt:
                        full_text_parts.append(txt)
                        sse({"type": "delta", "text": txt})
                elif etype == "step_start":
                    sse({"type": "status", "status": "thinking"})
                elif etype == "tool_use":
                    sse({"type": "status", "status": "tool", "tool": part.get("tool") or "tool"})
            proc.wait(timeout=300)
            stderr_tmp.seek(0)
            err_text = stderr_tmp.read().strip()
            if proc.returncode != 0 and not full_text_parts:
                sse({"type": "error", "text": err_text[:1000] or f"OpenCode exited with {proc.returncode}"})
            else:
                full_text = "".join(full_text_parts).strip()
                if new_session_id:
                    state = load_ui_state()
                    state["session_id"] = new_session_id
                    state["last_context"] = cur_ctx
                    save_ui_state(state)
                if full_text:
                    append_chat_messages([
                        {"role": "user", "content": message, "voice": voice, "ts": now_iso()},
                        {"role": "assistant", "content": full_text, "ts": now_iso()},
                    ])
                sse({"type": "done", "text": full_text, "session_id": new_session_id})
        except BrokenPipeError:
            proc.kill()
        except Exception as exc:
            try:
                sse({"type": "error", "text": str(exc)})
            except Exception:
                pass
            proc.kill()
        finally:
            stderr_tmp.close()


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def server_already_running(host: str, port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/health", timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def open_browser(url: str) -> None:
    try:
        if shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(prog="pob2-coach")
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    CONTEXT_DIR.mkdir(parents=True, exist_ok=True)
    GUIDES_DIR.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    url = f"http://{args.host}:{args.port}/"
    if server_already_running(args.host, args.port):
        print(f"PoB2 Coach is already running at {url}", flush=True)
        if not args.no_browser:
            open_browser(url)
        return
    server = ReusableThreadingHTTPServer((args.host, args.port), Handler)
    print(f"PoB2 Coach running at {url}", flush=True)
    if not args.no_browser:
        open_browser(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
