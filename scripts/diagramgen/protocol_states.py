"""``docs/cyanrip-handshake.md`` §2's second picture (the owner, 2026-12-21: *"add
options, diagrams, flow charts, whatever to make our readme and such easy to use.
make it accurate"*): the states a lap and a round can be in, and the only moves
between them.

**Read, never typed.** The states, their meanings and every transition with its
trigger are the tables of ``docs/handshake-protocol.md`` §4a, the file both projects
share byte for byte, read here and never edited; a table that changes its shape
makes the draw raise. Our gate's verdict words are ``scripts/handshake.py``'s
``VERDICT_VOCABULARY``. A module of its own beside ``contracts.py`` so neither runs
far past ~300 lines.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import handshake

from diagramgen.contributor import READY_FIELD, WIDTH
from diagramgen.shapes import (
    NOTE_SIZE,
    SOURCE,
    Line,
    box,
    box_height,
    heading,
    numbered_mark,
    text_block,
)
from platterpus.svg_picture import Picture

REPO: Final[Path] = Path(__file__).resolve().parents[2]
PROTOCOL: Final[Path] = REPO / "docs" / "handshake-protocol.md"


def _table(section: str, heading_text: str) -> list[list[str]]:
    """The rows of the Markdown table under ``### heading_text`` in ``section``."""
    lines = section.splitlines()
    try:
        at = lines.index(f"### {heading_text}")
    except ValueError as missing:
        raise ValueError(f"§4a has no '### {heading_text}'") from missing
    rows: list[list[str]] = []
    for line in lines[at + 1 :]:
        if line.startswith("### ") or line.startswith("## "):
            break
        if not line.startswith("|"):
            if rows:
                break
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if set("".join(cells)) <= set("-: "):
            continue
        rows.append(cells)
    if len(rows) < 2:
        raise ValueError(f"§4a's '{heading_text}' table has no rows")
    return rows[1:]


def _plain(cell: str) -> str:
    """A table cell as words: no backticks, emphasis or section references."""
    words = re.sub(r"[`*_]", "", cell)
    words = re.sub(r"[ \t]{0,4}\(§\w{1,8}\)", "", words)
    return words.strip()


def protocol_states() -> tuple[
    list[str], list[tuple[str, str, bool]], list[tuple[str, str, str]]
]:
    """§4a read: the lap states, the round states and the round's transitions."""
    text = PROTOCOL.read_text(encoding="utf-8")
    start = text.find("## 4a. ")
    end = text.find("\n## ", start + 1)
    if start < 0 or end < 0:
        raise ValueError("handshake-protocol.md has no §4a")
    section = text[start:end]
    lap = re.search(r"A lap is ((?:`[A-Z]+`(?: → )?)+)\.", section)
    if lap is None:
        raise ValueError("§4a no longer says 'A lap is `…` → `…`.'")
    laps = re.findall(r"`([A-Z]+)`", lap.group(1))
    states = [
        (_plain(name), _plain(meaning), "yes" in terminal.lower())
        for name, meaning, terminal in _table(section, "Round states")
    ]
    moves = [
        (_plain(src), _plain(dst), _plain(trigger))
        for src, dst, trigger in _table(section, "Legal transitions")
    ]
    return laps, states, moves


