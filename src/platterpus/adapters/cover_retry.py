"""Asking the Cover Art Archive again when a connection fails (TASKS R425).

One dropped connection used to leave a finished rip with no cover for good: the
fetch asked once. In the owner's run of 2026-12-23 it happened three times (a
connection cut short, and twice a certificate for another name), and the next rip
got its cover minutes later. So a request that failed **on the network** is asked
again, a few times, after a short wait.

**What is asked again, and what is not** (:func:`worth_another_try`):

* A failed connection, a timeout, a certificate that does not match, an answer cut
  short: yes. The same request often works a moment later.
* The archive's own "I am busy" answers (:data:`STATUSES_THAT_PASS`): yes.
* 404 and every other 4xx: no. The archive understood and answered, and asking
  again gets the same answer.

**The certificate check stays on in every try.** A try is the same request made
again, never a weaker one: a mismatch may be one badly set up server among the
archive's, and the next try may reach another, but a cover is never worth
accepting a stranger's answer for.

**The numbers.** Three tries, 2 and then 8 seconds apart. Two seconds clears a
dropped connection; the longer second wait gives a busy or badly set up server
time to be replaced by another. Everything after a first request (the waits and the
repeats, for all the pictures of one rip together) may take :data:`RETRY_BUDGET_S`,
and a repeat still running when that is spent is given up. A first request keeps
the time it always had.

That budget is short for a reason. Embedding the cover rewrites the FLACs, and the
checks that read them wait for it at most a minute (``_SETTLE_TIMEOUT_S`` in
``workers/ctdb_worker.py`` and ``workers/flac_verify_worker.py``), then read the
files whatever is happening to them. So a first request that hears nothing for its
whole timeout, and its repeats, must be over before that minute is.
``tests/test_cover_retry.py`` holds the sum under it.

**``Retry-After``** is the server saying how long to wait. It is obeyed when it is
longer than our own wait and fits what is left of the budget. When it does not
fit, we stop asking: coming back sooner than we were told to would be worse
manners than a missing cover.

**Where it runs, and how it stops.** On the thread that already does the fetch
(the post-rip daemon thread), never the GUI thread. The wait is on an event, so
closing the window ends it at once. A request already under way ends by its own
timeout; its thread is a daemon, so the app never waits for it.
"""

from __future__ import annotations

import email.utils
import http.client
import logging
import re
import threading
import time
import urllib.error
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final

from platterpus import diagnostics

log = logging.getLogger(__name__)

#: Makes one request and returns the body, or raises. The second argument is the
#: seconds the whole of it may take, or None for the fetcher's own timeout.
Request = Callable[[str, float | None], bytes]

#: Seconds to wait before the second try and before the third (the module
#: docstring says why these). Their number sets the number of tries.
WAITS_S: Final[tuple[float, ...]] = (2.0, 8.0)

#: The most requests made for one file.
MAX_TRIES: Final[int] = len(WAITS_S) + 1

#: The most seconds one :class:`CoverRetry` may spend on waits and repeated requests
#: (why so short: the module docstring). It covers every file fetched through it,
#: so sixty booklet pages on a dead connection cannot each wait their ten seconds.
RETRY_BUDGET_S: Final[float] = 20.0

#: A repeat with less time than this left is not worth starting.
_LEAST_TRY_S: Final[float] = 3.0

#: HTTP answers that say "not now" rather than "no": request timeout, too early,
#: too many requests, and the server-side failures a moment can clear.
STATUSES_THAT_PASS: Final[frozenset[int]] = frozenset(
    {408, 425, 429, 500, 502, 503, 504}
)

#: ``Retry-After`` as a number of seconds. Nine digits are thirty years: enough to
#: be refused by the budget, and short enough for ``int`` whatever is sent.
_SECONDS: Final[re.Pattern[str]] = re.compile(r"[0-9]{1,9}")

#: Everything a fetch may raise that this project treats as "the request failed".
FETCH_ERRORS: Final[tuple[type[Exception], ...]] = (
    OSError,  # urllib's URLError and HTTPError, timeouts and TLS errors are these
    http.client.HTTPException,
    ValueError,
)


def describe(exc: Exception) -> str:
    """The failure in the dependency's own words, bounded, for a record."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    return diagnostics.bounded_chars(f"{type(exc).__name__}: {exc}", head=300, tail=100)


def worth_another_try(exc: Exception) -> bool:
    """Whether the same request may work a moment later (the module docstring)."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in STATUSES_THAT_PASS
    if isinstance(exc, http.client.InvalidURL):
        return False  # a malformed address stays malformed
    # Not a plain ValueError, which is a malformed address too. A certificate
    # failure is a ValueError and an OSError at once, so it is asked again.
    return isinstance(exc, (OSError, http.client.HTTPException))


def retry_after_s(value: object, now: datetime | None = None) -> float | None:
    """``Retry-After`` in seconds from now, or None if absent or unreadable.

    The header is a number of seconds or an HTTP date (RFC 9110, 10.2.3). A date
    already past is 0. It is a server's text, so any value may arrive: never raises.
    """
    if not isinstance(value, str):
        return None
    seconds = _SECONDS.fullmatch(value.strip())
    if seconds is not None:
        return float(seconds.group())
    try:
        when = email.utils.parsedate_to_datetime(value)
        if when.tzinfo is None:  # "-0000": UTC, with no local zone known
            when = when.replace(tzinfo=UTC)
        return max(0.0, (when - (now or datetime.now(UTC))).total_seconds())
    except (ValueError, TypeError, IndexError, OverflowError):
        return None


