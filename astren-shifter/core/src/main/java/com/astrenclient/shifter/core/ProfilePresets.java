package com.astrenclient.shifter.core;

import java.util.*;

/**
 * 7 curated AstrenShifter presets synced 1:1 with launcher/shifter_manager.py.
 */
public final class ProfilePresets {
    private static final Map<String, Set<String>> PRESETS = new LinkedHashMap<>();

    static {
        PRESETS.put("pvp", Set.of("fps", "cps", "cps_peak", "keystrokes", "ping", "armor", "reach", "combo", "attack_cooldown", "target_hud", "togglesprint", "zoom", "fullbright", "crosshair"));
        PRESETS.put("esports", Set.of("fps", "fps_stability", "cps", "keystrokes", "ping", "armor", "togglesprint", "crosshair"));
        PRESETS.put("bedwars", Set.of("fps", "cps", "keystrokes", "ping", "armor", "potions", "direction", "held_item", "inventory_slots", "togglesprint", "zoom", "fullbright", "freelook"));
        PRESETS.put("crystal", Set.of("fps", "cps", "ping", "armor", "potions", "potion_counter", "combo", "low_health_vignette", "hurt_indicator", "scoreboard", "togglesprint", "fullbright", "crosshair"));
        PRESETS.put("fps", Set.of("fps", "fps_stability", "fps_graph", "memory", "fullbright", "togglesprint"));
        PRESETS.put("survival", Set.of("fps", "coords", "direction", "clock", "armor", "potions", "xp_progress", "air_supply", "elytra_hud", "saturation", "zoom", "fullbright", "timechanger"));
        PRESETS.put("minimal", Set.of("fps", "togglesprint", "zoom"));
    }

    private ProfilePresets() {}

    public static Set<String> getPresetModules(String name) {
        if (name == null) return null;
        return PRESETS.get(name.trim().toLowerCase(Locale.ROOT));
    }

    public static Set<String> presetNames() {
        return Collections.unmodifiableSet(PRESETS.keySet());
    }
}
