//! Native JVM Flag, GC & Frame-Pacing Tuning Engine for Astren Client.
//!
//! Handles Java 8–25 compatibility, Generational ZGC (sub-1ms pauses),
//! ultra-low-stutter G1GC (`obsidian_ultra`/`hyperdrive`), zero-swap low-RAM
//! flags (`extreme_fps`/`low_ram`/`low_end`), Sonar anti-cheat compatibility,
//! and classic Minecraft (<= 1.12) FML flags.

use serde_json::{json, Value};
use std::collections::HashSet;

fn dedupe_flags(flags: Vec<String>) -> Vec<String> {
    let mut seen = HashSet::with_capacity(flags.len());
    let mut out = Vec::with_capacity(flags.len());
    for f in flags {
        if !f.is_empty() && seen.insert(f.clone()) {
            out.push(f);
        }
    }
    out
}

pub fn is_classic_mc(mc_version: &str) -> bool {
    let trimmed = mc_version.trim();
    let mut parts = trimmed.split('.');
    let major = parts.next().and_then(|s| s.parse::<u32>().ok());
    let minor = parts.next().and_then(|s| s.parse::<u32>().ok());
    matches!((major, minor), (Some(1), Some(m)) if m <= 12)
}

fn cpu_cores() -> usize {
    std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(4)
}

fn split_custom_args(input: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    let mut quote: Option<char> = None;
    for c in input.chars() {
        match quote {
            Some(q) => {
                if c == q {
                    quote = None;
                } else {
                    cur.push(c);
                }
            }
            None => {
                if c == '"' || c == '\'' {
                    quote = Some(c);
                } else if c.is_whitespace() {
                    if !cur.is_empty() {
                        out.push(std::mem::take(&mut cur));
                    }
                } else {
                    cur.push(c);
                }
            }
        }
    }
    if !cur.is_empty() {
        out.push(cur);
    }
    out
}

#[allow(dead_code)]
pub fn build_optimized_jvm_args(
    preset: &str,
    java_major: u32,
    min_ram_mb: u32,
    max_ram_mb: u32,
    custom_args: &str,
    mc_version: &str,
) -> Vec<String> {
    build_optimized_jvm_args_with_env(
        preset,
        java_major,
        min_ram_mb,
        max_ram_mb,
        custom_args,
        mc_version,
        cfg!(target_os = "windows"),
        cpu_cores(),
    )
}

