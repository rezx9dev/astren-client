//! Native 7-Tier Hardware Profiling, GPU Classification & RAM Clamping Engine.

use serde_json::{json, Value};
#[cfg(target_os = "linux")]
use std::fs;

pub fn probe_system_ram_mb() -> u64 {
    #[cfg(target_os = "linux")]
    {
        if let Ok(txt) = fs::read_to_string("/proc/meminfo") {
            for line in txt.lines() {
                if let Some(rest) = line.strip_prefix("MemTotal:") {
                    if let Some(kb) = rest.split_whitespace().next().and_then(|s| s.parse::<u64>().ok()) {
                        return (kb / 1024).max(2048);
                    }
                }
            }
        }
    }
    #[cfg(target_os = "macos")]
    {
        if let Ok(out) = std::process::Command::new("sysctl").args(["-n", "hw.memsize"]).output() {
            if out.status.success() {
                if let Ok(bytes) = String::from_utf8_lossy(&out.stdout).trim().parse::<u64>() {
                    return (bytes / (1024 * 1024)).max(2048);
                }
            }
        }
    }
    #[cfg(target_os = "windows")]
    {
        for (prog, args) in [
            ("powershell", vec!["-NoProfile", "-NonInteractive", "-Command", "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory"]),
            ("wmic", vec!["ComputerSystem", "get", "TotalPhysicalMemory", "/value"]),
        ] {
            if let Ok(out) = std::process::Command::new(prog).args(&args).output() {
                if out.status.success() {
                    let s = String::from_utf8_lossy(&out.stdout);
                    for tok in s.split(|c: char| !c.is_ascii_digit()) {
                        if let Ok(bytes) = tok.parse::<u64>() {
                            if bytes >= 512 * 1024 * 1024 {
                                return (bytes / (1024 * 1024)).max(2048);
                            }
                        }
                    }
                }
            }
        }
    }
    8192
}

pub fn probe_cpu_cores() -> usize {
    std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(4)
}

pub fn clamp_safe_ram_mb(requested_mb: u64, total_ram_mb: u64) -> u64 {
    let sys_ram = total_ram_mb.max(2048);
    let reserve = if sys_ram <= 8192 { 1536 } else { 2048 };
    let max_safe = (((sys_ram.saturating_sub(reserve)) / 256) * 256).max(1024);
    requested_mb.clamp(1024, max_safe)
}

pub fn classify_sub_tier(ram_mb: u64, cores: usize) -> (&'static str, &'static str) {
    if ram_mb <= 3584 || (ram_mb <= 4096 && cores <= 2) {
        return ("low", "ultra_low");
    }
    if ram_mb <= 6144 || (ram_mb < 8192 && cores <= 4) {
        return ("low", "low");
    }
    if ram_mb <= 8192 && cores <= 4 {
        return ("medium", "standard");
    }
    if ram_mb < 12288 {
        return ("medium", "medium");
    }
    if ram_mb < 15360 || cores < 8 {
        return ("medium", "upper_mid");
    }
    if ram_mb >= 24576 && cores >= 12 {
        return ("high", "enthusiast");
    }
    ("high", "high")
}

fn contains_any(haystack: &str, needles: &[&str]) -> bool {
    needles.iter().any(|n| haystack.contains(n))
}

