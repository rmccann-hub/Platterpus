"""Backend-neutral ripping interface and shared subprocess plumbing.

`RipBackend` is the abstract base class with the operations the GUI needs;
the active implementation is `CyanripImpl` in `cyanrip_backend.py`, selected by
`composition.build_backend`. (A second backend was supported historically; the
ABC is kept deliberately backend-neutral so another engine could be slotted in
behind it — implement this interface and wire it into `build_backend`.)

This module holds only the pieces every backend shares — the ABC, the rip
handle, the metadata dataclasses, the `RipError` exception, and `run_capture`
— so a concrete backend module depends on *this*, not on a sibling backend.

The adapters are deliberately thin: they build argv, run subprocess, and hand
stdout to the parsers in `platterpus.parsers`. They do NOT parse output inline.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

# Re-exported deliberately (`as DiscInfo`): the UI imports DiscInfo from this
# module because the backend ABC is the seam it depends on, not the parser.
# The explicit form is what makes that legal under `no_implicit_reexport`.
from platterpus import diagnostics
from platterpus.adapters.ripper_log_verify import LogVerification
from platterpus.classical_tags import ClassicalTags
from platterpus.deps.container_identity import DEFAULT_CONTAINER_NAME
from platterpus.killable import KillableCommand, was_cancelled
from platterpus.parsers.cd_info import DiscInfo as DiscInfo
from platterpus.parsers.drive_list import DriveDescriptor
from platterpus.still_moving import STILL_WORKING, StillMoving

if TYPE_CHECKING:  # only the return types of optional methods
    from platterpus.adapters.speed_check_probe import SpeedCheckReading
    from platterpus.drive_declarations import DeclarationsReading

log = logging.getLogger(__name__)


def _kill_group(proc: subprocess.Popen[str], sig: int) -> int | None:
    """Send `sig` to the subprocess's whole process group.

    A ripper spawns children (the `~/.local/bin/<tool>` wrapper →
    distrobox/podman → the in-container ripper → libcdio/cdparanoia, the
    actual disc reader). Signalling only the parent leaves the reader running,
    so the drive keeps spinning. Because we launch these processes with
    `start_new_session=True`, the parent is a group leader and one killpg()
    reaches the whole tree. Falls back to the single process if the group
    can't be addressed.

    NOTE: the in-*container* reader (under podman) is a separate process tree;
    podman doesn't always forward the signal instantly, so the drive can take
    a moment to spin down even after this. It does stop — just not always
    immediately.

    Returns the process group it signalled, or ``None`` when it signalled only the
    single process (the fallback) or nothing (the process had already exited). The
    caller records what a SIGTERM reached, because a second signal to the same
    cyanrip is not a repeat of the first (``drive_control.second_signal_refusal``).
    """
    if proc.poll() is not None:
        return None
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, sig)
        return pgid
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.send_signal(sig)
        except (ProcessLookupError, OSError):
            pass
    return None


class RipError(Exception):
    """Raised when a ripper subprocess fails in an actionable way.

    The message holds the last stderr line the tool emitted (or its stdout
    fallback) so the GUI can surface something meaningful to the user. The
    full output is available on `.output` for logging. Backend-agnostic: any
    backend's adapter raises this.
    """

    def __init__(self, message: str, output: str = "") -> None:
        super().__init__(message)
        self.output: str = output


class ProbeCancelled(RipError):
    """A probe Platterpus stopped itself (a rescan, a stopped script): no answer.

    A :class:`RipError`, so every caller's handling is unchanged; its message says
    who stopped it, where a bare ``exit -9`` read as the ripper failing.
    """


# **One killable slot per logical operation**, module-level so `cancel()` is
# reachable from the GUI thread without plumbing a handle through every caller.
#
# `INFO_PROBE` is the disc probe (`cyanrip -I`, `CyanripImpl.disc_info`);
# `SCRIPT_RIPPER_STEP` the test script's `cyanrip` verb (TASKS R371, below);
# `RIPPER_VERSION_PROBE` is the version/build-tag probe
# (`CyanripImpl.version`, which a rip's start, `--verify-log`, `--doctor` and the
# `install-ripper` verb all reach).
#
# **They were one slot until 2026-11-05, and that was a defect, not a
# simplification.** The old comment said "only one such probe is ever in flight";
# it was not true, because the version probe is not a disc probe and nothing
# serialised the two. Sharing a slot made each operation's cancel reach the other
# (a rescan could kill a rip's build-tag read), and, with the slot then holding
# one child, an overlapping run could strand the other's child where no cancel
# could find it (`killable.KillableCommand._live`). The slot now tracks every live
# child, and the two operations no longer share one.
INFO_PROBE: KillableCommand = KillableCommand("ripper info probe")
RIPPER_VERSION_PROBE: KillableCommand = KillableCommand("ripper version probe")
#: The test script's `cyanrip` verb (TASKS R371). It shared `INFO_PROBE` until
#: 2026-12-19, so a script rip killed at its limit was logged as *ripper info
#: probe* and a rescan's cancel killed a script's step. Every path that stops a
#: script step (`ScriptRunner.stop`, its overdue kill) calls
#: :func:`cancel_script_ripper_step`.
SCRIPT_RIPPER_STEP: KillableCommand = KillableCommand("test script cyanrip step")
#: Set up drive's offset search (``cyanrip -f``, TASKS R150): its own slot, so
#: *Skip check* stops it without touching a disc read or a version probe.
OFFSET_SEARCH_PROBE: KillableCommand = KillableCommand("ripper offset search")
#: Set up drive's read of the drive's declarations (``cyanrip -I
#: --read-vendor-settings``, TASKS R152): its own slot, stopped with the others.
DECLARATIONS_PROBE: KillableCommand = KillableCommand("ripper drive declarations")
#: Set up drive's timed reads (``adapters/speed_check_probe``, TASKS R457).
SPEED_PROBE: KillableCommand = KillableCommand("ripper speed check")

#: Which slot a :func:`run_capture` call runs in. A name rather than the slot
#: object so the slot is looked up when the call is made: a test that swaps a
#: module-level slot for its own (``monkeypatch.setattr(rip_backend,
#: "INFO_PROBE", ...)``) is then honoured, where a default argument would have
#: bound the original at import.
ProbeSlot = Literal["info", "version", "offset", "declarations", "script", "speed"]


def _slot(which: ProbeSlot) -> KillableCommand:
    """The module-level slot named ``which``, read at call time (see :data:`ProbeSlot`)."""
    if which == "offset":
        return OFFSET_SEARCH_PROBE
    if which == "declarations":
        return DECLARATIONS_PROBE
    if which == "script":
        return SCRIPT_RIPPER_STEP
    if which == "speed":
        return SPEED_PROBE
    return RIPPER_VERSION_PROBE if which == "version" else INFO_PROBE


def stop_if_cancelled_since(slot: ProbeSlot, cancels: int) -> None:
    """Raise :class:`ProbeCancelled` when ``slot`` was cancelled since ``cancels``.

    Asked between the two looks of one job (``disc_look.py``): the cancel that landed
    there found no child to kill, and covers no later run (``killable.cancels``).
    """
    if _slot(slot).cancels() != cancels:
        raise ProbeCancelled("cyanrip was stopped by Platterpus before it answered", "")


def cancels_of(slot: ProbeSlot) -> int:
    """How many cancels ``slot`` has had, for :func:`stop_if_cancelled_since`."""
    return _slot(slot).cancels()


def cancel_info_probe() -> None:
    """Stop every in-flight disc probe (:data:`INFO_PROBE`). Thread-safe, non-blocking.

    Exposed so a worker's ``cancel()`` can be real. `DiscInfoWorker` blocks inside
    `run_capture` for minutes on a slow drive (``still_moving.DISC_SCAN``), where
    `QThread.quit()` cannot reach it — so without this, cancelling was a flag nothing read.

    It does NOT reach a version probe: that is :func:`cancel_ripper_version_probe`, so a
    superseded disc probe can never take a rip's build-tag read down with it.
    """
    INFO_PROBE.cancel()


def cancel_ripper_version_probe() -> None:
    """Stop every in-flight ripper version probe. Thread-safe, non-blocking.

    The twin of :func:`cancel_info_probe` for :data:`RIPPER_VERSION_PROBE`: the
    ``install-ripper`` script verb's stop, whose helper thread blocks in
    ``CyanripImpl.version()`` after the install.
    """
    RIPPER_VERSION_PROBE.cancel()


def cancel_script_ripper_step() -> None:
    """Stop the test script's in-flight `cyanrip` step. Thread-safe, non-blocking."""
    SCRIPT_RIPPER_STEP.cancel()


