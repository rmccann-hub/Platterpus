# SPDX-License-Identifier: GPL-3.0-only
"""The words, shapes and report block of the *unreadable on this drive* verdict (TASKS R49).

:mod:`platterpus.unreadable_track` decides WHETHER a track is unreadable on this
drive; this module says it, the same way on every surface: the rip report's
per-track block and issue, the EAC-layout log's row and status line, the track
table's Status cell and the rip pane's status line. Split from the decision so
each stays one job and under the module-size heuristic; the data shapes live
here because the words read them and the decision builds them.

**What every sentence carries** (the R49 row: "with each read's time and CRC and
the skip count from the counter"): for each pass that read the track, how many
reads, how long, each value it read (the kept one marked, a value read more than
once counted), and paranoia's own count of skips and hard read errors, saying
whether that count covers every read (the ``-j`` record's counters) or the one
read the log counted. Then which bound ended the re-reads.

Pure; no Qt, no I/O; never raises.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, TypedDict

#: The verdict, in the words every surface prints (the owner's R49 row).
VERDICT: Final[str] = "Not verified: unreadable on this drive"
#: The report's issue code: a warning, since the copy is kept and not verified.
ISSUE_UNREADABLE: Final[str] = "track_unreadable_on_this_drive"
#: The track table's Status cell (status is never colour alone: the ⚠).
CELL_TEXT: Final[str] = "⚠ Unreadable on this drive"
#: The EAC-layout log's status line. It opens ``Copy NOT confirmed`` as the
#: other not-confirmed verdicts do, so a reader scanning for that finds it, and
#: never contains ``Copy OK`` (``eac_track_verdict``'s rule).
EAC_VERDICT: Final[str] = (
    "Copy NOT confirmed — not verified: unreadable on this drive (see Unreadable above)"
)

#: What a pass's ``skips`` and ``read_errors`` count over.
COUNTED_EVERY_READ: Final[str] = "every_read"
COUNTED_ONE_READ: Final[str] = "one_read"

ALBUM_PASS: Final[str] = "the album pass"
SECURING_PASS: Final[str] = "the securing pass"
CHASE: Final[str] = "the verified-read chase"

#: How many values one pass's sentence names before "and N more".
_MAX_NAMED: Final[int] = 8


@dataclass(frozen=True)
class SeenRead:
    """One value a pass read: its EAC CRC32, how many reads gave it, whether kept."""

    crc: str
    times: int | None = None
    kept: bool = False
    #: This read's own time, where something timed it alone (the chase).
    seconds: float | None = None
    #: ``(read number, seconds)`` for each whole read that gave this value, in
    #: read order, where the ``-j`` record timed each one (``.39`` rebuilt's
    #: ``/17`` ``times``, the fork's round 46 lap 3 S8). Empty where it did not.
    each: tuple[tuple[int, float], ...] = ()


@dataclass(frozen=True)
class PassReads:
    """What one pass did to the track: its reads, their time, paranoia's counts."""

    name: str
    reads: int | None
    seen: tuple[SeenRead, ...]
    #: All of this pass's reads of the track together, as measured; None if not.
    seconds: float | None
    skips: int | None
    read_errors: int | None
    #: :data:`COUNTED_EVERY_READ`, :data:`COUNTED_ONE_READ`, or None (not counted).
    counted: str | None
    #: False when the pass stopped before it finished the track; None if unknown.
    finished: bool | None = None


@dataclass(frozen=True)
class Unreadable:
    """One track's verdict: which bounds ended its re-reads, and every pass's reads."""

    number: int
    #: ``(bound kind, words)`` for each bound that ended a pass's re-reads.
    bounds: tuple[tuple[str, str], ...]
    passes: tuple[PassReads, ...]

    @property
    def facts(self) -> str:
        """Every pass's reads and counts, then the bounds: the verdict's evidence."""
        said = " ".join(_pass_sentence(p) for p in self.passes)
        stopped = "; ".join(words for _kind, words in self.bounds)
        return f"{said} Stopped: {stopped}."

    @property
    def sentence(self) -> str:
        return f"{VERDICT}. {self.facts}"


class ReadSecondsEntry(TypedDict):
    #: The read's number, counting from 1, and its own time in seconds.
    read: int
    seconds: float


class SeenReadEntry(TypedDict):
    crc: str
    times: int | None
    kept: bool
    seconds: float | None
    #: v55: each whole read that gave this value, with its own time, where the
    #: record timed each (`/17`); `[]` where it did not.
    each: list[ReadSecondsEntry]


class PassReadsEntry(TypedDict):
    #: ``album pass``, ``securing pass`` or ``verified-read chase``.
    name: str
    reads: int | None
    seconds: float | None
    skips: int | None
    read_errors: int | None
    #: ``every_read`` (the record's counters), ``one_read`` (the log's), or null.
    counted: str | None
    #: False when the pass stopped before it finished the track; null if unknown.
    finished: bool | None
    seen: list[SeenReadEntry]


class StoppedEntry(TypedDict):
    by: str
    words: str


class UnreadableBlock(TypedDict):
    """``tracks[].unreadable_on_this_drive`` (report schema v53, TASKS R49)."""

    verdict: str
    sentence: str
    stopped: list[StoppedEntry]
    passes: list[PassReadsEntry]


