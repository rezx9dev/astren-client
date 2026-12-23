"""Astren Client — Modular FPS & Performance Optimization Engine.

All JVM flag tuning, Linux/GPU launch environment boosters, Minecraft options.txt
optimization (with automatic .orig.bak/.bak safety backups), and hardware-aware
performance mod config generation live here so the core launcher engine stays
clean and easy to maintain.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import time
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from launcher.platform_utils import is_macos

from launcher.config import (
    CACHE_DIR,
    DEFAULT_SYSTEM_RAM_MB,
)

AIKAR_FLAGS = [
    "-XX:+UseG1GC",
    "-XX:+ParallelRefProcEnabled",
    "-XX:MaxGCPauseMillis=200",
    "-XX:+UnlockExperimentalVMOptions",
    "-XX:+DisableExplicitGC",
    "-XX:+AlwaysPreTouch",
    "-XX:+UseStringDeduplication",
    "-XX:G1NewSizePercent=30",
    "-XX:G1MaxNewSizePercent=40",
    "-XX:G1HeapRegionSize=8M",
    "-XX:G1ReservePercent=20",
    "-XX:G1HeapWastePercent=5",
    "-XX:G1MixedGCCountTarget=8",
    "-XX:InitiatingHeapOccupancyPercent=15",
    "-XX:G1MixedGCLiveThresholdPercent=90",
    "-XX:G1RSetUpdatingPauseTimePercent=5",
    "-XX:SurvivorRatio=32",
    "-XX:SoftRefLRUPolicyMSPerMB=1000",
    "-XX:CompileThreshold=1500",
]

FPS_FLAGS = [
    "-XX:+UnlockExperimentalVMOptions",
    "-XX:+UseG1GC",
    "-XX:+ParallelRefProcEnabled",
    "-XX:+AlwaysPreTouch",
    "-XX:+DisableExplicitGC",
    "-XX:+PerfDisableSharedMem",
    "-XX:+UseStringDeduplication",
    "-XX:+DoEscapeAnalysis",
    "-XX:+EliminateAllocations",
    "-XX:+UseSuperWord",
    "-XX:+OptimizeStringConcat",
    "-XX:MaxGCPauseMillis=20",
    "-XX:G1HeapRegionSize=8M",
    "-XX:G1NewSizePercent=28",
    "-XX:G1MaxNewSizePercent=45",
    "-XX:G1ReservePercent=20",
    "-XX:G1MixedGCCountTarget=8",
    "-XX:InitiatingHeapOccupancyPercent=20",
    "-XX:MaxTenuringThreshold=1",
    "-XX:SurvivorRatio=32",
]

from launcher.platform_utils import is_linux, is_windows
from launcher.rust_bridge import rust_build_jvm_args, rust_tune_options


def _dedupe_flags(flags: list[str]) -> list[str]:
    """Preserve order while removing exact duplicate JVM flags."""
    seen: set[str] = set()
    out: list[str] = []
    for f in flags:
        if f and f not in seen:
            seen.add(f)
            out.append(f)
    return out


def _write_text_atomic(path: Path, text: str) -> None:
    """Atomically write UTF-8 text via temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=".tmp-", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(text)
        os.replace(tmp_path, path)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def _backup_options_file(options_path: Path) -> None:
    """Preserve original pre-Astren options.txt once (.orig.bak) plus latest backup (.bak)."""
    if not options_path.is_file():
        return
    orig_bak = options_path.with_name(options_path.name + ".orig.bak")
    latest_bak = options_path.with_name(options_path.name + ".bak")
    try:
        if not orig_bak.exists():
            shutil.copy2(options_path, orig_bak)
        shutil.copy2(options_path, latest_bak)
    except OSError:
        pass


def _is_classic_mc(mc_version: str) -> bool:
    """Lightweight check for classic Minecraft versions (<= 1.12.x) without circular imports."""
    m = re.match(r"^(\d+)\.(\d+)", str(mc_version or "").strip())
    if not m:
        return False
    major, minor = int(m.group(1)), int(m.group(2))
    return major == 1 and minor <= 12


