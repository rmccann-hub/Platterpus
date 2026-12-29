"""A window opens big enough to show its content, so nobody has to resize it.

The owner, 2026-11-30, on 0.7.132: *"we've seemed to regressed on windows and
visibility. the tools setup and advanced start short and i need to resize
again."* Two causes, each measured, each held here:

* **Tabs asked for their tallest page.** Qt's `QTabWidget` sizes itself for
  every page, shown or not, so Run tests opened on its first page 1,045 px tall,
  over the 1,036 px a 1,100 px screen allows a window, and scrolled
  (`ui/dialogs/current_page_tabs.py`).
* **The fit only grew a window DOWNWARD.** At the screen's height it stopped and
  let the body scroll, at the width it had chosen, with the rest of the screen
  empty beside it: Setup & Updates' status column wraps every line it gains, and
  R248 (0.7.131) added two (`fit_scroll_area._widen_until_it_fits`).

`tests/test_ui_conformance.py` holds every window to the same two rules on every
screen shape, theme and text size, and now on every tab
(``tabs_sized_to_page``, and ``scrolls_only_when_capped`` at the widen limit).
This file pins the mechanisms directly, so a failure names the one that broke.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from platterpus.config import Config
from platterpus.deps.manager import DependencyReport
from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.ui.dialogs.current_page_tabs import CurrentPageTabWidget
from platterpus.ui.dialogs.fit_scroll_area import (
    WIDEN_LIMIT_PROPERTY,
    WIDEN_STEP_PX,
    FitScrollArea,
)
from platterpus.ui.dialogs.run_tests_dialog import RunTestsDialog

SRC: Path = Path(__file__).resolve().parents[1] / "src" / "platterpus"

#: Long enough to need ~20 lines at 560 px and well under half that at 1,120 px.
_PROSE: str = "Plenty of words to wrap across a narrow window. " * 30


def _hidden(dialog: QWidget) -> int:
    """What the dialog's scrolling bodies still hide, after a layout pass."""
    layout = dialog.layout()
    assert layout is not None
    layout.activate()
    return max(
        (a.unmet_height() for a in dialog.findChildren(FitScrollArea)), default=0
    )


def _dialog_with_body(screen: QSize, *contents: QWidget) -> CenteredDialog:
    """A `CenteredDialog` whose body is a `FitScrollArea`, on a screen of ``screen``."""
    dialog = CenteredDialog(None)
    dialog.available_screen_size = lambda: screen  # type: ignore[method-assign]  # test seam
    outer = QVBoxLayout(dialog)
    area = FitScrollArea(dialog)
    area.setAccessibleName("body")
    body = QWidget(area)
    inner = QVBoxLayout(body)
    for widget in contents:
        inner.addWidget(widget)
    area.setWidget(body)
    outer.addWidget(area)
    return dialog


def _prose() -> QLabel:
    label = QLabel(_PROSE)
    label.setWordWrap(True)
    return label


@pytest.fixture
def shown() -> Iterator[list[QWidget]]:
    """Windows a test showed, closed afterwards whatever happened."""
    windows: list[QWidget] = []
    yield windows
    for window in windows:
        window.close()


def _show(windows: list[QWidget], dialog: QWidget) -> None:
    windows.append(dialog)
    dialog.show()
    QApplication.processEvents()


def _cap(screen: QSize) -> int:
    return screen.height() - CenteredDialog.SCREEN_MARGIN_PX


# --- The fit widens a capped window, and only as far as it must ----------------


def test_a_capped_body_widens_to_the_narrowest_width_that_shows_it_all(
    qapp: QApplication, shown: list[QWidget]
) -> None:
    """The case the owner hit: at the height cap, the text needs width, not height."""
    probe = _prose()
    screen = QSize(
        1800, probe.heightForWidth(700) + 40 + CenteredDialog.SCREEN_MARGIN_PX
    )
    dialog = _dialog_with_body(screen, _prose())
    _show(shown, dialog)
    chosen = CenteredDialog.DEFAULT_MINIMUM_WIDTH
    assert _hidden(dialog) == 0, "it widened until nothing was hidden"
    assert dialog.width() > chosen
    assert dialog.width() <= int(dialog.property(WIDEN_LIMIT_PROPERTY))
    # The NARROWEST such width, to within one step (2026-12-04: narrowest that fits
    # BELOW the cap): one step narrower, at the capped height, either hides text
    # or needs the whole capped height.
    width = dialog.width()
    dialog.resize(width - WIDEN_STEP_PX, _cap(screen))
    narrower_need = dialog.heightForWidth(width - WIDEN_STEP_PX)
    assert _hidden(dialog) > 0 or narrower_need >= _cap(screen) - 1, (
        "it widened further than it had to"
    )


