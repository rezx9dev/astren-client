"""Extreme multi-axis verification, fuzzing, parity, concurrency, and packaging test suite for Astren Client v1.0."""

from __future__ import annotations

import ast
import concurrent.futures
import hashlib
import inspect
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent


class TestCrossPlatformJVMMatrix(unittest.TestCase):
    """Exhaustive 100+ combination JVM flag matrix across OS, Java versions, presets, and MC eras."""

    def test_exhaustive_jvm_matrix_invariants(self):
        from launcher.fps_optimizer import build_optimized_jvm_args

        presets = ("obsidian_ultra", "hyperdrive", "zgc", "shenandoah", "aikar", "low_end", "fps")
        java_versions = (8, 17, 21, 24, 25)
        mc_versions = ("1.8.9", "1.12.2", "1.16.5", "1.20.4", "1.21.4")
        ram_pairs = ((1024, 2048), (1024, 4096), (2048, 8192))

        checked = 0
        for preset in presets:
            for jver in java_versions:
                for mc in mc_versions:
                    min_ram, max_ram = ram_pairs[checked % len(ram_pairs)]
                    with patch("launcher.fps_optimizer.rust_build_jvm_args", return_value=None):
                        flags = build_optimized_jvm_args(preset, jver, min_ram, max_ram, mc_version=mc)
                    checked += 1

                    # Zero duplicate flags
                    self.assertEqual(len(flags), len(set(flags)), f"Duplicate flags for {preset}/J{jver}/{mc}")

                    # Core speed & safety flags always present
                    self.assertNotIn("-XX:+UseAESIntrinsics", flags)
                    self.assertIn("-Dio.netty.allocator.type=pooled", flags)
                    self.assertIn("-XX:+UseCodeCacheFlushing", flags)
                    self.assertIn("-Dorg.lwjgl.opengl.Display.allowSoftwareOpenGL=false", flags)

                    # No Java 24+ compact headers on older JVMs
                    if jver < 24:
                        self.assertNotIn("-XX:+UseCompactObjectHeaders", flags)
                    else:
                        self.assertIn("-XX:+UseCompactObjectHeaders", flags)

                    # Never mix multiple GC collectors
                    gc_collectors = [
                        f for f in flags
                        if f in ("-XX:+UseG1GC", "-XX:+UseZGC", "-XX:+UseShenandoahGC", "-XX:+UseSerialGC", "-XX:+UseParallelGC")
                    ]
                    self.assertLessEqual(len(gc_collectors), 1, f"Conflicting GCs {gc_collectors} for {preset}/J{jver}")

                    # Xms <= Xmx strictly enforced
                    xms = [int(f[4:-1]) for f in flags if f.startswith("-Xms") and f.endswith("M")]
                    xmx = [int(f[4:-1]) for f in flags if f.startswith("-Xmx") and f.endswith("M")]
                    self.assertEqual(len(xms), 1)
                    self.assertEqual(len(xmx), 1)
                    self.assertLessEqual(xms[0], xmx[0])

                    # Classic MC / Java 8 compatibility flags
                    if jver <= 8 or mc in ("1.8.9", "1.12.2"):
                        self.assertIn("-Dfml.ignoreInvalidMinecraftCertificates=true", flags)

        self.assertGreaterEqual(checked, 150)

    def test_os_specific_jvm_flags_windows_linux_macos(self):
        from launcher.fps_optimizer import build_optimized_jvm_args

        with patch("launcher.fps_optimizer.rust_build_jvm_args", return_value=None):
            with patch("launcher.fps_optimizer.is_windows", return_value=True), \
                 patch("launcher.fps_optimizer.is_macos", return_value=False):
                win_flags = build_optimized_jvm_args("obsidian_ultra", 21, 1024, 4096)
                self.assertIn("-Dsun.java2d.d3d=false", win_flags)
                self.assertNotIn("-XstartOnFirstThread", win_flags)

            with patch("launcher.fps_optimizer.is_windows", return_value=False), \
                 patch("launcher.fps_optimizer.is_macos", return_value=True):
                mac_flags = build_optimized_jvm_args("obsidian_ultra", 21, 1024, 4096)
                self.assertIn("-XstartOnFirstThread", mac_flags)
                self.assertIn("-Xdock:name=Astren Client", mac_flags)
                self.assertIn("-Dapple.awt.application.name=Astren Client", mac_flags)
                self.assertNotIn("-Dsun.java2d.d3d=false", mac_flags)

            with patch("launcher.fps_optimizer.is_windows", return_value=False), \
                 patch("launcher.fps_optimizer.is_macos", return_value=False):
                lin_flags = build_optimized_jvm_args("obsidian_ultra", 21, 1024, 4096)
                self.assertNotIn("-XstartOnFirstThread", lin_flags)
                self.assertNotIn("-Dsun.java2d.d3d=false", lin_flags)


