"""Offline, content-minimizing readers for two local session formats."""
import collections
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import project_identity

try:
    import orjson
    decode = orjson.loads
except ImportError:
    decode = json.loads

HOME = Path.home()
STATE = HOME / ".local/state/production-ledger"
CONFIG = HOME / ".config/production-ledger/config.json"
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
SAFE = re.compile(r"[A-Za-z0-9][a-zA-Z0-9_.:-]{0,95}")
FIELDS = "id sid ts kind model effort name fresh cached write5 write60 write_other output reasoning amount".split()
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(sid TEXT PRIMARY KEY,agent TEXT,parent TEXT,role TEXT,root TEXT,project TEXT);
CREATE INDEX IF NOT EXISTS projects ON sessions(project);
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,sid TEXT,ts TEXT,kind TEXT,model TEXT,effort TEXT,name TEXT,
 fresh INTEGER,cached INTEGER,write5 INTEGER,write60 INTEGER,write_other INTEGER,output INTEGER,
 reasoning INTEGER,amount INTEGER) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_session ON events(sid,ts);
CREATE TABLE IF NOT EXISTS sources(key TEXT PRIMARY KEY,size INTEGER,stamp INTEGER,pos INTEGER,ctx TEXT);
CREATE TABLE IF NOT EXISTS hints(sid TEXT,project TEXT,n INTEGER,PRIMARY KEY(sid,project));
CREATE TABLE IF NOT EXISTS synced(id TEXT,project TEXT,PRIMARY KEY(id,project)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS problems(key TEXT PRIMARY KEY,reason TEXT);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY,value TEXT);
"""
def digest(*items):
    return hashlib.sha256(json.dumps(items,separators=(',',':')).encode()).hexdigest()[:32]

def stamp(t):
    d=dt.datetime.fromisoformat(t)
    if not d.tzinfo:
        raise ValueError("timezone required")
    return d.astimezone(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")

def clean(value):
    return value if isinstance(value,str) and SAFE.fullmatch(value) else "unknown"

def label(value):
    if not isinstance(value,str) or not LABEL.fullmatch(value):
        raise ValueError("Invalid project label")
    return value

def connect(path):
    db=sqlite3.connect(path,timeout=15)
    db.executescript(SCHEMA)
    return db

class Registry:
    def __init__(self,config):
        self.catalog=project_identity.read(required=config.get("project_registry_required",False))
        self.projects=self.catalog.routes(config["projects"]) if self.catalog else config["projects"]
        self.media={k:k for k in self.projects}
        if self.catalog:
            for media,key in self.catalog.media.items():
                if key in self.projects:
                    if media in self.projects and key!=media:
                        raise ValueError("Conflicting ledger and media keys")
                    self.media[media]=key
        self.rules=config.get("assignments",{})
        self.paths={}
        hints={}
        for key,roots in self.projects.items():
            label(key)
            for p in roots:
                path=os.path.abspath(os.path.expanduser(p))
                if not os.path.isabs(os.path.expanduser(p)) or path in ("/",str(HOME),str(HOME/"Projects")):
                    raise ValueError("Use an explicit project root")
                if self.paths.setdefault(path,key)!=key:
                    raise ValueError("Ambiguous project path")
                hints[path]=key
            if self.catalog and key in self.catalog.projects:
                rec=self.catalog.projects[key]
                for alias in [rec["name"],*rec["aliases"]]:
                    if len(alias)>=4:
                        hints[alias]=key
            for text in config.get("markers",{}).get(key,[]):
                if len(text)>=4:
                    hints[text]=key
        self.hints=hints
        if self.catalog:
            for name in list(hints):
                try:
                    owner=self.catalog.resolve(name)
                except ValueError:
                    continue
                if owner and owner!=hints[name]:
                    del hints[name]
        self.pattern=re.compile("|".join(map(re.escape,sorted(hints,key=len,reverse=True)))) if hints else None
        for key in self.rules.values():
            if key and key not in self.projects:
                raise ValueError("Unregistered assignment")

    def locate(self,path):
        if not path or not isinstance(path,str) or not path.startswith('/'):
            return ""
        while path and path!="/":
            if self.catalog and (Path(path) in self.catalog.retired or Path(path) in self.catalog.inactive):
                return ""
            if path in self.paths:
                return self.paths[path]
            parent=os.path.dirname(path)
            if path==parent:
                break
            path=parent
        return ""

    def matches(self,text):
        # Only count known markers. Never retain or execute arguments.
        if self.pattern and isinstance(text,str):
            return {self.hints[m[0]] for m in self.pattern.finditer(text[:16384])}
        return set()

    def assign(self,db):
        known={r[0]:r[1:] for r in db.execute("SELECT sid,parent,root,project FROM sessions")}
        def find(s,depth=0):
            if s in self.rules:
                return self.rules[s]
            if depth>20 or s not in known:
                return ""
            parent,root,old=known[s]
            return root or (find(parent,depth+1) if parent else "")
        for s,(parent,root,old) in known.items():
            new=find(s)
            if new!=old:
                if old and db.execute("SELECT 1 FROM events JOIN synced USING(id) WHERE sid=? LIMIT 1",(s,)).fetchone():
                    raise ValueError("Archived session assignment changed. Review before migration: "+s)
                db.execute("UPDATE sessions SET project=? WHERE sid=?",(new,s))

def session(db,sid,agent,parent="",role="main",root=""):
    db.execute("INSERT OR IGNORE INTO sessions VALUES(?,?,?,?,?,?)",(sid,agent,parent,role,root,root))
    if root:
        db.execute("UPDATE sessions SET root=? WHERE sid=? AND root=''",(root,sid))

def event(db,eid,sid,ts,kind,model="",effort="",name="",counts=(0,0,0,0,0,0,0),amount=0):
    if any(type(n)!=int or n<0 or n>2**62 for n in (*counts,amount)):
        raise ValueError("Bad counter")
    db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (eid,sid,ts,kind,model,effort,name,*counts,amount))

def usage(u,agent):
    if not isinstance(u,dict):
        raise ValueError("Missing counts")
    inp=u["input_tokens"]
    out=u["output_tokens"]
    if agent=="codex":
        cached=u.get("cached_input_tokens",0)
        return (inp-cached,cached,0,0,0,out,u.get("reasoning_output_tokens",0))
    writes=u.get("cache_creation") or {}
    w5=writes.get("ephemeral_5m_input_tokens",0)
    w60=writes.get("ephemeral_1h_input_tokens",0)
    total=u.get("cache_creation_input_tokens",w5+w60)
    return (inp,u.get("cache_read_input_tokens",0),w5,w60,total-w5-w60,out,
            (u.get("output_tokens_details") or {}).get("reasoning_tokens",0))

def tool(db,reg,ctx,agent,ts,call,name,args,model,effort):
    if not call:
        raise ValueError("Missing tool ID")
    sid=ctx['sid']
    if isinstance(args,dict):
        args=" ".join(str(args.get(k,""))[:4096] for k in ("cwd","workdir","file_path","path","command"))
    for marker in reg.matches(args):
        ctx['votes'][marker]=ctx['votes'].get(marker,0)+1
    event(db,digest(agent,"tool",call),sid,ts,"tool",model,effort,clean(name))

def codex(db,reg,ctx,r):
    k=r["type"]
    a=r.get("payload") or {}
    if k=="session_meta":
        if ctx.get("sid"):
            return
        s=digest("codex",a["id"])
        p=a.get('parent_thread_id')
        root=reg.locate(a.get('cwd'))
        ctx.update(sid=s,start=a.get("subagent_history_start_ordinal") or 0,votes={},model="unknown",effort="unknown")
        session(db,s,"codex",digest("codex",p) if p else "","helper" if p else "main",root)
        return
    if not ctx.get("sid"):
        raise ValueError("No session header")
    if (r.get('ordinal') or 0)<ctx["start"]:
        return
    if k=="turn_context":
        ctx.update(model=clean(a.get("model")),effort=clean(a.get("effort")))
        return
    s=ctx['sid']
    if k=="token_usage_record":
        if a.get('thread_id') and digest('codex',a['thread_id'])!=s:
            return
        model=clean(a.get("model",ctx["model"]))
        ctx["model"]=model
        ts=stamp(r['timestamp'])
        counts=usage(a['usage'],"codex")
        response=a.get('response_id') or digest(s,ts,counts)
        event(db,digest("codex","response",response),s,ts,"usage",model,ctx["effort"],counts=counts)
        ctx["observed"]=True
    elif k=="event_msg" and a.get("type")=="token_count" and a.get("info"):
        ctx["legacy"]=True
    elif k=="response_item" and a.get("type") in ("function_call","custom_tool_call","web_search_call","local_shell_call","image_generation_call"):
        call=a.get("call_id") or a.get("id")
        tool(db,reg,ctx,"codex",stamp(r["timestamp"]),call,a.get("name") or a["type"],
             a.get("arguments") or a.get("input"),ctx["model"],ctx["effort"])

def claude(db,reg,ctx,r):
    if not ctx.get('sid') and r.get('sessionId'):
        parent=digest("claude",r["sessionId"])
        sub=r.get("agentId") or ctx.get("sub")
        s=digest("claude",parent,sub) if sub else parent
        ctx.update(sid=s,votes={})
        session(db,s,"claude",parent if sub else "","helper" if sub else "main",reg.locate(r.get('cwd')))
    if not ctx.get("sid"):
        if r.get('type')=='assistant':
            raise ValueError("Missing Claude session")
        return
    if r.get("type")!="assistant":
        return
    s=ctx["sid"]
    m=r["message"]
    if m.get("model")=="<synthetic>":
        return
    model=clean(m.get("model"))
    effort=clean(r.get("perTurnEffort") or r.get("effort"))
    ts=stamp(r["timestamp"])
    mid=m.get('id') or r.get('requestId')
    if mid and m.get("usage"):
        counts=usage(m["usage"],"claude")
        event(db,digest("claude","response",mid),s,ts,"usage",model,effort,counts=counts)
        ctx['observed']=True
    else:
        ctx['missing']=ctx.get('missing',0)+1
    for item in m.get('content') or []:
        if isinstance(item,dict) and item.get("type") in ("tool_use","server_tool_use"):
            tool(db,reg,ctx,"claude",ts,item.get("id"),item.get("name"),item.get("input"),model,effort)

def files():
    for root in (HOME/".codex/sessions",HOME/".codex/archived_sessions",HOME/".claude/projects"):
        if not root.is_dir() or root.is_symlink():
            continue
        agent="claude" if root.name=="projects" else "codex"
        for path in root.rglob("*.jsonl*"):
            if (not path.name.endswith((".jsonl",".jsonl.zst")) or path.is_symlink()
                or not path.is_file() or (agent=="codex" and not path.name.startswith('rollout-'))):
                continue
            yield agent,path

def ingest(db,reg,agent,path):
    st=path.stat()
    key=digest(str(path.relative_to(HOME)))
    old=db.execute("SELECT size,stamp,pos,ctx FROM sources WHERE key=?",(key,)).fetchone()
    if old and tuple(old[:2])==(st.st_size,st.st_mtime_ns):
        return False
    packed=path.name.endswith(".zst")
    ctx={"inode":st.st_ino}
    pos=0
    if old and not packed and st.st_size>old[0] and json.loads(old[3]).get("inode")==st.st_ino:
        pos=old[2]
        ctx=json.loads(old[3])
    if agent=="claude" and 'subagents' in path.parts:
        ctx['sub']=digest(path.name)
    if packed:
        from compression import zstd
        stream=zstd.open(path,'rb')
    else:
        stream=path.open('rb')
    with stream as f:
        if pos:
            f.seek(pos)
        while True:
            raw=f.readline(16*1024*1024)
            if not raw:
                break
            if not raw.endswith(b'\n'):
                if len(raw)==16*1024*1024:
                    while raw and not raw.endswith(b'\n'):
                        pos+=len(raw)
                        raw=f.readline(16*1024*1024)
                    pos+=len(raw)
                    ctx['oversize']=ctx.get('oversize',0)+1
                    continue
                if not packed:
                    ctx["tail"]=True
                    break
            ctx.pop("tail",None)
            pos+=len(raw)
            head=raw[:250]
            if not head.lstrip().startswith(b"{"):
                ctx["invalid"]=ctx.get("invalid",0)+1
                continue
            if agent=="codex" and not (b'session_meta' in head or b'turn_context' in head or
                b'token_usage_record' in head or b'token_count' in head or b'_call"' in head):
                continue
            try:
                (claude if agent=="claude" else codex)(db,reg,ctx,decode(raw))
            except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
                ctx["invalid"]=ctx.get("invalid",0)+1
    if ctx.get('sid'):
        db.executemany("INSERT INTO hints VALUES(?,?,?) ON CONFLICT(sid,project) DO UPDATE SET n=max(n,excluded.n)",
                       [(ctx['sid'],p,n) for p,n in ctx.get('votes',{}).items()])
    db.execute("INSERT OR REPLACE INTO sources VALUES(?,?,?,?,?)",(key,st.st_size,st.st_mtime_ns,pos,json.dumps(ctx)))
    db.execute("DELETE FROM problems WHERE key=?",(key,))
    return True

def scan(db,reg):
    stats=collections.Counter()
    for agent,path in sorted(files(),key=lambda q:q[1].name):
        try:
            with db:
                if ingest(db,reg,agent,path):
                    stats[agent]+=1
                    if sum(stats.values())%100==0:
                        print(dict(stats),flush=True)
        except (OSError,EOFError,ImportError,ValueError) as exc:
            with db:
                db.execute("INSERT OR REPLACE INTO problems VALUES(?,?)",(digest(str(path.relative_to(HOME))),type(exc).__name__))
            stats['errors']+=1
    with db:
        reg.assign(db)
    return dict(stats)
