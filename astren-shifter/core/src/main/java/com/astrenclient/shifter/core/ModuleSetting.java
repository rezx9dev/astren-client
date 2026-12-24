package com.astrenclient.shifter.core;

/**
 * Typed per-module setting (Toggle, Slider, Choice, Keybind) for the Carbon Studio Settings Drawer.
 */
public final class ModuleSetting {
    public enum Kind { TOGGLE, SLIDER, CHOICE, KEYBIND }

    public final String key;
    public final String label;
    public final Kind kind;
    public final Object defaultValue;
    public final double min;
    public final double max;
    public final double step;
    public final String[] choices;

    private Object value;

    private ModuleSetting(String key, String label, Kind kind, Object defaultValue, double min, double max, double step, String[] choices) {
        this.key = key;
        this.label = label;
        this.kind = kind;
        this.defaultValue = defaultValue;
        this.min = min;
        this.max = max;
        this.step = step;
        this.choices = choices;
        this.value = defaultValue;
    }

    public static ModuleSetting toggle(String key, String label, boolean def) {
        return new ModuleSetting(key, label, Kind.TOGGLE, def, 0, 1, 1, null);
    }

    public static ModuleSetting slider(String key, String label, double def, double min, double max, double step) {
        return new ModuleSetting(key, label, Kind.SLIDER, def, min, max, step, null);
    }

    public static ModuleSetting choice(String key, String label, String def, String... choices) {
        return new ModuleSetting(key, label, Kind.CHOICE, def, 0, 0, 0, choices);
    }

    public static ModuleSetting keybind(String key, String label, String def) {
        return new ModuleSetting(key, label, Kind.KEYBIND, def, 0, 0, 0, null);
    }

    public Object value() { return value; }
    public boolean asBool() { return value instanceof Boolean b && b; }
    public double asDouble() { return value instanceof Number n ? n.doubleValue() : 0.0; }
    public int asInt() { return (int) Math.round(asDouble()); }
    public String asString() { return String.valueOf(value); }

    public void setBool(boolean v) {
        if (kind == Kind.TOGGLE) this.value = v;
    }

    public void setDouble(double v) {
        if (kind == Kind.SLIDER && !Double.isNaN(v) && !Double.isInfinite(v)) {
            double clamped = Math.max(min, Math.min(max, v));
            if (step > 0) {
                clamped = Math.round(clamped / step) * step;
                clamped = Math.max(min, Math.min(max, clamped));
            }
            this.value = Math.round(clamped * 1000.0) / 1000.0;
        }
    }

    public void setString(String s) {
        if (s == null) return;
        if (kind == Kind.CHOICE && choices != null) {
            for (String c : choices) {
                if (c.equalsIgnoreCase(s.trim())) {
                    this.value = c;
                    return;
                }
            }
        } else if (kind == Kind.KEYBIND) {
            String clean = s.trim().toUpperCase();
            if (!clean.isEmpty() && clean.length() <= 24) {
                this.value = clean;
            }
        }
    }

    public void cycleChoice() {
        if (kind != Kind.CHOICE || choices == null || choices.length == 0) return;
        String cur = asString();
        for (int i = 0; i < choices.length; i++) {
            if (choices[i].equalsIgnoreCase(cur)) {
                this.value = choices[(i + 1) % choices.length];
                return;
            }
        }
        this.value = choices[0];
    }

    public void reset() {
        this.value = this.defaultValue;
    }
}
