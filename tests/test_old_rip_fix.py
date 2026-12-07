"""Offset-corrected copies and the repair into a new folder (TASKS R204).

The pure halves (``old_rip/shift.py``: where copies may go, and what a shifted
file holds) are tested against the plain definition: the corrected files laid end
to end must be the whole disc shifted. The writer (``old_rip/fix_offset.py``) is
driven with a stand-in FLAC rewriter that stores raw PCM, so the test sees the
exact bytes it wrote, and must leave nothing behind when anything fails. The
repair into a new folder (``old_rip/repair_copy.py``) is driven with the repair
core replaced, because what it adds is WHERE the repair works: copies only, the
repair's kept originals removed from the copy folder, and the folder removed
when the repair refuses. The real ``flac``/``metaflac`` route was run end to end
outside the repository on 2026-12-05 (FLAC 1.4.3: tags and picture carried,
every corrected file re-checked as verified). No audio is committed (rule 8).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_old_rip_check import FakeAccurateRip, raw_decode, rip_at, tools, write_rip

from platterpus.ctdb.repair_types import RepairRecord, RepairStatus
from platterpus.ctdb.verify import CtdbVerifyResult, Verdict
from platterpus.old_rip import repair_copy
from platterpus.old_rip.check import OldRipCheck, run_check
from platterpus.old_rip.fix_offset import write_corrected
from platterpus.old_rip.shift import (
    corrected_folder_name,
    destination_problem,
    shifted_file_pcm,
)


class RawRewriter:
    """Stands in for ``FlacRewriter``: writes raw PCM, copies "metadata" as a marker."""

    def __init__(self, fail_on: str = "") -> None:
        self.fail_on = fail_on
        self.copied: list[str] = []

    def missing(self) -> str | None:
        return None

    def encode(self, pcm: bytes, dest: Path) -> str | None:
        if dest.name == self.fail_on:
            return "flac could not encode: exit 1"
        assert not dest.exists()  # never overwrites
        dest.write_bytes(pcm)
        return None

    def copy_metadata(self, source: Path, dest: Path) -> str | None:
        self.copied.append(source.name)
        return None


# --- the pure halves ---------------------------------------------------------------


@settings(max_examples=60, deadline=None)
@given(
    lengths=st.lists(st.integers(3, 40), min_size=1, max_size=4),
    offset=st.integers(-3, 3),
    seed=st.integers(0, 2**16),
)
def test_shifted_files_laid_end_to_end_are_the_shifted_disc(
    lengths: list[int], offset: int, seed: int
) -> None:
    import random

    disc = random.Random(seed).randbytes(4 * sum(lengths))
    files, cursor = [], 0
    for frames in lengths:
        files.append(disc[4 * cursor : 4 * (cursor + frames)])
        cursor += frames
    size = 4 * abs(offset)
    out = []
    for index, current in enumerate(files):
        before = (
            files[index - 1][len(files[index - 1]) - size :]
            if offset < 0 and index > 0
            else b""
        )
        after = (
            files[index + 1][:size] if offset > 0 and index + 1 < len(files) else b""
        )
        out.append(shifted_file_pcm(current, before, after, offset))
    if offset >= 0:
        expected = disc[size:] + b"\0" * size
    else:
        expected = b"\0" * size + disc[: len(disc) - size]
    assert b"".join(out) == expected
    assert [len(f) for f in out] == [len(f) for f in files]


def test_a_neighbour_slice_of_the_wrong_size_is_refused() -> None:
    with pytest.raises(ValueError, match="next file"):
        shifted_file_pcm(b"\0" * 40, b"", b"\0" * 4, 2)
    with pytest.raises(ValueError, match="shorter than the shift"):
        shifted_file_pcm(b"\0" * 4, b"", b"", 2)


def test_copies_go_only_into_a_new_folder_outside_the_rip() -> None:
    src = Path("/music/Album")
    ok = destination_problem(
        src.parent / "Album (fixed)", src, exists=False, parent_is_dir=True
    )
    assert ok is None
    assert "already exists" in (
        destination_problem(src.parent / "x", src, exists=True, parent_is_dir=True)
        or ""
    )
    assert "does not exist" in (
        destination_problem(Path("/no/x"), src, exists=False, parent_is_dir=False) or ""
    )
    inside = destination_problem(src / "fixed", src, exists=False, parent_is_dir=True)
    assert inside is not None and "rip's own folder" in inside
    assert corrected_folder_name("Album", 30) == "Album (offset corrected +30)"


# --- the writer ----------------------------------------------------------------------


def _shifted_check(tmp_path: Path, shift: int = 30) -> OldRipCheck:
    check = run_check(write_rip(tmp_path / "rip", rip_at(shift)), tools())
    assert check.can_fix_offset and check.offset is not None
    return check


def test_corrected_copies_are_the_reference_and_verified(tmp_path: Path) -> None:
    check = _shifted_check(tmp_path, 30)
    dest = tmp_path / "fixed"
    rewriter = RawRewriter()
    outcome = write_corrected(check, dest, decode_span=raw_decode, rewriter=rewriter)  # type: ignore[arg-type]
    assert outcome.done, outcome.reason
    assert rewriter.copied == list(check.plan.files)  # type: ignore[union-attr]
    # Every track's checksum in the copy is AccurateRip's, at confidence 7.
    assert [(v2.answer, v2.confidence) for _t, _c, _v1, v2 in outcome.tracks] == [
        ("matched", 7)
    ] * 3
    # The originals are untouched: still the shifted rip.
    again = run_check(check.plan, tools())  # type: ignore[arg-type]
    assert again.offset is not None and again.offset.offset == 30
    # The copy checks as verified.
    from test_old_rip_check import plan_folder, read_folder

    fixed = run_check(plan_folder(read_folder(dest)), tools())  # type: ignore[arg-type]
    assert fixed.verdict == "verified"


def test_a_failed_encode_removes_the_new_folder(tmp_path: Path) -> None:
    check = _shifted_check(tmp_path)
    dest = tmp_path / "fixed"
    second = check.plan.files[1]  # type: ignore[union-attr]
    outcome = write_corrected(
        check, dest, decode_span=raw_decode, rewriter=RawRewriter(fail_on=second)
    )  # type: ignore[arg-type]
    assert not outcome.done
    assert second in outcome.reason
    assert not dest.exists()


def test_a_copy_that_does_not_decode_back_is_not_kept(tmp_path: Path) -> None:
    check = _shifted_check(tmp_path)
    dest = tmp_path / "fixed"

    def lying_decode(path: Path, skip: int, until: int) -> bytes:
        data = raw_decode(path, skip, until)
        return data[:-4] + b"\x01\x00\x00\x00" if path.parent == dest else data

    outcome = write_corrected(
        check, dest, decode_span=lying_decode, rewriter=RawRewriter()
    )  # type: ignore[arg-type]
    assert not outcome.done and "did not decode back" in outcome.reason
    assert not dest.exists()


def test_a_cancel_removes_the_new_folder_and_says_cancelled(tmp_path: Path) -> None:
    check = _shifted_check(tmp_path)
    dest = tmp_path / "fixed"
    outcome = write_corrected(
        check,
        dest,
        decode_span=raw_decode,
        rewriter=RawRewriter(),
        cancelled=lambda: True,  # type: ignore[arg-type]
    )
    assert outcome.cancelled and not outcome.done
    assert not dest.exists()


def test_an_existing_folder_is_never_written_into(tmp_path: Path) -> None:
    check = _shifted_check(tmp_path)
    dest = tmp_path / "fixed"
    dest.mkdir()
    (dest / "keep.txt").write_text("mine", encoding="utf-8")
    outcome = write_corrected(
        check, dest, decode_span=raw_decode, rewriter=RawRewriter()
    )  # type: ignore[arg-type]
    assert not outcome.done
    assert (dest / "keep.txt").read_text(encoding="utf-8") == "mine"


def test_nothing_is_written_without_an_offset(tmp_path: Path) -> None:
    check = run_check(write_rip(tmp_path / "rip", rip_at(0)), tools())
    outcome = write_corrected(
        check, tmp_path / "fixed", decode_span=raw_decode, rewriter=RawRewriter()
    )  # type: ignore[arg-type]
    assert not outcome.done and not (tmp_path / "fixed").exists()


# --- the repair into a new folder ----------------------------------------------------------


def _repairable(tmp_path: Path) -> OldRipCheck:
    """A check the repair is offered for: CTDB's strongest entry differs (stand-in)."""
    check = run_check(write_rip(tmp_path / "rip", rip_at(0)), tools(FakeAccurateRip()))
    ctdb = CtdbVerifyResult(Verdict.NO_MATCH, localisation=object())  # type: ignore[arg-type]
    return dataclasses.replace(check, ctdb=ctdb)


