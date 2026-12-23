import tempfile
import unittest
from pathlib import Path

from launcher import fps_optimizer, hardware_tuner


class TestSevenHardwareTiers(unittest.TestCase):
    def test_detects_all_seven_hardware_tiers(self):
        cases = [
            (2048, 2, "ultra_low", "low"),
            (4096, 4, "low", "low"),
            (8192, 4, "standard", "medium"),
            (8192, 6, "medium", "medium"),
            (12288, 6, "upper_mid", "medium"),
            (16384, 8, "high", "high"),
            (32768, 16, "enthusiast", "high"),
        ]
        for ram, cores, exp_sub, exp_coarse in cases:
            prof = hardware_tuner.detect_hardware_profile(total_ram_mb=ram, cpu_cores=cores)
            self.assertEqual(prof["sub_tier"], exp_sub, f"Failed for {ram}MB/{cores}c")
            self.assertEqual(prof["detected_tier"], exp_coarse, f"Failed coarse for {ram}MB/{cores}c")
            self.assertLessEqual(prof["ram_mb"], 8192)
            self.assertGreaterEqual(prof["ram_mb"], 1024)

    def test_apply_tier_game_options_writes_exact_render_and_sim_distance(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            ultra_low = hardware_tuner.compute_tier_profile("ultra_low", total_ram_mb=3072, cpu_cores=2)
            fps_optimizer.apply_tier_game_options(gdir, ultra_low)
            txt = (gdir / "options.txt").read_text(encoding="utf-8")
            self.assertIn("renderDistance:5", txt)
            self.assertIn("simulationDistance:4", txt)
            self.assertIn("entityDistanceScaling:0.35", txt)

            enthusiast = hardware_tuner.compute_tier_profile("enthusiast", total_ram_mb=32768, cpu_cores=16)
            fps_optimizer.apply_tier_game_options(gdir, enthusiast)
            txt2 = (gdir / "options.txt").read_text(encoding="utf-8")
            self.assertIn("renderDistance:14", txt2)
            self.assertIn("simulationDistance:10", txt2)
            self.assertIn("entityDistanceScaling:1.00", txt2)


    def test_gpu_classification_and_smart_renderer_selection(self):
        rtx = hardware_tuner.detect_hardware_profile(total_ram_mb=16384, cpu_cores=8, gpu_name="NVIDIA GeForce RTX 4060", java_major=21)
        self.assertEqual(rtx["gpu"]["vendor"], "nvidia")
        self.assertTrue(rtx["gpu"]["supports_nvidium"])
        self.assertEqual(rtx["recommended_renderer"], "nvidium")
        self.assertEqual(rtx["recommended_jvm_preset"], "zgc")

        vega = hardware_tuner.detect_hardware_profile(total_ram_mb=8192, cpu_cores=4, gpu_name="AMD Radeon Vega 8 Graphics", java_major=21)
        self.assertEqual(vega["gpu"]["vendor"], "amd")
        self.assertTrue(vega["gpu"]["recommends_vulkan"])
        self.assertEqual(vega["recommended_renderer"], "vulkan")
        self.assertEqual(vega["recommended_pack"], "vulkan_ultra")
        self.assertEqual(vega["recommended_jvm_preset"], "extreme_fps")

        uhd = hardware_tuner.detect_hardware_profile(total_ram_mb=4096, cpu_cores=2, gpu_name="Intel UHD Graphics 620", java_major=21)
        self.assertEqual(uhd["gpu"]["vendor"], "intel")
        self.assertEqual(uhd["sub_tier"], "ultra_low")
        self.assertEqual(uhd["recommended_jvm_preset"], "extreme_fps")

    def test_safe_ram_clamp_prevents_os_swap_starvation(self):
        self.assertLessEqual(hardware_tuner.clamp_safe_ram_mb(4096, total_ram_mb=4096), 2560)
        self.assertLessEqual(hardware_tuner.clamp_safe_ram_mb(8192, total_ram_mb=8192), 6656)
        self.assertLessEqual(hardware_tuner.clamp_safe_ram_mb(16384, total_ram_mb=16384), 14336)
        self.assertGreaterEqual(hardware_tuner.clamp_safe_ram_mb(512, total_ram_mb=4096), 1024)

    def test_28_mod_fps_suite_and_vulkan_pack_and_auto_adapt(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import MagicMock, patch
        from launcher import apis, config, engine as eng_mod

        slugs = [m["slug"] for m in apis.FPS_BOOST_SUITE]
        self.assertGreaterEqual(len(slugs), 20)
        self.assertNotIn("c2me-fabric", slugs)
        self.assertNotIn("threadtweak", slugs)
        self.assertNotIn("nvidium", slugs)
        self.assertIn("memoryleakfix", slugs)
        self.assertIn("vulkan_ultra", eng_mod.LauncherEngine.PLAYSTYLE_PACKS)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = config.ConfigStore(root / "config.json")
            eng = eng_mod.LauncherEngine(cfg, MagicMock(), MagicMock())
            game_dir = root / "game"
            game_dir.mkdir(parents=True)
            with patch.object(eng, "_active_game_dir", return_value=game_dir):
                res = eng.auto_adapt_for_hardware(java_major=21, total_ram_mb=16384, cpu_cores=8, gpu_name="NVIDIA GeForce RTX 4070")
                self.assertEqual(res["jvm_preset"], "zgc")
                self.assertEqual(res["recommended_renderer"], "nvidium")
                self.assertTrue((game_dir / "config" / "vulkanmod_settings.json").is_file())
                self.assertTrue((game_dir / "config" / "memoryleakfix.json").is_file())


if __name__ == "__main__":
    unittest.main()
