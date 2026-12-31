"""Gate media routing on a project-specific setup check. Status never writes."""

import contextlib
import hashlib
import os
from pathlib import Path
import secrets
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from settings import CONFIG, component, media_config

FLAGS = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY


def verify_mount(fd, create, root, share):
    # Check the actual open handle, including stacked autofs/NFS mounts.
    with open(f"/proc/self/fdinfo/{fd}") as info:
        mid = next(line.split()[1] for line in info if line.startswith("mnt_id:"))
    with open("/proc/self/mountinfo") as table:
        for line in table:
            cols = line.split()
            if cols[0] != mid:
                continue
            i = cols.index("-")
            if (cols[4] == root and cols[i+1] in ("nfs", "nfs4", "cifs", "smb3")
                    and cols[i+2] == share):
                if create and ("rw" not in cols[5].split(",") or "ro" in cols[i+3].split(",")):
                    raise RuntimeError("The configured share is read-only.")
                return
    raise RuntimeError("Expected the configured NFS or SMB mount. No local fallback.")


def receipt(project):
    return CONFIG.parent / ("media-" + component(project) + ".verified")


def signature(settings, project):
    root, share, folder, projects = settings
    if project not in projects:
        raise ValueError("Choose a registered project.")
    data = "\0".join(("v1", root, share, folder, project))
    return hashlib.sha256(data.encode()).hexdigest() + "\n"


def enabled(settings, project):
    path = receipt(project)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return False
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(fd)
        if (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_uid != os.getuid()
                or s.st_mode & 0o077 or f.read(66) != signature(settings, project).encode()):
            raise ValueError("Media settings changed. Confirm the original mapping before continuing.")
    return True


def active_config():
    settings = media_config()
    root, share, folder, projects = settings
    active = {p for p in projects if enabled(settings, p)}
    if not active:
        raise ValueError("Media routing is off. Leave existing project destinations unchanged.")
    return root, share, folder, active


def write_test(directory, root, share):
    """Create and remove only our random, exclusive probe under the verified directory."""
    name = ".offload-check-" + secrets.token_hex(16)
    payload = secrets.token_bytes(32)
    fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    try:
        verify_mount(fd, True, root, share)
        if os.write(fd, payload) != len(payload):
            raise OSError("Incomplete write on the network share.")
        os.fsync(fd)
        if os.pread(fd, len(payload)+1, 0) != payload:
            raise OSError("Network share readback failed.")
    finally:
        try:
            verify_mount(directory, True, root, share)
            current = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if current.st_nlink != 1 or not os.path.samestat(os.fstat(fd), current):
                raise RuntimeError("Probe identity changed. Kept the file for inspection.")
            os.unlink(name, dir_fd=directory)
        finally:
            os.close(fd)


def check_share(settings, project, write=False):
    root, share, folder, _ = settings
    proof = signature(settings, project)
    with contextlib.ExitStack() as stack:
        fd = os.open(root, FLAGS)
        stack.callback(os.close, fd)
        verify_mount(fd, True, root, share)
        for name in (folder, project):
            if write:
                try:
                    os.mkdir(name, 0o750, dir_fd=fd)
                except FileExistsError:
                    pass
            try:
                fd = os.open(name, FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if write:
                    raise
                break  # A read-only preview can precede directory creation.
            stack.callback(os.close, fd)
            verify_mount(fd, True, root, share)
        if write:
            write_test(fd, root, share)
    return proof


def prepare(project, apply):
    settings = media_config()
    enabled(settings, project)  # Reject a stale or incompatible receipt.
    return check_share(settings, project, write=apply)


def activate(project, proof):
    settings = media_config()
    if proof != signature(settings, project):
        raise ValueError("Configuration changed during installation. Media stays inactive.")
    if not enabled(settings, project):
        fd = os.open(receipt(project), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(proof)
            f.flush()
            os.fsync(f.fileno())


def status(project):
    from project_identity import read
    registry=read()
    if registry:
        project=registry.for_media(project,media_config()[3])
    try:
        receipt(project).lstat()
    except FileNotFoundError:
        return "inactive"
    settings = media_config()
    if not enabled(settings, project):
        raise ValueError("Media settings changed during inspection.")
    check_share(settings, project)
    return "active"


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "status":
        sys.exit("Usage: offload-media status PROJECT")
    try:
        print(status(sys.argv[2]))
    except (OSError, RuntimeError, ValueError, StopIteration, TypeError, KeyError) as exc:
        sys.exit(f"Media routing blocked. Keep existing files intact. {exc}")
