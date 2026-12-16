# SPDX-License-Identifier: GPL-3.0-only
"""The window's half of TASKS R352: the Lyrics setting decides at the finish,
the lookup runs on the post-rip daemon between the cover and the copies, and
what it found reaches the log view.

No test reaches the network (``tests/conftest.py``'s ``lrclib_requests``), and
no real song's words are used (Critical rule 8).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtWidgets import QApplication
from test_ui_main_window import (
    _THIS_RIP,
    _album_with_leftovers,
    _make_window,
    _params,
    _parsed_log,
)

from platterpus import lyrics, report_writer
from platterpus.adapters import cover_art
from platterpus.adapters.transcode import TranscodeResult
from platterpus.config import Config
from platterpus.lyrics import LyricsResult, TrackLyrics
from platterpus.ui import main_window_rip as mwr
from platterpus.ui.main_window import MainWindow

RELEASE = "12345678-90ab-cdef-1234-567890abcdef"
#: Every post-rip step but lyrics off, so a step that runs is lyrics' doing.
_QUIET = Config(
    host_setup_prompted=True,
    drive_setup_prompted=True,
    cover_art="",
    ctdb_verify_after_rip=False,
    verify_flac_after_rip=False,
    write_eac_log_after_rip=False,
    hdcd_check_after_rip=False,
    deemphasised_copy=False,
)


@pytest.fixture()
def window_of(qapp: QApplication) -> Iterator[Any]:
    made: list[MainWindow] = []

    def factory(config: Config) -> MainWindow:
        window = _make_window(qapp, config=config)
        made.append(window)
        return window

    yield factory
    for window in made:
        stop_window_threads(window)
        window.deleteLater()


def _finish(
    window: MainWindow,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    unknown: bool = False,
) -> list[dict[str, Any]]:
    """Finish a successful rip of an identified disc; the post-rip call's kwargs."""
    _album, log_file = _album_with_leftovers(tmp_path)
    window._active_rip_params = _params(tmp_path, unknown=unknown)
    window._current_release_id = RELEASE
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        window, "_start_post_rip_processing", lambda _dir, **kw: calls.append(kw)
    )
    window._on_rip_finished(True, str(log_file))
    report_writer.writer().flush()  # the report write is off-thread
    return calls


def test_with_lyrics_on_an_identified_rip_looks_them_up(
    window_of: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = window_of(dataclasses.replace(_QUIET, fetch_lyrics=True))
    calls = _finish(window, tmp_path, monkeypatch)
    # Lyrics alone are reason enough to start the post-rip work.
    assert len(calls) == 1 and calls[0]["fetch_lyrics"] is True


def test_off_by_default_nothing_is_looked_up(
    window_of: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert Config().fetch_lyrics is False  # the owner's "off by default"
    window = window_of(dataclasses.replace(_QUIET, cover_art="embed"))
    calls = _finish(window, tmp_path, monkeypatch)
    assert len(calls) == 1 and calls[0]["fetch_lyrics"] is False


def test_an_unknown_album_rip_is_not_looked_up(
    window_of: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = window_of(dataclasses.replace(_QUIET, fetch_lyrics=True))
    calls = _finish(window, tmp_path, monkeypatch, unknown=True)
    assert calls and all(kw["fetch_lyrics"] is False for kw in calls)


def test_the_lookup_runs_after_the_cover_and_before_the_copies(
    window_of: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    """One daemon, in order: the cover and the lyrics both rewrite the FLACs, so
    never at once; the copies are derived from the FLACs, so they come after.
    Over this rip's own files only, never a leftover beside them."""
    album, log_file = _album_with_leftovers(tmp_path)
    order: list[str] = []
    asked: list[list[str]] = []

    def fake_cover(*_a: Any, **_k: Any) -> cover_art.CoverArtResult:
        order.append("cover")
        return cover_art.CoverArtResult()

    def fake_lyrics(files: list[Path], _metaflac: object, **_k: Any) -> LyricsResult:
        order.append("lyrics")
        asked.append([p.name for p in files])
        return LyricsResult()

    def fake_transcode(_files: Any, **_k: Any) -> TranscodeResult:
        order.append("transcode")
        return TranscodeResult()

    monkeypatch.setattr(cover_art, "apply_cover_art", fake_cover)
    monkeypatch.setattr(lyrics, "run_guarded", fake_lyrics)
    monkeypatch.setattr(mwr, "transcode_files", fake_transcode)
    window = window_of(_QUIET)
    window._start_post_rip_processing(
        album,
        tag=False,
        launch_picard=False,
        release_id=RELEASE,
        embed=True,
        save_file=False,
        transcode_fmt="mp3",
        fetch_lyrics=True,
        rip_log=_parsed_log(log_file),
        log_file=log_file,
    )
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)
    qapp.processEvents()
    assert order == ["cover", "lyrics", "transcode"]
    assert asked == [list(_THIS_RIP)]


def test_without_the_setting_the_daemon_never_asks(
    window_of: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    lrclib_requests: list[str],
) -> None:
    album, log_file = _album_with_leftovers(tmp_path)
    called: list[object] = []
    monkeypatch.setattr(lyrics, "run_guarded", lambda *a, **k: called.append(a))
    monkeypatch.setattr(mwr, "transcode_files", lambda *_a, **_k: TranscodeResult())
    window = window_of(_QUIET)
    window._start_post_rip_processing(
        album,
        tag=False,
        launch_picard=False,
        release_id=RELEASE,
        embed=False,
        save_file=False,
        transcode_fmt="mp3",
        rip_log=_parsed_log(log_file),
        log_file=log_file,
    )
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)
    assert called == [] and lrclib_requests == []


def test_what_was_found_reaches_the_log_view_for_the_album_on_screen(
    window_of: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = window_of(_QUIET)
    shown: list[str] = []
    monkeypatch.setattr(window._rip_progress, "append_log_line", shown.append)
    result = LyricsResult(
        tracks=(
            TrackLyrics("01.flac", lyrics.WRITTEN, "an exact match", timed=True),
            TrackLyrics("02.flac", "not-found", "LRCLIB has no lyrics for it"),
        )
    )
    window._on_lyrics_done(window._rip_generation, result)
    assert shown == list(result.lines())
    assert shown[0].startswith("Lyrics (LRCLIB): written to 1 of 2")

    shown.clear()
    window._on_lyrics_done(window._rip_generation - 1, result)  # a past album's
    assert shown == []
