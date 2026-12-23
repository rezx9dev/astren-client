"""High-speed 12-connection parallel Download Manager with Happy Eyeballs, Multi-Mirror Failover, DoH + libcurl fallback & Rust acceleration."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter

from .config import CACHE_DIR
from .rust_bridge import get_rust_core_status, rust_download_batch, rust_fetch_json, rust_hash_file

_META_CACHE_DIR = CACHE_DIR / "meta_cache"
_ORIG_SESSION_REQUEST = requests.Session.request

# Multi-mirror rewrite rules: (source_prefix, [mirror_prefixes...])
_MIRROR_RULES: list[tuple[str, list[str]]] = [
    (
        "https://meta.fabricmc.net/",
        [
            "https://bmclapi2.bangbang93.com/fabric-meta/",
        ],
    ),
    (
        "https://maven.fabricmc.net/",
        [
            "https://bmclapi2.bangbang93.com/maven/",
            "https://repo1.maven.org/maven2/",
        ],
    ),
    (
        "https://piston-meta.mojang.com/",
        [
            "https://bmclapi2.bangbang93.com/",
        ],
    ),
    (
        "https://launchermeta.mojang.com/",
        [
            "https://bmclapi2.bangbang93.com/",
        ],
    ),
    (
        "https://piston-data.mojang.com/",
        [
            "https://bmclapi2.bangbang93.com/",
        ],
    ),
    (
        "https://launcher.mojang.com/",
        [
            "https://bmclapi2.bangbang93.com/",
        ],
    ),
    (
        "https://libraries.minecraft.net/",
        [
            "https://bmclapi2.bangbang93.com/maven/",
            "https://repo1.maven.org/maven2/",
        ],
    ),
    (
        "https://resources.download.minecraft.net/",
        [
            "https://bmclapi2.bangbang93.com/assets/",
        ],
    ),
    (
        "https://maven.minecraftforge.net/",
        [
            "https://bmclapi2.bangbang93.com/maven/",
        ],
    ),
    (
        "https://files.minecraftforge.net/maven/",
        [
            "https://bmclapi2.bangbang93.com/maven/",
        ],
    ),
    (
        "https://maven.neoforged.net/releases/",
        [
            "https://bmclapi2.bangbang93.com/maven/",
        ],
    ),
    (
        "https://maven.quiltmc.org/repository/release/",
        [
            "https://bmclapi2.bangbang93.com/maven/",
            "https://repo1.maven.org/maven2/",
        ],
    ),
]

_HEALTH_LOCK = threading.Lock()
_HOST_FAIL_UNTIL: dict[str, float] = {}
_HOST_COOLDOWN_SEC = 180.0
_DOH_CACHE: dict[str, str] = {}


def _mark_host_unhealthy(url: str) -> None:
    try:
        host = (urlparse(url).hostname or "").lower()
        if host:
            with _HEALTH_LOCK:
                _HOST_FAIL_UNTIL[host] = time.monotonic() + _HOST_COOLDOWN_SEC
    except Exception:
        pass


def _mark_host_healthy(url: str) -> None:
    try:
        host = (urlparse(url).hostname or "").lower()
        if host:
            with _HEALTH_LOCK:
                _HOST_FAIL_UNTIL.pop(host, None)
    except Exception:
        pass


def _is_host_unhealthy(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
        if not host:
            return False
        with _HEALTH_LOCK:
            until = _HOST_FAIL_UNTIL.get(host, 0.0)
            if until <= 0.0:
                return False
            if time.monotonic() >= until:
                _HOST_FAIL_UNTIL.pop(host, None)
                return False
            return True
    except Exception:
        return False


def build_mirror_urls(url: str, extra_fallbacks: list[str] | None = None) -> list[str]:
    """Return ordered list of [primary, mirror1, ...] with unhealthy hosts deprioritized automatically."""
    raw = (url or "").strip()
    if not raw:
        return []
    candidates: list[str] = [raw]
    for src_prefix, mirrors in _MIRROR_RULES:
        if raw.startswith(src_prefix):
            suffix = raw[len(src_prefix):]
            for m_prefix in mirrors:
                cand = f"{m_prefix}{suffix}"
                if cand not in candidates:
                    candidates.append(cand)
            break
    if extra_fallbacks:
        for fb in extra_fallbacks:
            fb_s = (fb or "").strip()
            if fb_s and fb_s not in candidates:
                candidates.append(fb_s)

    healthy = [u for u in candidates if not _is_host_unhealthy(u)]
    unhealthy = [u for u in candidates if _is_host_unhealthy(u)]
    return healthy + unhealthy


def _download_matches(item: dict[str, Any]) -> bool:
    """Validate all integrity information supplied for a download."""
    try:
        path = Path(item["dest"])
        if not path.is_file():
            return False
        actual = path.stat().st_size
        size = int(item.get("size") or 0)
        digest = str(item.get("sha1") or "").strip().lower()
        if actual == 0 or (size > 0 and actual != size):
            return False
        return not digest or _sha1_file(path).lower() == digest
    except (OSError, ValueError, TypeError):
        return False


def _find_curl_binary() -> str | None:
    return shutil.which("curl") or (shutil.which("curl.exe") if os.name == "nt" else None)


_DOH_LOCK = threading.Lock()
_DOH_TTL_SEC = 600.0


def _doh_resolve_ipv4(hostname: str) -> str | None:
    """Resolve clean IPv4 address via Cloudflare/Google DNS-over-HTTPS with thread-safe TTL cache."""
    host = (hostname or "").strip().lower()
    if not host:
        return None
    now = time.monotonic()
    with _DOH_LOCK:
        cached = _DOH_CACHE.get(host)
        if isinstance(cached, tuple) and (now - cached[1]) < _DOH_TTL_SEC:
            return cached[0]
        if isinstance(cached, str):
            return cached
    endpoints = [
        (f"https://1.1.1.1/dns-query?name={host}&type=A", {"Accept": "application/dns-json"}),
        (f"https://8.8.8.8/resolve?name={host}&type=A", {"Accept": "application/json"}),
    ]
    with requests.Session() as sess:
        for ep, headers in endpoints:
            try:
                resp = _ORIG_SESSION_REQUEST(sess, "GET", ep, headers=headers, timeout=(4, 6))
                if resp.status_code == 200:
                    data = resp.json()
                    for ans in data.get("Answer") or []:
                        if ans.get("type") == 1 and ans.get("data"):
                            ip = str(ans["data"]).strip()
                            with _DOH_LOCK:
                                _DOH_CACHE[host] = (ip, time.monotonic())
                            return ip
            except Exception:
                continue
    return None


def _curl_fetch_bytes(
    url: str,
    timeout_sec: int = 25,
    force_ipv4: bool = True,
    http11: bool = False,
    resolve_ip: str | None = None,
) -> bytes | None:
    """Use system libcurl (native HTTP/2 + Happy Eyeballs + system TLS) as rock-solid transport fallback."""
    curl = _find_curl_binary()
    if not curl:
        return None
    cmd = [
        curl,
        "-fsSL",
        "--connect-timeout",
        str(max(5, min(10, timeout_sec // 2))),
        "--max-time",
        str(max(12, timeout_sec)),
        "-A",
        "AstrenClient/1.0.0 (Turbo-Downloader)",
    ]
    if force_ipv4:
        cmd.append("-4")
    if http11:
        cmd.append("--http1.1")
    if resolve_ip:
        parsed = urlparse(url)
        if parsed.hostname:
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            cmd.extend(["--resolve", f"{parsed.hostname}:{port}:{resolve_ip}"])
    cmd.append(url)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            timeout=max(14, timeout_sec + 4),
            creationflags=creationflags,
        )
        if res.returncode == 0 and res.stdout is not None:
            return res.stdout
    except Exception:
        pass
    return None


def _curl_download_file(
    url: str,
    dest: Path,
    timeout_sec: int = 45,
    force_ipv4: bool = True,
    resolve_ip: str | None = None,
) -> bool:
    """Download a file directly with system libcurl."""
    curl = _find_curl_binary()
    if not curl:
        return False
    cmd = [
        curl,
        "-fsSL",
        "--connect-timeout",
        "8",
        "--max-time",
        str(max(20, timeout_sec)),
        "-A",
        "AstrenClient/1.0.0 (Turbo-Downloader)",
        "-o",
        str(dest),
    ]
    if force_ipv4:
        cmd.append("-4")
    if resolve_ip:
        parsed = urlparse(url)
        if parsed.hostname:
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            cmd.extend(["--resolve", f"{parsed.hostname}:{port}:{resolve_ip}"])
    cmd.append(url)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            timeout=max(24, timeout_sec + 6),
            creationflags=creationflags,
        )
        return res.returncode == 0 and dest.is_file() and dest.stat().st_size > 0
    except Exception:
        return False


def _install_happy_eyeballs_guard() -> None:
    """Patch urllib3 create_connection to prefer IPv4 on dual-stack networks while keeping IPv6 fallback."""
    try:
        import urllib3.util.connection as u3conn

        if getattr(u3conn.create_connection, "_obsidian_he_patched", False):
            return

        def _smart_create_connection(
            address,
            timeout=socket._GLOBAL_DEFAULT_TIMEOUT,
            source_address=None,
            socket_options=None,
        ):
            host, port = address
            if host.startswith("["):
                host = host.strip("[]")
            err = None
            infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
            if not infos:
                raise OSError("getaddrinfo returns an empty list")
            v4 = [i for i in infos if i[0] == socket.AF_INET]
            v6 = [i for i in infos if i[0] == socket.AF_INET6]
            other = [i for i in infos if i[0] not in (socket.AF_INET, socket.AF_INET6)]
            ordered = v4 + v6 + other

            for res in ordered:
                af, socktype, proto, _, sa = res
                sock = None
                try:
                    sock = socket.socket(af, socktype, proto)
                    if socket_options:
                        for opt in socket_options:
                            sock.setsockopt(*opt)
                    if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                        sock.settimeout(timeout)
                    if source_address:
                        sock.bind(source_address)
                    sock.connect(sa)
                    return sock
                except OSError as e:
                    err = e
                    if sock is not None:
                        try:
                            sock.close()
                        except OSError:
                            pass
            if err is not None:
                raise err
            raise OSError("getaddrinfo returns an empty list")

        _smart_create_connection._obsidian_he_patched = True  # type: ignore[attr-defined]
        u3conn.create_connection = _smart_create_connection
    except Exception:
        pass


def _install_network_hang_guards() -> None:
    """Install Happy Eyeballs + automatic Multi-Mirror Failover + libcurl fallback into requests."""
    _install_happy_eyeballs_guard()
    try:
        if not getattr(requests.Session.request, "_obsidian_timeout_patched", False):
            def _safe_request(self, method, url, **kwargs):
                if kwargs.get("timeout") is None:
                    kwargs["timeout"] = (7, 28)
                is_get = str(method or "").upper() == "GET"
                is_stream = bool(kwargs.get("stream"))
                urls = build_mirror_urls(str(url)) if is_get else [str(url)]
                if not urls:
                    urls = [str(url)]

                last_exc: Exception | None = None
                for idx, target_url in enumerate(urls):
                    try:
                        resp = _ORIG_SESSION_REQUEST(self, method, target_url, **kwargs)
                        if is_get and resp.status_code >= 500 and idx < len(urls) - 1:
                            _mark_host_unhealthy(target_url)
                            resp.close()
                            continue
                        _mark_host_healthy(target_url)
                        return resp
                    except (
                        requests.exceptions.ConnectTimeout,
                        requests.exceptions.ReadTimeout,
                        requests.exceptions.ConnectionError,
                        requests.exceptions.SSLError,
                    ) as exc:
                        last_exc = exc
                        _mark_host_unhealthy(target_url)

                # Final fallback for non-streaming GET: system libcurl (with DoH fallback)
                if is_get and not is_stream:
                    for target_url in urls:
                        raw = _curl_fetch_bytes(target_url, timeout_sec=25, force_ipv4=True)
                        if raw is None:
                            ip = _doh_resolve_ipv4(urlparse(target_url).hostname or "")
                            if ip:
                                raw = _curl_fetch_bytes(target_url, timeout_sec=25, force_ipv4=True, resolve_ip=ip)
                        if raw is None:
                            raw = _curl_fetch_bytes(target_url, timeout_sec=25, force_ipv4=False, http11=True)
                        if raw is not None:
                            _mark_host_healthy(target_url)
                            fake = requests.Response()
                            fake.status_code = 200
                            fake._content = raw
                            fake.url = target_url
                            fake.encoding = "utf-8"
                            return fake

                if last_exc is not None:
                    raise last_exc
                return _ORIG_SESSION_REQUEST(self, method, url, **kwargs)

            _safe_request._obsidian_timeout_patched = True  # type: ignore[attr-defined]
            requests.Session.request = _safe_request  # type: ignore[method-assign]
    except Exception:
        pass


_install_network_hang_guards()


class DownloadCancelledError(Exception):
    """Raised immediately when a download task is cancelled by the user."""


def _make_turbo_session(pool_size: int = 64) -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "User-Agent": "AstrenClient/1.0.0 (Turbo-12x-Downloader)",
        "Connection": "keep-alive",
    })
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size, max_retries=0)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def _sha1_file(path: Path) -> str:
    rust_h = rust_hash_file(path)
    if rust_h and rust_h.get("sha1"):
        return str(rust_h["sha1"]).lower()
    with path.open("rb") as f:
        if hasattr(hashlib, "file_digest"):
            return hashlib.file_digest(f, "sha1").hexdigest()
        h = hashlib.sha1()
        for chunk in iter(lambda: f.read(262144), b""):
            h.update(chunk)
        return h.hexdigest()


def _cache_path_for(cache_key: str) -> Path:
    safe = hashlib.sha256(cache_key.encode("utf-8")).hexdigest()[:32]
    return _META_CACHE_DIR / f"{safe}.cache"


def resilient_fetch_bytes(
    url: str,
    *,
    session: requests.Session | None = None,
    timeout: tuple[int, int] = (6, 25),
    cache_key: str | None = None,
    extra_fallbacks: list[str] | None = None,
    cancel_event: threading.Event | None = None,
) -> bytes:
    """Fetch raw bytes with single-pass multi-mirror failover, DoH + libcurl fallback, and disk cache."""
    urls = build_mirror_urls(url, extra_fallbacks=extra_fallbacks)
    sess = session or _make_turbo_session(8)
    errors: list[str] = []

    # Pass 1: Direct Python requests (no nested mirror loop)
    for target_url in urls:
        if cancel_event and cancel_event.is_set():
            raise DownloadCancelledError("Download cancelled by user.")
        try:
            resp = _ORIG_SESSION_REQUEST(sess, "GET", target_url, timeout=timeout)
            if resp.status_code == 200:
                _mark_host_healthy(target_url)
                data = resp.content
                if cache_key and data:
                    try:
                        _META_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                        _cache_path_for(cache_key).write_bytes(data)
                    except OSError:
                        pass
                return data
            errors.append(f"{urlparse(target_url).hostname}: HTTP {resp.status_code}")
            if resp.status_code >= 500:
                _mark_host_unhealthy(target_url)
        except DownloadCancelledError:
            raise
        except Exception as exc:
            _mark_host_unhealthy(target_url)
            errors.append(f"{urlparse(target_url).hostname}: {type(exc).__name__}")

    # Pass 2: System libcurl (IPv4 -> DoH IPv4 -> HTTP/1.1) across all candidate mirrors
    for target_url in urls:
        if cancel_event and cancel_event.is_set():
            raise DownloadCancelledError("Download cancelled by user.")
        raw = _curl_fetch_bytes(target_url, timeout_sec=25, force_ipv4=True)
        if raw is None:
            ip = _doh_resolve_ipv4(urlparse(target_url).hostname or "")
            if ip:
                raw = _curl_fetch_bytes(target_url, timeout_sec=25, force_ipv4=True, resolve_ip=ip)
        if raw is None:
            raw = _curl_fetch_bytes(target_url, timeout_sec=25, force_ipv4=False, http11=True)
        if raw is not None:
            _mark_host_healthy(target_url)
            if cache_key and raw:
                try:
                    _META_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    _cache_path_for(cache_key).write_bytes(raw)
                except OSError:
                    pass
            return raw

    # Pass 3: Offline local cache
    if cache_key:
        cp = _cache_path_for(cache_key)
        if cp.is_file():
            try:
                return cp.read_bytes()
            except OSError:
                pass

    detail = "; ".join(errors[:4]) or "All mirrors timed out"
    raise ConnectionError(f"Failed to fetch {url} ({detail})")


def resilient_fetch_json(
    url: str,
    *,
    session: requests.Session | None = None,
    timeout: tuple[int, int] = (6, 25),
    cache_key: str | None = None,
    extra_fallbacks: list[str] | None = None,
    cancel_event: threading.Event | None = None,
) -> Any:
    """Fetch and parse JSON with Rust fast-path, multi-mirror failover, DoH + curl fallback, and disk cache."""
    if cancel_event and cancel_event.is_set():
        raise DownloadCancelledError("Download cancelled by user.")
    urls = build_mirror_urls(url, extra_fallbacks=extra_fallbacks)
    if urls:
        parsed_rust = rust_fetch_json(urls[0], timeout_ms=7000)
        if parsed_rust is not None:
            _mark_host_healthy(urls[0])
            if cache_key:
                try:
                    _META_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    _cache_path_for(cache_key).write_text(json.dumps(parsed_rust), encoding="utf-8")
                except OSError:
                    pass
            return parsed_rust

    raw = resilient_fetch_bytes(
        url,
        session=session,
        timeout=timeout,
        cache_key=cache_key,
        extra_fallbacks=extra_fallbacks,
        cancel_event=cancel_event,
    )
    return json.loads(raw.decode("utf-8", errors="replace"))


class DownloadManager:
    """Thread-safe download task registry with 12-connection parallel multi-mirror engine and real cancellation."""

    def __init__(
        self,
        default_workers: int = 12,
        on_update: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._destinations_condition = threading.Condition()
        self._reserved_destinations: set[str] = set()
        self._default_workers = max(2, min(16, int(default_workers)))
        self._on_update = on_update
        self._tasks: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_procs: dict[str, subprocess.Popen[str] | None] = {}
        self._active_responses: dict[str, list[requests.Response]] = {}
        self._session = _make_turbo_session(32)
        self._last_emit = 0.0

    @property
    def default_workers(self) -> int:
        return self._default_workers

    def set_default_workers(self, workers: int) -> int:
        with self._lock:
            self._default_workers = max(2, min(16, int(workers)))
        self._emit(force=True)
        return self._default_workers

    def _emit(self, force: bool = False) -> None:
        if self._on_update is None:
            return
        now = time.monotonic()
        if not force and (now - self._last_emit) < 0.12:
            return
        self._last_emit = now
        try:
            self._on_update(self.get_state())
        except Exception:
            pass

    def create_task(
        self,
        title: str,
        category: str = "game",
        total_bytes: int = 0,
        workers: int | None = None,
        stage: str = "Preparing...",
    ) -> str:
        task_id = f"dl-{uuid.uuid4().hex[:10]}"
        rust_status = get_rust_core_status()
        w = max(1, min(16, int(workers or self._default_workers)))
        now = time.time()
        with self._lock:
            self._tasks[task_id] = {
                "id": task_id,
                "title": title,
                "category": category,
                "status": "running",
                "stage": stage,
                "progress": 0,
                "completed_files": 0,
                "total_files": 0,
                "downloaded_bytes": 0,
                "total_bytes": max(0, int(total_bytes)),
                "speed_bps": 0,
                "eta_sec": None,
                "workers": w,
                "engine": rust_status["engine"],
                "started_at": now,
                "finished_at": None,
                "error": "",
            }
            self._order.insert(0, task_id)
            self._cancel_events[task_id] = threading.Event()
            self._active_procs[task_id] = None
            self._active_responses[task_id] = []
            if len(self._order) > 40:
                old_ids = self._order[40:]
                self._order = self._order[:40]
                for oid in old_ids:
                    if self._tasks.get(oid, {}).get("status") != "running":
                        self._tasks.pop(oid, None)
                        self._cancel_events.pop(oid, None)
                        self._active_procs.pop(oid, None)
                        self._active_responses.pop(oid, None)
        self._emit(force=True)
        return task_id

    def get_cancel_event(self, task_id: str) -> threading.Event:
        with self._lock:
            ev = self._cancel_events.get(task_id)
            if ev is None:
                ev = threading.Event()
                self._cancel_events[task_id] = ev
            return ev

    def is_cancelled(self, task_id: str) -> bool:
        with self._lock:
            ev = self._cancel_events.get(task_id)
            return bool(ev and ev.is_set())

    def check_cancelled(self, task_id: str) -> None:
        if self.is_cancelled(task_id):
            raise DownloadCancelledError("Download cancelled by user.")

    def update_task(self, task_id: str, force: bool = False, **fields: Any) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return
            if task["status"] == "cancelled" and fields.get("status") not in (None, "cancelled"):
                return
            task.update(fields)
        self._emit(force=force)

    def complete_task(self, task_id: str, stage: str = "Completed") -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task or task["status"] == "cancelled":
                return
            task["status"] = "completed"
            task["progress"] = 100
            task["stage"] = stage
            task["speed_bps"] = 0
            task["eta_sec"] = 0
            task["finished_at"] = time.time()
        self._emit(force=True)

    def fail_task(self, task_id: str, error: str) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task or task["status"] == "cancelled":
                return
            task["status"] = "failed"
            task["error"] = str(error)[:1000]
            task["stage"] = f"Failed: {str(error)[:240]}"
            task["speed_bps"] = 0
            task["eta_sec"] = None
            task["finished_at"] = time.time()
        self._emit(force=True)

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        """Immediately cancel a running download task, aborting all active streams and Rust workers."""
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return {"cancelled": False, "reason": "not_found"}
            ev = self._cancel_events.get(task_id)
            if ev is not None:
                ev.set()
            proc = self._active_procs.get(task_id)
            responses = list(self._active_responses.get(task_id, []))
            if task["status"] == "running":
                task["status"] = "cancelled"
                task["stage"] = "Cancelled"
                task["speed_bps"] = 0
                task["eta_sec"] = None
                task["finished_at"] = time.time()
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass
        for resp in responses:
            try:
                resp.close()
            except Exception:
                pass
        self._emit(force=True)
        return {"cancelled": True, "task_id": task_id}

    def cancel_all(self) -> dict[str, Any]:
        """Cancel all currently active download tasks."""
        with self._lock:
            active_ids = [tid for tid in self._order if self._tasks.get(tid, {}).get("status") == "running"]
        cancelled = []
        for tid in active_ids:
            self.cancel_task(tid)
            cancelled.append(tid)
        self._emit(force=True)
        return {"cancelled_count": len(cancelled), "task_ids": cancelled}

    def clear_finished(self) -> dict[str, Any]:
        """Remove completed, cancelled, and failed tasks from history."""
        with self._lock:
            keep = [tid for tid in self._order if self._tasks.get(tid, {}).get("status") == "running"]
            removed = [tid for tid in self._order if tid not in keep]
            self._order = keep
            for tid in removed:
                self._tasks.pop(tid, None)
                self._cancel_events.pop(tid, None)
                self._active_procs.pop(tid, None)
                self._active_responses.pop(tid, None)
        self._emit(force=True)
        return {"cleared": len(removed)}

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            tasks = [dict(self._tasks[tid]) for tid in self._order if tid in self._tasks]
            active = [t for t in tasks if t["status"] == "running"]
            history = [t for t in tasks if t["status"] != "running"]
            total_speed = sum(int(t.get("speed_bps") or 0) for t in active)
            rust_info = get_rust_core_status()
            return {
                "active": active,
                "history": history,
                "active_count": len(active),
                "total_speed_bps": total_speed,
                "default_workers": self._default_workers,
                "engine": rust_info["engine"],
                "rust_available": rust_info["available"],
                "cargo_available": rust_info["cargo_available"],
            }

    def _register_response(self, task_id: str, resp: requests.Response) -> None:
        with self._lock:
            self._active_responses.setdefault(task_id, []).append(resp)

    def _unregister_response(self, task_id: str, resp: requests.Response) -> None:
        with self._lock:
            lst = self._active_responses.get(task_id)
            if lst and resp in lst:
                lst.remove(resp)

    def _enrich_item_mirrors(self, item: dict[str, Any]) -> dict[str, Any]:
        urls = build_mirror_urls(item["url"], extra_fallbacks=item.get("fallback_urls"))
        enriched = dict(item)
        if urls:
            enriched["url"] = urls[0]
            enriched["fallback_urls"] = urls[1:]
        return enriched

    def _download_single_python(
        self,
        task_id: str,
        item: dict[str, Any],
        cancel_ev: threading.Event,
        on_bytes: Callable[[int], None] | None = None,
    ) -> bool:
        if cancel_ev.is_set():
            return False
        dest = Path(item["dest"])
        expected_sha1 = (item.get("sha1") or "").strip().lower()
        expected_size = int(item.get("size") or 0)

        if (expected_sha1 or expected_size > 0) and _download_matches(item):
            if on_bytes:
                on_bytes(dest.stat().st_size)
            return True

        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        urls = build_mirror_urls(item["url"], extra_fallbacks=item.get("fallback_urls"))

        # Pass 1: Direct Python streaming across all candidate mirrors (no nested wrapper)
        for target_url in urls:
            if cancel_ev.is_set():
                part.unlink(missing_ok=True)
                return False
            resp = None
            try:
                resp = _ORIG_SESSION_REQUEST(self._session, "GET", target_url, stream=True, timeout=(7, 30))
                self._register_response(task_id, resp)
                if resp.status_code != 200:
                    if resp.status_code >= 500:
                        _mark_host_unhealthy(target_url)
                    continue
                hasher = hashlib.sha1() if expected_sha1 else None
                written = 0
                with part.open("wb") as fh:
                    for chunk in resp.iter_content(chunk_size=524288):
                        if cancel_ev.is_set():
                            break
                        if chunk:
                            fh.write(chunk)
                            written += len(chunk)
                            if hasher is not None:
                                hasher.update(chunk)
                            if on_bytes:
                                on_bytes(len(chunk))
                if cancel_ev.is_set():
                    part.unlink(missing_ok=True)
                    return False
                if written == 0 or (expected_size > 0 and written != expected_size):
                    part.unlink(missing_ok=True)
                    continue
                if hasher is not None and hasher.hexdigest().lower() != expected_sha1:
                    part.unlink(missing_ok=True)
                    continue
                os.replace(part, dest)
                _mark_host_healthy(target_url)
                return True
            except Exception:
                part.unlink(missing_ok=True)
                if cancel_ev.is_set():
                    return False
                _mark_host_unhealthy(target_url)
            finally:
                if resp is not None:
                    self._unregister_response(task_id, resp)
                    try:
                        resp.close()
                    except Exception:
                        pass

        # Pass 2: System libcurl (with DoH fallback) across all candidate mirrors
        for target_url in urls:
            if cancel_ev.is_set():
                part.unlink(missing_ok=True)
                return False
            ok_curl = _curl_download_file(target_url, part, timeout_sec=45, force_ipv4=True)
            if not ok_curl:
                ip = _doh_resolve_ipv4(urlparse(target_url).hostname or "")
                if ip:
                    ok_curl = _curl_download_file(target_url, part, timeout_sec=45, force_ipv4=True, resolve_ip=ip)
            if not ok_curl:
                ok_curl = _curl_download_file(target_url, part, timeout_sec=45, force_ipv4=False)
            if ok_curl:
                if (expected_size > 0 and part.stat().st_size != expected_size) or (expected_sha1 and _sha1_file(part).lower() != expected_sha1):
                    part.unlink(missing_ok=True)
                    continue
                size_now = part.stat().st_size
                os.replace(part, dest)
                _mark_host_healthy(target_url)
                if on_bytes:
                    on_bytes(size_now)
                return True
            part.unlink(missing_ok=True)

        return False

    def download_batch_parallel(
        self,
        task_id: str,
        items: list[dict[str, Any]],
        workers: int | None = None,
        stage_prefix: str = "Downloading",
        on_progress: Callable[[str, int, int], None] | None = None,
    ) -> dict[str, Any]:
        # Concurrent tasks must never share the same .part file or target.
        destinations = {os.path.normcase(os.path.abspath(str(item["dest"]))) for item in items}
        cancel = self.get_cancel_event(task_id)
        with self._destinations_condition:
            while destinations & self._reserved_destinations:
                if cancel.is_set():
                    raise DownloadCancelledError("Download cancelled while waiting for a file.")
                self._destinations_condition.wait(timeout=0.1)
            if cancel.is_set():
                raise DownloadCancelledError("Download cancelled by user.")
            self._reserved_destinations.update(destinations)
        try:
            return self._download_batch_parallel_reserved(task_id, items, workers, stage_prefix, on_progress)
        finally:
            with self._destinations_condition:
                self._reserved_destinations.difference_update(destinations)
                self._destinations_condition.notify_all()

    def _download_batch_parallel_reserved(
        self,
        task_id: str,
        items: list[dict[str, Any]],
        workers: int | None = None,
        stage_prefix: str = "Downloading",
        on_progress: Callable[[str, int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Download a list of {url, dest, sha1?, size?, fallback_urls?} with 12x parallel multi-mirror failover + recovery."""
        w = max(2, min(16, int(workers or self._default_workers)))
        enriched_items = []
        destinations: dict[str, dict[str, Any]] = {}
        for item in items:
            item = self._enrich_item_mirrors(item)
            dest = os.path.normcase(os.path.abspath(str(item["dest"])))
            prior = destinations.get(dest)
            if prior is not None:
                same_size = int(prior.get("size") or 0) == int(item.get("size") or 0)
                same_hash = bool(item.get("sha1")) and item.get("sha1") == prior.get("sha1")
                if not (same_size and (same_hash or item.get("url") == prior.get("url"))):
                    raise ValueError(f"Conflicting downloads target the same file: {item['dest']}")
                continue
            destinations[dest] = item
            enriched_items.append(item)
        total_files = len(enriched_items)
        total_bytes = sum(int(it.get("size") or 0) for it in enriched_items)
        cancel_ev = self.get_cancel_event(task_id)

        self.update_task(
            task_id,
            force=True,
            total_files=total_files,
            total_bytes=total_bytes,
            workers=w,
            stage=f"{stage_prefix} (0/{total_files}) · {w}x",
        )
        if total_files == 0:
            return {"completed": 0, "failed": 0, "total": 0, "bytes": 0}

        # 1) Try native Rust astren-core first when built
        def _on_rust_prog(ev: dict[str, Any]) -> None:
            comp = int(ev.get("completed") or 0)
            b = int(ev.get("bytes") or 0)
            spd = int(ev.get("speed_bps") or 0)
            pct = int((comp / max(1, total_files)) * 100)
            eta = int((total_bytes - b) / spd) if (total_bytes > b and spd > 0) else None
            stage = f"{stage_prefix} ({comp}/{total_files}) · {spd / 1048576:.1f} MB/s [Rust {w}x]"
            self.update_task(
                task_id,
                completed_files=comp,
                downloaded_bytes=b,
                speed_bps=spd,
                progress=pct,
                eta_sec=eta,
                stage=stage,
                engine="rust",
            )
            if on_progress:
                on_progress(stage, comp, total_files)

        def _set_proc(p: subprocess.Popen[str] | None) -> None:
            with self._lock:
                self._active_procs[task_id] = p

        rust_res = rust_download_batch(
            enriched_items,
            workers=w,
            cancel_event=cancel_ev,
            on_progress=_on_rust_prog,
            on_proc=_set_proc,
        )
        rust_verified = 0
        if rust_res is not None:
            if rust_res.get("type") == "cancelled" or cancel_ev.is_set():
                raise DownloadCancelledError("Download cancelled by user.")
            # A file's existence alone does not prove the native transfer succeeded.
            # With partial native failure and no checksum/size, a pre-existing
            # file cannot be distinguished from a failed transfer.
            native_failed = int(rust_res.get("failed") or 0) > 0
            pending = [it for it in enriched_items if not _download_matches(it) or
                       (native_failed and not it.get("sha1") and not it.get("size"))]
            rust_verified = len(enriched_items) - len(pending)
            if not pending:
                return {
                    "completed": rust_verified, "failed": 0, "total": total_files,
                    "bytes": int(rust_res.get("bytes") or 0), "engine": "rust",
                }
            enriched_items = pending

        # 2) Python Multi-Mirror + DoH + libcurl Turbo Engine
        completed = rust_verified
        failed = 0
        downloaded_bytes = 0
        lock = threading.Lock()
        started = time.monotonic()

        def _add_bytes(n: int) -> None:
            nonlocal downloaded_bytes
            with lock:
                downloaded_bytes += n

        def _worker(it: dict[str, Any]) -> bool:
            return self._download_single_python(task_id, it, cancel_ev, on_bytes=_add_bytes)

        with ThreadPoolExecutor(max_workers=min(w, len(enriched_items))) as pool:
            futs = [pool.submit(_worker, it) for it in enriched_items]
            for fut in as_completed(futs):
                if cancel_ev.is_set():
                    for pending in futs:
                        pending.cancel()
                    raise DownloadCancelledError("Download cancelled by user.")
                ok = False
                try:
                    ok = bool(fut.result())
                except Exception:
                    ok = False
                with lock:
                    if ok:
                        completed += 1
                    else:
                        failed += 1
                    cur_done = completed + failed
                    cur_bytes = downloaded_bytes
                elapsed = max(0.05, time.monotonic() - started)
                spd = int(cur_bytes / elapsed)
                pct = int((cur_done / max(1, total_files)) * 100)
                eta = int((total_bytes - cur_bytes) / spd) if (total_bytes > cur_bytes and spd > 0) else None
                stage = f"{stage_prefix} ({cur_done}/{total_files}) · {spd / 1048576:.1f} MB/s [{w}x]"
                self.update_task(
                    task_id,
                    completed_files=cur_done,
                    downloaded_bytes=cur_bytes,
                    speed_bps=spd,
                    progress=pct,
                    eta_sec=eta,
                    stage=stage,
                    engine="python_turbo",
                )
                if on_progress:
                    on_progress(stage, cur_done, total_files)

        if cancel_ev.is_set():
            raise DownloadCancelledError("Download cancelled by user.")
        return {
            "completed": completed,
            "failed": failed,
            "total": total_files,
            "bytes": downloaded_bytes,
            "engine": "python_turbo",
        }
