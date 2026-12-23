import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from launcher.diagnostics import create_diagnostics

class DiagnosticsTests(unittest.TestCase):
 def test_bundle_redacts_known_secrets_and_excludes_chat(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp); app=root/'app';game=root/'game';(game/'config').mkdir(parents=True);app.mkdir()
   (game/'config'/'obsidian-shift-overlay-stderr.log').write_text('Bearer ABCDEFGHIJKLM\n')
   (app/'last_error.log').write_text('refresh_token: SECRET_REFRESH_999\n')
   (app/'diagnostics').mkdir(); (app/'diagnostics'/'startup.log').write_text('https://user:secret@packages.example/simple')
   cfg={'accounts':[{'username':'PrivatePlayer','access_token':'SECRET_ACCESS_111','refresh_token':'SECRET_REFRESH_999'}],
        'api_keys':{'custom_key':'API_SECRET_123'},'servers':[{'address':'private.example.net'}]}
   logs=[{'message':'PrivatePlayer joined private.example.net with SECRET_ACCESS_111 email abc@example.com IP 192.168.1.3'},
         {'message':'[CHAT] this is a private message'}]
   result=create_diagnostics(app,game,cfg,logs,'2.0','1.21.4','fabric')
   with zipfile.ZipFile(result) as z:
    text='\n'.join(z.read(name).decode() for name in z.namelist())
    self.assertIn('summary.json',z.namelist())
    for private in ('PrivatePlayer','private.example.net','SECRET_ACCESS_111','SECRET_REFRESH_999','ABCDEFGH','abc@example.com','192.168.1.3','private message','user:secret'):
     self.assertNotIn(private,text)
    self.assertEqual(json.loads(z.read('summary.json'))['loader'],'fabric')
    self.assertFalse(any('world' in n for n in z.namelist()))
 def test_two_exports_do_not_overwrite(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);one=create_diagnostics(root,root,{},[],'2');two=create_diagnostics(root,root,{},[],'2')
   self.assertNotEqual(one,two);self.assertTrue(one.is_file() and two.is_file())

class DownloadConcurrencyTests(unittest.TestCase):
 def test_overlapping_tasks_wait_and_cancel_cleanly(self):
  import threading
  from unittest.mock import patch
  from launcher.download_manager import DownloadManager, DownloadCancelledError
  manager=DownloadManager(); first=manager.create_task('one');second=manager.create_task('two')
  started=threading.Event();release=threading.Event();second_entered=threading.Event();results=[]
  def fake_run(task,items,*args):
   if task==first: started.set();release.wait(3)
   else: second_entered.set()
   return {'completed':1,'failed':0}
  def run(task):
   try: manager.download_batch_parallel(task,[{'url':'https://example.invalid/a','dest':'same-target'}])
   except Exception as exc: results.append(exc)
  with patch.object(manager,'_download_batch_parallel_reserved',side_effect=fake_run):
   t1=threading.Thread(target=run,args=(first,));t2=threading.Thread(target=run,args=(second,));t1.start()
   self.assertTrue(started.wait(2));t2.start()
   self.assertFalse(second_entered.wait(.25));manager.cancel_task(second);t2.join(2)
   self.assertFalse(t2.is_alive());self.assertTrue(any(isinstance(x,DownloadCancelledError) for x in results))
   release.set();t1.join(2)
  self.assertFalse(t1.is_alive());self.assertEqual(manager._reserved_destinations,set())

 def test_different_destinations_can_run_concurrently(self):
  import threading
  from unittest.mock import patch
  from launcher.download_manager import DownloadManager
  manager=DownloadManager();first=manager.create_task('one');second=manager.create_task('two')
  started=threading.Event();release=threading.Event();parallel=threading.Event()
  def fake_run(task,items,*args):
   if task==first: started.set();release.wait(3)
   else: parallel.set()
   return {'completed':1,'failed':0}
  def run(task,dest): manager.download_batch_parallel(task,[{'url':'https://example.invalid/a','dest':dest}])
  with patch.object(manager,'_download_batch_parallel_reserved',side_effect=fake_run):
   t1=threading.Thread(target=run,args=(first,'dest-one'));t2=threading.Thread(target=run,args=(second,'dest-two'))
   t1.start();self.assertTrue(started.wait(2));t2.start()
   try: self.assertTrue(parallel.wait(2))
   finally: release.set();t1.join(2);t2.join(2)
  self.assertEqual(manager._reserved_destinations,set())

 def test_failed_download_keeps_existing_file_and_cleans_partial(self):
  import threading
  from unittest.mock import patch
  from launcher import download_manager as dm
  class Response:
   status_code=200
   def iter_content(self,chunk_size):
    yield b'partial'
    raise OSError('connection reset')
   def close(self):pass
  with tempfile.TemporaryDirectory() as t:
   dest=Path(t)/'mod.jar';dest.write_bytes(b'original')
   manager=dm.DownloadManager();task=manager.create_task('mod')
   with patch.object(dm,'_ORIG_SESSION_REQUEST',return_value=Response()), patch.object(dm,'_curl_download_file',return_value=False), patch.object(dm,'_doh_resolve_ipv4',return_value=None):
    ok=manager._download_single_python(task,{'url':'https://example.invalid/file','dest':str(dest),'size':100},threading.Event())
   self.assertFalse(ok);self.assertEqual(dest.read_bytes(),b'original')
   self.assertFalse(dest.with_name(dest.name+'.part').exists())

 def test_cancelled_partial_download_never_replaces_existing_file(self):
  import threading
  from unittest.mock import patch
  from launcher import download_manager as dm
  stop=threading.Event()
  class Response:
   status_code=200
   def iter_content(self,chunk_size):
    yield b'first';stop.set();yield b'second'
   def close(self):pass
  with tempfile.TemporaryDirectory() as t:
   dest=Path(t)/'game.jar';dest.write_bytes(b'known-good')
   manager=dm.DownloadManager();task=manager.create_task('game')
   with patch.object(dm,'_ORIG_SESSION_REQUEST',return_value=Response()):
    ok=manager._download_single_python(task,{'url':'https://example.invalid/file','dest':str(dest),'size':100},stop)
   self.assertFalse(ok);self.assertEqual(dest.read_bytes(),b'known-good')
   self.assertFalse(dest.with_name(dest.name+'.part').exists())
