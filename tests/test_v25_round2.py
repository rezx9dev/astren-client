"""Round-2 focused hardening tests (AstrenShifter, launcher auto-build, UI console, packaging/CI).

Each test pins one finding from the round-2 deep pass:

  * HudOverlayRenderer rebuilt widget Strings on every render frame (the sidebar ran
    listPlayerScores().stream().filter().sorted().limit().toList() ~240x/s);
  * the screen `openFlag`s were only cleared by onClose(), so replacing a screen
    (server switch / crash screen) left the HUD hidden or Right-Shift dead forever;
  * clicking BIND twice stacked window keydown listeners;
  * auto_build_shifter_jar left a fixed-name .tmp behind when the zip step failed;
  * the AppImage workflow ran build_appimage.sh without ever providing
    appimagetool (which the script refuses to download unverified) -> always red;
  * the console DOM / log ring had to stay capped for long WebView sessions.

Structural assertions are used for the Java sources on purpose: the Minecraft
26.4 / 1.20-1.21 classpath is not available offline, so the mod cannot be
compiled here - every assertion therefore targets text that is either pure Java
(core/, which does compile standalone) or byte-identical in both MC trees.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHIFTER = ROOT / "astren-shifter"
RENDER_264 = SHIFTER / "src/main/java/com/astrenclient/shifter/render/HudOverlayRenderer.java"
RENDER_120 = SHIFTER / "versions/1.20-1.21/src/main/java/com/astrenclient/shifter/render/HudOverlayRenderer.java"
MENU_264 = SHIFTER / "src/main/java/com/astrenclient/shifter/render/ShifterMenuScreen.java"
EDITOR_264 = SHIFTER / "src/main/java/com/astrenclient/shifter/render/HudEditorScreen.java"
MENU_120 = SHIFTER / "versions/1.20-1.21/src/main/java/com/astrenclient/shifter/render/ShifterMenuScreen.java"
EDITOR_120 = SHIFTER / "versions/1.20-1.21/src/main/java/com/astrenclient/shifter/render/HudEditorScreen.java"
RENDERERS = (RENDER_264, RENDER_120)
SCREENS = (MENU_264, EDITOR_264, MENU_120, EDITOR_120)
MENUS = (MENU_264, MENU_120)
EDITORS = (EDITOR_264, EDITOR_120)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _tree(path: Path) -> str:
    return "1.20-1.21" if "versions" in path.parts else "26.4"


class TestHudRendererTextMemoisation(unittest.TestCase):
    """Widget text must be memoised per value/tick/second instead of per frame."""

    def test_both_trees_carry_the_memo_bank(self) -> None:
        for path in RENDERERS:
            src = _read(path)
            with self.subTest(tree=_tree(path)):
                for needle in (
                    "private static String memoClockTxt;",
                    "private static String memoFpsTxt;",
                    "private static String memoReachTxt;",
                    "private static String memoCompassLine;",
                    "private static String memoCoordPos, memoCoordDir",
                    "private static String[] memoPotLabels;",
                    "memoScoreLabels",
                ):
                    self.assertIn(needle, src, f"missing {needle}")

    def test_scoreboard_stream_runs_once_per_refresh_not_per_frame(self) -> None:
        for path in RENDERERS:
            src = _read(path)
            tree = _tree(path)
            with self.subTest(tree=tree):
                if tree == "26.4":
                    self.assertEqual(
                        src.count("listPlayerScores(obj).stream()"),
                        1,
                        "the sidebar sort must live in exactly one memoised helper",
                    )
                else:
                    self.assertEqual(
                        src.count('getMethod("listPlayerScores", Objective.class)'),
                        1,
                        "the 1.20-1.21 sidebar lookup must be cached inside refreshScoreView",
                    )
                self.assertIn("private static void refreshScoreView(Minecraft mc, Objective obj)", src)
                self.assertIn("refreshScoreView(mc, obj);", src)
                # renderScoreboard must read the cached rows, not rebuild them
                self.assertNotIn("String title = obj.getDisplayName().getString();", src)

    def test_clock_rebuilds_once_per_minute_not_per_frame(self) -> None:
        for path in RENDERERS:
            src = _read(path)
            with self.subTest(tree=_tree(path)):
                self.assertIn("long minute = nowMs / 60000L;", src)
                self.assertIn("memoClockTxt = built;", src)
                # both formatters are built once at class-init, never per frame
                self.assertEqual(src.count("DateTimeFormatter.ofPattern("), 2)

    def test_potion_labels_are_bucketed(self) -> None:
        for path in RENDERERS:
            src = _read(path)
            with self.subTest(tree=_tree(path)):
                self.assertIn("private static String[] potionLabels(", src)
                self.assertIn("long bucket = System.currentTimeMillis() / 250L;", src)

    def test_no_unmemoised_hot_string_builders_left(self) -> None:
        """These exact expressions used to run on every single render frame."""
        for path in RENDERERS:
            src = _read(path)
            with self.subTest(tree=_tree(path)):
                self.assertNotIn("String txt = showLow && low1 > 0 ?", src)
                self.assertNotIn('String txt = combo > 0 ? (combo + " Combo") : "No Combo";', src)
                self.assertNotIn(
                    'CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, ms + " ms"',
                    src,
                )


class TestScreenOpenFlagSelfHeal(unittest.TestCase):
    """A replaced screen must never leave the HUD hidden or Right-Shift dead."""

    def test_renderer_re_syncs_both_flags_every_frame(self) -> None:
        for path in RENDERERS:
            src = _read(path)
            tree = _tree(path)
            with self.subTest(tree=tree):
                if tree == "26.4":
                    # Minecraft 26.2+ moved Minecraft.screen to Minecraft.gui.screen()
                    self.assertNotIn("mc.screen", src)
                    self.assertIn("mc.gui.screen()", src)
                    self.assertIn("ShifterMenuScreen.syncOpenFromScreen(currentScreen);", src)
                    self.assertIn("HudEditorScreen.syncOpenFromScreen(currentScreen);", src)
                    self.assertLess(
                        src.index("syncOpenFromScreen(currentScreen)"),
                        src.index("if (HudEditorScreen.isOpen()) return;"),
                    )
                else:
                    self.assertIn("ShifterMenuScreen.syncOpenFromScreen(mc.screen);", src)
                    self.assertIn("HudEditorScreen.syncOpenFromScreen(mc.screen);", src)
                    # must run before the early-outs that depend on those flags
                    self.assertLess(
                        src.index("syncOpenFromScreen(mc.screen)"),
                        src.index("if (HudEditorScreen.isOpen()) return;"),
                    )

    def test_every_screen_exposes_the_sync_helper(self) -> None:
        for path in SCREENS:
            src = _read(path)
            with self.subTest(screen=str(path.relative_to(ROOT))):
                self.assertIn("public static void syncOpenFromScreen(Object current)", src)
                self.assertIn("openFlag = current instanceof", src)

    def test_render_entry_guards_null_arguments(self) -> None:
        for path in RENDERERS:
            src = _read(path)
            with self.subTest(tree=_tree(path)):
                self.assertIn("if (g == null || mc == null) return;", src)
                self.assertIn("var dbg = mc.getDebugOverlay();", src)
                self.assertIn("if (dbg != null && dbg.showDebugScreen()) return;", src)


class TestNoOpConfigWritesSkipped(unittest.TestCase):
    """Clamped slider/scale controls must not rewrite identical JSON to disk."""

    def test_hud_editor_scroll_writes_only_on_change(self) -> None:
        for path in EDITORS:
            src = _read(path)
            with self.subTest(tree=_tree(path)):
                self.assertIn("if (m.scale != prevScale) client.saveConfig();", src)

    def test_menu_drawer_scale_and_slider_write_only_on_change(self) -> None:
        for path in MENUS:
            src = _read(path)
            with self.subTest(tree=_tree(path)):
                self.assertIn("if (m.scale != prevScale) client.saveConfig();", src)
                self.assertIn("if (s.asDouble() != prevVal) client.saveConfig();", src)


class TestMixinNullSafety(unittest.TestCase):
    def test_fov_mixin_does_not_unbox_a_null_return(self) -> None:
        for rel in (
            "src/main/java/com/astrenclient/shifter/mixin/GameRendererFovMixin.java",
            "versions/1.20-1.21/src/main/java/com/astrenclient/shifter/mixin/GameRendererFovMixin.java",
        ):
            src = _read(SHIFTER / rel)
            with self.subTest(tree=_tree(SHIFTER / rel)):
                self.assertTrue("Float base = cir.getReturnValue();" in src or "Double base = cir.getReturnValue();" in src)
                self.assertIn("if (base == null) return;", src)


class TestCoreAllocationCuts(unittest.TestCase):
    """core/ has no Minecraft dependency - it is the only Java code measurable offline."""

    def test_module_registry_caches_static_collections(self) -> None:
        src = _read(SHIFTER / "core/src/main/java/com/astrenclient/shifter/core/ModuleRegistry.java")
        self.assertIn("private List<ShifterModule> hudCache;", src)
        self.assertIn("private final Map<String, List<ShifterModule>> filterCache", src)
        self.assertIn("private static final int FILTER_CACHE_MAX = 32;", src)
        self.assertIn("if (filterCache.size() >= FILTER_CACHE_MAX) filterCache.clear();", src)

    def test_matches_search_no_longer_allocates_lowercase_copies(self) -> None:
        src = _read(SHIFTER / "core/src/main/java/com/astrenclient/shifter/core/ShifterModule.java")
        self.assertIn("private static boolean containsIgnoreCase(", src)
        self.assertNotIn("id.toLowerCase().contains(q)", src)
        self.assertIn("haystack.regionMatches(true, i, needle, 0, n)", src)

    def test_core_sources_still_compile_with_plain_javac(self) -> None:
        """The whole dependency-free core package must stay compilable."""
        javac = shutil.which("javac")
        if not javac:  # pragma: no cover - CI installs a JDK via setup-java
            self.skipTest("javac not available")
        core = SHIFTER / "core/src/main/java"
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [javac, "-d", tmp, "-nowarn", *[str(p) for p in sorted(core.rglob("*.java"))]],
                capture_output=True,
                text=True,
                timeout=180,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr[:2000])


class TestConsoleLongSessionCap(unittest.TestCase):
    """The WebView console must never grow without bound during a long session."""

    def test_log_ring_buffer_is_capped(self) -> None:
        js = _read(ROOT / "ui" / "app.js")
        self.assertIn("if (state.consoleLogs.length > 500) {", js)
        self.assertIn("state.consoleLogs.shift();", js)

    def test_console_dom_is_capped_on_append(self) -> None:
        js = _read(ROOT / "ui" / "app.js")
        self.assertIn("while (box.childNodes.length > 500) box.removeChild(box.firstChild);", js)

    def test_logs_batch_is_the_only_batched_console_path(self) -> None:
        js = _read(ROOT / "ui" / "app.js")
        self.assertIn('eventName === "logs_batch"', js)
        py = _read(ROOT / "app.py")
        self.assertIn('self._emit_event("logs_batch", batch)', py)

    def test_keybind_recorder_rearms_without_leaking_listeners(self) -> None:
        js = _read(ROOT / "ui" / "app.js")
        self.assertIn("if (bindBtn._keyRecorder) {", js)
        self.assertIn('window.removeEventListener("keydown", bindBtn._keyRecorder, true);', js)
        self.assertIn("bindBtn._keyRecorder = onKey;", js)


class TestAutoBuildShifterJar(unittest.TestCase):
    def test_temp_artifact_is_unique_and_always_removed(self) -> None:
        src = _read(ROOT / "launcher" / "shifter_manager.py")
        self.assertIn(
            'fd, tmp_name = tempfile.mkstemp(prefix=f".{out_jar.name}.", suffix=".tmp", dir=target_cache)',
            src,
        )
        self.assertIn("tmp_jar.unlink(missing_ok=True)", src)
        self.assertIn("os.replace(tmp_jar, out_jar)", src)

    def test_build_invokes_javac_through_an_argv_list(self) -> None:
        """A list argv keeps paths with spaces intact on Linux/macOS/Windows."""
        src = _read(ROOT / "launcher" / "shifter_manager.py")
        body = src.split("def auto_build_shifter_jar(")[1].split("\ndef ")[0]
        self.assertIn("res = subprocess.run(cmd, capture_output=True, text=True, timeout=60", body)
        self.assertNotIn("shell=True", body)
        self.assertIn('"-cp", os.pathsep.join(jars)', body)

    def test_bundle_root_supports_frozen_meipass_and_dev_tree(self) -> None:
        src = _read(ROOT / "launcher" / "shifter_manager.py")
        self.assertIn('meipass = getattr(sys, "_MEIPASS", None)', src)
        self.assertIn("return Path(__file__).resolve().parent.parent", src)


class TestPackagingAndCI(unittest.TestCase):
    def test_spec_bundles_every_shifter_source_root(self) -> None:
        spec = _read(ROOT / "AstrenClient.spec")
        for rel in (
            "astren-shifter/core/src/main/java",
            "astren-shifter/src/main/java",
            "astren-shifter/src/main/resources",
            "astren-shifter/versions/1.20-1.21/src/main/java",
        ):
            self.assertIn(f'"{rel}"', spec, f"spec must ship {rel} for the frozen auto-build")

    def test_spec_declares_every_third_party_import(self) -> None:
        spec = _read(ROOT / "AstrenClient.spec")
        for mod in ("webview", "minecraft_launcher_lib", "PIL", "psutil", "requests"):
            self.assertIn(f'"{mod}"', spec)

    def test_appimage_workflow_supplies_appimagetool(self) -> None:
        wf = _read(ROOT / ".github" / "workflows" / "build-appimage.yml")
        self.assertIn("appimagetool-x86_64.AppImage", wf)
        self.assertIn("sudo chmod +x /usr/local/bin/appimagetool", wf)
        # the builder caches appimagetool in a persistent XDG cache path and validates ELF/SHA256
        builder = _read(ROOT / "build_appimage.sh")
        self.assertIn("astren-client/tools", builder)
        self.assertIn("7f454c46", builder)

    def test_release_workflow_covers_windows_linux_macos(self) -> None:
        wf = _read(ROOT / ".github" / "workflows" / "zip-to-release.yml")
        for job in ("build-windows:", "build-linux:", "build-macos:", "create-draft-release:"):
            self.assertIn(job, wf)

    def test_nsis_installer_paths_resolve_from_the_script_directory(self) -> None:
        nsis = _read(ROOT / "installer" / "AstrenClientSetup.nsi")
        self.assertIn('OutFile "..\\dist\\AstrenClient-Setup-${APP_VERSION}.exe"', nsis)
        self.assertIn('File "..\\dist\\${APP_EXE}"', nsis)
        self.assertIn('VIProductVersion "1.0.0.0"', nsis)

    def test_modified_java_sources_keep_balanced_braces(self) -> None:
        for path in (*RENDERERS, *SCREENS):
            src = _read(path)
            with self.subTest(path=str(path.relative_to(ROOT))):
                self.assertEqual(src.count("{"), src.count("}"), "unbalanced braces")
                self.assertEqual(src.count("("), src.count(")"), "unbalanced parens")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
