import hashlib
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from launcher import engine as eng
from launcher import download_manager as dm

class StubConfig:
    def __init__(self, instances=None):
        self.values = {'instances': instances or [], 'selected_instance_id': None}
    def get(self, name, default=None): return self.values.get(name, default)
    def set(self, name, value): self.values[name] = value

class PracticalTests(unittest.TestCase):
    def test_profile_name_collision_creates_separate_folder(self):
        with tempfile.TemporaryDirectory() as t, patch.object(eng, 'INSTANCES_DIR', Path(t) / 'instances'):
            obj = eng.LauncherEngine.__new__(eng.LauncherEngine)
            obj._config = StubConfig()
            first = obj.create_instance('My Profile', '1.21.4', 'fabric')
            (Path(first['game_dir']) / 'marker').write_text('original')
            second = obj.create_instance('My Profile', '1.21.4', 'fabric')
            self.assertNotEqual(first['id'], second['id'])
            self.assertNotEqual(first['game_dir'], second['game_dir'])
            self.assertEqual((Path(first['game_dir']) / 'marker').read_text(), 'original')

    def test_profile_deletion_cannot_escape_managed_root(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / 'instances'; root.mkdir()
            outside = Path(t) / 'instances-backup'; outside.mkdir()
            (outside / 'important').write_text('keep')
            obj = eng.LauncherEngine.__new__(eng.LauncherEngine)
            obj._config = StubConfig([{'id': 'foreign', 'game_dir': str(outside)}])
            with patch.object(eng, 'INSTANCES_DIR', root): obj.delete_instance('foreign')
            self.assertEqual((outside / 'important').read_text(), 'keep')

    def test_download_validation_checks_both_size_and_hash(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / 'file'; f.write_bytes(b'12345')
            info = {'dest': str(f), 'size': 5, 'sha1': hashlib.sha1(b'12345').hexdigest()}
            self.assertTrue(dm._download_matches(info))
            self.assertFalse(dm._download_matches({**info, 'size': 7}))
            self.assertFalse(dm._download_matches({**info, 'sha1': '0' * 40}))
            f.write_bytes(b'')
            self.assertFalse(dm._download_matches({'dest': str(f)}))

    def test_truncated_http_download_is_never_promoted(self):
        class Response:
            status_code = 200
            def iter_content(self, chunk_size): yield b'short'
            def close(self): pass
        with tempfile.TemporaryDirectory() as t:
            obj = dm.DownloadManager.__new__(dm.DownloadManager)
            obj._session = object()
            obj._register_response = lambda *args: None
            obj._unregister_response = lambda *args: None
            dest = Path(t) / 'download'
            with patch.object(dm, '_ORIG_SESSION_REQUEST', return_value=Response()), \
                 patch.object(dm, '_curl_download_file', return_value=False), \
                 patch.object(dm, '_doh_resolve_ipv4', return_value=None):
                ok = obj._download_single_python('task', {'url': 'https://example.invalid/file', 'dest': str(dest), 'size': 100}, threading.Event())
            self.assertFalse(ok)
            self.assertFalse(dest.exists())

    def test_existing_file_import_not_overwritten(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); src = root / 'example.jar'
            with zipfile.ZipFile(src, 'w') as z: z.writestr('fabric.mod.json', '{}')
            mods = root / 'game' / 'mods'; mods.mkdir(parents=True)
            old = mods / src.name; old.write_bytes(b'keep')
            obj = eng.LauncherEngine.__new__(eng.LauncherEngine)
            obj._active_game_dir = lambda: root / 'game'
            with self.assertRaises(FileExistsError): obj.import_mod_file(str(src))
            self.assertEqual(old.read_bytes(), b'keep')

    def test_native_success_does_not_trust_corrupted_file(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            good = root / 'good'; good.write_bytes(b'good')
            bad = root / 'bad'; bad.write_bytes(b'bad')
            items = [
                {'url': 'https://example.invalid/a', 'dest': str(good), 'size': 4},
                {'url': 'https://example.invalid/b', 'dest': str(bad), 'size': 4},
            ]
            obj = dm.DownloadManager.__new__(dm.DownloadManager)
            obj._default_workers = 2
            obj._lock = threading.Lock(); obj._active_procs = {}
            obj._destinations_condition = threading.Condition(); obj._reserved_destinations = set()
            obj.get_cancel_event = lambda _: threading.Event()
            obj.update_task = lambda *args, **kwargs: None
            recovered = []
            def recover(_task, item, _cancel, on_bytes):
                recovered.append(item['dest']); Path(item['dest']).write_bytes(b'good'); on_bytes(4); return True
            obj._download_single_python = recover
            with patch.object(dm, 'rust_download_batch', return_value={'failed': 0, 'completed': 2}):
                result = obj.download_batch_parallel('task', items)
            self.assertEqual(recovered, [str(bad)])
            self.assertEqual((result['completed'], result['failed'], result['total']), (2, 0, 2))

    def test_bad_numeric_setting_does_not_reset_other_config(self):
        import json
        from launcher.config import ConfigStore
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / 'config.json'
            path.write_text(json.dumps({'java': {'ram_mb': 'broken'}, 'language': 'ar'}))
            store = ConfigStore(path=path)
            self.assertEqual(store.get('language'), 'ar')
            self.assertGreaterEqual(store.get('java.ram_mb'), 512)
            self.assertFalse(path.with_suffix('.json.bak').exists())

    def test_failed_save_does_not_change_live_settings(self):
        from launcher.config import ConfigStore
        with tempfile.TemporaryDirectory() as t:
            store = ConfigStore(path=Path(t) / 'config.json')
            previous = store.get('language')
            with patch.object(store, '_write_atomic', side_effect=OSError('disk full')):
                with self.assertRaises(OSError): store.set('language', 'ar' if previous != 'ar' else 'en')
            self.assertEqual(store.get('language'), previous)

    def test_conflicting_download_destinations_are_rejected(self):
        obj = dm.DownloadManager.__new__(dm.DownloadManager)
        obj._default_workers = 2
        obj._destinations_condition = threading.Condition(); obj._reserved_destinations = set()
        obj.get_cancel_event = lambda _: threading.Event()
        with self.assertRaisesRegex(ValueError, 'Conflicting downloads'):
            obj.download_batch_parallel('t', [
                {'url': 'https://example.invalid/a', 'dest': '/tmp/same', 'size': 10},
                {'url': 'https://example.invalid/b', 'dest': '/tmp/same', 'size': 20},
            ])

    def test_loader_library_failure_is_reported(self):
        import json
        from launcher import game_installer as gi
        class Downloads:
            default_workers = 2
            def download_batch_parallel(self, *args, **kwargs): return {'failed': 1}
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); ver = root / 'versions' / 'test'
            ver.mkdir(parents=True); (ver / 'test.json').write_text(json.dumps({'libraries': []}))
            obj = gi.GameInstaller(root, Downloads(), lambda *a: None, lambda *a: None)
            obj._filter_missing = lambda *args, **kwargs: [{'dest': str(root / 'missing.jar')}]
            with self.assertRaisesRegex(RuntimeError, 'Could not download all libraries'):
                obj.verify_version_json_libraries('test', 'task')

if __name__ == '__main__': unittest.main()
