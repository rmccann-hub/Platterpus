# SPDX-License-Identifier: GPL-3.0-only
"""Ask for a rip's cover while its disc is read (TASKS R512): the window half.

``adapters/cover_ahead.py`` does the asking, and says what becomes of a request that
is still under way when the rip ends. This says for which rip, on the GUI thread:

* **A rip begins:** its pictures are asked for if Settings and the disc mean that they
  will be wanted after it. That is the same decision as after the rip
  (``cover_art.plan_actions``), made again then, so a change in between is honoured.
* **It ends well:** what was asked is handed to that rip's own after-rip work. It is the
  rip's from then on, and a rip begun next has its own.
* **It is cancelled or fails, or a cover of the person's own is used instead:** nothing
  more is asked for, and what came is let go.
* **The window closes:** ``_cover_fetch_stop``, which ends the fetch after a rip, ends
  this one as well, and the thread is a daemon, so the exit waits for nothing.
"""

from __future__ import annotations

import logging

from platterpus.adapters import cover_art
from platterpus.adapters.cover_ahead import CoverAhead
from platterpus.ui.main_window_shared import MainWindowShared

log = logging.getLogger(__name__)


class CoverAheadMixin(MainWindowShared):
    """The asking ahead for the rip that is being read, if there is one."""

    # A class default, so `MainWindow.__init__` (at its size cap) needs no line.
    _cover_ahead: CoverAhead | None = None

    def _ask_for_cover_ahead(self) -> None:
        """The rip has begun: ask for what will be wanted when it has ended."""
        self._drop_cover_ahead()
        wanted = cover_art.plan_actions(
            mode=self._config.cover_art,
            ripper_fetches_art=False,
            release_id=self._current_release_id,
        )
        if not any(wanted) or self._manual_cover_path:
            return
        self._cover_ahead = CoverAhead(
            self._current_release_id,
            additional=self._config.save_additional_art,
            fetcher=self._cover_art_fetcher,
            closing=self._cover_fetch_stop,
        )
        self._cover_ahead.start()

    def _take_cover_ahead(self) -> CoverAhead | None:
        """The rip has ended well: its after-rip work has this from now on."""
        ahead, self._cover_ahead = self._cover_ahead, None
        return ahead

    def _drop_cover_ahead(self) -> None:
        """Nobody will ask for these pictures. Nothing to do when there are none."""
        ahead = self._take_cover_ahead()
        if ahead is not None:
            ahead.stop()


__all__ = ["CoverAheadMixin"]