def test_the_repair_works_on_copies_and_keeps_them_only_when_repaired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = _repairable(tmp_path)
    monkeypatch.setattr(
        "platterpus.old_rip.check.differs_from_strongest", lambda _r: True
    )
    seen: list[list[Path]] = []

    def fake_repair(paths, result, **_kw):  # type: ignore[no-untyped-def]
        seen.append(list(paths))
        for path in paths:  # the repair keeps what it replaced beside it
            path.with_name(path.name + ".before-ctdb-repair").write_bytes(b"old")
        return dataclasses.replace(result, repair=RepairRecord(RepairStatus.REPAIRED))

    monkeypatch.setattr(repair_copy, "repair_verified_rip", fake_repair)
    monkeypatch.setattr(
        repair_copy, "verify_rip", lambda *a, **k: CtdbVerifyResult(Verdict.MATCH)
    )
    dest = tmp_path / "repaired"
    outcome = repair_copy.repair_into(
        check,
        dest,
        client=object(),
        decoder=lambda p: b"",
        probe=lambda p: 0,
        rewriter=object(),  # type: ignore[arg-type]
    )
    assert outcome.kept, outcome.reason
    assert all(p.parent == dest for p in seen[0])  # copies, never the originals
    assert sorted(p.name for p in dest.iterdir()) == sorted(check.plan.files)  # type: ignore[union-attr]
    assert outcome.result is not None and outcome.result.after_repair is not None


def test_a_refused_repair_removes_the_copy_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = _repairable(tmp_path)
    monkeypatch.setattr(
        "platterpus.old_rip.check.differs_from_strongest", lambda _r: True
    )
    monkeypatch.setattr(
        repair_copy,
        "repair_verified_rip",
        lambda paths, result, **_kw: dataclasses.replace(
            result,
            repair=RepairRecord(RepairStatus.REFUSED, "AccurateRip verified track 2"),
        ),
    )
    dest = tmp_path / "repaired"
    outcome = repair_copy.repair_into(
        check,
        dest,
        client=object(),
        decoder=lambda p: b"",
        probe=lambda p: 0,
        rewriter=object(),  # type: ignore[arg-type]
    )
    assert not outcome.kept
    assert outcome.reason == "AccurateRip verified track 2"
    assert not dest.exists()


def test_accuraterip_answers_feed_the_repairs_guard(tmp_path: Path) -> None:
    check = run_check(write_rip(tmp_path / "rip", rip_at(0)), tools())
    assert repair_copy.accuraterip_answers(check) == {1: True, 2: True, 3: True}
