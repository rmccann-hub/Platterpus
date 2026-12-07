# SPDX-License-Identifier: GPL-3.0-only
"""The pure half of writing offset-corrected copies: where they go, and what they hold.

Two questions, both answered without I/O so each is tested on its own:

* :func:`destination_problem`: may corrected or repaired copies be written to
  this NEW folder? The input check at the boundary (``CLAUDE.md``: validate every
  input) for the folder the window proposes or the person picks. It must not
  exist yet (nothing is ever overwritten), its parent must, and it must not be
  the rip's own folder or inside it (the originals' folder is never written to);
* :func:`shifted_file_pcm`: one file's PCM with the disc's audio moved ``offset``
  frames, the sign ``old_rip/judge.OffsetFinding`` documents. A file of a
  shifted disc takes its new edge from the neighbouring file: with ``+N`` it
  loses its first N frames and gains the next file's first N (silence after the
  last file); with ``-N`` it gains the previous file's last N (silence before the
  first) and loses its own last N. Laid end to end, the corrected files are
  exactly the whole disc shifted, which ``tests/test_old_rip_fix.py`` checks.

The silence at the disc's two ends is what AccurateRip and CTDB never count
(their guard bands, 2,939 and 5,879 samples), so it cannot change a verdict; the
real samples there were never on the files to begin with.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

#: Bytes per stereo 16-bit frame.
FRAME_BYTES: Final[int] = 4


def corrected_folder_name(original: str, offset: int) -> str:
    """The proposed name for the corrected copies, beside the original folder."""
    return f"{original} (offset corrected {offset:+d})"


def repaired_folder_name(original: str) -> str:
    """The proposed name for the CTDB-repaired copies, beside the original folder."""
    return f"{original} (CTDB repaired)"


def destination_problem(
    destination: Path, source: Path, *, exists: bool, parent_is_dir: bool
) -> str | None:
    """Why copies cannot go to ``destination``, or ``None``. Pure: the caller looked.

    ``exists`` and ``parent_is_dir`` are what the caller found on disk, so this
    stays a decision over facts rather than a second look of its own.
    """
    dest = Path(destination)
    src = Path(source)
    if exists:
        return f"{dest} already exists. Copies only go into a new folder, so nothing is overwritten."
    if not parent_is_dir:
        return f"The folder {dest.parent} does not exist, so {dest.name} cannot be made in it."
    if dest == src or src in dest.parents:
        return "The copies cannot go inside the rip's own folder: the originals' folder is never written to."
    if not dest.name.strip():
        return "The new folder needs a name."
    return None


def shifted_file_pcm(current: bytes, before: bytes, after: bytes, offset: int) -> bytes:
    """``current`` moved ``offset`` frames, its edge filled from its neighbour.

    ``after`` is the next file's first ``offset`` frames (for ``offset > 0``) and
    ``before`` the previous file's last ``-offset`` frames (for ``offset < 0``);
    pass ``b""`` at the disc's end and silence is used. Raises ``ValueError`` for a
    file shorter than the shift or a neighbour slice of the wrong size: a copy
    built from the wrong edge would be a wrong file that verifies as itself.
    """
    size = abs(offset) * FRAME_BYTES
    if len(current) % FRAME_BYTES or len(current) < size:
        raise ValueError("the file is shorter than the shift, or not whole frames")
    if offset > 0:
        edge = after if after else b"\0" * size
        if len(edge) != size:
            raise ValueError("the next file's slice is not the size of the shift")
        return current[size:] + edge
    if offset < 0:
        edge = before if before else b"\0" * size
        if len(edge) != size:
            raise ValueError("the previous file's slice is not the size of the shift")
        return edge + current[: len(current) - size]
    return current
