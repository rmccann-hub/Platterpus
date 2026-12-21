"""TASKS R137 parts 2 and 3: the drive report in ``--doctor``, in every bundle,
and copied by Help → *Report this drive*.

One text, three places (`drive_report`): these tests hold that each place carries
the same report, that it names what drive setup saved and nothing that would
identify the machine (serial, WWN, the fingerprint that can carry them), and that
an absent fact reads as "not read", never "no".
"""

from __future__ import annotations

import tarfile
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication
from test_preflight import _ctx
from test_ui_main_window import _PIONEER, _make_window, _pin_pioneer

from platterpus import __version__, drive_report, drive_setup_record, preflight
from platterpus.config import Config
from platterpus.drive_declarations import DriveDeclarations
from platterpus.drive_profile_store import DriveProfileStore
from platterpus.drive_profiles import (
    Confidence,
    DriveProfile,
    OffsetRecord,
    OffsetSource,
    compute_fingerprint,
)
from platterpus.evidence_bundle import build_bundle
from platterpus.preflight import Status

_SERIAL = "SN0123456789XYZ"
_WWN = "0x5000c500deadbeef"


def _profile(*, declared: DriveDeclarations | None = None) -> DriveProfile:
    return DriveProfile(
        fingerprint=compute_fingerprint("PIONEER", "BDR-209D", _SERIAL, _WWN),
        vendor="PIONEER",
        model="BD-RW  BDR-209D",
        release="1.10",
        serial=_SERIAL,
        wwn=_WWN,
        offset=OffsetRecord(
            667,
            OffsetSource.CONFIRMED,
            Confidence.HIGH,
            "2026-12-01T10:00:00+00:00",
            disc_id="0012abcd-00aa00aa-aabbccdd",
            confirmed_by_disc="0034ef01-00bb00bb-ccddeeff",
        ),
        cache_defeat=True,
        cache_defeat_release="1.10",
        cache_defeat_probe="cd-paranoia -A",
        cache_defeat_at="2026-12-01T10:05:00+00:00",
        last_seen_device="/dev/sr0",
        declared=declared,
    )


_DECLARED = DriveDeclarations(
    read_at="2026-12-03T02:24:14+00:00",
    probe="cyanrip -I --read-vendor-settings",
    accurate_stream="declared_supported",
    accurate_stream_reason="capabilities page, not measured",
    c2="not_declared",
    max_read_kb=7056,
    current_read_kb=2470,
    lock_supported=True,
    lock_state=False,
    pureread="master",
)


def test_the_report_names_what_setup_saved_and_nothing_identifying() -> None:
    text = drive_report.render([_profile(declared=_DECLARED)], app_version="9.9.9")
    for fact in (
        "Platterpus 9.9.9 drive report",
        "PIONEER BD-RW  BDR-209D, firmware 1.10 (last seen as /dev/sr0)",
        "Read offset: +667 samples",
        "confirmed by disc 0034ef01-00bb00bb-ccddeeff",
        "measured with cd-paranoia -A on 2026-12-01 10:05 UTC, firmware 1.10",
        "Declarations (cyanrip -I --read-vendor-settings, read 2026-12-03 02:24 UTC)",
        "Accurate stream: declared supported (capabilities page, not measured)",
        "C2 error pointers: not declared on the capabilities page",
        "Read-speed cap: 40.0x, current 14.0x (page 2Ah)",
        "Tray lock: can lock yes, locked now no (page 2Ah byte 6)",
        "PureRead: master",
    ):
        assert fact in text, fact
    assert _SERIAL not in text and _WWN.removeprefix("0x") not in text
    assert "wwn:" not in text and "sn:" not in text


def test_a_drive_with_nothing_read_says_not_read() -> None:
    bare = DriveProfile(fingerprint="vm:x", vendor="ACME", model="CD1")
    text = drive_report.render([bare], app_version="1")
    assert "Read offset: none saved" in text
    assert "Audio cache: not measured" in text
    assert "Declarations: not read yet" in text
    unread = drive_report.declaration_lines(DriveDeclarations())
    assert (
        "Tray lock: can lock not read, locked now not read (page 2Ah byte 6)" in unread
    )
    assert "Read-speed cap: not read" in unread
    assert (
        drive_report.render([], app_version="1").count(drive_report.NOTHING_SAVED) == 1
    )


def test_the_report_is_deterministic() -> None:
    profiles = [_profile(declared=_DECLARED)]
    assert drive_report.render(profiles, app_version="1") == drive_report.render(
        profiles, app_version="1"
    )


# --- --doctor ----------------------------------------------------------------


def test_doctor_carries_the_report_and_always_shows_it() -> None:
    ok = drive_report.check_drive_report(
        app_version="1", profiles=[_profile(declared=_DECLARED)]
    )
    assert ok.status is Status.OK and ok.always_show_detail
    assert "Tray lock" in preflight.format_details([ok]), (
        "an OK row's detail must still reach the terminal: the report is the point"
    )
    none = drive_report.check_drive_report(app_version="1", profiles=[_profile()])
    assert none.status is Status.WARN and "Set up drive" in none.hint


