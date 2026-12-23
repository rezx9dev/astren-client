import json
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
from pathlib import Path
from unittest.mock import patch
from launcher.auth import AuthManager, DEFAULT_LIVE_CLIENT_ID
from launcher.config import ConfigStore
from launcher.engine import LauncherEngine

class ReleaseAuditTests(unittest.TestCase):
 def test_oauth_rejects_missing_wrong_state_and_wrong_origin(self):
  with tempfile.TemporaryDirectory() as tmp:
   cfg=ConfigStore(Path(tmp)/'config.json'); auth=AuthManager(cfg)
   info=auth.start_microsoft_login(DEFAULT_LIVE_CLIENT_ID,open_browser=False)
   state=urllib.parse.parse_qs(urllib.parse.urlparse(info['login_url']).query)['state'][0]
   self.assertTrue(state)
   with patch('launcher.auth.HTTP_SESSION.post') as post:
    for url in ('https://login.live.com/oauth20_desktop.srf?code=abc',
                'https://login.live.com/oauth20_desktop.srf?code=abc&state=wrong',
                'https://attacker.invalid/oauth20_desktop.srf?code=abc&state='+state):
     with self.assertRaises(ValueError): auth.finish_microsoft_login(url)
    post.assert_not_called()

 def test_oauth_azure_requires_state_even_manual(self):
  auth=AuthManager.__new__(AuthManager);auth._login_lock=threading.Lock()
  auth._pending_login={'auth_provider':'azure','state':'expected','redirect_uri':'http://127.0.0.1:28465/callback','event':threading.Event(),'result':{}}
  with patch('launcher.auth.HTTP_SESSION.post') as post:
   with self.assertRaisesRegex(ValueError,'state'): auth.finish_microsoft_login('http://127.0.0.1:28465/callback?code=abc')
   post.assert_not_called()

 def test_config_read_error_does_not_reset_or_replace(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'config.json';path.write_text('{"language":"ar"}')
   store=ConfigStore.__new__(ConfigStore);store._path=path
   with patch.object(Path,'read_text',side_effect=PermissionError('blocked')):
    with self.assertRaises(PermissionError): store._load()
   self.assertEqual(json.loads(path.read_text())['language'],'ar')
   self.assertFalse(path.with_suffix('.json.bak').exists())

 def test_existing_corrupt_config_backup_not_overwritten(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'config.json';path.write_text('{bad')
   old=path.with_suffix('.json.bak');old.write_text('previous backup')
   ConfigStore(path)
   self.assertEqual(old.read_text(),'previous backup')
   backups=list(path.parent.glob('config.json.*.bak'))
   self.assertEqual(len(backups),1);self.assertEqual(backups[0].read_text(),'{bad')

 def test_world_import_rejects_unsafe_and_invalid_archives_without_remnants(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp); game=root/'game'; game.mkdir()
   engine=LauncherEngine.__new__(LauncherEngine);engine._active_game_dir=lambda:game
   for entries in ({'../escape':'oops','world/level.dat':'data'}, {'not-a-world':'oops'}):
    archive=root/'incoming.zip'
    with zipfile.ZipFile(archive,'w') as z:
     for name,value in entries.items(): z.writestr(name,value)
    with self.assertRaises(ValueError): engine.import_world_zip(str(archive))
    self.assertFalse((root/'escape').exists())
    self.assertEqual(list((game/'saves').iterdir()),[])

 def test_python_game_integrity_checks_same_size_hash(self):
  import hashlib
  from launcher.game_installer import GameInstaller
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'lib.jar';p.write_bytes(b'bad!')
   item={'dest':str(p),'size':4,'sha1':hashlib.sha1(b'good').hexdigest()}
   installer=GameInstaller(Path(tmp),None,lambda *a:None,lambda *a:None)
   with patch('launcher.game_installer.rust_verify_files',return_value=None):
    self.assertEqual(installer._filter_missing([item],workers=2),[item])

 def test_failed_session_refresh_is_not_silently_ignored(self):
  with tempfile.TemporaryDirectory() as tmp:
   cfg=ConfigStore(Path(tmp)/'config.json');auth=AuthManager(cfg)
   cfg.set('accounts',[{'id':'official:1','type':'official','username':'Alex','uuid':'1',
                        'access_token':'old','refresh_token':'refresh','updated_at':0}])
   cfg.set('active_account_id','official:1')
   with patch.object(auth,'refresh_official_account',side_effect=OSError('offline')):
    with self.assertRaisesRegex(RuntimeError,'refresh Microsoft session'): auth.get_launch_credentials()

 def test_invalid_java_download_preserves_previous_runtime(self):
  import hashlib
  from launcher import java_manager as jm
  class Response:
   headers={}
   def __enter__(self): return self
   def __exit__(self,*args): return False
   def raise_for_status(self): pass
   def iter_content(self,chunk_size): yield b'broken'
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp); old=root/'java-21';old.mkdir();(old/'keep').write_text('old runtime')
   info={'filename':'java.zip','download_url':'https://example.invalid/java.zip',
         'size':6,'checksum':hashlib.sha256(b'valid!').hexdigest(),'release_name':'fake'}
   with patch.object(jm,'JAVA_DIR',root), patch.object(jm,'fetch_adoptium_binary_info',return_value=info), \
        patch.object(jm.HTTP_SESSION,'get',return_value=Response()), \
        patch('launcher.download_manager._curl_download_file',return_value=False):
    manager=jm.JavaManager(None)
    with self.assertRaisesRegex(RuntimeError,'verification'): manager.install_java_version(21)
   self.assertEqual((old/'keep').read_text(),'old runtime')

 def test_java_extract_failure_keeps_previous_runtime(self):
  import hashlib, io
  from launcher import java_manager as jm
  memory=io.BytesIO()
  with zipfile.ZipFile(memory,'w') as z: z.writestr('no-java-file','broken')
  data=memory.getvalue()
  class Response:
   headers={}
   def __enter__(self): return self
   def __exit__(self,*args): return False
   def raise_for_status(self): pass
   def iter_content(self,chunk_size): yield data
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);old=root/'java-21';old.mkdir();(old/'keep').write_text('old runtime')
   info={'filename':'java.zip','download_url':'https://example.invalid/java.zip',
         'size':len(data),'checksum':hashlib.sha256(data).hexdigest(),'release_name':'fake'}
   with patch.object(jm,'JAVA_DIR',root), patch.object(jm,'fetch_adoptium_binary_info',return_value=info), patch.object(jm.HTTP_SESSION,'get',return_value=Response()):
    manager=jm.JavaManager(None)
    with self.assertRaisesRegex(RuntimeError,'executable was not found'): manager.install_java_version(21)
   self.assertEqual((old/'keep').read_text(),'old runtime')

 def test_profile_import_is_staged_and_rejects_invalid_paths(self):
  from launcher import engine as eng
  class Config:
   def get(self,key,default=None): return default
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp); instances=root/'instances'; instances.mkdir(); path=root/'pack.zip'
   launcher=LauncherEngine.__new__(LauncherEngine); launcher._config=Config(); launcher._save_instance=lambda inst:None; launcher._log=lambda *a:None
   with zipfile.ZipFile(path,'w') as z:
    z.writestr('obsidian_profile.json',json.dumps({'name':'Test profile','loader':'fabric','mc_version':'1.20.1'}))
    z.writestr('mods/test.jar','good'); z.writestr('../escape','bad')
   with patch.object(eng,'INSTANCES_DIR',instances):
    with self.assertRaisesRegex(ValueError,'Unsafe profile'): launcher.import_profile_archive(str(path))
   self.assertFalse((root/'escape').exists())
   self.assertEqual(list(instances.iterdir()),[])
   with zipfile.ZipFile(path,'w') as z:
    z.writestr('obsidian_profile.json',json.dumps({'name':'Test profile','loader':'fabric','mc_version':'1.20.1'}))
    z.writestr('mods/test.jar','good')
   with patch.object(eng,'INSTANCES_DIR',instances): result=launcher.import_profile_archive(str(path))
   self.assertEqual((Path(result['instance']['game_dir'])/'mods/test.jar').read_text(),'good')

 def test_verified_java_install_replaces_previous_only_after_validation(self):
  import hashlib, io
  from launcher import java_manager as jm
  memory=io.BytesIO()
  with zipfile.ZipFile(memory,'w') as z: z.writestr('jdk/bin/java','binary')
  data=memory.getvalue()
  class Response:
   headers={}
   def __enter__(self): return self
   def __exit__(self,*args): return False
   def raise_for_status(self): pass
   def iter_content(self,chunk_size): yield data
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);old=root/'java-21';old.mkdir();(old/'old').write_text('old')
   info={'filename':'java.zip','download_url':'https://example.invalid/java.zip', 'size':len(data),'checksum':hashlib.sha256(data).hexdigest(),'release_name':'fake'}
   with patch.object(jm,'JAVA_DIR',root), patch.object(jm,'is_windows',return_value=False), \
        patch.object(jm,'fetch_adoptium_binary_info',return_value=info), patch.object(jm.HTTP_SESSION,'get',return_value=Response()), \
        patch.object(jm,'parse_java_major',return_value=21):
    manager=jm.JavaManager(None); result=manager.install_java_version(21)
   self.assertEqual(Path(result['path']).read_text(),'binary')
   self.assertFalse((old/'old').exists())

 def test_profile_backup_contains_worlds_and_never_overwrites(self):
  from launcher import engine as eng
  class Process:
   def poll(self): return None
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);game=root/'game';(game/'saves'/'MyWorld').mkdir(parents=True)
   (game/'saves'/'MyWorld'/'level.dat').write_text('world')
   (game/'resourcepacks').mkdir();(game/'resourcepacks'/'pack.zip').write_text('pack')
   launcher=LauncherEngine.__new__(LauncherEngine);launcher.get_active_instance=lambda:{'name':'Test','game_dir':str(game)};launcher._log=lambda *a:None
   launcher._active_process=Process()
   with patch.object(eng,'CACHE_DIR',root/'cache'):
    with self.assertRaisesRegex(RuntimeError,'Close Minecraft'): launcher.backup_active_instance()
    launcher._active_process=None
    first=launcher.backup_active_instance(); second=launcher.backup_active_instance()
   self.assertNotEqual(first['path'],second['path'])
   with zipfile.ZipFile(first['path']) as z:
    self.assertEqual(z.read('saves/MyWorld/level.dat'),b'world')
    self.assertIn('resourcepacks/pack.zip',z.namelist())

 def test_valid_live_oauth_state_reaches_token_exchange(self):
  import urllib.parse
  class Response:
   ok=True;status_code=200
   def json(self): return {'access_token':'ms-token','refresh_token':'refresh'}
  with tempfile.TemporaryDirectory() as tmp:
   cfg=ConfigStore(Path(tmp)/'config.json');auth=AuthManager(cfg)
   info=auth.start_microsoft_login(DEFAULT_LIVE_CLIENT_ID,open_browser=False)
   state=urllib.parse.parse_qs(urllib.parse.urlparse(info['login_url']).query)['state'][0]
   account={'id':'official:test','type':'official','username':'Alex','uuid':'test','access_token':'mc-token'}
   with patch('launcher.auth.HTTP_SESSION.post',return_value=Response()) as post, patch('launcher.auth._complete_xbox_minecraft_auth',return_value=account):
    result=auth.finish_microsoft_login(info['redirect_uri']+'?code=valid&state='+urllib.parse.quote(state))
   self.assertEqual(result['id'],'official:test');post.assert_called_once()
