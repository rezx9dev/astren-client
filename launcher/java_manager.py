"""Cross-platform Java Runtime Manager powered by Eclipse Adoptium API (Windows, Linux, macOS; Java 26 down to 8)."""

from __future__ import annotations

import gc
import hashlib
import os
import platform
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import threading
import uuid
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from .apis import HTTP_SESSION, fetch_adoptium_available_releases, fetch_adoptium_binary_info
from .config import JAVA_DIR, ConfigStore
from .platform_utils import get_adoptium_os_arch, is_linux, is_macos, is_windows
from .rust_bridge import rust_check_java_installs, rust_safe_extract_zip

ProgressCallback = Callable[[str, int, int], None]


def parse_java_major(java_exe: Path) -> int | None:
    """Detect major Java version by running `java -version`."""
    try:
        kwargs: dict[str, Any] = {"capture_output": True, "text": True, "timeout": 6}
        if is_windows():
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run([str(java_exe), "-version"], **kwargs)
        output = (proc.stderr or "") + "\n" + (proc.stdout or "")
        match = re.search(r'version\s+"(\d+)(?:\.(\d+))?', output)
        if not match:
            return None
        first = int(match.group(1))
        second = int(match.group(2) or 0)
        return second if first == 1 and second > 0 else first
    except Exception:
        return None


def recommend_java_major(mc_version: str) -> int:
    """Recommend the ideal Java major version for a given Minecraft version ID."""
    v = (mc_version or "").strip()
    m_modern = re.match(r"^(\d+)\.(\d+)", v)
    if m_modern:
        major = int(m_modern.group(1))
        minor = int(m_modern.group(2))
        if major >= 26:
            return 25
        if major == 1:
            if minor >= 21:
                return 21
            if minor == 20:
                patch_m = re.match(r"^1\.20\.(\d+)", v)
                patch = int(patch_m.group(1)) if patch_m else 0
                return 21 if patch >= 5 else 17
            if minor >= 17:
                return 17
            return 8
    m_snap = re.match(r"^(\d{2})w", v)
    if m_snap:
        yr = int(m_snap.group(1))
        if yr >= 26:
            return 25
        if yr >= 24:
            return 21
        if yr >= 21:
            return 17
        return 8
    return 21


def _safe_extract_tar(archive_path: Path, target_root: Path) -> None:
    """Extract a JDK tar only when paths and links remain inside its root."""
    root = target_root.resolve()
    with tarfile.open(archive_path, "r:*") as tf:
        members = tf.getmembers()
        for member in members:
            destination = (root / member.name).resolve()
            if not destination.is_relative_to(root):
                raise RuntimeError(f"Blocked unsafe tar member path: {member.name}")
            if member.issym() or member.islnk():
                base = destination.parent if member.issym() else root
                if not (base / member.linkname).resolve().is_relative_to(root):
                    raise RuntimeError(f"Blocked unsafe tar link: {member.name}")
            elif not (member.isfile() or member.isdir()):
                raise RuntimeError(f"Blocked unsupported tar member: {member.name}")
        tf.extractall(target_root, members=members)


