# SPDX-License-Identifier: GPL-3.0-only
"""What a drive declares about itself, read once at drive setup (TASKS R152).

**Why this exists.** The owner's rule of 2026-11-12: *test the drive once, up
front, and save it to its profile.* Until R152 the drive's own declarations
(accurate stream, C2 error pointers, its read-speed cap, the tray lock) were read
only inside a rip, so nothing outside a rip could say what a drive is. The fork
confirmed that ``cyanrip -I`` prints the ``Accurate stream:`` and ``C2 errors:``
lines without ripping, from the same capability queries a rip runs (their round
39 lap 7 S6, ``cyanrip@e501a060:src/cyanrip_main.c:435-466``), and with
``--read-vendor-settings`` and ``--diagnostics`` its ``-j`` record keeps the
replies whole (``record_drive_declared``). Drive setup runs that probe on its
worker thread (``adapters/drive_declarations_probe.py``) and this module turns
what came back into one small record the drive profile keeps.

**What it reads, and from where.**

* ``Accurate stream:`` and ``C2 errors:`` from the probe's own output, read by the
  parsers the rip log uses (``parsers.cyanrip_log.accurate_stream_state``,
  ``c2_declaration.c2_declaration_state``), so one wording means one state
  whichever route printed it.
* The read-speed cap from the record, by ``drive_speed_state.cap_from_record``,
  the same reader the drive-speed comparison uses (R255).
* The tray lock from the same record: MODE SENSE page 2Ah, byte 6, bit 1 is the
  *Lock State* and bit 0 says the drive can lock at all (MMC-3 §6.3.11; the
  fork's round 44 lap 1 S18 asked that we carry bit 1, our lap 2 S13).

**Declarations, not measurements**, and tri-state throughout: a value the probe
did not read is ``None`` or ``not_present``, said as "not read", never "no".
Pure, Qt-free, never raises.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from platterpus import drive_speed_state
from platterpus.c2_declaration import c2_declaration_state
from platterpus.parsers.cyanrip_log import accurate_stream_state
from platterpus.parsers.rip_log import DRIVE_FACT_NOT_PRESENT

#: The words that name this probe in the profile and the drive report.
PROBE_WORDS: Final[str] = "cyanrip -I --read-vendor-settings"
#: The same probe on a build that takes no ``--diagnostics`` (stock cyanrip):
#: only the two printed lines come back.
PROBE_WORDS_PLAIN: Final[str] = "cyanrip -I"

#: Page 2Ah byte 6: bit 0 *Lock* (the drive can lock its tray), bit 1 *Lock State*.
_LOCK_BYTE: Final[int] = 6
_LOCK_SUPPORTED_BIT: Final[int] = 0x01
_LOCK_STATE_BIT: Final[int] = 0x02

# Named groups, never columns (Code conventions). One line each, anywhere in
# the output: the probe prints a disc header and these sit inside it. Bounded
# (`tests/test_regex_bounded_time.py`); the value parsers strip what is kept.
_ACCURATE_STREAM_LINE: Final[re.Pattern[str]] = re.compile(
    r"^Accurate stream:[ \t]{1,40}(?P<value>[^\n]{1,300})", re.M
)
_C2_LINE: Final[re.Pattern[str]] = re.compile(
    r"^C2 errors:[ \t]{1,40}(?P<value>[^\n]{1,300})", re.M
)
#: The disc's AccurateRip ID, which the offset search's record needs (R250).
_ACCURATERIP_ID_LINE: Final[re.Pattern[str]] = re.compile(
    r"^AccurateRip ID:[ \t]+(?P<value>[0-9A-Fa-f]{8}-[0-9A-Fa-f]{8}-[0-9A-Fa-f]{8})"
    r"[ \t]*$",
    re.M,
)


@dataclass(frozen=True)
class DriveDeclarations:
    """What one probe read about the drive. Saved per drive in its profile."""

    #: When the probe ran, ISO-8601 UTC.
    read_at: str = ""
    #: Which probe it was (:data:`PROBE_WORDS` or :data:`PROBE_WORDS_PLAIN`).
    probe: str = ""
    #: ``rip_log.ACCURATE_STREAM_*`` state, or ``not_present`` with no line.
    accurate_stream: str = DRIVE_FACT_NOT_PRESENT
    #: The ripper's parenthetical (or an unrecognised value, bounded).
    accurate_stream_reason: str = ""
    #: ``c2_declaration.C2_*`` state, or ``not_present`` with no line.
    c2: str = DRIVE_FACT_NOT_PRESENT
    c2_reason: str = ""
    #: Page 2Ah's maximum and current read speed, kB/s (1000 bytes); None unread.
    max_read_kb: int | None = None
    current_read_kb: int | None = None
    #: Page 2Ah byte 6 bit 0 (the drive can lock) and bit 1 (it is locked now).
    lock_supported: bool | None = None
    lock_state: bool | None = None
    #: Pioneer's PureRead mode from the vendor reply, when one was read.
    pureread: str | None = None
    #: Why the record was not read ("" when it was, or never asked for).
    note: str = ""

    def cap_x(self) -> float | None:
        """The read-speed cap as a multiple of 1x, or ``None`` when it was not read."""
        return drive_speed_state.SpeedCap(self.max_read_kb).cap_x()


@dataclass(frozen=True)
class DeclarationsReading:
    """One run of the probe: what it read, the disc's AccurateRip ID, or why not.

    ``declarations`` is ``None`` when nothing at all was read, and ``error`` then
    carries the ripper's own sentence for the user. ``disc_accuraterip_id`` is
    the inserted disc's (``""`` unread), which the offset record keeps (R250).
    """

    declarations: DriveDeclarations | None = None
    disc_accuraterip_id: str = ""
    error: str = ""


def accuraterip_disc_id(output: str) -> str:
    """The disc's ``AccurateRip ID:`` from ``-I`` output, lower case, or ``""``."""
    try:
        match = _ACCURATERIP_ID_LINE.search(output or "")
    except TypeError:
        return ""
    return match.group("value").lower() if match else ""


