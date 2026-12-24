"""Safe GitHub Release checker & non-destructive self-updater for Astren Client."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

import requests

from . import __version__
from .config import APP_DIR, CONFIG_PATH

BACKUPS_DIR = APP_DIR / "backups"

GITHUB_OWNER = "rezx9dev"
GITHUB_REPO = "astren-client"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"


def parse_semver(raw: str) -> tuple[int, ...]:
    """Parse tag strings like 'v2.1.0', 'V2.1', or '2.1.0-stable' into comparable int tuples."""
    cleaned = re.sub(r"^[vV]+", "", (raw or "").strip())
    core = cleaned.split("-", 1)[0].split("+", 1)[0]
    nums = [int(x) for x in re.findall(r"\d+", core)]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])


def is_windows_installed_mode() -> bool:
    """Return True when running from a Windows NSIS-installed directory (Uninstall.exe present)."""
    if not sys.platform.startswith("win") or not getattr(sys, "frozen", False):
        return False
    exe_dir = Path(sys.executable).resolve().parent
    return (exe_dir / "Uninstall.exe").is_file()


def _select_platform_asset(
    assets: list[dict[str, Any]],
    *,
    is_win: bool | None = None,
    win_installed: bool | None = None,
    is_mac: bool | None = None,
    mac_arch: str | None = None,
) -> dict[str, Any] | None:
    if not assets:
        return None
    on_win = sys.platform.startswith("win") if is_win is None else is_win
    on_mac = (sys.platform == "darwin") if is_mac is None else is_mac
    mach = (mac_arch or (os.uname().machine if hasattr(os, "uname") else "x86_64")).lower()
    arch = "arm64" if ("arm64" in mach or "aarch64" in mach) else "x86_64"

    if on_win:
        installed = is_windows_installed_mode() if win_installed is None else win_installed
        if installed:
            for asset in assets:
                name = str(asset.get("name") or "").lower()
                if name.endswith(".exe") and "setup" in name:
                    return asset
        else:
            for asset in assets:
                name = str(asset.get("name") or "").lower()
                if name.endswith(".exe") and "setup" not in name:
                    return asset
        for asset in assets:
            if str(asset.get("name") or "").lower().endswith(".exe"):
                return asset
    elif on_mac:
        arch_tokens = ("arm64", "aarch64", "apple-silicon") if arch == "arm64" else ("x86_64", "intel")
        for asset in assets:
            low = str(asset.get("name") or "").lower()
            if low.endswith(".dmg") and (any(t in low for t in arch_tokens) or "universal" in low):
                return asset
        for asset in assets:
            if str(asset.get("name") or "").lower().endswith(".dmg"):
                return asset
        for asset in assets:
            low = str(asset.get("name") or "").lower()
            if low.endswith(".zip") and ("macos" in low or "darwin" in low):
                return asset
    else:
        linux_arch = "aarch64" if arch == "arm64" else "x86_64"
        for asset in assets:
            name = str(asset.get("name") or "")
            low = name.lower()
            if low.endswith(".appimage") and "installer" not in low and (linux_arch in low or "x86_64" in low):
                return asset
        for asset in assets:
            if str(asset.get("name") or "").lower().endswith(".appimage"):
                return asset
    return assets[0]


def check_for_launcher_update(timeout: float = 10.0) -> dict[str, Any]:
    """Check GitHub Releases for a newer Astren Client release."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"AstrenClient/{__version__}",
    }
    resp = requests.get(LATEST_RELEASE_API, headers=headers, timeout=timeout)
    if resp.status_code == 404:
        return {
            "ok": True,
            "up_to_date": True,
            "update_available": False,
            "current_version": __version__,
            "latest_version": __version__,
            "release_url": RELEASES_PAGE_URL,
            "release_notes": "",
        }
    resp.raise_for_status()
    data = resp.json()

    tag = str(data.get("tag_name") or __version__).strip()
    latest_tuple = parse_semver(tag)
    current_tuple = parse_semver(__version__)
    is_newer = latest_tuple > current_tuple
    assets = data.get("assets") or []
    asset = _select_platform_asset(assets)
    asset_name = str(asset.get("name") or "") if asset else ""
    asset_sha256 = ""
    if asset_name:
        # Look for SHA256SUMS.txt / checksums.txt / <asset_name>.sha256 in the same GitHub release
        for cand in assets:
            cname = str(cand.get("name") or "").lower()
            curl = str(cand.get("browser_download_url") or "")
            if not _is_allowed_release_url(curl):
                continue
            if cname in ("sha256sums.txt", "checksums.txt", "sha256.txt", f"{asset_name.lower()}.sha256"):
                try:
                    cresp = requests.get(curl, headers=headers, timeout=timeout)
                    if cresp.ok:
                        for line in cresp.text.splitlines():
                            parts = line.strip().split()
                            if len(parts) == 1 and len(parts[0]) == 64 and cname.endswith(".sha256"):
                                asset_sha256 = parts[0].lower()
                                break
                            if len(parts) >= 2 and len(parts[0]) == 64:
                                base = Path(parts[1].lstrip("*").lstrip("./")).name.lower()
                                if base == asset_name.lower():
                                    asset_sha256 = parts[0].lower()
                                    break
                except Exception:
                    pass
                if asset_sha256:
                    break

    return {
        "ok": True,
        "up_to_date": not is_newer,
        "update_available": is_newer,
        "current_version": __version__,
        "latest_version": tag.lstrip("vV") or __version__,
        "tag_name": tag,
        "release_name": str(data.get("name") or tag),
        "release_url": str(data.get("html_url") or RELEASES_PAGE_URL),
        "release_notes": str(data.get("body") or "")[:4000],
        "published_at": str(data.get("published_at") or ""),
        "asset_name": asset_name,
        "asset_url": str(asset.get("browser_download_url") or "") if asset else "",
        "asset_size": int(asset.get("size") or 0) if asset else 0,
        "asset_sha256": asset_sha256,
    }


