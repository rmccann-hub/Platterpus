# SPDX-License-Identifier: GPL-3.0-only
"""The transcript of a test, written step by step while it runs (TASKS R510).

The whole transcript is written when a run ends or is stopped. A crash or a power cut is
neither, and a run of many hours then left its screenshots and not one line of what
it had done. So each step's lines are added to the same file as the step is recorded,
and the whole transcript takes the file's place at the end. `unfinished_tests` sends
it when that end never came. The run's folder says that a run began in it
(`session_marker`), which is how it is found.

One small write for each step, on the window's thread, as the app's log does. A write
that fails is logged once for each run and stops nothing.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Final

from platterpus import __version__, session_marker
from platterpus.send_folder import bundle_kind
from platterpus.uiscript.report import head_lines, step_lines

if TYPE_CHECKING:
    from platterpus.uiscript.report import RunReport

log = logging.getLogger(__name__)

TRANSCRIPT_NAME: Final[str] = "transcript.txt"

#: Stands at the top until the whole transcript takes the file's place.
UNFINISHED: Final[str] = (
    "THIS TEST DID NOT REACH ITS END. Each step was added as it was done, and the "
    "last one below is the last that was recorded."
)


class TranscriptSoFarMixin:
    """The script runner's half: which steps are in the file already."""

    _report: RunReport
    #: How many steps are in the file, and whether more may be added to it.
    _steps_written: int = 0
    _transcript_open: bool = True
    _script_file_name: str

    def _bundle_kind(self) -> str:
        """The word this run's own file to send is named with (TASKS R270)."""
        return bundle_kind(self._report.test_name or self._script_file_name)

    def _note_that_it_began(self, folder: Path) -> None:
        session_marker.begin(
            folder,
            session_marker.Note(
                stamp=self._report.started_at,
                kind=self._bundle_kind(),
                started=time.time(),
                version=__version__,
                session=False,
            ),
        )

    def _ensure_artifact_dir(self) -> Path | None:  # pragma: no cover: the runner's own
        raise NotImplementedError

    def _reset_transcript(self) -> None:
        self._steps_written = 0
        self._transcript_open = True

    def _write_new_steps(self) -> None:
        """Add the steps that are not in the file yet. Never raises."""
        folder = self._ensure_artifact_dir() if self._transcript_open else None
        if folder is None:
            return
        first = self._steps_written == 0
        new = self._report.steps[self._steps_written :]
        lines = [*head_lines(self._report), UNFINISHED] if first else []
        for step in new:
            lines += step_lines(step)
        try:
            with open(
                folder / TRANSCRIPT_NAME, "w" if first else "a", encoding="utf-8"
            ) as file:
                file.write("\n".join(lines) + "\n")
        except OSError as exc:
            self._transcript_open = False
            log.warning("could not add to the transcript in %s: %s", folder, exc)
            return
        self._steps_written += len(new)
