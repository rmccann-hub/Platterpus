"""The guide's numbered map of the main window, drawn (TASKS R314).

What the map shows, and why it is a map and not a screenshot, is
``window_parts``: the parts, their order and the app's own words in each, which
the drawing here and ``tests/test_diagrams.py`` both read. This module only
draws them: the window as it opens with no disc in, each part numbered at the
left, and a key below that says what each part is for.
"""

from __future__ import annotations

from typing import Final

from diagramgen.shapes import SOURCE, numbered_mark, text_block
from diagramgen.window_parts import PARTS, say
from platterpus.svg_picture import Picture, text_width

WIDTH: Final[int] = 700

_LEFT: Final[float] = 52.0
#: The key's column: every part's description starts here, past the widest name.
_KEY_TEXT: Final[float] = (
    42 + max(text_width(p.name, 12.5, bold=True) for p in PARTS) + 14
)
_RIGHT: Final[float] = WIDTH - 20.0
_SIZE: Final[float] = 12.0


def _button(pic: Picture, right: float, y: float, words: str) -> float:
    """A push button ending at ``right``; returns its left edge."""
    width = text_width(words, _SIZE) + 20
    pic.rect(right - width, y, width, 24, fill="panel", stroke="border", radius=4)
    pic.text(right - width / 2, y + 16.5, words, size=_SIZE, anchor="middle")
    return right - width


def _field_row(pic: Picture, y: float, label: str, *, box_left: float) -> None:
    """A form row: its label, and an empty field to the right edge."""
    pic.text(_LEFT + 10, y + 15, label, size=_SIZE)
    pic.rect(
        box_left,
        y,
        _RIGHT - 10 - box_left,
        22,
        fill="surface",
        stroke="border",
        radius=3,
    )


def _draw_parts(pic: Picture, top: float) -> list[tuple[float, float]]:
    """Draw each part from ``top`` down; return each one's (top, bottom)."""
    spans: list[tuple[float, float]] = []
    y = top
    # 1. Menus.
    x = _LEFT + 10
    for title in PARTS[0].labels:
        pic.text(x, y + 16, title, size=_SIZE)
        x += text_width(title, _SIZE) + 16
    spans.append((y, y + 24))
    y += 32
    # 2. The drive row.
    pic.text(_LEFT + 10, y + 16.5, say(1, "Drive:"), size=_SIZE)
    left = _RIGHT - 10
    for words in reversed(PARTS[1].labels[:3]):
        left = _button(pic, left, y, words) - 8
    pic.rect(
        _LEFT + 56, y, left - _LEFT - 60, 24, fill="surface", stroke="border", radius=4
    )
    pic.text(left - 12, y + 16.5, "▾", role="muted", size=_SIZE, anchor="end")
    spans.append((y, y + 24))
    y += 36
    # 3. The disc panel, its cover on the right.
    start = y
    for row, label in enumerate((say(2, "Drive:"), *PARTS[2].labels[:3])):
        pic.text(_LEFT + 10, y + 15 + row * 21, label, size=_SIZE)
        pic.text(_LEFT + 150, y + 15 + row * 21, "—", role="muted", size=_SIZE)
    pic.text(_LEFT + 10, y + 15 + 4 * 21, f"▸ {PARTS[2].labels[3]}", size=_SIZE)
    pic.rect(
        _RIGHT - 106, y, 96, 84, fill="surface", stroke="border", radius=4, dash=True
    )
    pic.text(
        _RIGHT - 58,
        y + 46,
        say(2, "No cover"),
        role="muted",
        size=_SIZE,
        anchor="middle",
    )
    _button(pic, _RIGHT - 116, y + 52, say(2, "Set cover art from file…"))
    y += 104
    spans.append((start, y - 6))
    y += 6
    # 4. The album's fields.
    start = y
    for label in PARTS[3].labels:
        _field_row(pic, y, label, box_left=_LEFT + 96)
        y += 28
    spans.append((start, y - 6))
    y += 4
    # 5. The track list: its header and three empty rows.
    start = y
    pic.rect(
        _LEFT + 10,
        y,
        _RIGHT - _LEFT - 20,
        92,
        fill="surface",
        stroke="border",
        radius=3,
    )
    offsets = (8, 52, 160, 380, 470, 540)
    for title, offset in zip(PARTS[4].labels, offsets, strict=True):
        pic.text(_LEFT + 10 + offset, y + 16, title, size=_SIZE, bold=True)
    for row in range(1, 4):
        pic.line(
            _LEFT + 10, y + 2 + row * 22, _RIGHT - 10, y + 2 + row * 22, role="grid"
        )
    y += 92
    spans.append((start, y))
    y += 10
    # 6. Start rip and Cancel, on the right.
    _button(
        pic,
        _button(pic, _RIGHT - 10, y, say(5, "Cancel")) - 8,
        y,
        say(5, "Start rip"),
    )
    spans.append((y, y + 24))
    y += 34
    # 7. Progress, the status line, and where the verdict appears.
    start = y
    pic.rect(
        _LEFT + 10,
        y,
        _RIGHT - _LEFT - 20,
        20,
        fill="surface",
        stroke="border",
        radius=3,
    )
    pic.text(
        (_LEFT + _RIGHT) / 2, y + 14.5, PARTS[6].labels[0], size=_SIZE, anchor="middle"
    )
    pic.text(_LEFT + 10, y + 38, PARTS[6].labels[1], size=_SIZE)
    # Not the app's words: where the verdict will be, said as a description.
    pic.rect(
        _LEFT + 10,
        y + 48,
        _RIGHT - _LEFT - 20,
        26,
        fill="band",
        stroke="accent",
        radius=3,
        dash=True,
    )
    pic.text(
        _LEFT + 20,
        y + 65,
        "The verdict appears here when a rip ends, and stays.",
        role="muted",
        size=_SIZE,
    )
    y += 74
    spans.append((start, y))
    y += 10
    # 8. The two tabs and the page under them.
    start = y
    pic.rect(_LEFT + 10, y, 64, 24, fill="surface", stroke="border", radius=3)
    pic.text(
        _LEFT + 42, y + 16.5, PARTS[7].labels[0], size=_SIZE, bold=True, anchor="middle"
    )
    pic.text(
        _LEFT + 110,
        y + 16.5,
        PARTS[7].labels[1],
        role="muted",
        size=_SIZE,
        anchor="middle",
    )
    pic.rect(
        _LEFT + 10,
        y + 24,
        _RIGHT - _LEFT - 20,
        44,
        fill="surface",
        stroke="border",
        radius=3,
    )
    pic.text(
        _LEFT + 20,
        y + 50,
        "The CTDB check and the album loudness, once a rip ends.",
        role="muted",
        size=_SIZE,
    )
    y += 68
    spans.append((start, y))
    y += 10
    # 9. The finished rip's buttons.
    left = _RIGHT - 10
    for words in reversed(PARTS[8].labels):
        left = _button(pic, left, y, words) - 6
    spans.append((y, y + 24))
    return spans


