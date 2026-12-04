# SPDX-License-Identifier: GPL-3.0-only
"""The drive's own read-speed cap, where it changes, and what changed it (R255).

**Why this exists** (the owner, 2026-12-01: *"nothing changed on the rig, if read
speed is changing, it is either hardware or your software related. can you make
a test to determine how this happens?"*). The reference disc reads at about 3.5x
in some Full acceptance runs and about 7x in others, on the same drive. Every rip's
``--diagnostics`` record carries what the drive itself declares (cyanrip asks at
open, read-only: ``cyanrip@72a24ad:src/cyanrip_main.c:370-389``), and read
across 555 filed records the split is exact: the drive's capabilities page
(MODE SENSE page 2Ah) said its maximum and current read speed were **14x** in
every record to 2026-11-24 and on 2026-12-01, and **40x** from 2026-11-25 to
2026-11-30. GET PERFORMANCE agreed (5.7x to 14.0x against 16.4x to 40.0x). The
cap never changed within a run, and neither side sent a speed command in those
runs (cyanrip sets one only for ``-S``: ``cyanrip@72a24ad:src/cyanrip_main.c:518-520``).
So something outside a run moved it, and this module is how a run says what.

**What it reads.** :func:`cap_from_record` takes the drive's declarations out of
a ``-j`` record: page 2Ah's maximum and current read speed (bytes 8-9 and 14-15
of the page, kilobytes of 1000 bytes per second), GET PERFORMANCE's first and
last descriptor, and the Pioneer settings reply when the probe asked for it.
:func:`link_state` reads the drive's SATA link from sysfs, and :func:`boot_id`
which boot of the machine this is. :func:`platterpus.drive_speed_compare`
turns a run's probes and records, and the previous run's last probe, into
sentences that say WHERE the cap changed.

Pure apart from the small sysfs and proc reads, which are local file reads of a
few bytes. Never raises: a field it cannot read is ``None``, said as "not read".
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

log = logging.getLogger(__name__)

#: 1x CD audio, in the drive's kilobytes of 1000 bytes per second (MMC: 176.4).
ONE_X_KB_PER_S: Final[float] = 176.4

#: MODE SENSE's capabilities page, which carries the read speeds.
CAPABILITIES_PAGE: Final[int] = 0x2A


@dataclass(frozen=True)
class SpeedCap:
    """What the drive declared about its read speed, from one ``-j`` record."""

    max_read_kb: int | None = None
    current_read_kb: int | None = None
    performance_start_kb: int | None = None
    performance_end_kb: int | None = None
    vendor_answered: bool | None = None
    vendor_bytes: str | None = None
    vendor_pureread: str | None = None

    def cap_x(self) -> float | None:
        """The read-speed cap as a multiple of 1x: page 2Ah's maximum, else GET
        PERFORMANCE's last descriptor. ``None`` when the drive said neither."""
        kb = self.max_read_kb or self.performance_end_kb
        return round(kb / ONE_X_KB_PER_S, 1) if kb else None

    def describe(self) -> str:
        """``"cap 14.0x (page 2Ah max 14.0x, current 14.0x; GET PERFORMANCE
        5.7x to 14.0x)"``, or what was not read."""

        def x(kb: int | None) -> str:
            return f"{kb / ONE_X_KB_PER_S:.1f}x" if kb else "not read"

        cap = self.cap_x()
        head = f"cap {cap:.1f}x" if cap is not None else "cap not read"
        perf = (
            f"{x(self.performance_start_kb)} to {x(self.performance_end_kb)}"
            if self.performance_end_kb
            else "not read"
        )
        text = (
            f"{head} (page 2Ah max {x(self.max_read_kb)}, current "
            f"{x(self.current_read_kb)}; GET PERFORMANCE {perf})"
        )
        if self.vendor_answered:
            text += f"; Pioneer settings {self.vendor_bytes or ''}"
            if self.vendor_pureread:
                text += f", PureRead {self.vendor_pureread}"
        return text


@dataclass(frozen=True)
class LinkState:
    """The drive's SATA link as the kernel reports it, read from sysfs."""

    port: str | None = None
    sata_spd: str | None = None
    xfer_mode: str | None = None
    spdn_cnt: str | None = None

    def describe(self) -> str:
        if self.port is None:
            return "SATA link not read"
        return (
            f"{self.port}: link {self.sata_spd or 'not read'}, transfer mode "
            f"{self.xfer_mode or 'not read'}, speed-downs {self.spdn_cnt or 'not read'}"
        )


@dataclass(frozen=True)
class RecordCap:
    """One rip's ``-j`` record: when it started, what it ran, the cap it saw."""

    started_at: str
    name: str
    invocation: str
    cap: SpeedCap


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def capabilities_page(reply_hex: str) -> bytes | None:
    """Page 2Ah's own bytes from a MODE SENSE (10) reply, or ``None``. Never raises.

    Shared by the read-speed cap below and the tray lock bit drive setup saves
    (``drive_declarations``, TASKS R152), so both read one page one way.
    """
    try:
        data = bytes.fromhex(reply_hex)
    except ValueError:
        return None
    if len(data) < 8:
        return None
    index = 8 + int.from_bytes(data[6:8], "big")  # past the block descriptors
    while index + 2 <= len(data):
        code = data[index] & 0x3F
        length = data[index + 1]
        page = data[index : index + 2 + length]
        if code == CAPABILITIES_PAGE and len(page) >= 16:
            return page
        if length == 0 and code == 0:
            break
        index += 2 + length
    return None


