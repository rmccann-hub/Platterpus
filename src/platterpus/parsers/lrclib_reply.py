# SPDX-License-Identifier: GPL-3.0-only
"""Read LRCLIB's answer to ``GET /api/get``: one lyrics record, or its error.

TASKS R352 (the owner, 2026-12-12: lyrics, off by default, opt in). The request
is ``adapters/lrclib.py``'s; this module only reads what comes back.

**The shape we read** is the one LRCLIB's API documentation states (read
2026-12-16 at https://lrclib.net/docs, as its Markdown copy
https://lrclib.net/docs.md, sections *Lyrics record fields* and *Errors*):

* a found record is a JSON object with ``id`` (number), ``trackName``,
  ``artistName`` and ``albumName`` (strings), ``duration`` (number, in seconds),
  ``instrumental`` (boolean, ``true`` when the track has no lyrics),
  ``plainLyrics`` (string or ``null``) and ``syncedLyrics`` (LRC text with a
  timestamp per line, string or ``null``). Other fields (``lyricsfile``,
  ``hasWordSync``, ``name``) are not read.
* a failed request is a JSON object with ``message``, ``name`` and
  ``statusCode``; a request the server's framework rejects before the API sees
  it is plain text, which the documentation says to expect ("Always check the
  status code and Content-Type before assuming the body is JSON").

**External input, so the project's parser rule holds.** It NEVER raises, on any
bytes (``tests/test_parsers_property.py`` holds that with Hypothesis): a reply
that cannot be read is a :class:`LyricsRecord` whose ``problem`` says why. Every
value is screened before it can become a tag: a value that is not text is
dropped, line endings become ``\\n``, control characters other than line breaks
and tabs are removed (a NUL could never reach ``metaflac``'s argv), and a value
over :data:`MAX_LYRICS_BYTES` is dropped whole rather than cut, because half a
song's words written as its lyrics would be a wrong tag, not a short one.

Never a real song's words in a test of this module (Critical rule 8): invented
text only.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Final

#: The most bytes (UTF-8) one lyrics value may have. A song's words run to a few
#: kilobytes and timed text to about twice that; the bound keeps a value well
#: under Linux's 128 KiB limit on one argument (``MAX_ARG_STRLEN``), which is how
#: the value reaches ``metaflac --set-tag``.
MAX_LYRICS_BYTES: Final[int] = 64 * 1024

#: The most characters kept of a name (track, artist, album) or of LRCLIB's own
#: error sentence. Names are compared and logged, never written.
MAX_NAME_CHARS: Final[int] = 500

# C0 and C1 control characters except tab and line feed, and DEL. Carriage
# returns are turned into line feeds before this runs.
_CONTROL: Final[re.Pattern[str]] = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_WHITESPACE_RUN: Final[re.Pattern[str]] = re.compile(r"\s+")


@dataclass(frozen=True)
class LyricsRecord:
    """One record from ``/api/get``, read and screened. Never partially trusted:
    ``readable`` is False whenever the reply was not a JSON object."""

    readable: bool = False
    #: Why the reply could not be read; "" when it was.
    problem: str = ""
    record_id: int | None = None
    track_name: str = ""
    artist_name: str = ""
    album_name: str = ""
    #: The record's length in seconds; None when absent or not a finite number.
    duration_s: float | None = None
    instrumental: bool = False
    plain_lyrics: str = ""
    synced_lyrics: str = ""
    #: Each value dropped while screening, and why (an over-long lyrics value).
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class LrclibError:
    """LRCLIB's own words for a refused request: its ``name`` and ``message``,
    or, for a plain-text rejection, the first line of the text as ``message``."""

    name: str = ""
    message: str = ""


def _text_of(raw: bytes | str) -> str:
    """The reply as text: bytes decoded as UTF-8, a bad byte replaced."""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


def _load_object(text: str) -> tuple[dict[str, object] | None, str]:
    """``(object, "")`` when ``text`` is a JSON object, else ``(None, why)``."""

    def _refuse_constant(name: str) -> object:
        # json accepts NaN and Infinity by default; LRCLIB's documented numbers
        # never are, and a NaN duration would compare false with everything.
        raise ValueError(f"not a JSON number: {name}")

    try:
        loaded = json.loads(text, parse_constant=_refuse_constant)
    except (ValueError, RecursionError) as exc:
        # ValueError covers a malformed reply and a digit run over CPython's
        # 4300-digit limit; RecursionError a reply nested too deep to read.
        return None, f"not JSON ({type(exc).__name__})"
    if not isinstance(loaded, dict):
        return None, f"a JSON {type(loaded).__name__}, not an object"
    return loaded, ""


def screen_name(value: object) -> str:
    """A name as compared and logged: text only, controls removed, whitespace
    runs made one space, trimmed, at most :data:`MAX_NAME_CHARS`. Pure."""
    if not isinstance(value, str):
        return ""
    cleaned = _CONTROL.sub("", value.replace("\r", " "))
    return _WHITESPACE_RUN.sub(" ", cleaned).strip()[:MAX_NAME_CHARS]


def screen_lyrics(value: object) -> tuple[str, str]:
    """``(text, note)``: a lyrics value made safe to write as a tag. Pure.

    Line endings become ``\\n``, control characters other than ``\\n`` and tab
    are removed, and blank lines at either end are trimmed. A value that is not
    text is ``""`` with no note (``null`` is how LRCLIB says "none"); a value
    over :data:`MAX_LYRICS_BYTES` is ``""`` with a note saying so.
    """
    if not isinstance(value, str):
        return "", ""
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", text).strip("\n").rstrip()
    size = len(text.encode("utf-8", errors="replace"))
    if size > MAX_LYRICS_BYTES:
        return "", f"{size} bytes, over the {MAX_LYRICS_BYTES}-byte limit; not used"
    return text, ""


def _duration(value: object) -> float | None:
    """A finite, non-negative number of seconds, or None. Never raises."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        seconds = float(value)
    except (OverflowError, ValueError):  # an integer too large for a float
        return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return seconds


