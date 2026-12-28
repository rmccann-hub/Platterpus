"""The main window's half of Tools → Run tests… (TASKS R188).

Extracted as a mixin, like the other ``main_window_*`` concerns (KDD-19), so the
provisioning mixin (`main_window_provision`, past 2,000 lines and on the size
ratchet) gains only the parameters its one session start takes. Its methods stay
reachable as ``window._x``. What it does:

* opens the Run tests screen (`open_run_tests_dialog`), keeping one, and raising
  it if it is already open;
* starts the chosen test's session (`run_chosen_test`), through the same
  `run_acceptance_session` the old menu item called, so the session folder, the
  sleep lock, the settings restore and the one bundle are unchanged;
* opens the chosen script in the test-script console (`edit_chosen_test`);
* estimates a choice against this window's disc and drive
  (`_estimate_chosen_test`), with the estimate the runner itself logs;
* asks GitHub, as the screen opens, whether a newer Platterpus is out, and has the
  screen say so before hours of drive time are spent on an old one (TASKS R165).

Nothing here blocks: each method builds a dialog, or hands values to methods
that already run their slow parts off the GUI thread.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt

from platterpus.ui.dialogs.quiet_presentation import bring_to_front
from platterpus.ui.main_window_shared import MainWindowShared

if TYPE_CHECKING:
    from pathlib import Path

    from platterpus.ui.dialogs.run_tests_dialog import RunTestsDialog
    from platterpus.ui.dialogs.script_console import ScriptConsoleDialog
    from platterpus.uiscript.chosen_test import ChosenTest
    from platterpus.uiscript.run_lengths import ThisMachine

log = logging.getLogger(__name__)


class RunTestsMixin(MainWindowShared):
    """Opens the Run tests screen and starts what it chose."""

    #: The Run tests screen while it is open, so a second menu click raises it
    #: and the window can refresh its start-up settings. ``None`` otherwise.
    _run_tests_dialog: RunTestsDialog | None = None

    #: "a newer Platterpus is out", as the last check that got an answer read it
    #: (`_note_newest_release`); ``""`` when none is, or nothing has asked yet.
    _newer_version_note: str = ""

    if TYPE_CHECKING:

        def _start_app_update_check(self) -> None: ...  # UpdateMixin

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
        ) -> bool: ...

        def open_script_console(
            self, *, autorun: bool = False
        ) -> ScriptConsoleDialog: ...

    def open_run_tests_dialog(self) -> RunTestsDialog:
        """Tools → Run tests…: show the screen (one at a time, never blocking)."""
        from platterpus.ui.dialogs.run_tests_dialog import RunTestsDialog

        existing = self._run_tests_dialog
        if existing is not None and existing.isVisible():
            bring_to_front(existing)
            return existing
        dialog = RunTestsDialog(
            self,
            config=self._config,
            start=self.run_chosen_test,
            edit=self.edit_chosen_test,
            estimate=self._estimate_chosen_test,
            read_rate=self._read_rate_for_current_drive(),
            machine=self._this_machine(),
            save_setting=self._save_user_setting,
        )
        # Deleted when it closes: `show()` returns at once and the window is its
        # parent, so without this every visit would leave a hidden dialog behind.
        # The reference is dropped with it, so nothing reaches a deleted widget.
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.destroyed.connect(self._forget_run_tests_dialog)
        self._run_tests_dialog = dialog
        # MODELESS (TASKS R348's window rule): a tool window never blocks. It
        # was opened window-modal (`open()`), so the main window, its menus and
        # the User Guide's buttons in it could not be used while choosing a test.
        dialog.setModal(False)
        # What is known already is shown at once; GitHub is asked again behind the
        # open screen (`_note_newest_release` brings the answer). No network, no
        # line: the screen works as before.
        dialog.show_version_note(self._newer_version_note)
        dialog.show()
        self._start_app_update_check()
        return dialog

    def _note_newest_release(self, info: object) -> None:
        """Our newest release, as a check just read it (``None``: it could not).

        Keeps the sentence for the next time the screen opens, and gives it to the
        screen when that is open now. A check without an answer changes nothing: it
        does not make an older answer untrue.
        """
        from platterpus import __version__
        from platterpus.uiscript.chosen_test import newer_version_note

        newest = getattr(info, "version", None)
        if not isinstance(newest, str):
            return
        self._newer_version_note = newer_version_note(newest, __version__)
        if self._run_tests_dialog is not None:
            self._run_tests_dialog.show_version_note(self._newer_version_note)

    def _this_machine(self) -> ThisMachine:
        """What the estimate under the list reads, for its rows too (R413)."""
        from platterpus.uiscript import estimate_verbs, section_history
        from platterpus.uiscript.run_lengths import ThisMachine

        return ThisMachine.of(
            section_history.read_lines(section_history.history_path()),
            estimate_verbs.track_lengths_from(self._track_table.tracks()),
            self._current_disc_id or "",
            self._config,
        )

    def _forget_run_tests_dialog(self) -> None:
        """The screen was deleted: drop the reference to it."""
        self._run_tests_dialog = None

    def run_chosen_test(self, choice: ChosenTest) -> bool:
        """Start ``choice``'s session. Returns whether it started.

        A file is loaded as itself; a test made of blocks is written into the
        session folder first. Either way the run carries the test's name and
        blocks into its report, and evidence is judged from them.
        """
        log.info(
            "run tests: %s chosen (%s, %s)", choice.name, choice.title, choice.size
        )
        return self.run_acceptance_session(
            size=choice.size,
            script_path=choice.path,
            script_text="" if choice.path is not None else choice.text,
            test_name=choice.name,
            blocks=choice.blocks,
            test_title=choice.title,
        )

    def edit_chosen_test(self, choice: ChosenTest) -> None:
        """Open the test-script console holding ``choice``'s script.

        Its size goes with it, so the console's Run starts its session at the
        size the screen chose (TASKS R262).
        """
        console = self.open_script_console()
        console.set_script_text(choice.text)
        console.set_session_size(choice.size)
        log.info("run tests: %s opened in the console", choice.name)

    def run_console_script(self, text: str, size: str) -> bool:
        """The test-script console's Run: start a session with its script.

        TASKS R262 (the owner, 2026-12-04): Run used to run the script outside a
        test session, with no session folder and no settings restore. It now goes
        through :meth:`run_chosen_test`, the path Run tests uses. An empty script
        starts nothing: with no file and no text the session would fall back to
        its own default script, which nobody asked for.
        """
        from platterpus.uiscript import chosen_test

        choice = chosen_test.from_console(text, size)
        if not choice.runnable:
            log.info("run tests: the console's Run refused: %s", choice.problem)
            return False
        return self.run_chosen_test(choice)

    def _estimate_chosen_test(self, choice: ChosenTest) -> str:
        """The runner's own estimate for ``choice`` on this window. Never raises."""
        from platterpus.uiscript.estimate_verbs import estimate_for_window
        from platterpus.uiscript.run_block import expand_run_blocks
        from platterpus.uiscript.runner import MAX_WAIT_S, TICK_MS
        from platterpus.uiscript.script import parse

        steps = expand_run_blocks(parse(choice.text)).steps
        return estimate_for_window(
            self,
            steps,
            run_size=choice.size,
            tick_s=TICK_MS / 1000,
            wait_cap_s=MAX_WAIT_S,
        )
