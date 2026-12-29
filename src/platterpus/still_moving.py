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
  CD-TEXT read has not returned after 10s``, ``cyanrip@178ed48:src/stall_watchdog.c``).
* **one search unfinished** for ``one_search_s``. The ripper names a whole search in
  the same words as one request (``the pregap search for track 3``,
  ``cyanrip@178ed48:src/cyanrip_main.c:1308``), and a search is hundreds of requests,
  each of them answered: a slow drive, or a scratch, is not a stuck one.
* **nothing more printed** for ``quiet_s``. Longer still, because quiet is not stuck:
  before its header the ripper makes up to two searches a track and prints nothing
  while each takes under 10 s. For the 99 tracks a disc can have, that is 1,980 s.
* **the whole run** at ``whole_run_s``: a last bound, for a ripper that prints for ever.

**The clock starts when the ripper does**, not when this is made: the session's first
command waits for the container (``container_gate.py``), up to 75 s on its own.

**What it says meanwhile.** A scan that takes minutes under an unchanging "reading
disc…" looks frozen, so :attr:`StillMoving` hands a sentence to ``on_words`` from 20 s
on: every 10 s in the first minute, then once a minute, and when one request or one
search has taken long.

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
    one_search_s: float
    quiet_s: float
    whole_run_s: float


#: A disc scan's limits.
DISC_SCAN: Final[Limits] = Limits(
    first_line_s=300.0,
    one_request_s=300.0,
    one_search_s=900.0,
    quiet_s=2100.0,
    whole_run_s=3600.0,
)
#: Drive setup's two steps that read a disc with cyanrip: the same, but each says up
#: front the most it may take, so the last bound is nearer and comes first.
SETUP_LOOK: Final[Limits] = replace(DISC_SCAN, whole_run_s=900.0)
OFFSET_SEARCH: Final[Limits] = replace(DISC_SCAN, whole_run_s=1200.0)

#: The start of each reason a run was stopped, also what :func:`advice` goes by.
SAID_NOTHING: Final[str] = "it had printed nothing at all"
ONE_REQUEST: Final[str] = "the drive had not answered one request"
ONE_SEARCH: Final[str] = "one search of the disc had not ended"
WENT_QUIET: Final[str] = "it had printed nothing more"
STILL_WORKING: Final[str] = "it was still working"

#: What the disc panel says while a disc is read; every sentence below starts with it.
READING_DISC: Final[str] = "reading disc…"

#: When the first sentence for the person is due.
_FIRST_WORDS_S: Final[float] = 20.0
#: One request or one search that has taken this long is worth saying so about.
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

#: The waits the fork names that are many requests in a row, each answered: all its
#: searches, and two reads of a whole stretch (``src/cyanrip_main.c``, `178ed48`: 1308,
#: 1445, 2127, 2223 and 2898).
_MANY_REQUESTS: Final[re.Pattern[str]] = re.compile(
    r"\b(?:search|sub-code read|sample peak read)\b"
)


def unanswered_request(line: str) -> tuple[str, float] | None:
    """``(what, seconds)`` when ``line`` says one request is unanswered. Never raises."""
    text = line.strip()
    found = _WAITING.match(text) or _READING.match(text)
    if found is None:
        return None
    return screen_line(found.group("what")).text, float(found.group("seconds"))


def is_a_search(what: str) -> bool:
    """Whether ``what``, as :func:`unanswered_request` names it, is many requests."""
    return _MANY_REQUESTS.search(what) is not None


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
    if ONE_SEARCH in error_text:
        return (
            "The drive was still searching one place on the disc after a long wait, so "
            "Platterpus stopped. Take the disc out, wipe it from the centre outwards, "
            "put it back and click “Rescan disc”. If other discs are read, the fault "
            "is in this one."
        )
    if WENT_QUIET in error_text or STILL_WORKING in error_text:
        return (
            "The disc was still not read after a long wait, so Platterpus stopped. "
            "Click “Rescan disc” to try again, or try another disc, best one with "
            "fewer tracks, to see whether it is the disc or the drive."
        )
    return ""


def how_long(seconds: float) -> str:
    """``47`` as ``40 s``, ``130`` as ``2 min``: rounded down, so it is never too much."""
    if seconds < 60:
        return f"{seconds // 10 * 10:.0f} s"
    return f"{seconds // 60:.0f} min"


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
        #: When the run was first heard or asked about, which is within a second of
        #: its start; None before.
        self._began: float | None = None
        self._last_line: float = 0.0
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
        self.gone_s()  # the first line may come before the first question
        with self._lock:
            self._heard = True
            self._last_line = now
            self._waiting = (request[0], now - request[1]) if request else None

    def gone_s(self) -> float:
        """How long the run has gone on. The first call, made here as it starts, is 0."""
        now = self._clock()
        with self._lock:
            if self._began is None:
                self._began = now
            return now - self._began

    def check(self) -> bool:
        """True when the run should be stopped (:attr:`why` says why). Else says how
        long it has gone on, when that is due."""
        gone = self.gone_s()
        now = self._clock()
        with self._lock:
            heard, last_line, waiting = self._heard, self._last_line, self._waiting
        what, waited = (waiting[0], now - waiting[1]) if waiting else ("", 0.0)
        searching = is_a_search(what)
        if not heard and gone >= self.limits.first_line_s:
            self.why = SAID_NOTHING
        elif searching and waited >= self.limits.one_search_s:
            self.why = f"{ONE_SEARCH} after {waited:.0f}s ({what})"
        elif what and not searching and waited >= self.limits.one_request_s:
            self.why = f"{ONE_REQUEST} for {waited:.0f}s ({what})"
        elif heard and now - last_line >= self.limits.quiet_s:
            self.why = f"{WENT_QUIET} for {now - last_line:.0f}s"
        if self.why:
            return True
        self._say(gone, waited, searching)
        return False

    def _say(self, gone: float, waited: float, searching: bool) -> None:
        """Hand the person's sentence on when it changes."""
        words = progress_words(gone, waited, searching=searching)
        if words and words != self._said and self._on_words is not None:
            self._said = words
            self._on_words(words)


def progress_words(gone: float, waited: float = 0.0, *, searching: bool = False) -> str:
    """What to show for a scan ``gone`` seconds old, or "" while there is no news.

    ``waited`` is how long one request, or with ``searching`` one search, has gone on.
    Its own seconds change every 30 s, so a screen shows progress without flickering.
    """
    if gone < _FIRST_WORDS_S:
        return ""
    said = f"{READING_DISC} {how_long(gone)} so far"
    if waited < _WAITING_WORDS_S:
        return f"{said}. A slow drive can take several minutes; Force stop ends it."
    step = how_long(waited // _WAITING_WORDS_S * _WAITING_WORDS_S)
    if searching:
        return f"{said}, {step} of it on one hard-to-read place. Force stop ends it."
    return f"{said}, and the drive has not answered for {step}. Force stop frees it."
