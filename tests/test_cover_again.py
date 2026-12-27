"""Asking for a finished rip's cover again, without the window (TASKS R427).

When it may be asked for, what the job does to the album, and every sentence said
about it. The window half is ``test_ui_cover_again.py``.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_cover_swap import JPEG, FakeMetaflac, contents, write_track

from platterpus import cover_again, cover_again_job
from platterpus.adapters.cover_art import CoverArtResult
from platterpus.adapters.metaflac import MetaflacAdapter
from platterpus.cover_again import Album, CoverPlan, Outcome, blocker, look_at_album
from platterpus.cover_again_job import CoverAgainJob
from platterpus.cover_swap import WORK_FOLDER
from platterpus.flac_metadata import read_flac_metadata

_EMBED = CoverPlan(mode="embed", embed=True, save_file=False)
_BOTH = CoverPlan(mode="complete", embed=True, save_file=True)
_FILE = CoverPlan(mode="file", embed=False, save_file=True)

#: The back cover and booklet as the archive lists them for this release.
_BASE = "https://coverartarchive.org/release/a-release"
_LISTING = json.dumps(
    {
        "images": [
            {"types": ["Back"], "image": f"{_BASE}/1.jpg"},
            {"types": ["Booklet"], "image": f"{_BASE}/2.jpg"},
        ]
    }
).encode()


def no_answer() -> CoverArtResult:
    """What a rip records when the archive could not be reached."""
    return CoverArtResult(
        mode="embed",
        found=False,
        reason="network",
        release_id="a-release",
        error="ConnectionResetError: reset by peer",
        tries=3,
        failed_tries=["reset", "reset", "reset"],
    )


def finished_album(
    tmp_path: Path, plan: CoverPlan = _EMBED, first: CoverArtResult | None = None
) -> Album:
    """A finished rip on the disk: two tracks and the log that names them."""
    folder = tmp_path / "Album"
    folder.mkdir()
    names = [write_track(folder, number).name for number in (1, 2)]
    log_file = folder / "Album.log"
    log_file.write_text("the ripper's log\n", encoding="utf-8")
    rip_log = SimpleNamespace(
        tracks=[
            SimpleNamespace(number=number, filename=name)
            for number, name in enumerate(names, start=1)
        ]
    )
    return Album(log_file, rip_log, plan, first or no_answer())


def _down(url: str) -> bytes:
    raise ConnectionResetError("reset by peer")


def _up(url: str) -> bytes:
    return JPEG


def _run(
    album: Album,
    fetch: Callable[[str], bytes] = _up,
    *,
    newest: Callable[[], bool] = lambda: True,
    metaflac: MetaflacAdapter | None = None,
) -> Outcome:
    return CoverAgainJob(album, metaflac or FakeMetaflac(), fetch).run(newest)


def _covers(album: Album) -> list[int]:
    """How many pictures each track holds."""
    return [
        len(read_flac_metadata(path).pictures)
        for path in sorted(album.folder.glob("*.flac"))
    ]


# --- when it may be asked for ---------------------------------------------------


@pytest.mark.parametrize(
    ("newest", "settled", "why"),
    [
        (True, True, ""),
        (False, True, "a newer rip was started"),
        (True, False, "Platterpus is still working on this rip"),
    ],
)
def test_only_the_newest_rip_once_its_work_is_over(
    newest: bool, settled: bool, why: str
) -> None:
    assert blocker(no_answer(), newest=newest, settled=settled) == why


@pytest.mark.parametrize(
    "reason",
    ["ok", "404", "empty", "oversize", "not-image", "no-release", "error", None],
)
def test_an_answer_is_never_asked_for_again(reason: str | None) -> None:
    """Every reason but the network's, "no art" and a cover that came among them."""
    cover = CoverArtResult(reason=reason, release_id="a-release")
    assert blocker(cover, newest=True, settled=True) == cover_again.NOT_NETWORK


def test_no_record_of_the_cover_means_no_offer() -> None:
    """Missing, not a cover record at all, and one that names no release to ask for."""
    for cover in (None, "Cover art: none", {"reason": "network"}):
        assert blocker(cover, newest=True, settled=True) == cover_again.NO_RECORD
    nameless = CoverArtResult(reason="network")
    assert blocker(nameless, newest=True, settled=True) != ""


