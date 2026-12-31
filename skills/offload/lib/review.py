"""Start, save, protect or explicitly finish an isolated one-time NAS review."""

import argparse
import datetime
import fcntl
import hashlib
import json
import os
import re
import runpy
import secrets
import stat
import sys
from pathlib import Path

helper = runpy.run_path(str(Path(__file__).resolve().with_name("output.py")))
ROOT = Path(helper["ROOT"])
FLAGS = helper["FLAGS"]
verify = helper["verify"]
state = Path.home() / ".local/state/offload-kit/reviews"
marker = ".creative-one-time.json"
_processes = runpy.run_path(str(Path(__file__).resolve().with_name("offload_processes.py")))
_health = runpy.run_path(str(Path(__file__).resolve().with_name("offload_health.py")))
inspector_state = state.parent
review_base = ROOT / helper["BASE"]


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def write(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())


def save(path, data):
    temp = path.with_suffix("." + secrets.token_hex(6))
    write(temp, data)
    temp.replace(path)


def parts(r):
    require(r["project"] in helper["PROJECTS"], "Project no longer registered.")
    return [
        helper["BASE"],
        helper["component"](r["project"]),
        helper["SECTIONS"]["review"],
        "One-Time",
        r["id"],
    ]


def location(r):
    return ROOT.joinpath(*parts(r))


# Legacy IDs end in 12 hex digits. The longer suffix also stops legacy commands
# from changing new reviews even before they reach the versioned marker.
FORMAT_VERSION = 2
REVIEW_ID = re.compile(r"[0-9]{8}T[0-9]{6}Z_[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}_([0-9a-f]{12}|[0-9a-f]{16})")
PROTECTED = "Unknown or inconsistent review record. Preserve the folder and check the original version."


def unique_fields(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "Duplicate review fields. Preserve the folder.")
    return data


def scope(r):
    # Bind the configured source, mount and complete relative path without
    # exposing any of them in the marker on the share.
    address = [str(ROOT), helper["SHARE"], *parts(r)]
    return hashlib.sha256(json.dumps(address, separators=(",", ":")).encode()).hexdigest()


def check_record(r, name):
    match = REVIEW_ID.fullmatch(name)
    require(match and isinstance(r, dict) and r.get("id") == name, PROTECTED)
    require(r.get("status") in ("open", "held", "saved", "finished"), PROTECTED)
    fields = {"id", "created", "project", "ino", "status"}
    if r["status"] != "finished":
        fields.add("token")
        require(isinstance(r.get("token"), str) and re.fullmatch("[0-9a-f]{48}", r["token"]), PROTECTED)
    versioned = len(match[1]) == 16
    if versioned:
        fields.update(("format_version", "scope"))
        require(type(r.get("format_version")) is int and r["format_version"] == FORMAT_VERSION, PROTECTED)
    # Never project unknown fields away. A future flag may prohibit deletion.
    require(set(r) == fields, PROTECTED)
    require(type(r["ino"]) is int and r["ino"] > 0, PROTECTED)
    require(isinstance(r["project"], str) and re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,63}", r["project"]), PROTECTED)
    require(isinstance(r["created"], str), PROTECTED)
    when = datetime.datetime.fromisoformat(r["created"])
    require(when.utcoffset() == datetime.timedelta(0) and
            when.strftime("%Y%m%dT%H%M%SZ_") == name[:17], PROTECTED)
    if versioned:
        require(r["scope"] == scope(r), "Review destination changed. Check the original share and mapping.")
    return r


def load_record(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(fd)
        require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_uid == os.getuid()
                and not s.st_mode & 0o077 and s.st_size < 4096, PROTECTED)
        return check_record(json.load(f, object_pairs_hook=unique_fields), path.stem)


def record(r):
    check_record(r, r["id"])
    return {key: value for key, value in r.items() if key not in ("ino", "status")}


def listing():
    for file in sorted(state.glob("*.json"), reverse=True):
        try:
            r = load_record(file)
            if r["status"] == "finished":
                continue
            p = location(r)
        except (ValueError, OSError, KeyError, TypeError, OverflowError, RecursionError):
            yield "protected", file.stem, None, ""
        else:
            yield r["status"], r["id"], p, r["project"]


