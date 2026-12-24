"""Adaptive 7-Tier Hardware Performance Engine for Astren Client.

Automatically classifies PCs across 7 granular tiers:
  ultra_low   -> Very Low-End / Potato PC (<= 4 GB RAM or <= 2 cores)
  low         -> Low-End PC (<= 6 GB RAM or <= 4 cores)
  standard    -> Standard / Entry Laptop (6-8 GB RAM, 4 cores)
  medium      -> Mid-Range PC (8-12 GB RAM, 6+ cores)
  upper_mid   -> Upper-Mid PC (12-16 GB RAM, 6-8 cores)
  high        -> High-End Gaming PC (16-24 GB RAM, 8+ cores)
  enthusiast  -> Very High-End / Enthusiast PC (24+ GB RAM, 12+ cores)

While preserving backward-compatible `detected_tier` ("low" | "medium" | "high")
for UI selectors and existing integrations.
"""

from __future__ import annotations

import os
from typing import Any

from pathlib import Path

from .config import DEFAULT_SYSTEM_RAM_MB

ALL_SUB_TIERS = (
    "ultra_low",
    "low",
    "standard",
    "medium",
    "upper_mid",
    "high",
    "enthusiast",
)



_GPU_CACHE: dict[str, Any] | None = None


def _probe_gpu_name_raw() -> str:
    """Fast, safe, non-blocking GPU name probe across Linux, Windows, and macOS."""
    import platform
    import subprocess
    sys_name = platform.system().lower()
    if sys_name == "linux":
        try:
            nv_info = Path("/proc/driver/nvidia/gpus")
            if nv_info.is_dir():
                for child in nv_info.iterdir():
                    inf = child / "information"
                    if inf.is_file():
                        for line in inf.read_text(encoding="utf-8", errors="ignore").splitlines():
                            if line.lower().startswith("model:"):
                                return line.split(":", 1)[1].strip()
        except OSError:
            pass
        try:
            drm = Path("/sys/class/drm")
            if drm.is_dir():
                for card in sorted(drm.glob("card[0-9]/device/vendor")):
                    vid = card.read_text(encoding="utf-8", errors="ignore").strip().lower()
                    if vid == "0x10de":
                        return "NVIDIA GPU"
                    if vid == "0x1002":
                        return "AMD Radeon GPU"
                    if vid == "0x8086":
                        return "Intel Graphics"
        except OSError:
            pass
    elif sys_name == "windows":
        names: list[str] = []
        cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        # Try PowerShell CIM first (Windows 11 24H2+ removed wmic.exe), fallback to wmic
        for cmd in (
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", "(Get-CimInstance Win32_VideoController).Name"],
            ["wmic", "path", "win32_VideoController", "get", "name"],
        ):
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=2.5, creationflags=cflags)
                if proc.returncode == 0 and proc.stdout:
                    names = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip() and ln.strip().lower() != "name"]
                    if names:
                        break
            except Exception:
                continue
        if names:
            for n in names:
                nl = n.lower()
                if any(k in nl for k in ("nvidia", "geforce", "rtx", "gtx", "radeon rx", "radeon pro", "arc b", "arc a", "quadro")):
                    return n
            non_basic = [n for n in names if "microsoft basic" not in n.lower()]
            return non_basic[0] if non_basic else names[0]
    elif sys_name == "darwin":
        try:
            proc = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True, text=True, timeout=2, check=False,
            )
            brand = (proc.stdout or "").strip()
            if brand and "apple" in brand.lower():
                return f"{brand} GPU"
        except Exception:
            pass
        try:
            proc = subprocess.run(
                ["system_profiler", "SPDisplaysDataType"],
                capture_output=True, text=True, timeout=3, check=False,
            )
            chips: list[str] = []
            for line in (proc.stdout or "").splitlines():
                if "chipset model:" in line.lower():
                    val = line.split(":", 1)[1].strip()
                    if val:
                        chips.append(val)
            if chips:
                for c in chips:
                    cl = c.lower()
                    if any(k in cl for k in ("apple", "radeon", "amd", "nvidia")):
                        return c
                return chips[0]
        except Exception:
            pass
        if platform.machine().lower() in ("arm64", "aarch64"):
            return "Apple Silicon GPU"
        return "macOS GPU"
    return "Unknown GPU"


