# SPDX-License-Identifier: GPL-3.0-only
"""Decode ripped FLACs to raw PCM, and read FLAC sample counts.

CTDB's match CRC is computed over the disc's decoded audio, so we need PCM on
the host. Per the user's decision (2026-06-03) we use the host `flac` binary
**if present** and degrade with a clear message if it isn't — no required new
dependency. `metaflac` (already a project dependency) gives us per-file sample
counts for TOC/lead-out math.

Both tools are resolved to absolute paths (a desktop-launched GUI has a minimal
PATH) and invoked via argument lists (never a shell). Runners are injectable so
tests never shell out.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable
from pathlib import Path

from platterpus.killable import KillableCommand
from platterpus.tool_paths import find_tool

log = logging.getLogger(__name__)

# Decode timeout per file — a full track is seconds of work; the cap just stops
# a wedged decoder from hanging the caller.
_DECODE_TIMEOUT_S: float = 120.0
_PROBE_TIMEOUT_S: float = 15.0

# Injectable subprocess runner: argv -> CompletedProcess. Default runs for real.
Runner = Callable[[list[str]], "subprocess.CompletedProcess[bytes]"]


class DecoderUnavailable(RuntimeError):
    """Raised when no FLAC decoder is available on the host.

    The caller turns this into a "local CRC unavailable — install `flac`"
    verdict rather than a crash, so CTDB lookup still works without a decoder.
    """


def _which(name: str) -> str | None:
    """Resolve `name` on PATH, then the exported-tool directories (minimal PATH).

    Delegates to :func:`platterpus.tool_paths.find_tool`, the one search order,
    whose first fallback is `~/.local/bin`: that is where distrobox-export puts the
    container's flac/metaflac, and a desktop-launched AppImage whose PATH omits it
    used to decide they were missing (audit, 2026-07-28).
    """
    return find_tool(name)


def _stderr_tail(stderr: str | bytes | None, lines: int = 3) -> str:
    """The last few lines of a tool's stderr, as one loggable string.

    WHY (CLAUDE.md, "validate every dependency output"): when `flac`/`metaflac`
    fails, its stderr is the ONLY thing that says why — a missing file, a corrupt
    stream, a permissions problem all look identical from the exit code alone. So
    it must reach both the log and the exception message; it used to be dropped
    outright for `metaflac`, which made a decode failure undiagnosable.

    Accepts str or bytes because the two runners here differ (`flac` is run in
    binary mode to keep the PCM on stdout intact; `metaflac` in text mode), and
    never raises — undecodable bytes are replaced, not fatal.
    """
    if not stderr:
        return ""
    text = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else stderr
    tail = text.strip().splitlines()[-lines:]
    return " / ".join(part.strip() for part in tail if part.strip())


def _default_runner(argv: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(  # noqa: S603 — callers pass a list argv for the flac decoder, no shell
        argv, capture_output=True, timeout=_DECODE_TIMEOUT_S, check=False
    )


def killable_runner(command: KillableCommand) -> Runner:
    """A decode :data:`Runner` whose ``flac`` another thread can kill.

    The default runner goes through ``subprocess.run``, which hands out no
    process to signal; a worker that offers a ``cancel()`` passes this instead,
    so the cancel reaches a decode in flight (the CTDB repair worker). Same
    timeout as the default. A run the job's own cancel ended comes back with
    its SIGKILL exit status, which :func:`decode_flac_to_pcm` reports as a
    failed decode; the worker, which knows it cancelled, says "cancelled".
    """

    def _runner(argv: list[str]) -> subprocess.CompletedProcess[bytes]:
        return command.run_bytes(argv, stdin=None, timeout=_DECODE_TIMEOUT_S)

    return _runner


def killable_probe_runner(command: KillableCommand) -> ProbeRunner:
    """:func:`killable_runner` for the ``metaflac`` sample-count probe."""

    def _runner(argv: list[str]) -> subprocess.CompletedProcess[str]:
        return command.run(argv, timeout=_PROBE_TIMEOUT_S)

    return _runner


def flac_available() -> bool:
    """True if a host `flac` decoder can be found.

    Note (Critical Rule #6): the *user-facing* "is flac present + install it"
    logic lives in the dependency subsystem (`deps/registry.py` registers
    `flac` as optional, probed by `deps/checks.check_flac`). The `_which` here
    is the runner's path resolution — we need the actual binary path to invoke
    it — exactly the same split as `check_metaflac` (probe) vs the metaflac
    adapter (run). This isn't a scattered availability check.
    """
    return _which("flac") is not None


def decode_flac_to_pcm(path: Path, runner: Runner | None = None) -> bytes:
    """Decode one FLAC to headerless little-endian 16-bit stereo PCM.

    Uses `flac -d --force-raw-format --endian=little --sign=signed -c <file>`,
    which writes raw PCM to stdout. Raises `DecoderUnavailable` if `flac` is
    missing, or `RuntimeError` if the decode fails.
    """
    flac = _which("flac")
    if flac is None:
        raise DecoderUnavailable("the `flac` decoder is not installed on the host")
    run = runner or _default_runner
    argv = [
        flac,
        "-d",
        "-s",
        "--force-raw-format",
        "--endian=little",
        "--sign=signed",
        "-c",
        str(path),
    ]
    proc = run(argv)
    if proc.returncode != 0:
        detail = _stderr_tail(proc.stderr) or f"rc={proc.returncode}"
        # Log as well as raise: the caller turns the exception into a one-line
        # verdict, so without this the tool's own words never reach the log file.
        log.warning(
            "flac decode failed on %s (rc=%s): %s", path.name, proc.returncode, detail
        )
        raise RuntimeError(f"flac decode failed on {path.name}: {detail}")
    return proc.stdout or b""


def decode_flac_span_to_pcm(
    path: Path, skip: int, until: int, runner: Runner | None = None
) -> bytes:
    """Decode samples ``[skip, until)`` of one FLAC to raw PCM, as above.

    For a whole-disc image (one FLAC and a cue sheet, TASKS R204): each track is
    decoded on its own with ``--skip``/``--until`` (``--until`` is exclusive,
    measured with FLAC 1.4.3 on 2026-12-05), so one track's PCM is resident at a
    time rather than the whole disc's. Both bounds are checked here, at the argv
    chokepoint, before anything is spawned: a negative or empty span raises
    ``ValueError`` rather than becoming a flag ``flac`` reads some other way.
    """
    if (
        isinstance(skip, bool)
        or isinstance(until, bool)
        or not isinstance(skip, int)
        or not isinstance(until, int)
        or skip < 0
        or until <= skip
    ):
        raise ValueError(
            f"a decode span must be 0 <= skip < until: {skip!r}, {until!r}"
        )
    flac = _which("flac")
    if flac is None:
        raise DecoderUnavailable("the `flac` decoder is not installed on the host")
    run = runner or _default_runner
    argv = [
        flac,
        "-d",
        "-s",
        "--force-raw-format",
        "--endian=little",
        "--sign=signed",
        f"--skip={skip}",
        f"--until={until}",
        "-c",
        str(path),
    ]
    proc = run(argv)
    if proc.returncode != 0:
        detail = _stderr_tail(proc.stderr) or f"rc={proc.returncode}"
        log.warning(
            "flac span decode failed on %s (rc=%s): %s",
            path.name,
            proc.returncode,
            detail,
        )
        raise RuntimeError(f"flac decode failed on {path.name}: {detail}")
    return proc.stdout or b""


# --- metaflac sample-count probe -------------------------------------------

ProbeRunner = Callable[[list[str]], "subprocess.CompletedProcess[str]"]


def _default_probe_runner(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — callers pass a list argv for metaflac, no shell
        argv,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=_PROBE_TIMEOUT_S,
        check=False,
    )


def total_samples(path: Path, runner: ProbeRunner | None = None) -> int:
    """Per-channel sample count of a FLAC via `metaflac --show-total-samples`."""
    metaflac = _which("metaflac")
    if metaflac is None:
        raise DecoderUnavailable("`metaflac` is not installed on the host")
    run = runner or _default_probe_runner
    proc = run([metaflac, "--show-total-samples", str(path)])
    if proc.returncode != 0:
        # metaflac's stderr used to be thrown away here, so a failed sample-count
        # probe surfaced as the bare, unactionable "metaflac failed on 01.flac".
        # Carry the tool's own words into BOTH the log and the exception message —
        # the caller (ctdb/verify.py) puts that message in the user-visible
        # verdict, so this is the only route the reason has to the user.
        detail = _stderr_tail(proc.stderr) or "no stderr output"
        log.warning(
            "metaflac --show-total-samples failed on %s (rc=%s): %s",
            path.name,
            proc.returncode,
            detail,
        )
        raise RuntimeError(
            f"metaflac failed on {path.name} (rc={proc.returncode}): {detail}"
        )
    text = (proc.stdout or "").strip()
    try:
        return int(text)
    except ValueError as exc:
        # A zero exit with unusable stdout is just as undiagnosable — log what we
        # actually got (stdout AND any stderr) before turning it into a verdict.
        stderr_detail = _stderr_tail(proc.stderr)
        log.warning(
            "metaflac --show-total-samples gave unparseable output for %s: %r%s",
            path.name,
            text,
            f" (stderr: {stderr_detail})" if stderr_detail else "",
        )
        raise RuntimeError(f"unparseable metaflac output: {text!r}") from exc
