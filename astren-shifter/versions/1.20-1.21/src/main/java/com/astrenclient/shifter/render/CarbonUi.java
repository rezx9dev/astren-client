package com.astrenclient.shifter.render;

import org.lwjgl.glfw.GLFW;

/**
 * Carbon Studio UI motion + input helpers.
 *
 * Everything here is pure primitive math: no allocation in the render loop and
 * no Minecraft API calls (LWJGL GLFW only), so the 26.4 and 1.20-1.21 source
 * trees behave identically.
 *
 * <p>The animation bank is a fixed-capacity open-addressed table. A key that is
 * seen for the first time is stored at its target value, so merely drawing a
 * widget never animates it; a value change on the next frame makes the stored
 * value ease toward the new target (hover highlight lerp, toggle thumb slide).
 */
final class CarbonUi {
    private static final int CAP = 128;

    private final long[] keys = new long[CAP];
    private final float[] vals = new float[CAP];
    private final boolean[] used = new boolean[CAP];

    CarbonUi() {}

    /** Stable 32+32 bit key for a single name (no concatenation, no allocation). */
    static long key(String a) {
        return key(a, "");
    }

    /** Stable key for (module id, control id). */
    static long key(String a, String b) {
        int ha = a == null ? 0 : a.hashCode();
        int hb = b == null ? 0 : b.hashCode();
        return ((long) ha << 32) | (hb & 0xFFFFFFFFL);
    }

    /**
     * Eased 0..1 progress for {@code k} toward {@code target}.
     * First sighting stores the target directly so nothing animates on open.
     *
     * @param dt frame delta in seconds (clamped by the caller)
     */
    float step(long k, boolean target, float dt) {
        int idx = (int) (k ^ (k >>> 32)) & (CAP - 1);
        float goal = target ? 1.0f : 0.0f;
        float speed = dt * 16.0f;
        if (speed > 1.0f) speed = 1.0f;
        for (int probe = 0; probe < 8; probe++) {
            int i = (idx + probe) & (CAP - 1);
            if (!used[i]) {
                used[i] = true;
                keys[i] = k;
                vals[i] = goal;
                return goal;
            }
            if (keys[i] == k) {
                float t = vals[i] + (goal - vals[i]) * speed;
                if (Math.abs(goal - t) < 0.01f) t = goal;
                vals[i] = t;
                return t;
            }
        }
        return goal;
    }

    /** True while the key is physically held (pure LWJGL, no Minecraft API). */
    static boolean keyHeld(int glfwKey) {
        long win = GLFW.glfwGetCurrentContext();
        if (win == 0L) return false;
        return GLFW.glfwGetKey(win, glfwKey) == GLFW.GLFW_PRESS;
    }

    static boolean shiftDown() {
        return keyHeld(GLFW.GLFW_KEY_LEFT_SHIFT) || keyHeld(GLFW.GLFW_KEY_RIGHT_SHIFT);
    }

    static boolean ctrlDown() {
        return keyHeld(GLFW.GLFW_KEY_LEFT_CONTROL) || keyHeld(GLFW.GLFW_KEY_RIGHT_CONTROL);
    }

    /** Display name for a keybind (null when the key has no readable name). */
    static String keyName(int key) {
        if (key >= GLFW.GLFW_KEY_A && key <= GLFW.GLFW_KEY_Z) return String.valueOf((char) ('A' + (key - GLFW.GLFW_KEY_A)));
        if (key >= GLFW.GLFW_KEY_0 && key <= GLFW.GLFW_KEY_9) return String.valueOf((char) ('0' + (key - GLFW.GLFW_KEY_0)));
        if (key >= GLFW.GLFW_KEY_F1 && key <= GLFW.GLFW_KEY_F12) return "F" + (key - GLFW.GLFW_KEY_F1 + 1);
        if (key >= GLFW.GLFW_KEY_KP_0 && key <= GLFW.GLFW_KEY_KP_9) return "KP" + (key - GLFW.GLFW_KEY_KP_0);
        switch (key) {
            case GLFW.GLFW_KEY_SPACE: return "SPACE";
            case GLFW.GLFW_KEY_TAB: return "TAB";
            case GLFW.GLFW_KEY_ENTER: return "ENTER";
            case GLFW.GLFW_KEY_BACKSPACE: return "BKSP";
            case GLFW.GLFW_KEY_INSERT: return "INS";
            case GLFW.GLFW_KEY_DELETE: return "DEL";
            case GLFW.GLFW_KEY_HOME: return "HOME";
            case GLFW.GLFW_KEY_END: return "END";
            case GLFW.GLFW_KEY_PAGE_UP: return "PGUP";
            case GLFW.GLFW_KEY_PAGE_DOWN: return "PGDN";
            case GLFW.GLFW_KEY_UP: return "UP";
            case GLFW.GLFW_KEY_DOWN: return "DOWN";
            case GLFW.GLFW_KEY_LEFT: return "LEFT";
            case GLFW.GLFW_KEY_RIGHT: return "RIGHT";
            case GLFW.GLFW_KEY_LEFT_SHIFT: return "LSHIFT";
            case GLFW.GLFW_KEY_RIGHT_SHIFT: return "RSHIFT";
            case GLFW.GLFW_KEY_LEFT_CONTROL: return "LCTRL";
            case GLFW.GLFW_KEY_RIGHT_CONTROL: return "RCTRL";
            case GLFW.GLFW_KEY_LEFT_ALT: return "LALT";
            case GLFW.GLFW_KEY_RIGHT_ALT: return "RALT";
            case GLFW.GLFW_KEY_COMMA: return ",";
            case GLFW.GLFW_KEY_PERIOD: return ".";
            case GLFW.GLFW_KEY_SLASH: return "/";
            case GLFW.GLFW_KEY_SEMICOLON: return ";";
            case GLFW.GLFW_KEY_APOSTROPHE: return "'";
            case GLFW.GLFW_KEY_LEFT_BRACKET: return "[";
            case GLFW.GLFW_KEY_RIGHT_BRACKET: return "]";
            case GLFW.GLFW_KEY_BACKSLASH: return "\\";
            case GLFW.GLFW_KEY_MINUS: return "-";
            case GLFW.GLFW_KEY_EQUAL: return "=";
            case GLFW.GLFW_KEY_GRAVE_ACCENT: return "`";
            default: return null;
        }
    }
}
