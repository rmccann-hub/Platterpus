"""The window and Set up drive act on a stale drive profile (TASKS R310).

The pure half is `tests/test_drive_review.py`. These hold the window's half:

* the window reads each trigger from where it lives — the Platterpus version,
  the ripper's banner from the dependency check, the drive's firmware from the
  drive list, the kernel from ``os.uname`` — so a change to any makes the
  selected drive stale (each a regression test, proved by revert probes);
* an ordinary drive-setup save stamps the profile; a stale profile is said once;
* with an audio CD in, Set up drive opens by itself as a drive review, never
  while a rip runs, once per start, and not after *Later*;
* the review keeps the saved offset, saves the review and the new stamp, and the
  drive is current afterwards;
* Set up drive in review mode re-runs everything and reports the review, and a
  stopped review reports nothing (it comes back next start);
* a rip on a stale profile records it in its report's field.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Generator
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtCore import QLocale
from PySide6.QtWidgets import QApplication
from test_cache_check_auto import _CacheBackend, _FinderBackend, _SlowProbeBackend
from test_ui_main_window import _PIONEER, _PIONEER_FP, _make_window, _pin_pioneer

from platterpus import drive_setup_stamp
from platterpus.deps import manager as dep_manager
from platterpus.deps.checks import ProbeResult
from platterpus.deps.container_identity import ContainerIdentity
from platterpus.drive_declarations import DriveDeclarations
from platterpus.drive_profiles import OffsetSource
from platterpus.ui import local_time
from platterpus.ui.drive_setup_dialog import DriveSetupDialog
from platterpus.workers.drive_setup_worker import DriveSetupResult

_BANNER_36 = "cyanrip 0.9.4-rc2+platterpus.36 (platterpus-fork-g1111111)"
_BANNER_37 = "cyanrip 0.9.4-rc2+platterpus.37 (platterpus-fork-g2222222)"


def _report(banner: str, container: str = "a" * 64) -> dep_manager.DependencyReport:
    return dep_manager.DependencyReport(
        ok_probes={"cyanrip": ProbeResult(True, (0, 9, 4), "/x", raw_output=banner)},
        ripping_container=ContainerIdentity(container_id=container),
    )


@pytest.fixture()
def window(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> Generator[Any]:
    made = _make_window(qapp)
    _pin_pioneer(made, monkeypatch)
    monkeypatch.setattr(made._backend, "supports_cache_analysis", lambda: True)
    # A known setup to start from: the .36 build, one container, one kernel.
    monkeypatch.setattr(dep_manager, "_LATEST_REPORT", _report(_BANNER_36))
    monkeypatch.setattr(drive_setup_stamp, "kernel_release", lambda: "6.17.7")
    yield made
    stop_window_threads(made)
    made.deleteLater()


def _measure(window: Any) -> None:
    """A first drive setup: a cache verdict and an offset, saved and stamped."""
    window._record_drive_fact(
        _PIONEER, source=OffsetSource.OFFSET_FIND, cache_defeat=True
    )
    window._record_drive_fact(_PIONEER, offset_value=667, source=OffsetSource.MANUAL)
    window._stamp_measurements(_PIONEER)


def test_an_ordinary_setup_save_stamps_what_it_was_measured_with(window: Any) -> None:
    window._on_detection_recorded(DriveSetupResult(can_defeat_cache=True))
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.measured_with is not None
    stamp = profile.measured_with
    from platterpus import __version__

    assert stamp.app_version == __version__
    assert stamp.ripper == _BANNER_36
    assert stamp.container_id == "a" * 64
    assert stamp.firmware == "1.0"
    assert stamp.kernel == "6.17.7"
    assert window._selected_drive_staleness()[1].state == drive_setup_stamp.CURRENT


# --- Each trigger, read where it lives --------------------------------------------


def test_a_platterpus_update_makes_the_drive_stale(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _measure(window)
    monkeypatch.setattr("platterpus.__version__", "9.9.9")
    staleness = window._selected_drive_staleness()[1]
    assert staleness.stale and [c.field for c in staleness.changes] == ["app_version"]


def test_a_ripper_switch_makes_the_drive_stale(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _measure(window)
    monkeypatch.setattr(dep_manager, "_LATEST_REPORT", _report(_BANNER_37))
    staleness = window._selected_drive_staleness()[1]
    assert staleness.stale and [c.field for c in staleness.changes] == ["ripper"]
    assert _BANNER_37 in staleness.reasons()[0]


def test_a_container_rebuild_makes_the_drive_stale(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _measure(window)
    monkeypatch.setattr(dep_manager, "_LATEST_REPORT", _report(_BANNER_36, "b" * 64))
    staleness = window._selected_drive_staleness()[1]
    assert staleness.stale and [c.field for c in staleness.changes] == ["container_id"]


def test_a_firmware_change_makes_the_drive_stale(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _measure(window)
    monkeypatch.setattr(
        window._drive_picker, "current_drive", lambda: replace(_PIONEER, release="1.1")
    )
    staleness = window._selected_drive_staleness()[1]
    assert staleness.stale and "firmware" in [c.field for c in staleness.changes]


def test_a_kernel_update_makes_the_drive_stale(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _measure(window)
    monkeypatch.setattr(drive_setup_stamp, "kernel_release", lambda: "6.18.1")
    staleness = window._selected_drive_staleness()[1]
    assert staleness.stale and [c.field for c in staleness.changes] == ["kernel"]


def test_before_the_dependency_check_lands_the_ripper_is_not_compared(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _measure(window)
    monkeypatch.setattr(dep_manager, "_LATEST_REPORT", None)
    staleness = window._selected_drive_staleness()[1]
    assert staleness.state == drive_setup_stamp.CURRENT
    assert "the cyanrip build" in staleness.uncompared


# --- Said once -----------------------------------------------------------------------


def test_a_stale_drive_is_said_once_in_the_status_area_and_the_log(
    window: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _measure(window)
    monkeypatch.setattr("platterpus.__version__", "9.9.9")
    with caplog.at_level("WARNING"):
        window._refresh_drive_staleness()
        window._refresh_drive_staleness()
    label = window._drive_review_note_label
    assert label is not None and label.text().startswith("⚠")
    assert "→ 9.9.9" in label.text()
    said = [r for r in caplog.records if "drive setup is stale" in r.getMessage()]
    assert len(said) == 1
    # Setup & Updates' row says the same, through the one reader.
    from platterpus import install_health

    line = install_health.drive_setup_line(window._selected_drive_setup_facts())
    assert line.startswith("⚠") and "→ 9.9.9" in line


# --- Starting the review by itself ---------------------------------------------------


class _Slot:
    def __init__(self) -> None:
        self.slots: list[Callable[..., object]] = []

    def connect(self, slot: Callable[..., object]) -> None:
        self.slots.append(slot)


class _ReviewDialog:
    """Stands in for DriveSetupDialog: records its arguments and how it opened."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.opened = False
        for name in (
            "manual_offset_saved",
            "offset_applied_changed",
            "detection_recorded",
            "drive_released",
            "review_completed",
            "finished",
        ):
            setattr(self, name, _Slot())

    def open(self) -> None:
        self.opened = True

    def setAttribute(self, attribute: object) -> None:
        self.attribute = attribute

    def exec(self) -> int:
        return 0

    def close_it(self) -> None:
        for slot in self.finished.slots:  # type: ignore[attr-defined]
            slot(0)

    def check_holds_drive(self) -> str:
        return ""

    def show_offset_outcome(self, line: str) -> None:
        self.shown = line


