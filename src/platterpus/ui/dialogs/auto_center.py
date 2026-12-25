"""An application-wide event filter that centres dialogs on the main window.

:class:`~platterpus.ui.dialogs.centering.CenteredDialog` only helps dialogs that
*subclass* it. The most common first-run prompts — the "add to menu" offer, the
shortcut prompt, update prompts — are plain ``QMessageBox`` static calls, which
can't subclass anything and so still popped up on whatever screen the compositor
chose (real-user report on a multi-monitor desktop, 0.4.4). Installing one
filter on the ``QApplication`` catches *every* dialog's first show — including
``QMessageBox`` and ``QFileDialog`` — and centres it over the window the user is
looking at.

Like all our centring, this is best-effort: under native Wayland clients can't
position themselves (the app prefers XWayland, where ``move()`` works), so there
it's a harmless no-op. ``CenteredDialog`` instances are skipped — they already
centre themselves, so we don't fight them.

**How "already centred" is remembered — and why it changed twice.** A dialog
must be placed on its FIRST show only; re-showing it shouldn't yank it back to
the middle after the user dragged it. So something has to remember which dialogs
we've handled. The mark now lives *on the dialog itself* (a Qt dynamic
property), not in a table on the filter — see :data:`CENTERED_PROPERTY` for the
full reasoning and the two earlier designs it replaces.
"""

from __future__ import annotations

import logging
from typing import Final

from PySide6.QtCore import QEvent, QObject, QSize
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

from platterpus.ui.dialogs.centering import CenteredDialog, center_on_anchor
from platterpus.ui.dialogs.fit_reassert import ask_back_if_shrunk
from platterpus.ui.dialogs.fit_scroll_area import SIDE_MARGIN_PX
from platterpus.ui.dialogs.message_box_fit import fit_message_box
from platterpus.ui.dialogs.open_windows import note_shown
from platterpus.ui.dialogs.quiet_presentation import (
    hold_modality,
    input_is_blocked,
    keep_under_the_program_in_front,
    mark_show_without_activating,
    note_input,
    note_window_activated,
    note_window_shown,
    release_modality,
)
from platterpus.ui.dialogs.stacking import (
    placement_anchor,
    stack_above_window_it_blocks,
)

log = logging.getLogger(__name__)

#: The person's own input, which makes a window's activation theirs (R346).
_INPUT_EVENTS: Final[frozenset[QEvent.Type]] = frozenset(
    {QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress}
)

#: Name of the Qt *dynamic property* we stamp on a dialog once we have placed it.
#:
#: This is the whole "have I seen this dialog?" mechanism, and it deliberately
#: keeps **no state on the filter at all**. Two earlier designs did, and both
#: were wrong in instructive ways:
#:
#: 1. ``set[int]`` of ``id(obj)`` — **BUG-10**. Dialogs are transient: a
#:    ``QMessageBox`` is built, shown, closed and freed, and CPython promptly
#:    hands the freed address to the *next* object. So a later, brand-new dialog
#:    inherited an earlier one's id, matched the stale entry, and was treated as
#:    "already centred" — i.e. it opened wherever the compositor felt like, which
#:    is the exact bug this filter exists to fix. (Measured, not theoretical: 50
#:    sequential ``QMessageBox`` objects created and dropped in a loop reuse the
#:    *same* id all 50 times, so the old filter centred exactly one of them.)
#:
#: 2. ``weakref.WeakSet`` of the dialogs — it fixed BUG-10, but it **measures the
#:    wrong lifetime**. A PySide QObject is really two objects: the Python
#:    wrapper and the C++ ``QObject``, and they die independently. A weakref is
#:    attached to the *wrapper*, so the WeakSet entry disappears when Python
#:    stops referencing the dialog — not when Qt destroys it. Whenever the C++
#:    side goes first (a parent being deleted, ``deleteLater()``,
#:    ``shiboken6.delete()``), the wrapper lives on as an invalidated husk, the
#:    weakref stays alive, and **the entry silently persists for a dialog that no
#:    longer exists**. That is BUG-10's failure mode arriving by a second route:
#:    stale bookkeeping that can shadow a later dialog. The old test only ever
#:    passed because ``del box`` happened to drop the last *Python* reference —
#:    it never exercised the case the filter actually meets at runtime, where Qt
#:    owns and destroys the dialog.
#:
#:    (For the record, so nobody "fixes" this back: holding a weakref to a PySide
#:    object is *supported* — shiboken gives ``SbkObject`` a ``weakreflist`` and
#:    clears it at a safe point during dealloc. The objection is semantic, not a
#:    crash. Separately, the only way to *prove* an entry had vanished was a
#:    forced ``gc.collect()`` in the test, and on CPython ≤ 3.11 a cyclic
#:    collection can begin inside any C-extension allocation — including partway
#:    through shiboken's multi-step teardown — which makes a suite-wide
#:    ``gc.collect()`` a detonator for unrelated latent damage. CPython 3.12
#:    moved collection to bytecode boundaries, which is why such crashes tend to
#:    show up on the 3.11 leg alone and *look* like they belong to whichever test
#:    called ``gc.collect()``.)
#:
#: A dynamic property has neither failure mode. Qt stores it inside the
#: ``QObject``, so the mark is *born and destroyed with the dialog*: there is no
#: table to go stale, nothing to invalidate, and no id to be recycled — a fresh
#: dialog is always unmarked no matter what address it landed on. It costs one
#: hash lookup, needs no weakrefs, and touches no other object's lifetime.
#:
#: (A plain Python attribute on the wrapper — ``obj._platterpus_centered = True``
#: — would be monkey-patching a foreign object, which the project style forbids,
#: and it can be *lost*: PySide may discard and rebuild a wrapper while the C++
#: object lives on. The Qt property is stored on the C++ side, which is the
#: lifetime we actually mean.)
#:
#: Qt reserves dynamic-property names beginning with ``_q_``; this one is
#: namespaced to the project so it cannot collide with Qt's or another library's.
CENTERED_PROPERTY: str = "_platterpus_centered"


