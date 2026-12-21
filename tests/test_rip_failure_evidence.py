"""A rip that ends badly leaves what a stranger needs to send (TASKS R403, KDD-53).

The owner, 2026-12-21: *"We can't know what we don't know, like other drives;
make the code and error reporting robust so we can learn."* The audit of that day
read the rip-failure path as a person with an untested drive meets it: the drive
hangs before cyanrip opens its log, they cancel, and the report bundle holds an
INFO app log with none of cyanrip's lines, no diagnostic, and no report.

Each test drives the real code path (the rip worker on a stand-in handle, the
window's slots, the bundle builder) and asserts what reaches the person's log,
report or bundle, not that a helper was asked for it.

Text only; no audio (Critical rule 8).
"""

from __future__ import annotations

import logging
import tarfile
import threading
import time
from collections.abc import Generator, Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtWidgets import QApplication
from test_rip_worker import _FakeBackend, _FakeHandle, _params
from test_ui_main_window import _make_window

from platterpus import diagnostics, evidence_bundle, help_content, report_writer
from platterpus.workers.rip_worker import RipParameters, RipWorker

#: What a stand-in cyanrip prints before it reads the table of contents, where a
#: drive nobody has tested hangs: the banner and the device, then nothing.
_BANNER = "cyanrip 0.9.4-rc3+platterpus.39 (platterpus-fork-gTEST)"
_OPENING = "Opening drive /dev/sr0 ..."
_ARGV = ("cyanrip", "-d", "/dev/sr0", "-N", "-D", "{album}")


@pytest.fixture(autouse=True)
def _fresh_diagnostics() -> Iterator[None]:
    """The collector is process-wide; each test reads only its own records."""
    diagnostics.clear()
    yield
    diagnostics.clear()


def _items(code: str) -> list[diagnostics.Diagnostic]:
    return [i for i in diagnostics.default_log().items() if i.code == code]


class _HangsThenCancelled(_FakeHandle):
    """Prints the banner, then the person cancels, then cyanrip's stop notice.

    The cancel lands mid-stream at a known point, as Cancel does on a drive that
    hangs on the table of contents: the ripper said two lines and no log exists.
    """

    def __init__(self) -> None:
        super().__init__(lines=(), exit_code=-15)
        self.worker: RipWorker | None = None
        self.argv: tuple[str, ...] = _ARGV

    def log_lines(self) -> Iterator[str]:
        yield _BANNER
        yield _OPENING
        assert self.worker is not None
        self.worker.cancel()
        yield "\r"
        yield "Trying to quit"


# --- The worker: a cancel keeps what the ripper said ------------------------------