class TestSecurityAndAdversarialFuzzing(unittest.TestCase):
    """Adversarial fuzzing for updater URL pinning, SHA-256 verification, server validation, and secret redaction."""

    def test_updater_url_pinning_blocks_all_spoofs(self):
        from launcher.updater import _is_allowed_release_url

        valid_urls = [
            "https://github.com/rezx9dev/astren-client/releases/download/v2.4.0/AstrenClient-x86_64.AppImage",
            "https://github.com/rezx9dev/astren-client/releases/download/v2.4.0/AstrenClient-2.4.0-macOS-arm64.dmg",
        ]
        for u in valid_urls:
            self.assertTrue(_is_allowed_release_url(u), f"Valid URL rejected: {u}")

        malicious_urls = [
            "",
            "http://github.com/rezx9dev/astren-client/releases/download/v2.4.0/a.exe",  # HTTP downgrade
            "https://github.com/eviluser/astren-client/releases/download/v2.4.0/a.exe",  # Wrong owner
            "https://github.com/rezx9dev/other-repo/releases/download/v2.4.0/a.exe",      # Wrong repo
            "https://github.com.evil.com/rezx9dev/astren-client/releases/download/v2.4.0/a.exe",
            "https://user:pass@github.com/rezx9dev/astren-client/releases/download/v2.4.0/a.exe",
            "https://github.com/rezx9dev/astren-client/releases/download/v2.4.0/../../../evil/repo/a.exe",
            "https://github.com/rezx9dev/astren-client/releases/download/v2.4.0/%2e%2e/a.exe",
            "file:///etc/passwd",
            "javascript:alert(1)",
        ]
        for u in malicious_urls:
            self.assertFalse(_is_allowed_release_url(u), f"Malicious URL allowed: {u}")

    def test_sha256_verification_strictness(self):
        from launcher.updater import _is_valid_sha256_input, verify_update_sha256

        for bad in ("", "abc", "g" * 64, "0" * 63, "0" * 65, "../etc/passwd"):
            self.assertFalse(_is_valid_sha256_input(bad), f"Invalid checksum accepted: {bad!r}")

        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "payload.bin"
            payload = b"astren-client-verified-binary-payload"
            f.write_bytes(payload)
            good_hex = hashlib.sha256(payload).hexdigest()
            wrong_hex = "0" * 64

            self.assertTrue(_is_valid_sha256_input(good_hex))
            self.assertTrue(_is_valid_sha256_input(good_hex.upper()))
            self.assertTrue(verify_update_sha256(f, good_hex)["ok"])
            self.assertTrue(verify_update_sha256(f, good_hex.upper())["ok"])
            self.assertFalse(verify_update_sha256(f, wrong_hex)["ok"])

    def test_server_address_validator_fuzzing(self):
        from launcher.validators import validate_server_address

        for good in ("mc.hypixel.net", "play.applemc.fun:25565", "127.0.0.1:25566"):
            self.assertEqual(validate_server_address(good), good)

        for bad in ("", "; rm -rf /", "$(whoami)", "host\n--jvmArg", "bad host:25565", "a" * 300, "host:99999"):
            with self.assertRaises(ValueError, msg=f"Bad server address not rejected: {bad!r}"):
                validate_server_address(bad)

    def test_public_config_redacts_all_secrets(self):
        import app as app_mod

        raw = {
            "api_keys": {"curseforge": "cf_live_SECRET_123", "modrinth": "mrp_SECRET_456"},
            "accounts": [
                {"username": "Steve", "type": "microsoft", "access_token": "tok_ABC", "refresh_token": "ref_XYZ"}
            ],
            "theme": "obsidian",
        }
        pub = app_mod._public_config(raw)
        dumped = json.dumps(pub)
        self.assertNotIn("cf_live_SECRET_123", dumped)
        self.assertNotIn("mrp_SECRET_456", dumped)
        self.assertNotIn("tok_ABC", dumped)
        self.assertNotIn("ref_XYZ", dumped)
        self.assertEqual(pub["theme"], "obsidian")


