# SPDX-License-Identifier: GPL-3.0-only
"""Help → *Report this drive*: the drive report, copied for the user to send (R137).

The owner, 2026-11-05: reports from drives other than ours should reach our
testing, *"we want to give them the choice"*. So nothing leaves the machine on
its own: this action copies the same text ``--doctor`` prints and every report
bundle carries (:mod:`platterpus.drive_report`), and says where to paste it.
The report holds no serial numbers, WWNs, host names or home folders.

**Since TASKS R315 it also charts the drive's read-speed cap.** The copied text
gains the drive-speed history, probe by probe (``drive_speed_chart.chart_text``),
and a window shows what was copied with the history drawn above it
(``ui/drive_report_dialog.py``), a reading window under the window rule (R348).

A mixin of the main window, like the other ``main_window_*`` concerns (KDD-19),
so its slot stays reachable as ``window._on_report_this_drive``. It reads the
in-memory drive profiles the window already holds and the drive-speed history,
a small local file of at most 200 lines: no disc read, nothing that could block
the GUI thread.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Final

from PySide6.QtGui import QGuiApplication

from platterpus import (
    __version__,
    drive_report,
    drive_setup_record,
    drive_speed_chart,
    paths,
)
from platterpus.build_info import self_invocation
from platterpus.ui.drive_report_dialog import DriveReportDialog
from platterpus.ui.main_window_shared import MainWindowShared

if TYPE_CHECKING:
    from PySide6.QtWidgets import QDialog

    from platterpus.drive_speed_compare import Probe

log = logging.getLogger(__name__)

#: Where a user posts a drive report: a new issue on the public repository.
ISSUES_URL: Final[str] = "https://github.com/rmccann-hub/Platterpus/issues/new"


class DriveReportMixin(MainWindowShared):
    """Copies the drive report to the clipboard and shows what was copied."""

    if TYPE_CHECKING:

        def _show_single_window(
            self, key: str, build: Callable[[], QDialog]
        ) -> QDialog: ...

    def _drive_report_text(self, history: tuple[list[Probe], str] | None = None) -> str:
        """The report over the drives this window has profiles for, then the
        drive-speed history it charts, probe by probe. ``history`` is the
        history as read, ``(probes, why none)``; read here when not given."""
        probes, why = history or drive_speed_chart.saved_probes(paths.LOG_DIR)
        report = drive_report.render(
            self._drive_profiles.all(),
            app_version=__version__,
            # Drive setup's kept raw records, named and located (KDD-53, R404):
            # a listing of the logs folder, as small a read as the history's.
            kept=drive_setup_record.kept_in_logs(),
        )
        return (
            f"{report}\nREAD-SPEED CAP, PROBE BY PROBE (charted in the window)\n"
            f"{drive_speed_chart.chart_text(probes, why)}\n"
        )

    def _on_report_this_drive(self) -> None:
        """Copy the report, then show what was copied, with the chart, and say
        where it can go."""
        probes, why = drive_speed_chart.saved_probes(paths.LOG_DIR)
        text = self._drive_report_text((probes, why))
        QGuiApplication.clipboard().setText(text)
        log.info("drive report copied to the clipboard (%d characters)", len(text))
        intro = (
            "✓ The drive report is on the clipboard. Nothing has been sent.\n\n"
            "It says what each drive declared and what was measured on it, and "
            "holds no serial numbers, host names or home folders. To help us test "
            f"more drives, paste it into a new issue at {ISSUES_URL}\n\n"
            f"Every report bundle and {self_invocation()} --doctor carry the same "
            "report; every test bundle carries the chart."
        )
        window = self._show_single_window(
            "drive report", lambda: DriveReportDialog(self, intro=intro)
        )
        if isinstance(window, DriveReportDialog):
            summary = drive_speed_chart.chart_text(probes, why).splitlines()[0]
            window.show_report(text, drive_speed_chart.chart_svg(probes, why), summary)
