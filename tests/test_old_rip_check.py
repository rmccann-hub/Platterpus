"""Check an old rip end to end, on generated PCM and fake databases (TASKS R204).

Every tool the check reaches is injected (``old_rip.check.CheckTools``): the
"FLAC" files here are raw PCM written to a temporary folder, decoded by slicing,
and the databases are fakes holding the checksums of a REFERENCE disc. A rip is
then made from the same master audio at the right offset, at a wrong one, or with
damaged samples, and the check must say which. The oracle for "the right
checksums" is ``accuraterip_crcs`` (pinned to an independent C witness) of the
reference audio, never the code under test. No audio is committed (rule 8):
``random.Random`` makes it.
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from platterpus.accuraterip_crc import accuraterip_crcs
from platterpus.adapters.accuraterip_db import (
    AccurateRipDbClient,
    AccurateRipDiscId,
    DbarLookup,
    LookupState,
)
from platterpus.adapters.ctdb_client import CTDBClient, CtdbLookupResult
from platterpus.ctdb.toc import DiscToc
from platterpus.old_rip.check import CD_SHAPE, CheckTools, OldRipCheck, run_check
from platterpus.old_rip.folder import FolderPlan, plan_folder, read_folder
from platterpus.old_rip.judge import NOT_IN_DATABASE, SHIFTED, VERIFIED, WRONG
from platterpus.old_rip.wording import report_text
from platterpus.parsers.accuraterip_dbar import DbarResponse, DbarTrack

#: Three tracks of 9, 6 and 8 sectors.
LENGTHS: list[int] = [9 * 588, 6 * 588, 8 * 588]
TOTAL: int = sum(LENGTHS)
#: Where the reference disc sits in the master audio: room to shift either way.
AT: int = 4000
MASTER: bytes = random.Random(20261205).randbytes(4 * (TOTAL + 2 * AT))
REFERENCE: bytes = MASTER[4 * AT : 4 * (AT + TOTAL)]


def _tracks(disc: bytes) -> list[bytes]:
    out, cursor = [], 0
    for frames in LENGTHS:
        out.append(disc[4 * cursor : 4 * (cursor + frames)])
        cursor += frames
    return out


def rip_at(shift: int) -> bytes:
    """A rip of the master with ``shift`` extra frames at the front (+) or missing (-)."""
    start = AT - shift
    return MASTER[4 * start : 4 * (start + TOTAL)]


class FakeAccurateRip(AccurateRipDbClient):
    """Holds the reference disc's v2 checksums, confidence 7, for every track."""

    def __init__(self, state: LookupState = LookupState.FOUND) -> None:
        self.state = state
        self.asked: list[tuple[AccurateRipDiscId, int]] = []

    def lookup(self, disc: AccurateRipDiscId, track_count: int) -> DbarLookup:
        self.asked.append((disc, track_count))
        if self.state is not LookupState.FOUND:
            return DbarLookup(self.state, reason="fake")
        entries = []
        for number, pcm in enumerate(_tracks(REFERENCE), start=1):
            crcs = accuraterip_crcs(pcm, number, 3)
            assert crcs is not None
            entries.append(DbarTrack(confidence=7, crc=crcs.v2, frame450_crc=0))
        response = DbarResponse(3, disc.id1, disc.id2, disc.cddb, tuple(entries))
        return DbarLookup(LookupState.FOUND, responses=(response,), complete=True)


class EmptyCtdb(CTDBClient):
    def lookup(self, toc: DiscToc) -> CtdbLookupResult:
        return CtdbLookupResult(entries=())


def write_rip(folder: Path, disc: bytes) -> FolderPlan:
    """The rip as three "FLAC" files (raw PCM), and the folder's plan."""
    folder.mkdir(parents=True, exist_ok=True)
    for number, pcm in enumerate(_tracks(disc), start=1):
        (folder / f"{number:02d} - Song.flac").write_bytes(pcm)
    plan = plan_folder(read_folder(folder))
    assert isinstance(plan, FolderPlan)
    return plan


def raw_decode(path: Path, skip: int, until: int) -> bytes:
    return path.read_bytes()[4 * skip : 4 * until]


def tools(
    ar: AccurateRipDbClient | None = None, *, cancelled: bool = False
) -> CheckTools:
    return CheckTools(
        total_samples=lambda p: p.stat().st_size // 4,
        stream_shape=lambda _p: CD_SHAPE,
        decode_span=raw_decode,
        accuraterip=ar or FakeAccurateRip(),
        ctdb=EmptyCtdb(),
        cancelled=lambda: cancelled,
    )


def test_a_rip_at_the_right_offset_is_verified(tmp_path: Path) -> None:
    check = run_check(write_rip(tmp_path / "rip", rip_at(0)), tools())
    assert [t.verdict for t in check.tracks] == [VERIFIED] * 3
    assert all(t.confidence == 7 and t.by == "AccurateRip" for t in check.tracks)
    assert check.verdict == VERIFIED
    assert check.offset is None
    assert not check.can_fix_offset
    assert "✓ Every track (3) is verified." in report_text(check, _now(), version="t")


