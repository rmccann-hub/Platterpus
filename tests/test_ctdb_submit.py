"""The CTDB sender: unreachable while the gate is closed, and the gate is pinned closed.

TASKS R43. **Never send anything to the real CTDB server, in development or in
tests.** The sender's default transport is replaced for every test by one that
refuses (``tests/conftest.py``'s ``ctdb_submissions``); the tests that exercise
the code behind the gate open it in-process and hand it a fake transport.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus.adapters import ctdb_submit
from platterpus.adapters.ctdb_submit import (
    SUBMIT_URL,
    CtdbHttpSubmitter,
    parse_submit_answer,
)
from platterpus.ctdb import submission_gate
from platterpus.ctdb.submission import Submission
from platterpus.ctdb.submission_gate import GATE_CLOSED, SETTING_OFF

_ROOT: Final[Path] = Path(__file__).resolve().parents[1]


def _submission(parity_file: bytes | None = None, npar: int = 16) -> Submission:
    return Submission(
        toc="0:14487:268707",
        crc32=0x5092E94B,
        track_crcs=(0x71D6992B, 0x6C1A3870),
        syndromes=tuple(range(1, npar + 1)),
        max_id=32115,
        quality=100,
        user_id="B" * 43,
        confirm_id="32115",
        parity_file=parity_file,
    )


class _Poster:
    """A transport that answers from a script and records what it was handed."""

    def __init__(self, *answers: bytes) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, bytes, dict[str, str]]] = []

    def __call__(self, url: str, body: bytes, headers: object) -> bytes:
        self.calls.append((url, body, dict(headers)))  # type: ignore[call-overload]  # a Mapping[str, str]
        return self.answers.pop(0)


# --- THE GATE ------------------------------------------------------------------------


def test_the_gate_is_closed_and_opens_only_on_the_owners_word() -> None:
    """THE PIN. ``SUBMISSION_ALLOWED`` changes only on the owner's word, after the
    acceptance TASKS R43 records: the dry run equal to CTDB's entry 32115, the
    damaged disc refused, two Full acceptance runs identical, then one real confirmation the
    owner asks for. This test changes in that commit and no other."""
    assert submission_gate.SUBMISSION_ALLOWED is False
    source = (_ROOT / "src/platterpus/ctdb/submission_gate.py").read_text(
        encoding="utf-8"
    )
    assert re.search(
        r"^SUBMISSION_ALLOWED: Final\[bool\] = False$", source, re.MULTILINE
    )


def test_a_closed_gate_sends_nothing_even_with_the_setting_on() -> None:
    poster = _Poster()
    outcome = CtdbHttpSubmitter(poster).submit(_submission(), setting_on=True)
    assert (outcome.sent, outcome.answer, outcome.reason) == (False, None, GATE_CLOSED)
    assert poster.calls == []


def test_the_one_place_that_sends_refuses_on_its_own_while_the_gate_is_shut() -> None:
    """The gate is asked again where the request is built and sent (`_post`),
    so a caller that skips `submit` (none today) still reaches nothing."""
    poster = _Poster()
    outcome = CtdbHttpSubmitter(poster)._post(_submission())
    assert (outcome.sent, outcome.reason) == (False, GATE_CLOSED)
    assert poster.calls == []


def test_the_suites_own_transport_refuses_even_with_the_gate_open(
    monkeypatch: pytest.MonkeyPatch, ctdb_submissions: list[str]
) -> None:
    """The belt beside the braces: no poster passed, gate opened in-process, and
    still nothing leaves, because the default transport is the suite's refusal."""
    monkeypatch.setattr(submission_gate, "SUBMISSION_ALLOWED", True)
    outcome = CtdbHttpSubmitter().submit(_submission(), setting_on=True)
    assert not outcome.sent and "could not be reached" in outcome.reason
    assert ctdb_submissions == [SUBMIT_URL]


# --- behind the gate (opened in-process, fake transport) ----------------------------


@pytest.fixture()
def gate_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(submission_gate, "SUBMISSION_ALLOWED", True)


