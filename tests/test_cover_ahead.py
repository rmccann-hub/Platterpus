"""A rip's pictures asked for while the disc is read (TASKS R512).

The fetch after the rip is the reference throughout: with the asking ahead or without
it, the album ends up with the same files and the report with the same answers. What
the asking ahead may change is when a request is made, and never how many of ours the
archive has at once. The archive is a function here; nothing touches the network.
"""

from __future__ import annotations

import json
import threading
import urllib.error
from collections.abc import Callable
from pathlib import Path

import pytest
from test_cover_swap import JPEG, FakeMetaflac, contents, write_track

from platterpus.adapters import cover_ahead, cover_art, cover_retry
from platterpus.adapters.cover_ahead import CoverAhead
from platterpus.adapters.cover_art import CoverArtResult
from platterpus.adapters.cover_retry import CoverRetry

_RELEASE = "12345678"
_FRONT = f"https://coverartarchive.org/release/{_RELEASE}/front"
_LIST = f"https://coverartarchive.org/release/{_RELEASE}"
_BACK = f"{_LIST}/2.jpg"
_PAGES = [f"{_LIST}/{n}.jpg" for n in (3, 4, 5)]
_EVERYTHING = [_FRONT, _LIST, _BACK, *_PAGES]

_WAIT_S = 10.0  # only ever waited out by a test that fails


def _names_the_pictures() -> bytes:
    images = [{"types": ["Front"], "image": f"{_LIST}/1.jpg"}]
    images += [{"types": ["Back"], "image": _BACK}]
    images += [{"types": ["Booklet"], "image": page} for page in _PAGES]
    return json.dumps({"images": images}).encode()


def _no_such_picture(url: str) -> bytes:
    raise urllib.error.HTTPError(url, 404, "", None, None)  # type: ignore[arg-type]  # the fields nothing here reads


def _reset(_url: str) -> bytes:
    raise ConnectionResetError("reset by peer")


class _Archive:
    """Answers each address its own way, and records who asked and in what order."""

    def __init__(self, **odd: Callable[[str], bytes]) -> None:
        self.answers: dict[str, Callable[[str], bytes]] = {
            url: (lambda url: JPEG + url.encode()) for url in _EVERYTHING
        }
        self.answers[_LIST] = lambda _url: _names_the_pictures()
        for name, answer in odd.items():
            url = {"front": _FRONT, "list": _LIST, "back": _BACK, "page": _PAGES[1]}
            self.answers[url[name]] = answer
        self.asked: list[str] = []
        self._lock: threading.Lock = threading.Lock()
        self._now: int = 0
        self.most_at_once: int = 0

    def __call__(self, url: str) -> bytes:
        with self._lock:
            self.asked.append(url)
            self._now += 1
            self.most_at_once = max(self.most_at_once, self._now)
        try:
            return self.answers[url](url)
        finally:
            with self._lock:
                self._now -= 1


def _ahead(
    archive: Callable[[str], bytes],
    *,
    additional: bool = True,
    closing: threading.Event | None = None,
) -> CoverAhead:
    ahead = CoverAhead(
        _RELEASE,
        additional=additional,
        fetcher=archive,
        closing=closing or threading.Event(),
    )
    ahead.start()
    return ahead


def _after_the_rip(
    folder: Path, archive: Callable[[str], bytes], ahead: CoverAhead | None
) -> tuple[CoverArtResult, dict[str, bytes], CoverRetry]:
    """What the after-rip thread does for a cover (``main_window_rip``, step 2)."""
    folder.mkdir()
    for number in (1, 2):
        write_track(folder, number)
    retry = CoverRetry(early=ahead.early if ahead is not None else None)
    result = cover_art.apply_cover_art(
        folder, _RELEASE, True, True, FakeMetaflac(), archive, "complete", retry=retry
    )
    front = len(retry.records)
    result.additional_saved = cover_art.save_additional_covers(
        folder, _RELEASE, archive, retry
    )
    result.additional_failed = retry.not_fetched(after=front)
    return result, contents(folder), retry


