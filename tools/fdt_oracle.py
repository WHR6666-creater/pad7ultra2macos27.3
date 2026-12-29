"""Compile a separate MSVC libfdt reader and compare only generated test data."""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from fixtures.fdt.make_fixture import build_dtb, inputs, u32, u64
from tools.jinghu_fdt import SnapshotError, parse_dtb

REV = '81891f1efd3abd9b2eeba0d3ad6afc4424767351'
LIB = ROOT / 'refs/dgibson/dtc' / REV / 'libfdt'
BUILD = ROOT / 'build/fdt'
REPORT = ROOT / 'reports/fdt/libfdt.json'
HARNESS = ROOT / 'tests/native/fdt_oracle.c'
EXE = BUILD / 'fdt_oracle.exe'
MSVC = Path('C:/Program Files/Microsoft Visual Studio/2022/Community/VC/Tools/MSVC/14.41.34120')
KITS = Path('C:/Program Files (x86)/Windows Kits/10')
SDK = '10.0.22621.0'
PINNED = {
    'fdt.c': '4584a6f6ea4bf9f9578d71f9c93c430eb155ed403821ee4a7554e4066967ad1e',
    'fdt.h': 'f1762a7e8de699e4c2dde3f39b2c1bee7380e8a13017036f7096b688efa059d4',
    'fdt_check.c': 'e2ff8eefeaca7bc3499a1af4fde07cea3f8b00526c7d87acca08bc8f7a8f2b69',
    'fdt_ro.c': 'fee3147e4a21811f855e553f2e9d7dc4eadc1c51c32345c9926449f68831d117',
    'libfdt.h': '8d3dae9430681e8809f949431afda745af36c32308acae39b67fc14f0fae92e3',
    'libfdt_env.h': '687b9e736f5e5b26812dc3e01609ba3a90c902442cd6f9446030a1f093a0f911',
    'libfdt_internal.h': '8a126e8b84169b6272657f54f98e6c05ffd29e33e2eec45a9c37038f19529c93',
}


def require(test, message):
    if not test:
        raise RuntimeError(message)


def compile_reader():
    """Use only reviewed read-only libfdt units, without its build scripts."""
    require(all((LIB/fn).is_file() and sha256((LIB/fn).read_bytes()).hexdigest() == digest
                for fn, digest in PINNED.items()), 'missing_or_different_libfdt_source')
    for file in LIB.iterdir():
        require(file.name in PINNED or file.suffix.lower() != '.h', 'unreviewed_header')
    bin_dir = MSVC / 'bin/Hostx64/x64'
    compiler = bin_dir / 'cl.exe'
    require(compiler.is_file(), 'msvc_missing')
    BUILD.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k.upper() not in
           ('CL', '_CL_', 'LINK', '_LINK_', 'INCLUDE', 'LIB', 'LIBPATH')}
    env.update({
        'PATH': os.pathsep.join([str(bin_dir), str(Path(os.environ['SystemRoot'])/'System32')]),
        'TMP': str(BUILD), 'TEMP': str(BUILD),
        'INCLUDE': os.pathsep.join(map(str, [MSVC/'include', KITS/'Include'/SDK/'ucrt',
                                             KITS/'Include'/SDK/'shared', KITS/'Include'/SDK/'um'])),
        'LIB': os.pathsep.join(map(str, [MSVC/'lib/x64', KITS/'Lib'/SDK/'ucrt/x64',
                                         KITS/'Lib'/SDK/'um/x64'])),
    })
    common = [str(compiler), '/nologo', '/TC', '/std:c11', '/O2', '/MT', '/utf-8',
              '/external:I' + str(LIB), '/external:W0']
    diagnostics = Counter()
    sites = []
    for cmd in [
            [*common, '/W3', '/c', *(str(LIB/fn) for fn in PINNED if fn.endswith('.c'))],
            [*common, '/W4', '/WX', str(HARNESS), '/Fe' + EXE.name, '/link',
             '/INCREMENTAL:NO', 'fdt.obj', 'fdt_ro.obj', 'fdt_check.obj']]:
        result = subprocess.run(cmd, cwd=BUILD, env=env, capture_output=True, timeout=90)
        output = result.stdout + result.stderr
        diagnostics.update(m.decode('ascii') for m in re.findall(rb'\b(?:C|LNK)\d{4}\b', output))
        sites.extend(f'{name.decode("ascii")}:{line.decode("ascii")} {code.decode("ascii")}'
                     for name, line, code in re.findall(
                         rb'(fdt(?:_ro|_check)?\.c)\((\d+)(?:,\d+)?\):[^\n]*?\b(C\d{4})\b', output))
        if result.returncode:
            # Diagnostic output is local to the interactive terminal only.
            sys.stderr.buffer.write(output[:2048])
            raise RuntimeError('msvc_failed')
    require(set(diagnostics) <= {'C4244', 'C4267'}, 'unexpected_compiler_warning')
    return dict(diagnostics), sites


