"""Smart Crash Doctor & Parallel TCP Server Latency Pinger for Astren Client v2."""

from __future__ import annotations

import json
import struct

import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .rust_bridge import rust_analyze_crash


# Dynamic FPS >= 3.11.11 renamed the enum constant PowerState.HIDDEN to
# PowerState.INVISIBLE, so a config/dynamic_fps.json written by an older Obsidian
# Client aborts Minecraft at startup with:
#   No enum constant dynamic_fps.impl.PowerState.HIDDEN   (exit code 4294967295)
# Diagnosed first: the file is ours, the fix is deterministic, and the generic
# Rust/heuristic rules would otherwise file it as an unknown mod crash.
DYNAMICFPS_STATE_RULE: tuple[str, str, str, str, str] = (
    r"No enum constant dynamic_fps\.impl\.PowerState\.HIDDEN|dynamic_fps\.impl\.PowerState\.HIDDEN",
    "Stale Dynamic FPS Config (PowerState.HIDDEN)",
    "Dynamic FPS 3.11.11 renamed PowerState.HIDDEN to PowerState.INVISIBLE, so Minecraft exits immediately (exit code 4294967295). Astren Client migrates config/dynamic_fps.json automatically before every launch - run the repair now, then press Launch again.",
    "heal_dynamic_fps",
    "Repair Dynamic FPS Config Now",
)


CRASH_RULES: list[tuple[str, str, str, str, str]] = [
    DYNAMICFPS_STATE_RULE,
    (
        r"VK_ERROR_INITIALIZATION_FAILED|Failed to enumerate surface present modes|VulkanGpuSurface|VK_KHR_wayland_surface",
        "Vulkan Wayland Surface Error (NVIDIA Legacy Driver)",
        "NVIDIA 470.xx / legacy drivers fail to enumerate Vulkan present modes under Wayland. Switch Linux Display Backend to X11 (XWayland) to fix immediately.",
        "fix_vulkan_x11",
        "Apply X11 / XWayland Fix Now",
    ),
    (
        r"OutOfMemoryError|Java heap space|GC overhead limit exceeded",
        "Out of Memory (RAM Exhausted)",
        "Minecraft ran out of allocated heap memory. Increase RAM in Java Engine or click Auto-Tune Optimal RAM.",
        "auto_ram",
        "Auto-Tune Optimal RAM",
    ),
    (
        r"UnsupportedClassVersionError|class file version (\d+)\.0",
        "Java Version Mismatch",
        "This Minecraft version or mod requires a newer Java runtime (usually Java 21 for MC 1.20.5+ or Java 17 for MC 1.20–1.20.4). Switch Java Mode to Auto.",
        "java_auto",
        "Switch Java to Auto",
    ),
    (
        r"GLFW error|OpenGL|Pixel format not accelerated|GLXBadFBConfig|Failed to create window",
        "Graphics / OpenGL Driver Error",
        "GPU driver or OpenGL context failed. On Linux, try toggling Discrete GPU Offload in Boost & Mods or updating Mesa/NVIDIA drivers.",
        "open_boost",
        "Open Boost & GPU Settings",
    ),
    (
        r"Incompatible mods found|ModResolutionException|Missing or unsupported mandatory dependencies",
        "Mod Dependency / Version Conflict",
        "One or more .jar mods in this profile are incompatible with your Minecraft version or missing a library mod. Toggle suspect mods off in Boost & Mods.",
        "open_boost",
        "Open Installed Mods Manager",
    ),
    (
        r"Duplicate mod|Mod ID .* is already registered|found duplicate mods",
        "Duplicate Mod JAR Detected",
        "Two versions of the same mod are installed in your mods/ folder. Clean duplicate mod JARs to fix this immediately.",
        "clean_dupes",
        "Clean Duplicate Mods",
    ),
    (
        r"me\.jellysquid\.mods\.sodium|net\.caffeinemc\.mods\.sodium|net\.raphimc\.immediatelyfast",
        "Renderer Mod (Sodium / ImmediatelyFast) Crash",
        "A Sodium or ImmediatelyFast config option (such as persistent mapping or experimental batching) conflicted with your GPU driver. Auto-heal mod configs to apply safe driver settings.",
        "heal_mod_configs",
        "Auto-Heal Mod Configs",
    ),
    (
        r"MixinApplyError|MixinTransformerError",
        "Mod Mixin Conflict",
        "Two mods tried to patch the same Minecraft class. Disable the conflicting mod in Installed Mods Manager.",
        "open_boost",
        "Open Installed Mods Manager",
    ),
    (
        r"Unrecognized VM option|Could not create the Java Virtual Machine",
        "Invalid JVM Argument",
        "A custom JVM flag is unsupported by the selected Java version. Switch JVM Preset to 'Astren Ultra FPS'.",
        "reset_jvm",
        "Reset JVM to Astren Ultra",
    ),
    (
        r"Invalid session|Session ID is invalid|Failed to verify username|Authentication servers are down",
        "Expired or Invalid Minecraft Session",
        "Your Microsoft authentication token expired or was rejected by the server. Open Accounts and refresh your Microsoft session (or switch to an offline account for cracked servers).",
        "open_accounts",
        "Open Accounts & Refresh",
    ),
    (
        r"NoClassDefFoundError|ClassNotFoundException|Could not find required mod",
        "Missing Required Library Mod",
        "A mod is missing a required dependency (such as Fabric API, Cloth Config, or Architectury). Check your installed mods in Boost & Mods.",
        "open_boost",
        "Open Installed Mods Manager",
    ),
    (
        r"UnsatisfiedLinkError|Failed to locate library|LWJGL.*native",
        "Corrupted or Missing Native Library (LWJGL)",
        "A required native graphics or audio library failed to load. Re-launch or repair the version from the Versions tab to re-extract natives cleanly.",
        "open_console",
        "Inspect Live Console",
    ),
    (
        r"EXCEPTION_ACCESS_VIOLATION|SIGSEGV|A fatal error has been detected by the Java Runtime Environment",
        "Native JVM / GPU Driver Crash",
        "Minecraft crashed inside native GPU driver or shader code. Update graphics drivers, test without shaders, or toggle Discrete GPU / X11 backend in Boost & Mods.",
        "open_boost",
        "Open Boost & GPU Settings",
    ),
]


