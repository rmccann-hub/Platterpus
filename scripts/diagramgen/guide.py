"""The getting-started guide's two drawn diagrams, for a first-time user (TASKS R314).

* :func:`setup_steps`: download, setup, drive setup and the first rip as one row,
  each step pointing at the guide's own section, and the drive check that comes
  back by itself after a change;
* :func:`how_it_reaches_cyanrip`: the route ``contributor.seam_route`` draws for a
  contributor, said for a user: the window, the ripping tool in its container,
  the drive and the music folder, and the lookups the window makes itself.

:data:`APP_LABELS` names every word of the app's own that these pictures show, so
``tests/test_diagrams.py`` can hold each to a label the app really has.
"""

from __future__ import annotations

from typing import Final

from diagramgen.shapes import (
    NOTE_SIZE,
    SOURCE,
    Line,
    box,
    box_height,
    numbered_mark,
    text_block,
)
from platterpus.deps.host_setup import DEFAULT_CONTAINER
from platterpus.svg_picture import Picture

#: The guide window is 760 pixels wide; the pictures leave it its margins.
WIDTH: Final[int] = 700

#: The app's own words in these pictures, as the app spells them.
APP_LABELS: Final[tuple[str, ...]] = (
    "Set up drive",
    "Save offset",
    "Start rip",
)

#: The four steps: a title, what happens, and the guide sections that say more.
_STEPS: Final[tuple[tuple[str, str, str], ...]] = (
    (
        "Download and open",
        "One file, the AppImage: nothing to install. Allow it to run, then "
        "double-click it.",
        "Section 1",
    ),
    (
        "Set up the ripping tools",
        "Answer Yes when it offers to install them: cyanrip goes into its own "
        "container. Up to 20 minutes, your password once.",
        "Section 2",
    ),
    (
        "Set up your drive",
        f"{APP_LABELS[0]} opens by itself. Press {APP_LABELS[1]}: once per drive.",
        "Section 3",
    ),
    (
        "Your first rip",
        f"Insert the disc, check the album, press {APP_LABELS[2]}, read the verdict.",
        "Sections 5 to 7",
    ),
)


def setup_steps(alt: str) -> Picture:
    """``guide/diagrams/setup-steps.svg``: the four steps, left to right."""
    pic = Picture(WIDTH, 0, "From download to your first rip", alt, SOURCE)
    pic.text(20, 30, "From download to your first rip", size=16, bold=True)
    pic.text(20, 50, "Nothing here needs a terminal.", role="muted", size=12)
    gap = 26.0
    width = (WIDTH - 40 - gap * (len(_STEPS) - 1)) / len(_STEPS)
    top = 84.0
    tall = max(box_height(width, t, (Line(d), Line(s))) for t, d, s in _STEPS)
    for index, (title, doing, sections) in enumerate(_STEPS):
        x = 20 + index * (width + gap)
        box(
            pic,
            x,
            top,
            width,
            title=title,
            lines=(Line(doing), Line(sections, "muted")),
            height=tall,
        )
        numbered_mark(pic, x + 2, top - 2, index + 1)
        if index:
            pic.arrow(x - gap + 3, top + tall / 2, x - 3, top + tall / 2)
    # After a change, drive setup comes back by itself: a return under the row.
    third = 20 + 2 * (width + gap) + width / 2
    fourth = 20 + 3 * (width + gap) + width / 2
    under = top + tall + 26
    pic.line(fourth, top + tall, fourth, under, role="accent", width=1.5, dash=True)
    pic.line(fourth, under, third, under, role="accent", width=1.5, dash=True)
    pic.arrow(third, under, third, top + tall + 3, role="accent", width=1.5, dash=True)
    bottom = text_block(
        pic,
        20 + 2 * (width + gap) - 6,
        under + 8,
        2 * width + gap + 6,
        "After an update, a reinstall or a firmware change, the drive is checked "
        "again by itself the next time an audio CD is in.",
        role="muted",
        size=NOTE_SIZE,
    )
    pic.height = int(bottom + 16)
    return pic


def how_it_reaches_cyanrip(alt: str) -> Picture:
    """``guide/diagrams/how-it-reaches-cyanrip.svg``: the route, for a user."""
    pic = Picture(WIDTH, 0, "How Platterpus reaches its ripping tool", alt, SOURCE)
    pic.text(20, 30, "How Platterpus reaches its ripping tool", size=16, bold=True)
    pic.text(
        20,
        50,
        "Platterpus sets all of this up for you in section 2.",
        role="muted",
        size=12,
    )
    width = 196.0
    gap = (WIDTH - 40 - 3 * width) / 2
    top = 80.0
    columns = (
        (
            "Platterpus",
            "The window you use. It looks the disc up and builds the rip.",
            "border",
        ),
        (
            "cyanrip, the ripping tool",
            f"Runs in a small container called “{DEFAULT_CONTAINER}”, so it never "
            "touches the rest of your system.",
            "accent",
        ),
        (
            "Your CD drive",
            "Where the disc is read. Its read offset is set once, in section 3.",
            "border",
        ),
    )
    tall = max(box_height(width, t, (Line(d),)) for t, d, _s in columns)
    for index, (title, doing, stroke) in enumerate(columns):
        x = 20 + index * (width + gap)
        box(
            pic,
            x,
            top,
            width,
            title=title,
            lines=(Line(doing, "muted"),),
            height=tall,
            stroke=stroke,
        )
        if index:
            pic.arrow(x - gap + 4, top + tall / 2, x - 4, top + tall / 2)
    # Below: what the window asks for itself, and where the music goes.
    lower = top + tall + 48
    left = box(
        pic,
        20,
        lower,
        width,
        title="MusicBrainz, cover art and CTDB",
        lines=(Line("Looked up by Platterpus itself, over the Internet.", "muted"),),
    )
    pic.arrow(20 + width / 2, lower, 20 + width / 2, top + tall + 3)
    right_x = 20 + width + gap
    right = box(
        pic,
        right_x,
        lower,
        WIDTH - 20 - right_x,
        title="Your music folder",
        lines=(
            Line(
                "One folder per album: the FLAC files, the logs and the report.",
                "muted",
            ),
        ),
    )
    pic.arrow(right_x + width / 2, top + tall, right_x + width / 2, lower - 3)
    pic.height = int(max(left, right) + 20)
    return pic
