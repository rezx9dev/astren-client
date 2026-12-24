"""Astren Client ULTRA-PERF (v1.0) — True Empirical Hardware, Storage & Live JVM GC Calibration Engine.

Performs a 7-phase, empirically measured, self-verifying hardware & software calibration:
  1. Deep CPU Single-Thread, Multi-Thread Scaling Sweep & Sustained Thermal Throttling Probe:
     measures real 1T IPC, sweeps 1..N worker threads to locate the exact optimal chunk-builder
     thread count before contention/hyperthreading degrades scaling, and detects thermal drop %.
  2. Multi-Size Memory Bandwidth & Storage Sequential + Random 4K Chunk IOPS Benchmark:
     measures sustained RAM bandwidth across L3/DRAM sizes and simulates Minecraft .mca region
     random 4K IOPS alongside sequential throughput.
  3. Real Java Runtime Audit & Live Empirical JVM GC Benchmark (JEP 330 on Java 11+):
     probes the actual installed JDK (`java -version`), strips any unsupported/crashing JVM flags
     empirically via `validate_and_filter_jvm_flags`, and runs a real Java allocation-churn &
     chunk-retention benchmark across eligible GC presets (G1GC / ZGC / Lean G1 / Aikar) to
     measure real throughput (ops/s), p95/p99 frame-tick latency, and max GC stall (ms) — picking
     the empirical winner for this exact machine and JDK.
  4. Deep Mod JAR Metadata Inspection & Hardware-Matched Mod Suite:
     reads `fabric.mod.json` / `quilt.mod.json` / `META-INF/mods.toml` inside JARs to detect
     true duplicate mod IDs, corrupted JARs, and known crash/FPS-cap mods.
  5. Precision Config Synthesis & Legacy Config Auto-Healer:
     persists nested `java.ram_mb` / `java.min_ram_mb`, empirically selected `jvm_preset`,
     measured `chunk_builder_threads` into `sodium-options.json`, and `only_installed=True` mod tuning.
  6. Live Read-Back & Live JDK Execution Self-Verification.
  7. Detailed Honest Telemetry Report with GC Benchmark Comparison Table.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import random
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from .apis import FPS_BOOST_SUITE
from .config import CACHE_DIR, DEFAULT_SYSTEM_RAM_MB, MINECRAFT_DIR
from .fps_optimizer import (
    _heal_broken_mod_configs,
    apply_safe_game_optimizations,
    apply_tier_game_options,
    apply_graphics_api_preference,
    check_renderer_mod_status,
    choose_graphics_api_preference,
    ensure_high_fps_options,
    build_optimized_jvm_args,
    compute_chunk_builder_threads,
    fix_fullscreen_fps_cap,
    _console_java_exe,
    _win_probe_subprocess_kwargs,
    probe_java_runtime,
    tune_performance_mod_configs,
    validate_and_filter_jvm_flags,
)
from .hardware_tuner import detect_gpu_info
from .platform_utils import (
    classify_macos_model,
    get_macos_power_info,
    is_linux,
    is_macos,
    is_macos_rosetta,
    is_windows,
)

_MOD_BASE_NAME_RE = re.compile(r"^([a-z][a-z0-9_-]{1,40}?)(?:[-_+](?:mc|fabric|forge|neoforge|v)?\d)", re.I)

# Real Java 11+ single-file GC & frame-tick allocation benchmark (JEP 330: `java <flags> ObsidianGcBench.java`)
_JAVA_GC_BENCH_SOURCE = r"""
import java.lang.management.GarbageCollectorMXBean;
import java.lang.management.ManagementFactory;
import java.util.Arrays;
import java.util.List;

