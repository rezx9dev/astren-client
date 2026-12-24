"""Cross-platform OS, architecture, XDG directory, and Linux gaming tool detection for Astren Client."""

from __future__ import annotations

import functools
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def is_windows() -> bool:
    return sys.platform.startswith("win") or os.name == "nt"


def is_linux() -> bool:
    return sys.platform.startswith("linux")


def is_macos() -> bool:
    return sys.platform == "darwin"


def get_adoptium_os_arch() -> tuple[str, str]:
    """Map current host OS and CPU architecture to Adoptium API parameters."""
    if is_windows():
        os_name = "windows"
    elif is_macos():
        os_name = "mac"
    else:
        os_name = "linux"

    machine = (platform.machine() or "x86_64").lower()
    if machine in ("x86_64", "amd64", "x64"):
        arch = "x64"
    elif machine in ("aarch64", "arm64"):
        arch = "aarch64"
    elif machine.startswith("arm"):
        arch = "arm"
    elif machine in ("i386", "i686", "x86"):
        arch = "x32"
    else:
        arch = "x64"
    return os_name, arch


def get_app_data_root() -> Path:
    """Return the platform-appropriate user data root directory (XDG compliant on Linux)."""
    if is_windows():
        return Path(os.environ.get("APPDATA", Path.home()))
    if is_macos():
        return Path.home() / "Library" / "Application Support"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    if xdg:
        return Path(xdg)
    return Path.home() / ".local" / "share"


def get_linux_distro_name() -> str:
    """Read PRETTY_NAME from /etc/os-release on Linux."""
    if not is_linux():
        return ""
    os_release = Path("/etc/os-release")
    if not os_release.exists():
        return "Linux"
    try:
        for line in os_release.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return "Linux"


def get_linux_display_server() -> str:
    """Detect Wayland vs X11 session on Linux."""
    if not is_linux():
        return ""
    session = (os.environ.get("XDG_SESSION_TYPE") or "").strip().lower()
    if session in ("wayland", "x11"):
        return session.upper() if session == "x11" else "Wayland"
    if os.environ.get("WAYLAND_DISPLAY"):
        return "Wayland"
    if os.environ.get("DISPLAY"):
        return "X11"
    return "Headless"


@functools.lru_cache(maxsize=1)
def _detect_platform_info_cached() -> dict[str, Any]:
    os_name, arch = get_adoptium_os_arch()
    gamemode_bin = shutil.which("gamemoderun") if is_linux() else None
    mangohud_bin = shutil.which("mangohud") if is_linux() else None
    distro = get_linux_distro_name()
    display = get_linux_display_server()

    if is_linux():
        label = f"{distro or 'Linux'} ({arch})"
    elif is_windows():
        win_lbl = get_windows_version_label() or "Windows"
        label = f"{win_lbl} ({arch})"
    else:
        mac_lbl = get_macos_version_label() or "macOS"
        label = f"{mac_lbl} ({arch})"

    return {
        "os": os_name,
        "arch": arch,
        "is_linux": is_linux(),
        "is_windows": is_windows(),
        "is_macos": is_macos(),
        "macos_device": detect_macos_device_family(),
        "macos_power": get_macos_power_info(),
        "macos_low_power": get_macos_low_power_mode(),
        "macos_rosetta": is_macos_rosetta(),
        "windows_power": get_windows_power_info(),
        "windows_gaming": get_windows_gaming_features(),
        "distro": distro,
        "display_server": display,
        "label": label,
        "has_gamemode": bool(gamemode_bin),
        "gamemode_path": gamemode_bin or "",
        "has_mangohud": bool(mangohud_bin),
        "mangohud_path": mangohud_bin or "",
    }


def detect_platform_info() -> dict[str, Any]:
    """Return cached platform & Linux gaming capabilities for the UI and launch engine."""
    return dict(_detect_platform_info_cached())


def classify_macos_model(hw_model: str = "") -> str:
    """Map Apple sysctl hw.model identifier to friendly Mac family (MacBook Pro/Air, iMac, Mac mini, Mac Studio)."""
    raw = (hw_model or "").strip()
    if not raw and is_macos():
        try:
            proc = subprocess.run(["sysctl", "-n", "hw.model"], capture_output=True, text=True, timeout=2)
            raw = (proc.stdout or "").strip()
        except Exception:
            raw = ""
    m = raw.lower()
    if not m:
        return "Mac"
    if "macbookpro" in m:
        return "MacBook Pro"
    if "macbookair" in m:
        return "MacBook Air"
    if "macbook" in m:
        return "MacBook"
    if "imac" in m:
        return "iMac"
    if "macmini" in m:
        return "Mac mini"
    if "macstudio" in m:
        return "Mac Studio"
    if "macpro" in m:
        return "Mac Pro"
    return "Mac"


def detect_macos_device_family() -> str:
    """Detect the current MacBook / iMac / Mac desktop family on macOS."""
    if not is_macos():
        return ""
    try:
        out = subprocess.check_output(
            ["sysctl", "-n", "hw.model"],
            text=True,
            timeout=1.5,
            stderr=subprocess.DEVNULL,
        ).strip()
        return classify_macos_model(out)
    except Exception:
        return "Mac"


