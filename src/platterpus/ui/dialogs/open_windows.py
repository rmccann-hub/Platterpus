"""Which window of ours is on top: the order they were shown in (TASKS R432).

**Why Qt cannot be asked.** ``QApplication.activeModalWidget()`` names the newest
modal window Qt knows of. Since 2026-12-10 a window shown while another program
is in front, or during a scripted run, has its modality taken off so that it
cannot take the keyboard (:func:`quiet_presentation.hold_modality`), and Qt then
does not count it at all. Everything that asked Qt "is a question open?" was
told no, and everything that asked "which one is on top?" got the first window
Qt happened to list, in no order a person would recognise. Two results, both on
the owner's computer:

* 2026-12-23 21:01:53: the release picker, which waits while another window is
  in use, opened over *Set up drive*, which was open;
* 2026-12-25: a test run's ``cancel`` closed the release picker instead of the
  window the step before it had opened, one window was left on screen for the
  rest of the section, and the run stopped at the disc it then could not name.

So each window is stamped with a number as it is shown (:func:`note_shown`, from
the app-wide filter in ``auto_center.py``), and the newest visible one is the one
on top. **Modal** is read from the widget, whose own modality stays set while its
window's is held.

The stamp is a Qt dynamic property, so it is born and destroyed with the window
(``auto_center.CENTERED_PROPERTY`` says why a table of windows is the wrong
place). A window never stamped, because the filter is not installed (most tests),
counts as oldest, and Qt's own answer decides between such windows, as before.
GUI thread only.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Final

from PySide6.QtWidgets import QApplication, QWidget

log = logging.getLogger(__name__)

#: The dynamic property holding a window's place in the order. Qt reserves names
#: beginning ``_q_``; this one is ours.
SHOWN_ORDER_PROPERTY: Final[str] = "_platterpus_shown_order"

#: The last number given out. GUI thread only.
_last_shown: int = 0


def note_shown(window: QWidget) -> None:
    """``window`` is being shown by the app: it is the newest now. Never raises."""
    global _last_shown
    _last_shown += 1
    try:
        window.setProperty(SHOWN_ORDER_PROPERTY, _last_shown)
    except RuntimeError:  # its C++ side is already gone: nothing is on screen
        log.debug("could not stamp a window whose C++ side is already gone")


def shown_order(window: QWidget) -> int:
    """``window``'s place in the order; 0 when it was never stamped."""
    try:
        order = window.property(SHOWN_ORDER_PROPERTY)
    except RuntimeError:
        return 0
    return order if isinstance(order, int) else 0


def newest[W: QWidget](windows: Iterable[W]) -> W | None:
    """The one shown last, or None. Between windows never stamped, the first."""
    return max(windows, key=shown_order, default=None)


def newest_modal(excluding: QWidget | None = None) -> QWidget | None:
    """The newest modal window on screen, whether or not Qt counts it as one.

    ``excluding`` is a window asking about the others, such as a dialog being
    shown now (``stacking.window_it_blocks``).
    """
    qt_says = QApplication.activeModalWidget()
    modal = [
        window
        for window in QApplication.topLevelWidgets()
        if window is not qt_says and window.isModal() and window.isVisible()
    ]
    if qt_says is not None:
        modal.insert(0, qt_says)  # first, so it wins between unstamped windows
    return newest(window for window in modal if window is not excluding)
