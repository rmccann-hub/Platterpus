"""The UI conformance matrix: every rule, on every window, in every condition.

**Why this file is shaped like a matrix.** On 2026-09-23 a real-user report found
four UI defects in one sitting — a dialog cutting its own text off, status colours
below the contrast bar, a main window taller than a small screen, and dead menu
paths — and every one had the same root: *a rule was written into ONE window and
never applied to the rest.* Settings clamped itself to the screen; Drive Setup
refused to be shorter than its prose; thirteen other dialogs did neither. The
maintainer's question was the right one: *"anything you can do to fix this
globally?"* This is that. A rule lives here once and is applied to every window
under every condition, so it cannot be learned in one place again; and the window
list is derived from the source, so a new window is measured the day it lands.

**The three axes.**

* WINDOWS — every `CenteredDialog` subclass in `src/` (completeness is asserted
  against the source), the main window empty and with a disc loaded (long
  titles, long credits; :data:`DISC_LOADED`), and — since the 2026-10-05 audit —
  every message box and inline Qt dialog the app can show, built with its real
  worst-case text (`tests/test_ui_message_box_conformance.py`, whose populations
  are derived from the source the same way).
* CONDITIONS — :data:`CONDITIONS`: 14 standard screen shapes as the LOGICAL size
  the desktop reports (scaling is what makes a big panel a small screen), a dark
  theme, and a 150% text size, each where it can bite.
* RULES — :data:`RULES`, each a measurement of the rendered window, never of the
  source. Static source checks live in `tests/test_accessibility_standards.py`;
  this file is the half that renders.

**Why subprocesses.** The screen, the palette and the application font are fixed
when `QApplication` starts, and this suite's application is shared. Each
condition gets its own interpreter, all started at once. The offscreen plugin will
not move a window between screens (a `setScreen` found its second screen already
deleted), which is why it is one process per condition rather than one per run.

**Scope, stated so it is not silently narrower than it reads.** This line used
to say `QMessageBox` was NOT covered — "built inside methods, sized by Qt, short
text". The texts were not short: measured on 2026-10-05, the cyanrip offers, the
dependency summary and the script reference were each taller than common
screens, and the beta update prompt opened with its buttons below the edge. They
are measured now. Still NOT covered: Qt's own file dialog (usually the
desktop's), and tooltips.

**Every window is measured as production shows it**: the app-wide
`DialogCenterFilter` that `app.main` installs is installed here too, because it
is what fits and places every dialog that is not a `CenteredDialog`
(`test_the_matrix_installs_the_filter_app_main_installs`).
"""

from __future__ import annotations

import ast
import functools
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SRC: Path = REPO_ROOT / "src"

#: Every standard screen shape, as the LOGICAL size the desktop reports — scaling
#: is what makes a big panel a small screen, so a 1080p panel at 200% is 960 × 540
#: here. The maintainer's instruction, 2026-09-23: *"make sure rules for the
#: windows work across all standard window resolutions, I only gave you what I am
#: using."* The first version of this file measured two shapes; this is the set a
#: Linux desktop, a laptop and a handheld (Bazzite's other target) actually report.
#: All of them run in ONE interpreter — the offscreen plugin takes several screens
#: side by side — so the matrix costs one subprocess, not fourteen.
SCREENS: tuple[tuple[str, int, int], ...] = (
    ("steamdeck-150pct", 853, 533),  # 1280x800 at 150%
    ("1080p-200pct", 960, 540),  # the shape that reproduced the report
    ("netbook", 1024, 600),
    ("xga", 1024, 768),
    ("720p", 1280, 720),  # also 1080p at 150%, 1440p at 200%
    ("steamdeck", 1280, 800),  # also 2560x1600 at 200% (Legion Go)
    ("laptop-hd", 1366, 768),  # the most common laptop panel
    ("wxga-plus", 1440, 900),
    ("1080p-125pct", 1536, 864),
    ("hd-plus", 1600, 900),
    ("1080p", 1920, 1080),
    ("wuxga", 1920, 1200),
    ("1440p", 2560, 1440),
    ("4k", 3840, 2160),
)


#: The conditions each window is measured under: (id, screen, theme, text scale).
#: Every screen shape in the light theme at 100%; the dark theme where contrast is
#: decided (it does not depend on the screen, so two shapes suffice); and 150%
#: text — a common accessibility setting — on the six shortest screens, where a
#: bigger font is most likely to push text off or a window past the screen.
CONDITIONS: tuple[tuple[str, str, str, float], ...] = (
    *((name, name, "light", 1.0) for name, _w, _h in SCREENS),
    ("1080p-200pct-dark", "1080p-200pct", "dark", 1.0),
    ("1080p-dark", "1080p", "dark", 1.0),
    *(
        (f"{name}-text150", name, "light", 1.5)
        for name in (
            "steamdeck-150pct",
            "1080p-200pct",
            "netbook",
            "xga",
            "720p",
            "steamdeck",
        )
    ),
)

#: Every rule this matrix applies. A test below reads each by name, so a rule
#: added here without a test — or a test with no rule — fails the completeness
#: check rather than being silently skipped.
RULES: tuple[str, ...] = (
    "clipped_text",
    "window_fits_screen",
    "window_on_screen",
    "scrolls_only_when_capped",
    "tabs_sized_to_page",
    "text_contrast",
    "button_floor",
    "cut_off_labels",
    "cut_off_cells",
    "duplicate_shortcuts",
    "unnamed_inputs",
)

#: Breeze (light) and Breeze Dark (Plasma 6) — the KDE defaults on Bazzite — as
#: the palettes the matrix renders in. `ui/status_colours.py` is held to wider
#: background ranges than these; this is what a user actually gets.
PALETTES: dict[str, dict[str, str]] = {
    "light": {
        "Window": "#eff0f1",
        "WindowText": "#232629",
        "Base": "#fcfcfc",
        "AlternateBase": "#eff0f1",
        "Text": "#232629",
        "Button": "#fcfcfc",
        "ButtonText": "#232629",
        "Highlight": "#3daee9",
        "HighlightedText": "#fcfcfc",
        "Link": "#2980b9",
        "ToolTipBase": "#f7f7f7",
        "ToolTipText": "#232629",
    },
    "dark": {
        "Window": "#202326",
        "WindowText": "#fcfcfc",
        "Base": "#141618",
        "AlternateBase": "#1d1f22",
        "Text": "#fcfcfc",
        "Button": "#292c30",
        "ButtonText": "#fcfcfc",
        "Highlight": "#3daee9",
        "HighlightedText": "#fcfcfc",
        "Link": "#1d99f3",
        "ToolTipBase": "#292c30",
        "ToolTipText": "#fcfcfc",
    },
}

#: Qt's "no maximum" — a maximum below it is one somebody set.
_QWIDGETSIZE_MAX: int = 16777215

#: WCAG 2.2 AA, normal-size text.
AA_TEXT: float = 4.5
#: WCAG 2.5.8 target size, and the floor `CLAUDE.md` holds our own sizes to.
TARGET_FLOOR_PX: int = 24

#: A dialog class name must appear here to be measured — and every
#: `CenteredDialog` subclass in the source must appear here, or the completeness
#: test below fails. The factories themselves live in `_factories()`, which runs
#: inside the measuring subprocess.
MEASURED: frozenset[str] = frozenset(
    {
        "AboutDialog",
        "CleanUpDialog",
        "CoverViewer",
        "DiagnosticsDialog",
        "DriveReportDialog",
        "DriveSetupDialog",
        "FileViewerDialog",
        "FindReleaseDialog",
        "GettingStartedDialog",
        "HelpDialog",
        "HostSetupDialog",
        "ManualInstallDialog",
        "OldRipDialog",
        "PendingInstallsDialog",
        "ReleasePickerDialog",
        "RipperPickerDialog",
        "RunTestsDialog",
        "ScriptConsoleDialog",
        "SettingsDialog",
        "TagViewDialog",
        "UninstallDialog",
        "UnknownAlbumDialog",
        "UnsurePositionsDialog",
    }
)