def start(project, task):
    project = helper["component"](project)
    task = helper["component"](task)
    now = datetime.datetime.now(datetime.UTC)
    name = now.strftime("%Y%m%dT%H%M%SZ_") + task + "_" + secrets.token_hex(8)
    r = {
        "project": project,
        "id": name,
        "token": secrets.token_hex(24),
        "created": now.isoformat(),
        "status": "open",
        "format_version": FORMAT_VERSION,
    }
    r["scope"] = scope(r)
    p = Path(helper["allocate"](parts(r), True))
    require(p == location(r), "Unexpected run location")
    folder = os.open(p, FLAGS)
    try:
        verify(folder, True)
        r["ino"] = os.fstat(folder).st_ino
        fd = os.open(
            marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder
        )
        with os.fdopen(fd, "w") as f:
            json.dump(record(r), f)
            f.flush()
            os.fsync(f.fileno())
        verify(folder, True)
        require(p.stat().st_ino == r["ino"], "Review path changed.")
    finally:
        os.close(folder)
    write(state / (name + ".json"), r)
    print("One-time review ID · " + name, file=sys.stderr)
    print(p)
    return r


def open_parent(r):
    fd = os.open(ROOT, FLAGS)
    try:
        verify(fd, True)
        for part in parts(r)[:-1]:
            child = os.open(part, FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            verify(fd, True)
        return fd
    except BaseException:
        os.close(fd)
        raise


def selection():
    base = _health["review_selection"](inspector_state)
    require(base is None or base == str(review_base), "Review inspector mapping changed.")
    return base


def preflight(enable=False):
    require(_processes["host_visible"](), "Run the review check from a host shell.")
    base = selection()
    if enable or base is not None:
        fd = os.open(review_base, FLAGS)
        try:
            verify(fd, True)
            require(review_base.resolve() == review_base, "Unexpected review base.")
            _health["review_probe"](review_base)
            verify(fd, True)
        finally:
            os.close(fd)
        if enable and base is None:
            inspector_state.mkdir(mode=0o700, parents=True, exist_ok=True)
            s = inspector_state.stat()
            require(inspector_state.resolve() == inspector_state and s.st_uid == os.getuid()
                    and not s.st_mode & 0o077, "Review settings must be private.")
            write(inspector_state / "review-inspector-v1.json",
                  {"mode": "review-v1", "base": str(review_base)})
        print("Review inspector available. No review has been approved or removed.")
    else:
        _processes["paths"](top=None)
        print("Direct review scan available. No review has been approved or removed.")


def idle(path, review_fd):
    if selection() is not None:
        _health["review_idle"](path, review_fd)
        return
    for name in _processes["paths"](exclude_fd=review_fd, top=path):
        require(
            name != str(path) and not name.startswith(str(path) + "/"),
            "Review is still in use. Close its writer or viewer first.",
        )


def inspect(fd, top=True):
    verify(fd, True)
    tree = {}
    for name in os.listdir(fd):
        require(
            name not in (".git", ".keep", ".failed", "KEEP", "FAILED"),
            "Protected or failed run. No deletion.",
        )
        if top and name == marker:
            continue
        s = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISDIR(s.st_mode):
            sub = os.open(name, FLAGS, dir_fd=fd)
            try:
                tree[name] = (s.st_ino, inspect(sub, False))
            finally:
                os.close(sub)
        else:
            require(
                stat.S_ISREG(s.st_mode) and s.st_nlink == 1,
                "Linked or special file found. No deletion.",
            )
            tree[name] = (s.st_ino, (s.st_size, s.st_mtime_ns, s.st_ctime_ns))
    return tree


def retire(fd, tree):
    verify(fd, True)
    for name, (ino, item) in tree.items():
        s = os.stat(name, dir_fd=fd, follow_symlinks=False)
        require(s.st_ino == ino, "Review changed during cleanup.")
        if isinstance(item, dict):
            child = os.open(name, FLAGS, dir_fd=fd)
            try:
                require(os.fstat(child).st_ino == ino, "Folder changed during cleanup.")
                retire(child, item)
            finally:
                os.close(child)
            os.rmdir(name, dir_fd=fd)
        else:
            require(
                stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and (s.st_size, s.st_mtime_ns, s.st_ctime_ns) == item,
                "Review file changed during cleanup.",
            )
            os.unlink(name, dir_fd=fd)


def validate(fd, r):
    expected = record(r)
    verify(fd, True)
    require(os.fstat(fd).st_ino == r["ino"], "Review folder replaced.")
    m = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(m, "rb") as f:
        s = os.fstat(m)
        require(
            stat.S_ISREG(s.st_mode)
            and s.st_nlink == 1
            and s.st_size < 2048
            and json.dumps(json.load(f, object_pairs_hook=unique_fields), sort_keys=True)
            == json.dumps(expected, sort_keys=True),
            "Review marker mismatch.",
        )


def change(action, name):
    require(REVIEW_ID.fullmatch(name), "Specify one exact review ID from creative-review list.")
    path = state / (name + ".json")
    r = load_record(path)
    require(
        r["id"] == name and r["status"] in ("open", "held"),
        "Saved and finished reviews are protected.",
    )
    if action in ("keep", "hold", "reopen"):
        if action == "reopen":
            require(r["status"] == "held", "The review is not held.")
        r["status"] = {"hold": "held", "keep": "saved", "reopen": "open"}[action]
        save(path, r)
        print(r["status"], location(r))
        return
    require(
        action in ("check", "finish") and r["status"] == "open",
        "A held review must be explicitly reopened first.",
    )
    require(
        _processes["host_visible"](),
        "Finish from a host shell with a full process view.",
    )
    parent = open_parent(r)
    try:
        fd = os.open(name, FLAGS, dir_fd=parent)
        try:
            validate(fd, r)
            tree = inspect(fd)
            mode = selection()
            idle(location(r), fd)
            validate(fd, r)
            require(inspect(fd) == tree, "Review changed. Stop the writer first.")
            require(load_record(path) == r, "Review protections changed during cleanup.")
            require(selection() == mode, "Review inspection settings changed.")
            require(_processes["host_visible"](), "Process visibility changed. Preserve this review.")
            current_parent = open_parent(r)
            try:
                require(os.path.samestat(os.fstat(current_parent), os.fstat(parent)),
                        "Review parent changed during inspection.")
            finally:
                os.close(current_parent)
            require(os.path.samestat(os.fstat(fd), os.stat(name, dir_fd=parent, follow_symlinks=False)),
                    "Review directory changed.")
            if action == "check":
                print("Local checks passed. No approval saved or files removed. Check other clients separately.")
                return
            require(action == "finish", "Explicit finish and one exact open review ID required.")
            retire(fd, tree)
            validate(fd, r)
            require(os.listdir(fd) == [marker], "New content appeared during cleanup.")
            os.unlink(marker, dir_fd=fd)
        finally:
            os.close(fd)
        require(
            os.stat(name, dir_fd=parent, follow_symlinks=False).st_ino == r["ino"],
            "Folder changed during cleanup.",
        )
        os.rmdir(name, dir_fd=parent)
    finally:
        os.close(parent)
    r["status"] = "finished"
    r.pop("token")
    save(path, r)
    print("Finished and removed one-time review", name)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    actions = p.add_subparsers(dest="action", required=True)
    init = actions.add_parser("start", help="Create a disposable review and print its NAS path")
    init.add_argument("project", type=helper["project_name"])
    init.add_argument("task", type=helper["component"])
    actions.add_parser("use-inspector", help="Opt in to the installed review inspector only")
    actions.add_parser("check", help="Check local visibility or one exact open review without deletion").add_argument("id", nargs="?")
    actions.add_parser("list", help="Show review IDs, state and paths")
    for a, desc in [
        ("finish", "Delete a single open one-time review now"),
        ("keep", "Permanently protect a review in place"),
        ("hold", "Protect an unresolved issue"),
        ("reopen", "Reopen a held review after resolution"),
    ]:
        actions.add_parser(a, help=desc).add_argument("id")
    args = p.parse_args()
    os.umask(0o077)
    if args.action == "use-inspector" or (args.action == "check" and args.id is None):
        preflight(enable=args.action == "use-inspector")
        return
    if args.action != "check":
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(
        state.resolve() == state
        and state.stat().st_uid == os.getuid()
        and not state.stat().st_mode & 0o077,
        "Review registry must be private.",
    )
    if args.action == "check":
        change("check", args.id)
        return
    with open(state / "lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == "start":
            start(args.project, args.task)
        elif args.action == "list":
            for status, ident, folder, _ in listing():
                print(status, ident, folder or "(check original record and mapping)", sep="\t")
        else:
            change(args.action, args.id)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, KeyError, StopIteration, TypeError, OverflowError, RecursionError) as exc:
        sys.exit("Review action stopped. " + str(exc))