def get_macos_power_info() -> dict[str, Any]:
    """Return MacBook/iMac power source (AC vs Battery) and charge percentage on macOS."""
    if not is_macos():
        return {"supported": False, "on_ac": True, "percent": None}
    try:
        out = subprocess.check_output(
            ["pmset", "-g", "batt"],
            text=True,
            timeout=1.5,
            stderr=subprocess.DEVNULL,
        )
        low = out.lower()
        on_ac = "ac power" in low or "battery" not in low
        m = re.search(r"(\d{1,3})%", out)
        pct = int(m.group(1)) if m else None
        return {"supported": True, "on_ac": on_ac, "percent": pct}
    except Exception:
        return {"supported": True, "on_ac": True, "percent": None}


def is_macos_rosetta() -> bool:
    """Detect if running under Rosetta 2 translation on Apple Silicon."""
    if not is_macos():
        return False
    try:
        out = subprocess.check_output(
            ["sysctl", "-n", "sysctl.proc_translated"],
            text=True,
            timeout=1.0,
            stderr=subprocess.DEVNULL,
        ).strip()
        return out == "1"
    except Exception:
        return False


def send_macos_notification(title: str, message: str) -> bool:
    """Send a native macOS Notification Center alert via osascript (non-blocking)."""
    if not is_macos() or not shutil.which("osascript"):
        return False
    safe_t = (title or "Astren Client").replace("\\", "\\\\").replace('"', '\\"')
    safe_m = (message or "").replace("\\", "\\\\").replace('"', '\\"')
    try:
        subprocess.Popen(
            ["osascript", "-e", f'display notification "{safe_m}" with title "{safe_t}"'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception:
        return False


def get_windows_version_label() -> str:
    """Distinguish Windows 11 (build >= 22000) vs Windows 10 cleanly."""
    if not is_windows():
        return ""
    try:
        ver = sys.getwindowsversion()
        build = int(getattr(ver, "build", 0))
        if build >= 22000:
            return f"Windows 11 (Build {build})"
        if build > 0:
            return f"Windows 10 (Build {build})"
    except Exception:
        pass
    return "Windows"


def get_windows_power_info() -> dict[str, Any]:
    """Zero-subprocess Windows AC vs Battery & charge % detection via GetSystemPowerStatus."""
    if not is_windows():
        return {"supported": False, "on_ac": True, "percent": None}
    try:
        import ctypes

        class _SYSTEM_POWER_STATUS(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_byte),
                ("BatteryFlag", ctypes.c_byte),
                ("BatteryLifePercent", ctypes.c_byte),
                ("SystemStatusFlag", ctypes.c_byte),
                ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong),
            ]

        status = _SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            ac = status.ACLineStatus
            pct = int(status.BatteryLifePercent)
            on_ac = (ac != 0)
            return {
                "supported": True,
                "on_ac": on_ac,
                "percent": pct if 0 <= pct <= 100 else None,
            }
    except Exception:
        pass
    return {"supported": True, "on_ac": True, "percent": None}


def get_macos_version_label(release: str = "") -> str:
    """Return friendly macOS version label (e.g., macOS 15 Sequoia, macOS 14 Sonoma)."""
    ver = (release or "").strip()
    if not ver:
        if not is_macos():
            return ""
        try:
            ver = (platform.mac_ver()[0] or "").strip()
        except Exception:
            ver = ""
    if not ver:
        return "macOS"
    major_str = ver.split(".", 1)[0]
    names = {
        "26": "Tahoe",
        "15": "Sequoia",
        "14": "Sonoma",
        "13": "Ventura",
        "12": "Monterey",
        "11": "Big Sur",
    }
    codename = names.get(major_str, "")
    return f"macOS {ver} {codename}".strip() if codename else f"macOS {ver}"


def get_macos_low_power_mode() -> bool:
    """Detect if macOS Low Power Mode is currently enabled via pmset."""
    if not is_macos():
        return False
    try:
        out = subprocess.check_output(
            ["pmset", "-g"],
            text=True,
            timeout=1.5,
            stderr=subprocess.DEVNULL,
        )
        m = re.search(r"lowpowermode\s+(\d)", out, re.IGNORECASE)
        return bool(m and m.group(1) == "1")
    except Exception:
        return False


def get_windows_gaming_features() -> dict[str, Any]:
    """Zero-subprocess Windows Game Mode and HAGS (Hardware-Accelerated GPU Scheduling) detection via winreg."""
    if not is_windows():
        return {"supported": False, "game_mode": None, "hags_enabled": None}
    game_mode: bool | None = None
    hags_enabled: bool | None = None
    try:
        import winreg  # type: ignore[import-not-found]

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\GameBar") as k:
                val, _ = winreg.QueryValueEx(k, "AutoGameModeEnabled")
                game_mode = bool(int(val) == 1)
        except OSError:
            game_mode = True  # Windows 10/11 defaults Game Mode ON when key absent
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers") as k:
                val, _ = winreg.QueryValueEx(k, "HwSchMode")
                hags_enabled = bool(int(val) == 2)
        except OSError:
            pass
    except Exception:
        pass
    return {"supported": True, "game_mode": game_mode, "hags_enabled": hags_enabled}
