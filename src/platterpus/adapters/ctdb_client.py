# SPDX-License-Identifier: GPL-3.0-only
"""Adapter for the CUETools Database (CTDB) lookup service.

Clean-room per PLANNING.md KDD-16: implemented from the GPL-2.0-or-later `cuetools.net`
reference and the protocol spec in `docs/archive/upstream-modification-investigation.md`
— never from the GPL-2.0-only `python-cuetoolsdb`. As an unmaintained/external
service this lives behind a thin adapter (Critical Rule #1) so the transport or
provider can be swapped without touching the verify logic.

⚠️ HARDWARE-VALIDATION GATE (KDD-16): the endpoint, query parameters, and
response element/attribute names are reconstructed from the spec and confirmed
present in the GPL-2.0-or-later `CUEToolsDB.cs`, but the exact wire behaviour (does our
`toc=` string produce a hit? are these the live attribute names?) must be
verified against the real server with a known disc — see `docs/test-plan.md`.
The XML parsing is unit-tested against fixtures for *what we expect*.
"""

from __future__ import annotations

import copy
import logging
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass

from platterpus import __version__, diagnostics
from platterpus.adapters.ctdb_parity import (
    ParityFetch,
    RangeFetcher,
    fetch_parity,
    parity_url,
    parse_syndrome,
)
from platterpus.ctdb.toc import DiscToc

log = logging.getLogger(__name__)

# CTDB is queried over plain HTTP. The reference CUETools client uses
# `http://db.cuetools.net` (CUETools.CTDB/CUEToolsDB.cs: `urlbase = "http://" +
# server`), and the host serves no valid HTTPS certificate — `https://` fails
# with a hostname-mismatch (confirmed on real hardware, KDD-16). HTTP is correct
# here: this is a read-only public CRC lookup, and a rip's trust comes from
# comparing the returned CRC to our locally-computed one, not from the transport.
CTDB_SCHEME: str = "http"
CTDB_HOST: str = "db.cuetools.net"
LOOKUP_PATH: str = "/lookup2.php"
# A descriptive User-Agent is the MusicBrainz/CTDB community convention.
USER_AGENT: str = (
    f"platterpus/{__version__} (https://github.com/rmccann-hub/Platterpus)"
)
# Per-ATTEMPT socket timeout (a healthy lookup is ~0.1-0.4s; db.cuetools.net is
# a hobby server that occasionally stalls). We retry rather than wait out one
# long hang — three quick failures beat a single 20s freeze.
_HTTP_TIMEOUT_S: float = 15.0
# Hard cap on a CTDB lookup response (a few KB in practice) — bounds memory
# against a hostile/misbehaving server over the plain-HTTP transport.
_MAX_RESPONSE_BYTES: int = 8 * 1024 * 1024
# Transient failures (timeout / connection / 5xx) are retried with backoff;
# a clean 404 or a parsed empty response is deterministic and NOT retried.
_RETRY_BACKOFFS_S: tuple[float, ...] = (0.0, 1.5, 3.0)  # len = number of attempts


@dataclass(frozen=True)
class CtdbEntry:
    """One CTDB database entry for a queried TOC.

    `crc`/`confidence` drive the whole-disc verdict; `track_crcs` (the
    `trackcrcs` attribute, one CRC per track or empty) drives the per-track one.
    The parity fields locate where a rip differs (TASKS R43,
    `ctdb/localise.py`): `parity_url` is the validated `hasparity` URL (empty
    when absent or refused, `adapters/ctdb_parity.py`), `syndrome` the
    `syndrome` attribute as 16-bit words (column 0 of the parity rows), and
    `stride` the published stride in stereo frames (5880 for every entry seen).
    """

    crc: int | None
    confidence: int
    track_crcs: tuple[int, ...] = ()
    npar: int = 0
    has_parity: bool = False
    entry_id: str = ""
    parity_url: str = ""
    syndrome: tuple[int, ...] = ()
    stride: int = 0


@dataclass(frozen=True)
class CtdbLookupResult:
    """Outcome of a TOC lookup. `entries` empty ⇒ disc not in the database."""

    entries: tuple[CtdbEntry, ...] = ()

    @property
    def in_database(self) -> bool:
        return bool(self.entries)


class CtdbLookupError(RuntimeError):
    """Network/parse failure during a lookup (distinct from 'not in DB')."""


# Injectable fetcher: given a URL, return the response bytes. Default uses
# urllib; tests pass a fake that returns canned XML without touching the net.
Fetcher = Callable[[str], bytes]


