# SPDX-License-Identifier: GPL-3.0-only
"""Validate the folder picked for Check an old rip, at the boundary (TASKS R204).

``CLAUDE.md`` (*validate every input*): the folder a person picks, and the files
in it, are checked by a **pure, testable function** with a visible, specific
error, before anything is decoded or looked up. Two halves:

* :func:`read_folder` is the only I/O: it lists the folder (regular files
  directly in it, never hidden ones) and reads each cue sheet, capped. Never
  raises: a folder that cannot be listed comes back with ``error`` set;
* :func:`plan_folder` is pure: from that listing it decides which FLAC files are
  the disc's tracks and in what order, or returns a :class:`FolderProblem` whose
  sentence the window shows as it is and the log records.

**Where the track order comes from**, in this order. (1) One cue sheet whose
``FILE`` lines name FLACs in the folder (a cue may say ``song.wav`` for
``song.flac``: rippers write the cue before encoding, so a name matches by stem).
That covers a whole-disc image and per-track files with the gaps at either end.
(2) Otherwise the file names: every name must carry a track number, ``01 Title``,
``1-01 Title`` or ``Artist - 01 - Title``, and the numbers must run 1, 2, 3 …
with none missing or repeated. Anything else is refused with what was found,
because a wrong order would hash every track against the wrong database entry and
call good audio wrong.

**What is refused, and why.** No FLAC (other audio is named: this check reads
FLAC); one FLAC with no cue (a whole-disc image's track starts are unknown); a
data track in the cue (an Enhanced CD's AccurateRip ID needs the data track's
position, which the audio files do not hold); and a first track that starts
later than the disc's first sector (a hidden track or a pregap before track 1),
which neither database check here is built for yet: ``docs/eac-parity.md`` Part
H item 13 records it as a gap.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from platterpus.old_rip.cue import MAX_CUE_CHARS, CueSheet, parse_cue

#: A CD holds at most 99 tracks (Red Book).
MAX_TRACKS: Final[int] = 99
#: Audio this check does not read, named in the refusal so the person knows why.
OTHER_AUDIO: Final[frozenset[str]] = frozenset(
    {".wav", ".mp3", ".ape", ".wv", ".m4a", ".ogg", ".opus", ".aiff", ".aif", ".tta"}
)
#: Picture files carried beside corrected copies (embedded art travels in the FLAC).
COVER_SUFFIXES: Final[frozenset[str]] = frozenset(
    {".jpg", ".jpeg", ".png", ".gif", ".webp"}
)

# `01 Title`, `01-Title`, `01. Title`, `1-01 Title` (disc 1, track 01).
_LEADING: Final[re.Pattern[str]] = re.compile(
    r"^(?:\d{1,2}[-.](?=\d))?(?P<track>\d{1,3})(?!\d)"
)
# `Artist - 01 - Title`: a number after a spaced dash.
_DASHED: Final[re.Pattern[str]] = re.compile(r"\s-\s*(?P<track>\d{1,3})(?!\d)")


@dataclass(frozen=True)
class FolderListing:
    """What :func:`read_folder` found. ``error`` is set when it could not list."""

    folder: Path
    exists: bool
    is_dir: bool
    names: tuple[str, ...] = ()
    cue_texts: Mapping[str, str] = field(default_factory=dict)
    error: str = ""


@dataclass(frozen=True)
class TrackPlace:
    """Where one track starts: in which file, and how many sectors into it."""

    file_index: int
    index01_sectors: int = 0


@dataclass(frozen=True)
class FolderPlan:
    """The disc as the folder holds it: FLAC names in disc order, and each track.

    ``tracks`` has one entry per audio track. ``notes`` are things the report
    states (a second cue that was not used, files left out); ``covers`` are the
    picture files a corrected copy carries over.
    """

    folder: Path
    files: tuple[str, ...]
    tracks: tuple[TrackPlace, ...]
    cue_name: str = ""
    covers: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class FolderProblem:
    """Why the folder cannot be checked, in one sentence the window shows as is."""

    message: str


def read_folder(folder: Path) -> FolderListing:
    """List ``folder`` and read its cue sheets. The only I/O here; never raises."""
    path = Path(folder)
    try:
        if not path.exists():
            return FolderListing(path, exists=False, is_dir=False)
        if not path.is_dir():
            return FolderListing(path, exists=True, is_dir=False)
        names = sorted(
            entry.name
            for entry in path.iterdir()
            if not entry.name.startswith(".") and entry.is_file()
        )
    except OSError as exc:
        return FolderListing(path, exists=True, is_dir=True, error=str(exc))
    cues: dict[str, str] = {}
    for name in names:
        if Path(name).suffix.lower() != ".cue":
            continue
        try:
            with (path / name).open("r", encoding="utf-8", errors="replace") as handle:
                cues[name] = handle.read(MAX_CUE_CHARS)
        except OSError:
            cues[name] = ""  # unreadable: planned as a cue that says nothing
    return FolderListing(
        path, exists=True, is_dir=True, names=tuple(names), cue_texts=cues
    )


def _suffix(name: str) -> str:
    return Path(name).suffix.lower()


def track_number(name: str, pattern: re.Pattern[str]) -> int | None:
    """The track number ``pattern`` reads from a file name's stem, or ``None``."""
    found = pattern.search(Path(name).stem)
    return int(found["track"]) if found else None


