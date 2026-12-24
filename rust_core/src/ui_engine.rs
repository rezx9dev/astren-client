//! Native Rust UI Compute Engine for Astren Client.
//!
//! Moves CPU-bound frontend data processing out of JavaScript (`ui/app.js`) into
//! compiled Rust: fuzzy Command Palette ranking, 1000+ Minecraft version filtering
//! & sorting, large mod-list filtering, console log classification + HTML escaping,
//! and human-readable telemetry formatting.

use serde_json::{json, Value};
use std::collections::HashSet;

pub fn escape_html_fast(input: &str) -> String {
    let mut out = String::with_capacity(input.len() + 16);
    for ch in input.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&#39;"),
            _ => out.push(ch),
        }
    }
    out
}

pub fn format_downloads_compact(n: u64) -> String {
    if n >= 1_000_000 {
        format!("{:.1}M", (n as f64) / 1_000_000.0)
    } else if n >= 1_000 {
        format!("{:.1}K", (n as f64) / 1_000.0)
    } else {
        n.to_string()
    }
}

pub fn format_playtime_compact(sec: u64) -> String {
    let hours = sec / 3600;
    let mins = (sec % 3600) / 60;
    if hours > 0 {
        format!("{}h {}m", hours, mins)
    } else if mins > 0 {
        format!("{}m", mins)
    } else {
        format!("{}s", sec)
    }
}

pub fn format_bytes_human(bytes: u64) -> String {
    const GB: f64 = 1024.0 * 1024.0 * 1024.0;
    const MB: f64 = 1024.0 * 1024.0;
    const KB: f64 = 1024.0;
    let b = bytes as f64;
    if b >= GB {
        format!("{:.2} GB", b / GB)
    } else if b >= MB {
        format!("{:.1} MB", b / MB)
    } else if b >= KB {
        format!("{:.0} KB", b / KB)
    } else {
        format!("{} B", bytes)
    }
}

struct PaletteDef {
    id: &'static str,
    label: &'static str,
    keywords: &'static str,
}

const PALETTE_CATALOG: &[PaletteDef] = &[
    PaletteDef { id: "launch", label: "🚀 Launch Astren Client (Ctrl+Enter)", keywords: "play start run game launch" },
    PaletteDef { id: "mods", label: "🧩 Browse & Install Mods (Alt+2)", keywords: "mods modrinth curseforge jar sodium iris" },
    PaletteDef { id: "import_jar", label: "➕ Import Local Mod (.jar)", keywords: "import add local jar mod file" },
    PaletteDef { id: "open_mods", label: "📂 Open Active Mods Folder", keywords: "folder mods directory files" },
    PaletteDef { id: "open_instance", label: "📁 Open Active Profile Folder", keywords: "folder instance profile directory" },
    PaletteDef { id: "fps_boost", label: "⚡ Run 1-Click FPS Boost", keywords: "fps boost optimize turbo speed lag vulkan" },
    PaletteDef { id: "auto_ram", label: "🧠 Auto-Tune RAM for This PC", keywords: "ram memory auto tune java zgc" },
    PaletteDef { id: "modpacks", label: "📦 Browse Modpacks (Alt+3)", keywords: "modpacks packs mrpack" },
    PaletteDef { id: "servers", label: "🌐 Open Servers Hub (Alt+4)", keywords: "servers multiplayer ping ip connect" },
    PaletteDef { id: "preflight", label: "🩺 Run Pre-Flight System & Vulkan Health Check", keywords: "preflight health doctor vulkan check" },
    PaletteDef { id: "update", label: "🔄 Check for Launcher Updates", keywords: "update version github release" },
    PaletteDef { id: "import_profile", label: "📦 Import Portable Profile (.obsprofile.zip)", keywords: "import portable profile backup zip" },
    PaletteDef { id: "content", label: "🌍 Open Worlds, Resource Packs & Shaders Hub", keywords: "worlds shaders resourcepacks screenshots" },
    PaletteDef { id: "clean_cache", label: "🧹 Turbo Clean Cache & RAM", keywords: "clean cache ram free" },
    PaletteDef { id: "toggle_theme", label: "🎨 Switch Dark OLED / Pearl Light Theme", keywords: "theme dark light mode color" },
    PaletteDef { id: "toggle_lang", label: "🌐 Switch English / العربية", keywords: "language arabic english ar en" },
    PaletteDef { id: "console", label: "🖥️ Open Live Console", keywords: "console logs crash debug" },
];

