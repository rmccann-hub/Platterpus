"""A cover whose connection failed is asked for again (TASKS R425).

``adapters/cover_retry.py`` decides whether, when and how often; the archive's own
fetcher and ``apply_cover_art`` use it; the finished rip passes it in. No test here
touches the network or waits: the clock is a fake, and the answers are scripted.
"""

from __future__ import annotations

import email.message
import http.client
import io
import json
import logging
import socket
import ssl
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import stop_window_threads
from hypothesis import given
from hypothesis import strategies as st
from PySide6.QtWidgets import QApplication
from test_ui_main_window import _make_window

from platterpus import diagnostics
from platterpus.adapters import cover_art, cover_retry
from platterpus.adapters.cover_retry import CoverRetry
from platterpus.config import Config
from platterpus.rip_report import build_report
from platterpus.ui.main_window import MainWindow
from platterpus.workers import ctdb_worker, flac_verify_worker

_URL = "https://coverartarchive.org/release/12345678/front"
_JPEG = b"\xff\xd8\xff\xe0" + b"x" * 60
_REAL_WAITS = (2.0, 8.0)


def _status(code: int, retry_after: str | None = None) -> urllib.error.HTTPError:
    """What urllib raises for that HTTP status, with real headers."""
    headers = email.message.Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError(_URL, code, "status", headers, None)


def _wrong_certificate() -> urllib.error.URLError:
    """The failure of the owner's run: a certificate for another name."""
    return urllib.error.URLError(
        ssl.SSLCertVerificationError(1, "certificate verify failed: Hostname mismatch")
    )


class _Clock:
    """Time that passes only when a wait or a scripted request says so."""

    def __init__(self) -> None:
        self.now = 100.0
        self.waits: list[float] = []

    def __call__(self) -> float:
        return self.now

    def wait(self, seconds: float) -> bool:
        self.waits.append(seconds)
        self.now += seconds
        return False


class _Archive:
    """Gives the scripted answers in turn: an exception is raised, bytes returned."""

    def __init__(
        self,
        *answers: Exception | bytes,
        clock: _Clock | None = None,
        takes_s: float = 0.0,
    ) -> None:
        self._answers = list(answers)
        self._clock = clock
        self._takes_s = takes_s
        self.limits: list[float | None] = []
        self.urls: list[str] = []

    def __call__(self, url: str, limit_s: float | None = None) -> bytes:
        self.urls.append(url)
        self.limits.append(limit_s)
        if self._clock is not None:
            self._clock.now += self._takes_s
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    """A fake clock, and the real waits, which conftest sets to zero for the suite."""
    monkeypatch.setattr(cover_retry, "WAITS_S", _REAL_WAITS)
    return _Clock()


@pytest.fixture
def make_window(qapp: QApplication) -> Iterator[Callable[..., MainWindow]]:
    """Windows made by the test, their threads joined before the next test."""
    created: list[MainWindow] = []

    def factory(**settings: object) -> MainWindow:
        window = _make_window(qapp, config=Config(host_setup_prompted=True, **settings))
        created.append(window)
        return window

    yield factory
    for window in created:
        stop_window_threads(window)
        window.deleteLater()


def _retry(clock: _Clock) -> CoverRetry:
    return CoverRetry(clock=clock, wait=clock.wait)


# --- what is asked again ------------------------------------------------------


#: What each named failure really raises, built when the test asks for it.
_FAILURES: dict[str, Callable[[], Exception]] = {
    "reset": lambda: ConnectionResetError(104, "Connection reset by peer"),
    "disconnected": lambda: http.client.RemoteDisconnected("closed connection"),
    "cut short": lambda: http.client.IncompleteRead(b"x", 9),
    "timeout": lambda: TimeoutError("timed out"),
    "no name": lambda: urllib.error.URLError(socket.gaierror(-3, "Temporary failure")),
    "wrong certificate": _wrong_certificate,
    "bare certificate": lambda: ssl.SSLCertVerificationError(1, "verify failed"),
    "bad address": lambda: http.client.InvalidURL("URL can't contain spaces"),
    "no scheme": lambda: ValueError("unknown url type"),
}


