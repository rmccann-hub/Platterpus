"""A test run started while the app is still looking up the disc (TASKS R432).

The owner's Full acceptance run of 2026-12-25 (0.7.141) stopped after 11 minutes
and read no audio. It was started 22 s after the app, before the disc's first
lookup had come back, so *Pick a MusicBrainz release* opened by itself while the
script was opening and closing windows. Two defects of ours met there:

* **The step's ``cancel`` closed the wrong window.** A scripted run shows its
  windows without taking focus, and such a window is not one Qt counts as modal
  (`quiet_presentation.hold_modality`), so "the dialog on top" came from the order
  Qt happens to list windows in. ``open drive`` / ``cancel`` closed the picker,
  the next ``cancel`` closed *Set up drive*, and *Settings* was left on screen.
* **A closed picker still counted as open.** Its own code ran only once every
  window opened after it had closed too, so for 107 s the rescan's answer for the
  same disc was declined (*"its release picker is still open"*) and nothing asked
  again.

These run the real runner on the real window, with the pickers and dialogs in
their own nested event loops, as the app has them.
"""

from __future__ import annotations

import ast
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QWidget
from test_hold_for_user import _DISC, _RELEASES, make_window  # noqa: F401 — a fixture

from platterpus.ui import hold_for_user
from platterpus.ui.dialogs import quiet_presentation
from platterpus.ui.dialogs.auto_center import DialogCenterFilter
from platterpus.ui.release_picker import ReleasePickerDialog
from platterpus.uiscript import runner as _runner
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.runner import ScriptRunner
from platterpus.uiscript.script import parse

#: Every test here must end inside this many seconds: a dialog left in its own
#: event loop would otherwise hold the test for good.
_LIMIT_S = 20.0


