package com.astrenclient.shifter.render;

import com.astrenclient.shifter.ShifterClient;
import com.astrenclient.shifter.core.*;
import net.minecraft.client.gui.GuiGraphicsExtractor;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.client.input.KeyEvent;
import net.minecraft.client.input.MouseButtonEvent;
import net.minecraft.network.chat.Component;
import com.mojang.blaze3d.platform.InputConstants;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Carbon Studio Live Drag & Drop HUD Editor (Minecraft 26.4).
 * Features:
 * - Subtle 24px snap grid + center crosshair alignment guide
 * - Magnetic accent alignment guides (center X/Y + sibling edges)
 * - 4-corner selection handles + floating widget name tag on hover/select
 * - Scroll wheel scaling (0.5x–2.5x), Arrow-key 1px nudging, Right-click settings
 */
public final class HudEditorScreen extends Screen {
    private static volatile boolean openFlag = false;

    private final Screen parent;
    private ShifterModule dragging = null;
    private ShifterModule resizing = null;
    private double resizeStartX = 0;
    private double resizeStartY = 0;
    private float resizeStartScale = 1.0f;
    private ShifterModule selected = null;
    private int dragOffsetX = 0;
    private int dragOffsetY = 0;
    private int activeGuideX = -1;
    private int activeGuideY = -1;
    private double lastMouseX = -1;
    private double lastMouseY = -1;

    // --- Temporary scale readout after a wheel resize ---
    private ShifterModule scaleBadgeModule = null;
    private long scaleBadgeNanos = 0L;

    // --- Simple Ctrl+Z undo stack (fixed capacity, no allocation while idle) ---
    private static final int UNDO_MAX = 64;
    private final ShifterModule[] undoModule = new ShifterModule[UNDO_MAX];
    private final double[] undoX = new double[UNDO_MAX];
    private final double[] undoY = new double[UNDO_MAX];
    private final float[] undoScale = new float[UNDO_MAX];
    private final int[] undoBatch = new int[UNDO_MAX];
    private int undoSize = 0;
    private int nextBatchId = 1;

    public static boolean isOpen() {
        return openFlag;
    }

    /**
     * Re-derives the static open flag from the screen that is actually showing.
     * onClose() clears the flag, but if another screen replaces this one (server
     * switch, crash screen, another mod) onClose() never runs and the flag stays
     * stuck: the HUD would stay hidden (('HUD editor', 'HudEditorScreen')) or Right-Shift would stop opening the
     * menu for the rest of the session. HudOverlayRenderer.render() calls this once
     * per frame, so the flag always self-corrects on the next frame.
     *
     * @param current the live Minecraft.screen, typed as Object so this helper
     *                depends on no screen class at all
     */
    public static void syncOpenFromScreen(Object current) {
        openFlag = current instanceof HudEditorScreen;
    }

    public HudEditorScreen(Screen parent) {
        super(Component.literal("AstrenShifter HUD Editor"));
        this.parent = parent;
    }

