#!/usr/bin/env python3
"""Write the generated rig scripts and blocks: Full, Quick, and the derived blocks.

TASKS R188: the Full acceptance run and the Quick check are cut, at their section
headers, into blocks under ``src/platterpus/rig_scripts/blocks/``, so each test
exists once and every pre-built test is an ordered list of them
(``uiscript/prebuilt.py``). The two whole files still ship, because the owner,
``--run-script fullacceptance`` and many tests read them, and they are
**generated**: the blocks named in ``uiscript/blocks.py``'s ``GENERATED_FILES``,
joined in order, byte for byte.

TASKS R260: the other way round for the single drive, census, damaged-disc,
over-read, ISRC and secure re-read tests. TASKS R388: and blocks joined from
other blocks (``derived_blocks.COMPOSED``, the Full run's disc loop), written
after the derived ones they join. Each one's own file stays as it is and
is the source; the sections the Full run and the bundles need are cut from it
into blocks (``uiscript/derived_blocks.py``), written here first. Edit a block
or a single test's file, then run this.

Usage::

    python3 scripts/emit_rig_scripts.py           # rewrite every generated file
    python3 scripts/emit_rig_scripts.py --check   # exit 1 if any is stale

``tests/test_prebuilt_tests.py`` runs the check, so a hand edit to a generated
file (which the next run of this script would silently undo) fails CI.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Final

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from platterpus.uiscript import blocks, derived_blocks  # noqa: E402 — after the path insert
from platterpus.uiscript.find_script import packaged_scripts_dir  # noqa: E402


def rendered() -> dict[Path, str]:
    """``{file: text}`` for each generated file: the derived blocks, then the
    files joined from blocks (which may include those derived blocks, so they
    are joined from the texts rendered here, not from what is on disk).

    Raises ``ValueError`` naming the block when one cannot be read: a generator
    that wrote a partial file would be worse than one that stopped.
    """
    out: dict[Path, str] = {}
    derived: dict[str, str] = {}
    for spec in derived_blocks.DERIVED:
        text, problem = derived_blocks.render(spec)
        if problem:
            raise ValueError(problem)
        derived[spec.name] = text
        out[blocks.block_path(spec.name)] = text
    # TASKS R388: blocks joined from other blocks (the disc loop), from the
    # texts rendered above.
    for name in derived_blocks.COMPOSED:
        text, problem = derived_blocks.compose(name, derived)
        if problem:
            raise ValueError(problem)
        derived[name] = text
        out[blocks.block_path(name)] = text
    for name, order in blocks.GENERATED_FILES.items():
        text, problem = blocks.joined_text(order, derived)
        if problem:
            raise ValueError(problem)
        out[packaged_scripts_dir() / name] = text
    return out


def stale() -> list[Path]:
    """The generated files whose text on disk is not their blocks joined."""
    found: list[Path] = []
    for path, text in rendered().items():
        try:
            current = path.read_text(encoding="utf-8")
        except OSError:
            current = None
        if current != text:
            found.append(path)
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 if stale")
    args = parser.parse_args(argv)
    try:
        if args.check:
            out_of_date = stale()
            if out_of_date:
                names = ", ".join(p.name for p in out_of_date)
                sys.stderr.write(
                    f"stale: {names}. Edit the blocks, not the file, then "
                    "regenerate with: python3 scripts/emit_rig_scripts.py\n"
                )
                return 1
            return 0
        for path, text in rendered().items():
            path.write_text(text, encoding="utf-8")
            print(f"wrote {path}")
    except ValueError as exc:
        sys.stderr.write(f"emit_rig_scripts: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