@pytest.fixture()
def quiet_app(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The app as a scripted run has it: its window filter, quiet windows, and no
    window of ours active, because the person is using another program. The
    offscreen display makes every new window the active one, which the owner's
    desktop did not: with it left so, the wrong-window test passed on the code
    that failed on the rig."""
    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: None))
    monkeypatch.setattr(
        quiet_presentation, "another_program_is_in_front", lambda: False
    )
    window_filter = DialogCenterFilter()
    qapp.installEventFilter(window_filter)
    quiet_presentation.present_quietly(True)
    yield
    quiet_presentation.present_quietly(False)
    quiet_presentation._held.clear()
    qapp.removeEventFilter(window_filter)


def _visible_dialogs() -> list[str]:
    return sorted(
        w.windowTitle()
        for w in QApplication.topLevelWidgets()
        if isinstance(w, QDialog) and w.isVisible()
    )


def _close_everything() -> None:
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, QDialog) and widget.isVisible():
            widget.reject()


def _show_picker(window: Any) -> None:
    """The disc's own lookup answers with several releases, as at launch."""
    window._current_disc_id = _DISC
    window._on_mb_releases(_DISC, _RELEASES)


def _run_script(
    window: Any, script: str, process_until: Callable[..., bool]
) -> tuple[ScriptRunner, list[str]]:
    """Run ``script`` on ``window`` to its end: the runner, and the dialogs left on
    screen then. Every dialog is closed as the script ends, or at the limit: each
    is in an event loop of its own, and the test returns only when all have ended."""
    runner = ScriptRunner(window)
    left: list[list[str]] = []

    def _ended(_report: object) -> None:
        left.append(_visible_dialogs())
        _close_everything()

    runner.finished.connect(_ended)
    QTimer.singleShot(int(_LIMIT_S * 1000), window, _close_everything)
    runner.start(parse(script))
    process_until(lambda: bool(left), timeout=_LIMIT_S + 5.0)
    assert left, "the script never ended"
    return runner, left[0]


def test_cancel_closes_the_window_the_step_before_it_opened(
    quiet_app: None,
    make_window: Callable[..., Any],  # noqa: F811 — the fixture imported above
    process_until: Callable[..., bool],
) -> None:
    """The run's symptom: a picker is already up, and each `open`/`cancel` pair
    must close its own window and leave the picker for the step that answers it."""
    window = make_window()
    window.show()
    QTimer.singleShot(0, window, lambda: _show_picker(window))
    pairs = 6  # Qt's own order is arbitrary, so one pair could pass by luck
    runner, left = _run_script(
        window,
        "wait 0.3\n" + "open settings\ncancel\nopen setup\ncancel\n" * pairs,
        process_until,
    )
    cancels = [r.detail for r in runner._report.steps if r.source == "cancel"]
    assert cancels == ["cancelled 'Settings'", "cancelled 'Set up Platterpus'"] * pairs
    assert left == ["Pick a MusicBrainz release"]


def test_the_dialog_on_top_is_the_newest_whatever_opened_it(
    quiet_app: None, qapp: QApplication
) -> None:
    """Without the `open` pairing: `snapshot`, `answer-dialog` and the guard that
    closes a dialog nobody answers all act on the dialog on top."""
    host = QWidget()
    dialogs = [QDialog(host) for _ in range(8)]
    try:
        for n, dialog in enumerate(dialogs):
            dialog.setWindowTitle(f"question {n}")
            dialog.setWindowModality(Qt.WindowModality.WindowModal)
            dialog.show()
            assert _runner._active_dialog() is dialog, f"after question {n} opened"
        assert QApplication.activeModalWidget() is None, (
            "floor: Qt counts none of them, which is what made this wrong"
        )
        for dialog in reversed(dialogs):
            assert _runner._active_dialog() is dialog
            dialog.reject()
        assert _runner._active_dialog() is None
        # A question outranks a reading window opened after it, as before: it is
        # the one that blocks the app.
        dialogs[0].show()
        reading = QDialog(host)
        reading.show()
        assert _runner._active_dialog() is dialogs[0]
        reading.hide()
    finally:
        for dialog in dialogs:
            dialog.hide()
        host.deleteLater()


def test_the_picker_waits_for_a_window_opened_without_taking_focus(
    quiet_app: None,
    make_window: Callable[..., Any],  # noqa: F811
    process_until: Callable[..., bool],
) -> None:
    """The owner's log, 2026-12-23 21:01:53: the picker that waits while another
    window is in use (TASKS R96) opened over Set up drive, because Qt does not
    count a window shown without taking focus."""
    window = make_window()
    window.show()
    in_use = QDialog(window)
    in_use.setWindowTitle("Set up drive")
    in_use.setWindowModality(Qt.WindowModality.WindowModal)
    in_use.show()
    _show_picker(window)
    assert _visible_dialogs() == ["Set up drive"], "it opened over a window in use"
    assert window._mb_picker_held_for == _DISC
    in_use.reject()
    seen: list[str] = []

    def _look() -> None:
        seen.extend(_visible_dialogs())
        _close_everything()

    QTimer.singleShot(3 * hold_for_user.RETRY_MS, window, _look)
    process_until(lambda: bool(seen), timeout=10.0)
    assert seen == ["Pick a MusicBrainz release"], "held, then never asked"


def test_a_closed_picker_does_not_decline_the_next_scans_answer(
    quiet_app: None,
    make_window: Callable[..., Any],  # noqa: F811
    process_until: Callable[..., bool],
) -> None:
    """The second defect, alone: the picker closes while a window opened after it
    is still up, and the same disc's next answer must ask again."""
    window = make_window()
    window.show()
    asked: list[bool] = []
    chosen: list[str] = []
    window._fetch_release_detail = lambda mbid, _context: chosen.append(mbid)

    def _picker() -> ReleasePickerDialog | None:
        found = _runner._release_picker()
        return found if isinstance(found, ReleasePickerDialog) else None

    def _close_the_picker_under_settings() -> None:
        first = _picker()
        assert first is not None
        first.reject()
        assert "Settings" in _visible_dialogs(), "floor: Settings is still up"
        assert window._mb_picker_open_for == "", "a closed picker still counts as open"
        assert window._open_release_picker is None
        for widget in QApplication.topLevelWidgets():
            if widget.isVisible() and widget.windowTitle() == "Settings":
                widget.reject()
        QTimer.singleShot(0, window, _ask_again)

    def _ask_again() -> None:
        QTimer.singleShot(200, window, _answer)
        _show_picker(window)

    def _answer() -> None:
        second = _picker()
        asked.append(second is not None)
        if second is not None:
            second.accept()

    QTimer.singleShot(0, window, lambda: _show_picker(window))
    QTimer.singleShot(200, window, window._on_open_settings)
    QTimer.singleShot(700, window, _close_the_picker_under_settings)
    QTimer.singleShot(int(_LIMIT_S * 1000), window, _close_everything)
    process_until(lambda: bool(asked), timeout=_LIMIT_S)
    assert asked == [True], "the next answer for the same disc was declined"
    assert chosen == [_RELEASES[0].mbid], "answered once, with what was picked"
    assert window._mb_release_chosen_for == _DISC


def test_settle_scan_leaves_no_window_of_the_apps_own(
    quiet_app: None,
    make_window: Callable[..., Any],  # noqa: F811
    process_until: Callable[..., bool],
) -> None:
    """Section D's first two steps, with the lookup's answer still on its way."""
    window = make_window()
    window.show()
    QTimer.singleShot(1200, window, lambda: _show_picker(window))
    runner, left = _run_script(
        window,
        "settle-scan\nexpect-dialog none\nopen settings\ncancel\nexpect-dialog none",
        process_until,
    )
    outcomes = [(r.source, r.outcome) for r in runner._report.steps]
    assert all(o is Outcome.PASS for _s, o in outcomes), runner._report.steps
    settled = runner._report.steps[0].detail
    assert "the app's own disc scan: its release picker is open (2" in settled
    assert "closed 'Pick a MusicBrainz release' with Cancel" in settled
    # What `start-disc` reads to say that MusicBrainz did answer (TASKS R434).
    assert window._last_mb_answer == (window._current_disc_id, len(_RELEASES))
    assert left == []


def test_both_full_scripts_settle_the_scan_before_they_open_a_window() -> None:
    """And say so if a window is left: the run of 2026-12-25 left *Settings* up
    for the rest of the section with every step green."""
    root = Path(__file__).resolve().parents[1] / "src/platterpus/rig_scripts"
    for name in ("fullacceptance.txt", "fullacceptanceonedisc.txt"):
        lines = [
            line
            for line in (root / name).read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")
        ]
        first_open = next(i for i, x in enumerate(lines) if x.startswith("open "))
        assert lines[first_open - 2 : first_open] == [
            "settle-scan",
            "expect-dialog none",
        ], name
        section_d = lines[first_open : lines.index("open setup") + 4]
        assert section_d[-1] == "expect-dialog none", (name, section_d[-4:])


def test_only_one_module_asks_qt_which_window_is_modal() -> None:
    """Qt does not count a window shown without taking focus, so its answer is
    wrong in a scripted run and whenever another program is in front."""
    root = Path(__file__).resolve().parents[1] / "src/platterpus"
    asking = [
        path.relative_to(root).as_posix()
        for path in sorted(root.rglob("*.py"))
        if any(
            isinstance(node, ast.Attribute) and node.attr == "activeModalWidget"
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        )
    ]
    assert asking == ["ui/dialogs/open_windows.py"], asking
