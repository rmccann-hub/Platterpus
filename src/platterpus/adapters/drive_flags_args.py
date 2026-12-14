# SPDX-License-Identifier: GPL-3.0-only
"""The words of cyanrip ``.37``'s three new options, which route sends each, and their gates.

Our round 44 lap 4 S10 promised the fork what our release for ``.37`` sends. Each
option is long-only, takes no value, and is sent ONLY to a build whose provider
contract lists it (``fork_source.accepts_overwrite_existing`` /
``accepts_lock_tray`` / ``accepts_read_c2``): cyanrip refuses an option it does
not know, and every availability probe reads a refused run as a missing ripper.

**``--overwrite-existing``** (the fork's round 44 lap 3 S33, lap 5 S6). From
``.37``, a rip that would overwrite a file already in its folder refuses, at
exit 64, with a sentence naming the file, unless it is given this. ``.36`` takes it
as a no-op. We send it on exactly two routes:

* a rip OUR overwrite guard has cleared: the person (or a script's
  ``answer-dialog``) pressed **Replace** in ``_confirm_known_overwrite``
  (``ui/main_window_rip.py``), which sets ``RipParameters.overwrite_existing``;
* OUR OWN re-read of a rip we started: a read-speed ladder retry, which rips into
  the folder the pass before it wrote, and the securing pass and the
  verified-read chase, which read into a fresh temporary folder of ours.

Every other route (a rip whose folder the guard found empty, "Rip to a new
folder", an unknown-album rip, a script's ``cyanrip`` step) never sends it, so
``.37``'s own refusal stays the backstop for a file we did not know was there.

**``--lock-tray``** (their lap 3 S18, our R223, EAC's "lock the drive tray during
extraction"). Sent on every app rip, every pass. cyanrip says in its log whether
the drive held the lock (``Tray lock:``, ``parsers/cyanrip_run_notes.py``); a
drive that refuses it is a measurement in our report (``tray_lock_report.py``),
never a failure, since the read itself is unchanged.

**``--read-c2``** (their lap 3 S17, our lap 2 S19). NEVER from an app rip: the
rip argv chokepoint refuses it (:func:`assert_no_read_c2`). Only the round's
``drivecap.txt`` and ``drivespeed.txt`` send it, through the ``(read-c2)``
placeholder (``uiscript/script.py``). It needs ``--diagnostics`` (exit 64 without
it, ``cyanrip@a815ed3:src/cyanrip_main.c:4432``), which
:func:`read_c2_problem` checks on any argv.

**``--measure-accurate-stream``** (the fork's round 45 lap 9 S10, ``.38``, their
US-73 and our P3). NEVER from an app rip, either: it re-reads one span of the
disc five times before the rip and prints ``Accurate stream measured:``
(``accurate_stream_measured.py`` reads it), seconds of extra drive I/O that a
rip does not need. The rip argv chokepoint refuses it
(:func:`assert_no_measure_accurate_stream`). One script step sends it (TASKS
R342, the fork's HW-30): the Full acceptance run's U3, through the
``(measure-accurate-stream)`` placeholder, which expands only for a build in
``fork_source.BUILD_TAGS_ACCEPTING_MEASURE_ACCURATE_STREAM`` (held to each
filed provider contract, as ``(read-c2)``'s set is), and whose line then passes
the same chokepoint every scripted argv passes (``sanitise_cyanrip_args`` ->
``assert_metadata_lookup_disabled``), so it is the route the chokepoint allows,
not one around it.

Pure apart from the import of the gates; never raises except a caller's error.
"""

from __future__ import annotations

from typing import Final

from platterpus.adapters.rip_backend import RipError
from platterpus.diagnostics_record import DIAGNOSTICS_FLAG

