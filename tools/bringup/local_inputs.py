"""Verify selected unencrypted files in a local 26C62 ZIP64 restore archive.

Only fixed file names are read. Nothing is downloaded, decrypted or installed.
The optional decoder must be the exact open-source host utility built for this lab.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import subprocess
import tempfile
import zipfile

from . import restore, sources
from .restore import require

ARCHIVE_SIZE = 25967679363
DECODER = "ce611895bae2e77fbebbf695927445b3eff80aba1730ed1fa0e9bc11cb897e08"
STAGE = sources.PROJECT / "build/bringup"
DEST = STAGE / "local-26C62"


def member(archive, name, pin):
    n, expected = pin
    info = archive.getinfo(name)
    require(info.filename == info.orig_filename == name and not info.is_dir() and not info.flag_bits & 1
            and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            and 0 < info.compress_size <= 48 << 20 and info.file_size == n <= 48 << 20,
            "unsupported or oversized ZIP member")
    with archive.open(info) as stream:
        data = stream.read(n+1)
    require(len(data) == n and restore.digest(data) == expected, "archive member mismatch")
    return data


def from_zip(ipsw, output):
    path = Path(ipsw).absolute()
    require(path.resolve() == path and path.is_file() and path.stat().st_size == ARCHIVE_SIZE,
            "expected a complete 26C62 archive")
    with zipfile.ZipFile(path, "r") as archive:
        require(len(archive.infolist()) == len(set(archive.namelist())) == 1801, "ZIP inventory")
        system = member(archive, "SystemVersion.plist", restore.SYSTEM)
        manifest = member(archive, "BuildManifest.plist", restore.MANIFEST)
        selected = restore.unique_identity(plistlib.loads(system), plistlib.loads(manifest))
        (output/"BuildManifest.plist").write_bytes(manifest)
        (output/"SystemVersion.plist").write_bytes(system)
        for name, (kind, size, sha) in restore.MEMBERS.items():
            ref = selected[name]
            raw = member(archive, ref["Info"]["Path"], (size, sha))
            restore.check_member(raw, ref, kind)
            (output / (name.replace(",", "-")+".im4p")).write_bytes(raw)


def decode(folder, utility, dest):
    path = Path(utility).absolute()
    require(path == path.resolve() and path.is_file() and path.stat().st_size < 2 << 20 and
            hashlib.sha256(path.read_bytes()).hexdigest() == DECODER, "unknown LZFSE decoder")
    kind, size, sha = restore.MEMBERS["KernelCache"]
    payload = restore.container(restore.read_file(folder/"KernelCache.im4p", (size, sha)), kind)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        source = Path(tmp) / "data.lzfse"
        source.write_bytes(payload)
        subprocess.run([str(path), "-decode", "-i", str(source), "-o", str(dest/"stock.kc")],
                       stdin=subprocess.DEVNULL, check=True, timeout=90)
    return restore.verify(folder, dest/"stock.kc")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--ipsw", type=Path)
    group.add_argument("--members", type=Path, help="already selected original IM4P and plist files")
    p.add_argument("--decoder", required=True, type=Path)
    opts = p.parse_args()
    require(STAGE.resolve() == STAGE and not DEST.exists() and not DEST.is_symlink(),
            "output directory already exists or is linked")
    STAGE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=STAGE) as tmp:
        work = Path(tmp) / "verified"
        work.mkdir()
        if opts.ipsw is not None:
            from_zip(opts.ipsw, work)
            folder = work
        else:
            folder = opts.members.absolute()
        report = decode(folder, opts.decoder, work)
        require(not DEST.exists(), "refusing to replace an existing directory")
        work.rename(DEST)
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
