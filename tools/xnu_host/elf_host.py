"""On Linux the six build utilities are native ELF files. Never accept a target binary."""
import os
from pathlib import Path
import struct
import sys

TOOLS = {"config", "decomment", "installfile", "kextsymboltool", "replacecontents", "setsegname"}


def check_tool(argv):
    if len(argv) != 3 or argv[:2] != ["-s", "-"] or argv[-1] not in TOOLS:
        raise ValueError("unexpected host utility")
    file = Path(argv[-1])
    if file.is_symlink() or not file.resolve().is_relative_to("/work") or not os.access(file, os.X_OK):
        raise ValueError("invalid build tool location")
    data = file.read_bytes()[:64]
    if len(data) != 64 or data[:7] != b"\x7fELF\x02\x01\x01":
        raise ValueError("Linux ELF64 only")
    kind, arch, version = struct.unpack_from("<HHI", data, 16)
    if kind not in (2, 3) or arch != 62 or version != 1:
        raise ValueError("expected a Linux x86-64 executable")
    print("Checked host ELF", file.name)


if __name__ == "__main__":
    check_tool(sys.argv[1:])
