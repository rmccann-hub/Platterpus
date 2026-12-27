#!/usr/bin/env python3
"""Generate the roadmap's live status and the pending parity list, from our records.

**The owner's words (2026-12-16, TASKS R367):** *"can you mke it so that any
update to the base file automatically updates any roadmaps and such? and looks
for any new or missing parity items and add them to a pending list?"* And the
two choices that followed: the roadmap is the page *Platterpus road to
finished*, *"generated from the task list on every commit"* and republished when
its data changes; the parity scan is *"Our records only, every commit"*, its
finds going *"to the pending list, and CI fails until it is triaged"*.

**Two blocks, each inside an existing document** (a new file is the last resort,
``CLAUDE.md`` rule 7):

* ``TASKS.md``, in the roadmap section: each step's rows with their live state,
  counts per step, and the R table's open count, then the same data as JSON for
  the page;
* ``docs/eac-parity.md``, beside Part H.7: the pending parity items, and the
  fork's parity file as last read.

**When it runs.** ``.githooks/pre-commit`` runs it on every commit and stages
the two blocks, so a change to ``TASKS.md`` carries its roadmap numbers in the
same commit; ``tests/test_roadmap_emitted.py`` runs ``--check`` in CI, which
catches a commit made without the hook. The fork's file is read only when asked
(``--peer``), because CI has no clone of it; otherwise its last read is kept.

Usage::

    python3 scripts/emit_roadmap.py                        # write both blocks
    python3 scripts/emit_roadmap.py --check                # exit 1 if either is stale
    python3 scripts/emit_roadmap.py --peer /home/user/cyanrip   # read the fork's file too
    python3 scripts/emit_roadmap.py --stamp                # the page's "Last updated" line

Fetch the clone first (``git -C <clone> fetch origin platterpus-fork``): this
reads ``origin/platterpus-fork`` as the clone has it, the ref
``scripts/lap_turn.py --peer`` reads.

Exit status: 0 written or current; 1 a block is stale (``--check``); 2 a record
could not be read (a block's markers, a roadmap anchor, or the fork's file), and
nothing is written.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final
from zoneinfo import ZoneInfo

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from roadmapgen.parity_tables import read_f3, read_fork_rows, read_h7  # noqa: E402
from roadmapgen.records import read_task_rows  # noqa: E402
from roadmapgen.render import (  # noqa: E402
    PENDING_BEGIN,
    PENDING_END,
    ROADMAP_BEGIN,
    ROADMAP_END,
    committed,
    render_pending,
    render_roadmap,
    roadmap_digest,
    splice,
    stored_counted,
    stored_fork,
)
from roadmapgen.scan import ForkRead, Scan, scan  # noqa: E402
from roadmapgen.steps import read_steps, roadmap_section  # noqa: E402

REPO_ROOT: Final[Path] = _SCRIPTS.parent
TASKS_PATH: Final[Path] = REPO_ROOT / "TASKS.md"
PARITY_PATH: Final[Path] = REPO_ROOT / "docs" / "eac-parity.md"
ARCHIVE_DIR: Final[Path] = REPO_ROOT / "docs" / "archive"

#: The fork's published branch as a clone holds it, and its parity file.
FORK_REF: Final[str] = "origin/platterpus-fork"
FORK_FILE: Final[str] = "docs/eac-parity.md"

#: How long one git call on the clone may take; it reads, it never fetches.
_GIT_SECONDS: Final[int] = 30


@dataclass(frozen=True)
class Built:
    """Both documents as they should read, the scan, and what could not be read."""

    tasks: str
    parity: str
    scan: Scan
    problems: tuple[str, ...]


def build(
    tasks: str, parity: str, archive: str, today: str, fork: ForkRead | None = None
) -> Built:
    """Both documents with their blocks regenerated. Pure: no files, no clock.

    ``fork`` is a fresh read of the fork's file; without one, the read the
    pending block carries is kept. ``today`` dates the roadmap's numbers only
    when they changed.
    """
    rows = read_task_rows(tasks, archive)
    roadmap = roadmap_section(tasks, ROADMAP_BEGIN, ROADMAP_END)
    steps, problems = read_steps(roadmap, rows)
    old_roadmap = committed(tasks, ROADMAP_BEGIN, ROADMAP_END)
    old_pending = committed(parity, PENDING_BEGIN, PENDING_END)
    stored = stored_fork(old_pending)
    if fork is not None and stored is not None and fork.commit == stored.commit:
        # The same commit read again on another day is the same read.
        fork = ForkRead(
            fork.ref, fork.commit, fork.committed, stored.read_on, fork.rows
        )
    fork_read = fork if fork is not None else stored
    result = scan(rows, read_h7(parity), read_f3(parity), steps, fork_read)
    counted = stored_counted(old_roadmap, roadmap_digest(rows, steps)) or today
    new_tasks = splice(
        tasks, ROADMAP_BEGIN, ROADMAP_END, render_roadmap(rows, steps, counted)
    )
    new_parity = splice(
        parity, PENDING_BEGIN, PENDING_END, render_pending(result, fork_read)
    )
    if new_tasks is None:
        problems.append(f"TASKS.md has no {ROADMAP_BEGIN!r} … {ROADMAP_END!r} pair")
    if new_parity is None:
        problems.append(
            f"docs/eac-parity.md has no {PENDING_BEGIN!r} … {PENDING_END!r} pair"
        )
    return Built(new_tasks or tasks, new_parity or parity, result, tuple(problems))


def _git(repo: Path, *args: str) -> str | None:
    """A git command's output in ``repo``, or None when it failed."""
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_GIT_SECONDS,
            check=False,
            env={**os.environ, "TZ": "UTC"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def read_fork(peer: Path, today: str) -> ForkRead | str:
    """The fork's parity file at :data:`FORK_REF` in ``peer``, or why it was not read."""
    commit = _git(peer, "rev-parse", "--verify", f"{FORK_REF}^{{commit}}")
    text = _git(peer, "show", f"{FORK_REF}:{FORK_FILE}")
    when = _git(
        peer, "log", "-1", "--date=format-local:%Y-%m-%d", "--format=%cd", FORK_REF
    )
    if commit is None or text is None or when is None:
        return f"could not read {FORK_REF}:{FORK_FILE} in {peer}"
    rows = tuple(read_fork_rows(text))
    if not rows:
        return f"{FORK_REF}:{FORK_FILE} in {peer} has no '| Row | Regard |' table"
    return ForkRead(FORK_REF, commit.strip(), when.strip(), today, rows)


def read_archive() -> str:
    """Every archive of closed task rows, joined."""
    return "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(ARCHIVE_DIR.glob("tasks-*.md"))
    )