def handshake_states(alt: str) -> Picture:
    """``docs/diagrams/handshake-states.svg``: §4a's lap and round states."""
    pic = Picture(WIDTH, 0, "A lap's states and a round's", alt, SOURCE)
    heading(
        pic,
        "A lap's states and a round's",
        "handshake-protocol.md §4a: its states and moves, read from its tables",
    )
    laps, states, moves = protocol_states()
    # The lap: one row, left to right.
    gap = 22.0
    lap_w = (WIDTH - 40 - gap * (len(laps) - 1)) / len(laps)
    lap_top = 76.0
    for i, name in enumerate(laps):
        x = 20 + i * (lap_w + gap)
        box(pic, x, lap_top, lap_w, title=name, height=40, fill="band")
        if i:
            pic.arrow(x - gap, lap_top + 20, x, lap_top + 20)
    note_top = lap_top + 52
    note_bottom = text_block(
        pic,
        20,
        note_top,
        WIDTH - 40,
        "A lap is sent when it is on its side's default branch with "
        f"{READY_FIELD}: yes, which handshake.py --announce sets on the "
        "owner's word; only the side that receives it may mark it received.",
        role="muted",
        size=NOTE_SIZE,
    )
    # The round: each state a box, each legal move a numbered arrow, listed below.
    names = [name for name, _meaning, _terminal in states]
    known = set(names) | {"(none)", "any terminal"}
    for src, dst, _trigger in moves:
        if src not in known or dst not in known | {"(nothing)"}:
            raise ValueError(f"§4a's transition {src} → {dst} names an unknown state")
    terminal = {name for name, _m, final in states if final}
    meaning = {name: words for name, words, _t in states}
    live = [name for name in names if name not in terminal]
    top = note_bottom + 30
    pic.text(20, top, "A round", size=14, bold=True)
    width = 200.0
    rows: dict[str, tuple[float, float, float]] = {}
    live_y = top + 16
    step = (WIDTH - 40 - width) / max(len(live) - 1, 1)
    for i, name in enumerate(live):
        x = 20 + i * step
        bottom = box(
            pic, x, live_y, width, title=name, lines=(Line(meaning[name], "muted"),)
        )
        rows[name] = (x, live_y, bottom)
    drawn = [m for m in moves if m[0] in rows and m[1] in names]

    # The final states in the order of where their moves come from, left to right,
    # so an arrow down seldom has to cross another.
    def _source_x(final: str) -> float:
        xs = [rows[s][0] for s, d, _t in drawn if d == final and s in rows]
        return sum(xs) / len(xs) if xs else WIDTH

    ends = sorted((n for n in names if n in terminal), key=_source_x)
    live_bottom = max(b for _x, _y, b in rows.values())
    end_y = live_bottom + 120
    end_w = (WIDTH - 40 - 20 * (len(ends) - 1)) / max(len(ends), 1)
    tall = max(
        box_height(end_w, f"{n} (final)", (Line(meaning[n], "muted"),)) for n in ends
    )
    for i, name in enumerate(ends):
        x = 20 + i * (end_w + 20)
        bottom = box(
            pic,
            x,
            end_y,
            end_w,
            title=f"{name} (final)",
            lines=(Line(meaning[name], "muted"),),
            height=tall,
        )
        rows[name] = (x, end_y, bottom)
    numbers = {move: i + 1 for i, move in enumerate(drawn)}
    across = [m for m in drawn if rows[m[0]][1] == rows[m[1]][1]]
    down = [m for m in drawn if m not in across]
    for k, move in enumerate(across):
        src, dst, _trigger = move
        sx, sy, _sb = rows[src]
        dx = rows[dst][0]
        y = sy + 18 + 24 * k
        if sx < dx:
            pic.arrow(sx + width, y, dx, y)
        else:
            pic.arrow(sx, y, dx + width, y)
        numbered_mark(pic, (min(sx, dx) + width + max(sx, dx)) / 2, y, numbers[move])
    # Each final state's arrows land side by side across its top.
    landing: dict[tuple[str, str, str], float] = {}
    for name in ends:
        incoming = sorted(
            (m for m in down if m[1] == name), key=lambda m: rows[m[0]][0]
        )
        centre = rows[name][0] + end_w / 2
        for j, move in enumerate(incoming):
            landing[move] = centre + (j - (len(incoming) - 1) / 2) * 34
    for src in live:
        sx, _sy, sb = rows[src]
        mine = sorted(
            (m for m in down if m[0] == src), key=lambda m: landing[m], reverse=True
        )
        for j, move in enumerate(mine):
            land = landing[move]
            dy = rows[move[1]][1]
            if sx + 12 <= land <= sx + width - 12:
                pic.arrow(land, sb, land, dy)
                mark_y = (sb + dy) / 2
            else:
                # The farthest target leaves from the right and turns first.
                start_x = sx + width - 16 - 30 * j if land > sx else sx + 16 + 30 * j
                lane = sb + 22 + 22 * j
                pic.line(start_x, sb, start_x, lane, role="accent", width=2)
                pic.line(start_x, lane, land, lane, role="accent", width=2)
                pic.arrow(land, lane, land, dy)
                mark_y = (lane + dy) / 2
            numbered_mark(pic, land, mark_y, numbers[move])
    cursor = end_y + tall + 20
    for (src, dst, trigger), n in numbers.items():
        cursor = text_block(
            pic,
            20,
            cursor,
            WIDTH - 40,
            f"{n}. {src} → {dst}: {trigger}",
            size=NOTE_SIZE,
        )
    for src, dst, trigger in moves:
        if src not in rows:
            words = (
                f"A round starts {dst}: {trigger}."
                if dst in rows
                else f"{src[:1].upper()}{src[1:]} state: {trigger}."
            )
            cursor = text_block(pic, 20, cursor, WIDTH - 40, words, size=NOTE_SIZE)
    vocabulary = ", ".join(sorted(handshake.VERDICT_VOCABULARY))
    cursor = text_block(
        pic,
        20,
        cursor + 6,
        WIDTH - 40,
        "New evidence opens a new round. Our gate, "
        f"scripts/handshake.py, reads the verdicts {vocabulary} and prints a "
        "round CLOSED only on GO from both sides, WITHDRAWN when a side withdraws "
        "it, else OPEN.",
        role="muted",
        size=NOTE_SIZE,
    )
    pic.height = int(cursor + 16)
    return pic
