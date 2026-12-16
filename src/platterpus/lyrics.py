# SPDX-License-Identifier: GPL-3.0-only
"""Lyrics after a rip, when the person asked for them (TASKS R352).

The owner, 2026-12-12: *"Off by default, opt in (Recommended)"*. With Settings'
*Lyrics* box ticked and a disc MusicBrainz identified, the post-rip daemon asks
LRCLIB (``adapters/lrclib.py``) for each track this rip wrote and, **only on an
exact match**, writes the words into that track's FLAC master:

* ``LYRICS``: the plain words;
* ``SYNCEDLYRICS``: the same words with a timestamp per line (LRC), when LRCLIB
  has them.

**Asked by the file's own tags.** Each FLAC's ``TITLE``, ``ARTIST`` and
``ALBUM`` and its length in seconds, read back from the file with ``metaflac``,
are the question. So the lyrics written into a file are the ones for exactly
what that file says it is, whatever was edited in the track list before the rip.

**Written through the metaflac adapter**, the one way a FLAC's tags are written
after the rip (unknown-album tags, the colon net), after the cover is embedded
and before the copies are made: every copy is derived from its FLAC
(Critical rule 4), so the copies take the words from there. Opus and Vorbis
carry both tags as they are, ALAC and AAC carry ``LYRICS`` as the iTunes
``©lyr`` atom, and an MP3 gets them in ID3's ``USLT`` frame
(``adapters/id3_lyrics.py``); WAV keeps none (measured, ffmpeg 6.1.1, 2026-12-16;
``adapters/transcode.py`` says each).

Best-effort, like the cover: a rip with no lyrics is still a perfect rip, so
nothing here raises into the daemon (:func:`run_guarded`), and every track's
outcome is said, with LRCLIB's own words where it gave any.

Never a real song's words in this repository or its tests (Critical rule 8).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Protocol

from platterpus.adapters import lrclib
from platterpus.adapters.lrclib import LyricsAnswer
from platterpus.adapters.lrclib_query import LyricsQuery, query_problem
from platterpus.adapters.metaflac import MetaflacError
from platterpus.parsers.lrclib_reply import MAX_LYRICS_BYTES

log = logging.getLogger(__name__)

#: The two tags written into a FLAC (and so into Opus and Vorbis copies).
LYRICS_TAG: Final[str] = "LYRICS"
SYNCED_LYRICS_TAG: Final[str] = "SYNCEDLYRICS"

#: Outcomes of our own, beside LRCLIB's (``lrclib.FOUND`` and the rest).
WRITTEN: Final[str] = "written"
WRITE_FAILED: Final[str] = "write-failed"
FILE_UNREAD: Final[str] = "file-unread"


class TagStore(Protocol):
    """The part of :class:`~platterpus.adapters.metaflac.MetaflacAdapter` used."""

    def read_tags(self, flac_path: Path) -> dict[str, str]: ...

    def stream_seconds(self, flac_path: Path) -> float | None: ...

    def write_tags(self, flac_path: Path, tags: dict[str, str]) -> None: ...


@dataclass(frozen=True)
class TrackLyrics:
    """What happened for one FLAC."""

    file_name: str
    outcome: str
    detail: str = ""
    #: True when ``SYNCEDLYRICS`` was written as well as ``LYRICS``.
    timed: bool = False


@dataclass(frozen=True)
class LyricsResult:
    """Every track's outcome, in file order; ``error`` when the step itself failed."""

    tracks: tuple[TrackLyrics, ...] = ()
    error: str = ""

    @property
    def written(self) -> int:
        return sum(1 for t in self.tracks if t.outcome == WRITTEN)

    def lines(self) -> tuple[str, ...]:
        """The lines the log view shows: a summary, then each track not written.

        Tracks that were never asked share one line, since they share a reason.
        """
        if self.error:
            return (f"Lyrics (LRCLIB): not looked up: {self.error}",)
        if not self.tracks:
            return ("Lyrics (LRCLIB): this rip wrote no FLAC to look up.",)
        timed = sum(1 for t in self.tracks if t.outcome == WRITTEN and t.timed)
        summary = (
            f"Lyrics (LRCLIB): written to {self.written} of {len(self.tracks)} "
            f"track(s), {timed} with timed text; only an exact match is written."
        )
        lines = [summary]
        unasked = [t for t in self.tracks if t.outcome == lrclib.NOT_ASKED]
        for track in self.tracks:
            if track.outcome not in (WRITTEN, lrclib.NOT_ASKED):
                lines.append(f"  {track.file_name}: {track.detail}")
        if unasked:
            lines.append(f"  {len(unasked)} track(s) {unasked[0].detail}")
        return tuple(lines)


def wanted(setting_on: bool, release_id: str) -> bool:
    """Whether a rip looks lyrics up: the setting is on AND the disc was
    identified. Pure. An unidentified disc's tags are placeholders, and asking
    an outside service about "Unknown Album" would only spend its allowance."""
    return bool(setting_on) and bool((release_id or "").strip())


