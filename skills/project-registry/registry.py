#!/usr/bin/python3 -IB
"""Manage account-local project identities. Never move data, touch Git refs or edit an archive."""
import argparse
from collections import defaultdict
import contextlib
import copy
from datetime import datetime,timezone
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import project_identity as identity
from project_identity import Catalog, FILE, HOME, LABEL, git, inspect_root, path, require

SLUG = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+")
def short(p):
    p=Path(p).expanduser()
    require(p.is_absolute() and p.is_relative_to(HOME) and p.resolve()==p, "use a direct path below home")
    raw="~/"+str(p.relative_to(HOME))
    path(raw)
    return raw

def github(slug,cache):
    require(SLUG.fullmatch(slug),"invalid GitHub repository")
    if slug not in cache:
        item=None
        try:
            r=subprocess.run(["gh","api","--hostname","github.com","repos/"+slug,"--jq","[.id,.full_name,.fork]"],
                             capture_output=True,text=True,timeout=15)
            if r.returncode==0:
                rid,name,fork=json.loads(r.stdout)
                if type(rid)==int and rid>0 and SLUG.fullmatch(name) and type(fork)==bool:
                    item=[rid,name,fork]
        except (OSError,ValueError,TypeError,subprocess.TimeoutExpired):
            pass
        cache[slug]=item
    return cache[slug]

def anchor_matches(old,p):
    sha=old.get("anchor","")
    return bool(re.fullmatch("[0-9a-f]{40,64}",sha) and
                git(p,"merge-base","--is-ancestor",sha,"HEAD").returncode==0)

def same(old,new,p,online,cache):
    if not old or not new or bool(old.get("git"))!=bool(new.get("git")):
        return False
    identical=old.get("directory")==new.get("directory") and old.get("directory") is not None
    if not old.get("git"):
        return False
    if online:
        if not new.get("origin"):return False
        match=github(new["origin"],cache)
        if not match or not old.get("github") or old["github"][0]!=match[0]:
            return False
        new["github"]=match
        return anchor_matches(old,p)
    if (not identical or old.get("git_entry")!=new.get("git_entry")
            or old.get("origin")!=new.get("origin") or not anchor_matches(old,p)):
        return False
    if "github" in old: new["github"]=old["github"]
    return True

def project(name,media=None):
    return dict(id="prj-"+secrets.token_hex(16),name=name,aliases=[],media=media,roots={},retired=[],moves=[])

def gather(config,media):
    rows={}
    for key,roots in config.items():
        require(LABEL.fullmatch(key) and isinstance(roots,list),"bad project config")
        rec=rows[key]=project(key,key if key in media else None)
        for raw in roots:
            p=Path(raw).expanduser()
            rec["roots"][short(p)]=inspect_root(p)
    return {"version":1,"revision":1,"projects":rows,"history":[]}

def scan(base):
    skip={".git","target","node_modules",".venv","venv","vendor","dist","build",".cache"}
    if not base.is_dir() or base.resolve()!=base:
        return
    for current,dirs,files in os.walk(base,followlinks=False):
        p=Path(current)
        if ".git" in dirs or ".git" in files:
            yield p
            dirs.clear()
        elif len(p.relative_to(base).parts)>=5:
            dirs.clear()
        else:
            dirs[:]=sorted(d for d in dirs if d not in skip and not d.startswith("."))

