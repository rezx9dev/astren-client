"""Astren Boost Engine: Ultra-Fast Minecraft Core, 6 JVM Presets, 1-Click FPS Mod Suite, Mod Manager & Quick-Join."""

from __future__ import annotations

import gc
import hashlib
from collections import deque
import json
import os
import re
import shutil
import stat
import subprocess
import threading
import tempfile
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from .apis import (
    FPS_BOOST_SUITE,
    fetch_curseforge_files_batch,
    fetch_mojang_versions,
    resolve_modrinth_latest_file,
    resolve_modrinth_version_file,
)
from .auth import AuthManager
from .config import CACHE_DIR, INSTANCES_DIR, MINECRAFT_DIR, ConfigStore, FEATURED_CRACKED_SERVERS, PARTNER_SERVERS
from .java_manager import JavaManager, recommend_java_major
from .crash_doctor import analyze_crash_log, ping_servers_batch
from .discord_rpc import parse_server_from_log_line
from .download_manager import DownloadCancelledError, DownloadManager
from .game_installer import GameInstaller
from .rust_bridge import rust_archive_dir, rust_clean_cache, rust_dedup_mods, rust_dir_stats, rust_fetch_json, rust_hash_file, rust_parse_servers_dat, rust_ping_servers, rust_prune_backups, rust_safe_extract_zip, rust_scan_instances, rust_scan_mods, rust_scan_packs, rust_scan_screenshots, rust_scan_worlds, rust_search_logs, rust_verify_dir, rust_verify_files
from .platform_utils import is_linux, is_macos, is_windows
from .skins import SkinManager
from .validators import validate_english_name, validate_server_address

from launcher.fps_optimizer import (  # noqa: F401 — modular FPS engine re-exports
    AIKAR_FLAGS,
    FPS_FLAGS,
    ASTREN_MUTE_MUSIC_MOD,
    ASTREN_MUTE_MUSIC_PACK,
    _backup_options_file,
    _dedupe_flags,
    _detect_nvidia_driver_major,
    _write_text_atomic,
    apply_safe_game_optimizations,
    build_linux_launch_env_and_cmd,
    build_macos_launch_env_and_cmd,
    build_optimized_jvm_args,
    compute_chunk_builder_threads,
    configure_macos_launch_env,
    configure_windows_gpu_and_fullscreen,
    set_windows_high_res_timer,
    apply_graphics_api_preference,
    check_renderer_mod_status,
    ensure_baseline_fps_options,
    ensure_high_fps_options,
    ensure_linux_mouse_fix,
    ensure_music_muted_lock,
    fix_fullscreen_fps_cap,
    get_fps_optimization_summary,
    probe_java_runtime,
    validate_and_filter_jvm_flags,
    migrate_dynamic_fps_power_states,
    restore_options_backup,
    tune_performance_mod_configs,
)

EventEmitter = Callable[[str, dict[str, Any]], None]


_SENSITIVE_RE = re.compile(r"(--(?:accessToken|uuid|clientId|xuid)\s+\S+|Bearer\s+[A-Za-z0-9._-]+)")


def _sanitize_log_line(line: str) -> str:
    """Redact sensitive tokens, UUIDs, and local home directory paths from UI console logs."""
    if not line:
        return ""
    masked = _SENSITIVE_RE.sub(lambda m: m.group(0).split()[0] + " [REDACTED]", line)
    home_str = str(Path.home())
    if home_str and len(home_str) > 3:
        masked = masked.replace(home_str, "~")
    return masked


def _has_borderless_mod(mods_dir: Path) -> bool:
    """Return True if a borderless-fullscreen mod (Borderless Mining or Cubes Without Borders) is installed."""
    if is_macos() or not mods_dir.is_dir():
        return False
    tokens = ("borderless", "cubes-without-borders", "cubeswithoutborders")
    return any(
        any(tok in p.name.lower().replace("_", "-") for tok in tokens)
        for p in mods_dir.glob("*.jar")
    )


def _quarantine_unstable_fps_mods(mods_dir: Path) -> list[str]:
    """Disable legacy v2.3 mods known to cause crashes, mixin conflicts, or 20/60 FPS locks."""
    if not mods_dir.is_dir():
        return []
    bad_prefixes = ("exordium", "nvidium", "cull-leaves", "cullleaves", "dynamic-fps", "dynamicfps", "fpsreducer", "fps-reducer", "adaptive-vsync")
    if is_macos():
        bad_prefixes = (*bad_prefixes, "cubes-without-borders", "cubeswithoutborders")
    disabled: list[str] = []
    for jar in sorted(mods_dir.glob("*.jar")):
        low = jar.name.lower()
        if any(low.startswith(pref) or f"-{pref}" in low for pref in bad_prefixes):
            target = jar.with_name(jar.name + ".disabled")
            try:
                if target.exists():
                    target.unlink()
                jar.rename(target)
                disabled.append(jar.name)
            except OSError:
                continue
    return disabled


def _quarantine_encrypting_hang_mods(mods_dir: Path) -> list[str]:
    """Disable legacy client-side Krypton JARs known to hang multiplayer 'Encrypting...' handshakes."""
    disabled: list[str] = []
    if not mods_dir.is_dir():
        return disabled
    for jar in sorted(mods_dir.glob("*.jar")):
        low = jar.name.lower()
        if low.startswith("krypton") or "-krypton" in low or "_krypton" in low:
            target = jar.with_name(jar.name + ".disabled")
            try:
                if target.exists():
                    jar.unlink(missing_ok=True)
                else:
                    jar.rename(target)
                disabled.append(jar.name)
            except OSError:
                pass
    return disabled


def _mll():
    import minecraft_launcher_lib as mll

    return mll


def _scan_installed_version_ids(minecraft_dir: Path) -> set[str]:
    versions_dir = minecraft_dir / "versions"
    if not versions_dir.is_dir():
        return set()
    found: set[str] = set()
    try:
        with os.scandir(versions_dir) as it:
            for entry in it:
                if entry.is_dir() and os.path.isfile(os.path.join(entry.path, f"{entry.name}.json")):
                    found.add(entry.name)
    except OSError:
        return set()
    return found


MIN_SUPPORTED_MC_VERSION = "1.20"

CURATED_MC_VERSIONS: list[dict[str, str]] = [
    {"id": "26.4", "type": "release", "releaseTime": "2026-12-01T00:00:00+00:00", "tag": "Next-Gen"},
    {"id": "26.3", "type": "release", "releaseTime": "2026-09-15T00:00:00+00:00", "tag": "Next-Gen"},
    {"id": "26.2", "type": "release", "releaseTime": "2026-06-15T00:00:00+00:00", "tag": "Next-Gen"},
    {"id": "26.1", "type": "release", "releaseTime": "2026-03-24T00:00:00+00:00", "tag": "Next-Gen"},
    {"id": "1.21.11", "type": "release", "releaseTime": "2025-12-03T00:00:00+00:00", "tag": "1.21 Latest"},
    {"id": "1.21.5", "type": "release", "releaseTime": "2025-03-25T00:00:00+00:00", "tag": "Modern"},
    {"id": "1.21.4", "type": "release", "releaseTime": "2024-12-03T00:00:00+00:00", "tag": "LTS Modded"},
    {"id": "1.21.1", "type": "release", "releaseTime": "2024-08-08T00:00:00+00:00", "tag": "Modpacks"},
    {"id": "1.20.6", "type": "release", "releaseTime": "2024-04-29T00:00:00+00:00", "tag": ""},
    {"id": "1.20.4", "type": "release", "releaseTime": "2023-12-07T00:00:00+00:00", "tag": "SMP"},
    {"id": "1.20.1", "type": "release", "releaseTime": "2023-06-12T00:00:00+00:00", "tag": "Modding Gold"},
]


def is_supported_mc_version(mc_version: str) -> bool:
    """Return True only for Minecraft 1.20.0+ (including 1.20.x, 1.21.x, 26.x+, and 23w12a+ snapshots)."""
    v = (mc_version or "").strip()
    if not v:
        return False
    m = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?", v)
    if m:
        major, minor = int(m.group(1)), int(m.group(2))
        return major >= 26 or (major == 1 and minor >= 20)
    m_snap = re.match(r"^(\d{2})w(\d{2})", v)
    if m_snap:
        yr, wk = int(m_snap.group(1)), int(m_snap.group(2))
        return yr > 23 or (yr == 23 and wk >= 12)
    return False
_CURATED_TAGS = {item["id"]: item["tag"] for item in CURATED_MC_VERSIONS if item.get("tag")}


def classify_mc_version(mc_version: str) -> dict[str, Any]:
    """Return era, recommended Java major, and supported mod loaders for MC 1.20+ (1.20.0 to 26.4+)."""
    v = (mc_version or "").strip()
    supported = is_supported_mc_version(v)
    java_major = recommend_java_major(v)
    era = "unsupported"
    loaders: list[str] = []

    if supported:
        m = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?", v)
        if m:
            major = int(m.group(1))
            minor = int(m.group(2))
            patch = int(m.group(3) or 0)
            if major >= 26:
                era = "nextgen"
                loaders = ["vanilla", "fabric", "neoforge", "forge", "quilt"]
            elif major == 1 and minor >= 20:
                era = "modern"
                loaders = ["vanilla", "fabric", "neoforge", "forge", "quilt"] if (minor > 20 or patch >= 1) else ["vanilla", "fabric", "forge", "quilt"]
        else:
            m_snap = re.match(r"^(\d{2})w", v)
            if m_snap:
                yr = int(m_snap.group(1))
                era = "nextgen" if yr >= 26 else "modern"
                loaders = ["vanilla", "fabric", "neoforge", "quilt"]

    return {
        "supported": supported,
        "era": era,
        "recommended_java": java_major,
        "supported_loaders": loaders,
        "quick_play": _supports_quick_play(v) if supported else False,
        "popular_tag": _CURATED_TAGS.get(v, ""),
    }




ASTREN_ULTRA_G1_FLAGS = [
    "-XX:+UnlockExperimentalVMOptions",
    "-XX:+UseG1GC",
    "-XX:+ParallelRefProcEnabled",
    "-XX:+AlwaysPreTouch",
    "-XX:+DisableExplicitGC",
    "-XX:+UseStringDeduplication",
    "-XX:+PerfDisableSharedMem",
    "-Dfml.earlyprogresswindow=false",
    "-Dorg.lwjgl.opengl.Display.allowSoftwareOpenGL=false",
    "-XX:MaxGCPauseMillis=25",
    "-XX:G1NewSizePercent=25",
    "-XX:G1MaxNewSizePercent=40",
    "-XX:G1HeapRegionSize=16M",
    "-XX:G1ReservePercent=15",
    "-XX:InitiatingHeapOccupancyPercent=20",
    "-XX:G1MixedGCCountTarget=4",
    "-XX:SurvivorRatio=32",
]


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.strip().lower()).strip("-")
    return slug or f"instance-{int(time.time())}"


def _supports_quick_play(mc_version: str) -> bool:
    """Minecraft 1.20+ supports --quickPlayMultiplayer host:port; older versions use --server / --port."""
    m = re.match(r"^(\d+)\.(\d+)", (mc_version or "").strip())
    if not m:
        return True
    major, minor = int(m.group(1)), int(m.group(2))
    return major >= 2 or (major == 1 and minor >= 20)











