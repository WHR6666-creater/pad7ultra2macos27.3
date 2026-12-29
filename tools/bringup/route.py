"""Review the exact O80 firmware -> application -> loader interface chain as source.

Never build a firmware volume, perform a reset or call any firmware service.
"""
from __future__ import annotations

import re
from . import sources
from .restore import require

BOARD = "Platforms/Xiaomi/jinghuPkg/"
SOC = "Silicon/Xring/O1Pkg/"
APP = "package/UniXNUPkg/"
DEVICE = "UniXNUPkg/Application/UniXNU/UniXNU.inf"
LOADER = "DarwinBootPkg/Driver/DarwinBoot.inf"
FIRMWARE_DEFAULT = "gO1PkgTokenSpaceGuid.PcdO1MenuShowMacOs"
PRIOR = "d2056215c99dee6fc2facd9a0a2dd2490889603b"

MENU = "Silicon/Xring/O1Pkg/Library/O1MultiBootMenuLib/O1MultiBootMenuLib.c"
NEW_MENU = "f78cd0e96519a599ee89d1ab2446c45d2c2d318d"
NEW_MENU_SHA = "eecef4de19251388025d2fe164edd8ffe23507e65d42a7f7037dd92daea156cf"


def once(regex, text):
    hits = re.findall(regex, text, re.M)
    require(len(hits) == 1, "missing or nonunique declaration")
    return hits[0]


def guid(line):
    values = re.findall(r"0x([0-9a-fA-F]+)", line)
    require(list(map(len, values)) == [8, 4, 4]+[2]*8, "GUID field sizes")
    return "-".join([*values[:3], "".join(values[3:5]), "".join(values[5:])]).lower()


def ordered(text, tokens):
    pos = 0
    for key in tokens:
        where = text.find(key, pos)
        require(where >= 0, "missing source step " + key)
        pos = where + len(key)


def enabled(text, active):
    """Read only these flat ENABLE_MACOS conditionals. Ignore unrelated files."""
    selected = []
    pattern = r"^!if \$\(ENABLE_MACOS\) == 1\s*$([\s\S]*?)^!endif\s*$"
    blocks = re.findall(pattern, text, re.M)
    require(len(blocks) == text.count("!if $(ENABLE_MACOS)") > 0, "unexpected enable block")
    for block in blocks:
        require("!if" not in block and block.count("!else") <= 1, "nested condition")
        before, _, after = block.partition("!else")
        selected.extend(line.strip() for line in (before if active else after).splitlines() if line.strip())
    return selected


