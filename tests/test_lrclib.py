# SPDX-License-Identifier: GPL-3.0-only
"""The LRCLIB adapter, its question and its reading of the answer (TASKS R352).

Every reply here is invented, and every lyric is invented text ("la la line
one"): no real song's words enter the repository (Critical rule 8). No test
reaches the network: each passes a fetcher, and ``tests/conftest.py`` replaces
the default one for any that does not.
"""

from __future__ import annotations

import email.message
import io
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

import pytest

from platterpus import __version__
from platterpus.adapters import lrclib
from platterpus.adapters.lrclib import (
    BUSY,
    FOUND,
    INSTRUMENTAL,
    NETWORK,
    NO_LYRICS,
    NOT_ASKED,
    NOT_EXACT,
    NOT_FOUND,
    REFUSED,
    REJECTED,
    UNREADABLE,
    ask,
    ask_in_turn,
    probe,
)
from platterpus.adapters.lrclib import _default_fetcher as _REAL_FETCHER
from platterpus.adapters.lrclib_query import (
    GET_URL,
    LyricsQuery,
    build_get_url,
    match_problem,
    query_problem,
    same_name,
)
from platterpus.parsers.lrclib_reply import (
    MAX_LYRICS_BYTES,
    LyricsRecord,
    parse_error,
    parse_record,
)

QUERY = LyricsQuery(
    title="Song of Nothing",
    artist="The Testers",
    album="Invented Album",
    duration_s=201.4,
)


def _record(**overrides: object) -> bytes:
    """An invented ``/api/get`` record for :data:`QUERY`, as LRCLIB shapes one."""
    record: dict[str, object] = {
        "id": 12345,
        "name": "Song of Nothing",
        "trackName": "Song of Nothing",
        "artistName": "The Testers",
        "albumName": "Invented Album",
        "duration": 201,
        "instrumental": False,
        "hasWordSync": False,
        "plainLyrics": "la la line one\nla la line two\n",
        "syncedLyrics": "[00:01.00] la la line one\n[00:02.50] la la line two\n",
        "lyricsfile": "version: '1.0'\n",
    }
    record.update(overrides)
    return json.dumps(record).encode("utf-8")


def _answering(body: bytes, seen: list[str] | None = None) -> Callable[[str], bytes]:
    def fetch(url: str) -> bytes:
        if seen is not None:
            seen.append(url)
        return body

    return fetch


def _http_error(
    code: int, body: bytes = b"", headers: dict[str, str] | None = None
) -> urllib.error.HTTPError:
    message = email.message.Message()
    for key, value in (headers or {}).items():
        message[key] = value
    return urllib.error.HTTPError(GET_URL, code, "error", message, io.BytesIO(body))


def _raising(
    exc: BaseException, seen: list[str] | None = None
) -> Callable[[str], bytes]:
    def fetch(url: str) -> bytes:
        if seen is not None:
            seen.append(url)
        raise exc

    return fetch


# --- the question ---------------------------------------------------------------


def test_the_question_carries_all_four_fields_and_whole_seconds() -> None:
    url = build_get_url(QUERY)
    assert url.startswith(GET_URL + "?")
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert params == {
        "track_name": ["Song of Nothing"],
        "artist_name": ["The Testers"],
        "album_name": ["Invented Album"],
        "duration": ["201"],
    }


def test_a_name_with_url_characters_cannot_change_the_request() -> None:
    query = LyricsQuery("a&duration=9", "b?c#d", "e/f", 100.0)
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(build_get_url(query)).query)
    assert params["track_name"] == ["a&duration=9"]
    assert params["duration"] == ["100"]
    assert params["artist_name"] == ["b?c#d"]


@pytest.mark.parametrize(
    ("fields", "words"),
    [
        (("", "A", "B", 100.0), "no title"),
        (("T", "  ", "B", 100.0), "no artist"),
        (("T", "A", "", 100.0), "no album"),
        (("T", "A", "B", 0.4), "outside"),
        (("T", "A", "B", 3600.5), "outside"),
        (("T", "A", "B", True), "outside"),  # a bool is not a length
        (("T" * 501, "A", "B", 100.0), "over 500"),
    ],
)
def test_a_question_that_cannot_be_exact_is_refused_before_any_request(
    fields: tuple[str, str, str, float], words: str
) -> None:
    query = LyricsQuery(*fields)
    assert words in query_problem(query)
    with pytest.raises(ValueError, match=words):
        build_get_url(query)
    seen: list[str] = []
    answer = ask(query, _answering(_record(), seen))
    assert answer.outcome == REFUSED and not seen


