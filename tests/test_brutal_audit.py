"""Brutal Adversarial, Concurrency, Security & Static-Runtime Audit Suite for Astren Client v1.0.

Designed to catch real, high-severity bugs:
- JS <-> Python API arity mismatches & orphaned backend events
- Undefined JS functions or missing HTML/icon/i18n references
- Path traversal, Zip-Slip, null-byte & shell-injection attempts
- Multi-threaded ConfigStore & DownloadManager race conditions
- Corrupt JSON / malformed options.txt crash recovery
- Java 8 vs Java 17/21/25 JVM flag incompatibilities & inverted RAM clamping
- Token/secret leakage in bootstrap state or diagnostics exports
- CrashDoctor accuracy on real Minecraft crash logs
- End-to-end mocked Playstyle Pack install with partial failure resilience
"""

from __future__ import annotations

import inspect
import json
import re
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


class TestBrutalStaticAndContractAudit(unittest.TestCase):
    """Deep cross-layer contract checks between HTML, JS, CSS, Python, and Assets."""

    def test_js_api_calls_match_python_arity(self) -> None:
        """Every api().foo(a, b, ...) call in ui/app.js must exist on LauncherBridge and pass valid arg count."""
        import app as app_mod

        bridge_cls = app_mod.LauncherBridge
        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")

        pattern = re.compile(r"api\(\)\??\.([a-zA-Z0-9_]+)\s*\(")
        mismatches: list[str] = []
        for m in pattern.finditer(js):
            method_name = m.group(1)
            if not hasattr(bridge_cls, method_name):
                mismatches.append(f"Missing Python method: LauncherBridge.{method_name}")
                continue
            fn = getattr(bridge_cls, method_name)
            sig = inspect.signature(fn)
            params = [p for name, p in sig.parameters.items() if name != "self"]
            has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
            max_args = 999 if has_varargs else len(params)
            min_args = sum(
                1
                for p in params
                if p.default is inspect.Parameter.empty
                and p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            )

            start = m.end()
            depth = 1
            i = start
            in_str = None
            esc = False
            while i < len(js) and depth > 0:
                ch = js[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == in_str:
                        in_str = None
                else:
                    if ch in ("'", '"', "`"):
                        in_str = ch
                    elif ch == "(":
                        depth += 1
                    elif ch == ")":
                        depth -= 1
                i += 1
            arg_str = js[start : i - 1].strip()
            if not arg_str:
                argc = 0
            else:
                argc = 1
                d_p = d_b = d_c = 0
                in_s = None
                esc = False
                for ch in arg_str:
                    if in_s:
                        if esc:
                            esc = False
                        elif ch == "\\":
                            esc = True
                        elif ch == in_s:
                            in_s = None
                    else:
                        if ch in ("'", '"', "`"):
                            in_s = ch
                        elif ch == "(":
                            d_p += 1
                        elif ch == ")":
                            d_p -= 1
                        elif ch == "[":
                            d_b += 1
                        elif ch == "]":
                            d_b -= 1
                        elif ch == "{":
                            d_c += 1
                        elif ch == "}":
                            d_c -= 1
                        elif ch == "," and d_p == 0 and d_b == 0 and d_c == 0:
                            argc += 1
            if argc < min_args or argc > max_args:
                line_no = js[: m.start()].count("\n") + 1
                mismatches.append(
                    f"ui/app.js:{line_no} api().{method_name}() passed {argc} args, "
                    f"but Python expects [{min_args}..{max_args}]"
                )

        self.assertEqual(mismatches, [], "API arity mismatches:\n" + "\n".join(mismatches))

    def test_backend_events_match_frontend_handlers(self) -> None:
        """Every _emit_event('X') in app.py must be handled in ui/app.js and vice-versa."""
        app_src = (ROOT / "app.py").read_text(encoding="utf-8")
        eng_src = (ROOT / "launcher" / "engine.py").read_text(encoding="utf-8")
        js_src = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")

        emitted = set(re.findall(r'_emit_event\(\s*["\']([a-zA-Z0-9_]+)["\']', app_src))
        emitted |= set(re.findall(r'_emit\(\s*["\']([a-zA-Z0-9_]+)["\']', eng_src))
        emitted |= set(re.findall(r'event_cb\(\s*["\']([a-zA-Z0-9_]+)["\']', eng_src))
        emitted |= set(re.findall(r'on_event\(\s*["\']([a-zA-Z0-9_]+)["\']', eng_src))
        handled = set(re.findall(r'eventName\s*===\s*["\']([a-zA-Z0-9_]+)["\']', js_src))

        unhandled_by_js = sorted(emitted - handled)
        never_emitted_by_py = sorted(handled - emitted)
        self.assertEqual(
            unhandled_by_js,
            [],
            f"Backend emits events that ui/app.js NEVER handles: {unhandled_by_js}",
        )
        self.assertEqual(
            never_emitted_by_py,
            [],
            f"ui/app.js listens for events that app.py NEVER emits: {never_emitted_by_py}",
        )

    def test_inline_html_onclick_handlers_exist(self) -> None:
        """Every onclick='fn(...)' in ui/index.html must reference a real defined JS function."""
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")

        defined_fns = set(re.findall(r"(?:async\s+)?function\s+([a-zA-Z0-9_$]+)\s*\(", js))
        defined_fns |= set(re.findall(r"window\.([a-zA-Z0-9_$]+)\s*=", js))

        missing: list[str] = []
        for m in re.finditer(r'onclick="([a-zA-Z0-9_$]+)\(', html):
            fn = m.group(1)
            if fn not in defined_fns:
                line_no = html[: m.start()].count("\n") + 1
                missing.append(f"ui/index.html:{line_no} onclick='{fn}(...)' not defined in ui/app.js")
        self.assertEqual(missing, [], "\n".join(missing))

    def test_no_undefined_bare_function_calls_in_app_js(self) -> None:
        """Catch typos like renderPlayState() or refreshInstalledMods() that fail only at runtime."""
        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        # Strip comments, regex literals, strings, and template text while preserving ${...} JS expressions
        out_chars: list[str] = []
        i, n = 0, len(js)
        tpl_brace_stack: list[int] = []

        def _prev_non_ws() -> str:
            for c in reversed(out_chars):
                if not c.isspace():
                    return c
            return ""

        while i < n:
            ch = js[i]
            nxt = js[i + 1] if i + 1 < n else ""
            if ch == "/" and nxt == "/":
                while i < n and js[i] != "\n":
                    i += 1
            elif ch == "/" and nxt == "*":
                i += 2
                while i + 1 < n and not (js[i] == "*" and js[i + 1] == "/"):
                    i += 1
                i += 2
            elif ch == "/" and _prev_non_ws() in ("", "(", "[", "{", ",", ";", ":", "=", "!", "&", "|", "?", "+"):
                # Regex literal
                i += 1
                in_cls = False
                while i < n:
                    if js[i] == chr(92):
                        i += 2
                        continue
                    if js[i] == "[":
                        in_cls = True
                    elif js[i] == "]":
                        in_cls = False
                    elif js[i] == "/" and not in_cls:
                        i += 1
                        while i < n and js[i].isalpha():
                            i += 1
                        break
                    i += 1
                out_chars.append(" ")
            elif ch in ('"', "'"):
                quote = ch
                i += 1
                out_chars.append(" ")
                while i < n:
                    if js[i] == chr(92):
                        i += 2
                        continue
                    if js[i] == quote:
                        i += 1
                        break
                    i += 1
            elif ch == "`":
                i += 1
                out_chars.append(" ")
                while i < n:
                    if js[i] == chr(92):
                        i += 2
                        continue
                    if js[i] == "$" and i + 1 < n and js[i + 1] == "{":
                        tpl_brace_stack.append(1)
                        out_chars.append(" ")
                        i += 2
                        break
                    if js[i] == "`":
                        i += 1
                        break
                    i += 1
            elif ch == "{" and tpl_brace_stack:
                tpl_brace_stack[-1] += 1
                out_chars.append(ch)
                i += 1
            elif ch == "}" and tpl_brace_stack:
                tpl_brace_stack[-1] -= 1
                if tpl_brace_stack[-1] == 0:
                    tpl_brace_stack.pop()
                    out_chars.append(" ")
                    i += 1
                    # Resume scanning template literal text
                    while i < n:
                        if js[i] == chr(92):
                            i += 2
                            continue
                        if js[i] == "$" and i + 1 < n and js[i + 1] == "{":
                            tpl_brace_stack.append(1)
                            out_chars.append(" ")
                            i += 2
                            break
                        if js[i] == "`":
                            i += 1
                            break
                        i += 1
                else:
                    out_chars.append(ch)
                    i += 1
            else:
                out_chars.append(ch)
                i += 1
        cleaned = "".join(out_chars)

        defined = set(re.findall(r"(?:async\s+)?function\s+([a-zA-Z_$][a-zA-Z0-9_$]*)\s*\(", cleaned))
        defined |= set(re.findall(r"(?:const|let|var)\s+([a-zA-Z_$][a-zA-Z0-9_$]*)\s*=", cleaned))
        defined |= set(re.findall(r"\b([a-zA-Z_$][a-zA-Z0-9_$]*)\s*=>", cleaned))
        # Also collect function parameters so callback params like cb(...) aren't flagged
        for pm in re.finditer(r"\(([^()]{1,120})\)\s*(?:=>|\{)", cleaned):
            for tok in re.findall(r"\b([a-zA-Z_$][a-zA-Z0-9_$]*)\b", pm.group(1)):
                defined.add(tok)

        builtins = {
            "if", "for", "while", "switch", "catch", "return", "typeof", "new", "await", "async",
            "Number", "String", "Boolean", "Array", "Object", "Set", "Map", "Date", "Math",
            "Promise", "Error", "RegExp", "JSON", "Image", "FileReader", "URL", "Function",
            "parseInt", "parseFloat", "isNaN", "isFinite", "encodeURIComponent", "decodeURIComponent",
            "setTimeout", "clearTimeout", "setInterval", "clearInterval", "requestAnimationFrame",
            "cancelAnimationFrame", "fetch", "alert", "confirm", "prompt", "atob", "btoa",
        }
        # Match bare calls NOT preceded by '.' or 'function ' or 'new '
        bad_calls: list[str] = []
        for m in re.finditer(r"(?<![.\w$])([a-zA-Z_$][a-zA-Z0-9_$]*)\s*\(", cleaned):
            name = m.group(1)
            if name in defined or name in builtins:
                continue
            # Check if it's a method definition or control keyword
            prefix = cleaned[max(0, m.start() - 12) : m.start()]
            if re.search(r"\b(function|class)\s*$", prefix):
                continue
            bad_calls.append(name)

        self.assertEqual(sorted(set(bad_calls)), [], f"Potentially undefined JS function calls: {sorted(set(bad_calls))}")

    def test_all_referenced_icons_exist_and_no_dark_currentcolor(self) -> None:
        """Every icons/* file referenced in HTML/JS must exist on disk and sidebar SVGs must not use invisible currentColor."""
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        refs = set(re.findall(r'icons/([a-zA-Z0-9_.-]+\.(?:svg|png|jpg|ico))', html + "\n" + js))
        missing = [r for r in sorted(refs) if not (ROOT / "ui" / "icons" / r).is_file()]
        self.assertEqual(missing, [], f"Missing icon assets: {missing}")

        bad_svgs: list[str] = []
        for svg in (ROOT / "ui" / "icons").glob("*.svg"):
            content = svg.read_text(encoding="utf-8", errors="ignore")
            if "currentColor" in content:
                bad_svgs.append(svg.name)
        self.assertEqual(bad_svgs, [], f"SVGs using currentColor (breaks in <img> tags): {bad_svgs}")

    def test_all_js_t_keys_exist_in_en_and_ar(self) -> None:
        """Every t('key') call in ui/app.js must exist in both EN and AR translations."""
        from launcher.i18n import TRANSLATIONS

        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        en_keys = set(TRANSLATIONS["en"].keys())
        ar_keys = set(TRANSLATIONS["ar"].keys())
        self.assertEqual(en_keys - ar_keys, set(), "EN keys missing in AR")
        self.assertEqual(ar_keys - en_keys, set(), "AR keys missing in EN")

        used = set(re.findall(r'\bt\(\s*["\']([a-z0-9_]+)["\']', js))
        missing_en = sorted(used - en_keys)
        self.assertEqual(missing_en, [], f"JS t() keys missing from i18n.py: {missing_en}")


class TestBrutalSecurityAndFuzzing(unittest.TestCase):
    """Fuzz validators, path isolation, and Zip-Slip protections."""

    def test_path_traversal_and_injection_blocked(self) -> None:
        from launcher.validators import (
            validate_english_name,
            validate_english_username,
            validate_server_address,
        )

        bad_ips = [
            "",
            "   ",
            "play.server.com; rm -rf /",
            "play.server.com && calc.exe",
            "$(whoami).evil.com",
            "play.server.com\nnewline",
            "play.server.com\x00null",
            "http://play.server.com",
            "a" * 300,
            "server:999999",
            "server:0",
            "server:-1",
        ]
        for ip in bad_ips:
            with self.assertRaises(ValueError, msg=f"Should reject malicious IP: {ip!r}"):
                validate_server_address(ip)

        bad_users = [
            "",
            "ab",
            "a" * 20,
            "user name",
            "../admin",
            "user;ls",
            "user\x00",
            "لاعب",
        ]
        for u in bad_users:
            with self.assertRaises(ValueError, msg=f"Should reject invalid username: {u!r}"):
                validate_english_username(u)

        for bad_name in ("", "a", "../escape", "profile;rm", "name\x00null"):
            with self.assertRaises(ValueError, msg=f"Should reject invalid profile name: {bad_name!r}"):
                validate_english_name(bad_name)

    def test_delete_instance_mod_blocks_traversal(self) -> None:
        from launcher.auth import AuthManager
        from launcher.config import ConfigStore
        from launcher.engine import LauncherEngine
        from launcher.java_manager import JavaManager

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            secret = td_path / "important_secret.txt"
            secret.write_text("DO NOT DELETE", encoding="utf-8")

            cfg = ConfigStore(td_path / "config.json")
            eng = LauncherEngine(cfg, AuthManager(cfg), JavaManager(cfg))
            inst = eng.get_active_instance()
            inst_dir = td_path / "inst"
            (inst_dir / "mods").mkdir(parents=True)
            inst["game_dir"] = str(inst_dir)
            eng._save_instance(inst)

            for payload in ("../../important_secret.txt", "../important_secret.txt", str(secret), "..\\..\\important_secret.txt"):
                try:
                    eng.delete_instance_mod(payload)
                except Exception:
                    pass
            self.assertTrue(secret.exists(), "Path traversal deleted file outside mods/!")

    def test_profile_import_blocks_zip_slip(self) -> None:
        from launcher.auth import AuthManager
        from launcher.config import ConfigStore
        from launcher.engine import LauncherEngine
        from launcher.java_manager import JavaManager

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            evil_zip = td_path / "evil.obsprofile.zip"
            manifest = {"name": "SafeTest", "mc_version": "1.21.4", "loader": "fabric"}
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("obsidian_profile.json", json.dumps(manifest))
                zf.writestr("../../pwned.txt", "HACKED")
                zf.writestr("mods/legit.jar", b"PK\x03\x04dummy")

            cfg = ConfigStore(td_path / "config.json")
            eng = LauncherEngine(cfg, AuthManager(cfg), JavaManager(cfg))
            try:
                eng.import_profile_archive(str(evil_zip))
            except Exception:
                pass
            self.assertFalse((td_path / "pwned.txt").exists(), "Zip-Slip escaped target directory!")


class TestBrutalConcurrencyAndCorruption(unittest.TestCase):
    """Stress-test thread safety, corrupt files, and crash resilience."""

    def test_config_store_16_thread_stress(self) -> None:
        from launcher.config import ConfigStore

        with tempfile.TemporaryDirectory() as td:
            cfg_file = Path(td) / "config.json"
            cfg = ConfigStore(cfg_file)
            errors: list[Exception] = []

            def worker(tid: int) -> None:
                try:
                    for i in range(25):
                        cfg.set(f"stress.t{tid}", i)
                        cfg.update({"java": {"ram_mb": 2048 + (i % 4) * 512}})
                        _ = cfg.get("java.ram_mb")
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(t,)) for t in range(16)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(errors, [], f"ConfigStore thread errors: {errors}")
            parsed = json.loads(cfg_file.read_text(encoding="utf-8"))
            self.assertIsInstance(parsed, dict)
            self.assertIn("java", parsed)

    def test_config_store_recovers_from_corrupt_json(self) -> None:
        from launcher.config import ConfigStore

        for corrupt_bytes in (b"", b"{broken json", b"[]", b"null", b"\x00\xff\xfe\x80"):
            with tempfile.TemporaryDirectory() as td:
                p = Path(td) / "config.json"
                p.write_bytes(corrupt_bytes)
                cfg = ConfigStore(p)
                self.assertIsInstance(cfg.get("instances"), list)
                self.assertIsInstance(cfg.get("java"), dict)
                self.assertEqual(cfg.get("last_loader"), "fabric")

    def test_download_manager_concurrent_stress(self) -> None:
        from launcher.download_manager import DownloadManager

        dm = DownloadManager()
        errors: list[Exception] = []

        def worker(tid: int) -> None:
            try:
                for i in range(15):
                    task_id = dm.create_task(f"Task {tid}-{i}", category="mods", stage="dl", workers=4)
                    dm.update_task(task_id, progress=50, stage="half")
                    _ = dm.get_state()
                    if i % 3 == 0:
                        dm.cancel_task(task_id)
                    else:
                        dm.complete_task(task_id, "done")
                dm.clear_finished()
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(t,)) for t in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [], f"DownloadManager concurrency errors: {errors}")


