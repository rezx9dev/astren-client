package com.astrenclient.shifter.render;

import com.astrenclient.shifter.ShifterClient;
import com.astrenclient.shifter.core.*;
import net.minecraft.client.gui.GuiGraphicsExtractor;
import net.minecraft.client.gui.components.EditBox;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.client.input.KeyEvent;
import net.minecraft.client.input.MouseButtonEvent;
import net.minecraft.network.chat.Component;
import com.mojang.blaze3d.platform.InputConstants;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * AstrenShifter v1.0 Carbon Studio Right-Shift Menu (Minecraft 26.4).
 * Responsive Carbon Studio modal with:
 * - Dynamic accent theming across rails, badges, borders, and scrollbars
 * - Category sidebar with live active counters + 2x3 compact Profile Presets grid
 * - Live module search with clear button and automatic scroll reset
 * - Scissor-clipped 2-column Module Cards with descriptions, HUD badges & vector settings icon
 * - Scrollable Per-Module Settings Drawer with visual slider progress bars
 * - Bottom Global Quick-Controls bar (Master HUD, Hide in F3, HUD Border, Opacity)
 */
public final class ShifterMenuScreen extends Screen {
    private static final int ONGLET_H = 26;
    private static final String[] ONGLET_LABELS = {"MODULES", "PROFILES", "SETTINGS"};
    private static final int HEADER_H = 44;
    private static final int FOOTER_H = 28;
    private static final String[] ACCENT_SWATCHES = CarbonTheme.ACCENT_SWATCHES;

    private static volatile boolean openFlag = false;

    private int activeOnglet = 0;
    private ModuleCategory selectedCategory = null;
    private ShifterModule editingModule = null;
    private EditBox searchBox;
    private String lastQuery = "";
    private int scrollOffset = 0;
    private int drawerScrollOffset = 0;
    private double lastMouseX = -1;
    private double lastMouseY = -1;

    // --- Carbon Studio motion (all primitive: zero per-frame allocation) ---
    private final CarbonUi ui = new CarbonUi();
    private float frameDt = 0.016f;
    private float openT = 1.0f;
    private long openNanos = 0L;
    private long closeNanos = 0L;
    private long lastFrameNanos = 0L;
    private boolean closing = false;
    private boolean closeRequested = false;
    private float scrollVisual = 0.0f;
    private ModuleSetting bindingSetting = null;

    public static boolean isOpen() {
        return openFlag;
    }

    /**
     * Re-derives the static open flag from the screen that is actually showing.
     * onClose() clears the flag, but if another screen replaces this one (server
     * switch, crash screen, another mod) onClose() never runs and the flag stays
     * stuck: the HUD would stay hidden (('HUD editor', 'ShifterMenuScreen')) or Right-Shift would stop opening the
     * menu for the rest of the session. HudOverlayRenderer.render() calls this once
     * per frame, so the flag always self-corrects on the next frame.
     *
     * @param current the live Minecraft.screen, typed as Object so this helper
     *                depends on no screen class at all
     */
    public static void syncOpenFromScreen(Object current) {
        openFlag = current instanceof ShifterMenuScreen;
    }

    public ShifterMenuScreen() {
        this(null);
    }

    public ShifterMenuScreen(ShifterModule openSettingsFor) {
        super(Component.literal("AstrenShifter"));
        this.editingModule = openSettingsFor;
    }

    private int modalW() {
        return Math.min(604, Math.max(410, this.width - 24));
    }

    private int modalH() {
        return Math.min(386, Math.max(256, this.height - 20));
    }

    private int sidebarW(int mw) {
        return Math.min(146, Math.max(116, mw / 4));
    }

    @Override
    protected void init() {
        openFlag = true;
        int mw = modalW();
        int mh = modalH();
        int sw = sidebarW(mw);
        int left = (this.width - mw) / 2;
        int top = (this.height - mh) / 2;

        int searchW = Math.min(200, Math.max(115, mw - sw - 210));
        this.searchBox = new EditBox(
            this.font,
            left + sw + 14,
            top + ONGLET_H + 13,
            searchW,
            18,
            Component.literal("Search modules...")
        );
        this.searchBox.setHint(Component.literal("Search 33 modules..."));
        this.searchBox.setValue(lastQuery);
        this.searchBox.setResponder(val -> {
            if (!val.equals(lastQuery)) {
                lastQuery = val;
                scrollOffset = 0;
            }
        });
        this.addRenderableWidget(this.searchBox);
    }

    @Override
    public void mouseMoved(double mouseX, double mouseY) {
        this.lastMouseX = mouseX;
        this.lastMouseY = mouseY;
        super.mouseMoved(mouseX, mouseY);
    }

    @Override
    public void extractRenderState(GuiGraphicsExtractor g) {
        int mouseX = (int) this.lastMouseX;
        int mouseY = (int) this.lastMouseY;
        tickAnimation();
        if (closeRequested) {
            onClose();
            return;
        }

        // Subtle dark backdrop vignette - fades in with the modal
        int veil = Math.round(176.0f * openT);
        g.fill(0, 0, this.width, this.height, (veil << 24) | 0x050608);

        // Slight scale-in: the shell grows from a 10px inset to full size
        int grow = Math.round((1.0f - openT) * 10.0f);
        int mw = Math.max(160, modalW() - grow * 2);
        int mh = Math.max(120, modalH() - grow * 2);
        int sw = sidebarW(mw);
        int left = (this.width - mw) / 2;
        int top = (this.height - mh) / 2;

        ShifterConfig cfg = ShifterClient.get().config();
        int accent = cfg.accentArgb();

        // Modal elevation shadow + Carbon Void shell
        CarbonDraw.dropShadow(g, left, top, mw, mh);
        CarbonDraw.panel(g, left, top, mw, mh, CarbonTheme.BG_VOID, CarbonTheme.BORDER_SUBTLE, true);
        CarbonDraw.panel(g, left, top, sw, mh, CarbonTheme.BG_SHELL, CarbonTheme.BORDER_SUBTLE, false);
        // Hairline divider separating sidebar & main pane (crisp, no blur)
        g.fill(left + sw, top + 1, left + sw + 1, top + mh - 1, 0x26FFFFFF);

        renderSidebar(g, left, top, sw, mh, mouseX, mouseY, cfg, accent);

        int mainX = left + sw + 1;
        int mainW = mw - sw - 1;

        renderOngletsBar(g, mainX, top, mainW, mouseX, mouseY, accent);
        int paneTop = top + ONGLET_H;
        int paneH = mh - ONGLET_H - FOOTER_H;
        if (editingModule != null) {
            if (this.searchBox != null) this.searchBox.setVisible(false);
            renderSettingsDrawer(g, mainX + 12, paneTop + 8, mainW - 24, paneH - 12, mouseX, mouseY, accent);
        } else if (activeOnglet == 1) {
            if (this.searchBox != null) this.searchBox.setVisible(false);
            renderProfilesOnglet(g, mainX, paneTop, mainW, paneH, mouseX, mouseY, cfg, accent);
        } else if (activeOnglet == 2) {
            if (this.searchBox != null) this.searchBox.setVisible(false);
            renderGlobalSettingsOnglet(g, mainX, paneTop, mainW, paneH, mouseX, mouseY, cfg, accent);
        } else {
            if (this.searchBox != null) this.searchBox.setVisible(openT >= 0.999f);
            renderHeaderBar(g, mainX, paneTop, mainW, mouseX, mouseY, cfg, accent);
            renderModuleGrid(g, mainX, paneTop + HEADER_H, mainW, paneH - HEADER_H, mouseX, mouseY, cfg, accent);
        }

        renderFooterBar(g, mainX, top + mh - FOOTER_H, mainW, FOOTER_H, mouseX, mouseY, cfg, accent);

        if (openT < 0.999f) {
            g.fill(left, top, left + mw, top + mh, Math.round((1.0f - openT) * 120.0f) << 24);
        }
        super.extractRenderState(g);
    }

