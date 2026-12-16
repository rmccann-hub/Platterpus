# SPDX-License-Identifier: GPL-3.0-only
"""Adapter: ask CTDB for a disc's album details and cover links (TASKS R209).

Critical rule 1: CTDB is an external service, so every request to it goes
through an adapter; this one asks only for album details, beside
``adapters/ctdb_client.py`` (the checksum lookup) and ``adapters/ctdb_parity.py``
(the parity records). It shares their host and scheme and builds its own URL.

**The request** (``ctdb/metadata.py`` cites each fact): ``lookup2.php`` with
``version=3``, ``ctdb=0`` (no checksum entries), ``fuzzy=0`` and
``metadata=default``, the level CUETools and the EAC plugin ask with by default,
and the disc's ``toc=`` as the checksum lookup sends it
(:meth:`platterpus.ctdb.toc.DiscToc.toc_string`). The EAC plugin's own metadata
request is the same four values (``CUETools.CTDB.EACPlugin/FormMetadata.cs:67-68``
with ``CUEToolsDB.cs:77-83``).

**Answers, each its own fact.** HTTP 404 is CTDB's "no album and no entry for
this TOC" (``lookup2.php:98-104``), an ANSWER, the lesson
``ctdb_client.CtdbHttpImpl.lookup`` records at length. Any other 4xx is CTDB
refusing the request; a 5xx, a timeout or no network is "not asked", retried
once. None of them raises: :func:`lookup_metadata` returns a
:class:`~platterpus.ctdb.metadata.CtdbMetadata` whose ``error`` says which.

**Never on the GUI thread.** A lookup can take up to two timeouts and a backoff;
the window runs it on a daemon thread (``ui/main_window_ctdb_metadata.py``).
Tests never reach the network: ``tests/conftest.py`` replaces
:func:`_default_fetcher`, which is looked up at call time for exactly that.
"""

from __future__ import annotations

import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Final

from platterpus.adapters.ctdb_client import (
    CTDB_HOST,
    CTDB_SCHEME,
    LOOKUP_PATH,
    USER_AGENT,
)
from platterpus.ctdb.metadata import CtdbMetadata, parse_metadata
from platterpus.ctdb.toc import DiscToc

log = logging.getLogger(__name__)

#: The levels CTDB accepts (``CTDBMetadataSearch.cs:5-8``, ``lookup2.php:9-23``),
#: without ``none``, which asks for nothing.
METADATA_LEVELS: Final[tuple[str, ...]] = ("fast", "default", "extensive")

#: CUETools' and the EAC plugin's default (``CUEConfigAdvanced.cs:102``,
#: ``CUETools.CTDB.EACPlugin/Options.cs:53``).
DEFAULT_LEVEL: Final[str] = "default"

#: Per-attempt timeout. A live metadata answer took under a second on
#: 2026-12-16; the server asks MusicBrainz, Discogs and freedb before answering,
#: so a slow one is given longer than the checksum lookup's answer needs.
_TIMEOUT_S: Final[float] = 20.0

#: Cap on the answer: the extensive live answer was 42 KB.
MAX_ANSWER_BYTES: Final[int] = 2 * 1024 * 1024

#: The wait before each attempt: two attempts, the second after 1.5 s.
RETRY_BACKOFFS_S: tuple[float, ...] = (0.0, 1.5)

Fetcher = Callable[[str], bytes]


def metadata_level_issue(level: object) -> str:
    """Why ``level`` cannot be sent, or "" when it can. Pure; never raises."""
    if level in METADATA_LEVELS:
        return ""
    return f"the CTDB album-details level must be one of {', '.join(METADATA_LEVELS)}"


def build_metadata_url(toc: DiscToc, level: str = DEFAULT_LEVEL) -> str:
    """The ``lookup2.php`` GET URL asking for ``toc``'s album details only.

    Raises ``ValueError`` for a level CTDB does not know: the argv-chokepoint
    rule for a dependency's flags, applied to a URL (Critical rule 12).
    """
    issue = metadata_level_issue(level)
    if issue:
        raise ValueError(issue)
    query = urllib.parse.urlencode(
        {
            "version": "3",
            "ctdb": "0",
            "fuzzy": "0",
            "metadata": level,
            "toc": toc.toc_string(),
        }
    )
    return f"{CTDB_SCHEME}://{CTDB_HOST}{LOOKUP_PATH}?{query}"


def _default_fetcher(url: str) -> bytes:
    """GET ``url`` with our User-Agent, reading at most one byte past the cap."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310 — the URL is build_metadata_url's, from the CTDB_SCHEME/CTDB_HOST constants
    with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as response:  # noqa: S310 — the URL is build_metadata_url's, from the CTDB_SCHEME/CTDB_HOST constants
        body: bytes = response.read(MAX_ANSWER_BYTES + 1)
    return body


def lookup_metadata(
    toc: DiscToc, level: str = DEFAULT_LEVEL, fetcher: Fetcher | None = None
) -> CtdbMetadata:
    """CTDB's album details for ``toc`` (WORKER THREAD). Never raises.

    ``fetcher`` is for tests; ``None`` uses :func:`_default_fetcher`, looked up
    now so ``tests/conftest.py`` can replace it.
    """
    try:
        url = build_metadata_url(toc, level)
    except ValueError as exc:
        return CtdbMetadata(error=str(exc))
    fetch = fetcher or _default_fetcher
    log.info("CTDB album details: asking %s", url)
    last = ""
    for attempt, backoff in enumerate(RETRY_BACKOFFS_S, start=1):
        if backoff:
            time.sleep(backoff)  # a worker thread: the GUI never waits here
        try:
            raw = fetch(url)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                log.info("CTDB has no album for this disc (HTTP 404)")
                return CtdbMetadata()
            if exc.code < 500:
                return CtdbMetadata(error=f"CTDB refused the request (HTTP {exc.code})")
            last = f"CTDB's server failed (HTTP {exc.code})"
        except (OSError, ValueError) as exc:
            # URLError, timeouts and refused connections are all OSError.
            last = f"CTDB could not be reached ({type(exc).__name__}: {exc})"
        else:
            if len(raw) > MAX_ANSWER_BYTES:
                return CtdbMetadata(
                    error=f"CTDB's answer was over {MAX_ANSWER_BYTES} bytes; not read"
                )
            answer = parse_metadata(raw)
            for note in answer.notes:
                log.info("CTDB album details: %s", note)
            log.info(
                "CTDB album details: %d album(s)%s",
                len(answer.albums),
                f"; not read: {answer.error}" if answer.error else "",
            )
            return answer
        log.warning("CTDB album details, attempt %d: %s", attempt, last)
    return CtdbMetadata(error=last)