#: cyanrip's long-only options, as P1 of `.37`'s provider contract spells them
#: (`round-44-lap-05-provider-contract-g01fbb78.md`, lines 91, 67 and 66).
OVERWRITE_EXISTING_FLAG: Final[str] = "--overwrite-existing"
LOCK_TRAY_FLAG: Final[str] = "--lock-tray"
READ_C2_FLAG: Final[str] = "--read-c2"
#: `.38`'s measurement of accurate stream, long-only, no value: P1 line 58 of the
#: fork's provider contract at `cyanrip@6366c078:PROVIDER-CONTRACT.md:58`
#: (`GEN_OPT_ONE` at `cyanrip@6366c078:src/cyanrip_main.c:4467`).
MEASURE_ACCURATE_STREAM_FLAG: Final[str] = "--measure-accurate-stream"
#: `.38`'s START STOP UNIT at exit, long-only, no value: P1 line 69 of the fork's
#: provider contract (`round-45-lap-09-provider-contract-g43349d5.md`), HW-27.
STOP_DISC_AT_EXIT_FLAG: Final[str] = "--stop-disc-at-exit"


def _refuse_non_bool(name: str, value: object) -> None:
    """A consent is a bool. Anything else is a caller's error, raised, never read."""
    if not isinstance(value, bool):
        raise RipError(
            f"refusing {name}={value!r}: it is a yes or no (True or False), and "
            "reading anything else as one could overwrite a rip nobody agreed to"
        )


def overwrite_existing_args(build_tag: str, consent: bool) -> list[str]:
    """``["--overwrite-existing"]`` when ``consent`` and the build lists it, else ``[]``.

    ``consent`` is True only on the two routes the module docstring names; the
    caller decides that, this decides whether the build can be told.
    """
    _refuse_non_bool("overwrite_existing", consent)
    if not consent:
        return []
    from platterpus.deps import fork_source

    if not fork_source.accepts_overwrite_existing(build_tag):
        return []
    return [OVERWRITE_EXISTING_FLAG]


def overwrite_on_album_pass(*, consented: bool, attempt: int) -> bool:
    """Whether album pass number ``attempt`` (from 1) may replace files. Never raises.

    The first pass: only with the person's Replace (``consented``). A later pass is
    a read-speed ladder retry, which steps only after a pass that finished reading
    and wrote its own log (``ladder_trigger.judge_step_down``), into this same
    folder, so the files there are this rip's own and replacing them is the retry's
    purpose. A pass refused for an existing file never finishes reading, so it
    never leads to a retry that would replace someone else's files.
    """
    if consented is True:
        return True
    return isinstance(attempt, int) and not isinstance(attempt, bool) and attempt > 1


def lock_tray_args(build_tag: str, wanted: bool) -> list[str]:
    """``["--lock-tray"]`` when ``wanted`` and the build lists it, else ``[]``."""
    _refuse_non_bool("lock_tray", wanted)
    if not wanted:
        return []
    from platterpus.deps import fork_source

    return [LOCK_TRAY_FLAG] if fork_source.accepts_lock_tray(build_tag) else []


def lock_tray_args_for_build(build_tag: str) -> list[str]:
    """``["--lock-tray"]`` for a build that lists it; a script's ``(lock-tray)``."""
    return lock_tray_args(build_tag, True)


def read_c2_args_for_build(build_tag: str) -> list[str]:
    """``["--read-c2"]`` for a build that lists it, else ``[]``; a script's ``(read-c2)``.

    Never called by the rip argv builder (:func:`assert_no_read_c2` refuses it there).
    """
    from platterpus.deps import fork_source

    return [READ_C2_FLAG] if fork_source.accepts_read_c2(build_tag) else []


def measure_accurate_stream_args_for_build(build_tag: str) -> list[str]:
    """``["--measure-accurate-stream"]`` for a build that lists it, else ``[]``.

    A script's ``(measure-accurate-stream)`` (TASKS R342). Never called by the
    rip argv builder: :func:`assert_no_measure_accurate_stream` refuses the flag
    there.
    """
    from platterpus.deps import fork_source

    if fork_source.accepts_measure_accurate_stream(build_tag):
        return [MEASURE_ACCURATE_STREAM_FLAG]
    return []


