"""User-side inspector protocol and read-only health checks for the cache."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import struct
import subprocess
import sys
import time


class Unavailable(ValueError):
    pass


def selected(state):
    marker = state / "inspector-v1.json"
    try:
        mode = marker.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(mode.st_mode) or mode.st_uid != os.getuid()
            or mode.st_mode & 0o077 or marker.resolve() != marker
            or json.loads(marker.read_bytes()) != {"mode": "inspector-v1"}):
        raise Unavailable("Invalid inspection setting. Cleanup stopped.")
    return True


def exchange(message):
    uid = os.getuid()
    path = Path(f"/run/offload-inspect-{uid}.sock")
    entry = path.lstat()
    if (uid == 0 or path.resolve() != path or not stat.S_ISSOCK(entry.st_mode)
            or entry.st_uid != uid or stat.S_IMODE(entry.st_mode) != 0o600):
        raise Unavailable("Untrusted inspection socket. Cleanup stopped.")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(7)
        client.connect(str(path))
        pid, user, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if pid != 1 or user != 0:
            raise Unavailable("Unexpected inspection peer. Cleanup stopped.")
        client.sendall(message)
        client.shutdown(socket.SHUT_WR)
        reply = b""
        while len(reply) <= 8:
            part = client.recv(9 - len(reply))
            if not part:
                break
            reply += part
        return reply


def inspect(top=None):
    if top is None:
        if exchange(b"probe-v1") == b"ready":
            return set()
    else:
        with contextlib.ExitStack() as stack:
            fd = os.open(top, os.O_PATH | os.O_NOFOLLOW | os.O_DIRECTORY)
            stack.callback(os.close, fd)
            path = os.fsencode(top)
            link = os.fsencode(f"/proc/self/fd/{fd}")
            if os.readlink(link) != path:
                raise Unavailable("Workspace identity changed. Cleanup stopped.")
            reply = exchange(b"workspace-v1\0" + str(fd).encode() + b"\0" + path)
            if os.readlink(link) != path or not os.path.samestat(os.fstat(fd), os.lstat(top)):
                raise Unavailable("Workspace identity changed. Cleanup stopped.")
            if reply == b"idle":
                return set()
            if reply == b"busy":
                return {str(top)}
            if reply == b"outside":
                raise Unavailable("Workspace outside inspector scope. Cleanup stopped.")
    raise Unavailable("Incomplete inspector result. Cleanup stopped.")


def diagnostics(processes, state, force=False):
    result = {"complete": False, "review_complete": False, "mode": "direct"}
    try:
        processes["paths"](skip_self=True)
        result.update(complete=True, review_complete=True)
    except processes["IncompleteView"] as exc:
        result["reason"] = str(exc)
    try:
        if force or selected(state):
            result.update(complete=False, mode="inspector")
            if not processes["host_visible"]():
                raise Unavailable("Restricted process view. Run cleanup from the host.")
            inspect()
            result.update(complete=True)
            result.pop("reason", None)
    except (OSError, ValueError) as exc:
        result.update(complete=False, reason=error(exc))
    return result


def error(exc):
    if isinstance(exc, Unavailable):
        return str(exc)
    return f"Inspector unavailable ({type(exc).__name__}). Cleanup stopped."


def health(state, home, check, enabled, limit):
    """Never rewrite the ledger. A past success cannot authorize an eviction."""
    now = time.time()
    issues = []
    last = state / "last-sweep.json"
    age = estimate = None
    if not check["complete"]:
        issues.append("inspection blocked")
    try:
        age = int(now - last.stat().st_mtime)
        report = json.loads(last.read_bytes())
        if report.get("applied") is not True or not report["after"]["process_check"]["complete"]:
            issues.append("last sweep blocked")
        if any("inspector" in str(reason).lower() or "process view" in str(reason).lower()
               for reason in report["held"].values()):
            issues.append("inspection hold in last sweep")
        estimate = float(report["after"]["estimated_gib"])
        if estimate >= 0.9 * limit:
            issues.append("cache near budget")
        if enabled and not 0 <= age <= 75 * 60:
            issues.append("sweep overdue")
    except FileNotFoundError:
        if enabled:
            issues.append("no completed sweep")
    except (AttributeError, TypeError, KeyError, OSError, ValueError):
        issues.append("unreadable sweep report")
    free = shutil.disk_usage(home)
    if free.free < max(5 * (1 << 30), free.total * 0.05):
        issues.append("low local disk space")
    return dict(ok=not issues, issues=issues, cache_check=check, automatic_cleanup=enabled,
                last_sweep_seconds_ago=age, last_estimated_gib=estimate, budget_gib=limit,
                free_gib=round(free.free / (1 << 30), 2))


def warn(state, report, store):
    """The independent watchdog also catches a stopped or failing sweep timer."""
    now = time.time()
    try:
        previous = json.loads((state / "health.json").read_bytes())
        last = float(previous["notified_at"])
        old = previous["issues"]
    except (TypeError, ValueError, OSError, KeyError):
        last, old = 0, []
    issues = report["issues"]
    changed = issues != old
    if changed or (issues and not 0 <= now - last < 6 * 3600):
        message = ", ".join(issues) if issues else "Cache checks recovered"
        print("Offload:", message, file=sys.stderr)
        if os.access("/usr/bin/notify-send", os.X_OK):
            try:
                subprocess.run(["/usr/bin/notify-send", "-a", "Offload", "Offload cache",
                                message + ". Run offload-cache health."], timeout=4, check=False)
            except (OSError, subprocess.TimeoutExpired):
                pass
        last = now
    store("health.json", dict(report, checked_at=now, notified_at=last))
