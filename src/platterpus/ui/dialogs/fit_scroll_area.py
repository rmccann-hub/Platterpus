"""Fitting a dialog to its content and to the screen: the fit, and the scroll area.

Split out of `centering.py` on 2026-09-23, and the fit itself followed on
2026-09-24, both times when that module passed the ~300-line cohesion heuristic.
The split is by job: `centering.py` PLACES a window (which screen, where on it)
and logs its lifecycle; this module SIZES one. The two halves here belong
together — :func:`fit_dialog_to_screen` reads :class:`FitScrollArea`'s size hint
and its :meth:`~FitScrollArea.unmet_height` — so a reader asking "why is this
dialog this tall?" finds the whole answer in one file.
"""

from __future__ import annotations

import math
from typing import Final

from PySide6.QtCore import QMargins, QRect, QSize, Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QLayout,
    QListView,
    QListWidget,
    QScrollArea,
    QSizePolicy,
    QStyleOptionViewItem,
    QTextBrowser,
    QWidget,
)

from platterpus.ui.dialogs.fit_reassert import height_cap

#: How many times :func:`fit_dialog_to_screen` re-measures a scrolling body after
#: growing the window. More than one because a scrollbar appearing or going changes
#: the width the text wraps at (see the loop for the measured case); a small fixed
#: number because each pass only grows the window and the screen caps it.
_UNMET_PASSES: Final[int] = 3

#: Kept clear on EACH side of every window the app fits to its screen, so the
#: window manager's frame lands on the screen too, with a visible gap beside it.
#:
#: **Why there is one at all (maintainer, 2026-10-05, KDD-41).** The fit used to
#: keep a chosen width up to the WHOLE screen, so a window exactly as wide as the
#: screen had its frame's side border off it: the release picker on a 1280 × 800
#: panel at 150 %, and Qt's own message boxes on any screen up to 1024 px wide.
#: Nothing was lost but the border and part of the layout margin, and the ruling
#: was that a window should still read as a window, not as a panel.
#:
#: **Why 16 px.** It has to hold the frame's side border, which is a few pixels
#: on common decorations (2 px on the offscreen platform the conformance matrix
#: renders on), with room to spare for a heavier theme; and it should cost little
#: on the smallest screen: 32 px is under 4 % of the narrowest one the matrix
#: measures (853 px, a 1280 × 800 panel at 150 %). It is also the number
#: `message_box_fit` already kept clear when it widens a box, so both kinds of
#: window are held to one value rather than two. Horizontal only: vertically the
#: larger `CenteredDialog.SCREEN_MARGIN_PX` already covers the title bar and the
#: panel.
SIDE_MARGIN_PX: Final[int] = 16

#: How far a window may be WIDENED, as a multiple of the width it chose, before
#: the fit settles for a scrolling body (the owner, 2026-11-30: *"the tools setup
#: and advanced start short and i need to resize again"*). Measured on 0.7.132 at
#: 150% text: Run tests opened 760 px wide on a 1920 px screen with 274 px of its
#: page behind a scrollbar, because the fit only ever grew a window downward and
#: stopped at the screen's height. Twice the chosen width keeps a 560 px dialog
#: under 1,120 px: wide enough to unwrap a status column, not a window the width of
#: the screen. Never past the screen less :data:`SIDE_MARGIN_PX` each side.
WIDEN_FACTOR: Final[float] = 2.0

#: The step the widening takes, in px. Each step is one layout pass; the widest
#: window measured (a 560 px dialog widened to 1,120) takes at most 14.
WIDEN_STEP_PX: Final[int] = 40

#: The dynamic property the fit leaves on a dialog: the widest it would have
#: widened it to. `tests/test_ui_conformance.py` reads it, so a body may scroll
#: only in a window already at both the height cap and this width.
WIDEN_LIMIT_PROPERTY: Final[str] = "_platterpus_fit_widen_limit"


