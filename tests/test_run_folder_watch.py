"""A run whose folder leaves its place notices, goes on and loses nothing (R436).

The owner's Full acceptance run of 2026-12-25: its session folder left in the
middle of a rip, ten later steps failed on a missing file, and the eighteen-hour
run ended with no transcript and no report. The real runner, ticked by hand, on
real folders moved and deleted the way a file manager does it.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication
from test_uiscript_rip_verbs import _window

from platterpus import kernel_log
from platterpus.folder_watch import DELETED, MOVED
from platterpus.uiscript import run_folder_watch
from platterpus.uiscript.folder_moves import EVIDENCE, RIPS, moved_places
from platterpus.uiscript.report import Outcome, RunReport, render
from platterpus.uiscript.runner import ScriptRunner
from platterpus.uiscript.script import parse

_SCRIPT = "log one\nlog two\nlog three\nlog four"


class _Run:
    """A session's runner on the stand-in window, one tick at a time."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.session = tmp_path / "rig" / "session"
        self.evidence = self.session / "evidence" / "run"
        self.rips = self.session / "rips"
        for folder in (self.evidence, self.rips):
            folder.mkdir(parents=True)
        self.trash = tmp_path / "Trash"
        self.trash.mkdir()
        self.now = 1000.0
        monkeypatch.setattr(
            run_folder_watch, "time", SimpleNamespace(monotonic=lambda: self.now)
        )
        self.runner = ScriptRunner(_window())
        self.runner.contain_in(self.evidence, rips=self.rips)
        self.finished: list[RunReport] = []
        self.said: list[str] = []
        self.runner.finished.connect(self.finished.append)
        self.runner.announced.connect(self.said.append)

    def start(self, script: str = _SCRIPT) -> None:
        self.runner.start(parse(script), source=script)

    def tick(self, times: int = 1, seconds: float = 0.12) -> None:
        for _ in range(times):
            if not self.runner.running:
                return  # as the real timer: an ended run is not ticked
            self.now += seconds
            self.runner._tick()

    def finish(self) -> RunReport:
        self.tick(20)
        assert self.finished, "the run never ended"
        return self.finished[-1]

    def move_to_trash(self) -> Path:
        gone = self.trash / self.session.name
        self.session.rename(gone)
        return gone


