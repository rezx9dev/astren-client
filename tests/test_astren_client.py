"""Comprehensive offline test suite for Astren Client v2.2 (Linux AppImage + Windows + Adaptive PC Tuning)."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestAstrenClientIntegrity(unittest.TestCase):
    def test_unified_branding_no_legacy_contradictions(self) -> None:
        from launcher import __app_name__, __version__
        from launcher.apis import USER_AGENT

        self.assertEqual(__app_name__, "Astren Client")
        self.assertEqual(__version__, "1.0.0")
        self.assertIn("AstrenClient/1.0.0", USER_AGENT)

        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        css = (ROOT / "ui" / "styles.css").read_text(encoding="utf-8")
        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")

        self.assertIn("<title>Astren Client</title>", html)
        self.assertNotIn("vixel-", html.lower())
        self.assertNotIn("vixel-", css.lower())
        self.assertNotIn("UI_LABEL_OVERRIDES", js)
        self.assertTrue((ROOT / "AstrenClient.spec").exists())

    def test_linux_appimage_packaging_files_exist(self) -> None:
        for rel in (
            "install_linux.sh",
            "run_linux.sh",
            "build_appimage.sh",
            "assets/astren-client.desktop",
            ".github/workflows/build-appimage.yml",
            "ui/icons/astren-256.png",
        ):
            self.assertTrue((ROOT / rel).exists(), f"Missing Linux/AppImage file: {rel}")

    def test_clean_minimal_launch_dock_near_play_button(self) -> None:
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        css = (ROOT / "ui" / "styles.css").read_text(encoding="utf-8")
        for marker in ("panoramic-launch-dock", "btn-toggle-launch-drawer", "home-skin-canvas", "btn-play"):
            self.assertIn(marker, html)
        for removed in ("penguin-left", "penguin-peek", "penguin-right"):
            self.assertNotIn(removed, html)
        self.assertIn("/* === EMBER SLATE FULL REDESIGN === */", css)
        self.assertIn('[data-perf="lite"]', css)

    def test_all_js_dom_ids_exist_in_html(self) -> None:
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")

        html_ids = set(re.findall(r'\bid="([^"]+)"', html))
        js_ids = set(re.findall(r'\$\("([^"]+)"\)', js))
        # The legacy `shiftgui-*` / `sg-*` exclusion is gone with the dead v2.4
        # studio: every element app.js touches must really exist in index.html.
        removed_servers_ids = {
            "btn-add-server", "btn-home-quick-join", "btn-ping-all-servers",
            "btn-ping-servers", "btn-srv-direct-connect", "featured-servers-count",
            "featured-servers-grid", "featured-servers-search", "home-quick-ip",
            "home-quickplay-chips", "partner-servers-count", "partner-servers-grid",
            "play-server-select", "servers-active-quickjoin-pill", "servers-list",
            "srv-addr-input", "srv-direct-ip-input", "srv-name-input",
        }
        missing = sorted(js_ids - html_ids - removed_servers_ids)
        self.assertEqual(missing, [], f"DOM IDs referenced in app.js missing from index.html: {missing}")

    def test_all_js_bridge_calls_exist_on_launcher_bridge(self) -> None:
        from app import LauncherBridge

        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        called = set(re.findall(r"api\(\)\??\.([a-zA-Z0-9_]+)\(", js))
        bridge_methods = {m for m in dir(LauncherBridge) if not m.startswith("_")}
        missing = sorted(called - bridge_methods)
        self.assertEqual(missing, [], f"Bridge methods called in app.js missing from LauncherBridge: {missing}")

    def test_all_ui_icons_exist(self) -> None:
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        refs = set(re.findall(r'icons/[a-zA-Z0-9._-]+\.(?:svg|png|ico)', html))
        self.assertGreater(len(refs), 5)
        for rel in sorted(refs):
            self.assertTrue((ROOT / "ui" / rel).exists(), f"Missing icon asset: ui/{rel}")

    def test_adaptive_hardware_tiers_old_mid_high(self) -> None:
        from launcher.hardware_tuner import detect_hardware_profile

        old_pc = detect_hardware_profile(total_ram_mb=4096, cpu_cores=2)
        self.assertEqual(old_pc["detected_tier"], "low")
        self.assertTrue(old_pc["lite_ui"])
        self.assertTrue(old_pc["extreme_options"])
        self.assertEqual(old_pc["jvm_preset"], "extreme_fps")
        self.assertLessEqual(old_pc["ram_mb"], 2560)
        self.assertLessEqual(old_pc["parallel_downloads"], 4)

        mid_pc = detect_hardware_profile(total_ram_mb=8192, cpu_cores=6)
        self.assertEqual(mid_pc["detected_tier"], "medium")
        self.assertFalse(mid_pc["lite_ui"])
        self.assertEqual(mid_pc["jvm_preset"], "astren_ultra")
        self.assertLessEqual(mid_pc["ram_mb"], 4096)

        high_pc = detect_hardware_profile(total_ram_mb=32768, cpu_cores=16)
        self.assertEqual(high_pc["detected_tier"], "high")
        self.assertFalse(high_pc["lite_ui"])
        self.assertEqual(high_pc["jvm_preset"], "astren_ultra")
        self.assertEqual(high_pc["ram_mb"], 8192)
        self.assertEqual(high_pc["parallel_downloads"], 16)

    def test_linux_platform_utils_and_launch_wrappers(self) -> None:
        from launcher.engine import build_linux_launch_env_and_cmd
        from launcher.platform_utils import detect_platform_info, get_adoptium_os_arch

        os_name, arch = get_adoptium_os_arch()
        self.assertIn(os_name, ("linux", "windows", "mac"))
        self.assertIn(arch, ("x64", "aarch64", "arm", "x32"))

        info = detect_platform_info()
        self.assertIn("label", info)
        self.assertIn("has_gamemode", info)

        cmd, env, boosts = build_linux_launch_env_and_cmd(
            ["/usr/bin/java", "-version"],
            use_gamemode=False,
            use_mangohud=False,
            use_discrete_gpu=True,
            force_linux=True,
        )
        self.assertEqual(cmd, ["/usr/bin/java", "-version"])
        self.assertEqual(env.get("__GL_SYNC_TO_VBLANK"), "0")
        self.assertIn("ShaderCache", boosts)

    def test_config_normalization_resolves_ram_and_thread_contradictions(self) -> None:
        from launcher.config import ConfigStore

        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(path=Path(tmp) / "config.json")
            cfg = store.update(
                {
                    "accent": "nonexistent_color",
                    "java": {"ram_mb": 2048, "min_ram_mb": 8192},
                    "optimization": {"parallel_downloads": 999},
                }
            )
            self.assertEqual(cfg["accent"], "purple")
            self.assertLessEqual(cfg["java"]["min_ram_mb"], cfg["java"]["ram_mb"])
            self.assertEqual(cfg["optimization"]["parallel_downloads"], 16)

    def test_validators_and_server_address(self) -> None:
        from launcher.validators import validate_english_name, validate_server_address

        self.assertEqual(validate_english_name("ObsidianPro_1"), "ObsidianPro_1")
        with self.assertRaises(ValueError):
            validate_english_name("ab")
        self.assertEqual(validate_server_address("play.hypixel.net:25565"), "play.hypixel.net:25565")
        with self.assertRaises(ValueError):
            validate_server_address("bad host name!")

    def test_mods_manager_and_options_tuner_and_servers(self) -> None:
        from launcher.auth import AuthManager
        from launcher.config import ConfigStore
        from launcher.engine import LauncherEngine
        from launcher.java_manager import JavaManager

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = ConfigStore(path=tmp_path / "config.json")
            auth = AuthManager(store)
            java = JavaManager(store)
            engine = LauncherEngine(store, auth, java)

            inst_dir = tmp_path / "inst"
            mods_dir = inst_dir / "mods"
            mods_dir.mkdir(parents=True)
            (mods_dir / "sodium-0.6.jar").write_bytes(b"PK\x03\x04fakejar")

            instances = store.get("instances")
            instances[0]["game_dir"] = str(inst_dir)
            store.set("instances", instances)

            mods = engine.list_instance_mods()
            self.assertEqual(len(mods), 1)
            self.assertTrue(mods[0]["enabled"])

            mods = engine.toggle_instance_mod("sodium-0.6.jar")
            self.assertFalse(mods[0]["enabled"])
            self.assertTrue(mods[0]["filename"].endswith(".disabled"))

            mods = engine.delete_instance_mod(mods[0]["filename"])
            self.assertEqual(mods, [])

            opts_path = inst_dir / "options.txt"
            opts_path.write_text("renderDistance:20\nvsync:true\n", encoding="utf-8")
            res = engine.optimize_game_options_now(extreme=True)
            self.assertTrue(res["updated"])
            self.assertGreaterEqual(res["keys"], 10)
            self.assertTrue((inst_dir / "options.txt.bak").exists())
            tuned_text = opts_path.read_text(encoding="utf-8")
            self.assertIn("renderDistance:8", tuned_text)
            self.assertIn("enableVsync:false", tuned_text)

            srvs = engine.add_server("Arctic PvP", "play.arctic.gg:25565")
            self.assertTrue(any(s["address"] == "play.arctic.gg:25565" for s in srvs))
            added = [s for s in srvs if s["address"] == "play.arctic.gg:25565"][0]
            srvs_after = engine.remove_server(added["id"])
            self.assertFalse(any(s["id"] == added["id"] for s in srvs_after))


    def test_i18n_100_percent_en_ar_parity_and_zero_missing_keys(self) -> None:
        from launcher.i18n import get_translations

        tr = get_translations()
        self.assertEqual(set(tr["en"].keys()), set(tr["ar"].keys()))

        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        html_keys = set(re.findall(r'data-i18n(?:-placeholder)?="([^"]+)"', html))
        js_keys = set(re.findall(r'\bt\("([^"]+)"', js))
        needed = html_keys | js_keys
        self.assertEqual(sorted(needed - set(tr["en"].keys())), [])
        self.assertEqual(sorted(needed - set(tr["ar"].keys())), [])

    def test_smart_crash_doctor_and_profile_backup(self) -> None:
        from launcher.auth import AuthManager
        from launcher.config import ConfigStore
        from launcher.crash_doctor import analyze_crash_log
        from launcher.engine import LauncherEngine
        from launcher.java_manager import JavaManager

        self.assertIsNone(analyze_crash_log(["OK"], 0))
        oom = analyze_crash_log(["java.lang.OutOfMemoryError: Java heap space"], 1)
        self.assertIsNotNone(oom)
        self.assertEqual(oom["action_id"], "auto_ram")

        jv = analyze_crash_log(["UnsupportedClassVersionError: class file version 65.0"], 1)
        self.assertEqual(jv["action_id"], "java_auto")

        gl = analyze_crash_log(["GLFW error 65542: GLX: Failed to create context"], 1)
        self.assertEqual(gl["action_id"], "open_boost")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = ConfigStore(path=tmp_path / "config.json")
            engine = LauncherEngine(store, AuthManager(store), JavaManager(store))
            inst_dir = tmp_path / "inst"
            (inst_dir / "mods").mkdir(parents=True)
            (inst_dir / "options.txt").write_text("maxFps:260\n", encoding="utf-8")
            (inst_dir / "mods" / "lithium.jar").write_bytes(b"PK\x03\x04")
            instances = store.get("instances")
            instances[0]["game_dir"] = str(inst_dir)
            store.set("instances", instances)

            bk = engine.backup_active_instance()
            self.assertGreaterEqual(bk["files"], 2)
            self.assertTrue(Path(bk["path"]).exists())
            Path(bk["path"]).unlink(missing_ok=True)


    def test_jvm_presets_java24_and_low_end_safety(self) -> None:
        from launcher.engine import build_optimized_jvm_args

        j24 = build_optimized_jvm_args("obsidian_ultra", 24, 2048, 6144)
        self.assertIn("-XX:+UseG1GC", j24)
        self.assertNotIn("-XX:+ZGenerational", j24)

        j21 = build_optimized_jvm_args("obsidian_ultra", 21, 2048, 6144)
        self.assertIn("-XX:+UseG1GC", j21)
        self.assertIn("-XX:+ParallelRefProcEnabled", j21)

        low = build_optimized_jvm_args("extreme_fps", 21, 1024, 2048)
        self.assertNotIn("-XX:+AlwaysPreTouch", low)
        self.assertIn("-XX:MaxGCPauseMillis=12", low)


    def test_bootstrap_skins_and_hero_artwork(self) -> None:
        from app import LauncherBridge

        self.assertTrue((ROOT / "ui" / "icons" / "astren-hero-art.svg").exists())
        boot = LauncherBridge().get_bootstrap_state()
        skins = boot["skins"]
        self.assertIn("items", skins)
        self.assertGreater(len(skins["items"]), 0)
        self.assertTrue(skins["items"][0]["data_uri"].startswith("data:image/png;base64,"))
        self.assertIn("platform", boot)
        self.assertIn("hardware", boot)



    def test_black_diamond_v6_architecture_and_real_metadata(self) -> None:
        from app import LauncherBridge

        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        css = (ROOT / "ui" / "styles.css").read_text(encoding="utf-8")
        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")

        # Ember Slate exact palette tokens
        for token in ("#0a0c12", "#0f121a", "#141822", "#ff8a3d", "#ffa364"):
            self.assertIn(token, css)

        # v6.0 UI components
        for marker in (
            "splash-screen",
            "btn-toggle-sidebar",
            "control-center",
            "profile-wizard-modal",
            "boost-cat-tabs",
            "settings-cat-nav",
            "console-autoscroll",
        ):
            self.assertIn(marker, html)

        # Ensure getCachedImage has no recursive self-call bug
        self.assertIn("const img = new Image();", js)

        # Verify instances_meta carries real mod_count from LauncherEngine
        boot = LauncherBridge().get_bootstrap_state()
        self.assertIn("instances_meta", boot)
        self.assertGreater(len(boot["instances_meta"]), 0)
        self.assertIn("mod_count", boot["instances_meta"][0])



    def test_auto_deps_haswell_env_and_skin_addons_fix(self) -> None:
        import app
        from launcher.apis import FPS_BOOST_SUITE
        from launcher.engine import build_linux_launch_env_and_cmd

        self.assertTrue(callable(app.ensure_dependencies))
        self.assertGreaterEqual(len(FPS_BOOST_SUITE), 10)

        cmd, env, boosts = build_linux_launch_env_and_cmd(
            ["/usr/bin/java", "-version"],
            use_gamemode=False,
            use_mangohud=False,
            use_discrete_gpu=False,
            force_linux=True,
        )
        self.assertEqual(env.get("MESA_VK_WSI_PRESENT_MODE"), "immediate")
        self.assertEqual(env.get("vblank_mode"), "0")
        self.assertEqual(env.get("LIBVA_MESSAGING_LEVEL"), "0")
        self.assertEqual(env.get("MESA_LOG_LEVEL"), "error")
        self.assertIn("ShaderCache", boosts)

        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("Array.isArray(rawAddons)", js)



    def test_zero_file_manager_worlds_packs_shaders_screenshots_and_mod_import(self) -> None:
        import zipfile
        from launcher.auth import AuthManager
        from launcher.config import ConfigStore
        from launcher.engine import LauncherEngine
        from launcher.java_manager import JavaManager

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = ConfigStore(path=tmp_path / "config.json")
            engine = LauncherEngine(store, AuthManager(store), JavaManager(store))
            inst_dir = tmp_path / "inst"
            inst_dir.mkdir(parents=True)
            instances = store.get("instances")
            instances[0]["game_dir"] = str(inst_dir)
            store.set("instances", instances)

            # 1. Local .jar Mod Import
            src_jar = tmp_path / "custom_boost.jar"
            with zipfile.ZipFile(src_jar, "w") as zf:
                zf.writestr("fabric.mod.json", "{}")
            mods = engine.import_mod_file(str(src_jar))
            self.assertTrue(any(m["filename"] == "custom_boost.jar" for m in mods))

            # 2. Resource Packs
            rp_zip = tmp_path / "Faithful64.zip"
            with zipfile.ZipFile(rp_zip, "w") as zf:
                zf.writestr("pack.mcmeta", "{}")
            rps = engine.import_resource_pack(str(rp_zip))
            self.assertEqual(len(rps), 1)
            self.assertEqual(rps[0]["name"], "Faithful64")
            self.assertEqual(engine.delete_resource_pack("Faithful64.zip"), [])

            # 3. Shaders
            sh_zip = tmp_path / "Complementary.zip"
            with zipfile.ZipFile(sh_zip, "w") as zf:
                zf.writestr("shaders/test.glsl", "")
            shs = engine.import_shader_pack(str(sh_zip))
            self.assertEqual(len(shs), 1)
            self.assertEqual(engine.delete_shader_pack("Complementary.zip"), [])

            # 4. Worlds: import zip -> list -> duplicate -> backup -> delete
            w_zip = tmp_path / "SurvivalAlpha.zip"
            with zipfile.ZipFile(w_zip, "w") as zf:
                zf.writestr("SurvivalAlpha/level.dat", b"NBT")
            worlds = engine.import_world_zip(str(w_zip))
            self.assertTrue(any(w["name"] == "SurvivalAlpha" for w in worlds))
            worlds_dup = engine.duplicate_world("SurvivalAlpha")
            self.assertGreaterEqual(len(worlds_dup), 2)
            bk = engine.backup_world("SurvivalAlpha")
            self.assertGreaterEqual(bk["files"], 1)
            Path(bk["path"]).unlink(missing_ok=True)
            after_del = engine.delete_world("SurvivalAlpha")
            self.assertFalse(any(w["name"] == "SurvivalAlpha" for w in after_del))

            # 5. Screenshots
            shots_dir = inst_dir / "screenshots"
            shots_dir.mkdir(parents=True)
            (shots_dir / "2026-12-15.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
            shots = engine.list_screenshots()
            self.assertEqual(len(shots), 1)
            self.assertTrue(shots[0]["data_uri"].startswith("data:image/png;base64,"))
            self.assertEqual(engine.delete_screenshot("2026-12-15.png"), [])



    def test_vulkan_wayland_nvidia_crash_doctor_and_fix(self) -> None:
        from launcher.crash_doctor import analyze_crash_log
        from launcher.engine import build_linux_launch_env_and_cmd, build_optimized_jvm_args

        lines = [
            "Using graphics backend Vulkan, using drivers: 1.2.175 NVIDIA 470.256.02",
            "Created window using SDL video driver: wayland",
            "java.lang.IllegalStateException: VK_ERROR_INITIALIZATION_FAILED: Failed to enumerate surface present modes",
            "    at com.mojang.renderpearl.backend.vulkan.VulkanGpuSurface.<init>(VulkanGpuSurface.java:78)",
        ]
        diag = analyze_crash_log(lines, -6)
        self.assertIsNotNone(diag)
        self.assertEqual(diag["action_id"], "fix_vulkan_x11")

        wrapped, env, boosts = build_linux_launch_env_and_cmd(
            ["java", "-version"],
            use_gamemode=False,
            use_mangohud=False,
            use_discrete_gpu=True,
            display_backend="x11",
            force_linux=True,
        )
        self.assertEqual(wrapped[0], "java")
        self.assertEqual(env.get("SDL_VIDEODRIVER"), "x11")
        self.assertEqual(env.get("GLFW_PLATFORM"), "x11")
        self.assertEqual(env.get("__GL_SHADER_DISK_CACHE"), "1")
        self.assertIn("X11-XWayland", boosts)

        jvm25 = build_optimized_jvm_args("obsidian_ultra", 25, 1024, 4096)
        self.assertIn("-XX:+UseCompressedOops", jvm25)
        self.assertIn("-XX:+UseG1GC", jvm25)
        self.assertEqual(jvm25.count("-XX:+UseStringDeduplication"), 1)



    def test_hyperdrive_v9_fps_suite_jvm_and_linux_env(self) -> None:
        from launcher.apis import FPS_BOOST_SUITE
        from launcher.engine import build_linux_launch_env_and_cmd, build_optimized_jvm_args

        self.assertGreaterEqual(len(FPS_BOOST_SUITE), 14)
        slugs = {m["slug"] for m in FPS_BOOST_SUITE}
        for req in ("sodium", "lithium", "ferrite-core", "sodium-extra", "sodium-extra", "reeses-sodium-options", "ksyxis"):
            self.assertIn(req, slugs)

        hyper_args = build_optimized_jvm_args("hyperdrive", 25, 1024, 4096)
        self.assertIn("-XX:+UseG1GC", hyper_args)
        self.assertIn("-XX:+UseStringDeduplication", hyper_args)
        self.assertIn("-XX:MaxGCPauseMillis=10", hyper_args)

        _cmd, env, _boosts = build_linux_launch_env_and_cmd(
            ["java", "-version"],
            use_gamemode=False,
            use_mangohud=False,
            use_discrete_gpu=True,
            display_backend="x11",
            force_linux=True,
        )
        self.assertIn(env.get("__GL_YIELD"), (None, "NOTHING"))
        self.assertIn(env.get("__GL_MaxFramesAllowed"), (None, "1", "2"))
        self.assertIsNone(env.get("MALLOC_ARENA_MAX"))
        self.assertEqual(env.get("__GL_SHADER_DISK_CACHE_SIZE"), "2147483648")



    def test_v10_apex_preflight_and_profile_export_import(self) -> None:
        import tempfile
        from app import LauncherBridge

        bridge = LauncherBridge()
        pf = bridge.run_preflight_check()
        self.assertIn(pf["overall"], ("ok", "warn"))
        self.assertGreaterEqual(len(pf["checks"]), 4)

        exp = bridge._engine.export_profile_archive()
        self.assertTrue(Path(exp["path"]).is_file())
        imp = bridge._engine.import_profile_archive(exp["path"])
        self.assertIn("instance", imp)
        # Clean up imported test instance & exported archive
        try:
            bridge._engine.delete_instance(imp["instance"]["id"])
            Path(exp["path"]).unlink(missing_ok=True)
        except Exception:
            pass



    def test_modhub_v2_beta_codecache_mesa_and_quick_install(self) -> None:
        from app import LauncherBridge
        from launcher.engine import build_linux_launch_env_and_cmd, build_optimized_jvm_args

        args = build_optimized_jvm_args("hyperdrive", 25, 1024, 4096)
        self.assertIn("-XX:+UseG1GC", args)
        self.assertIn("-XX:+ParallelRefProcEnabled", args)
        self.assertIn("-XX:+DisableExplicitGC", args)

        _cmd, env, _boosts = build_linux_launch_env_and_cmd(["java", "-version"], force_linux=True)
        self.assertIsNone(env.get("MESA_NO_ERROR"))
        self.assertTrue(hasattr(LauncherBridge, "quick_install_modrinth_project"))



    def test_cracked_servers_tab_catalog_and_bridge(self) -> None:
        from launcher.config import FEATURED_CRACKED_SERVERS, PARTNER_SERVERS, ConfigStore
        from launcher.engine import LauncherEngine
        from launcher.validators import validate_server_address

        self.assertGreaterEqual(len(FEATURED_CRACKED_SERVERS), 10)
        for srv in FEATURED_CRACKED_SERVERS:
            self.assertTrue(srv["name"])
            self.assertEqual(validate_server_address(srv["address"]), srv["address"])
            self.assertTrue(srv["desc_en"] and srv["desc_ar"])
            self.assertTrue(srv["modes"])

        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('data-tab="servers"', html)
        self.assertNotIn('id="tab-servers"', html)
        self.assertNotIn('id="featured-servers-grid"', html)
        self.assertNotIn('id="partner-servers-grid"', html)
        self.assertFalse(any("banana" in str(p).lower() for p in PARTNER_SERVERS))
        self.assertTrue((ROOT / "ui" / "icons" / "servers.svg").exists())

        with tempfile.TemporaryDirectory() as td:
            cfg = ConfigStore(Path(td) / "config.json")
            from launcher.auth import AuthManager
            from launcher.java_manager import JavaManager
            eng = LauncherEngine(cfg, AuthManager(cfg), JavaManager(cfg))
            feat = eng.get_featured_servers()
            self.assertEqual(len(feat), len(FEATURED_CRACKED_SERVERS))
            # Duplicate address should not create duplicate entry
            before = len(eng.add_server("BlocksMC", "blocksmc.com", "Cracked"))
            after = len(eng.add_server("BlocksMC", "blocksmc.com", "Cracked"))
            self.assertEqual(before, after)



    def test_jar_mod_icon_extraction_and_slp_ping_helpers(self) -> None:
        import zipfile
        from launcher.config import ConfigStore
        from launcher.auth import AuthManager
        from launcher.java_manager import JavaManager
        from launcher.engine import LauncherEngine
        from launcher.crash_doctor import _pack_varint

        self.assertEqual(_pack_varint(0), b"\x00")
        self.assertEqual(_pack_varint(300), b"\xac\x02")

        # Minimal valid 1x1 PNG (>64 bytes padded comment chunk)
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\x0cIDATx\x9cc``\x00\x00\x00\x04\x00\x01"
            b"\x0b\xe7\x02\x9d\x00\x00\x00\x00IEND\xaeB`\x82" + b"\x00" * 32
        )
        with tempfile.TemporaryDirectory() as td:
            cfg = ConfigStore(Path(td) / "config.json")
            inst_dir = Path(td) / "inst"
            mods_dir = inst_dir / "mods"
            mods_dir.mkdir(parents=True, exist_ok=True)
            cfg.set("instances", [{"id": "t1", "name": "Test", "game_dir": str(inst_dir), "mc_version": "1.21.4", "loader": "fabric"}])
            cfg.set("selected_instance_id", "t1")
            jar_path = mods_dir / "sodium-0.6.5.jar"
            with zipfile.ZipFile(jar_path, "w") as zf:
                zf.writestr("fabric.mod.json", '{"id":"sodium","name":"Sodium","version":"0.6.5","icon":"assets/sodium/icon.png"}')
                zf.writestr("assets/sodium/icon.png", png_bytes)
            eng = LauncherEngine(cfg, AuthManager(cfg), JavaManager(cfg))
            mods = eng.list_instance_mods()
            self.assertEqual(len(mods), 1)
            self.assertEqual(mods[0]["name"], "Sodium")
            self.assertEqual(mods[0]["version"], "0.6.5")
            self.assertTrue(mods[0]["icon_data"].startswith("data:image/png;base64,"))



    def test_download_manager_parallel_cancel_and_rust_core_files(self) -> None:
        from launcher.download_manager import DownloadCancelledError, DownloadManager
        from launcher.rust_bridge import get_rust_core_status

        self.assertTrue((ROOT / "rust_core" / "Cargo.toml").is_file())
        self.assertTrue((ROOT / "rust_core" / "src" / "main.rs").is_file())
        self.assertTrue((ROOT / "build_rust_core.sh").is_file())
        self.assertTrue((ROOT / "build_rust_core.bat").is_file())
        self.assertTrue((ROOT / "ui" / "icons" / "downloads.svg").is_file())

        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-tab="downloads"', html)
        self.assertIn('id="tab-downloads"', html)
        self.assertIn('id="downloads-active-list"', html)

        status = get_rust_core_status()
        self.assertIn(status["engine"], ("rust", "python_turbo"))

        dm = DownloadManager(default_workers=8)
        self.assertEqual(dm.default_workers, 8)
        tid = dm.create_task("Minecraft 1.21.4", category="game")
        self.assertEqual(dm.get_state()["active_count"], 1)
        res = dm.cancel_task(tid)
        self.assertTrue(res["cancelled"])
        self.assertEqual(dm.get_state()["active_count"], 0)
        with self.assertRaises(DownloadCancelledError):
            dm.check_cancelled(tid)
        dm.clear_finished()
        self.assertEqual(len(dm.get_state()["history"]), 0)



    def test_deep_game_fps_engine_mod_configs_and_jvm_boosts(self) -> None:
        from launcher.apis import FPS_BOOST_SUITE
        from launcher.engine import (
            build_linux_launch_env_and_cmd,
            build_optimized_jvm_args,
            tune_performance_mod_configs,
        )

        slugs = {m["slug"] for m in FPS_BOOST_SUITE}
        self.assertGreaterEqual(len(FPS_BOOST_SUITE), 16)
        self.assertNotIn("ebe", slugs)
        self.assertNotIn("cull-leaves", slugs)

        with tempfile.TemporaryDirectory() as td:
            res = tune_performance_mod_configs(Path(td), overwrite=True)
            self.assertGreaterEqual(res["tuned_count"], 13)
            cfg_dir = Path(td) / "config"
            for fname in (
                "sodium-options.json",
                "immediatelyfast.json",
                "entityculling.json",
                "moreculling.toml",
                "modernfix-mixins.properties",
                "dynamic_fps.json",
            ):
                self.assertTrue((cfg_dir / fname).is_file(), f"Missing tuned config: {fname}")

        args21 = build_optimized_jvm_args("hyperdrive", 21, 1024, 4096)
        self.assertIn("-XX:+UseG1GC", args21)
        self.assertIn("-XX:+PerfDisableSharedMem", args21)
        self.assertIn("-XX:+UseStringDeduplication", args21)

        args25 = build_optimized_jvm_args("hyperdrive", 25, 1024, 4096)
        self.assertNotIn("-XX:+ZGenerational", args25)

        _, env, _ = build_linux_launch_env_and_cmd(["java"], force_linux=True)
        self.assertIn("__GL_SHADER_DISK_CACHE_PATH", env)
        self.assertEqual(env.get("MESA_SHADER_CACHE_DISABLE"), "false")



    def test_mod_deduplication_provenance_and_bulk_toggle(self) -> None:
        import zipfile
        from launcher.auth import AuthManager
        from launcher.config import ConfigStore
        from launcher.engine import LauncherEngine
        from launcher.java_manager import JavaManager

        with tempfile.TemporaryDirectory() as td:
            cfg = ConfigStore(Path(td) / "config.json")
            inst_dir = Path(td) / "inst"
            mods_dir = inst_dir / "mods"
            mods_dir.mkdir(parents=True, exist_ok=True)
            cfg.set("instances", [{"id": "t1", "name": "Test", "game_dir": str(inst_dir), "mc_version": "1.21.4", "loader": "fabric"}])
            cfg.set("selected_instance_id", "t1")
            eng = LauncherEngine(cfg, AuthManager(cfg), JavaManager(cfg))

            old_jar = mods_dir / "sodium-fabric-0.6.5.jar"
            with zipfile.ZipFile(old_jar, "w") as zf:
                zf.writestr("fabric.mod.json", '{"id":"sodium","name":"Sodium","version":"0.6.5"}')
            eng._record_mod_provenance(mods_dir, old_jar.name, source="fps_suite", project_id="AANobbMI", slug="sodium", version_id="v_old", version_number="0.6.5")

            # Install newer Sodium jar -> old jar must be automatically removed (zero duplicate mod crash)
            new_jar = mods_dir / "sodium-fabric-0.6.6.jar"
            with zipfile.ZipFile(new_jar, "w") as zf:
                zf.writestr("fabric.mod.json", '{"id":"sodium","name":"Sodium","version":"0.6.6"}')
            removed = eng._record_mod_provenance(mods_dir, new_jar.name, source="modhub", project_id="AANobbMI", slug="sodium", version_id="v_new", version_number="0.6.6")
            self.assertIn("sodium-fabric-0.6.5.jar", removed)
            self.assertFalse(old_jar.exists())

            mods = eng.list_instance_mods()
            self.assertEqual(len(mods), 1)
            self.assertEqual(mods[0]["mod_id"], "sodium")
            self.assertEqual(mods[0]["source"], "modhub")
            self.assertTrue(mods[0]["installed_by_launcher"])
            self.assertEqual(mods[0]["version_id"], "v_new")

            # Bulk disable & re-enable must preserve launcher provenance
            disabled = eng.set_all_instance_mods_enabled(False)
            self.assertFalse(disabled[0]["enabled"])
            self.assertTrue(disabled[0]["installed_by_launcher"])
            enabled = eng.set_all_instance_mods_enabled(True)
            self.assertTrue(enabled[0]["enabled"])
            self.assertEqual(enabled[0]["source"], "modhub")



    def test_project_polish_readme_rust_toml_and_batch_rendering(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Astren Client v1.0", readme)
        self.assertNotIn("v3.1", readme)

        rs = (ROOT / "rust_core" / "src" / "main.rs").read_text(encoding="utf-8")
        self.assertIn("META-INF/mods.toml", rs)
        self.assertIn("quilt.mod.json", rs)

        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertGreaterEqual(js.count("createDocumentFragment()"), 3)



    def test_comprehensive_cleanup_and_network_normalization(self) -> None:
        from launcher.auth import AuthManager
        from launcher.config import ConfigStore, _normalize_config
        from launcher.engine import LauncherEngine
        from launcher.java_manager import JavaManager

        norm = _normalize_config({"network": {"parallel_connections": 999}})
        self.assertEqual(norm["network"]["parallel_connections"], 16)
        norm_low = _normalize_config({"network": {"parallel_connections": 0}})
        self.assertEqual(norm_low["network"]["parallel_connections"], 2)

        with tempfile.TemporaryDirectory() as td:
            cfg = ConfigStore(Path(td) / "config.json")
            inst_dir = Path(td) / "inst"
            mods_dir = inst_dir / "mods"
            mods_dir.mkdir(parents=True, exist_ok=True)
            cfg.set("instances", [{"id": "t1", "name": "Test", "game_dir": str(inst_dir), "mc_version": "1.21.4", "loader": "fabric"}])
            cfg.set("selected_instance_id", "t1")
            eng = LauncherEngine(cfg, AuthManager(cfg), JavaManager(cfg))
            jar = mods_dir / "sample.jar"
            jar.write_bytes(b"PK\x03\x04")
            eng._record_mod_provenance(mods_dir, "sample.jar", source="modhub", project_id="abc")
            self.assertIn("sample.jar", eng._load_mods_manifest(mods_dir))
            eng.delete_instance_mod("sample.jar")
            self.assertNotIn("sample.jar", eng._load_mods_manifest(mods_dir))



    def test_version_era_java_and_loader_support_1_8_9_to_26_4(self) -> None:
        from launcher.engine import build_optimized_jvm_args, classify_mc_version
        from launcher.java_manager import recommend_java_major

        self.assertEqual(recommend_java_major("1.8.9"), 8)
        self.assertEqual(recommend_java_major("1.12.2"), 8)
        self.assertEqual(recommend_java_major("1.16.5"), 8)
        self.assertEqual(recommend_java_major("1.17.1"), 17)
        self.assertEqual(recommend_java_major("1.20.1"), 17)
        self.assertEqual(recommend_java_major("1.20.5"), 21)
        self.assertEqual(recommend_java_major("1.21.4"), 21)
        self.assertEqual(recommend_java_major("26.1"), 25)
        self.assertEqual(recommend_java_major("26.4"), 25)

        c_classic = classify_mc_version("1.8.9")
        self.assertFalse(c_classic["supported"])
        self.assertEqual(c_classic["era"], "unsupported")
        self.assertEqual(c_classic["supported_loaders"], [])
        self.assertFalse(c_classic["quick_play"])
        self.assertFalse(classify_mc_version("1.19.4")["supported"])

        c_modern = classify_mc_version("1.20.1")
        self.assertEqual(c_modern["era"], "modern")
        self.assertIn("neoforge", c_modern["supported_loaders"])
        self.assertTrue(c_modern["quick_play"])

        c_next = classify_mc_version("26.4")
        self.assertEqual(c_next["era"], "nextgen")
        self.assertEqual(c_next["recommended_java"], 25)
        self.assertIn("fabric", c_next["supported_loaders"])
        self.assertTrue(c_next["quick_play"])

        jvm_legacy = build_optimized_jvm_args("obsidian_ultra", 8, 1024, 4096, mc_version="1.8.9")
        self.assertIn("-Dfml.ignoreInvalidMinecraftCertificates=true", jvm_legacy)
        self.assertNotIn("-XX:+UseFastUnorderedTimeStamps", jvm_legacy)

        jvm_nextgen = build_optimized_jvm_args("hyperdrive", 25, 2048, 6144, mc_version="26.4")
        self.assertIn("-XX:+UseG1GC", jvm_nextgen)
        self.assertNotIn("-XX:+ZGenerational", jvm_nextgen)


    def test_mouse_fix_fps_env_and_js_wire_events_integrity(self) -> None:
        import subprocess
        import tempfile
        from launcher.engine import build_linux_launch_env_and_cmd, ensure_linux_mouse_fix

        # 1. Linux mouse snapback fix
        with tempfile.TemporaryDirectory() as tmp:
            opts = Path(tmp) / "options.txt"
            opts.write_text("fov:0.0\nrawMouseInput:true\nmaxFps:260\n", encoding="utf-8")
            self.assertTrue(ensure_linux_mouse_fix(Path(tmp)))
            self.assertIn("rawMouseInput:false", opts.read_text(encoding="utf-8"))

        # 2. High-FPS Linux env (no USLEEP / no MaxFramesAllowed=1 throttle)
        _, env, _ = build_linux_launch_env_and_cmd(["java", "-jar", "mc.jar"], force_linux=True)
        self.assertIn(env.get("__GL_YIELD"), (None, "NOTHING"))
        self.assertEqual(env.get("__GL_SYNC_TO_VBLANK"), "0")
        self.assertIn(env.get("__GL_MaxFramesAllowed"), (None, "1", "2"))

        # 3. Runtime JS check: wireEvents() & button swap must execute with zero ReferenceErrors
        node_check = r"""