class FitScrollArea(QScrollArea):
    """A scroll area that asks for ALL of its content, and scrolls only when the
    screen cannot give it that much.

    **Why not a plain `QScrollArea`.** A scroll area reports a small, arbitrary
    size hint of its own, because it is designed to be smaller than what it holds.
    `SettingsDialog._opening_size` exists entirely to work around that: a dialog
    sized from its hint opened showing a third of the form. This class answers the
    size hint with its CONTENT's full height, so the dialog around it sizes to
    the text like any other layout, and
    :meth:`CenteredDialog._fit_content_to_screen` caps it at the screen. On a big
    screen there is no scrollbar and it is invisible; on a small one the body
    scrolls and the buttons outside it stay reachable.

    Use it for a dialog BODY whose length is not ours to fix — the cyanrip build
    picker lists whatever builds the handshake record currently names, and that
    list grows. Keep the button box outside it. Never nest it inside another
    scroll surface: an inner surface with nothing left to scroll swallows the
    wheel (the v0.5.15 lesson in `DriveSetupDialog`).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # Without this the inner widget keeps its own size and the area shows it
        # at a fixed width, which reintroduces horizontal clipping.
        self.setWidgetResizable(True)
        # No sunken border: a framed box inside a dialog reads as a nested panel,
        # and this is meant to be invisible whenever everything fits.
        self.setFrameShape(QFrame.Shape.NoFrame)
        # Wrapped text never needs to scroll sideways; a horizontal bar here would
        # only ever mean the width arithmetic below was off by a pixel.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def _bar_width(self) -> int:
        # Reserved up front so the content is laid out at the width it will
        # actually get once the vertical bar appears; otherwise the text is
        # measured one bar too wide and comes out one line too short.
        return self.verticalScrollBar().sizeHint().width()

    def _content_height_for(self, width: int) -> int:
        """The height the content needs when this area is ``width`` wide.

        Deliberately NOT a `heightForWidth` override. Overriding the Qt pair
        (`hasHeightForWidth` + `heightForWidth`) was the first version, and a
        revert probe showed it was not load-bearing: the size hint below already
        carries the full content height, which is what the dialog's fit reads. An
        override nothing depends on is a second mechanism waiting to disagree
        with the first, so it went.
        """
        inner = self.widget()
        if inner is None:
            return super().sizeHint().height()
        inner_width = max(width - self._bar_width() - 2 * self.frameWidth(), 1)
        if inner.hasHeightForWidth():
            content = inner.heightForWidth(inner_width)
        else:
            content = inner.sizeHint().height()
        return content + 2 * self.frameWidth()

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt override
        inner = self.widget()
        if inner is None:
            return super().sizeHint()
        width = inner.sizeHint().width() + self._bar_width() + 2 * self.frameWidth()
        return QSize(width, self._content_height_for(width))

    def unmet_height(self) -> int:
        """How many pixels taller this area would have to be to stop scrolling.

        Read from the area's ACTUAL width, which is the whole point: the size hint
        above measures the content at its natural width, and a dialog that opened
        narrower than that wraps its text onto more lines than the hint counted.
        Found by `tests/test_ui_conformance.py` at 150% text on a 1024×768 screen:
        the build picker scrolled 63 px in a window with 99 px of screen left.
        `CenteredDialog._fit_content_to_screen` reads this after it has chosen a
        width, and grows the window by it (still capped at the screen).
        """
        inner = self.widget()
        if inner is None:
            return 0
        width = inner.width()
        need = inner.heightForWidth(width) if inner.hasHeightForWidth() else -1
        need = max(need, inner.minimumSizeHint().height())
        return max(0, need - self.viewport().height())

    def spare_height(self) -> int:
        """How many pixels shorter this area could be and still show everything,
        at its ACTUAL width (the twin of :meth:`unmet_height`)."""
        inner = self.widget()
        if inner is None:
            return 0
        width = inner.width()
        need = inner.heightForWidth(width) if inner.hasHeightForWidth() else -1
        need = max(need, inner.minimumSizeHint().height())
        return max(0, self.viewport().height() - need)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt override
        # Small on purpose: this is the widget that yields when there is not
        # enough screen, and a large minimum here would push the buttons off it.
        return QSize(super().minimumSizeHint().width(), 80)


def fit_dialog_to_screen(dialog: QDialog, avail: QSize, margin: int) -> None:
    """Give wrapped text the height it needs, and never outgrow the screen.

    **Why every dialog, and why here.** Qt sizes a new window from its size
    hint and then caps it at two-thirds of the screen (`adjustedSize`), and a
    word-wrapped `QLabel` will be squeezed below the height its own text needs
    rather than push the window taller — its minimum is one line. So on a
    short *logical* screen (a 1080p panel at 200% scaling is 540 px tall) the
    cyanrip build picker opened 360 px tall with every one of its five
    paragraphs cut off mid-sentence. Real-user report, 2026-09-23. Measured,
    not assumed: the picker came up at exactly two-thirds of a 540, 720 and
    800 px virtual screen, clipping 5, 1 and 1 labels.

    The two halves of the rule already existed, each in ONE dialog:
    `SettingsDialog` clamps itself to the screen, and `DriveSetupDialog`
    refuses to be shorter than its prose. The other thirteen had neither,
    which is `docs/testing.md` §5.o — a rule enforced at the place it was
    learned. So it lives on the base class now.

    **What it does**, on first show only:

    * width is kept, unless it is wider than the screen less
      :data:`SIDE_MARGIN_PX` on each side — or NARROWER than
      the content can be: a checkbox or a button cannot wrap, and a dialog
      that sets its own minimum size switches off the layout's minimum, so
      Qt no longer stops it being squeezed (the uninstall dialog's checkbox,
      at 150% text; found by the conformance matrix);
    * height grows to what the content needs AT THAT WIDTH (height-for-width,
      which is the number a wrapped label actually needs — `sizeHint` is
      computed at a different width and is the wrong number), and is capped
      at the screen;
    * an explicit minimum larger than the screen is lowered to fit, because a
      window the user cannot fully see has buttons they cannot reach.

    Content taller than the screen cannot be fitted by resizing; it has to
    scroll. That is what
    :class:`~platterpus.ui.dialogs.fit_scroll_area.FitScrollArea` is for; once
    the width is settled, the window also grows by whatever such an area
    still cannot show, because its size hint was measured at a different
    width. `tests/test_ui_conformance.py` is the gate: every rule, every
    window, every screen shape, theme and text size.
    """
    # `margin` is VERTICAL: it is for the taskbar and the title bar, which is
    # where a dialog loses its buttons. Sideways the much smaller
    # `SIDE_MARGIN_PX` is kept clear on each side, for the frame's border. This
    # used to keep a chosen width up to the whole screen, on the grounds that
    # shrinking a dialog to make room for a margin would override a size it
    # chose; the maintainer ruled the other way on 2026-10-05 (KDD-41), because
    # a window as wide as the screen has its frame off it.
    max_w = max(avail.width() - 2 * SIDE_MARGIN_PX, 320)
    max_h = height_cap(avail, margin)
    if dialog.minimumWidth() > max_w:
        dialog.setMinimumWidth(max_w)
    if dialog.minimumHeight() > max_h:
        dialog.setMinimumHeight(max_h)
    layout = dialog.layout()
    content_min_w = layout.totalMinimumSize().width() if layout is not None else 0
    if dialog.minimumWidth() < min(content_min_w, max_w):
        # So the user cannot drag it narrower than its content, either.
        dialog.setMinimumWidth(min(content_min_w, max_w))
    width = min(max(dialog.width(), dialog.minimumWidth()), max_w)
    if dialog.hasHeightForWidth():
        need = dialog.heightForWidth(width)
    else:
        need = dialog.sizeHint().height()
    height = min(max(dialog.height(), need), max_h)
    if (width, height) != (dialog.width(), dialog.height()):
        dialog.resize(width, height)
    if dialog.property(WIDEN_LIMIT_PROPERTY) is None:
        # Set once, from the width the window chose on its FIRST fit, so a refit
        # (a status line that changed, a tab switched) never compounds it.
        dialog.setProperty(WIDEN_LIMIT_PROPERTY, min(max_w, int(width * WIDEN_FACTOR)))
    if layout is None:
        return
    if height < max_h:
        _grow_by_unmet(dialog, layout, width, max_h)
    _widen_until_it_fits(dialog, layout, max_w, max_h)


def _unmet(dialog: QDialog, layout: QLayout) -> int:
    """How much of the tallest scrolling body is still hidden, after a layout pass."""
    layout.activate()
    return max(
        (a.unmet_height() for a in dialog.findChildren(FitScrollArea)), default=0
    )


def _grow_by_unmet(dialog: QDialog, layout: QLayout, width: int, max_h: int) -> None:
    """Grow the window down by whatever a scrolling body still hides, to the cap.

    The second pass, at the real width: a scrolling body whose size hint was
    measured at another width may still be short of its content.

    **Repeated, because growing the window can change the width the text gets.**
    Found by the conformance matrix on 2026-09-28, when round 28's close left the
    build picker with one row instead of two: at 150% text on a 1024x768 screen
    the body was measured 42 px short with no scrollbar showing, the window grew
    by 42, and the scrollbar that had appeared in the meantime took 14 px of
    width, so the text wrapped onto another line and came up 21 px short again.
    Measuring once assumed the width stays put; it does not while a scrollbar can
    come or go. Bounded: each pass only ever grows the window, the cap stops it
    at the screen, and three passes settle every case the matrix measures.
    """
    for _ in range(_UNMET_PASSES):
        unmet = _unmet(dialog, layout)
        grown = min(dialog.height() + unmet, max_h)
        if not unmet or grown <= dialog.height():
            break
        dialog.resize(width, grown)


def _settle_height_at(dialog: QDialog, layout: QLayout, width: int, max_h: int) -> None:
    """After widening made everything fit: give back the height wider text no longer needs.

    The window grew to the height cap before it widened, so without this it kept
    the capped height at a width where its content needs less, and sat AT the cap
    with empty space below its body: Run tests with one more Combination tick-box
    reached the 1,036 px cap of a 1,100 px screen (2026-12-04). The spare height is
    read from each scrolling body at its REAL width (the dialog's own
    height-for-width measures the body at its natural width, which is wrong once
    the window widened), never below the dialog's minimum, then the first fit's
    grow pass runs again in case the smaller height brought a scrollbar back.
    """
    layout.activate()
    spares = [a.spare_height() for a in dialog.findChildren(FitScrollArea)]
    if not spares:
        return
    target = max(dialog.height() - min(spares), dialog.minimumHeight())
    if target < dialog.height():
        dialog.resize(width, target)
        _grow_by_unmet(dialog, layout, width, max_h)


def _widen_until_it_fits(
    dialog: QDialog, layout: QLayout, max_w: int, max_h: int
) -> None:
    """At the height cap and still scrolling: widen, to the narrowest width that fits.

    **Why the fit widens now** (the owner, 2026-11-30). Growing downward was the
    whole fit, so a window whose content outgrew the screen's height scrolled at
    the width it chose, with the rest of the screen empty beside it: Run tests at
    150% text hid 274 px of its page on a 1080p screen, and Setup & Updates' status
    column, 560 px wide, wraps every new line it gains (TASKS R248 added two). The
    user had to widen it by hand, every time. Text that wraps less needs less
    height, so widening is what can stop the scroll; growing down cannot.

    Only ever WIDER, in :data:`WIDEN_STEP_PX` steps, up to the dialog's
    :data:`WIDEN_LIMIT_PROPERTY` (:data:`WIDEN_FACTOR` times its chosen width,
    never past the screen). It stops at the first width where nothing is hidden;
    if none within the limit is enough, the content is too tall for the screen
    however it wraps, and the window goes back to the width it chose: a wider
    window that still scrolls is only a bigger window. A window the user made
    wider is never narrowed.
    """
    if dialog.height() < max_h - 1 or _unmet(dialog, layout) == 0:
        return
    limit = min(int(dialog.property(WIDEN_LIMIT_PROPERTY) or max_w), max_w)
    chosen = width = dialog.width()
    first_fit = 0
    while width < limit:
        width = min(width + WIDEN_STEP_PX, limit)
        dialog.resize(width, max_h)
        if _unmet(dialog, layout) == 0:
            first_fit = first_fit or width
            _settle_height_at(dialog, layout, width, max_h)
            if dialog.height() < max_h - 1:
                return  # the narrowest width that fits BELOW the cap
    if first_fit:  # it fits only at the cap: the narrowest width that fits at all
        dialog.resize(first_fit, max_h)
    else:  # no width within the limit was enough
        dialog.resize(chosen, max_h)
    _unmet(dialog, layout)


class DocumentSizedBrowser(QTextBrowser):
    """A text view that asks for the height its document needs at a given width.

    A plain ``QTextBrowser`` asks for the same small size whatever it holds, so
    the shared fit (`fit_dialog_to_screen`, which every
    `CenteredDialog` runs: R259) had nothing to grow About for, and About, hard
    sized at 560 x 460, showed its text in a 300 px box with the Ripper section
    scrolled out of view (gap G10, TASKS R283). Answering height-for-width with
    the document's own height lets the fit size the window from its content; on
    a screen too short for it, the fit stops at the screen and this view scrolls.
    """

    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(parent)
        policy = self.sizePolicy()
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 — Qt override
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 — Qt override
        # Measured on a copy, so asking never re-lays-out the document on screen.
        # At the width left beside a scroll bar: a bar shown before the window
        # grew narrows the text, which then wraps taller than the full width's
        # measure (14 px short of About's text, measured), so the bar would stay.
        frame = 2 * self.frameWidth()
        bar = self.verticalScrollBar().sizeHint().width()
        document = self.document().clone()
        document.setTextWidth(max(width - frame - bar, 1))
        return math.ceil(document.size().height()) + frame

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt override
        # Measured at the width this view will really have, never only at
        # QTextBrowser's default hint (about 256 px). The fit can ask before the
        # layout has given the view its width; at 256 px About's text wraps so
        # tall that the window jumped to the screen's cap, in one CI job of three
        # (PR #604, Python 3.12). The window's own width, less its layout's
        # margins, is set before it is shown (About resizes to its width first).
        width = max(super().sizeHint().width(), self.width())
        window = self.window()
        if window is not self:
            layout = window.layout()
            margins = layout.contentsMargins() if layout is not None else QMargins()
            width = max(width, window.width() - margins.left() - margins.right())
        return QSize(width, self.heightForWidth(width))


#: The shortest a list row may be: the accessibility floor for anything a person
#: points at (CLAUDE.md's code conventions: 24 px).
_ROW_FLOOR_PX: Final[int] = 24

#: A width no row is longer than, at which a wrapped list's rows are one line.
_UNWRAPPED_PX: Final[int] = 100_000

#: The width a wrapped list asks for before its layout gives it one. A window is
#: first measured at this width, so it decides how many lines of text its height is
#: worked out for: at 480 (TASKS R284) Run tests' 25th row put it at a 1,100 px
#: screen's cap; at 800 every row and most of the text beside it needs fewer lines
#: (TASKS R523). A window that opens narrower still wraps, as before.
_LIST_PREFERRED_WIDTH_PX: Final[int] = 800

#: The narrowest a wrapped list may be made, on a small screen or by hand.
_LIST_MINIMUM_WIDTH_PX: Final[int] = 240


class RowsWrappedList(QListWidget):
    """A list whose rows wrap to its width and which is as tall as its rows.

    **Why** (gap G11, TASKS R284). Run tests' pre-built list showed each test's
    title and its worked-out length on one line, and the longest (*Full
    acceptance — about 17–27 h, plus your disc changes, plus the damaged disc's
    hard tracks …*) was 852 px in a 716 px list: cut off behind a sideways scroll
    bar. Qt's ``setWordWrap`` alone does not fix it, because a list in list mode
    measures its rows without a width, so they never wrap. This list gives every
    row the width it really has and lets the item delegate wrap the text there,
    the same measurement the delegate paints with, and it answers
    height-for-width with the sum of its rows, like a wrapped label, so the
    dialog's fit gives it exactly the height its rows need. No scroll bar of its
    own in either direction: a dialog's body is its one scroll surface
    (`fit_scroll_area`'s docstring).
    """

    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.setUniformItemSizes(False)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        #: The text width the rows were last measured at, so a resize that does
        #: not change it re-measures nothing.
        self._measured_at: int = -1

    def _row_heights(self, width: int) -> list[int]:
        """Each row's height with its text wrapped at ``width`` (the viewport's)."""
        heights: list[int] = []
        for row in range(self.count()):
            option = QStyleOptionViewItem()
            self.initViewItemOption(option)
            # A valid rect is what tells the style to wrap at this width; its
            # height is not read.
            option.rect = QRect(0, 0, max(width, 1), 100_000)
            hint = self.itemDelegate().sizeHint(
                option, self.indexFromItem(self.item(row))
            )
            heights.append(max(_ROW_FLOOR_PX, hint.height()))
        return heights

    def _viewport_width_for(self, width: int) -> int:
        return max(width - 2 * self.frameWidth(), 1)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 — Qt override
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 — Qt override
        rows = self._row_heights(self._viewport_width_for(width))
        # The 4 px is Qt's own slack below the last row (`setFixedHeight` used it
        # here before, measured): without it the last row's bottom edge is cut.
        return sum(rows) + 2 * self.frameWidth() + 4

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt override
        width = max(self.width(), _LIST_PREFERRED_WIDTH_PX)
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt override
        # A LOWER BOUND: every row on one line, as at an unlimited width. The
        # layout asks height-for-width for the height it really gives. Measured
        # at the list's own width instead, it was asked before the layout had
        # given one (Qt's 100 px default), so every row wrapped many times and
        # Run tests opened at the screen's cap with 25 px to spare (R284).
        return QSize(_LIST_MINIMUM_WIDTH_PX, self.heightForWidth(_UNWRAPPED_PX))

    def fit_rows(self) -> None:
        """Give every row the height its text needs at the list's width now."""
        width = self.viewport().width()
        if width == self._measured_at:
            return
        self._measured_at = width
        for row, height in enumerate(self._row_heights(width)):
            item = self.item(row)
            if item is not None:
                item.setSizeHint(QSize(width, height))
        self.updateGeometry()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 — Qt override
        super().resizeEvent(event)
        self.fit_rows()