def parse_record(raw: bytes | str) -> LyricsRecord:
    """Read one ``/api/get`` record. Never raises; see the module docstring."""
    obj, problem = _load_object(_text_of(raw))
    if obj is None:
        return LyricsRecord(problem=problem)
    record_id = obj.get("id")
    notes: list[str] = []
    plain, plain_note = screen_lyrics(obj.get("plainLyrics"))
    if plain_note:
        notes.append(f"plainLyrics: {plain_note}")
    synced, synced_note = screen_lyrics(obj.get("syncedLyrics"))
    if synced_note:
        notes.append(f"syncedLyrics: {synced_note}")
    return LyricsRecord(
        readable=True,
        record_id=(
            record_id
            if isinstance(record_id, int) and not isinstance(record_id, bool)
            else None
        ),
        track_name=screen_name(obj.get("trackName")),
        artist_name=screen_name(obj.get("artistName")),
        album_name=screen_name(obj.get("albumName")),
        duration_s=_duration(obj.get("duration")),
        instrumental=obj.get("instrumental") is True,
        plain_lyrics=plain,
        synced_lyrics=synced,
        notes=tuple(notes),
    )


def parse_error(raw: bytes | str) -> LrclibError:
    """LRCLIB's own sentence for a refused request. Never raises.

    The JSON error object's ``name`` and ``message`` when the body is one;
    otherwise the first non-blank line of the text, which is how the server's
    framework words a request it rejected (*"Failed to deserialize query
    string: …"*). Screened and bounded like a name.
    """
    text = _text_of(raw)
    obj, _problem = _load_object(text)
    if obj is not None:
        return LrclibError(
            name=screen_name(obj.get("name")), message=screen_name(obj.get("message"))
        )
    first = next((line for line in text.splitlines() if line.strip()), "")
    return LrclibError(message=screen_name(first))
