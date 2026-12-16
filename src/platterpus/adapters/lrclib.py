# SPDX-License-Identifier: GPL-3.0-only
"""Adapter: ask LRCLIB for a track's lyrics (TASKS R352).

The owner's word of 2026-12-12: lyrics, *"Off by default, opt in
(Recommended)"*, from LRCLIB, an outside service approved that day under the
deviation policy. Critical rule 1: every request to it goes through this module,
so the service can be replaced without touching the rest of the program. The
standard library only (``urllib``): no account, no key, no new package.

**What LRCLIB's own documentation says, and what this module does about it.**
Read 2026-12-16 at https://lrclib.net/docs (the Markdown copy,
https://lrclib.net/docs.md, which the page points automated readers to):

* ``GET https://lrclib.net/api/get`` with the track's title, artist, album and
  length, all four every time, and the record that comes back checked again for
  an exact match: both in ``adapters/lrclib_query.py``, which quotes the
  documentation on each. Anything but an exact match writes nothing.
* A 404 (``TrackNotFound``) is an answer: LRCLIB has no lyrics for that track.
* Clients must identify themselves with a ``User-Agent`` naming the application,
  its version and its home page (:data:`USER_AGENT`).
* Requests go one at a time, with "a short delay between requests (200–500
  ms)" (:data:`DELAY_BETWEEN_REQUESTS_S`).
* A 429 (or a 503, ``ServerOverloaded``) comes with ``Retry-After``, which
  "must" be honoured, with up to 30 % random jitter added. We wait it out once
  when it is short (:data:`MAX_RETRY_WAIT_S`) and otherwise stop asking for this
  rip, so we never ask again sooner than told.
* No key is needed; registration is optional and gives higher limits. We do
  not register: a rip asks for one album's tracks, far below the anonymous
  allowance the page gives (about 90 requests a minute for an identified
  client).

**Never on the GUI thread.** A track's question can take one timeout and a
retry wait; the post-rip daemon asks (``lyrics.py``). Tests never reach the
network: ``tests/conftest.py`` replaces :func:`_default_fetcher` and the delay,
which are looked up at call time for exactly that.
"""

from __future__ import annotations

import http.client
import logging
import random
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

from platterpus import __version__
from platterpus.adapters.lrclib_query import (
    BASE_URL,
    LyricsQuery,
    build_get_url,
    match_problem,
)
from platterpus.parsers.lrclib_reply import parse_error, parse_record
from platterpus.safe_int import present_int_or_none

log = logging.getLogger(__name__)

#: LRCLIB asks for the application's name, version and home page.
USER_AGENT: Final[str] = (
    f"Platterpus {__version__} (https://github.com/rmccann-hub/Platterpus)"
)

#: Per-request timeout. Generous for one small JSON answer, short enough that an
#: unreachable service costs one wait: the first network failure stops the rest.
_TIMEOUT_S: Final[float] = 15.0

#: The most bytes read of one answer. A record holds two lyrics values (each at
#: most ``MAX_LYRICS_BYTES`` once screened) and a Lyricsfile copy of them.
MAX_REPLY_BYTES: Final[int] = 1024 * 1024

#: The pause before each request after the first (LRCLIB: 200 to 500 ms). Module
#: level, not Final: ``tests/conftest.py`` sets it to 0.
DELAY_BETWEEN_REQUESTS_S: float = 0.3
#: The longest ``Retry-After`` we wait out before asking once more. A longer one
#: ends the asking for this rip instead.
MAX_RETRY_WAIT_S: Final[float] = 10.0
#: The jitter LRCLIB asks for on a retry, as a share of the wait ("up to 30%").
RETRY_JITTER_FRACTION: Final[float] = 0.3

Fetcher = Callable[[str], bytes]
Sleeper = Callable[[float], None]

#: Each outcome a question can have. ``found`` is the only one that writes.
FOUND: Final[str] = "found"
INSTRUMENTAL: Final[str] = "instrumental"
NO_LYRICS: Final[str] = "no-lyrics"
NOT_FOUND: Final[str] = "not-found"
NOT_EXACT: Final[str] = "not-exact"
REFUSED: Final[str] = "refused"
REJECTED: Final[str] = "rejected"
BUSY: Final[str] = "busy"
NETWORK: Final[str] = "network"
UNREADABLE: Final[str] = "unreadable"
NOT_ASKED: Final[str] = "not-asked"


@dataclass(frozen=True)
class LyricsAnswer:
    """What LRCLIB said about one track, decided. Only ``FOUND`` carries words."""

    outcome: str
    #: A sentence for the log: LRCLIB's own words where it gave any.
    detail: str = ""
    plain: str = ""
    synced: str = ""
    record_id: int | None = None
    #: Seconds LRCLIB asked us to wait (429 and 503 only).
    retry_after_s: float | None = None

    @property
    def found(self) -> bool:
        return self.outcome == FOUND


def _default_fetcher(url: str) -> bytes:
    """GET ``url`` with our User-Agent, reading at most one byte past the cap."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310 — the URL is build_get_url's, from the GET_URL https constant
    with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as response:  # noqa: S310 — the URL is build_get_url's, from the GET_URL https constant
        body: bytes = response.read(MAX_REPLY_BYTES + 1)
    return body


def _retry_after(exc: urllib.error.HTTPError) -> float | None:
    """The ``Retry-After`` header in seconds, or None. Never raises.

    Only the seconds form is read; the HTTP-date form is treated as absent,
    which ends the asking (the safe direction: we never ask sooner than told).
    """
    headers = getattr(exc, "headers", None)
    raw = headers.get("Retry-After") if headers is not None else None
    seconds = present_int_or_none(
        str(raw).strip() if raw is not None else None, field="LRCLIB Retry-After"
    )
    return float(seconds) if seconds is not None and seconds >= 0 else None


def _error_words(exc: urllib.error.HTTPError) -> str:
    """LRCLIB's own sentence for a refused request, or "". Never raises."""
    try:
        body = exc.read(MAX_REPLY_BYTES)
    except (OSError, ValueError):
        return ""
    words = parse_error(body if isinstance(body, bytes) else b"")
    return ": ".join(part for part in (words.name, words.message) if part)


