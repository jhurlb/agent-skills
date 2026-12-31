"""Offline tests. No real account settings, NAS, agents, credentials or remote operations."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SRC=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SRC))
import project_identity as identity

class RegistryTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.addCleanup(os.environ.__setitem__,"HOME",os.environ["HOME"])
        os.environ["HOME"]=str(self.home)
        self.bin=self.home/'.local/bin'
        self.env=dict(HOME=str(self.home),PATH=str(self.bin)+':/usr/bin:/bin',
                      GIT_CONFIG_GLOBAL='/dev/null',GIT_CONFIG_NOSYSTEM='1')
        self.file=self.home/'.config/project-registry/projects.json'
        self.root=self.home/'Projects/Before'
        self.new=self.root.with_name('After')
        self.root.mkdir(parents=True)
        for attr,value in [('HOME',self.home),('FILE',self.file)]:
            self.addCleanup(setattr,identity,attr,getattr(identity,attr))
            setattr(identity,attr,value)
        self.cmd(sys.executable,'-IB',SRC/'install.py','--install')
        for client in ('.agents','.claude','.codex'):
            self.assertTrue((self.home/client/'skills/project-registry/SKILL.md').is_file())
        self.git('init','-q')
        self.git('commit','-qm','test','--allow-empty')
        self.git('remote','add','origin','https://github.com/example/first.git')
        mock=self.bin/'gh'
        mock.write_text("""#!/bin/sh
case "$4" in
    repos/example/first|repos/example/second) echo '[73,"example/second",false]' ;;
    repos/example/fork) echo '[80,"example/fork",true]' ;;
    *) exit 1 ;;
