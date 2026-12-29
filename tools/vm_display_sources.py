"""Source provenance and semantics of the selected HOST_VM_INFO64 and accounting texts."""
from __future__ import annotations

import hashlib
import re

from tools import kernel_series as ks
from tools.os_records import digest, parse_json, read_bytes, encode
from tools.vm_display_model import COUNTS, FIELDS, GROUPS, NATURAL, need

XNU = {
    "host": ("osfmk/kern/host.c", "e3c3b51ca1810af00565eb1d759750a8cb861735e70752708938852e07d4b4fd"),
    "info": ("osfmk/mach/host_info.h", "cd4868e7151b298ae314225d4d53d2e9e01849902e3c098f12947252a7d9fa26"),
    "stat": ("osfmk/mach/vm_statistics.h", "47bc5404b7d21b27a6a6b30c8f94c9c21bf217bcc8d167f27f3a3f8c85be384f"),
    "types": ("osfmk/mach/arm/vm_types.h", "b2deb6cfadc2972a42f698b1822393d240f96c1f91426f4f087e0cffc367225d"),
    "resident": ("osfmk/vm/vm_resident.c", "5817d68cf69ce32a8deb2a4bb5eb365e4a4cab57f5ba28e09653c63af5c337b2"),
    "page": ("osfmk/vm/vm_page.h", "619b00b1834dd87e9fdd9c0658cc35b8a273933b8ce3ba006ad5b867c3cfc902"),
}
SLOTS = {
    75: "arm64-memorystatus-idle-warn",
    123: "xnuconfig-macos-memorystatus-policy",
    143: "memwired-booter-size-accounting",
    159: "host-vm-stats-count-ratelimit",
    160: "xnuconfig-macos-pageout-balance",
    162: "switch-memorystatus-clean-warn",
}
ORDER_SHA = "fb180cec44d833875c19d16a0fafa91ee55bf9e84b9aaef12c7464a3f382a28c"


def sources():
    # Only vm_page.h is in the original P1 manifest. Other inputs are locked separately.
    original = parse_json(b'{"rows":' + read_bytes(ks.ROOT / "reports/p1-lock.json") + b"}")["rows"]
    rows = [r for r in original if (r["slug"], r["resolved_sha"]) == ks.XNU]
    need(len(rows) == 1 and rows[0]["local_modifications"] is False, "xnu.revision")
    texts, inventory = {}, {}
    for key, (name, expected) in XNU.items():
        file = ks.ROOT / "refs" / ks.XNU[0] / ks.XNU[1] / name
        need(file.resolve() == file.absolute(), "xnu.path")
        data = read_bytes(file)
        blob = hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()
        if key == "page":
            need(rows[0]["files"][name] == expected and rows[0]["git_blob_ids"][name] == blob, "xnu.p1")
        else:
            need(ks.rehearsal("xnu", name).encode("utf8") == data, "xnu.lock")
        need(digest(data) == expected, "xnu.text")
        texts[key] = data.decode("utf8")
        inventory[key] = {"name": name, "sha256": expected, "git_blob": blob}
    return texts, inventory


def selected():
    ks.read_board()
    snaps = ks.dry.verify_inputs()
    layers = [("arch", "candidate", ks.ARCH_DIR + "/patches/xnu",
               ks.rehearsal("candidate", ks.ARCH_DIR + "/patches/xnu/series")),
              ("soc", "device", "patches/xnu", read_bytes(ks.BOARD / "patches/xnu/series").decode("utf8")),
              ("os", "candidate", ks.OS_DIR + "/patches/xnu",
               snaps["candidate"].source(ks.OS_DIR + "/patches/xnu/series"))]
    plan = ks.ordered(layers, {k: v.index for k, v in snaps.items()})
    need(len(plan) == 172 and digest(encode(plan).encode("utf8")) == ORDER_SHA, "candidate.sequence")
    profile = snaps["candidate"].doc(ks.OS_DIR + "/profile.toml")
    need(profile["ipsw"]["build"] == "26C62" and profile["os"]["xnu_revision"] == ks.XNU[1]
         and profile["os"]["target"] == "macosx", "candidate.profile")
    patches, entries = {}, []
    for seq, label in SLOTS.items():
        layer, owner, key, oid = plan[seq-1]
        need(owner == "candidate" and key == (ks.CORE if seq == 75 else ks.OS_PATCH) + label + ".patch",
             "candidate.path")
        text = ks.rehearsal(owner, key)
        need(snaps[owner].source(key) == text, "candidate.lock")
        patches[seq] = text
        entries.append({"slot": seq, "layer": layer, "path": key, "git_blob": oid,
                        "sha256": digest(text.encode("utf8"))})
    return patches, entries


