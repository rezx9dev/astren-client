# Improvements & change log

For the cross-version target, actual verification status, and remaining native GUI work, see `COMPATIBILITY.md`.

## v1.0 hardening & performance pass

- **Dead legacy Shift GUI studio removed.** The v2.4 `SHIFT_GUI_META` / `renderShiftGuiStudio` block advertised "33 modules" against a `shiftgui-*` DOM that no longer exists in `ui/index.html`, so it could never render. It (plus ~580 lines of orphaned `.shiftgui-*` / `.sg-*` / `.lunar-*` CSS) is gone; the live AstrenShifter studio (`loadShifterStudio` / `renderShifterStudio`) is the single Shift GUI surface and is driven directly by the 20-module backend catalog.
- **macOS runtime crash fixed.** `launcher/platform_utils.py` used `subprocess` without importing it, so `detect_platform_info()` raised `NameError` on every macOS boot.
- **Discord RPC server updates fixed.** `_emit_event("game_server_changed")` looked up a non-existent `self._discord_rpc` attribute, so in-game server changes never reached Rich Presence (it is `self._rpc`).
- **Console IPC batching.** Game log lines used to trigger one blocking `evaluate_js` per line; they are now buffered and flushed as a single `logs_batch` event every 150 ms.
- **Native-bridge probing memoized.** `find_rust_core_binary()` / `_find_cargo_binary()` re-scanned the filesystem (and `PATH`) on every call — including on every downloads-status poll. Both hits and misses are now cached for 10 s and invalidated after a build.
- **Config save I/O halved.** `ConfigStore._write_atomic` serialized the config, wrote it, then *re-read* it from disk to maintain the `.json.good` crash-recovery mirror. The mirror is now written from the same in-memory text, and `ConfigStore.get()` skips `deepcopy` for scalar values.
- **Docs reconciled with the code.** `COMPATIBILITY.md`, `COMPLETION_STATUS.md`, `RELEASE_AUDIT.md`, `DEV_GUIDE.md`, `ONE_PASS_TEST_AR.md`, `README.md`, `dev.py` and this file still described v2.4 / 2.4.0, a `paper-stone` theme id that never existed, a `AstrenClient-v2` folder name, and "16 mod config targets" while `_CONFIG_TO_MOD_KEYWORD` ships 23.

## Earlier changes

- Prevent profile name collisions from sharing a folder, and use unique names when copying or importing profiles. Only copy managed instance folders or the managed default game folder. Profile deletion resolves paths and avoids removing external or shared folders.
- Local mod, resource-pack and shader imports validate their archive format and do not overwrite an existing file of the same name.
- Downloads check size and checksum when provided, including files returned by the native Rust path. Truncated downloads are not promoted from partial files; conflicting writes to the same destination are rejected. Identical duplicates in a batch are deduplicated.
- Minecraft installation and loader repairs now report failed downloads rather than silently declaring success and continuing to launch.
- Config writes use unique temporary files. A failed save no longer mutates the in-memory settings; invalid numeric settings are normalized without discarding other valid settings.
- The legacy `-javaagent` internal overlay and the Qt Shift GUI overlay are removed from the runtime path: `native_gui` stays `False`, the overlay is never attached, and v1.0 ships the clean-room MIT **AstrenShifter** mod (`astren-shifter/`) with its own Carbon Studio UI instead.

## Validation performed

- Full offline suite: `python3 dev.py test` (Python unit tests + JS syntax + Shift studio renderer smoke test + CSS brace balance + shell lint) and `python3 dev.py doctor` (API bridge parity, EN/AR i18n parity, Shift release lock).
- Node smoke test of the live shifter renderer (`tests/test_shift_studio.js`): catalog parity, card replacement on refresh, search filtering, inspector open/close.
- Java 21 `-Xverify:all` agent initialization without Minecraft. This is not a Minecraft integration test.

## Limitations

- No actual Minecraft launch, FPS benchmark, GUI visual test, AppImage build, Windows test or Wayland/fullscreen test was possible here.
- The in-game HUD is provided by the AstrenShifter mod, not by a launcher overlay; compatibility depends on the game, loader and display system.
- SHA-1 and expected size are only checked when supplied by the source; files without metadata cannot be cryptographically verified. Archive format validation does not establish mod compatibility or trustworthiness.
- Downloads, package installation and building binaries require network access and appropriate dependencies. Runtime behavior on particular modpacks and servers remains unverified.
