"""Pure-Python cross-platform Discord Rich Presence (IPC) client for Astren Client.

Supports Windows named pipes, macOS ($TMPDIR), and Linux (native, Flatpak, Snap, Vesktop),
validated Discord IPC handshake/response framing, Discord Activity metadata (type=0 Playing,
instance=True, assets, buttons, elapsed timestamps), live multiplayer server detection from
Minecraft logs, mod count & preset metadata, downloading/launching/playing/modding phases,
clean activity clearing on disable/exit, payload deduplication, coalescing async worker, and
automatic background reconnection.
"""

from __future__ import annotations

import json
import os
import re
import socket
import struct
import threading
import time
import uuid
from typing import Any

DEFAULT_DISCORD_CLIENT_ID = os.environ.get("ASTREN_DISCORD_CLIENT_ID", "1318234567890123456")
GITHUB_REPO_URL = "https://github.com/rezx9dev/astren-client"
DISCORD_INVITE_URL = "https://discord.gg/zFDwEK6vCb"

_IPC_OP_HANDSHAKE = 0
_IPC_OP_FRAME = 1
_IPC_OP_CLOSE = 2
_IPC_OP_PING = 3
_IPC_OP_PONG = 4
_MAX_IPC_FRAME_BYTES = 1024 * 1024  # 1 MiB safety bound

_LOG_CONNECT_RE = re.compile(
    r"Connecting to\s+([A-Za-z0-9._-]+)(?:,\s*(\d{2,5}))?",
    re.IGNORECASE,
)
_LOG_DISCONNECT_PATTERNS = (
    "disconnecting from server",
    "disconnected from server",
    "stopping singleplayer server",
    "lost connection:",
)

_LOADER_ASSET_MAP: dict[str, tuple[str, str]] = {
    "fabric": ("fabric", "Fabric"),
    "forge": ("forge", "Forge"),
    "neoforge": ("neoforge", "NeoForge"),
    "quilt": ("quilt", "Quilt"),
    "vanilla": ("vanilla", "Vanilla"),
}


def parse_server_from_log_line(line: str) -> tuple[str, str]:
    """Parse a live Minecraft stdout line for multiplayer server join/leave events.

    Returns:
        ("join", "host[:port]") when connecting to a multiplayer server,
        ("leave", "") when disconnecting back to menu,
        ("", "") otherwise.
    """
    if not line:
        return "", ""
    m = _LOG_CONNECT_RE.search(line)
    if m:
        host = m.group(1).strip().rstrip(".")
        port = (m.group(2) or "").strip()
        if host and host.lower() not in ("localhost", "127.0.0.1", "0.0.0.0"):
            addr = f"{host}:{port}" if port and port != "25565" else host
            return "join", addr
    low = line.lower()
    if any(p in low for p in _LOG_DISCONNECT_PATTERNS):
        return "leave", ""
    return "", ""


def _loader_asset(loader: str) -> tuple[str, str]:
    low = (loader or "vanilla").strip().lower()
    return _LOADER_ASSET_MAP.get(low, ("vanilla", low.title() if low else "Vanilla"))


