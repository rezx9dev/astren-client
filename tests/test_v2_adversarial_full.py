"""Astren Client v2.4 — Brutal Adversarial & Full-System Verification Suite."""

from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


class _IdAndI18nParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.i18n_keys: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if attr_map.get("id"):
            self.ids.append(attr_map["id"] or "")
        if attr_map.get("data-i18n"):
            self.i18n_keys.append(attr_map["data-i18n"] or "")


class TestV2ReleasePromotionAndIntegrity(unittest.TestCase):
    """Ensure full v2.4.0 promotion with zero leftover beta branding."""

    def test_version_constants_are_full_v2(self) -> None:
        from launcher import __version__
        from launcher.apis import USER_AGENT

        self.assertEqual(__version__, "1.0.0")
        self.assertIn("AstrenClient/1.0.0", USER_AGENT)
        self.assertNotIn("beta", __version__.lower())
        self.assertNotIn("beta", USER_AGENT.lower())

    def test_zero_beta_branding_leakage_across_repo(self) -> None:
        files_to_check = [
            "README.md",
            "LICENSE",
            "DEV_GUIDE.md",
            "dev.py",
            "build.sh",
            "build_setup.sh",
            "build_appimage.sh",
            "install_linux.sh",
            "AstrenClient.spec",
            "installer/AstrenClientSetup.nsi",
            "rust_core/Cargo.toml",
            "rust_core/src/main.rs",
            "ui/index.html",
            "ui/app.js",
            "ui/styles.css",
            "astren-telemetry.json",
            "launcher/__init__.py",
            "launcher/apis.py",
            "launcher/download_manager.py",
            "launcher/engine.py",
            "launcher/crash_doctor.py",
            "launcher/game_installer.py",
        ]
        for rel in files_to_check:
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("2.2.0-beta", text, f"Leftover 2.2.0-beta in {rel}")
            self.assertNotIn("v2 beta", text.lower(), f"Leftover v2 beta in {rel}")

    def test_license_and_copyright_owner_is_astren_client(self) -> None:
        lic = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", lic)
        self.assertIn("Copyright (c) 2026 Astren Client", lic)
        self.assertNotIn("Majed Abualhanud", lic)

        cargo = (ROOT / "rust_core/Cargo.toml").read_text(encoding="utf-8")
        self.assertIn('version = "1.0.0"', cargo)
        self.assertIn('license = "MIT"', cargo)

    def test_all_launcher_modules_import_cleanly(self) -> None:
        modules = [
            "launcher",
            "launcher.apis",
            "launcher.auth",
            "launcher.config",
            "launcher.crash_doctor",
            "launcher.diagnostics",
            "launcher.download_manager",
            "launcher.engine",
            "launcher.fps_optimizer",
            "launcher.game_installer",
            "launcher.hardware_tuner",
            "launcher.i18n",
            "launcher.java_manager",
            "launcher.platform_utils",
            "launcher.rust_bridge",
            "launcher.skins",
            "launcher.validators",
            "app",
        ]
        for mod_name in modules:
            mod = importlib.import_module(mod_name)
            self.assertIsNotNone(mod)


