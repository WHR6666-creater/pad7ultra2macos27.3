"""Check internal links, test results, provenance and export boundaries without staging files."""

from pathlib import Path
import hashlib, json, re, tomllib, subprocess, sys

if __package__:
    from . import audit_rehearsal as rehearsal
    from .xnu_host import compare, evidence
else:
    import audit_rehearsal as rehearsal
    from xnu_host import compare, evidence
ROOT = Path(__file__).resolve().parents[1]


def read(p):
    return json.loads((ROOT / p).read_text("utf8"))


def check(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    (ROOT / "reports/delivery.json").write_text(
        json.dumps(dict(status="incomplete", device_verified=False)) + "\n", "utf8"
    )
    files = (
        subprocess.check_output(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=ROOT
        )
        .decode("utf8")
        .strip("\0")
        .split("\0")
    )
    n_links = 0
    hashes = {}
    for name in sorted(files):
        p = ROOT / name
        check(p.resolve().is_relative_to(ROOT), "path escape")
        check(
            not name.startswith(("refs/", "private/", "reports/private/", "build/"))
            and not p.name.startswith(("mach.development.", "kernelcache."))
            and p.name not in ("BuildManifest.plist", "SystemVersion.plist")
            and p.suffix.lower()
            not in {
                ".dtb",
                ".bin",
                ".efi",
                ".dll",
                ".lib",
                ".exe",
                ".obj",
                ".log",
                ".ipsw",
                ".im4p",
                ".img4",
                ".aea",
                ".lzfse",
                ".part",
                ".elf",
                ".trustcache",
                ".kext",
                ".img",
                ".pyc",
                ".macho",
                ".vhdx",
                ".wsl",
                ".so",
                ".unstripped",
                ".noctf",
                ".kc",
                ".map",
                ".zip",
                ".a",
                ".o",
                ".exp",
                ".dmg",
                ".iso",
                ".pdb",
                ".pem",
                ".cer",
                ".pfx",
            },
            "local files marked for distribution",
        )
        if p.suffix == ".json":
            read(name)
        if p.suffix == ".toml":
            tomllib.loads(p.read_text("utf8"))
        if p.suffix == ".md":
            for url in re.findall(r"\]\(([^)]+)\)", p.read_text("utf8")):
                if "://" in url:
                    continue
                destination = (p.parent / url.split("#")[0]).resolve()
                check(
                    destination.is_relative_to(ROOT) and destination.exists(), name + " -> " + url
                )
                n_links += 1
        if name.startswith(("docs/", "reports/", "boards/")):
            check(
                not re.search(rb"(?i)C:[\\/]+Users[\\/]|Bearer [A-Za-z0-9]{12}", p.read_bytes()),
                "redaction required " + name,
            )
        if name.startswith(
            (
                "tools/",
                "drivers/",
                "tests/",
                "fixtures/",
                "boards/",
                "docs/",
                "reports/rehearsal/",
                "reports/refresh-20261229/",
                "reports/tip-20261229/",
                "reports/bringup/",
            )
        ) or name in (
            "README.md",
            "LICENSE",
            "AI-POLICY.md",
            "THIRD_PARTY_NOTICES.md",
            ".gitattributes",
            "repo-lock.json",
            "reports/p1-lock.json",
            ".gitignore",
            "reports/status.json",
            "reports/arrival/index.html",
            "reports/uefi-units/sources.json",
            "reports/dtc-project/sources.json",
            "reports/memory/source-delta.json",
            "reports/next.md",
            "reports/memory/assessment.md",
            "reports/environment.md",
            "reports/board-delta.md",
            "reports/tests.json",
            "reports/tests-offline.json",
        ):
            hashes[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    for stage in read("reports/status.json")["stages"]:
        check(
            (ROOT / stage["evidence"]).is_file()
            and stage["blocked"]
            and stage["status"] != "device-verified",
            stage["feature"],
        )
    suites = [read("reports/" + k + ".json") for k in ("tests", "tests-offline")]
    totals = set()
    for suite in suites:
        check(suite["ok"] and all(r["ok"] for r in suite["checks"]), "incomplete suite")
        for row in suite["checks"]:
            if "total" in row:
                totals.add((row["total"], row["passed"], row["failed"], row["skipped"]))
    check(len(totals) == 1, "different counts")
    check(
        read("reports/os/latest.json")["status"] == "blocked"
        and not read("boards/jinghu/board.draft.json")["bootable"],
        "target gated",
    )
    for name, k in [
        ("driver-analysis", "files"),
        ("input/native", "source_sha256"),
        ("storage/native", "sources_sha256"),
        ("driver-analysis", "consumer_cpp"),
        ("power/native", "source_sha256"),
        ("audio/native", "sources"),
    ]:
        for p, d in read("reports/" + name + ".json")[k].items():
            check(hashes[p] == d, "recompile " + p)
    for folder in ["memory", "memory/linked", "fdt"]:
        result = read("reports/" + folder + "/summary.json")
        check(
            result["kind"] == "synthetic"
            and not result["device_verified"]
            and result["xnu_owned_bytes"] is None
            and result["runtime_free_bytes"] is None
            and all(p["banks"]["Bank2"]["bytes"] == 0 for p in result["pages"].values()),
            folder,
        )
    primary = read("reports/os/latest.json")
    simulation = read("reports/os/latest-synthetic.json")
    check(
        primary["kind"] == "candidate"
        and simulation["kind"] == "synthetic"
        and not primary["device_verified"]
        and not simulation["device_verified"]
        and primary["report"].startswith("candidate/")
        and simulation["report"].startswith("synthetic/"),
        "separate candidate/synthetic evidence",
    )
    latest = read("reports/refresh-20261229/index.json")
    check(
        len(latest["p0"]) == 9
        and len(latest["selections"]) == 13
        and latest["baseline_sha256"] == hashes["repo-lock.json"],
        "baseline coverage",
    )
    for meta in latest["selections"]:
        path = ROOT / "reports/refresh-20261229" / meta["file"]
        check(
            path.resolve().parent == (ROOT / "reports/refresh-20261229").resolve()
            and hashlib.sha256(path.read_bytes()).hexdigest() == meta["sha256"],
            "supplemental lock",
        )
    cfg = read("reports/osdelta/dry/format2.json")
    check(
        cfg["configuration"] == "host-verified"
        and cfg["schema_parser_executed"]
        and cfg["os_build"] == "26C62"
        and cfg["example"] is True
        and cfg["native_target"] == "blocked"
        and not cfg["bootable"],
        "release isolation",
    )
    for sub in (
        "dynamic/summary",
        "dynamic/native",
        "dynamic/pools/summary",
        "dynamic/pools/native",
    ):
        obj = read("reports/memory/" + sub + ".json")
        check(
            obj["authorized_increment_bytes"] == 0
            and not obj["device_verified"]
            and obj["handoff_candidate_bytes"] is None
            and obj["xnu_owned_bytes"] is None
            and obj["runtime_free_bytes"] is None,
            "no actual memory evidence " + sub,
        )
    pools = read("reports/memory/dynamic/pools/native.json")
    check(
        pools["native_replay"]
        and pools["trees"] == pools["comparisons"] // 2 + len(pools["rejected"])
        and dict(pools, native_replay=False) == read("reports/memory/dynamic/pools/summary.json"),
        "Mu differential",
    )
    goal = read("reports/status.json")["charge_goal"]
    matrix = read("reports/power/compatibility.json")
    verified = read("reports/power/native.json")
    test = read("reports/power/pps.json")
    check(
        test["kind"] == "template"
        and test["record"] is None
        and test["verified_65w_pd"] is None
        and test["verified_65w_pps"] is None
        and test["verified_compatible_protocol"] is None,
        "power template",
    )
    check(
        matrix["adapter"] == goal["model"]
        and matrix["minimum_compatible_protocols"] == goal["minimum_count"] == 1
        and matrix["accepted_protocols"] == goal["protocols"]
        and matrix["verified_minimum"] is None
        and not matrix["hardware_control"]
        and not matrix["device"]["sample_traces"],
        "power evidence",
    )
    check(
        matrix["fixture_sha256"] == hashes["fixtures/power/pd-pps-points.json"]
        and verified["events"]["accepted_points_5a"] == matrix["marked_5a_points"] == 18
        and verified["events"]["accepted_points_3a"] == matrix["three_amp_points"] == 12
        and verified["events"]["state_event_pairs"] == 104
        and verified["sop"]["named"] == 18
        and verified["msvc_cpp_consumer"]
        and verified["envelope"]["comparisons"] == 352400
        and verified["envelope"]["native_comparison"]
        and verified["envelope"]["hardware_commands"] == 0,
        "charge matrix and C",
    )
    for key in ("pps", "fixed-5v", "fixed-60", "fixed-65", "pps-60"):
        folder = "synthetic" if key == "pps" else "synthetic-" + key
        r = read("reports/power/" + folder + "/pps.json")
        check(
            r["kind"] == "synthetic"
            and r["record"]["sop_checked"]
            and not r["device_verified"]
            and r["input_sha256"] == hashes["fixtures/power/synthetic-" + key + ".json"],
            "trace " + key,
        )
    for key in (
        "energy/summary",
        "sleep/summary",
        "power/evidence",
        "audio/topology",
        "power/native",
    ):
        check(
            not read("reports/" + key + ".json")["device_verified"], "telemetry provenance " + key
        )
    for name in ("energy/o80-16/summary", "sleep/o80-16/summary", "acceptance/o80-16/acceptance"):
        product = read("reports/"+name+".json")
        check(product["target"]["ram_sku_gb"] == 16 and product["target"]["storage_sku_gb"] == 1024
              and product["kind"] == "template" and product["device_verified"] is False and
              product["status"] == "blocked", "16 GB template "+name)
    for suite in suites:
        ran = {row["command"] for row in suite["checks"]}
        meter_check = "python tools/menubar/verify_meter.py" + (" --sources" if suite["with_sources"] else "")
        check(meter_check in ran, "missing menu bar host record check")
        check("python -m tools.bringup.capacity" in ran and "python -m tools.bringup.dual" in ran and all(
            ("python -m tools.bringup."+entry in ran) == suite["with_sources"]
            for entry in ("capacity --mu", "windows --compare", "board_sources")), "missing profile checks")
    link = read("reports/xnu-host/link.json")
    kernel_digest = evidence.verify(link)
    compare.validate_receipt(link, read("reports/xnu-host/repeat.json"))
    subprocess.run([sys.executable, "-B", "-m", "tools.bringup.evidence"], cwd=ROOT, check=True)
    extended = read("reports/bringup/kernel.json")
    guest = read("reports/bringup/firstboot.json")
    check(guest["status"] == "kernel-panic" and guest["xnu_executed_in_qemu"] and
          not guest["device_verified"] and guest["kernel_sha256"] == extended["kernel"]["sha256"],
          "virtual kernel scope")
    milestones = rehearsal.verify(suites)
    summary = dict(
        status="host-verified",
        milestones=milestones,
        linked_kernel_sha256=kernel_digest,
        extended_kernel_sha256=extended["kernel"]["sha256"],
        arm_user_tests_emulated=True,
        virtual_efi_executed=True,
        source_xnu_executed_in_qemu=True,
        virtual_kernel_stop="kernel-panic",
        macos_desktop=False,
        system_prelinked=False,
        target_executed=False,
        bootable=False,
        device_accessed=False,
        commands_with_sources=len(suites[0]["checks"]),
        commands_offline=len(suites[1]["checks"]),
        evidence_sha256={
            n: hashlib.sha256((ROOT / n).read_bytes()).hexdigest()
            for n in sorted(files)
            if n.startswith("reports/") and n != "reports/delivery.json" and n not in hashes
        },
        unittests=dict(zip(("total", "passed", "failed", "skipped"), next(iter(totals)))),
        local_links_checked=n_links,
        source_files=len(hashes),
        device_verified=False,
        source_sha256=hashes,
    )
    (ROOT / "reports/delivery.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", "utf8"
    )
    print("Milestones", milestones)
    print("Source fingerprints", len(hashes), "Local links", n_links, "Results", totals)


if __name__ == "__main__":
    main()
