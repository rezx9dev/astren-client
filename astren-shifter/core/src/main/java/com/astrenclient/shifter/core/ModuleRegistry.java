package com.astrenclient.shifter.core;

import java.util.*;

/**
 * Canonical registry of all 45 flagship AstrenShifter modules and their typed settings.
 * Synced 1:1 with launcher/shifter_manager.py.
 */
public final class ModuleRegistry {
    private static final int FILTER_CACHE_MAX = 32;

    private final Map<String, ShifterModule> modules = new LinkedHashMap<>();
    private final Map<String, List<ShifterModule>> filterCache = new HashMap<>();
    private List<ShifterModule> hudCache;

    public ModuleRegistry() {
        registerDefaults();
    }

    private void registerDefaults() {
        add(new ShifterModule("fps", "FPS Counter", "Live frame rate + 1% Low stability readout",
            ModuleCategory.HUD, true, true, 0.015, 0.02, HudAnchor.TOP_LEFT, 96, 20)
            .addSetting(ModuleSetting.toggle("show_low", "Show 1% Low FPS", true))
            .addSetting(ModuleSetting.choice("style", "Display Style", "pill", "pill", "minimal", "brackets")));

        add(new ShifterModule("cps", "CPS Counter", "Zero-GC left & right clicks per second tracker",
            ModuleCategory.PVP, true, true, 0.015, 0.065, HudAnchor.TOP_LEFT, 86, 20)
            .addSetting(ModuleSetting.toggle("show_rmb", "Show Right Click", true))
            .addSetting(ModuleSetting.choice("separator", "Separator", "|", "|", "/", "-")));

        add(new ShifterModule("keystrokes", "Keystrokes", "WASD, Space & LMB/RMB live input caps with CPS",
            ModuleCategory.PVP, true, true, 0.015, 0.12, HudAnchor.TOP_LEFT, 102, 104)
            .addSetting(ModuleSetting.toggle("show_mouse", "Show LMB / RMB", true))
            .addSetting(ModuleSetting.toggle("show_space", "Show Spacebar", true))
            .addSetting(ModuleSetting.toggle("show_cps", "Embed CPS in LMB/RMB", true)));

        add(new ShifterModule("coords", "Coordinates", "X / Y / Z position, facing direction, biome & Nether coords",
            ModuleCategory.HUD, true, true, 0.015, 0.34, HudAnchor.TOP_LEFT, 146, 54)
            .addSetting(ModuleSetting.toggle("show_biome", "Show Biome", true))
            .addSetting(ModuleSetting.toggle("show_direction", "Show Facing", true))
            .addSetting(ModuleSetting.toggle("show_nether", "Show Nether Coords", false)));

        add(new ShifterModule("direction", "Compass HUD", "Sleek top-bar cardinal compass with degree markers",
            ModuleCategory.HUD, true, false, 0.36, 0.015, HudAnchor.TOP_CENTER, 170, 22)
            .addSetting(ModuleSetting.toggle("show_degrees", "Show Degrees", true))
            .addSetting(ModuleSetting.slider("width", "Bar Width", 170, 120, 260, 10)));

        add(new ShifterModule("ping", "Ping", "Live multiplayer latency with color-coded quality indicator",
            ModuleCategory.PVP, true, true, 0.88, 0.02, HudAnchor.TOP_RIGHT, 74, 20)
            .addSetting(ModuleSetting.toggle("color_coded", "Color-Coded Ping", true)));

        add(new ShifterModule("armor", "Armor & Durability", "Live equipped armor pieces & held item durability %",
            ModuleCategory.PVP, true, true, 0.86, 0.66, HudAnchor.BOTTOM_RIGHT, 86, 92)
            .addSetting(ModuleSetting.toggle("show_percent", "Show Durability %", true))
            .addSetting(ModuleSetting.toggle("show_mainhand", "Include Mainhand", true)));

        add(new ShifterModule("potions", "Status Effects", "Active potion effects with Roman amplifiers & timers",
            ModuleCategory.HUD, true, false, 0.82, 0.10, HudAnchor.TOP_RIGHT, 128, 64)
            .addSetting(ModuleSetting.toggle("show_timers", "Show Remaining Time", true))
            .addSetting(ModuleSetting.toggle("show_amplifier", "Show Level (I/II/III)", true)));

        add(new ShifterModule("reach", "Reach Display", "Live attack hit distance in blocks with decay timer",
            ModuleCategory.PVP, true, false, 0.015, 0.78, HudAnchor.BOTTOM_LEFT, 96, 20)
            .addSetting(ModuleSetting.slider("decay", "Decay Seconds", 3.0, 1.0, 8.0, 0.5)));

        add(new ShifterModule("combo", "Combo Counter", "Consecutive PvP hit streak counter",
            ModuleCategory.PVP, true, false, 0.015, 0.82, HudAnchor.BOTTOM_LEFT, 92, 20)
            .addSetting(ModuleSetting.slider("timeout", "Reset Seconds", 3.5, 1.5, 8.0, 0.5)));

        add(new ShifterModule("scoreboard", "Clean Scoreboard", "Carbon Studio sidebar styling with red-numbers toggle",
            ModuleCategory.HUD, true, false, 0.84, 0.34, HudAnchor.TOP_RIGHT, 120, 88)
            .addSetting(ModuleSetting.toggle("hide_numbers", "Hide Red Numbers", true)));

        add(new ShifterModule("clock", "Clock & Session", "Local 12h/24h clock and active session playtime",
            ModuleCategory.HUD, true, false, 0.86, 0.065, HudAnchor.TOP_RIGHT, 108, 20)
            .addSetting(ModuleSetting.toggle("format_24h", "24-Hour Format", true))
            .addSetting(ModuleSetting.toggle("show_session", "Show Session Timer", true)));

        add(new ShifterModule("server_ip", "Server Address", "Current multiplayer host or Singleplayer badge",
            ModuleCategory.UTILITY, true, false, 0.42, 0.065, HudAnchor.TOP_CENTER, 134, 20)
            .addSetting(ModuleSetting.toggle("hide_port", "Hide Default Port", true)));

        add(new ShifterModule("memory", "JVM Memory", "Live heap usage in megabytes with utilization %",
            ModuleCategory.HUD, true, false, 0.015, 0.92, HudAnchor.BOTTOM_LEFT, 110, 20)
            .addSetting(ModuleSetting.toggle("show_percent", "Show Percentage", true)));

        add(new ShifterModule("togglesprint", "Toggle Sprint", "Persistent toggleable sprint & sneak with HUD indicator",
            ModuleCategory.PVP, true, true, 0.015, 0.87, HudAnchor.BOTTOM_LEFT, 112, 20)
            .addSetting(ModuleSetting.toggle("toggle_sneak", "Enable Toggle Sneak", false))
            .addSetting(ModuleSetting.toggle("show_hud", "Show Status Pill", true)));

        add(new ShifterModule("zoom", "Smooth Zoom", "Exponential smooth camera zoom on C key + scroll wheel",
            ModuleCategory.RENDER, false, true, 0.50, 0.50, HudAnchor.TOP_CENTER, 0, 0)
            .addSetting(ModuleSetting.slider("zoom_fov", "Target FOV", 24.0, 10.0, 50.0, 2.0))
            .addSetting(ModuleSetting.toggle("scroll_zoom", "Scroll Wheel Zoom", true))
            .addSetting(ModuleSetting.toggle("smooth_cam", "Smooth Sensitivity", true)));

        add(new ShifterModule("fullbright", "Fullbright", "Non-destructive max gamma lighting in caves & night",
            ModuleCategory.RENDER, false, true, 0.50, 0.50, HudAnchor.TOP_CENTER, 0, 0)
            .addSetting(ModuleSetting.slider("gamma", "Brightness Boost", 15.0, 2.0, 15.0, 1.0)));

        add(new ShifterModule("crosshair", "Custom Crosshair", "Crisp vector reticle (Cross, Dot, Circle, Chevron)",
            ModuleCategory.PVP, false, false, 0.50, 0.50, HudAnchor.TOP_CENTER, 0, 0)
            .addSetting(ModuleSetting.choice("style", "Reticle Style", "cross", "cross", "dot", "circle", "chevron"))
            .addSetting(ModuleSetting.slider("size", "Arm Length", 4.0, 2.0, 12.0, 1.0))
            .addSetting(ModuleSetting.slider("gap", "Center Gap", 2.0, 0.0, 8.0, 1.0))
            .addSetting(ModuleSetting.toggle("outline", "Dark Outline", true))
            .addSetting(ModuleSetting.toggle("dynamic_target", "Highlight on Entity", true)));

        add(new ShifterModule("freelook", "360° Freelook", "Hold Left Alt to orbit camera without turning your body",
            ModuleCategory.UTILITY, false, false, 0.50, 0.50, HudAnchor.TOP_CENTER, 0, 0)
            .addSetting(ModuleSetting.toggle("hold_mode", "Hold Key Mode", true))
            .addSetting(ModuleSetting.toggle("invert_pitch", "Invert Vertical", false)));

        add(new ShifterModule("timechanger", "Time & Weather", "Client-side Day / Sunset / Midnight & Clear Sky override",
            ModuleCategory.RENDER, false, false, 0.50, 0.50, HudAnchor.TOP_CENTER, 0, 0)
            .addSetting(ModuleSetting.choice("time_preset", "Sky Time", "sunset", "day", "noon", "sunset", "midnight"))
            .addSetting(ModuleSetting.toggle("clear_weather", "Force Clear Weather", true)));

        add(new ShifterModule("speedometer", "Speedometer", "Live movement speed in blocks/sec or km/h with EMA smoothing",
            ModuleCategory.HUD, true, false, 0.015, 0.73, HudAnchor.BOTTOM_LEFT, 96, 20)
            .addSetting(ModuleSetting.toggle("include_y", "Include Vertical (3D)", false))
            .addSetting(ModuleSetting.choice("unit", "Speed Unit", "b/s", "b/s", "km/h")));

        add(new ShifterModule("biome", "Biome Display", "Dedicated compact pill showing your current biome",
            ModuleCategory.HUD, true, false, 0.015, 0.68, HudAnchor.BOTTOM_LEFT, 118, 20)
            .addSetting(ModuleSetting.toggle("uppercase", "Uppercase Label", false)));

        add(new ShifterModule("daycounter", "Day Counter", "World survival day counter with Dawn/Day/Dusk/Night phase",
            ModuleCategory.HUD, true, false, 0.86, 0.11, HudAnchor.TOP_RIGHT, 108, 20)
            .addSetting(ModuleSetting.toggle("show_phase", "Show Day Phase", true)));

        add(new ShifterModule("saturation", "Hunger & Saturation", "Exact food level and hidden saturation readout",
            ModuleCategory.HUD, true, false, 0.015, 0.63, HudAnchor.BOTTOM_LEFT, 112, 20)
            .addSetting(ModuleSetting.toggle("show_ratio", "Show /20 Max", true)));

        add(new ShifterModule("health_bar", "Health & Absorption", "Numeric HP readout with golden absorption hearts bonus",
            ModuleCategory.PVP, true, false, 0.38, 0.82, HudAnchor.BOTTOM_CENTER, 114, 20)
            .addSetting(ModuleSetting.toggle("show_percent", "Show HP Percent", false)));

        add(new ShifterModule("item_counter", "Item Counter", "Live inventory counter for Arrows, Pearls, Gapples & Totems",
            ModuleCategory.PVP, true, false, 0.86, 0.56, HudAnchor.BOTTOM_RIGHT, 96, 20)
            .addSetting(ModuleSetting.choice("track_item", "Tracked Item", "arrows", "arrows", "pearls", "gapples", "totems")));

        add(new ShifterModule("target_hud", "Target HUD", "Shows name, live HP bar & distance of the entity you look at",
            ModuleCategory.PVP, true, false, 0.54, 0.56, HudAnchor.TOP_CENTER, 138, 36)
            .addSetting(ModuleSetting.toggle("show_distance", "Show Distance", true))
            .addSetting(ModuleSetting.toggle("show_bar", "Show Health Bar", true)));

        add(new ShifterModule("entity_count", "Entity Counter", "Live loaded entity count with lag-spike threshold color",
            ModuleCategory.RENDER, true, false, 0.86, 0.16, HudAnchor.TOP_RIGHT, 102, 20)
            .addSetting(ModuleSetting.slider("warn_threshold", "Warn Above", 150.0, 50.0, 500.0, 25.0)));

        add(new ShifterModule("light_level", "Light Level", "Block & sky light level at feet with mob-spawn risk alert",
            ModuleCategory.UTILITY, true, false, 0.86, 0.21, HudAnchor.TOP_RIGHT, 114, 20)
            .addSetting(ModuleSetting.toggle("show_warning", "Mob Spawn Alert", true)));

        add(new ShifterModule("stopwatch", "Stopwatch", "In-game speedrun & PvP match timer with tenths precision",
            ModuleCategory.UTILITY, true, false, 0.42, 0.11, HudAnchor.TOP_CENTER, 104, 20)
            .addSetting(ModuleSetting.toggle("running", "Timer Running", true))
            .addSetting(ModuleSetting.toggle("show_tenths", "Show Tenths", true)));

        add(new ShifterModule("fps_graph", "Frame Time Graph", "Real-time 60-frame frametime sparkline & average ms readout",
            ModuleCategory.HUD, true, false, 0.015, 0.52, HudAnchor.BOTTOM_LEFT, 128, 36)
            .addSetting(ModuleSetting.slider("target_ms", "Target Frame ms", 16.0, 4.0, 33.0, 2.0)));

        add(new ShifterModule("low_health_vignette", "Low Health Alert", "Subtle crimson screen-edge pulse when HP drops low",
            ModuleCategory.PVP, false, false, 0.50, 0.50, HudAnchor.TOP_CENTER, 0, 0)
            .addSetting(ModuleSetting.slider("threshold", "HP Threshold", 6.0, 2.0, 12.0, 1.0))
            .addSetting(ModuleSetting.slider("intensity", "Pulse Intensity", 0.45, 0.15, 0.85, 0.05)));

        add(new ShifterModule("hurt_indicator", "Combat Status", "Live time since last hit taken & active combat tag",
            ModuleCategory.PVP, true, false, 0.86, 0.26, HudAnchor.TOP_RIGHT, 106, 20)
            .addSetting(ModuleSetting.toggle("show_timer", "Show Seconds", true)));

        add(new ShifterModule("attack_cooldown", "Attack Cooldown", "Live melee swing charge bar (0-100% READY) for perfect crits",
            ModuleCategory.PVP, true, false, 0.44, 0.76, HudAnchor.BOTTOM_CENTER, 114, 26)
            .addSetting(ModuleSetting.toggle("show_percent", "Show Charge %", true))
            .addSetting(ModuleSetting.toggle("only_charging", "Hide When Ready", false)));

        add(new ShifterModule("xp_progress", "XP & Level", "Current XP level with live progress bar toward next level",
            ModuleCategory.HUD, true, false, 0.44, 0.86, HudAnchor.BOTTOM_CENTER, 112, 26)
            .addSetting(ModuleSetting.toggle("show_bar", "Show Progress Bar", true))
            .addSetting(ModuleSetting.toggle("show_percent", "Show Percentage", true)));

        add(new ShifterModule("chunk_coords", "Chunk & Region", "Live chunk coordinates, in-chunk offset & region file",
            ModuleCategory.UTILITY, true, false, 0.015, 0.46, HudAnchor.TOP_LEFT, 132, 20)
            .addSetting(ModuleSetting.toggle("show_relative", "Show In-Chunk Pos", true))
            .addSetting(ModuleSetting.toggle("show_region", "Show Region File", false)));

        add(new ShifterModule("player_count", "Online Players", "Live multiplayer server player count badge",
            ModuleCategory.UTILITY, true, false, 0.86, 0.31, HudAnchor.TOP_RIGHT, 96, 20)
            .addSetting(ModuleSetting.toggle("show_label", "Show Label", true)));

        add(new ShifterModule("air_supply", "Breath / Oxygen", "Underwater oxygen progress bar with low-air drowning alert",
            ModuleCategory.HUD, true, false, 0.44, 0.70, HudAnchor.BOTTOM_CENTER, 114, 26)
            .addSetting(ModuleSetting.toggle("always_show", "Always Show", false))
            .addSetting(ModuleSetting.slider("warn_percent", "Low Air Alert %", 35.0, 10.0, 70.0, 5.0)));

        add(new ShifterModule("held_item", "Held Item Info", "Active mainhand item name, enchant badge & durability bar",
            ModuleCategory.PVP, true, false, 0.38, 0.76, HudAnchor.BOTTOM_CENTER, 136, 26)
            .addSetting(ModuleSetting.toggle("show_durability", "Show Durability Bar", true))
            .addSetting(ModuleSetting.toggle("show_count", "Show Stack Count", true)));

        add(new ShifterModule("potion_counter", "Healing & Pots", "Live inventory count for Splash Pots, Soups, Rockets & Carrots",
            ModuleCategory.PVP, true, false, 0.86, 0.51, HudAnchor.BOTTOM_RIGHT, 104, 20)
            .addSetting(ModuleSetting.choice("track_type", "Tracked Item", "pots", "pots", "soups", "rockets", "carrots")));

        add(new ShifterModule("inventory_slots", "Inventory Space", "Live free/used inventory slots with full-bag warning color",
            ModuleCategory.UTILITY, true, false, 0.86, 0.46, HudAnchor.BOTTOM_RIGHT, 108, 20)
            .addSetting(ModuleSetting.toggle("show_free", "Show Free Slots", true))
            .addSetting(ModuleSetting.slider("warn_slots", "Warn Below Slots", 4.0, 1.0, 12.0, 1.0)));

        add(new ShifterModule("pitch_yaw", "Pitch & Yaw", "Precision camera Yaw & Pitch angles for parkour & speedruns",
            ModuleCategory.UTILITY, true, false, 0.015, 0.41, HudAnchor.TOP_LEFT, 138, 20)
            .addSetting(ModuleSetting.choice("decimals", "Decimal Places", "1", "0", "1", "2")));

        add(new ShifterModule("elytra_hud", "Elytra Flight", "Altitude, vertical climb rate & equipped Elytra durability bar",
            ModuleCategory.HUD, true, false, 0.82, 0.40, HudAnchor.TOP_RIGHT, 132, 26)
            .addSetting(ModuleSetting.toggle("always_show", "Show Without Elytra", false))
            .addSetting(ModuleSetting.toggle("show_durability", "Show Durability Bar", true)));

        add(new ShifterModule("cps_peak", "Peak CPS", "Tracks session peak LMB & RMB clicks per second",
            ModuleCategory.PVP, true, false, 0.015, 0.095, HudAnchor.TOP_LEFT, 116, 20)
            .addSetting(ModuleSetting.toggle("show_rmb_peak", "Include RMB Peak", true)));

        add(new ShifterModule("fps_stability", "FPS Stability", "Live 1% Low to FPS smoothness ratio & stutter health badge",
            ModuleCategory.RENDER, true, false, 0.015, 0.58, HudAnchor.BOTTOM_LEFT, 120, 20)
            .addSetting(ModuleSetting.toggle("show_ratio", "Show Smoothness %", true)));
    }

