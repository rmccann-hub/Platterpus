# SPDX-License-Identifier: GPL-3.0-only
"""The Combination tab's tick-boxes grow sideways where there is room (TASKS R256).

One tick-box per combinable block, in one column, put Run tests at the height cap
of a 1,100 px screen once round 44 added three blocks, and those blocks were left
off the tab to dodge it. `ui/dialogs/tick_box_columns.py` lays the boxes out in as
many columns as the width holds. These tests hold the layout to what the screen
needs from it:

* one column when there is room for no more, more columns as the width grows,
  and a shorter page for a wider window (what lets the fit's widening work);
* filled down each column, then across, so reading order is Tab order;
* never a box narrower than its own text, never two boxes on top of each other;
* on the real screen: every combinable block offered, the round-44 ones
  included, in columns, every box inside the page and reached by Tab in the
  catalogue's order.

`tests/test_ui_opens_full_size.py` is the gate that found the cap; it is unchanged
and still holds every tab of Run tests below it.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QWidget

from platterpus.config import Config
from platterpus.ui.dialogs.run_tests_dialog import TAB_COMBINATION, RunTestsDialog
from platterpus.ui.dialogs.tick_box_columns import COLUMN_GAP_PX, ColumnFlowLayout
from platterpus.uiscript import blocks

#: Texts of different lengths, as the real tick-boxes have.
_TEXTS: tuple[str, ...] = (
    "Short",
    "A somewhat longer tick-box",
    "Mid length box",
    "The longest tick-box of them all, by a margin",
    "Tiny",
    "Another medium one",
    "Seven",
)


def _layout_with_boxes(
    count: int = len(_TEXTS),
) -> tuple[QWidget, ColumnFlowLayout, list[QCheckBox]]:
    page = QWidget()
    layout = ColumnFlowLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    boxes = [QCheckBox(_TEXTS[i % len(_TEXTS)], page) for i in range(count)]
    for box in boxes:
        layout.addWidget(box)
    return page, layout, boxes


def _one_column_width(boxes: list[QCheckBox]) -> int:
    return max(box.sizeHint().width() for box in boxes)


def test_too_narrow_for_two_columns_is_one_column(qapp: QApplication) -> None:
    _page, layout, boxes = _layout_with_boxes()
    assert layout.rows_for_width(_one_column_width(boxes)) == len(boxes)
    # Even narrower than its widest box: still one column, never a squeezed grid.
    assert layout.rows_for_width(10) == len(boxes)


def test_more_width_means_fewer_rows_and_a_shorter_page(qapp: QApplication) -> None:
    _page, layout, boxes = _layout_with_boxes()
    narrow = _one_column_width(boxes)
    wide = sum(box.sizeHint().width() for box in boxes) + COLUMN_GAP_PX * len(boxes)
    rows = [layout.rows_for_width(w) for w in range(narrow, wide + 1, 20)]
    assert rows == sorted(rows, reverse=True), "rows never grow as the width does"
    assert rows[0] == len(boxes) and rows[-1] == 1
    assert layout.heightForWidth(wide) < layout.heightForWidth(narrow), (
        "a wider window must get a shorter page, or the fit's widening is useless"
    )
    assert layout.hasHeightForWidth()


def _place(page: QWidget, layout: ColumnFlowLayout, width: int) -> None:
    layout.setGeometry(QRect(0, 0, width, layout.heightForWidth(width)))
    page.resize(width, layout.heightForWidth(width))


def test_boxes_fill_down_each_column_then_across(qapp: QApplication) -> None:
    page, layout, boxes = _layout_with_boxes()
    width = 2 * _one_column_width(boxes) + COLUMN_GAP_PX
    rows = layout.rows_for_width(width)
    assert 1 < rows < len(boxes), "the premise: more than one column, fewer than all"
    _place(page, layout, width)
    for index, box in enumerate(boxes):
        if index % rows:  # not the top of a column: directly below the one before
            above = boxes[index - 1].geometry()
            assert box.geometry().x() == above.x()
            assert box.geometry().y() > above.y()
        elif index:  # the top of a later column: to the right, back at the top
            assert box.geometry().x() > boxes[index - rows].geometry().right()
            assert box.geometry().y() == boxes[0].geometry().y()
    # So reading the page column by column meets the boxes in the order added,
    # which is the order Tab visits them.
    by_reading = sorted(boxes, key=lambda b: (b.geometry().x(), b.geometry().y()))
    assert by_reading == boxes


def test_no_box_is_cut_and_none_overlaps(qapp: QApplication) -> None:
    page, layout, boxes = _layout_with_boxes(count=12)
    for width in (
        _one_column_width(boxes),
        2 * _one_column_width(boxes) + COLUMN_GAP_PX,
        4000,
    ):
        _place(page, layout, width)
        for box in boxes:
            assert box.geometry().width() >= box.sizeHint().width(), box.text()
            assert box.geometry().right() < width, f"{box.text()!r} past the edge"
        for i, first in enumerate(boxes):
            for second in boxes[i + 1 :]:
                assert not first.geometry().intersects(second.geometry())


def test_an_empty_layout_answers_with_its_margins(qapp: QApplication) -> None:
    layout = ColumnFlowLayout()
    layout.setContentsMargins(3, 4, 5, 6)
    assert layout.heightForWidth(500) == 10
    assert layout.sizeHint() == QSize(8, 10)
    assert layout.rows_for_width(500) == 0
    assert layout.itemAt(0) is None and layout.takeAt(0) is None


# --- The real screen ------------------------------------------------------------


@pytest.fixture
def screen_1100(qapp: QApplication, tmp_path: Path) -> Iterator[RunTestsDialog]:
    """Run tests on a 1920 x 1100 screen, on the Combination tab, shown."""
    from test_ui_conformance import _measurement_font

    font, style = qapp.font(), qapp.style().name()
    qapp.setStyle("Fusion")
    qapp.setFont(_measurement_font(1.0))  # type: ignore[arg-type]  # a QFont
    dialog = RunTestsDialog(
        None,
        config=Config(),
        start=lambda _c: False,
        edit=lambda _c: None,
        scripts_dir=tmp_path,
    )
    dialog.available_screen_size = lambda: QSize(1920, 1100)  # type: ignore[method-assign]  # test seam
    dialog.show()
    dialog._tabs.setCurrentIndex(TAB_COMBINATION)
    QApplication.processEvents()
    yield dialog
    dialog.close()
    qapp.setFont(font)
    qapp.setStyle(style)


def test_every_combinable_block_is_offered_the_round_44_ones_included(
    screen_1100: RunTestsDialog,
) -> None:
    """The three blocks left off to dodge the cap are back (R256)."""
    offered = list(screen_1100._block_checks)
    assert offered == [b.name for b in blocks.combinable_blocks()]
    for name in ("drivespeedstart", "forcederrors", "drivespeedend"):
        assert name in offered, f"{name} is not on the Combination tab"


def test_on_a_1100px_screen_the_boxes_are_in_columns_and_all_inside_the_page(
    screen_1100: RunTestsDialog,
) -> None:
    checks = list(screen_1100._block_checks.values())
    page = screen_1100._tabs.currentWidget()
    assert page is not None
    rows = screen_1100._block_columns.rows_for_width(
        screen_1100._block_columns.geometry().width()
    )
    assert rows < len(checks), "one column on a 1,920 px wide screen"
    visible = page.rect()
    for check in checks:
        assert check.isVisible(), check.text()
        assert visible.contains(check.geometry()), f"{check.text()!r} is cut off"
        assert check.geometry().width() >= check.sizeHint().width(), check.text()


def test_tab_visits_every_box_in_the_catalogue_s_order(
    screen_1100: RunTestsDialog,
) -> None:
    """Keyboard reachability: from the first box, Tab meets each in turn."""
    checks = list(screen_1100._block_checks.values())
    assert all(c.focusPolicy() & Qt.FocusPolicy.TabFocus for c in checks)
    chain: list[QWidget] = [checks[0]]
    while len(chain) < len(checks):
        following = chain[-1].nextInFocusChain()
        while not isinstance(following, QCheckBox):
            following = following.nextInFocusChain()
        chain.append(following)
    assert chain == checks


def test_on_a_small_screen_the_combination_tab_widens_until_it_shows_whole(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Found by the conformance matrix on this change (1024 x 768, 100% text):
    the tab widget's own refit runs before the screen updates its summary box,
    so it measured the Combination tab with the Pre-built tab's longer summary,
    found no width that fitted, and left the page scrolling 187 px in a window
    that shows all of it 40 px wider. The screen refits again after its summary
    changes (`CurrentPageTabWidget.refit_window`).

    The screen is 1024 x 800 since 2026-12-04 (TASKS R263): the Combination tab
    gained the over-read probe, Drive mode, Drive speed and Read-speed cap, and
    at 1024 x 768 no width up to the screen's shows it whole any more (37 px
    short at 760, 23 px at 992), so the window keeps its width and scrolls, as
    `fit_scroll_area._widen_until_it_fits` says it must. At 800 px the premise
    holds again: the tab widens from 760 to 840 px and shows every box."""
    from test_ui_conformance import _measurement_font

    from platterpus.ui.dialogs.fit_scroll_area import FitScrollArea

    font, style = qapp.font(), qapp.style().name()
    qapp.setStyle("Fusion")
    qapp.setFont(_measurement_font(1.0))  # type: ignore[arg-type]  # a QFont
    dialog = RunTestsDialog(
        None,
        config=Config(),
        start=lambda _c: False,
        edit=lambda _c: None,
        scripts_dir=tmp_path,
    )
    dialog.available_screen_size = lambda: QSize(1024, 800)  # type: ignore[method-assign]  # test seam
    try:
        dialog.show()
        QApplication.processEvents()
        opened = dialog.width()
        dialog._tabs.setCurrentIndex(TAB_COMBINATION)
        QApplication.processEvents()
        area = dialog.findChildren(FitScrollArea)[0]
        assert dialog.width() > opened, "the premise: at the cap, it must widen"
        assert area.unmet_height() == 0, "the Combination tab still scrolls"
        assert area.verticalScrollBar().maximum() == 0
    finally:
        dialog.close()
        qapp.setFont(font)
        qapp.setStyle(style)
