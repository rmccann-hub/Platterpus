# SPDX-License-Identifier: GPL-3.0-only
"""The drive-speed history read run by run: what the chart shows, in words (TASKS R315).

**Why this exists.** The drive's own read-speed cap moved between 14x and 40x
across the Full acceptance runs (R255, ``drive_speed_state``), and the probes that
say so are kept between runs in ``drive-speed-history.jsonl``
(``drive_speed_compare``). Read as JSON lines, a dozen runs of a dozen probes is
a wall of numbers; R315 asks for the cap as a chart, per probe and per run, with
the disc and the restarts marked, beside the numbers. This module is the reading
both share, so the chart (``drive_speed_chart``) and the text beside it cannot
disagree: :func:`group_runs` cuts the history into runs, :func:`changes` finds
each place the cap moved and what lay between, and :func:`takeaway` and
:func:`table_lines` say it.

**A run is the script run that took the probe** (``Probe.run``, its report's
``started_at``). Probes saved before that was recorded carry none; those are
grouped by the gap between them, a new run where more than :data:`RUN_GAP_S`
passes or the boot changes, and the table says which runs were grouped that way.

Pure; no Qt; never raises.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from platterpus.drive_speed_compare import SAME_CAP_TOLERANCE_X, Probe, utc

#: Probes without a recorded run start a new one after this long a gap: a Full
#: acceptance run probes the cap many times within hours.
RUN_GAP_S: Final[int] = 6 * 3600

#: The most runs, and probes, a chart shows: the newest. Past these a dot is too
#: narrow to read; the table and the history keep every one.
MAX_RUNS: Final[int] = 8
MAX_PROBES: Final[int] = 80


@dataclass(frozen=True)
class Run:
    """One run's probes, in order. ``recorded``: the probes named their run."""

    number: int
    probes: tuple[Probe, ...]
    recorded: bool


@dataclass(frozen=True)
class Change:
    """One place the cap moved, from one read cap to the next."""

    before: Probe
    after: Probe
    from_x: float
    to_x: float
    between_runs: bool
    #: True or False when both boot IDs were read; ``None`` when not determined.
    restarted: bool | None
    disc_changed: bool


def when(stamp: str) -> str:
    """``2026-11-24T10:02:11+00:00`` → ``2026-11-24 10:02 UTC``; unreadable as given."""
    moment = utc(stamp)
    if moment.year <= 1970:
        return stamp.strip() or "an unrecorded time"
    return moment.strftime("%Y-%m-%d %H:%M UTC")


def group_runs(probes: Sequence[Probe]) -> list[Run]:
    """The history cut into runs, oldest first, each numbered from 1."""
    groups: list[list[Probe]] = []
    for probe in probes:
        last = groups[-1][-1] if groups else None
        if last is None:
            groups.append([probe])
            continue
        if probe.run or last.run:
            same = probe.run == last.run
        else:
            gap = (utc(probe.at) - utc(last.at)).total_seconds()
            booted = bool(
                probe.boot_id and last.boot_id and probe.boot_id != last.boot_id
            )
            same = 0 <= gap <= RUN_GAP_S and not booted
        if same:
            groups[-1].append(probe)
        else:
            groups.append([probe])
    return [
        Run(n, tuple(g), all(p.run for p in g)) for n, g in enumerate(groups, start=1)
    ]


def newest(runs: Sequence[Run]) -> list[Run]:
    """The newest runs a chart can show: at most :data:`MAX_RUNS`, and whole
    runs until :data:`MAX_PROBES`; always at least the newest one."""
    shown: list[Run] = []
    count = 0
    for run in reversed(runs):
        if shown and (len(shown) >= MAX_RUNS or count + len(run.probes) > MAX_PROBES):
            break
        shown.insert(0, run)
        count += len(run.probes)
    return shown


