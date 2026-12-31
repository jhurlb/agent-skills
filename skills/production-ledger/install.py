"""Install standalone code and links as the current user. Never enable collection implicitly."""
import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile

home=Path.home()
base=home/'.local/share/production-ledger'
src=Path(__file__).resolve().parent
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--install',action='store_true')
parser.add_argument('--agents',choices=('codex','claude','both','none'),default='both')
parser.add_argument('--units',action='store_true')
args=parser.parse_args()
if not os.getuid() or sys.version_info<(3,11):
    sys.exit("Use Python 3.11+ as your ordinary account")
os.umask(0o077)
targets=[home/'.local/bin/production-ledger']
if args.agents in ('both','codex'):
    targets.extend(home/x/'skills/production-ledger' for x in ('.agents','.codex'))
if args.agents in ('both','claude'):
    targets.append(home/'.claude/skills/production-ledger')
links={p:(base/'scripts/ledger.py' if p.parent.name=='bin' else base) for p in targets}
if args.units:
    for ext in ('.service','.timer'):
        n='production-ledger'+ext
        links[home/'.config/systemd/user'/n]=base/n
files=['SKILL.md','README.md','CHANGELOG.md','config.example.json','install.py','agents/openai.yaml',
       'production-ledger.service','production-ledger.timer','tests/check.py',
       *['scripts/'+n+'.py' for n in ['archive','collect','extras','ledger','project_identity']]]
if base.resolve()!=base:
    sys.exit("Runtime must be a direct local directory")
for name in files:
    f=base/name
    if (src/name).is_symlink() or not (src/name).is_file():
        sys.exit("Incomplete source")
    if base.exists() and (f.resolve()!=f or not f.is_file() or f.read_bytes()!=(src/name).read_bytes()):
        sys.exit("Different runtime found. Review upgrade instructions first.")
for p,q in links.items():
    if p.parent.resolve()!=p.parent or (os.path.lexists(p) and (not p.is_symlink() or p.readlink()!=q)):
        sys.exit("Conflicting path: "+str(p))
    print("Link",p,"to",q)
if not args.install:
    print("Preview only. No changes made.")
else:
    if not base.exists():
        base.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base.parent) as tmp:
            stage=Path(tmp)/'kit'
            for name in files:
                dst=stage/name
                dst.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(src/name,dst)
            (stage/'scripts/ledger.py').chmod(0o700)
            stage.rename(base)
    for p,q in links.items():
        if not p.is_symlink():
            p.parent.mkdir(parents=True,exist_ok=True)
            p.symlink_to(q)
    print("Installed user tools. No config, timer or data changes.")