def test_a_rip_cancelled_before_its_log_records_what_the_ripper_said(
    qapp: QApplication, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The ripper's lines reach an INFO log, inside a ``ripper.cancelled`` record.

    Every ripper line is logged at DEBUG, and the cancel path recorded nothing, so
    a person whose drive hung and who pressed Cancel sent an app log (INFO by
    default) with none of cyanrip's words in it.
    """
    handle = _HangsThenCancelled()
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    handle.worker = worker
    with caplog.at_level(logging.INFO):
        worker.start_rip()

    (cancel,) = _items("ripper.cancelled")
    assert cancel.severity == diagnostics.WARNING
    assert cancel.exit_code == -15
    assert cancel.argv == _ARGV
    assert _BANNER in cancel.detail and "Trying to quit" in cancel.detail
    assert "the album pass was cancelled; it exited -15" in cancel.message
    # What the person's log file holds at its default level, not only the report.
    info_text = "\n".join(
        r.getMessage() for r in caplog.records if r.levelno >= logging.INFO
    )
    assert "platterpus-diagnostic [warning] ripper.cancelled" in info_text
    assert _OPENING in info_text, "the ripper's words are still DEBUG-only"


def test_a_cancelled_ripper_never_reaped_says_so_and_has_no_exit_code(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Tri-state: a ripper stuck past SIGKILL has no exit status, never a number.

    Also the drive that hangs before cyanrip prints anything: the record says the
    ripper printed nothing, rather than carry an empty detail without a word.
    """
    handle = _FakeHandle(lines=(), never_exits=True, cancel_returns=None)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.cancel()
    worker.start_rip()

    (cancel,) = _items("ripper.cancelled")
    assert cancel.exit_code is None
    assert "never reaped" in cancel.message
    assert "printed nothing at all" in cancel.message
    assert cancel.detail == ""


def test_a_failed_rip_that_was_not_cancelled_is_not_recorded_as_cancelled(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The floor: the cancel record answers to the cancel, not to any bad ending."""
    handle = _FakeHandle(lines=[_BANNER, "cyanrip: Unable to open device"], exit_code=1)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()

    assert _items("ripper.nonzero_exit"), "the failure itself was not recorded"
    assert not _items("ripper.cancelled")


# --- The window: the stall, the report, the bundle, the close ---------------------


@pytest.fixture()
def window(qapp: QApplication) -> Generator[Any]:
    made = _make_window(qapp)
    yield made
    stop_window_threads(made)
    made.deleteLater()


def _arm_fake_rip(window: Any, tmp_path: Path) -> None:
    """A rip in flight, without a thread, as the liveness tests arm one."""
    window._rip_thread = object()  # sentinel: only tested for None
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="",
        output_dir=tmp_path,
        track_template="t",
        disc_template="d",
    )


def test_a_stall_is_recorded_once_per_stall_with_its_track_and_silence(
    window: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The banner was all a stall left: nothing in the log, nothing in the report."""
    _arm_fake_rip(window, tmp_path)
    window._rip_progress.set_current_track(7)
    window._last_rip_signal_at = time.monotonic() - 600
    with caplog.at_level(logging.INFO):
        window._check_rip_liveness()
        window._check_rip_liveness()  # the same stall, a timer tick later

        (stall,) = _items("ripper.stall_detected")
        assert stall.track == 7
        assert stall.severity == diagnostics.WARNING
        assert "on track 7" in stall.message
        assert "for 600 s" in stall.detail
        assert "platterpus-diagnostic [warning] ripper.stall_detected" in caplog.text

        # The rip speaks again: the log says the stall ended, and a new silence
        # is a new stall, recorded again.
        window._note_rip_signal()
        assert "spoke again after" in caplog.text
        window._last_rip_signal_at = time.monotonic() - 100
        window._check_rip_liveness()
    assert len(_items("ripper.stall_detected")) == 2


def test_a_stall_before_any_track_says_so(window: Any, tmp_path: Path) -> None:
    """A drive that hangs on the table of contents has no track to name."""
    _arm_fake_rip(window, tmp_path)
    window._last_rip_signal_at = time.monotonic() - 120
    window._check_rip_liveness()
    (stall,) = _items("ripper.stall_detected")
    assert stall.track is None
    assert "before any track" in stall.message


def test_a_cancelled_rip_with_no_log_puts_its_report_in_its_bundle(
    window: Any, tmp_path: Path
) -> None:
    """The report was written to the rips root, which the bundle never walks.

    Through the finish handler, then the bundle builder with the files the
    window queued: the archive the person sends holds the report.
    """
    out = tmp_path / "music"
    _arm_fake_rip(window, out)
    window._rip_thread = None
    window._rip_cancelled = True

    window._on_rip_finished(False, "")
    assert report_writer.writer().flush(), "report write timed out"

    pending = window._pending_evidence_bundle
    assert pending is not None and pending.outcome == "cancelled"
    report = out / "platterpus-rip-failure.platterpus.json"
    assert pending.diagnostics_files == {
        "ripfailure/platterpus-rip-failure.platterpus.json": report
    }
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "log.txt").write_text("app log\n", encoding="utf-8")
    result = evidence_bundle.build_bundle(
        dest_dir=tmp_path / "send",
        stamp="20261221T000000Z",
        app_version="test",
        outcome=pending.outcome,
        facts=pending.facts,
        album_dir=pending.album_dir,
        log_dir=logs,
        files=pending.diagnostics_files,
        homes=[],
        hosts=[],
        drive_report="",
    )
    assert result.path is not None and not result.error, result.error
    with tarfile.open(result.path) as archive:
        names = archive.getnames()
    assert any(
        n.endswith("ripfailure/platterpus-rip-failure.platterpus.json") for n in names
    ), names
    window._evidence_bundle_timer.stop()


def test_start_forgets_the_last_rips_failure_report(
    window: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A later rip's bundle must not carry an earlier rip's report as its own."""

    class _QuietHandle:
        def log_lines(self) -> Iterator[str]:
            return iter(())

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def cancel(self, term_timeout: float = 5.0) -> int:
            return -15

    window._backend.rip = lambda **_kwargs: _QuietHandle()
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _override: True
    )
    window._rip_failure_report = tmp_path / "platterpus-rip-failure.platterpus.json"
    window._on_rip_requested(
        RipParameters(
            drive="/dev/sr0",
            release_id="",
            output_dir=tmp_path,
            track_template="t",
            disc_template="d",
            unknown=True,
        )
    )
    try:
        assert window._rip_failure_report is None
    finally:
        if window._rip_thread is not None and window._rip_thread.isRunning():
            window._rip_thread.quit()
            window._rip_thread.wait(2000)


def test_closing_with_a_bundle_waiting_says_in_the_log_it_was_not_built(
    window: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Close stopped the bundle's wait and built nothing, without a word."""
    _arm_fake_rip(window, tmp_path)
    window._rip_thread = None
    window._rip_cancelled = True
    window._on_rip_finished(False, "")
    assert report_writer.writer().flush(), "report write timed out"
    assert window._evidence_bundle_timer.isActive(), "fixture: a bundle is waiting"

    with caplog.at_level(logging.WARNING):
        window.close()

    assert not window._evidence_bundle_timer.isActive()
    assert window._pending_evidence_bundle is None
    assert "report bundle for the cancelled rip" in caplog.text
    assert "was not built" in caplog.text


def test_the_no_log_report_is_written_off_the_gui_thread(
    window: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The fix's new state: a cancel now reaches this write, megabytes of debug
    log and two ``fsync``s into a rips folder that may be a network share, and it
    ran in the finish slot. It runs on the report writer; and a write that comes
    back with nothing is said at WARNING, not left as a missing file."""
    from platterpus import rip_report

    threads: list[threading.Thread] = []

    def write_report(*_args: object, **_kwargs: object) -> Path | None:
        threads.append(threading.current_thread())
        return None  # as the real one does when the write fails

    monkeypatch.setattr(rip_report, "write_report", write_report)
    _arm_fake_rip(window, tmp_path / "music")
    window._last_outcome = rip_report.build_outcome(status="cancelled")
    with caplog.at_level(logging.WARNING):
        window._write_minimal_failure_report(window._active_rip_params)
        assert report_writer.writer().flush(), "report write timed out"

    assert len(threads) == 1, "the report write never ran"
    assert threads[0] is not threading.main_thread()
    assert "the report for this cancelled rip" in caplog.text
    assert "was not written" in caplog.text


def test_a_rips_folder_that_cannot_be_made_is_said_not_raised(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Runs on the writer thread, where a raise would only say 'write failed'."""
    from platterpus.rip_failure_evidence import write_failure_report

    blocker = tmp_path / "a file, not a folder"
    blocker.write_text("", encoding="utf-8")
    called: list[bool] = []
    with caplog.at_level(logging.WARNING):
        got = write_failure_report(
            lambda: called.append(True) or None,
            folder=blocker / "rips",
            status="failed",
        )
    assert got is None and not called
    assert "could not be made" in caplog.text


# --- The record itself: a long detail keeps its end --------------------------------


def test_a_long_detail_keeps_its_last_line_and_counts_the_gap() -> None:
    """A failing rip's FATAL line is the last thing it printed; head-only lost it."""
    output = "".join(f"progress line {n}\n" for n in range(5000))
    output += "cyanrip: FATAL: the drive stopped answering"
    diagnostics.error("ripper.nonzero_exit", "exited 1", detail=output)
    (item,) = _items("ripper.nonzero_exit")
    assert item.detail.endswith("cyanrip: FATAL: the drive stopped answering")
    assert item.detail.startswith("progress line 0")
    assert "character(s) omitted" in item.detail
    assert len(item.detail) < len(output)


def test_an_exceptions_traceback_survives_a_long_detail() -> None:
    """The traceback went after the detail, so a long detail cut it off.

    Its frames, the part that locates the bug, come before the exception's own
    line, and an exception that carries a tool's output in its message (as a
    `RipError` does) is longer than the tail the detail keeps: after a long
    detail, only the message's end survived. First, the frames are in the head.
    """
    try:
        raise RuntimeError("the tool said: " + "y" * 15_000)
    except RuntimeError as exc:
        diagnostics.exception(
            "internal.unexpected_exception", "boom", exc, detail="x" * 50_000
        )
    (item,) = _items("internal.unexpected_exception")
    assert "Traceback (most recent call last)" in item.detail
    assert "in test_an_exceptions_traceback_survives_a_long_detail" in item.detail
    assert "RuntimeError: the tool said: yyy" in item.detail
    assert item.detail.endswith("x"), "the caller's detail lost its end"


# --- The Guide says where the report is --------------------------------------------


def test_the_guide_says_where_a_no_log_rips_report_is() -> None:
    """It said the album folder, which a rip with no log does not have."""
    guide = " ".join(help_content.USER_GUIDE.split())
    start = guide.index("**If a rip failed**")
    bullet = guide[start : guide.index("## Reporting a problem", start)]
    assert "`platterpus-rip-failure.platterpus.json`" in bullet
    assert "**Output directory**" in bullet
    assert "cancelled" in bullet
    assert "report bundle carries it" in bullet
    assert "has no album folder" in bullet
