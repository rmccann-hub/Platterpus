# SPDX-License-Identifier: GPL-3.0-only
"""A SATA link fault during a rip, named in that rip's own records (TASKS R254).

**Why** (the owner, 2026-12-13, after two link resets that day; R254's lead of
2026-12-01). In one capture the kernel dropped the rig's drive off its SATA
link about hourly, and the Full acceptance runs of 2026-12-05 and 2026-12-12
each logged an ATA bus error during a READ CD with a hard link reset. A read
difference, a stall or a drive that vanishes mid-rip is then easily put down to
the disc. So when the kernel logs a link error about the drive while a rip
reads, the rip's report (``kernel_link``) and its EAC-layout log (a ``SATA
link`` line in the status report) say so, and a rip with none says that too.

**How.** :func:`check_rip_window` reads this boot's kernel log for the rip's own
window (``journalctl -k --since``, the same bounded, read-only read
``record-kernel-log`` makes, ``kernel_log.read_journal``), keeps the lines about
the drive's ATA port and device, and counts those that are link errors
(:data:`LINK_ERROR`). It blocks, so the window runs it on a post-rip daemon and
writes the answer in when it lands. Not read (no journalctl, no permission) is
said as not checked, never as "no error".

Pure apart from :func:`check_rip_window`; never raises.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from platterpus.kernel_log import KernelLine, describe, read_journal

log = logging.getLogger(__name__)

#
# TASKS R254 (the owner, 2026-12-13, after two link resets that day): when the
# kernel logs a SATA link error about the drive while a rip reads, the rip's
# report and its EAC-layout log say so, so a cable, port or power fault is not
# read as a fault of the disc. The rig's kernel said it in these words
# (2026-11-20 to 21 and 2026-12-05): "exception Emask ... SAct ... SErr ... action
# 0x6 frozen", "SError: { CommWake 10B8B }", "failed command: READ CD",
# "interface fatal error", "hard resetting link", "limiting SATA link speed",
# "failed to set xfermode", "disabled", "rejecting I/O to offline device".

#: The kernel's words for a fault on the link to the drive (libata's). A line
#: that names the drive's port or device AND one of these is a link error; the
#: other lines about the drive (the link coming back up, "configured for
#: UDMA/100") are the recovery, kept as context, never counted.
LINK_ERROR: Final[re.Pattern[str]] = re.compile(
    r"exception Emask|hard resetting link|soft resetting link|SATA link down"
    r"|limiting SATA link speed|link is slow to respond|COMRESET failed"
    r"|interface fatal error|SError:|failed command:|failed to set xfermode"
    r"|rejecting I/O to offline device|\bdisabled\b|bus error|HSM violation",
    re.IGNORECASE,
)

#: Seconds after the rip's end still counted as its window: the journal stamps
#: a line when the kernel logged it, and a reset the read triggered lands a
#: moment after the read that caused it.
WINDOW_SLACK_S: Final[float] = 30.0

#: :attr:`LinkCheck.state` values.
READ: Final[str] = "read"
NOT_READ: Final[str] = "not_read"

#: Link errors kept in the record: the first and the last, the count beside.
LINK_LINES_KEPT: Final[int] = 12


@dataclass(frozen=True)
class LinkCheck:
    """The kernel's link errors about the drive during one rip's window.

    ``state`` is :data:`READ` (the journal answered; ``errors`` may be empty, a
    real "none") or :data:`NOT_READ` (``problem`` says why; never a pass).
    """

    state: str
    errors: tuple[KernelLine, ...] = ()
    problem: str = ""
    #: The window, UTC ISO: from the rip's start to its end.
    since: str = ""
    until: str = ""
    #: The drive's ATA port, as the lines were matched (``ata2``), or "".
    port: str = ""


def _epoch_of(line: KernelLine) -> float | None:
    try:
        return datetime.fromisoformat(line.at).timestamp() if line.at else None
    except ValueError:
        return None


def link_errors(
    lines: tuple[KernelLine, ...] | list[KernelLine], until_epoch: float
) -> tuple[KernelLine, ...]:
    """The link errors among ``lines`` up to ``until_epoch`` (+ slack). Never raises.

    A line with no readable time is kept: the journal was asked from the rip's
    start, so it is inside the window on one side, and leaving out a fault for
    want of a timestamp is the wrong way to be uncertain.
    """
    try:
        out: list[KernelLine] = []
        for line in lines:
            if not LINK_ERROR.search(line.message):
                continue
            at = _epoch_of(line)
            if at is not None and at > until_epoch + WINDOW_SLACK_S:
                continue
            out.append(line)
        return tuple(out)
    except Exception:  # noqa: BLE001 — a reader of external output never raises
        log.exception("could not pick the link errors out of the kernel's lines")
        return ()


def _iso(epoch: float) -> str:
    try:
        return datetime.fromtimestamp(epoch, tz=UTC).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return ""


def check_rip_window(start_epoch: float, end_epoch: float, device: str) -> LinkCheck:
    """Read the journal for one rip's window and keep its link errors.

    Blocks (journalctl, bounded by :data:`JOURNAL_TIMEOUT_S`): call it on a
    worker thread, never the GUI thread. The port comes from sysfs. Never raises.
    """
    try:
        from platterpus.drive_speed_state import link_state

        port = link_state(device).port or ""
        if not port and not device:
            return LinkCheck(
                NOT_READ,
                problem="no drive to scope the kernel's lines to",
                since=_iso(start_epoch),
                until=_iso(end_epoch),
            )
        read = read_journal(start_epoch, port or None, device)
        if read.problem and not read.lines:
            return LinkCheck(
                NOT_READ,
                problem=read.problem,
                since=_iso(start_epoch),
                until=_iso(end_epoch),
                port=port,
            )
        return LinkCheck(
            READ,
            link_errors(read.lines, end_epoch),
            since=_iso(start_epoch),
            until=_iso(end_epoch),
            port=port,
        )
    except Exception as exc:  # noqa: BLE001 — a check for a record never raises
        log.exception("could not check the SATA link for the rip's window")
        return LinkCheck(NOT_READ, problem=f"{type(exc).__name__}: {exc}")


def link_sentence(check: LinkCheck) -> str:
    """One plain sentence for the report and the EAC-layout log. Never raises."""
    try:
        if check.state != READ:
            return (
                "not checked: the kernel's log could not be read "
                f"({check.problem or 'no reason given'})"
            )
        if not check.errors:
            return "the kernel logged no link error for this drive during this rip"
        count = len(check.errors)
        shown = describe(list(check.errors[:2]))
        return (
            f"the kernel logged {count} link error(s) for this drive during this "
            f"rip (first: {shown}); a cable, port or power fault shows this way, "
            "so a read difference in this rip may be the link, not the disc"
        )
    except Exception:  # noqa: BLE001 — words for a record never raise
        log.exception("could not word the SATA link check")
        return "not checked: the check could not be worded"


def link_report_block(check: object) -> dict[str, object] | None:
    """The report's ``kernel_link`` block, or None before the check landed."""
    if not isinstance(check, LinkCheck):
        return None
    kept = list(check.errors)
    if len(kept) > LINK_LINES_KEPT:
        half = LINK_LINES_KEPT // 2
        kept = kept[:half] + kept[-half:]
    return {
        "state": check.state,
        "errors": len(check.errors),
        "lines": [{"at": line.at, "message": line.message} for line in kept],
        "lines_elided": max(0, len(check.errors) - len(kept)),
        "since": check.since or None,
        "until": check.until or None,
        "port": check.port or None,
        "problem": check.problem or None,
        "sentence": link_sentence(check),
    }


#: The EAC-layout log's label for the line, aligned as its other rows of ours are.
EAC_LABEL: Final[str] = "SATA link           : "


def kernel_link_lines(check: object) -> list[str]:
    """The EAC-layout log's ``SATA link`` line, or none before the check landed.

    In the status report, before *End of status report*: like the read-stability
    caveat, it is about how far this rip's reads can be trusted (TASKS R254).
    EAC has no such row; it is ours, worded as ours, and forges nothing.
    """
    if not isinstance(check, LinkCheck):
        return []
    return [EAC_LABEL + link_sentence(check)]
