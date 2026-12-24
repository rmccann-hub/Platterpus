"""What X7's rip's own record says of the tray and its lock (TASKS R402). Pure but the read.

**Why this exists.** R397 taught ``press-eject-button`` to see a press the drive
reported, and left one thing *not determined*: whether the lock kept the tray
shut until the rip let go, since the app does not read the tray while a rip
holds the drive. The rip's ``--diagnostics`` record can say, in the drive's own
answers. On the owner's Full acceptance run of 2026-12-19 it did:

* three failed reads in ``rip.track_state[].failed_reads`` carried sense key 2
  (NOT READY), ASC 3Ah, ASCQ 02h, *medium not present, tray open* (SPC; ASCQ 01h
  is *tray closed*), the first at 16:25:43.029Z, while cyanrip held the drive:
  the tray was open under the lock;
* MODE SENSE page 2Ah byte 6 bit 1, *Lock State*, read 1 at the open
  (``drive_declared.mode_sense_all_pages``, ``current``) and 0 at exit
  (``drive_declared.declared_at_exit.capabilities_page``), which cyanrip asks
  before it lets its own lock go (``drive_declarations.lock_bits_at_exit`` cites
  where): the lock was off by the rip's end.

**What it reads with, all existing:** ``record_failed_reads.parse_failed_reads``
for each row's sense (and, since R402, its ``utc``), and
``drive_declarations.lock_bits`` / ``lock_bits_at_exit`` for page 2Ah, the readers
drive setup and the report already use. Nothing here asks the drive anything.

**Tri-state, and never a claim from an absence.** ``tray_open_reported`` is True
(a failed read said so), False (failed reads were listed and none said so) or
None (none listed); False is worded exactly as None, because a read that never
failed says nothing about the tray, and no word here says the lock held. A
record not read leaves every field None and says why. :func:`read_record` and
the words are pure and never raise (a ``hypothesis`` property holds that in
``tests/test_locked_eject.py``); :func:`load_records` touches the disk, so the
step runs it on a helper thread, never the GUI thread.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus import drive_declarations
from platterpus.record_failed_reads import READ as LIST_READ
from platterpus.record_failed_reads import parse_failed_reads
from platterpus.ripper_ending import (
    MAX_RECORD_BYTES,
    RECORD_SCHEMA_PREFIX,
    STATE_ABSENT,
    STATE_NOT_REQUESTED,
    STATE_READ,
    STATE_UNREADABLE,
    STATE_UNRECOGNISED,
)

log = logging.getLogger(__name__)

#: SPC's sense for *medium not present*: key 2 NOT READY, ASC 3Ah; ASCQ 02h says
#: the tray is open, 01h that it is closed.
NOT_READY: Final[int] = 0x02
MEDIUM_NOT_PRESENT: Final[int] = 0x3A
TRAY_OPEN: Final[int] = 0x02
TRAY_CLOSED: Final[int] = 0x01

#: The most records one rip's worker lists that are read, and track rows a record.
MAX_RECORDS: Final[int] = 8
MAX_TRACK_ROWS: Final[int] = 200

#: R397's words for what the app cannot see, kept where the record settles nothing.
NOT_DETERMINED: Final[str] = (
    "the app does not read the tray while a rip holds the drive, so whether the "
    "lock kept it shut until the rip let go is not determined"
)
#: What is left when the record shows the lock off by the end, but no open tray.
_OPEN_NOT_DETERMINED: Final[str] = (
    "the app does not read the tray while a rip holds the drive, so whether the "
    "tray opened before the rip let go is not determined"
)


@dataclass(frozen=True)
class TrayLockRecord:
    """The record's word on the tray and the lock. ``None`` is not determined."""

    #: ``ripper_ending``'s reading states; every field below is None unless read.
    state: str = STATE_NOT_REQUESTED
    detail: str = "no record was named for this rip"
    tray_open_reported: bool | None = None
    #: The earliest tray-open read's ``utc``; None when it gave none.
    tray_open_utc: str | None = None
    tray_closed_reported: bool | None = None
    tray_closed_utc: str | None = None
    #: Page 2Ah's Lock State at the open and at exit.
    lock_at_open: bool | None = None
    lock_at_exit: bool | None = None


