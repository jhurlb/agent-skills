"""One cache visibility question on an authenticated systemd socket. Linux only.

Installed as a root-owned standalone file. No imports from Offload, the caller,
or the workspace. No pathname from a request is ever opened.
"""
import os
from pathlib import Path
import socket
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
    lines = [s.split() for s in Path("/proc/self/mountinfo").read_bytes().splitlines()
             if s.split()[4] == b"/proc"]
    if len(lines) != 1 or lines[0][-3] != b"proc":
        return False
    opts = lines[0][5].split(b",") + lines[0][-1].split(b",")
    return all(not s.startswith(b"hidepid=") or s in (b"hidepid=0", b"hidepid=off")
               for s in opts)


def process_busy(proc, top):
    directory = proc / "fd"
    for link in (proc / "cwd", proc / "exe", *directory.iterdir()):
        try:
            name = os.readlink(os.fsencode(link))
        except (FileNotFoundError, ProcessLookupError):
            if link.parent == directory:
                try:
                    link.lstat()
                except (FileNotFoundError, ProcessLookupError):
                    continue
            raise
        if top and (name == top or name.startswith(top + b"/") or name == top + b" (deleted)"):
            return True
    return False


def scan(uid, pid, top):
    """The cleaner holds Cargo descriptors, so exempt only that socket peer."""
    if not visible():
        return b"unknown"
    peer = False
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            ids, dead = status(proc)
            if int(proc.name) == pid:
                peer = not dead and ids == (uid,) * 4
                continue
            if uid not in ids or dead:
                continue
            if process_busy(proc, top):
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
    version, number, top = request.split(b"\0", 2)
    if version != b"workspace-v1" or not number.isdigit() or len(number) > 9:
        return b"unknown"
    if (not scope.startswith(b"/") or scope.endswith(b"/")
            or not top.startswith(scope + b"/")
            or any(p in (b"", b".", b"..") for p in top[1:].split(b"/"))):
        return b"outside"
    # Only an open directory in the calling process, never an arbitrary PID.
    descriptor = Path("/proc") / str(pid) / "fd" / str(int(number))
    flags = next(int(line.split()[1], 8) for line in
                 (descriptor.parent.parent / "fdinfo" / descriptor.name).read_bytes().splitlines()
                 if line.startswith(b"flags:"))
    required = os.O_PATH | os.O_DIRECTORY
    if (flags & required) != required or os.readlink(os.fsencode(descriptor)) != top:
        return b"unknown"
    outcome = scan(uid, pid, top)
    if os.readlink(os.fsencode(descriptor)) != top:
        return b"unknown"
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
