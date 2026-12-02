"""``expect-drive-free``: section J asks the host whether the drive is free (R165, R251).

The ask itself is `reader_release.await_reader_released`, stood in for by the
autouse ``reader_release_answers`` fixture (`tests/conftest.py`), so each of the
three answers is set here and the verb's grading of it is what is tested. The
step waits through the runner's deadline, so the GUI thread never blocks.
"""

from __future__ import annotations

import time
from typing import Any

from test_uiscript_rip_verbs import _run_one, _window

from platterpus.uiscript.report import Outcome


def _settle(runner: Any, timeout: float = 5.0) -> Any:
    """Tick the armed deadline until the thread's answer is recorded."""
    end = time.monotonic() + timeout
    while runner._deadline is not None and time.monotonic() < end:
        runner._service_deadline()
        time.sleep(0.01)
    assert runner._deadline is None, "the step never resolved"
    return runner._report.steps[-1]


def test_a_free_drive_passes(qapp: Any, reader_release_answers: Any) -> None:
    reader_release_answers.answer = True
    record, runner = _run_one(_window(), "expect-drive-free 2")
    assert record is None, "the step must wait on its thread, not answer inline"
    record = _settle(runner)
    assert record.outcome is Outcome.PASS, record.detail
    assert reader_release_answers.asked, "the host was never asked"


def test_a_drive_still_held_fails(qapp: Any, reader_release_answers: Any) -> None:
    reader_release_answers.answer = False
    _record, runner = _run_one(_window(), "expect-drive-free 2")
    record = _settle(runner)
    assert record.outcome is Outcome.FAIL and "still holds" in record.detail


def test_not_knowing_is_info_never_a_pass(
    qapp: Any, reader_release_answers: Any
) -> None:
    reader_release_answers.answer = None
    _record, runner = _run_one(_window(), "expect-drive-free 2")
    record = _settle(runner)
    assert record.outcome is Outcome.INFO and "not a pass" in record.detail


def test_it_refuses_to_ask_while_a_rip_is_reading(qapp: Any) -> None:
    record, _runner = _run_one(_window(rip_worker=object()), "expect-drive-free")
    assert record.outcome is Outcome.FAIL and "reading the disc now" in record.detail


def test_a_nonsense_wait_is_an_error(qapp: Any) -> None:
    for line in (
        "expect-drive-free soon",
        "expect-drive-free 0",
        "expect-drive-free 9999",
    ):
        record, _runner = _run_one(_window(), line)
        assert record.outcome is Outcome.ERROR, line
