"""``docs/test-plan.md`` E3a's picture (the owner, 2026-12-21: *"add options,
diagrams, flow charts, whatever to make our readme and such easy to use. make it
accurate"*): the Full acceptance run's discs since TASKS R388: the disc it starts
with, the any-order disc loop, the parts each disc fills, the loop's end, and the
one return.

**Everything a box names is read from the code or the script it describes:** a
need's name and request from ``disc_roles.NEEDS``; each verb from
``uiscript/verbs.py``'s table; the sections before the loop, the loop's count and
its wait, and which sections each need runs, from ``rig_scripts/fullacceptance.txt``
and its block ``discloop.txt``; the console's button from
``ui/dialogs/script_console.py``. A need, a verb or a section renamed or removed
makes ``scripts/emit_diagrams.py`` raise rather than draw a stale picture. X7 and
the disc-swap steps' insides are not drawn (TASKS R396 to R398 change them). Beside
``acceptance.py``, which draws the test chooser, so neither runs past ~300 lines.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

from diagramgen.contributor import WIDTH
from diagramgen.shapes import NOTE_SIZE, SOURCE, Line, Step, box, column, heading
from platterpus.svg_picture import Picture
from platterpus.uiscript import disc_roles
from platterpus.uiscript.verbs import VERBS

REPO: Final[Path] = Path(__file__).resolve().parents[2]
SCRIPTS: Final[Path] = REPO / "src" / "platterpus" / "rig_scripts"

#: ``log --- Z8. Disc census B: …`` → ``Z8``.
_SECTION: Final[re.Pattern[str]] = re.compile(r"^log --- (?P<id>[A-Z][0-9]{0,3})\. ")
#: ``run-block discloop ×6 as disc`` → the block and the count.
_LOOP: Final[re.Pattern[str]] = re.compile(
    r"^run-block (?P<block>[a-z]{1,40}) ×(?P<n>[0-9]{1,3})", re.MULTILINE
)
#: The disc loop's probe: a ``cyanrip`` line with ``-I``.
_PROBE: Final[re.Pattern[str]] = re.compile(r"^cyanrip [^\n]{0,200}-I\b", re.MULTILINE)
#: ``QPushButton("This disc is &damaged", self)`` → its label.
_BUTTON: Final[re.Pattern[str]] = re.compile(
    r'QPushButton\("([^"\n]{0,80}damaged[^"\n]{0,80})"'
)


def _verb(name: str) -> str:
    """``name``, after checking the script language has that verb."""
    if name not in VERBS:
        raise ValueError(f"a test-plan picture names the verb {name!r}, which is gone")
    return name


def _sections(path: Path) -> list[str]:
    """Every section's letter in a rig script, in order."""
    found = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _SECTION.match(line)
        if match:
            found.append(match.group("id"))
    return found


def _parts_by_need(path: Path) -> dict[str, list[str]]:
    """Each need's sections in the disc loop, by its section's ``if-disc fills`` line."""
    parts: dict[str, list[str]] = {}
    section = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _SECTION.match(line)
        if match:
            section = match.group("id")
            continue
        words = line.split()
        if words[:2] == [_verb("if-disc"), "fills"] and len(words) > 2 and section:
            listed = parts.setdefault(words[2], [])
            if section not in listed:
                listed.append(section)
    return parts


def _loop_line(text: str) -> tuple[str, int]:
    """The ``run-block <block> ×<N>`` line that runs the disc loop: block and count."""
    match = _LOOP.search(text)
    if match is None:
        raise ValueError("fullacceptance.txt has no run-block line for the disc loop")
    return match.group("block"), int(match.group("n"))


def _wait_hours(block: Path) -> int:
    """The disc loop's wait for a disc, from its ``next-disc <minutes>``, in hours."""
    verb = _verb("next-disc")
    for line in block.read_text("utf-8").splitlines():
        words = line.split()
        if len(words) > 1 and words[0] == verb and words[1].isdigit():
            return int(words[1]) // 60
    raise ValueError(f"{block.name} has no next-disc line")


def _damaged_button() -> str:
    """The console's button for a damaged disc, as ``script_console.py`` labels it."""
    source = REPO / "src" / "platterpus" / "ui" / "dialogs" / "script_console.py"
    found = _BUTTON.search(source.read_text("utf-8"))
    if found is None:
        raise ValueError("script_console.py has no button for a damaged disc")
    return found.group(1).replace("&", "")


