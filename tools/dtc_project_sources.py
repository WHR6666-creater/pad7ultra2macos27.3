"""Verify the small public DTC text subset. Downloads are opt-in and pinned by Git object ID."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REV = "bebc6082da0a9f5d47a1ea2edc099bf671058bd4"
SLUG = "torvalds/linux"
TAG = "v4.14"
SOURCE = ROOT / "refs" / SLUG / REV
DTC = SOURCE / "scripts/dtc"
REPORT = ROOT / "reports/dtc-project"
BUILD = ROOT / "build/dtc-project"
VERSION = "DTC 1.4.4-g756ffc4f"
# Commit and individual file object IDs read from the GitHub connector at the same revision.
BLOBS = {
    "COPYING": "ca442d313d86dc67e0a2e5d584b465bd382cbf5c",
    "scripts/dtc/Makefile": "0dc922bb7aea524ca251a5ac345fc00c20c5617e",
    "scripts/dtc/checks.c": "62ea8f83d4a023a9780c6dc219d8f29ba244c506",
    "scripts/dtc/data.c": "aa37a16c889186aff62274ec708e89dea7dbd971",
    "scripts/dtc/dtc-lexer.l": "fd825ebba69cb25e160e057f53bef994970093fc",
    "scripts/dtc/dtc-lexer.lex.c_shipped": "64c243772398d614d7cd0a6ec9cfd0d6baeb8da3",
    "scripts/dtc/dtc-parser.tab.c_shipped": "0a7a5ed86f042f52a8811c11f14125319df8a712",
    "scripts/dtc/dtc-parser.tab.h_shipped": "6aa512c1b337c63c960d6fdef4a4b8ede4cf241f",
    "scripts/dtc/dtc-parser.y": "ca3f5003427cb5e280eb6ec4343547f7f37bd428",
    "scripts/dtc/dtc.c": "f5eed9d72c0241bbe36c90aebe7dd7f60cc430fb",
    "scripts/dtc/dtc.h": "fc24e17510fde472ebf10d88c7fb008b4eb1aab6",
    "scripts/dtc/flattree.c": "fcf71541d8a7e543766f45077ebfc1184c7d6cab",
    "scripts/dtc/fstree.c": "ae7d06c3c49235a54f204316518542a3289e0132",
    "scripts/dtc/libfdt/fdt.h": "526aedb51556b60efb35960a4a2012af170a8e78",
    "scripts/dtc/libfdt/libfdt.h": "ba86caa73d0168f97038cbac839c5572c8574f60",
    "scripts/dtc/libfdt/libfdt_env.h": "952056cddf09a8f7beffec104a9507961b3d85e1",
    "scripts/dtc/livetree.c": "3673de07e4e58c1d1e86619a4be6f479f1429c08",
    "scripts/dtc/srcpos.c": "9d38459902f3c3c1fbb4ca5d3151a10e92fbf73d",
    "scripts/dtc/srcpos.h": "7caca8257c6d192e2b35c4c2fc9b317b1e74a870",
    "scripts/dtc/treesource.c": "2461a3d068a0d1d73169dafa7598e455dda8738b",
    "scripts/dtc/util.c": "9953c32a024473c60d5b9db39b3ed6fee5ba8532",
    "scripts/dtc/util.h": "ad5f41199edbb74f3bdb97bdfc908caab6145571",
    "scripts/dtc/version_gen.h": "1229e07b4912bd477ce7839257f0fb36105d8dde",
}


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def guarded(path, base):
    check(base in (BUILD, REPORT, SOURCE) and path.is_relative_to(base)
          and ".." not in path.parts and path.resolve() == path.absolute(), "unexpected path")
    for part in (path, *path.parents):
        if part == ROOT:
            break
        check(not part.is_symlink() and not getattr(part, "is_junction", lambda: False)(), "unexpected link")
        if part.is_file():
            check(part.stat().st_nlink == 1, "hardlink")
    return path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(name, record):
    check(name in ("sources", "build", "synthetic"), "unknown record")
    guarded(REPORT, REPORT).mkdir(parents=True, exist_ok=True)
    path = guarded(REPORT / (name + ".json"), REPORT)
    data = json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2).encode("utf8") + b"\n"
    with tempfile.NamedTemporaryFile(dir=REPORT, delete=False) as out:
        out.write(data)
    os.replace(out.name, path)


def verify_text(key, raw):
    check(key in BLOBS and 0 < len(raw) < 1048576 and b"\x00" not in raw, "not public source text")
    oid = hashlib.sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False).hexdigest()
    check(BLOBS[key] == oid, "unexpected Git file identity: " + key)
    raw.decode("utf8")
    return sha(raw)


def public_text(key):
    check(key in BLOBS, "unlisted input")
    path = guarded(SOURCE / key, SOURCE)
    if path.exists():
        return verify_text(key, path.read_bytes())
    uri = f"https://raw.githubusercontent.com/{SLUG}/{REV}/{key}"
    curl = Path(os.environ["SystemRoot"]) / "System32/curl.exe"
    command = [str(curl), "-q", "--silent", "--show-error", "--fail", "--proto", "=https",
               "--connect-timeout", "10", "--max-time", "35", "--max-filesize", "1048576",
               "--retry", "2", uri]
    run = subprocess.run(command, capture_output=True, timeout=125, cwd=ROOT)
    check(run.returncode == 0, f"public GitHub source unavailable: {key} (curl {run.returncode})")
    got = verify_text(key, run.stdout)
    path.parent.mkdir(parents=True, exist_ok=True)
    with guarded(path, SOURCE).open("xb") as output:
        output.write(run.stdout)
    return got


def verify(fetch=False):
    if fetch:
        with ThreadPoolExecutor(max_workers=3) as worker:
            list(worker.map(public_text, BLOBS))
    actual = {p.relative_to(SOURCE).as_posix() for p in SOURCE.rglob("*") if p.is_file()}
    check(actual == set(BLOBS), "missing or unexpected text in the pinned DTC subset")
    files = {k: verify_text(k, guarded(SOURCE / k, SOURCE).read_bytes()) for k in BLOBS}
    check((DTC / "version_gen.h").read_bytes() == f'#define DTC_VERSION "{VERSION}"\n'.encode(),
          "wrong DTC version declaration")
    record = {"slug": SLUG, "tag": TAG, "resolved_sha": REV, "dtc_version": VERSION,
              "url": f"https://github.com/{SLUG}/commit/{REV}",
              "source": "GitHub tag and per-file Git blob IDs, checked against pinned HTTPS text",
              "scope": "DTC source, grammar, shipped frontend, headers, Makefile and license only",
              "git_blob_ids": BLOBS, "files": files, "local_modifications": False,
              "license": "COPYING plus original notices and exceptions in individual sources",
              "downloaded_binaries": False, "upstream_build_scripts_executed": False}
    lock = REPORT / "sources.json"
    if lock.exists():
        check(json.loads(guarded(lock, REPORT).read_text("utf8")) == record, "source lock drift")
    elif fetch:
        save("sources", record)
    else:
        raise ValueError("DTC source lock missing")
    return record


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--fetch", action="store_true", help="Only fetch source text pinned above")
    result = verify(cli.parse_args().fetch)
    print("Verified", len(result["files"]), "pinned source and license texts", REV)
