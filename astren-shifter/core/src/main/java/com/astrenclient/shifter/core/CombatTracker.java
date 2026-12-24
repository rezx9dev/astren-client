package com.astrenclient.shifter.core;

/**
 * Zero-allocation PvP combat metrics tracker (Reach distance, Average Reach,
 * Combo hit streak, Best Session Combo, and Critical Hit counter).
 */
public final class CombatTracker {
    private double lastReachBlocks = 0.0;
    private double totalReachBlocks = 0.0;
    private int reachSamples = 0;
    private long lastReachMs = 0L;
    private int comboCount = 0;
    private int bestCombo = 0;
    private int hitCount = 0;
    private int critCount = 0;
    private int lastTargetEntityId = -1;
    private long lastHitMs = 0L;
    private long lastDamageMs = 0L;

    public void recordAttackHit(int targetEntityId, double distanceBlocks, long nowMs) {
        hitCount++;
        if (distanceBlocks > 0.0 && distanceBlocks <= 8.0) {
            this.lastReachBlocks = distanceBlocks;
            this.totalReachBlocks += distanceBlocks;
            this.reachSamples++;
            this.lastReachMs = nowMs;
        }
        if (targetEntityId == lastTargetEntityId && (nowMs - lastHitMs) <= 3500L) {
            comboCount++;
        } else {
            lastTargetEntityId = targetEntityId;
            comboCount = 1;
        }
        if (comboCount > bestCombo) {
            bestCombo = comboCount;
        }
        lastHitMs = nowMs;
    }

    public void recordCritHit() {
        critCount++;
    }

    public void recordDamageTaken() {
        comboCount = 0;
        lastDamageMs = System.currentTimeMillis();
    }

    public long getLastDamageMs() {
        return lastDamageMs;
    }

    public double getActiveReach(long nowMs, double decaySeconds) {
        long decayMs = Math.max(500L, Math.round(decaySeconds * 1000.0));
        if (lastReachMs == 0L || (nowMs - lastReachMs) > decayMs) {
            return 0.0;
        }
        return lastReachBlocks;
    }

    public double getAverageReach() {
        return reachSamples > 0 ? (totalReachBlocks / reachSamples) : 0.0;
    }

    public int getActiveCombo(long nowMs, double timeoutSeconds) {
        long timeoutMs = Math.max(1000L, Math.round(timeoutSeconds * 1000.0));
        if (lastHitMs == 0L || (nowMs - lastHitMs) > timeoutMs) {
            comboCount = 0;
            return 0;
        }
        return comboCount;
    }

    public int getBestCombo() {
        return bestCombo;
    }

    public int getHitCount() {
        return hitCount;
    }

    public int getCritCount() {
        return critCount;
    }

    public void reset() {
        lastReachBlocks = 0.0;
        totalReachBlocks = 0.0;
        reachSamples = 0;
        lastReachMs = 0L;
        comboCount = 0;
        bestCombo = 0;
        hitCount = 0;
        critCount = 0;
        lastTargetEntityId = -1;
        lastHitMs = 0L;
        lastDamageMs = 0L;
    }
}
