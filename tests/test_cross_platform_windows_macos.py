"""Automated cross-platform Windows & macOS reliability tests (runs on Linux too)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


class TestCrossPlatformWindowsMacOS(unittest.TestCase):
    """Catch Windows & macOS packaging, runtime, and CI regressions on Linux before release."""

    def test_pyinstaller_spec_bundles_windows_webview2_and_macos_cocoa_properly(self) -> None:
        spec = (ROOT / "AstrenClient.spec").read_text(encoding="utf-8")
        # Windows pywebview + pythonnet + WebView2 DLL collection
        self.assertIn("_windows_webview_payload", spec)
        self.assertIn("collect_data_files", spec)
        self.assertIn("collect_dynamic_libs", spec)
        for mod in (
            "webview.platforms.edgechromium",
            "webview.platforms.winforms",
            "pythonnet",
            "clr_loader",
            "bottle",
            "proxy_tools",
        ):
            self.assertIn(f'"{mod}"', spec, f"Missing Windows hiddenimport in AstrenClient.spec: {mod}")

        # macOS Cocoa hiddenimports + proper onedir COLLECT -> BUNDLE for Apple Silicon codesign
        for mod in (
            "webview.platforms.cocoa",
            "objc",
            "Foundation",
            "AppKit",
            "WebKit",
            "Quartz",
            "PyObjCTools.AppHelper",
        ):
            self.assertIn(f'"{mod}"', spec, f"Missing macOS hiddenimport in AstrenClient.spec: {mod}")
        self.assertIn("exclude_binaries=True", spec)
        self.assertIn("coll = COLLECT(", spec)
        self.assertIn("BUNDLE(\n        coll,", spec)

        # Linux-only WebKit2GTK runtime hook must not execute on Windows or macOS
        self.assertIn('runtime_hooks=["hooks/rth_webkit.py"] if is_linux else []', spec)

    def test_nsis_installer_uses_compile_time_file_checks(self) -> None:
        nsi = (ROOT / "installer" / "AstrenClientSetup.nsi").read_text(encoding="utf-8")
        self.assertIn('!if /FileExists "..\\bin\\astren-core.exe"', nsi)
        self.assertIn('!if /FileExists "..\\LICENSE"', nsi)
        self.assertNotIn('IfFileExists "..\\bin\\astren-core.exe"', nsi)
        self.assertNotIn('IfFileExists "..\\LICENSE"', nsi)

    def test_app_smoke_test_cli_passes(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "app.py"), "--smoke-test"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"Smoke test failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}")
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(payload.get("ok"), f"Smoke test payload not ok: {payload}")
        self.assertEqual(payload["checks"].get("ui_assets"), "ok")
        self.assertEqual(payload["checks"].get("shifter_modules"), 45)

    def test_frozen_windowed_stdio_guard_handles_none_streams(self) -> None:
        import app as obsidian_app

        with (
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(sys, "stdout", None),
            mock.patch.object(sys, "stderr", None),
        ):
            log_path = obsidian_app._ensure_frozen_stdio()
            try:
                self.assertIsNotNone(sys.stdout)
                self.assertIsNotNone(sys.stderr)
                print("frozen-stdio-ok", flush=True)
            finally:
                for stream in (sys.stdout, sys.stderr):
                    if stream is not None and not stream.closed:
                        try:
                            stream.close()
                        except Exception:
                            pass
            if log_path is not None:
                self.assertEqual(log_path.name, "launcher-boot.log")

    def test_simulated_windows_and_macos_runtime_env_configuration(self) -> None:
        import app as obsidian_app

        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.dict(os.environ, {}, clear=True),
        ):
            obsidian_app._configure_windows_and_macos_runtime()
            self.assertEqual(os.environ.get("OBJC_DISABLE_INITIALIZE_FORK_SAFETY"), "YES")
            self.assertEqual(os.environ.get("NSAppSleepDisabled"), "YES")
            self.assertEqual(os.environ.get("PYWEBVIEW_GUI"), "cocoa")

        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.dict(os.environ, {}, clear=True),
        ):
            obsidian_app._configure_windows_and_macos_runtime()
            self.assertIn("--enable-gpu-rasterization", os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", ""))

    def test_github_workflows_enforce_native_windows_and_macos_smoke_tests(self) -> None:
        for wf_name in ("build-appimage.yml", "zip-to-release.yml"):
            wf = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
            self.assertIn("runs-on: windows-latest", wf, f"{wf_name} missing windows-latest")
            self.assertIn("runs-on: macos-latest", wf, f"{wf_name} missing macos-latest")
            self.assertIn("AstrenClient.exe", wf, f"{wf_name} missing Windows EXE build")
            self.assertIn("--smoke-test", wf, f"{wf_name} missing compiled-binary --smoke-test gate")
            self.assertIn("AstrenClient.app/Contents/MacOS/AstrenClient --smoke-test", wf)


if __name__ == "__main__":
    unittest.main()