def lines(text, *markers):
    result, offset = [], 0
    for marker in markers:
        start = text.find(marker, offset)
        need(start != -1, "source.statement")
        result.append(text.count("\n", 0, start) + 1)
        offset = start + len(marker)
    return result


def layout(stat, info, types):
    """Compute flavor boundaries from declarations, never map a binary or issue a Mach request."""
    need(re.search(r"typedef\s+__darwin_natural_t\s+natural_t;", types)
         and re.search(r"typedef\s+int\s+integer_t;", types), "layout.types")
    text = re.sub(r"/\*.*?\*/", "", stat, flags=re.S)
    group = re.search(r"struct vm_statistics64\s*\{([^{}]*)\}\s*__attribute__\(\(aligned\(8\)\)\);", text)
    need(group, "layout.structure")
    declarations = [entry.split() for entry in group[1].split(";") if entry.strip()]
    need(len(declarations) == len(FIELDS), "layout.fields")
    offset, start = 0, {}
    for declaration, field in zip(declarations, FIELDS):
        expected = "natural_t" if field in NATURAL else "uint64_t"
        need(declaration == [expected, field], "layout.order")
        width = 4 if field in NATURAL else 8
        offset = (offset + width - 1) // width * width
        start[field] = offset
        offset += width
    offset = (offset + 7) // 8 * 8
    flat = re.sub(r"\s+", " ", info.replace("\\\n", " "))
    need("sizeof(vm_statistics64_data_t)/sizeof(integer_t)" in flat
         and "#define HOST_VM_INFO64_REV3_COUNT HOST_VM_INFO64_COUNT" in flat, "layout.whole")
    cuts = []
    for rev in range(3):
        name = GROUPS[rev + 1][0]
        declaration = flat.split(f"#define HOST_VM_INFO64_REV{rev}_COUNT ", 1)
        need(len(declaration) == 2 and f"offsetof(vm_statistics64_data_t, {name}) / sizeof(integer_t)"
             in declaration[1].split("#define", 1)[0], "layout.boundary")
        cuts.append(start[name])
    cuts.append(offset)
    need(tuple(cuts) == tuple(4 * count for count in COUNTS), "layout.words")
    return {"assumed_integer_t_bytes": 4, "assumed_natural_t_bytes": 4, "struct_alignment": 8,
            "compiled_abi_measured": False, "count_unit": "integer_t words",
            "coverage": [{"revision": i, "words": n, "bytes": cuts[i], "new_fields": list(GROUPS[i]),
                          "field_count": sum(len(g) for g in GROUPS[:i+1])} for i, n in enumerate(COUNTS)]}


