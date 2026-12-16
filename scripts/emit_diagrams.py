#!/usr/bin/env python3
"""Draw the guide's and the contributor docs' diagrams as SVG (TASKS R314, R316).

Five pictures, each a committed file that this script writes and nobody edits:
the getting-started guide's setup steps, its map of the main window and its
picture of how the app reaches the ripper (``src/platterpus/guide/diagrams/``),
and the seam's route and a handshake round for contributors (``docs/diagrams/``).
``scripts/diagramgen/catalogue.py`` lists them, and says where each lives and why.
Each takes its text alternative from the document that shows it, so edit the
alt there, then run this.

Usage::

    python3 scripts/emit_diagrams.py               # rewrite every diagram
    python3 scripts/emit_diagrams.py --check       # exit 1 if any is stale
    python3 scripts/emit_diagrams.py --out DIR     # write them under DIR instead
    python3 scripts/emit_diagrams.py --check --root DIR   # check the copies in DIR

``--out`` and ``--root`` keep the repository's relative paths under DIR; they
exist so ``tests/test_diagrams.py`` can generate into a temporary folder and never
write into the repository (``docs/testing.md`` §7, TASKS R370). The alt texts are
always read from the repository's own documents.

Exit status: 0 when every diagram was written (or, with ``--check``, is current);
1 when one is stale, or could not be drawn because its document gives it no alt.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Final

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
for _path in (REPO_ROOT / "src", REPO_ROOT / "scripts"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from diagramgen.catalogue import DIAGRAMS, render  # noqa: E402 — after the path insert


def rendered() -> dict[str, str]:
    """``{repo-relative path: SVG text}`` for every diagram.

    Raises ``ValueError`` naming the diagram when one cannot be drawn: a
    generator that wrote some files and not others would be worse than one that
    stopped.
    """
    return {d.path: render(d, REPO_ROOT) for d in DIAGRAMS}


def stale(root: Path) -> list[str]:
    """The diagrams whose file under ``root`` is not what this script draws."""
    found: list[str] = []
    for path, text in rendered().items():
        try:
            current = (root / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            current = None
        if current != text:
            found.append(path)
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 if stale")
    parser.add_argument("--out", type=Path, help="write under this folder instead")
    parser.add_argument("--root", type=Path, help="with --check: check this folder")
    args = parser.parse_args(argv)
    try:
        if args.check:
            out_of_date = stale(args.root or REPO_ROOT)
            if out_of_date:
                sys.stderr.write(
                    f"stale: {', '.join(out_of_date)}. Edit the generator in "
                    "scripts/diagramgen/ (or the alt text in the document that "
                    "shows it), never the file, then run: "
                    "python3 scripts/emit_diagrams.py\n"
                )
                return 1
            return 0
        base = args.out or REPO_ROOT
        for path, text in rendered().items():
            target = base / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            print(f"wrote {target}")
    except ValueError as exc:
        sys.stderr.write(f"emit_diagrams: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
