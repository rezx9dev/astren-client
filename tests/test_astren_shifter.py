"""Comprehensive unit tests for AstrenShifter v1.0.0 (MIT clean-room Shift GUI & HUD)."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from launcher import engine
from launcher.shifter_manager import (
    CARBON_ACCENT_SWATCHES,
    SHIFTER_MODULES,
    SHIFTER_PRESETS,
    apply_shifter_preset,
    export_shifter_profile,
    get_shifter_catalog,
    get_shifter_support,
    import_shifter_profile,
    load_shifter_config,
    reset_shifter_layout,
    save_shifter_config,
    sync_shifter_for_launch,
)

ROOT = Path(__file__).resolve().parent.parent


class TestAstrenShifterV25(unittest.TestCase):
    def test_catalog_has_20_modules_6_presets_and_carbon_studio_swatches(self) -> None:
        cat = get_shifter_catalog()
        self.assertEqual(cat["version"], "1.0.0")
        self.assertEqual(len(SHIFTER_MODULES), 45)
        self.assertEqual(len(cat["modules"]), 45)
        self.assertEqual(set(SHIFTER_PRESETS.keys()), {"pvp", "esports", "bedwars", "crystal", "fps", "survival", "minimal"})
        self.assertIn("#C8F560", CARBON_ACCENT_SWATCHES)
        for hex_col in CARBON_ACCENT_SWATCHES:
            self.assertNotIn(hex_col.upper(), {"#9161FF", "#A855F7", "#8B5CF6", "#7C3AED"})

    def test_wave1_support_matrix(self) -> None:
        for mc, ldr in [
            ("1.20.1", "fabric"),
            ("1.20.1", "forge"),
            ("1.20.4", "fabric"),
            ("1.21.1", "fabric"),
            ("1.21.1", "neoforge"),
            ("1.21.4", "fabric"),
            ("1.21.4", "neoforge"),
            ("1.21.5", "fabric"),
            ("26.4", "fabric"),
            ("26.4", "neoforge"),
        ]:
            res = get_shifter_support(mc, ldr)
            self.assertTrue(res["supported"], f"Expected supported for {mc}/{ldr}: {res}")
            self.assertEqual(res["reason"], "ready")

        van = get_shifter_support("1.21.4", "vanilla")
        self.assertFalse(van["supported"])
        self.assertEqual(van["reason"], "vanilla_requires_loader")

        for legacy in ("1.8.9", "1.16.5", "1.19.4"):
            res = get_shifter_support(legacy, "fabric")
            self.assertFalse(res["supported"])
            self.assertEqual(res["reason"], "unsupported_version")
        self.assertTrue(get_shifter_support("1.20", "fabric")["supported"])
        self.assertTrue((ROOT / "astren-shifter/versions/1.20-1.21/src/main/java/com/astrenclient/shifter/render/ShifterMenuScreen.java").is_file())

        fg = get_shifter_support("1.21.4", "forge")
        self.assertFalse(fg["supported"])
        self.assertEqual(fg["reason"], "use_neoforge_or_fabric")

    def test_atomic_config_typed_settings_presets_and_json_export_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            dirty = {
                "enabled": True,
                "accent_color": "not-a-hex",
                "bg_opacity": 99.0,
                "grid_size": 999,
                "modules": {
                    "fps": {"enabled": True, "x": 0.33, "y": 0.44, "scale": 9.5, "show_background": False, "settings": {"show_low": False, "style": "brackets"}},
                    "crosshair": {"enabled": True, "settings": {"style": "chevron", "size": 999.0, "outline": False}},
                },
            }
            saved = save_shifter_config(gdir, dirty)
            self.assertEqual(saved["accent_color"], "#C8F560")
            self.assertEqual(saved["bg_opacity"], 1.0)
            self.assertEqual(saved["grid_size"], 32)
            self.assertEqual(saved["modules"]["fps"]["scale"], 2.5)
            self.assertFalse(saved["modules"]["fps"]["show_background"])
            self.assertFalse(saved["modules"]["fps"]["settings"]["show_low"])
            self.assertEqual(saved["modules"]["fps"]["settings"]["style"], "brackets")
            self.assertEqual(saved["modules"]["crosshair"]["settings"]["style"], "chevron")
            self.assertEqual(saved["modules"]["crosshair"]["settings"]["size"], 12.0)  # clamped to max

            # Export & import into a fresh instance directory
            exported = export_shifter_profile(gdir)
            gdir2 = Path(tmp) / "imported_instance"
            imported = import_shifter_profile(gdir2, exported)
            self.assertEqual(imported["modules"]["crosshair"]["settings"]["style"], "chevron")
            self.assertEqual(imported["modules"]["fps"]["x"], 0.33)

            # Preset switches enabled modules while preserving custom HUD positions
            after_preset = apply_shifter_preset(gdir, "bedwars")
            self.assertEqual(after_preset["active_profile"], "bedwars")
            self.assertTrue(after_preset["modules"]["direction"]["enabled"])
            self.assertTrue(after_preset["modules"]["freelook"]["enabled"])
            self.assertEqual(after_preset["modules"]["fps"]["x"], 0.33)

            # Reset layout restores default coordinates, background & scale
            after_reset = reset_shifter_layout(gdir)
            self.assertEqual(after_reset["modules"]["fps"]["x"], 0.015)
            self.assertEqual(after_reset["modules"]["fps"]["scale"], 1.0)
            self.assertTrue(after_reset["modules"]["fps"]["show_background"])

    def test_sync_shifter_for_launch_installs_replaces_and_preserves_user_mods(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game_dir = root / "instance"
            mods_dir = game_dir / "mods"
            mods_dir.mkdir(parents=True)
            jar_repo = root / "jars"
            jar_repo.mkdir()

            user_mod = mods_dir / "sodium-fabric-0.6.0.jar"
            user_mod.write_bytes(b"USER_MOD")
            stale_jar = mods_dir / "astren-shifter-2.4.9+1.21.4-fabric.jar"
            stale_jar.write_bytes(b"OLD")

            fresh_jar = jar_repo / "astren-shifter-1.0.0+1.21.4-fabric.jar"
            fresh_jar.write_bytes(b"FRESH_SHIFTER_250")

            res = sync_shifter_for_launch(
                game_dir, "1.21.4", "fabric", enabled_override=True, jar_search_dirs=[jar_repo]
            )
            self.assertTrue(res["active"])
            self.assertEqual(res["reason"], "installed")
            self.assertFalse(stale_jar.exists())
            self.assertTrue((mods_dir / fresh_jar.name).is_file())
            self.assertTrue(user_mod.is_file())
            self.assertTrue((game_dir / "config" / "astren-shifter.json").is_file())

            off = sync_shifter_for_launch(
                game_dir, "1.21.4", "fabric", enabled_override=False, jar_search_dirs=[jar_repo]
            )
            self.assertFalse(off["active"])
            self.assertFalse((mods_dir / fresh_jar.name).exists())
            self.assertTrue(user_mod.is_file())

    def test_engine_launch_plan_includes_shifter_without_javaagent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            obj = engine.LauncherEngine.__new__(engine.LauncherEngine)
            obj._auth = SimpleNamespace(get_launch_credentials=lambda: {"username": "Test", "uuid": "123", "token": "0"})
            obj._config = MagicMock()
            obj._config.get.side_effect = lambda key, default=None: default
            obj._java = SimpleNamespace(resolve_java_for_launch=lambda version: ("java", 21))
            obj._skins = None
            obj.get_active_instance = lambda: {"id": "fabric-1214"}
            obj.install_vanilla_or_loader = lambda *args, **kwargs: "fabric-loader-0.16.10-1.21.4"
            obj._log = lambda *args, **kwargs: None
            opts: dict = {}

            def make_command(version, directory, options):
                opts.update(options)
                return ["java"]

            lib = SimpleNamespace(command=SimpleNamespace(get_minecraft_command=make_command))
            with patch.object(engine, "MINECRAFT_DIR", Path(tmp)), patch.object(engine, "_mll", return_value=lib):
                plan = obj.build_launch_command("1.21.4", "fabric")

            self.assertIn("shifter", plan)
            self.assertTrue(plan["shifter"]["supported"])
            self.assertFalse(plan["native_gui"])
            self.assertFalse(any(a.startswith("-javaagent:") for a in opts["jvmArguments"]))

    def test_java_core_compiles_and_passes_selftest_when_javac_present(self) -> None:
        if not shutil.which("javac") or not shutil.which("java"):
            self.skipTest("javac/java not available on this host")
        core_dir = ROOT / "astren-shifter" / "core"
        java_files = [
            str(p) for p in sorted((core_dir / "src" / "main" / "java").rglob("*.java"))
        ] + [str(core_dir / "src" / "test" / "java" / "com" / "astrenclient" / "shifter" / "core" / "CoreSelfTest.java")]
        with tempfile.TemporaryDirectory() as out_dir:
            comp = subprocess.run(["javac", "-d", out_dir, *java_files], capture_output=True, text=True, timeout=30)
            self.assertEqual(comp.returncode, 0, f"javac failed:\n{comp.stderr}")
            run = subprocess.run(
                ["java", "-cp", out_dir, "com.astrenclient.shifter.core.CoreSelfTest"],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(run.returncode, 0, f"CoreSelfTest failed:\n{run.stdout}\n{run.stderr}")
            self.assertIn("ALL 45 CHECKS PASSED", run.stdout)

    def test_clean_room_mit_mod_project_and_carbon_studio_assets(self) -> None:
        mod_root = ROOT / "astren-shifter"
        self.assertTrue((mod_root / "LICENSE").is_file())
        self.assertIn("MIT License", (mod_root / "LICENSE").read_text(encoding="utf-8"))
        self.assertTrue((mod_root / "settings.gradle.kts").is_file())
        self.assertTrue((mod_root / "stonecutter.gradle.kts").is_file())
        self.assertTrue((mod_root / "src" / "main" / "java" / "com" / "astrenclient" / "shifter" / "mixin" / "GuiCrosshairMixin.java").is_file())

        css = (ROOT / "ui" / "styles.css").read_text(encoding="utf-8")
        marker = "EMBER SLATE FULL REDESIGN"
        self.assertIn(marker, css)
        v25_css = css.split(marker, 1)[1]
        self.assertNotIn("backdrop-filter: blur(", v25_css)
        self.assertNotIn("#9161FF", v25_css.upper())
        self.assertIn("#FF8A3D", v25_css.upper())


    def test_forensic_audit_polish_and_runtime_hooks(self) -> None:
        mod_res = ROOT / "astren-shifter" / "src" / "main" / "resources"
        for lang in ("en_us.json", "ar_sa.json"):
            lp = mod_res / "assets" / "astren_shifter" / "lang" / lang
            self.assertTrue(lp.is_file(), f"Missing lang file {lang}")
            data = json.loads(lp.read_text(encoding="utf-8"))
            for key in (
                "category.astren_shifter",
                "key.astren_shifter.menu",
                "key.astren_shifter.zoom",
                "key.astren_shifter.togglesprint",
                "key.astren_shifter.togglesneak",
                "key.astren_shifter.freelook",
            ):
                self.assertIn(key, data)

        mixins = json.loads((mod_res / "astren_shifter.mixins.json").read_text(encoding="utf-8"))
        for mx in ("MouseClickMixin", "GameRendererFovMixin", "GuiCrosshairMixin", "CombatAttackMixin", "ClientLevelTimeMixin"):
            self.assertIn(mx, mixins["client"])
            self.assertTrue(
                (ROOT / "astren-shifter" / "src" / "main" / "java" / "com" / "astrenclient" / "shifter" / "mixin" / f"{mx}.java").is_file()
            )

        for ep in ("FabricEntrypoint.java", "NeoForgeEntrypoint.java", "ForgeEntrypoint.java"):
            src = (ROOT / "astren-shifter" / "src" / "main" / "java" / "com" / "astrenclient" / "shifter" / "platform" / ep).read_text(encoding="utf-8")
            self.assertIn("key.astren_shifter.freelook", src)
            self.assertIn("key.astren_shifter.togglesneak", src)
            self.assertIn("savedGamma", src)

        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        shifter_js = js.split("loadShifterStudio", 1)[1]
        self.assertNotIn("window.prompt(", shifter_js)
        self.assertIn("shifter-json-modal", shifter_js)
        self.assertIn("btn-shifter-inspector-reset", shifter_js)

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Astren Client v1.0", readme)
        self.assertNotIn("# Astren Client v2.4", readme)
        hud_src = (ROOT / "astren-shifter" / "src" / "main" / "java" / "com" / "astrenclient" / "shifter" / "render" / "HudOverlayRenderer.java").read_text(encoding="utf-8")
        self.assertIn("g.pose().scale(scale, scale)", hud_src)
        self.assertIn("DisplaySlot.SIDEBAR", hud_src)
        menu_src = (ROOT / "astren-shifter" / "src" / "main" / "java" / "com" / "astrenclient" / "shifter" / "render" / "ShifterMenuScreen.java").read_text(encoding="utf-8")
        self.assertIn("enableScissor", menu_src)
        self.assertIn("ACCENT_SWATCHES", menu_src)
        rust_api = (ROOT / "rust_core" / "src" / "api_client.rs").read_text(encoding="utf-8")
        self.assertIn("AstrenClient/1.0.0", rust_api)



    def test_bundled_zero_friction_autobuild_wiring(self) -> None:
        from launcher.shifter_manager import _app_bundle_root, _find_javac_for_build, _source_fingerprint
        spec_txt = (ROOT / "AstrenClient.spec").read_text(encoding="utf-8")
        self.assertIn("astren-shifter/core/src/main/java", spec_txt)
        self.assertIn("astren-shifter/src/main/java", spec_txt)
        self.assertIn("astren-shifter/src/main/resources", spec_txt)
        self.assertIn("astren-shifter/versions/1.20-1.21/src/main/java", spec_txt)
        self.assertTrue((_app_bundle_root() / "astren-shifter/core/src/main/java").is_dir())
        core_sources = list((ROOT / "astren-shifter/core/src/main/java").rglob("*.java"))
        fp1 = _source_fingerprint(core_sources, ROOT / "astren-shifter/src/main/resources")
        fp2 = _source_fingerprint(core_sources, ROOT / "astren-shifter/src/main/resources")
        self.assertEqual(len(fp1), 16)
        self.assertEqual(fp1, fp2)
        eng_txt = (ROOT / "launcher/engine.py").read_text(encoding="utf-8")
        self.assertIn('cache_dir=CACHE_DIR / "shifter"', eng_txt)
        if shutil.which("javac"):
            self.assertIsNotNone(_find_javac_for_build())



    def test_no_unqualified_glfw_constants_in_java(self):
        import re
        bare = re.compile(r"(?<![.\w])GLFW_[A-Z0-9_]+\b")
        offenders = []
        for java_file in sorted((ROOT / "astren-shifter").rglob("*.java")):
            text = java_file.read_text(encoding="utf-8")
            if "import static org.lwjgl.glfw.GLFW" in text:
                continue
            for idx, line in enumerate(text.splitlines(), 1):
                if bare.search(line):
                    offenders.append(f"{java_file.relative_to(ROOT)}:{idx}: {line.strip()}")
        self.assertEqual(offenders, [], "Unqualified GLFW_* constants break javac: " + "; ".join(offenders))



    def test_no_bad_graphics_text_receiver_and_tasteskill_v3_present(self):
        for java_file in sorted((ROOT / "astren-shifter").rglob("*.java")):
            text = java_file.read_text(encoding="utf-8")
            self.assertNotIn("g.text(g,", text, f"Broken g.text(g,...) in {java_file}")
            self.assertNotIn("g.drawString(g,", text, f"Broken g.drawString(g,...) in {java_file}")
        css = (ROOT / "ui" / "styles.css").read_text(encoding="utf-8")
        self.assertIn("EMBER SLATE FULL REDESIGN", css)
        self.assertEqual(css.count("{"), css.count("}"), "Unbalanced CSS braces in ui/styles.css")

    def test_all_45_modules_have_renderer_and_registry_parity(self):
        root = Path(__file__).resolve().parent.parent
        reg = (root / "astren-shifter/core/src/main/java/com/astrenclient/shifter/core/ModuleRegistry.java").read_text(encoding="utf-8")
        hud_26 = (root / "astren-shifter/src/main/java/com/astrenclient/shifter/render/HudOverlayRenderer.java").read_text(encoding="utf-8")
        hud_21 = (root / "astren-shifter/versions/1.20-1.21/src/main/java/com/astrenclient/shifter/render/HudOverlayRenderer.java").read_text(encoding="utf-8")
        app_js = (root / "ui/app.js").read_text(encoding="utf-8")
        for m in SHIFTER_MODULES:
            mid = m["id"]
            self.assertIn(f'new ShifterModule("{mid}"', reg, f"ModuleRegistry missing {mid}")
            if m["hud"]:
                self.assertIn(f'case "{mid}"', hud_26, f"MC 26.4 HudOverlayRenderer missing {mid}")
                self.assertIn(f'case "{mid}"', hud_21, f"MC 1.20-1.21 HudOverlayRenderer missing {mid}")
                if mid != "keystrokes":
                    self.assertIn(f"{mid}:", app_js, f"ui/app.js SHIFTER_PREVIEW_LABELS missing {mid}")

    def test_shifter_cross_loader_compatibility_and_hud_polish(self):
        root = Path(__file__).resolve().parent.parent
        # All mixins must use require = 0 for cross-version/modpack resilience
        for rel in (
            "astren-shifter/src/main/java/com/astrenclient/shifter/mixin/CombatAttackMixin.java",
            "astren-shifter/versions/1.20-1.21/src/main/java/com/astrenclient/shifter/mixin/CombatAttackMixin.java",
            "astren-shifter/src/main/java/com/astrenclient/shifter/mixin/ClientLevelTimeMixin.java",
            "astren-shifter/versions/1.20-1.21/src/main/java/com/astrenclient/shifter/mixin/ClientLevelTimeMixin.java",
        ):
            src = (root / rel).read_text(encoding="utf-8")
            self.assertIn("require = 0", src, f"{rel} missing require = 0")
        # Forge & NeoForge entrypoints must clamp gamma to [0, 1] and track sprint/sneak release
        for rel in (
            "astren-shifter/src/main/java/com/astrenclient/shifter/platform/ForgeEntrypoint.java",
            "astren-shifter/src/main/java/com/astrenclient/shifter/platform/NeoForgeEntrypoint.java",
        ):
            src = (root / rel).read_text(encoding="utf-8")
            self.assertIn("Math.min(1.0, rawTarget)", src, f"{rel} missing gamma clamp")
            self.assertIn("wasApplyingSprint", src, f"{rel} missing sprint release guard")
            self.assertIn("mc.screen == null", src, f"{rel} missing sneak screen pause")
        # Both HUD renderers must isolate per-widget errors and use crisp drop-shadow text
        for rel, fn in (
            ("astren-shifter/src/main/java/com/astrenclient/shifter/render/HudOverlayRenderer.java", "g.text("),
            ("astren-shifter/versions/1.20-1.21/src/main/java/com/astrenclient/shifter/render/HudOverlayRenderer.java", "g.drawString("),
        ):
            src = (root / rel).read_text(encoding="utf-8")
            self.assertIn("catch (Throwable ignored)", src, f"{rel} missing per-widget crash isolation")
            self.assertIn("memoItemBucket", src, f"{rel} missing 10Hz inventory memoization")
            for line in src.splitlines():
                if fn in line:
                    self.assertNotIn(", false);", line, f"{rel} has flat unshadowed HUD text: {line.strip()}")

    def test_windows_right_shift_and_argfile_fixes(self):
        root = Path(__file__).resolve().parent.parent
        # 1. All 4 entrypoints have direct Right-Shift rising-edge fallback
        for rel in (
            "astren-shifter/src/main/java/com/astrenclient/shifter/platform/FabricEntrypoint.java",
            "astren-shifter/versions/1.20-1.21/src/main/java/com/astrenclient/shifter/platform/FabricEntrypoint.java",
            "astren-shifter/src/main/java/com/astrenclient/shifter/platform/ForgeEntrypoint.java",
            "astren-shifter/src/main/java/com/astrenclient/shifter/platform/NeoForgeEntrypoint.java",
        ):
            ep = (root / rel).read_text(encoding="utf-8")
            self.assertIn("rshiftWasDown", ep, f"{rel} missing Right-Shift rising-edge fallback")
            self.assertIn("openMenuKey.isDefault() || openMenuKey.isUnbound()", ep, f"{rel} missing default/unbound guard")

        # 2. shifter_manager uses javac @argfile on Windows / long classpaths & scans Windows JDK vendors
        sm = (root / "launcher/shifter_manager.py").read_text(encoding="utf-8")
        self.assertIn("javac_args.txt", sm)
        self.assertIn("Eclipse Adoptium", sm)

        # 3. _heal_stale_shifter_keybinds heals key.keyboard.unknown on MC 1.21.4 as well as 26.4
        from launcher.shifter_manager import _heal_stale_shifter_keybinds
        with tempfile.TemporaryDirectory() as td:
            gd = Path(td)
            opts = gd / "options.txt"
            opts.write_text("fov:0.5\nkey_key.astren_shifter.menu:key.keyboard.unknown\n", encoding="utf-8")
            _heal_stale_shifter_keybinds(gd, "1.21.4")
            healed = opts.read_text(encoding="utf-8")
            self.assertIn("fov:0.5", healed)
            self.assertNotIn("key.keyboard.unknown", healed)

        # 4. Adoptium prefers JDK over JRE so fresh Windows installs have javac.exe
        apis = (root / "launcher/apis.py").read_text(encoding="utf-8")
        self.assertIn('for image_type in ("jdk", "jre"):', apis)
    def test_120_121_has_zoom_controller_and_entrypoints_sync_open_flag(self):
        """Regression: MC 1.20-1.21 failed to compile without ZoomController.java, and stale openFlag could block Right-Shift."""
        zoom_120 = ROOT / "astren-shifter/versions/1.20-1.21/src/main/java/com/astrenclient/shifter/modules/ZoomController.java"
        zoom_26 = ROOT / "astren-shifter/src/main/java/com/astrenclient/shifter/modules/ZoomController.java"
        self.assertTrue(zoom_120.is_file(), "ZoomController.java missing from versions/1.20-1.21!")
        self.assertEqual(zoom_120.read_text(encoding="utf-8"), zoom_26.read_text(encoding="utf-8"))

        for ep in (
            "astren-shifter/src/main/java/com/astrenclient/shifter/platform/FabricEntrypoint.java",
            "astren-shifter/versions/1.20-1.21/src/main/java/com/astrenclient/shifter/platform/FabricEntrypoint.java",
            "astren-shifter/src/main/java/com/astrenclient/shifter/platform/ForgeEntrypoint.java",
            "astren-shifter/src/main/java/com/astrenclient/shifter/platform/NeoForgeEntrypoint.java",
        ):
            src = (ROOT / ep).read_text(encoding="utf-8")
            self.assertIn("ShifterMenuScreen.syncOpenFromScreen(", src, f"{ep} must sync openFlag before opening")

        for sc in (
            "astren-shifter/src/main/java/com/astrenclient/shifter/render/ShifterMenuScreen.java",
            "astren-shifter/versions/1.20-1.21/src/main/java/com/astrenclient/shifter/render/ShifterMenuScreen.java",
        ):
            src = (ROOT / sc).read_text(encoding="utf-8")
            self.assertNotIn("1.0f - (1.0f - inv * inv * inv)", src)
            self.assertIn("openT = inv * inv * inv;", src)
            # Duplicate sidebar PROFILES grid removed to keep Shift GUI simple
            self.assertNotIn("Compact 2x3 Profile Presets grid", src)


if __name__ == "__main__":
    unittest.main()
