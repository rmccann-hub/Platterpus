"""The time-left line at each progress bar (TASKS R263, the owner's design).

The album pass's figure is INSIDE the rip's one bar, in the one form, and no
longer on the status line under it; before the rip it is the up-front estimate
as a range; during the first seconds it is that range less the time gone, or
"not known yet" with no forecast. Every line is `time_left.line`'s.
"""

from __future__ import annotations

import itertools
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtWidgets import QApplication
from test_rip_worker import (
    _FakeBackend,
    _FakeHandle,
    _params_with_lengths,
    _Signals,
)

from platterpus import rip_estimate, time_left
from platterpus.read_rate import ReadRate
from platterpus.time_left import TimeLeft
from platterpus.ui import rip_progress as rip_progress_module
from platterpus.ui.rip_progress import RipProgress
from platterpus.workers.rip_worker import RipWorker

_EVENING = datetime(2026, 12, 4, 21, 15, 0, tzinfo=UTC)


class _Clock:
    """A monotonic clock a test moves."""

    def __init__(self) -> None:
        self.now: float = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def pane(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(rip_progress_module, "system_clock_is_24h", lambda: False)
    widget = RipProgress()
    widget._now = lambda: _EVENING
    clock = _Clock()
    widget._monotonic = clock
    widget.clock = clock  # type: ignore[attr-defined]  # the test's handle on it
    widget.clear()
    return widget


def test_the_album_passs_time_left_is_inside_the_bar_in_the_one_form(
    pane: Any, tmp_path: Path
) -> None:
    pane.begin_rip(tmp_path, tmp_path / "log.txt", tracks=range(1, 15))
    pane.set_progress(31.0, 62.0)
    pane.set_current_track(5)
    pane.set_time_left(TimeLeft.point(25 * 60))
    assert pane.bar_text() == (
        "Track 5 of 14 — 31% of the rip · About 25 min left (finishes about 9:40 PM)"
    )


def test_the_bar_changes_its_figure_about_every_ten_seconds(
    pane: Any, tmp_path: Path
) -> None:
    pane.begin_rip(tmp_path, tmp_path / "log.txt", tracks=range(1, 15))
    pane.set_time_left(TimeLeft.point(25 * 60))
    pane.clock.now += 3
    pane.set_time_left(TimeLeft.point(20 * 60))
    assert "About 25 min" in pane.bar_text(), "a figure changed inside ten seconds"
    pane.clock.now += 8
    pane.set_time_left(TimeLeft.point(20 * 60))
    assert "About 20 min" in pane.bar_text()
    # A change of kind shows at once.
    pane.clock.now += 1
    pane.set_time_left(TimeLeft.unknown("the drive is stuck on a hard-to-read spot"))
    assert pane.bar_text().endswith(
        "Time left: not known yet (the drive is stuck on a hard-to-read spot)"
    )


def test_the_line_goes_when_the_rip_ends(pane: Any, tmp_path: Path) -> None:
    pane.begin_rip(tmp_path, tmp_path / "log.txt", tracks=range(1, 15))
    pane.set_time_left(TimeLeft.between(3600, 5400))
    assert "About 1 h–1 h 30 min left" in pane.bar_text(), pane.bar_text()
    pane.set_time_left(None)
    assert pane.bar_text() == "0% of the rip"
    pane.set_time_left(TimeLeft.point(60))
    pane.clear()
    assert pane.bar_text() == "0% of the rip"


def _worker(tmp_path: Path, rate: ReadRate | None, lines: list[str]) -> RipWorker:
    params = replace(_params_with_lengths(tmp_path, [200_000, 400_000]), read_rate=rate)
    return RipWorker(_FakeBackend(handle=_FakeHandle(lines=lines, exit_code=0)), params)


def test_before_the_rip_the_worker_sends_the_estimate_as_a_range(
    qapp: QApplication, tmp_path: Path
) -> None:
    worker = _worker(tmp_path, ReadRate(1200.0, 600.0, 3), [])
    sent: list[object] = []
    worker.time_left.connect(sent.append)
    worker.start_rip()
    assert sent, "no time left was sent before the rip"
    first = sent[0]
    assert isinstance(first, TimeLeft) and first.kind == "range", first
    # 600 s of audio at 2.0x plus the overhead is 310 s, shown as the range one
    # rip at the drive's own speed falls in.
    low, high = rip_estimate.OWN_SPREAD
    assert first.low_s == pytest.approx(310 * low)
    assert first.high_s == pytest.approx(310 * high)


def test_with_no_measured_speed_the_bar_says_not_known_yet_and_why(
    qapp: QApplication, tmp_path: Path
) -> None:
    worker = _worker(tmp_path, None, [])
    sent: list[object] = []
    worker.time_left.connect(sent.append)
    worker.start_rip()
    first = sent[0]
    assert isinstance(first, TimeLeft) and first.kind == "unknown"
    assert "has not finished a rip here" in first.reason


def test_the_running_figure_goes_to_the_bar_and_not_the_status_line(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real progress lines, a clock that moves ten seconds a call: once the
    8-second warm-up and the disc-scan band are past, the worker sends a figure,
    and the status line it emits carries no time at all."""
    ticks = itertools.count()
    monkeypatch.setattr(
        "platterpus.workers.rip_worker.time.monotonic",
        lambda: 10_000.0 + 10 * next(ticks),
    )
    lines = ["Disc tracks:    2"] + [
        f"Ripping track 1, progress - {pct:.2f}%" for pct in range(5, 100, 5)
    ]
    worker = _worker(tmp_path, ReadRate(1200.0, 600.0, 3), lines)
    sigs = _Signals()
    sigs.attach(worker)
    sent: list[object] = []
    worker.time_left.connect(sent.append)
    worker.start_rip()
    points = [
        left for left in sent if isinstance(left, TimeLeft) and left.kind == "point"
    ]
    assert points, f"no running figure was sent: {sent}"
    ripping = [s for s in sigs.statuses if s.startswith("Ripping track 1")]
    assert len(ripping) >= 10, "floor: the progress lines were not read"
    assert not any("left" in s for s in ripping), ripping


def test_during_the_warm_up_without_a_forecast_the_bar_says_not_known_yet(
    qapp: QApplication, tmp_path: Path
) -> None:
    worker = _worker(tmp_path, None, [])
    worker._started_monotonic = time.monotonic() - 2.0
    worker._eta_pass_started = worker._started_monotonic
    worker._album_eta_text(30.0)
    assert worker._left.kind == "unknown"
    assert worker._left.reason == "measuring how fast the drive reads"


def test_the_bar_line_is_the_one_function_s() -> None:
    """Held so a caller cannot word its own: the panel calls `time_left.line`."""
    assert vars(rip_progress_module)["line"] is time_left.line


def test_the_securing_passs_figure_covers_the_whole_pass_as_a_range() -> None:
    """Track 5 of the pass (5, 9) on its first read of a `-Z 2` re-read, 60 s of
    a 120 s read left; track 9 is 100 s long; the ceiling is 5 reads. Low: this
    read, two more of track 5 (3 reads), three of track 9 at the same multiple.
    High: every read to the ceiling."""
    from platterpus.rip_estimate import securing_left

    left = securing_left(
        left_in_read_s=60.0,
        read_s=120.0,
        current_length_s=240.0,
        reads_started=1,
        reads_needed=3,
        reads_ceiling=5,
        later_lengths_s=[100.0],
    )
    assert left.low_s == pytest.approx(60 + 2 * 120 + 3 * 100 * 0.5)
    assert left.high_s == pytest.approx(60 + 4 * 120 + 5 * 100 * 0.5)
    unknown = securing_left(
        left_in_read_s=60.0,
        read_s=120.0,
        current_length_s=240.0,
        reads_started=1,
        reads_needed=3,
        reads_ceiling=5,
        later_lengths_s=[None],
    )
    assert unknown.kind == "unknown" and "length is not known" in unknown.reason


def test_the_securing_pass_reads_its_pass_from_the_worker(
    qapp: QApplication, tmp_path: Path
) -> None:
    worker = _worker(tmp_path, None, [])
    worker._pass_tracks = (1, 2)
    worker._current_track = 1
    worker._pass_matches = 2
    left = worker._securing_whole_pass_left(100.0, 50.0)
    # One read of track 1 is 200 s for its 200 s: multiple 1.0; track 2 is 400 s.
    assert left.low_s == pytest.approx(100 + 2 * 200 + 3 * 400)
    assert left.high_s == pytest.approx(100 + 4 * 200 + 5 * 400)


# --- the post-rip jobs -------------------------------------------------------


def test_a_counted_job_is_not_known_until_it_starts_then_projects_its_pace() -> None:
    from platterpus.work_progress import WorkCounter

    clock = _Clock()
    counter = WorkCounter("FLAC check", "file", clock=clock)
    assert counter.time_left().reason == "not started yet"
    check = counter.counting(lambda path: path)
    counter.set_total(4)
    clock.now += 0
    check("a")  # the clock starts at the first call
    clock.now += 30
    left = counter.time_left()
    assert left.kind == "point" and left.low_s == pytest.approx(90)
    nothing = WorkCounter("Disc image", no_basis="it is written in one step")
    assert nothing.time_left().reason == "it is written in one step"


def test_the_flac_check_counts_each_file_it_checks_into_its_line(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window's FLAC check registers its line at once ("not known yet"), and
    the files `flac --test` finishes are what the line's figure counts."""
    from test_ui_main_window import _make_window

    from platterpus.adapters.tool_run import ToolRun
    from platterpus.ui import main_window_rip

    window = _make_window(qapp)
    launched: dict[str, Any] = {}
    monkeypatch.setattr(
        window, "_launch_post_rip_daemon", lambda **kw: launched.update(kw)
    )
    window._start_flac_verify(tmp_path, None)
    assert window._rip_progress.work_text().startswith(
        "FLAC check · Time left: not known yet (not started yet)"
    ), window._rip_progress.work_text()
    calls: list[list[str]] = []

    def fake_runner(argv: list[str]) -> ToolRun:
        calls.append(argv)
        return ToolRun(exit_code=0, argv=tuple(argv), started=True)

    monkeypatch.setattr(main_window_rip, "FLAC_RUNNER", fake_runner)

    def fake_dir(rip_dir: Path, **kw: Any) -> object:
        return kw["verifier"]([tmp_path / "1.flac", tmp_path / "2.flac"])

    monkeypatch.setattr(main_window_rip, "verify_flac_dir", fake_dir)
    launched["compute"](lambda: True)
    assert len(calls) == 2, "the check did not run through the counted runner"
    counter = window._work_counters["flac"]
    assert counter.time_left().kind == "point", counter.time_left()
    window._work_end("flac")
    assert window._rip_progress.work_text() == ""
    stop_window_threads(window)


def test_a_job_with_no_basis_says_so_on_its_line(qapp: QApplication) -> None:
    from platterpus.ui.main_window_work_time import WorkTimeMixin
    from platterpus.work_progress import WorkCounter

    class _Host(WorkTimeMixin):
        pass

    host = _Host()
    host._rip_progress = RipProgress()
    host._init_work_time(host._rip_progress)
    host._work_begin(
        "repair", WorkCounter("CTDB repair", no_basis="the repair reports no progress")
    )
    assert host._rip_progress.work_text() == (
        "CTDB repair · Time left: not known yet (the repair reports no progress)"
    )
    host._work_end_all()
    assert host._rip_progress.work_text() == ""


def test_each_drive_setup_step_says_its_honest_range_in_the_one_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The offset search said "this can take a minute" with a 600 s limit, and
    the cache and declarations probes gave no figure. Each now gives the range
    from what the rig measured to its own time limit."""
    from platterpus.adapters import cache_probe, speed_check_probe
    from platterpus.still_moving import OFFSET_SEARCH, SETUP_LOOK
    from platterpus.workers import drive_setup_worker as dsw

    ranges = dsw.STEP_RANGES_S
    assert ranges["offset"][1] == OFFSET_SEARCH.whole_run_s
    assert ranges["declarations"][1] == SETUP_LOOK.whole_run_s
    assert ranges["cache"][1] == cache_probe._PROBE_TIMEOUT_S
    assert ranges["speed"][1] == speed_check_probe.CHECK_TIMEOUT_S
    monkeypatch.setattr("platterpus.time_left.system_clock_is_24h", lambda: False)
    text = dsw.step_status("Detecting read offset", "offset")
    assert text.startswith("Detecting read offset · About 30 s–20 min left"), text
    assert "(finishes about " in text