def native(blob):
    return subprocess.run([str(EXE)], cwd=BUILD, input=blob, capture_output=True, timeout=5)


def compare(blob):
    """Check order, depth, every full path, property name/value and reserve entry."""
    nodes, rsv = parse_dtb(blob)
    actual = native(blob)
    require(actual.returncode == 0, 'libfdt_rejected_fixture')
    lines = [f'R {a} {end-a}' for a, end in rsv]
    count = 0
    for path, node in nodes.items():
        depth = 0 if path == '/' else path.count('/')
        lines.append(f'N {depth} {path.encode("ascii").hex()}')
        for prop, val in node.props.items():
            lines.append(f'P {prop.encode("ascii").hex()} {val.hex()}')
            count += 1
    require(actual.stdout.decode('ascii').splitlines() == lines, 'libfdt_differential_failure')
    return dict(nodes=len(nodes), properties=count, memreserve=len(rsv))


def run_cases():
    tree, reserve, _, _ = inputs()
    blob = build_dtb(tree, reserve)
    # The fixture generator is the sole source of inputs, including negatives.
    require((ROOT/'fixtures/fdt/synthetic.dtb').read_bytes() == blob, 'regenerate_fixture')
    base = compare(blob)
    totals = Counter(base)
    rand = random.Random(20261227)
    for i in range(24):
        extra = {'/probe': {'#address-cells': u32(1), '#size-cells': u32(1), 'ranges': b''}}
        for j in range(i+1):
            extra[f'/probe/item@{j:x}'] = {
                'reg': u32(j, 1), 'data': rand.randbytes(j),
                'wide': u64(rand.randrange(1 << 64)), 'boolean': b''}
        rows = [(rand.randrange(1 << 40), 1 + rand.randrange(1 << 17)) for _ in range(i % 7)]
        totals.update(compare(build_dtb({**tree, **extra}, rows)))
    damaged = {'magic': bytes(4)+blob[4:], 'truncated': blob[:-1],
               'unaligned_structure': blob[:8]+u32(73)+blob[12:],
               'missing_end': blob.replace(u32(2, 9)+b'#address-cells\0',
                                           u32(2, 4)+b'#address-cells\0', 1)}
    for key, data in damaged.items():
        try:
            parse_dtb(data)
        except SnapshotError:
            pass
        else:
            raise RuntimeError('python_accepted_' + key)
        require(native(data).returncode == 2, 'libfdt_disagreed_' + key)
    return dict(positive_cases=25, agreed_rejections=list(damaged),
                base_fixture=base, compared=dict(totals),
                fixture_sha256=sha256(blob).hexdigest(), random_seed=20261227)


def main():
    record = dict(repo='dgibson/dtc', commit=REV, license='BSD-2-Clause',
                  kind='synthetic', scope='DTB structure and bytes only',
                  compiler='MSVC ' + MSVC.name + ' C11 x64', windows_sdk=SDK,
                  inputs_sha256=PINNED, device_verified=False)
    try:
        record['compiler_diagnostic_codes'], record['compiler_sites'] = compile_reader()
        record.update(run_cases(), status='host-verified')
    except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError) as exc:
        record.update(status='blocked', reason=str(exc) if isinstance(exc, RuntimeError)
                      else type(exc).__name__)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(record, sort_keys=True, indent=2) + '\n', encoding='utf-8',
                      newline='\n')
    print(record['status'], record.get('reason', record.get('compared')))
    return 0 if record['status'] == 'host-verified' else 2


if __name__ == '__main__':
    raise SystemExit(main())
