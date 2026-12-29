"""``next-disc``: the Full run's disc loop asks for any disc (TASKS R388).

The owner, 2026-12-19: *"make it so you can use the order in any way"* and *"try
to amalgomize what you can into one and keep the test as easy and simple as
possible"*. Each run of ``run-block discloop ×N`` opens with this step: it lists
what the run still wants, in plain words, opens the tray, and takes ANY disc
this run has not read; a disc already read put back, the tray closed empty, or
no new disc in time ends the loop, and every optional need still open is then
declined, not failed. While it waits the console offers *This disc is damaged*
(:meth:`DiscLoopVerbsMixin.offer_damaged`), which the run never waits for.

It shares ``swap-disc``'s one wait (``DiscSwapVerbsMixin._wait_for_disc``), so a
disc is "new" by one rule and the tray is opened one way, and then readies the
disc to rip: a release picker is answered (the release of the disc before it,
if offered, so two discs of a set are tagged from one release; otherwise the
first row) and the unknown-album offer accepted, so each part can rip whatever
the disc turns out to be. The ledger and the classification are
``uiscript/disc_need_verbs.py``'s. Nothing blocks: the GUI thread reads what the
window concluded, and waits only through the runner's own deadline.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from platterpus.uiscript import disc_ledger, disc_roles
from platterpus.uiscript.disc_put_back import DiscPutBackMixin
from platterpus.uiscript.disc_roles import MB_KNOWN, MB_NOT_DETERMINED, MB_UNKNOWN
from platterpus.uiscript.disc_swap import (
    DEFAULT_MINUTES,
    MAX_MINUTES,
    SETTLE_S,
    SwapRequest,
    Verdict,
)
from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtCore import SignalInstance
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.disc_ledger import NeedLedger
    from platterpus.uiscript.disc_swap import DriveView
    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)


def loop_request(minutes: int, open_keys: tuple[str, ...]) -> SwapRequest:
    """The swap ``next-disc`` waits on: a census's, worded by what is wanted."""
    return SwapRequest(minutes, True, disc_ledger.short_wanted(open_keys))


def loop_announcement(request: SwapRequest, open_keys: tuple[str, ...]) -> str:
    """What the console shows when the tray opens for the next disc."""
    return (
        "NOW: put in another disc you have, in any order, and close the tray. "
        f"{disc_ledger.still_wanted(open_keys)} One disc can be several of these. "
        "When you have no more, close the tray with no disc in it (or put back a "
        "disc this run has already read): what is still wanted is then declined, "
        "not failed. The run carries on by itself once the drive has read the "
        f"disc (it waits up to {request.limit_text()})."
    )


def parse_minutes(args: tuple[str, ...]) -> tuple[int | None, str]:
    """``(minutes, problem)`` for ``next-disc [minutes]``. Never raises."""
    if not args:
        return DEFAULT_MINUTES, ""
    text = args[0]
    if not text.isdigit() or not 1 <= int(text) <= MAX_MINUTES:
        return None, f"wait 1 to {MAX_MINUTES} minutes, not {text[:20]!r}"
    return int(text), ""


