---
name: PoE2 Character Pull
description: Pull and inspect the user's latest Path of Exile 2 character (level, class, gems, supports, gear, Spirit, passive/quest stats) using the pob2 CLI at ~/projects/ak-pob2. Use when asked about their actual PoE2 character, build, gear, gems, Spirit, or progression.
---

# PoE2 Character Pull

Use the personal `pob2` CLI in `~/projects/ak-pob2` to fetch the user's latest Path of Exile 2 character through the official GGG OAuth API.

## Commands

Run from `~/projects/ak-pob2` (or use `~/.local/bin/pob2`):

```bash
pob2 status              # check auth/snapshot status
pob2 characters          # list PoE2 characters
pob2 pull                # refresh token if needed + pull latest character snapshot
pob2 pull <character>    # pull a specific character
pob2 pull --print        # also print the full summary
pob2 summary             # print summary from latest snapshot
```

After a pull, read the generated files:

- `~/projects/ak-pob2/snapshots/latest.md` — readable summary
- `~/projects/ak-pob2/snapshots/latest.json` — raw snapshot (authoritative for exact API fields)

## Authentication

- Auth tokens live in `~/.local/state/pob2/auth.json` (mode 600). **Never print or expose the auth file or tokens.**
- `pob2 pull` auto-refreshes expired tokens.
- If auth is missing/invalid:
  - Ask the user to authorize PoB2 (`rusty-path-of-building poe2` → Import/Export Build → Authorize with Path of Exile) and then run `pob2 import-pob2-auth`, **or**
  - Ask the user to run `pob2 login` themselves in a terminal so they can complete the browser OAuth flow.
- Do not attempt to call the API with pasted passwords or session cookies.

## Behavior notes

- Character data is a **snapshot**, not a live feed. Re-run `pob2 pull` whenever the user says they changed gear/gems/tree/leveled up.
- If multiple characters exist and no default is set, `pull` auto-picks the highest-level character; use `pob2 use <name>` to set the default.
- The CLI is read-only; it only fetches character data and saves local snapshots.
