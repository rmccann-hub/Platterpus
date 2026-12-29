# SPDX-License-Identifier: GPL-3.0-only
"""``compare-rips <folder> <folder>``: two rips of one track, frame by frame (R530).

The two folders are what two ``cyanrip … -D <folder>`` steps of this run wrote.
``uiscript/two_rips.py`` has the rule and says what an answer means.

**Outcomes.** INFO for a comparison, whatever it shows: that a damaged track reads
differently twice is the disc's and the drive's doing. BLOCKED, "prevented", where a rip
left no log or no file to decode, since the rip's own step has said why. ERROR only for a
folder name that is none (a wrong script).

**Threading.** The logs are read and the files decoded on a daemon thread, through
``DriveStateVerbsMixin._off_thread``, so nothing here blocks the window.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Final

from platterpus.uiscript import two_rips
from platterpus.uiscript.folder_logs import folder_problem, read_one_log
from platterpus.uiscript.pregap_verbs import run_start_epoch
from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.parsers.rip_log import RipLog
    from platterpus.uiscript.report import RunReport
    from platterpus.uiscript.script import Step

#: Two logs read and two files decoded: seconds for a track, and the rips folder may be
#: a slow share. Each decode has its own two-minute limit (``ctdb/decode.py``).
_WITHIN_S: Final[float] = 300.0


class TwoRipsVerbsMixin:
    """The verb."""

    if TYPE_CHECKING:
        _window: QWidget
        _report: RunReport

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

        def _off_thread(
            self,
            step: Step,
            name: str,
            work: Callable[[], object],
            land: Callable[[object], tuple[Outcome, str]],
            bound_s: float,
        ) -> None: ...

    def _do_compare_rips(self, step: Step) -> None:
        """Decode the tracks both folders hold and say which frames differ."""
        from platterpus.ctdb.decode import decode_flac_to_pcm
        from platterpus.parsers.cyanrip_log import parse_cyanrip_log
        from platterpus.uiscript.runner import _ripper_workdir

        names = step.args[0], step.args[1]
        problem = folder_problem(names[0]) or folder_problem(names[1])
        if not problem and names[0] == names[1]:
            problem = f"{names[0]} is named twice; two rips are compared, not one"
        if problem:
            self._record(step, Outcome.ERROR, problem)
            return
        root, refused = _ripper_workdir(self._window)
        since = run_start_epoch(self._report.started_at)
        if root is None or since is None:
            # Without the run's start, an earlier run's log could be taken for this one's.
            self._record(
                step, Outcome.ERROR, refused or "this run has no start time to go by"
            )
            return

        def work() -> tuple[bool, str]:  # on its own thread: no Qt here
            rips: list[tuple[RipLog, Path]] = []
            for name in names:
                found = read_one_log(root, name, since=since)
                if found.problem or found.path is None:
                    return False, found.problem or f"{name} holds no log"
                rips.append((parse_cyanrip_log(found.text), found.path.parent))
            return two_rips.read_two(rips[0], rips[1], decode_flac_to_pcm)

        def land(value: object) -> tuple[Outcome, str]:
            compared, words = (
                value if isinstance(value, tuple) else (False, "no answer")
            )
            said = f"{names[0]} against {names[1]}: {words}"
            return (Outcome.INFO if compared else Outcome.BLOCKED), said

        self._off_thread(step, two_rips.COMPARE_VERB, work, land, _WITHIN_S)
