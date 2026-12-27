# SPDX-License-Identifier: GPL-3.0-only
"""Ask for the cover of a finished rip again: when it may be, and what is said (R427).

When the Cover Art Archive cannot be reached, a rip finishes without its cover.
R425 asks again within seconds; an outage of an hour outlasts that, and the only
way left to a cover was to rip the disc again. This is the way back. The job that
does it is ``cover_again_job.py``, and the window half
``ui/main_window_cover_again.py``.

**It is offered for one reason only: we never got an answer.** Not when the archive
said it has no cover, since asking twice does not change an answer, and not when
the rip's own work is still going on or a newer rip has started. Those are
:func:`blocker`'s, from what the window knows. :func:`look_at_album` then reads the
folder itself: the log is still there, every track of the rip is, and nobody has
given them a cover since. Both are asked when the offer is made and again when the
button is pressed, because a person can do any of that in between.

No Qt. Everything but :func:`look_at_album` is pure, and nothing here raises.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus import diagnostics, rip_files
from platterpus.adapters import cover_art
from platterpus.adapters.cover_art import CoverArtResult
from platterpus.flac_metadata import read_flac_metadata

#: The only reason a cover is asked for again: we never got an answer. Every other
#: one is an answer, and asking twice does not change it.
NETWORK: Final[str] = "network"

NOTHING_CHANGED: Final[str] = "Nothing was changed."
OFFER: Final[str] = (
    "ⓘ This rip has no cover: the Cover Art Archive could not be reached."
)
WORKING: Final[str] = "ⓘ Getting the cover…"

# Why it is not offered, or not done. Each finishes "The cover was not added: ".
NEWER_RIP: Final[str] = "a newer rip was started"
CLOSING: Final[str] = "Platterpus was closing"
STILL_WORKING: Final[str] = "Platterpus is still working on this rip"
NO_RECORD: Final[str] = "there is no record of this rip"
NOT_NETWORK: Final[str] = "the archive had answered about this rip"
HAS_COVER: Final[str] = "the album already has a cover"


@dataclass(frozen=True)
class CoverPlan:
    """What this rip was to do with its cover, frozen at its finish.

    Settings may change before the second try; the cover that arrives late is put
    where it would have gone on time.
    """

    mode: str
    embed: bool
    save_file: bool
    max_embed_px: int = 0
    #: The back cover and the booklet were wanted too.
    additional: bool = False


@dataclass(frozen=True)
class Album:
    """The finished rip a cover is asked for: where it is, and what it wanted."""

    log_file: Path
    rip_log: object | None
    plan: CoverPlan
    #: What the first try brought: the release it asked about, and its failures.
    first: CoverArtResult

    @property
    def folder(self) -> Path:
        """The album's folder now: its log's, which a move to the library updates."""
        return self.log_file.parent


@dataclass(frozen=True)
class Outcome:
    """What came of asking again: the row's words, and what to record."""

    text: str
    level: str
    #: The rip's new cover record, or None when the one it has still stands.
    cover: CoverArtResult | None = None
    #: The FLACs were replaced, so what was made or measured from them is old.
    tracks_changed: bool = False
    #: Whether pressing the button again could end differently.
    ask_again: bool = False


def blocker(cover: object | None, *, newest: bool, settled: bool) -> str:
    """Why a cover is not asked for again for this rip now, or ``""``. Pure.

    ``cover`` is the rip's own record of its first try. ``newest`` is whether no
    rip has started since, and ``settled`` whether the rip's own work, a move to
    the library included, is over.
    """
    if not isinstance(cover, CoverArtResult):
        return NO_RECORD
    if cover.reason != NETWORK or not cover.release_id:
        return NOT_NETWORK
    if not newest:
        return NEWER_RIP
    return "" if settled else STILL_WORKING


def look_at_album(album: Album) -> tuple[str, tuple[Path, ...]]:
    """``(why its cover may not be added, its tracks)``; ``""`` when it may.

    Reads the disk, so never on the GUI thread. Never raises.
    """
    try:
        with album.log_file.open("rb") as handle:
            handle.read(1)
    except OSError as exc:
        return f"the rip's log could not be read ({exc.strerror or exc})", ()
    found = rip_files.rip_master_files(album.folder, rip_log=album.rip_log)
    if not found.authoritative or not found.files:
        return "the rip's log does not say which tracks are its own", ()
    if found.missing:
        return f"{len(found.missing)} of the rip's tracks are not in its folder", ()
    if album.plan.embed:
        for track in found.files:
            held = read_flac_metadata(track)
            if held.problem:
                return f"{track.name} could not be read: {held.problem}", ()
            if held.pictures:
                return HAS_COVER, ()
    elif cover_art.picture_there(album.folder, "cover") is not None:
        return HAS_COVER, ()
    return "", found.files


def not_added(reason: str, *, ask_again: bool = True) -> Outcome:
    """The words for a cover that was not added; the album is as it was."""
    return Outcome(
        f"⚠ The cover was not added: {reason}. {NOTHING_CHANGED}",
        "warn",
        ask_again=ask_again,
    )


def no_picture(cover: CoverArtResult) -> Outcome:
    """The words for a second request that brought no picture either."""
    said = diagnostics.bounded_chars(cover.error, head=160, tail=40)
    if cover.reason == NETWORK:
        return Outcome(
            "⚠ Still no cover: the Cover Art Archive could not be reached "
            f"({said or 'no reason given'}). {NOTHING_CHANGED}",
            "warn",
            ask_again=True,
        )
    if cover.reason == "404":
        return Outcome(
            f"ⓘ The Cover Art Archive has no cover for this release. {NOTHING_CHANGED}",
            "neutral",
        )
    return Outcome(
        "⚠ Still no cover: what the Cover Art Archive sent could not be used "
        f"({said or cover.reason}). {NOTHING_CHANGED}",
        "warn",
    )


def added(cover: CoverArtResult, not_saved: str, tracks_changed: bool) -> Outcome:
    """The words for a cover that is in the album now, and what fell short."""
    done: list[str] = []
    if tracks_changed:
        many = cover.embedded_count
        done.append(f"added to {many} track{'' if many == 1 else 's'}")
    if cover.saved_as:
        done.append(f"saved as {cover.saved_as}")
    text = f"Cover {' and '.join(done)}."
    if not_saved:
        text += f" But {not_saved}."
    if cover.additional_failed:
        text += " Some of the back cover or booklet could not be fetched."
    short = bool(not_saved or cover.additional_failed)
    cover.message = f"{'⚠' if short else '✓'} {text}"
    return Outcome(
        cover.message,
        "warn" if short else "ok",
        cover=cover,
        tracks_changed=tracks_changed,
    )
