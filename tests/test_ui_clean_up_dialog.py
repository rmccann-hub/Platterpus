"""The Clean up old files window, and the worker behind it (TASKS R446)."""

from __future__ import annotations

import threading
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import QApplication, QLabel

from platterpus.old_files import (
    DAY_S,
    ClearResult,
    FoundFiles,
    Group,
    LeftOut,
    OldFile,
    Places,
)
from platterpus.ui import clean_up_dialog, local_time, main_window_provision
from platterpus.ui.clean_up_dialog import AGES, CleanUpDialog
from platterpus.ui.main_window_provision import ProvisioningMixin
from platterpus.workers import old_files_worker
from platterpus.workers.old_files_worker import OldFilesWorker

NOW = 1_800_000_000.0


def _old(name: str, group: Group, days: float, suggested: bool = True) -> OldFile:
    return OldFile(
        Path("/data") / name,
        group,
        1_000_000,
        NOW - days * DAY_S,
        suggested,
        "" if suggested else "the only copy",
    )


FILES = (
    _old("run1", Group.TEST_RUNS, 40),
    _old("run2", Group.TEST_RUNS, 10),
    _old("run3", Group.TEST_RUNS, 2),
    _old("unsent", Group.UNSENT_RUNS, 40, suggested=False),
    _old("log.txt.1", Group.LOGS, 40),
)


@pytest.fixture()
def places(tmp_path: Path) -> Places:
    return Places(*[tmp_path] * 6, None)


def _dialog(
    qapp: QApplication,
    files: tuple[OldFile, ...] = FILES,
    left_out: tuple[LeftOut, ...] = (),
) -> CleanUpDialog:
    dialog = CleanUpDialog(scan_on_open=False, now=lambda: NOW)
    dialog._on_scanned(FoundFiles(files, left_out))
    dialog._on_look_finished(None)
    return dialog


def _names(dialog: CleanUpDialog) -> list[str]:
    return [f.path.name for f in dialog.ticked()]


def test_it_opens_on_a_week_with_the_suggested_ones_ticked(qapp: QApplication) -> None:
    dialog = _dialog(qapp)
    assert _names(dialog) == ["run1", "run2", "log.txt.1"]
    assert "3 ticked, 3 MB." in dialog._status_label.text()
    assert "1 newer one is not listed" in dialog._status_label.text()
    assert dialog._clear_button.isEnabled()


def test_the_age_narrows_and_widens_and_keeps_the_persons_own_ticks(
    qapp: QApplication,
) -> None:
    dialog = _dialog(qapp)
    row = next(r for r, f in dialog._rows() if f.path.name == "run2")
    row.setCheckState(0, Qt.CheckState.Unchecked)
    dialog._age.setCurrentIndex(1)  # a month
    assert _names(dialog) == ["run1", "log.txt.1"]
    dialog._age.setCurrentIndex(2)  # everything not in use
    assert [w for w, _d in AGES][2] == "Everything Platterpus does not need"
    assert _names(dialog) == ["run1", "run3", "log.txt.1"], "the untick was forgotten"


