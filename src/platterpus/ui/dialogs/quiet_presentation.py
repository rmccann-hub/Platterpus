"""Windows that appear without taking focus or jumping to the front.

A scripted run opens and closes dozens of dialogs over hours. Before this, each
one was raised and given the keyboard (``centering.center_on_anchor``), taking it
from whatever the person was doing in another program. The owner's word,
2026-11-24 (TASKS R195): *"they should run on their own ... and also not
interrupt a user with bringing windows and things to the front."*

One process-wide switch, :func:`present_quietly`: on for a ``--run-script``
launch from its first window (``app.py``), and for any scripted run while it
runs (``uiscript/unanswered_dialog_guard.py``). While it is on, every window is
shown without activating (the app-wide filter in ``auto_center.py`` calls
:func:`mark_show_without_activating`), and :func:`bring_to_front`, the one place
the app asks for the front, does nothing.

**And whenever another program is in front** (the owner, 2026-12-09: *"stop it
from stealing focus from other windows ... stop all from doing that"*). The same
treatment applies to every window the app shows while the person is working in
another program, scripted run or not (:func:`another_program_is_in_front`).

**Why a modal window needs more than the flag.** Qt's X11 plugin, which the app
uses on Plasma (XWayland, `app.py`), asks the window manager to activate every
*modal* window it maps, whatever the flag says: ``QXcbWindow::show()`` ends with
``if (QGuiApplication::modalWindow() == window()) requestActivateWindow();``
(qtbase 6.11, ``src/plugins/platforms/xcb/qxcbwindow.cpp:755``). That request
carries a fresh timestamp, and KWin grants it whenever the window in front
belongs to a native Wayland program, whose user time it holds as 0
(``X11Window::allowWindowActivation``, kwin ``src/x11window.cpp:4366``, Plasma
6.5). So the owner's other window lost the keyboard to each question of a run.
Qt decides "modal" from the window's modality at the moment it maps it, which is
after the widget's Show event (qtbase 6.11 ``qwidget.cpp:8129-8132``, then
``qwindow.cpp:409``). So :func:`hold_modality` clears the window's own
modality in that event, Qt maps it as an ordinary window that does not ask for
focus, and :func:`input_is_blocked` does what modality would have done: it
refuses the person's clicks and keys to the windows behind it until it closes.
Coming back to Platterpus hands the keyboard to the newest such window, as Qt's
modality would (:func:`note_application_state`).

**Which windows came forward, by name (TASKS R346).** The owner's watcher of
2026-12-10 saw the keyboard go to Platterpus five times in a run with nothing in
the log, and windows appear stacked over other programs, which an activation
watcher cannot see. So, while windows must not take focus, every window of ours
that becomes active with no click or key in it first, and every window shown,
is logged with its title and class (:func:`note_window_activated`,
:func:`note_window_shown`) and kept for the run's bundle (:func:`front_events`).

**And whether it took the keyboard from another program** (TASKS R414). In the
owner's run of 2026-12-22 the main window was recorded 15 times, each straight after
a window of ours closed, which is also what the desktop does while Platterpus is the
program in use. Qt's application state tells the two apart
(:func:`_taken_from_another_program`): an activation that ends a stretch in which
no window of ours had the keyboard is ``activated``; focus moving between our own
windows is ``refocused``, and took nothing from anyone.

**And none is stacked over the program in front.** A window shown while another
program is in front is lowered as soon as it is mapped
(:func:`keep_under_the_program_in_front`): every window of ours is the transient
of the main window, and the window manager keeps a transient above the window it
belongs to, so lowering it puts it directly over Platterpus and under the
program the person is using, with nothing to set on the desktop (PLANNING §9.2,
the owner's rule of 2026-12-10). Coming back to Platterpus brings it up with the
main window.

Split out of ``centering.py`` to keep that module about placing dialogs.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QWindow
from PySide6.QtWidgets import QWidget

log = logging.getLogger(__name__)

#: True while windows must appear WITHOUT taking focus or jumping to the front:
#: a `--run-script` launch, and any scripted run while it runs (the owner,
#: 2026-11-24: *"they should run on their own ... and also not interrupt a user
#: with bringing windows and things to the front"*). A scripted run opens and
#: closes dozens of dialogs; with this off, each one took the keyboard from
#: whatever the person was doing in another program. A plain module flag, read
#: and written on the GUI thread only. Set through :func:`present_quietly`.
_present_quietly: bool = False

#: The window property Qt's X11 (xcb) plugin reads at the moment it maps a
#: window: true sends `_NET_WM_USER_TIME` 0, which tells the window manager
#: "this window was not asked for by a click; do not give it focus". It is how
#: `Qt.WA_ShowWithoutActivating` reaches the window manager, set here directly
#: as well because the attribute alone is copied to the window only when the
#: native window is created, and a dialog shown a second time already has one.
SHOW_WITHOUT_ACTIVATING_PROPERTY: str = "_q_showWithoutActivating"

#: True once the app has been the one in front at least once. Before that, at
#: launch, the app is "inactive" only because its first window has not appeared
#: yet: the person just started it and expects it in front, so a window shown
#: then is not treated as interrupting another program. Set by
#: :func:`note_application_state`, GUI thread only.
_been_in_front: bool = False

#: Windows shown modal while not taking focus, oldest first, each with the
#: modality :func:`hold_modality` took off its window and puts back on hide.
#: A list, not a set: the newest is the one that gets the keyboard back, and the
#: one whose modality decides first, as Qt's own list does. GUI thread only.
_held: list[tuple[QWidget, Qt.WindowModality]] = []

#: The person's input that modality refuses to a window behind a modal one: a
#: click, a key, the wheel, a right-click menu, a touch, and the title bar's
#: close button (Qt ignores a close for a blocked window too). Only SPONTANEOUS
#: events, ones that came from the window system, are refused, as Qt refuses
#: them; code that calls a widget directly is not input.
_REFUSED_INPUT: Final[frozenset[QEvent.Type]] = frozenset(
    {
        QEvent.Type.MouseButtonPress,
        QEvent.Type.MouseButtonRelease,
        QEvent.Type.MouseButtonDblClick,
        QEvent.Type.Wheel,
        QEvent.Type.KeyPress,
        QEvent.Type.KeyRelease,
        QEvent.Type.ContextMenu,
        QEvent.Type.TouchBegin,
        QEvent.Type.Close,
    }
)


#: How long after a click or key in a window its activation still counts as the
#: person's own: a window manager activates on the press, and Qt may deliver the
#: activation a little before or after the press itself.
_INPUT_GRACE_S: Final[float] = 2.0

#: How long after an activation it is judged, so a press delivered just after
#: the activation it caused still counts as the person's.
_JUDGE_AFTER_MS: Final[int] = 500

#: How long the application may be without the keyboard while it passes from one
#: window of ours to another. When a window closes, the window manager can take the
#: keyboard from it a moment before giving it to the next, and Qt then reports the
#: application inactive in between, with no other program involved (TASKS R414).
_OWN_WINDOWS_GAP_S: Final[float] = 0.5

#: The most front events kept for a bundle; the first ones are what matter, and a
#: run that shows a window every minute for twelve hours must not grow without end.
_MAX_FRONT_EVENTS: Final[int] = 500


@dataclass(frozen=True)
class FrontEvent:
    """One window of ours that came forward, or could have, while it must not."""

    #: UTC, ISO-8601, to the second (records are in UTC: CLAUDE.md).
    at: str
    #: ``activated`` (it took the keyboard from another program, no click or key in
    #: it first), ``refocused`` (Platterpus already had the keyboard), ``shown`` (it
    #: appeared) or ``lowered`` (put under the program in front).
    what: str
    title: str
    class_name: str

    def line(self) -> str:
        return f"{self.at}  {self.what:<9}  {self.class_name}: {self.title!r}"


#: What :func:`note_window_activated`, :func:`note_window_shown` and
#: :func:`keep_under_the_program_in_front` recorded, oldest first. GUI thread only.
_front_events: list[FrontEvent] = []

#: Monotonic seconds when the application last lost the keyboard; None while it has
#: it, and before it ever had it. GUI thread only.
_left_front_at: float | None = None
#: How long it had been without the keyboard when it last got it back, and when that
#: was: what an activation in the same moment ended. GUI thread only.
_away_s: float = 0.0
_returned_at: float = 0.0

#: Name of the Qt dynamic property that holds, on a top-level window itself, the
#: monotonic seconds of the person's last click or key in it (:func:`note_input`).
#:
#: On the window, not in a dict keyed by ``id(window)`` (TASKS R378): CPython
#: hands a freed window's address to the next object of its size, so a window
#: shown within :data:`_INPUT_GRACE_S` of a clicked one closing inherited that
#: click, and its unasked activation went unrecorded. Seen in CI on 2026-12-16
#: (PR #635); the same trap ``auto_center.CENTERED_PROPERTY`` records as BUG-10.
#: A property dies with the window's C++ side, so nothing stale can outlive it.
LAST_INPUT_PROPERTY: Final[str] = "platterpusLastInputAt"


def present_quietly(enabled: bool) -> None:
    """Turn quiet presentation on or off for every window shown from now on."""
    global _present_quietly  # one process-wide switch, GUI thread only
    if enabled != _present_quietly:
        log.info(
            "windows now %s",
            "open without taking focus or coming to the front (a scripted run)"
            if enabled
            else "open normally, in front and focused",
        )
    _present_quietly = enabled


def presenting_quietly() -> bool:
    """Whether a scripted run has asked for quiet windows (the flag alone).

    A run saves and puts back exactly this, so it is not
    :func:`should_not_take_focus`, which also asks who is in front.
    """
    return _present_quietly


def another_program_is_in_front() -> bool:
    """Whether the person is working in another program right now.

    Qt's application state: ``ApplicationActive`` while one of our windows has
    the keyboard. False before the app has ever been in front (see
    :data:`_been_in_front`), and False with no application at all.
    """
    if not _been_in_front or QGuiApplication.instance() is None:
        return False
    return QGuiApplication.applicationState() != Qt.ApplicationState.ApplicationActive


def should_not_take_focus() -> bool:
    """Whether a window shown now must appear without focus or coming to the front.

    In a scripted run (R195), and whenever another program is in front (the
    owner, 2026-12-09). While the person is using Platterpus, windows open in
    front and focused as usual: focus moving between our own windows is no theft.
    """
    return _present_quietly or another_program_is_in_front()


def note_application_state(state: Qt.ApplicationState) -> None:
    """Follow Qt's application state (connected in `app.py`). Never raises.

    The first ``ApplicationActive`` sets :data:`_been_in_front`. Each one, while
    a window is held (:func:`hold_modality`), hands the keyboard to the newest
    held window, as Qt's modality sends focus to the modal window: the person
    has come back to Platterpus, so taking it is no longer theft.

    It also keeps when the application last lost the keyboard and how long it was
    without it, which is what says whether an activation took it (R414).
    """
    # process-wide facts, GUI thread only
    global _been_in_front, _left_front_at, _away_s, _returned_at
    now = time.monotonic()
    if state != Qt.ApplicationState.ApplicationActive:
        # The first loss counts: Inactive then Hidden is one absence, not two.
        if _left_front_at is None and _been_in_front:
            _left_front_at = now
        return
    if _left_front_at is not None:
        _away_s, _returned_at = now - _left_front_at, now
        _left_front_at = None
    _been_in_front = True
    _forget_gone_windows()
    if _held and not _present_quietly:
        bring_to_front(_held[-1][0])


def _record(widget: QWidget, what: str) -> None:
    """Log and keep one front event for ``widget``. Never raises."""
    try:
        title, class_name = widget.windowTitle(), type(widget).__name__
    except RuntimeError:
        return
    event = FrontEvent(
        datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), what, title, class_name
    )
    log.info(
        "window to the front while it must not be (R346): %s %s %r",
        what,
        class_name,
        title,
    )
    if len(_front_events) < _MAX_FRONT_EVENTS:
        _front_events.append(event)


def note_input(widget: QWidget) -> None:
    """The person clicked or typed in ``widget``'s window: its activation is theirs."""
    try:
        widget.window().setProperty(LAST_INPUT_PROPERTY, time.monotonic())
    except RuntimeError:
        # A wrapper whose C++ object is already gone: no window to remember.
        return