    private void renderSidebar(GuiGraphicsExtractor g, int left, int top, int sw, int mh, int mouseX, int mouseY, ShifterConfig cfg, int accent) {
        // Brand emblem
        CarbonDraw.roundedRect(g, left + 12, top + 13, 18, 18, CarbonTheme.withAlpha(accent, 0.16f));
        CarbonDraw.roundedRect(g, left + 16, top + 17, 10, 10, accent);
        g.text(this.font, "SHIFTER", left + 36, top + 17, CarbonTheme.TEXT_PRIMARY, true);
        g.fill(left + 10, top + 38, left + sw - 10, top + 39, 0x14FFFFFF);

        // Category filters with live enabled counts
        int allEnabled = (int) cfg.registry.all().stream().filter(m -> m.enabled).count();
        renderCatButton(
            g, left + 10, top + 45, sw - 20, 19,
            "All Modules", allEnabled + "/" + cfg.registry.all().size(),
            selectedCategory == null && editingModule == null, mouseX, mouseY, accent
        );
        int cy = top + 66;
        for (ModuleCategory cat : ModuleCategory.values()) {
            List<ShifterModule> catMods = cfg.registry.filter(cat, "");
            int onCount = 0;
            for (ShifterModule mm : catMods) {
                if (mm.enabled) onCount++;
            }
            renderCatButton(
                g, left + 10, cy, sw - 20, 19,
                cat.displayName(), onCount + "/" + catMods.size(),
                selectedCategory == cat && editingModule == null, mouseX, mouseY, accent
            );
            cy += 21;
        }

        // Primary EDIT HUD CTA
        int editBtnY = top + mh - 34;
        boolean editHov = inBox(mouseX, mouseY, left + 10, editBtnY, sw - 20, 24);
        CarbonDraw.button(g, this.font, left + 10, editBtnY, sw - 20, 24, "EDIT HUD", true, editHov, accent);
    }

    private void renderHeaderBar(GuiGraphicsExtractor g, int mainX, int top, int mainW, int mouseX, int mouseY, ShifterConfig cfg, int accent) {
        CarbonDraw.headerGradient(g, mainX, top, mainW, HEADER_H, accent);
        g.fill(mainX, top + HEADER_H - 1, mainX + mainW, top + HEADER_H, 0x26FFFFFF);

        // Optional clear 'X' button right beside searchBox
        if (this.searchBox != null && !this.searchBox.getValue().isEmpty()) {
            int clrX = this.searchBox.getX() + this.searchBox.getWidth() + 4;
            int clrY = top + 13;
            boolean clrHov = inBox(mouseX, mouseY, clrX, clrY, 18, 18);
            CarbonDraw.button(g, this.font, clrX, clrY, 18, 18, "x", false, clrHov, accent);
        }

        // Active counter pill on far right
        int activeCount = (int) cfg.registry.all().stream().filter(m -> m.enabled).count();
        String badge = activeCount + "/" + cfg.registry.all().size() + " ON";
        int bw = this.font.width(badge) + 14;
        int bx = mainX + mainW - bw - 12;
        CarbonDraw.hudPill(g, this.font, bx, top + 13, bw, 18, badge, CarbonTheme.BG_CARD, CarbonTheme.withAlpha(accent, 0.45f), accent, true);

        // Dynamic accent swatches
        int swStep = 14;
        int swStart = bx - (ACCENT_SWATCHES.length * swStep) - 8;
        int searchRight = this.searchBox != null ? (this.searchBox.getX() + this.searchBox.getWidth() + 26) : (mainX + 140);
        if (swStart >= searchRight) {
            for (int i = 0; i < ACCENT_SWATCHES.length; i++) {
                int sx = swStart + i * swStep;
                int sy = top + 17;
                int col = CarbonTheme.parseHexColor(ACCENT_SWATCHES[i], CarbonTheme.ACCENT);
                boolean active = ACCENT_SWATCHES[i].equalsIgnoreCase(cfg.accentHex);
                boolean hov = inBox(mouseX, mouseY, sx - 1, sy - 1, 12, 12);
                if (active || hov) {
                    CarbonDraw.roundedRect(g, sx - 1, sy - 1, 12, 12, active ? CarbonTheme.TEXT_PRIMARY : 0x66FFFFFF);
                }
                CarbonDraw.roundedRect(g, sx, sy, 10, 10, col);
            }
        }
    }