def test_a_body_that_fits_is_not_widened(
    qapp: QApplication, shown: list[QWidget]
) -> None:
    dialog = _dialog_with_body(QSize(1800, 1400), _prose())
    _show(shown, dialog)
    assert _hidden(dialog) == 0
    assert dialog.width() == CenteredDialog.DEFAULT_MINIMUM_WIDTH
    assert dialog.height() < _cap(QSize(1800, 1400)), "it grew down, not sideways"


def test_content_too_tall_for_any_width_keeps_the_width_it_chose(
    qapp: QApplication, shown: list[QWidget]
) -> None:
    """Widening that cannot stop the scroll is undone: a wider window that still
    scrolls is only a bigger window."""
    tall = QWidget()
    tall.setMinimumHeight(2000)  # no width makes this shorter
    screen = QSize(1800, 700)
    dialog = _dialog_with_body(screen, tall)
    _show(shown, dialog)
    assert dialog.height() >= _cap(screen) - 1
    assert _hidden(dialog) > 0, "the premise: it must scroll"
    assert dialog.width() == CenteredDialog.DEFAULT_MINIMUM_WIDTH


def test_the_widening_never_passes_the_screen(
    qapp: QApplication, shown: list[QWidget]
) -> None:
    """On a narrow screen the limit is the screen less its side margins."""
    screen = QSize(700, 300)
    dialog = _dialog_with_body(screen, _prose())
    _show(shown, dialog)
    from platterpus.ui.dialogs.fit_scroll_area import SIDE_MARGIN_PX

    assert dialog.width() <= screen.width() - 2 * SIDE_MARGIN_PX
    assert (
        int(dialog.property(WIDEN_LIMIT_PROPERTY))
        <= screen.width() - 2 * SIDE_MARGIN_PX
    )


def test_a_window_the_user_widened_is_never_narrowed_and_the_limit_is_set_once(
    qapp: QApplication, shown: list[QWidget]
) -> None:
    probe = _prose()
    screen = QSize(
        1800, probe.heightForWidth(700) + 40 + CenteredDialog.SCREEN_MARGIN_PX
    )
    dialog = _dialog_with_body(screen, _prose())
    _show(shown, dialog)
    limit = dialog.property(WIDEN_LIMIT_PROPERTY)
    dialog.resize(1500, dialog.height())  # the user drags it wider
    dialog._fit_content_to_screen()  # a status line changed: refit
    assert dialog.width() == 1500
    assert dialog.property(WIDEN_LIMIT_PROPERTY) == limit, (
        "a refit must not compound it"
    )


# --- Tabs answer for the page in view -------------------------------------------


def _pages(tabs: QTabWidget) -> tuple[QWidget, QWidget]:
    short = QLabel("short page")
    tall = QWidget()  # a page with a layout, as every real page has
    filler = QWidget(tall)
    filler.setFixedHeight(900)
    QVBoxLayout(tall).addWidget(filler)
    tabs.addTab(short, "Short")
    tabs.addTab(tall, "Tall")
    return short, tall


def test_plain_qt_tabs_ask_for_the_tallest_page_the_premise(qapp: QApplication) -> None:
    """Why `CurrentPageTabWidget` exists. If Qt ever stops doing this, the class
    can go; this test is the one that will say so."""
    tabs = QTabWidget()
    _pages(tabs)
    assert tabs.currentIndex() == 0
    assert tabs.sizeHint().height() >= 900
    assert tabs.minimumSizeHint().height() >= 900


