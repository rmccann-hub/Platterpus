"""``tray_reading``: a question to the drive, asked on a thread (TASKS R428).

No Qt here: the reader is driven with a list as its mailbox, and ``land`` is
called where the window's queued signal would call it.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator

import pytest

from platterpus import tray_reading
from platterpus.drive_media import DISC, EMPTY, UNAVAILABLE
from platterpus.tray_reading import TrayReader, TrayReading, once_closed, wait_for


class _Drive:
    """A drive that answers only when told to: an open waiting inside Linux."""

    def __init__(self, status: str = DISC) -> None:
        self.status = status
        self.asked: list[str] = []
        self.asked_on: list[threading.Thread] = []
        self.answer = threading.Event()

    def probe(self, device: str) -> str:
        self.asked.append(device)
        self.asked_on.append(threading.current_thread())
        assert self.answer.wait(10.0), "the test never let the drive answer"
        return self.status


@pytest.fixture()
def drive() -> Iterator[_Drive]:
    stuck = _Drive()
    yield stuck
    stuck.answer.set()


def _finish(reader: TrayReader) -> None:
    assert wait_for(reader.threads(), 5.0) == 0


def test_asking_returns_at_once_and_the_drive_is_asked_on_another_thread(
    drive: _Drive,
) -> None:
    mailbox: list[TrayReading] = []
    reader = TrayReader(mailbox.append)
    heard: list[str] = []
    assert reader.ask("/dev/sr0", drive.probe, heard.append) is True
    # The drive has not answered, and this line is reached: nothing here waited.
    assert reader.is_out("/dev/sr0")
    assert mailbox == [] and heard == []
    drive.answer.set()
    _finish(reader)
    assert heard == [], "the answer was acted on off the window's thread"
    reader.land(mailbox[0])
    assert heard == [DISC]
    assert not reader.is_out("/dev/sr0")
    assert drive.asked_on[0] is not threading.current_thread()


def test_a_second_question_to_the_same_drive_does_not_open_it_again(
    drive: _Drive,
) -> None:
    mailbox: list[TrayReading] = []
    reader = TrayReader(mailbox.append)
    first: list[str] = []
    second: list[str] = []
    reader.ask("/dev/sr0", drive.probe, first.append)
    assert reader.ask("/dev/sr0", drive.probe, second.append) is False
    drive.answer.set()
    _finish(reader)
    reader.land(mailbox[0])
    assert drive.asked == ["/dev/sr0"]
    assert (first, second) == ([DISC], [DISC])


def test_a_drive_that_never_answers_does_not_silence_another(drive: _Drive) -> None:
    mailbox: list[TrayReading] = []
    reader = TrayReader(mailbox.append)
    reader.ask("/dev/sr0", drive.probe, lambda _status: None)
    other: list[str] = []
    assert reader.ask("/dev/sr1", lambda _device: EMPTY, other.append) is True
    assert wait_for(reader.threads()[1:], 5.0) == 0
    reader.land(mailbox[0])
    assert other == [EMPTY]
    assert reader.is_out("/dev/sr0") and not reader.is_out("/dev/sr1")


def test_one_waiter_that_fails_does_not_cost_the_next_its_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    mailbox: list[TrayReading] = []
    reader = TrayReader(mailbox.append)
    gate = threading.Event()

    def probe(_device: str) -> str:
        gate.wait(5.0)
        return DISC

    def broken(_status: str) -> None:
        raise RuntimeError("a widget went away")

    heard: list[str] = []
    reader.ask("/dev/sr0", probe, broken)
    reader.ask("/dev/sr0", probe, heard.append)
    gate.set()
    _finish(reader)
    reader.land(mailbox[0])
    assert heard == [DISC]
    assert "acting on the tray state of /dev/sr0 failed" in caplog.text


def test_a_probe_that_raises_is_an_answer_we_could_not_get() -> None:
    mailbox: list[TrayReading] = []
    reader = TrayReader(mailbox.append)

    def broken(_device: str) -> str:
        raise ValueError("no such thing")

    heard: list[str] = []
    reader.ask("/dev/sr0", broken, heard.append)
    _finish(reader)
    reader.land(mailbox[0])
    assert heard == [UNAVAILABLE]


def test_a_slow_answer_is_written_down_with_how_long_it_took(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """How long a real drive can take is not measured yet; this line is what will
    say so. A normal answer writes nothing: one arrives every 2.5 seconds."""
    mailbox: list[TrayReading] = []
    reader = TrayReader(mailbox.append)
    with caplog.at_level(logging.DEBUG, logger="platterpus.tray_reading"):
        reader.ask("/dev/sr0", lambda _device: DISC, lambda _status: None)
        _finish(reader)
        assert caplog.records == []
        reader.land(mailbox[0])
        monkeypatch.setattr(tray_reading, "SLOW_ANSWER_S", 0.0)
        reader.ask("/dev/sr0", lambda _device: DISC, lambda _status: None)
        _finish(reader)
    assert "took 0.0 s to say whether a disc is in (disc)" in caplog.text


def test_a_window_that_has_gone_costs_the_thread_nothing() -> None:
    """Qt raises RuntimeError from a signal whose window was destroyed."""

    def gone(_reading: TrayReading) -> None:
        raise RuntimeError("Internal C++ object already deleted.")

    failures: list[object] = []
    before = threading.excepthook
    threading.excepthook = lambda args: failures.append(args.exc_value)
    try:
        reader = TrayReader(gone)
        reader.ask("/dev/sr0", lambda _device: DISC, lambda _status: None)
        _finish(reader)
    finally:
        threading.excepthook = before
    assert failures == []


def test_after_the_window_closed_nothing_is_asked_and_nothing_lands(
    drive: _Drive,
) -> None:
    mailbox: list[TrayReading] = []
    reader = TrayReader(mailbox.append)
    heard: list[str] = []
    reader.ask("/dev/sr0", drive.probe, heard.append)
    reader.close()
    drive.answer.set()
    _finish(reader)
    reader.land(mailbox[0])
    assert reader.ask("/dev/sr1", drive.probe, heard.append) is False
    assert heard == []
    assert drive.asked == ["/dev/sr0"]


def test_an_answer_nobody_is_waiting_for_is_dropped() -> None:
    TrayReader(lambda _reading: None).land(TrayReading("/dev/sr0", DISC, 0.0))


# --- freeing a drive waits for our own question first ----------------------


def test_freeing_the_drive_waits_until_our_own_question_has_let_go(
    drive: _Drive,
) -> None:
    """While a question is out this app holds the drive open, and freeing it
    signals what holds it."""
    reader = TrayReader(lambda _reading: None)
    reader.ask("/dev/sr0", drive.probe, lambda _status: None)
    freed = threading.Event()
    freeing = threading.Thread(target=once_closed(reader.threads(), freed.set, 5.0))
    freeing.start()
    assert not freed.wait(0.2), "the drive was freed while we held it open"
    drive.answer.set()
    assert freed.wait(5.0), "the drive was never freed"
    freeing.join(5.0)


def test_freeing_the_drive_does_not_wait_for_ever(
    drive: _Drive, caplog: pytest.LogCaptureFixture
) -> None:
    """A drive stuck in the kernel is the very drive that needs freeing."""
    reader = TrayReader(lambda _reading: None)
    reader.ask("/dev/sr0", drive.probe, lambda _status: None)
    freed: list[bool] = []
    once_closed(reader.threads(), lambda: freed.append(True), 0.05)()
    assert freed == [True]
    assert "freeing it without waiting longer" in caplog.text


def test_with_no_question_out_the_drive_is_freed_at_once() -> None:
    freed: list[bool] = []
    once_closed((), lambda: freed.append(True))()
    assert freed == [True]
