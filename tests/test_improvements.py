"""Regression tests for security, durability, FPS optimization, and Crash Doctor fixes."""
import os
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

from launcher import crash_doctor, engine
from launcher.config import ConfigStore
from launcher.game_installer import _extract_natives


class LauncherImprovementsTests(unittest.TestCase):
    def test_safe_extract_zip_blocks_traversal_and_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_zip = root / "evil.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escaped.txt", "pwned")
            with self.assertRaises(ValueError):
                engine._safe_extract_zip(bad_zip, root / "out")
            self.assertFalse((root / "escaped.txt").exists())

            sym_zip = root / "sym.zip"
            with zipfile.ZipFile(sym_zip, "w") as zf:
                zi = zipfile.ZipInfo("link.txt")
                zi.create_system = 3
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(zi, "/etc/passwd")
            with self.assertRaises(ValueError):
                engine._safe_extract_zip(sym_zip, root / "out2")

    def test_config_posix_permissions_are_owner_only(self):
        if os.name == "nt":
            self.skipTest("POSIX permissions test")
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            store = ConfigStore(cfg_path)
            store.set("language", "ar")
            mode = stat.S_IMODE(cfg_path.stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_jvm_args_deduplicated_and_quoted_custom_args_preserved(self):
        for preset in ("zgc", "extreme_fps", "obsidian_ultra"):
            args = engine.build_optimized_jvm_args(preset, 21, 1024, 4096)
            self.assertEqual(len(args), len(set(args)), f"Duplicate JVM flags in {preset}: {args}")
        custom = engine.build_optimized_jvm_args("custom", 21, 1024, 4096, '-Dtest.dir="C:/My Games/MC" -XX:+UseG1GC')
        self.assertIn("-Dtest.dir=C:/My Games/MC", custom)
        self.assertIn("-XX:+UseG1GC", custom)

    def test_options_txt_preserves_original_backup_across_multiple_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp)
            opts = game_dir / "options.txt"
            opts.write_text("enableVsync:true\nmaxFps:60\nkey_key.jump:key.keyboard.space\n", encoding="utf-8")
            engine.apply_safe_game_optimizations(game_dir, extreme=False, force_update=True)
            engine.ensure_high_fps_options(game_dir, low_end=True)
            orig = game_dir / "options.txt.orig.bak"
            self.assertTrue(orig.is_file())
            self.assertIn("enableVsync:true", orig.read_text(encoding="utf-8"))
            self.assertIn("key_key.jump:key.keyboard.space", opts.read_text(encoding="utf-8"))

    def test_tune_performance_mod_configs_creates_orig_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp)
            cfg_dir = game_dir / "config"
            cfg_dir.mkdir(parents=True)
            sodium = cfg_dir / "sodium-options.json"
            sodium.write_text('{"custom": true}', encoding="utf-8")
            engine.tune_performance_mod_configs(game_dir, overwrite=True)
            orig = cfg_dir / "sodium-options.json.orig.bak"
            self.assertTrue(orig.is_file())
            self.assertEqual(orig.read_text(encoding="utf-8"), '{"custom": true}')

    def test_crash_doctor_new_rules_and_address_parsing(self):
        d1 = crash_doctor.analyze_crash_log(["Failed to login: Invalid session (Try restarting your game)"], 1)
        self.assertEqual(d1["action_id"], "open_accounts")
        d2 = crash_doctor.analyze_crash_log(["java.lang.NoClassDefFoundError: net/fabricmc/fabric/api/ClientModInitializer"], 1)
        self.assertEqual(d2["action_id"], "open_boost")
        d3 = crash_doctor.analyze_crash_log(["# EXCEPTION_ACCESS_VIOLATION (0xc0000005) at pc=0x0"], 1)
        self.assertEqual(d3["action_id"], "open_boost")

        self.assertEqual(crash_doctor._parse_server_host_port("[::1]:25565"), ("::1", 25565))
        self.assertIsNone(crash_doctor._parse_server_host_port("example.com:99999"))
        self.assertIsNone(crash_doctor._parse_server_host_port("example.com:0"))
        self.assertIsNone(crash_doctor._SAFE_PNG_FAVICON_RE.match("data:image/svg+xml,<svg onload=alert(1)>"))
        self.assertIsNotNone(crash_doctor._SAFE_PNG_FAVICON_RE.match("data:image/png;base64,iVBORw0KGgo="))

    def test_extract_natives_skips_symlinks_and_repairs_empty_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jar = root / "natives.jar"
            with zipfile.ZipFile(jar, "w") as zf:
                zf.writestr("libglfw.so", b"ELF_OK")
                zi = zipfile.ZipInfo("evil.so")
                zi.create_system = 3
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(zi, "/etc/passwd")
            nat_dir = root / "natives"
            nat_dir.mkdir()
            (nat_dir / "libglfw.so").write_bytes(b"")  # corrupted 0-byte native
            _extract_natives([(jar, [])], nat_dir)
            self.assertEqual((nat_dir / "libglfw.so").read_bytes(), b"ELF_OK")
            self.assertFalse((nat_dir / "evil.so").exists())
