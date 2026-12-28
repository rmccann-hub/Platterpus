"""The repair is asked about before a track is read again, in a whole rip (R468).

``tests/test_repair_first.py`` holds what may be promised. This holds what a rip
does with the answer (``workers/chase_passes.chase_tracks``, ``RipWorker`` and the
window that starts it): a covered track is not read again, a track no repair covers
is, the question is asked anew once a read has changed the album, and Cancel reaches
the check. The logs are synthetic, shaped on the 2026-12-27 run's tracks 3 and 5;
no audio: each "FLAC" is a few marker bytes.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication
from test_ctdb_repair import _Disc
from test_ctdb_repair_auto import _context, repair_window  # noqa: F401  # a fixture
from test_rip_worker import _FakeBackend, _params
from test_rip_worker_verified_read import _run, _securing_pass, _single_read

from platterpus import diagnostics
from platterpus.accuraterip_db_answer import AR_MATCHED, AR_NOT_IN_DATABASE, ArDbAnswer
from platterpus.config import Config
from platterpus.ctdb.repair_first import ExpectedTrack, RepairForecast
from platterpus.ctdb.verify import CtdbVerifyResult, Verdict
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.read_speed_ladder import attempts_to_report
from platterpus.verified_read_chase import (
    CHASE_KEPT_VERIFIED,
    CHASE_NONE_VERIFIED,
    CHASE_SKIPPED_REPAIR_CONFIRMED,
)
from platterpus.workers.chase_passes import chase_tracks
from platterpus.workers.repair_first_check import RepairFirstCheck
from platterpus.workers.rip_worker import RipWorker
from platterpus.workers.verified_read_run import SingleRead

_YES = ArDbAnswer(AR_MATCHED, confidence=200)
_NO = ArDbAnswer(AR_NOT_IN_DATABASE)


def _promise(**tracks: bool) -> RepairForecast:
    """A forecast for ``t3=True, t5=False``: does AccurateRip confirm each one?"""
    return RepairForecast(
        tuple(
            ExpectedTrack(int(name[1:]), 3, 0xC96464AB, _NO, _YES if yes else _NO)
            for name, yes in tracks.items()
        ),
        entry_id="32115",
        entry_confidence=1450,
        seconds=40.0,
    )


_NOTHING = RepairForecast(reason="CTDB gives no repair to make")


class _Asked:
    """A stand-in check: answers in turn, and records what it was told each time."""

    def __init__(self, *answers: RepairForecast) -> None:
        self.kept: list[tuple[int, ...]] = []
        self._answers: Iterator[RepairForecast] = iter(answers)

    def __call__(
        self, kept: Mapping[int, object], working: Callable[[], None]
    ) -> RepairForecast:
        self.kept.append(tuple(sorted(kept)))
        working()
        return next(self._answers)


def _numbered(text: str, number: int) -> str:
    return text.replace("Track 1 ", f"Track {number} ")


def _chase(
    tmp_path: Path,
    asked: _Asked | None,
    *,
    verified: tuple[int, ...] = (),
    cancelled: Callable[[], bool] = lambda: False,
) -> SimpleNamespace:
    """Tracks 3 and 5, each with two disagreeing reads. A single read of a track in
    ``verified`` matches AccurateRip at once; one of any other never does."""
    pieces = [
        _numbered(_securing_pass(("C96464AB", "4065BECC"), "4065BECC"), number)
        for number in (3, 5)
    ]
    text = pieces[0] + pieces[1].split("AccurateRip:    found\n", 1)[1]
    parsed = parse_cyanrip_log(text)
    album = {t.number: t for t in parsed.tracks}
    assert sorted(album) == [3, 5], "floor: the log describes both tracks"
    entries: list[Any] = [
        {
            "track": number,
            "trigger": "accuraterip",
            "reripped_z": 2,
            "converged": False,
            "replaced": False,
            "replaced_because": None,
        }
        for number in (3, 5)
    ]
    out = SimpleNamespace(entries=entries, reads=[], said=[], status=[])

    def read_once(number: int, folder: Path) -> SingleRead:
        out.reads.append(number)
        single = _single_read("C96464AB", 200 if number in verified else None)
        log = folder / "single.log"
        log.write_text(_numbered(single, number), encoding="utf-8")
        return SingleRead(True, str(log), 0)

    out.kept, _sections = chase_tracks(
        entries,
        rerip_log=parsed,
        rerip_log_text=text,
        first_pass_tracks=dict(album),
        shipped={},
        max_retries=5,
        read_once=read_once,
        parse_log=lambda path: parse_cyanrip_log(Path(path).read_text()),
        swap_in=lambda _track, _folder: True,
        cancelled=cancelled,
        say=out.said.append,
        status=out.status.append,
        repair_check=asked,
    )
    return out


def _block(out: SimpleNamespace, number: int) -> dict[str, Any]:
    entry = next(e for e in out.entries if e["track"] == number)
    return entry.get("verified_read_chase") or {}


def test_without_a_check_every_track_is_read_again_as_before(tmp_path: Path) -> None:
    out = _chase(tmp_path, None)
    assert out.reads == [3] * 5 + [5] * 5
    for number in (3, 5):
        assert _block(out, number)["outcome"] == CHASE_NONE_VERIFIED
        assert "repair_check" not in _block(out, number)


def test_tracks_a_repair_puts_right_are_not_read_again(tmp_path: Path) -> None:
    asked = _Asked(_promise(t3=True, t5=True))
    out = _chase(tmp_path, asked)
    assert out.reads == [] and asked.kept == [()] and out.kept == {}
    for entry in out.entries:
        block = entry["verified_read_chase"]
        assert block["outcome"] == CHASE_SKIPPED_REPAIR_CONFIRMED
        assert block["attempts"] == [] and block["repair_check"]["confirmed"] is True
        assert entry["replaced"] is False  # the album still holds the read it had
    assert len(out.said) == 1 and "tracks 3, 5: not read again" in out.said[0]
    # Said while it works, and again as each file is read.
    assert len(out.status) == 2 and out.status[0].startswith("Asking CTDB whether")


def test_no_repair_to_make_reads_both_again_and_says_why(tmp_path: Path) -> None:
    asked = _Asked(_NOTHING)
    out = _chase(tmp_path, asked)
    assert out.reads == [3] * 5 + [5] * 5
    assert asked.kept == [()], "asked once: nothing changed the album in between"
    for number in (3, 5):
        check = _block(out, number)["repair_check"]
        assert check["confirmed"] is False
        assert check["reason"] == "CTDB gives no repair to make"


def test_a_track_no_repair_covers_is_read_first_and_then_ctdb_is_asked_again(
    tmp_path: Path,
) -> None:
    """Track 3's read is kept, so the disc the first answer was about is gone."""
    asked = _Asked(_promise(t3=False, t5=True), _promise(t5=True))
    out = _chase(tmp_path, asked, verified=(3,))
    assert out.reads == [3]
    assert asked.kept == [(), (3,)], "the second question is about the new album"
    assert _block(out, 3)["outcome"] == CHASE_KEPT_VERIFIED
    assert _block(out, 5)["outcome"] == CHASE_SKIPPED_REPAIR_CONFIRMED
    assert _block(out, 3)["repair_check"]["confirmed"] is False