def main_window(alt: str) -> Picture:
    """``guide/diagrams/main-window.svg``: the window's parts, numbered, then named."""
    pic = Picture(WIDTH, 0, "The main window, part by part", alt, SOURCE)
    pic.text(20, 30, "The main window, part by part", size=16, bold=True)
    pic.text(
        20,
        50,
        "A map, not a photograph: the window as it opens, with no disc in.",
        role="muted",
        size=12,
    )
    frame_top = 66.0
    title_bar = 26.0
    spans = _draw_parts(pic, frame_top + title_bar + 6)
    frame_bottom = spans[-1][1] + 12
    # The frame is an outline only, so drawing it after the parts hides nothing.
    pic.rect(
        _LEFT,
        frame_top,
        _RIGHT - _LEFT,
        frame_bottom - frame_top,
        fill="none",
        stroke="border",
        radius=8,
    )
    pic.line(_LEFT, frame_top + title_bar, _RIGHT, frame_top + title_bar, role="border")
    pic.text(
        (_LEFT + _RIGHT) / 2,
        frame_top + 17.5,
        "Platterpus",
        role="muted",
        size=_SIZE,
        anchor="middle",
    )
    for number, (top, bottom) in enumerate(spans, start=1):
        middle = (top + bottom) / 2
        pic.line(_LEFT - 8, top + 2, _LEFT - 8, bottom - 2, role="accent", width=2)
        pic.line(36, middle, _LEFT - 8, middle, role="accent", width=1.5)
        numbered_mark(pic, 24, middle, number)
    # The key: each number, its name in bold, what it is for.
    y = frame_bottom + 22
    for number, part in enumerate(PARTS, start=1):
        numbered_mark(pic, 24, y + 8, number)
        pic.text(42, y + 12.5, part.name, size=12.5, bold=True)
        y = text_block(pic, _KEY_TEXT, y, _RIGHT - _KEY_TEXT, part.says, size=12.5)
        y += 8
    pic.height = int(y + 12)
    return pic