def build_activity_payload(
    *,
    phase: str = "launcher",
    mc_version: str = "",
    loader: str = "vanilla",
    server: str = "",
    username: str = "",
    show_server: bool = True,
    start_ts: int | None = None,
    app_version: str = "1.0.0",
    mod_count: int = 0,
    preset: str = "",
    profile_name: str = "",
    download_label: str = "",
) -> dict[str, Any]:
    """Build a Discord SET_ACTIVITY payload (type=0 Playing) for all launcher/game phases."""
    p = (phase or "launcher").strip().lower()
    ver = (mc_version or "").strip()
    loader_key, loader_name = _loader_asset(loader)
    mc_n = int(mod_count or 0)
    mods_suffix = f" • {mc_n} mods" if mc_n > 0 else ""

    if p == "playing":
        details = (
            f"Playing Minecraft {ver} ({loader_name}){mods_suffix}".strip()
            if ver
            else f"Playing Minecraft ({loader_name}){mods_suffix}"
        )
        if server:
            state = f"Multiplayer: {server}" if show_server else "Playing Multiplayer"
        elif profile_name:
            state = f"Singleplayer • {profile_name}"
        else:
            state = f"Singleplayer • {username}" if username else "Singleplayer"
    elif p == "downloading":
        details = download_label.strip() if download_label.strip() else "Downloading Game Assets..."
        state = f"{ver} ({loader_name})" if ver else "Astren Rust Core Downloader"
    elif p == "launching":
        details = f"Launching Minecraft {ver} ({loader_name})".strip() if ver else "Launching Minecraft"
        preset_txt = preset.replace("_", " ").title() if preset else "Astren Ultra"
        state = f"FPS Engine: {preset_txt}"
    elif p == "modding":
        details = f"Customizing {profile_name}" if profile_name else "Managing Mods & Profiles"
        state = f"{ver} ({loader_name}){mods_suffix}" if ver else f"{loader_name}{mods_suffix}"
    else:
        details = "In Launcher — Ready to Play"
        if ver:
            prof = f"{profile_name} · " if profile_name else ""
            state = f"Selected: {prof}{ver} ({loader_name}){mods_suffix}"
        else:
            state = "Managing Mods & Profiles"

    activity: dict[str, Any] = {
        "type": 0,  # Discord ActivityType.PLAYING
        "instance": p == "playing",
        "details": details[:128],
        "state": state[:128],
        "assets": {
            "large_image": "astren_logo",
            "large_text": f"Astren Client v{app_version}"[:128],
            "small_image": loader_key,
            "small_text": f"{loader_name} • Astren v{app_version}"[:128],
        },
        "buttons": [
            {"label": "Download Astren Client"[:32], "url": GITHUB_REPO_URL},
            {"label": "Join Discord Community"[:32], "url": DISCORD_INVITE_URL},
        ],
    }
    if start_ts is not None:
        activity["timestamps"] = {"start": int(start_ts)}
    return activity


def _encode_ipc_frame(opcode: int, payload: dict[str, Any]) -> bytes:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return struct.pack("<II", opcode, len(body)) + body


def _decode_ipc_header(header: bytes) -> tuple[int, int]:
    if len(header) != 8:
        raise ValueError("Truncated Discord IPC header")
    opcode, length = struct.unpack("<II", header)
    if length > _MAX_IPC_FRAME_BYTES:
        raise ValueError(f"Discord IPC frame too large: {length}")
    return opcode, length


def _find_ipc_candidates() -> list[str]:
    if os.name == "nt":
        return [rf"\\.\pipe\discord-ipc-{i}" for i in range(10)]
    dirs: list[str] = []
    for env_key in ("XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP"):
        val = os.environ.get(env_key)
        if val and os.path.isdir(val):
            dirs.append(val)
    if os.path.isdir("/tmp"):
        dirs.append("/tmp")
    candidates: list[str] = []
    for base in dict.fromkeys(dirs):
        sub_dirs = [base]
        for rel in (
            os.path.join("app", "com.discordapp.Discord"),
            os.path.join("app", "dev.vencord.Vesktop"),
            "snap.discord",
        ):
            full = os.path.join(base, rel)
            if os.path.isdir(full):
                sub_dirs.append(full)
        for d in sub_dirs:
            for i in range(10):
                candidates.append(os.path.join(d, f"discord-ipc-{i}"))
    return candidates


def _recv_exact_socket(sock: socket.socket, n: int) -> bytes:
    chunks: list[bytes] = []
    remaining = n
    while remaining > 0:
        part = sock.recv(remaining)
        if not part:
            raise ConnectionError("Discord IPC socket closed")
        chunks.append(part)
        remaining -= len(part)
    return b"".join(chunks)


def _read_exact_file(fh: Any, n: int) -> bytes:
    chunks: list[bytes] = []
    remaining = n
    while remaining > 0:
        part = fh.read(remaining)
        if not part:
            raise ConnectionError("Discord IPC pipe closed")
        chunks.append(part)
        remaining -= len(part)
    return b"".join(chunks)