def host_contract(texts):
    host, resident, page = (texts[k] for k in ("host", "resident", "page"))
    markers = {
        "host.cache_limits": lines(host, "#define HOST_STATISTICS_TIME_WINDOW 1 ",
                                   "#define HOST_STATISTICS_MAX_REQUESTS 10 ",
                                   "#define HOST_STATISTICS_MIN_REQUESTS 2 "),
        "host.cache_output": lines(host, "get_cached_info(int index", "*count = g_host_stats_cache[index].count;",
                                   "g_host_stats_cache[index].count * sizeof(integer_t)"),
        "host.revision_selection": lines(host, "get_host_info_data_index(bool", "case HOST_VM_INFO64:",
                                         "*count < HOST_VM_INFO64_REV0_COUNT", "*count >= HOST_VM_INFO64_REV3_COUNT",
                                         "*count >= HOST_VM_INFO64_REV2_COUNT", "*count >= HOST_VM_INFO64_REV1_COUNT"),
        "host.cache_branch": lines(host, "rate_limit_host_statistics(bool", ".current_requests++ >=",
                                   "get_cached_info(index, info, count);", ".current_requests = 1;",
                                   ".max_requests = (mach_absolute_time() %", ".last_access = mach_continuous_time();"),
        "host.user": lines(host, "host_statistics64_from_user(", "rate_limit_host_statistics(TRUE,",
                           "return ret;", "ret = host_statistics64(", "cache_host_statistics(index, info);"),
        "host.counts": lines(host, "vm_stats(void *info", "*count > HOST_VM_INFO64_COUNT",
                             "*count < HOST_VM_INFO64_REV0_COUNT", "stat->free_count = vm_page_free_count + speculative_count;",
                             "stat->active_count += lq->vpl_count;", "stat->inactive_count = vm_page_inactive_count;",
                             "stat->wire_count = vm_page_wire_count + throttled_count + vm_lopage_free_count;",
                             "stat->wire_count -= mteinfo_tag_storage_active_zero_locked();",
                             "stat->purgeable_count =", "stat->speculative_count = speculative_count;"),
        "host.revision_return": lines(host, "vm_stats(void *info", "original_count = *count;", "*count = HOST_VM_INFO64_REV0_COUNT;",
                               "stat->throttled_count = throttled_count;", "stat->compressor_page_count = VM_PAGE_COMPRESSOR_COUNT;",
                               "stat->external_page_count = (vm_page_pageable_external_count + local_q_external_count);",
                               "stat->internal_page_count = (vm_page_pageable_internal_count + local_q_internal_count);",
                               "stat->total_uncompressed_pages_in_compressor = c_segment_pages_compressed;",
                               "*count = HOST_VM_INFO64_REV1_COUNT;", "stat->swapped_count = os_atomic_load(",
                               "*count = HOST_VM_INFO64_REV2_COUNT;", "*count = HOST_VM_INFO64_REV3_COUNT;"),
        "resident.volatile": lines(resident, "if (object->purgable == VM_PURGABLE_VOLATILE)",
                                   "counter_inc(&vm_page_purgeable_wired_count);", "counter_inc(&vm_page_purgeable_count);"),
        "resident.speculative": lines(resident, "vm_page_speculate(\n", "m->vmp_q_state = VM_PAGE_ON_SPECULATIVE_Q;",
                                     "vm_page_speculative_count++;", "vm_page_pageable_external_count++;"),
        "resident.queues": lines(resident, "vm_page_enqueue_inactive(vm_page_t mem", "vm_page_pageable_internal_count++;",
                                 "vm_page_pageable_external_count++;", "vm_page_inactive_count++;",
                                 "vm_page_enqueue_active(vm_page_t mem", "vm_page_active_count++;",
                                 "vm_page_pageable_internal_count++;", "vm_page_pageable_external_count++;"),
        "resident.diagnostic": lines(resident, "booter_size = ml_get_booter_memory_size();",
                                     "wired_size += booter_size;", "SET_COUNT(VM_KERN_COUNT_MANAGED, ptoa_64(vm_page_pages)",
                                     "SET_COUNT(VM_KERN_COUNT_WIRED, wired_size",
                                     "SET_COUNT(VM_KERN_COUNT_BOOT_STOLEN, booter_size"),
        "page.compressor": lines(page, "#define VM_PAGE_COMPRESSOR_COUNT os_atomic_load(&compressor_object->resident_page_count,"),
        "page.pressure": lines(page, "#define AVAILABLE_NON_COMPRESSED_MEMORY", "#define AVAILABLE_MEMORY",
                               "#if CONFIG_JETSAM", "#define VM_CHECK_MEMORYSTATUS",
                               "vm_page_pageable_external_count +", "VM_PAGE_SECLUDED_COUNT_OVER_TARGET() +",
                               "VM_DYNAMIC_PAGING_ENABLED() ?", "memorystatus_update_available_page_count(AVAILABLE_NON_COMPRESSED_MEMORY)"),
    }
    need("speculative pages are already accounted for" in texts["stat"]
         and "The size of the @c info buffer in words" in texts["stat"], "host.field_units")
    return {"lines": markers, "cache_possible": True, "conditional_window_seconds": 1,
            "conditional_request_limit_range": [2, 10], "cache_index_depends_on_revision": True,
            "freshness_field_in_vm_statistics64": False, "window_proves_sample_age": False,
            "queue_and_backing_counts_overlap": True, "free_includes_speculative": True,
            "speculative_enqueue_also_increments_pageable_external": True,
            "macos_wire_includes_throttled_and_lowpage_before_optional_adjustment": True,
            "compression_event_counter_is_not_resident": True,
            "pressure_available_formula_depends_on_config": True, "exact_user_available_formula_confirmed": False}