pub fn classify_gpu(raw_name: &str) -> Value {
    let name = if raw_name.trim().is_empty() {
        "Unknown GPU"
    } else {
        raw_name.trim()
    };
    let low = name.to_lowercase();
    let vendor = if contains_any(&low, &["nvidia", "geforce", "rtx", "gtx", "quadro", "titan", "tesla", "mx550", "mx450", "mx350", "mx250", "mx150"]) {
        "nvidia"
    } else if contains_any(&low, &["amd", "radeon", "rx ", "vega", "ryzen", "vangogh", "aerith", "sepia", "custom gpu 0405", "8060s", "8050s", "890m", "880m", "780m", "760m", "740m", "680m", "660m"]) {
        "amd"
    } else if contains_any(&low, &["intel", "uhd", "iris", "arc", "hd graphics", "xe2"]) {
        "intel"
    } else if contains_any(&low, &["apple", "m1", "m2", "m3", "m4", "m5"]) {
        "apple"
    } else if contains_any(&low, &["qualcomm", "adreno", "snapdragon"]) {
        "qualcomm"
    } else {
        "unknown"
    };

    let supports_nvidium = vendor == "nvidia"
        && contains_any(&low, &[
            "rtx", "gtx 16", "1650", "1660", "ada", "blackwell", "l40",
            "5090", "5080", "5070", "5060", "5050",
            "4090", "4080", "4070", "4060", "4050",
            "3090", "3080", "3070", "3060", "3050",
            "2080", "2070", "2060", "titan rtx",
        ]);

    let gpu_class = if vendor == "nvidia"
        && contains_any(&low, &[
            "rtx", "5090", "5080", "5070", "5060", "4090", "4080", "4070", "4060",
            "3090", "3080", "3070", "3060", "2080", "2070", "titan", "ada", "l40", "1080",
        ])
    {
        "dedicated_high"
    } else if vendor == "amd"
        && contains_any(&low, &[
            "rx 6650", "rx 67", "rx 68", "rx 69",
            "rx 76", "rx 77", "rx 78", "rx 79",
            "rx 90", "w7900", "w7800", "w7700", "w6800",
        ])
    {
        "dedicated_high"
    } else if vendor == "intel" && contains_any(&low, &["arc b5", "arc a7", "arc a580"]) {
        "dedicated_high"
    } else if vendor == "apple" && contains_any(&low, &["pro", "max", "ultra"]) {
        "dedicated_high"
    } else if vendor == "apple" {
        "dedicated_mid"
    } else if vendor == "nvidia" && contains_any(&low, &["mx150", "mx250", "mx350", "mx450", "mx550"]) {
        "integrated_modern"
    } else if vendor == "nvidia"
        || (vendor == "amd" && contains_any(&low, &["rx ", "r9 ", "radeon pro", "8060s", "8050s"]))
        || (vendor == "intel" && contains_any(&low, &["arc a3", "arc pro", "arc b"]))
    {
        "dedicated_mid"
    } else if (vendor == "qualcomm" && contains_any(&low, &["x1", "x2", "snapdragon x", "8cx", "elite", "plus"]))
        || contains_any(&low, &[
            "iris xe", "iris plus", "arc 140v", "arc 130v", "arc 140t", "arc 130t", "arc graphics", "xe2",
            "890m", "880m", "780m", "760m", "740m", "680m", "660m",
            "vangogh", "aerith", "sepia", "custom gpu 0405", "z1 extreme", "z2",
        ])
    {
        "integrated_modern"
    } else {
        "integrated_weak"
    };

    let recommends_vulkan = (vendor == "amd" || vendor == "intel") && gpu_class != "dedicated_high";
    json!({
        "name": name,
        "vendor": vendor,
        "gpu_class": gpu_class,
        "supports_nvidium": supports_nvidium,
        "recommends_vulkan": recommends_vulkan
    })
}

pub fn recommend_optimal_jvm_preset(ram_mb: u64, cores: usize, java_major: u32) -> &'static str {
    if ram_mb <= 6144 || cores <= 4 {
        return "extreme_fps";
    }
    if java_major >= 21 && ram_mb >= 8192 && cores >= 6 {
        return "zgc";
    }
    "astren_ultra"
}

