"""Compare a resolved jinghu manifest to an actual SystemVersion.plist and ABI record.

Never invokes an OS resolver, installer, toolchain, or target. 'matched' describes
metadata consistency only. It cannot assert binary compatibility or device boot.
"""
from __future__ import annotations

import argparse
import plistlib
import re
from pathlib import Path
from xml.parsers.expat import ExpatError

if __package__:
    from .os_records import digest, encode, parse_json, publish, read_bytes
else:
    from os_records import digest, encode, parse_json, publish, read_bytes

TARGET = ("27.3", "26C62")
BUILDS = {
    "26C5035r": ("27.3", "beta"),
    "26C62": ("27.3", "target"),
    "26C91": ("27.3.1", "comparison-only"),
}
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_+.-]{0,119}")
SHA256 = re.compile(r"[0-9a-f]{64}")
VERSION = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,3}){1,2}")
BUILD = re.compile(r"[0-9]{2}[A-Z][0-9]{1,5}[a-z]?")
FIELDS = ("ProductVersion", "ProductBuildVersion")
ABI_FIELDS = {"interface", "sha256", "source", "ProductBuildVersion", "arch", "page_size"}


class _PlistDict(dict):
    def __setitem__(self, key, value):
        if key in self:
            raise ValueError("plist.duplicate")
        super().__setitem__(key, value)


def _system_version(raw):
    return plistlib.loads(raw, dict_type=_PlistDict)


def _id(value):
    if (isinstance(value, str) and IDENTIFIER.fullmatch(value)
            and value.lower() not in {"unknown", "null", "none", "missing", "tbd", "pending"}):
        return value
    return None


def _product(obj, path, errors):
    obj = obj if isinstance(obj, dict) else {}
    result = {}
    for key, regex in zip(FIELDS, (VERSION, BUILD)):
        value = obj.get(key)
        if not isinstance(value, str) or not regex.fullmatch(value):
            errors.add(f"{path}.{key}.missing_or_invalid")
            value = None
        result[key] = value
    version, build = result.values()
    result["classification"] = BUILDS.get(build, (None, "unknown"))[1]
    if build in BUILDS and version != BUILDS[build][0]:
        errors.add(path + ".inconsistent_version_build")
    if (version, build) != TARGET:
        errors.add(path + ".target_not_confirmed")
    return result


def _identity(doc, path, errors):
    for key, expected in {
        "schema_version": 1, "board": "O80", "device": "jinghu",
    }.items():
        if type(doc.get(key)) is not type(expected) or doc[key] != expected:
            errors.add(path + "." + key + ".missing_or_invalid")
    if doc.get("arch") not in ("arm64", "arm64e"):
        errors.add(path + ".arch.missing_or_invalid")


def _abi(doc, path, errors, arch):
    """The kernel and every required component must agree on build and page size."""
    if not isinstance(doc, dict):
        errors.add(path + ".missing")
        return {}
    result = {}
    if "kernel" not in doc:
        errors.add(path + ".kernel.missing")
    if len(doc) < 2:
        errors.add(path + ".components.missing")
    for name, row in doc.items():
        if not _id(name) or not isinstance(row, dict) or set(row) != ABI_FIELDS:
            errors.add(path + ".invalid_entry")
            continue
        entry = {}
        for key in ("interface", "source"):
            entry[key] = _id(row[key])
            if not entry[key]:
                errors.add(f"{path}.{name}.{key}.invalid")
        h = row["sha256"]
        entry["sha256"] = h if isinstance(h, str) and SHA256.fullmatch(h) and len(set(h)) > 1 else None
        if entry["sha256"] is None:
            errors.add(f"{path}.{name}.sha256.invalid")
        size = row["page_size"]
        for key, valid in (
            ("arch", row["arch"] in ("arm64", "arm64e") and row["arch"] == arch),
            ("ProductBuildVersion", row["ProductBuildVersion"] == TARGET[1]),
            ("page_size", type(size) is int and size in (4096, 16384)),
        ):
            entry[key] = row[key] if valid else None
            if not valid:
                errors.add(f"{path}.{name}.{key}.invalid")
        result[name] = entry
    if len({r["page_size"] for r in result.values()}) > 1:
        errors.add(path + ".mixed_page_sizes")
    return result