class TestRustStaticSafetyAndParity(unittest.TestCase):
    """Static analysis of all Rust sources for 0 unwrap(), 0 unsafe, and strict Python parity."""

    def test_rust_sources_zero_unwrap_and_zero_unsafe(self):
        rs_files = sorted((ROOT / "rust_core" / "src").glob("*.rs"))
        self.assertGreaterEqual(len(rs_files), 8)
        for rs_file in rs_files:
            txt = rs_file.read_text(encoding="utf-8")
            prod_code = txt.split("#[cfg(test)]", 1)[0]
            self.assertNotIn(".unwrap()", prod_code, f".unwrap() found in production code of {rs_file.name}")
            self.assertNotRegex(prod_code, r"\bunsafe\s*\{", f"unsafe block found in {rs_file.name}")

    def test_rust_and_python_mod_and_jvm_parity(self):
        rs_jvm = (ROOT / "rust_core" / "src" / "jvm_engine.rs").read_text(encoding="utf-8")
        rs_mod = (ROOT / "rust_core" / "src" / "mod_configs.rs").read_text(encoding="utf-8")

        for flag in (
            "-XX:+UseCodeCacheFlushing",
            "-Dio.netty.allocator.type=pooled",
            "-XX:+DisableExplicitGC",
            "-XstartOnFirstThread",
            "-Xdock:name=Astren Client",
        ):
            self.assertIn(flag, rs_jvm, f"Missing JVM flag in Rust jvm_engine.rs: {flag}")

        self.assertIn('"sleepDelay": 1', rs_mod)
        self.assertIn('"frame_rate_target": 0', rs_mod)
        self.assertIn('nvidium-config.json', rs_mod)


class TestFullscreenAndMacOSContracts(unittest.TestCase):
    """Strict verification of Fullscreen 60-FPS lock fixes, macOS hardware/updater/packaging, and UI contracts."""

    def test_fullscreen_options_preserves_user_keybinds_and_clears_caps(self):
        from launcher.fps_optimizer import fix_fullscreen_fps_cap

        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            opts = gdir / "options.txt"
            opts.write_text(
                "key_key.attack:key.mouse.left\n"
                "fov:1.0\n"
                "enableVsync:true\n"
                "maxFps:60\n"
                "fullscreenResolution:1920x1080@60:24\n"
                "glDebugVerbosity:3\n"
                "menuBackgroundBlurriness:5\n",
                encoding="utf-8",
            )
            fix_fullscreen_fps_cap(gdir, borderless=False)
            out = opts.read_text(encoding="utf-8")
            self.assertIn("key_key.attack:key.mouse.left", out)
            self.assertIn("fov:1.0", out)
            self.assertIn("enableVsync:false", out)
            self.assertIn("maxFps:260", out)
            self.assertIn("fullscreenResolution:", out)
            self.assertNotIn("1920x1080@60:24", out)
            self.assertIn("inactivityFpsLimit:minimized", out)
            self.assertIn("glDebugVerbosity:0", out)
            self.assertIn("menuBackgroundBlurriness:0", out)

    def test_macos_full_hardware_and_build_script_contracts(self):
        from launcher.hardware_tuner import detect_gpu_info

        for chip, expected_class in (
            ("Apple M1 GPU", "dedicated_mid"),
            ("Apple M2 GPU", "dedicated_mid"),
            ("Apple M3 Pro GPU", "dedicated_high"),
            ("Apple M4 Max GPU", "dedicated_high"),
            ("Apple M2 Ultra GPU", "dedicated_high"),
        ):
            info = detect_gpu_info(chip)
            self.assertEqual(info["vendor"], "apple")
            self.assertEqual(info["gpu_class"], expected_class)
            self.assertFalse(info["supports_nvidium"])

        build_mac = (ROOT / "build_macos.sh").read_text(encoding="utf-8")
        for token in ("xattr -cr", "codesign --force --sign -", "codesign --verify --deep --strict", "hdiutil create", "shasum -a 256"):
            self.assertIn(token, build_mac)

    def test_spec_excludes_never_block_runtime_imports(self):
        spec_txt = (ROOT / "AstrenClient.spec").read_text(encoding="utf-8")
        spec_tree = ast.parse(spec_txt)
        excluded: set[str] = set()
        for node in ast.walk(spec_tree):
            if isinstance(node, ast.keyword) and node.arg == "excludes" and isinstance(node.value, ast.List):
                for elt in node.value.elts:
                    if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                        excluded.add(elt.value)

        # Explicitly guarded optional fallbacks that are allowed in excludes
        optional_fallbacks = {"tkinter", "PyQt5", "PyQt6", "PySide6"}

        runtime_imports: set[str] = set()
        for py in [ROOT / "app.py", *sorted((ROOT / "launcher").rglob("*.py"))]:
            tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for a in node.names:
                        runtime_imports.add(a.name)
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    runtime_imports.add(node.module)

        conflicts = {m for m in runtime_imports if m in excluded and m.split(".")[0] not in optional_fallbacks}
        self.assertEqual(conflicts, set(), f"AstrenClient.spec excludes active runtime imports: {conflicts}")
        for critical in ("http.server", "wsgiref", "distutils"):
            self.assertNotIn(critical, excluded)

    def test_i18n_en_ar_placeholder_and_key_parity(self):
        from launcher.i18n import TRANSLATIONS

        en = TRANSLATIONS["en"]
        ar = TRANSLATIONS["ar"]
        self.assertEqual(set(en.keys()), set(ar.keys()))
        placeholder_re = re.compile(r"\{[a-zA-Z0-9_]+\}")
        for k, en_val in en.items():
            ar_val = ar[k]
            self.assertTrue(str(en_val).strip(), f"Empty EN translation for {k}")
            self.assertTrue(str(ar_val).strip(), f"Empty AR translation for {k}")
            self.assertEqual(
                set(placeholder_re.findall(str(en_val))),
                set(placeholder_re.findall(str(ar_val))),
                f"Placeholder mismatch for i18n key {k}: EN={en_val!r} AR={ar_val!r}",
            )

    def test_concurrent_config_and_options_atomic_safety(self):
        from launcher.config import ConfigStore
        from launcher.fps_optimizer import fix_fullscreen_fps_cap

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            cfg_path = base / "config.json"
            store = ConfigStore(cfg_path)
            opts_path = base / "options.txt"
            opts_path.write_text("enableVsync:true\nmaxFps:60\nkey_jump:key.keyboard.space\n", encoding="utf-8")

            def _worker(i: int) -> None:
                store.set("game.width", 1280 + (i % 5) * 16)
                _ = store.get("game.width")
                fix_fullscreen_fps_cap(base, borderless=False)

            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(_worker, range(32)))

            # Verify valid JSON on disk & intact options.txt
            parsed = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertIn("game", parsed)
            final_opts = opts_path.read_text(encoding="utf-8")
            self.assertIn("enableVsync:false", final_opts)
            self.assertIn("maxFps:260", final_opts)
            self.assertIn("key_jump:key.keyboard.space", final_opts)

    def test_all_js_bridge_calls_valid_on_launcher_bridge(self):
        import app as app_mod

        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        bridge_methods = {
            name: sig
            for name, sig in (
                (n, inspect.signature(fn))
                for n, fn in inspect.getmembers(app_mod.LauncherBridge, predicate=inspect.isfunction)
                if not n.startswith("_")
            )
        }
        called = set(re.findall(r"\bapi\(\)\.([a-zA-Z0-9_]+)\s*\(", js))
        self.assertGreaterEqual(len(called), 80)
        missing = called - set(bridge_methods.keys())
        self.assertEqual(missing, set(), f"JS calls missing from LauncherBridge: {missing}")



    def test_build_size_and_speed_optimizations_intact(self):
        spec_txt = (ROOT / "AstrenClient.spec").read_text(encoding="utf-8")
        self.assertIn('"share/locale/"', spec_txt)
        self.assertIn('"share/icons/"', spec_txt)
        build_sh = (ROOT / "build.sh").read_text(encoding="utf-8")
        self.assertIn("rpm -q", build_sh)
        self.assertIn("build/pyi_win", build_sh)
        ba_sh = (ROOT / "build_appimage.sh").read_text(encoding="utf-8")
        self.assertIn("build/pyi_linux", ba_sh)
        nsi_txt = (ROOT / "installer" / "AstrenClientSetup.nsi").read_text(encoding="utf-8")
        self.assertIn("SetCompressor lzma", nsi_txt)


