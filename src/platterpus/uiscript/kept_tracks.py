# SPDX-License-Identifier: GPL-3.0-only
"""Which finished tracks of a rip ended by *Force stop* still hold their music? (R523)

Up to the fork's `.41` a killed rip could leave every file empty, though its log listed
finished tracks; from `.42` each file is written when its track is done (TASKS R513, the
fork's US-102). Only a drive can show that, and this is the rule that reads what it left.

**A file is whole only when its sound is the sound the log wrote down**: it is decoded
and its CRC32 compared with the log's ``EAC CRC32``. A file with bytes in it, or even one
that decodes, could still be a track cut short. A track read with pre-emphasis is only
decoded, since its file may hold the corrected sound.

Qt-free. :func:`read_kept` reads and decodes files, so it runs off the window's thread;
the rest is pure. Nothing here raises.
"""

from __future__ import annotations

import logging
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from platterpus.ctdb.decode import DecoderUnavailable
from platterpus.parsers.rip_log import RipLog
from platterpus.track_record_sources import KEEPS_FINISHED_TRACKS_FROM

log = logging.getLogger(__name__)

STOP_VERB: Final[str] = "force-stop-rip"
READ_VERB: Final[str] = "record-kept-tracks"

#: What became of one finished track's file.
WHOLE: Final[str] = "whole"
EMPTY: Final[str] = "empty"
MISSING: Final[str] = "missing"
BROKEN: Final[str] = "does not decode"
OTHER: Final[str] = "decodes to other sound than its log says"
NOT_READ: Final[str] = "not read"

#: States that mean music was lost, as against a question nobody could answer.
LOST: Final[frozenset[str]] = frozenset({EMPTY, MISSING, BROKEN, OTHER})


@dataclass(frozen=True)
class Kept:
    """One track the log says was finished, and what its file holds."""

    number: int
    state: str


def _state(path: Path, crc: str, decode: Callable[[Path], bytes]) -> str:
    """What this file holds. ``crc`` is the log's, or ``""`` to only decode it."""
    try:
        if not path.is_file():
            return MISSING
        if path.stat().st_size == 0:
            return EMPTY
        pcm = decode(path)
    except (DecoderUnavailable, OSError) as exc:
        log.warning("%s could not be read: %s", path.name, exc)
        return NOT_READ
    except RuntimeError as exc:
        log.warning("%s does not decode: %s", path.name, exc)
        return BROKEN
    if not pcm:
        return EMPTY
    if crc and f"{zlib.crc32(pcm):08X}" != crc:
        return OTHER
    return WHOLE


def read_kept(
    parsed: RipLog, folder: Path, decode: Callable[[Path], bytes]
) -> tuple[Kept, ...]:
    """Each track the log finished, and its file in ``folder``. Blocking: decodes.

    The log names the path the ripper wrote, inside its container, so only the file's
    own name is taken from it. A track with no file name or no CRC was not finished.
    """
    kept: list[Kept] = []
    for track in parsed.tracks:
        name = PurePosixPath(track.filename.strip()).name
        crc = track.copy_crc.strip().upper()
        if not name or not crc:
            continue
        compare = "" if track.pre_emphasis else crc
        kept.append(Kept(track.number, _state(folder / name, compare, decode)))
    return tuple(kept)


def _numbers(tracks: Sequence[Kept]) -> str:
    return ", ".join(str(track.number) for track in tracks)


def verdict(kept: Sequence[Kept], build: int | None) -> tuple[bool | None, str]:
    """``(as this build should, the words)``; ``None`` is a measurement, no verdict."""
    if not kept:
        return None, (
            "not measured: the log lists no finished track, so the rip ended before "
            "its first one was done"
        )
    whole = [track for track in kept if track.state == WHOLE]
    said = (
        f"{len(whole)} of {len(kept)} finished track(s) still hold the sound their "
        "log says"
    )
    rest = [track for track in kept if track.state != WHOLE]
    if rest:
        said += "; " + "; ".join(f"track {t.number}: {t.state}" for t in rest)
    if build is None or build < KEEPS_FINISHED_TRACKS_FROM:
        which = "not a fork build we can name" if build is None else f".{build}"
        return None, (
            f"{said}. The installed ripper is {which}, and only "
            f".{KEEPS_FINISHED_TRACKS_FROM} or later promises to keep them"
        )
    lost = [track for track in rest if track.state in LOST]
    if lost:
        return False, (
            f"{said}. .{build} promises to keep every finished track of a killed rip, "
            f"and lost {_numbers(lost)}"
        )
    if rest:
        return None, f"{said}. Whether the rest are whole is not determined"
    return True, f"{said}, as .{build} promises"
