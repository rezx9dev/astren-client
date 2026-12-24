package com.astrenclient.shifter.core;

/**
 * Top-level configuration state for AstrenShifter (schema v2).
 * Synchronized atomically with config/astren-shifter.json and Astren Client launcher.
 */
public final class ShifterConfig {
    public int schemaVersion = 2;
    public boolean enabled = true;
    public String menuKey = "RSHIFT";
    public String zoomKey = "C";
    public String activeProfile = "pvp";
    public String accentHex = "#C8F560";
    public float bgOpacity = 0.86f;
    public boolean showBorder = true;
    public boolean snapGrid = true;
    public int gridSize = HudLayoutEngine.DEFAULT_GRID_SIZE;
    public boolean hideInF3 = true;
    public float zoomFov = 30.0f;
    public final ModuleRegistry registry = new ModuleRegistry();

    public int accentArgb() {
        return CarbonTheme.parseHexColor(accentHex, CarbonTheme.ACCENT);
    }

    public int hudBackgroundArgb() {
        return CarbonTheme.withAlpha(CarbonTheme.BG_CARD, Math.max(0.15f, Math.min(1.0f, bgOpacity)));
    }
}
