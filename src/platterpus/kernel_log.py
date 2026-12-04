# SPDX-License-Identifier: GPL-3.0-only
"""The kernel's own messages about the drive, for a run's window (TASKS R254, R255).

**Why** (the owner, 2026-12-02, choosing *"Yes, read-only, optional
(Recommended)"*). A capture of 2026-11-20 to 21 showed the kernel stepping the
rig's BDR-209D down its SATA transfer modes and taking it offline about hourly
(R254), and the drive's own read-speed cap moves between 14x and 40x between runs
(R255). A link reset between two probes would explain a change neither side
commanded, and only the kernel's log can show one.

**What it runs.** ``journalctl -k -o json --no-pager --since @<epoch>``: this
boot's kernel ring, from the run's start, as JSON, one entry a line, read by the
user the app runs as. It is an optional host tool (``DEPENDENCIES.md``): missing,
refused or unreadable is said as "not read", never a failure, and never a pass.

**What it keeps.** Only lines about the drive: the ATA port that holds it
(``ata2:`` / ``ata2.00:``, from `drive_speed_state.link_state`) and its block
and SCSI names (``sr0``, ``sr 1:0:0:0``). Each line's own words and its time;
journalctl's JSON carries the hostname in a separate field, which is never
read, so no machine name reaches a bundle.

Pure: :func:`journal_argv` builds the command and :func:`drive_lines` reads its
output. The process is the caller's to run, on a thread, bounded. Never raises.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

log = logging.getLogger(__name__)

#: The host tool, as ``DEPENDENCIES.md`` lists it.
JOURNALCTL: Final[str] = "journalctl"

#: The longest the read may take before the caller gives up on it.
JOURNAL_TIMEOUT_S: Final[float] = 20.0

#: Lines kept in a step's detail: the first and the last, with a count between.
DETAIL_HEAD: Final[int] = 6
DETAIL_TAIL: Final[int] = 6


@dataclass(frozen=True)
class KernelLine:
    """One kernel message about the drive: when (UTC, ISO) and its own words."""

    at: str
    message: str


def journal_argv(binary: str, since_epoch: float) -> list[str]:
    """The command: this boot's kernel messages since ``since_epoch``, as JSON."""
    return [
        binary,
        "-k",
        "-o",
        "json",
        "--no-pager",
        f"--since=@{int(max(since_epoch, 0))}",
    ]


def _matcher(port: str | None, device: str) -> re.Pattern[str] | None:
    """A pattern for messages about this drive, or None when nothing names it."""
    names: list[str] = []
    if port and re.fullmatch(r"ata\d+", port):
        names.append(re.escape(port) + r"(?:\.\d+)?:")
    block = device.rsplit("/", 1)[-1] if device else ""
    if block and re.fullmatch(r"[A-Za-z]+\d*", block):
        names.append(r"\b" + re.escape(block) + r"\b")
    if not names:
        return None
    return re.compile("|".join(names))


def drive_lines(output: str, port: str | None, device: str) -> list[KernelLine]:
    """The lines of journalctl's JSON ``output`` that name this drive. Never raises.

    ``port`` is the drive's ATA port (``ata2``) and ``device`` its node
    (``/dev/sr0``). A line that is not JSON, or names neither, is skipped. Only
    ``MESSAGE`` and ``__REALTIME_TIMESTAMP`` are read.
    """
    try:
        pattern = _matcher(port, device)
        if pattern is None:
            return []
        found: list[KernelLine] = []
        for raw in output.splitlines():
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(entry, Mapping):
                continue
            message = entry.get("MESSAGE")
            if not isinstance(message, str) or not pattern.search(message):
                continue
            stamp = entry.get("__REALTIME_TIMESTAMP")
            at = ""
            if isinstance(stamp, str) and stamp.isdigit():
                at = datetime.fromtimestamp(int(stamp) / 1_000_000, tz=UTC).isoformat(
                    timespec="seconds"
                )
            found.append(KernelLine(at, message.strip()))
        return found
    except Exception:  # noqa: BLE001 — a parser of external output never raises
        log.exception("could not read journalctl's output")
        return []


def describe(lines: list[KernelLine]) -> str:
    """The lines for a step's detail: head and tail, the elided count between."""
    if not lines:
        return "none"
    shown = [f"{line.at} {line.message}" for line in lines]
    if len(shown) <= DETAIL_HEAD + DETAIL_TAIL:
        return "; ".join(shown)
    hidden = len(shown) - DETAIL_HEAD - DETAIL_TAIL
    return "; ".join(
        [*shown[:DETAIL_HEAD], f"[{hidden} line(s) not shown]", *shown[-DETAIL_TAIL:]]
    )


@dataclass(frozen=True)
class JournalRead:
    """One read of the journal: the drive's lines, or why there are none.

    ``argv`` is the command as run and ``exit_code`` its status (``None`` when it
    never ran or was never reaped), so a step can say exactly what happened.
    """

    lines: tuple[KernelLine, ...]
    problem: str
    argv: tuple[str, ...]
    exit_code: int | None


def read_journal(since_epoch: float, port: str | None, device: str) -> JournalRead:
    """Run journalctl, bounded, and keep the drive's lines. Blocks: call it on a
    worker thread, never the GUI thread. Never raises.
    """
    import subprocess

    from platterpus.tool_paths import exported_tools_dir, resolve_tool

    binary = resolve_tool(
        "journalctl", ("/usr/bin", "/bin"), exclude_dirs=(exported_tools_dir(),)
    )
    argv = journal_argv(binary, since_epoch)
    try:
        done = subprocess.run(  # noqa: S603 — fixed argv, no shell
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=JOURNAL_TIMEOUT_S,
            start_new_session=True,
            check=False,
        )
    except FileNotFoundError:
        return JournalRead(
            (), f"{JOURNALCTL} is not installed on the host", tuple(argv), None
        )
    except subprocess.TimeoutExpired:
        return JournalRead(
            (),
            f"{JOURNALCTL} did not answer within {JOURNAL_TIMEOUT_S:.0f}s",
            tuple(argv),
            None,
        )
    except OSError as exc:
        return JournalRead((), f"{JOURNALCTL} could not run: {exc}", tuple(argv), None)
    lines = tuple(drive_lines(done.stdout, port, device))
    problem = ""
    if done.returncode != 0:
        said = (done.stderr or "").strip().splitlines()
        problem = f"{JOURNALCTL} exited {done.returncode}" + (
            f": {said[-1]}" if said else ""
        )
    elif not done.stdout.strip() and (done.stderr or "").strip():
        problem = (
            f"{JOURNALCTL} printed nothing: {done.stderr.strip().splitlines()[-1]}"
        )
    return JournalRead(lines, problem, tuple(argv), done.returncode)