def page_stamp(now: datetime) -> str:
    """The line at the top of the page that says when it was last updated.

    The owner, 2026-12-27: *"make sure to timestamp the road to finish artifact on
    the next update, and all from then forward, so i know when it was last
    released"* (TASKS R461). In New York time on a 12-hour clock with UTC beside it,
    as every time given to the owner is, and from the clock, never typed.
    """
    there = now.astimezone(ZoneInfo("America/New_York"))
    utc = now.astimezone(UTC)
    clock = f"{there:%I:%M %p %Z}".lstrip("0")
    day = "" if utc.date() == there.date() else f"{utc:%b} {utc.day}, "
    return (
        f'<p class="note" id="updated"><b>Last updated {there:%A, %B} {there.day}, '
        f"{there.year}, {clock}</b> ({day}{utc:%H:%M} UTC)</p>"
    )


def main(argv: list[str] | None = None, today: str | None = None) -> int:
    """Write or check both blocks. ``today`` is for tests; the clock gives UTC's."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--check", action="store_true", help="exit 1 if a block is stale"
    )
    parser.add_argument(
        "--peer", type=Path, help="a clone of the fork's tree, to read its parity file"
    )
    parser.add_argument(
        "--stamp", action="store_true", help='print the page\'s "Last updated" line'
    )
    args = parser.parse_args(argv)
    if args.stamp:
        sys.stdout.write(page_stamp(datetime.now(UTC)) + "\n")
        return 0
    day = today or datetime.now(UTC).date().isoformat()
    fork: ForkRead | None = None
    if args.peer is not None:
        read = read_fork(args.peer, day)
        if isinstance(read, str):
            sys.stderr.write(f"emit_roadmap: {read}\n")
            return 2
        fork = read
    tasks = TASKS_PATH.read_text(encoding="utf-8")
    parity = PARITY_PATH.read_text(encoding="utf-8")
    built = build(tasks, parity, read_archive(), day, fork)
    if built.problems:
        sys.stderr.write(
            "emit_roadmap: " + "\nemit_roadmap: ".join(built.problems) + "\n"
        )
        return 2
    stale = [
        name
        for name, old, new in (
            ("TASKS.md's roadmap block", tasks, built.tasks),
            ("docs/eac-parity.md's pending block", parity, built.parity),
        )
        if old != new
    ]
    pending = f"{len(built.scan.items)} pending parity items"
    if args.check:
        if stale:
            sys.stderr.write(
                f"stale: {' and '.join(stale)}.\n"
                "Regenerate with: python3 scripts/emit_roadmap.py\n"
            )
            return 1
        sys.stdout.write(f"current; {pending}\n")
        return 0
    if built.tasks != tasks:
        TASKS_PATH.write_text(built.tasks, encoding="utf-8")
    if built.parity != parity:
        PARITY_PATH.write_text(built.parity, encoding="utf-8")
    sys.stdout.write(
        f"{'wrote ' + ' and '.join(stale) if stale else 'current'}; {pending}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
