mod api_client;
mod diagnostics_engine;
mod hardware_engine;
mod jvm_engine;
mod mc_resolver;
mod mod_configs;
mod ui_engine;

use base64::Engine as _;
use serde::{Deserialize, Serialize};
use sha1::{Digest, Sha1};
use sha2::Sha256;
use std::collections::HashMap;
use std::env;
use std::fs::{self, File};
use std::io::{self, BufWriter, Read, Seek, SeekFrom, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

#[derive(Deserialize, Clone)]
struct DownloadItem {
    url: String,
    dest: String,
    #[serde(default)]
    sha1: Option<String>,
    #[serde(default)]
    size: Option<u64>,
    #[serde(default)]
    fallback_urls: Vec<String>,
}

#[derive(Serialize)]
struct ProgressEvent<'a> {
    #[serde(rename = "type")]
    ev_type: &'a str,
    completed: usize,
    total: usize,
    bytes: u64,
    speed_bps: u64,
    active_workers: usize,
    failed: usize,
}

#[derive(Serialize)]
struct ServerPingResult {
    address: String,
    online: bool,
    latency_ms: Option<u64>,
    players_online: Option<i64>,
    players_max: Option<i64>,
    favicon: String,
}

#[derive(Serialize)]
struct JarModInfo {
    filename: String,
    name: String,
    display_name: String,
    version: String,
    description: String,
    icon_data: String,
    enabled: bool,
    size_kb: f64,
}

fn hex_encode(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 0x0f) as usize] as char);
    }
    out
}

fn sha1_hex(path: &Path) -> io::Result<String> {
    let mut file = File::open(path)?;
    let mut hasher = Sha1::new();
    let mut buf = [0u8; 262144];
    loop {
        let n = file.read(&mut buf)?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    let digest = hasher.finalize();
    Ok(hex_encode(&digest))
}

fn is_cancelled(flag: &AtomicBool, cancel_file: &Option<PathBuf>) -> bool {
    if flag.load(Ordering::Relaxed) {
        return true;
    }
    if let Some(cf) = cancel_file {
        if cf.exists() {
            flag.store(true, Ordering::Relaxed);
            return true;
        }
    }
    false
}

fn download_one(
    agent: &ureq::Agent,
    item: &DownloadItem,
    bytes_counter: &AtomicU64,
    cancel_flag: &AtomicBool,
    io_buf: &mut [u8],
) -> Result<(), String> {
    if cancel_flag.load(Ordering::Relaxed) {
        return Err("cancelled".to_string());
    }
    let dest = Path::new(&item.dest);
    if dest.exists() {
        if let Some(expected) = item.sha1.as_ref().filter(|s| !s.is_empty()) {
            if let Ok(actual) = sha1_hex(dest) {
                if actual.eq_ignore_ascii_case(expected) {
                    if let Ok(md) = fs::metadata(dest) {
                        bytes_counter.fetch_add(md.len(), Ordering::Relaxed);
                    }
                    return Ok(());
                }
            }
        } else if let Some(sz) = item.size {
            if let Ok(md) = fs::metadata(dest) {
                if md.len() == sz && sz > 0 {
                    bytes_counter.fetch_add(sz, Ordering::Relaxed);
                    return Ok(());
                }
            }
        }
    }

    if let Some(parent) = dest.parent() {
        let _ = fs::create_dir_all(parent);
    }

    let part_path = PathBuf::from(format!("{}.part", item.dest));
    let mut last_err = String::new();
    let mut urls: Vec<&str> = Vec::with_capacity(1 + item.fallback_urls.len());
    urls.push(item.url.as_str());
    for fb in &item.fallback_urls {
        if !fb.is_empty() && !urls.contains(&fb.as_str()) {
            urls.push(fb.as_str());
        }
    }

    for (u_idx, target_url) in urls.iter().enumerate() {
      for attempt in 0..2 {
        if cancel_flag.load(Ordering::Relaxed) {
            let _ = fs::remove_file(&part_path);
            return Err("cancelled".to_string());
        }
        let expected_sha1 = item.sha1.as_deref().filter(|s| !s.is_empty());
        match agent.get(target_url).call() {
            Ok(resp) => {
                let mut reader = resp.into_reader();
                let raw_out = File::create(&part_path).map_err(|e| e.to_string())?;
                let mut out = BufWriter::with_capacity(524288, raw_out);
                let mut hasher = expected_sha1.map(|_| Sha1::new());
                let mut local_bytes: u64 = 0;
                let mut read_ok = true;
                loop {
                    if cancel_flag.load(Ordering::Relaxed) {
                        drop(out);
                        let _ = fs::remove_file(&part_path);
                        return Err("cancelled".to_string());
                    }
                    match reader.read(io_buf) {
                        Ok(0) => break,
                        Ok(n) => {
                            let chunk = &io_buf[..n];
                            out.write_all(chunk).map_err(|e| e.to_string())?;
                            if let Some(ref mut h) = hasher {
                                h.update(chunk);
                            }
                            local_bytes += n as u64;
                            if local_bytes >= 65536 {
                                bytes_counter.fetch_add(local_bytes, Ordering::Relaxed);
                                local_bytes = 0;
                            }
                        }
                        Err(e) => {
                            last_err = e.to_string();
                            read_ok = false;
                            break;
                        }
                    }
                }
                if local_bytes > 0 {
                    bytes_counter.fetch_add(local_bytes, Ordering::Relaxed);
                }
                if !read_ok {
                    drop(out);
                    let _ = fs::remove_file(&part_path);
                    continue;
                }
                out.flush().map_err(|e| e.to_string())?;
                drop(out);

                if let (Some(expected), Some(h)) = (expected_sha1, hasher) {
                    let actual = hex_encode(&h.finalize());
                    if !actual.eq_ignore_ascii_case(expected) {
                        let _ = fs::remove_file(&part_path);
                        last_err = format!("sha1 mismatch for {}", item.url);
                        continue;
                    }
                }

                fs::rename(&part_path, dest).map_err(|e| e.to_string())?;
                return Ok(());
            }
            Err(e) => {
                last_err = format!("{} ({})", e, target_url);
                if attempt == 0 && u_idx == 0 {
                    thread::sleep(Duration::from_millis(200));
                }
            }
        }
      }
    }

    let _ = fs::remove_file(&part_path);
    Err(last_err)
}

fn cmd_download_batch(args: &[String]) {
    let mut workers: usize = 8;
    let mut manifest_path = String::new();
    let mut cancel_file: Option<PathBuf> = None;

    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--workers" if i + 1 < args.len() => {
                workers = args[i + 1].parse::<usize>().unwrap_or(8).clamp(1, 32);
                i += 2;
            }
            "--manifest" if i + 1 < args.len() => {
                manifest_path = args[i + 1].clone();
                i += 2;
            }
            "--cancel-file" if i + 1 < args.len() => {
                cancel_file = Some(PathBuf::from(&args[i + 1]));
                i += 2;
            }
            _ => i += 1,
        }
    }

    let raw = match fs::read_to_string(&manifest_path) {
        Ok(s) => s,
        Err(e) => {
            eprintln!("Failed to read manifest: {}", e);
            std::process::exit(2);
        }
    };
    let items: Vec<DownloadItem> = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(e) => {
            eprintln!("Invalid manifest JSON: {}", e);
            std::process::exit(2);
        }
    };

    let total = items.len();
    if total == 0 {
        let ev = ProgressEvent {
            ev_type: "done",
            completed: 0,
            total: 0,
            bytes: 0,
            speed_bps: 0,
            active_workers: 0,
            failed: 0,
        };
        println!("{}", serde_json::to_string(&ev).unwrap_or_else(|_| "{}".to_string()));
        return;
    }

    let items = Arc::new(items);
    let next_idx = Arc::new(AtomicUsize::new(0));
    let completed = Arc::new(AtomicUsize::new(0));
    let failed = Arc::new(AtomicUsize::new(0));
    let bytes = Arc::new(AtomicU64::new(0));
    let cancel_flag = Arc::new(AtomicBool::new(false));
    let cancel_file = Arc::new(cancel_file);
    let active_workers = workers.min(total);

    let agent = Arc::new(
        ureq::AgentBuilder::new()
            .timeout_connect(Duration::from_secs(10))
            .timeout_read(Duration::from_secs(30))
            .max_idle_connections(active_workers * 2)
            .max_idle_connections_per_host(active_workers)
            .user_agent("AstrenClient-RustCore/1.0.0")
            .build(),
    );

    let started = Instant::now();
    let done_flag = Arc::new(AtomicBool::new(false));

    // Reporter thread emitting real-time JSON lines every 150ms
    let rep_done = Arc::clone(&done_flag);
    let rep_completed = Arc::clone(&completed);
    let rep_failed = Arc::clone(&failed);
    let rep_bytes = Arc::clone(&bytes);
    let rep_cancel = Arc::clone(&cancel_flag);
    let rep_cf = Arc::clone(&cancel_file);
    let reporter = thread::spawn(move || {
        while !rep_done.load(Ordering::Relaxed) {
            is_cancelled(&rep_cancel, &rep_cf);
            let elapsed = started.elapsed().as_secs_f64().max(0.05);
            let b = rep_bytes.load(Ordering::Relaxed);
            let ev = ProgressEvent {
                ev_type: "progress",
                completed: rep_completed.load(Ordering::Relaxed),
                total,
                bytes: b,
                speed_bps: (b as f64 / elapsed) as u64,
                active_workers,
                failed: rep_failed.load(Ordering::Relaxed),
            };
            if let Ok(line) = serde_json::to_string(&ev) {
                println!("{}", line);
                let _ = io::stdout().flush();
            }
            thread::sleep(Duration::from_millis(150));
        }
    });

    let mut handles = Vec::with_capacity(active_workers);
    for _ in 0..active_workers {
        let items = Arc::clone(&items);
        let next_idx = Arc::clone(&next_idx);
        let completed = Arc::clone(&completed);
        let failed = Arc::clone(&failed);
        let bytes = Arc::clone(&bytes);
        let cancel_flag = Arc::clone(&cancel_flag);
        let agent = Arc::clone(&agent);
        handles.push(thread::spawn(move || {
            let mut io_buf = vec![0u8; 524288];
            loop {
                if cancel_flag.load(Ordering::Relaxed) {
                    break;
                }
                let idx = next_idx.fetch_add(1, Ordering::Relaxed);
                if idx >= items.len() {
                    break;
                }
                match download_one(&agent, &items[idx], &bytes, &cancel_flag, &mut io_buf) {
                Ok(()) => {
                    completed.fetch_add(1, Ordering::Relaxed);
                }
                Err(e) if e == "cancelled" => break,
                Err(_) => {
                    failed.fetch_add(1, Ordering::Relaxed);
                }
            }
            }
        }));
    }

    for h in handles {
        let _ = h.join();
    }
    done_flag.store(true, Ordering::Relaxed);
    let _ = reporter.join();

    let elapsed = started.elapsed().as_secs_f64().max(0.05);
    let b = bytes.load(Ordering::Relaxed);
    let ev = ProgressEvent {
        ev_type: if cancel_flag.load(Ordering::Relaxed) { "cancelled" } else { "done" },
        completed: completed.load(Ordering::Relaxed),
        total,
        bytes: b,
        speed_bps: (b as f64 / elapsed) as u64,
        active_workers,
        failed: failed.load(Ordering::Relaxed),
    };
    println!("{}", serde_json::to_string(&ev).unwrap_or_else(|_| "{}".to_string()));
    let _ = io::stdout().flush();
}

fn pack_varint(mut val: i32) -> Vec<u8> {
    let mut out = Vec::new();
    loop {
        let mut b = (val & 0x7F) as u8;
        val = ((val as u32) >> 7) as i32;
        if val != 0 {
            b |= 0x80;
        }
        out.push(b);
        if val == 0 {
            break;
        }
    }
    out
}

fn read_varint(stream: &mut TcpStream) -> io::Result<i32> {
    let mut num_read = 0;
    let mut result = 0i32;
    let mut byte = [0u8; 1];
    loop {
        stream.read_exact(&mut byte)?;
        result |= ((byte[0] & 0x7F) as i32) << (7 * num_read);
        num_read += 1;
        if num_read > 5 {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "VarInt too big"));
        }
        if (byte[0] & 0x80) == 0 {
            return Ok(result);
        }
    }
}

fn parse_server_host_port(raw: &str) -> Option<(String, u16)> {
    let s = raw.trim();
    if s.is_empty() {
        return None;
    }
    let (host, port): (String, u16) = if s.starts_with('[') {
        let end = s.find(']')?;
        let h = s[1..end].trim().to_string();
        let rest = s[end + 1..].trim();
        let p = if rest.is_empty() {
            25565
        } else if let Some(ps) = rest.strip_prefix(':') {
            ps.parse::<u16>().ok()?
        } else {
            return None;
        };
        (h, p)
    } else if s.matches(':').count() == 1 {
        let (h, ps) = s.rsplit_once(':')?;
        (h.trim().to_string(), ps.parse::<u16>().ok()?)
    } else {
        (s.to_string(), 25565)
    };
    if host.is_empty() || port == 0 {
        return None;
    }
    Some((host, port))
}

fn is_safe_png_favicon(fav: &str) -> bool {
    if fav.len() > 65536 {
        return false;
    }
    let Some(b64) = fav.strip_prefix("data:image/png;base64,") else {
        return false;
    };
    !b64.is_empty()
        && b64
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'/' | b'=' | b'\r' | b'\n'))
}

