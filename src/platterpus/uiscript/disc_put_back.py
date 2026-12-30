"""A disc put back to end a swap: the step answers what MusicBrainz opens for it.

**Why** (TASKS R396, the owner's Full acceptance run of 2026-12-19 with 0.7.138).
A swap that ends because a person put back a disc this run had already read (a
census's or the disc loop's end, an optional part skipped) used to end the moment
the drive read the disc's ID. MusicBrainz is asked about that disc next, and what
it opens arrives a second or more later: the release picker for a disc with
several releases, the "Rip as unknown album" offer for a disc it does not know.
No step was left to answer it, so it sat until the run's 90 s guard closed it
with Cancel and recorded a FAIL against whatever step ran then:

* 13:20:59Z: disc ``PKt4…`` (MusicBrainz does not know it) was put back at L880
  to skip the unknown-disc part; its swap ended at 13:20:52Z on the disc ID, the
  offer opened 7 s later, and the guard closed it at 13:22:29Z, charged to L920;
* 13:14:59Z: the reference disc (four releases) was put back to end the census;
  its picker sat 91.6 s and the app closed it itself on the next insertion,
  1.6 s inside the guard's reach.

So the step that ended on the disc waits for MusicBrainz's answer about it, up to
``SETTLE_S`` (the census's own wait for a new disc), answers what it opens, and
says so in its row: recorded, never silent. What each kind of swap answers is its
own (:meth:`DiscPutBackMixin._put_back_census`,
:meth:`DiscPutBackMixin._put_back_loop`); the waiting is :func:`answer_put_back`.

Threading: GUI thread only, from the runner's tick; nothing here blocks.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from platterpus.uiscript.disc_swap import SETTLE_S, SwapRequest

if TYPE_CHECKING:
    from PySide6.QtWidgets import QDialog, QWidget

    from platterpus.uiscript.disc_ledger import NeedLedger

log = logging.getLogger(__name__)

#: How a step answers one dialog: answer it, and return the row's sentence.
Answer = Callable[["QDialog"], str]


def answer_put_back(
    window: QWidget,
    state: dict[str, float | str],
    now: float,
    pick: Answer,
    offer: Answer,
) -> str | None:
    """What MusicBrainz opened for the disc put back, answered; None to wait on.

    ``state["put_back_from"]`` is when the disc was last being read. Returns the
    sentence the step's row carries: what was answered, ``""`` when MusicBrainz
    asked nothing (a release was held at once), or that it had not answered
    within ``SETTLE_S``. A picker an older scan left (``superseded_picker``) is
    not this disc's, so it is not answered here. Never raises on a window
    missing a name: each is read with ``getattr``.
    """
    from platterpus.uiscript.runner import (
        _held_release_id,
        _release_picker,
        _unknown_album_dialog,
    )
    from platterpus.uiscript.scan_verbs import scan_running, superseded_picker

    picker = _release_picker()
    if picker is not None and not superseded_picker(window, picker):
        said = pick(picker)
        log.info("ui script: the disc put back: %s", said)
        return said
    dialog = _unknown_album_dialog()
    if dialog is not None:
        said = offer(dialog)
        log.info("ui script: the disc put back: %s", said)
        return said
    tracks = int(getattr(window, "_current_num_tracks", 0) or 0)
    if _held_release_id(window) and tracks:
        return ""
    if scan_running(window):
        state["put_back_from"] = now  # its own titles are being read: not waiting yet
    since = state.get("put_back_from", now)
    if isinstance(since, float) and now - since >= SETTLE_S:
        return (
            f"MusicBrainz had not answered for it within {SETTLE_S:.0f}s, so "
            "nothing it opened was answered by this step."
        )
    return None


class DiscPutBackMixin:
    """The answers ``swap-disc`` and ``next-disc`` give for a disc put back."""

    if TYPE_CHECKING:
        _window: QWidget
        _swap_first: str
        _start_release: str

        def _needs_ledger(self) -> NeedLedger: ...

    def _put_back_census(
        self,
        request: SwapRequest,
        _disc: str,
        state: dict[str, float | str],
        now: float,
    ) -> str | None:
        """``swap-disc``'s answer: Cancel, as for a census's new disc.

        A census needs no release (``DiscSwapVerbsMixin._settle``), and an
        optional part the person skipped by putting a disc back needs none.
        """
        why = (
            "a census needs no release"
            if request.until_none
            else "the part it skipped needs no release"
        )

        def cancel(what: str) -> Answer:
            def answer(dialog: QDialog) -> str:
                dialog.reject()
                return f"The {what} its return opened was closed with Cancel ({why})."

            return answer

        return answer_put_back(
            self._window,
            state,
            now,
            cancel("release picker"),
            cancel("unknown-album offer"),
        )

    def _release_read_for(self, disc: str) -> str:
        """The release this run read for ``disc`` before, or ``""``."""
        if not disc:
            return ""
        for entry in reversed(self._needs_ledger().discs):
            if entry.facts.disc_id == disc and entry.facts.release_id:
                return entry.facts.release_id
        if disc == str(getattr(self, "_swap_first", "") or ""):
            return str(getattr(self, "_start_release", "") or "")
        return ""

    def _put_back_loop(
        self,
        _request: SwapRequest,
        disc: str,
        state: dict[str, float | str],
        now: float,
    ) -> str | None:
        """``next-disc``'s answer: the release this run read for the disc, if any.

        The loop is over, so no part reads this disc again, but the disc you
        started with is often the one put back, and Z17's ``pick-release
        started`` then asks for its release: answered with that release here, it
        finds it held (a Cancel would leave the disc unidentified and Z17 waiting
        on a picker that never comes back). Any other disc's picker, and the
        unknown-album offer, are closed with Cancel, the answer that chooses
        nothing. Never the first row: a release nobody chose is worse than none.
        """
        from platterpus.uiscript.runner import _accept_release_row, _match_release

        why = "the loop is over, and no part reads this disc again"
        prefer = self._release_read_for(disc)

        def pick(picker: QDialog) -> str:
            releases = list(getattr(picker, "_releases", []))
            index = _match_release(releases, prefer) if prefer else None
            if index is None:
                picker.reject()
                held = (
                    f"the release this run read for it, {prefer}, was not offered"
                    if prefer
                    else "this run read no release for it"
                )
                return (
                    "The release picker its return opened was closed with Cancel "
                    f"({held}; {why})."
                )
            problem = _accept_release_row(picker, index)
            if problem:
                picker.reject()
                return f"The release picker its return opened was closed with Cancel: {problem}."
            return (
                "The release picker its return opened was answered with the release "
                f"this run read for it before, {prefer} (row {index + 1} of "
                f"{len(releases)})."
            )

        def offer(dialog: QDialog) -> str:
            dialog.reject()
            return (
                "The unknown-album offer its return opened was closed with Cancel "
                f"({why})."
            )

        return answer_put_back(self._window, state, now, pick, offer)
