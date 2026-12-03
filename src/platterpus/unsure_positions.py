# SPDX-License-Identifier: GPL-3.0-only
"""The positions a rip was unsure of, as a list a person can read and play.

**What this is** (TASKS R205, parity with EAC, which lists a rip's suspicious
positions and plays them). Since the fork's ``.25`` every rip's report carries,
per track, each position cdparanoia reported a hard read error or a skip at
(``disc.error_positions``, read by ``error_positions.py``). They are disc sectors
(LSN), which nobody can listen to. This module turns each one into *track N, at
m:ss.ff into its file*, and into the window of audio around it to play: a few
seconds either side, cut from the kept FLAC by the transcode adapter
(``adapters/transcode.derive_excerpt``) and handed to the desktop's player.

**What a position does and does not say.** It is where paranoia *reported
trouble*, not where the audio is wrong: AccurateRip and CTDB say that, and an
empty list is not a verified track (``error_positions.NOTE``, said beside the
list). And it describes the **album pass**: a track whose kept read is a later
re-read (``read_speed.retried_tracks[].replaced``) holds other audio there, so the
row says so; it is still worth hearing, since the same scratch is under both.

**A position outside its track** (a ``skip`` at 0 means paranoia had verified
nothing yet, ``error_positions.py``) is listed and not playable, never moved to
the nearest second.

Pure: a parsed report in, rows out. Reading the file is :func:`load_report`, which
the dialog runs off the GUI thread (a report is megabytes). Never raises.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus.error_positions import NOTE

log = logging.getLogger(__name__)

#: CD frames (sectors) per second.
_FRAMES_PER_SECOND: Final[int] = 75
#: The excerpt starts this long before the position and lasts this long, so the
#: position falls two seconds in: long enough to hear what surrounds a click.
EXCERPT_LEAD_SECONDS: Final[float] = 2.0
EXCERPT_SECONDS: Final[float] = 5.0
#: A report bigger than this is not one of ours (they run to a few MB).
_MAX_REPORT_BYTES: Final[int] = 64 * 1024 * 1024

#: What each kind of position is called on screen.
KIND_WORDS: Final[dict[str, str]] = {
    "read_error": "read error",
    "skip": "skip (paranoia gave up and moved on)",
}


@dataclass(frozen=True)
class UnsurePosition:
    """One position, placed in its track's file."""

    track: int
    #: The track's file name, in the report's folder; "" when the report names none.
    file: str
    lsn: int
    kind: str
    #: Seconds into the track's file; None when the position is outside it.
    seconds: float | None
    #: The kept read is not the album pass that reported this position.
    replaced: bool = False

    @property
    def time_text(self) -> str:
        """``m:ss.ff`` (CD frames), as EAC's log writes a position; or why not."""
        if self.seconds is None:
            return "outside the track"
        frames = round(self.seconds * _FRAMES_PER_SECOND)
        seconds, ff = divmod(frames, _FRAMES_PER_SECOND)
        minutes, ss = divmod(seconds, 60)
        return f"{minutes}:{ss:02d}.{ff:02d}"

    @property
    def kind_text(self) -> str:
        return KIND_WORDS.get(self.kind, self.kind or "not stated")

    @property
    def note(self) -> str:
        if self.replaced:
            return "This track's kept read is a later re-read; this is where the first read had trouble."
        return ""

    def excerpt_window(self) -> tuple[float, float] | None:
        """``(start, length)`` in seconds of the excerpt to play, or None."""
        if self.seconds is None or not self.file:
            return None
        return max(0.0, self.seconds - EXCERPT_LEAD_SECONDS), EXCERPT_SECONDS