    private void renderModuleGrid(GuiGraphicsExtractor g, int mainX, int gridTop, int mainW, int gridH, int mouseX, int mouseY, ShifterConfig cfg, int accent) {
        String query = this.searchBox != null ? this.searchBox.getValue() : "";
        List<ShifterModule> list = cfg.registry.filter(selectedCategory, query);
        int padX = 12;
        int padY = 10;
        int gap = 8;
        int scrollbarSpace = 8;
        int cardW = (mainW - padX * 2 - gap - scrollbarSpace) / 2;
        int cardH = 56;
        int viewBottom = gridTop + gridH - 4;

        int maxScroll = computeMaxScroll(list.size(), cardH, gap, gridH - padY);
        if (scrollOffset > maxScroll) scrollOffset = maxScroll;
        if (scrollOffset < 0) scrollOffset = 0;
        // Ease the drawn position toward the logical offset for a softer scroll.
        scrollVisual += (scrollOffset - scrollVisual) * Math.min(1.0f, frameDt * 20.0f);
        if (Math.abs(scrollOffset - scrollVisual) < 0.4f) scrollVisual = scrollOffset;
        final int scrollDraw = Math.round(scrollVisual);

        g.enableScissor(mainX + 4, gridTop + 2, mainX + mainW - 4, viewBottom);

        if (list.isEmpty()) {
            String empty = "No modules match \"" + query + "\"";
            int ew = this.font.width(empty);
            g.text(this.font, empty, mainX + (mainW - ew) / 2, gridTop + gridH / 2 - 6, CarbonTheme.TEXT_MUTED, false);
        } else {
            for (int i = 0; i < list.size(); i++) {
                int col = i % 2;
                int row = i / 2;
                int x = mainX + padX + col * (cardW + gap);
                int y = gridTop + padY + row * (cardH + gap) - scrollDraw;
                if (y + cardH < gridTop || y > viewBottom) continue;

                ShifterModule m = list.get(i);
                boolean hov = inBox(mouseX, mouseY, x, y, cardW, cardH) && mouseY >= gridTop && mouseY <= viewBottom;
                CarbonDraw.card(g, x, y, cardW, cardH, m.enabled, accent, ui.step(CarbonUi.key(m.id, "hov"), hov, frameDt));

                // Status dot + Module Name + optional HUD micro-badge
                int dotCol = m.enabled ? accent : CarbonTheme.TEXT_SUBTLE;
                CarbonDraw.roundedRect(g, x + 9, y + 11, 5, 5, dotCol);

                int textMaxW = cardW - 86;
                String title = this.font.plainSubstrByWidth(m.name, Math.max(40, textMaxW));
                g.text(this.font, title, x + 18, y + 9, CarbonTheme.TEXT_PRIMARY, true);

                if (m.hasHudWidget) {
                    int nameW = this.font.width(title);
                    int badgeX = x + 22 + nameW;
                    if (badgeX + 26 < x + cardW - 66) {
                        CarbonDraw.badge(
                            g, this.font, badgeX, y + 7, "HUD",
                            m.enabled ? CarbonTheme.withAlpha(accent, 0.16f) : 0x16FFFFFF,
                            m.enabled ? accent : CarbonTheme.TEXT_SUBTLE
                        );
                    }
                }

                // Category + 1-line truncated description
                String desc = this.font.plainSubstrByWidth(m.description, Math.max(50, cardW - 22));
                g.text(this.font, desc, x + 9, y + 25, CarbonTheme.TEXT_MUTED, false);
                g.text(this.font, m.category.displayName().toUpperCase(Locale.ROOT), x + 9, y + 39, CarbonTheme.TEXT_SUBTLE, false);

                // Native vector sliders button (settings) + Toggle pill
                int optX = x + cardW - 64;
                int optY = y + 8;
                boolean optHov = hov && inBox(mouseX, mouseY, optX, optY, 20, 16);
                CarbonDraw.iconButton(g, optX, optY, 20, 16, optHov, accent);

                CarbonDraw.togglePill(g, x + cardW - 38, y + 9, m.enabled, accent, ui.step(CarbonUi.key(m.id, "tgl"), m.enabled, frameDt));
                renderKeybindChip(g, m, x, y, cardW, cardH, mouseX, mouseY, hov, accent);
            }
        }
        g.disableScissor();

        CarbonDraw.scrollbar(g, mainX + mainW - 8, gridTop + padY, Math.max(20, gridH - padY - 8), scrollDraw, maxScroll, accent);
    }

    private void renderFooterBar(GuiGraphicsExtractor g, int mainX, int footY, int mainW, int footH, int mouseX, int mouseY, ShifterConfig cfg, int accent) {
        g.fill(mainX, footY, mainX + mainW, footY + 1, 0x14FFFFFF);
        int by = footY + 5;
        int x = mainX + 12;

        String masterLbl = cfg.enabled ? "HUD: ON" : "HUD: OFF";
        CarbonDraw.button(g, this.font, x, by, 56, 18, masterLbl, cfg.enabled, inBox(mouseX, mouseY, x, by, 56, 18), accent);
        x += 61;

        String f3Lbl = cfg.hideInF3 ? "F3 HIDE: ON" : "F3 HIDE: OFF";
        CarbonDraw.button(g, this.font, x, by, 70, 18, f3Lbl, false, inBox(mouseX, mouseY, x, by, 70, 18), accent);
        x += 75;

        String borderLbl = cfg.showBorder ? "BORDER: ON" : "BORDER: OFF";
        CarbonDraw.button(g, this.font, x, by, 72, 18, borderLbl, false, inBox(mouseX, mouseY, x, by, 72, 18), accent);
        x += 78;

        int opPct = Math.round(cfg.bgOpacity * 100.0f);
        if (x + 106 <= mainX + mainW - 8) {
            CarbonDraw.button(g, this.font, x, by, 18, 18, "-", false, inBox(mouseX, mouseY, x, by, 18, 18), accent);
            String opLbl = "BG " + opPct + "%";
            int ow = this.font.width(opLbl);
            g.text(this.font, opLbl, x + 22 + (44 - ow) / 2, by + 5, CarbonTheme.TEXT_MUTED, false);
            CarbonDraw.button(g, this.font, x + 68, by, 18, 18, "+", false, inBox(mouseX, mouseY, x + 68, by, 18, 18), accent);
        }

        String hint = "RMB: Settings";
        int hw = this.font.width(hint);
        if (mainX + mainW - hw - 10 > x + 94) {
            g.text(this.font, hint, mainX + mainW - hw - 10, by + 5, CarbonTheme.TEXT_SUBTLE, false);
        }
    }

