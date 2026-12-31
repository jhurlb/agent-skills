"""Offline fixtures only. Never use an installed ledger, live logs or NAS."""
import gzip
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import collect as c
import archive as store
import ledger as cli

TS='2025-02-03T04:05:06Z'
def line(k,**data):
    return json.dumps(dict(type=k,payload=data,timestamp=TS))+'\n'

class Test(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.h=Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ, HOME=str(self.h)))
        self.enterContext(patch.object(c.project_identity,"HOME",self.h))
        self.enterContext(patch.object(c.project_identity,"FILE",self.h/".config/project-registry/projects.json"))
        self.work=self.h/'sample'
        self.work.mkdir()
        self.p=self.h/'rollout-example.jsonl'
        self.cfg={'version':1,'projects':{'Example':[str(self.work)]}}
        self.reg=c.Registry(self.cfg)
        self.db=c.connect(self.h/'db')
        self.addCleanup(self.db.close)
        self.ctx=patch.object(c,'HOME',self.h)
        self.ctx.start()
        self.addCleanup(self.ctx.stop)
        self.hdr=line('session_meta',id='sample',cwd=str(self.work),base_instructions='PRIVATE')
        self.row=line('token_usage_record',thread_id='sample',response_id='reply',model='demo',
                      usage=dict(input_tokens=120,cached_input_tokens=90,output_tokens=20,reasoning_output_tokens=12))
        self.call=line('response_item',type='function_call',name='read',call_id='tool',arguments='PRIVATE')
        self.fd=os.open(self.h,store.DIR)
        self.addCleanup(os.close,self.fd)
    def ingest(self,raw,agent='codex'):
        self.p.write_text(raw)
        with self.db:
            c.ingest(self.db,self.reg,agent,self.p)
            self.reg.assign(self.db)
    def report(self):
        return cli.aggregate(self.db,self.cfg)['Example']
    def test_no_double_count_and_no_raw_content(self):
        self.ingest(self.hdr+self.row+self.row+self.call+self.call+line('event_msg',type='token_count',info={'total_tokens':3000}))
        r=self.report()
        self.assertEqual([r[x] for x in ('tokens','fresh_input','calls','reasoning_subset')],[140,30,1,12])
        self.assertNotIn('PRIVATE',' '.join(self.db.iterdump()))
        self.assertFalse(c.ingest(self.db,self.reg,'codex',self.p))
    def test_registry_alias_preserves_ledger_key(self):
        import extras
        self.ingest(self.hdr+self.row)
        registry=c.project_identity.FILE
        registry.parent.mkdir(parents=True,mode=0o700)
        rec=dict(id="prj-"+"a"*32,name="New Title!",aliases=["Previous"],media="Studio",
                 roots={"~/sample":c.project_identity.inspect_root(self.work)},retired=[],moves=[])
        registry.write_text(json.dumps(dict(version=1,revision=1,projects={"Example":rec},history=[])))
        registry.chmod(0o600)
        reg=c.Registry(self.cfg)
        self.assertEqual(reg.catalog.resolve("Previous"),"Example")
        self.assertEqual(reg.locate(str(self.work)),"Example")
        self.assertEqual(reg.media["Studio"],"Example")
        inventory=self.h/"Creative-Inventory/Transfer.csv"
        inventory.parent.mkdir()
        inventory.write_text("Verified NAS file,SHA-256,Switch time UTC,Bytes\n"
                             "/mnt/test/Creative/Studio/01-Concepts/image,hash,03 Feb 2025 04:05:06 UTC,12\n"
                             "/mnt/test/Creative/Studio/04-Review/temp,hash,03 Feb 2025 04:05:06 UTC,24\n")
        with patch.object(extras,"HOME",self.h):
            for _ in range(2):
                extras.offload(self.db,reg,{"mount":"/mnt/test"})
        self.assertEqual(self.db.execute("SELECT project,amount FROM events JOIN sessions USING(sid) "
                                         "WHERE kind='artifact'").fetchall(),[("Example",12)])
        self.work.rename(self.h/"elsewhere")
        self.work.mkdir()
        replaced=c.Registry(self.cfg)
        self.assertEqual(replaced.locate(str(self.work)),"")
        replaced.assign(self.db)
        self.assertEqual(self.report()["tokens"],140)

    def test_partial_append(self):
        self.ingest(self.hdr+self.row[:-8])
        self.assertEqual(cli.coverage(self.db)['tail'],1)
        with self.p.open('a') as f:
            f.write(self.row[-8:]+self.call)
        c.ingest(self.db,self.reg,'codex',self.p)
        self.assertEqual(self.report()['calls'],1)
        self.assertEqual(self.report()['tokens'],140)
    def test_child_history(self):
        self.ingest(self.hdr+self.row)
        self.p=self.h/'helper.jsonl'
        self.ingest(line('session_meta',id='child',parent_thread_id='sample',cwd='/tmp')+
                    self.row.replace('reply','inherited')+self.row.replace('sample','child').replace('reply','new'))
        self.assertEqual(self.report()['tokens'],280)
        self.assertEqual(self.report()['sessions'],2)
    def test_invalid_unassigned(self):
        self.ingest(self.hdr.replace(str(self.work),'/tmp')+'broken\n'+self.row)
        self.assertEqual(cli.status(self.db)['unassigned'],1)
        self.assertEqual(cli.status(self.db)['coverage']['invalid'],1)
        self.assertEqual(store.archive(self.db,self.fd)['records_verified'],0)
    def test_claude_cache_creation_and_stream(self):
        msg={'id':'reply','model':'demo','usage':dict(input_tokens=5,output_tokens=8,
          cache_read_input_tokens=20,cache_creation_input_tokens=10,
          cache_creation={'ephemeral_1h_input_tokens':7,'ephemeral_5m_input_tokens':3}),
          'content':[dict(type='tool_use',name='Read',id='call',input={'file_path':'PRIVATE'})]}
        row=json.dumps(dict(type='assistant',sessionId='test',timestamp=TS,cwd=str(self.work),message=msg))+'\n'
        self.ingest(row+row,'claude')
        self.assertEqual(self.report()['tokens'],43)
        self.assertEqual(self.report()['calls'],1)
        self.assertIsNone(self.report()['api_equivalent_usd'])
        self.assertNotIn('PRIVATE',' '.join(self.db.iterdump()))
    def test_archive_restore_repeat(self):
        self.ingest(self.hdr+self.row+self.call)
        self.assertEqual(store.archive(self.db,self.fd)['records_verified'],2)
        self.assertEqual(store.archive(self.db,self.fd)['records_verified'],0)
        self.db.execute("DELETE FROM synced")
        self.db.commit()
        store.archive(self.db,self.fd)
        self.assertEqual(len(list((self.h/'Example').glob('*.gz'))),1)
        with store.directory(self.fd,'Example') as project:
            self.assertEqual(len(os.listdir(project)),1)
        restored=c.connect(':memory:')
        self.addCleanup(restored.close)
        # Isolate the archive from fixture source files.
        base=self.h/'vault'
        base.mkdir()
        (self.h/'Example').rename(base/'Example')
        fd=os.open(base,store.DIR)
        self.addCleanup(os.close,fd)
        self.assertEqual(store.restore(restored,fd)['records'],2)
        self.assertEqual(cli.aggregate(restored,self.cfg)['Example'],self.report())
        next((base/'Example').glob('*.gz')).write_bytes(b'bad')
        self.assertRaises(ValueError,store.restore,restored,fd)
    def test_ambiguous_restore_stops(self):
        self.ingest(self.hdr+self.row)
        row=self.db.execute("SELECT agent,parent,role,root,e.* FROM sessions JOIN events e USING(sid)").fetchone()
        vault=self.h/"vault"
        vault.mkdir()
        base=os.open(vault,store.DIR)
        self.addCleanup(os.close,base)
        for project in ("Example","Other"):
            with store.directory(base,project,True) as fd:
                store.write(fd,store.encode(project,[row]))
        restored=c.connect(":memory:")
        self.addCleanup(restored.close)
        with self.assertRaisesRegex(ValueError,"Conflicting session"):
            store.restore(restored,base)
        self.assertEqual(restored.execute("SELECT project FROM sessions").fetchall(),[("Example",)])

    def test_kit_layout_stream_and_scope(self):
        import extras
        config=self.h/".config/offload-kit/config.json"
        config.parent.mkdir(mode=0o700,parents=True)
        media=dict(mount="/mnt/example",folder="Media",source="example.test:/studio")
        config.write_text(json.dumps(dict(projects={"Example":[]},media=media)))
        config.chmod(0o600)
        state=self.h/".local/state/offload-kit"
        state.mkdir(parents=True)
        with sqlite3.connect(state/"reuse.sqlite") as src:
            src.execute("CREATE TABLE outputs(scope,path,size,digest)")
            for source in (media["source"],"another.test:/studio"):
                scope=repr((media["mount"],source,media["folder"],"Example"))
                src.execute("INSERT INTO outputs VALUES (?,?,?,?)",
                            (scope,"/mnt/example/Media/Example/07-Packages/file",12,source))
        src.close()
        (state/"events.jsonl").write_text(json.dumps(dict(at=1730000000,event="start",workspace=str(self.work)))+"\n{")
        with patch.object(extras,"HOME",self.h):
            for _ in range(2):
                extras.offload(self.db,self.reg,None,"offload-kit")
            self.assertRaises(ValueError,extras.offload,self.db,self.reg,None,"other")
        self.assertEqual(self.db.execute("SELECT kind,amount FROM events ORDER BY kind").fetchall(),
                         [("artifact",12),("build",0)])

    def test_untrusted_mount_and_link(self):
        self.assertRaises(RuntimeError,store.verify,self.fd,str(self.h),"example.invalid:/bad")
        (self.h/'Example').symlink_to(self.work)
        self.ingest(self.hdr+self.row)
        self.assertRaises(OSError,store.archive,self.db,self.fd)
        self.assertEqual(cli.status(self.db)['pending'],1)
    def test_failed_verification_retains_pending(self):
        self.ingest(self.hdr+self.row)
        with patch.object(store,'read',side_effect=ValueError("bad")):
            self.assertRaises(ValueError,store.archive,self.db,self.fd)
        self.assertEqual(cli.status(self.db)['pending'],1)
    def test_wrong_owner_or_mode(self):
        (self.h/'Example').mkdir(mode=0o700)
        (self.h/'Example').chmod(0o755)
        self.ingest(self.hdr+self.row)
        self.assertRaises(RuntimeError,store.archive,self.db,self.fd)
    def test_scope_changes(self):
        self.ingest(self.hdr+self.row)
        store.archive(self.db,self.fd)
        self.reg.rules[c.digest('codex','sample')]='Other'
        self.assertRaises(ValueError,self.reg.assign,self.db)
    def test_local_invocation(self):
        env=dict(HOME=str(self.h),PATH='/usr/bin:/bin')
        args=[sys.executable,'-IB',ROOT/'install.py','--units']
        subprocess.run(args,env=env,check=True,capture_output=True)
        self.assertFalse((self.h/'.local').exists())
        subprocess.run(args+['--install'],env=env,check=True,capture_output=True)
        config=self.h/'.config/production-ledger/config.json'
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps(self.cfg))
        source=self.h/'.codex/sessions/rollout-demo.jsonl'
        source.parent.mkdir(parents=True)
        source.write_text(self.hdr+self.row)
        cmd=self.h/'.local/bin/production-ledger'
        for agent in ('.codex','.claude'):
            self.assertTrue((self.h/agent/'skills/production-ledger/SKILL.md').exists())
        for arg in ['collect','collect','export']:
            out=subprocess.check_output([cmd,arg],env=env,text=True)
        self.assertTrue((Path(json.loads(out)['directory'])/'usage.csv').exists())
        self.assertEqual(json.loads(subprocess.check_output([cmd,'report'],env=env))['Example']['tokens'],140)
        self.assertNotEqual(subprocess.run([cmd,'run'],env=env,capture_output=True).returncode,0)
    def test_duplicate_import_after_compression(self):
        try:
            from compression import zstd
        except ImportError:
            self.skipTest("Requires Python zstd")
        self.ingest(self.hdr+self.row)
        other=self.h/'next.jsonl.zst'
        other.write_bytes(zstd.compress(self.p.read_bytes()))
        c.ingest(self.db,self.reg,'codex',other)
        self.assertEqual(self.report()['tokens'],140)

if __name__=='__main__':
    unittest.main(verbosity=2)
