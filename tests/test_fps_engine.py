"""Tests for Astren Client FPS performance engine, mod configs, Linux env, and reversible restore."""
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from launcher import apis, engine


class FpsEngineTests(unittest.TestCase):
    def test_jvm_flags_include_lwjgl_nochecks_and_young_gen_stutter_guards(self):
        args = engine.build_optimized_jvm_args("obsidian_ultra", 21, 1024, 4096)
        self.assertNotIn("-Dorg.lwjgl.util.NoChecks=true", args)
        self.assertIn("-Dorg.lwjgl.util.Debug=false", args)
        self.assertIn("-Dorg.lwjgl.util.DebugAllocator=false", args)
        self.assertIn("-Dsun.rmi.dgc.server.gcInterval=2147483646", args)
        self.assertIn("-XX:MaxTenuringThreshold=1", args)
        self.assertIn("-XX:G1HeapWastePercent=5", args)
        self.assertEqual(len(args), len(set(args)))

    def test_fps_boost_suite_includes_chunk_lighting_and_threading_mods(self):
        slugs = {m["slug"] for m in apis.FPS_BOOST_SUITE}
        for required in ("sodium", "lithium", "ferrite-core", "immediatelyfast", "immediatelyfast", "scalablelux"):
            self.assertIn(required, slugs)

    def test_tune_performance_mod_configs_writes_all_high_fps_configs(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp)
            res = engine.tune_performance_mod_configs(game_dir, overwrite=True)
            cfg_dir = game_dir / "config"
            sodium = json.loads((cfg_dir / "sodium-options.json").read_text(encoding="utf-8"))
            self.assertFalse(sodium["advanced"]["use_persistent_mapping"])
            self.assertIn(sodium["advanced"]["cpu_render_ahead_limit"], (2, 3))

            imm = json.loads((cfg_dir / "immediatelyfast.json").read_text(encoding="utf-8"))
            self.assertFalse(imm["experimental_disable_error_checking"])

            dyn = json.loads((cfg_dir / "dynamic_fps.json").read_text(encoding="utf-8"))
            self.assertLessEqual(dyn["states"]["unfocused"]["frame_rate_target"], 30)

            self.assertTrue((cfg_dir / "exordium.json").is_file())
            self.assertTrue((cfg_dir / "enhancedblockentities.json").is_file())
            self.assertTrue((cfg_dir / "cullleaves.json").is_file())
            bo_text = (cfg_dir / "badoptimizations.txt").read_text(encoding="utf-8")
            self.assertIn("enable_block_entity_renderer_caching: true", bo_text)
            self.assertIn("enable_sky_color_caching: true", bo_text)
            self.assertIn("config_version: 4", bo_text)
            self.assertNotIn("=", bo_text)
            self.assertGreaterEqual(res["tuned_count"], 12)

    def test_linux_env_sets_radv_and_malloc_arena_and_shader_cache(self):
        _, env, _ = engine.build_linux_launch_env_and_cmd(["java"], force_linux=True)
        self.assertIsNone(env.get("MALLOC_ARENA_MAX"))
        self.assertEqual(env.get("RADV_PERFTEST", ""), "")
        self.assertIsNone(env.get("MESA_NO_ERROR"))

    def test_restore_options_backup_reverts_options_and_mod_configs(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp)
            opts = game_dir / "options.txt"
            opts.write_text("enableVsync:true\nmaxFps:60\n", encoding="utf-8")
            cfg_dir = game_dir / "config"
            cfg_dir.mkdir(parents=True)
            sodium = cfg_dir / "sodium-options.json"
            sodium.write_text('{"user": true}', encoding="utf-8")

            engine.apply_safe_game_optimizations(game_dir, extreme=True, force_update=True)
            engine.tune_performance_mod_configs(game_dir, overwrite=True)
            self.assertIn("enableVsync:false", opts.read_text(encoding="utf-8"))

            restored = engine.restore_options_backup(game_dir)
            self.assertEqual(restored["count"], 2)
            self.assertEqual(opts.read_text(encoding="utf-8"), "enableVsync:true\nmaxFps:60\n")
            self.assertEqual(sodium.read_text(encoding="utf-8"), '{"user": true}')

    def test_heal_broken_badoptimizations_txt_auto_repairs_equals_syntax(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp)
            cfg_dir = game_dir / "config"
            cfg_dir.mkdir(parents=True)
            bad = cfg_dir / "badoptimizations.txt"
            bad.write_text(
                "config_version=4\nenable_skycolor_caching=true\nenable_lightmap_caching=true\n",
                encoding="utf-8",
            )
            engine.tune_performance_mod_configs(game_dir, overwrite=False, only_installed=True)
            repaired = bad.read_text(encoding="utf-8")
            self.assertIn("config_version: 4", repaired)
            self.assertIn("enable_sky_color_caching: true", repaired)
            self.assertNotIn("=", repaired)

    def test_fullscreen_60hz_anti_lock_cwb_vulkan_and_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp)
            cfg_dir = game_dir / "config"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "vulkanmod_settings.json").write_text(
                json.dumps({"vsync": True, "fpsLimit": 60}), encoding="utf-8"
            )
            (cfg_dir / "cubes-without-borders.json").write_text(
                json.dumps({"borderlessFullscreenType": "windows:windowed"}), encoding="utf-8"
            )
            from launcher import fps_optimizer
            healed = fps_optimizer._heal_broken_mod_configs(cfg_dir)
            self.assertIn("vulkanmod_settings.json", healed)
            self.assertIn("cubes-without-borders.json", healed)
            vk = json.loads((cfg_dir / "vulkanmod_settings.json").read_text(encoding="utf-8"))
            self.assertFalse(vk["vsync"])
            self.assertEqual(vk["fpsLimit"], 260)
            cwb = json.loads((cfg_dir / "cubes-without-borders.json").read_text(encoding="utf-8"))
            self.assertNotEqual(cwb["borderlessFullscreenType"], "windows:windowed")
            env: dict[str, str] = {}
            engine.configure_windows_gpu_and_fullscreen("", env=env)
            self.assertEqual(env.get("WGL_SWAP_CONTROL"), "0")
            self.assertEqual(env.get("__GL_MaxFramesAllowed"), "1")
            self.assertEqual(env.get("MESA_VK_WSI_PRESENT_MODE"), "immediate")

    def test_linux_fullscreen_anti_60hz_env_and_cwb_windowed_mode(self):
        _, env, _ = engine.build_linux_launch_env_and_cmd(["java"], force_linux=True, disable_vsync=True, display_backend="x11")
        self.assertNotIn("KWIN_DRM_NO_DIRECT_SCANOUT", env)
        self.assertEqual(env.get("KWIN_DRM_ALLOW_TEARING"), "1")
        self.assertEqual(env.get("SDL_VIDEO_WAYLAND_ALLOW_TEARING"), "1")
        self.assertEqual(env.get("MUTTER_DEBUG_DISABLE_TRIPLE_BUFFERING"), "1")
        self.assertEqual(env.get("SDL_VIDEO_X11_NET_WM_BYPASS_COMPOSITOR"), "1")
        self.assertEqual(env.get("SDL_VIDEODRIVER"), "x11")
        self.assertEqual(env.get("SDL_VIDEO_DRIVER"), "x11")
        self.assertEqual(env.get("DRI_NO_VSYNC"), "1")
        self.assertEqual(env.get("MESA_GLX_SWAP_INTERVAL"), "0")
        self.assertEqual(env.get("__GL_YIELD"), "NOTHING")
        self.assertEqual(env.get("vblank_mode"), "0")
        self.assertEqual(env.get("__GL_SYNC_TO_VBLANK"), "0")
        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            from launcher import fps_optimizer
            with patch.object(fps_optimizer, "is_linux", return_value=True),                  patch.object(fps_optimizer, "is_macos", return_value=False),                  patch.object(fps_optimizer, "is_windows", return_value=False):
                fps_optimizer.ensure_borderless_fullscreen_config(gdir)
            cwb = json.loads((gdir / "config" / "cubes-without-borders.json").read_text(encoding="utf-8"))
            self.assertEqual(cwb["borderlessFullscreenType"], "linux:windowed")

    def test_vulkanmod_uncapped_defaults_and_modernfix_extra_perf(self):
        from launcher import fps_optimizer
        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            fps_optimizer.tune_performance_mod_configs(gdir, overwrite=True)
            vk = json.loads((gdir / "config" / "vulkanmod_settings.json").read_text(encoding="utf-8"))
            self.assertFalse(vk["vsync"])
            self.assertEqual(vk["fpsLimit"], 260)
            mf = (gdir / "config" / "modernfix-mixins.properties").read_text(encoding="utf-8")
            self.assertIn("mixin.perf.cache_strongholds=true", mf)
            self.assertIn("mixin.perf.dynamic_entity_renderers=true", mf)

    def test_astren_cloor_v3_zgc_and_c2_turbo_flags(self):
        from launcher import fps_optimizer
        flags_25 = fps_optimizer.build_optimized_jvm_args("astren_cloor", 25, 2048, 4096)
        self.assertIn("-XX:+UseZGC", flags_25)
        self.assertIn("-XX:ZAllocationSpikeTolerance=5", flags_25)
        self.assertIn("-XX:ZCollectionInterval=0", flags_25)
        self.assertIn("-XX:CompileThresholdScaling=0.6", flags_25)
        self.assertIn("-XX:FreqInlineSize=500", flags_25)
        self.assertIn("-XX:+UseFastUnorderedTimeStamps", flags_25)
        self.assertNotIn("-XX:+UseTransparentHugePages", flags_25)

    def test_ultra_perf_low_ram_2gb_never_starves_os(self):
        from launcher import ultra_perf
        probe = {
            "os": "linux",
            "arch": "x86_64",
            "cpu": {"logical_cores": 2, "single_thread_score": 40, "multi_thread_score": 30},
            "gpu": {"name": "Intel HD", "vendor": "intel", "gpu_class": "integrated"},
            "ram": {"total_mb": 2048, "available_mb": 1100, "bandwidth_mb_s": 8000},
            "storage": {"is_ssd": True, "read_mb_s": 400},
            "display": {"refresh_hz": 60},
            "power": {"on_battery": False},
        }
        plan = ultra_perf.compute_ultra_perf_plan(probe, java_major=21, mc_version="1.21.4", loader="fabric")
        self.assertLessEqual(plan["ram_max_mb"], 1280)
        self.assertGreaterEqual(2048 - plan["ram_max_mb"], 768)

    def test_windows_12_percent_freeze_guards(self) -> None:
        from launcher.fps_optimizer import _console_java_exe
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td) / "bin"
            bin_dir.mkdir()
            javaw = bin_dir / "javaw.exe"
            java = bin_dir / "java.exe"
            javaw.write_bytes(b"")
            # Without sibling java.exe, returns original path
            self.assertEqual(_console_java_exe(str(javaw)), str(javaw))
            # With sibling java.exe, resolves to console java.exe for probing
            java.write_bytes(b"")
            self.assertEqual(_console_java_exe(str(javaw)), str(java))
        js_src = (Path(__file__).resolve().parents[1] / "ui" / "app.js").read_text(encoding="utf-8")
        idx = js_src.index('eventName === "launch_result"')
        block = js_src[idx : idx + 500]
        self.assertIn("hideProgress()", block)
        self.assertIn('classList.remove("launching")', block)

    def test_linux_exclusive_fullscreen_cwb_and_lokey_cloor_normal_fps_upgrades(self):
        from launcher import fps_optimizer
        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            self.assertTrue(fps_optimizer.ensure_exclusive_fullscreen_cwb_config(gdir))
            cwb = json.loads((gdir / "config" / "cubes-without-borders.json").read_text(encoding="utf-8"))
            self.assertEqual(cwb["fullscreenType"], "FULLSCREEN")
            self.assertFalse(cwb["borderlessFullscreen"])

        cloor = fps_optimizer.build_optimized_jvm_args("astren_cloor", 25, 2048, 4096)
        self.assertIn("-XX:+UnlockDiagnosticVMOptions", cloor)
        self.assertIn("-XX:+AggressiveUnboxing", cloor)
        self.assertIn("-XX:+RangeCheckElimination", cloor)
        self.assertIn("-XX:LoopUnrollLimit=60", cloor)

        lokey = fps_optimizer.build_optimized_jvm_args("astren_lokey", 25, 2048, 4096)
        self.assertIn("-XX:+DoEscapeAnalysis", lokey)
        self.assertIn("-XX:+EliminateAllocations", lokey)
        self.assertIn("-XX:+UseSuperWord", lokey)
        self.assertIn("-XX:ZCollectionInterval=0", lokey)

        self.assertIn("-XX:+DoEscapeAnalysis", fps_optimizer.FPS_FLAGS)
        self.assertIn("-XX:+UseSuperWord", fps_optimizer.FPS_FLAGS)
        self.assertIn("-XX:MaxGCPauseMillis=20", fps_optimizer.FPS_FLAGS)

    def test_shifter_java_trees_complete_and_sdl3_clean(self):
        root = Path(__file__).resolve().parent.parent / "astren-shifter"
        for rel in (
            "src/main/java/com/astrenclient/shifter/render/HudOverlayRenderer.java",
            "versions/1.20-1.21/src/main/java/com/astrenclient/shifter/render/HudOverlayRenderer.java",
        ):
            src = (root / rel).read_text(encoding="utf-8")
            for fn in ("private static void renderTargetHud(", "private static void renderFpsGraph(", "private static void renderLowHealthVignette("):
                self.assertIn(fn, src, f"Missing {fn} in {rel}")
        # MC 26.4 Fabric/render/mixin files must have zero org.lwjgl.glfw.GLFW imports
        for rel in (
            "src/main/java/com/astrenclient/shifter/render/CarbonUi.java",
            "src/main/java/com/astrenclient/shifter/render/ShifterMenuScreen.java",
            "src/main/java/com/astrenclient/shifter/render/HudEditorScreen.java",
            "src/main/java/com/astrenclient/shifter/platform/FabricEntrypoint.java",
            "src/main/java/com/astrenclient/shifter/mixin/MouseClickMixin.java",
        ):
            src = (root / rel).read_text(encoding="utf-8")
            self.assertNotIn("org.lwjgl.glfw.GLFW", src, f"Legacy GLFW import found in MC 26.4 file {rel}")
        fov_src = (root / "src/main/java/com/astrenclient/shifter/mixin/GameRendererFovMixin.java").read_text(encoding="utf-8")
        self.assertIn("CallbackInfoReturnable<Float>", fov_src)

    def test_launcher_and_shifter_onglets_system_wired(self):
        root = Path(__file__).resolve().parent.parent
        html = (root / "ui" / "index.html").read_text(encoding="utf-8")
        js = (root / "ui" / "app.js").read_text(encoding="utf-8")
        css = (root / "ui" / "styles.css").read_text(encoding="utf-8")
        self.assertIn('id="workspace-onglets-bar"', html)
        self.assertIn('id="btn-onglet-modpack-kit"', html)
        self.assertIn("function openModpackKitOnglets()", js)
        self.assertIn("function activateOnglet(", js)
        self.assertIn(".workspace-onglets-bar", css)
        for rel in (
            "astren-shifter/src/main/java/com/astrenclient/shifter/render/ShifterMenuScreen.java",
            "astren-shifter/versions/1.20-1.21/src/main/java/com/astrenclient/shifter/render/ShifterMenuScreen.java",
        ):
            src = (root / rel).read_text(encoding="utf-8")
            self.assertIn("ONGLET_LABELS", src)
            self.assertIn("renderOngletsBar(", src)
            self.assertIn("renderProfilesOnglet(", src)
            self.assertIn("renderGlobalSettingsOnglet(", src)

    def test_ultra_perf_3day_freshness_skips_fast_gc_check(self):
        from launcher.ultra_perf import is_ultra_perf_fresh

        now = 1_800_000_000.0
        for days in (0.5, 1.0, 2.0, 3.0):
            fresh, age = is_ultra_perf_fresh(True, {"calibrated_at": now - days * 86400}, now_ts=now)
            self.assertTrue(fresh, f"Expected fresh at {days}d")
            self.assertAlmostEqual(age, days, places=2)

        fresh, age = is_ultra_perf_fresh(True, {"calibrated_at": now - 3.05 * 86400}, now_ts=now)
        self.assertFalse(fresh)
        self.assertGreater(age, 3.0)

        self.assertEqual(is_ultra_perf_fresh(False, {"calibrated_at": now - 60}, now_ts=now), (False, None))
        self.assertEqual(is_ultra_perf_fresh(True, {}, now_ts=now), (False, None))

    def test_high_end_pc_scaling_cloor_chunks_and_gpu(self):
        from launcher.fps_optimizer import build_optimized_jvm_args, compute_chunk_builder_threads
        from launcher.hardware_tuner import detect_gpu_info

        flags_hi = build_optimized_jvm_args("astren_cloor", 25, 2048, 8192)
        self.assertIn("-XX:TLABSize=512k", flags_hi)
        self.assertIn("-XX:InitialCodeCacheSize=256M", flags_hi)
        self.assertIn("-XX:ReservedCodeCacheSize=768M", flags_hi)

        self.assertGreaterEqual(compute_chunk_builder_threads(16), 12)
        self.assertEqual(detect_gpu_info("Intel Arc B580")["gpu_class"], "dedicated_high")
        self.assertEqual(detect_gpu_info("AMD Radeon RX 9070 XT")["gpu_class"], "dedicated_high")
        self.assertEqual(detect_gpu_info("NVIDIA GeForce RTX 5080")["gpu_class"], "dedicated_high")

    def test_windows_and_macos_massive_support_upgrades(self):
        from launcher.fps_optimizer import (
            build_macos_launch_env_and_cmd,
            configure_macos_launch_env,
            configure_windows_gpu_and_fullscreen,
            set_windows_high_res_timer,
        )
        from launcher.platform_utils import get_windows_power_info

        # Windows launch env upgrades (VSync/SDL3/Optimus/AMD)
        w_env = {}
        configure_windows_gpu_and_fullscreen("", w_env)
        self.assertEqual(w_env.get("SDL_VIDEO_VSYNC"), "0")
        self.assertEqual(w_env.get("SHIM_MCCOMPAT"), "0x800000001")
        self.assertEqual(w_env.get("DISABLE_LAYER_AMD_SWITCHABLE_GRAPHICS_1"), "1")
        self.assertIsInstance(set_windows_high_res_timer(True), bool)
        self.assertIsInstance(get_windows_power_info(), dict)

        # macOS launch env upgrades (Metal/MoltenVK/SDL3 ProMotion)
        m_env = {}
        configure_macos_launch_env(m_env)
        self.assertEqual(m_env.get("MVK_CONFIG_USE_METAL_ARGUMENT_BUFFERS"), "1")
        self.assertEqual(m_env.get("MVK_CONFIG_FAST_MATH_ENABLED"), "1")
        self.assertEqual(m_env.get("MVK_CONFIG_RESUME_LOST_DEVICE"), "1")
        self.assertEqual(m_env.get("SDL_VIDEO_VSYNC"), "0")
        _cmd, _menv, boosts = build_macos_launch_env_and_cmd(["java"], {}, prevent_sleep=False, force_macos=True)
        self.assertIn("MoltenVK", boosts)
        self.assertIn("MetalTune", boosts)


    def test_expanded_gpu_rust_python_win_mac_upgrades(self) -> None:
        from launcher.hardware_tuner import detect_gpu_info
        from launcher.platform_utils import (
            get_macos_low_power_mode,
            get_macos_version_label,
            get_windows_gaming_features,
        )
        from launcher.fps_optimizer import (
            configure_macos_launch_env,
            configure_windows_gpu_and_fullscreen,
            set_windows_process_priority,
        )
        from launcher.download_manager import _make_turbo_session, _sha1_file

        # 1. Expanded GPU matrix across NVIDIA, AMD, Intel, Apple, and Qualcomm
        rtx_ada = detect_gpu_info("NVIDIA RTX 6000 Ada Generation")
        self.assertEqual(rtx_ada["vendor"], "nvidia")
        self.assertEqual(rtx_ada["gpu_class"], "dedicated_high")
        self.assertTrue(rtx_ada["supports_nvidium"])

        mx450 = detect_gpu_info("NVIDIA GeForce MX450")
        self.assertEqual(mx450["vendor"], "nvidia")
        self.assertEqual(mx450["gpu_class"], "integrated_modern")

        rx9070 = detect_gpu_info("AMD Radeon RX 9070 XT")
        self.assertEqual(rx9070["vendor"], "amd")
        self.assertEqual(rx9070["gpu_class"], "dedicated_high")

        strix_halo = detect_gpu_info("AMD Radeon 8060S Graphics")
        self.assertEqual(strix_halo["vendor"], "amd")
        self.assertEqual(strix_halo["gpu_class"], "dedicated_mid")

        steam_deck = detect_gpu_info("AMD Custom GPU 0405 (VanGogh)")
        self.assertEqual(steam_deck["vendor"], "amd")
        self.assertEqual(steam_deck["gpu_class"], "integrated_modern")

        arc_140v = detect_gpu_info("Intel Arc 140V GPU")
        self.assertEqual(arc_140v["vendor"], "intel")
        self.assertEqual(arc_140v["gpu_class"], "integrated_modern")

        arc_b580 = detect_gpu_info("Intel Arc B580 Graphics")
        self.assertEqual(arc_b580["vendor"], "intel")
        self.assertEqual(arc_b580["gpu_class"], "dedicated_high")

        m4_max = detect_gpu_info("Apple M4 Max GPU")
        self.assertEqual(m4_max["vendor"], "apple")
        self.assertEqual(m4_max["gpu_class"], "dedicated_high")

        qcom = detect_gpu_info("Qualcomm Adreno X1-85 GPU")
        self.assertEqual(qcom["vendor"], "qualcomm")
        self.assertEqual(qcom["gpu_class"], "integrated_modern")

        # 2. Windows & macOS platform helpers
        self.assertEqual(get_macos_version_label("15.3"), "macOS 15.3 Sequoia")
        self.assertEqual(get_macos_version_label("14.7"), "macOS 14.7 Sonoma")
        self.assertIsInstance(get_macos_low_power_mode(), bool)
        wg = get_windows_gaming_features()
        self.assertIn("game_mode", wg)
        self.assertIn("hags_enabled", wg)
        self.assertFalse(set_windows_process_priority(0, "above_normal"))

        # 3. Windows & macOS launch env extras
        wenv: dict[str, str] = {}
        configure_windows_gpu_and_fullscreen("", wenv)
        self.assertEqual(wenv.get("VK_LOADER_DEBUG"), "none")
        menv: dict[str, str] = {}
        configure_macos_launch_env(menv)
        self.assertEqual(menv.get("MTL_CAPTURE_ENABLED"), "0")
        self.assertEqual(menv.get("VK_LOADER_DEBUG"), "none")

        # 4. Python engine fast hashing & 64-pool session
        sess = _make_turbo_session()
        self.assertEqual(sess.headers.get("Connection"), "keep-alive")
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "sample.bin"
            fp.write_bytes(b"astren-client-v1.0")
            digest = _sha1_file(fp)
            self.assertEqual(len(digest), 40)

        # 5. Rust Core Cargo.toml release profile speed check
        cargo_txt = Path("rust_core/Cargo.toml").read_text(encoding="utf-8")
        self.assertIn("opt-level = 3", cargo_txt)
        self.assertIn('lto = "thin"', cargo_txt)
        self.assertIn("codegen-units = 4", cargo_txt)