fn ping_one_server(address: &str, timeout_ms: u64) -> ServerPingResult {
    let raw = address.trim().to_string();
    let (host, port) = match parse_server_host_port(&raw) {
        Some(hp) => hp,
        None => {
            return ServerPingResult {
                address: raw,
                online: false,
                latency_ms: None,
                players_online: None,
                players_max: None,
                favicon: String::new(),
            };
        }
    };
    let timeout = Duration::from_millis(timeout_ms);
    let t0 = Instant::now();
    let addr = match (host.as_str(), port).to_socket_addrs().ok().and_then(|mut it| it.next()) {
        Some(a) => a,
        None => {
            return ServerPingResult {
                address: raw,
                online: false,
                latency_ms: None,
                players_online: None,
                players_max: None,
                favicon: String::new(),
            };
        }
    };
    let mut stream = match TcpStream::connect_timeout(&addr, timeout) {
        Ok(s) => s,
        Err(_) => {
            return ServerPingResult {
                address: raw,
                online: false,
                latency_ms: None,
                players_online: None,
                players_max: None,
                favicon: String::new(),
            };
        }
    };
    let ms = t0.elapsed().as_millis().max(1) as u64;
    let mut res = ServerPingResult {
        address: raw,
        online: true,
        latency_ms: Some(ms),
        players_online: None,
        players_max: None,
        favicon: String::new(),
    };

    let _ = stream.set_read_timeout(Some(timeout.min(Duration::from_millis(1600))));
    let _ = stream.set_write_timeout(Some(timeout.min(Duration::from_millis(1600))));

    let mut hs = Vec::new();
    hs.push(0x00);
    hs.extend_from_slice(&pack_varint(767));
    hs.extend_from_slice(&pack_varint(host.len() as i32));
    hs.extend_from_slice(host.as_bytes());
    hs.extend_from_slice(&port.to_be_bytes());
    hs.push(0x01);

    let mut pkt = pack_varint(hs.len() as i32);
    pkt.extend_from_slice(&hs);
    pkt.extend_from_slice(&[0x01, 0x00]);

    if stream.write_all(&pkt).is_ok() {
        if read_varint(&mut stream).is_ok() {
            if let Ok(0) = read_varint(&mut stream) {
                if let Ok(json_len) = read_varint(&mut stream) {
                    if (2..=262144).contains(&json_len) {
                        let mut payload = vec![0u8; json_len as usize];
                        if stream.read_exact(&mut payload).is_ok() {
                            if let Ok(val) = serde_json::from_slice::<serde_json::Value>(&payload) {
                                if let Some(pl) = val.get("players") {
                                    res.players_online = pl.get("online").and_then(|v| v.as_i64());
                                    res.players_max = pl.get("max").and_then(|v| v.as_i64());
                                }
                                if let Some(fav) = val.get("favicon").and_then(|v| v.as_str()) {
                                    if is_safe_png_favicon(fav) {
                                        res.favicon = fav.replace(['\r', '\n'], "");
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    res
}

fn cmd_ping_servers(args: &[String]) {
    let mut timeout_ms: u64 = 2000;
    let mut addrs: Vec<String> = Vec::new();
    let mut i = 0;
    while i < args.len() {
        if args[i] == "--timeout-ms" && i + 1 < args.len() {
            timeout_ms = args[i + 1].parse::<u64>().unwrap_or(2000).clamp(300, 10000);
            i += 2;
        } else {
            addrs.push(args[i].clone());
            i += 1;
        }
    }
    let results = Arc::new(Mutex::new(HashMap::<String, ServerPingResult>::new()));
    let mut handles = Vec::new();
    for addr in addrs {
        let map = Arc::clone(&results);
        handles.push(thread::spawn(move || {
            let r = ping_one_server(&addr, timeout_ms);
            if let Ok(mut g) = map.lock() {
                g.insert(addr, r);
            }
        }));
    }
    for h in handles {
        let _ = h.join();
    }
    let final_map = results.lock().unwrap_or_else(|e| e.into_inner());
    println!("{}", serde_json::to_string(&*final_map).unwrap_or_else(|_| "{}".to_string()));
}

fn extract_toml_field(txt: &str, key: &str) -> Option<String> {
    for line in txt.lines() {
        let trimmed = line.trim();
        if let Some(rest) = trimmed.strip_prefix(key) {
            let rest = rest.trim_start();
            if let Some(after_eq) = rest.strip_prefix('=') {
                let val = after_eq.trim();
                if val.starts_with('"') && val.len() >= 2 {
                    if let Some(end) = val[1..].find('"') {
                        return Some(val[1..1 + end].trim().to_string());
                    }
                }
            }
        }
    }
    None
}

fn scan_one_jar(path: &Path) -> Option<JarModInfo> {
    let fname = path.file_name()?.to_string_lossy().to_string();
    let low = fname.to_lowercase();
    let (enabled, fallback) = if low.ends_with(".jar") {
        (true, fname[..fname.len() - 4].to_string())
    } else if low.ends_with(".jar.disabled") {
        (false, fname[..fname.len() - 13].to_string())
    } else {
        return None;
    };
    let size_kb = fs::metadata(path).map(|m| (m.len() as f64 / 1024.0 * 10.0).round() / 10.0).unwrap_or(0.0);
    let mut name = fallback.clone();
    let mut version = String::new();
    let mut description = String::new();
    let mut icon_data = String::new();
    let mut icon_candidates: Vec<String> = Vec::new();

    if let Ok(file) = File::open(path) {
        if let Ok(mut archive) = zip::ZipArchive::new(file) {
            if let Ok(mut f) = archive.by_name("fabric.mod.json") {
                let mut txt = String::new();
                if f.read_to_string(&mut txt).is_ok() {
                    if let Ok(v) = serde_json::from_str::<serde_json::Value>(&txt) {
                        if let Some(s) = v.get("name").and_then(|x| x.as_str()) {
                            if !s.trim().is_empty() {
                                name = s.trim().to_string();
                            }
                        }
                        if let Some(s) = v.get("version").and_then(|x| x.as_str()) {
                            version = s.trim().to_string();
                        }
                        if let Some(s) = v.get("description").and_then(|x| x.as_str()) {
                            description = s.trim().chars().take(140).collect();
                        }
                        if let Some(ic) = v.get("icon") {
                            if let Some(s) = ic.as_str() {
                                icon_candidates.push(s.trim().trim_start_matches('/').to_string());
                            } else if let Some(obj) = ic.as_object() {
                                for (_, val) in obj {
                                    if let Some(s) = val.as_str() {
                                        icon_candidates.push(s.trim().trim_start_matches('/').to_string());
                                    }
                                }
                            }
                        }
                    }
                }
            }
            if name == fallback {
                if let Ok(mut f) = archive.by_name("quilt.mod.json") {
                    let mut txt = String::new();
                    if f.read_to_string(&mut txt).is_ok() {
                        if let Ok(v) = serde_json::from_str::<serde_json::Value>(&txt) {
                            if let Some(ql) = v.get("quilt_loader") {
                                if let Some(s) = ql.get("version").and_then(|x| x.as_str()) {
                                    version = s.trim().to_string();
                                }
                                if let Some(md) = ql.get("metadata") {
                                    if let Some(s) = md.get("name").and_then(|x| x.as_str()) {
                                        if !s.trim().is_empty() {
                                            name = s.trim().to_string();
                                        }
                                    }
                                    if let Some(s) = md.get("icon").and_then(|x| x.as_str()) {
                                        icon_candidates.push(s.trim().trim_start_matches('/').to_string());
                                    }
                                }
                            }
                        }
                    }
                }
            }
            if name == fallback {
                for toml_name in ["META-INF/neoforge.mods.toml", "META-INF/mods.toml"] {
                    if let Ok(mut f) = archive.by_name(toml_name) {
                        let mut txt = String::new();
                        if f.read_to_string(&mut txt).is_ok() {
                            if let Some(s) = extract_toml_field(&txt, "displayName") {
                                if !s.is_empty() {
                                    name = s;
                                }
                            }
                            if let Some(s) = extract_toml_field(&txt, "version") {
                                if !s.contains("${") {
                                    version = s;
                                }
                            }
                            if let Some(s) = extract_toml_field(&txt, "logoFile") {
                                if !s.is_empty() {
                                    icon_candidates.push(s.trim_start_matches('/').to_string());
                                }
                            }
                        }
                        break;
                    }
                }
            }
            for extra in ["icon.png", "logo.png", "pack.png"] {
                icon_candidates.push(extra.to_string());
            }
            for cand in icon_candidates {
                if let Ok(mut f) = archive.by_name(&cand) {
                    let mut raw = Vec::new();
                    if f.read_to_end(&mut raw).is_ok() && (64..=131072).contains(&raw.len()) {
                        let mime = if cand.ends_with(".jpg") || cand.ends_with(".jpeg") {
                            "image/jpeg"
                        } else if cand.ends_with(".webp") {
                            "image/webp"
                        } else {
                            "image/png"
                        };
                        let b64 = base64::engine::general_purpose::STANDARD.encode(&raw);
                        icon_data = format!("data:{};base64,{}", mime, b64);
                        break;
                    }
                }
            }
        }
    }

    Some(JarModInfo {
        filename: fname,
        display_name: name.clone(),
        name,
        version,
        description,
        icon_data,
        enabled,
        size_kb,
    })
}

fn cmd_scan_mods(args: &[String]) {
    let dir = match args.first() {
        Some(d) => PathBuf::from(d),
        None => {
            println!("[]");
            return;
        }
    };
    let entries: Vec<PathBuf> = fs::read_dir(&dir)
        .map(|rd| rd.filter_map(|e| e.ok().map(|x| x.path())).filter(|p| p.is_file()).collect())
        .unwrap_or_default();

    let mut items: Vec<JarModInfo> = entries.iter().filter_map(|p| scan_one_jar(p)).collect();
    items.sort_by(|a, b| a.filename.to_lowercase().cmp(&b.filename.to_lowercase()));
    println!("{}", serde_json::to_string(&items).unwrap_or_else(|_| "[]".to_string()));
}


fn cmd_verify_files(args: &[String]) {
    let mut manifest_path = String::new();
    let mut workers: usize = 8;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--manifest" if i + 1 < args.len() => {
                manifest_path = args[i + 1].clone();
                i += 2;
            }
            "--workers" if i + 1 < args.len() => {
                workers = args[i + 1].parse::<usize>().unwrap_or(8).clamp(1, 32);
                i += 2;
            }
            _ => i += 1,
        }
    }
    let raw = match fs::read_to_string(&manifest_path) {
        Ok(s) => s,
        Err(_) => {
            println!("[]");
            return;
        }
    };
    let items: Vec<DownloadItem> = serde_json::from_str(&raw).unwrap_or_default();
    if items.is_empty() {
        println!("[]");
        return;
    }
    let total = items.len();
    let items = Arc::new(items);
    let next_idx = Arc::new(AtomicUsize::new(0));
    let missing_indices = Arc::new(Mutex::new(Vec::<usize>::new()));
    let n_threads = workers.min(total);
    let mut handles = Vec::with_capacity(n_threads);
    for _ in 0..n_threads {
        let items = Arc::clone(&items);
        let next_idx = Arc::clone(&next_idx);
        let missing = Arc::clone(&missing_indices);
        handles.push(thread::spawn(move || loop {
            let idx = next_idx.fetch_add(1, Ordering::Relaxed);
            if idx >= items.len() {
                break;
            }
            let it = &items[idx];
            let p = Path::new(&it.dest);
            let mut ok = false;
            if p.is_file() {
                if let Some(expected) = it.sha1.as_ref().filter(|s| !s.is_empty()) {
                    if let Ok(actual) = sha1_hex(p) {
                        ok = actual.eq_ignore_ascii_case(expected);
                    }
                } else if let Some(sz) = it.size.filter(|&s| s > 0) {
                    if let Ok(md) = fs::metadata(p) {
                        ok = md.len() == sz;
                    }
                } else {
                    ok = true;
                }
            }
            if !ok {
                missing.lock().unwrap_or_else(|e| e.into_inner()).push(idx);
            }
        }));
    }
    for h in handles {
        let _ = h.join();
    }
    let mut out = missing_indices.lock().unwrap_or_else(|e| e.into_inner()).clone();
    out.sort_unstable();
    println!("{}", serde_json::to_string(&out).unwrap_or_else(|_| "[]".to_string()));
}

fn cmd_fetch_url(args: &[String]) {
    let mut url = String::new();
    let mut timeout_ms: u64 = 12000;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--timeout-ms" if i + 1 < args.len() => {
                timeout_ms = args[i + 1].parse::<u64>().unwrap_or(12000).clamp(1000, 60000);
                i += 2;
            }
            _ => {
                if url.is_empty() && !args[i].starts_with('-') {
                    url = args[i].clone();
                }
                i += 1;
            }
        }
    }
    if url.is_empty() {
        std::process::exit(2);
    }
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_millis(6000.min(timeout_ms)))
        .timeout_read(Duration::from_millis(timeout_ms))
        .user_agent("AstrenClient/1.0.0 (Rust-Core)")
        .build();
    match agent.get(&url).call() {
        Ok(resp) => {
            let mut body = String::new();
            if resp.into_reader().read_to_string(&mut body).is_ok() {
                print!("{}", body);
                return;
            }
            std::process::exit(1);
        }
        Err(e) => {
            eprintln!("{}", e);
            std::process::exit(1);
        }
    }
}


fn hash_file_both(path: &Path) -> io::Result<(String, String, u64)> {
    let mut file = File::open(path)?;
    let mut h1 = Sha1::new();
    let mut h2 = Sha256::new();
    let mut buf = [0u8; 131072];
    let mut total: u64 = 0;
    loop {
        let n = file.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h1.update(&buf[..n]);
        h2.update(&buf[..n]);
        total += n as u64;
    }
    let sha1: String = hex_encode(&h1.finalize());
    let sha256: String = hex_encode(&h2.finalize());
    Ok((sha1, sha256, total))
}

fn cmd_hash_file(args: &[String]) {
    let path = match args.first() {
        Some(p) => PathBuf::from(p),
        None => std::process::exit(2),
    };
    match hash_file_both(&path) {
        Ok((sha1, sha256, total)) => {
            println!(r#"{{"sha1":"{}","sha256":"{}","size":{}}}"#, sha1, sha256, total);
        }
        Err(e) => {
            eprintln!("{}", e);
            std::process::exit(1);
        }
    }
}

#[derive(Serialize)]
struct PackEntry {
    name: String,
    filename: String,
    is_dir: bool,
    size_kb: f64,
    mtime: u64,
}

fn cmd_scan_packs(args: &[String]) {
    let dir = match args.first() {
        Some(d) => PathBuf::from(d),
        None => {
            println!("[]");
            return;
        }
    };
    let mut out: Vec<PackEntry> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for ent in rd.flatten() {
            let p = ent.path();
            let fname = match p.file_name().and_then(|s| s.to_str()) {
                Some(s) => s.to_string(),
                None => continue,
            };
            if fname.starts_with('.') {
                continue;
            }
            let md = match ent.metadata() {
                Ok(m) => m,
                Err(_) => continue,
            };
            let is_dir = md.is_dir();
            let low = fname.to_lowercase();
            if !is_dir && !low.ends_with(".zip") {
                continue;
            }
            let size_kb = if is_dir { 0.0 } else { (md.len() as f64 / 1024.0 * 10.0).round() / 10.0 };
            let mtime = md
                .modified()
                .ok()
                .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
                .map(|d| d.as_secs())
                .unwrap_or(0);
            let name = if low.ends_with(".zip") {
                fname[..fname.len() - 4].to_string()
            } else {
                fname.clone()
            };
            out.push(PackEntry {
                name,
                filename: fname,
                is_dir,
                size_kb,
                mtime,
            });
        }
    }
    out.sort_by(|a, b| a.name.to_lowercase().cmp(&b.name.to_lowercase()));
    println!("{}", serde_json::to_string(&out).unwrap_or_else(|_| "[]".to_string()));
}

fn add_dir_to_zip(
    zipw: &mut zip::ZipWriter<File>,
    base: &Path,
    cur: &Path,
    prefix: &str,
    count: &mut usize,
) -> io::Result<()> {
    let opts = zip::write::SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
    for ent in fs::read_dir(cur)?.flatten() {
        let p = ent.path();
        let rel_raw = match p.strip_prefix(base) {
            Ok(r) => r.to_string_lossy().replace('\\', "/"),
            Err(_) => continue,
        };
        let rel = if prefix.is_empty() {
            rel_raw
        } else {
            format!("{}/{}", prefix.trim_end_matches('/'), rel_raw)
        };
        if p.is_dir() {
            add_dir_to_zip(zipw, base, &p, prefix, count)?;
        } else if p.is_file() {
            zipw.start_file(&rel, opts).map_err(|e| io::Error::new(io::ErrorKind::Other, e))?;
            let mut f = File::open(&p)?;
            io::copy(&mut f, zipw)?;
            *count += 1;
        }
    }
    Ok(())
}

fn cmd_archive_dir(args: &[String]) {
    let mut positional: Vec<String> = Vec::new();
    let mut prefix = String::new();
    let mut i = 0;
    while i < args.len() {
        if args[i] == "--prefix" && i + 1 < args.len() {
            prefix = args[i + 1].clone();
            i += 2;
        } else {
            positional.push(args[i].clone());
            i += 1;
        }
    }
    if positional.len() < 2 {
        std::process::exit(2);
    }
    let src = PathBuf::from(&positional[0]);
    let dst = PathBuf::from(&positional[1]);
    if let Some(parent) = dst.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let tmp_dst = dst.with_extension("zip.part");
    let out_file = match File::create(&tmp_dst) {
        Ok(f) => f,
        Err(e) => {
            eprintln!("{}", e);
            std::process::exit(1);
        }
    };
    let mut zipw = zip::ZipWriter::new(out_file);
    let mut count: usize = 0;
    if let Err(e) = add_dir_to_zip(&mut zipw, &src, &src, &prefix, &mut count) {
        let _ = fs::remove_file(&tmp_dst);
        eprintln!("{}", e);
        std::process::exit(1);
    }
    if let Err(e) = zipw.finish() {
        let _ = fs::remove_file(&tmp_dst);
        eprintln!("{}", e);
        std::process::exit(1);
    }
    if let Err(e) = fs::rename(&tmp_dst, &dst) {
        let _ = fs::remove_file(&tmp_dst);
        eprintln!("{}", e);
        std::process::exit(1);
    }
    let sz = fs::metadata(&dst).map(|m| m.len()).unwrap_or(0);
    println!(r#"{{"files":{},"bytes":{}}}"#, count, sz);
}

#[derive(Serialize)]
struct HashBatchEntry {
    path: String,
    sha1: String,
    sha256: String,
    size: u64,
    ok: bool,
}

fn cmd_hash_batch(args: &[String]) {
    let mut workers: usize = 8;
    let mut manifest_path = String::new();
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--workers" if i + 1 < args.len() => {
                workers = args[i + 1].parse().unwrap_or(8).clamp(1, 32);
                i += 2;
            }
            "--manifest" if i + 1 < args.len() => {
                manifest_path = args[i + 1].clone();
                i += 2;
            }
            _ => i += 1,
        }
    }
    let raw = match fs::read_to_string(&manifest_path) {
        Ok(s) => s,
        Err(e) => {
            eprintln!("{}", e);
            std::process::exit(1);
        }
    };
    let paths: Vec<String> = serde_json::from_str(&raw).unwrap_or_default();
    if paths.is_empty() {
        println!("[]");
        return;
    }
    let paths_arc = Arc::new(paths);
    let next_idx = Arc::new(AtomicUsize::new(0));
    let results: Arc<Mutex<Vec<(usize, HashBatchEntry)>>> = Arc::new(Mutex::new(Vec::new()));
    let n_workers = workers.min(paths_arc.len());
    let mut handles = Vec::new();
    for _ in 0..n_workers {
        let p_ref = Arc::clone(&paths_arc);
        let idx_ref = Arc::clone(&next_idx);
        let res_ref = Arc::clone(&results);
        handles.push(thread::spawn(move || loop {
            let idx = idx_ref.fetch_add(1, Ordering::Relaxed);
            if idx >= p_ref.len() {
                break;
            }
            let p_str = &p_ref[idx];
            let entry = match hash_file_both(Path::new(p_str)) {
                Ok((sha1, sha256, size)) => HashBatchEntry {
                    path: p_str.clone(),
                    sha1,
                    sha256,
                    size,
                    ok: true,
                },
                Err(_) => HashBatchEntry {
                    path: p_str.clone(),
                    sha1: String::new(),
                    sha256: String::new(),
                    size: 0,
                    ok: false,
                },
            };
            if let Ok(mut guard) = res_ref.lock() {
                guard.push((idx, entry));
            }
        }));
    }
    for h in handles {
        let _ = h.join();
    }
    let mut locked = results.lock().unwrap_or_else(|e| e.into_inner());
    locked.sort_by_key(|(idx, _)| *idx);
    let ordered: Vec<&HashBatchEntry> = locked.iter().map(|(_, e)| e).collect();
    println!("{}", serde_json::to_string(&ordered).unwrap_or_else(|_| "[]".to_string()));
}