@dataclass(frozen=True)
class FetchRecord:
    """What it took to fetch one file, for the report and the log."""

    url: str
    #: How many requests were made.
    tries: int
    #: Each failed request in the dependency's own words, oldest first.
    errors: tuple[str, ...]
    fetched: bool
    #: Why we stopped before :data:`MAX_TRIES`, or "" (answered, or all used).
    stopped: str = ""


@dataclass(frozen=True)
class Early:
    """What was heard about one file before it was wanted (``cover_ahead``, R512)."""

    #: The requests that failed, before the one ``answer`` is about, oldest first.
    errors: tuple[str, ...]
    #: The newest request's body, or what it raised; waits for one still under way.
    #: None when it failed and is worth making again.
    answer: Callable[[], bytes] | None


@dataclass
class CoverRetry:
    """Makes the requests for one rip's pictures, and keeps what each one took.

    One per rip, so the front cover, the back cover and the booklet share one budget.
    (The requests made while the disc is read have one of their own: nothing waits
    for those.) Not for sharing between threads: it belongs to the thread that
    fetches. Only ``stop`` is set from elsewhere, and an ``Event`` is made for that.
    """

    #: Set when the wait should end and no further request be made.
    stop: threading.Event = field(default_factory=threading.Event)
    clock: Callable[[], float] = time.monotonic
    #: Waits up to that many seconds; True if told to stop. None: on ``stop``.
    wait: Callable[[float], bool] | None = None
    #: What is already known about an address, asked before its first request.
    early: Callable[[str], Early | None] | None = None
    records: list[FetchRecord] = field(default_factory=list)
    _spent_s: float = 0.0

    def fetch(self, request: Request, url: str) -> bytes:
        """``request(url, limit)``, made again while that is worth it.

        Raises what the last request raised, unchanged, so a caller tells "no art"
        from "no answer" exactly as it would without this. A request made early
        stands in for the first one here; the ones before it go on the record.
        """
        early = self.early(url) if self.early is not None else None
        before = early.errors if early is not None else ()
        answer = early.answer if early is not None else None
        errors: list[str] = []
        while True:
            started = self.clock()
            # Only a repeat is held to what is left; see "The numbers" above.
            limit_s = RETRY_BUDGET_S - self._spent_s if errors else None
            try:
                first, answer = answer, None
                data = request(url, limit_s) if first is None else first()
                if first is not None:
                    log.info("cover art: %s was asked for beside the reading", url)
            except FETCH_ERRORS as exc:
                if errors:  # a repeat: its time comes out of the budget
                    self._spent_s += self.clock() - started
                errors.append(describe(exc))
                stopped = self._wait_for_next_try(exc, len(errors), url)
                if stopped is None:
                    continue
                failed = (*before, *errors)
                self.records.append(
                    FetchRecord(url, len(failed), failed, False, stopped)
                )
                raise
            if errors:
                self._spent_s += self.clock() - started
                log.info("cover art: %s answered on try %d", url, len(errors) + 1)
            failed = (*before, *errors)
            self.records.append(FetchRecord(url, len(failed) + 1, failed, True))
            return data

    def _wait_for_next_try(self, exc: Exception, tries: int, url: str) -> str | None:
        """Wait, and return None to ask again; or why not to, without waiting."""
        if not worth_another_try(exc) or tries >= MAX_TRIES:
            return ""
        wait_s = WAITS_S[tries - 1]
        asked_for: float | None = None
        if isinstance(exc, urllib.error.HTTPError) and exc.headers is not None:
            asked_for = retry_after_s(exc.headers.get("Retry-After"))
        if asked_for is not None:
            wait_s = max(wait_s, asked_for)
        if self._spent_s + wait_s + _LEAST_TRY_S > RETRY_BUDGET_S:
            if asked_for is not None and asked_for >= wait_s:
                return f"the server asked us to wait {asked_for:.0f} seconds"
            return f"{RETRY_BUDGET_S:.0f} seconds of asking again were used up"
        log.info(
            "cover art: try %d of %d for %s failed (%s); asking again in %.0f s",
            tries,
            MAX_TRIES,
            url,
            describe(exc),
            wait_s,
        )
        began = self.clock()
        told_to_stop = (self.wait or self.stop.wait)(wait_s)
        self._spent_s += self.clock() - began
        return "Platterpus was closing" if told_to_stop else None

    def last(self) -> FetchRecord | None:
        """The newest record, or None when nothing was asked for."""
        return self.records[-1] if self.records else None

    def not_fetched(self, after: int = 0) -> list[str]:
        """One line for each picture that failed, leaving out the first ``after``.

        A 404 is an answer ("no such picture"), so it is not one of these.
        """
        return [
            f"{r.url}: {r.errors[-1]} (asked {times_words(r.tries)})"
            for r in self.records[after:]
            if not r.fetched and r.errors[-1] != "HTTP 404"
        ]


def times_words(tries: int) -> str:
    """``once``, ``3 times``."""
    return "once" if tries == 1 else f"{tries} times"
