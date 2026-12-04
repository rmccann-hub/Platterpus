"""The controls that save one setting as they change, and the window behind them.

Companion to ``tests/test_setting_homes.py``, which checks WHERE each setting is
edited. This checks that editing it there does the right thing:

* the drive wizard's **Apply this read offset to every rip** tick-box, which
  moved there from Settings;
* the two update-channel tick-boxes in **Setup & Updates**;
* the three test-script settings in the **script console**;
* ``MainWindow._save_user_setting``, the one writer all of them go through, and
  Settings' **Apply**, which goes through the other one;
* the rip lock reaching a Setup & Updates window that was already open — a gap
  found while moving *Diagnose drive access…* into it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtWidgets import QApplication, QDialog, QWidget
from test_ui_drive_setup_dialog import _StubBackend
from test_ui_main_window import _make_window, _pin_pioneer

from platterpus.config import Config
from platterpus.drive_profiles import Confidence, OffsetRecord, OffsetSource
from platterpus.offset_config import offset_for_drive
from platterpus.ui.dialogs.run_tests_dialog import RunTestsDialog
from platterpus.ui.dialogs.script_console import ScriptConsoleDialog
from platterpus.ui.dialogs.setup_center import SetupCenterDialog
from platterpus.ui.drive_setup_dialog import DriveSetupDialog
from platterpus.update_check import CHANNEL_BETA, CHANNEL_STABLE
from platterpus.user_settings import SettingWrite


@pytest.fixture()
def make_window(qapp: QApplication):
    """A real MainWindow, its threads stopped afterwards (as `teardown_threads`)."""
    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        window = _make_window(qapp, **kwargs)
        created.append(window)
        return window

    yield factory
    for window in created:
        stop_window_threads(window)
        window.deleteLater()


def _center(
    config: Config,
    save: Any,
    actions: dict[str, Any] | None = None,
    drive_offset: Any = None,
) -> SetupCenterDialog:
    return SetupCenterDialog(
        None,
        app_version="0.0.0",
        ripper_pin="0000000",
        ripper_version="0.0.0",
        approved_by_round=0,
        dependency_report=None,
        actions=actions or {},
        config=config,
        save_setting=save,
        drive_offset=drive_offset,
    )


# --- The drive wizard's Apply tick-box --------------------------------------


def test_the_apply_box_starts_from_the_config_and_reports_each_click(
    qapp: QApplication,
) -> None:
    dialog = DriveSetupDialog(_StubBackend(), "/dev/sr0", offset_applied=False)
    heard: list[bool] = []
    dialog.offset_applied_changed.connect(heard.append)
    assert dialog._apply_offset_check.isChecked() is False
    dialog._apply_offset_check.setChecked(True)
    dialog._apply_offset_check.setChecked(False)
    assert heard == [True, False]
    assert "not apply any read offset" in dialog._status_label.text()


def test_saving_an_offset_ticks_the_box_without_a_second_change(
    qapp: QApplication,
) -> None:
    """Save means "use this offset", so the box follows — quietly."""
    dialog = DriveSetupDialog(_StubBackend(), "/dev/sr0", offset_applied=False)
    saved: list[int] = []
    applied: list[bool] = []
    dialog.manual_offset_saved.connect(saved.append)
    dialog.offset_applied_changed.connect(applied.append)
    dialog._offset_spin.setValue(667)
    dialog._save_offset_button.click()
    assert saved == [667]
    assert dialog._apply_offset_check.isChecked() is True
    assert applied == [], "Save emitted a redundant apply change"


def test_the_window_writes_the_apply_box_and_saves(make_window: Any) -> None:
    saved: list[bool] = []
    window = make_window(
        config=Config(read_offset=667, override_read_offset=True),
        save_cfg=lambda cfg: saved.append(cfg.override_read_offset),
    )
    window._on_offset_applied_changed(False)
    assert window._config.override_read_offset is False
    assert window._config.read_offset == 667, "the offset itself was touched"
    assert saved == [False]


# --- The window's single-setting writer -------------------------------------


def test_save_user_setting_applies_saves_and_reports(make_window: Any) -> None:
    saved: list[str] = []
    window = make_window(save_cfg=lambda cfg: saved.append(cfg.update_channel))
    result = window._save_user_setting("update_channel", CHANNEL_BETA)
    assert result == SettingWrite(True)
    assert window._config.update_channel == CHANNEL_BETA
    assert saved == [CHANNEL_BETA]


def test_save_user_setting_refuses_what_the_validator_refuses(
    make_window: Any, tmp_path: Path
) -> None:
    """Nothing changes and nothing is saved; the validator's sentence comes back."""
    saved: list[object] = []
    window = make_window(save_cfg=saved.append)
    result = window._save_user_setting(
        "test_script_path", str(tmp_path / "no-such-script.txt")
    )
    assert result.applied is False
    assert "No file at" in result.message
    assert window._config.test_script_path == ""
    assert saved == []


