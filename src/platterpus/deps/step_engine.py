# SPDX-License-Identifier: GPL-3.0-only
"""Shared vocabulary for the host step-engines (setup + teardown).

Both arms of the host side of the dependency subsystem — ``host_setup.py``
(bootstrap) and ``host_teardown.py`` (the in-app uninstaller) — are idempotent,
cancellable, dry-run-capable step pipelines. They share the *same* small set of
types: the per-step outcome (:class:`StepStatus` / :class:`StepResult`), the
injected host-operations seam (:class:`CommandRunner` + its real
:class:`SubprocessRunner`), and the engine shape one worker drives them both
through (:class:`StepEngine`).

These used to live in ``host_setup.py``, which meant the *teardown* engine had to
import its core vocabulary from the *setup* engine — a backwards dependency. They
now live here so both engines (and the worker + dialogs that consume them) depend
on a shared base, not on each other.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol

from platterpus.logging_setup import console_summary

log = logging.getLogger(__name__)

# Generous timeout: a `dnf install` inside a fresh container or an image pull
# can legitimately take minutes.
_STEP_TIMEOUT_S: float = 1800.0

# How much of a command's output reaches the log. A container `dnf install` can
# emit thousands of lines; an unbounded dump would bury every other entry and make
# the log a user attaches to a bug report unreadable.
_OUTPUT_HEAD_LINES: int = 40
_OUTPUT_TAIL_LINES: int = 60
_OUTPUT_ELISION: str = "  … [{count} line(s) omitted] …"

# The longest single-line argument the TERMINAL shows whole. A real argv word is a
# few dozen characters; the longest ordinary one here is the distrobox installer's
# curl pipeline at about a hundred. Past this, the console shows the head and says
# how much more the log file holds.
_CONSOLE_ARG_CHARS: int = 160
_CONSOLE_ARG_HEAD: int = 80


def one_line_argv(argv: list[str]) -> str:
    """Render an argv as exactly one log line, losing nothing.

    **The problem this solves.** Several steps pass a multi-line shell script as
    a single ``sh -c`` argument. ``" ".join(argv)`` embeds those newlines
    verbatim, so one INFO record became ~100 physical lines — and because the
    log also goes to the terminal, ``--install-ripper`` appeared to print its own
    source code at the operator between progress rows. Reported from real use on
    2026-08-15: excellent diagnostics, unusable terminal output.

    **Why escaping and not truncating.** The obligation to record the exact argv
    is not negotiable — a run whose command we cannot reconstruct is a run we
    cannot diagnose, which is the gap that cost a diagnosis the same day. So
    nothing is dropped: newlines, tabs and carriage returns become their
    two-character escapes, which is reversible, greppable, and one line. A cap
    would have been easier and would have thrown away the middle of the script,
    where the interesting part lives.

    Arguments are separated by a space and left otherwise verbatim; this is a
    log line, not a shell-quoting round trip, and pretending otherwise would
    invite someone to paste it back into a terminal.
    """
    return " ".join(
        arg.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
        for arg in argv
    )


def console_argv(argv: list[str]) -> str:
    """An argv as ONE SHORT line for the terminal. The log file keeps the whole.

    **The problem this finishes.** :func:`one_line_argv` made the logged argv one
    line, and that fixed the log file. It did not fix the terminal, because the
    console handler prints the same record: a routine ``--install-ripper`` still
    put the fork's build, install and verify scripts on screen — escaped onto one
    line each, several thousand characters wide, between the progress rows.
    Excellent diagnostics and poor terminal UX, and the two are separable.

    So each multi-line argument (an ``sh -c`` script, a repo file's contents)
    becomes a marker naming its size, and an over-long single-line one is cut to
    its head with the rest counted. **Every elision is counted and says where the
    full text is**: a summary that silently dropped the script would read as a
    command with no script in it. Everything else is verbatim, so the ``$0`` label
    each script carries (``build-cyanrip-fork``) still says which one ran.
    """
    shown: list[str] = []
    for arg in argv:
        if "\n" in arg or "\r" in arg:
            lines = len(arg.splitlines())
            shown.append(
                f"<{lines}-line script, {len(arg)} chars: full text in the log file>"
            )
        elif len(arg) > _CONSOLE_ARG_CHARS:
            more = len(arg) - _CONSOLE_ARG_HEAD
            shown.append(
                f"{arg[:_CONSOLE_ARG_HEAD]}…<+{more} chars: full text in the log file>"
            )
        else:
            shown.append(arg)
    return " ".join(shown)


def _bounded_output(output: str) -> str:
    """``output`` capped to a head and a tail, with the gap counted and marked.

    **Head AND tail, never head alone.** A tool's fatal message is the *last* thing
    it prints, so a head-only cap drops exactly the line that explains the failure —
    while still looking like a complete capture. The tail is the larger half for the
    same reason.

    **The marker is load-bearing.** An unmarked jump reads as a command that fell
    silent, which is a different and more alarming fact than "we elided some lines".
    A silent truncation reads as completeness.
    """
    lines = output.rstrip("\n").splitlines()
    if len(lines) <= _OUTPUT_HEAD_LINES + _OUTPUT_TAIL_LINES:
        return "\n".join(lines)
    elided = len(lines) - _OUTPUT_HEAD_LINES - _OUTPUT_TAIL_LINES
    return "\n".join(
        [
            *lines[:_OUTPUT_HEAD_LINES],
            _OUTPUT_ELISION.format(count=elided),
            *lines[-_OUTPUT_TAIL_LINES:],
        ]
    )


def _said_before_the_timeout(exc: subprocess.TimeoutExpired) -> str:
    """What a command that ran out of time had printed, both streams, or ``""``.

    On POSIX Python hands it over as bytes even when text was asked for.
    """
    return "".join(
        part.decode("utf-8", errors="replace") if isinstance(part, bytes) else part
        for part in (exc.stdout, exc.stderr)
        if part
    ).rstrip("\n")


class StepStatus(Enum):
    """Outcome of one bootstrap step."""

    RUNNING = "running"  # step is executing now (transient, for live progress)
    DONE = "done"  # already satisfied — nothing to do
    RAN = "ran"  # action ran successfully
    FAILED = "failed"  # action ran and failed (stops the pipeline)
    WOULD_RUN = "would_run"  # dry-run: this is what *would* happen
    CANCELLED = "cancelled"  # user cancelled before this step


@dataclass(frozen=True)
class StepResult:
    """Result of attempting one step, for progress display + the final report."""

    step_id: str
    title: str
    status: StepStatus
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.status in (StepStatus.DONE, StepStatus.RAN, StepStatus.WOULD_RUN)


class CommandRunner(Protocol):
    """The host operations the bootstrap needs. Injected so it's testable."""

    def which(self, name: str) -> bool:
        """True if `name` is an executable on PATH."""
        ...

    def exists(self, path: Path) -> bool:
        """True if `path` exists on the host filesystem."""
        ...

    def run(self, argv: list[str]) -> tuple[int, str]:
        """Run `argv`; return (returncode, combined stdout+stderr)."""
        ...


class SubprocessRunner:
    """Real :class:`CommandRunner` backed by subprocess (production)."""

    def which(self, name: str) -> bool:
        import shutil

        return shutil.which(name) is not None

    def exists(self, path: Path) -> bool:
        return path.exists()

    def run(self, argv: list[str]) -> tuple[int, str]:
        # The file gets the exact argv; the terminal gets `console_argv`'s short
        # line. Same record, two renderings (`logging_setup.console_summary`).
        log.info(
            "host-setup: %s",
            one_line_argv(argv),
            extra=console_summary(f"host-setup: {console_argv(argv)}"),
        )
        try:
            proc = subprocess.run(  # noqa: S603 — the step engine's own list argv from the setup steps, no shell
                argv,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_STEP_TIMEOUT_S,
                stdin=subprocess.DEVNULL,  # never consume a parent stdin
            )
        except FileNotFoundError as exc:
            log.error("host-setup: %s — command not found", argv[0])
            return 127, f"command not found: {argv[0]} ({exc})"
        except subprocess.TimeoutExpired as exc:
            # Where it was stuck ("Receiving objects: 12%"); one line for the argv,
            # as a multi-line `sh -c` script would bury the sentence.
            said = _said_before_the_timeout(exc)
            log.error(
                "host-setup: timed out after %.0fs: %s\n%s",
                _STEP_TIMEOUT_S,
                one_line_argv(argv),
                _bounded_output(said),
                extra=console_summary(
                    f"host-setup: timed out after {_STEP_TIMEOUT_S:.0f}s: "
                    f"{console_argv(argv)}"
                ),
            )
            # The short command, not the whole: the setup window's row and
            # `--install-ripper` print this sentence as it is, and the build step's
            # command is a 10,000-character script (TASKS R336). The sentence is the
            # LAST line because the last line is what the row shows.
            sentence = f"timed out after {_STEP_TIMEOUT_S:.0f}s: {console_argv(argv)}"
            return 124, f"{said}\n{sentence}" if said else sentence
        output = (proc.stdout or "") + (proc.stderr or "")
        # LOG THE OUTPUT, NOT ONLY THE ARGV. The caller (`HostSetup._run_commands`)
        # keeps only its LAST LINE for the UI, so without this a failed `meson`,
        # `ninja` or `git` inside the container left one line of evidence anywhere.
        # Found 2026-08-04 on a real report: a fork build failed its verify with every
        # command before it at exit 0, and nothing said what git checked out or ninja
        # did. A report that discards its facts still looks complete.
        #
        # Failure logs at ERROR with the exit code and the output; success logs the
        # output at DEBUG so a normal run stays readable but `debug_logging` captures
        # a full transcript. Bounded head+tail with a counted elision marker, because
        # a fatal message is the LAST thing a tool prints and a head-only cap drops
        # precisely the line that explains the failure.
        if proc.returncode != 0:
            # The terminal still gets the command's OUTPUT, bounded — that is the
            # dependency's own sentence about why it failed, and a person watching
            # needs it there. Only the argv is summarised on screen.
            bounded = _bounded_output(output)
            log.error(
                "host-setup: exit %d from %s\n%s",
                proc.returncode,
                one_line_argv(argv),
                bounded,
                extra=console_summary(
                    f"host-setup: exit {proc.returncode} from "
                    f"{console_argv(argv)}\n{bounded}"
                ),
            )
        elif output.strip():
            log.debug(
                "host-setup: exit 0 from %s\n%s", argv[0], _bounded_output(output)
            )
        else:
            # ALWAYS record the exit, even with no output. A command that succeeds
            # silently otherwise leaves *nothing* between the argv line before it and
            # the argv line after it, so "did it run?" is unanswerable from the log.
            # The real report had exactly this hole for `sudo install`: two
            # consecutive argv lines and no verdict for the first.
            log.debug("host-setup: exit 0 from %s (no output)", argv[0])
        return proc.returncode, output


class StepEngine(Protocol):
    """Anything with HostSetup's run() shape. Both the setup engine
    (deps/host_setup.HostSetup) and the uninstaller's engine
    (deps/host_teardown.HostTeardown) qualify, so one worker drives both."""

    def run(
        self,
        progress: Callable[[StepResult], None] | None = None,
        dry_run: bool = False,
        cancelled: Callable[[], bool] | None = None,
    ) -> list[StepResult]: ...