class DiscordRPCManager:
    """Thread-safe non-blocking Discord Rich Presence manager with coalescing worker & auto-reconnect."""

    def __init__(self, client_id: str = DEFAULT_DISCORD_CLIENT_ID, app_version: str = "1.0.0") -> None:
        self.client_id = str(client_id or DEFAULT_DISCORD_CLIENT_ID).strip()
        self.app_version = app_version
        self._enabled = True
        self._show_server = True
        self._lock = threading.Lock()
        self._conn: Any = None
        self._connected = False
        self._start_ts = int(time.time())
        self._state: dict[str, Any] = {
            "phase": "launcher",
            "mc_version": "",
            "loader": "vanilla",
            "server": "",
            "username": "",
            "mod_count": 0,
            "preset": "",
            "profile_name": "",
            "download_label": "",
        }
        self._last_sent_key: str = ""
        self._last_error = ""
        self._stop_event = threading.Event()
        self._heartbeat_thread: threading.Thread | None = None
        # Single coalescing background worker (prevents thread-per-event churn)
        self._worker_cond = threading.Condition(self._lock)
        self._pending_update: dict[str, Any] | None = None
        self._worker_thread: threading.Thread | None = None

    def _ensure_worker_unlocked(self) -> None:
        if self._worker_thread is not None and self._worker_thread.is_alive():
            return
        self._stop_event.clear()

        def _worker() -> None:
            while not self._stop_event.is_set():
                with self._worker_cond:
                    while self._pending_update is None and not self._stop_event.is_set():
                        self._worker_cond.wait(timeout=1.0)
                    if self._stop_event.is_set():
                        return
                    kwargs = self._pending_update
                    self._pending_update = None
                if kwargs is not None:
                    try:
                        self.update_presence(**kwargs)
                    except Exception:
                        pass

        t = threading.Thread(target=_worker, daemon=True, name="astren-discord-rpc-worker")
        t.start()
        self._worker_thread = t

    def start_heartbeat(self, interval_sec: float = 15.0) -> None:
        """Start background reconnect loop so Discord opened after launcher still receives presence."""
        with self._lock:
            if self._heartbeat_thread is not None and self._heartbeat_thread.is_alive():
                return
            self._stop_event.clear()

            def _loop() -> None:
                while not self._stop_event.wait(max(5.0, float(interval_sec))):
                    with self._lock:
                        should_retry = self._enabled and not self._connected
                        st = dict(self._state)
                    if should_retry:
                        try:
                            self.update_presence(**st)
                        except Exception:
                            pass

            t = threading.Thread(target=_loop, daemon=True, name="astren-discord-rpc")
            t.start()
            self._heartbeat_thread = t

    def configure(
        self,
        *,
        enabled: bool = True,
        show_server: bool = True,
        client_id: str | None = None,
    ) -> None:
        with self._lock:
            new_enabled = bool(enabled)
            new_show = bool(show_server)
            cid_changed = False
            if client_id is not None:
                cleaned = str(client_id).strip()
                if cleaned and cleaned != self.client_id:
                    self.client_id = cleaned
                    cid_changed = True
            self._enabled = new_enabled
            self._show_server = new_show
            self._last_sent_key = ""
            if not self._enabled:
                self._clear_activity_unlocked()
                self._close_conn_unlocked()
            elif cid_changed:
                self._close_conn_unlocked()

    def _read_frame_unlocked(self, conn: Any) -> tuple[int, dict[str, Any]]:
        if os.name == "nt":
            header = _read_exact_file(conn, 8)
            opcode, length = _decode_ipc_header(header)
            body = _read_exact_file(conn, length) if length else b"{}"
        else:
            header = _recv_exact_socket(conn, 8)
            opcode, length = _decode_ipc_header(header)
            body = _recv_exact_socket(conn, length) if length else b"{}"
        try:
            data = json.loads(body.decode("utf-8", errors="replace"))
        except ValueError:
            data = {}
        return opcode, data if isinstance(data, dict) else {}

    def _send_frame_unlocked(self, opcode: int, payload: dict[str, Any]) -> None:
        frame = _encode_ipc_frame(opcode, payload)
        if os.name == "nt":
            self._conn.write(frame)
        else:
            self._conn.sendall(frame)

    def _clear_activity_unlocked(self) -> None:
        if not self._connected or self._conn is None:
            return
        try:
            payload = {
                "cmd": "SET_ACTIVITY",
                "args": {"pid": os.getpid(), "activity": None},
                "nonce": str(uuid.uuid4()),
            }
            self._send_frame_unlocked(_IPC_OP_FRAME, payload)
        except Exception:
            pass

    def _close_conn_unlocked(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
        self._conn = None
        self._connected = False
        self._last_sent_key = ""

    def _connect_unlocked(self) -> bool:
        if self._connected and self._conn is not None:
            return True
        for path in _find_ipc_candidates():
            conn: Any = None
            try:
                if os.name == "nt":
                    conn = open(path, "r+b", buffering=0)
                    conn.write(_encode_ipc_frame(_IPC_OP_HANDSHAKE, {"v": 1, "client_id": self.client_id}))
                else:
                    if not os.path.exists(path):
                        continue
                    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    sock.settimeout(1.2)
                    sock.connect(path)
                    conn = sock
                    sock.sendall(_encode_ipc_frame(_IPC_OP_HANDSHAKE, {"v": 1, "client_id": self.client_id}))

                op, data = self._read_frame_unlocked(conn)
                if op == _IPC_OP_CLOSE or data.get("evt") == "ERROR":
                    msg = data.get("message") or data.get("data", {}).get("message") or f"Discord IPC rejected handshake (op={op})"
                    self._last_error = str(msg)
                    try:
                        conn.close()
                    except Exception:
                        pass
                    continue
                self._conn = conn
                self._connected = True
                self._last_error = ""
                self._last_sent_key = ""
                return True
            except Exception as exc:
                self._last_error = str(exc)
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
        self._connected = False
        return False

    def clear_activity(self) -> dict[str, Any]:
        """Clear the active Discord Rich Presence activity without shutting down the manager."""
        with self._lock:
            self._clear_activity_unlocked()
            self._last_sent_key = ""
            return {"enabled": self._enabled, "connected": self._connected, "cleared": True}

    def update_presence(
        self,
        *,
        phase: str = "launcher",
        mc_version: str = "",
        loader: str = "vanilla",
        server: str = "",
        username: str = "",
        reset_timer: bool = False,
        mod_count: int = 0,
        preset: str = "",
        profile_name: str = "",
        download_label: str = "",
    ) -> dict[str, Any]:
        with self._lock:
            if reset_timer:
                self._start_ts = int(time.time())
            self._state = {
                "phase": phase,
                "mc_version": mc_version,
                "loader": loader,
                "server": server,
                "username": username,
                "mod_count": int(mod_count or 0),
                "preset": preset,
                "profile_name": profile_name,
                "download_label": download_label,
            }
            if not self._enabled:
                return {"enabled": False, "connected": False}

            activity = build_activity_payload(
                phase=phase,
                mc_version=mc_version,
                loader=loader,
                server=server,
                username=username,
                show_server=self._show_server,
                start_ts=self._start_ts,
                app_version=self.app_version,
                mod_count=int(mod_count or 0),
                preset=preset,
                profile_name=profile_name,
                download_label=download_label,
            )
            dedup_key = json.dumps(activity, sort_keys=True, separators=(",", ":"))
            if self._connected and self._conn is not None and dedup_key == self._last_sent_key:
                return {"enabled": True, "connected": True, "activity": activity, "deduplicated": True}

            payload = {
                "cmd": "SET_ACTIVITY",
                "args": {"pid": os.getpid(), "activity": activity},
                "nonce": str(uuid.uuid4()),
            }
            if self._connect_unlocked():
                try:
                    self._send_frame_unlocked(_IPC_OP_FRAME, payload)
                    # Drain response frame (non-fatal on timeout) so IPC buffer never stalls
                    try:
                        op, resp = self._read_frame_unlocked(self._conn)
                        if op == _IPC_OP_CLOSE:
                            self._last_error = str(resp.get("message") or "Discord IPC closed")
                            self._close_conn_unlocked()
                            return {"enabled": True, "connected": False, "activity": activity}
                    except TimeoutError:
                        pass
                    self._last_sent_key = dedup_key
                    return {"enabled": True, "connected": True, "activity": activity}
                except Exception as exc:
                    self._last_error = str(exc)
                    self._close_conn_unlocked()
            return {"enabled": True, "connected": False, "activity": activity}

    def update_async(self, **kwargs: Any) -> None:
        """Coalesce rapid presence updates onto a single lightweight daemon worker thread."""
        with self._worker_cond:
            if self._pending_update is not None and self._pending_update.get("reset_timer"):
                kwargs.setdefault("reset_timer", True)
            self._pending_update = dict(kwargs)
            self._ensure_worker_unlocked()
            self._worker_cond.notify()

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self._enabled,
                "show_server": self._show_server,
                "connected": self._connected,
                "client_id": self.client_id,
                "state": dict(self._state),
                "last_error": self._last_error,
            }

    def close(self) -> None:
        with self._worker_cond:
            self._stop_event.set()
            self._pending_update = None
            self._worker_cond.notify_all()
            self._clear_activity_unlocked()
            self._close_conn_unlocked()