fn is_zip_symlink(unix_mode: Option<u32>) -> bool {
    match unix_mode {
        Some(m) => (m & 0o170000) == 0o120000,
        None => false,
    }
}

fn validate_safe_rel_path(name: &str) -> Result<PathBuf, String> {
    let norm = name.replace('\\', "/");
    if norm.is_empty() || norm.starts_with('/') {
        return Err(format!("Unsafe archive entry path: {}", name));
    }
    let mut out = PathBuf::new();
    for (idx, part) in norm.split('/').enumerate() {
        if part.is_empty() || part == "." {
            continue;
        }
        if part == ".." || (idx == 0 && part.contains(':')) {
            return Err(format!("Unsafe archive entry path: {}", name));
        }
        out.push(part);
    }
    if out.as_os_str().is_empty() {
        return Err(format!("Empty archive entry path: {}", name));
    }
    Ok(out)
}

fn cmd_safe_extract_zip(args: &[String]) {
    if args.len() < 2 {
        std::process::exit(2);
    }
    let zip_path = PathBuf::from(&args[0]);
    let dest_dir = PathBuf::from(&args[1]);
    if let Err(e) = fs::create_dir_all(&dest_dir) {
        eprintln!("{}", e);
        std::process::exit(1);
    }
    let root = match dest_dir.canonicalize() {
        Ok(r) => r,
        Err(e) => {
            eprintln!("{}", e);
            std::process::exit(1);
        }
    };
    let file = match File::open(&zip_path) {
        Ok(f) => f,
        Err(e) => {
            eprintln!("{}", e);
            std::process::exit(1);
        }
    };
    let mut archive = match zip::ZipArchive::new(file) {
        Ok(a) => a,
        Err(e) => {
            eprintln!("{}", e);
            std::process::exit(1);
        }
    };

    // Pass 1: validate every entry before extracting anything
    for i in 0..archive.len() {
        let entry = match archive.by_index(i) {
            Ok(e) => e,
            Err(e) => {
                eprintln!("{}", e);
                std::process::exit(1);
            }
        };
        if is_zip_symlink(entry.unix_mode()) {
            eprintln!("Archive contains unsupported symbolic link: {}", entry.name());
            std::process::exit(1);
        }
        if entry.is_dir() && entry.name().trim_matches('/').is_empty() {
            continue;
        }
        if let Err(msg) = validate_safe_rel_path(entry.name()) {
            eprintln!("{}", msg);
            std::process::exit(1);
        }
    }

    // Pass 2: extract validated entries
    let mut extracted: usize = 0;
    for i in 0..archive.len() {
        let mut entry = match archive.by_index(i) {
            Ok(e) => e,
            Err(e) => {
                eprintln!("{}", e);
                std::process::exit(1);
            }
        };
        let norm = entry.name().replace('\\', "/");
        if entry.is_dir() || norm.ends_with('/') {
            if let Ok(rel) = validate_safe_rel_path(&norm) {
                let _ = fs::create_dir_all(root.join(rel));
            }
            continue;
        }
        let rel = match validate_safe_rel_path(&norm) {
            Ok(r) => r,
            Err(e) => {
                eprintln!("{}", e);
                std::process::exit(1);
            }
        };
        let target = root.join(rel);
        if let Some(parent) = target.parent() {
            if let Err(e) = fs::create_dir_all(parent) {
                eprintln!("{}", e);
                std::process::exit(1);
            }
        }
        let mut out_f = match File::create(&target) {
            Ok(f) => f,
            Err(e) => {
                eprintln!("{}", e);
                std::process::exit(1);
            }
        };
        if let Err(e) = io::copy(&mut entry, &mut out_f) {
            eprintln!("{}", e);
            std::process::exit(1);
        }
        extracted += 1;
    }
    println!(r#"{{"extracted":{}}}"#, extracted);
}

#[derive(Deserialize)]
struct NativeJarSpec {
    jar: String,
    #[serde(default)]
    excludes: Vec<String>,
}

fn cmd_extract_natives(args: &[String]) {
    let mut manifest_path = String::new();
    let mut dest_dir = String::new();
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--manifest" if i + 1 < args.len() => {
                manifest_path = args[i + 1].clone();
                i += 2;
            }
            "--dest" if i + 1 < args.len() => {
                dest_dir = args[i + 1].clone();
                i += 2;
            }
            _ => i += 1,
        }
    }
    if manifest_path.is_empty() || dest_dir.is_empty() {
        std::process::exit(2);
    }
    let raw = match fs::read_to_string(&manifest_path) {
        Ok(s) => s,
        Err(e) => {
            eprintln!("{}", e);
            std::process::exit(1);
        }
    };
    let specs: Vec<NativeJarSpec> = serde_json::from_str(&raw).unwrap_or_default();
    let dest = PathBuf::from(&dest_dir);
    let _ = fs::create_dir_all(&dest);
    let root = match dest.canonicalize() {
        Ok(r) => r,
        Err(e) => {
            eprintln!("{}", e);
            std::process::exit(1);
        }
    };
    let mut extracted: usize = 0;
    let mut skipped: usize = 0;

    for spec in specs {
        let jar_path = PathBuf::from(&spec.jar);
        let file = match File::open(&jar_path) {
            Ok(f) => f,
            Err(_) => continue,
        };
        let mut archive = match zip::ZipArchive::new(file) {
            Ok(a) => a,
            Err(_) => continue,
        };
        for idx in 0..archive.len() {
            let mut entry = match archive.by_index(idx) {
                Ok(e) => e,
                Err(_) => continue,
            };
            let member = entry.name().replace('\\', "/");
            if entry.is_dir() || member.ends_with('/') || member.starts_with("META-INF/") {
                continue;
            }
            if is_zip_symlink(entry.unix_mode()) {
                continue;
            }
            if spec.excludes.iter().any(|ex| member.starts_with(ex)) {
                continue;
            }
            let rel = match validate_safe_rel_path(&member) {
                Ok(r) => r,
                Err(_) => continue,
            };
            let target = root.join(rel);
            if let Ok(md) = fs::metadata(&target) {
                if md.is_file() && md.len() > 0 {
                    skipped += 1;
                    continue;
                }
            }
            if let Some(parent) = target.parent() {
                let _ = fs::create_dir_all(parent);
            }
            let tmp_target = target.with_extension("nat.part");
            if let Ok(mut out_f) = File::create(&tmp_target) {
                if io::copy(&mut entry, &mut out_f).is_ok() {
                    if fs::rename(&tmp_target, &target).is_ok() {
                        extracted += 1;
                        continue;
                    }
                }
                let _ = fs::remove_file(&tmp_target);
            }
        }
    }
    println!(r#"{{"extracted":{},"skipped":{}}}"#, extracted, skipped);
}

fn dir_size_and_files(path: &Path) -> (u64, u64) {
    let mut bytes: u64 = 0;
    let mut files: u64 = 0;
    let mut stack: Vec<PathBuf> = vec![path.to_path_buf()];
    while let Some(cur) = stack.pop() {
        if let Ok(rd) = fs::read_dir(&cur) {
            for ent in rd.flatten() {
                if let Ok(ft) = ent.file_type() {
                    if ft.is_symlink() {
                        continue;
                    }
                    if ft.is_dir() {
                        stack.push(ent.path());
                    } else if ft.is_file() {
                        files += 1;
                        if let Ok(md) = ent.metadata() {
                            bytes += md.len();
                        }
                    }
                }
            }
        }
    }
    (bytes, files)
}

#[derive(Serialize)]
struct WorldEntry {
    name: String,
    size_mb: f64,
    size_bytes: u64,
    mtime: u64,
    has_level_dat: bool,
    icon_uri: String,
}

