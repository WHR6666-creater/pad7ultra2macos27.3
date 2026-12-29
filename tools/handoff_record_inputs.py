"""Offline d205 record envelope, strict provenance links and local source checks."""
from pathlib import Path
import json
import re
import stat

if __package__:
    from . import mu_dynamic as mu
    from . import os_records as records
    from . import xnu_account as xa
else:
    import mu_dynamic as mu
    import os_records as records
    import xnu_account as xa

m, need = mu.m, mu.m.need
BASE = ("snapshot.json", "live.dtb", "efi.bin", "odynram1.bin", "trace.json")
FULL = BASE + ("xnu.json", "free.json")
VERSION = "jinghu-ody-v1"
HEADER = "Silicon/Xring/O1Pkg/Include/O1DynamicRam.h"
DXE = "Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c"
MAP = "Platforms/Xiaomi/jinghuPkg/Library/MemoryMapLib/MemoryMapLib.c"
MATERIAL = {
    DXE: "6d7c010b370afff8f052531258f87995a5306440ae667a496bb804289e8aac2c",
    HEADER: "46ec3d2471bb413e69e8efb176585ae523a9cb552d597b4b6dc1009f1c75f319",
    MAP: "c382bdbd1e1c9bf5d31b3b316b430c32346ed2ec85e9755ea8fdc38d785df3aa",
}
TARGET = dict(board="O80", device="jinghu", build="26C62", os="macOS 27.3",
              installed_bytes=12*mu.G, storage_gb=512, mu_revision=mu.MU)


def sources():
    """Verify hashes, source geometry and the old ceiling, without a compiler."""
    if __package__:
        from . import mu_dynamic_native as native
        from . import source_memory as source
    else:
        import mu_dynamic_native as native
        import source_memory as source
    pinned = native.locked(source.MU, mu.MU, MATERIAL)
    current = source.re_extract(json.loads((mu.ROOT/"repo-lock.json").read_text("utf8")))
    baseline = records.parse_json(records.read_bytes(mu.ROOT/"reports/memory/source-delta.json"))
    banks, _, table = source.parse_mu(pinned[MAP])
    def without_lines(rows):
        return [{k: v for k, v in row.items() if k != "line"} for row in rows]
    for key in ("nodes", "evidence", "descriptor_table", "static_after_fixed_and_heap",
                "banks_from_comments"):
        xa.same(current[key], baseline[key], "E_SOURCE_BASELINE")
    xa.same(banks, baseline["banks_from_comments"], "E_MU_BANKS")
    xa.same(without_lines(table), without_lines(baseline["descriptor_table"]), "E_MU_DESCRIPTORS")
    policy = mu.policy()
    constants = dict(re.findall(r"#define\s+(O1_\w+)\s+(0x[\da-fA-F]+)ULL", pinned[HEADER]))
    need(int(constants["O1_MAIN_RAM_START_ADDR"], 16) == policy["main"] and
         int(constants["O1_BANK1_BASE_ADDR"], 16) == policy["banks"][1][0] and
         int(constants["O1_BANK1_TAIL_GUARD_BYTES"], 16) == mu.GUARD, "E_MU_CONSTANTS")
    return dict(source_lock_verified=True, mu_revision=mu.MU, old_ceiling_revision=mu.OLD,
                material=MATERIAL, static_ceiling_digest=mu.STATIC_ID, compiled=False)


def sha(value):
    need(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) and
         len(set(value)) > 1, "E_SHA256")
    return value


def _local_root(directory):
    """Only ordinary local directories. Check parents before opening a file."""
    root = Path(directory).absolute()
    need(not str(root).startswith(("\\\\", "//")) and ".." not in root.parts, "E_INPUT_PATH")
    for entry in [*reversed(root.parents), root]:
        if entry.name:
            need(":" not in entry.name and not re.fullmatch(
                r"(?i)(?:aux|nul|prn|con|com[0-9]|lpt[0-9])(?:\..*)?", entry.name), "E_INPUT_PATH")
        info = entry.lstat()
        need(stat.S_ISDIR(info.st_mode) and not
             getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT, "E_DIRECTORY")
    return root


def files(directory, expected, handoff_only):
    sha(expected)
    try:
        root = _local_root(directory)
    except OSError as exc:
        raise ValueError("E_INPUT_DIRECTORY") from exc
    def read(name):
        path = root/name
        try:
            info = path.lstat()
        except FileNotFoundError as exc:
            raise ValueError("E_MISSING_"+name.replace(".", "_").upper()) from exc
        need(stat.S_ISREG(info.st_mode) and not
             getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT, "E_FILE")
        return records.read_bytes(path)
    manifest = read("record.json")
    need(records.digest(manifest) == sha(expected), "E_MANIFEST_DIGEST")
    # Neither paths nor executable names are ever taken from untrusted records.
    return manifest, {name: read(name) for name in (BASE if handoff_only else FULL)}