def _raise_if_cwd_failed(
    tool_name: str, argv: list[str], cwd: Path | None, exc: OSError
) -> None:
    """Raise a :class:`RipError` naming the FOLDER if entering ``cwd`` failed.

    ``Popen`` reports a working directory it could not enter with the same
    exception types as a binary it could not run — ``FileNotFoundError`` for both
    — and sets ``exc.filename`` to whichever it was. Read that, rather than guess:
    without this, a rips folder on an unmounted disk was reported as *"cyanrip
    binary not found"*, which sends the reader to reinstall a ripper that is fine.
    Returns normally when the failure was not about ``cwd``.
    """
    if cwd is None or exc.filename is None:
        return
    if Path(os.fspath(exc.filename)) != cwd:
        return
    reason = exc.strerror or type(exc).__name__
    diagnostics.error(
        "deps.command_failed",
        f"{tool_name} could not be started in {cwd}: {reason}",
        tool=tool_name,
        argv=argv,
        exit_code=None,  # tri-state: nothing was launched, so nothing was reaped
        where="adapters.rip_backend.run_capture",
    )
    raise RipError(
        f"{tool_name} could not be started: its working folder {cwd} could not "
        f"be entered ({reason})"
    ) from exc


def run_capture(
    tool_name: str,
    binary: str,
    args: list[str],
    *,
    timeout: float,
    stdin_devnull: bool = False,
    cwd: Path | None = None,
    slot: ProbeSlot = "info",
    kill_is_planned: bool = False,
    on_line: Callable[[str], None] | None = None,
    moving: StillMoving | None = None,
    foreseen: Callable[[str], bool] | None = None,
) -> tuple[int, str]:
    """Run a one-shot ripper subprocess; return (returncode, combined output).

    The shared core of a backend's info/version probes. It deliberately does
    NOT raise on a non-zero exit — some callers (offset find) classify the
    output themselves — but it DOES raise a :class:`RipError` the GUI can
    surface for the three cases with no exit status worth classifying: a missing
    binary, a timeout, and a run our own cancel ended (:class:`ProbeCancelled`).

    The pieces that genuinely differ between backends are parameters, not
    forks: ``timeout``, ``tool_name`` (shapes the log line and the error
    messages), and ``stdin_devnull`` (cyanrip reads stdin and must have it
    closed; a tool that inherits stdin passes False, matching
    ``subprocess.run``'s default of ``stdin=None``).

    **Runs through :class:`platterpus.killable.KillableCommand` rather than
    ``subprocess.run``,** so the child can be killed by
    :func:`cancel_info_probe`. `subprocess.run` builds the `Popen` internally and
    never hands it out, which left every worker built on this with nothing to
    signal — the disc-info probe enters the container and can sit there for two
    minutes. The exceptions raised are unchanged, so callers are unaffected.

    ``cwd`` is where the child starts; ``None`` (every probe) keeps ours. The
    ripper resolves its relative ``-D``/``-F``/``-j`` paths there, so a caller
    whose invocation WRITES must name it — the app's own rip runs with
    ``cwd=output_dir`` for exactly this reason (``cyanrip_backend``). A ``cwd``
    that cannot be entered is reported as that, never as a missing binary: both
    arrive from ``Popen`` as the same exception type.

    ``slot`` names which killable slot the child runs in, and so which cancel
    reaches it: ``"info"`` (the default: the disc probe, stopped by
    :func:`cancel_info_probe`), ``"script"`` (the test script's verb, stopped by
    :func:`cancel_script_ripper_step`) or ``"version"`` (the version probe,
    stopped by :func:`cancel_ripper_version_probe`). One slot per logical operation,
    so cancelling one never kills the other.

    ``kill_is_planned`` is the CALLER's word that the timeout kill is the point
    (the acceptance run's X4, ``cyanrip-timeout 30 planned``; TASKS R390). The
    kill is then recorded as ``info``, saying it was planned, never as the
    ``error`` an unplanned timeout is: the owner's run of 2026-12-18 had its
    worst level set to error by its own planned kill. Declared, never read off
    the argv: the same command line can be killed on purpose or by accident.

    ``on_line`` hears each line as the ripper writes it, on a reading thread
    (:meth:`platterpus.killable.KillableCommand.run`); the result is the same.

    ``moving`` (in place of ``on_line``) judges the run by whether the drive still
    answers, not by its length, and ``timeout`` is then only the last bound
    (:mod:`platterpus.still_moving`, TASKS R532). The error says which limit it met.

    ``foreseen`` is asked of the output of a run that exited non-zero: True means the
    caller knows this refusal and has an answer to it, so it is recorded as ``info`` and
    not as a problem of the session's (a disc with no track 1, ``disc_look.py``).
    """
    argv: list[str] = [binary, *args]
    log.debug("%s: %s (cwd=%s)", tool_name, " ".join(argv), cwd or "inherited")
    try:
        proc = _slot(slot).run(
            argv,
            timeout=timeout,
            stdin_devnull=stdin_devnull,
            cwd=cwd,
            on_line=moving.hear if moving is not None else on_line,
            stop_early=moving.check if moving is not None else None,
        )
    except (NotADirectoryError, PermissionError) as exc:
        # Only a folder we were asked to enter is ours to explain; anything else
        # (a binary that is not executable) propagates exactly as before.
        _raise_if_cwd_failed(tool_name, argv, cwd, exc)
        raise
    except FileNotFoundError as exc:
        _raise_if_cwd_failed(tool_name, argv, cwd, exc)
        # RECORD BEFORE RAISING. The argv was logged at DEBUG, which `log.txt` does
        # not keep by default — so on a stock install a probe that could not find its
        # binary left the exception message and nothing else. `RipError` reaches a
        # dialog; the argv, which is what makes it reproducible by hand, did not.
        diagnostics.error(
            "deps.missing",
            f"{tool_name} could not be started: no binary at {binary}",
            tool=tool_name,
            argv=argv,
            exit_code=None,  # tri-state: nothing was launched, so nothing was reaped
            where="adapters.rip_backend.run_capture",
        )
        raise RipError(f"{tool_name} binary not found at {binary}") from exc
    except subprocess.TimeoutExpired as exc:
        # BOTH streams, merged, exactly as the success path below merges them.
        # `TimeoutExpired.output` is an alias for `.stdout` only, so reading it
        # alone dropped everything the tool wrote to stderr — and a tool that is
        # hanging writes its last useful line to stderr about as often as not.
        # `KillableCommand` now drains and attaches both after the kill; this is
        # the half that surfaces them.
        # DECODED DEFENSIVELY, because these are not always `str`. When the child
        # is unreapable the second drain never completes, so whatever CPython
        # attached on the original raise stays put — and that can be **bytes**,
        # since `Popen.communicate` populates the exception from the raw pipe
        # before text decoding. Concatenating bytes with str raises `TypeError`,
        # which would crash the diagnostic path at exactly the moment it is the
        # only thing left reporting. Found by revert-proving the capture fix: the
        # reverted run failed with `a bytes-like object is required, not 'str'`
        # rather than the clean assertion the test expected, and that surprise was
        # the finding.
        def _text(value: object) -> str:
            if isinstance(value, bytes):
                return value.decode("utf-8", errors="replace")
            return str(value) if value else ""

        captured = _text(getattr(exc, "stdout", None)) + _text(
            getattr(exc, "stderr", None)
        )
        gave_up = f"{tool_name} timed out after {timeout:.0f}s"
        if moving is not None:
            gave_up = (
                f"{tool_name} timed out after {moving.gone_s():.0f}s: "
                f"{moving.why or STILL_WORKING}"
            )
        if kill_is_planned:
            diagnostics.info(
                "deps.command_killed_as_planned",
                f"{tool_name} was killed after {timeout:.0f}s, as its caller "
                f"planned: the kill is the test, not a failure of {tool_name}",
                tool=tool_name,
                argv=argv,
                exit_code=None,  # tri-state: nothing was reaped here
                detail=diagnostics.bounded_output(captured),
                where="adapters.rip_backend.run_capture",
            )
            raise RipError(f"{tool_name} timed out after {timeout:.0f}s") from exc
        diagnostics.error(
            "deps.command_failed",
            f"{gave_up}{' and' if moving is None else '; it'} was killed — it never "
            f"reported an exit status"
            + (
                ""
                if captured
                else "; it had written nothing before the timeout, or the child "
                "was unreapable and nothing could be recovered"
            ),
            tool=tool_name,
            argv=argv,
            exit_code=None,
            detail=diagnostics.bounded_output(captured),
            where="adapters.rip_backend.run_capture",
        )
        raise RipError(gave_up) from exc
    output = (proc.stdout or "") + (proc.stderr or "")
    if was_cancelled(proc):
        # The -9 is the SIGKILL we sent, so it is recorded as ours: an `info`, never
        # `deps.command_failed`, which every rip report of the session would carry.
        message = f"{tool_name} was stopped by Platterpus before it answered"
        diagnostics.info(
            "deps.command_cancelled",
            f"{message}; this is not a failure of {tool_name}",
            tool=tool_name,
            argv=argv,
            exit_code=proc.returncode,
            detail=diagnostics.bounded_output(output),
            where="adapters.rip_backend.run_capture",
        )
        raise ProbeCancelled(message, output)
    if proc.returncode != 0 and foreseen is not None and foreseen(output):
        diagnostics.info(
            "deps.command_refused_as_foreseen",
            f"{tool_name} exited {proc.returncode}, a refusal Platterpus has an answer "
            f"to: {ripper_sentence(output) or 'see the detail'}",
            tool=tool_name,
            argv=argv,
            exit_code=proc.returncode,
            detail=diagnostics.bounded_output(output),
            where="adapters.rip_backend.run_capture",
        )
    elif proc.returncode != 0:
        # A non-zero probe is NOT necessarily a failure — some callers classify the
        # output themselves (the offset find reads a non-zero exit as a real answer),
        # which is why this is a warning rather than an error and why the raise is
        # still the caller's decision. But it must be *recorded*: a probe whose exit
        # code nobody looked at is how "the tool is missing" came to be reported for
        # a tool that was present and had merely rejected a flag.
        diagnostics.record_command_failure(
            "deps.command_failed",
            tool_name,
            argv,
            proc.returncode,
            diagnostics.bounded_output(output),
            # The ripper's own sentence leads, not only its number (TASKS R117:
            # "cyanrip exited 64" with "Offset is unset! ..." in the detail).
            message=f"{tool_name} exited {proc.returncode}"
            + (f": {said}" if (said := ripper_sentence(output)) else ""),
            severity=diagnostics.WARNING,
            where="adapters.rip_backend.run_capture",
        )
    return proc.returncode, output