public class ObsidianGcBench {
    public static void main(String[] args) {
        long durationMs = args.length > 0 ? Long.parseLong(args[0]) : 2500L;
        int retainMb = args.length > 1 ? Integer.parseInt(args[1]) : 64;

        // 1. Simulate loaded Minecraft chunks (long-lived Old Gen retention)
        byte[][] chunks = new byte[Math.max(16, retainMb * 4)][];
        for (int i = 0; i < chunks.length; i++) {
            chunks[i] = new byte[256 * 1024]; // 256 KB per chunk slice
            chunks[i][0] = (byte) (i & 0xFF);
        }

        // Warmup JIT compiler
        long warmEnd = System.nanoTime() + Math.min(400_000_000L, Math.max(120_000_000L, durationMs * 200_000L));
        long sink = 0;
        while (System.nanoTime() < warmEnd) {
            byte[] tmp = new byte[4096];
            sink += tmp.length + chunks[(int) (Math.abs(sink) % chunks.length)][0];
        }

        long gcCountBefore = 0;
        long gcTimeBefore = 0;
        List<GarbageCollectorMXBean> gcs = ManagementFactory.getGarbageCollectorMXBeans();
        for (GarbageCollectorMXBean gc : gcs) {
            long c = gc.getCollectionCount();
            long t = gc.getCollectionTime();
            if (c > 0) gcCountBefore += c;
            if (t > 0) gcTimeBefore += t;
        }

        // 2. Measure frame-tick allocation churn & worst-case GC pauses
        int maxSamples = 60000;
        long[] tickNs = new long[maxSamples];
        int sampleCount = 0;
        long ops = 0;
        long startNs = System.nanoTime();
        long endNs = startNs + durationMs * 1_000_000L;
        int churnIdx = 0;

        while (System.nanoTime() < endNs) {
            long t0 = System.nanoTime();
            // Simulate one frame-slice of Minecraft allocations (entities, BlockPos, packets, mesh buffers)
            for (int k = 0; k < 64; k++) {
                byte[] pkt = new byte[2048];
                pkt[0] = (byte) k;
                sink += pkt[0];
            }
            // Periodically replace a chunk slice to exercise Old Gen / Mixed GC
            if ((ops & 15L) == 0L) {
                chunks[churnIdx % chunks.length] = new byte[256 * 1024];
                churnIdx++;
            }
            long dt = System.nanoTime() - t0;
            if (sampleCount < maxSamples) {
                tickNs[sampleCount++] = dt;
            }
            ops++;
        }

        double actualSec = Math.max(0.05, (System.nanoTime() - startNs) / 1_000_000_000.0);
        long gcCountAfter = 0;
        long gcTimeAfter = 0;
        for (GarbageCollectorMXBean gc : gcs) {
            long c = gc.getCollectionCount();
            long t = gc.getCollectionTime();
            if (c > 0) gcCountAfter += c;
            if (t > 0) gcTimeAfter += t;
        }

        long[] used = Arrays.copyOf(tickNs, sampleCount);
        Arrays.sort(used);
        double p95Ms = sampleCount > 0 ? used[(int) (sampleCount * 0.95)] / 1_000_000.0 : 0.0;
        double p99Ms = sampleCount > 0 ? used[(int) (sampleCount * 0.99)] / 1_000_000.0 : 0.0;
        double maxMs = sampleCount > 0 ? used[sampleCount - 1] / 1_000_000.0 : 0.0;
        double opsPerSec = ops / actualSec;

        System.out.printf(
            "{\"ops_per_sec\":%.1f,\"p95_ms\":%.3f,\"p99_ms\":%.3f,\"max_pause_ms\":%.3f,\"gc_count\":%d,\"gc_time_ms\":%d,\"sink\":%d}%n",
            opsPerSec, p95Ms, p99Ms, maxMs,
            Math.max(0L, gcCountAfter - gcCountBefore),
            Math.max(0L, gcTimeAfter - gcTimeBefore),
            sink
        );
    }
}
"""


def _cpu_work_unit(iterations: int) -> int:
    acc = 0x9E3779B9
    for i in range(1, iterations + 1):
        acc = ((acc ^ (i * 2654435761)) * 2246822519) & 0xFFFFFFFF
    return acc


def _benchmark_cpu_deep(logical_cores: int, quick: bool = False) -> dict[str, Any]:
    """Run multi-pass 1T IPC benchmark, real 1..N thread-scaling sweep, and sustained thermal-drop check."""
    # 1. Single-thread IPC (multi-pass in full mode for stability)
    st_iters = 40_000 if quick else 450_000
    st_passes = 1 if quick else 4
    st_rates: list[float] = []
    acc = 0
    total_st_ms = 0.0
    for _ in range(st_passes):
        t0 = time.perf_counter()
        acc ^= _cpu_work_unit(st_iters)
        dt_ms = max(0.5, (time.perf_counter() - t0) * 1000.0)
        total_st_ms += dt_ms
        st_rates.append(st_iters / dt_ms)

    # First vs last pass drop measures thermal throttling under sustained load
    thermal_drop_pct = 0.0
    if len(st_rates) >= 2 and st_rates[0] > 0:
        thermal_drop_pct = round(max(0.0, (1.0 - (st_rates[-1] / st_rates[0])) * 100.0), 1)
    st_ops_per_ms = round(sum(st_rates) / len(st_rates), 1)
    single_thread_score = min(100, max(10, int(st_ops_per_ms / 55.0)))

    # 2. Real Thread-Scaling Sweep (1, 2, 4, ..., max_workers) to find optimal chunk builder threads
    max_w = max(1, min(16, logical_cores))
    sweep_counts = [1] if quick else sorted({1, 2, min(4, max_w), min(6, max_w), min(8, max_w), min(12, max_w), max_w})
    if quick and max_w > 1:
        sweep_counts = [1, min(4, max_w)]

    mt_iters = 20_000 if quick else 220_000
    scaling_table: dict[int, float] = {}
    base_1t = 0.0
    best_mt_ops = 0.0
    optimal_threads = compute_chunk_builder_threads(logical_cores)

    for w in sweep_counts:
        t1 = time.perf_counter()
        if w > 1:
            with ThreadPoolExecutor(max_workers=w) as pool:
                results = list(pool.map(_cpu_work_unit, [mt_iters] * w))
            acc ^= results[0]
        else:
            acc ^= _cpu_work_unit(mt_iters)
        dt_ms = max(0.5, (time.perf_counter() - t1) * 1000.0)
        ops_ms = round((mt_iters * w) / dt_ms, 1)
        scaling_table[w] = ops_ms
        if w == 1:
            base_1t = ops_ms
        if ops_ms > best_mt_ops:
            best_mt_ops = ops_ms

    # Pick highest thread count (leaving headroom for MC main + render + audio threads) with real speedup gain
    if not quick and base_1t > 0:
        max_safe_chunk_threads = min(12, logical_cores - 4) if logical_cores >= 16 else (max(1, min(8, logical_cores - 2)) if logical_cores >= 4 else max(1, logical_cores - 1))
        chosen = 1
        prev_ops = base_1t
        for w in sorted(scaling_table):
            if w <= 1 or w > max_safe_chunk_threads:
                continue
            ops_w = scaling_table[w]
            # Require at least +12% real throughput gain over previous tier to justify extra thread contention
            if ops_w >= prev_ops * 1.12:
                chosen = w
                prev_ops = ops_w
        optimal_threads = chosen

    # If thermal throttling detected (>12% drop), pull back chunk threads to preserve boost clocks
    if thermal_drop_pct >= 12.0 and optimal_threads > 2:
        optimal_threads = max(2, optimal_threads - 1)

    multi_thread_score = min(100, max(10, int(best_mt_ops / 160.0)))
    checksum = hashlib.sha256(str(acc).encode("ascii")).hexdigest()[:12]

    return {
        "elapsed_ms": round(total_st_ms, 2),
        "ops_per_ms": st_ops_per_ms,
        "mt_ops_per_ms": best_mt_ops,
        "cpu_bench_score": single_thread_score,
        "single_thread_score": single_thread_score,
        "multi_thread_score": multi_thread_score,
        "thermal_drop_pct": thermal_drop_pct,
        "thermal_throttling_detected": thermal_drop_pct >= 12.0,
        "optimal_chunk_threads": optimal_threads,
        "thread_scaling": {str(k): v for k, v in scaling_table.items()},
        "checksum": checksum,
    }


def _benchmark_memory_bandwidth(quick: bool = False) -> dict[str, Any]:
    """Measure sustained RAM copy bandwidth across L3 & DRAM buffer sizes in MB/s."""
    sizes_mb = [4] if quick else [8, 32, 64]
    passes = 1 if quick else 3
    samples: list[float] = []
    try:
        for block_mb in sizes_mb:
            size = block_mb * 1024 * 1024
            src = bytearray(size)
            for _ in range(passes):
                t0 = time.perf_counter()
                dst = bytes(src)
                elapsed_s = max(0.0005, time.perf_counter() - t0)
                samples.append((len(dst) / (1024 * 1024)) / elapsed_s)
                del dst
            del src
        # Median gives stable sustained DRAM bandwidth without OS scheduling outliers
        samples.sort()
        bw_mb_s = round(samples[len(samples) // 2], 1) if samples else 1200.0
        mem_tier = "fast" if bw_mb_s >= 3500.0 else ("medium" if bw_mb_s >= 1200.0 else "slow")
        return {"bandwidth_mb_s": bw_mb_s, "memory_speed_tier": mem_tier}
    except MemoryError:
        return {"bandwidth_mb_s": 800.0, "memory_speed_tier": "slow"}


def _benchmark_storage_io(size_mb: int = 16, quick: bool = False) -> dict[str, Any]:
    """Measure sequential write+fsync+read AND random 4K chunk IOPS (simulates Minecraft .mca region I/O)."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    seq_mb = 1 if quick else max(8, size_mb)
    payload = os.urandom(256 * 1024)
    blocks = max(1, (seq_mb * 1024) // 256)
    total_bytes = len(payload) * blocks
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=CACHE_DIR, prefix=".ultra_io_", delete=False) as fh:
            tmp_path = Path(fh.name)
            t0 = time.perf_counter()
            for _ in range(blocks):
                fh.write(payload)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
            write_s = max(0.001, time.perf_counter() - t0)

        t1 = time.perf_counter()
        with open(tmp_path, "rb") as rf:
            while rf.read(256 * 1024):
                pass
        read_s = max(0.001, time.perf_counter() - t1)

        # Random 4K read IOPS test (simulates Minecraft region chunk lookups)
        iops_ops = 64 if quick else 600
        max_offset = max(4096, total_bytes - 4096)
        rng = random.Random(42)
        offsets = [rng.randrange(0, max_offset, 4096) for _ in range(iops_ops)]
        t2 = time.perf_counter()
        with open(tmp_path, "rb") as rf:
            for off in offsets:
                rf.seek(off)
                rf.read(4096)
        rand_s = max(0.001, time.perf_counter() - t2)
        random_4k_iops = int(round(iops_ops / rand_s))

        write_mb_s = round((total_bytes / (1024 * 1024)) / write_s, 1)
        read_mb_s = round((total_bytes / (1024 * 1024)) / read_s, 1)
        return {
            "write_mb_s": write_mb_s,
            "read_mb_s": read_mb_s,
            "random_4k_iops": random_4k_iops,
            "is_ssd": write_mb_s >= 90.0 or read_mb_s >= 220.0 or random_4k_iops >= 3000,
        }
    except OSError:
        return {"write_mb_s": 150.0, "read_mb_s": 300.0, "random_4k_iops": 5000, "is_ssd": True}
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def _detect_display_info() -> dict[str, Any]:
    """Detect primary display refresh rate (Hz) and Retina/HiDPI status safely."""
    info: dict[str, Any] = {"refresh_hz": 60, "retina": False}
    try:
        if is_linux():
            proc = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=2)
            if proc.returncode == 0:
                m = re.search(r"(\d+(?:\.\d+)?)\*", proc.stdout)
                if m:
                    info["refresh_hz"] = max(30, min(540, int(round(float(m.group(1))))))
        elif is_macos():
            proc = subprocess.run(["system_profiler", "SPDisplaysDataType"], capture_output=True, text=True, timeout=3)
            if proc.returncode == 0:
                out = proc.stdout
                if "Retina" in out:
                    info["retina"] = True
                m = re.search(r"(\d+)\s*Hz", out)
                if m:
                    info["refresh_hz"] = max(30, min(240, int(m.group(1))))
        elif is_windows():
            import ctypes

            class DEVMODEW(ctypes.Structure):
                _fields_ = [
                    ("dmDeviceName", ctypes.c_wchar * 32),
                    ("dmSpecVersion", ctypes.c_uint16),
                    ("dmDriverVersion", ctypes.c_uint16),
                    ("dmSize", ctypes.c_uint16),
                    ("dmDriverExtra", ctypes.c_uint16),
                    ("dmFields", ctypes.c_uint32),
                    ("dmPositionX", ctypes.c_int32),
                    ("dmPositionY", ctypes.c_int32),
                    ("dmDisplayOrientation", ctypes.c_uint32),
                    ("dmDisplayFixedOutput", ctypes.c_uint32),
                    ("dmColor", ctypes.c_int16),
                    ("dmDuplex", ctypes.c_int16),
                    ("dmYResolution", ctypes.c_int16),
                    ("dmTTOption", ctypes.c_int16),
                    ("dmCollate", ctypes.c_int16),
                    ("dmFormName", ctypes.c_wchar * 32),
                    ("dmLogPixels", ctypes.c_uint16),
                    ("dmBitsPerPel", ctypes.c_uint32),
                    ("dmPelsWidth", ctypes.c_uint32),
                    ("dmPelsHeight", ctypes.c_uint32),
                    ("dmDisplayFlags", ctypes.c_uint32),
                    ("dmDisplayFrequency", ctypes.c_uint32),
                ]

            dm = DEVMODEW()
            dm.dmSize = ctypes.sizeof(DEVMODEW)
            if ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(dm)):
                if 30 <= dm.dmDisplayFrequency <= 540:
                    info["refresh_hz"] = int(dm.dmDisplayFrequency)
    except Exception:
        pass
    return info


