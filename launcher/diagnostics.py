"""Create a local, reviewable diagnostics bundle; no upload or telemetry."""
from __future__ import annotations

import json
import os
import platform
import re
import sys
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

_TOKEN_FIELD = re.compile(r'(?i)(["\']?(?:access[_-]?token|refresh[_-]?token|authorization|password|client_secret|api[_-]?key)["\']?\s*[:=]\s*["\']?)([^\s,;"\']+)')
_BEARER = re.compile(r'(?i)(bearer\s+)[A-Za-z0-9._~+/-]+')
_COMMAND_SECRET = re.compile(r'(?i)(--(?:accessToken|clientId|uuid|xuid)\s+)(\S+)')
_IPV4 = re.compile(r'(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])')
_URL_CREDENTIALS = re.compile(r'(?i)(https?://)[^/\s@]+@')
_EMAIL = re.compile(r'(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b')


def _private_values(config: dict[str, Any]) -> list[str]:
    values: set[str] = set()
    for account in config.get("accounts") or []:
        if isinstance(account, dict):
            for key in ("access_token", "refresh_token", "username", "uuid"):
                v = str(account.get(key) or "")
                if len(v) >= 4:
                    values.add(v)
    for v in (config.get("api_keys") or {}).values():
        if isinstance(v, str) and len(v) >= 8:
            values.add(v)
    for server in config.get("servers") or []:
        if isinstance(server, dict):
            address = str(server.get("address") or "")
            if len(address) >= 4:
                values.add(address)
    home = str(Path.home())
    if len(home) >= 4:
        values.add(home)
    return sorted(values, key=len, reverse=True)


def redact_text(value: str, private_values: list[str]) -> str:
    text = str(value)
    for secret in private_values:
        text = text.replace(secret, "[REDACTED]")
    text = _TOKEN_FIELD.sub(r'\1[REDACTED]', text)
    text = _BEARER.sub(r'\1[REDACTED]', text)
    text = _COMMAND_SECRET.sub(r'\1[REDACTED]', text)
    text = _IPV4.sub('[IP REDACTED]', text)
    text = _EMAIL.sub('[EMAIL REDACTED]', text)
    text = _URL_CREDENTIALS.sub(r'\1[REDACTED]@', text)
    return text


def _tail(path: Path, max_bytes: int = 128 * 1024) -> str:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - max_bytes))
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def create_diagnostics(app_dir: Path, game_dir: Path, config: dict[str, Any],
                       logs: list[dict[str, Any]], version: str,
                       mc_version: str = "", loader: str = "") -> Path:
    """Write selected redacted logs locally. User must review before sharing."""
    dest_dir = Path(app_dir) / "diagnostics"
    dest_dir.mkdir(parents=True, exist_ok=True)
    out = dest_dir / f"Astren-diagnostics-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}.zip"
    secret_values = _private_values(config)
    summary = {
        "app_version": version,
        "os": platform.system(), "os_release": platform.release(),
        "architecture": platform.machine(), "python": sys.version.split()[0],
        "display_session": os.environ.get("XDG_SESSION_TYPE", ""),
        "minecraft_version": mc_version, "loader": loader,
        "native_gui_enabled": False,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    try:
        from .rust_bridge import rust_search_logs, rust_system_info, rust_verify_dir
        sys_info = rust_system_info()
        if isinstance(sys_info, dict):
            summary["rust_system_info"] = sys_info
        dir_chk = rust_verify_dir(game_dir)
        if isinstance(dir_chk, dict):
            summary["game_dir_integrity"] = dir_chk
        latest_log = Path(game_dir) / "logs" / "latest.log"
        if latest_log.is_file():
            log_scan = rust_search_logs(latest_log, "", 60)
            if isinstance(log_scan, dict):
                summary["latest_log_stats"] = {
                    "total_lines": log_scan.get("total_lines", 0),
                    "error_count": log_scan.get("error_count", 0),
                    "warn_count": log_scan.get("warn_count", 0),
                    "fatal_count": log_scan.get("fatal_count", 0),
                }
    except Exception:
        pass
    console_lines = []
    for entry in logs[-500:]:
        message = str(entry.get("message", ""))
        if "[CHAT]" in message.upper():
            continue
        console_lines.append(f"{entry.get('timestamp', '')} [{entry.get('level', 'info')}] {message}")
    files = {
        "summary.json": json.dumps(summary, indent=2, ensure_ascii=False),
        "console.log": "\n".join(console_lines),
        "overlay.log": _tail(Path(game_dir) / "config" / "obsidian-shift-overlay-stderr.log"),
        "last-launch-error.log": _tail(Path(app_dir) / "last_error.log"),
        "startup.log": _tail(Path(app_dir) / "diagnostics" / "startup.log"),
        "READ-ME.txt": "This archive was created locally; it has not been uploaded. Review every file before sharing. Redaction is best effort and may miss personal information. No world files, account configuration or screenshots are included.\n",
    }
    try:
        from .rust_bridge import rust_build_diagnostics
        rust_diag = rust_build_diagnostics(out, files, secret_values)
        if isinstance(rust_diag, dict) and rust_diag.get("ok") and out.is_file():
            return out
    except Exception:
        pass
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest_dir, prefix=".diagnostic-", suffix=".part", delete=False) as f:
            tmp_path = Path(f.name)
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, text in files.items():
                archive.writestr(name, redact_text(text, secret_values))
        os.replace(tmp_path, out)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
    return out