def test_current_page_tabs_ask_for_the_page_in_view(qapp: QApplication) -> None:
    tabs = CurrentPageTabWidget()
    _pages(tabs)
    assert tabs.sizeHint().height() < 300
    assert tabs.minimumSizeHint().height() < 300
    assert tabs.heightForWidth(400) < 300
    tabs.setCurrentIndex(1)
    assert tabs.sizeHint().height() >= 900
    assert tabs.minimumSizeHint().height() >= 900


def test_a_dialog_grows_for_a_taller_tab_and_keeps_that_size_back_on_the_short_one(
    qapp: QApplication, shown: list[QWidget]
) -> None:
    screen = QSize(1800, 1400)
    tabs = CurrentPageTabWidget()
    _pages(tabs)
    dialog = _dialog_with_body(screen, tabs)
    _show(shown, dialog)
    opened = dialog.height()
    assert opened < 500, "opened sized for the short page in view"
    tabs.setCurrentIndex(1)
    QApplication.processEvents()
    assert dialog.height() > opened
    assert _hidden(dialog) == 0, "the tall page shows whole, without scrolling"
    grown = dialog.height()
    tabs.setCurrentIndex(0)
    QApplication.processEvents()
    assert dialog.height() == grown, "the fit never shrinks a window"


_PLAIN_TABS = re.compile(r"(?<![\w.])QTabWidget\(")