def test_the_folder_must_still_hold_the_rip(tmp_path: Path) -> None:
    """The one that may, then each thing a person can have done to it since."""
    album = finished_album(tmp_path)
    why, tracks = look_at_album(album)
    assert why == "" and [t.name for t in tracks] == [
        "01 - Track.flac",
        "02 - Track.flac",
    ]
    second = album.folder / "02 - Track.flac"
    whole = second.read_bytes()

    write_track(album.folder, 2, picture=JPEG)
    assert look_at_album(album) == (cover_again.HAS_COVER, ())
    second.write_bytes(whole[:20])
    assert "02 - Track.flac could not be read" in look_at_album(album)[0]
    second.unlink()
    assert "1 of the rip's tracks are not in its folder" in look_at_album(album)[0]
    second.write_bytes(whole)

    album.log_file.unlink()
    assert "log could not be read (No such file" in look_at_album(album)[0]
    album.log_file.mkdir()
    assert "log could not be read (Is a directory" in look_at_album(album)[0]


def test_a_log_that_names_no_track_is_not_enough(tmp_path: Path) -> None:
    """Else the tracks would be whatever is in the folder, an older rip's included."""
    album = finished_album(tmp_path)
    nameless = Album(album.log_file, None, album.plan, album.first)
    assert "does not say which tracks" in look_at_album(nameless)[0]


def test_a_rip_that_only_saves_a_file_is_done_when_one_is_there(tmp_path: Path) -> None:
    album = finished_album(tmp_path, _FILE)
    assert look_at_album(album)[0] == ""
    (album.folder / "cover.png").write_bytes(b"the person's own")
    assert look_at_album(album) == (cover_again.HAS_COVER, ())


# --- a cover that arrives ---------------------------------------------------------


def test_a_cover_that_arrives_goes_where_this_rip_wanted_it(tmp_path: Path) -> None:
    album = finished_album(tmp_path, _BOTH)
    outcome = _run(album)
    assert outcome.text == "✓ Cover added to 2 tracks and saved as cover.jpg."
    assert outcome.level == "ok" and outcome.tracks_changed and not outcome.ask_again
    assert _covers(album) == [1, 1]
    assert (album.folder / "cover.jpg").read_bytes() == JPEG
    cover = outcome.cover
    assert cover is not None and cover.found and cover.reason == "ok"
    assert (cover.embedded_count, cover.saved_as) == (2, "cover.jpg")
    # The record is the rip's: the three requests that failed, and this one.
    assert cover.tries == 4 and cover.failed_tries == ["reset"] * 3


def test_a_rip_that_saves_no_file_gets_none(tmp_path: Path) -> None:
    album = finished_album(tmp_path)
    before = set(contents(album.folder))
    assert _run(album).text == "✓ Cover added to 2 tracks."
    assert set(contents(album.folder)) == before


def test_a_rip_that_only_saves_a_file_keeps_its_tracks_as_they_are(
    tmp_path: Path,
) -> None:
    album = finished_album(tmp_path, _FILE)
    before = contents(album.folder)
    outcome = _run(album)
    assert outcome.text == "✓ Cover saved as cover.jpg."
    assert outcome.cover is not None and not outcome.tracks_changed
    assert contents(album.folder) == {**before, "cover.jpg": JPEG}


def test_a_cover_file_already_there_is_never_replaced(tmp_path: Path) -> None:
    album = finished_album(tmp_path, _BOTH)
    (album.folder / "cover.png").write_bytes(b"the person's own")
    outcome = _run(album)
    assert outcome.text == "✓ Cover added to 2 tracks."
    assert (album.folder / "cover.png").read_bytes() == b"the person's own"
    assert not (album.folder / "cover.jpg").exists()


def test_a_file_that_cannot_be_saved_does_not_hide_the_tracks_that_have_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(_path: Path, _data: bytes) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(cover_again_job, "atomic_write_bytes", full)
    album = finished_album(tmp_path, _BOTH)
    outcome = _run(album)
    assert outcome.text == (
        "⚠ Cover added to 2 tracks. But cover.jpg could not be saved "
        "(No space left on device)."
    )
    assert outcome.level == "warn" and outcome.tracks_changed
    assert outcome.cover is not None and "could not be saved" in outcome.cover.error