def backup_user_config_before_update() -> Path:
    """Create a safety backup of config.json in BACKUPS_DIR before applying any update."""
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_zip = BACKUPS_DIR / f"pre-update-v{__version__}-{stamp}.zip"
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        if CONFIG_PATH.is_file():
            zf.write(CONFIG_PATH, "config.json")
    if os.name != "nt":
        try:
            os.chmod(out_zip, 0o600)
        except OSError:
            pass
    return out_zip


def _build_windows_portable_swap_script(staged_exe: Path, target_exe: Path, pid: int) -> str:
    """Generate a self-deleting Windows batch script to swap a running portable .exe after exit."""
    return (
        "@echo off\r\n"
        "setlocal\r\n"
        f":waitloop\r\n"
        f'tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul\r\n'
        "if not errorlevel 1 (\r\n"
        "  ping -n 2 127.0.0.1 >nul\r\n"
        "  goto waitloop\r\n"
        ")\r\n"
        f'move /Y "{staged_exe}" "{target_exe}" >nul\r\n'
        f'start "" "{target_exe}"\r\n'
        'del "%~f0"\r\n'
    )


def verify_update_sha256(file_path: Path, expected_or_manifest: str | Path) -> dict[str, Any]:
    """Verify an update archive's SHA-256 using native Rust core with Python hashlib fallback."""
    try:
        from .rust_bridge import rust_sha256_verify
        rust_res = rust_sha256_verify(file_path, expected_or_manifest)
        if isinstance(rust_res, dict) and "ok" in rust_res:
            return rust_res
    except Exception:
        pass
    import hashlib
    h = hashlib.sha256()
    size = 0
    with open(file_path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            size += len(chunk)
            h.update(chunk)
    actual = h.hexdigest().lower()
    exp_str = str(expected_or_manifest).strip()
    expected = ""
    exp_path = Path(exp_str)
    if exp_path.is_file():
        target = file_path.name.lower()
        for line in exp_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and len(parts[0]) == 64:
                base = Path(parts[1].lstrip("*").lstrip("./")).name.lower()
                if base == target:
                    expected = parts[0].lower()
                    break
    else:
        expected = exp_str.lower()
    return {"ok": bool(expected and actual == expected), "actual": actual, "expected": expected, "bytes": size}


def _is_allowed_release_url(url: str) -> bool:
    """Allow only official rezx9dev/astren-client GitHub release download URLs (no path traversal)."""
    from urllib.parse import unquote, urlparse
    u = (url or "").strip()
    parsed = urlparse(u)
    if parsed.scheme != "https" or parsed.netloc.lower() != "github.com":
        return False
    decoded_path = unquote(unquote(parsed.path))
    if ".." in parsed.path or ".." in decoded_path or "\\" in parsed.path or "\\" in decoded_path:
        return False
    prefix = f"/{GITHUB_OWNER.lower()}/{GITHUB_REPO.lower()}/releases/download/"
    return parsed.path.lower().startswith(prefix) and len(parsed.path) > len(prefix)


_ALLOWED_REDIRECT_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
})
MAX_UPDATE_BYTES = 512 * 1024 * 1024  # 512 MB safety ceiling against unbounded streams


def _is_allowed_redirect_url(url: str) -> bool:
    """Verify final redirected download URL stayed on official HTTPS GitHub CDN hosts."""
    from urllib.parse import urlparse

    u = (url or "").strip()
    if not u:
        return True
    parsed = urlparse(u)
    return parsed.scheme == "https" and (parsed.hostname or "").lower() in _ALLOWED_REDIRECT_HOSTS


