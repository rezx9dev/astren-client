package com.astrenclient.shifter.core;

import java.util.Arrays;

/**
 * Zero-allocation frame-time ring buffer computing live FPS, 1% Low, 0.1% Low,
 * frame-pacing jitter, and stability score with 100ms cached percentile evaluation
 * so high-FPS rendering never sorts the ring buffer 500+ times per second.
 */
public final class FpsTracker {
    private static final int CAPACITY = 256;
    private static final long CACHE_INTERVAL_NS = 100_000_000L; // 100ms

    private final long[] frameTimesNs = new long[CAPACITY];
    private final long[] scratchSorted = new long[CAPACITY];
    private int head = 0;
    private int count = 0;
    private long lastFrameNs = 0L;

    private long lastStatsComputeNs = 0L;
    private int cachedOnePercentLow = 0;
    private int cachedPointOnePercentLow = 0;
    private float cachedJitterMs = 0.0f;

    public void recordFrame() {
        recordFrame(System.nanoTime());
    }

    public void recordFrame(long nowNs) {
        if (lastFrameNs > 0L && nowNs > lastFrameNs) {
            long dt = nowNs - lastFrameNs;
            if (dt < 2_000_000_000L) { // ignore pause/alt-tab spikes > 2s
                frameTimesNs[head] = dt;
                head = (head + 1) & (CAPACITY - 1);
                if (count < CAPACITY) count++;
            }
        }
        lastFrameNs = nowNs;
    }

    public int getAverageFps() {
        if (count == 0) return 0;
        long sum = 0L;
        for (int i = 0; i < count; i++) sum += frameTimesNs[i];
        if (sum <= 0L) return 0;
        return (int) Math.round((count * 1_000_000_000.0) / sum);
    }

    private void refreshPercentilesIfNeeded() {
        if (count < 10) {
            int avg = getAverageFps();
            cachedOnePercentLow = avg;
            cachedPointOnePercentLow = avg;
            cachedJitterMs = 0.0f;
            return;
        }
        long now = System.nanoTime();
        if (count >= 16 && lastStatsComputeNs > 0L && (now - lastStatsComputeNs) < CACHE_INTERVAL_NS) {
            return;
        }
        lastStatsComputeNs = now;
        System.arraycopy(frameTimesNs, 0, scratchSorted, 0, count);
        Arrays.sort(scratchSorted, 0, count);

        int p99Idx = Math.min(count - 1, (int) Math.floor(count * 0.99));
        long p99Ns = scratchSorted[p99Idx];
        cachedOnePercentLow = p99Ns > 0L ? (int) Math.round(1_000_000_000.0 / p99Ns) : 0;

        int p999Idx = count - 1;
        long p999Ns = scratchSorted[p999Idx];
        cachedPointOnePercentLow = p999Ns > 0L ? (int) Math.round(1_000_000_000.0 / p999Ns) : 0;

        long medianNs = scratchSorted[count / 2];
        cachedJitterMs = Math.max(0.0f, (p99Ns - medianNs) / 1_000_000.0f);
    }

    public int getOnePercentLowFps() {
        refreshPercentilesIfNeeded();
        return cachedOnePercentLow;
    }

    public int getPointOnePercentLowFps() {
        refreshPercentilesIfNeeded();
        return cachedPointOnePercentLow;
    }

    /** Difference in ms between 99th-percentile frame time and median frame time (lower = smoother). */
    public float getFrameJitterMs() {
        refreshPercentilesIfNeeded();
        return cachedJitterMs;
    }

    /** Frame-pacing stability score from 0 to 100% (100% = rock-solid frametimes). */
    public int getStabilityPercent() {
        if (count == 0) return 100;
        float avgMs = getAverageFrameMs();
        if (avgMs <= 0.001f) return 100;
        float jitter = getFrameJitterMs();
        float ratio = Math.min(1.0f, Math.max(0.0f, jitter / (avgMs * 2.0f)));
        return Math.max(0, Math.min(100, Math.round((1.0f - ratio) * 100.0f)));
    }

    /** Zero-allocation getter for the frame-time sparkline (0 = newest sample). */
    public float getRecentFrameMs(int ageFromNewest) {
        if (count == 0 || ageFromNewest < 0 || ageFromNewest >= count) return 0.0f;
        int idx = (head - 1 - ageFromNewest) & (CAPACITY - 1);
        return frameTimesNs[idx] / 1_000_000.0f;
    }

    /** Zero-allocation batch copy of newest frame times (oldest->newest) into caller buffer. */
    public int copyFrameTimeHistoryMs(float[] dst) {
        if (dst == null || dst.length == 0 || count == 0) return 0;
        int n = Math.min(count, dst.length);
        for (int i = 0; i < n; i++) {
            int age = n - 1 - i;
            int idx = (head - 1 - age) & (CAPACITY - 1);
            dst[i] = frameTimesNs[idx] / 1_000_000.0f;
        }
        return n;
    }

    public float getAverageFrameMs() {
        if (count == 0) return 0.0f;
        int n = Math.min(count, 60);
        long sum = 0L;
        for (int i = 0; i < n; i++) {
            int idx = (head - 1 - i) & (CAPACITY - 1);
            sum += frameTimesNs[idx];
        }
        return (sum / (float) n) / 1_000_000.0f;
    }

    public void reset() {
        Arrays.fill(frameTimesNs, 0L);
        head = 0;
        count = 0;
        lastFrameNs = 0L;
        lastStatsComputeNs = 0L;
        cachedOnePercentLow = 0;
        cachedPointOnePercentLow = 0;
        cachedJitterMs = 0.0f;
    }
}
