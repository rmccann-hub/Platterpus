# SPDX-License-Identifier: GPL-3.0-only
"""*Stop this track*: the rip's stop file, and what cyanrip said the stop did (TASKS R49).

**Why** (the owner's R49 row, and the fork's round 46 lap 3 S4, their US-76: EAC
lets a person give up on one track and go on). A signal ends the whole rip, and
through the container it may never reach the reader at all; on 2026-12-14 track
18 of the damaged disc took 11 h 39 min in one re-read round. cyanrip ``.39``
rebuilt reads a file we name with ``--stop-track-file`` and stops reading a track
once the file holds its number; the rip goes on to the next track.

**The file is ours, one per rip** (the owner's word of 2026-12-16, *"use the new
per-track stop option"*): created empty in the rips folder beside the rip's
``cyanrip-diagnostics-<stamp>.json``, named for the same moment, outside the
repository and outside every album folder, so cyanrip inside the container sees
the same path (the rips folder is where it writes). Every pass of the rip is
handed the same absolute path (``adapters/stop_track_file_args.py`` says why it
must be absolute), and *Stop this track* ADDS the track's number to it, so a
track once stopped stays named for any later pass that would read it. The file
is removed when the rip ends; a stop that remains on file names no track of the
next rip, which has its own.

**What a stop did, in cyanrip's words** (S5 and S7): :func:`stop_said` reads a
line of the rip's output and answers ``(track, cyanrip's line)`` for the two
lines that say so, so the window tells the person what happened in the ripper's
own sentence: the read kept (``Done; (stopped on request …)``) or the track not
read whole. Never a failure and never a drive fault (the parser's
``reread_limit.STOPPED_BY_REQUEST`` and the EAC-layout log say the same).

The file functions do I/O and are never called on the GUI thread (the worker
creates and removes the file; the window writes a request from a daemon thread).
Each catches ``OSError`` and says what went wrong; none raises.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from platterpus.adapters.stop_track_file_args import STOP_TRACK_FILE_FLAG
from platterpus.parsers.cyanrip_log import secure_rerip_limit_stop, track_not_read_whole
from platterpus.reread_limit import stopped_on_request

if TYPE_CHECKING:
    from platterpus.securing_pass import SecuringPlan

log = logging.getLogger(__name__)

#: The file's name, before the moment's stamp, beside the rip's diagnostics record.
STOP_FILE_PREFIX: Final[str] = "platterpus-stop-track"
#: The highest track number a CD has (Red Book): a number past it names no track.
MAX_TRACK: Final[int] = 99

#: Why the control is greyed out, when it is: said on its tooltip.
NOT_RIPPING: Final[str] = "Available while a rip is reading a track."
NO_TRACK_YET: Final[str] = "Available once the ripper names the track it is reading."
NOT_THIS_BUILD: Final[str] = (
    "This cyanrip build cannot stop one track's reads (it needs the fork's .39 "
    "or later, which lists --stop-track-file); Cancel stops the whole rip."
)
NO_STOP_FILE: Final[str] = (
    "The rip's stop file could not be made in the rips folder (see the live "
    "log); Cancel stops the whole rip."
)


def stop_file_name(moment: datetime | None = None) -> str:
    """``platterpus-stop-track-<UTC stamp>.txt``: unique per rip, a test can pin it."""
    when = moment or datetime.now(UTC)
    return f"{STOP_FILE_PREFIX}-{when.strftime('%Y%m%dT%H%M%SZ')}.txt"


def create_stop_file(
    folder: Path, moment: datetime | None = None
) -> tuple[Path | None, str]:
    """Create the rip's stop file, empty, in ``folder``: ``(path, "")`` or ``(None, why)``.

    Empty means no track is named, which is how cyanrip is told to go on. An
    existing file of the same name (two rips in one second) is emptied, since a
    stale number in it would stop a track nobody asked to. Never raises.
    """
    path = Path(folder).resolve() / stop_file_name(moment)
    try:
        path.write_text("", encoding="ascii")
    except OSError as exc:
        log.warning("could not create the rip's stop file %s: %s", path, exc)
        return None, f"could not create {path}: {exc.strerror or exc}"
    return path, ""


def request_stop(path: Path, track: int) -> str:
    """Add ``track`` to the stop file: ``""`` when written, else what went wrong.

    Appends, a space and the number and a newline, so every track stopped in
    this rip stays named. A number outside 1 to 99 is refused, because cyanrip
    would read it and match nothing, and the person would be told it was asked
    for. Never raises; called from a daemon thread, never the GUI's (a rips
    folder on a share can stall).
    """
    if (
        isinstance(track, bool)
        or not isinstance(track, int)
        or not 1 <= track <= MAX_TRACK
    ):
        return f"track {track!r} is not a track number from 1 to {MAX_TRACK}"
    try:
        # No O_CREAT: a rip that has ended has removed its file, and a request
        # that lands after must not leave a new one behind in the rips folder.
        handle = os.open(Path(path), os.O_WRONLY | os.O_APPEND)
        try:
            os.write(handle, f" {track}\n".encode("ascii"))
        finally:
            os.close(handle)
    except FileNotFoundError:
        return "the rip has ended, so there is no track to stop"
    except OSError as exc:
        log.warning("could not ask cyanrip to stop track %s (%s): %s", track, path, exc)
        return f"could not write {path}: {exc.strerror or exc}"
    log.info("asked cyanrip to stop reading track %s (%s)", track, path)
    return ""


def remove_stop_file(path: Path | None) -> None:
    """Remove the rip's stop file when the rip ends. Never raises."""
    if path is None:
        return
    try:
        Path(path).unlink(missing_ok=True)
    except OSError as exc:
        log.warning("could not remove the rip's stop file %s: %s", path, exc)


