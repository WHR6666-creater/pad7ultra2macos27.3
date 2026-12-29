"""Build MSVC host-only Mu parser and independently verify O80 ceilings."""
from hashlib import sha1, sha256
import ctypes as c
import json
import random
import re
import subprocess

if __package__:
    from . import mu_dynamic as sim
else:
    import mu_dynamic as sim
from tools import source_memory as source
from tools import jinghu_memory as m

ROOT = sim.ROOT
BUILD = ROOT / "build/mu_dynamic"
HEADER = "Silicon/Xring/O1Pkg/Include/O1DynamicRam.h"
SMBIOS = "Platforms/Xiaomi/jinghuPkg/Library/SmBiosTableLib/SmBiosTableLib.c"
MU_REVIEW = {
    SMBIOS: "fa715d261adebcbb08f9614457b99aa177ab5ff498700fee0f32dbeef8f25ec3",
    HEADER: "46ec3d2471bb413e69e8efb176585ae523a9cb552d597b4b6dc1009f1c75f319",
    source.MAP: "c382bdbd1e1c9bf5d31b3b316b430c32346ed2ec85e9755ea8fdc38d785df3aa",
}
U = c.c_uint64
Byte = c.c_uint8


class Pair(c.Structure):
    _fields_ = [("begin", U), ("end", U)]


class Policy(c.Structure):
    _fields_ = [("bank", Pair*3), ("main_start", U)]


class Span(c.Structure):
    _fields_ = [("begin", U), ("end", U), ("kind", c.c_uint32)]


def locked(slug, commit, reviewed):
    path = ROOT / "reports/refresh-20261229" / (slug.replace("/", "--")+"--"+commit[:12]+".json")
    row = json.loads(path.read_text("utf8"))
    m.need(row["resolved_sha"] == commit and row["slug"] == slug and row["source_obtained"],
           "E_NEW_REVISION")
    result = {}
    for name, digest in reviewed.items():
        blob = (ROOT / "refs" / slug / commit / name).read_bytes()
        oid = sha1(b"blob " + str(len(blob)).encode() + b"\0" + blob).hexdigest()
        m.need(oid == row["blob_ids"][name] and sha256(blob).hexdigest() == row["files"][name]
               == digest, "E_NEW_BLOB")
        result[name] = blob.decode("utf-8-sig")
    return result


