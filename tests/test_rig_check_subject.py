"""``rig-check`` grades the rip its script made, and names it (TASKS R165).

Until 2026-12-28 a ``rig-check`` with no folder took the newest rip on the whole
computer. A rip that never started writes nothing, so after one the newest rip was
an EARLIER section's: the cancel section of the Full run could be graded on the
section before it and pass. The three cases below are the three subjects the step
can have now. The third, "no rip was asked for", keeps the search on purpose: a
script that only looks at what is already there is a fair use of the step.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from platterpus import rip_compare
from platterpus.config import Config
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.runner import ScriptRunner
from platterpus.uiscript.script import parse

#: A real log of a real 14-track rip, so "parsed 14 track(s)" can only come from it.
_REAL_LOG = (
    Path(__file__).resolve().parent.parent
    / "output_reference"
    / "cyanrip_fork_flac"
    / "cyanrip_fork_police_classics.log"
)


def _rip_folder(root: Path, name: str) -> Path:
    """An album folder with a real ripper log in it, returned as the log's path."""
    folder = root / name
    folder.mkdir(parents=True)
    return Path(shutil.copy(_REAL_LOG, folder / "Album.log"))


def _window(log_file: Path | None) -> Any:
    """A stand-in window whose last finished rip wrote ``log_file``.

    It re-reads the file as the real window does. What it does not do is rip: the
    "a rip was asked for" half is set on the runner by :func:`_run`.
    """
    from PySide6.QtWidgets import QWidget

    from platterpus.parsers.cyanrip_log import parse_cyanrip_log

    def parsed(path: Path) -> Any:
        return parse_cyanrip_log(Path(path).read_text(encoding="utf-8"))

    window = QWidget()
    window._config = Config()  # type: ignore[attr-defined]  # a stand-in window
    window._last_rip_log = parsed(log_file) if log_file else None  # type: ignore[attr-defined]  # as above
    window._last_rip_log_file = log_file  # type: ignore[attr-defined]  # as above
    window.parse_rip_log_from_disk = parsed  # type: ignore[attr-defined]  # as above
    return window


@pytest.fixture
def other_rip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The newest rip on the computer, which no script here made."""
    folder = _rip_folder(tmp_path, "someone elses album").parent
    report = folder / "Album.platterpus.json"
    report.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(rip_compare, "default_report_roots", lambda *a, **k: [])
    monkeypatch.setattr(rip_compare, "newest_report", lambda _roots: report)
    return folder


def _run(
    window: Any, process_until: Any, artifacts: Path, *, asked_when: object = None
) -> list[Any]:
    """Run a bare ``rig-check`` and return the step records it left.

    ``asked_when`` is the parsed log the window held when a ``rip`` step ran, which
    is what the real ``rip`` step writes down; left out, no rip was asked for.
    """
    runner = ScriptRunner(window)
    if asked_when is not None:
        runner._rip_log_when_requested = asked_when
    done: list[Any] = []
    runner.finished.connect(done.append)
    runner.start(parse("rig-check"), source="rig-check")
    runner._artifact_dir = artifacts
    assert process_until(lambda: bool(done), timeout=30.0), "the run never finished"
    return list(done[0].steps)


def test_it_grades_the_rip_this_script_made(
    qapp: Any, process_until: Any, tmp_path: Path, other_rip: Path
) -> None:
    mine = _rip_folder(tmp_path, "the album this script ripped")
    steps = _run(_window(mine), process_until, tmp_path / "out", asked_when=object())
    assert len(steps) == 1
    assert f"the rip this script made: {mine.parent}" in steps[0].detail
    assert "parsed 14 track(s)" in steps[0].detail
    assert str(other_rip) not in steps[0].detail


def test_a_rip_that_never_started_is_not_graded_as_an_earlier_one(
    qapp: Any, process_until: Any, tmp_path: Path, other_rip: Path
) -> None:
    """The defect itself: the window still holds the rip BEFORE the one asked for."""
    window = _window(_rip_folder(tmp_path, "the section before"))
    steps = _run(
        window, process_until, tmp_path / "out", asked_when=window._last_rip_log
    )
    assert steps[0].outcome is Outcome.FAIL
    assert "no rip has finished since this section asked for one" in steps[0].detail
    # The rest of the check still ran, and its log checks say they did not.
    checked = steps[-1].detail
    assert "the rip this script made: none" in checked
    assert "SKIP  parser/log" in checked
    assert "track(s)" not in checked and str(other_rip) not in checked


def test_a_script_that_asked_for_no_rip_gets_the_newest_and_says_so(
    qapp: Any, process_until: Any, tmp_path: Path, other_rip: Path
) -> None:
    steps = _run(_window(None), process_until, tmp_path / "out")
    assert len(steps) == 1
    assert f"newest rip found: {other_rip}" in steps[0].detail
    assert "parsed 14 track(s)" in steps[0].detail


def test_a_real_rip_step_is_what_marks_a_rip_as_asked_for(qapp: Any) -> None:
    """The mark :func:`_run` sets by hand is the one a refused ``rip`` step sets."""
    from platterpus.uiscript.runner import _NO_RIP_REQUESTED

    window = _window(None)  # no rip controls, so the step is refused
    runner = ScriptRunner(window)
    assert runner._rip_log_when_requested is _NO_RIP_REQUESTED
    runner._execute(parse("rip")[0])
    assert runner._report.steps[-1].outcome is not Outcome.PASS
    assert runner._rip_log_when_requested is None
