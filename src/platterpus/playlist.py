# SPDX-License-Identifier: GPL-3.0-only
"""An M3U playlist beside the rip (TASKS R218).

**What it is.** A small text file in the album folder that lists the album's
tracks in order, so a player can open the whole album as one item. EAC,
Rubyripper, Asunder and K3b write one (``docs/eac-parity.md`` Part H,
item 29). One playlist for the FLAC master, and one for each derived format
this rip made (the Output format's and each ticked under *Also make*), because a
playlist names files by their extension: an MP3 player handed the FLAC list
would find nothing it can play.

**Off by default** (``Config.m3u_playlist``). Neither the TASKS row nor Part H
says which; off because it is a file in every album folder that a person did
not ask for, and music libraries (Plex, Jellyfin, a phone's player) import each
one as a playlist of its own, so an album would appear twice. The same reason
the disc image is off by default: an extra kept on request.

**The format.** Extended M3U, the form EAC writes: ``#EXTM3U`` on the first
line, then for each track ``#EXTINF:<seconds>,<artist> - <title>`` and the
file's name relative to the playlist, so the folder can be moved or copied and
the playlist still finds its tracks. Seconds come from the FLAC's own
``STREAMINFO`` (``checksums.flac_total_samples``, CD audio's 44,100 samples a
second), the artist and title from its tags (``flac_metadata``); a value that
cannot be read is ``-1`` (the M3U spelling of "unknown") or the file's name.
UTF-8 with no byte-order mark and ``\\n`` line ends, which every player we
know of reads; a byte-order mark breaks older ones. A tag holding a line break
has it turned into a space: a line break would start a new entry.

**Never writes a master** (Critical rule #4): it only reads them. Written whole
or not at all (``atomic_write_text``). Run on the post-rip daemon thread, last,
after every copy is made. Never raises.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus import naming
from platterpus.adapters import transcode
from platterpus.atomic_write import atomic_write_text
from platterpus.checksums import flac_total_samples
from platterpus.derived_extras_blocks import PlaylistBlock
from platterpus.extra_formats import FORMAT_NAMES
from platterpus.flac_metadata import read_flac_metadata

log = logging.getLogger(__name__)

#: The playlist's extension.
PLAYLIST_SUFFIX: Final[str] = ".m3u"
#: CD audio's samples per second, for a track's length from its sample count.
CD_SAMPLE_RATE: Final[int] = 44_100
#: The playlist's name when the album folder's name would make one too long.
FALLBACK_STEM: Final[str] = "playlist"


@dataclass(frozen=True)
class PlaylistEntry:
    """One track as a playlist lists it."""

    #: The file's path relative to the playlist (just its name, for one folder).
    location: str
    #: Whole seconds, or -1 when the length could not be read.
    seconds: int
    #: ``Artist - Title``, or the file's name when the tags give neither.
    display: str


@dataclass(frozen=True)
class PlaylistFile:
    """One playlist written, or why not."""

    fmt: str
    path: Path
    entries: int = 0
    #: The tracks that had no file in this format, so are not listed.
    missing: tuple[str, ...] = ()
    error: str = ""

    def to_json(self) -> PlaylistBlock:
        return {
            "format": self.fmt,
            "path": str(self.path),
            "entries": self.entries,
            "missing": list(self.missing),
            "error": self.error or None,
        }


@dataclass(frozen=True)
class PlaylistResult:
    """Every playlist the step wrote (report ``derived_extras.playlists``)."""

    files: tuple[PlaylistFile, ...] = ()

    def sentence(self) -> str:
        """The rip log's line: which playlists, and any that failed or fell short."""
        if not self.files:
            return ""
        problems = [f for f in self.files if f.error or f.missing]
        names = ", ".join(f.path.name for f in self.files if not f.error)
        if not problems:
            return f"✓ Playlist: {names}."
        why = "; ".join(
            f"{f.path.name}: {f.error or f'{len(f.missing)} track(s) not listed'}"
            for f in problems
        )
        return f"⚠ Playlist: {why}."

    def to_json(self) -> list[PlaylistBlock]:
        return [f.to_json() for f in self.files]


