"""Check an old rip's worker and window (TASKS R204).

The worker's ``cancel()`` must reach a child process it is blocked in (Critical
rule 9: a flag the blocked call never checks is a false promise), so one test
blocks the worker in a real ``sleep`` child and cancels it. The window must run
every job off the GUI thread, show what came back as plain text, save the
report, offer the corrected copies only when an offset was found, and stop its
thread on every way of closing.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog
from test_old_rip_check import EmptyCtdb, FakeAccurateRip, raw_decode, rip_at, write_rip
from test_old_rip_fix import RawRewriter

from platterpus import paths
from platterpus.ctdb import decode
from platterpus.old_rip import report_file
from platterpus.old_rip.check import CD_SHAPE, OldRipCheck
from platterpus.ui.old_rip_dialog import OldRipDialog
from platterpus.workers import abandoned_thread_count
from platterpus.workers import old_rip_worker as module
from platterpus.workers.old_rip_worker import CHECK, FIX, OldRipWorker

#: This test's own child: unique per test process, so a check for leftovers
#: cannot be failed by another suite's `sleep 30` running beside it.
_OWN_SLEEP: Final[str] = f"30.{os.getpid() % 100000:05d}"


def _wait(
    qapp: QApplication, condition: Callable[[], bool], timeout_s: float = 20.0
) -> None:
    deadline = time.monotonic() + timeout_s
    while not condition():
        assert time.monotonic() < deadline, "timed out waiting"
        qapp.processEvents()
        time.sleep(0.01)


@pytest.fixture
def raw_tools(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The worker's flac/metaflac seams, replaced by raw-PCM ones (no flac needed)."""
    calls: list[str] = []

    def span(self: OldRipWorker, path: Path, skip: int, until: int) -> bytes:
        calls.append(path.name)
        return raw_decode(path, skip, until)

    class Shape(RawRewriter):
        def stream_shape(self, _path: Path) -> tuple[int, int, int]:
            return CD_SHAPE

    monkeypatch.setattr(OldRipWorker, "_decode_span", span)
    monkeypatch.setattr(OldRipWorker, "_probe", lambda self, p: p.stat().st_size // 4)
    monkeypatch.setattr(OldRipWorker, "_rewriter", lambda self: Shape())
    return calls


def test_the_check_job_validates_the_folder_on_the_worker(
    tmp_path: Path, raw_tools: list[str]
) -> None:
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    worker = OldRipWorker(
        CHECK, tmp_path, accuraterip=FakeAccurateRip(), ctdb=EmptyCtdb()
    )
    got: list[object] = []
    worker.done.connect(got.append)
    worker.run()
    assert isinstance(got[0], str) and "holds no FLAC files" in got[0]


def test_the_check_job_checks_a_rip(tmp_path: Path, raw_tools: list[str]) -> None:
    plan = write_rip(tmp_path / "rip", rip_at(0))
    worker = OldRipWorker(
        CHECK, plan.folder, accuraterip=FakeAccurateRip(), ctdb=EmptyCtdb()
    )
    got: list[object] = []
    progress: list[tuple[int, int, str]] = []
    worker.done.connect(got.append)
    worker.progress.connect(lambda d, t, w: progress.append((d, t, w)))
    worker.run()
    assert isinstance(got[0], OldRipCheck) and got[0].verdict == "verified"
    assert progress and progress[-1][0] == progress[-1][1]  # it ends at done of total


def test_cancel_kills_the_child_the_worker_is_blocked_in(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real `sleep` child, killed by cancel(): the check ends at once, cancelled."""
    plan = write_rip(tmp_path / "rip", rip_at(0))
    monkeypatch.setattr(OldRipWorker, "_probe", lambda self, p: p.stat().st_size // 4)
    monkeypatch.setattr(
        OldRipWorker,
        "_rewriter",
        lambda self: type("S", (), {"stream_shape": lambda _s, _p: CD_SHAPE})(),
    )

    def blocking(
        path: Path, skip: int, until: int, runner: decode.Runner | None = None
    ) -> bytes:
        assert runner is not None
        # A duration no other test uses, so the leftover check below finds
        # only THIS child, not another run's `sleep 30` on a shared machine.
        proc = runner(["sleep", _OWN_SLEEP])
        if proc.returncode != 0:
            raise RuntimeError(f"killed ({proc.returncode})")
        return b""

    monkeypatch.setattr(module.decode, "decode_flac_span_to_pcm", blocking)
    worker = OldRipWorker(
        CHECK, plan.folder, accuraterip=FakeAccurateRip(), ctdb=EmptyCtdb()
    )
    got: list[object] = []
    worker.done.connect(got.append)
    runner = threading.Thread(target=worker.run)
    started = time.monotonic()
    runner.start()
    time.sleep(0.5)
    worker.cancel()
    runner.join(10)
    assert not runner.is_alive()
    assert time.monotonic() - started < 10
    _wait(qapp, lambda: bool(got))  # emitted on another thread: delivered queued
    assert isinstance(got[0], OldRipCheck) and got[0].cancelled
    leftover = subprocess.run(
        ["pgrep", "-f", f"^sleep {_OWN_SLEEP}$"], capture_output=True, check=False
    )
    assert leftover.returncode != 0 or not leftover.stdout.strip()


def test_a_fix_into_an_existing_folder_is_refused_on_the_worker(
    tmp_path: Path, raw_tools: list[str]
) -> None:
    plan = write_rip(tmp_path / "rip", rip_at(30))
    check = OldRipCheck(plan.folder, plan)
    (tmp_path / "taken").mkdir()
    worker = OldRipWorker(
        FIX,
        check,
        accuraterip=FakeAccurateRip(),
        ctdb=EmptyCtdb(),
        destination=tmp_path / "taken",
    )
    got: list[object] = []
    worker.done.connect(got.append)
    worker.run()
    assert isinstance(got[0], str) and "already exists" in got[0]


# --- the window -------------------------------------------------------------------------


@pytest.fixture
def dialog(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> OldRipDialog:
    # The report goes to the one folder of files to send (R270); a test's own.
    monkeypatch.setattr(paths, "SEND_DIR", tmp_path / "reports")
    window = OldRipDialog(None, ctdb=EmptyCtdb(), accuraterip=FakeAccurateRip())
    yield window  # type: ignore[misc]
    window.done(0)
    window.deleteLater()


def test_the_window_checks_offers_the_fix_and_writes_it(
    qapp: QApplication,
    dialog: OldRipDialog,
    tmp_path: Path,
    raw_tools: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = write_rip(tmp_path / "rip", rip_at(30))
    assert not dialog._check_button.isEnabled()
    dialog.set_folder(plan.folder)
    assert dialog._check_button.isEnabled()
    dialog.start_check()
    assert dialog.busy()
    _wait(qapp, lambda: not dialog.busy())
    text = dialog._findings.toPlainText()
    assert "moved +30 samples" in text
    assert not dialog._fix_button.isHidden()
    assert dialog._repair_button.isHidden()
    reports = list((tmp_path / "reports").glob("oldripcheck*.txt"))
    assert len(reports) == 1 and "moved +30 samples" in reports[0].read_text(
        encoding="utf-8"
    )
    monkeypatch.setattr(
        QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path)
    )
    dialog._fix_button.click()
    _wait(qapp, lambda: not dialog.busy())
    assert "Corrected copies of 3 file(s)" in dialog._findings.toPlainText()
    assert (tmp_path / "rip (offset corrected +30)").is_dir()
    # The fix is appended to the same report, not a second file.
    assert len(list((tmp_path / "reports").glob("*.txt"))) == 1
    assert "Corrected copies" in reports[0].read_text(encoding="utf-8")


def test_a_refused_folder_is_shown_and_offers_nothing(
    qapp: QApplication, dialog: OldRipDialog, tmp_path: Path, raw_tools: list[str]
) -> None:
    (tmp_path / "a.mp3").write_bytes(b"x")
    dialog.set_folder(tmp_path)
    dialog.start_check()
    _wait(qapp, lambda: not dialog.busy())
    assert "FLAC files only" in dialog._status.text()
    assert dialog._fix_button.isHidden() and dialog._repair_button.isHidden()


def test_closing_the_window_stops_its_thread(
    qapp: QApplication,
    dialog: OldRipDialog,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw_tools: list[str],
) -> None:
    plan = write_rip(tmp_path / "rip", rip_at(0))

    def slow(self: OldRipWorker, path: Path, skip: int, until: int) -> bytes:
        while not self._job.cancelled:
            time.sleep(0.01)
        raise RuntimeError("stopped")

    monkeypatch.setattr(OldRipWorker, "_decode_span", slow)
    before = abandoned_thread_count()
    dialog.set_folder(plan.folder)
    dialog.start_check()
    thread = dialog._thread
    assert thread is not None
    time.sleep(0.2)
    dialog.done(0)  # the funnel every close goes through
    assert not thread.isRunning()
    assert abandoned_thread_count() == before


def test_the_report_goes_to_the_folder_of_files_to_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R270's one folder, read when the report is written, never the logs folder."""
    monkeypatch.setattr(paths, "SEND_DIR", tmp_path / "send")
    assert report_file.reports_dir() == tmp_path / "send"
    assert report_file.reports_dir() != paths.LOG_DIR
    name = report_file.report_name(datetime(2026, 12, 7, 1, 2, 3, tzinfo=UTC))
    assert name == "oldripcheck20261207t010203z.txt"
    assert report_file.write_report("text\n", tmp_path / "send" / name) is None
    assert (tmp_path / "send" / name).read_text(encoding="utf-8") == "text\n"
