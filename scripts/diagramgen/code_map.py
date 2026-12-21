"""Two diagrams of how the code is put together (the owner, 2026-12-21: *"add options,
diagrams, flow charts, whatever to make our readme and such easy to use. make it
accurate"*).

* :func:`code_layers` is ``docs/architecture.md`` §2's picture: the packages, which
  way they may depend on each other, and the one place that checks dependencies.
* :func:`worker_threads` is §3.2's: how a job that blocks runs off the GUI thread,
  how it is cancelled, and the order a close stops every worker in.

Every name the pictures give something in the code is read from that code, and
every folder they name is checked to exist, so a rename makes
``scripts/emit_diagrams.py`` fail rather than draw a stale picture. Each builder
takes its text alternative from the document that shows it (``catalogue``).

A new file, not more of ``contributor.py``: that module holds the seam's two
pictures in 261 lines, and these two would take it past the ~300-line heuristic
for one job (``CLAUDE.md`` → *Code conventions*).
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import platterpus
from diagramgen.contributor import HOST_EXPORT, WIDTH
from diagramgen.shapes import (
    NOTE_SIZE,
    SOURCE,
    Line,
    Step,
    box,
    box_height,
    column,
    heading,
)
from platterpus import hard_exit
from platterpus.adapters import transcode
from platterpus.adapters.musicbrainz_client import MusicBrainzClient
from platterpus.adapters.rip_backend import RipBackend
from platterpus.composition import build_backend
from platterpus.deps.manager import DependencyManager
from platterpus.svg_picture import Picture
from platterpus.workers import (
    WORKER_SHUTDOWN_BUDGET_MS,
    ShutdownDeadline,
    start_worker_thread,
    stop_thread,
)

#: The package's folder, where every sub-package the layers picture names must be.
PACKAGE: Final[Path] = Path(platterpus.__file__).resolve().parent


def _package(name: str) -> str:
    """``name/``, after checking the package has that folder: a stale name fails."""
    if not (PACKAGE / name / "__init__.py").is_file():
        raise ValueError(f"the layers picture names {name}/, which the package lacks")
    return f"{name}/"


def code_layers(alt: str) -> Picture:
    """``docs/diagrams/code-layers.svg``: the layers, and the way dependencies point."""
    pic = Picture(WIDTH, 0, "The layers of Platterpus's code", alt, SOURCE)
    heading(
        pic,
        "The layers of Platterpus's code",
        "A slow job's path down, and what sits beside it; §2's table lists every import",
    )
    main_x, main_w = 20.0, 400.0
    side_x, side_w = 480.0, 220.0
    # Each row: the layer down the middle, and what sits beside it (or nothing).
    rows: tuple[tuple[Step, Step | None, str], ...] = (
        (
            Step(
                f"{_package('ui')} the windows, the dialogs, MainWindow's mixins",
                "Only the GUI thread touches a widget, and nothing here blocks.",
            ),
            Step(
                "app.py, composition.py",
                f"Build every adapter once ({build_backend.__name__}, …) and hand it "
                "in, so a test can hand in a fake.",
            ),
            "builds",
        ),
        (
            Step(
                f"{_package('workers')} one QObject per slow job, on its own QThread",
                "Its results come back to the GUI thread as queued signals.",
            ),
            Step(
                f"{_package('deps')} {DependencyManager.__name__}",
                "The one place that checks a tool is there and new enough.",
            ),
            "checks",
        ),
        (
            Step(
                f"{_package('adapters')} the only code that runs an external tool",
                f"{RipBackend.__name__} (cyanrip's adapter fills it), "
                f"{MusicBrainzClient.__name__}, "
                f"{transcode.__name__.rsplit('.', 1)[-1]}.py for every derived "
                "format, and the rest",
            ),
            Step(
                f"{_package('parsers')} text to dataclasses",
                "Named-group patterns over a tool's output; they never raise.",
            ),
            "reads",
        ),
        (
            Step(
                "External programs and services",
                f"{HOST_EXPORT}, ffmpeg, flac, metaflac; MusicBrainz, the Cover Art "
                "Archive, CTDB, AccurateRip",
            ),
            None,
            "",
        ),
    )
    y = 78.0
    previous_bottom: float | None = None
    for layer, beside, verb in rows:
        tall = box_height(main_w, layer.title, (Line(layer.detail, "muted"),))
        if beside is not None:
            tall = max(
                tall, box_height(side_w, beside.title, (Line(beside.detail, "muted"),))
            )
        if previous_bottom is not None:
            pic.arrow(main_x + main_w / 2, previous_bottom, main_x + main_w / 2, y)
        bottom = box(
            pic,
            main_x,
            y,
            main_w,
            title=layer.title,
            lines=(Line(layer.detail, "muted"),),
            height=tall,
        )
        if beside is not None:
            box(
                pic,
                side_x,
                y,
                side_w,
                title=beside.title,
                lines=(Line(beside.detail, "muted"),),
                height=tall,
            )
            middle = y + tall / 2
            if verb == "builds":  # the composition root hands the window its parts
                pic.arrow(side_x, middle, main_x + main_w, middle)
            else:
                pic.arrow(main_x + main_w, middle, side_x, middle)
            pic.text(
                main_x + main_w + 10, middle - 7, verb, role="muted", size=NOTE_SIZE
            )
        previous_bottom = bottom
        y = bottom + 30
    pic.height = int(y - 10)
    return pic


#: The worker picture's two lanes: the thread that owns the widgets, and a job's own.
_GUI_LANE: Final[str] = "The GUI thread"
_WORKER_LANE: Final[str] = "A worker's own QThread"


def worker_threads(alt: str) -> Picture:
    """``docs/diagrams/worker-threads.svg``: a blocking job, its cancel, and a close."""
    pic = Picture(WIDTH, 0, "A slow job, off the GUI thread", alt, SOURCE)
    heading(
        pic,
        "A slow job, off the GUI thread",
        "Critical rule 9: how a job that blocks runs, is cancelled, and is stopped",
    )
    lane_w = (WIDTH - 60) / 2
    lanes = (20.0, 40.0 + lane_w)
    for x, name in zip(lanes, (_GUI_LANE, _WORKER_LANE), strict=True):
        pic.text(x + lane_w / 2, 84, name, size=13, bold=True, anchor="middle")
    seconds = WORKER_SHUTDOWN_BUDGET_MS // 1000
    steps = (
        (
            0,
            Step(
                "1. Build the worker, move it to a QThread, start it",
                f"A QObject, never a QThread subclass ({start_worker_thread.__name__}).",
            ),
        ),
        (
            1,
            Step(
                "2. The job runs; its program starts in a new session",
                "subprocess.Popen(argv, start_new_session=True), never shell=True.",
            ),
        ),
        (
            0,
            Step(
                "3. Its signals arrive here, queued",
                "Connected to bound methods, never a lambda; only this thread "
                "touches a widget.",
            ),
        ),
        (
            1,
            Step(
                "⚠ To cancel, the GUI thread calls worker.cancel(): it kills the "
                "program's whole process group",
                "A cancel() that only sets a flag the blocked call never reads is a "
                "false promise.",
                "warn",
            ),
        ),
    )
    y = 100.0
    previous: tuple[float, float] | None = None
    for lane, step in steps:
        x = lanes[lane]
        bottom = box(
            pic,
            x,
            y,
            lane_w,
            title=step.title,
            lines=(Line(step.detail, "muted"),),
            stroke=step.stroke,
        )
        if previous is not None:
            # Down from the last box, then across to this one: arrows are straight.
            pic.line(
                previous[0], previous[1], previous[0], y + 18, role="accent", width=2
            )
            if lane == 1:
                pic.arrow(previous[0], y + 18, x, y + 18)
            else:
                pic.arrow(previous[0], y + 18, x + lane_w, y + 18)
        previous = (x + lane_w / 2, bottom)
        y = bottom + 22
    close_y = y + 20
    pic.text(
        20,
        close_y,
        f"On close (closeEvent), each worker thread in turn ({stop_thread.__name__}):",
        size=13,
        bold=True,
    )
    close = (
        Step("cancel()", "First, so a job blocked in a program or a socket can end."),
        Step("quit()", "Reaches only a thread sitting in its event loop."),
        Step(
            f"wait, out of ONE {ShutdownDeadline.__name__}",
            f"{seconds} s for every worker together, never one wait each.",
        ),
        Step(
            "⚠ Still running: abandoned, its reference kept",
            "Never dropped: losing the last reference to a live QThread aborts.",
            "warn",
        ),
        Step(
            "Then, once, after app.exec(): the exit work, then the exit",
            "exit_work.wait(), then "
            f"hard_exit.{hard_exit.exit_now_if_threads_abandoned.__name__}() leaves "
            "without teardown if any thread was abandoned.",
        ),
    )
    spans = column(pic, 20, close_y + 14, WIDTH - 40, close, gap=18.0)
    pic.height = int(spans[-1][1] + 20)
    return pic