fn cmd_scan_worlds(args: &[String]) {
    let dir = match args.first() {
        Some(d) => PathBuf::from(d),
        None => {
            println!("[]");
            return;
        }
    };
    let mut subdirs: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for ent in rd.flatten() {
            if let Ok(ft) = ent.file_type() {
                if ft.is_dir() {
                    subdirs.push(ent.path());
                }
            }
        }
    }
    if subdirs.is_empty() {
        println!("[]");
        return;
    }
    let dirs_arc = Arc::new(subdirs);
    let next_idx = Arc::new(AtomicUsize::new(0));
    let out_arc: Arc<Mutex<Vec<WorldEntry>>> = Arc::new(Mutex::new(Vec::new()));
    let n_workers = 8.min(dirs_arc.len());
    let mut handles = Vec::new();
    for _ in 0..n_workers {
        let d_ref = Arc::clone(&dirs_arc);
        let idx_ref = Arc::clone(&next_idx);
        let o_ref = Arc::clone(&out_arc);
        handles.push(thread::spawn(move || loop {
            let idx = idx_ref.fetch_add(1, Ordering::Relaxed);
            if idx >= d_ref.len() {
                break;
            }
            let entry = &d_ref[idx];
            let name = match entry.file_name().and_then(|s| s.to_str()) {
                Some(s) => s.to_string(),
                None => continue,
            };
            let (total_bytes, _) = dir_size_and_files(entry);
            let mtime = fs::metadata(entry)
                .ok()
                .and_then(|m| m.modified().ok())
                .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
                .map(|d| d.as_secs())
                .unwrap_or(0);
            let has_level_dat = entry.join("level.dat").is_file();
            let icon_path = entry.join("icon.png");
            let icon_uri = if icon_path.is_file() {
                fs::read(&icon_path)
                    .ok()
                    .filter(|b| b.len() <= 262144)
                    .map(|b| format!("data:image/png;base64,{}", base64::engine::general_purpose::STANDARD.encode(b)))
                    .unwrap_or_default()
            } else {
                String::new()
            };
            let size_mb = (total_bytes as f64 / (1024.0 * 1024.0) * 100.0).round() / 100.0;
            if let Ok(mut guard) = o_ref.lock() {
                guard.push(WorldEntry {
                    name,
                    size_mb,
                    size_bytes: total_bytes,
                    mtime,
                    has_level_dat,
                    icon_uri,
                });
            }
        }));
    }
    for h in handles {
        let _ = h.join();
    }
    let mut worlds = out_arc.lock().unwrap_or_else(|e| e.into_inner());
    worlds.sort_by(|a, b| b.mtime.cmp(&a.mtime));
    println!("{}", serde_json::to_string(&*worlds).unwrap_or_else(|_| "[]".to_string()));
}

fn cmd_dir_stats(args: &[String]) {
    let dir = match args.first() {
        Some(d) => PathBuf::from(d),
        None => std::process::exit(2),
    };
    let (bytes, files) = dir_size_and_files(&dir);
    let mods_count = fs::read_dir(dir.join("mods"))
        .map(|rd| {
            rd.flatten()
                .filter(|e| {
                    e.file_name()
                        .to_str()
                        .map(|n| n.ends_with(".jar") || n.ends_with(".jar.disabled"))
                        .unwrap_or(false)
                })
                .count()
        })
        .unwrap_or(0);
    let worlds_count = fs::read_dir(dir.join("saves"))
        .map(|rd| rd.flatten().filter(|e| e.file_type().map(|t| t.is_dir()).unwrap_or(false)).count())
        .unwrap_or(0);
    println!(
        r#"{{"bytes":{},"files":{},"mods_count":{},"worlds_count":{}}}"#,
        bytes, files, mods_count, worlds_count
    );
}

#[derive(Serialize)]
struct CrashDiagnosis {
    exit_code: i32,
    title: &'static str,
    advice: &'static str,
    action_id: &'static str,
    action_label: &'static str,
}

fn cmd_analyze_crash(args: &[String]) {
    let mut exit_code: i32 = 1;
    let mut log_path: Option<PathBuf> = None;
    let mut use_stdin = false;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--exit-code" if i + 1 < args.len() => {
                exit_code = args[i + 1].parse().unwrap_or(1);
                i += 2;
            }
            "--stdin" => {
                use_stdin = true;
                i += 1;
            }
            other => {
                log_path = Some(PathBuf::from(other));
                i += 1;
            }
        }
    }
    if exit_code == 0 {
        println!("null");
        return;
    }
    let text = if use_stdin {
        let mut s = String::new();
        let _ = io::stdin().read_to_string(&mut s);
        s
    } else if let Some(p) = log_path {
        let mut f = match File::open(&p) {
            Ok(f) => f,
            Err(_) => {
                println!("null");
                return;
            }
        };
        let len = f.metadata().map(|m| m.len()).unwrap_or(0);
        if len > 262144 {
            let _ = f.seek(SeekFrom::Start(len - 262144));
        }
        let mut buf = Vec::new();
        let _ = f.read_to_end(&mut buf);
        String::from_utf8_lossy(&buf).into_owned()
    } else {
        String::new()
    };
    let low = text.to_lowercase();
    let rules: &[(&[&str], &str, &str, &str, &str)] = &[
        (
            &["vk_error_initialization_failed", "failed to enumerate surface present modes", "vulkangpusurface", "vk_khr_wayland_surface"],
            "Vulkan Wayland Surface Error (NVIDIA Legacy Driver)",
            "NVIDIA 470.xx / legacy drivers fail to enumerate Vulkan present modes under Wayland. Switch Linux Display Backend to X11 (XWayland) to fix immediately.",
            "fix_vulkan_x11",
            "Apply X11 / XWayland Fix Now",
        ),
        (
            &["outofmemoryerror", "java heap space", "gc overhead limit exceeded"],
            "Out of Memory (RAM Exhausted)",
            "Minecraft ran out of allocated heap memory. Increase RAM in Java Engine or click Auto-Tune Optimal RAM.",
            "auto_ram",
            "Auto-Tune Optimal RAM",
        ),
        (
            &["unsupportedclassversionerror", "class file version "],
            "Java Version Mismatch",
            "This Minecraft version or mod requires a newer Java runtime (usually Java 21 for MC 1.20.5+ or Java 17 for MC 1.18–1.20.4). Switch Java Mode to Auto.",
            "java_auto",
            "Switch Java to Auto",
        ),
        (
            &["glfw error", "opengl", "pixel format not accelerated", "glxbadfbconfig", "failed to create window"],
            "Graphics / OpenGL Driver Error",
            "GPU driver or OpenGL context failed. On Linux, try toggling Discrete GPU Offload in Boost & Mods or updating Mesa/NVIDIA drivers.",
            "open_boost",
            "Open Boost & GPU Settings",
        ),
        (
            &["duplicate mod", "is already registered", "found duplicate mods"],
            "Duplicate Mod Installed",
            "Two versions of the same mod are installed in your mods/ folder. Clean duplicate mod JARs to fix this immediately.",
            "clean_dupes",
            "Clean Duplicate Mods",
        ),
        (
            &["incompatible mods found", "modresolutionexception", "missing or unsupported mandatory dependencies"],
            "Mod Dependency / Version Conflict",
            "One or more .jar mods in this profile are incompatible with your Minecraft version or missing a library mod. Toggle suspect mods off in Boost & Mods.",
            "open_boost",
            "Open Installed Mods Manager",
        ),
        (
            &["mixinapplyerror", "mixintransformererror"],
            "Mod Mixin Conflict",
            "Two mods tried to patch the same Minecraft class. Disable the conflicting mod in Installed Mods Manager.",
            "open_boost",
            "Open Installed Mods Manager",
        ),
        (
            &["unrecognized vm option", "could not create the java virtual machine"],
            "Invalid JVM Argument",
            "A custom JVM flag is unsupported by the selected Java version. Switch JVM Preset to 'Astren Ultra FPS'.",
            "reset_jvm",
            "Reset JVM to Astren Ultra",
        ),
        (
            &["invalid session", "session id is invalid", "failed to verify username", "authentication servers are down"],
            "Expired or Invalid Minecraft Session",
            "Your Microsoft authentication token expired or was rejected by the server. Open Accounts and refresh your Microsoft session (or switch to an offline account for cracked servers).",
            "open_accounts",
            "Open Accounts & Refresh",
        ),
        (
            &["noclassdeffounderror", "classnotfoundexception", "could not find required mod"],
            "Missing Required Library Mod",
            "A mod is missing a required dependency (such as Fabric API, Cloth Config, or Architectury). Check your installed mods in Boost & Mods.",
            "open_boost",
            "Open Installed Mods Manager",
        ),
        (
            &["unsatisfiedlinkerror", "failed to locate library"],
            "Corrupted or Missing Native Library (LWJGL)",
            "A required native graphics or audio library failed to load. Re-launch or repair the version from the Versions tab to re-extract natives cleanly.",
            "open_console",
            "Inspect Live Console",
        ),
        (
            &["exception_access_violation", "sigsegv", "a fatal error has been detected by the java runtime environment"],
            "Native JVM / GPU Driver Crash",
            "Minecraft crashed inside native GPU driver or shader code. Update graphics drivers, test without shaders, or toggle Discrete GPU / X11 backend in Boost & Mods.",
            "open_boost",
            "Open Boost & GPU Settings",
        ),
    ];

    for (patterns, title, advice, action_id, action_label) in rules {
        if patterns.iter().any(|pat| low.contains(pat)) {
            let diag = CrashDiagnosis {
                exit_code,
                title,
                advice,
                action_id,
                action_label,
            };
            println!("{}", serde_json::to_string(&diag).unwrap_or_else(|_| "{}".to_string()));
            return;
        }
    }
    let fallback = serde_json::json!({
        "exit_code": exit_code,
        "title": format!("Minecraft Exited Unexpectedly (Code {})", exit_code),
        "advice": "Check the Live Console tab for the full stack trace, or try running Auto-Detect Best Performance in Boost & Mods.",
        "action_id": "open_console",
        "action_label": "Inspect Live Console"
    });
    println!("{}", fallback);
}


fn dir_size_recursive(path: &Path) -> u64 {
    let mut total: u64 = 0;
    if let Ok(entries) = fs::read_dir(path) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_dir() {
                total = total.saturating_add(dir_size_recursive(&p));
            } else if let Ok(m) = entry.metadata() {
                total = total.saturating_add(m.len());
            }
        }
    }
    total
}

fn cmd_clean_cache(args: &[String]) {
    let cache_dir = match args.first() {
        Some(p) => PathBuf::from(p),
        None => {
            eprintln!("clean-cache requires <cache_dir>");
            std::process::exit(1);
        }
    };
    let mut keep: Vec<String> = Vec::new();
    let mut i = 1;
    while i < args.len() {
        if args[i] == "--keep" && i + 1 < args.len() {
            keep.extend(args[i + 1].split(',').map(|s| s.trim().to_string()).filter(|s| !s.is_empty()));
            i += 2;
        } else {
            i += 1;
        }
    }
    let mut removed: usize = 0;
    let mut freed_bytes: u64 = 0;
    if cache_dir.is_dir() {
        if let Ok(entries) = fs::read_dir(&cache_dir) {
            for entry in entries.flatten() {
                let p = entry.path();
                let name = entry.file_name().to_string_lossy().to_string();
                if keep.iter().any(|k| k == &name) {
                    continue;
                }
                if p.is_dir() {
                    let sz = dir_size_recursive(&p);
                    if fs::remove_dir_all(&p).is_ok() {
                        freed_bytes = freed_bytes.saturating_add(sz);
                        removed += 1;
                    }
                } else if p.is_file() {
                    let sz = entry.metadata().map(|m| m.len()).unwrap_or(0);
                    if fs::remove_file(&p).is_ok() {
                        freed_bytes = freed_bytes.saturating_add(sz);
                        removed += 1;
                    }
                }
            }
        }
    }
    let freed_mb = ((freed_bytes as f64) / (1024.0 * 1024.0) * 100.0).round() / 100.0;
    let out = serde_json::json!({
        "removed": removed,
        "removed_files": removed,
        "freed_bytes": freed_bytes,
        "freed_mb": freed_mb
    });
    println!("{}", out);
}

fn read_png_dimensions(path: &Path) -> (u32, u32) {
    let mut f = match File::open(path) {
        Ok(f) => f,
        Err(_) => return (0, 0),
    };
    let mut hdr = [0u8; 24];
    if f.read_exact(&mut hdr).is_err() {
        return (0, 0);
    }
    if &hdr[0..8] == b"\x89PNG\r\n\x1a\n" && &hdr[12..16] == b"IHDR" {
        let w = u32::from_be_bytes([hdr[16], hdr[17], hdr[18], hdr[19]]);
        let h = u32::from_be_bytes([hdr[20], hdr[21], hdr[22], hdr[23]]);
        return (w, h);
    }
    (0, 0)
}

#[derive(Serialize)]
struct ScreenshotInfo {
    filename: String,
    size_bytes: u64,
    size_kb: f64,
    mtime: u64,
    width: u32,
    height: u32,
}

fn cmd_scan_screenshots(args: &[String]) {
    let shots_dir = match args.first() {
        Some(p) => PathBuf::from(p),
        None => {
            eprintln!("scan-screenshots requires <screenshots_dir>");
            std::process::exit(1);
        }
    };
    let limit: usize = args.get(1).and_then(|s| s.parse().ok()).unwrap_or(24).max(1);
    let mut items: Vec<ScreenshotInfo> = Vec::new();
    if shots_dir.is_dir() {
        if let Ok(entries) = fs::read_dir(&shots_dir) {
            for entry in entries.flatten() {
                let p = entry.path();
                if !p.is_file() {
                    continue;
                }
                let ext = p.extension().and_then(|e| e.to_str()).unwrap_or("").to_ascii_lowercase();
                if ext != "png" && ext != "jpg" && ext != "jpeg" {
                    continue;
                }
                let meta = match entry.metadata() {
                    Ok(m) => m,
                    Err(_) => continue,
                };
                let size_bytes = meta.len();
                if size_bytes > 4 * 1024 * 1024 {
                    continue;
                }
                let mtime = meta
                    .modified()
                    .ok()
                    .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
                    .map(|d| d.as_secs())
                    .unwrap_or(0);
                let (w, h) = if ext == "png" { read_png_dimensions(&p) } else { (0, 0) };
                let size_kb = ((size_bytes as f64 / 1024.0) * 10.0).round() / 10.0;
                items.push(ScreenshotInfo {
                    filename: entry.file_name().to_string_lossy().to_string(),
                    size_bytes,
                    size_kb: if size_kb < 1.0 { 1.0 } else { size_kb },
                    mtime,
                    width: w,
                    height: h,
                });
            }
        }
    }
    items.sort_by(|a, b| b.mtime.cmp(&a.mtime));
    items.truncate(limit);
    println!("{}", serde_json::to_string(&items).unwrap_or_else(|_| "[]".to_string()));
}