def _is_valid_sha256_input(expected_sha256: str) -> bool:
    exp = (expected_sha256 or "").strip()
    if not exp:
        return False
    if Path(exp).is_file():
        return True
    return len(exp) == 64 and all(c in "0123456789abcdefABCDEF" for c in exp)


def apply_launcher_update(asset_url: str, asset_name: str = "", expected_sha256: str = "") -> dict[str, Any]:
    """Download and apply an update safely with mandatory repo-pinning & SHA-256 verification."""
    url = (asset_url or "").strip()
    if not _is_allowed_release_url(url):
        raise ValueError(f"Invalid release URL: only https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/download/ is permitted.")
    if not _is_valid_sha256_input(expected_sha256):
        raise ValueError("Mandatory SHA-256 checksum (64-hex or manifest file) is required to apply launcher updates.")

    backup_path = backup_user_config_before_update()
    updates_dir = APP_DIR / "updates"
    updates_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(asset_name or "AstrenClient-update").name
    tmp_file = Path(tempfile.mkdtemp(dir=str(updates_dir))) / safe_name

    with requests.get(url, stream=True, timeout=60, verify=True, headers={"User-Agent": f"AstrenClient/{__version__}"}) as resp:
        resp.raise_for_status()
        final_url = getattr(resp, "url", "")
        if isinstance(final_url, str) and final_url and not _is_allowed_redirect_url(final_url):
            raise ValueError(f"Blocked untrusted update redirect target: {final_url}")
        downloaded = 0
        with open(tmp_file, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    downloaded += len(chunk)
                    if downloaded > MAX_UPDATE_BYTES:
                        fh.close()
                        tmp_file.unlink(missing_ok=True)
                        raise ValueError("Update payload exceeded 512 MB safety limit.")
                    fh.write(chunk)

    ver = verify_update_sha256(tmp_file, expected_sha256)
    if not ver.get("ok"):
        tmp_file.unlink(missing_ok=True)
        raise ValueError(f"Update SHA-256 verification failed (expected {ver.get('expected')}, got {ver.get('actual')}).")

    appimage_env = os.environ.get("APPIMAGE", "").strip()
    installed_appimage = APP_DIR / "AstrenClient.AppImage"

    if not sys.platform.startswith("win") and safe_name.lower().endswith(".appimage"):
        target = Path(appimage_env) if appimage_env and Path(appimage_env).parent.exists() else installed_appimage
        staged = target.with_suffix(".AppImage.new")
        shutil.copy2(tmp_file, staged)
        staged.chmod(staged.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        os.replace(staged, target)
        return {
            "ok": True,
            "applied": True,
            "restart_required": True,
            "target_path": str(target),
            "backup_path": str(backup_path),
            "message": f"Updated AppImage in place ({target}). All worlds, mods, and settings are preserved.",
        }

    if sys.platform.startswith("win") and safe_name.lower().endswith(".exe"):
        final_exe = updates_dir / safe_name
        shutil.move(str(tmp_file), str(final_exe))
        if "setup" in safe_name.lower():
            subprocess.Popen([str(final_exe)], close_fds=True)
            return {
                "ok": True,
                "applied": True,
                "restart_required": True,
                "target_path": str(final_exe),
                "backup_path": str(backup_path),
                "message": f"Update installer launched ({final_exe}). User data in AppData is preserved.",
            }
        if getattr(sys, "frozen", False):
            target_exe = Path(sys.executable).resolve()
            swap_cmd = updates_dir / "apply_portable_update.cmd"
            swap_cmd.write_text(
                _build_windows_portable_swap_script(final_exe, target_exe, os.getpid()),
                encoding="utf-8",
            )
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(["cmd", "/c", str(swap_cmd)], close_fds=True, creationflags=creationflags)
            return {
                "ok": True,
                "applied": True,
                "portable_mode": True,
                "restart_required": True,
                "target_path": str(target_exe),
                "backup_path": str(backup_path),
                "message": f"Portable update staged ({target_exe}). Close Astren Client to finish swapping automatically.",
            }

    if sys.platform == "darwin" and safe_name.lower().endswith(".dmg"):
        final_dmg = updates_dir / safe_name
        shutil.move(str(tmp_file), str(final_dmg))
        subprocess.Popen(["open", str(final_dmg)], close_fds=True)
        return {
            "ok": True,
            "applied": True,
            "restart_required": True,
            "target_path": str(final_dmg),
            "backup_path": str(backup_path),
            "message": f"Opened macOS update disk image ({final_dmg}). Drag AstrenClient.app to Applications to finish updating.",
        }

    final_pkg = updates_dir / safe_name
    shutil.move(str(tmp_file), str(final_pkg))
    return {
        "ok": True,
        "applied": False,
        "restart_required": False,
        "target_path": str(final_pkg),
        "backup_path": str(backup_path),
        "message": f"Downloaded update package to {final_pkg}. User data is preserved.",
    }