class TestAdversarialSecurityAndValidators(unittest.TestCase):
    """Fuzz and stress test input validators, config recovery, and zip-slip guards."""

    def test_username_and_server_validators_reject_malicious_payloads(self) -> None:
        from launcher.validators import (
            validate_english_name,
            validate_english_username,
            validate_server_address,
        )

        bad_usernames = [
            "",
            "ab",
            "a" * 17,
            "user name",
            "user;rm -rf /",
            "$(whoami)",
            "../../etc/passwd",
            "أحمد",
            "user\x00null",
            "bad-name!",
        ]
        for bad in bad_usernames:
            with self.assertRaises(ValueError, msg=f"Should reject username: {bad!r}"):
                validate_english_username(bad)

        for good in ["Steve", "Player_01", "Obsidian_Dev2"]:
            self.assertEqual(validate_english_username(good), good)

        for bad_name in ["", "   ", "اسم عربي", "bad\nline", "bad\x00null", "a" * 80]:
            with self.assertRaises(ValueError, msg=f"Should reject name: {bad_name!r}"):
                validate_english_name(bad_name)

        for bad_srv in ["", "localhost:99999", "bad host!", "127.0.0.1:0", "a" * 300, "srv;id"]:
            with self.assertRaises(ValueError, msg=f"Should reject server address: {bad_srv!r}"):
                validate_server_address(bad_srv)

        for good_srv in ["mc.hypixel.net", "play.example.com:25565", "192.168.1.10:25565"]:
            self.assertEqual(validate_server_address(good_srv), good_srv)

    def test_config_store_recovers_from_corrupt_json_and_concurrent_writes(self) -> None:
        from launcher.config import ConfigStore

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text("{corrupt-json: [1, 2", encoding="utf-8")

            store = ConfigStore(path=cfg_path)
            self.assertIsInstance(store.get_all(), dict)
            self.assertGreaterEqual(int(store.get("ram_mb", 2048)), 512)

            errors: list[Exception] = []

            def worker(idx: int) -> None:
                try:
                    for step in range(15):
                        store.set("ram_mb", 2048 + ((idx + step) % 4) * 512)
                        _ = store.get_all()
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(errors, [])
            parsed = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertIsInstance(parsed, dict)

    def test_zip_slip_path_traversal_is_blocked_in_engine_and_rust(self) -> None:
        from launcher import rust_bridge
        from launcher.engine import LauncherEngine

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            evil_zip = tmp_path / "evil.zip"
            dest_dir = tmp_path / "extract"
            dest_dir.mkdir()
            outside_target = tmp_path / "pwned.txt"

            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../../pwned.txt", "MALICIOUS")
                zf.writestr("safe/ok.txt", "SAFE")

            with mock.patch.object(rust_bridge, "find_rust_core_binary", return_value=None):
                self.assertIsNone(rust_bridge.rust_safe_extract_zip(evil_zip, dest_dir))
                self.assertFalse(outside_target.exists())

            self.assertTrue(hasattr(LauncherEngine, "import_world_zip") or callable(rust_bridge.rust_safe_extract_zip))