def _last_input_at(window: QWidget) -> float:
    """Monotonic seconds of the person's last click or key in ``window``; 0.0 if none."""
    try:
        value = window.property(LAST_INPUT_PROPERTY)
    except RuntimeError:
        return 0.0
    return value if isinstance(value, float) else 0.0


def _taken_from_another_program(now: float) -> bool:
    """Whether an activation at ``now`` ended a stretch without the keyboard (R414).

    Qt sets the application state before it activates the window
    (``QGuiApplicationPrivate::processFocusWindowEvent``), so an activation that took
    the keyboard back comes in the same moment as the return
    :func:`note_application_state` kept. No return, or one after no more than
    :data:`_OWN_WINDOWS_GAP_S` away, is focus moving between our own windows.
    """
    global _away_s  # one return is one taking: the next window's is ours already
    just_returned = now - _returned_at <= _OWN_WINDOWS_GAP_S
    taken = just_returned and _away_s > _OWN_WINDOWS_GAP_S
    _away_s = 0.0
    return taken


def note_window_activated(widget: QWidget) -> None:
    """``widget``'s window took the keyboard: record it if nobody asked (R346).

    Only while windows must not take focus (:func:`should_not_take_focus`), and
    only when no click or key in that window came within :data:`_INPUT_GRACE_S`
    of it: a window the person clicked is theirs to have in front. Judged a
    moment later (:data:`_JUDGE_AFTER_MS`), because a window manager can deliver
    the activation before the press that caused it.
    """
    if not should_not_take_focus():
        return
    activated_at = time.monotonic()
    what = "activated" if _taken_from_another_program(activated_at) else "refocused"

    def judge() -> None:
        if _last_input_at(widget) >= activated_at - _INPUT_GRACE_S:
            return
        _record(widget, what)

    QTimer.singleShot(_JUDGE_AFTER_MS, widget, judge)


