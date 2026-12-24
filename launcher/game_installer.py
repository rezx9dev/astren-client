"""Native high-speed, multi-mirror parallel Game & Mod Loader Installer for Astren Client v2.

Supports Vanilla, Fabric, Quilt, Forge, and NeoForge across Minecraft 1.8.9 through 26.4+
with zero single-point-of-failure hosts, RFC-style IPv4-first dual-stack connections,
automatic BMCLAPI/Maven mirror failover, system libcurl fallback, SHA-1 verification,
and real-time cancellation.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import stat
import tempfile
import struct
import zipfile
from pathlib import Path
from typing import Any, Callable
from concurrent.futures import ThreadPoolExecutor

from .download_manager import (
    DownloadManager,
    build_mirror_urls,
    resilient_fetch_json,
    _download_matches,
)
from .rust_bridge import rust_extract_natives, rust_verify_files

MOJANG_MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
FABRIC_META_BASE = "https://meta.fabricmc.net"
QUILT_META_BASE = "https://meta.quiltmc.org"


def _current_mc_os() -> str:
    if os.name == "nt":
        return "windows"
    if platform.system() == "Darwin":
        return "osx"
    return "linux"


def _current_arch_bits() -> str:
    return "64" if struct.calcsize("P") * 8 >= 64 else "32"


def _rules_allow(rules: list[dict[str, Any]] | None, cur_os: str) -> bool:
    """Apply launcher library rules in order using the actual OS and architecture."""
    if not rules:
        return True
    allowed = False
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("features"):
            continue
        os_info = rule.get("os") or {}
        if not isinstance(os_info, dict):
            continue
        if os_info.get("name") and os_info["name"] != cur_os:
            continue
        try:
            if os_info.get("arch") and not re.search(str(os_info["arch"]), platform.machine(), re.IGNORECASE):
                continue
            if os_info.get("version") and not re.search(str(os_info["version"]), platform.release()):
                continue
        except re.error:
            continue
        allowed = rule.get("action") == "allow"
    return allowed


def maven_coord_to_relpath(coord: str) -> str:
    """Convert 'group:artifact:version[:classifier][@ext]' into a standard Maven relative path."""
    ext = "jar"
    raw = coord.strip()
    if "@" in raw:
        raw, ext = raw.rsplit("@", 1)
    parts = raw.split(":")
    if len(parts) < 3:
        raise ValueError(f"Invalid Maven coordinate: {coord}")
    group = parts[0].replace(".", "/")
    artifact = parts[1]
    version = parts[2]
    classifier = f"-{parts[3]}" if len(parts) >= 4 and parts[3] else ""
    filename = f"{artifact}-{version}{classifier}.{ext}"
    return f"{group}/{artifact}/{version}/{filename}"


def _library_download_items(
    libraries: list[dict[str, Any]],
    minecraft_dir: Path,
    cur_os: str,
    default_repo: str = "https://libraries.minecraft.net/",
) -> tuple[list[dict[str, Any]], list[tuple[Path, list[str]]]]:
    """Build download items and native-jar extraction list from a Minecraft/Fabric/Quilt libraries array."""
    items: list[dict[str, Any]] = []
    native_jars: list[tuple[Path, list[str]]] = []
    seen_dests: set[str] = set()
    arch_bits = _current_arch_bits()

    for lib in libraries or []:
        if not isinstance(lib, dict):
            continue
        if not _rules_allow(lib.get("rules"), cur_os):
            continue

        downloads = lib.get("downloads") or {}
        artifact = downloads.get("artifact") or {}
        if artifact.get("url") and artifact.get("path"):
            dest = str(minecraft_dir / "libraries" / artifact["path"])
            if dest not in seen_dests:
                seen_dests.add(dest)
                items.append({
                    "url": artifact["url"],
                    "dest": dest,
                    "sha1": artifact.get("sha1", ""),
                    "size": int(artifact.get("size") or 0),
                    "fallback_urls": build_mirror_urls(artifact["url"]),
                })
        elif lib.get("name"):
            try:
                rel = maven_coord_to_relpath(str(lib["name"]))
            except ValueError:
                rel = ""
            if rel:
                base_repo = str(lib.get("url") or default_repo).rstrip("/") + "/"
                primary_url = f"{base_repo}{rel}"
                extra = [
                    f"https://maven.fabricmc.net/{rel}",
                    f"https://libraries.minecraft.net/{rel}",
                    f"https://bmclapi2.bangbang93.com/maven/{rel}",
                    f"https://repo1.maven.org/maven2/{rel}",
                ]
                dest = str(minecraft_dir / "libraries" / rel)
                if dest not in seen_dests:
                    seen_dests.add(dest)
                    items.append({
                        "url": primary_url,
                        "dest": dest,
                        "sha1": str(lib.get("sha1") or ""),
                        "size": int(lib.get("size") or 0),
                        "fallback_urls": build_mirror_urls(primary_url, extra_fallbacks=extra),
                    })

        # Handle OS-specific native classifiers (critical for 1.8.9 - 1.18.2)
        natives_map = lib.get("natives") or {}
        classifiers = downloads.get("classifiers") or {}
        native_key = natives_map.get(cur_os)
        if native_key:
            native_key = str(native_key).replace("${arch}", arch_bits)
            nat_dl = classifiers.get(native_key) or {}
            if nat_dl.get("url") and nat_dl.get("path"):
                nat_dest = minecraft_dir / "libraries" / nat_dl["path"]
                nat_dest_str = str(nat_dest)
                if nat_dest_str not in seen_dests:
                    seen_dests.add(nat_dest_str)
                    items.append({
                        "url": nat_dl["url"],
                        "dest": nat_dest_str,
                        "sha1": nat_dl.get("sha1", ""),
                        "size": int(nat_dl.get("size") or 0),
                        "fallback_urls": build_mirror_urls(nat_dl["url"]),
                    })
                excludes = list((lib.get("extract") or {}).get("exclude") or [])
                native_jars.append((nat_dest, excludes))

    return items, native_jars


def _extract_natives(native_jars: list[tuple[Path, list[str]]], natives_dir: Path) -> None:
    if not native_jars:
        return
    natives_dir.mkdir(parents=True, exist_ok=True)
    if rust_extract_natives(native_jars, natives_dir) is not None:
        return
    for jar_path, excludes in native_jars:
        if not jar_path.is_file():
            continue
        try:
            resolved_root = natives_dir.resolve()
            with zipfile.ZipFile(jar_path, "r") as zf:
                for info in zf.infolist():
                    member = info.filename
                    if info.is_dir() or member.endswith("/") or member.startswith("META-INF/"):
                        continue
                    if stat.S_ISLNK(info.external_attr >> 16):
                        continue
                    if any(member.startswith(ex) for ex in excludes):
                        continue
                    target = (natives_dir / Path(member).name) if "/" not in member else (natives_dir / member)
                    # Guard against zip slip
                    try:
                        target.resolve().relative_to(resolved_root)
                    except ValueError:
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if not target.is_file() or target.stat().st_size == 0:
                        tmp_path = None
                        try:
                            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".nat-", delete=False) as tmp:
                                tmp_path = Path(tmp.name)
                                with zf.open(info) as src_f:
                                    shutil.copyfileobj(src_f, tmp)
                            os.replace(tmp_path, target)
                        finally:
                            if tmp_path is not None:
                                tmp_path.unlink(missing_ok=True)
        except Exception:
            continue


class GameInstaller:
    """Fast, multi-mirror, zero-hang Minecraft + Mod Loader installer."""

    def __init__(
        self,
        minecraft_dir: Path,
        downloads: DownloadManager,
        log_fn: Callable[[str, str], None],
        progress_fn: Callable[[str, int, int, str], None],
    ) -> None:
        self.minecraft_dir = minecraft_dir
        self.downloads = downloads
        self._log = log_fn
        self._progress = progress_fn

    def _filter_missing(self, items: list[dict[str, Any]], workers: int) -> list[dict[str, Any]]:
        if not items:
            return []
        missing = rust_verify_files(items, workers=workers)
        if missing is not None:
            return missing
        # The Python fallback must verify checksums too, including same-size corruption.
        with ThreadPoolExecutor(max_workers=max(1, min(4, workers, len(items)))) as pool:
            matches = pool.map(_download_matches, items)
            return [item for item, valid in zip(items, matches) if not valid]

    def install_vanilla(self, mc_version: str, task_id: str, workers: int | None = None) -> str:
        """Install Vanilla Minecraft (client.jar, libraries, natives, logging, and assets) in parallel with multi-mirror failover."""
        cancel_ev = self.downloads.get_cancel_event(task_id)
        w = max(2, min(16, int(workers or self.downloads.default_workers)))
        cur_os = _current_mc_os()

        self.downloads.check_cancelled(task_id)
        self.downloads.update_task(task_id, force=True, stage=f"Fetching Mojang manifest for {mc_version}...", workers=w)
        self._progress(f"Fetching Mojang manifest for {mc_version}...", 2, 100, task_id)

        manifest = resilient_fetch_json(
            MOJANG_MANIFEST_URL,
            session=self.downloads._session,
            cache_key="mojang_version_manifest_v2",
            cancel_event=cancel_ev,
        )
        ver_entry = next((v for v in (manifest.get("versions") or []) if v.get("id") == mc_version), None)
        if not ver_entry or not ver_entry.get("url"):
            raise ValueError(f"Minecraft version '{mc_version}' was not found in the Mojang manifest.")

        self.downloads.check_cancelled(task_id)
        self.downloads.update_task(task_id, force=True, stage=f"Fetching metadata for Minecraft {mc_version}...")
        v_json = resilient_fetch_json(
            str(ver_entry["url"]),
            session=self.downloads._session,
            cache_key=f"mojang_version_{mc_version}",
            cancel_event=cancel_ev,
        )

        ver_dir = self.minecraft_dir / "versions" / mc_version
        ver_dir.mkdir(parents=True, exist_ok=True)
        (ver_dir / f"{mc_version}.json").write_text(json.dumps(v_json, indent=2), encoding="utf-8")

        items: list[dict[str, Any]] = []

        # 1) Client JAR
        client_dl = (v_json.get("downloads") or {}).get("client") or {}
        if client_dl.get("url"):
            items.append({
                "url": client_dl["url"],
                "dest": str(ver_dir / f"{mc_version}.jar"),
                "sha1": client_dl.get("sha1", ""),
                "size": int(client_dl.get("size") or 0),
                "fallback_urls": build_mirror_urls(client_dl["url"]),
            })

        # 2) Libraries & OS natives
        lib_items, native_jars = _library_download_items(
            v_json.get("libraries") or [],
            self.minecraft_dir,
            cur_os,
            default_repo="https://libraries.minecraft.net/",
        )
        items.extend(lib_items)

        # 3) Logging config (optional)
        log_file = ((v_json.get("logging") or {}).get("client") or {}).get("file") or {}
        if log_file.get("url") and log_file.get("id"):
            log_dest = self.minecraft_dir / "assets" / "log_configs" / str(log_file["id"])
            items.append({
                "url": log_file["url"],
                "dest": str(log_dest),
                "sha1": log_file.get("sha1", ""),
                "size": int(log_file.get("size") or 0),
                "fallback_urls": build_mirror_urls(log_file["url"]),
            })

        # 4) Asset index & objects
        asset_idx = v_json.get("assetIndex") or {}
        if asset_idx.get("url") and asset_idx.get("id"):
            self.downloads.check_cancelled(task_id)
            idx_id = str(asset_idx["id"])
            idx_path = self.minecraft_dir / "assets" / "indexes" / f"{idx_id}.json"
            idx_path.parent.mkdir(parents=True, exist_ok=True)
            idx_json = resilient_fetch_json(
                str(asset_idx["url"]),
                session=self.downloads._session,
                cache_key=f"mojang_asset_index_{idx_id}",
                cancel_event=cancel_ev,
            )
            idx_path.write_text(json.dumps(idx_json), encoding="utf-8")
            objects = idx_json.get("objects") or {}
            seen_hashes: set[str] = set()
            for obj in objects.values():
                h = str(obj.get("hash") or "")
                if len(h) >= 4 and h not in seen_hashes:
                    seen_hashes.add(h)
                    obj_url = f"https://resources.download.minecraft.net/{h[:2]}/{h}"
                    items.append({
                        "url": obj_url,
                        "dest": str(self.minecraft_dir / "assets" / "objects" / h[:2] / h),
                        "sha1": h,
                        "size": int(obj.get("size") or 0),
                        "fallback_urls": build_mirror_urls(obj_url),
                    })

        self.downloads.check_cancelled(task_id)
        missing = self._filter_missing(items, workers=w)
        if missing:
            self._log(f"Downloading {len(missing)}/{len(items)} files for Minecraft {mc_version} ({w}x parallel)...", "info")
            res = self.downloads.download_batch_parallel(
                task_id,
                missing,
                workers=w,
                stage_prefix=f"Minecraft {mc_version}",
                on_progress=lambda stg, cur, tot: self._progress(stg, cur, tot, task_id),
            )
            if int(res.get("failed") or 0) > 0:
                # Final targeted retry pass for any stragglers
                still_missing = self._filter_missing(missing, workers=w)
                if still_missing:
                    self._log(f"Retrying {len(still_missing)} remaining files via mirrors...", "warn")
                    res2 = self.downloads.download_batch_parallel(
                        task_id,
                        still_missing,
                        workers=min(w, 6),
                        stage_prefix=f"Recovering {mc_version}",
                        on_progress=lambda stg, cur, tot: self._progress(stg, cur, tot, task_id),
                    )
                    if int(res2.get("failed") or 0) > 0:
                        failed_names = ", ".join(Path(it["dest"]).name for it in still_missing[:3])
                        raise RuntimeError(f"Minecraft {mc_version} installation is incomplete; failed files: {failed_names}.")
        else:
            self._log(f"All {len(items)} files for Minecraft {mc_version} verified locally.", "info")

        _extract_natives(native_jars, ver_dir / "natives")
        return mc_version

    def install_fabric(self, mc_version: str, task_id: str, workers: int | None = None, loader_version: str | None = None) -> str:
        """Native zero-MLL Fabric installer with automatic BMCLAPI mirror failover and parallel library downloads."""
        cancel_ev = self.downloads.get_cancel_event(task_id)
        w = max(2, min(16, int(workers or self.downloads.default_workers)))
        cur_os = _current_mc_os()

        # 1) Ensure Vanilla base files are ready first
        self.install_vanilla(mc_version, task_id=task_id, workers=w)
        self.downloads.check_cancelled(task_id)

        # 2) Fetch available Fabric loader builds for this MC version (with automatic mirror + curl failover)
        self.downloads.update_task(task_id, force=True, stage=f"Resolving Fabric Loader for {mc_version}...")
        self._progress(f"Resolving Fabric Loader for {mc_version}...", 5, 100, task_id)

        loaders_url = f"{FABRIC_META_BASE}/v2/versions/loader/{mc_version}"
        loaders = resilient_fetch_json(
            loaders_url,
            session=self.downloads._session,
            cache_key=f"fabric_loaders_{mc_version}",
            cancel_event=cancel_ev,
        )
        if not isinstance(loaders, list) or len(loaders) == 0:
            raise ValueError(
                f"Fabric does not have a loader release for Minecraft {mc_version} yet. Choose Vanilla or a Fabric-supported version."
            )

        if loader_version:
            chosen = next((item for item in loaders if isinstance(item, dict) and (item.get("loader") or {}).get("version") == loader_version), None)
            if not chosen:
                raise ValueError(f"Fabric loader {loader_version} is not available for Minecraft {mc_version}.")
        else:
            chosen = next(
                (item for item in loaders if isinstance(item, dict) and (item.get("loader") or {}).get("stable")),
                loaders[0],
            )
        loader_ver = str((chosen.get("loader") or {}).get("version") or "").strip()
        if not loader_ver:
            raise ValueError(f"Could not determine a valid Fabric loader version for Minecraft {mc_version}.")

        # 3) Fetch exact Fabric launch profile JSON
        self.downloads.check_cancelled(task_id)
        self.downloads.update_task(task_id, force=True, stage=f"Fetching Fabric {loader_ver} profile...")
        profile_url = f"{FABRIC_META_BASE}/v2/versions/loader/{mc_version}/{loader_ver}/profile/json"
        profile_json = resilient_fetch_json(
            profile_url,
            session=self.downloads._session,
            cache_key=f"fabric_profile_{mc_version}_{loader_ver}",
            cancel_event=cancel_ev,
        )
        if not isinstance(profile_json, dict) or not profile_json.get("id"):
            raise RuntimeError(f"Invalid Fabric profile metadata received for {mc_version} ({loader_ver}).")

        profile_id = str(profile_json["id"]).strip()
        if not profile_json.get("jar"):
            profile_json["jar"] = mc_version
        prof_dir = self.minecraft_dir / "versions" / profile_id
        prof_dir.mkdir(parents=True, exist_ok=True)
        (prof_dir / f"{profile_id}.json").write_text(json.dumps(profile_json, indent=2), encoding="utf-8")
        base_jar = self.minecraft_dir / "versions" / mc_version / f"{mc_version}.jar"
        prof_jar = prof_dir / f"{profile_id}.jar"
        if base_jar.is_file() and base_jar.stat().st_size > 0:
            if not prof_jar.is_file() or prof_jar.stat().st_size != base_jar.stat().st_size:
                shutil.copy2(base_jar, prof_jar)

        # 4) Download all Fabric Maven libraries in parallel with multi-mirror failover
        lib_items, native_jars = _library_download_items(
            profile_json.get("libraries") or [],
            self.minecraft_dir,
            cur_os,
            default_repo="https://maven.fabricmc.net/",
        )
        missing = self._filter_missing(lib_items, workers=w)
        if missing:
            self._log(f"Downloading {len(missing)} Fabric {loader_ver} libraries ({w}x parallel)...", "info")
            res = self.downloads.download_batch_parallel(
                task_id,
                missing,
                workers=w,
                stage_prefix=f"Fabric {loader_ver}",
                on_progress=lambda stg, cur, tot: self._progress(stg, cur, tot, task_id),
            )
            if int(res.get("failed") or 0) > 0:
                still_missing = self._filter_missing(missing, workers=w)
                if still_missing:
                    res2 = self.downloads.download_batch_parallel(
                        task_id,
                        still_missing,
                        workers=min(w, 6),
                        stage_prefix=f"Recovering Fabric {loader_ver}",
                        on_progress=lambda stg, cur, tot: self._progress(stg, cur, tot, task_id),
                    )
                    if int(res2.get("failed") or 0) > 0:
                        failed_names = ", ".join(Path(it["dest"]).name for it in still_missing[:3])
                        raise RuntimeError(f"Failed to download Fabric libraries ({failed_names}) from all mirrors.")

        _extract_natives(native_jars, prof_dir / "natives")
        self._log(f"Fabric {loader_ver} for Minecraft {mc_version} installed cleanly ({profile_id}).", "info")
        return profile_id

    def install_quilt(self, mc_version: str, task_id: str, workers: int | None = None, loader_version: str | None = None) -> str:
        """Native zero-MLL Quilt installer with multi-mirror failover and parallel library downloads."""
        cancel_ev = self.downloads.get_cancel_event(task_id)
        w = max(2, min(16, int(workers or self.downloads.default_workers)))
        cur_os = _current_mc_os()

        self.install_vanilla(mc_version, task_id=task_id, workers=w)
        self.downloads.check_cancelled(task_id)

        self.downloads.update_task(task_id, force=True, stage=f"Resolving Quilt Loader for {mc_version}...")
        loaders_url = f"{QUILT_META_BASE}/v3/versions/loader/{mc_version}"
        loaders = resilient_fetch_json(
            loaders_url,
            session=self.downloads._session,
            cache_key=f"quilt_loaders_{mc_version}",
            cancel_event=cancel_ev,
        )
        if not isinstance(loaders, list) or len(loaders) == 0:
            raise ValueError(
                f"Quilt does not have a loader release for Minecraft {mc_version} yet. Choose Fabric or Vanilla."
            )

        if loader_version:
            chosen = next((item for item in loaders if isinstance(item, dict) and (item.get("loader") or {}).get("version") == loader_version), None)
            if not chosen:
                raise ValueError(f"Quilt loader {loader_version} is not available for Minecraft {mc_version}.")
        else:
            chosen = next(
                (item for item in loaders if isinstance(item, dict) and "beta" not in str((item.get("loader") or {}).get("version") or "").lower()),
                loaders[0],
            )
        loader_ver = str((chosen.get("loader") or {}).get("version") or "").strip()
        if not loader_ver:
            raise ValueError(f"Could not determine a valid Quilt loader version for Minecraft {mc_version}.")

        self.downloads.check_cancelled(task_id)
        profile_url = f"{QUILT_META_BASE}/v3/versions/loader/{mc_version}/{loader_ver}/profile/json"
        profile_json = resilient_fetch_json(
            profile_url,
            session=self.downloads._session,
            cache_key=f"quilt_profile_{mc_version}_{loader_ver}",
            cancel_event=cancel_ev,
        )
        if not isinstance(profile_json, dict) or not profile_json.get("id"):
            raise RuntimeError(f"Invalid Quilt profile metadata received for {mc_version} ({loader_ver}).")

        profile_id = str(profile_json["id"]).strip()
        if not profile_json.get("jar"):
            profile_json["jar"] = mc_version
        prof_dir = self.minecraft_dir / "versions" / profile_id
        prof_dir.mkdir(parents=True, exist_ok=True)
        (prof_dir / f"{profile_id}.json").write_text(json.dumps(profile_json, indent=2), encoding="utf-8")
        base_jar = self.minecraft_dir / "versions" / mc_version / f"{mc_version}.jar"
        prof_jar = prof_dir / f"{profile_id}.jar"
        if base_jar.is_file() and base_jar.stat().st_size > 0:
            if not prof_jar.is_file() or prof_jar.stat().st_size != base_jar.stat().st_size:
                shutil.copy2(base_jar, prof_jar)

        lib_items, native_jars = _library_download_items(
            profile_json.get("libraries") or [],
            self.minecraft_dir,
            cur_os,
            default_repo="https://maven.quiltmc.org/repository/release/",
        )
        missing = self._filter_missing(lib_items, workers=w)
        if missing:
            self._log(f"Downloading {len(missing)} Quilt {loader_ver} libraries ({w}x parallel)...", "info")
            res = self.downloads.download_batch_parallel(
                task_id,
                missing,
                workers=w,
                stage_prefix=f"Quilt {loader_ver}",
                on_progress=lambda stg, cur, tot: self._progress(stg, cur, tot, task_id),
            )
            if int(res.get("failed") or 0) > 0:
                still_missing = self._filter_missing(missing, workers=w)
                if still_missing:
                    res2 = self.downloads.download_batch_parallel(
                        task_id,
                        still_missing,
                        workers=min(w, 6),
                        stage_prefix=f"Recovering Quilt {loader_ver}",
                        on_progress=lambda stg, cur, tot: self._progress(stg, cur, tot, task_id),
                    )
                    if int(res2.get("failed") or 0) > 0:
                        raise RuntimeError(f"Failed to download Quilt libraries for {mc_version} from all mirrors.")

        _extract_natives(native_jars, prof_dir / "natives")
        self._log(f"Quilt {loader_ver} for Minecraft {mc_version} installed cleanly ({profile_id}).", "info")
        return profile_id

    def verify_version_json_libraries(self, version_id: str, task_id: str, workers: int | None = None) -> None:
        """Verify and download any missing libraries declared in a Forge/NeoForge/custom version JSON."""
        json_path = self.minecraft_dir / "versions" / version_id / f"{version_id}.json"
        if not json_path.is_file():
            raise FileNotFoundError(f"Version metadata is missing: {json_path}")
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Invalid version metadata: {json_path}") from exc
        w = max(2, min(16, int(workers or self.downloads.default_workers)))
        cur_os = _current_mc_os()
        lib_items, native_jars = _library_download_items(
            data.get("libraries") or [],
            self.minecraft_dir,
            cur_os,
            default_repo="https://libraries.minecraft.net/",
        )
        missing = self._filter_missing(lib_items, workers=w)
        if missing:
            self._log(f"Verifying & downloading {len(missing)} extra loader libraries for {version_id}...", "info")
            result = self.downloads.download_batch_parallel(
                task_id,
                missing,
                workers=w,
                stage_prefix=f"Libraries {version_id}",
                on_progress=lambda stg, cur, tot: self._progress(stg, cur, tot, task_id),
            )
            if int(result.get("failed") or 0):
                raise RuntimeError(f"Could not download all libraries for {version_id}.")
        _extract_natives(native_jars, self.minecraft_dir / "versions" / version_id / "natives")

    def verify_version_ready_fast(self, version_id: str, workers: int | None = None) -> None:
        """Fast local integrity check (<15ms via Rust) for an already-installed version + its parent; repairs only missing files."""
        v_dir = self.minecraft_dir / "versions" / version_id
        v_json_path = v_dir / f"{version_id}.json"
        if not v_json_path.is_file():
            raise FileNotFoundError(f"Version metadata is missing: {v_json_path}")
        try:
            v_data = json.loads(v_json_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Invalid version metadata: {v_json_path}") from exc
        w = max(2, min(16, int(workers or self.downloads.default_workers)))
        cur_os = _current_mc_os()

        items: list[dict[str, Any]] = []
        native_jars: list[tuple[Path, list[str]]] = []

        inherits = str(v_data.get("inheritsFrom") or "").strip()
        if inherits:
            p_dir = self.minecraft_dir / "versions" / inherits
            p_json_path = p_dir / f"{inherits}.json"
            p_jar_path = p_dir / f"{inherits}.jar"
            if not p_json_path.is_file() or not p_jar_path.is_file() or p_jar_path.stat().st_size == 0:
                tid = self.downloads.create_task(f"Repair Minecraft {inherits}", category="game", stage=f"Verifying {inherits}...")
                try:
                    self.install_vanilla(inherits, task_id=tid, workers=w)
                    self.downloads.complete_task(tid, stage=f"Minecraft {inherits} Verified")
                except Exception as exc:
                    self.downloads.fail_task(tid, str(exc))
                    raise
            else:
                try:
                    p_data = json.loads(p_json_path.read_text(encoding="utf-8", errors="ignore"))
                    p_libs, p_nats = _library_download_items(p_data.get("libraries") or [], self.minecraft_dir, cur_os)
                    items.extend(p_libs)
                    native_jars.extend(p_nats)
                except Exception:
                    pass

        libs, nats = _library_download_items(v_data.get("libraries") or [], self.minecraft_dir, cur_os)
        items.extend(libs)
        native_jars.extend(nats)

        missing = self._filter_missing(items, workers=w)
        if missing:
            tid = self.downloads.create_task(f"Repair {version_id}", category="game", stage=f"Downloading {len(missing)} missing libraries...")
            try:
                self._log(f"Repairing {len(missing)} missing libraries for {version_id}...", "warn")
                result = self.downloads.download_batch_parallel(
                    tid,
                    missing,
                    workers=w,
                    stage_prefix=f"Repair {version_id}",
                    on_progress=lambda stg, cur, tot: self._progress(stg, cur, tot, tid),
                )
                if int(result.get("failed") or 0):
                    raise RuntimeError(f"Could not repair all libraries for {version_id}.")
                self.downloads.complete_task(tid, stage=f"Repaired {version_id}")
            except Exception as exc:
                self.downloads.fail_task(tid, str(exc))
                raise
        # Ensure child loader profile also has "jar": inherits and a valid {version_id}.jar so Knot/MLL always finds the game JAR
        if inherits:
            p_jar_path = self.minecraft_dir / "versions" / inherits / f"{inherits}.jar"
            v_jar_path = v_dir / f"{version_id}.jar"
            if not v_data.get("jar"):
                v_data["jar"] = inherits
                try:
                    v_json_path.write_text(json.dumps(v_data, indent=2), encoding="utf-8")
                except OSError:
                    pass
            if p_jar_path.is_file() and p_jar_path.stat().st_size > 0:
                if not v_jar_path.is_file() or v_jar_path.stat().st_size != p_jar_path.stat().st_size:
                    try:
                        shutil.copy2(p_jar_path, v_jar_path)
                    except OSError:
                        pass

        natives_target = (self.minecraft_dir / "versions" / (inherits or version_id) / "natives")
        _extract_natives(native_jars, natives_target)
