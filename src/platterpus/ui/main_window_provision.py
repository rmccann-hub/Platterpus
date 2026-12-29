"""Host provisioning, AppImage integration, and uninstall for the main window.

Extracted from ``main_window`` (2026-06-13 modularization, KDD-19) as a
mixin so the "get the app and its ripping stack installed / updated /
removed" concern lives in one focused file while its methods stay reachable
as ``window._x`` (tests + Qt signal wiring rely on that). ``MainWindow``
inherits this; methods run with ``self`` being the window.

This is the GUI-facing complement to the dependency subsystem's two arms:
``deps/host_setup.py`` (bootstrap) and ``deps/host_teardown.py`` (uninstall),
plus ``appimage_integration.py`` (menu/desktop self-integration). The heavy
imports are loaded lazily inside the methods, so this module stays light and
import-cheap.

Contract this mixin expects from the host window (set in
``MainWindow.__init__``): ``self._config``, ``self._save_config``,
``self._backend``; ``self`` is a ``QWidget`` (dialog parent); and the
cross-mixin methods ``self._maybe_offer_drive_setup`` (DriveMixin),
``self.refresh_drives`` / ``self.run_dependency_check_async`` (assembler /
DependencyMixin) — all resolved via inheritance at call time.

Future contributors: a new install channel (e.g. a different packaging
format) plugs in at ``_maybe_offer_appimage_integration`` /
``open_host_setup_dialog``; the actual idempotent step engines live in
``deps/`` behind an injectable ``CommandRunner`` (see ``docs/architecture.md``).
"""

from __future__ import annotations

import dataclasses
import logging
import threading
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QMessageBox

from platterpus import __version__, session_marker
from platterpus.ui import local_time, message_boxes
from platterpus.ui.dialogs.front_events import front_events_text
from platterpus.ui.dialogs.quiet_presentation import bring_to_front
from platterpus.ui.main_window_shared import MainWindowShared
from platterpus.ui.window_modality import run_window_modal
from platterpus.uiscript.chosen_test import run_words
from platterpus.uiscript.section_results import summary_of

if TYPE_CHECKING:  # import only for type hints — runtime import stays lazy
    from collections.abc import Callable
    from pathlib import Path

    from PySide6.QtCore import Signal

    from platterpus.config import Config
    from platterpus.deps.host_setup import HostSetup
    from platterpus.screen_inhibit import ScreenInhibitor
    from platterpus.sleep_inhibit import SleepInhibitor
    from platterpus.test_session import SessionLayout
    from platterpus.ui.dialogs.script_console import ScriptConsoleDialog
    from platterpus.ui.host_setup_dialog import HostSetupDialog as HostSetupDialogT
    from platterpus.user_settings import RestoredSetting

log = logging.getLogger(__name__)

# The app shortcut's titles, ONE set for both of its routes: the first-run offer
# and Setup & Updates' *Add app shortcut*. They were two ("Add to your
# applications menu?" / "Added to menu" against "Add app shortcut" / "Shortcut
# added") for the same action (screen audit of 2026-12-04, TASKS R264), and the
# button's own words are the name a user can find again.
SHORTCUT_TITLE: str = "Add app shortcut"
SHORTCUT_ASK_TITLE: str = "Add app shortcut?"
SHORTCUT_ADDED_TITLE: str = "App shortcut added"
SHORTCUT_FAILED_TITLE: str = "Couldn't add the app shortcut"
# The first-run question, one for both setups (the owner, 2026-12-08: "shouldn't
# it ask to just do both?"): Yes installs the ripping tools, then opens Set up
# drive. A question, and not the wizard's own title, so the two windows cannot be
# mistaken for each other (UX review F4).
FIRST_RUN_SETUP_TITLE: str = "Install the ripping tools and set up your drive?"