_CULPRIT_PATTERNS = (
    re.compile(r"Suspected Mods?:\s*([A-Za-z0-9_\-\. ]+?)\s*(?:\(|\)|,|$)", re.I),
    re.compile(r"from mod\s+([a-z][a-z0-9_\-]{1,40})", re.I),
    re.compile(r"Mixin config\s+([a-z0-9_\-]+)\.mixins\.json", re.I),
    re.compile(r"Mod\s+'([^']+)'\s+\(([a-z0-9_\-]+)\)\s+requires", re.I),
)


def extract_culprit_mod(lines: list[str]) -> str:
    """Extract the most likely offending mod name/ID from Minecraft/Fabric/Forge crash logs."""
    tail = "\n".join(lines[-200:])
    for pat in _CULPRIT_PATTERNS:
        m = pat.search(tail)
        if m:
            val = (m.group(m.lastindex or 1) or "").strip()
            if val and val.lower() not in ("minecraft", "fabricloader", "java", "none", "unknown"):
                return val
    return ""


def _rule_diagnosis(
    rule: tuple[str, str, str, str, str],
    tail: str,
    exit_code: int,
    culprit: str,
) -> dict[str, Any] | None:
    """Match one CRASH_RULES entry against the log tail and build its diagnosis."""
    pattern, title, advice, action_id, action_label = rule
    if not re.search(pattern, tail, re.IGNORECASE):
        return None
    if culprit:
        advice = f"{advice} (Suspected mod: {culprit})"
    return {
        "exit_code": exit_code,
        "title": title,
        "advice": advice,
        "action_id": action_id,
        "action_label": action_label,
        "culprit_mod": culprit,
    }


def analyze_crash_log(lines: list[str], exit_code: int) -> dict[str, Any] | None:
    """Inspect recent Minecraft stdout/stderr lines and return an actionable diagnosis + culprit mod."""
    if exit_code == 0:
        return None
    culprit = extract_culprit_mod(lines)
    tail = "\n".join(lines[-160:])
    # Our own config writer is the source of this crash, so diagnose (and heal) it
    # before the generic Rust/heuristic rules can file it as an unknown mod crash.
    fast = _rule_diagnosis(DYNAMICFPS_STATE_RULE, tail, exit_code, culprit)
    if fast is not None:
        return fast
    rust_diag = rust_analyze_crash(lines, exit_code)
    if rust_diag is not None:
        if culprit and not rust_diag.get("culprit_mod"):
            rust_diag["culprit_mod"] = culprit
        return rust_diag
    for rule in CRASH_RULES:
        diag = _rule_diagnosis(rule, tail, exit_code, culprit)
        if diag is not None:
            return diag
    return {
        "exit_code": exit_code,
        "title": f"Minecraft Exited Unexpectedly (Code {exit_code})",
        "advice": (
            f"Suspected mod: {culprit}. Inspect Live Console or disable it in Boost & Mods."
            if culprit
            else "Check the Live Console tab for the full stack trace, or try running ULTRA-PERF in the top bar."
        ),
        "action_id": "open_console",
        "action_label": "Inspect Live Console",
        "culprit_mod": culprit,
    }


def _pack_varint(val: int) -> bytes:
    out = bytearray()
    while True:
        byte = val & 0x7F
        val >>= 7
        if val:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out)