def detect_gpu_info(gpu_name: str | None = None) -> dict[str, Any]:
    """Classify GPU vendor, performance class, Nvidium mesh-shader support, and Vulkan suitability."""
    global _GPU_CACHE
    if gpu_name is None and _GPU_CACHE is not None:
        return dict(_GPU_CACHE)

    if gpu_name is None:
        try:
            from .rust_bridge import rust_detect_gpu
            rust_gpu = rust_detect_gpu()
            if isinstance(rust_gpu, dict) and rust_gpu.get("vendor") and rust_gpu.get("vendor") != "unknown":
                _GPU_CACHE = dict(rust_gpu)
                return dict(rust_gpu)
        except Exception:
            pass

    raw = (gpu_name if gpu_name is not None else _probe_gpu_name_raw()).strip() or "Unknown GPU"
    low = raw.lower()

    if any(k in low for k in ("nvidia", "geforce", "rtx", "gtx", "quadro", "titan", "tesla", "mx550", "mx450", "mx350", "mx250", "mx150")):
        vendor = "nvidia"
    elif any(k in low for k in ("amd", "radeon", "rx ", "vega", "ryzen", "vangogh", "aerith", "sepia", "custom gpu 0405", "8060s", "8050s", "890m", "880m", "780m", "760m", "740m", "680m", "660m")):
        vendor = "amd"
    elif any(k in low for k in ("intel", "uhd", "iris", "hd graphics", "arc", "xe2")):
        vendor = "intel"
    elif "apple" in low or any(k in low for k in ("m1", "m2", "m3", "m4", "m5")):
        vendor = "apple"
    elif any(k in low for k in ("qualcomm", "adreno", "snapdragon")):
        vendor = "qualcomm"
    else:
        vendor = "unknown"

    supports_nvidium = False
    if vendor == "nvidia":
        if any(k in low for k in (
            "rtx", "gtx 16", "1650", "1660", "ada", "blackwell", "l40", "titan rtx",
            "5090", "5080", "5070", "5060", "5050",
            "4090", "4080", "4070", "4060", "4050",
            "3090", "3080", "3070", "3060", "3050",
            "2080", "2070", "2060",
        )):
            supports_nvidium = True

    if vendor == "nvidia" and any(k in low for k in (
        "rtx", "5090", "5080", "5070", "5060", "4090", "4080", "4070", "4060",
        "3090", "3080", "3070", "3060", "2080", "2070", "titan", "ada", "l40", "1080",
    )):
        gpu_class = "dedicated_high"
    elif vendor == "amd" and any(k in low for k in (
        "rx 6650", "rx 67", "rx 68", "rx 69",
        "rx 76", "rx 77", "rx 78", "rx 79",
        "rx 90", "w7900", "w7800", "w7700", "w6800",
    )):
        gpu_class = "dedicated_high"
    elif vendor == "intel" and any(k in low for k in ("arc b5", "arc a7", "arc a580")):
        gpu_class = "dedicated_high"
    elif vendor == "apple" and any(k in low for k in ("pro", "max", "ultra")):
        gpu_class = "dedicated_high"
    elif vendor == "apple":
        gpu_class = "dedicated_mid"
    elif vendor == "nvidia" and any(k in low for k in ("mx150", "mx250", "mx350", "mx450", "mx550")):
        gpu_class = "integrated_modern"
    elif (
        vendor == "nvidia"
        or (vendor == "amd" and any(k in low for k in ("rx ", "r9 ", "radeon pro", "8060s", "8050s")))
        or (vendor == "intel" and any(k in low for k in ("arc a3", "arc pro", "arc b")))
    ):
        gpu_class = "dedicated_mid"
    elif (
        (vendor == "qualcomm" and any(k in low for k in ("x1", "x2", "snapdragon x", "8cx", "elite", "plus")))
        or any(k in low for k in (
            "iris xe", "iris plus", "arc 140v", "arc 130v", "arc 140t", "arc 130t", "arc graphics", "xe2",
            "890m", "880m", "780m", "760m", "740m", "680m", "660m",
            "vangogh", "aerith", "sepia", "custom gpu 0405", "z1 extreme", "z2",
        ))
    ):
        gpu_class = "integrated_modern"
    else:
        gpu_class = "integrated_weak"

    recommends_vulkan = vendor in ("amd", "intel") and gpu_class in ("integrated_weak", "integrated_modern", "dedicated_mid")
    result = {
        "name": raw,
        "vendor": vendor,
        "gpu_class": gpu_class,
        "supports_nvidium": supports_nvidium,
        "recommends_vulkan": recommends_vulkan,
    }
    if gpu_name is None:
        _GPU_CACHE = dict(result)
    return result