@pytest.fixture()
def review_dialogs(window: Any, monkeypatch: pytest.MonkeyPatch) -> list[_ReviewDialog]:
    made: list[_ReviewDialog] = []

    def build(*args: Any, **kwargs: Any) -> _ReviewDialog:
        dialog = _ReviewDialog(*args, **kwargs)
        made.append(dialog)
        return dialog

    monkeypatch.setattr("platterpus.ui.main_window_drive.DriveSetupDialog", build)
    monkeypatch.setattr(window._drive_picker, "current_device", lambda: "/dev/sr0")
    return made


def test_with_an_audio_cd_in_set_up_drive_opens_by_itself_as_a_review(
    window: Any, monkeypatch: pytest.MonkeyPatch, review_dialogs: list[_ReviewDialog]
) -> None:
    _measure(window)
    monkeypatch.setattr("platterpus.__version__", "9.9.9")

    assert not window._maybe_start_drive_review("/dev/sr0", 0), "not without a CD"
    assert window._maybe_start_drive_review("/dev/sr0", 14)
    dialog = review_dialogs[-1]
    assert dialog.opened, "the automatic opening must not block (open, not exec)"
    assert any("→ 9.9.9" in r for r in dialog.kwargs["review_reasons"])
    assert window._drive_setup_dialog is dialog
    # Closed before it finished: postponed, and not offered again this start.
    dialog.close_it()
    assert window._drive_setup_dialog is None
    assert not window._maybe_start_drive_review("/dev/sr0", 14)
    assert len(review_dialogs) == 1