fn cmd_tune_options(args: &[String]) {
    if args.len() < 2 {
        eprintln!("tune-options requires <options_path> <kv_json>");
        std::process::exit(1);
    }
    let options_path = PathBuf::from(&args[0]);
    let kv: HashMap<String, String> = match serde_json::from_str(&args[1]) {
        Ok(m) => m,
        Err(e) => {
            eprintln!("Invalid kv_json: {}", e);
            std::process::exit(1);
        }
    };
    if let Some(parent) = options_path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    if !options_path.exists() {
        let mut keys: Vec<&String> = kv.keys().collect();
        keys.sort();
        let content = keys.iter().map(|k| format!("{}:{}", k, kv[*k])).collect::<Vec<_>>().join("\n") + "\n";
        if let Err(e) = fs::write(&options_path, content.as_bytes()) {
            let out = serde_json::json!({
                "updated": false,
                "created": false,
                "error": format!("write_failed: {}", e),
                "path": options_path.to_string_lossy()
            });
            println!("{}", out);
            return;
        }
        let out = serde_json::json!({
            "updated": true,
            "created": true,
            "keys": kv.len(),
            "path": options_path.to_string_lossy()
        });
        println!("{}", out);
        return;
    }

    let orig_bak = options_path.with_file_name("options.txt.orig.bak");
    let latest_bak = options_path.with_file_name("options.txt.bak");
    if !orig_bak.exists() {
        let _ = fs::copy(&options_path, &orig_bak);
    }
    let _ = fs::copy(&options_path, &latest_bak);

    let raw = match fs::read_to_string(&options_path) {
        Ok(s) => s,
        Err(e) => {
            let out = serde_json::json!({
                "updated": false,
                "created": false,
                "error": format!("read_failed: {}", e),
                "path": options_path.to_string_lossy()
            });
            println!("{}", out);
            return;
        }
    };
    let mut seen = std::collections::HashSet::new();
    let mut out_lines: Vec<String> = Vec::new();
    let mut changed = false;

    for line in raw.lines() {
        if let Some((k, v)) = line.split_once(':') {
            if let Some(new_val) = kv.get(k) {
                seen.insert(k.to_string());
                if v.trim() != new_val {
                    out_lines.push(format!("{}:{}", k, new_val));
                    changed = true;
                } else {
                    out_lines.push(line.to_string());
                }
                continue;
            }
        }
        out_lines.push(line.to_string());
    }
    let mut missing: Vec<&String> = kv.keys().filter(|k| !seen.contains(*k)).collect();
    missing.sort();
    for k in missing {
        out_lines.push(format!("{}:{}", k, kv[k]));
        changed = true;
    }

    if changed {
        let tmp_path = options_path.with_file_name(".tmp-options.txt");
        let body = out_lines.join("\n") + "\n";
        let write_ok = fs::write(&tmp_path, body.as_bytes())
            .and_then(|_| fs::rename(&tmp_path, &options_path))
            .or_else(|_| fs::write(&options_path, body.as_bytes()));
        if let Err(e) = write_ok {
            let _ = fs::remove_file(&tmp_path);
            let out = serde_json::json!({
                "updated": false,
                "created": false,
                "error": format!("write_failed: {}", e),
                "path": options_path.to_string_lossy()
            });
            println!("{}", out);
            return;
        }
    }

    let out = serde_json::json!({
        "updated": changed,
        "created": false,
        "keys": kv.len(),
        "path": options_path.to_string_lossy()
    });
    println!("{}", out);
}


fn cmd_system_info(_args: &[String]) {
    let os = env::consts::OS;
    let arch = env::consts::ARCH;
    let cpu_cores = thread::available_parallelism().map(|n| n.get()).unwrap_or(4);
    #[allow(unused_mut)]
    let mut total_ram_mb: u64 = 0;
    #[cfg(target_os = "linux")]
    {
        if let Ok(meminfo) = fs::read_to_string("/proc/meminfo") {
            for line in meminfo.lines() {
                if let Some(rest) = line.strip_prefix("MemTotal:") {
                    if let Some(kb_str) = rest.split_whitespace().next() {
                        if let Ok(kb) = kb_str.parse::<u64>() {
                            total_ram_mb = kb / 1024;
                        }
                    }
                    break;
                }
            }
        }
    }
    let out = serde_json::json!({
        "os": os,
        "arch": arch,
        "cpu_cores": cpu_cores,
        "total_ram_mb": total_ram_mb
    });
    println!("{}", out);
}

fn cmd_check_java_installs(args: &[String]) {
    let mut found: Vec<serde_json::Value> = Vec::new();
    for dir_str in args {
        let root = Path::new(dir_str);
        if !root.is_dir() {
            continue;
        }
        if let Ok(entries) = fs::read_dir(root) {
            for entry in entries.flatten() {
                let p = entry.path();
                if !p.is_dir() {
                    continue;
                }
                let rel = p.join("release");
                let java_bin = if cfg!(windows) {
                    p.join("bin").join("java.exe")
                } else {
                    p.join("bin").join("java")
                };
                if !java_bin.is_file() {
                    continue;
                }
                let mut ver = String::new();
                if let Ok(txt) = fs::read_to_string(&rel) {
                    for line in txt.lines() {
                        if let Some(v) = line.strip_prefix("JAVA_VERSION=") {
                            ver = v.trim().trim_matches('"').to_string();
                            break;
                        }
                    }
                }
                found.push(serde_json::json!({
                    "home": p.to_string_lossy(),
                    "java_bin": java_bin.to_string_lossy(),
                    "version": ver
                }));
            }
        }
    }
    println!("{}", serde_json::json!({ "installs": found }));
}

fn cmd_prune_backups(args: &[String]) {
    let dir = args.first().map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."));
    let keep: usize = args.get(1).and_then(|s| s.parse().ok()).unwrap_or(5);
    if !dir.is_dir() {
        println!("{}", serde_json::json!({ "removed": 0, "kept": 0 }));
        return;
    }
    let mut items: Vec<(std::time::SystemTime, PathBuf)> = Vec::new();
    if let Ok(entries) = fs::read_dir(&dir) {
        for e in entries.flatten() {
            let p = e.path();
            if p.is_file() {
                let mtime = e.metadata().and_then(|m| m.modified()).unwrap_or(std::time::UNIX_EPOCH);
                items.push((mtime, p));
            }
        }
    }
    items.sort_by(|a, b| b.0.cmp(&a.0));
    let mut removed = 0usize;
    for (_, p) in items.iter().skip(keep) {
        if fs::remove_file(p).is_ok() {
            removed += 1;
        }
    }
    let kept = items.len().saturating_sub(removed);
    println!("{}", serde_json::json!({ "removed": removed, "kept": kept }));
}


fn cmd_verify_dir(args: &[String]) {
    let dir_arg = match args.first() {
        Some(s) => s,
        None => {
            eprintln!("Usage: verify-dir <dir_path>");
            std::process::exit(1);
        }
    };
    let root = Path::new(dir_arg);
    if !root.exists() {
        println!("{}", serde_json::json!({"ok": false, "error": "Directory does not exist"}));
        return;
    }
    let mut stack = vec![root.to_path_buf()];
    let mut file_count: u64 = 0;
    let mut dir_count: u64 = 0;
    let mut total_bytes: u64 = 0;
    let mut zero_byte_files: u64 = 0;
    while let Some(cur) = stack.pop() {
        if let Ok(entries) = fs::read_dir(&cur) {
            for entry in entries.flatten() {
                let p = entry.path();
                if let Ok(meta) = entry.metadata() {
                    if meta.is_dir() {
                        dir_count += 1;
                        stack.push(p);
                    } else if meta.is_file() {
                        file_count += 1;
                        let sz = meta.len();
                        total_bytes += sz;
                        if sz == 0 {
                            zero_byte_files += 1;
                        }
                    }
                }
            }
        }
    }
    let out = serde_json::json!({
        "ok": true,
        "path": root.to_string_lossy(),
        "files": file_count,
        "dirs": dir_count,
        "total_bytes": total_bytes,
        "zero_byte_files": zero_byte_files
    });
    println!("{}", out);
}


fn sha256_hex_and_size(path: &Path) -> io::Result<(String, u64)> {
    let mut file = File::open(path)?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 65536];
    let mut total: u64 = 0;
    loop {
        let n = file.read(&mut buf)?;
        if n == 0 {
            break;
        }
        total += n as u64;
        hasher.update(&buf[..n]);
    }
    let digest = hasher.finalize();
    Ok((hex_encode(&digest), total))
}

fn read_jar_mod_id_and_version(path: &Path) -> (String, String) {
    let fallback_id = path
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("unknown")
        .trim_end_matches(".disabled")
        .trim_end_matches(".jar")
        .to_lowercase();
    let file = match File::open(path) {
        Ok(f) => f,
        Err(_) => return (fallback_id, String::new()),
    };
    let mut archive = match zip::ZipArchive::new(file) {
        Ok(a) => a,
        Err(_) => return (fallback_id, String::new()),
    };
    for name in ["fabric.mod.json", "quilt.mod.json"] {
        if let Ok(mut entry) = archive.by_name(name) {
            let mut raw = String::new();
            if entry.read_to_string(&mut raw).is_ok() {
                if let Ok(val) = serde_json::from_str::<serde_json::Value>(&raw) {
                    let id = val
                        .get("id")
                        .and_then(|v| v.as_str())
                        .or_else(|| val.get("quilt_loader").and_then(|q| q.get("id")).and_then(|v| v.as_str()))
                        .unwrap_or("")
                        .trim()
                        .to_lowercase();
                    let ver = val
                        .get("version")
                        .and_then(|v| v.as_str())
                        .or_else(|| val.get("quilt_loader").and_then(|q| q.get("version")).and_then(|v| v.as_str()))
                        .unwrap_or("")
                        .trim()
                        .to_string();
                    if !id.is_empty() {
                        return (id, ver);
                    }
                }
            }
        }
    }
    for name in ["META-INF/neoforge.mods.toml", "META-INF/mods.toml"] {
        if let Ok(mut entry) = archive.by_name(name) {
            let mut raw = String::new();
            if entry.read_to_string(&mut raw).is_ok() {
                if let Some(id) = extract_toml_field(&raw, "modId") {
                    let ver = extract_toml_field(&raw, "version").unwrap_or_default();
                    return (id.trim().to_lowercase(), ver);
                }
            }
        }
    }
    (fallback_id, String::new())
}

fn cmd_dedup_mods(args: &[String]) {
    let dir_arg = match args.first() {
        Some(s) => s,
        None => {
            eprintln!("Usage: dedup-mods <mods_dir>");
            std::process::exit(1);
        }
    };
    let mods_dir = Path::new(dir_arg);
    if !mods_dir.is_dir() {
        println!(
            "{}",
            serde_json::json!({
                "scanned": 0,
                "exact_duplicates": [],
                "duplicate_mod_ids": [],
                "conflicts": [],
                "healthy": true
            })
        );
        return;
    }

    let mut entries: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(mods_dir) {
        for ent in rd.flatten() {
            let p = ent.path();
            if !p.is_file() {
                continue;
            }
            let fname = p.file_name().and_then(|s| s.to_str()).unwrap_or("");
            let lower = fname.to_lowercase();
            if lower.ends_with(".jar") || lower.ends_with(".jar.disabled") {
                entries.push(p);
            }
        }
    }
    entries.sort();

    let mut by_hash: HashMap<String, Vec<String>> = HashMap::new();
    let mut by_mod_id: HashMap<String, Vec<serde_json::Value>> = HashMap::new();
    let mut active_ids: HashMap<String, String> = HashMap::new();

    for p in &entries {
        let fname = p.file_name().and_then(|s| s.to_str()).unwrap_or("").to_string();
        let enabled = !fname.to_lowercase().ends_with(".disabled");
        if let Ok((hex, _sz)) = sha256_hex_and_size(p) {
            by_hash.entry(hex).or_default().push(fname.clone());
        }
        let (mod_id, version) = read_jar_mod_id_and_version(p);
        if enabled && !mod_id.is_empty() {
            active_ids.insert(mod_id.clone(), fname.clone());
            by_mod_id.entry(mod_id).or_default().push(serde_json::json!({
                "filename": fname,
                "version": version
            }));
        }
    }

    let mut exact_duplicates: Vec<serde_json::Value> = Vec::new();
    for (sha256, files) in by_hash {
        if files.len() > 1 {
            exact_duplicates.push(serde_json::json!({ "sha256": sha256, "files": files }));
        }
    }

    let mut duplicate_mod_ids: Vec<serde_json::Value> = Vec::new();
    for (mod_id, files) in by_mod_id {
        if files.len() > 1 {
            duplicate_mod_ids.push(serde_json::json!({ "mod_id": mod_id, "files": files }));
        }
    }

    let known_conflicts: &[(&str, &str, &str)] = &[
        ("sodium", "optifabric", "Sodium and OptiFabric conflict — remove OptiFabric for maximum FPS."),
        ("sodium", "optifine", "Sodium and OptiFine cannot run together."),
        ("iris", "optifabric", "Iris Shaders replaces OptiFine/OptiFabric."),
        ("lithium", "canary", "Lithium and Canary patch the same server tick logic."),
        ("lithium", "radium", "Lithium and Radium conflict on game tick optimizations."),
        ("starlight", "phosphor", "Starlight and Phosphor both replace the lighting engine."),
        ("immediatelyfast", "optifabric", "ImmediatelyFast is incompatible with OptiFabric."),
        ("c2me", "threadtweak", "C2ME and ThreadTweak can cause chunk thread deadlocks."),
    ];

    let mut conflicts: Vec<serde_json::Value> = Vec::new();
    for (a, b, reason) in known_conflicts {
        if let (Some(fa), Some(fb)) = (active_ids.get(*a), active_ids.get(*b)) {
            conflicts.push(serde_json::json!({
                "mods": [a, b],
                "files": [fa, fb],
                "reason": reason
            }));
        }
    }

    let healthy = exact_duplicates.is_empty() && duplicate_mod_ids.is_empty() && conflicts.is_empty();
    println!(
        "{}",
        serde_json::json!({
            "scanned": entries.len(),
            "exact_duplicates": exact_duplicates,
            "duplicate_mod_ids": duplicate_mod_ids,
            "conflicts": conflicts,
            "healthy": healthy
        })
    );
}