def patch_contract(t, p):
    control = p[159]
    # Compare only unmodified preimage rows to the original host.c fragment. No patch application.
    sections = control.split("@@ -829,13 +829,17 @@ vm_stats(void *info, unsigned int *count)\n")
    need(len(sections) == 2, "patch.counter_position")
    fragment = sections[1].splitlines()
    prior = [line[1:] for line in fragment if line.startswith((" ", "-"))]
    need(len(prior) == 13 and t["host"].splitlines()[828:841] == prior, "patch.counter_context")
    added = [row[1:].strip() for row in fragment if row.startswith("+")]
    removed = [row[1:].strip() for row in fragment if row.startswith("-")]
    need(added[3:-1] == removed and len(removed) == 7 and removed[0].startswith("vm_log_error(")
         and added[0] == "static uint32_t vm_stats_bad_count_logs = 0;"
         and "os_atomic_load(&vm_stats_bad_count_logs, relaxed) < 5" in added[1]
         and "os_atomic_inc_orig(&vm_stats_bad_count_logs, relaxed) < 5" in added[2]
         and added[-1] == "}", "patch.counter_scope")
    marks = {
        "75": lines(p[75], "P_MEMSTAT_INACTIVE_WARNED", "MEMSTAT_IDLE_DEMOTION_WARN_MAX 32",
                    "get_task_phys_footprint(t);", "footprint >= limit", "memorystatus_warn_process_ref(warns.procs[i]"),
        "123": lines(p[123], "+#if XNU_TARGET_OS_OSX", "msh_compressor_is_thrashing = false;",
                     "+#if XNU_TARGET_OS_OSX", "(void) highwater_remaining;", "return MEMORYSTATUS_KILL_HIWATER;"),
        "143": lines(p[143], "#if CONFIG_SPTM", "#else", "BootArgs->memSizeActual != 0 && size < BootArgs->memSize",
                     "return 0;", "size -= BootArgs->memSize;"),
        "159": lines(control, "if (*count > HOST_VM_INFO64_COUNT)", "static uint32_t vm_stats_bad_count_logs",
                     "os_atomic_inc_orig", "DTRACE_VM2(vm_stats_bad_count"),
        "160": lines(p[160], "+#if CONFIG_JETSAM && !XNU_TARGET_OS_OSX", "want_anonymous:",
                     "+#if CONFIG_JETSAM && !XNU_TARGET_OS_OSX", "vm_page_filecache_min_divisor"),
        "162": lines(p[162], "was_dirty && !now_dirty", "get_task_phys_footprint(t);", "switch_memstat_inactive_warn(",
                     "+#if VM_PRESSURE_EVENTS", "memorystatus_warn_process(p,", "SWITCH_MEMSTAT_WARNING_LEVEL 80"),
    }
    return {"lines": marks, "count_warning_only_in_159": True, "log_occurrence_cap": 5,
            "changes_cache_or_vm_values_in_159": False, "original_host_context_checked": True,
            "booter_accounting_guard_in_143": "non-SPTM, nonzero actual size and smaller than span",
            "booter_machine_implementation_context_checked": False, "other_policy_hunks_applied": False,
            "runtime_policy_selected": None, "new_ram_from_counter_changes_bytes": 0}


def audit_sources():
    texts, inventory = sources()
    fragments, order = selected()
    return {"profile": ks.FINAL, "candidate": ks.osdelta.PINS["candidate"][1], "xnu": ks.XNU[1],
            "ordered_list_sha256": ORDER_SHA, "inputs": inventory, "candidate_entries": order,
            "abi": layout(texts["stat"], texts["info"], texts["types"]),
            "host": host_contract(texts), "patches": patch_contract(texts, fragments)}
