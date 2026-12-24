"""Every tag a rip will write, worked out before it starts (TASKS R351).

**Why this exists** (the owner, 2026-12-12: *"Right-click: every tag that will be
written, and after the rip, every tag that was"*). The track table shows titles
and artists; the FLAC gets a dozen more fields, and until the rip nothing said
which. This module answers "what will be written" from the release as the person
edited it; reading back what WAS written is ``MetaflacAdapter.export_tags``, run
off the GUI thread by ``ui/tag_view_dialog.py``.

**Read off the ripper's own arguments, not rebuilt beside them.** The tags we
hand cyanrip are the ``-a``/``-t`` arguments and ``-c`` that
``cyanrip_backend._metadata_args`` and ``_disc_position`` build for the rip
itself: the same cleaning, the same refusals, the same track-range check. This
module calls those two and parses the result back with ``cyanrip_cli``'s
unescaping, so the preview cannot list a tag the rip would not send.

**The names are the ones the FLAC carries.** cyanrip upper-cases every key on
its way to the file (``crip_output_tags``, cyanrip@e63400c:src/utils.h:71-92,
which also copies TOTALDISCS to DISCTOTAL), and FFmpeg's FLAC writer renames
four of them (``album_artist`` to ALBUMARTIST, ``track`` to TRACKNUMBER, ``disc``
to DISCNUMBER, ``comment`` to DESCRIPTION). Measured, not assumed, with FFmpeg
6.1.1 here (a silent generated sample, keys set as cyanrip sets them, read back
with ``metaflac``), 2026-12-14. The view after the rip reads the file itself, so
it is the word on anything this gets wrong.

**What the ripper adds itself** is listed by name (:data:`RIPPER_ADDS`), with no
value: the values exist only once the disc is read. Each name was read in the
fork's source at cyanrip@e63400c (the ``platterpus-fork`` branch tip on
2026-12-14): TRACKTOTAL (src/cyanrip_main.c:1546-1550), DESCRIPTION and MEDIA
(:5248, :5259), CREATION_TIME (:1536-1543), the REPLAYGAIN_ and R128_ loudness
tags (:1446-1490, called at :3607, :5842 and :5990), MUSICBRAINZ_DISCID and CDDB (src/discid.c:108, :132), DISC_MCN
(src/cyanrip_main.c:1528) and the disc's own ISRC (:2134).

Pure: no Qt, no I/O. Never raises; a refusal the rip would make is a sentence.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Final

from platterpus.adapters import cyanrip_backend
from platterpus.adapters.rip_backend import RipError, RipMetadata, TrackTag
from platterpus.cyanrip_cli import split_on_unescaped, unescape_meta_value
from platterpus.safe_int import int_or_none

#: FFmpeg's FLAC writer's four renames, applied after cyanrip upper-cases a key.
_FFMPEG_NAMES: Final[dict[str, str]] = {
    "ALBUM_ARTIST": "ALBUMARTIST",
    "TRACK": "TRACKNUMBER",
    "DISC": "DISCNUMBER",
    "COMMENT": "DESCRIPTION",
}

#: The tags cyanrip adds with values only it knows, as the FLAC names them.
#: Sources in the module docstring. DISC_MCN and the disc's ISRC only where the
#: disc carries them; the album loudness tags only when the ripper measures the
#: album.
RIPPER_ADDS: Final[tuple[str, ...]] = (
    "TRACKTOTAL",
    "MEDIA",
    "DESCRIPTION",
    "CREATION_TIME",
    "MUSICBRAINZ_DISCID",
    "CDDB",
    "REPLAYGAIN_TRACK_GAIN",
    "REPLAYGAIN_TRACK_PEAK",
    "REPLAYGAIN_TRACK_RANGE",
    "REPLAYGAIN_REFERENCE_LOUDNESS",
    "R128_TRACK_GAIN",
    "REPLAYGAIN_ALBUM_GAIN",
    "REPLAYGAIN_ALBUM_PEAK",
    "REPLAYGAIN_ALBUM_RANGE",
    "R128_ALBUM_GAIN",
    "DISC_MCN",
    "ISRC",
)


@dataclass(frozen=True)
class TagPlan:
    """What a rip of the release on screen will write, album and per track.

    ``album`` holds the ``(NAME, value)`` pairs every track carries; ``tracks``
    each track's own, by number. ``refusal`` is the rip's own refusal of these
    tags, when it would refuse them (a ``.`` or ``..`` title); then the lists
    are empty, because the rip would write nothing.
    """

    album: tuple[tuple[str, str], ...] = ()
    tracks: Mapping[int, tuple[tuple[str, str], ...]] = field(default_factory=dict)
    refusal: str = ""


def flac_name(key: str) -> str:
    """The name a cyanrip metadata key has in the FLAC: upper case, then FFmpeg's."""
    upper = key.strip().upper()
    return _FFMPEG_NAMES.get(upper, upper)