    private void add(ShifterModule m) {
        modules.put(m.id, m);
    }

    public Collection<ShifterModule> all() {
        return Collections.unmodifiableCollection(modules.values());
    }

    public ShifterModule get(String id) {
        return modules.get(id);
    }

    /**
     * Cached because hasHudWidget is final: the HUD render loop used to allocate a
     * fresh list (and copy up to 16 module references) on every single frame.
     * Read-only - callers must not mutate the returned list.
     */
    public List<ShifterModule> hudModules() {
        List<ShifterModule> out = this.hudCache;
        if (out == null) {
            out = new ArrayList<>();
            for (ShifterModule m : modules.values()) {
                if (m.hasHudWidget) out.add(m);
            }
            this.hudCache = out;
        }
        return out;
    }

    /**
     * Bounded key/value memo. While the Carbon Studio menu is open this runs on
     * every frame (sidebar counts + card grid + scroll clamping), and membership
     * depends only on (category, query) - module 'enabled' state is read live off
     * the module objects, so a cached list can never go stale. The map is capped
     * and swept so a long typing session cannot grow it.
     * Read-only - callers must not mutate the returned list.
     */
    public List<ShifterModule> filter(ModuleCategory category, String search) {
        String key = (category == null ? "*" : category.name()) + '\u0000' + (search == null ? "" : search);
        List<ShifterModule> hit = filterCache.get(key);
        if (hit != null) return hit;
        if (filterCache.size() >= FILTER_CACHE_MAX) filterCache.clear();
        List<ShifterModule> out = new ArrayList<>();
        for (ShifterModule m : modules.values()) {
            if (category != null && m.category != category) continue;
            if (!m.matchesSearch(search)) continue;
            out.add(m);
        }
        filterCache.put(key, out);
        return out;
    }

    public void applyPreset(String presetName) {
        Set<String> active = ProfilePresets.getPresetModules(presetName);
        if (active == null) return;
        for (ShifterModule m : modules.values()) {
            m.enabled = active.contains(m.id);
        }
    }

    public void resetAllLayouts() {
        for (ShifterModule m : modules.values()) {
            m.resetLayout();
        }
    }
}
