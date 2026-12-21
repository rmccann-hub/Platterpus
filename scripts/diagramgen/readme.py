"""The README's three pictures (TASKS R399; the owner, 2026-12-21: *"add options,
diagrams, flow charts, whatever to make our readme and such easy to use. make it
accurate"*).

* :func:`install_ways`: the three ways to install, what each is for, where it ends
  up and how it updates (the README's *Which way to install*);
* :func:`first_launch`: what Platterpus asks the first time it opens, in the order
  it asks, beside the eight steps of its setup window (*What the first launch sets
  up*);
* :func:`rip_path`: one rip, from the MusicBrainz lookup to the report, with the
  part that runs inside the ``ripping`` container marked (*What happens when you
  rip*).

**Every name a box shows is read from the code** (:mod:`diagramgen.code_words`), so a renamed window, step,
module or flag makes ``scripts/emit_diagrams.py`` fail rather than draw a stale
picture: the setup steps are :class:`~platterpus.deps.host_setup.HostSetup`'s own
titles, in its own order; a window's title or a button's label is a string the UI
source holds (read as text, because importing a window module would pull in Qt);
the order of the first-run questions is the order ``_make_first_run_offers`` calls
them; every module a box names is checked to exist; and every cyanrip flag a box
names is checked to be one the argv builder sends.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Final

from diagramgen import code_words
from diagramgen.contributor import HOST_EXPORT, WIDTH
from diagramgen.shapes import SOURCE, Line, box, box_height, heading, numbered_mark
from platterpus.appimage_integration import APPLICATIONS_DIR, CANONICAL_APPIMAGE_NAME
from platterpus.deps.host_setup import DEFAULT_CONTAINER
from platterpus.svg_picture import Picture


def _home(path: Path) -> str:
    """``path`` written from ``~``, as the README writes paths."""
    return "~/" + str(path.relative_to(Path.home()))


def install_ways(alt: str) -> Picture:
    """``docs/diagrams/install-ways.svg``: three ways in, side by side."""
    project = tomllib.loads(code_words.source("pyproject.toml"))["project"]["name"]
    setup_script = code_words.existing("dev-setup.sh")
    code_words.says(
        setup_script, 'ln -sf "$REPO_ROOT/.venv/bin/platterpus" "$LOCAL_BIN/platterpus"'
    )
    updates = code_words.label(code_words.MAIN_WINDOW, "Check for up&dates…")
    ways = (
        (
            "The AppImage (recommended)",
            "For most people: no terminal, nothing else to install.",
            "Download one file, allow it to run, double-click it.",
            f"Ends up in {_home(APPLICATIONS_DIR)} as {CANONICAL_APPIMAGE_NAME} "
            "once you accept its offer to add itself to your menu.",
            f"Updates: Help → {updates}",
        ),
        (
            "pipx",
            "For people at home in a terminal, with Python 3.12 or newer.",
            f"pipx install {project}",
            f"Ends up in pipx's own environment, with {project} on your PATH.",
            f"Updates: pipx upgrade {project}",
        ),
        (
            "From source",
            "For contributors, who change the code.",
            f"git clone, then bash {setup_script}",
            "Ends up in the checkout's .venv/, linked as ~/.local/bin/platterpus, "
            "with a menu entry.",
            "Updates: git pull, then pip install -e .",
        ),
    )
    pic = Picture(WIDTH, 0, "Three ways to install Platterpus", alt, SOURCE)
    heading(
        pic,
        "Three ways to install Platterpus",
        "Each sets up the ripping tools the first time it opens",
    )
    gap = 16.0
    width = (WIDTH - 40 - 2 * gap) / 3
    shaped = [
        (title, (Line(who, "muted"), Line(do), Line(lands), Line(update, "muted")))
        for title, who, do, lands, update in ways
    ]
    tall = max(box_height(width, title, lines) for title, lines in shaped)
    for index, (title, lines) in enumerate(shaped):
        x = 20 + index * (width + gap)
        stroke = "accent" if index == 0 else "border"
        box(pic, x, 70, width, title=title, lines=lines, height=tall, stroke=stroke)
    pic.height = int(70 + tall + 20)
    return pic


def first_launch(alt: str) -> Picture:
    """``docs/diagrams/first-launch.svg``: the first-run questions and setup's steps."""
    code_words.in_order(
        code_words.PROVISION,
        "_make_first_run_offers",
        (
            "_maybe_offer_appimage_integration",
            "_maybe_offer_host_setup",
            "_maybe_offer_drive_setup",
        ),
    )
    shortcut = code_words.constant(code_words.PROVISION, "SHORTCUT_ASK_TITLE")
    tools = code_words.constant(code_words.PROVISION, "FIRST_RUN_SETUP_TITLE")
    set_up = code_words.constant(code_words.NOTICE, "SET_UP_LABEL")
    code_words.says(code_words.SETUP_DIALOG, 'title: str = "Set up Platterpus"')
    drive = code_words.label(code_words.MAIN_WINDOW, "Set up &drive…").rstrip("…")
    code_words.says(code_words.DRIVE, '"Set up your drive",')
    asks = (
        (
            shortcut,
            "Only an AppImage not in your menu yet. Yes moves it to "
            f"{_home(APPLICATIONS_DIR)} and adds the menu entry.",
        ),
        (
            tools,
            f"Only when cyanrip cannot be reached. No leaves a {set_up} button "
            "and opens nothing else.",
        ),
        (
            "Set up Platterpus",
            "The setup window runs the eight steps at the right.",
        ),
        (
            drive,
            "Opens by itself when setup finishes. If setup was already done, a drive "
            "with no read offset is asked about once: Set up your drive.",
        ),
        ("Insert a CD and rip", "Getting started, sections 5 to 9."),
    )
    pic = Picture(WIDTH, 0, "What the first launch sets up", alt, SOURCE)
    heading(
        pic,
        "What the first launch sets up",
        "The questions in the order Platterpus asks them, and the setup window's steps",
    )
    left_x, left_w = 20.0, 330.0
    right_x, right_w = 370.0, 330.0
    y = 70.0
    middle = left_x + left_w / 2
    for index, (title, detail) in enumerate(asks):
        if index:
            pic.arrow(middle, y - 18, middle, y)
        bottom = box(
            pic,
            left_x + 30,
            y,
            left_w - 30,
            title=title,
            lines=(Line(detail, "muted"),),
            stroke="accent" if index == 1 else "border",
        )
        numbered_mark(pic, left_x + 11, y + 18, index + 1)
        y = bottom + 18
    left_bottom = y
    y = 70.0
    for index, title in enumerate(code_words.setup_step_titles()):
        bottom = box(pic, right_x, y, right_w, title=f"{index + 1}. {title}")
        y = bottom + 8
    pic.text(
        right_x,
        y + 14,
        "Each step is skipped when it is done already;",
        role="muted",
        size=11.5,
    )
    pic.text(
        right_x, y + 30, "setup stops at the first that fails.", role="muted", size=11.5
    )
    pic.height = int(max(left_bottom, y + 40) + 10)
    return pic