@pytest.fixture
def run(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[_Run]:
    made = _Run(tmp_path, monkeypatch)
    yield made
    made.runner.stop("the test is over")


def test_a_run_moved_to_the_trash_keeps_its_record_and_says_where(run: _Run) -> None:
    """What happened on 2026-12-26, end to end."""
    run.start()
    run.tick(2)
    (run.evidence / "early.txt").write_text("written before", encoding="utf-8")
    gone = run.move_to_trash()
    run.tick(1, seconds=6.0)  # past the few seconds between looks
    assert run.evidence.is_dir() and run.rips.is_dir(), "not made again"
    assert len(run.said) == 1, "said once, for both folders"
    assert str(gone / "evidence" / "run") in run.said[0]
    assert run.said[0].startswith("⚠ ")

    report = run.finish()
    saved = json.loads((run.evidence / "report.json").read_text(encoding="utf-8"))
    transcript = (run.evidence / "transcript.txt").read_text(encoding="utf-8")
    assert [m["what"] for m in saved["folder_moves"]] == [EVIDENCE, RIPS]
    assert all(m["state"] == MOVED and not m["lost"] for m in saved["folder_moves"])
    assert f"to {gone / 'rips'}" in transcript
    assert "log four" in transcript, "the run did not go on"
    # Nothing is lost, so nothing failed.
    assert report.ok and "all checks passed" in transcript
    # Where the bundle finds the rest.
    assert moved_places(report, EVIDENCE) == [gone / "evidence" / "run"]
    assert moved_places(report, RIPS) == [gone / "rips"]


def test_a_deleted_folder_is_an_error_not_a_clean_run(run: _Run) -> None:
    """Every step passed, but the run's earlier evidence does not exist any more."""
    run.start()
    run.tick(2)
    shutil.rmtree(run.session)
    run.tick(1, seconds=6.0)
    report = run.finish()
    rows = [s for s in report.steps if s.outcome is Outcome.ERROR]
    assert len(rows) == 1 and "was deleted while the test ran" in rows[0].detail
    assert not report.ok
    assert {m.state for m in report.folder_moves} == {DELETED}
    assert moved_places(report, EVIDENCE) == []
    assert (run.evidence / "transcript.txt").is_file()


def test_a_trash_emptied_before_the_end_is_said_at_the_end(run: _Run) -> None:
    """Moved when it was noticed, deleted by the time the bundle is packed."""
    run.start()
    run.tick(2)
    run.move_to_trash()
    run.tick(1, seconds=6.0)
    assert [s.outcome for s in run.runner._report.steps].count(Outcome.INFO) == 1
    shutil.rmtree(run.trash)
    report = run.finish()
    assert not report.ok
    assert {m.state for m in report.folder_moves} == {DELETED}
    assert moved_places(report, RIPS) == []


def test_a_folder_moved_twice_is_packed_from_where_it_ended(run: _Run) -> None:
    run.start()
    run.tick(2)
    gone = run.move_to_trash()
    run.tick(1, seconds=6.0)
    put_back = run.session.with_name("session (restored)")
    gone.rename(put_back)
    report = run.finish()
    assert report.ok
    assert moved_places(report, RIPS) == [put_back / "rips"]


def test_a_folder_that_leaves_after_the_last_step_is_still_noticed(run: _Run) -> None:
    """The look before the report is written does not wait for its turn."""
    run.start("log only")
    run.tick(1)
    gone = run.move_to_trash()
    report = run.finish()
    assert moved_places(report, EVIDENCE) == [gone / "evidence" / "run"]
    assert (run.evidence / "report.json").is_file()


@pytest.mark.parametrize("used_before", [True, False])
def test_a_writer_does_not_wait_for_the_next_look(run: _Run, used_before: bool) -> None:
    """A step that writes a second after the move writes into a folder that is
    there: it asks for the folder first, and asking looks."""
    run.start()
    run.tick(1)
    if used_before:
        assert run.runner._ensure_artifact_dir() == run.evidence
    run.move_to_trash()
    folder = run.runner._ensure_artifact_dir()
    assert folder == run.evidence and folder.is_dir()
    assert len(run.said) == 1


def test_a_run_whose_folder_stays_says_nothing(run: _Run) -> None:
    """The control: the watch costs an ordinary run no row and no word."""
    run.start()
    run.tick(2)
    run.tick(1, seconds=6.0)
    report = run.finish()
    assert report.ok and run.said == [] and report.folder_moves == []
    assert report.as_dict()["folder_moves"] is None
    assert "NOTE:" not in render(report)
    assert [s.outcome for s in report.steps] == [Outcome.PASS] * 4


def test_a_check_that_faults_costs_the_run_nothing(
    run: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    run.start()
    run.tick(1)

    def broken(_self: object) -> Any:
        raise RuntimeError("a fault of ours")

    monkeypatch.setattr(run_folder_watch.FolderWatch, "fate", broken)
    run.tick(1, seconds=6.0)
    report = run.finish()
    assert report.ok and len(report.steps) == 4


def test_a_scripts_own_rips_folder_is_not_asked_about(
    qapp: QApplication, tmp_path: Path
) -> None:
    """It is the user's, and may be on a network share that does not answer: the
    question is asked on the GUI thread, so it is asked only of our own folder."""
    runner = ScriptRunner(_window(output_dir=str(tmp_path)))
    runner.start(parse("log one"))
    try:
        assert runner._ensure_artifact_dir() is not None
        folders = runner._run_folders
        assert folders is not None and list(folders.watched) == [EVIDENCE]
    finally:
        runner.stop("the test is over")


def test_a_kernel_capture_no_file_takes_is_in_the_transcript(
    run: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The five ERROR steps of 2026-12-26: the capture was read, could not be
    saved, and was dropped with *"the wait's own check faulted"*."""
    line = kernel_log.KernelLine("2026-12-26T07:33:13+00:00", "ata2: hard resetting")
    read = kernel_log.JournalRead((line,), "", ("journalctl", "-k"), 0)
    monkeypatch.setattr(kernel_log, "read_journal", lambda *_a: read)
    # A folder in the file's place: a write that fails with the run folder there.
    (run.evidence / "kernelthermal.txt").mkdir()
    run.start("record-kernel-log thermal")
    run.tick(1)
    for _ in range(500):
        if run.runner._deadline is None:
            break
        run.tick(1)
        import time

        time.sleep(0.01)
    row = run.runner._report.steps[0]
    assert row.outcome is Outcome.INFO, row.detail
    assert "kernelthermal.txt could not be saved (IsADirectoryError" in row.detail
    assert row.detail.count("ata2: hard resetting") == 2, "summary and full text"
