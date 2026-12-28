# SPDX-License-Identifier: GPL-3.0-only
"""The speed check as a step of drive setup: what runs, what is said, what is kept (R457).

The reads themselves are ``test_speed_check_probe.py``'s. These hold what is built on
them without a window: the worker's step, the plan of the automatic check, the rule for
which answer a profile keeps, the drive review's line, and the drive report's.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pretend_speed_drive import PretendDrive

from platterpus import cache_check_plan, drive_report, speed_answer
from platterpus.adapters import speed_check_probe
from platterpus.adapters.cyanrip_backend import CyanripImpl
from platterpus.adapters.rip_backend import ProbeCancelled, RipError
from platterpus.adapters.speed_check_probe import SpeedCheckReading
from platterpus.deps import fork_source
from platterpus.drive_profile_store import DriveProfileStore
from platterpus.drive_profiles import DriveProfile, has_measurements
from platterpus.drive_review import (
    CHANGED,
    NEW,
    NOT_MEASURED,
    SAME,
    build_review,
    review_to_dict,
    validate_review,
)
from platterpus.drive_review_speed import speed_item
from platterpus.speed_answer import (
    FIRMWARE_CHANGED,
    IGNORES,
    NOT_DETERMINED,
    OBEYS,
    WHY_DISAGREE,
    WHY_SHORT,
    SpeedAnswer,
    keep,
)
from platterpus.ui.drive_setup_speed import speed_lines
from platterpus.workers.drive_setup_worker import DriveSetupResult, DriveSetupWorker
from platterpus.workers.speed_check_step import SpeedStep, run_speed_step

YES = SpeedAnswer(OBEYS, 33.8, 4.0, release="1.52", measured_at="2026-12-28T01:02:03")
NO = SpeedAnswer(IGNORES, 17.0, 17.1, release="1.52", measured_at="2026-12-28T01:02:03")
UNSURE = SpeedAnswer(NOT_DETERMINED, why=WHY_SHORT, release="1.52")
YES_AGAIN = SpeedAnswer(OBEYS, 34.1, 4.1)
NOT_THERE, NO_WAY = RipError("cyanrip is not there"), NotImplementedError()


class _Backend(CyanripImpl):
    """cyanrip's own backend over a pretend drive; its other two checks are instant."""

    def __init__(self) -> None:
        super().__init__("/x/cyanrip")
        self.ran: list[str] = []
        self.error: Exception | None = None
        self.drive: PretendDrive = PretendDrive()

    def _observed_build_tag(self) -> str:
        return fork_source.FORK_EXPECTED_BUILD_TAG

    def analyze_drive(self, device: str) -> bool | None:
        self.ran.append("cache")
        return True

    def find_offset(self, device: str) -> int:
        self.ran.append("offset")
        return 667

    def offset_search_detail(self) -> str:
        return ""

    def read_drive_declarations(self, device: str) -> Any:
        raise NotImplementedError

    def check_read_speed(
        self,
        device: str,
        on_step: Callable[[str], None],
        should_stop: Callable[[], bool],
    ) -> SpeedCheckReading:
        self.ran.append("speed")
        if self.error is not None:
            raise self.error
        # As `CyanripImpl.check_read_speed`, on the pretend drive's clock.
        return speed_check_probe.check(
            self._binary,
            device,
            self._observed_build_tag(),
            on_step=on_step,
            should_stop=should_stop,
            clock=self.drive.clock,
        )


def _run(worker: DriveSetupWorker) -> tuple[DriveSetupResult, list[str]]:
    results: list[DriveSetupResult] = []
    said: list[str] = []
    worker.finished.connect(results.append)
    worker.status.connect(said.append)
    worker.run()
    assert len(results) == 1
    return results[0], said


# --- The worker's step ------------------------------------------------------------


@pytest.mark.parametrize(("obeys", "state"), [(True, OBEYS), (False, IGNORES)])
def test_the_worker_times_the_drive_after_its_other_checks(
    monkeypatch: pytest.MonkeyPatch, obeys: bool, state: str
) -> None:
    """The worker, the step and the probe, with a pretend drive answering the argvs."""
    backend = _Backend()
    backend.drive = PretendDrive(own_x=30.0, obeys=obeys)
    monkeypatch.setattr(speed_check_probe, "run_capture", backend.drive.run_capture)
    result, said = _run(DriveSetupWorker(backend, "/dev/sr0", speed=True))
    assert backend.ran == ["cache", "offset", "speed"]
    assert result.speed.reading is not None
    assert result.speed.reading.answer.state == state
    assert result.ok and result.can_defeat_cache is True and result.offset == 667
    # Each part is said as it starts, with how long the whole check may still take.
    parts = [line for line in said if line.startswith("Checking the drive's reading")]
    assert len(parts) >= 4, said
    assert all(" left (" in line for line in parts), parts
    assert "asking for 4×" in " ".join(parts)