def _earliest(times: list[str | None]) -> str | None:
    """The earliest of one form of ISO 8601 UTC, which sorts as text."""
    given = [t for t in times if t is not None]
    return min(given) if given else None


def _medium_reads(rip: object) -> tuple[list[str | None], list[str | None], bool]:
    """``(tray-open reads' utc, tray-closed reads' utc, any list read)``."""
    rows = rip.get("track_state") if isinstance(rip, Mapping) else None
    opened: list[str | None] = []
    closed: list[str | None] = []
    listed = False
    for row in rows[:MAX_TRACK_ROWS] if isinstance(rows, list) else ():
        failed = parse_failed_reads(row) if isinstance(row, Mapping) else None
        if failed is None or failed.state != LIST_READ:
            continue
        listed = True
        for read in failed.reads:
            if (read.sense_key, read.asc) != (NOT_READY, MEDIUM_NOT_PRESENT):
                continue
            if read.ascq == TRAY_OPEN:
                opened.append(read.utc)
            elif read.ascq == TRAY_CLOSED:
                closed.append(read.utc)
    return opened, closed, listed


def read_record(data: object) -> TrayLockRecord:
    """One parsed record's word on the tray and the lock. Pure; never raises."""
    try:
        if not isinstance(data, Mapping):
            return TrayLockRecord(STATE_UNRECOGNISED, "the record is not a JSON object")
        schema = data.get("schema")
        if not isinstance(schema, str) or not schema.startswith(RECORD_SCHEMA_PREFIX):
            return TrayLockRecord(
                STATE_UNRECOGNISED, "the file is not a cyanrip diagnostics record"
            )
        opened, closed, listed = _medium_reads(data.get("rip"))
        return TrayLockRecord(
            STATE_READ,
            "",
            tray_open_reported=bool(opened) if listed else None,
            tray_open_utc=_earliest(opened),
            tray_closed_reported=bool(closed) if listed else None,
            tray_closed_utc=_earliest(closed),
            lock_at_open=drive_declarations.lock_bits(data)[1],
            lock_at_exit=drive_declarations.lock_bits_at_exit(data)[1],
        )
    except (AttributeError, TypeError, ValueError, RecursionError):
        return TrayLockRecord(STATE_UNRECOGNISED, "the record could not be read")


def combine(readings: Sequence[TrayLockRecord]) -> TrayLockRecord:
    """Several passes' records as the rip's: the earliest tray seen, the lock at
    the first open read and the last exit read. Pure; never raises."""
    read = [r for r in readings if r.state == STATE_READ]
    if not read:
        return readings[0] if readings else TrayLockRecord()

    def seen(flags: list[bool | None]) -> bool | None:
        return True if True in flags else (False if False in flags else None)

    opens = [r.lock_at_open for r in read if r.lock_at_open is not None]
    exits = [r.lock_at_exit for r in read if r.lock_at_exit is not None]
    return TrayLockRecord(
        STATE_READ,
        "",
        tray_open_reported=seen([r.tray_open_reported for r in read]),
        tray_open_utc=_earliest([r.tray_open_utc for r in read]),
        tray_closed_reported=seen([r.tray_closed_reported for r in read]),
        tray_closed_utc=_earliest([r.tray_closed_utc for r in read]),
        lock_at_open=opens[0] if opens else None,
        lock_at_exit=exits[-1] if exits else None,
    )


