# PoB2 Coach & CLI (`ak-pob2`)

Personal **Path of Exile 2** character-pull CLI (`pob2`) and local **AI Build Coach web/voice UI** (`pob2-coach`).

## Features

- **`pob2` CLI** — pulls live character snapshots (level, class, league, gems & supports, Spirit reservation, equipped gear, passives/quest stats) via the official GGG OAuth API (`pob` client).
- **`pob2-coach` Web UI** (`http://127.0.0.1:49700/`):
  - **Character selector** with auto-refresh, GGG character list sync, and a gear/gems snapshot inspector.
  - **Build guide selector & importer** — ships preloaded with Fubgun's `[1.0] Ice Shot Deadeye Leveling Guide`, plus a modal to import/learn new guides via URL, pasted Markdown/text, or uploaded `.md`/`.txt` files, plus a built-in guide viewer and delete option.
  - **OpenCode AI Coach** — streams answers grounded in your active `context/selected-character.md`, `context/selected-guide.md`, and local **PoE2DB 1.0 base item tables** (`knowledge/poe2db/`, refreshable via `python3 coach/sync_poe2db.py`), with a sidebar **OpenCode model selector** (populated dynamically from `opencode models`), persistent chat history across reloads, and automatic context-change tracking.
  - **100% Local Voice Chat** — microphone input with silence detection (VAD) + live level meter, transcribed offline by **Voxtype** (Whisper `base.en`), and spoken aloud offline by **Piper** neural TTS (`en_US-lessac-medium`) with configurable **Voice speed** (defaults to `1.25×`). Toggle recording with the mic button or `Alt+V`, or turn on auto-speak for typed replies.

## Quick Start

### Launch the Coach UI

```bash
pob2-coach
```

Or launch **PoB2 Coach** from your app launcher (`~/.local/share/applications/pob2-coach.desktop`).

Flags:
- `pob2-coach --no-browser` — start the server without opening a browser tab
- `pob2-coach --port 49700 --host 127.0.0.1` — override bind address

If `pob2-coach` is already running, invoking it again simply opens the running UI in your browser.

---

## `pob2` CLI

### Requirements

- Python 3 (stdlib only for `pob2` CLI and `coach/server.py`)
- A Path of Exile account with PoE2 characters
- One-time authorization through `pathofexile.com`
- For `pob2-coach`: `opencode`, `voxtype`, `ffmpeg`, and `.venv/bin/piper` + `voices/en_US-lessac-medium.onnx`

### Install / Symlinks

Clone into `~/projects/ak-pob2` (paths in `AGENTS.md` and the skill assume that location):

```bash
git clone https://github.com/ak127a/ak-pob2 ~/projects/ak-pob2
mkdir -p ~/.local/bin ~/.config/opencode/skills/pob2
ln -sf ~/projects/ak-pob2/bin/pob2 ~/.local/bin/pob2
ln -sf ~/projects/ak-pob2/bin/pob2-coach ~/.local/bin/pob2-coach
ln -sf ~/projects/ak-pob2/skills/pob2/SKILL.md ~/.config/opencode/skills/pob2/SKILL.md
```

The PoB2 coaching skill ships in `skills/pob2/SKILL.md`.

### Authentication (one-time)

Option A — authorize directly from the CLI:

```bash
pob2 login
```

Option B — reuse Path of Building 2's saved OAuth session:

1. Open Path of Building 2 (`rusty-path-of-building poe2`).
2. Go to **Import/Export Build → Authorize with Path of Exile** and complete the browser login.
3. Run:

```bash
pob2 import-pob2-auth
```

This auto-discovers PoB2's `Settings.xml` under `~/.local/share/RustyPathOfBuilding2/userdata/` (including the nested `Path of Building (PoE2)/Settings.xml` path). When `pob2` refreshes the token later, it writes the rotated token back to `Settings.xml` too, so PoB2 stays in sync.

### CLI Usage

```bash
pob2 status              # show auth/snapshot status (no secrets printed)
pob2 characters          # list PoE2 characters on the account (--json supported)
pob2 use <character>     # set default character
pob2 pull                # fetch latest snapshot (auto-refreshes OAuth token)
pob2 pull <character>    # fetch a specific character (--print / --json supported)
pob2 summary             # print summary from snapshots/latest.json
```

`pull` writes:

- `snapshots/<character>-<UTC timestamp>.json` — raw API snapshot
- `snapshots/latest-<character>.json` & `snapshots/latest-<character>.md`
- `snapshots/latest.json` & `snapshots/latest.md`

## Notes

- Character data is a **snapshot**, not live sync. The UI refreshes automatically when a snapshot is older than 90 seconds (and falls back cleanly to the cached snapshot on GGG 429 rate limits).
- The API is read-only.
- Never commit or print `~/.local/state/pob2/auth.json`; it contains OAuth tokens.
- Environment overrides: `AK_POB2_STATE_DIR`, `AK_POB2_SNAPSHOT_DIR`, `AK_POB2_SETTINGS`, `POB2_COACH_HOST`, `POB2_COACH_PORT`.
