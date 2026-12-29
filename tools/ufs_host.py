"""Host-only build and differential replay for the O80 read-only request model."""
import ctypes as c
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import struct
import subprocess
import sys

if __package__:
    from .ufs_replay import BLOCK, RamVolume
else:
    from ufs_replay import BLOCK, RamVolume

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build/storage'
REPORT = ROOT / 'reports/storage/native.json'
DRIVER = ROOT / 'drivers/storage/JinghuUfs.c'
ADAPTER = ROOT / 'tests/test_ufs_compare.c'
MU_REV = '4dccb88119fe24788c847506da57f095996b7e79'
MU = (ROOT / 'refs/ayyy7128/Mu-XringO1' / MU_REV /
      'Silicon/Xring/O1Pkg/Drivers/O1UfsDxe/O1UfsTransport.h')
MU_HASH = 'd9f20498bdbd76fd8f578308e8ddbf404413a277626e414127671c809dad3d6d'
SEED = 71280512
U64, U32, U8 = c.c_uint64, c.c_uint32, c.c_uint8
P = c.POINTER


def fields(names, typ):
    return [(name, typ) for name in names.split()]


class Span(c.Structure):
    _fields_ = fields('start end', U64)


class Evidence(c.Structure):
    _fields_ = (fields('session capacity_session slice_session dma_session', U64)
                + fields('slice allowed scratch', Span)
                + fields('flags lun slice_lun bank address_bits queue_mode', U32)
                + [('capacity16', U8*32)])


class Request(c.Structure):
    _fields_ = fields('session token relative_lba blocks buffer_bytes', U64) + fields(
        'direction lun', U32)


class Plan(c.Structure):
    _fields_ = fields('token ordinal base_lba total completed scratch', U64) + fields(
        'state lun limit pending tag', U32)


class Chunk(c.Structure):
    _fields_ = fields('token ordinal output_offset', U64) + [
        ('byte_count', U32), ('upiu', U8*32), ('prdt', U8*16)]


class Reply(c.Structure):
    _fields_ = fields('token ordinal', U64) + fields(
        'received ocs guards_intact finished', U32) + [('response', U8*32)]


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def compile_lib(src, name, symbols, mu=False, checks=None):
    BUILD.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TMP=str(BUILD), TEMP=str(BUILD))
    if os.name == 'nt':
        vs = Path('C:/Program Files/Microsoft Visual Studio/2022/Community/VC/Tools/MSVC/14.41.34120')
        sdk = Path('C:/Program Files (x86)/Windows Kits/10')
        inc, lib = sdk/'Include/10.0.22621.0', sdk/'Lib/10.0.22621.0'
        tools = vs/'bin/Hostx64/x64'
        for var in ('CL', '_CL_', 'LINK', '_LINK_', 'LIBPATH'):
            env.pop(var, None)
        env['PATH'] = str(tools) + os.pathsep + str(Path(os.environ['SystemRoot'])/'System32')
        env['INCLUDE'] = os.pathsep.join(map(str, [vs/'include', inc/'ucrt', inc/'shared', inc/'um']))
        env['LIB'] = os.pathsep.join(map(str, [vs/'lib/x64', lib/'ucrt/x64', lib/'um/x64']))
        if checks is not None:
            for arch, opts, machine in [('x64', ['/analyze'], 0x8664), ('x86', [], 0x14c)]:
                cc = tools.parent/arch/'cl.exe'
                key = 'x64_static_analysis' if arch == 'x64' else 'x86_compile_only'
                if not cc.is_file():
                    checks[key] = 'skipped_compiler_missing'
                    continue
                obj = BUILD/('checked_' + arch + '.obj')
                proc = subprocess.run([str(cc), '/nologo', '/std:c11', '/W4', '/WX',
                                       '/c', *opts, '/Fo'+obj.name, str(src)],
                                      cwd=BUILD, env=env, capture_output=True, timeout=90)
                if proc.returncode:
                    sys.stderr.buffer.write((proc.stdout + proc.stderr)[:2000])
                    raise RuntimeError('failed_' + key)
                require(struct.unpack_from('<H', obj.read_bytes())[0] == machine, 'coff_machine')
                checks[key] = 'passed'
        path = BUILD/(name+'.dll')
        cmd = [str(tools/'cl.exe'), '/nologo', '/std:c11', '/O2', '/MT', '/W4', '/WX', '/LD']
        if mu:
            cmd += ['/I'+str(MU.parent)]
        cmd += [str(src), '/link', '/INCREMENTAL:NO', '/OUT:'+path.name]
        cmd.extend('/EXPORT:'+sym for sym in symbols)
    else:
        path = BUILD/(name+'.so')
        cmd = ['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2', '-fPIC', '-shared']
        if mu:
            cmd += ['-I', str(MU.parent)]
        cmd += [str(src), '-o', str(path)]
    proc = subprocess.run(cmd, cwd=BUILD, env=env, capture_output=True, timeout=90)
    if proc.returncode:
        sys.stderr.buffer.write((proc.stdout + proc.stderr)[:2000])
        raise RuntimeError('build_failed_' + name)
    return c.CDLL(str(path))


