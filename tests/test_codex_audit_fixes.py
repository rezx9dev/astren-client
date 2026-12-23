"""Adversarial regression tests verifying all 12 Codex audit fixes + NVIDIA Nvidium config."""

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import app as app_mod
from launcher import fps_optimizer, updater
from launcher.config import ConfigStore
from launcher.engine import LauncherEngine


class TestCodexAuditFixes(unittest.TestCase):
    def test_01_updater_rejects_missing_sha256_and_foreign_repo_urls(self):
        # Foreign GitHub repo must be rejected
        with self.assertRaises(ValueError):
            updater.apply_launcher_update(
                "https://github.com/evil/repo/releases/download/v1/x.AppImage",
                "x.AppImage",
                expected_sha256="a" * 64,
            )
        # Missing SHA-256 on official repo URL must be rejected
        with self.assertRaises(ValueError):
            updater.apply_launcher_update(
                "https://github.com/rezx9dev/astren-client/releases/download/v2.4/AstrenClient.AppImage",
                "AstrenClient.AppImage",
                expected_sha256="",
            )
        # Invalid short SHA-256 must be rejected
        with self.assertRaises(ValueError):
            updater.apply_launcher_update(
                "https://github.com/rezx9dev/astren-client/releases/download/v2.4/AstrenClient.AppImage",
                "AstrenClient.AppImage",
                expected_sha256="not-a-hash",
            )

    def test_02_shift_gui_hard_lock_bridge_cli_and_spec(self):
        bridge = app_mod.LauncherBridge()
        res_get = bridge.get_shift_gui_config()
        res_save = bridge.save_shift_gui_config({"enabled": True})
        # v1.0 replaces dormant legacy Java agent with clean-room MIT AstrenShifter
        self.assertFalse(res_get.get("locked"))
        self.assertIn("catalog", res_get)
        self.assertFalse(res_save.get("locked"))
        self.assertTrue(res_save.get("ok"))

        app_src = Path("app.py").read_text(encoding="utf-8")
        self.assertNotIn("--shift-overlay", app_src)
        self.assertNotIn('"auto_install": True', app_src)

        spec_src = Path("AstrenClient.spec").read_text(encoding="utf-8")
        self.assertNotIn("launcher.shift_overlay", spec_src)
        self.assertNotIn('("launcher/assets", "launcher/assets")', spec_src)

    def test_03_borderless_default_false_and_no_60plus_claim(self):
        with tempfile.TemporaryDirectory() as td:
            store = ConfigStore(Path(td) / "config.json")
            self.assertFalse(store.get("game.borderless_fullscreen"))
        html = Path("ui/index.html").read_text(encoding="utf-8")
        self.assertNotIn("Unlock 60+ FPS", html)

    def test_04_mod_configs_only_installed_and_backups_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            (gdir / "mods").mkdir()
            (gdir / "mods" / "sodium-fabric-0.6.jar").write_bytes(b"jar")
            (gdir / "mods" / "nvidium-0.3.jar").write_bytes(b"jar")

            res = fps_optimizer.tune_performance_mod_configs(
                gdir, overwrite=False, gpu_vendor="nvidia", gpu_class="dedicated_high", only_installed=True
            )
            written = set(res["files"])
            self.assertIn("sodium-options.json", written)
            self.assertIn("nvidium-config.json", written)
            self.assertNotIn("vulkanmod_settings.json", written)

            # User edits sodium-options.json -> overwrite=False must NOT clobber it
            sodium_p = gdir / "config" / "sodium-options.json"
            sodium_p.write_text('{"user_custom": true}', encoding="utf-8")
            fps_optimizer.tune_performance_mod_configs(gdir, overwrite=False, only_installed=True)
            self.assertIn("user_custom", sodium_p.read_text(encoding="utf-8"))

            # When overwrite=True, both .orig.bak and .bak are created
            fps_optimizer.tune_performance_mod_configs(gdir, overwrite=True, only_installed=True)
            self.assertTrue((gdir / "config" / "sodium-options.json.orig.bak").is_file())
            self.assertTrue((gdir / "config" / "sodium-options.json.bak").is_file())

    def test_05_world_ops_blocked_while_minecraft_running(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = ConfigStore(Path(td) / "config.json")
            eng = LauncherEngine(cfg, MagicMock(), MagicMock())
            fake_proc = MagicMock()
            fake_proc.poll.return_value = None  # still running
            eng._active_process = fake_proc

            with self.assertRaises(RuntimeError):
                eng.backup_world("Survival")
            with self.assertRaises(RuntimeError):
                eng.duplicate_world("Survival")
            with self.assertRaises(RuntimeError):
                eng.delete_world("Survival")

    def test_06_public_config_redacts_api_keys(self):
        pub = app_mod._public_config({
            "accounts": [{"username": "Steve", "access_token": "SECRET_TOK", "refresh_token": "SECRET_REF"}],
            "api_keys": {
                "curseforge_api_key": "CF_SUPER_SECRET",
                "modrinth_api_key": "MR_SUPER_SECRET",
                "microsoft_client_id": "MS_CLIENT_ID",
            },
        })
        self.assertNotIn("access_token", pub["accounts"][0])
        self.assertEqual(pub["api_keys"]["curseforge_api_key"], "")
        self.assertEqual(pub["api_keys"]["modrinth_api_key"], "")
        self.assertTrue(pub["api_keys"]["curseforge_api_key_configured"])
        self.assertTrue(pub["api_keys"]["modrinth_api_key_configured"])

    def test_07_linux_preserves_vrr_and_wayland_in_auto_mode(self):
        clean_env = {k: v for k, v in os.environ.items() if k not in ("SDL_VIDEODRIVER", "GLFW_PLATFORM")}
        clean_env["WAYLAND_DISPLAY"] = "wayland-0"
        with patch.dict(os.environ, clean_env, clear=True), patch.object(fps_optimizer, "_detect_nvidia_driver_major", return_value=550):
            _cmd, env, _boosts = fps_optimizer.build_linux_launch_env_and_cmd(["java"], display_backend="auto", force_linux=True)
            self.assertNotIn("__GL_GSYNC_ALLOWED", env)
            self.assertNotIn("__GL_VRR_ALLOWED", env)
            # Without legacy NVIDIA (<=470), auto mode must not force SDL_VIDEODRIVER=x11
            self.assertNotEqual(env.get("SDL_VIDEODRIVER"), "x11")

    def test_08_nvidium_config_in_rust_and_python_zero_unwrap(self):
        rs_mod = Path("rust_core/src/mod_configs.rs").read_text(encoding="utf-8")
        self.assertIn("nvidium-config.json", rs_mod)
        for rs_file in Path("rust_core/src").glob("*.rs"):
            self.assertNotIn(".unwrap()", rs_file.read_text(encoding="utf-8"))

    def test_09_pre_update_backup_zip_is_0600_on_posix(self):
        if os.name != "nt":
            with tempfile.TemporaryDirectory() as td:
                fake_cfg = Path(td) / "config.json"
                fake_cfg.write_text('{"secret": 1}', encoding="utf-8")
                with patch.object(updater, "BACKUPS_DIR", Path(td) / "backups"), patch.object(updater, "CONFIG_PATH", fake_cfg):
                    zpath = updater.backup_user_config_before_update()
                    mode = stat.S_IMODE(zpath.stat().st_mode)
                    self.assertEqual(mode, 0o600)


    def test_10_updater_blocks_path_traversal_urls(self):
        self.assertFalse(
            updater._is_allowed_release_url(
                "https://github.com/rezx9dev/astren-client/releases/download/../../../evil/repo/x.AppImage"
            )
        )
        self.assertTrue(
            updater._is_allowed_release_url(
                "https://github.com/rezx9dev/astren-client/releases/download/v2.4.1/AstrenClient.AppImage"
            )
        )

    def test_11_hidden_shiftgui_section_removed_from_html(self):
        html = Path("ui/index.html").read_text(encoding="utf-8")
        self.assertNotIn('id="tab-shiftgui"', html)

    def test_12_import_world_blocked_while_running(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = ConfigStore(Path(td) / "config.json")
            eng = LauncherEngine(cfg, MagicMock(), MagicMock())
            fake_proc = MagicMock()
            fake_proc.poll.return_value = None
            eng._active_process = fake_proc
            with self.assertRaises(RuntimeError):
                eng.import_world_zip(str(Path(td) / "world.zip"))

    def test_13_linux_respects_disable_vsync_false(self):
        _cmd, env, _boosts = fps_optimizer.build_linux_launch_env_and_cmd(
            ["java"], force_linux=True, disable_vsync=False
        )
        self.assertNotIn("vblank_mode", env)
        self.assertNotIn("__GL_SYNC_TO_VBLANK", env)
        self.assertNotIn("MESA_VK_WSI_PRESENT_MODE", env)

    def test_14_rust_bridge_default_auto_install_is_false(self):
        import inspect
        from launcher.rust_bridge import ensure_rust_core_ready
        sig = inspect.signature(ensure_rust_core_ready)
        self.assertIs(sig.parameters["auto_install"].default, False)


    def test_spec_does_not_exclude_runtime_http_modules(self):
        spec_text = (Path(__file__).resolve().parent.parent / "AstrenClient.spec").read_text(encoding="utf-8")
        for required_mod in ('"http.server"', '"wsgiref"', '"distutils"'):
            self.assertNotIn(required_mod, spec_text)



    def test_ui_lightweight_no_heavy_blur_and_game_running_guard(self):
        css = (Path(__file__).resolve().parent.parent / "ui" / "styles.css").read_text(encoding="utf-8")
        self.assertNotIn("backdrop-filter: blur(", css)
        self.assertIn("body.game-running *", css)



    def test_fullscreen_60fps_lock_prevention(self):
        from launcher.fps_optimizer import configure_windows_gpu_and_fullscreen, tune_performance_mod_configs
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            tune_performance_mod_configs(gdir, overwrite=True)
            dyn = json.loads((gdir / "config" / "dynamic_fps.json").read_text(encoding="utf-8"))
            self.assertEqual(dyn["states"]["hovered"]["frame_rate_target"], 60)
        env = {}
        configure_windows_gpu_and_fullscreen("/usr/bin/java", env)
        self.assertEqual(env.get("SHIM_MCCOMPAT"), "0x800000001")
        self.assertEqual(env.get("SDL_VIDEO_VSYNC"), "0")



    def test_macos_jvm_updater_and_spec_support(self):
        from unittest.mock import patch
        from launcher.fps_optimizer import build_optimized_jvm_args
        from launcher.updater import _select_platform_asset
        with patch("launcher.fps_optimizer.is_windows", return_value=False),              patch("launcher.fps_optimizer.is_macos", return_value=True),              patch("launcher.fps_optimizer.rust_build_jvm_args", return_value=None):
            flags = build_optimized_jvm_args("obsidian_ultra", 21, 1024, 4096)
            self.assertIn("-XstartOnFirstThread", flags)
            self.assertIn("-Xdock:name=Astren Client", flags)
        assets = [
            {"name": "AstrenClient-x86_64.AppImage"},
            {"name": "AstrenClient-2.4.0-macOS-arm64.dmg"},
            {"name": "AstrenClient-2.4.0-macOS-x86_64.dmg"},
        ]
        self.assertEqual(_select_platform_asset(assets, is_win=False, is_mac=True, mac_arch="arm64")["name"], "AstrenClient-2.4.0-macOS-arm64.dmg")
        self.assertEqual(_select_platform_asset(assets, is_win=False, is_mac=True, mac_arch="x86_64")["name"], "AstrenClient-2.4.0-macOS-x86_64.dmg")
        spec_text = (Path(__file__).resolve().parent.parent / "AstrenClient.spec").read_text(encoding="utf-8")
        self.assertIn("BUNDLE(", spec_text)



    def test_macos_apple_silicon_gpu_clipboard_homebrew_and_env(self):
        from launcher.hardware_tuner import detect_gpu_info
        from launcher.fps_optimizer import configure_macos_launch_env
        m3_max = detect_gpu_info("Apple M3 Max GPU")
        self.assertEqual(m3_max["vendor"], "apple")
        self.assertEqual(m3_max["gpu_class"], "dedicated_high")
        self.assertFalse(m3_max["supports_nvidium"])
        m2 = detect_gpu_info("Apple M2 GPU")
        self.assertEqual(m2["gpu_class"], "dedicated_mid")
        env = configure_macos_launch_env({})
        self.assertEqual(env.get("OBJC_DISABLE_INITIALIZE_FORK_SAFETY"), "YES")
        self.assertEqual(env.get("MTL_HUD_ENABLED"), "0")
        app_src = (Path(__file__).resolve().parent.parent / "app.py").read_text(encoding="utf-8")
        self.assertIn("pbcopy", app_src)
        jm_src = (Path(__file__).resolve().parent.parent / "launcher" / "java_manager.py").read_text(encoding="utf-8")
        self.assertIn("/opt/homebrew/opt", jm_src)



    def test_extra_fps_jvm_jni_netty_and_culling(self):
        from launcher.fps_optimizer import build_optimized_jvm_args, tune_performance_mod_configs
        flags = build_optimized_jvm_args("obsidian_ultra", 21, 1024, 4096)
        self.assertNotIn("-XX:+UseFastJNIAccessors", flags)
        self.assertNotIn("-Dio.netty.buffer.checkBounds=false", flags)
        self.assertNotIn("-Dio.netty.buffer.checkAccessible=false", flags)
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            tune_performance_mod_configs(gdir, overwrite=True)
            ec = json.loads((gdir / "config" / "entityculling.json").read_text(encoding="utf-8"))
            self.assertEqual(ec["sleepDelay"], 1)
            se = json.loads((gdir / "config" / "sodium-extra-options.json").read_text(encoding="utf-8"))
            self.assertFalse(se["particle_settings"]["smoke"])
            self.assertFalse(se["particle_settings"]["portal"])


if __name__ == "__main__":
    unittest.main()
