"""Per-account Rust incremental cache accounting and admission. No network writes."""

import collections
import contextlib
import fcntl
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import runpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from settings import HOME, STATE, cache_config
import project_identity

DEV = HOME.stat().st_dev
UID = os.getuid()
GIB = 1 << 30
HOUR = 3600
PROFILES = ("debug",)
ENABLED = False
REGISTERED = set()


def configure():
    global PROFILES, LIMIT, LOW, PREFER, FLOOR, EXPIRE, INITIAL, CARGO, ENABLED, REGISTERED
    settings, REGISTERED = cache_config()
    LIMIT = int(settings["budget_gib"] * GIB)
    LOW = int(settings["target_gib"] * GIB)
    INITIAL = int(settings["initial_gib"] * GIB)
    PREFER = settings["preferred_hours"] * HOUR
    FLOOR = settings["minimum_hours"] * HOUR
    EXPIRE = settings["expiry_hours"] * HOUR
    ENABLED = settings["automatic_cleanup"]
    PROFILES = tuple(settings["profiles"])
    CARGO = settings["cargo"]


FLAGS = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
TAG = b"Signature: 8a477f597d28d172789f06886806bc55\n# This file is a cache directory tag created by cargo."
CRATE = re.compile(r"[a-zA-Z0-9_]+-[0-9a-z]{12,13}")
SESSION = re.compile(r"s-[0-9a-z]{10,16}-[0-9a-z]{6,9}-(?:[0-9a-z]{24,26}|working)")
LOCK = re.compile(r"s-[0-9a-z]{10,16}-[0-9a-z]{6,9}\.lock")
RUST = re.compile(
    r"(?:(?:dep-graph(?:\.part)?|query-cache|work-products|thin-lto-past-keys)\.bin|metadata\.rmeta|[0-9a-z]{24,26}\.(?:o|pre-lto\.bc))"
)


class Hold(Exception):
    pass


def need(ok, why):
    if not ok:
        raise Hold(why)


def home_path(p):
    return p.is_absolute() and p.is_relative_to(HOME) and ".." not in p.parts and p != HOME


def mkdir():
    STATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    need(
        STATE.resolve() == STATE
        and STATE.stat().st_uid == UID
        and not STATE.stat().st_mode & 0o077,
        "unsafe state directory",
    )


def store(name, obj):
    fd, tmp = tempfile.mkstemp(dir=STATE)
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f, sort_keys=True, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, STATE / name)


def event(kind, **data):
    with (STATE / "events.jsonl").open("a") as out:
        print(json.dumps(dict(at=time.time(), event=kind, **data)), file=out)