def test_a_control_s_refusal_is_logged_exactly_once_with_its_value(
    make_window: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """`field_error` logs every refusal now, so the writer must not log it again.

    Before 2026-09-28 this writer was the one surface that DID log a refusal
    (`setting X refused: <reason>`, without the value). With the logging moved into
    the shared predicate, keeping both would write each refusal twice — so the
    count is the assertion, not the presence.
    """
    import logging

    window = make_window(save_cfg=lambda _cfg: None)
    missing = str(tmp_path / "no-such-script.txt")
    with caplog.at_level(logging.WARNING):
        result = window._save_user_setting("test_script_path", missing)
    assert result.applied is False
    about_it = [
        r.getMessage()
        for r in caplog.records
        if "refused" in r.getMessage() and "test_script_path" in r.getMessage()
    ]
    assert about_it == [
        f"settings input refused: test_script_path = {missing!r} — {result.message}"
    ], about_it


def test_save_user_setting_refuses_a_name_that_is_not_a_setting(
    make_window: Any,
) -> None:
    """A wiring typo must be loud, and app state is not the user's to set."""
    window = make_window()
    for name in ("no_such_field", "host_setup_prompted"):
        assert window._save_user_setting(name, True).applied is False, name


def test_save_user_setting_says_so_when_the_disk_write_fails(
    make_window: Any,
) -> None:
    def refuse(_cfg: Config) -> None:
        raise OSError("disk full")

    window = make_window(save_cfg=refuse)
    result = window._save_user_setting("ripper_channel", CHANNEL_BETA)
    assert result.applied is True
    assert "not saved to disk" in result.message and "disk full" in result.message


def test_settings_apply_saves_and_cancel_then_keeps_it(
    make_window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """KDE's meaning of Cancel-after-Apply, through the real window."""
    from platterpus.ui import settings_dialog

    saved: list[int] = []
    window = make_window(save_cfg=lambda cfg: saved.append(cfg.max_retries))

    def apply_then_cancel(self: settings_dialog.SettingsDialog) -> int:
        self._max_retries_spin.setValue(3)
        self._on_apply_clicked()
        assert self.has_unapplied_edits() is False, "Apply did not re-baseline"
        self._max_retries_spin.setValue(9)  # changed after Apply, then cancelled
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(settings_dialog.SettingsDialog, "exec", apply_then_cancel)
    window._on_open_settings()
    assert window._config.max_retries == 3
    assert saved == [3]


# --- Setup & Updates --------------------------------------------------------


def test_a_channel_click_saves_the_channel_string(qapp: QApplication) -> None:
    calls: list[tuple[str, object]] = []

    def save(field: str, value: object) -> SettingWrite:
        calls.append((field, value))
        return SettingWrite(True)

    center = _center(Config(), save)
    assert center._app_beta_check.isChecked() is False
    center._app_beta_check.setChecked(True)
    center._app_beta_check.setChecked(False)
    assert calls == [
        ("update_channel", CHANNEL_BETA),
        ("update_channel", CHANNEL_STABLE),
    ]
    assert "only stable Platterpus releases" in center._settings_status.text()
    # The cyanrip channel moved into Change cyanrip build… (TASKS R262).
    assert not hasattr(center, "_ripper_beta_check")


def test_a_refused_channel_click_puts_the_box_back(qapp: QApplication) -> None:
    center = _center(Config(), lambda _f, _v: SettingWrite(False, "nope"))
    center._app_beta_check.setChecked(True)
    assert center._app_beta_check.isChecked() is False
    assert "Not changed: nope" in center._settings_status.text()


def test_the_cyanrip_channel_is_saved_from_change_cyanrip_build(
    qapp: QApplication,
) -> None:
    """TASKS R262: the beta tick-box lives in the picker; a click saves the
    channel string and asks for the published list again; a refusal puts the
    box back and asks for nothing."""
    from platterpus.ui.ripper_picker import CHECKING, RipperPickerDialog

    calls: list[tuple[str, object]] = []
    checks: list[bool] = []

    def save(field: str, value: object) -> SettingWrite:
        calls.append((field, value))
        return SettingWrite(True)

    picker = RipperPickerDialog(
        save_setting=save, request_check=lambda: checks.append(True)
    )
    picker._beta_check.setChecked(True)
    assert calls == [("ripper_channel", CHANNEL_BETA)]
    assert checks == [True]
    assert picker._published_status.text() == CHECKING
    refused = RipperPickerDialog(
        save_setting=lambda _f, _v: SettingWrite(False, "nope"),
        request_check=lambda: checks.append(True),
    )
    refused._beta_check.setChecked(True)
    assert refused._beta_check.isChecked() is False
    assert "Not changed: nope" in refused._settings_status.text()
    assert checks == [True]


def test_refresh_shows_the_config_and_saves_nothing(qapp: QApplication) -> None:
    """The channels come from the config; the read offset from the SELECTED
    drive (per drive since 2026-11-12), asked again on every refresh."""
    calls: list[object] = []
    shown = {"value": 6}
    center = _center(
        Config(),
        lambda f, v: calls.append((f, v)) or SettingWrite(True),
        drive_offset=lambda: offset_for_drive(
            OffsetRecord(shown["value"], OffsetSource.MANUAL, Confidence.MEDIUM),
            apply_offsets=True,
        ),
    )
    center.refresh_settings(
        Config(update_channel=CHANNEL_BETA, read_offset=999, override_read_offset=True)
    )
    assert center._app_beta_check.isChecked() is True
    text = center._offset_label.text()
    assert "+6 samples, applied to every rip on this drive" in text
    assert "+999" not in text, "the global config value was shown as the drive's"
    shown["value"] = 691  # another drive selected
    center.refresh_settings(Config(override_read_offset=True))
    assert "+691 samples" in center._offset_label.text()
    assert calls == [], "re-rendering looked like a click"


def test_diagnose_drive_access_lives_in_setup_and_updates(make_window: Any) -> None:
    window = make_window()
    tools = [
        action.text()
        for action in window.menuBar().actions()
        if action.menu() is not None
        for action in action.menu().actions()
    ]
    assert not any("Diagnose" in text for text in tools), tools
    center = window.open_setup_center()
    try:
        assert center._actions["drive_diagnose"] == window._show_drive_access_diagnosis
        assert "drive_diagnose" in center._buttons
    finally:
        center.close()


def test_a_rip_locks_a_setup_and_updates_window_that_was_already_open(
    make_window: Any,
) -> None:
    """The regression: greying the menu item only stopped it being OPENED.

    Before this, a Setup & Updates window left open when a rip started kept every
    button live — Set up drive… → Analyze cache would spin the drive under the
    rip. Every action is locked for the rip and unlocked after it.
    """
    window = make_window()
    center = window.open_setup_center()
    try:
        assert all(button.isEnabled() for button in center._buttons.values())
        window._set_rip_lock(True)
        assert center._buttons, "no buttons to lock"
        assert not any(button.isEnabled() for button in center._buttons.values())
        assert "Locked while a rip runs" in center._settings_status.text()
        # The channel boxes only decide what a later check offers; they stay live.
        assert center._app_beta_check.isEnabled()
        window._set_rip_lock(False)
        assert all(button.isEnabled() for button in center._buttons.values())
        assert center._settings_status.text() == ""
    finally:
        center.close()


def test_a_window_save_reaches_an_open_setup_and_updates(make_window: Any) -> None:
    """A change made through the window's save path moves the open box.

    Named for the path it drives. It used to be called
    `test_a_script_set_reaches_an_open_setup_and_updates` while calling
    `_save_user_setting` directly, never the `set` verb, and a script's `set`
    did NOT reach the box (2026-09-24). The verb's own tests are below.
    """
    window = make_window()
    center = window.open_setup_center()
    try:
        window._save_user_setting("update_channel", CHANNEL_BETA)
        assert center._app_beta_check.isChecked() is True
    finally:
        center.close()


def _run_script(window: Any, text: str) -> list[Any]:
    """Run ``text`` through the real script runner on ``window``."""
    import time

    from platterpus.uiscript import runner as runner_mod
    from platterpus.uiscript.script import parse

    steps = parse(text)
    assert all(step.ok for step in steps), [step.error for step in steps]
    run = runner_mod.ScriptRunner(window)
    run.start(steps)
    deadline = time.monotonic() + 5.0
    while run.running and time.monotonic() < deadline:
        run._tick()
        time.sleep(0.005)
    assert not run.running, "the runner never finished"
    return list(run._report.steps)


def test_a_script_set_reaches_an_open_setup_and_updates(make_window: Any) -> None:
    """The `set` verb itself, against the real window and an open Setup & Updates."""
    from platterpus.uiscript.report import Outcome

    window = make_window()
    center = window.open_setup_center()
    try:
        assert center._app_beta_check.isChecked() is False
        records = _run_script(window, "set update_channel beta")
        assert [r.outcome for r in records] == [Outcome.PASS], records
        assert window._config.update_channel == CHANNEL_BETA
        assert center._app_beta_check.isChecked() is True
    finally:
        center.close()


def test_a_script_set_reaches_an_open_run_tests_screen(make_window: Any) -> None:
    """The start-up options follow a `set`, on the screen that now owns them."""
    from platterpus.uiscript.report import Outcome

    window = make_window()
    screen = window.open_run_tests_dialog()
    try:
        assert screen._autorun_check.isChecked() is False
        records = _run_script(window, "set test_script_autorun true")
        assert [r.outcome for r in records] == [Outcome.PASS], records
        assert window._config.test_script_autorun is True
        assert screen._autorun_check.isChecked() is True
    finally:
        screen.close()


# --- Run this at start-up, on the Run tests screen (TASKS R188) ---------------


def _screen(save: Any = None, scripts: Path | None = None) -> RunTestsDialog:
    return RunTestsDialog(
        None,
        config=Config(),
        start=lambda _choice: False,
        edit=lambda _choice: None,
        save_setting=save,
        scripts_dir=scripts or Path("/nonexistent-platterpus-scripts"),
    )


def test_re_rendering_the_start_up_settings_never_saves(qapp: QApplication) -> None:
    """A refresh must not look like a click: nothing is written back."""
    calls: list[tuple[str, object]] = []
    screen = _screen(lambda f, v: calls.append((f, v)) or SettingWrite(True))
    screen.refresh_settings(Config(test_script_autorun=True, test_script_path="/x.txt"))
    assert screen._autorun_check.isChecked() is True
    assert screen._startup_script_edit.text() == "/x.txt"
    assert calls == [], "re-rendering saved a setting"


def test_no_unsafe_box_anywhere_and_the_tick_box_is_the_setting(
    qapp: QApplication,
) -> None:
    """The "allow unsafe script verbs" box went with the verbs (maintainer,
    2026-09-30), so it must not come back on the screen that holds the options.

    Floor: the screen still HAS checkboxes, so an empty search cannot pass.
    """
    from PySide6.QtWidgets import QCheckBox

    from platterpus.ui.dialogs.script_settings_box import ScriptSettingsBox

    calls: list[tuple[str, object]] = []
    screen = _screen(lambda f, v: calls.append((f, v)) or SettingWrite(True))
    boxes = screen.findChildren(QCheckBox)
    assert boxes, "the screen lost its checkboxes; this search proves nothing"
    assert not [b for b in boxes if "unsafe" in b.text().lower()]
    assert not hasattr(Config(), "test_script_allow_unsafe")
    assert "allow_unsafe" not in ScriptSettingsBox.__init__.__code__.co_varnames
    screen._autorun_check.setChecked(True)
    assert calls == [("test_script_autorun", True)], calls
    screen.close()


def test_the_console_no_longer_carries_the_start_up_settings_or_load(
    qapp: QApplication,
) -> None:
    """R188: one screen chooses every test; the console runs and edits one."""
    from PySide6.QtWidgets import QPushButton

    console = ScriptConsoleDialog(QWidget())
    labels = [b.text().replace("&", "") for b in console.findChildren(QPushButton)]
    assert "Run" in labels, labels  # the floor: the buttons were found
    assert not [t for t in labels if t.startswith(("Load", "Choose", "Use built"))]
    assert not hasattr(console, "_autorun_check")
    assert not hasattr(console, "_startup_script_edit")


def test_use_this_test_saves_a_packaged_test_s_own_file(qapp: QApplication) -> None:
    """The whole point: no download, no path typed by hand."""
    calls: list[tuple[str, object]] = []
    screen = _screen(lambda f, v: calls.append((f, v)) or SettingWrite(True))
    assert screen.select_prebuilt("full")
    assert screen._startup.use_chosen_test() is True
    chosen = Path(screen._startup_script_edit.text())
    assert chosen.is_file(), f"the button set a path that does not exist: {chosen}"
    assert chosen.name == "fullacceptance.txt"
    assert calls == [("test_script_path", str(chosen))]


def test_use_this_test_writes_a_block_test_to_the_scripts_folder(
    qapp: QApplication, tmp_path: Path
) -> None:
    calls: list[tuple[str, object]] = []
    screen = _screen(lambda f, v: calls.append((f, v)) or SettingWrite(True), tmp_path)
    assert screen.select_prebuilt("repeatrips")
    assert screen._startup.use_chosen_test() is True
    written = tmp_path / "repeatrips.txt"
    assert written.is_file()
    assert "run-block repeatrip ×5 as repeat" in written.read_text(encoding="utf-8")
    assert calls == [("test_script_path", str(written))]
    assert "listed as yours" in screen._startup.status_text()


def test_a_refused_start_up_script_leaves_everything_as_it_was(
    qapp: QApplication,
) -> None:
    screen = _screen(lambda _f, _v: SettingWrite(False, "No file at: /x"))
    assert screen._startup.set_startup_script("/x") is False
    assert screen._startup_script_edit.text() == ""
    assert "Not changed: No file at: /x" in screen._startup.status_text()


def test_the_window_hands_the_screen_its_writer(make_window: Any) -> None:
    window = make_window(config=Config(test_script_autorun=False))
    screen = window.open_run_tests_dialog()
    try:
        screen._autorun_check.setChecked(True)
        assert window._config.test_script_autorun is True
    finally:
        screen.close()


# --- A failed config write is reported, never raised (TASKS R107) -----------


def test_a_failed_config_write_in_a_first_run_offer_is_logged_not_raised(
    make_window: Any, monkeypatch: pytest.MonkeyPatch, caplog: Any
) -> None:
    """Found by the harness's new excepthook check, 2026-11-03.

    The first-run host-setup offer ran from a timer and wrote its "prompted"
    flag bare, so a full disk or a read-only config folder raised `OSError` into
    Qt, which hands it to the app's fatal-error hook: a crash dialog on first
    launch, for a bookkeeping flag. Each write site now reports instead.
    """
    import logging

    from platterpus.ui import message_boxes

    def refuse(_cfg: Config) -> None:
        raise OSError("disk full")

    warned: list[str] = []
    monkeypatch.setattr(
        message_boxes, "warning", lambda _parent, title, text, **_k: warned.append(text)
    )
    window = make_window(save_cfg=refuse)
    monkeypatch.setattr(window, "_should_offer_drive_setup", lambda: True)
    with caplog.at_level(logging.WARNING):
        window._maybe_offer_host_setup()
        window._maybe_offer_drive_setup()
        # An offset is saved for a drive (2026-11-12), so one is selected.
        _pin_pioneer(window, monkeypatch)
        assert window._set_read_offset_override(6) is True
    said = [
        r.getMessage() for r in caplog.records if "not saved to disk" in r.getMessage()
    ]
    # Four writes: the host-setup "prompted" flag, the suite's default No to it
    # (`host_setup_declined`, saved since 2026-11-17), the drive-setup flag, and
    # the offset.
    assert len(said) == 4 and all("disk full" in line for line in said), said
    assert any("setup was declined" in line for line in said), said
    assert window._config.host_setup_prompted is True, "in effect for the session"
    assert window._config.host_setup_declined is True, "in effect for the session"
    assert window._config.read_offset == 6
    # The offset is the user's own value, so it is said on screen as well; the
    # prompt flags and the saved No only cost a repeated prompt or a wizard, and
    # stay in the log.
    assert len(warned) == 1 and "+6" in warned[0] and "disk full" in warned[0], warned


def test_the_first_run_offer_does_not_outlive_the_window_teardown(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The deferred first-run call is a posted event to the window, so the
    teardown drops it (TASKS R107).

    Scheduled with no context object, it sat on an internal Qt timer that
    neither `removePostedEvents(window)` nor stopping the window's child timers
    could reach, and it ran inside whichever later test next pumped events: a
    window whose config write had been made to fail raised in an unrelated
    settings-dialog test.
    """
    from platterpus.ui.main_window import MainWindow

    ran: list[object] = []
    monkeypatch.setattr(
        MainWindow, "_maybe_offer_first_run_setup", lambda self: ran.append(self)
    )
    torn_down = _make_window(qapp)
    stop_window_threads(torn_down)
    kept = _make_window(qapp)
    try:
        for _ in range(5):
            qapp.processEvents()
        assert torn_down not in ran, "the first-run offer ran on a torn-down window"
        # Non-triviality: the same call on a live window still runs, or the
        # assertion above holds for a window that never scheduled anything.
        assert kept in ran, "the first-run offer never ran on a live window"
    finally:
        stop_window_threads(kept)
        torn_down.deleteLater()
        kept.deleteLater()
