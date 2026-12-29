"""Run tests says when Platterpus, or the script chosen, is not the newest (TASKS R165).

The tests come inside the app, so an old Platterpus runs its own old tests, and
nothing in the script can know a newer one is out. On 2026-09-03 a whole night's run
waited by 0.6.34's time limits with 0.6.35 already published, and nothing on screen
said so. The Full acceptance run has since stopped itself in its first section
(`expect-newest-pair`); the other tests do not, and either way the screen where the
test is chosen is where to say it: before the disc is in the drive.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from hypothesis import example, given
from hypothesis import strategies as st
from PySide6.QtWidgets import QApplication
from test_ui_main_window import _make_window

from platterpus import __version__
from platterpus.uiscript import chosen_test, find_script, script_files
from platterpus.update_check import ReleaseInfo

#: The packaged script the file cases below are compared with.
_FULL = find_script.packaged_scripts_dir() / "fullacceptance.txt"


def _answer(monkeypatch: pytest.MonkeyPatch, version: str | None) -> None:
    """GitHub's answer to the window's next check; ``None`` is no network."""
    info = None if version is None else ReleaseInfo(version=version, url="x")
    monkeypatch.setattr(
        "platterpus.workers.update_worker.latest_release", lambda channel: info
    )


@pytest.fixture()
def make_window(qapp: QApplication) -> Any:
    """A real MainWindow, its threads stopped afterwards."""
    created: list[Any] = []

    def factory() -> Any:
        created.append(_make_window(qapp))
        return created[-1]

    yield factory
    for window in created:
        stop_window_threads(window)
        window.deleteLater()


# --- A newer Platterpus is out ----------------------------------------------------


def test_the_open_screen_says_a_newer_platterpus_is_out(
    make_window: Any, process_until: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _answer(monkeypatch, "99.0.1")
    window = make_window()
    screen = window.open_run_tests_dialog()
    try:
        label = screen._version_label
        assert not label.isVisible(), "no room is taken before there is an answer"
        assert process_until(label.isVisible)
        said = label.text()
        assert said.startswith(
            f"⚠ Platterpus 99.0.1 is out, and this is {__version__}."
        )
        assert "Help → Check for updates…" in said
        # In view whatever the window's height: not in the part that scrolls.
        assert not screen._scroll.isAncestorOf(label)
        # It informs. Whether to run an old version is the person's decision.
        assert screen._run_button.isEnabled()
        # And it stays while they look through the tests.
        screen.select_prebuilt("quickcheck")
        assert label.isVisible() and label.text() == said
    finally:
        screen.close()


@pytest.mark.parametrize("answer", [None, "0.0.1", "same", "not a version"])
def test_nothing_is_said_when_none_is_known_to_be_newer(
    make_window: Any,
    process_until: Any,
    monkeypatch: pytest.MonkeyPatch,
    answer: str | None,
) -> None:
    _answer(monkeypatch, __version__ if answer == "same" else answer)
    window = make_window()
    screen = window.open_run_tests_dialog()
    try:
        assert window._update_thread is not None, "opening the screen asked nothing"
        assert process_until(lambda: window._update_thread is None)
        assert screen._version_label.text() == ""
        assert not screen._version_label.isVisible()
    finally:
        screen.close()


def test_the_answer_is_kept_for_the_next_time_and_through_a_lost_network(
    make_window: Any, process_until: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _answer(monkeypatch, "99.0.1")
    window = make_window()
    window.open_run_tests_dialog().close()
    assert process_until(lambda: window._update_thread is None)
    assert process_until(lambda: window._run_tests_dialog is None)
    _answer(monkeypatch, None)
    screen = window.open_run_tests_dialog()
    try:
        label = screen._version_label
        assert label.isVisible() and "99.0.1" in label.text(), "not said at once"
        assert process_until(lambda: window._update_thread is None)
        assert label.isVisible() and "99.0.1" in label.text()
    finally:
        screen.close()


def test_the_question_opens_no_box(
    make_window: Any, process_until: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only Help → Check for updates… answers with a box; this one was not asked for."""
    from PySide6.QtWidgets import QMessageBox

    _answer(monkeypatch, "99.0.1")
    window = make_window()
    screen = window.open_run_tests_dialog()
    try:
        assert process_until(lambda: window._update_thread is None)
        assert window.findChildren(QMessageBox) == []
    finally:
        screen.close()


# --- The script chosen is another version's -----------------------------------------


@pytest.mark.parametrize(
    "name",
    ["fullacceptance.txt", "Full-Acceptance.txt", "fullacceptance (1).txt"],
)
def test_a_file_with_a_packaged_scripts_name_that_differs_says_so(
    tmp_path: Path, name: str
) -> None:
    file = tmp_path / name
    file.write_text("log an older copy\nwait 1\n", encoding="utf-8")
    choice = chosen_test.from_file(script_files.check_script_file(file))
    assert choice.runnable
    first = chosen_test.summary(choice).splitlines()[0]
    assert first.startswith(
        "⚠ This file is not the same as the fullacceptance.txt inside this Platterpus"
    )


@pytest.mark.parametrize("line_end", ["\n", "\r\n"])
def test_the_same_script_and_an_unrelated_one_say_nothing(
    tmp_path: Path, line_end: str
) -> None:
    text = _FULL.read_text(encoding="utf-8").replace("\n", line_end)
    same = tmp_path / "fullacceptance.txt"
    same.write_bytes(text.encode("utf-8"))
    mine = tmp_path / "myownprobe.txt"
    mine.write_text("wait 1\n", encoding="utf-8")
    for file in (same, mine, _FULL):
        choice = chosen_test.from_file(script_files.check_script_file(file))
        assert choice.runnable, choice.problem
        assert choice.note == "", file


@example(name="\x00", text="")  # a name no file can have, which raised
@given(name=st.text(max_size=40), text=st.text(max_size=40))
def test_asking_never_raises(name: str, text: str) -> None:
    said = find_script.packaged_script_it_differs_from(Path("/nowhere") / name, text)
    assert said == "" or said.endswith((".txt", ".pscript"))
    assert isinstance(chosen_test.newer_version_note(name, text), str)
