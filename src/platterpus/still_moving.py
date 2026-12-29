# SPDX-License-Identifier: GPL-3.0-only
"""Is a disc scan still moving, or has the drive stopped answering? (TASKS R532)

**Why.** A disc scan (``cyanrip -I``) had one limit on its whole length, 300 s, and
was killed at it whatever it was doing. A person with a slow USB drive reported it
(issue #738, 2026-12-29): six scans in 35 minutes, each killed at 300 s on track 10 to
14 of 19, each still reading. Trying again met the same limit, so that disc could not
be ripped at all, and the message blamed the container's start.

**What ends a scan now** (:data:`DISC_SCAN`), each for its own reason:

* **nothing printed at all** for ``first_line_s``: the container has not started, or
  the ripper has not. 120 s was too short for a cold container (2026-11-06).
* **one request to the drive unanswered** for ``one_request_s``: the drive is stuck.
  The fork says so itself, every 10 s, and gives the seconds (``Still waiting: the
  pregap search for track 3 has not returned after 10s``,
  ``cyanrip@178ed48:src/stall_watchdog.c``).
* **nothing more printed** for ``quiet_s``. Longer than the first two, because quiet
  is not stuck: before its header the ripper makes up to two searches a track and
  prints nothing while each takes under 10 s, which on a slow drive and a long disc
  is minutes.
* **the whole run** at ``whole_run_s``: a last bound, for a ripper that prints for ever.

**What it says meanwhile.** A scan that takes minutes under an unchanging "reading
disc…" looks frozen, so :attr:`StillMoving` hands a sentence to ``on_words`` after 20 s
and then once a minute, and when the drive has kept one request waiting.

Qt-free. ``hear`` is called on the threads that read the ripper's output and never
raises; ``check`` on the thread that waits for the ripper.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Final

from platterpus.deps.container_identity import DEFAULT_CONTAINER_NAME
from platterpus.inbound_text import screen_line

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Limits:
    """How long a run may go on, in seconds; the module docstring says why each."""

    first_line_s: float
    one_request_s: float
    quiet_s: float
    whole_run_s: float


#: A disc scan's limits.
DISC_SCAN: Final[Limits] = Limits(
    first_line_s=300.0, one_request_s=300.0, quiet_s=600.0, whole_run_s=3600.0
)
#: Drive setup's two steps that read a disc with cyanrip: the same, but each says up
#: front the most it may take, so the last bound is nearer.
SETUP_LOOK: Final[Limits] = replace(DISC_SCAN, whole_run_s=900.0)
OFFSET_SEARCH: Final[Limits] = replace(DISC_SCAN, whole_run_s=1200.0)

#: The start of each reason a run was stopped, also what :func:`advice` goes by.
SAID_NOTHING: Final[str] = "it had printed nothing at all"
ONE_REQUEST: Final[str] = "the drive had not answered one request"
WENT_QUIET: Final[str] = "it had printed nothing more"
STILL_WORKING: Final[str] = "it was still working"

#: When the first sentence for the person is due, and how often after a minute.
_FIRST_WORDS_S: Final[float] = 20.0
_WORDS_EVERY_S: Final[float] = 60.0
#: A drive that has kept one request waiting this long is worth saying so about.
_WAITING_WORDS_S: Final[float] = 30.0

#: The fork's two "has not returned" lines (``src/stall_watchdog.c``).
_WAITING: Final[re.Pattern[str]] = re.compile(
    r"^Still waiting: (?P<what>[^\n]{1,200}?) has not returned after "
    r"(?P<seconds>\d{1,7})s$"
)
_READING: Final[re.Pattern[str]] = re.compile(
    r"^Still (?P<what>reading track \d{1,3}) - the read for LSN -?\d{1,9} "
    r"has not returned after (?P<seconds>\d{1,7})s$"
)


def unanswered_request(line: str) -> tuple[str, float] | None:
    """``(what, seconds)`` when ``line`` says one request is unanswered. Never raises."""
    text = line.strip()
    found = _WAITING.match(text) or _READING.match(text)
    if found is None:
        return None
    return screen_line(found.group("what")).text, float(found.group("seconds"))


def advice(error_text: str) -> str:
    """What to tell a person whose scan was stopped for a reason of this module's, or
    "" for any other failure and for :data:`SAID_NOTHING`, which is the container's."""
    if "timed out" not in error_text:
        return ""
    if ONE_REQUEST in error_text:
        return (
            "The drive stopped answering while the disc was being read. Take the disc "
            "out, wipe it from the centre outwards, put it back and click “Rescan "
            "disc”. If it happens with other discs too, the fault is in the drive or "
            "its cable."
        )
    if WENT_QUIET in error_text or STILL_WORKING in error_text:
        return (
            "The disc was still not read after a long wait, so Platterpus stopped. "
            "Click “Rescan disc” to try again, or try another disc to see whether it "
            "is the disc or the drive."
        )
    return ""


