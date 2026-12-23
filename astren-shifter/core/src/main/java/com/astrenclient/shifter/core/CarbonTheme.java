package com.astrenclient.shifter.core;

/**
 * Carbon Studio design tokens for AstrenShifter.
 * Zero purple/violet hexes, zero GPU blur passes, crisp 1px specular top hairlines.
 */
public final class CarbonTheme {
    private CarbonTheme() {}

    // Core Carbon Surfaces (ARGB)
    public static final int BG_VOID       = 0xFF0B0C0E;
    public static final int BG_SHELL      = 0xFF101114;
    public static final int BG_CARD       = 0xFF14161A;
    public static final int BG_CARD_HOVER = 0xFF1A1D23;
    public static final int BG_ELEVATED   = 0xFF1C2026;

    // Acid Lime Accent
    public static final int ACCENT        = 0xFFC8F560;
    public static final int ACCENT_BRIGHT = 0xFFD6FA82;
    public static final int ACCENT_DIM    = 0x33C8F560;
    public static final int ACCENT_TEXT   = 0xFF0B0C0E;

    // Typography
    public static final int TEXT_PRIMARY  = 0xFFF2F4F8;
    public static final int TEXT_MUTED    = 0xFF9AA3B2;
    public static final int TEXT_SUBTLE   = 0xFF6B7280;

    // Hairlines & Borders
    public static final int BORDER_SUBTLE = 0x1FFFFFFF;
    public static final int BORDER_ACTIVE = 0x66C8F560;
    public static final int TOP_SPECULAR  = 0x22FFFFFF;

    // Semantic Status
    public static final int STATUS_GOOD   = 0xFF4ADE80;
    public static final int STATUS_WARN   = 0xFFFBBF24;
    public static final int STATUS_DANGER = 0xFFF87171;

    // Carbon Studio accent swatches: Carbon Lime / Cyan / Amber / Coral / Ice.
    // Exactly five, zero purple/violet, kept byte-identical with the launcher
    // studio (launcher/shifter_manager.py :: CARBON_ACCENT_SWATCHES).
    public static final String[] ACCENT_SWATCHES = {
        "#C8F560", "#38BDF8", "#FBBF24", "#F87171", "#7DD3FC"
    };

    public static int withAlpha(int rgbOrArgb, float alpha01) {
        int a = Math.max(0, Math.min(255, Math.round(alpha01 * 255.0f)));
        return (a << 24) | (rgbOrArgb & 0x00FFFFFF);
    }

    public static float clamp01(float v) {
        if (Float.isNaN(v)) return 0.0f;
        return v < 0.0f ? 0.0f : (v > 1.0f ? 1.0f : v);
    }

    /**
     * Linear ARGB blend for the hover / press / thumb lerps.
     * Integer math only: zero allocation, safe to call every frame.
     */
    public static int lerp(int from, int to, float t) {
        float k = clamp01(t);
        int a = Math.round(((from >>> 24) & 0xFF) + ((((to >>> 24) & 0xFF) - ((from >>> 24) & 0xFF)) * k));
        int r = Math.round(((from >>> 16) & 0xFF) + ((((to >>> 16) & 0xFF) - ((from >>> 16) & 0xFF)) * k));
        int g = Math.round(((from >>> 8) & 0xFF) + ((((to >>> 8) & 0xFF) - ((from >>> 8) & 0xFF)) * k));
        int b = Math.round((from & 0xFF) + (((to & 0xFF) - (from & 0xFF)) * k));
        return (a << 24) | (r << 16) | (g << 8) | b;
    }

    public static int parseHexColor(String hex, int fallback) {
        if (hex == null) return fallback;
        String clean = hex.trim();
        if (clean.startsWith("#")) clean = clean.substring(1);
        try {
            if (clean.length() == 6) {
                return 0xFF000000 | Integer.parseInt(clean, 16);
            }
            if (clean.length() == 8) {
                return (int) Long.parseLong(clean, 16);
            }
        } catch (NumberFormatException ignored) {}
        return fallback;
    }

    public static String toHexRgb(int argb) {
        return String.format("#%06X", argb & 0x00FFFFFF);
    }
}
