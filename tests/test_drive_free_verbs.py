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
    assert record.outcome is Outcome.FAIL and "was not cancelled" in record.detail


def test_after_a_cancel_it_waits_for_the_rip_to_end_then_asks(
    qapp: Any, reader_release_answers: Any
) -> None:
    """R354: the Full acceptance run of 2026-12-12 ended at Z4 because this step
    ran 0.25 s after `cancel-rip` and refused the still-ending rip. A cancelled rip
    is now waited for, inside the step's bound, and only then is the host asked."""
    reader_release_answers.answer = True
    window = _window(rip_worker=object())
    window._rip_cancelled = True
    record, runner = _run_one(window, "expect-drive-free 30")
    assert record is None, "a cancelled rip is waited for, not refused"
    for _ in range(20):
        runner._service_deadline()
        time.sleep(0.01)
    assert runner._deadline is not None, "it resolved while the rip was still ending"
    assert not reader_release_answers.asked, "the host was asked before the rip ended"
    window._rip_worker = None  # the cancelled rip has now ended
    record = _settle(runner)
    assert record.outcome is Outcome.PASS, record.detail
    assert reader_release_answers.asked


def test_a_nonsense_wait_is_an_error(qapp: Any) -> None:
    for line in (
        "expect-drive-free soon",
        "expect-drive-free 0",
        "expect-drive-free 9999",
    ):
        record, _runner = _run_one(_window(), line)
        assert record.outcome is Outcome.ERROR, line
