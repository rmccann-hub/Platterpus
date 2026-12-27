"""The two generated blocks, and the state a block carries from one run to the next.

* **The roadmap block**, inside ``TASKS.md``'s roadmap section: each step's rows
  with their live state, counts per step, and the R table's open count, then the
  same data as JSON for the page *Platterpus road to finished*.
* **The pending block**, inside ``docs/eac-parity.md`` beside Part H.7: every
  pending parity item, and the fork's file as last read.

**What a block carries forward, and why.** Two facts cannot be recomputed on
every run without breaking ``--check``: the date the numbers last changed (a
fresh date every day would make a current block stale at midnight), and the
fork's file (CI has no clone of it). So the roadmap block's JSON keeps its date
while its ``digest`` (a hash of everything else) is unchanged, and the pending
block's JSON keeps the last read of the fork, which a run without ``--peer``
re-checks against today's ``TASKS.md`` and never invents.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass

from roadmapgen.parity_tables import ForkRow
from roadmapgen.records import CLOSED, LABEL, RowState, TaskRows, row_state
from roadmapgen.scan import ForkRead, Scan
from roadmapgen.steps import Step

_REGEN = "do not hand-edit; regenerate with python3 scripts/emit_roadmap.py"
ROADMAP_BEGIN = f"<!-- BEGIN GENERATED: emit_roadmap.py roadmap; {_REGEN} -->"
ROADMAP_END = "<!-- END GENERATED: emit_roadmap.py roadmap -->"
PENDING_BEGIN = f"<!-- BEGIN GENERATED: emit_roadmap.py pending; {_REGEN} -->"
PENDING_END = "<!-- END GENERATED: emit_roadmap.py pending -->"


@dataclass(frozen=True)
class Tally:
    """How many rows are in each state."""

    rows: int
    done: int
    in_part: int
    open: int
    triaged: int
    missing: int

    def as_json(self) -> str:
        return json.dumps(
            {
                "rows": self.rows,
                "done": self.done,
                "in_part": self.in_part,
                "open": self.open,
                "triaged": self.triaged,
                "missing": self.missing,
            }
        )


def tally(states: Iterable[RowState]) -> Tally:
    """Count ``states``; archived counts as done."""
    seen = list(states)
    return Tally(
        rows=len(seen),
        done=sum(1 for s in seen if s in CLOSED),
        in_part=seen.count("in part"),
        open=seen.count("open"),
        triaged=seen.count("triaged"),
        missing=seen.count("missing"),
    )


def _step_rows(step: Step, rows: TaskRows) -> dict[str, RowState]:
    return {row: row_state(row, rows) for row in step.rows}


def roadmap_digest(rows: TaskRows, steps: list[Step]) -> str:
    """A hash of everything the roadmap block says except its date."""
    data = [
        tally(row_state(r, rows) for r in rows.live).as_json(),
        [[s.key, s.title, _step_rows(s, rows)] for s in steps],
    ]
    canon = json.dumps(data, sort_keys=True, ensure_ascii=True)
    return "sha256/16:" + hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]


def render_roadmap(rows: TaskRows, steps: list[Step], counted: str) -> str:
    """The roadmap block, markers included, its numbers dated ``counted``."""
    whole = tally(row_state(r, rows) for r in rows.live)
    left = whole.in_part + whole.open + whole.triaged
    out = [ROADMAP_BEGIN, ""]
    out.append(
        "**Where each row of the roadmap stands, generated** from the R table below "
        "by `scripts/emit_roadmap.py` (TASKS R367): the pre-commit hook regenerates "
        f"it, CI checks it, and its numbers last changed on {counted} (UTC). Change "
        "the R table or the prose above, never this block."
    )
    out.append("")
    out.append(
        f"**Not done in the R table: {left} of {whole.rows} rows**: {whole.open} open, "
        f"{whole.in_part} in part, and {whole.triaged} triaged but open (a row whose "
        f"status opens with a dated note in prose, not a checkbox); {whole.done} done."
    )
    out += [
        "",
        "| Step | Rows | Done | In part | Open | Triaged but open | Not found |",
    ]
    out.append("|---|---|---|---|---|---|---|")
    for step in steps:
        t = tally(_step_rows(step, rows).values())
        out.append(
            f"| {step.title} | {t.rows} | {t.done} | {t.in_part} | {t.open} "
            f"| {t.triaged} | {t.missing} |"
        )
    out.append("")
    for step in steps:
        named = ", ".join(
            f"{row} {LABEL[state]}" for row, state in _step_rows(step, rows).items()
        )
        out.append(f"- **{step.title}:** {named or 'no rows named'}.")
    out += [
        "",
        "The same data for the page *Platterpus road to finished*, republished "
        "whenever its `digest` changes, each time with a new *Last updated* line at its "
        "top (`python3 scripts/emit_roadmap.py --stamp`, TASKS R461):",
        "",
        "```json",
        "{",
        '  "schema": 1,',
        '  "generator": "scripts/emit_roadmap.py",',
        '  "source": "TASKS.md",',
        f'  "counted": {json.dumps(counted)},',
        f'  "digest": {json.dumps(roadmap_digest(rows, steps))},',
        f'  "r_table": {whole.as_json()},',
        '  "steps": [',
    ]
    for index, step in enumerate(steps):
        named_rows = json.dumps(_step_rows(step, rows))
        comma = "," if index < len(steps) - 1 else ""
        out.append(
            f'    {{"key": {json.dumps(step.key)}, "title": {json.dumps(step.title)},'
        )
        out.append(
            f'     "counts": {tally(_step_rows(step, rows).values()).as_json()},'
        )
        out.append(f'     "rows": {named_rows}}}{comma}')
    out += ["  ]", "}", "```", "", ROADMAP_END]
    return "\n".join(out)


def _fork_lines(fork: ForkRead | None) -> list[str]:
    if fork is None:
        return [
            "**The fork's file has not been read.** Run "
            "`python3 scripts/emit_roadmap.py --peer <a clone of the fork>` to read its "
            "`docs/eac-parity.md` at `origin/platterpus-fork`.",
            "",
            "```json",
            '{"schema": 1, "fork_read": null}',
            "```",
        ]
    cited = sorted({row for line in fork.rows for row in line.rows})
    lines = [
        f"**The fork's file:** read from the fork at `{fork.commit[:8]}` (`{fork.ref}`, "
        f"committed {fork.committed}) on {fork.read_on}: {len(fork.rows)} rows, "
        f"naming our {', '.join(cited) or 'no rows'}. A run without `--peer` keeps this "
        "read and re-checks it against `TASKS.md`; it never reads the fork by itself.",
        "",
        "```json",
        '{"schema": 1, "fork_read": {',
        f'  "ref": {json.dumps(fork.ref)}, "commit": {json.dumps(fork.commit)},',
        f'  "committed": {json.dumps(fork.committed)}, "read_on": {json.dumps(fork.read_on)},',
        '  "rows": [',
    ]
    for index, line in enumerate(fork.rows):
        comma = "," if index < len(fork.rows) - 1 else ""
        lines.append(
            "    "
            + json.dumps(
                {
                    "label": line.label,
                    "regard": line.regard,
                    "rows": list(line.rows),
                    "says_closed": line.says_closed,
                },
                ensure_ascii=False,
            )
            + comma
        )
    return [*lines, "  ]", "}}", "```"]


def render_pending(result: Scan, fork: ForkRead | None) -> str:
    """The pending block, markers included."""
    count = len(result.items)
    out = [PENDING_BEGIN, ""]
    out.append(
        f"**{count or 'None'} pending.** Found by `scripts/emit_roadmap.py` (TASKS R367) "
        f"in Part F3 ({result.f3_rows} regards), Part H.7 ({result.h7_rows} items), "
        # No count of TASKS.md's rows here: it changes with every row, and would
        # rewrite this file on every commit that touches one (the roadmap block
        # in TASKS.md carries the counts).
        "`TASKS.md`'s R table and its roadmap, and the fork's file as last read "
        f"({result.fork_rows} rows). "
        "An item stays here until a record settles it, and "
        "`tests/test_roadmap_emitted.py` fails while one is not triaged. Change the "
        "records, never this block."
    )
    out.append("")
    for number, item in enumerate(result.items, start=1):
        out.append(
            f"{number}. `{item.key}`: {item.found}. *Where:* {item.where}. "
            f"*Settled by:* {item.settle}."
        )
    if result.items:
        out.append("")
    out += _fork_lines(fork)
    out += ["", PENDING_END]
    return "\n".join(out)


def committed(document: str, begin: str, end: str) -> str:
    """The block between ``begin`` and ``end`` as committed, markers included, or ``""``."""
    start = document.find(begin)
    stop = document.find(end, start + 1) if start != -1 else -1
    return "" if stop == -1 else document[start : stop + len(end)]


def splice(document: str, begin: str, end: str, block: str) -> str | None:
    """``document`` with its block replaced by ``block``; None when a marker is missing."""
    old = committed(document, begin, end)
    return None if not old else document.replace(old, block, 1)


def stored_json(block: str) -> object:
    """The JSON a block's fenced ``json`` part holds, or None. Never raises."""
    start = block.find("```json\n")
    stop = block.find("\n```", start + 8) if start != -1 else -1
    if stop == -1:
        return None
    try:
        return json.loads(block[start + 8 : stop])
    except (ValueError, RecursionError):
        return None


