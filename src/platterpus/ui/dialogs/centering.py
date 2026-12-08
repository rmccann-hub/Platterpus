"""A QDialog base that centres itself on its parent window, and fits its content
and the screen, when first shown.

Real-user report (2026-06-30): on a multi-monitor desktop a first-run modal
popped up on a *different* screen from the main window, so the (application-
modal) window correctly refused all input but the user couldn't see why — it
looked frozen and unclickable. Qt/KDE place a new top-level on the screen under
the cursor or the primary screen, not necessarily over the window the user is
looking at.

Centring every dialog on its parent window puts the prompt where the user's
attention already is. It's best-effort: a no-op under native Wayland (clients
can't position themselves — the app prefers XWayland, where ``move()`` works),
and a no-op in headless tests that construct a dialog but never show it.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from platterpus.ui.dialogs import fit_reassert as fit
from platterpus.ui.dialogs.fit_scroll_area import SIDE_MARGIN_PX, fit_dialog_to_screen
from platterpus.ui.dialogs.quiet_presentation import bring_to_front
from platterpus.ui.dialogs.stacking import (
    stack_above_window_it_blocks,
    window_it_blocks,
)

log = logging.getLogger(__name__)


def _clamp_to(frame: QRect, avail: QRect, side_margin: int = 0) -> QRect:
    """Slide `frame` (never resize it) so it lies fully within `avail`.

    Pure and side-effect-free so it's unit-testable without a display. If the
    dialog fits, its edge is pushed just inside the nearest boundary it overran;
    if it's somehow larger than the available area, its top-left is pinned to the
    top-left so at least the title bar and buttons stay reachable. This is the
    guard that keeps a dialog centred on a window near a screen edge — or at a
    global coordinate XWayland reports oddly on a multi-monitor/scaled desktop —
    from landing partly or fully off-screen (real-user "dialog off screen").

    Up to ``side_margin`` is kept clear on the left and the right too — as much
    of it as the frame's width leaves room for, equally on both sides
    (2026-10-05, KDD-41). The reason is the frame itself: a window is placed on
    its first show, usually before the window manager has decorated it, so the
    `frame` measured here is often just the window, and a window slid flush
    against the screen's edge then has its border off it. The fit
    (`fit_scroll_area.SIDE_MARGIN_PX`) leaves room for this margin on both
    sides; this is what keeps a window centred on an anchor near the edge from
    giving that room back.
    """
    r = QRect(frame)
    inset = max(0, min(side_margin, (avail.width() - r.width()) // 2))
    avail = avail.adjusted(inset, 0, -inset, 0)
    # QRect.right() == left + width - 1, so the largest left that still fits is
    # avail.right() - width + 1.
    if r.width() <= avail.width():
        left = min(max(r.left(), avail.left()), avail.right() - r.width() + 1)
    else:
        left = avail.left()
    if r.height() <= avail.height():
        top = min(max(r.top(), avail.top()), avail.bottom() - r.height() + 1)
    else:
        top = avail.top()
    r.moveTo(left, top)
    return r


def placement_anchor(widget: QWidget) -> QWidget | None:
    """The window `widget` is centred over: the window it blocks, else its parent's.

    **Why the window it blocks comes first (the owner's report, 2026-12-08:**
    *"the windows asking yes or no show up on different monitor screens and are
    out of order"*). An application-modal question freezes every window of ours
    until it is answered, and `stacking.stack_above_window_it_blocks` already
    stacks it above the window the user was in (TASKS R96). But it was still
    CENTRED over its parent, the main window. With the main window on one monitor
    and the window in use (the setup wizard, Setup & Updates, Run tests) on
    another, the question opened on the far monitor while the window in front of
    the user refused every click. Where a question is stacked and where it is
    placed must be the same window, so both read `stacking.window_it_blocks`.

    Only for an application-modal dialog, as for the stacking: a window-modal or
    modeless one blocks nothing but its own window, so it stays over its parent.
    ``None`` means there is no window to centre on (the caller centres on a
    screen). Never raises; a dialog whose C++ object is gone has no anchor.
    """
    try:
        if widget.windowModality() == Qt.WindowModality.ApplicationModal:
            blocked = window_it_blocks(widget)
            if blocked is not None:
                return blocked
        parent = widget.parentWidget()
        return parent.window() if parent is not None else QApplication.activeWindow()
    except RuntimeError:
        return None


def center_on_anchor(widget: QWidget) -> None:
    """Place `widget` over the window it blocks, clamped on-screen, and raise it.

    Moves the dialog to the centre of :func:`placement_anchor` (the window it
    blocks, else its parent window, else the active window or the screen), clamps it fully onto the visible screen, then raises it to the front
    and gives it focus — so it opens where the user is looking, fully visible, and
    not buried behind other windows.

    Best-effort and never raises: a no-op under native Wayland (clients can't
    position themselves — the app prefers XWayland, where ``move()`` works) and
    in headless tests that construct a dialog but never show it. Shared by
    :class:`CenteredDialog` and the app-wide ``auto_center`` filter (which
    catches ``QMessageBox`` and other dialogs that don't subclass this).
    """
    try:
        anchor = placement_anchor(widget)
        frame = widget.frameGeometry()
        if anchor is not None and anchor is not widget:
            frame.moveCenter(anchor.frameGeometry().center())
        else:
            screen = widget.screen() or QApplication.primaryScreen()
            if screen is None:
                return
            frame.moveCenter(screen.availableGeometry().center())
        # Clamp to whichever screen the centred position lands on (screenAt
        # returns None when the point is off ALL screens — exactly the bug — so
        # fall back to the anchor's/widget's screen and pull the dialog back on).
        center = frame.center()
        screen = (
            QApplication.screenAt(center)
            or (anchor.screen() if anchor is not None else None)
            or widget.screen()
            or QApplication.primaryScreen()
        )
        if screen is not None:
            frame = _clamp_to(frame, screen.availableGeometry(), SIDE_MARGIN_PX)
        widget.move(frame.topLeft())
        # Said in the log, so the order and the place of every question can be
        # read back from a user's log.txt: the owner's report of 2026-12-08 could
        # not be, because nothing recorded where a box opened.
        log.info(
            "dialog %r placed over %r on screen %r",
            widget.windowTitle(),
            anchor.windowTitle() if anchor is not None else None,
            screen.name() if screen is not None else None,
        )
        # Surface it to the FRONT and give it focus. Centring alone isn't enough:
        # a real-user report had the (correctly parented) prompt open on the main
        # window's monitor but BEHIND other windows, so it looked like nothing
        # happened until they clicked the main window to raise its child. raise_()
        # fixes the stacking; activateWindow() gives it keyboard focus. Best-effort
        # — the compositor may override under focus-stealing prevention. Not
        # in a scripted run: `bring_to_front` explains why.
        bring_to_front(widget)
    except Exception:  # noqa: BLE001, S110 — placement is cosmetic, never fatal
        pass


def _result_word(result: int) -> str:
    """``"accepted"`` / ``"rejected or closed"`` / the raw code.

    Qt maps a window-manager close and ``Esc`` onto ``Rejected``, so those two are
    genuinely indistinguishable at this level and the wording says so instead of
    picking one. A custom ``done(N)`` code is reported verbatim rather than
    bucketed into "rejected", which would be a claim we do not have.
    """
    if result == QDialog.DialogCode.Accepted:
        return "accepted"
    if result == QDialog.DialogCode.Rejected:
        return "rejected or closed"
    return f"result={result}"


class CenteredDialog(QDialog):
    """``QDialog`` that moves itself over its parent window on first show.

    It also **logs its own lifecycle** — presented, and closed with which result.
    That is not decoration. A modal dialog stops the whole application until the
    user answers it, so from a log's point of view "waiting for a human" and
    "wedged" are the same silence — and the maintainer closed the app during one
    of those silences (96 seconds, 2026-08-05) because it *"looked hung"*. The
    release picker's call site logged nothing on any branch: not opened, not
    waiting, not accepted, not cancelled. So the artifact could not answer even
    the first question, whether the dialog had been put on screen at all.

    The lines live **here**, on the shared base, rather than at the one call site
    that was found wanting — ``docs/testing.md`` §5.o, *enforce a rule across the
    codebase, not at the place it was learned*. Every dialog in the app inherits
    from this class, so every one of them now leaves a trace, and a future modal
    cannot reintroduce the hole by forgetting.

    ``showEvent`` fires when Qt actually maps the window, which makes its line
    *evidence the dialog was presented* — a stronger claim than a log line before
    ``exec()``, which only proves we asked.
    """

    _centered_once: bool = False
    _width_floor_applied: bool = False

    #: The width a dialog gets when it does not choose one.
    #:
    #: **Word-wrapped prose with no width is an unpredictable dialog.** A
    #: `QLabel` with `setWordWrap(True)` has a height-for-width policy, so with no
    #: width to wrap to Qt takes one from whatever else is in the layout — and in
    #: this app that is usually a `QRadioButton` or a `QCheckBox`, whose label
    #: does NOT wrap. The dialog therefore ends up as wide as its longest
    #: unwrappable line, and the paragraphs reflow to that: a build label like
    #: `approved: 2cce60d (platterpus-fork-g2cce60d)` stretches the whole window,
    #: while a dialog with no such control collapses and goes very tall.
    #: Real-user report, 2026-09-21, on the cyanrip build picker: *"window sizing
    #: is wrong."*
    #:
    #: 560 px matches the settled dialogs: the setup wizard opens at 580 with a
    #: 480 minimum, the uninstaller and drive setup are in the same band. Chosen
    #: to sit inside that range rather than invent a number.
    #:
    #: **A MINIMUM, not a fixed size**, and only applied when the subclass has not
    #: set one — so a dialog that knows its own shape keeps it, and this is a
    #: floor for the ones that never thought about it rather than a value imposed
    #: on the ones that did. `CLAUDE.md`'s *"an explicit size is a size you own"*
    #: cuts both ways: the four dialogs that set nothing were not exercising Qt's
    #: default deliberately, they had simply never been sized.
    DEFAULT_MINIMUM_WIDTH: int = 560

    #: Kept clear of the panel/taskbar and the window frame. The value Settings
    #: measured for the same job (`SettingsDialog._SCREEN_MARGIN_PX`):
    #: `availableGeometry` excludes reserved struts on most desktops but not the
    #: frame Qt adds around the dialog, and an OK button sitting exactly on the
    #: screen edge is the same defect in a milder form.
    SCREEN_MARGIN_PX: int = 64

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 — Qt override
        # Applied HERE rather than in `__init__` because a subclass populates its
        # layout after calling `super().__init__()`, so at construction time there
        # is nothing to measure and `minimumWidth()` is still Qt's placeholder.
        # First show is the first moment the question "did this dialog choose a
        # width?" has a real answer.
        if not self._width_floor_applied:
            self._width_floor_applied = True
            if (
                self.minimumWidth() < self.DEFAULT_MINIMUM_WIDTH
                and not self.isMaximized()
            ):
                self.setMinimumWidth(self.DEFAULT_MINIMUM_WIDTH)
            if not self.isMaximized():
                self._fit_content_to_screen()
        super().showEvent(event)
        # On EVERY show, before the first-show-only placement: a question opened
        # over another window of ours is stacked above that window (TASKS R96).
        stack_above_window_it_blocks(self)
        if self._centered_once:
            return
        self._centered_once = True
        # INFO, not DEBUG: this must be in a default-level log, because the user
        # who needs it is the one who could not tell a prompt from a freeze.
        log.info(
            "dialog presented: %s (%r) — the app now waits for the user",
            type(self).__name__,
            self.windowTitle(),
        )
        center_on_anchor(self)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 — Qt override
        # A window system that shrinks us below the content's size is asked back.
        super().resizeEvent(event)
        fit.ask_back_if_shrunk(self, event.size(), spontaneous=event.spontaneous())

    def available_screen_size(self) -> QSize:
        """Usable area of the screen this dialog is on, or a small fallback.

        A method so a test can constrain it, and the same shape as
        `SettingsDialog.available_screen_size`, which this generalises. The
        fallback is deliberately SMALL: guessing big on a headless or odd-screen
        host would reproduce the very bug the fit exists to prevent, while a dialog
        that opens smaller than it needed to is merely scrollable.
        """
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return QSize(1024, 720)
        return screen.availableGeometry().size()

    def _fit_content_to_screen(self) -> None:
        """Size to the content and the screen — see :func:`fit_dialog_to_screen`.

        A window already placed that a refit made bigger (a status line that
        grew, a taller tab, the fit widening it) is slid back onto the screen,
        never moved further: Setup & Updates, widened on a 1280 x 800 screen
        after it opened, ran 19 px off the right edge (CI, 2026-11-30).
        """
        before = self.size()
        fit_dialog_to_screen(self, self.available_screen_size(), self.SCREEN_MARGIN_PX)
        if not self._centered_once or self.size() != before:
            # What the fit chose for the content is the floor (R259).
            self.setMinimumSize(fit.floor_for(self.size(), self.minimumSize()))
        if not (self._centered_once and self.isVisible() and self.size() != before):
            return
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            # The frame from the window's own size and its decoration's margins:
            # `frameGeometry()` can still hold the size from before the resize.
            handle = self.windowHandle()
            m = handle.frameMargins() if handle is not None else None
            grow = QSize(m.left() + m.right(), m.top() + m.bottom()) if m else QSize()
            frame = QRect(self.frameGeometry().topLeft(), self.size() + grow)
            placed = _clamp_to(frame, screen.availableGeometry(), SIDE_MARGIN_PX)
            if placed.topLeft() != self.frameGeometry().topLeft():
                self.move(placed.topLeft())

    def done(self, result: int) -> None:
        """Log how the dialog closed, then close it.

        ``done`` is the single funnel Qt routes ``accept()``, ``reject()``, the
        window-manager close button and ``Esc`` through, so one override here
        covers every exit — which a pair of ``accepted``/``rejected`` connections
        would not.
        """
        log.info(
            "dialog closed: %s (%r) — %s",
            type(self).__name__,
            self.windowTitle(),
            _result_word(result),
        )
        super().done(result)