def _failure(what: str | int) -> Exception:
    """The exception for a name above, or for an HTTP status."""
    return _status(what) if isinstance(what, int) else _FAILURES[what]()


@pytest.mark.parametrize(
    "what",
    [
        "reset",
        "disconnected",
        "cut short",
        "timeout",
        "no name",
        "wrong certificate",
        "bare certificate",
        408,
        425,
        429,
        500,
        502,
        503,
        504,
    ],
)
def test_a_failed_connection_is_asked_again(clock: _Clock, what: str | int) -> None:
    archive = _Archive(_failure(what), _JPEG)
    retry = _retry(clock)

    assert retry.fetch(archive, _URL) == _JPEG

    assert archive.urls == [_URL, _URL]
    assert clock.waits == [2.0]
    record = retry.last()
    assert record is not None
    assert (record.tries, record.fetched, len(record.errors)) == (2, True, 1)


@pytest.mark.parametrize(
    "what", [400, 401, 403, 404, 405, 410, 451, 501, "bad address", "no scheme"]
)
def test_an_answer_that_will_not_change_is_not_asked_again(
    clock: _Clock, what: str | int
) -> None:
    answer = _failure(what)
    archive = _Archive(answer, _JPEG)
    retry = _retry(clock)

    with pytest.raises(type(answer)) as raised:
        retry.fetch(archive, _URL)

    assert raised.value is answer, "the caller reads 404 off this very exception"
    assert archive.urls == [_URL]
    assert clock.waits == []


def test_three_tries_then_the_last_failure_is_raised(clock: _Clock) -> None:
    last = ConnectionResetError("third")
    archive = _Archive(ConnectionResetError("first"), TimeoutError("second"), last)
    retry = _retry(clock)

    with pytest.raises(ConnectionResetError) as raised:
        retry.fetch(archive, _URL)

    assert raised.value is last
    assert clock.waits == [2.0, 8.0]
    record = retry.last()
    assert record is not None
    assert record.tries == 3 and not record.fetched and record.stopped == ""
    assert [e.split(": ")[1] for e in record.errors] == ["first", "second", "third"]


# --- how long -----------------------------------------------------------------


def test_the_first_request_keeps_its_time_and_a_repeat_gets_what_is_left(
    clock: _Clock,
) -> None:
    archive = _Archive(
        TimeoutError("1"), TimeoutError("2"), _JPEG, clock=clock, takes_s=4.0
    )
    _retry(clock).fetch(archive, _URL)
    # 20 less the 2 s wait; then less the 4 s that repeat took and the 8 s wait.
    assert archive.limits == [None, 18.0, 6.0]


def test_one_allowance_covers_every_picture_of_a_rip(clock: _Clock) -> None:
    """Sixty booklet pages on a dead line must not each wait their ten seconds."""
    retry = _retry(clock)
    pages = 60
    for _ in range(pages):
        with pytest.raises(OSError):
            retry.fetch(_Archive(*[OSError("down")] * 3), _URL)

    assert sum(clock.waits) <= cover_retry.RETRY_BUDGET_S
    assert len(retry.records) == pages
    last = retry.last()
    assert last is not None and last.tries == 1
    assert "used up" in last.stopped


def test_the_checks_that_wait_for_the_cover_outlast_it() -> None:
    """Both start reading the FLACs after this long, even mid-embed."""
    worst = cover_art._TIMEOUT_S + cover_retry.RETRY_BUDGET_S
    settle = min(ctdb_worker._SETTLE_TIMEOUT_S, flac_verify_worker._SETTLE_TIMEOUT_S)
    assert worst <= settle - 5.0


@pytest.mark.parametrize(
    ("header", "waited"),
    [("5", 5.0), ("0", 2.0), ("nonsense", 2.0)],
)
def test_retry_after_is_obeyed_when_it_is_longer_than_our_wait(
    clock: _Clock, header: str, waited: float
) -> None:
    _retry(clock).fetch(_Archive(_status(503, header), _JPEG), _URL)
    assert clock.waits == [waited]