def audit(cat,base=None,online=False):
    result=defaultdict(list)
    by_remote=defaultdict(set)
    by_id=defaultdict(set)
    by_directory=defaultdict(set)
    cache={}
    present=0
    for key,rec in sorted(cat.projects.items()):
        for raw,old in rec["roots"].items():
            p=path(raw)
            if old.get("origin"):by_remote[old["origin"]].add(key)
            if old.get("github"):
                rid,slug,_=old["github"]
                by_id[rid].add(key)
                by_remote[slug.lower()].add(key)
                if old.get("origin")!=slug.lower():
                    result["remote_redirects"].append([key,raw,slug])
            if old.get("directory"):by_directory[tuple(old["directory"])].add(key)
            meta=inspect_root(p)
            if not meta:
                result["missing"].append([key,raw])
                continue
            present+=1
            if not identity.current(p,old) or meta.get("origin")!=old.get("origin"):
                result["check_identity"].append([key,raw])
            if meta.get("origin") and online:
                info=github(meta["origin"],cache)
                if not info:
                    result["github_unavailable"].append([key,raw])
                elif old.get("github") and info[0]!=old["github"][0]:
                    result["different_repository"].append([key,raw])
                elif old.get("github")!=info:
                    result["refresh_candidate"].append([key,raw,info[1]])
            elif meta.get("origin") and not old.get("github"):
                result["github_unverified"].append([key,raw])
    for rid,keys in by_id.items():
        if len(keys)>1:result["shared_github_id"].append([rid,sorted(keys)])
    if base:
        for p in scan(base):
            if p in cat.roots: continue
            candidate=inspect_root(p)
            keys=set(by_directory.get(tuple(candidate.get("directory",())),()))
            if candidate.get("origin"):
                keys.update(by_remote.get(candidate["origin"],()))
                if online:
                    found=github(candidate["origin"],cache)
                    if found: keys.update(by_id.get(found[0],()))
            if not keys:continue
            parent=next((cat.roots[q] for q in p.parents if q in cat.roots),None)
            if parent and keys=={parent}:
                result["covered_worktrees"].append(short(p))
                continue
            if len(keys)!=1:
                result["ambiguous"].append([short(p),sorted(keys)])
                continue
            key=next(iter(keys))
            options=[s for s,m in cat.projects[key]["roots"].items()
                     if not path(s).exists() and same(m,candidate,p,online,cache)]
            if len(options)==1:
                result["move_candidate"].append([key,options[0],short(p)])
            else:
                result["check_checkout"].append([key,short(p)])
    return {"projects":len(cat.projects),"revision":cat.data["revision"],"present_roots":present,
            "media_labels":len(cat.media),"retired_paths":[short(p) for p in cat.retired],**result}

