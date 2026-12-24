package com.astrenclient.shifter.render;

import com.astrenclient.shifter.ShifterClient;
import com.astrenclient.shifter.core.*;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.Font;
import net.minecraft.client.gui.GuiGraphics;
import net.minecraft.client.multiplayer.PlayerInfo;
import net.minecraft.core.BlockPos;
import net.minecraft.world.effect.MobEffectInstance;
import net.minecraft.world.entity.EquipmentSlot;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.item.Items;
import net.minecraft.world.level.LightLayer;
import net.minecraft.world.phys.EntityHitResult;
import net.minecraft.world.scores.Objective;
import net.minecraft.world.scores.Scoreboard;

import java.time.LocalTime;
import java.time.format.DateTimeFormatter;
import java.util.Collection;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;

/**
 * High-FPS in-game HUD renderer for all 45 AstrenShifter modules (Minecraft 1.20.x–1.21.x).
 */
public final class HudOverlayRenderer {
    private static final DateTimeFormatter CLOCK_24 = DateTimeFormatter.ofPattern("HH:mm");
    private static final DateTimeFormatter CLOCK_12 = DateTimeFormatter.ofPattern("hh:mm a");
    private static final String[] COMPASS_POINTS = {"S", "SW", "W", "NW", "N", "NE", "E", "SE"};
    private static final EquipmentSlot[] ARMOR_SLOTS = {
        EquipmentSlot.HEAD, EquipmentSlot.CHEST, EquipmentSlot.LEGS, EquipmentSlot.FEET
    };

    private HudOverlayRenderer() {}

    // ---- Per-widget text memos -------------------------------------------------
    // Widget strings are rebuilt only when their inputs change (per value, per
    // tick, per second, per minute) instead of on every render frame. That is what
    // keeps the HUD from allocating dozens of Strings per frame at high FPS. Every
    // memo is a single slot keyed by plain primitives, so no state can accumulate
    // over a long session and no map is ever swept.
    private static int memoFps, memoFpsLow;
    private static boolean memoFpsShowLow;
    private static String memoFpsTxt;
    private static int memoCpsL, memoCpsR;
    private static boolean memoCpsShowRmb;
    private static String memoCpsSep, memoCpsTxt;
    private static int memoPing = Integer.MIN_VALUE;
    private static String memoPingTxt;
    private static double memoReach;
    private static String memoReachTxt;
    private static int memoCombo = Integer.MIN_VALUE;
    private static String memoComboTxt;
    private static long memoClockMin = Long.MIN_VALUE;
    private static boolean memoClock24, memoClockSess;
    private static String memoClockTxt;
    private static long memoMemBucket = Long.MIN_VALUE;
    private static boolean memoMemPct;
    private static String memoMemTxt;
    private static int memoYaw = Integer.MIN_VALUE;
    private static boolean memoYawShowDeg;
    private static String memoCompassLine;
    private static int memoCx = Integer.MIN_VALUE, memoCy = Integer.MIN_VALUE, memoCz = Integer.MIN_VALUE, memoCYaw = Integer.MIN_VALUE;
    private static String memoCoordPos, memoCoordDir, memoCoordBiome, memoCoordNether;
    private static String[] memoPotLabels;
    private static int memoPotCount = -1;
    private static boolean memoPotTimers, memoPotAmp;
    private static long memoPotBucket = Long.MIN_VALUE;
    private static boolean memoKeyShowCps;
    private static int memoKeyL = -1, memoKeyR = -1;
    private static String memoKeyLLabel, memoKeyRLabel;
    private static String[] memoScoreLabels, memoScoreValues;
    private static String memoScoreTitle;
    private static int memoScoreObjId;
    private static long memoScoreBucket = Long.MIN_VALUE;
    private static double memoSpeedX = Double.NaN, memoSpeedY = Double.NaN, memoSpeedZ = Double.NaN;
    private static long memoSpeedNs = 0L;
    private static double memoSpeedEma = 0.0;
    private static int memoPeakCpsL = 0, memoPeakCpsR = 0;
    private static long memoItemBucket = Long.MIN_VALUE;
    private static String memoItemKey = "";
    private static int memoItemTotal = 0;
    private static long memoPotCntBucket = Long.MIN_VALUE;
    private static String memoPotCntKey = "";
    private static int memoPotCntTotal = 0;
    private static long memoInvBucket = Long.MIN_VALUE;
    private static int memoInvFree = 0;
    private static long memoEntBucket = Long.MIN_VALUE;
    private static int memoEntCount = 0;

    public static void render(GuiGraphics g, Minecraft mc) {
        if (g == null || mc == null) return;
        // Self-heal the screen-open flags first: onClose() clears them, but when
        // another screen replaces ours (server switch, crash screen, another mod)
        // onClose() never runs and the flag stays stuck - hiding the HUD for the
        // rest of the session (editor) or killing the Right-Shift keybind (menu).
        ShifterMenuScreen.syncOpenFromScreen(mc.screen);
        HudEditorScreen.syncOpenFromScreen(mc.screen);
        ShifterClient client = ShifterClient.get();
        client.fps().recordFrame();
        ShifterConfig cfg = client.config();
        if (!cfg.enabled || mc.player == null) return;
        if (HudEditorScreen.isOpen()) return;
        if (cfg.hideInF3) {
            var dbg = mc.getDebugOverlay();
            if (dbg != null && dbg.showDebugScreen()) return;
        }

        int sw = g.guiWidth();
        int sh = g.guiHeight();
        int bg = cfg.hudBackgroundArgb();
        int accent = cfg.accentArgb();
        int border = CarbonTheme.BORDER_SUBTLE;
        Font font = mc.font;

        for (ShifterModule m : cfg.registry.hudModules()) {
            if (!m.enabled) continue;
            int baseW = baseWidthFor(m);
            HudRect rect = HudLayoutEngine.resolveRect(m.x, m.y, baseW, m.defaultHeight, m.scale, sw, sh);
            int widgetBg = m.showBackground ? bg : 0x00000000;
            renderWidget(g, font, mc, client, m, rect, widgetBg, border, accent, cfg.showBorder && m.showBackground, false);
        }

        if (client.isModuleEnabled("low_health_vignette")) {
            ShifterModule lh = cfg.registry.get("low_health_vignette");
            renderLowHealthVignette(g, mc, sw, sh, lh);
        }

        if (client.isModuleEnabled("crosshair")) {
            ShifterModule ch = cfg.registry.get("crosshair");
            renderCustomCrosshair(g, mc, sw / 2, sh / 2, accent, ch);
        }
    }

    public static int baseWidthFor(ShifterModule m) {
        if ("direction".equals(m.id)) {
            return (int) Math.round(m.doubleSetting("width", m.defaultWidth));
        }
        return m.defaultWidth;
    }

    public static void renderWidget(
        GuiGraphics g, Font font, Minecraft mc, ShifterClient client,
        ShifterModule m, HudRect rect, int bg, int border, int accent, boolean showBorder, boolean previewMode
    ) {
        float scale = HudLayoutEngine.clampScale(m.scale);
        int localW = Math.max(20, baseWidthFor(m));
        int localH = Math.max(16, m.defaultHeight);
        HudRect local = new HudRect(0, 0, localW, localH);

        g.pose().pushPose();
        g.pose().translate((float) rect.x, (float) rect.y, 0.0f);
        if (Math.abs(scale - 1.0f) > 0.01f) {
            g.pose().scale(scale, scale, 1.0f);
        }
        try {
            renderWidgetLocal(g, font, mc, client, m, local, bg, border, accent, showBorder, previewMode);
        } catch (Throwable ignored) {
            // Isolate individual widget failures from third-party modded data
        } finally {
            g.pose().popPose();
        }
    }

