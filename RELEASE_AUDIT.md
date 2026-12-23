# Release Readiness Audit — v1.0

This audit tracks verified offline hardening and remaining real-hardware release gates.

## Hardening Completed (Verified Offline)
- **Updater Integrity Verification**: `apply_launcher_update` pins release download URLs to `https://github.com/rezx9dev/astren-client/releases/download/` (with redirect host whitelisting and a 512 MB download cap) and requires a matching SHA-256 checksum from the GitHub release metadata to verify download integrity. Note: SHA-256 verifies integrity against the GitHub release checksum rather than an independent offline GPG/code-signing certificate. Pre-update config backups enforce `0600` permissions on POSIX.
- **Shift GUI Hard Lock**: Disabled at launch (`native_gui=False`), locked in JS/Python bridge, `--shift-overlay` CLI removed, and agent/overlay excluded from `AstrenClient.spec`.
- **Fullscreen, FPS Cap & Auto-Tune Respect**: `borderless_fullscreen` defaults to `False` and recognizes both `borderless*` and `cubes-without-borders` JARs (disabled on macOS); `fix_fullscreen_fps_cap` preserves any explicit user `maxFps > 60`; `auto_tune_options=False` stops automatic `options.txt` overrides; background music muting is separately controlled via `optimization.mute_minecraft_music`; launch-time mod tuning uses `overwrite=False` + `only_installed=True` (writing zero configs if `mods/` is empty) with `.orig.bak` & `.bak` backups.
- **World Operation & Archive Safety**: `backup_world`, `duplicate_world`, `delete_world`, and `import_world_zip` block while either the tracked launcher process or an external Minecraft `java`/`javaw` process is running; `import_world_zip` enforces path-traversal, symlink, 50,000-file, and 2 GiB uncompressed zip-bomb limits.
- **Credential Protection**: Raw `api_keys` are redacted from WebView JS bootstrap; Windows builds fail-closed on DPAPI `CryptProtectData` errors (never silently persisting plaintext) and return empty strings on `CryptUnprotectData` failure; POSIX enforces `0600` and auto-tightens legacy loose config permissions on load.
- **Safer Defaults & Honest Reporting**: Default `optimization.process_priority` is `"normal"` across all hardware tiers; Linux `optimization.disable_vsync` is configurable; `install_fps_boost_suite` resolves required Modrinth dependencies and reports honest `ok`/`failed` status; `auto_adapt_for_hardware` writes nested `java.*`/`optimization.*` keys; `auto_tune_ram` clamps safely via `clamp_safe_ram_mb`.
- **Build & Packaging Notes**: `requirements.txt` uses bounded version ranges (exact lockfile pinning for CI builds is recommended before signed binary distribution); `build_appimage.sh` pins `pyinstaller==6.11.1` and verifies `appimagetool` SHA-256; source archives exclude prebuilt `.jar` binaries.

## Remaining Release Gates (Require Real Hardware / CI)
1. Live end-to-end Minecraft launches across Fabric, Quilt, Forge, and NeoForge on Windows, Linux, and macOS (Apple Silicon & Intel).
2. Real-hardware FPS, 1% low frametime, and input-latency benchmarks comparing Astren Client against stock Minecraft Launcher across NVIDIA, AMD, Intel, and Apple Silicon GPUs.
3. Live Microsoft OAuth sign-in & Modrinth/CurseForge network installation tests.
4. Clean-machine verification of packaged Windows `.exe`/NSIS installer, macOS `universal2.dmg`, and Linux `AppImage` (including GTK3/WebKitGTK runtime check).