class DiscLoopVerbsMixin(DiscPutBackMixin):
    """``next-disc`` and the console's damaged-disc offer."""

    if TYPE_CHECKING:
        _window: QWidget
        _index: int
        _swap_done_line: int | None
        _swap_done_why: str
        _swap_missing: str
        _swap_seen: list[str]
        _swap_countdown: tuple[str, float, int] | None
        _loop_asking: bool
        _loop_musicbrainz: str
        _offered_damaged: bool
        _loop_end_why: str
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

        def _reset_swap_state(self) -> None: ...

        def _tray_may_open(self, step: Step) -> str: ...

        def _drive_view(self) -> DriveView: ...

        def _wait_for_disc(
            self,
            step: Step,
            request: SwapRequest,
            device: str,
            taken_out: str,
            wanted: str,
            *,
            announcement: str,
            settle: Callable[..., bool],
            over: Callable[..., bool],
            put_back: Callable[..., str | None],
        ) -> None: ...

        def _new_disc_said(self, disc: str, taken_out: str, waited: float) -> str: ...

        def _needs_ledger(self) -> NeedLedger: ...

        def _publish_needs(self) -> None: ...

    # --- The console's damaged-disc offer --------------------------------------

    def disc_offer_open(self) -> bool:
        """The loop is asking for a disc now: the console offers the damaged mark."""
        waiting = getattr(self, "_swap_countdown", None)
        return bool(
            self._loop_asking
            and waiting is not None
            and waiting[2] == getattr(self, "_index", -1)
        )

    def disc_offered_damaged(self) -> bool:  # the console's button label
        return self._offered_damaged

    def offer_damaged(self) -> None:
        """The person says the disc going in now is damaged. GUI thread; no wait."""
        if not self.disc_offer_open() or self._offered_damaged:
            return
        self._offered_damaged = True
        said = (
            "noted: you marked the disc going in now as damaged; the run "
            "records it as offered by you, not measured"
        )
        log.info("ui script: %s", said)
        self.announced.emit(f"      {said}")

    # --- next-disc ---------------------------------------------------------------

    def _do_next_disc(self, step: Step) -> None:
        """Ask for any disc the run has not read, and ready it to rip."""
        if not hasattr(self, "_swap_seen"):
            self._reset_swap_state()
        self._swap_missing = ""
        minutes, problem = parse_minutes(step.args)
        if minutes is None:
            self._record(step, Outcome.ERROR, problem)
            return
        device = self._tray_may_open(step)
        if not device:
            return
        open_keys = self._needs_ledger().open_needs()
        request = loop_request(minutes, open_keys)
        self._offered_damaged = False
        self._loop_musicbrainz = MB_NOT_DETERMINED
        self._loop_asking = True
        self._wait_for_disc(
            step,
            request,
            device,
            self._drive_view().disc_id,
            "",
            announcement=loop_announcement(request, open_keys),
            settle=self._settle_loop_disc,
            over=self._loop_over,
            put_back=self._put_back_loop,
        )

    def _settle_loop_disc(
        self,
        request: SwapRequest,
        disc: str,
        state: dict[str, float | str],
        now: float,
        finish: Callable[[Outcome, str], bool],
        started: float,
    ) -> bool:
        """The loop's new disc: let MusicBrainz answer, then ready it to rip.

        A picker is answered with the release the disc before it was, if it is
        offered (so two discs of one set are tagged from one release), or else
        with its first row, as ``pick-release 1`` would; the unknown-album offer
        is accepted, as ``answer-dialog ok`` would. Neither within two minutes of
        its last read: the disc is taken, MusicBrainz's answer "not determined".
        """
        from platterpus.uiscript.runner import (
            _accept_release_row,
            _held_release_id,
            _match_release,
            _release_picker,
            _unknown_album_dialog,
        )
        from platterpus.uiscript.scan_verbs import scan_running, superseded_picker

        said = self._new_disc_said(disc, "", now - started).split("; ")[0]
        picked = state.get("picked")
        tracks = int(getattr(self._window, "_current_num_tracks", 0) or 0)
        held = _held_release_id(self._window)
        if isinstance(picked, str):
            if held and tracks:
                self._loop_musicbrainz = MB_KNOWN
                return finish(Outcome.PASS, f"{said}; {picked}; release {held}")
        else:
            picker = _release_picker()
            if picker is not None and not superseded_picker(self._window, picker):
                releases = list(getattr(picker, "_releases", []))
                ledger = self._needs_ledger()
                before = (
                    ledger.entry(ledger.set_waiting) if ledger.set_waiting else None
                )
                prefer = before.facts.release_id if before is not None else ""
                index = _match_release(releases, prefer) if prefer else None
                row = index if index is not None else 0
                problem = _accept_release_row(picker, row)
                if problem:
                    picker.reject()
                    return finish(Outcome.INFO, f"{said}; {problem}")
                why = (
                    "the release of the disc before it"
                    if index is not None
                    else "its first row"
                )
                state["picked"] = (
                    f"MusicBrainz offered {len(releases)} release(s), and {why} "
                    f"was chosen (row {row + 1})"
                )
                return False
            offer = _unknown_album_dialog()
            if offer is not None:
                offer.accept()
                self._loop_musicbrainz = MB_UNKNOWN
                return finish(
                    Outcome.PASS,
                    f"{said}; MusicBrainz does not know it, and 'Rip as unknown "
                    "album' was accepted, so it is ready to rip as an unknown album",
                )
            if held and tracks:
                self._loop_musicbrainz = MB_KNOWN
                return finish(Outcome.PASS, f"{said}; MusicBrainz release {held}")
        if scan_running(self._window):
            state["settle_from"] = now  # its own titles are being read
        settle_from = state.get("settle_from", now)
        if isinstance(settle_from, float) and now - settle_from >= SETTLE_S:
            return finish(
                Outcome.PASS,
                f"{said}; MusicBrainz had not answered within {SETTLE_S:.0f}s, so "
                "whether it knows this disc is not determined",
            )
        return False

    def _loop_over(
        self,
        step: Step,
        request: SwapRequest,
        verdict: Verdict | None,
        disc: str,
        waited: float,
        finish: Callable[[Outcome, str], bool],
    ) -> bool:
        """The person ended the loop: decline what is still wanted, end the block."""
        if verdict is Verdict.DONE_EMPTY:
            why = "the tray was closed with no disc in it"
        elif verdict is Verdict.DONE_REPEAT:
            why = f"a disc this run had already read was put back ({disc})"
        else:
            why = f"no new disc was put in within {waited / 60:.0f} minutes"
        self._loop_end_why = why
        self._swap_done_line = step.line_no
        self._swap_done_why = f"the discs are done: {why}"
        declined = self._needs_ledger().decline_open(f"declined when {why}")
        self._publish_needs()
        named = "; ".join(disc_roles.NEEDS_BY_KEY[k].name for k in declined)
        met = ", ".join(self._swap_seen) or "none identified"
        return finish(
            Outcome.INFO,
            f"the discs are done: {why}. "
            + (f"Declined, not failed: {named}. " if named else "")
            + f"Discs met by this run: {met}. The rest of this block's runs are "
            "not run.",
        )
