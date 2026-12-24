"""Tests for expanded native Rust astren-core capabilities and seamless Python fallbacks."""
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from launcher import crash_doctor, engine, game_installer, rust_bridge


class RustExpansionTests(unittest.TestCase):
    def test_status_lists_all_14_rust_capabilities(self):
        status = rust_bridge.get_rust_core_status()
        caps = set(status.get("capabilities") or [])
        expected = {
            "download-batch",
            "ping-servers",
            "scan-mods",
            "verify-files",
            "fetch-url",
            "hash-file",
            "hash-batch",
            "scan-packs",
            "scan-worlds",
            "archive-dir",
            "safe-extract-zip",
            "extract-natives",
            "dir-stats",
            "analyze-crash",
        }
        self.assertTrue(expected.issubset(caps), f"Missing capabilities: {expected - caps}")

    def test_rust_hash_batch_and_dir_stats_wrappers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "mod.jar"
            f1.write_bytes(b"abc")
            fake_bin = root / "astren-core"
            fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

            fake_hash_out = json.dumps([{"path": str(f1), "sha1": "a999", "sha256": "ba78", "size": 3, "ok": True}])
            with patch.object(rust_bridge, "find_rust_core_binary", return_value=fake_bin), \
                 patch.object(subprocess, "check_output", return_value=fake_hash_out) as mock_co:
                res = rust_bridge.rust_hash_batch([f1], workers=4)
                self.assertEqual(len(res), 1)
                self.assertEqual(res[0]["sha256"], "ba78")
                self.assertIn("hash-batch", mock_co.call_args[0][0])

            fake_stats_out = json.dumps({"bytes": 4096, "files": 12, "mods_count": 3, "worlds_count": 2})
            with patch.object(rust_bridge, "find_rust_core_binary", return_value=fake_bin), \
                 patch.object(subprocess, "check_output", return_value=fake_stats_out):
                stats = rust_bridge.rust_dir_stats(root)
                self.assertEqual(stats["mods_count"], 3)
                self.assertEqual(stats["worlds_count"], 2)

    def test_rust_safe_extract_zip_propagates_security_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            z = root / "evil.zip"
            z.write_bytes(b"PK")
            fake_bin = root / "astren-core"
            fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

            rejected = MagicMock(returncode=1, stdout="", stderr="Unsafe archive entry path: ../escape.txt")
            with patch.object(rust_bridge, "find_rust_core_binary", return_value=fake_bin), \
                 patch.object(subprocess, "run", return_value=rejected):
                with self.assertRaises(ValueError):
                    rust_bridge.rust_safe_extract_zip(z, root / "out")

    def test_engine_list_worlds_and_backup_world_use_rust_when_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp) / "game"
            world_dir = game_dir / "saves" / "Survival1"
            world_dir.mkdir(parents=True)
            (world_dir / "level.dat").write_bytes(b"data")

            eng = engine.LauncherEngine.__new__(engine.LauncherEngine)
            eng._active_game_dir = lambda: game_dir

            rust_worlds_payload = [
                {"name": "Survival1", "size_mb": 4.25, "size_bytes": 4456448, "mtime": 1700000000, "has_level_dat": True, "icon_uri": ""}
            ]
            with patch.object(engine, "rust_scan_worlds", return_value=rust_worlds_payload):
                worlds = eng.list_worlds()
                self.assertEqual(len(worlds), 1)
                self.assertEqual(worlds[0]["name"], "Survival1")
                self.assertEqual(worlds[0]["size_mb"], 4.25)

            def fake_archive(src, dst, prefix=""):
                self.assertEqual(prefix, "Survival1")
                with zipfile.ZipFile(dst, "w") as zf:
                    zf.writestr(f"{prefix}/level.dat", b"data")
                return {"files": 1, "bytes": dst.stat().st_size}

            with patch.object(engine, "MINECRAFT_DIR", Path(tmp) / "mc"), \
                 patch.object(engine, "rust_archive_dir", side_effect=fake_archive) as mock_arch:
                binfo = eng.backup_world("Survival1")
                mock_arch.assert_called_once()
                self.assertEqual(binfo["files"], 1)
                self.assertTrue(Path(binfo["path"]).is_file())

    def test_extract_natives_delegates_to_rust_when_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jar = root / "n.jar"
            jar.write_bytes(b"PK")
            nat_dir = root / "natives"
            with patch.object(game_installer, "rust_extract_natives", return_value={"extracted": 2, "skipped": 0}) as mock_rust:
                game_installer._extract_natives([(jar, ["META-INF/"])], nat_dir)
                mock_rust.assert_called_once()

    def test_crash_doctor_uses_rust_when_available(self):
        fake_diag = {
            "exit_code": 1,
            "title": "Out of Memory (RAM Exhausted)",
            "advice": "Increase RAM",
            "action_id": "auto_ram",
            "action_label": "Auto-Tune Optimal RAM",
        }
        with patch.object(crash_doctor, "rust_analyze_crash", return_value=fake_diag) as mock_cr:
            res = crash_doctor.analyze_crash_log(["java.lang.OutOfMemoryError"], 1)
            mock_cr.assert_called_once()
            self.assertEqual(res["action_id"], "auto_ram")

    def test_rust_source_contains_all_new_subcommands(self):
        rs = (Path(__file__).resolve().parent.parent / "rust_core" / "src" / "main.rs").read_text(encoding="utf-8")
        for sub in (
            '"hash-batch"',
            '"safe-extract-zip"',
            '"extract-natives"',
            '"scan-worlds"',
            '"dir-stats"',
            '"analyze-crash"',
            'is_safe_png_favicon',
            'parse_server_host_port',
        ):
            self.assertIn(sub, rs)

    def test_rust_source_contains_all_26_capabilities_and_zero_unwrap(self):
        rs = (Path(__file__).resolve().parent.parent / "rust_core" / "src" / "main.rs").read_text(encoding="utf-8")
        expected_26 = (
            "download-batch", "ping-servers", "scan-mods", "verify-files", "fetch-url",
            "hash-file", "hash-batch", "scan-packs", "scan-worlds", "archive-dir",
            "safe-extract-zip", "extract-natives", "dir-stats", "analyze-crash",
            "clean-cache", "scan-screenshots", "tune-options", "system-info",
            "check-java-installs", "prune-backups", "verify-dir", "dedup-mods",
            "search-logs", "sha256-verify", "scan-instances", "parse-servers-dat",
        )
        for cap in expected_26:
            self.assertIn(f'"{cap}"', rs)
        self.assertEqual(rs.count(".unwrap()"), 0)

    def test_new_rust_bridge_wrappers_invoke_exact_subcommands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_bin = root / "astren-core"
            fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            with patch.object(rust_bridge, "find_rust_core_binary", return_value=fake_bin),                  patch.object(rust_bridge.subprocess, "run") as mock_run:
                mock_run.return_value = MagicMock(returncode=0, stdout='{"ok": true, "healthy": true, "instances": [], "servers": []}')
                self.assertTrue(rust_bridge.rust_verify_dir(root)["ok"])
                self.assertEqual(mock_run.call_args[0][0][1], "verify-dir")

                self.assertTrue(rust_bridge.rust_dedup_mods(root)["healthy"])
                self.assertEqual(mock_run.call_args[0][0][1], "dedup-mods")

                self.assertTrue(rust_bridge.rust_search_logs(root / "latest.log", "ERROR", 50)["ok"])
                self.assertEqual(mock_run.call_args[0][0][1], "search-logs")

                self.assertTrue(rust_bridge.rust_sha256_verify(root / "a.exe", "abc")["ok"])
                self.assertEqual(mock_run.call_args[0][0][1], "sha256-verify")

                self.assertIn("instances", rust_bridge.rust_scan_instances(root))
                self.assertEqual(mock_run.call_args[0][0][1], "scan-instances")

                self.assertIn("servers", rust_bridge.rust_parse_servers_dat(root / "servers.dat"))
                self.assertEqual(mock_run.call_args[0][0][1], "parse-servers-dat")

    def test_updater_sha256_verify_and_hardware_tuner_rust_integration(self):
        import hashlib
        from launcher import hardware_tuner, updater

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = root / "AstrenClient-Setup-2.4.0.exe"
            payload.write_bytes(b"obsidian-v2.4-binary")
            digest = hashlib.sha256(b"obsidian-v2.4-binary").hexdigest()
            manifest = root / "SHA256SUMS.txt"
            manifest.write_text(f"{digest}  AstrenClient-Setup-2.4.0.exe\n", encoding="utf-8")

            with patch.object(rust_bridge, "find_rust_core_binary", return_value=None):
                res_direct = updater.verify_update_sha256(payload, digest)
                self.assertTrue(res_direct["ok"])
                res_manifest = updater.verify_update_sha256(payload, manifest)
                self.assertTrue(res_manifest["ok"])
                res_bad = updater.verify_update_sha256(payload, "0" * 64)
                self.assertFalse(res_bad["ok"])

        with patch.object(rust_bridge, "rust_system_info", return_value={"total_ram_mb": 4096, "cpu_cores": 2}):
            prof = hardware_tuner.detect_hardware_profile()
            self.assertEqual(prof["total_ram_mb"], 4096)
            self.assertEqual(prof["cpu_cores"], 2)
            self.assertEqual(prof["sub_tier"], "ultra_low")

    def test_engine_mod_conflict_and_log_search_fallbacks(self):
        import zipfile as _zf
        from launcher.config import ConfigStore
        from launcher.engine import LauncherEngine

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = ConfigStore(root / "config.json")
            eng = LauncherEngine(cfg, MagicMock(), MagicMock())
            game_dir = root / "game"
            mods_dir = game_dir / "mods"
            mods_dir.mkdir(parents=True)
            logs_dir = game_dir / "logs"
            logs_dir.mkdir(parents=True)

            # Create two conflicting mods (sodium + optifabric)
            for fname, mod_id in (("sodium.jar", "sodium"), ("optifabric.jar", "optifabric")):
                with _zf.ZipFile(mods_dir / fname, "w") as zf:
                    zf.writestr("fabric.mod.json", f'{{"id": "{mod_id}", "version": "1.0.0"}}')
            (logs_dir / "latest.log").write_text(
                "[12:00:00] [main/INFO]: Starting\n[12:00:01] [main/ERROR]: Failed to load mixin\n",
                encoding="utf-8",
            )

            with patch.object(eng, "_active_game_dir", return_value=game_dir),                  patch.object(rust_bridge, "find_rust_core_binary", return_value=None):
                c_res = eng.check_instance_mod_conflicts()
                self.assertFalse(c_res["healthy"])
                self.assertEqual(len(c_res["conflicts"]), 1)

                v_res = eng.verify_instance_integrity()
                self.assertTrue(v_res["ok"])
                self.assertGreaterEqual(v_res["files"], 3)

                l_res = eng.search_instance_logs("mixin")
                self.assertTrue(l_res["ok"])
                self.assertEqual(l_res["error_count"], 1)
                self.assertEqual(len(l_res["matches"]), 1)

    def test_rust_core_34_commands_and_size_optimized_cargo(self):
        root = Path(__file__).resolve().parent.parent
        rs = (root / "rust_core" / "src" / "main.rs").read_text(encoding="utf-8")
        cargo = (root / "rust_core" / "Cargo.toml").read_text(encoding="utf-8")
        self.assertIn('opt-level = 3', cargo)
        self.assertIn('default-features = false', cargo)
        for cmd in (
            "detect-gpu", "read-options", "audit-assets", "parse-mrpack",
            "bench-disk", "diff-dirs", "scan-saves-size", "batch-exec",
        ):
            self.assertIn(f'"{cmd}"', rs)
        self.assertEqual(rs.count(".unwrap()"), 0)

        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "astren-core"
            fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            with patch.object(rust_bridge, "find_rust_core_binary", return_value=fake_bin), \
                 patch.object(rust_bridge.subprocess, "run") as mock_run:
                mock_run.return_value = MagicMock(returncode=0, stdout='{"ok": true, "vendor": "nvidia", "results": []}')
                self.assertEqual(rust_bridge.rust_detect_gpu()["vendor"], "nvidia")
                self.assertEqual(mock_run.call_args[0][0][1], "detect-gpu")
                self.assertTrue(rust_bridge.rust_read_options(Path(tmp) / "options.txt")["ok"])
                self.assertTrue(rust_bridge.rust_audit_assets(Path(tmp) / "i.json", Path(tmp))["ok"])
                self.assertTrue(rust_bridge.rust_parse_mrpack(Path(tmp) / "p.mrpack")["ok"])
                self.assertTrue(rust_bridge.rust_bench_disk(Path(tmp))["ok"])
                self.assertTrue(rust_bridge.rust_diff_dirs(Path(tmp), Path(tmp))["ok"])
                self.assertTrue(rust_bridge.rust_scan_saves_size(Path(tmp))["ok"])
                self.assertTrue(rust_bridge.rust_batch_exec([{"cmd": "detect-gpu"}])["ok"])

    def test_modular_rust_core_41_commands_and_zero_unwrap_across_all_modules(self):
        root = Path(__file__).resolve().parent.parent
        src_dir = root / "rust_core" / "src"
        expected_mods = (
            "main.rs", "jvm_engine.rs", "hardware_engine.rs",
            "mod_configs.rs", "mc_resolver.rs", "api_client.rs", "diagnostics_engine.rs",
        )
        for fname in expected_mods:
            fp = src_dir / fname
            self.assertTrue(fp.is_file(), f"Missing Rust module: {fname}")
            self.assertEqual(fp.read_text(encoding="utf-8").count(".unwrap()"), 0, f".unwrap() found in {fname}")

        main_rs = (src_dir / "main.rs").read_text(encoding="utf-8")
        for cmd in (
            "build-jvm-args", "hardware-profile", "tune-mod-configs",
            "resolve-version", "modrinth-search", "modrinth-resolve-batch", "build-diagnostics",
        ):
            self.assertIn(f'"{cmd}"', main_rs)

        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "astren-core"
            fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            with patch.object(rust_bridge, "find_rust_core_binary", return_value=fake_bin), \
                 patch.object(rust_bridge.subprocess, "run") as mock_run:
                mock_run.return_value = MagicMock(returncode=0, stdout='{"ok": true, "flags": ["-Xms1024M", "-Xmx4096M"], "resolved": []}')
                self.assertEqual(rust_bridge.rust_build_jvm_args("zgc", 21, 1024, 4096), ["-Xms1024M", "-Xmx4096M"])
                self.assertTrue(rust_bridge.rust_hardware_profile(16384, 8, "RTX 4070", 21)["ok"])
                self.assertTrue(rust_bridge.rust_tune_mod_configs(Path(tmp), True, "nvidia", "dedicated_high")["ok"])
                self.assertTrue(rust_bridge.rust_resolve_version(Path(tmp), "1.21.4")["ok"])
                self.assertTrue(rust_bridge.rust_modrinth_search("sodium")["ok"])
                self.assertTrue(rust_bridge.rust_modrinth_resolve_batch("1.21.4", "fabric", ["sodium"])["ok"])
                self.assertTrue(rust_bridge.rust_build_diagnostics(Path(tmp) / "d.zip", {"a.txt": "hi"}, ["secret"])["ok"])

    def test_rust_ui_engine_replaces_js_palette_and_filtering_46_commands(self):
        root = Path(__file__).resolve().parent.parent
        ui_rs = root / "rust_core" / "src" / "ui_engine.rs"
        self.assertTrue(ui_rs.is_file())
        self.assertEqual(ui_rs.read_text(encoding="utf-8").count(".unwrap()"), 0)

        main_rs = (root / "rust_core" / "src" / "main.rs").read_text(encoding="utf-8")
        for cmd in ("ui-rank-palette", "ui-filter-versions", "ui-filter-mods", "ui-format-console", "ui-format-stats"):
            self.assertIn(f'"{cmd}"', main_rs)

        js_src = (root / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("ui_rank_palette", js_src)

        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "astren-core"
            fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            with patch.object(rust_bridge, "find_rust_core_binary", return_value=fake_bin), \
                 patch.object(rust_bridge.subprocess, "run") as mock_run:
                mock_run.return_value = MagicMock(returncode=0, stdout='{"ok": true, "items": [{"id": "launch", "label": "Launch"}], "entries": []}')
                self.assertTrue(rust_bridge.rust_ui_rank_palette("launch")["ok"])
                self.assertTrue(rust_bridge.rust_ui_filter_versions({"versions": []})["ok"])
                self.assertTrue(rust_bridge.rust_ui_filter_mods({"mods": []})["ok"])
                self.assertTrue(rust_bridge.rust_ui_format_console(["[INFO] Ready"])["ok"])
                self.assertTrue(rust_bridge.rust_ui_format_stats(1500, 2048, 3600)["ok"])
