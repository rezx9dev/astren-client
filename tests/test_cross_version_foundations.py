import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from launcher.game_installer import _rules_allow
from launcher.java_manager import _safe_extract_tar, JavaManager

class CrossVersionFoundations(unittest.TestCase):
    def test_library_rules_respect_os_arch_and_order(self):
        with patch('launcher.game_installer.platform.machine', return_value='aarch64'), patch('launcher.game_installer.platform.release', return_value='6.12'):
            self.assertFalse(_rules_allow([{'action':'allow', 'os':{'name':'linux', 'arch':'x86_64'}}], 'linux'))
            self.assertTrue(_rules_allow([{'action':'allow', 'os':{'name':'linux', 'arch':'aarch64'}}], 'linux'))
            self.assertFalse(_rules_allow([{'action':'allow'}, {'action':'disallow', 'os':{'name':'linux', 'version':'^6\\.'}}], 'linux'))
            self.assertFalse(_rules_allow([{'action':'allow', 'features':{'is_demo_user':True}}], 'linux'))
    def test_tar_blocks_sibling_prefix_and_external_symlink(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / 'jdk'; root.mkdir(); archive = Path(t) / 'java.tar'
            for name, link in [('../jdk-escape/file', None), ('link', '../../outside')]:
                with tarfile.open(archive, 'w') as tf:
                    item = tarfile.TarInfo(name)
                    if link is None:
                        item.size = 1; tf.addfile(item, io.BytesIO(b'x'))
                    else:
                        item.type = tarfile.SYMTYPE; item.linkname = link; tf.addfile(item)
                with self.assertRaises(RuntimeError): _safe_extract_tar(archive, root)
    def test_java_auto_installs_minimum_instead_of_using_old_runtime(self):
        class Config:
            def get(self, key, default=None): return default
        mgr = JavaManager(Config())
        mgr.detect_local_javas = lambda: [{'path':'/fake/java17', 'major':17}]
        mgr.install_java_version = lambda major: {'path':f'/fake/java{major}', 'major':major}
        self.assertEqual(mgr.resolve_java_for_launch('1.21.1'), ('/fake/java21',21))

    def test_forge_selection_does_not_reuse_neoforge(self):
        import json
        from launcher import engine as engine_module
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); versions = root / 'versions'; versions.mkdir()
            for ident in ('1.20.1-forge-47.4', '1.20.1-neoforge-47.5'):
                folder = versions / ident; folder.mkdir()
                (folder / f'{ident}.json').write_text(json.dumps({'inheritsFrom':'1.20.1'}))
            launcher = engine_module.LauncherEngine.__new__(engine_module.LauncherEngine)
            with patch.object(engine_module, 'MINECRAFT_DIR', root):
                self.assertEqual(launcher._find_installed_loader_version_id('1.20.1', 'forge'), '1.20.1-forge-47.4')
                self.assertEqual(launcher._find_installed_loader_version_id('1.20.1', 'neoforge'), '1.20.1-neoforge-47.5')

    def test_supported_target_matrix_is_only_eligibility(self):
        from launcher.engine import supports_obsidian_internal_mod
        for version in ('1.20', '1.20.1', '1.20.4', '1.20.6', '1.21', '1.21.1', '1.21.4', '26.1'):
            for loader in ('fabric', 'quilt', 'forge', 'neoforge'):
                self.assertTrue(supports_obsidian_internal_mod(version, loader), (version, loader))
        self.assertFalse(supports_obsidian_internal_mod('1.19.4', 'fabric'))
        self.assertFalse(supports_obsidian_internal_mod('1.21.4', 'vanilla'))
