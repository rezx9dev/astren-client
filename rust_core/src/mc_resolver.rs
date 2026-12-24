//! Native Minecraft Version JSON Resolver, Rule Evaluator & Classpath Builder.
//!
//! Resolves `inheritsFrom` parent chains (Fabric/Forge/NeoForge -> Vanilla),
//! evaluates Mojang OS/arch rules, maps Maven coordinates to local `.jar` paths,
//! and constructs the exact classpath + missing-libraries list natively in Rust.

use serde_json::{json, Value};
use std::collections::HashSet;
use std::fs;
use std::path::{Path, PathBuf};

pub fn current_mc_os() -> &'static str {
    if cfg!(target_os = "windows") {
        "windows"
    } else if cfg!(target_os = "macos") {
        "osx"
    } else {
        "linux"
    }
}

pub fn maven_coord_to_rel_path(coord: &str) -> Option<String> {
    let parts: Vec<&str> = coord.split(':').collect();
    if parts.len() < 3 {
        return None;
    }
    let group_path = parts[0].replace('.', "/");
    let artifact = parts[1];
    let version = parts[2];
    let mut ext = "jar";
    let mut ver_clean = version;
    if let Some((v, e)) = version.split_once('@') {
        ver_clean = v;
        ext = e;
    }
    if let Some(classifier_raw) = parts.get(3) {
        let mut cls = *classifier_raw;
        if let Some((c, e)) = classifier_raw.split_once('@') {
            cls = c;
            ext = e;
        }
        Some(format!("{}/{}/{}/{}-{}-{}.{}", group_path, artifact, ver_clean, artifact, ver_clean, cls, ext))
    } else {
        Some(format!("{}/{}/{}/{}-{}.{}", group_path, artifact, ver_clean, artifact, ver_clean, ext))
    }
}

pub fn evaluate_rules(rules: Option<&Value>, os_name: &str) -> bool {
    let arr = match rules.and_then(|v| v.as_array()) {
        Some(a) if !a.is_empty() => a,
        _ => return true,
    };
    let mut allowed = false;
    for rule in arr {
        let action = rule.get("action").and_then(|v| v.as_str()).unwrap_or("allow");
        if rule.get("features").is_some() {
            continue;
        }
        let os_match = match rule.get("os").and_then(|o| o.get("name")).and_then(|n| n.as_str()) {
            Some(req_os) => req_os == os_name,
            None => true,
        };
        if os_match {
            allowed = action == "allow";
        }
    }
    allowed
}

fn load_version_chain(mc_dir: &Path, version_id: &str) -> Result<Vec<Value>, String> {
    let mut chain: Vec<Value> = Vec::new();
    let mut seen: HashSet<String> = HashSet::new();
    let mut cur = version_id.to_string();
    for _ in 0..8 {
        if !seen.insert(cur.clone()) {
            break;
        }
        let json_path = mc_dir.join("versions").join(&cur).join(format!("{}.json", cur));
        let raw = fs::read_to_string(&json_path)
            .map_err(|e| format!("Failed to read {}: {}", json_path.display(), e))?;
        let val: Value = serde_json::from_str(&raw)
            .map_err(|e| format!("Invalid JSON in {}: {}", json_path.display(), e))?;
        let parent = val.get("inheritsFrom").and_then(|v| v.as_str()).map(String::from);
        chain.push(val);
        match parent {
            Some(p) if !p.is_empty() => cur = p,
            _ => break,
        }
    }
    Ok(chain)
}

pub fn cmd_resolve_version(args: &[String]) {
    if args.len() < 2 {
        eprintln!("Usage: resolve-version <mc_dir> <version_id>");
        std::process::exit(1);
    }
    let mc_dir = Path::new(&args[0]);
    let version_id = &args[1];
    let os_name = current_mc_os();
    let chain = match load_version_chain(mc_dir, version_id) {
        Ok(c) => c,
        Err(e) => {
            println!("{}", json!({ "ok": false, "error": e }));
            return;
        }
    };

    let main_class = chain
        .iter()
        .find_map(|v| v.get("mainClass").and_then(|m| m.as_str()))
        .unwrap_or("")
        .to_string();
    let asset_index = chain
        .iter()
        .find_map(|v| v.get("assetIndex").and_then(|a| a.get("id")).and_then(|id| id.as_str()))
        .unwrap_or("")
        .to_string();
    let java_major = chain
        .iter()
        .find_map(|v| v.get("javaVersion").and_then(|j| j.get("majorVersion")).and_then(|m| m.as_u64()))
        .unwrap_or(21);

    let lib_root = mc_dir.join("libraries");
    let mut seen_paths: HashSet<String> = HashSet::new();
    let mut classpath: Vec<String> = Vec::new();
    let mut missing_libs: Vec<Value> = Vec::new();

    for ver in &chain {
        if let Some(libs) = ver.get("libraries").and_then(|v| v.as_array()) {
            for lib in libs {
                if !evaluate_rules(lib.get("rules"), os_name) {
                    continue;
                }
                let rel_opt = lib
                    .get("downloads")
                    .and_then(|d| d.get("artifact"))
                    .and_then(|a| a.get("path"))
                    .and_then(|p| p.as_str())
                    .map(String::from)
                    .or_else(|| lib.get("name").and_then(|n| n.as_str()).and_then(maven_coord_to_rel_path));
                let rel = match rel_opt {
                    Some(r) => r,
                    None => continue,
                };
                if !seen_paths.insert(rel.clone()) {
                    continue;
                }
                let full: PathBuf = lib_root.join(&rel);
                if full.is_file() {
                    classpath.push(full.to_string_lossy().to_string());
                } else {
                    let url = lib
                        .get("downloads")
                        .and_then(|d| d.get("artifact"))
                        .and_then(|a| a.get("url"))
                        .and_then(|u| u.as_str())
                        .unwrap_or("");
                    let sha1 = lib
                        .get("downloads")
                        .and_then(|d| d.get("artifact"))
                        .and_then(|a| a.get("sha1"))
                        .and_then(|s| s.as_str())
                        .unwrap_or("");
                    missing_libs.push(json!({
                        "rel_path": rel,
                        "dest": full.to_string_lossy(),
                        "url": url,
                        "sha1": sha1
                    }));
                }
            }
        }
    }

    let sep = if cfg!(target_os = "windows") { ";" } else { ":" };
    let cp_joined = classpath.join(sep);

    println!(
        "{}",
        json!({
            "ok": true,
            "version_id": version_id,
            "main_class": main_class,
            "asset_index": asset_index,
            "java_major": java_major,
            "classpath_count": classpath.len(),
            "classpath": cp_joined,
            "missing_count": missing_libs.len(),
            "missing_libraries": missing_libs
        })
    );
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_maven_coord_to_rel_path() {
        assert_eq!(
            maven_coord_to_rel_path("org.lwjgl:lwjgl:3.3.3"),
            Some("org/lwjgl/lwjgl/3.3.3/lwjgl-3.3.3.jar".to_string())
        );
        assert_eq!(
            maven_coord_to_rel_path("org.lwjgl:lwjgl:3.3.3:natives-linux"),
            Some("org/lwjgl/lwjgl/3.3.3/lwjgl-3.3.3-natives-linux.jar".to_string())
        );
    }

    #[test]
    fn test_evaluate_rules_os_filtering() {
        let rules = json!([
            { "action": "allow", "os": { "name": "linux" } }
        ]);
        assert!(evaluate_rules(Some(&rules), "linux"));
        assert!(!evaluate_rules(Some(&rules), "windows"));
    }
}
