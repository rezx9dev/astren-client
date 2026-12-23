#!/usr/bin/env python3
"""Astren Client v1.0 — Unified Developer CLI.

Usage:
  python3 dev.py test        Run all Python tests, JS checks, CSS brace check & shell lint
  python3 dev.py doctor      Check environment, JS<->Python bridge parity & EN/AR i18n parity
  python3 dev.py fps-report  Inspect hardware-aware FPS tuning & 24 mod config targets
  python3 dev.py build-rust  Compile the native Rust astren-core binary
  python3 dev.py run         Launch Astren Client
  python3 dev.py clean       Remove __pycache__ and temporary build artifacts
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _run(cmd: list[str], cwd: Path = ROOT) -> int:
    print(f"$ {' '.join(cmd)}")
    return subprocess.call(cmd, cwd=str(cwd))


def cmd_test(_args: argparse.Namespace) -> int:
    """Run the full verification suite in one command."""
    failures = 0

    print("\n[1/4] Python unit tests...")
    if _run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"]) != 0:
        failures += 1

    print("\n[2/4] JavaScript syntax & Shift GUI renderer check...")
    if shutil.which("node"):
        if _run(["node", "--check", "ui/app.js"]) != 0:
            failures += 1
        shift_test = ROOT / "tests" / "test_shift_studio.js"
        if shift_test.exists() and _run(["node", str(shift_test)]) != 0:
            failures += 1
    else:
        print("  (skipped: node not installed)")

    print("\n[3/4] CSS brace balance check...")
    css = (ROOT / "ui" / "styles.css").read_text(encoding="utf-8")
    opens, closes = css.count("{"), css.count("}")
    if opens != closes:
        print(f"  ERROR: ui/styles.css unbalanced braces ({opens} open vs {closes} close)")
        failures += 1
    else:
        print(f"  OK: ui/styles.css balanced ({opens} pairs)")

    print("\n[4/4] Shell scripts syntax check...")
    if shutil.which("bash"):
        for sh in sorted(ROOT.glob("*.sh")):
            if _run(["bash", "-n", str(sh)]) != 0:
                failures += 1
    else:
        print("  (skipped: bash not installed)")

    if failures:
        print(f"\nFAILED: {failures} check(s) failed.")
        return 1
    print("\nALL CHECKS PASSED.")
    return 0


def cmd_doctor(_args: argparse.Namespace) -> int:
    """Verify dev toolchain, JS<->Python API bridge parity, and i18n EN/AR parity."""
    ok = True
    print("=== Astren Client v1.0 — Developer Doctor ===")
    for tool in ("python3", "node", "java", "cargo"):
        found = shutil.which(tool)
        status = found if found else "NOT FOUND"
        print(f"  {tool:8s}: {status}")

    # 1. JS -> Python LauncherBridge parity
    app_py = (ROOT / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(app_py)
    py_methods: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "LauncherBridge":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and not item.name.startswith("_"):
                    py_methods.add(item.name)

    app_js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    js_calls = set(re.findall(r"(?:pywebview\.api|api\(\))\??\.([a-zA-Z0-9_]+)\s*\(", app_js))
    missing_api = sorted(js_calls - py_methods)
    print(f"  API Bridge : {len(js_calls)} JS calls / {len(py_methods)} Python methods (missing: {len(missing_api)})")
    if missing_api:
        print(f"    MISSING on LauncherBridge: {missing_api}")
        ok = False

    # 2. i18n EN/AR parity
    sys.path.insert(0, str(ROOT))
    from launcher.i18n import TRANSLATIONS
    en_keys = set(TRANSLATIONS.get("en", {}).keys())
    ar_keys = set(TRANSLATIONS.get("ar", {}).keys())
    missing_ar = sorted(en_keys - ar_keys)
    missing_en = sorted(ar_keys - en_keys)
    print(f"  i18n Keys  : {len(en_keys)} EN / {len(ar_keys)} AR (drift: {len(missing_ar) + len(missing_en)})")
    if missing_ar or missing_en:
        print(f"    Missing AR: {missing_ar[:10]} | Missing EN: {missing_en[:10]}")
        ok = False

    # 3. HTML data-i18n parity & Shift GUI release lock check
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    html_i18n = set(re.findall(r'data-i18n="([^"]+)"', html))
    missing_html_i18n = sorted((html_i18n - en_keys) | (html_i18n - ar_keys))
    print(f"  HTML i18n  : {len(html_i18n)} keys (missing: {len(missing_html_i18n)})")
    if missing_html_i18n:
        print(f"    Missing HTML i18n: {missing_html_i18n[:10]}")
        ok = False
    shift_locked = 'data-tab="shiftgui"' not in html
    print(f"  Shift Lock : {'OK (removed)' if shift_locked else 'WARNING (exposed!)'}")
    if not shift_locked:
        ok = False
    shifter_ok = (
        'data-tab="shifter"' in html
        and (ROOT / "launcher" / "shifter_manager.py").is_file()
        and (ROOT / "astren-shifter" / "LICENSE").is_file()
    )
    print(f"  Shifter1.0 : {'OK (MIT clean-room)' if shifter_ok else 'MISSING'}")
    if not shifter_ok:
        ok = False

    print("Status:", "HEALTHY" if ok else "ISSUES DETECTED")
    return 0 if ok else 1


def cmd_fps_report(args: argparse.Namespace) -> int:
    """Print hardware-aware FPS tuning profile summary."""
    sys.path.insert(0, str(ROOT))
    from launcher.fps_optimizer import get_fps_optimization_summary

    summary = get_fps_optimization_summary(preset=args.preset, java_major=args.java)
    print(json.dumps(summary, indent=2))
    return 0


def cmd_build_rust(_args: argparse.Namespace) -> int:
    """Build native Rust astren-core binary."""
    if os.name == "nt":
        return _run(["cmd", "/c", "build_rust_core.bat"])
    return _run(["bash", "build_rust_core.sh"])


def cmd_run(_args: argparse.Namespace) -> int:
    """Launch Astren Client directly."""
    return _run([sys.executable, "app.py"])


def cmd_clean(_args: argparse.Namespace) -> int:
    """Clean Python bytecode caches and temporary files."""
    removed = 0
    for path in list(ROOT.rglob("__pycache__")):
        if ".git" in path.parts:
            continue
        shutil.rmtree(path, ignore_errors=True)
        removed += 1
    for pyc in list(ROOT.rglob("*.pyc")):
        pyc.unlink(missing_ok=True)
        removed += 1
    print(f"Cleaned {removed} cache entries.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Astren Client v1.0 Developer CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("test", help="Run all tests and lint checks")
    sub.add_parser("doctor", help="Verify environment, API bridge, and i18n parity")

    fps_p = sub.add_parser("fps-report", help="Show hardware-aware FPS tuning summary")
    fps_p.add_argument("--preset", default="obsidian_ultra", help="JVM preset name")
    fps_p.add_argument("--java", type=int, default=21, help="Java major version")

    sub.add_parser("build-rust", help="Build native Rust astren-core binary")
    sub.add_parser("run", help="Launch Astren Client")
    sub.add_parser("clean", help="Clean __pycache__ and .pyc files")

    args = parser.parse_args(argv)
    dispatch = {
        "test": cmd_test,
        "doctor": cmd_doctor,
        "fps-report": cmd_fps_report,
        "build-rust": cmd_build_rust,
        "run": cmd_run,
        "clean": cmd_clean,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