def has_been_centered(dialog: QWidget) -> bool:
    """Return whether *this exact dialog object* has already been placed by us.

    Reads the mark back off the widget. An unmarked widget returns ``None`` from
    ``property()``, which is falsey — so a brand-new dialog is always "not yet
    centred" without us having to pre-register anything.
    """
    try:
        return bool(dialog.property(CENTERED_PROPERTY))
    except RuntimeError:
        # PySide raises RuntimeError("Internal C++ object already deleted") when a
        # Python wrapper outlives its C++ QObject. We can't place a widget that no
        # longer exists, so answer "already handled" and let the caller skip it.
        # Qt only delivers events to live objects, so this shouldn't be reachable
        # — but placement is cosmetic and must never take the application down.
        return True


def mark_as_centered(dialog: QWidget) -> None:
    """Stamp the "we placed this one" mark on *dialog*.

    Setting a dynamic property makes Qt send the widget a
    ``DynamicPropertyChange`` event, which comes straight back through this very
    filter. That is harmless and free: the filter's first test rejects anything
    that isn't a ``Show``.
    """
    try:
        dialog.setProperty(CENTERED_PROPERTY, True)
    except RuntimeError:
        # Same wrapper-outlived-its-C++-object case as above. Failing to record
        # the mark only costs a re-centre if the dialog is ever shown again, so
        # swallowing it is safe — and far better than an exception escaping into
        # Qt's event delivery.
        pass


def fit_plain_dialog(dialog: QDialog, avail: QSize, margin: int) -> None:
    """Fit a dialog that is not a `CenteredDialog` — every one Qt builds for us.

    A `QMessageBox` gets `message_box_fit.fit_message_box`. Anything else (the
    update's `QProgressDialog`, Qt's own file dialog) is only ever made SMALLER,
    and only when it is bigger than the screen allows: these dialogs size
    themselves well, and the one failure worth correcting is a window whose
    buttons, or whose frame, are off the screen.
    """
    if isinstance(dialog, QMessageBox):
        fit_message_box(dialog, avail, margin)
        return
    # Sideways, the same `SIDE_MARGIN_PX` every fitted window keeps clear for
    # its frame's border (KDD-41).
    width = min(dialog.width(), max(avail.width() - 2 * SIDE_MARGIN_PX, 120))
    height = min(dialog.height(), max(avail.height() - margin, 120))
    if (width, height) != (dialog.width(), dialog.height()):
        dialog.resize(width, height)


def fit_before_centring(dialog: QDialog) -> None:
    """Fit a dialog Qt built for us to its screen, BEFORE it is centred.

    The order is the fix. Qt delivers a dialog's Show event before a
    ``QMessageBox`` has sized itself, so centring first placed every box as Qt's
    640-wide placeholder and let it grow downward off the screen (measured:
    640 × 70 at the Show event, 480 × 392 a moment later). Fitting first runs Qt's
    sizing and caps it at the screen, so the centring that follows places the box
    the user will actually see. Details: `message_box_fit.py`.

    The screen is the one :func:`center_on_anchor` will centre on — the anchor
    window's, from the same :func:`placement_anchor` — so the size and the place are decided against the same screen.
    Never raises: sizing is cosmetic, like placement, and an exception escaping a
    Qt event filter would reach the crash dialog for every box the app opens.
    """
    try:
        anchor = placement_anchor(dialog)
        screen = (
            (anchor.screen() if anchor is not None else None)
            or dialog.screen()
            or QApplication.primaryScreen()
        )
        if screen is None:
            return
        fit_plain_dialog(
            dialog, screen.availableGeometry().size(), CenteredDialog.SCREEN_MARGIN_PX
        )
    except Exception:  # noqa: BLE001 — sizing is cosmetic, never fatal
        log.exception(
            "could not fit %s to its screen; it opens at Qt's own size",
            type(dialog).__name__,
        )