def test_each_row_has_the_day_it_changed_as_the_persons_system_writes_it(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R514: it was the record's form, ``2026-12-18``."""
    noon = datetime(2026, 12, 18, 12).astimezone().timestamp()
    file = replace(FILES[0], changed=noon)
    for system, day in (("en_US", "Fri Dec 18, 2026"), ("de_DE", "18.12.26")):
        monkeypatch.setattr(local_time, "_system", lambda name=system: QLocale(name))
        dialog = _dialog(qapp, (file,))
        assert [row.text(2) for row, _f in dialog._rows()] == [day]


def test_a_file_dated_past_any_calendar_does_not_empty_the_list(
    qapp: QApplication,
) -> None:
    """A disk can hold a file dated before the year 1, where Python's dates begin. The
    one row raised, and no row after it was made."""
    odd = replace(FILES[0], changed=-1e14)
    dialog = _dialog(qapp, (odd, FILES[1]))
    assert _names(dialog) == ["run1", "run2"]
    assert dialog._rows()[0][0].text(2) == "unknown"


def test_a_heading_ticks_its_rows(qapp: QApplication) -> None:
    dialog = _dialog(qapp)
    head = dialog._tree.topLevelItem(0)
    assert head is not None and head.text(0) == f"{Group.TEST_RUNS.value} (2)"
    head.setCheckState(0, Qt.CheckState.Unchecked)
    assert _names(dialog) == ["log.txt.1"]
    dialog._fill()  # and it is remembered like any other tick
    assert _names(dialog) == ["log.txt.1"]


def test_nothing_ticked_leaves_nothing_to_press(qapp: QApplication) -> None:
    dialog = _dialog(qapp, (FILES[3],))
    assert dialog.ticked() == () and not dialog._clear_button.isEnabled()
    assert "the only copy" in dialog._rows()[0][0].text(0)


def test_with_nothing_old_it_says_so(qapp: QApplication) -> None:
    empty = _dialog(qapp, ())
    assert empty._status_label.text() == "✓ There is nothing old to clean up."
    young = _dialog(qapp, (FILES[2],))
    assert young._status_label.text() == (
        "✓ Nothing that old to clean up. 1 newer one is not listed."
    )


def _shown_rows(dialog: CleanUpDialog) -> list[tuple[str, bool]]:
    """Every row under a heading: its text, and whether it has a box to tick."""
    rows: list[tuple[str, bool]] = []
    for at in range(dialog._tree.topLevelItemCount()):
        head = dialog._tree.topLevelItem(at)
        assert head is not None
        for n in range(head.childCount()):
            row = head.child(n)
            box = bool(row.flags() & Qt.ItemFlag.ItemIsUserCheckable)
            rows.append((row.text(0), box))
    return rows


def test_what_is_not_offered_is_shown_with_the_reason(qapp: QApplication) -> None:
    """97 MB was missing from the list without a word (the owner, 2026-12-28, R509)."""
    why = "it changed 4 minutes ago, so it may be in use. Look again in an hour"
    dialog = _dialog(qapp, left_out=(LeftOut(Path("/data/run9"), why),))
    assert (f"/data/run9\n{why}", False) in _shown_rows(dialog)
    assert "1 is not offered now; the end of the list says why." in (
        dialog._status_label.text()
    )
    # And it cannot be cleared, whatever is pressed.
    dialog._age.setCurrentIndex(len(AGES) - 1)
    for row, _file in dialog._rows():
        row.setCheckState(0, Qt.CheckState.Checked)
    assert "run9" not in _names(dialog)


def test_an_empty_list_still_says_what_was_left_out(qapp: QApplication) -> None:
    dialog = _dialog(qapp, (), (LeftOut(Path("/data/run9"), "your music is in it"),))
    text = dialog._status_label.text()
    assert "1 is not offered now" in text
    assert ("/data/run9\nyour music is in it", False) in _shown_rows(dialog)


def test_it_says_how_many_are_not_ticked(qapp: QApplication) -> None:
    """The one left standing on 2026-12-28 was unticked on purpose, and it did not say."""
    assert "1 is not ticked." in _dialog(qapp)._status_label.text()


def test_it_says_music_is_never_listed(qapp: QApplication) -> None:
    dialog = _dialog(qapp)
    said = " ".join(label.text() for label in dialog.findChildren(QLabel))
    assert "Your music, your settings, the app itself and what it still uses" in said


def test_no_button_clears_on_a_bare_enter(qapp: QApplication) -> None:
    dialog = _dialog(qapp)
    assert not dialog._clear_button.isDefault()


def test_the_result_is_on_the_rows_and_in_the_last_line(qapp: QApplication) -> None:
    dialog = _dialog(qapp)
    dialog._on_cleared(ClearResult((FILES[0],), ((FILES[1], "it is still there"),)))
    shown = [r.text(0) for r, _f in dialog._rows()]
    assert not any("run1" in text for text in shown)
    assert "⚠ /data/run2\nit is still there" in shown
    assert "1 item is still there; the list says why." in dialog._status_label.text()


def test_a_crash_is_said_and_the_list_stays(qapp: QApplication) -> None:
    dialog = _dialog(qapp)
    dialog._on_cleared(None)
    assert dialog._status_label.text().startswith("⚠ The clean-up stopped.")
    assert len(dialog._rows()) == 4


def test_look_then_clear_through_real_threads(
    qapp: QApplication, process_until, places: Places, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The whole window: it looks on a worker thread, then clears the ticked ones."""
    threads: list[str] = []
    cleared: list[tuple[OldFile, ...]] = []

    def scan(_places: Places, stopped: object = None) -> FoundFiles:
        threads.append(threading.current_thread().name)
        return FoundFiles(FILES)

    def clear(files, _places, _trash, progress, stopped):  # type: ignore[no-untyped-def]  # a stand-in
        threads.append(threading.current_thread().name)
        for file in files:
            progress(file)
        cleared.append(files)
        return ClearResult(files)

    monkeypatch.setattr(old_files_worker.old_files, "scan", scan)
    monkeypatch.setattr(old_files_worker.old_files, "clear", clear)
    dialog = CleanUpDialog(
        build_worker=lambda files: OldFilesWorker(places, files), now=lambda: NOW
    )
    assert not dialog._clear_button.isEnabled(), "nothing to press while it looks"
    assert process_until(lambda: dialog._worker is None)
    dialog._clear_button.click()
    dialog._clear_button.click()  # a second click while it runs does nothing
    assert process_until(lambda: dialog._worker is None)
    assert [[f.path.name for f in files] for files in cleared] == [
        ["run1", "run2", "log.txt.1"]
    ]
    assert "Cleared 3 items" in dialog._status_label.text()
    assert len(threads) == 2
    assert threading.main_thread().name not in threads
    dialog.reject()


def test_closing_stops_the_look(
    qapp: QApplication, process_until, places: Places, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Closing sets the flag the engine reads before every file."""
    looking = threading.Event()
    ended = threading.Event()

    def scan(_places: Places, stopped) -> FoundFiles:  # type: ignore[no-untyped-def]  # a stand-in
        looking.set()
        while not stopped():
            threading.Event().wait(0.005)
        ended.set()
        return FoundFiles()

    monkeypatch.setattr(old_files_worker.old_files, "scan", scan)
    dialog = CleanUpDialog(build_worker=lambda files: OldFilesWorker(places, files))
    assert looking.wait(5)
    dialog.reject()
    assert ended.is_set(), "the look went on after the window closed"


def test_a_crash_in_either_job_still_finishes(
    places: Places, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(old_files_worker.old_files, "scan", broken)
    monkeypatch.setattr(old_files_worker.old_files, "clear", broken)
    worker = OldFilesWorker(places)
    scanned: list[object] = []
    finished: list[object] = []
    worker.scanned.connect(scanned.append)
    worker.finished.connect(finished.append)
    worker.scan()
    worker.clear()
    assert scanned == [FoundFiles()] and finished == [None, None]


def test_the_trash_is_the_desktops_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Qt's own Trash, so the file can be restored from the file manager."""
    from PySide6.QtCore import QFile

    asked: list[str] = []
    monkeypatch.setattr(QFile, "moveToTrash", lambda path: asked.append(path) or True)
    assert old_files_worker.to_trash(tmp_path / "x") is True
    assert asked == [str(tmp_path / "x")]


# --- When the menu item refuses ---------------------------------------------


class _Runner:
    running = True


class _Console:
    runner = _Runner()


class _Window(ProvisioningMixin):
    """The mixin's own state and nothing else: no window is built."""

    def __init__(self, **state: object) -> None:
        self._rip_thread = None
        self._script_console = None
        self._acceptance_layout = None
        self.__dict__.update(state)


@pytest.mark.parametrize(
    ("busy", "why"),
    [
        ("_rip_thread", "a rip is running"),
        ("_script_console", "a test run is going"),
        ("_acceptance_layout", "a test session is running"),
    ],
)
def test_it_will_not_open_while_something_uses_the_files(
    monkeypatch: pytest.MonkeyPatch, busy: str, why: str
) -> None:
    said: list[str] = []
    opened: list[object] = []
    monkeypatch.setattr(
        main_window_provision.message_boxes,
        "information",
        lambda _parent, _title, text: said.append(text),
    )
    monkeypatch.setattr(main_window_provision, "run_window_modal", opened.append)
    _Window(**{busy: _Console()}).open_clean_up_dialog()
    assert opened == [] and why in said[0]


def test_it_opens_when_nothing_is_running(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[object] = []
    monkeypatch.setattr(main_window_provision, "run_window_modal", opened.append)
    monkeypatch.setattr(clean_up_dialog, "CleanUpDialog", lambda parent: "the window")
    _Window().open_clean_up_dialog()
    assert opened == ["the window"]
