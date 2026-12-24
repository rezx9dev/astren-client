"""Dynamic FPS PowerState.HIDDEN -> INVISIBLE regression guard (crash on launch).

Dynamic FPS 3.11.11 renamed ``dynamic_fps.impl.PowerState.HIDDEN`` to
``INVISIBLE``. Writing the legacy key into ``config/dynamic_fps.json`` makes
Minecraft abort at startup with exit code 4294967295 and
``No enum constant dynamic_fps.impl.PowerState.HIDDEN`` - a real crash reported
by users of v2.4 that was still present in v1.0.

These tests pin:
  * the generator never emits ``states.hidden`` again,
  * legacy files are auto-migrated (value preserved, key renamed),
  * the migration is idempotent and safe on missing/corrupt input,
  * the pre-launch hook and the crash-doctor rule + repair button stay wired.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from launcher import fps_optimizer
from launcher.crash_doctor import DYNAMICFPS_STATE_RULE, analyze_crash_log

ROOT = Path(__file__).resolve().parents[1]

LEGACY_VALUE = {"frame_rate_target": 1, "run_garbage_collector": False}

CRASH_LOG = [
    "---- Minecraft Crash Report ----",
    "Time: 2026-12-18",
    "java.lang.IllegalArgumentException: No enum constant dynamic_fps.impl.PowerState.HIDDEN",
    "\tat java.lang.Enum.valueOf(Enum.java:273)",
    "\tat dynamic_fps.impl.PowerState.valueOf(PowerState.java:12)",
    "\tat dynamic_fps.impl.DynamicFpsConfig.deserialize(DynamicFpsConfig.java:88)",
]


def _write_states(cfg_dir: Path, states: dict) -> Path:
    cfg_dir.mkdir(parents=True, exist_ok=True)
    path = cfg_dir / "dynamic_fps.json"
    payload = {"enabled": True, "uncap_menu_frame_rate": True, "states": states}
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class TestGeneratorNeverEmitsHidden(unittest.TestCase):
    def test_generated_config_uses_invisible_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            fps_optimizer.tune_performance_mod_configs(gdir, overwrite=True)
            data = _read(gdir / "config" / "dynamic_fps.json")
            states = data["states"]
            self.assertNotIn("hidden", states)
            self.assertIn("invisible", states)
            self.assertEqual(states["invisible"], LEGACY_VALUE)
            # the rest of the profile must survive untouched
            self.assertEqual(states["hovered"]["frame_rate_target"], 60)
            self.assertEqual(states["unfocused"]["frame_rate_target"], 30)
            self.assertEqual(states["abandoned"]["frame_rate_target"], 10)

    def test_dynamicfps_source_block_has_no_hidden_key(self):
        src = (ROOT / "launcher" / "fps_optimizer.py").read_text(encoding="utf-8")
        start = src.index("dynamicfps_cfg = {")
        end = src.index('_write_if_needed("dynamic_fps.json"', start)
        block = src[start:end]
        self.assertNotIn('"hidden"', block)
        self.assertIn('"invisible"', block)

    def test_no_shipped_module_writes_the_legacy_key(self):
        for rel in ("launcher/fps_optimizer.py", "launcher/engine.py", "launcher/ultra_perf.py"):
            src = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn('"hidden": {"frame_rate_target"', src, rel)


class TestLegacyMigration(unittest.TestCase):
    def test_migrates_legacy_hidden_key_and_preserves_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config"
            path = _write_states(cfg, {"hidden": dict(LEGACY_VALUE), "hovered": {"frame_rate_target": 60}})
            self.assertTrue(fps_optimizer.migrate_dynamic_fps_power_states(cfg))
            data = _read(path)
            states = data["states"]
            self.assertNotIn("hidden", states)
            self.assertEqual(states["invisible"], LEGACY_VALUE)
            self.assertEqual(states["hovered"]["frame_rate_target"], 60)
            self.assertTrue(data["enabled"])

    def test_migration_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config"
            path = _write_states(cfg, {"hidden": dict(LEGACY_VALUE)})
            self.assertTrue(fps_optimizer.migrate_dynamic_fps_power_states(cfg))
            first = path.read_bytes()
            self.assertFalse(fps_optimizer.migrate_dynamic_fps_power_states(cfg))
            self.assertEqual(path.read_bytes(), first)

    def test_migration_keeps_existing_invisible_when_both_keys_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config"
            path = _write_states(cfg, {"hidden": dict(LEGACY_VALUE), "invisible": {"frame_rate_target": 5}})
            self.assertTrue(fps_optimizer.migrate_dynamic_fps_power_states(cfg))
            states = _read(path)["states"]
            self.assertNotIn("hidden", states)
            self.assertEqual(states["invisible"], {"frame_rate_target": 5})

    def test_migration_is_safe_on_missing_corrupt_or_non_dict_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config"
            self.assertFalse(fps_optimizer.migrate_dynamic_fps_power_states(cfg))
            cfg.mkdir(parents=True, exist_ok=True)
            bad = cfg / "dynamic_fps.json"
            bad.write_text("{ not json", encoding="utf-8")
            self.assertFalse(fps_optimizer.migrate_dynamic_fps_power_states(cfg))
            self.assertEqual(bad.read_text(encoding="utf-8"), "{ not json")
            bad.write_text(json.dumps({"states": "nope"}), encoding="utf-8")
            self.assertFalse(fps_optimizer.migrate_dynamic_fps_power_states(cfg))
            bad.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
            self.assertFalse(fps_optimizer.migrate_dynamic_fps_power_states(cfg))

    def test_heal_path_migrates_legacy_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config"
            path = _write_states(cfg, {"hidden": dict(LEGACY_VALUE)})
            healed = fps_optimizer._heal_broken_mod_configs(cfg)
            self.assertIn("dynamic_fps.json", healed)
            self.assertNotIn("hidden", _read(path)["states"])
            self.assertEqual(_read(path)["states"]["invisible"], LEGACY_VALUE)


class TestPreLaunchHook(unittest.TestCase):
    def test_engine_runs_migration_before_launch(self):
        src = (ROOT / "launcher" / "engine.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(src.count("migrate_dynamic_fps_power_states"), 2)  # import + call
        start = src.index("def build_launch_command")
        next_def = src.find("\n    def ", start + 10)
        body = src[start : next_def if next_def != -1 else len(src)]
        self.assertIn("migrate_dynamic_fps_power_states(Path(game_dir) / \"config\")", body)
        # the hook must not depend on auto-tune being enabled
        self.assertLess(
            body.index("migrate_dynamic_fps_power_states"),
            body.index("optimization.auto_tune_options"),
        )


class TestCrashDoctorRule(unittest.TestCase):
    def test_detects_powerstate_hidden_pattern(self):
        diag = analyze_crash_log(CRASH_LOG, 4294967295)
        self.assertIsNotNone(diag)
        self.assertEqual(diag["action_id"], "heal_dynamic_fps")
        self.assertIn("Dynamic FPS", diag["title"])
        self.assertIn("INVISIBLE", diag["advice"])
        self.assertEqual(diag["exit_code"], 4294967295)

    def test_rule_matches_the_unsigned_exit_code_and_negative_one(self):
        for code in (4294967295, -1, 1):
            diag = analyze_crash_log(CRASH_LOG, code)
            self.assertIsNotNone(diag, code)
            self.assertEqual(diag["action_id"], "heal_dynamic_fps", code)

    def test_rule_wins_over_generic_rust_diagnosis(self):
        with patch("launcher.crash_doctor.rust_analyze_crash", return_value={"title": "Generic mod crash", "action_id": "open_console"}):
            diag = analyze_crash_log(CRASH_LOG, 4294967295)
        self.assertEqual(diag["action_id"], "heal_dynamic_fps")

    def test_other_crashes_still_use_their_own_rules(self):
        with patch("launcher.crash_doctor.rust_analyze_crash", return_value=None):
            diag = analyze_crash_log(["java.lang.OutOfMemoryError: Java heap space"], 1)
        self.assertEqual(diag["action_id"], "auto_ram")

    def test_zero_exit_code_returns_no_diagnosis(self):
        self.assertIsNone(analyze_crash_log(CRASH_LOG, 0))

    def test_rule_is_registered_first_in_crash_rules(self):
        from launcher.crash_doctor import CRASH_RULES

        self.assertIs(CRASH_RULES[0], DYNAMICFPS_STATE_RULE)


class TestRepairButtonIsWired(unittest.TestCase):
    def test_bridge_exposes_repair_method(self):
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertIn("def heal_dynamic_fps_config(self)", src)
        self.assertIn("migrate_dynamic_fps_power_states", src)

    def test_ui_handles_the_repair_action(self):
        src = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn('act === "heal_dynamic_fps"', src)
        self.assertIn("api().heal_dynamic_fps_config()", src)



    def test_migrate_dynamic_fps_respects_older_jar_version(self):
        from launcher.fps_optimizer import migrate_dynamic_fps_power_states
        with tempfile.TemporaryDirectory() as td:
            inst = Path(td)
            cfg_dir = inst / "config"
            mods_dir = inst / "mods"
            cfg_dir.mkdir(); mods_dir.mkdir()
            (mods_dir / "dynamic-fps-3.7.7+minecraft-1.20.1-fabric.jar").write_bytes(b"")
            f = cfg_dir / "dynamic_fps.json"
            f.write_text(json.dumps({"states": {"invisible": {"frame_rate_target": 1}}}), encoding="utf-8")
            self.assertTrue(migrate_dynamic_fps_power_states(cfg_dir))
            data = json.loads(f.read_text(encoding="utf-8"))
            self.assertIn("hidden", data["states"])
            self.assertNotIn("invisible", data["states"])
            self.assertFalse(migrate_dynamic_fps_power_states(cfg_dir))

    def test_migrate_dynamic_fps_respects_modern_jar_version(self):
        from launcher.fps_optimizer import migrate_dynamic_fps_power_states
        with tempfile.TemporaryDirectory() as td:
            inst = Path(td)
            cfg_dir = inst / "config"
            mods_dir = inst / "mods"
            cfg_dir.mkdir(); mods_dir.mkdir()
            (mods_dir / "dynamic-fps-3.11.11+minecraft-26.4-fabric.jar").write_bytes(b"")
            f = cfg_dir / "dynamic_fps.json"
            f.write_text(json.dumps({"states": {"hidden": {"frame_rate_target": 1}}}), encoding="utf-8")
            self.assertTrue(migrate_dynamic_fps_power_states(cfg_dir))
            data = json.loads(f.read_text(encoding="utf-8"))
            self.assertIn("invisible", data["states"])
            self.assertNotIn("hidden", data["states"])

if __name__ == "__main__":
    unittest.main()