@pytest.mark.usefixtures("gate_open")
def test_the_setting_off_sends_nothing() -> None:
    poster = _Poster()
    outcome = CtdbHttpSubmitter(poster).submit(_submission(), setting_on=False)
    assert (outcome.sent, outcome.reason) == (False, SETTING_OFF)
    assert poster.calls == []


@pytest.mark.usefixtures("gate_open")
def test_one_post_to_submit2_with_the_body_and_its_type() -> None:
    answer = b'<ctdb status="success" message="rbv6 has been confirmed"/>'
    poster = _Poster(answer)
    outcome = CtdbHttpSubmitter(poster).submit(_submission(), setting_on=True)
    assert outcome.sent and outcome.answer is not None
    assert (outcome.answer.status, outcome.reason) == (
        "success",
        "rbv6 has been confirmed",
    )
    ((url, body, headers),) = poster.calls
    assert url == SUBMIT_URL == "http://db.cuetools.net/submit2.php"
    assert headers["Content-Type"].startswith(
        "multipart/form-data; boundary=----------"
    )
    assert headers["User-Agent"].startswith("platterpus/")
    assert b'name="confirmid"\r\n\r\n32115\r\n' in body


@pytest.mark.usefixtures("gate_open")
def test_parity_needed_is_answered_by_a_second_post_with_the_record() -> None:
    """``CUEToolsDB.cs:322-326``: ``if (resp.ParityNeeded)`` submit again with the
    file, at ``Math.Min(maxNpar, resp.npar)``."""
    record = bytes(8 * 11760 * 2)
    poster = _Poster(
        b'<ctdb status="parity needed" message="parity needed" npar="8"/>',
        b'<ctdb status="success" message="has been uploaded"/>',
    )
    asked: list[int] = []

    def with_parity(npar: int) -> Submission:
        asked.append(npar)
        return _submission(parity_file=record, npar=npar)

    outcome = CtdbHttpSubmitter(poster).submit(
        _submission(), setting_on=True, with_parity=with_parity
    )
    assert asked == [8]
    assert len(poster.calls) == 2
    assert b'filename="data.bin"' in poster.calls[1][1]
    assert outcome.answer is not None and outcome.answer.status == "success"


@pytest.mark.usefixtures("gate_open")
def test_a_submission_that_breaks_the_contract_is_never_posted() -> None:
    poster = _Poster()
    bad = Submission(
        toc="nonsense", crc32=0, track_crcs=(0,), syndromes=(0,) * 16,
        max_id=0, quality=100, user_id="B" * 43,
    )  # fmt: skip
    outcome = CtdbHttpSubmitter(poster).submit(bad, setting_on=True)
    assert not outcome.sent and outcome.reason.startswith("not built: ")
    assert poster.calls == []


# --- the server's answer --------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "status", "message", "npar"),
    [
        (b'<ctdb status="error" message="already submitted"/>', "error", "already submitted", None),
        (
            b'<?xml version="1.0"?><ctdb xmlns="http://db.cuetools.net/ns/mmd-1.0#" '
            b'status="parity needed" message="parity needed" npar="16"/>',
            "parity needed", "parity needed", 16,
        ),
        (b"parity needed", "parity needed", "parity needed", 8),
        (b"Invalid arguments", "unreadable", "Invalid arguments", None),
        (b'<ctdb status="odd" message="x"/>', "unreadable", "x", None),
        (b'<ctdb status="success" message="ok" npar="99"/>', "success", "ok", None),
        (b"", "unreadable", "an empty answer", None),
    ],
)  # fmt: skip
def test_each_answer_shape_is_read_in_the_servers_own_words(
    raw: bytes, status: str, message: str, npar: int | None
) -> None:
    answer = parse_submit_answer(raw)
    assert (answer.status, answer.message, answer.npar) == (status, message, npar)


@given(st.binary(max_size=400))
def test_the_answer_reader_never_raises(raw: bytes) -> None:
    answer = parse_submit_answer(raw)
    assert answer.status in {"success", "error", "parity needed", "unreadable"}


def test_the_answer_reader_takes_anything() -> None:
    assert parse_submit_answer(None).status == "unreadable"
    assert ctdb_submit.parse_submit_answer("text").status == "unreadable"
