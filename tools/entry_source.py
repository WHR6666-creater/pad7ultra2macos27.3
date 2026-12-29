"""Offline, source-only comparison of O1 FDT publication and the UniXNU entry-HOB consumer.
No firmware reads, include traversal, remote operations, binaries or external programs.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import sys
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tools.os_records import digest, parse_json, publish, read_bytes

OUT = ROOT / "reports/entry-source"
REVISIONS = {
    "o1": ("ayyy7128/Mu-XringO1", "d2056215c99dee6fc2facd9a0a2dd2490889603b"),
    "main": ("UniXNU/UniXNU", "71222d64edd2abc26488368adf49898a08c5b0ed"),
    "parent": ("Project-Silicium/Mu-Silicium", "afbb34fc538b63ded6b767e644f800c55313e854"),
    "core": ("microsoft/mu_basecore", "e6a6ed8c952a8562f220365c5a45259b2b105657"),
}
# Only these texts and their individual records are read. A DSC/INF include is never opened by name.
FILES = {
    "board": ("o1", "refresh", "Platforms/Xiaomi/jinghuPkg/jinghu.dsc",
        "b637d4c6af5555ac1c7ee1bd7bbe2072a268d4f7"),
    "dxe": ("o1", "refresh", "Platforms/Xiaomi/jinghuPkg/Include/DXE.inc",
        "84da9484675ec21081f56eb0248a44609fcabd6a"),
    "o1fdt": ("o1", "refresh", "Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c",
        "80a502a9a0a6697045554e83e777bbfdca04daa7"),
    "map": ("o1", "refresh", "Platforms/Xiaomi/jinghuPkg/Library/MemoryMapLib/MemoryMapLib.c",
        "ac6fa98b5941f0c80033645a9a2670f68dd9af34"),
    "dynamic": ("o1", "refresh", "Silicon/Xring/O1Pkg/Include/O1DynamicRam.h",
        "e7d245d9457390d161783651f67f2d733d1bf0eb"),
    "o1inc": ("o1", "rehearsal", "Silicon/Xring/O1Pkg/O1Pkg.dsc.inc",
        "ea1e875d4629c39ebbbca2837df1971be111fc65"),
    "boardfv": ("o1", "uefi", "Platforms/Xiaomi/jinghuPkg/jinghu.fdf",
        "92c3da3a0087f9a94e7dfe805efa15d459d35dbf"),
    "mapinf": ("o1", "uefi", "Platforms/Xiaomi/jinghuPkg/Library/MemoryMapLib/MemoryMapLib.inf",
        "5035278d0cabc493d2412ff3dda6509b676754f4"),
    "o1inf": ("o1", "uefi", "Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.inf",
        "d94174e0d4fbac41b79935aaf700a6ae9068fc67"),
    "shim": ("o1", "uefi", "BootShim/BootShim.S",
        "5732b6600acbb64077e76c38e4627bcf35814ef9"),
    "ram": ("main", "refresh", "package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c",
        "fb997cedf15c6d9957dd0a5dc0f698dc69000e45"),
    "raminf": ("main", "uefi", "package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf",
        "1cf1f5c7fc4429af5009a00aea49a2415b6db2b7"),
    "package": ("main", "uefi", "package/UniXNUPkg/UniXNUPkg.dsc",
        "782e9f2c8d1e9372f9d0aba096d504320686424a"),
    "modules": ("parent", "uefi", ".gitmodules",
        "901009ac612f69713683b6c4c002b74a8a8e8e2e"),
    "parent": ("parent", "uefi", "Silicon/Silicium/SiliciumPkg/SiliciumPkg.dsc.inc",
        "12becd6aa7822be4c973770b1e65762d64c84586"),
    "secinf": ("parent", "uefi", "Silicon/Silicium/SiliciumPkg/Sec/Sec.inf",
        "79afd196dde3695ce1b825a1596b8aa121e161dd"),
    "sec": ("parent", "uefi", "Silicon/Silicium/SiliciumPkg/Sec/Sec.c",
        "8d586b358a5e1a8eb4f4516007efe7fb4887eb3b"),
    "entry": ("parent", "uefi", "Silicon/Silicium/SiliciumPkg/Sec/AArch64/ModuleEntryPoint.S",
        "0c05ffa35647ef771284b5a308165c9e9a03cd59"),
    "secnullinf": ("parent", "uefi", "Silicon/Silicium/SiliciumNullPkg/Library/PlatformSecLibNull/PlatformSecLibNull.inf",
        "43f7c4eb7add280983252aee28dd07613216f084"),
    "secnull": ("parent", "uefi", "Silicon/Silicium/SiliciumNullPkg/Library/PlatformSecLibNull/PlatformSecNull.c",
        "112577b7796efb2eb7ef2c6b4878971f3e19f94a"),
    "asminit": ("parent", "uefi", "Silicon/Silicium/SiliciumNullPkg/Library/PlatformSecLibNull/AArch64/PlatformHelperNull.S",
        "f5a0e84d703e794090b54a3eb1769e4c260b3f3e"),
    "peinullinf": ("parent", "uefi", "Silicon/Silicium/SiliciumNullPkg/Library/PlatformPeiLibNull/PlatformPeiLibNull.inf",
        "34af87247fea7bbc58977f5289cecd0360f841c8"),
    "peinull": ("parent", "uefi", "Silicon/Silicium/SiliciumNullPkg/Library/PlatformPeiLibNull/PlatformPeiNull.c",
        "376c466a4a444ff12fb98b9eafdd9d9a2b25d3fd"),
    "helperinf": ("parent", "uefi", "Silicon/Silicium/SiliciumPkg/Library/MemoryMapHelperLib/MemoryMapHelperLib.inf",
        "1aa7576b1369539b6d20b3851a85054388bfa877"),
    "helper": ("parent", "uefi", "Silicon/Silicium/SiliciumPkg/Library/MemoryMapHelperLib/MemoryMapHelper.c",
        "6e09b1c33a52cdbf359d825f3d4039c8a3ade49c"),
    "meminitinf": ("parent", "uefi", "Silicon/Silicium/SiliciumPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.inf",
        "0ddd88cca09fbd5abe42fe151321038c85104736"),
    "meminit": ("parent", "uefi", "Silicon/Silicium/SiliciumPkg/Library/MemoryInitPeiLib/MemoryInitPei.c",
        "035254a2de8651ddf25adfa407be7aac88f96fd2"),
    "types": ("core", "uefi", "MdePkg/Include/AArch64/ProcessorBind.h",
        "7811d43e23d30ccda679d34265232049b691f079"),
    "base": ("core", "uefi", "MdePkg/Include/Base.h",
        "3b961b7faeb8cde02f14a56771bf4a4b9273f1e1"),
    "uefi": ("core", "uefi", "MdePkg/Include/Uefi/UefiBaseType.h",
        "5bd6e59a934230864d3cefc1f0d03c9862c04fa0"),
    "pihob": ("core", "uefi", "MdePkg/Include/Pi/PiHob.h",
        "160ffed9ae08477d4d7d5d2ae454a4d49500656d"),
    "hobmacros": ("core", "uefi", "MdePkg/Include/Library/HobLib.h",
        "6d04c1ca33f6d271cd41817fa024f5bcd6a4e155"),
    "hoblib": ("core", "uefi", "MdePkg/Library/DxeHobLib/HobLib.c",
        "800ba4b341f28270b5c992254fa70c2142c654c3"),
    "hobinf": ("core", "uefi", "MdePkg/Library/DxeHobLib/DxeHobLib.inf",
        "603cf6388232253ddb58db96aa1556d676374825"),
    "hobguid": ("core", "uefi", "MdePkg/Include/Guid/HobList.h",
        "c94f89a6a929485f7a53b095764e695b91850c1d"),
    "fdtguid": ("core", "uefi", "MdePkg/Include/Guid/Fdt.h",
        "5a990f61f7bc3f71185844b2c22de53bd4911a1b"),
}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def locked(raw, record, role, name, oid):
    need((record["slug"], record["resolved_sha"]) == REVISIONS[role], "input.revision")
    if "modified" in record:
        need(record["modified"] is False and record["firmware_identity"] is None
             and record["complete_build"] is False, "input.comparison")
    else:
        need(record["local_modifications"] is False and record["remote_resolved"] is True, "input.lock")
    ids = record.get("blob_ids", record.get("git_blob_ids", {}))
    got = hashlib.sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False).hexdigest()
    need(got == ids[name] == oid and digest(raw) == record["files"][name], "input.digest")
    need(raw and b"\0" not in raw, "input.text")
    return raw.decode("utf-8-sig")


def read_inputs():
    load = lambda path: parse_json(read_bytes(ROOT / "reports" / path))
    unit = load("uefi-units/sources.json")
    refresh = {"o1": load("refresh-20261229/ayyy7128--Mu-XringO1--d2056215c99d.json"),
               "main": load("refresh-20261229/UniXNU--UniXNU--71222d64edd2.json")}
    locks = {"refresh": refresh, "uefi": unit,
             "rehearsal": {"o1": load("rehearsal/ayyy7128--Mu-XringO1.json")}}
    docs, records = {}, {}
    for key, (role, group, name, oid) in FILES.items():
        slug, sha = REVISIONS[role]
        path = ROOT / "refs" / slug / sha / name
        need(path.resolve() == path.absolute(), "input.link")
        raw = read_bytes(path)
        docs[key] = locked(raw, locks[group][role], role, name, oid)
        records[key] = {"role": role, "lock": group, "path": name, "blob": oid, "sha256": digest(raw)}
    parent = ROOT / "refs" / REVISIONS["parent"][0] / REVISIONS["parent"][1]
    index = parent / ".index"
    need(index.resolve() == index.absolute(), "input.index")
    link = "160000 commit " + REVISIONS["core"][1] + "\tMu_Basecore"
    need(read_bytes(index).decode("utf8").splitlines().count(link) == 1
         and unit["parent"]["gitlink"]["Mu_Basecore"] == REVISIONS["core"][1]
         and re.search(r'\[submodule "Mu_Basecore"\]\s+path = Mu_Basecore\s+url = '
                       r'https://github\.com/microsoft/mu_basecore\.git\s', docs["modules"]),
         "input.basecore_link")
    need(not refresh["o1"]["gitlinks"] and unit["matched_o80_firmware"] is None
         and unit["device_verified"] is False, "input.version_assumptions")
    return docs, records


def code(text):
    """Preserve quoted strings and source line numbering, ignore C and assembly comments."""
    token = r'"(?:\\.|[^"\\])*"|/\*.*?\*/|//[^\n]*'
    return re.sub(token, lambda m: m[0] if m[0].startswith('"') else " " + "\n" * m[0].count("\n"),
                  text, flags=re.S)


def trace(text, *terms):
    """Require the specified subsequence, returning source line numbers, never the source itself."""
    pos, marks = 0, []
    for item in terms:
        at = text.find(item, pos)
        need(at >= pos and item, "path.order")
        marks.append(text.count("\n", 0, at) + 1)
        pos = at + len(item)
    return marks


def declaration(text, key):
    values = re.findall(r"^\s*" + re.escape(key) + r"\s*=\s*([A-Za-z0-9_./-]+)\s*$", text, re.M)
    need(len(values) == 1, "declaration.ambiguous")
    return values[0]


def binding(text, key):
    return re.findall(r"^\s*" + re.escape(key) + r"\s*\|\s*([A-Za-z0-9_./-]+)", text, re.M)


def integer(text, key):
    values = re.findall(r"^\s*#define\s+" + re.escape(key) + r"\s+(0[xX][0-9a-fA-F]+|\d+)[uUlL]*\s*$",
                        code(text), re.M)
    need(len(values) == 1, "declaration.integer")
    return int(values[0], 0)


def const64(text, reg):
    """Decode only literal MOVZ/MOVK declarations, with no general instruction execution."""
    need(reg in ("x2", "x3"), "shim.register")
    words = re.findall(r"^\s*(movz|movk)\s+" + reg + r",\s*#(0x[0-9a-fA-F]+)"
                       r"(?:,\s*lsl\s*#(\d+))?\s*$", code(text), re.M)
    need(words and words[0][0] == "movz", "shim.literal")
    result, seen = 0, set()
    for i, (kind, literal, shift) in enumerate(words):
        n, offset = int(literal, 16), int(shift or 0)
        need(kind == ("movk" if i else "movz") and n < 65536 and offset in (0, 16, 32, 48)
             and offset not in seen, "shim.word")
        seen.add(offset)
        result |= n << offset
    return result


def guid(text, key):
    fragment = code(text).split(key)
    need(len(fragment) >= 2, "guid.missing")
    match = re.match(r"[\s\\=]*\{([^;]+?)\}\s*\\?\s*\}", fragment[1])
    need(match, "guid.format")
    pieces = [int(n, 16) for n in re.findall(r"0x[0-9a-fA-F]+", match[1])]
    widths = (8, 4, 4, 2, 2, 2, 2, 2, 2, 2, 2)
    need(len(pieces) == len(widths) and all(n < 16**w for n, w in zip(pieces, widths)), "guid.parts")
    return str(UUID(hex="".join(f"{n:0{w}x}" for n, w in zip(pieces, widths))))


def driver(inf, entry, filename):
    need(declaration(inf, "MODULE_TYPE") == "DXE_DRIVER" and declaration(inf, "ENTRY_POINT") == entry,
         "driver.entry")
    return trace(inf, "[Sources]", filename, "[Depex]", "TRUE")


def platforms(t):
    need(declaration(t["board"], "PLATFORM_NAME") == "jinghu" and
         declaration(t["board"], "FLASH_DEFINITION") == "jinghuPkg/jinghu.fdf", "board.identity")
    fdt = "O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.inf"
    ram = "UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf"
    marks = {
        "board": trace(t["board"], "!include O1Pkg/O1Pkg.dsc.inc", "[LibraryClasses]",
                       "MemoryMapLib|jinghuPkg/Library/MemoryMapLib/MemoryMapLib.inf", "[Components]", fdt),
        "o1inc": trace(t["o1inc"], "!include SiliciumPkg/SiliciumPkg.dsc.inc"),
        "boardfv": trace(t["boardfv"], "FV = FVMAIN_COMPACT", "[FV.FvMain]", "!include Include/DXE.inc",
                         "[FV.FVMAIN_COMPACT]", "INF SiliciumPkg/Sec/Sec.inf", "SECTION FV_IMAGE = FVMAIN"),
        "dxe": trace(t["dxe"], "INF " + fdt),
        "o1inf": driver(t["o1inf"], "O1FdtDxeInitialize", "O1FdtDxe.c"),
        "package": trace(t["package"], "HobLib|MdePkg/Library/DxeHobLib/DxeHobLib.inf", "[Components]", ram),
        "raminf": driver(t["raminf"], "UniXNURamDiskDxeEntry", "UniXNURamDiskDxe.c"),
    }
    need("gFdtTableGuid" in t["o1inf"] and "HobLib" in t["raminf"] and
         all("UniXNURamDiskDxe" not in t[n] for n in ("board", "boardfv", "dxe", "o1inc")),
         "board.explicit_modules")
    for key in ("PlatformSecLib", "PlatformPeiLib"):
        need(binding(t["parent"], key) == [f"SiliciumNullPkg/Library/{key}Null/{key}Null.inf"]
             and not any(binding(t[n], key) for n in ("board", "o1inc")), "board.null_selection")
    for name, lib, unit in (("secnullinf", "PlatformSecLib", "PlatformSecNull.c"),
                            ("peinullinf", "PlatformPeiLib", "PlatformPeiNull.c"),
                            ("helperinf", "MemoryMapHelperLib", "MemoryMapHelper.c"),
                            ("mapinf", "MemoryMapLib", "MemoryMapLib.c"),
                            ("meminitinf", "MemoryInitPeiLib", "MemoryInitPei.c")):
        need(re.search(r"^\s*LIBRARY_CLASS\s*=\s*" + lib + r"(?:\||\s*$)", t[name], re.M)
             and unit in t[name], "board.library")
    marks["parent"] = trace(t["parent"], "MemoryInitPeiLib|SiliciumPkg/Library/MemoryInitPeiLib/",
                             "MemoryMapHelperLib|SiliciumPkg/Library/MemoryMapHelperLib/",
                             "PlatformPeiLib|SiliciumNullPkg/", "PlatformSecLib|SiliciumNullPkg/",
                             "[LibraryClasses.common.SEC]", "HobLib|EmbeddedPkg/Library/PrePiHobLib/",
                             "[Components]", "SiliciumPkg/Sec/Sec.inf")
    marks["secinf"] = trace(t["secinf"], "[Sources]", "Sec.c", "[Sources.AArch64]", "AArch64/ModuleEntryPoint.S",
                            "PlatformSecLib", "MemoryMapHelperLib", "MemoryInitPeiLib", "PlatformPeiLib", "HobLib")
    return {"evidence_lines": marks, "jinghu_explicit_fdt_component": True,
            "ramdisk_explicit_in_unixnu_package": True, "ramdisk_explicit_in_examined_board_lists": False,
            "both_depex_true": True, "relative_dxe_dispatch_order_proven": False,
            "silicium_parent_is_comparison_only": True, "parent_gitlink_to_core_verified": True,
            "o1_gitlink_to_parent_verified": False, "unixnu_link_to_compared_core_verified": False,
            "selected_images_contain_both_drivers": None}


def shim_layout(asm, dynamic, driver_source):
    # Internal comparisons of literals only. No address is opened, exported or dereferenced.
    base, magic = const64(asm, "x2"), const64(asm, "x3")
    need(base == integer(dynamic, "O1_FDT_HANDOFF_BASE_ADDR") == integer(driver_source, "O1_FDT_HANDOFF_BASE")
         and magic == integer(dynamic, "O1_FDT_HANDOFF_MAGIC_VAL") == integer(driver_source, "O1_FDT_HANDOFF_MAGIC")
         and magic.to_bytes(8, "little") == b"O1FDT001", "shim.fdt_record")
    need(integer(dynamic, "O1_RAM_HANDOFF_BASE_ADDR") == base + 64 and
         integer(dynamic, "O1_RAM_HANDOFF_MAGIC_VAL") != magic, "shim.distinct_cache")
    return trace(code(asm), "movz  x2,", "movz  x3,", "str   x3, [x2, #0]", "str   x0, [x2, #8]",
                 "str   xzr, [x2, #0x40]", "dsb   sy", "_Entry:", "br    x5")


def board_flow(t):
    c = {k: code(t[k]) for k in ("entry", "asminit", "secnull", "peinull", "sec", "helper",
                                 "map", "dynamic", "meminit", "o1fdt")}
    need("AArch64/PlatformHelperNull.S" in t["secnullinf"] and
         re.search(r"ASM_FUNC \(PlatformAssemblyInitialize\)\s+ret\s*$", c["asminit"])
         and re.search(r"PlatformInitialize \(\)\s*\{\s*return;\s*}", c["secnull"]), "sec.null_init")
    need(all("MemoryMapLib" in t[k] for k in ("helperinf", "meminitinf")), "sec.map_bindings")
    sec, mem, dynamic = c["sec"], c["meminit"], c["dynamic"]
    marks = {
        "shim": shim_layout(t["shim"], t["dynamic"], t["o1fdt"]),
        "entry": trace(c["entry"], "ASM_FUNC (_ModuleEntryPoint)", "ASM_PFX (PlatformAssemblyInitialize)",
                       "ASM_PFX (MainEntryPoint):", "MOV64 (x0,", "x0, =ASM_PFX (SecEntry)", "blr   x0"),
        "sec.entry": trace(sec, "SecEntry (VOID)", "SecMain ();"),
        "sec.main": trace(sec, "SecMain (VOID)", "PlatformInitialize ();", "#ifndef MDEPKG_NDEBUG",
                          "PrintFirmwareVersion ();", "#endif", "Status = InitializeMemory ();",
                          "BuildCpuHob (", "Status = PlatformPeim ();", "ProcessLibraryConstructorList ();",
                          "Status = DecompressFirstFv ();", "Status = LoadDxeCoreFromFv ("),
        "sec.optional": trace(sec, "#ifndef MDEPKG_NDEBUG", "ClearFrameBuffer (VOID)",
                              'LocateMemoryRegionByName ("Display Reserved"', "PrintFirmwareVersion (VOID)",
                              "ClearFrameBuffer ();", "#endif"),
        "sec.memory": trace(sec, "InitializeMemory (VOID)", 'LocateMemoryRegionByName ("DXE Heap"',
                            'LocateMemoryRegionByName ("DXE_Heap"', "HobList = HobConstructor (",
                            "PrePeiSetHobList (HobList)", "Status = MemoryPeim (", "BuildStackHob ("),
        "helper": trace(c["helper"], "LocateMemoryRegionByName (", "GetMemoryMap (", "AsciiStriCmp ("),
        "map": trace(c["map"], '"DXE Heap"', '"Display Reserved"', "GetMemoryMap (",
                     "O1DetectAndPublishDynamicRam (", ".Length = Bank1End - O1_MAIN_RAM_START_ADDR"),
        "dynamic": trace(dynamic, "O1DetectAndPublishDynamicRam (", "RamHandoff->Magic ==",
                         "return RamHandoff->Bank1UsableEnd;", "Bank1UsableEnd = DefaultBank1UsableEnd;",
                         "FdtHandoff[0] == O1_FDT_HANDOFF_MAGIC_VAL", "FdtPa = FdtHandoff[1]",
                         "(FdtPa & 0x7ULL) == 0ULL", "O1ParseRamFromFdt ((", "Bank1UsableEnd = DetEnd;",
                         "RamHandoff->Bank1UsableEnd =", "RamHandoff->Magic          ="),
        "meminit.main": trace(mem, "MemoryPeim (", "GetMemoryMap (", "ValidateMemoryMap (", "AddHob (",
                              "FeaturePcdGet (PcdPrePiProduceMemoryTypeInformationHob)",
                              "BuildMemoryTypeInformationHob ("),
        "meminit.types": trace(mem, "AddHob (IN ", "BuildResourceDescriptorHob (", "BuildMemoryAllocationHob ("),
        "peinull": trace(c["peinull"], "PlatformPeim ()", "BuildFvHob (", "return EFI_SUCCESS;"),
        "o1fdt": trace(c["o1fdt"], "O1FdtDxeInitialize (", "Handoff[0] != O1_FDT_HANDOFF_MAGIC",
                       "return EFI_NOT_FOUND;", "FdtPa = Handoff[1];", "FdtCheckHeader (",
                       "return EFI_NOT_FOUND;", "FdtTotalSize (", "FdtSize < sizeof (FDT_HEADER)",
                       "FdtSize > SIZE_2MB", "return EFI_BAD_BUFFER_SIZE;", "AllocateAnyPages, EfiBootServicesData",
                       "CopyMem (", "InstallConfigurationTable (&gFdtTableGuid,", "return Status;"),
    }
    scan = ("shim", *c.keys())
    calls = ("BuildGuidHob", "BuildGuidDataHob", "mEntryArgHobGuid", "DAEE82E6")
    hits = [k for k in scan if any(marker.lower() in code(t[k]).lower() for marker in calls)]
    need(not hits, "sec.producer_requires_review")
    return {"evidence_lines": marks, "shim_and_two_readers_same_record": True,
            "ram_cache_invalidated_by_shim": True, "cache_can_also_contain_defaults": True,
            "entry_assembly_reuses_x0": True, "sec_c_entry_has_no_parameter": True,
            "default_sec_hook": "return", "default_pei_explicit_hob": "firmware_volume",
            "direct_producer_marker_scan": list(scan), "entry_hob_producer": "not_identified_in_scope",
            "unresolved": ["earlier_loader", "different_or_patched_SEC", "other_libraries_or_constructors"],
            "comparison_success_path": [
                "BootShim stores incoming x0 in O1 record", "comparison SEC assembly and SecEntry",
                "PlatformInitialize", "optional display map lookup when MDEPKG_NDEBUG is not defined",
                "DXE heap lookup invokes GetMemoryMap", "HobConstructor and PrePeiSetHobList",
                "MemoryPeim reads map again", "conditional resource and allocation HOBs",
                "conditional memory type information HOB", "stack HOB", "CPU HOB", "PlatformPeim and FV HOB",
                "library constructors", "decompress FV", "load DXE core"],
            "fdt_driver": {"source": "O1 handoff", "publishes": "gFdtTableGuid",
                           "allocation": "EfiBootServicesData", "copies_fdt": True,
                           "requires_entry_arg_hob": False, "direct_guid_hob_write_found": False}}


def type_fields(text, name, fields):
    """Anchor member checks to their own simple typedef, not any earlier similarly named field."""
    body = code(text)
    pattern = r"typedef\s+struct\s*\{([^{}]*)\}\s*" + re.escape(name) + r"\s*;"
    matches = list(re.finditer(pattern, body))
    need(len(matches) == 1, "type.definition")
    match = matches[0]
    members = [re.sub(r"\s+", " ", row.strip()) for row in match[1].split(";") if row.strip()]
    need(members == list(fields), "type.members")
    return [body.count("\n", 0, match.start(1) + m.start()) + 1 for m in
            re.finditer(r"\b\w+\s+\w+(?:\[[0-9]+\])?\s*;", match[1])]


def declarations(t):
    ids = {key: guid(t[key], marker) for key, marker in (
        ("ram", "EFI_GUID mEntryArgHobGuid"), ("hobguid", "HOB_LIST_GUID"), ("fdtguid", "FDT_TABLE_GUID"))}
    need(len(set(ids.values())) == 3 and ids["ram"] == "daee82e6-8090-4e72-bfb9-78c13cd4e359", "hob.identities")
    need(integer(t["pihob"], "EFI_HOB_TYPE_GUID_EXTENSION") == 4, "hob.guid_extension")
    need("gFdtTableGuid" in t["fdtguid"] and "gEfiHobListGuid" in t["hobguid"]
         and "HobLib.c" in t["hobinf"] and "gEfiHobListGuid" in t["hobinf"], "hob.table")
    hob = code(t["hoblib"])
    marks = {
        "types": trace(t["types"], "unsigned __int64  UINT64;", "unsigned __int32  UINT32;",
                       "unsigned short    UINT16;", "unsigned char     UINT8;"),
        "base": trace(code(t["base"]), "UINT32    Data1;", "UINT16    Data2;", "UINT16    Data3;",
                      "UINT8     Data4[8];", "} GUID;"),
        "uefi": trace(t["uefi"], "typedef GUID EFI_GUID;"),
        "pihob": trace(code(t["pihob"]), "EFI_HOB_TYPE_GUID_EXTENSION"),
        "pihob.generic": type_fields(t["pihob"], "EFI_HOB_GENERIC_HEADER",
                                    ("UINT16 HobType", "UINT16 HobLength", "UINT32 Reserved")),
        "pihob.guid": type_fields(t["pihob"], "EFI_HOB_GUID_TYPE",
                                 ("EFI_HOB_GENERIC_HEADER Header", "EFI_GUID Name")),
        "base.guid": type_fields(t["base"], "GUID",
                                 ("UINT32 Data1", "UINT16 Data2", "UINT16 Data3", "UINT8 Data4[8]")),
        "hobmacros": trace(code(t["hobmacros"]), "#define GET_HOB_LENGTH(HobStart)",
                          "#define GET_GUID_HOB_DATA(HobStart)", "+ sizeof (EFI_HOB_GUID_TYPE)",
                          "#define GET_GUID_HOB_DATA_SIZE(HobStart)",
                          "GET_HOB_LENGTH (HobStart) - sizeof (EFI_HOB_GUID_TYPE)"),
        "hoblib.first": trace(hob, "GetFirstGuidHob (", "HobList = GetHobList ();",
                              "return GetNextGuidHob (Guid, HobList);"),
        "hoblib.list": trace(hob, "GetHobList (", "mHobList == NULL",
                             "EfiGetSystemConfigurationTable (&gEfiHobListGuid, &mHobList);"),
        "hoblib.next": trace(hob, "GetNextGuidHob (", "GetNextHob (EFI_HOB_TYPE_GUID_EXTENSION,",
                             "CompareGuid (Guid, &GuidHob.Guid->Name)", "break;", "GET_NEXT_HOB (GuidHob)"),
        "hoblib.dxe_builders": trace(hob, "BuildGuidHob (", "ASSERT (FALSE);", "return NULL;",
                                     "BuildGuidDataHob (", "ASSERT (FALSE);", "return NULL;"),
    }
    return {"evidence_lines": marks, "guid_strings": ids, "distinct_identifiers": True,
            "lookup": ["gEfiHobListGuid", "EFI_HOB_TYPE_GUID_EXTENSION", "mEntryArgHobGuid"],
            "guid_hob_struct_bytes_from_declarations": 24, "minimum_payload_declared_bytes": 8,
            "minimum_well_formed_extent": 32, "measured_runtime_abi": False,
            "comparison_dxe_guid_builders": "assert_and_return_null"}


def consumer(text):
    ram = code(text)
    need("gFdtTableGuid" not in ram and "GetSystemConfigurationTable" not in ram
         and ram.count("PublishInitrd (") == 2 and ram.count("GetFirstGuidHob (") == 1, "ram.direct_paths")
    marks = {
        "entry": trace(ram, "UniXNURamDiskDxeEntry (", "GetFirstGuidHob (&mEntryArgHobGuid);",
                       "if (Hob == NULL)", "return EFI_SUCCESS;",
                       "GET_GUID_HOB_DATA_SIZE (Hob) < sizeof (UINT64)", "return EFI_COMPROMISED_DATA;",
                       "ReadUnaligned64 ((CONST UINT64 *)GET_GUID_HOB_DATA (Hob))", "(Dtb == 0)",
                       "(Dtb & 3) != 0", "FdtCheckHeader (", "return EFI_SUCCESS;", "FdtTotalSize (",
                       "PublishInitrd ((VOID *)(UINTN)Dtb);", "return EFI_SUCCESS;"),
        "source": trace(ram, "VOID\nPublishInitrd (", "Mailbox[0] ==", "Mailbox[1] != 0",
                        "Mailbox[2] >= PACKED_HEADER_SIZE", "Mailbox[2] <= 256ULL * 1024 * 1024",
                        "Mailbox[1] <= MAX_UINT64 - Mailbox[2]",
                        '"UNXNFAT1"', "Start = Mailbox[1];", "} else {", 'FdtPathOffset (Fdt, "/chosen")',
                        '"linux,initrd-start"', '"linux,initrd-end"', "(StartLength == 4) || (StartLength == 8)",
                        "(EndLength == 4) || (EndLength == 8)", "Start = ReadCells (", "End   = ReadCells (",
                        "return;", "if (End <= Start)", "return;"),
        "read": trace(ram, "ReadCells (", "Cells == 2", "Fdt64ToCpu (ReadUnaligned64", "Fdt32ToCpu (ReadUnaligned32"),
        "publish": trace(ram, "mLogicalBytes = End - Start;", "mSourceBytes >= PACKED_HEADER_SIZE",
                         "ChunkSize != PACKED_CHUNK_SIZE", "LocateProtocol (&gEfiDecompressProtocolGuid",
                         "ReadPackedChunk (0);", "mLogicalBytes = Rounded;", "mMedia.ReadOnly         = TRUE;",
                         "InstallMultipleProtocolInterfaces (", "&gEfiDevicePathProtocolGuid", "&gEfiBlockIoProtocolGuid"),
    }
    return {"evidence_lines": marks, "entry_primary_input": "mEntryArgHobGuid",
            "missing_entry_hob": "EFI_SUCCESS_without_publish_call",
            "short_entry_data": "EFI_COMPROMISED_DATA",
            "null_misaligned_or_invalid_fdt": "EFI_SUCCESS_without_publish_call",
            "hob_fdt_pointer_alignment": 4, "mailbox_evaluated_only_after_hob_and_header": True,
            "source_precedence": ["accepted_packed_mailbox", "chosen_initrd_properties"],
            "chosen_lengths_independently_allowed": [4, 8], "read_only_block_size": integer(text, "RAM_BLOCK_SIZE"),
            "packed_needs_decompression_protocol": True, "entry_success_proves_block_publication": False,
            "rounded_length_is_not_reservation_evidence": True,
            "direct_fdt_table_fallback": False}


def audit(sources=False):
    result = {"status": "offline-self-check", "source_checked": False, "target_ready": False,
              "device_verified": False, "device_accessed": False, "upstream_code_executed": False,
              "same_firmware_identity": None, "same_fdt_proven": False, "entry_hob_observed": False,
              "block_protocol_published": None, "revisions": {v[0]: v[1] for v in REVISIONS.values()},
              "blocked": ["actual_base_revision_unknown", "final_module_selection_unknown",
                          "entry_hob_producer_unverified", "same_boot_evidence_missing"]}
    if not sources:
        need(trace(code("/* no event */\nfirst();\nsecond();"), "first();", "second();") == [2, 3], "offline")
        result["blocked"].append("sources_not_checked")
        return result
    t, records = read_inputs()
    result.update(status="source-comparison", source_checked=True, inputs=records,
                  platforms=platforms(t), early_flow=board_flow(t), hob=declarations(t), consumer=consumer(t["ram"]))
    return result


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--sources", action="store_true", help="Verify only the locked public text inputs")
    cli.add_argument("--require-target", action="store_true", help="This audit never grants device approval")
    args = cli.parse_args(argv)
    name = "sources" if args.sources else "offline"
    try:
        result = audit(args.sources)
    except (ValueError, OSError, TypeError, AttributeError, IndexError, KeyError, RuntimeError) as exc:
        reason = str(exc) if type(exc) is ValueError and re.fullmatch("[a-zA-Z0-9_.]+", str(exc)) else "invalid_input"
        result = {"status": "invalid", "source_checked": False, "target_ready": False, "blocked": [reason]}
    note = (f"# FDT 与入口参数 HOB 核对\n\n当前状态为 {result['status']}。实机底树、入口参数 HOB 和块设备发布仍待证实。"
            f"详见[证据说明](../../docs/entry-source.md)与[逐项记录]({name}.json)。\n")
    publish(OUT, name, result, note)
    print(name, result["status"], "target blocked", result["blocked"])
    return 2 if args.require_target or result["status"] == "invalid" else 0


if __name__ == "__main__":
    raise SystemExit(main())