def check(mu, core, darwin):
    dsc = mu[BOARD+"jinghu.dsc"]
    fdf = mu[BOARD+"jinghu.fdf"]
    extra = mu[BOARD+"Include/Extra.inc"]
    dec = mu[SOC+"O1Pkg.dec"]
    menu = mu[SOC+"Library/O1MultiBootMenuLib/O1MultiBootMenuLib.c"]
    ebs = mu[SOC+"Drivers/O1AcpiDxe/O1AcpiDxe.c"]
    ufs = mu[SOC+"Drivers/O1UfsDxe/O1UfsDxe.c"]
    require(once(r"^\s*DEFINE ENABLE_MACOS\s*=\s*([01])\s*$", dsc) == "0", "firmware default")
    require(enabled(dsc, False) == [FIRMWARE_DEFAULT+"|FALSE"] and not enabled(extra, False),
            "conditional default")
    require(enabled(dsc, True) == [FIRMWARE_DEFAULT+"|TRUE",
            "UniXNULib|UniXNUPkg/Library/UniXNULib/UniXNULib.inf", LOADER, DEVICE] and
            enabled(extra, True) == ["INF "+x for x in (LOADER, DEVICE)] and
            "!include Include/Extra.inc" in fdf, "module placement")
    for module in (LOADER, DEVICE):
        require(extra.count(module) == dsc.count(module) == 1, "ambiguous inclusion")
    expected = guid(once(r"^\s*gUniXNUAppFileGuid\s*=\s*(\{.*\})", dec))
    actual = once(r"^\s*FILE_GUID\s*=\s*([a-fA-F0-9-]+)", core["package/"+DEVICE])
    require(expected == actual.lower(), "application GUID mismatch")
    hdr = core[APP+"Include/Protocol/UniXNULoader.h"]
    expected = guid(once(r"^\s*gUniXNULoaderProtocolGuid\s*=\s*(\{.*\})", core[APP+"UniXNUPkg.dec"]))
    require(guid(hdr.split("UNIXNU_LOADER_PROTOCOL_GUID", 1)[1].split("}", 1)[0]) == expected,
            "loader GUID mismatch")
    require(int(once(r"^#define UNIXNU_LOADER_REVISION\s+(0x\w+)", hdr), 16) == 2 << 16, "loader revision")
    ordered(menu, ["if (Cfg->ShowMacOs)", "O1_ACT_MACOS;", "Cfg->ShowMacOs  = FixedPcdGetBool",
                   "LaunchFvApplication (", "Fv2->ReadSection", "gBS->LoadImage", "gBS->StartImage",
                   "if (Act == O1_ACT_MACOS)", "= O1_SKIP_WIN_MACOS_MAG;", "EfiBootManagerConnectAll ();",
                   "LaunchFvApplication (&gUniXNUAppFileGuid)", "O1_SKIP_WIN_EBS_ADDR = 0ULL;"])
    flag = once(r"^#define O1_SKIP_WIN_MACOS_MAG\s+(0x[0-9A-Fa-f]+ULL)", menu)
    require(ebs.count(flag) == 2 and ufs.count(flag) == 1, "route discriminator")
    ordered(ebs, ["O1ExitBootServicesHook (", flag, "mO1OrigExitBootServices (ImageHandle, MapKey)",
                  "if (!EFI_ERROR (EbsStatus))", "O1UsbTeardownForAndroid ();", "return EbsStatus;"])
    ordered(ufs, ["ExitBootServices (IN EFI_EVENT", "mBusy || mOutstanding || mTaskOutstanding",
                  "ReleaseLists ();", "!= "+flag, "WindowsControllerHandoff ();", "mExited = TRUE;"])
    require("UniXNURun (ImageHandle, Host)" in core[APP+"Application/UniXNU/UniXNU.c"], "app entry")
    ordered(core[APP+"Library/UniXNULib/Main.c"],
            ["UniXNUConnectAll ();", "UniXNUConfigLoad", "UniXNUBootEntry"])
    ordered(core[APP+"Library/UniXNULib/Boot.c"],
            ["RunXnu (", "LocateProtocol (&gUniXNULoaderProtocolGuid", "Loader->Revision",
             "Request.Volume", "Request.KernelPath", "Loader->Boot (Loader, &Request)"])
    driver = darwin["DarwinBootPkg/Driver/DarwinBoot.c"]
    require("mLoader = { UNIXNU_LOADER_REVISION, Boot }" in driver and
            "InstallMultipleProtocolInterfaces (&ImageHandle, &gUniXNULoaderProtocolGuid" in driver,
            "missing protocol producer")
    ordered(driver, ["Attempt < 3;", "GetMemoryMap (&MapSize, Map, &Key, &Stride, &Version)",
                     "DescribeWindow (Map,", "ExitBootServices (mImage, Key)", "DarwinEnter (ArgsAddress",
                     "Status != EFI_INVALID_PARAMETER"])
    refs = sources.pins()
    return dict(references={name: value["commit"] for name, value in refs.items()},
                default_macos_enabled=False, optional_volume_includes_both=True,
                app_identifier_match=True, protocol_identifier_match=True, protocol_revision=2,
                ufs_release_before_route=True, usb_teardown_on_success=True,
                attempts=3, scope="pinned-source-order", firmware_executed=False,
                payload_volume_verified=False, ramdisk_published=False,
                device_verified=False, bootable=False)


def compare_previous(new, older):
    keys = [BOARD+"Library/MemoryMapLib/MemoryMapLib.c", BOARD+"jinghu.fdf", SOC+"Include/O1DynamicRam.h"]
    pins = sources.pins()["mu"]["files"]
    for key in keys:
        require(sources.load(older/key, pins[key]) == new[key], "map or firmware layout changed")
    return dict(earlier=PRIOR, identical=keys)


if __name__ == "__main__":
    import json
    from pathlib import Path
    new = sources.verified("/mu80", "mu")
    answer = check(new, sources.verified("/core", "core"), sources.verified("/src/darwin", "darwin"))
    newer = dict(new)
    newer[MENU] = sources.load(Path("/menu.c"), NEW_MENU_SHA)
    rerun = check(newer, sources.verified("/core", "core"), sources.verified("/src/darwin", "darwin"))
    require(rerun == answer, "updated firmware path differs")
    answer["subsequent_menu"] = dict(commit=NEW_MENU, sha256=NEW_MENU_SHA, same_contract_checks=True)
    answer["prior_map"] = compare_previous(new, Path("/prior"))
    print(json.dumps(answer, sort_keys=True, indent=2))
