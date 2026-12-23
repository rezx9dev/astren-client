"""Strict input validators (minimum 3 characters, English ASCII only) and server address validation."""

from __future__ import annotations

import re
from pathlib import Path

ENGLISH_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,16}$")
ENGLISH_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{2,31}$")
SERVER_HOST_RE = re.compile(r"^[A-Za-z0-9.-]{2,253}(?::(\d{1,5}))?$")


def validate_english_username(username: str) -> str:
    """Validate Minecraft username: 3-16 English letters, digits, or underscore only."""
    clean = (username or "").strip()
    if not ENGLISH_USERNAME_RE.match(clean):
        raise ValueError(
            "Username must be 3 to 16 English characters only (A-Z, a-z, 0-9, _)."
        )
    return clean


def validate_english_name(name: str, label: str = "Name") -> str:
    """Validate profile/instance/skin name: minimum 3 characters, English ASCII only."""
    clean = (name or "").strip()
    if len(clean) < 3:
        raise ValueError(f"{label} must be at least 3 English characters.")
    if not ENGLISH_NAME_RE.match(clean):
        raise ValueError(
            f"{label} must use English characters only (A-Z, a-z, 0-9, space, _, -, .) and start with a letter or digit."
        )
    return clean


def validate_server_address(address: str) -> str:
    """Validate a Minecraft server host[:port] string (e.g. mc.hypixel.net or 127.0.0.1:25565)."""
    clean = (address or "").strip()
    match = SERVER_HOST_RE.match(clean)
    if not match or clean.startswith(".") or clean.endswith(".") or ".." in clean:
        raise ValueError("Server address must be a valid hostname or IP (e.g. mc.hypixel.net:25565).")
    port_str = match.group(1)
    if port_str is not None:
        port = int(port_str)
        if not (1 <= port <= 65535):
            raise ValueError("Server port must be between 1 and 65535.")
    return clean

_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._ -]{1,180}$")
_WIN_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def validate_https_url(url: str, allowed_hosts: set[str] | frozenset[str] | None = None) -> str:
    """Enforce strict HTTPS URL with no embedded credentials, control chars, or untrusted hosts."""
    from urllib.parse import urlparse

    clean = (url or "").strip()
    if not clean or any(ord(c) < 32 or ord(c) == 127 for c in clean):
        raise ValueError("URL must be a clean HTTPS link without control characters.")
    parsed = urlparse(clean)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Only HTTPS URLs with a valid hostname are permitted.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Embedded credentials in URLs are not permitted.")
    host = parsed.hostname.lower()
    if allowed_hosts is not None and host not in {h.lower() for h in allowed_hosts}:
        raise ValueError(f"Host '{host}' is not in the allowed trusted hosts list.")
    return clean


def validate_safe_filename(name: str) -> str:
    """Validate a standalone filename (no path separators, traversal, null bytes, or OS reserved names)."""
    clean = (name or "").strip()
    if not clean or "/" in clean or "\\" in clean or "\x00" in clean or ".." in clean:
        raise ValueError("Filename contains forbidden path traversal or separator characters.")
    if clean in (".", "..") or clean.endswith(".") or not _SAFE_FILENAME_RE.match(clean):
        raise ValueError("Filename contains unsupported characters or exceeds safe length.")
    stem = clean.split(".", 1)[0].upper()
    if stem in _WIN_RESERVED_NAMES:
        raise ValueError("Filename uses a reserved operating system device name.")
    return clean


def resolve_within_dir(base_dir: Path | str, target: Path | str) -> Path:
    """Resolve target path and guarantee it remains strictly inside base_dir (blocks symlink escapes)."""
    base_resolved = Path(base_dir).resolve()
    target_path = Path(target)
    candidate = (target_path if target_path.is_absolute() else (base_resolved / target_path)).resolve()
    if not candidate.is_relative_to(base_resolved):
        raise ValueError(f"Path escape blocked: '{target}' resolves outside '{base_resolved}'.")
    return candidate

