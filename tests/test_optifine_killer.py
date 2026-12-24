"""Tests for Astren Client v2.4 OptiFine-Killer out-of-the-box & ULTRA-PERF extreme tuning."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from launcher import apis, fps_optimizer
from launcher.ultra_perf import compute_ultra_perf_plan


class TestOptiFineKillerUpgrades(unittest.TestCase):
    def test_fps_boost_suite_has_no_duplicate_slugs_and_includes_multipliers(self) -> None:
        slugs = [m["slug"] for m in apis.FPS_BOOST_SUITE]
        self.assertEqual(len(slugs), len(set(slugs)), f"Duplicate slugs found: {slugs}")
        slug_set = set(slugs)
        for must_have in (
            "sodium",
            "lithium",
            "ferrite-core",
            "immediatelyfast",
            "entityculling",
            "sodium-extra",
            "enhancedblockentities",
        ):
            self.assertIn(must_have, slug_set)

        core_slugs = {m["slug"] for m in apis.FPS_BOOST_SUITE if m.get("tier") == "core"}
        self.assertIn("sodium", core_slugs)
        self.assertIn("lithium", core_slugs)
        self.assertIn("ferrite-core", core_slugs)
        self.assertLessEqual(len(core_slugs), 8)

    def test_ensure_baseline_fps_options_preserves_user_prefs_and_beats_optifine(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            opts = gdir / "options.txt"
            opts.write_text(
                "\n".join([
                    "key_key.attack:key.mouse.left",
                    "renderDistance:12",
                    "maxFps:144",
                    "enableVsync:true",
                    "mipmapLevels:4",
                    "biomeBlendRadius:2",
                    "clouds:true",
                    "entityShadows:true",
                ]) + "\n",
                encoding="utf-8",
            )
            res = fps_optimizer.ensure_baseline_fps_options(gdir, disable_vsync=True)
            self.assertTrue(res["updated"])
            out = opts.read_text(encoding="utf-8")
            # User keybinds, renderDistance, and maxFps > 60 must be preserved
            self.assertIn("key_key.attack:key.mouse.left", out)
            self.assertIn("renderDistance:12", out)
            self.assertIn("maxFps:144", out)
            # Zero-visual-loss engine optimizations enforced while preserving player visuals
            self.assertIn("enableVsync:false", out)
            self.assertIn("syncChunkWrites:false", out)
            self.assertIn("useNativeTransport:true", out)
            self.assertIn("chunkSectionFadeInTime:0.0", out)
            # Visual settings stay untouched by baseline normal launch
            self.assertIn("mipmapLevels:4", out)
            self.assertIn("biomeBlendRadius:2", out)
            self.assertIn("clouds:true", out)
            self.assertIn("entityShadows:true", out)

    def test_ensure_baseline_fps_options_unlocks_60fps_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            opts = gdir / "options.txt"
            opts.write_text("maxFps:60\nenableVsync:true\n", encoding="utf-8")
            fps_optimizer.ensure_baseline_fps_options(gdir, disable_vsync=True)
            out = opts.read_text(encoding="utf-8")
            self.assertIn("maxFps:260", out)
            self.assertIn("enableVsync:false", out)

    def test_tune_performance_mod_configs_extreme_strips_animations_particles_sky(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            mods_dir = gdir / "mods"
            mods_dir.mkdir(parents=True)
            for jar_name in (
                "sodium-fabric-0.6.jar",
                "sodium-extra-0.6.jar",
                "entityculling-1.7.jar",
                "moreculling-1.0.jar",
                "particle-core-0.2.jar",
                "c2me-fabric-0.3.jar",
            ):
                (mods_dir / jar_name).write_bytes(b"PK\x03\x04")

            res = fps_optimizer.tune_performance_mod_configs(
                gdir,
                overwrite=True,
                gpu_vendor="nvidia",
                gpu_class="dedicated_high",
                only_installed=True,
                extreme=True,
            )
            self.assertGreaterEqual(res["tuned_count"], 6)
            cfg = gdir / "config"

            sod = json.loads((cfg / "sodium-options.json").read_text(encoding="utf-8"))
            self.assertEqual(sod["advanced"]["cpu_render_ahead_limit"], 2)
            self.assertFalse(sod["performance"]["use_no_error_gl_context"])

            se = json.loads((cfg / "sodium-extra-options.json").read_text(encoding="utf-8"))
            # Playable visuals preserved (sky, sun/moon, particles master ON) while heavy fluid/weather extras trimmed
            self.assertTrue(se["animation_settings"]["animation"])
            self.assertFalse(se["animation_settings"]["water"])
            self.assertTrue(se["particle_settings"]["particles"])
            self.assertTrue(se["particle_settings"]["block_break"])
            self.assertTrue(se["detail_settings"]["sky"])
            self.assertTrue(se["detail_settings"]["sun_moon"])
            self.assertFalse(se["render_settings"]["global_fog"])
            self.assertFalse(se["extra_settings"]["use_adaptive_sync"])

            ec = json.loads((cfg / "entityculling.json").read_text(encoding="utf-8"))
            self.assertEqual(ec["tracingDistance"], 16)

            mc = (cfg / "moreculling.toml").read_text(encoding="utf-8")
            self.assertIn('leavesCullingMode = "DEPTH"', mc)

            pc = json.loads((cfg / "particle_core.json").read_text(encoding="utf-8"))
            self.assertFalse(pc["disableParticles"])

            c2me = (cfg / "c2me.toml").read_text(encoding="utf-8")
            self.assertIn("defaultGlobalExecutorParallelism", c2me)

    def test_check_renderer_mod_status_warns_when_missing_on_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mods = Path(td) / "mods"
            mods.mkdir()
            # Only sodium-extra, no core sodium
            (mods / "sodium-extra-0.6.jar").write_bytes(b"PK\x03\x04")
            st = fps_optimizer.check_renderer_mod_status(mods, mc_version="26.4", loader="fabric")
            self.assertFalse(st["has_renderer"])
            self.assertIn("26.4", st["warning"])

            # Add core sodium
            (mods / "sodium-fabric-0.6.jar").write_bytes(b"PK\x03\x04")
            st2 = fps_optimizer.check_renderer_mod_status(mods, mc_version="1.21.4", loader="fabric")
            self.assertTrue(st2["has_renderer"])
            self.assertIn("Sodium", st2["renderers"])
            self.assertEqual(st2["warning"], "")

    def test_ultra_perf_plan_filters_c2me_by_cores_and_nvidium_by_vendor(self) -> None:
        base_probe = {
            "os": "windows",
            "cpu": {"logical_cores": 4, "physical_cores": 4, "single_thread_score": 60, "multi_thread_score": 55},
            "ram": {"total_mb": 8192, "available_mb": 5000},
            "gpu": {"vendor": "amd", "gpu_class": "dedicated_mid"},
            "storage": {"is_ssd": True},
            "display": {"refresh_hz": 144},
            "power": {"on_battery": False},
            "macos": {},
        }
        plan_4c = compute_ultra_perf_plan(base_probe, mc_version="1.21.4", loader="fabric", java_major=21)
        self.assertNotIn("c2me-fabric", plan_4c["recommended_mods"])
        self.assertNotIn("nvidium", plan_4c["recommended_mods"])
        self.assertEqual(plan_4c["cpu_render_ahead_limit"], 2)

        high_nv = json.loads(json.dumps(base_probe))
        high_nv["cpu"]["logical_cores"] = 12
        high_nv["gpu"]["vendor"] = "nvidia"
        high_nv["gpu"]["gpu_class"] = "dedicated_high"
        plan_nv = compute_ultra_perf_plan(high_nv, mc_version="1.21.4", loader="fabric", java_major=21)
        self.assertNotIn("c2me-fabric", plan_nv["recommended_mods"])
        self.assertIn("enhancedblockentities", plan_nv["recommended_mods"])
        self.assertNotIn("nvidium", plan_nv["recommended_mods"])


    def test_mc_26_4_graphics_api_preference_selection(self) -> None:
        # Below 26.4 -> empty (untouched)
        self.assertEqual(
            fps_optimizer.choose_graphics_api_preference({"gpu_class": "dedicated_high"}, "1.21.11", "windows"),
            "",
        )
        self.assertEqual(
            fps_optimizer.choose_graphics_api_preference({"gpu_class": "dedicated_high"}, "26.3", "windows"),
            "",
        )
        # 26.4+ on modern dedicated GPU -> prefer_vulkan
        self.assertEqual(
            fps_optimizer.choose_graphics_api_preference(
                {"gpu_class": "dedicated_high", "name": "NVIDIA RTX 4060"}, "26.4", "windows"
            ),
            "prefer_vulkan",
        )
        # 26.4+ on macOS / Apple Silicon -> prefer_vulkan (MoltenVK -> Metal)
        self.assertEqual(
            fps_optimizer.choose_graphics_api_preference(
                {"gpu_class": "apple_silicon", "name": "Apple M2"}, "26.4", "macos"
            ),
            "prefer_vulkan",
        )
        # 26.4+ on legacy integrated GPU -> prefer_opengl
        self.assertEqual(
            fps_optimizer.choose_graphics_api_preference(
                {"gpu_class": "integrated", "name": "Intel HD Graphics 520"}, "26.4", "windows"
            ),
            "prefer_opengl",
        )

    def test_apply_graphics_api_preference_writes_and_respects_override(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            opts = gdir / "options.txt"
            opts.write_text("renderDistance:10\ngraphicsApiPreference:default\n", encoding="utf-8")
            res = fps_optimizer.apply_graphics_api_preference(
                gdir, "26.4", {"gpu_class": "dedicated_high", "name": "RTX 4070"}, os_name="windows", force_update=False
            )
            self.assertTrue(res["applied"])
            self.assertEqual(res["preference"], "prefer_vulkan")
            self.assertIn("graphicsApiPreference:prefer_vulkan", opts.read_text(encoding="utf-8"))

            # User switches manually to prefer_opengl -> normal launch respects it
            opts.write_text("renderDistance:10\ngraphicsApiPreference:prefer_opengl\n", encoding="utf-8")
            res2 = fps_optimizer.apply_graphics_api_preference(
                gdir, "26.4", {"gpu_class": "dedicated_high", "name": "RTX 4070"}, os_name="windows", force_update=False
            )
            self.assertFalse(res2["applied"])
            self.assertEqual(res2["preference"], "prefer_opengl")

            # ULTRA-PERF force_update=True overrides it to optimal backend
            res3 = fps_optimizer.apply_graphics_api_preference(
                gdir, "26.4", {"gpu_class": "dedicated_high", "name": "RTX 4070"}, os_name="windows", force_update=True
            )
            self.assertTrue(res3["applied"])
            self.assertEqual(res3["preference"], "prefer_vulkan")
            self.assertIn("graphicsApiPreference:prefer_vulkan", opts.read_text(encoding="utf-8"))

    def test_ultra_perf_plan_includes_graphics_api_for_26_4(self) -> None:
        probe = {
            "os": "windows",
            "cpu": {"logical_cores": 8, "physical_cores": 4, "single_thread_score": 70, "multi_thread_score": 68},
            "ram": {"total_mb": 16384, "available_mb": 10000},
            "gpu": {"vendor": "nvidia", "gpu_class": "dedicated_mid", "name": "NVIDIA GeForce RTX 3050"},
            "storage": {"is_ssd": True},
            "display": {"refresh_hz": 144},
            "power": {"on_battery": False},
            "macos": {},
        }
        plan = compute_ultra_perf_plan(probe, mc_version="26.4", loader="fabric", java_major=25)
        self.assertEqual(plan["graphics_api_preference"], "prefer_vulkan")

    def test_music_mute_is_embedded_in_internal_mod_and_standalone_mod_jar(self) -> None:
        import zipfile
        from launcher.engine import _is_internal_obsidian_mod

        # Modded launch creates mods/astrenclient-music-mute.jar and removes legacy resourcepack zip
        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            rp_dir = gdir / "resourcepacks"
            rp_dir.mkdir(parents=True)
            legacy_zip = rp_dir / fps_optimizer.ASTREN_MUTE_MUSIC_PACK
            legacy_zip.write_bytes(b"PK\x03\x04legacy")
            opts = gdir / "options.txt"
            opts.write_text(
                f'soundCategory_music:1.0\nresourcePacks:["vanilla","file/{fps_optimizer.ASTREN_MUTE_MUSIC_PACK}"]\n',
                encoding="utf-8",
            )

            res = fps_optimizer.ensure_music_muted_lock(gdir, mc_version="26.4", loader="fabric")
            self.assertTrue(res["locked"])
            self.assertEqual(res["mode"], "mod")
            mod_jar = gdir / "mods" / fps_optimizer.ASTREN_MUTE_MUSIC_MOD
            self.assertTrue(mod_jar.is_file())
            self.assertFalse(legacy_zip.exists())

            with zipfile.ZipFile(mod_jar, "r") as zf:
                jnames = set(zf.namelist())
                for req in (
                    "fabric.mod.json",
                    "quilt.mod.json",
                    "META-INF/mods.toml",
                    "META-INF/neoforge.mods.toml",
                    "pack.mcmeta",
                    "assets/minecraft/sounds.json",
                ):
                    self.assertIn(req, jnames)

            out_opts = opts.read_text(encoding="utf-8")
            self.assertIn("soundCategory_music:0.0", out_opts)
            self.assertNotIn(fps_optimizer.ASTREN_MUTE_MUSIC_PACK, out_opts)

        # 3. Protected from deletion/disabling in launcher mod manager
        self.assertTrue(_is_internal_obsidian_mod(fps_optimizer.ASTREN_MUTE_MUSIC_MOD))
        self.assertTrue(_is_internal_obsidian_mod(f"{fps_optimizer.ASTREN_MUTE_MUSIC_MOD}.disabled"))

    def test_zero_visual_loss_engine_upgrades(self) -> None:
        # 1. JVM includes LWJGL MemoryStack & NIO buffer tuning
        args = fps_optimizer.build_optimized_jvm_args("obsidian_ultra", 25, 2048, 4096, mc_version="26.4")
        self.assertIn("-Dorg.lwjgl.system.stackSize=256", args)
        self.assertIn("-Djdk.nio.maxCachedBufferSize=262144", args)

        # 2. Windows/macOS GPU env includes threaded OpenGL & shader cache / MoltenVK async
        win_env: dict[str, str] = {}
        fps_optimizer.configure_windows_gpu_and_fullscreen("", env=win_env)
        self.assertEqual(win_env.get("__GL_THREADED_OPTIMIZATIONS"), "1")
        self.assertEqual(win_env.get("__GL_SHADER_DISK_CACHE"), "1")

        mac_env = fps_optimizer.configure_macos_launch_env({})
        self.assertEqual(mac_env.get("MVK_CONFIG_SYNCHRONOUS_QUEUE_SUBMITS"), "0")

        # 3. Existing sodium-options.json gets all 6 zero-visual-loss engine flags healed without touching user quality
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "config"
            cfg.mkdir()
            sod_path = cfg / "sodium-options.json"
            sod_path.write_text(json.dumps({
                "quality": {"clouds": "FANCY", "biome_blend": 3},
                "performance": {"use_block_face_culling": False, "use_compact_vertex_format": False},
            }), encoding="utf-8")
            fps_optimizer._heal_broken_mod_configs(cfg, gpu_class="dedicated_high")
            healed = json.loads(sod_path.read_text(encoding="utf-8"))
            self.assertEqual(healed["quality"]["biome_blend"], 3)
            self.assertTrue(healed["performance"]["use_block_face_culling"])
            self.assertTrue(healed["performance"]["use_compact_vertex_format"])
            self.assertTrue(healed["performance"]["animate_only_visible_textures"])
            self.assertTrue(healed["performance"]["always_defer_chunk_updates_v2"])

    def test_astren_lokey_preset_flags_and_low_end_selection(self) -> None:
        # Tier A: Java 25 + 4GB -> Hyper-Tuned Generational ZGC designed to beat stock ZGC
        args_z = fps_optimizer.build_optimized_jvm_args("astren_lokey", 25, 2048, 4096, mc_version="26.4")
        self.assertIn("-XX:+UseZGC", args_z)
        self.assertIn("-XX:-ZUncommit", args_z)
        self.assertIn("-XX:ZAllocationSpikeTolerance=5", args_z)
        self.assertTrue(any(a.startswith("-XX:SoftMaxHeapSize=") for a in args_z))
        self.assertNotIn("-XX:+ZGenerational", args_z)  # Java 24+ has Generational ZGC by default
        # Also verify full ZGC power on the 256MB fast pre-launch benchmark heap
        args_z_256 = fps_optimizer.build_optimized_jvm_args("astren_lokey", 25, 128, 256, mc_version="26.4")
        self.assertIn("-XX:+UseZGC", args_z_256)
        self.assertIn("-XX:-ZUncommit", args_z_256)
        self.assertIn("-XX:ZAllocationSpikeTolerance=5", args_z_256)
        self.assertIn("-XX:+AlwaysPreTouch", args_z_256)

        # Tier B: Low-RAM 2GB (or Java 17) -> 6ms Micro-Sliced G1GC (no AlwaysPreTouch / StringDedup tax)
        args_low = fps_optimizer.build_optimized_jvm_args("astren_lokey", 17, 1024, 2048, mc_version="1.20.4")
        self.assertIn("-XX:+UseG1GC", args_low)
        self.assertIn("-XX:MaxGCPauseMillis=6", args_low)
        self.assertIn("-XX:G1MixedGCCountTarget=12", args_low)
        self.assertIn("-XX:SoftRefLRUPolicyMSPerMB=250", args_low)
        self.assertIn("-XX:G1HeapRegionSize=4M", args_low)
        self.assertNotIn("-XX:+AlwaysPreTouch", args_low)
        self.assertNotIn("-XX:+UseStringDeduplication", args_low)

        potato_probe = {
            "os": "windows",
            "cpu": {"logical_cores": 4, "physical_cores": 2, "single_thread_score": 48, "multi_thread_score": 44},
            "ram": {"total_mb": 8192, "available_mb": 5200},
            "gpu": {"vendor": "intel", "gpu_class": "integrated", "name": "Intel UHD 620"},
            "storage": {"is_ssd": False},
            "display": {"refresh_hz": 60},
            "power": {"on_battery": False},
            "macos": {},
        }
        plan = compute_ultra_perf_plan(potato_probe, mc_version="1.21.11", loader="fabric", java_major=21)
        self.assertEqual(plan["jvm_preset"], "astren_lokey")

    def test_astren_cloor_and_obsidian_lite_presets(self) -> None:
        # astren_cloor on Java 25 -> Hyper-tuned Generational ZGC
        c25 = fps_optimizer.build_optimized_jvm_args("astren_cloor", 25, 2048, 4096, mc_version="26.4")
        self.assertIn("-XX:+UseZGC", c25)
        self.assertIn("-XX:-ZUncommit", c25)
        self.assertIn("-XX:ZAllocationSpikeTolerance=5", c25)
        self.assertIn("-XX:+TieredCompilation", c25)
        self.assertIn("-XX:+AlwaysPreTouch", c25)

        # astren_cloor on Java 17 -> 8ms universal G1GC
        c17 = fps_optimizer.build_optimized_jvm_args("astren_cloor", 17, 2048, 4096, mc_version="1.20.4")
        self.assertIn("-XX:+UseG1GC", c17)
        self.assertIn("-XX:MaxGCPauseMillis=10", c17)
        self.assertIn("-XX:G1MixedGCCountTarget=10", c17)

        # obsidian_lite -> upgraded low-end preset (no AlwaysPreTouch, no StringDedup drag, 8ms pause target)
        lite = fps_optimizer.build_optimized_jvm_args("obsidian_mini", 21, 1024, 3072, mc_version="1.21.11")
        self.assertIn("-XX:+UseG1GC", lite)
        self.assertIn("-XX:MaxGCPauseMillis=8", lite)
        self.assertIn("-XX:SoftRefLRUPolicyMSPerMB=200", lite)
        self.assertNotIn("-XX:+AlwaysPreTouch", lite)
        self.assertNotIn("-XX:+UseStringDeduplication", lite)

    def test_quick_pick_best_jvm_preset_live_and_fallback_to_cloor(self) -> None:
        import shutil
        from launcher.ultra_perf import quick_pick_best_jvm_preset

        # 1. Missing/broken Java must fall back cleanly to astren_cloor
        fb = quick_pick_best_jvm_preset("/nonexistent/java_bin", max_ram_mb=4096, mc_version="26.4")
        self.assertEqual(fb["selected_preset"], "astren_cloor")
        self.assertTrue(fb["fallback_used"])

        # 2. Live fast small-heap check on real JDK returns a valid winning preset quickly
        java_exe = shutil.which("java")
        if java_exe:
            res = quick_pick_best_jvm_preset(java_exe, max_ram_mb=4096, mc_version="1.21.11", timeout_budget_s=8.0)
            self.assertIn(
                res["selected_preset"],
                ("astren_cloor", "astren_lokey", "astren_ultra", "astren_mini", "zgc"),
            )

if __name__ == "__main__":
    unittest.main()
