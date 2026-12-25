"""``ok`` and ``cancel`` close the window the script opened (TASKS R432).

The step that closed the wrong window on 2026-12-25 recorded a pass:
*"cancelled 'Pick a MusicBrainz release'"* after ``open drive``. The symptom on
the real window is ``tests/test_run_started_during_a_disc_lookup.py``; these hold
the pairing itself, and the table it reads, against the real windows.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QCoreApplication, QEvent, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QWidget
from test_hold_for_user import make_window  # noqa: F401 — a fixture

from platterpus.uiscript import open_close_verbs, verbs
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.runner import ScriptRunner
from platterpus.uiscript.script import parse


class SettingsDialog(QDialog):  # the name IS the interface: matched by class name
    """Stands in for the window `open settings` shows."""


@pytest.fixture()
def host(qapp: QApplication) -> Iterator[QWidget]:
    """A bare window; every dialog a test opened on it is gone afterwards."""
    window = QWidget()
    yield window
    for child in window.findChildren(QDialog):
        child.hide()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _shown(kind: type[QDialog], title: str, parent: QWidget) -> QDialog:
    dialog = kind(parent)
    dialog.setWindowTitle(title)
    dialog.show()
    return dialog


def _step(runner: ScriptRunner, line: str) -> Any:
    runner._execute(parse(line)[0])
    return runner._report.steps[-1]


def test_cancel_leaves_a_window_that_opened_over_the_one_it_closes(
    host: QWidget,
) -> None:
    runner = ScriptRunner(host)
    runner._opened_target = "settings"
    settings = _shown(SettingsDialog, "Settings", host)
    picker = _shown(QDialog, "Pick a MusicBrainz release", host)
    record = _step(runner, "cancel")
    assert record.outcome is Outcome.PASS, record
    assert record.detail == "cancelled 'Settings'"
    assert not settings.isVisible() and picker.isVisible()
    # Answered: the next `cancel` has no `open` of its own, so it answers the
    # dialog on top, as it always has.
    assert _step(runner, "cancel").detail == "cancelled 'Pick a MusicBrainz release'"
    assert not picker.isVisible()


def test_cancel_fails_and_closes_nothing_when_its_window_is_not_up(
    host: QWidget,
) -> None:
    runner = ScriptRunner(host)
    runner._opened_target = "settings"
    picker = _shown(QDialog, "Pick a MusicBrainz release", host)
    record = _step(runner, "cancel")
    assert record.outcome is Outcome.FAIL, record
    assert "`open settings` asked for is not up" in record.detail
    assert "'Pick a MusicBrainz release' is, and was left alone" in record.detail
    assert picker.isVisible(), "a step closed a window the script did not open"


def test_ok_accepts_the_window_that_was_opened(host: QWidget) -> None:
    runner = ScriptRunner(host)
    runner._opened_target = "settings"
    settings = _shown(SettingsDialog, "Settings", host)
    _shown(QDialog, "Something else", host)
    assert _step(runner, "ok").detail == "accepted 'Settings'"
    assert settings.result() == QDialog.DialogCode.Accepted


def test_a_dialog_answered_by_name_ends_the_pairing(host: QWidget) -> None:
    """`open settings`, `answer-dialog cancel 5 Settings`, then a `cancel` meant
    for something else: that `cancel` is not about Settings any more."""
    runner = ScriptRunner(host)
    runner._opened_target = "settings"
    _shown(SettingsDialog, "Settings", host)
    runner._execute(parse("answer-dialog cancel 5 Settings")[0])
    runner._service_deadline()
    assert runner._report.steps[-1].outcome is Outcome.PASS
    other = _shown(QDialog, "Album already ripped", host)
    assert _step(runner, "cancel").outcome is Outcome.PASS
    assert not other.isVisible()


def test_a_new_run_forgets_the_window_the_last_one_opened(host: QWidget) -> None:
    """A run stopped between `open settings` and its `cancel` leaves the pairing
    behind; the next run's first `cancel` is about its own dialog."""
    runner = ScriptRunner(host)
    runner._opened_target = "settings"
    runner.start(parse("wait 60"))
    try:
        assert runner._opened_target == ""
    finally:
        runner.stop()


def test_every_openable_window_is_in_the_table_or_named_as_the_exception() -> None:
    assert set(open_close_verbs.OPENED_WINDOW) | {"dependencies"} == set(verbs.OPENABLE)
    assert len(open_close_verbs.OPENED_WINDOW) >= 7, "floor: the sweep below"


@pytest.mark.parametrize("target", sorted(open_close_verbs.OPENED_WINDOW))
def test_the_table_names_the_window_each_target_really_opens(
    target: str,
    make_window: Callable[..., Any],  # noqa: F811 — the fixture imported above
    process_until: Callable[..., bool],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Opened for real through its own menu method. A wrong class name here would
    fail a run's `cancel` in front of nobody."""
    window = make_window()
    # Set up drive asks for a drive first; the test machine has none.
    monkeypatch.setattr(window._drive_picker, "current_device", lambda: "/dev/sr0")
    window.show()
    seen: list[str] = []

    def _look() -> None:
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, QDialog) and widget.isVisible():
                seen.append(type(widget).__name__)
                widget.reject()

    for delay in (200, 600, 1500):
        QTimer.singleShot(delay, window, _look)
    getattr(window, verbs.OPENABLE[target])()
    process_until(lambda: bool(seen), timeout=5.0)
    assert seen[:1] == [open_close_verbs.OPENED_WINDOW[target]], seen