def note_window_shown(widget: QWidget) -> None:
    """``widget``, a top-level window, appeared while it must not come forward.

    A tooltip is not one (TASKS R365): it never takes the keyboard, and it opens
    only under the pointer over a window already showing. Qt's tooltip is a
    private ``QLabel`` subclass, so it was recorded as an untitled ``QLabel``
    (the run of 2026-12-14, at 10:19:03Z, 18 s after the main window was
    activated under the pointer), a line that sent a reader looking for a window
    of ours that does not exist.
    """
    try:
        if widget.windowType() == Qt.WindowType.ToolTip:
            return
    except RuntimeError:  # its C++ side already gone: nothing to record
        return
    if should_not_take_focus():
        _record(widget, "shown")


def keep_under_the_program_in_front(widget: QWidget) -> None:
    """Lower ``widget`` once it is mapped, if another program is in front. Never raises.

    The window manager stacks a window it maps where it chooses, and on Plasma a
    window that did not take the keyboard could still appear over the program in
    use (the owner's run of 2026-12-10). Lowered, a transient sits directly over
    the window it belongs to (ours) and under the program the person is using.
    Deferred one event-loop turn, so the window is mapped before it is lowered.
    """
    if not another_program_is_in_front():
        return

    def lower() -> None:
        try:
            if widget.isVisible() and another_program_is_in_front():
                widget.lower()
                _record(widget, "lowered")
        except RuntimeError:
            log.debug("could not lower a window whose C++ side is already gone")

    QTimer.singleShot(0, widget, lower)