fn fuzzy_score(haystack: &str, needle: &str) -> i32 {
    if needle.is_empty() {
        return 100;
    }
    let h = haystack.to_lowercase();
    let n = needle.to_lowercase();
    if h == n {
        return 1000;
    }
    if h.starts_with(&n) {
        return 500;
    }
    if let Some(pos) = h.find(&n) {
        return 300 - (pos as i32).min(150);
    }
    // Subsequence fuzzy match
    let mut hi = h.chars();
    let mut matched = 0i32;
    for nc in n.chars() {
        let mut found = false;
        for hc in hi.by_ref() {
            if hc == nc {
                found = true;
                matched += 1;
                break;
            }
        }
        if !found {
            return 0;
        }
    }
    50 + matched * 5
}

pub fn rank_palette_actions(query: &str) -> Vec<Value> {
    let q = query.trim().to_lowercase();
    let mut scored: Vec<(i32, usize, &PaletteDef)> = Vec::with_capacity(PALETTE_CATALOG.len());
    for (idx, item) in PALETTE_CATALOG.iter().enumerate() {
        if q.is_empty() {
            scored.push((100, idx, item));
        } else {
            let s_label = fuzzy_score(item.label, &q);
            let s_kw = fuzzy_score(item.keywords, &q);
            let best = s_label.max(s_kw);
            if best > 0 {
                scored.push((best, idx, item));
            }
        }
    }
    scored.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
    scored
        .into_iter()
        .map(|(score, _, item)| {
            json!({
                "id": item.id,
                "label": item.label,
                "score": score
            })
        })
        .collect()
}

pub fn cmd_ui_rank_palette(args: &[String]) {
    let query = args.first().map(|s| s.as_str()).unwrap_or("");
    let items = rank_palette_actions(query);
    println!("{}", json!({ "ok": true, "items": items, "engine": "rust" }));
}

pub fn cmd_ui_filter_versions(args: &[String]) {
    let raw = match args.first() {
        Some(s) => s,
        None => {
            eprintln!("Usage: ui-filter-versions <payload_json>");
            std::process::exit(1);
        }
    };
    let payload: Value = match serde_json::from_str(raw) {
        Ok(v) => v,
        Err(e) => {
            println!("{}", json!({ "ok": false, "error": e.to_string(), "items": [] }));
            return;
        }
    };
    let query = payload.get("query").and_then(|v| v.as_str()).unwrap_or("").trim().to_lowercase();
    let v_type = payload.get("type").and_then(|v| v.as_str()).unwrap_or("all");
    let era = payload.get("era").and_then(|v| v.as_str()).unwrap_or("all");
    let sort = payload.get("sort").and_then(|v| v.as_str()).unwrap_or("newest");
    let limit = payload.get("limit").and_then(|v| v.as_u64()).unwrap_or(60).clamp(1, 500) as usize;

    let installed: HashSet<String> = payload
        .get("installed")
        .and_then(|v| v.as_array())
        .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
        .unwrap_or_default();

    let versions = payload.get("versions").and_then(|v| v.as_array()).cloned().unwrap_or_default();
    let mut filtered: Vec<Value> = versions
        .into_iter()
        .filter(|v| {
            let id = v.get("id").and_then(|x| x.as_str()).unwrap_or("");
            let vt = v.get("type").and_then(|x| x.as_str()).unwrap_or("");
            let ve = v.get("era").and_then(|x| x.as_str()).unwrap_or("");
            let tag = v.get("popular_tag").and_then(|x| x.as_str()).unwrap_or("");
            if v_type != "all" && vt != v_type {
                return false;
            }
            if era == "installed" {
                if !installed.contains(id) {
                    return false;
                }
            } else if era != "all" && ve != era {
                return false;
            }
            if !query.is_empty() && !id.to_lowercase().contains(&query) && !tag.to_lowercase().contains(&query) {
                return false;
            }
            true
        })
        .collect();

    if sort == "oldest" {
        filtered.reverse();
    }
    let total_matched = filtered.len();
    filtered.truncate(limit);
    println!(
        "{}",
        json!({
            "ok": true,
            "total_matched": total_matched,
            "items": filtered,
            "engine": "rust"
        })
    );
}

