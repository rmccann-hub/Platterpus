"""Hold a dialog at the size it was fitted to while the window system places it.

**Why this exists** (the owner, 2026-12-04, on 0.7.133 under KDE Plasma 6:
*"look at these screens, not sized right"*). Setup & Updates came up 560 px wide
and about 132 px tall inside its frame, which is exactly the dialog's MINIMUM
size, with its whole body scrolled out of sight. Our fit had asked for more:
measured on this code, the same dialog opens at 560 × 564 with nothing hidden on
a bare X server (Xvfb) and under a real Wayland compositor (Weston). So the size
was lost between the fit and the first frame, in the hand-over to KDE's window
manager, which gave the new window a smaller size than the one it was asked for,
and Qt took it.

The fit itself runs once, in ``showEvent`` (`centering.CenteredDialog`), which is
before the window system has answered. Nothing ran after the answer, so a smaller
answer stood. This module is the after: for a short grace period after the first
show, a resize that came FROM the window system (a *spontaneous* event, never one
of our own ``resize()`` calls) and left the dialog smaller than its fit is asked
back, at most :data:`MAX_REASSERTS` times. Both the shrink and the ask are logged
at INFO, so the log a person sends with a report carries the numbers.

**Why it cannot fight the person.** Only spontaneous resizes inside
:data:`GRACE_S` of the first show are looked at, and only toward the fitted size:
nobody drags a window edge in the first three seconds (the window may open while the app is busy starting up, so the answer can come late), a resize the person
makes later is never touched, and the window is only ever asked to GROW back to
what it was fitted to, never past it. A maximised window is left alone.

Pure state plus two small entry points, so `CenteredDialog` stays small and the
rule can be tested without a window manager: the test sends the spontaneous
resize a window manager would.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Final

from PySide6.QtCore import QSize

log = logging.getLogger(__name__)

#: How long after the first show a window-system resize is treated as placement,
#: not as the person's own drag. Placement answers within a few event-loop turns.
GRACE_S: Final[float] = 3.0

#: The most times one dialog asks for its fitted size back. A window manager that
#: refuses twice will refuse a third time; looping would only flicker.
MAX_REASSERTS: Final[int] = 2


@dataclass
class FitHold:
    """What one dialog was fitted to, and how much of its grace is left.

    ``fitted`` is the size the last fit chose (it only grows: a status line that
    lengthens refits the window bigger); ``shown_at`` is ``time.monotonic()`` at
    the first show, or None before it.
    """

    fitted: QSize = field(default_factory=QSize)
    shown_at: float | None = None
    reasserts: int = 0

    def record_fit(self, size: QSize, *, first_show: bool) -> None:
        """The fit chose ``size``; on the first show the grace period starts."""
        self.fitted = QSize(
            max(self.fitted.width(), size.width()),
            max(self.fitted.height(), size.height()),
        )
        if first_show and self.shown_at is None:
            self.shown_at = time.monotonic()

    def wanted_after(
        self, now_size: QSize, *, spontaneous: bool, maximized: bool
    ) -> QSize | None:
        """The size to ask for after a resize to ``now_size``, or None to leave it.

        None unless the resize came from the window system, inside the grace
        period, with asks left, and left the dialog smaller than its fit in
        either direction. The answer never shrinks a side the window already has.
        """
        if not spontaneous or maximized or self.shown_at is None:
            return None
        if self.fitted.isEmpty() or self.reasserts >= MAX_REASSERTS:
            return None
        if time.monotonic() - self.shown_at > GRACE_S:
            return None
        if (
            now_size.width() >= self.fitted.width()
            and now_size.height() >= self.fitted.height()
        ):
            return None
        return QSize(
            max(now_size.width(), self.fitted.width()),
            max(now_size.height(), self.fitted.height()),
        )


def describe_shrink(title: str, given: QSize, fitted: QSize) -> str:
    """The INFO line for a window system that gave less than the fit asked."""
    return (
        f"dialog {title!r}: the window system gave {given.width()}x{given.height()} "
        f"after it was fitted to {fitted.width()}x{fitted.height()}; asking again "
        "for the fitted size"
    )
