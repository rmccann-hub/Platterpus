"""The test run's notice window: "don't touch the tray", or "your turn" (TASKS R353).

**Why** (the owner, 2026-12-12): a run needs two opposite things from a person at
different times, hands off while a step moves the tray by itself, and hands on
when it waits for a disc or a button, and the console's one status line said both
the same way. So a separate small window shows whichever applies
(``uiscript/run_notice.py`` decides which), visibly different for each:

* **⚙ Drive test in progress: don't touch the tray** — closed by the step's end;
* **✋ Your turn: put in <the disc the script names>**, with the time left, and
  a desktop notification once — closed by itself when the disc is read (or the
  button is pressed).

**It never takes the keyboard, and it stays over Platterpus only** (R346 and
R348's window rule). A tool window parented to the test console, which keeps it
above that console and not above other programs; shown without activating
(``WA_ShowWithoutActivating`` and the X11 property ``quiet_presentation`` sets),
and it does not accept focus at all (``WindowDoesNotAcceptFocus``), so a key
the person types into another program never lands here.

**Accessibility** (``docs/ux-design-principles.md`` → *Conformance target*): the
kind is said by its glyph and its words, never by colour alone; there is no
button, so no shortcut; no size is set, so no size floor applies; each new
notice is announced to a screen reader.
"""

from __future__ import annotations

import logging
from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from platterpus.ui.accessibility import announce
from platterpus.ui.dialogs.quiet_presentation import SHOW_WITHOUT_ACTIVATING_PROPERTY
from platterpus.uiscript.run_notice import DRIVE_MOVING, Notice

log = logging.getLogger(__name__)

#: The glyph that says the kind before any colour does (WCAG 1.4.1).
GLYPHS: Final[dict[str, str]] = {DRIVE_MOVING: "⚙", "your turn": "✋"}

#: The window title each kind carries, so a window list tells them apart too.
WINDOW_TITLES: Final[dict[str, str]] = {
    DRIVE_MOVING: "Drive test in progress",
    "your turn": "Your turn",
}


class RunNoticeWindow(QWidget):
    """One small window, showing the current notice or hidden. GUI thread only."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(
            parent,
            Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTitleHint,
        )
        # Never takes the keyboard, in any mode (not only a scripted run's).
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Test run notice")
        layout = QVBoxLayout(self)
        self._title: QLabel = QLabel("", self)
        self._title.setTextFormat(Qt.TextFormat.PlainText)
        self._title.setWordWrap(True)
        font = self._title.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.25)
        self._title.setFont(font)
        self._body: QLabel = QLabel("", self)
        self._body.setTextFormat(Qt.TextFormat.PlainText)
        self._body.setWordWrap(True)
        layout.addWidget(self._title)
        layout.addWidget(self._body)
        #: The notice on show, or None when hidden.
        self._shown: Notice | None = None
        #: The notice the person closed (its ``key``): not shown again (R433).
        self._closed_key: str | None = None

    @property
    def shown(self) -> Notice | None:
        """The notice on screen now, or None."""
        return self._shown

    def show_notice(self, notice: Notice | None) -> bool:
        """Show ``notice`` (None hides the window). True when it is a NEW notice.

        A new notice (another kind, disc or step) is announced; the same one is
        only updated (its countdown), so a screen reader is not read a clock
        every second. Never raises.
        """
        try:
            if notice is None:
                if self._shown is not None:
                    self.hide()
                self._shown = None
                self._closed_key = None
                return False
            if notice.key == self._closed_key:
                self._shown = notice
                return False
            self._closed_key = None
            new = self._shown is None or self._shown.key != notice.key
            glyph = GLYPHS.get(notice.kind, "ⓘ")
            self._title.setText(f"{glyph} {notice.title}")
            self._body.setText(notice.body)
            self.setWindowTitle(WINDOW_TITLES.get(notice.kind, "Test run"))
            self._shown = notice
            if not self.isVisible():
                handle = self.windowHandle()
                if handle is not None:
                    handle.setProperty(SHOW_WITHOUT_ACTIVATING_PROPERTY, True)
                self.adjustSize()
                self.show()
            if new:
                announce(self._title, f"{notice.title}. {notice.body}")
            return new
        except RuntimeError:  # the window is already gone: nothing to show
            log.debug("the run notice window is already gone")
            return False

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 — Qt API
        """The person closed the notice: this one stays closed (TASKS R433).

        The console asks for the current notice once a second, and a hidden
        window was shown again, so the close button did nothing that lasted. The
        log of 2026-12-23 has it: 15 *Your turn* windows from 22:31:39 to
        22:31:56 EST, one a second, and then the run closed at its console. The
        next notice (another disc, another step) opens as usual, and the
        console's own line goes on saying what the run is waiting for.
        """
        if self._shown is not None:
            self._closed_key = self._shown.key
            log.info("run notice closed by hand; the console still shows it")
        super().closeEvent(event)


def refresh(
    console: QWidget, window: RunNoticeWindow | None, notice: Notice | None
) -> RunNoticeWindow | None:
    """Show ``notice`` over ``console`` (None hides it); the window to keep.

    ``window`` is the one the console kept from the last call (None the first
    time): it is built the first time a notice appears, so a run that needs
    none never carries it, and the console keeps what this returns. A NEW
    your-turn notice also posts one desktop notification, through the main
    window's tray icon (the rip-complete notification's route), so a person in
    another room or program is told. GUI thread; never raises.
    """
    if notice is None:
        if window is not None:
            window.show_notice(None)
        return window
    if window is None:
        window = RunNoticeWindow(console)
    if window.show_notice(notice) and notice.kind != DRIVE_MOVING:
        _notify_desktop(console, notice)
    return window


def _notify_desktop(console: QWidget, notice: Notice) -> None:
    """One desktop notification for a your-turn notice. Best-effort; never raises."""
    try:
        from PySide6.QtWidgets import QSystemTrayIcon

        from platterpus.notify import notification_text

        target = getattr(console, "_target", None)
        ensure = getattr(target, "_ensure_tray_icon", None)
        icon = ensure() if callable(ensure) else None
        if icon is None:
            log.info("your-turn notification skipped: no usable system tray")
            return
        icon.showMessage(
            notification_text(f"Platterpus — {notice.title}"),
            notification_text(notice.body),
            QSystemTrayIcon.MessageIcon.Information,
            15000,
        )
        log.info("your-turn notification posted: %s", notice.title)
    except Exception:  # noqa: BLE001 — a courtesy notification is never load-bearing
        log.exception("your-turn notification failed (best-effort)")