@pytest.mark.parametrize(
    "odd",
    [
        {},
        {"front": _no_such_picture},
        {"front": lambda _url: b"<html>"},
        {"list": _no_such_picture},
        {"list": lambda _url: b"[1, 2"},
        {"back": lambda _url: b""},
        {"page": _no_such_picture},
    ],
    ids=["all", "no-front", "no-picture", "no-list", "bad-list", "no-back", "no-page"],
)
def test_the_album_and_the_record_are_those_of_asking_after_the_rip(
    tmp_path: Path, odd: dict[str, Callable[[str], bytes]]
) -> None:
    """And every address is asked once: what is known is not asked again."""
    plain = _Archive(**odd)
    expected = _after_the_rip(tmp_path / "after", plain, None)
    archive = _Archive(**odd)
    ahead = _ahead(archive)
    ahead.thread.join(_WAIT_S)
    asked_ahead = list(archive.asked)
    got = _after_the_rip(tmp_path / "ahead", archive, ahead)
    assert got[0] == expected[0] and got[1] == expected[1]
    assert got[2].records == expected[2].records
    assert archive.asked == asked_ahead == plain.asked, "asked twice, or not ahead"
    assert archive.most_at_once == 1


def test_a_request_under_way_when_the_rip_ends_is_waited_for(tmp_path: Path) -> None:
    """It is this rip's request, begun early: not made twice, and nothing follows it."""
    may_answer, under_way = threading.Event(), threading.Event()

    def slowly(url: str) -> bytes:
        under_way.set()
        assert may_answer.wait(_WAIT_S)
        return JPEG

    archive = _Archive(front=slowly)
    ahead = _ahead(archive)
    assert under_way.wait(_WAIT_S)
    threading.Timer(0.05, may_answer.set).start()
    result, _files, _retry = _after_the_rip(tmp_path / "album", archive, ahead)
    ahead.thread.join(_WAIT_S)
    assert result.found and result.tries == 1 and result.embedded_count == 2
    assert archive.asked == _EVERYTHING and archive.most_at_once == 1


def test_a_request_under_way_that_fails_was_the_first_try() -> None:
    """The next one is a repeat, held to the time that is left for repeats.

    With a whole first request more, a silent one before it and one after, the checks
    would stop waiting for the cover (``test_cover_retry`` holds the sum).
    """
    may_fail, under_way = threading.Event(), threading.Event()

    def fails(url: str) -> bytes:
        under_way.set()
        assert may_fail.wait(_WAIT_S)
        raise ConnectionResetError("reset by peer")

    ahead = _ahead(fails, additional=False)
    assert under_way.wait(_WAIT_S)
    limits: list[float | None] = []

    def request(_url: str, limit_s: float | None) -> bytes:
        limits.append(limit_s)
        return JPEG

    threading.Timer(0.05, may_fail.set).start()
    retry = CoverRetry(early=ahead.early)
    assert retry.fetch(request, _FRONT) == JPEG
    assert len(limits) == 1 and limits[0] is not None
    assert limits[0] <= cover_retry.RETRY_BUDGET_S
    record = retry.records[-1]
    assert (record.tries, len(record.errors), record.fetched) == (2, 1, True)


def test_what_failed_during_the_reading_is_asked_afresh_and_all_of_it_recorded() -> (
    None
):
    """Three tries while the disc was read got nothing; the rip ends an hour later."""
    ahead = _ahead(_reset, additional=False)
    ahead.thread.join(_WAIT_S)
    limits: list[float | None] = []

    def request(_url: str, limit_s: float | None) -> bytes:
        limits.append(limit_s)
        if len(limits) == 1:
            raise TimeoutError("timed out")
        return JPEG

    retry = CoverRetry(early=ahead.early)
    assert retry.fetch(request, _FRONT) == JPEG
    assert limits[0] is None, "the first request after the rip has its whole time"
    record = retry.records[-1]
    assert record.tries == cover_retry.MAX_TRIES + 2 and record.fetched
    assert [e.split(":")[0] for e in record.errors] == [
        *["ConnectionResetError"] * cover_retry.MAX_TRIES,
        "TimeoutError",
    ]


def test_with_no_network_at_all_the_answer_is_the_one_it_always_was(
    tmp_path: Path,
) -> None:
    archive = _Archive(front=_reset, list=_reset)
    expected = _after_the_rip(tmp_path / "after", archive, None)[0]
    ahead = _ahead(archive)
    ahead.thread.join(_WAIT_S)
    got = _after_the_rip(tmp_path / "ahead", archive, ahead)[0]
    assert (got.found, got.reason, got.error) == (False, "network", expected.error)
    assert got.tries == 2 * expected.tries == len(got.failed_tries)
    assert got.message.startswith("Cover art: could not reach the Cover Art Archive")