@pytest.mark.parametrize("shift", [30, -588, 1234, -2939])
def test_a_rip_at_a_wrong_offset_is_found_and_named(tmp_path: Path, shift: int) -> None:
    check = run_check(write_rip(tmp_path / "rip", rip_at(shift)), tools())
    assert check.offset is not None
    assert check.offset.offset == shift
    assert [t.verdict for t in check.tracks] == [SHIFTED] * 3
    assert check.can_fix_offset
    text = report_text(check, _now(), version="t")
    assert f"moved {shift:+,} samples" in text
    assert "Write corrected copies" in text


def test_damaged_samples_make_one_track_wrong(tmp_path: Path) -> None:
    damaged = bytearray(rip_at(0))
    middle = 4 * (LENGTHS[0] + 1000)  # inside track 2
    damaged[middle : middle + 8] = b"\x01\x02\x03\x04\x05\x06\x07\x08"
    check = run_check(write_rip(tmp_path / "rip", bytes(damaged)), tools())
    assert [t.verdict for t in check.tracks] == [VERIFIED, WRONG, VERIFIED]
    assert check.offset is None  # tracks match at 0, so no offset is sought
    assert check.verdict == WRONG
    assert "Rip this track again" in report_text(check, _now(), version="t")


def test_a_disc_neither_database_holds_says_so(tmp_path: Path) -> None:
    ar = FakeAccurateRip(LookupState.NOT_IN_DATABASE)
    check = run_check(write_rip(tmp_path / "rip", rip_at(0)), tools(ar))
    assert [t.verdict for t in check.tracks] == [NOT_IN_DATABASE] * 3
    assert "Neither AccurateRip nor CTDB holds this disc" in report_text(
        check, _now(), version="t"
    )


def test_the_disc_is_asked_about_by_the_id_its_toc_gives(tmp_path: Path) -> None:
    ar = FakeAccurateRip()
    run_check(write_rip(tmp_path / "rip", rip_at(0)), tools(ar))
    assert len(ar.asked) == 1
    assert ar.asked[0][1] == 3


def test_a_cancel_stops_the_check_and_decides_nothing(tmp_path: Path) -> None:
    check = run_check(write_rip(tmp_path / "rip", rip_at(0)), tools(cancelled=True))
    assert check.cancelled
    assert check.tracks == ()
    assert check.verdict == "not_determined"


def test_a_file_that_is_not_whole_sectors_is_refused_by_name(tmp_path: Path) -> None:
    plan = write_rip(tmp_path / "rip", rip_at(0))
    odd = plan.folder / plan.files[1]
    odd.write_bytes(odd.read_bytes()[:-4])
    check = run_check(plan, tools())
    assert plan.files[1] in check.problem
    assert "whole number of CD sectors" in check.problem


def test_audio_that_is_not_cd_audio_is_refused(tmp_path: Path) -> None:
    plan = write_rip(tmp_path / "rip", rip_at(0))
    t = tools()
    hi_res = CheckTools(
        total_samples=t.total_samples,
        stream_shape=lambda _p: (96000, 24, 2),
        decode_span=t.decode_span,
        accuraterip=t.accuraterip,
        ctdb=t.ctdb,
    )
    check = run_check(plan, hi_res)
    assert "only CD audio" in check.problem
    assert isinstance(check, OldRipCheck)


def _now():  # type: ignore[no-untyped-def]  # a fixed clock for the report
    from datetime import UTC, datetime

    return datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)


def test_a_whole_disc_image_and_its_cue_are_checked_track_by_track(
    tmp_path: Path,
) -> None:
    """One file, the tracks marked by the cue: each decoded on its own span."""
    folder = tmp_path / "image"
    folder.mkdir()
    (folder / "Album.flac").write_bytes(rip_at(0))
    starts = [0, LENGTHS[0] // 588, (LENGTHS[0] + LENGTHS[1]) // 588]
    cue = 'FILE "Album.wav" WAVE\n' + "".join(
        f"  TRACK {n:02d} AUDIO\n    INDEX 01 00:{s // 75:02d}:{s % 75:02d}\n"
        for n, s in enumerate(starts, start=1)
    )
    (folder / "Album.cue").write_text(cue, encoding="utf-8")
    spans: list[tuple[int, int]] = []

    def decode(path: Path, skip: int, until: int) -> bytes:
        spans.append((skip, until))
        return raw_decode(path, skip, until)

    plan = plan_folder(read_folder(folder))
    assert isinstance(plan, FolderPlan)
    t = tools()
    check = run_check(
        plan,
        CheckTools(t.total_samples, t.stream_shape, decode, t.accuraterip, t.ctdb),
    )
    assert [j.verdict for j in check.tracks] == [VERIFIED] * 3
    assert spans[:3] == [
        (0, LENGTHS[0]),
        (LENGTHS[0], LENGTHS[0] + LENGTHS[1]),
        (LENGTHS[0] + LENGTHS[1], TOTAL),
    ]
    assert not check.can_repair  # the repair needs one file per track
