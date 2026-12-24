"""Tests for launcher runtime performance, resource-leak fixes, and UI/backend consistency."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import app as app_mod
from launcher import download_manager as dm
from launcher import engine, platform_utils


class LauncherPerformanceFixesTests(unittest.TestCase):
    def test_optimize_launcher_cache_returns_both_removed_and_removed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            (cache_dir / "temp_pack.zip").write_bytes(b"x" * 1024)
            (cache_dir / "mojang_manifest_v2.json").write_text("{}", encoding="utf-8")
            eng = engine.LauncherEngine.__new__(engine.LauncherEngine)
            eng._log = lambda *a, **k: None
            with patch.object(engine, "CACHE_DIR", cache_dir):
                res = eng.optimize_launcher_cache()
            self.assertEqual(res["removed"], 1)
            self.assertEqual(res["removed_files"], 1)
            self.assertTrue((cache_dir / "mojang_manifest_v2.json").exists())

    def test_ping_saved_servers_delegates_to_rust_first(self):
        eng = engine.LauncherEngine.__new__(engine.LauncherEngine)
        eng._config = MagicMock()
        eng._config.get.return_value = [{"address": "blocksmc.com"}]
        fake = {"blocksmc.com": {"online": True, "latency_ms": 22}}
        with patch.object(engine, "rust_ping_servers", return_value=fake) as mock_rp:
            res = eng.ping_saved_servers()
            mock_rp.assert_called_once()
            self.assertEqual(res["blocksmc.com"]["latency_ms"], 22)

    def test_download_manager_sha1_uses_rust_when_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "file.bin"
            p.write_bytes(b"hello")
            with patch.object(dm, "rust_hash_file", return_value={"sha1": "aaf4c61ddcc5e8a2dabede0f3b482cd9aea9434d", "size": 5}) as mock_rh:
                digest = dm._sha1_file(p)
                mock_rh.assert_called_once()
                self.assertEqual(digest, "aaf4c61ddcc5e8a2dabede0f3b482cd9aea9434d")

    def test_platform_info_cached_returns_independent_copy(self):
        a = platform_utils.detect_platform_info()
        a["label"] = "MUTATED"
        b = platform_utils.detect_platform_info()
        self.assertNotEqual(b["label"], "MUTATED")

    def test_get_system_stats_reads_proc_meminfo_without_psutil(self):
        if os.name == "nt" or not Path("/proc/meminfo").is_file():
            self.skipTest("Linux /proc/meminfo required")
        bridge = app_mod.LauncherBridge.__new__(app_mod.LauncherBridge)
        with patch.object(app_mod, "psutil", None):
            stats = bridge.get_system_stats()
            self.assertGreater(stats["total_ram_mb"], 0)
            self.assertGreaterEqual(stats["ram_used_percent"], 0.0)
            self.assertLessEqual(stats["ram_used_percent"], 100.0)

    def test_ui_has_double_launch_guard(self):
        js = (Path(__file__).resolve().parent.parent / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("if (!api() || state.launching || state.gameRunning) return;", js)
