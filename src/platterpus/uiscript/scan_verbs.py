"""The script's disc-scan verbs wait for the scan they started, and only answer it.

A mixin :class:`~platterpus.uiscript.runner.ScriptRunner` inherits, like
:mod:`platterpus.uiscript.offset_verbs`, so the runner file does not grow.

**Why** (the owner's Full run A on 0.7.112, app log of bundle
``platterpusbundle20261021t113505z`` lines 690-710, script lines 892-897).
``rescan`` returned at once, so ``pick-release`` found the picker an EARLIER scan
had left open (one a drive flicker started 338 s before) and answered it 250 ms
into the new scan; ``rip`` then pressed Start while the new scan was still
reading the disc and was refused. Three verbs, one shape: each acted on the state
it found rather than on the scan it was about.

* ``rescan`` waits, bounded, for ITS scan to finish identifying the disc, or for
  ITS picker to open.
* ``pick-release`` refuses a picker that belongs to a superseded scan (the
  picker carries the window's read-request number, ``ReleasePickerDialog.
  scan_request``) and keeps waiting for the current scan's own.
* ``rip`` waits, bounded, for a scan in flight, and then decides exactly as it
  would have without one.
* ``settle-scan`` waits for the scan the APP started, at launch or as a disc went
  in, and closes unanswered whatever it asks (TASKS R432). The owner's run of
  2026-12-25 was started 22 s after the app, and that scan's picker opened in the
  middle of the steps that open and close windows.

A window that does not count its scans (a test stand-in) reads as "unknown",
and the verbs behave as they did before: nothing here invents a scan to wait for.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QTimer

from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.script import Step

#: How long ``rescan`` waits for its scan. Run A's read and lookup took 15 s
#: (08:02:41.761 to 08:02:57.043), but a slow drive takes minutes and may
#: (``still_moving.DISC_SCAN``, TASKS R532). The app ends a scan itself: after 300 s
#: when the drive stops answering, three times at most with its two retries, and
#: after an hour whatever it does. A disc MusicBrainz does not know may be read once
#: more for its own titles, and when that fails once more to see that it is still the
#: same disc, each with the same hour (``ui/main_window_disc_text.py``).
#: This waits longer than any of them, so a script never acts on a read in flight, as
#: it did at 120 s (the owner's Run A, 2026-11-05 22:24 UTC).
#: ``tests/test_uiscript_scan_verbs.py`` holds the relation.
RESCAN_WAIT_S: Final[float] = 11100.0
#: How long ``rip`` waits for a scan in flight before pressing Start anyway.
RIP_SCAN_WAIT_S: Final[float] = RESCAN_WAIT_S
#: After the disc read ends, how long the MusicBrainz lookup (and a single
#: candidate's release fetch) may take to land. Run A's took 0.6 s.
LOOKUP_GRACE_S: Final[float] = 30.0


def scan_request(window: object) -> int | None:
    """The window's disc-read request number (``DiscReadRetries.request``), which
    every Rescan, drive change and insertion advances; None when not counted."""
    value = getattr(getattr(window, "_disc_retries", None), "request", None)
    return value if isinstance(value, int) else None


def scan_running(window: object) -> bool:
    """True while the window's disc read (``DiscInfoWorker``) is in flight."""
    is_running = getattr(getattr(window, "_disc_info_thread", None), "isRunning", None)
    return bool(callable(is_running) and is_running())


def start_must_wait(window: object) -> bool:
    """True while a disc read has the drive, or a stop that could end a new rip runs.

    The window refuses Start for the second with a box a script has to answer (R532).
    """
    stopping = getattr(window, "_a_stop_could_reach_a_new_rip", None)
    return scan_running(window) or (callable(stopping) and stopping() is True)


def superseded_picker(window: object, dialog: object) -> str:
    """Why ``dialog`` must not be answered, or ``""`` when it may be.

    A picker stamped with an older scan's request than the window's current one
    asks a question nobody is waiting for; its answer was run A's wrong answer.
    """
    asked = getattr(dialog, "scan_request", None)
    current = scan_request(window)
    if not isinstance(asked, int) or current is None or asked >= current:
        return ""
    return (
        f"the release picker open is scan {asked}'s, and scan {current} has started "
        "since (a rescan or a disc read): its answer would be for a scan nobody is "
        "waiting for, so it is not answered, and the current scan's own picker is "
        "waited for instead"
    )


