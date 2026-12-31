"""Local, same-account process checks shared by both cleanup commands on Linux."""

import os
from pathlib import Path


class IncompleteView(ValueError):
    """A missing observation cannot be treated as evidence of an idle path."""


def host_visible():
    try:
        if Path("/proc/1/comm").read_text().strip() != "systemd":
            return False
        mounts = Path("/proc/self/mountinfo").read_text().splitlines()
        proc = [s.split() for s in mounts if len(s.split()) > 5 and s.split()[4] == "/proc"]
        if len(proc) != 1 or " - proc " not in " ".join(proc[0]):
            return False
        opts = proc[0][5].split(",") + proc[0][-1].split(",")
        return not any(o.startswith("hidepid=") and o not in ("hidepid=0", "hidepid=off")
                       for o in opts)
    except (OSError, UnicodeError):
        return False


def departed(proc):
    # Tasks can exit between enumeration and a read. A zombie with no remaining
    # threads has released its descriptors and working directory.
    try:
        status = (proc / "status").read_bytes().splitlines()
    except (FileNotFoundError, ProcessLookupError):
        try:
            proc.stat()
        except (FileNotFoundError, ProcessLookupError):
            return True
        return False
    fields = dict(line.split(b":", 1) for line in status if b":" in line)
    return (fields.get(b"State", b"").split()[:1] in ([b"Z"], [b"X"])
            and fields.get(b"Threads", b"").strip() == b"1")


_ALL = object()


def paths(*, skip_self=False, exclude_fd=None, top=_ALL):
    """Probe with top=None, or retain only a busy marker for the requested root.

    No top argument preserves the legacy full-snapshot API. All production
    callers specify top and require the complete scan to succeed.
    """
    target = None if top is None or top is _ALL else os.fspath(top)
    prefix = target + "/" if target else None
    deleted = target + " (deleted)" if target else None
    if not host_visible():
        raise IncompleteView("Restricted process view. Run cleanup from the host.")
    current = str(os.getpid())
    uid = os.getuid()
    found = set()
    saw_self = False
    try:
        for proc in Path("/proc").iterdir():
            if not proc.name.isdecimal():
                continue
            own = proc.name == current
            if own:
                saw_self = True
                if skip_self:
                    continue
            try:
                if proc.stat().st_uid != uid:
                    continue
                directory = proc / "fd"
                for item in (proc / "cwd", proc / "exe"):
                    name = os.readlink(item)
                    if top is _ALL and name.startswith("/"):
                        found.add(name)
                    elif target and (name == target or name == deleted or name.startswith(prefix)):
                        found.add(target)
                skip = str(exclude_fd) if own and exclude_fd is not None else None
                with os.scandir(directory) as entries:
                    for entry in entries:
                        if entry.name == skip:
                            continue
                        item = directory / entry.name if top is _ALL else entry.path
                        try:
                            name = os.readlink(item)
                        except (FileNotFoundError, ProcessLookupError):
                            try:
                                os.lstat(item)
                            except (FileNotFoundError, ProcessLookupError):
                                continue
                            raise
                        if top is _ALL and name.startswith("/"):
                            found.add(name)
                        elif target and (name == target or name == deleted or name.startswith(prefix)):
                            found.add(target)
            except (FileNotFoundError, ProcessLookupError):
                if not departed(proc):
                    raise
    except OSError as exc:
        raise IncompleteView(
            f"Incomplete process view ({type(exc).__name__}). Cleanup stopped."
        ) from None
    if not saw_self:
        raise IncompleteView("Incomplete process list. Cleanup stopped.")
    return found
