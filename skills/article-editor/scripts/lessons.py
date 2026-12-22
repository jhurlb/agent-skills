"""Manage a small, private, reversible record of editorial corrections."""
import argparse, fcntl, hashlib, json, os, re, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from preflight import patterns,text_findings

ROOT=Path.home()/".local/state/article-editor"
FILE=ROOT/"lessons.json"
LIMIT=20

def guard(s):
    val=" ".join(s.split())
    if (not 6<=len(val)<=200 or any(text_findings(val,patterns())) or
        re.search(r"https?://|@|\d{5,}|[/\\]|[<>`]|(?:^|\s)~|(?:sk|pk)-\w{10}",val,re.I)):
        raise ValueError("Use a short, general condition, rule or check without identifiers, URLs, code or paths.")
    return val

def update(rows,args):
    if args.action=="add":
        row={k:guard(getattr(args,k)) for k in ("when","rule","check")}
        row["basis"]=args.basis
        row["id"]=hashlib.sha256(row["rule"].casefold().encode()).hexdigest()[:10]
        if any(x["id"]==row["id"] for x in rows):
            raise ValueError("Lesson already exists. Check active and retired entries.")
        row["active"]=True
        rows.append(row)
    else:
        row=next((r for r in rows if r['id']==args.id),None)
        if row is None:raise ValueError("No matching lesson ID")
        row["active"]=args.action=="restore"
    if sum(r['active'] for r in rows)>LIMIT:raise ValueError("Review and retire an older rule first.")
    if len(rows)>100:raise ValueError("Review private history before adding more lessons.")
    fd,tmp=tempfile.mkstemp(dir=ROOT)
    with os.fdopen(fd,"w") as out:
        json.dump(rows,out,indent=2)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp,FILE)
    print(args.action,row["id"])

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    opts=parser.add_subparsers(dest="action",required=True)
    opts.add_parser("list").add_argument("--all",action="store_true")
    add=opts.add_parser("add")
    add.add_argument("--basis",choices=["preference","accepted","verified"],required=True)
    for name in ["when","rule","check"]:add.add_argument("--"+name,required=True)
    for name in ["retire","restore"]:opts.add_parser(name).add_argument("id")
    args=parser.parse_args()
    os.umask(0o077)
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    if (ROOT.resolve()!=ROOT or ROOT.stat().st_uid!=os.getuid() or ROOT.stat().st_mode&0o077 or
        FILE.is_symlink() or (ROOT/'lock').is_symlink()):
        raise ValueError("Expected a private, local state directory")
    with (ROOT/'lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        rows=json.loads(FILE.read_text()) if FILE.exists() else []
        if args.action=='list':
            for row in rows:
                if row["active"] or args.all:
                    for k in ("rule","when","check"):guard(row[k])
                    print(json.dumps(row,ensure_ascii=False))
        else:update(rows,args)

if __name__=='__main__':
    try:main()
    except (ValueError,OSError,KeyError) as err:sys.exit(str(err))