def _one_line(text: str) -> str:
    """``text`` with every control character (a line break first) made a space."""
    return " ".join(
        "".join(" " if ord(c) < 32 or c == "\x7f" else c for c in text).split()
    )


def _listed_name(location: str) -> str:
    """``location``, with ``./`` before a name that begins with ``#``.

    In M3U a line that begins with ``#`` is a comment, so a player left out a track
    named ``#1 Crush.flac`` and said nothing (TASKS R521).
    """
    return f"./{location}" if location.startswith("#") else location


def entry_for(master: Path, location: str) -> PlaylistEntry:
    """What the playlist says about ``master``'s track, filed at ``location``."""
    samples = flac_total_samples(master)
    seconds = round(samples / CD_SAMPLE_RATE) if samples else -1
    meta = read_flac_metadata(master)
    artist = _one_line(" / ".join(meta.values("ARTIST")))
    title = _one_line(" / ".join(meta.values("TITLE")))
    display = " - ".join(part for part in (artist, title) if part)
    return PlaylistEntry(location, seconds, display or _one_line(master.stem))


def playlist_text(entries: Sequence[PlaylistEntry]) -> str:
    """The extended M3U text for ``entries``, in order. Pure."""
    lines = ["#EXTM3U"]
    for entry in entries:
        lines.append(f"#EXTINF:{entry.seconds},{entry.display}")
        lines.append(_listed_name(entry.location))
    return "\n".join(lines) + "\n"


def playlist_name(folder: Path, fmt: str) -> str:
    """``<album folder>.m3u`` for the FLACs, ``<album folder> (MP3).m3u`` for a
    derived format; ``playlist…`` when the folder's name would make it too long."""
    tag = "" if fmt == "flac" else f" ({FORMAT_NAMES.get(fmt, fmt)})"
    name = f"{folder.name}{tag}{PLAYLIST_SUFFIX}"
    if not folder.name or len(name.encode("utf-8")) > naming.NAME_MAX_BYTES:
        name = f"{FALLBACK_STEM}{tag}{PLAYLIST_SUFFIX}"
    return name


def write_playlist(masters: Sequence[Path], fmt: str) -> PlaylistFile:
    """One playlist of ``masters`` in ``fmt`` (``"flac"`` or a derived format)."""
    folder = masters[0].parent
    dest = folder / playlist_name(folder, fmt)
    ext = "flac" if fmt == "flac" else transcode.extension_for(fmt)
    if ext is None:
        return PlaylistFile(fmt, dest, error=f"{fmt!r} is not a format we make")
    entries: list[PlaylistEntry] = []
    missing: list[str] = []
    for master in masters:
        track = master.with_suffix(f".{ext}")
        location = os.path.relpath(track, folder)
        # A file we cannot name on one line cannot be listed; and a format's
        # copy that is not there (its encode failed) is said, never listed.
        if not track.is_file() or _one_line(location) != location:
            missing.append(track.name)
            continue
        entries.append(entry_for(master, location))
    if not entries:
        return PlaylistFile(fmt, dest, missing=tuple(missing), error="no track to list")
    try:
        atomic_write_text(dest, playlist_text(entries))
    except OSError as exc:
        log.error("could not write the playlist %s: %s", dest, exc)
        return PlaylistFile(fmt, dest, len(entries), tuple(missing), str(exc))
    return PlaylistFile(fmt, dest, len(entries), tuple(missing))


def write_playlists(masters: Sequence[Path], formats: Sequence[str]) -> PlaylistResult:
    """A playlist for each of ``formats`` (``"flac"`` first). Never raises."""
    if not masters:
        return PlaylistResult()
    written = tuple(write_playlist(masters, fmt) for fmt in dict.fromkeys(formats))
    result = PlaylistResult(written)
    log.info("playlists: %s", result.sentence())
    return result
