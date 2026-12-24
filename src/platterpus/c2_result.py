# SPDX-License-Identifier: GPL-3.0-only
"""What a drive DID when it was asked for C2 pointers, kept in its profile (TASKS R322).

**Why.** ``C2 error pointers:`` in the drive report is the drive's own claim, from its
capabilities page (``c2_declaration``), and the claim can be wrong: the test rig's
Pioneer declares no C2 and returns C2 pointers when it is asked (the fork's probe of
2026-11-11). EAC tells its user what the drive does, by trying it. The answer was
already on file, in the record of every drive test that sends ``--read-c2``, and
nobody read it out. The owner's word of 2026-12-09 was to derive it from those
records first, and to ask the fork for a measuring command only where that cannot do.

**Nothing new is sent to a drive.** Only the drive tests send ``--read-c2``; an app
rip never does (``adapters/drive_flags_args.assert_no_read_c2``), so a drive no test
has asked stays *not asked*, which is not *no*.

**The three answers, and what each one is worth:**

* :data:`FLAGGED`: a read came back with a byte flagged, so the drive returns
  pointers. The one answer that proves anything about the drive.
* :data:`REFUSED`: no read was flagged and at least one C2 read did not complete, and
  was read again without C2.
* :data:`NOTHING_FLAGGED`: every C2 read completed and none flagged a byte. On a clean
  disc a drive with working pointers and one that always returns zeros look the same.

A flagged byte is what the drive's pointers say, **not a byte known to be wrong** (the
fork's rule for these keys, their round 44 lap 3 S17).

Pure, Qt-free, never raises; the record's keys are read by ``record_failed_reads``,
their one reader. ``tests/test_c2_result.py`` holds it, on a real run's record.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from platterpus import inbound_text
from platterpus.adapters.drive_flags_args import READ_C2_FLAG
from platterpus.diagnostics_record import record_path_from_argv
from platterpus.record_failed_reads import READ, parse_c2_reads

log = logging.getLogger(__name__)

FLAGGED: Final[str] = "flagged"
REFUSED: Final[str] = "refused"
NOTHING_FLAGGED: Final[str] = "nothing_flagged"
_STATES: Final[frozenset[str]] = frozenset({FLAGGED, REFUSED, NOTHING_FLAGGED})

#: A record is some 50 KB; past this it is not one, and is not read into memory.
_MAX_RECORD_BYTES: Final[int] = 32 * 1024 * 1024
#: No count of reads in one record comes near this; a larger one is a bad file.
_MAX_COUNT: Final[int] = 10**9


@dataclass(frozen=True)
class C2Result:
    """One ``--read-c2`` run's answer. Saved per drive in its profile."""

    state: str
    #: Tracks read with C2 pointers, reads that flagged a byte, reads refused.
    tracks: int
    flagged_reads: int
    refused_reads: int
    #: The ripper that asked, as its record names itself, and when it finished.
    ripper: str = ""
    finished_at: str = ""


def _text(value: object, limit: int = 120) -> str:
    """A string of the record's, screened for the page it is shown on."""
    return (
        inbound_text.screen_line(value[:limit]).text if isinstance(value, str) else ""
    )


def _utc(value: object) -> str:
    """The record's own time (local, with its offset) in UTC, as every record keeps it."""
    try:
        when = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        when = None
    if when is None or when.tzinfo is None:
        return ""
    return when.astimezone(UTC).isoformat(timespec="seconds")


