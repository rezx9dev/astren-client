"""Comprehensive tests for Astren Client ULTRA-PERF Deep Calibration Engine."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from launcher.config import ConfigStore
from launcher.ultra_perf import (
    compute_ultra_perf_plan,
    probe_deep_hardware_and_software,
    run_ultra_perf_calibration,
)


class _DummyEngine:
    def __init__(self, root: Path) -> None:
        self._config = ConfigStore(root / "config.json")
        self._game_dir = root / "game"
        self._game_dir.mkdir(parents=True, exist_ok=True)

    def get_active_instance(self) -> dict:
        return {
            "id": "test-inst",
            "mc_version": "1.21.4",
            "loader": "fabric",
            "game_dir": str(self._game_dir),
        }


class TestUltraPerfEngine(unittest.TestCase):
    def test_probe_deep_hardware_and_software_structure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            (gdir / "mods").mkdir()
            (gdir / "mods" / "exordium-1.2.jar").write_bytes(b"jar")
            probe = probe_deep_hardware_and_software(game_dir=gdir, quick=True)
            self.assertIn(probe["os"], ("linux", "windows", "macos"))
            self.assertGreaterEqual(probe["cpu"]["logical_cores"], 1)
            self.assertGreater(probe["cpu"]["ops_per_ms"], 0)
            self.assertGreaterEqual(probe["ram"]["total_mb"], 2048)
            self.assertIn("exordium-1.2.jar", probe["mods_audit"]["unstable_found"])

    def test_solver_potato_vs_high_vs_apple_silicon_invariants(self) -> None:
        potato_probe = {
            "os": "windows",
            "cpu": {"logical_cores": 2, "cpu_bench_score": 25},
            "ram": {"total_mb": 4096, "available_mb": 2048},
            "gpu": {"vendor": "intel", "gpu_class": "integrated", "supports_persistent_mapping": False, "supports_async_allocator": False},
            "storage": {"is_ssd": False},
            "macos": {},
        }
        p_low = compute_ultra_perf_plan(potato_probe, java_major=21)
        self.assertEqual(p_low["tier"], "potato")
        self.assertEqual(p_low["jvm_preset"], "extreme_fps")
        self.assertLessEqual(p_low["ram_max_mb"], 2560)
        self.assertFalse(p_low["use_persistent_mapping"])
        self.assertFalse(p_low["use_no_error_gl_context"])
        self.assertEqual(p_low["chunk_memory_allocator"], "SWAP")

        high_probe = {
            "os": "windows",
            "cpu": {"logical_cores": 16, "cpu_bench_score": 95},
            "ram": {"total_mb": 32768, "available_mb": 24576},
            "gpu": {"vendor": "nvidia", "gpu_class": "dedicated_high", "supports_persistent_mapping": True, "supports_async_allocator": True},
            "storage": {"is_ssd": True},
            "macos": {},
        }
        p_high = compute_ultra_perf_plan(high_probe, java_major=21)
        self.assertEqual(p_high["tier"], "enthusiast")
        self.assertEqual(p_high["jvm_preset"], "astren_cloor")
        self.assertEqual(p_high["ram_max_mb"], 8192)
        self.assertTrue(p_high["use_persistent_mapping"])
        self.assertFalse(p_high["use_no_error_gl_context"])
        self.assertIn("cubes-without-borders", p_high["recommended_mods"])

        mac_probe = {
            "os": "macos",
            "cpu": {"logical_cores": 10, "cpu_bench_score": 90},
            "ram": {"total_mb": 16384, "available_mb": 10240},
            "gpu": {"vendor": "apple", "gpu_class": "apple_silicon", "supports_persistent_mapping": False, "supports_async_allocator": False},
            "storage": {"is_ssd": True},
            "macos": {"apple_silicon": True, "model": "MacBook Pro"},
        }
        p_mac = compute_ultra_perf_plan(mac_probe, java_major=21)
        self.assertEqual(p_mac["tier"], "apple_silicon")
        self.assertFalse(p_mac["use_persistent_mapping"])
        self.assertFalse(p_mac["use_no_error_gl_context"])
        self.assertEqual(p_mac["chunk_memory_allocator"], "SWAP")
        self.assertTrue(p_mac["reduce_resolution_on_mac"])
        self.assertNotIn("cubes-without-borders", p_mac["recommended_mods"])

    def test_full_ultra_perf_calibration_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            eng = _DummyEngine(root)
            mods = eng._game_dir / "mods"
            mods.mkdir()
            (mods / "exordium-1.2.jar").write_bytes(b"bad")
            (mods / "sodium-0.6.jar").write_bytes(b"ok")

            events = []
            report = run_ultra_perf_calibration(
                eng,
                progress_cb=lambda s, p, d: events.append((s, p, d)),
                install_mods=False,
                quick_bench=True,
            )
            self.assertTrue(report["ok"])
            self.assertTrue(report["enabled"])
            self.assertTrue(eng._config.get("optimization.ultra_perf_enabled"))
            self.assertEqual(events[-1][1], 100)
            self.assertIn("exordium-1.2.jar", report["applied"]["quarantined_mods"])
            self.assertTrue((mods / "exordium-1.2.jar.disabled").exists())
            self.assertTrue((eng._game_dir / "options.txt").exists())
            opts = (eng._game_dir / "options.txt").read_text(encoding="utf-8")
            self.assertIn("enableVsync:false", opts)
            self.assertIn("maxFps:260", opts)
            sod = json.loads((eng._game_dir / "config" / "sodium-options.json").read_text(encoding="utf-8"))
            self.assertFalse(sod["performance"]["use_no_error_gl_context"])

    def test_duplicate_mod_jar_cleanup_and_bottleneck_solver(self) -> None:
        from launcher.ultra_perf import detect_and_clean_duplicate_mod_jars

        with tempfile.TemporaryDirectory() as td:
            mods = Path(td)
            old_jar = mods / "sodium-0.5.8.jar"
            new_jar = mods / "sodium-0.6.5.jar"
            old_jar.write_bytes(b"old")
            new_jar.write_bytes(b"new")
            os.utime(old_jar, (1_700_000_000, 1_700_000_000))
            os.utime(new_jar, (1_800_000_000, 1_800_000_000))

            cleaned = detect_and_clean_duplicate_mod_jars(mods, apply_cleanup=True)
            self.assertEqual(cleaned, ["sodium-0.5.8.jar"])
            self.assertTrue(new_jar.exists())
            self.assertTrue((mods / "sodium-0.5.8.jar.duplicate.disabled").exists())

        # CPU-bound vs GPU-bound bottleneck differentiation
        gpu_bound = compute_ultra_perf_plan({
            "os": "windows",
            "cpu": {"logical_cores": 12, "physical_cores": 6, "single_thread_score": 90, "multi_thread_score": 88},
            "ram": {"total_mb": 16384, "available_mb": 10240},
            "gpu": {"vendor": "intel", "gpu_class": "integrated", "supports_persistent_mapping": False, "supports_async_allocator": False},
            "storage": {"is_ssd": True},
            "display": {"refresh_hz": 144},
            "power": {"on_battery": False},
            "macos": {},
        })
        self.assertEqual(gpu_bound["primary_bottleneck"], "gpu_bound")
        self.assertEqual(gpu_bound["entity_distance"], "0.50")

        # Verify self-verification block in full calibration report
        with tempfile.TemporaryDirectory() as td:
            eng = _DummyEngine(Path(td))
            report = run_ultra_perf_calibration(eng, install_mods=False, quick_bench=True)
            self.assertTrue(report["verification"]["passed"])
            self.assertGreaterEqual(report["verification"]["total_checks"], 4)



    def test_ultra_perf_snapshot_and_restore_preserves_user_baseline(self) -> None:
        from launcher.ultra_perf import snapshot_before_ultra_perf, restore_ultra_perf_snapshot
        from launcher import fps_optimizer

        # Verify astren_cloor v4 pro flags
        c25 = fps_optimizer.build_optimized_jvm_args("astren_cloor", 25, 2048, 4096, mc_version="26.4")
        for flag in ("-XX:+PerfDisableSharedMem", "-XX:+DisableExplicitGC", "-XX:+SegmentedCodeCache", "-XX:ZMarkStackSpaceLimit=2G", "-XX:+UseSuperWord"):
            self.assertIn(flag, c25)

        class DummyCfg:
            def __init__(self):
                self.d = {"java.ram_mb": 4096, "java.min_ram_mb": 2048, "optimization.jvm_preset": "balanced"}
            def get(self, k, default=None):
                return self.d.get(k, default)
            def update_many(self, u):
                self.d.update(u)

        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            (gdir / "options.txt").write_text("renderDistance:12\n", encoding="utf-8")
            cfg = DummyCfg()
            self.assertTrue(snapshot_before_ultra_perf(gdir, cfg))
            cfg.update_many({"java.ram_mb": 6144, "optimization.jvm_preset": "astren_cloor"})
            (gdir / "options.txt").write_text("renderDistance:8\n", encoding="utf-8")
            self.assertTrue(restore_ultra_perf_snapshot(gdir, cfg))
            self.assertEqual(cfg.get("java.ram_mb"), 4096)
            self.assertEqual(cfg.get("optimization.jvm_preset"), "balanced")
            self.assertEqual((gdir / "options.txt").read_text(encoding="utf-8"), "renderDistance:12\n")

if __name__ == "__main__":
    unittest.main()

    def test_real_jvm_flags_pass_actual_java_binary(self) -> None:
        import shutil
        import subprocess
        from launcher.fps_optimizer import (
            build_optimized_jvm_args,
            probe_java_runtime,
            validate_and_filter_jvm_flags,
        )

        java_exe = shutil.which("java")
        if not java_exe:
            self.skipTest("No system java binary available")
        info = probe_java_runtime(java_exe)
        self.assertTrue(info["available"])
        self.assertGreaterEqual(info["actual_major"], 8)

        # Every preset must start the real installed JVM cleanly (rc == 0)
        for preset in ("obsidian_ultra", "zgc", "extreme_fps", "aikar", "fps"):
            flags = build_optimized_jvm_args(preset, info["actual_major"], 512, 1024)
            res = validate_and_filter_jvm_flags(java_exe, flags)
            self.assertTrue(res["ok"], f"Preset {preset} failed on Java {info['actual_major']}: {res}")
            self.assertEqual(res["rejected_flags"], [], f"Preset {preset} had rejected flags: {res['rejected_flags']}")

        # Inject bogus & diagnostic flags -> validator MUST strip them and produce rc == 0
        dirty = [
            "-Xms512M",
            "-Xmx1024M",
            "-XX:+UseG1GC",
            "-XX:+UseAESIntrinsics",
            "-XX:+TotallyFakeFlagThatDoesNotExist999",
        ]
        filtered = validate_and_filter_jvm_flags(java_exe, dirty)
        self.assertTrue(filtered["ok"])
        self.assertIn("-XX:+UseG1GC", filtered["valid_flags"])
        self.assertNotIn("-XX:+UseAESIntrinsics", filtered["valid_flags"])
        self.assertNotIn("-XX:+TotallyFakeFlagThatDoesNotExist999", filtered["valid_flags"])
        self.assertEqual(len(filtered["rejected_flags"]), 2)

        # Full calibration must persist nested java.ram_mb & verify live JDK
        with tempfile.TemporaryDirectory() as td:
            eng = _DummyEngine(Path(td))
            report = run_ultra_perf_calibration(eng, install_mods=False, quick_bench=True)
            self.assertEqual(eng._config.get("java.ram_mb"), report["applied"]["ram_max_mb"])
            self.assertEqual(eng._config.get("java.min_ram_mb"), report["applied"]["ram_min_mb"])
            self.assertTrue(report["applied"]["jvm_flags_verified"])
            self.assertEqual(report["applied"]["tuned_configs"], 0)

    def test_jar_metadata_duplicate_and_live_gc_bench(self) -> None:
        import zipfile
        from launcher.ultra_perf import detect_and_clean_duplicate_mod_jars

        # True duplicate detection by fabric.mod.json mod_id even when filenames differ completely
        with tempfile.TemporaryDirectory() as td:
            mods = Path(td)
            j1 = mods / "alpha_renderer.jar"
            j2 = mods / "beta_renderer_new.jar"
            with zipfile.ZipFile(j1, "w") as zf:
                zf.writestr("fabric.mod.json", json.dumps({"id": "sodium", "version": "0.5.8"}))
            with zipfile.ZipFile(j2, "w") as zf:
                zf.writestr("fabric.mod.json", json.dumps({"id": "sodium", "version": "0.6.5"}))
            os.utime(j1, (1_700_000_000, 1_700_000_000))
            os.utime(j2, (1_800_000_000, 1_800_000_000))
            cleaned = detect_and_clean_duplicate_mod_jars(mods, apply_cleanup=True)
            self.assertEqual(cleaned, ["alpha_renderer.jar"])
            self.assertTrue((mods / "alpha_renderer.jar.duplicate.disabled").exists())
            self.assertTrue(j2.exists())

        # Verify live GC benchmark & 4K IOPS & thread scaling populate in calibration report
        with tempfile.TemporaryDirectory() as td:
            eng = _DummyEngine(Path(td))
            report = run_ultra_perf_calibration(eng, install_mods=False, quick_bench=True)
            self.assertGreater(report["hardware"]["storage_random_4k_iops"], 0)
            self.assertIn("1", report["hardware"]["thread_scaling"])
            wb = report["applied"].get("winning_gc_benchmark")
            if wb is not None:
                self.assertGreater(wb["ops_per_sec"], 0)
                self.assertGreaterEqual(wb["max_pause_ms"], 0.0)
