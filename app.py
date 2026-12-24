"""Astren Client — Single-Application Desktop Entry Point."""

from __future__ import annotations

import atexit
import gc
from collections import deque
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from typing import Any

def _configure_linux_graphics_env() -> None:
    """Silence Intel Haswell Vulkan / libva iHD & hybrid_drv_video errors and stabilize WebKitGTK on Linux."""
    if not sys.platform.startswith("linux"):
        return
    # Silence noisy libva iHD / hybrid_drv_video probe errors
    os.environ.setdefault("LIBVA_MESSAGING_LEVEL", "0")
    os.environ.setdefault("MESA_LOG_LEVEL", "error")
    # Prevent WebKitGTK DMABUF / Haswell Vulkan glitches & stderr spam
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
    os.environ.setdefault("ANV_ENABLE_PIPELINE_CACHE", "1")
    # Disable QtWebEngine VA-API probe that logs hybrid_drv_video.so errors on Optimus/Fedora
    os.environ.setdefault(
        "QTWEBENGINE_CHROMIUM_FLAGS",
        "--disable-features=VaapiVideoDecoder,VaapiVideoEncoder --ignore-gpu-blocklist",
    )
    # Prefer legacy i965 driver on Intel Haswell when available and not overridden
    if not os.environ.get("LIBVA_DRIVER_NAME"):
        for drv in ("/usr/lib64/dri/i965_drv_video.so", "/usr/lib/x86_64-linux-gnu/dri/i965_drv_video.so", "/usr/lib/dri/i965_drv_video.so"):
            if Path(drv).exists():
                os.environ["LIBVA_DRIVER_NAME"] = "i965"
                break


def ensure_dependencies(auto_install: bool = True) -> list[str]:
    """Verify required Python packages and auto-install any missing libraries on first run."""
    import importlib
    import importlib.util

    required = [
        ("requests", "requests>=2.31.0"),
        ("PIL", "Pillow>=10.0.0"),
        ("psutil", "psutil>=5.9.0"),
        ("minecraft_launcher_lib", "minecraft-launcher-lib>=6.5"),
        ("webview", "pywebview>=5.1"),
    ]
    missing = [pkg for mod, pkg in required if importlib.util.find_spec(mod) is None]
    if not missing or not auto_install or getattr(sys, "frozen", False):
        return missing

    print(f"[Astren Client] Installing missing libraries automatically: {', '.join(missing)} ...", flush=True)
    base_cmd = [sys.executable, "-m", "pip", "install", "--quiet", *missing]
    try:
        res = subprocess.run(base_cmd, capture_output=True, text=True, timeout=300)
        if res.returncode != 0:
            # PEP 668 fallback (Debian/Ubuntu/Arch/Fedora system Python)
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "--user", "--break-system-packages", "--quiet", *missing],
                capture_output=True,
                text=True,
                timeout=300,
            )
    except Exception as exc:
        print(f"[Astren Client] Auto-install warning: {exc}", flush=True)
    importlib.invalidate_caches()
    return [pkg for mod, pkg in required if importlib.util.find_spec(mod) is None]



def _configure_windows_and_macos_runtime() -> None:
    """Configure crisp Per-Monitor V2 DPI & Taskbar ID on Windows, and native Cocoa stability on macOS."""
    if sys.platform.startswith("win") or os.name == "nt":
        os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--enable-gpu-rasterization --ignore-gpu-blocklist")
        try:
            import ctypes
            try:
                # Per-Monitor V2 DPI Awareness (-4) for sharp rendering on 125%-200% & 4K screens
                ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            except Exception:
                try:
                    ctypes.windll.shcore.SetProcessDpiAwareness(2)
                except Exception:
                    try:
                        ctypes.windll.user32.SetProcessDPIAware()
                    except Exception:
                        pass
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AstrenClient.Launcher.2.5")
            except Exception:
                pass
        except Exception:
            pass
    elif sys.platform == "darwin":
        os.environ.setdefault("OBJC_DISABLE_INITIALIZE_FORK_SAFETY", "YES")
        os.environ.setdefault("NSAppSleepDisabled", "YES")
        os.environ.setdefault("PYWEBVIEW_GUI", "cocoa")


def _ensure_frozen_stdio() -> Path | None:
    """Prevent NoneType stdout/stderr crashes in windowed frozen builds (Windows .exe / macOS .app)."""
    if not getattr(sys, "frozen", False):
        return None
    if sys.stdout is not None and sys.stderr is not None:
        return None
    log_path: Path | None = None
    try:
        if sys.platform.startswith("win") or os.name == "nt":
            root = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        elif sys.platform == "darwin":
            root = Path.home() / "Library" / "Application Support"
        else:
            root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        log_dir = root / "AstrenClient"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "launcher-boot.log"
        fh = open(log_path, "a", encoding="utf-8", errors="replace")
    except Exception:
        fh = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = fh  # type: ignore[assignment]
    if sys.stderr is None:
        sys.stderr = fh  # type: ignore[assignment]
    return log_path


_configure_linux_graphics_env()
_configure_windows_and_macos_runtime()
_BOOT_LOG_PATH = _ensure_frozen_stdio()

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None  # type: ignore[assignment]

try:
    import webview
except ImportError:  # pragma: no cover
    webview = None  # type: ignore[assignment]

from launcher import __app_name__, __version__
from launcher.discord_rpc import DiscordRPCManager
from launcher.updater import apply_launcher_update as _apply_updater, check_for_launcher_update as _check_updater
from launcher.apis import (
    FPS_BOOST_SUITE,
    check_api_health,
    get_curseforge_modpack_files,
    get_modrinth_versions,
    search_curseforge_modpacks,
    search_modrinth_modpacks,
)
from launcher.auth import AuthManager
from launcher.config import ACCENT_COLORS, APP_DIR, DEFAULT_SYSTEM_RAM_MB, MINECRAFT_DIR, SKINS_DIR, ConfigStore
from launcher.download_manager import DownloadCancelledError
from launcher.engine import LauncherEngine
from launcher.rust_bridge import ensure_rust_core_ready, get_rust_core_status
from launcher.i18n import get_translations
from launcher.java_manager import JavaManager
from launcher.hardware_tuner import compute_tier_profile, detect_hardware_profile
from launcher.platform_utils import detect_platform_info, is_linux, is_macos, is_windows
from launcher.skins import SkinManager


