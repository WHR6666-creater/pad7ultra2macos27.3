#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline reader and optional rebuild of the Jinghu Meter host-only record."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if __package__:
    from . import package_app as pkg
else:
    import package_app as pkg

HERE, ROOT = pkg.HERE, pkg.ROOT
LOCK = HERE / "sources.lock.json"
PROOF = HERE / "host.json"
REVISION = "1bf28c2339140b5e8216fa2494ab1f90da44bc64"
POWER = "drivers/JinghuPower/JinghuBattery.cpp"
DISPLAY = "drivers/JinghuDisplay/JinghuDisplayPerf.cpp"
STATUS = "scripts/status/JinghuStatus.swift"
require = pkg.require


def inputs() -> dict[str, str]:
    paths = [p for p in HERE.iterdir() if p.suffix in {".go", ".mod", ".sum", ".py"}]
    paths.extend([LOCK, HERE / "testdata" / "bridge.c"])
    return {p.relative_to(HERE).as_posix(): pkg.digest(p.read_bytes()) for p in sorted(paths)}


def source_lock() -> dict:
    lock = json.loads(LOCK.read_bytes())
    require(lock["repo"] == "ayyy7128/UniXNU-jinghu" and lock["commit"] == REVISION, "revision pin")
    require(set(lock["files"]) == {POWER, DISPLAY, STATUS, "LICENSE", "README.md"}, "reference set")
    for item in lock["files"].values():
        require(re.fullmatch("[0-9a-f]{40}", item["git_blob"]) and
                re.fullmatch("[0-9a-f]{64}", item["sha256"]) and 0 < item["bytes"] < 200_000,
                "reference digest")
    return lock


def check_sources() -> None:
    lock = source_lock()
    base = ROOT / "refs" / lock["repo"] / REVISION
    snippets = {
        POWER: ("class JinghuBattery : public IOPMPowerSource", "O80_12000mAh", '"Xiaomi"',
                "setVoltage(snap.voltage_mv)", "setAmperage(snap.current_ma)",
                "setPSNumberS32(symTemperature_, snap.temp_centi_c)",
                "setPSNumberS32(symInstantAmperage_, snap.current_ma)", 'OSString::withCString("Good")',
                '"PdContractSent"', '"PdReqMv"', '"PdReqMa"'),
        DISPLAY: ('setName("backlight")', 'setProperty("jinghu-perf-diag", buf)',
                  'setProperty("IODisplayParameters", params)', 'gActiveDvfsTier);',
                  "tgtGpu = 960u", "1u) ? 806u"),
        STATUS: ('"--menubar-only"', "NSStatusBar.system.statusItem"),
    }
    for name, item in lock["files"].items():
        path = base / name
        require(path.resolve() == path and path.stat().st_size == item["bytes"], name)
        data = path.read_bytes()
        blob = b"blob %d\x00" % len(data) + data
        require(hashlib.sha1(blob, usedforsecurity=False).hexdigest() == item["git_blob"]
                and pkg.digest(data) == item["sha256"], name + " differs from pinned source")
        text = data.decode("utf8")
        require(all(s in text for s in snippets.get(name, ())), name + " does not publish expected fields")


def audit_sources() -> None:
    source_lock()
    app = "\n".join(p.read_text("utf8") for p in HERE.glob("*.go") if not p.name.endswith("_test.go"))
    for item in ("IORegistryEntrySet", "IOServiceOpen", "IOConnectCall", "IOConnectSet",
                 "IOHIDPostEvent", "IOServiceRequestProbe", "CGConfigureDisplay", "setBrightness:",
                 "IOPMAssertion", "AdapterDetails", "BatteryHealth", "SerialNumber", "os/exec",
                 "os.WriteFile", "os.Create(", "os.OpenFile("):
        require(item not in app, "unexpected interface in meter: " + item)
    # Only import declarations are relevant. "net" is also the internal
    # display key for the battery net power row.
    for block in re.findall(r'(?ms)^import[ \t]+(\(.*?^\)|[^\n]*)', app):
        require(not re.search(r'"net(?:/[^"]*)?"', block), "unexpected network import")
    for item in ("NSStatusBar", "IOPMPowerSource", "IORegistryEntryCreateCFProperties",
                 "LSUIElement", "jinghu-perf-diag", "NSWorkspaceScreensDidSleepNotification",
                 "NSWorkspaceDidWakeNotification", "NSWorkspaceWillSleepNotification",
                 "NSWorkspaceScreensDidWakeNotification"):
        require(item in app or item.encode() in pkg.plist_data(), "missing interface: " + item)
    require((HERE / "go.mod").read_text().splitlines()[-1] ==
            "require " + pkg.MODULE + " " + pkg.DEPENDENCY, "unexpected Go module")
    require("h1:OB+JLpdm7ioymhyA+6s5kbb/uOuYycAgL8NNTFc5MLg=" in
            (HERE / "go.sum").read_text(), "dependency digest")


