# SPDX-License-Identifier: GPL-3.0-only
"""Set up drive's reading-speed check, and what the window does with the answer (R457).

Two halves. The setup window: when the check starts by itself (once per drive, with an
audio CD in, in a drive review), its button, a stop, and what it says. The main window:
the answer goes into the drive's profile with the firmware it was measured under, is
shown beside the drive's other answers, is not asked for again, is asked for again after
a firmware change, and stands in the report of every rip.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Generator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtWidgets import QApplication
from test_cache_check_auto import _FinderBackend, _RecordingDialog
from test_per_drive_read_offset import _PIONEER as _DRIVE_ONE
from test_per_drive_read_offset import _UNLISTED as _DRIVE_TWO
from test_per_drive_read_offset import _Rig
from test_ui_main_window import _PIONEER, _PIONEER_FP, _make_window, _pin_pioneer

from platterpus import cache_check_plan
from platterpus.adapters.rip_backend import ProbeCancelled
from platterpus.adapters.speed_check_probe import SpeedCheckReading
from platterpus.killable import KillableCommand
from platterpus.speed_answer import (
    IGNORES,
    NOT_DETERMINED,
    OBEYS,
    WHY_DISAGREE,
    WHY_RIPPER,
    WHY_SHORT,
    SpeedAnswer,
)
from platterpus.ui.drive_setup_dialog import DriveSetupDialog
from platterpus.ui.main_window_drive_speed import CHECKS_DISAGREE
from platterpus.workers.drive_setup_worker import DriveSetupResult
from platterpus.workers.speed_check_step import SpeedStep

YES = SpeedAnswer(OBEYS, 33.8, 4.0, measured_at="2026-12-28T01:02:03+00:00")
NO = SpeedAnswer(IGNORES, 17.0, 17.1, measured_at="2026-12-28T01:02:03+00:00")
UNSURE = SpeedAnswer(NOT_DETERMINED, why=WHY_SHORT)


class _SpeedBackend(_FinderBackend):
    """Everything cyanrip offers setup, the speed check answering at once."""

    def __init__(self, answer: SpeedAnswer = NO, said: str = "") -> None:
        super().__init__()
        self.timed: list[str] = []
        self._reading: SpeedCheckReading = SpeedCheckReading(answer, said)

    def supports_speed_check(self) -> bool:
        return True

    def check_read_speed(
        self,
        device: str,
        on_step: Callable[[str], None],
        should_stop: Callable[[], bool],
    ) -> SpeedCheckReading:
        self.timed.append(device)
        on_step("reading at the drive's own speed")
        return self._reading


class _SlowSpeedBackend(_SpeedBackend):
    """The check is a child that would run for a minute, killed by ``cancel_setup``,
    as cyanrip's is (``CyanripImpl.cancel_setup``)."""

    def __init__(self, pid_file: Path) -> None:
        super().__init__()
        self._pid_file: Path = pid_file
        self.command: KillableCommand = KillableCommand("test speed check")

    def check_read_speed(
        self,
        device: str,
        on_step: Callable[[str], None],
        should_stop: Callable[[], bool],
    ) -> SpeedCheckReading:
        script = "import sys, time; open(sys.argv[1], 'w').write('up'); time.sleep(60)"
        try:
            self.command.run(
                [sys.executable, "-c", script, str(self._pid_file)], timeout=90
            )
        except subprocess.SubprocessError:
            pass  # killed: seen below, as the probe sees it
        assert should_stop(), "the child ended without a cancel"
        raise ProbeCancelled("stopped")

    def cancel_setup(self) -> None:
        self.command.cancel()


@pytest.fixture()
def dialogs(qapp: QApplication) -> Generator[Callable[..., DriveSetupDialog]]:
    made: list[DriveSetupDialog] = []

    def factory(backend: Any, **kwargs: Any) -> DriveSetupDialog:
        settled: dict[str, Any] = {
            "cache_verdict": cache_check_plan.MEASURED,
            "offset_saved": True,
            "declarations_saved": True,
            "audio_disc_present": True,
        }
        dialog = DriveSetupDialog(backend, "/dev/sr0", **{**settled, **kwargs})
        made.append(dialog)
        return dialog

    yield factory
    for dialog in made:
        dialog.reject()
        dialog.deleteLater()