def _pairs(blob: str) -> list[tuple[str, str]]:
    """``(NAME, value)`` for each ``key=value`` in one ``-a``/``-t`` blob."""
    pairs: list[tuple[str, str]] = []
    for chunk in split_on_unescaped(blob, ":"):
        halves = split_on_unescaped(chunk, "=")
        if len(halves) == 2 and halves[0].strip():
            pairs.append((flac_name(halves[0]), unescape_meta_value(halves[1])))
    return pairs


def planned_tags(
    metadata: RipMetadata, release_id: str, disc_track_total: int | None
) -> TagPlan:
    """The tags a rip of ``metadata`` will write, read off the rip's own argv."""
    try:
        argv = cyanrip_backend._metadata_args(metadata, release_id, disc_track_total)
    except RipError as exc:
        return TagPlan(refusal=f"⚠ The rip would refuse these tags: {exc}")
    album: list[tuple[str, str]] = []
    tracks: dict[int, list[tuple[str, str]]] = {}
    for flag, value in zip(argv, argv[1:], strict=False):
        if flag == "-a":
            album.extend(_pairs(value))
        elif flag == "-t":
            head, _, blob = value.partition("=")
            number = int_or_none(head, field="-t track number")
            if number is not None:
                tracks.setdefault(number, []).extend(_pairs(blob))
    position = cyanrip_backend._disc_position(metadata)
    if position is not None:
        disc, total = (str(position[0]), str(position[1]))
        album += [("DISCNUMBER", disc), ("TOTALDISCS", total), ("DISCTOTAL", total)]
    album_artist = dict(album).get("ALBUMARTIST", "")
    for track in metadata.tracks:
        own = tracks.setdefault(track.number, [])
        # cyanrip fills a track's ARTIST from the album artist when none is given
        # (cyanrip@e63400c:src/cyanrip_main.c:5397-5402).
        if album_artist and not any(name == "ARTIST" for name, _ in own):
            own.append(("ARTIST", album_artist))
        own.append(("TRACKNUMBER", str(track.number)))
    return TagPlan(
        album=tuple(album),
        tracks={number: tuple(pairs) for number, pairs in sorted(tracks.items())},
    )


def unknown_album_tags(
    album_artist: str,
    album_title: str,
    album_year: str,
    number: int,
    title: str,
    artist: str,
) -> dict[str, str]:
    """The tags Platterpus writes after an UNKNOWN-album rip, for one track.

    One function for the writer (``ui/unknown_album.apply_track_tags``) and for
    this preview, so the two cannot disagree. A blank field falls back to the
    unknown-album placeholder, so a half-filled table still gives whole tags.
    """
    artist_fallback = (album_artist or "").strip() or "Unknown Artist"
    tags = {
        "TITLE": (title or "").strip() or f"Track {number:02d}",
        "ARTIST": (artist or "").strip() or artist_fallback,
        "ALBUM": (album_title or "").strip() or "Unknown Album",
        "ALBUMARTIST": artist_fallback,
        "TRACKNUMBER": f"{number:02d}",
    }
    if (album_year or "").strip():
        tags["DATE"] = album_year.strip()
    return tags


