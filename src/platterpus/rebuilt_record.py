# SPDX-License-Identifier: GPL-3.0-only
"""The record of a rebuilt track: only what is true of the new file (TASKS R448).

No log of the ripper's describes a track put together from several reads, so its
record is made here, from the album's own record and the new audio. Pure; needs numpy,
which whoever made the audio had.
"""

from __future__ import annotations

import dataclasses
import zlib

from platterpus.accuraterip_db_answer import AR_MATCHED, answer_for
from platterpus.parsers.rip_log import AccurateRipResult, TrackResult
from platterpus.rebuilt_track import RebuiltFrom


def matched_result(
    version: int, lookup: object, place: int, crc: int, text: str
) -> AccurateRipResult | None:
    """One version's result, in the shape the ripper's own line is read into.

    None when the database does not hold ``crc`` for the track after all.
    """
    answer = answer_for(lookup, place, crc)
    if answer.answer != AR_MATCHED:
        return None
    return AccurateRipResult(
        version=version,
        result=f"accurately ripped, confidence {answer.confidence}",
        confidence=answer.confidence,
        local_crc=text,
        remote_crc=text,
    )


def rebuilt_record(
    kept: TrackResult,
    pcm: bytes,
    *,
    v1: AccurateRipResult,
    v2: AccurateRipResult,
    source: RebuiltFrom,
) -> TrackResult:
    """The album's record of the track, saying only what is true of the new file.

    How a read went (its speed, its time, its counters, when it began) is said of a
    read, and this is not one, so none of the album's read's is carried over. The
    ReplayGain is the album's own, because the tags in the file are.
    """
    import numpy as np

    samples = np.frombuffer(pcm, dtype="<i2").astype(np.int32)
    return dataclasses.replace(
        kept,
        copy_crc=f"{zlib.crc32(pcm) & 0xFFFFFFFF:08X}",
        test_crc="",
        accuraterip_v1=v1,
        accuraterip_v2=v2,
        accuraterip_offset=None,
        peak_level=float(np.abs(samples).max()) / 32768 if samples.size else None,
        extraction_quality=None,
        extraction_speed=None,
        extraction_elapsed_seconds=None,
        paranoia_counts={},
        paranoia_scope="",
        rip_count=None,
        secure_rerip_converged=None,
        secure_rerip_agreement=None,
        secure_rerip_kept_read=None,
        secure_rerip_limit_stop=None,
        secure_rerip_ar_overrule=None,
        kept_read_began="",
        kept_read_began_state="",
        other_reads=(),
        other_reads_not_kept=0,
        filled_in=None,
        place_in_doubt=False,
        rebuilt=source,
    )