def build_optimized_jvm_args(
    preset: str,
    java_major: int,
    min_ram_mb: int,
    max_ram_mb: int,
    custom_args: str = "",
    mc_version: str = "",
) -> list[str]:
    """Build Java-version-safe, zero-crash JVM flags for the selected Astren Boost preset."""
    safe_max = max(512, int(max_ram_mb))
    safe_min = max(256, min(int(min_ram_mb), safe_max))
    if (preset or "").lower() not in ("astren_lokey", "astren_cloor", "astren_mini", "astren_lite", "obsidian_mini", "obsidian_lite"):
        rust_flags = rust_build_jvm_args(preset, java_major, safe_min, safe_max, mc_version=mc_version, custom_args=custom_args, is_win=is_windows(), cores=os.cpu_count() or 4)
        if rust_flags:
            return rust_flags
    base = [
        f"-Xms{safe_min}M",
        f"-Xmx{safe_max}M",
        "-Djava.net.preferIPv4Stack=true",
        "-Djava.net.preferIPv6Addresses=false",
        "-Dvelocity.natives-disabled=true",
        "-Dsun.net.client.defaultConnectTimeout=15000",
        "-Dsun.net.client.defaultReadTimeout=15000",
        "-Dsun.net.inetaddr.ttl=60",
        "-Dnetworkaddress.cache.ttl=60",
        "-Dfml.readTimeout=120",
        "-Dlog4j2.formatMsgNoLookups=true",
        "-Dfml.earlyprogresswindow=false",
        "-Dorg.lwjgl.util.Debug=false",
        "-Dorg.lwjgl.util.DebugAllocator=false",
        "-Dorg.lwjgl.system.stackSize=256",
        "-Djdk.nio.maxCachedBufferSize=262144",
        "-Dsun.rmi.dgc.server.gcInterval=2147483646",
        "-XX:+UnlockExperimentalVMOptions",
        "-Dio.netty.allocator.type=pooled",
        "-Dio.netty.noPreferDirect=false",
        "-XX:+DisableExplicitGC",
        "-XX:+PerfDisableSharedMem",
        "-XX:ReservedCodeCacheSize=512M",
        "-XX:+UseCodeCacheFlushing",
        "-Dorg.lwjgl.opengl.Display.allowSoftwareOpenGL=false",
    ]
    if is_windows():
        base.extend(["-Dsun.java2d.d3d=false", "-Dsun.java2d.noddraw=true", "-Dsun.java2d.ddoffscreen=false"])
    elif is_macos():
        base.extend(["-XstartOnFirstThread", "-Xdock:name=Astren Client", "-Dapple.awt.application.name=Astren Client"])
    if java_major >= 24:
        base.append("-XX:+UseCompactObjectHeaders")
    if safe_max >= 4096 and java_major >= 17:
        base.extend(["-XX:+TieredCompilation", "-XX:ReservedCodeCacheSize=512M"])
    if safe_max <= 30720:
        base.append("-XX:+UseCompressedOops")
    if java_major >= 17:
        base.extend([
            "-XX:+SegmentedCodeCache",
            "-XX:+UseFastUnorderedTimeStamps",
            "-XX:+AlwaysActAsServerClassMachine",
        ])
    if (preset or "").lower() not in ("low_end", "extreme_fps", "low_ram", "astren_mini", "astren_lite", "obsidian_mini", "obsidian_lite", "astren_lokey") and 3072 <= safe_max <= 12288:
        base.append("-XX:+AlwaysPreTouch")
    if java_major <= 8 or _is_classic_mc(mc_version):
        base.extend([
            "-Dfml.ignoreInvalidMinecraftCertificates=true",
            "-Dfml.ignorePatchDiscrepancies=true",
        ])

    p = (preset or "astren_ultra").lower()
    if p == "custom":
        try:
            extra = [a for a in shlex.split(custom_args or "") if a]
        except ValueError:
            extra = [a for a in (custom_args or "").split() if a]
        return _dedupe_flags([*base, *extra])
    if p in ("hyperdrive", "astren_ultra", "obsidian_ultra"):
        # High-throughput G1GC tuned for stable frame pacing & zero singleplayer TPS starvation
        _cores = os.cpu_count() or 4
        _pgc = 2 if _cores <= 4 else (4 if _cores <= 8 else min(8, max(4, _cores // 3)))
        _cgc = max(1, _pgc // 2)
        g1_flags = [
            *base,
            "-XX:+UseG1GC",
            "-XX:+UseStringDeduplication",
            f"-XX:ParallelGCThreads={_pgc}",
            f"-XX:ConcGCThreads={_cgc}",
            "-XX:+ParallelRefProcEnabled",
            "-XX:MaxGCPauseMillis=10",
            "-XX:G1NewSizePercent=30" if safe_max >= 4096 else "-XX:G1NewSizePercent=25",
            "-XX:G1MaxNewSizePercent=50" if safe_max >= 4096 else "-XX:G1MaxNewSizePercent=40",
            "-XX:G1HeapRegionSize=16M" if safe_max >= 4096 else "-XX:G1HeapRegionSize=8M",
            "-XX:G1ReservePercent=20",
            "-XX:InitiatingHeapOccupancyPercent=15",
            "-XX:G1HeapWastePercent=5",
            "-XX:G1MixedGCCountTarget=8",
            "-XX:G1MixedGCLiveThresholdPercent=90",
            "-XX:G1RSetUpdatingPauseTimePercent=5",
            "-XX:MaxTenuringThreshold=1",
            "-XX:SurvivorRatio=32",
            "-XX:SoftRefLRUPolicyMSPerMB=1000",
            *(["-XX:G1PeriodicGCInterval=0"] if java_major >= 17 else []),
        ]
        if safe_max >= 3072:
            g1_flags.append("-XX:+AlwaysPreTouch")
        return _dedupe_flags(g1_flags)
    if p == "astren_cloor":
        # Astren Cloor (v1.0): Flagship Hyper-Turbo Adaptive JVM Engine.
        # - Java 21+: Zero-overhead Generational ZGC (NO StringDedup/CardMark tax, SpikeTolerance=5,
        #   SoftMaxHeapSize=92%, lean ConcGCThreads) + C2 Hyper-Inlining + TLAB 256k + Hardware FMA.
        # - Java <=20: 10ms Ultra-Sliced G1GC + C2 Hyper-Inlining + TLAB 256k + Hardware FMA + NUMA.
        _cores = os.cpu_count() or 4
        _is_high_end = safe_max >= 6144
        _ci_threads = max(4, min(12, _cores // 2)) if _cores >= 8 else max(2, min(8, _cores // 2))
        _tlab_size = "512k" if _is_high_end else "256k"
        _init_cc = "256M" if _is_high_end else "128M"
        _res_cc = "768M" if _is_high_end else "512M"
        _c2_turbo = [
            "-XX:+UnlockExperimentalVMOptions",
            "-XX:+UnlockDiagnosticVMOptions",
            "-XX:+AlwaysActAsServerClassMachine",
            "-XX:+PerfDisableSharedMem",
            "-XX:+DisableExplicitGC",
            "-XX:+UseNUMA",
            "-XX:+UseFastUnorderedTimeStamps",
            "-XX:+UseTLAB",
            "-XX:+ResizeTLAB",
            f"-XX:TLABSize={_tlab_size}",
            "-XX:+DoEscapeAnalysis",
            "-XX:+EliminateAllocations",
            "-XX:+EliminateLocks",
            "-XX:+EliminateAutoBox",
            "-XX:+OptimizeFill",
            "-XX:+OptimizePtrCompare",
            "-XX:+UseFMA",
            "-XX:+SegmentedCodeCache",
            f"-XX:InitialCodeCacheSize={_init_cc}",
            f"-XX:ReservedCodeCacheSize={_res_cc}",
            "-XX:+UseCodeCacheFlushing",
            "-XX:+TieredCompilation",
            "-XX:TieredStopAtLevel=4",
            f"-XX:CICompilerCount={_ci_threads}",
            "-XX:CompileThresholdScaling=0.6",
            "-XX:+UseSuperWord",
            "-XX:+UseVectorCmov",
            "-XX:+OptimizeStringConcat",
            "-XX:+Inline",
            "-XX:MaxInlineSize=80",
            "-XX:InlineSmallCode=3000",
            "-XX:MaxInlineLevel=18",
            "-XX:FreqInlineSize=500",
            "-XX:+UseLoopPredicate",
            "-XX:+RangeCheckElimination",
            "-XX:+AggressiveUnboxing",
            "-XX:LoopUnrollLimit=60",
        ]
        if java_major >= 21 and safe_max >= 256:
            _soft_mb = min(safe_max, max(safe_min, int((safe_max * 0.92) // 32) * 32))
            _cgc = max(2, min(4, _cores // 4)) if _cores >= 12 else max(1, min(2, _cores // 4))
            _pgc = max(4, min(12, _cores // 2)) if _cores >= 12 else max(2, min(8, _cores // 2))
            return _dedupe_flags([
                *base,
                "-XX:+UseZGC",
                *(["-XX:+ZGenerational"] if java_major < 24 else []),
                "-XX:-ZUncommit",
                "-XX:ZAllocationSpikeTolerance=5",
                "-XX:ZCollectionInterval=0",
                "-XX:ZMarkStackSpaceLimit=2G",
                f"-XX:SoftMaxHeapSize={_soft_mb}M",
                f"-XX:ConcGCThreads={_cgc}",
                f"-XX:ParallelGCThreads={_pgc}",
                "-XX:SoftRefLRUPolicyMSPerMB=100",
                "-XX:+AlwaysPreTouch",
                *_c2_turbo,
            ])
        _pgc = max(2, min(6, _cores // 2))
        _cgc = max(1, _pgc // 2)
        return _dedupe_flags([
            *base,
            "-XX:+UseG1GC",
            f"-XX:ParallelGCThreads={_pgc}",
            f"-XX:ConcGCThreads={_cgc}",
            "-XX:+ParallelRefProcEnabled",
            "-XX:+UseCondCardMark",
            "-XX:MaxGCPauseMillis=10",
            "-XX:G1HeapRegionSize=16M" if safe_max >= 4096 else "-XX:G1HeapRegionSize=8M",
            "-XX:G1NewSizePercent=35" if safe_max >= 4096 else "-XX:G1NewSizePercent=25",
            "-XX:G1MaxNewSizePercent=55" if safe_max >= 4096 else "-XX:G1MaxNewSizePercent=45",
            "-XX:G1ReservePercent=18",
            "-XX:InitiatingHeapOccupancyPercent=20",
            "-XX:G1HeapWastePercent=5",
            "-XX:G1MixedGCCountTarget=10",
            "-XX:G1MixedGCLiveThresholdPercent=88",
            "-XX:G1RSetUpdatingPauseTimePercent=5",
            "-XX:MaxTenuringThreshold=1",
            "-XX:SurvivorRatio=32",
            "-XX:SoftRefLRUPolicyMSPerMB=150",
            *(["-XX:G1PeriodicGCInterval=0"] if java_major >= 17 else []),
            *(["-XX:+AlwaysPreTouch"] if safe_max >= 4096 else []),
            *_c2_turbo,
        ])
    if p == "astren_lokey":
        # Astren Lokey (v1.0) (Adaptive Hybrid Engine):
        # - On Java 21+ with >=3GB heap: Hyper-Tuned Generational ZGC (-XX:-ZUncommit, SpikeTolerance=5,
        #   SoftMaxHeapSize=85%, lean ConcGCThreads) built to BEAT stock ZGC in both ops/s and max pause!
        # - On Java <=20 or <3GB low-RAM PCs: 6ms Micro-Sliced G1GC (12 mixed slices, zero AlwaysPreTouch/StringDedup tax).
        _cores = os.cpu_count() or 4
        if java_major >= 21 and safe_max >= 256:
            _soft_mb = min(safe_max, max(safe_min, int((safe_max * 0.90) // 32) * 32))
            _cgc = max(1, min(4, _cores // 4))
            _pgc = max(2, min(6, _cores // 2))
            lokey_zgc = [
                *base,
                "-XX:+UnlockExperimentalVMOptions",
                "-XX:+AlwaysActAsServerClassMachine",
                "-XX:+PerfDisableSharedMem",
                "-XX:+DisableExplicitGC",
                "-XX:+UseFastUnorderedTimeStamps",
                "-XX:+DoEscapeAnalysis",
                "-XX:+EliminateAllocations",
                "-XX:+UseSuperWord",
                "-XX:+OptimizeStringConcat",
                "-XX:+TieredCompilation",
                "-XX:+UseZGC",
                *(["-XX:+ZGenerational"] if java_major < 24 else []),
                "-XX:-ZUncommit",
                "-XX:ZAllocationSpikeTolerance=5",
                "-XX:ZCollectionInterval=0",
                f"-XX:SoftMaxHeapSize={_soft_mb}M",
                f"-XX:ConcGCThreads={_cgc}",
                f"-XX:ParallelGCThreads={_pgc}",
                "-XX:SoftRefLRUPolicyMSPerMB=200",
                "-XX:+AlwaysPreTouch",
            ]
            return _dedupe_flags(lokey_zgc)
        _pgc = max(1, min(4, _cores // 2))
        _cgc = max(1, _pgc // 2)
        return _dedupe_flags([
            *base,
            "-XX:+UseG1GC",
            f"-XX:ParallelGCThreads={_pgc}",
            f"-XX:ConcGCThreads={_cgc}",
            "-XX:+ParallelRefProcEnabled",
            "-XX:MaxGCPauseMillis=6",
            "-XX:G1HeapRegionSize=8M" if safe_max > 4096 else "-XX:G1HeapRegionSize=4M",
            "-XX:G1NewSizePercent=20",
            "-XX:G1MaxNewSizePercent=35",
            "-XX:G1ReservePercent=15",
            "-XX:InitiatingHeapOccupancyPercent=25",
            "-XX:G1HeapWastePercent=5",
            "-XX:G1MixedGCCountTarget=12",
            "-XX:G1MixedGCLiveThresholdPercent=85",
            "-XX:G1RSetUpdatingPauseTimePercent=5",
            "-XX:MaxTenuringThreshold=1",
            "-XX:SurvivorRatio=32",
            "-XX:SoftRefLRUPolicyMSPerMB=250",
            "-XX:+PerfDisableSharedMem",
            "-XX:+DisableExplicitGC",
            "-XX:+DoEscapeAnalysis",
            "-XX:+UseSuperWord",
            "-XX:+OptimizeStringConcat",
            *(["-XX:G1PeriodicGCInterval=0"] if java_major >= 17 else []),
            *(["-XX:CICompilerCount=2"] if _cores <= 2 else []),
        ])
    if p in ("zgc", "zgc_smooth"):
        if java_major >= 24:
            return _dedupe_flags([*base, "-XX:+UseZGC", "-XX:+ZUncommit", "-XX:ZUncommitDelay=300", "-XX:+AlwaysPreTouch"])
        if java_major >= 21:
            return _dedupe_flags([*base, "-XX:+UseZGC", "-XX:+ZGenerational", "-XX:+ZUncommit", "-XX:ZUncommitDelay=300", "-XX:+AlwaysPreTouch"])
        if java_major >= 17:
            return _dedupe_flags([*base, "-XX:+UseZGC", "-XX:+ZUncommit", "-XX:+AlwaysPreTouch"])
        return _dedupe_flags([*base, *FPS_FLAGS])
    if p in ("astren_mini", "astren_lite", "obsidian_mini", "obsidian_lite", "extreme_fps", "low_ram", "low_end"):
        # Astren Lite (upgraded extreme_fps): Ultra-lean low-RAM/low-CPU G1GC without AlwaysPreTouch or StringDedup CPU drag
        _cores = os.cpu_count() or 4
        _pgc = max(1, min(3, _cores // 2))
        return _dedupe_flags([
            *base,
            "-XX:+UseG1GC",
            f"-XX:ParallelGCThreads={_pgc}",
            "-XX:ConcGCThreads=1",
            "-XX:+ParallelRefProcEnabled",
            "-XX:MaxGCPauseMillis=8" if p in ("astren_mini", "astren_lite", "obsidian_mini", "obsidian_lite") else "-XX:MaxGCPauseMillis=12",
            "-XX:G1HeapRegionSize=4M",
            "-XX:G1NewSizePercent=20",
            "-XX:G1MaxNewSizePercent=35",
            "-XX:G1ReservePercent=12",
            "-XX:InitiatingHeapOccupancyPercent=25",
            "-XX:G1HeapWastePercent=5",
            "-XX:G1MixedGCCountTarget=8",
            "-XX:G1MixedGCLiveThresholdPercent=88",
            "-XX:G1RSetUpdatingPauseTimePercent=5",
            "-XX:MaxTenuringThreshold=1",
            "-XX:SurvivorRatio=32",
            "-XX:SoftRefLRUPolicyMSPerMB=200",
            *(["-XX:G1PeriodicGCInterval=0"] if java_major >= 17 else []),
            *(["-XX:CICompilerCount=2"] if _cores <= 2 else []),
        ])
    if p == "fps":
        return _dedupe_flags([*base, *FPS_FLAGS])
    return _dedupe_flags([*base, *AIKAR_FLAGS])


_JVM_VALIDATION_CACHE: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}


def _console_java_exe(java_exe: str) -> str:
    """Resolve Windows `javaw.exe` (GUI, no console stdout/stderr) to sibling `java.exe` for probing/benchmarking."""
    exe = str(java_exe or "").strip()
    if not exe:
        return ""
    if exe.lower().endswith("javaw.exe"):
        candidate = exe[:-9] + "java.exe"
        if Path(candidate).is_file():
            return candidate
    return exe


def _win_probe_subprocess_kwargs() -> dict[str, Any]:
    """Return safe subprocess kwargs that prevent hidden/hanging console windows on Windows."""
    kwargs: dict[str, Any] = {"stdin": subprocess.DEVNULL}
    if is_windows():
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return kwargs


def probe_java_runtime(java_exe: str) -> dict[str, Any]:
    """Run `java -version` on the actual JVM binary and parse real version, VM type, and bitness."""
    exe = _console_java_exe(str(java_exe or "").strip())
    if not exe:
        exe = shutil.which("java") or ""
    info: dict[str, Any] = {
        "available": False,
        "path": exe,
        "actual_major": 0,
        "version_string": "",
        "vm_name": "Unknown",
        "is_64bit": True,
        "raw_output": "",
    }
    if not exe:
        return info
    try:
        proc = subprocess.run(
            [exe, "-version"],
            capture_output=True,
            text=True,
            timeout=5,
            **_win_probe_subprocess_kwargs(),
        )
        out = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()
        info["raw_output"] = out
        if proc.returncode != 0 or not out:
            return info
        info["available"] = True
        m_ver = re.search(r'version\s+"([^"]+)"', out)
        if m_ver:
            ver_str = m_ver.group(1)
            info["version_string"] = ver_str
            if ver_str.startswith("1."):
                parts = ver_str.split(".")
                if len(parts) >= 2 and parts[1].isdigit():
                    info["actual_major"] = int(parts[1])
            else:
                m_maj = re.match(r"(\d+)", ver_str)
                if m_maj:
                    info["actual_major"] = int(m_maj.group(1))
        low = out.lower()
        if "openj9" in low or "eclipse openj9" in low:
            info["vm_name"] = "OpenJ9"
        elif "graalvm" in low:
            info["vm_name"] = "GraalVM"
        elif "zulu" in low:
            info["vm_name"] = "Azul Zulu HotSpot"
        elif "temurin" in low or "adoptium" in low:
            info["vm_name"] = "Eclipse Temurin HotSpot"
        elif "corretto" in low:
            info["vm_name"] = "Amazon Corretto HotSpot"
        elif "hotspot" in low or "server vm" in low or "openjdk" in low:
            info["vm_name"] = "OpenJDK HotSpot"
        if "32-bit" in low or "client vm" in low:
            info["is_64bit"] = False
        elif "64-bit" in low:
            info["is_64bit"] = True
    except Exception:
        pass
    return info


def _jvm_output_has_option_error(output: str) -> bool:
    low = (output or "").lower()
    return (
        "unrecognized vm option" in low
        or "could not create the java virtual machine" in low
        or "improperly specified vm option" in low
        or "is diagnostic and must be enabled" in low
        or "is experimental and must be enabled" in low
        or "invalid reservedcodecachesize" in low
        or "error: vm option" in low
    )


def validate_and_filter_jvm_flags(
    java_exe: str,
    flags: list[str],
    timeout: float = 5.0,
    budget_s: float = 8.0,
) -> dict[str, Any]:
    """Empirically test JVM flags against the real Java binary and strip any unsupported/crashing flags."""
    exe = _console_java_exe(str(java_exe or "").strip())
    if not exe or not flags:
        return {"ok": True, "verified": False, "valid_flags": list(flags), "rejected_flags": []}

    cache_key = (exe, tuple(flags))
    cached = _JVM_VALIDATION_CACHE.get(cache_key)
    if cached is not None:
        return {
            "ok": cached["ok"],
            "verified": cached["verified"],
            "valid_flags": list(cached["valid_flags"]),
            "rejected_flags": list(cached["rejected_flags"]),
        }

    deadline = time.monotonic() + max(2.0, float(budget_s))

    # On macOS, -XstartOnFirstThread is valid for GUI apps but `-version` still accepts it.
    # For testing heap flags safely without allocating gigabytes during probe, replace -Xms/-Xmx temporarily.
    def _probe_cmd(test_flags: list[str]) -> tuple[bool, str]:
        remaining = deadline - time.monotonic()
        if remaining <= 0.15:
            return False, "JVM flag probe time budget exceeded"
        safe_test: list[str] = []
        for fl in test_flags:
            if fl.startswith("-Xms") or fl.startswith("-Xmx") or fl == "-XX:+AlwaysPreTouch":
                continue
            safe_test.append(fl)
        try:
            p = subprocess.run(
                [exe, *safe_test, "-version"],
                capture_output=True,
                text=True,
                timeout=min(timeout, max(1.0, remaining)),
                **_win_probe_subprocess_kwargs(),
            )
            combined = ((p.stderr or "") + "\n" + (p.stdout or "")).strip()
            return (p.returncode == 0 and not _jvm_output_has_option_error(combined)), combined
        except Exception as exc:
            return False, str(exc)

    # Fast path: test full list in a single JVM invocation (~60-120ms)
    full_ok, _ = _probe_cmd(flags)
    if full_ok:
        res = {"ok": True, "verified": True, "valid_flags": list(flags), "rejected_flags": []}
        _JVM_VALIDATION_CACHE[cache_key] = res
        return res

    # Verify the java binary itself even works with bare -version
    bare_ok, _ = _probe_cmd([])
    if not bare_ok:
        return {"ok": False, "verified": False, "valid_flags": list(flags), "rejected_flags": []}

    # Separate unlock/heap/property prefixes from testable -XX/-X flags
    unlock_prefix: list[str] = []
    if "-XX:+UnlockExperimentalVMOptions" in flags:
        unlock_prefix.append("-XX:+UnlockExperimentalVMOptions")
    if "-XX:+UnlockDiagnosticVMOptions" in flags:
        unlock_prefix.append("-XX:+UnlockDiagnosticVMOptions")

    rejected: list[dict[str, str]] = []
    kept: list[str] = []

    # Divide-and-conquer batch filter: fast O(k log N) instead of O(N) subprocesses
    def _filter_chunk(chunk: list[str]) -> list[str]:
        if not chunk or time.monotonic() >= deadline:
            return []
        ok, err = _probe_cmd([*unlock_prefix, *chunk])
        if ok:
            return chunk
        if len(chunk) == 1:
            reason = next((ln.strip() for ln in err.splitlines() if ln.strip()), "Unsupported by installed Java")
            rejected.append({"flag": chunk[0], "reason": reason})
            return []
        mid = len(chunk) // 2
        return _filter_chunk(chunk[:mid]) + _filter_chunk(chunk[mid:])

    # Keep -D, -Xms, -Xmx, and unlock flags in order; validate all -XX and other -X flags
    passthrough_indices: set[int] = set()
    test_candidates: list[tuple[int, str]] = []
    for idx, fl in enumerate(flags):
        if fl.startswith("-D") or fl.startswith("-Xms") or fl.startswith("-Xmx") or fl in unlock_prefix:
            passthrough_indices.add(idx)
        else:
            test_candidates.append((idx, fl))

    valid_test_set = set(_filter_chunk([fl for _, fl in test_candidates]))
    for idx, fl in enumerate(flags):
        if idx in passthrough_indices or fl in valid_test_set:
            kept.append(fl)

    # Final verification pass on the complete kept list
    final_ok, _ = _probe_cmd(kept)
    if not final_ok:
        # Ultra-safe minimal fallback if an interaction between two valid flags (e.g. two GCs) caused a conflict
        kept = [fl for fl in flags if fl.startswith(("-Xms", "-Xmx", "-D", "-XstartOnFirstThread", "-Xdock:"))]
        final_ok, _ = _probe_cmd(kept)

    res = {"ok": final_ok, "verified": True, "valid_flags": kept, "rejected_flags": rejected}
    _JVM_VALIDATION_CACHE[cache_key] = res
    return res


def apply_safe_game_optimizations(
    game_dir: Path,
    extreme: bool = False,
    force_update: bool = False,
) -> dict[str, Any]:
    """Create or safely tune FPS-friendly defaults in options.txt (with automatic .bak backup on update)."""
    options_path = Path(game_dir) / "options.txt"
    defaults = {
        "enableVsync": "false",
        "maxFps": "260",
        "entityDistanceScaling": "0.55" if extreme else "0.75",
        "entityShadows": "false" if extreme else "true",
        "clouds": "false" if extreme else "fast",
        "simulationDistance": "6" if extreme else "8",
        "mipmapLevels": "0" if extreme else "2",
        "biomeBlendRadius": "0" if extreme else "1",
        "chunkSectionFadeInTime": "0.0",
        "graphicsMode": "0",
        "prioritizeChunkUpdates": "0",
        "fovEffectScale": "0.0",
        "distortionEffectScale": "0.0",
        "darknessEffectScale": "0.0",
        "screenEffectScale": "0.0",
        "menuBackgroundBlurriness": "0",
        "fullscreenResolution": "",
        "overrideWidth": "0",
        "overrideHeight": "0",
        "syncChunkWrites": "false",
        "pauseOnLostFocus": "false",
        "useVbo": "true",
        "inactivityFpsLimit": "minimized",
        "glDebugVerbosity": "0",
        "narrator": "0",
        "soundCategory_music": "0.0",
    }
    if is_linux():
        defaults["rawMouseInput"] = "false"
    if extreme:
        defaults.update(
            {
                "renderDistance": "8",
                "simulationDistance": "6",
                "particles": "1",
                "clouds": "false",
                "entityShadows": "false",
                "ao": "false",
                "glintSpeed": "0.0",
                "glintStrength": "0.0",
            }
        )

    Path(game_dir).mkdir(parents=True, exist_ok=True)
    if not options_path.exists():
        options_path.write_text("\n".join(f"{k}:{v}" for k, v in defaults.items()) + "\n", encoding="utf-8")
        return {"updated": True, "created": True, "keys": len(defaults), "path": str(options_path)}

    if not force_update:
        return {"updated": False, "created": False, "keys": 0, "path": str(options_path)}

    rust_res = rust_tune_options(options_path, defaults)
    if rust_res is not None:
        return rust_res

    _backup_options_file(options_path)

    lines = options_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        if ":" in line:
            k, _v = line.split(":", 1)
            if k in defaults:
                new_lines.append(f"{k}:{defaults[k]}")
                seen.add(k)
                continue
        new_lines.append(line)
    for k, v in defaults.items():
        if k not in seen:
            new_lines.append(f"{k}:{v}")
    _write_text_atomic(options_path, "\n".join(new_lines) + "\n")
    return {"updated": True, "created": False, "keys": len(defaults), "path": str(options_path)}


def ensure_high_fps_options(game_dir: Path, low_end: bool = False) -> bool:
    """Apply high-FPS-oriented settings in existing options.txt without wiping user keybinds."""
    is_low = bool(low_end)
    options_path = Path(game_dir) / "options.txt"
    if not options_path.exists():
        return False
    try:
        lines = options_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        enforced = {
            "enableVsync": "false",
            "maxFps": "260",
            "fullscreenResolution": "",
            "overrideWidth": "0",
            "overrideHeight": "0",
            "entityShadows": "false",
            "clouds": "false",
            "graphicsMode": "0",
            "ao": "false",
            "particles": "2",
            "renderDistance": "6" if is_low else "8",
            "simulationDistance": "5" if is_low else "6",
            "entityDistanceScaling": "0.40" if is_low else "0.50",
            "chunkBuilderMode": "0",
            "biomeBlendRadius": "0",
            "prioritizeChunkUpdates": "0",
            "mipmapLevels": "0",
            "glDebugVerbosity": "0",
            "useNativeTransport": "true",
            "telemetryOptInExtra": "false",
            "inactivityFpsLimit": "minimized",
            "chunkSectionFadeInTime": "0.0",
            "pauseOnLostFocus": "false",
            "smoothCamera": "false",
            "discreteMouseScroll": "true",
            "menuBackgroundBlurriness": "0",
            "syncChunkWrites": "false",
            "useVbo": "true",
            "narrator": "0",
            "vignette": "false",
            "fovEffectScale": "0.0",
            "distortionEffectScale": "0.0",
            "darknessEffectScale": "0.0",
            "screenEffectScale": "0.0",
            "weatherRadius": "3" if is_low else "5",
            "autosaveIndicator": "false",
        }
        if is_low:
            enforced["glintSpeed"] = "0.0"
            enforced["glintStrength"] = "0.0"
        changed = False
        seen: set[str] = set()
        out_lines: list[str] = []
        for line in lines:
            if ":" not in line:
                out_lines.append(line)
                continue
            k, v = line.split(":", 1)
            if k in enforced:
                seen.add(k)
                if v.strip() != enforced[k]:
                    out_lines.append(f"{k}:{enforced[k]}")
                    changed = True
                else:
                    out_lines.append(line)
            else:
                out_lines.append(line)
        for k, val in enforced.items():
            if k not in seen:
                out_lines.append(f"{k}:{val}")
                changed = True
        if changed:
            _backup_options_file(options_path)
            _write_text_atomic(options_path, "\n".join(out_lines) + "\n")
        return changed
    except OSError:
        return False


def ensure_baseline_fps_options(game_dir: Path, disable_vsync: bool = True) -> dict[str, Any]:
    """Non-destructive baseline FPS tuning applied on every launch so out-of-the-box FPS beats OptiFine.

    Preserves user keybinds, volume, sensitivity, language, FOV, renderDistance, and any maxFps > 60.
    """
    options_path = Path(game_dir) / "options.txt"
    if not options_path.exists():
        return {"updated": False, "keys": 0}
    try:
        lines = options_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        # Zero-visual-loss engine optimizations only: keeps player's graphics, lighting, sky, mipmaps & particles intact!
        enforced = {
            "prioritizeChunkUpdates": "0",
            "chunkBuilderMode": "0",
            "syncChunkWrites": "false",
            "useNativeTransport": "true",
            "chunkSectionFadeInTime": "0.0",
            "glDebugVerbosity": "0",
            "menuBackgroundBlurriness": "0",
            "useVbo": "true",
            "telemetryOptInExtra": "false",
            "inactivityFpsLimit": "minimized",
            "pauseOnLostFocus": "false",
        }
        if disable_vsync:
            enforced["enableVsync"] = "false"

        changed = False
        seen: set[str] = set()
        out_lines: list[str] = []
        for line in lines:
            if ":" not in line:
                out_lines.append(line)
                continue
            k, v = line.split(":", 1)
            val_s = v.strip()
            if k == "maxFps":
                seen.add(k)
                try:
                    cur = int(val_s)
                except ValueError:
                    cur = 60
                if cur <= 60:
                    out_lines.append("maxFps:260")
                    changed = True
                else:
                    out_lines.append(line)
                continue
            if k == "simulationDistance":
                seen.add(k)
                try:
                    sd = int(val_s)
                except ValueError:
                    sd = 6
                if sd > 8:
                    out_lines.append("simulationDistance:6")
                    changed = True
                else:
                    out_lines.append(line)
                continue
            if k in enforced:
                seen.add(k)
                if val_s != enforced[k]:
                    out_lines.append(f"{k}:{enforced[k]}")
                    changed = True
                else:
                    out_lines.append(line)
            else:
                out_lines.append(line)

        if "maxFps" not in seen:
            out_lines.append("maxFps:260")
            changed = True
        for k, val in enforced.items():
            if k not in seen:
                out_lines.append(f"{k}:{val}")
                changed = True

        if changed:
            _backup_options_file(options_path)
            _write_text_atomic(options_path, "\n".join(out_lines) + "\n")
        return {"updated": changed, "keys": len(enforced) + 1}
    except OSError:
        return {"updated": False, "keys": 0}


def _is_mc_26_4_or_newer(mc_version: str) -> bool:
    """Return True if mc_version is Minecraft Java 26.4 or newer (native Vulkan Graphics API support)."""
    raw = (mc_version or "").strip().lower()
    if not raw:
        return False
    m = re.match(r"^(\d+)\.(\d+)", raw)
    if not m:
        return False
    major, minor = int(m.group(1)), int(m.group(2))
    return (major > 26) or (major == 26 and minor >= 4)


def choose_graphics_api_preference(
    gpu_info: dict[str, Any] | None,
    mc_version: str,
    os_name: str = "",
) -> str:
    """Pick the fastest Minecraft 26.4+ Graphics API ('prefer_vulkan' vs 'prefer_opengl') for this GPU/OS."""
    if not _is_mc_26_4_or_newer(mc_version):
        return ""
    gpu = gpu_info or {}
    os_l = (os_name or ("macos" if is_macos() else ("windows" if is_windows() else "linux"))).lower()
    gpu_class = str(gpu.get("gpu_class") or "unknown").lower()
    gpu_name = str(gpu.get("name") or "").lower()

    # macOS Apple Silicon / Metal via MoltenVK vastly outperforms legacy macOS OpenGL 4.1
    if os_l == "macos" or gpu_class == "apple_silicon" or "apple" in gpu_name:
        return "prefer_vulkan"

    # Modern dedicated GPUs & Intel Arc / Iris Xe / Radeon RDNA shine on Vulkan 1.2+
    if gpu_class in ("dedicated_high", "dedicated_mid"):
        return "prefer_vulkan"
    if any(tok in gpu_name for tok in ("rtx", "gtx 16", "rx 5", "rx 6", "rx 7", "rx 8", "rx 9", "arc ", "radeon 780m", "radeon 680m", "iris xe")):
        return "prefer_vulkan"

    # Older integrated / legacy dedicated GPUs often suffer Vulkan driver regressions vs mature OpenGL
    return "prefer_opengl"


def apply_graphics_api_preference(
    game_dir: Path,
    mc_version: str,
    gpu_info: dict[str, Any] | None = None,
    os_name: str = "",
    force_update: bool = False,
) -> dict[str, Any]:
    """Set graphicsApiPreference in options.txt for Minecraft 26.4+ based on hardware capability."""
    pref = choose_graphics_api_preference(gpu_info, mc_version, os_name=os_name)
    if not pref:
        return {"applied": False, "preference": "", "reason": "mc_below_26_4"}

    options_path = Path(game_dir) / "options.txt"
    options_path.parent.mkdir(parents=True, exist_ok=True)
    if not options_path.exists():
        _write_text_atomic(options_path, f"graphicsApiPreference:{pref}\n")
        return {"applied": True, "preference": pref, "created": True}

    try:
        lines = options_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        out_lines: list[str] = []
        found = False
        changed = False
        for line in lines:
            if line.startswith("graphicsApiPreference:"):
                found = True
                cur = line.split(":", 1)[1].strip().lower()
                if force_update or cur in ("", "default"):
                    if cur != pref:
                        out_lines.append(f"graphicsApiPreference:{pref}")
                        changed = True
                    else:
                        out_lines.append(line)
                else:
                    # Respect explicit user override on normal launch
                    out_lines.append(line)
                    pref = cur
            else:
                out_lines.append(line)
        if not found:
            out_lines.append(f"graphicsApiPreference:{pref}")
            changed = True
        if changed:
            _backup_options_file(options_path)
            _write_text_atomic(options_path, "\n".join(out_lines) + "\n")
        return {"applied": changed, "preference": pref, "created": False}
    except OSError:
        return {"applied": False, "preference": pref, "created": False}


def check_renderer_mod_status(mods_dir: Path, mc_version: str = "", loader: str = "fabric") -> dict[str, Any]:
    """Check whether a high-FPS renderer mod (Sodium/Embeddium/VulkanMod/Nvidium) is active in mods/."""
    detected: list[str] = []
    if mods_dir.is_dir():
        for jar in mods_dir.glob("*.jar"):
            low = jar.name.lower()
            for kw, label in (
                ("nvidium", "Nvidium"),
                ("vulkanmod", "VulkanMod"),
                ("sodium", "Sodium"),
                ("embeddium", "Embeddium"),
                ("optifine", "OptiFine"),
            ):
                if kw in low and label not in detected:
                    # Avoid matching sodium-extra or reeses-sodium-options as core Sodium
                    if kw == "sodium" and ("sodium-extra" in low or "reeses" in low or "sodium_extra" in low):
                        continue
                    detected.append(label)
    has_renderer = len(detected) > 0
    warning = ""
    if not has_renderer and loader.lower() != "vanilla":
        warning = (
            f"No high-FPS renderer mod (Sodium/Embeddium/VulkanMod) found in mods/ for MC {mc_version or 'current'} "
            f"({loader}). If this is a brand-new snapshot without Sodium yet, FPS will match Vanilla rather than Sodium."
        )
    return {"has_renderer": has_renderer, "renderers": detected, "warning": warning}


def ensure_linux_mouse_fix(game_dir: Path) -> bool:
    """Prevent Linux XWayland/Wayland GLFW mouse snapback by enforcing rawMouseInput:false in options.txt."""
    options_path = Path(game_dir) / "options.txt"
    try:
        Path(game_dir).mkdir(parents=True, exist_ok=True)
        if not options_path.exists():
            options_path.write_text("rawMouseInput:false\n", encoding="utf-8")
            return True
        raw_text = options_path.read_text(encoding="utf-8", errors="ignore")
        if "rawMouseInput:false" in raw_text:
            return False
        if "rawMouseInput:true" in raw_text:
            updated = raw_text.replace("rawMouseInput:true", "rawMouseInput:false")
        else:
            updated = raw_text.rstrip("\n") + "\nrawMouseInput:false\n"
        options_path.write_text(updated, encoding="utf-8")
        return True
    except OSError:
        return False


def _detect_nvidia_driver_major() -> int | None:
    """Return the installed NVIDIA driver major version (e.g. 470, 550) on Linux, or None."""
    nv_ver = Path("/proc/driver/nvidia/version")
    if nv_ver.exists():
        try:
            text = nv_ver.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"Kernel Module\s+(\d+)\.", text) or re.search(r"\b(\d{3})\.\d+", text)
            if m:
                return int(m.group(1))
        except OSError:
            pass
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
                text=True,
                timeout=1.5,
                stderr=subprocess.DEVNULL,
            ).strip()
            m = re.match(r"(\d+)\.", out)
            if m:
                return int(m.group(1))
        except Exception:
            pass
    return None


def build_linux_launch_env_and_cmd(
    cmd: list[str],
    *,
    use_gamemode: bool = True,
    use_mangohud: bool = False,
    use_discrete_gpu: bool = True,
    display_backend: str = "auto",
    force_linux: bool = False,
    disable_vsync: bool = True,
) -> tuple[list[str], dict[str, str], list[str]]:
    """Wrap Minecraft launch command with Linux gaming boosters, shader caching & Vulkan Wayland fixes."""
    env = os.environ.copy()
    wrapped = list(cmd)
    active_boosts: list[str] = []

    if not (force_linux or is_linux()):
        return wrapped, env, active_boosts

    # High-FPS Linux OpenGL / Vulkan & shader disk cache (without conflicting GL threading)
    if disable_vsync:
        # Force-set (override inherited desktop env vars) to break 60Hz fullscreen VSync locks
        env["vblank_mode"] = "0"
        env["__GL_SYNC_TO_VBLANK"] = "0"
        env["MESA_VK_WSI_PRESENT_MODE"] = "immediate"
        env.setdefault("__GL_THREADED_OPTIMIZATIONS", "1")
        env.setdefault("__GL_SHADER_DISK_CACHE", "1")
        env.setdefault("__GL_SHADER_DISK_CACHE_SKIP_CLEANUP", "1")
        env.setdefault("MESA_SHADER_CACHE_MAX_SIZE", "2G")
        env["SDL_VIDEO_VSYNC"] = "0"
        env["SDL_RENDER_VSYNC"] = "0"
        env["SDL_HINT_RENDER_VSYNC"] = "0"
        env["CLUTTER_VBLANK"] = "none"
        env["GL_SYNC_TO_VBLANK"] = "0"
        env["KWIN_DRM_ALLOW_TEARING"] = "1"
        env["SDL_VIDEO_WAYLAND_ALLOW_TEARING"] = "1"
        env["MUTTER_DEBUG_DISABLE_TRIPLE_BUFFERING"] = "1"
        env["WLR_DRM_NO_ATOMIC"] = "1"
        env["DRI_NO_VSYNC"] = "1"
        env["MESA_GLX_SWAP_INTERVAL"] = "0"
        env["EGL_SWAP_BEHAVIOR"] = "0"
        env["__GL_YIELD"] = "NOTHING"
    env.setdefault("MESA_GLSL_CACHE_DISABLE", "false")
    env.setdefault("SDL_HINT_VIDEO_MINIMIZE_ON_FOCUS_LOSS", "0")
    env.setdefault("__GL_SHADER_DISK_CACHE", "1")
    env.setdefault("__GL_SHADER_DISK_CACHE_SKIP_CLEANUP", "1")
    shader_cache_dir = CACHE_DIR / "shaders"
    try:
        shader_cache_dir.mkdir(parents=True, exist_ok=True)
        env.setdefault("__GL_SHADER_DISK_CACHE_PATH", str(shader_cache_dir))
        env.setdefault("MESA_SHADER_CACHE_DIR", str(shader_cache_dir))
    except OSError:
        pass
    env.setdefault("MESA_SHADER_CACHE_DISABLE", "false")
    env.setdefault("LIBGL_DRI3_DISABLE", "0")
    env.setdefault("__GL_SHADER_DISK_CACHE_SIZE", "2147483648")
    env.setdefault("MESA_SHADER_CACHE_MAX_SIZE", "2G")
    env.setdefault("MESA_DISK_CACHE_SINGLE_FILE", "1")
    env.setdefault("LIBVA_MESSAGING_LEVEL", "0")
    env.setdefault("MESA_LOG_LEVEL", "error")
    env.setdefault("VK_LOADER_DEBUG", "none")
    env.setdefault("SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS", "0")
    env.setdefault("PIPEWIRE_LATENCY", "128/48000")
    env.setdefault("SDL_VIDEO_WAYLAND_ALLOW_LIBDECOR", "0")
    env.setdefault("PULSE_LATENCY_MSEC", "15")
    env.setdefault("ANV_QUEUE_THREAD_DISABLE", "0")
    env.setdefault("SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "0")
    active_boosts.append("ShaderCache")

    has_nvidia = Path("/proc/driver/nvidia").exists() or bool(shutil.which("nvidia-smi"))
    nv_major = _detect_nvidia_driver_major() if has_nvidia else None
    if disable_vsync:
        env["SDL_VIDEO_X11_NET_WM_BYPASS_COMPOSITOR"] = "1"
        env["SDL_HINT_VIDEO_X11_NET_WM_BYPASS_COMPOSITOR"] = "1"
    else:
        env.setdefault("SDL_VIDEO_X11_NET_WM_BYPASS_COMPOSITOR", "1")
        env.setdefault("SDL_HINT_VIDEO_X11_NET_WM_BYPASS_COMPOSITOR", "1")
    env.setdefault("KWIN_USE_BUFFER_AGE", "0")
    env.setdefault("XMODIFIERS", "@im=none")
    env.setdefault("MESA_GLX_FORCE_ALPHA", "0")
    if has_nvidia:
        # Maximize NVIDIA Fullscreen OpenGL/Vulkan throughput without VSync/single-frame stalls
        env.setdefault("__GL_THREADED_OPTIMIZATIONS", "1")
        env.setdefault("__GL_TripleBuffer", "0" if disable_vsync else "1")
        if disable_vsync:
            env.setdefault("__GL_MaxFramesAllowed", "2")
        env.setdefault("__GL_ExperimentalPerfStrategy", "1")
        env.setdefault("__GL_ALLOW_FXAA_USAGE", "0")
        env.setdefault("__GL_ConformantBlitFramebufferScissor", "0")
        if nv_major is not None and nv_major <= 470:
            # Legacy NVIDIA 470 lacks Wayland explicit sync; disabling prevents XWayland frame stalls
            env["__NV_DISABLE_EXPLICIT_SYNC"] = "1"
            env.setdefault("VK_LOADER_LAYERS_DISABLE", "~implicit~")
            active_boosts.append("NVIDIA-Legacy-Tune")
        else:
            env.setdefault("__NV_DISABLE_EXPLICIT_SYNC", "0")
        # Preserve G-Sync / VRR on VRR-capable displays (do not force-disable VRR)
        env.setdefault("__GL_ALLOW_UNOFFICIAL_PROTOCOL", "1")

    if not has_nvidia:
        # Mesa (Intel / AMD) gets major FPS boost from mesa_glthread + RADV Vulkan ICD
        env.setdefault("mesa_glthread", "true")
        env.setdefault("AMD_VULKAN_ICD", "RADV")

    drm_dir = Path("/sys/class/drm")
    drm_cards = (
        sorted(p for p in drm_dir.glob("card[0-9]*") if p.name[4:].isdigit())
        if drm_dir.is_dir()
        else []
    )
    has_multi_gpu = len(drm_cards) >= 2 or Path("/sys/class/drm/card1").exists()
    if use_discrete_gpu and (has_multi_gpu or has_nvidia):
        if has_nvidia and has_multi_gpu:
            env.setdefault("__NV_PRIME_RENDER_OFFLOAD", "1")
            env.setdefault("__GLX_VENDOR_LIBRARY_NAME", "nvidia")
            env.setdefault("__NV_PRIME_RENDER_OFFLOAD_PROVIDER", "NVIDIA-G0")
            env.setdefault("__VK_LAYER_NV_optimus", "NVIDIA_only")
            active_boosts.append("DiscreteGPU")
        elif not has_nvidia and has_multi_gpu:
            try:
                drv = Path("/sys/class/drm/card1/device/driver").resolve().name.lower()
            except OSError:
                drv = ""
            if drv != "nouveau":
                env.setdefault("DRI_PRIME", "1")
                active_boosts.append("DiscreteGPU")

    # Fix VK_ERROR_INITIALIZATION_FAILED on Wayland + NVIDIA legacy drivers
    backend = (display_backend or "auto").strip().lower()
    is_wayland = bool(env.get("WAYLAND_DISPLAY")) or env.get("XDG_SESSION_TYPE", "").lower() == "wayland"
    if backend == "x11":
        env["SDL_VIDEODRIVER"] = "x11"
        env["SDL_VIDEO_DRIVER"] = "x11"
        env["GLFW_PLATFORM"] = "x11"
        active_boosts.append("X11-XWayland")
    elif backend == "wayland":
        env["SDL_VIDEODRIVER"] = "wayland"
        env["SDL_VIDEO_DRIVER"] = "wayland"
        active_boosts.append("Wayland")
    elif is_wayland and nv_major is not None and nv_major <= 470:
        env["SDL_VIDEODRIVER"] = "x11"
        env["SDL_VIDEO_DRIVER"] = "x11"
        env["GLFW_PLATFORM"] = "x11"
        active_boosts.append("XWayland-LegacyNVIDIA")

    if use_mangohud and shutil.which("mangohud"):
        wrapped = ["mangohud", *wrapped]
        active_boosts.append("MangoHud")

    if use_gamemode and shutil.which("ionice"):
        wrapped = ["ionice", "-c", "2", "-n", "0", *wrapped]
        active_boosts.append("FastIO")

    if use_gamemode and shutil.which("gamemoderun"):
        wrapped = ["gamemoderun", *wrapped]
        active_boosts.append("GameMode")

    return wrapped, env, active_boosts


def compute_chunk_builder_threads(cores: int | None = None) -> int:
    """Choose optimal Sodium chunk-builder thread count without starving the render thread."""
    c = int(cores or os.cpu_count() or 4)
    if c <= 2:
        return 1
    if c <= 4:
        return 2
    if c <= 8:
        return max(3, c // 2)
    if c < 16:
        return min(8, c - 4)
    return min(12, max(8, c - 4))


_DEFAULT_BADOPTIMIZATIONS_TXT = (
    "# BadOptimizations configuration\n"
    "enable_lightmap_caching: true\n"
    "lightmap_time_change_needed_for_update: 80\n"
    "enable_sky_color_caching: true\n"
    "skycolor_time_change_needed_for_update: 3\n"
    "enable_debug_renderer_disable_if_not_needed: true\n"
    "enable_particle_manager_optimization: true\n"
    "enable_toast_optimizations: true\n"
    "enable_sky_angle_caching_in_worldrenderer: true\n"
    "enable_entity_renderer_caching: true\n"
    "enable_block_entity_renderer_caching: true\n"
    "enable_entity_flag_caching: true\n"
    "enable_remove_redundant_fov_calculations: true\n"
    "enable_remove_tutorial_if_not_demo: true\n"
    "show_f3_text: true\n"
    "ignore_mod_incompatibilities: false\n"
    "log_config: true\n"
    "config_version: 4\n"
)


_CONFIG_TO_MOD_KEYWORD = {
    "sodium-options.json": "sodium",
    "sodium-extra-options.json": "sodium-extra",
    "particle_core_config.json": "particle",
    "immediatelyfast.json": "immediatelyfast",
    "entityculling.json": "entityculling",
    "moreculling.toml": "moreculling",
    "modernfix-mixins.properties": "modernfix",
    "dynamic_fps.json": "dynamic-fps",
    "ferritecore-mixin.properties": "ferritecore",
    "embeddium-options.json": "embeddium",
    "lithium.properties": "lithium",
    "badoptimizations.txt": "badoptimizations",
    "exordium.json": "exordium",
    "enhancedblockentities.json": "enhancedblockentities",
    "cullleaves.json": "cullleaves",
    "noisium.json": "noisium",
    "vulkanmod_settings.json": "vulkanmod",
    "memoryleakfix.json": "memoryleakfix",
    "particle_core.json": "particle",
    "clumps.json": "clumps",
    "nvidium-config.json": "nvidium",
    "cubes-without-borders.json": "cubes-without-borders",
    "cwb.json": "cubes-without-borders",
    "c2me.toml": "c2me",
}


def tune_performance_mod_configs(
    game_dir: Path,
    overwrite: bool = False,
    gpu_vendor: str = "",
    gpu_class: str = "",
    only_installed: bool = False,
    extreme: bool = False,
) -> dict[str, Any]:
    """Write hardware-aware, high-FPS config files for performance mods (with .orig.bak & .bak backups)."""
    cfg_dir = Path(game_dir) / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    mods_dir = Path(game_dir) / "mods"
    installed_jars = [p.name.lower() for p in mods_dir.glob("*.jar")] if (only_installed and mods_dir.is_dir()) else []
    cores = os.cpu_count() or 4
    chunk_threads = compute_chunk_builder_threads(cores)
    if only_installed and not installed_jars:
        _heal_broken_mod_configs(cfg_dir, gpu_class=gpu_class)
        return {"tuned_count": 0, "files": [], "chunk_builder_threads": chunk_threads}
    is_low_hw = DEFAULT_SYSTEM_RAM_MB <= 6144 or cores <= 4

    written: list[str] = []

    def _write_if_needed(filename: str, content: str) -> None:
        if only_installed:
            kw = _CONFIG_TO_MOD_KEYWORD.get(filename, "")
            if kw and not any(kw in j.replace("_", "-") for j in installed_jars):
                return
        target = cfg_dir / filename
        if overwrite or not target.exists():
            if target.is_file():
                orig_bak = target.with_name(target.name + ".orig.bak")
                latest_bak = target.with_name(target.name + ".bak")
                try:
                    if not orig_bak.exists():
                        shutil.copy2(target, orig_bak)
                    shutil.copy2(target, latest_bak)
                except OSError:
                    pass
            _write_text_atomic(target, content)
            written.append(filename)

    # 1. Sodium
    sodium_cfg = {
        "quality": {
            "weather_quality": "FAST",
            "leaves_quality": "FAST",
            "cloud_quality": "OFF",
            "enable_vignette": False,
            "graphics_quality": "FAST",
            "biome_blend": 0,
            "enable_clouds": False,
        },
        "advanced": {
            "enable_memory_tracing": False,
            "use_advanced_staging_buffers": not is_macos(),
            "use_persistent_mapping": (not is_macos()) and (gpu_class in ("dedicated_high", "dedicated_mid")),
            "cpu_render_ahead_limit": 2 if extreme else 3,
            "chunk_memory_allocator": "ASYNC" if ((not is_macos()) and gpu_class in ("dedicated_high", "dedicated_mid")) else "SWAP",
            "allow_direct_memory_access": not is_macos(),
        },
        "performance": {
            "chunk_builder_threads": chunk_threads,
            "always_defer_chunk_updates_v2": True,
            "animate_only_visible_textures": True,
            "use_entity_culling": True,
            "use_fog_occlusion": True,
            "use_block_face_culling": True,
            "use_compact_vertex_format": True,
            "use_no_error_gl_context": False,
            "use_translucent_face_sorting": False,
        },
    }
    _write_if_needed("sodium-options.json", json.dumps(sodium_cfg, indent=2))

    # 2. Sodium Extra (disables heavy weather/fog/fluid animations for big FPS lift)
    sodium_extra_cfg = {
        "animation_settings": {
            "animation": True,
            "water": not extreme,
            "lava": not extreme,
            "fire": not extreme,
            "portal": not extreme,
            "block_animations": not extreme,
            "sculk_sensor": not extreme,
        },
        "particle_settings": {
            "particles": True,
            "rain_splash": False,
            "block_break": True,
            "block_breaking": True,
            "bubble": not extreme,
            "smoke": False,
            "portal": False,
            "drip": False,
            "dripping_water_lava": False,
        },
        "detail_settings": {
            "sky": True,
            "sun_moon": True,
            "stars": not extreme,
            "rain_snow": not extreme,
            "biome_colors": True,
            "sky_colors": True,
        },
        "render_settings": {
            "global_fog": False,
            "cloud_fog": False,
            "fog_start": 100,
            "light_updates": True,
            "item_frame": True,
            "armor_stand": True,
            "painting": True,
            "piston": True,
            "beacon_beam": True,
            "limit_beacon_beam_height": True,
        },
        "extra_settings": {
            "show_fps": False,
            "show_fps_extended": False,
            "reduce_resolution_on_mac": True,
            "use_adaptive_sync": False,
            "instant_sneak": False,
        },
    }
    _write_if_needed("sodium-extra-options.json", json.dumps(sodium_extra_cfg, indent=2))

    # 3. ImmediatelyFast
    immfast_cfg = {
        "font_atlas_resizing": True,
        "map_atlas_generation": True,
        "hud_batching": True,
        "fast_text_lookup": True,
        "fast_buffer_upload": True,
        "use_fast_buffer_upload": True,
        "skip_rgb_to_bgr_conversion": True,
        "avoid_redundant_framebuffer_switching": True,
        "experimental_sign_text_buffering": True,
        "experimental_screen_batching": True,
        "experimental_disable_error_checking": not is_macos(),
        "dont_add_info_into_debug_hud": True,
    }
    _write_if_needed("immediatelyfast.json", json.dumps(immfast_cfg, indent=2))

    # 4. EntityCulling
    entitycull_cfg = {
        "configVersion": 6,
        "tracingDistance": 16 if extreme else (24 if is_low_hw else (48 if gpu_class == "dedicated_high" else 32)),
        "debugMode": False,
        "sleepDelay": 1,
        "hitboxLimit": 16 if extreme else (24 if is_low_hw else 32),
        "skipBlockEntityCulling": False,
        "skipEntityCulling": False,
        "tickCulling": True,
        "skipMarkerArmorStands": True,
    }
    _write_if_needed("entityculling.json", json.dumps(entitycull_cfg, indent=2))

    # 5. MoreCulling
    moreculling_toml = (
        "enableSodiumMenu = true\n"
        "cloudCulling = true\n"
        "signTextCulling = true\n"
        "rainCulling = true\n"
        "beaconBeamCulling = true\n"
        f"leavesCullingMode = \"{'DEPTH' if extreme else 'FAST'}\"\n"
        f"leavesCullingAmount = {1 if extreme else 2}\n"
        "includeMangroveRoots = true\n"
        "endGatewayCulling = true\n"
        "useBlockStateCulling = true\n"
        "useCustomItemFrameRenderer = true\n"
        "itemFrameMapCulling = true\n"
        "itemFrameLOD = true\n"
        f"itemFrameLODRange = {8 if extreme else 12}\n"
        "itemFrame3FaceCulling = true\n"
        f"itemFrame3FaceCullingRange = {6.0 if extreme else 10.0}\n"
        "paintingCulling = true\n"
        "useItemFrame3FaceCulling = true\n"
    )
    _write_if_needed("moreculling.toml", moreculling_toml)

    # 5b. Particle Core (cuts smoke/potion particle lag spikes)
    particle_core_cfg = {
        "turnOffPotionParticles": "SELF",
        "reduceAllChance": 0.30 if extreme else 0.20,
        "disableParticles": False,
        "byTypeMax": {
            "minecraft:smoke": 36,
            "minecraft:campfire_cosy_smoke": 24,
            "minecraft:campfire_signal_smoke": 24,
        },
    }
    _write_if_needed("particle_core_config.json", json.dumps(particle_core_cfg, indent=2))

    # 6. ModernFix
    modernfix_props = (
        "# Astren Client — High-FPS ModernFix Profile\n"
        "mixin.perf.dynamic_resources=false\n"
        "mixin.perf.faster_item_rendering=true\n"
        "mixin.perf.blast_search_trees=true\n"
        "mixin.perf.deduplicate_location=true\n"
        "mixin.perf.compact_bit_storage=true\n"
        "mixin.perf.clear_mixin_classinfo=false\n"
        "mixin.perf.state_definition_construct=true\n"
        "mixin.perf.thread_priorities=false\n"
        "mixin.perf.faster_texture_stitching=true\n"
        "mixin.perf.worldgen_allocation=true\n"
        "mixin.perf.nbt_memory_usage=true\n"
        "mixin.perf.cache_strongholds=true\n"
        "mixin.perf.dynamic_entity_renderers=true\n"
    )
    _write_if_needed("modernfix-mixins.properties", modernfix_props)

    # 7. DynamicFPS (zero Alt-Tab GC freeze + snappy menu FPS)
    dynamicfps_cfg = {
        "enabled": True,
        "uncap_menu_frame_rate": True,
        "states": {
            "hovered": {"frame_rate_target": 60, "run_garbage_collector": False},
            "unfocused": {"frame_rate_target": 30, "run_garbage_collector": False},
            "abandoned": {"frame_rate_target": 10, "run_garbage_collector": False},
            "invisible": {"frame_rate_target": 1, "run_garbage_collector": False},
        },
    }
    _write_if_needed("dynamic_fps.json", json.dumps(dynamicfps_cfg, indent=2))

    # 8. FerriteCore
    ferrite_props = (
        "# Astren Client — FerriteCore RAM Reduction\n"
        "replaceNeighborLookup=true\n"
        "replacePropertyMap=true\n"
        "cacheMultipartPredicates=true\n"
        "modelSides=true\n"
        "threadedAnvilChunkStorage=true\n"
    )
    _write_if_needed("ferritecore-mixin.properties", ferrite_props)

    # 9. Embeddium (Forge/NeoForge Sodium fork)
    embeddium_cfg = {
        "quality": {
            "weather_quality": "FAST",
            "leaves_quality": "FAST",
            "enable_vignette": False,
            "cloud_quality": "OFF",
        },
        "advanced": {
            "enable_memory_tracing": False,
            "use_advanced_staging_buffers": True,
            "use_persistent_mapping": True,
            "cpu_render_ahead_limit": 3 if gpu_class == "dedicated_high" else 2,
            "chunk_memory_allocator": "ASYNC",
        },
        "performance": {
            "chunk_builder_threads": chunk_threads,
            "always_defer_chunk_updates_v2": True,
            "animate_only_visible_textures": True,
            "use_entity_culling": True,
            "use_fog_occlusion": True,
            "use_block_face_culling": True,
            "use_compact_vertex_format": True,
            "use_no_error_gl_context": False,
        },
    }
    _write_if_needed("embeddium-options.json", json.dumps(embeddium_cfg, indent=2))

    # 10. Lithium
    lithium_props = (
        "# Astren Client — Lithium Tick & AI Engine\n"
        "mixin.ai.poi=true\n"
        "mixin.alloc.chunk_random=true\n"
        "mixin.block.hopper=true\n"
        "mixin.chunk.palette=true\n"
        "mixin.entity.collisions=true\n"
        "mixin.math.fast_util=true\n"
    )
    _write_if_needed("lithium.properties", lithium_props)

    # 11. BadOptimizations (strictly uses `key: value` colon syntax & exact v4 keys)
    badopt_txt = _DEFAULT_BADOPTIMIZATIONS_TXT
    _write_if_needed("badoptimizations.txt", badopt_txt)

    # 12. Exordium
    exordium_cfg = {
        "enabled": True,
        "fps": 20 if is_low_hw else 30,
        "custom_gui_fps": True,
        "hotbar": True,
        "experience_bar": True,
        "boss_bar": True,
        "scoreboard": True,
        "chat": True,
        "player_list": True,
    }
    _write_if_needed("exordium.json", json.dumps(exordium_cfg, indent=2))

    # 13. Enhanced Block Entities
    ebe_cfg = {
        "render_enhanced_chests": True,
        "render_enhanced_signs": True,
        "render_enhanced_bells": True,
        "render_enhanced_beds": True,
        "render_enhanced_shulker_boxes": True,
        "render_enhanced_decorated_pots": True,
        "chest_ao": not extreme,
        "sign_ao": not extreme,
        "bell_ao": not extreme,
        "bed_ao": not extreme,
        "shulker_box_ao": not extreme,
        "decorated_pot_ao": False,
        "christmas_chests": "disabled",
        "sign_text_rendering": "smart",
        "experimental_chests": True,
        "experimental_beds": True,
        "experimental_signs": True,
    }
    _write_if_needed("enhancedblockentities.json", json.dumps(ebe_cfg, indent=2))

    # 14. Cull Leaves
    cullleaves_cfg = {
        "enabled": True,
        "cullRoots": True,
        "cullMangroveRoots": True,
    }
    _write_if_needed("cullleaves.json", json.dumps(cullleaves_cfg, indent=2))

    # 16. Noisium (fast singleplayer chunk population / worldgen FPS boost)
    noisium_cfg = {
        "enabled": True,
        "noisiumChunkPopulation": True,
    }
    _write_if_needed("noisium.json", json.dumps(noisium_cfg, indent=2))

    # 17. MemoryLeakFix
    _write_if_needed("memoryleakfix.json", json.dumps({"active": True, "fixBiomeTemperature": True}, indent=2))

    # 18. Particle Core (cull unseen particles, keep PvP hits crisp)
    _write_if_needed("particle_core.json", json.dumps({
        "reduceAllChance": 0.35 if extreme else (0.15 if is_low_hw else 0.0),
        "disableParticles": False,
        "byTypeReductions": {},
        "cullUnderwaterParticles": True,
        "optimizeParticleRendering": True,
    }, indent=2))

    # 19. VulkanMod (ultra-low-latency Vulkan settings when Vulkan backend is used)
    _write_if_needed("vulkanmod_settings.json", json.dumps({
        "frameQueueSize": 2 if gpu_class == "dedicated_high" else 3,
        "indirectDraw": True,
        "uniqueOpaqueLayer": True,
        "backfaceCulling": True,
        "advCulling": 2 if is_low_hw else 1,
        "entityCulling": True,
        "guiOptimizations": True,
        "vsync": False,
        "fpsLimit": 260,
        "windowMode": 0,
    }, indent=2))

    # 20. Clumps (merge nearby XP orbs aggressively)
    _write_if_needed("clumps.json", json.dumps({"radius": 3.5, "enabled": True}, indent=2))

    # 21. Nvidium (NVIDIA Turing+ Mesh Shaders — massive FPS lift on GTX 16xx / RTX 20xx-50xx)
    if (gpu_vendor or "").lower() == "nvidia":
        nvidium_cfg = {
            "enable_nvidium": True,
            "automatic_memory": True,
            "max_geometry_memory": 2048 if gpu_class == "dedicated_high" else 1024,
            "async_bfs": True,
            "translucency_sorting_level": "NONE",
            "region_keep_distance": 32,
        }
        _write_if_needed("nvidium-config.json", json.dumps(nvidium_cfg, indent=2))

    # 22. Cubes Without Borders (True Borderless Fullscreen — eliminates window borders, taskbar overlap & alt-tab flicker)
    _cwb_os_type = "windows:borderless" if is_windows() else ("macos:borderless" if is_macos() else "linux:windowed")
    cwb_cfg = {
        "fullscreenType": "BORDERLESS",
        "borderlessFullscreen": True,
        "borderlessFullscreenType": _cwb_os_type,
        "preferredFullscreenType": _cwb_os_type,
        "disableMacosFullscreen": True,
        "autoSwitchOnFocusLoss": False,
        "customFullscreenSize": False,
    }
    _write_if_needed("cubes-without-borders.json", json.dumps(cwb_cfg, indent=2))
    _write_if_needed("cwb.json", json.dumps(cwb_cfg, indent=2))

    # 23. C2ME (Concurrent Chunk Management Engine — multi-core chunk gen & I/O)
    c2me_workers = max(2, min(8, cores // 2))
    c2me_toml = (
        "# Astren Client — C2ME Multi-Core Chunk Engine\n"
        "[ioSystem]\n"
        "async = true\n"
        "replaceImpl = true\n"
        "[generalOptimizations]\n"
        "optimizeMemoryUsage = true\n"
        f"defaultGlobalExecutorParallelism = {c2me_workers}\n"
    )
    _write_if_needed("c2me.toml", c2me_toml)

    # Auto-heal dangerous v2.3 flags in existing user configs even when overwrite=False
    _heal_broken_mod_configs(cfg_dir, gpu_class=gpu_class)

    return {"tuned_count": len(written), "files": written, "chunk_builder_threads": chunk_threads}


# Dynamic FPS >= 3.11.11 renamed the enum constant PowerState.HIDDEN to
# PowerState.INVISIBLE, so a config/dynamic_fps.json written by an older Obsidian
# Client aborts Minecraft before any mod code runs with:
#   No enum constant dynamic_fps.impl.PowerState.HIDDEN   (exit code 4294967295)
DYNAMICFPS_LEGACY_STATE = "hidden"
DYNAMICFPS_CURRENT_STATE = "invisible"
DYNAMICFPS_RENAME_VERSION = (3, 11, 11)


def _detect_dynamic_fps_version(config_dir: Path) -> tuple[int, ...] | None:
    """Parse the installed Dynamic FPS version tuple from sibling mods/, if present."""
    mods_dir = Path(config_dir).parent / "mods"
    if not mods_dir.is_dir():
        return None
    for jar in sorted(mods_dir.iterdir()):
        name = jar.name.lower()
        if not name.endswith(".jar"):
            continue
        if not (name.startswith("dynamic-fps-") or name.startswith("dynamic_fps-")):
            continue
        m = re.search(r"dynamic[-_]fps[-_](\d+)\.(\d+)(?:\.(\d+))?", name)
        if m:
            parts = [int(m.group(1)), int(m.group(2))]
            if m.group(3) is not None:
                parts.append(int(m.group(3)))
            return tuple(parts)
    return None


def migrate_dynamic_fps_power_states(config_dir: Path) -> bool:
    """Align ``states.hidden`` / ``states.invisible`` in dynamic_fps.json with the installed mod.

    Dynamic FPS >= 3.11.11 expects ``invisible``; older releases (< 3.11.11) expect
    ``hidden``. When no Dynamic FPS jar is found in sibling ``mods/``, defaults to
    ``invisible`` (current releases). Preserves the stored value verbatim and writes
    atomically. Returns True when the file was rewritten, False otherwise.
    """
    path = Path(config_dir) / "dynamic_fps.json"
    try:
        if not path.is_file():
            return False
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    states = data.get("states")
    if not isinstance(states, dict):
        return False
    installed_ver = _detect_dynamic_fps_version(config_dir)
    if installed_ver is not None and installed_ver < DYNAMICFPS_RENAME_VERSION:
        src_key, dst_key = DYNAMICFPS_CURRENT_STATE, DYNAMICFPS_LEGACY_STATE
    else:
        src_key, dst_key = DYNAMICFPS_LEGACY_STATE, DYNAMICFPS_CURRENT_STATE
    if src_key not in states:
        return False
    legacy_value = states.pop(src_key)
    if dst_key not in states:
        states[dst_key] = legacy_value
    try:
        _write_text_atomic(path, json.dumps(data, indent=2))
    except OSError:
        return False
    return True


def _heal_broken_mod_configs(config_dir: Path, gpu_class: str = "") -> list[str]:
    """Repair known crash-inducing or FPS-capping keys in existing v2.3 mod config files."""
    healed: list[str] = []
    # 0. Migrate legacy Dynamic FPS state names (PowerState.HIDDEN -> INVISIBLE).
    if migrate_dynamic_fps_power_states(config_dir):
        healed.append("dynamic_fps.json")
    # 1. Heal Sodium (macOS/Intel crash flags + cpu_render_ahead_limit=0 stall)
    sod_path = config_dir / "sodium-options.json"
    if sod_path.is_file():
        try:
            data = json.loads(sod_path.read_text(encoding="utf-8"))
            changed = False
            perf = data.get("performance")
            if isinstance(perf, dict):
                if perf.get("use_no_error_gl_context") is True:
                    perf["use_no_error_gl_context"] = False
                    changed = True
                for zvl_key in (
                    "use_block_face_culling",
                    "use_fog_occlusion",
                    "use_entity_culling",
                    "use_compact_vertex_format",
                    "always_defer_chunk_updates_v2",
                    "animate_only_visible_textures",
                ):
                    if perf.get(zvl_key) is not True:
                        perf[zvl_key] = True
                        changed = True
            adv = data.get("advanced")
            if isinstance(adv, dict):
                if adv.get("cpu_render_ahead_limit") == 0:
                    adv["cpu_render_ahead_limit"] = 3
                    changed = True
                if is_macos() or gpu_class != "dedicated_high":
                    if adv.get("use_persistent_mapping") is True:
                        adv["use_persistent_mapping"] = False
                        changed = True
                    if adv.get("chunk_memory_allocator") == "ASYNC":
                        adv["chunk_memory_allocator"] = "SWAP"
                        changed = True
            if changed:
                _write_text_atomic(sod_path, json.dumps(data, indent=2))
                healed.append("sodium-options.json")
        except (OSError, ValueError):
            pass

    # 2. Heal ImmediatelyFast experimental crash flags
    if_path = config_dir / "immediatelyfast.json"
    if if_path.is_file():
        try:
            data = json.loads(if_path.read_text(encoding="utf-8"))
            changed = False
            for k in ("experimental_disable_error_checking", "experimental_screen_batching", "experimental_sign_text_buffering"):
                if data.get(k) is True:
                    data[k] = False
                    changed = True
            if changed:
                _write_text_atomic(if_path, json.dumps(data, indent=2))
                healed.append("immediatelyfast.json")
        except (OSError, ValueError):
            pass

    # 2b. Heal Sodium Extra Adaptive VSync (locks fullscreen to 50-61 FPS!)
    se_path = config_dir / "sodium-extra-options.json"
    if se_path.is_file():
        try:
            se_data = json.loads(se_path.read_text(encoding="utf-8"))
            extra = se_data.get("extra_settings")
            if isinstance(extra, dict):
                se_changed = False
                if extra.get("use_adaptive_sync") is True:
                    extra["use_adaptive_sync"] = False
                    se_changed = True
                if extra.get("show_fps") is True:
                    extra["show_fps"] = False
                    se_changed = True
                if extra.get("show_fps_extended") is True:
                    extra["show_fps_extended"] = False
                    se_changed = True
                if se_changed:
                    _write_text_atomic(se_path, json.dumps(se_data, indent=2))
                    healed.append("sodium-extra-options.json")
        except (OSError, ValueError):
            pass

    # 3. Heal ModernFix crash mixins
    mf_path = config_dir / "modernfix-mixins.properties"
    if mf_path.is_file():
        try:
            raw = mf_path.read_text(encoding="utf-8")
            fixed = raw.replace("mixin.perf.dynamic_resources=true", "mixin.perf.dynamic_resources=false")
            fixed = fixed.replace("mixin.perf.clear_mixin_classinfo=true", "mixin.perf.clear_mixin_classinfo=false")
            if fixed != raw:
                _write_text_atomic(mf_path, fixed)
                healed.append("modernfix-mixins.properties")
        except OSError:
            pass

    # 4. Heal broken BadOptimizations config (`=` syntax or typo `enable_skycolor_caching`)
    bo_path = config_dir / "badoptimizations.txt"
    if bo_path.is_file():
        try:
            raw_bo = bo_path.read_text(encoding="utf-8")
            non_comment_lines = [
                ln.strip() for ln in raw_bo.splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            has_equals_bug = any(("=" in ln and ":" not in ln) for ln in non_comment_lines)
            has_typo_key = "enable_skycolor_caching" in raw_bo
            if has_equals_bug or has_typo_key:
                _write_text_atomic(bo_path, _DEFAULT_BADOPTIMIZATIONS_TXT)
                healed.append("badoptimizations.txt")
        except OSError:
            pass

    # 5. Heal VulkanMod VSync / 60 FPS cap
    vk_path = config_dir / "vulkanmod_settings.json"
    if vk_path.is_file():
        try:
            vk_data = json.loads(vk_path.read_text(encoding="utf-8"))
            vk_changed = False
            if vk_data.get("vsync") is True:
                vk_data["vsync"] = False
                vk_changed = True
            if isinstance(vk_data.get("fpsLimit"), int) and 0 < vk_data["fpsLimit"] <= 60:
                vk_data["fpsLimit"] = 260
                vk_changed = True
            if vk_changed:
                _write_text_atomic(vk_path, json.dumps(vk_data, indent=2))
                healed.append("vulkanmod_settings.json")
        except (OSError, ValueError):
            pass

    # 6. Heal Cubes Without Borders 60Hz compositor/DWM lock
    for cwb_name in ("cubes-without-borders.json", "cwb.json"):
        cwb_p = config_dir / cwb_name
        if cwb_p.is_file():
            try:
                cwb_d = json.loads(cwb_p.read_text(encoding="utf-8"))
                if isinstance(cwb_d, dict):
                    if is_linux():
                        needs_fix = (
                            cwb_d.get("fullscreenType") != "FULLSCREEN"
                            or cwb_d.get("borderlessFullscreen") is not False
                            or cwb_d.get("borderlessFullscreenType") in (None, "", "windows:windowed", "linux:windowed", "linux:borderless")
                        )
                        if needs_fix:
                            cwb_d["fullscreenType"] = "FULLSCREEN"
                            cwb_d["borderlessFullscreen"] = False
                            cwb_d["borderlessFullscreenType"] = "linux:fullscreen"
                            cwb_d["preferredFullscreenType"] = "linux:fullscreen"
                            _write_text_atomic(cwb_p, json.dumps(cwb_d, indent=2))
                            healed.append(cwb_name)
                    elif cwb_d.get("borderlessFullscreenType") in (None, "", "windows:windowed"):
                        target_mode = "windows:borderless" if is_windows() else "macos:borderless"
                        cwb_d["borderlessFullscreenType"] = target_mode
                        cwb_d["preferredFullscreenType"] = target_mode
                        _write_text_atomic(cwb_p, json.dumps(cwb_d, indent=2))
                        healed.append(cwb_name)
            except (OSError, ValueError):
                pass

    return healed


def restore_options_backup(game_dir: Path) -> dict[str, Any]:
    """Restore user's original pre-Astren options.txt and mod configs from .orig.bak backups."""
    restored: list[str] = []
    opts = Path(game_dir) / "options.txt"
    orig_opts = Path(game_dir) / "options.txt.orig.bak"
    if orig_opts.is_file():
        shutil.copy2(orig_opts, opts)
        restored.append("options.txt")
    cfg_dir = Path(game_dir) / "config"
    if cfg_dir.is_dir():
        for bak in cfg_dir.glob("*.orig.bak"):
            target = bak.with_name(bak.name[: -len(".orig.bak")])
            try:
                shutil.copy2(bak, target)
                restored.append(f"config/{target.name}")
            except OSError:
                pass
    return {"restored": restored, "count": len(restored)}


def get_fps_optimization_summary(
    preset: str = "astren_ultra",
    java_major: int = 21,
    game_dir: Path | None = None,
) -> dict[str, Any]:
    """Return a developer-friendly summary of the active hardware-aware FPS tuning profile."""
    cores = os.cpu_count() or 4
    low_hw = DEFAULT_SYSTEM_RAM_MB <= 6144 or cores <= 4
    rec_ram = 2048 if low_hw else min(6144, max(4096, DEFAULT_SYSTEM_RAM_MB // 2))
    sample_flags = build_optimized_jvm_args(preset, java_major, min(1024, rec_ram), rec_ram)
    if game_dir is not None:
        cfg_dir = Path(game_dir) / "config"
        mod_cfg_count = sum(1 for fname in _CONFIG_TO_MOD_KEYWORD if (cfg_dir / fname).is_file())
    else:
        mod_cfg_count = len(_CONFIG_TO_MOD_KEYWORD)
    return {
        "cpu_cores": cores,
        "system_ram_mb": DEFAULT_SYSTEM_RAM_MB,
        "hardware_tier": "low_end" if low_hw else "standard_or_high",
        "preset": preset,
        "chunk_builder_threads": compute_chunk_builder_threads(cores),
        "tuned_mod_configs_count": mod_cfg_count,
        "jvm_flags_count": len(sample_flags),
    }
def detect_native_fullscreen_resolution() -> str:
    """Detect native high-refresh (>60Hz) fullscreen mode string (e.g. '1920x1080@144:24') so GLFW never falls back to 60Hz."""
    try:
        if is_windows():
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
                if dm.dmPelsWidth >= 640 and dm.dmPelsHeight >= 480 and dm.dmDisplayFrequency > 60:
                    bpp = int(dm.dmBitsPerPel) if dm.dmBitsPerPel in (24, 32) else 24
                    return f"{int(dm.dmPelsWidth)}x{int(dm.dmPelsHeight)}@{int(dm.dmDisplayFrequency)}:{bpp}"
        elif is_linux() and shutil.which("xrandr"):
            proc = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=2)
            if proc.returncode == 0:
                m = re.search(r"(\d{3,4})x(\d{3,4})\s+.*?(\d+(?:\.\d+)?)\*", proc.stdout)
                if m:
                    w, h, hz = int(m.group(1)), int(m.group(2)), int(round(float(m.group(3))))
                    if hz > 60:
                        return f"{w}x{h}@{hz}:24"
    except Exception:
        pass
    return ""


def fix_fullscreen_fps_cap(game_dir: Path, borderless: bool = True, force_uncap: bool = False) -> dict[str, Any]:
    """Prevent Fullscreen 60 FPS / half-refresh locks without overwriting explicit user maxFps > 60."""
    options_path = Path(game_dir) / "options.txt"
    preserve_user_cap = False
    if not force_uncap and options_path.is_file():
        try:
            for raw_line in options_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                if raw_line.startswith("maxFps:"):
                    val = int(raw_line.split(":", 1)[1].strip())
                    if val > 60:
                        preserve_user_cap = True
                    break
        except (OSError, ValueError):
            pass
    native_fs_mode = "" if borderless else detect_native_fullscreen_resolution()
    patches = {
        "enableVsync": "false",
        **({} if preserve_user_cap else {"maxFps": "260"}),
        "fullscreenResolution": native_fs_mode,
        "overrideWidth": "0",
        "overrideHeight": "0",
        "syncChunkWrites": "false",
        "pauseOnLostFocus": "false",
        "useVbo": "true",
        "inactivityFpsLimit": "minimized",
        "glDebugVerbosity": "0",
        "menuBackgroundBlurriness": "0",
    }
    if borderless:
        patches["fullscreen"] = "false"

    rust_res = rust_tune_options(options_path, patches)
    if rust_res is not None:
        rust_res["borderless"] = borderless
        return rust_res

    Path(game_dir).mkdir(parents=True, exist_ok=True)
    if not options_path.exists():
        _write_text_atomic(options_path, "\n".join(f"{k}:{v}" for k, v in patches.items()) + "\n")
        return {"updated": True, "created": True, "keys": len(patches), "borderless": borderless}

    _backup_options_file(options_path)
    lines = options_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    seen: set[str] = set()
    out_lines: list[str] = []
    changed = False
    for line in lines:
        if ":" in line:
            k, v = line.split(":", 1)
            if k in patches:
                seen.add(k)
                if v.strip() != patches[k]:
                    out_lines.append(f"{k}:{patches[k]}")
                    changed = True
                else:
                    out_lines.append(line)
                continue
        out_lines.append(line)
    for k, val in patches.items():
        if k not in seen:
            out_lines.append(f"{k}:{val}")
            changed = True
    if changed:
        _write_text_atomic(options_path, "\n".join(out_lines) + "\n")
    return {"updated": changed, "created": False, "keys": len(patches), "borderless": borderless}
def apply_tier_game_options(game_dir: Path, profile: dict[str, Any]) -> dict[str, Any]:
    """Apply tier-specific renderDistance, simulationDistance & entityDistanceScaling on top of FPS defaults."""
    extreme = bool(profile.get("extreme_options", False))
    res = apply_safe_game_optimizations(game_dir, extreme=extreme, force_update=True)
    ensure_high_fps_options(game_dir, low_end=extreme)

    options_path = Path(game_dir) / "options.txt"
    overrides = {
        "renderDistance": str(profile.get("render_distance", 8)),
        "simulationDistance": str(profile.get("simulation_distance", 6)),
        "entityDistanceScaling": str(profile.get("entity_distance", "0.70")),
        "enableVsync": "false",
        "maxFps": "260",
    }
    rust_res = rust_tune_options(options_path, overrides)
    if rust_res is None and options_path.exists():
        _backup_options_file(options_path)
        lines = options_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        seen: set[str] = set()
        out: list[str] = []
        for line in lines:
            if ":" in line:
                k, _v = line.split(":", 1)
                if k in overrides:
                    out.append(f"{k}:{overrides[k]}")
                    seen.add(k)
                    continue
            out.append(line)
        for k, v in overrides.items():
            if k not in seen:
                out.append(f"{k}:{v}")
        _write_text_atomic(options_path, "\n".join(out) + "\n")
    res["sub_tier"] = profile.get("sub_tier", profile.get("tier", "medium"))
    res["render_distance"] = overrides["renderDistance"]
    return res


def ensure_borderless_fullscreen_config(game_dir: Path) -> bool:
    """Ensure Cubes Without Borders uses windows:borderless (not windows:windowed) so F11 breaks the Windows 60Hz DWM lock."""
    cfg_dir = Path(game_dir) / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    os_mode = "windows:borderless" if is_windows() else ("macos:borderless" if is_macos() else "linux:windowed")
    desired = {
        "fullscreenType": "BORDERLESS",
        "borderlessFullscreen": True,
        "borderlessFullscreenType": os_mode,
        "preferredFullscreenType": os_mode,
        "disableMacosFullscreen": True,
        "autoSwitchOnFocusLoss": False,
        "customFullscreenSize": False,
    }
    wrote_any = False
    for fname in ("cubes-without-borders.json", "cwb.json"):
        cwb_path = cfg_dir / fname
        try:
            current = json.loads(cwb_path.read_text(encoding="utf-8")) if cwb_path.is_file() else {}
            if not isinstance(current, dict):
                current = {}
            changed = False
            for k, v in desired.items():
                if current.get(k) != v:
                    current[k] = v
                    changed = True
            if changed or not cwb_path.is_file():
                _write_text_atomic(cwb_path, json.dumps(current, indent=2))
                wrote_any = True
        except (OSError, ValueError):
            pass
    return wrote_any


def ensure_exclusive_fullscreen_cwb_config(game_dir: Path) -> bool:
    """Set Cubes Without Borders to true Exclusive Fullscreen on Linux so F11 bypasses 60Hz compositor VSync."""
    cfg_dir = Path(game_dir) / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    desired = {
        "fullscreenType": "FULLSCREEN",
        "borderlessFullscreen": False,
        "autoSwitchOnFocusLoss": False,
        "customFullscreenSize": False,
    }
    wrote_any = False
    for fname in ("cubes-without-borders.json", "cwb.json"):
        cwb_path = cfg_dir / fname
        try:
            current = json.loads(cwb_path.read_text(encoding="utf-8")) if cwb_path.is_file() else {}
            if not isinstance(current, dict):
                current = {}
            changed = False
            for k, v in desired.items():
                if current.get(k) != v:
                    current[k] = v
                    changed = True
            if changed or not cwb_path.is_file():
                _write_text_atomic(cwb_path, json.dumps(current, indent=2))
                wrote_any = True
        except (OSError, ValueError):
            pass
    return wrote_any


def configure_windows_gpu_and_fullscreen(java_exe: str, env: dict[str, str] | None = None) -> dict[str, Any]:
    """Force High-Performance discrete GPU and disable Windows Fullscreen Optimizations (60Hz DWM lock) for Java."""
    result: dict[str, Any] = {"applied": False, "targets": []}
    if env is not None:
        env["SHIM_MCCOMPAT"] = "0x800000001"
        env["SDL_VIDEO_VSYNC"] = "0"
        env["__GL_SYNC_TO_VBLANK"] = "0"
        env["vblank_mode"] = "0"
        env["WGL_SWAP_CONTROL"] = "0"
        env["NVIDIA_VSYNC"] = "0"
        env["__GL_THREADED_OPTIMIZATIONS"] = "1"
        env["__GL_MaxFramesAllowed"] = "1"
        env["MESA_VK_WSI_PRESENT_MODE"] = "immediate"
        env["__GL_SHADER_DISK_CACHE"] = "1"
        env["__GL_SHADER_DISK_CACHE_SKIP_CLEANUP"] = "1"
        env["AMD_SHADER_DISK_CACHE_SIZE"] = "1073741824"
        env["SDL_RENDER_VSYNC"] = "0"
        env["SDL_HINT_RENDER_VSYNC"] = "0"
        env.setdefault("SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS", "0")
        env.setdefault("SDL_HINT_VIDEO_MINIMIZE_ON_FOCUS_LOSS", "0")
        env.setdefault("DISABLE_LAYER_AMD_SWITCHABLE_GRAPHICS_1", "1")
        env.setdefault("VK_LOADER_DEBUG", "none")
    if not is_windows() or not java_exe:
        return result
    try:
        import winreg  # type: ignore[import-not-found]
    except Exception:
        return result

    java_path = Path(java_exe).resolve()
    candidates = [java_path]
    if java_path.name.lower() == "java.exe":
        javaw = java_path.with_name("javaw.exe")
        if javaw.exists():
            candidates.append(javaw)
    elif java_path.name.lower() == "javaw.exe":
        java_plain = java_path.with_name("java.exe")
        if java_plain.exists():
            candidates.append(java_plain)

    gpu_key_path = r"Software\Microsoft\DirectX\UserGpuPreferences"
    compat_key_path = r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"
    for exe_p in candidates:
        exe_str = str(exe_p)
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, gpu_key_path, 0, winreg.KEY_SET_VALUE) as key:
                # GpuPreference=2 (High Performance GPU) + SwapEffectUpgradeEnable=0 (prevents DXGI/DWM 60Hz sync on OpenGL javaw.exe)
                winreg.SetValueEx(key, exe_str, 0, winreg.REG_SZ, "GpuPreference=2;SwapEffectUpgradeEnable=0;")
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, compat_key_path, 0, winreg.KEY_SET_VALUE) as key:
                # Disable Windows Fullscreen Optimizations (DWM 60Hz compositor lock on OpenGL Exclusive Fullscreen) + keep DPI crisp
                winreg.SetValueEx(key, exe_str, 0, winreg.REG_SZ, "~ DISABLEDXMAXIMIZEDWINDOWEDMODE HIGHDPIAWARE")
            result["targets"].append(exe_str)
            result["applied"] = True
        except OSError:
            continue
    return result


def set_windows_high_res_timer(enable: bool) -> bool:
    """Request/release 1ms Windows multimedia timer resolution (cuts 15.6ms frame-pacing micro-stutter)."""
    if not is_windows():
        return False
    try:
        import ctypes
        winmm = ctypes.windll.winmm
        rc = winmm.timeBeginPeriod(1) if enable else winmm.timeEndPeriod(1)
        return rc == 0
    except Exception:
        return False


def set_windows_process_priority(pid: int, level: str = "above_normal") -> bool:
    """Safely elevate Minecraft JVM priority on Windows via kernel32 SetPriorityClass."""
    if not is_windows() or not pid or int(pid) <= 0:
        return False
    priority_map = {
        "normal": 0x00000020,
        "above_normal": 0x00008000,
        "high": 0x00000080,
    }
    pclass = priority_map.get((level or "above_normal").strip().lower(), 0x00008000)
    try:
        import ctypes
        PROCESS_SET_INFORMATION = 0x0200
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(PROCESS_SET_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            return bool(k32.SetPriorityClass(handle, pclass))
        finally:
            k32.CloseHandle(handle)
    except Exception:
        return False


def configure_macos_launch_env(env: dict[str, str]) -> dict[str, str]:
    """Apply safe macOS OpenGL/Metal/Retina runtime defaults for MacBook & iMac."""
    env.setdefault("OBJC_DISABLE_INITIALIZE_FORK_SAFETY", "YES")
    env.setdefault("MTL_HUD_ENABLED", "0")
    env.setdefault("NSAppSleepDisabled", "YES")
    # Disable macOS Fullscreen Spaces (prevents WindowServer 60Hz VSync cap on OpenGL/GLFW)
    env["SDL_VIDEO_MAC_FULLSCREEN_SPACES"] = "0"
    env["MTL_SYNC_TO_VBLANK"] = "0"
    env["CGL_SWAP_INTERVAL"] = "0"
    env["MVK_CONFIG_SYNCHRONOUS_QUEUE_SUBMITS"] = "0"
    env["MVK_CONFIG_PREFILL_METAL_COMMAND_BUFFERS"] = "0"
    env.setdefault("CA_ASSERT_MAIN_THREAD_TRANSACTIONS", "0")
    env.setdefault("MALLOC_NANO_ZONE", "0")
    # Apple Silicon Metal / MoltenVK & SDL3 ProMotion 120Hz+ optimizations
    env["MVK_CONFIG_USE_METAL_ARGUMENT_BUFFERS"] = "1"
    env["MVK_CONFIG_FAST_MATH_ENABLED"] = "1"
    env["MVK_CONFIG_RESUME_LOST_DEVICE"] = "1"
    env["MVK_CONFIG_FULL_IMAGE_VIEW_SWIZZLE"] = "0"
    env.setdefault("MTL_SHADER_VALIDATION", "0")
    env.setdefault("MTL_DEBUG_LAYER", "0")
    env.setdefault("MTL_CAPTURE_ENABLED", "0")
    env.setdefault("VK_LOADER_DEBUG", "none")
    env["SDL_VIDEO_VSYNC"] = "0"
    env["SDL_RENDER_VSYNC"] = "0"
    env["SDL_HINT_RENDER_VSYNC"] = "0"
    env.setdefault("SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS", "0")
    env.setdefault("SDL_HINT_VIDEO_MINIMIZE_ON_FOCUS_LOSS", "0")
    return env


def build_macos_launch_env_and_cmd(
    cmd: list[str],
    base_env: dict[str, str] | None = None,
    prevent_sleep: bool = True,
    force_macos: bool = False,
) -> tuple[list[str], dict[str, str], list[str]]:
    """Build optimized macOS launch command & environment for MacBook & iMac."""
    env = dict(os.environ if base_env is None else base_env)
    wrapped = list(cmd)
    boosts: list[str] = []
    if not force_macos and not is_macos():
        return wrapped, env, boosts
    configure_macos_launch_env(env)
    boosts.extend(["NoAppNap", "MetalTune", "MoltenVK"])
    if prevent_sleep:
        caff = shutil.which("caffeinate") or ("/usr/bin/caffeinate" if Path("/usr/bin/caffeinate").is_file() else None)
        if caff:
            wrapped = [caff, "-di", *wrapped]
            boosts.append("Caffeinate")
    return wrapped, env, boosts


ASTREN_MUTE_MUSIC_PACK = "obsidian_mute_music.zip"
ASTREN_MUTE_MUSIC_MOD = "astrenclient-music-mute.jar"

MINECRAFT_MUSIC_EVENTS: tuple[str, ...] = (
    "music.creative",
    "music.credits",
    "music.dragon",
    "music.end",
    "music.game",
    "music.menu",
    "music.under_water",
    "music.nether.basalt_deltas",
    "music.nether.crimson_forest",
    "music.nether.nether_wastes",
    "music.nether.soul_sand_valley",
    "music.nether.warped_forest",
    "music.overworld.badlands",
    "music.overworld.bamboo_jungle",
    "music.overworld.cherry_grove",
    "music.overworld.deep_dark",
    "music.overworld.desert",
    "music.overworld.dripstone_caves",
    "music.overworld.flower_forest",
    "music.overworld.forest",
    "music.overworld.frozen_peaks",
    "music.overworld.grove",
    "music.overworld.jagged_peaks",
    "music.overworld.jungle",
    "music.overworld.lush_caves",
    "music.overworld.meadow",
    "music.overworld.old_growth_taiga",
    "music.overworld.snowy_slopes",
    "music.overworld.sparse_jungle",
    "music.overworld.stony_peaks",
    "music.overworld.swamp",
)


def ensure_music_mute_mod(game_dir: Path, mc_version: str = "", loader: str = "fabric") -> dict[str, Any]:
    """Install/enforce an un-disableable asset-only mod JAR (`mods/astrenclient-music-mute.jar`).

    Because Minecraft loads mod JAR `assets/minecraft/sounds.json` as a mandatory built-in mod resource
    on Fabric, Quilt, Forge, and NeoForge, the player cannot disable it in the Resource Packs menu.
    Also removes any legacy `resourcepacks/obsidian_mute_music.zip` and locks `soundCategory_music:0.0`.
    """
    gdir = Path(game_dir)
    mods_dir = gdir / "mods"
    mods_dir.mkdir(parents=True, exist_ok=True)
    mod_path = mods_dir / ASTREN_MUTE_MUSIC_MOD
    disabled_path = mods_dir / f"{ASTREN_MUTE_MUSIC_MOD}.disabled"
    if disabled_path.exists():
        try:
            disabled_path.unlink(missing_ok=True)
        except OSError:
            pass

    sounds_map = {event: {"replace": True, "sounds": []} for event in MINECRAFT_MUSIC_EVENTS}
    pack_meta = {
        "pack": {
            "pack_format": 34,
            "supported_formats": {"min_inclusive": 1, "max_inclusive": 999},
            "min_format": 1,
            "max_format": 999,
            "description": "Astren Client Built-In Music Mute Mod",
        }
    }
    fabric_mod_json = json.dumps({
        "schemaVersion": 1,
        "id": "astrenclient_music_mute",
        "version": "1.0.0",
        "name": "AstrenClient Music Mute",
        "description": "Built-in un-disableable background music mute for Astren Client.",
        "authors": ["AstrenClient"],
        "environment": "client",
        "custom": {"modmenu": {"badges": ["library"], "parent": "minecraft"}},
    }, indent=2) + "\n"
    quilt_mod_json = json.dumps({
        "schema_version": 1,
        "quilt_loader": {
            "group": "com.astrenclient",
            "id": "astrenclient_music_mute",
            "version": "1.0.0",
            "metadata": {"name": "AstrenClient Music Mute"},
            "intermediate_mappings": "net.fabricmc:intermediary",
        },
    }, indent=2) + "\n"
    mods_toml = (
        'modLoader="lowcodefml"\n'
        'loaderVersion="[1,)"\n'
        'license="MIT"\n\n'
        '[[mods]]\n'
        'modId="astrenclient_music_mute"\n'
        'version="1.0.0"\n'
        'displayName="AstrenClient Music Mute"\n'
        'displayTest="IGNORE_ALL_VERSION"\n'
        'description="Built-in un-disableable background music mute for Astren Client."\n'
    )
    manifest = (
        "Manifest-Version: 1.0\n"
        "Implementation-Title: AstrenClient Music Mute\n"
        "Implementation-Version: 1.0.0\n"
    )

    tmp_jar = None
    try:
        with tempfile.NamedTemporaryFile(dir=mods_dir, prefix=".tmp-music-mod-", suffix=".jar", delete=False) as tmp:
            tmp_jar = Path(tmp.name)
        with zipfile.ZipFile(tmp_jar, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("META-INF/MANIFEST.MF", manifest)
            zf.writestr("fabric.mod.json", fabric_mod_json)
            zf.writestr("quilt.mod.json", quilt_mod_json)
            zf.writestr("META-INF/mods.toml", mods_toml)
            zf.writestr("META-INF/neoforge.mods.toml", mods_toml)
            zf.writestr("pack.mcmeta", json.dumps(pack_meta, indent=2) + "\n")
            zf.writestr("assets/minecraft/sounds.json", json.dumps(sounds_map, indent=2) + "\n")
        os.replace(tmp_jar, mod_path)
    finally:
        if tmp_jar is not None:
            tmp_jar.unlink(missing_ok=True)

    # Remove legacy disableable resource pack zip so it does not appear in Resource Packs menu
    legacy_rp = gdir / "resourcepacks" / ASTREN_MUTE_MUSIC_PACK
    if legacy_rp.exists():
        try:
            legacy_rp.unlink(missing_ok=True)
        except OSError:
            pass

    # Keep soundCategory_music:0.0 and strip any legacy resourcePacks entry from options.txt
    options_path = gdir / "options.txt"
    lines = options_path.read_text(encoding="utf-8", errors="ignore").splitlines() if options_path.exists() else []
    found_music = False
    new_lines: list[str] = []
    legacy_entries = {ASTREN_MUTE_MUSIC_PACK, f"file/{ASTREN_MUTE_MUSIC_PACK}"}
    for line in lines:
        if line.startswith("soundCategory_music:"):
            found_music = True
            new_lines.append("soundCategory_music:0.0")
        elif line.startswith("resourcePacks:"):
            raw_val = line.split(":", 1)[1].strip()
            try:
                packs = json.loads(raw_val)
                if isinstance(packs, list):
                    packs = [p for p in packs if p not in legacy_entries]
                    new_lines.append(f"resourcePacks:{json.dumps(packs)}")
                else:
                    new_lines.append(line)
            except Exception:
                new_lines.append(line)
        else:
            new_lines.append(line)
    if not found_music:
        new_lines.append("soundCategory_music:0.0")
    _write_text_atomic(options_path, "\n".join(new_lines) + "\n")

    return {
        "locked": True,
        "mode": "mod",
        "mod_path": str(mod_path),
        "loader": loader,
        "muted_events": len(MINECRAFT_MUSIC_EVENTS),
    }


def ensure_music_muted_lock(game_dir: Path, mc_version: str = "", loader: str = "") -> dict[str, Any]:
    """Permanently mute ONLY Minecraft background music while preserving all other game audio.

    Layer 1: Builds/repairs a lightweight highest-priority resource pack
             (`resourcepacks/obsidian_mute_music.zip`) whose `assets/minecraft/sounds.json`
             replaces every `music.*` event with an empty sound list (`replace: true, sounds: []`).
             Even if the player raises the in-game Music slider, no background music can play,
             while blocks, PvP hits, footsteps, mobs, weather, ambient, UI, and records work normally.
    Layer 2: Forces `soundCategory_music:0.0` in `options.txt` and keeps the mute pack at the end
             (highest priority) of `resourcePacks:[...]` on every launch.
    """
    if (loader or "").strip().lower() in ("fabric", "quilt", "forge", "neoforge"):
        return ensure_music_mute_mod(game_dir, mc_version=mc_version, loader=loader)

    gdir = Path(game_dir)
    rp_dir = gdir / "resourcepacks"
    rp_dir.mkdir(parents=True, exist_ok=True)
    pack_path = rp_dir / ASTREN_MUTE_MUSIC_PACK

    classic = _is_classic_mc(mc_version)
    pack_meta = {
        "pack": {
            "pack_format": 1 if classic else 34,
            "supported_formats": {"min_inclusive": 1, "max_inclusive": 999},
            "min_format": 1,
            "max_format": 999,
            "description": "Astren Client Built-In Music Mute",
        }
    }
    sounds_map = {event: {"replace": True, "sounds": []} for event in MINECRAFT_MUSIC_EVENTS}

    # Atomic ZIP write so the pack is always intact even if the user deleted or modified it
    tmp_zip = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=rp_dir, prefix=".tmp-music-", suffix=".zip", delete=False
        ) as tmp:
            tmp_zip = Path(tmp.name)
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("pack.mcmeta", json.dumps(pack_meta, indent=2) + "\n")
            zf.writestr(
                "assets/minecraft/sounds.json",
                json.dumps(sounds_map, indent=2) + "\n",
            )
        os.replace(tmp_zip, pack_path)
    finally:
        if tmp_zip is not None:
            tmp_zip.unlink(missing_ok=True)

    # Enforce soundCategory_music:0.0 and highest-priority resourcePacks entry in options.txt
    options_path = gdir / "options.txt"
    pack_entry = ASTREN_MUTE_MUSIC_PACK if classic else f"file/{ASTREN_MUTE_MUSIC_PACK}"
    alt_entry = f"file/{ASTREN_MUTE_MUSIC_PACK}" if classic else ASTREN_MUTE_MUSIC_PACK

    lines = (
        options_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        if options_path.exists()
        else []
    )
    found_music = False
    found_packs = False
    new_lines: list[str] = []

    for line in lines:
        if line.startswith("soundCategory_music:"):
            found_music = True
            new_lines.append("soundCategory_music:0.0")
        elif line.startswith("resourcePacks:"):
            found_packs = True
            raw_val = line.split(":", 1)[1].strip()
            try:
                packs = json.loads(raw_val)
                if not isinstance(packs, list):
                    packs = [] if classic else ["vanilla"]
            except Exception:
                packs = [] if classic else ["vanilla"]
            if not classic and "vanilla" not in packs:
                packs.insert(0, "vanilla")
            # Remove any earlier occurrence so our mute pack is strictly LAST (highest priority)
            packs = [p for p in packs if p not in (pack_entry, alt_entry)]
            packs.append(pack_entry)
            new_lines.append(f"resourcePacks:{json.dumps(packs)}")
        elif line.startswith("incompatibleResourcePacks:"):
            raw_val = line.split(":", 1)[1].strip()
            try:
                inc = json.loads(raw_val)
                if isinstance(inc, list):
                    inc = [p for p in inc if p not in (pack_entry, alt_entry)]
                    new_lines.append(f"incompatibleResourcePacks:{json.dumps(inc)}")
                    continue
            except Exception:
                pass
            new_lines.append(line)
        else:
            new_lines.append(line)

    if not found_music:
        new_lines.append("soundCategory_music:0.0")
    if not found_packs:
        default_packs = [pack_entry] if classic else ["vanilla", pack_entry]
        new_lines.append(f"resourcePacks:{json.dumps(default_packs)}")

    _write_text_atomic(options_path, "\n".join(new_lines) + "\n")
    return {
        "locked": True,
        "pack_path": str(pack_path),
        "pack_entry": pack_entry,
        "muted_events": len(MINECRAFT_MUSIC_EVENTS),
    }