if __name__ == "__main__":
    unittest.main()


class TestPermanentMusicMuteLock(unittest.TestCase):
    """Verify Minecraft background music is permanently muted while all other sounds remain active."""

    def test_music_mute_lock_creates_highest_priority_pack_and_preserves_other_sounds(self) -> None:
        import json
        import tempfile
        import zipfile
        from launcher.fps_optimizer import (
            MINECRAFT_MUSIC_EVENTS,
            ASTREN_MUTE_MUSIC_PACK,
            ensure_music_muted_lock,
        )

        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            opts = gdir / "options.txt"
            opts.write_text(
                "\n".join([
                    "soundCategory_master:1.0",
                    "soundCategory_music:1.0",
                    "soundCategory_record:0.9",
                    "soundCategory_hostile:0.8",
                    "soundCategory_block:1.0",
                    'resourcePacks:["vanilla","file/UserPvPPack.zip"]',
                ]) + "\n",
                encoding="utf-8",
            )

            res = ensure_music_muted_lock(gdir, mc_version="1.21.4")
            self.assertTrue(res["locked"])
            self.assertEqual(res["muted_events"], len(MINECRAFT_MUSIC_EVENTS))
            self.assertGreaterEqual(res["muted_events"], 30)

            pack_zip = gdir / "resourcepacks" / ASTREN_MUTE_MUSIC_PACK
            self.assertTrue(pack_zip.is_file())
            with zipfile.ZipFile(pack_zip, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("pack.mcmeta", names)
                self.assertIn("assets/minecraft/sounds.json", names)
                meta = json.loads(zf.read("pack.mcmeta").decode("utf-8"))
                self.assertEqual(meta["pack"]["supported_formats"]["min_inclusive"], 1)
                self.assertEqual(meta["pack"]["supported_formats"]["max_inclusive"], 999)
                sounds = json.loads(zf.read("assets/minecraft/sounds.json").decode("utf-8"))
                for ev in (
                    "music.menu",
                    "music.game",
                    "music.creative",
                    "music.end",
                    "music.nether.crimson_forest",
                    "music.overworld.cherry_grove",
                ):
                    self.assertIn(ev, sounds)
                    self.assertEqual(sounds[ev], {"replace": True, "sounds": []})
                # Must ONLY mute music.* — never touch blocks, entities, UI, or jukebox records
                for ev in sounds:
                    self.assertTrue(ev.startswith("music."), f"Non-music event muted: {ev}")

            lines = opts.read_text(encoding="utf-8").splitlines()
            kv = dict(line.split(":", 1) for line in lines if ":" in line)
            self.assertEqual(kv["soundCategory_music"], "0.0")
            self.assertEqual(kv["soundCategory_master"], "1.0")
            self.assertEqual(kv["soundCategory_record"], "0.9")
            self.assertEqual(kv["soundCategory_hostile"], "0.8")
            self.assertEqual(kv["soundCategory_block"], "1.0")
            packs = json.loads(kv["resourcePacks"])
            self.assertEqual(packs[0], "vanilla")
            self.assertIn("file/UserPvPPack.zip", packs)
            self.assertEqual(packs[-1], f"file/{ASTREN_MUTE_MUSIC_PACK}")

    def test_music_mute_lock_classic_1_8_9_format_and_protection(self) -> None:
        import json
        import tempfile
        from unittest.mock import patch
        from launcher.engine import LauncherEngine
        from launcher.fps_optimizer import ASTREN_MUTE_MUSIC_PACK, ensure_music_muted_lock

        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            res = ensure_music_muted_lock(gdir, mc_version="1.8.9")
            self.assertEqual(res["pack_entry"], ASTREN_MUTE_MUSIC_PACK)
            kv = dict(
                line.split(":", 1)
                for line in (gdir / "options.txt").read_text(encoding="utf-8").splitlines()
                if ":" in line
            )
            self.assertEqual(kv["soundCategory_music"], "0.0")
            self.assertEqual(json.loads(kv["resourcePacks"])[-1], ASTREN_MUTE_MUSIC_PACK)

            # Verify engine hides the mute pack from UI listing and refuses to delete it
            eng = LauncherEngine.__new__(LauncherEngine)
            with patch.object(eng, "_active_game_dir", return_value=gdir):
                (gdir / "resourcepacks" / "MyCustomPack.zip").write_bytes(b"PK\x05\x06" + b"\x00" * 18)
                visible = [p["filename"] for p in eng.list_resource_packs()]
                self.assertIn("MyCustomPack.zip", visible)
                self.assertNotIn(ASTREN_MUTE_MUSIC_PACK, visible)

                eng.delete_resource_pack(ASTREN_MUTE_MUSIC_PACK)
                self.assertTrue((gdir / "resourcepacks" / ASTREN_MUTE_MUSIC_PACK).is_file())


class TestEncryptingHangPrevention(unittest.TestCase):
    """Verify multiplayer 'Encrypting...' hang prevention (Rtrix / Velocity / Sonar / hybrid proxies)."""

    def test_krypton_excluded_and_encryption_safe_jvm_flags_present(self) -> None:
        from launcher.apis import FPS_BOOST_SUITE
        from launcher.engine import LauncherEngine
        from launcher.fps_optimizer import build_optimized_jvm_args

        suite_slugs = {m["slug"] for m in FPS_BOOST_SUITE}
        self.assertNotIn("krypton", suite_slugs)
        for pack in LauncherEngine.PLAYSTYLE_PACKS.values():
            pack_slugs = {m["slug"] for m in pack.get("mods", [])}
            self.assertNotIn("krypton", pack_slugs)

        flags = build_optimized_jvm_args("obsidian_ultra", 21, 2048, 4096, mc_version="1.21.4")
        for req in (
            "-Djava.net.preferIPv4Stack=true",
            "-Djava.net.preferIPv6Addresses=false",
            "-Dvelocity.natives-disabled=true",
            "-Dsun.net.client.defaultConnectTimeout=15000",
            "-Dsun.net.client.defaultReadTimeout=15000",
        ):
            self.assertIn(req, flags)

        rs_src = (ROOT / "rust_core" / "src" / "jvm_engine.rs").read_text(encoding="utf-8")
        for req in (
            "-Djava.net.preferIPv6Addresses=false",
            "-Dvelocity.natives-disabled=true",
            "-Dsun.net.client.defaultConnectTimeout=15000",
            "-Dsun.net.client.defaultReadTimeout=15000",
        ):
            self.assertIn(req, rs_src)

    def test_quarantine_disables_legacy_krypton_without_touching_fps_mods(self) -> None:
        import tempfile
        from launcher.engine import _quarantine_encrypting_hang_mods

        with tempfile.TemporaryDirectory() as tmp:
            mods = Path(tmp) / "mods"
            mods.mkdir()
            (mods / "krypton-0.2.8.jar").write_bytes(b"PK\x05\x06")
            (mods / "sodium-fabric-0.6.0.jar").write_bytes(b"PK\x05\x06")
            (mods / "lithium-fabric-0.14.0.jar").write_bytes(b"PK\x05\x06")

            disabled = _quarantine_encrypting_hang_mods(mods)
            self.assertEqual(disabled, ["krypton-0.2.8.jar"])
            self.assertFalse((mods / "krypton-0.2.8.jar").exists())
            self.assertTrue((mods / "krypton-0.2.8.jar.disabled").is_file())
            self.assertTrue((mods / "sodium-fabric-0.6.0.jar").is_file())
            self.assertTrue((mods / "lithium-fabric-0.14.0.jar").is_file())


class TestModConflictDetectorAndUserFreedom(unittest.TestCase):
    """Verify users can freely toggle/delete client FPS mods and get conflict warnings with cancel/replace."""

    def test_client_mods_are_freely_visible_toggleable_and_deletable(self) -> None:
        import json
        import tempfile
        from unittest.mock import patch
        from launcher.engine import LauncherEngine

        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            mods = gdir / "mods"
            mods.mkdir()
            (mods / "sodium-fabric-0.6.0.jar").write_bytes(b"PK\x05\x06" + b"\x00" * 18)
            (mods / "scalablelux-0.1.0.jar").write_bytes(b"PK\x05\x06" + b"\x00" * 18)
            (mods / ".obsidian_mods_manifest.json").write_text(
                json.dumps({
                    "sodium-fabric-0.6.0.jar": {"source": "fps_suite", "slug": "sodium"},
                    "scalablelux-0.1.0.jar": {"source": "fps_suite", "slug": "scalablelux"},
                }),
                encoding="utf-8",
            )

            eng = LauncherEngine.__new__(LauncherEngine)
            eng._log = lambda *a, **k: None
            with patch.object(eng, "get_active_instance", return_value={"game_dir": str(gdir)}):
                listed = eng.list_instance_mods()
                names = {m["filename"] for m in listed}
                self.assertIn("sodium-fabric-0.6.0.jar", names)
                self.assertIn("scalablelux-0.1.0.jar", names)

                # User can freely disable a client FPS mod
                after_toggle = eng.toggle_instance_mod("scalablelux-0.1.0.jar")
                self.assertTrue((mods / "scalablelux-0.1.0.jar.disabled").is_file())
                toggled_item = next(m for m in after_toggle if m["filename"] == "scalablelux-0.1.0.jar.disabled")
                self.assertFalse(toggled_item["enabled"])

                # User can freely delete a client FPS mod
                after_del = eng.delete_instance_mod("sodium-fabric-0.6.0.jar")
                self.assertFalse((mods / "sodium-fabric-0.6.0.jar").exists())
                self.assertNotIn("sodium-fabric-0.6.0.jar", {m["filename"] for m in after_del})

    def test_conflict_detector_and_disable_conflicting_mods(self) -> None:
        import json
        import tempfile
        from unittest.mock import patch
        from launcher.engine import LauncherEngine

        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            mods = gdir / "mods"
            mods.mkdir()
            for fn in ("sodium-fabric-0.6.0.jar", "scalablelux-0.1.0.jar", "dynamic-fps-3.7.jar", "appleskin-3.0.jar"):
                (mods / fn).write_bytes(b"PK\x05\x06" + b"\x00" * 18)
            (mods / ".obsidian_mods_manifest.json").write_text(
                json.dumps({
                    "sodium-fabric-0.6.0.jar": {"source": "fps_suite", "slug": "sodium"},
                    "scalablelux-0.1.0.jar": {"source": "fps_suite", "slug": "scalablelux"},
                    "dynamic-fps-3.7.jar": {"source": "fps_suite", "slug": "dynamic-fps"},
                }),
                encoding="utf-8",
            )

            eng = LauncherEngine.__new__(LauncherEngine)
            eng._log = lambda *a, **k: None
            with patch.object(eng, "get_active_instance", return_value={"game_dir": str(gdir)}):
                # Safe gameplay mod -> zero conflicts
                safe = eng.check_mod_conflicts("zoomify", "Zoomify", "zoomify-2.14.jar")
                self.assertFalse(safe["has_conflicts"])
                self.assertEqual(safe["conflicts"], [])

                # Starlight conflicts with ScalableLux
                st = eng.check_mod_conflicts("starlight", "Starlight", "starlight-1.1.jar")
                self.assertTrue(st["has_conflicts"])
                self.assertEqual([c["filename"] for c in st["conflicts"]], ["scalablelux-0.1.0.jar"])

                # VulkanMod conflicts with Sodium
                vk = eng.check_mod_conflicts("vulkanmod", "VulkanMod", "vulkanmod-0.5.jar")
                self.assertTrue(vk["has_conflicts"])
                self.assertIn("sodium-fabric-0.6.0.jar", [c["filename"] for c in vk["conflicts"]])

                # Disable conflicting mod cleanly while preserving others
                eng.disable_conflicting_mods(["scalablelux-0.1.0.jar"])
                self.assertTrue((mods / "scalablelux-0.1.0.jar.disabled").is_file())
                self.assertTrue((mods / "sodium-fabric-0.6.0.jar").is_file())
                self.assertTrue((mods / "appleskin-3.0.jar").is_file())

                # Re-checking Starlight after disabling ScalableLux -> now clean!
                st_after = eng.check_mod_conflicts("starlight", "Starlight", "starlight-1.1.jar")
                self.assertFalse(st_after["has_conflicts"])

    def test_bridge_and_ui_wire_conflict_warning_modal(self) -> None:
        from app import LauncherBridge

        self.assertTrue(callable(getattr(LauncherBridge, "check_mod_conflicts", None)))
        self.assertTrue(callable(getattr(LauncherBridge, "disable_conflicting_mods", None)))
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        for marker in ('id="mod-conflict-modal"', 'id="btn-conflict-cancel"', 'id="btn-conflict-replace"'):
            self.assertIn(marker, html)


class TestRustEnginePerformanceOptimizations(unittest.TestCase):
    """Verify Rust hot-loop optimizations (BufWriter, reusable worker buffers, hex_encode, per-crate O3, cached bridge)."""

    def test_rust_hot_loops_cargo_o3_and_bridge_cache(self) -> None:
        main_rs = (ROOT / "rust_core" / "src" / "main.rs").read_text(encoding="utf-8")
        self.assertIn("fn hex_encode(", main_rs)
        self.assertIn("BufWriter::with_capacity(524288", main_rs)
        self.assertIn("let mut io_buf = vec![0u8; 524288];", main_rs)
        self.assertNotIn('.map(|b| format!("{:02x}", b))', main_rs)

        cargo_toml = (ROOT / "rust_core" / "Cargo.toml").read_text(encoding="utf-8")
        self.assertIn('opt-level = 3', cargo_toml)
        self.assertIn("codegen-units = 4", cargo_toml)
        self.assertIn("[profile.release.package.sha1]", cargo_toml)
        self.assertIn("[profile.release.package.sha2]", cargo_toml)
        self.assertIn("[profile.release.package.miniz_oxide]", cargo_toml)

        rb_src = (ROOT / "launcher" / "rust_bridge.py").read_text(encoding="utf-8")
        self.assertIn("_CACHED_RUST_BINARY", rb_src)
        self.assertIn('"batch-rpc"', rb_src)


class TestMacBookIMacIntegration(unittest.TestCase):
    """Verify MacBook, iMac, and macOS native integration (Game Mode, App Nap, caffeinate, no Windows creationflags)."""

    def test_macos_launch_env_caffeinate_and_device_classification(self) -> None:
        from unittest.mock import patch
        from launcher.fps_optimizer import build_macos_launch_env_and_cmd
        from launcher.platform_utils import classify_macos_model

        with patch("shutil.which", return_value="/usr/bin/caffeinate"):
            cmd, env, boosts = build_macos_launch_env_and_cmd(["java", "-jar", "mc.jar"], base_env={}, force_macos=True)
        self.assertEqual(cmd[:2], ["/usr/bin/caffeinate", "-di"])
        self.assertEqual(env.get("OBJC_DISABLE_INITIALIZE_FORK_SAFETY"), "YES")
        self.assertEqual(env.get("NSAppSleepDisabled"), "YES")
        self.assertEqual(env.get("SDL_VIDEO_MAC_FULLSCREEN_SPACES"), "0")
        self.assertEqual(env.get("MALLOC_NANO_ZONE"), "0")
        self.assertIn("Caffeinate", boosts)

        self.assertEqual(classify_macos_model("MacBookPro18,3"), "MacBook Pro")
        self.assertEqual(classify_macos_model("MacBookAir10,1"), "MacBook Air")
        self.assertEqual(classify_macos_model("iMac21,1"), "iMac")
        self.assertEqual(classify_macos_model("MacStudio14,13"), "Mac Studio")
        self.assertEqual(classify_macos_model("Macmini9,1"), "Mac mini")

    def test_spec_plist_and_engine_macos_no_creationflags_bug(self) -> None:
        spec = (ROOT / "AstrenClient.spec").read_text(encoding="utf-8")
        for key in (
            '"LSSupportsGameMode": True',
            '"NSSupportsAutomaticGraphicsSwitching": False',
            '"NSAppSleepDisabled": True',
            '"LSApplicationCategoryType": "public.app-category.games"',
        ):
            self.assertIn(key, spec)

        eng = (ROOT / "launcher" / "engine.py").read_text(encoding="utf-8")
        mac_branch = eng.split("elif is_macos():", 1)[1].split("gc.collect()", 1)[0]
        self.assertIn("build_macos_launch_env_and_cmd", mac_branch)
        self.assertNotIn("creationflags", mac_branch)

        mac_sh = (ROOT / "build_macos.sh").read_text(encoding="utf-8")
        self.assertIn("--universal", mac_sh)
        self.assertIn("lipo -create", mac_sh)
        self.assertIn("codesign --verify", mac_sh)


class TestV24ReleaseOverhaul(unittest.TestCase):
    """Comprehensive v2.4 verification: version promotion, macOS powerhouse, max FPS, Discord RPC v2.4, Prism UI."""

    def test_v24_version_promotion_across_core_files(self) -> None:
        from launcher import __version__
        self.assertEqual(__version__, "1.0.0")
        self.assertIn('version = "1.0.0"', (ROOT / "rust_core" / "Cargo.toml").read_text(encoding="utf-8"))
        self.assertIn('VERSION="1.0.0"', (ROOT / "build_macos.sh").read_text(encoding="utf-8"))
        self.assertIn('"CFBundleShortVersionString": "1.0.0"', (ROOT / "AstrenClient.spec").read_text(encoding="utf-8"))

    def test_v24_discord_rpc_live_server_parser_and_rich_payload(self) -> None:
        from launcher.discord_rpc import (
            DiscordRPCManager,
            build_activity_payload,
            parse_server_from_log_line,
        )

        self.assertEqual(
            parse_server_from_log_line("[12:00:01] [Render thread/INFO]: Connecting to mc.rtrix.eu, 25565"),
            ("join", "mc.rtrix.eu"),
        )
        self.assertEqual(
            parse_server_from_log_line("[12:00:01] [Render thread/INFO]: Connecting to play.example.net, 25577"),
            ("join", "play.example.net:25577"),
        )
        self.assertEqual(
            parse_server_from_log_line("[12:05:12] [Render thread/INFO]: Disconnecting from server"),
            ("leave", ""),
        )

        act = build_activity_payload(
            phase="playing",
            mc_version="1.21.4",
            loader="fabric",
            server="mc.rtrix.eu",
            mod_count=28,
            app_version="2.4.0",
        )
        self.assertIn("28 mods", act["details"])
        self.assertEqual(act["state"], "Multiplayer: mc.rtrix.eu")
        self.assertIn("2.4.0", act["assets"]["large_text"])

        dl = build_activity_payload(phase="downloading", mc_version="1.21.4", loader="fabric", download_label="Installing FPS Boost Suite...")
        self.assertEqual(dl["details"], "Installing FPS Boost Suite...")

        mgr = DiscordRPCManager(app_version="2.4.0")
        self.assertTrue(callable(mgr.start_heartbeat))

    def test_v24_max_fps_jvm_macos_power_and_prism_ui(self) -> None:
        from launcher.fps_optimizer import build_optimized_jvm_args
        from launcher.platform_utils import get_macos_power_info, is_macos_rosetta, send_macos_notification
        from launcher.java_manager import _macos_java_arch_priority

        flags = build_optimized_jvm_args("obsidian_ultra", 21, 2048, 4096, mc_version="1.21.4")
        self.assertNotIn("-XX:+UseAESIntrinsics", flags)
        self.assertIn("-XX:+SegmentedCodeCache", flags)

        rs_jvm = (ROOT / "rust_core" / "src" / "jvm_engine.rs").read_text(encoding="utf-8")
        self.assertIn("-XX:+UseCodeCacheFlushing", rs_jvm)
        self.assertIn("-XX:+SegmentedCodeCache", rs_jvm)

        self.assertIsInstance(get_macos_power_info(), dict)
        self.assertIsInstance(is_macos_rosetta(), bool)
        self.assertTrue(callable(send_macos_notification))
        self.assertIsInstance(_macos_java_arch_priority(Path("/opt/homebrew/bin/java")), int)

        css = (ROOT / "ui" / "styles.css").read_text(encoding="utf-8")
        self.assertIn("EMBER SLATE FULL REDESIGN", css)
        self.assertIn("--bg-primary: #0a0c12;", css)
