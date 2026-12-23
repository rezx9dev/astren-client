package com.astrenclient.shifter.modules;

/**
 * Exponential smooth camera zoom controller with scroll-wheel sensitivity.
 * Zero allocations per frame.
 */
public final class ZoomController {
    private boolean zooming = false;
    private float targetMultiplier = 0.25f;
    private float currentMultiplier = 1.0f;

    public void setZooming(boolean active) {
        this.zooming = active;
    }

    public boolean isZooming() {
        return zooming;
    }

    public void adjustScroll(double verticalDelta) {
        if (!zooming) return;
        if (verticalDelta > 0) {
            targetMultiplier = Math.max(0.08f, targetMultiplier * 0.85f);
        } else if (verticalDelta < 0) {
            targetMultiplier = Math.min(0.65f, targetMultiplier * 1.15f);
        }
    }

    public void resetZoomLevel() {
        targetMultiplier = 0.25f;
    }

    public float tickSmooth(float deltaSeconds) {
        float goal = zooming ? targetMultiplier : 1.0f;
        float speed = Math.min(1.0f, Math.max(0.05f, deltaSeconds * 14.0f));
        currentMultiplier += (goal - currentMultiplier) * speed;
        if (Math.abs(goal - currentMultiplier) < 0.002f) {
            currentMultiplier = goal;
        }
        return currentMultiplier;
    }

    public double applyToFov(double baseFov, float deltaSeconds) {
        return baseFov * tickSmooth(deltaSeconds);
    }

    public float sensitivityScale() {
        return zooming ? Math.max(0.25f, currentMultiplier) : 1.0f;
    }
}
