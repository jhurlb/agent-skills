"""One cache or review visibility question on an authenticated systemd socket. Linux only.

Installed as a root-owned standalone file. No imports from Offload, the caller,
or the workspace. No pathname from a request is ever opened.
"""
import os
from pathlib import Path
import re
import socket
import stat
import struct
import sys


def status(proc):
    fields = {}
    for line in (proc / "status").read_bytes().splitlines():
        key, _, value = line.partition(b":")
        if key in (b"Uid", b"State", b"Threads"):
            fields[key] = value.split()
    ids = tuple(map(int, fields[b"Uid"]))
    if len(ids) != 4:
        raise ValueError
    dead = fields[b"State"][0] in (b"Z", b"X") and fields[b"Threads"] == [b"1"]
    return ids, dead


def visible():
    if Path("/proc/1/comm").read_bytes().strip() != b"systemd":
        return False
    mount = None
    with open("/proc/self/mountinfo", "rb") as table:
        for line in table:
            fields = line.split()
            if fields[4] == b"/proc":
                if mount is not None:
                    return False
                mount = fields
    if mount is None or mount[-3] != b"proc":
        return False
    opts = mount[5].split(b",") + mount[-1].split(b",")
    return all(not s.startswith(b"hidepid=") or s in (b"hidepid=0", b"hidepid=off")
               for s in opts)


def process_busy(proc, top, exclude=None):
    # A filesystem daemon may have hundreds of thousands of open handles.
    # Stream every entry, including on a readiness probe. A failed read is
    # uncertainty unless we can confirm the descriptor has gone away.
    prefix = top + b"/" if top else None
    deleted = top + b" (deleted)" if top else None
    for link in (proc / "cwd", proc / "exe"):
        name = os.readlink(os.fsencode(link))
        if top and (name == top or name == deleted or name.startswith(prefix)):
            return True
    directory = proc / "fd"
    skip = exclude.name if exclude is not None and exclude.parent == directory else None
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        with os.scandir(fd) as entries:
            for entry in entries:
                if entry.name == skip:
                    continue
                key = os.fsencode(entry.name)
                try:
                    name = os.readlink(key, dir_fd=fd)
                except (FileNotFoundError, ProcessLookupError):
                    try:
                        os.stat(key, dir_fd=fd, follow_symlinks=False)
                    except (FileNotFoundError, ProcessLookupError):
                        continue
                    raise
                if top and (name == top or name == deleted or name.startswith(prefix)):
                    return True
    finally:
        os.close(fd)
    return False


def scan(uid, pid, top, review_fd=None):
    """Cargo holds multiple locks. For reviews exclude just the verified directory FD."""
    if not visible():
        return b"unknown"
    peer = False
    with os.scandir("/proc") as processes:
        for entry in processes:
            if not entry.name.isdecimal():
                continue
            proc = Path(entry.path)
            try:
                ids, dead = status(proc)
                if int(proc.name) == pid:
                    peer = not dead and ids == (uid,) * 4
                    if not peer:
                        return b"unknown"
                    if review_fd is None:
                        continue
                if uid not in ids or dead:
                    continue
                if process_busy(proc, top, review_fd):
                    return b"busy"
                if status(proc)[0] != ids:
                    return b"unknown"
            except (FileNotFoundError, ProcessLookupError):
                try:
                    if not status(proc)[1]:
                        return b"unknown"
                except (FileNotFoundError, ProcessLookupError):
                    try:
                        proc.stat()
                    except (FileNotFoundError, ProcessLookupError):
                        continue
                    return b"unknown"
    return b"idle" if peer else b"unknown"


def review_scope(uid):
    path = Path(f"/etc/offload-inspect-{uid}.reviews")
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
            or info.st_size > 4096 or info.st_nlink != 1):
        raise ValueError
    base = path.read_bytes().removesuffix(b"\n")
    if (not base.startswith(b"/") or b"\n" in base or b"\0" in base
            or len(base.split(b"/")) < 3
            or any(c in (b"", b".", b"..") for c in base[1:].split(b"/"))):
        raise ValueError
    return base


def review_path(base, top):
    if not top.startswith(base + b"/"):
        return False
    return re.fullmatch(
        rb"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}/04-Review/One-Time/"
        rb"[0-9]{8}T[0-9]{6}Z_[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}_"
        rb"(?:[a-f0-9]{12}|[a-f0-9]{16})", top[len(base)+1:]) is not None


def answer(uid, scope, conn):
    pid, user, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid <= 0 or user != uid or pid <= 1 or os.getuid() in (uid, 0):
        return b"unknown"
    request = b""
    while len(request) <= 4200:
        part = os.read(conn.fileno(), 4201 - len(request))
        if not part:
            break
        request += part
    if len(request) > 4200:
        return b"unknown"
    if request == b"probe-v1":
        return b"ready" if scan(uid, pid, None) == b"idle" else b"unknown"
    if request.startswith(b"review-probe-v1\0"):
        if request.split(b"\0", 1)[1] != review_scope(uid):
            return b"outside"
        return b"reviewok" if scan(uid, pid, None) == b"idle" else b"unknown"
    version, number, top = request.split(b"\0", 2)
    if not number.isdigit() or len(number) > 9 or str(int(number)).encode() != number:
        return b"unknown"
    review = version == b"review-v1"
    if review:
        if not review_path(review_scope(uid), top):
            return b"outside"
    elif version != b"workspace-v1":
        return b"unknown"
    elif (not scope.startswith(b"/") or scope.endswith(b"/")
            or not top.startswith(scope + b"/")
            or any(p in (b"", b".", b"..") for p in top[1:].split(b"/"))):
        return b"outside"
    # Only an open directory in the calling process, never an arbitrary PID.
    descriptor = Path("/proc") / str(pid) / "fd" / str(int(number))
    with (descriptor.parent.parent / "fdinfo" / descriptor.name).open("rb") as info:
        flags = next(int(line.split()[1], 8) for line in info if line.startswith(b"flags:"))
    required = os.O_DIRECTORY | (os.O_NOFOLLOW if review else os.O_PATH)
    if review and flags & (os.O_ACCMODE | os.O_PATH):
        return b"unknown"
    if (flags & required) != required or os.readlink(os.fsencode(descriptor)) != top:
        return b"unknown"
    outcome = scan(uid, pid, top, descriptor if review else None)
    if os.readlink(os.fsencode(descriptor)) != top:
        return b"unknown"
    if review and outcome == b"idle":
        return b"clear"
    return outcome


if __name__ == "__main__":
    reply = b"unknown"
    try:
        uid = int(sys.argv[1])
        scope = Path(f"/etc/offload-inspect-{uid}.scope").read_bytes().rstrip(b"\n")
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM, fileno=0)
        reply = answer(uid, scope, connection)
    except Exception:
        # Never expose exception text, process data or filesystem paths.
        pass
    os.write(0, reply)
