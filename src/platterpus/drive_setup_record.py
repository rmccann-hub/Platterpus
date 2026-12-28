# SPDX-License-Identifier: GPL-3.0-only
"""Drive setup's raw record, kept beside the app log (KDD-53, TASKS R404).

**Why this exists.** Drive setup's declarations probe
(``adapters/drive_declarations_probe.py``) asks the drive for its INQUIRY,
MODE SENSE page 2Ah and GET CONFIGURATION replies, and cyanrip writes them whole
into its ``--diagnostics`` record. The probe read that record from a temporary
folder and deleted it, keeping only the few facts the drive profile saves; the
drive report and every bundle carried our readings and none of the drive's own
answers. For the drive we test on, that loses nothing. For a stranger's drive
(the owner's word of 2026-12-21: *"we can't know what we don't know, like other
drives"*) the raw answers are what would teach us what it is.

**Where, and how many.** In the app's own log folder (``paths.LOG_DIR``), beside
``log.txt`` and the drive-speed history: the report bundle already sweeps that
folder's ``.json`` files, and every test bundle carries what it holds (the
acceptance session names them in ``test_session.session_sources``). Every
member of a bundle passes through its home, hostname and name redaction, as the
rips' records do. The newest :data:`KEEP_PER_DRIVE` are kept per drive, so a
drive set up again and again does not fill the folder.

**The name.** ``drivesetup<drive><stamp>.json``: ASCII letters and digits only
(``CLAUDE.md`` → *Artifact filenames that cross machines*, since a person may be
asked to attach one), the drive as its vendor and model squeezed to lower-case
letters and digits, then the UTC time as ``20261221t163000z``. The stamp has a
fixed length, so the drive part is read back unambiguously; no serial number is
ever in the name. The record's own bytes are the drive's answers as given,
which (like every rip's record) can include its serial number; the file kept
here keeps it, and every copy that is sent masks it (``drive_serial``, R407).

Never raises: keeping evidence must not break the setup that made it.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

log = logging.getLogger(__name__)

#: How many records each drive keeps; the oldest beyond this are removed.
KEEP_PER_DRIVE: Final[int] = 3
#: Every kept record's name starts with this.
PREFIX: Final[str] = "drivesetup"
#: A drive with no name to file it under (no INQUIRY in the record).
UNIDENTIFIED: Final[str] = "unidentified"
#: The longest drive part of a name; vendor plus model is about twenty.
_MAX_KEY_CHARS: Final[int] = 40
#: A record bigger than this is not one cyanrip wrote (the probe's own bound).
MAX_RECORD_BYTES: Final[int] = 4 * 1024 * 1024
_STAMP_FORMAT: Final[str] = "%Y%m%dt%H%M%Sz"
#: A kept record's name. Bounded, and anchored at both ends (named groups).
_NAME: Final[re.Pattern[str]] = re.compile(
    r"^drivesetup(?P<key>[a-z0-9]{1,40}?)(?P<stamp>[0-9]{8}t[0-9]{6}z)\.json$"
)
#: INQUIRY's vendor (bytes 8-15) and product (16-31), as hex characters 16-63.
_INQUIRY_NAME_HEX: Final[slice] = slice(16, 64)


@dataclass(frozen=True)
class Kept:
    """What :func:`keep` did: the file it wrote, or why it wrote none."""

    path: Path | None = None
    note: str = ""
    #: Older records of the same drive removed to stay at :data:`KEEP_PER_DRIVE`.
    pruned: tuple[str, ...] = ()


def drive_key(vendor_model: str) -> str:
    """``"PIONEER BD-RW  BDR-209D"`` → ``"pioneerbdrwbdr209d"``; never empty."""
    key = "".join(
        ch for ch in (vendor_model or "").casefold() if ch.isascii() and ch.isalnum()
    )
    return key[:_MAX_KEY_CHARS] or UNIDENTIFIED


def inquiry_name(record: object) -> str:
    """Vendor and model from the record's INQUIRY reply, or ``""``. Never raises.

    The same two fields the kernel shows as the drive's ``vendor`` and
    ``model``, so a record files under the key its drive profile has.
    """
    try:
        declared = record.get("drive_declared") if isinstance(record, Mapping) else None
        inquiry = declared.get("inquiry") if isinstance(declared, Mapping) else None
        text = inquiry.get("bytes") if isinstance(inquiry, Mapping) else None
        if not isinstance(text, str) or len(text) < _INQUIRY_NAME_HEX.stop:
            return ""
        raw = bytes.fromhex(text[_INQUIRY_NAME_HEX])
    except (ValueError, TypeError, AttributeError):
        return ""
    return " ".join(raw.decode("ascii", errors="replace").split())


def record_name(key: str, when: datetime) -> str:
    """``drivesetup<key><stamp>.json`` for a record kept at ``when`` (UTC)."""
    return (
        f"{PREFIX}{drive_key(key)}{when.astimezone(UTC).strftime(_STAMP_FORMAT)}.json"
    )


def _parse(name: str) -> tuple[str, str] | None:
    """``(drive key, stamp)`` of a kept record's name, or ``None``."""
    match = _NAME.match(name)
    return (match.group("key"), match.group("stamp")) if match else None