def stop_disc_at_exit_args_for_build(build_tag: str) -> list[str]:
    """``["--stop-disc-at-exit"]`` for a build that lists it, else ``[]``.

    A script's ``(stop-disc-at-exit)`` (the Full acceptance run's R4, the fork's
    T3). Never an app rip's: :func:`assert_no_stop_disc_at_exit` refuses it there.
    """
    from platterpus.deps import fork_source

    if fork_source.accepts_stop_disc_at_exit(build_tag):
        return [STOP_DISC_AT_EXIT_FLAG]
    return []


def overwrite_existing_args_for_build(build_tag: str) -> list[str]:
    """``["--overwrite-existing"]`` for a build that lists it, else ``[]``.

    A script's ``(overwrite-existing)`` (the Full acceptance run's H3, the fork's
    O): the step itself is the consent, so this is :func:`overwrite_existing_args`
    with it given, under the same gate the app's Replace uses.
    """
    return overwrite_existing_args(build_tag, True)


def read_c2_problem(argv: list[str]) -> str:
    """Why ``argv`` must not run because of ``--read-c2``, or ``""``. Never raises.

    ``--read-c2`` without ``--diagnostics``: cyanrip refuses the pair at exit 64
    (*"--read-c2 needs --diagnostics: the C2 pointers are kept only in the
    record!"*, the fork's round 44 lap 5 S8), so we refuse it first.
    """
    words = [w for w in argv if isinstance(w, str)]
    if READ_C2_FLAG not in words:
        return ""
    # Only the long spelling: `.37`, the one build with `--read-c2`, refuses `-j`.
    if DIAGNOSTICS_FLAG in words:
        return ""
    return (
        f"{READ_C2_FLAG} without --diagnostics: cyanrip keeps the C2 pointers only "
        "in the --diagnostics record and refuses the pair (exit 64); add "
        "(diagnostics) to the line"
    )


def assert_no_read_c2(argv: list[str]) -> None:
    """Refuse ``--read-c2`` in an app rip's argv (our lap 2 S19, lap 4 S10).

    Called by the rip argv chokepoint. The flag changes the drive's I/O on every
    sector, so it stays the drive scripts' until a round says otherwise.
    """
    if READ_C2_FLAG in argv:
        raise RipError(
            f"refusing an app rip with {READ_C2_FLAG}: it is sent only from the "
            "drive scripts (drivecap.txt, drivespeed.txt), never from a rip"
        )


def assert_no_measure_accurate_stream(argv: list[str]) -> None:
    """Refuse ``--measure-accurate-stream`` in an app rip's argv (round 45 lap 9 S10).

    Called by the rip argv chokepoint. The measurement adds drive reads before
    every rip that a rip does not need, so the app's rips do not send it; a run
    that wants the measurement asks for it outside the rip path.
    """
    if MEASURE_ACCURATE_STREAM_FLAG in argv:
        raise RipError(
            f"refusing an app rip with {MEASURE_ACCURATE_STREAM_FLAG}: the app's "
            "rips do not measure accurate stream; only a drive test may ask for it"
        )


def assert_no_stop_disc_at_exit(argv: list[str]) -> None:
    """Refuse ``--stop-disc-at-exit`` in an app rip's argv (our round 45 lap 2 S25).

    Called by the rip argv chokepoint. Stopping the disc as cyanrip exits is a
    measurement's start line (an hour's cooling), never something a rip does;
    the next rip would spin the disc up again for nothing.
    """
    if STOP_DISC_AT_EXIT_FLAG in argv:
        raise RipError(
            f"refusing an app rip with {STOP_DISC_AT_EXIT_FLAG}: the app's rips "
            "do not stop the disc; only a drive test may ask for it"
        )