def test_run_preflight_emits_the_drive_report_row(tmp_path: Path) -> None:
    results = preflight.run_preflight(
        _ctx(cfg=Config(output_dir=str(tmp_path))), network=False
    )
    rows = [r for r in results if r.name == "Drive report"]
    assert len(rows) == 1 and rows[0].always_show_detail


# --- Every bundle ------------------------------------------------------------


def _member(archive: Path, name: str) -> str:
    with tarfile.open(archive, "r:gz") as tar:
        handle = tar.extractfile(name)
        assert handle is not None
        return handle.read().decode("utf-8")


def test_every_bundle_carries_the_saved_drive_report(tmp_path: Path) -> None:
    store = DriveProfileStore.load()  # the suite's redirected profiles file
    store.upsert(_profile(declared=_DECLARED))
    store.save()
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "log.txt").write_text("app log\n")
    result = build_bundle(
        dest_dir=tmp_path / "out",
        stamp="20261203T000000Z",
        app_version="9.9.9",
        outcome="success",
        log_dir=logs,
    )
    assert result.path is not None
    text = _member(result.path, drive_report.REPORT_FILE_NAME)
    assert text == drive_report.saved_report("9.9.9")
    assert "Tray lock: can lock yes" in text


def test_a_bundle_takes_the_report_it_is_given(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    result = build_bundle(
        dest_dir=tmp_path / "out",
        stamp="20261203T000000Z",
        app_version="1",
        outcome="failed",
        log_dir=logs,
        drive_report="the given report\n",
    )
    assert result.path is not None
    assert _member(result.path, drive_report.REPORT_FILE_NAME) == "the given report\n"


# --- Report this drive -------------------------------------------------------


@pytest.fixture()
def window(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> Generator[Any]:
    made = _make_window(qapp)
    _pin_pioneer(made, monkeypatch)
    yield made
    stop_window_threads(made)
    made.deleteLater()


def test_report_this_drive_copies_the_same_report_and_sends_nothing(
    window: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from platterpus import paths
    from platterpus.ui.drive_report_dialog import DriveReportDialog

    monkeypatch.setattr(paths, "LOG_DIR", tmp_path)  # no drive-speed history here
    window._record_drive_fact(_PIONEER, declarations=_DECLARED)

    window._on_report_this_drive()

    copied = QGuiApplication.clipboard().text()
    # With drive setup's kept raw records (KDD-53, R404): none here, said so.
    expected = drive_report.render(
        window._drive_profiles.all(),
        app_version=__version__,
        kept=drive_setup_record.kept_in_logs(),
    )
    assert "Raw setup record: none kept" in expected
    # The report as --doctor and every bundle give it, then (TASKS R315) the
    # drive-speed history it charts, which says when there is none.
    assert copied.startswith(expected)
    assert "Tray lock" in copied
    assert "READ-SPEED CAP, PROBE BY PROBE" in copied
    assert "No probe of the drive's read-speed cap has been recorded yet" in copied
    shown = window._single_windows["drive report"]
    try:
        assert isinstance(shown, DriveReportDialog)
        said = shown._intro.text()
        assert said.startswith("✓") and "Nothing has been sent" in said
        assert shown.text() == copied
    finally:
        shown.close()


def _report_a_problem_menu(window: Any) -> Any:
    """Help → Report a problem, the submenu the ways to send us information
    moved into with the menu bar's redesign (TASKS R348)."""
    help_menu = next(
        a.menu() for a in window.menuBar().actions() if a.text() == "&Help"
    )
    return next(
        a.menu() for a in help_menu.actions() if a.text() == "Report a &problem"
    )


def test_the_help_menu_offers_report_this_drive(window: Any) -> None:
    labels = [a.text() for a in _report_a_problem_menu(window).actions()]
    # No ellipsis: it copies at once (R262). The window it opens since R315 shows
    # what was copied; nothing is left to finish in it.
    assert "&Report this drive" in labels
    assert not any(label.startswith("&Report this drive…") for label in labels)


def test_the_ways_to_send_us_information_are_one_group(window: Any) -> None:
    """TASKS R262 (the owner, 2026-12-04): the logs folder, Copy diagnostics and
    Report this drive sit together, and nothing else is in that group. From TASKS
    R348 (the owner's approved menu bar, 2026-12-12) the group is its own
    submenu, Help → Report a problem, in the order the owner wrote it; R270's
    "the folder leads" was for the flat Help menu it replaced."""
    labels = [
        "---" if a.isSeparator() else a.text()
        for a in _report_a_problem_menu(window).actions()
    ]
    assert labels == [
        "Copy &diagnostics",
        "&Report this drive",
        "Open the &folder of files to send",
        "Open &logs folder",
    ], labels