def manifest(raw, blobs, expected, kind, handoff_only):
    need(type(raw) is bytes and 0 < len(raw) <= 65536 and
         records.digest(raw) == sha(expected), "E_MANIFEST_DIGEST")
    record = records.parse_json(raw)
    xa.fields(record, ("schema", "identity", "files"), "E_MANIFEST_FIELDS")
    need(record["schema"] == VERSION, "E_MANIFEST_VERSION")
    ident = record["identity"]
    xa.fields(ident, (*TARGET, "kind", "capture_id", "boot_id", "firmware", "mu_image_sha256",
                      "page_size"), "E_ID_FIELDS")
    xa.same({k: ident[k] for k in TARGET}, TARGET, "E_TARGET")
    need(ident["kind"] == kind and kind in ("synthetic", "capture"), "E_KIND")
    need(xa.number(ident["page_size"], "E_PAGE") in m.PAGES, "E_PAGE")
    for field in ("capture_id", "boot_id"):
        label = ident[field]
        need(type(label) is str and re.fullmatch(r"[0-9a-f]{32}", label) and len(set(label)) > 1,
             "E_ROUND_ID")
    need(ident["capture_id"] != ident["boot_id"], "E_ROUND_REUSE")
    fw = m.identity(ident["firmware"])
    need(fw == ident["firmware"] and re.fullmatch(r"[a-zA-Z0-9_.+-]{1,96}", fw) and
         (fw.casefold().startswith("synthetic-") == (kind == "synthetic")), "E_FIRMWARE")
    sha(ident["mu_image_sha256"])
    names = BASE if handoff_only else FULL
    xa.fields(blobs, names, "E_REQUIRED_FILES")
    xa.fields(record["files"], names, "E_MANIFEST_FILES")
    for name, blob in blobs.items():
        need(type(blob) is bytes and 0 < len(blob) <= records.MAX_BYTES and
             records.digest(blob) == sha(record["files"][name]), "E_FILE_DIGEST")
    return ident, record["files"]


def chain(identity, hashes):
    return mu.record_digest(dict(schema=VERSION, identity=identity, files={k: hashes[k] for k in BASE}))


def provenance(identity, hashes, trace, meta, handoff_only):
    xa.fields(trace, ("identity", "source", "snapshot_sha256", "wire_sha256",
                      "prepi", "dxe", "final_efi"), "E_TRACE_FIELDS")
    xa.same(trace["identity"], identity, "E_TRACE_ID")
    need(trace["source"] == "mu-execution-log" and trace["wire_sha256"] == hashes["odynram1.bin"]
         and trace["snapshot_sha256"] == hashes["snapshot.json"], "E_TRACE_FILES")
    pre, dxe, efi = trace["prepi"], trace["dxe"], trace["final_efi"]
    xa.fields(pre, ("monotonic_ns", "mu_image_sha256", "dtb_sha256", "cache_hit", "default_used",
                    "parse_ok", "mode", "bank1_end", "total_bytes", "bank1_raw"), "E_PREPI_FIELDS")
    need(pre["cache_hit"] is False and pre["default_used"] is False and pre["parse_ok"] is True
         and pre["mode"] == "fresh-fdt", "E_NO_FRESH_PARSE")
    need(pre["mu_image_sha256"] == identity["mu_image_sha256"] and
         pre["dtb_sha256"] == hashes["live.dtb"], "E_PREPI_BINDING")
    xa.fields(dxe, ("monotonic_ns", "dtb_sha256", "copy_start", "installed"), "E_DXE_FIELDS")
    need(dxe["installed"] is True and dxe["dtb_sha256"] == hashes["live.dtb"] and
         xa.number(dxe["copy_start"], "E_DXE_ADDRESS") == meta["dtb"]["start"], "E_DXE_BINDING")
    xa.fields(efi, ("monotonic_ns", "map_key", "efi_sha256", "exit_boot_services"), "E_EFI_FIELDS")
    need(efi["efi_sha256"] == hashes["efi.bin"] and
         xa.number(efi["map_key"], "E_MAP_KEY") == meta["efi"]["map_key"] and
         (efi["exit_boot_services"] == "success" or
          handoff_only and efi["exit_boot_services"] == "not-recorded"), "E_EFI_BINDING")
    times = [xa.number(step["monotonic_ns"], "E_STAGE_CLOCK", positive=True)
             for step in (pre, dxe, efi)]
    need(times[0] < times[1] < times[2], "E_STAGE_ORDER")
    return tuple(xa.number(pre[key], "E_PREPI_VALUE", positive=True)
                 for key in ("bank1_end", "total_bytes", "bank1_raw")), times[-1]