def unknown_album_metadata(
    metadata: RipMetadata, disc_track_total: int | None = None
) -> RipMetadata:
    """What an UNKNOWN-album rip hands the ripper: ``metadata``, its blanks filled.

    The ripper names the album folder and the track files from these values
    (TASKS R430), so a blank has to become its placeholder BEFORE the rip:
    cyanrip writes a key it has no value for as the key's own name, and a track
    with no title as *Unknown track*. Filled by :func:`unknown_album_tags`, the
    function the tagging after the rip uses, so a file's name and its tags cannot
    say two different things.

    An empty track list is filled from ``disc_track_total`` when that is known.
    Pure.
    """
    rows = metadata.tracks or tuple(
        TrackTag(number=n) for n in range(1, (disc_track_total or 0) + 1)
    )

    def filled(number: int, title: str, artist: str) -> dict[str, str]:
        return unknown_album_tags(
            metadata.album_artist,
            metadata.album_title,
            metadata.year,
            number,
            title,
            artist,
        )

    album = filled(1, "", "")  # the album's own fields are the same on every track
    tracks: list[TrackTag] = []
    for row in rows:
        tags = filled(row.number, row.title, row.artist)
        tracks.append(replace(row, title=tags["TITLE"], artist=tags["ARTIST"]))
    return replace(
        metadata,
        album_artist=album["ALBUMARTIST"],
        album_title=album["ALBUM"],
        year=album.get("DATE", ""),
        tracks=tuple(tracks),
    )


def render_plan(
    plan: TagPlan,
    numbers: Sequence[int],
    *,
    after_rip: Mapping[int, Mapping[str, str]] | None = None,
    cover: str = "",
    lyrics: str = "",
) -> str:
    """The plan as plain text, for the tracks in ``numbers``. Pure.

    ``after_rip`` is what Platterpus itself writes once the rip ends (an unknown
    album's tags), by track; each replaces the ripper's value for its name.
    ``cover`` is a sentence about the front cover, said after the tags, and
    ``lyrics`` one about the lyrics lookup (TASKS R352), said after it.
    """
    if plan.refusal:
        return plan.refusal
    lines = ["Album, on every track:"]
    lines += [f"  {name}={value}" for name, value in plan.album] or ["  (none)"]
    for number in numbers:
        pairs = dict(plan.tracks.get(number, ()))
        later = dict((after_rip or {}).get(number, {}))
        lines.append("")
        lines.append(f"Track {number}:")
        for name, value in pairs.items():
            if name not in later:
                lines.append(f"  {name}={value}")
        for name, value in later.items():
            lines.append(f"  {name}={value}   (written by Platterpus after the rip)")
    lines.append("")
    lines.append(
        "Added by the ripper at the rip, with values only it knows: "
        + ", ".join(RIPPER_ADDS)
        + " (DISC_MCN and the disc's own ISRC only where the disc carries them). "
        "FFmpeg, which writes the file for the ripper, adds its own encoder tag."
    )
    for sentence in (cover, lyrics):
        if sentence:
            lines += ["", sentence]
    return "\n".join(lines)


def ripped_files_by_track(rip_log: object, folder: Path) -> dict[int, Path]:
    """The FLAC each track of a rip was written to, by track number. Pure.

    From the rip's own log (each track's ``filename``), basename only, inside
    ``folder``: the log is external text, so a name can never point outside the
    album folder (`rip_files.declared_names` does the same for the same reason).
    """
    found: dict[int, Path] = {}
    for track in getattr(rip_log, "tracks", ()) or ():
        number = getattr(track, "number", None)
        raw = getattr(track, "filename", "")
        if not isinstance(number, int) or not isinstance(raw, str) or "\x00" in raw:
            continue
        name = raw.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].strip()
        if name.lower().endswith(".flac") and name not in (".", ".."):
            found.setdefault(number, folder / name)
    return found


def track_of_each_file(
    rip_log: object, folder: Path, files: Sequence[Path], track_template: str
) -> dict[Path, int] | None:
    """Which track each of a rip's FLACs is, or ``None``: "its name says". Pure.

    The rip's own log says, and it is believed over the name, which can open with a
    TITLE's number ("7 Years.flac") because the pattern is the user's to set (TASKS
    R430). Where the log names none of ``files``, a name is trusted only if
    ``track_template`` opens it with the track number and nothing that could run
    into it: ``%t%n`` makes track 1 of "7 Years" the file "017 Years". Otherwise
    the answer is an empty map, no file known.
    """
    named = {path: n for n, path in ripped_files_by_track(rip_log, folder).items()}
    tracks = {path: named[path] for path in files if path in named}
    pattern = track_template.rpartition("/")[2].strip()
    after = pattern[2:3]
    numbered = pattern.startswith("%t") and after != "%" and not after.isdigit()
    return None if numbered and not tracks else tracks
