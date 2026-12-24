"""Launch configuration must keep Shift GUI dormant under the FPS release lock."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from launcher import engine


class InGameLaunchTest(unittest.TestCase):
    def test_release_lock_keeps_shift_gui_dormant_even_with_legacy_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            obj = engine.LauncherEngine.__new__(engine.LauncherEngine)
            obj._auth = SimpleNamespace(get_launch_credentials=lambda: {"username": "Test", "uuid": "123", "token": "0"})
            obj._config = MagicMock()
            obj._config.get.side_effect = lambda key, default=None: True if key == "optimization.native_gui" else default
            obj._java = SimpleNamespace(resolve_java_for_launch=lambda version: ("java", 21))
            obj._skins = None
            obj.get_active_instance = lambda: {"id": "vanilla-latest"}
            obj.install_vanilla_or_loader = lambda *args, **kwargs: "1.21.4"
            obj._log = lambda *args, **kwargs: None
            opts = {}

            def make_command(version, directory, options):
                opts.update(options)
                return ["java"]

            lib = SimpleNamespace(command=SimpleNamespace(get_minecraft_command=make_command))
            with patch.object(engine, "MINECRAFT_DIR", Path(tmp)), patch.object(engine, "_mll", return_value=lib):
                plan = obj.build_launch_command("1.21.4", "vanilla")
            self.assertFalse(plan["native_gui"])
            self.assertFalse(plan["internal_mod_active"])
            self.assertNotIn("-Dobsidian.native_gui=true", opts["jvmArguments"])
            self.assertFalse(any(a.startswith("-javaagent:") for a in opts["jvmArguments"]))
            self.assertFalse((Path(tmp) / "mods" / "astrenclient-core-internal.jar").exists())
