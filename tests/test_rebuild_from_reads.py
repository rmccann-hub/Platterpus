# SPDX-License-Identifier: GPL-3.0-only
"""One right track put together from several wrong reads (TASKS R448).

What must hold: the mix is found when, and only when, each second was read right by
some read; what is kept is the disc's own audio, byte for byte; and where AccurateRip
cannot tell, nothing is kept.
"""

from __future__ import annotations

import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus import rebuild_from_reads as rebuild
from platterpus.accuraterip_crc import accuraterip_crcs
from platterpus.rebuild_from_reads import (
    SECOND_FRAMES,
    NotRebuilt,
    ReadPool,
    RebuiltTrack,
)

_SECOND = SECOND_FRAMES * 4


def _audio(seconds: float, seed: int = 1) -> bytes:
    """Noise we made ourselves: no disc's audio is in the repository."""
    return random.Random(seed).randbytes(int(seconds * SECOND_FRAMES) * 4)


def _spoil(pcm: bytes, *at: int, by: int = 1) -> bytes:
    """``pcm`` with one frame changed in each second of ``at``, clear of its ends.

    Another place and another change in each second: equal faults at equal distances
    cancel out in AccurateRip's sums (the test of the twin, below).
    """
    out = bytearray(pcm)
    for second in at:
        start = second * _SECOND + 4 * (3_000 + 1_237 * second * second % 15_000)
        change = random.Random(100 * second + by).randbytes(4)
        out[start : start + 4] = bytes(
            a ^ (b | 1) for a, b in zip(out[start : start + 4], change, strict=True)
        )
    return bytes(out)


def _database(pcm: bytes, track: int = 2, total: int = 3) -> set[int]:
    crcs = accuraterip_crcs(pcm, track, total)
    assert crcs is not None
    return {crcs.v1, crcs.v2, 0x12345678}


def _pool(*reads: bytes, track: int = 2, total: int = 3) -> ReadPool:
    pool = ReadPool(track, total)
    for place, read in enumerate(reads, 1):
        assert pool.add(f"read {place}", read) is None
    return pool


def test_reads_that_are_all_wrong_give_the_right_track() -> None:
    right = _audio(5.5)
    pool = _pool(_spoil(right, 0, 3), _spoil(right, 3, 5), _spoil(right, 0, 5, by=2))
    found = pool.find(_database(right))
    assert isinstance(found, RebuiltTrack), found
    assert found.pcm == right
    assert found.source.reads == 3
    assert [(s.second, s.reads) for s in found.source.seconds] == [
        (0, ("read 2",)),
        (3, ("read 3",)),
        (5, ("read 1",)),
    ]
    assert found.source.mixes == 3 * 2 * 3


def test_a_majority_that_is_wrong_does_not_win() -> None:
    """The owner's track 3: more reads gave the wrong second than the right one."""
    right = _audio(3)
    wrong = _spoil(right, 1)
    found = _pool(wrong, wrong, wrong, _spoil(right, 2)).find(_database(right))
    assert isinstance(found, RebuiltTrack)
    assert found.pcm == right
    assert found.source.seconds[0].reads == ("read 4",)
    assert found.source.seconds[1].reads == ("read 1", "read 2", "read 3")


def test_a_second_never_read_right_gives_nothing() -> None:
    right = _audio(3)
    found = _pool(_spoil(right, 0, 1), _spoil(right, 1, 2)).find(_database(right))
    assert isinstance(found, NotRebuilt)
    assert "none of the 4 mixes of the 2 reads" in found.reason


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_one_checksum_alone_is_not_enough(version: str) -> None:
    right = _audio(2)
    crcs = accuraterip_crcs(right, 2, 3)
    pool = _pool(_spoil(right, 0), _spoil(right, 1))
    found = pool.find({getattr(crcs, version)})
    assert isinstance(found, NotRebuilt)


def test_a_difference_accuraterip_does_not_look_at_is_not_settled() -> None:
    """In the disc's first five sectors two reads differ, and either would match."""
    right = _audio(2)
    other = bytearray(right)
    other[40] ^= 1
    pool = _pool(right, bytes(other), track=1)
    found = pool.find(_database(right, track=1))
    assert isinstance(found, NotRebuilt)
    assert "2 of the 2 mixes match" in found.reason