class CTDBClient(ABC):
    """What the verify layer needs from CTDB: look up a disc by its TOC."""

    @abstractmethod
    def lookup(self, toc: DiscToc) -> CtdbLookupResult:
        """Return the CTDB entries for `toc` (empty result if not in the DB)."""
        raise NotImplementedError

    def watched(self, go_on: Callable[[], bool]) -> CTDBClient:
        """This client, asking ``go_on`` before each try of a lookup (TASKS R479).

        Three tries at a server that does not answer take most of a minute: a rip that
        waits on one has to show it is alive, and to end when it is cancelled. Not
        abstract: a client that never waits is its own answer.
        """
        return self

    def fetch_parity(self, entry: CtdbEntry, rows: int) -> ParityFetch:
        """The first `rows` rows of `entry`'s parity record. Never raises.

        Not abstract: a client that cannot fetch parity (every test fake) says so,
        and the localisation reads "not determined" rather than reaching a network.
        """
        return ParityFetch(error="this CTDB client does not fetch parity records")


def _default_fetcher(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310 — a request for the constant-built CTDB URL below
    with urllib.request.urlopen(request, timeout=_HTTP_TIMEOUT_S) as response:  # noqa: S310 — the URL is built from CTDB_SCHEME/CTDB_HOST constants, never a server value
        # Bound the read: the transport is plain HTTP (db.cuetools.net serves no
        # valid TLS cert — see CTDB_SCHEME), so a MITM or a misbehaving server
        # could otherwise return a multi-GB body and exhaust memory before the
        # XML parse. A CTDB lookup response is a few KB; 8 MiB is generous.
        data: bytes = response.read(_MAX_RESPONSE_BYTES + 1)
    if len(data) > _MAX_RESPONSE_BYTES:
        raise CtdbLookupError(
            f"CTDB response exceeded {_MAX_RESPONSE_BYTES} bytes — refusing it"
        )
    return data


class CtdbHttpImpl(CTDBClient):
    """HTTP implementation against `db.cuetools.net`."""

    def __init__(
        self,
        fetcher: Fetcher = _default_fetcher,
        range_fetcher: RangeFetcher | None = None,
    ) -> None:
        self._fetch = fetcher
        self._range_fetch = range_fetcher
        self._go_on: Callable[[], bool] | None = None

    def watched(self, go_on: Callable[[], bool]) -> CtdbHttpImpl:
        """A copy that asks ``go_on`` before each try; False ends the lookup."""
        client = copy.copy(self)
        client._go_on = go_on
        return client

    def fetch_parity(self, entry: CtdbEntry, rows: int) -> ParityFetch:
        """Fetch through `adapters/ctdb_parity.py`, the one place that reads the record."""
        stride_words = entry.stride * 2  # published in frames; the record is in words
        args = (entry.parity_url, rows, stride_words, entry.npar)
        if self._range_fetch is None:
            return fetch_parity(*args)
        return fetch_parity(*args, fetcher=self._range_fetch)

    def build_url(self, toc: DiscToc) -> str:
        """Compose the lookup2.php GET URL for `toc`.

        Params per the spec: version=3, ctdb=1, fuzzy=0, metadata=none, toc=…
        """
        query = urllib.parse.urlencode(
            {
                "version": "3",
                "ctdb": "1",
                "fuzzy": "0",
                "metadata": "none",
                "toc": toc.toc_string(),
            }
        )
        return f"{CTDB_SCHEME}://{CTDB_HOST}{LOOKUP_PATH}?{query}"

    def lookup(self, toc: DiscToc) -> CtdbLookupResult:
        url = self.build_url(toc)
        log.info("CTDB lookup: %s", url)
        last_error: Exception | None = None
        for attempt, backoff in enumerate(_RETRY_BACKOFFS_S):
            if backoff:
                time.sleep(backoff)  # off the GUI thread (CTDB worker); safe
            if self._go_on is not None and not self._go_on():
                raise CtdbLookupError("the lookup was stopped")
            try:
                raw = self._fetch(url)
            except urllib.error.HTTPError as exc:
                # **404 IS AN ANSWER, NOT A FAILURE — it is how CTDB says "I have
                # no entry for this TOC."**
                #
                # Measured against the live server 2026-08-18, with the control
                # that settles it: a real disc's TOC (Nirvana *Nevermind*) returns
                # 200 + 35 KB of XML; the SAME TOC with +1 frame on every offset —
                # structurally identical, non-existent — returns 404 `Not Found`.
                # Same URL, same params, same track count. The 404 is keyed on the
                # disc, not on the request. Five of five real discs returned 200.
                #
                # And CTDB does not use 404 for rejection at all: a malformed
                # request returns **200** with the body `Invalid arguments`, and an
                # unparseable `toc=` returns 500. So a 404 from `lookup2.php` is
                # never "the server refused us".
                #
                # Routing it into `CtdbLookupError` below made
                # `Verdict.NOT_IN_DATABASE` **unreachable in production**: the only
                # other route to it is a 200 with zero entries, a shape the live
                # server never produces. Every rip of a disc CTDB does not know —
                # which includes *every partial-track rip*, whose synthesized TOC
                # cannot exist there — wrote `"verdict": "lookup_error"` and
                # `"message": "CTDB rejected the request (HTTP 404)"` into the
                # archival JSON. Both false, in a file kept beside the album.
                #
                # (The partial-track case is no longer routed here at all, since
                # 2026-09-28: for it "not in the database" was just as false as
                # "rejected", because the TOC it sent is not the disc's. The
                # 2026-09-28 Full acceptance run filed five of them for a disc CTDB holds 102
                # entries for. `ctdb/verify.py` now answers a partial rip
                # `not_whole_disc` before any request is made.)
                #
                # The correct pattern was already one screen away in this repo:
                # the MusicBrainz adapter translates its own 404 into "no releases"
                # rather than an error (`preflight.py`'s note, and
                # `test_musicbrainz_client.py::test_releases_by_disc_id_returns_
                # empty_on_404`). This seam copied the intent and none of the
                # handling.
                #
                # Deliberately keyed on the STATUS, not on response headers. The
                # investigation also found a header-based way to tell CTDB's
                # "not in DB" 404 from Apache's wrong-path 404, and it is not used:
                # the path is right by construction (we build the URL), so any 404
                # from it means "not in database", and a discriminator we did not
                # measure ourselves is not one to build a verdict on.
                if exc.code == 404:
                    log.info("CTDB has no entry for this TOC (HTTP 404)")
                    return CtdbLookupResult()
                # Other 4xx is a deterministic server answer (bad request, blocked)
                # — don't retry; 5xx is transient — do.
                if exc.code < 500:
                    # RECORD IT. A deterministic rejection is the one CTDB failure a
                    # user could act on (a malformed TOC, a blocked request), and it
                    # reached the report only as a `ctdb.error` string nothing
                    # enumerated. `exit_code=None` on purpose — there is no child
                    # process here, so the tri-state must not imply one.
                    diagnostics.warning(
                        "ctdb.query_failed",
                        f"CTDB rejected the lookup (HTTP {exc.code}) — the "
                        "whole-disc cross-check could not run. AccurateRip is the "
                        "primary proof and is unaffected.",
                        tool="CTDB (HTTP)",
                        detail=f"{url}\nHTTP {exc.code} {exc.reason}",
                        where="adapters.ctdb_client.CtdbHttpImpl.lookup",
                    )
                    raise CtdbLookupError(
                        f"CTDB rejected the request (HTTP {exc.code})"
                    ) from exc
                last_error = exc
                log.warning("CTDB attempt %d: HTTP %d", attempt + 1, exc.code)
                continue
            except OSError as exc:
                # URLError / DNS (gaierror) / connection / timeout are all
                # OSError subclasses — transient; retry.
                last_error = exc
                log.warning("CTDB attempt %d failed: %s", attempt + 1, exc)
                continue
            return parse_lookup_response(raw)
        # All attempts exhausted — craft a message that tells the user WHICH
        # failure it was (so "no network" reads differently from "server slow").
        reason = _describe_lookup_failure(last_error)
        diagnostics.warning(
            "ctdb.query_failed",
            f"the CTDB lookup failed after {len(_RETRY_BACKOFFS_S)} attempt(s): "
            f"{reason}",
            tool="CTDB (HTTP)",
            detail=f"{url}\nlast error: {type(last_error).__name__}: {last_error}",
            where="adapters.ctdb_client.CtdbHttpImpl.lookup",
        )
        raise CtdbLookupError(reason)


def _describe_lookup_failure(exc: Exception | None) -> str:
    """A user-facing reason for an exhausted CTDB lookup, by failure kind.

    Distinguishes "no network / can't resolve" from "server slow" from "server
    error" so the verdict note tells the user what actually broke — CTDB failing
    is never fatal (AccurateRip is the primary proof), but a clear reason helps.
    """
    attempts = len(_RETRY_BACKOFFS_S)
    if isinstance(exc, urllib.error.HTTPError):
        return f"CTDB server error (HTTP {exc.code}) after {attempts} tries"
    reason = getattr(exc, "reason", None)
    if isinstance(exc, socket.gaierror) or isinstance(reason, socket.gaierror):
        return "couldn't resolve db.cuetools.net — check your internet connection"
    if isinstance(exc, (TimeoutError, socket.timeout)) or isinstance(
        reason, (TimeoutError, socket.timeout)
    ):
        return f"CTDB server too slow to respond (timed out after {attempts} tries)"
    return f"couldn't reach the CTDB server ({exc})"


# --- Response parsing (pure; unit-tested against fixtures) ------------------


def _to_int(value: str | None, *, base: int = 10) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value, base)
    except ValueError:
        return None


