# SPDX-License-Identifier: GPL-3.0-only
"""What a rip that ended badly leaves behind for the person to send (TASKS R403).

**Why this module exists.** The owner, 2026-12-21 (`PLANNING.md` KDD-53): *"We
can't know what we don't know, like other drives; make the code and error
reporting robust so we can learn."* An audit that day read the rip-failure path
the way a stranger with an untested drive meets it. Their drive hangs while
cyanrip reads the disc's table of contents, before cyanrip opens its log; they
press Cancel (or Force stop); they send the report bundle. What arrived was an
app log at INFO with none of cyanrip's lines in it (every ripper line is logged
at DEBUG), no diagnostic saying the rip was cancelled or had stalled, and no
report at all, because the one written for a rip with no log was skipped on a
cancel, and was left out of the bundle even when it was written.

Each part here is called from where its event happens, and each records through
:mod:`platterpus.diagnostics`, so the app log and the report say the same thing:

* :func:`record_cancelled_rip`: the rip worker, after it reaps a ripper it was
  told to stop. The ripper's own output goes with it, bounded head and tail, so
  an INFO log carries what cyanrip said before the cancel and in answer to it.
* :func:`record_stall`: the window's liveness watchdog, once per stall, with how
  long the rip had been silent and the track it was on.
* :func:`write_failure_report`, :func:`failure_report_member` and
  :func:`note_dropped_bundle`: the report written for a rip that left no log,
  how it gets into that rip's report bundle, and the log line when the window
  closes before a bundle was built.

Qt-free and never raises: this runs on the failure path, and a recorder that
fails there turns one problem into two.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Final

from platterpus import diagnostics

log = logging.getLogger(__name__)

#: The archive folder the report bundle keeps a no-log rip's report in. Not
#: ``album/``: a rip that wrote no log has no album folder, and the report sits
#: in the rips root, which the bundle does not walk (the same reason cyanrip's
#: ``--diagnostics`` records go by name, `diagnostics_record.BUNDLE_FOLDER`).
FAILURE_REPORT_FOLDER: Final[str] = "ripfailure"


def record_cancelled_rip(
    *,
    pass_name: str,
    argv: object,
    exit_code: int | None,
    output: str,
    where: str,
) -> diagnostics.Diagnostic | None:
    """Record ``ripper.cancelled`` with what the ripper said, its argv and exit code.

    A **warning**: the person stopped the rip, which is not a fault of the ripper,
    but the rip did not finish, and on a drive nobody has tested a cancel is often
    the only sign that it hung. ``exit_code`` is tri-state: ``None`` means the
    ripper was never reaped, and the message says so rather than show a number.

    ``output`` is the worker's whole capture, already a head and a tail; it is
    bounded again here to the head and tail every tool failure gets
    (:func:`diagnostics.bounded_output`), because this record is logged whole,
    and the report embeds the full capture in its own block.
    """
    said = output.strip()
    ended = (
        f"it exited {exit_code}"
        if exit_code is not None
        else "it was never reaped, so it has no exit status"
    )
    printed = (
        f"it had printed {len(said.splitlines())} line(s), below"
        if said
        else "it had printed nothing at all, so it was stopped before its first line"
    )
    return diagnostics.record_command_failure(
        "ripper.cancelled",
        "cyanrip",
        argv,
        exit_code,
        diagnostics.bounded_output(output) if said else "",
        message=f"{pass_name} was cancelled; {ended}, and {printed}",
        where=where,
        severity=diagnostics.WARNING,
    )


def record_stall(
    *,
    idle_s: float,
    threshold_s: float,
    track: int | None,
    overread: bool,
    cancelled: bool,
) -> diagnostics.Diagnostic | None:
    """Record ``ripper.stall_detected``: the rip went silent long enough to warn.

    Called by the window's watchdog the first time a silence crosses
    ``threshold_s``, and not again until the rip speaks and goes silent anew, so
    seven stalls in one rip are seven records, the count the diagnostics module
    names as what a bug report should be able to say. ``track`` is the track the
    progress bar names, ``None`` before the ripper named one (a drive that hangs
    on the table of contents).
    """
    where_in_rip = f"on track {track}" if track is not None else "before any track"
    notes = [f"no progress, status or output from the rip for {idle_s:.0f} s"]
    notes.append(f"the watchdog warns after {threshold_s:.0f} s of silence")
    if overread:
        notes.append("overread is on, which can hang some drives on the lead-out")
    if cancelled:
        notes.append("a cancel had already been asked for")
    return diagnostics.warning(
        "ripper.stall_detected",
        f"the rip stalled {where_in_rip}: the drive may be stuck",
        subsystem="ripper",
        tool="cyanrip",
        detail="; ".join(notes),
        track=track,
        where="ui.main_window_rip.RipMixin._check_rip_liveness",
    )


def note_resumed(silent_for_s: float) -> None:
    """Say in the log that a recorded stall ended: the rip spoke again."""
    log.info(
        "the rip spoke again after %.0f s of silence (a stall, recorded)", silent_for_s
    )


def write_failure_report(
    write: Callable[[], Path | None], *, folder: Path, status: str
) -> Path | None:
    """Make ``folder``, run a no-log rip's report write, and log what became of it.

    Runs on the report writer's thread (:mod:`platterpus.report_writer`), never
    the GUI's: the report embeds the session's debug log, megabytes, and the
    rips folder may be a network share. Logged at WARNING either way, with the
    path, because a person asked to send the report has to be able to find it.
    ``status`` is the outcome's (``failed``, ``cancelled``), ``""`` when unknown.
    """
    said = status or "unfinished"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        log.warning(
            "the report for this %s rip, which left no ripper log, was not written: "
            "its folder %s could not be made (%s)",
            said,
            folder,
            exc,
        )
        return None
    try:
        written = write()
    except Exception:  # noqa: BLE001 — the module's promise; the trace is kept
        log.exception("the report for this %s rip, which left no log, failed", said)
        return None
    if written is None:
        log.warning(
            "the report for this %s rip, which left no ripper log, was not written "
            "(the line above says why)",
            said,
        )
    else:
        log.warning("wrote a rip-failure report (a %s rip) to %s", said, written)
    return written


def failure_report_member(path: Path | None) -> dict[str, Path]:
    """The bundle's member for a no-log rip's report: archive name to path. Pure.

    Empty when this rip wrote none. Whether the file is there when the bundle is
    built is the bundle's question, answered with a manifest row.
    """
    if path is None:
        return {}
    return {f"{FAILURE_REPORT_FOLDER}/{path.name}": path}


def note_dropped_bundle(pending: object | None) -> None:
    """At close, say in the log that a rip's report bundle will not be built.

    The bundle waits for the rip's post-rip checks; a close stops that wait, and
    building it then would mean a daemon thread killed mid-write by the exit, or
    a wait in ``closeEvent``. So it is not built, and the log says which rip's
    bundle that was, so its absence is not read as a rip with no bundle.
    """
    if pending is None:
        return
    log.warning(
        "the report bundle for the %s rip of %s was not built: the window closed "
        "while it waited for the rip's post-rip checks. The rip's files and this "
        "log are where they were (album folder: %s)",
        getattr(pending, "outcome", "(unknown)"),
        getattr(pending, "stamp", "(unknown)"),
        getattr(pending, "album_dir", None) or "none, the rip wrote no log",
    )
