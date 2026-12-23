"""Persistent configuration management for Astren Client with XDG Linux support, atomic saves, and legacy migration."""

from __future__ import annotations

import copy
import json
import os
import shutil
import threading
import tempfile
from pathlib import Path
from typing import Any

from .platform_utils import get_app_data_root

try:
    import psutil
except ImportError:  # pragma: no cover - graceful fallback when psutil is absent
    psutil = None  # type: ignore[assignment]

_DATA_ROOT = get_app_data_root()
_LEGACY_APP_DIRS = (
    _DATA_ROOT / "ObsidianClient",
    _DATA_ROOT / "ObsidianLauncher",
    _DATA_ROOT / "AstrenLauncher",
    _DATA_ROOT / "VixelLauncher",
    Path.home() / "ObsidianClient",
    Path.home() / "AstrenClient",
    Path.home() / "AstrenLauncher",
)
APP_DIR = _DATA_ROOT / "AstrenClient"

CONFIG_PATH = APP_DIR / "config.json"
MINECRAFT_DIR = APP_DIR / "minecraft"
INSTANCES_DIR = APP_DIR / "instances"
JAVA_DIR = APP_DIR / "java"
SKINS_DIR = APP_DIR / "skins"
CACHE_DIR = APP_DIR / "cache"


def _detect_system_ram_mb() -> int:
    if psutil is not None:
        try:
            return max(2048, int(psutil.virtual_memory().total // (1024 * 1024)))
        except Exception:
            pass
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        if pages > 0 and page_size > 0:
            return max(2048, int((pages * page_size) // (1024 * 1024)))
    except Exception:
        pass
    return 8192


DEFAULT_SYSTEM_RAM_MB = _detect_system_ram_mb()
DEFAULT_ALLOCATED_RAM_MB = min(6144, max(2048, (DEFAULT_SYSTEM_RAM_MB // 2 // 512) * 512))

ACCENT_COLORS = {
    "purple": {"name_en": "Black Diamond", "name_ar": "الماس الأسود البنفسجي", "hex": "#9161FF", "hover": "#7045DB"},
    "cyan": {"name_en": "Arctic Cyan", "name_ar": "سماوي قطبي", "hex": "#06b6d4", "hover": "#0891b2"},
    "emerald": {"name_en": "Emerald", "name_ar": "زمردي", "hex": "#10b981", "hover": "#059669"},
    "blue": {"name_en": "Electric Blue", "name_ar": "أزرق كهربائي", "hex": "#3b82f6", "hover": "#2563eb"},
    "crimson": {"name_en": "Crimson", "name_ar": "قرمزي", "hex": "#ef4444", "hover": "#dc2626"},
    "amber": {"name_en": "Amber Gold", "name_ar": "ذهبي عنبري", "hex": "#f59e0b", "hover": "#d97706"},
    "lime": {"name_en": "Neon Lime", "name_ar": "أخضر نيون", "hex": "#84cc16", "hover": "#65a30d"},
}

DEFAULT_SERVERS: list[dict[str, str]] = [
    {"id": "srv-blocksmc", "name": "BlocksMC", "address": "blocksmc.com", "tag": "Cracked · BedWars / PvP"},
    {"id": "srv-pika", "name": "PikaNetwork", "address": "topy.pika.host", "tag": "Cracked · BedWars / Lifesteal"},
    {"id": "srv-jartex", "name": "JartexNetwork", "address": "topt.jartex.fun", "tag": "Cracked · SkyWars / Factions"},
    {"id": "srv-zetrex", "name": "ZetrexMC", "address": "top.zetrex.net", "tag": "Cracked · Arabic SMP"},
]

PARTNER_SERVERS: list[dict[str, Any]] = []

FEATURED_CRACKED_SERVERS: list[dict[str, Any]] = [
    {
        "id": "feat-blocksmc",
        "name": "BlocksMC",
        "address": "blocksmc.com",
        "versions": "1.8 – 26.x",
        "categories": ["arabic", "minigames", "pvp"],
        "modes": ["BedWars", "SkyPvP", "Practice", "TheBridge", "SMP", "RedstonePvP"],
        "arabic": True,
        "accent": "#9161FF",
        "badge_en": "Top Arabic & Global",
        "badge_ar": "الأشهر عربياً وعالمياً",
        "desc_en": "Massive cracked network with BedWars, SkyPvP, RedstonePvP, Practice, and full Arabic & English SMP seasons.",
        "desc_ar": "أشهر سيرفر مكرك عربي وعالمي يضم BedWars و SkyPvP و RedstonePvP و Practice ومواسم SMP بدعم كامل للعربية.",
    },
    {
        "id": "feat-pikanetwork",
        "name": "PikaNetwork",
        "address": "topy.pika.host",
        "versions": "1.8 – 1.21+",
        "categories": ["minigames", "pvp", "skyblock"],
        "modes": ["BedWars", "SkyWars", "Lifesteal", "KitPvP", "Prison", "SkyBlock"],
        "arabic": False,
        "accent": "#F59E0B",
        "badge_en": "Mega Network",
        "badge_ar": "شبكة ضخمة",
        "desc_en": "One of the largest cracked Minecraft networks with thousands of daily players across BedWars, Lifesteal, Prison, and SkyBlock.",
        "desc_ar": "من أضخم الشبكات المكركة بآلاف اللاعبين يومياً في BedWars و Lifesteal و Prison و SkyBlock وألعاب مصغرة سريعة.",
    },
    {
        "id": "feat-jartexnetwork",
        "name": "JartexNetwork",
        "address": "topt.jartex.fun",
        "versions": "1.8 – 1.21+",
        "categories": ["minigames", "pvp", "survival"],
        "modes": ["BedWars", "SkyWars", "Factions", "Lifesteal", "OP Prison", "Survival"],
        "arabic": False,
        "accent": "#EF4444",
        "badge_en": "Cross-Play Giant",
        "badge_ar": "لعب مشترك ضخم",
        "desc_en": "Smooth, lag-free cracked server famous for competitive BedWars, Factions, Lifesteal SMP, and classic OP Prison.",
        "desc_ar": "سيرفر مكرك مشهور جداً بدون لاق يتميز بأطوار BedWars التنافسية و Factions و Lifesteal و OP Prison.",
    },
    {
        "id": "feat-zetrexmc",
        "name": "ZetrexMC",
        "address": "top.zetrex.net",
        "versions": "1.21 – 26.x",
        "categories": ["arabic", "survival", "pvp"],
        "modes": ["Earth SMP", "Lifesteal", "Factions", "KitPvP", "Survival"],
        "arabic": True,
        "accent": "#10B981",
        "badge_en": "Arabic Community",
        "badge_ar": "سيرفر عربي",
        "desc_en": "Active Arabic cracked Minecraft community featuring Earth SMP, intense Lifesteal seasons, Factions, and KitPvP.",
        "desc_ar": "سيرفر ماينكرافت عربي مكرك نشيط يضم Earth SMP و Lifesteal و Factions و KitPvP بأحدث الإصدارات.",
    },
    {
        "id": "feat-mineland",
        "name": "Mineland Network",
        "address": "msl.mineland.net",
        "versions": "1.8 – 26.x",
        "categories": ["minigames", "skyblock", "survival"],
        "modes": ["BedWars", "Fireball Fight", "Creative+", "SkyBlock", "Survival SMP"],
        "arabic": False,
        "accent": "#06B6D4",
        "badge_en": "Creative+ & Minigames",
        "badge_ar": "إبداعي وألعاب مصغرة",
        "desc_en": "Famous for Creative+ player-built worlds alongside fast BedWars, Fireball Fight, SkyBlock, and Survival SMP.",
        "desc_ar": "مشهور بطور Creative+ لبناء ألعابك الخاصة مع BedWars و Fireball Fight و SkyBlock و Survival SMP.",
    },
    {
        "id": "feat-hylexmc",
        "name": "HylexMC",
        "address": "top.hylexmc.net",
        "versions": "1.8 – 1.21+",
        "categories": ["minigames", "pvp", "skyblock"],
        "modes": ["BedWars", "SkyWars", "OneBlock", "Lifesteal", "Parkour", "KitPvP"],
        "arabic": False,
        "accent": "#3B82F6",
        "badge_en": "No Pay-to-Win",
        "badge_ar": "متوازن ومجاني",
        "desc_en": "Fair, low-latency offline-mode network offering BedWars, OneBlock, Lifesteal, Parkour, and competitive KitPvP.",
        "desc_ar": "شبكة مكركة سريعة وعادلة بدون Pay-to-Win تضم BedWars و OneBlock و Lifesteal و Parkour و KitPvP.",
    },
    {
        "id": "feat-fakepixel",
        "name": "Fakepixel",
        "address": "mc.fakepixel.fun",
        "versions": "1.8 – 1.21+",
        "categories": ["skyblock", "minigames"],
        "modes": ["Custom SkyBlock", "BedWars", "SkyWars", "Minigames"],
        "arabic": False,
        "accent": "#A855F7",
        "badge_en": "Hypixel-Style SkyBlock",
        "badge_ar": "سكاي بلوك احترافي",
        "desc_en": "Best cracked alternative for Hypixel-style SkyBlock with custom dungeons, items, bosses, plus BedWars and SkyWars.",
        "desc_ar": "أفضل بديل مكرك لطور Hypixel SkyBlock بدنجنز وأسلحة وزعماء مخصصين مع BedWars و SkyWars.",
    },
    {
        "id": "feat-twerion",
        "name": "Twerion.net",
        "address": "hey.twerion.net",
        "versions": "1.8 – 26.x",
        "categories": ["minigames", "survival", "pvp"],
        "modes": ["BedWars", "CityBuild", "SkyBlock", "KitPvP", "Lifesteal", "Prison"],
        "arabic": False,
        "accent": "#EC4899",
        "badge_en": "EU / Global Ping",
        "badge_ar": "بنق أوروبي ممتاز",
        "desc_en": "Popular European cracked network with super-low ping for MENA players, featuring BedWars, CityBuild, and KitPvP.",
        "desc_ar": "شبكة أوروبية مشهورة ببنق ممتاز للاعبين العرب، تضم BedWars و CityBuild و SkyBlock و KitPvP.",
    },
    {
        "id": "feat-applemc",
        "name": "AppleMC",
        "address": "play.applemc.fun",
        "versions": "1.8 – 1.21+",
        "categories": ["pvp", "survival"],
        "modes": ["Lifesteal", "Practice PvP", "Survival", "KitPvP"],
        "arabic": False,
        "accent": "#F43F5E",
        "badge_en": "PvP & Lifesteal",
        "badge_ar": "PvP ولايف ستيل",
        "desc_en": "Action-packed cracked server built for smooth PvP practice, intense Lifesteal SMP, and competitive survival arenas.",
        "desc_ar": "سيرفر مكرك ممتع لعشاق القتال وتدريب الـ PvP مع طور Lifesteal SMP وسرفايفل تنافسي سلس.",
    },
    {
        "id": "feat-extremecraft",
        "name": "ExtremeCraft",
        "address": "sl.extremecraft.net",
        "versions": "1.8 – 1.21+",
        "categories": ["skyblock", "survival", "minigames"],
        "modes": ["SkyBlock", "SkyGrid", "BedWars", "Prison", "Towny", "Anarchy"],
        "arabic": False,
        "accent": "#14B8A6",
        "badge_en": "Classic Network",
        "badge_ar": "شبكة كلاسيكية",
        "desc_en": "Long-running cracked network featuring classic SkyBlock, SkyGrid, Towny, Prison, BedWars, and Anarchy realms.",
        "desc_ar": "شبكة مكركة عريقة تضم SkyBlock و SkyGrid و Towny و Prison و BedWars وأطوار سرفايفل متنوعة.",
    },
    {
        "id": "feat-twenture",
        "name": "Twenture",
        "address": "sl.twenture.net",
        "versions": "1.20 – 26.x",
        "categories": ["survival", "skyblock", "pvp"],
        "modes": ["Survival", "Towny", "SkyBlock", "Jobs", "Lifesteal"],
        "arabic": False,
        "accent": "#84CC16",
        "badge_en": "RPG Survival",
        "badge_ar": "سرفايفل ووظائف",
        "desc_en": "Top-ranked modern cracked Survival & Towny server with player economy, Jobs, SkyBlock, and custom progression.",
        "desc_ar": "سيرفر سرفايفل مكرك حديث ومتصدر يضم Towny ونظام وظائف واقتصاد لاعبين و SkyBlock.",
    },
    {
        "id": "feat-6b6t",
        "name": "6b6t Anarchy",
        "address": "server.6b6t.org",
        "versions": "1.12 – 26.x",
        "categories": ["survival", "pvp"],
        "modes": ["Anarchy", "No Rules", "Cross-Play", "Survival"],
        "arabic": False,
        "accent": "#F97316",
        "badge_en": "Cracked Anarchy",
        "badge_ar": "فوضى بدون قوانين",
        "desc_en": "The famous cracked 2b2t-style anarchy server with no rules, massive world history, and cross-play support.",
        "desc_ar": "أشهر سيرفر Anarchy مكرك بأسلوب 2b2t بدون قوانين وبعالم ضخم وتاريخ طويل مع دعم اللعب المشترك.",
    },
]

DEFAULT_CONFIG: dict[str, Any] = {
    "first_run_completed": False,
    "language": "en",  # Primary: English ('en'), Secondary: Arabic ('ar')
    "theme": "dark",   # Primary: Obsidian OLED Dark ('dark'), Secondary: Pearl Light ('light')
    "accent": "purple",
    "account_mode": "cracked",  # 'official' or 'cracked'
    "accounts": [],
    "active_account_id": None,
    "selected_instance_id": "vanilla-latest",
    "last_version": "",
    "last_loader": "fabric",
    "quick_join_server": "",
    "network": {"parallel_connections": 8},  # Optional host[:port] for instant server join on launch
    "servers": copy.deepcopy(DEFAULT_SERVERS),
    "skins": {
        "items": [],
        "selected_skin_id": None,
        "apply_offline_pack": True,
    },
    "java": {
        "ram_mb": DEFAULT_ALLOCATED_RAM_MB,
        "min_ram_mb": min(1024, DEFAULT_ALLOCATED_RAM_MB),
        "mode": "auto",  # 'auto' (smart match) or 'manual' (explicit path/version)
        "manual_path": "",
        "preferred_version": "auto",
        "jvm_args": "-XX:+UnlockExperimentalVMOptions -XX:+UseG1GC -XX:G1NewSizePercent=20 -XX:G1ReservePercent=20 -XX:MaxGCPauseMillis=35 -XX:G1HeapRegionSize=16M",
    },
    "optimization": {
        "jvm_preset": "astren_ultra",  # 'astren_ultra', 'astren_cloor', 'astren_lokey', 'astren_mini', 'aikar', 'zgc', 'fps', 'extreme_fps', 'custom'
        "process_priority": "normal",    # 'normal', 'high'
        "parallel_downloads": 12,        # 2..16 concurrent workers
        "auto_tune_options": True,       # Apply safe FPS-oriented game defaults on launch.
        "fast_gc_check_on_launch": True, # Fast small-heap GC check on every launch (fallback: astren_cloor).
        "disable_vsync": True,           # Allow disabling VSync in Linux GPU/WM env vars.
        "mute_minecraft_music": True,    # Mute menu/background music in options.txt on launch.
        "ultra_perf_enabled": False,
        "ultra_perf_report": {},
        "native_gui": False,            # Reserved; release builds force Shift GUI off.
        "linux_gamemode": True,          # Auto-use Feral GameMode (gamemoderun) on Linux when installed
        "linux_mangohud": False,         # Optional MangoHud FPS overlay on Linux
        "linux_discrete_gpu": True,      # DRI_PRIME=1 & NVIDIA Prime Render Offload on Linux laptops
        "linux_display_backend": "auto",  # "auto" (auto-fix NVIDIA legacy on Wayland), "x11", "wayland"
        "hardware_tier": "auto",         # 'auto', 'low', 'medium', 'high'
        "lite_ui": False,                # Disable heavy blur/aurora FX for old/low-end GPUs
    },
    "game": {
        "width": 1280,
        "height": 720,
        "fullscreen": False,
        "borderless_fullscreen": False,
        "close_launcher_on_start": False,
    },
    "api_keys": {
        "curseforge_api_key": "",
        "modrinth_api_key": "",
        "microsoft_client_id": "",
        "microsoft_redirect_uri": "http://127.0.0.1:28465/callback",
    },
    "instances": [],
}


def ensure_directories() -> None:
    """Create all required Astren Client directories, migrating legacy configs if present."""
    if not CONFIG_PATH.exists():
        for legacy in _LEGACY_APP_DIRS:
            if legacy != APP_DIR and (legacy / "config.json").exists():
                try:
                    shutil.copytree(legacy, APP_DIR, dirs_exist_ok=True)
                    break
                except OSError:
                    pass
    for folder in (APP_DIR, MINECRAFT_DIR, INSTANCES_DIR, JAVA_DIR, SKINS_DIR, CACHE_DIR):
        folder.mkdir(parents=True, exist_ok=True)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _normalize_config(data: dict[str, Any]) -> dict[str, Any]:
    """Enforce internal invariants so settings never contradict each other."""
    def as_int(value: Any, fallback: int) -> int:
        try:
            return int(value)
        except (ValueError, TypeError, OverflowError):
            return fallback

    java = data.get("java")
    if not isinstance(java, dict):
        java = data["java"] = copy.deepcopy(DEFAULT_CONFIG["java"])
    ram = max(512, as_int(java.get("ram_mb"), DEFAULT_ALLOCATED_RAM_MB))
    min_ram = max(256, min(ram, as_int(java.get("min_ram_mb"), 1024)))
    java["ram_mb"] = ram
    java["min_ram_mb"] = min_ram

    if java.get("mode") not in ("auto", "manual"):
        java["mode"] = "auto"

    opt = data.get("optimization")
    if not isinstance(opt, dict):
        opt = data["optimization"] = copy.deepcopy(DEFAULT_CONFIG["optimization"])
    _legacy_preset_map = {"obsidian_ultra": "astren_ultra", "obsidian_mini": "astren_mini", "obsidian_lite": "astren_lite"}
    if opt.get("jvm_preset") in _legacy_preset_map:
        opt["jvm_preset"] = _legacy_preset_map[opt["jvm_preset"]]
    valid_presets = ("hyperdrive", "astren_ultra", "astren_cloor", "astren_lokey", "astren_mini", "astren_lite", "aikar", "zgc", "fps", "extreme_fps", "custom")
    if opt.get("jvm_preset") not in valid_presets:
        opt["jvm_preset"] = "astren_ultra"
    opt["parallel_downloads"] = max(2, min(16, as_int(opt.get("parallel_downloads"), 12)))
    if opt.get("process_priority") not in ("normal", "high"):
        opt["process_priority"] = "normal"
    if opt.get("linux_display_backend") not in ("auto", "x11", "wayland"):
        opt["linux_display_backend"] = "auto"

    if data.get("accent") not in ACCENT_COLORS:
        data["accent"] = "purple"
    if data.get("theme") not in ("dark", "light"):
        data["theme"] = "dark"
    if data.get("language") not in ("en", "ar"):
        data["language"] = "en"
    net = data.get("network")
    if not isinstance(net, dict):
        net = data["network"] = copy.deepcopy(DEFAULT_CONFIG["network"])
    try:
        net["parallel_connections"] = max(2, min(16, int(net.get("parallel_connections", 8))))
    except (TypeError, ValueError):
        net["parallel_connections"] = 8
    return data


# Exact types returned by ConfigStore.get() without a defensive deepcopy.
_IMMUTABLE_CONFIG_TYPES: tuple[type, ...] = (str, int, float, bool, type(None))


class ConfigStore:
    """Thread-safe configuration manager that persists every update atomically."""

    def __init__(self, path: Path = CONFIG_PATH) -> None:
        self._path = path
        self._lock = threading.RLock()
        ensure_directories()
        self._data = self._load()

    def _load(self) -> dict[str, Any]:
        if not self._path.exists():
            data = _normalize_config(copy.deepcopy(DEFAULT_CONFIG))
            self._apply_env_keys(data)
            self._write_atomic(data)
            return data
        # I/O failures (e.g. permissions) must not be treated as corruption.
        try:
            text = self._path.read_text(encoding="utf-8")
            raw = json.loads(text)
            if not isinstance(raw, dict):
                raise ValueError("Invalid config format")
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            backup = self._path.with_suffix(".json.bak")
            if backup.exists():
                import uuid
                backup = self._path.with_name(self._path.name + "." + uuid.uuid4().hex + ".bak")
            self._path.replace(backup)
            good_path = self._path.with_suffix(".json.good")
            if good_path.exists():
                try:
                    good_raw = json.loads(good_path.read_text(encoding="utf-8"))
                    if isinstance(good_raw, dict):
                        recovered = self._transform_secrets(_normalize_config(_deep_merge(DEFAULT_CONFIG, good_raw)), protect=False)
                        self._apply_env_keys(recovered)
                        self._write_atomic(recovered)
                        return recovered
                except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
                    pass
            data = _normalize_config(copy.deepcopy(DEFAULT_CONFIG))
            self._apply_env_keys(data)
            return data
        merged = self._transform_secrets(_normalize_config(_deep_merge(DEFAULT_CONFIG, raw)), protect=False)
        self._apply_env_keys(merged)
        # Auto-migrate legacy insecure file permissions (Unix) or plaintext secrets (Windows)
        needs_migration = False
        try:
            if os.name != "nt":
                mode = self._path.stat().st_mode & 0o777
                if mode & 0o077:
                    needs_migration = True
            else:
                for acc in (raw.get("accounts") or []):
                    if isinstance(acc, dict):
                        for k in ("access_token", "refresh_token"):
                            v = acc.get(k)
                            if isinstance(v, str) and v and not v.startswith("dpapi:"):
                                needs_migration = True
                api_keys = raw.get("api_keys")
                if isinstance(api_keys, dict):
                    for k in ("curseforge_api_key", "modrinth_api_key"):
                        v = api_keys.get(k)
                        if isinstance(v, str) and v and not v.startswith("dpapi:"):
                            needs_migration = True
        except OSError:
            pass
        if needs_migration:
            try:
                self._write_atomic(merged)
            except Exception:
                pass
        return merged

    def _apply_env_keys(self, data: dict[str, Any]) -> None:
        """Populate empty API keys from environment variables or optional .env file."""
        env_map = {
            "ASTREN_CLIENT_MS_ID": ("api_keys", "microsoft_client_id"),
            "ASTREN_MS_CLIENT_ID": ("api_keys", "microsoft_client_id"),
            "CURSEFORGE_API_KEY": ("api_keys", "curseforge_api_key"),
            "MODRINTH_API_KEY": ("api_keys", "modrinth_api_key"),
        }
        dotenv_vals: dict[str, str] = {}
        for env_file in (APP_DIR / ".env", Path.cwd() / ".env"):
            if env_file.exists():
                for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                    s = line.strip()
                    if s and not s.startswith("#") and "=" in s:
                        k, v = s.split("=", 1)
                        dotenv_vals[k.strip()] = v.strip().strip('"').strip("'")
        for env_key, (section, field) in env_map.items():
            val = os.environ.get(env_key) or dotenv_vals.get(env_key, "")
            if val and not data.get(section, {}).get(field):
                data.setdefault(section, {})[field] = val

    @staticmethod
    def _dpapi_protect(plaintext: str) -> str:
        """Encrypt a secret string using Windows DPAPI (CurrentUser) when running on Windows."""
        if os.name != "nt" or not plaintext or plaintext.startswith("dpapi:"):
            return plaintext
        try:
            import base64
            import ctypes
            from ctypes import wintypes

            class DATA_BLOB(ctypes.Structure):
                _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

            raw = plaintext.encode("utf-8")
            buf = ctypes.create_string_buffer(raw, len(raw))
            blob_in = DATA_BLOB(len(raw), buf)
            blob_out = DATA_BLOB()
            if ctypes.windll.crypt32.CryptProtectData(
                ctypes.byref(blob_in), None, None, None, None, 0x01, ctypes.byref(blob_out)
            ):
                try:
                    enc = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                    return "dpapi:" + base64.b64encode(enc).decode("ascii")
                finally:
                    ctypes.windll.kernel32.LocalFree(blob_out.pbData)
        except Exception as exc:
            raise RuntimeError(f"Windows DPAPI CryptProtectData failed: {exc}") from exc
        raise RuntimeError("Windows DPAPI CryptProtectData returned FALSE; refusing to save secret in plaintext.")

    @staticmethod
    def _dpapi_unprotect(ciphertext: str) -> str:
        """Decrypt a Windows DPAPI-protected secret string when running on Windows."""
        if os.name != "nt" or not ciphertext or not ciphertext.startswith("dpapi:"):
            return ciphertext
        try:
            import base64
            import ctypes
            from ctypes import wintypes

            class DATA_BLOB(ctypes.Structure):
                _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

            raw = base64.b64decode(ciphertext[6:])
            buf = ctypes.create_string_buffer(raw, len(raw))
            blob_in = DATA_BLOB(len(raw), buf)
            blob_out = DATA_BLOB()
            if ctypes.windll.crypt32.CryptUnprotectData(
                ctypes.byref(blob_in), None, None, None, None, 0x01, ctypes.byref(blob_out)
            ):
                try:
                    dec = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                    return dec.decode("utf-8")
                finally:
                    ctypes.windll.kernel32.LocalFree(blob_out.pbData)
        except Exception:
            pass
        return ""

    def _transform_secrets(self, data: dict[str, Any], protect: bool) -> dict[str, Any]:
        fn = self._dpapi_protect if protect else self._dpapi_unprotect
        out = copy.deepcopy(data)
        if isinstance(out.get("accounts"), list):
            for acc in out["accounts"]:
                if isinstance(acc, dict):
                    for k in ("access_token", "refresh_token"):
                        if isinstance(acc.get(k), str) and acc[k]:
                            acc[k] = fn(acc[k])
        if isinstance(out.get("api_keys"), dict):
            for k in ("curseforge_api_key", "modrinth_api_key"):
                if isinstance(out["api_keys"].get(k), str) and out["api_keys"][k]:
                    out["api_keys"][k] = fn(out["api_keys"][k])
        return out

    def _write_atomic(self, data: dict[str, Any]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        persisted = self._transform_secrets(data, protect=True)
        # Serialize once: the last-known-good mirror is written from this same
        # text instead of being re-read from disk on every single save.
        text = json.dumps(persisted, indent=2, ensure_ascii=False)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self._path.parent, delete=False) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(text)
                tmp.flush()
                try:
                    os.fsync(tmp.fileno())
                except OSError:
                    pass
            if os.name != "nt":
                try:
                    os.chmod(tmp_path, 0o600)
                except OSError:
                    pass
            os.replace(tmp_path, self._path)
            # Maintain a last-known-good mirror for automatic crash/power-loss recovery
            try:
                good_path = self._path.with_suffix(".json.good")
                good_tmp = self._path.with_suffix(".json.good.tmp")
                good_tmp.write_text(text, encoding="utf-8")
                if os.name != "nt":
                    try:
                        os.chmod(good_tmp, 0o600)
                    except OSError:
                        pass
                os.replace(good_tmp, good_path)
            except OSError:
                pass
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

    def get_all(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    def get(self, key_path: str, default: Any = None) -> Any:
        with self._lock:
            cur: Any = self._data
            for part in key_path.split("."):
                if isinstance(cur, dict) and part in cur:
                    cur = cur[part]
                else:
                    return default
            # Scalars are immutable: handing them back directly skips a deepcopy
            # on the hottest read path in the launcher.
            if cur is None or type(cur) in _IMMUTABLE_CONFIG_TYPES:
                return cur
            return copy.deepcopy(cur)

    def set(self, key_path: str, value: Any) -> dict[str, Any]:
        with self._lock:
            data = copy.deepcopy(self._data)
            parts = key_path.split(".")
            cur: dict[str, Any] = data
            for part in parts[:-1]:
                if part not in cur or not isinstance(cur[part], dict):
                    cur[part] = {}
                cur = cur[part]
            cur[parts[-1]] = copy.deepcopy(value)
            data = _normalize_config(data)
            self._write_atomic(data)
            self._data = data
            return copy.deepcopy(self._data)

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            data = _normalize_config(_deep_merge(self._data, patch))
            self._write_atomic(data)
            self._data = data
            return copy.deepcopy(self._data)