def _factories() -> dict[str, object]:
    """One way to build each dialog with stand-in dependencies.

    Imported only inside the subprocess, because building a dialog needs a
    `QApplication` on the screen being measured. The stand-ins are the ones each
    dialog's own test file already uses, imported rather than copied, so a change
    to a constructor breaks one place.
    """
    from PySide6.QtWidgets import QWidget
    from test_ui_drive_setup_dialog import _EverythingBackend
    from test_ui_host_setup_dialog import _FakeHost
    from test_ui_main_window import _FakeMb as _NeverAsked
    from test_ui_manual_install_dialog import _absent_probe, _spec
    from test_ui_pending_installs_dialog import _item
    from test_ui_release_picker import _release

    from platterpus.adapters.accuraterip_db import AccurateRipHttpImpl
    from platterpus.adapters.ctdb_client import CtdbHttpImpl
    from platterpus.config import Config
    from platterpus.ui.clean_up_dialog import CleanUpDialog
    from platterpus.ui.cover_thumbnail import CoverViewer
    from platterpus.ui.dialogs.diagnostics_dialog import DiagnosticsDialog
    from platterpus.ui.dialogs.file_viewer import FileViewerDialog
    from platterpus.ui.dialogs.manual_install import ManualInstallDialog
    from platterpus.ui.dialogs.pending_installs import PendingInstallsDialog
    from platterpus.ui.dialogs.run_tests_dialog import RunTestsDialog
    from platterpus.ui.dialogs.script_console import ScriptConsoleDialog
    from platterpus.ui.dialogs.tag_view_dialog import TagViewDialog
    from platterpus.ui.drive_report_dialog import DriveReportDialog
    from platterpus.ui.drive_setup_dialog import DriveSetupDialog
    from platterpus.ui.find_release_dialog import FindReleaseDialog
    from platterpus.ui.getting_started_dialog import GettingStartedDialog
    from platterpus.ui.help_dialogs import AboutDialog, HelpDialog
    from platterpus.ui.host_setup_dialog import HostSetupDialog
    from platterpus.ui.old_rip_dialog import OldRipDialog
    from platterpus.ui.release_picker import ReleasePickerDialog
    from platterpus.ui.ripper_picker import RipperPickerDialog
    from platterpus.ui.settings_dialog import SettingsDialog
    from platterpus.ui.uninstall_dialog import UninstallDialog
    from platterpus.ui.unknown_album import UnknownAlbumDialog
    from platterpus.ui.unsure_positions_dialog import UnsurePositionsDialog

    text_file = Path(tempfile.mkdtemp()) / "viewed.txt"
    text_file.write_text("a line\n", encoding="utf-8")
    holder = QWidget()

    def cover_viewer() -> CoverViewer:
        """The cover window with a made-here square image, nobody's artwork."""
        from PySide6.QtGui import QColor, QImage

        image = QImage(500, 500, QImage.Format.Format_RGB32)
        image.fill(QColor(30, 90, 160))
        viewer = CoverViewer()
        viewer.set_cover(
            image,
            "✓ Front cover from the Cover Art Archive, MusicBrainz release "
            "11111111-2222-3333-4444-555555555555. At the rip it is embedded in "
            "each track and saved beside them.",
        )
        return viewer

    def clean_up() -> CleanUpDialog:
        """The clean-up window with one row of each kind, the notes at full length, and
        one row for each reason a thing is not offered."""
        from platterpus.old_files import (
            _MAYBE_YOURS,
            _MUSIC,
            FoundFiles,
            Group,
            LeftOut,
            OldFile,
        )

        reasons = (
            _MUSIC,
            "the test it belongs to is still running",
            "it changed 59 minutes ago, so it may be in use. Look again in an hour",
        )
        tests = Path.home() / "Downloads/output-platterpus/tests"
        dialog = CleanUpDialog(scan_on_open=False)
        dialog._on_scanned(
            FoundFiles(
                tuple(
                    OldFile(
                        tests / f"platterpustestsession{n}",
                        group,
                        3_400_000_000,
                        0.0,
                        suggested=group is not Group.CYANRIP_TESTS,
                        note=_MAYBE_YOURS if group is Group.CYANRIP_TESTS else "",
                    )
                    for n, group in enumerate(Group)
                ),
                tuple(
                    LeftOut(tests / f"platterpustestsession20261228t03000{n}z", why)
                    for n, why in enumerate(reasons)
                ),
            )
        )
        dialog._on_look_finished(None)
        return dialog

    def drive_report() -> DriveReportDialog:
        """The report window with a made-here history: a change across a restart."""
        from platterpus import drive_speed_chart
        from platterpus.drive_speed_compare import Probe
        from platterpus.drive_speed_state import SpeedCap

        probes = [
            Probe("start", f"2026-11-2{day}T08:00:00+00:00", 1, boot, "d", SpeedCap(kb))
            for day, boot, kb in ((4, "b1", 2470), (5, "b2", 7056))
        ]
        dialog = DriveReportDialog(
            None, intro="✓ The drive report is on the clipboard."
        )
        text = drive_speed_chart.chart_text(probes)
        dialog.show_report(
            text, drive_speed_chart.chart_svg(probes), text.splitlines()[0]
        )
        return dialog

    return {
        "AboutDialog": lambda: AboutDialog(),
        "DriveReportDialog": drive_report,
        "CleanUpDialog": clean_up,
        "CoverViewer": cover_viewer,
        "DiagnosticsDialog": lambda: DiagnosticsDialog(),
        "DriveSetupDialog": lambda: DriveSetupDialog(_EverythingBackend(), "/dev/sr0"),
        "FileViewerDialog": lambda: FileViewerDialog(
            text_file, reader=lambda _p: "a line"
        ),
        # No search is made, so no thread starts and no client is called.
        "FindReleaseDialog": lambda: FindReleaseDialog(
            _NeverAsked(), disc_id="d", disc_track_count=14, disc_toc=None
        ),
        "GettingStartedDialog": lambda: GettingStartedDialog(),
        "HelpDialog": lambda: HelpDialog(),
        "HostSetupDialog": lambda: HostSetupDialog(host_setup=_FakeHost(True)),
        "ManualInstallDialog": lambda: ManualInstallDialog(_spec(), _absent_probe()),
        # No folder chosen yet, as Tools opens it; the clients ask nothing until a check.
        "OldRipDialog": lambda: OldRipDialog(
            ctdb=CtdbHttpImpl(), accuraterip=AccurateRipHttpImpl()
        ),
        "PendingInstallsDialog": lambda: PendingInstallsDialog(
            [_item("picard"), _item("metaflac")]
        ),
        "ReleasePickerDialog": lambda: ReleasePickerDialog(
            [_release(), _release(mbid="second")]
        ),
        "RipperPickerDialog": lambda: RipperPickerDialog(),
        "RunTestsDialog": lambda: RunTestsDialog(
            None,
            config=Config(),
            start=lambda _choice: False,
            edit=lambda _choice: None,
        ),
        "ScriptConsoleDialog": lambda: ScriptConsoleDialog(holder),
        "SettingsDialog": lambda: SettingsDialog(Config()),
        # No files: no reading thread starts; the planned text a disc gives.
        "TagViewDialog": lambda: TagViewDialog(
            "Tags — Album (every track)",
            "Album, on every track:\n  ALBUM=Album\n  ALBUMARTIST=Artist\n\n"
            "Track 1:\n  TITLE=One\n  TRACKNUMBER=1",
            {},
            lambda _path: (),
        ),
        "UninstallDialog": lambda: UninstallDialog(
            build_engine=lambda: (None, None),  # type: ignore[arg-type,return-value]  # never called: no scan
            scan_on_open=False,
        ),
        "UnknownAlbumDialog": lambda: UnknownAlbumDialog(),
        # No report: the empty list, as Tools opens it with no rip this session.
        "UnsurePositionsDialog": lambda: UnsurePositionsDialog(None),
    }


#: The one font every measurement is taken in. **Named, never the machine's
#: default** (external review of 2026-10-27, item 3.1). `clipped_text` and
#: `cut_off_cells` compare a text's measured width with the room it is given, so
#: their verdict is a statement about the font as much as about the layout. The
#: matrix used to take whatever `QApplication` resolved "Sans Serif" to: DejaVu
#: Sans on CI's runner image, which passed, and Inter in a container that had
#: it, where three tests failed. Two machines, two verdicts, one layout — so the
#: font was an unrecorded input. DejaVu Sans is the one pinned because it is
#: what the suite had been measured against all along (CI installs it as
#: `fonts-dejavu-core`), it is the fontconfig fallback on most Linux desktops,
#: and it is one of the wider common sans faces, so a layout that holds in it
#: holds in the narrower ones.
MEASURE_FONT_FAMILY: str = "DejaVu Sans"
#: Qt's own default size under the offscreen platform (measured 2026-10-27,
#: PySide6 6.11: `QApplication([]).font()` is "Sans Serif" at 9 pt), so pinning
#: the family did not also move the size the matrix had always measured at. The
#: 150% conditions scale this number.
MEASURE_FONT_POINT_SIZE: float = 9.0


class MeasurementFontMissing(RuntimeError):
    """Qt could not give us the font the matrix measures in.

    Raised rather than measuring with whatever fontconfig substituted, because a
    substitute's widths would make every text-fit verdict silently about a
    different font — the defect this font pin exists to remove.
    """


def check_measurement_font(requested: str, resolved: str) -> None:
    """Refuse to measure when Qt resolved ``requested`` to some other family.

    A pure function of two names so the refusal can be tested without a font
    being missing on the machine running the test.
    """
    if resolved.casefold() != requested.casefold():
        raise MeasurementFontMissing(
            f"the UI conformance matrix measures text in {requested!r}, but Qt "
            f"resolved it to {resolved!r} — that font is not installed here. "
            f"Install it (Debian/Ubuntu: fonts-dejavu-core; Fedora: "
            f"dejavu-sans-fonts; Arch: ttf-dejavu) rather than measuring in a "
            f"substitute, whose widths would make clipped_text and cut_off_cells "
            f"report on a different font."
        )


def _measurement_font(text_scale: float) -> object:
    """The pinned font at this condition's scale, verified to be the real one.

    Returns a `QFont` (typed ``object`` like the rest of this file's Qt values,
    which are imported only inside the measuring subprocess).
    """
    from PySide6.QtGui import QFont, QFontInfo

    font = QFont(MEASURE_FONT_FAMILY)
    font.setPointSizeF(MEASURE_FONT_POINT_SIZE * text_scale)
    # Grey letter edges on every machine. Ubuntu 24.04 smooths them with red and blue
    # ones, so a pixel beside a letter was a shade off the palette there and four
    # colour checks failed on a move of the build machine alone (TASKS R450). A width
    # is the same either way.
    font.setStyleStrategy(QFont.StyleStrategy.NoSubpixelAntialias)
    # QFontInfo reports what the font database actually matched, which is the
    # family every width below is measured in; QFont.family() only echoes back
    # the name we asked for.
    check_measurement_font(MEASURE_FONT_FAMILY, QFontInfo(font).family())
    return font


def _apply_condition(app: object, theme: str, text_scale: float) -> None:
    """Style, palette and font for this process's condition."""
    from PySide6.QtGui import QColor, QPalette

    app.setStyle("Fusion")  # type: ignore[attr-defined]  # a QApplication
    palette = QPalette()
    for role, colour in PALETTES[theme].items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(colour))
    app.setPalette(palette)  # type: ignore[attr-defined]  # a QApplication
    # Always set, at 100% too: the default is the machine's, and the point of
    # MEASURE_FONT_FAMILY is that no condition measures in the machine's font.
    app.setFont(_measurement_font(text_scale))  # type: ignore[attr-defined]  # a QApplication


_COLOUR_IN_STYLE: re.Pattern[str] = re.compile(r"(?<![-\w])color:\s*(#[0-9a-fA-F]{6})")
_MNEMONIC: re.Pattern[str] = re.compile(r"&([^&\s])")


def _mnemonics(text: str) -> list[str]:
    """The Alt-letter a label claims — `&&` is a literal ampersand, not one."""
    return [m.group(1).casefold() for m in _MNEMONIC.finditer(text.replace("&&", ""))]


def _menu_groups(window: object) -> list[tuple[str, list[str]]]:
    """Each menu a person can open in ``window``, with the labels in it.

    **Submenus and context menus included (2026-09-27).** This used to read the
    menu bar's menus one level deep, which was every menu there was until Tools
    gained an *Advanced* submenu and the disc panel an album menu; a clash inside
    either would have passed. The walk is `conftest.window_menus`, the one the
    shortcut rule in `tests/test_accessibility_standards.py` also uses, so the
    two rules cannot disagree about which menus exist.
    """
    from conftest import window_menus

    groups: list[tuple[str, list[str]]] = []
    for where, menu in window_menus(window):
        labels = [a.text() for a in menu.actions() if a.text()]  # type: ignore[attr-defined]  # a QMenu
        groups.append((where, labels))
        if where.startswith("album menu"):
            menu.deleteLater()  # type: ignore[attr-defined]  # built for us; ours to free
    return groups


def _duplicate_mnemonics(
    groups: list[tuple[str, list[str]]],
) -> tuple[list[str], int]:
    """``(violations, letters examined)``: each Alt-letter claimed twice in a group."""
    violations: list[str] = []
    examined = 0
    for where, texts in groups:
        claims: dict[str, list[str]] = {}
        for text in texts:
            for letter in _mnemonics(text):
                examined += 1
                claims.setdefault(letter, []).append(text)
        for letter, owners in sorted(claims.items()):
            if len(owners) > 1:
                violations.append(f"{where}: Alt+{letter.upper()}: {owners}")
    return violations, examined


#: The two track-table columns whose 2026-08-05 design accepts a cut-off cell,
#: by index, with the name a report uses. Indices from `ui/track_table.py`.
TRACK_TABLE_DESIGNED_CUTS: dict[int, str] = {2: "Title", 3: "Artist"}


@dataclass(frozen=True)
class TrackTableDesign:
    """What `track_table_cut_by_design` compares: the table as shown, and the
    widths its own design (`track_table.designed_column_widths`) gives it."""

    sections: dict[int, int]  # every column's width as shown
    # Every column but Title as the design sizes it, for each width the table
    # may have had when the disc was loaded (see `_track_table_design`).
    designed: tuple[dict[int, int], ...]
    uncapped_artist: int  # what Artist would take with no ceiling
    viewport_width: int
    scrolls_sideways: bool