    private void renderSettingsDrawer(GuiGraphicsExtractor g, int x, int y, int w, int h, int mouseX, int mouseY, int accent) {
        ShifterModule m = editingModule;
        CarbonDraw.panel(g, x, y, w, h, CarbonTheme.BG_CARD, CarbonTheme.withAlpha(accent, 0.35f), true);

        // Fixed drawer header
        CarbonDraw.button(g, this.font, x + 10, y + 10, 56, 19, "< BACK", false, inBox(mouseX, mouseY, x + 10, y + 10, 56, 19), accent);
        g.text(this.font, m.name, x + 74, y + 15, CarbonTheme.TEXT_PRIMARY, true);
        int nameW = this.font.width(m.name);
        CarbonDraw.badge(g, this.font, x + 80 + nameW, y + 13, m.category.displayName().toUpperCase(Locale.ROOT), CarbonTheme.withAlpha(accent, 0.16f), accent);
        CarbonDraw.button(g, this.font, x + w - 70, y + 10, 60, 19, "RESET", false, inBox(mouseX, mouseY, x + w - 70, y + 10, 60, 19), accent);

        String desc = this.font.plainSubstrByWidth(m.description, w - 24);
        g.text(this.font, desc, x + 12, y + 36, CarbonTheme.TEXT_MUTED, false);
        g.fill(x + 10, y + 50, x + w - 10, y + 51, 0x16FFFFFF);

        // Scrollable settings rows
        int bodyTop = y + 56;
        int bodyBottom = y + h - 8;
        int bodyH = Math.max(40, bodyBottom - bodyTop);
        int rowCount = 2 + (m.hasHudWidget ? 2 : 0) + m.settings().size();
        int totalRowsH = rowCount * 28 + 8;
        int maxDrawerScroll = Math.max(0, totalRowsH - bodyH);
        if (drawerScrollOffset > maxDrawerScroll) drawerScrollOffset = maxDrawerScroll;
        if (drawerScrollOffset < 0) drawerScrollOffset = 0;

        g.enableScissor(x + 4, bodyTop, x + w - 4, bodyBottom);
        int ry = bodyTop + 2 - drawerScrollOffset;
        int rightEdge = x + w - 16;

        // Row: Module Enabled
        drawSettingRowBg(g, x + 10, ry, w - 24, 24);
        g.text(this.font, "Module Enabled", x + 16, ry + 8, CarbonTheme.TEXT_PRIMARY, true);
        CarbonDraw.togglePill(g, rightEdge - 32, ry + 5, m.enabled, accent, ui.step(CarbonUi.key(m.id, "en"), m.enabled, frameDt));
        ry += 28;

        if (m.hasHudWidget) {
            drawSettingRowBg(g, x + 10, ry, w - 24, 24);
            g.text(this.font, "Show HUD Background", x + 16, ry + 8, CarbonTheme.TEXT_PRIMARY, true);
            CarbonDraw.togglePill(g, rightEdge - 32, ry + 5, m.showBackground, accent, ui.step(CarbonUi.key(m.id, "bg"), m.showBackground, frameDt));
            ry += 28;

            drawSettingRowBg(g, x + 10, ry, w - 24, 24);
            g.text(this.font, "HUD Scale", x + 16, ry + 8, CarbonTheme.TEXT_PRIMARY, true);
            String scaleVal = String.format(Locale.ROOT, "%.1fx", m.scale);
            g.text(this.font, scaleVal, rightEdge - 100, ry + 8, accent, false);
            CarbonDraw.button(g, this.font, rightEdge - 66, ry + 3, 28, 18, "-", false, inBox(mouseX, mouseY, rightEdge - 66, ry + 3, 28, 18), accent);
            CarbonDraw.button(g, this.font, rightEdge - 34, ry + 3, 28, 18, "+", false, inBox(mouseX, mouseY, rightEdge - 34, ry + 3, 28, 18), accent);
            ry += 28;
        }

        for (ModuleSetting s : m.settings()) {
            drawSettingRowBg(g, x + 10, ry, w - 24, 24);
            g.text(this.font, s.label, x + 16, ry + 8, CarbonTheme.TEXT_PRIMARY, true);
            switch (s.kind) {
                case TOGGLE -> CarbonDraw.togglePill(g, rightEdge - 32, ry + 5, s.asBool(), accent);
                case CHOICE, KEYBIND -> {
                    String val = s.asString().toUpperCase(Locale.ROOT);
                    CarbonDraw.button(g, this.font, rightEdge - 88, ry + 3, 82, 18, val, false, inBox(mouseX, mouseY, rightEdge - 88, ry + 3, 82, 18), accent);
                }
                case SLIDER -> {
                    double pct = (s.max > s.min) ? Math.max(0.0, Math.min(1.0, (s.asDouble() - s.min) / (s.max - s.min))) : 0.0;
                    int barX = rightEdge - 144;
                    int barW = 40;
                    CarbonDraw.roundedRect(g, barX, ry + 10, barW, 4, 0x22FFFFFF);
                    int fillW = Math.max(2, (int) Math.round(barW * pct));
                    CarbonDraw.roundedRect(g, barX, ry + 10, fillW, 4, accent);
                    String val = String.format(Locale.ROOT, "%.1f", s.asDouble());
                    g.text(this.font, val, rightEdge - 98, ry + 8, accent, false);
                    CarbonDraw.button(g, this.font, rightEdge - 66, ry + 3, 28, 18, "-", false, inBox(mouseX, mouseY, rightEdge - 66, ry + 3, 28, 18), accent);
                    CarbonDraw.button(g, this.font, rightEdge - 34, ry + 3, 28, 18, "+", false, inBox(mouseX, mouseY, rightEdge - 34, ry + 3, 28, 18), accent);
                }
            }
            ry += 28;
        }

        // Accent swatch row - Carbon Lime / Cyan / Amber / Coral / Ice
        drawSettingRowBg(g, x + 10, ry, w - 24, 24);
        g.text(this.font, "Accent Color", x + 16, ry + 8, CarbonTheme.TEXT_PRIMARY, true);
        {
            ShifterConfig cfgA = ShifterClient.get().config();
            int swStepA = 14;
            int swStartA = rightEdge - ACCENT_SWATCHES.length * swStepA;
            for (int i = 0; i < ACCENT_SWATCHES.length; i++) {
                int sx = swStartA + i * swStepA;
                int col = CarbonTheme.parseHexColor(ACCENT_SWATCHES[i], CarbonTheme.ACCENT);
                boolean activeA = ACCENT_SWATCHES[i].equalsIgnoreCase(cfgA.accentHex);
                boolean hovA = inBox(mouseX, mouseY, sx - 2, ry + 4, 14, 16);
                if (activeA || hovA) {
                    CarbonDraw.roundedRect(g, sx - 2, ry + 4, 14, 16, activeA ? CarbonTheme.TEXT_PRIMARY : 0x55FFFFFF);
                }
                CarbonDraw.roundedRect(g, sx - 1, ry + 5, 12, 14, col);
            }
        }
        ry += 28;
        g.disableScissor();

        CarbonDraw.scrollbar(g, x + w - 7, bodyTop + 2, bodyH - 4, drawerScrollOffset, maxDrawerScroll, accent);
    }

    private static ModuleSetting firstKeybind(ShifterModule m) {
        for (ModuleSetting s : m.settings()) {
            if (s.kind == ModuleSetting.Kind.KEYBIND) return s;
        }
        return null;
    }

