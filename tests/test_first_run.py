import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k != "BASH_ENV"}
    env.update(extra)
    return env


@unittest.skipUnless(shutil.which("bash"), "bash required")
class FirstRunTests(unittest.TestCase):
    def test_failed_python_dependency_install_does_not_start_app(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            shutil.copy2(ROOT / "run_linux.sh", root / "run_linux.sh")
            python = root / ".venv/bin/python"
            python.parent.mkdir(parents=True)
            python.write_text(
                '#!/bin/sh\nif [ "$1" = "-c" ]; then exit 1; fi\nif [ "$1" = "-m" ]; then exit 1; fi\ntouch should-not-start\n'
            )
            python.chmod(0o755)
            run = subprocess.run(
                ["bash", "./run_linux.sh"],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=10,
                env=_clean_env(),
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("Dependency installation failed", run.stderr)
            self.assertFalse((root / "should-not-start").exists())

    def test_single_start_installs_once_then_runs(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            shutil.copy2(ROOT / "START-HERE.sh", root / "START-HERE.sh")
            (root / "install_linux.sh").write_text("#!/bin/sh\nmkdir -p .venv\necho install >> audit.txt\n")
            (root / "run_linux.sh").write_text("#!/bin/sh\necho run >> audit.txt\n")
            for _ in range(2):
                run = subprocess.run(
                    ["bash", "./START-HERE.sh"],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    env=_clean_env(XDG_DATA_HOME=str(root / "data")),
                )
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual((root / "audit.txt").read_text().splitlines(), ["install", "run", "run"])
