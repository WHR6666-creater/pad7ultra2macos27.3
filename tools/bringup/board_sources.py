"""Verify a small read-only supplement to the historical source lock."""
from __future__ import annotations

import json
import re
import sys
from pathlib import PurePosixPath
from . import sources
from .restore import require

PIN = "f9be44617367833b23cf505d06498d66ef479158"
BOARD = "ayyy7128/UniXNU-jinghu"


def metadata():
    lock = json.loads((sources.HERE / "o80.lock.json").read_bytes())
    heads = lock["rows"]
    require(len(heads) == len({x["repo"] for x in heads}) == 11 and
            sum(x["primary"] is True for x in heads) == 9 and lock["pins_replaced"] is False,
            "head comparison changed")
    for x in heads:
        require(x["link"] == "https://github.com/"+x["repo"]+"/commit/"+x["current"] and
                all(re.fullmatch("[0-9a-f]{40}", x[k]) for k in ("current", "previous")), "invalid pin")
    seen = set()
    for group in lock["use"]:
        repo = group["repo"]
        require(re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+", repo) and ".." not in repo and
                re.fullmatch("[0-9a-f]{40}", group["commit"]), "source name")
        for name, sha in group["files"].items():
            path = PurePosixPath(name)
            require(re.fullmatch(r"[a-zA-Z0-9.+_/-]+", name) and path.as_posix() == name and
                    not path.is_absolute() and ".." not in path.parts and
                    re.fullmatch("[0-9a-f]{64}", sha), "untrusted path")
            seen.add((repo, name))
    require(len(seen) == 17 and lock["use"][0]["repo"] == BOARD and
            lock["use"][0]["commit"] == PIN, "supplemental inputs")
    return lock


def verify():
    files = {}
    for group in metadata()["use"]:
        root = sources.PROJECT/"refs"/group["repo"]/group["commit"]
        for name, sha in group["files"].items():
            files[name] = sources.load(root / name, sha)
    require('os_profile = "macos-27.3-26C5035r"' in files["board.toml"] and
            "XiaoMi,Xring_o1-o80-pad" in files["dts/jinghu.dts"] and
            "XiaoMi,Franklin1-o80-pad" in files["dts/jinghu.dts"], "O80 identity")
    require("Spatial audio head-tracking is not implemented." in files["porting.toml"],
            "reference audio scope changed")
    audio = files["drivers/JinghuAudio/JinghuAudio.cpp"]
    require("paToCalr[8] = { 0u, 1u, 4u, 5u, 2u, 3u, 6u, 7u }" in audio and
            "480 (10 ms)" in audio, "macOS period and calibration order")
    win = files["drivers/audio/o1audio_smartpa.h"]
    endpoints = re.findall(r'\{\s*(\d)u,\s*0x([0-9A-Fa-f]+)u,\s*O1AUDIO_PA_CS35L(4[35])_\w+,'
                           r'\s*(\d)u,\s*"([WT][UD][LR])"\s*\}', win)
    require([(int(a), int(b, 16), int(c), int(d), e) for a,b,c,d,e in endpoints] ==
            [(0, 64, 43, 3, "WUL"), (0, 65, 43, 1, "WUR"), (0, 48, 45, 3, "TUL"),
             (0, 49, 45, 1, "TUR"), (1, 66, 43, 0, "WDL"), (1, 67, 43, 2, "WDR"),
             (1, 50, 45, 0, "TDL"), (1, 51, 45, 2, "TDR")], "audio endpoint map")
    info = json.loads((sources.PROJECT/"fixtures/input/panel-timings.json").read_bytes())
    for name, block in info["variants"].items():
        raw = files[info["root"]+"/"+block["file"]]
        for key, value in (("dsi-panel-brightness-min-level", 15), ("mi,max-brightness-normal", 8191),
                           ("dsi-panel-brightness-init-level", 614)):
            require(re.findall(re.escape(key)+r"\s*=\s*<(\d+)>", raw) == [str(value)], "brightness limit")
        require(set(block["timings"]) == {"60", "90", "120"} and
                block["timings"]["60"]["te-rate"] == (120 if name == "p3" else 60), "TE mismatch")
    print("PASS", len(files), "pinned public source files, no firmware or device input")


if __name__ == "__main__":
    if sys.argv[1:]:
        raise SystemExit(2)
    verify()
