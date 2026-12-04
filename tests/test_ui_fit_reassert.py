"""A dialog the window system shrinks while placing it asks for its fitted size back (R259).

The owner's report of 2026-12-04 on 0.7.133 under KDE Plasma 6: Setup & Updates
opened 560 px wide and about 132 px tall inside its frame, its minimum, with its
body scrolled out of sight. On this code it opens at 560 x 563 on a bare X server
and under Weston, so the size was lost in the hand-over to KDE's window manager.

These tests make the window manager's move themselves: resizing the dialog's
native window (``windowHandle().resize``) goes through the platform plugin and
comes back as a SPONTANEOUS resize event, which is what a window manager's answer
is. Reverted, the first test fails exactly as the screenshot did: the dialog stays
at 560 x 132. The others pin what the fix must not do: touch a resize of ours,
touch the person's own resize after placement, or loop.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from platterpus.ui.dialogs import fit_reassert
from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.ui.dialogs.fit_reassert import MAX_REASSERTS, FitHold
from platterpus.ui.dialogs.fit_scroll_area import FitScrollArea

_PROSE = (
    "Everything about keeping Platterpus and its ripper healthy, in one place. "
    "Each check runs in the background and reports back here or in its own "
    "window. "
) * 8


def _dialog() -> CenteredDialog:
    """A `CenteredDialog` with a scrolling body of wrapped prose, as Setup & Updates."""
    dialog = CenteredDialog(None)
    dialog.setWindowTitle("Setup & Updates")
    outer = QVBoxLayout(dialog)
    area = FitScrollArea(dialog)
    body = QWidget(area)
    inner = QVBoxLayout(body)
    label = QLabel(_PROSE)
    label.setWordWrap(True)
    inner.addWidget(label)
    area.setWidget(body)
    outer.addWidget(area)
    return dialog


@pytest.fixture
def shown(qapp: QApplication) -> Iterator[list[QWidget]]:
    """Windows a test showed, closed afterwards whatever happened."""
    windows: list[QWidget] = []
    yield windows
    for window in windows:
        window.close()


def _settle(rounds: int = 30) -> None:
    for _ in range(rounds):
        QApplication.processEvents()
        time.sleep(0.005)


def _show(windows: list[QWidget], dialog: QWidget) -> QSize:
    windows.append(dialog)
    dialog.show()
    _settle()
    return dialog.size()


def _window_system_resizes(dialog: QWidget, size: QSize) -> None:
    """What a window manager does: resize the native window, not the widget."""
    handle = dialog.windowHandle()
    assert handle is not None
    handle.resize(size)
    _settle()


def test_a_window_system_shrink_at_placement_is_asked_back(
    shown: list[QWidget], caplog: pytest.LogCaptureFixture
) -> None:
    """The owner's screenshot, reproduced: the window manager hands the dialog its
    minimum size just after it opens. The dialog asks for its fitted size again,
    and the log says what it was given and what it asked for."""
    dialog = _dialog()
    fitted = _show(shown, dialog)
    minimum = dialog.minimumSize()
    assert fitted.height() > minimum.height() + 100, "the premise: a fit above minimum"
    with caplog.at_level(logging.INFO, logger="platterpus.ui.dialogs.centering"):
        _window_system_resizes(dialog, QSize(fitted.width(), minimum.height()))
    assert dialog.size() == fitted, (
        f"the window manager's {fitted.width()}x{minimum.height()} stood; "
        f"the fit asked for {fitted.width()}x{fitted.height()}"
    )
    assert any(
        "the window system gave" in r.getMessage()
        and "Setup & Updates" in r.getMessage()
        for r in caplog.records
    ), "the shrink and the ask are logged, so a person's report carries the numbers"


def test_a_resize_of_our_own_is_never_reverted(shown: list[QWidget]) -> None:
    """Only the window system's answers are watched: a `resize()` from our code
    (a smaller window a caller chose) stands."""
    dialog = _dialog()
    fitted = _show(shown, dialog)
    smaller = QSize(fitted.width(), fitted.height() - 100)
    dialog.resize(smaller)
    _settle()
    assert dialog.size() == smaller


def test_the_persons_own_resize_after_placement_stands(
    shown: list[QWidget], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A window-system resize after the grace period is the person's drag, and is
    left alone, smaller than the fit or not."""
    monkeypatch.setattr(fit_reassert, "GRACE_S", 0.0)
    dialog = _dialog()
    fitted = _show(shown, dialog)
    smaller = QSize(fitted.width(), fitted.height() - 150)
    time.sleep(0.01)
    _window_system_resizes(dialog, smaller)
    assert dialog.size() == smaller


def test_it_asks_at_most_twice_and_never_loops(shown: list[QWidget]) -> None:
    """A window manager that keeps refusing is asked twice, then left alone."""
    dialog = _dialog()
    fitted = _show(shown, dialog)
    small = QSize(fitted.width(), dialog.minimumSize().height())
    for _ in range(MAX_REASSERTS + 2):
        _window_system_resizes(dialog, small)
    assert dialog._fit_hold().reasserts == MAX_REASSERTS


def test_the_hold_only_grows_and_never_asks_past_the_fit() -> None:
    """The pure rule: the fit recorded only grows; the answer keeps any side the
    window already has, never asks beyond the fit, and needs a spontaneous resize
    inside the grace period."""
    hold = FitHold()
    hold.record_fit(QSize(560, 564), first_show=True)
    hold.record_fit(QSize(500, 400), first_show=False)
    assert hold.fitted == QSize(560, 564)
    assert hold.wanted_after(QSize(560, 132), spontaneous=True, maximized=False) == (
        QSize(560, 564)
    )
    assert hold.wanted_after(QSize(700, 132), spontaneous=True, maximized=False) == (
        QSize(700, 564)
    )
    assert (
        hold.wanted_after(QSize(560, 132), spontaneous=False, maximized=False) is None
    )
    assert hold.wanted_after(QSize(560, 132), spontaneous=True, maximized=True) is None
    assert hold.wanted_after(QSize(600, 600), spontaneous=True, maximized=False) is None
    assert (
        FitHold().wanted_after(QSize(1, 1), spontaneous=True, maximized=False) is None
    )
