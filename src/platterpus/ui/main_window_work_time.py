"""The post-rip jobs' time-left lines, on the rip pane's Details tab (TASKS R263).

The CTDB check, the CTDB repair, the FLAC check, the format copy and the disc
image run on daemon threads after a rip. Each registers a
:class:`~platterpus.work_progress.WorkCounter` here when it starts and is
dropped when its result lands; while any runs, a one-second timer on the GUI
thread reads the counters (they are thread-safe; no Qt object crosses a thread)
and shows one line per job, "CTDB check · About 1 min left (finishes about
9:40 PM)", through :func:`time_left.line_now`. Each job's figure changes at most
about every ten seconds (:class:`~platterpus.time_left.Pacer`).

A mixin of ``MainWindow`` (``docs/architecture.md`` §3.6), so the jobs' launch
and landing slots in ``main_window_rip.py`` call it as ``self._work_begin``.
Nothing here blocks: it reads integers under a lock and sets a label.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer

from platterpus.time_left import Pacer, line_now
from platterpus.work_progress import WorkCounter

if TYPE_CHECKING:
    from platterpus.ui.rip_progress import RipProgress

log = logging.getLogger(__name__)

#: How often the lines are re-read while a job runs.
_TICK_MS: int = 1000


class WorkTimeMixin:
    """Register, show and drop the post-rip jobs' time left."""

    if TYPE_CHECKING:
        _rip_progress: RipProgress

    _work_counters: dict[str, WorkCounter]
    _work_pacers: dict[str, Pacer]
    _work_texts: dict[str, str]
    _work_timer: QTimer

    def _init_work_time(self, parent: QObject) -> None:
        """Make the registry and its timer; ``MainWindow.__init__`` calls this."""
        self._work_counters = {}
        self._work_pacers = {}
        self._work_texts = {}
        self._work_timer = QTimer(parent)
        self._work_timer.setInterval(_TICK_MS)
        self._work_timer.timeout.connect(self._refresh_work_lines)

    def _work_begin(self, key: str, counter: WorkCounter) -> None:
        """A post-rip job has started: show its line until :meth:`_work_end`."""
        self._work_counters[key] = counter
        self._work_pacers[key] = Pacer()
        self._refresh_work_lines()
        if not self._work_timer.isActive():
            self._work_timer.start()

    def _work_end(self, key: str) -> None:
        """A post-rip job's result has landed: its line goes."""
        self._work_counters.pop(key, None)
        self._work_pacers.pop(key, None)
        self._work_texts.pop(key, None)
        if not self._work_counters:
            self._work_timer.stop()
        self._refresh_work_lines()

    def _work_end_all(self) -> None:
        """A new rip starts: the last rip's jobs are no longer this pane's."""
        self._work_counters.clear()
        self._work_pacers.clear()
        self._work_texts.clear()
        self._work_timer.stop()
        self._rip_progress.set_work_lines(())

    def _refresh_work_lines(self) -> None:
        """Re-read every running job and show its line (GUI thread)."""
        now = time.monotonic()
        for key, counter in self._work_counters.items():
            left = counter.time_left()
            if self._work_pacers[key].offer(left, now) or key not in self._work_texts:
                self._work_texts[key] = f"{counter.what} · {line_now(left)}"
        self._rip_progress.set_work_lines(
            tuple(self._work_texts[k] for k in self._work_counters)
        )
