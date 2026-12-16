# SPDX-License-Identifier: GPL-3.0-only
"""The drive's read-speed cap as a chart: every probe, run by run (TASKS R315).

**Why.** R315 (gap G43): Help → Report this drive and each test bundle chart the
drive-speed history beside the numbers they already give, with the disc and the
restarts marked, and status never by colour alone. The numbers are the history
itself (``drive-speed-history.jsonl``, which every test bundle already carries)
and :func:`chart_text`; this draws them, from the same reading
(``drive_speed_runs``), so the picture and the words cannot disagree.

**How it reads.** One dot per probe, in the order taken, each run in a band of
its own, so a run of a dozen probes and a run of two both read; the cap on the
one axis, from zero. Nothing is told by colour alone: a change of cap is a
diamond with its two values written beside it, a probe that read no cap an
``×``, a restart a dashed line named ``↻ restart``, and the disc a letter under
its probes. The title says what the chart shows; the SVG's description carries
every number in it, for a screen reader.

Deterministic and pure (no clock, no Qt), so the same history draws the same
bytes; :func:`saved_probes` is the one small local read. Never raises.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from platterpus.drive_speed_compare import HISTORY_FILE_NAME, Probe, load_history
from platterpus.drive_speed_runs import (
    Run,
    changes,
    disc_letters,
    group_runs,
    newest,
    table_lines,
    takeaway,
    when,
)
from platterpus.svg_picture import Picture, wrap

log = logging.getLogger(__name__)

#: The chart's name beside the history in a test bundle.
CHART_FILE_NAME: Final[str] = "drive-speed-history.svg"
WIDTH: Final[int] = 720
_LEFT: Final[float] = 64.0
_RIGHT: Final[float] = WIDTH - 24.0
_PLOT_H: Final[float] = 190.0
_SOURCE: Final[str] = f"platterpus.drive_speed_chart from {HISTORY_FILE_NAME}"


def saved_probes(log_dir: Path) -> tuple[list[Probe], str]:
    """The history in ``log_dir``, and ``""``, or ``[]`` and why none was read."""
    path = log_dir / HISTORY_FILE_NAME
    try:
        if not path.is_file():
            return [], f"no {HISTORY_FILE_NAME} in {log_dir.name or log_dir}"
    except OSError as exc:
        return [], f"{HISTORY_FILE_NAME} could not be looked for ({exc})"
    return load_history(path), ""


def chart_text(probes: Sequence[Probe], note: str = "") -> str:
    """The chart's title and every number it draws, as plain text."""
    runs = group_runs(probes)
    shown = newest(runs)
    head = takeaway(shown, changes(shown))
    lines = [head + (f" ({note})" if note else "")]
    if len(shown) < len(runs):
        lines.append(f"The newest {len(shown)} of {len(runs)} runs are shown.")
    return "\n".join(lines + table_lines(shown, disc_letters(shown)))


def _ceiling(top: float) -> tuple[float, float]:
    """A round top for the axis above ``top``, and the step between its ticks."""
    step = 10.0 if top > 20 else (5.0 if top > 8 else 2.0)
    return max(step, math.ceil(top * 1.1 / step) * step), step


def _draw_axis(pic: Picture, top: float, ceiling: float, step: float) -> None:
    bottom = top + _PLOT_H
    value = 0.0
    while value <= ceiling + 1e-9:
        y = bottom - value / ceiling * _PLOT_H
        pic.line(_LEFT, y, _RIGHT, y, role="border" if value == 0 else "grid")
        pic.text(_LEFT - 8, y + 4, f"{value:g}x", role="muted", size=11, anchor="end")
        value += step


