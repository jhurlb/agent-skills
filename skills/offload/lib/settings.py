"""Read one private account configuration. No project-provided overrides."""

import json
import os
import re
from pathlib import Path

HOME = Path.home().resolve()
CONFIG = HOME / ".config/offload-kit/config.json"
STATE = HOME / ".local/state/offload-kit"


def component(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value):
        raise ValueError("Use a short label with letters, digits, _ or -")
    return value


def read_config():
    if (
        CONFIG.resolve() != CONFIG
        or CONFIG.stat().st_uid != os.getuid()
        or CONFIG.stat().st_mode & 0o077
    ):
        raise ValueError("Use a private config.json owned by you with mode 600")
    data = json.loads(CONFIG.read_text(encoding="utf-8"))
    projects = data["projects"]
    if not isinstance(projects, dict):
        raise TypeError("projects must map labels to lists of Cargo workspace paths")
    roots = set()
    for label, names in projects.items():
        component(label)
        if not isinstance(names, list):
            raise TypeError("Use a list of workspace paths or []")
        for name in names:
            root = Path(name).expanduser()
            if (
                not root.is_relative_to(HOME)
                or root == HOME
                or ".." in root.parts
                or root.resolve() != root
                or root.is_relative_to(STATE)
                or root in roots
            ):
                raise ValueError(
                    "Use unique local workspace paths below your home without symlinks"
                )
            roots.add(root)
    return data, roots


def media_config():
    config, _ = read_config()
    media = config["media"]
    mount = Path(media["mount"])
    if not mount.is_absolute() or mount == Path("/") or mount.resolve() != mount:
        raise ValueError("Specify the absolute mount point without symlinks")
    source = media["source"]
    if (
        not source
        or ".invalid" in source
        or "@" in source
        or any(c.isspace() for c in source + str(mount))
    ):
        raise ValueError(
            "Provide a real, credential-free mount source and paths without whitespace"
        )
    return str(mount), source, component(media["folder"]), set(config["projects"])


def cache_config():
    data, roots = read_config()
    cache = data["cache"]
    for key in (
        "budget_gib",
        "target_gib",
        "initial_gib",
        "expiry_hours",
        "preferred_hours",
        "minimum_hours",
    ):
        if type(cache[key]) not in (int, float) or not 0 < cache[key] < 1_000_000:
            raise ValueError(f"Expected a positive number for {key}")
    if not (
        cache["target_gib"] < cache["budget_gib"]
        and cache["initial_gib"] <= cache["budget_gib"]
        and cache["minimum_hours"] < cache["preferred_hours"] < cache["expiry_hours"]
    ):
        raise ValueError("Check target, budget, reservation and idle window ordering")
    if type(cache["automatic_cleanup"]) is not bool:
        raise TypeError("automatic_cleanup must be true or false")
    if not isinstance(cache["cargo"], str):
        raise TypeError("cargo must be a path or an empty string")
    profiles = cache["profiles"]
    if not isinstance(profiles, list) or not profiles:
        raise ValueError("List eligible Cargo profiles by target directory name")
    for profile in profiles:
        component(profile)
    return cache, roots
