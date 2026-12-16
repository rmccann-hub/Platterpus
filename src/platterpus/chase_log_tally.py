"""The chase re-reads in a test run's bundle: counted, and where their logs are.

**Why** (TASKS R373; the fork's round 46 lap 1 S16 and S17). ``RIPLOGS.txt``
said *"every rip's log, counted"*, and on the Full acceptance run of 2026-12-14
it counted 84 rips: the ones the script's own steps name (``rip_log_tally``).
The run left 227 records of a rip, and 105 of them were the verified-read
chase's re-reads, which that count could not see and did not mention.

**Why the folder count cannot see them.** The chase (TASKS R7,
``workers/verified_read_run.run_chase``) reads one track alone, again and again,
each read into a temporary folder of its own that is deleted after the read,
so no rip folder ever holds a chase read's ``.log``. **Their logs are carried
all the same**: each read's log, whole and signed as cyanrip wrote it, is one
section of its album's ``<album>.platterpus-verified-read.txt``
(``workers/chase_passes.keep_chase_logs``), a small text file the bundle takes
with the album's folder, before any report (``evidence_bundle._collect``). On
that run all 105 were in the bundle, in 8 such files; nothing said so. So the
choice the fork's S17 put (carry them, or count them and say why not) is
"carried, and now counted": this module counts them and names each file.

**Two counts, neither derived from the other** (`CLAUDE.md`: do two surfaces
answer this question, and do they use the same key?):

* the reads each rip's report records: every entry of
  ``read_speed.retried_tracks[].verified_read_chase.attempts``, one per read
  that ran (``chase_record.attempt_block``);
* the sections the bundle carries: each line that opens with
  ``verified_read_chase.CHASE_SECTION_MARK`` in a carried verified-read file.

The chase reads' ``-j`` records (``chase_record_keep``) are said beside them as a
floor. Reads the rip folders on the bundle's own thread, never the GUI's; never
raises.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus.chase_record_keep import CHASE_RECORD_MARK
from platterpus.sibling_names import CHASE_LOG_SUFFIX, REPORT_SUFFIX
from platterpus.verified_read_chase import CHASE_SECTION_MARK

log = logging.getLogger(__name__)

#: A report holds no chase block unless it holds this key; read before parsing,
#: so a run's eighty reports of up to 5 MB are not all parsed to find eight.
_CHASE_KEY: Final[bytes] = b'"verified_read_chase"'

#: How much of a refusal's reason a line quotes (MANIFEST.txt has it all).
_REASON_CHARS: Final[int] = 160


@dataclass(frozen=True)
class ChaseLogs:
    """One rip's chase re-reads: as its report records them, and as carried."""

    #: The verified-read file's name in the archive (``album/<prefix>/…``).
    member: str
    #: Reads the rip's report records; None when no report could say.
    recorded: int | None
    #: Sections of the file the bundle carries; None when it carries none.
    carried: int | None
    #: Why the carried logs fall short of the record; "" when they do not.
    short: str = ""


def recorded_reads(report: Path) -> int | None:
    """How many chase re-reads ``report`` records; None when it cannot say."""
    try:
        data = report.read_bytes()
        if _CHASE_KEY not in data:
            return 0
        parsed: object = json.loads(data)
    except (OSError, ValueError, RecursionError):
        log.warning("could not read the chase re-reads %s records", report.name)
        return None
    speed = parsed.get("read_speed") if isinstance(parsed, dict) else None
    retried = speed.get("retried_tracks") if isinstance(speed, dict) else None
    reads = 0
    for entry in retried if isinstance(retried, list) else ():
        block = entry.get("verified_read_chase") if isinstance(entry, dict) else None
        attempts = block.get("attempts") if isinstance(block, dict) else None
        reads += len(attempts) if isinstance(attempts, list) else 0
    return reads


