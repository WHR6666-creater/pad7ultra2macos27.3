#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Reproducible, offline macOS menu-bar app packaging. Never launches the app."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import plistlib
import re
import stat
import struct
import subprocess
import tempfile
import zipfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUTPUT = ROOT / "build" / "menubar"
VERSION = "0.1.0"
MODULE = "github.com/ebitengine/purego"
DEPENDENCY = "v0.11.3"
PRODUCT = "JinghuMeter"
NAME = f"{PRODUCT}-{VERSION}-macos-arm64.zip"
CONTENTS = "Jinghu Meter.app/Contents/"
BINARY = CONTENTS + "MacOS/" + PRODUCT
PLIST = CONTENTS + "Info.plist"
LICENSES = {"LICENSE.txt", "Go-LICENSE.txt", "purego-LICENSE.txt", "NOTICE.txt"}
RESOURCES = CONTENTS + "Resources/"
NOTICE = """Jinghu Meter 0.1.0
Copyright (c) 2026 WHR6666-creater and pad7ultra2macos27.3 contributors
MIT. Source: https://github.com/WHR6666-creater/pad7ultra2macos27.3/tree/main/tools/menubar
Built with the Go runtime. See Go-LICENSE.txt.
Includes unmodified purego v0.11.3. Copyright The Ebitengine Authors.
Apache License 2.0. See purego-LICENSE.txt.

仅供开发验证。电池净功率由驱动快照估算，PD 请求不代表实际输入功率。
系统热状态与电池温度分别显示。没有实时 CPU 或 GPU 频率计数器。
工具不会调频、切换充电协议、修改分区或发送数据。
"""


def require(ok: bool, message: str):
    if not ok:
        raise ValueError(message)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def plist_data() -> bytes:
    return plistlib.dumps({
        "CFBundleDevelopmentRegion": "zh-Hans",
        "CFBundleDisplayName": "Jinghu Meter",
        "CFBundleExecutable": PRODUCT,
        "CFBundleIdentifier": "io.github.whr6666-creater.JinghuMeter",
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": "Jinghu Meter",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "12.0",
        "LSUIElement": True,
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
    }, sort_keys=True)


def inspect_executable(data: bytes) -> dict:
    """Check target and layout. No claim about Apple signing or runtime compatibility."""
    require(32 <= len(data) <= 32 * 1024**2, "executable size")
    magic, cpu, subtype, kind, ncmd, size, flags, zero = struct.unpack_from("<8I", data)
    require((magic, cpu, subtype, kind) == (0xFEEDFACF, 0x0100000C, 0, 2), "expected arm64 MH_EXECUTE")
    end = 32 + size
    require(zero == 0 and 0 < ncmd <= 256 and end <= len(data) and (flags & 0x200000), "Mach-O header")
    offset = 32
    seen = set()
    entry = text_end = sig_offset = minimum = 0
    libraries = []
    for _ in range(ncmd):
        require(offset + 8 <= end, "truncated load command")
        code, length = struct.unpack_from("<II", data, offset)
        require(length >= 8 and length % 8 == 0 and offset + length <= end, "load command size")
        if code in {0x32, 0x80000028, 0x1D}:
            require(code not in seen, "duplicate load command")
        seen.add(code)
        if code == 0x32:  # LC_BUILD_VERSION
            require(length >= 24, "build version size")
            platform, minimum = struct.unpack_from("<II", data, offset + 8)
            require(platform == 1 and minimum == 12 << 16, "expected macOS 12 minimum")
        elif code == 0x80000028:  # LC_MAIN
            require(length == 24, "entry size")
            entry, = struct.unpack_from("<Q", data, offset + 8)
        elif code == 0x1D:  # LC_CODE_SIGNATURE, presence and extent only
            require(length == 16, "signature layout")
            sig_offset, extent = struct.unpack_from("<II", data, offset + 8)
            require(extent and sig_offset + extent == len(data), "signature extent")
        elif code == 0x19:  # LC_SEGMENT_64
            require(length >= 72, "segment command size")
            if data[offset + 8:offset + 24].rstrip(b"\0") == b"__TEXT":
                start, text_end, _, prot = struct.unpack_from("<QQII", data, offset + 40)
                require(start == 0 and prot & 4 and not prot & 2, "text permissions")
        elif code == 0xC:
            require(length >= 24, "dylib header")
            at, = struct.unpack_from("<I", data, offset + 8)
            require(24 <= at < length, "dylib name")
            name = data[offset + at:offset + length].split(b"\0", 1)[0].decode("ascii")
            require(name in {"/usr/lib/libSystem.B.dylib", "/usr/lib/libresolv.9.dylib"}, "unexpected library")
            libraries.append(name)
        else:
            require(code in {0x80000022, 0x2, 0xB, 0xE}, "unexpected load command")
        offset += length
    require(offset == end and minimum and end <= entry < text_end <= sig_offset, "missing or invalid entry")
    require("/usr/lib/libSystem.B.dylib" in libraries, "missing system library")
    return {"mach_o": "arm64", "platform": "macOS", "min_os": "12.0", "entry": entry,
            "libraries": libraries, "bytes": len(data), "sha256": digest(data)}