def test_the_length_range_is_lrclibs_own() -> None:
    assert query_problem(LyricsQuery("T", "A", "B", 1.0)) == ""
    assert query_problem(LyricsQuery("T", "A", "B", 3600.0)) == ""


# --- an exact match -------------------------------------------------------------


def test_names_are_the_same_whatever_their_case_spacing_or_unicode_form() -> None:
    assert same_name("The  Testers ", "the testers")
    assert same_name("Café", "Café")  # NFC and NFD of one name
    assert not same_name("Song and Dance", "Song & Dance")
    assert not same_name("Song", "Song (Live)")
    assert not same_name("", "")  # nothing is never a match


def test_a_record_for_another_album_is_not_an_exact_match() -> None:
    record = parse_record(_record(albumName="Some Compilation"))
    assert "album" in match_problem(QUERY, record)


@pytest.mark.parametrize(
    ("seconds", "exact"), [(203.4, True), (199.4, True), (203.5, False), (199.3, False)]
)
def test_the_length_may_differ_by_lrclibs_two_seconds_and_no_more(
    seconds: float, exact: bool
) -> None:
    record = parse_record(_record(duration=seconds))
    assert (match_problem(QUERY, record) == "") is exact


def test_a_record_with_no_length_is_not_an_exact_match() -> None:
    record = parse_record(_record(duration=None))
    assert "no length" in match_problem(QUERY, record)


# --- one question, every answer ---------------------------------------------------


def test_an_exact_match_carries_both_texts_screened() -> None:
    body = _record(
        plainLyrics="la la line one\r\nla la\x00 line two\r\n",
        syncedLyrics="[00:01.00] la la line one\r[00:02.00] la la line two",
    )
    answer = ask(QUERY, _answering(body))
    assert answer.outcome == FOUND and answer.found
    assert answer.plain == "la la line one\nla la line two"
    assert answer.synced == "[00:01.00] la la line one\n[00:02.00] la la line two"
    assert answer.record_id == 12345


def test_a_best_match_that_is_not_exact_carries_no_words() -> None:
    answer = ask(QUERY, _answering(_record(artistName="Someone Else")))
    assert answer.outcome == NOT_EXACT and not answer.found
    assert answer.plain == "" and answer.synced == ""
    assert "Someone Else" in answer.detail


def test_an_instrumental_record_writes_nothing() -> None:
    body = _record(instrumental=True, plainLyrics=None, syncedLyrics=None)
    answer = ask(QUERY, _answering(body))
    assert answer.outcome == INSTRUMENTAL and not answer.plain


def test_a_record_with_no_words_is_said_as_such() -> None:
    answer = ask(QUERY, _answering(_record(plainLyrics="", syncedLyrics=None)))
    assert answer.outcome == NO_LYRICS


def test_only_timed_text_is_still_a_match() -> None:
    answer = ask(QUERY, _answering(_record(plainLyrics=None)))
    assert answer.found and answer.plain == "" and answer.synced


