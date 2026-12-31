"""Preview an optional per-account system socket. Run as the ordinary account."""
import argparse
import hashlib
import re
import secrets
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parent


# Exact previous releases. No changes to the account, scope, service or socket.
STREAM_PREDECESSOR = "134babffbbf5d8d6230e78545f995997be06bfcfa336c6008e0b1ea3130126ce"
PREVIOUS = "1401350d1ec54b24c0fe097d90387db5914579b9404052ccf7c3ddece78f691d"


def media_root(path):
    base = path.absolute()
    if (base.resolve() != base or base.parent == Path("/")
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", base.name)
            or any(c.isspace() for c in str(base))):
        raise ValueError("Use the media base folder directly below the verified share.")
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines()
        mid = next((s.split()[1] for s in info if s.startswith("mnt_id:")), None)
        for line in Path("/proc/self/mountinfo").read_text().splitlines():
            cols = line.split()
            if cols[0] != mid:
                continue
            idx = cols.index("-")
            if (cols[4] == str(base.parent) and cols[idx+1] in ("nfs", "nfs4", "cifs", "smb3")
                    and "rw" in cols[5].split(",") and "ro" not in cols[idx+3].split(",")):
                return base
    finally:
        os.close(fd)
    raise ValueError("Review inspection requires a verified writable NFS or SMB mount.")


def files(uid, root, reviews=None):
    prefix = f"offload-inspect-{uid}"
    units = Path("/etc/systemd/system")
    result = {
        Path(f"/usr/local/lib/{prefix}.py"): (SOURCE / "observer.py").read_bytes(),
        Path(f"/etc/{prefix}.scope"): os.fsencode(root) + b"\n",
        units / (prefix + "@.service"): (SOURCE / "observer.service").read_bytes().replace(
            b"@UID@", str(uid).encode()),
        units / (prefix + ".socket"): (SOURCE / "observer.socket").read_bytes().replace(
            b"@UID@", str(uid).encode()),
    }
    if reviews is not None:
        result[Path(f"/etc/{prefix}.reviews")] = os.fsencode(reviews) + b"\n"
    return result


def trusted(path):
    info = path.lstat()
    return (path.is_file() and path.resolve() == path and not info.st_uid
            and not info.st_mode & 0o022 and info.st_nlink == 1)


def upgrade(path, uid, reviews):
    if path != Path(f"/usr/local/lib/offload-inspect-{uid}.py") or not trusted(path):
        return False
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return digest == STREAM_PREDECESSOR or (reviews is not None and digest == PREVIOUS)


def replace_observer(source, path, data, uid, reviews, manifest):
    """Validate the staged copy and all existing policies before atomic activation."""
    stage = path.with_name("." + path.name + "." + secrets.token_hex(12))
    if os.path.lexists(stage):
        raise ValueError("Unexpected staging file")
    subprocess.run(["/usr/bin/sudo", "/usr/bin/install", "-o", "root", "-g", "root",
                    "-m", "0644", "-T", source, stage], check=True)
    if not trusted(stage) or stage.read_bytes() != data or not upgrade(path, uid, reviews):
        raise ValueError("Unexpected observer. Original left in place. Review " + str(stage))
    for policy, expected in manifest.items():
        if policy != path and (not trusted(policy) or policy.read_bytes() != expected):
            raise ValueError("Installation changed. Original left in place. Review " + str(stage))
    subprocess.run(["/usr/bin/sudo", "/usr/bin/mv", "-T", stage, path], check=True)