    private static void renderWidgetLocal(
        GuiGraphics g, Font font, Minecraft mc, ShifterClient client,
        ShifterModule m, HudRect rect, int bg, int border, int accent, boolean showBorder, boolean previewMode
    ) {
        long nowMs = System.currentTimeMillis();
        switch (m.id) {
            case "fps" -> {
                int liveFps = mc != null ? mc.getFps() : 240;
                boolean showLow = m.boolSetting("show_low", true);
                int low1 = client.fps().getOnePercentLowFps();
                String style = m.stringSetting("style", "pill");
                if (liveFps != memoFps || low1 != memoFpsLow || showLow != memoFpsShowLow || memoFpsTxt == null) {
                    memoFps = liveFps;
                    memoFpsLow = low1;
                    memoFpsShowLow = showLow;
                    memoFpsTxt = showLow && low1 > 0 ? (liveFps + " FPS | " + low1 + " 1%") : (liveFps + " FPS");
                }
                String txt = memoFpsTxt;
                if ("brackets".equals(style)) txt = "[" + txt + "]";
                int useBg = "minimal".equals(style) ? 0x00000000 : bg;
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, useBg, border, accent, showBorder && useBg != 0);
            }
            case "cps" -> {
                int l = client.cps().getLeftCps();
                int r = client.cps().getRightCps();
                String sep = m.stringSetting("separator", "|");
                boolean showRmb = m.boolSetting("show_rmb", true);
                if (l != memoCpsL || r != memoCpsR || showRmb != memoCpsShowRmb || memoCpsTxt == null || !sep.equals(memoCpsSep)) {
                    memoCpsL = l;
                    memoCpsR = r;
                    memoCpsShowRmb = showRmb;
                    memoCpsSep = sep;
                    memoCpsTxt = showRmb ? (l + " " + sep + " " + r + " CPS") : (l + " CPS");
                }
                String txt = memoCpsTxt;
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, CarbonTheme.TEXT_PRIMARY, showBorder);
            }
            case "keystrokes" -> renderKeystrokes(g, font, mc, client, m, rect, bg, border, accent, showBorder);
            case "coords" -> renderCoords(g, font, mc, m, rect, bg, border, accent, showBorder);
            case "direction" -> renderCompass(g, font, mc, m, rect, bg, border, accent, showBorder);
            case "ping" -> {
                int ms = readPing(mc);
                boolean colorCoded = m.boolSetting("color_coded", true);
                int col = !colorCoded ? CarbonTheme.TEXT_PRIMARY
                    : (ms < 80 ? CarbonTheme.STATUS_GOOD : (ms < 160 ? CarbonTheme.STATUS_WARN : CarbonTheme.STATUS_DANGER));
                if (ms != memoPing || memoPingTxt == null) {
                    memoPing = ms;
                    memoPingTxt = ms + " ms";
                }
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, memoPingTxt, bg, border, col, showBorder);
            }
            case "armor" -> renderArmor(g, font, mc, m, rect, bg, border, accent, showBorder, previewMode);
            case "potions" -> renderPotions(g, font, mc, m, rect, bg, border, accent, showBorder, previewMode);
            case "reach" -> {
                double reach = client.combat().getActiveReach(nowMs, m.doubleSetting("decay", 3.0));
                if (reach != memoReach || memoReachTxt == null) {
                    memoReach = reach;
                    memoReachTxt = reach > 0.01 ? (fmt2(reach) + " blocks") : "0.00 blocks";
                }
                String txt = memoReachTxt;
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, reach > 0.01 ? accent : CarbonTheme.TEXT_MUTED, showBorder);
            }
            case "combo" -> {
                int combo = client.combat().getActiveCombo(nowMs, m.doubleSetting("timeout", 3.5));
                int best = client.combat().getBestCombo();
                if (combo != memoCombo || memoComboTxt == null) {
                    memoCombo = combo;
                    memoComboTxt = combo > 0
                        ? (best > combo ? (combo + "x (Best " + best + ")") : (combo + " Combo"))
                        : (best > 0 ? ("Best " + best + "x") : "No Combo");
                }
                String txt = memoComboTxt;
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, combo >= 3 ? accent : CarbonTheme.TEXT_PRIMARY, showBorder);
            }
            case "clock" -> {
                boolean fmt24 = m.boolSetting("format_24h", true);
                boolean showSession = m.boolSetting("show_session", true);
                // The rendered clock only ever changes once per minute (HH:mm, and the
                // session timer is minutes too) - rebuild at that rate, not 240x/s.
                long minute = nowMs / 60000L;
                if (minute != memoClockMin || fmt24 != memoClock24 || showSession != memoClockSess || memoClockTxt == null) {
                    memoClockMin = minute;
                    memoClock24 = fmt24;
                    memoClockSess = showSession;
                    String built = LocalTime.now().format(fmt24 ? CLOCK_24 : CLOCK_12);
                    if (showSession) {
                        long elapsedSec = Math.max(0L, (nowMs - client.sessionStartMs()) / 1000L);
                        long h = elapsedSec / 3600L;
                        long min = (elapsedSec % 3600L) / 60L;
                        built = built + " • " + h + "h" + pad2(min) + "m";
                    }
                    memoClockTxt = built;
                }
                String timeStr = memoClockTxt;
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, timeStr, bg, border, CarbonTheme.TEXT_PRIMARY, showBorder);
            }
            case "server_ip" -> {
                String host = (mc != null && mc.getCurrentServer() != null) ? mc.getCurrentServer().ip : "Singleplayer";
                if (m.boolSetting("hide_port", true) && host.endsWith(":25565")) {
                    host = host.substring(0, host.length() - 6);
                }
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, host, bg, border, CarbonTheme.TEXT_MUTED, showBorder);
            }
            case "memory" -> {
                boolean showPct = m.boolSetting("show_percent", true);
                long memBucket = nowMs / 250L;
                if (memBucket != memoMemBucket || showPct != memoMemPct || memoMemTxt == null) {
                    Runtime rt = Runtime.getRuntime();
                    long usedMb = (rt.totalMemory() - rt.freeMemory()) / (1024L * 1024L);
                    long maxMb = Math.max(1L, rt.maxMemory() / (1024L * 1024L));
                    int pct = (int) Math.min(100L, (usedMb * 100L) / maxMb);
                    memoMemBucket = memBucket;
                    memoMemPct = showPct;
                    memoMemTxt = showPct
                        ? (usedMb + "/" + maxMb + " MB (" + pct + "%)")
                        : (usedMb + "/" + maxMb + " MB");
                }
                String txt = memoMemTxt;
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, CarbonTheme.TEXT_PRIMARY, showBorder);
            }
            case "togglesprint" -> {
                if (!m.boolSetting("show_hud", true) && !previewMode) return;
                String txt = client.isSprintToggled() ? "[Sprint: ON]" : (client.isSneakToggled() ? "[Sneak: ON]" : "[Sprint: OFF]");
                int col = (client.isSprintToggled() || client.isSneakToggled()) ? accent : CarbonTheme.TEXT_MUTED;
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, col, showBorder);
            }
            case "scoreboard" -> renderScoreboard(g, font, mc, m, rect, bg, border, accent, showBorder, previewMode);
            case "speedometer" -> {
                boolean incY = m.boolSetting("include_y", false);
                String unit = m.stringSetting("unit", "b/s");
                double bps = 5.61;
                if (mc != null && mc.player != null && !previewMode) {
                    long nowNs = System.nanoTime();
                    double px = mc.player.getX(), py = mc.player.getY(), pz = mc.player.getZ();
                    if (!Double.isNaN(memoSpeedX) && memoSpeedNs > 0L) {
                        double dt = (nowNs - memoSpeedNs) / 1_000_000_000.0;
                        if (dt > 0.005 && dt < 1.0) {
                            double dx = px - memoSpeedX, dy = incY ? (py - memoSpeedY) : 0.0, dz = pz - memoSpeedZ;
                            double inst = Math.sqrt(dx * dx + dy * dy + dz * dz) / dt;
                            memoSpeedEma = memoSpeedEma * 0.80 + Math.min(inst, 99.9) * 0.20;
                        }
                    }
                    memoSpeedX = px; memoSpeedY = py; memoSpeedZ = pz; memoSpeedNs = nowNs;
                    bps = memoSpeedEma;
                }
                double val = "km/h".equals(unit) ? (bps * 3.6) : bps;
                String txt = fmt2(val) + " " + unit;
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, bps > 4.5 ? accent : CarbonTheme.TEXT_PRIMARY, showBorder);
            }
            case "biome" -> {
                String biome = "plains";
                if (mc != null && mc.player != null && mc.level != null && !previewMode) {
                    BlockPos bp = mc.player.blockPosition();
                    biome = mc.level.getBiome(bp).unwrapKey().map(k -> k.location().getPath().replace('_', ' ')).orElse("unknown");
                }
                String label = m.boolSetting("uppercase", false) ? biome.toUpperCase(Locale.ROOT) : biome;
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, font.plainSubstrByWidth(label, rect.width - 10), bg, border, CarbonTheme.TEXT_PRIMARY, showBorder);
            }
            case "daycounter" -> {
                long day = 1;
                String phase = "DAY";
                if (mc != null && mc.level != null && !previewMode) {
                    long dt = mc.level.getDayTime();
                    day = (dt / 24000L) + 1L;
                    long tod = Math.floorMod(dt, 24000L);
                    phase = (tod < 1000L) ? "DAWN" : (tod < 12000L ? "DAY" : (tod < 13500L ? "DUSK" : "NIGHT"));
                }
                String txt = m.boolSetting("show_phase", true) ? ("Day " + day + " · " + phase) : ("Day " + day);
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, accent, showBorder);
            }
            case "saturation" -> {
                int food = 20;
                float sat = 5.0f;
                if (mc != null && mc.player != null && !previewMode) {
                    food = mc.player.getFoodData().getFoodLevel();
                    sat = mc.player.getFoodData().getSaturationLevel();
                }
                String txt = m.boolSetting("show_ratio", true)
                    ? ("Food " + food + "/20 · " + fmt1(sat))
                    : ("Food " + food + " · Sat " + fmt1(sat));
                int col = food <= 6 ? 0xFFF87171 : (sat > 0.5f ? accent : CarbonTheme.TEXT_PRIMARY);
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, col, showBorder);
            }
            case "health_bar" -> {
                float hp = 20.0f, maxHp = 20.0f, abs = 0.0f;
                if (mc != null && mc.player != null && !previewMode) {
                    hp = mc.player.getHealth();
                    maxHp = Math.max(1.0f, mc.player.getMaxHealth());
                    abs = mc.player.getAbsorptionAmount();
                }
                String txt;
                if (m.boolSetting("show_percent", false)) {
                    int pct = Math.round((hp / maxHp) * 100.0f);
                    txt = abs > 0.1f ? (pct + "% HP +" + fmt0(abs)) : (pct + "% HP");
                } else {
                    txt = abs > 0.1f
                        ? (fmt1(hp) + "/" + fmt0(maxHp) + " +" + fmt1(abs))
                        : (fmt1(hp) + " / " + fmt0(maxHp) + " HP");
                }
                int col = hp <= 6.0f ? 0xFFF87171 : (abs > 0.1f ? 0xFFFBBF24 : accent);
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, col, showBorder);
            }
            case "item_counter" -> {
                String track = m.stringSetting("track_item", "arrows");
                int total = previewMode ? 64 : memoItemTotal;
                if (mc != null && mc.player != null && !previewMode) {
                    long bucket = nowMs / 100L;
                    if (bucket != memoItemBucket || !track.equals(memoItemKey)) {
                        int sum = 0;
                        var inv = mc.player.getInventory();
                        int size = inv.getContainerSize();
                        for (int i = 0; i < size; i++) {
                            ItemStack st = inv.getItem(i);
                            if (st.isEmpty()) continue;
                            boolean match = switch (track) {
                                case "pearls" -> st.is(Items.ENDER_PEARL);
                                case "gapples" -> st.is(Items.GOLDEN_APPLE) || st.is(Items.ENCHANTED_GOLDEN_APPLE);
                                case "totems" -> st.is(Items.TOTEM_OF_UNDYING);
                                default -> st.is(Items.ARROW) || st.is(Items.SPECTRAL_ARROW) || st.is(Items.TIPPED_ARROW);
                            };
                            if (match) sum += st.getCount();
                        }
                        memoItemBucket = bucket;
                        memoItemKey = track;
                        memoItemTotal = sum;
                    }
                    total = memoItemTotal;
                }
                String lbl = switch (track) {
                    case "pearls" -> "Pearls";
                    case "gapples" -> "Gapples";
                    case "totems" -> "Totems";
                    default -> "Arrows";
                };
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, lbl + ": " + total, bg, border, total > 0 ? accent : CarbonTheme.TEXT_MUTED, showBorder);
            }
            case "target_hud" -> renderTargetHud(g, font, mc, m, rect, bg, border, accent, showBorder, previewMode);
            case "entity_count" -> {
                int count = previewMode ? 42 : memoEntCount;
                if (mc != null && mc.level != null && !previewMode) {
                    long bucket = nowMs / 100L;
                    if (bucket != memoEntBucket) {
                        int c = 0;
                        for (var ignored : mc.level.entitiesForRendering()) c++;
                        memoEntBucket = bucket;
                        memoEntCount = c;
                    }
                    count = memoEntCount;
                }
                int warn = (int) Math.round(m.doubleSetting("warn_threshold", 150.0));
                int col = count >= warn ? 0xFFF87171 : (count >= warn * 0.7 ? 0xFFFBBF24 : CarbonTheme.TEXT_PRIMARY);
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, "Entities: " + count, bg, border, col, showBorder);
            }
            case "light_level" -> {
                int blockL = 12, skyL = 15;
                if (mc != null && mc.player != null && mc.level != null && !previewMode) {
                    BlockPos bp = mc.player.blockPosition();
                    blockL = mc.level.getBrightness(LightLayer.BLOCK, bp);
                    skyL = mc.level.getBrightness(LightLayer.SKY, bp);
                }
                boolean danger = blockL == 0 && m.boolSetting("show_warning", true);
                String txt = danger ? ("Light 0/" + skyL + " [MOB]") : ("Light " + blockL + " / Sky " + skyL);
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, danger ? 0xFFF87171 : CarbonTheme.TEXT_PRIMARY, showBorder);
            }
            case "stopwatch" -> {
                boolean running = m.boolSetting("running", true);
                long ms = previewMode ? 83400L : client.stopwatchElapsedMs(running);
                long secs = ms / 1000L;
                long mins = secs / 60L;
                long remS = secs % 60L;
                String txt = m.boolSetting("show_tenths", true)
                    ? (pad2(mins) + ":" + pad2(remS) + "." + ((ms / 100L) % 10L))
                    : (pad2(mins) + ":" + pad2(remS));
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, (running ? "▶ " : "❚❚ ") + txt, bg, border, running ? accent : CarbonTheme.TEXT_MUTED, showBorder);
            }
            case "fps_graph" -> renderFpsGraph(g, font, client, m, rect, bg, border, accent, showBorder, previewMode);
            case "hurt_indicator" -> {
                long lastDmg = client.combat().getLastDamageMs();
                long agoMs = lastDmg > 0L ? (nowMs - lastDmg) : 999_999L;
                boolean inCombat = !previewMode && agoMs < 10_000L;
                String txt;
                if (previewMode) {
                    txt = "COMBAT 4.2s";
                } else if (inCombat) {
                    double rem = Math.max(0.0, (10_000L - agoMs) / 1000.0);
                    txt = m.boolSetting("show_timer", true) ? ("COMBAT " + fmt1(rem) + "s") : "IN COMBAT";
                } else {
                    txt = "SAFE";
                }
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, (inCombat || previewMode) ? 0xFFF87171 : accent, showBorder);
            }
            case "attack_cooldown" -> renderAttackCooldown(g, font, mc, m, rect, bg, border, accent, showBorder, previewMode);
            case "xp_progress" -> renderXpProgress(g, font, mc, m, rect, bg, border, accent, showBorder, previewMode);
            case "chunk_coords" -> {
                int cx = 7, cz = -3, rx = 12, rz = 6, regX = 0, regZ = -1;
                if (mc != null && mc.player != null && !previewMode) {
                    BlockPos bp = mc.player.blockPosition();
                    cx = bp.getX() >> 4;
                    cz = bp.getZ() >> 4;
                    rx = bp.getX() & 15;
                    rz = bp.getZ() & 15;
                    regX = bp.getX() >> 9;
                    regZ = bp.getZ() >> 9;
                }
                StringBuilder sb = new StringBuilder();
                sb.append("C ").append(cx).append(", ").append(cz);
                if (m.boolSetting("show_relative", true)) sb.append(" [").append(rx).append(",").append(rz).append("]");
                if (m.boolSetting("show_region", false)) sb.append(" r.").append(regX).append(".").append(regZ);
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, font.plainSubstrByWidth(sb.toString(), rect.width - 10), bg, border, CarbonTheme.TEXT_PRIMARY, showBorder);
            }
            case "player_count" -> {
                int online = previewMode ? 24 : 1;
                if (mc != null && mc.getConnection() != null && !previewMode) {
                    online = mc.getConnection().getOnlinePlayers().size();
                }
                String label = m.boolSetting("show_label", true) ? ("Players: " + online) : (online + " Online");
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, label, bg, border, online > 1 ? accent : CarbonTheme.TEXT_MUTED, showBorder);
            }
            case "air_supply" -> renderAirSupply(g, font, mc, m, rect, bg, border, accent, showBorder, previewMode);
            case "held_item" -> renderHeldItem(g, font, mc, m, rect, bg, border, accent, showBorder, previewMode);
            case "potion_counter" -> {
                String track = m.stringSetting("track_type", "pots");
                int total = previewMode ? 18 : memoPotCntTotal;
                if (mc != null && mc.player != null && !previewMode) {
                    long bucket = nowMs / 100L;
                    if (bucket != memoPotCntBucket || !track.equals(memoPotCntKey)) {
                        int sum = 0;
                        var inv = mc.player.getInventory();
                        int size = inv.getContainerSize();
                        for (int i = 0; i < size; i++) {
                            ItemStack st = inv.getItem(i);
                            if (st.isEmpty()) continue;
                            boolean match = switch (track) {
                                case "soups" -> st.is(Items.MUSHROOM_STEW);
                                case "rockets" -> st.is(Items.FIREWORK_ROCKET);
                                case "carrots" -> st.is(Items.GOLDEN_CARROT);
                                default -> st.is(Items.SPLASH_POTION);
                            };
                            if (match) sum += st.getCount();
                        }
                        memoPotCntBucket = bucket;
                        memoPotCntKey = track;
                        memoPotCntTotal = sum;
                    }
                    total = memoPotCntTotal;
                }
                String lbl = switch (track) {
                    case "soups" -> "Soups";
                    case "rockets" -> "Rockets";
                    case "carrots" -> "Carrots";
                    default -> "Pots";
                };
                int col = total == 0 ? CarbonTheme.STATUS_DANGER : (total <= 3 ? CarbonTheme.STATUS_WARN : accent);
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, lbl + ": " + total, bg, border, col, showBorder);
            }
            case "inventory_slots" -> {
                int free = previewMode ? 12 : memoInvFree;
                int totalSlots = 36;
                if (mc != null && mc.player != null && !previewMode) {
                    long bucket = nowMs / 100L;
                    if (bucket != memoInvBucket) {
                        int f = 0;
                        var inv = mc.player.getInventory();
                        int maxMain = Math.min(totalSlots, inv.getContainerSize());
                        for (int i = 0; i < maxMain; i++) {
                            if (inv.getItem(i).isEmpty()) f++;
                        }
                        memoInvBucket = bucket;
                        memoInvFree = f;
                    }
                    free = memoInvFree;
                }
                int used = totalSlots - free;
                int warnBelow = (int) Math.round(m.doubleSetting("warn_slots", 4.0));
                String txt = m.boolSetting("show_free", true) ? ("Inv: " + free + " free") : ("Inv: " + used + "/" + totalSlots);
                int col = free == 0 ? CarbonTheme.STATUS_DANGER : (free <= warnBelow ? CarbonTheme.STATUS_WARN : CarbonTheme.TEXT_PRIMARY);
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, col, showBorder);
            }
            case "pitch_yaw" -> {
                float yaw = 180.0f, pitch = -12.4f;
                if (mc != null && mc.player != null && !previewMode) {
                    yaw = ((mc.player.getYRot() % 360.0f) + 360.0f) % 360.0f;
                    if (yaw > 180.0f) yaw -= 360.0f;
                    pitch = mc.player.getXRot();
                }
                String dec = m.stringSetting("decimals", "1");
                String txt = switch (dec) {
                    case "0" -> "Y " + fmt0(yaw) + "° · P " + fmt0(pitch) + "°";
                    case "2" -> "Y " + fmt2(yaw) + "° · P " + fmt2(pitch) + "°";
                    default -> "Y " + fmt1(yaw) + "° · P " + fmt1(pitch) + "°";
                };
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, CarbonTheme.TEXT_PRIMARY, showBorder);
            }
            case "elytra_hud" -> renderElytraHud(g, font, mc, m, rect, bg, border, accent, showBorder, previewMode);
            case "cps_peak" -> {
                int showL = previewMode ? 16 : Math.max(client.cps().getLeftCps(), client.cps().getPeakLeftCps());
                int showR = previewMode ? 14 : Math.max(client.cps().getRightCps(), client.cps().getPeakRightCps());
                String txt = m.boolSetting("show_rmb_peak", true)
                    ? ("Peak " + showL + " | " + showR + " CPS")
                    : ("Peak " + showL + " CPS");
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, showL >= 10 ? accent : CarbonTheme.TEXT_PRIMARY, showBorder);
            }
            case "fps_stability" -> {
                int ratio = previewMode ? 96 : client.fps().getStabilityPercent();
                float jitterMs = previewMode ? 0.4f : client.fps().getFrameJitterMs();
                String state = ratio >= 80 ? "SMOOTH" : (ratio >= 55 ? "OK" : "STUTTER");
                String txt = m.boolSetting("show_ratio", true)
                    ? (ratio + "% " + state + " " + fmt1(jitterMs) + "ms")
                    : ("FPS " + state);
                int col = ratio >= 80 ? CarbonTheme.STATUS_GOOD : (ratio >= 55 ? CarbonTheme.STATUS_WARN : CarbonTheme.STATUS_DANGER);
                CarbonDraw.hudPill(g, font, rect.x, rect.y, rect.width, rect.height, txt, bg, border, col, showBorder);
            }
        }
    }

    private static void renderScoreboard(GuiGraphics g, Font font, Minecraft mc, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder, boolean previewMode) {
        Objective obj = (mc != null && mc.level != null)
            ? findSidebarObjective(mc.level.getScoreboard())
            : null;
        if (obj == null) {
            if (!previewMode) return;
            CarbonDraw.panel(g, r.x, r.y, r.width, r.height, bg, showBorder ? border : 0x00000000, true);
            g.drawString(font, "SCOREBOARD", r.x + 8, r.y + 6, accent, true);
            g.drawString(font, "Kills: 12", r.x + 8, r.y + 22, CarbonTheme.TEXT_PRIMARY, true);
            g.drawString(font, "Streak: 4", r.x + 8, r.y + 34, CarbonTheme.TEXT_MUTED, true);
            return;
        }
        boolean hideNums = m.boolSetting("hide_numbers", true);
        refreshScoreView(mc, obj);
        int rowH = 11;
        int totalH = 18 + Math.max(1, memoScoreLabels.length) * rowH + 6;
        if (bg != 0) CarbonDraw.panel(g, r.x, r.y, r.width, totalH, bg, showBorder ? border : 0x00000000, true);
        String title = memoScoreTitle;
        int tw = font.width(title);
        g.drawString(font, title, r.x + Math.max(6, (r.width - tw) / 2), r.y + 5, accent, true);
        int y = r.y + 18;
        for (int i = 0; i < memoScoreLabels.length; i++) {
            String label = memoScoreLabels[i];
            g.drawString(font, label, r.x + 6, y, CarbonTheme.TEXT_PRIMARY, true);
            if (!hideNums) {
                String scoreStr = memoScoreValues[i];
                int sw = font.width(scoreStr);
                g.drawString(font, scoreStr, r.x + r.width - sw - 6, y, CarbonTheme.STATUS_DANGER, true);
            }
            y += rowH;
        }
    }

    /**
     * Sidebar rows + title, rebuilt at most every 200 ms instead of every frame.
     * The previous version ran listPlayerScores().stream().filter().sorted()
     * .limit(12).toList() plus a getString() per row on each of the ~240 render
     * frames per second - by far the largest source of HUD garbage.
     */
    private static Objective findSidebarObjective(Scoreboard sb) {
        try {
            Class<?> slotCls = Class.forName("net.minecraft.world.scores.DisplaySlot");
            Object sidebar = Enum.valueOf((Class<Enum>) slotCls, "SIDEBAR");
            java.lang.reflect.Method m = sb.getClass().getMethod("getDisplayObjective", slotCls);
            return (Objective) m.invoke(sb, sidebar);
        } catch (Throwable ignored) {
        }
        try {
            java.lang.reflect.Method m = sb.getClass().getMethod("getDisplayObjective", int.class);
            return (Objective) m.invoke(sb, 1);
        } catch (Throwable ignored) {
        }
        return null;
    }

    private record ScoreRow(String label, int value) {}

    private static java.lang.reflect.Method cachedListScoresM;
    private static java.lang.reflect.Method cachedGetScoresM;
    private static boolean scoreMethodsResolved = false;

    private static void refreshScoreView(Minecraft mc, Objective obj) {
        if (mc == null || mc.level == null || obj == null) return;
        int objId = System.identityHashCode(obj);
        long bucket = System.currentTimeMillis() / 200L;
        if (memoScoreLabels != null && objId == memoScoreObjId && bucket == memoScoreBucket) return;
        Scoreboard sb = mc.level.getScoreboard();
        if (!scoreMethodsResolved) {
            try {
                cachedListScoresM = sb.getClass().getMethod("listPlayerScores", Objective.class);
            } catch (Throwable ignored) {
                cachedListScoresM = null;
            }
            try {
                cachedGetScoresM = sb.getClass().getMethod("getPlayerScores", Objective.class);
            } catch (Throwable ignored) {
                cachedGetScoresM = null;
            }
            scoreMethodsResolved = true;
        }
        java.util.ArrayList<ScoreRow> rows = new java.util.ArrayList<>();
        // Try 1.20.4+ API: sb.listPlayerScores(obj) -> Collection<PlayerScoreEntry>
        boolean loaded = false;
        if (cachedListScoresM != null) {
            try {
                Object res = cachedListScoresM.invoke(sb, obj);
                if (res instanceof Collection<?> col) {
                    java.lang.reflect.Method isHiddenM = null;
                    java.lang.reflect.Method ownerNameM = null;
                    java.lang.reflect.Method valueM = null;
                    java.lang.reflect.Method getStringM = null;
                    for (Object entry : col) {
                        if (entry == null) continue;
                        if (ownerNameM == null) {
                            Class<?> ec = entry.getClass();
                            try { isHiddenM = ec.getMethod("isHidden"); } catch (Throwable ignored) {}
                            ownerNameM = ec.getMethod("ownerName");
                            valueM = ec.getMethod("value");
                        }
                        if (isHiddenM != null && Boolean.TRUE.equals(isHiddenM.invoke(entry))) continue;
                        Object ownerComp = ownerNameM.invoke(entry);
                        if (ownerComp != null && getStringM == null) {
                            getStringM = ownerComp.getClass().getMethod("getString");
                        }
                        String label = ownerComp != null ? String.valueOf(getStringM.invoke(ownerComp)) : "";
                        int val = ((Number) valueM.invoke(entry)).intValue();
                        rows.add(new ScoreRow(label, val));
                    }
                    loaded = true;
                }
            } catch (Throwable ignored) {
                rows.clear();
            }
        }
        // Fallback 1.20.1 API: sb.getPlayerScores(obj) -> Collection<Score>
        if (!loaded && cachedGetScoresM != null) {
            rows.clear();
            try {
                Object res = cachedGetScoresM.invoke(sb, obj);
                if (res instanceof Collection<?> col) {
                    java.lang.reflect.Method getOwnerM = null;
                    java.lang.reflect.Method getScoreM = null;
                    for (Object sc : col) {
                        if (sc == null) continue;
                        if (getOwnerM == null) {
                            Class<?> scCls = sc.getClass();
                            getOwnerM = scCls.getMethod("getOwner");
                            getScoreM = scCls.getMethod("getScore");
                        }
                        String label = String.valueOf(getOwnerM.invoke(sc));
                        int val = ((Number) getScoreM.invoke(sc)).intValue();
                        rows.add(new ScoreRow(label, val));
                    }
                }
            } catch (Throwable ignored) {
                rows.clear();
            }
        }
        rows.sort((a, b) -> Integer.compare(b.value(), a.value()));
        int n = Math.min(12, rows.size());
        String[] labels = new String[n];
        String[] values = new String[n];
        for (int i = 0; i < n; i++) {
            ScoreRow row = rows.get(i);
            labels[i] = row.label();
            values[i] = String.valueOf(row.value());
        }
        memoScoreLabels = labels;
        memoScoreValues = values;
        memoScoreTitle = obj.getDisplayName().getString();
        memoScoreObjId = objId;
        memoScoreBucket = bucket;
    }

    private static void renderKeystrokes(GuiGraphics g, Font font, Minecraft mc, ShifterClient client, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder) {
        int gap = 2;
        int keyW = Math.max(18, (r.width - gap * 2) / 3);
        int keyH = 22;
        boolean wDown = mc != null && mc.options.keyUp.isDown();
        boolean aDown = mc != null && mc.options.keyLeft.isDown();
        boolean sDown = mc != null && mc.options.keyDown.isDown();
        boolean dDown = mc != null && mc.options.keyRight.isDown();
        boolean spDown = mc != null && mc.options.keyJump.isDown();
        boolean lDown = mc != null && mc.options.keyAttack.isDown();
        boolean rDown = mc != null && mc.options.keyUse.isDown();

        int y = r.y;
        drawKeyCap(g, font, r.x + keyW + gap, y, keyW, keyH, "W", wDown, bg, border, accent, showBorder);
        y += keyH + gap;
        drawKeyCap(g, font, r.x, y, keyW, keyH, "A", aDown, bg, border, accent, showBorder);
        drawKeyCap(g, font, r.x + keyW + gap, y, keyW, keyH, "S", sDown, bg, border, accent, showBorder);
        drawKeyCap(g, font, r.x + (keyW + gap) * 2, y, keyW, keyH, "D", dDown, bg, border, accent, showBorder);
        y += keyH + gap;

        if (m.boolSetting("show_mouse", true)) {
            int halfW = (r.width - gap) / 2;
            boolean showCps = m.boolSetting("show_cps", true);
            int lCps = client.cps().getLeftCps();
            int rCps = client.cps().getRightCps();
            if (showCps != memoKeyShowCps || lCps != memoKeyL || rCps != memoKeyR || memoKeyLLabel == null) {
                memoKeyShowCps = showCps;
                memoKeyL = lCps;
                memoKeyR = rCps;
                memoKeyLLabel = showCps ? ("LMB " + lCps) : "LMB";
                memoKeyRLabel = showCps ? ("RMB " + rCps) : "RMB";
            }
            String lLabel = memoKeyLLabel;
            String rLabel = memoKeyRLabel;
            drawKeyCap(g, font, r.x, y, halfW, 20, lLabel, lDown, bg, border, accent, showBorder);
            drawKeyCap(g, font, r.x + halfW + gap, y, r.width - halfW - gap, 20, rLabel, rDown, bg, border, accent, showBorder);
            y += 20 + gap;
        }
        if (m.boolSetting("show_space", true)) {
            drawKeyCap(g, font, r.x, y, r.width, 16, "SPACE", spDown, bg, border, accent, showBorder);
        }
    }

    private static void drawKeyCap(GuiGraphics g, Font font, int x, int y, int w, int h, String label, boolean pressed, int bg, int border, int accent, boolean showBorder) {
        int fill = pressed ? accent : bg;
        int txt = pressed ? CarbonTheme.ACCENT_TEXT : CarbonTheme.TEXT_PRIMARY;
        CarbonDraw.hudPill(g, font, x, y, w, h, label, fill, border, txt, showBorder);
    }

    private static void renderCoords(GuiGraphics g, Font font, Minecraft mc, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder) {
        if (mc == null || mc.player == null) return;
        if (bg != 0) CarbonDraw.panel(g, r.x, r.y, r.width, r.height, bg, showBorder ? border : 0x00000000, false);
        int px = (int) Math.floor(mc.player.getX());
        int py = (int) Math.floor(mc.player.getY());
        int pz = (int) Math.floor(mc.player.getZ());
        int yawDeg = (int) Math.floor(mc.player.getYRot());
        if (px != memoCx || py != memoCy || pz != memoCz || yawDeg != memoCYaw || memoCoordPos == null) {
            memoCx = px; memoCy = py; memoCz = pz; memoCYaw = yawDeg;
            memoCoordPos = "X " + px + "  Y " + py + "  Z " + pz;
            memoCoordDir = "FACING " + mc.player.getDirection().getName().toUpperCase(Locale.ROOT);
            BlockPos bp = mc.player.blockPosition();
            String biome = (mc.level != null)
                ? mc.level.getBiome(bp).unwrapKey().map(k -> k.location().getPath().replace('_', ' ')).orElse("unknown")
                : "unknown";
            memoCoordBiome = "BIOME " + biome;
            memoCoordNether = "NETHER " + (px / 8) + ", " + (pz / 8);
        }
        int lineY = r.y + 5;
        g.drawString(font, memoCoordPos, r.x + 6, lineY, CarbonTheme.TEXT_PRIMARY, true);
        lineY += 12;
        if (m.boolSetting("show_direction", true)) {
            g.drawString(font, memoCoordDir, r.x + 6, lineY, accent, true);
            lineY += 12;
        }
        if (m.boolSetting("show_biome", true) && mc.level != null) {
            g.drawString(font, memoCoordBiome, r.x + 6, lineY, CarbonTheme.TEXT_MUTED, true);
            lineY += 12;
        }
        if (m.boolSetting("show_nether", false)) {
            g.drawString(font, memoCoordNether, r.x + 6, lineY, CarbonTheme.STATUS_WARN, true);
        }
    }

    private static void renderCompass(GuiGraphics g, Font font, Minecraft mc, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder) {
        if (mc == null || mc.player == null) return;
        if (bg != 0) CarbonDraw.panel(g, r.x, r.y, r.width, r.height, bg, showBorder ? border : 0x00000000, true);
        float yaw = ((mc.player.getYRot() % 360.0f) + 360.0f) % 360.0f;
        int rounded = Math.round(yaw);
        boolean showDeg = m.boolSetting("show_degrees", true);
        if (rounded != memoYaw || showDeg != memoYawShowDeg || memoCompassLine == null) {
            memoYaw = rounded;
            memoYawShowDeg = showDeg;
            int idx = Math.round(yaw / 45.0f) % 8;
            String prev = COMPASS_POINTS[(idx + 7) % 8];
            String curr = COMPASS_POINTS[idx];
            String next = COMPASS_POINTS[(idx + 1) % 8];
            String deg = showDeg ? (" " + rounded + "°") : "";
            memoCompassLine = prev + "  ·  " + curr + deg + "  ·  " + next;
        }
        String line = memoCompassLine;
        int tw = font.width(line);
        g.drawString(font, line, r.x + (r.width - tw) / 2, r.y + (r.height - font.lineHeight) / 2 + 1, accent, true);
        int cx = r.x + r.width / 2;
        g.fill(cx - 1, r.y, cx + 2, r.y + 2, accent);
    }

    private static void renderArmor(GuiGraphics g, Font font, Minecraft mc, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder, boolean previewMode) {
        if (mc == null || mc.player == null) return;
        if (bg != 0) CarbonDraw.panel(g, r.x, r.y, r.width, r.height, bg, showBorder ? border : 0x00000000, false);
        int y = r.y + 4;
        boolean showPct = m.boolSetting("show_percent", true);
        int drawn = 0;
        for (EquipmentSlot slot : ARMOR_SLOTS) {
            ItemStack stack = mc.player.getItemBySlot(slot);
            if (stack.isEmpty()) continue;
            drawItemDurabilityRow(g, font, stack, r.x + 4, y, showPct, accent);
            y += 18;
            drawn++;
        }
        if (m.boolSetting("show_mainhand", true)) {
            ItemStack hand = mc.player.getMainHandItem();
            if (!hand.isEmpty()) {
                drawItemDurabilityRow(g, font, hand, r.x + 4, y, showPct, accent);
                drawn++;
            }
        }
        if (drawn == 0 && previewMode) {
            g.drawString(font, "ARMOR HUD", r.x + 8, r.y + 8, CarbonTheme.TEXT_MUTED, true);
        }
    }

    private static void drawItemDurabilityRow(GuiGraphics g, Font font, ItemStack stack, int x, int y, boolean showPct, int accent) {
        g.renderItem(stack, x, y);
        if (showPct && stack.isDamageableItem()) {
            int max = Math.max(1, stack.getMaxDamage());
            int rem = Math.max(0, max - stack.getDamageValue());
            int pct = (rem * 100) / max;
            int col = pct > 50 ? accent : (pct > 20 ? CarbonTheme.STATUS_WARN : CarbonTheme.STATUS_DANGER);
            g.drawString(font, pct + "%", x + 20, y + 4, col, true);
        } else if (stack.getCount() > 1) {
            g.drawString(font, "x" + stack.getCount(), x + 20, y + 4, CarbonTheme.TEXT_PRIMARY, true);
        }
    }

    private static void renderPotions(GuiGraphics g, Font font, Minecraft mc, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder, boolean previewMode) {
        if (mc == null || mc.player == null) return;
        Collection<MobEffectInstance> effects = mc.player.getActiveEffects();
        if (effects.isEmpty()) {
            if (!previewMode) return;
            CarbonDraw.hudPill(g, font, r.x, r.y, r.width, 20, "SPEED II 1:42", bg, border, accent, showBorder);
            return;
        }
        int rowH = 14;
        int totalH = Math.max(20, effects.size() * rowH + 8);
        if (bg != 0) CarbonDraw.panel(g, r.x, r.y, r.width, totalH, bg, showBorder ? border : 0x00000000, false);
        int y = r.y + 4;
        boolean showTimers = m.boolSetting("show_timers", true);
        boolean showAmp = m.boolSetting("show_amplifier", true);
        String[] labels = potionLabels(effects, showTimers, showAmp);
        for (int i = 0; i < labels.length; i++) {
            g.drawString(font, labels[i], r.x + 6, y, accent, true);
            y += rowH;
        }
    }

    /**
     * Effect labels rebuilt at most 4x/s: the duration only ticks once per second
     * anyway, so rebuilding (and running String.format per effect) on every frame
     * was pure waste.
     */

    private static String effectDisplayName(MobEffectInstance inst) {
        if (inst == null) return "";
        try {
            Object eff = inst.getClass().getMethod("getEffect").invoke(inst);
            if (eff == null) return "";
            try {
                // 1.20.5 / 1.21+: Holder<MobEffect>.value()
                Object unwrapped = eff.getClass().getMethod("value").invoke(eff);
                if (unwrapped != null) eff = unwrapped;
            } catch (NoSuchMethodException ignored) {
                // 1.20.1 - 1.20.4: MobEffect directly
            }
            Object comp = eff.getClass().getMethod("getDisplayName").invoke(eff);
            return comp != null ? comp.getClass().getMethod("getString").invoke(comp).toString() : "";
        } catch (Throwable ignored) {
            return "";
        }
    }

    private static String[] potionLabels(Collection<MobEffectInstance> effects, boolean showTimers, boolean showAmp) {
        int count = effects.size();
        long bucket = System.currentTimeMillis() / 250L;
        if (memoPotLabels != null && count == memoPotCount && showTimers == memoPotTimers
                && showAmp == memoPotAmp && bucket == memoPotBucket) {
            return memoPotLabels;
        }
        String[] out = new String[count];
        int i = 0;
        for (MobEffectInstance inst : effects) {
            if (i >= out.length) break;
            String name = effectDisplayName(inst);
            if (showAmp && inst.getAmplifier() > 0) {
                name = name + " " + toRoman(inst.getAmplifier() + 1);
            }
            if (showTimers) {
                int sec = Math.max(0, inst.getDuration() / 20);
                name = name + " " + (sec / 60) + ":" + pad2(sec % 60);
            }
            out[i++] = name;
        }
        memoPotLabels = out;
        memoPotCount = count;
        memoPotTimers = showTimers;
        memoPotAmp = showAmp;
        memoPotBucket = bucket;
        return out;
    }

    private static void renderCustomCrosshair(GuiGraphics g, Minecraft mc, int cx, int cy, int accent, ShifterModule ch) {
        String style = ch != null ? ch.stringSetting("style", "cross") : "cross";
        int size = ch != null ? (int) Math.round(ch.doubleSetting("size", 4.0)) : 4;
        int gap = ch != null ? (int) Math.round(ch.doubleSetting("gap", 2.0)) : 2;
        boolean outline = ch == null || ch.boolSetting("outline", true);
        boolean dynTarget = ch != null && ch.boolSetting("dynamic_target", true);

        int col = accent;
        if (dynTarget && mc.hitResult != null && mc.hitResult.getType() == HitResult.Type.ENTITY) {
            col = CarbonTheme.STATUS_DANGER;
        }

        switch (style) {
            case "dot" -> {
                if (outline) g.fill(cx - 2, cy - 2, cx + 3, cy + 3, 0xCC000000);
                g.fill(cx - 1, cy - 1, cx + 2, cy + 2, col);
            }
            case "circle" -> {
                int r = Math.max(3, size);
                for (int dx = -r; dx <= r; dx++) {
                    int dy = (int) Math.round(Math.sqrt(r * r - dx * dx));
                    g.fill(cx + dx, cy + dy, cx + dx + 1, cy + dy + 1, col);
                    g.fill(cx + dx, cy - dy, cx + dx + 1, cy - dy + 1, col);
                }
                g.fill(cx, cy, cx + 1, cy + 1, CarbonTheme.TEXT_PRIMARY);
            }
            case "chevron" -> {
                for (int i = 0; i <= size; i++) {
                    g.fill(cx - i, cy + i, cx - i + 1, cy + i + 1, col);
                    g.fill(cx + i, cy + i, cx + i + 1, cy + i + 1, col);
                }
            }
            default -> {
                if (outline) {
                    g.fill(cx - gap - size - 1, cy - 1, cx - gap + 1, cy + 2, 0xAA000000);
                    g.fill(cx + gap, cy - 1, cx + gap + size + 2, cy + 2, 0xAA000000);
                    g.fill(cx - 1, cy - gap - size - 1, cx + 2, cy - gap + 1, 0xAA000000);
                    g.fill(cx - 1, cy + gap, cx + 2, cy + gap + size + 2, 0xAA000000);
                }
                g.fill(cx - gap - size, cy, cx - gap, cy + 1, col);
                g.fill(cx + gap + 1, cy, cx + gap + size + 1, cy + 1, col);
                g.fill(cx, cy - gap - size, cx + 1, cy - gap, col);
                g.fill(cx, cy + gap + 1, cx + 1, cy + gap + size + 1, col);
                g.fill(cx, cy, cx + 1, cy + 1, CarbonTheme.TEXT_PRIMARY);
            }
        }
    }


    private static void renderTargetHud(GuiGraphics g, Font font, Minecraft mc, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder, boolean previewMode) {
        LivingEntity target = null;
        if (mc != null && mc.hitResult instanceof EntityHitResult ehr && ehr.getEntity() instanceof LivingEntity le && le.isAlive()) {
            target = le;
        }
        if (target == null && !previewMode) return;
        String name = target != null ? target.getDisplayName().getString() : "Steve";
        float hp = target != null ? target.getHealth() : 14.5f;
        float maxHp = target != null ? Math.max(1.0f, target.getMaxHealth()) : 20.0f;
        float ratio = Math.max(0.0f, Math.min(1.0f, hp / maxHp));
        double dist = (target != null && mc != null && mc.player != null) ? mc.player.distanceTo(target) : 3.2;

        if (bg != 0) CarbonDraw.panel(g, r.x, r.y, r.width, r.height, bg, showBorder ? border : 0x00000000, true);
        String topLeft = font.plainSubstrByWidth(name, Math.max(32, r.width - 44));
        g.drawString(font, topLeft, r.x + 6, r.y + 5, CarbonTheme.TEXT_PRIMARY, true);
        if (m.boolSetting("show_distance", true)) {
            String dStr = fmt1(dist) + "m";
            g.drawString(font, dStr, r.x + r.width - font.width(dStr) - 6, r.y + 5, CarbonTheme.TEXT_MUTED, true);
        }
        String hpStr = fmt1(hp) + " / " + fmt0(maxHp) + " HP";
        int barCol = ratio > 0.5f ? accent : (ratio > 0.25f ? CarbonTheme.STATUS_WARN : CarbonTheme.STATUS_DANGER);
        g.drawString(font, hpStr, r.x + 6, r.y + 16, barCol, true);
        if (m.boolSetting("show_bar", true)) {
            int bx = r.x + 6;
            int by = r.y + r.height - 8;
            int bw = Math.max(20, r.width - 12);
            g.fill(bx, by, bx + bw, by + 4, 0x33FFFFFF);
            int fillW = Math.max(1, Math.round(bw * ratio));
            g.fill(bx, by, bx + fillW, by + 4, barCol);
        }
    }

    private static void renderFpsGraph(GuiGraphics g, Font font, ShifterClient client, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder, boolean previewMode) {
        if (bg != 0) CarbonDraw.panel(g, r.x, r.y, r.width, r.height, bg, showBorder ? border : 0x00000000, true);
        float targetMs = (float) Math.max(2.0, m.doubleSetting("target_ms", 16.0));
        float avgMs = previewMode ? 4.2f : client.fps().getAverageFrameMs();
        String hdr = "FRAME " + fmt1(avgMs) + "ms";
        g.drawString(font, hdr, r.x + 6, r.y + 4, CarbonTheme.TEXT_PRIMARY, true);

        int gx = r.x + 6;
        int gy = r.y + 15;
        int gw = Math.max(24, r.width - 12);
        int gh = Math.max(10, r.height - 19);
        g.fill(gx, gy, gx + gw, gy + gh, 0x22000000);
        int samples = Math.min(60, gw / 2);
        float maxScaleMs = targetMs * 2.2f;
        for (int i = 0; i < samples; i++) {
            float ms = previewMode ? (4.0f + ((i * 7) % 5) * 0.7f) : client.fps().getRecentFrameMs(samples - 1 - i);
            if (ms <= 0.0f) continue;
            float norm = Math.max(0.08f, Math.min(1.0f, ms / maxScaleMs));
            int bh = Math.max(1, Math.round(gh * norm));
            int col = ms <= targetMs ? accent : (ms <= targetMs * 1.5f ? CarbonTheme.STATUS_WARN : CarbonTheme.STATUS_DANGER);
            int bx = gx + i * 2;
            g.fill(bx, gy + gh - bh, bx + 1, gy + gh, col);
        }
    }

    private static void renderLowHealthVignette(GuiGraphics g, Minecraft mc, int sw, int sh, ShifterModule lh) {
        if (mc == null || mc.player == null || lh == null) return;
        float hp = mc.player.getHealth();
        float thresh = (float) lh.doubleSetting("threshold", 6.0);
        if (hp > thresh || hp <= 0.0f) return;
        float intensity = (float) lh.doubleSetting("intensity", 0.45);
        float severity = Math.max(0.15f, Math.min(1.0f, (thresh - hp + 1.0f) / Math.max(1.0f, thresh)));
        double pulse = 0.72 + 0.28 * Math.sin(System.currentTimeMillis() / 180.0);
        int alpha = Math.max(12, Math.min(170, Math.round(intensity * severity * (float) pulse * 180.0f)));
        int colOuter = (alpha << 24) | 0xDC2626;
        int colInner = ((alpha / 3) << 24) | 0xDC2626;
        int edge = Math.max(10, Math.min(28, sw / 28));
        g.fill(0, 0, sw, edge / 2, colOuter);
        g.fill(0, edge / 2, sw, edge, colInner);
        g.fill(0, sh - edge / 2, sw, sh, colOuter);
        g.fill(0, sh - edge, sw, sh - edge / 2, colInner);
        g.fill(0, edge, edge / 2, sh - edge, colOuter);
        g.fill(edge / 2, edge, edge, sh - edge, colInner);
        g.fill(sw - edge / 2, edge, sw, sh - edge, colOuter);
        g.fill(sw - edge, edge, sw - edge / 2, sh - edge, colInner);
    }

    private static void renderAttackCooldown(GuiGraphics g, Font font, Minecraft mc, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder, boolean previewMode) {
        float charge = previewMode ? 0.86f : (mc != null && mc.player != null ? Math.max(0.0f, Math.min(1.0f, mc.player.getAttackStrengthScale(0.5f))) : 1.0f);
        if (!previewMode && m.boolSetting("only_charging", false) && charge >= 0.99f) return;
        if (bg != 0) CarbonDraw.panel(g, r.x, r.y, r.width, r.height, bg, showBorder ? border : 0x00000000, true);
        int pct = Math.round(charge * 100.0f);
        boolean ready = pct >= 100;
        String txt = ready ? "ATK READY" : (m.boolSetting("show_percent", true) ? ("ATK " + pct + "%") : "CHARGING");
        int col = ready ? accent : (pct >= 70 ? CarbonTheme.STATUS_WARN : CarbonTheme.TEXT_MUTED);
        g.drawString(font, txt, r.x + 6, r.y + 4, col, true);
        int bx = r.x + 6, by = r.y + r.height - 7, bw = Math.max(20, r.width - 12);
        g.fill(bx, by, bx + bw, by + 3, 0x33FFFFFF);
        g.fill(bx, by, bx + Math.max(1, Math.round(bw * charge)), by + 3, col);
    }

    private static void renderXpProgress(GuiGraphics g, Font font, Minecraft mc, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder, boolean previewMode) {
        int lvl = previewMode ? 30 : (mc != null && mc.player != null ? mc.player.experienceLevel : 0);
        float prog = previewMode ? 0.64f : (mc != null && mc.player != null ? Math.max(0.0f, Math.min(1.0f, mc.player.experienceProgress)) : 0.0f);
        if (bg != 0) CarbonDraw.panel(g, r.x, r.y, r.width, r.height, bg, showBorder ? border : 0x00000000, true);
        int pct = Math.round(prog * 100.0f);
        String txt = m.boolSetting("show_percent", true) ? ("LVL " + lvl + " · " + pct + "%") : ("LVL " + lvl);
        g.drawString(font, txt, r.x + 6, r.y + 4, CarbonTheme.STATUS_GOOD, true);
        if (m.boolSetting("show_bar", true)) {
            int bx = r.x + 6, by = r.y + r.height - 7, bw = Math.max(20, r.width - 12);
            g.fill(bx, by, bx + bw, by + 3, 0x33FFFFFF);
            g.fill(bx, by, bx + Math.max(1, Math.round(bw * prog)), by + 3, CarbonTheme.STATUS_GOOD);
        }
    }

    private static void renderAirSupply(GuiGraphics g, Font font, Minecraft mc, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder, boolean previewMode) {
        int air = 210, maxAir = 300;
        if (mc != null && mc.player != null && !previewMode) {
            air = Math.max(0, mc.player.getAirSupply());
            maxAir = Math.max(1, mc.player.getMaxAirSupply());
        }
        if (!previewMode && !m.boolSetting("always_show", false) && air >= maxAir) return;
        float ratio = Math.max(0.0f, Math.min(1.0f, (float) air / (float) maxAir));
        int pct = Math.round(ratio * 100.0f);
        int warnPct = (int) Math.round(m.doubleSetting("warn_percent", 35.0));
        int col = pct <= warnPct ? CarbonTheme.STATUS_DANGER : (pct <= 60 ? CarbonTheme.STATUS_WARN : 0xFF38BDF8);
        if (bg != 0) CarbonDraw.panel(g, r.x, r.y, r.width, r.height, bg, showBorder ? border : 0x00000000, true);
        g.drawString(font, "O2 " + pct + "%", r.x + 6, r.y + 4, col, true);
        int bx = r.x + 6, by = r.y + r.height - 7, bw = Math.max(20, r.width - 12);
        g.fill(bx, by, bx + bw, by + 3, 0x33FFFFFF);
        g.fill(bx, by, bx + Math.max(1, Math.round(bw * ratio)), by + 3, col);
    }

    private static void renderHeldItem(GuiGraphics g, Font font, Minecraft mc, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder, boolean previewMode) {
        String name = "Netherite Sword";
        float durRatio = 0.88f;
        boolean hasDur = true;
        boolean enchanted = true;
        int count = 1;
        if (mc != null && mc.player != null && !previewMode) {
            ItemStack st = mc.player.getMainHandItem();
            if (st.isEmpty()) return;
            name = st.getHoverName().getString();
            enchanted = st.isEnchanted();
            count = st.getCount();
            hasDur = st.isDamageableItem() && st.getMaxDamage() > 0;
            if (hasDur) {
                int rem = Math.max(0, st.getMaxDamage() - st.getDamageValue());
                durRatio = Math.max(0.0f, Math.min(1.0f, (float) rem / (float) st.getMaxDamage()));
            }
        }
        if (bg != 0) CarbonDraw.panel(g, r.x, r.y, r.width, r.height, bg, showBorder ? border : 0x00000000, true);
        String prefix = enchanted ? "✦ " : "";
        String suffix = (!hasDur && m.boolSetting("show_count", true) && count > 1) ? (" x" + count) : "";
        String label = font.plainSubstrByWidth(prefix + name + suffix, Math.max(24, r.width - 12));
        g.drawString(font, label, r.x + 6, r.y + 4, enchanted ? accent : CarbonTheme.TEXT_PRIMARY, true);
        if (hasDur && m.boolSetting("show_durability", true)) {
            int bx = r.x + 6, by = r.y + r.height - 7, bw = Math.max(20, r.width - 12);
            int barCol = durRatio > 0.45f ? CarbonTheme.STATUS_GOOD : (durRatio > 0.20f ? CarbonTheme.STATUS_WARN : CarbonTheme.STATUS_DANGER);
            g.fill(bx, by, bx + bw, by + 3, 0x33FFFFFF);
            g.fill(bx, by, bx + Math.max(1, Math.round(bw * durRatio)), by + 3, barCol);
        }
    }

    private static void renderElytraHud(GuiGraphics g, Font font, Minecraft mc, ShifterModule m, HudRect r, int bg, int border, int accent, boolean showBorder, boolean previewMode) {
        boolean hasElytra = previewMode;
        float durRatio = 0.76f;
        int alt = 128;
        double vy = -0.35;
        if (mc != null && mc.player != null && !previewMode) {
            ItemStack chest = mc.player.getItemBySlot(EquipmentSlot.CHEST);
            hasElytra = !chest.isEmpty() && chest.is(Items.ELYTRA);
            if (!hasElytra && !m.boolSetting("always_show", false)) return;
            alt = (int) Math.floor(mc.player.getY());
            vy = mc.player.getDeltaMovement().y * 20.0;
            if (hasElytra && chest.getMaxDamage() > 0) {
                int rem = Math.max(0, chest.getMaxDamage() - chest.getDamageValue());
                durRatio = Math.max(0.0f, Math.min(1.0f, (float) rem / (float) chest.getMaxDamage()));
            } else {
                durRatio = 0.0f;
            }
        }
        if (bg != 0) CarbonDraw.panel(g, r.x, r.y, r.width, r.height, bg, showBorder ? border : 0x00000000, true);
        String arrow = vy > 0.5 ? "▲" : (vy < -0.5 ? "▼" : "●");
        String txt = "Y " + alt + " " + arrow + " " + fmt1(Math.abs(vy));
        int col = hasElytra ? (durRatio > 0.25f ? accent : CarbonTheme.STATUS_DANGER) : CarbonTheme.TEXT_MUTED;
        g.drawString(font, txt, r.x + 6, r.y + 4, col, true);
        if (hasElytra && m.boolSetting("show_durability", true)) {
            int bx = r.x + 6, by = r.y + r.height - 7, bw = Math.max(20, r.width - 12);
            int barCol = durRatio > 0.45f ? CarbonTheme.STATUS_GOOD : (durRatio > 0.20f ? CarbonTheme.STATUS_WARN : CarbonTheme.STATUS_DANGER);
            g.fill(bx, by, bx + bw, by + 3, 0x33FFFFFF);
            g.fill(bx, by, bx + Math.max(1, Math.round(bw * durRatio)), by + 3, barCol);
        }
    }

    private static String toRoman(int n) {
        return switch (n) {
            case 1 -> "I";
            case 2 -> "II";
            case 3 -> "III";
            case 4 -> "IV";
            case 5 -> "V";
            default -> String.valueOf(n);
        };
    }

    private static int readPing(Minecraft mc) {
        if (mc == null || mc.player == null || mc.getConnection() == null) return 0;
        PlayerInfo info = mc.getConnection().getPlayerInfo(mc.player.getUUID());
        return info != null ? info.getLatency() : 0;
    }

    // Zero-regex, low-allocation numeric formatters for the hot HUD render path.
    // Avoids java.util.Formatter / regex allocations on every frame at 240+ FPS.
    private static String fmt0(double v) {
        long r = Math.round(v);
        return Long.toString(r == 0L ? 0L : r);
    }

    private static String fmt1(double v) {
        long t = Math.round(v * 10.0);
        if (t == 0L) return "0.0";
        boolean neg = t < 0L;
        if (neg) t = -t;
        return (neg ? "-" : "") + (t / 10L) + "." + (t % 10L);
    }

    private static String fmt2(double v) {
        long h = Math.round(v * 100.0);
        if (h == 0L) return "0.00";
        boolean neg = h < 0L;
        if (neg) h = -h;
        long frac = h % 100L;
        return (neg ? "-" : "") + (h / 100L) + (frac < 10L ? ".0" : ".") + frac;
    }

    private static String pad2(long v) {
        return (v >= 0L && v < 10L) ? ("0" + v) : Long.toString(v);
    }
}
