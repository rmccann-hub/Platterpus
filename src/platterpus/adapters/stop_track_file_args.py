# SPDX-License-Identifier: GPL-3.0-only
"""The words of cyanrip's ``--stop-track-file``, the path's checks, and its build gate.

**What the option does** (``.39`` rebuilt, the fork's round 46 lap 3 S4, built for
our TASKS R49's *stop this track*; their US-76). ``--stop-track-file PATH``: cyanrip
reads the file, at most once a second while a track is read and again at each
``-Z`` read boundary, and stops reading a track once the file holds its number.
The numbers are the runs of digits in the file's first 4 KiB, so ``12`` names
track 12 and neither 1 nor 2, and any separator will do. A file that is not
there, or cannot be read, names no track. cyanrip never writes or removes it
(``cyanrip@b01dfff0:src/cyanrip_main.c:2318-2366``). What it prints is S5 to S7,
read by the parser (``reread_limit``, ``cyanrip_log.track_not_read_whole``).

**Its one refusal** (exit 64, ``cyanrip@b01dfff0:src/cyanrip_main.c:4981-4984``):
an empty name, *"--stop-track-file needs a file name, and was given an empty
one!"*. We refuse that before it reaches them, and more, because the path is
ours and must reach the ripper intact through the host-exported wrapper and the
container (CLAUDE.md: *range as well as syntax, enforced by code at the argv
chokepoint*):

* it must be absolute, since the album pass runs in the rips folder and the
  securing pass and the chase in temporary folders of their own, so a relative
  name would name a different file in each;
* **it may not name a home folder** (TASKS R392). cyanrip copies its whole argv
  into the ``Invoked as:`` line of the log it signs (``Log FUN512:``), and a
  signed log cannot be redacted without failing its own check, so every bundle
  and evidence filing would carry the home folder (0.7.138 put the stop file in
  the rips folder, and so did exactly that). "A home folder" is what the export
  would replace: :func:`platterpus.export_redaction.names_a_home`, the shape and
  this machine's own home, so the two cannot disagree. The rip's file lives in
  the system's temporary folder instead (``stop_track.py`` says why that folder);
* it may not carry a control character or a newline;
* it is bounded at Linux's 4,096-byte path.

A caller error raises, it is never dropped: a silent drop would leave a button
that writes to a file nobody reads. The rip worker never reaches the refusal: it
asks the same check before it makes the file, and goes on without one.

**Sent only to a build that lists it** (``fork_source.accepts_stop_track_file``):
cyanrip refuses an option it does not know, and every availability probe reads a
refused run as a missing ripper. Any other build gets nothing, and the window says
why the control is greyed out.

The check is pure; the builder reads this machine's home once per call. Never
raises except the refusal.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Final

from platterpus.adapters.rip_backend import RipError
from platterpus.export_redaction import names_a_home, this_machines_homes

log = logging.getLogger(__name__)

#: cyanrip's long-only option, as P1 of `.39` rebuilt's provider contract spells
#: it (`round-46-lap-03-provider-contract-g8e710b4.md:71`).
STOP_TRACK_FILE_FLAG: Final[str] = "--stop-track-file"
#: Linux's PATH_MAX: a longer path is not one the ripper can open.
MAX_PATH_BYTES: Final[int] = 4096


def stop_track_file_problem(path: object, homes: Sequence[str] = ()) -> str:
    """``""`` for a path the option may be given, else what is wrong with it.

    The one check, pure and testable, read by the argv chokepoint and by the rip
    worker before it makes the file (CLAUDE.md: validate every output to a
    dependency, by a pure function). ``homes`` are this machine's home folders
    (``export_redaction.this_machines_homes``), checked on top of the shape.
    Never raises.
    """
    if not isinstance(path, str) or not path:
        return "an empty name, which cyanrip refuses (exit 64)"
    if not path.startswith("/"):
        return (
            "a relative name, which would name a different file in each pass's "
            "folder (the securing pass and the chase run in temporary ones)"
        )
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in path):
        return "a control character or a line break, which no file we make holds"
    if len(path.encode("utf-8", errors="replace")) > MAX_PATH_BYTES:
        return f"longer than {MAX_PATH_BYTES:,} bytes, Linux's longest path"
    if names_a_home(path, homes=homes):
        return (
            "in a home folder, which cyanrip would copy into the log it signs "
            "(its Invoked as: line), where no export can take it out"
        )
    return ""


def stop_track_file_args_for_build(build_tag: str, path: str) -> list[str]:
    """``["--stop-track-file", <path>]`` for a build that lists it, else ``[]``.

    ``""`` asks for no stop file and gives ``[]``. Any other ``path`` must pass
    :func:`stop_track_file_problem` against this machine's homes, or
    :class:`RipError` is raised whatever the build, with a log line; then the
    build gate decides whether it is sent.
    """
    if path == "":
        return []
    problem = stop_track_file_problem(path, this_machines_homes())
    if problem:
        log.error("refusing a --stop-track-file path that is %s: %r", problem, path)
        raise RipError(f"refusing a --stop-track-file path that is {problem}")
    from platterpus.deps import fork_source

    if not fork_source.accepts_stop_track_file(build_tag):
        return []
    return [STOP_TRACK_FILE_FLAG, path]
