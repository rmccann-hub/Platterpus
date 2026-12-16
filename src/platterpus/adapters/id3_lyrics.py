# SPDX-License-Identifier: GPL-3.0-only
"""Give a derived MP3 its lyrics in the frame players read: ID3 ``USLT``.

TASKS R352 asks for an MP3's lyrics in ID3's *Unsynchronised lyrics/text
transcription* frame, ``USLT`` (ID3v2.3.0, section 4.9), the one players read.

**What ffmpeg does instead, measured.** The MP3 is derived from the FLAC master
by ffmpeg (``adapters/transcode.py``), which carries every tag across. With
ffmpeg 6.1.1 (2026-12-16, a generated two-second sample tagged with invented
words), a FLAC's ``LYRICS`` arrived in the MP3's ID3v2.3 tag as a ``TXXX`` frame
(a user-defined text frame) whose *description* is ``USLT``: ffmpeg's table
names the lyrics frame, and its writer, which has no ``USLT`` writer, falls back
to ``TXXX`` under that name. ffprobe reads it back as ``lyrics``, so ffmpeg
agrees with itself; a player looking for lyrics finds none.

**So this turns that frame into the real one**, after the encode and after the
ReplayGain retag (which is a stream copy that would turn a real ``USLT`` frame
back into a ``TXXX`` one): the ``TXXX`` "USLT" frame's text becomes a ``USLT``
frame with language ``XXX`` (unknown; ID3v2.4.0's frames document, section 4)
and an empty content descriptor, in the same place in the tag. Every other frame
is kept byte for byte, ``TXXX`` "SYNCEDLYRICS" among them: a user-defined text
frame named after the master's tag is how ffmpeg carries every tag ID3 has no
frame for, and the timed text's own ID3 frame (``SYLT``, binary timestamps) is
not written. When ffmpeg one day writes ``USLT`` itself there is nothing to
turn, and the file is left alone.

**Only what ffmpeg wrote is changed.** The tag must be ID3v2.3 (the transcode
asks for 2.3) with no unsynchronisation and no extended header, every frame must
fit inside it, and the text must be in one of 2.3's two encodings; anything else
is left as it is, with the reason. The new file is written beside the MP3 and
moved over it (``os.replace``), so a failure never leaves half an MP3; the audio
after the tag is copied unchanged.

Never raises: a reason is returned and logged instead.
"""

from __future__ import annotations

import logging
import os
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus.sibling_names import lyrics_temp_name

log = logging.getLogger(__name__)

#: The ID3v2 tag header: "ID3", major and revision version, flags, size.
_HEADER_LEN: Final[int] = 10
#: A frame header in ID3v2.3: four-character ID, 32-bit size, two flag bytes.
_FRAME_HEADER_LEN: Final[int] = 10
#: The largest tag read. A tag holding a front cover runs to a few megabytes.
MAX_TAG_BYTES: Final[int] = 64 * 1024 * 1024
#: ID3's "language unknown" (ID3v2.4.0 frames, section 4: "XXX").
UNKNOWN_LANGUAGE: Final[bytes] = b"XXX"
#: The ``TXXX`` descriptions that hold an MP3's plain lyrics, compared without
#: letter case: ffmpeg's ``USLT`` (measured above).
_LYRICS_DESCRIPTIONS: Final[frozenset[str]] = frozenset({"uslt"})


@dataclass(frozen=True)
class _Frame:
    frame_id: bytes
    flags: bytes
    body: bytes

    def to_bytes(self) -> bytes:
        size = len(self.body).to_bytes(4, "big")
        return self.frame_id + size + self.flags + self.body


def _syncsafe(four: bytes) -> int | None:
    """A 28-bit syncsafe integer, or None if a byte has its top bit set."""
    if len(four) != 4 or any(b & 0x80 for b in four):
        return None
    return (four[0] << 21) | (four[1] << 14) | (four[2] << 7) | four[3]


def _to_syncsafe(value: int) -> bytes:
    return bytes(
        ((value >> 21) & 0x7F, (value >> 14) & 0x7F, (value >> 7) & 0x7F, value & 0x7F)
    )


def tag_size(header: bytes) -> tuple[int | None, str]:
    """``(size, "")`` of the ID3v2.3 tag this 10-byte header opens, else
    ``(None, reason)``; ``(None, "")`` when the file has no ID3v2 tag at all."""
    if len(header) < _HEADER_LEN or header[:3] != b"ID3":
        return None, ""
    if header[3] != 3:
        return None, f"an ID3v2.{header[3]} tag, not 2.3"
    if header[5] & 0xC0:
        return None, "a tag with unsynchronisation or an extended header"
    size = _syncsafe(header[6:10])
    if size is None:
        return None, "a tag whose size is not syncsafe"
    if size > MAX_TAG_BYTES:
        return None, f"a tag of {size} bytes, over {MAX_TAG_BYTES}"
    return size, ""


