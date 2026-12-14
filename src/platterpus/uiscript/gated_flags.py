# SPDX-License-Identifier: GPL-3.0-only
"""``(lock-tray)``, ``(read-c2)`` and their kin: a ``cyanrip`` step's flags for the builds that list them.

**Why placeholders, not typed flags** (our round 44 lap 4 S10, the fork's lap 5
S8). The drive scripts run on whichever cyanrip the rig has: ``.35`` (FORK_PIN),
``.36`` or ``.37``, the build under review. cyanrip refuses an option it does not
know, so a script that typed ``--read-c2`` would refuse every rip on ``.35`` and
read as a broken ripper. Like ``(consumer)`` and ``(diagnostics)``
(``uiscript/script.py``'s ``expand_identity``), each placeholder is a WHOLE
argument that expands, under the same gate the app's argv builder uses
(``adapters/drive_flags_args.py``), to the flag for a build whose contract lists
it, and to nothing otherwise, with a note saying so beside the step.

* ``(lock-tray)`` → ``--lock-tray`` (``.37``), the fork's R223 build, as the app
  sends on every rip; ``drivecap.txt`` sends it on the rip it SIGKILLs (HW-26).
* ``(read-c2)`` → ``--read-c2`` (``.37``), never sent by an app rip, and only
  beside ``--diagnostics``, since cyanrip keeps the C2 pointers only in that
  record and refuses the flag without it (exit 64). When the same line's
  ``(diagnostics)`` expanded to nothing, ``(read-c2)`` expands to nothing too.
* ``(measure-accurate-stream)`` → ``--measure-accurate-stream`` (``.38``, TASKS
  R342, the fork's HW-30), never sent by an app rip (the rip argv chokepoint
  refuses it); the Full acceptance run's U3 sends it once, on a ``-I`` probe.
* ``(stop-disc-at-exit)`` → ``--stop-disc-at-exit`` (``.38``, the fork's S11 and
  T3), never sent by an app rip (the chokepoint refuses it); the Full acceptance
  run's R4 sends it once, on the ``-I`` probe that starts an hour's cooling.
* ``(overwrite-existing)`` → ``--overwrite-existing`` (``.36`` on, the gate the
  app's Replace uses), sent by the Full acceptance run's H3 on the third of three
  rips into one folder, the fork's O.

Pure; never raises.
"""

from __future__ import annotations

from typing import Final

from platterpus.adapters.drive_flags_args import (
    lock_tray_args_for_build,
    measure_accurate_stream_args_for_build,
    overwrite_existing_args_for_build,
    read_c2_args_for_build,
    read_c2_problem,
    stop_disc_at_exit_args_for_build,
)

#: A whole ``cyanrip`` argument that expands to ``--lock-tray`` where listed.
LOCK_TRAY_PLACEHOLDER: Final[str] = "(lock-tray)"
#: A whole ``cyanrip`` argument that expands to ``--read-c2`` where listed.
READ_C2_PLACEHOLDER: Final[str] = "(read-c2)"
#: A whole ``cyanrip`` argument that expands to ``--measure-accurate-stream``
#: where listed (TASKS R342).
MEASURE_ACCURATE_STREAM_PLACEHOLDER: Final[str] = "(measure-accurate-stream)"
#: ``--stop-disc-at-exit`` where listed (`.38`; the Full acceptance run's R4).
STOP_DISC_AT_EXIT_PLACEHOLDER: Final[str] = "(stop-disc-at-exit)"
#: ``--overwrite-existing`` where listed (`.36` on; the Full acceptance run's H3).
OVERWRITE_EXISTING_PLACEHOLDER: Final[str] = "(overwrite-existing)"


def expand_gated_flags(
    args: list[str], *, build_tag: str
) -> tuple[list[str], list[str]]:
    """``args`` with every gated placeholder expanded, and a note per one left empty.

    Run AFTER ``(diagnostics)`` has expanded, so ``(read-c2)`` can tell whether
    the line carries the record the pointers go into.
    """
    out: list[str] = []
    notes: list[str] = []
    who = build_tag or "(not determined)"
    for arg in args:
        if arg == LOCK_TRAY_PLACEHOLDER:
            words = lock_tray_args_for_build(build_tag)
            if not words:
                notes.append(
                    f"{LOCK_TRAY_PLACEHOLDER} sent nothing: the ripper build {who} "
                    "does not list --lock-tray, so this rip does not lock the tray"
                )
            out += words
        elif arg == READ_C2_PLACEHOLDER:
            words = read_c2_args_for_build(build_tag)
            if not words:
                notes.append(
                    f"{READ_C2_PLACEHOLDER} sent nothing: the ripper build {who} "
                    "does not list --read-c2, so this step reads no C2 pointers"
                )
            out += words
        elif arg == STOP_DISC_AT_EXIT_PLACEHOLDER:
            words = stop_disc_at_exit_args_for_build(build_tag)
            if not words:
                notes.append(
                    f"{arg} sent nothing: the ripper build {who} does not list "
                    "--stop-disc-at-exit, so the disc is left as cyanrip leaves it"
                )
            out += words
        elif arg == OVERWRITE_EXISTING_PLACEHOLDER:
            words = overwrite_existing_args_for_build(build_tag)
            if not words:
                notes.append(
                    f"{arg} sent nothing: the ripper build {who} does not list "
                    "--overwrite-existing, so this rip may not replace files"
                )
            out += words
        elif arg == MEASURE_ACCURATE_STREAM_PLACEHOLDER:
            words = measure_accurate_stream_args_for_build(build_tag)
            if not words:
                notes.append(
                    f"{MEASURE_ACCURATE_STREAM_PLACEHOLDER} sent nothing: the ripper "
                    f"build {who} does not list --measure-accurate-stream, so this "
                    "step measures no accurate stream"
                )
            out += words
        else:
            out.append(arg)
    # A `--read-c2` the placeholder added, on a line with no record: dropped, and
    # said. One TYPED by hand is left for the sanitiser to refuse, loudly.
    typed = "--read-c2" in args
    if READ_C2_PLACEHOLDER in args and not typed and read_c2_problem(out):
        out = [a for a in out if a != "--read-c2"]
        notes.append(
            f"{READ_C2_PLACEHOLDER} sent nothing: this line writes no --diagnostics "
            "record, and cyanrip keeps the C2 pointers only there"
        )
    return out, notes