def test_a_kept_read_can_end_the_promise(tmp_path: Path) -> None:
    """The second answer is the one obeyed: track 5 is then read again too."""
    asked = _Asked(_promise(t3=False, t5=True), _NOTHING)
    out = _chase(tmp_path, asked, verified=(3,))
    assert out.reads == [3] + [5] * 5
    assert _block(out, 5)["outcome"] == CHASE_NONE_VERIFIED


def test_a_cancel_during_the_check_reads_nothing_and_promises_nothing(
    tmp_path: Path,
) -> None:
    stopped = [False]

    class _Stops(_Asked):
        def __call__(
            self, kept: Mapping[int, object], working: Callable[[], None]
        ) -> RepairForecast:
            stopped[0] = True
            return super().__call__(kept, working)

    out = _chase(
        tmp_path, _Stops(_promise(t3=True, t5=True)), cancelled=lambda: stopped[0]
    )
    assert out.reads == [] and out.said == []
    assert _block(out, 3) == {} and _block(out, 5) == {}


def test_a_check_that_breaks_still_reads_the_tracks_again(tmp_path: Path) -> None:
    def broken(*_args: object) -> RepairForecast:
        raise RuntimeError("a check that breaks its contract")

    out = _chase(tmp_path, broken)  # type: ignore[arg-type]  # a stand-in that raises
    assert out.reads == [3] * 5 + [5] * 5
    assert "breaks its contract" in _block(out, 3)["repair_check"]["reason"]


# --- in the worker ------------------------------------------------------------------


class _Check(RepairFirstCheck):
    """The real class with its answer given, recording what the rip handed it."""

    def __init__(self, answer: RepairForecast) -> None:
        self.answer: RepairForecast = answer
        self.asked: list[tuple[Path, list[int], tuple[int, ...], int | None]] = []
        self.cancels: int = 0

    def cancel(self) -> None:
        self.cancels += 1

    def forecast(
        self,
        rip_dir: Path,
        album_log: object,
        kept: Mapping[int, object],
        *,
        disc_tracks_hint: int | None = None,
        working: Callable[[], None] = lambda: None,
    ) -> RepairForecast:
        numbers = [t.number for t in getattr(album_log, "tracks", ())]
        self.asked.append((rip_dir, numbers, tuple(kept), disc_tracks_hint))
        working()
        return self.answer


def _with_check(monkeypatch: pytest.MonkeyPatch, check: _Check) -> None:
    """Hand the check to the worker ``_run`` builds, by the worker's own keyword."""
    built = RipWorker.__init__

    def init(self: RipWorker, *args: Any, **kwargs: Any) -> None:
        built(self, *args, repair_first=check, **kwargs)

    monkeypatch.setattr(RipWorker, "__init__", init)


