"""The pieces every diagram is made of: a box of wrapped text and a numbered mark.

A diagram here is boxes and arrows, so the one thing worth sharing is a box that
sizes itself to its words: :func:`box` wraps a title and its lines to the box's
width and returns where the box ends, so the next row can start below it and no
caller does text arithmetic of its own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from platterpus.svg_picture import Picture, wrap

#: What every diagram's file says generated it (``Picture.source``).
SOURCE: Final[str] = "scripts/emit_diagrams.py"

#: Text sizes, in pixels: a box's title, its lines, a small note.
TITLE_SIZE: Final[float] = 14.0
BODY_SIZE: Final[float] = 12.5
NOTE_SIZE: Final[float] = 11.5
#: Space between a box's edge and its text, and between two lines of text.
PAD: Final[float] = 10.0
LINE_GAP: Final[float] = 4.0


@dataclass(frozen=True)
class Line:
    """One line of a box's body, in a colour role (``muted`` for a detail)."""

    text: str
    role: str = "ink"


def box_height(width: float, title: str, lines: tuple[Line, ...]) -> float:
    """How tall :func:`box` will draw a box of ``width`` with these words."""
    inner = width - 2 * PAD
    rows = len(wrap(title, TITLE_SIZE, inner, bold=True)) if title else 0
    height = PAD + rows * (TITLE_SIZE + LINE_GAP)
    for line in lines:
        height += len(wrap(line.text, BODY_SIZE, inner)) * (BODY_SIZE + LINE_GAP)
    return height + PAD


def box(
    pic: Picture,
    x: float,
    y: float,
    width: float,
    *,
    title: str,
    lines: tuple[Line, ...] = (),
    height: float | None = None,
    fill: str = "panel",
    stroke: str = "border",
    dash: bool = False,
) -> float:
    """Draw a box at (x, y) holding ``title`` in bold and ``lines`` below it.

    The box is as tall as its words unless ``height`` asks for more (to line up a
    row of boxes). Returns the y of its bottom edge.
    """
    needed = box_height(width, title, lines)
    tall = max(needed, height or 0.0)
    pic.rect(x, y, width, tall, fill=fill, stroke=stroke, dash=dash)
    inner = width - 2 * PAD
    cursor = y + PAD
    for row in wrap(title, TITLE_SIZE, inner, bold=True) if title else []:
        cursor += TITLE_SIZE
        pic.text(x + PAD, cursor, row, size=TITLE_SIZE, bold=True)
        cursor += LINE_GAP
    for line in lines:
        for row in wrap(line.text, BODY_SIZE, inner):
            cursor += BODY_SIZE
            pic.text(x + PAD, cursor, row, role=line.role, size=BODY_SIZE)
            cursor += LINE_GAP
    return y + tall


def numbered_mark(pic: Picture, cx: float, cy: float, number: int) -> None:
    """A numbered circle: the ink number on the surface, ringed in the accent.

    Ink on the surface rather than white on the accent, because white on the
    light accent is 4.1:1, under the 4.5:1 a 12-pixel number needs.
    """
    pic.circle(cx, cy, 11.0, fill="surface", stroke="accent", stroke_width=2.0)
    pic.text(cx, cy + 4.5, str(number), size=12.5, bold=True, anchor="middle")


def text_block(
    pic: Picture,
    x: float,
    y: float,
    width: float,
    words: str,
    *,
    role: str = "ink",
    size: float = BODY_SIZE,
    bold: bool = False,
) -> float:
    """``words`` wrapped to ``width`` with the first baseline at ``y + size``.

    Returns the y below the last line.
    """
    cursor = y
    for row in wrap(words, size, width, bold=bold):
        cursor += size
        pic.text(x, cursor, row, role=role, size=size, bold=bold)
        cursor += LINE_GAP
    return cursor


def heading(pic: Picture, title: str, subtitle: str) -> None:
    """A diagram's title in bold and one muted line under it, at the top left."""
    pic.text(20, 30, title, size=16, bold=True)
    pic.text(20, 50, subtitle, role="muted", size=12)


@dataclass(frozen=True)
class Step:
    """One box of a :func:`column`: its title, a muted detail, and its outline role.

    The outline is never the only sign of anything: a step that refuses or warns
    says so in its words (the accessibility convention, status never by colour).
    """

    title: str
    detail: str = ""
    stroke: str = "border"


def column(
    pic: Picture,
    x: float,
    y: float,
    width: float,
    steps: tuple[Step, ...],
    *,
    gap: float = 24.0,
) -> list[tuple[float, float]]:
    """``steps`` as boxes from ``y`` down, an arrow from each to the next.

    Returns each box's top and bottom, so a caller can label an arrow or line a
    box up beside one.
    """
    spans: list[tuple[float, float]] = []
    middle = x + width / 2
    for step in steps:
        if spans:
            pic.arrow(middle, spans[-1][1], middle, y)
        lines = (Line(step.detail, "muted"),) if step.detail else ()
        bottom = box(
            pic, x, y, width, title=step.title, lines=lines, stroke=step.stroke
        )
        spans.append((y, bottom))
        y = bottom + gap
    return spans
