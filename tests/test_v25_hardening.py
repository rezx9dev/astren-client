"""Regression suite for the v1.0 hardening & performance pass.

Each test pins a defect that was found by the line-by-line audit:
  * macOS NameError (missing `subprocess` import),
  * Discord Rich Presence never receiving in-game server changes,
  * one blocking WebView IPC call per game log line,
  * uncached Rust/cargo discovery on every status poll,
  * config save re-reading its own file to maintain the `.json.good` mirror,
  * docs still describing v2.4 / 2.4.0 / `paper-stone` / "16 mod configs",
  * the dead v2.4 Shift GUI studio advertising 33 modules that do not exist.
"""

from __future__ import annotations

import json
import re
import tempfile
import time
import typing
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


class TestPlatformUtilsSubprocessImport(unittest.TestCase):
    def test_macos_helpers_do_not_raise_name_error(self) -> None:
        from launcher import platform_utils

        self.assertIn("subprocess", dir(platform_utils), "platform_utils must import subprocess")
        self.assertEqual(platform_utils.classify_macos_model("MacBookPro18,3"), "MacBook Pro")
        self.assertEqual(platform_utils.classify_macos_model("Macmini9,1"), "Mac mini")
        self.assertEqual(platform_utils.classify_macos_model("iMac21,1"), "iMac")
        self.assertEqual(platform_utils.classify_macos_model(""), "Mac")

        info = platform_utils.detect_platform_info()
        self.assertIn("arch", info)
        self.assertIn("label", info)


class TestValidatorsPathAnnotation(unittest.TestCase):
    def test_resolve_within_dir_type_hints_resolve(self) -> None:
        from launcher.validators import resolve_within_dir

        # `Path` used to exist only as a function-local import, so the module
        # level annotations could not be evaluated.
        hints = typing.get_type_hints(resolve_within_dir)
        self.assertIn("return", hints)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            resolved = resolve_within_dir(base, "sub/file.txt")
            self.assertTrue(str(resolved).startswith(str(base.resolve())))
            with self.assertRaises(ValueError):
                resolve_within_dir(base, "../../etc/passwd")


class TestDiscordRpcServerChange(unittest.TestCase):
    def test_game_server_changed_reaches_the_rpc_manager(self) -> None:
        import app as app_mod

        bridge = app_mod.LauncherBridge()

        class FakeRPC:
            def __init__(self) -> None:
                self.calls: list[dict[str, object]] = []

            def update_async(self, **kwargs: object) -> None:
                self.calls.append(kwargs)

        bridge._rpc = FakeRPC()  # type: ignore[assignment]
        bridge._window = None  # type: ignore[assignment]
        try:
            bridge._emit_event("game_server_changed", {"server": "mc.hypixel.net"})
            self.assertEqual(len(bridge._rpc.calls), 1, "server change must reach Rich Presence")
            self.assertEqual(bridge._rpc.calls[0].get("server"), "mc.hypixel.net")
            self.assertEqual(bridge._rpc.calls[0].get("phase"), "playing")

            bridge._emit_event("game_server_changed", {"server": ""})
            self.assertEqual(len(bridge._rpc.calls), 2)
            self.assertEqual(bridge._rpc.calls[1].get("server"), "")
        finally:
            bridge._window = None  # type: ignore[assignment]


