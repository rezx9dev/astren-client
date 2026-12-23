package com.astrenclient.shifter.render;

import com.mojang.blaze3d.platform.InputConstants;
import net.minecraft.client.Minecraft;

/**
 * Carbon Studio UI motion + SDL3 input helpers (Minecraft 26.4+).
 * Uses InputConstants (SDL3) with zero GLFW dependency.
 */
final class CarbonUi {
    private static final int CAP = 128;

    private final long[] keys = new long[CAP];
    private final float[] vals = new float[CAP];
    private final boolean[] used = new boolean[CAP];

    CarbonUi() {}

    static long key(String a) {
        return key(a, "");
    }

    static long key(String a, String b) {
        int ha = a == null ? 0 : a.hashCode();
        int hb = b == null ? 0 : b.hashCode();
        return ((long) ha << 32) | (hb & 0xFFFFFFFFL);
    }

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

    /** True while the key is physically held via Minecraft 26.4 SDL3 InputConstants. */
    static boolean keyHeld(int keyCode) {
        try {
            Minecraft mc = Minecraft.getInstance();
            if (mc == null || mc.getWindow() == null) return false;
            return InputConstants.isKeyDown(mc.getWindow(), keyCode);
        } catch (Throwable ignored) {
            return false;
        }
    }

    static boolean shiftDown() {
        return keyHeld(InputConstants.KEY_LSHIFT) || keyHeld(InputConstants.KEY_RSHIFT);
    }

    static boolean ctrlDown() {
        return keyHeld(InputConstants.KEY_LCONTROL) || keyHeld(InputConstants.KEY_RCONTROL);
    }

    /** Display name for an SDL3 InputConstants keybind (null when unknown). */
    static String keyName(int key) {
        if (key == InputConstants.KEY_A) return "A";
        if (key == InputConstants.KEY_B) return "B";
        if (key == InputConstants.KEY_C) return "C";
        if (key == InputConstants.KEY_D) return "D";
        if (key == InputConstants.KEY_E) return "E";
        if (key == InputConstants.KEY_F) return "F";
        if (key == InputConstants.KEY_G) return "G";
        if (key == InputConstants.KEY_H) return "H";
        if (key == InputConstants.KEY_I) return "I";
        if (key == InputConstants.KEY_J) return "J";
        if (key == InputConstants.KEY_K) return "K";
        if (key == InputConstants.KEY_L) return "L";
        if (key == InputConstants.KEY_M) return "M";
        if (key == InputConstants.KEY_N) return "N";
        if (key == InputConstants.KEY_O) return "O";
        if (key == InputConstants.KEY_P) return "P";
        if (key == InputConstants.KEY_Q) return "Q";
        if (key == InputConstants.KEY_R) return "R";
        if (key == InputConstants.KEY_S) return "S";
        if (key == InputConstants.KEY_T) return "T";
        if (key == InputConstants.KEY_U) return "U";
        if (key == InputConstants.KEY_V) return "V";
        if (key == InputConstants.KEY_W) return "W";
        if (key == InputConstants.KEY_X) return "X";
        if (key == InputConstants.KEY_Y) return "Y";
        if (key == InputConstants.KEY_Z) return "Z";
        if (key == InputConstants.KEY_0) return "0";
        if (key == InputConstants.KEY_1) return "1";
        if (key == InputConstants.KEY_2) return "2";
        if (key == InputConstants.KEY_3) return "3";
        if (key == InputConstants.KEY_4) return "4";
        if (key == InputConstants.KEY_5) return "5";
        if (key == InputConstants.KEY_6) return "6";
        if (key == InputConstants.KEY_7) return "7";
        if (key == InputConstants.KEY_8) return "8";
        if (key == InputConstants.KEY_9) return "9";
        if (key == InputConstants.KEY_F1) return "F1";
        if (key == InputConstants.KEY_F2) return "F2";
        if (key == InputConstants.KEY_F3) return "F3";
        if (key == InputConstants.KEY_F4) return "F4";
        if (key == InputConstants.KEY_F5) return "F5";
        if (key == InputConstants.KEY_F6) return "F6";
        if (key == InputConstants.KEY_F7) return "F7";
        if (key == InputConstants.KEY_F8) return "F8";
        if (key == InputConstants.KEY_F9) return "F9";
        if (key == InputConstants.KEY_F10) return "F10";
        if (key == InputConstants.KEY_F11) return "F11";
        if (key == InputConstants.KEY_F12) return "F12";
        if (key == InputConstants.KEY_SPACE) return "SPACE";
        if (key == InputConstants.KEY_TAB) return "TAB";
        if (key == InputConstants.KEY_RETURN) return "ENTER";
        if (key == InputConstants.KEY_BACKSPACE) return "BKSP";
        if (key == InputConstants.KEY_INSERT) return "INS";
        if (key == InputConstants.KEY_DELETE) return "DEL";
        if (key == InputConstants.KEY_HOME) return "HOME";
        if (key == InputConstants.KEY_END) return "END";
        if (key == InputConstants.KEY_PAGEUP) return "PGUP";
        if (key == InputConstants.KEY_PAGEDOWN) return "PGDN";
        if (key == InputConstants.KEY_UP) return "UP";
        if (key == InputConstants.KEY_DOWN) return "DOWN";
        if (key == InputConstants.KEY_LEFT) return "LEFT";
        if (key == InputConstants.KEY_RIGHT) return "RIGHT";
        if (key == InputConstants.KEY_LSHIFT) return "LSHIFT";
        if (key == InputConstants.KEY_RSHIFT) return "RSHIFT";
        if (key == InputConstants.KEY_LCONTROL) return "LCTRL";
        if (key == InputConstants.KEY_RCONTROL) return "RCTRL";
        if (key == InputConstants.KEY_LALT) return "LALT";
        if (key == InputConstants.KEY_RALT) return "RALT";
        if (key == InputConstants.KEY_COMMA) return ",";
        if (key == InputConstants.KEY_PERIOD) return ".";
        if (key == InputConstants.KEY_SLASH) return "/";
        if (key == InputConstants.KEY_SEMICOLON) return ";";
        if (key == InputConstants.KEY_APOSTROPHE) return "'";
        if (key == InputConstants.KEY_LBRACKET) return "[";
        if (key == InputConstants.KEY_RBRACKET) return "]";
        if (key == InputConstants.KEY_BACKSLASH) return "\\";
        if (key == InputConstants.KEY_MINUS) return "-";
        if (key == InputConstants.KEY_EQUALS) return "=";
        if (key == InputConstants.KEY_GRAVE) return "`";
        return null;
    }
}
