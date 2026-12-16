"""Two diagrams for contributors (TASKS R316): the seam's route, and a handshake round.

* :func:`seam_route` is ``docs/architecture.md`` §1's picture: how the GUI on the
  host reaches the ripper in its container (Critical rule 3), with the argv
  chokepoint on the way (rule 5) and the one scoped exception (cancel's
  force-stop, ``drive_control.py``).
* :func:`handshake_round` is ``docs/cyanrip-handshake.md`` §2's: who sends each
  lap, the owner's word that releases it (§7.5c), and what closes the round
  (§7.5).

The words that name something in the code (the container, the host export, the
chokepoint, the release field) are read from that code. Each builder takes its
text alternative from the document that shows it (``catalogue``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from diagramgen.shapes import NOTE_SIZE, SOURCE, Line, box, box_height, text_block
from platterpus import paths
from platterpus.adapters.cyanrip_backend import assert_metadata_lookup_disabled
from platterpus.deps.host_setup import DEFAULT_CONTAINER
from platterpus.svg_picture import Picture

#: The diagrams' width, in pixels: GitHub's README column is about 830.
WIDTH: Final[int] = 720

#: ``~/.local/bin/cyanrip``, from the path the app calls (``paths``).
HOST_EXPORT: Final[str] = "~/" + str(
    paths.CYANRIP_BINARY_DEFAULT.relative_to(Path.home())
)
CHOKEPOINT: Final[str] = assert_metadata_lookup_disabled.__name__
#: The field a lap is born held by, and the command that releases it.
READY_FIELD: Final[str] = "HANDSHAKE-READY-TO-READ"


def _region(pic: Picture, x: float, y: float, w: float, h: float, label: str) -> None:
    """A dashed outline round a group of boxes, its label at the top left."""
    pic.rect(x, y, w, h, fill="band", stroke="border", radius=10, dash=True)
    pic.text(x + 12, y + 20, label, role="muted", size=12, bold=True)


def seam_route(alt: str) -> Picture:
    """``docs/diagrams/seam-route.svg``: the host, the host export, the container."""
    pic = Picture(WIDTH, 0, "How Platterpus reaches cyanrip", alt, SOURCE)
    pic.text(20, 30, "How Platterpus reaches cyanrip", size=16, bold=True)
    pic.text(
        20,
        50,
        "Critical rules 3 and 5: the route, and the ripper's own lookup kept off",
        role="muted",
        size=12,
    )
    x, w = 300.0, 400.0
    mid = x + w / 2
    app_lines = (
        Line("Picks the MusicBrainz release and builds the rip's command."),
        Line(f"{CHOKEPOINT} refuses any rip command without -N.", "muted"),
    )
    export_lines = (
        Line(
            "The host export distrobox-export wrote: a small script that enters the "
            "container. The app never calls into the container itself.",
            "muted",
        ),
    )
    rip_lines = (
        Line("Rips with its own lookup off, given the app's tags (-a, -t).", "muted"),
    )
    app_y = 98.0
    export_y = app_y + box_height(w, "Platterpus (PySide6)", app_lines) + 50
    host_bottom = export_y + box_height(w, HOST_EXPORT, export_lines) + 14
    rip_y = host_bottom + 86
    rip_title = "cyanrip (the fork's build) and flac"
    container_bottom = rip_y + box_height(w, rip_title, rip_lines) + 14
    # The regions first, so the boxes and arrows sit on top of them.
    _region(pic, x - 14, 68, w + 28, host_bottom - 68, "On the host (your desktop)")
    _region(
        pic,
        x - 14,
        rip_y - 36,
        w + 28,
        container_bottom - (rip_y - 36),
        f"Distrobox container “{DEFAULT_CONTAINER}”",
    )
    app_bottom = box(pic, x, app_y, w, title="Platterpus (PySide6)", lines=app_lines)
    pic.arrow(mid, app_bottom, mid, export_y)
    pic.text(
        mid + 10,
        app_bottom + 29,
        "subprocess.Popen(argv)",
        role="muted",
        size=NOTE_SIZE,
    )
    export_bottom = box(pic, x, export_y, w, title=HOST_EXPORT, lines=export_lines)
    pic.arrow(mid, export_bottom, mid, rip_y)
    pic.text(
        mid + 10,
        export_bottom + 30,
        f"distrobox enter {DEFAULT_CONTAINER}",
        role="muted",
        size=NOTE_SIZE,
    )
    rip_bottom = box(pic, x, rip_y, w, title=rip_title, lines=rip_lines)
    # The services, to the app's left: the app asks them, the ripper never does.
    box(
        pic,
        20,
        app_y,
        230,
        title="MusicBrainz, Cover Art Archive, CTDB",
        lines=(Line("Asked by the app on the host, never by the ripper.", "muted"),),
    )
    pic.arrow(x, app_y + 30, 250, app_y + 30)
    pic.text(256, app_y + 22, "asks", role="muted", size=NOTE_SIZE)
    # The one scoped exception: from the app straight to the container's reader.
    lane_x = 272.0
    pic.line(x, app_y + 62, lane_x, app_y + 62, role="warn", width=1.5, dash=True)
    pic.line(lane_x, app_y + 62, lane_x, rip_y + 24, role="warn", width=1.5, dash=True)
    pic.arrow(lane_x, rip_y + 24, x, rip_y + 24, role="warn", width=1.5, dash=True)
    text_block(
        pic,
        20,
        export_y,
        236,
        "⚠ The one exception to the route (rule 3): cancelling a rip may stop the "
        "reader inside the container, and only when the host saw none "
        "(drive_control.py). Dashed.",
        size=NOTE_SIZE,
    )
    # What the ripper reads and writes, both on the host.
    out_y = container_bottom + 50
    half = (w - 16) / 2
    drive = (
        "The CD drive",
        (Line("/dev/sr0, the host's device, seen by the container", "muted"),),
    )
    folder = (
        "The rip folder",
        (Line("FLAC, the log, the cue sheet, on the host's disk", "muted"),),
    )
    tall = max(box_height(half, *drive), box_height(half, *folder))
    for column, (title, lines) in enumerate((drive, folder)):
        left = x + column * (half + 16)
        pic.arrow(left + half / 2, rip_bottom, left + half / 2, out_y)
        box(pic, left, out_y, half, title=title, lines=lines, height=tall)
    pic.text(x + half / 2 + 8, rip_bottom + 30, "reads", role="muted", size=NOTE_SIZE)
    pic.text(
        x + half + 16 + half / 2 + 8,
        rip_bottom + 30,
        "writes",
        role="muted",
        size=NOTE_SIZE,
    )
    pic.height = int(out_y + tall + 20)
    return pic


#: The three lanes of a round, left to right: who writes, who releases, who answers.
_LANES: Final[tuple[str, ...]] = ("Platterpus", "The owner", "The fork (cyanrip)")


def _lane_box(
    pic: Picture,
    lane: int,
    y: float,
    title: str,
    detail: str,
    *,
    stroke: str = "border",
) -> tuple[float, float, float]:
    """A box in ``lane`` at ``y``; returns its centre x, its top and its bottom."""
    width = (WIDTH - 40 - 2 * 20) / 3
    x = 20 + lane * (width + 20)
    bottom = box(
        pic, x, y, width, title=title, lines=(Line(detail, "muted"),), stroke=stroke
    )
    return x + width / 2, y, bottom


def handshake_round(alt: str) -> Picture:
    """``docs/diagrams/handshake-round.svg``: the laps of one round, and its close."""
    pic = Picture(WIDTH, 0, "A handshake round, lap by lap", alt, SOURCE)
    pic.text(20, 30, "A handshake round, lap by lap", size=16, bold=True)
    pic.text(
        20,
        50,
        "Who sends each lap, the word that releases it, and what closes the round",
        role="muted",
        size=12,
    )
    width = (WIDTH - 40 - 2 * 20) / 3
    held = f"{READY_FIELD}: no (held)"
    steps = (
        (0, "Writes lap 1, commits it, pushes it", held),
        (1, "The owner's word", "handshake.py --announce lap 1 sets it to yes"),
        (2, "Reads lap 1, answers with lap 2", held),
        (1, "The owner's word", "releases lap 2"),
        (
            0,
            "Verifies lap 2, answers with lap 3",
            "a verification opens with GO or HOLD on the pin",
        ),
    )
    # The lanes' guide lines run the length of the steps, so they are measured first.
    y = 104.0
    tops: list[float] = []
    for _lane, title, detail in steps:
        tops.append(y)
        y += box_height(width, title, (Line(detail),)) + 26
    for lane, name in enumerate(_LANES):
        centre = 20 + lane * (width + 20) + width / 2
        pic.line(centre, 96, centre, y - 26, role="grid", width=2)
        pic.text(centre, 84, name, size=13, bold=True, anchor="middle")
    previous: tuple[float, float] | None = None
    for (lane, title, detail), top in zip(steps, tops, strict=True):
        cx, _top, bottom = _lane_box(pic, lane, top, title, detail)
        if previous is not None:
            pic.arrow(previous[0], previous[1], cx, top - 2)
        previous = (cx, bottom)
    pic.text(
        WIDTH / 2,
        y + 6,
        "… and so on, a lap each way, each one released by the owner's word",
        role="muted",
        size=12,
        anchor="middle",
    )
    close_bottom = box(
        pic,
        20,
        y + 34,
        WIDTH - 40,
        title="✓ The round closes when BOTH verifications declare GO",
        lines=(
            Line(
                "Ours on their lap, and theirs on ours (§7.5). Only then may the "
                "container switch to the pin."
            ),
        ),
        stroke="ok",
    )
    hold_bottom = box(
        pic,
        20,
        close_bottom + 16,
        WIDTH - 40,
        title="⚠ A HOLD, or no verdict at all, keeps the round open",
        lines=(
            Line("No pin switch while it is open; a release does not wait on a round."),
            Line(
                "Whose turn it is: python3 scripts/lap_turn.py --peer <fork clone> --fetch",
                "muted",
            ),
        ),
        stroke="warn",
    )
    pic.height = int(hold_bottom + 20)
    return pic
