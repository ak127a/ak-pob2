#!/usr/bin/env python3
"""Sync PoE2 base item reference tables from https://poe2db.tw into knowledge/poe2db/.

Stdlib-only scraper that parses `<a class="whiteitem ...">` base item cards from
poe2db.tw/us/<Category> into clean, compact Markdown tables sorted by Required Level.
"""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = PROJECT_DIR / "knowledge" / "poe2db"
BASE_URL = "https://poe2db.tw/us/"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36"


def fetch_html(page: str) -> str:
    req = urllib.request.Request(BASE_URL + page, headers={"User-Agent": UA, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", "replace")


def strip_tags(fragment: str) -> str:
    # Convert ndash spans cleanly
    s = re.sub(r'<span class="ndash">[^<]*</span>', "-", fragment)
    s = re.sub(r"<br\s*/?>", "; ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def parse_whiteitems(page_html: str) -> list[dict[str, Any]]:
    """Extract all base items (`<a class="whiteitem ...">`) from a poe2db category page."""
    # Each base item card lives in `<div class="col"><div class="d-flex border-top rounded">...`
    # Split on the card opening so we never bleed into adjacent items.
    chunks = re.split(r'<div class="col">\s*<div class="d-flex border-top rounded">', page_html)
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for chunk in chunks[1:]:
        # Find the text side (`<div class="flex-grow-1 ms-2">...`)
        m_grow = re.search(r'<div class="flex-grow-1 ms-2">(.*)', chunk, re.S)
        if not m_grow:
            continue
        body = m_grow.group(1)
        m_name = re.search(r'<a class="whiteitem[^"]*"[^>]*href="([^"]*)"[^>]*>(.*?)</a>', body, re.S)
        if not m_name:
            continue
        href = m_name.group(1).strip()
        name = strip_tags(m_name.group(2))
        if not name or name in seen:
            continue
        seen.add(name)

        # Restrict to the card body before any sibling/container closes
        props = [strip_tags(p) for p in re.findall(r'<div class="property">(.*?)</div>', body, re.S)]
        reqs_raw = [strip_tags(r) for r in re.findall(r'<div class="requirements">(.*?)</div>', body, re.S)]
        implicits = [strip_tags(i) for i in re.findall(r'<div class="implicitMod">(.*?)</div>', body, re.S)]
        explicits = [strip_tags(e) for e in re.findall(r'<div class="explicitMod">(.*?)</div>', body, re.S)]

        req_str = " ".join(reqs_raw)
        lvl = 1
        m_lvl = re.search(r"Level\s+(\d+)", req_str)
        if m_lvl:
            lvl = int(m_lvl.group(1))
        str_req = int(m.group(1)) if (m := re.search(r"(\d+)\s+Str\b", req_str)) else 0
        dex_req = int(m.group(1)) if (m := re.search(r"(\d+)\s+Dex\b", req_str)) else 0
        int_req = int(m.group(1)) if (m := re.search(r"(\d+)\s+Int\b", req_str)) else 0

        prop_map: dict[str, str] = {}
        extra_props: list[str] = []
        for p in props:
            if ":" in p:
                k, v = p.split(":", 1)
                prop_map[k.strip()] = v.strip()
            elif p:
                extra_props.append(p)

        items.append({
            "name": name,
            "href": href,
            "level": lvl,
            "str": str_req,
            "dex": dex_req,
            "int": int_req,
            "reqs": req_str.replace("Requires:", "").strip(),
            "props": prop_map,
            "extra_props": extra_props,
            "implicits": implicits,
            "explicits": explicits,
        })
    return items


def defense_group(it: dict[str, Any]) -> str:
    p = it["props"]
    has_ar = "Armour" in p
    has_ev = "Evasion Rating" in p
    has_es = "Energy Shield" in p
    count = int(has_ar) + int(has_ev) + int(has_es)
    if count == 1:
        if has_ev:
            return "Evasion (Dex)"
        if has_ar:
            return "Armour (Str)"
        return "Energy Shield (Int)"
    if count == 2:
        if has_ar and has_ev:
            return "Armour / Evasion (Str/Dex)"
        if has_ev and has_es:
            return "Evasion / Energy Shield (Dex/Int)"
        return "Armour / Energy Shield (Str/Int)"
    if count == 3:
        return "Hybrid All (Str/Dex/Int)"
    return "Other / Special"


def md_escape(s: str) -> str:
    return s.replace("|", "\\|").strip()


def format_armour_doc(title: str, page: str, items: list[dict[str, Any]]) -> str:
    order = [
        "Evasion (Dex)",
        "Armour / Evasion (Str/Dex)",
        "Evasion / Energy Shield (Dex/Int)",
        "Armour (Str)",
        "Armour / Energy Shield (Str/Int)",
        "Energy Shield (Int)",
        "Hybrid All (Str/Dex/Int)",
        "Other / Special",
    ]
    groups: dict[str, list[dict[str, Any]]] = {k: [] for k in order}
    for it in items:
        groups[defense_group(it)].append(it)

    lines = [
        f"# PoE2 Base Items: {title}",
        "",
        f"- Source: {BASE_URL}{page}",
        f"- Synced: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        f"- Total bases: {len(items)}",
        "",
    ]
    for grp in order:
        arr = sorted(groups[grp], key=lambda x: (x["level"], x["name"]))
        if not arr:
            continue
        lines.append(f"## {grp}")
        lines.append("")
        lines.append("| Level | Base Name | Armour | Evasion | ES | Attr Req | Implicit / Notes |")
        lines.append("|---:|---|---:|---:|---:|---|---|")
        for it in arr:
            p = it["props"]
            attrs = []
            if it["str"]:
                attrs.append(f"{it['str']} Str")
            if it["dex"]:
                attrs.append(f"{it['dex']} Dex")
            if it["int"]:
                attrs.append(f"{it['int']} Int")
            notes = list(it["implicits"])
            if "Base Movement Speed" in p:
                notes.append(f"MS {p['Base Movement Speed']}")
            lines.append(
                f"| {it['level']} | {md_escape(it['name'])} | {p.get('Armour', '-')} | "
                f"{p.get('Evasion Rating', '-')} | {p.get('Energy Shield', '-')} | "
                f"{', '.join(attrs) or '-'} | {md_escape('; '.join(notes)) or '-'} |"
            )
        lines.append("")
    return "\n".join(lines)


def calc_pdps(phys: str, aps: str) -> tuple[str, str]:
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)", phys or "")
    m_aps = re.search(r"(\d+(?:\.\d+)?)", aps or "")
    if not m:
        return "-", "-"
    avg = (float(m.group(1)) + float(m.group(2))) / 2.0
    if not m_aps:
        return f"{avg:.1f}", "-"
    pdps = avg * float(m_aps.group(1))
    return f"{avg:.1f}", f"{pdps:.1f}"


def format_weapon_section(title: str, page: str, items: list[dict[str, Any]]) -> str:
    arr = sorted(items, key=lambda x: (x["level"], x["name"]))
    lines = [
        f"## {title} ({BASE_URL}{page})",
        "",
        "| Level | Base Name | Damage | Avg | APS | Base PDPS | Crit | Req | Implicit / Notes |",
        "|---:|---|---|---:|---:|---:|---:|---|---|",
    ]
    for it in arr:
        p = it["props"]
        dmg = p.get("Physical Damage") or p.get("Elemental Damage") or p.get("Fire Damage") or p.get("Cold Damage") or p.get("Lightning Damage") or "-"
        aps = p.get("Attacks per Second", "-")
        crit = p.get("Critical Hit Chance", "-")
        avg, pdps = calc_pdps(p.get("Physical Damage", ""), aps)
        attrs = []
        if it["str"]:
            attrs.append(f"{it['str']} Str")
        if it["dex"]:
            attrs.append(f"{it['dex']} Dex")
        if it["int"]:
            attrs.append(f"{it['int']} Int")
        notes = list(it["implicits"]) + [x for x in it["extra_props"] if x]
        if "Spirit" in p:
            notes.insert(0, f"Spirit: {p['Spirit']}")
        lines.append(
            f"| {it['level']} | {md_escape(it['name'])} | {md_escape(dmg)} | {avg} | {aps} | {pdps} | {crit} | "
            f"{', '.join(attrs) or '-'} | {md_escape('; '.join(notes)) or '-'} |"
        )
    lines.append("")
    return "\n".join(lines)


def format_simple_section(title: str, page: str, items: list[dict[str, Any]]) -> str:
    arr = sorted(items, key=lambda x: (x["level"], x["name"]))
    lines = [
        f"## {title} ({BASE_URL}{page})",
        "",
        "| Level | Base Name | Properties | Implicit / Mod |",
        "|---:|---|---|---|",
    ]
    for it in arr:
        props_s = "; ".join(f"{k}: {v}" for k, v in it["props"].items())
        mods = list(it["implicits"]) + list(it["explicits"])
        lines.append(
            f"| {it['level']} | {md_escape(it['name'])} | {md_escape(props_s) or '-'} | {md_escape('; '.join(mods)) or '-'} |"
        )
    lines.append("")
    return "\n".join(lines)


def sync_all() -> dict[str, int]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}

    # 1. Armour slots (one file per slot for super fast lookup)
    armour_pages = [
        ("body-armours.md", "Body Armours", "Body_Armours"),
        ("helmets.md", "Helmets", "Helmets"),
        ("gloves.md", "Gloves", "Gloves"),
        ("boots.md", "Boots", "Boots"),
    ]
    for fname, title, page in armour_pages:
        items = parse_whiteitems(fetch_html(page))
        (OUT_DIR / fname).write_text(format_armour_doc(title, page, items), encoding="utf-8")
        counts[fname] = len(items)

    # 2. Bows + Quivers (dedicated files)
    bow_items = parse_whiteitems(fetch_html("Bows"))
    header = f"# PoE2 Base Items: Bows\n\n- Synced: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n\n"
    (OUT_DIR / "bows.md").write_text(header + format_weapon_section("Bows", "Bows", bow_items), encoding="utf-8")
    counts["bows.md"] = len(bow_items)

    quiver_items = parse_whiteitems(fetch_html("Quivers"))
    header = f"# PoE2 Base Items: Quivers\n\n- Synced: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n\n"
    (OUT_DIR / "quivers.md").write_text(header + format_simple_section("Quivers", "Quivers", quiver_items), encoding="utf-8")
    counts["quivers.md"] = len(quiver_items)

    # 3. Jewellery (Amulets, Rings, Belts)
    jewel_parts = [f"# PoE2 Base Items: Jewellery (Amulets, Rings, Belts)\n\n- Synced: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n"]
    total_j = 0
    for title, page in [("Amulets", "Amulets"), ("Rings", "Rings"), ("Belts", "Belts")]:
        items = parse_whiteitems(fetch_html(page))
        total_j += len(items)
        jewel_parts.append(format_simple_section(title, page, items))
    (OUT_DIR / "jewellery.md").write_text("\n".join(jewel_parts), encoding="utf-8")
    counts["jewellery.md"] = total_j

    # 4. Flasks & Charms
    flask_parts = [f"# PoE2 Base Items: Flasks & Charms\n\n- Synced: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n"]
    total_f = 0
    for title, page in [("Life Flasks", "Life_Flasks"), ("Mana Flasks", "Mana_Flasks"), ("Charms", "Charms")]:
        items = parse_whiteitems(fetch_html(page))
        total_f += len(items)
        flask_parts.append(format_simple_section(title, page, items))
    (OUT_DIR / "flasks-charms.md").write_text("\n".join(flask_parts), encoding="utf-8")
    counts["flasks-charms.md"] = total_f

    # 5. Other Weapons & Offhands (for Monk, Warrior, Huntress, Caster characters)
    other_weapons = [
        ("Quarterstaves", "Quarterstaves"),
        ("Crossbows", "Crossbows"),
        ("Spears", "Spears"),
        ("One Hand Maces", "One_Hand_Maces"),
        ("Two Hand Maces", "Two_Hand_Maces"),
        ("Wands", "Wands"),
        ("Sceptres", "Sceptres"),
        ("Staves", "Staves"),
        ("Bucklers", "Bucklers"),
        ("Foci", "Foci"),
        ("Tower Shields", "Tower_Shields"),
        ("Crest Shields", "Crest_Shields"),
        ("Targes", "Targes"),
        ("Talismans", "Talismans"),
    ]
    w_parts = [f"# PoE2 Base Items: Other Weapons & Offhands\n\n- Synced: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n"]
    total_w = 0
    for title, page in other_weapons:
        try:
            items = parse_whiteitems(fetch_html(page))
            total_w += len(items)
            if title in {"Bucklers", "Foci", "Tower Shields", "Crest Shields", "Targes"}:
                w_parts.append(format_simple_section(title, page, items))
            else:
                w_parts.append(format_weapon_section(title, page, items))
        except Exception as exc:
            w_parts.append(f"## {title}\n\n_(Failed to fetch: {exc})_\n")
    (OUT_DIR / "weapons-offhands.md").write_text("\n".join(w_parts), encoding="utf-8")
    counts["weapons-offhands.md"] = total_w

    # 6. Augments (Runes & Soul Cores)
    try:
        aug_items = parse_whiteitems(fetch_html("Augment"))
        header = f"# PoE2 Augments: Runes, Soul Cores & Idols\n\n- Synced: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}\n\n"
        (OUT_DIR / "augments.md").write_text(header + format_simple_section("Augments", "Augment", aug_items), encoding="utf-8")
        counts["augments.md"] = len(aug_items)
    except Exception as exc:
        print(f"Warning: Augment fetch failed: {exc}", file=sys.stderr)

    (OUT_DIR / "index.json").write_text(
        json.dumps({"synced_at": datetime.now(timezone.utc).isoformat(), "source": BASE_URL, "counts": counts}, indent=2) + "\n",
        encoding="utf-8",
    )
    return counts


if __name__ == "__main__":
    result = sync_all()
    for k, v in result.items():
        print(f"  {k:24} -> {v} items")
    print(f"Total: {sum(result.values())} items written to {OUT_DIR}")
