# SPDX-License-Identifier: GPL-3.0-only
"""Refuse, before Start, a rip that would put two tracks in one file (TASKS R524).

**The defect this closes.** With a naming pattern that has no track number, such as
``%A/%d/%n``, two tracks called *Intro* have one name. cyanrip prints a warning (*"tracks
1 and 2 resolve to the same file … one will overwrite the other!"*), reads both tracks,
writes the second over the first, and ends ``Rip completed:  yes (2 of 2 tracks)`` at exit
0 (``cyanrip@132256ae:src/cyanrip_main.c:6283-6305``; measured on a disc image with
``.42``'s source). Platterpus did not read the warning, so a disc missing a track was
called complete.

**Refused, not repaired.** Adding a number nobody asked for would give files the pattern
does not promise. The message names the tracks and both ways out.

**The names are cyanrip's**, made by the one renderer from the scheme and the tags the
argv sends, as ``cyanrip_name_lengths`` makes them. Same two callers: the track table
before Start, and the argv chokepoint behind every other route.

One case is not covered here: names that differ only in capitals are two files on Linux
and one on a disk that ignores capitals, such as a Windows-formatted one. From ``.43``
the ripper asks the disk itself and stops at the second track, in the sentence
``ripper_line_wordings.is_shared_name_refusal`` reads, so no track is lost.

Pure: no Qt, no I/O, never raises except :func:`assert_no_shared_name`.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace

from platterpus import tag_hygiene
from platterpus.adapters import cyanrip_backend
from platterpus.adapters.cyanrip_name_lengths import (
    RipNaming,
    default_track_scheme,
    tags_of_ripped_tracks,
)
from platterpus.adapters.rip_backend import RipError, RipMetadata, TrackTag
from platterpus.ripper_path_names import path_names

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SharedName:
    """One file name, and the tracks that would all be written to it."""

    name: str
    tracks: tuple[int, ...]

    def message(self) -> str:
        """The sentence a person reads: which tracks, what happens, both ways out."""
        listed = ", ".join(str(n) for n in self.tracks[:-1])
        together = "both" if len(self.tracks) == 2 else "all"
        return (
            f"Tracks {listed} and {self.tracks[-1]} would {together} be saved as "
            f"“{self.name}”, so only one of them would be kept. Change a title, or "
            "put the track number (%t) in the file name in Settings."
        )


def shared_names(
    track_template: str,
    metadata: RipMetadata | None,
    *,
    disc_track_total: int | None = None,
    only_tracks: Sequence[int] = (),
) -> tuple[SharedName, ...]:
    """Every file name two or more of this rip's tracks would have; () for none.

    Takes what the argv builder is handed. Only the file's own name is compared,
    because every track of a rip goes into one folder.
    """
    meta = tag_hygiene.clean_tag_only_fields(metadata or RipMetadata()).metadata
    meta = _with_every_track(meta, disc_track_total)
    position = cyanrip_backend._disc_position(meta)
    _folder, file_scheme = cyanrip_backend._path_schemes(
        track_template if isinstance(track_template, str) else "",
        meta,
        position,
        disc_track_total,
    )
    scheme = file_scheme or default_track_scheme(position)
    tracks_of: dict[str, list[int]] = {}
    for number, tags in tags_of_ripped_tracks(meta, disc_track_total, only_tracks):
        for item in path_names(scheme, tags, extension="flac"):
            tracks_of.setdefault(item.name, []).append(number)
    return tuple(
        SharedName(name, tuple(numbers))
        for name, numbers in tracks_of.items()
        if len(numbers) > 1
    )


def _with_every_track(meta: RipMetadata, disc_track_total: int | None) -> RipMetadata:
    """``meta`` with a row of no tags for each track of the disc that has none.

    cyanrip rips those too, each named *Unknown track*, so with no number in the
    pattern they share a file as surely as two tracks called *Intro*.
    """
    known = {track.number for track in meta.tracks}
    # A CD holds 99 tracks at most, whatever the count says.
    total = min(disc_track_total or 0, 99)
    missing = tuple(TrackTag(number=n) for n in range(1, total + 1) if n not in known)
    return replace(meta, tracks=meta.tracks + missing) if missing else meta


def shared_names_for(naming: RipNaming) -> tuple[SharedName, ...]:
    """:func:`shared_names` for the snapshot the track table is given."""
    return shared_names(
        naming.track_template,
        naming.metadata,
        disc_track_total=naming.disc_track_total,
        only_tracks=naming.only_tracks,
    )


def describe(found: Sequence[SharedName]) -> str:
    """One message: the first in full, the others counted. Every one is logged."""
    if not found:
        return ""
    others = len(found) - 1
    if not others:
        return found[0].message()
    noun = "name is" if others == 1 else "names are"
    return f"{found[0].message()} {others} more {noun} shared too."


def log_shared(found: Sequence[SharedName], where: str) -> None:
    """Write every shared name to the log."""
    for item in found:
        log.warning("%s: tracks %s share the name %r", where, item.tracks, item.name)


def assert_no_shared_name(
    track_template: str,
    metadata: RipMetadata | None,
    *,
    disc_track_total: int | None = None,
    only_tracks: Sequence[int] = (),
) -> None:
    """The argv chokepoint's half: raise :class:`RipError` when tracks share a name."""
    found = shared_names(
        track_template,
        metadata,
        disc_track_total=disc_track_total,
        only_tracks=only_tracks,
    )
    if found:
        log_shared(found, "refusing to start a rip")
        raise RipError(describe(found))