def report_block(verdict: Unreadable | None) -> UnreadableBlock | None:
    """The report's per-track block, or None when the verdict does not apply."""
    if verdict is None:
        return None
    return {
        "verdict": VERDICT,
        "sentence": verdict.sentence,
        "stopped": [{"by": kind, "words": words} for kind, words in verdict.bounds],
        "passes": [
            {
                "name": p.name.removeprefix("the "),
                "reads": p.reads,
                "seconds": None if p.seconds is None else round(p.seconds, 2),
                "skips": p.skips,
                "read_errors": p.read_errors,
                "counted": p.counted,
                "finished": p.finished,
                "seen": [
                    {
                        "crc": r.crc,
                        "times": r.times,
                        "kept": r.kept,
                        "seconds": None if r.seconds is None else round(r.seconds, 2),
                        "each": [
                            {"read": n, "seconds": round(t, 2)} for n, t in r.each
                        ],
                    }
                    for r in p.seen
                ],
            }
            for p in verdict.passes
        ],
    }


def block_for(
    verdicts: Mapping[int, Unreadable], number: object
) -> UnreadableBlock | None:
    """:func:`report_block` for track ``number``; None for a number that is not one."""
    if not isinstance(number, int) or isinstance(number, bool):
        return None
    return report_block(verdicts.get(number))


def findings(verdicts: Mapping[int, Unreadable]) -> list[tuple[str, str, str]]:
    """The report's ``issues`` entries: ``(severity, code, message)``, by track."""
    return [
        ("warning", ISSUE_UNREADABLE, f"track {number}: {verdicts[number].sentence}")
        for number in sorted(verdicts)
    ]


def status_clause(numbers: Collection[int]) -> str:
    """The rip pane's status-line clause naming the tracks, or "" for none."""
    listed = sorted(n for n in numbers if isinstance(n, int))
    if not listed:
        return ""
    which = ", ".join(str(n) for n in listed)
    return f" ⚠ {VERDICT}: track{'s' if len(listed) > 1 else ''} {which}."


def eac_row(verdict: Unreadable) -> str:
    """The EAC-layout log's row of ours, above the status line (EAC has none)."""
    return f"     Unreadable: {verdict.facts}"


def _pass_sentence(p: PassReads) -> str:
    """One pass: its reads, their time, the values, paranoia's counts."""
    reads = f" {p.reads} time{'' if p.reads == 1 else 's'}" if p.reads else ""
    sentence = f"{p.name[:1].upper()}{p.name[1:]} read it{reads}"
    if p.finished is False:
        sentence += " and stopped before it finished the track"
    if p.name == CHASE:
        sentence += ", alone each time"
    elif p.seconds is not None and each_read_timed(p.seen):
        # `.39` rebuilt's record times each read (the fork's round 46 lap 3
        # S8), so the values below carry their own times.
        sentence += f" in {_clock(p.seconds)}, each read timed by cyanrip's record"
    elif p.seconds is not None:
        sentence += (
            f" in {_clock(p.seconds)} (cyanrip times a track's reads together, "
            "not each read)"
        )
    if p.seen:
        sentence += f": {_values(p.seen)}"
    if p.skips is not None and p.read_errors is not None:
        over = (
            "over every read"
            if p.counted == COUNTED_EVERY_READ
            else ("in the one read its log counted")
        )
        sentence += (
            f"; paranoia counted {p.skips:,} skip{'' if p.skips == 1 else 's'} and "
            f"{p.read_errors:,} hard read error{'' if p.read_errors == 1 else 's'} "
            f"{over}"
        )
    return sentence + "."


def _values(seen: Sequence[SeenRead]) -> str:
    """The values a pass read, the kept one marked, a repeated one counted."""
    words: list[str] = []
    for read in seen[:_MAX_NAMED]:
        notes: list[str] = []
        if read.each:
            # Each read's own time, numbered as cyanrip numbers its reads.
            notes.extend(f"read {n} {_read_clock(t)}" for n, t in read.each)
        elif read.times is not None and read.times > 1:
            notes.append(f"{read.times} reads")
        if read.seconds is not None:
            notes.append(_clock(read.seconds))
        if read.kept:
            notes.append("kept")
        words.append(f"{read.crc} ({', '.join(notes)})" if notes else read.crc)
    if len(seen) > _MAX_NAMED:
        words.append(f"and {len(seen) - _MAX_NAMED} more")
    return ", ".join(words)


def each_read_timed(seen: Sequence[SeenRead]) -> bool:
    """True when every value seen carries one own time per read that gave it.

    A value whose count says three reads and whose record times two is not
    timed read by read, and the pass then says cyanrip timed its reads together.
    """
    return bool(seen) and all(
        r.each and (r.times is None or len(r.each) == r.times) for r in seen
    )


def _read_clock(seconds: float) -> str:
    """One read's own time: ``h:mm:ss`` from a minute, below it its own digits.

    ``h:mm:ss`` would print a 0.9 s read as ``0:00:00``, a read that took no time,
    which is the fixed precision the fork's round 46 lap 3 S21 found in our
    extraction speed (0.030x printed as 0.0 X). Three significant digits keep a
    short read's time without inventing any. Pure.
    """
    if seconds >= 60:
        return _clock(seconds)
    return f"{seconds:.3g} s"


def _clock(seconds: float) -> str:
    """Seconds as ``h:mm:ss``, EAC's form for a time."""
    whole = int(seconds)
    return f"{whole // 3600}:{whole // 60 % 60:02d}:{whole % 60:02d}"
