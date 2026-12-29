"""Freestanding Darwin target analysis only. No SDK headers or object generation."""
from input_analyze import CHECKS,SHIM,ROOT
from pathlib import Path
import os,subprocess,shutil,json,hashlib
def main():
    tool=shutil.which("clang-tidy") or str(Path(os.environ["ProgramFiles"])/"Microsoft Visual Studio/2022/Community/VC/Tools/Llvm/x64/bin/clang-tidy.exe")
    build=ROOT/"build/analysis"
    build.mkdir(exist_ok=True,parents=True)
    (build/"stdint.h").write_text(SHIM+"#define UINT64_C(x) x##ULL\n","ascii")
    (build/"stddef.h").write_text("typedef __SIZE_TYPE__ size_t;\n#define NULL ((void*)0)\n","ascii")
    (build/"string.h").write_text("#include <stddef.h>\nvoid *memset(void*, int, size_t);\nint memcmp(const void*, const void*, size_t);\n","ascii")
    files={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/"drivers").rglob("*.c"))}
    env=dict(os.environ,TEMP=str(build),TMP=str(build),TMPDIR=str(build))
    targets=["arm64-apple-darwin","arm64e-apple-darwin"]
    consumer="tests/native/power_consumer.cpp"
    (ROOT/"reports/driver-analysis.json").write_text('{"status":"incomplete","device_verified":false}',"utf8")
    for target in targets:
        subprocess.run([tool,"--quiet","--config={}","--checks="+CHECKS,"--warnings-as-errors=*",*files,
            "--","-std=c11","-target",target,"-ffreestanding","-nostdinc","-Ibuild/analysis","-Wall","-Wextra","-Wconversion","-Werror"],
            check=True,cwd=ROOT,env=env,timeout=120)
        subprocess.run([tool,"--quiet","--config={}","--checks="+CHECKS,"--warnings-as-errors=*",consumer,
            "--","-std=c++17","-target",target,"-ffreestanding","-fno-exceptions","-fno-rtti",
            "-nostdinc","-Ibuild/analysis","-Wall","-Wextra","-Wconversion","-Werror"],
            check=True,cwd=ROOT,env=env,timeout=90)
    report=dict(consumer_cpp={consumer:hashlib.sha256((ROOT/consumer).read_bytes()).hexdigest()},status="host-verified",scope="clang-tidy freestanding; compiler builtin types and C prototypes",
                sdk=None,linked=False,device_verified=False,targets=targets,checks=CHECKS,files=files)
    (ROOT/"reports/driver-analysis.json").write_text(json.dumps(report,indent=2)+"\n","utf8")
    print("Analyzed",len(files),"files for",targets)
if __name__=="__main__":main()