@contextlib.contextmanager
def ledger():
    mkdir()
    with (STATE / "lock").open("a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        path = STATE / "ledger.json"
        state = (
            json.loads(path.read_text())
            if path.exists()
            else {"entries": {}, "pins": [], "leases": {}, "scan": 0}
        )
        for key in list(state["leases"]):
            need(re.fullmatch(r"[0-9a-f]{32}", key), "invalid lease")
            with (STATE / key).open("a") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                abandoned = state["leases"].pop(key)
                for k in abandoned["paths"]:
                    if k in state["entries"]:
                        state["entries"][k]["use"] = time.time()
                (STATE / key).unlink(missing_ok=True)
        yield state
        store("ledger.json", state)


def signature(s):
    return (s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def child(fd, name):
    need(name not in (".", "..", "") and "/" not in name, "invalid component")
    n = os.open(name, FLAGS, dir_fd=fd)
    a = os.fstat(n)
    if a.st_uid != UID or a.st_dev != DEV:
        os.close(n)
        raise Hold("different owner or filesystem")
    return n


@contextlib.contextmanager
def folder(p):
    need(home_path(p), "outside home")
    fd = os.open(HOME, FLAGS)
    try:
        for name in p.relative_to(HOME).parts:
            n = child(fd, name)
            os.close(fd)
            fd = n
        yield fd
    finally:
        os.close(fd)


def walk(fd, collect=False):
    """Strict structure validation, identity checks and sizes. Never traverse links."""
    seen = {} if collect else None
    files = nbytes = 0
    root = os.fstat(fd)
    latest = root.st_mtime
    valid = True

    def visit(d, key):
        nonlocal files, nbytes, latest, valid
        level = len(key)
        for name in os.listdir(d):
            a = os.stat(name, dir_fd=d, follow_symlinks=False)
            need(a.st_dev == DEV and a.st_uid == UID, "unowned cache entry")
            latest = max(latest, a.st_mtime)
            if collect:
                seen[key + (name,)] = signature(a)
            if stat.S_ISDIR(a.st_mode):
                if not (
                    (level == 0 and CRATE.fullmatch(name))
                    or (level == 1 and SESSION.fullmatch(name))
                ):
                    valid = False
                need(level < 5, "unexpected nesting")
                sub = child(d, name)
                try:
                    need(os.fstat(sub).st_ino == a.st_ino, "changed directory")
                    visit(sub, key + (name,))
                finally:
                    os.close(sub)
            elif stat.S_ISREG(a.st_mode):
                if (a.st_mode & 0o111) or not (
                    (level == 1 and LOCK.fullmatch(name) and a.st_size == 0)
                    or (level == 2 and RUST.fullmatch(name))
                ):
                    valid = False
                files += 1
                nbytes += a.st_size
            else:
                raise Hold("non-regular cache entry")

    visit(fd, ())
    return {
        "ino": root.st_ino,
        "files": files,
        "logical": nbytes,
        "last": latest,
        "valid": valid,
    }, seen


def refresh(p, prev, workspace=None, touch=False):
    now = time.time()
    row = dict(prev or {})
    try:
        with folder(p) as fd:
            measured, _ = walk(fd)
    except FileNotFoundError:
        return None
    except (OSError, Hold) as e:
        if not row:
            row = {
                "workspace": str(workspace or p.parents[2]),
                "cost": 0,
                "logical": 0,
                "use": now,
                "files": 0,
            }
        row.update(valid=False, problem=str(e))
        return row
    if not measured["files"] and measured["valid"]:
        return None
    if row.get("ino") != measured["ino"]:
        row = {}
    elif any(row.get(a) != measured[a] for a in ("files", "logical", "last", "valid")):
        # New/restored files can carry old timestamps. Never age them on discovery.
        touch = True
    obj = dict(
        measured,
        workspace=str(workspace or row.get("workspace") or p.parents[2]),
        cost=measured["logical"],
        use=max(measured["last"], now if touch else row.get("use", now)),
    )
    return obj


def discover():
    # Explicit registration keeps the scanner away from unrelated directories.
    return {str(w / "target" / profile / "incremental") for w in REGISTERED for profile in PROFILES}


def rescan(db):
    paths = discover() | {k for k, r in db["entries"].items() if Path(r["workspace"]) in REGISTERED}

    def measure(k):
        return k, refresh(Path(k), db["entries"].get(k))

    with ThreadPoolExecutor(4) as pool:
        db["entries"] = {k: v for k, v in pool.map(measure, sorted(paths)) if v}
    db["scan"] = time.time()


def reserved(db):
    limits = collections.defaultdict(int)
    for v in db["leases"].values():
        for k, cost in v["paths"].items():
            limits[k] = max(limits[k], cost)
    return limits


def usage(db, ask=None):
    sizes = {k: r["cost"] for k, r in db["entries"].items()}
    for mapping in [reserved(db), ask or {}]:
        for k, v in mapping.items():
            sizes[k] = max(sizes.get(k, 0), v)
    return sum(sizes.values())


def reasons(db, k, r, skip):
    p = Path(k)
    w = Path(r["workspace"])
    if not r["valid"]:
        return r.get("problem", "unrecognized contents")
    if (
        not home_path(w)
        or p.parent.name not in PROFILES
        or p != w / "target" / p.parent.name / "incremental"
    ):
        return "custom location or profile"
    if w not in REGISTERED:
        return "unregistered"
    if project_identity.cache_hold(w,db["pins"]):
        return "registry hold"
    if str(w) in db["pins"] or os.path.lexists(w / ".offload-keep"):
        return "pinned"
    if k in skip or any(x["workspace"] == str(w) for x in db["leases"].values()):
        return "active"
    if not (w / "Cargo.toml").is_file():
        return "no workspace"
    return ""


def choose(db, ask=None, skip=(), now=None):
    """Return ordered eviction candidates. Plan only. Recheck before mutation."""
    now = time.time() if now is None else now
    skip = set(skip) | set(ask or {})
    usage_now = usage(db, ask)
    old = []
    warm = []
    flex = []
    for k, r in sorted(db["entries"].items(), key=lambda item: item[1]["use"]):
        if reasons(db, k, r, skip):
            continue
        idle = now - r["use"]
        if idle >= EXPIRE:
            old.append((k, "expired"))
        elif idle >= PREFER:
            warm.append((k, "pressure"))
        elif idle >= FLOOR:
            flex.append((k, "adaptive"))
    return old + ((warm + flex) if usage_now > LIMIT else [])


def git_guard(w, p):
    # Run read-only Git checks outside any inherited repository context.
    env = {
        "HOME": str(HOME),
        "PATH": "/usr/bin:/bin",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CEILING_DIRECTORIES": str(HOME),
        "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
    }

    def git(*args, allowed=(0,)):
        a = subprocess.run(
            [
                "/usr/bin/git",
                "--no-optional-locks",
                "-C",
                w,
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
        need(a.returncode in allowed, "Git guard failed")
        return a.stdout

    top = Path(os.fsdecode(git("rev-parse", "--show-toplevel").rstrip(b"\n")))
    need(home_path(top) and w.is_relative_to(top), "not a project checkout")
    need(
        not git(
            "config", "--local", "--get-regexp", r"^filter\..*\.(clean|process)$", allowed=(0, 1)
        ),
        "custom git filters",
    )
    need(not git("ls-files", "--cached", "-z", "--", str(p)), "tracked cache")
    git("check-ignore", "-q", "--", str(p) + "/")
    need(
        not git("status", "--porcelain=v1", "--untracked-files=normal", "--ignore-submodules=none"),
        "uncommitted work",
    )
    need((w / "Cargo.toml").is_file() and not (w / "Cargo.toml").is_symlink(), "no local manifest")
    return top


_processes = runpy.run_path(str(Path(__file__).resolve().with_name("offload_processes.py")))
host_visible = _processes["host_visible"]


class ProcessHold(Hold):
    """Stop the whole cleanup pass when visibility is incomplete."""


_health = runpy.run_path(str(Path(__file__).resolve().with_name("offload_health.py")))


def open_processes(top=None, *, trace=None, recheck=None):
    try:
        if _health["selected"](STATE):
            if not host_visible():
                raise ProcessHold("Restricted process view. Run cleanup from the host.")
            result = _health["inspect"](top, trace=trace, recheck=recheck)
            if not host_visible() or not _health["selected"](STATE):
                raise ProcessHold("Inspector selection or host visibility changed.")
            return result
        return _processes["paths"](skip_self=True, top=top)
    except _processes["IncompleteView"] as exc:
        raise ProcessHold(str(exc)) from None
    except (OSError, ValueError) as exc:
        raise ProcessHold(_health["error"](exc)) from None


def process_status():
    status = {"complete": False, "retries": 0}
    try:
        open_processes(trace=status)
        status.update(complete=True, mode="inspector" if _health["selected"](STATE) else "direct")
    except ProcessHold as exc:
        status["reason"] = str(exc)
    except (OSError, ValueError) as exc:
        status["reason"] = _health["error"](exc)
    return status


def diagnostic_command(args):
    use = args == ["use-inspector"]
    check = _health["diagnostics"](_processes, STATE, force=use or args == ["check-inspector"])
    if use and check["complete"]:
        os.umask(0o077)
        with ledger():
            store("inspector-v1.json", {"mode": "inspector-v1"})
    print(json.dumps(check))
    return 0 if check["complete"] else 1


def health_command(args, enabled):
    check = _health["diagnostics"](_processes, STATE)
    report = _health["health"](STATE, HOME, check, enabled, LIMIT / GIB)
    if args == ["monitor"]:
        mkdir()
        _health["warn"](STATE, report, store)
    print(json.dumps(report))
    return 0 if report["ok"] or args == ["monitor"] else 1


def idle(w, opens):
    name = str(w)
    need(not any(f == name or f.startswith(name + "/") for f in opens), "open process")


def erase(fd, entries, chain=()):
    # Links and unlisted/new files are never removed. Retain incremental/ itself.
    for name in os.listdir(fd):
        k = chain + (name,)
        a = os.stat(name, dir_fd=fd, follow_symlinks=False)
        need(
            entries.pop(k, None) == signature(a) and a.st_dev == DEV and a.st_uid == UID,
            "cache changed",
        )
        if stat.S_ISDIR(a.st_mode):
            sub = child(fd, name)
            try:
                need(os.fstat(sub).st_ino == a.st_ino, "folder changed")
                erase(sub, entries, k)
            finally:
                os.close(sub)
            need(
                os.stat(name, dir_fd=fd, follow_symlinks=False).st_ino == a.st_ino,
                "folder replaced",
            )
            os.rmdir(name, dir_fd=fd)
        else:
            need(
                stat.S_ISREG(a.st_mode)
                and (
                    (len(k) == 3 and RUST.fullmatch(name))
                    or (len(k) == 2 and LOCK.fullmatch(name) and a.st_size == 0)
                ),
                "file changed",
            )
            os.unlink(name, dir_fd=fd)


def guarded(db, k, why, apply, *, inspection=None):
    r = db["entries"][k]
    p = Path(k)
    w = Path(r["workspace"])
    need(not apply or ENABLED, "automatic cleanup disabled")
    need(not reasons(db, k, r, set()), "protected")
    need(
        time.time() - r["use"] >= {"expired": EXPIRE, "pressure": PREFER, "adaptive": FLOOR}[why],
        "recent use",
    )
    need(
        not any(
            Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), s.split()[4])).is_relative_to(
                w
            )
            for s in Path("/proc/self/mountinfo").read_text().splitlines()
        ),
        "nested mount",
    )
    with folder(w / "target") as t, contextlib.ExitStack() as stack:
        fd = os.open("CACHEDIR.TAG", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=t)
        stack.callback(os.close, fd)
        a = os.fstat(fd)
        need(
            a.st_uid == UID and stat.S_ISREG(a.st_mode) and os.read(fd, 256).startswith(TAG),
            "missing Cargo tag",
        )
        prof = child(t, p.parent.name)
        stack.callback(os.close, prof)
        locks = [".cargo-lock"]
        # Older Cargo versions only create .cargo-lock. Require both extra locks
        # when the newer split lock layout appears. Never create a missing lock.
        extra = [".cargo-build-lock", ".cargo-artifact-lock"]
        if set(os.listdir(prof)).intersection(extra):
            locks.extend(extra)
        locked = {}
        for name in locks:
            f = os.open(name, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=prof)
            stack.callback(os.close, f)
            a = os.fstat(f)
            need(
                a.st_uid == UID
                and a.st_dev == DEV
                and stat.S_ISREG(a.st_mode)
                and a.st_size == 0
                and a.st_nlink == 1,
                "unsafe Cargo lock",
            )
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked[name] = f
        inc = child(prof, "incremental")
        stack.callback(os.close, inc)
        current, items = walk(inc, True)
        need(
            current["valid"] and all(current[key] == r[key] for key in current),
            "changed since scan",
        )
        top = git_guard(w, p)
        trace = inspection if inspection is not None else {"retries": 0}

        def recheck():
            # Keep all locks through backoff. Do slow work before the new idle probe.
            try:
                need(git_guard(w, p) == top, "checkout changed during inspection")
                need(walk(inc, True) == (current, items), "cache changed during inspection")
            except (Hold, subprocess.TimeoutExpired) as exc:
                raise ProcessHold(str(exc)) from None

        idle(top, open_processes(top, trace=trace, recheck=recheck))
        need(not (set(os.listdir(prof)).intersection(extra) - set(locked)), "Cargo locks changed")
        for name, descriptor in locked.items():
            entry = os.stat(name, dir_fd=prof, follow_symlinks=False)
            need(os.path.samestat(os.fstat(descriptor), entry) and entry.st_nlink == 1
                 and entry.st_size == 0 and entry.st_uid == UID, "Cargo lock changed")
        need(
            not reasons(db, k, r, set()) and p.resolve() == p and p.stat().st_ino == r["ino"],
            "changed or pinned",
        )
        if apply:
            # A complete scan can take seconds on a busy host. Revalidate the
            # checkout and the whole cache, including change times, before any unlink.
            recheck()
            tag = os.stat("CACHEDIR.TAG", dir_fd=t, follow_symlinks=False)
            need(os.path.samestat(tag, os.fstat(fd)) and tag.st_uid == UID
                 and stat.S_ISREG(tag.st_mode) and os.pread(fd, 256, 0).startswith(TAG),
                 "Cargo tag changed")
            need(os.path.samestat(os.fstat(inc), os.lstat(p)) and not reasons(db, k, r, set()),
                 "cache identity or protection changed")
            policy, allowed = cache_config()
            need(
                policy["automatic_cleanup"]
                and w in allowed
                and p.parent.name in policy["profiles"],
                "cleanup scope changed",
            )
            event("evict-start", path=k, reason=why, files=r["files"], estimate=r["cost"])
            erase(inc, items)
            need(not items and not os.listdir(inc), "concurrent change")
            event(
                "evicted",
                path=k,
                reason=why,
                files=r["files"],
                logical=r["logical"],
                estimate=r["cost"],
            )


def trim(db, ask=None, skip=(), apply=False, *, inspection=None):
    if inspection is None:
        inspection = {"blocked_at": None, "retries": 0}
    # The worker holds the shared budget lock through rechecks and eviction.
    removed = []
    held = {}
    start = usage(db, ask)
    pressure = start > LIMIT
    for k, why in choose(db, ask, skip):
        if why != "expired":
            if not pressure or usage(db, ask) <= LOW:
                break
            if why == "adaptive" and usage(db, ask) <= LIMIT:
                break
        if not host_visible():
            inspection["blocked_at"] = "workspace"
            held[k] = "restricted process view"
            break
        try:
            guarded(db, k, why, apply, inspection=inspection)
        except ProcessHold as exc:
            inspection["blocked_at"] = "workspace"
            held[k] = str(exc)
            print("Offload cleanup paused.", str(exc), file=sys.stderr)
            break
        except (Hold, OSError, subprocess.SubprocessError) as e:
            held[k] = str(e)
            continue
        removed.append((k, why))
        del db["entries"][k]
    return removed, held


def summarize(db):
    view = process_status()
    total = usage(db)
    return {
        "estimated_gib": round(total / GIB, 3),
        "budget_gib": LIMIT / GIB,
        "lower_target_gib": LOW / GIB,
        "automatic_cleanup": ENABLED,
        "registered_workspaces": len(REGISTERED),
        "host_process_view": view["complete"],
        "process_check": view,
        "eligible_profiles": PROFILES,
        "logical_gib": round(sum(x["logical"] for x in db["entries"].values()) / GIB, 3),
        "profiles": len(db["entries"]),
        "active_builds": len(db["leases"]),
        "free_gib": round(shutil.disk_usage(HOME).free / GIB, 3),
        "last_scan": db["scan"],
        "pressure": total > LIMIT,
    }


def sweep(apply):
    if apply and not ENABLED:
        print("Automatic cleanup is disabled. Showing the plan only.", file=sys.stderr)
        apply = False
    # Measure outside the critical section. A concurrent build wins on merge.
    import copy

    with ledger() as db:
        old = copy.deepcopy(db)
    measured = copy.deepcopy(old)
    rescan(measured)
    with ledger() as db:
        for k in old["entries"].keys() | measured["entries"].keys():
            if old["entries"].get(k) != db["entries"].get(k):
                continue
            if k in measured["entries"]:
                db["entries"][k] = measured["entries"][k]
            else:
                db["entries"].pop(k, None)
        db["scan"] = measured["scan"]
        # Bound old estimates when disposable workspaces have been removed.
        if "sizes" in db:
            db["sizes"] = {
                k: v
                for k, v in db["sizes"].items()
                if k in db["entries"] or Path(k).parent.is_dir()
            }
        before = summarize(db)
        affected = db if apply else copy.deepcopy(db)
        # A failed preflight blocks the entire pass. Recheck every candidate
        # immediately before removal even when the first scan succeeded.
        inspection = {"blocked_at": None, "retries": 0}
        if before["process_check"]["complete"]:
            gone, held = trim(affected, apply=apply, inspection=inspection)
        else:
            inspection["blocked_at"] = "preflight"
            gone = []
            held = {k: before["process_check"]["reason"] for k, _ in choose(affected)}
        if apply and gone:
            subprocess.run(["/usr/bin/sync", "-f", HOME], check=False, timeout=60)
        # This last observation is diagnostic only. Never replay a cleanup.
        report = {
            "applied": apply,
            "before": before,
            "after": summarize(affected),
            "blocked_at": inspection["blocked_at"],
            "workspace_retries": inspection["retries"],
            "removed": gone if apply else [],
            "would_remove": [] if apply else gone,
            "held": held,
        }
        final = report["after"]["process_check"]
        if not final["complete"]:
            final["reason"] = final["reason"].removesuffix(" Cleanup stopped.")
        if apply:
            if gone:
                report["net_free_change_gib"] = round(
                    report["after"]["free_gib"] - before["free_gib"], 3
                )
            store("last-sweep.json", report)
            event("sweep", removed=len(gone), skipped=len(held),
                  outcome=_health["sweep_outcome"](report), **report["after"])
            log = STATE / "events.jsonl"
            if log.stat().st_size > 4 * 1024 * 1024:
                os.replace(log, STATE / "events.previous.jsonl")
        print(json.dumps(report, indent=1))


def info(detail=False):
    with ledger() as db:
        out = summarize(db)
        out["pins"] = sorted(db["pins"])
        if detail:
            out["entries"] = [
                {
                    "path": k,
                    "logical_bytes": r["logical"],
                    "age_hours": round((time.time() - r["use"]) / HOUR, 2),
                    "estimated_gib": round(r["cost"] / GIB, 3),
                    "status": reasons(db, k, r, set()) or "managed",
                }
                for k, r in sorted(db["entries"].items())
            ]
        print(json.dumps(out, indent=2))


def pin(path, set_pin):
    w = Path(path).resolve(strict=True)
    need(
        w in REGISTERED and (w / "Cargo.toml").is_file(),
        "specify a registered Cargo workspace root",
    )
    with ledger() as db:
        if set_pin:
            db["pins"] = sorted(set(db["pins"]) | {str(w)})
        else:
            db["pins"] = [k for k in db["pins"] if k != str(w)]
            for item in db["entries"].values():
                if item["workspace"] == str(w):
                    item["use"] = time.time()
        event("pin" if set_pin else "unpin", workspace=str(w))
        print("Pinned" if set_pin else "Unpinned", w)


def cargo_paths(args):
    parts = args[: args.index("--")] if "--" in args else list(args)
    tool = [parts.pop(0)] if parts and parts[0].startswith("+") else []

    def vals(flag):
        return [
            p.split("=", 1)[1] if "=" in p else parts[i + 1]
            for i, p in enumerate(parts)
            if p.startswith(flag + "=") or (p == flag and i + 1 < len(parts))
        ]

    def last(flag, default):
        return (vals(flag) or [default])[-1]

    mode = last(
        "--profile",
        "release" if "--release" in parts or "-r" in parts or "bench" in parts else "debug",
    )
    mode = {"dev": "debug", "test": "debug", "bench": "release"}.get(mode, mode)
    need(re.fullmatch(r"[\w-]+", mode), "unsupported profile")
    cmd = [CARGO, *tool, "metadata", "--offline", "--no-deps", "--format-version", "1"]
    for flag in ("--manifest-path", "--config"):
        for v in vals(flag):
            cmd.extend((flag, v))
    meta = json.loads(subprocess.check_output(cmd, stderr=subprocess.DEVNULL, timeout=10))
    w = Path(meta["workspace_root"])
    need(w in REGISTERED, "workspace is not registered")
    explicit = last("--target-dir", None)
    build = meta.get("build_directory") or meta["target_directory"]
    if explicit and build == meta["target_directory"]:
        build = explicit
    root = Path(build).absolute()
    need(root == w / "target", "only a workspace-local target directory is supported")
    # Count other observed profiles. Only configured profiles are eligible for removal.
    need(
        root.resolve() == root and home_path(root) and not root.is_relative_to(STATE),
        "nonstandard cache root",
    )
    targets = vals("--target") or [os.environ.get("CARGO_BUILD_TARGET", "")]
    need(
        all(re.fullmatch(r"[\w.-]*", t) and t not in (".", "..") for t in targets),
        "unknown cross target",
    )
    need(targets == [""], "cross targets require a separate policy")
    return w, [root / mode / "incremental"]


def estimate(db, p):
    existing = db["entries"].get(str(p), {}).get("cost", 0)
    # Size the first reservation per profile, then use a high-water estimate.
    high = db.get("sizes", {}).get(str(p), 0)
    # Reuse is already charged. Reconcile any growth when the build exits.
    if existing:
        return existing
    return max(high, INITIAL)


def update_profiles(db, w, paths):
    for p in paths:
        k = str(p)
        current = refresh(p, db["entries"].get(k), w, True)
        if current is None:
            db["entries"].pop(k, None)
        else:
            db["entries"][k] = current
            sizes = db.setdefault("sizes", {})
            sizes[k] = max(current["cost"], sizes.get(k, 0))


def admit(db, request):
    w = request["workspace"]
    ask = request["pending"]
    same = {k for k, v in db["entries"].items() if v["workspace"] == w}
    if ENABLED and usage(db, ask) > LIMIT and host_visible():
        cand = choose(db, ask, same)
        if usage(db, ask) - sum(db["entries"][k]["cost"] for k, _ in cand) <= LIMIT:
            trim(db, ask, same, True)
    fits = usage(db, ask) <= LIMIT
    if fits:
        request["paths"] = ask
    request["admitted"] = fits
    del request["pending"]
    event("start", workspace=w, profiles=list(ask), cached=fits, reserved=usage(db))
    return fits


def pressure():
    # The path unit consumes a fixed signal. It never accepts a command or a path to delete.
    with ledger() as db:
        (STATE / "pressure").unlink(missing_ok=True)
        for req in db["leases"].values():
            if "pending" in req:
                admit(db, req)


def start_build(w, paths, key):
    with ledger() as db:
        need(db["scan"] > 0, "missing inventory")
        update_profiles(db, w, paths)
        ask = {str(p): estimate(db, p) for p in paths}
        request = {
            "workspace": str(w),
            "started": time.time(),
            "paths": {k: 0 for k in ask},
            "pending": ask,
        }
        db["leases"][key] = request
        if not ENABLED or usage(db, ask) <= LIMIT or host_visible():
            return admit(db, request)
        # Sandboxed clients lack a complete process list. An installed user worker
        # independently applies the identical eligibility checks, or we stay uncached.
        (STATE / "pressure").touch(mode=0o600)
    for _ in range(40):
        time.sleep(0.15)
        with (STATE / "ledger.json").open() as f:
            row = json.load(f)["leases"].get(key, {})
        if "admitted" in row:
            return row["admitted"]
    with ledger() as db:
        request = db["leases"][key]
        if "admitted" in request:
            return request["admitted"]
        request.pop("pending", None)
        request["admitted"] = False
        event("uncached", reason="pressure worker did not respond", workspace=str(w))
    return False


def finish_build(w, paths, key):
    with ledger() as db:
        db["leases"].pop(key, None)
        update_profiles(db, w, paths)
        event("finish", workspace=str(w), estimate=usage(db))


def cargo(args):
    # Keep the Rustup proxy path intact. Never install this launcher as cargo.
    need(
        Path(CARGO).is_absolute() and Path(CARGO).name == "cargo" and os.access(CARGO, os.X_OK),
        "set cache.cargo to the absolute path of the real cargo executable",
    )
    need(not os.path.samefile(CARGO, HOME / ".local/bin/offload-cargo"), "recursive launcher path")
    parts = args[: args.index("--")] if "--" in args else list(args)
    commands = {
        "b",
        "build",
        "c",
        "check",
        "test",
        "t",
        "r",
        "run",
        "bench",
        "rustc",
        "rustdoc",
        "doc",
        "clippy",
        "fix",
        "nextest",
        "xtask",
    }
    if (
        not commands.intersection(parts)
        or "--help" in parts
        or "-h" in parts
        or os.environ.get("CARGO_INCREMENTAL") == "0"
    ):
        os.execv(CARGO, [CARGO, *args])
    key = os.urandom(16).hex()
    lease = None
    try:
        w, paths = cargo_paths(args)
        mkdir()
        lease = (STATE / key).open("x")
        fcntl.flock(lease, fcntl.LOCK_EX)
        fits = start_build(w, paths, key)
    except (OSError, Hold, ValueError, KeyError, subprocess.SubprocessError) as e:
        if lease:
            lease.close()
            (STATE / key).unlink(missing_ok=True)
        print(
            "Offload cannot reserve an incremental cache. Running this build uncached.",
            str(e),
            file=sys.stderr,
        )
        os.environ["CARGO_INCREMENTAL"] = "0"
        os.execv(CARGO, [CARGO, *args])
    env = os.environ.copy()
    if not fits:
        env["CARGO_INCREMENTAL"] = "0"
        print(
            "Offload budget full. This build will run without incremental caching.", file=sys.stderr
        )
    try:
        rc = subprocess.call([CARGO, *args], env=env, pass_fds=(lease.fileno(),))
        return rc if rc >= 0 else 128 - rc
    finally:
        try:
            finish_build(w, paths, key)
        except (Hold, OSError, ValueError, KeyError, TypeError) as e:
            print("Offload will reconcile this build on its next scan.", str(e), file=sys.stderr)
        finally:
            lease.close()
            (STATE / key).unlink(missing_ok=True)


def main(args):
    if args in (["check-processes"], ["check-inspector"], ["use-inspector"]):
        return diagnostic_command(args)
    configure()
    if args in (["health"], ["monitor"]):
        return health_command(args, ENABLED)
    if args and args[0] == "cargo":
        return cargo(args[1:])
    os.umask(0o077)
    if args == ["pressure"]:
        return pressure()
    if args in [[], ["status"], ["list"]]:
        info(args == ["list"])
    elif args in [["plan"], ["sweep"]]:
        sweep(args[0] == "sweep")
    elif len(args) == 2 and args[0] in ("pin", "unpin"):
        pin(args[1], args[0] == "pin")
    else:
        print("offload-cache [status | list | check-processes | check-inspector | use-inspector | health | plan | sweep | pin WORKSPACE | unpin WORKSPACE]")
        return 0 if args == ["--help"] else 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (Hold, OSError, ValueError, KeyError, TypeError) as e:
        sys.exit("Offload stopped. " + str(e))
