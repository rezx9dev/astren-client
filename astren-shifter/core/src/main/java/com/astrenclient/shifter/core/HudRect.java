package com.astrenclient.shifter.core;

/**
 * Axis-aligned screen-space bounding rectangle for a HUD widget.
 */
public final class HudRect {
    public int x;
    public int y;
    public int width;
    public int height;

    public HudRect(int x, int y, int width, int height) {
        this.x = x;
        this.y = y;
        this.width = Math.max(1, width);
        this.height = Math.max(1, height);
    }

    public boolean contains(double px, double py) {
        return px >= x && px <= (x + width) && py >= y && py <= (y + height);
    }

    public int centerX() { return x + (width / 2); }
    public int centerY() { return y + (height / 2); }
    public int right() { return x + width; }
    public int bottom() { return y + height; }
}