def test_a_rip_leaves_the_track_to_the_repair_and_its_report_says_so(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = _Check(_promise(t1=True))
    _with_check(monkeypatch, check)
    worker, backend = _run(
        tmp_path, _securing_pass(("C96464AB", "4065BECC"), "4065BECC"), []
    )
    assert len(backend.rip_calls) == 2, "a track the repair puts right was read again"
    album = tmp_path / "Artist" / "Album"
    assert [(a, n) for a, n, _k, _h in check.asked] == [(album, [1])]
    assert (album / "01 - A.flac").read_bytes() == b"ALBUM-E0036697"
    (entry,) = worker.retried_tracks
    assert entry["verified_read_chase"]["outcome"] == CHASE_SKIPPED_REPAIR_CONFIRMED
    written_block = attempts_to_report(
        worker.speed_attempts, worker.unstable_tracks, worker.retried_tracks
    )
    (written,) = json.loads(json.dumps(written_block))["retried_tracks"]
    kept = written["verified_read_chase"]["repair_check"]
    assert kept["confirmed"] is True and kept["entry_id"] == "32115"
    assert kept["tracks"][0]["pcm_crc32_after"] == "C96464AB"


def test_the_same_rip_reads_again_when_the_repair_is_not_confirmed(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_check(monkeypatch, _Check(_promise(t1=False)))
    worker, backend = _run(
        tmp_path,
        _securing_pass(("C96464AB", "4065BECC"), "4065BECC"),
        [("C96464AB", 200, 0)],
    )
    assert len(backend.rip_calls) == 3
    (entry,) = worker.retried_tracks
    assert entry["verified_read_chase"]["outcome"] == CHASE_KEPT_VERIFIED


def test_cancel_reaches_the_check(qapp: QApplication, tmp_path: Path) -> None:
    check = _Check(_NOTHING)
    worker = RipWorker(_FakeBackend(), _params(tmp_path), repair_first=check)
    worker.cancel()
    assert check.cancels == 1


# --- in the window -------------------------------------------------------------------


@pytest.mark.parametrize("asks", [True, False])
def test_the_window_hands_the_check_to_the_rips_that_ask(
    repair_window: Any,  # noqa: F811  # the fixture imported above
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    asks: bool,
) -> None:
    given: list[object] = []

    class _Stop(Exception):
        pass

    def worker(*_args: Any, **kwargs: Any) -> None:
        given.append(kwargs["repair_first"])
        raise _Stop

    monkeypatch.setattr("platterpus.ui.main_window_rip.RipWorker", worker)
    window = repair_window(dataclasses.replace(Config(), ctdb_repair_after_rip=asks))
    with pytest.raises(_Stop):
        window._start_rip_worker(_params(tmp_path))
    window._repaint_timer.stop()
    assert len(given) == 1
    if asks:
        assert isinstance(given[0], RepairFirstCheck)
        assert given[0]._ctdb is window._ctdb_client
    else:
        assert given[0] is None


def _finished(window: Any, disc: _Disc) -> int:
    window._open_post_rip_record()
    generation = window._rip_generation
    window._note_finished_rip(_context(disc))
    window._post_rip_record(generation).retried_tracks = [
        {
            "track": 1,
            "verified_read_chase": {"outcome": CHASE_SKIPPED_REPAIR_CONFIRMED},
        }
    ]
    return int(generation)


@pytest.mark.parametrize("why", ["the lookup failed", "the switch went off"])
def test_a_repair_that_does_not_follow_is_told_and_recorded(
    tmp_path: Path,
    repair_window: Any,  # noqa: F811  # the fixture imported above
    monkeypatch: pytest.MonkeyPatch,
    why: str,
) -> None:
    recorded: list[str] = []
    monkeypatch.setattr(
        diagnostics, "record", lambda _s, code, *_a, **_k: recorded.append(code)
    )
    failed = why == "the lookup failed"
    window = repair_window(Config(ctdb_repair_after_rip=failed))
    disc = _Disc(tmp_path, 41, {2 * 7000: 0x0101})
    generation = _finished(window, disc)
    result = (
        CtdbVerifyResult(Verdict.LOOKUP_ERROR, message="CTDB lookup failed: offline")
        if failed
        else disc.result
    )
    window._on_ctdb_verified(generation, result)
    shown = window._rip_progress._ctdb_repair_label.text()
    assert shown.startswith("⚠ Track 1 was not read again during the rip")
    assert "Check an old rip" in shown
    assert ("offline" if failed else "off in Settings") in shown
    assert recorded.count("ctdb_repair.not_made_after_all") == 1


def test_an_ordinary_lookup_failure_says_nothing_about_a_repair(
    tmp_path: Path,
    repair_window: Any,  # noqa: F811  # the fixture imported above
) -> None:
    window = repair_window()
    disc = _Disc(tmp_path, 42, {2 * 7000: 0x0101})
    generation = _finished(window, disc)
    window._post_rip_record(generation).retried_tracks = []
    window._on_ctdb_verified(generation, CtdbVerifyResult(Verdict.LOOKUP_ERROR))
    assert window._rip_progress._ctdb_repair_label.text() == ""