def test_a_run_that_did_not_ask_for_it_says_nothing_of_it() -> None:
    backend = _Backend()
    result, _said = _run(DriveSetupWorker(backend, "/dev/sr0"))
    assert "speed" not in backend.ran
    assert result.speed == SpeedStep() and speed_lines(result.speed) == []


@pytest.mark.parametrize(
    ("error", "says"),
    [
        (NOT_THERE, "cyanrip is not there"),
        (NO_WAY, "no way to check it"),
    ],
)
def test_a_check_that_could_not_run_keeps_what_was_measured_before_it(
    error: Exception, says: str
) -> None:
    backend = _Backend()
    backend.error = error
    result, _said = _run(DriveSetupWorker(backend, "/dev/sr0", speed=True))
    assert result.can_defeat_cache is True and result.offset == 667
    assert result.speed.reading is None and says in (result.speed.error or "")
    assert not result.ok, "a check that never ran is an issue, and is said as one"
    assert says in " ".join(speed_lines(result.speed))


def test_a_stop_is_no_error_and_reads_nothing_more() -> None:
    backend = _Backend()
    backend.error = ProbeCancelled("stopped")
    step = run_speed_step(
        backend, "/dev/sr0", say=lambda _w, _s: None, cancelled=lambda: False
    )
    assert step == SpeedStep(stopped=True)
    backend.ran.clear()
    step = run_speed_step(
        backend, "/dev/sr0", say=lambda _w, _s: None, cancelled=lambda: True
    )
    assert step == SpeedStep(stopped=True) and backend.ran == []


def test_not_determined_is_an_answer_and_no_failure() -> None:
    """A disc too short for the check is not an issue with the drive or the program."""
    result = DriveSetupResult(
        cache_attempted=False, speed=SpeedStep(reading=SpeedCheckReading(UNSURE))
    )
    assert result.ok
    line = speed_lines(result.speed)[0]
    assert "too short" in line and "finds out for itself" in line
    kept = speed_lines(result.speed, saved_before=True)[0]
    assert "is kept" in kept and "finds out for itself" not in kept


# --- The automatic check's plan ------------------------------------------------------


def _plan(**changes: Any) -> cache_check_plan.AutoCheckDecision:
    known: dict[str, Any] = {
        "can_analyze": True,
        "verdict": cache_check_plan.MEASURED,
        "audio_disc_present": True,
        "drive_busy": False,
        "already_attempted": False,
        "speed_due": True,
    }
    return cache_check_plan.decide_auto_check(**{**known, **changes})


def test_the_plan_starts_for_the_speed_alone_and_says_why() -> None:
    decision = _plan()
    assert decision.action == cache_check_plan.START
    assert "reads slower when asked" in decision.message
    assert "a few minutes" in decision.message
    assert _plan(speed_due=False).action == cache_check_plan.NOTHING
    assert _plan(already_attempted=True).action == cache_check_plan.NOTHING
    assert _plan(audio_disc_present=False).action == cache_check_plan.WAIT_FOR_DISC
    assert _plan(drive_busy=True).action == cache_check_plan.WAIT_FOR_DRIVE


def test_a_review_lists_it_among_what_it_measures_again() -> None:
    message = _plan(review_reasons=("Platterpus 0.7.143 → 0.7.144",)).message
    assert "whether it reads slower when asked" in message
    assert "not known yet" not in message


# --- Which answer the profile keeps ---------------------------------------------------


def test_a_check_that_could_not_tell_takes_no_answer_away() -> None:
    assert keep(YES, UNSURE) is YES
    assert keep(NO, UNSURE) is NO
    assert keep(None, UNSURE) is UNSURE
    assert keep(UNSURE, YES) is YES


