# SPDX-License-Identifier: GPL-3.0-only
"""How well a release found by hand fits the disc in the drive, in words (TASKS R207).

**Why.** A disc-ID match is a match by construction: MusicBrainz attached that
disc's TOC to the release. A release found by searching, by a pasted link or by
a barcode has no such guarantee: one album is often several pressings (a
remaster, a bonus-track edition, another country's) under one name and one
barcode, and a wrong pick tags a perfect rip with another pressing's titles.
So *Find the release by hand* says, for every candidate, how its track count
and track lengths compare with the disc's own TOC (``submit_url_toc.py``), and
warns before a release that does not fit is used.

**The verdict, always a mark and words, never colour alone** (CLAUDE.md
accessibility rule 1):

* ``✓`` :data:`FITS`: as many tracks as the disc, each within
  :data:`FITS_WITHIN_MS` of the disc's length;
* ``⚠`` :data:`CLOSE`: as many tracks, but one is off by more than that and at
  most :data:`CLOSE_WITHIN_MS` (often another pressing or mastering), or the
  disc of a multi-disc set could not be told apart;
* ``⚠`` :data:`DOES_NOT_FIT`: another number of tracks, or a track off by more;
* ``ⓘ`` :data:`NOT_CHECKED`: nothing contradicts the disc, but the lengths could
  not be compared yet (the track list has not arrived, MusicBrainz has no
  lengths, or the disc's own TOC was not read). Said as such, never as a fit.

Only :data:`CLOSE` and :data:`DOES_NOT_FIT` are warned about before use
(:attr:`ReleaseFit.needs_warning`): an unchecked release is not known to be
wrong, and the window says so in words.

**Why 2 seconds, and 10.** MusicBrainz takes a CD's lengths from the TOCs
attached to it, to the 1/75 s; lengths typed from a case or a download are
whole seconds. Two seconds covers that rounding. Past ten seconds, the same
title is a different cut. Between the two, a pressing difference the person
should look at.

Pure, Qt-free, never raises (a hypothesis property, ``tests/test_release_fit.py``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from platterpus.adapters.musicbrainz_client import ReleaseSummary, TrackSummary

FITS: Final[str] = "fits"
CLOSE: Final[str] = "close"
DOES_NOT_FIT: Final[str] = "does_not_fit"
NOT_CHECKED: Final[str] = "not_checked"

#: Within this, a track's length on MusicBrainz fits the disc's.
FITS_WITHIN_MS: Final[int] = 2000
#: Past :data:`FITS_WITHIN_MS` and within this, close: look before using it.
CLOSE_WITHIN_MS: Final[int] = 10_000

#: The marks, one per verdict (WCAG 1.4.1: never colour alone).
_MARKS: Final[dict[str, str]] = {
    FITS: "✓",
    CLOSE: "⚠",
    DOES_NOT_FIT: "⚠",
    NOT_CHECKED: "ⓘ",
}


@dataclass(frozen=True)
class ReleaseFit:
    """One candidate's fit to the disc: its verdict and the sentence that says it."""

    state: str
    #: What the candidate list's Fit column shows: the mark and a few words.
    short: str
    #: The whole sentence, for the line under the list and the warning.
    words: str

    @property
    def needs_warning(self) -> bool:
        """True when the release is known not to fit, so using it is asked first."""
        return self.state in (CLOSE, DOES_NOT_FIT)


def _clock(ms: int) -> str:
    """``ms`` as m:ss, rounded to the second."""
    seconds = max(0, round(ms / 1000))
    return f"{seconds // 60}:{seconds % 60:02d}"


def _verdict(state: str, short: str, words: str) -> ReleaseFit:
    """A fit with its mark put in front of both texts."""
    mark = _MARKS[state]
    return ReleaseFit(state=state, short=f"{mark} {short}", words=f"{mark} {words}")


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def fit_of(
    summary: ReleaseSummary,
    tracks: Sequence[TrackSummary] | None,
    disc_lengths_ms: Sequence[int] | None,
    disc_track_count: int,
) -> ReleaseFit:
    """How ``summary`` (and its ``tracks``, once fetched) fits the disc. Never raises.

    ``tracks`` is None until the release's track list has been fetched for this
    disc (``release_by_mbid`` with the disc's ID and count, so a multi-disc set
    resolves to the disc it can). ``disc_lengths_ms`` is the disc's own lengths
    (None when its TOC was not read); ``disc_track_count`` is how many tracks
    the scan counted, used when the lengths are not known.
    """
    try:
        return _fit(summary, tracks, disc_lengths_ms, disc_track_count)
    except (TypeError, ValueError, AttributeError, OverflowError) as exc:
        # A typed caller cannot reach this; the property test can. The verdict
        # stays honest: nothing was compared.
        return _verdict(
            NOT_CHECKED,
            "not checked",
            f"How this release fits the disc could not be worked out ({exc}).",
        )


