"""User-side inspector protocol and read-only health checks for caches and reviews."""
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


def exchange(message, *, deadline=None):
    uid = os.getuid()
    path = Path(f"/run/offload-inspect-{uid}.sock")
    entry = path.lstat()
    if (uid == 0 or path.resolve() != path or not stat.S_ISSOCK(entry.st_mode)
            or entry.st_uid != uid or stat.S_IMODE(entry.st_mode) != 0o600):
        raise Unavailable("Untrusted inspection socket. Cleanup stopped.")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        def limit():
            remaining = 7 if deadline is None else deadline - time.monotonic()
            if remaining <= 0:
                raise Unavailable("Inspector retry window elapsed.")
            client.settimeout(remaining)

        limit()
        client.connect(str(path))
        pid, user, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if pid != 1 or user != 0:
            raise Unavailable("Unexpected inspection peer. Cleanup stopped.")
        limit()
        client.sendall(message)
        client.shutdown(socket.SHUT_WR)
        reply = b""
        while len(reply) <= 8:
            limit()
            part = client.recv(9 - len(reply))
            if not part:
                break
            reply += part
        if not reply:
            raise Unavailable("Inspector closed without a result. Check the observer service log and memory limit.")
        return reply


# Retry only the service's explicit uncertainty signal. Every attempt opens a
# new authenticated connection. No mutation, review or direct scan uses this loop.
RETRY_DELAYS = (0.10, 0.25)


def cache_reply(message, trace=None, verify=None, recheck=None):
    deadline = time.monotonic() + 1.0
    for attempt in range(len(RETRY_DELAYS) + 1):
        if attempt:
            delay = RETRY_DELAYS[attempt - 1]
            if time.monotonic() + delay > deadline:
                break
            time.sleep(delay)
            if time.monotonic() >= deadline:
                break
            if verify is not None:
                verify()
            if recheck is not None:
                recheck()
            if verify is not None:
                verify()
            if time.monotonic() >= deadline:
                break
            if trace is not None:
                trace["retries"] += 1
            reply = exchange(message, deadline=deadline)
            if time.monotonic() >= deadline:
                break
        else:
            reply = exchange(message)
        if verify is not None:
            verify()
        if reply != b"unknown":
            return reply
    raise Unavailable("Incomplete inspector result.")


def inspect(top=None, *, trace=None, recheck=None):
    if top is None:
        if cache_reply(b"probe-v1", trace) == b"ready":
            return set()
    else:
        with contextlib.ExitStack() as stack:
            fd = os.open(top, os.O_PATH | os.O_NOFOLLOW | os.O_DIRECTORY)
            stack.callback(os.close, fd)
            path = os.fsencode(top)
            link = os.fsencode(f"/proc/self/fd/{fd}")

            def verify():
                if (os.readlink(link) != path
                        or not os.path.samestat(os.fstat(fd), os.lstat(top))):
                    raise Unavailable("Workspace identity changed. Cleanup stopped.")

            verify()
            reply = cache_reply(b"workspace-v1\0" + str(fd).encode() + b"\0" + path,
                                trace, verify, recheck)
            if reply == b"idle":
                return set()
            if reply == b"busy":
                return {str(top)}
            if reply == b"outside":
                raise Unavailable("Workspace outside inspector scope. Cleanup stopped.")
    raise Unavailable("Unexpected cache inspector reply.")


def review_selection(state):
    """Independent of the Cargo selection. Never fall back on a damaged record."""
    path = state / "review-inspector-v1.json"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        s = os.fstat(fd)
        if (not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077
                or s.st_nlink != 1 or s.st_size > 8192 or path.resolve() != path):
            raise Unavailable("Unsafe review inspector selection. Preserve the review.")
        raw = stream.read()
    data = json.loads(raw)
    if (not isinstance(data, dict) or set(data) != {"mode", "base"}
            or data["mode"] != "review-v1" or not isinstance(data["base"], str)
            or not data["base"].startswith("/") or raw != (json.dumps(data) + "\n").encode()):
        raise Unavailable("Unexpected review inspector selection. Preserve the review.")
    return data["base"]


def review_probe(base):
    if exchange(b"review-probe-v1\0" + os.fsencode(base)) != b"reviewok":
        raise Unavailable("Review inspection unavailable. Check the approved share and inspector version.")


def review_idle(path, fd):
    """Use the already validated handle. A cache response can never clear a review."""
    top = os.fsencode(path)
    link = os.fsencode(f"/proc/self/fd/{fd}")

    def same():
        return (os.readlink(link) == top and stat.S_ISDIR(os.fstat(fd).st_mode)
                and os.path.samestat(os.fstat(fd), os.lstat(path)))

    if not same():
        raise Unavailable("Review path changed.")
    outcome = exchange(b"review-v1\0" + str(fd).encode() + b"\0" + top)
    if outcome == b"busy":
        raise Unavailable("Review is still in use. Close its writer or viewer first.")
    if outcome != b"clear" or not same():
        raise Unavailable("Review inspection incomplete or folder changed. Preserve the review.")