def track_table_cut_by_design(column: int, design: TrackTableDesign) -> bool:
    """Whether a cut-off cell in ``column`` is one the track table's design cuts.

    **What the design is** (`ui/track_table.py`, measured once per disc,
    2026-08-05): every column but Title and Artist is as wide as the widest text
    it can EVER hold, so nothing in it may be cut; Artist is as wide as its
    longest credit but never more than a share of what the fixed columns leave,
    "so a compilation with long artist credits cannot squeeze Title out", and
    the user can drag it wider; Title takes everything left. Rows are one line
    high and the widths do not move during a rip, which is the point of the
    design.

    **So two cuts are the design's, and only two:** an Artist credit longer
    than the share, while the column is at that share; and a Title longer than
    all the width left, while every other column is at its designed width and
    the table does not scroll sideways. Every other cut is a fault — a fixed
    column too narrow for its own text, Artist cut below its share, or a Title
    squeezed because another column took more than its design gives it (what
    happens when a disc is loaded before the table has a width: Artist took 761
    px of an 805-px window, measured 2026-10-05).
    """
    sections = design.sections
    matched = next(
        (
            widths
            for widths in design.designed
            if all(abs(sections.get(c, -1) - w) <= 1 for c, w in widths.items())
        ),
        None,
    )
    if matched is None:
        return False  # some column is not at its designed width
    if column == 3:  # Artist
        return design.uncapped_artist > matched[3]
    if column == 2:  # Title
        others = sum(width for c, width in sections.items() if c != 2)
        has_the_rest = sections[2] >= design.viewport_width - others - 1
        return has_the_rest and not design.scrolls_sideways
    return False


def _track_table_design(view: object) -> TrackTableDesign:
    """Read a shown track table, and its own design for the width it had.

    The design measures once, when the disc is loaded, and the vertical scroll
    bar can appear after that as the rows fill the table, taking its width from
    the viewport. So the design is computed for both widths the viewport can
    have had then: as it is, and, while the bar shows, as wide again as the bar.
    """
    from PySide6.QtGui import QFontMetrics

    from platterpus.ui.track_table import artist_column_width, designed_column_widths

    header = view.horizontalHeader()  # type: ignore[attr-defined]  # a QTableView
    model = view.model()  # type: ignore[attr-defined]  # a QTableView
    measure = QFontMetrics(view.font()).horizontalAdvance  # type: ignore[attr-defined]  # a QTableView
    viewport = view.viewport().width()  # type: ignore[attr-defined]  # a QTableView
    bar = view.verticalScrollBar()  # type: ignore[attr-defined]  # a QTableView
    widths = [viewport, viewport + bar.width()] if bar.isVisible() else [viewport]
    credits = model.artist_credits()
    return TrackTableDesign(
        sections={c: header.sectionSize(c) for c in range(header.count())},
        designed=tuple(designed_column_widths(measure, credits, w) for w in widths),
        uncapped_artist=artist_column_width(measure, credits, 0),
        viewport_width=viewport,
        scrolls_sideways=view.horizontalScrollBar().maximum() > 0,  # type: ignore[attr-defined]  # a QTableView
    )


