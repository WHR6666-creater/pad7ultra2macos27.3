"""Compare two independent host runs using files already built locally. Read only."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path

if __package__:
    from . import evidence
    from .macho import check
else:
    import evidence
    from macho import check

IMAGE = Path("tree/build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/mach.development.bcm2837.unstripped")


def validate_receipt(link, repeat):
    check(repeat["result"] == "identical-kernel" and repeat["runs"] == 2,
          "missing repeat build")
    for key in ("device_verified", "target_executed", "bootable", "prelinked"):
        check(repeat[key] is False, "host repeat scope")
    check(repeat["byte_equal"] is True and repeat["kernel_bytes"] == link["kernel"]["bytes"],
          "image sizes")
    check(repeat["prepared_tree"] == link["prepared_tree"], "repeat source tree")
    check(repeat["kernel_sha256"] == [link["kernel"]["sha256"]] * 2, "repeat kernel mismatch")
    check(len(repeat["compiler_sha256"]) == 2 and repeat["compiler_sha256"][1]
          == link["compiler_sha256"], "repeat tool identity")
    for sha in repeat["compiler_sha256"] + repeat["map_sha256"]:
        evidence.fingerprint(sha)
    check(len(repeat["map_sha256"]) == 2 and repeat["map_sha256"][1] == link["link_map_sha256"],
          "map identity")
    check(repeat["archives_compared"] == len(link["libraries"]) == 6,
          "archive count")
    check(repeat["same_archives"] is True and repeat["same_map"] is True and
          len(set(repeat["map_sha256"])) == 1, "different auxiliary files")
    return True


def compare(first, second):
    roots = (first, second)
    files = [root / IMAGE for root in roots]
    check(not files[0].samefile(files[1]), "use two separate runs")
    results = []
    for root, image in zip(roots, files):
        result = json.loads((root / "audit.json").read_bytes())
        evidence.verify(result, image)
        check(sha256((root / "link.map").read_bytes()).hexdigest() == result["link_map_sha256"],
              "map changed")
        for lib, info in result["libraries"].items():
            matches = list((root / "tree").glob("build/*/" + lib))
            matches.extend((root / "tree/.cache/fakeroot/usr/local/lib/kernel").glob(lib))
            check(len(matches) == 1 and evidence.digest(matches[0]) == info["sha256"], lib)
        results.append(result)
    left, right = results
    for k in ("prepared_tree", "source_commits", "board_sources", "build_inputs", "interfaces",
              "host_replay", "rejection_tests", "bootstrap_sha256"):
        check(left[k] == right[k], "inconsistent repeat input or bootstrap: " + k)
    check(files[0].read_bytes() == files[1].read_bytes(), "final image bytes differ")
    record = {
        "result": "identical-kernel", "runs": 2, "prepared_tree": right["prepared_tree"],
        "byte_equal": True, "kernel_bytes": right["kernel"]["bytes"],
        "kernel_sha256": [r["kernel"]["sha256"] for r in results],
        "compiler_sha256": [r["compiler_sha256"] for r in results],
        "map_sha256": [r["link_map_sha256"] for r in results],
        "same_map": left["link_map_sha256"] == right["link_map_sha256"],
        "archives_compared": len(right["libraries"]), "same_archives": left["libraries"] == right["libraries"],
        "bootable": False, "prelinked": False, "target_executed": False, "device_verified": False,
    }
    validate_receipt(right, record)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.first, args.second), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