def ripper_sentence(output: str) -> str:
    """The first line of ``output`` that is one of the ripper's diagnostics, or "".

    Judged by the parser's own predicate (``cyanrip_log.is_ripper_error_line``,
    the published-inventory matcher the rip worker also uses), so a failure
    record shows the dependency's sentence as the worker's failure hint would.
    Screened like any dependency output (``inbound_text.screen_line``). Never
    raises.
    """
    from platterpus.inbound_text import screen_line
    from platterpus.parsers.cyanrip_log import is_ripper_error_line

    for line in output.splitlines():
        if (stripped := line.strip()) and is_ripper_error_line(stripped):
            return screen_line(stripped).text
    return ""


#: At most this many of the ripper's next-step lines go beside its sentence: `.40`
#: prints two (the step, and how to report it), and an error is not a transcript.
_MAX_NEXT_STEPS: Final[int] = 3


def first_own_line(output: str) -> str:
    """The first line of ``output`` that is not the container's name alone, or "".

    Starting the stopped container prints its name (``ripping``) before the ripper has
    said a word, so "It said: ripping" is what a failure read as (TASKS R533). Never
    raises.
    """
    for line in output.splitlines():
        if (said := line.strip()) and said != DEFAULT_CONTAINER_NAME:
            return said
    return ""