def _read_varint(sock: socket.socket) -> int:
    num_read = 0
    result = 0
    while True:
        chunk = sock.recv(1)
        if not chunk:
            raise OSError("EOF")
        byte = chunk[0]
        result |= (byte & 0x7F) << (7 * num_read)
        num_read += 1
        if num_read > 5:
            raise OSError("VarInt too big")
        if not (byte & 0x80):
            return result


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        part = sock.recv(min(4096, n - len(buf)))
        if not part:
            break
        buf.extend(part)
    return bytes(buf)


_SAFE_PNG_FAVICON_RE = re.compile(r"^data:image/png;base64,[A-Za-z0-9+/=\r\n]+$")


def _parse_server_host_port(raw: str) -> tuple[str, int] | None:
    """Safely parse host[:port] including bracketed IPv6, rejecting invalid ports."""
    s = (raw or "").strip()
    if not s:
        return None
    if s.startswith("["):
        end = s.find("]")
        if end == -1:
            return None
        host = s[1:end].strip()
        rest = s[end + 1 :].strip()
        if not rest:
            port = 25565
        elif rest.startswith(":"):
            try:
                port = int(rest[1:])
            except ValueError:
                return None
        else:
            return None
    elif s.count(":") == 1:
        host, port_s = s.rsplit(":", 1)
        host = host.strip()
        try:
            port = int(port_s)
        except ValueError:
            return None
    elif ":" in s:
        # Bare IPv6 address without port
        host, port = s, 25565
    else:
        host, port = s, 25565
    if not host or not (1 <= port <= 65535):
        return None
    return host, port


def ping_server_tcp(address: str, timeout: float = 2.0) -> dict[str, Any]:
    """Measure latency + Minecraft SLP status (players & favicon) with safe TCP fallback."""
    raw = (address or "").strip()
    parsed = _parse_server_host_port(raw)
    if not parsed:
        return {"address": raw, "online": False, "latency_ms": None}
    host, port = parsed

    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            ms = max(1, int((time.perf_counter() - t0) * 1000))
            info: dict[str, Any] = {
                "address": raw,
                "online": True,
                "latency_ms": ms,
                "players_online": None,
                "players_max": None,
                "favicon": "",
            }
            # Attempt lightweight Minecraft SLP 1.7+ Status Request
            try:
                sock.settimeout(min(1.6, timeout))
                host_bytes = host.encode("utf-8")
                handshake = (
                    b"\x00"
                    + _pack_varint(767)
                    + _pack_varint(len(host_bytes))
                    + host_bytes
                    + struct.pack(">H", port)
                    + b"\x01"
                )
                sock.sendall(_pack_varint(len(handshake)) + handshake)
                sock.sendall(b"\x01\x00")
                _read_varint(sock)  # packet length (consumed from the stream)
                pkt_id = _read_varint(sock)
                if pkt_id == 0:
                    json_len = _read_varint(sock)
                    if 2 <= json_len <= 262144:
                        payload = _recv_exact(sock, json_len)
                        data = json.loads(payload.decode("utf-8", errors="replace"))
                        players = data.get("players") or {}
                        if isinstance(players.get("online"), int):
                            info["players_online"] = players["online"]
                        if isinstance(players.get("max"), int):
                            info["players_max"] = players["max"]
                        fav = data.get("favicon")
                        if isinstance(fav, str) and len(fav) <= 65536 and _SAFE_PNG_FAVICON_RE.match(fav):
                            info["favicon"] = fav.replace("\r", "").replace("\n", "")
                    # Measure actual Minecraft SLP Ping/Pong RTT (packet 0x01 + 8-byte payload)
                    try:
                        ping_payload = struct.pack(">q", int(time.time() * 1000))
                        ping_pkt = b"\x01" + ping_payload
                        t_ping = time.perf_counter()
                        sock.sendall(_pack_varint(len(ping_pkt)) + ping_pkt)
                        _read_varint(sock)  # pong packet length
                        pong_id = _read_varint(sock)
                        if pong_id == 1:
                            _recv_exact(sock, 8)
                            info["latency_ms"] = max(1, int((time.perf_counter() - t_ping) * 1000))
                    except Exception:
                        pass
            except Exception:
                pass
            return info
    except OSError:
        return {"address": raw, "online": False, "latency_ms": None}


def ping_servers_batch(addresses: list[str], timeout: float = 2.0) -> dict[str, dict[str, Any]]:
    """Ping multiple Minecraft servers concurrently without blocking."""
    unique = [a for a in dict.fromkeys(addresses) if a]
    if not unique:
        return {}
    results: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(8, len(unique))) as pool:
        futs = {pool.submit(ping_server_tcp, addr, timeout): addr for addr in unique}
        for fut, addr in futs.items():
            try:
                results[addr] = fut.result()
            except Exception:
                results[addr] = {"address": addr, "online": False, "latency_ms": None}
    return results