def _capabilities_page(reply_hex: str) -> tuple[int | None, int | None]:
    """Page 2Ah's (maximum, current) read speed from a MODE SENSE (10) reply."""
    page = capabilities_page(reply_hex)
    if page is None:
        return None, None
    maximum = int.from_bytes(page[8:10], "big") or None
    current = int.from_bytes(page[14:16], "big") or None
    return maximum, current


def cap_from_record(record: object) -> SpeedCap:
    """The drive's declared read speeds from a parsed ``-j`` record. Never raises.

    Page 2Ah from the ``current`` page control of ``mode_sense_all_pages``;
    GET PERFORMANCE's first start and last end from ``read_performance``; the
    vendor reply from ``vendor_settings`` when it was answered.
    """
    try:
        declared = record.get("drive_declared") if isinstance(record, Mapping) else None
        if not isinstance(declared, Mapping):
            return SpeedCap()
        maximum = current = None
        pages = declared.get("mode_sense_all_pages")
        if isinstance(pages, Mapping):  # an older shape: control → reply
            pages = [
                dict(v, page_control=k)
                for k, v in pages.items()
                if isinstance(v, Mapping)
            ]
        if isinstance(pages, list):
            for reply in pages:
                if (
                    isinstance(reply, Mapping)
                    and reply.get("page_control") == "current"
                    and reply.get("answered")
                    and isinstance(reply.get("bytes"), str)
                ):
                    maximum, current = _capabilities_page(reply["bytes"])
        start = end = None
        performance = declared.get("read_performance")
        if isinstance(performance, Mapping):
            descriptors = performance.get("descriptors")
            if isinstance(descriptors, list) and descriptors:
                first, last = descriptors[0], descriptors[-1]
                if isinstance(first, Mapping) and isinstance(last, Mapping):
                    start = _int(first.get("start_kb_per_s")) or None
                    end = _int(last.get("end_kb_per_s")) or None
        vendor = declared.get("vendor_settings")
        answered: bool | None = None
        vendor_bytes = pureread = None
        if isinstance(vendor, Mapping) and vendor.get("requested"):
            answered = bool(vendor.get("answered"))
            if isinstance(vendor.get("bytes"), str):
                vendor_bytes = vendor["bytes"]
            pr = vendor.get("pureread")
            if isinstance(pr, Mapping):
                mode = pr.get("mode")
                pureread = mode if isinstance(mode, str) else None
            elif isinstance(pr, str):
                pureread = pr
        return SpeedCap(maximum, current, start, end, answered, vendor_bytes, pureread)
    except Exception:  # noqa: BLE001 — a parser of external output never raises
        log.exception("could not read the drive's speed from a -j record")
        return SpeedCap()


def record_cap(path: Path) -> RecordCap | None:
    """One ``-j`` record file read into a :class:`RecordCap`, or ``None``. Never raises."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, Mapping):
        return None
    started = data.get("started_at")
    invocation = data.get("invocation")
    words = " ".join(str(w) for w in invocation) if isinstance(invocation, list) else ""
    return RecordCap(
        started if isinstance(started, str) else "",
        path.name,
        words,
        cap_from_record(data),
    )


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except (OSError, UnicodeDecodeError):
        return None


def link_state(device: str, sys_root: Path = Path("/sys")) -> LinkState:
    """The SATA link of ``device`` (``/dev/sr0``) from sysfs. Never raises.

    ``/sys/block/sr0`` resolves through the ATA port that holds it
    (``…/ata2/host1/…``); the port's link speed, the device's transfer mode and
    its speed-down count are world-readable attributes. A drive that is not on
    an ATA port (USB) answers ``LinkState()``, said as "not read".
    """
    try:
        name = os.path.basename(device or "")
        if not name:
            return LinkState()
        resolved = os.path.realpath(sys_root / "block" / name)
        port = next(
            (
                part
                for part in Path(resolved).parts
                if part.startswith("ata") and part[3:].isdigit()
            ),
            None,
        )
        if port is None:
            return LinkState()
        number = port[3:]
        link = sys_root / "class" / "ata_link" / f"link{number}"
        dev = sys_root / "class" / "ata_device" / f"dev{number}.0"
        return LinkState(
            port,
            _read(link / "sata_spd"),
            _read(dev / "xfer_mode"),
            _read(dev / "spdn_cnt"),
        )
    except Exception:  # noqa: BLE001 — a probe of the host never raises
        log.exception("could not read the SATA link of %s", device)
        return LinkState()


def boot_id(proc_root: Path = Path("/proc")) -> str | None:
    """This boot's ID (``/proc/sys/kernel/random/boot_id``), or ``None``."""
    return _read(proc_root / "sys" / "kernel" / "random" / "boot_id")