def _measure_one(window: object) -> dict[str, object]:
    """Show one window and apply every rule to what was rendered."""
    from PySide6.QtCore import QPoint, QRect, Qt
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import (
        QAbstractButton,
        QAbstractItemView,
        QAbstractScrollArea,
        QAbstractSpinBox,
        QApplication,
        QComboBox,
        QLabel,
        QLineEdit,
        QMainWindow,
        QPlainTextEdit,
        QPushButton,
        QScrollArea,
        QStyle,
        QTableView,
        QTabWidget,
        QTextEdit,
        QToolButton,
    )

    from platterpus.ui.dialogs.centering import CenteredDialog
    from platterpus.ui.dialogs.fit_scroll_area import (
        SIDE_MARGIN_PX,
        WIDEN_LIMIT_PROPERTY,
        FitScrollArea,
    )
    from platterpus.ui.dialogs.message_box_fit import SCROLL_AREA_NAME
    from platterpus.ui.status_colours import contrast_ratio
    from platterpus.ui.track_table import TrackTableModel

    app = QApplication.instance()
    assert app is not None
    window.show()  # type: ignore[attr-defined]  # every factory returns a window
    for _ in range(5):
        app.processEvents()
    w = window  # a QWidget; the ignores below are for this `object` parameter
    avail = w.screen().availableGeometry()  # type: ignore[attr-defined]  # a QWidget
    violations: dict[str, list[str]] = {rule: [] for rule in RULES}
    examined: dict[str, int] = {rule: 0 for rule in RULES}

    def shown(widget: object) -> bool:
        return bool(widget.isVisibleTo(w))  # type: ignore[attr-defined]  # a QWidget

    # clipped_text — a wrapped label shorter than its own text needs at its width.
    # A function, because it runs again on every tab page (`on_every_tab` below).
    def check_clipped(where: str) -> None:
        for label in w.findChildren(QLabel):  # type: ignore[attr-defined]  # a QWidget
            if not (label.wordWrap() and shown(label) and label.text()):
                continue
            examined["clipped_text"] += 1
            need = label.heightForWidth(label.width())
            if label.height() < need:
                violations["clipped_text"].append(
                    f"{label.height()}px of {need}px{where}: {label.text()[:60]!r}"
                )

    check_clipped("")

    # window_fits_screen — a window larger than the screen hides its buttons.
    examined["window_fits_screen"] += 1
    if w.width() > avail.width() or w.height() > avail.height():  # type: ignore[attr-defined]  # a QWidget
        violations["window_fits_screen"].append(
            f"{w.width()}x{w.height()} on {avail.width()}x{avail.height()}"  # type: ignore[attr-defined]  # a QWidget
        )

    # window_on_screen — a window that FITS but is PLACED partly off the screen
    # hides its buttons just the same. Found 2026-10-05: message boxes were
    # centred while still Qt's 640-wide placeholder and then grew downward, so a
    # 480 x 420 beta prompt on a 540-px screen opened with Yes and No below the
    # edge. Vertically it is measured on the window's own rectangle (its content
    # and buttons): that is the axis the defect above was on.
    #
    # Sideways, on the FRAME, and with room for `SIDE_MARGIN_PX` on each side
    # (KDD-41, 2026-10-05). This rule used to tolerate the frame's side border
    # off the screen, because the fit kept a chosen width up to the whole
    # screen and Qt makes a message box with a long title that wide on any
    # screen up to 1024 px; the release picker on a 1280 x 800 panel at 150 %
    # was one. The ruling was that a fitted window keeps a small margin on each
    # side, so a window wider than the screen less those two margins — one that
    # touches both edges, or would if centred — is a violation, and so is any
    # part of the frame past either edge.
    examined["window_on_screen"] += 1
    g = w.geometry()  # type: ignore[attr-defined]  # a QWidget
    frame = w.frameGeometry()  # type: ignore[attr-defined]  # a QWidget
    vertically = avail.top() <= g.top() and g.bottom() <= avail.bottom()
    sideways = avail.left() <= frame.left() and frame.right() <= avail.right()
    room = g.width() <= avail.width() - 2 * SIDE_MARGIN_PX
    if not (vertically and sideways and room):
        place = (
            f"{g.width()}x{g.height()} at ({g.x()},{g.y()}), frame "
            f"{frame.width()} wide at x={frame.x()}, on "
            f"{avail.width()}x{avail.height()}"
        )
        violations["window_on_screen"].append(
            place if room else f"{place}: no room for {SIDE_MARGIN_PX}px each side"
        )

    # scrolls_only_when_capped — a body that scrolls although the window had room.
    # The message-box text area (`message_box_fit`) is held to the same rule: it
    # exists only when no width could fit the text, so it must sit in a box that
    # is already as tall as the screen allows.
    #
    # **And at the WIDTH the fit may widen to** (the owner, 2026-11-30: *"the tools
    # setup and advanced start short and i need to resize again"*). Until then a
    # window at the height cap was allowed to scroll, at whatever width it had
    # chosen, so Run tests at 150% text hid 274 px of its page on a 1080p screen
    # with 1,100 px of the screen empty beside it, and this rule passed it. Now a
    # scrolling body in a capped window is tried at the widest the fit would have
    # gone (`WIDEN_LIMIT_PROPERTY`); if it would show everything there, the fit
    # should have widened it, and that is a violation. The message-box area stays
    # height-only: `message_box_fit` has already tried every width.
    cap = avail.height() - CenteredDialog.SCREEN_MARGIN_PX

    def hidden_at(width: int) -> int:
        """How much a fitted body hides with the window ``width`` px wide."""
        height = w.height()  # type: ignore[attr-defined]  # a QWidget
        w.resize(width, height)  # type: ignore[attr-defined]  # a QWidget
        w.layout().activate()  # type: ignore[attr-defined]  # a QWidget
        return max((a.unmet_height() for a in w.findChildren(FitScrollArea)), default=0)  # type: ignore[attr-defined]  # a QWidget

    def check_scrolling(where: str) -> None:
        capped = w.height() >= cap - 1  # type: ignore[attr-defined]  # a QWidget
        message_areas = w.findChildren(QScrollArea, SCROLL_AREA_NAME)  # type: ignore[attr-defined]  # a QWidget
        for area in [*w.findChildren(FitScrollArea), *message_areas]:  # type: ignore[attr-defined]  # a QWidget
            if not shown(area):
                continue
            examined["scrolls_only_when_capped"] += 1
            bar = area.verticalScrollBar()
            scrolls = bar.maximum() - bar.minimum()  # read before any probe resizes
            if scrolls <= 0:
                continue
            if not capped:
                violations["scrolls_only_when_capped"].append(
                    f"{area.accessibleName()!r} scrolls {scrolls}px{where} "
                    f"in a {w.height()}px window that could grow to {cap}px"  # type: ignore[attr-defined]  # a QWidget
                )
                continue
            limit = w.property(WIDEN_LIMIT_PROPERTY)  # type: ignore[attr-defined]  # a QWidget
            width = w.width()  # type: ignore[attr-defined]  # a QWidget
            if not isinstance(area, FitScrollArea) or not limit or width >= limit:
                continue
            fits_wider = hidden_at(int(limit)) == 0
            hidden_at(width)  # put the window back as it was measured
            if fits_wider:
                violations["scrolls_only_when_capped"].append(
                    f"{area.accessibleName()!r} scrolls {scrolls}px{where} "
                    f"in a {width}px-wide window that shows all of it at {limit}px"
                )

    check_scrolling("")

    # text_contrast — measured from the colours actually applied, not the source.
    for widget in [*w.findChildren(QLabel), *w.findChildren(QAbstractButton)]:  # type: ignore[attr-defined]  # a QWidget
        text = widget.text()
        if not (text and shown(widget) and widget.isEnabled()):
            continue
        if isinstance(widget, QLabel) and ("<" in text and ">" in text):
            continue  # rich text carries its own colours; not measurable here
        own = _COLOUR_IN_STYLE.search(widget.styleSheet())
        palette = widget.palette()
        fg = (
            own.group(1)
            if own
            else palette.color(
                QPalette.ColorGroup.Active, widget.foregroundRole()
            ).name()
        )
        bg = palette.color(QPalette.ColorGroup.Active, widget.backgroundRole()).name()
        examined["text_contrast"] += 1
        ratio = contrast_ratio(fg, bg)
        if ratio < AA_TEXT:
            violations["text_contrast"].append(
                f"{ratio:.2f}:1 {fg} on {bg}: {type(widget).__name__} {text[:40]!r}"
            )

    # button_floor — a button smaller than it should be. Two ways to get there,
    # and neither is WCAG's user-agent exception (2.5.8: a size "determined by
    # the user agent and not modified by the author" is exempt — the platform
    # style's own button height is not ours to police): a size WE set below the
    # 24 px floor, or a layout that squeezed a button below the height its own
    # style asked for.
    for button in [*w.findChildren(QPushButton), *w.findChildren(QToolButton)]:  # type: ignore[attr-defined]  # a QWidget
        if not shown(button):
            continue
        examined["button_floor"] += 1
        authored = (
            button.maximumHeight() < _QWIDGETSIZE_MAX or button.minimumHeight() > 0
        )
        if authored and button.height() < TARGET_FLOOR_PX:
            violations["button_floor"].append(
                f"{button.height()}px, a size we set: {button.text()!r}"
            )
        elif button.height() < button.sizeHint().height():
            violations["button_floor"].append(
                f"squeezed to {button.height()}px of the style's "
                f"{button.sizeHint().height()}px: {button.text()!r}"
            )

    # cut_off_labels — a one-line label or a button whose text does not fit;
    # and any label or button running past the right edge of a scroll area that
    # cannot scroll sideways. That second half was added 2026-10-05, when a
    # revert probe showed the first could not see it: an unwrapped paragraph
    # inside a `FitScrollArea` widens the body, so the label has its full width
    # and the VIEWPORT cuts the text off instead — the install dialog's tool
    # description, ending mid-sentence, passed every rule.
    def sideways_clip(widget: object) -> object | None:
        """The viewport of the nearest scroll area with no horizontal bar."""
        parent = widget.parentWidget()  # type: ignore[attr-defined]  # a QWidget
        while parent is not None and parent is not w:
            if isinstance(parent, QAbstractScrollArea):
                off = Qt.ScrollBarPolicy.ScrollBarAlwaysOff
                return (
                    parent.viewport()
                    if parent.horizontalScrollBarPolicy() == off
                    else None
                )
            parent = parent.parentWidget()
        return None

    for widget in [*w.findChildren(QAbstractButton), *w.findChildren(QLabel)]:  # type: ignore[attr-defined]  # a QWidget
        text = widget.text()
        if not (text and shown(widget)):
            continue
        viewport = sideways_clip(widget)
        if viewport is not None:
            examined["cut_off_labels"] += 1
            right = widget.mapTo(viewport, QPoint(widget.width(), 0)).x()
            if right > viewport.width() + 1:  # type: ignore[attr-defined]  # a QWidget
                violations["cut_off_labels"].append(
                    f"runs {right - viewport.width()}px past its scroll area: "  # type: ignore[attr-defined]  # a QWidget
                    f"{type(widget).__name__} {text[:50]!r}"
                )
        if isinstance(widget, QLabel) and (widget.wordWrap() or "<" in text):
            continue
        examined["cut_off_labels"] += 1
        if widget.width() + 1 < widget.sizeHint().width():
            violations["cut_off_labels"].append(
                f"{widget.width()}px of {widget.sizeHint().width()}px: "
                f"{type(widget).__name__} {text[:50]!r}"
            )

    # cut_off_cells — a table cell, in view, whose text does not fit it. Added
    # 2026-10-05: with real releases the MusicBrainz picker squeezed Title and
    # Artist to three characters ("Lift Y…"), and no rule looked inside a table.
    # Measured with the view's own font and wrap setting against the cell's
    # rectangle less the style's text margin; a cell with a check box or an icon
    # is skipped, because part of its width is not text.
    #
    # THE TRACK TABLE is held to its own design, not exempted from the rule
    # (2026-10-05, C6): see `track_table_cut_by_design`. A cut it allows is not
    # dropped silently; it is recorded in the report as `track_cuts_by_design`,
    # and a test requires the population to produce them and every other
    # track-table cell — the columns sized to the widest text they can hold —
    # to be examined and to fit (`track_strict_cells`).
    track_cuts_by_design: list[str] = []
    track_strict_cells = 0
    for view in w.findChildren(QTableView):  # type: ignore[attr-defined]  # a QWidget
        model = view.model()
        if not shown(view) or model is None:
            continue
        design = (
            _track_table_design(view) if isinstance(model, TrackTableModel) else None
        )
        metrics = view.fontMetrics()
        margin = 2 * (
            view.style().pixelMetric(
                QStyle.PixelMetric.PM_FocusFrameHMargin, None, view
            )
            + 1
        )
        wrap = Qt.TextFlag.TextWordWrap if view.wordWrap() else Qt.TextFlag(0)
        in_view = view.viewport().rect()
        for row in range(model.rowCount()):
            for column in range(model.columnCount()):
                index = model.index(row, column)
                text = model.data(index, Qt.ItemDataRole.DisplayRole)
                rect = view.visualRect(index)
                if (
                    not text
                    or not rect.intersects(in_view)
                    or model.data(index, Qt.ItemDataRole.CheckStateRole) is not None
                    or model.data(index, Qt.ItemDataRole.DecorationRole) is not None
                ):
                    continue
                examined["cut_off_cells"] += 1
                if design is not None and column not in TRACK_TABLE_DESIGNED_CUTS:
                    track_strict_cells += 1
                room = rect.width() - margin
                need = metrics.boundingRect(
                    QRect(0, 0, max(room, 1), 100_000), int(wrap), str(text)
                )
                if need.width() <= room + 1 and need.height() <= rect.height():
                    continue
                if design is not None and track_table_cut_by_design(column, design):
                    track_cuts_by_design.append(
                        f"{TRACK_TABLE_DESIGNED_CUTS[column]} {room}px: "
                        f"{str(text)[:40]!r}"
                    )
                    continue
                violations["cut_off_cells"].append(
                    f"{room}x{rect.height()}px cell needs "
                    f"{need.width()}x{need.height()}px: {str(text)[:40]!r}"
                )

    # duplicate_shortcuts — two controls in one window claiming the same Alt-key.
    sources: list[str] = [
        b.text()
        for b in w.findChildren(QAbstractButton)
        if shown(b) and b.isEnabled()  # type: ignore[attr-defined]  # a QWidget
    ]
    sources += [
        lab.text()
        for lab in w.findChildren(QLabel)
        if shown(lab) and lab.buddy() is not None  # type: ignore[attr-defined]  # a QWidget
    ]
    if isinstance(w, QMainWindow):
        # The menu bar's titles share the window's Alt-keys.
        sources += [a.text() for a in w.menuBar().actions()]
    # Each menu is its own group — every submenu at any depth, and the album's
    # right-click menu — because a letter only has to be unique among the items
    # of the menu that is open.
    groups: list[tuple[str, list[str]]] = [("window", sources), *_menu_groups(w)]
    found, letters = _duplicate_mnemonics(groups)
    examined["duplicate_shortcuts"] += letters
    violations["duplicate_shortcuts"] += found

    # unnamed_inputs — a field a screen reader would announce as nothing.
    buddies = {
        id(lab.buddy())
        for lab in w.findChildren(QLabel)
        if lab.buddy() is not None  # type: ignore[attr-defined]  # a QWidget
    }
    for kind in (
        QLineEdit,
        QAbstractSpinBox,
        QComboBox,
        QPlainTextEdit,
        QTextEdit,
        QAbstractItemView,
    ):
        for field in w.findChildren(kind):  # type: ignore[attr-defined]  # a QWidget
            if not shown(field):
                continue
            parent = field.parentWidget()
            if isinstance(parent, (QComboBox, QAbstractSpinBox, QAbstractItemView)):
                # Part of a named control: the editor inside a combo or spin box,
                # or a table's header, which assistive tech reads as the table's
                # own column headings.
                continue
            examined["unnamed_inputs"] += 1
            if not field.accessibleName() and id(field) not in buddies:
                violations["unnamed_inputs"].append(
                    f"{type(field).__name__} {field.objectName()!r} has no accessible "
                    "name and no labelling buddy"
                )

    # tabs_sized_to_page — a tab widget that asks for room for a page NOT in view.
    # Qt's `QTabWidget` asks for its TALLEST page, shown or not; Run tests opened
    # on its first page 1,045 px tall because its Combination page needed that
    # much, over a 1,100 px screen's cap, and scrolled (the owner, 2026-11-30;
    # `ui/dialogs/current_page_tabs.py`). The tabs' own answer is compared with
    # what the page in view needs, plus the bar and frame around it as rendered.
    def check_tabs(where: str) -> None:
        for tabs in w.findChildren(QTabWidget):  # type: ignore[attr-defined]  # a QWidget
            page = tabs.currentWidget()
            if page is None or not shown(tabs):
                continue
            examined["tabs_sized_to_page"] += 1
            chrome = tabs.height() - page.height()
            if tabs.hasHeightForWidth() and page.hasHeightForWidth():
                asks = tabs.heightForWidth(tabs.width())
                needs = page.heightForWidth(page.width())
            else:
                asks = tabs.sizeHint().height()
                needs = page.sizeHint().height()
            # 8 px of slack: a document-mode tab bar (the rip pane's) renders 4 px
            # off its own hint. The defect this rule exists for is 50 px and up
            # (the rip pane's Details tab, 229 px for 179; Run tests, 1,045 for 845).
            if asks > needs + chrome + 8:
                violations["tabs_sized_to_page"].append(
                    f"tab {tabs.currentIndex()} {tabs.tabText(tabs.currentIndex())!r}"
                    f"{where} asks {asks}px for a page that needs {needs + chrome}px"
                )

    check_tabs("")

    # EVERY TAB, not only the one a window opens on. The matrix used to measure
    # each window as it first showed, so a page behind a tab was never looked at:
    # a page that clipped, scrolled for nothing, or was squeezed below its text
    # passed for as long as it was not the first tab. Each tab is chosen as a user
    # would choose it, the window given its event-loop turns, and the rules that
    # depend on the page in view applied again.
    for tabs in w.findChildren(QTabWidget):  # type: ignore[attr-defined]  # a QWidget
        if not shown(tabs):
            continue
        opened_on = tabs.currentIndex()
        for index in range(tabs.count()):
            if index == opened_on or not tabs.isTabEnabled(index):
                continue
            tabs.setCurrentIndex(index)
            for _ in range(3):
                app.processEvents()
            where = f" (on tab {tabs.tabText(index)!r})"
            check_clipped(where)
            check_scrolling(where)
            check_tabs(where)
        tabs.setCurrentIndex(opened_on)
        for _ in range(3):
            app.processEvents()

    report: dict[str, object] = {
        "size": [w.width(), w.height()],  # type: ignore[attr-defined]  # a QWidget
        "avail": [avail.width(), avail.height()],
        "violations": violations,
        "examined": examined,
        "track_cuts_by_design": track_cuts_by_design,
        "track_strict_cells": track_strict_cells,
    }
    w.close()  # type: ignore[attr-defined]  # a QWidget
    return report


