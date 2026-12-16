# SPDX-License-Identifier: GPL-3.0-only
"""The lyrics step after a rip: asked by each file's own tags, written only on an
exact match, through the metaflac adapter (TASKS R352).

Invented text only ("la la line one"): no real song's words enter the
repository (Critical rule 8). No test reaches the network.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import urllib.parse
from collections.abc import Callable
from pathlib import Path

import pytest

from platterpus import lyrics
from platterpus.adapters import lrclib
from platterpus.adapters.metaflac import MetaflacAdapter, MetaflacError
from platterpus.lyrics import (
    FILE_UNREAD,
    LYRICS_TAG,
    SYNCED_LYRICS_TAG,
    WRITE_FAILED,
    WRITTEN,
    LyricsResult,
    TrackLyrics,
    look_up_and_write,
    plan_sentence,
    run_guarded,
    tag_value_problem,
    wanted,
)
from platterpus.parsers.lrclib_reply import MAX_LYRICS_BYTES


class FakeMetaflac:
    """The three calls the step makes, on in-memory files."""

    def __init__(
        self,
        files: dict[Path, dict[str, str]],
        seconds: dict[Path, float | None] | None = None,
        fail_read: set[Path] | None = None,
        fail_write: set[Path] | None = None,
    ) -> None:
        self.files = files
        self.seconds = seconds or {}
        self.fail_read = fail_read or set()
        self.fail_write = fail_write or set()
        self.written: dict[Path, dict[str, str]] = {}

    def read_tags(self, flac_path: Path) -> dict[str, str]:
        if flac_path in self.fail_read:
            raise MetaflacError("metaflac exited 1: cannot open file")
        return dict(self.files[flac_path])

    def stream_seconds(self, flac_path: Path) -> float | None:
        return self.seconds.get(flac_path, 180.0)

    def write_tags(self, flac_path: Path, tags: dict[str, str]) -> None:
        if flac_path in self.fail_write:
            raise MetaflacError("metaflac exited 1: read-only file")
        self.written[flac_path] = dict(tags)


def _tags(title: str, album: str = "Invented Album") -> dict[str, str]:
    return {"TITLE": title, "ARTIST": "The Testers", "ALBUM": album, "TRACKNUMBER": "1"}


def _lrclib_like(
    seen: list[str] | None = None, *, synced: bool = True
) -> Callable[[str], bytes]:
    """A fake LRCLIB: a record that echoes the question, with invented words.
    A title starting "Other" comes back under another album (not exact)."""

    def fetch(url: str) -> bytes:
        if seen is not None:
            seen.append(url)
        params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        title = params["track_name"]
        record = {
            "id": 7,
            "trackName": title,
            "artistName": params["artist_name"],
            "albumName": "A Compilation"
            if title.startswith("Other")
            else params["album_name"],
            "duration": int(params["duration"]),
            "instrumental": False,
            "plainLyrics": f"la la {title}\nla la line two",
            "syncedLyrics": f"[00:01.00] la la {title}" if synced else None,
        }
        return json.dumps(record).encode()

    return fetch


def test_an_exact_match_writes_both_tags_into_that_file() -> None:
    one, two = Path("/a/01 - One.flac"), Path("/a/02 - Other.flac")
    store = FakeMetaflac({one: _tags("One"), two: _tags("Other")})
    result = look_up_and_write([one, two], store, fetcher=_lrclib_like())
    assert store.written == {
        one: {
            LYRICS_TAG: "la la One\nla la line two",
            SYNCED_LYRICS_TAG: "[00:01.00] la la One",
        }
    }
    assert [t.outcome for t in result.tracks] == [WRITTEN, lrclib.NOT_EXACT]
    assert result.tracks[0].timed and result.written == 1


@pytest.mark.parametrize(
    "outcome", [lrclib.NOT_EXACT, lrclib.INSTRUMENTAL, lrclib.NOT_FOUND, lrclib.BUSY]
)
def test_only_an_exact_match_writes_whatever_else_an_answer_carries(
    outcome: str,
) -> None:
    """The writer's own guard, beside the adapter's: an answer that is not an
    exact match writes nothing even if it carried words."""
    answer = lrclib.LyricsAnswer(outcome, "", plain="la la", synced="[00:01.00] la")
    assert lyrics.tags_for(answer) == {}
    one = Path("/a/01.flac")
    store = FakeMetaflac({one: _tags("One")})
    assert lyrics._write(one, answer, store).outcome == outcome
    assert store.written == {}


def test_without_timed_text_only_lyrics_is_written() -> None:
    one = Path("/a/01.flac")
    store = FakeMetaflac({one: _tags("One")})
    result = look_up_and_write([one], store, fetcher=_lrclib_like(synced=False))
    assert store.written == {one: {LYRICS_TAG: "la la One\nla la line two"}}
    assert not result.tracks[0].timed


def test_the_question_is_the_files_own_tags_and_length() -> None:
    one = Path("/a/01.flac")
    store = FakeMetaflac(
        {one: {"title": "Lower Case Keys", "artist": "Them", "album": "Theirs"}},
        seconds={one: 245.6},
    )
    seen: list[str] = []
    look_up_and_write([one], store, fetcher=_lrclib_like(seen))
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(seen[0]).query))
    assert params == {
        "track_name": "Lower Case Keys",
        "artist_name": "Them",
        "album_name": "Theirs",
        "duration": "246",
    }


def test_a_file_that_cannot_be_read_is_not_asked_about() -> None:
    bad, short = Path("/a/01.flac"), Path("/a/02.flac")
    store = FakeMetaflac(
        {bad: _tags("One"), short: _tags("Two")},
        seconds={short: None},
        fail_read={bad},
    )
    seen: list[str] = []
    result = look_up_and_write([bad, short], store, fetcher=_lrclib_like(seen))
    assert [t.outcome for t in result.tracks] == [FILE_UNREAD, FILE_UNREAD]
    assert "cannot open file" in result.tracks[0].detail
    assert "length could not be read" in result.tracks[1].detail
    assert seen == [] and store.written == {}


def test_a_file_with_no_album_is_not_asked_about() -> None:
    one = Path("/a/01.flac")
    store = FakeMetaflac({one: _tags("One", album="")})
    seen: list[str] = []
    result = look_up_and_write([one], store, fetcher=_lrclib_like(seen))
    assert result.tracks[0].outcome == lrclib.REFUSED and seen == []


def test_a_write_that_fails_is_said_and_the_next_file_still_written() -> None:
    one, two = Path("/a/01.flac"), Path("/a/02.flac")
    store = FakeMetaflac({one: _tags("One"), two: _tags("Two")}, fail_write={one})
    result = look_up_and_write([one, two], store, fetcher=_lrclib_like())
    assert [t.outcome for t in result.tracks] == [WRITE_FAILED, WRITTEN]
    assert "read-only" in result.tracks[0].detail and two in store.written


def test_no_network_writes_nothing_and_asks_once() -> None:
    files = [Path(f"/a/0{n}.flac") for n in (1, 2, 3)]
    store = FakeMetaflac({p: _tags(p.stem) for p in files})
    seen: list[str] = []

    def offline(url: str) -> bytes:
        seen.append(url)
        raise OSError("network is unreachable")

    result = look_up_and_write(files, store, fetcher=offline)
    assert store.written == {} and len(seen) == 1
    assert [t.outcome for t in result.tracks] == [
        lrclib.NETWORK,
        lrclib.NOT_ASKED,
        lrclib.NOT_ASKED,
    ]


@pytest.mark.parametrize(
    ("value", "words"),
    [("la\x00la", "NUL"), ("x" * (MAX_LYRICS_BYTES + 1), "over the")],
)
def test_a_value_metaflac_cannot_take_is_refused_at_the_argv(
    value: str, words: str
) -> None:
    assert words in tag_value_problem(LYRICS_TAG, value)
    one = Path("/a/01.flac")
    store = FakeMetaflac({one: _tags("One")})
    answer = lrclib.LyricsAnswer(lrclib.FOUND, "an exact match", plain=value)
    track = lyrics._write(one, answer, store)
    assert track.outcome == WRITE_FAILED and store.written == {}


def test_a_value_at_the_limit_is_accepted() -> None:
    assert tag_value_problem(LYRICS_TAG, "x" * MAX_LYRICS_BYTES) == ""


def test_an_unexpected_failure_never_reaches_the_daemon() -> None:
    class Broken(FakeMetaflac):
        def read_tags(self, flac_path: Path) -> dict[str, str]:
            raise RuntimeError("a bug")

    result = run_guarded([Path("/a/01.flac")], Broken({}), fetcher=_lrclib_like())
    assert "RuntimeError: a bug" in result.error
    assert result.lines() == (f"Lyrics (LRCLIB): not looked up: {result.error}",)


def test_the_log_view_lines_name_each_track_not_written_and_collapse_the_unasked() -> (
    None
):
    result = LyricsResult(
        tracks=(
            TrackLyrics("01.flac", WRITTEN, "an exact match", timed=True),
            TrackLyrics("02.flac", lrclib.NOT_FOUND, "LRCLIB has no lyrics for it"),
            TrackLyrics("03.flac", lrclib.BUSY, "LRCLIB asked us to wait (HTTP 429)"),
            TrackLyrics(
                "04.flac", lrclib.NOT_ASKED, "not asked: LRCLIB asked us to wait"
            ),
            TrackLyrics(
                "05.flac", lrclib.NOT_ASKED, "not asked: LRCLIB asked us to wait"
            ),
        )
    )
    assert result.lines() == (
        "Lyrics (LRCLIB): written to 1 of 5 track(s), 1 with timed text; only an "
        "exact match is written.",
        "  02.flac: LRCLIB has no lyrics for it",
        "  03.flac: LRCLIB asked us to wait (HTTP 429)",
        "  2 track(s) not asked: LRCLIB asked us to wait",
    )


def test_lyrics_are_wanted_only_when_asked_for_and_the_disc_is_identified() -> None:
    assert not wanted(False, "mbid-1")
    assert not wanted(True, "")
    assert not wanted(True, "   ")
    assert wanted(True, "mbid-1")


def test_the_tag_view_says_what_will_happen_to_lyrics() -> None:
    assert "off" in plan_sentence(False, "mbid-1")
    assert "identified" in plan_sentence(True, "")
    on = plan_sentence(True, "mbid-1")
    assert LYRICS_TAG in on and SYNCED_LYRICS_TAG in on and "exact match" in on


# --- through the real metaflac ---------------------------------------------------

_FFMPEG = shutil.which("ffmpeg")
_METAFLAC = shutil.which("metaflac")


@pytest.mark.skipif(
    _FFMPEG is None or _METAFLAC is None, reason="needs a real ffmpeg and metaflac"
)
def test_real_metaflac_reads_the_length_and_keeps_every_line(tmp_path: Path) -> None:
    """A generated two-second FLAC (no recording, rule 8): its length is read from
    its own STREAMINFO, and multi-line words written through the adapter come back
    whole, so the tag view after the rip (TASKS R351) shows them."""
    assert _FFMPEG is not None and _METAFLAC is not None
    flac = tmp_path / "01.flac"
    subprocess.run(
        [_FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
         "-ac", "2", "-ar", "44100", "-metadata", "TITLE=One",
         "-metadata", "ARTIST=The Testers", "-metadata", "ALBUM=Invented Album",
         str(flac)],
        check=True,
    )  # fmt: skip
    adapter = MetaflacAdapter(_METAFLAC)
    assert adapter.stream_seconds(flac) == pytest.approx(2.0)

    result = look_up_and_write([flac], adapter, fetcher=_lrclib_like())

    assert [t.outcome for t in result.tracks] == [WRITTEN]
    exported = dict(adapter.export_tags(flac))
    assert exported[LYRICS_TAG] == "la la One\nla la line two"
    assert exported[SYNCED_LYRICS_TAG] == "[00:01.00] la la One"
    assert exported["TITLE"] == "One"  # the rip's own tags untouched