def test_nothing_further_is_begun_once_the_rip_has_ended(tmp_path: Path) -> None:
    """The first question after the rip ends the asking ahead, whatever it is doing."""
    may_answer, under_way = threading.Event(), threading.Event()

    def slowly(_url: str) -> bytes:
        under_way.set()
        assert may_answer.wait(_WAIT_S)
        return _names_the_pictures()

    ahead_archive = _Archive(list=slowly)
    ahead = _ahead(ahead_archive)
    assert under_way.wait(_WAIT_S)
    threading.Timer(0.05, may_answer.set).start()
    after_archive = _Archive()
    result, _files, _retry = _after_the_rip(tmp_path / "album", after_archive, ahead)
    ahead.thread.join(_WAIT_S)
    assert ahead_archive.asked == [_FRONT, _LIST]
    assert after_archive.asked == [_BACK, *_PAGES], "the rest, each once"
    assert result.found and len(result.additional_saved) == 4


@pytest.mark.parametrize("by", ["stop", "closing"])
def test_a_cancelled_rip_or_a_closing_window_asks_for_nothing_more(by: str) -> None:
    may_answer, under_way = threading.Event(), threading.Event()

    def slowly(_url: str) -> bytes:
        under_way.set()
        assert may_answer.wait(_WAIT_S)
        return JPEG

    closing = threading.Event()
    archive = _Archive(front=slowly)
    ahead = _ahead(archive, closing=closing)
    assert under_way.wait(_WAIT_S)
    if by == "stop":
        ahead.stop()
    else:
        closing.set()
    may_answer.set()
    ahead.thread.join(_WAIT_S)
    assert archive.asked == [_FRONT] and ahead.thread.daemon


def test_stopping_ends_a_wait_between_two_tries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cover_retry, "WAITS_S", (60.0, 60.0))
    monkeypatch.setattr(cover_retry, "RETRY_BUDGET_S", 600.0)
    failed = threading.Event()
    archive = _Archive(front=lambda url: (failed.set(), _reset(url))[1])
    ahead = _ahead(archive)
    assert failed.wait(_WAIT_S)
    ahead.stop()
    ahead.thread.join(_WAIT_S)
    assert not ahead.thread.is_alive() and archive.asked == [_FRONT]


def test_what_is_kept_has_a_bound_and_the_rest_is_asked_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cover_ahead, "MOST_KEPT_BYTES", len(JPEG) + 10)
    archive = _Archive()
    ahead = _ahead(archive)
    ahead.thread.join(_WAIT_S)
    asked_ahead = len(archive.asked)
    assert 0 < asked_ahead < len(_EVERYTHING)
    result, files, _retry = _after_the_rip(tmp_path / "album", archive, ahead)
    assert archive.asked == _EVERYTHING and len(result.additional_saved) == 4
    assert files["cover.jpg"] == JPEG + _FRONT.encode()


def test_another_releases_pictures_are_never_used() -> None:
    archive = _Archive()
    ahead = _ahead(archive)
    ahead.thread.join(_WAIT_S)
    assert ahead.early(_FRONT.replace(_RELEASE, "87654321")) is None


def test_no_thread_to_be_had_leaves_it_all_to_after_the_rip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_self: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    archive = _Archive()
    with monkeypatch.context() as patched:
        patched.setattr(threading.Thread, "start", refuse)
        ahead = _ahead(archive)
    assert archive.asked == []
    result, _files, _retry = _after_the_rip(tmp_path / "album", archive, ahead)
    assert result.found and archive.asked == _EVERYTHING


def test_a_fault_of_our_own_in_the_asking_ahead_costs_no_cover() -> None:
    """Not something the archive said, so it settles nothing: asked after the rip."""
    ahead = _ahead(lambda _url: {}["no such key"], additional=False)  # type: ignore[index]  # the fault
    ahead.thread.join(_WAIT_S)
    retry = CoverRetry(early=ahead.early)
    assert retry.fetch(lambda _url, _limit: JPEG, _FRONT) == JPEG
    assert retry.records[-1].tries == 2