def load_record(path: Path) -> TrayLockRecord:
    """One record file, bounded. Touches the disk: a helper thread only. Never raises."""
    try:
        size = path.stat().st_size
        if size > MAX_RECORD_BYTES:
            return TrayLockRecord(
                STATE_UNREADABLE, f"{path.name} is {size} bytes, over the bound"
            )
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return TrayLockRecord(STATE_ABSENT, f"{path.name} was not written")
    except OSError as exc:  # the reason, not the path: no home folder in words
        log.warning("X7 could not read the rip's record %s: %r", path, exc)
        why = exc.strerror or type(exc).__name__
        return TrayLockRecord(STATE_UNREADABLE, f"{path.name}: {why}")
    try:
        data: object = json.loads(text)
    except (ValueError, RecursionError) as exc:
        return TrayLockRecord(STATE_UNREADABLE, f"{path.name} is not JSON: {exc}")
    return read_record(data)


def load_records(paths: Sequence[Path]) -> TrayLockRecord:
    """Every record the rip's worker listed, read and combined. A helper thread only."""
    return combine([load_record(p) for p in paths[:MAX_RECORDS]])


def record_paths(worker: object) -> tuple[Path, ...]:
    """Where the rip's worker says its records are. GUI thread; never raises.

    ``RipWorker.diagnostics_records`` is a PROPERTY. Until 2026-12-24 this called
    it as a method, so no rip on a real drive ever had its record read (TASKS R424).
    """
    try:
        listed = getattr(worker, "diagnostics_records", ())
        return tuple(p for p in listed if isinstance(p, Path))[:MAX_RECORDS]
    except (RuntimeError, TypeError):  # a worker Qt already deleted: none
        return ()


def as_reading(value: object) -> TrayLockRecord | None:
    """A helper thread's answer as a reading, or None when it gave none."""
    return value if isinstance(value, TrayLockRecord) else None


# --- The words ------------------------------------------------------------------


def notes(reading: TrayLockRecord | None) -> list[str]:
    """What else the record shows: a tray-closed sense, and page 2Ah's Lock State
    at the open and at exit when the open's read 1. Pure; never raises."""
    found: list[str] = []
    if reading is None:
        return found
    if reading.tray_closed_reported:
        at = reading.tray_closed_utc or "a time the record does not give"
        found.append(
            f"a failed read at {at} reported no disc with the tray CLOSED (sense key "
            "2, ASC 3Ah, ASCQ 01h), not the tray open"
        )
    if reading.lock_at_open is True and reading.lock_at_exit is False:
        found.append(
            "the lock was off by the rip's end: the rip's own record reads page 2Ah's "
            "Lock State 1 at the open and 0 at exit, asked before cyanrip lets its "
            "lock go"
        )
    elif reading.lock_at_open is True and reading.lock_at_exit is True:
        found.append(
            "the rip's own record reads page 2Ah's Lock State 1 at the open and still "
            "1 at exit, asked before cyanrip lets its lock go"
        )
    return found


def with_notes(words: str, reading: TrayLockRecord | None) -> str:
    """``words``, then each of :func:`notes`."""
    return "; ".join([words, *notes(reading)])


def record_clause(reading: TrayLockRecord | None) -> str:
    """What the record settles about the tray while the rip held it, and R397's
    *not determined* for what it does not. Pure; never raises."""
    if reading is None:
        return NOT_DETERMINED
    if reading.tray_open_reported:
        at = reading.tray_open_utc or "a time the record does not give"
        return with_notes(
            f"the drive reported its tray OPEN at {at} while the rip held the drive "
            "(a failed read's sense: key 2, ASC 3Ah, ASCQ 02h, in the rip's own "
            "record), so the lock did not keep it shut",
            reading,
        )
    off = reading.lock_at_open is True and reading.lock_at_exit is False
    rest = _OPEN_NOT_DETERMINED if off else NOT_DETERMINED
    if reading.state != STATE_READ:
        rest = f"{rest} (the rip's own record was not read: {reading.detail})"
    return "; ".join([*notes(reading), rest])
