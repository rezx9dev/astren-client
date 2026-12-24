//! Native Privacy Redactor & Diagnostics ZIP Bundle Builder in Rust.

use serde_json::{json, Value};
use std::fs::{self, File};
use std::io::Write;
use std::path::Path;
use zip::write::SimpleFileOptions;

fn is_ipv4_token(tok: &str) -> bool {
    let clean = tok.trim_matches(|c: char| !c.is_ascii_digit() && c != '.');
    let parts: Vec<&str> = clean.split('.').collect();
    if parts.len() != 4 {
        return false;
    }
    parts.iter().all(|p| !p.is_empty() && p.len() <= 3 && p.parse::<u8>().is_ok())
}

fn redact_url_creds(line: &str) -> String {
    let mut res = line.to_string();
    for scheme in ["https://", "http://"] {
        let mut search_from = 0;
        while let Some(rel) = res[search_from..].find(scheme) {
            let start = search_from + rel + scheme.len();
            let rest = &res[start..];
            let end_host = rest.find(|c: char| c == '/' || c.is_whitespace()).unwrap_or(rest.len());
            let authority = &rest[..end_host];
            if let Some(at_pos) = authority.find('@') {
                let replacement = format!("[REDACTED]{}", &authority[at_pos..]);
                res.replace_range(start..start + end_host, &replacement);
                search_from = start + replacement.len();
            } else {
                search_from = start + end_host;
            }
        }
    }
    res
}

fn redact_tokens_in_line(line: &str) -> String {
    let line = redact_url_creds(line);
    let mut out_words: Vec<String> = Vec::new();
    for word in line.split(' ') {
        if word.contains('@') && !word.contains("://") {
            let trimmed = word.trim_matches(|c: char| matches!(c, ',' | ';' | ')' | '(' | '"' | '\''));
            if let Some(at) = trimmed.find('@') {
                let domain = &trimmed[at + 1..];
                if at > 0 && domain.contains('.') && domain.len() >= 3 {
                    out_words.push("[REDACTED_EMAIL]".to_string());
                    continue;
                }
            }
        }
        if is_ipv4_token(word) {
            out_words.push("[REDACTED_IP]".to_string());
            continue;
        }
        out_words.push(word.to_string());
    }
    out_words.join(" ")
}

pub fn redact_sensitive_text(input: &str, secrets: &[String]) -> String {
    let mut out = input.to_string();
    for secret in secrets {
        let s = secret.trim();
        if s.len() >= 4 {
            out = out.replace(s, "[REDACTED]");
        }
    }
    let mut cleaned_lines: Vec<String> = Vec::new();
    for line in out.lines() {
        let mut cur = redact_tokens_in_line(line);
        for marker in ["Bearer ", "access_token=", "refresh_token=", "access_token:", "refresh_token:", "accessToken\":\""] {
            if let Some(idx) = cur.find(marker) {
                let prefix = &cur[..idx + marker.len()];
                cur = format!("{}[REDACTED]", prefix);
            }
        }
        cleaned_lines.push(cur);
    }
    cleaned_lines.join("\n")
}

pub fn cmd_build_diagnostics(args: &[String]) {
    if args.len() < 2 {
        eprintln!("Usage: build-diagnostics <out_zip_path> <payload_json>");
        std::process::exit(1);
    }
    let out_path = Path::new(&args[0]);
    let payload: Value = match serde_json::from_str(&args[1]) {
        Ok(v) => v,
        Err(e) => {
            println!("{}", json!({ "ok": false, "error": e.to_string() }));
            return;
        }
    };

    let secrets: Vec<String> = payload
        .get("secrets")
        .and_then(|v| v.as_array())
        .map(|arr| {
            arr.iter()
                .filter_map(|v| v.as_str().map(String::from))
                .collect()
        })
        .unwrap_or_default();

    let files_map = match payload.get("files").and_then(|v| v.as_object()) {
        Some(m) => m,
        None => {
            println!("{}", json!({ "ok": false, "error": "Missing files map" }));
            return;
        }
    };

    if let Some(parent) = out_path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let tmp_path = out_path.with_extension("diag.part");
    let file = match File::create(&tmp_path) {
        Ok(f) => f,
        Err(e) => {
            println!("{}", json!({ "ok": false, "error": e.to_string() }));
            return;
        }
    };
    let mut zip_writer = zip::ZipWriter::new(file);
    let opts = SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
    let mut count: u64 = 0;

    for (name, content_val) in files_map {
        let raw = content_val.as_str().unwrap_or("");
        let redacted = redact_sensitive_text(raw, &secrets);
        if zip_writer.start_file(name, opts).is_ok() && zip_writer.write_all(redacted.as_bytes()).is_ok() {
            count += 1;
        }
    }

    if zip_writer.finish().is_err() || fs::rename(&tmp_path, out_path).is_err() {
        let _ = fs::remove_file(&tmp_path);
        println!("{}", json!({ "ok": false, "error": "Failed to finalize diagnostics archive" }));
        return;
    }

    println!(
        "{}",
        json!({
            "ok": true,
            "path": out_path.to_string_lossy(),
            "files": count,
            "engine": "rust"
        })
    );
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_redact_sensitive_text_scrubs_secrets_and_tokens() {
        let input = "User OmarDev logged in\nAuthorization: Bearer eyJhbGciOi12345\n";
        let scrubbed = redact_sensitive_text(input, &["OmarDev".to_string()]);
        assert!(!scrubbed.contains("OmarDev"));
        assert!(!scrubbed.contains("eyJhbGciOi12345"));
        assert!(scrubbed.contains("[REDACTED]"));
    }
}
