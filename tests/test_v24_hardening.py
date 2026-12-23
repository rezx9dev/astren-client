"""Verification tests for v2.4 Hardening, Crash Recovery, Redirect Security, and Speed Cache."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class TestV24Hardening(unittest.TestCase):
    def test_validate_https_url_blocks_unsafe_schemes_and_credentials(self) -> None:
        from launcher.validators import validate_https_url

        self.assertEqual(
            validate_https_url("https://github.com/rezx9dev/astren-client", {"github.com"}),
            "https://github.com/rezx9dev/astren-client",
        )
        for bad in (
            "http://github.com/rezx9dev/astren-client",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "https://user:pass@github.com/repo",
            "https://evil.example.com/payload.exe",
        ):
            with self.assertRaises(ValueError):
                validate_https_url(bad, {"github.com"})

    def test_validate_safe_filename_and_resolve_within_dir(self) -> None:
        from launcher.validators import resolve_within_dir, validate_safe_filename

        self.assertEqual(validate_safe_filename("sodium-0.6.jar"), "sodium-0.6.jar")
        for bad in ("../evil.jar", "a/b.jar", "a\\b.jar", "CON.jar", "bad\x00.jar", ""):
            with self.assertRaises(ValueError):
                validate_safe_filename(bad)

        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "mods"
            base.mkdir()
            inside = base / "lithium.jar"
            inside.write_bytes(b"ok")
            self.assertEqual(resolve_within_dir(base, "lithium.jar"), inside.resolve())
            with self.assertRaises(ValueError):
                resolve_within_dir(base, "../outside.jar")

            outside = Path(td) / "secret.txt"
            outside.write_text("secret", encoding="utf-8")
            link = base / "escape.jar"
            try:
                os.symlink(outside, link)
            except OSError:
                return
            with self.assertRaises(ValueError):
                resolve_within_dir(base, "escape.jar")

    def test_config_auto_recovers_from_last_known_good_on_corruption(self) -> None:
        from launcher.config import ConfigStore

        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            store = ConfigStore(cfg_path)
            store.update({"language": "ar", "ram_max_mb": 6144})
            self.assertTrue(cfg_path.with_suffix(".json.good").exists())

            # Simulate power-loss corruption of config.json
            cfg_path.write_text("{corrupted_json_truncated", encoding="utf-8")

            recovered = ConfigStore(cfg_path)
            self.assertEqual(recovered.get("language"), "ar")
            self.assertEqual(recovered.get("ram_max_mb"), 6144)

    def test_updater_redirect_whitelist(self) -> None:
        from launcher.updater import _is_allowed_redirect_url

        self.assertTrue(_is_allowed_redirect_url("https://objects.githubusercontent.com/github-production-release-asset/123"))
        self.assertTrue(_is_allowed_redirect_url("https://release-assets.githubusercontent.com/file.dmg"))
        self.assertFalse(_is_allowed_redirect_url("http://objects.githubusercontent.com/file.dmg"))
        self.assertFalse(_is_allowed_redirect_url("https://attacker.evil.com/file.exe"))

    def test_modrinth_search_in_memory_ttl_cache(self) -> None:
        from launcher import apis

        apis._MODRINTH_SEARCH_CACHE.clear()
        fake_resp = mock.MagicMock()
        fake_resp.json.return_value = {
            "total_hits": 1,
            "hits": [{"project_id": "AANobbMI", "slug": "sodium", "title": "Sodium", "project_type": "mod"}],
        }
        with mock.patch.object(apis.HTTP_SESSION, "get", return_value=fake_resp) as mget:
            r1 = apis.search_modrinth_modpacks(query="sodium", mc_version="1.21.4", loader="fabric", project_type="mod")
            r2 = apis.search_modrinth_modpacks(query="sodium", mc_version="1.21.4", loader="fabric", project_type="mod")
            self.assertEqual(r1["total"], 1)
            self.assertEqual(r2["total"], 1)
            self.assertEqual(mget.call_count, 1)

    def test_ultra_fps_and_borderless_configs(self) -> None:
        import json
        from launcher.platform_utils import is_linux
        from launcher.fps_optimizer import (
            apply_safe_game_optimizations,
            build_optimized_jvm_args,
            tune_performance_mod_configs,
        )

        jvm = build_optimized_jvm_args("obsidian_ultra", 21, 2048, 4096, mc_version="1.21.4")
        self.assertIn("-Dorg.lwjgl.opengl.Display.allowSoftwareOpenGL=false", jvm)
        self.assertNotIn("-XX:+UseAESIntrinsics", jvm)
        self.assertIn("-XX:+UseG1GC", jvm)

        with tempfile.TemporaryDirectory() as td:
            gdir = Path(td)
            apply_safe_game_optimizations(gdir, extreme=True)
            opts = (gdir / "options.txt").read_text(encoding="utf-8")
            self.assertIn("enableVsync:false", opts)
            self.assertIn("maxFps:260", opts)
            self.assertIn("entityShadows:false", opts)
            self.assertIn("biomeBlendRadius:0", opts)
            self.assertIn("mipmapLevels:0", opts)

            # Create fake mods dir with sodium & cubes-without-borders so configs are written
            mods = gdir / "mods"
            mods.mkdir()
            (mods / "sodium-0.6.jar").write_bytes(b"")
            (mods / "cubes-without-borders-3.0.jar").write_bytes(b"")
            tune_performance_mod_configs(gdir, gpu_class="dedicated_high")

            sod = json.loads((gdir / "config" / "sodium-options.json").read_text(encoding="utf-8"))
            self.assertEqual(sod["advanced"]["cpu_render_ahead_limit"], 3)
            self.assertEqual(sod["quality"]["biome_blend"], 0)
            self.assertFalse(sod["performance"]["use_no_error_gl_context"])

            cwb = json.loads((gdir / "config" / "cubes-without-borders.json").read_text(encoding="utf-8"))
            if is_linux():
                self.assertEqual(cwb["fullscreenType"], "FULLSCREEN")
                self.assertFalse(cwb["borderlessFullscreen"])
            else:
                self.assertEqual(cwb["fullscreenType"], "BORDERLESS")
                self.assertTrue(cwb["borderlessFullscreen"])

    def test_v23_crash_config_auto_healer_and_mod_quarantine(self) -> None:
        import json
        from launcher.engine import _quarantine_unstable_fps_mods
        from launcher.fps_optimizer import _heal_broken_mod_configs

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg = root / "config"
            cfg.mkdir()
            # Simulate broken v2.3 configs
            (cfg / "sodium-options.json").write_text(json.dumps({
                "performance": {"use_no_error_gl_context": True},
                "advanced": {"cpu_render_ahead_limit": 0, "use_persistent_mapping": True, "chunk_memory_allocator": "ASYNC"},
            }), encoding="utf-8")
            (cfg / "immediatelyfast.json").write_text(json.dumps({
                "experimental_disable_error_checking": True,
                "experimental_screen_batching": True,
                "experimental_sign_text_buffering": True,
            }), encoding="utf-8")
            (cfg / "modernfix-mixins.properties").write_text(
                "mixin.perf.dynamic_resources=true\nmixin.perf.clear_mixin_classinfo=true\n",
                encoding="utf-8",
            )

            healed = _heal_broken_mod_configs(cfg, gpu_class="integrated")
            self.assertIn("sodium-options.json", healed)
            self.assertIn("immediatelyfast.json", healed)
            self.assertIn("modernfix-mixins.properties", healed)

            sod = json.loads((cfg / "sodium-options.json").read_text(encoding="utf-8"))
            self.assertFalse(sod["performance"]["use_no_error_gl_context"])
            self.assertEqual(sod["advanced"]["cpu_render_ahead_limit"], 3)
            self.assertFalse(sod["advanced"]["use_persistent_mapping"])
            self.assertEqual(sod["advanced"]["chunk_memory_allocator"], "SWAP")

            imm = json.loads((cfg / "immediatelyfast.json").read_text(encoding="utf-8"))
            self.assertFalse(imm["experimental_disable_error_checking"])
            self.assertFalse(imm["experimental_screen_batching"])
            self.assertFalse(imm["experimental_sign_text_buffering"])

            # Simulate legacy v2.3 crash/cap mods in mods/
            mods = root / "mods"
            mods.mkdir()
            for name in ("sodium-0.6.jar", "exordium-1.2.jar", "nvidium-0.3.jar", "dynamic-fps-3.7.jar", "cull-leaves-3.4.jar"):
                (mods / name).write_bytes(b"jar")
            disabled = _quarantine_unstable_fps_mods(mods)
            self.assertEqual(len(disabled), 4)
            self.assertTrue((mods / "sodium-0.6.jar").exists())
            self.assertTrue((mods / "exordium-1.2.jar.disabled").exists())


if __name__ == "__main__":
    unittest.main()