pub fn cmd_ui_filter_mods(args: &[String]) {
    let raw = match args.first() {
        Some(s) => s,
        None => {
            eprintln!("Usage: ui-filter-mods <payload_json>");
            std::process::exit(1);
        }
    };
    let payload: Value = match serde_json::from_str(raw) {
        Ok(v) => v,
        Err(e) => {
            println!("{}", json!({ "ok": false, "error": e.to_string(), "items": [] }));
            return;
        }
    };
    let query = payload.get("query").and_then(|v| v.as_str()).unwrap_or("").trim().to_lowercase();
    let status = payload.get("status").and_then(|v| v.as_str()).unwrap_or("all");
    let sort = payload.get("sort").and_then(|v| v.as_str()).unwrap_or("name");
    let mods = payload.get("mods").and_then(|v| v.as_array()).cloned().unwrap_or_default();

    let mut out: Vec<Value> = mods
        .into_iter()
        .filter(|m| {
            let enabled = m.get("enabled").and_then(|v| v.as_bool()).unwrap_or(true);
            if status == "enabled" && !enabled {
                return false;
            }
            if status == "disabled" && enabled {
                return false;
            }
            if !query.is_empty() {
                let name = m.get("display_name").or_else(|| m.get("name")).and_then(|v| v.as_str()).unwrap_or("").to_lowercase();
                let fname = m.get("filename").and_then(|v| v.as_str()).unwrap_or("").to_lowercase();
                if !name.contains(&query) && !fname.contains(&query) {
                    return false;
                }
            }
            true
        })
        .collect();

    match sort {
        "size" => out.sort_by(|a, b| {
            let sa = a.get("size_kb").and_then(|v| v.as_f64()).unwrap_or(0.0);
            let sb = b.get("size_kb").and_then(|v| v.as_f64()).unwrap_or(0.0);
            sb.partial_cmp(&sa).unwrap_or(std::cmp::Ordering::Equal)
        }),
        "status" => out.sort_by(|a, b| {
            let ea = a.get("enabled").and_then(|v| v.as_bool()).unwrap_or(true);
            let eb = b.get("enabled").and_then(|v| v.as_bool()).unwrap_or(true);
            eb.cmp(&ea)
        }),
        _ => out.sort_by(|a, b| {
            let na = a.get("display_name").or_else(|| a.get("name")).and_then(|v| v.as_str()).unwrap_or("").to_lowercase();
            let nb = b.get("display_name").or_else(|| b.get("name")).and_then(|v| v.as_str()).unwrap_or("").to_lowercase();
            na.cmp(&nb)
        }),
    }

    println!("{}", json!({ "ok": true, "count": out.len(), "items": out, "engine": "rust" }));
}

pub fn cmd_ui_format_console(args: &[String]) {
    let raw = match args.first() {
        Some(s) => s,
        None => {
            eprintln!("Usage: ui-format-console <lines_json>");
            std::process::exit(1);
        }
    };
    let lines: Vec<String> = serde_json::from_str(raw).unwrap_or_default();
    let mut formatted: Vec<Value> = Vec::with_capacity(lines.len());
    for line in lines {
        let up = line.to_uppercase();
        let level = if up.contains("FATAL") || up.contains("/ERROR]") || up.contains("[ERROR]") || up.contains("EXCEPTION") {
            "error"
        } else if up.contains("/WARN]") || up.contains("[WARN]") {
            "warn"
        } else if up.contains("READY") || up.contains("SUCCESS") || up.contains("DONE (") {
            "success"
        } else {
            "info"
        };
        formatted.push(json!({
            "level": level,
            "html": escape_html_fast(&line)
        }));
    }
    println!("{}", json!({ "ok": true, "entries": formatted, "engine": "rust" }));
}

pub fn cmd_ui_format_stats(args: &[String]) {
    let downloads = args.first().and_then(|s| s.parse::<u64>().ok()).unwrap_or(0);
    let bytes = args.get(1).and_then(|s| s.parse::<u64>().ok()).unwrap_or(0);
    let playtime_sec = args.get(2).and_then(|s| s.parse::<u64>().ok()).unwrap_or(0);
    println!(
        "{}",
        json!({
            "ok": true,
            "downloads": format_downloads_compact(downloads),
            "bytes": format_bytes_human(bytes),
            "playtime": format_playtime_compact(playtime_sec),
            "engine": "rust"
        })
    );
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_fuzzy_palette_ranking_prioritizes_exact_and_keywords() {
        let ranked = rank_palette_actions("vulkan");
        assert!(!ranked.is_empty());
        let ids: Vec<&str> = ranked.iter().filter_map(|v| v["id"].as_str()).collect();
        assert!(ids.contains(&"preflight") || ids.contains(&"fps_boost"));
    }

    #[test]
    fn test_escape_html_and_formatters() {
        assert_eq!(escape_html_fast("<script>\"&'</script>"), "&lt;script&gt;&quot;&amp;&#39;&lt;/script&gt;");
        assert_eq!(format_downloads_compact(1_500_000), "1.5M");
        assert_eq!(format_downloads_compact(12_400), "12.4K");
        assert_eq!(format_playtime_compact(3720), "1h 2m");
        assert_eq!(format_bytes_human(1024 * 1024 * 20), "20.0 MB");
    }
}
