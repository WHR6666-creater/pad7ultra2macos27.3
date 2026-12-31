"""Component-level ABI checks for the first stop. Read-only, never transplant code."""
from __future__ import annotations

from pathlib import Path
from types import ModuleType
import json
import tomllib
from . import bundles, prelink, restore, sources
from .restore import require
from ..xnu_host import macho

PROVIDER = "com.apple.kec.corecrypto"
REGISTRATIONS = ("_register_and_init_prng", "_register_crypto_functions")


def registration_edges(original, exports, owners, fixups):
    """Only exact names of existing public XNU interfaces. Do not infer interior targets."""
    counts = {}
    for name in REGISTRATIONS:
        matches = [at for at, labels in original.items() if name in labels]
        require(len(matches) == 1 and name in exports and owners(matches[0]) == prelink.KERNEL,
                "ambiguous registration symbol")
        counts[name] = sum(1 for site, item in fixups.items()
                           if item[0] == matches[0] and owners(site) == PROVIDER)
        require(counts[name] == 1, "registration reference changed")
    return counts


def run():
    raw = restore.read_file(Path("/stock.kc"), restore.CACHE)
    blob = restore.read_file(Path("/extra/kernel.macho"), sources.EXTENDED_IMAGE)
    macho.audit_kernel(blob)
    cfg = tomllib.loads(sources.verified("/core", "core")[sources.PROFILE])
    require(cfg["ipsw"]["build"] == "26C62" and
            cfg["kernel"]["prelink"]["kernelcache_sha256"] == restore.CACHE[1], "wrong build")
    reader = ModuleType("pinned_kc_image")
    code = sources.verified("/prelink", "prelink")["kc_image.py"]
    exec(compile(code, "pinned_kc_image.py", "exec"), vars(reader))
    cache = reader.Image(raw)
    require(prelink.KERNEL in cache.entries and
            sum(cmd[0] == 0x80000035 for cmd in cache.commands) == len(cache.entries), "ambiguous fileset")
    original = reader.Image(raw, cache.entries[prelink.KERNEL][1])
    native = reader.Image(blob)
    meta = prelink.metadata_rows(cache)
    graph = prelink.inventory(meta)
    rows = {row["CFBundleIdentifier"]: row for row in meta}
    roots, _, full, selected = prelink.sets(graph, cfg["kernel"]["prelink"]["roots"])
    group = prelink.dependencies(graph, {PROVIDER})
    binaries = set(cache.entries) - {prelink.KERNEL}
    require(PROVIDER in roots & binaries and group <= selected <= full, "provider outside reference")
    limits = bundles.declarations(rows, graph, group)[0]
    owner = prelink.regions(reader.Image, raw, cache.entries)
    fixes = cache.fixups()
    edges = registration_edges(original.symbols(), prelink.native_symbols(native)[1], owner, fixes)
    refs = prelink.classify(original, native, owner, fixes)
    counts = prelink.summarize(refs, group, binaries)
    prelink.verify_totals(counts)
    return dict(build="26C62", provider=PROVIDER, cache_sha256=restore.CACHE[1],
                kernel_sha256=sources.EXTENDED_IMAGE[1], group=counts, declaration_ranges=limits,
                exact_registration_edges=edges, comparison="name-kind-visibility-only",
                provider_loaded=False, runtime_registration_seen=False, component_executed=False,
                full_abi_confirmed=False, prelinked=False, bootable=False, device_verified=False)


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
