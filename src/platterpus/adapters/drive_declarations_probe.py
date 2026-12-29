# SPDX-License-Identifier: GPL-3.0-only
"""Run drive setup's declarations probe: ``cyanrip -N -I --read-vendor-settings``.

**Why this exists (TASKS R152, the owner's rule of 2026-11-12).** What a drive
declares about itself (accurate stream, C2 pointers, its read-speed cap, the tray
lock) belongs in its profile, read once at drive setup, not only inside each rip.
This module is the one route that reads it: it builds the argv, sends it through
the same chokepoints every route to the ripper uses, runs the host-exported
``~/.local/bin/cyanrip`` (Critical rule #3) through
:func:`platterpus.adapters.rip_backend.run_capture` in its own killable slot,
reads the ``-j`` record it wrote, and hands :mod:`platterpus.drive_declarations`
the output and the record.

**The argv, and why each word.** ``-N`` keeps cyanrip's own MusicBrainz lookup
off (Critical rule #5, checked by ``assert_metadata_lookup_disabled`` rather
than assumed); ``-I`` prints the disc header and rips nothing, and ``-l 1`` keeps it
to one track's block, since the header is all this reads (``disc_look.py``); ``-d``
names the drive. On a build that takes ``--diagnostics`` (the fork, gated by
``diagnostics_args_for_build`` exactly as a rip is) it also sends
``--read-vendor-settings`` (the fork's ``.30``: one read-only vendor query, and
only to a drive whose INQUIRY names the vendor, ``cyanrip@ce0be45:src/cyanrip_main.c:677-686``),
``--consumer`` and ``--diagnostics <name>``; the fork refuses the vendor read
without the record (``:4436-4439``). A stock build gets ``-I -N -l 1 -d`` alone and
the two printed lines are all that come back.

**Where the record goes.** cyanrip writes ``--diagnostics``'s record relative to
its working directory, so the child runs in a fresh temporary folder, the record
is read from there, and the folder is removed. The facts are what the profile
keeps. The record itself, the drive's raw answers, used to go with the folder;
since 2026-12-21 a copy is kept in the logs folder, the newest three per drive,
so the drive report can point at it and every bundle carries it
(:mod:`platterpus.drive_setup_record`, KDD-53, TASKS R404).

BLOCKING (a cold container takes tens of seconds): only the setup worker's
thread calls :func:`probe`, and Set up drive's cancel kills its child through
:data:`platterpus.adapters.rip_backend.DECLARATIONS_PROBE`.
"""

from __future__ import annotations

import json
import logging
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from platterpus import drive_declarations, drive_setup_record, paths
from platterpus.adapters.cyanrip_backend import (
    assert_metadata_lookup_disabled,
    consumer_args_for_build,
    diagnostics_args_for_build,
)
from platterpus.adapters.disc_look import first_track_is_not_one, look_args
from platterpus.adapters.rip_backend import (
    RipError,
    first_own_line,
    ripper_failure_words,
    run_capture,
)
from platterpus.diagnostics import bounded_chars
from platterpus.diagnostics_record import DIAGNOSTICS_FLAG
from platterpus.still_moving import SETUP_LOOK, StillMoving

log = logging.getLogger(__name__)

#: The vendor read's flag, spelled once (the fork's ``.30``).
READ_VENDOR_SETTINGS_FLAG: Final[str] = "--read-vendor-settings"
#: A record bigger than this is not one cyanrip wrote (replies are capped at 8 KiB).
_MAX_RECORD_BYTES: Final[int] = 4 * 1024 * 1024
#: The most of cyanrip's own words in an error: its sentence, and the step under it.
_SAID_HEAD: Final[int] = 300
_SAID_TAIL: Final[int] = 300


def probe_args(device: str, build_tag: str, *, every_track: bool = False) -> list[str]:
    """The probe's argv after the binary, for ``build_tag``'s build. Pure.

    Public so the generated consumer contract lists every flag this route sends
    (``scripts/emit_dependency_contract.py``).
    """
    args = look_args(device, every_track=every_track)
    diagnostics = diagnostics_args_for_build(build_tag)
    if diagnostics:
        args += [READ_VENDOR_SETTINGS_FLAG, *consumer_args_for_build(build_tag)]
        args += diagnostics
    return args


def _record_name(args: list[str]) -> str:
    """The record name after ``--diagnostics`` in ``args``, or ``""``."""
    for index, word in enumerate(args[:-1]):
        if word == DIAGNOSTICS_FLAG:
            return args[index + 1]
    return ""