def front_events() -> list[FrontEvent]:
    """What came forward since the start (or :func:`clear_front_events`)."""
    return list(_front_events)


def clear_front_events() -> None:
    """Start a fresh record (a run's start)."""
    _front_events.clear()


def front_events_text() -> str:
    """The record as the run's bundle carries it: a heading and a line each."""
    lines = [
        "Windows of Platterpus that came forward while windows must not take "
        "focus (TASKS R346, R414). 'activated': it took the keyboard from another "
        "program, with no click or key in it first. 'refocused': Platterpus already "
        "had the keyboard, which moved between its own windows. 'shown': it "
        "appeared. 'lowered': it was put under the program in front. Times are UTC.",
        "",
    ]
    lines += [event.line() for event in _front_events] or ["none"]
    return "\n".join(lines) + "\n"


def mark_show_without_activating(widget: QWidget) -> None:
    """In quiet mode, make ``widget`` appear without taking focus. Never raises.

    Called from the window's Show event, which Qt delivers before it maps the
    window, so the window manager hears it in time (`stacking.py` relies on the
    same ordering). Does nothing unless :func:`should_not_take_focus`.
    """
    if not should_not_take_focus():
        return
    try:
        widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        handle = widget.windowHandle()
        if handle is not None:
            handle.setProperty(SHOW_WITHOUT_ACTIVATING_PROPERTY, True)
    except RuntimeError:
        # A wrapper whose C++ object is already gone: nothing left to show.
        log.debug("could not mark a window whose C++ side is already gone")