# --- The setup window -----------------------------------------------------------------


def test_a_drive_never_checked_is_checked_by_itself_and_for_that_alone(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any
) -> None:
    backend = _SpeedBackend(NO)
    dialog = dialogs(backend, speed_saved=False)
    recorded: list[DriveSetupResult] = []
    dialog.detection_recorded.connect(recorded.append)
    assert "reads slower when asked" in dialog._auto_check_decision().message
    assert backend.timed == [], "opening the window must not read the disc"
    dialog.show()
    assert process_until(lambda: bool(recorded), timeout=5.0)
    assert process_until(lambda: dialog._thread is None, timeout=5.0)
    # Nothing else was measured: the other answers are saved already.
    assert backend.timed == ["/dev/sr0"]
    assert backend.devices == [] and backend.searched == []
    assert recorded[0].speed.reading is not None
    assert dialog._status_label.text() == "Done."
    said = dialog._results_label.toPlainText()
    assert "no: 17.0× by itself and still 17.1× when asked for 4×" in said
    assert "not a fault" in said
    assert dialog._speed_button is not None
    assert dialog._speed_button.isEnabled()
    assert dialog._speed_button.text() == "Re-check s&peed"
    assert dialog._detect_button is not None
    assert dialog._detect_button.text() == "Re-analy&ze cache"


@pytest.mark.parametrize(
    "known",
    [{"speed_saved": True}, {"speed_saved": None}, {}],
)
def test_a_drive_with_an_answer_is_not_asked_again(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any, known: dict[str, Any]
) -> None:
    backend = _SpeedBackend()
    dialog = dialogs(backend, **known)
    dialog.show()
    process_until(lambda: False, timeout=0.2)
    assert backend.timed == [] and dialog._thread is None
    assert dialog._auto_note_label.isHidden()


def test_a_backend_that_cannot_check_gets_no_button_and_no_run(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any
) -> None:
    dialog = dialogs(_FinderBackend(), speed_saved=False)
    dialog.show()
    process_until(lambda: False, timeout=0.2)
    assert dialog._speed_button is None and dialog._thread is None


def test_the_button_runs_this_check_alone(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any
) -> None:
    backend = _SpeedBackend(YES)
    dialog = dialogs(backend, speed_saved=True)
    dialog.show()
    assert dialog._speed_button is not None
    dialog._speed_button.click()
    assert process_until(lambda: dialog._thread is None, timeout=5.0)
    assert backend.timed == ["/dev/sr0"]
    assert backend.devices == [] and backend.searched == []
    assert "✓ Reads slower when asked: yes" in dialog._results_label.toPlainText()


def test_the_other_buttons_do_not_run_it(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any
) -> None:
    backend = _SpeedBackend()
    dialog = dialogs(backend, speed_saved=True)
    dialog.show()
    dialog._run_speed = True  # as a check pressed for before would have left it
    dialog._on_offset_clicked()
    assert process_until(lambda: dialog._thread is None, timeout=5.0)
    dialog._run_speed = True
    dialog._on_detect_clicked()
    assert process_until(lambda: dialog._thread is None, timeout=5.0)
    assert backend.searched and backend.devices and backend.timed == []


@pytest.mark.parametrize("pressed", [False, True])
def test_a_drive_review_checks_it_again_though_an_answer_is_saved(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any, pressed: bool
) -> None:
    backend = _SpeedBackend()
    dialog = dialogs(
        backend,
        speed_saved=True,
        audio_disc_present=not pressed,
        review_reasons=("Platterpus 0.7.143 → 0.7.144",),
    )
    reviewed: list[DriveSetupResult] = []
    dialog.review_completed.connect(reviewed.append)
    dialog.show()
    if pressed:
        dialog._on_detect_clicked()
    assert process_until(lambda: bool(reviewed), timeout=5.0)
    assert backend.timed == ["/dev/sr0"] == backend.devices == backend.searched


