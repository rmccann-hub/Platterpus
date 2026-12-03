# SPDX-License-Identifier: GPL-3.0-only
"""Tabs sized to the page in view: :class:`CurrentPageTabWidget`.

Its own module because both homes it could have joined were past the ~300-line
cohesion heuristic (`run_tests_dialog.py`, where it was found, and
`fit_scroll_area.py`, the sizing module), and because it is a widget any dialog
with tabs should use, not a part of one screen. `tests/test_ui_opens_full_size.py`
holds every dialog's tabs to it.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QTabWidget, QWidget

from platterpus.ui.dialogs.centering import CenteredDialog


class CurrentPageTabWidget(QTabWidget):
    """Tabs as tall as the page in view, not as tall as the tallest page.

    **Why** (the owner, 2026-11-30: *"the tools setup and advanced start short
    and i need to resize again"*). Qt's `QTabWidget` answers its size questions
    from EVERY page, shown or not, so the Combination page's checkboxes set the
    height of a screen that opens on Pre-built and yours. Measured on 0.7.132 at
    100% text: Run tests needed 1,045 px, over the 1,036 px a 1,100 px tall
    screen allows a window, so it opened scrolled; at 150% text it needed
    1,416 px. A page's size policy does not help: `QTabWidget` reads every page's
    hint itself. So the three answers are recomputed here: Qt's own answer, less
    the tallest page's part of it, plus the current page's part.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.currentChanged.connect(self.refit_window)

    def refit_window(self, _index: int) -> None:
        """A new page is in view: give the window the height that page needs.

        Public because it runs FIRST among ``currentChanged``'s slots (it is
        connected here, before the window's own), so a window whose slots change
        text outside the tabs when the page changes connects it once more after
        them: Run tests' summary box still held the old tab's text when this ran,
        and the Combination tab was measured 29 px too tall to fit when widened,
        on an xga screen (TASKS R256, the conformance matrix).

        The hints follow the page in view, so a taller page than the one the
        window opened on needs room when it is chosen. Every layout between here
        and the window is activated first: until Qt's next event-loop turn they
        still answer for the OLD page (the reason `SetupCenterDialog._grow_to_fit`
        gives). The fit only ever grows a window and stops at the screen, so a
        window the user made bigger is never shrunk.
        """
        self.updateGeometry()
        window = self.window()
        if not (isinstance(window, CenteredDialog) and window.isVisible()):
            return
        if window.isMaximized():
            return
        widget: QWidget | None = self.parentWidget()
        while widget is not None:
            layout = widget.layout()
            if layout is not None:
                layout.activate()
            widget = None if widget is window else widget.parentWidget()
        window._fit_content_to_screen()

    def _current_and_tallest(self, read: Callable[[QWidget], int]) -> tuple[int, int]:
        pages = [self.widget(i) for i in range(self.count())]
        values = [max(read(p), 0) for p in pages if p is not None]
        current = self.currentWidget()
        if not values or current is None:
            return 0, 0
        return max(read(current), 0), max(values)

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt override
        hint = super().sizeHint()
        current, tallest = self._current_and_tallest(lambda p: p.sizeHint().height())
        return QSize(hint.width(), hint.height() - tallest + current)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt override
        hint = super().minimumSizeHint()
        # As Qt reads a page's minimum: its own minimum height when one is set,
        # else its hint (`qSmartMinSize`), or the answer is short by the difference.
        current, tallest = self._current_and_tallest(
            lambda p: p.minimumHeight() or p.minimumSizeHint().height()
        )
        return QSize(hint.width(), hint.height() - tallest + current)

    def heightForWidth(self, width: int) -> int:  # noqa: N802 — Qt override
        whole = super().heightForWidth(width)
        if whole < 0:
            return whole
        inner = (
            max(width - (self.width() - self.currentWidget().width()), 1)
            if (self.currentWidget() is not None and self.width() > 0)
            else width
        )

        def for_width(page: QWidget) -> int:
            return (
                page.heightForWidth(inner)
                if page.hasHeightForWidth()
                else page.sizeHint().height()
            )

        current, tallest = self._current_and_tallest(for_width)
        return whole - tallest + current
