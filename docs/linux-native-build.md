# Building / running Path of Building 2 natively on Linux

The official [PathOfBuilding-PoE2 releases](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/releases) currently ship Windows builds (`Setup.exe` / `Portable.zip`).

On Linux the cleanest native option is **[rusty-path-of-building](https://github.com/meehl/rusty-path-of-building)** — a cross-platform Rust runtime for Path of Building and Path of Building 2. It runs the official PoB2 Lua/UI code natively (no Wine/Proton), downloads the official PoB2 assets on first launch, and keeps them updated.

## Option A — install from AUR (Arch / Omarchy)

```bash
yay -S rusty-path-of-building
rusty-path-of-building poe2
```

This installs the runtime, icon, and a **Path of Building 2 (Rusty)** desktop entry. `rusty-path-of-building poe1` launches PoB1 if you also want it.

## Option B — build from source, user-local (no sudo)

This is what I used on Arch/Omarchy (Omarchy 4.5, x86_64):

### 1. Dependencies

Install the build/runtime packages:

```bash
sudo pacman -S --needed base-devel git luajit curl hicolor-icon-theme
```

Install a Rust toolchain if you don't have one. With `mise`:

```bash
mise install rust@stable
export PATH="$HOME/.cargo/bin:$PATH"
```

or install `rustup` / `rust` however you prefer. Verify:

```bash
rustc -V
cargo -V
pkg-config --modversion luajit
```

### 2. Clone and build

```bash
cd /tmp
git clone --depth 1 --branch v0.3.7 https://github.com/meehl/rusty-path-of-building.git
cd rusty-path-of-building

# Arch's PKGBUILD disables LTO to avoid reqwest/LTO build issues.
export CARGO_PROFILE_RELEASE_LTO=false
export RUSTFLAGS="-C target-cpu=native"

cargo build --release --locked
```

The build takes a few minutes the first time.

### 3. Install user-local

```bash
install -Dm755 target/release/rusty-path-of-building "$HOME/.local/bin/rusty-path-of-building"
install -Dm644 assets/icon.png "$HOME/.local/share/icons/hicolor/256x256/apps/rusty-path-of-building.png"
mkdir -p "$HOME/.local/share/applications"
```

Create `~/.local/share/applications/rusty-path-of-building-2.desktop`:

```ini
[Desktop Entry]
Name=Path of Building 2 (Rusty)
Comment=An offline build planner for Path of Exile 2
Exec=rusty-path-of-building poe2 %u
Terminal=false
Type=Application
Categories=Game
Keywords=poe;pob;poe2;pob2;path;exile;
MimeType=x-scheme-handler/pob2;
Icon=rusty-path-of-building
StartupWMClass=rusty-path-of-building-2
```

Optional PoB1 entry (`~/.local/share/applications/rusty-path-of-building-1.desktop`):

```ini
[Desktop Entry]
Name=Path of Building 1 (Rusty)
Comment=An offline build planner for Path of Exile 1
Exec=rusty-path-of-building poe1 %u
Terminal=false
Type=Application
Categories=Game
Keywords=poe;pob;poe1;pob1;path;exile;
MimeType=x-scheme-handler/pob;
Icon=rusty-path-of-building
StartupWMClass=rusty-path-of-building-1
```

Verify:

```bash
rusty-path-of-building --version
```

### 4. First launch

```bash
rusty-path-of-building poe2
```

On first start, the runtime downloads the supported official PoB2 release tarball (the screen shows `Downloading assets... (NN%)`), extracts it into `~/.local/share/RustyPathOfBuilding2/`, patches `UpdateCheck.lua`, and writes `rpob.version`. This is a one-time download of a few hundred MB.

After that, PoB2's normal updater handles updates automatically. If automatic updates break, delete these to force a clean re-download on next launch:

```bash
rm -rf "$HOME/.local/share/RustyPathOfBuilding2/rpob.version" \
       "$HOME/.local/share/RustyPathOfBuilding2/Update"
```

## Companion CLI: `pob2`

Once PoB2 is authorized with your Path of Exile account
(**Import/Export Build → Authorize with Path of Exile**), the companion
[`tools/pob2`](../tools/pob2/README.md) CLI can pull your latest PoE2 character snapshot to JSON/Markdown for inspection:

```bash
pob2 import-pob2-auth   # reuse PoB2's saved OAuth session
pob2 pull               # fetch latest character
pob2 summary            # print readable summary
```

`pob2 pull` auto-refreshes the OAuth token and saves snapshots under its local `snapshots/` directory.