def _main_window() -> object:
    """The main window, built with the same stand-ins its own tests use."""
    from test_ui_main_window import _FakeBackend, _FakeMb

    from platterpus.adapters.metaflac import MetaflacAdapter
    from platterpus.config import Config
    from platterpus.deps.manager import DependencyManager
    from platterpus.ui.main_window import MainWindow

    # Built as an install that has ALREADY answered its first-run questions. The
    # first version built a fresh `Config()`, so showing the window fired the
    # one-time "Set up Platterpus?" question — a static `QMessageBox.question`,
    # which waits forever for a click on an offscreen screen, and hung the whole
    # measurement past its 240 s budget. The layout under test is the everyday
    # window, not the first-run prompt.
    answered = Config(
        host_setup_prompted=True,
        drive_setup_prompted=True,
        appimage_integration_prompted=True,
    )
    return MainWindow(
        config=answered,
        backend=_FakeBackend(),
        mb_client=_FakeMb(),
        metaflac=MetaflacAdapter(),
        dependency_manager=DependencyManager(specs=[]),
        save_config=lambda _cfg: None,
    )


def _measure_all() -> dict[str, object]:
    """Subprocess entry: every window, in this process's one condition.

    **The cyclic collector is off for the whole run**, for the reason
    `tests/conftest.py::_cyclic_gc_paused_during_each_test` gives: a collection
    that starts while the main windows' worker threads are churning Qt objects
    under the offscreen platform is a hard crash. Every pytest test has that
    guard; this subprocess, which builds five main windows and hundreds of
    dialogs, never did. It surfaced on 2026-10-05 as a deterministic SIGSEGV
    after a change that only added Python wrappers for scroll-area viewports —
    an allocation pattern, not a bug, moved a collection onto the bad moment.
    The process exits as soon as it has printed, so nothing needs collecting.
    """
    import gc

    gc.disable()
    from conftest import stop_window_threads
    from PySide6.QtWidgets import QApplication
    from test_ui_message_box_conformance import measure_message_boxes

    from platterpus.ui.dialogs.auto_center import DialogCenterFilter

    app = QApplication([])
    _apply_condition(
        app,
        os.environ.get("PLATTERPUS_UI_THEME", "light"),
        float(os.environ.get("PLATTERPUS_UI_TEXT_SCALE", "1.0")),
    )
    # As `app.main` does: every dialog that is not a `CenteredDialog` is fitted
    # and placed by this filter, so a matrix without it measures a different app.
    centring = DialogCenterFilter(app)
    app.installEventFilter(centring)
    results: dict[str, object] = {}
    for name, make in _factories().items():
        results[name] = _measure_one(make())  # type: ignore[operator]  # factories are callables
    window = _main_window()
    results["MainWindow"] = _measure_one(window)
    stop_window_threads(window)
    results.update(_measure_long_picker())
    results.update(_measure_states())
    results.update(_measure_every_real_spec())
    results.update(_measure_real_cyanrip_windows())
    results.update(_measure_real_releases())
    results.update(_measure_disc_loaded())
    results.update(measure_message_boxes(_measure_one, _main_window))
    return results


def _measure_real_releases() -> dict[str, object]:
    """The release picker with releases as long as MusicBrainz's real ones.

    Its factory uses `_release()` stand-ins — "Album" by "Artist", no label, no
    notes — and with those it always fitted. With a two-label credit and a
    disambiguation note, the columns sized to their content took the width and
    Title and Artist were squeezed to three characters (audit, 2026-10-05).
    """
    from test_ui_release_picker import _release

    from platterpus.ui.release_picker import ReleasePickerDialog

    skinny = "Lift Your Skinny Fists Like Antennas to Heaven"
    gybe = "Godspeed You! Black Emperor"
    releases = [
        _release("a", skinny, gybe, "2000-10-09", "CA", 4, "Constellation", "CST012"),
        _release(
            "b",
            skinny,
            gybe,
            "2000-10-09",
            "XE",
            4,
            "Kranky",
            "KRANK043",
            disambiguation="European edition with alternate artwork",
        ),
        _release(
            "c",
            skinny,
            gybe,
            "2021",
            "JP",
            4,
            "Constellation / Daymare Recordings",
            "DYMC-1234",
            medium="SHM-CD",
            disambiguation="Japanese reissue, remastered, with obi",
        ),
        _release(
            "d",
            "The Rise and Fall of Ziggy Stardust and the Spiders From Mars "
            "(2012 Remastered Version)",
            "David Bowie",
            "2012-06-04",
            "GB",
            11,
            "EMI",
            "5099946362622",
            disambiguation="40th anniversary edition",
        ),
    ]
    return {
        "ReleasePickerDialog[real-length releases]": _measure_one(
            ReleasePickerDialog(releases)
        )
    }


#: The main window with a disc loaded, by key: one disc whose TITLES are as long
#: as real ones get, one whose ARTIST credits are. Track titles and credits are
#: facts, not creative text; no other text from either release is used.
DISC_LOADED: tuple[str, ...] = (
    "MainWindow[disc: long titles]",
    "MainWindow[disc: long artist credits]",
)

#: Sufjan Stevens, *Illinois* (2005): among the longest track titles on a
#: commercial CD; the second is 288 characters, longer than any track table
#: row is wide on any screen the matrix measures.
_LONG_TITLES: tuple[str, ...] = (
    "Concerning the UFO Sighting Near Highland, Illinois",
    "The Black Hawk War, or, How to Demolish an Entire Civilization and Still "
    "Feel Good About Yourself in the Morning, or, We Apologize for the "
    "Inconvenience but You're Going to Have to Leave Now, or, \"I Have Fought "
    'the Big Knives and Will Continue to Fight Them Until They Are Off Our Lands!"',
    "Come On! Feel the Illinoise! Part I: The World's Columbian Exposition – "
    "Part II: Carl Sandburg Visits Me in a Dream",
    "John Wayne Gacy, Jr.",
    "A Short Reprise for Mary Todd, Who Went Insane, but for Very Good Reasons",
    "To the Workers of the Rock River Valley Region, I Have an Idea Concerning "
    "Your Predicament",
    "They Are Night Zombies!! They Are Neighbors!! They Have Come Back from the "
    "Dead!! Ahhhh!",
    "Chicago",
)

#: A classical compilation's per-track credits, composer then performers, the
#: shape MusicBrainz gives them: the longest artist credits a CD commonly has.
_LONG_CREDITS: tuple[tuple[str, str], ...] = (
    (
        "Symphony No. 5 in C minor, Op. 67: I. Allegro con brio",
        "Ludwig van Beethoven; Wiener Philharmoniker, Carlos Kleiber",
    ),
    (
        "Serenade No. 13 in G major, K. 525 “Eine kleine Nachtmusik”: I. Allegro",
        "Wolfgang Amadeus Mozart; Academy of St Martin in the Fields, "
        "Sir Neville Marriner",
    ),
    (
        "Symphony No. 9 in E minor, Op. 95 “From the New World”: IV. Allegro con fuoco",
        "Antonín Dvořák; New York Philharmonic, Leonard Bernstein",
    ),
    (
        "Brandenburg Concerto No. 3 in G major, BWV 1048: I. Allegro",
        "Johann Sebastian Bach; Berliner Philharmoniker, Herbert von Karajan",
    ),
)


def _measure_disc_loaded() -> dict[str, object]:
    """The main window's track table with a disc in it.

    Every other main window the matrix measures has no disc, so `cut_off_cells`
    examined none of the track table's cells (audit, 2026-10-05). The release
    goes in through `TrackTable.set_release`, the path a MusicBrainz answer
    takes, so the column widths are the ones that path measures.
    """
    from conftest import stop_window_threads
    from PySide6.QtWidgets import QApplication

    from platterpus.adapters.musicbrainz_client import (
        ReleaseDetail,
        ReleaseSummary,
        TrackSummary,
    )

    discs: dict[str, tuple[str, str, tuple[TrackSummary, ...]]] = {
        DISC_LOADED[0]: (
            "Illinois",
            "Sufjan Stevens",
            tuple(
                TrackSummary(n, title, "Sufjan Stevens", 245_000 + n * 1_000)
                for n, title in enumerate(_LONG_TITLES, start=1)
            ),
        ),
        DISC_LOADED[1]: (
            "Classical Favourites",
            "Various Artists",
            tuple(
                TrackSummary(n, title, credit, 480_000 + n * 1_000)
                for n, (title, credit) in enumerate(_LONG_CREDITS, start=1)
            ),
        ),
    }
    app = QApplication.instance()
    assert app is not None
    measured: dict[str, object] = {}
    for key, (album, artist, tracks) in discs.items():
        window = _main_window()
        # Shown and laid out FIRST, as in the app, where a release arrives in a
        # window already on screen. Loaded into a window not yet shown, the
        # table measures its columns against a viewport with no width yet, finds
        # no ceiling for Artist (`artist_column_width`'s "not laid out" case)
        # and gave a credit 761 px of an 805-px window — a state the app does not
        # reach, measured once and then avoided here.
        window.show()  # type: ignore[attr-defined]  # a MainWindow
        for _ in range(5):
            app.processEvents()
        summary = ReleaseSummary(
            mbid=f"disc-{len(measured)}",
            title=album,
            artist_credit=artist,
            track_count=len(tracks),
        )
        table = window._track_table  # type: ignore[attr-defined]  # a MainWindow
        table.set_release(ReleaseDetail(summary, tracks))
        # Two statuses on screen, so the Status column — sized to the widest
        # status it can show — is measured holding text, not empty.
        table.mark_track_done(1)
        table.mark_track_ripping(2)
        measured[key] = _measure_one(window)
        stop_window_threads(window)
    return measured


#: Two cyanrip windows measured with what they really say, by key.
REAL_CYANRIP_WINDOWS: tuple[str, ...] = (
    "HostSetupDialog[Updating cyanrip]",
    # Setup & Updates was measured here until TASKS R348 retired it; About now
    # carries its status lines, so About is measured with them, from the window.
    "AboutDialog[real pins, every check section]",
)