class DialogCenterFilter(QObject):
    """Fits each top-level dialog to its screen on every show, and centres it over
    the active window on its first.

    Deliberately **stateless**: everything it needs to know about a dialog is
    stored on that dialog (see :data:`CENTERED_PROPERTY`). One instance is
    installed on the ``QApplication`` for the whole session, so "no per-dialog
    bookkeeping" also means "nothing that grows for the life of the app".

    **A traceback full of this filter's first line is not a recursion** (TASKS
    R118). It sees every event of the app, so when some other Python override of
    a Qt virtual raises (a ``closeEvent``, say), PySide keeps that exception
    pending while Qt finishes the operation, and each call to this filter in the
    meantime fails on ``event.type()`` with it, adding one frame. 0.7.115's log
    showed 65+ such frames; measured, the filter was never entered twice at once
    (``tests/test_close_never_raises.py``). Look below these frames for the
    override that raised.
    """

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 — Qt API
        # Cheapest check first: only Show and a window's Resize are interesting.
        # This is also what makes marking free: the DynamicPropertyChange event
        # that mark_as_centered triggers is rejected right here.
        kind = event.type()
        # A modal window shown while another program is in front is mapped
        # without Qt's modality, so it cannot ask for focus; its windows behind
        # refuse the person's input here instead (`quiet_presentation`, the
        # owner's word of 2026-12-09). Free while no such window is open.
        if input_is_blocked(obj, event):
            return True
        # Who brought a window forward (TASKS R346): the person's own click or
        # key, remembered per window, or nobody, which is logged.
        if kind in _INPUT_EVENTS and event.spontaneous() and isinstance(obj, QWidget):
            note_input(obj)
            return False
        if kind == QEvent.Type.WindowActivate:
            if isinstance(obj, QWidget) and obj.isWindow():
                note_window_activated(obj)
            return False
        if kind == QEvent.Type.Hide:
            if isinstance(obj, QWidget) and obj.isWindow():
                release_modality(obj)
            return False
        if kind == QEvent.Type.Resize:
            # Any top-level window the window system shrank below its minimum is
            # asked back (R259); a `CenteredDialog` does it in its resizeEvent.
            if (
                isinstance(obj, QWidget)
                and obj.isWindow()
                and not isinstance(obj, CenteredDialog)
                and isinstance(event, QResizeEvent)
            ):
                ask_back_if_shrunk(obj, event.size(), spontaneous=event.spontaneous())
            return False
        if kind != QEvent.Type.Show:
            return False
        # Any window, dialog or not, in a scripted run or while another program
        # is in front: shown without taking focus, and a modal one without the
        # modality that makes Qt ask for focus (`quiet_presentation`; both are
        # no-ops otherwise). A child widget has no window of its own to mark.
        if isinstance(obj, QWidget) and obj.isWindow():
            # Newest is on top (R432); not one the desktop brings back.
            if not event.spontaneous():
                note_shown(obj)
            mark_show_without_activating(obj)
            hold_modality(obj)
            # Named in the log, and kept under the program in front (R346).
            note_window_shown(obj)
            keep_under_the_program_in_front(obj)
        if isinstance(obj, QDialog):
            # Every dialog, every show: a question opened over another window
            # of ours is stacked above that window, not only above its parent
            # (TASKS R96, `stacking.py`). A `CenteredDialog` asks again in its
            # own showEvent, which is harmless: the second call finds it done.
            stack_above_window_it_blocks(obj)
            # CenteredDialog already self-centres; don't double-handle it — and
            # don't mark it either, since the mark means "*we* placed this".
            if not isinstance(obj, CenteredDialog) and not has_been_centered(obj):
                mark_as_centered(obj)
                # Size first, THEN place: see `fit_before_centring` for the
                # measured case that put a box's buttons below the screen.
                fit_before_centring(obj)
                center_on_anchor(obj)
            elif not isinstance(obj, CenteredDialog):
                # Shown AGAIN: fitted again, never moved. The box may be on
                # another screen now, and a fit made for the first one (a label
                # widened past this screen's limit, a text area sized for its
                # height) does not fit this one (TASKS, D4, 2026-10-05). Where
                # the user left it is still theirs to keep.
                fit_before_centring(obj)
        # Never consume the event — we only observe it.
        return False
