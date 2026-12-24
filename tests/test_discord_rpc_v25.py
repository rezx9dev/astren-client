"""Tests for upgraded Discord Rich Presence (IPC framing, Activity fields, coalescing worker, dedup)."""

from __future__ import annotations

import json
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from launcher.discord_rpc import (
    DiscordRPCManager,
    _IPC_OP_CLOSE,
    _IPC_OP_FRAME,
    _IPC_OP_HANDSHAKE,
    _encode_ipc_frame,
    build_activity_payload,
)


def _recv_frame(conn: socket.socket) -> tuple[int, dict]:
    hdr = b""
    while len(hdr) < 8:
        chunk = conn.recv(8 - len(hdr))
        if not chunk:
            raise EOFError("closed")
        hdr += chunk
    op, length = struct.unpack("<II", hdr)
    body = b""
    while len(body) < length:
        chunk = conn.recv(length - len(body))
        if not chunk:
            raise EOFError("closed")
        body += chunk
    return op, json.loads(body.decode("utf-8"))


class TestDiscordRPCv25(unittest.TestCase):
    def test_activity_payload_has_playing_type_instance_and_phases(self) -> None:
        playing = build_activity_payload(
            phase="playing",
            mc_version="26.4",
            loader="fabric",
            server="play.example.net",
            mod_count=18,
            profile_name="PvP 26.4",
            start_ts=1700000000,
        )
        self.assertEqual(playing["type"], 0)
        self.assertTrue(playing["instance"])
        self.assertIn("26.4", playing["details"])
        self.assertIn("18 mods", playing["details"])
        self.assertEqual(playing["state"], "Multiplayer: play.example.net")
        self.assertEqual(playing["timestamps"]["start"], 1700000000)
        for btn in playing["buttons"]:
            self.assertLessEqual(len(btn["label"]), 32)

        launcher = build_activity_payload(
            phase="launcher",
            mc_version="26.4",
            loader="fabric",
            profile_name="Main",
            mod_count=12,
        )
        self.assertEqual(launcher["type"], 0)
        self.assertFalse(launcher["instance"])
        self.assertIn("Main", launcher["state"])

        modding = build_activity_payload(
            phase="modding",
            mc_version="1.21.4",
            loader="fabric",
            profile_name="BedWars",
            mod_count=9,
        )
        self.assertEqual(modding["type"], 0)
        self.assertIn("BedWars", modding["details"])

    @unittest.skipIf(os.name == "nt", "Unix domain socket IPC test")
    def test_unix_ipc_handshake_dedup_and_clear_activity(self) -> None:
        received: list[tuple[int, dict]] = []
        with tempfile.TemporaryDirectory() as td:
            sock_path = os.path.join(td, "discord-ipc-0")
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(sock_path)
            srv.listen(1)

            def _serve() -> None:
                try:
                    conn, _ = srv.accept()
                    conn.settimeout(2.0)
                    op, msg = _recv_frame(conn)
                    received.append((op, msg))
                    conn.sendall(_encode_ipc_frame(_IPC_OP_FRAME, {"evt": "READY", "data": {}}))
                    while True:
                        try:
                            op, msg = _recv_frame(conn)
                            received.append((op, msg))
                            conn.sendall(_encode_ipc_frame(_IPC_OP_FRAME, {"cmd": "SET_ACTIVITY", "evt": None}))
                        except (EOFError, OSError):
                            break
                    conn.close()
                finally:
                    srv.close()

            t = threading.Thread(target=_serve, daemon=True)
            t.start()

            mgr = DiscordRPCManager(client_id="999999999999999999", app_version="1.0.0")
            try:
                with mock.patch("launcher.discord_rpc._find_ipc_candidates", return_value=[sock_path]):
                    r1 = mgr.update_presence(phase="playing", mc_version="26.4", loader="fabric", mod_count=5)
                    self.assertTrue(r1["connected"])
                    self.assertFalse(r1.get("deduplicated", False))

                    # Identical state must be deduplicated without sending another IPC frame
                    r2 = mgr.update_presence(phase="playing", mc_version="26.4", loader="fabric", mod_count=5)
                    self.assertTrue(r2["connected"])
                    self.assertTrue(r2.get("deduplicated", False))

                    # Disabling must clear activity cleanly
                    mgr.configure(enabled=False, show_server=True)
            finally:
                mgr.close()
                t.join(timeout=2.0)

        self.assertGreaterEqual(len(received), 3)
        self.assertEqual(received[0][0], _IPC_OP_HANDSHAKE)
        self.assertEqual(received[1][0], _IPC_OP_FRAME)
        self.assertEqual(received[1][1]["cmd"], "SET_ACTIVITY")
        self.assertEqual(received[1][1]["args"]["activity"]["type"], 0)
        # Third frame must be the clear activity frame (activity=None), proving r2 was deduplicated
        self.assertEqual(received[2][1]["cmd"], "SET_ACTIVITY")
        self.assertIsNone(received[2][1]["args"]["activity"])

    @unittest.skipIf(os.name == "nt", "Unix domain socket IPC test")
    def test_unix_ipc_handshake_rejection_marks_disconnected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sock_path = os.path.join(td, "discord-ipc-0")
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(sock_path)
            srv.listen(1)

            def _serve() -> None:
                try:
                    conn, _ = srv.accept()
                    _recv_frame(conn)
                    conn.sendall(_encode_ipc_frame(_IPC_OP_CLOSE, {"code": 4000, "message": "Invalid Client ID"}))
                    conn.close()
                finally:
                    srv.close()

            t = threading.Thread(target=_serve, daemon=True)
            t.start()

            mgr = DiscordRPCManager(client_id="bad_id", app_version="1.0.0")
            try:
                with mock.patch("launcher.discord_rpc._find_ipc_candidates", return_value=[sock_path]):
                    res = mgr.update_presence(phase="launcher")
                    self.assertFalse(res["connected"])
                    self.assertIn("Invalid Client ID", mgr.get_status()["last_error"])
            finally:
                mgr.close()
                t.join(timeout=2.0)

    def test_update_async_coalesces_burst_on_single_worker(self) -> None:
        mgr = DiscordRPCManager(app_version="1.0.0")
        mgr.configure(enabled=False)
        calls: list[dict] = []
        orig = mgr.update_presence

        def _spy(**kwargs):
            calls.append(kwargs)
            return orig(**kwargs)

        try:
            with mock.patch.object(mgr, "update_presence", side_effect=_spy):
                for i in range(40):
                    mgr.update_async(phase="downloading", download_label=f"Asset {i}")
                time.sleep(0.15)
            # Burst of 40 rapid calls must coalesce to far fewer than 40 executions and use 1 worker
            self.assertLess(len(calls), 40)
            self.assertIsNotNone(mgr._worker_thread)
        finally:
            mgr.close()

    def test_app_wires_rpc_heartbeat_and_deque_log_history(self) -> None:
        app_txt = (Path(__file__).resolve().parent.parent / "app.py").read_text(encoding="utf-8")
        self.assertIn("self._rpc.start_heartbeat(", app_txt)
        self.assertIn("atexit.register(self._rpc.close)", app_txt)
        self.assertIn("deque(maxlen=500)", app_txt)


if __name__ == "__main__":
    unittest.main()
