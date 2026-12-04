"""``record-drive-declared`` and ``compare-drive-declared``: did the drive's own settings move (R265)?

The owner, 2026-12-04: *"if you have a full acceptance test, you might as well
make it count right? get every test, edge case, cool down, heat up, speed low
hi, locking, unlocking, everything that i cant think of that are firmware,
programming, or odd hardware edge cases"*. A drive's firmware keeps settings no
ripper sets (its own read retry count, its read cache switch, its spin-down and
standby timers, the tray lock, the read speed it allows) and a long run is the
place to see whether any of them moves: after a cold start, after a heat soak,
after hours of reading.

* ``record-drive-declared <label>`` reads the ``-j`` record the ``cyanrip`` step
  before it wrote, as ``record-drive-speed`` does, and decodes what the drive
  declared there (``platterpus.drive_declared_pages``, ``drive_declared_compare``): its firmware revision,
  its features, and its mode pages under all four page controls. INFO always: a
  record not read is said, and why.
* ``compare-drive-declared <before> <after>`` says what changed between two of
  them: the identity (a firmware revision that changed mid-run), a feature, or a
  mode page, by byte position. ``first`` names the run's earliest other reading. INFO, with one floor: if either label was not
  recorded, or its record held no declarations, nothing was compared, and that
  is a FAIL (`CLAUDE.md`: can this check be satisfied by finding nothing?).

**Nothing is sent to the drive.** The bytes are the answers cyanrip already
asked for and kept, six standard read-only questions before every read
(``cyanrip@89593eb:src/cyanrip_main.c:630-669``). Both verbs read one small local
file at most, so they run on the GUI thread in milliseconds. The severity of
each section that uses them is declared before any run (`docs/testing.md`,
*Acceptance severity*).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from platterpus import drive_declared_compare as ddp
from platterpus.drive_declared_pages import READ
from platterpus.uiscript.drive_speed_verbs import _diagnostics_name
from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)

#: ``compare-drive-declared first <after>``: the run's earliest other reading.
FIRST = "first"


def read_snapshot(path: Path) -> ddp.DeclaredSnapshot:
    """One ``-j`` record file's declarations. Never raises."""
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return ddp.DeclaredSnapshot(state=f"the record could not be read: {exc}")
    return ddp.snapshot_from_record(data)


def comparison(
    snapshots: Mapping[str, ddp.DeclaredSnapshot], before: str, after: str
) -> tuple[Outcome, str]:
    """The outcome and the line for comparing two labels. Pure; never raises.

    ``before`` may be :data:`FIRST`, the run's earliest reading other than
    ``after`` (``snapshots`` keeps the order they were recorded in): the Full
    acceptance run's U2 compares with U that way, and the same block ticked
    alone on the Combination tab, with no earlier reading, says it had nothing
    to compare with instead of failing a test nobody asked for.
    """
    if before == FIRST:
        earlier = [label for label in snapshots if label != after]
        if after in snapshots and not earlier:
            return Outcome.INFO, (
                f"nothing to compare: {after} is the only reading of the drive's "
                "declarations in this run"
            )
        before = earlier[0] if earlier else before
    missing = [label for label in (before, after) if label not in snapshots]
    if missing:
        return Outcome.FAIL, (
            "nothing compared: no record-drive-declared "
            + " or ".join(missing)
            + " ran earlier in this run"
        )
    unread = [
        f"{label} ({snapshots[label].state})"
        for label in (before, after)
        if snapshots[label].state != READ
    ]
    if unread:
        return Outcome.FAIL, (
            "nothing compared: the drive's declarations were not read for "
            + " and ".join(unread)
        )
    changed = ddp.differences(snapshots[before], snapshots[after])
    if not changed:
        return Outcome.INFO, (
            f"{before} → {after}: nothing the drive declares changed "
            f"({snapshots[after].describe()})"
        )
    return Outcome.INFO, f"{before} → {after}: " + "; ".join(changed)


class DriveDeclaredVerbsMixin:
    """``record-drive-declared <label>`` and ``compare-drive-declared <a> <b>``."""

    if TYPE_CHECKING:
        _window: QWidget
        _last_cyanrip_argv: list[str]

        def _record(
            self,
            step: Step,
            outcome: Outcome,
            detail: str = "",
            *,
            elapsed: float = 0.0,
            artifact: str = "",
            declined_by_size: bool = False,
        ) -> None: ...

        def _rips_folder(self) -> tuple[Path | None, str]: ...

    #: This run's readings, by label; reset by ``start``.
    _declared_snapshots: dict[str, ddp.DeclaredSnapshot]

    def _do_record_drive_declared(self, step: Step) -> None:
        label = step.args[0]
        name = _diagnostics_name(self._last_cyanrip_argv)
        folder, why = self._rips_folder()
        if not self._last_cyanrip_argv:
            snapshot = ddp.DeclaredSnapshot(
                state="no `cyanrip` step ran before this one, so there is no record"
            )
        elif not name:
            snapshot = ddp.DeclaredSnapshot(
                state="the `cyanrip` step before this one sent no --diagnostics, "
                "so it wrote no record"
            )
        elif folder is None:
            snapshot = ddp.DeclaredSnapshot(
                state=f"the rips folder is not known: {why}"
            )
        else:
            snapshot = read_snapshot(folder / name)
        if not hasattr(self, "_declared_snapshots"):
            self._declared_snapshots = {}
        self._declared_snapshots[label] = snapshot
        detail = f"{label}: {snapshot.describe()}"
        log.info("drive declared %s", detail)
        self._record(step, Outcome.INFO, detail)

    def _do_compare_drive_declared(self, step: Step) -> None:
        before, after = step.args[0], step.args[1]
        outcome, detail = comparison(
            getattr(self, "_declared_snapshots", {}), before, after
        )
        log.info("drive declared comparison: %s", detail)
        self._record(step, outcome, detail)
