# Astren Client v1.0 (`AstrenShifter`)

An open-source (MIT) Minecraft Java launcher focused on FPS optimization, modular Rust native acceleration (`astren-core`), profile/mod/world management, hardware-aware tuning, and the clean-room **AstrenShifter** multi-loader Shift GUI & Draggable HUD mod.

> **Architecture Note:** The legacy v2.4 `-javaagent` internal overlay remains **disabled and locked** (`native_gui = False`). v1.0 introduces **AstrenShifter** (`astren-shifter/`), a clean-room MIT mod for **Fabric, NeoForge, and Forge (`1.20.1`–`26.4`)** synced safely via `config/astren-shifter.json`.

## Highlights in v1.0.0
- **AstrenShifter Mod (`astren-shifter/`)**: 20 flagship HUD, PvP, Render, and Utility modules (FPS + 1% Low, CPS, Keystrokes, Coords + Nether, Compass, Ping, Armor, Potions, Reach, Combo, Clean Scoreboard, Clock, Server IP, Memory, Toggle Sprint/Sneak, Smooth Zoom, Fullbright, Custom Crosshair, 360° Freelook, Time & Weather).
- **Carbon Studio Shift GUI & HUD Studio (`ui/`)**: Interactive 16:9 drag-and-drop HUD preview with magnetic center guides, 6 one-click presets (`PvP`, `BedWars`, `Crystal`, `FPS`, `Survival`, `Minimal`), per-module Settings Inspector, and offline-safe JSON Export/Import.
- **Full EN/AR RTL & Light (`Pearl Light`) Theme Parity**.

## Linux

1. Extract the archive and enter the `AstrenClient-v1.0` folder.
2. Run `bash START-HERE.sh`. On first run it installs required system/Python dependencies and starts the launcher.
3. To build a Linux AppImage, install `appimagetool` (or set `APPIMAGETOOL_SHA256`) and run `bash build_appimage.sh`. Note: the AppImage relies on system GTK3/WebKitGTK libraries on the target Linux desktop.

## Windows

Install Python 3.11+ and dependencies via `python -m pip install -r requirements.txt`, then run `python app.py`. Use `build_exe.ps1` to package the Windows executable and NSIS Setup installer.

## macOS (Apple Silicon)

Run `bash build_macos.sh` on `arm64` macOS to build the ad-hoc signed `.dmg` and Portable `.zip`.

## Validation

- Health check: `python3 dev.py doctor`
- Full offline suite (Python + Java `CoreSelfTest`): `python3 dev.py test`

Tests use local fixtures and do not replace real-hardware Minecraft launch benchmarks. See `COMPATIBILITY.md` and `RELEASE_AUDIT.md` for verified scope and remaining end-to-end validation items.

## License & Copyright

Copyright (c) 2026 Astren Client.  
Licensed under the **MIT License** — see [LICENSE](LICENSE).
