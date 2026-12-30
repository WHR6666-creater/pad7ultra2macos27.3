"""Verify only the files needed for a disconnected comparison. Never fetch."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from .restore import require

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
LOCK = HERE / "sources.lock.json"
PROFILE = "profiles/os/macos-27.3-26C62/profile.toml"
HOST_IMAGE = (22365176, "e2cc6441edd4b204946ea892facc8b6a6cab0ccbdd6e8cc43fd566329064432a")
EXTENDED_IMAGE = (22382312, "25561a3fb89c25d2eceba4515e928811fa568b3b08734406fcd0c3606b8e2acb")
XNU_HEADER = "479a74f100116358a0e425d8deefc62c5bcbee72e49e69721c9e2d9c53465cd3"


def pins():
    data = json.loads(LOCK.read_bytes())
    require(set(data) == {"core", "prelink", "darwin", "mu"}, "missing source")
    for group in data.values():
        require(re.fullmatch("[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", group["repo"]) and
                re.fullmatch("[0-9a-f]{40}", group["commit"]), "invalid source identity")
        require(group["files"], "empty sources")
        for key, digest in group["files"].items():
            path = PurePosixPath(key)
            require(re.fullmatch("[A-Za-z0-9_./+-]+", key) and not path.is_absolute() and
                    not set(path.parts).intersection({"..", ".git"}) and path.as_posix() == key,
                    "invalid source path")
            require(re.fullmatch("[0-9a-f]{64}", digest), "invalid source pin")
    return data


def load(path, digest):
    path = path.absolute()
    require(path == path.resolve() and path.is_file() and 0 < path.stat().st_size <= 1 << 20,
            "upstream file missing, oversized or linked")
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == digest, "upstream source mismatch: " + path.name)
    return raw.decode("utf-8-sig")


def verified(folder, group):
    return {key: load(Path(folder) / key, pin) for key, pin in pins()[group]["files"].items()}


def snapshot(group):
    ref = pins()[group]
    return PROJECT / "refs" / ref["repo"] / ref["commit"]
