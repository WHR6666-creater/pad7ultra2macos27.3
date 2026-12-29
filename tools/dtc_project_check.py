"""Run the genuine project-built DTC exclusively on in-tree synthetic samples."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import dtc_project as builder, dtc_project_sources as src
from tools.dtc_project_sources import BUILD, ROOT, REPORT, check, guarded, save, sha
from tools.jinghu_fdt import parse_dtb
from fixtures.fdt.make_fixture import FB_PATH, inputs, build_dtb

# Reproducible /Brepro output of the reviewed build in this workspace.
BINARY_SHA256 = "a2a37cb9cd2f2cad7541c6d117a37210c7687844d61a9a35b95fa39debb3382a"
TREE = b"""/dts-v1/;
/memreserve/ 0x123456000 0x2000;
/ {
    compatible = "synthetic,dtc-project";
    sample-data = [00 1a 0a 0d ff];
    widths = /bits/ 8 <0xa1>, /bits/ 16 <0xb2c3>, <0xd4e5f6a7>, /bits/ 64 <0x123456789abcdef0>;
    expression = <((3 + 4) * 5)>;
    target = <&anchor>;
    anchor: child { ready; };
};
&anchor { status = "okay"; };
"""


def verified_binary():
    src.verify()
    build = json.loads(guarded(REPORT / "build.json", REPORT).read_bytes())
    check(build["compiled"] is True and build["source_revision"] == src.REV
          and tuple(build["upstream_units"]) == builder.UNITS
          and build["source_manifest_sha256"] == sha((REPORT / "sources.json").read_bytes()),
          "stale host build")
    check(build["host_sources"] == {n: sha((builder.HOST / n).read_bytes())
                                    for n in ("dtc_windows.c", "dtc_windows.h")}, "host shim changed")
    program = guarded(builder.PROGRAM, BUILD)
    check(sha(program.read_bytes()) == build["binary_sha256"] == BINARY_SHA256, "binary changed")
    return program


def test_environment():
    """A private environment for a new test interpreter. No mutation of the current PATH."""
    program = verified_binary()
    child = dict(os.environ)
    child["PATH"] = str(BUILD) + os.pathsep + child.get("PATH", "")
    resolved = shutil.which("dtc", path=child["PATH"])
    check(resolved and Path(resolved).resolve() == program, "unexpected DTC resolution")
    check(not any((p / "dtc.exe").exists() for p in (ROOT, Path(sys.executable).parent,
              Path(os.environ["SystemRoot"]), Path(os.environ["SystemRoot"]) / "System32")),
          "ambiguous Windows search order")
    return child


def upstream_test_suite():
    env = test_environment()
    testfile = ROOT / "tests/test_fdt.py"
    before = sha(testfile.read_bytes())
    suite = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "unittest", "discover",
                            "-s", "tests", "-p", "test_fdt.py", "-v"], cwd=ROOT, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    log = (suite.stdout + suite.stderr).decode("utf8", "replace")
    check(suite.returncode == 0 and "test_compare_with_dtc_if_installed) ... ok" in log
          and "skipped" not in log and "FAILED" not in log and sha(testfile.read_bytes()) == before,
          "original FDT suite failure or skip")
    matched = re.search(r"Ran (\d+) tests? in ", log)
    check(matched is not None and int(matched[1]) > 1, "missing FDT tests")
    return {"test_file": "tests/test_fdt.py", "sha256": before, "tests": int(matched[1]),
            "compare_with_dtc": "ok", "skipped": 0}


def unpack(raw):
    nodes, rsv = parse_dtb(raw)
    return {path: node.props for path, node in nodes.items()}, rsv


def exercise(work, program):
    cases = []
    def dtc(label, *args, data=b"", reject=False):
        result = subprocess.run([program, *args], input=data, cwd=work, capture_output=True, timeout=12)
        correct = (result.returncode in (1, 2) and result.stderr and not result.stdout
                   if reject else result.returncode == 0)
        check(correct, label + " unexpected DTC outcome " + str(result.returncode)
              + ": " + result.stderr.decode("utf8", "replace")[:250])
        diagnostic = result.stderr.decode("utf8", "replace").strip()
        if label == "unit-address-absent":
            check("unit_address_vs_reg" in diagnostic and "/chosen/framebuffer" in diagnostic,
                  "wrong rejection for missing unit address")
        elif not reject:
            check(not diagnostic, label + " unexpected warning: " + diagnostic[:200])
        cases.append({"case": label, "exit": result.returncode, "expected_rejection": reject,
                      "stdout_bytes": len(result.stdout), "stdout_sha256": sha(result.stdout),
                      "diagnostic_bytes": len(result.stderr),
                      "runtime_warning": diagnostic if diagnostic and not reject else None})
        return result.stdout

    check(dtc("version", "--version").strip() == ("Version: " + src.VERSION).encode(), "version mismatch")
    help_output = dtc("help", "--help")
    check(all(s in help_output for s in (b"--in-format", b"--out-format", b"--symbols", b"--align")),
          "full option list missing")
    compiled = dtc("dts-to-dtb", "--in-format=dts", "--out-format", "dtb", "--out-version=17",
                   "--reserve=2", "--align=128", "--boot-cpu=3", "-s@A", "--", "-", data=TREE)
    props, rsv = unpack(compiled)
    check(len(compiled) % 128 == 0 and struct.unpack_from(">I", compiled, 28)[0] == 3, "header")
    check(rsv == [(0x123456000, 0x123458000)], "64-bit reservation")
    check(props["/"]["sample-data"] == bytes([0, 26, 10, 13, 255]), "binary stdio")
    check(props["/"]["widths"] == bytes.fromhex("a1 b2c3 d4e5f6a7 123456789abcdef0"), "cell widths")
    check(props["/"]["expression"] == struct.pack(">I", 35), "integer expressions")
    check(props["/child"]["ready"] == b"" and props["/child"]["status"] == b"okay\0"
          and props["/child"]["phandle"] == props["/"]["target"], "labels and references")
    check(props["/__symbols__"]["anchor"] == props["/aliases"]["anchor"] == b"/child\0",
          "symbols and aliases")
    text = dtc("dtb-to-dts", "-Idtb", "-Odts", "-", data=compiled)
    again = dtc("dts-recompile", "-Idts", "-Odtb", "-", data=text)
    check(unpack(again) == (props, rsv), "dts round trip")
    listing = dtc("asm-text-only", "-Idts", "-Oasm", "-", data=TREE)
    check(all(label in listing for label in (b"_blob_start:", b"_struct_start:", b"_strings_start:")),
          "assembly text missing")
    check(not dtc("null-output", "-Idts", "-Onull", "-", data=TREE), "unexpected null output")

    # The original fixture has no hardware data. Keep values and reserve-map coverage independent.
    original, entries, _, metadata = inputs()
    check(metadata["kind"] == "synthetic", "non-synthetic fixture")
    reg = original[FB_PATH]["reg"]
    check(len(reg) == 16 and FB_PATH == f"/chosen/framebuffer@{int.from_bytes(reg[:8], 'big'):x}",
          "synthetic framebuffer unit address differs from reg")
    detached = build_dtb(original, entries)
    rebuilt = dtc("existing-fdt-fixture", "-I", "dtb", "-O", "dtb", "-V", "17", "-", data=detached)
    check(unpack(rebuilt) == (original, [(a, a + n) for a, n in entries]), "fixture round trip")
    # Independent pair, no changes to the original fixture or its test.
    simple = b"""/dts-v1/;
