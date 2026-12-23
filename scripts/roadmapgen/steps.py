"""Which rows each step of the roadmap names, read from the roadmap's own prose.

The roadmap is ``TASKS.md``'s section *2026-12-09: the roadmap to finished*,
written by hand and agreed with the owner and the fork. Its steps are list items
that open with a bold lead (``- **Ours: one release, 0.7.138, …**``), and the
rows a step takes are the row numbers its item names, sub-items included
(``R314 to R316`` names all three). Reading the prose, rather than keeping a
second list of rows here, is the point: a row added to a step's sentence is in
the step on the next commit, which is what the owner asked for.

**Where each step is.** :data:`STEPS` says, for each step, the text that opens
the part of the section to look in (``after``), the bold lead of the item that
holds it (``lead``), and, where one item holds two steps, the text that ends this
one (``until``). The round 47 steps are read from the route of
2026-12-23, *after 0.9.0* included (it names its own rows since the owner's
triage of 2026-12-16). **When the roadmap is rewritten, these anchors
are rewritten with it**: an anchor that is no longer in the section is reported,
and the generator refuses to write rather than show a step as empty.

A ``residual`` step lists only rows no other step names, so a row that what stays
out mentions in passing belongs to the step that takes it. The plan's own sentence
is read up to *CTDB comes before Discogs (R209)*, an order of work round 46 did.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from roadmapgen.records import TaskRows, rows_named

#: The roadmap section's heading.
ROADMAP_HEADING: Final[str] = "## 2026-12-09: the roadmap to finished"

#: A list item's indentation and marker: ``   - `` or ``1. ``.
_ITEM: Final[re.Pattern[str]] = re.compile(r"^( *)(?:[-*]|\d{1,3}\.) ")

#: What may stand before a lead that opens its own item: indentation and a marker.
_ITEM_PREFIX: Final[re.Pattern[str]] = re.compile(r" *(?:(?:[-*]|\d{1,3}\.) )?")

#: A bold lead: the text between the first ``**`` pair.
_BOLD: Final[re.Pattern[str]] = re.compile(r"\*\*([^*\n]{1,200})\*\*")


@dataclass(frozen=True)
class StepSpec:
    """Where one step's rows are written in the roadmap's prose."""

    key: str
    after: str
    lead: str
    until: str | None = None
    residual: bool = False


@dataclass(frozen=True)
class Step:
    """One step as read: its key, its title (from the prose) and its rows."""

    key: str
    title: str
    rows: tuple[str, ...]


#: The steps, in the order the roadmap takes them.
STEPS: Final[tuple[StepSpec, ...]] = (
    StepSpec("round47-fork", after="**The route from here", lead="**The fork:**"),
    StepSpec("round47-ours", after="**The route from here", lead="**Ours:"),
    StepSpec("round47-owner", after="**The route from here", lead="**The owner:**"),
    # The route of 2026-12-16 names this step's rows itself since the owner's
    # triage of that day added R358 to it; the plan of 2026-12-09 stays as
    # written, so it is no longer read for this step.
    StepSpec(
        "after-0.9.0",
        after="**The route from here",
        lead="**After: finished, which is 0.9.0.**",
    ),
    StepSpec(
        "kept-out",
        after="The owner, 2026-12-09:",
        lead="**Out of scope on the owner's word",
        until=", CTDB comes before Discogs",
        residual=True,
    ),
)


def roadmap_section(tasks: str, begin: str, end: str) -> str:
    """The roadmap section, with the generated block (``begin`` … ``end``) taken out.

    The block names every step's rows, so reading it as prose would feed the
    generator its own output. Empty when the heading is missing. Never raises.
    """
    start = tasks.find(ROADMAP_HEADING)
    if start == -1:
        return ""
    stop = tasks.find("\n---\n", start)
    text = tasks[start : stop if stop != -1 else len(tasks)]
    first = text.find(begin)
    last = text.find(end, first + 1) if first != -1 else -1
    if first != -1 and last != -1:
        text = text[:first] + text[last + len(end) :]
    return text


def _indent(line: str) -> int | None:
    """The indentation of a list item's marker, None for a line that is not one."""
    match = _ITEM.match(line)
    return None if match is None else len(match.group(1))


def _title(lines: list[str], index: int, own: str) -> str:
    """The step's title: its bold lead ``own``, after its parent item's when nested."""
    depth = _indent(lines[index])
    if not depth:
        return own
    for line in reversed(lines[:index]):
        level = _indent(line)
        if level is not None and level < depth:
            parent = _BOLD.search(line)
            return f"{parent.group(1).strip(' :.')}: {own}" if parent else own
    return own


def _item_text(lines: list[str], index: int) -> str:
    """The item on line ``index`` with its continuation lines and sub-items.

    A line belongs to the item while it is indented deeper than the item's own
    marker; a blank line or a line at the item's depth or shallower ends it.
    """
    own = _indent(lines[index]) or 0
    body = [lines[index]]
    for line in lines[index + 1 :]:
        if not line.strip() or len(line) - len(line.lstrip(" ")) <= own:
            break
        body.append(line)
    return "\n".join(body)


def read_steps(roadmap: str, rows: TaskRows) -> tuple[list[Step], list[str]]:
    """Each step of :data:`STEPS` with its rows, and what could not be found.

    A problem is an anchor that is not in ``roadmap`` (or is there twice): the
    step is then left out, never shown empty. Never raises.
    """
    # Split on "\n" only, so a line's index agrees with the count of newlines
    # before an offset (``splitlines`` also splits on other separators).
    lines = roadmap.split("\n")
    steps: list[Step] = []
    problems: list[str] = []
    for spec in STEPS:
        if roadmap.count(spec.after) != 1:
            problems.append(
                f"step {spec.key}: {spec.after!r} is in the roadmap "
                f"{roadmap.count(spec.after)} times, not once"
            )
            continue
        at = roadmap.find(spec.lead, roadmap.find(spec.after))
        lead = _BOLD.match(roadmap, at) if at != -1 else None
        if lead is None:
            problems.append(f"step {spec.key}: no {spec.lead!r} after {spec.after!r}")
            continue
        index = roadmap.count("\n", 0, at)
        line_start = roadmap.rfind("\n", 0, at) + 1
        text = _item_text(lines, index)[at - line_start :]
        if spec.until is not None and spec.until in text:
            text = text[: text.find(spec.until)]
        # A lead that opens its line is the item's own; one further along (the
        # plan's *Out of scope* sentence) is a step inside an item, with no parent.
        own = lead.group(1).strip(" :.")
        opens_item = _ITEM_PREFIX.fullmatch(roadmap[line_start:at]) is not None
        title = _title(lines, index, own) if opens_item else own
        steps.append(Step(spec.key, title, rows_named(text, rows)))
    residual = {spec.key for spec in STEPS if spec.residual}
    held = {row for step in steps if step.key not in residual for row in step.rows}
    return [
        Step(step.key, step.title, tuple(r for r in step.rows if r not in held))
        if step.key in residual
        else step
        for step in steps
    ], problems