def ripper_failure_words(output: str) -> str:
    """:func:`ripper_sentence`, then the next steps the ripper gave after it, or "".

    cyanrip follows some failures with what to do about them (``.37``'s S20,
    ``.38``'s US-62, ``.40``'s US-81: ``ripper_line_wordings``'s
    ``open_failure_cause``), and a disc read used to show the first line alone, so
    the person read *Unable to init cddap context!* and not the step under it.
    ``.40``'s *To report this, run the same command again with --diagnostics FILE*
    is shown in its own words too, with what does the same here beside it, since
    the person typed no command. Each line is screened. Never raises.
    """
    from platterpus import ripper_line_wordings as wordings
    from platterpus.inbound_text import screen_line

    said = ripper_sentence(output)
    if not said:
        return ""
    steps: list[str] = []
    for line in output.splitlines():
        text = line.strip()
        if wordings.is_report_with_record(text):
            steps.append(
                f"{screen_line(text).text} ({wordings.REPORT_WITH_RECORD_HERE})"
            )
        elif wordings.is_open_failure_cause(text):
            steps.append(screen_line(text).text)
    new = [step for step in dict.fromkeys(steps) if step != said]
    return " — ".join([said, *new[:_MAX_NEXT_STEPS]])


@dataclass(frozen=True)
class TrackTag:
    """One track's tags for a metadata-fed backend (cyanrip's `-t`).

    `number` is the 1-based track position. `title`/`artist` are the
    (possibly user-edited) values from the track table; `isrc` is the
    MusicBrainz-supplied recording ISRC (silent passthrough — not editable),
    empty when MB has none. `length_ms` is the MusicBrainz track duration in
    milliseconds (None when unknown) — a silent passthrough the ripper doesn't
    use, but the rip worker uses it to weight the overall progress bar by each
    track's real length (a long track is a bigger slice), which makes the ETA
    track wall-clock instead of oscillating per track. `classical` is the work
    and movement tags MusicBrainz's work relationships state (TASKS R213,
    `classical_tags.py`), a silent passthrough like `isrc`; empty when it
    states none.
    """

    number: int
    title: str = ""
    artist: str = ""
    isrc: str = ""
    length_ms: int | None = None
    classical: ClassicalTags = ClassicalTags()


