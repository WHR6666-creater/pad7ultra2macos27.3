"""Read-only verification of locally held macOS 27.3 restore members.

This module never contacts a server, installs a package, interprets a trust cache,
changes a signature or executes the input kernel. Verification is consistency
against pinned inputs, not independent authentication of Apple signatures.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import re
import struct
import sys

PRODUCT = "27.3", "26C62"
IDENTITY = "Mac17,11", "k114cap", 0x6050, 4
VARIANT = "Customer Erase Install (IPSW)"  # an identity label only
SYSTEM = (599, "55234f47dd7a884a53ed5c9c325934253b75da62790351701a210b4f35089400")
MANIFEST = (36512381, "3b4eb8111d79281024be86734bc0c92b6dffd9a7145017507db318837be50a50")
CACHE = (124583936, "7e467fe71f477b9ccdb9aa6381f0531cf604d407d7df9cbdf69d4e95937b109e")
PAYLOAD = (32746887, "19d6897a67c739e60f0f5008149adb3a838556c168efb8c5d04642b88eae713c")
MEMBERS = {
    "KernelCache": ("krnl", 32747292, "05a8017b5cdc690daa491593dcd1bc8097126402cdfd1e3aad91c768b89a545e"),
    "DeviceTree": ("dtre", 106627, "0b222bf170e47e5ca415c5fea244e524e9a427cd2a4436d50e4ba75b18f16c57"),
    "StaticTrustCache": ("trst", 445897, "d81cc8b4860ba40e8d85974235b0dacdacd48a5834d38edda70a29396e6e70de"),
    "Cryptex1,SystemTrustCache": ("trcs", 3503, "4ec3d016f52495a24994f192e4b0a7e64dad2272f33e424175135b6187de5148"),
    "Cryptex1,AppTrustCache": ("trca", 2135, "b74bfb096b4a4cdcaed2cfdbcad1a52a5c52e51fff1c3a4afe25a98a6d66fd64"),
}


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_file(path, pin):
    length, expected = pin
    path = Path(path).absolute()
    require(path == path.resolve() and path.is_file(), "missing or linked input")
    require(path.stat().st_size == length and 0 < length <= 160 << 20, "wrong input size")
    with path.open("rb") as f:
        data = f.read(length + 1)
    require(len(data) == length and digest(data) == expected, "input SHA-256 mismatch")
    return data


def unique_identity(system, manifest):
    def product(x):
        return x.get("ProductVersion"), x.get("ProductBuildVersion")
    require(product(system) == product(manifest) == PRODUCT, "wrong system version or build")
    model, board, chip, number = IDENTITY
    supported = manifest.get("SupportedProductTypes")
    require(type(supported) is list and model in supported, "product is not the pinned Mac")
    ids = manifest.get("BuildIdentities")
    require(type(ids) is list and 0 < len(ids) <= 1024, "identity list")
    hits = []
    for row in ids:
        info = row["Info"]
        if (info.get("DeviceClass"), info.get("RestoreBehavior"), info.get("Variant")) != (
                board, "Erase", VARIANT):
            continue
        fields = (row["ApChipID"], row["ApBoardID"])
        require(all(type(x) is str and re.fullmatch(r"0x[0-9a-fA-F]{1,8}", x) for x in fields),
                "chip or board syntax")
        if tuple(int(x, 16) for x in fields) == (chip, number):
            hits.append(row["Manifest"])
    require(len(hits) == 1, "ambiguous or absent build identity")
    record = hits[0]
    require(all(k in record for k in MEMBERS), "missing restore member")
    paths = [record[k]["Info"]["Path"] for k in MEMBERS]
    require(len(set(paths)) == len(MEMBERS) and paths[0] == "kernelcache.release.mac17j",
            "wrong or duplicated archive member")
    # These strings are never joined to a local path.
    for path in paths:
        require(type(path) is str and len(path) <= 255 and
                all(re.fullmatch(r"[A-Za-z0-9_][-A-Za-z0-9_.]*", s) for s in path.split("/")),
                "invalid archive member name")
    return record


def field(data, start, limit):
    """Return a single bounded, definite-length DER field without copying its body."""
    require(0 <= start and start + 2 <= limit <= len(data), "short field")
    tag, length = data[start], data[start+1]
    require(tag & 31 != 31, "extended tag unsupported")
    pos = start + 2
    if length >= 128:
        n = length & 127
        require(1 <= n <= 4 and pos + n <= limit and data[pos] != 0, "invalid length form")
        length = int.from_bytes(data[pos:pos+n], "big")
        require(length >= 128, "nonminimal length")
        pos += n
    require(length <= limit - pos, "field overrun")
    return tag, pos, pos + length


def container(raw, expected):
    """Only the public headers and the data span are needed. Tail objects stay opaque."""
    require(expected in {x[0] for x in MEMBERS.values()}, "unexpected payload identity")
    data = memoryview(raw)
    tag, pos, limit = field(data, 0, len(data))
    require(tag == 48 and limit == len(data), "IM4P envelope")
    items = []
    while pos < limit:
        require(len(items) < 6, "extra fields")
        tag, first, pos = field(data, pos, limit)
        items.append((tag, data[first:pos]))
    tags = [item[0] for item in items]
    suffix = {"krnl": [48, 160], "dtre": [48]}.get(expected, [])
    require(tags == [22, 22, 22, 4] + suffix, "wrong payload shape")
    require(items[0][1] == b"IM4P" and items[1][1] == expected.encode("ascii"),
            "wrong component")
    require(0 < len(items[2][1]) <= 128 and all(32 <= c < 127 for c in items[2][1]), "descriptor")
    payload = items[3][1]
    require(len(payload) > 0, "empty payload")
    if expected == "krnl":
        require(payload[:4] == b"bvx2" and (len(payload), digest(payload)) == PAYLOAD,
                "unrecognised kernel compression or content")
    return payload


def check_member(data, entry, kind):
    ref = entry.get("Digest")
    require(type(ref) is bytes and len(ref) == 48 and hashlib.sha384(data).digest() == ref,
            "manifest digest mismatch")
    return container(data, kind)


def kernel_version(data):
    require(len(data) >= 32, "short kernel")
    magic, arch, sub, kind, count, size = struct.unpack_from("<6I", data)
    require((magic, arch, sub & 0xFFFFFF, kind) == (0xFEEDFACF, 0x100000C, 2, 12),
            "expected arm64e MH_FILESET")
    require(1 <= count <= 4096 and count * 8 <= size <= len(data) - 32, "fileset commands")
    versions = set(re.findall(rb"Darwin Kernel Version ([0-9.]+):[^\0]{1,250}xnu-([0-9.]+)~", data))
    require(versions == {(b"27.3.0", b"13432.61.2")}, "unexpected Apple kernel version")
    return dict(darwin="27.3.0", xnu="13432.61.2", kind="MH_FILESET", arch="arm64e")


def verify(folder, cache):
    folder = Path(folder)
    system = plistlib.loads(read_file(folder / "SystemVersion.plist", SYSTEM))
    manifest = plistlib.loads(read_file(folder / "BuildManifest.plist", MANIFEST))
    selection = unique_identity(system, manifest)
    records = {}
    for name, (kind, size, expected) in MEMBERS.items():
        path = folder / (name.replace(",", "-") + ".im4p")
        raw = read_file(path, (size, expected))
        body = check_member(raw, selection[name], kind)
        records[name] = dict(size=size, sha256=expected, type=kind, manifest_sha384_match=True,
                             payload_size=len(body))
    info = kernel_version(read_file(cache, CACHE))
    return dict(product=PRODUCT[0], build=PRODUCT[1], reference_model=IDENTITY[0],
                reference_board=IDENTITY[1], identities=len(manifest["BuildIdentities"]),
                manifest_sha256=MANIFEST[1], version_sha256=SYSTEM[1],
                members=records, cache=dict(info, size=CACHE[0], sha256=CACHE[1]),
                verified_scope="local-input-consistency", installed=False, device_verified=False,
                signature_validation_performed=False, code_executed_from_inputs=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--members", required=True, type=Path)
    p.add_argument("--cache", required=True, type=Path)
    args = p.parse_args()
    try:
        result = verify(args.members, args.cache)
    except (KeyError, ValueError, OSError, TypeError, plistlib.InvalidFileException) as exc:
        print("blocked:", type(exc).__name__, file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