def test_a_retry_after_we_cannot_wait_out_ends_the_asking(clock: _Clock) -> None:
    archive = _Archive(_status(429, "120"), _JPEG)
    retry = _retry(clock)
    with pytest.raises(urllib.error.HTTPError):
        retry.fetch(archive, _URL)
    assert archive.urls == [_URL] and clock.waits == []
    record = retry.last()
    assert record is not None
    assert record.stopped == "the server asked us to wait 120 seconds"


def test_retry_after_reads_seconds_and_dates() -> None:
    now = datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)
    read = cover_retry.retry_after_s
    assert read("7", now) == 7.0
    assert read(" 7\t", now) == 7.0
    assert read("Thu, 24 Dec 2026 12:00:30 GMT", now) == 30.0
    assert read("Thu, 24 Dec 2026 12:00:30 -0000", now) == 30.0
    assert read("Thu, 24 Dec 2026 11:00:00 GMT", now) == 0.0
    assert read(None, now) is None
    assert read("-5", now) is None
    assert read("", now) is None


@given(st.one_of(st.text(), st.none(), st.integers(), st.binary()))
def test_retry_after_never_raises(value: object) -> None:
    answer = cover_retry.retry_after_s(value)
    assert answer is None or answer >= 0.0


# --- stopping -----------------------------------------------------------------


def test_closing_the_app_ends_the_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real event on a real thread: a wait of a minute ends when it is set."""
    monkeypatch.setattr(cover_retry, "WAITS_S", (15.0,))
    stop = threading.Event()
    retry = CoverRetry(stop)
    archive = _Archive(OSError("down"), _JPEG)
    failed: list[BaseException] = []

    def job() -> None:
        try:
            retry.fetch(archive, _URL)
        except OSError as exc:
            failed.append(exc)

    thread = threading.Thread(target=job, daemon=True)
    thread.start()
    stop.set()
    thread.join(timeout=5.0)

    assert not thread.is_alive(), "still waiting after being told to stop"
    assert len(failed) == 1 and archive.urls == [_URL]
    record = retry.last()
    assert record is not None and record.stopped == "Platterpus was closing"


def test_closing_the_window_tells_the_cover_fetch_to_stop(
    make_window: Callable[..., MainWindow],
) -> None:
    window = make_window()
    assert not window._cover_fetch_stop.is_set()
    window.close()
    assert window._cover_fetch_stop.is_set()


# --- the archive's own fetcher ------------------------------------------------


class _Socket:
    """The one method ``http.client.HTTPResponse`` calls on a socket."""

    def __init__(self, sent: bytes) -> None:
        self._sent = sent

    def makefile(self, mode: str) -> io.BufferedReader:
        assert mode == "rb"
        return io.BufferedReader(io.BytesIO(self._sent))  # type: ignore[arg-type]  # a BytesIO is raw enough to read


def _serve(monkeypatch: pytest.MonkeyPatch, sent: bytes) -> list[float]:
    """Make urlopen answer with ``sent``, parsed by the real response class.

    It takes the address and the timeout only: a try that passed a TLS context of
    its own, the way to turn certificate checking off, would fail here.
    """
    timeouts: list[float] = []

    def urlopen(
        request: urllib.request.Request, *, timeout: float
    ) -> http.client.HTTPResponse:
        assert request.full_url.startswith("https://")
        timeouts.append(timeout)
        response = http.client.HTTPResponse(_Socket(sent))  # type: ignore[arg-type]  # the one method it uses
        response.begin()
        return response

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return timeouts


# conftest replaces the name on the module; this is the real one.
_FETCH = cover_art._default_fetcher


def test_a_picture_cut_short_is_a_failure_not_a_picture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """http.client returns what arrived and says nothing; half a JPEG has a whole
    JPEG's first bytes, so it used to be embedded."""
    head = b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n"
    _serve(monkeypatch, head + _JPEG)
    assert cover_art.image_extension(_JPEG) == ".jpg"
    with pytest.raises(http.client.IncompleteRead) as raised:
        _FETCH(_URL)
    assert cover_retry.worth_another_try(raised.value)