def _resource_path(rel_path: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / rel_path


def _open_path_native(path: Path) -> None:
    if hasattr(os, "startfile"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def _public_account(account: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in account.items() if k not in ("access_token", "refresh_token")}


def _public_config(config: dict[str, Any]) -> dict[str, Any]:
    config = dict(config)
    if isinstance(config.get("accounts"), list):
        config["accounts"] = [_public_account(a) if isinstance(a, dict) else a for a in config["accounts"]]
    if isinstance(config.get("api_keys"), dict):
        raw_keys = config["api_keys"]
        config["api_keys"] = {
            "microsoft_client_id": "",
            "microsoft_redirect_uri": str(raw_keys.get("microsoft_redirect_uri") or ""),
            "curseforge_api_key": "",
            "modrinth_api_key": "",
            "microsoft_client_id_configured": bool(raw_keys.get("microsoft_client_id")),
            "curseforge_api_key_configured": bool(raw_keys.get("curseforge_api_key")),
            "modrinth_api_key_configured": bool(raw_keys.get("modrinth_api_key")),
        }
    return config


class LauncherBridge:
    """JavaScript-to-Python API exposed directly inside the single pywebview window.

    All internal objects use a leading underscore so pywebview does not inspect or
    serialize native WinForms/WebView2 COM properties during JS bridge binding.
    """

    def __init__(self) -> None:
        self._config = ConfigStore()
        # Automatically protect weak/old PCs on first boot (prevents lag & OOM crashes)
        if not self._config.get("first_run_completed", False):
            hw = detect_hardware_profile(total_ram_mb=DEFAULT_SYSTEM_RAM_MB)
            if hw.get("detected_tier") in ("low", "ultra_low"):
                self._config.update({
                    "java": {"ram_mb": hw["ram_mb"], "min_ram_mb": hw["min_ram_mb"]},
                    "optimization": {
                        "hardware_tier": "low",
                        "jvm_preset": "extreme_fps",
                        "parallel_downloads": hw["parallel_downloads"],
                        "lite_ui": True,
                        "auto_tune_options": False,
                    },
                })
        self._auth = AuthManager(self._config)
        self._java = JavaManager(self._config)
        self._skins = SkinManager(self._config, self._auth)
        self._window: Any = None
        self._auth_popup: Any = None
        self._log_lock = threading.Lock()
        self._log_history: deque[dict[str, str]] = deque(maxlen=500)
        # Game logs arrive in bursts; batching keeps WebView IPC at a handful of
        # calls per second instead of one blocking evaluate_js per log line.
        self._log_batch: list[dict[str, str]] = []
        self._log_flush_timer: threading.Timer | None = None
        self._log_flush_delay = 0.15
        self._rpc = DiscordRPCManager(
            client_id=str(self._config.get("discord_client_id", "") or ""),
            app_version=__version__,
        )
        self._rpc.configure(
            enabled=bool(self._config.get("discord_rpc", True)),
            show_server=bool(self._config.get("discord_rpc_show_server", True)),
        )
        _rpc_timer = threading.Timer(1.5, lambda: self._rpc.start_heartbeat(interval_sec=15.0) if hasattr(self._rpc, "start_heartbeat") else None)
        _rpc_timer.daemon = True
        _rpc_timer.start()
        atexit.register(self._rpc.close)
        self._engine = LauncherEngine(
            self._config,
            self._auth,
            self._java,
            skins=self._skins,
            emit=self._emit_event,
        )
        self._sync_launcher_rpc(phase="launcher")
        self._emit_event(
            "log",
            {
                "message": f"Astren Client {__version__} initialized — Multi-Mirror Parallel Installer ready.",
                "level": "info",
            },
        )

    def _rpc_context(self, mc_version: str = "", loader: str = "") -> dict[str, Any]:
        inst = self._engine.get_active_instance() if hasattr(self, "_engine") else {}
        acc = self._auth.get_active_account() or {}
        try:
            mods_n = sum(1 for m in self._engine.list_instance_mods() if m.get("enabled"))
        except Exception:
            mods_n = 0
        return {
            "mc_version": str(mc_version or inst.get("mc_version") or self._config.get("last_version", "")),
            "loader": str(loader or inst.get("loader") or self._config.get("last_loader", "fabric")),
            "username": str(acc.get("username") or ""),
            "mod_count": mods_n,
            "preset": str(self._config.get("performance.preset", "") or ""),
            "profile_name": str(inst.get("name") or ""),
        }

    def _sync_launcher_rpc(self, *, phase: str = "launcher", reset_timer: bool = False, **extra: Any) -> None:
        if getattr(self, "_rpc", None) is None:
            return
        try:
            ctx = self._rpc_context(
                mc_version=str(extra.pop("mc_version", "") or ""),
                loader=str(extra.pop("loader", "") or ""),
            )
            ctx.update(extra)
            self._rpc.update_async(phase=phase, reset_timer=reset_timer, **ctx)
        except Exception:
            pass

    def attach_window(self, window: Any) -> None:
        self._window = window

    def get_console_logs(self) -> list[dict[str, str]]:
        with self._log_lock:
            return list(self._log_history)

    def export_diagnostics(self) -> dict[str, Any]:
        from launcher.diagnostics import create_diagnostics
        instance = self._engine.get_active_instance()
        game_dir = Path(instance.get("game_dir") or MINECRAFT_DIR)
        path = create_diagnostics(APP_DIR, game_dir, self._config.get_all(), self.get_console_logs(), __version__,
                                  str(instance.get("mc_version") or ""), str(instance.get("loader") or ""))
        return {"path": str(path), "filename": path.name}

    def copy_to_clipboard(self, text: str) -> dict[str, Any]:
        """Copy text reliably to the OS clipboard on Linux (Wayland/X11/Qt) and Windows."""
        val = str(text or "")
        # 1) Try active Qt clipboard if running under PySide6/PyQt6
        try:
            from PySide6.QtWidgets import QApplication
            qapp = QApplication.instance()
            if qapp is not None and qapp.clipboard() is not None:
                qapp.clipboard().setText(val)
                return {"ok": True, "method": "qt"}
        except Exception:
            pass
        # 2) Try native CLI clipboard tools
        if os.name == "nt":
            try:
                subprocess.run(["clip"], input=val.encode("utf-16le"), check=True, timeout=3, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                return {"ok": True, "method": "clip"}
            except Exception:
                pass
        else:
            for cmd in (
                (["pbcopy"] if sys.platform == "darwin" else ["wl-copy"]),
                ["xclip", "-selection", "clipboard"],
                ["xsel", "--clipboard", "--input"],
            ):
                if shutil.which(cmd[0]):
                    try:
                        subprocess.run(cmd, input=val.encode("utf-8"), check=True, timeout=3)
                        return {"ok": True, "method": cmd[0]}
                    except Exception:
                        continue
        # 3) Fallback to tkinter clipboard
        try:
            import tkinter as tk
            root = tk.Tk()
            root.withdraw()
            root.clipboard_clear()
            root.clipboard_append(val)
            root.update()
            root.destroy()
            return {"ok": True, "method": "tk"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _emit_event(self, event_name: str, payload: dict[str, Any] | list[Any]) -> None:
        if event_name == "game_server_changed" and self._rpc is not None:
            try:
                inst = self._engine.get_active_instance()
                acc = self._auth.get_active_account() or {}
                mods_n = len([m for m in self._engine.list_instance_mods() if m.get("enabled")])
                self._rpc.update_async(
                    phase="playing",
                    mc_version=str(inst.get("mc_version") or self._config.get("last_version", "")),
                    loader=str(inst.get("loader") or self._config.get("last_loader", "fabric")),
                    server=str(payload.get("server") or ""),
                    username=str(acc.get("username") or ""),
                    mod_count=mods_n,
                    profile_name=str(inst.get("name") or ""),
                )
            except Exception:
                pass
        if event_name == "log":
            entry = {
                "timestamp": time.strftime("%H:%M:%S"),
                "message": str(payload.get("message") or ""),
                "level": str(payload.get("level") or "info"),
            }
            with self._log_lock:
                self._log_history.append(entry)
                self._log_batch.append(entry)
                if self._log_flush_timer is None:
                    timer = threading.Timer(self._log_flush_delay, self._flush_log_batch)
                    timer.daemon = True
                    self._log_flush_timer = timer
                    timer.start()
            return
        if not self._window:
            return
        try:
            js_payload = json.dumps(payload, ensure_ascii=True)
            self._window.evaluate_js(
                f"window.__onBackendEvent && window.__onBackendEvent({json.dumps(event_name)}, {js_payload})"
            )
        except Exception:
            pass

    def _flush_log_batch(self) -> None:
        """Deliver every buffered console line in a single WebView IPC call."""
        with self._log_lock:
            self._log_flush_timer = None
            batch, self._log_batch = self._log_batch, []
        if not batch:
            return
        self._emit_event("logs_batch", batch)

    # --- Bootstrap & Config Persistence ---
    def get_bootstrap_state(self) -> dict[str, Any]:
        return {
            "app_name": __app_name__,
            "app_version": __version__,
            "config": _public_config(self._config.get_all()),
            "translations": get_translations(),
            "accent_colors": ACCENT_COLORS,
            "fps_boost_suite": FPS_BOOST_SUITE,
            "partner_servers": self._engine.get_partner_servers(),
            "featured_servers": self._engine.get_featured_servers(),
            "downloads": self._engine.downloads.get_state(),
            "rust_core": get_rust_core_status(),
            "system_ram_mb": DEFAULT_SYSTEM_RAM_MB,
            "app_dir": str(APP_DIR),
            "skins": self._skins.get_state(),
            "platform": detect_platform_info(),
            "hardware": detect_hardware_profile(),
            "instances_meta": self._engine.list_instances(),
            "game_running": bool(self._engine._active_process and self._engine._active_process.poll() is None),
        }

    def set_config_value(self, key_path: str, value: Any) -> dict[str, Any]:
        return _public_config(self._config.set(key_path, value))

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        return _public_config(self._config.update(patch))

    def open_folder(self, target: str = "app") -> dict[str, Any]:
        path = APP_DIR
        if target == "skins":
            path = SKINS_DIR
        elif target == "minecraft":
            path = MINECRAFT_DIR
        elif target == "diagnostics":
            path = APP_DIR / "diagnostics"
        elif target == "mods":
            inst = self._engine.get_active_instance()
            path = Path(inst.get("game_dir") or MINECRAFT_DIR) / "mods"
        elif target == "instance":
            inst = self._engine.get_active_instance()
            path = Path(inst.get("game_dir") or MINECRAFT_DIR)
        path.mkdir(parents=True, exist_ok=True)
        _open_path_native(path)
        return {"opened": str(path)}

    def open_discord(self) -> dict[str, Any]:
        url = "https://discord.gg/zFDwEK6vCb"
        webbrowser.open(url)
        return {"opened": url}


    def get_discord_rpc_status(self) -> dict[str, Any]:
        return self._rpc.get_status()

    def set_discord_rpc(self, enabled: bool = True, show_server: bool = True) -> dict[str, Any]:
        self._config.update({
            "discord_rpc": bool(enabled),
            "discord_rpc_show_server": bool(show_server),
        })
        self._rpc.configure(enabled=bool(enabled), show_server=bool(show_server))
        if enabled:
            self._sync_launcher_rpc(phase="launcher")
        return self._rpc.get_status()

    def check_launcher_updates(self) -> dict[str, Any]:
        try:
            return _check_updater()
        except Exception as exc:
            return {"ok": False, "up_to_date": True, "update_available": False, "error": str(exc)}

    def apply_launcher_update(self, asset_url: str = "", asset_name: str = "", expected_sha256: str = "") -> dict[str, Any]:
        try:
            return _apply_updater(asset_url=asset_url, asset_name=asset_name, expected_sha256=expected_sha256)
        except Exception as exc:
            return {"ok": False, "applied": False, "error": str(exc)}

    # --- ULTRA-PERF Deep Hardware & Software Calibration ---
    def get_ultra_perf_status(self) -> dict[str, Any]:
        return {
            "enabled": bool(self._config.get("optimization.ultra_perf_enabled", False)),
            "running": bool(getattr(self, "_ultra_perf_running", False)),
            "report": self._config.get("optimization.ultra_perf_report") or {},
        }

    def start_ultra_perf_calibration(self) -> dict[str, Any]:
        if getattr(self, "_ultra_perf_running", False):
            return {"ok": False, "running": True, "error": "ULTRA-PERF calibration is already running."}
        self._ultra_perf_running = True

        def _worker() -> None:
            try:
                from launcher.ultra_perf import run_ultra_perf_calibration

                def _cb(stage: str, pct: int, detail: str = "") -> None:
                    self._emit_event("ultra_perf_progress", {"stage": stage, "percent": pct, "detail": detail})

                report = run_ultra_perf_calibration(self._engine, progress_cb=_cb, install_mods=True)
                self._emit_event("ultra_perf_done", {"ok": True, "report": report})
            except Exception as exc:
                self._emit_event("ultra_perf_done", {"ok": False, "error": str(exc)})
            finally:
                self._ultra_perf_running = False

        threading.Thread(target=_worker, name="astren-ultra-perf", daemon=True).start()
        return {"ok": True, "started": True}

    def disable_ultra_perf(self) -> dict[str, Any]:
        restored = False
        try:
            from launcher.ultra_perf import restore_ultra_perf_snapshot
            inst = self._engine.get_active_instance()
            gdir = Path(inst.get("game_dir") or MINECRAFT_DIR)
            restored = restore_ultra_perf_snapshot(gdir, self._config)
        except Exception:
            restored = False
        self._config.set("optimization.ultra_perf_enabled", False)
        return {"ok": True, "enabled": False, "restored_snapshot": restored}

    def open_youtube(self) -> dict[str, Any]:
        url = "https://www.youtube.com/channel/UCM0wzyjbR_Nl8CRGimtFFjQ"
        webbrowser.open(url)
        return {"opened": url}

    # --- Mojang Versions ---
    def get_versions(self, force_refresh: bool = False) -> dict[str, Any]:
        return self._engine.get_versions(force_refresh=force_refresh)

    def install_version(self, mc_version: str, loader: str = "fabric") -> dict[str, Any]:
        def run() -> None:
            try:
                vid = self._engine.install_vanilla_or_loader(mc_version, loader)
                self._emit_event(
                    "install_complete",
                    {"ok": True, "version_id": vid, "mc_version": mc_version, "loader": loader},
                )
            except DownloadCancelledError:
                self._emit_event("install_complete", {"ok": False, "cancelled": True})
            except Exception as exc:
                self._emit_event("log", {"message": f"Install failed: {exc}", "level": "error"})
                self._emit_event("install_complete", {"ok": False, "error": str(exc)})

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    # --- Instances / Profiles ---
    def list_instances(self) -> list[dict[str, Any]]:
        return self._engine.list_instances()

    def create_instance(self, name: str, mc_version: str, loader: str = "fabric") -> dict[str, Any]:
        return self._engine.create_instance(name, mc_version, loader)

    def select_instance(self, instance_id: str) -> dict[str, Any]:
        res = self._engine.select_instance(instance_id)
        self._sync_launcher_rpc(phase="launcher")
        return res

    def update_instance(self, instance_id: str, mc_version: str = "", loader: str = "") -> dict[str, Any]:
        return self._engine.update_instance(instance_id, mc_version=mc_version or None, loader=loader or None)

    def copy_instance(self, instance_id: str) -> dict[str, Any]:
        return self._engine.copy_instance(instance_id)

    def delete_instance(self, instance_id: str) -> list[dict[str, Any]]:
        return self._engine.delete_instance(instance_id)

    # --- Installed Mods Manager & 1-Click FPS Boost Suite ---
    def list_instance_mods(self) -> list[dict[str, Any]]:
        return self._engine.list_instance_mods()

    def toggle_instance_mod(self, filename: str) -> list[dict[str, Any]]:
        return self._engine.toggle_instance_mod(filename)

    def set_all_instance_mods_enabled(self, enabled: bool) -> list[dict[str, Any]]:
        return self._engine.set_all_instance_mods_enabled(bool(enabled))

    def check_mod_updates(self) -> dict[str, dict[str, Any]]:
        return self._engine.check_instance_mod_updates()

    def delete_instance_mod(self, filename: str) -> list[dict[str, Any]]:
        return self._engine.delete_instance_mod(filename)

    def check_mod_conflicts(self, candidate_slug: str = "", candidate_name: str = "", candidate_filename: str = "") -> dict[str, Any]:
        return self._engine.check_mod_conflicts(candidate_slug, candidate_name, candidate_filename)

    def disable_conflicting_mods(self, filenames: list[str]) -> list[dict[str, Any]]:
        return self._engine.disable_conflicting_mods(filenames)

    def install_fps_boost_suite(self, mc_version: str = "", loader: str = "") -> dict[str, Any]:
        def run() -> None:
            try:
                res = self._engine.install_fps_boost_suite(mc_version=mc_version, loader=loader)
                self._emit_event("fps_suite_installed", {"ok": bool(res.get("ok", True)), **res})
            except Exception as exc:
                self._emit_event("log", {"message": f"FPS Boost Suite failed: {exc}", "level": "error"})
                self._emit_event("fps_suite_installed", {"ok": False, "error": str(exc)})

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    def install_playstyle_pack(self, pack_id: str = "pvp_pro", mc_version: str = "", loader: str = "") -> dict[str, Any]:
        def run() -> None:
            try:
                res = self._engine.install_playstyle_pack(pack_id, mc_version, loader)
                self._emit_event("playstyle_pack_done", res)
            except Exception as exc:
                self._emit_event("launch_error", {"message": str(exc)})
                self._emit_event("progress", {"stage": "Idle", "percent": 0, "active": False})

        threading.Thread(target=run, daemon=True).start()
        return {"started": True, "pack_id": pack_id}

    def optimize_game_options_now(self, extreme: bool = False) -> dict[str, Any]:
        return self._engine.optimize_game_options_now(extreme=bool(extreme))

    # --- Quick-Join Favorite Servers ---
    def add_server(self, name: str, address: str, tag: str = "Custom") -> list[dict[str, str]]:
        return self._engine.add_server(name, address, tag)

    def ping_servers(self) -> dict[str, dict[str, Any]]:
        return self._engine.ping_saved_servers()

    def get_partner_servers(self) -> list[dict[str, Any]]:
        return self._engine.get_partner_servers()

    def get_downloads_state(self) -> dict[str, Any]:
        return self._engine.downloads.get_state()

    def cancel_download(self, task_id: str = "") -> dict[str, Any]:
        if task_id:
            res = self._engine.downloads.cancel_task(task_id)
        else:
            res = self._engine.downloads.cancel_all()
        self._emit_event("progress_cancelled", {"task_id": task_id})
        return res

    def cancel_all_downloads(self) -> dict[str, Any]:
        res = self._engine.downloads.cancel_all()
        self._emit_event("progress_cancelled", {"task_id": ""})
        return res

    def clear_finished_downloads(self) -> dict[str, Any]:
        return self._engine.downloads.clear_finished()

    def set_parallel_downloads(self, workers: int) -> dict[str, Any]:
        clamped = self._engine.downloads.set_default_workers(int(workers))
        self._config.set("network.parallel_connections", clamped)
        return {"workers": clamped, "state": self._engine.downloads.get_state()}

    def ui_rank_palette(self, query: str = "") -> dict[str, Any]:
        """Rank Command Palette actions via native Rust ui_engine (with lightweight fallback)."""
        from launcher.rust_bridge import rust_ui_rank_palette
        res = rust_ui_rank_palette(query)
        if isinstance(res, dict) and isinstance(res.get("items"), list):
            return res
        q = (query or "").strip().lower()
        catalog = [
            {"id": "launch", "label": "🚀 Launch Astren Client (Ctrl+Enter)", "kw": "play start run game launch"},
            {"id": "mods", "label": "🧩 Browse & Install Mods (Alt+2)", "kw": "mods modrinth curseforge jar sodium iris"},
            {"id": "import_jar", "label": "➕ Import Local Mod (.jar)", "kw": "import add local jar mod file"},
            {"id": "open_mods", "label": "📂 Open Active Mods Folder", "kw": "folder mods directory files"},
            {"id": "open_instance", "label": "📁 Open Active Profile Folder", "kw": "folder instance profile directory"},
            {"id": "fps_boost", "label": "⚡ Run 1-Click FPS Boost", "kw": "fps boost optimize turbo speed lag vulkan"},
            {"id": "auto_ram", "label": "🧠 Auto-Tune RAM for This PC", "kw": "ram memory auto tune java zgc"},
            {"id": "modpacks", "label": "📦 Browse Modpacks (Alt+3)", "kw": "modpacks packs mrpack"},
            {"id": "servers", "label": "🌐 Open Servers Hub (Alt+4)", "kw": "servers multiplayer ping ip connect"},
            {"id": "preflight", "label": "🩺 Run Pre-Flight System & Vulkan Health Check", "kw": "preflight health doctor vulkan check"},
            {"id": "update", "label": "🔄 Check for Launcher Updates", "kw": "update version github release"},
            {"id": "import_profile", "label": "📦 Import Portable Profile (.obsprofile.zip)", "kw": "import portable profile backup zip"},
            {"id": "content", "label": "🌍 Open Worlds, Resource Packs & Shaders Hub", "kw": "worlds shaders resourcepacks screenshots"},
            {"id": "clean_cache", "label": "🧹 Turbo Clean Cache & RAM", "kw": "clean cache ram free"},
            {"id": "toggle_theme", "label": "🎨 Switch Dark OLED / Pearl Light Theme", "kw": "theme dark light mode color"},
            {"id": "toggle_lang", "label": "🌐 Switch English / العربية", "kw": "language arabic english ar en"},
            {"id": "console", "label": "🖥️ Open Live Console", "kw": "console logs crash debug"},
        ]
        items = [
            {"id": a["id"], "label": a["label"], "score": 100}
            for a in catalog
            if not q or q in a["label"].lower() or q in a["kw"]
        ]
        return {"ok": True, "items": items, "engine": "python"}

    def get_rust_core_status(self) -> dict[str, Any]:
        return get_rust_core_status()

    def get_featured_servers(self) -> list[dict[str, Any]]:
        return self._engine.get_featured_servers()

    def ping_all_servers(self) -> dict[str, dict[str, Any]]:
        return self._engine.ping_all_servers()

    def backup_instance(self) -> dict[str, Any]:
        return self._engine.backup_active_instance()

    def remove_server(self, server_id: str) -> list[dict[str, str]]:
        return self._engine.remove_server(server_id)

    # --- Launch & Kill ---
    def launch_game(self, mc_version: str = "", loader: str = "fabric", server_address: str = "") -> dict[str, Any]:
        rpc_ctx = self._rpc_context(mc_version=mc_version, loader=loader)
        self._rpc.update_async(phase="launching", server=server_address, **rpc_ctx)

        is_fs_launch = bool(self._config.get("game.fullscreen", False))

        def _on_start() -> None:
            gc.collect()
            self._rpc.update_async(phase="playing", server=server_address, reset_timer=True, **rpc_ctx)
            if self._window:
                try:
                    if self._config.get("game.close_launcher_on_start", False):
                        self._window.hide()
                    elif is_fs_launch:
                        self._window.minimize()
                except Exception:
                    pass

        def _on_exit(_code: int) -> None:
            self._rpc.update_async(phase="launcher", server="", reset_timer=True, **rpc_ctx)
            if self._window:
                try:
                    if self._config.get("game.close_launcher_on_start", False):
                        self._window.show()
                    elif is_fs_launch:
                        self._window.restore()
                except Exception:
                    pass

        def run() -> None:
            try:
                res = self._engine.launch_game(
                    mc_version,
                    loader,
                    server_address=server_address,
                    on_start=_on_start,
                    on_exit=_on_exit,
                )
                self._emit_event("launch_result", {"ok": True, **res})
            except DownloadCancelledError:
                self._emit_event("launch_result", {"ok": False, "cancelled": True})
            except Exception as exc:
                tb = traceback.format_exc()
                try:
                    (APP_DIR / "last_error.log").write_text(tb, encoding="utf-8")
                except OSError:
                    pass
                self._emit_event("log", {"message": f"Launch failed: {exc}", "level": "error"})
                for tb_line in tb.strip().splitlines()[-8:]:
                    self._emit_event("log", {"message": tb_line, "level": "error"})
                self._emit_event("launch_result", {"ok": False, "error": str(exc)})

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    def kill_game(self) -> dict[str, Any]:
        return self._engine.kill_game()

    # --- Mods & Modpacks (Modrinth & CurseForge) ---
    def search_modpacks(
        self,
        source: str = "modrinth",
        query: str = "",
        mc_version: str = "",
        loader: str = "all",
        offset: int = 0,
        project_type: str = "all",
        category: str = "all",
        sort_by: str = "downloads",
    ) -> dict[str, Any]:
        if source == "curseforge":
            cf_key = self._config.get("api_keys.curseforge_api_key", "")
            return search_curseforge_modpacks(
                cf_key,
                query=query,
                mc_version=mc_version,
                offset=offset,
                project_type=project_type,
                loader=loader,
            )
        mr_key = self._config.get("api_keys.modrinth_api_key", "")
        return search_modrinth_modpacks(
            query=query,
            mc_version=mc_version,
            loader=loader,
            offset=offset,
            api_key=mr_key,
            project_type=project_type,
            category=category,
            sort_by=sort_by,
        )

    def quick_install_modrinth_project(
        self,
        project_id: str,
        title: str,
        project_type: str = "mod",
        mc_version: str = "",
        loader: str = "",
        icon_url: str = "",
    ) -> dict[str, Any]:
        def run() -> None:
            try:
                res = self._engine.quick_install_modrinth_project(
                    project_id, title, project_type=project_type,
                    mc_version=mc_version, loader=loader, icon_url=icon_url,
                )
                if res["kind"] in ("resourcepack", "shader"):
                    self._emit_event("content_installed", {"ok": True, **res})
                elif res["kind"] == "modpack":
                    self._emit_event("modpack_installed", {"ok": True, "instance": res["instance"]})
                else:
                    self._emit_event("mod_installed", {"ok": True, "mod": res["mod"], "deps_count": len(res.get("deps_installed") or []), "deps_failed": res.get("deps_failed") or []})
            except Exception as exc:
                self._emit_event("modpack_installed", {"ok": False, "error": str(exc)})

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    def get_modpack_versions(self, source: str, project_id: str) -> list[dict[str, Any]]:
        if source == "curseforge":
            cf_key = self._config.get("api_keys.curseforge_api_key", "")
            return get_curseforge_modpack_files(cf_key, project_id)
        mr_key = self._config.get("api_keys.modrinth_api_key", "")
        return get_modrinth_versions(project_id, api_key=mr_key)

    def install_modpack(
        self,
        source: str,
        project_id: str,
        title: str,
        download_url: str,
        filename: str,
        icon_url: str = "",
        project_type: str = "modpack",
        mc_version: str = "",
        loader: str = "",
    ) -> dict[str, Any]:
        def run() -> None:
            try:
                ptype = (project_type or "").lower()
                if ptype in ("resourcepack", "shader"):
                    info = self._engine.install_pack_from_url(ptype, title, download_url, filename)
                    self._emit_event("content_installed", {"ok": True, **info})
                    return

                is_jar = ptype == "mod" or (filename or "").lower().endswith(".jar")
                if is_jar:
                    mod_info = self._engine.install_mod_file(
                        project_id,
                        title,
                        download_url,
                        filename,
                        mc_version=mc_version,
                        loader=loader,
                        icon_url=icon_url,
                    )
                    self._emit_event("mod_installed", {"ok": True, "mod": mod_info})
                    return

                if source == "curseforge":
                    inst = self._engine.install_curseforge_modpack(project_id, title, download_url, filename, icon_url)
                else:
                    inst = self._engine.install_modrinth_modpack(project_id, title, download_url, filename, icon_url)
                self._emit_event("modpack_installed", {"ok": True, "instance": inst})
            except Exception as exc:
                self._emit_event("log", {"message": f"Install failed: {exc}", "level": "error"})
                self._emit_event("modpack_installed", {"ok": False, "error": str(exc)})

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    # --- Accounts (Official & Cracked) ---
    def add_cracked_account(self, username: str) -> dict[str, Any]:
        return _public_account(self._auth.add_cracked_account(username))

    def set_active_account(self, account_id: str) -> dict[str, Any]:
        return _public_account(self._auth.set_active_account(account_id))

    def remove_account(self, account_id: str) -> list[dict[str, Any]]:
        return [_public_account(a) for a in self._auth.remove_account(account_id)]

    def _import_official_skin(self, account: dict[str, Any]) -> None:
        if account.get("official_skin_url"):
            try:
                self._skins.import_from_url(
                    account["official_skin_url"],
                    name=account["username"],
                    model=account.get("official_skin_variant", "classic"),
                )
            except Exception:
                pass

    def _close_auth_popup(self) -> None:
        popup = self._auth_popup
        self._auth_popup = None
        if popup is not None:
            try:
                popup.destroy()
            except Exception:
                pass

    def cancel_microsoft_login(self) -> dict[str, Any]:
        self._close_auth_popup()
        return self._auth.cancel_microsoft_login()

    def start_microsoft_device_login(self, client_id_override: str = "") -> dict[str, Any]:
        def on_ok(account: dict[str, Any]) -> None:
            self._import_official_skin(account)
            self._emit_event("microsoft_login_done", {"ok": True, "account": _public_account(account)})

        def on_err(err_msg: str) -> None:
            self._emit_event("microsoft_login_done", {"ok": False, "error": err_msg})

        return self._auth.start_microsoft_device_login(
            client_id_override,
            on_complete=on_ok,
            on_error=on_err,
        )

    def start_microsoft_login(self, client_id_override: str = "") -> dict[str, Any]:
        self._close_auth_popup()
        info = self._auth.start_microsoft_login(client_id_override, open_browser=False)

        if info.get("auth_provider") == "live" and self._window is not None and webview is not None:
            completed = {"done": False}
            popup = webview.create_window(
                "Sign in with Microsoft — Astren Client",
                url=info["login_url"],
                width=520,
                height=700,
                resizable=True,
                background_color="#050508",
            )
            self._auth_popup = popup

            def handle_redirect(url: str) -> None:
                if completed["done"]:
                    return
                if not url.startswith("https://login.live.com/oauth20_desktop.srf"):
                    return
                if "code=" not in url and "error=" not in url and "error_description=" not in url:
                    return
                completed["done"] = True
                self._close_auth_popup()

                def finish_live() -> None:
                    try:
                        account = self._auth.finish_microsoft_login(manual_redirect_url=url)
                        self._import_official_skin(account)
                        self._emit_event("microsoft_login_done", {"ok": True, "account": _public_account(account)})
                    except Exception as exc:
                        self._emit_event("microsoft_login_done", {"ok": False, "error": str(exc)})

                threading.Thread(target=finish_live, daemon=True).start()

            def on_loaded() -> None:
                try:
                    cur = popup.get_current_url() or ""
                except Exception:
                    cur = ""
                if cur:
                    handle_redirect(cur)

            def on_closed() -> None:
                self._auth_popup = None
                if not completed["done"]:
                    completed["done"] = True
                    self._auth.cancel_microsoft_login()
                    self._emit_event(
                        "microsoft_login_done",
                        {"ok": False, "cancelled": True, "error": "Microsoft sign-in window closed."},
                    )

            popup.events.loaded += on_loaded
            popup.events.closed += on_closed
            return {**info, "mode": "popup"}

        webbrowser.open(info["login_url"])

        def wait_callback() -> None:
            try:
                account = self._auth.finish_microsoft_login()
                self._import_official_skin(account)
                self._emit_event("microsoft_login_done", {"ok": True, "account": _public_account(account)})
            except Exception as exc:
                self._emit_event("microsoft_login_done", {"ok": False, "error": str(exc)})

        threading.Thread(target=wait_callback, daemon=True).start()
        return {**info, "mode": "browser"}

    def finish_microsoft_login_manual(self, redirect_url: str) -> dict[str, Any]:
        account = self._auth.finish_microsoft_login(manual_redirect_url=redirect_url)
        self._import_official_skin(account)
        return _public_account(account)

    def refresh_official_account(self, account_id: str) -> dict[str, Any]:
        account = self._auth.refresh_official_account(account_id)
        self._import_official_skin(account)
        return _public_account(account)

    def link_official_mc_token(self, mc_token: str) -> dict[str, Any]:
        account = self._auth.link_official_by_mc_token(mc_token)
        self._import_official_skin(account)
        return _public_account(account)

    def open_azure_setup(self) -> dict[str, Any]:
        url = "https://portal.azure.com/#view/Microsoft_AAD_RegisteredApps/CreateApplicationBlade"
        webbrowser.open(url)
        return {"url": url, "redirect_uri": self._config.get("api_keys.microsoft_redirect_uri")}

    # --- Skins Management ---
    def get_skins_state(self) -> dict[str, Any]:
        return self._skins.get_state()

    def select_skin(self, skin_id: str) -> dict[str, Any]:
        return self._skins.select_skin(skin_id)

    def set_skin_model(self, skin_id: str, model: str) -> dict[str, Any]:
        return self._skins.set_skin_model(skin_id, model)

    def delete_skin(self, skin_id: str) -> dict[str, Any]:
        return self._skins.delete_skin(skin_id)

    def import_skin_user(self, username: str) -> dict[str, Any]:
        return self._skins.import_from_username(username)

    def import_skin_url(self, url: str, model: str = "classic") -> dict[str, Any]:
        return self._skins.import_from_url(url, model=model)

    def import_skin_base64(self, name: str, b64_data: str, model: str = "classic") -> dict[str, Any]:
        return self._skins.import_from_base64(name, b64_data, model=model)

    def pick_and_import_skin_file(self, model: str = "classic") -> dict[str, Any]:
        if not self._window or webview is None:
            raise RuntimeError("Window not attached.")
        dialog_type = webview.FileDialog.OPEN if hasattr(webview, "FileDialog") else webview.OPEN_DIALOG
        result = self._window.create_file_dialog(
            dialog_type,
            allow_multiple=False,
            file_types=("Minecraft Skin PNG (*.png)",),
        )
        if not result:
            return {"cancelled": True}
        return {"cancelled": False, "state": self._skins.import_from_file(result[0], model=model)}

    def apply_active_skin(self, skin_id: str = "") -> dict[str, Any]:
        res = self._skins.apply_skin_to_active_account(skin_id or None)
        if res.get("mode") == "cracked":
            inst = self._engine.get_active_instance()
            game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
            try:
                self._skins.sync_offline_resource_pack(game_dir)
            except Exception:
                pass
        return res

    def reset_official_skin(self) -> dict[str, Any]:
        return self._skins.reset_official_skin()

    def apply_skin_addon(self, addon_id: str, skin_id: str = "") -> dict[str, Any]:
        return self._skins.apply_addon_to_skin(skin_id or None, addon_id)

    def sync_official_skin(self) -> dict[str, Any]:
        return self._skins.sync_active_official_skin()

    def install_skin_mod_addon(self) -> dict[str, Any]:
        inst = self._engine.get_active_instance()
        if inst.get("source") in ("modrinth", "curseforge"):
            mc_ver = inst.get("mc_version") or self._config.get("last_version") or "1.21.4"
            loader = inst.get("loader") or "fabric"
            game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
        elif inst.get("id") != "vanilla-latest":
            mc_ver = inst.get("mc_version") or self._config.get("last_version") or "1.21.4"
            loader = inst.get("loader") or self._config.get("last_loader") or "fabric"
            game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
        else:
            mc_ver = self._config.get("last_version") or "1.21.4"
            loader = self._config.get("last_loader") or "vanilla"
            game_dir = MINECRAFT_DIR
        return self._skins.install_customskinloader_addon(game_dir, mc_ver, loader)

    def get_official_capes(self) -> list[dict[str, Any]]:
        return self._skins.get_official_capes()

    def set_official_cape(self, cape_id: str = "") -> dict[str, Any]:
        return self._skins.set_official_cape(cape_id)

    # --- Java Runtimes API (26 down to 8) ---
    def get_java_catalog(self, force_refresh: bool = False) -> dict[str, Any]:
        return self._java.get_java_catalog(force_refresh=force_refresh)

    def install_java_version(self, major: int) -> dict[str, Any]:
        def run() -> None:
            try:
                res = self._java.install_java_version(
                    int(major),
                    progress=lambda msg, cur, tot: self._emit_event(
                        "progress",
                        {
                            "stage": msg,
                            "current": cur,
                            "total": tot,
                            "percent": int((cur / tot) * 100) if tot > 0 else 0,
                        },
                    ),
                )
                self._emit_event("java_installed", {"ok": True, **res})
            except Exception as exc:
                self._emit_event("log", {"message": f"Java {major} download failed: {exc}", "level": "error"})
                self._emit_event("java_installed", {"ok": False, "error": str(exc), "major": major})

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    # --- API Health & Optimization ---
    def test_apis(self) -> dict[str, Any]:
        cf = self._config.get("api_keys.curseforge_api_key", "")
        mr = self._config.get("api_keys.modrinth_api_key", "")
        return check_api_health(curseforge_key=cf, modrinth_key=mr)

    def apply_hardware_tier(self, tier: str = "auto") -> dict[str, Any]:
        """Auto-detect or apply Low / Medium / High hardware optimization preset across RAM, JVM, UI, and game options."""
        detected = detect_hardware_profile()
        target_tier = detected["detected_tier"] if tier == "auto" else tier
        profile = compute_tier_profile(
            target_tier,
            total_ram_mb=detected["total_ram_mb"],
            cpu_cores=detected["cpu_cores"],
        )
        updated = self._config.update(
            {
                "java": {
                    "ram_mb": profile["ram_mb"],
                    "min_ram_mb": profile["min_ram_mb"],
                },
                "optimization": {
                    "hardware_tier": tier,
                    "jvm_preset": profile["jvm_preset"],
                    "parallel_downloads": profile["parallel_downloads"],
                    "process_priority": profile["process_priority"],
                    "lite_ui": profile["lite_ui"],
                    "linux_gamemode": profile["linux_gamemode"],
                    "linux_discrete_gpu": profile["linux_discrete_gpu"],
                },
            }
        )
        from launcher.fps_optimizer import apply_tier_game_options
        opt_res = apply_tier_game_options(self._engine._active_game_dir(), profile)
        return {"profile": profile, "config": updated, "options": opt_res}

    def heal_dynamic_fps_config(self) -> dict[str, Any]:
        """Repair a stale config/dynamic_fps.json (PowerState.HIDDEN -> INVISIBLE) for the active instance."""
        from launcher.fps_optimizer import migrate_dynamic_fps_power_states

        try:
            game_dir = self._engine._active_game_dir()
            migrated = migrate_dynamic_fps_power_states(Path(game_dir) / "config")
            return {"ok": True, "migrated": migrated}
        except Exception as exc:  # pragma: no cover - defensive
            return {"ok": False, "migrated": False, "error": str(exc)}

    def auto_tune_ram(self) -> dict[str, Any]:
        """Compute and apply optimal Minecraft RAM allocation based on host memory."""
        stats = self.get_system_stats()
        total_mb = int(stats.get("total_ram_mb") or DEFAULT_SYSTEM_RAM_MB)
        # Sweet spot: ~45% of system RAM, rounded to 512 MB and safely clamped to host memory
        from launcher.hardware_tuner import clamp_safe_ram_mb
        raw_rec = max(1024, int((total_mb * 0.45) // 512) * 512)
        rec_mb = clamp_safe_ram_mb(min(8192, raw_rec), total_ram_mb=total_mb)
        min_mb = min(rec_mb, 2048 if rec_mb >= 4096 else 1024)
        updated = self._config.update({"java": {"ram_mb": rec_mb, "min_ram_mb": min_mb}})
        return {"recommended_mb": rec_mb, "min_mb": min_mb, "config": updated}

    def apply_hyperdrive_turbo(self) -> dict[str, Any]:
        """1-Click Hyperdrive Turbo: optimal RAM + Hyperdrive JVM + ultra FPS options.txt + cache purge."""
        ram_res = self.auto_tune_ram()
        rec_mb = int(ram_res.get("recommended_mb") or 4096)
        preset = "extreme_fps" if rec_mb <= 3072 else "hyperdrive"
        updated = self._config.update(
            {
                "optimization": {
                    "jvm_preset": preset,
                    "process_priority": "normal",
                    "parallel_downloads": 16,
                    "auto_tune_options": False,
                }
            }
        )
        opt_res = self._engine.optimize_game_options_now(extreme=True)
        mod_cfg_res = self._engine.tune_active_mod_configs(overwrite=True)
        cache_res = self._engine.optimize_launcher_cache()
        return {
            "preset": preset,
            "recommended_mb": rec_mb,
            "freed_mb": cache_res.get("freed_mb", 0),
            "config": updated,
            "options": opt_res,
            "mod_configs": mod_cfg_res,
        }

    def optimize_launcher(self) -> dict[str, Any]:
        cache_res = self._engine.optimize_launcher_cache()
        stats = self.get_system_stats()
        return {**cache_res, **stats}

    def get_system_stats(self) -> dict[str, Any]:
        now = time.monotonic()
        cached = getattr(self, "_sys_stats_cache", None)
        if cached is not None and (now - cached[0]) < 2.5:
            return dict(cached[1])
        res = self._compute_system_stats()
        self._sys_stats_cache = (now, res)
        return dict(res)

    def _compute_system_stats(self) -> dict[str, Any]:
        if psutil is not None:
            mem = psutil.virtual_memory()
            return {
                "cpu_percent": round(float(psutil.cpu_percent(interval=None)), 1),
                "free_ram_mb": int(mem.available // (1024 * 1024)),
                "total_ram_mb": int(mem.total // (1024 * 1024)),
                "ram_used_percent": round(float(mem.percent), 1),
            }
        if os.name != "nt":
            try:
                meminfo: dict[str, int] = {}
                for line in Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore").splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        parts = v.strip().split()
                        if parts and parts[0].isdigit():
                            meminfo[k] = int(parts[0])
                total_kb = meminfo.get("MemTotal", 0)
                avail_kb = meminfo.get("MemAvailable", meminfo.get("MemFree", 0))
                if total_kb > 0:
                    used_pct = round(max(0.0, min(100.0, (1.0 - (avail_kb / total_kb)) * 100.0)), 1)
                    return {
                        "cpu_percent": 0.0,
                        "free_ram_mb": int(avail_kb // 1024),
                        "total_ram_mb": int(total_kb // 1024),
                        "ram_used_percent": used_pct,
                    }
            except OSError:
                pass
        return {
            "cpu_percent": 0.0,
            "free_ram_mb": DEFAULT_SYSTEM_RAM_MB // 2,
            "total_ram_mb": DEFAULT_SYSTEM_RAM_MB,
            "ram_used_percent": 50.0,
        }

    def restore_options_backup(self) -> dict[str, Any]:
        return self._engine.restore_options_backup()



    # --- Zero-File-Manager Content Suite (Mods, Resource Packs, Shaders, Worlds, Screenshots) ---
    def _pick_single_file(self, file_types: tuple[str, ...]) -> str:
        if webview is None or self._window is None:
            raise RuntimeError("Native file dialog unavailable.")
        res = self._window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False, file_types=file_types)
        if not res:
            return ""
        return str(res[0])

    def pick_and_import_mod(self) -> dict[str, Any]:
        path = self._pick_single_file(("Minecraft Mod (*.jar)",))
        if not path:
            return {"cancelled": True}
        return {"cancelled": False, "mods": self._engine.import_mod_file(path)}

    def list_resource_packs(self) -> list[dict[str, Any]]:
        return self._engine.list_resource_packs()

    def pick_and_import_resource_pack(self) -> dict[str, Any]:
        path = self._pick_single_file(("Resource Pack (*.zip)",))
        if not path:
            return {"cancelled": True}
        return {"cancelled": False, "items": self._engine.import_resource_pack(path)}

    def delete_resource_pack(self, filename: str) -> list[dict[str, Any]]:
        return self._engine.delete_resource_pack(filename)

    def list_shader_packs(self) -> list[dict[str, Any]]:
        return self._engine.list_shader_packs()

    def pick_and_import_shader_pack(self) -> dict[str, Any]:
        path = self._pick_single_file(("Shader Pack (*.zip)",))
        if not path:
            return {"cancelled": True}
        return {"cancelled": False, "items": self._engine.import_shader_pack(path)}

    def delete_shader_pack(self, filename: str) -> list[dict[str, Any]]:
        return self._engine.delete_shader_pack(filename)

    def list_worlds(self) -> list[dict[str, Any]]:
        return self._engine.list_worlds()

    def pick_and_import_world(self) -> dict[str, Any]:
        path = self._pick_single_file(("Minecraft World Archive (*.zip)",))
        if not path:
            return {"cancelled": True}
        return {"cancelled": False, "worlds": self._engine.import_world_zip(path)}

    def backup_world(self, world_name: str) -> dict[str, Any]:
        return self._engine.backup_world(world_name)

    def duplicate_world(self, world_name: str) -> list[dict[str, Any]]:
        return self._engine.duplicate_world(world_name)

    def delete_world(self, world_name: str) -> list[dict[str, Any]]:
        return self._engine.delete_world(world_name)

    def list_screenshots(self) -> list[dict[str, Any]]:
        return self._engine.list_screenshots()

    def delete_screenshot(self, filename: str) -> list[dict[str, Any]]:
        return self._engine.delete_screenshot(filename)

    def export_profile_archive(self, instance_id: str | None = None) -> dict[str, Any]:
        return self._engine.export_profile_archive(instance_id)

    def pick_and_import_profile(self) -> dict[str, Any]:
        path = self._pick_single_file(("Astren Profile (*.obsprofile.zip;*.zip)", "All Files (*.*)"))
        if not path:
            return {"cancelled": True}
        return {"cancelled": False, **self._engine.import_profile_archive(path)}

    def run_preflight_check(self) -> dict[str, Any]:
        """Run real-time pre-flight health diagnostics across Account, Java, RAM, GPU/Vulkan & Mods."""
        from launcher.engine import _detect_nvidia_driver_major
        import shutil as _shutil

        checks: list[dict[str, str]] = []
        active_acc = self._auth.get_active_account()
        if active_acc:
            checks.append({
                "id": "account",
                "status": "ok",
                "title": f"Account Ready: {active_acc.get('username', 'Player')}",
                "detail": f"Mode: {active_acc.get('type', 'offline').title()}",
            })
        else:
            checks.append({
                "id": "account",
                "status": "warn",
                "title": "No Active Account",
                "detail": "Add an Offline or Microsoft account before launching.",
            })

        stats = self.get_system_stats()
        ram_mb = int(self._config.get("java.ram_mb", 4096) or 4096)
        free_mb = int(stats.get("free_ram_mb", 2048) or 2048)
        ram_ok = ram_mb <= max(2048, int(stats.get("total_ram_mb", 8192) * 0.72))
        checks.append({
            "id": "ram",
            "status": "ok" if ram_ok else "warn",
            "title": f"RAM Allocation: {ram_mb} MB",
            "detail": f"System Free: {free_mb} MB / Total: {stats.get('total_ram_mb', 0)} MB",
        })

        preset = str(self._config.get("optimization.jvm_preset", "obsidian_ultra"))
        from launcher.fps_optimizer import build_optimized_jvm_args, probe_java_runtime, validate_and_filter_jvm_flags
        from launcher.ultra_perf import _resolve_java_binary_for_probe, detect_and_clean_duplicate_mod_jars
        _inst_pre = self._engine.get_active_instance()
        _mc_ver = str(_inst_pre.get("mc_version") or self._config.get("last_version") or "1.21.4")
        _java_bin = _resolve_java_binary_for_probe(self._engine, _mc_ver)
        _jp = probe_java_runtime(_java_bin)
        if _jp.get("available"):
            _j_maj = int(_jp.get("actual_major") or 21)
            _cand_flags = build_optimized_jvm_args(preset, _j_maj, min(1024, ram_mb), ram_mb, mc_version=_mc_ver)
            _jval = validate_and_filter_jvm_flags(_jp["path"], _cand_flags)
            _rej_cnt = len(_jval.get("rejected_flags") or [])
            checks.append({
                "id": "jvm",
                "status": "ok" if (_jval.get("ok") and _rej_cnt == 0) else "warn",
                "title": f"Java {_jp.get('version_string') or _j_maj} ({_jp.get('vm_name', 'JDK')})",
                "detail": f"Preset {preset.upper()} • {len(_jval.get('valid_flags') or [])} flags verified" + (f" ({_rej_cnt} auto-filtered)" if _rej_cnt else " ✓"),
            })
        else:
            checks.append({
                "id": "jvm",
                "status": "ok",
                "title": f"JVM Boost Engine: {preset.upper()}",
                "detail": "Managed Adoptium JDK will be auto-provisioned on launch.",
            })

        _mods_dir = Path(_inst_pre.get("game_dir") or self._engine._active_game_dir()) / "mods"
        _dupes = detect_and_clean_duplicate_mod_jars(_mods_dir, apply_cleanup=False)
        if _dupes:
            checks.append({
                "id": "duplicate_mods",
                "status": "warn",
                "title": f"{len(_dupes)} Duplicate Mod JAR(s) Found",
                "detail": f"May cause Fabric/Forge crash: {', '.join(_dupes[:3])}. Run ULTRA-PERF to auto-clean.",
            })

        if is_linux():
            nv_major = _detect_nvidia_driver_major()
            backend = str(self._config.get("optimization.linux_display_backend", "auto"))
            gm = bool(_shutil.which("gamemoderun"))
            ion = bool(_shutil.which("ionice"))
            gpu_detail = (
                f"NVIDIA {nv_major}.xx detected • Backend: {backend.upper()} (XWayland Auto-Guard)"
                if nv_major
                else f"Mesa/Linux GPU • Backend: {backend.upper()}"
            )
            gpu_detail += f" • GameMode: {'Yes' if gm else 'No'} • FastIO: {'Yes' if ion else 'No'}"
            checks.append({
                "id": "linux_gpu",
                "status": "ok",
                "title": "Linux Vulkan & Display Guard",
                "detail": gpu_detail,
            })
        elif is_macos():
            plat = detect_platform_info()
            mac_arch = plat.get("arch", "arm64")
            checks.append({
                "id": "macos_runtime",
                "status": "ok",
                "title": f"macOS Native Runtime ({mac_arch})",
                "detail": "Cocoa WKWebView + LWJGL -XstartOnFirstThread active.",
            })

        inst = self._engine.get_active_instance()
        mods = self._engine.list_instance_mods()
        enabled_mods = sum(1 for m in mods if m.get("enabled"))
        checks.append({
            "id": "profile",
            "status": "ok",
            "title": f"Active Profile: {inst.get('name', 'Astren Default')}",
            "detail": f"MC {inst.get('mc_version') or self._config.get('last_version', 'Latest')} • {inst.get('loader', 'vanilla').upper()} • {enabled_mods} active mods",
        })

        overall = "warn" if any(c["status"] == "warn" for c in checks) else "ok"
        return {"overall": overall, "checks": checks}

    def _shifter_context(self) -> tuple[Path, str, str]:
        inst = self._engine.get_active_instance()
        from launcher.config import MINECRAFT_DIR
        game_dir = Path(inst.get("game_dir") or MINECRAFT_DIR)
        mc_ver = str(inst.get("mc_version") or self._config.get("last_version", "1.21.4"))
        loader = str(inst.get("loader") or self._config.get("last_loader", "fabric"))
        return game_dir, mc_ver, loader

    def get_shift_gui_config(self) -> dict[str, Any]:
        from launcher.shifter_manager import (
            get_shifter_catalog,
            get_shifter_support,
            load_shifter_config,
            resolve_shifter_jar,
        )
        game_dir, mc_ver, loader = self._shifter_context()
        cfg = load_shifter_config(game_dir)
        support = get_shifter_support(mc_ver, loader)
        jar = resolve_shifter_jar(mc_ver, loader)
        return {
            **cfg,
            "locked": False,
            "support": support,
            "jar_available": jar is not None,
            "jar_name": jar.name if jar is not None else "",
            "catalog": get_shifter_catalog(),
            "instance_mc": mc_ver,
            "instance_loader": loader,
        }

    def save_shift_gui_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        from launcher.shifter_manager import save_shifter_config
        game_dir, _, _ = self._shifter_context()
        saved = save_shifter_config(game_dir, cfg if isinstance(cfg, dict) else {})
        if isinstance(cfg, dict) and "enabled" in cfg:
            self._config.set("shifter.enabled", bool(saved["enabled"]))
        return {"ok": True, "locked": False, "config": saved}

    def apply_shift_gui_preset(self, preset_name: str) -> dict[str, Any]:
        from launcher.shifter_manager import apply_shifter_preset
        game_dir, _, _ = self._shifter_context()
        saved = apply_shifter_preset(game_dir, str(preset_name or "pvp"))
        return {"ok": True, "config": saved}

    def reset_shift_gui_layout(self) -> dict[str, Any]:
        from launcher.shifter_manager import reset_shifter_layout
        game_dir, _, _ = self._shifter_context()
        saved = reset_shifter_layout(game_dir)
        return {"ok": True, "config": saved}

    def export_shift_gui_profile(self) -> dict[str, Any]:
        from launcher.shifter_manager import export_shifter_profile
        game_dir, _, _ = self._shifter_context()
        return {"ok": True, "json": export_shifter_profile(game_dir)}

    def import_shift_gui_profile(self, json_text: str) -> dict[str, Any]:
        from launcher.shifter_manager import import_shifter_profile
        game_dir, _, _ = self._shifter_context()
        saved = import_shifter_profile(game_dir, json_text)
        return {"ok": True, "config": saved}

    def install_desktop_shortcut(self) -> dict[str, Any]:
        return self._engine.install_desktop_shortcut()


def _patch_pywebview_qt_pyside6() -> None:
    """Fix PySide6 QWebEnginePage.setFeaturePermission(url, feature, int) TypeError in pywebview."""
    try:
        from PySide6.QtWebEngineCore import QWebEnginePage  # type: ignore[import-not-found]
        _orig_set_perm = QWebEnginePage.setFeaturePermission
        if not getattr(_orig_set_perm, "_obsidian_patched", False):
            def _safe_set_feature_permission(self: Any, security_origin: Any, feature: Any, policy: Any) -> Any:
                if isinstance(policy, int):
                    policy = QWebEnginePage.PermissionPolicy(policy)
                return _orig_set_perm(self, security_origin, feature, policy)
            _safe_set_feature_permission._obsidian_patched = True  # type: ignore[attr-defined]
            QWebEnginePage.setFeaturePermission = _safe_set_feature_permission  # type: ignore[method-assign]
    except Exception:
        pass
    try:
        import webview.platforms.qt as _wv_qt  # type: ignore[import-not-found]
        from PySide6.QtWebEngineCore import QWebEnginePage  # type: ignore[import-not-found]
        if hasattr(_wv_qt, "BrowserView") and hasattr(_wv_qt.BrowserView, "WebPage"):
            def _safe_on_feature_permission(self: Any, url: Any, feature: Any) -> None:
                self.setFeaturePermission(
                    url,
                    feature,
                    QWebEnginePage.PermissionPolicy.PermissionDeniedByUser,
                )
            _wv_qt.BrowserView.WebPage.onFeaturePermissionRequested = _safe_on_feature_permission
    except Exception:
        pass


def _show_fatal_startup_dialog(title: str, message: str) -> None:
    """Show a native OS alert when a frozen windowed build hits a fatal startup error."""
    if sys.platform.startswith("win") or os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, str(message), str(title), 0x10)
            return
        except Exception:
            pass
    elif sys.platform == "darwin" and shutil.which("osascript"):
        try:
            safe_t = str(title).replace("\\", "\\\\").replace('"', '\\"')
            safe_m = str(message).replace("\\", "\\\\").replace('"', '\\"')
            subprocess.run(
                ["osascript", "-e", f'display alert "{safe_t}" message "{safe_m}" as critical'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
            return
        except Exception:
            pass


def run_smoke_test() -> int:
    """Headless startup self-check for CI & release verification on Windows, macOS, and Linux."""
    report: dict[str, Any] = {
        "ok": False,
        "version": __version__,
        "platform": sys.platform,
        "frozen": bool(getattr(sys, "frozen", False)),
        "checks": {},
    }
    try:
        index_html = _resource_path("ui/index.html")
        app_js = _resource_path("ui/app.js")
        if not index_html.is_file() or not app_js.is_file():
            raise FileNotFoundError(f"Missing UI assets: {index_html} / {app_js}")
        report["checks"]["ui_assets"] = "ok"

        import importlib
        import importlib.util

        def _has_mod(name: str) -> bool:
            try:
                return importlib.util.find_spec(name) is not None
            except (ModuleNotFoundError, ValueError):
                return False

        if is_windows():
            if not _has_mod("webview"):
                raise ImportError("webview module not bundled in Windows build")
            win_backends = [
                m for m in ("webview.platforms.edgechromium", "webview.platforms.winforms")
                if _has_mod(m)
            ]
            if not win_backends:
                raise ImportError("No Windows pywebview backend (edgechromium/winforms) found")
            report["checks"]["webview_backends"] = win_backends
        elif is_macos():
            if not _has_mod("webview"):
                raise ImportError("webview module not bundled in macOS build")
            if not _has_mod("webview.platforms.cocoa"):
                raise ImportError("webview.platforms.cocoa missing in macOS build")
            importlib.import_module("objc")
            importlib.import_module("Foundation")
            importlib.import_module("WebKit")
            report["checks"]["webview_backends"] = ["cocoa"]
        else:
            report["checks"]["webview_backends"] = [
                m for m in ("webview.platforms.gtk", "webview.platforms.qt")
                if _has_mod(m)
            ]

        bridge = LauncherBridge()
        try:
            hw = detect_hardware_profile(total_ram_mb=DEFAULT_SYSTEM_RAM_MB)
            plat = detect_platform_info()
            rust = get_rust_core_status()
            shifter = bridge.get_shift_gui_config()
            report["checks"]["hardware_tier"] = hw.get("detected_tier", "unknown")
            report["checks"]["os_name"] = plat.get("os", sys.platform)
            report["checks"]["rust_core"] = bool(rust.get("available"))
            report["checks"]["shifter_modules"] = len(shifter.get("modules") or {})
        finally:
            try:
                bridge._rpc.close()
            except Exception:
                pass
        report["ok"] = True
        if sys.stdout is not None:
            print(json.dumps(report, ensure_ascii=False), flush=True)
        return 0
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()
        try:
            _boot_log = get_app_dir() / "launcher-boot.log"
            _boot_log.parent.mkdir(parents=True, exist_ok=True)
            _boot_log.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        if sys.stderr is not None:
            print(json.dumps(report, ensure_ascii=False), file=sys.stderr, flush=True)
        return 1


def main() -> None:
    if "--smoke-test" in sys.argv[1:]:
        raise SystemExit(run_smoke_test())
    still_missing = ensure_dependencies(auto_install=True)
    global webview, psutil
    if webview is None:
        try:
            import webview as _wv
            webview = _wv
        except ImportError:
            pass
    if psutil is None:
        try:
            import psutil as _ps
            psutil = _ps
        except ImportError:
            pass
    if still_missing:
        print(f"[Astren Client] Warning: could not auto-install: {', '.join(still_missing)}", flush=True)
    if webview is None:
        hint = (
            "On Linux run ./install_linux.sh (installs PyGObject/WebKitGTK or PyQt6 + requirements.txt)."
            if is_linux()
            else "Install via: pip install -r requirements.txt"
        )
        msg = f"pywebview is required to launch Astren Client. {hint}"
        if getattr(sys, "frozen", False):
            _show_fatal_startup_dialog("Astren Client — Startup Error", msg)
        raise RuntimeError(msg)
    bridge = LauncherBridge()
    def _prewarm_caches() -> None:
        try:
            from launcher.apis import fetch_mojang_versions, fetch_adoptium_available_releases
            fetch_mojang_versions(force_refresh=False)
            fetch_adoptium_available_releases(force_refresh=False)
        except Exception:
            pass
    threading.Thread(target=_prewarm_caches, daemon=True).start()
    threading.Thread(
        target=ensure_rust_core_ready,
        kwargs={"auto_install": False, "log_cb": lambda m: print(m, flush=True)},
        daemon=True,
    ).start()
    index_html = _resource_path("ui/index.html")
    icon_rel = "ui/icons/astren.ico" if is_windows() else "ui/icons/astren-256.png"
    icon_path = _resource_path(icon_rel)
    if not icon_path.exists():
        icon_path = _resource_path("ui/icons/astren-64.png")

    _patch_pywebview_qt_pyside6()
    window = webview.create_window(
        "Astren Client",
        url=index_html.as_uri(),
        js_api=bridge,
        width=1320,
        height=840,
        min_size=(1040, 680),
        background_color="#050508",
    )
    bridge.attach_window(window)

    start_kwargs: dict[str, Any] = {"debug": False}
    if icon_path.exists() and not is_macos():
        start_kwargs["icon"] = str(icon_path)
    if is_windows():
        start_kwargs["gui"] = "edgechromium"
    elif is_macos():
        start_kwargs["gui"] = "cocoa"
    try:
        webview.start(**start_kwargs)
    except Exception as first_err:
        # Fallback if `icon` is unsupported on older pywebview or Edge WebView2 is absent on Windows
        try:
            webview.start(debug=False)
        except Exception as final_err:
            tb = traceback.format_exc()
            print(f"[Astren Client] Fatal webview startup error: {first_err} / {final_err}\n{tb}", file=sys.stderr, flush=True)
            if getattr(sys, "frozen", False):
                log_hint = f"\nLog: {_BOOT_LOG_PATH}" if _BOOT_LOG_PATH else ""
                _show_fatal_startup_dialog(
                    "Astren Client — Launch Failed",
                    f"Could not start the native window ({final_err}).{log_hint}",
                )
            raise


if __name__ == "__main__":
    main()