fn cmd_search_logs(args: &[String]) {
    let log_arg = match args.first() {
        Some(s) => s,
        None => {
            eprintln!("Usage: search-logs <log_path> [query] [max_lines]");
            std::process::exit(1);
        }
    };
    let query = args.get(1).map(|s| s.to_lowercase()).unwrap_or_default();
    let max_lines: usize = args
        .get(2)
        .and_then(|s| s.parse::<usize>().ok())
        .unwrap_or(120)
        .clamp(1, 1000);

    let path = Path::new(log_arg);
    let file = match File::open(path) {
        Ok(f) => f,
        Err(_) => {
            println!(
                "{}",
                serde_json::json!({
                    "ok": false,
                    "total_lines": 0,
                    "error_count": 0,
                    "warn_count": 0,
                    "fatal_count": 0,
                    "matches": [],
                    "last_errors": []
                })
            );
            return;
        }
    };

    let reader = io::BufReader::new(file);
    use std::io::BufRead;
    let mut total_lines: u64 = 0;
    let mut error_count: u64 = 0;
    let mut warn_count: u64 = 0;
    let mut fatal_count: u64 = 0;
    let mut matches: std::collections::VecDeque<String> = std::collections::VecDeque::with_capacity(max_lines + 1);
    let mut last_errors: std::collections::VecDeque<String> = std::collections::VecDeque::with_capacity(16);

    for line_res in reader.lines() {
        let line = match line_res {
            Ok(l) => l,
            Err(_) => continue,
        };
        total_lines += 1;
        let upper = line.to_uppercase();
        let is_fatal = upper.contains("FATAL") || upper.contains("EXCEPTION IN THREAD");
        let is_err = upper.contains("/ERROR]") || upper.contains("[ERROR]") || upper.contains("CAUSED BY:");
        let is_warn = upper.contains("/WARN]") || upper.contains("[WARN]");
        if is_fatal {
            fatal_count += 1;
        }
        if is_err {
            error_count += 1;
        }
        if is_warn {
            warn_count += 1;
        }
        if is_fatal || is_err {
            if last_errors.len() >= 15 {
                last_errors.pop_front();
            }
            last_errors.push_back(line.clone());
        }
        let matched = if query.is_empty() {
            true
        } else {
            line.to_lowercase().contains(&query)
        };
        if matched {
            if matches.len() >= max_lines {
                matches.pop_front();
            }
            matches.push_back(line);
        }
    }

    println!(
        "{}",
        serde_json::json!({
            "ok": true,
            "total_lines": total_lines,
            "error_count": error_count,
            "warn_count": warn_count,
            "fatal_count": fatal_count,
            "matches": matches.into_iter().collect::<Vec<_>>(),
            "last_errors": last_errors.into_iter().collect::<Vec<_>>()
        })
    );
}

fn parse_sha256_manifest_for_file(manifest_text: &str, filename: &str) -> Option<String> {
    let target = filename.to_lowercase();
    for line in manifest_text.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        let mut parts = trimmed.split_whitespace();
        let hash = match parts.next() {
            Some(h) if h.len() == 64 && h.chars().all(|c| c.is_ascii_hexdigit()) => h.to_lowercase(),
            _ => continue,
        };
        if let Some(rest) = parts.next() {
            let clean = rest.trim_start_matches('*').trim_start_matches("./");
            let base = Path::new(clean)
                .file_name()
                .and_then(|s| s.to_str())
                .unwrap_or(clean)
                .to_lowercase();
            if base == target {
                return Some(hash);
            }
        }
    }
    None
}

fn cmd_sha256_verify(args: &[String]) {
    if args.len() < 2 {
        eprintln!("Usage: sha256-verify <file_path> <expected_sha256_or_sums_file>");
        std::process::exit(1);
    }
    let file_path = Path::new(&args[0]);
    let expected_arg = &args[1];
    let fname = file_path.file_name().and_then(|s| s.to_str()).unwrap_or("");

    let expected = if Path::new(expected_arg).is_file() {
        match fs::read_to_string(expected_arg) {
            Ok(txt) => parse_sha256_manifest_for_file(&txt, fname).unwrap_or_default(),
            Err(_) => String::new(),
        }
    } else {
        expected_arg.trim().to_lowercase()
    };

    match sha256_hex_and_size(file_path) {
        Ok((actual, bytes)) => {
            let ok = !expected.is_empty() && actual == expected;
            println!(
                "{}",
                serde_json::json!({
                    "ok": ok,
                    "actual": actual,
                    "expected": expected,
                    "bytes": bytes
                })
            );
        }
        Err(err) => {
            println!(
                "{}",
                serde_json::json!({
                    "ok": false,
                    "error": err.to_string(),
                    "actual": "",
                    "expected": expected,
                    "bytes": 0
                })
            );
        }
    }
}

fn dir_size_quick(root: &Path) -> u64 {
    let mut total: u64 = 0;
    let mut stack = vec![root.to_path_buf()];
    while let Some(cur) = stack.pop() {
        if let Ok(rd) = fs::read_dir(&cur) {
            for ent in rd.flatten() {
                if let Ok(meta) = ent.metadata() {
                    if meta.is_dir() {
                        stack.push(ent.path());
                    } else if meta.is_file() {
                        total += meta.len();
                    }
                }
            }
        }
    }
    total
}

fn cmd_scan_instances(args: &[String]) {
    let dir_arg = match args.first() {
        Some(s) => s,
        None => {
            eprintln!("Usage: scan-instances <instances_dir>");
            std::process::exit(1);
        }
    };
    let root = Path::new(dir_arg);
    if !root.is_dir() {
        println!("{}", serde_json::json!({ "instances": [] }));
        return;
    }

    let mut subdirs: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(root) {
        for ent in rd.flatten() {
            let p = ent.path();
            if p.is_dir() {
                subdirs.push(p);
            }
        }
    }
    subdirs.sort();

    let mut out: Vec<serde_json::Value> = Vec::new();
    for inst_dir in subdirs {
        let name = inst_dir.file_name().and_then(|s| s.to_str()).unwrap_or("").to_string();
        let total_bytes = dir_size_quick(&inst_dir);
        let mut mods_enabled: u64 = 0;
        let mut mods_disabled: u64 = 0;
        if let Ok(rd) = fs::read_dir(inst_dir.join("mods")) {
            for ent in rd.flatten() {
                if ent.path().is_file() {
                    let f = ent.file_name().to_string_lossy().to_lowercase();
                    if f.ends_with(".jar") {
                        mods_enabled += 1;
                    } else if f.ends_with(".jar.disabled") {
                        mods_disabled += 1;
                    }
                }
            }
        }
        let worlds_count: u64 = fs::read_dir(inst_dir.join("saves"))
            .map(|rd| rd.flatten().filter(|e| e.path().is_dir()).count() as u64)
            .unwrap_or(0);
        let screenshots_count: u64 = fs::read_dir(inst_dir.join("screenshots"))
            .map(|rd| {
                rd.flatten()
                    .filter(|e| e.path().is_file() && e.file_name().to_string_lossy().to_lowercase().ends_with(".png"))
                    .count() as u64
            })
            .unwrap_or(0);
        let has_options = inst_dir.join("options.txt").is_file();
        let has_crash_reports = fs::read_dir(inst_dir.join("crash-reports"))
            .map(|mut rd| rd.next().is_some())
            .unwrap_or(false);
        out.push(serde_json::json!({
            "name": name,
            "path": inst_dir.to_string_lossy(),
            "total_bytes": total_bytes,
            "size_mb": ((total_bytes as f64) / (1024.0 * 1024.0) * 100.0).round() / 100.0,
            "mods_enabled": mods_enabled,
            "mods_disabled": mods_disabled,
            "worlds_count": worlds_count,
            "screenshots_count": screenshots_count,
            "has_options": has_options,
            "has_crash_reports": has_crash_reports
        }));
    }
    println!("{}", serde_json::json!({ "instances": out }));
}

struct NbtCursor<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> NbtCursor<'a> {
    fn read_u8(&mut self) -> Option<u8> {
        let b = *self.data.get(self.pos)?;
        self.pos += 1;
        Some(b)
    }
    fn read_u16(&mut self) -> Option<u16> {
        let slice = self.data.get(self.pos..self.pos + 2)?;
        self.pos += 2;
        Some(u16::from_be_bytes([slice[0], slice[1]]))
    }
    fn read_i32(&mut self) -> Option<i32> {
        let slice = self.data.get(self.pos..self.pos + 4)?;
        self.pos += 4;
        Some(i32::from_be_bytes([slice[0], slice[1], slice[2], slice[3]]))
    }
    fn read_string(&mut self) -> Option<String> {
        let len = self.read_u16()? as usize;
        let slice = self.data.get(self.pos..self.pos + len)?;
        self.pos += len;
        Some(String::from_utf8_lossy(slice).into_owned())
    }
    fn skip(&mut self, n: usize) -> Option<()> {
        if self.pos.checked_add(n)? > self.data.len() {
            return None;
        }
        self.pos += n;
        Some(())
    }
    fn skip_payload(&mut self, tag_type: u8, depth: usize) -> Option<()> {
        if depth > 32 {
            return None;
        }
        match tag_type {
            0 => Some(()),
            1 => self.skip(1),
            2 => self.skip(2),
            3 | 5 => self.skip(4),
            4 | 6 => self.skip(8),
            7 => {
                let n = self.read_i32()?;
                if n < 0 { return None; }
                self.skip(n as usize)
            }
            8 => {
                let _ = self.read_string()?;
                Some(())
            }
            9 => {
                let elem_type = self.read_u8()?;
                let count = self.read_i32()?;
                if count < 0 || count > 65536 { return None; }
                for _ in 0..count {
                    self.skip_payload(elem_type, depth + 1)?;
                }
                Some(())
            }
            10 => {
                loop {
                    let t = self.read_u8()?;
                    if t == 0 {
                        break;
                    }
                    let _ = self.read_string()?;
                    self.skip_payload(t, depth + 1)?;
                }
                Some(())
            }
            11 => {
                let n = self.read_i32()?;
                if n < 0 { return None; }
                self.skip((n as usize).checked_mul(4)?)
            }
            12 => {
                let n = self.read_i32()?;
                if n < 0 { return None; }
                self.skip((n as usize).checked_mul(8)?)
            }
            _ => None,
        }
    }
}

fn parse_servers_dat_bytes(data: &[u8]) -> Vec<serde_json::Value> {
    let mut cur = NbtCursor { data, pos: 0 };
    let mut servers = Vec::new();
    if cur.read_u8() != Some(10) {
        return servers;
    }
    if cur.read_string().is_none() {
        return servers;
    }
    while let Some(tag_type) = cur.read_u8() {
        if tag_type == 0 {
            break;
        }
        let name = match cur.read_string() {
            Some(n) => n,
            None => break,
        };
        if tag_type == 9 && name == "servers" {
            let elem_type = match cur.read_u8() {
                Some(t) => t,
                None => break,
            };
            let count = match cur.read_i32() {
                Some(c) if c >= 0 && c <= 4096 => c,
                _ => break,
            };
            if elem_type == 10 {
                for _ in 0..count {
                    let mut srv_name = String::new();
                    let mut srv_ip = String::new();
                    let mut accept_textures: Option<bool> = None;
                    let mut has_icon = false;
                    while let Some(ft) = cur.read_u8() {
                        if ft == 0 {
                            break;
                        }
                        let fnm = match cur.read_string() {
                            Some(s) => s,
                            None => return servers,
                        };
                        match (ft, fnm.as_str()) {
                            (8, "name") => {
                                if let Some(v) = cur.read_string() { srv_name = v; } else { return servers; }
                            }
                            (8, "ip") => {
                                if let Some(v) = cur.read_string() { srv_ip = v; } else { return servers; }
                            }
                            (8, "icon") => {
                                if let Some(v) = cur.read_string() { has_icon = !v.is_empty(); } else { return servers; }
                            }
                            (1, "acceptTextures") => {
                                if let Some(v) = cur.read_u8() { accept_textures = Some(v != 0); } else { return servers; }
                            }
                            _ => {
                                if cur.skip_payload(ft, 1).is_none() {
                                    return servers;
                                }
                            }
                        }
                    }
                    if !srv_ip.trim().is_empty() {
                        servers.push(serde_json::json!({
                            "name": if srv_name.is_empty() { srv_ip.clone() } else { srv_name },
                            "ip": srv_ip,
                            "accept_textures": accept_textures,
                            "has_icon": has_icon
                        }));
                    }
                }
            } else {
                for _ in 0..count {
                    if cur.skip_payload(elem_type, 1).is_none() {
                        break;
                    }
                }
            }
        } else if cur.skip_payload(tag_type, 1).is_none() {
            break;
        }
    }
    servers
}