def _frames(body: bytes) -> tuple[list[_Frame] | None, str]:
    """The frames of a tag body, up to its padding, or ``(None, reason)``."""
    frames: list[_Frame] = []
    at = 0
    while at + _FRAME_HEADER_LEN <= len(body):
        frame_id = body[at : at + 4]
        if frame_id == b"\x00\x00\x00\x00":
            break  # padding
        if not all(48 <= b <= 57 or 65 <= b <= 90 for b in frame_id):
            return None, f"a frame ID that is not one: {frame_id!r}"
        size = int.from_bytes(body[at + 4 : at + 8], "big")
        end = at + _FRAME_HEADER_LEN + size
        if end > len(body):
            return None, f"a {frame_id.decode('ascii')} frame running past the tag"
        frames.append(
            _Frame(frame_id, body[at + 8 : at + 10], body[at + _FRAME_HEADER_LEN : end])
        )
        at = end
    return frames, ""


def _split_text(body: bytes) -> tuple[str, str] | None:
    """A ``TXXX`` body's ``(description, value)``, or None if unreadable."""
    if not body or body[0] not in (0, 1):
        return None
    encoding, rest = body[0], body[1:]
    if encoding == 0:
        description, sep, value = rest.partition(b"\x00")
        if not sep:
            return None
        return (
            description.decode("latin-1"),
            value.rstrip(b"\x00").decode("latin-1"),
        )
    # UTF-16 with a byte-order mark: the description ends at the first two-byte
    # NUL on a two-byte boundary.
    for at in range(0, len(rest) - 1, 2):
        if rest[at : at + 2] == b"\x00\x00":
            value = rest[at + 2 :]
            while value.endswith(b"\x00\x00"):
                value = value[:-2]
            return (
                rest[:at].decode("utf-16", errors="replace"),
                value.decode("utf-16", errors="replace"),
            )
    return None


def uslt_body(text: str) -> bytes:
    """A ``USLT`` frame body holding ``text``: ISO-8859-1 when it fits, else
    UTF-16 with a byte-order mark (ID3v2.3's two encodings); language ``XXX``,
    empty content descriptor. Pure."""
    try:
        return b"\x00" + UNKNOWN_LANGUAGE + b"\x00" + text.encode("latin-1")
    except UnicodeEncodeError:
        empty = "".encode("utf-16") + b"\x00\x00"
        return b"\x01" + UNKNOWN_LANGUAGE + empty + text.encode("utf-16")


def converted_tag(header: bytes, body: bytes) -> tuple[bytes | None, str]:
    """The tag with ffmpeg's ``TXXX`` "USLT" frame made a ``USLT`` frame.

    ``(new header + body, "")`` when there was one to turn; ``(None, "")`` when
    there was nothing to do; ``(None, reason)`` when the tag is not one this
    reads. The new tag keeps the old one's size when the frames fit, so the
    audio does not move; otherwise it grows to fit. Pure; never raises.
    """
    frames, problem = _frames(body)
    if frames is None:
        return None, problem
    has_uslt = any(f.frame_id == b"USLT" for f in frames)
    out: list[_Frame] = []
    turned = False
    for frame in frames:
        parts = _split_text(frame.body) if frame.frame_id == b"TXXX" else None
        if parts is not None and parts[0].strip().casefold() in _LYRICS_DESCRIPTIONS:
            turned = True
            if frame.flags != b"\x00\x00":
                return None, "a lyrics frame with flags set (compressed or encrypted)"
            if not has_uslt:  # a real USLT already there is the one players read
                out.append(_Frame(b"USLT", b"\x00\x00", uslt_body(parts[1])))
            continue
        out.append(frame)
    if not turned:
        return None, ""
    packed = b"".join(f.to_bytes() for f in out)
    size = max(len(packed), len(body))
    new_header = header[:6] + _to_syncsafe(size)
    return new_header + packed + b"\x00" * (size - len(packed)), ""


def give_lyrics_frame(mp3: Path) -> tuple[bool, str]:
    """Turn ``mp3``'s ``TXXX`` "USLT" frame into ``USLT`` (WORKER THREAD).

    ``(True, "")`` when the file was rewritten; ``(False, "")`` when there was
    nothing to do; ``(False, reason)`` when it was left alone for a reason.
    Never raises.
    """
    tmp = mp3.with_name(lyrics_temp_name(mp3.name))
    try:
        with mp3.open("rb") as source:
            header = source.read(_HEADER_LEN)
            size, problem = tag_size(header)
            if size is None:
                return False, problem
            body = source.read(size)
            if len(body) != size:
                return False, "a tag longer than the file"
            new_tag, problem = converted_tag(header, body)
            if new_tag is None:
                return False, problem
            with tmp.open("wb") as target:
                target.write(new_tag)
                shutil.copyfileobj(source, target)  # the audio, unchanged
        os.replace(tmp, mp3)
    except OSError as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            log.warning("could not remove %s", tmp)
        return False, f"{type(exc).__name__}: {exc}"
    return True, ""


def give_lyrics_frames(mp3s: Sequence[Path]) -> int:
    """:func:`give_lyrics_frame` for each MP3 a transcode wrote; how many were
    rewritten. Each refusal is logged with its reason. Never raises."""
    turned = 0
    for mp3 in mp3s:
        changed, problem = give_lyrics_frame(mp3)
        if changed:
            turned += 1
        elif problem:
            log.warning(
                "lyrics left in ffmpeg's TXXX frame in %s: %s", mp3.name, problem
            )
    if turned:
        log.info("lyrics: %d MP3(s) given the USLT frame players read", turned)
    return turned