def bring_to_front(widget: QWidget) -> None:
    """Raise ``widget`` and give it focus, unless that would steal it. Never raises.

    The one place the app asks for the front. In a scripted run, or while
    another program is in front, it does nothing: the window is already shown
    (and stacked above the window it blocks, by `stacking.py`), and taking the
    keyboard from another program is exactly what must not happen.
    """
    if should_not_take_focus():
        return
    try:
        widget.raise_()
        widget.activateWindow()
    except RuntimeError:
        log.debug("could not raise a window whose C++ side is already gone")


def hold_modality(widget: QWidget) -> None:
    """Show a modal window without Qt asking for focus. Never raises.

    Called from the window's Show event, before Qt maps it (the module
    docstring has the order and the line in Qt that asks). Only while
    :func:`should_not_take_focus`, and only for a window that is modal: its
    window's modality is taken off, kept in :data:`_held`, and put back by
    :func:`release_modality` when it hides. Meanwhile :func:`input_is_blocked`
    refuses the person's input to the windows modality would have blocked.
    """
    if not should_not_take_focus():
        return
    try:
        handle = widget.windowHandle()
        if handle is None or handle.modality() == Qt.WindowModality.NonModal:
            return
        _held.append((widget, handle.modality()))
        handle.setModality(Qt.WindowModality.NonModal)
        log.info(
            "window %r shown without taking focus; its windows behind refuse input "
            "until it closes",
            widget.windowTitle(),
        )
    except RuntimeError:
        log.debug("could not hold the modality of a window already gone")


def release_modality(widget: QWidget) -> None:
    """Put back the modality :func:`hold_modality` took. Never raises.

    Called from the window's Hide event, which Qt sends after it unmaps the
    window, so Qt never sees a modal window leave that it did not see arrive.
    A window shown again is held again, or not, by who is in front then.
    """
    for index, (held, modality) in enumerate(_held):
        if held is widget:
            del _held[index]
            try:
                handle = widget.windowHandle()
                if handle is not None:
                    handle.setModality(modality)
            except RuntimeError:
                log.debug("could not restore the modality of a window already gone")
            return


def input_is_blocked(obj: QObject, event: QEvent) -> bool:
    """Whether modality would refuse this event, for a window held without it.

    Cheap when nothing is held, which is almost always: the app-wide filter in
    ``auto_center.py`` asks on every event. Mirrors Qt's own rule
    (``QGuiApplicationPrivate::isWindowBlocked``): a window is not blocked by a
    modal window it is, or that is its ancestor through parents or transients;
    an application-modal window blocks every other window; a window-modal one
    blocks only the windows it sits on. Popups and tooltips are never refused:
    one can only be open from a window that was not blocked.
    """
    if not _held or event.type() not in _REFUSED_INPUT or not event.spontaneous():
        return False
    target = _window_of(obj)
    if target is None or target.type() in (Qt.WindowType.Popup, Qt.WindowType.ToolTip):
        return False
    _forget_gone_windows()
    for widget, modality in reversed(_held):
        handle = widget.windowHandle()
        if handle is None:
            continue
        if target is handle or handle.isAncestorOf(
            target, QWindow.AncestorMode.IncludeTransients
        ):
            return False
        if modality == Qt.WindowModality.ApplicationModal:
            return True
        if target.isAncestorOf(handle, QWindow.AncestorMode.IncludeTransients):
            return True
    return False


def _window_of(obj: QObject) -> QWindow | None:
    """The top-level window an event's receiver belongs to, if it has one."""
    if isinstance(obj, QWidget):
        return obj.window().windowHandle()
    if isinstance(obj, QWindow):
        top = obj
        while top.parent() is not None:
            top = top.parent()
        return top
    return None


def _forget_gone_windows() -> None:
    """Drop held windows whose C++ side is gone (deleted without a Hide event)."""
    kept: list[tuple[QWidget, Qt.WindowModality]] = []
    for widget, modality in _held:
        try:
            widget.isVisible()
        except RuntimeError:
            continue
        kept.append((widget, modality))
    _held[:] = kept
