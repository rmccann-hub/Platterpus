"""``open``, ``ok`` and ``cancel``: open a window, then close THAT window (R432).

``ok`` and ``cancel`` answer the dialog on top. Straight after an ``open`` that
is meant to be the window just opened, and in the owner's Full acceptance run of
2026-12-25 it was not: a release picker the app had opened by itself was closed
instead, the step passed (*"cancelled 'Pick a MusicBrainz release'"*), and the
window the script had opened stayed on screen until the run stopped. Which
dialog counts as "on top" is fixed at its source (``ui/dialogs/open_windows.py``);
this is the other half: **a step that closes what it opened must not pass on
closing something else.**

So ``open`` remembers which window it asked for, and the next ``ok`` or
``cancel`` answers that one, whatever has opened over it since. If it is not on
screen, the step fails, says what is, and leaves it alone. ``dependencies`` is
the exception: its result is one of several message boxes, so it is answered as
the dialog on top, as every ``ok``/``cancel`` with no ``open`` before it is.

A mixin :class:`~platterpus.uiscript.runner.ScriptRunner` inherits, like the other
``*_verbs`` modules; moved out of the runner file, which is over its size.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QTimer

from platterpus.ui.dialogs.open_windows import newest
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.verbs import OPENABLE

if TYPE_CHECKING:
    from PySide6.QtWidgets import QDialog, QWidget

    from platterpus.uiscript.script import Step

#: The class of the window each ``open`` target shows, by name: importing the
#: seven dialogs here would put half the interface behind the script parser.
#: ``tests/test_uiscript_open_close_verbs.py`` opens every one in a real window
#: and compares. ``dependencies`` has none (the module docstring says why).
OPENED_WINDOW: Final[dict[str, str]] = {
    "settings": "SettingsDialog",
    "about": "AboutDialog",
    "diagnostics": "DiagnosticsDialog",
    "guide": "HelpDialog",
    "getting-started": "GettingStartedDialog",
    "setup": "HostSetupDialog",
    "drive": "DriveSetupDialog",
}


class OpenCloseVerbsMixin:
    """The ``open``, ``ok`` and ``cancel`` handlers."""

    if TYPE_CHECKING:
        _window: QWidget

        def _record(
            self,
            step: Step,
            outcome: Outcome,
            detail: str = "",
            *,
            elapsed: float = 0.0,
            artifact: str = "",
            declined_by_size: bool = False,
        ) -> None: ...

        def _open_dependency_check(
            self, step: Step, start: Callable[[], None]
        ) -> None: ...

    #: The target of an ``open`` nothing has answered yet, or "". A class-level
    #: default, so the runner's `__init__` needs no line for it.
    _opened_target: str = ""

    def _do_open(self, step: Step) -> None:
        target = step.args[0].lower()
        method_name = OPENABLE.get(target)
        if method_name is None:
            self._record(
                step,
                Outcome.ERROR,
                f"'{target}' is not openable; try one of {', '.join(sorted(OPENABLE))}",
            )
            return
        method = getattr(self._window, method_name, None)
        if method is None:
            self._record(
                step, Outcome.ERROR, f"the window has no {method_name}() — a code bug"
            )
            return
        self._opened_target = target
        if target == "dependencies":
            self._open_dependency_check(step, method)
            return
        # Modal dialogs exec() and do not return until dismissed. The record is
        # written FIRST so the transcript shows the open even if the batch is
        # stopped while the dialog is up.
        self._record(step, Outcome.PASS, f"opening {target}")
        QTimer.singleShot(0, method)

    def _do_ok(self, step: Step) -> None:
        self._dismiss(step, accept=True)

    def _do_cancel(self, step: Step) -> None:
        self._dismiss(step, accept=False)

    def _dismiss(self, step: Step, *, accept: bool) -> None:
        from platterpus.uiscript import runner as _runner

        target, self._opened_target = self._opened_target, ""
        wanted = OPENED_WINDOW.get(target, "")
        on_top = _runner._active_dialog()
        dialog: QDialog | None = on_top
        if wanted:
            dialog = newest(
                shown
                for shown in _runner._visible_dialogs()
                if type(shown).__name__ == wanted
            )
        if dialog is None:
            self._record(step, Outcome.FAIL, _nothing_to_close(target, wanted, on_top))
            return
        title = dialog.windowTitle()
        if accept:
            dialog.accept()
        else:
            dialog.reject()
        self._record(
            step, Outcome.PASS, f"{'accepted' if accept else 'cancelled'} {title!r}"
        )


def _nothing_to_close(target: str, wanted: str, on_top: QDialog | None) -> str:
    """Why ``ok``/``cancel`` closed nothing, naming what was left alone."""
    if not wanted:
        return "no dialog is open"
    if on_top is None:
        return f"no dialog is open: the window `open {target}` asked for is not up"
    return (
        f"the window `open {target}` asked for is not up; {on_top.windowTitle()!r} "
        "is, and was left alone, because this step closes the window the script "
        "opened"
    )
