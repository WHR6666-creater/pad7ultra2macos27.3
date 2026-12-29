"""DriverKit generator regression and single-file differential for XNU 12377."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

IIG = "/opt/unixnu-linux/XcodeDefault.xctoolchain/usr/bin/iig"
TESTS = Path("/sources/iig-port/tests")
CONTROL = Path("/sources/iig-xnu")
XNU = Path("/sources/xnu")
KEY = Path("iokit/DriverKit/IOUserServer.iig")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def suite(source, expected):
    env = dict(os.environ, IIG_TOOL=IIG, XNU_SRC=str(source))
    run = subprocess.run(["sh", TESTS / "run.sh"], capture_output=True, text=True, env=env)
    diffs = re.findall(r"^DIFF (.+)$", run.stdout, re.M)
    print(source.name, run.stdout.strip().splitlines()[-1], diffs)
    check(run.returncode == int(bool(expected)) and diffs == expected and
          f"CHECKED=213 FAIL={len(expected)}" in run.stdout, run.stdout + run.stderr)


def verify_api(old, new):
    def ids(text):
        entries = re.findall(r"^#define IOUserServer_(\w+)_ID\s+(0x\w+)", text, re.M)
        check(len(entries) == len(dict(entries)) == len(set(v for k, v in entries)), "duplicate ID")
        return dict(entries)
    old_ids = ids((old / "IOUserServer.h").read_text())
    header = (new / "IOUserServer.h").read_text()
    new_ids = ids(header)
    check(set(old_ids) == {"Exit", "Create", "LoadModule"}, "old RPC inventory")
    check(new_ids == {**old_ids, "Panic": "0xe204078ce895ada9ULL"}, "unstable RPC IDs")
    for name in ("ExitReason", "ModulePath", "PanicReason"):
        check(re.search(rf"^#define kIOUserServrMax{name}Length\s+1024$", header, re.M), name)
    impl = (new / "IOUserServer.iig.cpp").read_text()
    msg = impl.partition("struct IOUserServer_Panic_Msg_Content")[2].partition("};")[0]
    check("char __reason[1024];" in msg and "case IOUserServer_Panic_ID:" in impl
          and "IOUserServer::Panic_Invoke(" in impl, "Panic wire shape")
    check("IOUserServer::Panic_Impl(" in (new / "IOUserServer.edits").read_text(), "dispatch edit")


def main():
    suite(CONTROL, [])
    changes = ["IOUserServer." + suffix for suffix in ("h", "iig.cpp", "edits")]
    suite(XNU, changes)
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        mixed = root / "one-input-control"
        shutil.copytree(XNU, mixed, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        # Only the separate control uses the older interface. The build always reads XNU.
        require_different = (XNU / KEY).read_bytes() != (CONTROL / KEY).read_bytes()
        check(require_different and not (mixed / KEY).is_symlink(), "control source")
        shutil.copyfile(CONTROL / KEY, mixed / KEY)
        suite(mixed, [])
        bundle = root / "bundle"
        with tarfile.open(TESTS / "archive/test-archive.tar.gz") as archive:
            archive.extractall(bundle, filter="data")
        script, = bundle.glob("*/scripts/generate-xnu-driverkit-local.sh")
        new = root / "current/DriverKit"
        env = dict(os.environ, XNU_SRC=str(XNU), IIG_TOOL=IIG, OUT_DIR=str(new))
        subprocess.run(["sh", script], check=True, env=env)
        verify_api(script.parents[1] / "xnu-driverkit/xcode-output/DriverKit", new)
    print(json.dumps(dict(reference_matches=213, target_matches=210,
                          changed_outputs=changes, input_control_matches=213,
                          target_contract="checked", target_xcode_equivalence=None)))


if __name__ == "__main__":
    main()
