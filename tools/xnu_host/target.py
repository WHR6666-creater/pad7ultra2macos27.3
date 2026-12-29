"""Resolve a guarded UniXNU board for a Linux-only link. No device or image operations."""
from pathlib import Path
from types import SimpleNamespace
import hashlib
import sys
import tomllib

CORE = Path("/core")
SOC = Path("/sources/xring")
BOARD = Path("/board")
OS_NAME = "macos-27.3-26C62"
TARGET = "arm64e-apple-ios27.0"
NAME = "jinghu_26C62_host_defconfig"
JOBS = 8
SERIES_SHA = "28b8d4ee76c603657021ed32ae9cdc53626100f6a937faba45d2e2139b62e332"
sys.path.insert(0, str(CORE / "scripts"))
from unixnu import cli, feeds, kernel, patches


def require(test, label):
    if not test:
        raise ValueError(label)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve(stage):
    argv = ["defconfig", NAME, "-D", str(BOARD), "--out", str(stage / "config"),
            "--local-module", f"soc:xring-o1={SOC}", f"-j{JOBS}"]
    ctx = cli.Context(cli.parser().parse_args(argv))
    require(ctx.example and ctx.name == "jinghu" and ctx.schema_version == 2, "example guard")
    require(ctx.board["board"]["os_profile"] == OS_NAME, "board profile")
    require(ctx.board["kernel"]["patch_series"] == ["device:patches/xnu/series"]
            and digest(BOARD / "patches/xnu/series") == SERIES_SHA, "unreviewed kernel selection")
    require(ctx.board["kernel"]["archives"] ==
            ["component:ArmDTPlatform", "component:ArmCpu", "build-libpthread-kernel.py"],
            "unexpected platform archives")
    cli.cmd_defconfig(ctx)
    ctx.tree = stage / "tree"
    cfg = tomllib.loads((ctx.profile_roots["os"] / "profile.toml").read_text())
    require(cfg["ipsw"]["build"] == "26C62" and cfg["ipsw"]["version"] == "27.3", "build mismatch")
    require(cfg["os"]["trustcache_tag"] == "xnu-8796.101.5" and
            cfg["os"]["driverkit_tag"] == "xnu-12377.121.6", "public header versions")
    require(cfg["os"]["name"] == OS_NAME and cfg["os"]["arch"] == "arm64e", "profile override")
    src, _ = feeds.read_sources(ctx)
    refs = {k: SimpleNamespace(source=v, path=Path("/sources", k[1]))
            for k, v in src.items() if k[0] == "refer"}
    env = {**kernel.xnu_env(ctx), **kernel.version_env(refs, ctx)}
    # Image metadata belongs to a different workflow. Never carry volume IDs or digests into a host link.
    env = {k: v for k, v in env.items() if not k.startswith(("XNU_OWNER_", "UNIXNU_ROOT_"))}
    expected = {"UNIXNU_XNU_ARCH": "arm64e", "UNIXNU_XNU_TARGET": "macosx",
                "UNIXNU_IOS_VERSION": "27.0", "UNIXNU_XNU_VERSION": "12377.121.6",
                "XNU_CRYPTO_BOOTSTRAP": "prelinked", "XNU_SOURCE_CORECRYPTO14": "0",
                "XNU_ARM64_16K_PAGES": "1", "XNU_NATIVE_PAN": "1", "XNU_NATIVE_ARCH_TIMER": "1",
                "XNU_ARM_DT_PLATFORM": "1", "XNU_ARMCPU": "1", "XNU_SOURCE_PTHREAD": "1",
                "XNU_ARMVIRT_PLATFORM": "0", "XNU_NATIVE_CS_HASH_CACHE": "0", "XNU_BOOT_PROGRESS": "0"}
    for k, v in expected.items():
        require(env.get(k) == v, f"configuration mismatch {k} = {env.get(k)!r}")
    selected = patches.plan(ctx, refs)
    require(all(p.is_relative_to(CORE) or p.is_relative_to(SOC) for p in selected), "foreign patch")
    require(len(selected) == 65, "patch count")
    print("resolved", ctx.name, OS_NAME, env["UNIXNU_XNU_VERSION"], TARGET, len(selected))
    return ctx, env, selected