def build():
    checks = {}
    native = compile_lib(DRIVER, 'jinghu_ufs', ['jh_ufs_open', 'jh_ufs_next', 'jh_ufs_complete'],
                         checks=checks)
    native.jh_ufs_open.argtypes = [P(Plan), P(Request), P(Evidence), P(Span), U32]
    native.jh_ufs_next.argtypes = [P(Plan), P(Chunk)]
    native.jh_ufs_complete.argtypes = [P(Plan), P(Reply)]
    oracle = None
    if MU.is_file():
        require(sha256(MU.read_bytes()).hexdigest() == MU_HASH, 'reference_digest_mismatch')
        require(not any((MU.parent/k).exists() for k in ('stddef.h', 'stdint.h', 'string.h')),
                'unexpected_reference_headers')
        oracle = compile_lib(ADAPTER, 'mu_compare', ['jh_mu_compare'], mu=True)
        oracle.jh_mu_compare.argtypes = [
            P(U8), U8, U8, U64, U32, U64, P(U8), P(U8), P(U8)]
    return native, oracle, checks


def fixture(lun=1, pages=16, count=37, pos=0, dma=0x700000, last=511, token=1):
    """All values below describe miniature synthetic data, never an O80 layout."""
    ev = Evidence()
    ev.session = ev.capacity_session = ev.slice_session = ev.dma_session = 77
    ev.slice = Span(20, 420)
    ev.scratch = Span(dma, dma+pages*BLOCK)
    ev.allowed = Span(dma-BLOCK, dma+(pages+1)*BLOCK)
    ev.flags, ev.lun, ev.slice_lun, ev.bank = 255, lun, lun, 0xB0 if dma < 2**32 else 0xB1
    ev.address_bits = 32 if dma < 2**32 else 64
    ev.queue_mode = 1
    ev.capacity16[:] = struct.pack('>QI20x', last, BLOCK)
    return ev, Request(77, token, pos, count, count*BLOCK, 1, lun)


def success(chunk):
    reply = Reply(chunk.token, chunk.ordinal, chunk.byte_count, 0, 1, 1)
    reply.response[:4] = bytes([0x21, 0, chunk.upiu[2], chunk.upiu[3]])
    return reply


def transfer(dll, oracle, ev, req, image):
    volume = RamVolume(image, ev.lun, ev.slice.start, ev.slice.end, ev.scratch.start,
                       ev.scratch.end-ev.scratch.start) if image is not None else None
    output = bytearray()
    plan = Plan()
    require(dll.jh_ufs_open(plan, req, ev, None, 0) == 0, 'plan_rejected')
    done = chunks = 0
    sizes = []
    limit = (ev.scratch.end-ev.scratch.start)//BLOCK
    while done < req.blocks:
        chunk = Chunk()
        require(dll.jh_ufs_next(plan, chunk) == 0, 'chunk_missing')
        require(dll.jh_ufs_next(plan, Chunk()) == -6, 'second_inflight_allowed')
        count = min(limit, req.blocks-done)
        lba = ev.slice.start + req.relative_lba + done
        tag = 1 + chunks % 255
        expected = struct.pack('>BBBB8xI2BIxH7x', 1, 0x40, req.lun, tag,
                               count*BLOCK, 0x28, 0, lba, count)
        require(bytes(chunk.upiu) == expected and chunk.byte_count == count*BLOCK
                and chunk.output_offset == done*BLOCK and chunk.token == req.token
                and chunk.ordinal == chunks+1, 'wire_command_or_cursor')
        require(bytes(chunk.prdt) == struct.pack('<QII', ev.scratch.start, 0, count*BLOCK-1),
                'wire_prdt')
        reply = success(chunk)
        if volume:
            rsp, payload = volume.serve(bytes(chunk.upiu), bytes(chunk.prdt))
            reply.response[:] = rsp
            reply.received = len(payload)
        if oracle:
            require(oracle.jh_mu_compare(ev.capacity16, req.lun, tag, lba, count,
                    ev.scratch.start, chunk.upiu, chunk.prdt, reply.response) == 0,
                    'mu_descriptor_disagreement')
        require(dll.jh_ufs_complete(plan, reply) == 0, 'completion_rejected')
        if volume:
            output.extend(payload)
        done += count
        chunks += 1
        sizes.append(count)
    require(dll.jh_ufs_next(plan, Chunk()) == 1 and plan.completed == req.blocks, 'bad_end')
    require(dll.jh_ufs_complete(plan, Reply()) == -6, 'double_completion')
    if volume:
        start = (ev.slice.start + req.relative_lba)*BLOCK
        require(output == image[start:start+req.buffer_bytes], 'memory_payload')
    return sizes