pub fn compute_hardware_profile(ram_mb: u64, cores: usize, gpu_name: &str, java_major: u32) -> Value {
    let (coarse, sub) = classify_sub_tier(ram_mb, cores);
    let gpu = classify_gpu(gpu_name);
    let supports_nvidium = gpu.get("supports_nvidium").and_then(|v| v.as_bool()).unwrap_or(false);
    let recommends_vulkan = gpu.get("recommends_vulkan").and_then(|v| v.as_bool()).unwrap_or(false);
    let gpu_class = gpu.get("gpu_class").and_then(|v| v.as_str()).unwrap_or("integrated_weak");

    let (raw_alloc, min_ram, render_dist, sim_dist, entity_dist, lite_ui, extreme_opts, dl_workers) = match sub {
        "ultra_low" => ((((ram_mb * 38) / 100) / 256 * 256).clamp(1024, 1536), 512, 5, 4, "0.35", true, true, cores.clamp(1, 2)),
        "low" => ((((ram_mb * 42) / 100) / 256 * 256).clamp(1024, 2560), 1024, 6, 5, "0.45", true, true, cores.clamp(2, 4)),
        "standard" => ((((ram_mb * 42) / 100) / 256 * 256).clamp(2048, 3072), 1024, 8, 6, "0.60", false, false, 6),
        "medium" => ((((ram_mb * 45) / 100) / 512 * 512).clamp(2048, 4096), 1024, 8, 6, "0.70", false, false, 8),
        "upper_mid" => ((((ram_mb * 45) / 100) / 512 * 512).clamp(4096, 6144), 1536, 10, 8, "0.80", false, false, 12),
        "enthusiast" => ((((ram_mb * 45) / 100) / 512 * 512).clamp(6144, 8192), 2048, 14, 10, "1.00", false, false, 16),
        _ => ((((ram_mb * 45) / 100) / 512 * 512).clamp(6144, 8192), 2048, 12, 8, "0.90", false, false, 12),
    };

    let safe_ram = clamp_safe_ram_mb(raw_alloc, ram_mb);
    let safe_min = min_ram.min(safe_ram);
    let smart_jvm = recommend_optimal_jvm_preset(ram_mb, cores, java_major);
    let recommended_renderer = if supports_nvidium {
        "nvidium"
    } else if recommends_vulkan {
        "vulkan"
    } else {
        "sodium"
    };
    let recommended_pack = if sub == "ultra_low" || sub == "low" {
        if recommends_vulkan { "vulkan_ultra" } else { "potato_ultra" }
    } else if recommends_vulkan {
        "vulkan_ultra"
    } else if (sub == "high" || sub == "enthusiast") && gpu_class == "dedicated_high" {
        "smp_shaders"
    } else {
        "pvp_pro"
    };

    json!({
        "detected_tier": coarse,
        "tier": coarse,
        "sub_tier": sub,
        "total_ram_mb": ram_mb,
        "cpu_cores": cores,
        "ram_mb": safe_ram,
        "min_ram_mb": safe_min,
        "jvm_preset": if sub == "ultra_low" || sub == "low" { "extreme_fps" } else { "astren_ultra" },
        "recommended_jvm_preset": smart_jvm,
        "render_distance": render_dist,
        "simulation_distance": sim_dist,
        "entity_distance": entity_dist,
        "lite_ui": lite_ui,
        "extreme_options": extreme_opts,
        "parallel_downloads": dl_workers,
        "gpu": gpu,
        "recommended_renderer": recommended_renderer,
        "recommended_pack": recommended_pack,
        "engine": "rust"
    })
}

pub fn cmd_hardware_profile(args: &[String]) {
    let ram = args.first().and_then(|s| s.parse::<u64>().ok()).unwrap_or_else(probe_system_ram_mb);
    let cores = args.get(1).and_then(|s| s.parse::<usize>().ok()).unwrap_or_else(probe_cpu_cores);
    let gpu = args.get(2).map(|s| s.as_str()).unwrap_or("");
    let java_major = args.get(3).and_then(|s| s.parse::<u32>().ok()).unwrap_or(21);
    println!("{}", compute_hardware_profile(ram, cores, gpu, java_major));
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_7_tier_classification_and_gpu_routing() {
        let p = compute_hardware_profile(16384, 8, "NVIDIA GeForce RTX 4070", 21);
        assert_eq!(p["recommended_renderer"], "nvidium");
        assert_eq!(p["recommended_jvm_preset"], "zgc");

        let v = compute_hardware_profile(4096, 2, "AMD Radeon Vega 8", 21);
        assert_eq!(v["sub_tier"], "ultra_low");
        assert_eq!(v["recommended_renderer"], "vulkan");
        assert_eq!(v["recommended_jvm_preset"], "extreme_fps");
        assert!(v["ram_mb"].as_u64().unwrap_or(9999) <= 2560);
    }
}
