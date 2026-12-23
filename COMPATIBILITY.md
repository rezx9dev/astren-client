# Compatibility & Verification

## Target
Astren Client v1.0 (`1.0.0`) targets Minecraft Java 1.20+ across Fabric (default), Quilt, Forge, and NeoForge where a compatible loader build exists, plus Vanilla launches on Windows, Linux, and macOS. Shift GUI and the legacy Qt overlay are **disabled and excluded** in this release.

## What Was Verified Offline
- Full automated unit test suite (`python3 dev.py test`), `dev.py doctor` (`HEALTHY`), JS syntax checks, CSS brace balance checks, shell script syntax checks, and Rust core static checks (`0 .unwrap()`, `0 unsafe`) pass in the offline Linux dev environment.
- Launcher update verification pins downloads to official `rezx9dev/astren-client` GitHub release URLs and requires a matching SHA-256 checksum (integrity check against GitHub release checksum; not independent code-signing).
- World backup/duplicate/delete/import operations refuse to run while Minecraft is active (including external `java`/`javaw` processes), and world ZIP imports enforce 2 GiB / 50,000-file zip-bomb limits.
- Credentials use fail-closed Windows DPAPI encryption on Windows and `0600` file permissions (with automatic migration on load) on POSIX; raw API keys are redacted from WebView bootstrap state.

## Remaining Real-Hardware Validation
End-to-end Minecraft launches across Fabric/Quilt/Forge/NeoForge, real Microsoft OAuth sign-in, live GPU FPS / 1% low frametime / input-latency benchmarks (Windows, Linux, macOS Apple Silicon & Intel), and clean-VM packaging tests for Windows `.exe`, macOS `.dmg`, and Linux `AppImage` still require execution on physical target machines/CI.
