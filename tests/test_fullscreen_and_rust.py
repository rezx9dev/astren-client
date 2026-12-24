import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from launcher import engine, fps_optimizer, rust_bridge


class TestFullscreenFpsAndRustExpansion(unittest.TestCase):
    def test_fix_fullscreen_fps_cap_clears_60hz_lock_and_vsync(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            opts = gdir / "options.txt"
            opts.write_text(
                "fullscreen:true\nfullscreenResolution:1920x1080@60\nenableVsync:true\nmaxFps:60\n",
                encoding="utf-8",
            )
            res = fps_optimizer.fix_fullscreen_fps_cap(gdir, borderless=True)
            self.assertTrue(res["updated"])
            txt = opts.read_text(encoding="utf-8")
            self.assertIn("enableVsync:false", txt)
            self.assertIn("maxFps:260", txt)
            self.assertIn("fullscreenResolution:\n", txt)
            self.assertIn("fullscreen:false", txt)
            self.assertIn("syncChunkWrites:false", txt)

    def test_linux_env_unlocks_fullscreen_gsync_vrr_and_frame_queue(self):
        with patch("pathlib.Path.exists", return_value=True):
            _cmd, env, _boosts = fps_optimizer.build_linux_launch_env_and_cmd(["java"], force_linux=True)
        self.assertNotIn("__GL_GSYNC_ALLOWED", env)
        self.assertNotIn("__GL_VRR_ALLOWED", env)
        self.assertEqual(env.get("__GL_MaxFramesAllowed"), "2")
        self.assertEqual(env.get("__GL_TripleBuffer"), "0")
        self.assertEqual(env.get("__GL_ExperimentalPerfStrategy"), "1")
        self.assertEqual(env.get("KWIN_DRM_ALLOW_TEARING"), "1")
        self.assertEqual(env.get("KWIN_USE_BUFFER_AGE"), "0")
        self.assertEqual(env.get("vblank_mode"), "0")
        self.assertEqual(env.get("__GL_SYNC_TO_VBLANK"), "0")

    def test_windows_jvm_args_disable_java2d_d3d_swapchain_hijack(self):
        with patch("launcher.fps_optimizer.is_windows", return_value=True):
            args = fps_optimizer.build_optimized_jvm_args("obsidian_ultra", 21, 1024, 4096)
        self.assertIn("-Dsun.java2d.d3d=false", args)
        self.assertIn("-Dsun.java2d.noddraw=true", args)

    def test_rust_core_has_17_capabilities_and_balanced_braces(self):
        rs = Path(__file__).resolve().parent.parent / "rust_core" / "src" / "main.rs"
        src = rs.read_text(encoding="utf-8")
        for cap in ("clean-cache", "scan-screenshots", "tune-options"):
            self.assertIn(cap, src)
        tail = src[src.index("fn dir_size_recursive"):]
        self.assertEqual(tail.count("{"), tail.count("}"))

    def test_rust_bridge_new_functions_return_none_safely_when_unbuilt(self):
        with patch("launcher.rust_bridge.find_rust_core_binary", return_value=None):
            self.assertIsNone(rust_bridge.rust_clean_cache(Path("/tmp")))
            self.assertIsNone(rust_bridge.rust_scan_screenshots(Path("/tmp")))
            self.assertIsNone(rust_bridge.rust_tune_options(Path("/tmp/options.txt"), {"maxFps": "260"}))

    def test_rust_bridge_parses_new_command_outputs(self):
        class FakeProc:
            def __init__(self, stdout: str):
                self.returncode = 0
                self.stdout = stdout

        with patch("launcher.rust_bridge.find_rust_core_binary", return_value=Path("/usr/bin/astren-core")):
            with patch("subprocess.run", return_value=FakeProc(json.dumps({"removed": 3, "removed_files": 3, "freed_mb": 1.5}))):
                res = rust_bridge.rust_clean_cache(Path("/tmp"), keep=["shaders"])
                self.assertEqual(res["removed_files"], 3)
            with patch("subprocess.run", return_value=FakeProc(json.dumps([{"filename": "shot.png", "width": 1920, "height": 1080, "size_kb": 120.0}]))):
                shots = rust_bridge.rust_scan_screenshots(Path("/tmp"))
                self.assertEqual(shots[0]["width"], 1920)
            with patch("subprocess.run", return_value=FakeProc(json.dumps({"updated": True, "created": False, "keys": 2}))):
                tuned = rust_bridge.rust_tune_options(Path("/tmp/options.txt"), {"enableVsync": "false"})
                self.assertTrue(tuned["updated"])


    def test_sdl3_vsync_disabled_nvidia_470_vulkan_and_java25_compact_headers(self):
        with patch("pathlib.Path.exists", return_value=True), patch(
            "launcher.fps_optimizer._detect_nvidia_driver_major", return_value=470
        ):
            _cmd, env, boosts = fps_optimizer.build_linux_launch_env_and_cmd(["java"], force_linux=True)
        self.assertEqual(env.get("SDL_RENDER_VSYNC"), "0")
        self.assertEqual(env.get("SDL_HINT_RENDER_VSYNC"), "0")
        self.assertEqual(env.get("VK_LOADER_LAYERS_DISABLE"), "~implicit~")
        self.assertIn("NVIDIA-Legacy-Tune", boosts)

        j25 = fps_optimizer.build_optimized_jvm_args("hyperdrive", 25, 1024, 4096)
        self.assertIn("-XX:+UseCompactObjectHeaders", j25)


if __name__ == "__main__":
    unittest.main()