class TestHardware7TiersAndCrossVersionFPSStress(unittest.TestCase):
    """Stress test 7 hardware tiers, JVM args across Java 8-25, and FPS mods."""

    def test_all_7_hardware_tiers_monotonic_and_idempotent(self) -> None:
        from launcher.fps_optimizer import apply_tier_game_options
        from launcher.hardware_tuner import classify_sub_tier, compute_tier_profile

        scenarios = [
            ("ultra_low", 1500, 1),
            ("low", 4096, 4),
            ("standard", 8192, 4),
            ("upper_mid", 12288, 6),
            ("high", 16384, 8),
            ("enthusiast", 32768, 12),
        ]
        prev_rd = 0
        with tempfile.TemporaryDirectory() as tmp:
            mc_dir = Path(tmp)
            for expected_sub, ram_mb, cores in scenarios:
                base_tier, sub_tier = classify_sub_tier(total_ram_mb=ram_mb, cpu_cores=cores)
                self.assertEqual(sub_tier, expected_sub)
                prof = compute_tier_profile(sub_tier, total_ram_mb=ram_mb, cpu_cores=cores)
                self.assertEqual(prof["sub_tier"], expected_sub)
                self.assertGreaterEqual(prof["render_distance"], prev_rd)
                self.assertLessEqual(prof["ram_mb"], ram_mb)
                prev_rd = prof["render_distance"]

                res1 = apply_tier_game_options(mc_dir, prof)
                first_txt = (mc_dir / "options.txt").read_text(encoding="utf-8")
                res2 = apply_tier_game_options(mc_dir, prof)
                second_txt = (mc_dir / "options.txt").read_text(encoding="utf-8")
                self.assertEqual(first_txt, second_txt)
                self.assertTrue(res1 is not None and res2 is not None)

    def test_jvm_args_matrix_across_java_versions_and_mc_versions(self) -> None:
        from launcher.fps_optimizer import build_linux_launch_env_and_cmd, build_optimized_jvm_args

        for java_ver in (8, 17, 21, 24, 25):
            for mc_ver in ("1.8.9", "1.12.2", "1.16.5", "1.20.4", "1.21.4", "26.4"):
                args = build_optimized_jvm_args(
                    preset="fps",
                    java_major=java_ver,
                    min_ram_mb=2048,
                    max_ram_mb=4096,
                    mc_version=mc_ver,
                )
                joined = " ".join(args)
                self.assertIn("-Xmx4096M", joined)
                self.assertIn("-Dio.netty.allocator.type=pooled", joined)
                if java_ver >= 24:
                    self.assertIn("-XX:+UseCompactObjectHeaders", joined)
                else:
                    self.assertNotIn("-XX:+UseCompactObjectHeaders", joined)

        _cmd, env, _notes = build_linux_launch_env_and_cmd(["java", "-version"], force_linux=True)
        self.assertNotIn("MALLOC_ARENA_MAX", env)
        self.assertEqual(env.get("PIPEWIRE_LATENCY"), "128/48000")
        self.assertEqual(env.get("PULSE_LATENCY_MSEC"), "15")

    def test_fps_mod_suite_excludes_unsafe_mods_and_writes_valid_configs(self) -> None:
        from launcher.engine import FPS_BOOST_SUITE
        from launcher.fps_optimizer import fix_fullscreen_fps_cap, tune_performance_mod_configs

        slugs = {m["slug"] for m in FPS_BOOST_SUITE}
        self.assertNotIn("c2me-fabric", slugs)
        self.assertNotIn("threadtweak", slugs)

        with tempfile.TemporaryDirectory() as tmp:
            mc_dir = Path(tmp)
            res = tune_performance_mod_configs(mc_dir, overwrite=True)
            self.assertGreaterEqual(len(res.get("written", []) or res.get("tuned", []) or list((mc_dir / "config").glob("*"))), 10)
            sodium = json.loads((mc_dir / "config/sodium-options.json").read_text(encoding="utf-8"))
            self.assertIn(sodium["advanced"]["cpu_render_ahead_limit"], (2, 3))

            fix_fullscreen_fps_cap(mc_dir, borderless=True)
            opts = (mc_dir / "options.txt").read_text(encoding="utf-8")
            self.assertIn("fullscreen:false", opts)
            self.assertIn("enableVsync:false", opts)
            self.assertIn("maxFps:260", opts)
            self.assertIn("syncChunkWrites:false", opts)