    /** Key-cap chip at the bottom-right of a module card (shows the bound key). */
    private void renderKeybindChip(GuiGraphicsExtractor g, ShifterModule m, int x, int y, int cardW, int cardH, int mouseX, int mouseY, boolean cardHovered, int accent) {
        ModuleSetting kb = firstKeybind(m);
        if (kb == null) return;
        int chipW = 54;
        int chipX = x + cardW - chipW - 8;
        int chipY = y + cardH - 20;
        boolean capturing = bindingSetting == kb;
        boolean hov = cardHovered && inBox(mouseX, mouseY, chipX, chipY, chipW, 14);
        String label = capturing ? "PRESS KEY" : kb.asString();
        CarbonDraw.keybindChip(g, this.font, chipX, chipY, chipW, 14, label, capturing || hov, accent);
    }

    /** Advances the open/close fade + scale animation (pure primitive math). */
    private void tickAnimation() {
        long now = System.nanoTime();
        if (lastFrameNanos == 0L) lastFrameNanos = now;
        float dt = (now - lastFrameNanos) / 1_000_000_000.0f;
        lastFrameNanos = now;
        frameDt = (dt <= 0.0f || dt > 0.1f) ? 0.016f : dt;
        if (openNanos == 0L) openNanos = now;
        if (closing) {
            if (closeNanos == 0L) closeNanos = now;
            float c = (now - closeNanos) / 140_000_000.0f;
            if (c >= 1.0f) {
                openT = 0.0f;
                closeRequested = true;
                return;
            }
            float inv = 1.0f - CarbonTheme.clamp01(c);
            openT = inv * inv * inv;
        } else {
            float o = (now - openNanos) / 160_000_000.0f;
            if (o >= 1.0f) {
                openT = 1.0f;
            } else {
                float inv = 1.0f - CarbonTheme.clamp01(o);
                openT = 1.0f - inv * inv * inv;
            }
        }
    }

    private static void drawSettingRowBg(GuiGraphicsExtractor g, int x, int y, int w, int h) {
        CarbonDraw.roundedRect(g, x, y, w, h, 0x10FFFFFF);
    }

    private static int computeMaxScroll(int itemCount, int cardH, int gap, int viewportH) {
        int rows = (itemCount + 1) / 2;
        int totalH = rows * (cardH + gap);
        return Math.max(0, totalH - viewportH);
    }

    @Override
    public boolean keyPressed(KeyEvent event) {
        if (bindingSetting != null) {
            // Keybind capture: ESC cancels, any other key binds.
            if (event.key() != InputConstants.KEY_ESCAPE) {
                String name = CarbonUi.keyName(event.key());
                if (name != null) {
                    bindingSetting.setString(name);
                    ShifterClient.get().saveConfig();
                }
            }
            bindingSetting = null;
            return true;
        }
        if (event.key() == InputConstants.KEY_ESCAPE || (event.key() == InputConstants.KEY_RSHIFT && (this.searchBox == null || !this.searchBox.isFocused()))) {
            if (editingModule != null) {
                editingModule = null;
                drawerScrollOffset = 0;
                return true;
            }
            closing = true;
            closeNanos = 0L;
            return true;
        }
        if (editingModule == null && this.searchBox != null && ((event.key() == InputConstants.KEY_F && CarbonUi.ctrlDown()) || (event.key() == InputConstants.KEY_SLASH && !this.searchBox.isFocused()))) {
            this.setFocused(this.searchBox);
            this.searchBox.setFocused(true);
            return true;
        }
        if (editingModule == null && event.key() == InputConstants.KEY_TAB && (this.searchBox == null || !this.searchBox.isFocused())) {
            activeOnglet = (activeOnglet + 1) % ONGLET_LABELS.length;
            return true;
        }
        return super.keyPressed(event);
    }

