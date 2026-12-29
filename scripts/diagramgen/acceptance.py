"""``docs/test-plan.md``'s chooser (the owner, 2026-12-21: *"add options, diagrams,
flow charts, whatever to make our readme and such easy to use. make it accurate"*):
which pre-built test to run, each named by its title and its *when* line in
``uiscript/prebuilt.py``, the list the Run tests window shows.

**Read, never typed:** a test renamed or removed makes ``scripts/emit_diagrams.py``
raise rather than draw a stale picture. The Full acceptance run's discs are
``disc_flow.py``'s.
"""

from __future__ import annotations

from typing import Final

from diagramgen.contributor import WIDTH
from diagramgen.shapes import NOTE_SIZE, SOURCE, Line, box, heading
from platterpus.svg_picture import Picture
from platterpus.uiscript import prebuilt

#: The tests the chooser offers when the run is not for a release, in the order it
#: lists them, each by its name in ``prebuilt.PREBUILT``.
OTHERWISE: Final[tuple[str, ...]] = (
    "fullonedisc",
    "newrelease",
    "quick",
    "standard",
    "drivesetup",
    "anydrive",
    "shortchecks",
    "quickcheck",
)


def _test(name: str) -> prebuilt.PrebuiltTest:
    """The pre-built test ``name``; a test renamed or removed raises."""
    test = prebuilt.PREBUILT_BY_NAME.get(name)
    if test is None:
        raise ValueError(f"the test chooser names {name!r}, which prebuilt.py lacks")
    return test


def test_chooser(alt: str) -> Picture:
    """``docs/diagrams/test-chooser.svg``: which pre-built test to run."""
    pic = Picture(WIDTH, 0, "Which test should I run?", alt, SOURCE)
    heading(
        pic,
        "Which test should I run?",
        "Tools → Run tests…: each test by its title and its when line in prebuilt.py",
    )
    full = _test(prebuilt.FULL_TEST)
    question = box(
        pic,
        20,
        70,
        WIDTH - 40,
        title="Is the run for a release or a handshake close?",
        fill="band",
    )
    left_w = 250.0
    right_x = 20 + left_w + 40
    right_w = WIDTH - 20 - right_x
    top = question + 40
    pic.arrow(20 + left_w / 2, question, 20 + left_w / 2, top)
    pic.text(20 + left_w / 2 + 8, question + 24, "yes", role="muted", size=NOTE_SIZE)
    box(
        pic,
        20,
        top,
        left_w,
        title=f"⭐ {full.title} (recommended)",
        lines=(
            Line(full.when, "muted"),
            Line(prebuilt.EVIDENCE_YES),
        ),
        stroke="accent",
    )
    pic.arrow(right_x + right_w / 2, question, right_x + right_w / 2, top)
    pic.text(
        right_x + right_w / 2 + 8,
        question + 24,
        "no: pick the one whose when fits",
        role="muted",
        size=NOTE_SIZE,
    )
    # Alternatives, not a sequence: stacked with no arrow between them.
    cursor = top
    for name in OTHERWISE:
        test = _test(name)
        cursor = (
            box(
                pic,
                right_x,
                cursor,
                right_w,
                title=test.title,
                lines=(Line(test.when, "muted"),),
            )
            + 10
        )
    bottom = box(
        pic,
        right_x,
        cursor,
        right_w,
        title="Any other test in the list",
        lines=(
            Line(
                "Its line in Help → User Guide → Running the full acceptance test "
                "says when; most are for when we ask you to.",
                "muted",
            ),
            Line(prebuilt.EVIDENCE_NO),
        ),
        dash=True,
    )
    pic.height = int(bottom + 20)
    return pic