def test_no_review_starts_while_a_rip_runs_or_after_later(
    window: Any, monkeypatch: pytest.MonkeyPatch, review_dialogs: list[_ReviewDialog]
) -> None:
    _measure(window)
    monkeypatch.setattr("platterpus.__version__", "9.9.9")
    window._rip_thread = object()
    try:
        assert not window._maybe_start_drive_review("/dev/sr0", 14)
    finally:
        window._rip_thread = None
    window._config.test_script_autorun = True
    try:
        assert not window._maybe_start_drive_review("/dev/sr0", 14)
    finally:
        window._config.test_script_autorun = False
    window._postpone_drive_review()
    assert not window._maybe_start_drive_review("/dev/sr0", 14)
    assert review_dialogs == []


def test_a_current_drive_opens_nothing(
    window: Any, review_dialogs: list[_ReviewDialog]
) -> None:
    _measure(window)
    assert not window._maybe_start_drive_review("/dev/sr0", 14)
    assert review_dialogs == []


# --- The review itself ------------------------------------------------------------------


def test_the_review_keeps_the_saved_offset_and_makes_the_drive_current(
    window: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # A first setup whose offset was MEASURED on a disc: the ledger would let a
    # second search of the same source replace it (`reconcile_offset`), which is
    # exactly what a review must not do.
    window._record_drive_fact(
        _PIONEER, source=OffsetSource.OFFSET_FIND, cache_defeat=True
    )
    window._record_drive_fact(
        _PIONEER, offset_value=667, source=OffsetSource.OFFSET_FIND, disc_id="0aaa"
    )
    window._stamp_measurements(_PIONEER)
    monkeypatch.setattr(dep_manager, "_LATEST_REPORT", _report(_BANNER_37))
    reasons = window._drive_review_reasons_now()
    assert reasons
    window._begin_drive_review(reasons)
    result = DriveSetupResult(
        offset=6,
        can_defeat_cache=False,
        declarations=DriveDeclarations(lock_supported=True, lock_state=True),
        disc_accuraterip_id="00123abc",
    )
    window._on_detection_recorded(result)
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile.offset.value == 667, "a review never replaces the saved offset"
    assert profile.measured_with.ripper == _BANNER_36, "not stamped until it completes"

    with caplog.at_level("INFO"):
        window._on_drive_review_completed(result)
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile.measured_with.ripper == _BANNER_37
    review = profile.last_review
    assert review is not None and review.because == reasons
    by_part = {item.part: item.outcome for item in review.items}
    assert by_part["cache"] == "changed"
    assert by_part["declarations"] == "new"
    assert window._selected_drive_staleness()[1].state == drive_setup_stamp.CURRENT
    assert any("drive review:" in r.getMessage() for r in caplog.records)
    assert window._drive_review_note_label.text().startswith("✓ Drive review done")


def test_the_reviews_time_is_the_persons_in_the_window_and_utc_in_the_log(
    window: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """TASKS R514. The log is a record, compared with other logs; the window is read by
    one person beside their own clock."""
    _measure(window)
    monkeypatch.setattr("platterpus.__version__", "9.9.9")
    window._begin_drive_review(window._drive_review_reasons_now())
    monkeypatch.setattr(window, "_now_iso", lambda: "2027-01-08T12:05:09+00:00")
    monkeypatch.setattr(local_time, "_system", lambda: QLocale("en_US"))
    shown: list[str] = []
    dialog = SimpleNamespace(show_offset_outcome=shown.append)
    monkeypatch.setattr(window, "_drive_setup_dialog", dialog)

    with caplog.at_level("INFO"):
        window._on_drive_review_completed(DriveSetupResult())

    logged = [
        r.getMessage() for r in caplog.records if "Drive review of" in r.getMessage()
    ]
    assert len(logged) == 1 and "Drive review of 2027-01-08 12:05 UTC, " in logged[0]
    when = local_time.day_and_clock("2027-01-08T12:05:09+00:00")
    assert re.fullmatch(r"\w{3} Jan \d, 2027, \d{1,2}:\d\d [AP]M", when)
    assert len(shown) == 1 and shown[0].startswith(f"Drive review of {when}, ")
    # About's Drive line, in the same window, has the day alone.
    drive_line = dict(window._setup_standing_rows())["Drive"]
    day = local_time.day("2027-01-08T12:05:09+00:00")
    assert f"last drive review ran on {day}." in drive_line, drive_line


def test_a_rip_on_a_stale_drive_records_it_in_its_report(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _measure(window)
    assert window._drive_setup_report_block()["measured_with_older_setup"] is False
    monkeypatch.setattr(drive_setup_stamp, "kernel_release", lambda: "6.18.1")
    block = window._drive_setup_report_block()
    assert block["state"] == drive_setup_stamp.STALE
    assert block["measured_with_older_setup"] is True
    assert block["changes"][0]["what"] == "the Linux kernel"


# --- Set up drive in review mode ---------------------------------------------------------


@pytest.fixture()
def dialogs(qapp: QApplication) -> Generator[Callable[..., DriveSetupDialog]]:
    made: list[DriveSetupDialog] = []

    def factory(backend: Any, **kwargs: Any) -> DriveSetupDialog:
        dialog = DriveSetupDialog(backend, "/dev/sr0", **kwargs)
        made.append(dialog)
        return dialog

    yield factory
    for dialog in made:
        dialog.reject()
        dialog.deleteLater()


def test_a_review_re_measures_everything_and_reports_once(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any
) -> None:
    backend = _FinderBackend()
    dialog = dialogs(
        backend,
        cache_verdict="measured",
        audio_disc_present=True,
        offset_saved=True,
        declarations_saved=True,
        review_reasons=("Platterpus 0.7.132 → 0.7.133",),
    )
    reviewed: list[DriveSetupResult] = []
    dialog.review_completed.connect(reviewed.append)
    assert "older setup" in dialog._auto_check_decision().message
    dialog.show()
    assert process_until(lambda: bool(reviewed), timeout=5.0)
    # The cache and the offset re-measured though both were saved.
    assert backend.devices == ["/dev/sr0"] and backend.searched == ["/dev/sr0"]
    assert process_until(lambda: dialog._thread is None, timeout=5.0)
    assert len(reviewed) == 1


@pytest.mark.parametrize("button", ["offset", "detect"])
def test_a_pressed_run_during_a_review_measures_everything_and_ends_it(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any, button: str
) -> None:
    """The owner, 2026-12-12: set up the drive on `.38`, and it still said "older
    setup". With no disc in at opening the automatic review never starts, so the
    press is the only run; it must re-measure what a review does and end it."""
    backend = _FinderBackend()
    dialog = dialogs(
        backend,
        cache_verdict="measured",
        audio_disc_present=False,
        offset_saved=True,
        declarations_saved=True,
        review_reasons=("cyanrip .37 → .38",),
    )
    reviewed: list[DriveSetupResult] = []
    dialog.review_completed.connect(reviewed.append)
    dialog.show()
    assert dialog._thread is None, "no disc at opening: the automatic run waits"
    if button == "offset":
        dialog._on_offset_clicked()
    else:
        dialog._on_detect_clicked()
    assert process_until(lambda: bool(reviewed), timeout=5.0)
    # Both re-measured, whichever button was pressed.
    assert backend.devices == ["/dev/sr0"] and backend.searched == ["/dev/sr0"]
    assert process_until(lambda: dialog._thread is None, timeout=5.0)
    assert len(reviewed) == 1


def test_a_stopped_review_reports_nothing(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any, tmp_path: Any
) -> None:
    backend = _SlowProbeBackend(tmp_path / "pid")
    dialog = dialogs(
        backend,
        cache_verdict="measured",
        audio_disc_present=True,
        review_reasons=("the Linux kernel 6.17 → 6.18",),
    )
    reviewed: list[DriveSetupResult] = []
    dialog.review_completed.connect(reviewed.append)
    dialog.show()
    assert process_until(lambda: (tmp_path / "pid").exists(), timeout=10.0)
    dialog._on_skip_clicked()
    assert process_until(lambda: dialog._thread is None, timeout=10.0)
    assert reviewed == [], "a stopped review must leave the drive stale"


def test_a_plain_opening_is_not_a_review(
    dialogs: Callable[..., DriveSetupDialog], process_until: Any
) -> None:
    backend = _CacheBackend(verdict=True)
    dialog = dialogs(backend, cache_verdict="not_measured", audio_disc_present=True)
    reviewed: list[DriveSetupResult] = []
    dialog.review_completed.connect(reviewed.append)
    dialog.show()
    assert process_until(lambda: backend.devices == ["/dev/sr0"], timeout=5.0)
    assert process_until(lambda: dialog._thread is None, timeout=5.0)
    assert reviewed == []


# --- R386: the review note is readable in the status area ----------------------------


def test_the_review_note_is_not_clipped_at_the_owners_window_width(
    window: Any, qapp: QApplication
) -> None:
    """REGRESSION (R386, the owner's screenshot of 0.7.138): at a window about
    996 px wide, with the dependency sentence on the status bar, the note
    "✓ Drive review done …" wrapped into a column about 150 px wide beside its
    Dismiss button, and the status bar's height cut its first and last lines."""
    import time

    window.resize(996, 700)
    window.show()
    window._show_dependency_status(
        "Dependency check finished: ✓ All required tools present. Optional not "
        "installed: MusicBrainz Picard (Flatpak)."
    )
    window._show_drive_review_note(
        "✓ Drive review done (2 the same or new, 1 changed). It is saved with the "
        "drive's profile and in the log; Set up drive shows each part.",
        offer_recheck=False,
    )
    for _ in range(30):
        qapp.processEvents()
        time.sleep(0.005)
    label = window._drive_review_note_label
    assert label is not None and label.isVisible()
    assert window.width() <= 1000, "the premise: the owner's window width"
    need = label.heightForWidth(label.width())
    assert label.height() >= need, (
        f"the note has {label.height()} px of the {need} px its text needs at "
        f"{label.width()} px wide"
    )
    # Readable, not a column: at most two lines at this width.
    line = label.fontMetrics().lineSpacing()
    assert need <= 2 * line + 2, f"the note wraps to {need // line} lines"
    # Every line of it inside the status bar, none under the window's edge.
    bar = window.statusBar()
    top = label.mapTo(bar, label.rect().topLeft()).y()
    assert top >= 0 and top + need <= bar.height(), (top, need, bar.height())
    window.hide()
