# SPDX-License-Identifier: GPL-3.0-only
"""Open and close the drive's tray, and wait for the disc to be read again (R255).

**Why** (the owner, 2026-12-02, choosing *"All three kinds (Recommended)"* for the
fork's round 44 lap 1 S17). The drive's read-speed cap moves between 14x and 40x
between runs, and whether reloading the disc resets it is one of the candidates.
An unattended run may now eject and close the tray with the disc in, on the
owner's word for this test; nothing else in the app closes a tray.

Through the listed host tool ``eject`` (``DEPENDENCIES.md``): ``eject <device>``
opens, ``eject -t <device>`` closes. Then the drive is asked, without spinning
the disc (`drive_media.probe_disc_status`), until it reports a disc again.

Blocking, bounded, never raises: call it on a worker thread.
"""

from __future__ import annotations

import logging
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

log = logging.getLogger(__name__)

#: Each ``eject`` call's bound.
EJECT_TIMEOUT_S: Final[float] = 30.0

#: How long the tray is left open, and the longest wait for the disc after it closes.
OPEN_FOR_S: Final[float] = 5.0
READY_WITHIN_S: Final[float] = 90.0


@dataclass(frozen=True)
class TrayCycle:
    """One open and close: whether each worked, and how long the disc took back."""

    opened: bool
    closed: bool
    ready_after_s: float | None
    problem: str


def _eject(args: list[str]) -> tuple[bool, str]:
    from platterpus.tool_paths import exported_tools_dir, resolve_tool

    binary = resolve_tool(
        "eject",
        ("/usr/bin", "/usr/sbin", "/sbin"),
        exclude_dirs=(exported_tools_dir(),),
    )
    argv = [binary, *args]
    try:
        done = subprocess.run(  # noqa: S603 — fixed argv, no shell
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=EJECT_TIMEOUT_S,
            start_new_session=True,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"{' '.join(argv)}: {exc}"
    if done.returncode != 0:
        said = (done.stderr or done.stdout or "").strip().splitlines()
        return False, f"{' '.join(argv)} exited {done.returncode}" + (
            f": {said[-1]}" if said else ""
        )
    return True, ""


def open_tray(device: str) -> tuple[bool, str]:
    """Open the tray, and nothing else: ``(opened, why not)``. Never raises.

    For ``swap-disc`` (TASKS R260): the tray opening is the cue to put the next
    disc in, so it is opened once and left open; the person closes it. Blocking
    for up to :data:`EJECT_TIMEOUT_S`: call it on a worker thread.
    """
    try:
        return _eject([device])
    except Exception as exc:  # noqa: BLE001 — never raises
        log.exception("opening the tray of %s failed", device)
        return False, f"opening the tray failed: {exc!r}"


def cycle(
    device: str,
    *,
    status: Callable[[str], str] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> TrayCycle:
    """Open the tray, wait, close it, and wait for the disc. Never raises."""
    try:
        if status is None:
            from platterpus.drive_media import probe_disc_status

            status = probe_disc_status
        opened, why = _eject([device])
        if not opened:
            return TrayCycle(False, False, None, why)
        sleep(OPEN_FOR_S)
        closed, why = _eject(["-t", device])
        if not closed:
            return TrayCycle(True, False, None, why)
        started = clock()
        while clock() - started < READY_WITHIN_S:
            if status(device) == "disc":
                return TrayCycle(True, True, round(clock() - started, 1), "")
            sleep(1.0)
        return TrayCycle(
            True,
            True,
            None,
            f"no disc reported within {READY_WITHIN_S:.0f}s of closing",
        )
    except Exception as exc:  # noqa: BLE001 — never raises
        log.exception("tray cycle on %s failed", device)
        return TrayCycle(False, False, None, f"tray cycle failed: {exc!r}")


#: ``eject``'s CD-ROM method only (util-linux ``-r``). Given no method, ``eject``
#: tries others after the CD-ROM request fails, and its SCSI method allows medium
#: removal before it ejects (util-linux ``sys-utils/eject.c``, ``eject_scsi``; not
#: re-read in this session), which would lift any lock and measure only the tool.
CDROM_METHOD: Final[str] = "-r"


def request_eject(device: str) -> tuple[bool, str]:
    """Ask the tray to open by the CD-ROM eject request alone: ``(opened, said)``.

    For ``eject-while-ripping`` (TASKS R265, the owner's *"Allow, as a
    measurement"*): a refusal here is the drive's or the kernel's, never the
    tool unlocking the drive first. ``said`` is ``eject``'s own words either way.
    Blocking for up to :data:`EJECT_TIMEOUT_S`: call it on a worker thread.
    Never raises.
    """
    try:
        return _eject([CDROM_METHOD, device])
    except Exception as exc:  # noqa: BLE001 — never raises
        log.exception("the eject request on %s failed", device)
        return False, f"the eject request failed: {exc!r}"


def close_and_wait(
    device: str,
    *,
    status: Callable[[str], str] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> TrayCycle:
    """Close an open tray and wait for the disc: the second half of :func:`cycle`.

    ``opened`` is True in the result (the caller opened it). Never raises.
    """
    try:
        if status is None:
            from platterpus.drive_media import probe_disc_status

            status = probe_disc_status
        closed, why = _eject(["-t", device])
        if not closed:
            return TrayCycle(True, False, None, why)
        started = clock()
        while clock() - started < READY_WITHIN_S:
            if status(device) == "disc":
                return TrayCycle(True, True, round(clock() - started, 1), "")
            sleep(1.0)
        return TrayCycle(
            True,
            True,
            None,
            f"no disc reported within {READY_WITHIN_S:.0f}s of closing",
        )
    except Exception as exc:  # noqa: BLE001 — never raises
        log.exception("closing the tray of %s failed", device)
        return TrayCycle(True, False, None, f"closing the tray failed: {exc!r}")