def carried_sections(chase_log: Path) -> int | None:
    """How many reads' logs ``chase_log`` holds; None when unreadable. Never raises."""
    try:
        with chase_log.open(encoding="utf-8", errors="replace") as handle:
            return sum(1 for line in handle if line.startswith(CHASE_SECTION_MARK))
    except OSError:
        log.warning("could not read %s to count its chase logs", chase_log.name)
        return None


def _verdicts(entries: Sequence[object]) -> dict[str, tuple[bool, str]]:
    return {
        str(getattr(e, "name", "")): (
            bool(getattr(e, "included", False)),
            str(getattr(e, "reason", "")),
        )
        for e in entries
    }


def _short(recorded: int | None, carried: int | None, verdict: str) -> str:
    """Why the carried logs fall short of what the report records, or ""."""
    if verdict:
        return verdict
    if recorded is None:
        return (
            "no report of this rip could say how many chase re-reads it made, so "
            "the logs carried cannot be checked against it"
        )
    if carried is None:
        return f"the report records {recorded} chase re-read(s) and none is counted"
    if carried < recorded:
        return (
            f"{carried} of the {recorded} chase re-read(s) the report records have "
            "their log in the file"
        )
    if carried > recorded:
        return (
            f"the file holds {carried} read log(s) and the report records only "
            f"{recorded}: the two records of the chase disagree"
        )
    return ""


def _one(
    head: str,
    folder: Path,
    report: Path | None,
    chase_log: Path,
    verdicts: dict[str, tuple[bool, str]],
) -> ChaseLogs | None:
    """One rip's chase logs; None when it made no chase re-read."""
    recorded = recorded_reads(report) if report is not None else None
    member = f"{head}/{chase_log.relative_to(folder).as_posix()}"
    on_disk = chase_log.is_file()
    if recorded == 0 and not on_disk:
        return None
    included, reason = verdicts.get(member, (False, ""))
    verdict = ""
    if not on_disk and recorded:
        verdict = (
            f"the report records {recorded} chase re-read(s) and the folder holds "
            f"no {chase_log.name}"
        )
    elif on_disk and not included:
        said = " ".join(reason.split()) or "the bundle has no member of that name"
        cut = said[:_REASON_CHARS] + ("…" if len(said) > _REASON_CHARS else "")
        verdict = f"the file was not carried: {cut} (MANIFEST.txt names why)"
    elif included and reason.startswith("bounded"):
        verdict = (
            f"the file is carried bounded by the bundle's per-file cap ({reason}); "
            "the read logs in its elided middle are not here"
        )
    carried = carried_sections(chase_log) if included else None
    if included and carried is None and not verdict:
        verdict = "the file is carried and could not be read here to count its logs"
    return ChaseLogs(member, recorded, carried, _short(recorded, carried, verdict))


def chase_logs(
    entries: Sequence[object], heads: Sequence[tuple[str, Path]]
) -> list[ChaseLogs] | None:
    """Every rip's chase re-reads in the bundle's folders, in folder order.

    ``heads`` are the rip folders and the archive prefix each went under
    (``rip_log_tally.album_heads``); ``entries`` the bundle's verdicts on every
    member. A report (``<log stem>.platterpus.json``) is paired with the chase
    log of the same stem; a chase log with no report is listed too. None when
    the folders could not be walked. Never raises.
    """
    try:
        verdicts = _verdicts(entries)
        found: list[ChaseLogs] = []
        for head, folder in heads:
            if not folder.is_dir():
                continue
            files = sorted(p for p in folder.rglob("*") if p.is_file())
            reports = {
                p.name[: -len(REPORT_SUFFIX)]: p
                for p in files
                if p.name.endswith(REPORT_SUFFIX)
            }
            chases = {
                p.name[: -len(CHASE_LOG_SUFFIX)]: p
                for p in files
                if p.name.endswith(CHASE_LOG_SUFFIX)
            }
            for stem in sorted(set(reports) | set(chases)):
                report = reports.get(stem)
                chase_log = chases.get(stem)
                if chase_log is None:
                    if report is None:
                        continue
                    chase_log = report.with_name(stem + CHASE_LOG_SUFFIX)
                one = _one(head, folder, report, chase_log, verdicts)
                if one is not None:
                    found.append(one)
        return found
    except Exception:  # noqa: BLE001 — a count for a bundle never raises
        log.exception("could not count the chase re-reads' logs")
        return None