def order_by_names(flacs: tuple[str, ...]) -> tuple[str, ...] | None:
    """The FLACs in track order, from the numbers in their names, or ``None``.

    Each pattern is tried on every name; it counts only when every name carries
    a number and the numbers are exactly 1 to N.
    """
    for pattern in (_LEADING, _DASHED):
        numbers = [track_number(name, pattern) for name in flacs]
        if None in numbers:
            continue
        if sorted(n for n in numbers if n is not None) == list(
            range(1, len(flacs) + 1)
        ):
            return tuple(name for _, name in sorted(zip(numbers, flacs, strict=True)))
    return None


def _match_cue_file(cue_name: str, flacs: tuple[str, ...]) -> str | None:
    """The FLAC a cue's ``FILE`` names: the same name, or the same stem."""
    wanted = Path(cue_name.replace("\\", "/")).name
    for name in flacs:
        if name.lower() == wanted.lower():
            return name
    stem = Path(wanted).stem.lower()
    matches = [name for name in flacs if Path(name).stem.lower() == stem]
    return matches[0] if len(matches) == 1 else None


def _plan_from_cue(
    listing: FolderListing, cue_name: str, cue: CueSheet, flacs: tuple[str, ...]
) -> FolderPlan | FolderProblem:
    """The plan a usable cue gives, or the problem it shows."""
    if cue.has_data_track:
        return FolderProblem(
            f"The cue sheet {cue_name} lists a data track, so this disc is an "
            "Enhanced CD or a mixed-mode disc. Checking one of those is not built "
            "yet: its AccurateRip ID needs the data track's position."
        )
    audio = cue.audio_tracks
    if len(audio) > MAX_TRACKS:
        return FolderProblem(
            f"The cue sheet {cue_name} lists {len(audio)} tracks; a CD holds at most 99."
        )
    used: list[str] = []
    places: list[TrackPlace] = []
    for track in audio:
        if track.index01 is None or not 0 <= track.file_index < len(cue.files):
            return FolderProblem(
                f"The cue sheet {cue_name} does not say where track {track.number} "
                "starts (no readable INDEX 01 under a FILE line)."
            )
        flac = _match_cue_file(cue.files[track.file_index], flacs)
        if flac is None:
            return FolderProblem(
                f"The cue sheet {cue_name} names the file "
                f"{cue.files[track.file_index]!r}, and no FLAC of that name is in "
                "the folder."
            )
        if flac not in used:
            used.append(flac)
        places.append(TrackPlace(used.index(flac), track.index01))
    first = audio[0]
    if first.pregap or places[0].index01_sectors:
        return FolderProblem(
            f"The cue sheet {cue_name} says track 1 starts after the disc's first "
            "sector (a hidden track or a pregap before track 1). Checking a disc "
            "like that is not built yet."
        )
    left_out = [name for name in flacs if name not in used]
    notes = (
        [f"Not part of the disc in {cue_name}, so not checked: {', '.join(left_out)}."]
        if left_out
        else []
    )
    return FolderPlan(
        listing.folder,
        tuple(used),
        tuple(places),
        cue_name=cue_name,
        covers=_covers(listing),
        notes=tuple(notes),
    )


def _covers(listing: FolderListing) -> tuple[str, ...]:
    return tuple(n for n in listing.names if _suffix(n) in COVER_SUFFIXES)


def plan_folder(listing: FolderListing) -> FolderPlan | FolderProblem:
    """The disc's files and tracks, or the one sentence saying why not. Pure."""
    where = str(listing.folder)
    if not listing.exists:
        return FolderProblem(f"The folder {where} does not exist.")
    if not listing.is_dir:
        return FolderProblem(
            f"{where} is a file, not a folder. Pick the folder that holds the rip."
        )
    if listing.error:
        return FolderProblem(f"The folder {where} could not be read: {listing.error}")
    flacs = tuple(n for n in listing.names if _suffix(n) == ".flac")
    if not flacs:
        others = sorted(
            {_suffix(n) for n in listing.names if _suffix(n) in OTHER_AUDIO}
        )
        if others:
            return FolderProblem(
                f"The folder {where} holds {', '.join(others)} audio and no FLAC. "
                "This check reads FLAC files only."
            )
        return FolderProblem(f"The folder {where} holds no FLAC files.")
    notes: list[str] = []
    cues = {name: parse_cue(text) for name, text in listing.cue_texts.items()}
    usable = {name: cue for name, cue in cues.items() if cue.audio_tracks}
    if len(usable) == 1:
        name, cue = next(iter(usable.items()))
        return _plan_from_cue(listing, name, cue, flacs)
    if len(usable) > 1:
        notes.append(
            f"The folder holds {len(usable)} cue sheets, so none was used; the track "
            "order came from the file names."
        )
    elif cues:
        notes.append(
            "The cue sheet in the folder lists no audio tracks, so it was not used."
        )
    if len(flacs) == 1:
        return FolderProblem(
            f"The folder {where} holds one FLAC and no usable cue sheet, so where its "
            "tracks start cannot be told. If it is a whole-disc image, put its cue "
            "sheet beside it."
        )
    if len(flacs) > MAX_TRACKS:
        return FolderProblem(
            f"The folder {where} holds {len(flacs)} FLAC files; a CD holds at most 99 tracks."
        )
    ordered = order_by_names(flacs)
    if ordered is None:
        shown = ", ".join(flacs[:4]) + (" …" if len(flacs) > 4 else "")
        return FolderProblem(
            f"The track order cannot be told from the file names ({shown}): each "
            "name must start with its track number (01, 02, …) with none missing, "
            "or the folder must hold the rip's cue sheet."
        )
    return FolderPlan(
        listing.folder,
        ordered,
        tuple(TrackPlace(index) for index in range(len(ordered))),
        covers=_covers(listing),
        notes=tuple(notes),
    )