    @Override
    public boolean mouseClicked(MouseButtonEvent event, boolean doubleClick) {
        double mouseX = event.x();
        double mouseY = event.y();
        int button = event.button();
        this.lastMouseX = mouseX;
        this.lastMouseY = mouseY;

        int mw = modalW();
        int mh = modalH();
        int sw = sidebarW(mw);
        int left = (this.width - mw) / 2;
        int top = (this.height - mh) / 2;
        int mainX = left + sw + 1;
        int mainW = mw - sw - 1;

        ShifterClient client = ShifterClient.get();
        ShifterConfig cfg = client.config();

        // Sidebar: All category
        if (inBox(mouseX, mouseY, left + 10, top + 45, sw - 20, 19)) {
            activeOnglet = 0;
            selectedCategory = null;
            editingModule = null;
            scrollOffset = 0;
            return true;
        }
        int cy = top + 66;
        for (ModuleCategory cat : ModuleCategory.values()) {
            if (inBox(mouseX, mouseY, left + 10, cy, sw - 20, 19)) {
                activeOnglet = 0;
                selectedCategory = cat;
                editingModule = null;
                scrollOffset = 0;
                return true;
            }
            cy += 21;
        }

        // Sidebar: EDIT HUD
        int editBtnY = top + mh - 34;
        if (inBox(mouseX, mouseY, left + 10, editBtnY, sw - 20, 24)) {
            openFlag = false;
            if (this.minecraft != null) this.minecraft.setScreenAndShow(new HudEditorScreen(this));
            return true;
        }

        // Footer global quick controls
        int footY = top + mh - FOOTER_H;
        if (mouseY >= footY && mouseY <= top + mh && mouseX >= mainX) {
            if (handleFooterClick(mouseX, mouseY, mainX, footY, mainW, client, cfg)) {
                return true;
            }
        }

        // Top Onglets bar clicks (MODULES | PROFILES | SETTINGS)
        if (mouseX >= mainX && mouseX <= mainX + mainW && mouseY >= top && mouseY <= top + ONGLET_H) {
            int tabW = Math.min(110, (mainW - 16) / ONGLET_LABELS.length);
            for (int i = 0; i < ONGLET_LABELS.length; i++) {
                int tx = mainX + 8 + i * (tabW + 4);
                if (inBox(mouseX, mouseY, tx, top + 3, tabW, ONGLET_H - 3)) {
                    activeOnglet = i;
                    editingModule = null;
                    drawerScrollOffset = 0;
                    return true;
                }
            }
        }

        int paneTop = top + ONGLET_H;
        int paneH = mh - ONGLET_H - FOOTER_H;

        // Settings Drawer clicks
        if (editingModule != null) {
            return handleDrawerClick(mouseX, mouseY, mainX + 12, paneTop + 8, mainW - 24, paneH - 12, client);
        }

        if (activeOnglet == 1) {
            return handleProfilesOngletClick(mouseX, mouseY, mainX, paneTop, mainW, client, cfg);
        }
        if (activeOnglet == 2) {
            return handleGlobalSettingsOngletClick(mouseX, mouseY, mainX, paneTop, mainW, client, cfg);
        }

        // Header clear search 'X' button
        if (this.searchBox != null && !this.searchBox.getValue().isEmpty()) {
            int clrX = this.searchBox.getX() + this.searchBox.getWidth() + 4;
            if (inBox(mouseX, mouseY, clrX, paneTop + 13, 18, 18)) {
                this.searchBox.setValue("");
                lastQuery = "";
                scrollOffset = 0;
                return true;
            }
        }

        // Header accent swatches
        int activeCount = (int) cfg.registry.all().stream().filter(m -> m.enabled).count();
        String badge = activeCount + "/" + cfg.registry.all().size() + " ON";
        int bx = mainX + mainW - (this.font.width(badge) + 14) - 12;
        int swStep = 14;
        int swStart = bx - (ACCENT_SWATCHES.length * swStep) - 8;
        for (int i = 0; i < ACCENT_SWATCHES.length; i++) {
            int sx = swStart + i * swStep;
            if (inBox(mouseX, mouseY, sx - 1, paneTop + 16, 12, 12)) {
                cfg.accentHex = ACCENT_SWATCHES[i];
                client.saveConfig();
                return true;
            }
        }

        // Module Grid clicks
        int gridTop = paneTop + HEADER_H;
        int gridBottom = top + mh - FOOTER_H - 4;
        if (mouseY >= gridTop && mouseY <= gridBottom && mouseX >= mainX) {
            String query = this.searchBox != null ? this.searchBox.getValue() : "";
            List<ShifterModule> list = cfg.registry.filter(selectedCategory, query);
            int padX = 12;
            int padY = 10;
            int gap = 8;
            int scrollbarSpace = 8;
            int cardW = (mainW - padX * 2 - gap - scrollbarSpace) / 2;
            int cardH = 56;
            for (int i = 0; i < list.size(); i++) {
                int x = mainX + padX + (i % 2) * (cardW + gap);
                int y = gridTop + padY + (i / 2) * (cardH + gap) - scrollOffset;
                if (inBox(mouseX, mouseY, x, y, cardW, cardH)) {
                    ShifterModule m = list.get(i);
                    ModuleSetting kb = firstKeybind(m);
                    if (kb != null && inBox(mouseX, mouseY, x + cardW - 62, y + cardH - 20, 54, 14)) {
                        bindingSetting = kb;
                        return true;
                    }
                    int optX = x + cardW - 64;
                    int optY = y + 8;
                    if (inBox(mouseX, mouseY, optX, optY, 20, 16) || button == InputConstants.MOUSE_BUTTON_RIGHT) {
                        editingModule = m;
                        drawerScrollOffset = 0;
                    } else {
                        m.enabled = !m.enabled;
                        cfg.activeProfile = "custom";
                        client.saveConfig();
                    }
                    return true;
                }
            }
        }

        return super.mouseClicked(event, doubleClick);
    }

    private boolean handleFooterClick(double mx, double my, int mainX, int footY, int mainW, ShifterClient client, ShifterConfig cfg) {
        int by = footY + 5;
        int x = mainX + 12;
        if (inBox(mx, my, x, by, 56, 18)) {
            cfg.enabled = !cfg.enabled;
            client.saveConfig();
            return true;
        }
        x += 61;
        if (inBox(mx, my, x, by, 70, 18)) {
            cfg.hideInF3 = !cfg.hideInF3;
            client.saveConfig();
            return true;
        }
        x += 75;
        if (inBox(mx, my, x, by, 72, 18)) {
            cfg.showBorder = !cfg.showBorder;
            client.saveConfig();
            return true;
        }
        x += 78;
        if (x + 106 <= mainX + mainW - 8) {
            if (inBox(mx, my, x, by, 18, 18)) {
                cfg.bgOpacity = Math.max(0.15f, Math.round((cfg.bgOpacity - 0.05f) * 100.0f) / 100.0f);
                client.saveConfig();
                return true;
            }
            if (inBox(mx, my, x + 68, by, 18, 18)) {
                cfg.bgOpacity = Math.min(1.0f, Math.round((cfg.bgOpacity + 0.05f) * 100.0f) / 100.0f);
                client.saveConfig();
                return true;
            }
        }
        return false;
    }

    private boolean handleDrawerClick(double mx, double my, int x, int y, int w, int h, ShifterClient client) {
        ShifterModule m = editingModule;
        if (inBox(mx, my, x + 10, y + 10, 56, 19)) {
            editingModule = null;
            drawerScrollOffset = 0;
            return true;
        }
        if (inBox(mx, my, x + w - 70, y + 10, 60, 19)) {
            m.resetLayout();
            m.resetSettings();
            client.saveConfig();
            return true;
        }

        int bodyTop = y + 56;
        int bodyBottom = y + h - 8;
        if (my < bodyTop || my > bodyBottom) return false;

        int ry = bodyTop + 2 - drawerScrollOffset;
        int rightEdge = x + w - 16;

        if (inBox(mx, my, rightEdge - 34, ry + 3, 32, 18)) {
            m.enabled = !m.enabled;
            client.saveConfig();
            return true;
        }
        ry += 28;
        if (m.hasHudWidget) {
            if (inBox(mx, my, rightEdge - 34, ry + 3, 32, 18)) {
                m.showBackground = !m.showBackground;
                client.saveConfig();
                return true;
            }
            ry += 28;
            if (inBox(mx, my, rightEdge - 66, ry + 3, 28, 18)) {
                float prevScale = m.scale;
                m.scale = HudLayoutEngine.clampScale(m.scale - 0.1f);
                if (m.scale != prevScale) client.saveConfig();
                return true;
            }
            if (inBox(mx, my, rightEdge - 34, ry + 3, 28, 18)) {
                float prevScale = m.scale;
                m.scale = HudLayoutEngine.clampScale(m.scale + 0.1f);
                if (m.scale != prevScale) client.saveConfig();
                return true;
            }
            ry += 28;
        }
        for (ModuleSetting s : m.settings()) {
            switch (s.kind) {
                case TOGGLE -> {
                    if (inBox(mx, my, rightEdge - 34, ry + 3, 32, 18)) {
                        s.setBool(!s.asBool());
                        client.saveConfig();
                        return true;
                    }
                }
                case CHOICE -> {
                    if (inBox(mx, my, rightEdge - 88, ry + 3, 82, 18)) {
                        s.cycleChoice();
                        client.saveConfig();
                        return true;
                    }
                }
                case SLIDER -> {
                    double fine = CarbonUi.shiftDown() ? 0.25 : 1.0;
                    if (inBox(mx, my, rightEdge - 66, ry + 3, 28, 18)) {
                        double prevVal = s.asDouble();
                        s.setDouble(prevVal - s.step * fine);
                        if (s.asDouble() != prevVal) client.saveConfig();
                        return true;
                    }
                    if (inBox(mx, my, rightEdge - 34, ry + 3, 28, 18)) {
                        double prevVal = s.asDouble();
                        s.setDouble(prevVal + s.step * fine);
                        if (s.asDouble() != prevVal) client.saveConfig();
                        return true;
                    }
                    // Click anywhere else on the row to jump straight to that value.
                    if (inBox(mx, my, x + 10, ry, w - 24, 24)) {
                        double pct = Math.max(0.0, Math.min(1.0, (mx - (rightEdge - 144)) / 40.0));
                        double prevJump = s.asDouble();
                        s.setDouble(s.min + pct * (s.max - s.min));
                        if (s.asDouble() != prevJump) client.saveConfig();
                        return true;
                    }
                }
                default -> {}
            }
            ry += 28;
        }

        // Accent swatch row (last row of the drawer)
        {
            int swStepA = 14;
            int swStartA = rightEdge - ACCENT_SWATCHES.length * swStepA;
            for (int i = 0; i < ACCENT_SWATCHES.length; i++) {
                int sx = swStartA + i * swStepA;
                if (inBox(mx, my, sx - 2, ry + 4, 14, 16)) {
                    ShifterClient.get().config().accentHex = ACCENT_SWATCHES[i];
                    client.saveConfig();
                    return true;
                }
            }
            if (inBox(mx, my, x + 10, ry, w - 24, 24)) return true;
        }
        return false;
    }