def _measure_real_cyanrip_windows() -> dict[str, object]:
    """The cyanrip upgrade wizard and About, built by the real code.

    The factories build both from stand-ins — the setup wizard's own first-run
    copy, and About with no window behind it, so no Setup section — so
    neither was ever measured saying what a user reads when a cyanrip build is
    installed or offered (audit, 2026-10-05, on the maintainer's *"odd cyanrip
    upgrades"*). The wizard is opened through `_begin_ripper_install`, the path
    the update offer and the build picker use, with its installer replaced by a
    stand-in that does nothing, so nothing is built; About through the window's
    Help → About Platterpus, with the real pins and a dependency report carrying
    every section the check can report in its Setup section (Setup & Updates'
    status lines until TASKS R348).
    """
    from unittest import mock

    from conftest import stop_window_threads
    from test_ui_host_setup_dialog import _FakeHost
    from test_ui_message_box_conformance import _dependency_report_with_every_section

    import platterpus.deps.host_setup as host_setup
    from platterpus.deps import fork_source

    measured: dict[str, object] = {}
    window = _main_window()

    def measure_the_wizard(_self: object, build: object) -> None:
        # The wizard starts its run on the first event-loop turn after it is
        # shown (`start_immediately`), and the stand-in host finishes at once,
        # so the status line changes to the longer "did not complete" text while
        # the window is being measured. Measured mid-change, a run could catch
        # the new text before the layout had grown the label for it: CI's py3.11
        # leg read 14px of 56px on #406 (2026-10-28), one line of four. So the
        # run is let finish first, and the window measured once it has settled.
        from PySide6.QtWidgets import QApplication

        dialog = build()  # type: ignore[operator]  # the wizard factory
        dialog.show()
        app = QApplication.instance()
        assert app is not None
        # Waited on the final text, not on `_thread`: the thread is also None
        # BEFORE the run starts, which is the state a first try of this loop
        # stopped at, measuring an empty status line.
        deadline = time.monotonic() + 10.0
        while (
            "did not complete" not in dialog._status_label.text()
            and time.monotonic() < deadline
        ):
            app.processEvents()
        assert "did not complete" in dialog._status_label.text(), (
            f"the wizard's stand-in run never finished: {dialog._status_label.text()!r}"
        )
        assert dialog._thread is None
        measured[REAL_CYANRIP_WINDOWS[0]] = _measure_one(dialog)

    with (
        mock.patch.object(host_setup, "HostSetup", lambda **_kw: _FakeHost(False)),
        mock.patch.object(type(window), "run_setup_wizard", measure_the_wizard),
    ):
        window._begin_ripper_install(None, fork_source.FORK_PIN)  # type: ignore[attr-defined]  # a MainWindow
    window._last_dependency_report = _dependency_report_with_every_section()  # type: ignore[attr-defined]  # a MainWindow
    window._on_show_about()  # type: ignore[attr-defined]  # a MainWindow
    about = window._single_windows["about"]  # type: ignore[attr-defined]  # a MainWindow
    measured[REAL_CYANRIP_WINDOWS[1]] = _measure_one(about)
    about.close()
    stop_window_threads(window)
    return measured


def _real_spec_keys() -> set[str]:
    """The windows :func:`_measure_every_real_spec` measures, by key."""
    from platterpus.deps.registry import SPECS

    return {f"ManualInstallDialog[{spec.dep_id}]" for spec in SPECS} | {
        "PendingInstallsDialog[every spec]"
    }


def _measure_every_real_spec() -> dict[str, object]:
    """The install dialogs with the REAL dependency specs, not the stand-ins.

    The factories above build `ManualInstallDialog` from a test spec with a
    one-line description, so the matrix passed it for months while the real
    `ffmpeg` and `cd-paranoia` descriptions — 2,656 and 2,403 px of unwrapped
    text — ran off its right edge on every screen, the "Why manual:" caption
    squeezed to "Why manu" (audit, 2026-10-05). Stand-in content measures the
    stand-in. Every spec in the registry, so a new one is measured the day it
    lands.
    """
    from platterpus.deps.checks import ProbeResult
    from platterpus.deps.registry import SPECS
    from platterpus.deps.resolvers import MissingItem
    from platterpus.ui.dialogs.manual_install import ManualInstallDialog
    from platterpus.ui.dialogs.pending_installs import PendingInstallsDialog

    absent = ProbeResult(present=False, version=None, location=None)
    measured: dict[str, object] = {}
    for spec in SPECS:
        measured[f"ManualInstallDialog[{spec.dep_id}]"] = _measure_one(
            ManualInstallDialog(spec, absent, on_setup_wizard=lambda: None)
        )
    measured["PendingInstallsDialog[every spec]"] = _measure_one(
        PendingInstallsDialog([MissingItem(spec=s, probe=absent) for s in SPECS])
    )
    return measured


def _measure_long_picker() -> dict[str, object]:
    """The picker with one, two and eight rows, whatever the round state is."""
    from unittest import mock

    # FUTURE-PROOFING, measured rather than promised. The picker lists whatever
    # builds the handshake record names; the maintainer asked that it keep
    # working "in case there are more options later". Eight rows is more than
    # any round has ever offered.
    #
    # **AND ONE ROW AND TWO, because the row count follows the round state and a
    # shape the matrix only sees in one state is a shape it stops seeing.** One
    # row is what the picker shows between rounds (production pin only); two is
    # what it shows while a round reviews a build. On 2026-09-28 round 28 closed,
    # the picker dropped to one row, and at 150% text on 1024x768 its body
    # scrolled 21 px in a window that could still grow: `fit_dialog_to_screen`
    # grew the window once, and the scrollbar that then appeared re-wrapped the
    # text a line taller. The un-suffixed `RipperPickerDialog` measures whichever
    # state the tree is in; these pin every state regardless of it.
    from platterpus.deps import fork_source
    from platterpus.ui.ripper_picker import RipperPickerDialog

    real = fork_source.ripper_choices()
    measured: dict[str, object] = {}
    for rows, key in ((1, "1 row"), (2, "2 rows"), (8, "8 rows")):
        with mock.patch.object(
            fork_source, "ripper_choices", return_value=[real[0]] * rows
        ):
            picker = RipperPickerDialog()
            report = _measure_one(picker)
            bar = picker._body_scroll.verticalScrollBar()
            report["scroll_range"] = bar.maximum() - bar.minimum()
        measured[f"RipperPickerDialog[{key}]"] = report
    return measured


#: Windows measured in a STATE rather than as they open. A window that has just
#: opened shows none of its coloured status lines — they appear when a rip
#: finishes or an input is wrong — so without these the contrast rule examined
#: every label except the ones whose colour we chose. A revert probe proved it:
#: forcing the light-theme colours onto a dark window passed every rule.
STATES: tuple[str, ...] = (
    "MainWindow[status ok]",
    "MainWindow[status warn]",
    "MainWindow[status neutral]",
    "SettingsDialog[errors]",
    "SettingsDialog[warnings]",
)


def _measure_states() -> dict[str, object]:
    """Each coloured status line, shown through its real renderer."""
    from types import SimpleNamespace

    from conftest import stop_window_threads

    from platterpus import settings_validation as sv

    results: dict[str, object] = {}
    for level in ("ok", "warn", "neutral"):
        window = _main_window()
        progress = window._rip_progress
        progress.set_comparison(
            SimpleNamespace(
                summary="all 14 tracks identical",
                headline_level=level,
                differing_count=0,
            )
        )
        progress.set_stall_notice("⚠ No progress from the drive for 2 minutes.")
        results[f"MainWindow[status {level}]"] = _measure_one(window)
        stop_window_threads(window)
    for label, severity in (
        ("errors", sv.SEVERITY_ERROR),
        ("warnings", sv.SEVERITY_WARNING),
    ):
        dialog = _factories()["SettingsDialog"]()  # type: ignore[operator]  # a factory
        dialog._render_validation(  # type: ignore[attr-defined]  # a SettingsDialog
            [
                sv.ValidationIssue(
                    "output_dir", "Output folder must be absolute.", severity
                )
            ]
        )
        results[f"SettingsDialog[{label}]"] = _measure_one(dialog)
    return results


#: How long one measuring process may take before it is stopped and reported. It
#: needs about 11 s of CPU (2026-12-24), so this is a machine twenty times too busy,
#: or a hang. Under pytest's own 300 s limit for a test (`pyproject.toml`), which
#: ends the whole process: this one says which condition hung, and with what output.
MEASURE_LIMIT_S: float = 240.0

#: What starts one condition's measuring process: given the condition and the file
#: its output goes to. A parameter so the sharing below can be tested without Qt.
StartMeasuring = Callable[[str, Path], "subprocess.Popen[bytes]"]


def _concurrent_measurements() -> int:
    """How many measuring processes this pytest process runs at once.

    Each one builds five main windows and a few hundred dialogs, about 200 MB at
    its peak (measured 2026-10-05; 144 MB before the message boxes joined the
    matrix). All 22 used to start together, and under `pytest -n auto` every
    xdist worker started its own 22: 88 processes on a 4-CPU, 16 GB machine. That
    ran out of memory. The kernel killed workers, xdist replaced them, each
    replacement started 22 more, and the run did not end (153 orphaned processes,
    load average 166, measured). So it is one per CPU, and one per xdist worker:
    there the other workers are the other CPUs' work. Starting more than that never
    finished sooner; it only held more memory at once.
    """
    workers = int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1") or "1")
    return 1 if workers > 1 else max(1, os.cpu_count() or 2)


def _start_measuring(cond_id: str, output: Path) -> subprocess.Popen[bytes]:
    """Start the process that measures every window in one condition."""
    _id, screen, theme, scale = next(c for c in CONDITIONS if c[0] == cond_id)
    width, height = next((w, h) for name, w, h in SCREENS if name == screen)
    spec = {
        "name": screen,
        "x": 0,
        "y": 0,
        "width": width,
        "height": height,
        "logicalDpi": 96,
        "dpr": 1,
    }
    config = output.with_suffix(".screen.json")
    config.write_text(json.dumps({"screens": [spec]}), encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(SRC), str(REPO_ROOT / "tests")]),
        "QT_QPA_PLATFORM": f"offscreen:configfile={config}",
        "PLATTERPUS_UI_THEME": theme,
        "PLATTERPUS_UI_TEXT_SCALE": str(scale),
    }
    # Into a file, not a pipe: several run at once and only one is waited for, and
    # a pipe nobody is reading fills up and stops the process that writes to it.
    with output.open("wb") as sink, output.with_suffix(".err").open("wb") as errors:
        return subprocess.Popen(
            [sys.executable, __file__, "--measure"],
            stdout=sink,
            stderr=errors,
            env=env,
        )


class Measurements:
    """Runs the measuring processes, and hands out one condition's answer at a time.

    **Why no test asks for the whole matrix** (TASKS R406). Until 2026-12-24 one
    fixture measured all 22 conditions, so the first test to use it paid for all of
    them: about 240 s of CPU inside one test. Alone, four run at a time and it takes
    a minute. Under `pytest -n auto` each worker runs one at a time, and it took
    246 s with four workers (measured 2026-11-02) against pytest's 300 s limit for
    one test, which ends the process. On a busier machine it went over, and the run
    reported only that a worker had crashed in `[clipped_text]`, which was simply
    the first rule in the list.

    So a test is ONE condition with every rule applied to it, about 11 s of CPU, and
    asks for nothing else. Spare slots start the conditions after it, so a run in
    one process still takes about a minute.
    """

    def __init__(
        self,
        folder: Path,
        at_once: int,
        start: StartMeasuring = _start_measuring,
        conditions: Sequence[str] = tuple(c[0] for c in CONDITIONS),
        limit_s: float = MEASURE_LIMIT_S,
    ) -> None:
        self._folder: Path = folder
        self._at_once: int = at_once
        self._start: StartMeasuring = start
        self._conditions: Sequence[str] = conditions
        self._limit_s: float = limit_s
        #: The processes started and not read yet, oldest first.
        self._running: dict[str, subprocess.Popen[bytes]] = {}

    def of(self, cond_id: str) -> dict[str, dict[str, object]]:
        """Measure one condition, or finish it if it was started ahead of time."""
        if cond_id not in self._running:
            self._launch(cond_id)
        after = self._conditions[self._conditions.index(cond_id) + 1 :]
        for spare in after:
            if len(self._running) >= self._at_once:
                break
            if spare not in self._running:
                self._launch(spare)
        return self._finish(cond_id)

    def stop(self) -> None:
        """End what is still running.

        A process left running after its tests have finished keeps its memory and
        its CPU until it ends on its own.
        """
        for proc in self._running.values():
            proc.kill()
            proc.wait()
        self._running.clear()

    def _launch(self, cond_id: str) -> None:
        self._running[cond_id] = self._start(cond_id, self._output(cond_id))

    def _output(self, cond_id: str) -> Path:
        return self._folder / f"{cond_id}.out"

    def _finish(self, cond_id: str) -> dict[str, dict[str, object]]:
        """Wait for one process and read what it measured, or say what went wrong."""
        proc = self._running.pop(cond_id)
        output = self._output(cond_id)
        ended = "was still running and was stopped"
        try:
            code: int | None = proc.wait(timeout=self._limit_s)
            ended = f"ended with exit code {code}"
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            code = None
        said = output.read_text(encoding="utf-8", errors="replace")
        errors = output.with_suffix(".err")
        complaint = (
            errors.read_text(encoding="utf-8", errors="replace")
            if errors.exists()
            else ""
        )
        marker = "MEASUREMENTS:"
        line = next((ln for ln in said.splitlines() if ln.startswith(marker)), None)
        assert code == 0 and line is not None, (
            f"{cond_id}: the measuring process {ended} (limit {self._limit_s:.0f} s), "
            f"and {'did not print' if line is None else 'printed'} its measurements:\n"
            f"{said[-3000:]}\n{complaint[-3000:]}"
        )
        windows: dict[str, dict[str, object]] = json.loads(line[len(marker) :])
        return windows


