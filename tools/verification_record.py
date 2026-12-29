"""Link complete runs to the actual local code without reading developer data or caches."""

import hashlib, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRS = ("drivers", "tests", "tools", "fixtures", "boards")
EXTRA = (
    "repo-lock.json",
    "reports/p1-lock.json",
    "reports/xnu-host/link.json",
    "reports/xnu-host/repeat.json",
    "reports/memory/source-delta.json",
    "reports/uefi-units/sources.json",
    "reports/dtc-project/sources.json",
)
IGNORE = {".pyc", ".pyd", ".dtb", ".bin", ".exe", ".dll", ".log", ".obj", ".a", ".o"}


def manifest(root=ROOT):
    base = root.resolve()
    paths = [base / s for s in EXTRA if (base / s).is_file()]
    for key in ("rehearsal", "refresh-20261229", "tip-20261229", "bringup"):
        paths.extend((base / "reports" / key).glob("*.json"))
    for name in DIRS:
        group = base / name
        if not group.is_dir() or group.resolve() != group:
            raise ValueError("missing source group")
        for p in group.rglob("*"):
            if "__pycache__" in p.parts or p.suffix.lower() in IGNORE:
                continue
            if p.is_symlink() or p.resolve() != p:
                raise ValueError("linked input")
            if p.is_file():
                paths.append(p)
    hashes = {}
    for p in paths:
        if p.resolve() != p or not p.is_relative_to(base):
            raise ValueError("input outside group")
        name = p.relative_to(base).as_posix()
        if name in hashes:
            raise ValueError("duplicate input")
        hashes[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    return dict(sorted(hashes.items()))


def fingerprint(hashes):
    text = json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode("utf8")
    return hashlib.sha256(text).hexdigest()


def verify(report, hashes):
    if (
        report.get("input_files") != len(hashes)
        or report.get("inputs_changed") != []
        or report.get("input_sha256") != fingerprint(hashes)
        or not report.get("ok")
    ):
        raise ValueError("results and current sources disagree")
    checks = report["checks"]
    units = [r for r in checks if r.get("total") is not None]
    if len(units) != 2 or "workspace" in units[0] or "workspace" not in units[1]:
        raise ValueError("both workspaces required")
    for row in checks:
        if not row.get("ok") or row["actual"] != row["expected"]:
            raise ValueError("command not verified")
    if any(
        not r.get("dtc_comparison")
        or r["passed"] != r["total"]
        or not r["total"]
        or r["failed"]
        or r["skipped"]
        for r in units
    ):
        raise ValueError("coverage incomplete")
    if units[0]["total"] != units[1]["total"]:
        raise ValueError("inconsistent workspaces")
