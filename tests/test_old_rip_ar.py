"""Check an old rip's AccurateRip arithmetic, against the audio shifted by hand (R204).

``old_rip/ar_sweep.py`` reads every offset's v1 off two running sums, and
``old_rip/ar_exact.py`` computes v1 and v2 over a window of the whole disc. Both
are held here to ``accuraterip_crcs`` (itself pinned to an independent C witness,
``tests/test_accuraterip_crc.py``) applied to the audio SHIFTED by hand: slicing
the disc's PCM ``o`` frames later and zero-padding past its ends. So the oracle
is the plain definition, not the algebra under test. No audio is committed (rule
8): the PCM is ``random.Random``.
"""

from __future__ import annotations

import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.accuraterip_crc import AR_GUARD_FRAMES, accuraterip_crcs
from platterpus.old_rip.ar_exact import exact_crcs
from platterpus.old_rip.ar_sweep import (
    AR_SWEEP_RANGE,
    frames_of,
    prefix_sums,
    sweep_offsets,
    track_windows,
    v2_may_be,
)

#: Three tracks of 11, 7 and 12 sectors: long enough for the guard bands.
_LENGTHS: list[int] = [11 * 588, 7 * 588, 12 * 588]
_STARTS: list[int] = [0, _LENGTHS[0], _LENGTHS[0] + _LENGTHS[1]]
_TOTAL: int = sum(_LENGTHS)
_DISC: bytes = random.Random(20261205).randbytes(4 * _TOTAL)


def _shifted_track(
    disc: bytes, starts: list[int], total: int, track: int, offset: int
) -> bytes:
    """Track ``track``'s PCM read ``offset`` frames later, zeros past the disc."""
    index = track - 1
    start = starts[index] + offset
    end = (starts[index + 1] if index + 1 < len(starts) else total) + offset
    before = max(0, -start)
    after = max(0, end - total)
    body = disc[max(0, start) * 4 : min(end, total) * 4]
    return b"\0" * (4 * before) + body + b"\0" * (4 * after)


def _chunks(disc: bytes, size: int) -> list[bytes]:
    return [disc[i : i + size] for i in range(0, len(disc), size)]


@pytest.mark.parametrize("offset", [0, 1, -1, 7, -588, 1000, -2939, 2939])
def test_the_sweep_and_the_exact_pass_equal_the_shifted_audios_checksums(
    offset: int,
) -> None:
    sweep, seen = sweep_offsets(_chunks(_DISC, 4 * 5000), _STARTS, _TOTAL)
    exact = exact_crcs(_chunks(_DISC, 4 * 3001), _STARTS, _TOTAL, [offset])
    assert seen == _TOTAL
    for track in (1, 2, 3):
        oracle = accuraterip_crcs(
            _shifted_track(_DISC, _STARTS, _TOTAL, track, offset), track, 3
        )
        assert oracle is not None
        assert sweep[track - 1][offset].v1 == oracle.v1, (track, offset)
        assert v2_may_be(sweep[track - 1][offset], oracle.v2), (track, offset)
        assert exact[(track, offset)] == oracle, (track, offset)


def test_the_exact_pass_at_offset_zero_is_each_files_own_checksum() -> None:
    exact = exact_crcs([_DISC], _STARTS, _TOTAL, [0])
    for track in (1, 2, 3):
        own = _DISC[
            _STARTS[track - 1] * 4 : (_STARTS[track - 1] + _LENGTHS[track - 1]) * 4
        ]
        assert exact[(track, 0)] == accuraterip_crcs(own, track, 3)


def test_the_sweep_covers_the_whole_guard_band_and_no_further() -> None:
    sweep, _ = sweep_offsets([_DISC], _STARTS, _TOTAL)
    for track in (1, 2, 3):
        assert min(sweep[track - 1]) == -AR_SWEEP_RANGE
        assert max(sweep[track - 1]) == AR_SWEEP_RANGE
    assert AR_SWEEP_RANGE == AR_GUARD_FRAMES - 1 == 2939