class ProvisioningMixin(MainWindowShared):
    """First-run offers, AppImage menu integration, host-setup, and uninstall."""

    #: The modeless test-script console, once opened. Held so the dialog (and the
    #: ``QTimer`` its runner lives on) is not garbage-collected the moment
    #: ``open_script_console`` returns, and so re-opening raises the existing one.
    #: The type is a forward reference: importing the dialog at module scope
    #: would pull the whole scripting package into every main-window import for
    #: a feature most sessions never open.
    _script_console: ScriptConsoleDialog | None = None

    #: The setup/install wizard **that is currently on screen**, or None.
    #:
    #: Doubles as the "is an install running?" flag, and that is the whole point:
    #: `HostSetupDialog` guards its own worker (`if self._thread is not None`),
    #: but that guard is PER DIALOG, so two dialogs are two workers running `git`,
    #: `meson`, `ninja`, `sudo install` and `distrobox-export` against the same
    #: `ripping` container at once. The guard has to live where the dialogs are
    #: created, not inside one of them.
    #:
    #: Declared on the mixin that owns the wizard even though
    #: `_begin_ripper_install` (UpdateMixin) is the other creator — one flag, one
    #: meaning. Two flags would be two answers to "is an install running?".
    _host_setup_dialog: HostSetupDialogT | None = None

    #: How many setup runs have FINISHED this launch (`_on_host_setup_finished`).
    #: The dependency resolver compares it before and after the wizard, so a
    #: wizard closed without running is reported as "not installed yet", not as
    #: a failed install.
    _host_setup_runs: int = 0
    #: The first-run question was answered Yes, so Set up drive opens by itself
    #: once setup reports ready (`_on_host_setup_finished`), with no second
    #: question. Cleared when it opens. See `_maybe_offer_host_setup`.
    _drive_setup_after_host_setup: bool = False
    #: The drive whose disc read failed because the ripper was not installed yet
    #: (`_on_disc_info_failed`); read again when setup reports ready. "" if none.
    _disc_waits_for_ripper: str = ""

    #: The first-run offers were scheduled and are waiting for the main window
    #: (`hold_until_free`). With the window's start-up timer, it is how the launch
    #: report knows the first-run question is still to come.
    _first_run_offers_waiting: bool = False
    #: The window's zero-delay start-up timer (built in `MainWindow.__init__`).
    _first_run_timer: QTimer

    # --- Acceptance-session state ------------------------------------------
    #
    # Declared here as class attributes with `None` defaults, rather than in
    # `MainWindow.__init__`, for the same reason `_script_console` above is: this
    # mixin owns the concern, and a window that never opens the feature should
    # not have to know it exists. They are read on the GUI thread only.

    #: The paths of the acceptance session **that is currently running**, or None.
    #: This doubles as the "is a session armed?" flag, and clearing it is how the
    #: window disarms one — a run that finishes after it has been cleared builds
    #: no bundle (see :meth:`_end_acceptance_session`).
    _acceptance_layout: SessionLayout | None = None
    #: When the session, its run over, began waiting for a rip still reading to
    #: stop before packing (``time.monotonic()``), or None while not waiting.
    _acceptance_rip_wait_since: float | None = None
    #: What became of that rip, kept while the session goes on to wait for its
    #: post-rip checks, so the re-poll does not answer the question again.
    _acceptance_rip_note: str | None = None
    #: When the session began waiting for the last rip's post-rip checks.
    _acceptance_post_rip_wait_since: float | None = None
    #: When a finished session began waiting for a cancelled rip's rescue (R409).
    _acceptance_rescue_wait_since: float | None = None
    #: The sleep-inhibitor holding this session's lock. It owns a **child
    #: process**, so every exit path has to release it; see
    #: :meth:`_release_acceptance_inhibitor`.
    _acceptance_inhibitor: SleepInhibitor | None = None
    #: The tri-state sleep-lock verdict, already rendered for a person. Kept
    #: after the layout is cleared so the end-of-session dialog can repeat it —
    #: the operator reads that dialog in the morning, hours after the notice that
    #: appeared when the run started.
    _acceptance_inhibit_note: str = ""
    #: The screen hold taken beside the sleep lock (`platterpus.screen_inhibit`),
    #: so screenshot steps find a window on screen. Released on every path that
    #: releases the sleep lock, by :meth:`_release_acceptance_inhibitor`.
    _acceptance_screen_inhibitor: ScreenInhibitor | None = None
    #: Its tri-state verdict, rendered for a person, kept like the sleep lock's.
    _acceptance_screen_note: str = ""
    #: The packaged acceptance script this session runs.
    _acceptance_script: Path | None = None
    #: The run size chosen for this session (Quick, Standard or Full).
    _acceptance_run_size: str = "full"
    #: The test this session runs, and its blocks (TASKS R188): "" for the menu's
    #: old full-run path, which the report reads as the Full test it always was.
    _acceptance_test_name: str = ""
    #: The chosen test's title as the Run tests screen shows it ("Disc census",
    #: "Full acceptance run"), for every message about the run (gap G33, TASKS
    #: R305): those messages said "acceptance" whatever test ran. Empty when a
    #: caller named no title; `chosen_test.run_words` then keeps the old wording.
    _acceptance_test_title: str = ""
    _acceptance_blocks: tuple[str, ...] = ()
    #: **The user's own settings, as they were when the session was armed.** The
    #: script writes settings as it tests them, and it used to end by resetting
    #: to the SHIPPED DEFAULTS — its own comment admitted it could do no better,
    #: because "a script that writes a setting never captured the value it
    #: overwrote". The app can: it snapshots here and puts the snapshot back on
    #: every way a session ends. Real-user question that found it, 2026-09-23:
    #: *"should an acceptance run be based on my settings or baked into the
    #: run"* — asked by someone whose Archival Exact goal, beta ripper channel,
    #: debug logging and EAC log would all have been switched off by the run.
    _acceptance_user_config: Config | None = None
    #: The closing dialog's warning when the restore put Overread back on, else
    #: "". Set by every first restore, so a previous session's cannot linger.
    _acceptance_overread_note: str = ""
    #: The session folder, kept past the end of the session so the "the bundle
    #: could not be written" dialog can still point at the complete workspace.
    _acceptance_root: Path | None = None
    #: The console we connected :attr:`ScriptConsoleDialog.run_finished` on, so a
    #: second session against the same console does not connect the slot twice.
    _acceptance_console: ScriptConsoleDialog | None = None
    #: When the session started, as a POSIX timestamp. It decides which rip
    #: folders belong to THIS session rather than to the library it wrote into —
    #: read off the disk at the end rather than remembered as rips finish,
    #: because a run that crashes or is cancelled still leaves finished rips and
    #: those are the ones somebody needs to send.
    _acceptance_started_at: float = 0.0
    #: The daemon that packs the bundle. Retained so a test can join it; nothing
    #: in production waits on it (it is fire-and-forget by design — see
    #: :meth:`_launch_acceptance_bundle`).
    _acceptance_bundle_thread: threading.Thread | None = None
    #: The run's own outcome, rendered for a person by
    #: :meth:`_acceptance_run_headline`. Kept on the window because the run ends
    #: and the *bundle* ends at two different moments, and the closing dialog —
    #: the one thing the operator reads in the morning — is raised at the second
    #: one. Empty means "no run has finished in this window yet", which the
    #: dialog reports as *not determined* rather than as a pass.
    _acceptance_run_verdict: str = ""

    # --- Signals the concrete MainWindow declares --------------------------
    #
    # Bare annotations: they create no attribute at runtime, they exist so mypy
    # can resolve `self.<signal>.emit(...)` from inside this mixin. The real
    # `Signal(object)` objects are class attributes of `MainWindow`, because a
    # PySide6 signal must be declared in a QObject subclass body and at runtime
    # this mixin's base is a plain `object`.
    acceptance_inhibitor_done: Signal  # sleep_inhibit.InhibitOutcome
    acceptance_bundle_done: Signal  # evidence_bundle.BundleResult

    def _maybe_offer_first_run_setup(self) -> None:
        """First-run offers, in dependency order.

        The host stack (cyanrip in its container) must exist before anything
        else works, so offer that first; only once cyanrip is present does the
        drive-calibration offer make sense. Deferred to the event loop, so in
        tests (no exec loop) neither fires — both are unit-tested directly.

        **Nothing here fires on an unattended launch (0.6.17).** A script drives
        the real GUI with nobody watching, so a spontaneous modal sits there
        until a person happens to look — and any answer it gets is an answer
        nobody gave. On the rig (2026-08-18) the AppImage's first-run shortcut
        offer (then titled *"Add to your applications menu?"*) opened four seconds into a scripted run,
        failed the step that was mid-flight, and was then swept up by the
        script's next click — which relocated the running AppImage out of
        `~/Downloads` while the batch was using it.

        `app.py` already refused to arm the automatic cyanrip check for exactly
        this reason, and the reasoning it wrote down is about *any* launch-time
        modal, not that one dialog — so it belongs at the gate they all share.
        Enforcing a rule only at the place it was learned is how the last one
        was missed (`docs/testing.md` §5.o).

        The check is HERE, not at the `singleShot` that schedules this, because
        the flag is set after the window is built: read a precondition where the
        thing happens, never where it was queued (`CLAUDE.md`).
        """
        if self._unattended:
            log.info(
                "not making the first-run offers — this launch is running a "
                "script, so there is nobody to answer them"
            )
            return
        # **They wait for the main window (TASKS R96).** Nothing is stopped on
        # these answers, so they are dialogs that *can hold*: if another window
        # of ours is in use when the launch gets here (the launch dependency
        # report, or the User Guide), they open once the main window is free.
        # The unattended flag is asked again before each try, where they open.
        from platterpus.ui.hold_for_user import hold_until_free

        self._first_run_offers_waiting = True
        hold_until_free(
            self,
            self._make_first_run_offers,
            still_wanted=lambda: not self._unattended,
            what="first-run offers",
        )

    def _make_first_run_offers(self) -> None:
        """The offers themselves, in order, once the main window is free.

        Sequential, each its own modal: one closes before the next opens, so
        the main window is free between them and they need no hold of their own.
        """
        # Anything the config load had to throw away comes first: it tells the
        # user their settings are not what the file says, which changes how they
        # read every offer below it (a reset read_offset in particular).
        self._show_config_reset_notice()
        # AppImage menu integration is independent of the host/drive state —
        # offer it first (it's a no-op on source/pipx installs and when already
        # integrated), so a double-clicked AppImage becomes a real menu app.
        self._maybe_offer_appimage_integration()
        if not self._host_stack_ready():
            self._maybe_offer_host_setup()
            return
        self._maybe_offer_drive_setup()

    def _show_config_reset_notice(self) -> None:
        """Tell the user, on screen, which settings the config load had to reset.

        ``config.load()`` resets any value that fails validation to its default so
        an invalid value can never reach the ripper. That part is right; doing it
        with **only a log line** was the "silent reset" the *validate every input*
        convention explicitly forbids, and the dangerous instance is concrete: a
        hand-edited ``read_offset`` outside its bounds becomes ``0`` while
        ``override_read_offset`` stays on, so the next disc is ripped at the wrong
        offset with nothing on screen to say so. (``main_window_drive.
        _set_read_offset_override`` already named this hazard; it was closed on the
        write path only — audit, 2026-07-31.)

        The message text comes from ``settings_validation.describe_resets`` — a
        pure function — so it is asserted in tests without a dialog. Runs from the
        deferred first-run hook, so it appears over a window that is already up,
        and never fires in tests (no event loop).
        """
        from platterpus import config as config_module
        from platterpus import settings_validation

        resets = config_module.take_load_resets()
        if not resets:
            return
        message_boxes.warning(
            self,
            "Some settings were reset",
            settings_validation.describe_resets(resets),
        )

    def _ask_to_add_app_shortcut(self) -> bool:
        """Ask the app shortcut's one question; True on Yes.

        Both routes ask it: the first-run offer, and the Settings menu item, which
        used to act at once. Acting moves the AppImage into ~/Applications, which a
        person should agree to, and asking lets the button be a normal-size button
        like its neighbours, the commit being this question's Yes (CLAUDE.md, 44 px
        for anything that commits; screen audit of 2026-12-04, TASKS R264).
        """
        choice = message_boxes.question(
            self,
            SHORTCUT_ASK_TITLE,
            "Add Platterpus to your applications menu, and move this file "
            "to ~/Applications so it lives with your other apps?\n\n"
            "(Leaving it in Downloads is fragile — clearing that folder "
            "would remove the app.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return choice == QMessageBox.StandardButton.Yes

    def _on_add_app_shortcut(self) -> None:
        """Settings → Add app shortcut…: ask, then (re)create the menu entry.

        Always available, so a user who dismissed the first-run offer (or whose
        menu cache went stale) can redo it. Only meaningful for the AppImage —
        source/pipx installs get their launcher from dev-setup.sh. It asks the
        first-run offer's question first (``_ask_to_add_app_shortcut``); a No
        here is not remembered, because the person asked for it.
        """
        from platterpus import appimage_integration as ai

        appimage = ai.appimage_path()
        if appimage is None:
            message_boxes.information(
                self,
                SHORTCUT_TITLE,
                "This adds a menu/desktop shortcut for the AppImage. You're not "
                "running the AppImage build, so there's nothing to add — a source "
                "or pipx install already provides a launcher.",
            )
            return
        if not self._ask_to_add_app_shortcut():
            return
        try:
            # Same flow as the first-run offer: settle the file into
            # ~/Applications first so the shortcuts never point into
            # Downloads, then integrate from there.
            new_path = ai.relocate_to_applications(appimage)
            ai.integrate(new_path)
            self._config.appimage_integration_prompted = True
            self._save_config_or_report("the menu-entry offer was answered")
            moved = (
                f"The app file was moved to {new_path}. "
                if new_path != appimage
                else ""
            )
            message_boxes.information(
                self,
                SHORTCUT_ADDED_TITLE,
                f"Added Platterpus to your applications menu and your Desktop. "
                f"{moved}"
                "If the Desktop icon shows as untrusted, right-click it and "
                "choose “Allow Launching” (GNOME).",
            )
        except Exception:  # noqa: BLE001 — convenience action
            log.exception("manual AppImage integration failed")
            message_boxes.warning(
                self,
                SHORTCUT_FAILED_TITLE,
                "Adding the shortcut didn't work, but the app still runs from "
                "the AppImage file.",
            )

    def _maybe_offer_appimage_integration(self) -> None:
        """Offer to add a menu entry + move the file to ~/Applications.

        Re-offers for any AppImage that isn't integrated yet — so a freshly
        downloaded UPDATE (a new file, or shortcuts the user deleted) gets
        the offer again (real-user report, 2026-06-10). Declining is
        remembered per-file, so saying No silences the nag for this file
        only, not for every future version.
        """
        from platterpus import appimage_integration as ai

        appimage = ai.appimage_path()
        if appimage is None:  # not running from an AppImage — nothing to do
            return
        # "Integrated" alone isn't enough: an update saved over the path an
        # old menu entry pointed at matches the entry but still lives in
        # Downloads — offer anyway so it gets settled into ~/Applications
        # (real-user report, 2026-06-10).
        if ai.is_integrated(appimage) and ai.is_settled(appimage):
            return
        # **The pair, and BOTH halves must match to stay silent.** Keying on the
        # path alone silenced this offer forever for anyone who updates in place:
        # `update_install` writes the canonical name into `~/Applications` and
        # replaces it, so the path is byte-identical across every update, and one
        # "No" was permanent (real-user report, 2026-09-18 — the same reporter,
        # and the same symptom, as the boolean this key replaced in June).
        # Including the version means a decline lasts exactly one release.
        from platterpus import __version__

        if (
            self._config.integration_declined_path == str(appimage)
            and self._config.integration_declined_version == __version__
        ):
            return  # said No to this file at this version — don't nag until the next
        if not self._ask_to_add_app_shortcut():
            self._config.integration_declined_path = str(appimage)
            self._config.integration_declined_version = __version__
            self._config.appimage_integration_prompted = True  # legacy flag
            self._save_config_or_report("the menu-entry offer was declined")
            return
        try:
            # Give the file a proper home FIRST, then point the menu entry at
            # it. The running session keeps working from the old mount; only
            # future launches (the menu entry) use the new location.
            new_path = ai.relocate_to_applications(appimage)
            ai.integrate(new_path)
            self._config.integration_declined_path = ""
            self._config.integration_declined_version = ""
            self._config.appimage_integration_prompted = True  # legacy flag
            self._save_config_or_report("the menu entry was added")
            if new_path != appimage:
                detail = (
                    f"Platterpus now lives at {new_path} and is in your "
                    "applications menu. Launch it from the menu from now on."
                )
            else:
                detail = "Platterpus is now in your applications menu."
            message_boxes.information(self, SHORTCUT_ADDED_TITLE, detail)
        except Exception:  # noqa: BLE001 — integration is a convenience
            log.exception("AppImage integration failed")
            message_boxes.warning(
                self,
                SHORTCUT_FAILED_TITLE,
                "Adding the menu entry didn't work, but the app still runs "
                "normally from this file.",
            )

    def _host_stack_ready(self) -> bool:
        """True if cyanrip is reachable from the host (setup done, or native).

        Delegates to the dependency subsystem's ``cyanrip_on_host`` rather than
        re-checking inline: that keeps dependency-presence logic in one place
        (Critical Rule #6) AND it also counts a PATH-native cyanrip — the inline
        ``CYANRIP_BINARY_DEFAULT.exists()`` missed that, so a user who installed
        cyanrip natively (no exported wrapper) was still nagged to run host setup
        (#36)."""
        from platterpus.deps.host_setup import cyanrip_on_host

        return cyanrip_on_host()

    def _first_run_question_pending(self) -> bool:
        """True while the first-run setup question is still to be asked this launch.

        The launch report can arrive before it (a fresh install's probe finds no
        ripper at once); it then leaves the wizard to the question. The same
        conditions `_make_first_run_offers` and the question itself read.
        """
        timer = getattr(self, "_first_run_timer", None)
        scheduled = self._first_run_offers_waiting or (
            timer is not None and timer.isActive()
        )
        return (
            scheduled
            and not self._unattended
            and not self._config.host_setup_prompted
            and not self._host_stack_ready()
        )

    def _maybe_offer_host_setup(self) -> None:
        """One-time, dismissible offer to run the host-setup wizard.

        **The answer is the decision for this launch** (UX review of 0.7.127,
        F1). The launch dependency check is usually still running, or held,
        while this question is open, and it used to open the wizard as soon as
        the question closed, so **No** was followed by the wizard anyway, a
        summary listing an install failure for a setup that never ran, and a
        cyanrip update offer. Now:

        * **No** shows a strip at the top of the window saying the ripping tools
          are not installed yet, with a **Set up…** button. No dialog follows.
        * **Yes** opens the wizard, once. The held report does not open a second.

        Both answers are recorded with the dependency mixin, which reads them
        when the held report is delivered. A check the user starts later (Setup &
        Updates, Check dependencies) is not covered, and resolves as before.

        The title is a question, and a different one from the wizard's ("Set up
        Platterpus"), so the two windows cannot be mistaken for each other (F4).

        **One question for both setups (the owner, 2026-12-08:** *"shouldn't it
        ask to just do both?"*). A first run needs the ripping tools AND the
        drive's read offset, and they used to be two questions: this one, then
        "Set up your drive" on a later launch or a disc, each its own yes/no box.
        A Yes here now counts for both: the drive offer is marked as made, and Set
        up drive opens by itself once setup reports ready
        (`_open_drive_setup_after_host_setup`). A No still declines only the
        tools, so the drive offer comes once the tools are installed.
        """
        if self._config.host_setup_prompted:
            return
        self._config.host_setup_prompted = True
        self._save_config_or_report("the host-setup offer was made")
        choice = message_boxes.question(
            self,
            FIRST_RUN_SETUP_TITLE,
            "Platterpus needs a one-time setup, in two parts, and Yes does both:\n\n"
            "1. Install its ripping tool (cyanrip) in a small container — no "
            "terminal required.\n"
            "2. Then set up your drive: its read offset, which a bit-perfect rip "
            "needs, and a check of its audio cache once an audio CD is in.\n\n"
            "Do both now?\n\nYou can also do this later: Settings → Run setup again… "
            "and Settings → Set up drive…"
            "\n\nNew to Platterpus? Help → Getting started… walks through setup and "
            "a first rip.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        # Recorded BEFORE the wizard opens: the held report keeps retrying while
        # the wizard is open and is delivered the moment it closes, so it must
        # already know that the question was answered.
        self._record_first_run_setup_answer()
        if choice == QMessageBox.StandardButton.Yes:
            # The Yes covers the drive too: never asked again, and opened by
            # itself once setup is ready (see the docstring).
            self._config.drive_setup_prompted = True
            self._save_config_or_report("the drive-setup offer was made")
            self._drive_setup_after_host_setup = True
            self.open_host_setup_dialog()
        else:
            log.info("first-run setup declined; showing the setup notice instead")
            # Saved, so a later launch's check does not open the wizard either;
            # cleared once setup runs ready or a complete check finds the tools.
            self._config.host_setup_declined = True
            self._save_config_or_report("the first-run setup was declined")
            self._show_setup_needed_notice()

    def _build_host_setup(self) -> HostSetup:
        """The HostSetup the wizard runs.

        Installs cyanrip — the sole ripping backend (KDD-18) — from its COPR
        (Fedora doesn't package it), plus flac and metaflac, into the `ripping`
        container and exports them to ~/.local/bin. One setup, no terminal.
        """
        from platterpus.deps.host_setup import HostSetup
        from platterpus.deps.step_engine import SubprocessRunner

        return HostSetup(runner=SubprocessRunner())

    def run_setup_wizard(self, build: Callable[[], HostSetupDialogT]) -> None:
        """Run ``build()``'s wizard as **the** install, or refuse and raise the open one.

        THE chokepoint for every `HostSetupDialog` this window shows. Both creators
        — `open_host_setup_dialog` here and `_begin_ripper_install` in UpdateMixin —
        go through it, because they install the same thing into the same container
        and "is an install running?" must have one answer. A second copy of this
        check is a second thing to drift (`CLAUDE.md`: one predicate, N callers).

        **Why `exec()` is not already the guard.** It blocks *clicks*, so this
        cannot be reached by a second menu selection — and that is exactly why it
        went unnoticed. It does not block a **queued slot**, which Qt delivers on
        the GUI thread inside whatever nested loop is spinning. Three launch-time
        surfaces raise modals and only the cyanrip check asked whether something
        else had the floor; `_interruption_blocker`'s own docstring predicted this
        failure — *"answering both runs the install pipeline twice"* — for that one
        surface and was never applied to the others. `docs/testing.md` §5.o.

        The sequence, on a machine with no cyanrip, which is every fresh install:
        `app.py` arms the off-thread dependency probe; `singleShot(0)` opens
        *"Set up Platterpus?"*; the probe finishes inside that nested loop and
        `_resolve_missing_unified` opens the wizard for its container tools; the
        user then answers Yes to the question still underneath and opens a second.
        Two wizards, two workers, one container — the double dialog and the failed
        install are the same defect.

        Refusing RAISES rather than silently dropping, the same choice
        `open_script_console` makes below: the user asked for a setup window and
        there is one, so put it in front of them.
        """
        existing = self._host_setup_dialog
        if existing is not None:
            log.info(
                "a setup/install wizard is already open — raising it instead of "
                "starting a second install into the same container"
            )
            bring_to_front(existing)
            return
        dialog = build()
        self._host_setup_dialog = dialog
        try:
            run_window_modal(dialog)
        finally:
            # `finally`, not after `exec()`: the dialog runs a nested event loop, so
            # anything delivered into it can raise — and a flag left set would make
            # the wizard permanently unopenable, turning a double-install bug into a
            # dead menu item. Fail toward the state the user can recover from.
            self._host_setup_dialog = None
            # An automatic cyanrip offer waiting for the window was worked out
            # before this wizard ran, which may have installed the very build it
            # would offer; it is dropped, and the next check asks again (F2).
            self._held_ripper_offer = None

    def open_host_setup_dialog(self) -> None:
        """Open the host-setup wizard (Settings → Run setup again…)."""
        from platterpus.ui.host_setup_dialog import HostSetupDialog

        def build() -> HostSetupDialogT:
            dialog = HostSetupDialog(self, host_setup=self._build_host_setup())
            dialog.setup_finished.connect(self._on_host_setup_finished)
            return dialog

        self.run_setup_wizard(build)

    def _setup_standing_rows(self) -> list[tuple[str, str]]:
        """About's status lines: the dependency check, setup and the drive (R348).

        Setup & Updates showed these beside its buttons; it is retired, the
        buttons are menu items, and the lines are About's, so "is my install
        healthy?" has one place to look. Read from what the window already
        holds (the last dependency report, the files setup exports, the drive's
        saved facts): nothing here enters the container, so About opens at once.
        Each line starts with ✓, ⚠ or ⓘ, never colour alone.
        """
        from pathlib import Path

        from platterpus import install_health, tool_paths
        from platterpus.ui.dependency_check_status import dependency_summary_line

        report = getattr(self, "_last_dependency_report", None)
        drive = self._selected_drive_setup_facts()
        return [
            ("Dependencies", dependency_summary_line(report)),
            (
                "Setup",
                install_health.host_setup_line(
                    report,
                    install_health.check_tools(Path(tool_paths.exported_tools_dir())),
                ),
            ),
            ("Drive", install_health.drive_setup_line(drive, local_time.day)),
        ]

    def open_script_console(self, *, autorun: bool = False) -> ScriptConsoleDialog:
        """Open the test-script console (Run tests → Edit script…, ``--run-script``).

        **Modeless and kept alive by a reference on the window.** A script drives
        *this* window and opens other dialogs, so an ``exec()`` here would sit in
        front of the thing under test. ``show()`` alone would let the dialog be
        garbage-collected the moment this method returns, taking its runner's
        ``QTimer`` with it — so the window holds the reference, and re-opening
        raises the existing console rather than stacking a second one (two
        consoles driving one window is a race with no useful outcome).

        ``autorun`` starts the loaded script immediately. That is how
        ``--run-script`` and the config's ``test_script_autorun`` reach the batch:
        through this one method, not through a second copy of the start logic.

        Returns the console so the CLI path can observe it; the menu ignores it.
        """
        from platterpus.config import load as load_config
        from platterpus.ui.dialogs.script_console import ScriptConsoleDialog

        existing = self._script_console
        if existing is not None and existing.isVisible():
            bring_to_front(existing)
            if autorun and not existing.run_now():
                # A refusal here is the likeliest one in the whole feature: the
                # console was already open, so it may well already be running.
                # Logged rather than swallowed — this method's contract is to
                # return the console, so the caller's own check is the console's
                # `runner`, and a silent discard would leave nothing in the log
                # file a bug report carries.
                log.warning(
                    "autorun asked an already-open console to run and it declined "
                    "— a run is most likely still in progress"
                )
            return existing
        cfg = getattr(self, "_config", None) or load_config()
        console = ScriptConsoleDialog(
            self,
            script_path=cfg.test_script_path,
            autorun=cfg.test_script_autorun,
            save_setting=self._save_user_setting,
            start_session=self.run_console_script,  # its Run (TASKS R262)
        )
        self._script_console = console
        console.show()
        if autorun and not console.run_now():
            # A freshly-built console cannot be running, so this is close to
            # unreachable — which is precisely why it is logged rather than
            # ignored: if it ever fires, the reason will not be guessable.
            log.warning("autorun did not start a run on a newly-opened console")
        return console

    # ----------------------------------------------------------------------
    # The overnight acceptance session — Tools → Run tests…
    # ----------------------------------------------------------------------
    #
    # **What this replaces, and why it is in the app.** Running an acceptance
    # session used to mean downloading the former `platterpusovernight.sh`, typing
    # a command, and remembering to run the former `platterpusmorning.sh` in the
    # morning to collect the result (both retired). The maintainer's ruling: this
    # is work handed back: *"make the app make the rig folder and anything else,
    # this was supposed to be a no cli program, not give me commands to use"* and
    # *"i should just be able to run this with an specific script file i can use
    # with the settings window, and run it, not a ton of scripts and shit in bash,
    # make it all verify and do it itself"*.
    #
    # So the menu item does the whole night: resolve the packaged acceptance
    # batch, make the session folder, hold sleep off, run the batch through the
    # console the Run-test-script menu item already opens, and at the end pack
    # ONE file and name it on screen with a button that opens its folder.
    #
    # **Nothing here reimplements any of it.** The sleep lock is
    # `platterpus.sleep_inhibit`, the paths and the packing are
    # `platterpus.test_session`, the archive itself is
    # `platterpus.evidence_bundle`, and the run is the same `ScriptConsoleDialog`
    # + `ScriptRunner` a person drives by hand. This mixin is the wiring.
    #
    # **Two things are off the GUI thread, and both have to be.**
    # `SleepInhibitor.acquire()` runs a real `systemd-inhibit` probe with a 10 s
    # budget, and the bundle gzips an app log measured at 4.4 MB plus its
    # rotations. Each gets a plain daemon thread that closes over PLAIN VALUES and
    # reports back through a queued signal — the pattern
    # `main_window_rip._arm_evidence_bundle` established, for the reasons its
    # docstring gives (a daemon owns no Qt object, so it adds no `closeEvent`
    # teardown obligation, and it must never be joined from the GUI thread).
    #
    # **No modal is ever shown while the batch is running.** A spontaneous dialog
    # over an unattended run is a measured defect in this project (2026-08-18: an
    # AppImage-integration offer opened four seconds into a scripted run, failed
    # the step in flight, and was then swept up by the script's next click). So
    # the sleep-lock verdict — which must be visible, because a silent downgrade
    # is exactly what the shell script refused to do — goes to the log, to the rip
    # pane's live log view, and into the end-of-session dialog and the bundle's
    # own facts. Three surfaces, none of them a dialog racing the script.

    def run_acceptance_session(
        self,
        size: str,
        *,
        script_name: str = "",
        script_path: Path | None = None,
        script_text: str = "",
        test_name: str = "",
        blocks: tuple[str, ...] = (),
        test_title: str = "",
    ) -> bool:
        """Run the whole overnight acceptance session. Returns whether it started.

        The first half runs here, on the GUI thread, because it is a handful of
        `stat`/`mkdir` syscalls and because **it must be able to refuse before
        anything else happens**: a session that cannot find its script, or cannot
        create its own workspace, has to stop before the disc spins rather than
        discover it six hours later (`test_session.prepare_session` says the same
        thing at greater length).

        The second half is asynchronous by necessity — see the block comment
        above. The chain is:

            run_acceptance_session
              → (daemon) SleepInhibitor.acquire
              → acceptance_inhibitor_done  → _on_acceptance_inhibitor_ready
              → _start_acceptance_script   → the console runs the batch
              → ScriptConsoleDialog.run_finished → _on_acceptance_run_finished
              → (daemon) test_session.finish_session
              → acceptance_bundle_done     → _on_acceptance_bundle_done

        Returns True when the session was armed. **A False is always accompanied
        by a message on screen** — a menu item that does nothing and says nothing
        is the silent no-op this codebase keeps finding.

        ``size`` is the run size (`uiscript/run_sizes.py`), and it is required.
        It used to be optional, with ``None`` asking which size to run; the
        Run tests screen chooses the size with the test and always passes it, so
        the question could not be reached and was removed (the owner, 2026-12-04,
        TASKS R262).

        ``script_name`` picks which packaged script runs: empty for the full
        acceptance run, or `test_session.UNKNOWN_DISC_SCRIPT_NAME` for the run
        that needs a disc MusicBrainz does not know. Everything else about the
        session (the folder, the sleep lock, the settings restore, the one file)
        is the same for both, because it is the same job.

        The Run tests screen (TASKS R188) passes the test it chose: a file
        (``script_path``) or, for a test made of blocks, its text
        (``script_text``, written into the session folder so the run reads a
        file like every other), with the test's name and blocks for the report,
        and its title (``test_title``) for every message about the run.
        """
        from datetime import UTC, datetime

        from platterpus.paths import OUTPUT_DIR
        from platterpus.test_session import (
            builtin_acceptance_script,
            plan_session,
            prepare_session,
            session_stamp,
        )

        if self._acceptance_layout is not None:
            self._acceptance_message(
                QMessageBox.Icon.Information,
                run_words(
                    self._acceptance_test_title,
                    "{test} is already running",
                    "An acceptance run is already going",
                ),
                "A test session is already running in this window. Let it "
                "finish, or close the test-script console to stop it.\n\n"
                f"Its session folder is:\n{self._acceptance_root}",
                open_path=self._acceptance_root,
            )
            return False

        # 1. The script. `builtin_acceptance_script` never raises and always
        #    returns a sentence written for a person, whether it found the file or
        #    not — so the refusal below can name the path it looked for. An error
        #    that cannot say where it looked is not a diagnosis.
        # 0. The size, checked first: nothing has been created or held yet.
        from platterpus.uiscript import run_sizes

        chosen = run_sizes.parse_size(size)
        if chosen is None:
            raise ValueError(f"unknown run size {size!r}")

        if script_path is not None:
            script, explanation = (
                (script_path, "")
                if script_path.is_file()
                else (None, f"The chosen test's file is not there: {script_path}")
            )
        elif script_text:
            script, explanation = None, ""
        elif script_name:
            script, explanation = builtin_acceptance_script(script_name)
        else:
            script, explanation = builtin_acceptance_script()
        if script is None and not script_text:
            log.error("acceptance session refused: %s", explanation)
            self._acceptance_message(
                QMessageBox.Icon.Critical,
                run_words(
                    test_title, "{test} cannot run", "The acceptance test cannot run"
                ),
                f"⚠ Nothing was started.\n\n{explanation}",
            )
            return False

        # 2. The paths — every working file inside ONE session folder
        #    (maintainer, 2026-09-24), the one file to send in the ONE folder of
        #    files to send, named for the test (the owner, 2026-12-05, TASKS
        #    R270). `plan_session` is pure.
        layout = plan_session(
            output=OUTPUT_DIR,
            stamp=session_stamp(datetime.now(UTC)),
            test_name=test_name or (script.name if script is not None else ""),
        )
        try:
            prepare_session(layout)
            if script is None:  # a test made of blocks: its text, as a file
                script = layout.root / f"{test_name or 'test'}.txt"
                script.write_text(script_text, encoding="utf-8")
        except OSError as exc:
            log.error("acceptance session could not create %s: %r", layout.root, exc)
            self._acceptance_message(
                QMessageBox.Icon.Critical,
                run_words(
                    test_title, "{test} cannot run", "The acceptance test cannot run"
                ),
                "⚠ Nothing was started — the session folder could not be "
                f"created.\n\n{layout.root}\n\n{type(exc).__name__}: {exc}",
            )
            return False

        self._acceptance_layout = layout
        self._acceptance_root = layout.root
        self._acceptance_started_at = time.time()
        self._acceptance_script = script
        self._acceptance_run_size = chosen
        self._acceptance_test_name = test_name
        self._acceptance_test_title = test_title
        self._acceptance_blocks = blocks
        self._acceptance_user_config = dataclasses.replace(self._config)
        # THE RIPS STAY IN THE SESSION FOLDER TOO, and out of the user's library.
        # After the snapshot above, so the restore puts both settings back on
        # every exit. Not saved to disk here: the user's own values are what
        # config.toml should hold if the app stops before the restore runs.
        self._config = dataclasses.replace(
            self._config, output_dir=str(layout.rips), library_dir=""
        )
        self._rip_controls.set_config(self._config)
        self._acceptance_inhibit_note = ""
        self._acceptance_screen_note = ""
        # Cleared per session: a verdict left over from the PREVIOUS run would be
        # stamped on this one's closing dialog, which is the same "every field
        # true, the sentence false" shape this field exists to fix.
        self._acceptance_run_verdict = ""
        log.info(
            "acceptance session %s starting: script=%s folder=%s deliverable=%s",
            layout.stamp,
            script,
            layout.root,
            layout.bundle,
        )
        # 3. The sleep lock, off-thread. The script starts when it answers.
        self._start_acceptance_inhibitor()
        return True

    def _start_acceptance_inhibitor(self) -> None:
        """Take the idle/sleep/lid lock on a daemon thread, then start the batch.

        **Off the GUI thread because `acquire()` says so.** It runs a real
        `systemd-inhibit` over `true` to find out whether the lock can actually be
        taken — "installed" is not "working" — and that probe carries a 10 s
        budget for a sick D-Bus. Ten seconds of a frozen window is not something
        this project ships (`CLAUDE.md`, and `sleep_inhibit`'s own docstring says
        it in as many words).

        The daemon closes over the inhibitor and nothing Qt-shaped, and reports
        through a queued signal. If the window has gone in the meantime the emit
        raises ``RuntimeError`` and we release immediately — a lock nobody can
        hear about is a machine held awake until reboot.
        """
        from platterpus.sleep_inhibit import SleepInhibitor

        inhibitor = SleepInhibitor(why="Platterpus acceptance test session")
        self._acceptance_inhibitor = inhibitor

        def work() -> None:
            # `acquire()` never raises: every failure comes back as a tri-state
            # outcome carrying a sentence, which is the whole point of it.
            outcome = inhibitor.acquire()
            try:
                self.acceptance_inhibitor_done.emit(outcome)
            except RuntimeError:  # the window was destroyed while we probed
                log.warning(
                    "acceptance session: the window went away during the sleep "
                    "probe; releasing the lock rather than leaking it"
                )
                inhibitor.release()

        threading.Thread(
            target=work, daemon=True, name="platterpus-acceptance-inhibit"
        ).start()
        self._start_acceptance_screen_hold()

    def _start_acceptance_screen_hold(self) -> None:
        """Hold the screen awake beside the sleep lock, without blocking anything.

        The round 29 Full acceptance run's three screenshot failures found every window
        unexposed, and the sleep lock says nothing to the screen saver. The call is
        asynchronous on the GUI thread, and the run does not wait for it: the batch
        starts on the sleep lock's answer, and this verdict goes to the same log
        line, notice and bundle facts whenever it lands.
        """
        from platterpus.screen_inhibit import ScreenInhibitor

        # Parented to the window, not merely referenced: a release while the
        # desktop is still answering drops our reference, and an unparented
        # inhibitor would be collected with its watcher, so the reply that must be
        # given straight back would never arrive and the screen would stay held
        # until Platterpus exits.
        inhibitor = ScreenInhibitor(
            reason="Platterpus acceptance test session",
            parent=self,
        )
        self._acceptance_screen_inhibitor = inhibitor
        inhibitor.acquire(self._on_acceptance_screen_ready)

    def _on_acceptance_screen_ready(self, outcome: object) -> None:
        """The screen hold has answered. Record it; never a dialog, never an abort."""
        from platterpus.sleep_inhibit import STATE_HELD, InhibitOutcome

        if isinstance(outcome, InhibitOutcome):
            marker = "✓" if outcome.state == STATE_HELD else "⚠"
            note = f"{marker} Screen lock: {outcome.state} ({outcome.what}) — {outcome.detail}"
        else:
            note = (
                "⚠ Screen lock: not determined — the hold reported a "
                f"{type(outcome).__name__}, which this window cannot read. Set the "
                "screen to never turn off for the run."
            )
        self._acceptance_screen_note = note
        log.info("acceptance session: %s", note)
        if self._acceptance_layout is None:
            # The session ended while the desktop answered: give the screen back.
            self._release_acceptance_inhibitor()
            return
        self._show_acceptance_notice(note)

    def _on_acceptance_inhibitor_ready(self, outcome: object) -> None:
        """The sleep lock has answered — runs on the GUI thread. Start the batch.

        **The outcome never aborts the run.** `unavailable` and `not_installed`
        are downgrades, not failures: a run that happens and might get suspended
        beats a run that did not happen. What is not acceptable is a downgrade
        nobody was told about, so the tri-state verdict is rendered here and
        carried to three surfaces (see the block comment above this section).
        """
        from platterpus.sleep_inhibit import STATE_HELD, InhibitOutcome

        if self._acceptance_layout is None:
            # The session was abandoned while the probe ran (the window is
            # closing, or the console was shut). Do not start anything, and do
            # not leave the lock held.
            log.info(
                "acceptance session: the sleep lock landed after the session "
                "was ended; releasing it"
            )
            self._release_acceptance_inhibitor()
            return

        # Narrowed rather than trusted — Qt's queued connections hand us `object`.
        # An unrecognised payload is reported as NOT DETERMINED, never as held:
        # tri-state honesty, same as everywhere else in this project.
        if isinstance(outcome, InhibitOutcome):
            marker = "✓" if outcome.state == STATE_HELD else "⚠"
            note = f"{marker} Sleep lock: {outcome.state} ({outcome.what}) — {outcome.detail}"
        else:
            note = (
                "⚠ Sleep lock: not determined — the probe reported a "
                f"{type(outcome).__name__}, which this window cannot read. Treat "
                "this machine as ABLE to suspend part-way through the run."
            )
        self._acceptance_inhibit_note = note
        log.info("acceptance session: %s", note)
        self._show_acceptance_notice(note)
        self._start_acceptance_script()

    def _show_acceptance_notice(self, text: str) -> None:
        """Put one line where the operator is already looking. Never a dialog.

        The rip pane's live log view is on screen, is not a `QDialog`, and so
        cannot be found by the script's own `expect-dialog` checks or closed by
        its `cancel` verb — which a message box would be, and which is the
        2026-08-18 defect this avoids. Best-effort by design: this is a courtesy
        surface, and the durable copies are the log file, the end-of-session
        dialog and the bundle's facts.
        """
        try:
            self._rip_progress.append_log_line(text)
        except Exception:  # noqa: BLE001 — a notice must never break the session
            log.exception("could not show the acceptance-session notice on screen")

    def _start_acceptance_script(self) -> None:
        """Load the packaged batch into the console and run it.

        Goes through :meth:`open_script_console` and then
        :meth:`ScriptConsoleDialog.run_now` — the one public entry point that
        `--run-script` and the config's autorun both use, so there is exactly one
        description of how a batch starts. (``open_script_console(autorun=True)``
        cannot be used in a single call here: it would start whatever the editor
        already holds *before* our script is loaded, which is precisely the rig
        defect of 2026-08-13 — a clean-looking transcript of a nine-line sample
        the operator never asked for. `app.py`'s `--run-script` path takes the
        same two steps in the same order and for the same reason.)

        **The load is checked.** A script that will not load stops the session; it
        does not fall through to whatever is in the editor.
        """
        layout = self._acceptance_layout
        script = self._acceptance_script
        if layout is None or script is None:  # pragma: no cover — guarded upstream
            return
        console = self.open_script_console()
        if not console.load_file(script):
            log.error("acceptance session: %s would not load; nothing was run", script)
            console.report_autorun_refused(
                script,
                "this is the acceptance script that ships inside Platterpus, so a "
                "read failure here means the app's own files are unreadable",
            )
            self._end_acceptance_session("the acceptance script would not load")
            self._acceptance_message(
                QMessageBox.Icon.Critical,
                run_words(
                    self._acceptance_test_title,
                    "{test} did not start",
                    "The acceptance test did not start",
                ),
                "⚠ Nothing was run.\n\nThe acceptance script that ships inside "
                f"Platterpus could not be read:\n{script}\n\nThe sleep lock has "
                "been released.",
            )
            return
        # Connect once per console. The slot is also guarded on
        # `_acceptance_layout`, so a duplicate connection would be harmless — but
        # a connection per session against one long-lived dialog is untidy, and
        # untidy grows.
        if self._acceptance_console is not console:
            console.run_finished.connect(self._on_acceptance_run_finished)
            self._acceptance_console = console
        log.info("acceptance session: starting the batch (%s)", script)
        # The run's transcript, report and screenshots go into the session folder,
        # and the runner builds no bundle of its own: the session builds the one.
        console.contain_next_run_in(layout.run_dir, rips=layout.rips)
        console.size_next_run(self._acceptance_run_size)
        console.name_next_run(self._acceptance_test_name, self._acceptance_blocks)
        # **The start is CHECKED, not assumed.** `run_now()` declines when a run
        # is already in flight — the operator started the acceptance test from
        # the menu twice, or left a console running from earlier — and until it
        # returned a value this method logged *"starting the batch"* and then
        # armed a session around a batch that never began: the sleep lock held,
        # the layout armed, and the window waiting on a `run_finished` that
        # belongs to somebody else's script or to nothing at all. Asserting that
        # a thing was REQUESTED where the claim is that it HAPPENED (`CLAUDE.md`).
        if not console.run_now():
            self._refuse_acceptance_start(console, script)
            return
        # From here a crash or a closed window leaves a test with no file to send,
        # and the next start makes one (`unfinished_tests`, TASKS R510).
        session_marker.begin(
            layout.root,
            session_marker.Note(
                stamp=layout.stamp,
                kind=layout.kind,
                started=self._acceptance_started_at,
                version=__version__,
            ),
        )

    def _refuse_acceptance_start(
        self, console: ScriptConsoleDialog, script: Path
    ) -> None:
        """End a session whose batch would not start, saying why on screen.

        Split out of :meth:`_start_acceptance_script` so the refusal reads as one
        thing: **disarm, release, explain**. Getting any one of those wrong leaves
        either a machine held awake or an operator who believes a six-hour run is
        under way.

        **The reason is read from the console, not guessed.** The only refusal
        `run_now()` has today is "a run is already in progress", and naming *that*
        is what makes the message actionable — "it did not start" tells nobody
        what to do next. A refusal we cannot place is reported as exactly that,
        never as a cause we made up (tri-state, as everywhere else here).

        **Why a modal is right here even though a script may be running.** A
        spontaneous dialog over an unattended batch is a measured defect in this
        project — but this one is the answer to a menu item the operator chose
        seconds ago, and the alternative is the silent no-op the whole feature is
        written against: a menu item that does nothing and says nothing. The live
        log line goes out too, because that is where an operator watching a
        running batch is already looking.
        """
        runner = console.runner
        if runner is not None and runner.running:
            reason = "a test script is ALREADY RUNNING in the test-script console."
            what_to_do = (
                "Stop that run (the Stop button in that console), then start the "
                "acceptance test again."
            )
        else:
            # Not determined: the console declined for a reason this window
            # cannot place. Say so rather than inventing one.
            reason = "the test-script console declined to start it, for a reason this window could not read."
            what_to_do = (
                "Read what the test-script console says (Tools → Run tests… → "
                "Edit script… opens it), then start the test again."
            )
        log.error("acceptance session: the batch did not start — %s", reason)
        did_not_start = run_words(
            self._acceptance_test_title,
            "{test} did not start",
            "The acceptance test did not start",
        )
        self._show_acceptance_notice(f"⚠ {did_not_start} — {reason}")
        self._end_acceptance_session("the batch would not start")
        self._acceptance_message(
            QMessageBox.Icon.Critical,
            run_words(
                self._acceptance_test_title,
                "{test} did not start",
                "The acceptance test did not start",
            ),
            f"⚠ Nothing was run — {reason}\n\n{what_to_do}\n\n"
            f"The script that would have run:\n{script}\n\n"
            "The sleep lock has been released.",
        )

    def _on_acceptance_run_finished(self, report: object) -> None:
        """The batch is over — runs on the GUI thread. Release, then pack.

        **Release first, and in a `finally`.** The lock owns a child process, and
        the one ordering that can leak it is "release after the bundle": a bundle
        that wedges, or a bug in the reads below, would hold the machine awake
        until reboot. The archive is a gzip of text files measured in seconds, so
        nothing about it needs the lock — unlike the shell collector it replaces,
        which tarred hundreds of megabytes of rip folders under the lock
        deliberately.

        Everything Qt-shaped is read HERE, on the GUI thread, and handed to the
        daemon as plain values. A worker that reaches back into a widget is a bug
        this codebase has already paid for.
        """
        layout = self._acceptance_layout
        if layout is None:
            return  # not our run, or the session was already ended
        from platterpus import test_session

        rip_note = self._acceptance_rip_note or self._acceptance_rip_at_end()
        # A rip still reading, or its post-rip checks still running (run B,
        # 2026-10-21: packed a second after the rip, a minute before its CTDB
        # and FLAC results): come back once they are done, so the settings are
        # not restored under them and the bundle carries their results.
        self._acceptance_rip_note = rip_note
        post_rip_note = (
            self._acceptance_post_rip_at_end() if rip_note is not None else None
        )
        # And a cancelled rip's rescue, which looks 5 s after the cancel (R409).
        rescue_note = (
            self._acceptance_rescue_at_end() if post_rip_note is not None else None
        )
        if rip_note is None or post_rip_note is None or rescue_note is None:
            # The window is the timer's context, so a window that closes while
            # it waits takes the pending call with it.
            QTimer.singleShot(
                test_session.RIP_POLL_MS,
                self,
                lambda: self._on_acceptance_run_finished(report),
            )
            return
        self._acceptance_rip_note = None
        # Clear FIRST: one bundle per session, whatever else happens below.
        self._acceptance_layout = None

        facts: dict[str, str] = {}
        transcript = ""
        artifact_dir: Path | None = None
        settings_record = ""
        album_roots: list[Path] = []
        readers: tuple[str, ...] = ()
        facts["rip at the end of the run"] = rip_note
        facts["post-rip checks at packing"] = post_rip_note
        facts["post-cancel rescue at packing"] = rescue_note
        try:
            facts["sleep lock"] = self._acceptance_inhibit_note or "not determined"
            facts["screen lock"] = self._acceptance_screen_note or "not determined"
            # Which size ran. Only `full` is evidence, so the archive says which.
            facts["run size"] = self._acceptance_run_size
            facts["test"] = self._acceptance_test_name or "(not named)"
            script = self._acceptance_script
            facts["acceptance script"] = str(script) if script else "(not recorded)"
            console = self._acceptance_console
            if console is not None:
                # A stopped `cyanrip` step's drive: the bundle waits for it (R258).
                runner = getattr(console, "runner", None)
                readers = runner.readers_to_release() if runner is not None else ()
                try:
                    transcript = console.transcript_text()
                except RuntimeError:
                    # The dialog's C++ half is already gone (a close raced us).
                    # Named rather than dropped — an empty transcript in the
                    # archive would otherwise read as a run that printed nothing.
                    log.warning("the acceptance transcript could not be read back")
                    facts["transcript"] = "NOT CAPTURED — the console was destroyed"
            facts.update(self._acceptance_run_facts(report))
            # The same report, rendered for the morning dialog. Read HERE, while
            # the report is in hand: the bundle finishes seconds-to-minutes later
            # and the payload is not carried through the daemon.
            self._acceptance_run_verdict = self._acceptance_run_headline(report)
            facts["run outcome"] = self._acceptance_run_verdict
            artifact_dir = self._acceptance_artifact_dir(report)
            from platterpus.user_settings import settings_record_text

            # Before the restore below: afterwards `_config` is the user again.
            settings_record = settings_record_text(
                self._acceptance_user_config, self._config
            )
            album_roots = self._acceptance_album_roots(layout, report)
        finally:
            self._release_acceptance_inhibitor()
            # After the facts are read (they describe the run's own settings) and
            # in the `finally`, so an exception while reading them cannot leave
            # the user on the run's test values.
            restored = self._restore_settings_after_acceptance()
        # Each field with both values (TASKS R106): the manifest's reader learns
        # the user's own settings, not only which names the run touched.
        facts["your settings"] = (
            "restored after the run; it had changed "
            + "; ".join(r.describe() for r in restored)
            if restored
            else "unchanged by the run"
        )
        facts["overread after the run"] = (
            "ON, put back to your setting: " + self._acceptance_overread_note
            if self._acceptance_overread_note
            else ("on" if self._config.force_overread else "off")
        )

        # **A RUN WITH NOTHING IN IT GETS NO ARCHIVE AND NO FOLDER PROMPT.**
        # A precondition abort — the wrong ripper installed, the disc not
        # identified — stops in seconds having touched no drive, and still packed
        # a multi-hundred-megabyte archive (the app log dominates it) and put up
        # a modal offering to open the folder. Three attempts, three archives,
        # three dialogs; the maintainer's report on 2026-09-08 was *"it keeps
        # asking me to open a folder and makes a new compressed file"*.
        #
        # **The asymmetry decides the direction.** Suppressing an archive that
        # HAD evidence costs an overnight disc pass; skipping one nothing needed
        # costs a dialog. So the predicate answers True only when it is certain
        # there is nothing (`RunReport.produced_no_artifacts`), and a payload we
        # cannot read at all falls through to building the archive.
        #
        # The transcript is NOT lost: `ScriptRunner` has already written it, the
        # report JSON and any screenshots to its own run folder, which the
        # message below names. What is skipped is the redundant archive around
        # them — and the prompt that implies there is something to send.
        nothing_to_send = False
        predicate = getattr(report, "produced_no_artifacts", None)
        if callable(predicate):
            try:
                nothing_to_send = bool(predicate())
            except Exception:  # noqa: BLE001 — never end a session on our own bug
                log.exception("could not decide whether the run produced artifacts")
                nothing_to_send = False
        if nothing_to_send:
            self._announce_run_with_nothing_to_send(report, artifact_dir)
            return

        self._launch_acceptance_bundle(
            layout,
            transcript=transcript,
            facts=facts,
            artifact_dir=artifact_dir,
            settings_record=settings_record,
            album_roots=album_roots,
            readers=readers,
            report=report,
        )

    def _acceptance_rip_at_end(self) -> str | None:
        """What became of a rip still reading when the run ended, or None to wait.

        **The session does not end around a running rip.** On 2026-10-04 the run
        was stopped from the console while section N's rip was still reading,
        and in the same second the session restored the user's settings and
        packed its bundle, with that rip's log still being written and no footer
        (the fork found it, `cyanrip@64b3a623`). The runner now cancels a rip it
        started when it stops early (`ScriptRunner._cancel_own_rip`); this waits
        for that cancel, or for a rip the script left running, to finish, up to
        the app's own wait for a cancelled rip's log plus a margin. Past that it
        packs anyway and the bundle says so: a run must not be held forever by a
        rip that will not stop. The answer goes into the bundle's facts.
        """
        from platterpus import test_session

        if getattr(self, "_rip_worker", None) is None:
            since, self._acceptance_rip_wait_since = (
                self._acceptance_rip_wait_since,
                None,
            )
            if since is None:
                return "no rip was reading when the run ended"
            return (
                "a rip was still reading when the run ended; the session waited "
                f"{time.monotonic() - since:.0f}s for it to stop before packing"
            )
        now = time.monotonic()
        if self._acceptance_rip_wait_since is None:
            self._acceptance_rip_wait_since = now
            log.info(
                "the acceptance run ended with a rip still reading; waiting up to "
                "%.0fs for it to stop before restoring settings and packing",
                test_session.rip_wait_s(),
            )
            self._show_acceptance_notice(
                "The run has ended, and a rip it started is still stopping. The "
                "results are packed once it has stopped."
            )
            return None
        waited = now - self._acceptance_rip_wait_since
        if waited < test_session.rip_wait_s():
            return None
        self._acceptance_rip_wait_since = None
        log.warning(
            "a rip was STILL READING %.0fs after the acceptance run ended; packing "
            "the bundle anyway, and its log may be incomplete",
            waited,
        )
        return (
            f"a rip was STILL READING when this bundle was packed, {waited:.0f}s "
            "after the run ended; its log may be incomplete"
        )

    def _acceptance_post_rip_at_end(self) -> str | None:
        """Whether the last rip's post-rip checks are done, or None to wait.

        The same shape as :meth:`_acceptance_rip_at_end`, one step later: the
        rip has stopped, and its CTDB, FLAC, derived-file and checksum work may
        still be running (`_album_folder_settled`, the predicate the per-rip
        bundle already waits on). Bounded by `test_session.post_rip_wait_s`;
        past it the bundle is packed and this names what was still running,
        so a report without those results is not read as one that has them.
        """
        from platterpus import test_session

        since = self._acceptance_post_rip_wait_since
        if self._album_folder_settled():
            self._acceptance_post_rip_wait_since = None
            if since is None:
                return "every post-rip check had finished"
            return (
                f"the session waited {time.monotonic() - since:.0f}s for the "
                "post-rip checks to finish before packing"
            )
        now = time.monotonic()
        if since is None:
            self._acceptance_post_rip_wait_since = now
            log.info(
                "the acceptance run ended with post-rip checks running (%s); "
                "waiting up to %.0fs for them before packing",
                self._post_rip_still_running() or "not determined",
                test_session.post_rip_wait_s(),
            )
            return None
        waited = now - since
        if waited < test_session.post_rip_wait_s():
            return None
        self._acceptance_post_rip_wait_since = None
        pending = self._post_rip_still_running() or "not determined"
        log.warning(
            "post-rip checks still running %.0fs after the run ended (%s); "
            "packing the bundle without their results",
            waited,
            pending,
        )
        return (
            f"STILL RUNNING when this bundle was packed, {waited:.0f}s after the "
            f"run ended: {pending}. The bundled report has no result for them"
        )

    def _acceptance_rescue_at_end(self) -> str | None:
        """What a cancelled rip's rescue found, or None to wait for it (R409).

        The owner's *Close the console* test of 2026-12-22 was packed 3 s after
        the cancel, and the rescue first asks whether anything still holds the
        drive 5 s after it, so the bundle could not say. Bounded by
        `test_session.rescue_wait_s`; past it the bundle is packed and says the
        rescue had not answered.
        """
        from platterpus import test_session

        since = self._acceptance_rescue_wait_since
        if not self.post_cancel_rescue_running():
            self._acceptance_rescue_wait_since = None
            found = (self._rescue_outcome or ["not determined"])[-1]
            if since is None:
                if not self._rescue_outcome:
                    return "no cancelled rip's drive check was running at the end"
                return f"the last cancelled rip's drive check had ended: {found}"
            return (
                f"the session waited {time.monotonic() - since:.0f}s for the "
                f"cancelled rip's drive check, which ended: {found}"
            )
        now = time.monotonic()
        if since is None:
            self._acceptance_rescue_wait_since = now
            log.info(
                "the acceptance run ended with a cancelled rip's drive check still "
                "to answer; waiting up to %.0fs for it before packing",
                test_session.rescue_wait_s(),
            )
            return None
        if now - since < test_session.rescue_wait_s():
            return None
        self._acceptance_rescue_wait_since = None
        log.warning(
            "the cancelled rip's drive check had not answered %.0fs after the run "
            "ended; packing the bundle without its answer",
            now - since,
        )
        return (
            f"STILL RUNNING when this bundle was packed, {now - since:.0f}s after "
            "the run ended: whether anything held the drive is not determined"
        )

    def _announce_run_with_nothing_to_send(
        self, report: object, artifact_dir: Path | None
    ) -> None:
        """Say what stopped the run and what to do — no archive, no folder button.

        **The dialog states the fix rather than offering a folder.** A run that
        aborted on a precondition has one useful sentence in it, and it is
        already in the transcript: the failing step's own message, which names
        the command that repairs it. Offering to open a folder instead asks the
        operator to go and find that sentence.

        `open_path` is deliberately omitted even though the run folder exists.
        There is nothing in it to send, and a button that opens a folder is a
        button that says *"there is something here for you"*.

        **It sends nobody to look elsewhere** (the owner, 2026-12-05: *"i dont
        want to need to look around"*; TASKS R270). It used to end by naming the
        session folder the attempt's transcript was kept in; it now says that
        nothing was added to the folder of files to send, the one place every
        test bundle goes, so the person knows not to look for one. After R266
        this dialog is reached only by a true precondition abort.

        **But it says the session folder was kept, and how to send it by hand**
        (gap G22, TASKS R295): a run that did read the drive before it stopped (a
        census on 0.7.133, R266) has something worth sending, and the box gave
        no way to it. The folder is named as the by-hand route, still with no
        button, so it does not read as "there is a file here for you".
        """
        from platterpus.help_content import ISSUES_URL
        from platterpus.paths import SEND_DIR

        # Where the attempt's transcript stays goes to the app log, for whoever
        # reads that, rather than into the dialog as a second place to look.
        log.info("a run with nothing to send; its transcript stays in %s", artifact_dir)
        if self._acceptance_root is not None:
            session_marker.over(self._acceptance_root)
        reason = str(getattr(report, "ended_reason", "") or "")
        first = ""
        for step in getattr(report, "steps", []) or []:
            outcome = str(getattr(step, "outcome", ""))
            if outcome in ("fail", "error"):
                detail = str(getattr(step, "detail", "") or "").strip()
                line = getattr(step, "line_no", "?")
                source = str(getattr(step, "source", "") or "").strip()
                first = f"L{line}  {source}\n\n{detail}"
                break
        body = (
            "The run stopped before it touched the drive, so there is nothing to "
            "send and no archive was made.\n\n"
            + (f"{first}\n\n" if first else "")
            + (f"Why it stopped: {reason}\n\n" if reason else "")
            + "Fix the step above and start the test again. Nothing was added "
            f"to the folder of files to send ({SEND_DIR}); the next run's test "
            "bundle will be there."
            + (
                "\n\nThis run's session folder is kept:\n"
                f"{self._acceptance_root}\n"
                "If the run read the drive before it stopped and you want to send "
                "what it has, compress that folder (in the file manager, "
                "right-click it, then Compress) and attach the archive to an issue "
                f"at {ISSUES_URL}."
                if self._acceptance_root is not None
                else ""
            )
            + (
                f"\n\n{self._acceptance_overread_note}"
                if self._acceptance_overread_note
                else ""
            )
        )
        self._acceptance_message(
            QMessageBox.Icon.Warning,
            run_words(
                self._acceptance_test_title,
                "{test} stopped early — nothing to send",
                "The acceptance run stopped early — nothing to send",
            ),
            body,
        )

    def _acceptance_run_facts(self, report: object) -> dict[str, str]:
        """The run's own verdict, as facts for the bundle manifest. Never raises.

        Read through `getattr` rather than an `isinstance` narrow because this is
        a report we only describe: an unexpected payload becomes a stated
        "not determined" line rather than an exception on top of a finished run.
        """
        counts = getattr(report, "counts", None)
        if not callable(counts):
            return {
                "run verdict": f"not determined (payload was {type(report).__name__})"
            }
        try:
            tally = counts()
        except Exception as exc:  # noqa: BLE001 — a fact must not end the session
            log.exception("could not read the acceptance run's counts")
            return {"run verdict": f"not determined ({type(exc).__name__}: {exc})"}
        ended = str(getattr(report, "ended_reason", "") or "reached the last step")
        return {
            "run verdict": ", ".join(
                f"{name} {value}" for name, value in tally.items()
            ),
            "run ended": ended,
            "run by section": summary_of(report) or "no section with a severity",
        }

    def _acceptance_run_headline(self, report: object) -> str:
        """The RUN's outcome in one sentence, for the closing dialog. Never raises.

        **Why this exists.** The end-of-session dialog used to open with
        *"✓ Send this one file"* whenever the **bundle** succeeded — and a bundle
        succeeding says nothing whatever about the run inside it. An operator who
        aborted in section A, or whose batch recorded forty failures, was handed a
        tick. Every field in that message was true and the sentence it left behind
        was false, which is the failure shape this project keeps paying for.

        **Tri-state, and a verdict is never invented.** Three real answers:

        * *passed* — every step ran and passed, and the run reached the end;
        * *finished with N failure(s)* — it ran to the end and found things;
        * *did not complete* — it stopped early (aborted, stopped, the window
          went), so the steps after that point measured nothing.

        Anything we cannot read is **not determined**, which is a real answer and
        not a pass. So is a report with **zero steps**: "all 0 steps passed" is a
        sentence that can be satisfied by finding nothing, and this is the dialog
        somebody acts on (`CLAUDE.md` — give a check that can pass on emptiness a
        floor).

        Read through `getattr` rather than an `isinstance` narrow for the same
        reason :meth:`_acceptance_run_facts` is: an unexpected payload becomes a
        stated line, never an exception raised on top of a finished six-hour run.

        Every branch carries a `✓`/`⚠`/`ⓘ` marker, because status is never
        colour alone (`CLAUDE.md`, accessibility) — and this text is read in a
        screenshot as often as on screen.
        """
        counts = getattr(report, "counts", None)
        if not callable(counts):
            return (
                "ⓘ Run outcome: NOT DETERMINED — the console reported a "
                f"{type(report).__name__}, which this window cannot read. Open "
                "the transcript in the bundle to see what the run did."
            )
        try:
            tally = counts()
        except Exception as exc:  # noqa: BLE001 — a verdict must not end the session
            log.exception("could not read the acceptance run's counts")
            return (
                "ⓘ Run outcome: NOT DETERMINED — the run's own tally could not be "
                f"read ({type(exc).__name__}: {exc}). The transcript in the bundle "
                "is the record."
            )

        # Defensive reads: `tally` comes from a payload we only describe.
        def _n(name: str) -> int:
            value = tally.get(name, 0) if isinstance(tally, dict) else 0
            return value if isinstance(value, int) else 0

        passed = _n("pass")
        failures = _n("fail") + _n("error") + _n("blocked")
        skipped = _n("skipped")
        # Steps this equipment cannot run (`expect-offset-refusal` on a drive the
        # AccurateRip list carries). Counted, so they can never vanish from the
        # total and leave "all N passed" standing over a step nobody checked.
        unreachable = _n("unreachable")
        total = passed + failures + skipped + unreachable
        ended = str(getattr(report, "ended_reason", "") or "")

        if total == 0:
            # The floor. A report with no steps is not a clean run — it is a run
            # that recorded nothing, and the two must not read alike.
            return (
                "ⓘ Run outcome: NOT DETERMINED — the report records no steps at "
                "all, so nothing was measured. Read the transcript in the bundle."
            )
        # ASK THE REPORT, do not re-derive it. `RunReport.ok` already forgives the
        # steps a smaller run size DECLINED on purpose, and the transcript's
        # RESULT line reads it. This headline used its own rule, "any skip means
        # the run stopped", so the maintainer's quick run of 2026-09-26 got
        # "DID NOT COMPLETE — it stopped before the last step" in the same bundle
        # whose transcript said every step it ran passed. Two surfaces answering
        # one question with two keys.
        ok = getattr(report, "ok", None)
        size = str(getattr(report, "run_size", "") or "")
        if ended or (skipped and ok is not True):
            why = ended or "it stopped before the last step"
            return (
                f"⚠ The run DID NOT COMPLETE — {why}. {passed} of {total} step(s) "
                f"passed, {failures} failed, {skipped} never ran. The steps after "
                "the stop measured nothing."
            )
        if failures:
            return (
                f"⚠ The run finished with {failures} FAILURE(S) — {passed} of "
                f"{total} step(s) passed. Send the file anyway: the failures are "
                f"the point. {summary_of(report)}".rstrip()
            )
        if unreachable:
            # `ok`, so not a failure, and not a ✓ either: these steps were not
            # checked, and a tick would say they were (`RunReport.ok`).
            declined = (
                f" The other {skipped} belong to larger run sizes and were left "
                "out on purpose."
                if skipped
                else ""
            )
            return (
                f"ⓘ Every step this equipment can run PASSED — {passed} of "
                f"{total}. {unreachable} step(s) cannot run on this equipment "
                "(N/A in the transcript), so they are not passes and this run "
                f"does not cover them.{declined}"
            )
        if skipped:
            # `ok` is True, so every skip here is a section this size declines.
            return (
                f"✓ Every step this {size or 'smaller'} run ran PASSED — {passed} "
                f"of {total}. The other {skipped} belong to larger run sizes and "
                "were left out on purpose, so this run is not evidence for a "
                "version or a handshake close."
            )
        return f"✓ The run PASSED — all {total} step(s) passed."

    def _acceptance_artifact_dir(self, report: object) -> Path | None:
        """The run's screenshot directory, if it took any.

        This is the one directory it is safe to hand `finish_session` as an
        `extra` source: `test_session._stage` admits a *directory* under the
        widened allowlist that exists for screenshots this program took of its
        own window. An **album** folder must never be named there — its
        `cover.png` is record-label artwork (Critical rule #8) — which is why the
        rip folders are not collected here.
        """
        from pathlib import Path

        raw = getattr(report, "artifact_dir", "")
        if not isinstance(raw, str) or not raw:
            return None
        return Path(raw)

    def _acceptance_album_roots(
        self, layout: object, report: object = None
    ) -> list[Path]:
        """Where this run's albums are: the session's rips, plus any folder the
        run's own settings pointed rips at instead, plus where a rips folder that
        left mid-run is now (TASKS R436). Read BEFORE the restore.
        """
        from pathlib import Path

        from platterpus.uiscript.folder_moves import RIPS, moved_places

        # `getattr`: the finish handler must never raise on a layout it did not
        # expect (a test stand-in, or a future shape) — an archive with fewer
        # albums beats no archive.
        rips = getattr(layout, "rips", None)
        roots: list[Path] = [rips] if isinstance(rips, Path) else []
        for value in (self._config.output_dir, self._config.library_dir):
            if value and Path(value) not in roots:
                roots.append(Path(value))
        roots += [p for p in moved_places(report, RIPS) if p not in roots]
        return roots

    def _launch_acceptance_bundle(
        self,
        layout: SessionLayout,
        *,
        transcript: str,
        facts: dict[str, str],
        artifact_dir: Path | None,
        settings_record: str = "",
        album_roots: list[Path] | None = None,
        readers: tuple[str, ...] = (),
        report: object = None,
    ) -> None:
        """Pack the session into ONE file, on a daemon thread.

        Off-thread because it gzips the app log and its rotations — 4.4 MB in one
        measured session, plus however many rotations — and the GUI-thread rule
        has no exception for "usually fast". A plain daemon rather than a
        `QThread`: it owns no Qt object, it guards its own emit, and it adds no
        `closeEvent` teardown obligation (the pattern
        `main_window_rip._launch_evidence_bundle` set out, for those reasons).

        The closure holds plain values only. `finish_session` never raises by
        contract; the `try` around it is for everything else in here, so that a
        failure still arrives as a `BundleResult.error` the user is shown rather
        than as a traceback nobody sees. ``readers`` are the drives of `cyanrip`
        steps the run stopped mid-read: the daemon waits, bounded, for each to be
        let go before it packs, and the facts say what it found (TASKS R258).
        ``report`` is the run's own record: the bundle's records are gathered
        from it here, by the one function the script console's bundle calls
        (`run_bundle_records.gather`, TASKS R363).
        """

        from platterpus.evidence_bundle import BundleResult
        from platterpus.paths import CONFIG_PATH, LOG_PATH
        from platterpus.test_session import (
            finish_session,
            ripper_processes_fact,
            session_album_dirs,
            session_diagnostics_records,
            session_sources,
        )

        extra: list[Path] = [CONFIG_PATH]
        if artifact_dir is not None:
            extra.append(artifact_dir)
        # A run folder that left mid-run: its pictures and captures are there still
        # (TASKS R436). Ours alone, as `artifact_dir` is; never an album folder.
        from platterpus.uiscript.folder_moves import EVIDENCE, moved_places

        extra += moved_places(report, EVIDENCE)

        # THE DIAGNOSTICS BLOB, rendered HERE on the GUI thread and carried into
        # the archive as text — the same thing every per-rip evidence bundle has
        # carried since 0.6.19, and which the session bundle was silently missing.
        #
        # It is the version PAIR (ours and the ripper's), the environment block
        # and the dependency states. The app log holds most of that scattered
        # across six hours of lines; this is the one place it is assembled, and
        # assembling it is exactly what a person should not have to do from a
        # transcript at 7am.
        #
        # On the GUI thread deliberately, and measured before deciding: it is
        # pure — no subprocess, no network — and renders in 29 ms. `build_bundle`
        # takes it as `extra_text` precisely so a Qt-free module never has to
        # reach into the UI for it.
        try:
            from platterpus.ui.dialogs.diagnostics_dialog import build_diagnostics_text

            diagnostics = build_diagnostics_text()
        except Exception as exc:  # noqa: BLE001 — the bundle must survive this
            log.exception("could not render diagnostics for the test bundle")
            diagnostics = f"(diagnostics could not be rendered: {exc!r})"

        # WHERE THE RIPS LANDED: handed in, read before the user's settings were
        # restored. Reading the config here, after the restore, searched the
        # USER's folders — and with the rips now in the session folder, would
        # have found none of this run's albums.
        roots: list[Path] = list(album_roots or [])
        since = self._acceptance_started_at
        # Every component and its version, read here (plain reads, no probe) so
        # the daemon closes over a string: the same inventory Help → About shows.
        import json

        from platterpus import build_info
        from platterpus.deps import manager as dep_manager

        components = json.dumps(
            build_info.component_inventory(dep_manager.latest_report()), indent=2
        )
        # EVERY RECORD FROM THE ONE LIST BOTH BUNDLE PATHS BUILD FROM (TASKS
        # R363). This path kept its own list of embedded texts, the script
        # console's bundle another, and they drifted: the Full acceptance run of
        # 2026-12-14, started here, sent no WINDOWS-TO-FRONT.txt (R361). Now
        # both call `run_bundle_records.gather`, whose every record is a
        # required keyword, and `finish_session` writes the late records
        # (RIPLOGS.txt, UNGRADED.txt, SOURCES.txt's accounting) by the function
        # the console's bundle calls. Read HERE, on the GUI thread: the windows
        # record and the drive picker are the GUI thread's.
        from platterpus import run_bundle_records
        from platterpus.uiscript.offset_grading import selected_device

        run_records = run_bundle_records.gather(
            report=report,
            diagnostics=diagnostics,
            components=components,
            # Every user setting before and at the end of the run: the bundle's
            # config.toml is read after the restore.
            settings=settings_record,
            # The windows of ours that came forward while they must not (R346).
            windows_to_front=front_events_text(),
            log_path=LOG_PATH,
            config_path=CONFIG_PATH,
            run_dir=artifact_dir if artifact_dir is not None else layout.run_dir,
            device=selected_device(self) or "",
            why_absent={
                "SETTINGS.json": "the run's settings could not be read before "
                "your own were restored (the app log says why)"
            },
        )

        def work() -> None:
            from platterpus import log_copies, reader_release

            result = BundleResult()
            try:
                waits = reader_release.await_readers_before_packing(readers)
                packed_after = {
                    reader_release.PACK_FACT_KEY: reader_release.pack_fact(waits)
                }
                try:
                    layout.transcript.parent.mkdir(parents=True, exist_ok=True)
                    layout.transcript.write_text(transcript, encoding="utf-8")
                except OSError as exc:
                    # Named, not dropped: `session_sources` still lists the
                    # transcript, so the archive's SOURCES.txt will report it
                    # ABSENT — an absence somebody can read.
                    log.warning(
                        "could not write the acceptance transcript to %s: %r",
                        layout.transcript,
                        exc,
                    )
                albums = session_album_dirs(roots, since=since)
                records, records_dropped = session_diagnostics_records(
                    roots, since=since
                )
                result = finish_session(
                    layout,
                    sources=session_sources(layout, log_path=LOG_PATH, extra=extra),
                    outcome="acceptance test session",
                    facts={**facts, **packed_after, **ripper_processes_fact()},
                    album_dirs=albums,
                    record_files=records,
                    records_dropped=records_dropped,
                    records=run_records,
                )
            except Exception as exc:  # noqa: BLE001 — must never crash the session
                log.exception("could not pack the acceptance session")
                result = BundleResult(error=f"{type(exc).__name__}: {exc}")
            session_marker.ended(layout.root, result.path if result.ok else None)
            log_copies.refresh()
            try:
                self.acceptance_bundle_done.emit(result)
            except RuntimeError:  # window destroyed while we worked
                pass

        thread = threading.Thread(
            target=work, daemon=True, name="platterpus-acceptance-bundle"
        )
        self._acceptance_bundle_thread = thread
        thread.start()

    def _on_acceptance_bundle_done(self, result: object) -> None:
        """Name the one file — runs on the GUI thread.

        **Tri-state, and an error is a real answer.** A `BundleResult` carrying
        `.error` is never reported as a bundle that was written: the session
        folder is still complete on disk, so the dialog says so and offers to open
        *that* instead. Reporting a failed archive as a success is how somebody
        uploads a file that is not there.
        """
        from platterpus.send_folder import OPEN_SEND_FOLDER_LABEL, send_folder_lines
        from platterpus.test_session import RIP_BUNDLES_DIR

        path = getattr(result, "path", None)
        error = str(getattr(result, "error", "") or "")
        note = self._acceptance_inhibit_note or "Sleep lock: not determined."
        note += "\n" + (self._acceptance_screen_note or "Screen lock: not determined.")
        if self._acceptance_overread_note:
            note += "\n\n" + self._acceptance_overread_note
        if error or path is None:
            reason = error or "the bundler returned no path and no error"
            log.error("acceptance session: the test bundle failed: %s", reason)
            self._acceptance_message(
                QMessageBox.Icon.Warning,
                run_words(
                    self._acceptance_test_title,
                    "{test} finished — the bundle did not",
                    "The acceptance run finished — the bundle did not",
                ),
                # The run's own outcome belongs here too: "the bundle failed" is
                # not an answer to "did the run pass", and the operator needs
                # both before deciding what to do with the session folder.
                f"{self._acceptance_run_verdict or 'ⓘ Run outcome: NOT DETERMINED.'}"
                "\n\n⚠ The run is over, but the single file could not be "
                f"written.\n\n{reason}\n\nEverything it would have contained is "
                f"still in the session folder:\n{self._acceptance_root}\n\n{note}",
                open_path=self._acceptance_root,
            )
            return
        from platterpus.bundle_integrity import bundle_summary  # R405

        # THE RUN'S OUTCOME LEADS, THE FILE FOLLOWS. This message used to open
        # with "✓ Send this one file" on the strength of the *bundle* having been
        # written — a tick over a run that had aborted in section A or recorded
        # forty failures. The bundle succeeding and the run passing are two
        # different facts and only one of them is what the operator is asking.
        #
        # An unset verdict is NOT DETERMINED, never a pass: this branch can be
        # reached by a bundle that finished for a run whose report never arrived.
        verdict = self._acceptance_run_verdict or (
            "ⓘ Run outcome: NOT DETERMINED — no finished run was recorded for "
            "this session. The transcript in the file below is the record."
        )
        # The FILE LINE STAYS whatever the verdict is: a failed run's evidence is
        # exactly what has to be sent, and a dialog that withheld the path on a
        # failure would lose the run it was written to capture.
        log.info(
            "acceptance session: SEND THIS ONE FILE: %s (%s)",
            path,
            self._acceptance_run_verdict or "run outcome not determined",
        )
        # THE ONE FOLDER OF FILES TO SEND, said the same way every route says it
        # (`send_folder_lines`): the dialog opens that folder, never the session's.
        self._acceptance_message(
            QMessageBox.Icon.Information,
            run_words(
                self._acceptance_test_title,
                "{test} finished",
                "Acceptance run finished",
            ),
            f"{verdict}\n\n"
            f"{send_folder_lines(path)}\n\n"
            f"{bundle_summary(result)}.\n\n"
            "The run's working files (its rips, and each rip's own report "
            f"bundle in {RIP_BUNDLES_DIR}) stay in its session folder:\n"
            f"{self._acceptance_root}\n"
            "The file above carries the same; there is no need to send those."
            f"\n\n{note}",
            open_path=path.parent,
            open_label=OPEN_SEND_FOLDER_LABEL,
        )

    def _release_acceptance_inhibitor(self) -> None:
        """Drop the sleep lock. Idempotent, bounded, and never raises.

        `SleepInhibitor.release()` is safe to call twice or never, and it raises
        a watermark that kills a lock child which is still being spawned — so
        calling this while an `acquire()` is in flight is correct, not a race.
        """
        screen = self._acceptance_screen_inhibitor
        self._acceptance_screen_inhibitor = None
        if screen is not None:
            screen.release()  # never waits: UnInhibit is sent, not awaited
        inhibitor = self._acceptance_inhibitor
        self._acceptance_inhibitor = None
        if inhibitor is None:
            return
        inhibitor.release()
        log.info("acceptance session: the sleep lock has been released")

    def _end_acceptance_session(self, reason: str) -> None:
        """Disarm a running session and release its lock. Safe to call always.

        Clearing :attr:`_acceptance_layout` is what stops a run that ends *after*
        this — a console closed during teardown emits `run_finished` — from
        starting a bundle daemon while the window is being destroyed.
        """
        if (
            self._acceptance_layout is None
            and self._acceptance_inhibitor is None
            and self._acceptance_screen_inhibitor is None
        ):
            return
        log.info("acceptance session ending: %s", reason)
        self._acceptance_layout = None
        self._release_acceptance_inhibitor()
        # An aborted run is exactly the case the script's own final reset never
        # reaches: stopped during the format sections, it would leave the user
        # ripping WAV. So the restore belongs to every exit, not to the script.
        self._restore_settings_after_acceptance()

    def _restore_settings_after_acceptance(self) -> list[RestoredSetting]:
        """Put the user's settings back; return each field the run had changed.

        Each comes with the run's value and the user's, and each is logged with
        both (TASKS R106). When Overread comes back ON, that is said in the log
        and in the closing dialog (:data:`OVERREAD_RESTORED_NOTE`), and the
        user's choice is kept: the restore changes no setting the user made.

        Safe to call more than once — the snapshot is consumed, so the second
        call is a no-op and cannot restore a stale copy over a later edit.
        No SETTING is kept from the run: its values are test values, and even
        the read offset it sets (`667`, the maintainer's drive) belongs to one rig
        rather than to whoever runs the script. The app's own state
        (:data:`~platterpus.config.APP_STATE_FIELDS`) is left as it now is.
        """
        saved = self._acceptance_user_config
        self._acceptance_user_config = None
        if saved is None:
            return []
        from platterpus.user_settings import (
            OVERREAD_RESTORED_NOTE,
            overread_restored,
            restored_settings,
        )

        # The user's SETTINGS only. The app's own bookkeeping moves on during a
        # run for real reasons (a first-run offer made and answered), and putting
        # the old value back would re-ask a question the user already answered —
        # the first version of this did exactly that with `host_setup_prompted`.
        changed = restored_settings(saved, self._config)
        restored = dataclasses.replace(
            self._config, **{r.name: getattr(saved, r.name) for r in changed}
        )
        self._config = restored
        self._rip_controls.set_config(restored)
        from platterpus.logging_setup import set_debug_logging

        set_debug_logging(restored.debug_logging)
        try:
            self._save_config(restored)
        except OSError as exc:
            log.warning("acceptance session: could not save restored settings: %s", exc)
        log.info(
            "acceptance session: restored your settings (the run had changed %s)",
            ", ".join(r.name for r in changed) or "nothing",
        )
        for setting in changed:
            log.info("acceptance session: restored %s", setting.describe())
        self._acceptance_overread_note = (
            OVERREAD_RESTORED_NOTE if overread_restored(changed) else ""
        )
        if self._acceptance_overread_note:
            log.warning("acceptance session: %s", self._acceptance_overread_note)
        return changed

    def _acceptance_message(
        self,
        icon: QMessageBox.Icon,
        title: str,
        text: str,
        *,
        open_path: Path | None = None,
        open_label: str = "Open the folder",
    ) -> None:
        """The one message box this feature uses. PlainText, with a way out.

        **PlainText, always.** The text carries filesystem paths and
        `systemd-inhibit`'s own sentences; Qt's default `AutoText` auto-detects
        markup, so a `<` in either is swallowed as an unknown tag and the reader
        never learns text went missing (`CLAUDE.md`, inbound seam).

        `open_path` adds a button that opens a folder — because a path a user has
        to retype is a path they will mistype, and `~/Downloads` is where a
        browser's upload dialog already looks. The folder is opened **after**
        `exec()` returns, so no work happens inside the modal's nested loop.
        """
        box = QMessageBox(self)
        box.setIcon(icon)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        # The label names WHICH folder when it is the folder of files to send
        # (TASKS R270); `&` gives it its Alt+O mnemonic, never a bare letter.
        open_button = (
            box.addButton(f"&{open_label}", QMessageBox.ButtonRole.ActionRole)
            if open_path is not None
            else None
        )
        box.addButton(QMessageBox.StandardButton.Close)
        run_window_modal(box)
        if open_path is not None and box.clickedButton() is open_button:
            from platterpus.ui.external_open import open_path_externally

            what = (
                "folder of files to send"
                if open_label != "Open the folder"
                else "session folder"
            )
            open_path_externally(open_path, parent=self, what=what)

    def _clean_up_blocked_reason(self) -> str:
        """Why old files must not be cleared now, or "" when they may (R446).

        A rip and a test run write files, and look for ones written earlier, for
        hours at a time, so no age can say one of theirs is not in use.
        """
        if getattr(self, "_rip_thread", None) is not None:
            return "a rip is running"
        console = self._script_console
        runner = console.runner if console is not None else None
        if runner is not None and runner.running:
            return "a test run is going"
        if self._acceptance_layout is not None:
            return "a test session is running"
        return ""

    def open_clean_up_dialog(self) -> None:
        """Open the clean-up window (Tools → Clean up old files…)."""
        if why := self._clean_up_blocked_reason():
            message_boxes.information(
                self,
                "Clean up old files",
                f"Not now: {why}, and it is using some of these files. "
                "Open this again when it has finished.",
            )
            return
        from platterpus.ui.clean_up_dialog import CleanUpDialog

        run_window_modal(CleanUpDialog(self))

    def open_uninstall_dialog(self) -> None:
        """Open the in-app Uninstaller (Tools → Uninstall Platterpus…)."""
        from platterpus.ui.uninstall_dialog import UninstallDialog

        dialog = UninstallDialog(self)
        dialog.uninstall_finished.connect(self._on_uninstall_finished)
        run_window_modal(dialog)

    def _on_uninstall_finished(self, complete: bool) -> None:
        """After a successful uninstall, offer to close the app right away.

        The config/log dirs are gone; anything that saves config from here
        on would recreate them, so quitting immediately is the clean path.
        """
        if not complete:
            return
        if self._ask_before_closing(
            "Closing",
            lambda stops: message_boxes.question(
                self,
                "Uninstall complete",
                "Platterpus has been removed from this computer.\n\n"
                + (f"⚠ {stops}\n\n" if stops else "")
                + "Close the app now? (Recommended — staying open could "
                "recreate settings files.)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
                if stops
                else QMessageBox.StandardButton.Yes,
            ),
            app_stays=False,
        ):
            self.close()

    def _on_host_setup_finished(self, ready: bool) -> None:
        """After the wizard runs, re-probe the world if the ripper stack is ready.

        Refresh the drive list ONLY when no drive is selected yet — i.e. the
        FIRST time setup makes the stack usable. A later wizard run (e.g.
        installing flac from the dependency check) leaves the drive already
        selected; re-listing it there re-fires the disc scan for no reason,
        which the user (rightly) found annoying — "after every install it asked
        me about scanning the disk" (real-user report, 2026-06-27). The dep
        re-check is cheap and always runs.

        Every finished run is counted (`_host_setup_runs`), ready or not, so the
        dependency summary can tell a setup that ran from a wizard that was closed
        unused. A ready one also takes down the "not installed yet" strip.
        """
        self._host_setup_runs += 1
        if ready:
            self._setup_tools_found()
            log.info("host setup reported ready — refreshing deps")
            try:
                if not self._drive_picker.current_device():
                    log.info("no drive selected yet — refreshing drive list")
                    self.refresh_drives()
                # Off the GUI thread: the re-probe shells into the container.
                self.run_dependency_check_async(show_summary=False)
                # A disc read that failed only because no ripper was installed
                # is read again now (the owner's log, 2026-11-25: after a
                # reinstall the window kept the failed read). Any other disc
                # is left alone (the 2026-06-27 report above).
                waiting = self._disc_waits_for_ripper
                self._disc_waits_for_ripper = ""
                if waiting and waiting == self._drive_picker.current_device():
                    log.info("setup installed the ripper: reading %s again", waiting)
                    self._on_drive_changed(waiting)
            except Exception:  # noqa: BLE001 — best-effort refresh
                log.exception("post-host-setup refresh failed")
            if self._drive_setup_after_host_setup:
                self._hold_drive_setup_after_host_setup()

    def _hold_drive_setup_after_host_setup(self) -> None:
        """Open Set up drive once the main window is free (the second half of Yes).

        Held, not opened here: this slot runs while the setup wizard is still on
        screen, and the dependency summary may follow it, so opening now would
        stack a second modal on one the user has not closed. `hold_until_free`
        waits for both.
        """
        from platterpus.ui.hold_for_user import hold_until_free

        hold_until_free(
            self,
            self._open_drive_setup_after_host_setup,
            still_wanted=lambda: (
                self._drive_setup_after_host_setup and not self._unattended
            ),
            what="Set up drive after setup",
        )

    def _open_drive_setup_after_host_setup(self) -> None:
        """Open Set up drive for the first-run Yes, once a drive is listed.

        The drive list is read again after setup, off the GUI thread, so the
        picker may still be empty: then the flag stays set and
        `MainWindow._on_drive_list_ready` asks again when the list arrives.
        """
        if not self._drive_setup_after_host_setup:
            return
        if not self._drive_picker.current_device():
            log.info("Set up drive after setup: waiting for the drive list")
            return
        self._drive_setup_after_host_setup = False
        log.info("first-run Yes: opening Set up drive now that setup is ready")
        self._open_drive_setup(automatic=False)
