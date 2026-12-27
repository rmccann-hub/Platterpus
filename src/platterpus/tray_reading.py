"""Ask a drive about its tray on a thread, one question per drive at a time.

**Why** (TASKS R428). The window asks the drive every 2.5 seconds whether a disc
is in (``drive_media.probe_disc_status``: an open and one ioctl), and it used to
ask on its own thread. That is normally over in milliseconds, and it has no upper
bound. Read in Linux's own source on 2026-12-27 (``drivers/scsi/sr.c``,
``sr_open`` and ``sr_block_ioctl``; ``drivers/scsi/scsi_error.c``,
``scsi_block_when_processing_errors``): both halves wait, with no time limit,
while Linux recovers a link that failed, and both take a lock that any other
program's drive command holds while it runs. So a drive on a failing cable could
freeze the window at the one moment the person needs it to say something.

**What this holds.** :class:`TrayReader` starts one daemon thread per question
and keeps who is waiting for the answer. A second question to the same drive
joins the first instead of opening the drive again, so a drive that never
answers costs one thread, not one every 2.5 seconds. Another drive gets a thread
of its own, so a stuck one cannot silence it.

**Threads.** :meth:`TrayReader.ask`, :meth:`TrayReader.land` and
:meth:`TrayReader.threads` belong to the window's thread. The thread this starts
calls ``deliver`` and nothing else; the window passes a queued signal's ``emit``.
:func:`wait_for` may be called from any thread. No Qt here, so it is tested
without a window.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Final

from platterpus.drive_media import UNAVAILABLE

log = logging.getLogger(__name__)

#: An answer that took longer than this is worth a line in the log: the window
#: would have been frozen for all of it before R428. How long a real drive can
#: take is not measured yet, and this line is what will measure it.
SLOW_ANSWER_S: Final[float] = 1.0

#: How long a thread about to free the drive waits for a question still out.
#: Normally there is none. A drive that has not answered in this long is stuck in
#: the kernel, and the freeing must not wait for it for ever.
WAIT_BEFORE_FREEING_S: Final[float] = 5.0


@dataclass(frozen=True)
class TrayReading:
    """One answer: what ``device`` said, and how long it took to say it."""

    device: str
    status: str
    seconds: float


@dataclass
class _Question:
    """A question that is out: its thread, and who wants the answer."""

    thread: threading.Thread
    waiting: list[Callable[[str], None]] = field(default_factory=list)


class TrayReader:
    """The questions that are out, by drive. One per window."""

    def __init__(self, deliver: Callable[[TrayReading], None]) -> None:
        # Called on the question's own thread. The window hands over a signal's
        # `emit`, which Qt queues to the window's thread, where `land` is called.
        self._deliver: Callable[[TrayReading], None] = deliver
        self._out: dict[str, _Question] = {}
        self._closed: bool = False

    def close(self) -> None:
        """The window is closing: ask nothing more, and drop what still lands.

        A question that is out cannot be called back (it waits inside Linux), and
        nothing waits for it: its thread is a daemon and holds no result anyone
        needs."""
        self._closed = True

    def is_out(self, device: str) -> bool:
        """Whether a question to ``device`` has not been answered yet."""
        return device in self._out

    def threads(self) -> tuple[threading.Thread, ...]:
        """The threads of every question that is out, as a value to hand over."""
        return tuple(question.thread for question in self._out.values())

    def ask(
        self,
        device: str,
        probe: Callable[[str], str],
        then: Callable[[str], None],
    ) -> bool:
        """Ask ``device`` for its tray state; ``then`` gets it when it lands.

        Returns False when a question to this drive was already out: ``then``
        gets that answer, and the drive is not opened a second time. After
        :meth:`close` nothing is asked and ``then`` is never called.
        """
        if self._closed:
            return False
        question = self._out.get(device)
        if question is not None:
            question.waiting.append(then)
            return False
        thread = threading.Thread(
            target=self._read,
            args=(device, probe),
            name="platterpus-tray-read",
            daemon=True,
        )
        self._out[device] = _Question(thread, [then])
        thread.start()
        return True

    def _read(self, device: str, probe: Callable[[str], str]) -> None:
        """The thread's whole work: ask, time it, deliver. No widget, no state."""
        started = time.monotonic()
        try:
            status = probe(device)
        except Exception:  # noqa: BLE001 — "could not tell", as the probe itself says
            log.exception("asking %s about its tray failed", device)
            status = UNAVAILABLE
        seconds = time.monotonic() - started
        if seconds >= SLOW_ANSWER_S:
            log.warning(
                "%s took %.1f s to say whether a disc is in (%s): the drive was "
                "busy, or Linux was recovering its connection",
                device,
                seconds,
                status,
            )
        try:
            self._deliver(TrayReading(device, status, seconds))
        except RuntimeError:  # the window was destroyed while the drive was asked
            log.debug("the window closed before %s answered", device)

    def land(self, reading: TrayReading) -> None:
        """The answer arrived (window's thread): give it to everyone waiting.

        One waiter's failure must not cost the next its answer.
        """
        question = self._out.pop(reading.device, None)
        if question is None or self._closed:
            return
        for then in question.waiting:
            try:
                then(reading.status)
            except Exception:  # noqa: BLE001 — a background poll must not crash the UI
                log.exception("acting on the tray state of %s failed", reading.device)


def wait_for(threads: Sequence[threading.Thread], timeout_s: float) -> int:
    """Wait until ``threads`` have ended, up to ``timeout_s`` in all.

    Returns how many had not. Blocking: never call it on the window's thread.
    """
    deadline = time.monotonic() + timeout_s
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    return sum(thread.is_alive() for thread in threads)


def once_closed(
    threads: Sequence[threading.Thread],
    work: Callable[[], object],
    timeout_s: float = WAIT_BEFORE_FREEING_S,
) -> Callable[[], None]:
    """``work``, run after ``threads`` have let go of the drive.

    For the three threads that free a drive. While a question is out this app
    holds the drive open, and freeing it signals whatever holds it. Those kills
    refuse this app's own process (``drive_control.kill_holders_by_name``), so
    waiting is not what keeps the app alive; it keeps the app from being counted
    as something that still holds the drive.
    """

    def run() -> None:
        left = wait_for(threads, timeout_s)
        if left:
            log.warning(
                "the drive has not answered a question about its tray for %.0f s; "
                "freeing it without waiting longer",
                timeout_s,
            )
        work()

    return run