def test_audio_that_never_arrived_is_not_measured() -> None:
    """A short decode leaves the windows past it unmeasured, never zero-filled.

    The last track's window ends 2940 frames before the disc does; 3000 frames
    missing leave it measurable only where it ends 60 frames earlier or more.
    """
    cut = _DISC[: 4 * (_TOTAL - 3000)]
    sweep, seen = sweep_offsets([cut], _STARTS, _TOTAL)
    exact = exact_crcs([cut], _STARTS, _TOTAL, [0])
    assert seen == _TOTAL - 3000
    assert max(sweep[2]) == -60
    assert 0 not in sweep[2]
    assert exact[(3, 0)] is None
    assert exact[(1, 0)] is not None


def test_a_chunk_split_inside_a_frame_keeps_the_frames_aligned() -> None:
    odd = [_DISC[:4001], _DISC[4001:9999], _DISC[9999:]]
    assert b"".join(w.tobytes() for w in frames_of(odd)) == _DISC
    assert exact_crcs(odd, _STARTS, _TOTAL, [5]) == exact_crcs(
        [_DISC], _STARTS, _TOTAL, [5]
    )


def test_a_window_outside_the_disc_has_no_value() -> None:
    windows = track_windows(_STARTS, _TOTAL)
    assert windows[0].first == AR_GUARD_FRAMES - 1
    exact = exact_crcs([_DISC], _STARTS, _TOTAL, [-AR_GUARD_FRAMES])
    assert exact[(1, -AR_GUARD_FRAMES)] is None


@settings(max_examples=40, deadline=None)
@given(
    data=st.binary(max_size=2000), positions=st.lists(st.integers(-5, 600), max_size=20)
)
def test_prefix_sums_never_raise_and_match_the_definition(
    data: bytes, positions: list[int]
) -> None:
    values, seen = prefix_sums([data], positions)
    words = [
        int.from_bytes(data[i : i + 4], "little") for i in range(0, len(data) - 3, 4)
    ]
    assert seen == len(words)
    for x, (p0, p1, nonzero) in values.items():
        assert p0 == sum(words[:x]) % 2**64
        assert p1 == sum(j * w for j, w in enumerate(words[:x])) % 2**64
        assert nonzero == sum(1 for w in words[:x] if w)


@settings(max_examples=30, deadline=None)
@given(
    data=st.binary(min_size=0, max_size=4 * 9000),
    starts=st.lists(st.integers(0, 9000), min_size=1, max_size=4, unique=True),
    offsets=st.lists(st.integers(-3000, 3000), max_size=3),
)
def test_the_measurements_never_raise_on_any_bytes(
    data: bytes, starts: list[int], offsets: list[int]
) -> None:
    ordered = sorted(starts)
    ordered[0] = 0
    total = max(ordered[-1] + 1, len(data) // 4)
    sweep_offsets([data], ordered, total, spread=5)
    exact_crcs([data], ordered, total, offsets)


def test_v2_follows_from_v1_high_and_the_carries_exactly() -> None:
    """The identity the v2 band rests on: v2 = v1 + high − q (mod 2**32).

    Checked by computing q (the low halves' carries) the slow way, so the band's
    algebra is held to the definition, not to itself.
    """
    sweep, _ = sweep_offsets([_DISC], _STARTS, _TOTAL, spread=3)
    for track in (1, 2, 3):
        for offset in (-3, 0, 3):
            pcm = _shifted_track(_DISC, _STARTS, _TOTAL, track, offset)
            first, last = (
                (AR_GUARD_FRAMES if track == 1 else 1),
                (len(pcm) // 4 - (AR_GUARD_FRAMES if track == 3 else 0)),
            )
            low_sum = sum(
                (m * int.from_bytes(pcm[4 * (m - 1) : 4 * m], "little")) & 0xFFFFFFFF
                for m in range(first, last + 1)
            )
            point = sweep[track - 1][offset]
            oracle = accuraterip_crcs(pcm, track, 3)
            assert oracle is not None
            carries = low_sum >> 32
            assert (point.v1 + point.high - carries) & 0xFFFFFFFF == oracle.v2


def test_the_v2_band_refuses_almost_every_other_value() -> None:
    """A random 32-bit value falls in a five-minute track's band about 4 in a million."""
    sweep, _ = sweep_offsets([_DISC], _STARTS, _TOTAL, spread=0)
    point = sweep[1][0]
    rng = random.Random(7)
    let_through = sum(v2_may_be(point, rng.getrandbits(32)) for _ in range(20000))
    assert let_through <= 2  # this track is short, so its band is a bit wider
