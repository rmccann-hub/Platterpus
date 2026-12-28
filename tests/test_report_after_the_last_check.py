"""The report of a finished rip is written when its last check lands (TASKS R512).

Each check after a rip writes the report again, and a write waits 750 ms so that
answers landing together share one. After the last answer that wait was for nothing,
and the move to the library and the file to send both wait for the report.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from conftest import stop_window_threads
from PySide6.QtWidgets import QApplication
from test_ui_main_window import _make_window

from platterpus import rip_report
from platterpus.config import Config
from platterpus.parsers.rip_log import RipLog
from platterpus.ui.main_window import MainWindow


@pytest.fixture
def window(qapp: QApplication, tmp_path: Path) -> Iterator[MainWindow]:
    """A window whose rip has ended, its first report written."""
    made = _make_window(qapp, config=Config(host_setup_prompted=True))
    log_file = tmp_path / "Album.log"
    log_file.write_text("log", encoding="utf-8")
    made._last_rip_log = RipLog(tracks=())
    made._last_rip_log_file = log_file
    made._capture_post_rip_record(made._last_rip_log, log_file)
    yield made
    stop_window_threads(made)
    made.deleteLater()


@pytest.fixture
def writes(monkeypatch: pytest.MonkeyPatch, window: MainWindow) -> Callable[[], int]:
    """How often the report has been written."""
    written: list[int] = []
    monkeypatch.setattr(window, "_build_rip_debug_log", lambda rip_window=None: None)
    monkeypatch.setattr(rip_report, "write_report", lambda *a, **k: written.append(1))

    def count() -> int:
        from platterpus import report_writer

        assert report_writer.writer().flush(10.0)
        return len(written)

    return count


def test_it_is_written_as_the_last_answer_lands_and_not_before(
    window: MainWindow, writes: Callable[[], int]
) -> None:
    window._post_rip_step_started("_checksums_thread")
    window._post_rip_step_started("_ctdb_thread")
    window._on_checksums_done(window._rip_generation, {"01 - A.flac": "deadbeef"})
    window._on_post_rip_step_landed("_checksums_thread")
    assert window._rip_report_timer.isActive() and writes() == 0, "one is to come"
    window._on_post_rip_step_landed("_ctdb_thread")
    assert not window._rip_report_timer.isActive() and writes() == 1
    assert window._post_rip_work_settled()


def test_a_repair_still_to_come_keeps_the_wait(
    window: MainWindow, writes: Callable[[], int]
) -> None:
    """It rewrites the tracks and has an answer of its own."""
    window._post_rip_step_started("_checksums_thread")
    window._ctdb_repair_busy = True
    window._on_checksums_done(window._rip_generation, {"01 - A.flac": "deadbeef"})
    window._on_post_rip_step_landed("_checksums_thread")
    assert window._rip_report_timer.isActive() and writes() == 0


def test_a_last_step_with_nothing_to_say_writes_nothing(
    window: MainWindow, writes: Callable[[], int]
) -> None:
    window._post_rip_step_started("_ctdb_thread")
    window._on_post_rip_step_landed("_ctdb_thread")
    assert writes() == 0