@contextlib.contextmanager
def locks():
    with contextlib.ExitStack() as stack:
        for p in [FILE.parent/"lock",*(HOME/".local/state"/n/"lock" for n in
                    ("production-ledger","offload","offload-kit"))]:
            if p.parent!=FILE.parent and not p.exists():continue
            require(p.resolve()==p,"unsafe lock")
            fd=os.open(p,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
            stack.callback(os.close,fd)
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield

def save(data,initial=False):
    Catalog(data)
    body=(json.dumps(data,indent=2,ensure_ascii=False)+"\n").encode()
    require(len(body)<16*1024**2,"history exceeds registry size limit")
    require(FILE.parent.resolve()==FILE.parent and not FILE.parent.stat().st_mode&0o077
            and FILE.parent.stat().st_uid==os.getuid(),"unsafe directory")
    with tempfile.NamedTemporaryFile(dir=FILE.parent,delete=False) as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    try:
        if initial:
            os.link(f.name,FILE)
        else:
            os.replace(f.name,FILE)
        if not os.path.lexists(FILE.parent/"enabled"):
            (FILE.parent/"enabled").touch(mode=0o600,exist_ok=False)
        fd=os.open(FILE.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:
        Path(f.name).unlink(missing_ok=True)

def check_busy():
    for folder in ("offload","offload-kit"):
        ledger=HOME/".local/state"/folder/"ledger.json"
        if ledger.exists():
            require(not identity.private(ledger).get("leases"),"active build reservations, wait for builds to finish")

def apply_change(cat,a):
    data=copy.deepcopy(cat.data)
    cmd=a.command
    if cmd=="undo":
        require(data["history"],"nothing to undo")
        last=data["history"][-1]
        require(a.revision==data["revision"] and last["action"] not in ("undo","register"),"review the latest reversible change")
        key=last["key"]
    else:
        key=cat.resolve(a.project)
        if cmd=="register":
            require(key is None and LABEL.fullmatch(a.project),"choose a new stable key")
            key=a.project
        else:
            require(key is not None,"unknown project")
    before=copy.deepcopy(data["projects"].get(key))
    rec=data["projects"].get(key)
    if cmd=="register":
        require(a.media is None or LABEL.fullmatch(a.media),"invalid media label")
        rec=data["projects"][key]=project(a.name or key,a.media)
    if cmd=="rename":
        if a.value!=rec["name"]:
            if rec["name"] not in rec["aliases"]:rec["aliases"].append(rec["name"])
            rec["name"]=a.value
    elif cmd=="alias":
        if a.value not in rec["aliases"]:rec["aliases"].append(a.value)
    elif cmd=="bind-media":
        require(rec["media"] is None and LABEL.fullmatch(a.value),"existing media roots require a separate migration")
        rec["media"]=a.value
    elif cmd=="rebind":
        check_busy()
        raw=short(a.destination)
        old=rec["roots"].get(raw)
        meta=inspect_root(path(raw))
        require(old and meta and not identity.current(path(raw),old),"only a displaced checkout can be rebound")
        require(a.github and same(old,meta,path(raw),True,{}),"verify original ID and ancestry with --github")
        if not old.get("ledger",True):meta["ledger"]=False
        rec["roots"][raw]=meta
    elif cmd=="refresh":
        cache={}
        for raw,old in rec["roots"].items():
            new=inspect_root(path(raw))
            if not new.get("origin"):continue
            info=github(new["origin"],cache)
            require(info,"cannot verify GitHub identity")
            require(old.get("github",[info[0]])[0]==info[0],"GitHub identity changed")
            require(old.get("directory")==new["directory"] and old.get("git_entry")==new.get("git_entry") and anchor_matches(old,path(raw)),"checkout identity changed")
            require(old.get("github") or new["origin"]==old.get("origin"),"verify original remote first")
            old.update(origin=new["origin"],github=info)
    elif cmd in ("move","link","add-root"):
        check_busy()
        raw=short(a.destination)
        p=path(raw)
        meta=inspect_root(p)
        require(meta and p not in cat.roots and p not in cat.retired,"destination missing or already reserved")
        require(not any((p.is_relative_to(r) or r.is_relative_to(p)) and owner!=key
                        for r,owner in {**cat.roots,**cat.retired}.items()),"overlaps another project")
        if cmd=="add-root":
            require(not rec["roots"],"use link for another checkout")
            if a.github and meta.get("origin"):
                meta["github"]=github(meta["origin"],{})
                require(meta["github"],"cannot verify GitHub identity")
        else:
            prior=short(a.source)
            old=rec["roots"].get(prior)
            require(old and same(old,meta,p,a.github,{}),"cannot verify identity or ancestry, possible fork")
            if not old.get("ledger",True):
                meta["ledger"]=False
            if a.github:
                owners=[k for k,r in cat.projects.items() if any(v.get("github") and
                        v["github"][0]==meta["github"][0] for v in r["roots"].values())]
                require(owners==[key],"shared repository needs manual project review")
            if cmd=="move":
                require(not os.path.lexists(path(prior)),"original workspace still present")
                del rec["roots"][prior]
                rec["retired"].append(prior)
                rec["moves"].append([prior,raw])
            else:
                require(path(prior).is_dir() and a.github and meta.get("github"),"link needs a verified checkout and --github")
                require(identity.current(path(prior),old),"source checkout changed")
        rec["roots"][raw]=meta
    elif cmd=="undo":
        check_busy()
        restored=last["before"]
        for raw in restored["roots"].keys()-rec["roots"].keys():
            require(same(restored["roots"][raw],inspect_root(path(raw)),path(raw),False,{}),
                    "return the original checkout before undoing this move")
        if last["action"]=="move":
            require(all(not os.path.lexists(path(p)) for p in rec["roots"].keys()-restored["roots"].keys()),
                    "moved path still exists")
        rec=data["projects"][key]=restored
    require(rec!=before,"no change")
    data["revision"]+=1
    data["history"].append({"action":cmd,"key":key,"before":before,
                            "at":datetime.now(timezone.utc).isoformat(timespec="seconds")})
    Catalog(data)
    return data,dict(operation=cmd,revision=data["revision"],project=key,before=before,after=rec,applied=a.apply)

def main():
    os.umask(0o077)
    require(os.getuid()!=0,"run as your ordinary account")
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    for name in ("init","register","list","inspect","audit","repair","rename","alias","bind-media",
                 "refresh","rebind","add-root","move","link","undo","history"):
        s=sub.add_parser(name)
        if name in ("audit","repair"):
            s.add_argument("--scan",default="~/Projects")
            s.add_argument("--github",action="store_true")
            s.add_argument("--dry-run",action="store_true",help="Read-only, also the default")
        elif name not in ("list","history"):
            if name=="init":
                s.add_argument("--from-ledger",action="store_true")
                s.add_argument("--from-offload",action="store_true")
            elif name=="undo":s.add_argument("revision",type=int)
            else:s.add_argument("project")
            if name=="register":
                s.add_argument("--name")
                s.add_argument("--media",type=str)
            if name in ("rename","alias","bind-media"):s.add_argument("value")
            if name in ("move","link"):s.add_argument("source")
            if name in ("move","link","add-root","rebind"):
                s.add_argument("destination")
                s.add_argument("--github",action="store_true")
            if name!="inspect":
                s.add_argument("--apply",action="store_true",help="Commit the metadata change")
                s.add_argument("--if-revision",type=int)
    a=p.parse_args()
    if a.command=="init":
        require(not os.path.lexists(FILE) and not os.path.lexists(FILE.parent/"enabled"),"registry exists or needs recovery")
        roots={}
        labels=set()
        if a.from_ledger:roots.update(identity.private(HOME/".config/production-ledger/config.json")["projects"])
        ledger_keys=set(roots)
        if a.from_offload:
            off=identity.private(HOME/".config/offload-kit/config.json")["projects"]
            labels.update(off)
            for key,paths in off.items():
                roots.setdefault(key,paths)
        data=gather(roots,labels)
        for key in labels-ledger_keys:
            for meta in data["projects"][key]["roots"].values():
                if meta:meta["ledger"]=False
        Catalog(data)
        if a.apply:
            FILE.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with locks():save(data,True)
        return dict(applied=a.apply,projects=len(roots),revision=1)
    cat=identity.read(True)
    if a.command=="list":
        return [dict(key=k,id=r["id"],name=r["name"],media=r["media"]) for k,r in sorted(cat.projects.items())]
    if a.command=="inspect":
        key=cat.resolve(a.project)
        require(key is not None,"unknown project")
        return dict(key=key,revision=cat.data["revision"],**cat.projects[key])
    if a.command=="history":return cat.data["history"]
    if a.command in ("audit","repair"):
        base=Path(a.scan).expanduser()
        require(base.is_absolute() and base.is_relative_to(HOME) and base.resolve()==base and base!=HOME,
                "choose a direct scan folder below home")
        return audit(cat,base,a.github)
    if not a.apply:return apply_change(cat,a)[1]
    with locks():
        current=identity.read(True)
        require(current.data==cat.data and a.if_revision in (None,current.data["revision"]),"stale revision")
        data,result=apply_change(current,a)
        save(data)
        return result

if __name__=="__main__":
    try:
        print(json.dumps(main(),indent=2,ensure_ascii=False))
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        sys.exit("Stopped. "+str(exc))
