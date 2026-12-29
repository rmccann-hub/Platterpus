# SPDX-License-Identifier: GPL-3.0-only
"""``force-stop-rip`` and ``record-kept-tracks``: what a *Force stop* costs (R523).

* ``force-stop-rip`` does what a person does: **Cancel**, and then the **Force stop**
  button that only a cancel brings up. It opens the drive's tray, as the button says.
  The step ends when the rip has.
* ``record-kept-tracks`` closes the tray, waits for the disc, and says which of the
  finished tracks still hold their music (``uiscript/kept_tracks.py`` has the rule).

Threading: the window's own handlers run on its thread, as a click's would. The tray is
closed and the files are decoded on a daemon thread, whose answer the runner's deadline
picks up, so nothing here blocks the window.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QPushButton

from platterpus.cancel_cause import BY_SCRIPT_STEP, CancelCause
from platterpus.uiscript import kept_tracks, search_eject
from platterpus.uiscript.locked_eject_verbs import _start
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.search_eject_verbs import look_and_close

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.parsers.rip_log import RipLog
    from platterpus.uiscript.script import Step

#: The button's words, without the mark for its Alt key.
_BUTTON: Final[str] = "Force stop"

#: From the press to the rip's own end: the kill, and the wait for the log to settle.
_ENDS_WITHIN_S: Final[float] = 300.0

#: Closing the tray and the disc's return, then decoding a few tracks.
_READ_WITHIN_S: Final[float] = 300.0


def force_stop_button(window: QWidget) -> QPushButton | None:
    """The window's *Force stop* button where it can be pressed now, else ``None``."""
    for button in window.findChildren(QPushButton):
        if button.text().replace("&", "") == _BUTTON:
            return button if button.isEnabled() else None
    return None


class ForceStopVerbsMixin:
    """The two verbs."""

    if TYPE_CHECKING:
        _window: QWidget
        _ripper_build_number: int | None
        _deadline_outcome: Outcome
        _deadline_detail: str
        _deadline_timeout_detail: str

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

        def _arm_deadline(
            self,
            step: Step,
            seconds: float,
            predicate: Callable[[], bool] | None = None,
        ) -> None: ...

        def _own_rip_running(self) -> bool: ...

        def _rip_log_from_disk(self, step: Step) -> RipLog | None: ...

    def _do_force_stop_rip(self, step: Step) -> None:
        """Cancel, then *Force stop*, on a rip this script started."""
        if not self._own_rip_running():
            self._record(
                step,
                Outcome.FAIL,
                "no rip this script's last `rip` step started is running, so there "
                "is none to stop",
            )
            return
        window = self._window
        cancel = getattr(window, "_on_rip_cancel", None)
        if cancel is None:
            self._record(step, Outcome.ERROR, "the window has no _on_rip_cancel()")
            return
        cause = CancelCause(BY_SCRIPT_STEP, f"`{step.source}` (L{step.line_no})")
        started = time.monotonic()
        pressed: list[bool] = []

        def press() -> None:
            cancel(cause)
            button = force_stop_button(window)
            pressed.append(button is not None)
            if button is not None:
                button.click()

        def ended() -> bool:
            if not pressed:
                return False
            if not pressed[0]:
                self._deadline_outcome = Outcome.FAIL
                self._deadline_detail = (
                    "Cancel was pressed and brought up no Force stop button"
                )
                return True
            if getattr(window, "_rip_worker", None) is not None:
                return False
            self._deadline_outcome = Outcome.PASS
            self._deadline_detail = (
                "Cancel and then Force stop pressed; the rip had ended "
                f"{time.monotonic() - started:.0f}s later"
            )
            return True

        self._arm_deadline(step, _ENDS_WITHIN_S, ended)
        self._deadline_timeout_detail = (
            f"the rip was still running {_ENDS_WITHIN_S:.0f}s after Force stop"
        )
        # From the event loop, as a click would come: a handler that raised inside
        # the step would otherwise end the script and not the step.
        QTimer.singleShot(0, press)

    def _do_record_kept_tracks(self, step: Step) -> None:
        """Close the tray, then say which finished tracks kept their music."""
        from platterpus.ctdb.decode import decode_flac_to_pcm
        from platterpus.uiscript.offset_grading import selected_device

        parsed = self._rip_log_from_disk(step)
        if parsed is None:
            return  # the shared reader recorded why, and names the file
        source = str(getattr(self._window, "_last_rip_log_file", "") or "")
        device = selected_device(self._window) or ""
        folder = Path(source).parent
        build = self._ripper_build_number

        def work() -> tuple[str, bool | None, str]:  # on its own thread: no Qt here
            _open, closed = look_and_close(device)
            kept = kept_tracks.read_kept(parsed, folder, decode_flac_to_pcm)
            stands, words = kept_tracks.verdict(kept, build)
            return search_eject.tray_words(closed), stands, words

        reading = _start(work)

        def read() -> bool:
            if not reading.done.is_set():
                return False
            if not isinstance(reading.value, tuple):
                self._deadline_outcome = Outcome.ERROR
                self._deadline_detail = "the files could not be read; see the app log"
                return True
            tray, stands, words = reading.value
            self._deadline_outcome = {
                True: Outcome.PASS,
                False: Outcome.FAIL,
                None: Outcome.INFO,
            }[stands]
            self._deadline_detail = words + tray
            return True

        self._arm_deadline(step, _READ_WITHIN_S, read)
        self._deadline_timeout_detail = (
            "the tray did not close or the files did not decode in time, so which "
            "tracks were kept is not known"
        )
