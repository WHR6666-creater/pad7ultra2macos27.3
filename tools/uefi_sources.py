"""Pin a comparison set of Mu headers. Offline by default, no checkouts or firmware."""

import argparse, hashlib, json, re
from concurrent.futures import ThreadPoolExecutor

if __package__:
    from . import upstream as u
else:
    import upstream as u
PARENT = "Project-Silicium/Mu-Silicium"
CORE = "microsoft/mu_basecore"
PARENT_SHA = "afbb34fc538b63ded6b767e644f800c55313e854"
CORE_SHA = "e6a6ed8c952a8562f220365c5a45259b2b105657"
OUT = u.ROOT / "reports/uefi-units"
INC = "MdePkg/Include/"
HEADERS = """Uefi Base AArch64/ProcessorBind X64/ProcessorBind Library/BaseMemoryLib Library/BaseLib
Protocol/GraphicsOutput Uefi/UefiBaseType Uefi/UefiSpec Uefi/UefiMultiPhase
Protocol/DevicePath Protocol/SimpleTextIn Protocol/SimpleTextInEx Protocol/SimpleTextOut
Uefi/UefiPxe Uefi/UefiGpt Uefi/UefiInternalFormRepresentation Guid/PcAnsi
IndustryStandard/Bluetooth IndustryStandard/Acpi60
Guid/HiiFormMapMethodGuid Guid/WinCertificate IndustryStandard/Acpi51
IndustryStandard/Acpi50 IndustryStandard/Acpi40 IndustryStandard/Acpi30
IndustryStandard/Acpi20 IndustryStandard/Acpi10 IndustryStandard/AcpiAml Library/HobLib Guid/Fdt Guid/HobList Pi/PiHob Pi/PiBootMode""".split()
ENTRY = "Silicon/Silicium/SiliciumPkg/Sec/AArch64/ModuleEntryPoint.S"
SHIM = "BootShim/BootShim.S"
HELPER = "Silicon/Silicium/SiliciumNullPkg/Library/PlatformSecLibNull/AArch64/PlatformHelperNull.S"
ASSEMBLY = {
    HELPER: (PARENT, "f5a0e84d703e794090b54a3eb1769e4c260b3f3e"),
    ENTRY: (PARENT, "0c05ffa35647ef771284b5a308165c9e9a03cd59"),
    SHIM: ("ayyy7128/Mu-XringO1", "5732b6600acbb64077e76c38e4627bcf35814ef9"),
}
MAIN = "UniXNU/UniXNU"
O1 = "ayyy7128/Mu-XringO1"
Z = {
    MAIN: (
        "71222d64edd2abc26488368adf49898a08c5b0ed",
        [
            "package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf",
            "package/UniXNUPkg/UniXNUPkg.dsc",
        ],
    ),
    O1: (
        "d2056215c99dee6fc2facd9a0a2dd2490889603b",
        [
            SHIM,
            "Platforms/Xiaomi/jinghuPkg/Library/MemoryMapLib/MemoryMapLib.inf",
            "Platforms/Xiaomi/jinghuPkg/jinghu.fdf",
            "Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.inf",
        ],
    ),
}
PATHS = [
    "Silicon/Silicium/" + sub
    for sub in (
        "SiliciumPkg/Library/MemoryMapHelperLib/MemoryMapHelper.c",
        "SiliciumPkg/Library/MemoryMapHelperLib/MemoryMapHelperLib.inf",
        "SiliciumPkg/Library/MemoryInitPeiLib/MemoryInitPei.c",
        "SiliciumPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.inf",
        "SiliciumPkg/SiliciumPkg.dsc.inc",
        "SiliciumPkg/Sec/Sec.c",
        "SiliciumPkg/Sec/Sec.inf",
        "SiliciumPkg/Sec/Sec.h",
        "SiliciumPkg/Sec/AArch64/ArchSec.c",
        "SiliciumNullPkg/Library/PlatformPeiLibNull/PlatformPeiLibNull.inf",
        "SiliciumNullPkg/Library/PlatformPeiLibNull/PlatformPeiNull.c",
        "SiliciumNullPkg/Library/PlatformSecLibNull/PlatformSecLibNull.inf",
        "SiliciumNullPkg/Library/PlatformSecLibNull/PlatformSecNull.c",
    )
]
need = u.require