@pytest.fixture(scope="module")
def measurements(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Measurements]:
    made = Measurements(
        tmp_path_factory.mktemp("conformance"), _concurrent_measurements()
    )
    try:
        yield made
    finally:
        made.stop()


#: The least each rule must examine in EACH condition. A rule that stopped finding
#: its subject would otherwise pass by finding nothing. Set well under the counts of
#: 2026-12-24, beside each, so ordinary edits to a window do not trip them. They were
#: totals over the whole matrix until that day; every one of these is stricter.
FLOORS: dict[str, int] = {
    "clipped_text": 100,  # 304
    "window_fits_screen": 100,  # 138, every window; so is the next
    "window_on_screen": 100,
    "scrolls_only_when_capped": 15,  # 30
    # Run tests' three pages and the rip pane's two, opened-on and switched-to.
    "tabs_sized_to_page": 10,  # 27
    "text_contrast": 250,  # 735
    "button_floor": 100,  # 315
    "cut_off_labels": 250,  # 820
    "duplicate_shortcuts": 150,  # 512
    "unnamed_inputs": 30,  # 95
    # The release picker's cells, stand-in and real-length, and the track table's.
    "cut_off_cells": 25,  # 50 on the smallest screens
}

#: The least number of track-table cells, in one condition, that the strict half of
#: `cut_off_cells` must examine: `#`, Length and Status, the columns sized to the
#: widest text they can ever hold. Two discs x at least 2 rows in view x 3 columns
#: is 12, which is what the shortest screens show; set under it.
MIN_TRACK_STRICT_CELLS: int = 10


@functools.cache
def _expected_windows() -> frozenset[str]:
    """Every window a condition must have measured, derived from the source.

    Kept after the first call: working it out reads the source and takes a second,
    and the source does not change during a run.
    """
    from test_ui_message_box_conformance import expected_keys

    return frozenset(
        MEASURED
        | {"MainWindow", *STATES, *REAL_CYANRIP_WINDOWS}
        | {"ReleasePickerDialog[real-length releases]", *DISC_LOADED}
        | {"RipperPickerDialog[8 rows]"}
        | _real_spec_keys()
        | expected_keys()
    )


def _rule_problems(windows: dict[str, dict[str, object]]) -> list[str]:
    """Every rule a window breaks, and every rule that found too little to judge."""
    problems: list[str] = []
    for rule in RULES:
        examined = 0
        for window, report in windows.items():
            examined += int(report["examined"][rule])  # type: ignore[index]  # JSON dict
            hits = report["violations"][rule]  # type: ignore[index]  # JSON dict
            if hits:
                problems.append(f"{rule} / {window}: {json.dumps(hits)}")
        if examined < FLOORS[rule]:
            problems.append(
                f"{rule}: examined only {examined} (floor {FLOORS[rule]}), so its "
                "pass says nothing"
            )
    return problems


def _track_table_problems(windows: dict[str, dict[str, object]]) -> list[str]:
    """C6: the track table's cells are examined, held to its design, and the two
    cuts the design allows really occur, so the allowance is exercised and not
    merely written."""
    problems: list[str] = []
    strict = 0
    cuts: list[str] = []
    for key, report in windows.items():
        by_design = report["track_cuts_by_design"]
        if key in DISC_LOADED:
            strict += int(report["track_strict_cells"])  # type: ignore[call-overload]  # JSON int
            cuts += by_design  # type: ignore[arg-type]  # JSON list
        elif by_design:
            problems.append(f"{key}: cuts track text with no disc loaded: {by_design}")
    if strict < MIN_TRACK_STRICT_CELLS:
        problems.append(f"only {strict} fixed-column track cells were examined")
    for column in TRACK_TABLE_DESIGNED_CUTS.values():
        if not any(cut.startswith(f"{column} ") for cut in cuts):
            problems.append(f"the track table never cut {column}, so: {cuts}")
    return problems


def _long_picker_problems(windows: dict[str, dict[str, object]]) -> list[str]:
    """Future-proofing, asserted: eight rows scroll on a short screen."""
    report = windows["RipperPickerDialog[8 rows]"]
    _width, height = report["avail"]  # type: ignore[misc]  # JSON list of two ints
    if height < 700 and int(report["scroll_range"]) <= 0:  # type: ignore[call-overload]  # JSON int
        return ["eight rows in the version picker did not scroll on a short screen"]
    return []


def _problems(windows: dict[str, dict[str, object]]) -> list[str]:
    """Everything wrong in one condition, all of it, so one run shows all there is."""
    missing = sorted(_expected_windows() - set(windows))
    if missing:
        return [f"windows not measured: {missing}"]
    return [
        *_rule_problems(windows),
        *_track_table_problems(windows),
        *_long_picker_problems(windows),
    ]


@pytest.mark.parametrize("cond_id", [c[0] for c in CONDITIONS])
def test_every_window_passes_every_rule_in_every_condition(
    measurements: Measurements, cond_id: str
) -> None:
    """The matrix itself: one condition a test, over all windows × rules.

    One test per condition and never one per rule: a rule's test would need every
    condition measured, which is minutes of work in one test (`Measurements`).
    """
    problems = _problems(measurements.of(cond_id))
    assert not problems, f"{cond_id}:\n" + "\n".join(problems)


def _passing_windows() -> dict[str, dict[str, object]]:
    """Measurements with nothing wrong in them, for the tests of the checks below."""
    expected = _expected_windows()
    windows: dict[str, dict[str, object]] = {
        name: {
            "examined": dict.fromkeys(RULES, 0),
            "violations": {rule: [] for rule in RULES},
            "track_cuts_by_design": [],
        }
        for name in expected
    }
    windows["MainWindow"]["examined"] = dict(FLOORS)
    for name in DISC_LOADED:
        windows[name]["track_strict_cells"] = MIN_TRACK_STRICT_CELLS
        windows[name]["track_cuts_by_design"] = [
            f"{column} cut" for column in TRACK_TABLE_DESIGNED_CUTS.values()
        ]
    windows["RipperPickerDialog[8 rows]"] |= {"avail": [960, 540], "scroll_range": 9}
    return windows


def test_the_matrix_has_every_condition() -> None:
    """The floor under the sweep above: 14 screens as they are, two dark ones and
    six at 150 % text. An empty list would run no test at all and stay green."""
    ids = [c[0] for c in CONDITIONS]
    assert len(ids) == len(set(ids)) >= 22, ids
    assert {c[2] for c in CONDITIONS} == {"light", "dark"}
    assert {c[3] for c in CONDITIONS} == {1.0, 1.5}


def test_every_way_a_condition_can_fail_is_reported() -> None:
    """A check that says "no problems" must be able to say otherwise."""
    assert set(FLOORS) == set(RULES), "a rule has no floor, or a floor no rule"
    assert _problems(_passing_windows()) == [], "premise: nothing is wrong here"

    for rule in RULES:
        broken = _passing_windows()
        broken["AboutDialog"]["violations"][rule] = ["too small"]  # type: ignore[index]  # a dict
        assert _problems(broken) == [f'{rule} / AboutDialog: ["too small"]']
        idle = _passing_windows()
        idle["MainWindow"]["examined"][rule] = FLOORS[rule] - 1  # type: ignore[index]  # a dict
        (said,) = _problems(idle)
        assert said.startswith(f"{rule}: examined only {FLOORS[rule] - 1}")

    gone = _passing_windows()
    del gone["AboutDialog"]
    assert _problems(gone) == ["windows not measured: ['AboutDialog']"]

    for change, expected in (
        ({"track_strict_cells": 0}, "only 0 fixed-column track cells"),
        ({"track_cuts_by_design": ["Artist cut"]}, "never cut Title"),
        ({"track_cuts_by_design": ["Title cut"]}, "never cut Artist"),
    ):
        changed = _passing_windows()
        for name in DISC_LOADED:
            changed[name] |= change
        (said,) = _problems(changed)
        assert expected in said

    undesigned = _passing_windows()
    undesigned["MainWindow"]["track_cuts_by_design"] = ["Title cut"]
    (said,) = _problems(undesigned)
    assert "with no disc loaded" in said

    stuck = _passing_windows()
    stuck["RipperPickerDialog[8 rows]"]["scroll_range"] = 0
    (said,) = _problems(stuck)
    assert "did not scroll" in said
    stuck["RipperPickerDialog[8 rows]"]["avail"] = [2560, 1440]
    assert _problems(stuck) == [], "a tall screen has room for all eight"


def test_the_track_table_allowance_is_the_design_and_no_wider() -> None:
    """Non-triviality for the allowance, without a display: every cut the design
    does not make is refused, including the one measured on 2026-10-05 — a disc
    loaded before the table had a width, where Artist took 761 px of an 805-px
    window and squeezed Title to 100."""
    from platterpus.ui import track_table

    assert {
        track_table._COL_TITLE: "Title",
        track_table._COL_ARTIST: "Artist",
    } == TRACK_TABLE_DESIGNED_CUTS
    assert all(
        track_table._COLUMNS[c] == name for c, name in TRACK_TABLE_DESIGNED_CUTS.items()
    )
    designed = {0: 42, 1: 31, 3: 248, 4: 57, 5: 75}
    shown = {0: 42, 1: 31, 2: 529, 3: 248, 4: 57, 5: 75}

    def design(**changes: object) -> TrackTableDesign:
        base: dict[str, object] = {
            "sections": shown,
            "designed": (designed,),
            "uncapped_artist": 300,  # the credit is wider than its share
            "viewport_width": 982,
            "scrolls_sideways": False,
        }
        return TrackTableDesign(**{**base, **changes})  # type: ignore[arg-type]  # test values

    # The two cuts the design makes.
    assert track_table_cut_by_design(3, design())
    assert track_table_cut_by_design(2, design())
    # Artist not held by its share: its own text must fit.
    assert not track_table_cut_by_design(3, design(uncapped_artist=248))
    # A fixed column never.
    for column in (1, 4, 5):
        assert not track_table_cut_by_design(column, design())
    # Title squeezed by an Artist past its design (the measured case).
    squeezed = {**shown, 2: 100, 3: 761}
    assert not track_table_cut_by_design(2, design(sections=squeezed))
    assert not track_table_cut_by_design(3, design(sections=squeezed))
    # Title without all the width that is left, or in a table scrolling sideways.
    assert not track_table_cut_by_design(2, design(sections={**shown, 2: 300}))
    assert not track_table_cut_by_design(2, design(scrolls_sideways=True))
    # The design as it was before the scroll bar appeared is also the design.
    earlier = {**designed, 3: 253}
    moved = {**shown, 3: 253, 2: 524}
    assert track_table_cut_by_design(
        2, design(sections=moved, designed=(designed, earlier))
    )