def _draw_runs(pic: Picture, runs: Sequence[Run], top: float, ceiling: float) -> None:
    """Each run's band, label, disc letters, dots, line, changes and restarts."""
    bottom = top + _PLOT_H
    count = sum(len(r.probes) for r in runs)
    slot = (_RIGHT - _LEFT) / max(count, 1)
    radius = 4.0 if slot >= 10 else 3.0
    letters = disc_letters(runs)
    # Keyed by the probe object itself (its id), which `changes` hands back
    # unchanged: two probes with equal fields are still two probes.
    found = {id(c.after): c for c in changes(runs)}
    x = _LEFT
    previous: Probe | None = None
    last_restart = -1e9
    for index, run in enumerate(runs):
        width = slot * len(run.probes)
        if index % 2 == 0:
            pic.rect(x, top, width, _PLOT_H, fill="band", radius=0)
        label = f"Run {run.number}" if width >= 48 else str(run.number)
        pic.text(x + width / 2, bottom + 34, label, size=11, anchor="middle")
        if width >= 48:
            date = when(run.probes[0].at)[5:10]
            pic.text(
                x + width / 2,
                bottom + 48,
                date,
                role="muted",
                size=10.5,
                anchor="middle",
            )
        points: list[tuple[float, float]] = []
        for slot_index, probe in enumerate(run.probes):
            px = x + slot * (slot_index + 0.5)
            pic.text(
                px,
                bottom + 17,
                letters.get(probe.disc_id, "–"),
                role="muted",
                size=10.5,
                anchor="middle",
            )
            if (
                previous is not None
                and previous.boot_id
                and probe.boot_id
                and previous.boot_id != probe.boot_id
            ):
                rx = px - slot / 2
                pic.line(rx, top - 2, rx, bottom, role="muted", width=1.5, dash=True)
                if rx - last_restart > 64:
                    pic.text(
                        rx,
                        top - 8,
                        "↻ restart",
                        role="muted",
                        size=10.5,
                        anchor="middle",
                    )
                    last_restart = rx
            previous = probe
            cap = probe.cap.cap_x()
            if cap is None:
                pic.text(px, bottom - 5, "×", role="muted", size=12, anchor="middle")
                continue
            points.append((px, bottom - min(cap, ceiling) / ceiling * _PLOT_H))
        if len(points) > 1:
            pic.polyline(points, role="accent")
        for px, py in points:
            pic.circle(px, py, radius, fill="accent", stroke="surface")
        for slot_index, probe in enumerate(run.probes):
            change = found.get(id(probe))
            if change is None:
                continue
            px = x + slot * (slot_index + 0.5)
            py = bottom - min(change.to_x, ceiling) / ceiling * _PLOT_H
            pic.polygon(
                [(px, py - 7), (px + 7, py), (px, py + 7), (px - 7, py)], fill="ink"
            )
            # Beside the diamond, away from a restart's line just before it;
            # to its left near the right edge, so it is never cut off.
            words = f"{change.from_x:g}x → {change.to_x:g}x"
            if px < _RIGHT - 90:
                pic.text(px + 10, py - 10, words, size=11, bold=True)
            else:
                pic.text(px - 10, py - 10, words, size=11, bold=True, anchor="end")
        x += width
    pic.text(_LEFT - 8, bottom + 17, "disc", role="muted", size=10.5, anchor="end")


def _draw_key(pic: Picture, y: float, letters: dict[str, str]) -> float:
    """The key: each mark and what it means, then which disc each letter is."""
    pic.circle(_LEFT + 4, y - 4, 4, fill="accent", stroke="surface")
    pic.text(_LEFT + 14, y, "a probe's cap", role="muted", size=11)
    pic.polygon(
        [
            (_LEFT + 114, y - 10),
            (_LEFT + 120, y - 4),
            (_LEFT + 114, y + 2),
            (_LEFT + 108, y - 4),
        ],
        fill="ink",
    )
    pic.text(_LEFT + 126, y, "the cap changed", role="muted", size=11)
    pic.text(_LEFT + 236, y, "× not read", role="muted", size=11)
    pic.line(
        _LEFT + 318, y - 12, _LEFT + 318, y + 2, role="muted", width=1.5, dash=True
    )
    pic.text(_LEFT + 326, y, "↻ a restart (a new boot ID)", role="muted", size=11)
    discs = "; ".join(
        f"{letter} = {disc[:28]}" for disc, letter in list(letters.items())[:4]
    )
    more = len(letters) - 4
    words = (
        "Discs by letter, – where the disc was not identified"
        + (f": {discs}" if discs else "")
        + (f"; and {more} more" if more > 0 else "")
    )
    cursor = y + 6
    for row in wrap(words, 11, _RIGHT - _LEFT):
        cursor += 15
        pic.text(_LEFT, cursor, row, role="muted", size=11)
    return cursor


def chart_svg(probes: Sequence[Probe], note: str = "") -> str:
    """The chart of ``probes``, as SVG text with both themes. Never raises."""
    try:
        return _chart(probes, note)
    except Exception:  # noqa: BLE001 — a chart must never break what carries it
        log.exception("could not draw the drive-speed chart")
        return Picture(
            WIDTH,
            60,
            "The drive-speed chart could not be drawn",
            chart_text([], note),
            _SOURCE,
        ).svg()


def _chart(probes: Sequence[Probe], note: str) -> str:
    runs = group_runs(probes)
    shown = newest(runs)
    title = takeaway(shown, changes(shown))
    pic = Picture(WIDTH, 0, title, chart_text(probes, note), _SOURCE)
    y = 8.0
    for row in wrap(title, 15, WIDTH - 40, bold=True):
        y += 19
        pic.text(20, y, row, size=15, bold=True)
    all_probes = [p for r in shown for p in r.probes]
    if not all_probes:
        detail = note or "the Full acceptance run reads it at its start and its end"
        sub = f"Nothing to draw: {detail}. Each probe is saved to {HISTORY_FILE_NAME}."
    else:
        sub = (
            "Each dot is one probe of the read-speed cap the drive declares (MODE "
            f"SENSE page 2Ah), in the order taken: the newest {len(shown)} of "
            f"{len(runs)} runs, to {when(all_probes[-1].at)}."
        )
    for row in wrap(sub, 12, WIDTH - 40):
        y += 16
        pic.text(20, y, row, role="muted", size=12)
    if not all_probes:
        pic.height = int(y + 20)
        return pic.svg()
    caps = [c for c in (p.cap.cap_x() for p in all_probes) if c is not None]
    ceiling, step = _ceiling(max(caps, default=10.0))
    top = y + 40
    _draw_axis(pic, top, ceiling, step)
    _draw_runs(pic, shown, top, ceiling)
    pic.height = int(_draw_key(pic, top + _PLOT_H + 74, disc_letters(shown)) + 16)
    return pic.svg()
