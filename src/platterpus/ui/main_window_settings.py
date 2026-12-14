"""Settings, each in its one home: the window's side of saving them.

**Why a mixin of its own.** Since 2026-09-24 every user setting has exactly one
control (:mod:`platterpus.ui.setting_homes`). Most live in Settings, which is
modal to the main window and saves on OK or Apply (the Platterpus update channel
among them since TASKS R348 retired Setup & Updates). The rest live beside what
they steer — the read offset's Apply tick-box in the drive wizard, the cyanrip
channel in Change cyanrip build…, the startup test script on Run tests — and
those save as they are changed, because their windows have no OK button to
wait for.

So there are two ways a setting is written, and this file holds both, so neither
grows a private copy of "validate, apply, push to the rip controls, save":

* :meth:`_on_open_settings` / :meth:`_apply_settings_from` — the Settings
  dialog's OK and Apply, which write only what the user changed there;
* :meth:`_save_user_setting` — one field from one control, validated by the same
  predicate the ``set`` script verb uses (`settings_validation.field_error`).

Nothing here blocks: validation is pure and ``_save_config`` writes a small TOML
file.
"""

from __future__ import annotations

import logging

from PySide6.QtWidgets import QDialog

from platterpus import settings_validation
from platterpus.ui import message_boxes
from platterpus.ui.help_dialogs import AboutDialog
from platterpus.ui.main_window_shared import MainWindowShared
from platterpus.ui.settings_dialog import SettingsDialog
from platterpus.ui.window_modality import run_window_modal
from platterpus.user_settings import SettingWrite, user_setting_names, with_values

log = logging.getLogger(__name__)


class SettingsMixin(MainWindowShared):
    """Writing settings from their one home, and the Settings dialog's save."""

    # --- Settings → Configure Platterpus… ----------------------------------

    def _on_open_settings(self) -> None:
        dialog = SettingsDialog(
            self._config, self, drive_offset=self._selected_drive_offset()
        )
        # Apply saves through the same method as OK, then re-baselines the
        # dialog, so Cancel after Apply keeps what was applied.
        dialog.apply_requested.connect(lambda: self._apply_settings_from(dialog))
        # IT BLOCKS ONLY THE MAIN WINDOW (TASKS R348's window rule): through
        # `run_window_modal`, window-modal. `exec()` on its own made it
        # application-modal, which froze the User Guide, About and Run tests
        # while Settings was open; window-modal keeps only the window whose
        # settings it edits from changing under it.
        accepted = run_window_modal(dialog) == QDialog.DialogCode.Accepted
        if accepted:
            self._apply_settings_from(dialog)
        # Freed once read — see the release picker's `deleteLater` for why.
        dialog.deleteLater()

    def _apply_settings_from(self, dialog: SettingsDialog) -> None:
        """Save what the user changed in Settings. OK and Apply both land here.

        Only what the user changed — never the whole form read back. The config
        may have been written while the dialog was open, and the form still shows
        the values it opened with (`apply_user_edits`).
        """
        self._config = dialog.user_edits_applied_to(self._config)
        # Push the new config into the rip controls so the next rip reflects the
        # edits (output dir, templates, cover art, …).
        self._rip_controls.set_config(self._config)
        # Apply the debug-logging toggle immediately so the change takes effect
        # for this session, not just the next launch.
        from platterpus.logging_setup import set_debug_logging

        set_debug_logging(self._config.debug_logging)
        try:
            self._save_config(self._config)
        except OSError as exc:
            message_boxes.warning(self, "Couldn't save settings", f"{exc}")
        dialog.mark_applied()
        self._refresh_setting_views()

    # --- One setting, from its one control ---------------------------------

    def _save_user_setting(self, field: str, value: object) -> SettingWrite:
        """Validate, apply and save one setting changed by the control that owns it.

        Refuses a field that is not a user setting at all (a wiring mistake,
        logged loudly) and any value the validator calls an error, in which case
        nothing changes and the validator's own sentence comes back to show.
        """
        if field not in user_setting_names():
            log.error("refusing to save %r: it is not a user setting", field)
            return SettingWrite(False, f"{field} is not a setting")
        candidate = with_values(self._config, {field: value})
        problem = settings_validation.field_error(candidate, field)
        if problem:
            # Already logged, with the refused value, by `field_error` itself —
            # the one place every single-setting writer's refusal is recorded.
            # Logging it again here would write each refusal twice.
            return SettingWrite(False, problem)
        if field == "read_offset" and isinstance(value, int):
            # A read offset belongs to a DRIVE (2026-11-12): written alone, the
            # config field reaches no rip, so it goes to the one offset writer,
            # which saves it for the selected drive and says why if it cannot.
            if self._set_read_offset_override(value):
                return SettingWrite(True)
            return SettingWrite(False, f"The read offset {value:+d} was not saved")
        self._config = candidate
        self._rip_controls.set_config(self._config)
        log.info("setting %s = %r (saved from its own control)", field, value)
        try:
            self._save_config(self._config)
        except OSError as exc:
            log.warning("setting %s applied but not saved: %s", field, exc)
            return SettingWrite(
                True, f"In effect for this session, but not saved to disk: {exc}"
            )
        self._refresh_setting_views()
        return SettingWrite(True)

    def _save_config_or_report(self, what: str, *, tell_user: bool = False) -> bool:
        """Write the config file; on a failed write, say so and carry on.

        ``what`` names the change for the log line. Returns whether the file was
        written. The change is already in effect in ``self._config`` either way;
        only its survival past this session is at stake.

        **Why every write goes through here** (TASKS R107, 2026-11-03). Six call
        sites wrote the file bare, and ``config.save`` raises ``OSError`` on a
        full disk or a read-only config folder. The first-run host-setup offer is
        one of them and runs from a timer, so the error escaped into Qt, which
        hands it to the app's fatal-error hook: a crash dialog on first launch,
        for a bookkeeping flag. The test harness found it once it began failing
        any test during which an exception reached ``sys.excepthook``.
        ``tell_user`` is for a value the user chose (the read offset); a flag
        that only stops a prompt repeating is logged, and costs a repeat prompt.
        """
        try:
            self._save_config(self._config)
        except OSError as exc:
            log.warning("%s: in effect, but not saved to disk: %s", what, exc)
            if tell_user:
                message_boxes.warning(
                    self,
                    "Couldn't save settings",
                    f"{what} is in effect for this session, but could not be "
                    f"saved to disk:\n\n{exc}",
                )
            return False
        return True

    def _refresh_setting_views(self) -> None:
        """Re-render the open windows that SHOW a setting another window edits.

        The start-up settings, homed on the Run tests screen, must follow a
        change made by a script's ``set``; About's *Setup* section, the drive's
        offset and setup it describes (TASKS R348). Cheap: text from values
        already in memory, no probe.
        """
        run_tests = getattr(self, "_run_tests_dialog", None)
        if run_tests is not None:
            run_tests.refresh_settings(self._config)
        about = self._single_windows.get("about")
        if isinstance(about, AboutDialog):
            about.refresh_setup()
        # The disc panel's cover line says what the rip does with the cover, which
        # is the Cover art setting's to decide (R350).
        self._refresh_cover_preview()

    def _on_offset_applied_changed(self, applied: bool) -> None:
        """The drive wizard's "Apply this read offset to every rip" tick-box."""
        self._save_user_setting("override_read_offset", applied)
        self._refresh_drive_profile_display()