def archive(exe: bytes, licenses: dict[str, bytes]) -> bytes:
    require(set(licenses) == LICENSES, "license inventory")
    files = {BINARY: exe, PLIST: plist_data(), **{RESOURCES + k: v for k, v in licenses.items()}}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in sorted(files.items()):
            item = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            item.create_system = 3
            item.external_attr = (stat.S_IFREG | (0o755 if name == BINARY else 0o644)) << 16
            z.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return buf.getvalue()


def inspect_archive(raw: bytes) -> dict:
    require(0 < len(raw) <= 40 * 1024**2, "archive size")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = {BINARY, PLIST} | {RESOURCES + name for name in LICENSES}
        require(len(z.infolist()) == len(names) and set(z.namelist()) == names, "bundle contents")
        for item in z.infolist():
            mode = stat.S_IFREG | (0o755 if item.filename == BINARY else 0o644)
            require(item.create_system == 3 and item.external_attr >> 16 == mode, "bundle permissions")
            require(0 < item.file_size <= (32 * 1024**2 if item.filename == BINARY else 128 * 1024), "member size")
        require(z.testzip() is None, "ZIP CRC")
        require(z.read(PLIST) == plist_data(), "unexpected Info.plist")
        require(z.read(RESOURCES + "NOTICE.txt") == NOTICE.encode("utf8"), "missing notice")
        for name, text in (("LICENSE.txt", b"MIT License"), ("purego-LICENSE.txt", b"Apache License"),
                           ("Go-LICENSE.txt", b"Go Authors")):
            require(text in z.read(RESOURCES + name), "wrong notice: " + name)
        info = inspect_executable(z.read(BINARY))
    return {"file": NAME, "sha256": digest(raw), "bytes": len(raw), "executable": info,
            "appkit_run": False, "device_tested": False, "notarized": False}


def build() -> dict:
    env = dict(os.environ, GOENV="off", GOWORK="off", GOTOOLCHAIN="local", GOPROXY="off",
               GOFLAGS="", GOOS="darwin", GOARCH="arm64", GOARM64="v8.0", CGO_ENABLED="0")

    def go(*args: str) -> str:
        return subprocess.check_output(["go", *args], env=env, cwd=HERE, text=True).strip()

    go("mod", "verify")
    require(go("list", "-mod=readonly", "-m", "-f", "{{.Version}}", MODULE) == DEPENDENCY, "module pin")
    dep = Path(go("list", "-mod=readonly", "-m", "-f", "{{.Dir}}", MODULE))
    licenses = {
        "LICENSE.txt": (ROOT / "LICENSE").read_bytes(),
        "Go-LICENSE.txt": (Path(go("env", "GOROOT")) / "LICENSE").read_bytes(),
        "purego-LICENSE.txt": (dep / "LICENSE").read_bytes(),
        "NOTICE.txt": NOTICE.encode("utf8"),
    }
    tag = re.search(r'\bappVersion\s*=\s*"([0-9.]+)"', (HERE / "battery.go").read_text("utf8"))
    require(tag and tag.group(1) == VERSION, "app and bundle versions")
    go("vet", "-mod=readonly", "./...")
    with tempfile.TemporaryDirectory(prefix="jinghu-meter-") as temp:
        def compile_in(name: str) -> bytes:
            folder = Path(temp) / name
            folder.mkdir()
            path = folder / PRODUCT
            go("build", "-trimpath", "-buildvcs=false", "-mod=readonly",
               "-ldflags=-s -w -buildid=", "-o", str(path), ".")
            return path.read_bytes()

        exe = compile_in("first")
        again = compile_in("second")
        require(exe == again, "different executable bytes")
        raw = archive(exe, licenses)
        require(raw == archive(again, licenses), "different ZIP bytes")
        proof = inspect_archive(raw)
    OUTPUT.mkdir(exist_ok=True, parents=True)
    destination = OUTPUT / NAME
    require(not destination.is_symlink(), "invalid output path")
    with tempfile.NamedTemporaryFile(dir=OUTPUT, delete=False) as f:
        tmp = Path(f.name)
        f.write(raw)
    try:
        require(inspect_archive(tmp.read_bytes()) == proof, "archive changed on disk")
        tmp.replace(destination)
    finally:
        tmp.unlink(missing_ok=True)
    return {**proof, "compiler": go("env", "GOVERSION"), "two_identical_builds": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Validate the existing local product only")
    args = parser.parse_args()
    report = inspect_archive((OUTPUT / NAME).read_bytes()) if args.check else build()
    print(json.dumps(report, indent=2, ensure_ascii=False))
