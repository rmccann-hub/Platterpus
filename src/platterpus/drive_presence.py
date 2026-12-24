# SPDX-License-Identifier: GPL-3.0-only
"""Is the drive still there? Asked of the kernel, never by opening the drive.

**Why it exists** (TASKS R418 and R419, from R254 and R129). On the test rig the
optical drive dropped off its SATA link in the middle of a run. The window went
on showing it, and the test run went on failing every later step against a
device that no longer existed. Neither had any way to tell "gone" from "busy".

**Gone is a positive answer.** Three facts, each the kernel's own, mean gone:

* the device node (``/dev/sr0``) does not exist;
* the kernel lists no such block device (``/sys/block/sr0``);
* the kernel lists it but has stopped talking to it: its ``device/state`` says
  one of :data:`_GONE_STATES`.

**A failed open is never the evidence.** A drive that is ripping, held by another
program, opening its tray or waiting for a disc still has its node and still
reads ``running``, so it is PRESENT here whatever an open would have answered
(EBUSY, EACCES, EAGAIN). That is what keeps "busy" and "gone" apart. Anything
this module cannot read is :data:`NOT_DETERMINED`, which no caller may take for
gone.

**The same key as the drive profiles.** Which drive is which is decided by
``drive_profiles.compute_fingerprint`` (WWN, then serial, then vendor and model),
never by the ``/dev/srN`` name, which the kernel hands out again on every
reconnect. The state machine that uses these looks is ``drive_watch``.

Qt-free, never raises, and never opens the drive. The reads are small local
files, but :func:`take_look` lists every drive, so both callers run it on a
thread.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus.drive_profiles import compute_fingerprint, read_drive_identity
from platterpus.parsers.drive_list import DriveDescriptor

log = logging.getLogger(__name__)

PRESENT: Final[str] = "present"
GONE: Final[str] = "gone"
#: Could not be asked (no ``/sys``, no permission, not Linux). Never "gone".
NOT_DETERMINED: Final[str] = "not_determined"

#: The states in which the kernel no longer sends the drive anything, out of the
#: nine it can report (``sdev_states[]`` in the kernel's
#: ``drivers/scsi/scsi_sysfs.c``, read 2026-12-24). The other five (created,
#: running, quiesce, blocked, created-blocked) are a drive that is there:
#: ``blocked`` in particular is what a drive reads WHILE its link recovers.
_GONE_STATES: Final[frozenset[str]] = frozenset(
    {"offline", "transport-offline", "cancel", "deleted"}
)


@dataclass(frozen=True)
class DrivePresence:
    """One answer: PRESENT, GONE or NOT_DETERMINED, and the fact it rests on."""

    state: str
    reason: str


@dataclass(frozen=True)
class KnownDrive:
    """A drive as Platterpus tells it from others: its name and its profile key."""

    device: str  # "/dev/sr0": where it is now, NOT part of who it is
    name: str  # "PIONEER BD-RW BDR-209D", or "" when the drive gave none
    fingerprint: str  # drive_profiles.compute_fingerprint, or "" when not known

    @property
    def label(self) -> str:
        """How a sentence names it: the model and the node, whichever are known."""
        if self.name and self.device:
            return f"{self.name} ({self.device})"
        return self.name or self.device or "the drive"


@dataclass(frozen=True)
class DriveLook:
    """One look at one drive, and at every drive listed at the same moment."""

    device: str
    presence: DrivePresence
    #: What the backend listed, for the picker to show if the window follows.
    listed: tuple[DriveDescriptor, ...] = ()
    #: The same drives, as :class:`KnownDrive`.
    drives: tuple[KnownDrive, ...] = ()

    def at(self, device: str) -> KnownDrive | None:
        """The listed drive at ``device``, or None."""
        return next((d for d in self.drives if d.device == device), None)


def read_presence(device: str, sys_block: Path = Path("/sys/block")) -> DrivePresence:
    """Ask the kernel whether ``device`` is there. Never raises, never opens it.

    ``sys_block`` is injectable for tests, the seam ``read_drive_identity`` and
    the drive listing already have.
    """
    if not device:
        return DrivePresence(NOT_DETERMINED, "no drive was named")
    try:
        # stat reads the node's directory entry; it does not touch the drive.
        os.stat(device)
        # A link such as /dev/cdrom names no block device; what it points to does.
        name = Path(os.path.realpath(device)).name
        if not sys_block.is_dir():
            return DrivePresence(NOT_DETERMINED, f"{sys_block} cannot be read")
        block = sys_block / name
        if not block.exists():
            return DrivePresence(GONE, f"Linux lists no block device {name}")
        state = _read_state(block / "device" / "state")
    except FileNotFoundError:
        return DrivePresence(GONE, f"{device} does not exist")
    except (OSError, ValueError) as exc:  # ValueError: a NUL in the name
        return DrivePresence(NOT_DETERMINED, f"{device} could not be asked: {exc}")
    if state in _GONE_STATES:
        return DrivePresence(GONE, f"Linux reports {name} as {state}")
    return DrivePresence(PRESENT, f"Linux lists {name} ({state or 'state not read'})")


def _read_state(path: Path) -> str:
    """The kernel's word for the device's state, or "" when it has none to read.

    "" counts as present: the block device is listed, and a missing or unreadable
    ``state`` file is not the kernel saying the drive has gone.
    """
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip().lower()
    except OSError:
        return ""


def identify(drive: DriveDescriptor) -> KnownDrive:
    """``drive`` with its drive-profile key: the match a returning drive must meet.

    A drive that names neither a serial, a WWN, a vendor nor a model gets no key:
    two such drives would "match", and following the wrong one is worse than not
    following.
    """
    serial, wwn = read_drive_identity(drive.device) if drive.device else ("", "")
    name = " ".join(f"{drive.vendor} {drive.model}".split())
    known = bool(name or serial or wwn)
    key = compute_fingerprint(drive.vendor, drive.model, serial=serial, wwn=wwn)
    return KnownDrive(drive.device, name, key if known else "")


def take_look(
    device: str,
    list_drives: Callable[[], Iterable[DriveDescriptor]],
    presence: Callable[[str], DrivePresence] = read_presence,
) -> DriveLook:
    """Look for ``device`` once, and list what else is there. Never raises.

    Run it on a thread: ``list_drives`` is the ripping backend's, and a caller
    must not have to know that today's is quick.
    """
    try:
        answer = presence(device)
    except Exception:  # noqa: BLE001 — a look must never end the thread it runs on
        log.exception("could not ask whether %s is there", device)
        answer = DrivePresence(NOT_DETERMINED, f"asking about {device} failed")
    try:
        listed = tuple(list_drives())
        drives = tuple(identify(drive) for drive in listed)
    except Exception:  # noqa: BLE001 — a listing that fails is a look without one
        log.warning("could not list the drives while looking for %s", device)
        listed, drives = (), ()
    return DriveLook(device, answer, listed, drives)