class ScanVerbsMixin:
    """The ``rescan`` handler and the scan waits ``rip``/``pick-release`` share."""

    if TYPE_CHECKING:
        _window: QWidget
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

        def _loaded_track_count(self) -> int: ...

    def _do_rescan(self, step: Step) -> None:
        """Re-run the whole disc pipeline (disc info → MusicBrainz) for the drive,
        and wait for it.

        Goes through the window's own `_on_drive_changed`, which is exactly what the
        Rescan button's `drive_changed` signal triggers — rather than poking the
        probe directly, which would skip the wiring the button depends on. Deferred
        like `open`: the scan spawns workers, and returning to the event loop first
        keeps the runner's own tick responsive.
        """
        picker = getattr(self._window, "_drive_picker", None)
        device = picker.current_device() if picker is not None else None
        if not device:
            self._record(
                step,
                Outcome.FAIL,
                "no drive is selected, so there is nothing to rescan",
            )
            return
        handler = getattr(self._window, "_on_drive_changed", None)
        if handler is None:
            self._record(step, Outcome.ERROR, "the window has no _on_drive_changed()")
            return
        before = scan_request(self._window)
        QTimer.singleShot(0, lambda: handler(device))
        if before is None:
            self._record(step, Outcome.PASS, f"rescanning {device}")
            return
        done_at: list[float] = []
        self._arm_deadline(
            step,
            RESCAN_WAIT_S,
            lambda: self._scan_settled(f"rescanned {device}", before, done_at),
        )
        self._deadline_timeout_detail = (
            f"rescan of {device}: the disc read had not finished after "
            f"{RESCAN_WAIT_S:.0f}s, so later steps would act on a scan in flight"
        )

    def _do_settle_scan(self, step: Step) -> None:
        """Wait for the scan the app started by itself, and put away its question.

        For the start of a section that opens and closes windows: after it, no
        window of the app's own is up and none is on its way, so
        ``expect-dialog none`` is true and stays true. The question is closed
        with Cancel, which changes nothing: the disc stays unidentified until a
        ``rescan`` asks again, and the section that needs it does that.
        """
        current = scan_request(self._window)
        if current is None:
            self._record(
                step, Outcome.PASS, "this window counts no disc scans: nothing to wait"
            )
            return
        done_at: list[float] = []
        what = "the app's own disc scan"
        self._arm_deadline(
            step,
            RESCAN_WAIT_S,
            # `- 1`: the current scan is the one waited for, not one after it.
            lambda: (
                self._scan_settled(what, current - 1, done_at)
                and self._close_what_the_scan_asked()
            ),
        )
        self._deadline_timeout_detail = (
            f"{what} had not finished after {RESCAN_WAIT_S:.0f}s, so its question "
            "could still open over a later step"
        )

    def _close_what_the_scan_asked(self) -> bool:
        """Cancel the picker or the unknown-album offer the scan opened. True."""
        from platterpus.uiscript import runner as _runner

        for dialog in (_runner._release_picker(), _runner._unknown_album_dialog()):
            if dialog is not None:
                title = dialog.windowTitle()
                dialog.reject()
                self._deadline_detail += f"; closed {title!r} with Cancel, unanswered"
        return True

    def _scan_settled(self, what: str, before: int, done_at: list[float]) -> bool:
        """One poll of a scan's wait: True once a scan after ``before`` has an
        outcome, described in ``_deadline_detail`` as ``what``'s."""
        from platterpus.uiscript import runner as _runner

        current = scan_request(self._window)
        if current is None or current <= before:
            return False  # the deferred handler has not started the scan yet
        dialog = _runner._release_picker()
        if dialog is not None and not superseded_picker(self._window, dialog):
            count = len(getattr(dialog, "_releases", []) or [])
            self._deadline_detail = (
                f"{what}: its release picker is open ({count} candidate(s))"
            )
            return True
        if scan_running(self._window):
            done_at.clear()  # a retried read: the lookup grace starts again after it
            return False
        if not done_at:
            done_at.append(time.monotonic())
        release = _runner._held_release_id(self._window)
        loaded = self._loaded_track_count()
        if loaded and _runner._MBID_RE.match(release):
            self._deadline_detail = (
                f"{what}: release {release}, {loaded} track(s) loaded"
            )
            return True
        if _runner._unknown_album_dialog() is not None:
            self._deadline_detail = (
                f"{what}: MusicBrainz does not know this disc "
                "('Rip as unknown album' is open)"
            )
            return True
        if time.monotonic() - done_at[0] < LOOKUP_GRACE_S:
            return False
        self._deadline_detail = (
            f"{what}: the disc read finished, and no release was "
            f"identified within {LOOKUP_GRACE_S:.0f}s of it ({loaded} row(s) loaded)"
        )
        return True

    def _wait_for_scan_then(
        self, step: Step, decide: Callable[[], tuple[Outcome, str]]
    ) -> bool:
        """For ``rip``: if a disc read or an earlier stop is running, wait for it
        (bounded), then ``decide`` as the verb would have. False: none; decide now.

        After the read ends, Start stays disabled until the lookup lands, so the
        wait also allows :data:`LOOKUP_GRACE_S` for the controls to say they can
        start. ``decide`` re-checks everything where the press HAPPENS.
        """
        if not start_must_wait(self._window):
            return False
        done_at: list[float] = []
        waited_from = time.monotonic()

        def ready() -> bool:
            if start_must_wait(self._window):
                done_at.clear()
                return False
            if not done_at:
                done_at.append(time.monotonic())
            controls = getattr(self._window, "_rip_controls", None)
            can_start = getattr(controls, "can_start", None)
            startable = bool(callable(can_start) and can_start())
            from platterpus.uiscript import runner as _runner

            if (
                not startable
                and _runner._active_dialog() is None
                and time.monotonic() - done_at[0] < LOOKUP_GRACE_S
            ):
                return False
            outcome, detail = decide()
            self._deadline_outcome = outcome
            self._deadline_detail = (
                f"{detail} (after waiting {time.monotonic() - waited_from:.1f}s "
                "for a disc read or an earlier stop to end)"
            )
            return True

        self._arm_deadline(step, RIP_SCAN_WAIT_S, ready)
        self._deadline_timeout_detail = (
            "a disc read, or the stop of one, was still running after "
            f"{RIP_SCAN_WAIT_S:.0f}s, so Start was not pressed"
        )
        return True