_TRACK_CRC_TOKEN = re.compile(r"(?P<crc>[0-9A-Fa-f]{1,8})")


def parse_track_crcs(text: str | None) -> tuple[int, ...]:
    """An entry's ``trackcrcs`` attribute: one 32-bit hex CRC per track, or ``()``.

    ALL OR NOTHING. The list is lined up with our tracks by position, so one
    unreadable token must not be skipped: dropping it would slide every later
    CRC onto the wrong track and report a good track as differing (the parser
    before 2026-10-21 did exactly that). CUETools' ``DBEntry`` keeps the list
    only when it has one CRC per track; the length half of that rule is checked
    where the track count is known (``ctdb/matching.py``). Never raises.
    """
    if not text:
        return ()
    values: list[int] = []
    for token in text.split():
        if _TRACK_CRC_TOKEN.fullmatch(token) is None:
            return ()
        values.append(int(token, 16))
    return tuple(values)


def parse_lookup_response(raw: bytes) -> CtdbLookupResult:
    """Parse a CTDB `lookup2.php` XML body into a `CtdbLookupResult`.

    The live server returns a namespaced document
    (``<ctdb xmlns="http://db.cuetools.net/ns/mmd-1.0#"><entry …/></ctdb>``)
    whose entries carry ``crc32`` (hex), ``confidence``, ``npar``, ``id``,
    ``hasparity`` (a URL when present), and ``trackcrcs`` — confirmed against
    the real wire (2026-07-01). We match the ``entry`` tag ignoring its XML
    namespace and read those attribute names, with the older ``crc``/
    ``hasParity`` spellings as fallbacks. Robust to missing/extra attributes —
    unknown shapes yield no entries rather than raising.
    """
    try:
        root = ET.fromstring(raw)  # noqa: S314 — stdlib expat >= 2.4.1 refuses entity-expansion bombs and ElementTree never resolves external entities; defusedxml would be a new dependency
    except (ET.ParseError, LookupError, ValueError) as exc:
        # LookupError: a declaration naming an encoding Python lacks
        # (`encoding="x-bogus"`) raises it, not ParseError (found 2026-12-16, R209).
        raise CtdbLookupError(f"unparseable CTDB response: {exc}") from exc

    def _attr(el: ET.Element, *names: str) -> str | None:
        """First present, non-empty attribute among `names` (order matters)."""
        for name in names:
            value = el.get(name)
            if value:
                return value
        return None

    entries: list[CtdbEntry] = []
    # Match <entry> at any depth AND regardless of XML namespace: ET tags come
    # through as "{namespace}entry", so compare the local name. (The old
    # root.iter("entry") silently matched nothing on the namespaced real doc.)
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] != "entry":
            continue
        crc = _to_int(_attr(el, "crc32", "crc"), base=16)
        if crc is None:
            crc = _to_int(_attr(el, "crc32", "crc"))
        confidence = _to_int(el.get("confidence")) or 0
        npar = _to_int(el.get("npar")) or 0
        # `hasparity` is a URL (to the parity blob) when present — treat any
        # non-empty value as True; also accept the old boolean spelling.
        has_parity_raw = _attr(el, "hasparity", "hasParity") or ""
        has_parity = bool(has_parity_raw) and has_parity_raw.strip().lower() not in {
            "0",
            "false",
            "no",
        }
        track_crcs = parse_track_crcs(el.get("trackcrcs"))
        entries.append(
            CtdbEntry(
                crc=crc,
                confidence=confidence,
                track_crcs=track_crcs,
                npar=npar,
                has_parity=has_parity,
                entry_id=el.get("id") or "",
                parity_url=parity_url(has_parity_raw) if has_parity else "",
                syndrome=parse_syndrome(el.get("syndrome")),
                stride=_to_int(el.get("stride")) or 0,
            )
        )
    return CtdbLookupResult(entries=tuple(entries))