def plan_sentence(setting_on: bool, release_id: str) -> str:
    """What the tag view says about lyrics before the rip (TASKS R351). Pure."""
    if not setting_on:
        return "No lyrics are looked up (Settings: Lyrics, off)."
    if not wanted(setting_on, release_id):
        return (
            "No lyrics are looked up: lyrics are looked up only for a disc "
            "MusicBrainz identified."
        )
    return (
        f"After the rip, LRCLIB is asked for each track's lyrics; on an exact "
        f"match (title, artist, album and length), {LYRICS_TAG} and, when it has "
        f"timed text, {SYNCED_LYRICS_TAG} are written (written by Platterpus "
        "after the rip)."
    )


def tags_for(answer: LyricsAnswer) -> dict[str, str]:
    """The tags an answer writes: none unless it was an exact match. Pure."""
    if not answer.found:
        return {}
    tags: dict[str, str] = {}
    if answer.plain:
        tags[LYRICS_TAG] = answer.plain
    if answer.synced:
        tags[SYNCED_LYRICS_TAG] = answer.synced
    return tags


def tag_value_problem(name: str, value: str) -> str:
    """Why ``value`` cannot go into ``metaflac --set-tag``, or "". Pure.

    The argv chokepoint for this step: a NUL cannot be in an argument at all,
    and one argument may not pass Linux's 128 KiB limit, so a value over
    :data:`MAX_LYRICS_BYTES` is refused here whatever the parser screened.
    """
    if "\x00" in value:
        return f"{name} holds a NUL character"
    size = len(value.encode("utf-8", errors="replace"))
    if size > MAX_LYRICS_BYTES:
        return f"{name} is {size} bytes, over the {MAX_LYRICS_BYTES}-byte limit"
    return ""


def query_for(tags: Mapping[str, str], seconds: float) -> LyricsQuery:
    """The question for one file, from its own tags (any letter case) and length.

    The track's ``ARTIST``, which cyanrip fills from the album artist when a
    track has none of its own; ``ALBUMARTIST`` only if the file has no ARTIST.
    """
    upper = {str(k).upper(): str(v) for k, v in tags.items()}
    return LyricsQuery(
        title=upper.get("TITLE", ""),
        artist=upper.get("ARTIST", "") or upper.get("ALBUMARTIST", ""),
        album=upper.get("ALBUM", ""),
        duration_s=seconds,
    )


def look_up_and_write(
    flac_files: Sequence[Path],
    metaflac: TagStore,
    *,
    fetcher: lrclib.Fetcher | None = None,
    sleeper: lrclib.Sleeper = time.sleep,
) -> LyricsResult:
    """Ask LRCLIB about each FLAC and write the exact matches (WORKER THREAD).

    Three passes: read every file's tags and length, ask about the ones that can
    be asked (one at a time, as LRCLIB asks), then write. Never raises for a
    metaflac failure: that file's outcome says it.
    """
    outcomes: dict[Path, TrackLyrics] = {}
    to_ask: list[tuple[Path, LyricsQuery]] = []
    for path in flac_files:
        try:
            tags = metaflac.read_tags(path)
            seconds = metaflac.stream_seconds(path)
        except MetaflacError as exc:
            outcomes[path] = TrackLyrics(path.name, FILE_UNREAD, f"not asked: {exc}")
            continue
        if seconds is None:
            outcomes[path] = TrackLyrics(
                path.name, FILE_UNREAD, "not asked: its length could not be read"
            )
            continue
        query = query_for(tags, seconds)
        problem = query_problem(query)
        if problem:
            outcomes[path] = TrackLyrics(
                path.name, lrclib.REFUSED, f"not asked: {problem}"
            )
            continue
        to_ask.append((path, query))
    answers = lrclib.ask_in_turn(
        [query for _path, query in to_ask], fetcher=fetcher, sleeper=sleeper
    )
    for (path, _query), answer in zip(to_ask, answers, strict=True):
        outcomes[path] = _write(path, answer, metaflac)
    tracks = tuple(outcomes[path] for path in flac_files if path in outcomes)
    for track in tracks:
        log.info("lyrics: %s: %s (%s)", track.file_name, track.outcome, track.detail)
    return LyricsResult(tracks=tracks)


def _write(path: Path, answer: LyricsAnswer, metaflac: TagStore) -> TrackLyrics:
    """Write ``answer``'s tags into ``path`` when it was an exact match."""
    tags = tags_for(answer)
    if not tags:
        return TrackLyrics(path.name, answer.outcome, answer.detail)
    for name, value in tags.items():
        problem = tag_value_problem(name, value)
        if problem:
            return TrackLyrics(path.name, WRITE_FAILED, f"not written: {problem}")
    try:
        metaflac.write_tags(path, tags)
    except MetaflacError as exc:
        return TrackLyrics(path.name, WRITE_FAILED, f"not written: {exc}")
    return TrackLyrics(
        path.name,
        WRITTEN,
        f"{answer.detail} (LRCLIB record {answer.record_id})",
        timed=SYNCED_LYRICS_TAG in tags,
    )


def run_guarded(
    flac_files: Sequence[Path],
    metaflac: TagStore,
    *,
    fetcher: lrclib.Fetcher | None = None,
) -> LyricsResult:
    """:func:`look_up_and_write` for the post-rip daemon: never raises."""
    try:
        return look_up_and_write(flac_files, metaflac, fetcher=fetcher)
    except Exception as exc:  # noqa: BLE001 — lyrics are a bonus; a bug here must not stop the copies after it
        log.exception("lyrics lookup failed unexpectedly")
        return LyricsResult(error=f"failed unexpectedly ({type(exc).__name__}: {exc})")
