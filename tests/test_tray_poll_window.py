"""The window never waits for a drive to say whether a disc is in (TASKS R428).

Every test drives a real window whose drive answers only when the test lets it:
the case that used to freeze the window, an open waiting inside Linux while it
recovers a failing link.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace

import pytest
from conftest import poll_the_tray, settle_the_tray, stop_window_threads
from PySide6.QtWidgets import QApplication
from test_ui_main_window import _make_window

from platterpus import drive_control
from platterpus.disc_probe_retry import RetryConditions
from platterpus.drive_media import DISC, EMPTY, OPEN, UNAVAILABLE
from platterpus.ui.main_window import MainWindow

_DEVICE = "/dev/sr0"
_OTHER = "/dev/sr1"


class _SilentDrive:
    """Answers :attr:`status`, once the test lets it."""

    def __init__(self) -> None:
        self.status = DISC
        self.asked: list[str] = []
        self.asked_on: list[threading.Thread] = []
        self.answer = threading.Event()

    def probe(self, device: str) -> str:
        self.asked.append(device)
        self.asked_on.append(threading.current_thread())
        if device == _DEVICE:
            # Bounded, so that a window that waits for it fails rather than hangs.
            self.answer.wait(3.0)
        return self.status


class _Rig:
    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self.drive = _SilentDrive()
        self.selected = _DEVICE
        self.rescans: list[str] = []
        self.looked: list[bool] = []
        window._media_poll_timer.stop()
        window._disc_status_probe = self.drive.probe
        window._drive_picker.current_device = lambda: self.selected  # type: ignore[method-assign]
        window._start_disc_info = self.rescans.append  # type: ignore[method-assign]
        window._look_for_drive = lambda: self.looked.append(True)  # type: ignore[method-assign]
        window._rip_thread = None
        window._disc_info_thread = None

    def answers(self) -> None:
        """The drive answers, and the answer lands in the window."""
        self.drive.answer.set()
        settle_the_tray(self.window)


@pytest.fixture()
def rig(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Rig]:
    window = _make_window(qapp)
    made = _Rig(window)
    yield made
    made.drive.answer.set()
    window._rip_thread = None
    window._disc_info_thread = None
    window._force_stop_thread = None
    stop_window_threads(window)


def _empty_first(rig: _Rig) -> None:
    """The watcher has seen an empty tray, so the next disc is an insertion."""
    rig.window._media_watcher.reset()
    rig.window._media_watcher.observe_event(EMPTY)


def test_a_drive_that_does_not_answer_does_not_hold_the_window(rig: _Rig) -> None:
    _empty_first(rig)
    began = time.monotonic()
    rig.window._poll_disc_media()
    took = time.monotonic() - began
    assert took < 1.0, f"the window waited {took:.1f} s for the drive"
    assert rig.rescans == []
    rig.answers()
    assert rig.drive.asked == [_DEVICE]
    assert rig.drive.asked_on[0] is not threading.main_thread()
    assert rig.rescans == [_DEVICE], "the disc the drive reported was not read"


def test_a_failed_read_does_not_hold_the_window_either(rig: _Rig) -> None:
    began = time.monotonic()
    rig.window._handle_disc_probe_failure(_DEVICE, "Unable to open device!")
    took = time.monotonic() - began
    assert took < 1.0, f"the window waited {took:.1f} s for the drive"
    rig.answers()
    assert rig.window._disc_retries.pending is not None


def test_while_a_question_is_out_the_drive_is_looked_for_and_not_opened_again(
    rig: _Rig,
) -> None:
    rig.window._poll_disc_media()
    rig.window._poll_disc_media()
    rig.window._poll_disc_media()
    assert len(rig.window._tray_reader.threads()) == 1
    assert rig.looked == [True, True], "nobody asked whether the drive is still there"
    rig.answers()
    assert rig.drive.asked == [_DEVICE]


def test_another_drive_is_still_watched_while_the_first_is_stuck(rig: _Rig) -> None:
    rig.window._poll_disc_media()
    stuck = rig.window._tray_reader.threads()
    rig.selected = _OTHER
    _empty_first(rig)
    rig.window._poll_disc_media()
    for thread in rig.window._tray_reader.threads():
        if thread not in stuck:
            thread.join(5.0)
    QApplication.processEvents()
    assert rig.rescans == [_OTHER]
    assert rig.window._tray_reader.is_out(_DEVICE)


def _a_rip_starts(rig: _Rig) -> None:
    rig.window._rip_thread = object()  # type: ignore[assignment]


def _a_disc_read_starts(rig: _Rig) -> None:
    rig.window._disc_info_thread = SimpleNamespace(isRunning=lambda: True)  # type: ignore[assignment]


def _another_drive_is_chosen(rig: _Rig) -> None:
    rig.selected = _OTHER


def _a_read_succeeded(rig: _Rig) -> None:
    rig.window._media_watcher.note_disc_present()


def _the_watcher_started_over(rig: _Rig) -> None:
    rig.window._media_watcher.reset()


def _the_drive_was_lost(rig: _Rig) -> None:
    rig.window._drive_watch = SimpleNamespace(absent=True)  # type: ignore[assignment]


@pytest.mark.parametrize(
    "meanwhile",
    [
        _a_rip_starts,
        _a_disc_read_starts,
        _another_drive_is_chosen,
        _a_read_succeeded,
        _the_watcher_started_over,
        _the_drive_was_lost,
    ],
)
def test_an_answer_that_no_longer_fits_is_dropped(
    rig: _Rig, meanwhile: Callable[[_Rig], None]
) -> None:
    """The checks are made where the answer lands, not only where it was asked."""
    _empty_first(rig)
    rig.window._poll_disc_media()
    heard: list[str] = []
    observe = rig.window._media_watcher.observe_event
    rig.window._media_watcher.observe_event = lambda status: (  # type: ignore[method-assign]
        heard.append(status),
        observe(status),
    )[1]
    meanwhile(rig)
    rig.answers()
    assert heard == [], "a stale answer reached the watcher"
    assert rig.rescans == []


def test_an_answer_that_lands_while_the_drive_is_being_freed_is_dropped(
    rig: _Rig,
) -> None:
    _empty_first(rig)
    rig.window._poll_disc_media()
    done = threading.Event()
    freeing = threading.Thread(target=done.wait, args=(5.0,), daemon=True)
    freeing.start()
    rig.window._force_stop_thread = freeing
    try:
        rig.answers()
        assert rig.rescans == []
    finally:
        done.set()
        freeing.join(5.0)


# --- the retry of a failed read --------------------------------------------


def test_a_retry_is_decided_without_a_drive_that_never_answers(rig: _Rig) -> None:
    """The panel must not go on saying nothing because the drive does."""
    decided: list[RetryConditions] = []
    rig.window._with_tray_state(_DEVICE, 0, decided.append)
    assert decided == []
    assert rig.window._retry_wait_timer.isActive()
    rig.window._retry_wait_timer.timeout.emit()
    assert [c.media_status for c in decided] == [UNAVAILABLE]
    assert not rig.window._retry_wait_timer.isActive()
    rig.answers()
    assert len(decided) == 1, "the late answer decided it a second time"


def test_a_new_read_drops_the_retry_waiting_for_the_drive(rig: _Rig) -> None:
    decided: list[RetryConditions] = []
    rig.window._with_tray_state(_DEVICE, 0, decided.append)
    rig.window._begin_disc_request()
    assert not rig.window._retry_wait_timer.isActive()
    rig.answers()
    assert decided == []


def test_a_retry_reads_the_other_conditions_when_the_answer_lands(rig: _Rig) -> None:
    decided: list[RetryConditions] = []
    rig.window._with_tray_state(_DEVICE, 0, decided.append)
    _a_rip_starts(rig)
    rig.answers()
    assert [c.rip_running for c in decided] == [True]


def test_a_retry_never_opens_a_drive_that_is_ripping(rig: _Rig) -> None:
    decided: list[RetryConditions] = []
    _a_rip_starts(rig)
    rig.window._with_tray_state(_DEVICE, 0, decided.append)
    assert [c.rip_running for c in decided] == [True]
    assert rig.drive.asked == []


# --- freeing the drive -----------------------------------------------------


def _free_after_a_stuck_scan(window: MainWindow) -> None:
    window._free_drive_for_scan("the scan is stuck")


def _force_stop(window: MainWindow) -> None:
    window._do_force_stop("manual")


@pytest.mark.parametrize(
    ("free", "called"),
    [
        (_free_after_a_stuck_scan, "free_drive"),
        (_force_stop, "force_stop_drive"),
    ],
)
def test_the_drive_is_freed_only_after_our_own_question_let_go(
    rig: _Rig,
    monkeypatch: pytest.MonkeyPatch,
    free: Callable[[MainWindow], None],
    called: str,
) -> None:
    freed = threading.Event()

    def stand_in(**_kwargs: object) -> str:
        freed.set()
        return ""

    monkeypatch.setattr(drive_control, called, stand_in)
    rig.window._poll_disc_media()
    free(rig.window)
    assert not freed.wait(0.2), "the drive was freed while this app held it open"
    rig.drive.answer.set()
    assert freed.wait(5.0), "the drive was never freed"


def test_a_closed_window_asks_nothing_and_acts_on_nothing(rig: _Rig) -> None:
    _empty_first(rig)
    rig.window._poll_disc_media()
    rig.window.close()
    rig.answers()
    poll_the_tray(rig.window)
    assert rig.rescans == []
    assert rig.drive.asked == [_DEVICE]


def test_a_disc_taken_out_closes_the_questions_about_it(
    rig: _Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An offer left open after the tray opened could still be accepted, and filled an
    empty list with the titles of a disc that was gone."""
    closed: list[str] = []
    window = rig.window
    monkeypatch.setattr(
        window, "_close_superseded_unknown_offer", lambda: closed.append("offer")
    )
    monkeypatch.setattr(
        window, "_close_superseded_picker", lambda: closed.append("picker")
    )
    monkeypatch.setattr(window._media_watcher, "_removal_confirm_s", 0.0)
    window._media_watcher.note_disc_present()
    rig.drive.status = OPEN
    window._poll_disc_media()
    rig.answers()
    assert sorted(closed) == ["offer", "picker"]
