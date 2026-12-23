package com.astrenclient.shifter.render;

import com.astrenclient.shifter.core.CarbonTheme;
import net.minecraft.client.gui.Font;
import net.minecraft.client.gui.GuiGraphicsExtractor;

/**
 * Zero-allocation Carbon Studio drawing primitives on top of native GuiGraphicsExtractor.
 * Crisp 1px chamfered corners, subtle elevation shadows, dynamic accent rails,
 * and native vector icons with zero shader blur overhead.
 */
public final class CarbonDraw {
    private CarbonDraw() {}

    public static void dropShadow(GuiGraphicsExtractor g, int x, int y, int w, int h) {
        g.fill(x - 2, y + 2, x + w + 2, y + h + 4, 0x26000000);
        g.fill(x - 1, y + 1, x + w + 1, y + h + 2, 0x3D000000);
    }

    public static void roundedRect(GuiGraphicsExtractor g, int x, int y, int w, int h, int color) {
        if (w <= 0 || h <= 0 || (color >>> 24) == 0) return;
        if (w <= 2 || h <= 2) {
            g.fill(x, y, x + w, y + h, color);
            return;
        }
        g.fill(x + 1, y, x + w - 1, y + 1, color);
        g.fill(x, y + 1, x + w, y + h - 1, color);
        g.fill(x + 1, y + h - 1, x + w - 1, y + h, color);
    }

    public static void panel(GuiGraphicsExtractor g, int x, int y, int w, int h, int bg, int border, boolean specularTop) {
        roundedRect(g, x, y, w, h, bg);
        if ((border >>> 24) != 0 && w > 2 && h > 2) {
            g.fill(x + 1, y, x + w - 1, y + 1, border);
            g.fill(x + 1, y + h - 1, x + w - 1, y + h, border);
            g.fill(x, y + 1, x + 1, y + h - 1, border);
            g.fill(x + w - 1, y + 1, x + w, y + h - 1, border);
        }
        if (specularTop && w > 6 && h > 3) {
            g.fill(x + 2, y + 1, x + w - 2, y + 2, CarbonTheme.TOP_SPECULAR);
        }
    }

    public static void card(GuiGraphicsExtractor g, int x, int y, int w, int h, boolean active, boolean hovered) {
        card(g, x, y, w, h, active, hovered, CarbonTheme.ACCENT);
    }

    public static void card(GuiGraphicsExtractor g, int x, int y, int w, int h, boolean active, boolean hovered, int accent) {
        card(g, x, y, w, h, active, accent, hovered ? 1.0f : 0.0f);
    }

    /** Lerp variant: {@code hoverAmt} 0..1 eases the hover highlight (no allocation). */
    public static void card(GuiGraphicsExtractor g, int x, int y, int w, int h, boolean active, int accent, float hoverAmt) {
        float t = CarbonTheme.clamp01(hoverAmt);
        int bg = CarbonTheme.lerp(CarbonTheme.BG_CARD, CarbonTheme.BG_CARD_HOVER, t);
        int border = active
            ? CarbonTheme.withAlpha(accent, 0.48f + 0.24f * t)
            : CarbonTheme.lerp(CarbonTheme.BORDER_SUBTLE, 0x33FFFFFF, t);
        panel(g, x, y, w, h, bg, border, true);
        if (active) {
            // Subtle active ambient tint + crisp 2px left accent rail
            g.fill(x + 1, y + 2, x + w - 1, y + h - 1, CarbonTheme.withAlpha(accent, 0.055f));
            g.fill(x + 1, y + 5, x + 3, y + h - 5, accent);
        }
    }

    public static void togglePill(GuiGraphicsExtractor g, int x, int y, boolean on, int accent) {
        togglePill(g, x, y, on, accent, on ? 1.0f : 0.0f);
    }

    /** Animated variant: {@code thumbT} (0..1) slides the knob across the track. */
    public static void togglePill(GuiGraphicsExtractor g, int x, int y, boolean on, int accent, float thumbT) {
        int w = 28;
        int h = 14;
        int track = on ? CarbonTheme.withAlpha(accent, 0.88f) : CarbonTheme.BG_ELEVATED;
        int border = on ? accent : 0x33FFFFFF;
        panel(g, x, y, w, h, track, border, false);
        // Balanced inner shading: crisp contrast with no blur pass.
        g.fill(x + 2, y + h - 3, x + w - 2, y + h - 2, 0x1E000000);
        float t = CarbonTheme.clamp01(thumbT);
        int knobX = x + 2 + Math.round((w - 14) * t);
        int knobColor = on ? CarbonTheme.ACCENT_TEXT : CarbonTheme.TEXT_PRIMARY;
        roundedRect(g, knobX, y + 2, 10, h - 4, knobColor);
        g.fill(knobX + 1, y + 3, knobX + 9, y + 4, on ? 0x2AFFFFFF : 0x26000000);
    }

    public static void button(GuiGraphicsExtractor g, Font font, int x, int y, int w, int h, String label, boolean primary, boolean hovered, int accent) {
        int bg = primary
            ? (hovered ? CarbonTheme.ACCENT_BRIGHT : accent)
            : (hovered ? CarbonTheme.BG_CARD_HOVER : CarbonTheme.BG_ELEVATED);
        int border = primary
            ? (hovered ? CarbonTheme.ACCENT_BRIGHT : accent)
            : (hovered ? CarbonTheme.withAlpha(accent, 0.45f) : CarbonTheme.BORDER_SUBTLE);
        int textCol = primary ? CarbonTheme.ACCENT_TEXT : (hovered ? CarbonTheme.TEXT_PRIMARY : CarbonTheme.TEXT_MUTED);
        panel(g, x, y, w, h, bg, border, !primary);
        int tw = font.width(label);
        g.text(font, label, x + (w - tw) / 2, y + (h - font.lineHeight) / 2 + 1, textCol, false);
    }