def checked_header(p):
    src = locked(source.MU, sim.MU, MU_REVIEW)
    banks, cut, table = source.parse_mu(src[source.MAP])
    old = json.loads((ROOT / "reports/memory/source-delta.json").read_text("utf8"))
    def comparable(rows):
        return [{k: v for k, v in r.items() if k != "line"} for r in rows]
    m.need(tuple(banks[k] for k in m.BANKS) == p["banks"] and cut == old["bank2_cut_from_comment"]
           and comparable(table) == comparable(old["descriptor_table"]), "E_STATIC_DRIFT")
    m.need("gMemoryDescriptor[Idx].Length = Bank1End - O1_MAIN_RAM_START_ADDR;" in src[source.MAP]
           and "O1DetectAndPublishDynamicRam (0x2FFFFE000ULL, 12ULL * SIZE_1GB);" in src[source.MAP],
           "E_MAP_DRIFT")
    # Metadata only. Type19 uses an inclusive KiB endpoint and the total capacity
    # as one span at Bank1. It is neither the FDT physical map nor authorization.
    smbios = src[SMBIOS]
    base = int(re.search(r"#define\s+JINGHU_BANK1_BASE\s+(0x[\da-fA-F]+)ULL", smbios)[1], 16)
    m.need(base == p["banks"][1][0] and "O1GetDetectedTotalRamBytes" in smbios and
           "JINGHU_BANK1_BASE / SIZE_1KB" in smbios and
           "(JINGHU_BANK1_BASE + PhysicalRamBytes - 1ULL) / SIZE_1KB" in smbios, "E_TYPE19_DRIFT")
    inventory = sim.inventory(p["banks"])
    kib_end = (base+inventory["declared_bytes"]-1)//1024
    type19 = [(base//1024*1024, (kib_end+1)*1024)]
    extra = m.subtract(type19, p["banks"])
    missing = m.subtract(p["banks"], type19)
    m.need(m.total(extra) == m.total(missing) == 4*sim.G and
           missing == [p["banks"][0], p["banks"][2]], "E_TYPE19_DIFF")
    inventory.update(type19_synthetic_12g=m.encoded(type19), type19_only=m.encoded(extra),
                     absent_from_type19=m.encoded(missing), type19_authoritative=False)
    header = src[HEADER].replace("\r\n", "\n")
    constants = {k: int(v, 16) for k, v in re.findall(r"#define\s+(O1_\w+)\s+(0x[\da-fA-F]+)ULL", header)}
    m.need(constants["O1_MAIN_RAM_START_ADDR"] == p["main"]
           and constants["O1_BANK1_BASE_ADDR"] == banks["Bank1"][0]
           and constants["O1_BANK1_TAIL_GUARD_BYTES"] == sim.GUARD
           and constants["O1_RAM_HANDOFF_MAGIC_VAL"].to_bytes(8, "little") == b"ODYNRAM1",
           "E_HEADER_DRIFT")
    prefix, marker, _ = header.partition("static inline\nUINT64\nO1DetectAndPublishDynamicRam (")
    helpers = re.findall(r"static inline\n\w+\n(\w+) \(", prefix)
    m.need(marker and helpers == ["O1ReadBe32", "O1ReadBe64", "O1StrEq", "O1StrStartsWith",
                                 "O1ParseRamFromFdt"]
           and not any(x in prefix for x in ("volatile", "UINTN", "__asm__", "#include")),
           "E_HEADER_BOUNDARY")
    subset = (prefix + "#endif /* O1_DYNAMIC_RAM_H_ */\n").encode("utf8")
    BUILD.mkdir(exist_ok=True, parents=True)
    (BUILD / "MuParserOnly.h").write_bytes(subset)
    return dict(slug=source.MU, sha=sim.MU, files=MU_REVIEW, compiled_functions=helpers,
                subset_sha256=sha256(subset).hexdigest(), unchanged_static_rows=len(table),
                bank2_cut_comment_only=hex(cut), guard_bytes=sim.GUARD, inventory=inventory)


def build():
    subprocess.run(["cmd.exe", "/d", "/c", r"tools\mu_dynamic_build.cmd"],
                   cwd=ROOT, check=True, timeout=90)
    dll = c.CDLL(str(BUILD / "mu_dynamic.dll"))
    dll.mu_dynamic_oracle.argtypes = [c.POINTER(Byte), c.c_size_t, c.POINTER(U)]
    dll.mu_dynamic_oracle.restype = c.c_int
    dll.jh_dynamic_validate.argtypes = [
        c.POINTER(Policy), c.POINTER(Pair), c.POINTER(Pair), c.c_size_t,
        c.POINTER(Byte), c.c_size_t, c.c_uint32, c.c_uint32, c.POINTER(U)]
    dll.jh_dynamic_validate.restype = c.c_int
    dll.jh_plan.argtypes = [c.POINTER(Span), c.c_size_t, c.c_uint32,
                            c.POINTER(Span), c.c_size_t, c.POINTER(c.c_size_t)]
    dll.jh_plan.restype = c.c_int
    return dll


def oracle(dll, p, data):
    """Only structurally validated, internally generated test trees reach Mu."""
    dtb, efi, meta = data
    m.need(meta.get("kind") == "synthetic" and meta.get("dynamic_revision") == sim.MU
           and sha256(dtb).hexdigest() == meta["dtb"]["sha256"], "E_ORACLE_SOURCE")
    shape = sim.geometry(p, dtb)
    out = (U*3)()
    ok = dll.mu_dynamic_oracle((Byte*len(dtb)).from_buffer_copy(dtb), len(dtb), out)
    m.need(ok == 1 and tuple(out) == shape["values"], "E_MU_DIFFERENTIAL")
    return shape, tuple(out)


def pairs(ranges):
    return (Pair*len(ranges))(*(Pair(a, b) for a, b in ranges))


def validate(dll, p, shape, wire, page, *, checks=7, expect=0):
    out = U(777)
    bound = Policy(pairs(p["banks"]), p["main"])
    rc = dll.jh_dynamic_validate(c.byref(bound), pairs(shape["banks"]), pairs(shape["fixed"]),
                                 len(shape["fixed"]), (Byte*len(wire)).from_buffer_copy(wire),
                                 len(wire), checks, page, c.byref(out))
    m.need(rc == expect and out.value == (0 if rc else (shape["values"][0] & -page)),
           "E_C_HANDOFF")
    return out.value


def sweep(dll, snap, page, expected):
    items = [Span(*m.interval(r), m.BANKS.index(r["bank"])) for r in snap["ram"]]
    items += [Span(*m.interval(r), 3) for r in snap["windows"]]
    items += [Span(*m.interval(r), 5) for r in snap["exclude"]]
    out = (Span*128)()
    count = c.c_size_t()
    rc = dll.jh_plan((Span*len(items))(*items), len(items), page, out, len(out), c.byref(count))
    m.need(rc == 0 and 0 < count.value <= len(out), "E_SWEEP_FAILED")
    actual = [(r.begin, r.end, r.kind) for r in out[:count.value]]
    wanted = sorted((*m.interval(r), k) for k, bank in enumerate(m.BANKS)
                    for r in expected["banks"][bank]["ranges"])
    m.need(actual == wanted and all(k != 2 for _, _, k in actual), "E_SWEEP_DIFFERENTIAL")


def compare(dll, p, data):
    shape, values = oracle(dll, p, data)
    obs = sim.observation(p, *data)
    obs["wire"] = sim.HANDOFF.pack(b"ODYNRAM1", *values)
    _, snap = sim.validated(p, data, obs)
    result = sim.evaluate(p, data, obs)
    m.need(result["status"] == "synthetic-only", "E_COMPARE")
    for page in m.PAGES:
        cap = validate(dll, p, shape, obs["wire"], page)
        sweep(dll, sim.clipped(p, snap, cap), page, result["pages"][str(page)])
    return dict(raw_bank1_bytes=values[2], total_ram_bytes=values[1], mu_end=hex(values[0]),
                dtb_sha256=obs["dtb_sha256"], efi_sha256=obs["efi_sha256"])


def reject_metadata(dll, p):
    """Disagreement tests are confined to the independent verifier."""
    data = sim.fixture(p, {"name": "binding"})
    shape = sim.geometry(p, data[0])
    wire = sim.observation(p, *data)["wire"]
    for mask in range(7):
        validate(dll, p, shape, wire, 4096, checks=mask, expect=2)
    for i in range(4):
        altered = bytearray(wire)
        altered[i*8+2] ^= 1
        validate(dll, p, shape, altered, 4096, expect=5)
    reordered = dict(shape, banks=tuple(reversed(shape["banks"])))
    validate(dll, p, reordered, wire, 4096, expect=3)
    expanded = list(shape["banks"])
    expanded[1] = (expanded[1][0], expanded[1][1]+sim.G)
    validate(dll, p, dict(shape, banks=expanded), wire, 16384, expect=3)
    return 13


def native_report():
    p = sim.policy()
    evidence = checked_header(p)
    dll = build()
    samples = {case["name"]: compare(dll, p, sim.fixture(p, case)) for case in sim.cases()}
    rng = random.Random(80512)
    # Non-overlapping, 4 KiB-aligned physical reservations, 1-4 per generated tree.
    count = 128
    for i in range(count):
        offsets = rng.sample(range(4, 26), rng.randint(1, 4))
        held = [(n*256*sim.M + rng.randrange(16)*4096, rng.randint(1, 16)*sim.M) for n in offsets]
        case = dict(name="sweep-"+str(i), from_bank1_end=held,
                    low_memreserve=bool(i & 1), runtime=bool(i & 2),
                    main_memreserve=bool(i & 4), dma=bool(i & 8))
        compare(dll, p, sim.fixture(p, case))
    negatives = reject_metadata(dll, p)
    if __package__:
        from . import mu_dynamic_reference as reference
    else:
        import mu_dynamic_reference as reference
    public = reference.reconcile(p, dll, locked, oracle, validate)
    return dict(status="host-verified", scope="synthetic-only", device_verified=False, xnu_owned_bytes=None,
                runtime_free_bytes=None, handoff_candidate_bytes=None, authorized_increment_bytes=0,
                source=evidence, compiler="MSVC x64 C11 /W4 /WX", samples=samples,
                legal_random_trees=count, random_seed=80512, page_differentials=2*(count+len(samples)),
                independent_binding_rejections=negatives, public=public)


if __name__ == "__main__":
    sim.save("native.json", m.blocked("incomplete"))
    report = native_report()
    sim.save("native.json", report)
    print("MSVC host-only: named", len(report["samples"]), "random", report["legal_random_trees"],
          "page checks", report["page_differentials"], "public", report["public"]["status"])