    @Override
    protected void init() {
        openFlag = true;
        // Resolution change: rewrite any stored position that would clamp out of
        // bounds, so a widget can never render (or stay) outside the screen.
        for (ShifterModule m : ShifterClient.get().config().registry.hudModules()) {
            HudRect r = HudLayoutEngine.resolveRect(m.x, m.y, HudOverlayRenderer.baseWidthFor(m), m.defaultHeight, m.scale, this.width, this.height);
            double nx = HudLayoutEngine.toNormalized(r.x, this.width);
            double ny = HudLayoutEngine.toNormalized(r.y, this.height);
            if (nx != m.x) m.x = nx;
            if (ny != m.y) m.y = ny;
        }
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

        g.fill(0, 0, this.width, this.height, 0x7007080B);
        ShifterClient client = ShifterClient.get();
        ShifterConfig cfg = client.config();
        int accent = cfg.accentArgb();

        // Subtle snap grid overlay
        if (cfg.snapGrid) {
            int step = 24;
            for (int gx = step; gx < this.width; gx += step) {
                g.fill(gx, 0, gx + 1, this.height, 0x10FFFFFF);
            }
            for (int gy = step; gy < this.height; gy += step) {
                g.fill(0, gy, this.width, gy + 1, 0x10FFFFFF);
            }
        }

        // Subtle center crosshair reference marker
        int cx = this.width / 2;
        int cy = this.height / 2;
        g.fill(cx - 8, cy, cx + 9, cy + 1, 0x33FFFFFF);
        g.fill(cx, cy - 8, cx + 1, cy + 9, 0x33FFFFFF);

        // Magnetic alignment guides
        if (activeGuideX >= 0) g.fill(activeGuideX, 0, activeGuideX + 1, this.height, accent);
        if (activeGuideY >= 0) g.fill(0, activeGuideY, this.width, activeGuideY + 1, accent);

        for (ShifterModule m : cfg.registry.hudModules()) {
            if (!m.enabled) continue;
            int baseW = HudOverlayRenderer.baseWidthFor(m);
            HudRect rect = HudLayoutEngine.resolveRect(m.x, m.y, baseW, m.defaultHeight, m.scale, this.width, this.height);
            int wBg = m.showBackground ? cfg.hudBackgroundArgb() : 0x00000000;
            HudOverlayRenderer.renderWidget(g, this.font, this.minecraft, client, m, rect, wBg, CarbonTheme.BORDER_SUBTLE, accent, cfg.showBorder && m.showBackground, true);

            boolean isActive = (m == dragging) || (m == selected);
            boolean isHovered = rect.contains(mouseX, mouseY);
            int frameCol = isActive ? accent : (isHovered ? CarbonTheme.withAlpha(accent, 0.7f) : 0x26FFFFFF);
            g.fill(rect.x, rect.y, rect.right(), rect.y + 1, frameCol);
            g.fill(rect.x, rect.bottom() - 1, rect.right(), rect.bottom(), frameCol);
            g.fill(rect.x, rect.y, rect.x + 1, rect.bottom(), frameCol);
            g.fill(rect.right() - 1, rect.y, rect.right(), rect.bottom(), frameCol);

            if (isActive || isHovered) {
                // 3x3 accent corner handles + 7x7 draggable bottom-right resize grip
                if (isActive) {
                    g.fill(rect.x - 1, rect.y - 1, rect.x + 2, rect.y + 2, accent);
                    g.fill(rect.right() - 2, rect.y - 1, rect.right() + 1, rect.y + 2, accent);
                    g.fill(rect.x - 1, rect.bottom() - 2, rect.x + 2, rect.bottom() + 1, accent);
                }
                int gx = rect.right() - 3;
                int gy = rect.bottom() - 3;
                boolean gripHov = inBox(mouseX, mouseY, rect.right() - 8, rect.bottom() - 8, 14, 14) || resizing == m;
                g.fill(gx - 1, gy - 1, gx + 7, gy + 7, CarbonTheme.BG_SHELL);
                g.fill(gx, gy, gx + 6, gy + 6, gripHov ? 0xFFFFFFFF : accent);
                g.fill(gx + 2, gy + 2, gx + 4, gy + 4, CarbonTheme.BG_SHELL);
            }

            if (isActive || isHovered) {
                int tagY = rect.y >= 16 ? (rect.y - 14) : (rect.bottom() + 3);
                String tagText = (m == dragging)
                    ? String.format(Locale.ROOT, "%s  (%d, %d)  %d%%", m.name, rect.x, rect.y, Math.round(m.scale * 100.0f))
                    : (isActive ? String.format(Locale.ROOT, "%s  %d%%", m.name, Math.round(m.scale * 100.0f)) : m.name);
                CarbonDraw.badge(g, this.font, rect.x, tagY, tagText, CarbonTheme.BG_SHELL, accent);
            }
        }

        // Temporary scale readout after a wheel resize (fades after 1.5s)
        if (scaleBadgeModule != null) {
            long age = System.nanoTime() - scaleBadgeNanos;
            if (age > 1_500_000_000L) {
                scaleBadgeModule = null;
            } else {
                int badgeBaseW = HudOverlayRenderer.baseWidthFor(scaleBadgeModule);
                HudRect br = HudLayoutEngine.resolveRect(scaleBadgeModule.x, scaleBadgeModule.y, badgeBaseW, scaleBadgeModule.defaultHeight, scaleBadgeModule.scale, this.width, this.height);
                String pctTxt = Math.round(scaleBadgeModule.scale * 100.0f) + "%";
                int pw = this.font.width(pctTxt) + 14;
                int px2 = Math.max(4, Math.min(this.width - pw - 4, br.x + br.width + 6));
                int py2 = Math.max(4, Math.min(this.height - 22, br.y - 4));
                CarbonDraw.badge(g, this.font, px2, py2, pctTxt, CarbonTheme.BG_SHELL, accent);
            }
        }

        // Top telemetry pill
        String info;
        if (selected != null) {
            int baseW = HudOverlayRenderer.baseWidthFor(selected);
            HudRect sr = HudLayoutEngine.resolveRect(selected.x, selected.y, baseW, selected.defaultHeight, selected.scale, this.width, this.height);
            info = String.format(Locale.ROOT, "%s  •  X:%d Y:%d  •  %.1fx  (Arrows: nudge • Scroll: scale • Ctrl+Z: undo • L: tidy • RMB: settings)", selected.name, sr.x, sr.y, selected.scale);
        } else {
            info = "HUD EDITOR  •  Drag widgets to position  •  Scroll to scale  •  Right-Click for settings";
        }
        int iw = Math.min(this.width - 20, this.font.width(info) + 18);
        CarbonDraw.dropShadow(g, (this.width - iw) / 2, 10, iw, 20);
        CarbonDraw.hudPill(g, this.font, (this.width - iw) / 2, 10, iw, 20, this.font.plainSubstrByWidth(info, iw - 12), CarbonTheme.BG_SHELL, CarbonTheme.withAlpha(accent, 0.5f), accent, true);

        // Bottom floating Carbon toolbar
        int barW = 354;
        int barH = 34;
        int bx = (this.width - barW) / 2;
        int by = this.height - barH - 14;
        if (selected != null) {
            int sBarW = 244;
            int sBarH = 26;
            int sbx = (this.width - sBarW) / 2;
            int sby = by - sBarH - 6;
            CarbonDraw.dropShadow(g, sbx, sby, sBarW, sBarH);
            CarbonDraw.panel(g, sbx, sby, sBarW, sBarH, CarbonTheme.BG_SHELL, CarbonTheme.withAlpha(accent, 0.55f), true);
            String szLbl = "SIZE " + Math.round(selected.scale * 100.0f) + "%";
            CarbonDraw.hudPill(g, this.font, sbx + 6, sby + 4, 86, 18, szLbl, CarbonTheme.BG_CARD, CarbonTheme.BORDER_SUBTLE, accent, false);
            CarbonDraw.button(g, this.font, sbx + 98, sby + 4, 34, 18, "-", false, inBox(mouseX, mouseY, sbx + 98, sby + 4, 34, 18), accent);
            CarbonDraw.button(g, this.font, sbx + 136, sby + 4, 64, 18, "100%", false, inBox(mouseX, mouseY, sbx + 136, sby + 4, 64, 18), accent);
            CarbonDraw.button(g, this.font, sbx + 204, sby + 4, 34, 18, "+", false, inBox(mouseX, mouseY, sbx + 204, sby + 4, 34, 18), accent);
        }
        CarbonDraw.dropShadow(g, bx, by, barW, barH);
        CarbonDraw.panel(g, bx, by, barW, barH, CarbonTheme.BG_SHELL, CarbonTheme.BORDER_SUBTLE, true);
        CarbonDraw.button(g, this.font, bx + 8, by + 6, 78, 22, cfg.snapGrid ? "GRID: ON" : "GRID: OFF", false, inBox(mouseX, mouseY, bx + 8, by + 6, 78, 22), accent);
        CarbonDraw.button(g, this.font, bx + 92, by + 6, 82, 22, "RESET ALL", false, inBox(mouseX, mouseY, bx + 92, by + 6, 82, 22), accent);
        CarbonDraw.button(g, this.font, bx + 180, by + 6, 78, 22, "MENU", false, inBox(mouseX, mouseY, bx + 180, by + 6, 78, 22), accent);
        CarbonDraw.button(g, this.font, bx + 264, by + 6, 82, 22, "DONE", true, inBox(mouseX, mouseY, bx + 264, by + 6, 82, 22), accent);

        super.extractRenderState(g);
    }

