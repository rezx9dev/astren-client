"""Round-3 UI upgrade guards: Carbon Studio motion, keybind chips, undo, swatches.

Covers the two round-3 axes:
  * the legacy Shift GUI / -javaagent purge (dead files really are gone), and
  * the in-game Carbon Studio upgrade (animations, keybind chip, accent swatches,
    screen-edge snapping, Ctrl+Z undo) plus launcher-studio palette parity.

MC-dependent sources cannot be compiled here (no 26.4.jar / no 1.20 classpath),
so these are source-contract checks; `javac` on `astren-shifter/core` and the
`CoreSelfTest` harness cover the pure-Java half.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHIFTER = ROOT / "astren-shifter"
CORE = SHIFTER / "core/src/main/java/com/astrenclient/shifter/core"
R264 = SHIFTER / "src/main/java/com/astrenclient/shifter/render"
R120 = SHIFTER / "versions/1.20-1.21/src/main/java/com/astrenclient/shifter/render"

EXPECTED_SWATCHES = ["#C8F560", "#38BDF8", "#FBBF24", "#F87171", "#7DD3FC"]
PURPLE = {"#9161FF", "#A855F7", "#8B5CF6", "#7C3AED", "#7045DB"}


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class TestLegacyShiftGuiPurged(unittest.TestCase):
    """Axis 1: the dead v2.4 Shift GUI / -javaagent files must stay deleted."""

    DELETED = (
        "launcher/shift_overlay.py",
        "launcher/assets/astrenclient-core-internal.jar",
        "scripts/build_internal_mod.py",
        "ui/icons/shiftgui.svg",
        "tests/test_overlay_reliability.py",
        "tests/test_native_gui.py",
        "tests/test_agent_runtime.py",
        "tests/native_stubs",
    )

    def test_dead_files_are_gone(self):
        for rel in self.DELETED:
            self.assertFalse((ROOT / rel).exists(), f"{rel} must stay deleted")

    def test_no_live_module_imports_the_deleted_overlay(self):
        for rel in ("app.py", "launcher/engine.py", "dev.py", "build.sh", "AstrenClient.spec"):
            src = read(ROOT / rel)
            self.assertNotIn("launcher.shift_overlay", src, rel)
            self.assertNotIn("scripts/build_internal_mod", src, rel)
            self.assertNotIn("ensure_obsidian_internal_mod", src, rel)
            self.assertNotIn("INTERNAL_MOD_ASSET", src, rel)

    def test_javaagent_lock_and_native_gui_flag_are_kept(self):
        engine = read(ROOT / "launcher/engine.py")
        self.assertIn("native_gui = False", engine)
        self.assertIn("INTERNAL_MOD_FILENAME", engine)          # filters a stale jar out of mods/
        self.assertIn("_is_internal_obsidian_mod", engine)
        launch = read(ROOT / "tests/test_in_game_launch.py")
        self.assertIn('startswith("-javaagent:")', launch)      # the lock test itself

    def test_ci_no_longer_rebuilds_the_deleted_agent(self):
        wf = read(ROOT / ".github/workflows/build-appimage.yml")
        self.assertNotIn("build_internal_mod", wf)
        self.assertNotIn("Rebuild internal agent", wf)

    def test_no_stale_references_anywhere(self):
        banned = ("launcher/shift_overlay.py", "scripts/build_internal_mod.py", "test_agent_runtime")
        candidates = [ROOT / "app.py", *sorted((ROOT / "launcher").glob("*.py")),
                      *sorted((ROOT / "tests").glob("*.py"))]
        for py in candidates:
            if py.resolve() == Path(__file__).resolve():
                continue  # this file *names* the deleted paths on purpose
            src = py.read_text(encoding="utf-8")
            for b in banned:
                self.assertNotIn(b, src, f"{py.name} still references {b}")


class TestAccentSwatchParity(unittest.TestCase):
    """Axis 2: launcher studio and in-game menu must expose the same five swatches."""

    def test_java_and_python_swatches_match_exactly(self):
        java = read(CORE / "CarbonTheme.java")
        m = re.search(r"ACCENT_SWATCHES = \{(.*?)\};", java, re.S)
        self.assertIsNotNone(m)
        java_sw = re.findall(r'"(#[0-9A-Fa-f]{6})"', m.group(1))
        from launcher.shifter_manager import CARBON_ACCENT_SWATCHES

        self.assertEqual(java_sw, EXPECTED_SWATCHES)
        self.assertEqual(list(CARBON_ACCENT_SWATCHES), EXPECTED_SWATCHES)

    def test_no_purple_anywhere_in_the_shifter_or_studio(self):
        for path in [CORE / "CarbonTheme.java", R264 / "ShifterMenuScreen.java",
                     R120 / "ShifterMenuScreen.java", ROOT / "ui/app.js"]:
            upper = read(path).upper()
            for hex_col in PURPLE:
                self.assertNotIn(hex_col, upper, f"{path.name} still carries {hex_col}")
        css = read(ROOT / "ui/styles.css").upper()
        for hex_col in PURPLE:
            self.assertNotIn(hex_col, css, f"styles.css still carries {hex_col}")

    def test_no_gpu_blur_in_the_shifter_ui(self):
        for path in (R264 / "CarbonDraw.java", R264 / "ShifterMenuScreen.java",
                     R120 / "CarbonDraw.java", R120 / "ShifterMenuScreen.java"):
            src = read(path).lower()
            self.assertNotIn("backdrop-filter", src, path.name)
            self.assertNotIn("blur(", src, path.name)
            self.assertNotIn("glblur", src, path.name)


class TestCarbonStudioMotion(unittest.TestCase):
    """Axis 2: fade/scale open-close, hover lerp and toggle thumb slide."""

    def test_carbon_ui_helper_exists_in_both_trees(self):
        for base in (R264, R120):
            src = read(base / "CarbonUi.java")
            self.assertIn("float step(long k, boolean target, float dt)", src)
            self.assertIn("static boolean shiftDown()", src)
            self.assertIn("static boolean ctrlDown()", src)
            self.assertTrue("InputConstants.isKeyDown(" in src or "GLFW.glfwGetCurrentContext()" in src)
        for sig in ("float step(", "static boolean shiftDown()", "static boolean ctrlDown()", "static String keyName("):
            self.assertIn(sig, read(R264 / "CarbonUi.java"))
            self.assertIn(sig, read(R120 / "CarbonUi.java"))

    def test_menu_animates_open_and_close(self):
        for base in (R264, R120):
            src = read(base / "ShifterMenuScreen.java")
            self.assertIn("tickAnimation();", src)
            self.assertIn("openT", src)
            self.assertIn("closing = true;", src)
            self.assertIn("closeRequested", src)
            # scale-in + fade veil
            self.assertIn("Math.round((1.0f - openT) * 10.0f)", src)
            self.assertIn("(veil << 24) | 0x050608", src)

    def test_menu_uses_the_animation_bank_for_hover_and_toggle(self):
        for base in (R264, R120):
            src = read(base / "ShifterMenuScreen.java")
            self.assertIn('ui.step(CarbonUi.key(m.id, "hov"), hov, frameDt)', src)
            self.assertIn('ui.step(CarbonUi.key(m.id, "tgl"), m.enabled, frameDt)', src)
            self.assertIn('ui.step(CarbonUi.key(m.id, "en"), m.enabled, frameDt)', src)

    def test_scroll_is_smoothed_not_snapped(self):
        for base in (R264, R120):
            src = read(base / "ShifterMenuScreen.java")
            self.assertIn("scrollVisual +=", src)
            self.assertIn("final int scrollDraw = Math.round(scrollVisual);", src)

    def test_header_gradient_and_thin_scrollbar(self):
        for base in (R264, R120):
            draw = read(base / "CarbonDraw.java")
            self.assertIn("public static void headerGradient(", draw)
            self.assertIn("public static void keybindChip(", draw)
            self.assertIn("g.fill(x, y, x + 2, y + trackH", draw)   # 2px track
            self.assertIn("roundedRect(g, x, thumbY, 2, thumbH", draw)
            menu = read(base / "ShifterMenuScreen.java")
            self.assertIn("CarbonDraw.headerGradient(", menu)


class TestModuleCardsAndDrawer(unittest.TestCase):
    """Axis 2: keybind chip, click-to-jump sliders, Shift fine steps, accent row."""

    def test_cards_show_a_keybind_chip_and_capture_keys(self):
        for base in (R264, R120):
            src = read(base / "ShifterMenuScreen.java")
            self.assertIn("renderKeybindChip(", src)
            self.assertIn('bindingSetting = kb;', src)
            self.assertIn('"PRESS KEY"', src)
            self.assertIn("CarbonUi.keyName(", src)

    def test_drawer_sliders_jump_on_click_and_support_shift_fine_steps(self):
        for base in (R264, R120):
            src = read(base / "ShifterMenuScreen.java")
            self.assertIn("Click anywhere else on the row to jump straight to that value.", src)
            self.assertIn("CarbonUi.shiftDown() ? 0.25 : 1.0", src)
            # the accent row exists in BOTH the renderer and the click handler
            self.assertIn("Accent Color", src)
            self.assertGreaterEqual(src.count("swStartA"), 2, base.name)
            # row counts stay in sync between render, scroll and hit-testing
            self.assertEqual(src.count("rowCount = 2 +"), 2, base.name)


class TestHudEditorUpgrades(unittest.TestCase):
    """Axis 2: undo stack, timed scale readout, bounds safety on resize."""

    def test_undo_stack_and_ctrl_z(self):
        for base in (R264, R120):
            src = read(base / "HudEditorScreen.java")
            self.assertIn("private boolean undo()", src)
            self.assertIn("private void pushUndo(ShifterModule m)", src)
            self.assertIn("private void pushUndoAll(ShifterConfig cfg)", src)
            if base == R264:
                self.assertIn("InputConstants.KEY_Z && CarbonUi.ctrlDown()", src)
                self.assertIn("InputConstants.MOUSE_BUTTON_RIGHT", src)
                self.assertNotIn("GLFW.GLFW_KEY_", src)
            else:
                self.assertIn("GLFW.GLFW_KEY_Z && CarbonUi.ctrlDown()", src)
            self.assertIn("pushUndo(selected);", src)
            self.assertIn("pushUndo(m);", src)
            self.assertIn("pushUndoAll(cfg);", src)

    def test_scale_readout_is_temporary(self):
        for base in (R264, R120):
            src = read(base / "HudEditorScreen.java")
            self.assertIn("scaleBadgeModule = m;", src)
            self.assertIn("1_500_000_000L", src)
            self.assertIn('Math.round(scaleBadgeModule.scale * 100.0f) + "%"', src)

    def test_widgets_are_clamped_into_the_screen_on_resize(self):
        for base in (R264, R120):
            src = read(base / "HudEditorScreen.java")
            self.assertIn("protected void init() {", src)
            self.assertIn("HudLayoutEngine.toNormalized(r.x, this.width)", src)

    def test_screen_edge_snap_is_implemented_in_the_shared_layout_engine(self):
        src = read(CORE / "HudLayoutEngine.java")
        self.assertIn("Screen-edge magnetic guides", src)
        self.assertIn("guideX = screenWidth;", src)
        self.assertIn("guideY = screenHeight;", src)
        # centre + sibling guides from round 2 must still be there
        self.assertIn("Center-screen magnetic guides", src)
        self.assertIn("Edge-to-edge magnetic guides with sibling widgets", src)


if __name__ == "__main__":
    unittest.main()
