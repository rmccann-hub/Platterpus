"""A cancelled rip's kept tracks and their checksums, in the JSON report (TASKS R334).

**The decision this builds** (D13 A, the maintainer, 2026-09-25): cyanrip's own
log of a cancelled rip ends *"interrupted by SIGTERM"* and is signed, so nothing
can be added after its last checksum line without its own check calling the
log modified. What Platterpus knows beyond it, *which tracks were kept, and
their checksums*, goes in the JSON report only: no addendum to the log, no
sidecar file.

**What was there before, read on a filed report** (the Full acceptance run of
2026-12-18, `cancel me … .platterpus.json`, a rip of tracks 1 to 3 cancelled
during track 2): ``tracks[]`` held track 1 with its file and cyanrip's CRC32,
``rip.interrupted_at`` said ``track 2, mid-read``, and ``checksums`` and
``audio_md5`` were ``null``, because the SHA-256 step ran only after a rip that
succeeded. So a reader had to infer the kept tracks from three blocks, and the
files a person keeps after a cancel had no digest to check them by later.

**What this block says**, for a rip whose outcome is ``cancelled`` and ``None``
for every other: each track the ripper's log gives a block (a whole read it
wrote to a file and left there), with the file cyanrip named, cyanrip's CRC32
of the kept read, and the file's SHA-256 and FLAC audio MD5 as the checksum
step found it after the cancel (``checksums.compute_digests``, the same digests
a finished rip records); where the read stopped (``rip.interrupted_at``,
verbatim, and the track it names), whose partial file is not a kept track; and
whether the checksums were recorded. A digest is ``null`` until the step
answers (the report is written again when it does), never a guess.

Pure, Qt-free, never raises.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Final, TypedDict

log = logging.getLogger(__name__)

#: ``kept_tracks.state``: the log was read and the lists below are its.
STATE_READ: Final[str] = "read"
#: ``kept_tracks.state``: reading it failed; the empty lists claim nothing.
STATE_NOT_DETERMINED: Final[str] = "not_determined"

#: ``kept_tracks.checksums``: the SHA-256 step answered for this album.
CHECKSUMS_RECORDED: Final[str] = "recorded"
#: ``kept_tracks.checksums``: it has not (yet), or found no file to digest.
CHECKSUMS_NOT_RECORDED: Final[str] = "not_recorded"

#: cyanrip's ``Interrupted at:`` value when a read was in progress, e.g.
#: ``track 2, mid-read``; ``between tracks, no read in progress`` names none.
_INTERRUPTED_TRACK: Final[re.Pattern[str]] = re.compile(r"^track (?P<n>\d{1,3})\b")


class KeptTrackRow(TypedDict):
    """One track a cancelled rip kept: its file and the checksums of it."""

    number: int
    #: The file as cyanrip's log names it; null when the block named none.
    file: str | None
    #: cyanrip's CRC32 of the read it kept (``EAC CRC32:``); null when absent.
    crc32: str | None
    #: The file's SHA-256 after the cancel; null until the checksum step answers.
    sha256: str | None
    #: The FLAC's own MD5 of its decoded audio; null for a non-FLAC or unknown.
    audio_md5: str | None


class KeptTracksBlock(TypedDict):
    """``kept_tracks``: what a cancelled rip left that Platterpus keeps (v56)."""

    #: ``read``, or ``not_determined`` (then ``tracks: []`` is not "none kept").
    state: str
    tracks: list[KeptTrackRow]
    #: cyanrip's ``Interrupted at:``, verbatim; null when its log has none.
    interrupted_at: str | None
    #: The track whose read the cancel stopped; its partial file is not kept.
    partial_track: int | None
    checksums: str
    sentence: str


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _digest_for(file: str, digests: Mapping[str, str] | None) -> str | None:
    """The digest of ``file`` (as cyanrip names it, from its output root) in a
    map keyed by the path under the album folder. The longest key that ends the
    name wins, so ``CD1/01.flac`` is never taken for ``01.flac``."""
    if not file or not digests:
        return None
    best: tuple[int, str] | None = None
    for key, value in digests.items():
        if not isinstance(key, str) or not isinstance(value, str) or not key:
            continue
        if file == key or file.endswith("/" + key):
            if best is None or len(key) > best[0]:
                best = (len(key), value)
    return best[1] if best is not None else None


def _partial_track(interrupted_at: str) -> int | None:
    match = _INTERRUPTED_TRACK.match(interrupted_at)
    return int(match.group("n")) if match else None


def _sentence(
    rows: list[KeptTrackRow], interrupted_at: str, partial: int | None, recorded: bool
) -> str:
    if rows:
        numbers = ", ".join(str(row["number"]) for row in rows)
        said = f"Kept: track(s) {numbers}, each a whole read cyanrip wrote and left."
    else:
        said = "Kept: no track; cyanrip finished no whole read before the cancel."
    if partial is not None:
        said += (
            f" Track {partial}'s read was stopped ({interrupted_at}); its partial "
            "file is not a kept track."
        )
    elif interrupted_at:
        said += f" Stopped {interrupted_at}."
    if not rows:
        return said
    digested = sum(1 for row in rows if row["sha256"])
    if recorded:
        said += f" SHA-256 recorded for {digested} of {len(rows)} kept file(s)."
    else:
        said += " SHA-256 not recorded: the checksum step has not answered."
    return said


def block(
    rip_log: object,
    outcome_status: str,
    checksums: Mapping[str, str] | None,
    audio_md5: Mapping[str, str] | None,
) -> KeptTracksBlock | None:
    """The report's ``kept_tracks``: ``None`` unless the rip was cancelled.

    ``rip_log`` is the parsed ripper log (its ``tracks`` and ``interrupted_at``),
    ``checksums`` and ``audio_md5`` the album's digests keyed by the path under
    its folder (``None`` when the step has not answered). Never raises.
    """
    if outcome_status != "cancelled":
        return None
    try:
        tracks = getattr(rip_log, "tracks", ()) or ()
        rows: list[KeptTrackRow] = []
        for track in sorted(
            (t for t in tracks if isinstance(getattr(t, "number", None), int)),
            key=lambda t: int(t.number),
        ):
            file = _text(getattr(track, "filename", ""))
            crc = _text(getattr(track, "copy_crc", "")).upper()
            rows.append(
                KeptTrackRow(
                    number=int(track.number),
                    file=file or None,
                    crc32=crc or None,
                    sha256=_digest_for(file, checksums),
                    audio_md5=_digest_for(file, audio_md5),
                )
            )
        interrupted_at = _text(getattr(rip_log, "interrupted_at", None))
        partial = _partial_track(interrupted_at)
        recorded = bool(checksums)
        return KeptTracksBlock(
            state=STATE_READ,
            tracks=rows,
            interrupted_at=interrupted_at or None,
            partial_track=partial,
            checksums=CHECKSUMS_RECORDED if recorded else CHECKSUMS_NOT_RECORDED,
            sentence=_sentence(rows, interrupted_at, partial, recorded),
        )
    except Exception as exc:  # noqa: BLE001 — a report section never raises
        log.exception("could not list a cancelled rip's kept tracks")
        # Still a block: None would read as "this rip was not cancelled".
        return KeptTracksBlock(
            state=STATE_NOT_DETERMINED,
            tracks=[],
            interrupted_at=None,
            partial_track=None,
            checksums=CHECKSUMS_NOT_RECORDED,
            sentence=f"Kept tracks not determined: {type(exc).__name__}.",
        )
