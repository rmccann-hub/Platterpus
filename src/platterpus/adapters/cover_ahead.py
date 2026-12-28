# SPDX-License-Identifier: GPL-3.0-only
"""Ask for a rip's pictures while the disc is being read, not after it (TASKS R512).

**Why.** The pictures were asked for when the rip had ended, and everything after a
rip waits for them: the checks read the FLACs, and putting the cover in rewrites
them. A cover is a few seconds and a booklet can be a minute, all of it waiting,
after minutes in which nothing used the connection. The release is known when the rip
begins, so :class:`CoverAhead` asks then, on a thread of its own, and keeps what it
gets in memory.

**Only the asking moves.** Nothing is written, embedded, refused or reported here.
After the rip the same code asks the same questions as before
(``cover_art.apply_cover_art``, ``save_additional_covers``), and ``CoverRetry`` finds
the answer to a request already there. A request made here and one made after the rip
are the same function (``cover_art.request_with``). Pictures are kept by their
address, so an answer about another release is never found.

**What becomes of a request, when the rip ends:**

* Answered with a picture, or with "there is none" (a 404): that is the answer.
* Failed on the network: asked again as if for the first time, with the failures so
  far kept on the record. The reading may have taken an hour, and the connection may
  be back.
* Still under way: waited for. It is the first request of the after-rip fetch, begun
  early, so it may take no longer than that one could (``cover_retry``'s *The
  numbers*, whose sum still holds).
* Not begun: asked for after the rip, as before. Nothing more is begun here from the
  first question after the rip (:meth:`CoverAhead.early`), so no picture is fetched
  twice and the archive never has two requests of one rip at once.

**What ends it.** :meth:`CoverAhead.stop`, called when the rip is cancelled or fails
and when another rip begins, and the ``closing`` event of a closing window: no further
request is begun and a wait between two tries ends. A request already under way ends by
its own timeout, on a daemon thread the program never waits for, and what it brings is
let go.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Final

from platterpus.adapters import cover_art
from platterpus.adapters.cover_list import MANIFEST_URL_TEMPLATE, each_additional_cover
from platterpus.adapters.cover_retry import (
    FETCH_ERRORS,
    CoverRetry,
    Early,
    Request,
    describe,
    worth_another_try,
)

log = logging.getLogger(__name__)

#: No further picture is asked for once this much is kept (one picture is at most
#: 30 MiB). The rest is fetched after the rip.
MOST_KEPT_BYTES: Final[int] = 128 * 1024 * 1024


class _Over(Exception):
    """Nothing more is to be asked for here."""


@dataclass
class _Asked:
    """One address, and how far the asking has got."""

    #: Every request that failed, the newest last.
    errors: list[str] = field(default_factory=list)
    #: Set while no request is under way.
    done: threading.Event = field(default_factory=threading.Event)
    body: bytes = b""
    #: What the newest request raised, or None.
    failure: Exception | None = None

    def answer(self) -> bytes:
        """The newest request's body, or its exception; waits if it is under way."""
        self.done.wait()
        if self.failure is not None:
            raise self.failure
        return self.body


class CoverAhead:
    """The pictures of one rip, asked for in the order they are wanted after it."""

    def __init__(
        self,
        release_id: str,
        *,
        additional: bool,
        fetcher: cover_art.Fetcher | None,
        closing: threading.Event,
    ) -> None:
        self._release_id: Final[str] = release_id
        self._additional: Final[bool] = additional
        self._request: Final[Request] = cover_art.request_with(fetcher)
        self._closing: Final[threading.Event] = closing
        self._stop: Final[threading.Event] = threading.Event()
        self._retry: Final[CoverRetry] = CoverRetry(self._stop)
        # The four below, and what is in `_asked`, are changed with the lock held.
        self._lock: Final[threading.Lock] = threading.Lock()
        self._asked: dict[str, _Asked] = {}
        self._answers: int = 0
        self._kept: int = 0  # bytes
        self._over: bool = False
        self.thread: Final[threading.Thread] = threading.Thread(
            target=self._run, name="platterpus-cover-ahead", daemon=True
        )

    def start(self) -> None:
        """Begin. A system with no thread to give leaves it all to after the rip."""
        try:
            self.thread.start()
        except RuntimeError:  # "can't start new thread"
            log.warning("cover art: no thread to ask ahead on; asked after the rip")

    def stop(self) -> None:
        """Begin no further request, and let go of what is kept."""
        with self._lock:
            self._over = True
            self._asked.clear()
        self._stop.set()

    def early(self, url: str) -> Early | None:
        """What was heard about ``url``; None if it was not asked for.

        For the fetch after the rip (``CoverRetry.early``). From its first question on
        nothing further is begun here. Each answer is handed over once and let go.
        """
        self._stop.set()  # a wait before another try is pointless now
        with self._lock:
            self._over = True
            asked = self._asked.pop(url, None)
            if asked is None:
                return None
            failed = tuple(asked.errors)
            if not asked.done.is_set() or asked.failure is None:
                return Early(failed, asked.answer)
        answered = isinstance(asked.failure, FETCH_ERRORS)  # else: a fault of ours
        if worth_another_try(asked.failure) or not answered:
            return Early(failed, None)
        # `answer` raises the newest failure itself, so it is not among the others.
        return Early(failed[:-1], asked.answer)

    # --- on the thread ----------------------------------------------------------

    def _run(self) -> None:
        began = time.monotonic()
        try:
            self._ask_for_everything()
        except _Over:
            pass
        except Exception:  # noqa: BLE001 — a bonus: the rip and its own fetch go on
            log.exception("cover art: asking ahead failed; asked after the rip")
        log.info(
            "cover art: %d answer(s), %.1f MB, asked for beside the reading, in %.1f s",
            self._answers,
            self._kept / 1e6,
            time.monotonic() - began,
        )

    def _ask_for_everything(self) -> None:
        try:
            self._ask(cover_art.release_url(self._release_id))
        except FETCH_ERRORS:
            pass  # kept in `_asked`, and dealt with after the rip
        if self._additional:
            each_additional_cover(
                cover_art.release_url(self._release_id, MANIFEST_URL_TEMPLATE),
                get=self._ask,
                there=lambda _stem: False,
                keep=lambda _stem, data: bool(cover_art.usable_picture(data)),
            )

    def _ask(self, url: str) -> bytes:
        return self._retry.fetch(self._one_request, url)

    def _one_request(self, url: str, limit_s: float | None) -> bytes:
        """Make one request and note what came of it. Raises what it raised."""
        with self._lock:
            if self._over or self._closing.is_set() or self._kept > MOST_KEPT_BYTES:
                raise _Over
            asked = self._asked.setdefault(url, _Asked())
            asked.done.clear()
        try:
            body = self._request(url, limit_s)
        except Exception as exc:  # noqa: BLE001 — noted, and raised again as it was
            with self._lock:
                asked.errors.append(describe(exc))
                asked.failure = exc
                asked.done.set()
            raise
        with self._lock:
            self._kept += len(body)
            self._answers += 1
            asked.body, asked.failure = body, None
            asked.done.set()
        return body


__all__ = ["MOST_KEPT_BYTES", "CoverAhead"]