def clamp_safe_ram_mb(requested_mb: int, total_ram_mb: int | None = None) -> int:
    """Guarantee Minecraft RAM allocation never starves the OS into swap thrashing."""
    sys_ram = max(2048, int(total_ram_mb or DEFAULT_SYSTEM_RAM_MB))
    reserve = 1536 if sys_ram <= 8192 else 2048
    max_safe = max(1024, ((sys_ram - reserve) // 256) * 256)
    return max(1024, min(int(requested_mb), max_safe))


def recommend_optimal_jvm_preset(
    total_ram_mb: int,
    cpu_cores: int,
    java_major: int = 21,
    gpu_class: str = "",
) -> str:
    """Choose the mathematically smoothest GC preset for the host's RAM, CPU, and Java version."""
    if total_ram_mb <= 6144 or cpu_cores <= 4:
        return "extreme_fps"
    if java_major >= 21 and total_ram_mb >= 8192 and cpu_cores >= 6:
        return "zgc"
    return "astren_ultra"


def classify_sub_tier(total_ram_mb: int | None = None, cpu_cores: int | None = None) -> tuple[str, str]:
    """Return (coarse_tier, granular_sub_tier) for the host hardware."""
    ram_mb = int(total_ram_mb or DEFAULT_SYSTEM_RAM_MB)
    cores = int(cpu_cores or os.cpu_count() or 4)

    if ram_mb <= 3584 or (ram_mb <= 4096 and cores <= 2):
        return "low", "ultra_low"
    if ram_mb <= 6144 or (ram_mb < 8192 and cores <= 4):
        return "low", "low"
    if ram_mb <= 8192 and cores <= 4:
        return "medium", "standard"
    if ram_mb < 12288:
        return "medium", "medium"
    if ram_mb < 15360 or cores < 8:
        return "medium", "upper_mid"
    if ram_mb >= 24576 and cores >= 12:
        return "high", "enthusiast"
    return "high", "high"


def detect_hardware_profile(
    total_ram_mb: int | None = None,
    cpu_cores: int | None = None,
    gpu_name: str | None = None,
    java_major: int = 21,
) -> dict[str, Any]:
    """Inspect host RAM, CPU cores, and GPU (preferring native Rust telemetry) to compute the optimal adaptive profile."""
    rust_ram: int | None = None
    rust_cores: int | None = None
    if total_ram_mb is None or cpu_cores is None:
        try:
            from .rust_bridge import rust_system_info
            info = rust_system_info()
            if isinstance(info, dict):
                if info.get("total_ram_mb"):
                    rust_ram = int(info["total_ram_mb"])
                if info.get("cpu_cores"):
                    rust_cores = int(info["cpu_cores"])
        except Exception:
            pass
    ram_mb = int(total_ram_mb or rust_ram or DEFAULT_SYSTEM_RAM_MB)
    cores = int(cpu_cores or rust_cores or os.cpu_count() or 4)
    coarse_tier, sub_tier = classify_sub_tier(ram_mb, cores)
    profile = compute_tier_profile(sub_tier, total_ram_mb=ram_mb, cpu_cores=cores)
    gpu = detect_gpu_info(gpu_name=gpu_name)
    recommended_renderer = "nvidium" if gpu["supports_nvidium"] else ("vulkan" if gpu["recommends_vulkan"] else "sodium")
    if sub_tier in ("ultra_low", "low"):
        recommended_pack = "vulkan_ultra" if gpu["recommends_vulkan"] else "potato_ultra"
    elif gpu["recommends_vulkan"]:
        recommended_pack = "vulkan_ultra"
    elif sub_tier in ("high", "enthusiast") and gpu["gpu_class"] == "dedicated_high":
        recommended_pack = "smp_shaders"
    else:
        recommended_pack = "pvp_pro"
    smart_jvm = recommend_optimal_jvm_preset(ram_mb, cores, java_major=java_major, gpu_class=gpu["gpu_class"])
    return {
        "detected_tier": coarse_tier,
        "sub_tier": sub_tier,
        "total_ram_mb": ram_mb,
        "cpu_cores": cores,
        "gpu": gpu,
        "recommended_renderer": recommended_renderer,
        "recommended_pack": recommended_pack,
        "recommended_jvm_preset": smart_jvm,
        **profile,
    }


def compute_tier_profile(
    tier: str,
    *,
    total_ram_mb: int | None = None,
    cpu_cores: int | None = None,
) -> dict[str, Any]:
    """Compute optimal Minecraft & Astren Client settings for any of the 3 coarse or 7 granular tiers."""
    ram_mb = max(2048, int(total_ram_mb or DEFAULT_SYSTEM_RAM_MB))
    cores = max(1, int(cpu_cores or os.cpu_count() or 4))

    raw_tier = (tier or "medium").strip().lower()
    if raw_tier in ALL_SUB_TIERS:
        sub_tier = raw_tier
    elif raw_tier == "low":
        _, sub_tier = classify_sub_tier(min(ram_mb, 6144), min(cores, 4))
    elif raw_tier == "high":
        sub_tier = "enthusiast" if (ram_mb >= 24576 and cores >= 12) else "high"
    else:
        _, detected_sub = classify_sub_tier(ram_mb, cores)
        sub_tier = detected_sub if detected_sub in ("standard", "medium", "upper_mid") else "medium"

    if sub_tier == "ultra_low":
        alloc = max(1024, min(1536, int((ram_mb * 0.38) // 256) * 256))
        min_ram = 512
        return {
            "tier": "low",
            "sub_tier": "ultra_low",
            "label_en": "Very Low-End PC (Zero-Swap Ultra Boost)",
            "label_ar": "جهاز ضعيف جداً (أقصى فريمات ومنع التعليق)",
            "ram_mb": alloc,
            "min_ram_mb": min_ram,
            "jvm_preset": "extreme_fps",
            "parallel_downloads": min(2, max(1, cores)),
            "lite_ui": True,
            "disable_animations": True,
            "telemetry_interval_ms": 15000,
            "extreme_options": True,
            "render_distance": 5,
            "simulation_distance": 4,
            "entity_distance": "0.35",
            "chunk_threads": 1,
            "process_priority": "normal",
            "linux_gamemode": True,
            "linux_discrete_gpu": True,
        }

    if sub_tier == "low":
        alloc = max(1024, min(2560, int((ram_mb * 0.42) // 256) * 256))
        min_ram = min(alloc, 1024 if alloc >= 1536 else 512)
        return {
            "tier": "low",
            "sub_tier": "low",
            "label_en": "Low-End PC (Max Stability & FPS)",
            "label_ar": "جهاز ضعيف (أقصى استقرار وفريمات)",
            "ram_mb": alloc,
            "min_ram_mb": min_ram,
            "jvm_preset": "extreme_fps",
            "parallel_downloads": min(4, max(2, cores)),
            "lite_ui": True,
            "disable_animations": True,
            "telemetry_interval_ms": 15000,
            "extreme_options": True,
            "render_distance": 6,
            "simulation_distance": 5,
            "entity_distance": "0.45",
            "chunk_threads": min(2, max(1, cores // 2)),
            "process_priority": "normal",
            "linux_gamemode": True,
            "linux_discrete_gpu": True,
        }

    if sub_tier == "standard":
        alloc = max(2048, min(3072, int((ram_mb * 0.42) // 256) * 256))
        min_ram = 1024
        return {
            "tier": "medium",
            "sub_tier": "standard",
            "label_en": "Standard PC / Laptop (Smooth High FPS)",
            "label_ar": "جهاز عادي / لابتوب (سلاسة وفريمات مرتفعة)",
            "ram_mb": alloc,
            "min_ram_mb": min_ram,
            "jvm_preset": "astren_ultra",
            "parallel_downloads": 6,
            "lite_ui": False,
            "disable_animations": False,
            "telemetry_interval_ms": 10000,
            "extreme_options": False,
            "render_distance": 8,
            "simulation_distance": 6,
            "entity_distance": "0.60",
            "chunk_threads": 2,
            "process_priority": "normal",
            "linux_gamemode": True,
            "linux_discrete_gpu": True,
        }

    if sub_tier == "medium":
        alloc = max(2048, min(4096, int((ram_mb * 0.45) // 512) * 512))
        min_ram = min(alloc, 1024)
        return {
            "tier": "medium",
            "sub_tier": "medium",
            "label_en": "Mid-Range PC (Balanced High FPS)",
            "label_ar": "جهاز متوسط (أداء متوازن وفريمات عالية)",
            "ram_mb": alloc,
            "min_ram_mb": min_ram,
            "jvm_preset": "astren_ultra",
            "parallel_downloads": 8,
            "lite_ui": False,
            "extreme_options": False,
            "render_distance": 8,
            "simulation_distance": 6,
            "entity_distance": "0.70",
            "chunk_threads": max(2, min(4, cores // 2)),
            "process_priority": "normal",
            "linux_gamemode": True,
            "linux_discrete_gpu": True,
        }

    if sub_tier == "upper_mid":
        alloc = max(4096, min(6144, int((ram_mb * 0.45) // 512) * 512))
        if alloc > ram_mb - 2048:
            alloc = max(2048, ((ram_mb - 2048) // 512) * 512)
        return {
            "tier": "medium",
            "sub_tier": "upper_mid",
            "label_en": "Upper-Mid PC (Turbo High FPS)",
            "label_ar": "جهاز متوسط عالي (أداء توربو وفريمات فائقة)",
            "ram_mb": alloc,
            "min_ram_mb": min(alloc, 1536),
            "jvm_preset": "astren_ultra",
            "parallel_downloads": 12,
            "lite_ui": False,
            "extreme_options": False,
            "render_distance": 10,
            "simulation_distance": 8,
            "entity_distance": "0.80",
            "chunk_threads": max(3, min(6, cores // 2)),
            "process_priority": "normal",
            "linux_gamemode": True,
            "linux_discrete_gpu": True,
        }

    if sub_tier == "enthusiast":
        alloc = max(6144, min(8192, int((ram_mb * 0.45) // 512) * 512))
        if alloc > ram_mb - 2048:
            alloc = max(2048, ((ram_mb - 2048) // 512) * 512)
        return {
            "tier": "high",
            "sub_tier": "enthusiast",
            "label_en": "Very High-End PC (Maximum Throughput)",
            "label_ar": "جهاز عالي جداً (أقصى قوة واستجابة)",
            "ram_mb": alloc,
            "min_ram_mb": min(alloc, 2048),
            "jvm_preset": "astren_ultra",
            "parallel_downloads": 16,
            "lite_ui": False,
            "extreme_options": False,
            "render_distance": 14,
            "simulation_distance": 10,
            "entity_distance": "1.00",
            "chunk_threads": min(8, max(4, cores // 2)),
            "process_priority": "normal",
            "linux_gamemode": True,
            "linux_discrete_gpu": True,
        }

    # High-End Gaming PC (16-24 GB RAM, 8+ cores)
    alloc = max(6144, min(8192, int((ram_mb * 0.45) // 512) * 512))
    if alloc > ram_mb - 2048:
        alloc = max(2048, ((ram_mb - 2048) // 512) * 512)
    min_ram = min(alloc, 2048)
    return {
        "tier": "high",
        "sub_tier": "high",
        "label_en": "High-End Gaming PC (Astren Ultra)",
        "label_ar": "جهاز عالي / جيمنج (Astren Ultra)",
        "ram_mb": alloc,
        "min_ram_mb": min_ram,
        "jvm_preset": "astren_ultra",
        "parallel_downloads": 16,
        "lite_ui": False,
        "extreme_options": False,
        "render_distance": 12,
        "simulation_distance": 8,
        "entity_distance": "0.90",
        "chunk_threads": min(6, max(4, cores // 2)),
        "process_priority": "normal",
        "linux_gamemode": True,
        "linux_discrete_gpu": True,
    }
