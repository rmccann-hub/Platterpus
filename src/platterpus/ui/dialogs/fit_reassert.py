"""Keep a dialog at least as big as its content needs, on any window manager (R259).

**Why this exists** (the owner, 2026-12-04, on 0.7.133 under KDE Plasma 6:
*"look at these screens, not sized right"*, and then: *"it doesnt matter when the
window was opened, we expect correct screens for any repo, any windows manager,
and without changes due to what opened when … for every window/screen opened"*).
Setup & Updates came up 560 px wide and about 132 px tall inside its frame,
exactly the dialog's MINIMUM size, with its whole body scrolled out of sight. Our
fit had asked for more: on this code the same dialog opens at 560 x 564 with
nothing hidden on a bare X server (Xvfb) and under a real Wayland compositor
(Weston). KDE's window manager answered the new window with its minimum size
instead of the size it asked for, and Qt took the answer.

**The rule, with no timing in it.** The height a fit chooses for a dialog's
content becomes its minimum height (its width already has one: the content's own
minimum width) (`centering.CenteredDialog` raises the minimum whenever a fit
sizes the window: on first show, and when a refit grows it for content that grew),
capped at the screen like the fit itself. Every window manager reads a window's
minimum size and will not place or resize it below that, so an answer of "the
minimum" is now the right size, whenever the dialog opened and whatever opened
it. The person can still make any dialog bigger; a size they choose is never
turned into a minimum, because a refit that changes nothing sets nothing. On a
screen too small for the content the fit stops at the screen and the body
scrolls, as before.

**And for a window manager that ignores the minimum.** A resize from the window
system (a *spontaneous* event, never one of our own ``resize()`` calls) that
leaves the dialog below its minimum is asked back, logged at INFO with both
sizes. No grace period: the person cannot drag a window below its minimum, so a
size below it can only come from the window system. At most
:data:`MAX_REASSERTS` asks in a row, because a window manager that refuses twice
will refuse a third time and looping would only flicker; a resize that lands at
or above the minimum resets the count.
"""

from __future__ import annotations

import logging
from typing import Final

from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import QWidget

log = logging.getLogger(__name__)

#: The Qt property a window's count of asks in a row is kept under: on the
#: window itself, so the app-wide filter that calls this stays stateless.
ASKS_PROPERTY: Final[str] = "platterpus_shrink_asks"

#: The most asks in a row for one dialog. A resize at or above the minimum
#: resets the count, so a later shrink is asked back again.
MAX_REASSERTS: Final[int] = 2


def floor_for(fitted: QSize, current_minimum: QSize) -> QSize:
    """The minimum a dialog keeps after a fit chose ``fitted``.

    The HEIGHT the fit chose becomes the floor; the width keeps the minimum it
    has, which the fit already set to the content's own minimum width
    (`fit_scroll_area.fit_dialog_to_screen`). Narrowing a window stays the
    person's to do, and text then wraps onto more lines: the Settings window
    narrowed to 560 px wraps its rows instead of scrolling sideways. What KDE
    took was height, which is the one side no layout floors for wrapped text.
    """
    return QSize(
        current_minimum.width(), max(fitted.height(), current_minimum.height())
    )


def below_minimum(now_size: QSize, minimum: QSize) -> bool:
    """Whether ``now_size`` is smaller than ``minimum`` in either direction."""
    return now_size.width() < minimum.width() or now_size.height() < minimum.height()


def wanted_after(
    now_size: QSize, minimum: QSize, *, spontaneous: bool, maximized: bool
) -> QSize | None:
    """The size to ask for after a resize to ``now_size``, or None to leave it.

    None unless the resize came from the window system and left the dialog below
    its minimum in either direction. The answer only grows the short side.
    """
    if not spontaneous or maximized or not below_minimum(now_size, minimum):
        return None
    return QSize(
        max(now_size.width(), minimum.width()),
        max(now_size.height(), minimum.height()),
    )


def describe_shrink(title: str, given: QSize, minimum: QSize) -> str:
    """The INFO line for a window system that gave less than the dialog needs."""
    return (
        f"dialog {title!r}: the window system gave {given.width()}x{given.height()}, "
        f"below the {minimum.width()}x{minimum.height()} its content needs; "
        "asking again for that size"
    )


def ask_back_if_shrunk(window: QWidget, size: QSize, *, spontaneous: bool) -> None:
    """After ``window`` was resized to ``size``: ask back its minimum if the window
    system left it below that. Every top-level window of the app reaches this:
    a `CenteredDialog` from its own ``resizeEvent``, every other window (message
    boxes, the update's progress dialog, the main window) from the app-wide
    `auto_center.DialogCenterFilter`. The ask is queued with ``window`` as its
    context, so a window closed in the meantime is simply not asked.
    """
    minimum = window.minimumSize()
    if not below_minimum(size, minimum):
        window.setProperty(ASKS_PROPERTY, 0)
        return
    want = wanted_after(
        size, minimum, spontaneous=spontaneous, maximized=window.isMaximized()
    )
    asks = window.property(ASKS_PROPERTY)
    asked = asks if isinstance(asks, int) else 0
    if want is None or asked >= MAX_REASSERTS:
        return
    window.setProperty(ASKS_PROPERTY, asked + 1)
    log.info(describe_shrink(window.windowTitle(), size, want))
    QTimer.singleShot(0, window, lambda: window.resize(want))