fn cmd_parse_servers_dat(args: &[String]) {
    let path_arg = match args.first() {
        Some(s) => s,
        None => {
            eprintln!("Usage: parse-servers-dat <servers_dat_path>");
            std::process::exit(1);
        }
    };
    let bytes = match fs::read(path_arg) {
        Ok(b) => b,
        Err(_) => {
            println!("{}", serde_json::json!({ "ok": false, "servers": [] }));
            return;
        }
    };
    let servers = parse_servers_dat_bytes(&bytes);
    println!("{}", serde_json::json!({ "ok": true, "servers": servers }));
}


fn detect_gpu_native() -> serde_json::Value {
    #[allow(unused_mut, unused_assignments)]
    let mut name = String::from("Unknown GPU");
    #[cfg(target_os = "linux")]
    {
        if let Ok(rd) = fs::read_dir("/proc/driver/nvidia/gpus") {
            for ent in rd.flatten() {
                let inf = ent.path().join("information");
                if let Ok(txt) = fs::read_to_string(inf) {
                    for line in txt.lines() {
                        if let Some(rest) = line.strip_prefix("Model:") {
                            let trimmed = rest.trim();
                            if !trimmed.is_empty() {
                                name = trimmed.to_string();
                                break;
                            }
                        }
                    }
                }
            }
        }
        if name == "Unknown GPU" {
            if let Ok(rd) = fs::read_dir("/sys/class/drm") {
                for ent in rd.flatten() {
                    let fname = ent.file_name().to_string_lossy().to_string();
                    if fname.starts_with("card") && !fname.contains('-') {
                        let vpath = ent.path().join("device/vendor");
                        if let Ok(vid) = fs::read_to_string(vpath) {
                            match vid.trim().to_lowercase().as_str() {
                                "0x10de" => { name = "NVIDIA GPU".to_string(); break; }
                                "0x1002" => { name = "AMD Radeon GPU".to_string(); break; }
                                "0x8086" => { name = "Intel Graphics".to_string(); break; }
                                _ => {}
                            }
                        }
                    }
                }
            }
        }
    }
    #[cfg(target_os = "windows")]
    {
        let mut names: Vec<String> = Vec::new();
        for (prog, args) in [
            ("powershell", vec!["-NoProfile", "-NonInteractive", "-Command", "(Get-CimInstance Win32_VideoController).Name"]),
            ("wmic", vec!["path", "win32_VideoController", "get", "name"]),
        ] {
            if let Ok(out) = std::process::Command::new(prog).args(&args).output() {
                if out.status.success() {
                    for ln in String::from_utf8_lossy(&out.stdout).lines() {
                        let t = ln.trim();
                        if !t.is_empty() && !t.eq_ignore_ascii_case("name") {
                            names.push(t.to_string());
                        }
                    }
                    if !names.is_empty() {
                        break;
                    }
                }
            }
        }
        if let Some(best) = names.iter().find(|n| {
            let nl = n.to_lowercase();
            nl.contains("nvidia") || nl.contains("geforce") || nl.contains("rtx") || nl.contains("gtx")
                || nl.contains("radeon rx") || nl.contains("radeon pro") || nl.contains("arc b") || nl.contains("arc a")
        }).or_else(|| names.first()) {
            name = best.clone();
        }
    }
    #[cfg(target_os = "macos")]
    {
        if let Ok(out) = std::process::Command::new("sysctl").args(["-n", "machdep.cpu.brand_string"]).output() {
            if out.status.success() {
                let brand = String::from_utf8_lossy(&out.stdout).trim().to_string();
                if brand.to_lowercase().contains("apple") {
                    name = format!("{} GPU", brand);
                }
            }
        }
        if name == "Unknown GPU" {
            if let Ok(out) = std::process::Command::new("system_profiler").args(["SPDisplaysDataType"]).output() {
                if out.status.success() {
                    let mut chips: Vec<String> = Vec::new();
                    for line in String::from_utf8_lossy(&out.stdout).lines() {
                        if let Some(pos) = line.to_lowercase().find("chipset model:") {
                            let val = line[pos + 14..].trim();
                            if !val.is_empty() {
                                chips.push(val.to_string());
                            }
                        }
                    }
                    if let Some(best) = chips.iter().find(|c| {
                        let cl = c.to_lowercase();
                        cl.contains("apple") || cl.contains("radeon") || cl.contains("amd") || cl.contains("nvidia")
                    }).or_else(|| chips.first()) {
                        name = best.clone();
                    }
                }
            }
        }
        if name == "Unknown GPU" {
            name = if env::consts::ARCH == "aarch64" {
                "Apple Silicon GPU".to_string()
            } else {
                "macOS GPU".to_string()
            };
        }
    }
    hardware_engine::classify_gpu(&name)
}

fn cmd_detect_gpu(_args: &[String]) {
    println!("{}", detect_gpu_native());
}

fn cmd_read_options(args: &[String]) {
    let opt_arg = match args.first() {
        Some(s) => s,
        None => {
            eprintln!("Usage: read-options <options_txt_path>");
            std::process::exit(1);
        }
    };
    let mut map = serde_json::Map::new();
    let txt = match fs::read_to_string(opt_arg) {
        Ok(s) => s,
        Err(_) => {
            println!("{}", serde_json::json!({ "ok": false, "options": {} }));
            return;
        }
    };
    for line in txt.lines() {
        if let Some((k, v)) = line.split_once(':') {
            let key = k.trim();
            if !key.is_empty() {
                map.insert(key.to_string(), serde_json::Value::String(v.trim().to_string()));
            }
        }
    }
    println!("{}", serde_json::json!({ "ok": true, "count": map.len(), "options": map }));
}

fn cmd_audit_assets(args: &[String]) {
    if args.len() < 2 {
        eprintln!("Usage: audit-assets <index_json_path> <objects_dir> [verify_sha1]");
        std::process::exit(1);
    }
    let idx_path = Path::new(&args[0]);
    let obj_dir = Path::new(&args[1]);
    let check_sha1 = args.get(2).map(|s| s == "1" || s == "true").unwrap_or(false);

    let raw = match fs::read_to_string(idx_path) {
        Ok(s) => s,
        Err(e) => {
            println!("{}", serde_json::json!({ "ok": false, "error": e.to_string() }));
            return;
        }
    };
    let parsed: serde_json::Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(e) => {
            println!("{}", serde_json::json!({ "ok": false, "error": e.to_string() }));
            return;
        }
    };
    let objects = match parsed.get("objects").and_then(|v| v.as_object()) {
        Some(o) => o,
        None => {
            println!("{}", serde_json::json!({ "ok": false, "error": "Missing objects map" }));
            return;
        }
    };

    let total: u64 = objects.len() as u64;
    let work_items: Vec<(String, Option<u64>)> = objects
        .values()
        .filter_map(|entry| {
            let hash = entry.get("hash").and_then(|v| v.as_str())?;
            if hash.len() < 2 {
                return None;
            }
            Some((hash.to_string(), entry.get("size").and_then(|v| v.as_u64())))
        })
        .collect();

    let workers = thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(4)
        .clamp(1, 12)
        .min(work_items.len().max(1));

    let items_arc = Arc::new(work_items);
    let obj_dir_arc = Arc::new(obj_dir.to_path_buf());
    let next_idx = Arc::new(AtomicUsize::new(0));
    let valid_cnt = Arc::new(AtomicU64::new(0));
    let missing_arc: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
    let corrupted_arc: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));

    let mut handles = Vec::with_capacity(workers);
    for _ in 0..workers {
        let items_c = Arc::clone(&items_arc);
        let dir_c = Arc::clone(&obj_dir_arc);
        let idx_c = Arc::clone(&next_idx);
        let valid_c = Arc::clone(&valid_cnt);
        let miss_c = Arc::clone(&missing_arc);
        let corr_c = Arc::clone(&corrupted_arc);
        handles.push(thread::spawn(move || {
            let mut local_valid: u64 = 0;
            let mut local_missing: Vec<String> = Vec::new();
            let mut local_corrupted: Vec<String> = Vec::new();
            loop {
                let i = idx_c.fetch_add(1, Ordering::Relaxed);
                if i >= items_c.len() {
                    break;
                }
                let (ref hash, exp_size) = items_c[i];
                let p = dir_c.join(&hash[..2]).join(hash);
                match fs::metadata(&p) {
                    Ok(meta) if meta.is_file() => {
                        let size_ok = exp_size.map(|es| meta.len() == es).unwrap_or(true);
                        if !size_ok {
                            local_corrupted.push(hash.clone());
                        } else if check_sha1 {
                            match sha1_hex(&p) {
                                Ok(actual) if actual.eq_ignore_ascii_case(hash) => local_valid += 1,
                                _ => local_corrupted.push(hash.clone()),
                            }
                        } else {
                            local_valid += 1;
                        }
                    }
                    _ => local_missing.push(hash.clone()),
                }
            }
            valid_c.fetch_add(local_valid, Ordering::Relaxed);
            if !local_missing.is_empty() {
                if let Ok(mut g) = miss_c.lock() {
                    g.extend(local_missing);
                }
            }
            if !local_corrupted.is_empty() {
                if let Ok(mut g) = corr_c.lock() {
                    g.extend(local_corrupted);
                }
            }
        }));
    }
    for h in handles {
        let _ = h.join();
    }
    let valid = valid_cnt.load(Ordering::Relaxed);
    let missing = missing_arc.lock().map(|g| g.clone()).unwrap_or_default();
    let corrupted = corrupted_arc.lock().map(|g| g.clone()).unwrap_or_default();

    println!(
        "{}",
        serde_json::json!({
            "ok": missing.is_empty() && corrupted.is_empty(),
            "total": total,
            "valid": valid,
            "missing_count": missing.len(),
            "corrupted_count": corrupted.len(),
            "missing": missing.into_iter().take(200).collect::<Vec<_>>(),
            "corrupted": corrupted.into_iter().take(200).collect::<Vec<_>>()
        })
    );
}

fn cmd_parse_mrpack(args: &[String]) {
    let pack_arg = match args.first() {
        Some(s) => s,
        None => {
            eprintln!("Usage: parse-mrpack <mrpack_path> [extract_overrides_dest]");
            std::process::exit(1);
        }
    };
    let dest_opt = args.get(1).map(PathBuf::from);
    let file = match File::open(pack_arg) {
        Ok(f) => f,
        Err(e) => {
            println!("{}", serde_json::json!({ "ok": false, "error": e.to_string() }));
            return;
        }
    };
    let mut archive = match zip::ZipArchive::new(file) {
        Ok(a) => a,
        Err(e) => {
            println!("{}", serde_json::json!({ "ok": false, "error": e.to_string() }));
            return;
        }
    };
    let index_val: serde_json::Value = match archive.by_name("modrinth.index.json") {
        Ok(mut f) => {
            let mut raw = String::new();
            if f.read_to_string(&mut raw).is_ok() {
                serde_json::from_str(&raw).unwrap_or_else(|_| serde_json::json!({}))
            } else {
                serde_json::json!({})
            }
        }
        Err(_) => {
            println!("{}", serde_json::json!({ "ok": false, "error": "modrinth.index.json not found" }));
            return;
        }
    };

    let mut extracted_overrides: u64 = 0;
    if let Some(dest_root) = dest_opt {
        let _ = fs::create_dir_all(&dest_root);
        for i in 0..archive.len() {
            if let Ok(mut entry) = archive.by_index(i) {
                if entry.is_dir() || is_zip_symlink(entry.unix_mode()) {
                    continue;
                }
                let ename = entry.name().to_string();
                let rel = if let Some(r) = ename.strip_prefix("overrides/") {
                    r
                } else if let Some(r) = ename.strip_prefix("client-overrides/") {
                    r
                } else {
                    continue;
                };
                if validate_safe_rel_path(rel).is_err() {
                    continue;
                }
                let out_path = dest_root.join(rel);
                if let Some(parent) = out_path.parent() {
                    let _ = fs::create_dir_all(parent);
                }
                if let Ok(mut out_f) = File::create(&out_path) {
                    if io::copy(&mut entry, &mut out_f).is_ok() {
                        extracted_overrides += 1;
                    }
                }
            }
        }
    }

    let files_count = index_val
        .get("files")
        .and_then(|v| v.as_array())
        .map(|a| a.len())
        .unwrap_or(0);
    println!(
        "{}",
        serde_json::json!({
            "ok": true,
            "name": index_val.get("name").and_then(|v| v.as_str()).unwrap_or(""),
            "version_id": index_val.get("versionId").and_then(|v| v.as_str()).unwrap_or(""),
            "dependencies": index_val.get("dependencies").cloned().unwrap_or_else(|| serde_json::json!({})),
            "files_count": files_count,
            "extracted_overrides": extracted_overrides
        })
    );
}

fn cmd_bench_disk(args: &[String]) {
    let dir_arg = args.first().map(PathBuf::from).unwrap_or_else(env::temp_dir);
    let _ = fs::create_dir_all(&dir_arg);
    let probe = dir_arg.join(".astren_disk_bench.tmp");
    let block = vec![0xA5u8; 65536];
    let total_bytes: u64 = 4 * 1024 * 1024;
    let t0 = Instant::now();
    let write_ok = match File::create(&probe) {
        Ok(mut f) => {
            let mut ok = true;
            for _ in 0..(total_bytes / 65536) {
                if f.write_all(&block).is_err() {
                    ok = false;
                    break;
                }
            }
            let _ = f.flush();
            ok
        }
        Err(_) => false,
    };
    let write_secs = t0.elapsed().as_secs_f64().max(0.0001);
    let write_mb_s = ((total_bytes as f64) / (1024.0 * 1024.0)) / write_secs;

    let t1 = Instant::now();
    let mut read_buf = [0u8; 65536];
    let mut read_bytes: u64 = 0;
    if let Ok(mut f) = File::open(&probe) {
        while let Ok(n) = f.read(&mut read_buf) {
            if n == 0 { break; }
            read_bytes += n as u64;
        }
    }
    let read_secs = t1.elapsed().as_secs_f64().max(0.0001);
    let read_mb_s = ((read_bytes as f64) / (1024.0 * 1024.0)) / read_secs;
    let _ = fs::remove_file(&probe);

    let storage_class = if write_mb_s >= 500.0 {
        "nvme"
    } else if write_mb_s >= 120.0 {
        "ssd"
    } else {
        "hdd"
    };
    println!(
        "{}",
        serde_json::json!({
            "ok": write_ok,
            "write_mb_s": (write_mb_s * 10.0).round() / 10.0,
            "read_mb_s": (read_mb_s * 10.0).round() / 10.0,
            "storage_class": storage_class
        })
    );
}