    @Override
    public boolean keyPressed(KeyEvent event) {
        int keyCode = event.key();
        if (keyCode == InputConstants.KEY_Z && CarbonUi.ctrlDown()) {
            if (undo()) return true;
        }
        if (selected != null) {
            int dx = 0, dy = 0;
            if (keyCode == InputConstants.KEY_LEFT) dx = -1;
            else if (keyCode == InputConstants.KEY_RIGHT) dx = 1;
            else if (keyCode == InputConstants.KEY_UP) dy = -1;
            else if (keyCode == InputConstants.KEY_DOWN) dy = 1;
            else if (keyCode == InputConstants.KEY_EQUALS) {
                pushUndo(selected);
                selected.scale = HudLayoutEngine.clampScale(Math.round((selected.scale + 0.10f) * 20.0f) / 20.0f);
                scaleBadgeModule = selected; scaleBadgeNanos = System.nanoTime();
                ShifterClient.get().saveConfig();
                return true;
            } else if (keyCode == InputConstants.KEY_MINUS) {
                pushUndo(selected);
                selected.scale = HudLayoutEngine.clampScale(Math.round((selected.scale - 0.10f) * 20.0f) / 20.0f);
                scaleBadgeModule = selected; scaleBadgeNanos = System.nanoTime();
                ShifterClient.get().saveConfig();
                return true;
            } else if (keyCode == InputConstants.KEY_L) {
                ShifterConfig cfg = ShifterClient.get().config();
                pushUndoAll(cfg);
                List<ShifterModule> enabledHud = new ArrayList<>();
                List<HudRect> rects = new ArrayList<>();
                for (ShifterModule hm : cfg.registry.all()) {
                    if (hm.enabled && hm.hasHudOverlay) {
                        enabledHud.add(hm);
                        rects.add(HudLayoutEngine.resolveRect(hm.x, hm.y, HudOverlayRenderer.baseWidthFor(hm), hm.defaultHeight, hm.scale, this.width, this.height));
                    }
                }
                List<HudRect> tidied = HudLayoutEngine.resolveOverlaps(rects, this.width, this.height, 4);
                for (int i = 0; i < Math.min(enabledHud.size(), tidied.size()); i++) {
                    ShifterModule hm = enabledHud.get(i);
                    HudRect tr = tidied.get(i);
                    hm.x = HudLayoutEngine.toNormalized(tr.x, this.width);
                    hm.y = HudLayoutEngine.toNormalized(tr.y, this.height);
                }
                ShifterClient.get().saveConfig();
                return true;
            } else if (keyCode == InputConstants.KEY_R) {
                pushUndo(selected);
                selected.scale = 1.0f;
                scaleBadgeModule = selected; scaleBadgeNanos = System.nanoTime();
                ShifterClient.get().saveConfig();
                return true;
            } else if (keyCode == InputConstants.KEY_DELETE || keyCode == InputConstants.KEY_BACKSPACE) {
                selected.enabled = false;
                selected = null;
                ShifterClient.get().saveConfig();
                return true;
            }
            if (dx != 0 || dy != 0) {
                pushUndo(selected);
                int baseW = HudOverlayRenderer.baseWidthFor(selected);
                HudRect r = HudLayoutEngine.resolveRect(selected.x, selected.y, baseW, selected.defaultHeight, selected.scale, this.width, this.height);
                selected.x = HudLayoutEngine.toNormalized(Math.max(0, Math.min(this.width - r.width, r.x + dx)), this.width);
                selected.y = HudLayoutEngine.toNormalized(Math.max(0, Math.min(this.height - r.height, r.y + dy)), this.height);
                ShifterClient.get().saveConfig();
                return true;
            }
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

        ShifterClient client = ShifterClient.get();
        ShifterConfig cfg = client.config();
        int barW = 354;
        int barH = 34;
        int bx = (this.width - barW) / 2;
        int by = this.height - barH - 14;

        if (inBox(mouseX, mouseY, bx + 8, by + 6, 78, 22)) {
            cfg.snapGrid = !cfg.snapGrid;
            client.saveConfig();
            return true;
        }
        if (inBox(mouseX, mouseY, bx + 92, by + 6, 82, 22)) {
            pushUndoAll(cfg);
            cfg.registry.resetAllLayouts();
            client.saveConfig();
            return true;
        }
        if (inBox(mouseX, mouseY, bx + 180, by + 6, 78, 22)) {
            openFlag = false;
            client.saveConfig();
            if (this.minecraft != null) this.minecraft.setScreenAndShow(new ShifterMenuScreen());
            return true;
        }
        if (inBox(mouseX, mouseY, bx + 264, by + 6, 82, 22)) {
            openFlag = false;
            client.saveConfig();
            if (this.minecraft != null) this.minecraft.setScreenAndShow(null);
            return true;
        }

        if (selected != null) {
            int sBarW = 244;
            int sBarH = 26;
            int sbx = (this.width - sBarW) / 2;
            int sby = by - sBarH - 6;
            if (inBox(mouseX, mouseY, sbx + 98, sby + 4, 34, 18)) {
                pushUndo(selected);
                selected.scale = HudLayoutEngine.clampScale(Math.round((selected.scale - 0.10f) * 20.0f) / 20.0f);
                scaleBadgeModule = selected; scaleBadgeNanos = System.nanoTime();
                client.saveConfig();
                return true;
            }
            if (inBox(mouseX, mouseY, sbx + 136, sby + 4, 64, 18)) {
                pushUndo(selected);
                selected.scale = 1.0f;
                scaleBadgeModule = selected; scaleBadgeNanos = System.nanoTime();
                client.saveConfig();
                return true;
            }
            if (inBox(mouseX, mouseY, sbx + 204, sby + 4, 34, 18)) {
                pushUndo(selected);
                selected.scale = HudLayoutEngine.clampScale(Math.round((selected.scale + 0.10f) * 20.0f) / 20.0f);
                scaleBadgeModule = selected; scaleBadgeNanos = System.nanoTime();
                client.saveConfig();
                return true;
            }
        }

        // Check bottom-right corner resize grip first (generous 14x14 hit-box)
        for (ShifterModule m : cfg.registry.hudModules()) {
            if (!m.enabled) continue;
            int baseW = HudOverlayRenderer.baseWidthFor(m);
            HudRect rect = HudLayoutEngine.resolveRect(m.x, m.y, baseW, m.defaultHeight, m.scale, this.width, this.height);
            if (inBox(mouseX, mouseY, rect.right() - 8, rect.bottom() - 8, 14, 14)) {
                selected = m;
                pushUndo(m);
                resizing = m;
                resizeStartX = mouseX;
                resizeStartY = mouseY;
                resizeStartScale = m.scale;
                scaleBadgeModule = m;
                scaleBadgeNanos = System.nanoTime();
                return true;
            }
        }

        for (ShifterModule m : cfg.registry.hudModules()) {
            if (!m.enabled) continue;
            int baseW = HudOverlayRenderer.baseWidthFor(m);
            HudRect rect = HudLayoutEngine.resolveRect(m.x, m.y, baseW, m.defaultHeight, m.scale, this.width, this.height);
            if (rect.contains(mouseX, mouseY)) {
                selected = m;
                if (button == InputConstants.MOUSE_BUTTON_RIGHT && this.minecraft != null) {
                    openFlag = false;
                    this.minecraft.setScreenAndShow(new ShifterMenuScreen(m));
                    return true;
                }
                pushUndo(m);
                dragging = m;
                dragOffsetX = (int) mouseX - rect.x;
                dragOffsetY = (int) mouseY - rect.y;
                return true;
            }
        }
        selected = null;
        return super.mouseClicked(event, doubleClick);
    }

    @Override
    public boolean mouseDragged(MouseButtonEvent event, double dx, double dy) {
        double mouseX = event.x();
        double mouseY = event.y();
        this.lastMouseX = mouseX;
        this.lastMouseY = mouseY;

        if (resizing != null) {
            double delta = ((mouseX - resizeStartX) + (mouseY - resizeStartY)) * 0.5;
            float raw = resizeStartScale + (float) (delta / 80.0);
            resizing.scale = HudLayoutEngine.clampScale(Math.round(raw * 20.0f) / 20.0f);
            scaleBadgeModule = resizing;
            scaleBadgeNanos = System.nanoTime();
            return true;
        }
        if (dragging != null) {
            ShifterConfig cfg = ShifterClient.get().config();
            int dragBaseW = HudOverlayRenderer.baseWidthFor(dragging);
            HudRect cur = HudLayoutEngine.resolveRect(dragging.x, dragging.y, dragBaseW, dragging.defaultHeight, dragging.scale, this.width, this.height);
            List<HudRect> others = new ArrayList<>();
            for (ShifterModule m : cfg.registry.hudModules()) {
                if (!m.enabled || m == dragging) continue;
                others.add(HudLayoutEngine.resolveRect(m.x, m.y, HudOverlayRenderer.baseWidthFor(m), m.defaultHeight, m.scale, this.width, this.height));
            }
            HudLayoutEngine.SnapResult snap = HudLayoutEngine.snapDragPosition(
                (int) mouseX - dragOffsetX,
                (int) mouseY - dragOffsetY,
                cur.width, cur.height,
                this.width, this.height,
                cfg.snapGrid, cfg.gridSize,
                others
            );
            dragging.x = HudLayoutEngine.toNormalized(snap.x, this.width);
            dragging.y = HudLayoutEngine.toNormalized(snap.y, this.height);
            activeGuideX = snap.guideX;
            activeGuideY = snap.guideY;
            return true;
        }
        return super.mouseDragged(event, dx, dy);
    }

    @Override
    public boolean mouseReleased(MouseButtonEvent event) {
        this.lastMouseX = event.x();
        this.lastMouseY = event.y();
        if (resizing != null) {
            resizing = null;
            ShifterClient.get().saveConfig();
            return true;
        }
        if (dragging != null) {
            dragging = null;
            activeGuideX = -1;
            activeGuideY = -1;
            ShifterClient.get().saveConfig();
            return true;
        }
        return super.mouseReleased(event);
    }

    @Override
    public boolean mouseScrolled(double mouseX, double mouseY, double scrollX, double scrollY) {
        this.lastMouseX = mouseX;
        this.lastMouseY = mouseY;
        ShifterClient client = ShifterClient.get();
        ShifterConfig cfg = client.config();
        for (ShifterModule m : cfg.registry.hudModules()) {
            if (!m.enabled) continue;
            int baseW = HudOverlayRenderer.baseWidthFor(m);
            HudRect rect = HudLayoutEngine.resolveRect(m.x, m.y, baseW, m.defaultHeight, m.scale, this.width, this.height);
            if (rect.contains(mouseX, mouseY)) {
                selected = m;
                pushUndo(m);
                scaleBadgeModule = m;
                scaleBadgeNanos = System.nanoTime();
                float prevScale = m.scale;
                m.scale = HudLayoutEngine.clampScale(m.scale + (scrollY > 0 ? 0.1f : -0.1f));
                // A smooth wheel fires dozens of events per second: skip the atomic
                // write when the clamp already pinned the value (0.5x / 2.5x) so
                // scrolling never rewrites identical JSON to disk.
                if (m.scale != prevScale) client.saveConfig();
                return true;
            }
        }
        return super.mouseScrolled(mouseX, mouseY, scrollX, scrollY);
    }

    @Override
    public void onClose() {
        openFlag = false;
        ShifterClient.get().saveConfig();
        if (this.minecraft != null) this.minecraft.setScreenAndShow(parent);
    }

    @Override
    public boolean isPauseScreen() {
        return false;
    }

    /** Pushes the current layout of one widget onto the undo stack. */
    private void pushUndo(ShifterModule m) {
        pushUndoWithBatch(m, nextBatchId++);
    }

    private void pushUndoWithBatch(ShifterModule m, int batchId) {
        if (m == null) return;
        if (undoSize == UNDO_MAX) {
            System.arraycopy(undoModule, 1, undoModule, 0, UNDO_MAX - 1);
            System.arraycopy(undoX, 1, undoX, 0, UNDO_MAX - 1);
            System.arraycopy(undoY, 1, undoY, 0, UNDO_MAX - 1);
            System.arraycopy(undoScale, 1, undoScale, 0, UNDO_MAX - 1);
            System.arraycopy(undoBatch, 1, undoBatch, 0, UNDO_MAX - 1);
            undoSize = UNDO_MAX - 1;
        }
        undoModule[undoSize] = m;
        undoX[undoSize] = m.x;
        undoY[undoSize] = m.y;
        undoScale[undoSize] = m.scale;
        undoBatch[undoSize] = batchId;
        undoSize++;
    }

    /** Snapshots every widget in a single atomic batch so RESET ALL undoes in one Ctrl+Z. */
    private void pushUndoAll(ShifterConfig cfg) {
        int batchId = nextBatchId++;
        for (ShifterModule m : cfg.registry.hudModules()) {
            pushUndoWithBatch(m, batchId);
        }
    }

    /** Restores the most recent snapshot or batch (Ctrl+Z). */
    private boolean undo() {
        if (undoSize <= 0) return false;
        int targetBatch = undoBatch[undoSize - 1];
        boolean restored = false;
        while (undoSize > 0 && undoBatch[undoSize - 1] == targetBatch) {
            undoSize--;
            ShifterModule m = undoModule[undoSize];
            if (m != null) {
                m.x = undoX[undoSize];
                m.y = undoY[undoSize];
                m.scale = undoScale[undoSize];
                restored = true;
            }
        }
        if (restored) ShifterClient.get().saveConfig();
        return restored;
    }

    private static boolean inBox(double mx, double my, int x, int y, int w, int h) {
        return mx >= x && mx <= x + w && my >= y && my <= y + h;
    }
}