def test_an_unsure_answer_is_said_with_cyanrips_words_and_tried_once(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any
) -> None:
    unsure = SpeedAnswer(NOT_DETERMINED, why=WHY_RIPPER)
    backend = _SpeedBackend(unsure, said="cyanrip exited 1: Unable to open device")
    dialog = dialogs(backend, speed_saved=False)
    dialog.show()
    assert process_until(lambda: bool(backend.timed), timeout=5.0)
    assert process_until(lambda: dialog._thread is None, timeout=5.0)
    said = dialog._results_label.toPlainText()
    assert "not determined" in said and "Unable to open device" in said
    assert dialog.notify_disc_ready("/dev/sr0") == cache_check_plan.NOTHING
    assert backend.timed == ["/dev/sr0"]
    assert dialog._speed_button is not None
    assert dialog._speed_button.text() == "Check s&peed", "there is no answer yet"


def test_skip_ends_the_check_at_once_and_keeps_the_rest(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any, tmp_path: Path
) -> None:
    """The cache check's verdict came first and is kept; the speed check is a child
    that would have run for a minute."""
    backend = _SlowSpeedBackend(tmp_path / "up")
    dialog = dialogs(
        backend, cache_verdict=cache_check_plan.NOT_MEASURED, speed_saved=False
    )
    recorded: list[DriveSetupResult] = []
    dialog.detection_recorded.connect(recorded.append)
    dialog.show()
    assert process_until((tmp_path / "up").exists, timeout=10.0)
    assert dialog._skip_button is not None
    dialog._skip_button.click()
    assert process_until(lambda: dialog._thread is None, timeout=10.0)
    assert not backend.command.is_running()
    assert recorded[0].can_defeat_cache is True
    assert recorded[0].speed == SpeedStep(stopped=True)
    said = dialog._results_label.toPlainText()
    assert "Audio cache" in said and "Reading speed: the check was stopped" in said


def test_a_stopped_check_that_ran_alone_does_not_name_another_one(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any, tmp_path: Path
) -> None:
    backend = _SlowSpeedBackend(tmp_path / "up")
    dialog = dialogs(backend, speed_saved=False)
    recorded: list[DriveSetupResult] = []
    dialog.detection_recorded.connect(recorded.append)
    dialog.show()
    assert process_until((tmp_path / "up").exists, timeout=10.0)
    dialog._on_skip_clicked()
    assert process_until(lambda: dialog._thread is None, timeout=10.0)
    said = dialog._results_label.toPlainText()
    assert dialog._status_label.text() == "Check stopped."
    assert "nothing was saved" in said and "audio-cache" not in said
    assert recorded == []


# --- The main window ---------------------------------------------------------------------


