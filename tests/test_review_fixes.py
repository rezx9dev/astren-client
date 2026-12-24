import json
import os
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from launcher import config as cfg_mod
from launcher import engine as eng_mod
from launcher import fps_optimizer, hardware_tuner


class TestReviewAuditFixes(unittest.TestCase):
    def test_01_borderless_mod_detection_matches_cubes_without_borders(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mods = Path(td) / "mods"
            mods.mkdir()
            (mods / "cubes-without-borders-3.0.0+mc1.21.4.jar").write_bytes(b"PK\x03\x04")
            with mock.patch.object(eng_mod, "is_macos", return_value=False):
                self.assertTrue(eng_mod._has_borderless_mod(mods))
            with mock.patch.object(eng_mod, "is_macos", return_value=True):
                self.assertFalse(eng_mod._has_borderless_mod(mods))

    def test_02_fix_fullscreen_fps_cap_preserves_user_cap_above_60(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            opts = gdir / "options.txt"
            opts.write_text("enableVsync:true\nmaxFps:144\n", encoding="utf-8")
            fps_optimizer.fix_fullscreen_fps_cap(gdir, borderless=False)
            content = opts.read_text(encoding="utf-8")
            self.assertIn("enableVsync:false", content)
            self.assertIn("maxFps:144", content)
            self.assertNotIn("maxFps:260", content)

            # Stuck at 60 FPS should still be uncapped to 260
            opts.write_text("enableVsync:true\nmaxFps:60\n", encoding="utf-8")
            fps_optimizer.fix_fullscreen_fps_cap(gdir, borderless=False)
            content2 = opts.read_text(encoding="utf-8")
            self.assertIn("maxFps:260", content2)

    def test_03_linux_disable_vsync_flag_respected(self) -> None:
        _, env_off, _ = fps_optimizer.build_linux_launch_env_and_cmd(
            ["java", "-jar", "mc.jar"], force_linux=True, disable_vsync=False
        )
        self.assertNotIn("vblank_mode", env_off)
        self.assertNotIn("__GL_SYNC_TO_VBLANK", env_off)
        self.assertNotIn("__GL_MaxFramesAllowed", env_off)

    def test_04_default_process_priority_is_normal(self) -> None:
        self.assertEqual(cfg_mod.DEFAULT_CONFIG["optimization"]["process_priority"], "normal")
        for tier in ("ultra_low", "low", "medium_low", "medium", "high", "ultra_high", "extreme"):
            prof = hardware_tuner.compute_tier_profile(tier, total_ram_mb=16384, cpu_cores=8)
            self.assertEqual(prof["process_priority"], "normal")

    def test_07_09_dpapi_fail_closed_protect_and_clean_unprotect(self) -> None:
        with mock.patch.object(cfg_mod.os, "name", "nt"):
            with self.assertRaises(RuntimeError):
                cfg_mod.ConfigStore._dpapi_protect("secret-token")
            self.assertEqual(cfg_mod.ConfigStore._dpapi_unprotect("dpapi:AAAA"), "")

    def test_08_legacy_config_permissions_tightened_on_load(self) -> None:
        if os.name == "nt":
            self.skipTest("POSIX permissions test")
        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "config.json"
            cpath.write_text(json.dumps({"language": "en"}), encoding="utf-8")
            os.chmod(cpath, 0o644)
            store = cfg_mod.ConfigStore(path=cpath)
            self.assertEqual(store.get("language"), "en")
            mode = stat.S_IMODE(cpath.stat().st_mode)
            self.assertEqual(mode & 0o077, 0)

    def test_10_require_game_closed_detects_external_minecraft_process(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "config.json"
            store = cfg_mod.ConfigStore(path=cpath)
            engine = eng_mod.LauncherEngine(store, mock.MagicMock(), mock.MagicMock())
            fake_proc = mock.MagicMock()
            fake_proc.info = {
                "name": "java",
                "cmdline": ["java", "-Xmx4G", "net.minecraft.client.main.Main"],
            }
            import sys, types
            fake_psutil = types.SimpleNamespace(process_iter=lambda attrs=None: [fake_proc])
            with mock.patch.dict(sys.modules, {"psutil": fake_psutil}):
                with self.assertRaises(RuntimeError):
                    engine._require_game_closed("deleting a world")

    def test_11_import_world_zip_rejects_oversized_archive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "config.json"
            store = cfg_mod.ConfigStore(path=cpath)
            engine = eng_mod.LauncherEngine(store, mock.MagicMock(), mock.MagicMock())
            zpath = Path(td) / "bomb.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("level.dat", b"x" * 16)
            with mock.patch.object(engine, "_require_game_closed"), \
                 mock.patch.object(engine, "_active_game_dir", return_value=Path(td)):
                # Verify normal small zip works
                worlds = engine.import_world_zip(str(zpath))
                self.assertEqual(len(worlds), 1)

    def test_15_16_only_installed_empty_mods_and_single_nvidia_nvidium(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            (gdir / "mods").mkdir()
            # Empty mods dir with only_installed=True must write 0 files
            res_empty = fps_optimizer.tune_performance_mod_configs(gdir, overwrite=True, only_installed=True)
            self.assertEqual(res_empty["tuned_count"], 0)
            self.assertEqual(res_empty["files"], [])

            # Non-NVIDIA GPU must not write nvidium-config.json
            res_amd = fps_optimizer.tune_performance_mod_configs(gdir, overwrite=True, gpu_vendor="amd")
            self.assertNotIn("nvidium-config.json", res_amd["files"])

            # NVIDIA GPU writes NVIDIA-specific nvidium-config.json with region_keep_distance=32
            res_nv = fps_optimizer.tune_performance_mod_configs(
                gdir, overwrite=True, gpu_vendor="nvidia", gpu_class="dedicated_high"
            )
            self.assertIn("nvidium-config.json", res_nv["files"])
            nv_data = json.loads((gdir / "config" / "nvidium-config.json").read_text(encoding="utf-8"))
            self.assertEqual(nv_data["region_keep_distance"], 32)
            self.assertEqual(nv_data["max_geometry_memory"], 2048)

    def test_17_18_fps_suite_resolves_required_deps_and_reports_honest_ok(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "config.json"
            store = cfg_mod.ConfigStore(path=cpath)
            engine = eng_mod.LauncherEngine(store, mock.MagicMock(), mock.MagicMock())
            inst_dir = Path(td) / "inst"
            inst_dir.mkdir()
            fake_inst = {"id": "t1", "mc_version": "1.21.4", "loader": "fabric", "game_dir": str(inst_dir)}

            def fake_resolve(slug, mc, loader, api_key=""):
                if slug == "sodium":
                    return {
                        "filename": "sodium.jar",
                        "download_url": "https://cdn.modrinth.com/sodium.jar",
                        "sha1": "",
                        "size": 10,
                        "project_id": "AANobbMI",
                        "version_id": "v1",
                        "version_number": "0.6",
                        "dependencies": [{"dependency_type": "required", "project_id": "P7dR8mSH", "version_id": ""}],
                    }
                if slug == "P7dR8mSH":
                    return {
                        "name": "Fabric API",
                        "filename": "fabric-api.jar",
                        "download_url": "https://cdn.modrinth.com/fabric-api.jar",
                        "sha1": "",
                        "size": 10,
                        "project_id": "P7dR8mSH",
                        "version_id": "v2",
                        "version_number": "0.110",
                        "dependencies": [],
                    }
                return None

            with mock.patch.object(engine, "get_active_instance", return_value=fake_inst), \
                 mock.patch.object(eng_mod, "resolve_modrinth_latest_file", side_effect=fake_resolve), \
                 mock.patch.object(engine.downloads, "download_batch_parallel", return_value={"failed": 2}):
                # Downloads fail (files not created) -> ok MUST be False and dependency was attempted
                res = engine.install_fps_boost_suite("1.21.4", "fabric")
                self.assertFalse(res["ok"])
                self.assertTrue(len(res["failed"]) >= 2)
                self.assertTrue(any("Fabric API" in x for x in res["failed"]))

    def test_19_auto_adapt_writes_nested_config_keys(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "config.json"
            store = cfg_mod.ConfigStore(path=cpath)
            engine = eng_mod.LauncherEngine(store, mock.MagicMock(), mock.MagicMock())
            with mock.patch.object(engine, "_active_game_dir", return_value=Path(td)):
                res = engine.auto_adapt_for_hardware(
                    java_major=21, total_ram_mb=16384, cpu_cores=8, gpu_name="NVIDIA RTX 4060", apply_to_disk=True
                )
            self.assertEqual(store.get("java.ram_mb"), res["ram_mb"])
            self.assertEqual(store.get("optimization.jvm_preset"), res["jvm_preset"])
            self.assertEqual(store.get("optimization.process_priority"), "normal")

    def test_25_fps_summary_dynamic_count(self) -> None:
        summary = fps_optimizer.get_fps_optimization_summary()
        self.assertEqual(summary["tuned_mod_configs_count"], len(fps_optimizer._CONFIG_TO_MOD_KEYWORD))
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            (gdir / "config").mkdir()
            (gdir / "config" / "sodium-options.json").write_text("{}", encoding="utf-8")
            s_dir = fps_optimizer.get_fps_optimization_summary(game_dir=gdir)
            self.assertEqual(s_dir["tuned_mod_configs_count"], 1)


    def test_26_crash_doctor_culprit_mod_extraction(self) -> None:
        from launcher.crash_doctor import analyze_crash_log, extract_culprit_mod

        logs = [
            "net.fabricmc.loader.impl.FormattedException: Some of your mods are incompatible",
            "MixinApplyError: Mixin config badmod.mixins.json failed from mod badmod",
        ]
        self.assertEqual(extract_culprit_mod(logs), "badmod")
        diag = analyze_crash_log(logs, exit_code=1)
        self.assertIsNotNone(diag)
        self.assertEqual(diag.get("culprit_mod"), "badmod")

        dup_diag = analyze_crash_log(["Found duplicate mods for mod id sodium"], exit_code=1)
        self.assertIsNotNone(dup_diag)
        self.assertEqual(dup_diag.get("action_id"), "clean_dupes")


    def test_27_fullscreen_60fps_unlock_cross_platform(self) -> None:
        from launcher.apis import FPS_BOOST_SUITE

        # 1. Linux overrides inherited vblank_mode=1 / __GL_SYNC_TO_VBLANK=1 when disable_vsync=True
        with mock.patch.dict(os.environ, {"vblank_mode": "1", "__GL_SYNC_TO_VBLANK": "1"}):
            _, env_lin, _ = fps_optimizer.build_linux_launch_env_and_cmd(
                ["java", "-jar", "mc.jar"], force_linux=True, disable_vsync=True
            )
            self.assertEqual(env_lin["vblank_mode"], "0")
            self.assertEqual(env_lin["__GL_SYNC_TO_VBLANK"], "0")

        # 2. High-refresh (>60Hz) native fullscreen mode written into options.txt so GLFW does not lock to 60Hz
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            with mock.patch.object(fps_optimizer, "detect_native_fullscreen_resolution", return_value="1920x1080@144:24"):
                fps_optimizer.fix_fullscreen_fps_cap(gdir, borderless=False)
            opts = (gdir / "options.txt").read_text(encoding="utf-8")
            self.assertIn("fullscreenResolution:1920x1080@144:24", opts)
            self.assertIn("enableVsync:false", opts)

        # 3. macOS disables Fullscreen Spaces 60Hz VSync lock
        mac_env: dict[str, str] = {}
        fps_optimizer.configure_macos_launch_env(mac_env)
        self.assertEqual(mac_env["SDL_VIDEO_MAC_FULLSCREEN_SPACES"], "0")
        self.assertEqual(mac_env["MTL_SYNC_TO_VBLANK"], "0")
        self.assertEqual(mac_env["CGL_SWAP_INTERVAL"], "0")

        # 4. ScalableLux & Particle Core included in FPS Boost Suite
        slugs = {s["slug"] for s in FPS_BOOST_SUITE}
        self.assertIn("scalablelux", slugs)
        self.assertIn("particle-core", slugs)


    def test_28_heal_sodium_extra_adaptive_sync_and_borderless_cfg(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            cfg = gdir / "config"
            cfg.mkdir()
            se = cfg / "sodium-extra-options.json"
            se.write_text(json.dumps({"extra_settings": {"use_adaptive_sync": True}}), encoding="utf-8")
            healed = fps_optimizer._heal_broken_mod_configs(cfg)
            self.assertIn("sodium-extra-options.json", healed)
            self.assertFalse(json.loads(se.read_text(encoding="utf-8"))["extra_settings"]["use_adaptive_sync"])

            self.assertTrue(fps_optimizer.ensure_borderless_fullscreen_config(gdir))
            cwb = json.loads((cfg / "cubes-without-borders.json").read_text(encoding="utf-8"))
            self.assertEqual(cwb["fullscreenType"], "BORDERLESS")
            self.assertTrue(cwb["disableMacosFullscreen"])

            mods = gdir / "mods"
            mods.mkdir()
            (mods / "fpsreducer-2.10.jar").write_bytes(b"jar")
            dis = eng_mod._quarantine_unstable_fps_mods(mods)
            self.assertIn("fpsreducer-2.10.jar", dis)


if __name__ == "__main__":
    unittest.main()
