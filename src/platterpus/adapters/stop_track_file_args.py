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
chokepoint*): it must be absolute, since the securing pass and the chase run in
temporary folders and a relative name would name a different file in each; it
may not carry a control character or a newline; and it is bounded at Linux's
4,096-byte path. A caller error raises, it is never dropped: a silent drop would
leave a button that writes to a file nobody reads.

**Sent only to a build that lists it** (``fork_source.accepts_stop_track_file``):
cyanrip refuses an option it does not know, and every availability probe reads a
refused run as a missing ripper. Any other build gets nothing, and the window says
why the control is greyed out.

Pure apart from the import of the gate; never raises except the refusal.
"""

from __future__ import annotations

from typing import Final

from platterpus.adapters.rip_backend import RipError

#: cyanrip's long-only option, as P1 of `.39` rebuilt's provider contract spells
#: it (`round-46-lap-03-provider-contract-g8e710b4.md:71`).
STOP_TRACK_FILE_FLAG: Final[str] = "--stop-track-file"
#: Linux's PATH_MAX: a longer path is not one the ripper can open.
MAX_PATH_BYTES: Final[int] = 4096


def stop_track_file_problem(path: object) -> str:
    """``""`` for a path the option may be given, else what is wrong with it.

    The one check, pure and testable, read by the argv chokepoint (CLAUDE.md:
    validate every output to a dependency, by a pure function). Never raises.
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
    return ""


def stop_track_file_args_for_build(build_tag: str, path: str) -> list[str]:
    """``["--stop-track-file", <path>]`` for a build that lists it, else ``[]``.

    ``""`` asks for no stop file and gives ``[]``. Any other ``path`` must pass
    :func:`stop_track_file_problem`, or :class:`RipError` is raised whatever the
    build; then the build gate decides whether it is sent.
    """
    if path == "":
        return []
    problem = stop_track_file_problem(path)
    if problem:
        raise RipError(f"refusing a --stop-track-file path that is {problem}")
    from platterpus.deps import fork_source

    if not fork_source.accepts_stop_track_file(build_tag):
        return []
    return [STOP_TRACK_FILE_FLAG, path]