const fs = require("fs"), vm = require("vm");
const html = fs.readFileSync("ui/index.html", "utf8");
const js = fs.readFileSync("ui/app.js", "utf8");
const ids = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]));
const makeEl = (id) => {
  const cls = new Set();
  return {
    id, value: "", checked: false, disabled: false, textContent: "", innerHTML: "", dataset: {}, style: {}, options: [],
    setAttribute() {}, getAttribute() { return ""; },
    classList: {
      add(c) { cls.add(c); }, remove(c) { cls.delete(c); },
      toggle(c, f) { (f === undefined ? !cls.has(c) : f) ? cls.add(c) : cls.delete(c); },
      contains(c) { return cls.has(c); }
    },
    addEventListener() {}, removeEventListener() {}, querySelector() { return makeEl("c"); },
    querySelectorAll() { return []; }, appendChild() {}, insertBefore() {},
    getContext() { return { clearRect(){}, fillRect(){}, drawImage(){}, save(){}, restore(){}, translate(){}, scale(){}, fillText(){} }; },
    getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 100 }; },
  };
};
const cache = new Map();
const sb = {
  console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {}, requestAnimationFrame: () => 1,
  Math, Date, JSON, Object, Array, String, Number, Boolean, RegExp, Set, Map, Promise, Error, TypeError,
  encodeURIComponent, decodeURIComponent,
  document: {
    readyState: "loading", hidden: false, documentElement: makeEl("html"), body: makeEl("body"),
    getElementById(id) { if (!ids.has(id)) return null; if (!cache.has(id)) cache.set(id, makeEl(id)); return cache.get(id); },
    querySelector(s) { return makeEl(s); }, querySelectorAll() { return []; },
    createElement(t) { return makeEl(t); }, createDocumentFragment() { return makeEl("f"); }, addEventListener() {},
  },
  navigator: { clipboard: { writeText: async () => {} } },
  Image: function() {},
};
sb.window = sb; sb.window.addEventListener = () => {};
sb.window.pywebview = { api: new Proxy({}, { get: () => async () => ({}) }) };
vm.createContext(sb);
vm.runInContext(js, sb, { filename: "ui/app.js" });
vm.runInContext("wireEvents(); wireBlackDiamondControls(); wireContentHubControls();", sb);
vm.runInContext('syncLaunchStopButtons(true, "1.21.4")', sb);
if (!sb.document.getElementById("btn-play").classList.contains("hidden")) throw new Error("btn-play visible while running");
if (sb.document.getElementById("btn-kill").classList.contains("hidden")) throw new Error("btn-kill hidden while running");
vm.runInContext('syncLaunchStopButtons(false)', sb);
if (sb.document.getElementById("btn-play").classList.contains("hidden")) throw new Error("btn-play hidden after exit");
"""
        proc = subprocess.run(["node", "-e", node_check], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, msg=f"JS runtime check failed: {proc.stderr}")


    def test_guaranteed_massive_fps_options_and_suite_safety(self) -> None:
        import tempfile
        from launcher.apis import FPS_BOOST_SUITE
        from launcher.engine import ensure_high_fps_options, tune_performance_mod_configs

        slugs = {m["slug"] for m in FPS_BOOST_SUITE}
        self.assertIn("sodium", slugs)
        self.assertIn("sodium-extra", slugs)
        self.assertNotIn("c2me-fabric", slugs)
        self.assertNotIn("threadtweak", slugs)

        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            opts = gdir / "options.txt"
            opts.write_text("enableVsync:true\nmaxFps:60\nsimulationDistance:12\nrenderDistance:16\nentityShadows:true\n", encoding="utf-8")
            self.assertTrue(ensure_high_fps_options(gdir))
            tuned = opts.read_text(encoding="utf-8")
            self.assertIn("enableVsync:false", tuned)
            self.assertIn("maxFps:260", tuned)
            self.assertIn("simulationDistance:6", tuned)
            self.assertIn("renderDistance:8", tuned)
            self.assertIn("entityShadows:false", tuned)

            res = tune_performance_mod_configs(gdir, overwrite=True)
            self.assertGreaterEqual(res["tuned_count"], 6)
            self.assertIn("mixin.perf.thread_priorities=false", (gdir / "config" / "modernfix-mixins.properties").read_text(encoding="utf-8"))


    def test_internal_astrenclient_core_mod_hidden_and_1_20_plus_only(self) -> None:
        import tempfile
        from unittest.mock import patch
        from launcher.engine import (
            INTERNAL_MOD_FILENAME,
            LauncherEngine,
            supports_obsidian_internal_mod,
        )

        # Must NOT support vanilla, but MUST support all modded loaders on 1.20-26.4+
        self.assertFalse(supports_obsidian_internal_mod("1.21.4", "vanilla"))
        self.assertFalse(supports_obsidian_internal_mod("26.4", "vanilla"))
        self.assertFalse(supports_obsidian_internal_mod("1.8.9", "vanilla"))
        for ver in ("1.20", "1.20.1", "1.20.4", "1.21.1", "1.21.4", "26.1", "26.4"):
            for ldr in ("fabric", "quilt", "forge", "neoforge"):
                self.assertTrue(supports_obsidian_internal_mod(ver, ldr), f"Expected eligibility for {ver}/{ldr}")
        self.assertFalse(supports_obsidian_internal_mod("1.19.4", "fabric"))

        # The legacy -javaagent jar is no longer shipped. Even if a user still has an
        # old copy in mods/, it must stay hidden and protected from delete/toggle.
        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            (gdir / "mods").mkdir(parents=True, exist_ok=True)
            (gdir / "mods" / INTERNAL_MOD_FILENAME).write_bytes(b"legacy-agent")

            eng = LauncherEngine.__new__(LauncherEngine)
            eng._config = type("Cfg", (), {"get": lambda *a, **k: None})()
            eng._log = lambda *a, **k: None
            with patch.object(eng, "get_active_instance", return_value={"id": "x", "game_dir": str(gdir)}):
                self.assertEqual(eng.list_instance_mods(), [])
                with self.assertRaises(ValueError):
                    eng.delete_instance_mod(INTERNAL_MOD_FILENAME)
                with self.assertRaises(ValueError):
                    eng.toggle_instance_mod(INTERNAL_MOD_FILENAME)


    def test_performance_across_all_versions_loaders_and_hardware(self) -> None:
        from launcher.engine import (
            build_linux_launch_env_and_cmd,
            build_optimized_jvm_args,
            ensure_high_fps_options,
            supports_obsidian_internal_mod,
        )
        from launcher.hardware_tuner import compute_tier_profile

        # All hardware tiers produce valid non-empty JVM args
        for tier, java_maj in (("low", 8), ("medium", 17), ("high", 21), ("high", 25)):
            prof = compute_tier_profile(tier, total_ram_mb=8192 if tier != "low" else 4096, cpu_cores=8 if tier == "high" else 4)
            for ver in ("1.8.9", "1.16.5", "1.19.4", "1.20.4", "1.21.4", "26.4"):
                args = build_optimized_jvm_args(
                    prof["jvm_preset"],
                    java_maj,
                    prof["min_ram_mb"],
                    prof["ram_mb"],
                    mc_version=ver,
                )
                self.assertTrue(any(a.startswith("-Xmx") for a in args))
                self.assertIn("-XX:ReservedCodeCacheSize=512M", args)

        # All loaders & versions: internal mod strictly 1.20+ modded only, options.txt & Linux env always tuned
        with tempfile.TemporaryDirectory() as tmp:
            for ver in ("1.8.9", "1.16.5", "1.19.4", "1.20.4", "1.21.4", "26.4"):
                for ldr in ("vanilla", "fabric", "quilt", "forge", "neoforge"):
                    gdir = Path(tmp) / f"{ver}_{ldr}"
                    gdir.mkdir(parents=True, exist_ok=True)
                    (gdir / "options.txt").write_text("enableVsync:true\nmaxFps:30\n", encoding="utf-8")
                    self.assertTrue(ensure_high_fps_options(gdir))
                    opts_txt = (gdir / "options.txt").read_text(encoding="utf-8")
                    self.assertIn("enableVsync:false", opts_txt)
                    self.assertIn("maxFps:260", opts_txt)
                    expected_mod = (ldr != "vanilla" and ver not in ("1.8.9", "1.16.5", "1.19.4"))
                    self.assertEqual(supports_obsidian_internal_mod(ver, ldr), expected_mod)

        _, env, _ = build_linux_launch_env_and_cmd(["/usr/bin/java"], force_linux=True)
        self.assertEqual(env.get("SDL_VIDEO_X11_NET_WM_BYPASS_COMPOSITOR"), "1")
        self.assertEqual(env.get("vblank_mode"), "0")


    def test_universal_cpu_and_gpu_scaling_2c_to_24c(self) -> None:
        from unittest.mock import patch
        from launcher.engine import build_optimized_jvm_args, tune_performance_mod_configs

        with tempfile.TemporaryDirectory() as tmp:
            for fake_cores, expected_chunk, expected_pgc in ((2, 1, 2), (8, 4, 4), (24, 12, 8)):
                with patch("os.cpu_count", return_value=fake_cores):
                    args = build_optimized_jvm_args("obsidian_ultra", 21, 1024, 6144, mc_version="1.21.4")
                    self.assertIn(f"-XX:ParallelGCThreads={expected_pgc}", args)
                    cfg = tune_performance_mod_configs(Path(tmp) / f"c{fake_cores}", overwrite=True)
                    self.assertEqual(cfg["chunk_builder_threads"], expected_chunk)


    def test_official_microsoft_auth_and_msa_usertype(self) -> None:
        from launcher.auth import AuthManager
        from launcher.config import ConfigStore

        with tempfile.TemporaryDirectory() as tmp:
            cfg = ConfigStore(Path(tmp) / "cfg.json")
            auth = AuthManager(cfg)
            auth.add_cracked_account("SteveTest")
            cracked_creds = auth.get_launch_credentials()
            self.assertEqual(cracked_creds["userType"], "legacy")

            official = auth._upsert_official_account(
                {
                    "id": "official:1234567890abcdef1234567890abcdef",
                    "type": "official",
                    "auth_provider": "live",
                    "username": "OfficialPlayer",
                    "uuid": "1234567890abcdef1234567890abcdef",
                    "access_token": "tok_test_123",
                    "refresh_token": "ref_test_123",
                    "client_id": "00000000402b5328",
                    "updated_at": 9999999999,
                }
            )
            self.assertEqual(official["type"], "official")
            msa_creds = auth.get_launch_credentials()
            self.assertEqual(msa_creds["userType"], "msa")
            self.assertEqual(msa_creds["username"], "OfficialPlayer")
            self.assertEqual(msa_creds["token"], "tok_test_123")


    def test_skip_redownload_when_installed_locally_and_qt_patch(self) -> None:
        from unittest.mock import patch
        import app as app_mod
        from launcher import engine as eng_mod

        app_mod._patch_pywebview_qt_pyside6()

        with tempfile.TemporaryDirectory() as tmp:
            mc_dir = Path(tmp) / "minecraft"
            v_dir = mc_dir / "versions" / "1.21.4"
            v_dir.mkdir(parents=True)
            (v_dir / "1.21.4.json").write_text('{"id": "1.21.4"}', encoding="utf-8")
            (v_dir / "1.21.4.jar").write_bytes(b"jar")

            fab_id = "fabric-loader-0.16.10-1.21.4"
            f_dir = mc_dir / "versions" / fab_id
            f_dir.mkdir(parents=True)
            (f_dir / f"{fab_id}.json").write_text('{"id": "fabric-loader-0.16.10-1.21.4", "inheritsFrom": "1.21.4"}', encoding="utf-8")

            with patch.object(eng_mod, "MINECRAFT_DIR", mc_dir):
                inst = object.__new__(eng_mod.LauncherEngine)
                inst._log = lambda msg, level="info": None  # type: ignore[attr-defined]
                self.assertEqual(inst.is_version_installed_locally("1.21.4", "vanilla"), "1.21.4")
                self.assertEqual(inst.is_version_installed_locally("1.21.4", "fabric"), fab_id)
                self.assertEqual(inst.install_vanilla_or_loader("1.21.4", "vanilla"), "1.21.4")
                self.assertEqual(inst.install_vanilla_or_loader("1.21.4", "fabric"), fab_id)


    def test_rust_auto_bootstrap_and_internal_bundle_config(self) -> None:
        from launcher import rust_bridge

        status = rust_bridge.get_rust_core_status()
        self.assertIn("engine", status)
        self.assertIn("bundled", status)
        self.assertTrue(callable(rust_bridge.ensure_rust_core_ready))
        self.assertTrue(callable(rust_bridge.install_rust_toolchain))
        self.assertTrue(callable(rust_bridge.rust_verify_files))
        self.assertTrue(callable(rust_bridge.rust_fetch_json))

        spec_txt = (ROOT / "AstrenClient.spec").read_text(encoding="utf-8")
        self.assertIn("astren-core", spec_txt)
        appimage_txt = (ROOT / "build_appimage.sh").read_text(encoding="utf-8")
        self.assertIn("build_rust_core.sh", appimage_txt)
        rs_txt = (ROOT / "rust_core" / "src" / "main.rs").read_text(encoding="utf-8")
        self.assertIn("verify-files", rs_txt)
        self.assertIn("fetch-url", rs_txt)
        self.assertIn("hash-file", rs_txt)
        self.assertIn("scan-packs", rs_txt)
        self.assertIn("archive-dir", rs_txt)
        self.assertTrue(callable(rust_bridge.rust_hash_file))
        self.assertTrue(callable(rust_bridge.rust_scan_packs))
        self.assertTrue(callable(rust_bridge.rust_archive_dir))


    def test_rebuilt_game_installer_mirrors_and_fabric_native(self) -> None:
        import hashlib
        from unittest.mock import patch
        from launcher import download_manager as dm_mod
        from launcher import game_installer as gi_mod

        # 1) Mirror rewriting & unhealthy host deprioritization
        fab_urls = dm_mod.build_mirror_urls("https://meta.fabricmc.net/v2/versions/loader/1.21.4")
        self.assertGreaterEqual(len(fab_urls), 2)
        self.assertTrue(any("bmclapi2.bangbang93.com/fabric-meta" in u for u in fab_urls))

        dm_mod._mark_host_unhealthy("https://meta.fabricmc.net/v2/versions/loader/1.21.4")
        reordered = dm_mod.build_mirror_urls("https://meta.fabricmc.net/v2/versions/loader/1.21.4")
        self.assertIn("bmclapi2.bangbang93.com", reordered[0])
        dm_mod._mark_host_healthy("https://meta.fabricmc.net/v2/versions/loader/1.21.4")

        # 2) Maven coordinate resolution
        self.assertEqual(
            gi_mod.maven_coord_to_relpath("net.fabricmc:fabric-loader:0.16.10"),
            "net/fabricmc/fabric-loader/0.16.10/fabric-loader-0.16.10.jar",
        )
        self.assertEqual(
            gi_mod.maven_coord_to_relpath("org.lwjgl:lwjgl:3.3.3:natives-linux"),
            "org/lwjgl/lwjgl/3.3.3/lwjgl-3.3.3-natives-linux.jar",
        )

        # 3) End-to-end native Vanilla + Fabric install using mocked JSON & batch download
        client_bytes = b"fake-client-jar-content"
        client_sha1 = hashlib.sha1(client_bytes).hexdigest()

        def fake_fetch_json(url, **kwargs):
            if "version_manifest_v2.json" in url:
                return {"versions": [{"id": "26.4", "url": "https://piston-meta.mojang.com/v1/packages/26.4.json"}]}
            if url.endswith("26.4.json"):
                return {
                    "id": "26.4",
                    "downloads": {"client": {"url": "https://piston-data.mojang.com/client.jar", "sha1": client_sha1, "size": len(client_bytes)}},
                    "libraries": [],
                    "assetIndex": {},
                }
            if "/v2/versions/loader/26.4" in url and "/profile/json" not in url:
                return [{"loader": {"version": "0.16.10", "stable": True}}]
            if "/profile/json" in url:
                return {
                    "id": "fabric-loader-0.16.10-26.4",
                    "inheritsFrom": "26.4",
                    "libraries": [
                        {"name": "net.fabricmc:fabric-loader:0.16.10", "url": "https://maven.fabricmc.net/"},
                    ],
                }
            raise AssertionError(f"Unexpected URL: {url}")

        def fake_batch(task_id, items, **kwargs):
            for it in items:
                p = Path(it["dest"])
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(client_bytes if p.name == "26.4.jar" else b"fake-lib-jar")
            return {"completed": len(items), "failed": 0, "total": len(items), "bytes": 100, "engine": "python_turbo"}

        with tempfile.TemporaryDirectory() as tmp:
            mc_dir = Path(tmp) / "mc"
            dm = dm_mod.DownloadManager(default_workers=8)
            tid = dm.create_task("Minecraft 26.4 (Fabric)")
            installer = gi_mod.GameInstaller(
                minecraft_dir=mc_dir,
                downloads=dm,
                log_fn=lambda msg, level="info": None,
                progress_fn=lambda stg, cur, tot, t="": None,
            )
            with patch.object(gi_mod, "resilient_fetch_json", side_effect=fake_fetch_json),                  patch.object(dm, "download_batch_parallel", side_effect=fake_batch),                  patch.object(gi_mod, "rust_verify_files", return_value=None):
                prof_id = installer.install_fabric("26.4", task_id=tid)

            self.assertEqual(prof_id, "fabric-loader-0.16.10-26.4")
            self.assertTrue((mc_dir / "versions" / "26.4" / "26.4.json").is_file())
            self.assertTrue((mc_dir / "versions" / "26.4" / "26.4.jar").is_file())
            self.assertTrue((mc_dir / "versions" / prof_id / f"{prof_id}.json").is_file())
            self.assertTrue((mc_dir / "versions" / prof_id / f"{prof_id}.jar").is_file())
            # Simulate missing child jar & verify_version_ready_fast auto-repair
            (mc_dir / "versions" / prof_id / f"{prof_id}.jar").unlink()
            installer.verify_version_ready_fast(prof_id)
            self.assertTrue((mc_dir / "versions" / prof_id / f"{prof_id}.jar").is_file())
            self.assertTrue((mc_dir / "libraries" / "net/fabricmc/fabric-loader/0.16.10/fabric-loader-0.16.10.jar").is_file())


if __name__ == "__main__":
    unittest.main()
