#!/usr/bin/env python3
"""Fail unless every compiled Python file under the given folder is an unchecked-hash .pyc.

The Windows package ships compiled files (scripts/build/build_windows_zip.ps1). Unpacking
gives every file a new date, so a usual compiled file, checked against the date of its
source, is out of date on every computer. The service cannot write in its folder and only
compiles such a module again in memory, at every start. Any program that can write there,
such as Python started by an administrator, writes a new one, and the installer then takes
the version for a damaged one (`files.sha256`, updater/crates/windows/src/files.rs).

An unchecked-hash file is never compared with its source and never written again.
"""

import sys
from pathlib import Path

# PEP 552: after the magic number, a word of flags. Bit 0: based on a hash, bit 1: checked.
UNCHECKED_HASH = 0b01


def flags(pyc: Path) -> int | None:
    with pyc.open("rb") as file:
        header = file.read(8)
    if len(header) < 8:
        return None
    return int.from_bytes(header[4:8], "little")


def wrong_files(folder: Path) -> list[Path]:
    return sorted(pyc for pyc in folder.rglob("*.pyc") if flags(pyc) != UNCHECKED_HASH)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: check_windows_bytecode.py FOLDER", file=sys.stderr)
        return 2
    folder = Path(argv[1])
    if not any(folder.rglob("*.pyc")):
        print(f"no compiled file under {folder}", file=sys.stderr)
        return 1
    wrong = wrong_files(folder)
    for pyc in wrong[:20]:
        print(f"not an unchecked-hash .pyc: {pyc.relative_to(folder)}", file=sys.stderr)
    if wrong:
        print(f"{len(wrong)} compiled files would be written again", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