def deny_cases(dll):
    cases = 0

    def rejected(code, ev, req, reserved=None, count=0):
        nonlocal cases
        plan = Plan()
        actual = dll.jh_ufs_open(plan, req, ev, reserved, count)
        require(actual == code and bytes(plan) == bytes(Plan()), 'invalid_request_accepted')
        cases += 1

    for direction in [0, *range(2, 256), 0xffffffff]:
        _, req = fixture()
        req.direction = direction
        rejected(-1, None, req)  # no evidence needed to reject a write
    for bit in range(8):
        ev, req = fixture()
        ev.flags ^= 1 << bit
        rejected(-2, ev, req)
    for lun in [4, 127, 128, 176, 196, 255, 0xffffffff]:
        rejected(-2, *fixture(lun=lun))
    for name in ('session', 'capacity_session', 'slice_session', 'dma_session',
                 'lun', 'slice_lun', 'queue_mode'):
        ev, req = fixture()
        setattr(ev, name, 2)
        rejected(-2, ev, req)
    for key in ('session', 'token'):
        ev, req = fixture()
        setattr(req, key, 0)
        rejected(-2, ev, req)
    for last in [0, 7, 2**32, 2**64-1]:
        rejected(-3, *fixture(last=last))
    for size in [0, 512, 4097, 65536]:
        ev, req = fixture()
        ev.capacity16[:] = struct.pack('>QI20x', 511, size)
        rejected(-3, ev, req)
    for a, b in [(0, 420), (1, 512), (20, 20), (30, 29), (0, 0), (1, 2**64-1)]:
        ev, req = fixture()
        ev.slice = Span(a, b)
        rejected(-4, ev, req)
    for pos, count in [(400, 1), (399, 2), (0, 0), (2**64-1, 1), (1, 2**64-1)]:
        rejected(-4, *fixture(pos=pos, count=count))
    for length in [0, 1, BLOCK*37-1, BLOCK*37+1, 2**64-1]:
        ev, req = fixture()
        req.buffer_bytes = length
        rejected(-4, ev, req)
    for k, value in [('bank', 0), ('bank', 2), ('address_bits', 40), ('address_bits', 0)]:
        ev, req = fixture()
        setattr(ev, k, value)
        rejected(-5, ev, req)
    for n in [0, 17]:
        rejected(-5, *fixture(pages=n))
    for base in [0, 1, 0x700080, 2**32-16*BLOCK, 2**64-16*BLOCK]:
        rejected(-5, *fixture(dma=base))
    ev, req = fixture(dma=1 << 32)
    ev.address_bits = 32
    rejected(-5, ev, req)
    ev, req = fixture()
    ev.allowed.start += 1
    rejected(-5, ev, req)
    ev, req = fixture()
    ev.allowed.end -= 1
    rejected(-5, ev, req)
    ev, req = fixture()
    ev.scratch.end -= 1
    rejected(-5, ev, req)
    ev, req = fixture()
    for a in (ev.allowed.start, ev.scratch.start+3, ev.allowed.end-1):
        rejected(-5, ev, req, Span(a, a+1), 1)
    rejected(-5, ev, req, Span(10, 10), 1)
    rejected(-5, ev, req, None, 1)
    rejected(-5, ev, req, None, 65)
    cuts = (Span*2)(Span(0, ev.allowed.start), Span(ev.allowed.end, 2**64-1))
    require(dll.jh_ufs_open(Plan(), req, ev, cuts, 2) == 0, 'adjacent_reserved_rejected')
    return cases