class JavaManager:
    """Discovers local Java runtimes across Windows/Linux/macOS and downloads Java 26..8 from Adoptium API."""

    def __init__(self, config: ConfigStore) -> None:
        self._config = config
        self._install_lock = threading.Lock()
        self._local_cache: list[dict[str, Any]] | None = None
        self._local_cache_ts: float = 0.0

    def invalidate_cache(self) -> None:
        self._local_cache = None
        self._local_cache_ts = 0.0

    def detect_local_javas(self, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Scan client-managed and system-installed Java executables (cached for 180s)."""
        now = time.time()
        if not force_refresh and self._local_cache is not None and (now - self._local_cache_ts) < 180:
            return self._local_cache

        candidates: list[Path] = []
        exe_name = "java.exe" if is_windows() else "java"

        # 0. Fast native Rust Java directory pre-scan when astren-core is available
        rust_scan_dirs: list[Path] = []
        if JAVA_DIR.exists():
            rust_scan_dirs.append(JAVA_DIR)
        if is_linux():
            for r in (Path("/usr/lib/jvm"), Path("/usr/lib64/jvm"), Path.home() / ".jdks"):
                if r.exists():
                    rust_scan_dirs.append(r)
        if rust_scan_dirs:
            rust_javas = rust_check_java_installs(rust_scan_dirs)
            if isinstance(rust_javas, dict):
                for item in rust_javas.get("installs") or []:
                    jp = item.get("path") if isinstance(item, dict) else None
                    if jp:
                        candidates.append(Path(jp))

        # 1. Client-managed Java runtimes
        if JAVA_DIR.exists():
            for exe in JAVA_DIR.glob(f"**/bin/{exe_name}"):
                candidates.append(exe)

        # 2. JAVA_HOME environment variable
        java_home = os.environ.get("JAVA_HOME", "").strip()
        if java_home:
            jh_exe = Path(java_home) / "bin" / exe_name
            if jh_exe.exists():
                candidates.append(jh_exe)

        # 3. OS-specific standard JVM locations
        if is_windows():
            for root_env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
                base = os.environ.get(root_env)
                if not base:
                    continue
                for vendor in ("Java", "Eclipse Adoptium", "AdoptOpenJDK", "Microsoft", "Zulu", "BellSoft", "Amazon Corretto", "Semeru", "GraalVM"):
                    folder = Path(base) / vendor
                    if folder.exists():
                        for exe in folder.glob(f"**/bin/{exe_name}"):
                            candidates.append(exe)
            for extra_root in (Path.home() / ".jdks", Path.home() / "scoop" / "apps"):
                if extra_root.exists():
                    for pattern in (f"*/bin/{exe_name}", f"*/*/bin/{exe_name}", f"*/current/bin/{exe_name}"):
                        for exe in extra_root.glob(pattern):
                            candidates.append(exe)
        elif is_linux():
            linux_roots = (
                Path("/usr/lib/jvm"),
                Path("/usr/lib64/jvm"),
                Path("/usr/java"),
                Path("/opt"),
                Path.home() / ".sdkman" / "candidates" / "java",
                Path.home() / ".jdks",
                Path.home() / ".local" / "share" / "mise" / "installs" / "java",
            )
            for root in linux_roots:
                if not root.exists():
                    continue
                for pattern in (f"*/bin/{exe_name}", f"*/*/bin/{exe_name}"):
                    for exe in root.glob(pattern):
                        candidates.append(exe)
        elif is_macos():
            # Fast targeted patterns avoid walking all of /opt/homebrew/Cellar
            mac_jvm_roots = (
                Path("/Library/Java/JavaVirtualMachines"),
                Path.home() / "Library" / "Java" / "JavaVirtualMachines",
                Path.home() / ".sdkman" / "candidates" / "java",
                Path.home() / ".asdf" / "installs" / "java",
                Path.home() / ".local" / "share" / "mise" / "installs" / "java",
                Path.home() / ".jdks",
            )
            for root in mac_jvm_roots:
                if root.exists():
                    for pattern in (f"*/Contents/Home/bin/{exe_name}", f"*/bin/{exe_name}", f"*/*/bin/{exe_name}"):
                        for exe in root.glob(pattern):
                            candidates.append(exe)
            for brew_root in (Path("/opt/homebrew/opt"), Path("/usr/local/opt")):
                if brew_root.exists():
                    for pattern in (f"openjdk*/libexec/openjdk.jdk/Contents/Home/bin/{exe_name}", f"openjdk*/bin/{exe_name}"):
                        for exe in brew_root.glob(pattern):
                            candidates.append(exe)

        # 4. PATH lookup
        which_java = shutil.which("java")
        if which_java:
            candidates.append(Path(which_java))

        seen: set[str] = set()
        unique_paths: list[str] = []
        for exe in candidates:
            try:
                resolved = str(exe.resolve())
            except OSError:
                continue
            key = resolved.lower() if is_windows() else resolved
            if key in seen or not Path(resolved).is_file():
                continue
            seen.add(key)
            unique_paths.append(resolved)

        managed_root = str(JAVA_DIR.resolve())
        found: list[dict[str, Any]] = []
        if unique_paths:
            with ThreadPoolExecutor(max_workers=min(8, len(unique_paths))) as pool:
                majors = list(pool.map(lambda p: parse_java_major(Path(p)), unique_paths))
            for resolved, major in zip(unique_paths, majors):
                if major is not None:
                    key = resolved.lower() if is_windows() else resolved
                    managed = (managed_root.lower() in key) if is_windows() else (managed_root in key)
                    found.append(
                        {
                            "path": resolved,
                            "major": major,
                            "managed": managed,
                            "label": f"Java {major}" + (" (Astren)" if managed else " (System)"),
                        }
                    )

        found.sort(key=lambda item: (item["major"], item["managed"]), reverse=True)
        self._local_cache = found
        self._local_cache_ts = time.time()
        return found

    def get_java_catalog(self, force_refresh: bool = False) -> dict[str, Any]:
        """Return Adoptium available releases (26 down to 8) paired with local installation status."""
        local = self.detect_local_javas(force_refresh=force_refresh)
        local_by_major: dict[int, dict[str, Any]] = {}
        for item in local:
            local_by_major.setdefault(item["major"], item)

        try:
            rel_data = fetch_adoptium_available_releases(force_refresh=force_refresh)
            available = sorted(
                {int(v) for v in rel_data.get("available_releases", []) if int(v) >= 8},
                reverse=True,
            )
            lts_set = {int(v) for v in rel_data.get("available_lts_releases", [8, 11, 17, 21, 25])}
            api_ok = True
        except Exception:
            available = [26, 25, 24, 23, 22, 21, 20, 19, 18, 17]
            lts_set = {17, 21, 25}
            api_ok = False

        for core in (26, 25, 21, 17):
            if core not in available:
                available.append(core)
        available = sorted(set(available), reverse=True)

        rec_map = {
            26: "Latest / Future MC",
            25: "MC 26+ / Next-Gen",
            21: "MC 1.20.5 – 1.21.x (Recommended)",
            17: "MC 1.20 – 1.20.4",
        }

        os_name, arch = get_adoptium_os_arch()
        runtimes = []
        for major in available:
            installed_item = local_by_major.get(major)
            runtimes.append(
                {
                    "major": major,
                    "is_lts": major in lts_set,
                    "installed": installed_item is not None,
                    "path": installed_item["path"] if installed_item else "",
                    "managed": installed_item["managed"] if installed_item else False,
                    "recommended_for": rec_map.get(major, "LTS Runtime" if major in lts_set else "Standard Runtime"),
                }
            )

        return {
            "api_online": api_ok,
            "source": f"Adoptium ({os_name}/{arch})",
            "runtimes": runtimes,
            "local_javas": local,
        }

    def install_java_version(
        self, major_version: int, progress: ProgressCallback | None = None
    ) -> dict[str, Any]:
        with self._install_lock:
            return self._install_java_version(major_version, progress)

    def _install_java_version(
        self, major_version: int, progress: ProgressCallback | None = None
    ) -> dict[str, Any]:
        """Download, validate and stage a Java runtime before replacing an existing one."""
        os_name, arch = get_adoptium_os_arch()
        info = fetch_adoptium_binary_info(int(major_version))
        if not info:
            raise RuntimeError(
                f"Adoptium API did not return a {os_name}/{arch} binary for Java {major_version}."
            )

        target_root = JAVA_DIR / f"java-{major_version}"
        filename = Path(str(info["filename"])).name
        if not filename or filename != info["filename"]:
            raise ValueError("Invalid Java archive filename.")
        archive_path = JAVA_DIR / filename
        JAVA_DIR.mkdir(parents=True, exist_ok=True)

        if progress:
            progress(f"Downloading Java {major_version} ({os_name}/{arch})...", 0, info.get("size", 0))

        from .download_manager import _curl_download_file
        part_path = JAVA_DIR / (filename + ".part")
        expected_size = int(info.get("size") or 0)
        expected_hash = str(info.get("checksum") or "").lower()

        def valid_download(path: Path) -> bool:
            if not path.is_file() or path.stat().st_size == 0:
                return False
            if expected_size and path.stat().st_size != expected_size:
                return False
            if expected_hash:
                digest = hashlib.sha256()
                with path.open("rb") as file:
                    for chunk in iter(lambda: file.read(1024 * 1024), b""):
                        digest.update(chunk)
                return digest.hexdigest().lower() == expected_hash
            return True
        dl_ok = False
        last_exc: Exception | None = None
        for _attempt in range(2):
            try:
                with HTTP_SESSION.get(info["download_url"], stream=True, timeout=(10, 60)) as resp:
                    resp.raise_for_status()
                    total = int(resp.headers.get("content-length") or info.get("size") or 0)
                    downloaded = 0
                    with open(part_path, "wb") as fh:
                        for chunk in resp.iter_content(chunk_size=1024 * 256):
                            if not chunk:
                                continue
                            fh.write(chunk)
                            downloaded += len(chunk)
                            if progress:
                                progress(f"Downloading Java {major_version}...", downloaded, total)
                if not valid_download(part_path):
                    raise RuntimeError("Java archive failed size or SHA-256 verification.")
                os.replace(part_path, archive_path)
                dl_ok = True
                break
            except Exception as exc:
                last_exc = exc
                part_path.unlink(missing_ok=True)
        if not dl_ok:
            for ipv4 in (True, False):
                if _curl_download_file(info["download_url"], part_path, timeout_sec=180, force_ipv4=ipv4) and valid_download(part_path):
                    os.replace(part_path, archive_path)
                    dl_ok = True
                    break
                part_path.unlink(missing_ok=True)
        if not dl_ok:
            part_path.unlink(missing_ok=True)
            if last_exc is not None:
                raise last_exc
            raise RuntimeError(f"Failed to download Java {major_version} from Adoptium.")

        if progress:
            progress(f"Extracting Java {major_version}...", 100, 100)
        with tempfile.TemporaryDirectory(prefix=f".java-{major_version}-", dir=JAVA_DIR) as tmp:
            stage = Path(tmp) / "runtime"
            stage.mkdir()
            low_name = archive_path.name.lower()
            if low_name.endswith(".zip"):
                if rust_safe_extract_zip(archive_path, stage) is None:
                    with zipfile.ZipFile(archive_path, "r") as zf:
                        for entry in zf.infolist():
                            name = entry.filename.replace("\\", "/")
                            parts = Path(name).parts
                            if not parts or name.startswith("/") or ".." in parts or ":" in parts[0]:
                                raise ValueError(f"Unsafe Java archive path: {entry.filename}")
                            if stat.S_ISLNK(entry.external_attr >> 16):
                                raise ValueError(f"Java ZIP contains a symbolic link: {entry.filename}")
                        zf.extractall(stage)
            elif low_name.endswith((".tar.gz", ".tgz", ".tar.xz")):
                _safe_extract_tar(archive_path, stage)
            else:
                raise RuntimeError(f"Unsupported Adoptium archive format: {archive_path.name}")
            java_exes = list(stage.glob("**/bin/java.exe")) if is_windows() else list(stage.glob("**/bin/java"))
            if not java_exes:
                raise RuntimeError(f"Extracted Java {major_version}, but java executable was not found.")
            candidate = java_exes[0].resolve()
            if not candidate.is_relative_to(stage.resolve()):
                raise RuntimeError("Java executable resolves outside the extracted runtime.")
            if not is_windows():
                candidate.chmod(candidate.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            detected = parse_java_major(candidate)
            if detected != int(major_version):
                raise RuntimeError(f"Extracted runtime is not a working Java {major_version} (detected: {detected}).")
            relative_java = candidate.relative_to(stage.resolve())
            backup = JAVA_DIR / f".java-{major_version}-backup-{uuid.uuid4().hex}"
            had_previous = target_root.exists()
            if had_previous:
                os.replace(target_root, backup)
            try:
                os.replace(stage, target_root)
            except Exception:
                if had_previous:
                    os.replace(backup, target_root)
                raise
            if had_previous:
                shutil.rmtree(backup)
            java_bin = target_root / relative_java
        archive_path.unlink(missing_ok=True)

        self.invalidate_cache()
        gc.collect()
        return {
            "major": int(major_version),
            "path": str(java_bin),
            "release_name": info["release_name"],
        }

    def resolve_java_for_launch(self, mc_version: str) -> tuple[str, int]:
        """Return (java_exe_path, detected_major_version) with unambiguous Auto vs Manual rules."""
        mode = self._config.get("java.mode", "auto")
        manual_path = (self._config.get("java.manual_path", "") or "").strip()
        preferred = str(self._config.get("java.preferred_version", "auto") or "auto")
        local = self.detect_local_javas()

        if mode == "manual":
            if manual_path and Path(manual_path).exists():
                return manual_path, (parse_java_major(Path(manual_path)) or 21)
            if preferred != "auto":
                try:
                    pref_major = int(preferred)
                    for item in local:
                        if item["major"] == pref_major:
                            return item["path"], item["major"]
                except ValueError:
                    pass

        needed = recommend_java_major(mc_version)
        exact = next((item for item in local if item["major"] == needed), None)
        if exact:
            return exact["path"], exact["major"]

        # Legacy 1.8.9 - 1.16.5 (especially Forge/OptiFine) require Java 8; auto-install before falling back
        if needed == 8:
            try:
                installed = self.install_java_version(8)
                return installed["path"], int(installed["major"])
            except Exception:
                pass

        higher = [item for item in local if item["major"] >= needed]
        if higher:
            higher.sort(key=lambda i: i["major"])
            return higher[0]["path"], higher[0]["major"]

        # A runtime older than the game's minimum cannot launch the game.
        # Install the required version instead of returning a known-bad Java.
        installed = self.install_java_version(needed)
        return installed["path"], int(installed["major"])


def _macos_java_arch_priority(java_bin: Path) -> int:
    """On Apple Silicon (arm64), strongly prefer native ARM64 JDKs over Rosetta x86_64 JDKs."""
    if not is_macos():
        return 0
    if platform.machine().lower() not in ("arm64", "aarch64"):
        return 0
    s = str(java_bin).lower()
    if "/opt/homebrew/" in s or "aarch64" in s or "arm64" in s:
        return 0
    if "/usr/local/" in s or "x86_64" in s or "x64" in s:
        return 2
    return 1