@dataclass(frozen=True)
class UnsureList:
    """Every position in one report, and what the list can and cannot say."""

    positions: tuple[UnsurePosition, ...] = ()
    #: Tracks whose positions the record did not have (an older build, or the
    #: record not read): "not recorded", never "none".
    tracks_not_recorded: tuple[int, ...] = ()
    #: Positions the fork or we did not keep (bounded lists), counted.
    not_kept: int = 0
    #: Why there is no list at all ("" when there is one, even an empty one).
    problem: str = ""
    note: str = NOTE

    def summary(self) -> str:
        """One line above the list; status by symbol and word."""
        if self.problem:
            return f"⚠ {self.problem}"
        count = len(self.positions)
        parts = [
            f"ⓘ {count} position(s) where cdparanoia reported trouble."
            if count
            else "✓ cdparanoia reported no trouble at any position."
        ]
        if self.not_kept:
            parts.append(f"{self.not_kept} more were counted but not kept.")
        if self.tracks_not_recorded:
            numbers = ", ".join(str(n) for n in self.tracks_not_recorded)
            parts.append(f"Not recorded for track(s) {numbers}.")
        return " ".join(parts)


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _replaced_tracks(report: Mapping[str, object]) -> set[int]:
    speed = report.get("read_speed")
    retried = speed.get("retried_tracks") if isinstance(speed, Mapping) else None
    out: set[int] = set()
    for row in retried if isinstance(retried, list) else ():
        if isinstance(row, Mapping) and row.get("replaced") is True:
            number = _int(row.get("track"))
            if number is not None:
                out.add(number)
    return out


def positions_from_report(report: object) -> UnsureList:
    """Every unsure position in a parsed ``.platterpus.json``. Never raises."""
    if not isinstance(report, Mapping):
        return UnsureList(problem="this is not a Platterpus rip report")
    disc = report.get("disc")
    block = disc.get("error_positions") if isinstance(disc, Mapping) else None
    if not isinstance(block, Mapping):
        return UnsureList(
            problem="this report holds no error positions (a rip before they "
            "were recorded, or a ripper build that does not record them)"
        )
    geometry: dict[int, tuple[int | None, int | None, str]] = {}
    tracks = report.get("tracks")
    for row in tracks if isinstance(tracks, list) else ():
        if isinstance(row, Mapping) and (number := _int(row.get("number"))) is not None:
            name = row.get("filename")
            geometry[number] = (
                _int(row.get("start_sector")),
                _int(row.get("end_sector")),
                Path(name).name if isinstance(name, str) else "",
            )
    replaced = _replaced_tracks(report)
    positions: list[UnsurePosition] = []
    not_recorded: list[int] = []
    not_kept = 0
    rows = block.get("tracks")
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, Mapping) or (number := _int(row.get("number"))) is None:
            continue
        listed = row.get("positions")
        if row.get("state") != "read" or not isinstance(listed, list):
            not_recorded.append(number)
            continue
        not_kept += (_int(row.get("error_positions_dropped")) or 0) + (
            _int(row.get("error_positions_not_kept")) or 0
        )
        start, end, name = geometry.get(number, (None, None, ""))
        for entry in listed:
            lsn = _int(entry.get("lsn")) if isinstance(entry, Mapping) else None
            if lsn is None or not isinstance(entry, Mapping):
                not_kept += 1
                continue
            inside = start is not None and end is not None and start <= lsn <= end
            seconds = (
                (lsn - start) / _FRAMES_PER_SECOND
                if inside and start is not None
                else None
            )
            kind = entry.get("kind")
            positions.append(
                UnsurePosition(
                    track=number,
                    file=name,
                    lsn=lsn,
                    kind=kind if isinstance(kind, str) else "",
                    seconds=seconds,
                    replaced=number in replaced,
                )
            )
    return UnsureList(
        positions=tuple(positions),
        tracks_not_recorded=tuple(not_recorded),
        not_kept=not_kept,
    )


def load_report(path: Path) -> UnsureList:
    """Read ``path`` and list its positions; off the GUI thread. Never raises."""
    try:
        if path.stat().st_size > _MAX_REPORT_BYTES:
            return UnsureList(problem=f"{path.name} is too big to be a rip report")
        report = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError, RecursionError) as exc:
        log.warning("could not read the rip report %s: %s", path, exc)
        return UnsureList(
            problem=f"{path.name} could not be read ({type(exc).__name__})"
        )
    return positions_from_report(report)