class TestLogBatching(unittest.TestCase):
    def test_log_lines_are_batched_into_one_ipc_call(self) -> None:
        import app as app_mod

        bridge = app_mod.LauncherBridge()

        class FakeWindow:
            def __init__(self) -> None:
                self.calls: list[str] = []

            def evaluate_js(self, script: str) -> None:
                self.calls.append(script)

        window = FakeWindow()
        bridge._window = window  # type: ignore[assignment]
        bridge._log_flush_delay = 0.05

        # Drain whatever the constructor queued first.
        deadline = time.time() + 3.0
        while time.time() < deadline and not window.calls:
            time.sleep(0.02)
        window.calls.clear()

        for i in range(60):
            bridge._emit_event("log", {"message": f"line {i}", "level": "info"})

        self.assertEqual(window.calls, [], "log lines must not fire one IPC call each")

        deadline = time.time() + 3.0
        while time.time() < deadline and not window.calls:
            time.sleep(0.02)

        self.assertEqual(len(window.calls), 1, f"expected a single batched call, got {len(window.calls)}")
        script = window.calls[0]
        self.assertIn('"logs_batch"', script)
        match = re.search(r'"logs_batch",\s*(\[.*\])\)', script, re.S)
        self.assertIsNotNone(match, script[:200])
        payload = json.loads(match.group(1))
        self.assertEqual(len(payload), 60)
        self.assertEqual(payload[0]["message"], "line 0")
        self.assertEqual(payload[-1]["message"], "line 59")
        self.assertEqual(len(bridge.get_console_logs()), 61)

        # Non-log events keep their immediate delivery path.
        bridge._emit_event("game_state", {"running": False})
        self.assertEqual(len(window.calls), 2)
        self.assertIn('"game_state"', window.calls[1])


class TestRustDiscoveryMemoized(unittest.TestCase):
    def test_misses_are_cached_within_the_ttl(self) -> None:
        from launcher import rust_bridge as rb

        rb.invalidate_rust_core_cache()
        rb._CARGO_CACHE = None
        try:
            with mock.patch.object(rb.shutil, "which", wraps=rb.shutil.which) as spy:
                for _ in range(5):
                    rb.find_rust_core_binary()
                    rb._find_cargo_binary()
                self.assertLessEqual(
                    spy.call_count, 2,
                    f"discovery must be memoized, PATH was scanned {spy.call_count} times",
                )
                self.assertIsNotNone(rb._CACHED_RUST_BINARY_AT)
        finally:
            rb.invalidate_rust_core_cache()
            rb._CARGO_CACHE = None

        status = rb.get_rust_core_status()
        self.assertIn("available", status)
        self.assertIn("capabilities", status)


class TestConfigPersistence(unittest.TestCase):
    def test_good_mirror_is_written_from_the_serialized_text(self) -> None:
        from launcher.config import ConfigStore

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            store = ConfigStore(path=path)
            store.set("last_version", "1.21.4")

            good = Path(tmp) / "config.json.good"
            self.assertTrue(good.is_file(), "crash-recovery mirror must exist")
            self.assertEqual(
                json.loads(good.read_text(encoding="utf-8")),
                json.loads(path.read_text(encoding="utf-8")),
            )
            self.assertEqual(store.get("last_version"), "1.21.4")
            self.assertIsInstance(store.get("servers"), list)
            self.assertIsNone(store.get("does.not.exist"))
            self.assertEqual(store.get("does.not.exist", "fallback"), "fallback")

            # A corrupt file still recovers from the mirror.
            path.write_text("{ not json", encoding="utf-8")
            recovered = ConfigStore(path=path)
            self.assertEqual(recovered.get("last_version"), "1.21.4")


