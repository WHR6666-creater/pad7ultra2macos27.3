"""AArch64 Apple freestanding C analyzer. Does not link, supply an SDK or access a device."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

if __package__:
    from .input_native import BUILD, ROOT, SOURCES
else:
    from input_native import BUILD, ROOT, SOURCES

SHIM = """#ifndef JH_ANALYZER_TYPES_ONLY
#define JH_ANALYZER_TYPES_ONLY
#if !defined(__aarch64__) || !defined(__APPLE__) || __SIZEOF_POINTER__ != 8
#error unexpected target
#endif
typedef __INT16_TYPE__ int16_t;
typedef __INT32_TYPE__ int32_t;
typedef __INT64_TYPE__ int64_t;
typedef __UINT8_TYPE__ uint8_t;
typedef __UINT16_TYPE__ uint16_t;
typedef __UINT32_TYPE__ uint32_t;
typedef __UINT64_TYPE__ uint64_t;
#define UINT16_MAX __UINT16_MAX__
#define UINT32_MAX __UINT32_MAX__
#define UINT64_MAX __UINT64_MAX__
#define INT64_MAX __INT64_MAX__
#endif
"""
CHECKS = ("-*,clang-analyzer-core.*,clang-analyzer-deadcode.*,clang-analyzer-unix.*,"
          "clang-analyzer-security.*,bugprone-sizeof-expression,bugprone-integer-division,"
          "bugprone-signed-char-misuse")
FLAGS = ["-std=c11", "-target", "arm64-apple-darwin", "-ffreestanding", "-nostdinc",
         "-Ibuild/input/headers", "-Wall", "-Wextra", "-Wconversion", "-Werror"]


def main():
    report = ROOT / "reports/input/analyzer.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text('{"status":"blocked","reason":"analysis_incomplete"}\n', encoding="utf-8")
    tidy = shutil.which("clang-tidy")
    if not tidy and os.name == "nt":
        path = Path(os.environ["ProgramFiles"]) / (
            "Microsoft Visual Studio/2022/Community/VC/Tools/Llvm/x64/bin/clang-tidy.exe")
        if path.is_file():
            tidy = str(path)
    if not tidy:
        raise SystemExit("clang-tidy unavailable")
    headers = BUILD / "headers"
    headers.mkdir(parents=True, exist_ok=True)
    (headers / "stdint.h").write_text(SHIM, encoding="ascii")
    env = dict(os.environ, TMP=str(BUILD), TEMP=str(BUILD), TMPDIR=str(BUILD))
    version = subprocess.check_output([tidy, "--version"], text=True, env=env)
    match = re.search(r"version\s+([0-9.]+)", version)
    subprocess.run([tidy, "--config={}", "--checks=" + CHECKS, "--warnings-as-errors=*",
                    *SOURCES, "--", *FLAGS], cwd=ROOT, check=True, timeout=120, env=env)
    result = {"status": "host-verified", "device_verified": False, "kind": "static-analysis",
              "tool": "clang-tidy", "version": match[1] if match else "unknown", "sources": SOURCES,
              "warnings_as_errors": True, "checks": CHECKS, "flags": FLAGS,
              "integer_header": "compiler builtins only", "sdk": None, "linked": False}
    report.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("AArch64 Apple freestanding analysis passed:", len(SOURCES), "C files")


if __name__ == "__main__":
    main()