#: The flags of cyanrip's command that the rip picture names, each checked to be
#: one the argv builder writes.
_FLAGS: Final[tuple[str, ...]] = ("-N", "-a", "-t", "-s", "-Z")


def rip_path(alt: str) -> Picture:
    """``docs/diagrams/rip-path.svg``: one rip, the lookup to the report."""
    for flag in _FLAGS:
        code_words.says(code_words.BACKEND, f'"{flag}"')
    start_rip = code_words.label(code_words.MAIN_WINDOW, "&Start rip")
    host = (
        (
            "Look the disc up on MusicBrainz",
            f"Platterpus itself: {code_words.existing('src/platterpus/adapters/musicbrainz_client.py')}",
        ),
        (
            f"You check the tags and press {start_rip}",
            "What you see is what is written.",
        ),
        (
            "Build cyanrip's command",
            "-N, so cyanrip makes no lookup of its own; your tags by -a and -t; the "
            f"drive's offset by -s. {code_words.existing('src/platterpus/workers/rip_worker.py')}, "
            f"{code_words.existing(code_words.BACKEND)}",
        ),
        (HOST_EXPORT, "The Distrobox export: it enters the container."),
    )
    inside = (
        (
            "cyanrip reads the CD",
            "The FLAC master, the cue sheet and its own log; it checks each track "
            "against AccurateRip v1 and v2.",
        ),
        (
            "A track AccurateRip did not confirm is read again",
            "-Z: until three reads are identical, at the default setting.",
        ),
    )
    after = (
        (
            "Cover art, tags and the other formats",
            "Made from the FLAC, which is always kept: "
            f"{code_words.existing('src/platterpus/adapters/cover_art.py')}, "
            f"{code_words.existing('src/platterpus/adapters/metaflac.py')}, "
            f"{code_words.existing('src/platterpus/adapters/transcode.py')}",
        ),
        (
            "The CTDB check, the FLAC check and the copies' check",
            f"{code_words.existing('src/platterpus/workers/ctdb_worker.py')}, "
            f"{code_words.existing('src/platterpus/workers/flac_verify_worker.py')}, "
            f"{code_words.existing('src/platterpus/workers/derived_verify_worker.py')}",
        ),
        (
            "The report and the EAC-style log, beside the music",
            f"{code_words.existing('src/platterpus/rip_report.py')}, "
            f"{code_words.existing('src/platterpus/eac_log_export.py')}",
        ),
    )
    groups = (
        ("On your computer", host),
        (f"Inside the Distrobox container named {DEFAULT_CONTAINER}", inside),
        ("Back in Platterpus, after the rip", after),
    )
    pic = Picture(WIDTH, 0, "What happens when you rip", alt, SOURCE)
    heading(
        pic,
        "What happens when you rip",
        "Critical rules 3, 4 and 5: the route, FLAC first, MusicBrainz first",
    )
    box_x, box_w = 70.0, WIDTH - 110.0
    middle = box_x + box_w / 2
    y = 70.0
    number = 0
    previous_bottom = 0.0
    for label, steps in groups:
        heights = [
            box_height(box_w, title, (Line(detail, "muted"),))
            for title, detail in steps
        ]
        region_h = 34 + sum(heights) + 14 * (len(steps) - 1) + 12
        pic.rect(
            20,
            y,
            WIDTH - 40,
            region_h,
            fill="band",
            stroke="border",
            radius=10,
            dash=True,
        )
        pic.text(32, y + 20, label, role="muted", size=12, bold=True)
        top = y + 34
        for (title, detail), _height in zip(steps, heights, strict=True):
            number += 1
            if previous_bottom:
                pic.arrow(middle, previous_bottom, middle, top)
            bottom = box(
                pic, box_x, top, box_w, title=title, lines=(Line(detail, "muted"),)
            )
            numbered_mark(pic, 45, top + 18, number)
            previous_bottom = bottom
            top = bottom + 14
        y += region_h + 18
    pic.height = int(y + 2)
    return pic
