"""Publish immutable project batches on one verified network mount."""
import contextlib
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
from collect import FIELDS, label, stamp, event, session

DIR=os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW
HEX=re.compile(r"[0-9a-f]{32}")
BATCH=re.compile(r"[0-9a-f]{64}\.jsonl\.gz")
VERSION={"version":1,"fields":["agent","parent","role","root"]+FIELDS}

def verify(fd,mount,source):
    mid=next(x.split()[1] for x in Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines() if x.startswith("mnt_id:"))
    for s in Path("/proc/self/mountinfo").read_text().splitlines():
        a=s.split()
        if a[0]==mid:
            i=a.index('-')
            if (a[4]==mount and a[i+1] in ("nfs","nfs4","cifs","smb3") and a[i+2]==source
                    and "rw" in a[5].split(",") and "rw" in a[i+3].split(",")):
                return
    raise RuntimeError("Configured network mount missing, read-only or mismatched. Sync stopped.")

@contextlib.contextmanager
def directory(fd,component,create=False,owner=None):
    if owner is None:
        owner=os.fstat(fd).st_uid
    label(component)
    if create:
        try:
            os.mkdir(component,0o700,dir_fd=fd)
        except FileExistsError:
            pass
    child=os.open(component,DIR,dir_fd=fd)
    try:
        a=os.fstat(child)
        if a.st_dev!=os.fstat(fd).st_dev or a.st_uid!=owner or a.st_mode & 0o077:
            raise RuntimeError("Archive requires private directories with the configured NAS owner.")
        yield child
    finally:
        os.close(child)

@contextlib.contextmanager
def mounted(settings,create=False):
    mount=settings["mount"]
    if not Path(mount).is_absolute() or str(Path(mount).resolve())!=mount:
        raise ValueError("Use the absolute, direct mount path")
    fd=os.open(mount,DIR)
    try:
        verify(fd,mount,settings["source"])
        with directory(fd,settings["folder"],create,settings.get("owner_uid",os.getuid())) as base:
            if settings.get("baseline"):
                by_project={}
                for path in settings["baseline"]:
                    project,name=path.split("/")
                    if not BATCH.fullmatch(name):
                        raise ValueError("Invalid recovery baseline")
                    by_project.setdefault(project,[]).append(name)
                for project,names in by_project.items():
                    with directory(base,project) as child:
                        for name in names:
                            a=os.stat(name,dir_fd=child,follow_symlinks=False)
                            if not stat.S_ISREG(a.st_mode) or not a.st_size:
                                raise ValueError("Recovery baseline incomplete")
            yield base
    finally:
        os.close(fd)

def read(fd,name):
    f=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
    with os.fdopen(f,'rb') as src:
        st=os.fstat(f)
        if not stat.S_ISREG(st.st_mode) or st.st_size>32*1024**2 or st.st_mode & 0o077 or st.st_uid!=os.fstat(fd).st_uid:
            raise ValueError("Unsafe archive file")
        data=src.read(32*1024**2+1)
        if len(data)!=st.st_size:
            raise ValueError("Archive changed while reading")
    if hashlib.sha256(data).hexdigest()!=name.split('.')[0]:
        raise ValueError("Corrupt archive file")
    return data

def write(fd,data):
    name=hashlib.sha256(data).hexdigest()+".jsonl.gz"
    tmp=".pending-"+secrets.token_hex(16)
    f=os.open(tmp,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600,dir_fd=fd)
    try:
        with os.fdopen(f,'wb') as dest:
            dest.write(data)
            dest.flush()
            os.fsync(dest.fileno())
        try:
            os.link(tmp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
        except FileExistsError:
            pass
        if read(fd,name)!=data:
            raise ValueError("Archive did not verify")
    finally:
        os.unlink(tmp,dir_fd=fd)
    return name

def encode(project,rows):
    raw=[json.dumps(dict(VERSION,project=project),separators=(',',':'))]
    raw.extend(json.dumps(row,separators=(',',':')) for row in rows)
    return gzip.compress(('\n'.join(raw)+'\n').encode(),compresslevel=5,mtime=0)

def archive(db,base):
    projects=db.execute("SELECT DISTINCT project FROM sessions WHERE project<>'' ORDER BY project").fetchall()
    count=chunks=0
    for (p,) in projects:
        while True:
            rows=db.execute("""SELECT agent,parent,role,root,e.* FROM sessions s JOIN events e ON e.sid=s.sid
                WHERE s.project=? AND NOT EXISTS(SELECT 1 FROM synced a WHERE a.id=e.id AND a.project=s.project)
                ORDER BY e.id LIMIT 25000""",(p,)).fetchall()
            if not rows:
                break
            with directory(base,p,True) as folder:
                write(folder,encode(p,rows))
            with db:
                db.executemany("INSERT OR IGNORE INTO synced VALUES(?,?)",[(r[4],p) for r in rows])
            count+=len(rows)
            chunks+=1
    return {"records_verified":count,"batches":chunks}

def restore(db,base):
    chunks=0
    for p in sorted(os.listdir(base)):
        if p.startswith('.'):
            continue
        with directory(base,p) as folder:
            for name in sorted(os.listdir(folder)):
                if name.startswith(".pending-"):
                    continue
                if not BATCH.fullmatch(name):
                    raise ValueError("Unknown archive format")
                import io
                with gzip.GzipFile(fileobj=io.BytesIO(read(folder,name))) as gz:
                    raw=gz.read(32*1024**2+1)
                if len(raw)>32*1024**2:
                    raise ValueError("Oversize archive")
                lines=raw.splitlines()
                if json.loads(lines[0])!=dict(VERSION,project=p):
                    raise ValueError("Wrong format or project")
                known={}
                for line in lines[1:]:
                    agent,parent,role,root,*row=json.loads(line)
                    if len(row)!=len(FIELDS) or not HEX.fullmatch(row[0]) or not HEX.fullmatch(row[1]):
                        raise ValueError("Invalid archived event")
                    sid=row[1]
                    expected=(agent,parent,role,root,p)
                    if sid not in known:
                        stored=db.execute("SELECT agent,parent,role,root,project FROM sessions WHERE sid=?",
                                          (sid,)).fetchone()
                        if stored is None:
                            db.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?)",(sid,*expected))
                            stored=expected
                        known[sid]=stored
                    if known[sid]!=expected:
                        raise ValueError("Conflicting session metadata or project")
                    stamp(row[2])
                    event(db,*row[:7],row[7:14],row[14])
                    if tuple(row)!=db.execute("SELECT * FROM events WHERE id=?",(row[0],)).fetchone():
                        raise ValueError("Conflicting event")
                    db.execute("INSERT OR IGNORE INTO synced VALUES(?,?)",(row[0],p))
                db.commit()
                chunks+=1
    return {"batches":chunks,"records":db.execute("SELECT count(*) FROM events").fetchone()[0]}