    @Override
    public boolean mouseScrolled(double mouseX, double mouseY, double scrollX, double scrollY) {
        this.lastMouseX = mouseX;
        this.lastMouseY = mouseY;
        int mh = modalH();
        if (editingModule != null) {
            int bodyH = Math.max(40, (mh - FOOTER_H - 18) - 64);
            int rowCount = 2 + (editingModule.hasHudWidget ? 2 : 0) + editingModule.settings().size();
            int maxDrawerScroll = Math.max(0, (rowCount * 28 + 8) - bodyH);
            drawerScrollOffset = Math.max(0, Math.min(maxDrawerScroll, drawerScrollOffset - (int) (scrollY * 22)));
            return true;
        }
        ShifterConfig cfg = ShifterClient.get().config();
        String query = this.searchBox != null ? this.searchBox.getValue() : "";
        int count = cfg.registry.filter(selectedCategory, query).size();
        int maxScroll = computeMaxScroll(count, 56, 8, mh - HEADER_H - FOOTER_H - 10);
        scrollOffset = Math.max(0, Math.min(maxScroll, scrollOffset - (int) (scrollY * 26)));
        return true;
    }

    @Override
    public void onClose() {
        openFlag = false;
        ShifterClient.get().saveConfig();
        super.onClose();
    }

    @Override
    public boolean isPauseScreen() {
        return false;
    }

    private void renderCatButton(GuiGraphicsExtractor g, int x, int y, int w, int h, String label, String countText, boolean active, int mx, int my, int accent) {
        boolean hov = inBox(mx, my, x, y, w, h);
        int bg = active
            ? CarbonTheme.withAlpha(accent, 0.16f)
            : (hov ? CarbonTheme.BG_CARD_HOVER : 0x00000000);
        int txt = active ? accent : (hov ? CarbonTheme.TEXT_PRIMARY : CarbonTheme.TEXT_MUTED);
        if ((bg >>> 24) != 0) CarbonDraw.roundedRect(g, x, y, w, h, bg);
        if (active) g.fill(x, y + 4, x + 2, y + h - 4, accent);
        g.text(this.font, label, x + 8, y + (h - this.font.lineHeight) / 2 + 1, txt, false);
        int cw = this.font.width(countText);
        if (x + w - cw - 6 > x + 8 + this.font.width(label) + 4) {
            g.text(this.font, countText, x + w - cw - 6, y + (h - this.font.lineHeight) / 2 + 1, active ? accent : CarbonTheme.TEXT_SUBTLE, false);
        }
    }

    private static boolean inBox(double mx, double my, int x, int y, int w, int h) {
        return mx >= x && mx <= x + w && my >= y && my <= y + h;
    }

    private void renderOngletsBar(GuiGraphicsExtractor g, int mainX, int top, int mainW, int mouseX, int mouseY, int accent) {
        g.fill(mainX, top, mainX + mainW, top + ONGLET_H, CarbonTheme.BG_SHELL);
        g.fill(mainX, top + ONGLET_H - 1, mainX + mainW, top + ONGLET_H, 0x26FFFFFF);
        int tabW = Math.min(110, (mainW - 16) / ONGLET_LABELS.length);
        for (int i = 0; i < ONGLET_LABELS.length; i++) {
            int tx = mainX + 8 + i * (tabW + 4);
            int ty = top + 3;
            int th = ONGLET_H - 3;
            boolean isActive = (i == activeOnglet && editingModule == null);
            boolean hov = inBox(mouseX, mouseY, tx, ty, tabW, th);
            int fill = isActive ? CarbonTheme.BG_VOID : (hov ? 0x1AFFFFFF : 0x00000000);
            if (fill != 0) g.fill(tx, ty, tx + tabW, ty + th, fill);
            if (isActive) {
                g.fill(tx, ty, tx + tabW, ty + 2, accent);
                g.fill(tx, ty, tx + 1, ty + th, 0x22FFFFFF);
                g.fill(tx + tabW - 1, ty, tx + tabW, ty + th, 0x22FFFFFF);
            }
            String lbl = ONGLET_LABELS[i];
            int lw = this.font.width(lbl);
            g.text(this.font, lbl, tx + (tabW - lw) / 2, ty + (th - this.font.lineHeight) / 2 + 1, isActive ? CarbonTheme.TEXT_PRIMARY : (hov ? CarbonTheme.TEXT_PRIMARY : CarbonTheme.TEXT_MUTED), isActive);
        }
    }