fn collect_rel_sizes(root: &Path) -> HashMap<String, u64> {
    let mut map = HashMap::new();
    let mut stack = vec![root.to_path_buf()];
    while let Some(cur) = stack.pop() {
        if let Ok(rd) = fs::read_dir(&cur) {
            for ent in rd.flatten() {
                let p = ent.path();
                if let Ok(meta) = ent.metadata() {
                    if meta.is_dir() {
                        stack.push(p);
                    } else if meta.is_file() {
                        if let Ok(rel) = p.strip_prefix(root) {
                            map.insert(rel.to_string_lossy().replace('\\', "/"), meta.len());
                        }
                    }
                }
            }
        }
    }
    map
}

fn cmd_diff_dirs(args: &[String]) {
    if args.len() < 2 {
        eprintln!("Usage: diff-dirs <dir_a> <dir_b>");
        std::process::exit(1);
    }
    let a = collect_rel_sizes(Path::new(&args[0]));
    let b = collect_rel_sizes(Path::new(&args[1]));
    let mut added: Vec<String> = Vec::new();
    let mut removed: Vec<String> = Vec::new();
    let mut modified: Vec<String> = Vec::new();
    let mut unchanged: u64 = 0;

    for (k, sz_b) in &b {
        match a.get(k) {
            None => added.push(k.clone()),
            Some(sz_a) if sz_a != sz_b => modified.push(k.clone()),
            _ => unchanged += 1,
        }
    }
    for k in a.keys() {
        if !b.contains_key(k) {
            removed.push(k.clone());
        }
    }
    added.sort();
    removed.sort();
    modified.sort();
    println!(
        "{}",
        serde_json::json!({
            "added": added,
            "removed": removed,
            "modified": modified,
            "unchanged": unchanged
        })
    );
}

fn cmd_scan_saves_size(args: &[String]) {
    let dir_arg = match args.first() {
        Some(s) => s,
        None => {
            eprintln!("Usage: scan-saves-size <saves_dir>");
            std::process::exit(1);
        }
    };
    let root = Path::new(dir_arg);
    let mut worlds: Vec<serde_json::Value> = Vec::new();
    let mut total_bytes: u64 = 0;
    if let Ok(rd) = fs::read_dir(root) {
        let mut dirs: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.is_dir()).collect();
        dirs.sort();
        for wd in dirs {
            let wname = wd.file_name().and_then(|s| s.to_str()).unwrap_or("").to_string();
            let sz = dir_size_quick(&wd);
            total_bytes += sz;
            let region_files = fs::read_dir(wd.join("region"))
                .map(|r| r.flatten().filter(|e| e.file_name().to_string_lossy().ends_with(".mca")).count() as u64)
                .unwrap_or(0);
            worlds.push(serde_json::json!({
                "name": wname,
                "bytes": sz,
                "size_mb": ((sz as f64) / (1024.0 * 1024.0) * 100.0).round() / 100.0,
                "region_files": region_files
            }));
        }
    }
    println!(
        "{}",
        serde_json::json!({
            "total_bytes": total_bytes,
            "total_mb": ((total_bytes as f64) / (1024.0 * 1024.0) * 100.0).round() / 100.0,
            "worlds": worlds
        })
    );
}

fn cmd_batch_exec(args: &[String]) {
    let raw = if let Some(first) = args.first() {
        first.clone()
    } else {
        let mut buf = String::new();
        let _ = io::stdin().read_to_string(&mut buf);
        buf
    };
    let tasks: Vec<serde_json::Value> = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => {
            println!("{}", serde_json::json!({ "ok": false, "results": [] }));
            return;
        }
    };
    let mut results: Vec<serde_json::Value> = Vec::with_capacity(tasks.len());
    for task in tasks {
        let cmd = task.get("cmd").and_then(|v| v.as_str()).unwrap_or("");
        match cmd {
            "detect-gpu" => results.push(detect_gpu_native()),
            "version" => results.push(serde_json::json!({"name": "astren-core", "version": "1.0.0", "engine": "rust"})),
            "read-options" => {
                let p = task.get("path").and_then(|v| v.as_str()).unwrap_or("");
                let mut map = serde_json::Map::new();
                if let Ok(txt) = fs::read_to_string(p) {
                    for line in txt.lines() {
                        if let Some((k, v)) = line.split_once(':') {
                            let key = k.trim();
                            if !key.is_empty() {
                                map.insert(key.to_string(), serde_json::Value::String(v.trim().to_string()));
                            }
                        }
                    }
                }
                results.push(serde_json::json!({"ok": !map.is_empty(), "options": map}));
            }
            _ => results.push(serde_json::json!({"ok": false, "error": format!("Unsupported batch cmd: {}", cmd)})),
        }
    }
    println!("{}", serde_json::json!({ "ok": true, "results": results }));
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    match args.first().map(|s| s.as_str()) {
        Some("version") => {
            println!(r#"{{"name":"astren-core","version":"1.0.0","engine":"rust","capabilities":["download-batch","ping-servers","scan-mods","verify-files","fetch-url","hash-file","hash-batch","scan-packs","scan-worlds","archive-dir","safe-extract-zip","extract-natives","dir-stats","analyze-crash","clean-cache","scan-screenshots","tune-options","system-info","check-java-installs","prune-backups","verify-dir","dedup-mods","search-logs","sha256-verify","scan-instances","parse-servers-dat","detect-gpu","read-options","audit-assets","parse-mrpack","bench-disk","diff-dirs","scan-saves-size","batch-exec","build-jvm-args","hardware-profile","tune-mod-configs","resolve-version","modrinth-search","modrinth-resolve-batch","build-diagnostics","ui-rank-palette","ui-filter-versions","ui-filter-mods","ui-format-console","ui-format-stats"]}}"#);
        }
        Some("download-batch") => cmd_download_batch(&args[1..]),
        Some("ping-servers") => cmd_ping_servers(&args[1..]),
        Some("scan-mods") => cmd_scan_mods(&args[1..]),
        Some("verify-files") => cmd_verify_files(&args[1..]),
        Some("fetch-url") => cmd_fetch_url(&args[1..]),
        Some("hash-file") => cmd_hash_file(&args[1..]),
        Some("hash-batch") => cmd_hash_batch(&args[1..]),
        Some("scan-packs") => cmd_scan_packs(&args[1..]),
        Some("scan-worlds") => cmd_scan_worlds(&args[1..]),
        Some("archive-dir") => cmd_archive_dir(&args[1..]),
        Some("safe-extract-zip") => cmd_safe_extract_zip(&args[1..]),
        Some("extract-natives") => cmd_extract_natives(&args[1..]),
        Some("dir-stats") => cmd_dir_stats(&args[1..]),
        Some("analyze-crash") => cmd_analyze_crash(&args[1..]),
        Some("clean-cache") => cmd_clean_cache(&args[1..]),
        Some("scan-screenshots") => cmd_scan_screenshots(&args[1..]),
        Some("tune-options") => cmd_tune_options(&args[1..]),
        Some("system-info") => cmd_system_info(&args[1..]),
        Some("check-java-installs") => cmd_check_java_installs(&args[1..]),
        Some("prune-backups") => cmd_prune_backups(&args[1..]),
        Some("verify-dir") => cmd_verify_dir(&args[1..]),
        Some("dedup-mods") => cmd_dedup_mods(&args[1..]),
        Some("search-logs") => cmd_search_logs(&args[1..]),
        Some("sha256-verify") => cmd_sha256_verify(&args[1..]),
        Some("scan-instances") => cmd_scan_instances(&args[1..]),
        Some("parse-servers-dat") => cmd_parse_servers_dat(&args[1..]),
        Some("detect-gpu") => cmd_detect_gpu(&args[1..]),
        Some("read-options") => cmd_read_options(&args[1..]),
        Some("audit-assets") => cmd_audit_assets(&args[1..]),
        Some("parse-mrpack") => cmd_parse_mrpack(&args[1..]),
        Some("bench-disk") => cmd_bench_disk(&args[1..]),
        Some("diff-dirs") => cmd_diff_dirs(&args[1..]),
        Some("scan-saves-size") => cmd_scan_saves_size(&args[1..]),
        Some("batch-exec") => cmd_batch_exec(&args[1..]),
        Some("build-jvm-args") => jvm_engine::cmd_build_jvm_args(&args[1..]),
        Some("hardware-profile") => hardware_engine::cmd_hardware_profile(&args[1..]),
        Some("tune-mod-configs") => mod_configs::cmd_tune_mod_configs(&args[1..]),
        Some("resolve-version") => mc_resolver::cmd_resolve_version(&args[1..]),
        Some("modrinth-search") => api_client::cmd_modrinth_search(&args[1..]),
        Some("modrinth-resolve-batch") => api_client::cmd_modrinth_resolve_batch(&args[1..]),
        Some("build-diagnostics") => diagnostics_engine::cmd_build_diagnostics(&args[1..]),
        Some("ui-rank-palette") => ui_engine::cmd_ui_rank_palette(&args[1..]),
        Some("ui-filter-versions") => ui_engine::cmd_ui_filter_versions(&args[1..]),
        Some("ui-filter-mods") => ui_engine::cmd_ui_filter_mods(&args[1..]),
        Some("ui-format-console") => ui_engine::cmd_ui_format_console(&args[1..]),
        Some("ui-format-stats") => ui_engine::cmd_ui_format_stats(&args[1..]),
        _ => {
            eprintln!("Usage: astren-core <version|download-batch|ping-servers|scan-mods|verify-files|fetch-url|hash-file|hash-batch|scan-packs|scan-worlds|archive-dir|safe-extract-zip|extract-natives|dir-stats|analyze-crash|clean-cache|scan-screenshots|tune-options|system-info|check-java-installs|prune-backups|verify-dir|dedup-mods|search-logs|sha256-verify|scan-instances|parse-servers-dat>");
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_validate_safe_rel_path_blocks_traversal() {
        assert!(validate_safe_rel_path("../../etc/passwd").is_err());
        assert!(validate_safe_rel_path("/abs/path.txt").is_err());
        assert!(validate_safe_rel_path("mods\\..\\evil.jar").is_err());
        assert!(validate_safe_rel_path("").is_err());
        assert!(validate_safe_rel_path("mods/sodium-fabric.jar").is_ok());
    }

    #[test]
    fn test_parse_server_host_port_cases() {
        assert_eq!(
            parse_server_host_port("mc.hypixel.net"),
            Some(("mc.hypixel.net".to_string(), 25565))
        );
        assert_eq!(
            parse_server_host_port("play.example.com:25577"),
            Some(("play.example.com".to_string(), 25577))
        );
        assert_eq!(parse_server_host_port(""), None);
    }

    #[test]
    fn test_is_safe_png_favicon_validation() {
        assert!(is_safe_png_favicon("data:image/png;base64,iVBORw0KGgo="));
        assert!(!is_safe_png_favicon("data:image/svg+xml,<svg></svg>"));
        assert!(!is_safe_png_favicon("http://evil.example/icon.png"));
    }

    #[test]
    fn test_pack_varint_encoding() {
        assert_eq!(pack_varint(0), vec![0x00]);
        assert_eq!(pack_varint(127), vec![0x7f]);
        assert_eq!(pack_varint(128), vec![0x80, 0x01]);
        assert_eq!(pack_varint(25565), vec![0xdd, 0xc7, 0x01]);
    }

    #[test]
    fn test_is_zip_symlink_detection() {
        assert!(is_zip_symlink(Some(0o120777)));
        assert!(!is_zip_symlink(Some(0o100644)));
        assert!(!is_zip_symlink(None));
    }

    #[test]
    fn test_extract_toml_field() {
        let toml = "modId=\"sodium\"\nversion=\"0.6.0\"\n";
        assert_eq!(extract_toml_field(toml, "modId"), Some("sodium".to_string()));
        assert_eq!(extract_toml_field(toml, "version"), Some("0.6.0".to_string()));
        assert_eq!(extract_toml_field(toml, "missing"), None);
    }

    #[test]
    fn test_parse_sha256_manifest_for_file() {
        let digest = "a".repeat(64);
        let manifest = format!("{}  AstrenClient-Setup-1.0.0.exe\n", digest);
        assert_eq!(
            parse_sha256_manifest_for_file(&manifest, "AstrenClient-Setup-1.0.0.exe"),
            Some(digest)
        );
        assert_eq!(parse_sha256_manifest_for_file(&manifest, "other.exe"), None);
    }

    #[test]
    fn test_parse_servers_dat_bytes_valid_and_truncated() {
        let mut buf: Vec<u8> = Vec::new();
        buf.push(10);
        buf.extend_from_slice(&0u16.to_be_bytes());
        buf.push(9);
        buf.extend_from_slice(&7u16.to_be_bytes());
        buf.extend_from_slice(b"servers");
        buf.push(10);
        buf.extend_from_slice(&1i32.to_be_bytes());
        buf.push(8);
        buf.extend_from_slice(&4u16.to_be_bytes());
        buf.extend_from_slice(b"name");
        buf.extend_from_slice(&7u16.to_be_bytes());
        buf.extend_from_slice(b"Hypixel");
        buf.push(8);
        buf.extend_from_slice(&2u16.to_be_bytes());
        buf.extend_from_slice(b"ip");
        buf.extend_from_slice(&14u16.to_be_bytes());
        buf.extend_from_slice(b"mc.hypixel.net");
        buf.push(0);
        buf.push(0);

        let parsed = parse_servers_dat_bytes(&buf);
        assert_eq!(parsed.len(), 1);
        assert_eq!(parsed[0]["ip"], "mc.hypixel.net");
        assert_eq!(parsed[0]["name"], "Hypixel");

        assert!(parse_servers_dat_bytes(&[10, 0, 0, 9]).is_empty());
        assert!(parse_servers_dat_bytes(&[]).is_empty());
    }
}