esac
""")
        mock.chmod(0o700)
        self.cfg={'demo':['~/Projects/Before'],'other':[]}
        self.config('production-ledger',self.cfg)
        self.config('offload-kit',{'demo':[]})
        self.cli('init','--from-ledger','--from-offload','--apply')

    def cmd(self,*args,fail=False):
        r=subprocess.run(args,cwd=self.home,env=self.env,timeout=15,text=True,capture_output=True)
        self.assertEqual(r.returncode!=0,fail,(args,r.stderr,r.stdout))
        return r.stdout

    def git(self,*args,repo=None):
        self.cmd('/usr/bin/git','-c','user.name=Test','-c','user.email=test@example.invalid',
                 '-c','core.hooksPath=/dev/null','-C',repo or self.root,*args)

    def config(self,name,roots):
        p=self.home/'.config'/name/'config.json'
        p.parent.mkdir(mode=0o700,parents=True)
        p.write_text(json.dumps({'projects':roots}))
        p.chmod(0o600)

    def cli(self,*args,fail=False):
        out=self.cmd(self.bin/'project-registry',*args,fail=fail)
        return None if fail else json.loads(out)

    def test_display_alias_collision_and_revision(self):
        self.assertEqual(self.file.stat().st_mode&0o777,0o600)
        before=self.file.read_bytes()
        self.cli('rename','demo','New Title!')
        self.assertEqual(before,self.file.read_bytes())
        self.cli('rename','demo','New Title!','--apply','--if-revision','1')
        self.cli('alias','demo','OTHER','--apply',fail=True)
        self.cli('rename','demo','Again','--apply','--if-revision','1',fail=True)
        self.cli('alias','demo','../unsafe','--apply',fail=True)
        self.cli('alias','demo','Earlier','--apply')
        cat=identity.read()
        self.assertEqual(cat.for_media('new title!',{'demo'}),'demo')
        self.assertEqual(cat.resolve('Earlier'),'demo')
        self.assertRaises(ValueError,cat.for_media,'Earlier',{'demo','earlier'})
        self.assertRaises(ValueError,cat.for_media,'Earlier',set())
        self.assertEqual(self.cli('inspect','Earlier')['id'],self.cli('inspect','demo')['id'])
        self.cli('undo','3','--apply')
        self.cli('inspect','Earlier',fail=True)

    def test_move_pin_lease_and_undo(self):
        self.root.rename(self.new)
        self.assertEqual(self.cli('audit')['move_candidate'],[['demo','~/Projects/Before','~/Projects/After']])
        self.assertEqual(identity.read().routes(self.cfg)['demo'],[])
        pins={str(self.root)}
        self.assertTrue(identity.cache_hold(self.new,pins))
        db=self.home/'.local/state/offload/ledger.json'
        db.parent.mkdir(mode=0o700,parents=True)
        db.write_text('{"leases":{"build":{}}}')
        db.chmod(0o600)
        move=['move','demo',self.root,self.new,'--apply']
        self.cli(*move,fail=True)
        db.write_text('{"leases":{}}')
        self.cli(*move)
        self.assertTrue(identity.cache_hold(self.new,pins))
        self.assertFalse(identity.cache_hold(self.home/'Projects/Other',pins))
        self.assertEqual(identity.read().routes(self.cfg)['demo'],['~/Projects/After'])
        self.cli('undo','2','--apply',fail=True)
        self.new.rename(self.root)
        self.cli('undo','2','--apply')
        self.assertEqual(identity.read().routes(self.cfg),self.cfg)

    def test_reused_path_and_offline_copy(self):
        shutil.copytree(self.root,self.new)
        self.cli('move','demo',self.root,self.new,'--apply',fail=True)
        self.root.rename(self.home/'saved')
        self.cli('move','demo',self.root,self.new,'--apply',fail=True)
        self.root.mkdir()
        self.assertEqual(identity.read().routes(self.cfg)['demo'],[])
        self.assertTrue(identity.cache_hold(self.new,{str(self.root)}))
        self.assertTrue(self.cli('audit')['check_identity'])

    def test_github_redirect_fork_and_ambiguous_owner(self):
        self.cli('refresh','demo','--apply')
        self.assertEqual(self.cli('audit')['remote_redirects'][0][-1],'example/second')
        shutil.copytree(self.root,self.new)
        link=['link','demo',self.root,self.new,'--apply','--github']
        self.git('remote','set-url','origin','git@github.com:example/fork.git',repo=self.new)
        self.cli(*link,fail=True)
        self.git('remote','set-url','origin','git@github.com:example/second.git',repo=self.new)
        self.cli(*link)
        self.cli('undo','3','--apply')
        clone=self.home/'Projects/Third'
        shutil.copytree(self.root,clone)
        self.cli('add-root','other',clone,'--github','--apply')
        self.assertTrue(self.cli('audit')['shared_github_id'])
        self.cli(*link,fail=True)

    def test_lock_and_fail_closed(self):
        with (self.file.parent/'lock').open('a') as f:
            fcntl.flock(f,fcntl.LOCK_EX)
            self.cli('rename','demo','Name','--apply',fail=True)
        self.file.chmod(0o640)
        self.cli('list',fail=True)
        self.assertTrue(identity.cache_hold(self.root,[]))
        self.file.chmod(0o600)
        self.file.rename(self.home/'saved')
        self.assertRaises(ValueError,identity.read)
        self.cli('init','--apply',fail=True)
        self.assertTrue(identity.cache_hold(self.root,[]))

    def test_restore_and_unrelated_history(self):
        self.cli('refresh','demo','--apply')
        self.root.rename(self.new)
        shutil.copytree(self.new,self.root)
        self.cli('rebind','demo',self.root,'--apply',fail=True)
        self.cli('rebind','demo',self.root,'--github','--apply')
        self.assertEqual(identity.read().routes(self.cfg),self.cfg)
        self.git('checkout','--orphan','unrelated','-q',repo=self.new)
        self.git('commit','-qm','different','--allow-empty',repo=self.new)
        self.cli('link','demo',self.root,self.new,'--github','--apply',fail=True)

if __name__=='__main__':
    unittest.main(verbosity=2)