def lock_bits(record: object) -> tuple[bool | None, bool | None]:
    """``(lock supported, lock state)`` from a ``-j`` record's page 2Ah. Never raises.

    Read from the ``current`` page control, as the read-speed cap is. ``(None, None)``
    when the record holds no answered capabilities page.
    """
    try:
        declared = record.get("drive_declared") if isinstance(record, Mapping) else None
        pages = (
            declared.get("mode_sense_all_pages")
            if isinstance(declared, Mapping)
            else None
        )
        if not isinstance(pages, list):
            return None, None
        for reply in pages:
            if isinstance(reply, Mapping) and reply.get("page_control") == "current":
                bits = _reply_lock_bits(reply)
                if bits is not None:
                    return bits
        return None, None
    except (AttributeError, TypeError, ValueError):
        return None, None


def lock_bits_at_exit(record: object) -> tuple[bool | None, bool | None]:
    """``(lock supported, lock state)`` from ``declared_at_exit``'s page 2Ah. Never raises.

    ``/16``'s; cyanrip asks it before it lets its own lock go
    (``cyanrip@b01dfff:src/cyanrip_main.c:6333``, then ``cyanrip_ctx_end`` at
    ``:6350``, whose ``crip_tray_unlock`` is at ``:609``; TASKS R402). ``(None,
    None)`` with no answered page: a run that did not reach its end, or older.
    """
    try:
        declared = record.get("drive_declared") if isinstance(record, Mapping) else None
        at_exit = (
            declared.get("declared_at_exit") if isinstance(declared, Mapping) else None
        )
        reply = (
            at_exit.get("capabilities_page") if isinstance(at_exit, Mapping) else None
        )
        return _reply_lock_bits(reply) or (None, None)
    except (AttributeError, TypeError, ValueError):
        return None, None


def _reply_lock_bits(reply: object) -> tuple[bool, bool] | None:
    """Page 2Ah byte 6's two bits from one answered MODE SENSE (10) reply, or None."""
    if not isinstance(reply, Mapping) or not reply.get("answered"):
        return None
    data = reply.get("bytes")
    page = drive_speed_state.capabilities_page(data) if isinstance(data, str) else None
    if page is None or len(page) <= _LOCK_BYTE:
        return None
    byte = page[_LOCK_BYTE]
    return bool(byte & _LOCK_SUPPORTED_BIT), bool(byte & _LOCK_STATE_BIT)