def stop_said(line: str, current_track: int) -> tuple[int, str] | None:
    """``(track, cyanrip's line)`` when ``line`` says a stop on request ended a track.

    ``Track N not read whole: …`` names its track; ``Done; (stopped on request
    …)`` is printed before the track's block opens, so it is the track the
    ripper's progress lines last named, ``current_track`` (the parser's buffering
    rule, seen from the stream). ``None`` for any other line, and for a ``Done;``
    line when no track has been named yet. Pure; never raises.
    """
    if not isinstance(line, str):
        return None
    words = line.strip()
    number = track_not_read_whole(words)
    if number is not None:
        return number, words
    if stopped_on_request(secure_rerip_limit_stop(words)) and words.startswith("Done;"):
        if isinstance(current_track, int) and current_track >= 1:
            return current_track, words
    return None


def stopped_tracks_in(rip_log: object) -> set[int]:
    """Every track a stop on request ended, in a parsed log, both ``.39`` forms.

    A track whose ``-Z`` reads the person's stop ended (the ``Done;`` line, S5)
    and a track not read whole (S7). Empty for every earlier build. Never raises.
    """
    found: set[int] = set()
    for track in getattr(rip_log, "tracks", ()) or ():
        number = getattr(track, "number", None)
        if isinstance(number, int) and stopped_on_request(
            getattr(track, "secure_rerip_limit_stop", None)
        ):
            found.add(number)
    for number in getattr(rip_log, "tracks_not_read_whole", ()) or ():
        if isinstance(number, int) and not isinstance(number, bool):
            found.add(number)
    return found


def stop_track_file_sent(argv: Sequence[str]) -> str:
    """The stop file a spawned argv carries, or "" when it carries none.

    Read off ``Popen.args``: the one witness of what the ripper was handed.
    Never raises.
    """
    words = list(argv or ())
    for index, word in enumerate(words[:-1]):
        if word == STOP_TRACK_FILE_FLAG:
            return str(words[index + 1])
    return ""


def ready_for(argv: Sequence[str], made: bool) -> tuple[str, str]:
    """``(stop file, "")`` when a spawned pass took the file, else ``("", why not)``.

    Read off the argv as spawned (``Popen.args``), never off what was asked: the
    backend sends ``--stop-track-file`` only to a build that lists it, so the
    argv is the one witness of whether this pass will read the file. ``made`` is
    whether the rip's file could be made at all. Pure.
    """
    sent = stop_track_file_sent(argv)
    if sent:
        return sent, ""
    return "", NOT_THIS_BUILD if made else NO_STOP_FILE


def without_stopped(
    plan: SecuringPlan, seen: Collection[int], album_log: object
) -> tuple[SecuringPlan, list[int]]:
    """``plan`` less every track a stop on request ended, and those left out.

    The person gave up on those tracks, EAC's way: the securing pass would read
    them again, for hours on the disc this control exists for. ``seen`` are the
    tracks the rip's stream said were stopped; the album pass's own log adds its
    (both ``.39`` forms). Never raises: a plan we cannot narrow runs as planned.
    """
    try:
        stopped = set(seen) | stopped_tracks_in(album_log)
        if not stopped or not plan.tracks:
            return plan, []
        kept = tuple(n for n in plan.tracks if n not in stopped)
        left = sorted(set(plan.tracks) - set(kept))
        return (replace(plan, tracks=kept), left) if left else (plan, [])
    except (AttributeError, TypeError, ValueError):
        log.exception("could not leave the stopped tracks out of the plan")
        return plan, []


def not_rereading_line(left: Sequence[int]) -> str:
    """The live log's line naming the tracks the securing pass leaves alone."""
    which = ", ".join(str(n) for n in left)
    return (
        f"[securing pass] not re-reading track(s) {which}: you stopped them on request"
    )
