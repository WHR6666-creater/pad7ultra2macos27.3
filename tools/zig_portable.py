"""Pin and check the approved portable compiler, never install it or change PATH.
Only public ziglang.org artifacts. The default subcommand does not use a network.
"""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile
from pathlib import PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / "build/zig-official"
VERSION = "0.17.1"
NAME = "zig-x86_64-windows-" + VERSION
FILENAME = NAME + ".zip"
URI = "https://ziglang.org/download/" + VERSION + "/" + FILENAME
KEY = "RWSGOq2NVecA2UPNdBUZykf1CCb147pkmdtYxgb3Ti+JO/wCYvhbAb/U"
SHA = "b03f477a1943673e02aca0f570e8030dffd536ce1f45cbc4d3326ec31159562e"
SIZE = 100343666
ARCHIVE = HOME / FILENAME
SIG = HOME / (FILENAME + ".minisig")
PROGRAM = HOME / NAME / "zig.exe"


def need(cond, why):
    if not cond:
        raise ValueError(why)


def fetch(url, dest, limit, sec):
    need(url in (URI, URI + ".minisig") and dest in (ARCHIVE, SIG), "scope")
    need(HOME.resolve().is_relative_to(ROOT) and dest.resolve().parent == HOME.resolve(), "path")
    check_dir(dest)
    HOME.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        return
    tmp = dest.with_suffix(dest.suffix + ".downloading")
    check_dir(tmp)
    need(
        not tmp.exists() and not tmp.is_symlink() and tmp.resolve().parent == HOME.resolve(),
        "unsafe path",
    )
    print("Retrieving", url, flush=True)
    subprocess.run(
        [
            "curl.exe",
            "-q",
            "--silent",
            "--show-error",
            "--fail",
            "--proto",
            "=https",
            "--connect-timeout",
            "15",
            "--max-time",
            str(sec),
            "--max-filesize",
            str(limit),
            "--speed-limit",
            "4096",
            "--speed-time",
            "40",
            "--output",
            str(tmp),
            url,
        ],
        check=True,
        timeout=sec + 10,
    )
    if dest == ARCHIVE:
        need(
            tmp.stat().st_size == SIZE
            and hashlib.file_digest(tmp.open("rb"), "sha256").hexdigest() == SHA,
            "unexpected archive length or digest",
        )
    else:
        need(0 < tmp.stat().st_size <= limit, "invalid signature length")
    tmp.rename(dest)


def verify():
    from nacl.signing import VerifyKey

    check_dir(ARCHIVE)
    check_dir(SIG)
    need(ARCHIVE.stat().st_size == SIZE and 0 < SIG.stat().st_size <= 8192, "file size")
    data = ARCHIVE.read_bytes()
    need(len(data) == SIZE and hashlib.sha256(data).hexdigest() == SHA, "archive integrity")
    lines = SIG.read_bytes().splitlines()
    need(
        len(lines) == 4
        and lines[0].startswith(b"untrusted comment: ")
        and lines[2].startswith(b"trusted comment: "),
        "signature metadata",
    )
    key = base64.b64decode(KEY, validate=True)
    signed = base64.b64decode(lines[1], validate=True)
    need(
        len(key) == 42
        and len(signed) == 74
        and signed[2:10] == key[2:10]
        and signed[:2] in (b"Ed", b"ED"),
        "compiler key",
    )
    vk = VerifyKey(key[10:])
    vk.verify(
        hashlib.blake2b(data, digest_size=64).digest() if signed[:2] == b"ED" else data, signed[10:]
    )
    vk.verify(
        signed[10:] + lines[2][len(b"trusted comment: ") :],
        base64.b64decode(lines[3], validate=True),
    )
    print("Verified official SHA-256 and signature (archive + trusted comment)", flush=True)


def check_dir(path):
    need(
        path.is_relative_to(HOME)
        and path.resolve().is_relative_to(ROOT)
        and path.resolve().is_relative_to(HOME.resolve())
        and ".." not in path.parts,
        "outside project compiler directory",
    )
    for entry in (path, *path.parents):
        if entry == ROOT:
            break
        need(
            not entry.is_symlink() and not getattr(entry, "is_junction", lambda: False)(),
            "reparse point",
        )
        if entry.is_file():
            need(entry.stat().st_nlink == 1, "duplicate path reference")


def unpack():
    check_dir(ARCHIVE)
    seen = set()
    paths = []
    with zipfile.ZipFile(ARCHIVE) as z:
        need(
            len(z.infolist()) < 60000
            and sum(x.file_size for x in z.infolist()) < 1500 * 1024 * 1024,
            "archive size",
        )
        for x in z.infolist():
            p = PurePosixPath(x.filename)
            need(
                p.parts
                and p.parts[0] == NAME
                and ".." not in p.parts
                and "\\" not in x.filename
                and ":" not in x.filename
                and not (x.external_attr >> 16) & 0o170000 == 0o120000,
                "archive path",
            )
            key = x.filename.casefold().rstrip("/")
            need(key not in seen, "duplicate member")
            seen.add(key)
            # The official C frontend, its freestanding includes and license only.
            if x.is_dir() or not (
                x.filename in (NAME + "/zig.exe", NAME + "/LICENSE", NAME + "/README.md")
                or x.filename.startswith(NAME + "/lib/include/")
            ):
                continue
            target = HOME.joinpath(*p.parts)
            check_dir(target)
            target.parent.mkdir(exist_ok=True, parents=True)
            check_dir(target.parent)
            buf = z.read(x)
            if target.exists():
                need(target.read_bytes() == buf, "compiler file locally changed")
            else:
                with target.open("xb") as out:
                    out.write(buf)
            paths.append(target)
    need(
        PROGRAM in paths and (PROGRAM.parent / "LICENSE").is_file(), "missing executable or license"
    )
    print("Selected", len(paths), "official files under build only", flush=True)


def environment():
    env = dict(os.environ)
    for path in ("tmp", "local-cache", "global-cache"):
        check_dir(HOME / path)
        (HOME / path).mkdir(exist_ok=True, parents=True)
    env.update(
        TMP=str(HOME / "tmp"),
        TEMP=str(HOME / "tmp"),
        TMPDIR=str(HOME / "tmp"),
        ZIG_GLOBAL_CACHE_DIR=str(HOME / "global-cache"),
        ZIG_LOCAL_CACHE_DIR=str(HOME / "local-cache"),
        ZIG_LIB_DIR=str(PROGRAM.parent / "lib"),
    )
    return env


def main():
    if sys.argv[1:] == ["--fetch"]:
        fetch(URI + ".minisig", SIG, 8192, 40)
        fetch(URI, ARCHIVE, SIZE, 480)
    else:
        need(not sys.argv[1:], "unknown argument")
    verify()
    unpack()
    a = subprocess.run(
        [str(PROGRAM), "version"],
        env=environment(),
        cwd=HOME,
        check=True,
        capture_output=True,
        timeout=20,
    )
    need(a.stdout.decode("ascii").strip() == VERSION, "version")
    print("Compiler", VERSION)


if __name__ == "__main__":
    main()