def verify(root, reviews=None):
    """No sudo, ledger or real workspace. Exercise both outcomes with a real peer."""
    client = runpy.run_path(str(SOURCE.parent / "lib/offload_health.py"))
    processes = runpy.run_path(str(SOURCE.parent / "lib/offload_processes.py"))
    if not processes["host_visible"]():
        raise ValueError("A complete host view is required.")
    client["inspect"]()
    with tempfile.TemporaryDirectory(prefix=".offload-check-", dir=root) as tmp:
        target = Path(tmp)
        if client["inspect"](target):
            raise ValueError("The empty test directory appears busy.")
        # Popen returns after exec, by which time the child has entered target.
        child = subprocess.Popen(["/usr/bin/sleep", "30"], cwd=target)
        try:
            if client["inspect"](target) != {str(target)} or child.poll() is not None:
                raise ValueError("A live workspace was not protected.")
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)
        if client["inspect"](target):
            raise ValueError("The test directory remained busy after the child exited.")
    print("Inspector passed idle, busy and idle again. No cache or review was changed.")
    if reviews is not None:
        client["review_probe"](reviews)
        print("Review scope recognized. No review has been approved or removed.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scope", type=Path, required=True, help="Parent of allowed Git roots, below home")
    p.add_argument("--reviews", type=Path, help="Opt in to inspection of one-time folders below this mounted media base")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Test an installed socket without sudo")
    mode.add_argument("--install", action="store_true", help="Use sudo for file installation and systemctl")
    mode.add_argument("--update-observer", action="store_true",
                      help="Atomically replace a recognized observer only. Keep both scopes and systemd units.")
    args = p.parse_args()
    uid = os.getuid()
    root = args.scope.absolute()
    home = Path.home()
    if uid == 0 or uid != os.geteuid() or Path("/proc/1/comm").read_text().strip() != "systemd":
        p.error("Use an ordinary account in a systemd host terminal.")
    if (not root.is_dir() or root.resolve() != root or root.stat().st_uid != uid
            or home not in root.parents or any(c in str(root) for c in "\r\n")):
        p.error("Specify an existing, owned, non-symlinked subdirectory of your home.")
    reviews = media_root(args.reviews) if args.reviews is not None else None
    if reviews and (root.is_relative_to(reviews) or reviews.is_relative_to(root)):
        p.error("Keep cache workspaces and the network media base separate.")
    if args.check:
        verify(root, reviews)
        return
    manifest = files(uid, root, reviews)
    replace = set()
    policy = Path(f"/etc/offload-inspect-{uid}.reviews")
    if args.update_observer and os.path.lexists(policy) and reviews is None:
        p.error("Specify the existing review scope with --reviews.")
    if reviews is not None:
        print("Review scope:", reviews / "PROJECT/04-Review/One-Time/REVIEW_ID")
    print("Review the observer and both units before installing. Scope:", root)
    for path, data in manifest.items():
        if path.parent.resolve() != path.parent:
            p.error("Unexpected system path.")
        for parent in path.parents:
            info = parent.stat()
            if info.st_uid or info.st_mode & 0o022:
                p.error("Expected root-controlled system directories.")
        if os.path.lexists(path):
            if (path.is_symlink() or not path.is_file() or path.stat().st_uid
                    or path.stat().st_mode & 0o022 or path.stat().st_nlink != 1):
                p.error(f"Refusing to overwrite {path}. Review the existing installation.")
            if path.read_bytes() == data:
                print("Keep", path)
            elif upgrade(path, uid, reviews):
                print("Upgrade recognized observer", path)
                replace.add(path)
            else:
                p.error(f"Refusing to overwrite a different installation at {path}.")
        elif args.update_observer:
            p.error(f"Update requires an existing installation. Missing {path}.")
        else:
            print("Install", path)
    unit = f"offload-inspect-{uid}.socket"
    if not (args.install or args.update_observer):
        print("Preview only. Review the changes before using --install or --update-observer.")
        return
    with tempfile.TemporaryDirectory(prefix="offload-units-") as tmp:
        # Stage policy first on an explicit new installation. An observer-only
        # update refuses any missing policy above and never starts a service.
        for path in sorted(manifest, key=lambda item: item in replace):
            data = manifest[path]
            if path in replace:
                if path.resolve() != path or not upgrade(path, uid, reviews):
                    p.error("Observer changed since preview.")
            elif os.path.lexists(path):
                continue
            elif args.update_observer:
                p.error("Installation changed since preview.")
            file = Path(tmp) / path.name
            file.write_bytes(data)
            if path in replace:
                replace_observer(file, path, data, uid, reviews, manifest)
                continue
            subprocess.run(["/usr/bin/sudo", "/usr/bin/install", "-o", "root", "-g", "root",
                            "-m", "0644", "-T", file, path], check=True)
    for path, data in manifest.items():
        if not trusted(path) or path.read_bytes() != data:
            p.error("Installation could not be verified. Socket not started.")
    if args.update_observer:
        print("Verified observer and existing policies. Checking the existing socket.")
        verify(root, reviews)
        return
    for action in (["daemon-reload"], ["enable", "--now", unit]):
        subprocess.run(["/usr/bin/sudo", "/usr/bin/systemctl", *action], check=True)
    print("Socket installed. Checking it as the ordinary user.")
    verify(root, reviews)
    if reviews is not None:
        print("Select review inspection separately with creative-review use-inspector.")
    else:
        print("Select it separately with offload-cache use-inspector after reviewing cleanup policy.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise SystemExit(f"Inspector setup stopped. Check the listed system files. {e}")