#[allow(clippy::too_many_arguments)]
pub fn build_optimized_jvm_args_with_env(
    preset: &str,
    java_major: u32,
    min_ram_mb: u32,
    max_ram_mb: u32,
    custom_args: &str,
    mc_version: &str,
    is_win: bool,
    cores_count: usize,
) -> Vec<String> {
    let safe_max = max_ram_mb.clamp(512, 32768);
    let safe_min = min_ram_mb.clamp(256, safe_max);
    let p = if preset.trim().is_empty() {
        "astren_ultra".to_string()
    } else {
        preset.trim().to_lowercase()
    };

    let mut base: Vec<String> = vec![
        format!("-Xms{}M", safe_min),
        format!("-Xmx{}M", safe_max),
        "-Djava.net.preferIPv4Stack=true".to_string(),
        "-Djava.net.preferIPv6Addresses=false".to_string(),
        "-Dvelocity.natives-disabled=true".to_string(),
        "-Dsun.net.client.defaultConnectTimeout=15000".to_string(),
        "-Dsun.net.client.defaultReadTimeout=15000".to_string(),
        "-Dsun.net.inetaddr.ttl=60".to_string(),
        "-Dnetworkaddress.cache.ttl=60".to_string(),
        "-Djoml.sinLookup=false".to_string(),
        "-Dorg.lwjgl.util.Debug=false".to_string(),
        "-Dorg.lwjgl.util.DebugAllocator=false".to_string(),
        "-Dorg.lwjgl.system.stackSize=256".to_string(),
        "-Djdk.nio.maxCachedBufferSize=262144".to_string(),
        "-Dorg.lwjgl.opengl.Display.allowSoftwareOpenGL=false".to_string(),
        "-Dio.netty.allocator.type=pooled".to_string(),
        "-Dio.netty.noPreferDirect=false".to_string(),
        "-XX:+UnlockExperimentalVMOptions".to_string(),
        "-Dfml.readTimeout=120".to_string(),
        "-Dlog4j2.formatMsgNoLookups=true".to_string(),
        "-Dfml.earlyprogresswindow=false".to_string(),
        "-Dsun.rmi.dgc.server.gcInterval=2147483646".to_string(),
        "-XX:+DisableExplicitGC".to_string(),
        "-XX:+PerfDisableSharedMem".to_string(),
        "-XX:ReservedCodeCacheSize=512M".to_string(),
        "-XX:+UseCodeCacheFlushing".to_string(),
    ];

    if is_win {
        base.extend([
            "-Dsun.java2d.d3d=false".to_string(),
            "-Dsun.java2d.noddraw=true".to_string(),
            "-Dsun.java2d.ddoffscreen=false".to_string(),
            ]);
    } else if cfg!(target_os = "macos") {
        base.push("-XstartOnFirstThread".to_string());
        base.push("-Xdock:name=Astren Client".to_string());
    }
    if java_major >= 24 {
        base.push("-XX:+UseCompactObjectHeaders".to_string());
    }
    if safe_max <= 30720 {
        base.push("-XX:+UseCompressedOops".to_string());
    }
    if java_major >= 17 {
        base.push("-XX:+SegmentedCodeCache".to_string());
        base.push("-XX:+UseFastUnorderedTimeStamps".to_string());
        base.push("-XX:+AlwaysActAsServerClassMachine".to_string());
    }
    if !matches!(
        p.as_str(),
        "low_end" | "extreme_fps" | "low_ram" | "astren_lokey" | "astren_mini" | "astren_lite" | "obsidian_mini" | "obsidian_lite"
    )
        && (3072..=12288).contains(&safe_max)
    {
        base.push("-XX:+AlwaysPreTouch".to_string());
    }
    if java_major <= 8 || is_classic_mc(mc_version) {
        base.push("-Dfml.ignoreInvalidMinecraftCertificates=true".to_string());
        base.push("-Dfml.ignorePatchDiscrepancies=true".to_string());
    }

    let cores = cores_count.max(1);
    match p.as_str() {
        "custom" => {
            for tok in split_custom_args(custom_args) {
                base.push(tok);
            }
            dedupe_flags(base)
        }
        "hyperdrive" | "astren_ultra" | "obsidian_ultra" => {
            let pgc = if cores <= 4 {
                2
            } else if cores <= 8 {
                4
            } else {
                (cores / 3).clamp(4, 8)
            };
            let cgc = (pgc / 2).max(1);
            base.extend([
                "-XX:+UseG1GC".to_string(),
                "-XX:+UseStringDeduplication".to_string(),
                format!("-XX:ParallelGCThreads={}", pgc),
                format!("-XX:ConcGCThreads={}", cgc),
                "-XX:+ParallelRefProcEnabled".to_string(),
                "-XX:MaxGCPauseMillis=10".to_string(),
                "-XX:G1NewSizePercent=25".to_string(),
                "-XX:G1MaxNewSizePercent=40".to_string(),
                if safe_max >= 4096 {
                    "-XX:G1HeapRegionSize=16M".to_string()
                } else {
                    "-XX:G1HeapRegionSize=8M".to_string()
                },
                "-XX:G1ReservePercent=20".to_string(),
                "-XX:InitiatingHeapOccupancyPercent=15".to_string(),
                "-XX:G1HeapWastePercent=5".to_string(),
                "-XX:G1MixedGCCountTarget=8".to_string(),
                "-XX:G1MixedGCLiveThresholdPercent=90".to_string(),
                "-XX:G1RSetUpdatingPauseTimePercent=5".to_string(),
                "-XX:MaxTenuringThreshold=1".to_string(),
                "-XX:SurvivorRatio=32".to_string(),
                "-XX:SoftRefLRUPolicyMSPerMB=1000".to_string(),
                "-XX:CompileThreshold=1500".to_string(),
            ]);
            if java_major >= 17 {
                base.push("-XX:G1PeriodicGCInterval=0".to_string());
            }
            if safe_max >= 3072 {
                base.push("-XX:+AlwaysPreTouch".to_string());
            }
            dedupe_flags(base)
        }
        "astren_cloor" => {
            let mut flags = base;
            let c2_turbo: [&str; 8] = [
                "-XX:+UseNUMA",
                "-XX:+UseFastUnorderedTimeStamps",
                "-XX:+TieredCompilation",
                "-XX:TieredStopAtLevel=4",
                "-XX:CompileThresholdScaling=0.8",
                "-XX:+Inline",
                "-XX:MaxInlineLevel=15",
                "-XX:FreqInlineSize=450",
            ];
            if java_major >= 21 && safe_max >= 256 {
                let soft_mb = (((safe_max as f64 * 0.95) as u32 / 32) * 32)
                    .max(safe_min)
                    .min(safe_max);
                let cgc = (cores / 4).clamp(1, 3);
                let pgc = (cores / 2).clamp(2, 8);
                flags.push("-XX:+UseZGC".into());
                if java_major < 24 {
                    flags.push("-XX:+ZGenerational".into());
                }
                flags.extend([
                    "-XX:-ZUncommit".into(),
                    "-XX:ZAllocationSpikeTolerance=4".into(),
                    "-XX:ZCollectionInterval=0".into(),
                    format!("-XX:SoftMaxHeapSize={soft_mb}M"),
                    format!("-XX:ConcGCThreads={cgc}"),
                    format!("-XX:ParallelGCThreads={pgc}"),
                    "-XX:SoftRefLRUPolicyMSPerMB=150".into(),
                    "-XX:+AlwaysPreTouch".into(),
                ]);
                for f in c2_turbo {
                    flags.push(f.into());
                }
                dedupe_flags(flags)
            } else {
                let pgc = (cores / 2).clamp(2, 6);
                let cgc = (pgc / 2).max(1);
                flags.extend([
                    "-XX:+UseG1GC".into(),
                    format!("-XX:ParallelGCThreads={pgc}"),
                    format!("-XX:ConcGCThreads={cgc}"),
                    "-XX:+ParallelRefProcEnabled".into(),
                    "-XX:MaxGCPauseMillis=8".into(),
                    if safe_max >= 6144 { "-XX:G1HeapRegionSize=16M" } else { "-XX:G1HeapRegionSize=8M" }.into(),
                    if safe_max >= 4096 { "-XX:G1NewSizePercent=35" } else { "-XX:G1NewSizePercent=25" }.into(),
                    if safe_max >= 4096 { "-XX:G1MaxNewSizePercent=55" } else { "-XX:G1MaxNewSizePercent=45" }.into(),
                    "-XX:G1ReservePercent=18".into(),
                    "-XX:InitiatingHeapOccupancyPercent=20".into(),
                    "-XX:G1HeapWastePercent=5".into(),
                    "-XX:G1MixedGCCountTarget=10".into(),
                    "-XX:G1MixedGCLiveThresholdPercent=88".into(),
                    "-XX:G1RSetUpdatingPauseTimePercent=5".into(),
                    "-XX:MaxTenuringThreshold=1".into(),
                    "-XX:SurvivorRatio=32".into(),
                    "-XX:SoftRefLRUPolicyMSPerMB=200".into(),
                ]);
                if java_major >= 17 {
                    flags.push("-XX:G1PeriodicGCInterval=0".into());
                }
                if safe_max >= 4096 {
                    flags.push("-XX:+AlwaysPreTouch".into());
                }
                for f in c2_turbo {
                    flags.push(f.into());
                }
                dedupe_flags(flags)
            }
        }
        "astren_lokey" => {
            let mut flags = base;
            if java_major >= 21 && safe_max >= 256 {
                let soft_mb = (((safe_max as f64 * 0.90) as u32 / 32) * 32)
                    .max(safe_min)
                    .min(safe_max);
                let cgc = (cores / 4).clamp(1, 4);
                let pgc = (cores / 2).clamp(2, 6);
                flags.push("-XX:+UseZGC".into());
                if java_major < 24 {
                    flags.push("-XX:+ZGenerational".into());
                }
                flags.extend([
                    "-XX:-ZUncommit".into(),
                    "-XX:ZAllocationSpikeTolerance=5".into(),
                    format!("-XX:SoftMaxHeapSize={soft_mb}M"),
                    format!("-XX:ConcGCThreads={cgc}"),
                    format!("-XX:ParallelGCThreads={pgc}"),
                    "-XX:SoftRefLRUPolicyMSPerMB=250".into(),
                ]);
                if safe_max >= 4096 {
                    flags.push("-XX:+AlwaysPreTouch".into());
                }
                dedupe_flags(flags)
            } else {
                let pgc = (cores / 2).clamp(1, 4);
                let cgc = (pgc / 2).max(1);
                flags.extend([
                    "-XX:+UseG1GC".into(),
                    format!("-XX:ParallelGCThreads={pgc}"),
                    format!("-XX:ConcGCThreads={cgc}"),
                    "-XX:+ParallelRefProcEnabled".into(),
                    "-XX:MaxGCPauseMillis=6".into(),
                    if safe_max > 4096 { "-XX:G1HeapRegionSize=8M" } else { "-XX:G1HeapRegionSize=4M" }.into(),
                    "-XX:G1NewSizePercent=20".into(),
                    "-XX:G1MaxNewSizePercent=35".into(),
                    "-XX:G1ReservePercent=15".into(),
                    "-XX:InitiatingHeapOccupancyPercent=25".into(),
                    "-XX:G1HeapWastePercent=5".into(),
                    "-XX:G1MixedGCCountTarget=12".into(),
                    "-XX:G1MixedGCLiveThresholdPercent=85".into(),
                    "-XX:G1RSetUpdatingPauseTimePercent=5".into(),
                    "-XX:MaxTenuringThreshold=1".into(),
                    "-XX:SurvivorRatio=32".into(),
                    "-XX:SoftRefLRUPolicyMSPerMB=250".into(),
                ]);
                if java_major >= 17 {
                    flags.push("-XX:G1PeriodicGCInterval=0".into());
                }
                if cores <= 2 {
                    flags.push("-XX:CICompilerCount=2".into());
                }
                dedupe_flags(flags)
            }
        }
        "zgc" | "zgc_smooth" => {
            if java_major >= 24 {
                base.extend([
                    "-XX:+UseZGC".to_string(),
                    "-XX:+ZUncommit".to_string(),
                    "-XX:ZUncommitDelay=300".to_string(),
                    "-XX:+AlwaysPreTouch".to_string(),
                ]);
            } else if java_major >= 21 {
                base.extend([
                    "-XX:+UseZGC".to_string(),
                    "-XX:+ZGenerational".to_string(),
                    "-XX:+ZUncommit".to_string(),
                    "-XX:ZUncommitDelay=300".to_string(),
                    "-XX:+AlwaysPreTouch".to_string(),
                ]);
            } else if java_major >= 17 {
                base.extend([
                    "-XX:+UseZGC".to_string(),
                    "-XX:+ZUncommit".to_string(),
                    "-XX:+AlwaysPreTouch".to_string(),
                ]);
            } else {
                base.extend(fps_flags());
            }
            dedupe_flags(base)
        }
        "astren_mini" | "astren_lite" | "obsidian_mini" | "obsidian_lite" | "extreme_fps" | "low_ram" | "low_end" => {
            base.extend([
                "-XX:+UseG1GC".to_string(),
                "-XX:+UseStringDeduplication".to_string(),
                "-XX:MaxGCPauseMillis=12".to_string(),
                "-XX:SoftRefLRUPolicyMSPerMB=500".to_string(),
                "-XX:+ParallelRefProcEnabled".to_string(),
                "-XX:G1HeapRegionSize=4M".to_string(),
                "-XX:G1ReservePercent=10".to_string(),
                "-XX:G1NewSizePercent=20".to_string(),
                "-XX:G1HeapWastePercent=5".to_string(),
                "-XX:G1MixedGCCountTarget=4".to_string(),
                "-XX:G1MixedGCLiveThresholdPercent=90".to_string(),
                "-XX:InitiatingHeapOccupancyPercent=20".to_string(),
            ]);
            if java_major >= 17 {
                base.push("-XX:G1PeriodicGCInterval=0".to_string());
            }
            if cores <= 2 {
                base.push("-XX:CICompilerCount=2".to_string());
            }
            dedupe_flags(base)
        }
        "fps" => {
            base.extend(fps_flags());
            dedupe_flags(base)
        }
        _ => {
            base.extend(aikar_flags());
            dedupe_flags(base)
        }
    }
}

