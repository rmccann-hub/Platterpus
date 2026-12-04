# SPDX-License-Identifier: GPL-3.0-only
"""The drive's own settings, read out of what it declares, to compare two moments.

**Why this exists** (TASKS R265, the owner's word of 2026-12-04: *"get every
test, edge case, cool down, heat up, speed low hi, locking, unlocking,
everything ... firmware, programming, or odd hardware edge cases"*). A drive's
firmware keeps settings a ripper never sets and a person never sees: how many
times it retries a bad read itself, whether its read cache is switched off,
how long it waits idle before it spins down, whether its tray is locked, the
read speed it allows. If any of these moves during a long run (after hours of
reading, after a heat soak, after a cold start), a read difference could be the
drive's and not the disc's. This module reads them, and says what changed
between two readings.

**Where the bytes come from: nothing new is sent to the drive.** Every
``cyanrip`` run on the fork asks the drive six standard read-only questions
before it reads and keeps each answer whole in its ``-j`` record's
``drive_declared``: INQUIRY, GET CONFIGURATION for every feature, and MODE
SENSE (10) for every page under each of the four page controls
(``cyanrip@89593eb:src/cyanrip_main.c:630-669``; their comment: *"Nothing here
sends MODE SELECT ... nor any vendor command"*). This module only reads those
bytes back out. It never asks the drive anything, and nothing here can change a
drive setting.

**What it decodes** (the byte positions are the standards', each named below;
MMC-6 and SPC-4 are the sources):

* INQUIRY: vendor (bytes 8-15), product (16-31) and **firmware revision**
  (32-35);
* GET CONFIGURATION: each feature's code and its *current* bit (byte 2 bit 0),
  after the 8-byte feature header;
* MODE SENSE (10), past its 8-byte header and the block descriptors it declares
  (bytes 6-7), each page by its code (byte 0, low six bits) and length (byte 1,
  or bytes 2-3 when byte 0's SPF bit 0x40 says it has a subpage):

  - 01h, read error recovery: its flags (byte 2) and the drive's own **read
    retry count** (byte 3);
  - 08h, caching: **RCD**, read cache disabled (byte 2 bit 0);
  - 0Dh, CD device parameters: the **inactivity timer multiplier** (byte 3, low
    four bits), how long the drive stays spun up with nothing to do;
  - 1Ah, power condition: the idle and standby timers, in 100 ms (bytes 4-7 and
    8-11), each with its enable bit (byte 3 bits 1 and 0);
  - 2Ah, capabilities: the tray lock (byte 6 bits 0 and 1) and the maximum and
    current read speed in kB/s (bytes 8-9 and 14-15).

**Declarations, not measurements**, and tri-state throughout: a value not read
is ``None``, said as "not read", never as no or zero. Pure, Qt-free, and it
never raises (a parser of external output; ``tests/test_drive_declared_pages.py``
holds that with ``hypothesis``). A whole record's declarations, and what changed
between two, are ``drive_declared_compare``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

#: The four page controls, in the order cyanrip writes them.
PAGE_CONTROLS: Final[tuple[str, ...]] = ("current", "changeable", "default", "saved")

#: The pages this module decodes, by code.
ERROR_RECOVERY_PAGE: Final[int] = 0x01
CACHING_PAGE: Final[int] = 0x08
CD_PARAMETERS_PAGE: Final[int] = 0x0D
POWER_CONDITION_PAGE: Final[int] = 0x1A
CAPABILITIES_PAGE: Final[int] = 0x2A

#: The inactivity timer multiplier's meaning, MMC's table for page 0Dh byte 3:
#: 0 is vendor specific, then 125 ms doubling to 32 minutes at 0Fh.
INACTIVITY_WORDS: Final[tuple[str, ...]] = (
    "vendor specific",
    "125 ms",
    "250 ms",
    "500 ms",
    "1 s",
    "2 s",
    "4 s",
    "8 s",
    "16 s",
    "32 s",
    "1 min",
    "2 min",
    "4 min",
    "8 min",
    "16 min",
    "32 min",
)

#: The most features and pages one reply is read for; more are counted, not kept.
MAX_ITEMS: Final[int] = 256
READ: Final[str] = "read"
NOT_READ: Final[str] = "not read"


def hex_bytes(value: object) -> bytes | None:
    """Hex text as bytes, or None for anything else. Never raises."""
    if not isinstance(value, str):
        return None
    try:
        return bytes.fromhex(value)
    except ValueError:
        return None


def _text(raw: bytes) -> str:
    """INQUIRY's space-padded ASCII as plain text, with anything unprintable dropped."""
    return "".join(chr(b) for b in raw if 0x20 <= b < 0x7F).strip()


@dataclass(frozen=True)
class Identity:
    """INQUIRY's vendor, product and firmware revision."""

    vendor: str
    product: str
    revision: str

    def describe(self) -> str:
        return f"{self.vendor} {self.product}, firmware {self.revision or 'not read'}"


def inquiry_identity(reply: bytes | None) -> Identity | None:
    """INQUIRY's identity, or None when the reply is too short to hold it."""
    if reply is None or len(reply) < 36:
        return None
    return Identity(_text(reply[8:16]), _text(reply[16:32]), _text(reply[32:36]))


@dataclass(frozen=True)
class Feature:
    """One GET CONFIGURATION feature: its code and whether it is current."""

    code: int
    current: bool


