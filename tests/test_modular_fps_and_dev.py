import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from launcher import engine, fps_optimizer


class TestModularFpsAndDevTools(unittest.TestCase):
    def test_engine_reexports_match_fps_optimizer(self):
        self.assertIs(engine.build_optimized_jvm_args, fps_optimizer.build_optimized_jvm_args)
        self.assertIs(engine.tune_performance_mod_configs, fps_optimizer.tune_performance_mod_configs)
        self.assertIs(engine.ensure_high_fps_options, fps_optimizer.ensure_high_fps_options)
        self.assertIs(engine.build_linux_launch_env_and_cmd, fps_optimizer.build_linux_launch_env_and_cmd)
        self.assertIs(engine.restore_options_backup, fps_optimizer.restore_options_backup)

    def test_jvm_flags_include_aes_prefetch_and_zgc_uncommit(self):
        ultra = fps_optimizer.build_optimized_jvm_args("obsidian_ultra", 21, 1024, 4096)
        self.assertNotIn("-XX:+UseAESIntrinsics", ultra)
        self.assertIn("-XX:+UseG1GC", ultra)
        self.assertIn("-XX:+SegmentedCodeCache", ultra)

        zgc21 = fps_optimizer.build_optimized_jvm_args("zgc", 21, 1024, 4096)
        self.assertIn("-XX:+UseZGC", zgc21)
        self.assertIn("-XX:+ZGenerational", zgc21)
        self.assertIn("-XX:+ZUncommit", zgc21)

    def test_tune_performance_mod_configs_writes_16_configs(self):
        with tempfile.TemporaryDirectory() as td:
            res = fps_optimizer.tune_performance_mod_configs(Path(td), overwrite=True, gpu_vendor="nvidia")
            self.assertGreaterEqual(res["tuned_count"], 16)
            for fname in ("sodium-extra-options.json", "nvidium-config.json", "noisium.json"):
                self.assertIn(fname, res["files"])
                self.assertTrue((Path(td) / "config" / fname).is_file())

    def test_low_end_options_disable_enchantment_glint_and_fov_warp(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            (gdir / "options.txt").write_text("enableVsync:true\n", encoding="utf-8")
            fps_optimizer.ensure_high_fps_options(gdir, low_end=True)
            txt = (gdir / "options.txt").read_text(encoding="utf-8")
            self.assertIn("fovEffectScale:0.0", txt)
            self.assertIn("glintSpeed:0.0", txt)
            self.assertIn("glintStrength:0.0", txt)

    def test_fps_summary_and_dev_cli_doctor(self):
        summary = fps_optimizer.get_fps_optimization_summary()
        self.assertEqual(summary["tuned_mod_configs_count"], len(fps_optimizer._CONFIG_TO_MOD_KEYWORD))
        self.assertGreaterEqual(summary["chunk_builder_threads"], 1)

        proc = subprocess.run(
            [sys.executable, "dev.py", "doctor"],
            cwd=str(Path(__file__).resolve().parent.parent),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("HEALTHY", proc.stdout)


if __name__ == "__main__":
    unittest.main()