class TestBrutalJVMAndRuntimeInvariants(unittest.TestCase):
    """Catch Java version flag crashes, RAM inversions, secret leaks, and playstyle pack edge cases."""

    def test_jvm_flags_matrix_java8_to_25_all_presets(self) -> None:
        from launcher.fps_optimizer import build_optimized_jvm_args

        java17_only_prefixes = (
            "-XX:G1PeriodicGCInterval",
            "-XX:+UseZGC",
            "-XX:+ZGenerational",
        )
        banned_substrings = ("joml.sinLookup=true", "MALLOC_ARENA_MAX")

        for preset in ("obsidian_ultra", "zgc", "extreme_fps", "hyperdrive", "balanced", "low_ram"):
            for java_major in (8, 17, 21, 25):
                # Deliberately pass inverted min_ram_mb > max_ram_mb to test clamping!
                args = build_optimized_jvm_args(
                    preset=preset,
                    java_major=java_major,
                    min_ram_mb=8192,
                    max_ram_mb=2048,
                    custom_args="",
                    mc_version="1.8.9" if java_major == 8 else "1.21.4",
                )
                self.assertEqual(len(args), len(set(args)), f"Duplicate JVM flags for {preset}/Java {java_major}: {args}")
                xms = next((int(a[4:-1]) for a in args if a.startswith("-Xms") and a.endswith("M")), 0)
                xmx = next((int(a[4:-1]) for a in args if a.startswith("-Xmx") and a.endswith("M")), 0)
                self.assertGreater(xmx, 0)
                self.assertLessEqual(xms, xmx, f"-Xms ({xms}M) > -Xmx ({xmx}M) crashes JVM immediately!")
                if java_major < 17:
                    for a in args:
                        for bad in java17_only_prefixes:
                            self.assertFalse(a.startswith(bad), f"Java 17+ flag {a} leaked onto Java {java_major}!")
                joined = " ".join(args)
                for b in banned_substrings:
                    self.assertNotIn(b, joined)
                if preset in ("extreme_fps", "low_ram"):
                    self.assertNotIn("-XX:+AlwaysPreTouch", args)
                if java_major >= 17:
                    self.assertIn("-XX:+SegmentedCodeCache", args)
                else:
                    self.assertNotIn("-XX:+SegmentedCodeCache", args)

    def test_public_config_never_leaks_microsoft_tokens(self) -> None:
        import app as app_mod

        fake_cfg = {
            "accounts": [
                {
                    "id": "ms-1",
                    "type": "official",
                    "username": "Steve",
                    "uuid": "1234",
                    "access_token": "SUPER_SECRET_MC_TOKEN",
                    "refresh_token": "SUPER_SECRET_REFRESH_TOKEN",
                }
            ]
        }
        pub = app_mod._public_config(fake_cfg)
        dumped = json.dumps(pub)
        self.assertNotIn("SUPER_SECRET_MC_TOKEN", dumped)
        self.assertNotIn("SUPER_SECRET_REFRESH_TOKEN", dumped)

    def test_updater_semver_edge_cases(self) -> None:
        from launcher.updater import parse_semver

        self.assertGreater(parse_semver("2.4.1"), parse_semver("2.4.0"))
        self.assertGreater(parse_semver("2.10.0"), parse_semver("2.4.0"))
        self.assertGreater(parse_semver("v3.0.0"), parse_semver("2.4.0"))
        self.assertEqual(parse_semver("2.4.0"), parse_semver("v2.4.0"))
        self.assertEqual(parse_semver("v2.4.0-beta.1"), (2, 4, 0))
        self.assertEqual(parse_semver("invalid"), (0, 0, 0))

    def test_crash_doctor_diagnoses_real_crashes(self) -> None:
        from launcher.crash_doctor import analyze_crash_log

        oom = analyze_crash_log(["java.lang.OutOfMemoryError: Java heap space"], 1)
        self.assertIsNotNone(oom)
        self.assertEqual(oom["action_id"], "auto_ram")

        bad_java = analyze_crash_log(["UnsupportedClassVersionError: class file version 65.0"], 1)
        self.assertIsNotNone(bad_java)
        self.assertEqual(bad_java["action_id"], "java_auto")

    def test_playstyle_pack_partial_failure_and_atomic_options(self) -> None:
        from launcher.auth import AuthManager
        from launcher.config import ConfigStore
        from launcher.engine import LauncherEngine
        from launcher.java_manager import JavaManager

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            cfg = ConfigStore(td_path / "config.json")
            eng = LauncherEngine(cfg, AuthManager(cfg), JavaManager(cfg))
            inst = eng.get_active_instance()
            inst_dir = td_path / "inst"
            inst_dir.mkdir(parents=True)
            inst["game_dir"] = str(inst_dir)
            eng._save_instance(inst)

            def fake_resolve(slug: str, mc: str, ldr: str, api_key: str = ""):
                if slug == "zoomify":
                    return None  # Simulate unavailable mod on a brand-new MC version
                return {
                    "filename": f"{slug}-1.0.jar",
                    "download_url": f"https://example.invalid/{slug}.jar",
                    "sha1": "",
                    "size": 10,
                }

            def fake_batch(task_id: str, items: list[dict], workers: int = 8):
                for it in items:
                    Path(it["dest"]).write_bytes(b"PK\x03\x04fakejar")
                return {"cancelled": False, "completed": len(items)}

            with mock.patch("launcher.engine.resolve_modrinth_latest_file", side_effect=fake_resolve):
                with mock.patch.object(eng.downloads, "download_batch_parallel", side_effect=fake_batch):
                    res = eng.install_playstyle_pack("pvp_pro", "1.21.4", "fabric")

            self.assertEqual(res["pack_id"], "pvp_pro")
            self.assertIn("Zoomify", res["skipped"])
            self.assertIn("Sodium", res["installed"])
            opts = (inst_dir / "options.txt").read_text(encoding="utf-8")
            self.assertIn("rawMouseInput:true", opts)
            self.assertIn("bobView:false", opts)


if __name__ == "__main__":
    unittest.main()
