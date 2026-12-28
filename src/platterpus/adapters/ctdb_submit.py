# SPDX-License-Identifier: GPL-3.0-only
"""The one place a CTDB submission could leave this machine, behind the closed gate.

**THE GATE IS CLOSED** (TASKS R43). :meth:`CtdbHttpSubmitter.submit` returns before
it builds a byte while ``ctdb/submission_gate.SUBMISSION_ALLOWED`` is ``False``;
that module says why, and what opens it (the owner's word after R43's acceptance).

**What it does once open**, as CUETools does (``gchudov/cuetools.net@f2ec33486c23:
CUETools.CTDB/CUEToolsDB.cs:310-335``): POST the submission to ``submit2.php``;
when the server answers ``parity needed`` with an ``npar``, POST again with the
whole syndrome record as ``parityfile`` at that ``npar`` (at most 16). The answer
is the server's XML (``submit2.php:23-46``, ``XML_Serializer`` with scalars as
attributes: ``<ctdb status="…" message="…" npar="…"/>``), parsed by
:func:`parse_submit_answer`, which never raises. Every refusal the server can give
is a ``status="error"`` with its sentence (``insufficient quality``, ``client is
not aware of recent entries``, ``already submitted``, ``unrecognized or virtual
drive``, ``crc32 mismatch`` and the others, ``submit2.php:109-190``), kept as the
server's own words (Critical rule 12).

**Behind an adapter** (Critical rule 1): the transport is an injected ``poster``;
the test suite replaces the default with one that refuses (``tests/conftest.py``),
so no test can reach CTDB even with the gate opened in-process to test the path.
Plain HTTP, as the lookup (``ctdb_client.CTDB_SCHEME`` says why). Runs on a worker
thread; never on the GUI thread.
"""

from __future__ import annotations

import logging
import urllib.request
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

from platterpus.adapters.ctdb_client import CTDB_HOST, CTDB_SCHEME, USER_AGENT
from platterpus.ctdb import submission_gate
from platterpus.ctdb.submission import Submission, multipart_body
from platterpus.ctdb.submission_gate import GATE_CLOSED, SETTING_OFF
from platterpus.ctdb.syndrome_parity import MAX_NPAR
from platterpus.diagnostics import bounded_chars

log = logging.getLogger(__name__)

SUBMIT_PATH: Final[str] = "/submit2.php"
SUBMIT_URL: Final[str] = f"{CTDB_SCHEME}://{CTDB_HOST}{SUBMIT_PATH}"

_TIMEOUT_S: Final[float] = 30.0
#: A submit answer is one short element; anything far larger is not one.
_MAX_ANSWER_BYTES: Final[int] = 64 * 1024

#: ``(url, body, headers) -> answer bytes``: the transport, injected in tests.
Poster = Callable[[str, bytes, Mapping[str, str]], bytes]


@dataclass(frozen=True)
class SubmitAnswer:
    """The server's answer: ``status`` (``success``, ``error``, ``parity needed``,
    or ``unreadable``), its ``message`` as sent, and the ``npar`` it asks for."""

    status: str
    message: str
    npar: int | None = None


@dataclass(frozen=True)
class SubmitOutcome:
    """What a submit call did: whether a POST left, the last answer, and why."""

    sent: bool
    answer: SubmitAnswer | None
    reason: str


def parse_submit_answer(raw: object) -> SubmitAnswer:
    """The server's answer, read; ``unreadable`` with the head of it otherwise.

    Version 2 answers are XML with the fields as attributes of the root; version 1
    answered plain text (``submit2.php:30,40,45``), read as the message. Never
    raises: the answer is external input.
    """
    if not isinstance(raw, (bytes, bytearray)):
        return SubmitAnswer("unreadable", "no answer")
    text = bytes(raw[:_MAX_ANSWER_BYTES])
    try:
        root = ET.fromstring(text)  # noqa: S314 — expat refuses entity bombs; no external entities
    except (ET.ParseError, LookupError, ValueError):
        head = bounded_chars(
            text.decode("utf-8", errors="replace").strip(), head=150, tail=100
        )
        if head == "parity needed":
            return SubmitAnswer("parity needed", head, 8)
        return SubmitAnswer("unreadable", head or "an empty answer")
    status = (root.get("status") or "").strip()
    message = bounded_chars((root.get("message") or "").strip(), head=300, tail=200)
    npar_text = (root.get("npar") or "").strip()
    npar = int(npar_text) if npar_text.isascii() and npar_text.isdigit() else None
    if npar is not None and not 1 <= npar <= MAX_NPAR:
        npar = None
    if status not in ("success", "error", "parity needed"):
        return SubmitAnswer("unreadable", message or f"status {status[:50]!r}", npar)
    return SubmitAnswer(status, message, npar)


def _default_poster(url: str, body: bytes, headers: Mapping[str, str]) -> bytes:
    request = urllib.request.Request(  # noqa: S310 — SUBMIT_URL, built from constants
        url, data=body, headers=dict(headers), method="POST"
    )
    with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as response:  # noqa: S310 — as above
        data: bytes = response.read(_MAX_ANSWER_BYTES + 1)
    return data


class CtdbSubmitter(ABC):
    """What a caller needs: submit one rip's submission, or be told why not."""

    @abstractmethod
    def submit(
        self,
        submission: Submission,
        *,
        setting_on: bool,
        with_parity: Callable[[int], Submission] | None = None,
    ) -> SubmitOutcome:
        """Send ``submission``; ``with_parity(npar)`` builds the second POST."""
        raise NotImplementedError


class CtdbHttpSubmitter(CtdbSubmitter):
    """The HTTP submitter. Returns at once while the gate is closed.

    The gate is read at call time from ``submission_gate`` (not copied at import),
    so a test that opens it in-process reaches the code it means to test.
    """

    def __init__(self, poster: Poster | None = None) -> None:
        self._poster = poster

    def _post(self, submission: Submission) -> SubmitOutcome:
        # The gate again, HERE, where the request is built and sent: `submit`
        # asks first, and this makes the one place that reaches the network
        # refuse on its own, whatever calls it (CLAUDE.md: check a precondition
        # where the thing happens, not only where it was scheduled).
        if not submission_gate.SUBMISSION_ALLOWED:
            return SubmitOutcome(False, None, GATE_CLOSED)
        try:
            body, content_type = multipart_body(submission)
        except ValueError as exc:
            return SubmitOutcome(False, None, f"not built: {exc}")
        headers = {"Content-Type": content_type, "User-Agent": USER_AGENT}
        poster = self._poster or _default_poster
        try:
            raw = poster(SUBMIT_URL, body, headers)
        except OSError as exc:
            return SubmitOutcome(False, None, f"CTDB could not be reached ({exc})")
        answer = parse_submit_answer(raw)
        log.info("CTDB answered a submission: %s, %s", answer.status, answer.message)
        return SubmitOutcome(True, answer, answer.message)

    def submit(
        self,
        submission: Submission,
        *,
        setting_on: bool,
        with_parity: Callable[[int], Submission] | None = None,
    ) -> SubmitOutcome:
        if not submission_gate.SUBMISSION_ALLOWED:
            return SubmitOutcome(False, None, GATE_CLOSED)
        if not setting_on:
            return SubmitOutcome(False, None, SETTING_OFF)
        first = self._post(submission)
        answer = first.answer
        if answer is None or answer.status != "parity needed" or with_parity is None:
            return first
        npar = min(MAX_NPAR, answer.npar or 8)
        try:
            second = with_parity(npar)
        except ValueError as exc:
            return SubmitOutcome(True, answer, f"parity needed, and not built: {exc}")
        return self._post(second)