fn fps_flags() -> Vec<String> {
    vec![
        "-XX:+UseG1GC",
        "-XX:+ParallelRefProcEnabled",
        "-XX:+AlwaysPreTouch",
        "-XX:+DisableExplicitGC",
        "-XX:+UseStringDeduplication",
        "-XX:MaxGCPauseMillis=35",
        "-XX:G1NewSizePercent=25",
        "-XX:G1ReservePercent=20",
    ]
    .into_iter()
    .map(String::from)
    .collect()
}

fn aikar_flags() -> Vec<String> {
    vec![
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
    .into_iter()
    .map(String::from)
    .collect()
}

pub fn cmd_build_jvm_args(args: &[String]) {
    if args.len() < 4 {
        eprintln!("Usage: build-jvm-args <preset> <java_major> <min_ram_mb> <max_ram_mb> [mc_version] [custom_args]");
        std::process::exit(1);
    }
    let preset = &args[0];
    let java_major = args[1].parse::<u32>().unwrap_or(21);
    let min_ram = args[2].parse::<u32>().unwrap_or(1024);
    let max_ram = args[3].parse::<u32>().unwrap_or(4096);
    let mc_ver = args.get(4).map(|s| s.as_str()).unwrap_or("");
    let custom = args.get(5).map(|s| s.as_str()).unwrap_or("");
    let is_win = args
        .get(6)
        .map(|s| s == "1" || s.eq_ignore_ascii_case("true") || s.eq_ignore_ascii_case("windows"))
        .unwrap_or(cfg!(target_os = "windows"));
    let cores = args
        .get(7)
        .and_then(|s| s.parse::<usize>().ok())
        .filter(|&c| c > 0)
        .unwrap_or_else(cpu_cores);

    let flags = build_optimized_jvm_args_with_env(preset, java_major, min_ram, max_ram, custom, mc_ver, is_win, cores);
    let out: Value = json!({
        "ok": true,
        "preset": preset,
        "java_major": java_major,
        "flags": flags
    });
    println!("{}", out);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_low_ram_excludes_always_pretouch() {
        let flags = build_optimized_jvm_args("low_ram", 21, 1024, 4096, "", "1.21.4");
        assert!(!flags.iter().any(|f| f == "-XX:+AlwaysPreTouch"));
        assert!(flags.iter().any(|f| f == "-XX:+SegmentedCodeCache"));
    }

    #[test]
    fn test_zgc_generational_java21_vs_java24() {
        let f21 = build_optimized_jvm_args("zgc", 21, 2048, 6144, "", "1.21.4");
        assert!(f21.iter().any(|f| f == "-XX:+ZGenerational"));
        let f24 = build_optimized_jvm_args("zgc", 24, 2048, 6144, "", "1.21.4");
        assert!(f24.iter().any(|f| f == "-XX:+UseZGC"));
        assert!(!f24.iter().any(|f| f == "-XX:+ZGenerational"));
    }

    #[test]
    fn test_classic_mc_detection() {
        assert!(is_classic_mc("1.8.9"));
        assert!(is_classic_mc("1.12.2"));
        assert!(!is_classic_mc("1.21.4"));
    }
}
