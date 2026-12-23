import json
import tempfile
import unittest
from pathlib import Path

from launcher import fps_optimizer


class TestLatencyAndFpsImprovements(unittest.TestCase):
    def test_jvm_flags_include_netty_pooled_and_15ms_gc_target(self):
        args = fps_optimizer.build_optimized_jvm_args("obsidian_ultra", 21, 1024, 4096)
        self.assertIn("-Dio.netty.allocator.type=pooled", args)
        self.assertIn("-Dio.netty.noPreferDirect=false", args)
        self.assertNotIn("-XX:+UseThreadPriorities", args)
        self.assertIn("-XX:MaxGCPauseMillis=10", args)

    def test_linux_env_lowers_audio_and_input_latency(self):
        _cmd, env, _boosts = fps_optimizer.build_linux_launch_env_and_cmd(["java"], force_linux=True)
        self.assertEqual(env.get("PIPEWIRE_LATENCY"), "128/48000")
        self.assertEqual(env.get("PULSE_LATENCY_MSEC"), "15")
        self.assertEqual(env.get("ANV_QUEUE_THREAD_DISABLE"), "0")
        self.assertEqual(env.get("SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS"), "0")

    def test_sodium_render_ahead_limit_reduced_for_low_latency(self):
        with tempfile.TemporaryDirectory() as td:
            fps_optimizer.tune_performance_mod_configs(Path(td), overwrite=True)
            sodium = json.loads((Path(td) / "config" / "sodium-options.json").read_text(encoding="utf-8"))
            self.assertIn(sodium["advanced"]["cpu_render_ahead_limit"], (2, 3))


    def test_code_cache_jit_and_opengl_guards(self):
        args_4g = fps_optimizer.build_optimized_jvm_args("obsidian_ultra", 21, 1024, 4096)
        self.assertIn("-XX:ReservedCodeCacheSize=512M", args_4g)
        self.assertIn("-XX:+UseCodeCacheFlushing", args_4g)
        self.assertNotIn("-XX:+UseAESIntrinsics", args_4g)
        self.assertIn("-Dorg.lwjgl.opengl.Display.allowSoftwareOpenGL=false", args_4g)

        args_8g = fps_optimizer.build_optimized_jvm_args("obsidian_ultra", 21, 2048, 8192)
        self.assertIn("-XX:ReservedCodeCacheSize=512M", args_8g)

    def test_options_txt_prevents_inactivity_fps_drop_and_gl_debug(self):
        with tempfile.TemporaryDirectory() as td:
            fps_optimizer.apply_safe_game_optimizations(Path(td), extreme=False, force_update=True)
            opts = (Path(td) / "options.txt").read_text(encoding="utf-8")
            self.assertIn("inactivityFpsLimit:minimized", opts)
            self.assertIn("glDebugVerbosity:0", opts)
            self.assertIn("narrator:0", opts)

    def test_immediatelyfast_hud_and_rust_parity(self):
        with tempfile.TemporaryDirectory() as td:
            fps_optimizer.tune_performance_mod_configs(Path(td), overwrite=True)
            imm = json.loads((Path(td) / "config" / "immediatelyfast.json").read_text(encoding="utf-8"))
            self.assertTrue(imm.get("dont_add_info_into_debug_hud"))
        rs_jvm = Path("rust_core/src/jvm_engine.rs").read_text(encoding="utf-8")
        self.assertIn("-XX:+UseCodeCacheFlushing", rs_jvm)
        self.assertIn("-XX:CompileThreshold=1500", rs_jvm)
        self.assertIn("-Dorg.lwjgl.opengl.Display.allowSoftwareOpenGL=false", rs_jvm)
        rs_mod = Path("rust_core/src/mod_configs.rs").read_text(encoding="utf-8")
        self.assertIn("dont_add_info_into_debug_hud", rs_mod)
        for rs_file in Path("rust_core/src").glob("*.rs"):
            self.assertNotIn(".unwrap()", rs_file.read_text(encoding="utf-8"), f"unwrap in {rs_file.name}")

    def test_linux_vulkan_radv_icd_on_non_nvidia(self):
        if not Path("/proc/driver/nvidia").exists():
            _cmd, env, _boosts = fps_optimizer.build_linux_launch_env_and_cmd(["java"], force_linux=True)
            self.assertEqual(env.get("AMD_VULKAN_ICD"), "RADV")

if __name__ == "__main__":
    unittest.main()
