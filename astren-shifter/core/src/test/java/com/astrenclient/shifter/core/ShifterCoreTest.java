package com.astrenclient.shifter.core;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Path;
import java.util.List;

import static org.junit.jupiter.api.Assertions.*;

class ShifterCoreTest {

    @Test
    void carbonThemeHasZeroPurpleAndValidAcidLime() {
        assertEquals(0xFFC8F560, CarbonTheme.ACCENT);
        assertEquals("#C8F560", CarbonTheme.toHexRgb(CarbonTheme.ACCENT));
        for (String swatch : CarbonTheme.ACCENT_SWATCHES) {
            assertNotEquals("#9161FF", swatch.toUpperCase());
        }
    }

    @Test
    void cpsTrackerCountsWithinOneSecondWindow() {
        CpsTracker tracker = new CpsTracker();
        long t0 = 10_000_000_000L;
        tracker.recordLeftClick(t0);
        tracker.recordLeftClick(t0 + 200_000_000L);
        tracker.recordLeftClick(t0 + 500_000_000L);
        tracker.recordRightClick(t0 + 400_000_000L);

        assertEquals(3, tracker.getLeftCps(t0 + 900_000_000L));
        assertEquals(1, tracker.getRightCps(t0 + 900_000_000L));
<<<<<<< HEAD
        // After 1.3s from t0, clicks at 0.0s and 0.2s have both expired (leaving only 0.5s)
=======
        // After 1.3s from t0, first click expires
>>>>>>> b068643a6c498d19c2ff8aa1137731b34f500871
        assertEquals(1, tracker.getLeftCps(t0 + 1_300_000_000L));
    }

    @Test
    void layoutEngineSnapsToGridAndCenterGuides() {
        HudLayoutEngine.SnapResult snapped = HudLayoutEngine.snapDragPosition(
            478, 260, 44, 20, 1000, 600, true, 4, List.of()
        );
        // 478 + 22 = 500 == centerX -> snaps exactly to center
        assertEquals(478, snapped.x);
        assertEquals(500, snapped.guideX);
        assertEquals(260, snapped.y);
    }

    @Test
    void configRoundTripPreservesModulesAndHudPositions(@TempDir Path dir) throws Exception {
        Path cfgFile = dir.resolve("astren-shifter.json");
        ConfigManager mgr = new ConfigManager(cfgFile);
        ShifterConfig cfg = new ShifterConfig();
        cfg.activeProfile = "survival";
        cfg.registry.applyPreset("survival");
        ShifterModule fps = cfg.registry.get("fps");
        fps.x = 0.25;
        fps.y = 0.75;
        fps.scale = 1.5f;

        mgr.save(cfg);
        ShifterConfig loaded = mgr.load();
        assertEquals("survival", loaded.activeProfile);
        assertTrue(loaded.registry.get("coords").enabled);
        assertFalse(loaded.registry.get("keystrokes").enabled);
        assertEquals(0.25, loaded.registry.get("fps").x, 0.001);
        assertEquals(0.75, loaded.registry.get("fps").y, 0.001);
        assertEquals(1.5f, loaded.registry.get("fps").scale, 0.01f);
    }
}