def from_record(record: object) -> C2Result | None:
    """The answer in one ``cyanrip-diagnostics`` record, or ``None`` when no track in
    it was read with C2 pointers (nothing was asked). Pure; never raises."""
    try:
        rip = record.get("rip") if isinstance(record, Mapping) else None
        rows = rip.get("track_state") if isinstance(rip, Mapping) else None
        if not isinstance(record, Mapping) or not isinstance(rows, list):
            return None
        asked = [
            c2
            for c2 in (parse_c2_reads(r) for r in rows if isinstance(r, Mapping))
            if c2.state == READ
        ]
        if not asked:
            return None
        flagged = sum(
            len(c.reads) + c.not_kept + (c.dropped_by_ripper or 0) for c in asked
        )
        refused = sum(c.refused_reads or 0 for c in asked)
        state = FLAGGED if flagged else (REFUSED if refused else NOTHING_FLAGGED)
        about = record.get("cyanrip")
        named = (
            [_text(about.get(key), 60) for key in ("version", "vcs")]
            if isinstance(about, Mapping)
            else []
        )
        return C2Result(
            state=state,
            tracks=len(asked),
            flagged_reads=min(flagged, _MAX_COUNT),
            refused_reads=min(refused, _MAX_COUNT),
            ripper=" ".join(part for part in named if part),
            finished_at=_utc(record.get("finished_at")),
        )
    except (AttributeError, TypeError, ValueError):
        log.exception("could not read the C2 answer out of a ripper record")
        return None


def from_file(path: Path) -> C2Result | None:
    """:func:`from_record` of a file. Reads the disk, so never on the GUI thread."""
    try:
        if path.stat().st_size > _MAX_RECORD_BYTES:
            log.warning("the ripper record %s is too large to read", path.name)
            return None
        return from_record(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        log.info("no C2 answer read from %s: %s", path.name, exc)
        return None


def of_step(argv: Sequence[str], cwd: Path, started_at: float) -> C2Result | None:
    """What a finished ripper command that asked for C2 pointers learned, or ``None``
    for one that did not ask, or whose record is not there. A record last written
    before ``started_at`` (seconds since the epoch) is an earlier run's, left by a
    hand-typed name used twice, and is not this drive's answer. Reads the disk."""
    if READ_C2_FLAG not in argv:
        return None
    path = record_path_from_argv(argv, cwd)
    try:
        # A second of slack: some file systems keep whole seconds.
        if path is None or path.stat().st_mtime < started_at - 1.0:
            return None
    except OSError as exc:
        log.info("the C2 command wrote no record: %s", exc)
        return None
    return from_file(path)


def keep(existing: C2Result | None, new: C2Result) -> C2Result:
    """Which answer the profile holds. A drive that has once flagged a byte returns
    pointers, and a later clean disc or refusal does not undo that; otherwise the
    newest answer stands. Pure."""
    if existing is not None and existing.state == FLAGGED and new.state != FLAGGED:
        return existing
    return new


def words(result: C2Result | None) -> str:
    """The answer in one plain sentence part, for the drive report. Never raises."""
    if result is None:
        return "not asked (only the drive tests ask)"
    refused = f"; {result.refused_reads} C2 read(s) did not complete"
    said = {
        FLAGGED: f"returns them: {result.flagged_reads} read(s) flagged bytes"
        + (refused if result.refused_reads else ""),
        REFUSED: f"none flagged a byte{refused} and were read again without",
        NOTHING_FLAGGED: "every C2 read completed and none flagged a byte, which a "
        "clean disc and a drive without them both give",
    }.get(result.state, "an answer this version does not know")
    by = ", ".join(p for p in (result.ripper, result.finished_at) if p)
    return f"{said} ({result.tracks} track(s){f'; {by}' if by else ''})"


def to_dict(result: C2Result | None) -> dict[str, object] | None:
    """JSON-ready values for ``drive_profiles.json``."""
    return asdict(result) if result is not None else None


def from_dict(raw: object) -> C2Result | None:
    """Rebuild a saved answer; ``None`` when absent or not one (an older file, a hand
    edit). Every field is checked, and one bad count drops the whole answer: half an
    answer would be shown as a whole one. Never raises."""
    if not isinstance(raw, Mapping):
        return None
    state = raw.get("state")
    tracks = _saved_count(raw.get("tracks"))
    flagged = _saved_count(raw.get("flagged_reads"))
    refused = _saved_count(raw.get("refused_reads"))
    if not isinstance(state, str) or state not in _STATES:
        return None
    if tracks is None or flagged is None or refused is None:
        return None
    return C2Result(
        state,
        tracks,
        flagged,
        refused,
        ripper=_text(raw.get("ripper")),
        finished_at=_text(raw.get("finished_at"), 40),
    )


def _saved_count(value: object) -> int | None:
    return value if type(value) is int and 0 <= value <= _MAX_COUNT else None
