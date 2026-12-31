"""Index completed outputs privately and return verified paths. Never change media."""

import argparse
import contextlib
import hashlib
import os
import sqlite3
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from output import project_name, BASE, FLAGS, PROJECTS, ROOT, SECTIONS, SHARE, verify
from settings import STATE

# Only durable results explicitly registered by the operator are eligible.
ELIGIBLE = {value for key, value in SECTIONS.items() if key != "review"}
FILE_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW


def fingerprint(fd):
    def stamp():
        s = os.fstat(fd)
        if not stat.S_ISREG(s.st_mode):
            raise ValueError("Expected a regular file")
        return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)

    before = stamp()
    with os.fdopen(os.dup(fd), "rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if before != stamp():
        raise ValueError("File changed while hashing")
    return before[2], digest


def local_digest(path):
    fd = os.open(path, FILE_FLAGS)
    try:
        return fingerprint(fd)
    finally:
        os.close(fd)


def project_digest(project, path):
    """Check the mount and every component. A stale index is never proof."""
    parts = Path(path).relative_to(Path(ROOT) / BASE / project).parts
    if len(parts) < 2 or parts[0] not in ELIGIBLE or any(p in ("", ".", "..") for p in parts):
        raise ValueError("Use a durable file in the same project, outside review folders")
    with contextlib.ExitStack() as stack:
        fd = os.open(ROOT, FLAGS)
        stack.callback(os.close, fd)
        verify(fd, False)
        for name in (BASE, project, *parts[:-1]):
            fd = os.open(name, FLAGS, dir_fd=fd)
            stack.callback(os.close, fd)
            verify(fd, False)
        file_fd = os.open(parts[-1], FILE_FLAGS, dir_fd=fd)
        stack.callback(os.close, file_fd)
        verify(file_fd, False)
        result = fingerprint(file_fd)
        if not os.path.samestat(os.fstat(file_fd), os.stat(path, follow_symlinks=False)):
            raise ValueError("File replaced while hashing")
        return result


def find(db, scope, project, signature, recipe=False):
    if recipe:
        rows = db.execute(
            "SELECT path, size, digest FROM outputs WHERE scope=? AND recipe=?", (scope, signature)
        ).fetchall()
        if len({(s, h) for _, s, h in rows}) > 1:
            raise ValueError(
                "Same recipe produced different outputs. Inspect the inputs and settings."
            )
    else:
        rows = db.execute(
            "SELECT path, size, digest FROM outputs WHERE scope=? AND size=? AND digest=?",
            (scope, *signature),
        )
    for name, size, digest in rows:
        try:
            if project_digest(project, name) == (size, digest):
                return name
        except FileNotFoundError:
            continue
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["record", "match", "lookup"])
    parser.add_argument("project")
    parser.add_argument(
        "file", type=Path, help="Finished NAS output, source file, or recipe file, respectively"
    )
    parser.add_argument(
        "--recipe", type=Path, help="Complete deterministic input manifest for record only"
    )
    args = parser.parse_args()
    args.project = project_name(args.project)
    if args.project not in PROJECTS:
        parser.error("Choose a registered project")
    if args.recipe and args.action != "record":
        parser.error("--recipe belongs to record")
    os.umask(0o077)
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (
        STATE.resolve() != STATE
        or STATE.stat().st_uid != os.getuid()
        or STATE.stat().st_mode & 0o077
    ):
        raise ValueError("Expected a private state directory")
    scope = repr((ROOT, SHARE, BASE, args.project))
    # Verify the share even on an index miss. No SSD fallback on a mount error.
    root_fd = os.open(ROOT, FLAGS)
    try:
        verify(root_fd, False)
    finally:
        os.close(root_fd)
    with contextlib.closing(sqlite3.connect(STATE / "reuse.sqlite", timeout=15)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS outputs(
            scope TEXT, path TEXT, size INTEGER, digest TEXT, recipe TEXT,
            PRIMARY KEY(scope,path))""")
        db.execute("CREATE INDEX IF NOT EXISTS content_idx ON outputs(scope,size,digest)")
        db.execute("CREATE INDEX IF NOT EXISTS recipe_idx ON outputs(scope,recipe)")
        if args.action == "record":
            path = str(args.file.absolute())
            size, digest = project_digest(args.project, path)
            recipe = local_digest(args.recipe)[1] if args.recipe else None
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute(
                "SELECT size,digest,recipe FROM outputs WHERE scope=? AND path=?", (scope, path)
            ).fetchone()
            if prior and prior != (size, digest, recipe):
                raise ValueError(
                    "This path was registered with different content or settings. Use a new run."
                )
            existing = find(db, scope, args.project, (size, digest))
            db.execute(
                "INSERT OR IGNORE INTO outputs VALUES (?,?,?,?,?)",
                (scope, path, size, digest, recipe),
            )
            if existing and existing != path:
                print(
                    "An identical registered file already exists. Both files were preserved.",
                    file=sys.stderr,
                )
            print(existing or path)
            return 0
        signature = local_digest(args.file)
        by_recipe = args.action == "lookup"
        match = find(db, scope, args.project, signature[1] if by_recipe else signature, by_recipe)
        if match:
            print(match)
            return 0
        print("No verified match.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError, sqlite3.Error, StopIteration) as err:
        print("Reuse check stopped.", err, file=sys.stderr)
        sys.exit(2)