def how_long(seconds: float) -> str:
    """``40`` as ``40 s``, ``120`` as ``2 min``."""
    return f"{seconds:.0f} s" if seconds < 60 else f"{seconds // 60:.0f} min"


class StillMoving:
    """One run's watch: fed each line it prints, asked whether to stop it."""

    def __init__(
        self,
        limits: Limits = DISC_SCAN,
        *,
        on_words: Callable[[str], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limits: Limits = limits
        self._on_words: Callable[[str], None] | None = on_words
        self._clock: Callable[[], float] = clock
        self._lock: threading.Lock = threading.Lock()
        self._began: float = clock()
        self._last_line: float = self._began
        self._heard: bool = False
        #: The request the drive has not answered, and since when; None when the
        #: newest line says something else.
        self._waiting: tuple[str, float] | None = None
        self._said: str = ""
        #: Why the run was stopped, once :meth:`check` has said so; else "".
        self.why: str = ""

    def hear(self, line: str) -> None:
        """One line of the run's output, as it comes. The container's name, printed as
        it is started, is not the ripper's word (TASKS R533)."""
        if line.strip() in ("", DEFAULT_CONTAINER_NAME):
            return
        now = self._clock()
        request = unanswered_request(line)
        with self._lock:
            self._heard = True
            self._last_line = now
            self._waiting = (request[0], now - request[1]) if request else None

    def check(self) -> bool:
        """True when the run should be stopped (:attr:`why` says why). Else says how
        long it has gone on, when that is due."""
        now = self._clock()
        with self._lock:
            heard, last_line, waiting = self._heard, self._last_line, self._waiting
        waited = now - waiting[1] if waiting else 0.0
        if not heard and now - self._began >= self.limits.first_line_s:
            self.why = SAID_NOTHING
        elif waiting and waited >= self.limits.one_request_s:
            self.why = f"{ONE_REQUEST} for {waited:.0f}s ({waiting[0]})"
        elif heard and now - last_line >= self.limits.quiet_s:
            self.why = f"{WENT_QUIET} for {now - last_line:.0f}s"
        if self.why:
            return True
        self._say(now - self._began, waited)
        return False

    def _say(self, gone: float, waited: float) -> None:
        """Hand the person's sentence on when it changes."""
        words = progress_words(gone, waited)
        if words and words != self._said and self._on_words is not None:
            self._said = words
            self._on_words(words)


def progress_words(gone: float, waited: float = 0.0) -> str:
    """What to show for a scan ``gone`` seconds old, or "" while there is no news.

    ``waited`` is how long the drive has kept one request waiting. The words change
    at most every 30 s, so a screen shows progress without flickering.
    """
    if gone < _FIRST_WORDS_S:
        return ""
    shown = _FIRST_WORDS_S if gone < _WORDS_EVERY_S else gone
    if waited >= _WAITING_WORDS_S:
        step = waited // _WAITING_WORDS_S * _WAITING_WORDS_S
        return (
            f"reading disc… {how_long(shown)} so far, and the drive has not answered "
            f"for {how_long(step)}. Force stop frees it."
        )
    return (
        f"reading disc… {how_long(shown)} so far. A slow drive can take several "
        "minutes."
    )