def lock(slug, sha, files, fetch):
    row = dict(
        slug=slug,
        url="https://github.com/" + slug,
        resolved_sha=sha,
        expected_ref="main@inspection" if slug == PARENT else "parent gitlink Mu_Basecore",
        method="anonymous HTTPS, single tree, git ls-tree, per-file SHA-256 and blob ID",
        license=(
            "BSD-style terms in LICENSE"
            if slug == PARENT
            else "BSD-2-Clause-Patent, individual headers apply"
        ),
        selection=files,
        complete_build=False,
        firmware_identity=None,
        modified=False,
    )
    if slug in Z:
        existing = json.loads(
            (
                u.ROOT
                / "reports/refresh-20261229"
                / (slug.replace("/", "--") + "--" + sha[:12] + ".json")
            ).read_text("utf8")
        )
        need(existing["resolved_sha"] == sha and existing["slug"] == slug, "refresh reference")
        row.update(expected_ref=existing["expected_ref"], license=existing["license"])
    base = u.snapshot(row)
    need(base.resolve().is_relative_to(u.REF.resolve()) and base.resolve() == base, "source path")
    if fetch:
        u.tree(row)
    text = u.git("ls-tree", "-r", sha, cwd=base / ".trees")
    need(text == (base / ".index").read_text("utf8"), "tree drift")
    if slug == PARENT:
        need("160000 commit " + CORE_SHA + "\tMu_Basecore" in text.splitlines(), "base gitlink")
        row["gitlink"] = {"Mu_Basecore": CORE_SHA}
    ids = {
        x.split("\t")[-1]: x.split()[2] for x in text.splitlines() if x.startswith("100644 blob ")
    }
    need(set(files) <= set(ids), "missing paths " + str(set(files) - set(ids)))

    def one(name):
        path = base / name
        if name not in ASSEMBLY:
            u.cleanpath(name)
        else:
            need((slug, ids[name]) == ASSEMBLY[name], "assembly pin")
        need(path.resolve().is_relative_to(base) and path.resolve() == path, "source file")
        if fetch:
            for retry in range(3):
                try:
                    if name not in ASSEMBLY:
                        u.raw(row, name)
                    elif not path.exists():
                        data = u.run(
                            "curl.exe",
                            "--silent",
                            "--show-error",
                            "--fail",
                            "--proto",
                            "=https",
                            "--max-time",
                            "20",
                            "--max-filesize",
                            "1048576",
                            "--connect-timeout",
                            "7",
                            f"https://raw.githubusercontent.com/{slug}/{sha}/{name}",
                        )
                        need(
                            b"\x00" not in data
                            and data.decode("utf8")
                            and hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
                            == ids[name],
                            "text drift",
                        )
                        path.parent.mkdir(parents=True, exist_ok=True)
                        with path.open("xb") as stream:
                            stream.write(data)
                    break
                except ValueError as exc:
                    if retry == 2 or not str(exc).startswith("curl: ("):
                        raise
        b = path.read_bytes()
        need(hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest() == ids[name], "source blob drift")
        need(len(b) <= 1048576 and b"\0" not in b and b.decode("utf8"), "bad text")
        return name, hashlib.sha256(b).hexdigest()

    with ThreadPoolExecutor(max_workers=2) as pool:
        row["files"] = dict(pool.map(one, files))
    row["blob_ids"] = {name: ids[name] for name in files}
    if slug == PARENT:
        data = (base / ".gitmodules").read_text("utf8")
        need(
            re.search(
                r'\[submodule "Mu_Basecore"\]\s+path = Mu_Basecore\s+url = https://github.com/microsoft/mu_basecore\.git\s',
                data,
            ),
            "wrong parent",
        )
    elif slug == CORE:
        need(
            "SPDX-License-Identifier: BSD-2-Clause-Patent"
            in (base / "License.txt").read_text("utf8"),
            "base license",
        )
    return row


def verify(fetch=False):
    parent = lock(PARENT, PARENT_SHA, [".gitmodules", "LICENSE", ENTRY, HELPER, *PATHS], fetch)
    core = lock(
        CORE,
        CORE_SHA,
        [
            "License.txt",
            "MdePkg/Library/DxeHobLib/DxeHobLib.inf",
            "MdePkg/Library/DxeHobLib/HobLib.c",
        ]
        + [INC + p + ".h" for p in HEADERS],
        fetch,
    )
    data = dict(
        parent=parent, core=core, device_verified=False, matched_o80_firmware=None, source_only=True
    )
    data.update(o1=lock(O1, *Z[O1], fetch), main=lock(MAIN, *Z[MAIN], fetch))
    path = OUT / "sources.json"
    if fetch:
        data.update(checked_utc=u.utc())
        u.output(path, data)
    else:
        pinned = json.loads(path.read_text("utf8"))
        data.update(checked_utc=pinned["checked_utc"])
        need(data == pinned, "source lock drift")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    data = verify(parser.parse_args().fetch)
    print("Comparison only", PARENT_SHA, CORE_SHA, len(HEADERS), "headers")