@pytest.mark.parametrize("says_its_length", [True, False])
def test_a_whole_picture_is_returned(
    monkeypatch: pytest.MonkeyPatch, says_its_length: bool
) -> None:
    """Without a length, the end of the connection is the end of the picture."""
    length = b"Content-Length: %d\r\n" % len(_JPEG) if says_its_length else b""
    timeouts = _serve(monkeypatch, b"HTTP/1.1 200 OK\r\n" + length + b"\r\n" + _JPEG)
    assert _FETCH(_URL) == _JPEG
    assert _FETCH(_URL, 7.0) == _JPEG
    assert timeouts == [cover_art._TIMEOUT_S, 7.0]


def test_an_oversized_picture_is_still_read_one_byte_past_the_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cover_art, "_MAX_BYTES", 40)
    head = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(_JPEG)
    _serve(monkeypatch, head + _JPEG)
    assert len(_FETCH(_URL)) == 41


def test_a_repeat_that_only_trickles_is_given_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    head = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(_JPEG)
    _serve(monkeypatch, head + _JPEG)
    now = iter([0.0, *[8.0] * 9])
    monkeypatch.setattr(cover_art.time, "monotonic", lambda: next(now))
    with pytest.raises(TimeoutError):
        _FETCH(_URL, 7.0)


# --- what is recorded ---------------------------------------------------------


class _Metaflac:
    """Records what would be embedded, as ``MetaflacAdapter.embed_picture``."""

    def __init__(self) -> None:
        self.embedded: list[Path] = []

    def embed_picture(self, flac_path: Path, image_path: Path) -> None:
        self.embedded.append(flac_path)


def _apply(
    folder: Path, archive: _Archive, retry: CoverRetry | None
) -> cover_art.CoverArtResult:
    (folder / "01 - One.flac").write_bytes(b"fLaC")
    return cover_art.apply_cover_art(
        folder,
        "12345678",
        embed=True,
        save_file=False,
        metaflac=_Metaflac(),  # type: ignore[arg-type]  # the one method used
        fetcher=archive,
        retry=retry,
    )


def test_a_cover_that_came_on_the_second_try_is_embedded_and_says_so(
    tmp_path: Path, clock: _Clock
) -> None:
    result = _apply(tmp_path, _Archive(_wrong_certificate(), _JPEG), _retry(clock))
    assert result.found and result.embedded_count == 1
    assert result.message.endswith("The archive answered on try 2.")

    block = build_report(None, cover_art_result=result)["cover_art"]
    assert block["tries"] == 2
    assert len(block["failed_tries"]) == 1
    assert "Hostname mismatch" in block["failed_tries"][0]
    json.dumps(block)


def test_a_cover_that_never_came_says_how_often_it_was_asked_for(
    tmp_path: Path, clock: _Clock, caplog: pytest.LogCaptureFixture
) -> None:
    archive = _Archive(*[OSError(f"down {n}") for n in (1, 2, 3)])
    diagnostics.clear()
    with caplog.at_level(logging.INFO, logger="platterpus"):
        result = _apply(tmp_path, archive, _retry(clock))

    assert not result.found and result.reason == "network"
    assert result.message.endswith("Asked 3 times.")
    assert "asked 3 times" in caplog.text
    assert "try 1 of 3" in caplog.text and "try 2 of 3" in caplog.text
    recorded = diagnostics.default_log().items()
    [item] = [i for i in recorded if i.code == "coverart.fetch_failed"]
    for words in ("asked 3 times", "down 1", "down 2", "down 3"):
        assert words in item.detail
    block = build_report(None, cover_art_result=result)["cover_art"]
    assert block["tries"] == 3 and len(block["failed_tries"]) == 3


