# SPDX-License-Identifier: GPL-3.0-only
"""The drive-setup window's reading-speed check (TASKS R457).

A mixin of ``DriveSetupDialog``, beside ``drive_setup_auto_check``: the question *does
this drive read slower when it is asked to?*, when the window asks it by itself, its
button, and the lines that say what came back. The check runs as the last step of the
window's one worker (``workers.speed_check_step``), so *Skip check*, closing the window,
the busy bar and the wait for a free drive all work for it as they do for the others,
and nothing here blocks the window.

**When it runs by itself:** once per drive, with an audio CD in, like the cache check:
when no answer holds for the drive's firmware (``speed_answer.check_due``), and in a
drive review, which measures everything again. *Not determined* is not an answer, so a
later disc may give one; one opening of the window tries once.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from PySide6.QtWidgets import QHBoxLayout, QPushButton

from platterpus import speed_answer
from platterpus.speed_answer import IGNORES, OBEYS

if TYPE_CHECKING:
    from platterpus.ui.dialogs.centering import CenteredDialog
    from platterpus.workers.drive_setup_worker import DriveSetupResult
    from platterpus.workers.speed_check_step import SpeedStep

    # mypy sees the dialog's Qt base; at run time the mixin adds nothing to the MRO
    # (as in `drive_setup_auto_check`).
    _DialogBase = CenteredDialog
else:
    _DialogBase = object

#: The window's introduction for a backend that measures all three (cyanrip).
INTRO_TEXT: Final[str] = (
    "The read offset is what makes a rip bit-perfect. Platterpus applies it to "
    "cyanrip on every rip. It comes from the AccurateRip drive list (pre-filled "
    "below when your drive is recognised), from a CD in AccurateRip's database, or "
    "by hand.\n\n"
    "With an audio CD in, this window also checks two things about the drive, by "
    "itself and once: whether a re-read reaches the disc (its audio cache), and "
    "whether it reads slower when asked, which helps with a damaged disc. The "
    "offset search runs too when no offset is saved. The buttons run them again."
)


def speed_button_label(saved: bool) -> str:
    """The button's words: check, or check again when an answer is saved."""
    return "Re-check s&peed" if saved else "Check s&peed"


def speed_lines(step: SpeedStep, *, saved_before: bool = False) -> list[str]:
    """What the check came to, for the results box; [] when it was not asked for.

    ``saved_before``: an answer from an earlier check holds, and one that could not
    tell leaves it in place (``speed_answer.keep``).
    """
    if step.stopped:
        return [
            "ⓘ Reading speed: the check was stopped, so its answer is not known. It "
            "runs by itself the next time this window opens with an audio CD in."
        ]
    if step.error:
        return [f"✖ Reading speed: the check could not run: {step.error}"]
    if step.reading is None:
        return []
    answer = step.reading.answer
    told = speed_answer.words(answer)
    if answer.state == OBEYS:
        return [
            f"✓ Reads slower when asked: {told}. When a track has read "
            "errors, the slower re-reads are really slower."
        ]
    if answer.state == IGNORES:
        return [
            f"ⓘ Reads slower when asked: {told}. That is how this drive is "
            "made, not a fault. Reading a track again more slowly is not possible "
            "with it, so Platterpus does not spend the time on asking."
        ]
    said = f" cyanrip said: {step.reading.said}." if step.reading.said else ""
    return [
        f"• Reads slower when asked: {told}.{said} "
        + (
            "The answer an earlier check gave is kept."
            if saved_before
            else "Until a check can tell, each rip finds out for itself. Another CD "
            "may give an answer."
        )
    ]


def nothing_came_back(result: DriveSetupResult, cache_asked: bool) -> bool:
    """A run that was stopped has nothing to show, so the window says that alone.

    A run without the cache check that read the drive's declarations, or its offset,
    before it was stopped has: those are saved, and "nothing was saved" would be false.
    """
    if result.can_defeat_cache is not None or result.offset is not None:
        return False
    return cache_asked or result.declarations is None


def stopped_words(cache_asked: bool) -> str:
    """What the window says of a run stopped with nothing to show."""
    if cache_asked:
        return (
            "ⓘ The audio-cache check was stopped before it finished, so nothing was "
            "saved. It runs by itself the next time this window opens with an audio "
            "CD in the drive, or press Analyze cache to run it now."
        )
    return (
        "ⓘ The check was stopped before it finished, so nothing was saved. What this "
        "drive still needs runs by itself the next time this window opens with an "
        "audio CD in the drive, or press its button to run it now."
    )


class SpeedCheckMixin(_DialogBase):
    """Decides, describes and offers the reading-speed check of one window."""

    #: The backend can time the drive's reads at all.
    _can_speed: bool
    #: An answer that holds is saved: None when the caller did not say, and then
    #: nothing starts by itself (the rule of the window's other checks).
    _speed_saved: bool | None
    #: The next run includes the check (`_start_calibration` hands it to the worker).
    _run_speed: bool
    _run_cache: bool
    _run_offset: bool | None
    _review_reasons: tuple[str, ...]
    _speed_button: QPushButton | None

    if TYPE_CHECKING:

        def _widen_to_the_review(self) -> None: ...
        def _request_calibration(self) -> None: ...

    def _init_speed_check(self, *, can_check: bool, saved: bool | None) -> None:
        """What the window knows about this check when it opens."""
        self._can_speed = can_check
        self._speed_saved = saved
        self._run_speed = False
        self._speed_button = None

    def _speed_due(self) -> bool:
        """The automatic check times the drive's reads: nothing that holds is saved,
        or a drive review measures everything again (R310)."""
        if not self._can_speed or self._speed_saved is None:
            return False
        return self._speed_saved is False or bool(self._review_reasons)

    def _build_speed_button(self, row: QHBoxLayout) -> None:
        """*Check speed*, on its own button like the offset search: each reads the
        disc for a different question, and only this one takes a disc of any kind."""
        if not self._can_speed:
            return
        button = QPushButton(speed_button_label(self._speed_saved is True), self)
        button.setToolTip(
            "Read a few seconds of the CD at the drive's own speed and again at 4×, "
            "and compare. Some drives ignore the request; Platterpus then does not "
            "spend time on slower re-reads. Any full-length audio CD works. It takes "
            "about two minutes, and nothing is written to your music folder."
        )
        button.clicked.connect(self._on_speed_clicked)
        row.addWidget(button, 1)
        self._speed_button = button

    def _on_speed_clicked(self) -> None:
        """*Check speed*: this check alone, unless a drive review is due."""
        self._run_cache, self._run_offset, self._run_speed = False, False, True
        self._widen_to_the_review()
        self._request_calibration()

    def _set_speed_button_enabled(self, enabled: bool) -> None:
        if self._speed_button is not None:
            self._speed_button.setEnabled(enabled)

    def _take_speed_result(self, result: DriveSetupResult) -> None:
        """A run ended: an answer that holds is saved now, so nothing more is due."""
        reading = result.speed.reading
        if reading is not None and reading.answer.state in (OBEYS, IGNORES):
            self._speed_saved = True
        if self._speed_button is not None:
            self._speed_button.setText(speed_button_label(self._speed_saved is True))
        self._set_speed_button_enabled(True)
