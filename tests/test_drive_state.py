"""The kernel's messages about the drive, and the tray cycle (TASKS R254, R255).

The owner's answers of 2026-12-02: journalctl "Yes, read-only, optional
(Recommended)", and the fork's S17 steps "All three kinds (Recommended)".
"""

from __future__ import annotations

import json
import time
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st
from test_uiscript_rip_verbs import _run_one, _window

from platterpus import drive_tray, kernel_log
from platterpus.uiscript.report import Outcome


def _entry(message: str, micros: int = 1_764_547_200_000_000, **extra: Any) -> str:
    return json.dumps(
        {"MESSAGE": message, "__REALTIME_TIMESTAMP": str(micros), **extra}
    )


# --- The journal --------------------------------------------------------------


def test_only_the_drives_lines_are_kept_and_no_hostname() -> None:
    output = "\n".join(
        [
            _entry("ata2.00: limiting speed to UDMA/66:PIO4", _HOSTNAME="rig-box"),
            _entry("ata2: SATA link up 1.5 Gbps (SStatus 113 SControl 300)"),
            _entry("sr 1:0:0:0: [sr0] tag#0 rejecting I/O to offline device"),
            _entry("ata1.00: configured for UDMA/133"),  # another port
            _entry("usb 3-1: new high-speed USB device"),
            "not json at all",
        ]
    )
    lines = kernel_log.drive_lines(output, "ata2", "/dev/sr0")
    assert [line.message[:12] for line in lines] == [
        "ata2.00: lim",
        "ata2: SATA l",
        "sr 1:0:0:0: ",
    ]
    assert lines[0].at.startswith("2025-12-01T00:00:00")
    assert all("rig-box" not in line.message for line in lines)


def test_nothing_named_keeps_nothing() -> None:
    assert kernel_log.drive_lines(_entry("ata2: link up"), None, "") == []


def test_ata12_is_not_ata1() -> None:
    lines = kernel_log.drive_lines(_entry("ata12: link up"), "ata1", "")
    assert lines == []


@settings(max_examples=200, deadline=None)
@given(st.text(), st.one_of(st.none(), st.text(max_size=8)), st.text(max_size=12))
def test_reading_the_journal_never_raises(
    output: str, port: str | None, device: str
) -> None:
    kernel_log.drive_lines(output, port, device)


def test_the_detail_keeps_head_and_tail_and_counts_the_middle() -> None:
    lines = [kernel_log.KernelLine(f"t{n}", f"m{n}") for n in range(20)]
    text = kernel_log.describe(lines)
    assert "t0 m0" in text and "t19 m19" in text and "[8 line(s) not shown]" in text
    assert kernel_log.describe([]) == "none"


def test_the_command_is_this_boots_kernel_ring_as_json_since_the_start() -> None:
    assert kernel_log.journal_argv("/usr/bin/journalctl", 1_764_547_200.9) == [
        "/usr/bin/journalctl",
        "-k",
        "-o",
        "json",
        "--no-pager",
        "--since=@1764547200",
    ]


# --- The tray -------------------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_a_tray_cycle_opens_closes_and_waits_for_the_disc(monkeypatch: Any) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(
        drive_tray, "_eject", lambda args: (calls.append(args) or True, "")
    )
    clock = _Clock()
    answers = iter(["not_ready", "not_ready", "disc"])
    result = drive_tray.cycle(
        "/dev/sr0", status=lambda _d: next(answers), sleep=clock.sleep, clock=clock.time
    )
    assert calls == [["/dev/sr0"], ["-t", "/dev/sr0"]]
    assert result.opened and result.closed and result.problem == ""
    assert result.ready_after_s == 2.0


def test_a_tray_that_will_not_open_says_why_and_never_closes(monkeypatch: Any) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(
        drive_tray,
        "_eject",
        lambda args: (calls.append(args) or False, "eject: no permission"),
    )
    result = drive_tray.cycle(
        "/dev/sr0", status=lambda _d: "disc", sleep=lambda _s: None
    )
    assert not result.opened and "no permission" in result.problem
    assert calls == [["/dev/sr0"]]


def test_a_disc_that_never_comes_back_is_said(monkeypatch: Any) -> None:
    monkeypatch.setattr(drive_tray, "_eject", lambda _args: (True, ""))
    clock = _Clock()
    result = drive_tray.cycle(
        "/dev/sr0", status=lambda _d: "empty", sleep=clock.sleep, clock=clock.time
    )
    assert (
        result.closed
        and result.ready_after_s is None
        and "no disc reported" in result.problem
    )


# --- The verbs ------------------------------------------------------------------


def _settle(runner: Any, timeout: float = 5.0) -> Any:
    end = time.monotonic() + timeout
    while runner._deadline is not None and time.monotonic() < end:
        runner._service_deadline()
        time.sleep(0.01)
    assert runner._deadline is None, "the step never resolved"
    return runner._report.steps[-1]


def test_record_kernel_log_reports_the_lines_and_saves_them(
    qapp: Any, monkeypatch: Any, tmp_path: Any
) -> None:
    read = kernel_log.JournalRead(
        (
            kernel_log.KernelLine(
                "2026-12-01T05:20:00+00:00", "ata2: hard resetting link"
            ),
        ),
        "",
        ("journalctl", "-k"),
        0,
    )
    monkeypatch.setattr(kernel_log, "read_journal", lambda *_a: read)
    record, runner = _run_one(_window(), "record-kernel-log fullrun")
    assert record is None, "it must wait on its thread"
    monkeypatch.setattr(runner, "_ensure_artifact_dir", lambda: tmp_path)
    record = _settle(runner)
    assert record.outcome is Outcome.INFO and "hard resetting link" in record.detail


def test_an_unreadable_journal_is_not_a_pass(qapp: Any, monkeypatch: Any) -> None:
    read = kernel_log.JournalRead(
        (), "journalctl exited 1: insufficient permissions", ("journalctl",), 1
    )
    monkeypatch.setattr(kernel_log, "read_journal", lambda *_a: read)
    _record, runner = _run_one(_window(), "record-kernel-log x")
    record = _settle(runner)
    assert (
        record.outcome is Outcome.INFO
        and "not read" in record.detail
        and "not a pass" in record.detail
    )


def test_cycle_tray_fails_when_the_tray_will_not_move(
    qapp: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(
        drive_tray,
        "cycle",
        lambda _d: drive_tray.TrayCycle(False, False, None, "eject: refused"),
    )
    _record, runner = _run_one(_window(), "cycle-tray 2")
    record = _settle(runner)
    assert record.outcome is Outcome.FAIL and "refused" in record.detail


def test_cycle_tray_records_each_cycle(qapp: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(
        drive_tray, "cycle", lambda _d: drive_tray.TrayCycle(True, True, 4.0, "")
    )
    _record, runner = _run_one(_window(), "cycle-tray 3")
    record = _settle(runner)
    assert (
        record.outcome is Outcome.INFO
        and record.detail.count("disc back after 4.0s") == 3
    )


def test_cycle_tray_refuses_while_a_rip_reads_and_nonsense_counts(qapp: Any) -> None:
    record, _ = _run_one(_window(rip_worker=object()), "cycle-tray")
    assert record.outcome is Outcome.FAIL
    for line in ("cycle-tray 0", "cycle-tray 9", "cycle-tray lots"):
        record, _ = _run_one(_window(), line)
        assert record.outcome is Outcome.ERROR, line
