"""Read the optional per-user project registry. This module is bundled with each client."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import unicodedata

HOME = Path.home().resolve()
FILE = HOME / ".config/project-registry/projects.json"
LABEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")

def require(ok, message):
    if not ok:
        raise ValueError("Project registry: " + message)

def normalized(value):
    require(isinstance(value, str) and 0 < len(value) <= 128 and value.isprintable()
            and value == value.strip() and "/" not in value and "\\" not in value
            and value not in (".", "..") and not value.startswith("-"), "invalid name")
    return unicodedata.normalize("NFKC", value).casefold()

def path(value):
    require(isinstance(value, str) and value.startswith("~/") and ".." not in Path(value).parts,
            "expected a path below home")
    p = HOME / value[2:]
    require(p.is_relative_to(HOME) and p not in (HOME,HOME/"Projects") and str(p.relative_to(HOME)) == value[2:],
            "invalid project path")
    return p

def git(p,*args):
    env=dict(PATH="/usr/bin:/bin",HOME=str(HOME),GIT_NO_LAZY_FETCH="1",GIT_TERMINAL_PROMPT="0",
             GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL="/dev/null",GIT_ALLOW_PROTOCOL="")
    return subprocess.run(["/usr/bin/git","--no-optional-locks","-c","core.hooksPath=/dev/null",
                           "-c","core.fsmonitor=false","-C",str(p),*args],
                          capture_output=True,text=True,timeout=12,env=env)

def inspect_root(p):
    if not p.is_dir() or p.resolve()!=p:
        return {}
    st=p.stat()
    info={"directory":[st.st_dev,st.st_ino]}
    if not (p/".git").exists() or (p/".git").is_symlink():
        return info
    top=git(p,"rev-parse","--show-toplevel")
    if top.returncode or top.stdout.rstrip()!=str(p):
        return info
    info["git"]=True
    git_dir=(p/".git").stat()
    info["git_entry"]=[git_dir.st_dev,git_dir.st_ino]
    remote=git(p,"config","--get","remote.origin.url").stdout.strip()
    m=re.fullmatch(r"(?:https://github.com/|git@github.com:|ssh://git@github.com/)([A-Za-z0-9-]+/[A-Za-z0-9_.-]+?)(?:\.git)?",remote,re.I)
    if m: info["origin"]=m[1].lower()
    oid=git(p,"rev-parse","--verify","HEAD").stdout.strip()
    if re.fullmatch(r"[0-9a-f]{40,64}",oid):
        info["anchor"]=oid
    return info

def current(p, old):
    # Refuse a reused pathname. A moved checkout needs explicit review.
    if not old:
        return False
    try:
        new=inspect_root(p)
        if not new or new["directory"]!=old["directory"] or old.get("git_entry")!=new.get("git_entry"):
            return False
        origins={old.get("origin")}
        if old.get("github"):
            origins.add(old["github"][1].lower())
        return new.get("origin") in origins and bool(old.get("git"))==bool(new.get("git"))
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return False

def unique(pairs):
    obj = dict(pairs)
    require(len(obj)==len(pairs), "duplicate field")
    return obj

def private(file):
    require(file.resolve()==file, "symlink in settings path")
    st = file.parent.stat()
    require(st.st_uid==os.getuid() and not st.st_mode & 0o077, "unsafe directory")
    fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(fd)
        require(stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and s.st_nlink==1
                and not s.st_mode & 0o077 and s.st_size < 16*1024**2, "unsafe settings file")
        return json.load(f, object_pairs_hook=unique)

class Catalog:
    def __init__(self,data):
        require(isinstance(data,dict) and data.get("version")==1 and type(data.get("revision")) is int
                and data["revision"]>=1 and isinstance(data.get("projects"),dict)
                and isinstance(data.get("history"),list), "unsupported format")
        require(len(data["history"])==data["revision"]-1, "incomplete history")
        self.inactive = {}
        self.data = data
        self.projects = data["projects"]
        self.names, self.media, self.roots, self.retired = {}, {}, {}, {}
        ids = set()
        for key,rec in self.projects.items():
            require(LABEL.fullmatch(key) and isinstance(rec,dict), "invalid ledger key")
            identity = rec.get("id")
            require(isinstance(identity,str) and re.fullmatch("prj-[a-f0-9]{32}",identity)
                    and identity not in ids, "invalid or repeated ID")
            ids.add(identity)
            label = rec["media"]
            require(label is None or LABEL.fullmatch(label), "invalid media label")
            require(isinstance(rec["aliases"],list) and isinstance(rec["roots"],dict)
                    and isinstance(rec["retired"],list), "invalid aliases or roots")
            if label:
                self.media[label] = key
            for value in [identity,key,rec["name"],*rec["aliases"]]+([label] if label else []):
                require(self.names.setdefault(normalized(value),key)==key, "name collision for "+value)
            for raw,meta in rec["roots"].items():
                require(isinstance(meta,dict) and path(raw) not in self.roots, "repeated workspace")
                if meta:
                    require(isinstance(meta.get("directory"),list) and len(meta["directory"])==2
                            and all(type(i)==int for i in meta["directory"]), "invalid directory")
                    require(type(meta.get("ledger",True))==bool, "invalid routing policy")
                if "github" in meta:
                    gh=meta["github"]
                    require(isinstance(gh,list) and len(gh)==3 and type(gh[0])==int and gh[0]>0
                            and isinstance(gh[1],str) and type(gh[2])==bool, "invalid GitHub record")
                self.roots[path(raw)] = key
            for raw in rec["retired"]:
                require(self.retired.setdefault(path(raw),key)==key, "retired path collision")
            for old,new in rec.get("moves",[]):
                require(old in rec["retired"] and (new in rec["roots"] or new in rec["retired"]),
                        "invalid move history")
            require({pair[0] for pair in rec.get("moves",[])}==set(rec["retired"]), "missing move")
        require(not self.roots.keys() & self.retired.keys(), "retired workspace in use")

    def resolve(self,name):
        return self.names.get(normalized(name))

    def for_media(self,name,allowed):
        key = self.resolve(name)
        label = self.projects[key]["media"] if key else name
        require(label in allowed, "no registered, enabled media destination for "+name)
        require(all(other==label or normalized(other)!=normalized(name) for other in allowed),
                "conflicting media configuration")
        return label

    def routes(self,configured):
        # Existing ledger keys own their records forever. Only approved roots change.
        result = {}
        for key,roots in configured.items():
            require(self.resolve(key) in (None,key), "conflicting ledger key "+key)
            rec = self.projects.get(key)
            if rec is None:
                result[key]=roots
                continue
            for root in roots:
                p = Path(root).expanduser()
                require(self.roots.get(p,self.retired.get(p))==key, "unreviewed workspace for "+key)
            result[key]=[]
            for raw,meta in rec["roots"].items():
                if not meta.get("ledger", True):
                    continue
                if current(path(raw),meta):
                    result[key].append(raw)
                else:
                    self.inactive[path(raw)]=key
        return result

    def protects(self,workspace,pins):
        for rec in self.projects.values():
            for old,new in reversed(rec.get("moves",[])):
                dest = path(new)
                if workspace.is_relative_to(dest):
                    previous = path(old)/workspace.relative_to(dest)
                    if str(previous) in pins:
                        return True
                    workspace = previous
        return False

def read(required=False):
    if not os.path.lexists(FILE):
        require(not required and not os.path.lexists(FILE.parent/"enabled"), "missing enabled registry")
        return None
    try:
        return Catalog(private(FILE))
    except (TypeError, KeyError, AttributeError, RecursionError) as exc:
        raise ValueError("Malformed project registry") from exc

def media_name(name,allowed):
    catalog = read()
    return catalog.for_media(name,allowed) if catalog else name

def cache_hold(workspace,pins):
    # This hook can only add protection, never make another directory eligible.
    try:
        catalog = read()
        if not catalog:
            return False
        if catalog.protects(workspace,pins):
            return True
        # An unresolved move of a pinned workspace pauses eviction of unknown candidates.
        for pin in pins:
            old = Path(pin)
            for rec in catalog.projects.values():
                for start,end in rec.get("moves",[]):
                    if old.is_relative_to(path(start)):
                        old=path(end)/old.relative_to(path(start))
            if not old.is_dir() or old.resolve()!=old:
                return True
            if old in catalog.roots:
                key=catalog.roots[old]
                meta=catalog.projects[key]["roots"]["~/"+str(old.relative_to(HOME))]
                if not meta or list((old.stat().st_dev,old.stat().st_ino))!=meta["directory"]:
                    return True
        return False
    except (OSError,ValueError,TypeError,KeyError,RuntimeError):
        return True