def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    """Extract a ZIP archive safely, rejecting path traversal, absolute paths, and symlinks."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    if rust_safe_extract_zip(zip_path, dest_dir) is not None:
        return
    root = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        for info in infos:
            name = info.filename.replace("\\", "/")
            parts = Path(name).parts
            if not parts or name.startswith("/") or ".." in parts or ":" in parts[0]:
                raise ValueError(f"Unsafe archive entry path: {info.filename}")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError(f"Archive contains unsupported symbolic link: {info.filename}")
            target = (root / Path(*parts)).resolve()
            if not target.is_relative_to(root):
                raise ValueError(f"Archive entry escapes target directory: {info.filename}")
        for info in infos:
            name = info.filename.replace("\\", "/")
            parts = Path(name).parts
            target = root / Path(*parts)
            if info.is_dir() or name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src_f, target.open("wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f)




def _valid_downloaded_mod(path: Path, expected_sha1: str = "") -> bool:
    """Only report an existing, readable JAR as installed after verification."""
    try:
        if not path.is_file() or not zipfile.is_zipfile(path):
            return False
        if expected_sha1:
            rust_h = rust_hash_file(path)
            if rust_h and rust_h.get("sha1"):
                return str(rust_h["sha1"]).lower() == expected_sha1.lower()
            digest = hashlib.sha1()
            with path.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
            return digest.hexdigest().lower() == expected_sha1.lower()
        return True
    except OSError:
        return False


INTERNAL_MOD_FILENAME = "astrenclient-core-internal.jar"


def _is_internal_obsidian_mod(filename: str) -> bool:
    low = (filename or "").strip().lower()
    return low in (
        INTERNAL_MOD_FILENAME,
        f"{INTERNAL_MOD_FILENAME}.disabled",
        ASTREN_MUTE_MUSIC_MOD,
        f"{ASTREN_MUTE_MUSIC_MOD}.disabled",
    )


def supports_obsidian_internal_mod(mc_version: str, loader: str) -> bool:
    """Return True for all modded loaders (Fabric, Quilt, Forge, NeoForge) across all supported MC versions (excluding Vanilla)."""
    ldr = (loader or "vanilla").strip().lower()
    if ldr not in ("fabric", "quilt", "forge", "neoforge"):
        return False
    version = (mc_version or "").strip()
    match = re.match(r"^(\d+)\.(\d+)", version)
    if match:
        major, minor = map(int, match.groups())
        return major > 1 or (major == 1 and minor >= 20)
    snapshot = re.match(r"^(\d{2})w\d{2}", version)
    return bool(snapshot and int(snapshot.group(1)) >= 24)


def read_obsidian_telemetry(game_dir: Path) -> dict[str, Any]:
    """Read live telemetry written by AstrenClient internal core mod."""
    tele_path = Path(game_dir) / "astren-telemetry.json"
    if not tele_path.is_file():
        return {"present": False, "live": False}
    try:
        data = json.loads(tele_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"present": False, "live": False}
        updated_ms = int(data.get("updated_at_ms", 0) or 0)
        age_sec = max(0.0, (time.time() * 1000.0 - updated_ms) / 1000.0) if updated_ms else 9999.0
        is_live = data.get("status") == "running" and age_sec < 20.0
        data["present"] = True
        data["live"] = is_live
        data["age_sec"] = round(age_sec, 1)
        return data
    except Exception:
        return {"present": False, "live": False}




def _detect_mrpack_loader(mrpack_path: Path) -> str:
    """Inspect modrinth.index.json inside a .mrpack to detect its true mod loader."""
    try:
        with zipfile.ZipFile(mrpack_path, "r") as zf:
            if "modrinth.index.json" in zf.namelist():
                idx = json.loads(zf.read("modrinth.index.json").decode("utf-8"))
                deps = idx.get("dependencies", {})
                if "fabric-loader" in deps:
                    return "fabric"
                if "quilt-loader" in deps:
                    return "quilt"
                if "neoforge" in deps:
                    return "neoforge"
                if "forge" in deps:
                    return "forge"
    except Exception:
        pass
    return "fabric"











class LauncherEngine:
    """Core Astren Client engine: versions, modpacks, mods manager, FPS boost suite, and process runner."""

    def __init__(
        self,
        config: ConfigStore,
        auth: AuthManager,
        java_mgr: JavaManager,
        skins: SkinManager | None = None,
        emit: EventEmitter | None = None,
    ) -> None:
        self._config = config
        self._auth = auth
        self._java = java_mgr
        self._skins = skins
        self._emit = emit or (lambda _ev, _payload: None)
        self._active_process: subprocess.Popen[str] | None = None
        self._overlay_process: subprocess.Popen[Any] | None = None
        self._busy_lock = threading.Lock()
        self._launch_lock = threading.Lock()
        self._versions_cache: dict[str, Any] | None = None
        self._versions_cache_ts: float = 0.0
        net_cfg = self._config.get("network") or {}
        init_workers = int(net_cfg.get("parallel_connections", 8) or 8)
        self.downloads = DownloadManager(
            default_workers=init_workers,
            on_update=lambda st: self._emit("downloads_update", st),
        )
        self._ensure_default_instance()

    def _log(self, message: str, level: str = "info") -> None:
        self._emit("log", {"message": message, "level": level, "ts": time.strftime("%H:%M:%S")})

    def _progress(self, stage: str, current: int, total: int, task_id: str = "") -> None:
        emit = getattr(self, "_emit", None)
        if not callable(emit):
            return
        pct = int((current / total) * 100) if total > 0 else 0
        emit(
            "progress",
            {"stage": stage, "current": current, "total": total, "percent": min(100, max(0, pct)), "task_id": task_id},
        )

    def _ensure_default_instance(self) -> None:
        instances = self._config.get("instances", [])
        if not instances:
            default_inst = {
                "id": "vanilla-latest",
                "name": "Astren Default",
                "source": "vanilla",
                "mc_version": "",
                "loader": "vanilla",
                "launch_version": "",
                "game_dir": str(MINECRAFT_DIR),
                "icon_url": "",
                "created_at": int(time.time()),
            }
            self._config.set("instances", [default_inst])
            self._config.set("selected_instance_id", "vanilla-latest")

    def get_active_instance(self) -> dict[str, Any]:
        selected_id = self._config.get("selected_instance_id", "vanilla-latest")
        instances = self.list_instances()
        inst = next((i for i in instances if i.get("id") == selected_id), None)
        if inst:
            return inst
        return instances[0] if instances else {
            "id": "vanilla-latest",
            "name": "Astren Default",
            "source": "vanilla",
            "mc_version": self._config.get("last_version", "1.21.4"),
            "loader": self._config.get("last_loader", "fabric"),
            "game_dir": str(MINECRAFT_DIR),
        }

    def get_versions(self, force_refresh: bool = False) -> dict[str, Any]:
        """Fetch supported Mojang versions (1.20.0 to 26.4+) enriched with era, Java, and loader metadata."""
        now = time.time()
        if not force_refresh and self._versions_cache is not None and (now - self._versions_cache_ts) < 120:
            return self._versions_cache

        offline = False
        try:
            manifest = fetch_mojang_versions(force_refresh=force_refresh)
        except Exception:
            offline = True
            manifest = {"latest": {}, "versions": []}

        installed_ids = _scan_installed_version_ids(MINECRAFT_DIR)
        raw_versions = list(manifest.get("versions", []))
        seen_ids = {v.get("id", "") for v in raw_versions if isinstance(v, dict)}
        # Only supplement the manifest with locally installed vanilla metadata.
        # Do not invent a latest release or offer unverified future versions.
        if offline:
            for version_id in sorted(installed_ids):
                path = MINECRAFT_DIR / "versions" / version_id / f"{version_id}.json"
                try:
                    item = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(item, dict) and not item.get("inheritsFrom") and version_id not in seen_ids:
                        raw_versions.append({"id": version_id, "type": item.get("type", "release"), "releaseTime": item.get("releaseTime", "")})
                except (OSError, ValueError):
                    continue

        versions = []
        for v in raw_versions:
            vid = v.get("id", "")
            vtype = v.get("type", "release")
            if not vid or vtype in {"old_alpha", "old_beta"} or not is_supported_mc_version(vid):
                continue
            meta = classify_mc_version(vid)
            versions.append({
                "id": vid,
                "type": v.get("type", "release"),
                "releaseTime": v.get("releaseTime", ""),
                "installed": vid in installed_ids,
                "era": meta["era"],
                "recommended_java": meta["recommended_java"],
                "supported_loaders": meta["supported_loaders"],
                "popular_tag": meta["popular_tag"],
            })

        latest = manifest.get("latest", {})
        if not self._config.get("last_version") and latest.get("release"):
            self._config.set("last_version", latest["release"])

        res = {
            "latest": latest,
            "total": len(versions),
            "versions": versions,
            "installed_ids": sorted(installed_ids),
            "offline": offline,
        }
        self._versions_cache = res
        self._versions_cache_ts = time.time()
        return res

    def list_instances(self) -> list[dict[str, Any]]:
        default_ram = int(self._config.get("java.ram_mb", 4096) or 4096)
        enriched: list[dict[str, Any]] = []
        for raw in self._config.get("instances", []):
            item = dict(raw)
            gdir = Path(item.get("game_dir") or MINECRAFT_DIR)
            mods_dir = gdir / "mods"
            mod_count = 0
            if mods_dir.is_dir():
                try:
                    with os.scandir(mods_dir) as it:
                        mod_count = sum(1 for e in it if e.is_file() and e.name.endswith(".jar"))
                except OSError:
                    mod_count = 0
            item["mod_count"] = mod_count
            item["ram_mb"] = int(item.get("ram_mb") or default_ram)
            enriched.append(item)
        return enriched

    def create_instance(self, name: str, mc_version: str, loader: str = "fabric") -> dict[str, Any]:
        if not is_supported_mc_version(mc_version):
            raise ValueError(f"Astren Client supports Minecraft 1.20+ only (received {mc_version}).")
        clean_name = validate_english_name(name, label="Profile name")
        slug = _slugify(clean_name)
        INSTANCES_DIR.mkdir(parents=True, exist_ok=True)
        existing_ids = {str(i.get("id", "")) for i in self.list_instances()}
        candidate = slug
        counter = 2
        while (INSTANCES_DIR / candidate).exists() or f"custom-{candidate}" in existing_ids:
            candidate = f"{slug}-{counter}"
            counter += 1
        inst_dir = INSTANCES_DIR / candidate
        inst_dir.mkdir()
        inst = {
            "id": f"custom-{candidate}",
            "name": clean_name,
            "source": loader or "vanilla",
            "mc_version": mc_version,
            "loader": loader or "vanilla",
            "launch_version": "",
            "game_dir": str(inst_dir),
            "icon_url": "",
            "created_at": int(time.time()),
        }
        self._save_instance(inst)
        return inst

    def update_instance(self, instance_id: str, mc_version: str | None = None, loader: str | None = None) -> dict[str, Any]:
        instances = self.list_instances()
        inst = next((i for i in instances if i.get("id") == instance_id), None)
        if not inst:
            raise ValueError("Profile not found")
        changed = False
        if mc_version and mc_version != inst.get("mc_version"):
            if not is_supported_mc_version(mc_version):
                raise ValueError(f"Astren Client supports Minecraft 1.20+ only (received {mc_version}).")
            inst["mc_version"] = mc_version
            changed = True
        if loader and loader != inst.get("loader"):
            inst["loader"] = loader
            if inst.get("source") not in ("modrinth", "curseforge"):
                inst["source"] = loader
            changed = True
        if changed:
            inst["launch_version"] = ""
            self._save_instance(inst)
        return inst

    def select_instance(self, instance_id: str) -> dict[str, Any]:
        instances = self.list_instances()
        inst = next((i for i in instances if i.get("id") == instance_id), None)
        if not inst:
            raise ValueError("Profile not found")
        self._config.set("selected_instance_id", instance_id)
        if inst.get("mc_version"):
            self._config.set("last_version", inst["mc_version"])
        if inst.get("loader"):
            self._config.set("last_loader", inst["loader"])
        return inst

    def copy_instance(self, instance_id: str) -> dict[str, Any]:
        instances = self.list_instances()
        src = next((i for i in instances if i.get("id") == instance_id), None)
        if not src:
            raise ValueError("Profile not found.")
        source_dir = Path(src.get("game_dir") or MINECRAFT_DIR).resolve()
        allowed_root = INSTANCES_DIR.resolve()
        if source_dir != MINECRAFT_DIR.resolve() and allowed_root not in source_dir.parents:
            raise ValueError("This profile is outside the managed instance directory and cannot be copied automatically.")
        if not source_dir.is_dir():
            raise FileNotFoundError("Profile folder not found.")
        INSTANCES_DIR.mkdir(parents=True, exist_ok=True)
        suffix = uuid.uuid4().hex[:8]
        new_id = f"{src['id']}-copy-{suffix}"
        new_dir = INSTANCES_DIR / _slugify(new_id)
        shutil.copytree(source_dir, new_dir)
        copy_inst = dict(src)
        copy_inst["id"] = new_id
        copy_inst["name"] = f"{src['name']} Copy {suffix}"[:32]
        copy_inst["game_dir"] = str(new_dir)
        copy_inst["created_at"] = int(time.time())
        self._save_instance(copy_inst)
        return copy_inst

    def delete_instance(self, instance_id: str) -> list[dict[str, Any]]:
        if instance_id == "vanilla-latest":
            raise ValueError("Default profile cannot be deleted.")
        instances = self.list_instances()
        target = next((i for i in instances if i.get("id") == instance_id), None)
        if not target:
            raise ValueError("Profile not found.")
        remaining = [i for i in instances if i.get("id") != instance_id]
        if target.get("game_dir"):
            target_path = Path(target["game_dir"]).resolve()
            root = INSTANCES_DIR.resolve()
            # Do not delete the instance root, shared directories, or external paths.
            other_paths = (Path(i.get("game_dir") or MINECRAFT_DIR).resolve() for i in remaining)
            shared = any(path == target_path or target_path in path.parents for path in other_paths)
            if root in target_path.parents and not shared and target_path.is_dir():
                shutil.rmtree(target_path)
        self._config.set("instances", remaining)
        if self._config.get("selected_instance_id") == instance_id:
            self._config.set("selected_instance_id", remaining[0]["id"] if remaining else "vanilla-latest")
        return remaining

    # --- Per-Instance Installed Mods Manager (Better than Lunar Client!) ---
    def _read_jar_mod_meta(self, jar_path: Path, fallback_name: str) -> dict[str, str]:
        """Extract real mod name, version, description, and embedded PNG/JPG icon from a .jar archive (cached)."""
        import base64
        import re as _re
        import zipfile as _zf

        try:
            st = jar_path.stat()
            cache_key = (str(jar_path), st.st_mtime_ns, st.st_size)
        except OSError:
            return {"mod_id": "", "name": fallback_name, "version": "", "description": "", "icon_data": ""}

        if not hasattr(self, "_mod_meta_cache"):
            self._mod_meta_cache: dict[tuple[str, int, int], dict[str, str]] = {}
        cached = self._mod_meta_cache.get(cache_key)
        if cached is not None:
            return cached

        meta = {"mod_id": "", "name": fallback_name, "version": "", "description": "", "icon_data": ""}
        icon_candidates: list[str] = []
        try:
            with _zf.ZipFile(jar_path, "r") as zf:
                names = set(zf.namelist())
                if "fabric.mod.json" in names:
                    try:
                        data = json.loads(zf.read("fabric.mod.json").decode("utf-8", errors="replace"))
                        if isinstance(data, dict):
                            if data.get("id"):
                                meta["mod_id"] = str(data["id"]).strip().lower()
                            if data.get("name"):
                                meta["name"] = str(data["name"]).strip()
                            if data.get("version"):
                                meta["version"] = str(data["version"]).strip()
                            if data.get("description"):
                                meta["description"] = str(data["description"]).strip()[:140]
                            ic = data.get("icon")
                            if isinstance(ic, str) and ic.strip():
                                icon_candidates.append(ic.strip().lstrip("/"))
                            elif isinstance(ic, dict) and ic:
                                for _, v in sorted(ic.items(), key=lambda kv: str(kv[0]), reverse=True):
                                    if isinstance(v, str) and v.strip():
                                        icon_candidates.append(v.strip().lstrip("/"))
                    except Exception:
                        pass
                elif "quilt.mod.json" in names:
                    try:
                        data = json.loads(zf.read("quilt.mod.json").decode("utf-8", errors="replace"))
                        ql = data.get("quilt_loader") or {}
                        md = ql.get("metadata") or {}
                        if ql.get("id"):
                            meta["mod_id"] = str(ql["id"]).strip().lower()
                        if md.get("name"):
                            meta["name"] = str(md["name"]).strip()
                        if ql.get("version"):
                            meta["version"] = str(ql["version"]).strip()
                        if md.get("description"):
                            meta["description"] = str(md["description"]).strip()[:140]
                        ic = md.get("icon")
                        if isinstance(ic, str) and ic.strip():
                            icon_candidates.append(ic.strip().lstrip("/"))
                    except Exception:
                        pass
                else:
                    for toml_name in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                        if toml_name in names:
                            try:
                                txt = zf.read(toml_name).decode("utf-8", errors="replace")
                                m_id = _re.search(r'modId\s*=\s*"([^"]+)"', txt)
                                if m_id:
                                    meta["mod_id"] = m_id.group(1).strip().lower()
                                m_name = _re.search(r'displayName\s*=\s*"([^"]+)"', txt)
                                m_ver = _re.search(r'version\s*=\s*"([^"]+)"', txt)
                                m_logo = _re.search(r'logoFile\s*=\s*"([^"]+)"', txt)
                                if m_name:
                                    meta["name"] = m_name.group(1).strip()
                                if m_ver and "${" not in m_ver.group(1):
                                    meta["version"] = m_ver.group(1).strip()
                                if m_logo:
                                    icon_candidates.append(m_logo.group(1).strip().lstrip("/"))
                            except Exception:
                                pass
                            break

                for extra in ("icon.png", "logo.png", "pack.png"):
                    if extra in names and extra not in icon_candidates:
                        icon_candidates.append(extra)

                for cand in icon_candidates:
                    if cand in names:
                        raw_bytes = zf.read(cand)
                        if 64 <= len(raw_bytes) <= 131072:
                            ext = cand.rsplit(".", 1)[-1].lower() if "." in cand else "png"
                            mime = "image/jpeg" if ext in ("jpg", "jpeg") else ("image/webp" if ext == "webp" else "image/png")
                            meta["icon_data"] = f"data:{mime};base64," + base64.b64encode(raw_bytes).decode("ascii")
                            break
        except Exception:
            pass

        if len(self._mod_meta_cache) > 512:
            self._mod_meta_cache.clear()
        self._mod_meta_cache[cache_key] = meta
        return meta

    _CONFLICT_MOD_GROUPS: tuple[set[str], ...] = (
        {"sodium", "embeddium", "rubidium"},
        {"lithium", "radium", "canary"},
    )

    def _mods_manifest_path(self, mods_dir: Path) -> Path:
        return mods_dir / ".obsidian_mods.json"

    def _load_mods_manifest(self, mods_dir: Path) -> dict[str, dict[str, Any]]:
        p = self._mods_manifest_path(mods_dir)
        if not p.is_file():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_mods_manifest(self, mods_dir: Path, manifest: dict[str, dict[str, Any]]) -> None:
        try:
            mods_dir.mkdir(parents=True, exist_ok=True)
            self._mods_manifest_path(mods_dir).write_text(
                json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            pass

    def _record_mod_provenance(
        self,
        mods_dir: Path,
        filename: str,
        *,
        source: str,
        project_id: str = "",
        slug: str = "",
        version_id: str = "",
        version_number: str = "",
        mod_id: str = "",
    ) -> list[str]:
        """Deduplicate older/conflicting jars of the same mod and save launcher provenance."""
        jar_path = mods_dir / filename
        detected_id = mod_id.strip().lower()
        if not detected_id and jar_path.is_file():
            detected_id = self._read_jar_mod_meta(jar_path, filename).get("mod_id", "").strip().lower()

        removed = self._deduplicate_mod_in_dir(
            mods_dir,
            keep_filename=filename,
            mod_id=detected_id,
            project_id=project_id,
            slug=slug,
        )
        manifest = self._load_mods_manifest(mods_dir)
        for rem in removed:
            manifest.pop(rem, None)
        manifest[filename] = {
            "source": source,
            "project_id": project_id,
            "slug": slug.lower() if slug else "",
            "version_id": version_id,
            "version_number": version_number,
            "mod_id": detected_id,
            "installed_at": time.strftime("%Y-%m-%d %H:%M"),
        }
        self._save_mods_manifest(mods_dir, manifest)
        return removed

    def _deduplicate_mod_in_dir(
        self,
        mods_dir: Path,
        keep_filename: str,
        *,
        mod_id: str = "",
        project_id: str = "",
        slug: str = "",
    ) -> list[str]:
        """Remove older versions or conflicting renderer jars (e.g., duplicate sodium) before/after install."""
        if not mods_dir.exists():
            return []
        manifest = self._load_mods_manifest(mods_dir)
        target_ids: set[str] = set()
        if mod_id:
            target_ids.add(mod_id.lower())
            for grp in self._CONFLICT_MOD_GROUPS:
                if mod_id.lower() in grp:
                    target_ids.update(grp)
        if slug:
            target_ids.add(slug.lower())
            for grp in self._CONFLICT_MOD_GROUPS:
                if slug.lower() in grp:
                    target_ids.update(grp)

        removed: list[str] = []
        keep_low = keep_filename.lower()
        for entry in list(mods_dir.iterdir()):
            if not entry.is_file() or _is_internal_obsidian_mod(entry.name):
                continue
            low = entry.name.lower()
            if low == keep_low or not (low.endswith(".jar") or low.endswith(".jar.disabled")):
                continue
            rec = manifest.get(entry.name) or {}
            rec_pid = str(rec.get("project_id") or "").strip()
            rec_slug = str(rec.get("slug") or "").strip().lower()
            rec_mid = str(rec.get("mod_id") or "").strip().lower()
            is_dup = False
            if project_id and rec_pid and rec_pid == project_id:
                is_dup = True
            elif target_ids and (rec_slug in target_ids or rec_mid in target_ids):
                is_dup = True
            elif target_ids:
                jar_mid = self._read_jar_mod_meta(entry, entry.name).get("mod_id", "").strip().lower()
                if jar_mid and jar_mid in target_ids:
                    is_dup = True
            if is_dup:
                try:
                    entry.unlink()
                    removed.append(entry.name)
                except OSError:
                    pass
        return removed

    def set_all_instance_mods_enabled(self, enabled: bool) -> list[dict[str, Any]]:
        """Bulk enable or disable all mods in the active profile."""
        inst = self.get_active_instance()
        mods_dir = Path(inst.get("game_dir") or MINECRAFT_DIR) / "mods"
        if not mods_dir.exists():
            return []
        manifest = self._load_mods_manifest(mods_dir)
        changed = False
        for entry in list(mods_dir.iterdir()):
            if not entry.is_file():
                continue
            if enabled and entry.name.endswith(".jar.disabled"):
                new_name = entry.name[:-9]
                entry.rename(mods_dir / new_name)
                if entry.name in manifest:
                    manifest[new_name] = manifest.pop(entry.name)
                changed = True
            elif not enabled and entry.name.endswith(".jar"):
                new_name = entry.name + ".disabled"
                entry.rename(mods_dir / new_name)
                if entry.name in manifest:
                    manifest[new_name] = manifest.pop(entry.name)
                changed = True
        if changed:
            self._save_mods_manifest(mods_dir, manifest)
        return self.list_instance_mods()

    def check_instance_mod_updates(self) -> dict[str, dict[str, Any]]:
        """Check Modrinth for newer compatible builds of installed mods in the active profile."""
        inst = self.get_active_instance()
        target_mc = (inst.get("mc_version") or self._config.get("last_version") or "1.21.4").strip()
        target_loader = (inst.get("loader") or self._config.get("last_loader") or "fabric").strip().lower()
        if target_loader in ("", "vanilla"):
            target_loader = "fabric"
        mr_key = self._config.get("api_keys.modrinth_api_key", "")
        mods = self.list_instance_mods()
        updates: dict[str, dict[str, Any]] = {}

        def _check_one(mod: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
            pid = (mod.get("project_id") or mod.get("slug") or mod.get("mod_id") or "").strip()
            if not pid:
                return mod["filename"], None
            try:
                latest = resolve_modrinth_latest_file(pid, target_mc, target_loader, api_key=mr_key)
                if not latest:
                    return mod["filename"], None
                cur_vid = str(mod.get("version_id") or "").strip()
                cur_ver = str(mod.get("version") or "").strip()
                lat_vid = str(latest.get("version_id") or "").strip()
                lat_ver = str(latest.get("version_number") or "").strip()
                lat_file = Path(str(latest.get("filename") or "")).name
                cur_base = mod["filename"][:-9] if mod["filename"].endswith(".disabled") else mod["filename"]
                is_outdated = False
                if cur_vid and lat_vid and cur_vid != lat_vid:
                    is_outdated = True
                elif lat_file and cur_base.lower() != lat_file.lower() and (not cur_ver or (lat_ver and cur_ver != lat_ver)):
                    is_outdated = True
                return mod["filename"], {
                    "update_available": is_outdated,
                    "project_id": latest.get("project_id") or pid,
                    "latest_version_id": lat_vid,
                    "latest_version_number": lat_ver,
                    "latest_filename": lat_file,
                    "download_url": latest.get("download_url", ""),
                }
            except Exception:
                return mod["filename"], None

        with ThreadPoolExecutor(max_workers=min(8, max(1, len(mods)))) as pool:
            for fname, info in pool.map(_check_one, mods):
                if info:
                    updates[fname] = info
        return updates

    def list_instance_mods(self) -> list[dict[str, Any]]:
        inst = self.get_active_instance()
        mods_dir = Path(inst.get("game_dir") or MINECRAFT_DIR) / "mods"
        if not mods_dir.exists():
            return []
        manifest = self._load_mods_manifest(mods_dir)
        rust_mods = rust_scan_mods(mods_dir)
        if rust_mods is not None:
            rust_mods = [rm for rm in rust_mods if not _is_internal_obsidian_mod(str(rm.get("filename") or ""))]
            for rm in rust_mods:
                fn = str(rm.get("filename") or "")
                prov = manifest.get(fn) or {}
                src_tag = str(prov.get("source") or "manual")
                rm.setdefault("mod_id", str(prov.get("mod_id") or ""))
                rm["source"] = src_tag
                rm["installed_by_launcher"] = src_tag in ("fps_suite", "modhub", "imported")
                rm["project_id"] = str(prov.get("project_id") or "")
                rm["slug"] = str(prov.get("slug") or "")
                rm["version_id"] = str(prov.get("version_id") or "")
                rm["installed_at"] = str(prov.get("installed_at") or "")
            return rust_mods
        result: list[dict[str, Any]] = []
        entries = sorted((Path(de.path) for de in os.scandir(mods_dir) if de.is_file()), key=lambda p: p.name.lower())
        for entry in entries:
            if _is_internal_obsidian_mod(entry.name):
                continue
            low = entry.name.lower()
            if low.endswith(".jar"):
                enabled = True
                display = entry.name[:-4]
            elif low.endswith(".jar.disabled"):
                enabled = False
                display = entry.name[:-13]
            else:
                continue
            try:
                size_kb = round(entry.stat().st_size / 1024, 1)
            except OSError:
                size_kb = 0.0
            meta = self._read_jar_mod_meta(entry, display)
            prov = manifest.get(entry.name) or manifest.get(entry.name[:-9] if entry.name.endswith(".disabled") else entry.name + ".disabled") or {}
            src_tag = str(prov.get("source") or "manual")
            result.append(
                {
                    "filename": entry.name,
                    "mod_id": meta.get("mod_id") or str(prov.get("mod_id") or ""),
                    "name": meta["name"] or display,
                    "display_name": meta["name"] or display,
                    "version": meta["version"] or str(prov.get("version_number") or ""),
                    "description": meta["description"],
                    "icon_data": meta["icon_data"],
                    "source": src_tag,
                    "installed_by_launcher": src_tag in ("fps_suite", "modhub", "imported"),
                    "project_id": str(prov.get("project_id") or ""),
                    "slug": str(prov.get("slug") or ""),
                    "version_id": str(prov.get("version_id") or ""),
                    "installed_at": str(prov.get("installed_at") or ""),
                    "enabled": enabled,
                    "size_kb": size_kb,
                }
            )
        return result

    def toggle_instance_mod(self, filename: str) -> list[dict[str, Any]]:
        inst = self.get_active_instance()
        mods_dir = Path(inst.get("game_dir") or MINECRAFT_DIR) / "mods"
        safe_name = Path(filename).name
        if _is_internal_obsidian_mod(safe_name):
            raise ValueError("AstrenClient internal core mod is required and cannot be disabled.")
        target = mods_dir / safe_name
        if not target.is_file():
            raise ValueError(f"Mod file not found: {safe_name}")
        if safe_name.endswith(".jar.disabled"):
            new_path = mods_dir / safe_name[:-9]
        elif safe_name.endswith(".jar"):
            new_path = mods_dir / f"{safe_name}.disabled"
        else:
            raise ValueError("Unsupported mod file extension.")
        if new_path.exists():
            raise ValueError(f"Cannot toggle mod: {new_path.name} already exists.")
        target.rename(new_path)
        self._log(f"{'Enabled' if new_path.name.endswith('.jar') else 'Disabled'} mod: {new_path.name}")
        return self.list_instance_mods()

    def delete_instance_mod(self, filename: str) -> list[dict[str, Any]]:
        inst = self.get_active_instance()
        mods_dir = Path(inst.get("game_dir") or MINECRAFT_DIR) / "mods"
        safe_name = Path(filename).name
        if _is_internal_obsidian_mod(safe_name):
            raise ValueError("AstrenClient internal core mod is required and cannot be removed.")
        target = mods_dir / safe_name
        if target.is_file():
            target.unlink(missing_ok=True)
            manifest = self._load_mods_manifest(mods_dir)
            if safe_name in manifest:
                manifest.pop(safe_name, None)
                self._save_mods_manifest(mods_dir, manifest)
            self._log(f"Deleted mod: {safe_name}", "warn")
        return self.list_instance_mods()


    # Known mod conflict rules against Astren Client's 28-mod FPS suite & render engines
    MOD_CONFLICT_RULES: tuple[dict[str, Any], ...] = (
        {
            "candidate_tokens": ("optifine", "optifabric"),
            "conflicts_with": (
                "sodium", "sodium-extra", "reeses-sodium-options", "immediatelyfast",
                "modernfix", "nvidium", "ebe", "enhancedblockentities", "moreculling", "vulkanmod",
            ),
            "reason_en": "OptiFine/OptiFabric replaces the renderer and crashes with Sodium-family & ModernFix mods.",
            "reason_ar": "مود OptiFine / OptiFabric يغيّر محرك الرسم بالكامل ويتعارض مع Sodium وImmediatelyFast وModernFix.",
        },
        {
            "candidate_tokens": ("vulkanmod",),
            "conflicts_with": (
                "sodium", "sodium-extra", "reeses-sodium-options", "nvidium", "iris",
                "immediatelyfast", "ebe", "enhancedblockentities", "moreculling",
                "exordium", "entityculling", "cull-leaves", "cullleaves",
            ),
            "reason_en": "VulkanMod replaces OpenGL with Vulkan and cannot run alongside Sodium/OpenGL rendering mods.",
            "reason_ar": "مود VulkanMod يستبدل OpenGL بـ Vulkan ولا يمكن تشغيله مع Sodium ومودات الرسم الخاصة بـ OpenGL.",
        },
        {
            "candidate_tokens": ("embeddium", "rubidium", "magnesium", "chlorine", "canvas"),
            "conflicts_with": ("sodium", "nvidium", "vulkanmod"),
            "reason_en": "Alternative renderer conflicts with Sodium / VulkanMod.",
            "reason_ar": "محرك رسم بديل يتعارض مباشرة مع Sodium أو VulkanMod.",
        },
        {
            "candidate_tokens": ("sodium",),
            "conflicts_with": ("vulkanmod", "embeddium", "rubidium", "optifine", "optifabric"),
            "reason_en": "Sodium conflicts with VulkanMod, Embeddium/Rubidium, or OptiFine.",
            "reason_ar": "مود Sodium يتعارض مع VulkanMod أو Embeddium أو OptiFine.",
        },
        {
            "candidate_tokens": ("iris", "oculus"),
            "conflicts_with": ("nvidium", "vulkanmod", "optifine", "optifabric"),
            "reason_en": "Iris/Oculus shaders conflict with Nvidium mesh shaders and VulkanMod.",
            "reason_ar": "مود Iris / Oculus للشيدرز يتعارض مع Nvidium وVulkanMod.",
        },
        {
            "candidate_tokens": ("starlight", "phosphor"),
            "conflicts_with": ("scalablelux",),
            "reason_en": "Both mods rewrite Minecraft's lighting engine.",
            "reason_ar": "كلا المودين يعيد كتابة محرك الإضاءة (Light Engine) ولا يعملان معًا.",
        },
        {
            "candidate_tokens": ("threadtweak", "smoothboot", "smooth-boot"),
            "conflicts_with": ("modernfix",),
            "reason_en": "Conflicts with ModernFix thread scheduling during startup.",
            "reason_ar": "يتعارض مع ModernFix في إدارة خيوط التشغيل ويسبب تقطيعًا أو كراش.",
        },
        {
            "candidate_tokens": ("c2me",),
            "conflicts_with": ("noisium", "vmp", "vmp-fabric"),
            "reason_en": "C2ME chunk threading conflicts with Noisium / VMP.",
            "reason_ar": "مود C2ME يتعارض مع Noisium وVMP في تحميل الـ Chunks.",
        },
        {
            "candidate_tokens": ("fastload",),
            "conflicts_with": ("ksyxis",),
            "reason_en": "Both mods modify spawn chunk preloading.",
            "reason_ar": "كلا المودين يعدّل تحميل الـ Spawn Chunks عند دخول العالم.",
        },
        {
            "candidate_tokens": ("lazydfu", "dashloader"),
            "conflicts_with": ("modernfix", "rrls"),
            "reason_en": "Duplicates ModernFix / RRLS startup optimization and can crash.",
            "reason_ar": "مكرر مع ModernFix وRRLS في تسريع الإقلاع وقد يسبب كراش.",
        },
        {
            "candidate_tokens": ("fpsreducer", "fps-reducer", "unfocused-cpu"),
            "conflicts_with": ("dynamic-fps", "dynamicfps"),
            "reason_en": "Both mods throttle FPS when the game window is unfocused.",
            "reason_ar": "كلا المودين يتحكم في الفريمات عند تصغير اللعبة ومكرر مع Dynamic FPS.",
        },
        {
            "candidate_tokens": ("borderless-mining", "borderlessmining"),
            "conflicts_with": ("cubes-without-borders", "cubeswithoutborders"),
            "reason_en": "Both mods provide borderless fullscreen window mode.",
            "reason_ar": "كلا المودين يوفّر وضع Borderless Fullscreen ومكرر مع Cubes Without Borders.",
        },
        {
            "candidate_tokens": ("cull-less-leaves", "culllessleaves"),
            "conflicts_with": ("cull-leaves", "cullleaves", "moreculling"),
            "reason_en": "Duplicates leaf culling already handled by Cull Leaves / MoreCulling.",
            "reason_ar": "مكرر مع Cull Leaves وMoreCulling في إخفاء أوراق الشجر.",
        },
        {
            "candidate_tokens": ("krypton",),
            "conflicts_with": (),
            "self_warning": True,
            "reason_en": "Krypton hooks Netty encryption and can freeze multiplayer login on 'Encrypting...' (e.g., Rtrix / Velocity / Sonar).",
            "reason_ar": "مود Krypton يعدّل طبقة التشفير ويسبب تعليقًا على شاشة Encrypting في سيرفرات مثل Rtrix وVelocity.",
        },
    )

    @staticmethod
    def _norm_mod_token(val: str) -> str:
        return re.sub(r"[^a-z0-9]+", "-", (val or "").strip().lower()).strip("-")

    @classmethod
    def _mod_matches_token(cls, mod_fields: tuple[str, ...], token: str) -> bool:
        tok = cls._norm_mod_token(token)
        if not tok:
            return False
        tok_compact = tok.replace("-", "")
        for raw in mod_fields:
            norm = cls._norm_mod_token(raw)
            if not norm:
                continue
            compact = norm.replace("-", "")
            if (
                norm == tok
                or norm.startswith(tok + "-")
                or f"-{tok}-" in norm
                or norm.endswith("-" + tok)
                or compact == tok_compact
                or compact.startswith(tok_compact)
            ):
                return True
        return False

    def check_mod_conflicts(
        self,
        candidate_slug: str = "",
        candidate_name: str = "",
        candidate_filename: str = "",
    ) -> dict[str, Any]:
        """Check whether installing a candidate mod conflicts with any currently enabled installed mod."""
        cand_fields = (candidate_slug, candidate_name, candidate_filename)
        installed = [m for m in self.list_instance_mods() if m.get("enabled")]
        conflicts: list[dict[str, Any]] = []
        seen_files: set[str] = set()
        warnings: list[dict[str, str]] = []

        for rule in self.MOD_CONFLICT_RULES:
            if not any(self._mod_matches_token(cand_fields, tok) for tok in rule["candidate_tokens"]):
                continue
            if rule.get("self_warning"):
                warnings.append({
                    "reason_en": rule["reason_en"],
                    "reason_ar": rule["reason_ar"],
                })
            for mod in installed:
                fn = str(mod.get("filename") or "")
                if not fn or fn in seen_files:
                    continue
                mod_fields = (
                    str(mod.get("slug") or ""),
                    str(mod.get("mod_id") or ""),
                    str(mod.get("name") or ""),
                    fn,
                )
                # Avoid flagging the exact same mod as conflicting with itself (e.g., updating Sodium)
                if any(self._mod_matches_token(mod_fields, tok) for tok in rule["candidate_tokens"]):
                    continue
                if any(self._mod_matches_token(mod_fields, ctok) for ctok in rule["conflicts_with"]):
                    seen_files.add(fn)
                    conflicts.append({
                        "filename": fn,
                        "name": str(mod.get("name") or mod.get("display_name") or fn),
                        "slug": str(mod.get("slug") or mod.get("mod_id") or ""),
                        "source": str(mod.get("source") or "manual"),
                        "reason_en": rule["reason_en"],
                        "reason_ar": rule["reason_ar"],
                    })

        return {
            "has_conflicts": bool(conflicts or warnings),
            "candidate": candidate_name or candidate_slug or candidate_filename,
            "conflicts": conflicts,
            "warnings": warnings,
        }

    def disable_conflicting_mods(self, filenames: list[str]) -> list[dict[str, Any]]:
        """Disable a list of conflicting enabled mods so the user's chosen mod can be installed cleanly."""
        for fn in filenames or []:
            safe_name = Path(str(fn)).name
            if safe_name.endswith(".jar"):
                try:
                    self.toggle_instance_mod(safe_name)
                except Exception:
                    pass
        return self.list_instance_mods()

    # --- 1-Click Pro Playstyle Packs (PvP Pro, SMP + Shaders, Potato Ultra) ---
    PLAYSTYLE_PACKS: dict[str, dict[str, Any]] = {
        "pvp_pro": {
            "title": "PvP / BedWars Pro Pack",
            "jvm_preset": "astren_ultra",
            "lite_ui": False,
            "options": {
                "bobView": "false",
                "autoJump": "false",
                "rawMouseInput": "true",
                "particles": "2",
                "entityShadows": "false",
                "enableVsync": "false",
                "maxFps": "260",
                "gamma": "5.0",
                "pauseOnLostFocus": "false",
            },
            "mods": [
                {"slug": "fabric-api", "name": "Fabric API"},
                {"slug": "sodium", "name": "Sodium"},
                {"slug": "lithium", "name": "Lithium"},
                {"slug": "ferrite-core", "name": "FerriteCore"},
                {"slug": "immediatelyfast", "name": "ImmediatelyFast"},
                {"slug": "entityculling", "name": "EntityCulling"},
                {"slug": "zoomify", "name": "Zoomify"},
                {"slug": "gamma-utils", "name": "Gamma Utils (Fullbright)"},
                {"slug": "appleskin", "name": "AppleSkin"},
                {"slug": "modmenu", "name": "Mod Menu"},
            ],
        },
        "smp_shaders": {
            "title": "SMP + Shaders Pro Pack",
            "jvm_preset": "astren_ultra",
            "lite_ui": False,
            "options": {
                "enableVsync": "false",
                "maxFps": "260",
                "rawMouseInput": "true",
                "pauseOnLostFocus": "false",
            },
            "mods": [
                {"slug": "fabric-api", "name": "Fabric API"},
                {"slug": "sodium", "name": "Sodium"},
                {"slug": "iris", "name": "Iris Shaders"},
                {"slug": "lithium", "name": "Lithium"},
                {"slug": "ferrite-core", "name": "FerriteCore"},
                {"slug": "immediatelyfast", "name": "ImmediatelyFast"},
                {"slug": "entityculling", "name": "EntityCulling"},
                {"slug": "sodium-extra", "name": "Sodium Extra"},
                {"slug": "reeses-sodium-options", "name": "Reese's Sodium Options"},
                {"slug": "lambdynamiclights", "name": "LambDynamicLights"},
                {"slug": "modmenu", "name": "Mod Menu"},
            ],
        },
        "potato_ultra": {
            "title": "Potato PC Ultra-Light Pack",
            "jvm_preset": "extreme_fps",
            "lite_ui": True,
            "options": {
                "renderDistance": "6",
                "simulationDistance": "5",
                "clouds": "false",
                "particles": "2",
                "graphicsMode": "0",
                "biomeBlendRadius": "0",
                "entityShadows": "false",
                "enableVsync": "false",
                "maxFps": "260",
                "mipmapLevels": "0",
                "pauseOnLostFocus": "false",
            },
            "mods": [
                {"slug": "sodium", "name": "Sodium"},
                {"slug": "lithium", "name": "Lithium"},
                {"slug": "ferrite-core", "name": "FerriteCore"},
                {"slug": "immediatelyfast", "name": "ImmediatelyFast"},
                {"slug": "entityculling", "name": "EntityCulling"},
                {"slug": "dynamic-fps", "name": "Dynamic FPS"},
                {"slug": "memoryleakfix", "name": "Memory Leak Fix"},
                {"slug": "badoptimizations", "name": "BadOptimizations"},
                {"slug": "clumps", "name": "Clumps"},
            ],
        },
        "vulkan_ultra": {
            "title": "Vulkan Performance Pack",
            "jvm_preset": "zgc",
            "lite_ui": False,
            "options": {
                "enableVsync": "false",
                "maxFps": "260",
                "rawMouseInput": "true",
                "entityShadows": "false",
                "clouds": "false",
                "pauseOnLostFocus": "false",
            },
            "mods": [
                {"slug": "fabric-api", "name": "Fabric API"},
                {"slug": "vulkanmod", "name": "VulkanMod (Vulkan Renderer)"},
                {"slug": "lithium", "name": "Lithium"},
                {"slug": "ferrite-core", "name": "FerriteCore"},
                {"slug": "entityculling", "name": "EntityCulling"},
                {"slug": "memoryleakfix", "name": "Memory Leak Fix"},
                {"slug": "clumps", "name": "Clumps"},
                {"slug": "dynamic-fps", "name": "Dynamic FPS"},
                {"slug": "noisium", "name": "Noisium"},
                {"slug": "scalablelux", "name": "ScalableLux"},
                {"slug": "fastquit", "name": "FastQuit"},
                {"slug": "badoptimizations", "name": "BadOptimizations"},
                {"slug": "particle-core", "name": "Particle Core"},
            ],
        },
    }

    def install_playstyle_pack(self, pack_id: str = "pvp_pro", mc_version: str = "", loader: str = "") -> dict[str, Any]:
        """Install a curated 1-click Pro Playstyle pack (mods + options.txt + JVM preset)."""
        pack = self.PLAYSTYLE_PACKS.get(pack_id)
        if not pack:
            raise ValueError(f"Unknown playstyle pack: {pack_id}")

        inst = self.get_active_instance()
        target_mc = (mc_version or inst.get("mc_version") or self._config.get("last_version") or "1.21.4").strip()
        target_loader = (loader or inst.get("loader") or self._config.get("last_loader") or "fabric").strip().lower()
        if target_loader == "vanilla":
            target_loader = "fabric"
            if inst.get("id") != "vanilla-latest" and inst.get("source") not in ("modrinth", "curseforge"):
                inst["loader"] = "fabric"
                inst["source"] = "fabric"
                inst["launch_version"] = ""
                self._save_instance(inst)
            else:
                self._config.set("last_loader", "fabric")

        game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
        mods_dir = game_dir / "mods"
        mods_dir.mkdir(parents=True, exist_ok=True)
        mr_key = self._config.get("api_keys.modrinth_api_key", "")
        workers = max(2, min(16, int(self._config.get("optimization.parallel_downloads", 12))))

        self._log(f"Installing {pack['title']} for MC {target_mc} ({target_loader})...")
        installed: list[str] = []
        skipped: list[str] = []

        def _resolve_one(spec: dict[str, str]) -> tuple[dict[str, str], dict[str, Any] | None]:
            info = resolve_modrinth_latest_file(spec["slug"], target_mc, target_loader, api_key=mr_key)
            if not info and target_loader == "quilt":
                info = resolve_modrinth_latest_file(spec["slug"], target_mc, "fabric", api_key=mr_key)
            return spec, info

        resolved: list[tuple[dict[str, str], dict[str, Any], Path]] = []
        with ThreadPoolExecutor(max_workers=min(workers, len(pack["mods"]))) as pool:
            for spec, info in pool.map(_resolve_one, pack["mods"]):
                if not info:
                    skipped.append(spec["name"])
                else:
                    dest = mods_dir / Path(info["filename"]).name
                    resolved.append((spec, info, dest))

        if resolved:
            dl_task_id = self.downloads.create_task(
                f"{pack['title']} ({len(resolved)} mods)",
                category="mods",
                stage=f"Downloading {len(resolved)} mods...",
                workers=workers,
            )
            try:
                batch_items = [
                    {
                        "url": info["download_url"],
                        "dest": str(dest),
                        "sha1": str(info.get("sha1") or ""),
                        "size": int(info.get("size") or 0),
                    }
                    for _, info, dest in resolved
                ]
                batch_result = self.downloads.download_batch_parallel(
                    dl_task_id, batch_items, workers=workers
                )
                for spec, _, dest in resolved:
                    if dest.is_file() and dest.stat().st_size > 0:
                        installed.append(spec["name"])
                    else:
                        skipped.append(spec["name"])
                if batch_result.get("cancelled"):
                    self.downloads.cancel_task(dl_task_id)
                else:
                    self.downloads.complete_task(dl_task_id, f"Installed {len(installed)} mods")
            except Exception as exc:
                self.downloads.fail_task(dl_task_id, str(exc))
                raise

        # Apply matching JVM preset & options.txt tweaks safely
        self._config.set("optimization.jvm_preset", pack["jvm_preset"])
        if pack.get("lite_ui"):
            self._config.set("ui.lite_ui", True)
        self.optimize_game_options_now(extreme=(pack_id == "potato_ultra"))

        opts_path = game_dir / "options.txt"
        existing: dict[str, str] = {}
        if opts_path.is_file():
            for line in opts_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    existing[k.strip()] = v.strip()
        for k, v in pack.get("options", {}).items():
            existing[k] = v
        _write_text_atomic(opts_path, "\n".join(f"{k}:{v}" for k, v in existing.items()) + "\n")

        self._log(f"{pack['title']} ready: {len(installed)} installed, {len(skipped)} skipped.", "success")
        return {
            "pack_id": pack_id,
            "title": pack["title"],
            "installed": installed,
            "skipped": skipped,
            "mc_version": target_mc,
            "loader": target_loader,
            "jvm_preset": pack["jvm_preset"],
        }

    # --- 1-Click FPS Boost Mod Suite Installer (Sodium + Lithium + FerriteCore + EntityCulling + ImmediatelyFast + ModernFix) ---
    def install_fps_boost_suite(self, mc_version: str = "", loader: str = "", mode: str = "full") -> dict[str, Any]:
        """Auto-install the curated open-source FPS Boost mod suite from Modrinth in parallel."""
        inst = self.get_active_instance()
        target_mc = (mc_version or inst.get("mc_version") or self._config.get("last_version") or "1.21.4").strip()
        target_loader = (loader or inst.get("loader") or self._config.get("last_loader") or "fabric").strip().lower()
        if target_loader == "vanilla":
            target_loader = "fabric"
            if inst.get("id") != "vanilla-latest" and inst.get("source") not in ("modrinth", "curseforge"):
                inst["loader"] = "fabric"
                inst["source"] = "fabric"
                inst["launch_version"] = ""
                self._save_instance(inst)
            else:
                self._config.set("last_loader", "fabric")

        game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
        mods_dir = game_dir / "mods"
        mods_dir.mkdir(parents=True, exist_ok=True)
        mr_key = self._config.get("api_keys.modrinth_api_key", "")
        workers = max(2, min(16, int(self._config.get("optimization.parallel_downloads", 12))))

        self._log(f"Resolving Astren FPS Boost Suite for MC {target_mc} ({target_loader})...")
        installed: list[str] = []
        skipped: list[str] = []

        def _resolve_one(spec: dict[str, str]) -> tuple[dict[str, str], dict[str, Any] | None]:
            info = resolve_modrinth_latest_file(spec["slug"], target_mc, target_loader, api_key=mr_key)
            if not info and target_loader == "quilt":
                info = resolve_modrinth_latest_file(spec["slug"], target_mc, "fabric", api_key=mr_key)
            if not info and spec.get("fallback_slug"):
                info = resolve_modrinth_latest_file(spec["fallback_slug"], target_mc, target_loader, api_key=mr_key)
            return spec, info

        resolved: list[tuple[dict[str, str], dict[str, Any], Path]] = []
        from .hardware_tuner import detect_gpu_info
        _gpu_vendor = detect_gpu_info().get("vendor", "unknown")
        _cpu_cores = os.cpu_count() or 4
        _mode = (mode or "full").strip().lower()
        active_suite = [
            s for s in FPS_BOOST_SUITE
            if (not s.get("gpu_vendor") or s.get("gpu_vendor") == _gpu_vendor)
            and not (is_macos() and s.get("skip_os") == "macos")
            and int(s.get("min_cores") or 0) <= _cpu_cores
            and (_mode != "core" or s.get("tier") == "core")
        ]
        seen_project_ids: set[str] = set()
        seen_filenames: set[str] = set()
        with ThreadPoolExecutor(max_workers=min(workers, max(1, len(active_suite)))) as pool:
            for spec, info in pool.map(_resolve_one, active_suite):
                if not info:
                    skipped.append(spec["name"])
                    self._log(f"FPS Boost: skipped {spec['name']} (No compatible build)", "warn")
                else:
                    dest = mods_dir / Path(info["filename"]).name
                    resolved.append((spec, info, dest))
                    if info.get("project_id"):
                        seen_project_ids.add(str(info["project_id"]))
                    seen_filenames.add(dest.name.lower())

        # Resolve required Modrinth dependencies (e.g. Fabric API / Cloth Config / Architectury)
        pending_deps: list[dict[str, Any]] = []
        for _, info, _ in list(resolved):
            for dep in (info.get("dependencies") or []):
                if isinstance(dep, dict) and dep.get("dependency_type") == "required":
                    dep_pid = str(dep.get("project_id") or "").strip()
                    dep_vid = str(dep.get("version_id") or "").strip()
                    if dep_pid and dep_pid not in seen_project_ids:
                        seen_project_ids.add(dep_pid)
                        pending_deps.append({"project_id": dep_pid, "version_id": dep_vid})

        for dep in pending_deps:
            dep_info = None
            if dep["version_id"]:
                dep_info = resolve_modrinth_version_file(dep["version_id"], target_mc, target_loader, api_key=mr_key)
            if not dep_info and dep["project_id"]:
                dep_info = resolve_modrinth_latest_file(dep["project_id"], target_mc, target_loader, api_key=mr_key)
                if not dep_info and target_loader == "quilt":
                    dep_info = resolve_modrinth_latest_file(dep["project_id"], target_mc, "fabric", api_key=mr_key)
            if dep_info and dep_info.get("filename"):
                dep_dest = mods_dir / Path(dep_info["filename"]).name
                if dep_dest.name.lower() not in seen_filenames:
                    seen_filenames.add(dep_dest.name.lower())
                    dep_spec = {"slug": dep["project_id"], "name": f"Dependency ({dep_info.get('name') or dep['project_id']})"}
                    resolved.append((dep_spec, dep_info, dep_dest))

        failed: list[str] = []
        if resolved:
            dl_task_id = self.downloads.create_task(
                f"Astren FPS Suite ({len(resolved)} mods)",
                category="mods",
                stage=f"Downloading {len(resolved)} FPS mods...",
                workers=workers,
            )
            try:
                batch_items = [
                    {
                        "url": info["download_url"],
                        "dest": str(dest),
                        "sha1": str(info.get("sha1") or ""),
                        "size": int(info.get("size") or 0),
                    }
                    for _, info, dest in resolved
                ]
                batch_result = self.downloads.download_batch_parallel(
                    dl_task_id,
                    batch_items,
                    workers=workers,
                    stage_prefix="FPS Suite",
                    on_progress=lambda stg, cur, tot: self._progress(stg, cur, tot, task_id=dl_task_id),
                )
                if int(batch_result.get("failed") or 0):
                    self.downloads.fail_task(dl_task_id, f"{batch_result['failed']} downloads failed; see skipped mods")
                else:
                    self.downloads.complete_task(dl_task_id, stage=f"Downloaded {len(resolved)} FPS mods")
            except DownloadCancelledError:
                self.downloads.cancel_task(dl_task_id)
                raise
            except Exception as exc:
                self.downloads.fail_task(dl_task_id, str(exc))
                raise

            for spec, info, dest in resolved:
                if _valid_downloaded_mod(dest, str(info.get("sha1") or "")):
                    self._record_mod_provenance(
                        mods_dir,
                        dest.name,
                        source="fps_suite",
                        project_id=str(info.get("project_id") or ""),
                        slug=spec["slug"],
                        version_id=str(info.get("version_id") or ""),
                        version_number=str(info.get("version_number") or ""),
                    )
                    installed.append(spec["name"])
                    self._log(f"FPS Boost: installed {spec['name']} ({dest.name})", "success")
                else:
                    skipped.append(spec["name"])
                    failed.append(spec["name"])
                    self._log(f"FPS Boost: failed {spec['name']} (missing or invalid file)", "warn")

        ok = bool(installed) and not failed
        self._progress("Complete" if (ok and not skipped) else "Complete with warnings", 100, 100)
        return {
            "ok": ok,
            "mc_version": target_mc,
            "loader": target_loader,
            "installed": installed,
            "skipped": skipped,
            "failed": failed,
            "mods_dir": str(mods_dir),
        }

    # --- Quick-Join Favorite Servers ---
    def get_partner_servers(self) -> list[dict[str, Any]]:
        """Return official partner servers collaborated with Astren Client."""
        return [dict(item) for item in PARTNER_SERVERS]

    def get_featured_servers(self) -> list[dict[str, Any]]:
        """Return curated list of verified popular cracked/offline-mode Minecraft servers."""
        return [dict(item) for item in FEATURED_CRACKED_SERVERS]

    def ping_all_servers(self) -> dict[str, dict[str, Any]]:
        """Concurrently measure TCP latency to partner, featured cracked, and user-saved servers."""
        addrs: list[str] = []
        seen: set[str] = set()
        for item in list(PARTNER_SERVERS) + list(FEATURED_CRACKED_SERVERS) + list(self._config.get("servers", [])):
            addr = str(item.get("address", "")).strip()
            if addr and addr.lower() not in seen:
                seen.add(addr.lower())
                addrs.append(addr)
        rust_res = rust_ping_servers(addrs, timeout=2.0)
        if rust_res is not None:
            return rust_res
        return ping_servers_batch(addrs, timeout=2.0)

    def add_server(self, name: str, address: str, tag: str = "Custom") -> list[dict[str, str]]:
        clean_name = validate_english_name(name, label="Server name")
        clean_addr = validate_server_address(address)
        servers = self._config.get("servers", [])
        for existing in servers:
            if str(existing.get("address", "")).strip().lower() == clean_addr.lower():
                return servers
        srv_id = f"srv-{_slugify(clean_name)}-{int(time.time()) % 10000}"
        servers.append({"id": srv_id, "name": clean_name, "address": clean_addr, "tag": (tag or "Custom")[:24]})
        self._config.set("servers", servers)
        return servers

    def remove_server(self, server_id: str) -> list[dict[str, str]]:
        servers = self._config.get("servers", [])
        target = next((s for s in servers if s.get("id") == server_id), None)
        remaining = [s for s in servers if s.get("id") != server_id]
        self._config.set("servers", remaining)
        if target and self._config.get("quick_join_server") == target.get("address"):
            self._config.set("quick_join_server", "")
        return remaining

    def _mll_callbacks(self, task_id: str = "") -> dict[str, Any]:
        state = {"max": 100, "status": "Preparing..."}

        def set_status(text: str) -> None:
            if task_id:
                self.downloads.check_cancelled(task_id)
                self.downloads.update_task(task_id, stage=text)
            state["status"] = text
            self._log(text)
            self._progress(text, 0, state["max"], task_id=task_id)

        def set_progress(val: int) -> None:
            if task_id:
                self.downloads.check_cancelled(task_id)
                pct = int((val / max(1, state["max"])) * 100)
                self.downloads.update_task(task_id, progress=max(0, min(100, pct)), stage=state["status"])
            self._progress(state["status"], val, state["max"], task_id=task_id)

        def set_max(val: int) -> None:
            state["max"] = max(1, val)

        return {"setStatus": set_status, "setProgress": set_progress, "setMax": set_max}

    def prefetch_minecraft_version_parallel(self, mc_version: str, task_id: str, workers: int | None = None) -> dict[str, Any]:
        """Pre-download Minecraft client.jar, libraries, and asset objects using 8+ parallel connections (Rust or Python Turbo)."""
        import platform as _plat

        self.downloads.check_cancelled(task_id)
        w = int(workers or self.downloads.default_workers)
        self.downloads.update_task(task_id, force=True, stage=f"Fetching Mojang manifest for {mc_version}...", workers=w)
        self._progress(f"Fetching Mojang manifest for {mc_version}...", 2, 100, task_id=task_id)

        manifest_url = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
        manifest = rust_fetch_json(manifest_url, timeout_ms=12000)
        if not isinstance(manifest, dict):
            resp = self.downloads._session.get(manifest_url, timeout=(6, 15))
            resp.raise_for_status()
            manifest = resp.json()
        ver_entry = next((v for v in manifest.get("versions", []) if v.get("id") == mc_version), None)
        if not ver_entry or not ver_entry.get("url"):
            return {"prefetched": 0, "skipped": True}

        self.downloads.check_cancelled(task_id)
        v_json = rust_fetch_json(ver_entry["url"], timeout_ms=12000)
        if not isinstance(v_json, dict):
            v_resp = self.downloads._session.get(ver_entry["url"], timeout=(6, 15))
            v_resp.raise_for_status()
            v_json = v_resp.json()

        ver_dir = MINECRAFT_DIR / "versions" / mc_version
        ver_dir.mkdir(parents=True, exist_ok=True)
        (ver_dir / f"{mc_version}.json").write_text(json.dumps(v_json), encoding="utf-8")

        cur_os = "windows" if os.name == "nt" else ("osx" if _plat.system() == "Darwin" else "linux")
        items: list[dict[str, Any]] = []

        client_dl = (v_json.get("downloads") or {}).get("client") or {}
        if client_dl.get("url"):
            items.append({
                "url": client_dl["url"],
                "dest": str(ver_dir / f"{mc_version}.jar"),
                "sha1": client_dl.get("sha1", ""),
                "size": int(client_dl.get("size") or 0),
            })

        for lib in v_json.get("libraries", []):
            rules = lib.get("rules")
            if rules:
                allowed = False
                for r in rules:
                    os_rule = (r.get("os") or {}).get("name")
                    if os_rule is None or os_rule == cur_os:
                        allowed = r.get("action") == "allow"
                if not allowed:
                    continue
            dl = (lib.get("downloads") or {}).get("artifact") or {}
            if dl.get("url") and dl.get("path"):
                items.append({
                    "url": dl["url"],
                    "dest": str(MINECRAFT_DIR / "libraries" / dl["path"]),
                    "sha1": dl.get("sha1", ""),
                    "size": int(dl.get("size") or 0),
                })

        asset_idx = v_json.get("assetIndex") or {}
        if asset_idx.get("url") and asset_idx.get("id"):
            self.downloads.check_cancelled(task_id)
            idx_path = MINECRAFT_DIR / "assets" / "indexes" / f"{asset_idx['id']}.json"
            idx_path.parent.mkdir(parents=True, exist_ok=True)
            a_resp = self.downloads._session.get(asset_idx["url"], timeout=(6, 15))
            a_resp.raise_for_status()
            idx_path.write_bytes(a_resp.content)
            objects = (a_resp.json().get("objects") or {})
            seen_hashes: set[str] = set()
            for obj in objects.values():
                h = obj.get("hash", "")
                if len(h) >= 4 and h not in seen_hashes:
                    seen_hashes.add(h)
                    items.append({
                        "url": f"https://resources.download.minecraft.net/{h[:2]}/{h}",
                        "dest": str(MINECRAFT_DIR / "assets" / "objects" / h[:2] / h),
                        "sha1": h,
                        "size": int(obj.get("size") or 0),
                    })

        missing = rust_verify_files(items, workers=w)
        if missing is None:
            missing = [it for it in items if not Path(it["dest"]).is_file()]
        if not missing:
            self._log(f"All {len(items)} files for Minecraft {mc_version} already cached locally.")
            return {"prefetched": 0, "total": len(items), "cached": True}

        self._log(f"Downloading {len(missing)} files for {mc_version}...")
        return self.downloads.download_batch_parallel(
            task_id,
            missing,
            workers=w,
            stage_prefix=f"Minecraft {mc_version}",
            on_progress=lambda stg, cur, tot: self._progress(stg, cur, tot, task_id=task_id),
        )

    def _find_installed_loader_version_id(self, mc_version: str, loader: str, loader_version: str | None = None) -> str | None:
        """Locate an already-installed modded version directory matching mc_version and loader."""
        loader_clean = (loader or "").strip().lower()
        versions_dir = MINECRAFT_DIR / "versions"
        if not versions_dir.is_dir() or not loader_clean or loader_clean == "vanilla":
            return None
        candidates: list[str] = []
        try:
            for entry in versions_dir.iterdir():
                if not entry.is_dir():
                    continue
                v_id = entry.name
                json_file = entry / f"{v_id}.json"
                if not json_file.is_file():
                    continue
                low_id = v_id.lower()
                if loader_clean not in low_id:
                    continue
                # NeoForge IDs contain the substring "forge" but are not Forge profiles.
                if loader_clean == "forge" and "neoforge" in low_id:
                    continue
                if loader_version and loader_version.lower() not in low_id:
                    continue
                try:
                    data = json.loads(json_file.read_text(encoding="utf-8", errors="ignore"))
                    inherits = str(data.get("inheritsFrom") or "").strip()
                    if inherits == mc_version or (not inherits and mc_version in v_id):
                        candidates.append(v_id)
                except Exception:
                    if mc_version in v_id:
                        candidates.append(v_id)
        except OSError:
            return None
        if not candidates:
            return None
        candidates.sort(reverse=True)
        return candidates[0]

    def is_version_installed_locally(self, mc_version: str, loader: str = "fabric") -> str | None:
        """Return installed version ID if Minecraft + optional loader are already present locally."""
        loader_clean = (loader or "vanilla").strip().lower()
        base_dir = MINECRAFT_DIR / "versions" / mc_version
        base_ok = (base_dir / f"{mc_version}.json").is_file() and (base_dir / f"{mc_version}.jar").is_file()
        if loader_clean == "vanilla":
            return mc_version if base_ok else None
        installed_id = self._find_installed_loader_version_id(mc_version, loader_clean)
        if not installed_id:
            return None
        mod_dir = MINECRAFT_DIR / "versions" / installed_id
        mod_json_ok = (mod_dir / f"{installed_id}.json").is_file()
        if mod_json_ok and (base_ok or (mod_dir / f"{installed_id}.jar").is_file()):
            return installed_id
        return None

    def _make_game_installer(self) -> GameInstaller:
        return GameInstaller(
            minecraft_dir=MINECRAFT_DIR,
            downloads=self.downloads,
            log_fn=lambda msg, level="info": self._log(msg, level),
            progress_fn=lambda stg, cur, tot, tid="": self._progress(stg, cur, tot, task_id=tid),
        )

    def install_vanilla_or_loader(self, mc_version: str, loader: str = "fabric", force: bool = False) -> str:
        """Install Minecraft version and optional mod loader using our native multi-mirror 12x parallel GameInstaller."""
        loader_clean = (loader or "vanilla").strip().lower()
        if not force:
            existing_id = self.is_version_installed_locally(mc_version, loader_clean)
            if existing_id:
                self._log(f"Minecraft {mc_version} ({loader_clean}) ready locally ({existing_id}) — skipping re-download.")
                return existing_id

        task_title = f"Minecraft {mc_version}" + (f" ({loader_clean.title()})" if loader_clean != "vanilla" else "")
        task_id = self.downloads.create_task(task_title, category="game", stage=f"Preparing {task_title}...")
        installer = self._make_game_installer()

        try:
            if loader_clean == "vanilla":
                installed_id = installer.install_vanilla(mc_version, task_id=task_id)
                self._versions_cache = None
                self.downloads.complete_task(task_id, stage=f"Minecraft {mc_version} Ready")
                self._progress(f"Minecraft {mc_version} Ready", 100, 100, task_id=task_id)
                return installed_id

            v_meta = classify_mc_version(mc_version)
            if loader_clean not in v_meta["supported_loaders"]:
                supported_str = ", ".join(l.title() for l in v_meta["supported_loaders"])
                raise ValueError(
                    f"{loader_clean.title()} is not supported on Minecraft {mc_version}. Supported loaders: {supported_str}."
                )

            if loader_clean == "fabric":
                installed_id = installer.install_fabric(mc_version, task_id=task_id)
                self._versions_cache = None
                self.downloads.complete_task(task_id, stage=f"{task_title} Ready")
                self._progress(f"{task_title} Ready", 100, 100, task_id=task_id)
                return installed_id

            if loader_clean == "quilt":
                installed_id = installer.install_quilt(mc_version, task_id=task_id)
                self._versions_cache = None
                self.downloads.complete_task(task_id, stage=f"{task_title} Ready")
                self._progress(f"{task_title} Ready", 100, 100, task_id=task_id)
                return installed_id

            # Forge & NeoForge: parallel multi-mirror Vanilla base + mirror-protected installer + library verification
            installer.install_vanilla(mc_version, task_id=task_id)
            self.downloads.check_cancelled(task_id)
            mll = _mll()
            callbacks = self._mll_callbacks(task_id=task_id)
            mod_loader = mll.mod_loader.get_mod_loader(loader_clean)
            java_exe, _ = self._java.resolve_java_for_launch(mc_version)
            self.downloads.check_cancelled(task_id)
            self.downloads.update_task(
                task_id,
                force=True,
                stage=f"Installing {loader_clean.title()} for {mc_version}...",
            )
            self._log(f"Installing {loader_clean.title()} for Minecraft {mc_version}...")
            mod_loader.install(mc_version, MINECRAFT_DIR, callback=callbacks, java=java_exe)
            self._versions_cache = None
            installed_id = self._find_installed_loader_version_id(mc_version, loader_clean)
            if not installed_id:
                raise RuntimeError(f"{loader_clean.title()} installer did not produce a profile for Minecraft {mc_version}.")
            installer.verify_version_json_libraries(installed_id, task_id=task_id)
            self.downloads.complete_task(task_id, stage=f"{task_title} Ready")
            self._progress(f"{task_title} Ready", 100, 100, task_id=task_id)
            return installed_id
        except DownloadCancelledError:
            self.downloads.cancel_task(task_id)
            self._log(f"Download cancelled: {task_title}", "warn")
            self._emit("progress_cancelled", {"task_id": task_id, "title": task_title})
            raise
        except Exception as exc:
            self.downloads.fail_task(task_id, str(exc))
            raise
    def install_mod_file(
        self,
        project_id: str,
        title: str,
        download_url: str,
        filename: str,
        mc_version: str = "",
        loader: str = "",
        icon_url: str = "",
        sha1: str = "",
        size: int = 0,
    ) -> dict[str, Any]:
        """Download an individual mod .jar into the active instance's mods directory."""
        inst = self.get_active_instance()
        game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
        mods_dir = game_dir / "mods"
        mods_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(filename or f"{_slugify(title)}.jar").name
        dest = mods_dir / safe_name

        self._log(f"Downloading mod {title} ({safe_name})...")
        self._download_file(download_url, dest, f"Installing {title}", sha1, size)

        detected_loader = ""
        low_loader = (loader or "").lower()
        for cand in ("neoforge", "fabric", "forge", "quilt"):
            if cand in low_loader:
                detected_loader = cand
                break

        if detected_loader:
            if inst.get("id") != "vanilla-latest" and inst.get("source") not in ("modrinth", "curseforge"):
                if inst.get("loader", "vanilla") == "vanilla":
                    inst["loader"] = detected_loader
                    inst["source"] = detected_loader
                    inst["launch_version"] = ""
                    self._save_instance(inst)
            elif (self._config.get("last_loader", "fabric") or "vanilla") == "vanilla":
                self._config.set("last_loader", detected_loader)

        self._log(f"Installed mod '{title}'", "success")
        self._progress("Complete", 100, 100)
        return {
            "id": project_id,
            "title": title,
            "filename": safe_name,
            "mods_dir": str(mods_dir),
            "loader": detected_loader or inst.get("loader") or self._config.get("last_loader", "fabric"),
            "mc_version": mc_version,
            "icon_url": icon_url,
        }

    def install_modrinth_modpack(
        self,
        project_id: str,
        title: str,
        download_url: str,
        filename: str,
        icon_url: str = "",
    ) -> dict[str, Any]:
        """Download and install a Modrinth .mrpack into its own isolated instance with true loader detection."""
        with self._busy_lock:
            slug = _slugify(f"{title}-{project_id[:6]}-{uuid.uuid4().hex[:8]}")
            inst_dir = INSTANCES_DIR / slug
            inst_dir.mkdir(parents=True, exist_ok=False)
            mrpack_path = CACHE_DIR / (filename or f"{slug}.mrpack")

            self._log(f"Downloading Modrinth pack: {title}...")
            self._download_file(download_url, mrpack_path, f"Downloading {title}")

            info = _mll().mrpack.get_mrpack_information(mrpack_path)
            true_loader = _detect_mrpack_loader(mrpack_path)
            self._log(f"Installing .mrpack ({info.get('name', title)} - MC {info.get('minecraftVersion', '?')} / {true_loader})...")
            _mll().mrpack.install_mrpack(
                mrpack_path,
                MINECRAFT_DIR,
                modpack_directory=inst_dir,
                callback=self._mll_callbacks(),
            )
            launch_version = _mll().mrpack.get_mrpack_launch_version(mrpack_path)
            mc_version = info.get("minecraftVersion", "")

            raw_name = (info.get("name") or title or slug).strip()
            clean_name = re.sub(r"[^A-Za-z0-9 _.-]+", "", raw_name).strip()
            if len(clean_name) < 3:
                clean_name = f"Modpack-{project_id[:6]}"

            instance = {
                "id": f"mr-{slug}",
                "name": clean_name[:32],
                "source": "modrinth",
                "mc_version": mc_version,
                "loader": true_loader,
                "launch_version": launch_version,
                "game_dir": str(inst_dir),
                "icon_url": icon_url,
                "created_at": int(time.time()),
            }
            self._save_instance(instance)
            self._log(f"Modrinth modpack '{instance['name']}' ready!", "success")
            self._progress("Complete", 100, 100)
            return instance

    def install_curseforge_modpack(
        self,
        mod_id: str,
        title: str,
        download_url: str,
        filename: str,
        icon_url: str = "",
    ) -> dict[str, Any]:
        """Download and install a CurseForge modpack zip using parallel mod downloads."""
        api_key = self._config.get("api_keys.curseforge_api_key", "").strip()
        if not api_key:
            raise ValueError("CURSEFORGE_API_KEY_MISSING")

        with self._busy_lock:
            slug = _slugify(f"{title}-{mod_id}-{uuid.uuid4().hex[:8]}")
            inst_dir = INSTANCES_DIR / slug
            mods_dir = inst_dir / "mods"
            inst_dir.mkdir(parents=True, exist_ok=False)
            mods_dir.mkdir(parents=True, exist_ok=True)
            safe_filename = Path(filename).name if filename else f"{slug}.zip"
            zip_path = CACHE_DIR / (safe_filename or f"{slug}.zip")

            self._log(f"Downloading CurseForge pack: {title}...")
            self._download_file(download_url, zip_path, f"Downloading {title}")

            extract_tmp = CACHE_DIR / f"extract-{slug}"
            if extract_tmp.exists():
                shutil.rmtree(extract_tmp, ignore_errors=True)
            try:
                _safe_extract_zip(zip_path, extract_tmp)
            except Exception:
                shutil.rmtree(extract_tmp, ignore_errors=True)
                shutil.rmtree(inst_dir, ignore_errors=True)
                raise

            manifest_path = extract_tmp / "manifest.json"
            if not manifest_path.exists():
                raise RuntimeError("Invalid CurseForge modpack: manifest.json missing.")

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            mc_info = manifest.get("minecraft", {})
            mc_version = mc_info.get("version", "")
            loaders = mc_info.get("modLoaders", [])
            primary_loader = next((l for l in loaders if l.get("primary")), loaders[0] if loaders else None)

            loader_name = "vanilla"
            loader_version = None
            if primary_loader and primary_loader.get("id"):
                lid = primary_loader["id"]
                if "-" in lid:
                    loader_name, loader_version = lid.split("-", 1)
                else:
                    loader_name = lid

            launch_version = self._install_curseforge_loader(mc_version, loader_name, loader_version)

            file_entries = manifest.get("files", [])
            file_ids = [int(entry["fileID"]) for entry in file_entries if entry.get("fileID")]
            self._log(f"Resolving {len(file_ids)} mod files via CurseForge API...")
            files_meta = fetch_curseforge_files_batch(api_key, file_ids)

            workers = max(2, min(16, int(self._config.get("optimization.parallel_downloads", 12))))
            tasks: list[tuple[str, Path]] = []
            for fid in file_ids:
                meta = files_meta.get(fid)
                if not meta:
                    continue
                mod_fname = Path(meta.get("fileName", f"{fid}.jar")).name
                mod_url = meta.get("downloadUrl", "")
                if mod_url:
                    tasks.append((mod_url, mods_dir / mod_fname))

            required_ids = {int(entry["fileID"]) for entry in file_entries if entry.get("fileID") and entry.get("required", True)}
            resolved_ids = {fid for fid in file_ids if files_meta.get(fid) and files_meta[fid].get("downloadUrl")}
            missing_required = required_ids - resolved_ids
            if missing_required:
                raise RuntimeError("Required CurseForge files could not be resolved: " + ", ".join(map(str, sorted(missing_required))))
            total_mods = len(tasks)
            completed = 0
            skipped = 0
            with ThreadPoolExecutor(max_workers=workers) as pool:
                future_map = {pool.submit(self._download_file, url, path): path.name for url, path in tasks}
                for future in as_completed(future_map):
                    completed += 1
                    fname = future_map[future]
                    try:
                        future.result()
                    except Exception as exc:
                        skipped += 1
                        self._log(f"Skipped mod {fname}: {exc}", "warn")
                    self._progress(f"Downloading mods ({completed}/{total_mods})...", completed, max(1, total_mods))

            if skipped:
                raise RuntimeError(f"Modpack download incomplete: {skipped} mod file(s) failed. See Downloads for details.")
            overrides_name = manifest.get("overrides", "overrides")
            overrides_dir = (extract_tmp / overrides_name).resolve()
            if extract_tmp.resolve() not in overrides_dir.parents:
                raise ValueError("Invalid modpack overrides path.")
            if overrides_dir.exists():
                self._log("Applying modpack overrides...")
                shutil.copytree(overrides_dir, inst_dir, dirs_exist_ok=True)

            shutil.rmtree(extract_tmp, ignore_errors=True)

            raw_name = (manifest.get("name") or title or slug).strip()
            clean_name = re.sub(r"[^A-Za-z0-9 _.-]+", "", raw_name).strip()
            if len(clean_name) < 3:
                clean_name = f"CFPack-{mod_id}"

            instance = {
                "id": f"cf-{slug}",
                "name": clean_name[:32],
                "source": "curseforge",
                "mc_version": mc_version,
                "loader": loader_name,
                "launch_version": launch_version,
                "game_dir": str(inst_dir),
                "icon_url": icon_url,
                "created_at": int(time.time()),
            }
            self._save_instance(instance)
            self._log(
                f"CurseForge modpack '{instance['name']}' ready! ({total_mods - skipped}/{total_mods} mods)",
                "success",
            )
            self._progress("Complete", 100, 100)
            return instance

    def _install_curseforge_loader(
        self, mc_version: str, loader_name: str, loader_version: str | None
    ) -> str:
        lname = (loader_name or "vanilla").strip().lower()
        if lname == "vanilla":
            return self.install_vanilla_or_loader(mc_version, lname)
        if lname in ("fabric", "quilt"):
            if not loader_version:
                return self.install_vanilla_or_loader(mc_version, lname)
            task = self.downloads.create_task(f"{lname.title()} {loader_version}", category="game", stage="Installing modpack loader...")
            try:
                installer = self._make_game_installer()
                install = installer.install_fabric if lname == "fabric" else installer.install_quilt
                installed_id = install(mc_version, task_id=task, loader_version=loader_version)
                self.downloads.complete_task(task, stage=f"{lname.title()} {loader_version} ready")
                return installed_id
            except Exception as exc:
                self.downloads.fail_task(task, str(exc))
                raise
        if lname in ("forge", "neoforge"):
            self.install_vanilla_or_loader(mc_version, "vanilla")
            java_exe, _ = self._java.resolve_java_for_launch(mc_version)
            mod_loader = _mll().mod_loader.get_mod_loader(lname)
            self._log(f"Installing {lname} ({loader_version or 'latest'}) for MC {mc_version}...")
            mod_loader.install(mc_version, MINECRAFT_DIR, loader_version=loader_version,
                               callback=self._mll_callbacks(), java=java_exe)
            installed_id = self._find_installed_loader_version_id(mc_version, lname, loader_version)
            if not installed_id:
                raise RuntimeError(f"{lname.title()} installer did not produce the requested profile ({loader_version or 'latest'}).")
            return installed_id
        raise ValueError(f"Unsupported modpack loader: {lname}")

    def _save_instance(self, instance: dict[str, Any]) -> None:
        instances = [i for i in self.list_instances() if i.get("id") != instance["id"]]
        instances.insert(0, instance)
        self._config.set("instances", instances)
        self._config.set("selected_instance_id", instance["id"])

    def _download_file(self, url: str, dest: Path, stage_label: str = "", sha1: str = "", size: int = 0) -> None:
        title = stage_label or dest.name
        task_id = self.downloads.create_task(title, category="content", stage=title)
        try:
            res = self.downloads.download_batch_parallel(
                task_id,
                [{"url": url, "dest": str(dest), "sha1": sha1, "size": size}],
                workers=1,
                stage_prefix=title,
                on_progress=lambda stg, cur, tot: self._progress(stg, cur, tot, task_id=task_id),
            )
            if int(res.get("failed") or 0) > 0 or not dest.is_file():
                raise RuntimeError(f"Failed to download {dest.name} from all mirrors.")
            self.downloads.complete_task(task_id, stage=f"{title} Ready")
        except DownloadCancelledError:
            self.downloads.cancel_task(task_id)
            raise
        except Exception as exc:
            self.downloads.fail_task(task_id, str(exc))
            raise

    def build_launch_command(
        self,
        mc_version: str = "",
        loader: str = "vanilla",
        server_address: str = "",
    ) -> dict[str, Any]:
        """Resolve version, Java, credentials, Quick-Join server, and optimized JVM args."""
        self._progress("Checking Minecraft files & loader...", 20, 100)
        creds = self._auth.get_launch_credentials()
        inst = self.get_active_instance()

        if inst.get("source") in ("modrinth", "curseforge"):
            target_mc = inst.get("mc_version") or mc_version
            target_loader = (inst.get("loader") or loader or "fabric").strip().lower()
            launch_version = inst.get("launch_version") or target_mc
            game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
        elif inst.get("id") != "vanilla-latest":
            target_mc = inst.get("mc_version") or mc_version or self._config.get("last_version") or "1.21.4"
            target_loader = inst.get("loader") or loader or "vanilla"
            game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
            saved_lv = inst.get("launch_version")
            if saved_lv and (MINECRAFT_DIR / "versions" / saved_lv / f"{saved_lv}.json").is_file():
                launch_version = saved_lv
                try:
                    self._make_game_installer().verify_version_ready_fast(launch_version)
                except Exception as exc:
                    raise RuntimeError(f"Could not verify or repair {launch_version}: {exc}") from exc
            else:
                launch_version = self.install_vanilla_or_loader(target_mc, target_loader)
            inst["launch_version"] = launch_version
            self._save_instance(inst)
        else:
            target_mc = mc_version or self._config.get("last_version") or "1.21.4"
            target_loader = loader or self._config.get("last_loader", "fabric")
            self._config.set("last_version", target_mc)
            self._config.set("last_loader", target_loader)
            game_dir = MINECRAFT_DIR
            launch_version = self.install_vanilla_or_loader(target_mc, target_loader)

        self._progress(f"Checking Java runtime for {target_mc}...", 38, 100)
        java_exe, java_major = self._java.resolve_java_for_launch(target_mc)
        ram_mb = int(self._config.get("java.ram_mb", 4096))
        min_ram_mb = min(ram_mb, int(self._config.get("java.min_ram_mb", 1024)))
        preset = self._config.get("optimization.jvm_preset", "astren_ultra")
        custom_jvm = self._config.get("java.jvm_args", "")
        # Probe actual Java binary version & empirically filter any JVM flag unsupported by this JDK
        _java_probe = probe_java_runtime(java_exe)
        effective_java_major = int(_java_probe.get("actual_major") or java_major)
        self._progress("Tuning JVM & GC preset...", 55, 100)
        if preset != "custom" and bool(self._config.get("optimization.fast_gc_check_on_launch", True)):
            try:
                from .ultra_perf import is_ultra_perf_fresh, quick_pick_best_jvm_preset
                _up_fresh, _up_age_days = is_ultra_perf_fresh(
                    bool(self._config.get("optimization.ultra_perf_enabled", False)),
                    self._config.get("optimization.ultra_perf_report", {}),
                )
                if _up_fresh:
                    self._log(
                        f"ULTRA-PERF calibration is fresh ({_up_age_days:.1f}d <= 3d) — skipping Fast GC check and keeping preset '{preset}'",
                        "info",
                    )
                else:
                    _fast_gc = quick_pick_best_jvm_preset(
                        java_exe=java_exe,
                        max_ram_mb=ram_mb,
                        mc_version=target_mc,
                        fallback_preset="astren_cloor",
                    )
                    preset = str(_fast_gc.get("selected_preset") or "astren_cloor")
                    if _fast_gc.get("winner"):
                        _w = _fast_gc["winner"]
                        self._log(
                            f"Fast GC check ({_fast_gc.get('duration_s', 0)}s) picked '{preset}' "
                            f"({int(_w.get('ops_per_sec', 0))} ops/s, max {_w.get('max_pause_ms', 0)}ms)",
                            "info",
                        )
                    else:
                        self._log(f"Fast GC check fell back to '{preset}'", "info")
            except Exception:
                preset = "astren_cloor"
        jvm_args = build_optimized_jvm_args(preset, effective_java_major, min_ram_mb, ram_mb, custom_jvm, mc_version=target_mc)
        if _java_probe.get("available"):
            _val = validate_and_filter_jvm_flags(java_exe, jvm_args)
            if _val.get("verified") and _val.get("valid_flags"):
                jvm_args = _val["valid_flags"]
                if _val.get("rejected_flags"):
                    rej_names = ", ".join(r["flag"] for r in _val["rejected_flags"][:6])
                    self._log(f"Filtered unsupported JVM flag(s) for Java {effective_java_major}: {rej_names}", "warn")
        # v1.0 AstrenShifter: clean-room multi-loader mod sync (never uses -javaagent or legacy internal JAR).
        native_gui = False
        internal_mod_state = {"active": False, "supported": False}
        shifter_state: dict[str, Any] = {"active": False, "enabled": False, "supported": False, "reason": "skipped"}
        try:
            from launcher.shifter_manager import sync_shifter_for_launch
            shifter_enabled_cfg = self._config.get("shifter.enabled", None)
            shifter_state = sync_shifter_for_launch(
                game_dir,
                target_mc,
                loader,
                enabled_override=shifter_enabled_cfg if isinstance(shifter_enabled_cfg, bool) else None,
                minecraft_dir=MINECRAFT_DIR,
                java_path=java_exe,
                cache_dir=CACHE_DIR / "shifter",
                log_cb=self._log,
            )
            if shifter_state.get("active"):
                self._log(shifter_state.get("message") or "AstrenShifter synced.", "info")
            elif shifter_state.get("enabled") and shifter_state.get("message"):
                self._log(f"AstrenShifter inactive: {shifter_state.get('message')}", "warn")
        except Exception as exc:
            self._log(f"AstrenShifter sync skipped: {exc}", "warn")

        # Dynamic FPS >=3.11.11 dropped PowerState.HIDDEN: rewrite a stale
        # config/dynamic_fps.json unconditionally (even with auto-tune off), or
        # Minecraft exits at startup with code 4294967295 before any mod runs.
        try:
            if migrate_dynamic_fps_power_states(Path(game_dir) / "config"):
                self._log("Migrated config/dynamic_fps.json: states.hidden -> states.invisible.", "info")
        except Exception as exc:
            self._log(f"Dynamic FPS config migration skipped: {exc}", "warn")

        self._progress("Applying performance & display settings...", 74, 100)
        auto_tune = bool(self._config.get("optimization.auto_tune_options", False))
        if auto_tune:
            from launcher.hardware_tuner import detect_gpu_info
            _gpu = detect_gpu_info()
            _ultra_active = bool(self._config.get("optimization.ultra_perf_enabled", False))
            _extreme_mode = (preset == "extreme_fps") or _ultra_active
            opt_res = apply_safe_game_optimizations(game_dir, extreme=_extreme_mode, force_update=False)
            if opt_res.get("created"):
                ensure_high_fps_options(game_dir, low_end=_extreme_mode)
            else:
                ensure_baseline_fps_options(
                    game_dir,
                    disable_vsync=bool(self._config.get("optimization.disable_vsync", True)),
                )
            tune_performance_mod_configs(
                game_dir,
                overwrite=False,
                gpu_vendor=str(_gpu.get("vendor") or ""),
                gpu_class=str(_gpu.get("gpu_class") or ""),
                only_installed=True,
                extreme=_extreme_mode,
            )
            _gfx_api = apply_graphics_api_preference(game_dir, target_mc, _gpu, force_update=False)
            if _gfx_api.get("preference"):
                self._log(f"MC {target_mc} Graphics API preference: {_gfx_api['preference']}", "info")
            _rend = check_renderer_mod_status(Path(game_dir) / "mods", mc_version=target_mc, loader=loader)
            if _rend.get("warning"):
                self._log(_rend["warning"], "warn")
        if self._skins:
            try:
                self._skins.sync_offline_resource_pack(game_dir)
            except Exception as exc:
                self._log(f"Offline skin resource pack skipped: {exc}", "warn")
        if auto_tune and is_linux():
            try:
                ensure_linux_mouse_fix(game_dir)
            except Exception as exc:
                self._log(f"Linux mouse fix skipped: {exc}", "warn")
        if bool(self._config.get("optimization.mute_minecraft_music", True)):
            try:
                ensure_music_muted_lock(game_dir, mc_version=target_mc, loader=loader)
            except Exception as exc:
                self._log(f"Music mute lock skipped: {exc}", "warn")
        disabled_net_mods = _quarantine_encrypting_hang_mods(Path(game_dir) / "mods")
        disabled_unstable_mods = (
            _quarantine_unstable_fps_mods(Path(game_dir) / "mods")
            if bool(self._config.get("optimization.quarantine_fps_mods", False))
            else []
        )
        if disabled_unstable_mods:
            self._log(
                f"Disabled crash/FPS-cap mod(s) for stability: {', '.join(disabled_unstable_mods)}",
                "warn",
            )
        if disabled_net_mods:
            self._log(
                f"Disabled incompatible network mod(s) to prevent Encrypting hang: {', '.join(disabled_net_mods)}",
                "warn",
            )

        game_cfg = self._config.get("game", {})
        use_borderless = bool(game_cfg.get("borderless_fullscreen", False))
        disable_vsync = bool(self._config.get("optimization.disable_vsync", True))
        mods_dir = Path(game_dir) / "mods"
        has_borderless_mod = _has_borderless_mod(mods_dir)
        if has_borderless_mod:
            try:
                if is_linux() and not use_borderless:
                    from .fps_optimizer import ensure_exclusive_fullscreen_cwb_config
                    ensure_exclusive_fullscreen_cwb_config(game_dir)
                else:
                    from .fps_optimizer import ensure_borderless_fullscreen_config
                    ensure_borderless_fullscreen_config(game_dir)
            except Exception:
                pass
        # Always heal VSync / Adaptive Sync locks (Sodium Extra / VulkanMod) when disable_vsync is enabled
        if disable_vsync:
            try:
                from .fps_optimizer import _heal_broken_mod_configs
                _heal_broken_mod_configs(Path(game_dir) / "config")
            except Exception:
                pass
        # Never force composited borderless on Linux unless explicitly requested (Wayland/X11 compositors lock borderless to 60Hz)
        effective_borderless = bool(game_cfg.get("fullscreen")) and has_borderless_mod and use_borderless
        exclusive_fullscreen = bool(game_cfg.get("fullscreen")) and not effective_borderless
        options = {
            "username": creds["username"],
            "uuid": creds["uuid"],
            "token": creds["token"],
            "userType": creds.get("userType") or "legacy",
            "executablePath": java_exe,
            "jvmArguments": jvm_args,
            "launcherName": "vanilla",
            "launcherVersion": "1.0.0",
            "gameDirectory": str(game_dir),
        }
        # Avoid passing --width/--height alongside --fullscreen (which forces 60Hz fallback modes in GLFW)
        if not exclusive_fullscreen:
            options["customResolution"] = True
            options["resolutionWidth"] = str(game_cfg.get("width", 1280))
            options["resolutionHeight"] = str(game_cfg.get("height", 720))

        self._progress("Building launch command...", 88, 100)
        try:
            cmd = _mll().command.get_minecraft_command(launch_version, MINECRAFT_DIR, options)
        except Exception as exc:
            self._log(f"Launch metadata incomplete ({exc}); repairing {target_mc} ({target_loader})...", "warn")
            launch_version = self.install_vanilla_or_loader(target_mc, target_loader, force=True)
            cmd = _mll().command.get_minecraft_command(launch_version, MINECRAFT_DIR, options)
        if game_cfg.get("fullscreen"):
            if auto_tune or disable_vsync:
                fix_fullscreen_fps_cap(game_dir, borderless=effective_borderless, force_uncap=False)
            if effective_borderless:
                if not is_linux():
                    cmd.append("--borderless")
            else:
                cmd.append("--fullscreen")
        elif auto_tune or disable_vsync:
            fix_fullscreen_fps_cap(game_dir, borderless=False)

        join_addr = (server_address or self._config.get("quick_join_server", "") or "").strip()
        if join_addr:
            clean_addr = validate_server_address(join_addr)
            if _supports_quick_play(target_mc):
                cmd.extend(["--quickPlayMultiplayer", clean_addr])
            else:
                host, _, port = clean_addr.partition(":")
                cmd.extend(["--server", host])
                if port:
                    cmd.extend(["--port", port])

        return {
            "cmd": cmd,
            "game_dir": game_dir,
            "launch_version": launch_version,
            "username": creds["username"],
            "ram_mb": ram_mb,
            "java_exe": java_exe,
            "java_major": java_major,
            "preset": preset,
            "server": join_addr,
            "internal_mod_active": bool(internal_mod_state.get("active")),
            "native_gui": native_gui,
            "shifter": shifter_state,
        }

    def launch_game(
        self,
        mc_version: str = "",
        loader: str = "fabric",
        server_address: str = "",
        on_start: Callable[[], None] | None = None,
        on_exit: Callable[[int], None] | None = None,
    ) -> dict[str, Any]:
        if not self._launch_lock.acquire(blocking=False):
            raise RuntimeError("Minecraft is already being prepared.")
        try:
            return self._launch_game_unlocked(mc_version, loader, server_address, on_start, on_exit)
        finally:
            self._launch_lock.release()

    def _launch_game_unlocked(
        self,
        mc_version: str = "",
        loader: str = "fabric",
        server_address: str = "",
        on_start: Callable[[], None] | None = None,
        on_exit: Callable[[int], None] | None = None,
    ) -> dict[str, Any]:
        """Prepare Minecraft + Java + Optimizations + Auth and launch the game process."""
        if self._active_process is not None:
            raise RuntimeError("Minecraft is running or still shutting down.")

        try:
            if self._config.get("optimization.auto_tune_options", False):
                self.tune_active_mod_configs(overwrite=False)
        except Exception:
            pass
        plan = self.build_launch_command(mc_version, loader, server_address=server_address)
        high_prio = self._config.get("optimization.process_priority", "normal") == "high"

        final_cmd, launch_env, linux_boosts = build_linux_launch_env_and_cmd(
            plan["cmd"],
            use_gamemode=bool(self._config.get("optimization.linux_gamemode", True)),
            use_mangohud=bool(self._config.get("optimization.linux_mangohud", False)),
            use_discrete_gpu=bool(self._config.get("optimization.linux_discrete_gpu", True)),
            display_backend=str(self._config.get("optimization.linux_display_backend", "auto") or "auto"),
            disable_vsync=bool(self._config.get("optimization.disable_vsync", True)),
        )

        srv_note = f", Server: {plan['server']}" if plan["server"] else ""
        linux_note = f", Linux Boost: {'+'.join(linux_boosts)}" if linux_boosts else ""
        self._log(
            f"Launching {plan['launch_version']} as {plan['username']} "
            f"({plan['ram_mb']} MB, Java {plan['java_major']}, Preset: {plan['preset']}{srv_note}{linux_note})"
        )
        if "XWayland-LegacyNVIDIA" in linux_boosts:
            self._log(
                "Note: Legacy NVIDIA (470) on Wayland may be locked to 60Hz by the Wayland compositor (no wp_tearing_control_v1). "
                "If fullscreen stays at 60 FPS, switch your desktop login session to X11/Xorg for uncapped FPS.",
                "info",
            )
        self._progress("Launching Astren Client...", 100, 100)

        popen_kwargs: dict[str, Any] = {
            "cwd": str(plan["game_dir"]),
            "env": launch_env,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        _win_timer_active = False
        if is_windows():
            _win_gpu_res = configure_windows_gpu_and_fullscreen(plan["java_exe"], launch_env)
            _win_timer_active = set_windows_high_res_timer(True)
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            win_boosts = ["DirectSwap"]
            if _win_gpu_res.get("applied"):
                win_boosts.append("HighPerfGPU+NoFSO")
            if _win_timer_active:
                win_boosts.append("1msTimer")
            if high_prio:
                flags |= getattr(subprocess, "HIGH_PRIORITY_CLASS", getattr(subprocess, "ABOVE_NORMAL_PRIORITY_CLASS", 0))
                win_boosts.append("HighPrio")
            else:
                try:
                    from .platform_utils import get_windows_power_info
                    if get_windows_power_info().get("on_ac", True):
                        flags |= getattr(subprocess, "ABOVE_NORMAL_PRIORITY_CLASS", 0x00008000)
                        win_boosts.append("AboveNormalPrio")
                except Exception:
                    pass
            popen_kwargs["creationflags"] = flags
            self._log(f"Windows Boost active: {'+'.join(win_boosts)}")
        elif is_macos():
            final_cmd, launch_env, mac_boosts = build_macos_launch_env_and_cmd(final_cmd, launch_env)
            popen_kwargs["env"] = launch_env
            if mac_boosts:
                self._log(f"macOS Boost active: {'+'.join(mac_boosts)}")
            try:
                from .platform_utils import get_macos_low_power_mode, is_macos_rosetta
                if is_macos_rosetta():
                    self._log("macOS Notice: Running under Rosetta 2 x86_64 — switch to native Apple Silicon ARM64 Java for +40-80% FPS.", "warn")
                if get_macos_low_power_mode():
                    self._log("macOS Notice: Low Power Mode is ON — disable it in Battery settings for maximum FPS.", "warn")
            except Exception:
                pass
        gc.collect()
        proc = subprocess.Popen(final_cmd, **popen_kwargs)
        if not is_windows() and high_prio and hasattr(os, "setpriority") and hasattr(os, "PRIO_PROCESS"):
            try:
                os.setpriority(os.PRIO_PROCESS, proc.pid, -5)
            except OSError:
                pass
        self._active_process = proc
        try:
            insts = self._config.get("instances", [])
            sel_id = self._config.get("selected_instance_id")
            for item in insts:
                if item.get("id") == sel_id:
                    item["last_played"] = int(time.time())
            self._config.set("instances", insts)
        except Exception:
            pass
        self._emit("game_state", {"running": True, "version": plan["launch_version"]})
        if on_start:
            try:
                on_start()
            except Exception:
                pass

        launch_started_ts = time.time()
        launched_inst_id = self._config.get("selected_instance_id")

        def stream_logs() -> None:
            code = -1
            recent_lines: deque[str] = deque(maxlen=250)
            try:
                if proc.stdout is not None:
                    for line in proc.stdout:
                        clean = line.rstrip()
                        ev_kind, ev_srv = parse_server_from_log_line(clean)
                        if ev_kind == "join" and ev_srv:
                            self._emit("game_server_changed", {"server": ev_srv})
                        elif ev_kind == "leave":
                            self._emit("game_server_changed", {"server": ""})
                        if clean:
                            safe_line = _sanitize_log_line(clean)
                            recent_lines.append(safe_line)
                            self._log(safe_line, "game")
                code = proc.wait()
            except Exception as exc:
                self._log(f"Game stream notice: {exc}", "warn")
            finally:
                if self._overlay_process and self._overlay_process.poll() is None:
                    try:
                        self._overlay_process.terminate()
                    except Exception:
                        pass
                self._overlay_process = None
                elapsed = max(0, int(time.time() - launch_started_ts))
                if elapsed >= 5 and launched_inst_id:
                    try:
                        insts = self._config.get("instances", [])
                        for item in insts:
                            if item.get("id") == launched_inst_id:
                                item["playtime_sec"] = int(item.get("playtime_sec") or 0) + elapsed
                        self._config.set("instances", insts)
                    except Exception:
                        pass
                self._log(f"Minecraft exited with code {code}.", "info" if code == 0 else "warn")
                self._progress("Ready", 0, 100)
                self._emit("game_state", {"running": False, "exit_code": code})
                if code != 0:
                    diag = analyze_crash_log(list(recent_lines), code)
                    if diag:
                        self._emit("crash_diagnosis", diag)
                if on_exit:
                    try:
                        on_exit(code)
                    except Exception:
                        pass
                # Only allow a new launch after all callbacks and cleanup finish.
                if _win_timer_active:
                    set_windows_high_res_timer(False)
                self._active_process = None

        threading.Thread(target=stream_logs, daemon=True).start()
        return {"pid": proc.pid, "version": plan["launch_version"], "java": plan["java_exe"]}

    def kill_game(self) -> dict[str, Any]:
        proc = self._active_process
        if not proc:
            return {"killed": False, "message": "No running game process."}
        if proc.poll() is not None:
            return {"killed": False, "message": "The game has exited and is finishing cleanup."}
        try:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
        finally:
            # The monitor clears the process after streams and overlay have stopped.
            self._log("Terminated active Minecraft process.", "warn")
            self._progress("Ready", 0, 100)
            self._emit("game_state", {"running": False})
        return {"killed": True}

    def tune_active_mod_configs(self, overwrite: bool = False) -> dict[str, Any]:
        inst = self.get_active_instance()
        game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
        return tune_performance_mod_configs(game_dir, overwrite=overwrite)

    def optimize_game_options_now(self, extreme: bool = False) -> dict[str, Any]:
        """Force-apply safe FPS-boosting options.txt settings for the active instance (with .bak backup)."""
        inst = self.get_active_instance()
        game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
        res = apply_safe_game_optimizations(game_dir, extreme=extreme, force_update=True)
        self._log(
            f"Applied {'Extreme' if extreme else 'Pro'} FPS options to {game_dir / 'options.txt'} (backup saved).",
            "success",
        )
        return res

    def optimize_launcher_cache(self) -> dict[str, Any]:
        """Remove temporary modpack/extract archives from cache to free disk space and keep client snappy."""
        keep_names = ["mojang_manifest_v2.json", "adoptium_releases.json", "shaders"]
        rust_res = rust_clean_cache(CACHE_DIR, keep=keep_names) if CACHE_DIR.exists() else None
        if rust_res is not None:
            removed = int(rust_res.get("removed", 0))
            freed_mb = float(rust_res.get("freed_mb", 0.0))
            gc.collect()
            self._log(f"Astren Turbo Clean (Rust): removed {removed} temp items, freed {freed_mb} MB.", "success")
            return {"removed": removed, "removed_files": removed, "freed_mb": freed_mb}

        freed_bytes = 0
        removed = 0
        if CACHE_DIR.exists():
            for item in CACHE_DIR.iterdir():
                if item.name in ("mojang_manifest_v2.json", "adoptium_releases.json", "shaders"):
                    continue
                try:
                    if item.is_dir():
                        size = sum(f.stat().st_size for f in item.rglob("*") if f.is_file())
                        shutil.rmtree(item, ignore_errors=True)
                    else:
                        size = item.stat().st_size
                        item.unlink(missing_ok=True)
                    freed_bytes += size
                    removed += 1
                except OSError:
                    pass
        freed_mb = round(freed_bytes / (1024 * 1024), 2)
        gc.collect()
        self._log(f"Astren Turbo Clean: removed {removed} temp items, freed {freed_mb} MB.", "success")
        return {"removed": removed, "removed_files": removed, "freed_mb": freed_mb}

    def ping_saved_servers(self) -> dict[str, dict[str, Any]]:
        """Concurrently measure TCP latency to all saved Quick-Join servers (Rust-first)."""
        servers = self._config.get("servers", [])
        addrs = [str(s.get("address", "")).strip() for s in servers if s.get("address")]
        if not addrs:
            return {}
        rust_res = rust_ping_servers(addrs, timeout=2.0)
        if rust_res is not None:
            return rust_res
        return ping_servers_batch(addrs, timeout=2.0)

    def restore_options_backup(self) -> dict[str, Any]:
        """Restore original pre-Astren options.txt and mod configs for the active profile."""
        return restore_options_backup(self._active_game_dir())

    def backup_active_instance(self) -> dict[str, Any]:
        """Back up profile data, worlds and packs after the game has stopped."""
        process = getattr(self, "_active_process", None)
        if process is not None and process.poll() is None:
            raise RuntimeError("Close Minecraft before backing up the profile so world data is consistent.")
        inst = self.get_active_instance()
        game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
        backups_dir = CACHE_DIR.parent / "backups"
        backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        slug = _slugify(inst.get("name", "profile"))
        out_zip = backups_dir / f"{slug}-backup-{stamp}-{uuid.uuid4().hex[:8]}.zip"
        tmp_path = None
        files_added = 0
        try:
            with tempfile.NamedTemporaryFile(dir=backups_dir, prefix=".obsidian-backup-", suffix=".part", delete=False) as tmp:
                tmp_path = Path(tmp.name)
            with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                for single in ("options.txt", "servers.dat"):
                    fp = game_dir / single
                    if fp.is_file() and not fp.is_symlink():
                        zf.write(fp, single)
                        files_added += 1
                for sub in ("mods", "config", "saves", "resourcepacks", "shaderpacks", "screenshots"):
                    folder = game_dir / sub
                    if folder.is_dir() and not folder.is_symlink():
                        for item in folder.rglob("*"):
                            if item.is_file() and not item.is_symlink():
                                zf.write(item, item.relative_to(game_dir).as_posix())
                                files_added += 1
            os.replace(tmp_path, out_zip)
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
        size_kb = round(out_zip.stat().st_size / 1024, 1)
        try:
            rust_prune_backups(backups_dir, keep=10)
        except Exception:
            pass
        self._log(f"Profile backup saved: {out_zip.name} ({files_added} files)", "success")
        return {"path": str(out_zip), "filename": out_zip.name, "files": files_added, "size_kb": size_kb}

    # ------------------------------------------------------------------
    # Zero-File-Manager Content Suite: Mods Import, Resource Packs,
    # Shaders, Worlds (Backup / Duplicate / Delete / Import), Screenshots
    # ------------------------------------------------------------------
    def get_internal_mod_status(self) -> dict[str, Any]:
        """Return internal AstrenClient core mod support, integrity, and live telemetry."""
        mc_ver = str(self._config.get("game.version", "1.21.4") or "1.21.4")
        loader = str(self._config.get("game.loader", "fabric") or "fabric")
        gdir = self._active_game_dir()
        supported = supports_obsidian_internal_mod(mc_ver, loader)
        mod_file = gdir / "mods" / INTERNAL_MOD_FILENAME
        return {
            "supported": supported,
            "installed": mod_file.is_file(),
            "mc_version": mc_ver,
            "loader": loader,
            "telemetry": read_obsidian_telemetry(gdir),
        }

    def _active_game_dir(self) -> Path:
        inst = self.get_active_instance()
        gdir = Path(inst.get("game_dir") or MINECRAFT_DIR)
        gdir.mkdir(parents=True, exist_ok=True)
        return gdir

    def import_mod_file(self, src_path: str) -> list[dict[str, Any]]:
        src = Path(src_path)
        if not src.exists() or not src.is_file():
            raise FileNotFoundError("Selected mod file does not exist.")
        if src.suffix.lower() != ".jar":
            raise ValueError("Only .jar Minecraft mod files can be imported.")
        mods_dir = self._active_game_dir() / "mods"
        mods_dir.mkdir(parents=True, exist_ok=True)
        if not zipfile.is_zipfile(src):
            raise ValueError("The selected file is not a valid JAR archive.")
        dest = mods_dir / src.name
        if dest.exists():
            raise FileExistsError(f"A mod named {src.name} already exists in this profile.")
        shutil.copy2(src, dest)
        return self.list_instance_mods()

    def _list_pack_folder(self, subdir: str) -> list[dict[str, Any]]:
        folder = self._active_game_dir() / subdir
        folder.mkdir(parents=True, exist_ok=True)
        rust_items = rust_scan_packs(folder)
        if rust_items is not None:
            return rust_items
        items: list[dict[str, Any]] = []
        for entry in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
            if entry.name.startswith("."):
                continue
            if entry.is_file() and entry.suffix.lower() in (".zip", ".disabled"):
                size_kb = max(1, round(entry.stat().st_size / 1024, 1))
                enabled = not entry.name.endswith(".disabled")
                items.append({
                    "name": entry.name.removesuffix(".disabled").removesuffix(".zip"),
                    "filename": entry.name,
                    "kind": "zip",
                    "size_kb": size_kb,
                    "enabled": enabled,
                })
            elif entry.is_dir():
                total = sum(f.stat().st_size for f in entry.rglob("*") if f.is_file())
                items.append({
                    "name": entry.name,
                    "filename": entry.name,
                    "kind": "folder",
                    "size_kb": max(1, round(total / 1024, 1)),
                    "enabled": True,
                })
        return items

    def list_resource_packs(self) -> list[dict[str, Any]]:
        return [
            p for p in self._list_pack_folder("resourcepacks")
            if p.get("filename") != ASTREN_MUTE_MUSIC_PACK
        ]

    def import_resource_pack(self, src_path: str) -> list[dict[str, Any]]:
        src = Path(src_path)
        if not src.exists() or not src.is_file() or src.suffix.lower() != ".zip":
            raise ValueError("Please choose a valid .zip Resource Pack.")
        target = self._active_game_dir() / "resourcepacks"
        target.mkdir(parents=True, exist_ok=True)
        if not zipfile.is_zipfile(src):
            raise ValueError("The selected resource pack is not a valid ZIP archive.")
        if (target / src.name).exists():
            raise FileExistsError(f"A resource pack named {src.name} already exists.")
        shutil.copy2(src, target / src.name)
        return self.list_resource_packs()

    def delete_resource_pack(self, filename: str) -> list[dict[str, Any]]:
        if Path(filename).name == ASTREN_MUTE_MUSIC_PACK:
            return self.list_resource_packs()
        target = (self._active_game_dir() / "resourcepacks" / Path(filename).name).resolve()
        root = (self._active_game_dir() / "resourcepacks").resolve()
        if root in target.parents and target.exists():
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            else:
                target.unlink(missing_ok=True)
        return self.list_resource_packs()

    def list_shader_packs(self) -> list[dict[str, Any]]:
        return self._list_pack_folder("shaderpacks")

    def import_shader_pack(self, src_path: str) -> list[dict[str, Any]]:
        src = Path(src_path)
        if not src.exists() or not src.is_file() or src.suffix.lower() != ".zip":
            raise ValueError("Please choose a valid .zip Shader Pack.")
        target = self._active_game_dir() / "shaderpacks"
        target.mkdir(parents=True, exist_ok=True)
        if not zipfile.is_zipfile(src):
            raise ValueError("The selected shader pack is not a valid ZIP archive.")
        if (target / src.name).exists():
            raise FileExistsError(f"A shader pack named {src.name} already exists.")
        shutil.copy2(src, target / src.name)
        return self.list_shader_packs()

    def delete_shader_pack(self, filename: str) -> list[dict[str, Any]]:
        target = (self._active_game_dir() / "shaderpacks" / Path(filename).name).resolve()
        root = (self._active_game_dir() / "shaderpacks").resolve()
        if root in target.parents and target.exists():
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            else:
                target.unlink(missing_ok=True)
        return self.list_shader_packs()

    def list_worlds(self) -> list[dict[str, Any]]:
        import base64
        saves_dir = self._active_game_dir() / "saves"
        saves_dir.mkdir(parents=True, exist_ok=True)
        rust_worlds = rust_scan_worlds(saves_dir)
        if rust_worlds is not None:
            return [
                {
                    "name": str(w.get("name") or ""),
                    "size_mb": float(w.get("size_mb") or 0.0),
                    "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(int(w.get("mtime") or 0))),
                    "icon_uri": str(w.get("icon_uri") or ""),
                }
                for w in rust_worlds
            ]
        worlds: list[dict[str, Any]] = []
        for entry in sorted(saves_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not entry.is_dir():
                continue
            total_bytes = sum(f.stat().st_size for f in entry.rglob("*") if f.is_file())
            icon_uri = ""
            icon_file = entry / "icon.png"
            if icon_file.exists() and icon_file.is_file():
                try:
                    icon_uri = "data:image/png;base64," + base64.b64encode(icon_file.read_bytes()).decode("ascii")
                except OSError:
                    icon_uri = ""
            mtime = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.stat().st_mtime))
            worlds.append({
                "name": entry.name,
                "size_mb": round(total_bytes / (1024 * 1024), 2),
                "modified": mtime,
                "icon_uri": icon_uri,
            })
        return worlds

    def _require_game_closed(self, action: str) -> None:
        proc = getattr(self, "_active_process", None)
        if proc is not None and proc.poll() is None:
            raise RuntimeError(f"Close Minecraft before {action}.")
        try:
            import psutil
            game_dir_str = str(self._active_game_dir().resolve()).lower()
            for p in psutil.process_iter(["name", "cmdline"]):
                pname = str(p.info.get("name") or "").lower()
                if pname not in ("java", "javaw", "java.exe", "javaw.exe"):
                    continue
                cmdline = " ".join(str(a) for a in (p.info.get("cmdline") or [])).lower()
                if game_dir_str in cmdline or (("--gamedir" not in cmdline) and ("net.minecraft.client.main.main" in cmdline or "net.fabricmc.loader" in cmdline)):
                    raise RuntimeError(f"Close Minecraft before {action}.")
        except RuntimeError:
            raise
        except Exception:
            pass

    def backup_world(self, world_name: str) -> dict[str, Any]:
        self._require_game_closed("backing up a world")
        saves_dir = (self._active_game_dir() / "saves").resolve()
        target = (saves_dir / Path(world_name).name).resolve()
        if saves_dir not in target.parents or not target.is_dir():
            raise FileNotFoundError("World folder not found.")
        backups_dir = MINECRAFT_DIR.parent / "backups" / "worlds"
        backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        out_zip = backups_dir / f"{target.name}-{stamp}-{uuid.uuid4().hex[:8]}.zip"
        rust_res = rust_archive_dir(target, out_zip, prefix=target.name)
        if rust_res is not None and out_zip.is_file():
            files = int(rust_res.get("files") or 0)
        else:
            files = 0
            with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for f in target.rglob("*"):
                    if f.is_file():
                        zf.write(f, f"{target.name}/{f.relative_to(target).as_posix()}")
                        files += 1
        return {
            "filename": out_zip.name,
            "path": str(out_zip),
            "files": files,
            "size_kb": max(1, round(out_zip.stat().st_size / 1024, 1)),
        }

    def duplicate_world(self, world_name: str) -> list[dict[str, Any]]:
        self._require_game_closed("duplicating a world")
        saves_dir = (self._active_game_dir() / "saves").resolve()
        src = (saves_dir / Path(world_name).name).resolve()
        if saves_dir not in src.parents or not src.is_dir():
            raise FileNotFoundError("World folder not found.")
        idx = 1
        dst = saves_dir / f"{src.name}_Copy"
        while dst.exists():
            idx += 1
            dst = saves_dir / f"{src.name}_Copy{idx}"
        shutil.copytree(src, dst)
        return self.list_worlds()

    def delete_world(self, world_name: str) -> list[dict[str, Any]]:
        self._require_game_closed("deleting a world")
        saves_dir = (self._active_game_dir() / "saves").resolve()
        target = (saves_dir / Path(world_name).name).resolve()
        if saves_dir not in target.parents or not target.is_dir():
            raise FileNotFoundError("World folder not found.")
        shutil.rmtree(target)
        return self.list_worlds()

    def import_world_zip(self, zip_path: str) -> list[dict[str, Any]]:
        self._require_game_closed("importing a world")
        src = Path(zip_path)
        if not src.exists() or not src.is_file() or src.suffix.lower() != ".zip":
            raise ValueError("Please choose a valid .zip Minecraft World.")
        saves_dir = self._active_game_dir() / "saves"
        saves_dir.mkdir(parents=True, exist_ok=True)
        dest_name = src.stem
        dest_dir = saves_dir / dest_name
        idx = 1
        while dest_dir.exists():
            idx += 1
            dest_dir = saves_dir / f"{dest_name}_{idx}"
        # Extract into a disposable sibling directory; a failed import must not
        # appear as a usable world or alter an existing world.
        with tempfile.TemporaryDirectory(prefix=".obsidian-world-", dir=saves_dir) as staging:
            stage = Path(staging) / "world"
            stage.mkdir()
            max_world_bytes = 2 * 1024 * 1024 * 1024  # 2 GiB uncompressed safety cap
            max_world_files = 50_000
            total_extracted = 0
            file_count = 0
            with zipfile.ZipFile(src, "r") as zf:
                infos = zf.infolist()
                if len(infos) > max_world_files:
                    raise ValueError(f"World archive exceeds maximum allowed entry count ({max_world_files}).")
                for member in infos:
                    name = member.filename.replace("\\", "/")
                    parts = PurePosixPath(name).parts
                    if not parts or name.startswith("/") or ".." in parts or ":" in parts[0]:
                        raise ValueError(f"Unsafe world archive path: {member.filename}")
                    if stat.S_ISLNK(member.external_attr >> 16):
                        raise ValueError(f"World archive contains a symbolic link: {member.filename}")
                    out = (stage / Path(*parts)).resolve()
                    if not out.is_relative_to(stage.resolve()):
                        raise ValueError(f"Unsafe world archive path: {member.filename}")
                    if member.is_dir():
                        out.mkdir(parents=True, exist_ok=True)
                    else:
                        file_count += 1
                        if file_count > max_world_files:
                            raise ValueError(f"World archive exceeds maximum allowed file count ({max_world_files}).")
                        out.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(member) as mf, out.open("wb") as of:
                            while True:
                                chunk = mf.read(1024 * 1024)
                                if not chunk:
                                    break
                                total_extracted += len(chunk)
                                if total_extracted > max_world_bytes:
                                    raise ValueError("World archive exceeds maximum uncompressed size limit (2 GB).")
                                of.write(chunk)
            children = [c for c in stage.iterdir() if c.name not in ("__MACOSX", ".DS_Store")]
            world_root = stage
            if len(children) == 1 and children[0].is_dir() and (children[0] / "level.dat").is_file():
                world_root = children[0]
            if not (world_root / "level.dat").is_file():
                raise ValueError("World archive does not contain a Minecraft level.dat file.")
            # Rename on the same filesystem after extraction and validation.
            if dest_dir.exists():
                raise FileExistsError(f"World folder already exists: {dest_dir.name}")
            world_root.rename(dest_dir)
        return self.list_worlds()

    def list_screenshots(self, limit: int = 24) -> list[dict[str, Any]]:
        import base64
        shots_dir = self._active_game_dir() / "screenshots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        items: list[dict[str, Any]] = []
        rust_shots = rust_scan_screenshots(shots_dir, limit=limit)
        if rust_shots is not None:
            for meta in rust_shots[:limit]:
                f = shots_dir / str(meta.get("filename", ""))
                if not f.is_file():
                    continue
                try:
                    raw = f.read_bytes()
                    if len(raw) > 4 * 1024 * 1024:
                        continue
                    mime = "image/png" if f.suffix.lower() == ".png" else "image/jpeg"
                    items.append({
                        "filename": f.name,
                        "size_kb": meta.get("size_kb", max(1, round(len(raw) / 1024, 1))),
                        "width": meta.get("width", 0),
                        "height": meta.get("height", 0),
                        "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(f.stat().st_mtime)),
                        "data_uri": f"data:{mime};base64," + base64.b64encode(raw).decode("ascii"),
                    })
                except OSError:
                    continue
            return items

        files = sorted(
            [f for f in shots_dir.iterdir() if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg")],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for f in files[:limit]:
            try:
                raw = f.read_bytes()
                if len(raw) > 4 * 1024 * 1024:
                    continue
                mime = "image/png" if f.suffix.lower() == ".png" else "image/jpeg"
                items.append({
                    "filename": f.name,
                    "size_kb": max(1, round(len(raw) / 1024, 1)),
                    "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(f.stat().st_mtime)),
                    "data_uri": f"data:{mime};base64," + base64.b64encode(raw).decode("ascii"),
                })
            except OSError:
                continue
        return items

    def delete_screenshot(self, filename: str) -> list[dict[str, Any]]:
        root = (self._active_game_dir() / "screenshots").resolve()
        target = (root / Path(filename).name).resolve()
        if root in target.parents and target.is_file():
            target.unlink(missing_ok=True)
        return self.list_screenshots()

    def install_desktop_shortcut(self) -> dict[str, Any]:
        """Install Astren Client into the Linux Application Menu with zero terminal needed."""
        if not is_linux():
            return {"ok": False, "message": "Desktop menu shortcut installer is for Linux."}
        project_root = Path(__file__).resolve().parent.parent
        apps_dir = Path.home() / ".local" / "share" / "applications"
        apps_dir.mkdir(parents=True, exist_ok=True)
        desktop_file = apps_dir / "astren-client.desktop"
        exec_cmd = f'"{project_root / "run_linux.sh"}"'
        icon_path = project_root / "ui" / "icons" / "astren-256.png"
        desktop_file.write_text(
            f"""[Desktop Entry]
Type=Application
Name=Astren Client
Comment=Next-Gen Minecraft Java Client (Black Diamond Edition)
Exec={exec_cmd}
Icon={icon_path}
Categories=Game;
Terminal=false
StartupWMClass=Astren Client
""",
            encoding="utf-8",
        )
        desktop_file.chmod(0o755)
        return {"ok": True, "path": str(desktop_file), "message": "Added Astren Client to your Linux Applications Menu!"}

    def install_pack_from_url(self, kind: str, title: str, download_url: str, filename: str) -> dict[str, Any]:
        sub = "resourcepacks" if kind == "resourcepack" else "shaderpacks"
        target_dir = self._active_game_dir() / sub
        target_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(filename or f"{_slugify(title)}.zip").name
        dest = target_dir / safe_name
        self._emit("progress", {"stage": f"Downloading {title}...", "percent": 35})
        self._download_file(download_url, dest)
        self._emit("progress", {"stage": f"Installed {title}", "percent": 100})
        return {"kind": kind, "title": title, "filename": dest.name, "path": str(dest)}

    def export_profile_archive(self, instance_id: str | None = None) -> dict[str, Any]:
        """Export a portable .obsprofile.zip containing profile metadata, mods, configs, packs & options.txt."""
        instances = self.list_instances()
        target_id = instance_id or self._config.get("selected_instance_id")
        inst = next((i for i in instances if i.get("id") == target_id), None) or self.get_active_instance()
        gdir = Path(inst.get("game_dir") or MINECRAFT_DIR)
        out_dir = MINECRAFT_DIR.parent / "backups" / "profiles"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        slug = _slugify(inst.get("name") or inst.get("id") or "profile")
        out_zip = out_dir / f"{slug}-{stamp}-{uuid.uuid4().hex[:8]}.obsprofile.zip"
        meta = {
            "format": "obsidian-profile-v1",
            "name": inst.get("name", "Imported Profile"),
            "mc_version": inst.get("mc_version") or self._config.get("last_version", "1.21.4"),
            "loader": inst.get("loader") or self._config.get("last_loader", "fabric"),
            "exported_at": int(time.time()),
        }
        files = 0
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("obsidian_profile.json", json.dumps(meta, indent=2))
            for sub in ("mods", "config", "resourcepacks", "shaderpacks"):
                sub_dir = gdir / sub
                if sub_dir.is_dir():
                    for f in sub_dir.rglob("*"):
                        if f.is_file():
                            zf.write(f, f"{sub}/{f.relative_to(sub_dir).as_posix()}")
                            files += 1
            opts_file = gdir / "options.txt"
            if opts_file.is_file():
                zf.write(opts_file, "options.txt")
                files += 1
        self._log(f"Exported profile '{meta['name']}' ({files} files) -> {out_zip.name}", "success")
        return {
            "filename": out_zip.name,
            "path": str(out_zip),
            "files": files,
            "size_kb": max(1, round(out_zip.stat().st_size / 1024, 1)),
        }

    def import_profile_archive(self, zip_path: str) -> dict[str, Any]:
        """Import a portable .obsprofile.zip into a new isolated Astren Client profile."""
        src = Path(zip_path)
        if not src.exists() or not src.is_file() or not zipfile.is_zipfile(src):
            raise ValueError("Please choose a valid .zip / .obsprofile.zip archive.")
        with zipfile.ZipFile(src, "r") as zf:
            meta: dict[str, Any] = {}
            if "obsidian_profile.json" in zf.namelist():
                meta_entry = zf.getinfo("obsidian_profile.json")
                if meta_entry.file_size > 1024 * 1024:
                    raise ValueError("Profile metadata is too large.")
                try:
                    meta = json.loads(zf.read(meta_entry).decode("utf-8"))
                except (ValueError, UnicodeError) as exc:
                    raise ValueError("Invalid profile metadata.") from exc
                if not isinstance(meta, dict):
                    raise ValueError("Invalid profile metadata.")
            raw_name = str(meta.get("name") or src.stem.replace(".obsprofile", "")).strip()
            clean_name = re.sub(r"[^A-Za-z0-9 _.-]+", "", raw_name).strip()
            if len(clean_name) < 3:
                clean_name = f"Imported-{int(time.time()) % 10000}"
            mc_version = str(meta.get("mc_version") or self._config.get("last_version") or "1.21.4").strip()
            loader = str(meta.get("loader") or "vanilla").strip().lower()
            if loader not in ("vanilla", "fabric", "forge", "neoforge", "quilt"):
                raise ValueError(f"Unsupported profile loader: {loader}")
            slug = _slugify(f"{clean_name}-{uuid.uuid4().hex[:8]}")
            INSTANCES_DIR.mkdir(parents=True, exist_ok=True)
            inst_dir = INSTANCES_DIR / slug
            allowed_roots = {"mods", "config", "resourcepacks", "shaderpacks", "options.txt"}
            extracted = 0
            with tempfile.TemporaryDirectory(prefix=".obsidian-profile-", dir=INSTANCES_DIR) as temp:
                stage = Path(temp) / "profile"
                stage.mkdir()
                for member in zf.infolist():
                    name = member.filename.replace("\\", "/")
                    parts = PurePosixPath(name).parts
                    if not parts or name.startswith("/") or ".." in parts or ":" in parts[0]:
                        raise ValueError(f"Unsafe profile archive path: {member.filename}")
                    if stat.S_ISLNK(member.external_attr >> 16):
                        raise ValueError(f"Profile archive contains a symbolic link: {member.filename}")
                    if member.is_dir() or parts[0] not in allowed_roots:
                        continue
                    if parts[0] == "options.txt" and len(parts) != 1:
                        raise ValueError("Invalid profile options path.")
                    dest = (stage / Path(*parts)).resolve()
                    if not dest.is_relative_to(stage.resolve()):
                        raise ValueError(f"Unsafe profile archive path: {member.filename}")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member) as source, dest.open("wb") as target:
                        shutil.copyfileobj(source, target, length=1024 * 1024)
                    extracted += 1
                if inst_dir.exists():
                    raise FileExistsError(f"Profile destination already exists: {inst_dir.name}")
                stage.rename(inst_dir)
        inst = {
            "id": f"imp-{slug}",
            "name": clean_name[:32],
            "source": loader,
            "mc_version": mc_version,
            "loader": loader,
            "launch_version": "",
            "game_dir": str(inst_dir),
            "icon_url": "",
            "created_at": int(time.time()),
            "playtime_sec": 0,
        }
        self._save_instance(inst)
        self._log(f"Imported profile '{inst['name']}' ({extracted} files)!", "success")
        return {"instance": inst, "extracted_files": extracted}

    def quick_install_modrinth_project(
        self,
        project_id: str,
        title: str,
        project_type: str = "mod",
        mc_version: str = "",
        loader: str = "",
        icon_url: str = "",
    ) -> dict[str, Any]:
        """1-Click install compatible Modrinth mod/pack/shader + auto-install required dependencies."""
        inst = self.get_active_instance()
        target_mc = (mc_version or inst.get("mc_version") or self._config.get("last_version") or "1.21.4").strip()
        target_loader = (loader or inst.get("loader") or self._config.get("last_loader") or "fabric").strip().lower()
        if target_loader in ("", "all", "vanilla") and project_type == "mod":
            target_loader = "fabric"
        mr_key = self._config.get("api_keys.modrinth_api_key", "")

        info = resolve_modrinth_latest_file(
            project_id,
            target_mc,
            "" if project_type in ("resourcepack", "shader") else target_loader,
            api_key=mr_key,
        )
        if not info:
            raise ValueError(f"No compatible file found for {title} on MC {target_mc} ({target_loader}).")

        ptype = (project_type or "mod").lower()
        if ptype in ("resourcepack", "shader"):
            res = self.install_pack_from_url(ptype, title, info["download_url"], info["filename"])
            return {"kind": ptype, "title": title, "filename": res["filename"], "deps_installed": []}

        if ptype == "modpack" or info["filename"].lower().endswith(".mrpack"):
            inst_res = self.install_modrinth_modpack(project_id, title, info["download_url"], info["filename"], icon_url=icon_url)
            return {"kind": "modpack", "title": title, "instance": inst_res, "deps_installed": []}

        main_res = self.install_mod_file(
            project_id, title, info["download_url"], info["filename"],
            mc_version=target_mc, loader=target_loader, icon_url=icon_url,
            sha1=str(info.get("sha1") or ""), size=int(info.get("size") or 0),
        )
        mods_dir = Path(inst.get("game_dir") or MINECRAFT_DIR) / "mods"
        self._record_mod_provenance(
            mods_dir,
            Path(info["filename"]).name,
            source="modhub",
            project_id=str(info.get("project_id") or project_id),
            slug=str(info.get("slug") or ""),
            version_id=str(info.get("version_id") or ""),
            version_number=str(info.get("version_number") or ""),
        )

        # Auto-install required Modrinth dependencies (e.g. Fabric API, Cloth Config, Architectury)
        deps_installed: list[str] = []
        deps_failed: list[str] = []
        raw_deps = [d for d in (info.get("dependencies") or []) if d.get("dependency_type") == "required"]
        for dep in raw_deps:
            dep_pid = str(dep.get("project_id") or "")
            dep_version = str(dep.get("version_id") or "")
            dep_label = dep_pid or (f"version:{dep_version}" if dep_version else "unknown")
            try:
                if dep_version:
                    dep_info = resolve_modrinth_version_file(dep_version, target_mc, target_loader, api_key=mr_key)
                elif dep_pid:
                    dep_info = resolve_modrinth_latest_file(dep_pid, target_mc, target_loader, api_key=mr_key)
                else:
                    dep_info = None
                if dep_info:
                    self.install_mod_file(
                        dep_pid or str(dep_info.get("project_id") or dep_version), dep_info["filename"],
                        dep_info["download_url"], dep_info["filename"], mc_version=target_mc, loader=target_loader,
                        sha1=str(dep_info.get("sha1") or ""), size=int(dep_info.get("size") or 0),
                    )
                    deps_installed.append(dep_info["filename"])
                else:
                    deps_failed.append(dep_label)
            except Exception as exc:
                deps_failed.append(dep_label)
                self._log(f"Required dependency {dep_label} could not be installed: {exc}", "warn")
        if deps_installed:
            self._log(f"Auto-installed {len(deps_installed)} required dependency mod(s) for {title}.", "success")
        return {"kind": "mod", "title": title, "mod": main_res, "deps_installed": deps_installed, "deps_failed": deps_failed}

    # ------------------------------------------------------------------
    # Native Rust-Accelerated Diagnostics, Integrity, Conflicts & NBT
    # ------------------------------------------------------------------
    def check_instance_mod_conflicts(self) -> dict[str, Any]:
        """Detect duplicate jars, duplicate mod IDs, and known mod conflicts (Rust-first)."""
        mods_dir = self._active_game_dir() / "mods"
        rust_res = rust_dedup_mods(mods_dir)
        if isinstance(rust_res, dict):
            return rust_res
        if not mods_dir.is_dir():
            return {"scanned": 0, "exact_duplicates": [], "duplicate_mod_ids": [], "conflicts": [], "healthy": True}
        import hashlib
        by_hash: dict[str, list[str]] = {}
        by_mod_id: dict[str, list[dict[str, str]]] = {}
        active_ids: dict[str, str] = {}
        jars = sorted(
            p for p in mods_dir.iterdir()
            if p.is_file() and (p.name.lower().endswith(".jar") or p.name.lower().endswith(".jar.disabled"))
        )
        for jp in jars:
            h = hashlib.sha256(jp.read_bytes()).hexdigest().lower()
            by_hash.setdefault(h, []).append(jp.name)
            enabled = not jp.name.lower().endswith(".disabled")
            meta = self._read_jar_mod_meta(jp, jp.stem)
            mod_id = str(meta.get("name") or jp.stem).strip().lower()
            if enabled and mod_id:
                active_ids[mod_id] = jp.name
                by_mod_id.setdefault(mod_id, []).append({"filename": jp.name, "version": str(meta.get("version") or "")})
        exact_dups = [{"sha256": k, "files": v} for k, v in by_hash.items() if len(v) > 1]
        dup_ids = [{"mod_id": k, "files": v} for k, v in by_mod_id.items() if len(v) > 1]
        pairs = (
            ("sodium", "optifabric", "Sodium and OptiFabric conflict — remove OptiFabric for maximum FPS."),
            ("sodium", "optifine", "Sodium and OptiFine cannot run together."),
            ("iris", "optifabric", "Iris Shaders replaces OptiFine/OptiFabric."),
            ("lithium", "canary", "Lithium and Canary patch the same server tick logic."),
            ("starlight", "phosphor", "Starlight and Phosphor both replace the lighting engine."),
            ("c2me", "threadtweak", "C2ME and ThreadTweak can cause chunk thread deadlocks."),
        )
        conflicts = [
            {"mods": [a, b], "files": [active_ids[a], active_ids[b]], "reason": reason}
            for a, b, reason in pairs
            if a in active_ids and b in active_ids
        ]
        healthy = not exact_dups and not dup_ids and not conflicts
        return {
            "scanned": len(jars),
            "exact_duplicates": exact_dups,
            "duplicate_mod_ids": dup_ids,
            "conflicts": conflicts,
            "healthy": healthy,
        }

    def verify_instance_integrity(self) -> dict[str, Any]:
        """Verify active instance directory structure and flag zero-byte corrupted files (Rust-first)."""
        game_dir = self._active_game_dir()
        rust_res = rust_verify_dir(game_dir)
        if isinstance(rust_res, dict):
            return rust_res
        if not game_dir.exists():
            return {"ok": False, "error": "Directory does not exist"}
        files = dirs = total_bytes = zero_byte = 0
        for p in game_dir.rglob("*"):
            try:
                if p.is_dir():
                    dirs += 1
                elif p.is_file():
                    files += 1
                    sz = p.stat().st_size
                    total_bytes += sz
                    if sz == 0:
                        zero_byte += 1
            except OSError:
                continue
        return {
            "ok": True,
            "path": str(game_dir),
            "files": files,
            "dirs": dirs,
            "total_bytes": total_bytes,
            "zero_byte_files": zero_byte,
        }

    def scan_all_instances_stats(self) -> dict[str, Any]:
        """Compute storage and mod/world/screenshot telemetry across all instances (Rust-first)."""
        instances_root = CACHE_DIR.parent / "instances"
        rust_res = rust_scan_instances(instances_root)
        if isinstance(rust_res, dict) and "instances" in rust_res:
            return rust_res
        out: list[dict[str, Any]] = []
        if instances_root.is_dir():
            for inst_dir in sorted(p for p in instances_root.iterdir() if p.is_dir()):
                st = rust_dir_stats(inst_dir)
                total_bytes = int(st.get("bytes", 0)) if isinstance(st, dict) else sum(
                    f.stat().st_size for f in inst_dir.rglob("*") if f.is_file()
                )
                mods_dir = inst_dir / "mods"
                mods_en = sum(1 for f in mods_dir.iterdir() if f.is_file() and f.name.lower().endswith(".jar")) if mods_dir.is_dir() else 0
                mods_dis = sum(1 for f in mods_dir.iterdir() if f.is_file() and f.name.lower().endswith(".jar.disabled")) if mods_dir.is_dir() else 0
                saves_dir = inst_dir / "saves"
                worlds = sum(1 for d in saves_dir.iterdir() if d.is_dir()) if saves_dir.is_dir() else 0
                shots_dir = inst_dir / "screenshots"
                shots = sum(1 for f in shots_dir.iterdir() if f.is_file() and f.name.lower().endswith(".png")) if shots_dir.is_dir() else 0
                out.append({
                    "name": inst_dir.name,
                    "path": str(inst_dir),
                    "total_bytes": total_bytes,
                    "size_mb": round(total_bytes / (1024 * 1024), 2),
                    "mods_enabled": mods_en,
                    "mods_disabled": mods_dis,
                    "worlds_count": worlds,
                    "screenshots_count": shots,
                    "has_options": (inst_dir / "options.txt").is_file(),
                    "has_crash_reports": (inst_dir / "crash-reports").is_dir() and any((inst_dir / "crash-reports").iterdir()),
                })
        return {"instances": out}

    def search_instance_logs(self, query: str = "", max_lines: int = 120) -> dict[str, Any]:
        """Search and summarize active instance latest.log (Rust-first)."""
        log_path = self._active_game_dir() / "logs" / "latest.log"
        rust_res = rust_search_logs(log_path, query=query, max_lines=max_lines)
        if isinstance(rust_res, dict):
            return rust_res
        if not log_path.is_file():
            return {"ok": False, "total_lines": 0, "error_count": 0, "warn_count": 0, "fatal_count": 0, "matches": [], "last_errors": []}
        q = (query or "").lower()
        limit = max(1, min(1000, int(max_lines)))
        total = errs = warns = fatals = 0
        matches: list[str] = []
        last_errors: list[str] = []
        with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                line = raw.rstrip("\r\n")
                total += 1
                up = line.upper()
                is_fatal = "FATAL" in up or "EXCEPTION IN THREAD" in up
                is_err = "/ERROR]" in up or "[ERROR]" in up or "CAUSED BY:" in up
                is_warn = "/WARN]" in up or "[WARN]" in up
                if is_fatal:
                    fatals += 1
                if is_err:
                    errs += 1
                if is_warn:
                    warns += 1
                if is_fatal or is_err:
                    last_errors.append(line)
                    if len(last_errors) > 15:
                        last_errors.pop(0)
                if not q or q in line.lower():
                    matches.append(line)
                    if len(matches) > limit:
                        matches.pop(0)
        return {
            "ok": True,
            "total_lines": total,
            "error_count": errs,
            "warn_count": warns,
            "fatal_count": fatals,
            "matches": matches,
            "last_errors": last_errors,
        }

    def read_minecraft_servers_dat(self) -> dict[str, Any]:
        """Read Minecraft servers.dat NBT list from the active instance (Rust-first)."""
        srv_path = self._active_game_dir() / "servers.dat"
        rust_res = rust_parse_servers_dat(srv_path)
        if isinstance(rust_res, dict):
            return rust_res
        return {"ok": srv_path.is_file(), "servers": []}

    def auto_adapt_for_hardware(
        self,
        java_major: int = 21,
        total_ram_mb: int | None = None,
        cpu_cores: int | None = None,
        gpu_name: str | None = None,
        apply_to_disk: bool = True,
    ) -> dict[str, Any]:
        """Guaranteed smart hardware auto-adaptation (RAM clamp, GC selector, GPU-calibrated options & mod configs)."""
        from .hardware_tuner import clamp_safe_ram_mb, detect_hardware_profile
        prof = detect_hardware_profile(
            total_ram_mb=total_ram_mb,
            cpu_cores=cpu_cores,
            gpu_name=gpu_name,
            java_major=java_major,
        )
        safe_ram = clamp_safe_ram_mb(int(prof["ram_mb"]), total_ram_mb=int(prof["total_ram_mb"]))
        min_ram = min(safe_ram, int(prof["min_ram_mb"]))
        jvm_preset = str(prof.get("recommended_jvm_preset") or prof.get("jvm_preset") or "astren_ultra")
        gpu = prof.get("gpu") or {}
        if apply_to_disk:
            self._config.update({
                "java": {
                    "ram_mb": safe_ram,
                    "min_ram_mb": min_ram,
                },
                "optimization": {
                    "jvm_preset": jvm_preset,
                    "process_priority": str(prof.get("process_priority", "normal")),
                    "lite_ui": bool(prof.get("lite_ui", False)),
                    "parallel_downloads": int(prof.get("parallel_downloads", 8)),
                    "hardware_tier": str(prof.get("detected_tier", "medium")),
                },
            })
            game_dir = self._active_game_dir()
            apply_safe_game_optimizations(
                game_dir,
                extreme=bool(prof.get("extreme_options", False) or gpu.get("gpu_class") == "integrated_weak"),
                force_update=False,
            )
            tune_performance_mod_configs(
                game_dir,
                overwrite=False,
                gpu_vendor=str(gpu.get("vendor", "")),
                gpu_class=str(gpu.get("gpu_class", "")),
            )
        return {
            "sub_tier": prof["sub_tier"],
            "detected_tier": prof["detected_tier"],
            "ram_mb": safe_ram,
            "min_ram_mb": min_ram,
            "jvm_preset": jvm_preset,
            "gpu": gpu,
            "recommended_renderer": prof["recommended_renderer"],
            "recommended_pack": prof["recommended_pack"],
        }