def _is_chase_record(entry: object) -> bool:
    """A chase read's ``-j`` record (``chase_record_keep``), by its file name."""
    name = Path(str(getattr(entry, "name", ""))).name
    return name.startswith("cyanrip-diagnostics-") and CHASE_RECORD_MARK in name


@dataclass(frozen=True)
class ChaseCount:
    """A bundle's chase re-reads, rip by rip, and its chase ``-j`` records."""

    #: Each rip that made a chase re-read, in folder order; None when the rip
    #: folders could not be read (not determined, never "none").
    found: tuple[ChaseLogs, ...] | None
    #: The chase reads' ``-j`` records the bundle carries: a floor, since a read
    #: stopped before cyanrip exits leaves none.
    records: int = 0

    def short_lines(self) -> list[str]:
        """One line per rip whose chase re-reads' logs fall short, for the list
        of rips that left no log (``rip_log_tally.every_rip_without_log``)."""
        return [
            f"chase re-reads, {c.member}: {c.short}"
            for c in self.found or ()
            if c.short
        ]

    def section(self) -> list[str]:
        """``RIPLOGS.txt``'s part on the chase re-reads. Never raises."""
        lines = [
            "CHASE RE-READS (the verified-read chase, TASKS R7, R373): each read one",
            "track alone into a temporary folder of its own, deleted after the read,",
            "so no rip folder holds its log and the counts above leave it out. Its",
            "log, whole and signed as cyanrip wrote it, is one section of its album's",
            f"'<album>{CHASE_LOG_SUFFIX}', carried with the album's folder.",
        ]
        found = self.found
        if found is None:
            return [
                *lines,
                "Chase re-reads: NOT DETERMINED (the rip folders could not be read).",
            ]
        unknown = (
            ""
            if all(c.recorded is not None for c in found)
            else (" (a report that could not say is named below)")
        )
        lines += [
            "Chase re-reads the rips' reports record: "
            f"{sum(c.recorded or 0 for c in found)}, in "
            f"{sum(1 for c in found if c.recorded)} rip(s){unknown}.",
            f"Their logs carried here: {sum(c.carried or 0 for c in found)}, in "
            f"{sum(1 for c in found if c.carried is not None)} file(s).",
            f"Chase -j records carried: {self.records} (a read stopped before "
            "cyanrip exits leaves none, so this is a floor).",
        ]
        lines += [
            f"  {c.member}: {c.carried if c.carried is not None else 'none'} of "
            f"{c.recorded if c.recorded is not None else 'an unknown number'} carried"
            for c in found
        ]
        short = self.short_lines()
        if short:
            lines.append(
                f"SHORT: {len(short)} rip(s) whose chase re-reads' logs are not "
                "all here:"
            )
            lines += [f"  {line}" for line in short]
        elif found:
            lines.append("Every chase re-read the reports record has its log here.")
        else:
            lines.append("No rip of this bundle made a chase re-read.")
        return lines


def count(entries: Sequence[object], heads: Sequence[tuple[str, Path]]) -> ChaseCount:
    """Count a bundle's chase re-reads, reading each rip folder once. Never raises."""
    found = chase_logs(entries, heads)
    try:
        records = sum(
            bool(getattr(e, "included", False)) and _is_chase_record(e) for e in entries
        )
    except Exception:  # noqa: BLE001 — a count for a bundle never raises
        log.exception("could not count the chase reads' -j records")
        records = 0
    return ChaseCount(None if found is None else tuple(found), records)
