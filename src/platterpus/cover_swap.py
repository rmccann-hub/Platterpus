# SPDX-License-Identifier: GPL-3.0-only
"""Put a cover into an album that is already finished: every track, or none (R427).

A cover fetched while the album is being made is embedded into the tracks in
place (``adapters/cover_art``). A cover asked for again later is a different
case: the album has been checked, hashed and perhaps filed in the library, and
the person was told it is good. So nothing here writes to a finished track. The
order, and why:

1. Each track is copied into a hidden folder inside the album's own, so the last
   step is a rename on one filesystem. ``metaflac`` writes the COPY.
2. Each copy is proved to be the same track with a picture added
   (:func:`difference`): the audio MD5 in its header, its tags, and every byte of
   the encoded audio after the metadata. The MD5 alone would pass a file cut
   short, because it is a field in the header and not a sum taken now.
3. Only when every copy is proved, still wanted, and no track has changed
   meanwhile, are they all renamed in, by the CTDB repair's own all-or-nothing
   step (``ctdb/repair_commit.commit``). If one rename fails, the ones already
   made are undone.

So a ``metaflac`` that fails or is killed half-way, a full disk or a closing app
costs a copy, and the album is as it was. A power cut between two renames leaves
some tracks with the cover and some without, every one of them whole.

Blocking (copies, child processes): never on the GUI thread. No Qt.
"""

from __future__ import annotations

import logging
import os
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

from platterpus.adapters.metaflac import MetaflacAdapter, MetaflacError
from platterpus.checksums import flac_unencoded_md5
from platterpus.ctdb import repair_commit
from platterpus.flac_metadata import read_flac_metadata

log = logging.getLogger(__name__)

#: The hidden folder the copies are made in. One fixed name, so what a crash left
#: is found and cleared by the next try. The files in it end ``.new`` and
#: ``.kept``, never ``.flac``, so no scan of the album takes one for a track; and
#: they are numbered, not named after the track, so no name can grow too long.
WORK_FOLDER: Final[str] = ".platterpus-cover-work"

#: Bytes compared at a time, so a long track is never held in memory whole.
_CHUNK: Final[int] = 1024 * 1024


class CoverNotAdded(Exception):
    """The cover was not put in; ``reason`` finishes *"The cover was not added: "*.

    ``changed`` names the tracks that have it all the same: empty but for the one
    case where a rename failed and so did undoing the ones before it.
    """

    def __init__(self, reason: str, changed: tuple[Path, ...] = ()) -> None:
        super().__init__(reason)
        self.reason: str = reason
        self.changed: tuple[Path, ...] = changed


def embed_in_album(
    folder: Path,
    tracks: Sequence[Path],
    picture: Path,
    metaflac: MetaflacAdapter,
    refusal: Callable[[], str],
) -> None:
    """Embed ``picture`` in every one of ``tracks``, all or none.

    ``refusal`` is asked before each copy and again just before the renames, and
    returns why to stop or ``""``: whether this album may still be changed is a
    question about that moment, not about when the work was started. Raises
    :class:`CoverNotAdded`.
    """
    work = folder / WORK_FOLDER
    before = {track: _stamp(track) for track in tracks}
    pairs: list[tuple[Path, Path]] = []
    try:
        _clear(work)
        work.mkdir()
        for number, track in enumerate(tracks, start=1):
            _stop_if(refusal())
            copy = work / f"{number:03d}.new"
            _copy_with_picture(track, copy, picture, metaflac)
            pairs.append((track, copy))
        _stop_if(refusal())
        if any(_stamp(track) != before[track] for track in tracks):
            raise CoverNotAdded("a track was changed by another program meanwhile")
        kept = {track: new.with_suffix(".kept") for track, new in pairs}
        repair_commit.commit(pairs, kept_as=kept.__getitem__)
    except repair_commit.CommitRefused as exc:
        raise CoverNotAdded(exc.reason) from exc
    except OSError as exc:
        # From the copying, or from undoing a rename that failed part-way: only
        # the files can say which, so they are asked. Each is whole either way.
        changed = tuple(track for track in tracks if _stamp(track) != before[track])
        raise CoverNotAdded(exc.strerror or str(exc), changed) from exc
    finally:
        _clear(work)


def _stop_if(reason: str) -> None:
    """Raise :class:`CoverNotAdded` for a non-empty ``reason``."""
    if reason:
        raise CoverNotAdded(reason)


def _copy_with_picture(
    track: Path, copy: Path, picture: Path, metaflac: MetaflacAdapter
) -> None:
    """``track`` with ``picture`` in it, at ``copy``, proved and on the disk."""
    shutil.copy2(track, copy)
    try:
        metaflac.embed_picture(copy, picture)
    except MetaflacError as exc:
        raise CoverNotAdded(f"it could not be put in {track.name} ({exc})") from exc
    wrong = difference(track, copy)
    if wrong:
        raise CoverNotAdded(f"{wrong} in the new copy of {track.name}")
    shutil.copymode(track, copy)  # metaflac may have made a new file of its own
    with copy.open("rb") as handle:  # on the disk before a rename can point at it
        os.fsync(handle.fileno())


def difference(original: Path, copy: Path) -> str:
    """What differs between them besides the picture, in plain words; "" for nothing.

    Not being able to tell is a difference: a track whose header holds no audio
    MD5, or whose metadata cannot be read to its end, is left as it is.
    """
    was, now = read_flac_metadata(original), read_flac_metadata(copy)
    if was.audio_start is None or now.audio_start is None:
        return "the start of the audio could not be found"
    md5 = flac_unencoded_md5(original)
    if md5 is None or md5 != flac_unencoded_md5(copy):
        return "the audio checksum was not the same"
    if was.comments != now.comments:
        return "the tags were not the same"
    if len(now.pictures) != 1:
        return f"there were {len(now.pictures)} pictures instead of one"
    if not _same_from(original, was.audio_start, copy, now.audio_start):
        return "the audio was not the same"
    return ""


def _same_from(one: Path, one_start: int, two: Path, two_start: int) -> bool:
    """Whether the two files hold the same bytes from those offsets to their ends."""
    with one.open("rb") as first, two.open("rb") as second:
        first.seek(one_start)
        second.seek(two_start)
        while True:
            chunk = first.read(_CHUNK)
            if chunk != second.read(_CHUNK):
                return False
            if not chunk:
                return True


def _stamp(path: Path) -> tuple[int, int, int] | None:
    """Which file this is and when it last changed; None when it is not there."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_ino, stat.st_size, stat.st_mtime_ns


def _clear(work: Path) -> None:
    """Remove the work folder and what is in it, if it is there.

    Safe with originals still kept in it: they are only a second name for a track
    whose own name holds either that file or its proved copy. ``rmtree`` refuses
    a symbolic link, so nothing outside the album can be reached through one.
    """
    try:
        shutil.rmtree(work)
    except FileNotFoundError:
        pass  # nothing to clear, the usual case before the work starts
    except OSError as exc:
        log.warning("could not remove the cover work folder %s: %s", work, exc)