    private void renderProfilesOnglet(GuiGraphicsExtractor g, int mainX, int paneTop, int mainW, int paneH, int mouseX, int mouseY, ShifterConfig cfg, int accent) {
        g.text(this.font, "PROFILE PRESETS", mainX + 14, paneTop + 12, CarbonTheme.TEXT_PRIMARY, true);
        g.text(this.font, "One-click module bundles tuned for your playstyle", mainX + 14, paneTop + 24, CarbonTheme.TEXT_SUBTLE, false);
        List<String> presets = new ArrayList<>(ProfilePresets.presetNames());
        int padX = 14;
        int gap = 10;
        int cardW = (mainW - padX * 2 - gap) / 2;
        int cardH = 52;
        int startY = paneTop + 42;
        for (int i = 0; i < presets.size(); i++) {
            String preset = presets.get(i);
            int cx = mainX + padX + (i % 2) * (cardW + gap);
            int cy = startY + (i / 2) * (cardH + gap);
            boolean isCur = preset.equalsIgnoreCase(cfg.activeProfile);
            boolean hov = inBox(mouseX, mouseY, cx, cy, cardW, cardH);
            int border = isCur ? accent : (hov ? 0x44FFFFFF : CarbonTheme.BORDER_SUBTLE);
            CarbonDraw.panel(g, cx, cy, cardW, cardH, isCur ? CarbonTheme.BG_CARD : CarbonTheme.BG_SHELL, border, true);
            g.text(this.font, preset.toUpperCase(Locale.ROOT), cx + 10, cy + 10, isCur ? accent : CarbonTheme.TEXT_PRIMARY, false);
            java.util.Set<String> mods = ProfilePresets.getPresetModules(preset);
            int cnt = mods != null ? mods.size() : 0;
            g.text(this.font, cnt + " active modules", cx + 10, cy + 26, CarbonTheme.TEXT_MUTED, false);
            CarbonDraw.button(g, this.font, cx + cardW - 62, cy + 16, 52, 20, isCur ? "ACTIVE" : "APPLY", isCur, hov, accent);
        }
    }

    private boolean handleProfilesOngletClick(double mx, double my, int mainX, int paneTop, int mainW, ShifterClient client, ShifterConfig cfg) {
        List<String> presets = new ArrayList<>(ProfilePresets.presetNames());
        int padX = 14;
        int gap = 10;
        int cardW = (mainW - padX * 2 - gap) / 2;
        int cardH = 52;
        int startY = paneTop + 42;
        for (int i = 0; i < presets.size(); i++) {
            int cx = mainX + padX + (i % 2) * (cardW + gap);
            int cy = startY + (i / 2) * (cardH + gap);
            if (inBox(mx, my, cx, cy, cardW, cardH)) {
                String preset = presets.get(i);
                cfg.activeProfile = preset;
                cfg.registry.applyPreset(preset);
                client.saveConfig();
                return true;
            }
        }
        return false;
    }

    private void renderGlobalSettingsOnglet(GuiGraphicsExtractor g, int mainX, int paneTop, int mainW, int paneH, int mouseX, int mouseY, ShifterConfig cfg, int accent) {
        g.text(this.font, "GLOBAL SHIFTER SETTINGS", mainX + 14, paneTop + 12, CarbonTheme.TEXT_PRIMARY, true);
        int x = mainX + 14;
        int w = mainW - 28;
        int y = paneTop + 32;
        drawGlobalToggleRow(g, x, y, w, "Master HUD Overlay", cfg.enabled, mouseX, mouseY, accent); y += 30;
        drawGlobalToggleRow(g, x, y, w, "Hide HUD in F3 Debug Screen", cfg.hideInF3, mouseX, mouseY, accent); y += 30;
        drawGlobalToggleRow(g, x, y, w, "Show Widget Borders", cfg.showBorder, mouseX, mouseY, accent); y += 30;
        drawGlobalToggleRow(g, x, y, w, "HUD Editor Snap Grid", cfg.snapGrid, mouseX, mouseY, accent); y += 30;

        // Background opacity row
        drawSettingRowBg(g, x, y, w, 24);
        g.text(this.font, "HUD Background Opacity (" + Math.round(cfg.bgOpacity * 100.0f) + "%)", x + 8, y + 8, CarbonTheme.TEXT_PRIMARY, true);
        CarbonDraw.button(g, this.font, x + w - 68, y + 3, 28, 18, "-", false, inBox(mouseX, mouseY, x + w - 68, y + 3, 28, 18), accent);
        CarbonDraw.button(g, this.font, x + w - 34, y + 3, 28, 18, "+", false, inBox(mouseX, mouseY, x + w - 34, y + 3, 28, 18), accent);
        y += 32;

        // Reset all layouts
        CarbonDraw.button(g, this.font, x, y, 136, 22, "RESET ALL LAYOUTS", false, inBox(mouseX, mouseY, x, y, 136, 22), accent);
    }

    private void drawGlobalToggleRow(GuiGraphicsExtractor g, int x, int y, int w, String label, boolean on, int mouseX, int mouseY, int accent) {
        drawSettingRowBg(g, x, y, w, 24);
        g.text(this.font, label, x + 8, y + 8, CarbonTheme.TEXT_PRIMARY, true);
        CarbonDraw.toggle(g, x + w - 38, y + 5, on, accent);
    }

    private boolean handleGlobalSettingsOngletClick(double mx, double my, int mainX, int paneTop, int mainW, ShifterClient client, ShifterConfig cfg) {
        int x = mainX + 14;
        int w = mainW - 28;
        int y = paneTop + 32;
        if (inBox(mx, my, x, y, w, 24)) { cfg.enabled = !cfg.enabled; client.saveConfig(); return true; } y += 30;
        if (inBox(mx, my, x, y, w, 24)) { cfg.hideInF3 = !cfg.hideInF3; client.saveConfig(); return true; } y += 30;
        if (inBox(mx, my, x, y, w, 24)) { cfg.showBorder = !cfg.showBorder; client.saveConfig(); return true; } y += 30;
        if (inBox(mx, my, x, y, w, 24)) { cfg.snapGrid = !cfg.snapGrid; client.saveConfig(); return true; } y += 30;
        if (inBox(mx, my, x + w - 68, y + 3, 28, 18)) {
            cfg.bgOpacity = Math.max(0.15f, Math.round((cfg.bgOpacity - 0.05f) * 100.0f) / 100.0f);
            client.saveConfig();
            return true;
        }
        if (inBox(mx, my, x + w - 34, y + 3, 28, 18)) {
            cfg.bgOpacity = Math.min(1.0f, Math.round((cfg.bgOpacity + 0.05f) * 100.0f) / 100.0f);
            client.saveConfig();
            return true;
        }
        y += 32;
        if (inBox(mx, my, x, y, 136, 22)) {
            cfg.registry.resetAllLayouts();
            client.saveConfig();
            return true;
        }
        return false;
    }
}
