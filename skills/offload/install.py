#!/usr/bin/env python3
"""Preview or install an account-local Offload kit. No services are started."""

import argparse
import os
import shutil
import runpy
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
HOME = Path.home().resolve()
RUNTIME = HOME / ".local/share/offload-kit"
CONFIG = HOME / ".config/offload-kit"
CACHE_TOOLS = ("offload-cargo", "offload-cache", "offload-media")
MEDIA_TOOLS = ("creative-output", "creative-review", "creative-reuse")
TOOLS = CACHE_TOOLS + MEDIA_TOOLS
UNITS = (
    "offload-kit-cache.service",
    "offload-kit-cache.timer",
    "offload-kit-cache-pressure.service",
    "offload-kit-cache-pressure.path",
    "offload-kit-health.service",
    "offload-kit-health.timer",
)
PUBLIC = [
    "lib/" + name + ".py" for name in ("project_identity", "media", "output", "review", "reuse", "offload_cache", "offload_processes", "offload_health", "settings")
]
PUBLIC += [
    "SKILL.md", "README.md", "CUSTOMIZE.md", "CHANGELOG.md", "install.py",
    "tests/check.py", "tests/test_inspection.py", "tests/test_observer.py", "PERSONAL.example.md", "config.example.json",
]
PUBLIC += ["inspector/" + name for name in ("setup.py", "observer.py", "observer.socket", "observer.service")]
PUBLIC += ["bin/" + name for name in TOOLS]
PUBLIC += ["systemd/" + name for name in UNITS]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--init-config", action="store_true", help="Create private templates only")
    modes.add_argument("--cache-only", action="store_true", help="Install cache tools without enabling media")
    modes.add_argument("--media", metavar="PROJECT", help="Test and enable a configured network share for one project")
    parser.add_argument("--install", action="store_true", help="Apply the displayed actions")
    parser.add_argument("--agents", choices=["none", "codex", "claude", "both"], default="none")
    parser.add_argument("--units", action="store_true", help="Link optional systemd user units")
    args = parser.parse_args()
    os.umask(0o077)
    if os.getuid() == 0:
        sys.exit("Run as your ordinary account, without sudo.")
    if args.init_config and (args.install or args.agents != "none" or args.units):
        parser.error("--init-config only creates private settings. Use it on its own.")
    tools = TOOLS if args.media is not None else CACHE_TOOLS
    links = {HOME / ".local/bin" / name: RUNTIME / "bin" / name for name in tools}
    for agent, folder in (("codex", ".agents"), ("claude", ".claude")):
        if args.agents in (agent, "both"):
            links[HOME / folder / "skills/offload"] = RUNTIME
    if args.units:
        links.update({HOME / ".config/systemd/user" / n: RUNTIME / "systemd" / n for n in UNITS})
    examples = {"config.json": "config.example.json", "PERSONAL.md": "PERSONAL.example.md"}
    conflicts = []
    todo = []
    alternative = HOME / ".codex/skills/offload"
    if args.init_config:
        links = {}
    if args.agents in ("codex", "both") and os.path.lexists(alternative):
        conflicts.append(alternative)
    for p in [CONFIG, RUNTIME, *[link.parent for link in links]]:
        if p.resolve() != p or (p.exists() and not p.is_dir()):
            conflicts.append(p)
    for name in PUBLIC:
        src = SOURCE / name
        if not src.is_file() or src.resolve() != src:
            conflicts.append(src)
    runtime_files = [] if args.init_config else PUBLIC
    if RUNTIME.exists():
        for name in runtime_files:
            dest = RUNTIME / name
            if (
                dest.resolve() != dest
                or not dest.is_file()
                or dest.read_bytes() != (SOURCE / name).read_bytes()
            ):
                conflicts.append(dest)
    else:
        todo.extend(("copy", SOURCE / n, RUNTIME / n) for n in runtime_files)
    for name, sample in examples.items():
        dest = CONFIG / name
        if os.path.lexists(dest):
            if dest.is_symlink() or not dest.is_file() or dest.stat().st_mode & 0o077:
                conflicts.append(dest)
            else:
                print("Preserve", dest)
        else:
            todo.append(("copy", SOURCE / sample, dest))
    for link, src in links.items():
        if os.path.lexists(link):
            if not link.is_symlink() or link.readlink() != src:
                conflicts.append(link)
        else:
            todo.append(("link", src, link))
    if conflicts:
        for path in conflicts:
            print("Check existing or missing path", path, file=sys.stderr)
        sys.exit("Stopped before making changes. Resolve conflicts manually.")
    if not args.init_config:
        processes = runpy.run_path(str(SOURCE / "lib/offload_processes.py"))
        health = runpy.run_path(str(SOURCE / "lib/offload_health.py"))
        check = health["diagnostics"](processes, HOME / ".local/state/offload-kit")
        if check["complete"]:
            print("Cache inspection available now via", check["mode"] + ".")
        else:
            print("Cache cleanup blocked.", check["reason"], "Builds can continue.")
            print("Run offload-cache check-processes on the host before opting in.")
        if not check["review_complete"]:
            print("Review inspection blocked. See Optional review inspection before relying on removal.")
    if args.media is not None:
        if not (CONFIG / "config.json").is_file():
            sys.exit("Run install.py --init-config first. Configure a real mounted NFS or SMB share. For Rust alone use --cache-only.")
        sys.path.insert(0, str(SOURCE / "lib"))
        import media
        proof = media.prepare(args.media, args.install)
        if not args.install:
            print("Mount checked. Installation will test the project folder with a small temporary file.")
    elif args.cache_only:
        if list(CONFIG.glob("media-*.verified")):
            sys.exit("Media is already configured. Cache-only installation cannot deactivate existing projects.")
        print("Cache only. Keep existing media and review destinations unchanged.")
    for op, _src, dest in todo:
        print(op, dest)
    if not args.install and not args.init_config:
        print("Preview only. Repeat with --install to proceed.")
        return
    for op, src, dest in todo:
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if op == "copy":
            with src.open("rb") as reader, dest.open("xb") as writer:
                shutil.copyfileobj(reader, writer)
            dest.chmod(0o700 if dest.parent == RUNTIME / "bin" else 0o600)
        else:
            dest.symlink_to(src)
    if args.init_config:
        print("Private templates only. Edit", CONFIG, "before installing. No agents or media enabled.")
        return
    if args.media is not None:
        media.activate(args.media, proof)
        print("Media enabled for", args.media, "after a verified write and readback.")
    print("Private settings in", CONFIG)
    print("No units started. Run ~/.local/bin/offload-cache plan after configuration.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, StopIteration) as exc:
        sys.exit(f"Setup stopped. No new media routing enabled. {exc}")
