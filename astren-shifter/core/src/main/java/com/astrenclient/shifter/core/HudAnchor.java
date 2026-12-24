package com.astrenclient.shifter.core;

public enum HudAnchor {
    TOP_LEFT("top_left"),
    TOP_CENTER("top_center"),
    TOP_RIGHT("top_right"),
    BOTTOM_LEFT("bottom_left"),
    BOTTOM_CENTER("bottom_center"),
    BOTTOM_RIGHT("bottom_right");

    private final String id;

    HudAnchor(String id) {
        this.id = id;
    }

    public String id() { return id; }

    public static HudAnchor fromId(String id) {
        if (id == null) return TOP_LEFT;
        for (HudAnchor a : values()) {
            if (a.id.equalsIgnoreCase(id)) return a;
        }
        return TOP_LEFT;
    }
}