def full_run_discs(alt: str) -> Picture:
    """``docs/diagrams/full-run-discs.svg``: the Full acceptance run's discs."""
    pic = Picture(WIDTH, 0, "The Full acceptance run's discs", alt, SOURCE)
    heading(
        pic,
        "The Full acceptance run's discs",
        "Since TASKS R388: any discs, in any order, each read once; nothing is "
        "asked for by title",
    )
    full_text = (SCRIPTS / "fullacceptance.txt").read_text(encoding="utf-8")
    block_name, most = _loop_line(full_text)
    block = SCRIPTS / "blocks" / f"{block_name}.txt"
    ids = _sections(SCRIPTS / "fullacceptance.txt")
    for needed in ("E", "Z7", "Z21", "Z17", "F", "Q"):
        if needed not in ids:
            raise ValueError(f"fullacceptance.txt has no section {needed}")
    opening = ids[: ids.index("Z7")]
    loop_ids = _sections(block)
    probe = loop_ids[0]
    parts = _parts_by_need(block)
    needs = {need.key: need for need in disc_roles.NEEDS}
    start = needs[disc_roles.NEED_START]
    optional = [n for n in disc_roles.NEEDS if not n.required]
    for need in optional:
        if need.key not in parts:
            raise ValueError(f"the disc loop runs no section for the need {need.key!r}")
    _verb("start-disc")
    _verb("classify-disc")
    _verb("disc-needs")
    hours = _wait_hours(block)
    if not _PROBE.search(block.read_text("utf-8")):
        raise ValueError(f"{block.name}'s probe is no longer a cyanrip -I line")
    part_lines = tuple(
        Line(f"{need.name}: {', '.join(parts[need.key])}", "muted") for need in optional
    )
    width = WIDTH - 40 - 70
    steps = (
        Step(
            f"{start.name[:1].upper()}{start.name[1:]}",
            f"{start.request} Section E stops the run without it: the one need it "
            "cannot do without (start-disc).",
            "accent",
        ),
        Step(
            f"{', '.join(opening)}: about two minutes",
            "Identity, settings, the disc identified and the drive's cap read.",
        ),
        Step(
            f"Z7, {_verb('next-disc')}: the tray opens",
            f"The console lists what is still wanted, the {len(optional)} needs "
            "below. Put in any disc, one at a time, in any order; click "
            f"“{_damaged_button()}” first for a damaged one.",
        ),
        Step(
            f"{probe}: one cyanrip -I probe, then classify-disc",
            "One disc fills every need it meets, and no need is filled twice.",
        ),
    )
    spans = column(pic, 20, 70, width, steps, gap=24.0)
    parts_top = spans[-1][1] + 24
    pic.arrow(20 + width / 2, spans[-1][1], 20 + width / 2, parts_top)
    parts_bottom = box(
        pic,
        20,
        parts_top,
        width,
        title="Every part this disc fills runs, then the next ask",
        lines=(
            *part_lines,
            Line(
                "Some damaged-disc sections run only on this rig's own disc, "
                "recognised by its MusicBrainz disc ID (if-disc is).",
                "muted",
            ),
        ),
    )
    # The loop: from the parts back up to the ask, on the right.
    lane = 20 + width + 35
    ask_mid = (spans[2][0] + spans[2][1]) / 2
    parts_mid = (parts_top + parts_bottom) / 2
    pic.line(20 + width, parts_mid, lane, parts_mid, role="accent", width=2)
    pic.line(lane, parts_mid, lane, ask_mid, role="accent", width=2)
    pic.arrow(lane, ask_mid, 20 + width, ask_mid)
    pic.text(
        lane - 4, parts_mid - 8, "next", role="muted", size=NOTE_SIZE, anchor="end"
    )
    end_steps = (
        Step(
            "The loop ends",
            f"The tray closed empty, a disc already read put back, no disc in "
            f"{hours} hours, or {most} discs read. Every need still wanted is "
            "declined, not failed.",
            "warn",
        ),
        Step(
            f"Z21, {_verb('disc-needs')}",
            "Which disc filled which need, and which were declined and why.",
        ),
        Step(
            f"Z17: {start.name}, back",
            "The run's one return, nothing if it is in already; then a few more "
            "minutes with you (test-plan E3).",
        ),
        Step(
            f"{ids[ids.index('F')]} to {ids[-1]}: that disc, alone",
            "The long part; the run ends by itself.",
            "ok",
        ),
    )
    end_top = parts_bottom + 40
    pic.arrow(20 + width / 2, parts_bottom, 20 + width / 2, end_top)
    pic.text(
        20 + width / 2 + 8,
        parts_bottom + 25,
        "when you have no more discs",
        role="muted",
        size=NOTE_SIZE,
    )
    end = column(pic, 20, end_top, width, end_steps, gap=20.0)
    pic.height = int(end[-1][1] + 20)
    return pic