def diagnostics(processes, state, force=False):
    result = {"complete": False, "review_complete": False, "mode": "direct"}
    # A direct scan is only relevant when some consumer actually uses it.
    # An invalid selection must never trigger a fallback for that consumer.
    try:
        direct_needed = not (force or selected(state)) or review_selection(state) is None
    except (OSError, ValueError, RecursionError):
        direct_needed = True
    if direct_needed:
        try:
            processes["paths"](skip_self=True, top=None)
            result.update(complete=True, review_complete=True)
        except processes["IncompleteView"] as exc:
            result["reason"] = str(exc)
    try:
        if force or selected(state):
            result.update(complete=False, mode="inspector")
            if not processes["host_visible"]():
                raise Unavailable("Restricted process view. Run cleanup from the host.")
            result["retries"] = 0
            inspect(trace=result)
            if not processes["host_visible"]() or (not force and not selected(state)):
                raise Unavailable("Inspector selection or host visibility changed.")
            result.update(complete=True)
            result.pop("reason", None)
    except (OSError, ValueError, RecursionError) as exc:
        result.update(complete=False, reason=error(exc))
    result["review_mode"] = "direct"
    try:
        base = review_selection(state)
        if base is not None:
            result.update(review_mode="inspector", review_complete=False)
            if not processes["host_visible"]():
                raise Unavailable("Check reviews from the host.")
            review_probe(base)
            if not processes["host_visible"]() or review_selection(state) != base:
                raise Unavailable("Review inspection selection or host visibility changed.")
            result["review_complete"] = True
    except (OSError, ValueError, RecursionError) as exc:
        result.update(review_complete=False, review_reason=error(exc))
    return result


def error(exc):
    if isinstance(exc, Unavailable):
        return str(exc)
    return f"Inspector unavailable ({type(exc).__name__}). Cleanup stopped."


def sweep_outcome(report):
    """Separate decisions made under lock from the final diagnostic snapshot."""
    before = report["before"]["process_check"]
    after = report["after"]["process_check"]
    held = report["held"]
    removed = report["removed"]
    if (type(report["applied"]) is not bool or not isinstance(held, dict)
            or not isinstance(removed, list) or type(before["complete"]) is not bool
            or type(after["complete"]) is not bool):
        raise ValueError("Malformed sweep report")
    stage = report.get("blocked_at")
    if stage not in (None, "preflight", "workspace"):
        raise ValueError("Unknown sweep stage")
    if not before["complete"]:
        stage = "preflight"
    elif "blocked_at" not in report:
        # Older reports saved only the individual hold reasons. Ordinary open
        # processes, pins and Git holds do not indicate a lost process view.
        if any(any(word in str(reason).lower() for word in (
            "inspector", "inspection", "process view", "incomplete process",
            "workspace identity changed"
        )) for reason in held.values()):
            stage = "workspace"
    if not report["applied"]:
        cleanup = "preview"
    elif stage is None:
        cleanup = "completed"
    else:
        cleanup = "partial" if removed else "blocked"
    return dict(cleanup=cleanup, blocked_at=stage, removed=len(removed), held=len(held),
                final_check="complete" if after["complete"] else "incomplete",
                retries=dict(preflight=before.get("retries", 0),
                             workspace=report.get("workspace_retries", 0),
                             final=after.get("retries", 0)))


def health(state, home, check, enabled, limit):
    """Never rewrite the ledger. A past success cannot authorize an eviction."""
    now = time.time()
    issues = []
    warnings = []
    outcome = None
    last = state / "last-sweep.json"
    age = estimate = None
    if not check["complete"]:
        issues.append("inspection blocked")
    try:
        age = int(now - last.stat().st_mtime)
        report = json.loads(last.read_bytes())
        estimate = float(report["after"]["estimated_gib"])
        if estimate >= 0.9 * limit:
            issues.append("cache near budget")
        if enabled and not 0 <= age <= 75 * 60:
            issues.append("sweep overdue")
        outcome = sweep_outcome(report)
        if outcome["cleanup"] in ("blocked", "partial"):
            issues.append("last sweep " + outcome["cleanup"] + " at " + outcome["blocked_at"])
        elif outcome["cleanup"] == "preview" and enabled:
            issues.append("no completed sweep")
        if outcome["final_check"] == "incomplete":
            warnings.append("last sweep final inspection incomplete")
    except FileNotFoundError:
        if enabled:
            issues.append("no completed sweep")
    except (AttributeError, TypeError, KeyError, OSError, ValueError):
        issues.append("unreadable sweep report")
    free = shutil.disk_usage(home)
    if free.free < max(5 * (1 << 30), free.total * 0.05):
        issues.append("low local disk space")
    return dict(ok=not issues, issues=issues, warnings=warnings, last_sweep=outcome,
                cache_check=check, automatic_cleanup=enabled,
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
    if report.get("warnings"):
        print("Offload:", ", ".join(report["warnings"]), file=sys.stderr)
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