@pytest.fixture()
def window(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> Generator[Any]:
    made = _make_window(qapp)
    _pin_pioneer(made, monkeypatch)
    monkeypatch.setattr(made._backend, "supports_speed_check", lambda: True)
    yield made
    stop_window_threads(made)
    made.deleteLater()


def _measured(window: Any, answer: SpeedAnswer) -> None:
    reading = SpeedCheckReading(answer)
    window._on_detection_recorded(
        DriveSetupResult(cache_attempted=False, speed=SpeedStep(reading=reading))
    )


def _opened_with(window: Any, monkeypatch: pytest.MonkeyPatch) -> object:
    """``speed_saved`` as the window hands it to Set up drive when it opens."""
    made: list[_RecordingDialog] = []

    def build(*args: Any, **kwargs: Any) -> _RecordingDialog:
        dialog = _RecordingDialog(*args, **kwargs)
        dialog.window = window  # type: ignore[attr-defined]  # what its exec() reads
        made.append(dialog)
        return dialog

    monkeypatch.setattr("platterpus.ui.main_window_drive.DriveSetupDialog", build)
    monkeypatch.setattr(window._drive_picker, "current_device", lambda: "/dev/sr0")
    window._on_drive_setup()
    return made[0].kwargs["speed_saved"]


def test_the_answer_is_kept_shown_reported_and_not_asked_for_again(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _opened_with(window, monkeypatch) is False, "never checked: due"
    assert window._drive_obeys_speed() is None
    assert window._drive_setup_report_block()["speed_check"]["answer"] == "not_checked"

    _measured(window, NO)

    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile.speed_answer == replace(NO, release=_PIONEER.release)
    assert profile.measured_with is not None, "stamped like the other measurements"
    shown = window._disc_info_panel._speed_value.text()
    assert shown == "no: 17.0× by itself and still 17.1× when asked for 4×"
    assert _opened_with(window, monkeypatch) is True
    assert window._drive_obeys_speed() is False
    block = window._drive_setup_report_block()["speed_check"]
    assert block["answer"] == IGNORES and block["own_speed_x"] == 17.0
    assert block["firmware"] == _PIONEER.release


def test_each_rip_starts_with_the_answer_of_the_drive_it_reads(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two drives, two answers: what one drive does never decides another's rip."""
    rig = _Rig(window, monkeypatch)
    for drive, offset, answer in ((_DRIVE_ONE, 667, NO), (_DRIVE_TWO, 102, YES)):
        rig.select(drive)
        assert window._set_read_offset_override(offset) is True
        _measured(window, answer)
    rig.select(_DRIVE_ONE)
    one = rig.start()
    rig.select(_DRIVE_TWO)
    two = rig.start()
    assert one is not None and two is not None, rig.warnings
    assert (one.drive_obeys_speed, two.drive_obeys_speed) == (False, True)


def test_a_new_firmware_asks_for_the_check_again_everywhere(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _measured(window, NO)
    updated = replace(_PIONEER, release="9.99")
    monkeypatch.setattr(window._drive_picker, "current_drive", lambda: updated)
    window._refresh_drive_profile_display()
    assert "new firmware" in window._disc_info_panel._speed_value.text()
    assert "Set up drive" in window._disc_info_panel._speed_value.text()
    assert window._speed_answer_holds() is False
    assert window._drive_obeys_speed() is None, "a rip does not act on the old answer"
    block = window._drive_setup_report_block()["speed_check"]
    assert block["answer"] == "firmware_changed"


def test_nothing_is_asked_without_a_drive_or_a_ripper_that_can(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(window._backend, "supports_speed_check", lambda: False)
    assert window._speed_answer_holds() is None
    monkeypatch.setattr(window._backend, "supports_speed_check", lambda: True)
    monkeypatch.setattr(window._drive_picker, "current_drive", lambda: None)
    assert window._speed_answer_holds() is None
    assert window._drive_obeys_speed() is None
    assert window._speed_answer_report() is None


def test_two_checks_that_disagree_leave_it_open_and_say_so(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _measured(window, NO)
    said: list[str] = []

    class _Open:
        def show_offset_outcome(self, line: str) -> None:
            said.append(line)

        def show_not_saved(self, line: str) -> None:
            raise AssertionError(line)

    window._drive_setup_dialog = _Open()
    window._drive_set_up = window._drive_now()
    try:
        _measured(window, YES)
    finally:
        window._drive_setup_dialog = None
    kept = window._drive_profiles.get(_PIONEER_FP).speed_answer
    assert (kept.state, kept.why) == (NOT_DETERMINED, WHY_DISAGREE)
    assert said == [CHECKS_DISAGREE]
    assert window._drive_obeys_speed() is None


def test_a_disc_that_cannot_tell_does_not_undo_the_answer(window: Any) -> None:
    _measured(window, NO)
    _measured(window, UNSURE)
    assert window._drive_profiles.get(_PIONEER_FP).speed_answer.state == IGNORES
    assert window._drive_obeys_speed() is False


def test_the_answer_of_another_drive_is_not_saved(window: Any) -> None:
    """The window's rule for every answer (R499): the drive the setup window was
    opened for must still be the selected one."""

    class _Open:
        def show_not_saved(self, line: str) -> None:
            pass

    window._drive_setup_dialog = _Open()
    window._drive_set_up = ("/dev/sr7", "another drive")
    try:
        _measured(window, NO)
    finally:
        window._drive_setup_dialog = None
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is None or profile.speed_answer is None


def test_a_drive_review_lists_the_part(window: Any) -> None:
    window._begin_drive_review(("Platterpus 0.7.143 → 0.7.144",))
    result = DriveSetupResult(
        can_defeat_cache=True, speed=SpeedStep(reading=SpeedCheckReading(NO))
    )
    window._on_detection_recorded(result)
    window._on_drive_review_completed(result)
    review = window._drive_profiles.get(_PIONEER_FP).last_review
    assert {i.part: i.outcome for i in review.items}["speed"] == "new"
