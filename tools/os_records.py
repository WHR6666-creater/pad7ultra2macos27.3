"""Small local-record helpers shared by jinghu build and acceptance checks."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

MAX_BYTES = 2 * 1024 * 1024


def read_bytes(path: Path) -> bytes:
    # The tools consume small, pre-exported records, never device or image paths.
    if not path.is_file():
        raise ValueError("input.not_file")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("input.oversize")
    return data


def parse_json(raw: bytes) -> dict:
    def collect(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("json.duplicate")
            result[key] = value
        return result

    def invalid(_):
        raise ValueError("json.nonfinite")

    value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=collect, parse_constant=invalid)
    if not isinstance(value, dict):
        raise ValueError("json.object_required")
    return value


def encode(obj) -> str:
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def publish(folder: Path, name: str, data: dict, markdown: str) -> None:
    """Replace each generated file atomically, with JSON as the authoritative result."""
    folder.mkdir(parents=True, exist_ok=True)
    for ext, text in (("md", markdown), ("json", encode(data))):
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as temp:
            temp.write(text.encode("utf-8"))
        os.replace(temp.name, folder / (name + "." + ext))
