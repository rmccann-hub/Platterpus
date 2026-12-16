# SPDX-License-Identifier: GPL-3.0-only
"""The question LRCLIB is asked, and whether its answer is that track (TASKS R352).

Pure: no network, no I/O, never raises (``build_get_url`` raises ``ValueError``
for a question it refuses, which is the point of it). The request itself is
``adapters/lrclib.py``'s; this module holds what is asked and what counts as an
exact match, so both can be read, and tested, without a fake server.

**What LRCLIB's documentation says about the question** (read 2026-12-16 at
https://lrclib.net/docs, as its Markdown copy https://lrclib.net/docs.md,
*Get lyrics with a track's signature*): ``track_name`` and ``artist_name`` are
required; ``album_name`` and ``duration`` (a number of seconds, "must be between
1 and 3600") are optional and "recommended"; and LRCLIB answers only "when the
duration matches the record in LRCLIB's database, or at least with a difference
of ±2 seconds". We send all four, every time.

**Exact, as the owner asked** (2026-12-12: "matched exactly by artist, title,
album and length"). LRCLIB returns its "best match", so :func:`match_problem`
checks the record again: the same title, artist and album, and a length within
LRCLIB's own ±2 seconds.
"""

from __future__ import annotations

import unicodedata
import urllib.parse
from dataclasses import dataclass
from typing import Final

from platterpus.parsers.lrclib_reply import LyricsRecord

#: The service's one host and the lyrics endpoint (LRCLIB docs, *Base URL* and
#: *Get lyrics with a track's signature*).
BASE_URL: Final[str] = "https://lrclib.net/"
GET_URL: Final[str] = "https://lrclib.net/api/get"

#: The ``duration`` range LRCLIB accepts (its docs: "must be between 1 and 3600").
DURATION_MIN_S: Final[float] = 1.0
DURATION_MAX_S: Final[float] = 3600.0
#: How far a record's length may be from ours: LRCLIB's own ±2 seconds.
DURATION_TOLERANCE_S: Final[float] = 2.0
#: The longest name sent; a real title or artist is far shorter.
MAX_QUERY_NAME_CHARS: Final[int] = 500


@dataclass(frozen=True)
class LyricsQuery:
    """What one track is asked by: its own tags and its length in seconds."""

    title: str
    artist: str
    album: str
    duration_s: float


def same_name(ours: str, theirs: str) -> bool:
    """Whether two names are the same name. Pure.

    Compared in one Unicode form (NFC), without letter case (``casefold``), with
    runs of spaces made one and the ends trimmed: "The  Band" and "the band" are
    one name. Nothing else is forgiven: "and" is not "&", and a "(Live)" left on
    one side is a different title.
    """

    def norm(name: str) -> str:
        folded = unicodedata.normalize("NFC", str(name)).casefold()
        return " ".join(folded.split())

    return bool(norm(ours)) and norm(ours) == norm(theirs)


def query_problem(query: LyricsQuery) -> str:
    """Why ``query`` cannot be sent as an exact question, or "". Pure."""
    for label, value in (
        ("title", query.title),
        ("artist", query.artist),
        ("album", query.album),
    ):
        if not isinstance(value, str) or not value.strip():
            return f"the track has no {label} to ask by"
        if len(value) > MAX_QUERY_NAME_CHARS:
            return f"the track's {label} is over {MAX_QUERY_NAME_CHARS} characters"
    seconds = query.duration_s
    if (
        isinstance(seconds, bool)
        or not isinstance(seconds, (int, float))
        or not DURATION_MIN_S <= seconds <= DURATION_MAX_S
    ):
        return (
            f"the track's length {seconds!r} s is outside LRCLIB's "
            f"{DURATION_MIN_S:.0f} to {DURATION_MAX_S:.0f} s"
        )
    return ""


def build_get_url(query: LyricsQuery) -> str:
    """The ``/api/get`` URL for ``query``, all four fields in it.

    Raises ``ValueError`` for a query :func:`query_problem` refuses. The length
    is sent as whole seconds, rounded: LRCLIB stores and compares seconds.
    """
    problem = query_problem(query)
    if problem:
        raise ValueError(problem)
    params = {
        "track_name": query.title.strip(),
        "artist_name": query.artist.strip(),
        "album_name": query.album.strip(),
        "duration": str(round(query.duration_s)),
    }
    return f"{GET_URL}?{urllib.parse.urlencode(params)}"


def match_problem(query: LyricsQuery, record: LyricsRecord) -> str:
    """Why ``record`` is not exactly the track ``query`` asked for, or "". Pure."""
    for label, ours, theirs in (
        ("title", query.title, record.track_name),
        ("artist", query.artist, record.artist_name),
        ("album", query.album, record.album_name),
    ):
        if not same_name(ours, theirs):
            return f"LRCLIB's {label} is {theirs!r}, not {ours.strip()!r}"
    if record.duration_s is None:
        return "LRCLIB's record states no length"
    gap = abs(record.duration_s - query.duration_s)
    if gap > DURATION_TOLERANCE_S:
        return (
            f"LRCLIB's record is {record.duration_s:.1f} s long and the track "
            f"{query.duration_s:.1f} s, more than {DURATION_TOLERANCE_S:.0f} s apart"
        )
    return ""