class TestDocsMatchTheCode(unittest.TestCase):
    def test_release_docs_describe_v25(self) -> None:
        for rel in ("COMPATIBILITY.md", "COMPLETION_STATUS.md", "RELEASE_AUDIT.md", "DEV_GUIDE.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("v1.0", text, f"{rel} must describe v1.0")
            self.assertNotIn("2.4.0", text, f"{rel} still claims version 2.4.0")
            self.assertNotIn("(v2.4)", text, f"{rel} still claims (v2.4)")

    def test_readme_and_dev_cli_counts_match_the_code(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("paper-stone", readme, "paper-stone theme id never existed")
        self.assertIn("Astren Client v1.0", readme)

        dev = (ROOT / "dev.py").read_text(encoding="utf-8")
        self.assertIn("24 mod config targets", dev)

        from launcher.fps_optimizer import _CONFIG_TO_MOD_KEYWORD

        self.assertEqual(len(_CONFIG_TO_MOD_KEYWORD), 24)

        one_pass = (ROOT / "ONE_PASS_TEST_AR.md").read_text(encoding="utf-8")
        self.assertIn("AstrenClient-v1.0", one_pass)

    def test_improvements_log_does_not_claim_removed_features(self) -> None:
        text = (ROOT / "IMPROVEMENTS.md").read_text(encoding="utf-8")
        self.assertNotIn("separate Qt overlay", text)
        self.assertNotIn("57 Python tests", text)


class TestLegacyShiftGuiStudioRemoved(unittest.TestCase):
    def test_dead_v24_studio_is_gone_and_live_studio_is_present(self) -> None:
        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        css = (ROOT / "ui" / "styles.css").read_text(encoding="utf-8")

        for legacy in ("SHIFT_GUI_META", "SHIFT_GUI_SUPPORTED", "renderShiftGuiStudio",
                       "wireShiftGuiEvents", "loadShiftGuiStudio", "shiftgui-"):
            self.assertNotIn(legacy, js, f"legacy studio symbol {legacy!r} must stay removed")

        self.assertNotIn("shiftgui", html.lower(), "index.html must not carry legacy studio markup")
        self.assertNotIn(".shiftgui-", css, "styles.css must not carry legacy studio rules")
        self.assertNotIn("#tab-shiftgui", css)
        self.assertNotIn(".hud-drag-chip", css)

        # The live v1.0 studio is the only Shift GUI surface.
        self.assertIn("renderShifterStudio", js)
        self.assertIn("loadShifterStudio", js)

    def test_studio_catalog_is_the_backend_twenty_module_catalog(self) -> None:
        from launcher.shifter_manager import get_shifter_catalog

        catalog = get_shifter_catalog()
        ids = [m["id"] for m in catalog["modules"]]
        self.assertEqual(len(ids), 45)
        self.assertEqual(len(set(ids)), 45)

        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        # The renderer must be catalog-driven, not driven by a hard-coded list.
        self.assertIn("data.catalog?.modules || []", js)
        self.assertNotIn("SHIFT_GUI_PRESETS", js, "presets must come from the backend catalog")

        labels = re.search(r"const SHIFTER_PREVIEW_LABELS = \{(.*?)\n\};", js, re.S)
        self.assertIsNotNone(labels)
        hud_ids = [m["id"] for m in catalog["modules"] if m.get("hud")]
        labelled = set(re.findall(r"^\s*([a-z_0-9]+):", labels.group(1), re.M))
        # `keystrokes` renders a WASD mini-keyboard instead of a text label.
        missing = sorted(set(hud_ids) - labelled - {"keystrokes"})
        self.assertEqual(missing, [], f"HUD modules missing a preview label: {missing}")


class TestReleaseVersionMetadata(unittest.TestCase):
    def test_windows_pe_resource_matches_the_launcher_version(self) -> None:
        from launcher import __version__

        major, minor, patch = __version__.split(".")
        pe = (ROOT / "installer" / "version_info.txt").read_text(encoding="utf-8")
        self.assertIn(f"filevers=({major}, {minor}, {patch}, 0)", pe,
                      "Windows PE file version must match launcher.__version__")
        self.assertIn(f"prodvers=({major}, {minor}, {patch}, 0)", pe)
        self.assertIn(f"StringStruct('FileVersion', '{__version__}.0')", pe)
        self.assertIn(f"StringStruct('ProductVersion', '{__version__}')", pe)

        nsi = (ROOT / "installer" / "AstrenClientSetup.nsi").read_text(encoding="utf-8")
        self.assertIn(f'VIProductVersion "{__version__}.0"', nsi)

        spec = (ROOT / "AstrenClient.spec").read_text(encoding="utf-8")
        self.assertIn(f'"{__version__}"', spec)

    def test_no_stale_v24_labels_in_shipped_sources(self) -> None:
        for rel in (
            "ui/app.js",
            "build.sh",
            "launcher/discord_rpc.py",
            "installer/version_info.txt",
        ):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("2.4.0", text, f"{rel} still ships version 2.4.0")
            self.assertNotIn("v2.4", text, f"{rel} still claims v2.4")


class TestUiBackendEventParity(unittest.TestCase):
    def test_logs_batch_is_declared_on_both_sides(self) -> None:
        app_src = (ROOT / "app.py").read_text(encoding="utf-8")
        js_src = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn('_emit_event("logs_batch"', app_src)
        self.assertIn('eventName === "logs_batch"', js_src)


if __name__ == "__main__":
    unittest.main()
