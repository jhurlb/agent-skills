"""Optional local commit, build and artifact metadata. Never run code from projects."""
import csv
import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from collect import HOME,session,event,digest,stamp,label
import project_identity

def date(t):
    return dt.datetime.fromtimestamp(float(t),dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")

def source(db,p,agent):
    sid=digest(agent,p)
    session(db,sid,agent,role="source",root=p)
    return sid

def commits(db,reg):
    seen=set()
    for p,paths in reg.projects.items():
        for raw in paths:
            w=Path(raw).expanduser()
            if w.is_symlink() or not (w/'.git').exists():
                continue
            cmd=["/usr/bin/git","--no-optional-locks","-c","core.hooksPath=/dev/null","-c","core.fsmonitor=false","-C",str(w)]
            env={"PATH":"/usr/bin:/bin","HOME":str(HOME),"GIT_NO_LAZY_FETCH":"1","GIT_TERMINAL_PROMPT":"0",
                 "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_ALLOW_PROTOCOL":""}
            def git(*a):
                return subprocess.run(cmd+list(a),env=env,capture_output=True,text=True,timeout=45,check=True).stdout
            try:
                common=(w/git("rev-parse","--git-common-dir").strip()).resolve()
                if common in seen:
                    continue
                seen.add(common)
                refs=git("show-ref","--head","--heads","--tags")
                key=digest(p,raw,"git")
                if db.execute("SELECT 1 FROM kv WHERE key=? AND value=?",(key,digest(refs))).fetchone():
                    continue
                data=git("log","--no-show-signature","--format=%H %ct","--branches","--tags","HEAD","--")
                sid=source(db,p,"git")
                for line in data.splitlines():
                    oid,t=line.split()
                    event(db,digest("git",p,oid),sid,date(t),"commit")
                db.execute("INSERT OR REPLACE INTO kv VALUES(?,?)",(key,digest(refs)))
            except (subprocess.SubprocessError,OSError,ValueError):
                yield p

def offload(db,reg,settings,layout=True):
    """Read one explicitly enabled layout. Never discover or combine unrelated sources."""
    kit=layout=="offload-kit"
    state=HOME/".local/state"/("offload-kit" if kit else "offload")
    inventory=HOME/"Creative-Inventory/Transfer.csv"
    reuse=state/"reuse.sqlite" if kit else HOME/".local/state/creative-reuse/reuse.sqlite"
    root=None
    if kit:
        config=project_identity.private(HOME/".config/offload-kit/config.json")
        media=config.get("media") or {}
        if media.get("mount"):
            mount=Path(media["mount"])
            if not mount.is_absolute() or mount==Path("/") or ".." in mount.parts:
                raise ValueError("Invalid Offload mount")
            root=mount/label(media["folder"])
    elif layout is True:
        if settings and settings.get("mount"):
            root=Path(settings["mount"])/"Creative"
        elif inventory.exists() or reuse.exists():
            raise ValueError("Legacy inventory needs an archive mount. Check Offload layout.")
    else:
        raise ValueError("Unknown Offload layout")
    def artifact(path,t,size,sha):
        if root is None:
            return
        try:
            part=Path(path).relative_to(root).parts
        except ValueError:
            return
        if len(part)<3 or ".." in part or part[0] not in reg.media or part[1]=='04-Review':
            return
        p=reg.media[part[0]]
        category=part[1] if part[1] in ('00-Reference','01-Concepts','02-Production','03-Audio','05-Exports','06-Studies','07-Packages') else 'other'
        event(db,digest('asset',path,sha),source(db,p,'offload'),t,'artifact',name=category,amount=int(size))
    if not kit and inventory.is_file() and not inventory.is_symlink():
        changed=str(inventory.stat().st_mtime_ns)
        aliases=sorted((physical,key) for physical,key in reg.media.items() if physical!=key)
        if aliases:
            changed+=":"+digest("media",aliases)
        if not db.execute("SELECT 1 FROM kv WHERE key='transfer' AND value=?",(changed,)).fetchone():
            with inventory.open(encoding='utf-8-sig',newline='') as file:
                for r in csv.DictReader(file):
                    if r['Verified NAS file'] and r['SHA-256'] and r['Switch time UTC']:
                        d=dt.datetime.strptime(r['Switch time UTC'],'%d %b %Y %H:%M:%S UTC').replace(tzinfo=dt.timezone.utc)
                        artifact(r['Verified NAS file'],stamp(d.isoformat()),r['Bytes'],r['SHA-256'])
            db.execute("INSERT OR REPLACE INTO kv VALUES('transfer',?)",(changed,))
    if root is not None and reuse.is_file() and reuse.resolve()==reuse:
        src=sqlite3.connect(reuse.as_uri()+'?mode=ro',uri=True)
        try:
            for scope,path,size,sha in src.execute("SELECT scope,path,size,digest FROM outputs"):
                if kit:
                    try:
                        project=Path(path).relative_to(root).parts[0]
                    except (ValueError,IndexError):
                        continue
                    if project not in config["projects"] or scope!=repr((str(mount),media["source"],media["folder"],project)):
                        continue
                # The source index has no registration time. Use first observation.
                artifact(path,date(dt.datetime.now().timestamp()),size,sha)
        finally:
            src.close()
    for f in ('events.previous.jsonl','events.jsonl'):
        path=state/f
        if not path.is_file() or path.resolve()!=path:
            continue
        with path.open("rb") as lines:
            for raw in lines:
                try:
                    r=json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(r,dict) or r.get("event") not in ("start","finish","uncached"):
                    continue
                p=reg.locate(r.get("workspace"))
                if not p:
                    continue
                event(db,digest("cargo",p,r["at"],r["event"]),source(db,p,"cargo"),date(r["at"]),
                      "build",name=r["event"])
