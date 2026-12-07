# SPDX-License-Identifier: GPL-3.0-only
"""Read a cue sheet from an old rip: which files, which tracks, where each starts.

**What we need from a cue, and nothing more.** To check a rip against AccurateRip
and CTDB, the disc's table of contents must be rebuilt: where each track starts.
A folder of one FLAC per track usually says that by itself (each file starts a
track). A cue sheet says it when the files do not: a whole-disc image (one FLAC,
the tracks marked inside it by ``INDEX 01``), or per-track files cut with the
gaps at the START of each file (each track's ``INDEX 01`` is then a few seconds
into its own file). So this reads, per track: its number, whether it is audio,
which ``FILE`` it is in, its ``INDEX 01`` (in sectors from that file's start), and
any ``PREGAP`` (silence the cue says is NOT in any file).

**The cue format** (public: the CDRWIN layout every ripper writes). ``FILE
"name" WAVE`` opens a file; ``TRACK 01 AUDIO`` (or ``MODE1/2352`` for a data
track) opens a track; ``INDEX 01 MM:SS:FF`` is where the track's audio starts,
relative to the current file, in minutes, seconds and CD frames (75 a second;
one frame is one sector of 588 stereo samples); ``PREGAP MM:SS:FF`` is a gap
that is not in the files.

**External text, so it never raises** (``CLAUDE.md``: parsers of external output
never raise; ``tests/test_old_rip_cue.py`` has the hypothesis property). Lines it
does not know are skipped; a time it cannot read leaves that index unset rather
than guessing one. Pure; no I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from platterpus.ctdb.toc import msf_to_sectors
from platterpus.safe_int import int_or_none

#: The most text read from a cue. A real cue is a few kilobytes; this only
#: bounds a file that is not one (the folder reader caps the read to it too).
MAX_CUE_CHARS: Final[int] = 256 * 1024

# `FILE "01 - Song.flac" WAVE` or `FILE song.flac WAVE`: the name, quoted or not.
_FILE_RE: Final[re.Pattern[str]] = re.compile(
    r'^\s*FILE\s+(?:"(?P<quoted>[^"]*)"|(?P<bare>\S+))', re.IGNORECASE
)
# `TRACK 01 AUDIO`, `TRACK 02 MODE1/2352`.
_TRACK_RE: Final[re.Pattern[str]] = re.compile(
    r"^\s*TRACK\s+(?P<number>\d{1,3})\s+(?P<kind>\S+)", re.IGNORECASE
)
# `INDEX 01 03:21:40` and `PREGAP 00:02:00`.
_INDEX_RE: Final[re.Pattern[str]] = re.compile(
    r"^\s*INDEX\s+(?P<index>\d{1,2})\s+(?P<m>\d{1,4}):(?P<s>\d{1,2}):(?P<f>\d{1,2})",
    re.IGNORECASE,
)
_PREGAP_RE: Final[re.Pattern[str]] = re.compile(
    r"^\s*PREGAP\s+(?P<m>\d{1,4}):(?P<s>\d{1,2}):(?P<f>\d{1,2})", re.IGNORECASE
)


@dataclass(frozen=True)
class CueTrack:
    """One ``TRACK`` of the cue.

    ``file_index`` is the place of its ``FILE`` in :attr:`CueSheet.files`
    (``-1`` when the track came before any ``FILE`` line). ``index01`` is its
    ``INDEX 01`` in sectors from that file's start, ``None`` when the cue gave
    none or gave one that could not be read. ``pregap`` is the sectors of a
    ``PREGAP`` command (silence in no file); 0 when there is none.
    """

    number: int
    audio: bool
    file_index: int
    index01: int | None
    pregap: int = 0


@dataclass(frozen=True)
class CueSheet:
    """Every ``FILE`` name in order, and every ``TRACK`` in order."""

    files: tuple[str, ...]
    tracks: tuple[CueTrack, ...]

    @property
    def audio_tracks(self) -> tuple[CueTrack, ...]:
        """The tracks marked ``AUDIO``, in order."""
        return tuple(t for t in self.tracks if t.audio)

    @property
    def has_data_track(self) -> bool:
        """Whether the cue names a data track (an Enhanced CD or a mixed-mode disc)."""
        return any(not t.audio for t in self.tracks)


@dataclass
class _Building:
    """A track while its lines are being read; frozen into a :class:`CueTrack`."""

    number: int
    audio: bool
    file_index: int
    index01: int | None = None
    pregap: int = 0


def _sectors(match: re.Match[str]) -> int | None:
    """``MM:SS:FF`` as sectors, or ``None`` when a field is not a number in range."""
    minutes = int_or_none(match["m"], field="cue minutes")
    seconds = int_or_none(match["s"], field="cue seconds")
    frames = int_or_none(match["f"], field="cue frames")
    if minutes is None or seconds is None or frames is None:
        return None
    if seconds >= 60 or frames >= 75:
        return None  # not a CD time: refuse it rather than carry a wrong position
    return msf_to_sectors(minutes, seconds, frames)


def parse_cue(text: object) -> CueSheet:
    """The files and tracks a cue sheet names. Never raises, on any input."""
    if not isinstance(text, str):
        return CueSheet((), ())
    files: list[str] = []
    # Each track is built up across lines (its INDEX and PREGAP come after its
    # TRACK line), so it is kept as a small mutable record and frozen at the end.
    building: list[_Building] = []
    for line in text[:MAX_CUE_CHARS].splitlines():
        if found := _FILE_RE.match(line):
            quoted = found["quoted"]
            files.append(quoted if quoted is not None else found["bare"])
            continue
        if found := _TRACK_RE.match(line):
            number = int_or_none(found["number"], field="cue track number")
            if number is not None:
                audio = found["kind"].upper() == "AUDIO"
                building.append(_Building(number, audio, len(files) - 1))
            continue
        if not building:
            continue  # an INDEX or PREGAP before any TRACK belongs to nothing
        if found := _INDEX_RE.match(line):
            if int_or_none(found["index"], field="cue index number") == 1:
                building[-1].index01 = _sectors(found)
            continue
        if found := _PREGAP_RE.match(line):
            building[-1].pregap = _sectors(found) or 0
    frozen = tuple(
        CueTrack(b.number, b.audio, b.file_index, b.index01, b.pregap) for b in building
    )
    return CueSheet(tuple(files), frozen)