def _read_record(path: Path) -> tuple[object, str]:
    """The parsed record, or ``(None, why not)``. Never raises."""
    try:
        if path.stat().st_size > _MAX_RECORD_BYTES:
            return None, f"the record {path.name} is too large to be one cyanrip wrote"
        return json.loads(path.read_text(encoding="utf-8", errors="replace")), ""
    except FileNotFoundError:
        return None, "cyanrip wrote no diagnostics record"
    except (OSError, ValueError) as exc:
        return None, f"the diagnostics record could not be read ({exc})"


def probe(
    binary: str, device: str, build_tag: str
) -> drive_declarations.DeclarationsReading:
    """Run the probe once and read what came back. Never raises for a bad answer.

    A probe Platterpus cancelled re-raises its :class:`ProbeCancelled` (a
    ``RipError``) so the worker stops; a missing binary or a timeout comes back
    as ``error`` with no declarations.
    """
    from platterpus.adapters.rip_backend import (
        ProbeCancelled,
        cancels_of,
        stop_if_cancelled_since,
    )

    read_at = datetime.now(tz=UTC).isoformat(timespec="seconds")
    with tempfile.TemporaryDirectory(prefix="platterpus-declarations-") as folder:

        def look(every_track: bool) -> tuple[str, int, str]:
            args = probe_args(device, build_tag, every_track=every_track)
            # The chokepoint rule holds for this route too (Critical rule #12): `-N`
            # is in the argv, checked rather than assumed.
            assert_metadata_lookup_disabled(["cyanrip", *args])
            code, said = run_capture(
                "cyanrip",
                binary,
                args,
                timeout=SETUP_LOOK.whole_run_s,
                stdin_devnull=True,
                cwd=Path(folder),
                slot="declarations",
                moving=StillMoving(SETUP_LOOK),
                foreseen=None if every_track else first_track_is_not_one,
            )
            return _record_name(args), code, said

        cancels = cancels_of("declarations")
        try:
            name, rc, output = look(False)
            if first_track_is_not_one(output):
                stop_if_cancelled_since("declarations", cancels)
                name, rc, output = look(True)
        except ProbeCancelled:
            raise
        except RipError as exc:
            return drive_declarations.DeclarationsReading(error=str(exc))
        words = (
            drive_declarations.PROBE_WORDS
            if name
            else drive_declarations.PROBE_WORDS_PLAIN
        )
        record, why = (None, "") if not name else _read_record(Path(folder) / name)
        if name:
            # Kept BEFORE the folder goes: the drive's own answers, named by the
            # drive as its INQUIRY names it (the profile's key), else the device.
            drive_setup_record.keep(
                Path(folder) / name,
                drive=drive_setup_record.inquiry_name(record)
                or f"{drive_setup_record.UNIDENTIFIED} {device}",
                folder=paths.LOG_DIR,
            )
    declared = drive_declarations.from_probe(
        output, record, read_at=read_at, probe=words, note=why
    )
    disc = drive_declarations.accuraterip_disc_id(output)
    log.info(
        "drive declarations of %s: exit %d, accurate stream %s, C2 %s, cap %s, "
        "lock %s, record %s",
        device or "(default drive)",
        rc,
        declared.accurate_stream,
        declared.c2,
        declared.cap_x(),
        declared.lock_state,
        "read" if record is not None else (why or "not asked for"),
    )
    # A FAILED START THAT STILL READ THE DRIVE. From `.40` the record keeps the
    # drive's answers when the run then fails to set the disc up (their round 47 lap
    # 1 S13), so page 2Ah's cap and lock can be here with neither printed line. That
    # is a failure to show, not a reading to save over the drive's profile: the two
    # lines print only once the disc is set up. The raw record above is kept.
    answered = drive_declarations.read_anything(declared)
    if not answered or (
        rc != 0 and not drive_declarations.printed_lines_read(declared)
    ):
        said = ripper_failure_words(output) or first_own_line(output)
        outcome = (
            "before it could read a disc; the drive did answer what it is, and that "
            "is kept with the logs"
            if answered
            else "and declared nothing"
        )
        return drive_declarations.DeclarationsReading(
            disc_accuraterip_id=disc,
            error=f"cyanrip -I exited {rc} {outcome}"
            + (
                f": {bounded_chars(said, head=_SAID_HEAD, tail=_SAID_TAIL)}"
                if said
                else ""
            ),
        )
    return drive_declarations.DeclarationsReading(declared, disc)