def fault_cases(dll):
    """No simulated response can advance a failed or already completed request."""
    cases = 0
    for fault in [*range(256), 'token', 'ordinal', 'received', 'ocs', 'guards_intact',
                  'finished', 'missing', 'tag_wrap', 'lun_wrap', 'zero_tag', 'bad_plan',
                  'short_nonlast', 'mismatched_ordinal', 'double_zero_token']:
        ev, req = fixture()
        p, chunk = Plan(), Chunk()
        require(dll.jh_ufs_open(p, req, ev, None, 0) == 0, 'fault_setup')
        require(dll.jh_ufs_complete(p, Reply()) == -6, 'unsolicited_completion')
        require(dll.jh_ufs_next(p, chunk) == 0, 'fault_first')
        require(dll.jh_ufs_complete(p, success(chunk)) == 0, 'fault_first_completion')
        require(dll.jh_ufs_next(p, chunk) == 0, 'fault_second')
        reply = success(chunk)
        if type(fault) is int:
            reply.response[fault // 8] ^= 1 << (fault % 8)
        elif fault == 'tag_wrap':
            p.tag += 256
        elif fault == 'lun_wrap':
            p.lun += 256
        elif fault == 'zero_tag':
            p.tag = reply.response[3] = 0
        elif fault == 'bad_plan':
            p.limit = 0
        elif fault == 'short_nonlast':
            p.pending -= 1
            reply.received -= BLOCK
        elif fault == 'mismatched_ordinal':
            reply.ordinal = p.ordinal = 7
        elif fault == 'double_zero_token':
            p.token = reply.token = 0
        elif fault == 'missing':
            reply = None
        else:
            setattr(reply, fault, getattr(reply, fault) ^ 1)
        require(dll.jh_ufs_complete(p, reply) == -7 and p.completed == 16, 'completion_accepted')
        require(dll.jh_ufs_next(p, chunk) == -7 and dll.jh_ufs_complete(p, success(chunk)) == -7
                and dll.jh_ufs_open(p, req, ev, None, 0) == -6, 'quarantine_lost')
        cases += 1
    return cases


def run():
    dll, oracle, checks = build()
    randomizer = random.Random(SEED)
    image = randomizer.randbytes(512*BLOCK)
    original = sha256(image).hexdigest()
    sample = transfer(dll, oracle, *fixture(), image)
    require(sample == [16, 16, 5], 'sample_split')
    counts = len(sample)
    # Single-page scratch forces a tag wrap without reusing a software ordinal.
    tags = transfer(dll, oracle, *fixture(count=300, pages=1), image)
    require(tags == [1]*300, 'tag_wrap')
    counts += len(tags)
    for i in range(256):
        pos = randomizer.randrange(400)
        count = randomizer.randint(1, 400-pos)
        pages = randomizer.randint(1, 16)
        dma = 0x100020000 if i % 2 else 0x700000
        counts += len(transfer(dll, oracle, *fixture(i % 4, pages, count, pos, dma, token=i+2),
                               image))
    # Exercise the edge of READ(10) without allocating a multi-terabyte array.
    ev, req = fixture(last=2**32-1, count=17, dma=2**32-17*BLOCK)
    ev.slice = Span(2**32-18, 2**32-1)
    counts += len(transfer(dll, oracle, ev, req, None))
    require(original == sha256(image).hexdigest(), 'image_modified')
    return dict(status='host-verified', kind='synthetic', device_verified=False, seed=SEED,
                compiler_checks=checks, memory_replays=258, address_only_cases=1, chunks=counts, sample_chunks=sample,
                rejected_requests=deny_cases(dll), quarantined_faults=fault_cases(dll),
                backing='immutable Python bytes', image_unchanged=True,
                compiler='MSVC 14.41.34120 /std:c11 /W4 /WX x64' if os.name=='nt'
                         else 'cc -std=c11 -Wall -Wextra -Werror',
                mu_reference=dict(commit=MU_REV, header_sha256=MU_HASH,
                                  license='BSD-2-Clause-Patent',
                                  status='host-verified' if oracle else 'skipped_missing_source',
                                  matched_chunks=counts if oracle else 0),
                sources_sha256={str(f.relative_to(ROOT).as_posix()): sha256(f.read_bytes()).hexdigest()
                                for f in (DRIVER, DRIVER.with_suffix('.h'), ADAPTER, Path(__file__).resolve(),
                                          ROOT/'tools/ufs_replay.py')},
                blocked=['O80 normal-LUN identity, media geometry and read scope',
                         'queue ownership, controller DMA reachability, IOMMU and cache contract',
                         '26C62 IOKit ABI and hardware validation'])


def main():
    try:
        record = run()
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
        record = dict(status='blocked', device_verified=False,
                      reason=str(exc) if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(record, sort_keys=True, indent=2) + '\n', encoding='utf-8',
                      newline='\n')
    print(record['status'], record.get('reason', record.get('chunks')))
    return 0 if record['status'] == 'host-verified' else 2


if __name__ == '__main__':
    raise SystemExit(main())