def test_no_window_builds_a_plain_qt_tab_widget() -> None:
    """Every tab widget in the app answers for the page in view. Floor: the class
    itself must be found, so a sweep that read nothing cannot pass."""
    offenders: list[str] = []
    found_the_class = False
    for path in sorted(SRC.rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "class CurrentPageTabWidget(QTabWidget)" in line:
                found_the_class = True
                continue
            if _PLAIN_TABS.search(line):
                offenders.append(f"{path.relative_to(SRC)}:{number}: {line.strip()}")
    assert found_the_class
    assert not offenders, (
        "build tabs with CurrentPageTabWidget (ui/dialogs/current_page_tabs.py), "
        "which asks for the page in view, not the tallest page:\n"
        + "\n".join(offenders)
    )


# --- The screen the owner reported, pinned --------------------------------------


@pytest.fixture
def pinned_font(qapp: QApplication) -> Iterator[None]:
    """The conformance matrix's font and style, so the numbers are its numbers."""
    from test_ui_conformance import _measurement_font

    font, style = qapp.font(), qapp.style().name()
    qapp.setStyle("Fusion")
    qapp.setFont(_measurement_font(1.0))  # type: ignore[arg-type]  # a QFont
    yield
    qapp.setFont(font)
    qapp.setStyle(style)


def test_run_tests_opens_whole_on_a_1100px_screen_on_every_tab(
    qapp: QApplication, pinned_font: None, shown: list[QWidget], tmp_path: Path
) -> None:
    """0.7.132 opened Run tests needing 1,045 px on a screen that allows 1,036:
    at the cap, with its first page squeezed to fit (the list shorter than it
    asked for). The page in view needs 845 px, so every tab must open BELOW the
    cap, with room to spare, and show whole, at 100% text. Measured with both
    fixes reverted: 1,036 px, at the cap, and this test fails."""
    screen = QSize(1920, 1100)
    dialog = RunTestsDialog(
        None,
        config=Config(),
        start=lambda _c: False,
        edit=lambda _c: None,
        scripts_dir=tmp_path,
    )
    dialog.available_screen_size = lambda: screen  # type: ignore[method-assign]  # test seam
    _show(shown, dialog)
    tabs = dialog._tabs
    assert tabs.count() == 3
    for index in range(tabs.count()):
        tabs.setCurrentIndex(index)
        QApplication.processEvents()
        assert dialog.height() < _cap(screen) - 1, (
            f"{tabs.tabText(index)!r} opened at the cap ({dialog.height()} px)"
        )
        assert _hidden(dialog) == 0, f"{tabs.tabText(index)!r} opened scrolled"
    tabs.setCurrentIndex(0)


def _run_tests_on(
    screen: QSize, shown: list[QWidget], tmp_path: Path
) -> RunTestsDialog:
    dialog = RunTestsDialog(
        None,
        config=Config(),
        start=lambda _c: False,
        edit=lambda _c: None,
        scripts_dir=tmp_path,
    )
    dialog.available_screen_size = lambda: screen  # type: ignore[method-assign]  # test seam
    _show(shown, dialog)
    return dialog


def test_run_tests_shows_every_pre_built_row_whole_with_no_sideways_scroll(
    qapp: QApplication, pinned_font: None, shown: list[QWidget], tmp_path: Path
) -> None:
    """Gap G11 (TASKS R284): the Full acceptance and Damaged disc rows were cut
    off behind a sideways scroll (852 px of text in a 716 px list). Every row now
    wraps at the list's width, and the list is as tall as its rows. Since TASKS
    R523 the window opens wide enough for one line each, so it is asked at the
    width it opens at and again made narrow, where the long rows must wrap."""
    dialog = _run_tests_on(QSize(1920, 1100), shown, tmp_path)
    assert _rows_wrapped_and_whole(dialog) == 0, "a row wraps at the opening width"
    dialog.resize(600, dialog.height())
    QApplication.processEvents()
    # The premise: some rows are wider than the list now, so they really wrapped.
    assert _rows_wrapped_and_whole(dialog) >= 1, "nothing wrapped: nothing measured"


def _rows_wrapped_and_whole(dialog: RunTestsDialog) -> int:
    """How many rows are wider than the list; every row must be shown whole."""
    rows = dialog._prebuilt_list
    viewport = rows.viewport().rect()
    assert rows.count() >= 10, "floor: the pre-built tests were listed"
    assert rows.horizontalScrollBar().maximum() == 0, "the list scrolls sideways"
    cut: list[str] = []
    wrapped = 0
    for row in range(rows.count()):
        item = rows.item(row)
        rect = rows.visualItemRect(item)
        if not viewport.contains(rect):
            cut.append(f"{item.text()!r} at {rect}")
        one_line = rows.fontMetrics().horizontalAdvance(item.text())
        wrapped += one_line > viewport.width()
    assert not cut, "rows not shown whole:\n" + "\n".join(cut)
    return wrapped


def test_run_tests_gives_a_shorter_tabs_space_to_the_description_not_the_page(
    qapp: QApplication, pinned_font: None, shown: list[QWidget], tmp_path: Path
) -> None:
    """Gap G11 (TASKS R284): Script file and Combination sat above a large empty
    area inside the tabs (572 px under Script file's rows), because the window
    keeps the height its tallest page needed. The tabs now stop at the page in
    view and What will run takes the rest."""
    dialog = _run_tests_on(QSize(1920, 1100), shown, tmp_path)
    tabs = dialog._tabs
    for index in range(tabs.count()):
        tabs.setCurrentIndex(index)
        QApplication.processEvents()
        dialog.layout().activate()
        page = tabs.currentWidget()
        assert page is not None
        empty = page.height() - page.sizeHint().height()
        assert empty <= 24, (
            f"{tabs.tabText(index)!r}: {empty} px of empty page under its content"
        )


def test_settings_opens_whole_on_a_1100px_screen_on_every_tab(
    qapp: QApplication, pinned_font: None, shown: list[QWidget]
) -> None:
    """Gap G9 (TASKS R282, the owner's word of 2026-12-09): Settings was one page
    of four headings that opened at the screen's height cap (707 x 1036 on a
    1,100 px screen), scrolled, with OK under the scroll and two groups out of
    sight. As tabs with the Goal above them, every tab opens below the cap and
    shows whole."""
    from platterpus.ui.settings_dialog import SettingsDialog

    screen = QSize(1920, 1100)
    dialog = SettingsDialog(Config())
    dialog.available_screen_size = lambda: screen  # type: ignore[method-assign]  # test seam
    _show(shown, dialog)
    tabs = dialog._tabs
    assert tabs.count() == 4
    for index in range(tabs.count()):
        tabs.setCurrentIndex(index)
        QApplication.processEvents()
        assert dialog.height() < _cap(screen) - 1, (
            f"{tabs.tabText(index)!r}: at the cap ({dialog.height()} px)"
        )
        dialog.layout().activate()
        bar = dialog._form_scroll.verticalScrollBar()
        assert bar.maximum() == 0, f"{tabs.tabText(index)!r} scrolls {bar.maximum()} px"


def test_a_page_held_up_only_by_its_minimum_height_counts_as_tall(
    qapp: QApplication,
) -> None:
    """Qt reads such a page's minimum from `minimumHeight`, not its (empty) hint;
    reading only the hint left the answer short by the whole page."""
    tabs = CurrentPageTabWidget()
    tabs.addTab(QLabel("short page"), "Short")
    bare = QWidget()
    bare.setMinimumHeight(900)
    tabs.addTab(bare, "Tall")
    assert tabs.minimumSizeHint().height() < 300
    tabs.setCurrentIndex(1)
    assert tabs.minimumSizeHint().height() >= 900


def test_a_window_a_refit_widened_is_slid_back_onto_the_screen(
    qapp: QApplication, shown: list[QWidget]
) -> None:
    """Found by CI on this change: Setup & Updates, placed when it opened, then
    widened by a refit when a status line grew, ran 19 px off the right edge of
    a 1280 x 800 screen. A refit that grows a placed window keeps it on screen."""
    from platterpus.ui.dialogs.fit_scroll_area import SIDE_MARGIN_PX

    label = QLabel("short")
    label.setWordWrap(True)
    probe = _prose()
    screen = QApplication.primaryScreen()
    assert screen is not None
    avail = screen.availableGeometry()
    # A screen just short enough that the long text needs widening at the cap.
    tall = min(probe.heightForWidth(700) + 40, avail.height())
    dialog = _dialog_with_body(
        QSize(avail.width(), tall + CenteredDialog.SCREEN_MARGIN_PX), label
    )
    _show(shown, dialog)
    dialog.move(
        avail.right() - dialog.frameGeometry().width() - SIDE_MARGIN_PX, avail.top()
    )
    QApplication.processEvents()
    before = dialog.width()
    label.setText(_PROSE)
    dialog._fit_content_to_screen()
    QApplication.processEvents()
    assert dialog.width() > before, "the premise: the refit widened it"
    frame = dialog.frameGeometry()
    assert frame.left() >= avail.left() and frame.right() <= avail.right(), (
        f"frame {frame.left()}..{frame.right()} on a screen {avail.left()}..{avail.right()}"
    )


def test_a_window_that_widens_to_fit_gives_back_the_height_it_no_longer_needs(
    qapp: QApplication, shown: list[QWidget]
) -> None:
    """Found 2026-12-04 adding a Combination tick-box: the window grew to the height
    cap, widened until its body fitted, and kept the capped height with empty space
    below, so Run tests sat AT the cap. After widening fits, the height comes back
    down to what the content needs at the new width."""
    text = _PROSE * 3
    probe = QLabel(text)
    probe.setWordWrap(True)
    narrow, wide = probe.heightForWidth(560), probe.heightForWidth(1000)
    assert narrow - wide > 200, "the premise: wider text needs much less height"
    screen = QSize(1800, (narrow + wide) // 2 + 40 + CenteredDialog.SCREEN_MARGIN_PX)
    label = QLabel(text)
    label.setWordWrap(True)
    dialog = _dialog_with_body(screen, label)
    _show(shown, dialog)
    assert dialog.width() > CenteredDialog.DEFAULT_MINIMUM_WIDTH, (
        "the premise: it widened"
    )
    assert _hidden(dialog) == 0
    assert dialog.height() < _cap(screen) - 1, (
        f"it widened to fit and still sits at the cap ({dialog.height()} of {_cap(screen)})"
    )


def _a_real_installs_report(*, stopped_early: bool) -> DependencyReport:
    """What a check of an install with every tool finds, or one that stopped early.

    One report feeds the dependency rows, the note of what was not checked and the
    ripper section, so giving About this pins all three (docs/testing.md §5.ah)."""
    from platterpus.deps.build_notes import cyanrip_build_note
    from platterpus.deps.checks import ProbeResult

    banner = "cyanrip 0.9.4-rc3+platterpus.41 (platterpus-fork 178ed48)"
    names = "cyanrip distrobox ffmpeg flac metaflac numpy picard podman".split()
    specs = [SimpleNamespace(dep_id=name, display_name=name) for name in names]
    late = specs[4:] if stopped_early else []
    found = [spec for spec in specs if spec not in late]
    probes = {
        spec.dep_id: ProbeResult(
            present=True,
            version=(1, 2, 3),
            location=f"/home/someuser/.local/bin/{spec.dep_id}",
            raw_output=banner if spec.dep_id == "cyanrip" else "",
        )
        for spec in found
    }
    return DependencyReport(
        ok=found,  # type: ignore[arg-type]  # stand-in specs
        ok_versions={spec.dep_id: (1, 2, 3) for spec in found},
        ok_probes=dict(probes),
        build_notes={"cyanrip": cyanrip_build_note(probes["cyanrip"])},
        measured_at="2026-12-09T12:00:00+00:00",
        unchecked=late,  # type: ignore[arg-type]  # stand-in specs
        unchecked_reason="the check stopped before it reached them" if late else "",
    )


def _a_set_up_installs_lines() -> list[tuple[str, str]]:
    """About's Setup section where nothing is left to do, in the app's own words."""
    from platterpus import install_health
    from platterpus.ui.dependency_check_status import dependency_summary_line

    report = _a_real_installs_report(stopped_early=False)
    drive = install_health.DriveSetupFacts(
        label="PIONEER BD-RW BDR-209D",
        firmware_now="1.51",
        cache_state="measured",
        cache_measured_under="1.51",
        offset_saved=True,
        offset_saved_at="2026-12-24T02:05:00+00:00",
        measured_at="2026-12-24T02:05:00+00:00",
        last_review_at="2026-12-24T02:05:00+00:00",
    )
    return [
        ("Dependencies", dependency_summary_line(report)),
        ("Setup", install_health.host_setup_line(report, [])),
        ("Drive", install_health.drive_setup_line(drive)),
    ]


@pytest.mark.parametrize("state", ["never checked", "complete", "stopped early"])
def test_about_opens_sized_to_its_content_with_nothing_scrolled(
    qapp: QApplication,
    pinned_font: None,
    shown: list[QWidget],
    monkeypatch: pytest.MonkeyPatch,
    state: str,
) -> None:
    """Gap G10 (TASKS R283): About was hard-sized 560 x 460, its text in a
    300 px box, and the Ripper section scrolled. Sized from its content through
    the shared fit, it opens with its whole text in view on a 1,100 px screen;
    on a screen too short for it, it stops at the cap and the text scrolls.

    Until 2026-12-28 this pinned the dependency rows only. The ripper section and
    the note of what was not checked came from the report another test had left, so
    the result followed test order (CI, Python 3.12, PR #716), and it passed only
    with no ripper installed: a real install's page scrolled by 128 px."""
    from platterpus.deps import manager as dep_manager
    from platterpus.ui.help_dialogs import ABOUT_WIDTH_PX, AboutDialog

    report = (
        None
        if state == "never checked"
        else _a_real_installs_report(stopped_early=state == "stopped early")
    )
    monkeypatch.setattr(dep_manager, "latest_report", lambda: report)
    screen = QSize(1920, 1100)
    dialog = AboutDialog(standing=_a_set_up_installs_lines)
    dialog.available_screen_size = lambda: screen  # type: ignore[method-assign]  # test seam
    _show(shown, dialog)
    viewer = dialog._viewer
    text = viewer.toPlainText()
    assert "Ripper" in text and "nothing to redo" in text  # floor: both sections
    assert ("the Platterpus fork of cyanrip" in text) == (report is not None), text
    assert ("Check incomplete" in text) == (state == "stopped early")
    assert dialog.width() >= ABOUT_WIDTH_PX
    assert dialog.height() > 460, "still the old hard-coded size"
    assert dialog.height() < _cap(screen) - 1, f"at the cap ({dialog.height()} px)"
    assert viewer.verticalScrollBar().maximum() == 0, "About opened scrolled"

    short = QSize(1920, 500)
    small = AboutDialog()
    small.available_screen_size = lambda: short  # type: ignore[method-assign]  # test seam
    _show(shown, small)
    assert small.height() <= _cap(short), "About outgrew a short screen"

    narrow = QSize(800, 600)
    slim = AboutDialog(standing=_a_set_up_installs_lines)
    slim.available_screen_size = lambda: narrow  # type: ignore[method-assign]  # test seam
    _show(shown, slim)
    assert slim.width() <= narrow.width(), "About is wider than the screen"
