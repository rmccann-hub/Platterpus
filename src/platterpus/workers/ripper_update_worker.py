"""RipperUpdateWorker — asks the cyanrip fork whether a newer build is published.

One short HTTPS GET, which is exactly why it needs a worker: the GUI thread must
never block on the network, and a stalled or absent connection would freeze the
window for the whole timeout. Same minimal shape as
:class:`platterpus.workers.update_worker.UpdateCheckWorker`.

The worker does **not** read the config: the window reads the channel on the GUI
thread and hands it over as a plain string, so nothing touches shared state off-
thread. It also does not install anything — see
:mod:`platterpus.deps.ripper_offer` for why that is deliberate rather than
unfinished.

Signals:
  finished(object) — a :class:`~platterpus.deps.ripper_offer.RipperOffer`, always.
    Never ``None``: "couldn't determine" is a verdict this subsystem carries
    explicitly, and a null would push that distinction onto every caller.
"""

from __future__ import annotations

import dataclasses
import logging

from PySide6.QtCore import QObject, Signal, Slot

from platterpus.deps.ripper_manifest import CHANNEL_STABLE, CancellableFetcher
from platterpus.deps.ripper_offer import OFFER_NOT_DETERMINED, RipperOffer

log = logging.getLogger(__name__)


def _cancelled_offer(channel: str) -> RipperOffer:
    """The verdict a cancelled check reports: nothing determined, nothing to install.

    One function because the cancel is now checked at **two** points — before the
    binary probe and after it — and two copies of "the offer that must not trigger a
    modal" is two places for `install_commit` to creep back in. The empty
    ``install_commit`` is the load-bearing part: an offer with one is what the window
    answers with a modal install prompt, and a closing window must not raise one.
    """
    return RipperOffer(
        verdict=OFFER_NOT_DETERMINED,
        channel=channel,
        release=None,
        detail=(
            "The cyanrip update check was cancelled before it finished. "
            "Nothing was determined and nothing was changed."
        ),
    )