def test_a_twin_whose_faults_cancel_out_is_not_kept_for_the_track() -> None:
    """AccurateRip's sums are linear: +1, -2 and +1 a second apart change neither."""
    right = bytearray(_audio(3))
    twin = bytearray(right)
    for second, change in enumerate((1, -2, 1)):
        at = second * _SECOND + 40_000
        right[at] = 100
        twin[at] = 100 + change
    assert accuraterip_crcs(bytes(twin), 2, 3) == accuraterip_crcs(bytes(right), 2, 3)
    found = _pool(bytes(right), bytes(twin)).find(_database(bytes(right)))
    assert isinstance(found, NotRebuilt)
    assert "2 of the 8 mixes match" in found.reason


def test_one_number_for_both_checksums_is_one_witness() -> None:
    """Near silence: every product fits 32 bits, so v2 is v1 and proves nothing more."""
    silence = bytearray(2 * _SECOND)
    silence[400] = 7
    right = bytes(silence)
    crcs = accuraterip_crcs(right, 2, 3)
    assert crcs is not None and crcs.v1 == crcs.v2
    wrong = bytearray(right)
    wrong[_SECOND + 8] = 1
    found = _pool(bytes(wrong), right).find({crcs.v1})
    assert isinstance(found, NotRebuilt)
    assert "one witness" in found.reason


def test_too_many_mixes_are_said_and_not_searched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    right = _audio(3)
    pool = _pool(_spoil(right, 0, 1, 2), right)
    monkeypatch.setattr(rebuild, "MAX_MIXES", 7)
    found = pool.find(_database(right))
    assert isinstance(found, NotRebuilt)
    assert "8 mixes, more than the 7" in found.reason
    monkeypatch.setattr(rebuild, "MAX_MIXES", 8)
    assert isinstance(pool.find(_database(right)), RebuiltTrack)


def test_a_read_that_cannot_be_compared_is_left_out() -> None:
    right = _audio(2)
    pool = _pool(_spoil(right, 0))
    assert "bytes long" in (pool.add("short", right[:-4]) or "")
    assert "whole stereo frames" in (pool.add("odd", right[:-1]) or "")
    assert "whole stereo frames" in (pool.add("none", b"") or "")
    assert pool.reads == 1
    assert "not on this disc" in (ReadPool(4, 3).add("x", right) or "")
    empty = ReadPool(1, 3).find({1})
    assert isinstance(empty, NotRebuilt) and empty.mixes == 0


def test_nothing_in_the_database_is_said() -> None:
    found = _pool(_audio(1)).find(())
    assert isinstance(found, NotRebuilt)
    assert "no checksum for this track" in found.reason


@settings(max_examples=40, deadline=None)
@given(
    spoiled=st.lists(
        st.dictionaries(st.integers(0, 3), st.integers(1, 3), max_size=4),
        min_size=1,
        max_size=6,
    ),
    place=st.sampled_from([(1, 1), (1, 3), (2, 3), (3, 3)]),
)
def test_found_exactly_when_every_second_was_read_right_once(
    spoiled: list[dict[int, int]], place: tuple[int, int]
) -> None:
    """The whole rule, over any mixture of faults, for the disc's ends too."""
    track, total = place
    right = _audio(3.5, seed=7)
    pool = ReadPool(track, total)
    for number, faults in enumerate(spoiled):
        read = right
        for second, by in faults.items():
            read = _spoil(read, second, by=by)
        assert pool.add(f"read {number}", read) is None
    found = pool.find(_database(right, track, total))
    if all(any(s not in faults for faults in spoiled) for s in range(4)):
        assert isinstance(found, RebuiltTrack), found
        assert found.pcm == right
        assert found.crcs == accuraterip_crcs(right, track, total)
    else:
        assert isinstance(found, NotRebuilt)


@settings(max_examples=60, deadline=None)
@given(
    reads=st.lists(st.binary(max_size=64), max_size=5),
    track=st.integers(-1, 4),
    total=st.integers(-1, 4),
    database=st.sets(st.integers(0, 0xFFFFFFFF), max_size=4),
)
def test_any_bytes_give_an_answer_and_no_exception(
    reads: list[bytes], track: int, total: int, database: set[int]
) -> None:
    pool = ReadPool(track, total)
    for number, read in enumerate(reads):
        pool.add(str(number), read)
    assert isinstance(pool.find(database), RebuiltTrack | NotRebuilt)