def stored_counted(block: str, digest: str) -> str | None:
    """The block's date, when its digest is ``digest`` (nothing else changed)."""
    data = stored_json(block)
    if not isinstance(data, dict) or data.get("digest") != digest:
        return None
    counted = data.get("counted")
    return counted if isinstance(counted, str) else None


def stored_fork(block: str) -> ForkRead | None:
    """The fork read a pending block carries, or None. Never raises."""
    data = stored_json(block)
    read = data.get("fork_read") if isinstance(data, dict) else None
    if not isinstance(read, dict) or not isinstance(read.get("rows"), list):
        return None
    texts = [read.get(k) for k in ("ref", "commit", "committed", "read_on")]
    rows: list[ForkRow] = []
    for item in read["rows"]:
        if not isinstance(item, dict):
            return None
        label, regard, cited = item.get("label"), item.get("regard"), item.get("rows")
        closed = item.get("says_closed")
        if not (isinstance(label, str) and isinstance(regard, str)):
            return None
        if not isinstance(cited, list) or not isinstance(closed, bool):
            return None
        rows.append(ForkRow(label, regard, tuple(str(r) for r in cited), closed))
    ref, commit, when, read_on = (t if isinstance(t, str) else "" for t in texts)
    return ForkRead(ref, commit, when, read_on, tuple(rows)) if commit else None