def ask(query: LyricsQuery, fetcher: Fetcher | None = None) -> LyricsAnswer:
    """Ask LRCLIB for one track (WORKER THREAD). Never raises.

    ``fetcher`` is for tests; ``None`` uses :func:`_default_fetcher`, looked up
    now so ``tests/conftest.py`` can replace it.
    """
    try:
        url = build_get_url(query)
    except ValueError as exc:
        return LyricsAnswer(REFUSED, f"not asked: {exc}")
    fetch = fetcher or _default_fetcher
    try:
        raw = fetch(url)
    except urllib.error.HTTPError as exc:
        words = _error_words(exc)
        said = f" ({words})" if words else ""
        if exc.code == 404:
            return LyricsAnswer(NOT_FOUND, f"LRCLIB has no lyrics for it{said}")
        if exc.code in (429, 503):
            return LyricsAnswer(
                BUSY,
                f"LRCLIB asked us to wait (HTTP {exc.code}){said}",
                retry_after_s=_retry_after(exc),
            )
        return LyricsAnswer(
            REJECTED, f"LRCLIB refused the request (HTTP {exc.code}){said}"
        )
    except (OSError, ValueError, http.client.HTTPException) as exc:
        # URLError, timeouts and refused connections are all OSError; a reply cut
        # off mid-body (IncompleteRead) is an HTTPException.
        return LyricsAnswer(
            NETWORK, f"LRCLIB could not be reached ({type(exc).__name__}: {exc})"
        )
    if len(raw) > MAX_REPLY_BYTES:
        return LyricsAnswer(
            UNREADABLE, f"LRCLIB's answer was over {MAX_REPLY_BYTES} bytes"
        )
    record = parse_record(raw)
    if not record.readable:
        return LyricsAnswer(
            UNREADABLE, f"LRCLIB's answer could not be read: {record.problem}"
        )
    for note in record.notes:
        log.info("LRCLIB record %s: %s", record.record_id, note)
    mismatch = match_problem(query, record)
    if mismatch:
        return LyricsAnswer(
            NOT_EXACT, f"not an exact match: {mismatch}", record_id=record.record_id
        )
    if record.instrumental:
        return LyricsAnswer(
            INSTRUMENTAL, "LRCLIB lists it as instrumental", record_id=record.record_id
        )
    if not record.plain_lyrics and not record.synced_lyrics:
        detail = "; ".join(record.notes) or "the record holds no words"
        return LyricsAnswer(NO_LYRICS, detail, record_id=record.record_id)
    return LyricsAnswer(
        FOUND,
        "an exact match" + (" with timed text" if record.synced_lyrics else ""),
        plain=record.plain_lyrics,
        synced=record.synced_lyrics,
        record_id=record.record_id,
    )


def ask_in_turn(
    queries: Sequence[LyricsQuery],
    *,
    fetcher: Fetcher | None = None,
    sleeper: Sleeper = time.sleep,
    jitter: Callable[[], float] = random.random,
) -> tuple[LyricsAnswer, ...]:
    """Ask for each of ``queries`` in order, as LRCLIB asks clients to (WORKER
    THREAD). One answer per query, same order. Never raises.

    One request at a time, :data:`DELAY_BETWEEN_REQUESTS_S` apart. A busy answer
    with a short ``Retry-After`` is waited out (plus jitter) and asked once more;
    a long or missing one, a second busy answer, or a network failure stops the
    asking, and every query after it is ``NOT_ASKED`` with the reason. Asking a
    service we cannot reach once per track would only repeat the wait.
    """
    answers: list[LyricsAnswer] = []
    stop_reason = ""
    for index, query in enumerate(queries):
        if stop_reason:
            answers.append(LyricsAnswer(NOT_ASKED, f"not asked: {stop_reason}"))
            continue
        if index:
            sleeper(DELAY_BETWEEN_REQUESTS_S)
        answer = ask(query, fetcher)
        wait = answer.retry_after_s
        if answer.outcome == BUSY and wait is not None and wait <= MAX_RETRY_WAIT_S:
            # LRCLIB: honour Retry-After and add up to 30 % random jitter.
            sleeper(wait * (1.0 + RETRY_JITTER_FRACTION * jitter()))
            answer = ask(query, fetcher)
        if answer.outcome == BUSY:
            stop_reason = f"{answer.detail}, so the rest were not asked"
        elif answer.outcome == NETWORK:
            stop_reason = "LRCLIB could not be reached for an earlier track"
        answers.append(answer)
    return tuple(answers)


def probe(fetcher: Fetcher | None = None) -> tuple[bool, str]:
    """Whether LRCLIB answers at all, for ``--doctor``: ``(answered, detail)``.

    Any HTTP answer, even an error status, means the service answered; only a
    failure to get one means it could not be reached. One request, to the
    service's base URL. Never raises.
    """
    fetch = fetcher or _default_fetcher
    try:
        fetch(BASE_URL)
    except urllib.error.HTTPError as exc:
        return True, f"answered (HTTP {exc.code})"
    except (OSError, ValueError, http.client.HTTPException) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return True, "answered"
