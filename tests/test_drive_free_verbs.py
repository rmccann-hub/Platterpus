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
    # S18 (the fork's round 45 lap 11): ONE ask while the worker ends, the watch
    # that times the reader's release; the graded ask waits for the worker.
    assert len(reader_release_answers.asked) == 1, reader_release_answers.asked
    window._rip_worker = None  # the cancelled rip has now ended
    record = _settle(runner)
    assert record.outcome is Outcome.PASS, record.detail
    assert len(reader_release_answers.asked) == 2


def test_it_says_the_workers_end_and_the_readers_release_apart(
    qapp: Any, reader_release_answers: Any
) -> None:
    """The fork's round 45 lap 11 S18: on the 2026-12-13 rerun the detail said
    "the cancelled rip ended 128s after this step began", but that was the rip
    WORKER, whose end includes its own wait for the ripper's log to settle; the
    reader had let go seconds after the cancel. Both times are now said, apart."""
    from platterpus.uiscript import drive_free_verbs as dfv

    reader_release_answers.answer = True
    window = _window(rip_worker=object())
    window._rip_cancelled = True
    record, runner = _run_one(window, "expect-drive-free 30")
    assert record is None
    time.sleep(0.05)  # the watch answers at once: the drive is free already
    for _ in range(5):
        runner._service_deadline()
    window._rip_worker = None
    record = _settle(runner)
    assert record.outcome is Outcome.PASS, record.detail
    assert "the cancelled rip's worker ended" in record.detail
    assert "so this is not when the reader let go" in record.detail
    assert "fuser first found" in record.detail and "free 0s after" in record.detail
    assert "the cancelled rip ended" not in record.detail, "the old, wrong claim"
    # Each answer of the watch, said as what it is (pure).
    assert dfv.worker_and_reader_words("/dev/sr0", 128.0, False, []) == ""
    held = dfv.worker_and_reader_words("/dev/sr0", 128.0, True, [(False, 30.0)])
    assert "held throughout its watch (30s)" in held and "ended 128s" in held
    pending = dfv.worker_and_reader_words("/dev/sr0", 5.0, True, [])
    assert "had not found it free by then" in pending
    unknown = dfv.worker_and_reader_words("/dev/sr0", 5.0, True, [(None, 2.0)])
    assert "could not say" in unknown


def test_a_nonsense_wait_is_an_error(qapp: Any) -> None:
    for line in (
        "expect-drive-free soon",
        "expect-drive-free 0",
        "expect-drive-free 9999",
    ):
        record, _runner = _run_one(_window(), line)
        assert record.outcome is Outcome.ERROR, line