@dataclass(frozen=True)
class RipMetadata:
    """The GUI's already-fetched album/track metadata, offered to the backend.

    Filled by the main window from the track table (the MusicBrainz lookup
    result plus any user edits) right before a rip starts. Backends that can
    be fed tags directly (cyanrip's `-a`/`-t`) use it so the rip needs no
    in-container network and the user's edits win.

    `tracks` holds :class:`TrackTag` entries, 1-based numbers. The album-level
    `genre` / `disc_number` / `total_discs` are MusicBrainz-supplied silent
    passthroughs (best-effort; defaults are harmless when MB has nothing).
    """

    album_artist: str = ""
    album_title: str = ""
    year: str = ""
    genre: str = ""
    disc_number: int = 1
    total_discs: int = 1
    # Release identifiers — MusicBrainz-supplied silent passthroughs (best-effort;
    # "" when MB has none). Written as tags so the library entry carries the
    # disc's canonical identifiers (Picard-style CATALOGNUMBER / BARCODE / LABEL).
    catalog_number: str = ""
    barcode: str = ""
    label: str = ""
    tracks: tuple[TrackTag, ...] = ()


class RipHandle:
    """Handle to a running rip subprocess.

    Exposes line-streaming, blocking wait, and cancellation. Doesn't know
    where the backend writes the `.log` file — the rip worker locates that
    itself by scanning `output_dir` after the process exits.
    """

    def __init__(self, process: subprocess.Popen[str], build_tag: str = "") -> None:
        self._process: subprocess.Popen[str] = process
        # The build tag from the ripper's version banner, read by the backend just
        # before it spawned this process (the same read that gates the argv's
        # capability flags). Kept because what an exit code MEANS depends on the
        # build (`ripper_exit_class`): from fork release 36 a 74 is "the disc or
        # drive failed", before it every failure is 1. "" when no banner was read,
        # which classifies as not determined rather than as either convention.
        self.build_tag: str = build_tag

    @property
    def argv(self) -> tuple[str, ...]:
        """The exact command line this handle's process was spawned with.

        Read off ``Popen.args`` rather than being passed in separately, so it is
        the argv the OS actually received and cannot drift from it. Backends
        that build argv in pieces therefore need no extra bookkeeping.

        The rip worker records this into the report: a failed rip whose report
        does not carry the command line cannot be reproduced by hand, and the
        one argument defect that has killed a whole rip so far (an out-of-range
        ``-t``) was diagnosed only because the maintainer uploaded their own
        files.
        """
        args = self._process.args
        if isinstance(args, (str, bytes)):
            return (args.decode() if isinstance(args, bytes) else args,)
        return tuple(
            a.decode() if isinstance(a, bytes) else str(a)
            for a in args  # type: ignore[union-attr]  # Popen.args is a sequence here
        )

    def log_lines(self) -> Iterator[str]:
        """Yield the ripper's combined stdout/stderr lines as they come.

        Iteration ends when the ripper closes its stream (i.e. exits).
        Call `.wait()` afterward to harvest the exit code.
        """
        assert self._process.stdout is not None  # noqa: S101 — narrows for mypy; the ripper is always started with stdout=PIPE
        for line in self._process.stdout:
            yield line.rstrip("\n")

    def wait(self, timeout: float | None = None) -> int:
        """Block until the ripper exits; return its exit code."""
        return self._process.wait(timeout=timeout)

    @property
    def pid(self) -> int:
        """The spawned process's PID: the ripper itself on a native install, the
        host wrapper behind Distrobox. Read by the rip worker to record which
        process its SIGTERM reached."""
        return self._process.pid

    def terminate(self) -> int | None:
        """Request cancellation WITHOUT blocking — SIGTERM the group and return.

        This is what a GUI-thread cancel calls: it must never wait (a wedged
        drive ioctl leaves the ripper in an uninterruptible sleep, and blocking
        on it would freeze the window — CLAUDE.md never-block rule). The caller's
        own off-GUI-thread ``wait()`` reaps the terminated process, escalating to
        SIGKILL if it outlives the grace (``RipWorker._reap_ripper``). Safe to
        call after exit. Returns the process group signalled (see
        :func:`_kill_group`).
        """
        if self._process.returncode is not None:
            return None
        return _kill_group(self._process, signal.SIGTERM)

    def kill(self, timeout: float = 5.0) -> int | None:
        """SIGKILL the group and wait, bounded: the escalation for a ripper that
        has ALREADY had its one SIGTERM.

        :meth:`cancel` starts with a SIGTERM, which for a cyanrip our cancel
        already signalled is its second signal: it `_exit()`s with no log footer,
        the same loss a SIGKILL causes. So once the grace is spent the escalation
        is this alone (``RipWorker._reap_ripper``). Blocks for up to ``timeout``,
        so never on the GUI thread. Returns the exit code, or ``None`` if even
        SIGKILL could not reap it (a reader in D state).
        """
        if self._process.returncode is not None:
            return self._process.returncode
        _kill_group(self._process, signal.SIGKILL)
        try:
            return self._process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            log.error(
                "ripper survived SIGKILL for %.1fs — it is almost certainly "
                "blocked in an uninterruptible drive ioctl (D state). Abandoning "
                "the reap.",
                timeout,
            )
            return None

    def cancel(
        self, term_timeout: float = 5.0, kill_timeout: float = 5.0
    ) -> int | None:
        """Cancel the rip. SIGTERM first, then SIGKILL after the timeout.

        Blocks for up to ``term_timeout + kill_timeout`` — so it MUST NOT be called
        on the GUI thread (use :meth:`terminate` there). Safe to call repeatedly.

        Returns the exit code, or **``None`` if the process could not be reaped**
        even after SIGKILL. That return is not paranoia: a reader wedged in a drive
        ioctl sits in uninterruptible sleep (``D`` state) where *no* signal,
        SIGKILL included, can land, and this project has hit wedged drives on real
        hardware repeatedly. The previous version ended with a bare
        ``self._process.wait()``, which in that state blocks forever — on the rip
        worker's thread, which then never finishes, which then gets abandoned at
        shutdown. Returning ``None`` lets the caller log it and move on with the
        process leaked rather than the app hanging.
        """
        if self._process.returncode is not None:
            return self._process.returncode

        _kill_group(self._process, signal.SIGTERM)
        try:
            return self._process.wait(timeout=term_timeout)
        except subprocess.TimeoutExpired:
            log.warning(
                "ripper did not exit %.1fs after SIGTERM — sending SIGKILL",
                term_timeout,
            )
        _kill_group(self._process, signal.SIGKILL)
        try:
            return self._process.wait(timeout=kill_timeout)
        except subprocess.TimeoutExpired:
            log.error(
                "ripper survived SIGKILL for %.1fs — it is almost certainly "
                "blocked in an uninterruptible drive ioctl (D state). Abandoning "
                "the reap; the process will be cleaned up by the OS when the "
                "ioctl returns or the drive is reset.",
                kill_timeout,
            )
            return None

    @property
    def returncode(self) -> int | None:
        return self._process.returncode