def drive_of(name: str) -> str:
    """The drive key in a kept record's name; "" when it is not one. Pure."""
    return (_parse(name) or ("", ""))[0]


def kept_records(folder: Path) -> list[Path]:
    """Every kept record in ``folder``, oldest first. ``[]`` when none or unreadable."""
    try:
        found = [p for p in folder.iterdir() if _parse(p.name) and p.is_file()]
    except OSError:
        return []
    return sorted(found, key=lambda p: (_parse(p.name) or ("", ""))[1])


def kept_by_drive(folder: Path) -> dict[str, list[str]]:
    """Drive key to its kept records' names, newest first. Never raises."""
    grouped: dict[str, list[str]] = {}
    for path in reversed(kept_records(folder)):
        parsed = _parse(path.name)
        if parsed is not None:
            grouped.setdefault(parsed[0], []).append(path.name)
    return grouped


def _prune(folder: Path, key: str) -> tuple[str, ...]:
    """Remove this drive's records past the newest :data:`KEEP_PER_DRIVE`."""
    mine = [p for p in kept_records(folder) if (_parse(p.name) or ("",))[0] == key]
    removed: list[str] = []
    for old in mine[: max(0, len(mine) - KEEP_PER_DRIVE)]:
        try:
            old.unlink()
        except OSError as exc:
            log.warning("could not remove the old drive setup record %s: %s", old, exc)
            continue
        removed.append(old.name)
    return tuple(removed)


def keep(
    source: Path, *, drive: str, folder: Path, when: datetime | None = None
) -> Kept:
    """Copy the probe's record ``source`` into ``folder``, byte for byte. Never raises.

    ``drive`` names the drive (vendor and model, or a fallback); the copy is
    written beside its final name and renamed into place, so a half-written
    file never carries the name. The bytes are kept as cyanrip wrote them, even
    when they do not parse: output we do not recognise is kept, not dropped.
    """
    key = drive_key(drive)
    stamp = when or datetime.now(tz=UTC)
    try:
        size = source.stat().st_size
        if size > MAX_RECORD_BYTES:
            return Kept(note=f"the record is {size} bytes, too large to be cyanrip's")
        data = source.read_bytes()
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / record_name(key, stamp)
        partial = folder / f".{target.name}.partial"
        partial.write_bytes(data)
        os.replace(partial, target)
    except FileNotFoundError:
        return Kept(note="cyanrip wrote no record to keep")
    except OSError as exc:
        log.warning("could not keep drive setup's raw record: %s", exc)
        return Kept(note=f"the raw record could not be kept ({exc})")
    pruned = _prune(folder, key)
    log.info(
        "kept drive setup's raw record as %s (%d bytes); the newest %d per drive "
        "are kept%s",
        target,
        len(data),
        KEEP_PER_DRIVE,
        f", removed {', '.join(pruned)}" if pruned else "",
    )
    return Kept(path=target, pruned=pruned)


def kept_in_logs() -> dict[str, list[str]]:
    """:func:`kept_by_drive` of the logs folder (``paths.LOG_DIR``). Never raises."""
    from platterpus import paths

    return kept_by_drive(paths.LOG_DIR)


def report_line(names: Sequence[str]) -> str:
    """The drive report's line for one drive's kept records, newest first."""
    if not names:
        return (
            "Raw setup record: none kept (Set up drive keeps one when it reads "
            "the declarations with an audio CD in)"
        )
    count = (
        "the only one kept" if len(names) == 1 else f"the newest of {len(names)} kept"
    )
    return (
        f"Raw setup record: {names[0]}, {count}, in the logs folder (Help → Report "
        "a problem → Open logs folder); every report bundle carries it. It is the "
        "drive's own answers byte for byte (INQUIRY, MODE SENSE page 2Ah, GET "
        "CONFIGURATION), which like every rip's record can include its serial "
        "number; the copy in a bundle has it masked."
    )