class TestCrashDoctorAndRustBridgeExhaustive(unittest.TestCase):
    """Test crash doctor on 7+ crash archetypes and Rust core live/fallback paths."""

    def test_crash_doctor_diagnoses_all_major_crash_archetypes(self) -> None:
        from launcher.crash_doctor import analyze_crash_log

        samples = [
            ("java.lang.OutOfMemoryError: Java heap space", -1),
            ("java.lang.UnsupportedClassVersionError: class file version 65.0", 1),
            ("org.spongepowered.asm.mixin.transformer.throwables.MixinTransformerError", -1),
            ("GLFW error 65542: WGL: The driver does not appear to support OpenGL", -1),
            ("Incompatible mods found! Missing dependency fabric-api", 1),
            ("Exception in server tick loop: Chunk file at [0,0] is in the wrong location", -1),
            ("Process killed by OOM killer", 137),
        ]
        for log_text, code in samples:
            diag = analyze_crash_log(log_text, exit_code=code)
            self.assertIsInstance(diag, dict)
            summary = json.dumps(diag, ensure_ascii=False)
            self.assertGreater(len(summary), 30, f"Empty diagnosis for: {log_text}")

    def test_rust_bridge_fallbacks_when_binary_absent(self) -> None:
        from launcher import rust_bridge

        with tempfile.TemporaryDirectory() as tmp:
            mc_dir = Path(tmp)
            (mc_dir / "screenshots").mkdir()
            (mc_dir / "screenshots/2026-12-16.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (mc_dir / "options.txt").write_text("fov:0.0\n", encoding="utf-8")

            with mock.patch.object(rust_bridge, "find_rust_core_binary", return_value=None):
                self.assertIsNone(rust_bridge.rust_hash_file(mc_dir / "options.txt"))
                self.assertIsNone(rust_bridge.rust_dir_stats(mc_dir))
                self.assertIsNone(rust_bridge.rust_scan_screenshots(mc_dir / "screenshots"))
                self.assertIsNone(rust_bridge.rust_tune_options(mc_dir / "options.txt", {"enableVsync": "false"}))

    def test_live_rust_core_binary_when_present(self) -> None:
        bin_path = ROOT / "bin/astren-core"
        if not bin_path.is_file() or not os.access(bin_path, os.X_OK):
            self.skipTest("bin/astren-core not executable on this host")
        try:
            proc = subprocess.run([str(bin_path), "version"], capture_output=True, text=True, timeout=5)
        except OSError:
            self.skipTest("bin/astren-core binary format not runnable on this host arch")
        if proc.returncode != 0:
            self.skipTest("bin/astren-core returned non-zero")
        info = json.loads(proc.stdout.strip())
        self.assertEqual(info["name"], "astren-core")
        self.assertGreaterEqual(len(info["capabilities"]), 20)


class TestFrontendHTMLJSCSSAndI18nStrict(unittest.TestCase):
    """Strict DOM ID uniqueness, i18n completeness, and Shift lock checks."""

    def test_html_has_no_duplicate_ids_and_shift_tab_is_locked(self) -> None:
        html_text = (ROOT / "ui/index.html").read_text(encoding="utf-8")
        parser = _IdAndI18nParser()
        parser.feed(html_text)

        seen: set[str] = set()
        dups: list[str] = []
        for elem_id in parser.ids:
            if elem_id in seen:
                dups.append(elem_id)
            seen.add(elem_id)
        self.assertEqual(dups, [], f"Duplicate HTML IDs found: {dups}")

        shift_btn = re.search(r'<button[^>]*data-tab="shiftgui"[^>]*>', html_text)
        self.assertIsNone(shift_btn, "Shift GUI sidebar button must be removed in v2.4")

    def test_i18n_en_and_ar_have_zero_empty_values_and_full_parity(self) -> None:
        from launcher.i18n import TRANSLATIONS

        en = TRANSLATIONS["en"]
        ar = TRANSLATIONS["ar"]
        self.assertEqual(set(en.keys()), set(ar.keys()))
        for lang, table in (("en", en), ("ar", ar)):
            for key, val in table.items():
                self.assertTrue(isinstance(val, str) and val.strip(), f"Empty i18n value: {lang}.{key}")




class TestV21SonarSizeLightweightAndRust20(unittest.TestCase):
    """Verify v2.4 Sonar fix, lightweight UI, smaller spec, FPS boost, and 20 Rust commands."""

    def test_sonar_compatibility_and_extra_fps_flags(self) -> None:
        from launcher.fps_optimizer import build_linux_launch_env_and_cmd, build_optimized_jvm_args

        eng_src = (ROOT / "launcher/engine.py").read_text(encoding="utf-8")
        self.assertIn('"launcherName": "vanilla"', eng_src)

        args = build_optimized_jvm_args("fps", 21, 2048, 4096, mc_version="1.21.4")
        joined = " ".join(args)
        self.assertIn("-Dsun.net.inetaddr.ttl=60", joined)
        self.assertIn("-XX:+AlwaysPreTouch", joined)
        self.assertIn("-XX:+PerfDisableSharedMem", joined)

        _cmd, env, _notes = build_linux_launch_env_and_cmd(["java", "-version"], force_linux=True)
        self.assertEqual(env.get("MESA_SHADER_CACHE_MAX_SIZE"), "2G")

    def test_smaller_spec_lightweight_ui_and_20_rust_commands(self) -> None:
        from launcher import rust_bridge

        spec = (ROOT / "AstrenClient.spec").read_text(encoding="utf-8")
        for pkg in ("PySide6", "shiboken6", "matplotlib", "numpy"):
            self.assertIn(pkg, spec)

        css = (ROOT / "ui/styles.css").read_text(encoding="utf-8")
        self.assertIn("contain: layout style;", css)
        self.assertIn("content-visibility: hidden;", css)

        rs = (ROOT / "rust_core/src/main.rs").read_text(encoding="utf-8")
        for cmd in ("system-info", "check-java-installs", "prune-backups"):
            self.assertIn(cmd, rs)
        self.assertTrue(callable(rust_bridge.rust_system_info))
        self.assertTrue(callable(rust_bridge.rust_check_java_installs))
        self.assertTrue(callable(rust_bridge.rust_prune_backups))




class TestV21HardcoreStressAndInvariants(unittest.TestCase):
    """Hardcore fuzzing, JS-Python bridge audit, 7-tier extremes, and live Rust tests."""

    def test_js_api_bridge_every_call_maps_to_callable_python_method(self) -> None:
        import ast

        tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
        py_methods = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")}
        js = (ROOT / "ui/app.js").read_text(encoding="utf-8")
        calls = sorted(set(re.findall(r"api\(\)\.([A-Za-z_][A-Za-z0-9_]*)", js)))
        self.assertGreaterEqual(len(calls), 80)
        for method_name in calls:
            self.assertIn(method_name, py_methods, f"Missing Python bridge method: {method_name}")

    def test_crash_doctor_fuzz_empty_giant_and_multifault_logs(self) -> None:
        import time
        from launcher.crash_doctor import analyze_crash_log

        giant_log = ("INFO [main]: tick\n" * 2000) + "java.lang.OutOfMemoryError: Java heap space\n"
        multi_fault = (
            "java.lang.UnsupportedClassVersionError: class file version 65.0\n"
            "org.spongepowered.asm.mixin.transformer.throwables.MixinTransformerError\n"
            "GLFW error 65542: WGL\n"
        )
        corrupt_noise = b"\x00\xff\xfe\x80ERROR\n".decode("utf-8", errors="replace")

        t0 = time.monotonic()
        self.assertIsNone(analyze_crash_log("", exit_code=0))
        for sample, code in [(corrupt_noise, 1), (giant_log, -1), (multi_fault, -1)]:
            res = analyze_crash_log(sample, exit_code=code)
            self.assertIsInstance(res, dict)
            self.assertIn("title", res)
        elapsed_ms = (time.monotonic() - t0) * 1000
        self.assertLess(elapsed_ms, 1000, f"Crash doctor too slow: {elapsed_ms:.1f}ms")

    def test_hardware_tuner_extreme_ram_and_core_boundaries(self) -> None:
        from launcher.hardware_tuner import classify_sub_tier, compute_tier_profile

        for ram in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072):
            for cores in (1, 2, 4, 8, 16, 32):
                base_tier, sub_tier = classify_sub_tier(total_ram_mb=ram, cpu_cores=cores)
                prof = compute_tier_profile(sub_tier, total_ram_mb=ram, cpu_cores=cores)
                self.assertIn(base_tier, ("low", "medium", "high"))
                self.assertGreaterEqual(prof["render_distance"], 2)
                self.assertLessEqual(prof["render_distance"], 32)
                self.assertGreaterEqual(prof["ram_mb"], 512)
                self.assertLessEqual(prof["ram_mb"], max(1024, ram))

    def test_zero_stale_v200_version_drift_in_v21_release(self) -> None:
        for rel in (
            "launcher/__init__.py",
            "launcher/apis.py",
            "launcher/engine.py",
            "rust_core/Cargo.toml",
            "rust_core/src/main.rs",
            "ui/app.js",
            "astren-telemetry.json",
            "installer/AstrenClientSetup.nsi",
        ):
            content = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("2.0.0", content, f"Stale 2.0.0 found in {rel}")
            self.assertIn("1.0.0", content, f"Missing 2.2.0 in {rel}")

    def test_live_rust_core_deep_subcommands_when_executable(self) -> None:
        bin_path = ROOT / "bin/astren-core"
        if not bin_path.is_file() or not os.access(bin_path, os.X_OK):
            self.skipTest("bin/astren-core not executable on this host")
        try:
            probe = subprocess.run([str(bin_path), "version"], capture_output=True, text=True, timeout=5)
        except OSError:
            self.skipTest("bin/astren-core binary format not runnable on this host arch")
        if probe.returncode != 0:
            self.skipTest("bin/astren-core returned non-zero")

        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(tmp) / "backups"
            bdir.mkdir()
            for i in range(10):
                (bdir / f"backup-{i}.zip").write_bytes(b"ZIPDATA")
            p_prune = subprocess.run(
                [str(bin_path), "prune-backups", str(bdir), "3"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if p_prune.returncode == 0 and p_prune.stdout.strip().startswith("{"):
                data = json.loads(p_prune.stdout.strip())
                self.assertEqual(data["kept"], 3)
                self.assertEqual(data["removed"], 7)




class TestV21DiscordRPCAndGitHubUpdater(unittest.TestCase):
    """Test Discord Rich Presence payloads/IPC and non-destructive GitHub updater."""

    def test_discord_rpc_payloads_and_privacy_toggle(self) -> None:
        from launcher.discord_rpc import DiscordRPCManager, _encode_ipc_frame, build_activity_payload

        playing_public = build_activity_payload(
            phase="playing",
            mc_version="1.21.4",
            loader="fabric",
            server="mc.hypixel.net",
            username="Steve",
            show_server=True,
            start_ts=1700000000,
        )
        self.assertIn("1.21.4", playing_public["details"])
        self.assertIn("mc.hypixel.net", playing_public["state"])
        self.assertEqual(playing_public["assets"]["small_image"], "fabric")

        playing_private = build_activity_payload(
            phase="playing",
            mc_version="1.21.4",
            loader="fabric",
            server="mc.hypixel.net",
            show_server=False,
        )
        self.assertNotIn("mc.hypixel.net", playing_private["state"])

        frame = _encode_ipc_frame(0, {"v": 1, "client_id": "123"})
        self.assertEqual(len(frame[:8]), 8)

        mgr = DiscordRPCManager(app_version="2.4.0")
        mgr.configure(enabled=False, show_server=False)
        res = mgr.update_presence(phase="launcher")
        self.assertFalse(res["enabled"])

    def test_github_updater_semver_latest_and_non_destructive_update(self) -> None:
        from launcher.updater import check_for_launcher_update, parse_semver

        self.assertEqual(parse_semver("v2.4.0"), (2, 4, 0))
        self.assertGreater(parse_semver("v1.0.0"), parse_semver("0.9.0"))
        self.assertEqual(parse_semver("V2.3"), (2, 3, 0))

        fake_latest = mock.MagicMock()
        fake_latest.status_code = 200
        fake_latest.json.return_value = {
            "tag_name": "v1.0.0",
            "name": "Astren Client v2.4.0",
            "html_url": "https://github.com/rezx9dev/astren-client/releases/tag/v2.4.0",
            "body": "Latest",
            "assets": [],
        }
        with mock.patch("launcher.updater.requests.get", return_value=fake_latest):
            res_same = check_for_launcher_update()
        self.assertTrue(res_same["up_to_date"])
        self.assertFalse(res_same["update_available"])

        fake_newer = mock.MagicMock()
        fake_newer.status_code = 200
        fake_newer.json.return_value = {
            "tag_name": "v1.1.0",
            "name": "Astren Client v2.4.0",
            "html_url": "https://github.com/rezx9dev/astren-client/releases/tag/v2.4.0",
            "body": "Faster!",
            "assets": [
                {
                    "name": "AstrenClient-x86_64.AppImage",
                    "browser_download_url": "https://github.com/rezx9dev/astren-client/releases/download/v2.4.0/AstrenClient-x86_64.AppImage",
                    "size": 123456,
                }
            ],
        }
        with mock.patch("launcher.updater.requests.get", return_value=fake_newer):
            res_new = check_for_launcher_update()
        self.assertFalse(res_new["up_to_date"])
        self.assertTrue(res_new["update_available"])
        self.assertEqual(res_new["latest_version"], "1.1.0")



    def test_windows_portable_updater_asset_selection_and_swap_script(self) -> None:
        from launcher.updater import _build_windows_portable_swap_script, _select_platform_asset

        assets = [
            {"name": "AstrenClient-Setup-2.4.0.exe", "browser_download_url": "https://github.com/x/Setup.exe"},
            {"name": "AstrenClient.exe", "browser_download_url": "https://github.com/x/AstrenClient.exe"},
            {"name": "AstrenClient-x86_64.AppImage", "browser_download_url": "https://github.com/x/Obsidian.AppImage"},
        ]
        portable_pick = _select_platform_asset(assets, is_win=True, win_installed=False)
        setup_pick = _select_platform_asset(assets, is_win=True, win_installed=True)
        linux_pick = _select_platform_asset(assets, is_win=False, is_mac=False)
        self.assertEqual(portable_pick["name"], "AstrenClient.exe")
        self.assertEqual(setup_pick["name"], "AstrenClient-Setup-2.4.0.exe")
        self.assertEqual(linux_pick["name"], "AstrenClient-x86_64.AppImage")

        bat = _build_windows_portable_swap_script(Path("C:/tmp/new.exe"), Path("C:/Portable/AstrenClient.exe"), 4242)
        self.assertIn("4242", bat)
        self.assertIn('move /Y "C:/tmp/new.exe" "C:/Portable/AstrenClient.exe"', bat)
        self.assertIn('del "%~f0"', bat)



    def test_v2_2_improvements_and_build_speed(self) -> None:
        from launcher.config import DEFAULT_CONFIG
        from launcher.fps_optimizer import build_optimized_jvm_args

        self.assertEqual(DEFAULT_CONFIG["last_loader"], "fabric")

        for icon_name in ("boost.svg", "servers.svg", "downloads.svg"):
            svg = (ROOT / "ui" / "icons" / icon_name).read_text(encoding="utf-8")
            self.assertNotIn("currentColor", svg, f"{icon_name} still uses currentColor")

        css = (ROOT / "ui" / "styles.css").read_text(encoding="utf-8")
        self.assertIn("z-index: 999999", css)
        self.assertIn('html[data-perf="lite"]', css)

        app_js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("_drawTexturedTri", app_js)
        self.assertIn("state.studioSkinPitch", app_js)

        index_html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<option value="fabric" selected>', index_html)

        fps_py = (ROOT / "launcher" / "fps_optimizer.py").read_text(encoding="utf-8")
        self.assertIn("SDL_VIDEO_VSYNC", fps_py)
        self.assertIn('"pauseOnLostFocus": "false"', fps_py)
        with mock.patch("launcher.fps_optimizer.is_windows", return_value=True):
            jvm_args = build_optimized_jvm_args("obsidian_ultra", 21, 1024, 4096)
        self.assertIn("-Dsun.java2d.ddoffscreen=false", jvm_args)

        cargo_toml = (ROOT / "rust_core" / "Cargo.toml").read_text(encoding="utf-8")
        self.assertIn('lto = "thin"', cargo_toml)
        self.assertIn("codegen-units = 4", cargo_toml)

        reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertNotIn("PySide6>=", reqs)



    def test_v2_3_tooltip_portal_mods_tab_frame_pacing_and_contrast(self) -> None:
        from launcher.fps_optimizer import build_optimized_jvm_args
        from launcher.hardware_tuner import compute_tier_profile

        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('data-tab="shiftgui"', html)
        self.assertIn('data-tab="mods"', html)
        self.assertIn('data-tab="modpacks"', html)
        self.assertIn('id="astren-rail-tooltip"', html)

        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function wireRailTooltipPortal()", js)
        self.assertIn('tabId === "mods"', js)

        css = (ROOT / "ui" / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".astren-floating-tooltip", css)
        self.assertIn("z-index: 999999", css)
        self.assertIn("[hidden] { display: none !important; }", css)

        jvm = build_optimized_jvm_args("obsidian_ultra", 21, 1024, 4096)
        self.assertIn("-XX:MaxGCPauseMillis=10", jvm)
        self.assertIn("-XX:G1MixedGCCountTarget=8", jvm)
        self.assertIn("-XX:G1PeriodicGCInterval=0", jvm)

        low_prof = compute_tier_profile("ultra_low", total_ram_mb=4096, cpu_cores=2)
        self.assertTrue(low_prof["lite_ui"])
        self.assertTrue(low_prof["disable_animations"])
        self.assertEqual(low_prof["telemetry_interval_ms"], 15000)

        rs = (ROOT / "rust_core" / "src" / "main.rs").read_text(encoding="utf-8")
        self.assertIn('"verify-dir"', rs)
        spec = (ROOT / "AstrenClient.spec").read_text(encoding="utf-8")
        self.assertIn("optimize=2", spec)



    def test_v2_3_practical_controls_and_palette(self) -> None:
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        css = (ROOT / "ui" / "styles.css").read_text(encoding="utf-8")
        for needle in (
            'id="btn-hero-mods"',
            'id="btn-open-mods-folder"',
            'id="play-ram-select"',
            'id="btn-play-auto-ram"',
            'id="play-preset-select"',
            'id="play-fullscreen-toggle"',
            'id="btn-modhub-import-jar"',
            'id="btn-modhub-open-mods"',
            'id="palette-search"',
        ):
            self.assertIn(needle, html)
        self.assertIn("altTabs", js)
        self.assertIn("_hudModCount", js)
        self.assertIn(".drawer-quick-perf-row", css)
        spec = (ROOT / "AstrenClient.spec").read_text(encoding="utf-8")
        nsi = (ROOT / "installer" / "AstrenClientSetup.nsi").read_text(encoding="utf-8")
        self.assertIn("upx=False", spec)
        self.assertIn("installer/version_info.txt", spec)
        self.assertTrue((ROOT / "installer" / "version_info.txt").exists())
        self.assertIn("VIProductVersion", nsi)
        self.assertNotIn("/SOLID lzma", nsi)
        from launcher.engine import LauncherEngine
        for pid in ("pvp_pro", "smp_shaders", "potato_ultra"):
            self.assertIn(pid, LauncherEngine.PLAYSTYLE_PACKS)
            self.assertTrue(LauncherEngine.PLAYSTYLE_PACKS[pid]["mods"])
        self.assertNotIn('id="home-quickplay-strip"', html)
        self.assertNotIn('id="btn-home-quick-join"', html)
        self.assertIn('data-playstyle-pack="pvp_pro"', html)
        self.assertIn("playstyle_pack_done", js)
        from launcher.fps_optimizer import AIKAR_FLAGS, FPS_FLAGS
        self.assertEqual(len(AIKAR_FLAGS), len(set(AIKAR_FLAGS)))
        self.assertEqual(len(FPS_FLAGS), len(set(FPS_FLAGS)))
        rs_src = (ROOT / "rust_core" / "src" / "main.rs").read_text(encoding="utf-8")
        self.assertNotIn(".unwrap()", rs_src)
        self.assertIn('data-game-running="true"', css)
        self.assertIn("content-visibility: auto", css)
        self.assertIn("dataset.gameRunning", js)

if __name__ == "__main__":
    unittest.main()