# --- Abstract base ----------------------------------------------------------


class RipBackend(ABC):
    """Abstract base for any CD-ripping backend.

    A new backend is added by implementing this interface and wiring it into
    `composition.build_backend`.
    """

    @abstractmethod
    def list_drives(self) -> list[DriveDescriptor]:
        """Return all drives the backend can see, parsed."""

    @abstractmethod
    def disc_info(
        self,
        drive: str,
        *,
        every_track: bool = False,
        on_words: Callable[[str], None] | None = None,
    ) -> DiscInfo:
        """Return TOC/MB-disc-ID info for the disc currently in `drive`.

        ``every_track`` asks for each track's own text too, which on a slow drive takes
        minutes. ``on_words`` hears a sentence to show while a read takes long.
        """

    @abstractmethod
    def rip(
        self,
        drive: str,
        release_id: str,
        output_dir: Path,
        track_template: str,
        unknown: bool = False,
        cover_art: str = "",
        max_retries: int = 5,
        secure_rerip_matches: int = 0,
        force_overread: bool = False,
        read_offset_override: int | None = None,
        metadata: RipMetadata | None = None,
        disc_track_total: int | None = None,
        read_speed: int = 0,
        only_tracks: tuple[int, ...] = (),
        prefer_disc_isrc: bool = False,
        reread_time_limit_s: int | None = None,
        reread_until_accuraterip: int | None = None,
        overwrite_existing: bool = False,
        lock_tray: bool = False,
        stop_track_file: str = "",
    ) -> RipHandle:
        """Begin a rip. `release_id` is an MBID, never an interactive prompt.

        `metadata` is the GUI's already-fetched album/track tags (see
        :class:`RipMetadata`). `read_offset_override`, when set, applies that
        read offset for this rip (cyanrip's `-s`). `cover_art` (one of the
        backend's accepted values, or "" to skip) and `max_retries` map to the
        matching rip flags — the EAC bit-perfect parity gaps (KDD-13).
        `secure_rerip_matches`, when > 0, is cyanrip's `-Z N` (re-read a track
        until N+1 reads are identical) for marginal discs. `force_overread`,
        when True, asks the drive to read into the lead-in/lead-out (cyanrip's
        `-O`) instead of zero-padding the offset-shifted edge samples — opt-in,
        drive-dependent. `prefer_disc_isrc` asks a ripper that supports it to tag
        each track with the ISRC its disc carries over the one in `metadata`
        (cyanrip's `--prefer-disc-isrc`); a backend that cannot ignores it. `read_speed`, when
        > 0, caps the drive read speed for this pass (cyanrip's `-S N`); 0 lets
        the drive pick its maximum. The adaptive ladder feeds slower values here
        on a re-rip (see :mod:`platterpus.read_speed_ladder`). `only_tracks`, when
        non-empty, rips ONLY those (1-based) track numbers (cyanrip's `-l`) — used
        by the per-track auto-fix re-rip; empty rips the whole disc.
        `reread_time_limit_s`, when set, bounds each track's `-Z` re-reads by time
        (cyanrip's `--reread-time-limit`, round 39); it needs `secure_rerip_matches`
        > 0, and a backend or build that cannot honour it sends nothing, so the
        count alone bounds the pass. `reread_until_accuraterip`, when set, is the
        AccurateRip confidence past whose disagreement a `-Z` agreement does not
        end a track (cyanrip's `--reread-until-accuraterip`, `.31`), under the same
        `-Z` rule and build gate. `overwrite_existing` says the caller may
        replace files already in the rip's folder (the person's Replace, or our
        own re-read; cyanrip's `--overwrite-existing`), and `lock_tray` asks the
        drive to hold its tray shut while the rip runs (`--lock-tray`); a backend
        or build that cannot honour either sends nothing. `stop_track_file`, when
        not empty, is the rip's own stop file, an absolute path in no home folder
        (R392): a track whose number it holds stops being read (cyanrip `.39`'s
        `--stop-track-file`, the window's *Stop this track*); a backend or build
        that cannot honour it sends nothing. The returned handle
        streams the backend's stdout and supports cancel.
        """

    @abstractmethod
    def version(self) -> str:
        """Return the backend's reported version string (raw, untrimmed)."""

    def verify_log(
        self, log_path: str | Path, *, writer_finished: bool = True
    ) -> LogVerification:
        """Ask the backend to verify a rip log **it** wrote, against **its** checksum.

        ``writer_finished`` is the caller declaring whether the process that writes
        this log has demonstrably stopped. It exists on the ABC rather than on one
        backend because it is a property of the *seam*, not of cyanrip: any ripper
        that writes its signature last has a window in which an absent signature
        means "not yet", and reporting that window as a failed verification is the
        2026-09-09 defect (see :mod:`platterpus.ripper_log_settle`).

        The point is independence. We already check the EAC-style log we write
        against the SHA-256 footer we compute, and the cyanrip fork correctly noted
        that a closed loop like that agrees with itself no matter what we did to
        anybody else's file — it reported the log "matches its own footer" on the
        very rip that shipped a cyanrip log the ripper itself would reject (round 7
        lap 10, H1/J3).

        **The default is an honest `not_determined`, not a silent pass.** CLAUDE.md
        rule 9 names an ABC concrete no-op the backend never overrode as a shipped
        false promise, so this default states *why* it could not answer rather than
        returning something a caller could read as success. `is_verified` is False
        for it.

        BLOCKING — it runs the backend binary. Never call it on the Qt main thread.
        """
        from platterpus.adapters.ripper_log_verify import (
            NOT_DETERMINED,
            LogVerification,
        )

        return LogVerification(
            verdict=NOT_DETERMINED,
            detail=(
                f"{type(self).__name__} does not implement log verification, so "
                f"{Path(log_path).name} was not checked against the ripper's own "
                "checksum — this is a gap in the backend, not a finding about the log"
            ),
            log_path=str(log_path),
        )

    # --- Optional capability flags ------------------------------------------

    def self_verifies_encode(self) -> bool:
        """True if the backend already proves each encoded file decodes back to
        the read PCM (so a separate post-rip FLAC verify would be redundant).

        Default False (the safe assumption: verify it ourselves). cyanrip
        (FFmpeg) does not self-verify, so it inherits False.
        """
        return False

    # `produces_max_compression_flac()` lived here until 2026-10-07. Its only
    # reader was the post-rip FLAC re-compress, removed with its setting.

    def native_output_formats(self) -> frozenset[str]:
        """The output formats (among the ones the GUI offers) this backend can
        produce *natively*, in one rip.

        Default ``{"flac"}``. cyanrip overrides to add the formats it emits
        directly via ``-o``.

        **Reserved seam (KDD-22):** the shipped multi-format feature uses a
        *transcode-always* model instead — every rip produces FLAC and a
        non-FLAC choice is a post-rip ffmpeg transcode
        (``adapters/transcode.py``), which always keeps the FLAC master. So
        nothing consumes this method for the rip today; it's kept for a future
        "let cyanrip encode natively and skip the transcode" optimization.
        """
        return frozenset({"flac"})

    # --- Optional drive-calibration capability ------------------------------
    # Deliberately NOT abstract: not every backend can auto-calibrate. The
    # drive-setup wizard treats NotImplementedError as "this backend can't do
    # it" rather than crashing.

    def analyze_drive(self, device: str) -> bool | None:
        """Profile the drive's audio cache (for the setup wizard).

        Returns True/False when the backend determines the cache can / cannot
        be defeated, or None if it ran but couldn't classify. Raises
        :class:`RipError` if no disc is present (it needs one to test).
        cyanrip has no cache line in its own log, but it CAN measure this via the
        libcdio ``cd-paranoia -A`` self-test (same read engine) — see
        ``CyanripBackend.analyze_drive`` / ``adapters/cache_probe.py`` (KDD-29).
        """
        raise NotImplementedError

    def read_drive_declarations(self, device: str) -> DeclarationsReading:
        """Read what ``device`` declares about itself, once at drive setup (R152).

        OPTIONAL, like the rest of this section: :class:`NotImplementedError`
        means this backend has no such probe, and setup goes on without it.
        Blocks for as long as the probe reads, so only the setup worker calls it.
        """
        raise NotImplementedError

    def supports_speed_check(self) -> bool:
        """Whether :meth:`check_read_speed` can run on this backend (TASKS R457)."""
        return False

    def check_read_speed(
        self,
        device: str,
        on_step: Callable[[str], None],
        should_stop: Callable[[], bool],
    ) -> SpeedCheckReading:
        """Measure whether ``device`` reads slower when asked to, OPTIONAL (R457).

        Several runs, about a minute and a half, so only a worker's thread calls it;
        ``should_stop`` is asked between them, and :meth:`cancel_setup` ends one.
        """
        raise NotImplementedError

    def cache_analysis_probe(self) -> str:
        """The words naming the probe :meth:`analyze_drive` runs, for the profile.

        ``""`` when unnamed. Kept beside the verdict so the drive profile and the
        EAC-layout log say which probe measured the cache, and when (R151, R163).
        """
        return ""

    def offset_search_detail(self) -> str:
        """How the last :meth:`find_offset` that succeeded was agreed, for the user.

        ``""`` when there is nothing to add. A companion, like
        :meth:`cache_analysis_detail`, so ``find_offset``'s ``int`` contract stays.
        """
        return ""

    def cache_analysis_detail(self) -> str:
        """Why the last :meth:`analyze_drive` returned ``None``, for the user.

        Returns ``""`` when the last analysis produced a verdict (or never ran).
        This is a *companion* to ``analyze_drive`` rather than a change to its
        ``bool | None`` contract, so a backend that doesn't implement cache analysis
        needs no change at all. Read it immediately after ``analyze_drive`` on the
        same thread (one setup run happens at a time).
        """
        return ""

    def supports_cache_analysis(self) -> bool:
        """Whether this backend can MEASURE the drive's audio-cache behaviour.

        Distinct from :meth:`supports_offset_detection` — a backend may be able
        to measure the cache verdict (``analyze_drive``) even when it can't
        auto-detect the read offset. Drives the setup wizard: when True, the
        wizard offers a cache-analysis action even for a backend whose offset
        finder is disabled. Default **False**; cyanrip overrides to True because
        the libcdio ``cd-paranoia -A`` probe speaks for its own read engine.
        """
        return False

    def supports_offset_detection(self) -> bool:
        """Whether this backend can genuinely MEASURE a drive's read offset.

        Drives the setup wizard's UI: when False, the wizard hides the "Detect"
        action entirely — rather than offer a button that can only fail — and
        relies on the bundled AccurateRip drive-model list + manual entry.
        Default **False**: a backend must actively prove it has a real,
        AccurateRip-based offset finder. cyanrip has one (``-f``) and overrides
        this to True from 2026-11-25 (TASKS R150, PLANNING KDD-50), after section
        O of the acceptance run graded it against the reference drive's known +667
        in every full-green run since 2026-10-07.
        """
        return False

    def find_offset(self, device: str) -> int:
        """Auto-detect the drive read offset in samples, signed — OPTIONAL.

        A backend that can genuinely measure a drive's read offset against
        AccurateRip may implement this; it must return a value it actually
        measured (never a default/echo) and raise :class:`RipError` if it could
        not (e.g. the inserted disc isn't in AccurateRip). Backends that cannot
        measure an offset leave this unimplemented — the drive-setup wizard
        treats :class:`NotImplementedError` as "this backend can't auto-detect"
        and relies on the bundled AccurateRip drive-model list + manual entry
        instead. cyanrip implements it through its ``-f`` since 2026-11-25
        (TASKS R150, KDD-50); a first integration was removed because it read a
        default 0 and overrode the correct list value.
        """
        raise NotImplementedError

    def cancel_setup(self) -> None:  # noqa: B027 — intentional optional no-op hook
        """Terminate an in-progress `analyze_drive`/`find_offset` subprocess.

        Default no-op (deliberately concrete, not abstract: most backends have
        nothing to cancel and shouldn't be forced to implement it). The
        host-setup wizard can stop a slow, disc-spinning detection process when
        the user closes the dialog — otherwise it keeps the optical drive busy
        long after the GUI is done with it.

        **A concrete no-op default is a trap, and it caught us.** A backend that
        *does* spin the disc inherits "cancel works" for free and nobody notices:
        the cyanrip backend ran a 600 s ``cd-paranoia -A`` and never overrode this,
        so the dialog's cancel silently did nothing for as long as the feature
        existed, while three separate docstrings said otherwise (fixed 2026-07-29).
        The default is still right for a backend with nothing to cancel — but if
        your backend starts a long-running process here, **overriding this is not
        optional**, and ``test_cyanrip_backend`` enforces that for the shipped one.
        """
