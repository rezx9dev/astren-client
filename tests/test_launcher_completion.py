import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from launcher.auth import AuthManager, offline_uuid
from launcher.config import ConfigStore
from launcher.engine import LauncherEngine
from app import _public_account, _public_config

class LauncherCompletionTests(unittest.TestCase):
 def test_offline_uuid_matches_minecraft_and_preserves_old_accounts(self):
  self.assertEqual(offline_uuid('Notch'), 'b50ad385-829d-3141-a216-7e7d7539ba7f')
  with tempfile.TemporaryDirectory() as tmp:
   cfg=ConfigStore(Path(tmp)/'config.json'); auth=AuthManager(cfg)
   cfg.set('accounts',[{'id':'cracked:notch','username':'Notch','type':'cracked','uuid':'legacy-id'}])
   self.assertEqual(auth.add_cracked_account('Notch')['uuid'], 'legacy-id')
   self.assertEqual(auth.add_cracked_account('NewPlayer')['uuid'], offline_uuid('NewPlayer'))

 def test_public_account_does_not_expose_auth_tokens(self):
  account={'id':'test','username':'Alex','access_token':'sensitive','refresh_token':'sensitive2'}
  cfg={'accounts':[account]}
  self.assertEqual(_public_account(account),{'id':'test','username':'Alex'})
  self.assertEqual(_public_config(cfg)['accounts'][0],{'id':'test','username':'Alex'})
  self.assertEqual(cfg['accounts'][0]['access_token'],'sensitive')

 def test_launch_guard_rejects_concurrent_preparations_and_unlocks(self):
  engine=LauncherEngine.__new__(LauncherEngine); engine._launch_lock=threading.Lock()
  started=threading.Event(); release=threading.Event(); results=[]
  def slow(*args): started.set(); release.wait(3); return {'pid':7}
  engine._launch_game_unlocked=slow
  worker=threading.Thread(target=lambda: results.append(engine.launch_game())); worker.start()
  try:
   self.assertTrue(started.wait(2))
   with self.assertRaisesRegex(RuntimeError,'already being prepared'): engine.launch_game()
  finally:
   release.set(); worker.join(3)
  self.assertEqual(results,[{'pid':7}])
  self.assertFalse(engine._launch_lock.locked())

 def test_neoforge_mod_does_not_convert_to_forge(self):
  with tempfile.TemporaryDirectory() as tmp:
   engine=LauncherEngine.__new__(LauncherEngine)
   instance={'id':'custom-test','source':'vanilla','loader':'vanilla','game_dir':tmp}
   engine.get_active_instance=lambda:instance
   engine._download_file=lambda *args:None
   engine._save_instance=lambda inst:None
   engine._log=lambda *args:None
   engine._progress=lambda *args:None
   result=engine.install_mod_file('id','Example','https://example.invalid/test.jar','test.jar',loader='neoforge')
   self.assertEqual(result['loader'],'neoforge')
   self.assertEqual(instance['loader'],'neoforge')

 def test_pinned_fabric_and_quilt_loader_are_used(self):
  from launcher.game_installer import GameInstaller
  import threading
  class Downloads:
   default_workers=2
   _session=None
   def get_cancel_event(self, task): return threading.Event()
   def check_cancelled(self, task): pass
   def update_task(self, *a, **kw): pass
  for kind in ('fabric','quilt'):
   with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp); engine=GameInstaller(root, Downloads(), lambda *a:None, lambda *a:None)
    engine.install_vanilla=lambda *a,**kw:'1.20.1'
    engine._filter_missing=lambda *a,**kw:[]
    calls=[]
    def fetch(url, **kwargs):
     calls.append(url)
     if url.endswith('/profile/json'): return {'id':kind+'-0.1.0-1.20.1','libraries':[]}
     return [{'loader':{'version':'0.2.0','stable':True}},{'loader':{'version':'0.1.0','stable':True}}]
    with patch('launcher.game_installer.resilient_fetch_json', side_effect=fetch):
     result=getattr(engine,'install_'+kind)('1.20.1','task',loader_version='0.1.0')
     self.assertEqual(result,kind+'-0.1.0-1.20.1')
     self.assertTrue(any('/0.1.0/profile/json' in url for url in calls))
     with self.assertRaises(ValueError): getattr(engine,'install_'+kind)('1.20.1','task',loader_version='missing')

 def test_version_catalog_does_not_fabricate_releases(self):
  import json
  from launcher import engine as eng
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp); folder=root/'versions'/'1.20.1'; folder.mkdir(parents=True)
   (folder/'1.20.1.json').write_text(json.dumps({'id':'1.20.1','type':'release'}))
   cfg=ConfigStore(root/'test-config.json')
   engine=LauncherEngine.__new__(LauncherEngine); engine._config=cfg
   engine._versions_cache=None; engine._versions_cache_ts=0
   with patch.object(eng,'MINECRAFT_DIR',root), patch.object(eng,'fetch_mojang_versions',side_effect=OSError('offline')):
    result=engine.get_versions(force_refresh=True)
   self.assertTrue(result['offline'])
   self.assertEqual([v['id'] for v in result['versions']],['1.20.1'])
   self.assertEqual(result['latest'],{})
   with patch.object(eng,'MINECRAFT_DIR',root), patch.object(eng,'fetch_mojang_versions',return_value={'latest':{'release':'1.21.4'},'versions':[{'id':'1.21.4'}]}):
    result=engine.get_versions(force_refresh=True)
   self.assertEqual([v['id'] for v in result['versions']],['1.21.4'])

 def test_modrinth_download_metadata_and_loaderless_query(self):
  from launcher import apis
  class Response:
   ok=True
   def json(self):
    return [{'id':'v1','project_id':'proj','version_number':'1.0','files':[{'url':'https://example.invalid/mod.jar','filename':'mod.jar','primary':True,'size':12,'hashes':{'sha1':'abc'}}]}]
  with patch.object(apis.HTTP_SESSION,'get',return_value=Response()) as get:
   result=apis.resolve_modrinth_latest_file('proj','1.20.1','')
  self.assertNotIn('loaders',get.call_args.kwargs['params'])
  self.assertEqual((result['sha1'],result['project_id'],result['version_id'],result['size']),('abc','proj','v1',12))

 def test_exact_modrinth_dependency_version_is_not_replaced_with_latest(self):
  from launcher import engine as eng
  class Config:
   def get(self,key,default=None): return default
  with tempfile.TemporaryDirectory() as tmp:
   launcher=LauncherEngine.__new__(LauncherEngine); launcher._config=Config()
   launcher.get_active_instance=lambda:{'mc_version':'1.20.1','loader':'fabric','game_dir':tmp}
   installed=[]
   launcher.install_mod_file=lambda *args,**kw: (installed.append((args,kw)) or {'title':'main'})
   launcher._record_mod_provenance=lambda *a,**kw:None
   launcher._log=lambda *a:None
   main={'filename':'main.jar','download_url':'https://example.invalid/main','dependencies':[{'dependency_type':'required','project_id':'dep','version_id':'exact-v1'}]}
   dep={'filename':'dep.jar','download_url':'https://example.invalid/dep','sha1':'hash','size':42}
   with patch.object(eng,'resolve_modrinth_latest_file',return_value=main) as latest, patch.object(eng,'resolve_modrinth_version_file',return_value=dep) as pinned:
    result=launcher.quick_install_modrinth_project('main','Main','mod','1.20.1','fabric')
   pinned.assert_called_once_with('exact-v1','1.20.1','fabric',api_key='')
   self.assertEqual(latest.call_count,1)
   self.assertEqual(installed[1][1]['sha1'],'hash')
   self.assertEqual(result['deps_failed'],[])