/ { #address-cells = <1>; #size-cells = <1>;
    chosen { #address-cells = <1>; #size-cells = <1>; ranges;
        framebuffer@40 { reg = <0x40 0x10>; };
    };
};
"""
    strict = ("-Idts", "-Odtb", "-E", "unit_address_vs_reg", "-")
    accepted = dtc("unit-address-present", *strict, data=simple)
    check(unpack(accepted)[0]["/chosen/framebuffer@40"]["reg"] == struct.pack(">II", 64, 16),
          "wrong unit address data")
    dtc("unit-address-absent", *strict, data=simple.replace(b"framebuffer@40", b"framebuffer"), reject=True)
    for version in (1, 2, 3, 16, 17):
        blob = dtc("write-v" + str(version), "-Idts", "-Odtb", "-V" + str(version), "-", data=TREE)
        check(struct.unpack_from(">I", blob, 20)[0] == version, "output format version")
        normalized = dtc("read-v" + str(version), "-Idtb", "-Odtb", "-V17", "-", data=blob)
        nodes, ranges = unpack(normalized)
        check(ranges == rsv and nodes["/"]["widths"] == props["/"]["widths"]
              and nodes["/child"]["status"] == b"okay\0", "flattened version conversion")

    payload = bytes(range(256))
    directory = work / "sample-dir"
    (directory / "leaf").mkdir(parents=True)
    (directory / "model").write_bytes(b"synthetic\0")
    (directory / "leaf/value").write_bytes(payload)
    fs = dtc("directory-input", "sample-dir", "-Ifs", "-Odtb", "-s")
    check(unpack(fs) == ({"/": {"model": b"synthetic\0"}, "/leaf": {"value": payload}}, []), "fs input")
    inc = work / "includes"
    inc.mkdir()
    (inc / "leaf.dtsi").write_bytes(b'/ { leaf { value = /incbin/("data.bin"); }; };\n')
    (inc / "data.bin").write_bytes(payload)
    (work / "input.dts").write_bytes(b'/dts-v1/;\n/include/ "leaf.dtsi"\n')
    dtc("include-dependencies", "input.dts", "-i", "includes", "-o", "result.dtb", "-d", "result.dep")
    output = (work / "result.dtb").read_bytes()
    deps = (work / "result.dep").read_bytes()
    check(unpack(output)[0]["/leaf"]["value"] == payload
          and all(item in deps for item in (b"input.dts", b"leaf.dtsi", b"data.bin")), "includes")
    check(unpack(dtc("guess-file-format", "result.dtb", "-Odtb")) == unpack(output), "file inference")
    dtc("syntax-error", "-Idts", "-Odtb", "-", data=b"/dts-v1/; / { missing = <1> };\n", reject=True)
    dtc("duplicate-property", "-Idts", "-Odtb", "-", data=b"/dts-v1/; / { a; a; };\n", reject=True)
    dtc("invalid-width", "-Idts", "-Odtb", "-", data=b"/dts-v1/; / { a = /bits/ 12 <3>; };\n", reject=True)
    dtc("unknown-option", "--not-a-dtc-option", reject=True)
    dtc("ambiguous-option", "--out-", reject=True)
    dtc("missing-option-argument", "-O", reject=True)
    return cases


def check_all():
    original_path = os.environ.get("PATH")
    program = verified_binary()
    with tempfile.TemporaryDirectory(dir=BUILD) as temp:
        work = guarded(Path(temp), BUILD)
        cases = exercise(work, program)
    suite = upstream_test_suite()
    check(os.environ.get("PATH") == original_path and verified_binary() == program, "host mutation")
    return {"status": "passed", "dtc": src.VERSION, "source_revision": src.REV,
            "binary_sha256": BINARY_SHA256, "synthetic_only": True, "host_path_unchanged": True,
            "device_accessed": False, "hardware_verified": False, "original_suite": suite, "cases": cases,
            "main_sample_framebuffer_unit_matches_reg": True,
            "positive_diagnostics": sum(bool(c["diagnostic_bytes"]) for c in cases if not c["expected_rejection"]),
            "dtc_invocations": len(cases), "expected_rejections": sum(c["expected_rejection"] for c in cases)}


if __name__ == "__main__":
    check(len(sys.argv) == 1, "only built-in samples are accepted")
    try:
        result = check_all()
    except Exception:
        save("synthetic", {"status": "failed", "synthetic_only": True, "device_accessed": False})
        raise
    save("synthetic", result)
    print(result["dtc"], result["dtc_invocations"], "cases,", result["expected_rejections"],
          "expected rejections,", result["original_suite"]["tests"], "original FDT tests, zero skips")
