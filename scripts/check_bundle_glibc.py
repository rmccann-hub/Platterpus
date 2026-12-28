#!/usr/bin/env python3
"""Prove that a built AppImage asks for no newer C library than we promise.

**Why this exists.** An AppImage carries its own Python and Qt, and takes one thing
from the computer it runs on: the C library, glibc. A program made against a newer
glibc than the computer has does not start at all. We promise the version named by
`build/python-appimage/requirements.lock` (`target-platform`), and nothing checked the
AppImage itself: we chose an old build machine and trusted that. GitHub is retiring
that machine (TASKS R450), and the new one has a newer glibc, so the promise is now
read from the files that ship and no longer from the name of a machine.

How: every program and library in the extracted AppImage lists the glibc versions it
needs, and `objdump -p` prints them. The newest one may not pass the promise. It fails
too when it finds almost no such file, because then it looked in the wrong place.

Usage, from the repository root::

    python3 scripts/check_bundle_glibc.py --bundle-root <squashfs-root>
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Final

_LOCK: Final[Path] = (
    Path(__file__).resolve().parents[1]
    / "build"
    / "python-appimage"
    / "requirements.lock"
)
_TARGET: Final[re.Pattern[str]] = re.compile(
    r"^#[ \t]{0,8}target-platform:[ \t]{0,8}manylinux_(\d{1,3})_(\d{1,3})_", re.M
)
#: One needed version, e.g. ``GLIBC_2.34`` or ``GLIBC_2.2.5``. ``GLIBC_PRIVATE`` and
#: the ``GLIBC_ABI_…`` marks are no versions and are read apart below.
_NEEDS: Final[re.Pattern[str]] = re.compile(r"\bGLIBC_(\d{1,3})\.(\d{1,3})")
#: Python and Qt alone bring well over a hundred; fewer means the wrong folder.
MIN_FILES: Final[int] = 60
_TIMEOUT_S: Final[int] = 60

Version = tuple[int, int]


def promised(lock_text: str) -> Version | None:
    """The glibc the lock names, or None when it names none."""
    found = _TARGET.search(lock_text)
    return (int(found[1]), int(found[2])) if found else None


def newest_needed(objdump_text: str) -> Version | None:
    """The newest glibc one file's ``objdump -p`` says it needs, or None for none."""
    versions = [(int(a), int(b)) for a, b in _NEEDS.findall(objdump_text)]
    return max(versions, default=None)


def elf_files(root: Path) -> list[Path]:
    """Every program and library under ``root``, by its first four bytes.

    By content and not by name: a library may end in ``.so``, ``.so.6`` or nothing.
    A link is left out, since the file it names is read itself.
    """
    found: list[Path] = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as handle:
            if handle.read(4) == b"\x7fELF":
                found.append(path)
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--bundle-root", type=Path, required=True)
    args = parser.parse_args(argv)

    limit = promised(_LOCK.read_text(encoding="utf-8"))
    if limit is None:
        print(f"::error::{_LOCK.name} names no target-platform to hold the bundle to")
        return 1
    files = elf_files(args.bundle_root)
    if len(files) < MIN_FILES:
        print(
            f"::error::only {len(files)} programs and libraries under "
            f"{args.bundle_root} (at least {MIN_FILES} expected): is this an "
            "extracted AppImage?"
        )
        return 1

    newest: Version = (0, 0)
    over: list[str] = []
    for path in files:
        read = subprocess.run(
            ["objdump", "-p", str(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_TIMEOUT_S,
            check=False,
        )
        if read.returncode != 0:
            print(f"::error::objdump could not read {path}: {read.stderr.strip()}")
            return 1
        needed = newest_needed(read.stdout)
        if needed is None:
            continue
        newest = max(newest, needed)
        if needed > limit:
            name = path.relative_to(args.bundle_root)
            over.append(f"{name} needs glibc {needed[0]}.{needed[1]}")
    if newest == (0, 0):
        print("::error::no file names a glibc version, so nothing was checked")
        return 1
    if over:
        print(
            f"::error::the AppImage must start on glibc {limit[0]}.{limit[1]}, and "
            f"{len(over)} file(s) need a newer one:"
        )
        for line in over:
            print(f"  {line}")
        return 1
    print(
        f"{len(files)} programs and libraries read; the newest glibc any needs is "
        f"{newest[0]}.{newest[1]}, and {limit[0]}.{limit[1]} is promised."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