def test_the_back_cover_and_booklet_are_asked_for_again_too(tmp_path: Path) -> None:
    """Only when this rip wanted them; and a page already there stays as it is."""

    def fetch(url: str) -> bytes:
        if url.endswith("/2.jpg"):
            raise ConnectionResetError("reset by peer")
        return _LISTING if url == _BASE else JPEG

    first = no_answer()
    first.additional_failed = [f"{_BASE}: reset (asked 3 times)"]
    plan = CoverPlan("embed", embed=True, save_file=False, additional=True)
    album = finished_album(tmp_path, plan, first)
    outcome = _run(album, fetch)
    assert outcome.cover is not None
    assert outcome.cover.additional_saved == ["back.jpg"]
    [line] = outcome.cover.additional_failed
    assert "/2.jpg" in line
    assert outcome.text == (
        "⚠ Cover added to 2 tracks. Some of the back cover or booklet could not be "
        "fetched."
    )
    assert first.additional_failed == [f"{_BASE}: reset (asked 3 times)"]


def test_a_back_cover_already_there_is_kept_and_not_fetched(tmp_path: Path) -> None:
    asked: list[str] = []

    def fetch(url: str) -> bytes:
        asked.append(url)
        return _LISTING if url == _BASE else JPEG

    first = no_answer()
    first.additional_failed = [f"{_BASE}/2.jpg: reset (asked 3 times)"]
    plan = CoverPlan("embed", embed=True, save_file=False, additional=True)
    album = finished_album(tmp_path, plan, first)
    (album.folder / "back.png").write_bytes(b"the person's own")
    outcome = _run(album, fetch)
    assert outcome.cover is not None
    assert outcome.cover.additional_saved == ["booklet-01.jpg"]
    assert (album.folder / "back.png").read_bytes() == b"the person's own"
    assert asked == [f"{_BASE}/front", _BASE, f"{_BASE}/2.jpg"]


# --- a second try that brings nothing -----------------------------------------------


def _answers(what: int | str) -> Callable[[str], bytes]:
    """An archive that answers with this HTTP status, or these bytes, or not at all."""

    def fetch(url: str) -> bytes:
        if isinstance(what, int):
            raise urllib.error.HTTPError(url, what, "", None, None)  # type: ignore[arg-type]  # the fields nothing here reads
        return what.encode() if what else _down(url)

    return fetch


@pytest.mark.parametrize(
    ("what", "text", "ask_again"),
    [
        (
            "",
            "⚠ Still no cover: the Cover Art Archive could not be reached "
            "(ConnectionResetError: reset by peer). Nothing was changed.",
            True,
        ),
        (
            503,
            "⚠ Still no cover: the Cover Art Archive could not be reached "
            "(HTTP 503). Nothing was changed.",
            True,
        ),
        (
            404,
            "ⓘ The Cover Art Archive has no cover for this release. "
            "Nothing was changed.",
            False,
        ),
        (
            "<html>",
            "⚠ Still no cover: what the Cover Art Archive sent could not be used "
            "(the response is not a JPEG/PNG/GIF). Nothing was changed.",
            False,
        ),
    ],
)
def test_a_second_try_that_fails_says_why_and_changes_no_file(
    tmp_path: Path, what: int | str, text: str, ask_again: bool
) -> None:
    album = finished_album(tmp_path, _BOTH)
    before = contents(album.folder)
    outcome = _run(album, _answers(what))
    assert outcome == Outcome(
        text, "neutral" if text[0] == "ⓘ" else "warn", ask_again=ask_again
    )
    assert contents(album.folder) == before


def test_nothing_is_asked_when_the_folder_no_longer_allows_it(tmp_path: Path) -> None:
    """The offer was made before the person added a cover of their own."""
    album = finished_album(tmp_path)
    write_track(album.folder, 1, picture=b"the person's own")
    before = contents(album.folder)
    asked: list[str] = []
    outcome = _run(album, lambda url: asked.append(url) or JPEG)  # type: ignore[func-returns-value]  # append, then the picture
    assert asked == []
    assert outcome.text == (
        "⚠ The cover was not added: the album already has a cover. Nothing was changed."
    )
    assert not outcome.ask_again and contents(album.folder) == before