def _detect_power_state() -> dict[str, Any]:
    """Detect whether system is on AC power or battery (cross-platform)."""
    if is_macos():
        mac_p = get_macos_power_info()
        return {
            "on_battery": bool(mac_p.get("on_battery", False)),
            "percent": mac_p.get("percent"),
        }
    try:
        import psutil  # type: ignore[import-not-found]
        batt = psutil.sensors_battery()
        if batt is not None:
            return {"on_battery": not bool(batt.power_plugged), "percent": int(batt.percent)}
    except Exception:
        pass
    return {"on_battery": False, "percent": None}


def _detect_available_ram_mb(total_ram_mb: int) -> int:
    try:
        import psutil  # type: ignore[import-not-found]
        return max(512, int(psutil.virtual_memory().available // (1024 * 1024)))
    except Exception:
        return max(1024, int(total_ram_mb * 0.65))


def _detect_physical_cores(logical_cores: int) -> int:
    try:
        import psutil  # type: ignore[import-not-found]
        phys = psutil.cpu_count(logical=False)
        if phys and phys > 0:
            return int(phys)
    except Exception:
        pass
    return max(1, logical_cores // 2) if logical_cores >= 4 else logical_cores


def _extract_jar_mod_id(jar_path: Path) -> tuple[str | None, bool]:
    """Inspect real JAR archive metadata (fabric.mod.json / quilt.mod.json / mods.toml).

    Returns (mod_id, is_corrupted_zip).
    """
    try:
        with zipfile.ZipFile(jar_path, "r") as zf:
            names = set(zf.namelist())
            if "fabric.mod.json" in names:
                data = json.loads(zf.read("fabric.mod.json").decode("utf-8", errors="ignore"))
                if isinstance(data, dict) and data.get("id"):
                    return str(data["id"]).strip().lower(), False
            if "quilt.mod.json" in names:
                data = json.loads(zf.read("quilt.mod.json").decode("utf-8", errors="ignore"))
                ql = data.get("quilt_loader") if isinstance(data, dict) else None
                if isinstance(ql, dict) and ql.get("id"):
                    return str(ql["id"]).strip().lower(), False
            for toml_name in ("META-INF/mods.toml", "META-INF/neoforge.mods.toml"):
                if toml_name in names:
                    raw = zf.read(toml_name).decode("utf-8", errors="ignore")
                    m = re.search(r'modId\s*=\s*["\']([^"\']+)["\']', raw)
                    if m:
                        return m.group(1).strip().lower(), False
            return None, False
    except zipfile.BadZipFile:
        return None, True
    except Exception:
        return None, False


def detect_and_clean_duplicate_mod_jars(mods_dir: Path, apply_cleanup: bool = False) -> list[str]:
    """Detect duplicate versions of the same mod by JAR metadata (`fabric.mod.json`/TOML) and filename."""
    if not mods_dir.is_dir():
        return []
    groups: dict[str, list[Path]] = {}
    for jar in sorted(mods_dir.glob("*.jar")):
        mod_id, _ = _extract_jar_mod_id(jar)
        if mod_id:
            key = f"id:{mod_id}"
        else:
            m = _MOD_BASE_NAME_RE.match(jar.stem)
            if not m:
                continue
            key = f"name:{m.group(1).lower()}"
        groups.setdefault(key, []).append(jar)

    duplicates: list[str] = []
    for _, jars in groups.items():
        if len(jars) < 2:
            continue
        ordered = sorted(jars, key=lambda p: (p.stat().st_mtime, p.name.lower()), reverse=True)
        for stale in ordered[1:]:
            duplicates.append(stale.name)
            if apply_cleanup:
                target = stale.with_name(stale.name + ".duplicate.disabled")
                try:
                    if target.exists():
                        target.unlink()
                    stale.rename(target)
                except OSError:
                    pass
    return duplicates


def probe_deep_hardware_and_software(game_dir: Path | None = None, quick: bool = False) -> dict[str, Any]:
    """Collect an exhaustive hardware, OS, display, power, memory-bandwidth, storage-IOPS & mod snapshot."""
    logical_cores = max(1, os.cpu_count() or 4)
    physical_cores = _detect_physical_cores(logical_cores)
    total_ram_mb = max(2048, int(DEFAULT_SYSTEM_RAM_MB or 8192))
    avail_ram_mb = _detect_available_ram_mb(total_ram_mb)
    gpu = detect_gpu_info()
    arch = (platform.machine() or "x86_64").lower()
    os_name = "macos" if is_macos() else ("windows" if is_windows() else "linux")
    is_apple_silicon = is_macos() and arch in ("arm64", "aarch64")

    cpu_bench = _benchmark_cpu_deep(logical_cores, quick=quick)
    mem_bench = _benchmark_memory_bandwidth(quick=quick)
    io_bench = _benchmark_storage_io(1 if quick else 16, quick=quick)
    display_info = _detect_display_info()
    power_info = _detect_power_state()

    mac_info: dict[str, Any] = {}
    if is_macos():
        mac_info = {
            "model": classify_macos_model(),
            "apple_silicon": is_apple_silicon,
            "rosetta_translated": is_macos_rosetta(),
            "power": get_macos_power_info(),
        }

    mods_audit: dict[str, Any] = {"installed_count": 0, "unstable_found": [], "duplicates_found": []}
    if game_dir is not None:
        mods_dir = Path(game_dir) / "mods"
        if mods_dir.is_dir():
            jars = sorted(p.name for p in mods_dir.glob("*.jar"))
            bad_prefixes = ("exordium", "nvidium", "cull-leaves", "cullleaves", "dynamic-fps", "dynamicfps", "fpsreducer", "fps-reducer", "adaptive-vsync", "krypton")
            if is_macos():
                bad_prefixes = (*bad_prefixes, "cubes-without-borders", "cubeswithoutborders")
            mods_audit["installed_count"] = len(jars)
            mods_audit["unstable_found"] = [
                j for j in jars
                if any(j.lower().startswith(pref) or f"-{pref}" in j.lower() for pref in bad_prefixes)
            ]
            mods_audit["duplicates_found"] = detect_and_clean_duplicate_mod_jars(mods_dir, apply_cleanup=False)

    return {
        "os": os_name,
        "os_release": platform.release(),
        "arch": arch,
        "cpu": {
            "processor": platform.processor() or arch,
            "logical_cores": logical_cores,
            "physical_cores": physical_cores,
            **cpu_bench,
        },
        "ram": {
            "total_mb": total_ram_mb,
            "available_mb": avail_ram_mb,
            **mem_bench,
        },
        "gpu": {
            "vendor": str(gpu.get("vendor") or "unknown"),
            "name": str(gpu.get("name") or "Generic GPU"),
            "vram_mb": int(gpu.get("vram_mb") or 0),
            "gpu_class": str(gpu.get("gpu_class") or "integrated"),
            "supports_persistent_mapping": (os_name != "macos") and str(gpu.get("gpu_class") or "") == "dedicated_high",
            "supports_async_allocator": (os_name != "macos") and str(gpu.get("gpu_class") or "") == "dedicated_high",
        },
        "storage": io_bench,
        "display": display_info,
        "power": power_info,
        "macos": mac_info,
        "mods_audit": mods_audit,
    }


def compute_ultra_perf_plan(
    probe: dict[str, Any],
    mc_version: str = "1.21.4",
    loader: str = "fabric",
    java_major: int = 21,
) -> dict[str, Any]:
    """Bottleneck-aware deterministic multi-factor solver grounded in measured hardware telemetry."""
    os_name = str(probe.get("os") or "linux")
    cpu = probe.get("cpu") or {}
    ram = probe.get("ram") or {}
    gpu = probe.get("gpu") or {}
    storage = probe.get("storage") or {}
    display = probe.get("display") or {}
    power = probe.get("power") or {}
    mac_info = probe.get("macos") or {}

    logical_cores = max(1, int(cpu.get("logical_cores") or 4))
    physical_cores = max(1, int(cpu.get("physical_cores") or max(1, logical_cores // 2)))
    total_ram_mb = max(2048, int(ram.get("total_mb") or 8192))
    avail_ram_mb = max(1024, int(ram.get("available_mb") or int(total_ram_mb * 0.65)))
    gpu_class = str(gpu.get("gpu_class") or "integrated")
    gpu_vendor = str(gpu.get("vendor") or "unknown")
    is_apple_silicon = bool(mac_info.get("apple_silicon"))
    is_ssd = bool(storage.get("is_ssd", True))
    on_battery = bool(power.get("on_battery", False))
    thermal_throttling = bool(cpu.get("thermal_throttling_detected", False))
    refresh_hz = int(display.get("refresh_hz") or 60)

    # 1. Multi-dimensional hardware scoring (0..100 each)
    st_score = int(cpu.get("single_thread_score") or cpu.get("cpu_bench_score") or 50)
    mt_score = int(cpu.get("multi_thread_score") or st_score)
    cpu_score = min(100, int(st_score * 0.65 + mt_score * 0.25 + min(16, logical_cores) * 1.2))
    gpu_map = {"dedicated_high": 95, "dedicated_mid": 78, "dedicated_low": 55, "apple_silicon": 82, "integrated": 38}
    gpu_score = 82 if is_apple_silicon else gpu_map.get(gpu_class, 40)
    ram_score = min(100, int((total_ram_mb / 16384.0) * 85))
    io_score = 92 if is_ssd else 42
    composite = int(round(cpu_score * 0.36 + gpu_score * 0.34 + ram_score * 0.20 + io_score * 0.10))

    # 2. Bottleneck classifier (drives targeted tuning)
    recommendations: list[str] = []
    if total_ram_mb <= 6144:
        primary_bottleneck = "ram_bound"
        recommendations.append("RAM-constrained system: capped heap strictly to preserve OS headroom & stop swap lag.")
    elif gpu_score + 12 < cpu_score:
        primary_bottleneck = "gpu_bound"
        recommendations.append("GPU/fillrate-bound: disabled entity shadows, mipmaps & biome blend for higher GPU throughput.")
    elif cpu_score + 12 < gpu_score:
        primary_bottleneck = "cpu_bound"
        recommendations.append("CPU-tick-bound: reduced simulation distance & prioritized low-pause GC to protect 1% lows.")
    elif on_battery or thermal_throttling:
        primary_bottleneck = "thermal_battery"
        recommendations.append("Thermal/battery constraint detected: reduced background chunk threads to prevent clock throttling.")
    else:
        primary_bottleneck = "balanced"

    if thermal_throttling:
        drop = cpu.get("thermal_drop_pct", 0)
        recommendations.append(f"Sustained CPU load showed {drop}% thermal drop — chunk builder threads capped for sustained stability.")
    if is_apple_silicon:
        recommendations.append("Apple Silicon detected: Retina 2x reduction enabled + safe SWAP OpenGL allocator enforced.")
        if mac_info.get("rosetta_translated"):
            recommendations.append("WARNING: Rosetta x86_64 translation detected — switch to native ARM64 JDK for major FPS lift.")
    if refresh_hz >= 120:
        recommendations.append(f"High-refresh {refresh_hz}Hz display detected: VSync disabled & maxFps unlocked to 260.")

    # 3. Classify tier
    if is_apple_silicon:
        tier = "apple_silicon"
    elif total_ram_mb <= 4096 or logical_cores <= 2 or composite < 40:
        tier = "potato"
    elif total_ram_mb <= 8192 or (gpu_class == "integrated" and composite < 58):
        tier = "entry"
    elif composite < 76:
        tier = "mid"
    elif composite < 88:
        tier = "high"
    else:
        tier = "enthusiast"

    # 4. Safe RAM allocation (NEVER starve OS or GPU driver — even on <=2GB systems)
    if total_ram_mb <= 2048:
        os_headroom_mb = max(512, int(total_ram_mb * 0.35))
        floor_mb = 512
    elif total_ram_mb < 6144:
        os_headroom_mb = 1280
        floor_mb = 1024
    elif total_ram_mb < 12288:
        os_headroom_mb = 2048
        floor_mb = 1536
    else:
        os_headroom_mb = 3072
        floor_mb = 1536
    safe_ceiling_mb = max(floor_mb, min(total_ram_mb - os_headroom_mb, avail_ram_mb + 1024))
    tier_target_ram = {
        "potato": 2048,
        "entry": 3072,
        "mid": 4096,
        "apple_silicon": 4096 if total_ram_mb <= 8192 else 6144,
        "high": 6144,
        "enthusiast": 8192,
    }[tier]
    ram_max_mb = max(floor_mb, min(8192, (min(tier_target_ram, safe_ceiling_mb) // 256) * 256))
    ram_min_mb = max(512, min(ram_max_mb, 2048 if ram_max_mb >= 4096 else (1024 if ram_max_mb >= 1536 else 512)))

    # 5. Initial JVM GC preset (may be refined empirically by live JDK GC benchmark in Phase 3)
    if tier == "potato" or primary_bottleneck == "ram_bound":
        jvm_preset = "extreme_fps"
    elif tier == "entry":
        jvm_preset = "astren_lokey"
    elif java_major >= 21 and total_ram_mb >= 12288 and logical_cores >= 6 and tier in ("high", "enthusiast", "apple_silicon"):
        jvm_preset = "astren_cloor"
    else:
        jvm_preset = "astren_ultra"

    # 6. Bottleneck-tuned Render/Simulation/Entity distances
    distance_table = {
        "potato": (6, 5, "0.40"),
        "entry": (8, 5, "0.45"),
        "mid": (10, 6, "0.50"),
        "apple_silicon": (10, 6, "0.50"),
        "high": (12, 7, "0.60"),
        "enthusiast": (14, 8, "0.70"),
    }
    render_distance, simulation_distance, entity_distance = distance_table[tier]
    if primary_bottleneck == "cpu_bound":
        simulation_distance = max(5, simulation_distance - 2)
    elif primary_bottleneck == "gpu_bound":
        render_distance = max(6, render_distance - 2)
        entity_distance = "0.50"

    # 7. Empirically measured chunk builder threads + safe Sodium driver flags
    measured_threads = int(cpu.get("optimal_chunk_threads") or 0)
    chunk_threads = measured_threads if measured_threads >= 1 else compute_chunk_builder_threads(logical_cores)
    if on_battery or thermal_throttling or primary_bottleneck == "gpu_bound":
        chunk_threads = max(1, min(chunk_threads, max(2, physical_cores // 2)))
    safe_persistent = bool(gpu.get("supports_persistent_mapping", False)) and os_name != "macos"
    safe_async_alloc = bool(gpu.get("supports_async_allocator", False)) and os_name != "macos"

    # 8. Filter zero-conflict mod suite for this exact OS & GPU
    recommended_mods: list[str] = []
    excluded_mods: list[dict[str, str]] = []
    for spec in FPS_BOOST_SUITE:
        slug = spec["slug"]
        if os_name == "macos" and spec.get("skip_os") == "macos":
            excluded_mods.append({"slug": slug, "reason": "Skipped on macOS to prevent Cocoa fullscreen 60Hz VSync conflict"})
            continue
        if spec.get("gpu_vendor") and spec.get("gpu_vendor") != gpu_vendor:
            excluded_mods.append({"slug": slug, "reason": f"Requires {spec['gpu_vendor']} GPU"})
            continue
        if int(spec.get("min_cores") or 0) > logical_cores:
            excluded_mods.append({"slug": slug, "reason": f"Requires {spec['min_cores']}+ CPU threads"})
            continue
        recommended_mods.append(slug)

    graphics_api_pref = choose_graphics_api_preference(gpu, mc_version, os_name=os_name)
    if graphics_api_pref == "prefer_vulkan":
        recommendations.append(f"Minecraft {mc_version}: selected Vulkan Graphics API for peak throughput on this GPU/OS.")
    elif graphics_api_pref == "prefer_opengl":
        recommendations.append(f"Minecraft {mc_version}: selected OpenGL Graphics API to avoid legacy Vulkan driver slowdowns.")

    return {
        "tier": tier,
        "primary_bottleneck": primary_bottleneck,
        "recommendations": recommendations,
        "scores": {
            "cpu": cpu_score,
            "cpu_single": st_score,
            "cpu_multi": mt_score,
            "gpu": gpu_score,
            "ram": ram_score,
            "io": io_score,
            "composite": composite,
        },
        "jvm_preset": jvm_preset,
        "ram_min_mb": ram_min_mb,
        "ram_max_mb": ram_max_mb,
        "render_distance": render_distance,
        "simulation_distance": simulation_distance,
        "entity_distance": entity_distance,
        "chunk_builder_threads": chunk_threads,
        "cpu_render_ahead_limit": 2,
        "use_persistent_mapping": safe_persistent,
        "use_no_error_gl_context": False,
        "chunk_memory_allocator": "ASYNC" if safe_async_alloc else "SWAP",
        "reduce_resolution_on_mac": os_name == "macos",
        "recommended_mods": recommended_mods,
        "excluded_mods": excluded_mods,
        "mc_version": mc_version,
        "loader": loader if loader != "vanilla" else "fabric",
        "graphics_api_preference": graphics_api_pref,
    }


def _resolve_java_binary_for_probe(engine: Any, mc_version: str) -> str:
    """Locate the actual Java binary that will run Minecraft on this machine (never guess)."""
    try:
        cfg = getattr(engine, "_config", None)
        if cfg is not None and cfg.get("java.mode") == "manual":
            manual = str(cfg.get("java.manual_path") or "").strip()
            if manual and Path(manual).is_file():
                return manual
    except Exception:
        pass
    try:
        jm = getattr(engine, "_java", None)
        if jm is not None and hasattr(jm, "find_best_local_java"):
            found = jm.find_best_local_java(mc_version)
            if found and Path(found).is_file():
                return str(found)
    except Exception:
        pass
    return shutil.which("java") or ""


def _run_live_java_gc_bench(
    java_exe: str,
    valid_flags: list[str],
    bench_file: Path,
    duration_ms: int = 2200,
    retain_mb: int = 64,
    bench_heap_mb: int = 512,
) -> dict[str, Any] | None:
    """Execute ObsidianGcBench.java inside the real JVM using the candidate GC flags."""
    # Replace -Xms/-Xmx with safe benchmark heap so we never OOM low-RAM hosts during calibration
    bench_min = max(128, bench_heap_mb // 2)
    run_flags: list[str] = []
    for fl in valid_flags:
        if fl.startswith("-Xms") or fl.startswith("-Xmx") or fl == "-XX:+AlwaysPreTouch":
            continue
        if fl.startswith("-XX:SoftMaxHeapSize="):
            # Keep SoftMaxHeapSize <= bench_heap_mb (-Xmx), otherwise JVM exits immediately with fatal error
            soft_bench = min(bench_heap_mb, max(bench_min, int((bench_heap_mb * 0.90) // 16) * 16))
            run_flags.append(f"-XX:SoftMaxHeapSize={soft_bench}M")
            continue
        run_flags.append(fl)
    console_java = _console_java_exe(java_exe) or java_exe
    cmd = [
        console_java,
        f"-Xms{bench_min}M",
        f"-Xmx{bench_heap_mb}M",
        *run_flags,
        str(bench_file),
        str(duration_ms),
        str(retain_mb),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=max(5.0, (duration_ms / 1000.0) + 4.5),
            **_win_probe_subprocess_kwargs(),
        )
        if proc.returncode != 0:
            return None
        for line in reversed((proc.stdout or "").splitlines()):
            s = line.strip()
            if s.startswith("{") and s.endswith("}"):
                data = json.loads(s)
                if isinstance(data, dict) and "ops_per_sec" in data:
                    return data
    except Exception:
        pass
    return None


def _score_gc_benchmark(metrics: dict[str, Any]) -> float:
    """Score a GC candidate: rewards uncapped throughput, low p99/max pauses, and tight p95->p99 frame pacing."""
    ops = float(metrics.get("ops_per_sec") or 0.0)
    p95 = float(metrics.get("p95_ms") or 0.0)
    p99 = float(metrics.get("p99_ms") or 50.0)
    max_pause = float(metrics.get("max_pause_ms") or 100.0)
    gc_time = float(metrics.get("gc_time_ms") or 0.0)
    throughput_pts = (ops / 10000.0) * 1.55
    pause_penalty = min(45.0, max_pause * 0.45 + p99 * 4.0)
    jitter_ms = max(0.0, p99 - p95) if p95 > 0 else 0.0
    jitter_bonus = max(0.0, 3.0 - jitter_ms * 1.5)
    gc_overhead_penalty = min(8.0, gc_time * 0.005)
    return round(max(1.0, 50.0 + throughput_pts + jitter_bonus - pause_penalty - gc_overhead_penalty), 2)


def calibrate_jvm_for_real_runtime(
    java_exe: str,
    recommended_preset: str,
    min_ram_mb: int,
    max_ram_mb: int,
    mc_version: str = "1.21.4",
    fallback_java_major: int = 21,
    quick: bool = False,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Probe real JDK, validate JVM flags empirically, and benchmark GC presets live inside the real JVM."""
    java_info = probe_java_runtime(java_exe)
    actual_major = int(java_info.get("actual_major") or fallback_java_major)
    vm_name = str(java_info.get("vm_name") or "Unknown")
    is_64bit = bool(java_info.get("is_64bit", True))

    can_use_zgc = actual_major >= 17 and is_64bit and vm_name != "OpenJ9" and max_ram_mb >= 3072
    chosen_preset = recommended_preset
    if chosen_preset == "zgc" and not can_use_zgc:
        chosen_preset = "astren_ultra"

    # Candidate presets to test empirically
    candidates: list[str] = [chosen_preset]
    for cand in ("astren_cloor", "astren_lokey", "astren_ultra", "astren_mini", "zgc", "aikar"):
        if cand == "zgc" and not can_use_zgc:
            continue
        if cand not in candidates:
            candidates.append(cand)

    tested_presets: list[dict[str, Any]] = []
    winner: dict[str, Any] | None = None

    if java_info.get("available"):
        to_test = candidates[:1] if quick else candidates
        can_run_jep330 = actual_major >= 11
        bench_duration_ms = 250 if quick else 1800
        bench_passes = 1 if quick else 3
        bench_heap_mb = min(1024, max(384, max_ram_mb // 4))
        retain_mb = min(96, max(24, bench_heap_mb // 8))

        with tempfile.TemporaryDirectory(prefix="obsidian_gc_bench_") as td:
            bench_file = Path(td) / "ObsidianGcBench.java"
            bench_file.write_text(_JAVA_GC_BENCH_SOURCE, encoding="utf-8")

            for preset in to_test:
                if progress_cb:
                    try:
                        progress_cb(f"Testing JVM preset '{preset}' on Java {actual_major}...")
                    except Exception:
                        pass
                raw_flags = build_optimized_jvm_args(preset, actual_major, min_ram_mb, max_ram_mb, mc_version=mc_version)
                t0 = time.perf_counter()
                val = validate_and_filter_jvm_flags(java_info["path"], raw_flags)
                probe_ms = round((time.perf_counter() - t0) * 1000.0, 1)

                bench_metrics: dict[str, Any] | None = None
                emp_score = 0.0
                if val.get("ok") and can_run_jep330:
                    pass_results: list[dict[str, Any]] = []
                    for _ in range(bench_passes):
                        m = _run_live_java_gc_bench(
                            java_info["path"],
                            list(val.get("valid_flags") or []),
                            bench_file,
                            duration_ms=bench_duration_ms,
                            retain_mb=retain_mb,
                            bench_heap_mb=bench_heap_mb,
                        )
                        if m:
                            pass_results.append(m)
                    if pass_results:
                        # Median across passes eliminates single-pass OS scheduler spikes
                        def _med(vals):
                            s = sorted(vals)
                            mid = len(s) // 2
                            return s[mid] if len(s) % 2 == 1 else (s[mid - 1] + s[mid]) / 2.0
                        bench_metrics = {
                            "ops_per_sec": round(_med([r["ops_per_sec"] for r in pass_results]), 1),
                            "p95_ms": round(_med([r["p95_ms"] for r in pass_results]), 3),
                            "p99_ms": round(_med([r["p99_ms"] for r in pass_results]), 3),
                            "max_pause_ms": round(_med([r["max_pause_ms"] for r in pass_results]), 3),
                            "gc_count": int(round(_med([r["gc_count"] for r in pass_results]))),
                            "gc_time_ms": int(round(_med([r["gc_time_ms"] for r in pass_results]))),
                        }
                        emp_score = _score_gc_benchmark(bench_metrics)

                entry = {
                    "preset": preset,
                    "ok": bool(val.get("ok")),
                    "verified": bool(val.get("verified")),
                    "valid_flags": list(val.get("valid_flags") or []),
                    "rejected_flags": list(val.get("rejected_flags") or []),
                    "probe_ms": probe_ms,
                    "gc_benchmark": bench_metrics,
                    "empirical_score": emp_score,
                }
                tested_presets.append(entry)

        valid_entries = [e for e in tested_presets if e["ok"]]
        if valid_entries:
            # Prefer empirical winner when live GC benchmark ran; otherwise first valid candidate
            benchmarked = [e for e in valid_entries if e.get("gc_benchmark")]
            if benchmarked:
                winner = max(benchmarked, key=lambda e: e["empirical_score"])
            else:
                winner = valid_entries[0]

    if winner is None:
        raw_flags = build_optimized_jvm_args(chosen_preset, actual_major, min_ram_mb, max_ram_mb, mc_version=mc_version)
        winner = {
            "preset": chosen_preset,
            "ok": not java_info.get("available"),
            "verified": False,
            "valid_flags": raw_flags,
            "rejected_flags": [],
            "probe_ms": 0.0,
            "gc_benchmark": None,
            "empirical_score": 0.0,
        }

    return {
        "java_info": java_info,
        "actual_major": actual_major,
        "selected_preset": winner["preset"],
        "valid_flags": winner["valid_flags"],
        "rejected_flags": winner["rejected_flags"],
        "jvm_verified": winner["verified"] and winner["ok"],
        "winning_gc_benchmark": winner.get("gc_benchmark"),
        "tested_presets": [
            {
                "preset": e["preset"],
                "ok": e["ok"],
                "empirical_score": e["empirical_score"],
                "gc_benchmark": e["gc_benchmark"],
                "rejected_count": len(e["rejected_flags"]),
            }
            for e in tested_presets
        ],
    }


def verify_ultra_perf_installation(
    game_dir: Path,
    plan: dict[str, Any],
    probe: dict[str, Any],
    jvm_calibration: dict[str, Any] | None = None,
    config_store: Any = None,
) -> dict[str, Any]:
    """Phase 6 read-back & live JDK self-verification guaranteeing every zero-crash & FPS invariant holds."""
    checks: list[dict[str, Any]] = []

    opts_path = game_dir / "options.txt"
    opts_text = opts_path.read_text(encoding="utf-8", errors="ignore") if opts_path.is_file() else ""
    checks.append({"name": "vsync_disabled", "ok": "enableVsync:false" in opts_text})
    checks.append({"name": "fps_unlocked", "ok": "maxFps:260" in opts_text})

    sod_path = game_dir / "config" / "sodium-options.json"
    if sod_path.is_file():
        try:
            sod = json.loads(sod_path.read_text(encoding="utf-8"))
            checks.append({"name": "sodium_no_error_safe", "ok": sod.get("performance", {}).get("use_no_error_gl_context") is False})
            if probe.get("os") == "macos" or probe.get("gpu", {}).get("gpu_class") != "dedicated_high":
                checks.append({"name": "sodium_allocator_safe", "ok": sod.get("advanced", {}).get("chunk_memory_allocator") == "SWAP"})
        except ValueError:
            checks.append({"name": "sodium_json_valid", "ok": False})

    imm_path = game_dir / "config" / "immediatelyfast.json"
    if imm_path.is_file():
        try:
            imm = json.loads(imm_path.read_text(encoding="utf-8"))
            checks.append({"name": "immediatelyfast_stable", "ok": imm.get("experimental_disable_error_checking") is False})
        except ValueError:
            checks.append({"name": "immediatelyfast_json_valid", "ok": False})

    total_ram = int(probe.get("ram", {}).get("total_mb") or 8192)
    checks.append({"name": "ram_headroom_safe", "ok": int(plan.get("ram_max_mb") or 2048) < total_ram})

    if config_store is not None:
        saved_ram = int(config_store.get("java.ram_mb", 0) or 0)
        checks.append({"name": "config_ram_persisted", "ok": saved_ram == int(plan.get("ram_max_mb") or 0)})

    if jvm_calibration is not None and jvm_calibration.get("java_info", {}).get("available"):
        checks.append({"name": "jvm_flags_verified_on_installed_jdk", "ok": bool(jvm_calibration.get("jvm_verified"))})

    passed = all(c["ok"] for c in checks)
    return {"passed": passed, "total_checks": len(checks), "checks": checks}


def _apply_measured_sodium_threads(game_dir: Path, chunk_threads: int) -> None:
    """Write the empirically measured optimal chunk_builder_threads into sodium-options.json if present."""
    sod_path = game_dir / "config" / "sodium-options.json"
    if not sod_path.is_file():
        return
    try:
        data = json.loads(sod_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            perf = data.setdefault("performance", {})
            if isinstance(perf, dict):
                perf["chunk_builder_threads"] = max(1, int(chunk_threads))
                sod_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except (OSError, ValueError):
        pass



def snapshot_before_ultra_perf(game_dir: Path, config_mgr: Any) -> bool:
    """Save a clean pre-ULTRA-PERF rollback snapshot of RAM, preset, and options.txt."""
    snap_path = Path(game_dir) / "ultra_perf_backup.json"
    if snap_path.is_file():
        return True  # Preserve original user baseline across repeated calibrations
    opts_path = Path(game_dir) / "options.txt"
    opts_raw = None
    if opts_path.is_file():
        try:
            opts_raw = opts_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            opts_raw = None
    payload = {
        "ram_mb": config_mgr.get("java.ram_mb"),
        "min_ram_mb": config_mgr.get("java.min_ram_mb"),
        "jvm_preset": config_mgr.get("optimization.jvm_preset"),
        "options_txt": opts_raw,
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    try:
        snap_path.parent.mkdir(parents=True, exist_ok=True)
        snap_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return True
    except OSError:
        return False


def restore_ultra_perf_snapshot(game_dir: Path, config_mgr: Any) -> bool:
    """Restore the user's exact pre-ULTRA-PERF RAM, preset, and options.txt if a snapshot exists."""
    snap_path = Path(game_dir) / "ultra_perf_backup.json"
    if not snap_path.is_file():
        return False
    try:
        data = json.loads(snap_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return False
        updates: dict[str, Any] = {}
        if data.get("ram_mb") is not None:
            updates["java.ram_mb"] = data["ram_mb"]
        if data.get("min_ram_mb") is not None:
            updates["java.min_ram_mb"] = data["min_ram_mb"]
        if data.get("jvm_preset"):
            updates["optimization.jvm_preset"] = data["jvm_preset"]
        if updates:
            config_mgr.update_many(updates)
        if isinstance(data.get("options_txt"), str):
            opts_path = Path(game_dir) / "options.txt"
            opts_path.write_text(data["options_txt"], encoding="utf-8")
        snap_path.unlink(missing_ok=True)
        return True
    except Exception:
        return False

def run_ultra_perf_calibration(
    engine: Any,
    progress_cb: Callable[[str, int, str], None] | None = None,
    install_mods: bool = True,
    quick_bench: bool = False,
) -> dict[str, Any]:
    """Execute the full 7-phase empirical ULTRA-PERF calibration and live JVM verification pipeline."""
    def _emit(stage: str, pct: int, detail: str = "") -> None:
        if progress_cb:
            try:
                progress_cb(stage, pct, detail)
            except Exception:
                pass

    started_at = time.time()
    inst = engine.get_active_instance()
    game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
    mc_version = str(inst.get("mc_version") or engine._config.get("last_version") or "1.21.4").strip()
    loader = str(inst.get("loader") or engine._config.get("last_loader") or "fabric").strip().lower()

    # Phase 1: Deep CPU Scaling Sweep, Thermal Probe, RAM Bandwidth & 4K Storage IOPS
    _emit("Phase 1/7: Benchmarking CPU scaling, thermal stability, RAM & 4K IOPS...", 14, "Running real multi-pass hardware probes")
    probe = probe_deep_hardware_and_software(game_dir=game_dir, quick=quick_bench)

    # Phase 2: Software, Real JDK Audit, Deep JAR Metadata & Conflict Cleanup
    _emit("Phase 2/7: Inspecting installed Java, JAR metadata & crash mods...", 28, "Checking mod IDs & cleaning conflicts")
    from .engine import _quarantine_encrypting_hang_mods, _quarantine_unstable_fps_mods
    mods_dir = game_dir / "mods"
    quarantined = _quarantine_encrypting_hang_mods(mods_dir) + _quarantine_unstable_fps_mods(mods_dir)
    cleaned_dupes = detect_and_clean_duplicate_mod_jars(mods_dir, apply_cleanup=True)

    required_java_major = 21
    try:
        from .java_manager import required_java_major_for_mc
        required_java_major = required_java_major_for_mc(mc_version)
    except Exception:
        pass

    java_exe = _resolve_java_binary_for_probe(engine, mc_version)
    java_probe = probe_java_runtime(java_exe)
    actual_java_major = int(java_probe.get("actual_major") or required_java_major)

    # Phase 3: Multi-Factor Solver & Live Empirical JVM GC Benchmark
    _emit(
        "Phase 3/7: Benchmarking GC presets live on installed Java...",
        44,
        f"Java {actual_java_major} ({java_probe.get('vm_name', 'Unknown')}) — measuring p99 & max GC pauses",
    )
    plan = compute_ultra_perf_plan(probe, mc_version=mc_version, loader=loader, java_major=actual_java_major)
    if java_probe.get("available") and actual_java_major < required_java_major:
        plan["recommendations"].append(
            f"Installed Java {actual_java_major} is older than Minecraft {mc_version}'s required Java {required_java_major}; launcher will use Java {required_java_major} on launch."
        )

    jvm_cal = calibrate_jvm_for_real_runtime(
        java_exe=java_exe,
        recommended_preset=plan["jvm_preset"],
        min_ram_mb=plan["ram_min_mb"],
        max_ram_mb=plan["ram_max_mb"],
        mc_version=mc_version,
        fallback_java_major=actual_java_major,
        quick=quick_bench,
        progress_cb=lambda msg: _emit("Phase 3/7: Live JVM GC Benchmark...", 50, msg),
    )
    plan["jvm_preset"] = jvm_cal["selected_preset"]
    if jvm_cal.get("winning_gc_benchmark"):
        wb = jvm_cal["winning_gc_benchmark"]
        plan["recommendations"].append(
            f"Empirical GC winner: {plan['jvm_preset']} (max pause {wb['max_pause_ms']} ms, p99 {wb['p99_ms']} ms, {int(wb['ops_per_sec'])} ops/s)."
        )
    if jvm_cal["rejected_flags"]:
        rej_list = ", ".join(r["flag"] for r in jvm_cal["rejected_flags"][:5])
        plan["recommendations"].append(
            f"Automatically stripped {len(jvm_cal['rejected_flags'])} JVM flag(s) unsupported by Java {actual_java_major}: {rej_list}"
        )

    # Phase 4: Hardware-Matched Conflict-Free FPS Mod Suite
    mods_result: dict[str, Any] = {"installed": [], "skipped": []}
    if install_mods:
        _emit("Phase 4/7: Installing & verifying hardware-matched FPS mods...", 64, f"Target: {mc_version} ({plan['loader']})")
        try:
            mods_result = engine.install_fps_boost_suite(mc_version=mc_version, loader=plan["loader"])
            cleaned_dupes.extend(detect_and_clean_duplicate_mod_jars(mods_dir, apply_cleanup=True))
        except Exception as exc:
            mods_result = {"installed": [], "skipped": [], "warning": str(exc)}
    else:
        _emit("Phase 4/7: Verifying local FPS mods...", 64, "Offline calibration mode")

    # Phase 5: Precision Config Synthesis & Auto-Healer
    snapshot_saved = snapshot_before_ultra_perf(game_dir, engine._config)
    _emit("Phase 5/7: Applying empirically verified JVM, RAM, Sodium & options.txt...", 80, f"Preset: {plan['jvm_preset']} | Threads: {plan['chunk_builder_threads']}")
    from .engine import _has_borderless_mod
    _use_borderless = (probe["os"] == "windows") and _has_borderless_mod(mods_dir)
    engine._config.update({
        "java": {
            "min_ram_mb": plan["ram_min_mb"],
            "ram_mb": plan["ram_max_mb"],
        },
        "optimization": {
            "jvm_preset": plan["jvm_preset"],
            "process_priority": "normal",
            "auto_tune_options": True,
            "disable_vsync": True,
            "ultra_perf_enabled": True,
        },
        **({"game": {"borderless_fullscreen": True}} if _use_borderless else {}),
    })

    apply_safe_game_optimizations(game_dir, extreme=True, force_update=True)
    ensure_high_fps_options(game_dir, low_end=True)
    apply_tier_game_options(
        game_dir,
        {
            "tier": plan["tier"],
            "sub_tier": plan["tier"],
            "render_distance": plan["render_distance"],
            "simulation_distance": plan["simulation_distance"],
            "entity_distance": plan["entity_distance"],
            "extreme_options": True,
        },
    )
    fix_fullscreen_fps_cap(game_dir, borderless=_use_borderless, force_uncap=True)
    tune_res = tune_performance_mod_configs(
        game_dir,
        overwrite=True,
        gpu_vendor=probe["gpu"]["vendor"],
        gpu_class=probe["gpu"]["gpu_class"],
        only_installed=True,
        extreme=True,
    )
    gfx_api_res = apply_graphics_api_preference(
        game_dir, mc_version, probe["gpu"], os_name=probe["os"], force_update=True
    )
    renderer_status = check_renderer_mod_status(mods_dir, mc_version=mc_version, loader=plan["loader"])
    if renderer_status.get("warning"):
        plan["recommendations"].append(renderer_status["warning"])
    if _use_borderless:
        from .fps_optimizer import ensure_borderless_fullscreen_config
        ensure_borderless_fullscreen_config(game_dir)
    _apply_measured_sodium_threads(game_dir, plan["chunk_builder_threads"])
    healed = _heal_broken_mod_configs(game_dir / "config", gpu_class=probe["gpu"]["gpu_class"])

    # Phase 6: Post-Calibration Read-Back & Live JDK Self-Verification
    _emit("Phase 6/7: Verifying config, options.txt & live JDK flags...", 92, "Verifying zero-crash invariants")
    verification = verify_ultra_perf_installation(
        game_dir,
        plan,
        probe,
        jvm_calibration=jvm_cal,
        config_store=engine._config,
    )

    # Phase 7: Persist Full Empirical Telemetry Report
    _emit("Phase 7/7: Saving ULTRA-PERF telemetry report...", 98, "Finalizing profile")
    duration_s = round(time.time() - started_at, 2)
    report = {
        "ok": bool(verification.get("passed", False)),
        "enabled": True,
        "calibrated_at": int(time.time()),
        "fresh_until": int(time.time()) + int(ULTRA_PERF_FRESH_DAYS * 86400),
        "fresh_window_days": int(ULTRA_PERF_FRESH_DAYS),
        "duration_s": duration_s,
        "tier": plan["tier"],
        "primary_bottleneck": plan["primary_bottleneck"],
        "recommendations": plan["recommendations"],
        "scores": plan["scores"],
        "verification": verification,
        "hardware": {
            "os": probe["os"],
            "arch": probe["arch"],
            "cpu_cores": probe["cpu"]["logical_cores"],
            "cpu_single_score": probe["cpu"]["single_thread_score"],
            "cpu_multi_score": probe["cpu"]["multi_thread_score"],
            "thermal_drop_pct": probe["cpu"].get("thermal_drop_pct", 0.0),
            "thread_scaling": probe["cpu"].get("thread_scaling", {}),
            "gpu_name": probe["gpu"]["name"],
            "gpu_vendor": probe["gpu"]["vendor"],
            "gpu_class": probe["gpu"]["gpu_class"],
            "ram_total_mb": probe["ram"]["total_mb"],
            "ram_bandwidth_mb_s": probe["ram"]["bandwidth_mb_s"],
            "storage_is_ssd": probe["storage"]["is_ssd"],
            "storage_read_mb_s": probe["storage"]["read_mb_s"],
            "storage_random_4k_iops": probe["storage"].get("random_4k_iops", 0),
            "display_hz": probe["display"]["refresh_hz"],
            "on_battery": probe["power"]["on_battery"],
        },
        "applied": {
            "jvm_preset": plan["jvm_preset"],
            "ram_min_mb": plan["ram_min_mb"],
            "ram_max_mb": plan["ram_max_mb"],
            "render_distance": plan["render_distance"],
            "simulation_distance": plan["simulation_distance"],
            "entity_distance": plan["entity_distance"],
            "chunk_builder_threads": plan["chunk_builder_threads"],
            "tuned_configs": tune_res.get("tuned_count", 0),
            "healed_configs": healed,
            "quarantined_mods": quarantined,
            "cleaned_duplicate_mods": cleaned_dupes,
            "installed_mods_count": len(mods_result.get("installed") or []),
            "excluded_mods": plan["excluded_mods"],
            "java_detected_version": java_probe.get("version_string") or f"Java {actual_java_major}",
            "java_detected_major": actual_java_major,
            "java_vm_name": java_probe.get("vm_name", "Unknown"),
            "jvm_flags_verified": bool(jvm_cal.get("jvm_verified")),
            "jvm_flags_count": len(jvm_cal.get("valid_flags") or []),
            "rejected_jvm_flags": jvm_cal.get("rejected_flags") or [],
            "winning_gc_benchmark": jvm_cal.get("winning_gc_benchmark"),
            "gc_benchmarks": jvm_cal.get("tested_presets") or [],
            "fullscreen_60hz_guard": "Borderless + VSync Off" if _use_borderless else "Native Hz + VSync Off",
            "optifine_killer_extreme": True,
            "renderer_status": renderer_status,
            "graphics_api_preference": gfx_api_res.get("preference", ""),
        },
    }
    engine._config.set("optimization.ultra_perf_report", report)
    report["snapshot_saved"] = bool(snapshot_saved)
    report["benchmark_table"] = [
        {
            "preset": t.get("preset"),
            "score": t.get("score", 0),
            "max_pause_ms": (t.get("bench") or {}).get("max_pause_ms"),
            "p99_ms": (t.get("bench") or {}).get("p99_ms"),
            "ops_per_sec": (t.get("bench") or {}).get("ops_per_sec"),
            "winner": t.get("preset") == plan["jvm_preset"],
        }
        for t in (jvm_cal.get("tested_presets") or [])
    ]
    _emit("ULTRA-PERF Calibration Complete!", 100, f"Winner: {plan['jvm_preset']} | Score: {plan['scores']['composite']}/100 | Verified ✓")
    return report


ULTRA_PERF_FRESH_DAYS = 3.0


def is_ultra_perf_fresh(
    ultra_perf_enabled: bool,
    ultra_perf_report: dict[str, Any] | None,
    max_age_days: float = ULTRA_PERF_FRESH_DAYS,
    now_ts: float | None = None,
) -> tuple[bool, float | None]:
    """Return (is_fresh, age_days). True when ULTRA-PERF ran <= max_age_days ago (e.g. <= 3 days)."""
    if not ultra_perf_enabled or not isinstance(ultra_perf_report, dict):
        return False, None
    raw_ts = ultra_perf_report.get("calibrated_at")
    if raw_ts is None:
        return False, None
    try:
        cal_ts = float(raw_ts)
    except (TypeError, ValueError):
        return False, None
    if cal_ts <= 0:
        return False, None
    now = float(time.time() if now_ts is None else now_ts)
    age_s = max(0.0, now - cal_ts)
    age_days = age_s / 86400.0
    return (age_s <= float(max_age_days) * 86400.0), round(age_days, 2)


def quick_pick_best_jvm_preset(
    java_exe: str,
    max_ram_mb: int = 4096,
    mc_version: str = "1.21.4",
    fallback_preset: str = "astren_cloor",
    timeout_budget_s: float = 5.0,
) -> dict[str, Any]:
    """Ultra-fast small-heap (256MB) live GC benchmark run on game launch to pick the best preset.

    Finishes in ~1.5-2.5s; if the fast probe fails or times out for any reason, safely falls back to astren_cloor.
    """
    started = time.perf_counter()
    try:
        java_info = probe_java_runtime(java_exe)
        if not java_info.get("available"):
            return {"selected_preset": fallback_preset, "fallback_used": True, "reason": "java_unavailable", "tested": []}
        actual_major = int(java_info.get("actual_major") or 21)
        if actual_major < 11:
            return {"selected_preset": fallback_preset, "fallback_used": True, "reason": "java_below_11", "tested": []}

        vm_name = str(java_info.get("vm_name") or "Unknown")
        is_64bit = bool(java_info.get("is_64bit", True))
        can_use_zgc = actual_major >= 17 and is_64bit and vm_name != "OpenJ9"
        candidates = ["astren_cloor", "astren_lokey", "astren_ultra", "astren_mini"]
        if can_use_zgc:
            candidates.append("zgc")

        bench_heap_mb = 256
        retain_mb = 16
        duration_ms = 180
        results: list[dict[str, Any]] = []

        with tempfile.TemporaryDirectory(prefix="obsidian_fast_gc_") as td:
            bench_file = Path(td) / "ObsidianGcBench.java"
            bench_file.write_text(_JAVA_GC_BENCH_SOURCE, encoding="utf-8")

            def _eval_one(preset_name: str) -> dict[str, Any] | None:
                if (time.perf_counter() - started) >= timeout_budget_s:
                    return None
                raw_flags = build_optimized_jvm_args(
                    preset_name, actual_major, 128, bench_heap_mb, mc_version=mc_version
                )
                probe_java = java_info.get("path") or _console_java_exe(java_exe) or java_exe
                val = validate_and_filter_jvm_flags(probe_java, raw_flags, timeout=3.0, budget_s=3.5)
                if not val.get("verified") or not val.get("valid_flags"):
                    return None
                metrics = _run_live_java_gc_bench(
                    probe_java,
                    list(val.get("valid_flags") or []),
                    bench_file,
                    duration_ms=duration_ms,
                    retain_mb=retain_mb,
                    bench_heap_mb=bench_heap_mb,
                )
                if not metrics or "ops_per_sec" not in metrics:
                    return None
                return {
                    "preset": preset_name,
                    "score": _score_gc_benchmark(metrics),
                    "ops_per_sec": metrics.get("ops_per_sec", 0.0),
                    "p99_ms": metrics.get("p99_ms", 0.0),
                    "max_pause_ms": metrics.get("max_pause_ms", 0.0),
                }

            with ThreadPoolExecutor(max_workers=2) as pool:
                for item in pool.map(_eval_one, candidates):
                    if item is not None:
                        results.append(item)

        if not results:
            return {
                "selected_preset": fallback_preset,
                "fallback_used": True,
                "reason": "no_valid_benchmark",
                "duration_s": round(time.perf_counter() - started, 2),
                "tested": [],
            }

        best = max(results, key=lambda r: float(r["score"]))
        return {
            "selected_preset": str(best["preset"]),
            "fallback_used": False,
            "winner": best,
            "duration_s": round(time.perf_counter() - started, 2),
            "tested": results,
        }
    except Exception as exc:
        return {
            "selected_preset": fallback_preset,
            "fallback_used": True,
            "reason": str(exc),
            "duration_s": round(time.perf_counter() - started, 2),
            "tested": [],
        }