def rebuild() -> dict:
    require(sys.platform == "linux", "the optional race + C fixture run uses a Linux build host")
    before = inputs()
    env = dict(os.environ, GOENV="off", GOWORK="off", GOTOOLCHAIN="local",
               GOPROXY="off", GOFLAGS="", CGO_ENABLED="1")
    for key in ("GOOS", "GOARCH"):
        env.pop(key, None)

    def run(*args, target=None):
        command = ["go", *args]
        proc = subprocess.run(command, cwd=HERE, env=target or env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, encoding="utf8")
        if proc.returncode:
            raise ValueError("Go check failed\n" + proc.stdout[-3200:])
        return proc.stdout

    run("mod", "verify")
    run("vet", "-mod=readonly", "-tags=meterfixture", "./...")
    with tempfile.TemporaryDirectory(prefix="meter-check-") as td:
        profile = Path(td) / "coverage"
        log = run("test", "-race", "-count=1", "-tags=meterfixture", "-mod=readonly", "-json",
                  "-coverprofile=" + str(profile), "./...")
        events = [json.loads(s) for s in log.splitlines()]
        tests = sorted(e["Test"] for e in events if e.get("Action") == "pass" and "Test" in e)
        require(not any(e.get("Action") in {"skip", "fail"} for e in events), "test failure or skip")
        lines = profile.read_text().splitlines()[1:]
        statements = sum(int(row.split()[-2]) for row in lines)
        covered = sum(int(row.split()[-2]) for row in lines if int(row.split()[-1]))
        target = dict(env, GOOS="darwin", GOARCH="arm64", CGO_ENABLED="0")
        imports = json.loads(run("list", "-mod=readonly", "-buildvcs=false", "-json", ".", target=target))["Imports"]
        require(not any(i == "net" or i.startswith("net/") or i == "os/exec" for i in imports),
                "unexpected networking or process imports")
        run("test", "-c", "-mod=readonly", "-o", str(Path(td) / "meter.test"), ".", target=target)
    result = {
        "scope": "Linux synthetic driver + ARM64 macOS build, no AppKit execution",
        "inputs": before, "tests_passed": tests, "race": True, "darwin_tests_compiled": True,
        "covered": covered, "statements": statements,
        "package": pkg.build(),
    }
    require(inputs() == before, "inputs changed during run")
    return result


def check(record: dict) -> None:
    require(record["inputs"] == inputs(), "menu sources changed; rebuild the host record")
    cases = record["tests_passed"]
    require(len(cases) == len(set(cases)) and {
        "TestBridgeFixture", "TestSessionEnergy", "TestHistoryResets", "TestTimeWeightedWindow",
        "TestExhaustiveGaugeCurrents", "TestSeparateNegotiationFromBattery",
        "TestMenu", "TestReadOneConsistentService", "TestCPUAndVM"
    }.issubset(cases), "missing meter checks")
    require(record["race"] is True and record["darwin_tests_compiled"] is True and
            0 < record["covered"] <= record["statements"], "host proof incomplete")
    app = record["package"]
    exe = app["executable"]
    require(app["file"] == pkg.NAME and app["two_identical_builds"] is True and
            app["appkit_run"] is False and app["device_tested"] is False and app["notarized"] is False,
            "wrong device or distribution claim")
    require(exe["mach_o"] == "arm64" and exe["platform"] == "macOS" and
            0 < exe["entry"] < exe["bytes"] and 0 < app["bytes"] < exe["bytes"] and
            all(re.fullmatch("[a-f0-9]{64}", item["sha256"]) for item in (app, exe)),
            "Mach-O metadata")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", action="store_true", help="check local upstream files")
    parser.add_argument("--build", action="store_true", help="run on Linux and refresh the local build record")
    parser.add_argument("--product", action="store_true", help="compare the optional local ZIP with the record")
    args = parser.parse_args()
    audit_sources()
    if args.sources:
        check_sources()
    record = rebuild() if args.build else json.loads(PROOF.read_bytes())
    check(record)
    if args.product or args.build:
        current = pkg.inspect_archive((pkg.OUTPUT / pkg.NAME).read_bytes())
        require(all(record["package"][k] == v for k, v in current.items()), "local ZIP differs from record")
    if args.build:
        text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
        PROOF.write_bytes(text.encode("utf8"))
    top = sum("/" not in name for name in record["tests_passed"])
    print("Rebuilt" if args.build else "Checked record for", top, "top-level Go tests and fuzz seeds,",
          f'{record["covered"]}/{record["statements"]} host statements, arm64 macOS app. No device run.')


if __name__ == "__main__":
    main()
