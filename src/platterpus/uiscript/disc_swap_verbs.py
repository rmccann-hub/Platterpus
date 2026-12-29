"""``swap-disc``: one run over more than one disc.

**Why** (TASKS R260, the owner's choices of 2026-12-04): Full acceptance runs
every reference-disc test overnight, then asks for the damaged disc and for
every disc of the Disc census, so a run must be able to change the disc. What
the verb settles is in ``uiscript/disc_swap.py`` (the grammar, and when a
disc counts as new); this mixin is the part that touches the window.

``swap-disc`` opens the tray on a daemon thread (``drive_tray.open_tray``, the
listed host tool ``eject``), shows the instruction in the console (the runner's
``announced`` signal) and the app log, and then waits through the runner's own
deadline, reading only what the window already concluded on each tick: the
media poll's last reading, the disc ID and track count of the disc the window
read, and whether its read is still running. So the GUI thread never blocks,
and the app's one disc detector decides that a disc was put in.

How a swap ends, each said in its row: a new disc is a PASS naming it and the
disc taken out; a REQUIRED swap that runs out of time is a FAIL; a census
(``until-none``) that ends is INFO, and so is an ``optional`` swap the person
skipped, whose part is then declined (TASKS R277); ``back`` passes at once when
the disc the run began with is already in. What each then holds back, and
``skip-rest-if-failed``, are ``uiscript/step_holds.py``.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Final

from platterpus.uiscript.disc_put_back import DiscPutBackMixin
from platterpus.uiscript.disc_swap import (
    SETTLE_S,
    DriveView,
    SwapRequest,
    SwapWatch,
    Verdict,
    again_check,
    back_check,
    parse_swap,
)
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.scan_verbs import RESCAN_WAIT_S, scan_running
from platterpus.uiscript.step_holds import StepHoldsMixin

if TYPE_CHECKING:
    from PySide6.QtCore import SignalInstance
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.report import RunReport
    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)

#: Seconds the runner's own deadline is armed past the swap's limit, so the
#: step's own check, which knows what running out means here, always answers it.
_MARGIN_S: Final[float] = 60.0

#: The swap's own clock: the monotonic one, named so a test can move it.
_clock: Callable[[], float] = time.monotonic

#: ``finish(outcome, detail) -> True``: ends a swap with its row's answer.
_Finish = Callable[[Outcome, str], bool]
#: A new disc's settling: ``(request, disc, state, now, finish, started)``.
_Settle = Callable[
    [SwapRequest, str, dict[str, float | str], float, _Finish, float], bool
]
#: A swap that ends without a disc: ``(step, request, verdict, disc, waited,
#: finish)``.
_Over = Callable[["Step", SwapRequest, Verdict | None, str, float, _Finish], bool]
#: A disc put back to end a swap: ``(request, disc, state, now)`` -> the row's
#: sentence once MusicBrainz's question about it is answered, None to wait on
#: (``uiscript/disc_put_back.py``, TASKS R396).
_PutBack = Callable[[SwapRequest, str, dict[str, float | str], float], str | None]


class DiscSwapVerbsMixin(StepHoldsMixin, DiscPutBackMixin):
    """``swap-disc``; the steps it holds back are ``StepHoldsMixin``'s."""

    if TYPE_CHECKING:
        _window: QWidget
        _report: RunReport
        _deadline_outcome: Outcome
        _deadline_detail: str
        _deadline_timeout_detail: str
        announced: SignalInstance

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

    #: The last disc a census (`until-none`) counted, for `swap-disc again`.
    _swap_census_last: str = ""
    #: The wait is the disc loop's (`next-disc`, TASKS R388): the console then
    #: offers "This disc is damaged" while it waits.
    _loop_asking: bool = False
    #: The swap being waited for, for the console's countdown (TASKS R263):
    #: the disc asked for, when the wait runs out (monotonic), and the step's
    #: index, so a countdown never outlives its step. None between swaps.
    _swap_countdown: tuple[str, float, int] | None = None

    def swap_countdown_line(self) -> str:
        """ "Waiting for the damaged disc: 11 min 40 s left (until 9:26 PM)".

        "" when no swap is waiting. The console asks every second. Never raises.
        """
        waiting = self._swap_countdown
        if waiting is None or waiting[2] != getattr(self, "_index", -1):
            return ""
        words, until, _index = waiting
        try:
            from datetime import datetime

            from platterpus.time_left import countdown_line, system_clock_is_24h

            left = countdown_line(
                until - _clock(),
                datetime.now().astimezone(),
                twenty_four_hour=system_clock_is_24h(),
            )
        except (ArithmeticError, ValueError, TypeError):
            return ""
        return f"Waiting for {words}: {left}"

    # --- swap-disc -------------------------------------------------------------

    def _drive_view(self) -> DriveView:
        """What the window shows about the drive now. GUI thread; never raises."""
        window = self._window
        watcher = getattr(window, "_media_watcher", None)
        status = getattr(watcher, "last_status", None)
        thread = getattr(window, "_disc_info_thread", None)
        try:
            scanning = bool(thread is not None and thread.isRunning())
        except RuntimeError:  # a C++ object already gone: no read running
            scanning = False
        return DriveView(
            status if isinstance(status, str) else None,
            str(getattr(window, "_current_disc_id", "") or ""),
            int(getattr(window, "_current_num_tracks", 0) or 0),
            scanning,
        )

    def _tray_may_open(self, step: Step) -> str:
        """The selected drive, or ``""`` having recorded why the tray stays shut.

        Asked by ``swap-disc`` and ``next-disc`` (TASKS R388) alike, before
        either opens the tray.
        """
        from platterpus.uiscript.offset_grading import selected_device

        device = selected_device(self._window) or ""
        if not device:
            self._record(step, Outcome.FAIL, "no drive is selected")
            return ""
        if getattr(self._window, "_rip_worker", None) is not None:
            self._record(
                step, Outcome.FAIL, "a rip is reading the disc; the tray stays shut"
            )
            return ""
        return device

    def _do_swap_disc(self, step: Step) -> None:
        if not hasattr(self, "_swap_seen"):
            self._reset_swap_state()
        # A swap starts a new disc's steps: whatever an earlier swap held back
        # was held for the disc that one asked for, not for this one.
        self._swap_missing = ""
        request, problem = parse_swap(step.args)
        if request is None:
            self._record(step, Outcome.ERROR, problem)
            return
        device = self._tray_may_open(step)
        if not device:
            return
        before = self._drive_view()
        taken_out = before.disc_id
        wanted = ""
        if request.back:
            answer, said = back_check(self._swap_started, self._swap_first, taken_out)
            if answer != "swap":
                self._record(
                    step, Outcome.PASS if answer == "in" else Outcome.INFO, said
                )
                return
            wanted = self._swap_first
        if request.again:  # the fork's A: the census's last disc, again
            answer, said = again_check(
                str(getattr(self, "_swap_census_last", "") or ""), taken_out
            )
            if answer == "none":
                self._section_declined = f"declined: {said}"
                self._record(
                    step, Outcome.INFO, f"{said}; the rest of this part is declined"
                )
                return
            if answer == "in":
                self._record(step, Outcome.PASS, f"{said}; the tray stays shut")
                return
            wanted = str(getattr(self, "_swap_census_last", ""))
        self._loop_asking = False
        self._wait_for_disc(
            step,
            request,
            device,
            taken_out,
            wanted,
            announcement=request.announcement(),
            settle=self._settle,
            over=self._census_over,
            put_back=self._put_back_census,
        )

    def _wait_for_disc(
        self,
        step: Step,
        request: SwapRequest,
        device: str,
        taken_out: str,
        wanted: str,
        *,
        announcement: str,
        settle: _Settle,
        over: _Over,
        put_back: _PutBack,
    ) -> None:
        """Open the tray, say ``announcement``, and wait for the next disc.

        The one wait both ``swap-disc`` and ``next-disc`` (TASKS R388) use, so a
        disc is "new" by one rule and the tray is opened one way. ``settle``
        answers what MusicBrainz opened for a new disc a census-like swap took;
        ``over`` ends a swap that may end without a disc, and ``put_back``
        answers what MusicBrainz opens for a disc put back to end it, first
        (TASKS R396). Each returns True when the step is over, as the deadline's
        predicate does.
        """
        from platterpus import drive_tray

        if not self._swap_started:  # the disc the run began with, for `back`
            self._swap_started, self._swap_first = True, taken_out
        if taken_out and taken_out not in self._swap_seen:
            self._swap_seen.append(taken_out)
        watch = SwapWatch(
            taken_out, frozenset(self._swap_seen), request.may_end_without_disc, wanted
        )
        opened: dict[str, tuple[bool, str]] = {}

        def open_tray() -> None:  # on its own thread: no Qt here
            opened["result"] = drive_tray.open_tray(device)

        def start_opening() -> None:
            opened.pop("result", None)
            threading.Thread(target=open_tray, name="swap-disc", daemon=True).start()

        log.info("ui script L%s: %s: %s", step.line_no, step.verb, announcement)
        self.announced.emit(f"L{step.line_no:>3} {announcement}")
        start_opening()
        started = _clock()
        limit_s = request.minutes * 60.0
        self._swap_countdown = (
            request.words,
            started + limit_s,
            int(getattr(self, "_index", -1)),
        )
        state: dict[str, float | str] = {}

        def finish(outcome: Outcome, detail: str) -> bool:
            self._deadline_outcome = outcome
            self._deadline_detail = detail
            self._swap_countdown = None
            return True

        def tray_note() -> str:
            result = opened.get("result")
            if result is not None and not result[0]:
                return f" The tray did not open by itself ({result[1]})."
            return ""

        def put_back_over(disc: str, now: float) -> bool:
            # The disc put back is read, and MusicBrainz is asked about it next:
            # what it opens is this step's to answer, said in its row, or it sits
            # for the run's 90 s guard and a FAIL charged to a later step (R396).
            note = put_back(request, disc, state, now)
            if note is None:
                return False
            waited = state.get("put_back_waited")

            def noted(outcome: Outcome, detail: str) -> bool:
                return finish(outcome, f"{detail} {note}" if note else detail)

            seconds = waited if isinstance(waited, float) else 0.0
            return over(step, request, Verdict.DONE_REPEAT, disc, seconds, noted)

        def landed() -> bool:  # on the GUI thread, from the runner's tick
            now = _clock()
            settling = state.get("settling_disc")
            if isinstance(settling, str):
                return settle(request, settling, state, now, finish, started)
            putting_back = state.get("put_back_disc")
            if isinstance(putting_back, str):
                return put_back_over(putting_back, now)
            verdict, disc = watch.observe(self._drive_view(), now)
            waited = now - started
            if verdict is Verdict.NEW:
                if disc and disc not in self._swap_seen:
                    self._swap_seen.append(disc)
                if disc and request.until_none:  # for a later `again` (the fork's A)
                    self._swap_census_last = disc
                if request.may_end_without_disc:
                    # A census: let MusicBrainz answer first, so the picker or
                    # the unknown-album offer it opens is closed here.
                    state["settling_disc"] = disc
                    state["settle_from"] = now
                    return settle(request, disc, state, now, finish, started)
                return finish(
                    Outcome.PASS, self._new_disc_said(disc, taken_out, waited)
                )
            if verdict in (Verdict.SAME_BACK, Verdict.WRONG):
                log.warning(
                    "ui script L%s: swap-disc: %s (%s) was put in; opening the tray "
                    "again for %s",
                    step.line_no,
                    "the disc taken out"
                    if verdict is Verdict.SAME_BACK
                    else "another disc",
                    disc,
                    request.words,
                )
                start_opening()
                return False
            if verdict is Verdict.DONE_REPEAT:
                state["put_back_disc"], state["put_back_from"] = disc, now
                state["put_back_waited"] = waited
                return put_back_over(disc, now)
            if verdict is Verdict.DONE_EMPTY:
                return over(step, request, verdict, disc, waited, finish)
            if waited >= limit_s and not scan_running(self._window):
                if request.may_end_without_disc:
                    return over(step, request, None, "", waited, finish)
                self._swap_missing = (
                    f"{request.words} was never put in (swap-disc L{step.line_no} "
                    f"waited {request.limit_text()}), and this step needs that disc"
                )
                return finish(
                    Outcome.FAIL,
                    f"no new disc within {request.limit_text()}: {request.words} was "
                    "asked for, and the drive reported no disc other than the one "
                    f"taken out ({taken_out or 'none identified'}).{tray_note()} "
                    "Every step up to the next swap-disc is prevented; the run "
                    "carries on after them.",
                )
            return False

        # A slow drive may read a disc put in at the last moment for a long time.
        self._arm_deadline(step, limit_s + RESCAN_WAIT_S + SETTLE_S + _MARGIN_S, landed)
        self._deadline_timeout_detail = (
            f"swap-disc's own check did not answer within {request.limit_text()}"
        )

    def _new_disc_said(self, disc: str, taken_out: str, waited: float) -> str:
        tracks = int(getattr(self._window, "_current_num_tracks", 0) or 0)
        name = f"disc {disc}" if disc else "a disc Platterpus could not identify"
        return (
            f"{name} ({tracks} tracks) read {waited:.0f}s after the tray opened; "
            f"the disc taken out was {taken_out or 'not identified'}"
        )

    def _settle(
        self,
        request: SwapRequest,
        disc: str,
        state: dict[str, float | str],
        now: float,
        finish: Callable[[Outcome, str], bool],
        started: float,
    ) -> bool:
        """A census's new disc: close MusicBrainz's question, then carry on.

        A census needs no release, so a release picker or the unknown-album offer
        is closed with Cancel, the answer that chooses nothing (the run's own
        guard would close it 90 s later and record a FAIL for a dialog nobody
        predicted, though this step predicts exactly that one).
        """
        from platterpus.uiscript.runner import _release_picker, _unknown_album_dialog

        said = self._new_disc_said(disc, "", now - started).split("; ")[0]
        for find, what in (
            (_release_picker, "the release picker"),
            (_unknown_album_dialog, "the unknown-album offer"),
        ):
            dialog = find()
            if dialog is not None:
                dialog.reject()
                return finish(
                    Outcome.PASS,
                    f"{said}; {what} it opened was closed with Cancel (a census "
                    "needs no release)",
                )
        held = str(getattr(self._window, "_current_release_id", "") or "")
        if held:
            return finish(Outcome.PASS, f"{said}; MusicBrainz release {held}")
        if scan_running(self._window):
            state["settle_from"] = now  # its own titles are being read: not waiting yet
        settle_from = state.get("settle_from", now)
        if isinstance(settle_from, float) and now - settle_from >= SETTLE_S:
            return finish(
                Outcome.PASS,
                f"{said}; MusicBrainz had not answered within {SETTLE_S:.0f}s (a "
                "census does not need it)",
            )
        return False

    def _census_over(
        self,
        step: Step,
        request: SwapRequest,
        verdict: Verdict | None,
        disc: str,
        waited: float,
        finish: Callable[[Outcome, str], bool],
    ) -> bool:
        """A census ends, or an optional part is skipped: say why, skip the rest.

        A census skips the rest of its run-block. An optional swap declines the
        rest of its run-block and, outside one, the rest of its section (TASKS
        R277): the person chose not to run that part, which is not a failure.
        """
        if verdict is Verdict.DONE_EMPTY:
            why = "the tray was closed with no disc in it"
        elif verdict is Verdict.DONE_REPEAT:
            why = f"a disc this run had already read was put back ({disc})"
        else:
            why = f"no new disc was put in within {waited / 60:.0f} minutes"
        met = ", ".join(self._swap_seen) or "none identified"
        self._swap_done_line = step.line_no
        if request.optional:
            self._swap_done_why = self._section_declined = f"skipped: {why}"
            return finish(
                Outcome.INFO,
                f"skipped: {why}, so {request.words} was not put in. Discs met by "
                f"this run's swaps: {met}. The rest of this part is declined, not "
                "failed.",
            )
        self._swap_done_why = f"the census ended: {why}"
        return finish(
            Outcome.INFO,
            f"the census ended: {why}. Discs met by this run's swaps: {met}. The "
            "rest of this block's runs are not run.",
        )