    public static void iconButton(GuiGraphicsExtractor g, int x, int y, int w, int h, boolean hovered, int accent) {
        int bg = hovered ? CarbonTheme.BG_CARD_HOVER : CarbonTheme.BG_ELEVATED;
        int border = hovered ? CarbonTheme.withAlpha(accent, 0.6f) : CarbonTheme.BORDER_SUBTLE;
        panel(g, x, y, w, h, bg, border, true);
        int iconCol = hovered ? accent : CarbonTheme.TEXT_MUTED;
        slidersIcon(g, x + (w - 10) / 2, y + (h - 8) / 2, iconCol);
    }

    /**
     * Crisp 10x8 native vector sliders icon (3 horizontal bars with knobs).
     * Never suffers from missing Unicode glyph boxes in Minecraft bitmap fonts.
     */
    public static void slidersIcon(GuiGraphicsExtractor g, int x, int y, int color) {
        // Row 1
        g.fill(x, y + 1, x + 10, y + 2, color);
        g.fill(x + 2, y, x + 4, y + 3, color);
        // Row 2
        g.fill(x, y + 4, x + 10, y + 5, color);
        g.fill(x + 6, y + 3, x + 8, y + 6, color);
        // Row 3
        g.fill(x, y + 7, x + 10, y + 8, color);
        g.fill(x + 3, y + 6, x + 5, y + 9, color);
    }

    public static void badge(GuiGraphicsExtractor g, Font font, int x, int y, String label, int bg, int textCol) {
        int bw = font.width(label) + 8;
        int bh = 12;
        roundedRect(g, x, y, bw, bh, bg);
        g.text(font, label, x + 4, y + 2, textCol, false);
    }

    public static void scrollbar(GuiGraphicsExtractor g, int x, int y, int trackH, int scrollOffset, int maxScroll, int accent) {
        if (maxScroll <= 0 || trackH < 20) return;
        g.fill(x, y, x + 2, y + trackH, 0x14FFFFFF);
        float ratio = (float) trackH / (float) (trackH + maxScroll);
        int thumbH = Math.max(18, Math.round(trackH * ratio));
        int maxThumbY = Math.max(1, trackH - thumbH);
        int thumbY = y + Math.round(((float) scrollOffset / (float) maxScroll) * maxThumbY);
        roundedRect(g, x, thumbY, 2, thumbH, CarbonTheme.withAlpha(accent, 0.80f));
    }

    /** Compact key-cap chip used on module cards to show / re-bind a key. */
    public static void keybindChip(GuiGraphicsExtractor g, Font font, int x, int y, int w, int h, String label, boolean hovered, int accent) {
        int bg = hovered ? CarbonTheme.withAlpha(accent, 0.30f) : CarbonTheme.BG_ELEVATED;
        int border = hovered ? CarbonTheme.withAlpha(accent, 0.70f) : 0x2AFFFFFF;
        panel(g, x, y, w, h, bg, border, false);
        String txt = font.plainSubstrByWidth(label == null ? "" : label, Math.max(8, w - 6));
        int tw = font.width(txt);
        g.text(font, txt, x + (w - tw) / 2, y + (h - font.lineHeight) / 2 + 1, hovered ? CarbonTheme.TEXT_PRIMARY : CarbonTheme.TEXT_MUTED, false);
    }

    /**
     * Very subtle top-down header wash: stacked bands of decreasing accent alpha.
     * Plain fill() calls only, so it works on both source trees with zero
     * allocation and no gradient/blur API.
     */
    public static void headerGradient(GuiGraphicsExtractor g, int x, int y, int w, int h, int accent) {
        if (w <= 0 || h <= 0) return;
        int bands = h < 6 ? h : 6;
        for (int i = 0; i < bands; i++) {
            int y0 = y + (i * h) / bands;
            int y1 = y + ((i + 1) * h) / bands;
            if (y1 <= y0) continue;
            float k = (float) i / (float) bands;
            int a = Math.round((0.065f * (1.0f - k)) * 255.0f);
            g.fill(x, y0, x + w, y1, (a << 24) | (accent & 0x00FFFFFF));
        }
    }

    public static void hudPill(GuiGraphicsExtractor g, Font font, int x, int y, int w, int h, String text, int bg, int border, int textCol, boolean showBorder) {
        if ((bg >>> 24) != 0) {
            roundedRect(g, x, y, w, h, bg);
        }
        if (showBorder && w > 2 && h > 2) {
            g.fill(x + 1, y, x + w - 1, y + 1, border);
            g.fill(x + 1, y + h - 1, x + w - 1, y + h, border);
            g.fill(x, y + 1, x + 1, y + h - 1, border);
            g.fill(x + w - 1, y + 1, x + w, y + h - 1, border);
        }
        int tw = font.width(text);
        g.text(font, text, x + (w - tw) / 2, y + (h - font.lineHeight) / 2 + 1, textCol, false);
    }
}