def features(reply: bytes | None) -> tuple[Feature, ...]:
    """Every feature in a GET CONFIGURATION reply, in order. Never raises.

    The header's first four bytes are the length of what follows them, so the
    walk stops there even when the reply kept more.
    """
    if reply is None or len(reply) < 8:
        return ()
    end = min(len(reply), 4 + int.from_bytes(reply[0:4], "big"))
    found: list[Feature] = []
    index = 8
    while index + 4 <= end and len(found) < MAX_ITEMS:
        code = int.from_bytes(reply[index : index + 2], "big")
        found.append(Feature(code, bool(reply[index + 2] & 0x01)))
        index += 4 + reply[index + 3]
    return tuple(found)


def mode_pages(reply: bytes | None) -> dict[int, bytes]:
    """``{page code: the page's bytes}`` from a MODE SENSE (10) reply. Never raises.

    A subpage is keyed ``code << 8 | subpage`` so it never shadows its page. A
    page cut short by the reply's end is kept as far as it goes, and decoded
    only where its bytes reach.
    """
    if reply is None or len(reply) < 8:
        return {}
    end = min(len(reply), 2 + int.from_bytes(reply[0:2], "big"))
    index = 8 + int.from_bytes(reply[6:8], "big")
    pages: dict[int, bytes] = {}
    while index + 2 <= end and len(pages) < MAX_ITEMS:
        code = reply[index] & 0x3F
        if reply[index] & 0x40:  # SPF: a subpage, with a four-byte header
            if index + 4 > end:
                break
            key = code << 8 | reply[index + 1]
            length = 4 + int.from_bytes(reply[index + 2 : index + 4], "big")
        else:
            key = code
            length = 2 + reply[index + 1]
        if code == 0 and length == 2:
            break  # padding, not a page
        pages.setdefault(key, reply[index : min(end, index + length)])
        index += length
    return pages


def _byte(page: bytes | None, at: int) -> int | None:
    return page[at] if page is not None and len(page) > at else None


def _word(page: bytes | None, at: int, size: int) -> int | None:
    if page is None or len(page) < at + size:
        return None
    return int.from_bytes(page[at : at + size], "big")


def _bit(value: int | None, mask: int) -> bool | None:
    return None if value is None else bool(value & mask)


@dataclass(frozen=True)
class DriveSettings:
    """The settings decoded from the ``current`` pages. None is not read."""

    read_retry_count: int | None = None
    error_recovery_flags: int | None = None
    read_cache_disabled: bool | None = None
    inactivity_multiplier: int | None = None
    idle_enabled: bool | None = None
    idle_timer_100ms: int | None = None
    standby_enabled: bool | None = None
    standby_timer_100ms: int | None = None
    lock_supported: bool | None = None
    lock_state: bool | None = None
    max_read_kbs: int | None = None
    current_read_kbs: int | None = None

    def describe(self) -> str:
        """One line a person reads; each value or "not read"."""

        def said(value: object) -> str:
            if value is None:
                return NOT_READ
            if isinstance(value, bool):
                return "yes" if value else "no"
            return str(value)

        def timer(enabled: bool | None, tenths: int | None) -> str:
            if enabled is None and tenths is None:
                return NOT_READ
            state = said(enabled) if enabled is not None else "enable bit not read"
            span = f"{tenths / 10:g} s" if tenths is not None else "time not read"
            return f"{span} (enabled: {state})"

        multiplier = self.inactivity_multiplier
        inactivity = (
            INACTIVITY_WORDS[multiplier]
            if multiplier is not None and 0 <= multiplier < len(INACTIVITY_WORDS)
            else NOT_READ
        )
        return (
            f"read retries {said(self.read_retry_count)}; "
            f"read cache disabled {said(self.read_cache_disabled)}; "
            f"spin-down after {inactivity}; "
            f"idle timer {timer(self.idle_enabled, self.idle_timer_100ms)}; "
            f"standby timer {timer(self.standby_enabled, self.standby_timer_100ms)}; "
            f"tray lock supported {said(self.lock_supported)}, "
            f"locked {said(self.lock_state)}; "
            f"read speed {said(self.current_read_kbs)} of "
            f"{said(self.max_read_kbs)} kB/s"
        )


def settings_from_pages(pages: Mapping[int, bytes]) -> DriveSettings:
    """The settings, from the ``current`` page control's pages. Never raises."""
    recovery = pages.get(ERROR_RECOVERY_PAGE)
    caching = pages.get(CACHING_PAGE)
    cd = pages.get(CD_PARAMETERS_PAGE)
    power = pages.get(POWER_CONDITION_PAGE)
    caps = pages.get(CAPABILITIES_PAGE)
    power_bits = _byte(power, 3)
    lock = _byte(caps, 6)
    inactivity = _byte(cd, 3)
    return DriveSettings(
        read_retry_count=_byte(recovery, 3),
        error_recovery_flags=_byte(recovery, 2),
        read_cache_disabled=_bit(_byte(caching, 2), 0x01),
        inactivity_multiplier=None if inactivity is None else inactivity & 0x0F,
        idle_enabled=_bit(power_bits, 0x02),
        idle_timer_100ms=_word(power, 4, 4),
        standby_enabled=_bit(power_bits, 0x01),
        standby_timer_100ms=_word(power, 8, 4),
        lock_supported=_bit(lock, 0x01),
        lock_state=_bit(lock, 0x02),
        max_read_kbs=_word(caps, 8, 2) or None,
        current_read_kbs=_word(caps, 14, 2) or None,
    )
