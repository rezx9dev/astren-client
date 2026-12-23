package com.astrenclient.shifter.core;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

/**
 * Dependency-free JVM verification harness for astren-shifter core.
 * Can be compiled & executed directly with `javac` + `java` in any JDK 17+ environment.
 */
public final class CoreSelfTest {
    private static int passed = 0;

    private static void check(boolean cond, String name) {
        if (!cond) throw new AssertionError("FAILED: " + name);
        passed++;
    }

    public static void main(String[] args) throws Exception {
        // 1. CarbonTheme invariants
        check(CarbonTheme.ACCENT == 0xFFC8F560, "Acid Lime accent");
        check("#C8F560".equals(CarbonTheme.toHexRgb(CarbonTheme.ACCENT)), "Hex format");
        for (String sw : CarbonTheme.ACCENT_SWATCHES) {
            check(!sw.equalsIgnoreCase("#9161FF"), "Zero purple swatch: " + sw);
        }
        check(CarbonTheme.ACCENT_SWATCHES.length == 5
            && "#C8F560".equals(CarbonTheme.ACCENT_SWATCHES[0])
            && "#7DD3FC".equals(CarbonTheme.ACCENT_SWATCHES[4]), "5 named Carbon accent swatches");

        // 2. ModuleRegistry has all 45 flagship modules + 7 presets
        ModuleRegistry reg = new ModuleRegistry();
        check(reg.all().size() == 45, "45 flagship modules registered");
        check(ProfilePresets.presetNames().size() == 7, "7 curated presets");
        check(ProfilePresets.getPresetModules("esports") != null && ProfilePresets.getPresetModules("esports").contains("fps_stability"), "Esports preset registered");
        check(reg.get("crosshair").setting("style") != null, "Crosshair style setting");
        check(reg.get("fps").setting("show_low") != null, "FPS 1% low setting");
        check(reg.get("direction") != null, "Compass HUD registered");
        check(reg.get("reach") != null && reg.get("combo") != null, "PvP Reach & Combo registered");
        check(reg.get("freelook") != null && reg.get("timechanger") != null, "Freelook & TimeChanger registered");

        // 3. FpsTracker ring buffer (240 FPS + 1% Low + 0.1% Low + Jitter + Stability + Sparkline copy)
        FpsTracker fps = new FpsTracker();
        long t = 1_000_000_000L;
        for (int i = 0; i < 100; i++) {
            fps.recordFrame(t);
            t += (i == 50) ? 10_000_000L : 4_000_000L; // 99 frames at 250 FPS, 1 spike at 100 FPS
        }
        check(fps.getAverageFps() > 200, "Average FPS > 200");
        check(fps.getOnePercentLowFps() <= 110 && fps.getOnePercentLowFps() >= 90, "1% Low FPS ~100");
        check(fps.getPointOnePercentLowFps() <= 110 && fps.getPointOnePercentLowFps() >= 90, "0.1% Low FPS ~100");
        check(fps.getFrameJitterMs() >= 5.0 && fps.getFrameJitterMs() <= 7.0, "Frame jitter ~6ms");
        check(fps.getStabilityPercent() >= 0 && fps.getStabilityPercent() <= 100, "FPS stability score in [0, 100]");
        float[] hist = new float[16];
        int copied = fps.copyFrameTimeHistoryMs(hist);
        check(copied == 16 && hist[15] >= 3.5f && hist[15] <= 4.5f, "Zero-alloc sparkline copy");
        fps.reset();
        check(fps.getAverageFps() == 0 && fps.getPointOnePercentLowFps() == 0, "FpsTracker resets cleanly");

        // 4. CpsTracker sliding window + session peak tracking
        CpsTracker cps = new CpsTracker();
        long c0 = 5_000_000_000L;
        cps.recordLeftClick(c0);
        cps.recordLeftClick(c0 + 250_000_000L);
        cps.recordRightClick(c0 + 300_000_000L);
        check(cps.getLeftCps(c0 + 800_000_000L) == 2, "LMB CPS == 2");
        check(cps.getRightCps(c0 + 800_000_000L) == 1, "RMB CPS == 1");
        check(cps.getLeftCps(c0 + 1_100_000_000L) == 1, "LMB expired after 1s");
        check(cps.getPeakLeftCps() == 2 && cps.getPeakRightCps() == 1, "Session peak CPS tracked");
        cps.resetPeak();
        check(cps.getPeakLeftCps() == 0 && cps.getPeakRightCps() == 0, "Session peak CPS resets");

        // 5. CombatTracker reach, average reach, combo, best combo & crits
        CombatTracker combat = new CombatTracker();
        combat.recordAttackHit(42, 2.87, 1000L);
        combat.recordAttackHit(42, 2.91, 1500L);
        combat.recordAttackHit(42, 2.75, 2000L);
        combat.recordCritHit();
        check(combat.getActiveCombo(2500L, 3.5) == 3, "Combo streak == 3");
        check(combat.getBestCombo() == 3 && combat.getHitCount() == 3 && combat.getCritCount() == 1, "Best combo, hits & crits tracked");
        check(Math.abs(combat.getActiveReach(2500L, 3.0) - 2.75) < 0.001, "Active reach == 2.75");
        check(Math.abs(combat.getAverageReach() - 2.8433) < 0.01, "Average reach ~2.843");
        combat.recordDamageTaken();
        check(combat.getActiveCombo(2600L, 3.5) == 0 && combat.getBestCombo() == 3, "Combo resets on damage while bestCombo persists");

        // 6. HudLayoutEngine snap, center, sibling center-to-center, 4px stack-gap & anti-overlap solver
        HudLayoutEngine.SnapResult snap = HudLayoutEngine.snapDragPosition(
            478, 290, 44, 20, 1000, 600, true, 4, List.of()
        );
        check(snap.guideX == 500 && snap.guideY == 300, "Center X & Y magnetic guides");
        HudLayoutEngine.SnapResult edge = HudLayoutEngine.snapDragPosition(
            2, 3, 44, 20, 1000, 600, false, 4, List.of()
        );
        check(edge.guideX == 0 && edge.guideY == 0, "Screen-edge magnetic guides");
        HudRect sibling = new HudRect(100, 100, 80, 20);
        HudLayoutEngine.SnapResult sibCenter = HudLayoutEngine.snapDragPosition(
            122, 160, 40, 20, 1000, 600, false, 4, List.of(sibling)
        );
        check(sibCenter.x == 120 && sibCenter.guideX == 140, "Sibling center-to-center X snap");
        HudLayoutEngine.SnapResult stackGap = HudLayoutEngine.snapDragPosition(
            100, 126, 80, 20, 1000, 600, false, 4, List.of(sibling)
        );
        check(stackGap.y == 124 && stackGap.guideY == 124, "Sibling 4px vertical stack-gap snap");
        List<HudRect> resolved = HudLayoutEngine.resolveOverlaps(
            List.of(new HudRect(20, 20, 80, 20), new HudRect(20, 20, 80, 20)), 1000, 600, 4
        );
        check(resolved.size() == 2 && resolved.get(1).y >= resolved.get(0).bottom() + 4, "Anti-overlap layout solver separates colliding widgets");

        // 7. ConfigManager atomic round-trip including per-module typed settings & quote-safe brace parsing
        Path tmpDir = Files.createTempDirectory("shifter-core-test-");
        Path cfgFile = tmpDir.resolve("astren-shifter.json");
        ConfigManager mgr = new ConfigManager(cfgFile);
        ShifterConfig cfg = new ShifterConfig();
        cfg.activeProfile = "bedwars";
        cfg.registry.applyPreset("bedwars");
        cfg.registry.get("crosshair").setting("style").setString("chevron");
        cfg.registry.get("crosshair").setting("size").setDouble(7.0);
        cfg.registry.get("fps").setting("show_low").setBool(false);
        cfg.registry.get("fps").x = 0.22;
        cfg.registry.get("fps").scale = 1.4f;
        mgr.save(cfg);

        ShifterConfig loaded = mgr.load();
        check("bedwars".equals(loaded.activeProfile), "Loaded profile bedwars");
        check("chevron".equals(loaded.registry.get("crosshair").stringSetting("style", "")), "Loaded crosshair style chevron");
        check(Math.abs(loaded.registry.get("crosshair").doubleSetting("size", 0) - 7.0) < 0.01, "Loaded crosshair size 7.0");
        check(!loaded.registry.get("fps").boolSetting("show_low", true), "Loaded fps show_low false");
        check(Math.abs(loaded.registry.get("fps").x - 0.22) < 0.001, "Loaded fps x 0.22");
        check(Math.abs(loaded.registry.get("fps").scale - 1.4f) < 0.01f, "Loaded fps scale 1.4");
        // Verify quoted unbalanced braces inside a JSON string do not break block extraction
        String jsonWithBraces = Files.readString(cfgFile).replace("\"crosshair\": {", "\"crosshair\": {\"note\": \"unbalanced}brace{\", ");
        Files.writeString(cfgFile, jsonWithBraces);
        ShifterConfig loadedBraces = mgr.load();
        check("chevron".equals(loadedBraces.registry.get("crosshair").stringSetting("style", "")), "Quote-safe JSON brace parsing");
        Files.deleteIfExists(cfgFile);
        Files.deleteIfExists(tmpDir);

        System.out.println("CoreSelfTest: ALL " + passed + " CHECKS PASSED.");
    }
}