class RipperUpdateWorker(QObject):
    """QObject worker: fetch the fork's release manifest, emit an offer."""

    finished = Signal(object)  # RipperOffer

    def __init__(
        self,
        channel: str = CHANNEL_STABLE,
        installed_commit: str | None = None,
        parent: QObject | None = None,
    ) -> None:
        """``channel`` is the user's ripper update channel (``config.ripper_channel``).

        ``installed_commit`` is a **test seam only**: production leaves it ``None``
        and :meth:`_probe_installed_commit` reads the real binary on this thread.

        Note what ``None`` means downstream, because it changed on 2026-08-18 and the
        old meaning was the bug: :func:`~platterpus.deps.ripper_offer.evaluate_offer`
        now reads it as *"we could not identify a Platterpus-fork build"* and offers
        to install the expected one. It used to read it as *"assume the pinned
        commit"*, which reported a machine running **stock upstream cyanrip** as
        being on the fork's current release — a sentence assembled entirely from
        constants.
        """
        super().__init__(parent)
        self.channel: str = channel
        self.installed_commit: str | None = installed_commit
        # The interruptible fetch. Held on the instance so `cancel()` — called from
        # the GUI thread by `stop_thread` during `closeEvent` — can close the socket
        # out from under a blocked read. `QThread.quit()` cannot reach a thread
        # sitting in `read()`, and a flag the blocked call never checks is a false
        # promise (CLAUDE.md rule 9), so this is the handle that makes the cancel real.
        self._fetcher: CancellableFetcher = CancellableFetcher()
        #: True only while :meth:`_probe_installed_commit` is inside the container exec.
        #: Read by :meth:`cancel` so it interrupts the shared ``VERSION_PROBE`` singleton
        #: only when this worker is the one blocked in it — see :meth:`cancel`.
        #: Assignment of a bool is atomic under the GIL, which is all this needs: the GUI
        #: thread only ever reads it.
        self._probing: bool = False

    @Slot()
    def cancel(self) -> None:
        """Break whatever this worker is blocked in. Safe from any thread, and twice.

        **Two blocking calls, so two interrupters.** The fetch was the only one when
        this was written; probing the installed binary added a second and the cancel
        was not extended, which made it a false promise for the longer of the two
        (`CLAUDE.md` rule 9). `_probe_installed_commit` runs `check_cyanrip`, which
        runs `VERSION_PROBE` once per entry in `VERSION_FLAGS` at a 60-second timeout
        each — up to two minutes inside a `distrobox enter`, which `QThread.quit()`
        cannot reach and closing a socket does nothing about. `cancel_version_probes()`
        is the thing that SIGKILLs that child, and this worker never called it.

        **The probe interrupter is scoped to the probe phase, and that is a fix rather
        than a nicety.** ``VERSION_PROBE`` is a module-level singleton shared with the
        whole dependency subsystem, and its cancel flag is *sticky* — deliberately, to
        close the window between ``Popen`` returning and the child being registered. It
        is cleared only when a run completes. So calling ``cancel_version_probes()``
        while no probe is in flight left every *later* probe in the process refused,
        including ones belonging to other callers. Measured: after a bare
        ``worker.cancel()``, ``VERSION_PROBE._cancel_requested`` is ``True`` with nothing
        running and stays that way.

        Scoping it is race-free **for this worker** because the two phases are already
        ordered: :meth:`run` checks ``self._fetcher.cancelled`` immediately before
        starting the probe, so a cancel that lands earlier stops the probe from running
        at all, and one that lands during it finds :attr:`_probing` set. There is no gap
        for the sticky flag to cover here — which is why borrowing a shared object's
        stickiness was the wrong tool.
        """
        from platterpus.deps.checks import cancel_version_probes

        self._fetcher.cancel()
        if self._probing:
            cancel_version_probes()

    def _probe_installed_commit(self) -> str | None:
        """The fork commit of the binary that is **actually installed**.

        Read off the binary here, on the worker's own thread, rather than taken
        from the caller. That is the whole fix: this used to arrive as a
        constructor argument the window filled from a cached
        ``self._observed_ripper_banner`` — an attribute **assigned nowhere in the
        tree**. The read could not raise (``getattr`` with a default), so it
        yielded ``None`` on every call and :func:`evaluate_offer` fell back to the
        build-time constant ``FORK_PIN``. The dialog therefore told an operator
        running ``c4d1a00`` that they had *"release 11 (ddf7ac3)"*, and kept
        saying it after every successful install (2026-08-17).

        **A cached observation needs a producer somebody remembers to write; a
        probe does not.** So there is no cache any more.

        It belongs on this thread because the probe shells out to the
        host-exported ripper, which enters a Distrobox container — seconds on a
        cold container, and the GUI-thread rule forbids that on the main thread.

        Never raises and never blocks the result: every failure yields ``None``,
        which :func:`evaluate_offer` already treats as "fall back to the pin",
        and the constructor argument stays honoured as a test seam.
        """
        if self.installed_commit:
            return self.installed_commit
        try:
            from platterpus.deps.checks import check_cyanrip
            from platterpus.paths import CYANRIP_BINARY_DEFAULT
            from platterpus.ripper_identity import banner_line, fork_commit_from_banner

            # Flagged around the blocking call only, and cleared in a `finally` so an
            # exception cannot leave `cancel()` permanently authorised to cancel a
            # singleton this worker is not using. See `cancel`.
            self._probing = True
            try:
                probe = check_cyanrip(CYANRIP_BINARY_DEFAULT)
            finally:
                self._probing = False
            if not probe.present:
                return None
            return fork_commit_from_banner(banner_line(str(probe.raw_output or "")))
        except Exception:  # noqa: BLE001 — a probe must never fail the check
            log.warning("could not read the installed ripper banner", exc_info=True)
            return None

    @Slot()
    def run(self) -> None:
        from platterpus.deps.published_builds import published_rows
        from platterpus.deps.ripper_manifest import fetch_manifest
        from platterpus.deps.ripper_offer import evaluate_offer

        try:
            manifest = fetch_manifest(fetch=self._fetcher.fetch)
            if self._fetcher.cancelled:
                # **A cancelled check has no verdict, and must not produce one.**
                #
                # `cancel()` is called from `closeEvent`, so reaching here means the
                # window is going away. Falling through would probe the binary
                # (seconds of `distrobox enter` during teardown) and then hand the
                # GUI thread an offer — and since 2026-08-18 an offer can be one the
                # window responds to with a **modal install prompt**. Popping a modal
                # out of a closing window is the shape of bug this codebase keeps
                # paying for: a late queued signal doing real work after the decision
                # to stop.
                #
                # Emitting `not_determined` rather than returning silently is
                # deliberate: `finished` is what lets `stop_thread` join this thread,
                # and a worker that never finishes is a thread that gets abandoned
                # (CLAUDE.md rule 9).
                offer = _cancelled_offer(self.channel)
            else:
                installed = self._probe_installed_commit()
                if self._fetcher.cancelled:
                    # **The same check again, because the probe is the LONG phase.**
                    # A cancel arriving during `distrobox enter` (up to two minutes)
                    # would otherwise sail past the guard above — it was already
                    # evaluated — and hand a modal-triggering offer to a window that
                    # is tearing down. Checking once, before the shorter of the two
                    # blocking calls, was checking at the wrong end.
                    offer = _cancelled_offer(self.channel)
                else:
                    offer = evaluate_offer(
                        manifest, self.channel, installed_commit=installed
                    )
                    # The rows *Change cyanrip build…* lists (TASKS R262).
                    offer = dataclasses.replace(
                        offer, published=published_rows(manifest, self.channel)
                    )
        except Exception:  # noqa: BLE001 — a worker must always finish
            log.exception("ripper update check crashed")
            # **The recovery must not call the thing that just failed.**
            #
            # This branch originally rebuilt the verdict by calling `evaluate_offer`
            # again — reasoning that one expression of "not determined" beats two.
            # That reasoning is right in general and wrong here: if `evaluate_offer`
            # is what raised, the recovery raises too, `run()` propagates, and
            # `finished` is never emitted. A worker that never finishes is a thread
            # `stop_thread` cannot join, so closing the window waits out the whole
            # shutdown budget and then abandons it (CLAUDE.md rule 9).
            #
            # So the fallback is assembled here, from constants, with no call that
            # can fail. `tests/test_ripper_update_worker.py` pins it by making
            # `evaluate_offer` raise.
            offer = RipperOffer(
                verdict=OFFER_NOT_DETERMINED,
                channel=self.channel,
                release=None,
                detail=(
                    "Couldn't check for a newer cyanrip build — the check itself "
                    "failed. Your installed ripper is unchanged, and this is not "
                    "evidence that it is out of date. The details are in the log."
                ),
            )
        self.finished.emit(offer)