def _fit(
    summary: ReleaseSummary,
    tracks: Sequence[TrackSummary] | None,
    disc_lengths_ms: Sequence[int] | None,
    disc_track_count: int,
) -> ReleaseFit:
    disc_count = len(disc_lengths_ms) if disc_lengths_ms else int(disc_track_count)
    if tracks is None:
        return _fit_by_count(summary, disc_count)
    ordered = sorted(tracks, key=lambda track: int(track.number))
    if disc_count > 0 and len(ordered) != disc_count:
        return _verdict(
            DOES_NOT_FIT,
            f"{_plural(len(ordered), 'track')}, the disc has {disc_count}",
            f"Does not fit: the disc has {_plural(disc_count, 'track')}, and this "
            f"release's disc has {len(ordered)}.",
        )
    caveat = ""
    if summary.medium_undetermined:
        caveat = (
            f" Which disc of this {summary.total_discs}-disc set is in the drive "
            "could not be told, so these may be another disc's titles."
        )
    if not disc_lengths_ms:
        return _verdict(
            CLOSE if caveat else NOT_CHECKED,
            f"{_plural(len(ordered), 'track')}, lengths not compared",
            f"{_plural(len(ordered), 'track')}, as on the disc; the disc's own "
            "track lengths were not read, so they cannot be compared." + caveat,
        )
    worst_number, worst_diff, worst_ours, worst_theirs = 0, -1, 0, 0
    missing: list[int] = []
    for track, disc_ms in zip(ordered, disc_lengths_ms, strict=True):
        if track.length_ms is None or track.length_ms <= 0:
            missing.append(int(track.number))
            continue
        diff = abs(int(track.length_ms) - int(disc_ms))
        if diff > worst_diff:
            worst_number, worst_diff = int(track.number), diff
            worst_ours, worst_theirs = int(disc_ms), int(track.length_ms)
    if worst_diff < 0:
        return _verdict(
            CLOSE if caveat else NOT_CHECKED,
            f"{_plural(len(ordered), 'track')}, no lengths to compare",
            f"{_plural(len(ordered), 'track')}, as on the disc; MusicBrainz has no "
            "track lengths for this release, so they cannot be compared." + caveat,
        )
    unmeasured = ""
    if missing:
        listed = ", ".join(str(number) for number in missing)
        unmeasured = (
            f" MusicBrainz has no length for track{'s' if len(missing) > 1 else ''} "
            f"{listed}, so {'they were' if len(missing) > 1 else 'it was'} not compared."
        )
    direction = "longer" if worst_theirs > worst_ours else "shorter"
    detail = (
        f"track {worst_number} is {_clock(worst_diff)} {direction} on MusicBrainz "
        f"({_clock(worst_theirs)}, against {_clock(worst_ours)} on the disc)"
    )
    if worst_diff > CLOSE_WITHIN_MS:
        return _verdict(
            DOES_NOT_FIT,
            f"track {worst_number} is {_clock(worst_diff)} {direction}",
            f"Does not fit: {detail}." + unmeasured + caveat,
        )
    if worst_diff > FITS_WITHIN_MS:
        return _verdict(
            CLOSE,
            f"close: track {worst_number} is {round(worst_diff / 1000)} s {direction}",
            f"Close, not exact: {_plural(len(ordered), 'track')} as on the disc, but "
            f"{detail}. It may be another pressing." + unmeasured + caveat,
        )
    if caveat:
        return _verdict(
            CLOSE,
            "lengths fit; which disc is unsure",
            f"The lengths fit within {FITS_WITHIN_MS // 1000} s." + caveat,
        )
    if missing:
        return _verdict(
            NOT_CHECKED,
            "fits where lengths are known",
            f"{_plural(len(ordered), 'track')}, as on the disc; the tracks with a "
            f"length fit within {FITS_WITHIN_MS // 1000} s." + unmeasured,
        )
    return _verdict(
        FITS,
        f"fits: {_plural(len(ordered), 'track')}",
        f"Fits the disc: {_plural(len(ordered), 'track')}, each within "
        f"{FITS_WITHIN_MS // 1000} s of its length on the disc.",
    )


def _fit_by_count(summary: ReleaseSummary, disc_count: int) -> ReleaseFit:
    """The verdict from a search answer alone: track counts, no lengths yet."""
    count = summary.track_count
    discs = max(1, int(summary.total_discs))
    if discs > 1:
        return _verdict(
            NOT_CHECKED,
            f"{discs}-disc set, not checked yet",
            f"A {discs}-disc set; which of its discs fits is checked when its "
            "track lists arrive.",
        )
    if count is None:
        return _verdict(
            NOT_CHECKED,
            "track count unknown",
            "MusicBrainz does not say how many tracks this release has; it is "
            "checked when its track list arrives.",
        )
    if disc_count > 0 and count != disc_count:
        return _verdict(
            DOES_NOT_FIT,
            f"{_plural(count, 'track')}, the disc has {disc_count}",
            f"Does not fit: the disc has {_plural(disc_count, 'track')}, and this "
            f"release has {count}.",
        )
    return _verdict(
        NOT_CHECKED,
        f"{_plural(count, 'track')}, lengths not checked yet",
        f"{_plural(count, 'track')}, as on the disc; the track lengths are checked "
        "when the release's track list arrives.",
    )