def check(manifest, system=None, observed=None, input_errors=()):
    errors = set(input_errors)
    manifest = manifest if isinstance(manifest, dict) else {}
    observed = observed if isinstance(observed, dict) else {}
    _identity(manifest, "manifest", errors)
    kind = manifest.get("kind")
    if kind not in ("synthetic", "candidate"):
        kind = "invalid"
        errors.add("manifest.kind.invalid")
    if "source_blocked" in manifest and manifest["source_blocked"] != []:
        errors.add("manifest.unresolved_source_blockers")
    profile = _id(manifest.get("profile"))
    if not profile:
        errors.add("manifest.profile.missing_or_invalid")
    resolved = _product(manifest.get("resolved"), "resolved", errors)
    if not system:
        errors.add("system_version.missing")
    elif isinstance(system, dict) and system.get("ProductName", "macOS") != "macOS":
        errors.add("artifact.product_name_mismatch")
    actual = _product(system, "artifact", errors)
    if actual != resolved:
        errors.add("artifact.manifest_mismatch")
    required = manifest.get("required_components")
    if (not isinstance(required, list) or not required or not all(_id(n) for n in required)
            or any(n.casefold() == "kernel" for n in required) or len({n.casefold() for n in required}) != len(required)):
        errors.add("manifest.required_components.missing_or_invalid")
        required = []
    arch = manifest.get("arch") if manifest.get("arch") in ("arm64", "arm64e") else None
    expected = _abi(manifest.get("abi"), "manifest.abi", errors, arch)
    if set(expected) != {"kernel", *required}:
        errors.add("manifest.abi.incomplete_or_extra")
    measured = {}
    if not observed:
        errors.add("observation.missing")
    else:
        _identity(observed, "observation", errors)
        if observed.get("arch") != arch:
            errors.add("observation.arch_mismatch")
        if observed.get("kind") != kind:
            errors.add("observation.kind_mismatch")
        if _product(observed, "observation", errors) != actual:
            errors.add("observation.artifact_mismatch")
        measured = _abi(observed.get("abi"), "observation.abi", errors, arch)
        if set(measured) != set(expected):
            errors.add("observation.abi.incomplete_or_extra")
        for name in expected.keys() & measured.keys():
            for key in ABI_FIELDS - {"source"}:
                if measured[name][key] != expected[name][key]:
                    errors.add(f"observation.abi.{name}.{key}.mismatch")
            if measured[name]["source"] == expected[name]["source"]:
                errors.add(f"observation.abi.{name}.independent_source_missing")
    return {
        "schema_version": 1, "kind": kind, "target": dict(zip(FIELDS, TARGET)),
        "profile": profile, "arch": arch, "resolved": resolved, "artifact": actual,
        "required_components": sorted(required), "expected_abi": expected, "observed_abi": measured,
        "status": "blocked" if errors else "matched", "blocked": sorted(errors),
        "device_verified": False, "boot_authorized": False,
    }


def slot(result):
    # No free-form labels, paths, or unvalidated fields are used in filenames.
    def version_key(product):
        return "-".join(product[k] or "unknown" for k in FIELDS)

    return Path(result["kind"]) / version_key(result["resolved"]) / version_key(result["artifact"])


def render(result):
    def label(version):
        return " / ".join([version[k] or "待核" for k in FIELDS] + [version["classification"]])

    lines = [
        "# Jinghu 系统与 ABI 核对", "",
        f"目标为 macOS 27.3 正式版 26C62。输入为 {result['kind']}，核对结果为 **{result['status']}**。",
        "", "| 证据 | 内容 |", "| --- | --- |",
        f"| profile | {result['profile'] or '待核'} |",
        f"| ABI 架构 | {result['arch'] or '待核'} |",
        f"| 最终解析 | {label(result['resolved'])} |", f"| 产物 | {label(result['artifact'])} |",
        f"| 清单 ABI | {', '.join(result['expected_abi']) or '缺失'} |",
        f"| 产物 ABI | {', '.join(result['observed_abi']) or '缺失'} |",
        "", "本检查仅核对证据一致性。无法据此认定已编译、可启动或兼容实际硬件。", "",
    ]
    if result["blocked"]:
        lines += ["## 阻断项", ""] + ["- " + e for e in result["blocked"]]
    return "\n".join(lines) + "\n"


PROJECT_REPORT = Path(__file__).resolve().parents[1] / "reports" / "os"


def run(manifest, system_version=None, abi=None, out=Path("reports/os")):
    errors, hashes, docs = [], {}, {}
    for name, path, loader in (
        ("manifest", manifest, parse_json),
        ("artifact", system_version, _system_version),
        ("observation", abi, parse_json),
    ):
        if path is None:
            continue
        try:
            raw = read_bytes(path)
            hashes[name] = digest(raw)
            docs[name] = loader(raw)
        except (OSError, ValueError, OverflowError, RecursionError, plistlib.InvalidFileException, ExpatError):
            errors.append(name + ".unreadable")
        except (IndexError, KeyError, TypeError):
            # Expat and binary plists raise several distinct syntax errors.
            if name != "artifact":
                raise
            errors.append("artifact.unreadable")
    result = check(docs.get("manifest"), docs.get("artifact"), docs.get("observation"), errors)
    result["inputs_sha256"] = hashes
    result["cache_key"] = slot(result).as_posix() + "/" + digest(encode(hashes).encode())
    folder = out / slot(result)
    publish(folder, "gate", result, render(result))
    # Private/custom outputs keep their local latest pointer. The public board
    # index must never point at a successful simulation, even during a suite.
    synthetic = result["kind"] == "synthetic" and out.resolve() == PROJECT_REPORT.resolve()
    index_name = "latest-synthetic" if synthetic else "latest"
    publish(out, index_name, {
        "kind": result["kind"], "status": result["status"], "device_verified": False,
        "report": (slot(result) / "gate.json").as_posix(), "cache_key": result["cache_key"],
    }, render(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="normalized final build manifest (JSON)")
    parser.add_argument("--system-version", type=Path, help="local SystemVersion.plist from matching artifact")
    parser.add_argument("--abi", type=Path, help="independent ABI metadata exported for the artifact (JSON)")
    parser.add_argument("--out", type=Path, default=Path("reports/os"))
    args = parser.parse_args()
    result = run(args.input, args.system_version, args.abi, args.out)
    print(result["status"], (slot(result) / "gate.json").as_posix(), "blockers", len(result["blocked"]))
    return 2 if result["blocked"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
