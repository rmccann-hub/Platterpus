# SPDX-License-Identifier: GPL-3.0-only
"""An MP3's lyrics end up in ID3's USLT frame, and every derived format keeps
what TASKS R352 says it keeps (``adapters/id3_lyrics.py``, ``transcode.py``).

Invented words only ("la la line one"): no real song's words enter the
repository (Critical rule 8). The audio is generated, never recorded.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from platterpus.adapters import id3_lyrics
from platterpus.adapters.id3_lyrics import (
    converted_tag,
    give_lyrics_frame,
    give_lyrics_frames,
    tag_size,
    uslt_body,
)
from platterpus.adapters.transcode import transcode_files
from platterpus.sibling_names import lyrics_temp_name

AUDIO = b"\xff\xfb\x90\x64" + bytes(range(256)) * 4  # stands in for MPEG frames


def _frame(frame_id: bytes, body: bytes, flags: bytes = b"\x00\x00") -> bytes:
    return frame_id + len(body).to_bytes(4, "big") + flags + body


def _txxx(description: str, value: str) -> bytes:
    return _frame(
        b"TXXX",
        b"\x00"
        + description.encode("latin-1")
        + b"\x00"
        + value.encode("latin-1")
        + b"\x00",
    )


def _txxx_utf16(description: str, value: str) -> bytes:
    body = (
        b"\x01"
        + description.encode("utf-16")
        + b"\x00\x00"
        + value.encode("utf-16")
        + b"\x00\x00"
    )
    return _frame(b"TXXX", body)


def _tag(*frames: bytes, padding: int = 0, version: int = 3, flags: int = 0) -> bytes:
    body = b"".join(frames) + b"\x00" * padding
    size = len(body)
    syncsafe = bytes(
        ((size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F)
    )
    return b"ID3" + bytes((version, 0, flags)) + syncsafe + body


def _frames_of(tag: bytes) -> list[tuple[bytes, bytes]]:
    size, problem = tag_size(tag[:10])
    assert size is not None, problem
    body = tag[10 : 10 + size]
    found: list[tuple[bytes, bytes]] = []
    at = 0
    while at + 10 <= len(body) and body[at : at + 4] != b"\x00\x00\x00\x00":
        length = int.from_bytes(body[at + 4 : at + 8], "big")
        found.append((body[at : at + 4], body[at + 10 : at + 10 + length]))
        at += 10 + length
    return found


def _split(tag: bytes) -> tuple[bytes, bytes]:
    return tag[:10], tag[10:]


TITLE = _frame(b"TIT2", b"\x00One\x00")
SYNCED = _txxx("SYNCEDLYRICS", "[00:01.00]la la line one")


def test_ffmpegs_txxx_frame_becomes_uslt_in_its_place() -> None:
    old = _tag(
        TITLE, _txxx("USLT", "la la line one\nla la line two"), SYNCED, padding=64
    )
    new, problem = converted_tag(*_split(old))
    assert problem == "" and new is not None
    frames = _frames_of(new)
    assert [f[0] for f in frames] == [b"TIT2", b"USLT", b"TXXX"]
    assert frames[1][1] == b"\x00XXX\x00la la line one\nla la line two"
    # Every other frame byte for byte, and the tag the same size: the audio stays put.
    assert _frame(*frames[0]) == TITLE and _frame(*frames[2]) == SYNCED
    assert len(new) == len(old)


def test_words_outside_latin_1_are_written_as_utf16() -> None:
    old = _tag(_txxx_utf16("USLT", "la la łine one"))
    new, _problem = converted_tag(*_split(old))
    assert new is not None
    body = _frames_of(new)[0][1]
    assert body == uslt_body("la la łine one")
    assert body[0] == 1 and body[1:4] == b"XXX"
    assert body[4:8] == b"\xff\xfe\x00\x00"  # an empty descriptor, with its mark
    assert body[8:].decode("utf-16") == "la la łine one"


def test_a_tag_that_grows_moves_the_audio_and_the_size_says_so() -> None:
    old = _tag(_txxx("USLT", "la"))  # no padding: USLT is one byte longer than TXXX
    new, _problem = converted_tag(*_split(old))
    assert new is not None
    size, _ = tag_size(new[:10])
    assert size == len(new) - 10 and len(new) >= len(old) - 1


def test_a_tag_with_no_lyrics_frame_is_left_alone() -> None:
    assert converted_tag(*_split(_tag(TITLE, SYNCED))) == (None, "")


def test_a_real_uslt_already_there_is_kept_and_the_txxx_dropped() -> None:
    real = _frame(b"USLT", uslt_body("la la real"))
    new, _problem = converted_tag(*_split(_tag(real, _txxx("uslt", "la la copy"))))
    assert new is not None
    assert [f[0] for f in _frames_of(new)] == [b"USLT"]
    assert _frames_of(new)[0][1] == uslt_body("la la real")


@pytest.mark.parametrize(
    ("version", "flags", "words"),
    [
        (4, 0, "ID3v2.4"),
        (3, 0x80, "unsynchronisation"),
        (3, 0x40, "extended header"),
    ],
)
def test_a_tag_ffmpeg_did_not_write_is_refused_with_why(
    version: int, flags: int, words: str
) -> None:
    tag = _tag(TITLE, version=version, flags=flags)
    size, problem = tag_size(tag[:10])
    assert size is None and words in problem


def test_a_frame_running_past_the_tag_is_refused() -> None:
    broken = TITLE[:4] + (500).to_bytes(4, "big") + TITLE[8:]
    new, problem = converted_tag(*_split(_tag(broken)))
    assert new is None and "past the tag" in problem


def test_a_lyrics_frame_with_flags_is_left_alone() -> None:
    flagged = _frame(b"TXXX", b"\x00USLT\x00la\x00", flags=b"\x00\x80")
    new, problem = converted_tag(*_split(_tag(flagged)))
    assert new is None and "flags" in problem


def test_the_file_is_rewritten_with_its_audio_byte_for_byte(tmp_path: Path) -> None:
    mp3 = tmp_path / "01.mp3"
    mp3.write_bytes(_tag(TITLE, _txxx("USLT", "la la line one"), padding=16) + AUDIO)
    assert give_lyrics_frame(mp3) == (True, "")
    data = mp3.read_bytes()
    size, _ = tag_size(data[:10])
    assert size is not None and data[10 + size :] == AUDIO
    assert [f[0] for f in _frames_of(data)] == [b"TIT2", b"USLT"]
    assert not (tmp_path / lyrics_temp_name(mp3.name)).exists()


def test_a_file_with_nothing_to_do_is_not_rewritten(tmp_path: Path) -> None:
    mp3 = tmp_path / "01.mp3"
    mp3.write_bytes(_tag(TITLE) + AUDIO)
    before = mp3.stat().st_mtime_ns
    assert give_lyrics_frame(mp3) == (False, "")
    assert mp3.stat().st_mtime_ns == before
    plain = tmp_path / "02.mp3"
    plain.write_bytes(AUDIO)  # no ID3v2 tag at all
    assert give_lyrics_frame(plain) == (False, "")


def test_a_missing_file_is_a_reason_not_a_crash(tmp_path: Path) -> None:
    changed, problem = give_lyrics_frame(tmp_path / "gone.mp3")
    assert not changed and "FileNotFoundError" in problem
    assert give_lyrics_frames([tmp_path / "gone.mp3"]) == 0


# --- through the real ffmpeg: what each derived format keeps ----------------------

_FFMPEG = shutil.which("ffmpeg")
_FFPROBE = shutil.which("ffprobe")
_WORDS = "la la line one\nla la line two"
_TIMED = "[00:01.00]la la line one"


def _tagged_flac(folder: Path) -> Path:
    assert _FFMPEG is not None
    flac = folder / "01.flac"
    subprocess.run(
        [_FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
         "-ac", "2", "-ar", "44100", "-metadata", "TITLE=One",
         "-metadata", f"LYRICS={_WORDS}", "-metadata", f"SYNCEDLYRICS={_TIMED}",
         str(flac)],
        check=True,
    )  # fmt: skip
    return flac


def _probe_tags(path: Path) -> dict[str, str]:
    """Every tag ffprobe reads, format and stream level, keys upper-cased."""
    assert _FFPROBE is not None
    out = subprocess.run(
        [_FFPROBE, "-v", "error", "-show_entries", "format_tags:stream_tags",
         "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    import json

    data = json.loads(out)
    tags: dict[str, str] = {}
    for section in [data.get("format", {}), *data.get("streams", [])]:
        for key, value in (section.get("tags") or {}).items():
            tags[key.upper()] = value
    return tags


@pytest.mark.skipif(
    _FFMPEG is None or _FFPROBE is None, reason="needs a real ffmpeg and ffprobe"
)
@pytest.mark.parametrize(
    ("fmt", "ext", "lyrics_key", "keeps_timed"),
    [
        ("opus", "opus", "LYRICS", True),
        ("vorbis", "ogg", "LYRICS", True),
        ("alac", "m4a", "LYRICS", False),  # the iTunes ©lyr atom, read as "lyrics"
        ("mp3", "mp3", "LYRICS-XXX", True),  # USLT, language XXX, as ffprobe names it
        ("wav", "wav", None, False),  # rule 4: WAV keeps none
    ],
)
def test_each_copy_keeps_the_lyrics_r352_names(
    tmp_path: Path, fmt: str, ext: str, lyrics_key: str | None, keeps_timed: bool
) -> None:
    assert _FFMPEG is not None
    result = transcode_files([_tagged_flac(tmp_path)], fmt=fmt, binary=_FFMPEG)
    assert result.ok, result.reasons()
    tags = _probe_tags(tmp_path / f"01.{ext}")
    assert tags.get("TITLE") == "One"  # the floor: tags were read at all
    if lyrics_key is None:
        assert not any("LYRIC" in key for key in tags), tags
    else:
        assert tags.get(lyrics_key) == _WORDS, tags
    assert (tags.get("SYNCEDLYRICS") == _TIMED) is keeps_timed


@pytest.mark.skipif(_FFMPEG is None, reason="needs a real ffmpeg")
def test_a_real_mp3s_lyrics_are_in_uslt_not_ffmpegs_txxx(tmp_path: Path) -> None:
    assert _FFMPEG is not None
    transcode_files([_tagged_flac(tmp_path)], fmt="mp3", binary=_FFMPEG)
    frames = _frames_of((tmp_path / "01.mp3").read_bytes())
    ids = [f[0] for f in frames]
    assert b"USLT" in ids
    txxx = [body for frame_id, body in frames if frame_id == b"TXXX"]
    assert not any(body[1:6] == b"USLT\x00" for body in txxx)
    assert id3_lyrics.UNKNOWN_LANGUAGE in frames[ids.index(b"USLT")][1][:4]
