# SPDX-License-Identifier: GPL-3.0-only
"""Help → *Report this drive…*: the drive report, copied for the user to send (R137).

The owner, 2026-11-05: reports from drives other than ours should reach our
testing, *"we want to give them the choice"*. So nothing leaves the machine on
its own: this action copies the same text ``--doctor`` prints and every report
bundle carries (:mod:`platterpus.drive_report`), and says where to paste it.
The report holds no serial numbers, WWNs, host names or home folders.

A mixin of the main window, like the other ``main_window_*`` concerns (KDD-19),
so its slot stays reachable as ``window._on_report_this_drive``. It reads the
in-memory drive profiles the window already holds: no disc read, no file read,
nothing that could block the GUI thread.
"""

from __future__ import annotations

import logging
from typing import Final

from PySide6.QtGui import QGuiApplication

from platterpus import __version__, drive_report
from platterpus.build_info import self_invocation
from platterpus.ui import message_boxes
from platterpus.ui.main_window_shared import MainWindowShared

log = logging.getLogger(__name__)

#: Where a user posts a drive report: a new issue on the public repository.
ISSUES_URL: Final[str] = "https://github.com/rmccann-hub/Platterpus/issues/new"


class DriveReportMixin(MainWindowShared):
    """Copies the drive report to the clipboard and says what to do with it."""

    def _drive_report_text(self) -> str:
        """The report over the drives this window has profiles for."""
        return drive_report.render(self._drive_profiles.all(), app_version=__version__)

    def _on_report_this_drive(self) -> None:
        """Copy the report, then say what was copied and where it can go."""
        text = self._drive_report_text()
        QGuiApplication.clipboard().setText(text)
        log.info("drive report copied to the clipboard (%d characters)", len(text))
        message_boxes.information(
            self,
            "Drive report copied",
            "✓ The drive report is on the clipboard. Nothing has been sent.\n\n"
            "It says what each drive declared and what was measured on it, and "
            "holds no serial numbers, host names or home folders. To help us test "
            f"more drives, paste it into a new issue at {ISSUES_URL}\n\n"
            f"Every report bundle and {self_invocation()} --doctor carry the same "
            "report.",
        )