def changes(runs: Sequence[Run]) -> list[Change]:
    """Each place the cap moved between two probes that read it, in order."""
    found: list[Change] = []
    previous: tuple[Probe, float, int] | None = None
    for run in runs:
        for probe in run.probes:
            cap = probe.cap.cap_x()
            if cap is None:
                continue
            if previous is not None and abs(previous[1] - cap) >= SAME_CAP_TOLERANCE_X:
                before = previous[0]
                found.append(
                    Change(
                        before,
                        probe,
                        previous[1],
                        cap,
                        previous[2] != run.number,
                        None
                        if not (before.boot_id and probe.boot_id)
                        else before.boot_id != probe.boot_id,
                        bool(
                            before.disc_id
                            and probe.disc_id
                            and before.disc_id != probe.disc_id
                        ),
                    )
                )
            previous = (probe, cap, run.number)
    return found


def disc_letters(runs: Sequence[Run]) -> dict[str, str]:
    """Each disc the runs read, by ID, lettered A, B, … in the order first seen."""
    letters: dict[str, str] = {}
    for run in runs:
        for probe in run.probes:
            if probe.disc_id and probe.disc_id not in letters:
                index = len(letters)
                letters[probe.disc_id] = (
                    chr(ord("A") + index) if index < 26 else f"D{index + 1}"
                )
    return letters


def _between(change: Change) -> str:
    """What lay between a change's two probes, in words."""
    if not change.between_runs:
        return "within a run"
    seen = []
    if change.restarted:
        seen.append("across a restart")
    elif change.restarted is None:
        seen.append("whether the machine restarted was not determined")
    if change.disc_changed:
        seen.append("with another disc")
    return "between runs, " + (
        " and ".join(seen) if seen else "with nothing seen in between"
    )


def _count(number: int, word: str) -> str:
    """``1 probe``, ``3 probes``."""
    return f"{number} {word}" if number == 1 else f"{number} {word}s"


def takeaway(runs: Sequence[Run], found: Sequence[Change]) -> str:
    """The chart's title: what the probes show, in one sentence."""
    probes = [p for r in runs for p in r.probes]
    caps = sorted({c for c in (p.cap.cap_x() for p in probes) if c is not None})
    if not probes:
        return "No probe of the drive's read-speed cap has been recorded yet"
    if not caps:
        return f"None of the {len(probes)} probes read the drive's read-speed cap"
    span = f"{_count(len(probes), 'probe')} over {_count(len(runs), 'run')}"
    if not found:
        return f"The drive's read-speed cap was {caps[0]:.1f}x in every probe that read it: {span}"
    values = ", ".join(f"{c:.1f}x" for c in caps[:-1]) + f" or {caps[-1]:.1f}x"
    restarts = sum(1 for c in found if c.restarted)
    across = f", {restarts} of them across a restart" if restarts else ""
    return (
        f"The drive's read-speed cap was {values} ({span}); it changed "
        f"{_count(len(found), 'time')}{across}"
    )


def table_lines(runs: Sequence[Run], letters: dict[str, str]) -> list[str]:
    """The numbers the chart draws, a probe a line, then each change and each disc."""
    lines: list[str] = []
    for run in runs:
        how = (
            ""
            if run.recorded
            else " (grouped by time: saved before runs were recorded)"
        )
        lines.append(f"Run {run.number}, from {when(run.probes[0].at)}{how}")
        for probe in run.probes:
            cap = probe.cap.cap_x()
            lines.append(
                f"  {when(probe.at)}  {probe.label or 'unnamed'}  "
                f"{f'{cap:.1f}x' if cap is not None else 'cap not read'}  "
                f"disc {letters.get(probe.disc_id, 'not identified')}  "
                f"boot {(probe.boot_id or 'not read')[:8]}  "
                f"{probe.link.port or 'SATA link not read'}"
            )
    for change in changes(runs):
        lines.append(
            f"Changed {change.from_x:.1f}x to {change.to_x:.1f}x at "
            f"{when(change.after.at)} ({change.after.label}): {_between(change)}"
        )
    lines.extend(f"Disc {letter}: {disc}" for disc, letter in letters.items())
    return lines