def test_an_oversized_value_is_dropped_whole_not_cut() -> None:
    huge = "la " * (MAX_LYRICS_BYTES // 3 + 10)
    answer = ask(QUERY, _answering(_record(plainLyrics=huge, syncedLyrics=None)))
    assert answer.outcome == NO_LYRICS
    assert "over the" in answer.detail


def test_a_404_is_lrclibs_answer_with_its_own_words() -> None:
    body = json.dumps(
        {
            "message": "Failed to find specified track",
            "name": "TrackNotFound",
            "statusCode": 404,
        }
    ).encode()
    answer = ask(QUERY, _raising(_http_error(404, body)))
    assert answer.outcome == NOT_FOUND
    assert "TrackNotFound: Failed to find specified track" in answer.detail


def test_a_plain_text_refusal_is_quoted() -> None:
    body = b"Failed to deserialize query string: missing field `artist_name`\n"
    answer = ask(QUERY, _raising(_http_error(400, body)))
    assert answer.outcome == REJECTED
    assert "HTTP 400" in answer.detail and "missing field" in answer.detail


@pytest.mark.parametrize("code", [429, 503])
def test_busy_carries_the_wait_lrclib_asked_for(code: int) -> None:
    answer = ask(QUERY, _raising(_http_error(code, b"", {"Retry-After": "3"})))
    assert answer.outcome == BUSY and answer.retry_after_s == 3.0


def test_a_retry_after_that_is_not_seconds_is_no_wait() -> None:
    error = _http_error(429, b"", {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"})
    assert ask(QUERY, _raising(error)).retry_after_s is None


def test_no_network_is_not_an_answer_about_the_track() -> None:
    answer = ask(QUERY, _raising(urllib.error.URLError("no route")))
    assert answer.outcome == NETWORK and "could not be reached" in answer.detail


def test_a_reply_cut_off_mid_body_is_a_network_failure_not_a_crash() -> None:
    """``http.client.IncompleteRead`` is not an ``OSError``; it must not escape."""
    import http.client

    answer = ask(QUERY, _raising(http.client.IncompleteRead(b"{")))
    assert answer.outcome == NETWORK and "IncompleteRead" in answer.detail
    assert probe(_raising(http.client.IncompleteRead(b"")))[0] is False


@pytest.mark.parametrize("body", [b"<html>busy</html>", b"[1, 2]", b"\xff\xfe", b""])
def test_an_answer_that_is_not_a_record_is_unreadable(body: bytes) -> None:
    assert ask(QUERY, _answering(body)).outcome == UNREADABLE


def test_an_answer_over_the_cap_is_not_read() -> None:
    body = b" " * (lrclib.MAX_REPLY_BYTES + 1)
    answer = ask(QUERY, _answering(body))
    assert answer.outcome == UNREADABLE and "over" in answer.detail


# --- asking in turn, as LRCLIB asks ---------------------------------------------


def _queries(n: int) -> list[LyricsQuery]:
    return [
        LyricsQuery(f"Song {i}", "The Testers", "Invented Album", 100.0 + i)
        for i in range(n)
    ]


def test_requests_go_one_at_a_time_with_a_pause_between(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lrclib, "DELAY_BETWEEN_REQUESTS_S", 0.3)
    slept: list[float] = []
    seen: list[str] = []
    answers = ask_in_turn(
        _queries(3), fetcher=_raising(_http_error(404), seen), sleeper=slept.append
    )
    assert [a.outcome for a in answers] == [NOT_FOUND] * 3
    assert len(seen) == 3
    assert slept == [0.3, 0.3]  # between requests, not before the first


def test_no_network_stops_the_asking_for_the_rest() -> None:
    seen: list[str] = []
    answers = ask_in_turn(
        _queries(4), fetcher=_raising(OSError("down"), seen), sleeper=lambda _s: None
    )
    assert [a.outcome for a in answers] == [NETWORK, NOT_ASKED, NOT_ASKED, NOT_ASKED]
    assert len(seen) == 1
    assert "could not be reached" in answers[1].detail


def test_a_short_wait_is_waited_out_with_jitter_then_asked_once_more() -> None:
    calls: list[str] = []

    def fetch(url: str) -> bytes:
        calls.append(url)
        if len(calls) == 1:
            raise _http_error(429, b"", {"Retry-After": "2"})
        return _record()

    slept: list[float] = []
    answers = ask_in_turn(
        [QUERY], fetcher=fetch, sleeper=slept.append, jitter=lambda: 1.0
    )
    assert [a.outcome for a in answers] == [FOUND]
    assert len(calls) == 2 and calls[0] == calls[1]
    assert slept == [pytest.approx(2.0 * 1.3)]  # the wait, never less, plus 30 %


def test_a_long_wait_ends_the_asking_without_asking_sooner() -> None:
    seen: list[str] = []
    error = _http_error(429, b"", {"Retry-After": "60"})
    slept: list[float] = []
    answers = ask_in_turn(
        _queries(3), fetcher=_raising(error, seen), sleeper=slept.append
    )
    assert [a.outcome for a in answers] == [BUSY, NOT_ASKED, NOT_ASKED]
    assert len(seen) == 1 and slept == []
    assert "asked us to wait" in answers[2].detail


def test_busy_twice_ends_the_asking() -> None:
    seen: list[str] = []
    error = _http_error(503, b"", {"Retry-After": "1"})
    answers = ask_in_turn(
        _queries(2),
        fetcher=_raising(error, seen),
        sleeper=lambda _s: None,
        jitter=lambda: 0.0,
    )
    assert [a.outcome for a in answers] == [BUSY, NOT_ASKED]
    assert len(seen) == 2  # the first and its one retry


# --- the real fetcher, with the network replaced ---------------------------------


def test_the_fetcher_names_platterpus_its_version_and_home_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[urllib.request.Request] = []

    class _Response(io.BytesIO):
        def __enter__(self) -> _Response:
            return self

        def __exit__(self, *_args: object) -> None:
            self.close()

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> _Response:
        sent.append(request)
        assert timeout > 0
        return _Response(_record())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    url = build_get_url(QUERY)
    assert _REAL_FETCHER(url) == _record()
    agent = sent[0].get_header("User-agent")
    assert agent == lrclib.USER_AGENT
    assert "Platterpus" in agent and __version__ in agent
    assert "https://github.com/rmccann-hub/Platterpus" in agent
    assert sent[0].full_url == url


def test_the_default_fetcher_in_tests_never_reaches_the_network(
    lrclib_requests: list[str],
) -> None:
    answer = ask(QUERY)
    assert answer.outcome == NETWORK
    assert lrclib_requests == [build_get_url(QUERY)]


# --- --doctor's reachability probe ------------------------------------------------


def test_the_probe_counts_any_http_answer_as_reachable() -> None:
    assert probe(_answering(b"<html></html>"))[0] is True
    assert probe(_raising(_http_error(500)))[0] is True
    reached, detail = probe(_raising(OSError("no route to host")))
    assert reached is False and "no route" in detail


# --- the parser, by example (its never-raises property is in test_parsers_property) -


def test_a_record_reads_every_field_it_uses() -> None:
    record = parse_record(_record())
    assert record == LyricsRecord(
        readable=True,
        record_id=12345,
        track_name="Song of Nothing",
        artist_name="The Testers",
        album_name="Invented Album",
        duration_s=201.0,
        instrumental=False,
        plain_lyrics="la la line one\nla la line two",
        synced_lyrics="[00:01.00] la la line one\n[00:02.50] la la line two",
    )


@pytest.mark.parametrize(
    "body",
    [
        b'{"duration": NaN}',
        b'{"duration": Infinity}',
        b'{"duration": ' + b"9" * 400 + b"}",
        b'{"duration": true}',
        b'{"duration": -5}',
    ],
)
def test_a_length_that_is_not_a_finite_number_is_none(body: bytes) -> None:
    record = parse_record(body)
    assert record.duration_s is None


def test_a_reply_nested_too_deep_is_unreadable_not_a_crash() -> None:
    """Unreadable, with the reason said, and no exception. Which exception the
    JSON reader raises inside is the interpreter's: 3.12 and 3.13 raise
    RecursionError on this input and 3.14 a JSONDecodeError (CI, 2026-12-16), so
    the test holds the outcome, not the exception's name."""
    record = parse_record(b"[" * 100_000)
    assert not record.readable
    assert "RecursionError" in record.problem or "JSONDecodeError" in record.problem, (
        record.problem
    )


def test_a_value_that_is_not_text_is_dropped() -> None:
    record = parse_record(_record(plainLyrics=["la"], trackName=7, id="12"))
    assert (
        record.plain_lyrics == ""
        and record.track_name == ""
        and record.record_id is None
    )


def test_an_error_body_gives_lrclibs_name_and_message() -> None:
    words = parse_error(
        b'{"name": "ValidationError", "message": "duration: must be between 1 and 3600"}'
    )
    assert (words.name, words.message) == (
        "ValidationError",
        "duration: must be between 1 and 3600",
    )
    assert parse_error(b"\n\nplain words\nmore").message == "plain words"
