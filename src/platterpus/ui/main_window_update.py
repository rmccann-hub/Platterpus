"""In-app self-update flow for the main window (KDD-17b).

Extracted from ``main_window`` (2026-06-13 modularization) as a mixin so
the update concern lives in one focused file while its methods stay
reachable as ``window._on_...`` (which the test-suite and Qt signal
connections rely on). ``MainWindow`` inherits this; the methods run with
``self`` being the real window.

Contract this mixin expects from the host window (all set in
``MainWindow.__init__``):
  * ``self._update_worker`` / ``self._update_thread`` — the check worker+thread slots
  * ``self._install_worker`` / ``self._install_thread`` — the install worker+thread slots
  * ``self._install_dialog`` / ``self._install_post_download`` — the progress
    dialog handle + phase flag the install signal-handlers read (so they can be
    bound methods queued to the GUI thread, not worker-thread closures)
  * ``self`` is a ``QWidget`` (used as the parent for dialogs)

Future contributors: the actual download/verify/install lives in
``update_install.py`` and ``workers/update_worker.py`` — this file is only
the GUI orchestration (threads, the progress dialog, the restart prompt).
A delta-update path via AppImageUpdate is still possible (the build embeds
zsync update-information); wiring it would slot in at ``_on_update_result``
beside the in-app download branch.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QThread
from PySide6.QtWidgets import (
    QAbstractButton,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStatusBar,
    QWidget,
)

from platterpus import exit_audit, hard_exit
from platterpus.ui import message_boxes, status_notes
from platterpus.ui.dialogs.open_windows import newest_modal
from platterpus.ui.main_window_shared import MainWindowShared
from platterpus.ui.window_modality import run_window_modal

if TYPE_CHECKING:
    from platterpus.ui.ripper_picker import RipperPickerDialog
    from platterpus.update_reply import PendingChecks, UpdatesReply

log = logging.getLogger(__name__)

#: The title of every box answering the cyanrip check (TASKS R262).
RIPPER_ANSWER_TITLE: str = "cyanrip update"


# Environment variables the AppImage runtime (python-appimage's AppRun) injects
# into THIS process. They point at the *current* AppImage's mount/interpreter, so
# handing them to the freshly-installed AppImage makes its bundled Python load the
# OLD mount's libs/modules — which crashes the new instance on startup. That's the
# silent "it closed but didn't reopen" after an update (real-user report,
# 2026-06-27). Drop them so the new AppImage's own AppRun sets them fresh.
_APPIMAGE_ENV_VARS: tuple[str, ...] = (
    "APPDIR",
    "APPIMAGE",
    "ARGV0",
    "LD_LIBRARY_PATH",
    "PYTHONHOME",
    "PYTHONPATH",
    "PYTHONNOUSERSITE",
    "PYTHONDONTWRITEBYTECODE",
    "GIT_EXEC_PATH",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "GDK_PIXBUF_MODULE_FILE",
    "GDK_PIXBUF_MODULEDIR",
)


def _relaunch_env() -> dict[str, str]:
    """The environment to launch the updated AppImage with: the current env with
    the OLD AppImage mount scrubbed out of it.

    The old AppImage's AppRun injects **many** vars that point into its mount
    (``$APPDIR``, e.g. ``/tmp/.mount_platterXXXX``): ``LD_LIBRARY_PATH``,
    ``PYTHONPATH``, and — the ones a fixed name-blocklist keeps missing —
    ``QT_PLUGIN_PATH`` / ``QML2_IMPORT_PATH`` / ``GI_TYPELIB_PATH`` /
    ``GST_PLUGIN_*`` / ``XDG_DATA_DIRS`` additions. When *this* process exits the
    mount vanishes, so any such var handed to the NEW instance sends it looking
    into a gone directory and it aborts on startup — the silent "it closed but
    didn't reopen" (real-user reports 2026-06-27 and again on 0.4.6, where the
    Qt platform plugin couldn't be found). A name blocklist can't win that
    whack-a-mole, so we scrub by **value**: drop any var — or any single segment
    of a ``PATH``-style list — whose value points into the old mount, and let the
    new AppRun set everything fresh. Session vars (HOME, DISPLAY, WAYLAND_DISPLAY,
    DBUS_SESSION_BUS_ADDRESS, XDG_RUNTIME_DIR, LANG, XAUTHORITY, …) don't point
    into the mount, so they're kept untouched. The named list is retained as a
    belt for flag-style vars (e.g. PYTHONDONTWRITEBYTECODE) that carry no path.
    """
    import os

    # The old mount root. AppRun sets $APPDIR to it; the AppImage runtime's
    # default mount prefix is /tmp/.mount_ — match either so we catch the mount
    # even if $APPDIR is somehow unset.
    appdir = (os.environ.get("APPDIR") or "").strip()
    markers = [m for m in (appdir, "/tmp/.mount_") if m]  # noqa: S108 — the AppImage runtime's mount prefix, matched in paths, never created or written

    def _into_old_mount(segment: str) -> bool:
        return any(marker in segment for marker in markers)

    cleaned: dict[str, str] = {}
    for key, value in os.environ.items():
        if key in _APPIMAGE_ENV_VARS:
            continue  # named AppRun var → always let the new AppRun re-set it
        if not _into_old_mount(value):
            # Hand it over exactly as it is: a colon does not make a value a path
            # list. Splitting it, and dropping the empty piece, turned DISPLAY=":0"
            # into "0" (TASKS R346; the consequence is in `window_system.py`).
            cleaned[key] = value
            continue
        # A path list (PATH, XDG_DATA_DIRS, QT_PLUGIN_PATH, …): keep only the
        # segments that DON'T point into the old mount, so e.g. PATH keeps its
        # system entries. A single value, or nothing left, is dropped.
        kept = [s for s in value.split(os.pathsep) if s and not _into_old_mount(s)]
        if kept:
            cleaned[key] = os.pathsep.join(kept)
    return cleaned


def _is_download_phase(status_message: str) -> bool:
    """True while the update is still DOWNLOADING (a determinate %-complete bar),
    False once it's moved to verify/install (a busy "working" bar — those phases
    have no meaningful percentage and are quick, so a bar pinned at 100% looked
    frozen). Keys on the phase labels ``update_install.download_and_install``
    emits via its ``status`` callback ("Checking…", "Downloading…", then
    "Verifying…"/"Installing…")."""
    return status_message.startswith(("Checking", "Downloading"))


def download_bar_text(percent: float, elapsed_s: float) -> str:
    """The download bar's own text: the percentage, and the time left once the
    download's pace can be read from it (TASKS R262: the bar rendered empty in
    the owner's screenshot, so it said nothing at all).

    The pace is the percentage so far over the time so far, which needs a known
    size (a percentage at all) and a few seconds of download. Before that, and
    for an unknown size, it says only what it knows. Pure; never raises.
    """
    shown = max(0, min(100, int(percent)))
    if percent <= 0 or percent >= 100 or elapsed_s < 2:
        return f"{shown}%"
    left = round(elapsed_s * (100 - percent) / percent)
    if left >= 60:
        return f"{shown}% — about {left // 60} min {left % 60} s left"
    return f"{shown}% — about {left} s left"


class UpdateMixin(MainWindowShared):
    """Help → Check for updates…, and the download/verify/install/restart UI."""

    #: The automatic check's offer that is WAITING for the main window (TASKS
    #: R96), or None. Any later check or install clears it, so a held offer that
    #: a newer answer superseded is dropped rather than shown. A class default,
    #: so `MainWindow.__init__` (at its size cap) needs no line.
    _held_ripper_offer: object | None = None
    #: The status-bar note offering to rebuild cyanrip (TASKS R249), once a
    #: launch at most; ``None`` until a rip shows the build needs it.
    _ripper_rebuild_note: QWidget | None = None
    _ripper_rebuild_offered: bool = False
    #: *Change cyanrip build…* while it is open, so the cyanrip check's answer
    #: reaches its published list (TASKS R262); ``None`` otherwise.
    _ripper_picker: RipperPickerDialog | None = None
    #: Check for updates while its two answers come in (TASKS R262), and the
    #: reply's install actions while its box is open.
    _updates_check: PendingChecks | None = None
    _updates_reply: UpdatesReply | None = None
    #: The download window's bar, and when the download started, for its text.
    _install_bar: QProgressBar | None = None
    _install_started_at: float = 0.0
    # Replaced whole, never mutated, so the shared class default stays empty.
    _updates_reply_actions: dict[QAbstractButton, str] = {}

    if TYPE_CHECKING:

        def _note_newest_release(self, info: object) -> None: ...  # RunTestsMixin

    def _offer_ripper_rebuild(self, rip_log: object) -> None:
        """After a rip: offer to rebuild an approved cyanrip built without the
        release option (`handshake_approval.rebuild_offer`). Once per launch, a
        status-bar note with a button, never a box over the results."""
        from platterpus import handshake_approval

        text = handshake_approval.rebuild_offer(rip_log)
        if not text or self._ripper_rebuild_offered:
            return
        self._ripper_rebuild_offered = True
        log.info("offering to rebuild cyanrip: %s", text)
        if not isinstance(self, QMainWindow):
            return  # a test double; the log line is the record
        self._ripper_rebuild_note = _new_rebuild_note(
            self.statusBar(), text, self._on_rebuild_ripper_clicked
        )

    def _on_rebuild_ripper_clicked(self) -> None:
        """Rebuild the approved build through the wizard's own engine, which now
        passes the manifest's options (PLANNING KDD-49). Never during a rip."""
        from platterpus.deps.fork_source import FORK_PIN

        if getattr(self, "_rip_thread", None) is not None:
            if isinstance(self, QMainWindow):
                self.statusBar().showMessage(
                    "ⓘ A rip is running. Rebuild cyanrip when it has finished."
                )
            return
        if self._ripper_rebuild_note is not None:
            self._ripper_rebuild_note.setVisible(False)
        log.info("rebuilding cyanrip %s with the manifest's options", FORK_PIN)
        self._begin_ripper_install(None, FORK_PIN)

    def _on_check_updates(self) -> None:
        """Help → Check for updates…: Platterpus AND cyanrip, one reply.

        TASKS R262 (the owner, 2026-12-04): there was one check per program,
        each with its own answer box. Both checks start here, each on its own
        worker thread (a slow connection must not freeze the window), and the
        reply waits for both (`_maybe_answer_updates`). A cyanrip check already
        running, the launch-time one, is not started twice: its answer is taken
        for this reply when it lands.
        """
        from platterpus.update_reply import PendingChecks

        if self._updates_check is not None:  # a check is already running
            return
        self._updates_check = PendingChecks()
        self._start_app_update_check()
        self._on_check_ripper_updates()

    def _start_app_update_check(self) -> None:
        """Ask GitHub, on a worker thread, for our newest release; once at a time.

        Asked by *Check for updates…* and by the Run tests screen (TASKS R165).
        """
        if self._update_thread is not None:  # already being asked
            return
        from platterpus.workers import start_worker_thread
        from platterpus.workers.update_worker import UpdateCheckWorker

        # The channel is read HERE, on the GUI thread, and handed to the
        # worker as a plain string: the worker must not touch the config.
        self._update_worker = UpdateCheckWorker(channel=self._update_channel())
        self._update_thread = QThread(self)
        self._update_worker.finished.connect(self._on_update_result)
        start_worker_thread(
            self._update_worker, self._update_thread, self._update_worker.run
        )

    # --- The RIPPER's updates, which are a different question ----------------
    #
    # The app's own update is routine: take it, restart, carry on. A newer *ripper*
    # can be, and used not to be treated that way at all.
    #
    # REDESIGNED 2026-08-18, on the maintainer's instruction: *"the autoupdate on
    # platterpus should take the next viable candidate without the user needing to
    # pick … it shouldnt need to be explicity callled out by eitether rop unless very
    # impartant"*, and *"assume last most stable is good, then if beta flags are
    # checked, look for those, but it should still be an autoupdate."*
    #
    # What was here refused to install anything, ever, and ended every answer with a
    # command line carrying a SHA. The refusal had a real reason — a build our record
    # has not approved makes every subsequent rip report `unapproved` — but it was
    # applied to *every* build rather than to the ones it describes. The operator who
    # reported this had `c4d1a00` installed against a `ddf7ac3` pin and was told their
    # build was unrecognised and to install a released one themselves. The app knew
    # which build it wanted; only the person was allowed to act on it.
    #
    # So the split is by CONSEQUENCE, which is what the original reasoning was
    # actually about (see `deps/ripper_offer.py`):
    #
    #   * `offer.auto_installable` — our own record approves this build, so taking it
    #     costs nothing and there is nothing to read. One click, no SHA. This covers
    #     the overwhelmingly common case: getting back onto the build this Platterpus
    #     was verified against.
    #   * otherwise — the "very important" case. The offer states the consequence and
    #     hands over `--install-ripper <commit>`, and the app does not do it for you.
    #     A specific pin is a deliberate act, which is why it stayed a command line
    #     and is what a rig script calls.
    #
    # The install itself drives `HostSetup` — the SAME step engine as the setup wizard
    # and `--install-ripper` (Critical rules #6 and #12). No second installer exists.

    def _on_check_ripper_updates(self, *, automatic: bool = False) -> None:
        """Ask the fork's release manifest what it has published.

        Off-thread for the same reason every other network call here is: a stalled
        connection must not freeze the window for the whole timeout.

        ``automatic`` marks the launch-time check, whose result stays **silent unless
        it is actionable**. A check the user did not ask for must not interrupt them
        to say "nothing to do" — that is how an update prompt becomes something people
        dismiss without reading, which costs exactly the notice that mattered.

        **Keyword-only, and that is load-bearing.** This is connected to a
        ``QAction.triggered``, which emits ``bool checked`` — a *positional*
        argument. With ``automatic`` positional it happened to work (a non-checkable
        action emits ``False``), but it was right by accident: making the action
        checkable, or any future emitter passing ``True``, would silently turn the
        menu item into a check that stays quiet when it has nothing to offer. Behind
        ``*``, Qt sees a slot taking no positional arguments and passes none, so the
        two can never be confused.
        """
        if self._ripper_update_thread is not None:  # a check is already running
            return
        from platterpus.workers import start_worker_thread
        from platterpus.workers.ripper_update_worker import RipperUpdateWorker

        self._held_ripper_offer = None  # this check's answer supersedes it

        self._ripper_check_is_automatic = automatic
        # The channel is read HERE, on the GUI thread, and handed over as plain data —
        # the worker must not touch the config off-thread. The installed build is NOT
        # read here: probing it shells out to the host export, which enters a
        # container, so it belongs on the worker (see `_probe_installed_commit`).
        self._ripper_update_worker = RipperUpdateWorker(
            channel=self._ripper_channel(),
        )
        self._ripper_update_thread = QThread(self)
        self._ripper_update_worker.finished.connect(self._on_ripper_update_result)
        start_worker_thread(
            self._ripper_update_worker,
            self._ripper_update_thread,
            self._ripper_update_worker.run,
        )

    def _maybe_check_ripper_updates(self) -> None:
        """The automatic check, fired once shortly after launch.

        Deliberately *not* gated behind a preference. The thing it looks for is a
        mismatch between the installed ripper and the build this Platterpus was
        verified against — a state in which every rip the user makes carries
        ``unapproved`` into its archival record. A setting to stop being told that
        would be a setting to silently degrade one's own library.

        It is silent when there is nothing to do, and it never blocks the window.

        **During a rip it waits, and runs once the rip has ended**: the offer's install
        replaces the very binary doing the ripping. Until 2026-12-28 it was skipped
        there until the next launch (TASKS R336), so a user who always starts a rip at
        once was never told that the wrong build is installed.

        **It does not run when the window is not on screen.** The timer was armed at launch and
        fires seconds later; by then the window may have been closed, or never shown.
        An offer's whole premise is somebody looking at the app, so `isVisible()` is
        the third of the three conditions this check is subject to — *a person is
        here*, *they are not busy*, *they asked or it matters enough to ask anyway*
        (`docs/architecture.md` §3.12a). Found 2026-08-18: `test_app_smoke` starts
        the real app and closes the window, and the timer still fired on it,
        leaving an install dialog standing over the rest of the suite. A user meets
        the same shape as a dialog appearing after they quit.
        """
        # **A dialog or another window in use does not skip it (TASKS R96).**
        # Its answer, if it has one to offer, waits for the main window
        # (`_hold_automatic_ripper_offer`); so only the reasons that make the
        # check itself wrong stop it: nobody is there (skip), a rip is running (wait).
        absent = self._no_one_to_ask()
        if absent:
            log.info("skipping the automatic cyanrip check — %s", absent)
            return
        if not self._rip_blocker():
            self._on_check_ripper_updates(automatic=True)
            return
        from platterpus.ui.hold_for_user import hold_until_free

        hold_until_free(
            self,
            lambda: self._on_check_ripper_updates(automatic=True),
            still_wanted=lambda: not self._no_one_to_ask(),
            what="automatic cyanrip check",
            also_busy=self._rip_blocker,
        )

    def _interruption_blocker(self) -> str:
        """Why we must **not** raise a dialog *right now*, or ``""`` if we may.

        The three conditions of `docs/architecture.md` §3.12a — *a person is here*,
        *they are not busy*, *nothing else has the floor* — as a value rather than as
        three copies of an ``if``. "Busy" covers a rip **and** an unattended
        acceptance session; see the comment at that check for why the second is
        not implied by the first.

        **It returns a reason instead of a bool** so every refusal can name itself in
        the log. A skipped interruption that logs "skipped" is indistinguishable from
        one that skipped for the wrong reason.

        **And it exists to be called TWICE: once when the check is armed and again
        when its result arrives.** Those are different instants and the gap between
        them is long — `fetch_manifest` plus a `distrobox enter` version probe, tens
        of seconds on a cold container. Checking only at the arming instant made the
        docstring above ("It does not run during a rip") a property of *when the timer
        fired*, not of the flow: a user who inserted a disc and started ripping while
        the worker was still probing got a window-modal install offer over the live
        progress view, with *"Install it now"* pre-selected — one keypress from
        replacing the binary that was mid-rip. Found by review, 2026-08-18. This is
        §3.12a's own corollary applied to the *second* deferral, the worker's latency,
        which is the long one.

        The third condition is new with the same fix. A launch-armed timer can fire
        inside the first-run setup question's nested ``exec()`` loop, stacking a
        window-modal *"cyanrip update"* box on top of an application-modal *"Set up
        Platterpus?"* — input-blocked, and answering both runs the install pipeline
        twice. ``open_windows.newest_modal()`` answers "does something else have
        the floor", for a window shown without taking focus too (TASKS R432).

        **Split in three since TASKS R96**, so the held automatic offer can tell a
        reason to drop (:meth:`_no_one_to_ask`) from a reason to wait
        (:meth:`_rip_blocker`, :meth:`_modal_floor_blocker`); this stays their sum.
        It deliberately does NOT gain `ui.hold_for_user`'s "another window of ours
        is in use" test: it also answers a check the user starts from Setup &
        Updates, which is then the active window, and that check is answered now.
        """
        return (
            self._no_one_to_ask() or self._rip_blocker() or self._modal_floor_blocker()
        )

    def _rip_blocker(self) -> str:
        """``"a rip is running"`` while one is, else ``""``: a reason to WAIT."""
        return "a rip is running" if self._rip_thread is not None else ""

    def _no_one_to_ask(self) -> str:
        """Why nobody is there to answer an unprompted offer, or ``""``.

        The half of :meth:`_interruption_blocker` that DROPS a held offer rather
        than delaying it (TASKS R96): a window that is not shown, or an
        unattended acceptance session, will not become a person by waiting.
        """
        if not self.isVisible():
            return "the window is not shown"
        # **An acceptance session is a rip and then some.** The overnight batch
        # drives the real window unattended for hours — it opens dialogs, checks
        # what is on screen, and dismisses what it finds — so a modal that
        # appears while it runs is both an interruption nobody is there to answer
        # AND a dialog the script's own `cancel` verb may sweep up. That is
        # exactly the 2026-08-18 rig defect (an AppImage-integration offer opened
        # four seconds into a scripted run, failed the step in flight, and was
        # then clicked away by the script), and this offer is worse than that one
        # was: it would replace the ripper binary the batch is measuring, so
        # every section after it would be evidence about a different subject.
        #
        # `_rip_blocker` does not cover it. A session spends most of its
        # hours between rips — probing, comparing, waiting — and the window is
        # every bit as unavailable then.
        #
        # Read through `getattr` because `_acceptance_layout` is declared on
        # `ProvisioningMixin`: the concrete `MainWindow` inherits both mixins, but this
        # one must not import that one to see it. A window without the provisioning
        # mixin has no session, so `None` is the right default, not a fail-open.
        session: object | None = getattr(self, "_acceptance_layout", None)
        if session is not None:
            return "an acceptance test session is running"
        return ""

    def _modal_floor_blocker(self) -> str:
        """Why a dialog must not be STACKED right now, or ``""`` if it may open.

        The narrow half of :meth:`_interruption_blocker`, split out on 2026-09-21
        because two different questions were sharing one answer:

        * *"May I interrupt this person?"* — the full test, for an offer **nobody
          asked for**. A hidden window or a running rip means the answer is no,
          because the premise of an unprompted offer is somebody sitting there.
        * *"May I open a dialog on top of what is already on screen?"* — this one.
          It is about **stacking**, and it applies even to work the user asked for
          and even when the window is not visible, because the failure it prevents
          is two modals fighting over one input queue.

        Using the wide test for the second question was wrong in the expensive
        direction: it would have held back the resolution of a **missing required
        dependency** — the thing that stops the app working at all — because the
        window happened not to be shown yet. `_interruption_blocker` delegates
        here rather than restating it: a second copy of a safety check is a second
        thing to drift.
        """
        modal = newest_modal()
        if modal is not None:
            # **Including one of ours.** The first draft of this excluded
            # `self._ripper_offer_box`, reasoning that our own dialog should not block
            # us — which is exactly backwards: an offer already standing is the one
            # modal we most need to not stack on, because opening a second box
            # overwrites `_ripper_offer_box` and orphans the first one's pending
            # answer. There is no path that needs the exemption, and the exemption was
            # a hole. Any modal blocks.
            return f"a dialog already has the floor ({type(modal).__name__})"
        if self._ripper_offer_box is not None:
            # Belt to the above's braces: a box we opened but that Qt does not report
            # as the active modal yet (it is shown asynchronously by `open()`).
            return "a cyanrip install offer is already open"
        return ""

    def _ripper_channel(self) -> str:
        """The user's *ripper* update channel, defensively.

        Read off the live config rather than cached at construction, so flipping the
        setting takes effect on the next check without a restart. A value the
        validator would reject falls back to ``stable`` — widening what a user is
        offered is not a safe direction to fail in.
        """
        from platterpus.deps.ripper_manifest import CHANNEL_STABLE, CHANNELS

        channel = str(getattr(self._config, "ripper_channel", CHANNEL_STABLE) or "")
        return channel if channel in CHANNELS else CHANNEL_STABLE

    def _on_ripper_update_result(self, offer: object) -> None:
        """Act on the verdict: install on one click when it costs nothing to.

        The **offer** decides; this method only renders it. That division is
        deliberate and `deps/ripper_offer.py` carries the reasoning — a dialog that
        re-derives "is this safe" is a second opinion free to disagree with the one in
        the report a rip writes.
        """
        from platterpus.deps.ripper_offer import (
            OFFER_AVAILABLE,
            OFFER_MISMATCHED,
            RipperOffer,
        )

        self._ripper_update_worker = None
        self._ripper_update_thread = None
        automatic = self._ripper_check_is_automatic
        self._ripper_check_is_automatic = False

        # *Change cyanrip build…* asked, or is open while the launch check lands:
        # its published list is the answer (TASKS R262). The launch check's own
        # offer, if it has one, still waits for the main window below.
        if self._ripper_picker is not None:
            self._ripper_picker.show_published(offer)
            if not automatic:
                return
        # Check for updates is waiting for this answer: it goes into that one
        # reply, launch check or not, and the reply offers the install.
        if self._updates_check is not None:
            self._updates_check.ripper = offer
            self._updates_check.ripper_landed = True
            self._maybe_answer_updates()
            return

        detail = str(
            getattr(offer, "detail", "") or "Couldn't check for a newer ripper."
        )
        verdict = str(getattr(offer, "verdict", "") or "")
        install_commit = str(getattr(offer, "install_commit", "") or "")
        auto_installable = bool(getattr(offer, "auto_installable", False))

        # An unasked-for check stays quiet unless there is a one-click action. It must
        # not interrupt to report "you're current", and it must not interrupt to
        # report a build the user would have to install by hand — that is a menu
        # answer, not a launch-time one.
        #
        # **And it offers upgrades and repairs, never a step backwards.** A user who
        # is AHEAD of the pin is on a published release they installed on purpose —
        # during a joint test session, say — and `up_to_date` is the verdict that
        # says so. That state still carries a one-click way back (the menu offers
        # it, and the paragraph explains why their rips report `unapproved`), but
        # raising it unprompted at every launch would be the app nagging somebody to
        # undo a deliberate decision. Exactly the *"unless very important"* line the
        # redesign was asked for, applied to the direction of travel.
        # **The OFFER decides whether it may interrupt, not a verdict list here.** This
        # was `verdict in (OFFER_AVAILABLE, OFFER_MISMATCHED)` — which cannot see the
        # fact that settles it. `OFFER_MISMATCHED` is also what an *unreachable
        # manifest* produces for a build we could not place, and in that state an
        # unrecognised commit is indistinguishable from one of the fork's newer
        # releases: so the check raised an every-launch modal offering a step
        # *backwards* to somebody who had upgraded on purpose. Only `evaluate_offer`
        # knows whether it managed to read the manifest, so only it can answer this.
        auto_surfaceable = (
            offer.may_surface_unprompted
            if isinstance(offer, RipperOffer)
            else verdict in (OFFER_AVAILABLE, OFFER_MISMATCHED)
        )
        if automatic and not (install_commit and auto_installable and auto_surfaceable):
            log.info(
                "automatic cyanrip update check: %s (nothing to offer silently)",
                verdict or "no verdict",
            )
            return
        with_consent = bool(getattr(offer, "installable_with_consent", False))
        if automatic and not self._host_stack_ready():
            # **No ripper on this computer: setup is the answer, not this offer**
            # (UX review of 0.7.127, F2). On every fresh install this check ran
            # before setup and raised a "cyanrip update" box nobody asked for, on
            # top of the first-run question and whatever followed it. Setup
            # installs the approved build anyway, and the window already says the
            # tools are missing. A check the user starts still answers.
            log.info(
                "automatic cyanrip update offer not shown — no ripper is installed "
                "yet, and setup installs the approved build"
            )
            return
        if automatic:
            # Nobody asked for it, so it can hold (TASKS R96): it waits for the
            # main window instead of being dropped by whatever is open now.
            self._hold_automatic_ripper_offer(
                offer, detail, install_commit, needs_consent=with_consent
            )
            return

        # **Re-check, now.** The guards in `_maybe_check_ripper_updates` were true when
        # the check was ARMED; this runs after the worker's own latency (a manifest
        # fetch plus a `distrobox enter` probe), so a rip may have started, the window
        # may have gone, or another dialog may have the floor. See
        # `_interruption_blocker` — a precondition checked only at scheduling time is
        # not a precondition of the thing that happens.
        blocker = self._interruption_blocker()
        if blocker:
            # A check the user ASKED for still gets an answer — dropping it silently
            # is the no-op-failure shape this project forbids — but never the install
            # action, and never stacked on another modal.
            log.info(
                "cyanrip update check answered without the install offer — %s", blocker
            )
            if not self.isVisible() or self._ripper_offer_box is not None:
                return
            if newest_modal() is not None:
                return
            detail = (
                f"{detail}\n\nPlatterpus will not change the ripper while {blocker}. "
                "Check again from Help → Check for updates… when you are ready."
            )
            install_commit = ""

        # **CONSENT IS A THIRD STATE, not a synonym for "approved".** A build our
        # record approves is offered with no consequence to weigh; a build the
        # ACCEPTANCE RUN demands is offered with the consequence stated and a
        # non-default button. What must never happen again is the third case of
        # 2026-09-03: the app requiring a build, declining to install it, and
        # printing a shell command in a program built so there is no shell.
        if install_commit and (auto_installable or with_consent):
            self._offer_ripper_install(
                offer, detail, install_commit, needs_consent=with_consent
            )
            return

        box = QMessageBox(self)
        # `open()`, not `exec()`, for the same reason `_offer_ripper_install` uses it:
        # THIS METHOD IS A QUEUED SLOT. It is the update worker's `result` signal, so an
        # `exec()` here spins a nested event loop inside whatever the GUI thread was
        # doing — the hazard `docs/architecture.md` §3.12a names. It shipped as `exec()`
        # because the structural guard that caught the offer dialog was scoped to that
        # one method, and its docstring waved the rest of the mixin through as
        # *"a menu action is user-initiated and synchronous"* — true of
        # `_on_check_ripper_updates`, and not true of this. The guard names the right
        # rule and picked the wrong subject; it covers both now.
        #
        # `WA_DeleteOnClose` because `open()` returns immediately and Qt owns the widget
        # through its parent: without it every check would leave a hidden QMessageBox
        # parented to the window for the life of the process.
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        # One title for the cyanrip check's answers, this and the install offer
        # below (TASKS R262: they read "Check for cyanrip updates" and "cyanrip
        # update", and the first named a button that is gone).
        box.setWindowTitle(RIPPER_ANSWER_TITLE)
        box.setText(detail)
        # PlainText, not Qt's default AutoText: this paragraph carries a version
        # string and a commit from a *network document*, and Qt auto-detects HTML —
        # a value containing `<` would be swallowed as an unknown tag and the user
        # would never learn text went missing. Same sweep as every other widget
        # carrying dependency output (CLAUDE.md rule 12, inbound seam).
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.setIcon(
            QMessageBox.Icon.Information
            if verdict in (OFFER_AVAILABLE, OFFER_MISMATCHED)
            else QMessageBox.Icon.NoIcon
        )
        box.open()

    def _hold_automatic_ripper_offer(
        self, offer: object, detail: str, commit: str, *, needs_consent: bool
    ) -> None:
        """Open the automatic check's install offer once the main window is free.

        TASKS R96: it used to be dropped by anything open when the answer landed,
        and saw only a modal dialog, so it opened over Setup & Updates. It now
        waits through `ui.hold_for_user`, like the album picker. The WAIT reasons
        are the shared predicate's (a dialog open, another window of ours in use)
        plus :meth:`_rip_blocker` and :meth:`_modal_floor_blocker` (a rip running,
        an offer already open); the DROP reasons are :meth:`_no_one_to_ask` and a
        newer check or install, either of which clears ``_held_ripper_offer``.

        **Only the automatic check comes here.** A check the user starts from
        Help → Check for updates… is answered at once, with that window active: holding it
        until they left the window they asked from would answer nobody.
        """
        from platterpus.ui.hold_for_user import hold_until_free

        self._held_ripper_offer = offer

        def forget() -> None:
            if self._held_ripper_offer is offer:
                self._held_ripper_offer = None

        def still_wanted() -> bool:
            if self._held_ripper_offer is not offer:
                return False  # a newer check or an install superseded it
            absent = self._no_one_to_ask()
            if absent:
                log.info("automatic cyanrip update offer dropped — %s", absent)
            return not absent

        def show() -> None:
            forget()
            self._offer_ripper_install(
                offer, detail, commit, needs_consent=needs_consent
            )

        hold_until_free(
            self,
            show,
            still_wanted=still_wanted,
            what="automatic cyanrip update offer",
            on_drop=forget,
            also_busy=lambda: self._rip_blocker() or self._modal_floor_blocker(),
        )

    def _offer_ripper_install(
        self, offer: object, detail: str, commit: str, *, needs_consent: bool = False
    ) -> None:
        """Ask once, then install.

        ``needs_consent`` distinguishes the two reasons we are here. Without it the
        offer costs nothing — our record approves the build. With it, the build is
        the one **our own acceptance run demands** while no closed round has
        approved it: the consequence is real, `detail` already states it, and the
        button is deliberately not the default so the dialog cannot be dismissed
        into an install by reflex.

        "Ask once" is the whole shape: the consent happens here, and the progress
        dialog that follows starts immediately rather than presenting a second button
        for the same decision.

        **`open()`, never `exec()`, and that is not a style choice.** This dialog is
        raised from a *queued signal* — the update worker finishing — which on the
        automatic path was itself started by a timer. `exec()` spins a **nested event
        loop** inside whatever the GUI thread was doing, which is the modal-dialog
        trap `CLAUDE.md`'s GUI-thread rule names, arriving from a new direction: not
        a slot doing blocking work, but a slot *becoming* blocking work for its
        caller. Measured 2026-08-18: the suite reached this line from an unrelated
        test's `qapp.processEvents()` and stopped there with no one to click the
        button. A user can hit the same shape — a nested loop under a repaint, or
        under another dialog — and the symptom there is a frozen window.

        `open()` shows the dialog and returns; the answer arrives on
        :meth:`_on_ripper_offer_answered`, a bound method on the GUI thread. The box
        and the pending offer are held on ``self`` for the same reason the install
        progress dialog is: a handler that must survive the call that created it
        cannot close over local state.
        """
        from platterpus.deps.ripper_offer import install_question

        box = QMessageBox(self)
        # Deleted when it closes, as its sibling in `_on_ripper_update_result` is:
        # `open()` returns at once and the window owns the box, so without this
        # every offer stayed behind as a hidden, modal child (the 2026-11-03 Full
        # run listed one on every screenshot step). Both slots below run before
        # the deferred delete, and each clears `_ripper_offer_box`.
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.setWindowTitle(RIPPER_ANSWER_TITLE)
        # One fact and one question in plain words; the paragraph written for the
        # record (handshake round, approval, why) is under Show Details, where a
        # person who wants it can read it (UX review of 0.7.127, F2). Both are
        # PlainText: a QMessageBox's details pane is always plain text.
        box.setText(install_question(offer, needs_consent=needs_consent))
        box.setDetailedText(detail)
        box.setTextFormat(Qt.TextFormat.PlainText)  # see `_on_ripper_update_result`
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.setIcon(
            QMessageBox.Icon.Warning if needs_consent else QMessageBox.Icon.Information
        )
        install = box.addButton(
            "Install it anyway" if needs_consent else "Install it now",
            QMessageBox.ButtonRole.AcceptRole,
        )
        decline = box.addButton("Not now", QMessageBox.ButtonRole.RejectRole)
        # The DEFAULT is the safe answer when there is a consequence: Enter or a
        # stray double-click must not accept a build that makes every later rip
        # report `unapproved`. Accessibility note — the marker is the icon AND the
        # button wording, never colour alone (`CLAUDE.md` → accessibility).
        box.setDefaultButton(decline if needs_consent else install)
        self._ripper_offer_box = box
        self._ripper_offer = offer
        self._ripper_offer_commit = commit
        box.buttonClicked.connect(self._on_ripper_offer_answered)
        # `finished` covers the ways out that click no button — Esc, the window's
        # close box. Without it the slots below stay set, pointing at a dialog
        # nobody can answer, and PySide6 turns the next access into "Internal C++
        # object already deleted" once Qt reaps it. Qt emits `buttonClicked` first,
        # so the handler above has already read and cleared them on the normal path
        # and this is a no-op there.
        box.finished.connect(self._on_ripper_offer_dismissed)
        box.open()

    def _on_ripper_offer_dismissed(self, _result: int) -> None:
        """Drop the offer slots when the dialog goes away without a button."""
        if self._ripper_offer_box is None:
            return  # answered already; `_on_ripper_offer_answered` cleared them
        log.info("cyanrip install offer dismissed (%s)", self._ripper_offer_commit)
        self._ripper_offer_box = None
        self._ripper_offer = None
        self._ripper_offer_commit = ""

    def _on_ripper_offer_answered(self, button: QAbstractButton) -> None:
        """The install offer's answer (GUI thread — `buttonClicked` from our own box).

        Keys on the button's **role**, not on identity with a stashed handle: the
        role is what the choice means, and it survives a future edit that rebuilds
        the buttons. Anything that is not an accept is a decline, which is the safe
        direction — an unrecognised answer must not install a ripper.

        ``button`` is typed as the real ``QAbstractButton``, not ``object``. The
        ``object`` convention in this codebase is for payloads Qt's **queued**
        connections have flattened (see the ``Signal(object)`` declarations); this
        signal is emitted by our own widget on this same thread with a concrete
        type, so ``object`` was over-caution rather than accuracy — and it made
        ``buttonRole(button)`` a type error rather than a call. Widening a type to
        get past a checker is forbidden (rule #10); this is the opposite, and CI's
        ``typecheck`` is what surfaced it.
        """
        box = self._ripper_offer_box
        offer, commit = self._ripper_offer, self._ripper_offer_commit
        self._ripper_offer_box = None
        self._ripper_offer = None
        self._ripper_offer_commit = ""
        if box is None:
            return
        accepted = box.buttonRole(button) == QMessageBox.ButtonRole.AcceptRole
        if not accepted:
            log.info("cyanrip install declined by the user (%s)", commit)
            return
        self._begin_ripper_install(offer, commit)

    def _on_pick_ripper_build(self) -> None:
        """Settings → Change cyanrip build… (TASKS R262).

        One window for what were two buttons: the builds built into Platterpus,
        and the fork's newest published builds, which the cyanrip check fetches
        on its worker thread (`_on_check_ripper_updates`) and
        `_on_ripper_update_result` hands to the open window. Nothing here blocks:
        one `exec()` of a dialog that does no work, then one delegation to
        `_begin_ripper_install`, the one install path. A published row comes with
        the offer carrying the fork's build options for it; a built-in row with
        none (`offer=None` is safe there: `_begin_ripper_install` narrows it).

        Empty means cancelled, and cancelled installs nothing.
        """
        from platterpus.ui.ripper_picker import RipperPickerDialog

        dialog = RipperPickerDialog(
            self,
            channel=self._ripper_channel(),
            save_setting=self._save_user_setting,
            request_check=self._on_check_ripper_updates,
        )
        self._ripper_picker = dialog
        try:
            dialog.start_check()
            accepted = run_window_modal(dialog)
        finally:
            # `finally`: anything delivered into the nested loop can raise, and a
            # picker left registered would swallow every later check's answer.
            self._ripper_picker = None
        commit = dialog.chosen_pin()
        if not accepted or not commit:
            log.info("cyanrip build picker closed; nothing installed")
            return
        log.info("cyanrip build picked in the GUI: %s", commit)
        self._begin_ripper_install(dialog.chosen_offer(), commit)

    def _begin_ripper_install(self, offer: object, commit: str) -> None:
        """Build and install ``commit`` through the setup wizard's own step engine.

        **The same engine, not a copy.** `CLAUDE.md` Critical rule #6 puts every
        dependency install in one subsystem, and rule #12 names ``--install-ripper``
        as driving *"the same step engine as the wizard rather than a copied shell
        snippet"* — a second install path would drift the first time a build
        dependency changed, and would drift silently, because both would still
        produce a working binary most of the time.

        Every step is idempotent, so for a machine that is already set up this is a
        no-op through seven steps and a rebuild on the eighth. That is why it is safe
        to run the whole pipeline rather than reaching inside it for one step: a
        pipeline entered at the middle is a second pipeline.

        The blocking work (git, meson, ninja, `sudo install`, `distrobox-export` —
        minutes of it) runs on `HostSetupWorker`'s thread. Nothing here calls
        subprocess: this is the dialog-that-does-blocking-work trap `CLAUDE.md` names,
        and the dialog below is the one that already avoids it.
        """
        from platterpus.deps.fork_source import target_for_commit

        self._held_ripper_offer = None  # an install supersedes a waiting offer
        from platterpus.deps.host_setup import HostSetup
        from platterpus.deps.ripper_offer import RipperOffer
        from platterpus.deps.step_engine import SubprocessRunner
        from platterpus.ui.host_setup_dialog import HostSetupDialog, ripper_update_copy

        # The manifest's build options and version **for the commit we are actually
        # installing** — resolved by the offer, not read off `offer.release` here.
        #
        # This used to take both fields off `offer.release` unconditionally, with a
        # comment asserting they described "THIS commit". For the rollback offer they
        # do not: the row is the head the user is sitting on and `commit` is the older
        # pin we are putting back. That shipped `-Ddeclare_released=true` into a
        # `meson setup` of a commit with no `meson_options.txt` (configure fails
        # outright, so the one-click repair could never succeed) and wrote a banner no
        # build prints into the log. `RipperOffer.build_hint` carries the reasoning and
        # the measurements; the UI's job is to ask, not to decide.
        hint_version: str | None = None
        hint_options: tuple[str, ...] = ()
        if isinstance(offer, RipperOffer):
            hint_version, hint_options = offer.build_hint()
        target = target_for_commit(
            commit, version=hint_version, meson_options=hint_options
        )
        log.info("installing cyanrip %s (expects %s)", target.pin, target.expectation)
        dialog = HostSetupDialog(
            self,
            host_setup=HostSetup(runner=SubprocessRunner(), fork_target=target),
            # The words, markup and all, are built beside `SetupCopy`, which
            # escapes the pin (tests/test_labels_state_their_text_format.py).
            copy=ripper_update_copy(target.pin),
            start_immediately=True,
        )
        # **Through the window's one wizard chokepoint, not `dialog.exec()`.**
        # This is the second place a `HostSetupDialog` is created, and it installs
        # the same thing into the same container as `open_host_setup_dialog` — so
        # "is an install running?" has to have one answer. Calling `exec()` here
        # directly is how a dependency-check result arriving in a nested loop could
        # start a build alongside the setup wizard's. See `run_setup_wizard`.
        self.run_setup_wizard(lambda: dialog)

    def _update_channel(self) -> str:
        """The user's update channel, defensively.

        Read off the live config rather than cached at construction, so flipping the
        setting takes effect on the next check without a restart. A value the
        validator would reject falls back to ``stable``: widening what a user is
        offered is not a safe direction to fail in.
        """
        from platterpus.update_check import CHANNEL_STABLE, CHANNELS

        channel = str(getattr(self._config, "update_channel", CHANNEL_STABLE) or "")
        return channel if channel in CHANNELS else CHANNEL_STABLE

    def _on_update_result(self, info: object) -> None:
        """The app check's answer (``None`` when GitHub could not be reached):
        kept for the one reply Check for updates gives (TASKS R262), and told to
        the Run tests screen, which may be the one that asked (TASKS R165)."""
        self._update_worker = None
        self._update_thread = None
        self._note_newest_release(info)
        pending = self._updates_check
        if pending is None:
            return
        pending.app = info
        pending.app_landed = True
        self._maybe_answer_updates()

    def _maybe_answer_updates(self) -> None:
        """Both checks have answered: show the one reply."""
        from platterpus import __version__, appimage_integration
        from platterpus.ui.setting_homes import home_path
        from platterpus.update_check import CHANNEL_BETA
        from platterpus.update_reply import compose

        pending = self._updates_check
        if pending is None or not pending.complete:
            return
        self._updates_check = None
        reply = compose(
            pending.app,
            pending.ripper,
            current=__version__,
            on_beta=self._update_channel() == CHANNEL_BETA,
            channel_home=home_path("update_channel"),
            appimage=appimage_integration.appimage_path() is not None,
            # A rip that started while the checks ran: answer, install nothing.
            busy=self._rip_blocker(),
        )
        self._show_updates_reply(reply)

    def _show_updates_reply(self, reply: UpdatesReply) -> None:
        """The reply box: what is current, what has an update, an install for each.

        `open()`, never `exec()`: this runs from a worker's queued signal, and a
        nested event loop there is the hazard `docs/architecture.md` §3.12a names.
        PlainText: it carries version strings and the fork's own words. A
        pre-release and a build needing consent are never the default button.
        """
        from platterpus.update_reply import TITLE

        box = QMessageBox(self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.setWindowTitle(TITLE)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(reply.text)
        if reply.details:
            box.setDetailedText(reply.details)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.setIcon(
            QMessageBox.Icon.Information
            if reply.app_version or reply.ripper_commit
            else QMessageBox.Icon.NoIcon
        )
        actions: dict[QAbstractButton, str] = {}
        default: QPushButton | None = None
        if reply.app_version:
            app = box.addButton(
                "&Update Platterpus"
                if reply.app_in_place
                else "&Open the download page",
                QMessageBox.ButtonRole.ActionRole,
            )
            actions[app] = "app"
            if not reply.app_is_prerelease:
                default = app
        if reply.ripper_commit:
            ripper = box.addButton(
                "Install the cyanrip build &anyway"
                if reply.ripper_needs_consent
                else "&Install the cyanrip build",
                QMessageBox.ButtonRole.ActionRole,
            )
            actions[ripper] = "ripper"
            if default is None and not reply.ripper_needs_consent:
                default = ripper
        close = box.addButton(QMessageBox.StandardButton.Close)
        box.setDefaultButton(default if default is not None else close)
        self._updates_reply = reply
        self._updates_reply_actions = actions
        box.buttonClicked.connect(self._on_updates_reply_answered)
        box.open()

    def _on_updates_reply_answered(self, button: QAbstractButton) -> None:
        """Run the install the reply's clicked button names (GUI thread)."""
        reply, action = self._updates_reply, self._updates_reply_actions.get(button)
        self._updates_reply, self._updates_reply_actions = None, {}
        if reply is None or action is None:
            return  # Close, or the box went away
        if action == "ripper":
            log.info("check for updates: installing cyanrip %s", reply.ripper_commit)
            self._begin_ripper_install(reply.ripper_offer, reply.ripper_commit)
        elif reply.app_in_place:
            self._begin_update_install(reply.app_version)
        else:
            # `open_web_url`, not `QDesktopServices.openUrl` directly: it checks
            # the bool that says nothing claims the URL, and shows the address.
            from platterpus.ui.external_open import open_web_url

            open_web_url(reply.app_url, parent=self, what="download page")

    def _begin_update_install(self, version: str) -> None:
        """Download + verify + install `version` off-thread with progress.

        The worker's progress/status/finished signals are connected to BOUND
        METHODS of this window — NOT local closures or a lambda. This is for
        correctness, not style: a closure/lambda has no QObject receiver, so Qt
        connects it as a DIRECT connection and runs it on the *worker* thread
        when the signal fires there. These handlers touch the progress dialog (a
        widget) and pop a QMessageBox, and doing that off the GUI thread is
        illegal in Qt — it froze the window mid-update ("Not Responding",
        real-user report 2026-06-27). A bound method of this (GUI-thread) window
        is delivered as a queued connection, so it runs on the GUI thread. (Same
        bug + fix as the launch dependency check.)
        """
        if self._install_thread is not None:  # an install is already running
            return
        from platterpus.ui.plain_text import plain_progress_dialog
        from platterpus.workers import start_worker_thread
        from platterpus.workers.update_worker import UpdateInstallWorker

        self._install_worker = UpdateInstallWorker(version)
        self._install_thread = QThread(self)

        # PlainText from the first text on: `version` is the update server's, and
        # the worker's status sentences follow it into this label
        # (`ui/plain_text.py`; QProgressDialog's own label guesses its format).
        dialog = plain_progress_dialog(
            f"Downloading Platterpus {version}…", "Cancel", 0, 100, self
        )
        # Named for what it updates (TASKS R262: it read "Updating"), and a bar
        # that shows its text whatever the style: the percentage and time left.
        dialog.setWindowTitle(f"Updating Platterpus to {version}")
        bar = QProgressBar(dialog)
        bar.setTextVisible(True)
        bar.setFormat(download_bar_text(0, 0))
        dialog.setBar(bar)
        self._install_bar = bar
        self._install_started_at = time.monotonic()
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setMinimumDuration(0)
        # Stashed on self so the worker→GUI handlers can be bound methods
        # (queued to the GUI thread). `_install_post_download` flips once we
        # leave the download phase, so a late progress(100) can't re-pin a
        # static 100% after we've switched to the busy "working" indicator.
        self._install_dialog = dialog
        self._install_post_download = False

        self._install_worker.progress.connect(self._on_install_progress)
        self._install_worker.status.connect(self._on_install_status)
        self._install_worker.finished.connect(self._on_update_install_finished)
        # Cancel button → stop between chunks; the worker cleans up the .part.
        # Route through a GUI-thread bound method (NOT worker.cancel directly):
        # the worker is blocked inside run() on its own thread, so a queued call
        # to its slot would never be delivered until the download already
        # finished. Setting the flag from the GUI thread (the receiver lives
        # here) runs immediately; the worker's chunk loop reads it. (Atomic bool.)
        dialog.canceled.connect(self._on_install_cancel_requested)
        # Standard teardown + start (finished → quit → deleteLater, run on spin-up).
        start_worker_thread(
            self._install_worker, self._install_thread, self._install_worker.run
        )
        dialog.show()

    def _on_install_cancel_requested(self) -> None:
        """Cancel button clicked (GUI thread) — set the worker's flag directly.

        Runs on the GUI thread (the dialog is a GUI-thread object), so this is a
        direct call that flips the worker's atomic ``_cancelled`` bool right away;
        the worker's download loop checks it between chunks. Connecting the
        button to ``worker.cancel`` instead would *queue* the call to the worker's
        blocked event loop, so it would never fire until the download finished.
        """
        if self._install_worker is not None:
            self._install_worker.cancel()

    def _on_install_progress(self, percent: float) -> None:
        """Update the download progress bar (GUI thread — queued from the
        worker's ``progress`` signal)."""
        dialog = self._install_dialog
        if dialog is None or self._install_post_download:
            return  # verify/install run as a busy bar, not a percentage
        if percent < 0:  # size unknown → busy indicator
            dialog.setRange(0, 0)
        else:
            dialog.setRange(0, 100)
            dialog.setValue(int(percent))
            if self._install_bar is not None:
                self._install_bar.setFormat(
                    download_bar_text(
                        percent, time.monotonic() - self._install_started_at
                    )
                )

    def _on_install_status(self, message: str) -> None:
        """Reflect the current phase (GUI thread — queued from the worker's
        ``status`` signal)."""
        dialog = self._install_dialog
        if dialog is None:
            return
        dialog.setLabelText(message)
        # Once past the download the operation can't be safely cancelled (the
        # file swap is atomic), so retire the Cancel button (real-user report
        # 2026-06-13). And verify/install have no meaningful percentage and are
        # quick, so a bar pinned at 100% looked frozen ("hanging on 100%",
        # 2026-06-27) — switch to a MOVING busy indicator so it reads "working".
        if not _is_download_phase(message):
            if self._install_bar is not None:
                self._install_bar.setFormat(message)
            dialog.setCancelButton(None)
            self._install_post_download = True
            dialog.setRange(0, 0)

    def _on_update_install_finished(self, ok: bool, payload: str) -> None:
        """Close the progress dialog; restart into the new version on success.

        Runs on the GUI thread (``finished`` is connected to this bound method,
        so Qt queues it there), which is what makes building the QMessageBox
        below safe — doing it on the worker thread is what froze the window.
        """
        from platterpus import appimage_integration as ai

        dialog = self._install_dialog
        self._install_dialog = None
        self._install_bar = None
        self._install_post_download = False
        if dialog is not None:
            try:
                dialog.close()
            except Exception:  # noqa: BLE001, S110 — closing UI must never block the flow
                pass
        self._install_worker = None
        self._install_thread = None
        if not ok:
            message_boxes.warning(
                self,
                "Update failed",
                f"The update wasn't installed: {payload}\n\n"
                "Nothing was changed — you can keep using this version or "
                "download the new one from the releases page.",
            )
            return
        new_path = Path(payload)
        # Point the menu/desktop entries at the new file (best-effort —
        # normally a no-op since the path is the same canonical location).
        try:
            ai.integrate(new_path)
        except Exception:  # noqa: BLE001 — the update itself succeeded
            log.exception("post-update re-integration failed")
        if self._ask_before_closing(
            "Restarting",
            lambda stops: message_boxes.question(
                self,
                "Update installed",
                "The new version is installed. Restart Platterpus now?\n\n"
                + (f"⚠ {stops}\n\n" if stops else "")
                + "Heads-up: the first launch of a new version unpacks itself, so "
                "the window can take 20–30 seconds to reappear — that's normal. "
                "Give it a moment before reopening it yourself.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
                if stops
                else QMessageBox.StandardButton.Yes,
            ),
        ):
            import subprocess

            # Log the relaunch explicitly. The new AppImage cold-extracts on its
            # first run (a 230 MB file → the window can take 20-30s to appear),
            # which reads as "it didn't reopen." Logging the spawn here makes the
            # log unambiguous about whether WE relaunched it vs. the user did
            # (real-user question, 2026-06-27), and lets us catch a spawn that
            # fails instead of silently closing into nothing.
            log.info("relaunching into the new version: %s", new_path)
            replaced_at = time.monotonic()
            try:
                subprocess.Popen(  # noqa: S603 — our own verified binary
                    [str(new_path)], start_new_session=True, env=_relaunch_env()
                )
            except OSError as exc:
                log.exception("relaunch failed")
                message_boxes.information(
                    self,
                    "Update installed",
                    "The update is installed, but I couldn't relaunch the app "
                    f"automatically ({exc}). Please reopen Platterpus from your "
                    "menu or ~/Applications.",
                )
                return  # leave this window open so the user isn't left with nothing
            # The new process now owns everything; this one is being replaced, so a
            # graceful Qt teardown buys nothing and is the only thing that can
            # abort. `self.close()` runs closeEvent (which stops the workers it
            # can and abandons the ones blocked in a container exec), and then we
            # leave immediately rather than letting `app.exec()` return and
            # interpreter shutdown destroy a live QThread — the v0.5.8 SIGABRT.
            # See `platterpus.hard_exit` for the full mechanism.
            #
            # closeEvent still runs first, deliberately: it is what stops the
            # in-container reader and flushes the rip state. We skip *teardown*,
            # not *shutdown*.
            self.close()
            # And closeEvent only STARTS freeing the drive, on a helper thread that
            # leaving would kill: on the rig (2026-12-27) this copy left 2 ms after
            # it began, so its `cyanrip` read on beside the new copy's (TASKS R465).
            # Bounded, and the window is already gone. The kill goes out about 0.1 s
            # after the close, and the new copy opened the drive 1.2 s after it was
            # started. A close that takes longer than that can hit the new copy's
            # first look at the disc, which then says so and offers Rescan.
            exit_audit.finish(self.exit_audit_device(), replaced_at=replaced_at)
            hard_exit.exit_without_teardown(0, "relaunching into the updated version")


def _new_rebuild_note(bar: QStatusBar, text: str, rebuild: object) -> QWidget:
    """The status-bar note: the sentence, *Rebuild cyanrip*, and *Dismiss*.

    A widget rather than ``showMessage``, which any menu's status tip wipes
    (`main_window_cache_check._new_cache_check_note`). PlainText; the ``ⓘ``
    carries its meaning without colour.
    """
    note = QWidget(bar)
    row = QHBoxLayout(note)
    row.setContentsMargins(0, 0, 0, 0)
    label = QLabel(text, note)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setAccessibleName("Rebuild cyanrip note")
    row.addWidget(label, 1)
    button = QPushButton("Rebuild c&yanrip", note)
    if callable(rebuild):
        button.clicked.connect(rebuild)
    row.addWidget(button)
    dismiss = QPushButton("Dismiss", note)
    dismiss.setAccessibleName("Dismiss the rebuild cyanrip note")
    dismiss.clicked.connect(lambda: note.setVisible(False))
    row.addWidget(dismiss)
    status_notes.add_to_status_area(bar, note)  # a row of its own (R386)
    return note