@pytest.mark.parametrize("plan", [_BOTH, _FILE])
def test_a_rip_started_during_the_fetch_stops_it(
    tmp_path: Path, plan: CoverPlan
) -> None:
    album = finished_album(tmp_path, plan)
    before = contents(album.folder)
    started = threading.Event()

    def fetch(url: str) -> bytes:
        started.set()  # the person pressed Start while this was on its way
        return JPEG

    outcome = _run(album, fetch, newest=lambda: not started.is_set())
    assert outcome.cover is None and "a newer rip was started" in outcome.text
    assert contents(album.folder) == before


def test_a_metaflac_that_fails_leaves_the_album_and_the_button(tmp_path: Path) -> None:
    album = finished_album(tmp_path, _BOTH)
    before = contents(album.folder)
    outcome = _run(album, metaflac=MetaflacAdapter("/nonexistent/metaflac"))
    assert outcome.text.startswith(
        "⚠ The cover was not added: it could not be put in 01 - Track.flac "
        "(metaflac binary not found"
    )
    assert outcome.text.endswith("Nothing was changed.")
    assert outcome.ask_again and contents(album.folder) == before


def test_an_unexpected_error_after_the_swap_does_not_say_nothing_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object) -> str:
        raise RuntimeError("a bug")

    monkeypatch.setattr(CoverAgainJob, "_save_file", broken)
    album = finished_album(tmp_path, _BOTH)
    outcome = _run(album)
    assert _covers(album) == [1, 1]
    assert cover_again.NOTHING_CHANGED not in outcome.text and "a bug" in outcome.text
    assert outcome.tracks_changed and outcome.cover is not None


def test_an_unexpected_error_before_it_is_an_answer_not_a_dead_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object, **_kwargs: object) -> str:
        raise RuntimeError("a bug")

    monkeypatch.setattr(cover_again_job.cover_art, "fetch_for_rip", broken)
    album = finished_album(tmp_path)
    before = contents(album.folder)
    outcome = _run(album)
    assert "RuntimeError: a bug" in outcome.text and outcome.ask_again
    assert contents(album.folder) == before


# --- stopping it --------------------------------------------------------------------


def _sleeping_metaflac(tmp_path: Path) -> tuple[MetaflacAdapter, Path]:
    """A ``metaflac`` that hangs, and the file it makes once it has started."""
    started = tmp_path / "started"
    script = tmp_path / "metaflac"
    script.write_text(f"#!/bin/sh\ntouch '{started}'\nexec sleep 60\n")
    script.chmod(0o755)
    return MetaflacAdapter(str(script)), started


def test_cancel_kills_the_metaflac_it_is_waiting_for(tmp_path: Path) -> None:
    """A flag alone would leave the thread in a 30-second wait, and the app with it."""
    album = finished_album(tmp_path)
    before = contents(album.folder)
    metaflac, started = _sleeping_metaflac(tmp_path)
    job = CoverAgainJob(album, metaflac, _up)
    thread = threading.Thread(target=job.run, args=(lambda: True,), daemon=True)
    thread.start()
    until = time.monotonic() + 10
    while not started.exists() and time.monotonic() < until:
        time.sleep(0.01)
    assert started.exists() and job.writing.is_set()
    job.cancel()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert job.outcome is not None and job.outcome.cover is None
    assert contents(album.folder) == before
    assert not (album.folder / WORK_FOLDER).exists()


def test_a_cancel_during_the_fetch_means_nothing_is_written(tmp_path: Path) -> None:
    album = finished_album(tmp_path, _BOTH)
    before = contents(album.folder)
    metaflac = FakeMetaflac()

    def fetch(url: str) -> bytes:
        job.cancel()  # the window closed while the picture was on its way
        return JPEG

    job = CoverAgainJob(album, metaflac, fetch)
    outcome = job.run(lambda: True)
    assert "Platterpus was closing" in outcome.text and metaflac.written == []
    assert contents(album.folder) == before
