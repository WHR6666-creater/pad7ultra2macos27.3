"""Local Mach-O input adapter for the limited arithmetic replay. No external images or raw-code mode."""

import struct
from collections import Counter

if __package__:
    from . import arm_objects as arm, arm_integer as integer, host_board as host
else:
    import arm_objects as arm, arm_integer as integer, host_board as host

guard = integer.guard
LABELS = {
    "Span": ["jh_span_bound"],
    "Gop": ["jh_gop_validate"],
    "Dynamic": ["jh_dynamic_validate"],
    "Memory": ["jh_plan"],
    "Pps": ["jh_power_decode", "jh_pps_check", "jh_contract_check", "jh_fixed5_overlap"],
    "Platform": ["jh_platform_check", "jh_log_read"],
    "Ufs": ["jh_ufs_open", "jh_ufs_next", "jh_ufs_complete"],
    "Scan": ["jh_scan_series"],
}
# Only integer routines with no external imports. Non-leaf entries that
# require authenticated call frames are excluded, never patched or stubbed.
LIMITED = {"Ufs", "Dynamic"}
LOCAL = {"Ufs": "_dma_valid", "Dynamic": "_read_le64", "Pps": "_jh_pps_check"}


def sections(raw):
    off = 32
    count = struct.unpack_from("<I", raw, 16)[0]
    segments = []
    syms = None
    for _ in range(count):
        kind, size = struct.unpack_from("<II", raw, off)
        if kind == 0x19:
            n = struct.unpack_from("<I", raw, off + 64)[0]
            for i in range(n):
                segments.append(struct.unpack_from("<16s16sQQ8I", raw, off + 72 + i * 80))
        if kind == 2:
            syms = struct.unpack_from("<IIII", raw, off + 8)
        off += size
    guard(len(segments) == 1 and syms is not None, "sole_section")
    section, container, va, size, pos, align, rel, nrel, attrs, *_ = segments[0]
    guard(
        section.rstrip(b"\0") == b"__text"
        and container.rstrip(b"\0") == b"__TEXT"
        and va == 0
        and 0 < size <= 32768
        and size % 4 == 0
        and align >= 2
        and attrs & 0x80000000,
        "text",
    )
    return list(struct.unpack_from("<" + "I" * (size // 4), raw, pos)), rel, nrel, syms


class Program:
    def __init__(self, arch, label, reference):
        guard(
            label in LABELS and arch in arm.PROFILE and (arch == "arm64" or label not in LIMITED),
            "not_in_scope",
        )
        file = arm.BUILD / arch / ("Jinghu" + label + ".o")
        raw = file.read_bytes()
        manifest = arm.parse_object(raw, arch)
        guard(
            manifest["sha256"] == reference["sha256"]
            and not manifest["imports"]
            and sorted("_" + k for k in LABELS[label]) == manifest["defined"],
            "object_contract",
        )
        words, rel, nrel, sym = sections(raw)
        self.words = tuple(words)
        self.digest = manifest["sha256"]
        self.label = label
        self.arch = arch
        self.covered = set()
        self.calls = self.steps = 0
        self.symbols = {}
        self.local = {}
        offset, count, base, length = sym
        indexes = {}
        for i in range(count):
            sid, k, sec, desc, value = struct.unpack_from("<IBBHQ", raw, offset + 16 * i)
            end = raw.find(b"\0", base + sid, base + length)
            guard(0 <= sid < length and end >= base + sid, "relocation_name")
            name = raw[base + sid : end].decode("ascii")
            guard(
                k in (14, 15)
                and sec == 1
                and desc == 0
                and value % 4 == 0
                and 0 <= value < 4 * len(words),
                "local_symbol",
            )
            indexes[i] = (name, value)
            if k == 15:
                self.symbols[name[1:]] = value
        for i in range(nrel):
            here, spec = struct.unpack_from("<II", raw, rel + 8 * i)
            index = spec & 0xFFFFFF
            guard(
                spec >> 24 == 0x2D
                and index in indexes
                and here % 4 == 0
                and here < 4 * len(words)
                and here not in self.local,
                "local_branch",
            )
            name, target = indexes[index]
            guard(
                name == LOCAL.get(label) and words[here // 4] in (0x14000000, 0x94000000),
                "unexpected_branch",
            )
            self.local[here] = target
        guard(nrel == {"Dynamic": 4, "Pps": 1, "Ufs": 1}.get(label, 0), "branch_count")
        guard(
            not any(
                (w & 0xFF000000 in (0xD4000000, 0xD5000000, 0xD6000000)) and w != 0xD65F03C0
                for w in words
            ),
            "non_integer_control",
        )


class Board:
    def __init__(self, arch, rows):
        self.images = {}
        self.by_name = {}
        self.counts = Counter()
        for key in LABELS:
            if arch != "arm64" and key in LIMITED:
                continue
            image = Program(arch, key, rows["Jinghu" + key + ".o"])
            self.images[key] = image
            self.by_name.update({k: image for k in image.symbols})

    def call(self, name, *args):
        guard(name in self.by_name, "unknown_function")
        item = self.by_name[name]
        fn = integer.IntegerRun(item, item.symbols[name], args)
        try:
            result = fn.run()
        except (ValueError, IndexError) as exc:
            raise ValueError(
                f"{item.arch}.{name} step {fn.steps}, local PC {fn.pc-4}: {exc}"
            ) from None
        self.counts[name] += 1
        return result

    def summary(self):
        guard(set(self.counts) == set(self.by_name), "coverage")
        return dict(
            calls=dict(sorted(self.counts.items())),
            total=sum(self.counts.values()),
            instruction_steps=sum(image.steps for image in self.images.values()),
            objects={
                key: dict(
                    sha256=image.digest,
                    words=len(image.words),
                    visited_words=len(image.covered),
                    local_branches=len(image.local),
                    calls=image.calls,
                )
                for key, image in self.images.items()
            },
        )


def verified():
    host.verify_artifacts()
    report = host.r.parse_json((arm.REPORT / "build.json").read_bytes())
    return [Board(item["arch"], item["objects"]) for item in report["targets"]]