def test_the_contrast_rule_would_catch_the_colours_that_shipped() -> None:
    """Non-triviality for the rule that matters most, without a display."""
    from platterpus.ui.status_colours import contrast_ratio

    dark = PALETTES["dark"]["Window"]
    assert contrast_ratio("#1a7f37", dark) < AA_TEXT  # the shipped verdict green
    assert contrast_ratio(PALETTES["dark"]["WindowText"], dark) >= AA_TEXT


def test_the_shortcut_rule_reads_ampersands_the_way_qt_does() -> None:
    assert _mnemonics("Setup && &Updates…") == ["u"]
    assert _mnemonics("&Refresh") == ["r"]
    assert _mnemonics("Rock && Roll") == []


def test_the_shortcut_rule_descends_into_submenus_and_context_menus(
    qapp: object,
) -> None:
    """Non-triviality for the recursion, in-process and against constructed menus.

    Three clashes the one-level rule could not see — in a submenu, in a
    submenu's submenu, and in the disc panel's album menu — must each be found;
    and a letter a submenu shares with its PARENT must not be, because only the
    open menu's items compete for it.
    """
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QMainWindow

    from platterpus.ui.disc_info_panel import DiscInfoPanel

    window = QMainWindow()
    tools = window.menuBar().addMenu("&Tools")
    tools.addAction("&Settings…")
    advanced = tools.addMenu("&Advanced")
    advanced.addAction("Run &test script…")
    advanced.addAction("&Tidy up…")  # Alt+T twice, inside the submenu
    advanced.addAction("&Save a copy…")  # Alt+S, which Tools also has: allowed
    deeper = advanced.addMenu("&Deeper")
    deeper.addAction("&One")
    deeper.addAction("&Other")  # Alt+O twice, two levels down
    panel = DiscInfoPanel(window)
    window.setCentralWidget(panel)
    panel.set_album_actions([QAction("&Cover…", panel)])  # clashes with &Copy

    groups = _menu_groups(window)
    violations, letters = _duplicate_mnemonics(groups)

    assert any("'&Advanced'" in v and "Alt+T" in v for v in violations), violations
    assert any("'&Deeper'" in v and "Alt+O" in v for v in violations), violations
    assert any(v.startswith("album menu") and "Alt+C" in v for v in violations)
    assert not any("Alt+S" in v for v in violations), violations
    # Every value label's menu was examined, plus the panel's own.
    assert sum(1 for where, _ in groups if where.startswith("album menu")) >= 8
    assert letters >= 10
    window.deleteLater()


def test_the_matrix_installs_the_filter_app_main_installs() -> None:
    """The matrix measures message boxes fitted by `DialogCenterFilter`; that is
    only evidence about the product if the product installs the same filter.

    Read from `app.py`'s AST: a name bound to `DialogCenterFilter(...)` inside
    `main`, handed to an `installEventFilter(...)` call there. Both halves,
    because a filter built and never installed fits nothing.
    """
    import ast

    tree = ast.parse((SRC / "platterpus" / "app.py").read_text(encoding="utf-8"))
    main = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "main"
    )
    bound = {
        target.id
        for node in ast.walk(main)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
        and node.value.func.id == "DialogCenterFilter"
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    installed = {
        arg.id
        for node in ast.walk(main)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "installEventFilter"
        for arg in node.args
        if isinstance(arg, ast.Name)
    }
    assert bound, "app.main no longer builds a DialogCenterFilter"
    assert bound & installed, (
        f"app.main builds {sorted(bound)} but installs only {sorted(installed)}"
    )
    # And the matrix's own subprocess installs it (this file's `_measure_all`).
    source = Path(__file__).read_text(encoding="utf-8")
    assert "app.installEventFilter(centring)" in source


def test_every_centered_dialog_in_the_source_is_measured() -> None:
    """Completeness, derived from the source rather than trusted."""
    # A dialog may take a mixin before its base (`DriveSetupDialog` takes
    # `AutoCacheCheckMixin` since 2026-11-12), so the base may come last.
    pattern = re.compile(r"^class (\w+)\((?:\w+, )*CenteredDialog\):", re.MULTILINE)
    found = {
        match.group(1)
        for path in (SRC / "platterpus").rglob("*.py")
        for match in pattern.finditer(path.read_text(encoding="utf-8"))
    }
    assert len(found) >= 10, f"only {len(found)} dialogs found — the pattern broke"
    assert found == MEASURED, (
        f"not measured: {sorted(found - MEASURED)}; "
        f"measured but gone: {sorted(MEASURED - found)}"
    )


def test_the_font_check_refuses_a_substitute() -> None:
    """The pin fails loudly: a substitute family is refused, by name, with the
    package to install, instead of being measured as if it were the pinned one."""
    check_measurement_font("DejaVu Sans", "DejaVu Sans")
    check_measurement_font("DejaVu Sans", "dejavu sans")  # fontconfig's casing varies
    with pytest.raises(MeasurementFontMissing) as refused:
        check_measurement_font("DejaVu Sans", "Inter")
    message = str(refused.value)
    assert "'DejaVu Sans'" in message and "'Inter'" in message
    assert "fonts-dejavu-core" in message


def test_the_matrix_measures_in_the_pinned_font(qapp: object) -> None:
    """What the measuring subprocess sets is the pinned family at the pinned
    size, scaled for the 150% conditions — read back through `QFontInfo`, which
    reports what Qt matched, not what was asked for. Fails (loudly, by design)
    on a machine without DejaVu Sans, which is the machine whose verdicts would
    otherwise have been about a different font."""
    from PySide6.QtGui import QFont, QFontInfo

    for scale in (1.0, 1.5):
        font = _measurement_font(scale)
        assert isinstance(font, QFont)
        info = QFontInfo(font)
        assert info.family() == MEASURE_FONT_FAMILY
        assert font.pointSizeF() == pytest.approx(MEASURE_FONT_POINT_SIZE * scale)
    # And `_apply_condition` is what installs it — the subprocess's only path.
    source = Path(__file__).read_text(encoding="utf-8")
    assert "app.setFont(_measurement_font(text_scale))" in source


# --- One condition at a time (TASKS R406) ------------------------------------


class _Process:
    """A measuring process that has already printed its output and ended."""

    def __init__(self, code: int | None) -> None:
        self.code = code
        self.killed = False
        self.waited = False

    def wait(self, timeout: float | None = None) -> int:
        self.waited = True
        if self.code is None and not self.killed:
            raise subprocess.TimeoutExpired("measure", timeout or 0)
        return self.code or 0

    def kill(self) -> None:
        self.killed = True


class _Starts:
    """Stands in for `_start_measuring`; keeps every process it started."""

    def __init__(
        self, said: str = 'MEASUREMENTS:{"W": {}}', code: int | None = 0
    ) -> None:
        self.processes: dict[str, _Process] = {}
        self._said = said
        self._code = code

    def __call__(self, cond_id: str, output: Path) -> subprocess.Popen[bytes]:
        assert cond_id not in self.processes, f"{cond_id} was measured twice"
        output.write_text(self._said, encoding="utf-8")
        self.processes[cond_id] = _Process(self._code)
        return self.processes[cond_id]  # type: ignore[return-value]  # a stand-in


def test_a_condition_is_all_a_test_waits_for(tmp_path: Path) -> None:
    """The bug: one test waited for all 22, and pytest's limit ended the worker."""
    starts = _Starts()
    made = Measurements(tmp_path, 2, starts, ("a", "b", "c", "d"))

    assert made.of("a") == {"W": {}}
    assert list(starts.processes) == ["a", "b"], "the spare slot started nothing"
    assert starts.processes["a"].waited
    assert not starts.processes["b"].waited, "asking for one condition waited for two"

    # And each is measured once, whether it was started ahead of time or not.
    for cond_id in ("b", "c", "d"):
        assert made.of(cond_id) == {"W": {}}
    assert list(starts.processes) == ["a", "b", "c", "d"]


def test_no_test_asks_for_more_than_one_condition() -> None:
    """Held from the file's side: a second test that used the measurements, or one
    that looped over the conditions, would bring back minutes of work in one test."""
    source = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    users = [
        fn
        for fn in source.body
        if isinstance(fn, ast.FunctionDef)
        and any(arg.arg == "measurements" for arg in fn.args.args)
    ]
    assert [fn.name for fn in users] == [
        "test_every_window_passes_every_rule_in_every_condition"
    ]
    loops = (ast.For, ast.While, ast.comprehension)
    # The body only: its `parametrize` line lists the conditions, as it should.
    inside = [node for line in users[0].body for node in ast.walk(line)]
    assert not any(isinstance(node, loops) for node in inside)


def test_an_xdist_worker_runs_one_measurement_at_a_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """88 processes at once ran a 16 GB machine out of memory (2026-10-05)."""
    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    monkeypatch.setenv("PYTEST_XDIST_WORKER_COUNT", "4")
    assert _concurrent_measurements() == 1
    monkeypatch.delenv("PYTEST_XDIST_WORKER_COUNT")
    assert _concurrent_measurements() == 4


@pytest.mark.parametrize(
    ("said", "code", "expected"),
    [
        ("Traceback: the window did not build", 1, "exit code 1"),
        ("nothing useful", 0, "did not print"),
        ('MEASUREMENTS:{"W": {}}', -11, "exit code -11"),
        ("Building AboutDialog", None, "was still running and was stopped"),
    ],
)
def test_a_failed_measurement_says_how_and_what_was_printed(
    tmp_path: Path, said: str, code: int | None, expected: str
) -> None:
    starts = _Starts(said, code)
    with pytest.raises(AssertionError) as raised:
        Measurements(tmp_path, 1, starts, ("a",)).of("a")
    assert expected in str(raised.value) and said in str(raised.value)
    assert starts.processes["a"].killed is (code is None)


def test_what_was_started_ahead_of_time_is_stopped_with_the_tests(
    tmp_path: Path,
) -> None:
    starts = _Starts()
    made = Measurements(tmp_path, 3, starts, ("a", "b", "c"))
    made.of("a")
    made.stop()
    assert [c for c, p in starts.processes.items() if p.killed] == ["b", "c"]


if __name__ == "__main__" and "--measure" in sys.argv:
    print("MEASUREMENTS:" + json.dumps(_measure_all()))
