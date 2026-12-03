# SPDX-License-Identifier: GPL-3.0-only
"""Each track's ``encode_failures``, read from cyanrip's embedded record (TASKS R160).

**What the field is** (the fork's ``cyanrip@ce0be45:src/diagnostics.c:842``, per
``rip.track_state`` row since ``cyanrip-diagnostics/8``): how many of a track's
encoders failed when cyanrip joined them (``src/cyanrip_main.c:5713-5721``, one
count per output format). The log's footer ``Encoder errors: N tracks failed (…)``
counts the tracks where it is non-zero (``src/cyanrip_log.c:366-440``), and its
track list can be cut short (``list truncated``); the record names every track.
So the report carries the per-track counts and compares the two, saying both
when they disagree, never preferring one.

**Tri-state.** ``read``: the album pass's record was embedded and its rows carry
the key. ``not_present``: embedded, and no row carries it (a build before ``/8``).
``not_determined``: no record was embedded, so the record says nothing either way;
never "no encoder failed".

Pure, Qt-free, never raises. The record comes from
:mod:`platterpus.record_embed`, which read it on the rip worker's thread.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final, TypedDict

from platterpus.record_embed import STATE_EMBEDDED, EmbeddedRecord, album_record

#: The album pass's record was embedded and its rows carry the key.
ENCODE_READ: Final[str] = "read"
#: The record was embedded and no row carries the key: a build before ``/8``.
ENCODE_NOT_PRESENT: Final[str] = "not_present"
#: No album pass record was embedded, so the record says nothing either way.
ENCODE_NOT_DETERMINED: Final[str] = "not_determined"


class EncodeFailuresTrackEntry(TypedDict):
    track: int
    #: How many of the track's encoders failed; None where the row's value is
    #: missing or not a count.
    encode_failures: int | None


class EncodeFailuresBlock(TypedDict):
    """The report's ``rip.encode_failures`` (schema v49), from the album pass's
    record, beside the log's ``Encoder errors:`` count."""

    #: :data:`ENCODE_READ`, :data:`ENCODE_NOT_PRESENT` or :data:`ENCODE_NOT_DETERMINED`.
    state: str
    tracks: list[EncodeFailuresTrackEntry]
    #: Tracks with at least one failed encoder, and the failures summed; None
    #: unless ``state`` is read and every row carries a count.
    tracks_failed: int | None
    failures_total: int | None
    log_encoder_failed_tracks: int | None
    #: Tri-state: ``tracks_failed`` equals the log's count; None unless both known.
    agrees_with_log: bool | None
    sentence: str


def _count(value: object) -> int | None:
    """A non-negative count, or None: a bool is not one, and null is not 0."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def encode_failures(album: EmbeddedRecord | None) -> tuple[str, dict[int, int | None]]:
    """``(state, {track: encode_failures})`` from the album pass's record. Pure.

    Every ``track_state`` row with an integer ``number`` is listed; its count is
    None where the row's value is missing or not a count. ``state`` is
    :data:`ENCODE_NOT_PRESENT` when no row carries the key at all.
    """
    if album is None or album.state != STATE_EMBEDDED or album.value is None:
        return ENCODE_NOT_DETERMINED, {}
    rip = album.value.get("rip")
    rows = rip.get("track_state") if isinstance(rip, Mapping) else None
    found: dict[int, int | None] = {}
    any_key = False
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, Mapping):
            continue
        number = row.get("number")
        if not isinstance(number, int) or isinstance(number, bool):
            continue
        any_key = any_key or "encode_failures" in row
        found[number] = _count(row.get("encode_failures"))
    if not any_key:
        return ENCODE_NOT_PRESENT, {}
    return ENCODE_READ, found


def count_for(counts: Mapping[int, int | None], number: object) -> int | None:
    """``number``'s count in :func:`encode_failures`'s map, or None. Pure.

    A track number that is not an integer (a malformed track) has no count.
    """
    if not isinstance(number, int) or isinstance(number, bool):
        return None
    return counts.get(number)


def _tracks(numbers: Sequence[int]) -> str:
    return ("track " if len(numbers) == 1 else "tracks ") + ", ".join(
        str(n) for n in numbers
    )


def encode_failures_block(
    records: Sequence[EmbeddedRecord] | None, *, log_failed_tracks: int | None
) -> EncodeFailuresBlock:
    """The report's ``rip.encode_failures`` (schema v49). Pure; never raises.

    ``log_failed_tracks`` is the footer's ``Encoder errors:`` count
    (``RipLog.encoder_failed_tracks``), None when the log printed none we read.
    """
    album = album_record(records)
    state, found = encode_failures(album)
    rows: list[EncodeFailuresTrackEntry] = [
        {"track": n, "encode_failures": c} for n, c in sorted(found.items())
    ]
    failed = [n for n, c in sorted(found.items()) if c]
    # A row with no count leaves the totals a floor, so nothing is compared.
    uncounted = [n for n, c in sorted(found.items()) if c is None]
    counted = state == ENCODE_READ and not uncounted
    tracks_failed = len(failed) if counted else None
    total = sum(c for c in found.values() if c) if counted else None
    agrees = (
        tracks_failed == log_failed_tracks
        if tracks_failed is not None and log_failed_tracks is not None
        else None
    )
    if state == ENCODE_NOT_DETERMINED:
        why = album.state if album is not None else "no record was read"
        sentence = (
            "Which tracks' encoders failed is not determined from cyanrip's record: "
            f"the album pass's record was not embedded ({why})."
        )
    elif state == ENCODE_NOT_PRESENT:
        sentence = (
            "cyanrip's record carries no encode_failures (a build before "
            "cyanrip-diagnostics/8), so it does not say which tracks' encoders failed."
        )
    elif failed:
        sentence = f"cyanrip's record says an encoder failed on {_tracks(failed)}"
        sentence += (
            f" ({total} failure{'s' if total != 1 else ''} in all)." if total else "."
        )
    elif uncounted:
        sentence = "cyanrip's record names no track whose encoder failed."
    else:
        sentence = "cyanrip's record says no track's encoder failed."
    if uncounted:
        sentence += (
            f" Its row for {_tracks(uncounted)} carries no count, so how many tracks "
            "failed is not determined from it."
        )
    if agrees is False:
        sentence += (
            f" The log's `Encoder errors:` line counts {log_failed_tracks} failed "
            f"track{'s' if log_failed_tracks != 1 else ''}, which does not agree."
        )
    return {
        "state": state,
        "tracks": rows,
        "tracks_failed": tracks_failed,
        "failures_total": total,
        "log_encoder_failed_tracks": log_failed_tracks,
        "agrees_with_log": agrees,
        "sentence": sentence,
    }
