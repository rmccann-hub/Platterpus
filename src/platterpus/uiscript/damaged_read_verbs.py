# SPDX-License-Identifier: GPL-3.0-only
"""``compare-c2-positions`` and ``record-read-stalls``: what a damaged read left (K2, W).

**Why** (the fork's round 45 lap 1 S28, their K2 and W; our lap 2 S20, S21).
Two of the Full acceptance run's damaged-disc steps leave their measurement in
the ``-j`` record of the ``cyanrip`` step before them, and these verbs read it:

* ``compare-c2-positions`` (K2, and K1's ``-P 0`` rip): per track, whether the
  bytes the drive's C2 pointers flagged fall where paranoia reported its errors
  (``c2_positions.py`` does the reading);
* ``record-read-stalls <label>`` (W): the record's ``read_stalls`` block — how
  many reads stalled past ``--stall-secs``, and the longest, by seconds, track
  and sector: the time the drive spends on one bad spot.

**Never on the GUI thread.** A damaged track's record carries every C2-flagged
read and every error position, and a rips folder on a share can stall a read,
so the file is read and laid out on a daemon thread through
``DriveStateVerbsMixin._off_thread`` (CLAUDE.md, *Never block the GUI thread*).

**Outcomes.** INFO for a measurement (the fork's rule for these keys: no line
says a byte was wrong). ERROR when no ``cyanrip`` step ran before, or it sent no
``--diagnostics`` (a wrong script, not a finding). INFO when the record was not
written or not readable (a step killed at its time limit writes none; the
step's own line says so), and when the step before sent no ``--read-c2`` (a
build that does not list it). FAIL only for ``compare-c2-positions`` when
``--read-c2`` WAS sent, the record WAS read, and no track in it carries C2
pointers: the build's contract says the keys are written, so finding nothing
there is a fault (CLAUDE.md: *can this check be satisfied by finding nothing?*).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Final

from platterpus import c2_positions
from platterpus.adapters.drive_flags_args import READ_C2_FLAG
from platterpus.diagnostics import bounded_chars
from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)

#: How long the read may take: a record is at most a few MB, but the rips folder
#: may be a share; long enough for a slow mount, short enough to end the step.
READ_BOUND_S: Final[float] = 120.0

#: The record's stall block and the keys read from it (``cyanrip-diagnostics``,
#: the fork's filed contract for ``.38``: ``read_stalls.*``).
STALLS_KEY: Final[str] = "read_stalls"
_STALL_FIELDS: Final[tuple[tuple[str, str], ...]] = (
    ("watched", "watched"),
    ("threshold_seconds", "threshold s"),
    ("count", "stalls"),
    ("longest_seconds", "longest s"),
    ("longest_track", "on track"),
    ("longest_lsn", "at LSN"),
    ("reason", "reason"),
)


def load_record(path: Path) -> tuple[object, str]:
    """``(parsed record, "")`` or ``(None, why not)``; on the helper thread, no Qt."""
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle), ""
    except FileNotFoundError:
        return None, f"the record {path.name} was not written in {path.parent}"
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"the record {path.name} could not be read: {exc}"


def stalls_line(record: object) -> str:
    """The record's ``read_stalls`` block as one line. Pure; never raises."""
    try:
        block = record.get(STALLS_KEY) if isinstance(record, Mapping) else None
        if not isinstance(block, Mapping):
            return f"the record has no {STALLS_KEY} block"
        parts: list[str] = []
        for key, words in _STALL_FIELDS:
            value = block.get(key)
            if isinstance(value, bool | int):
                parts.append(f"{words} {value}")
            elif isinstance(value, str):
                parts.append(f"{words} {bounded_chars(value, head=150, tail=150)!r}")
            elif value is None and key in block:
                parts.append(f"{words} null")
        return f"{STALLS_KEY}: " + ", ".join(parts) if parts else "read_stalls: empty"
    except Exception:  # noqa: BLE001 — a reader of external output never raises
        log.exception("could not read the record's read_stalls")
        return f"the record's {STALLS_KEY} could not be read"


def grade_c2(sent_c2: bool, record: object, why: str) -> tuple[Outcome, str]:
    """``compare-c2-positions``'s outcome for what the helper thread found. Pure."""
    if record is None:
        return Outcome.INFO, f"nothing to lay out: {why}"
    lines = c2_positions.lay_out(record)
    text = "; ".join(lines)
    if not sent_c2:
        return Outcome.INFO, (
            f"the step before sent no {READ_C2_FLAG} (this build does not list it), "
            f"so nothing was measured: {text}"
        )
    if not c2_positions.any_c2_read(lines):
        return Outcome.FAIL, (
            f"{READ_C2_FLAG} was sent and the record read, yet no track in it "
            f"carries C2 pointers: {text}"
        )
    return Outcome.INFO, text


class DamagedReadVerbsMixin:
    """``compare-c2-positions`` and ``record-read-stalls <label>``."""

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
        ) -> None: ...

        def _off_thread(
            self,
            step: Step,
            name: str,
            work: Callable[[], object],
            land: Callable[[object], tuple[Outcome, str]],
            bound_s: float,
        ) -> None: ...

    def _previous_record(self, step: Step) -> Path | None:
        """The ``-j`` record the ``cyanrip`` step before was told to write.

        ``None`` once the step is recorded as ERROR, with why.
        """
        from platterpus.diagnostics_record import record_path_from_argv
        from platterpus.uiscript.runner import _ripper_workdir

        if not self._last_cyanrip_argv:
            self._record(
                step,
                Outcome.ERROR,
                "no `cyanrip` step ran before this one, so there is no record to "
                "read; put a `cyanrip ... (diagnostics)` line first",
            )
            return None
        folder, why = _ripper_workdir(self._window)
        if folder is None:
            self._record(step, Outcome.ERROR, f"the rips folder is not known: {why}")
            return None
        path = record_path_from_argv(self._last_cyanrip_argv, folder)
        if path is None:
            self._record(
                step,
                Outcome.ERROR,
                "the `cyanrip` step before this one sent no --diagnostics, so it "
                "wrote no record to read",
            )
        return path

    def _do_compare_c2_positions(self, step: Step) -> None:
        path = self._previous_record(step)
        if path is None:
            return
        sent_c2 = READ_C2_FLAG in self._last_cyanrip_argv

        def land(found: object) -> tuple[Outcome, str]:
            record, why = found if isinstance(found, tuple) else (None, "no answer")
            return grade_c2(sent_c2, record, str(why))

        self._off_thread(
            step, "compare-c2-positions", lambda: load_record(path), land, READ_BOUND_S
        )

    def _do_record_read_stalls(self, step: Step) -> None:
        path = self._previous_record(step)
        if path is None:
            return
        label = step.args[0]

        def land(found: object) -> tuple[Outcome, str]:
            record, why = found if isinstance(found, tuple) else (None, "no answer")
            if record is None:
                return Outcome.INFO, f"{label}: nothing to read: {why}"
            return Outcome.INFO, f"{label}: {stalls_line(record)}"

        self._off_thread(
            step, "record-read-stalls", lambda: load_record(path), land, READ_BOUND_S
        )
