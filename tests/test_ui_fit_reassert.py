"""A dialog never ends up smaller than its content needs, on any window manager (R259).

The owner's report of 2026-12-04 on 0.7.133 under KDE Plasma 6: Setup & Updates
opened 560 px wide and about 132 px tall inside its frame, its minimum, with its
body scrolled out of sight; on this code it opens at 560 x 563 on a bare X server
and under Weston, so KDE's window manager answered with the minimum. And the
owner's rule: *"it doesnt matter when the window was opened, we expect correct
screens for any repo, any windows manager, and without changes due to what opened
when"*.

So the fit's size is the dialog's minimum (every window manager honours a
window's minimum), and a window-system resize below it is asked back whenever it
comes. These tests make the window manager's move themselves: resizing the
dialog's native window (``windowHandle().resize``) goes through the platform
plugin and comes back as a SPONTANEOUS resize event, which is what a window
manager's answer is, and it bypasses the minimum the way a manager that ignores
the hint would. Reverted, the shrink test fails exactly as the screenshot did.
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
from platterpus.ui.dialogs.fit_scroll_area import FitScrollArea

_PROSE = (
    "Everything about keeping Platterpus and its ripper healthy, in one place. "
    "Each check runs in the background and reports back here or in its own "
    "window. "
) * 8


def _dialog() -> tuple[CenteredDialog, QLabel]:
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
    return dialog, label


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


def test_the_fitted_size_is_the_minimum_every_window_manager_honours(
    shown: list[QWidget],
) -> None:
    """The timing-free half: once fitted, the dialog's minimum height is its fitted height,
    so a window manager that answers with "the minimum", as KDE's did, gives the
    right size whenever the dialog opened."""
    dialog, _ = _dialog()
    fitted = _show(shown, dialog)
    assert dialog.minimumSize().height() == fitted.height()
    assert fitted.height() > 200, "the premise: more height than the 132 px KDE gave"


def test_a_window_system_shrink_is_asked_back_whenever_it_comes(
    shown: list[QWidget], caplog: pytest.LogCaptureFixture
) -> None:
    """The owner's screenshot, reproduced, and not only at opening: a window
    manager that ignores the minimum hands the dialog 132 px; the dialog asks for
    its size again, now and seconds later alike, and the log names both sizes."""
    dialog, _ = _dialog()
    fitted = _show(shown, dialog)
    with caplog.at_level(logging.INFO, logger="platterpus.ui.dialogs.fit_reassert"):
        _window_system_resizes(dialog, QSize(fitted.width(), 132))
        assert dialog.size() == fitted, "the shrink at opening stood"
        time.sleep(0.5)
        _window_system_resizes(dialog, QSize(fitted.width(), 132))
        assert dialog.size() == fitted, "a later shrink stood: timing still matters"
    assert any(
        "the window system gave" in r.getMessage()
        and "Setup & Updates" in r.getMessage()
        for r in caplog.records
    ), "the shrink and the ask are logged, so a person's report carries the numbers"


def test_the_person_can_still_make_a_dialog_bigger_and_it_stays_resizable(
    shown: list[QWidget],
) -> None:
    """A size the person chooses above the minimum stands, and a refit that
    changes nothing does not turn it into a minimum: the window can go back down
    to the fit."""
    dialog, label = _dialog()
    fitted = _show(shown, dialog)
    bigger = QSize(fitted.width() + 120, fitted.height() + 80)
    _window_system_resizes(dialog, bigger)
    assert dialog.size() == bigger
    label.setText(_PROSE)  # a status line "changed" to the same text
    dialog._fit_content_to_screen()
    _settle()
    assert dialog.minimumSize().height() == fitted.height(), (
        "the person's size became a minimum"
    )
    _window_system_resizes(dialog, fitted)
    assert dialog.size() == fitted


def test_content_that_grows_raises_the_minimum_with_it(shown: list[QWidget]) -> None:
    """A refit that grows the window for longer text raises the floor to the new
    size, so the longer text is never lost to a window manager either."""
    dialog, label = _dialog()
    fitted = _show(shown, dialog)
    label.setText(_PROSE * 2)
    dialog._fit_content_to_screen()
    _settle()
    assert dialog.height() > fitted.height(), "the premise: the refit grew it"
    assert dialog.minimumSize().height() == dialog.height()


def test_a_refusing_window_manager_is_asked_twice_then_left(
    shown: list[QWidget],
) -> None:
    """Two asks in a row at most; a manager that keeps refusing would only flicker."""
    dialog, _ = _dialog()
    fitted = _show(shown, dialog)
    asks = 0
    original = dialog.resize

    def counting_resize(*args: object) -> None:
        nonlocal asks
        asks += 1
        original(*args)  # type: ignore[call-overload]  # QWidget.resize's two forms

    dialog.resize = counting_resize  # type: ignore[method-assign]  # test seam
    handle = dialog.windowHandle()
    assert handle is not None
    for _ in range(fit_reassert.MAX_REASSERTS + 3):
        handle.resize(QSize(fitted.width(), 132))
        QApplication.processEvents()
    _settle()
    assert asks <= fit_reassert.MAX_REASSERTS + 1


def test_every_other_window_is_asked_back_through_the_app_wide_filter(
    shown: list[QWidget],
) -> None:
    """Not only our own dialogs: a message box Qt builds (fixed by Qt at the size
    its text needs) is asked back by the filter the app installs for every
    window, when a window manager ignores its minimum."""
    from PySide6.QtWidgets import QMessageBox

    from platterpus.ui.dialogs.auto_center import DialogCenterFilter

    app = QApplication.instance()
    assert isinstance(app, QApplication)
    watcher = DialogCenterFilter()
    app.installEventFilter(watcher)
    try:
        box = QMessageBox(QMessageBox.Icon.Information, "Report this drive", _PROSE)
        fitted = _show(shown, box)
        assert box.minimumSize().height() >= fitted.height() > 132, (
            "the premise: Qt fixes a box at the size its text needs"
        )
        _window_system_resizes(box, QSize(fitted.width(), 132))
        assert box.size() == fitted
    finally:
        app.removeEventFilter(watcher)


def test_the_pure_rule() -> None:
    """Only a spontaneous resize below the minimum is answered, the answer only
    grows the short side, and the floor never falls."""
    minimum = QSize(560, 564)
    assert fit_reassert.wanted_after(
        QSize(560, 132), minimum, spontaneous=True, maximized=False
    ) == QSize(560, 564)
    assert fit_reassert.wanted_after(
        QSize(700, 132), minimum, spontaneous=True, maximized=False
    ) == QSize(700, 564)
    for spontaneous, maximized, size in (
        (False, False, QSize(560, 132)),
        (True, True, QSize(560, 132)),
        (True, False, QSize(600, 600)),
    ):
        assert (
            fit_reassert.wanted_after(
                size, minimum, spontaneous=spontaneous, maximized=maximized
            )
            is None
        )
    assert fit_reassert.floor_for(QSize(500, 700), QSize(560, 132)) == QSize(560, 700)