def test_two_checks_that_contradict_leave_it_open_and_the_next_decides() -> None:
    held = keep(YES, NO)
    assert (held.state, held.why) == (NOT_DETERMINED, WHY_DISAGREE)
    assert speed_answer.drive_obeys(held, "1.52") is None
    assert speed_answer.check_due(held, "1.52")
    assert keep(held, NO) is NO


def test_a_new_firmware_replaces_the_answer_whatever_it_was() -> None:
    newer = SpeedAnswer(IGNORES, 17.0, 17.0, release="1.60")
    unsure = SpeedAnswer(NOT_DETERMINED, why=WHY_SHORT, release="1.60")
    assert keep(YES, newer) is newer
    assert keep(YES, unsure) is unsure, "the old firmware's answer no longer holds"


def test_the_answer_is_saved_with_the_drive(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    store = DriveProfileStore(path=path)
    store.upsert(DriveProfile("fp", "PIONEER", "BDR-209D", speed_answer=NO))
    store.save()
    back = DriveProfileStore.load(path).get("fp")
    assert back is not None and back.speed_answer == NO
    assert has_measurements(back)
    # A file saved before the check existed: never checked, and nothing else is lost.
    saved = json.loads(path.read_text(encoding="utf-8"))
    del saved["profiles"]["fp"]["speed_answer"]
    path.write_text(json.dumps(saved), encoding="utf-8")
    old = DriveProfileStore.load(path).get("fp")
    assert old is not None and old.model == "BDR-209D" and old.speed_answer is None


# --- The drive review's line ------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after", "outcome", "says"),
    [
        (None, YES, NEW, "nothing was saved before"),
        (UNSURE, NO, NEW, "nothing was saved before"),
        (YES, YES_AGAIN, SAME, "the same as before"),
        (YES, NO, CHANGED, "Neither is used until the next check."),
        (YES, UNSURE, NOT_MEASURED, "too short"),
        (YES, None, NOT_MEASURED, "the check was stopped"),
    ],
)
def test_the_review_compares_the_answer_and_not_the_speeds(
    before: SpeedAnswer | None, after: SpeedAnswer | None, outcome: str, says: str
) -> None:
    kept = keep(before, after) if after is not None else before
    item = speed_item(before, after, error="the check was stopped", kept=kept)
    assert item.outcome == outcome
    assert says in item.line() and item.line().split(":")[0].endswith(
        "Slower when asked"
    )


def test_a_changed_firmware_is_a_change_that_is_used() -> None:
    newer = SpeedAnswer(IGNORES, 17.0, 17.0, release="1.60")
    item = speed_item(YES, newer, kept=keep(YES, newer))
    assert item.outcome == CHANGED and not item.note


def test_the_review_keeps_the_line_when_it_is_saved() -> None:
    review = build_review(
        reviewed_at="2026-12-28T01:02:03+00:00",
        because=["Platterpus 0.7.143 → 0.7.144"],
        declarations_before=None,
        declarations_after=None,
        declarations_asked=False,
        cache_before=None,
        cache_after=None,
        cache_asked=False,
        offset_saved=None,
        offset_found=None,
        offset_asked=False,
        more=(speed_item(None, YES),),
    )
    assert validate_review(review_to_dict(review)) == review


@given(
    st.none() | st.builds(SpeedAnswer, st.text(), st.none() | st.floats()),
    st.none() | st.builds(SpeedAnswer, st.text(), why=st.text(), release=st.text()),
)
def test_keeping_and_reviewing_an_answer_never_raise(
    before: SpeedAnswer | None, after: SpeedAnswer | None
) -> None:
    kept = keep(before, after) if after is not None else before
    assert speed_item(before, after, kept=kept).line()


# --- The drive report -------------------------------------------------------------------


def test_the_drive_report_says_what_was_measured_and_when() -> None:
    lines = drive_report.drive_lines(
        DriveProfile("fp", "PIONEER", "BDR-209D", speed_answer=NO)
    )
    line = next(ln for ln in lines if "Slower when asked" in ln)
    assert "no: 17.0× by itself and still 17.1× when asked for 4×" in line
    assert "2026-12-28 01:02 UTC" in line and "firmware 1.52" in line
    empty = drive_report.drive_lines(DriveProfile("fp", "PIONEER", "BDR-209D"))
    assert "  Slower when asked: not checked yet" in empty


def test_the_report_of_a_rip_never_gives_an_older_firmwares_answer() -> None:
    assert speed_answer.report_block(NO, "1.60")["answer"] == FIRMWARE_CHANGED
