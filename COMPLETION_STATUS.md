# Launcher Work — Current Status (v1.0)

This source repository contains the v1.0.0 codebase of Astren Client with offline unit-test verification. Real-hardware live Minecraft launches and GPU FPS benchmarks remain required before public binary release.

## Verified Engineering Changes
- **Account & Credential Safety**: New offline accounts use Minecraft's standard name-based offline UUID while preserving existing saved UUIDs. Account tokens and raw API keys are stripped from WebView bootstrap state. Windows persists secrets via fail-closed DPAPI (`CryptProtectData`); POSIX enforces `0600` permissions with automatic migration on load.
- **Launch & Display Correctness**: Single-flight launch lock prevents concurrent launches; `_has_borderless_mod` detects both `borderless*` and `cubes-without-borders` JARs; `fix_fullscreen_fps_cap` preserves user `maxFps > 60`; `process_priority` defaults to `"normal"`; Linux `disable_vsync` and `mute_minecraft_music` are configurable; `auto_adapt_for_hardware` writes nested `java.*`/`optimization.*` keys; `auto_tune_ram` clamps safely via `clamp_safe_ram_mb`.
- **Mod & Pack Management**: `install_fps_boost_suite` resolves required Modrinth dependencies and reports honest `ok`/`failed` status; `tune_performance_mod_configs(..., only_installed=True)` writes zero configs when `mods/` is empty; `nvidium-config.json` is written only for NVIDIA GPUs; world ZIP imports enforce 2 GiB / 50,000-file limits and external Minecraft process detection.
- **Shift GUI Policy**: Disabled and hard-locked in v1.0 (`native_gui=False`); excluded from release packaging. The v1.0 release ships the clean-room **AstrenShifter** mod (`astren-shifter/`) with its own Carbon Studio UI instead.

## Verification & Remaining Real-Hardware Work
- Automated offline test suite (`dev.py test` & `dev.py doctor`), JS/CSS/shell checks, and Rust `0 .unwrap()` / `0 unsafe` checks pass in the Linux dev sandbox using mocked services and filesystem fixtures.
- Live Minecraft gameplay, real mod loader launches, Microsoft OAuth sign-in, real-hardware GPU FPS / 1% low frametime / input-latency benchmarks, and packaged binary smoke tests on Windows, Linux, and macOS have **not** been executed in this headless sandbox and must be verified on target hardware before public release.
