package com.astrenclient.shifter.core;

public enum ModuleCategory {
    HUD("hud", "HUD"),
    PVP("pvp", "PvP"),
    RENDER("render", "Render"),
    UTILITY("utility", "Utility");

    private final String id;
    private final String displayName;

    ModuleCategory(String id, String displayName) {
        this.id = id;
        this.displayName = displayName;
    }

    public String id() { return id; }
    public String displayName() { return displayName; }
}
