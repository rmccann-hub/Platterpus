# SPDX-License-Identifier: GPL-3.0-only
"""Which drive is selected now, and whether it is still the one something is about.

Every fact about a drive (its read offset, what its check found) is saved for the drive
that is selected at that moment. A box or a window about one drive can stand open while
another gets selected, and nobody has to click for that: when the drive goes away and
another answers under its path, the app selects that one by itself
(``DriveGoneMixin._use_drive_again``). A *Yes* to the read-offset question then saved
the first drive's offset for the second, as a value typed by hand, which nothing
questions afterwards (TASKS R499, found by review before 0.7.144 was released).

So whoever asks or measures notes :meth:`SelectedDriveMixin._drive_now` first and
compares it before writing. Start does (``main_window_one_start.py``), and so does the
Set up drive window, here.

Under ``DriveMixin`` (``docs/architecture.md`` §3.6), which has the writer.
"""

from __future__ import annotations

import logging
from typing import Final

from platterpus.ui.main_window_shared import MainWindowShared

log = logging.getLogger(__name__)

#: In the Set up drive window, when what it has is about another drive.
NOT_THE_DRIVE_SET_UP: Final[str] = (
    "⚠ Not saved: the drive this window was opened for is not the selected one any "
    "more. Close this window, select the drive, and open Set up drive again."
)


class SelectedDriveMixin(MainWindowShared):
    """The selected drive, by who it is and not only by where."""

    #: The drive the open Set up drive window is about; set as it opens
    #: (`DriveReviewMixin._begin_drive_review`).
    _drive_set_up: tuple[str, str] = ("", "")

    def _drive_now(self) -> tuple[str, str]:
        """The selected drive's device path and profile key; ``("", "")`` for none.

        Both, because another drive can take the path of one that went away: the
        path alone then calls them the same drive.
        """
        drive = self._drive_picker.current_drive()
        if drive is None:
            return ("", "")
        return (getattr(drive, "device", ""), self._fingerprint_for(drive)[0])

    def _drive_set_up_is_selected(self) -> bool:
        """Is the drive the Set up drive window is about still the selected one?

        When it is another by now, the window says so and nothing is saved.
        """
        dialog = self._drive_setup_dialog
        if dialog is None or self._drive_now() == self._drive_set_up:
            return True
        log.warning("Set up drive: nothing saved, another drive is selected by now")
        dialog.show_not_saved(NOT_THE_DRIVE_SET_UP)
        return False


__all__ = ["NOT_THE_DRIVE_SET_UP", "SelectedDriveMixin"]