def from_probe(
    output: str,
    record: object,
    *,
    read_at: str,
    probe: str,
    note: str = "",
) -> DriveDeclarations:
    """Build the saved record from one probe's output and ``-j`` record. Never raises.

    ``record`` is the parsed JSON record, or ``None`` when there was none (a stock
    build, or a probe whose record was not written); ``note`` then says why.
    """
    text = output if isinstance(output, str) else ""
    stream, stream_reason = DRIVE_FACT_NOT_PRESENT, ""
    match = _ACCURATE_STREAM_LINE.search(text)
    if match:
        stream, stream_reason = accurate_stream_state(match.group("value"))
    c2, c2_reason = DRIVE_FACT_NOT_PRESENT, ""
    match = _C2_LINE.search(text)
    if match:
        c2, c2_reason = c2_declaration_state(match.group("value"))
    cap = drive_speed_state.cap_from_record(record)
    supported, locked = lock_bits(record)
    return DriveDeclarations(
        read_at=read_at,
        probe=probe,
        accurate_stream=stream,
        accurate_stream_reason=stream_reason,
        c2=c2,
        c2_reason=c2_reason,
        max_read_kb=cap.max_read_kb,
        current_read_kb=cap.current_read_kb,
        lock_supported=supported,
        lock_state=locked,
        pureread=cap.vendor_pureread,
        note=note,
    )


def printed_lines_read(declared: DriveDeclarations) -> bool:
    """Whether either printed line was read. cyanrip prints both once the disc is
    set up, so with neither, a run that exited non-zero failed to start."""
    return (
        declared.accurate_stream != DRIVE_FACT_NOT_PRESENT
        or declared.c2 != DRIVE_FACT_NOT_PRESENT
    )


def read_anything(declared: DriveDeclarations) -> bool:
    """Whether the probe read at least one declaration (a line or the record)."""
    return (
        printed_lines_read(declared)
        or declared.max_read_kb is not None
        or declared.lock_state is not None
    )


# --- Persistence (the profile store calls these; never raise) -------------


def to_dict(declared: DriveDeclarations) -> dict[str, object]:
    """The record as JSON-ready values, for ``drive_profiles.json``."""
    return {
        "read_at": declared.read_at,
        "probe": declared.probe,
        "accurate_stream": declared.accurate_stream,
        "accurate_stream_reason": declared.accurate_stream_reason,
        "c2": declared.c2,
        "c2_reason": declared.c2_reason,
        "max_read_kb": declared.max_read_kb,
        "current_read_kb": declared.current_read_kb,
        "lock_supported": declared.lock_supported,
        "lock_state": declared.lock_state,
        "pureread": declared.pureread,
        "note": declared.note,
    }


def _text(raw: Mapping[str, object], key: str) -> str:
    value = raw.get(key)
    return value[:200] if isinstance(value, str) else ""


def _opt_int(raw: Mapping[str, object], key: str) -> int | None:
    value = raw.get(key)
    return value if type(value) is int and value > 0 else None


def _opt_bool(raw: Mapping[str, object], key: str) -> bool | None:
    value = raw.get(key)
    return value if isinstance(value, bool) else None


def from_dict(raw: object) -> DriveDeclarations | None:
    """Rebuild a saved record; ``None`` when absent or not an object (an older file)."""
    if not isinstance(raw, Mapping):
        return None
    pureread = raw.get("pureread")
    return DriveDeclarations(
        read_at=_text(raw, "read_at"),
        probe=_text(raw, "probe"),
        accurate_stream=_text(raw, "accurate_stream") or DRIVE_FACT_NOT_PRESENT,
        accurate_stream_reason=_text(raw, "accurate_stream_reason"),
        c2=_text(raw, "c2") or DRIVE_FACT_NOT_PRESENT,
        c2_reason=_text(raw, "c2_reason"),
        max_read_kb=_opt_int(raw, "max_read_kb"),
        current_read_kb=_opt_int(raw, "current_read_kb"),
        lock_supported=_opt_bool(raw, "lock_supported"),
        lock_state=_opt_bool(raw, "lock_state"),
        pureread=pureread[:40] if isinstance(pureread, str) else None,
        note=_text(raw, "note"),
    )