def test_no_art_is_one_request_and_says_nothing_about_tries(
    tmp_path: Path, clock: _Clock
) -> None:
    result = _apply(tmp_path, _Archive(_status(404)), _retry(clock))
    assert result.reason == "404" and result.tries == 1
    assert "Asked" not in result.message


def test_a_release_with_no_art_is_not_recorded_as_a_fault(tmp_path: Path) -> None:
    """The severity looked for a reason, "no-art", that is never given, so every
    release without a cover counted as a warning in the rip's diagnostics."""
    severity = {}
    for reason, answer in (("404", _status(404)), ("network", OSError("down"))):
        diagnostics.clear()
        assert _apply(tmp_path, _Archive(answer), None).reason == reason
        [item] = diagnostics.default_log().items()
        severity[reason] = item.severity
    assert severity == {"404": diagnostics.INFO, "network": diagnostics.WARNING}


def test_without_a_retry_a_request_is_made_once(tmp_path: Path) -> None:
    result = _apply(tmp_path, _Archive(OSError("down")), None)
    assert (result.tries, result.failed_tries) == (1, ["OSError: down"])


def test_a_rip_that_asked_for_no_picture_records_no_tries(tmp_path: Path) -> None:
    result = cover_art.apply_cover_art(
        tmp_path,
        "",
        embed=True,
        save_file=False,
        metaflac=_Metaflac(),  # type: ignore[arg-type]  # never reached
        retry=CoverRetry(),
    )
    block = build_report(None, cover_art_result=result)["cover_art"]
    assert block["reason"] == "no-release"
    assert block["tries"] is None and block["failed_tries"] is None


# --- a finished rip -----------------------------------------------------------


def _finish_a_rip(
    window: MainWindow, folder: Path, fetch: Callable[[str], bytes]
) -> cover_art.CoverArtResult:
    """Run the real steps after a rip, on their real thread, with this archive."""
    (folder / "01 - One.flac").write_bytes(b"fLaC")
    window._cover_art_fetcher = fetch
    window._metaflac = _Metaflac()  # type: ignore[assignment]  # the one method used
    window._start_post_rip_processing(
        folder,
        tag=False,
        launch_picard=False,
        release_id="12345678",
        embed=True,
        save_file=False,
    )
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)
    QApplication.processEvents()
    result = window._post_rip_record().cover_art
    assert isinstance(result, cover_art.CoverArtResult)
    return result


def test_one_dropped_connection_does_not_cost_a_rip_its_cover(
    make_window: Callable[..., MainWindow], tmp_path: Path
) -> None:
    """The defect itself: the owner's run of 2026-12-23 kept no cover, three times."""
    window = make_window()
    result = _finish_a_rip(window, tmp_path, _Archive(_wrong_certificate(), _JPEG))
    assert result.found and result.embedded_count == 1
    assert result.tries == 2


def test_a_booklet_page_we_could_not_fetch_is_on_the_record(
    make_window: Callable[..., MainWindow], tmp_path: Path
) -> None:
    base = "https://coverartarchive.org/release/12345678"
    listing = {
        "images": [
            {"types": ["Back"], "image": f"{base}/1.jpg"},
            {"types": ["Booklet"], "image": f"{base}/2.jpg"},
        ]
    }

    def fetch(url: str) -> bytes:
        if url.endswith("/1.jpg"):
            raise ConnectionResetError("reset by peer")
        if url.endswith("/2.jpg"):
            raise _status(404)
        return _JPEG if url.endswith("/front") else json.dumps(listing).encode()

    window = make_window(save_additional_art=True)
    result = _finish_a_rip(window, tmp_path, fetch)

    assert result.found and result.additional_saved == []
    [line] = result.additional_failed
    assert "/1.jpg" in line and "reset by peer" in line and "asked 3 times" in line
    assert "booklet could not be fetched" in result.message
    report = build_report(None, cover_art_result=result)
    assert report["cover_art"]["additional_failed"] == [line]
    codes = [issue["code"] for issue in report["issues"]]
    assert "additional_cover_art_missing" in codes
