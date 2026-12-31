"""Print a checked destination. Without --create this never creates a folder."""

import argparse
import datetime
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from settings import component
from project_identity import media_name

def project_name(value):
    return component(media_name(value,PROJECTS))

from media import active_config, verify_mount

try:
    ROOT, SHARE, BASE, PROJECTS = active_config()
except (OSError, ValueError, KeyError, TypeError) as error:
    print(f"Check private Offload media settings. {error}", file=sys.stderr)
    sys.exit(2)
SECTIONS = {
    "reference": "00-Reference",
    "concepts": "01-Concepts",
    "production": "02-Production",
    "audio": "03-Audio",
    "review": "04-Review",
    "exports": "05-Exports",
    "studies": "06-Studies",
    "packages": "07-Packages",
}
FLAGS = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY


def verify(fd, create):
    verify_mount(fd, create, ROOT, SHARE)


def allocate(parts, create):
    if parts[0] != BASE or parts[1] not in PROJECTS:
        raise ValueError("Project not enabled for media. Keep the existing output workflow.")
    if any(p in (".", "..", "") or "/" in p for p in parts):
        raise ValueError("Expected single directory names")
    fd = os.open(ROOT, FLAGS)
    try:
        verify(fd, create)
        for index, name in enumerate(parts):
            if create:
                try:
                    os.mkdir(name, 0o750, dir_fd=fd)
                except FileExistsError:
                    if index == len(parts) - 1:
                        raise
            try:
                child = os.open(name, FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if create:
                    raise
                break
            os.close(fd)
            fd = child
            verify(fd, create)
        return os.path.join(ROOT, *parts)
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=project_name)
    parser.add_argument("section", choices=SECTIONS)
    parser.add_argument("task", type=component)
    parser.add_argument(
        "--create", action="store_true", help="Create a fresh run directory and print its path"
    )
    args = parser.parse_args()
    stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
    run = f"{stamp}_{args.task}_{secrets.token_hex(4)}"
    path = allocate([BASE, args.project, SECTIONS[args.section], run], args.create)
    if args.create:
        print(path)
    else:
        print("Mount identity verified. Preview only, no write test performed.", file=sys.stderr)
        print("Proposed folder · " + path)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, StopIteration, ValueError, KeyError) as error:
        sys.exit(f"No output directory returned. {error}")
