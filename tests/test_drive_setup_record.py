# SPDX-License-Identifier: GPL-3.0-only
"""KDD-53, TASKS R404: drive setup keeps the drive's raw answers, and says where.

The audit of 2026-12-21 found the setup probe's ``--diagnostics`` record (the
drive's INQUIRY, MODE SENSE page 2Ah and GET CONFIGURATION replies) read from a
temporary folder and deleted, so a stranger's drive taught us only our readings.
Each link is held here through the real code: the probe keeps the record, the
logs folder keeps the newest three per drive, the drive report names it, every
report bundle carries it through the bundle's redaction, and an acceptance
session's bundle names it. No drive is attached: the ripper is a stand-in that
writes a record (its INQUIRY bytes copied from the rig's filed round 40 report).
"""

from __future__ import annotations

import json
import tarfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_drive_declarations import _OUTPUT, _fake_capture, _record

from platterpus import drive_report, drive_setup_record, paths
from platterpus.adapters import drive_declarations_probe
from platterpus.drive_profiles import DriveProfile
from platterpus.evidence_bundle import build_bundle
from platterpus.test_session import plan_session, session_sources

_FORK_TAG = "platterpus-fork 1280aa4"
#: The first 32 bytes of the BDR-209D's INQUIRY reply, as the round 40 run's
#: record holds them: vendor "PIONEER ", product "BD-RW   BDR-209D".
_INQUIRY_HEX = (
    "058005325B00000050494F4E4545522042442D52572020204244522D32303944"
    "312E35312031382F30352F3038"
)
_KEY = "pioneerbdrwbdr209d"


def _record_with_inquiry(home: str = "") -> dict[str, Any]:
    record: dict[str, Any] = _record(0x03)
    record["drive_declared"]["inquiry"] = {"bytes": _INQUIRY_HEX, "answered": True}
    if home:
        record["invocation"] = {"argv": [f"{home}/.local/bin/cyanrip", "-I"]}
    return record


def _kept(folder: Path) -> list[Path]:
    return sorted(folder.glob("drivesetup*.json"))


def test_the_probe_keeps_the_drives_raw_answers_beside_the_app_log(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Regression: the record went with the probe's temporary folder. It is now
    copied, byte for byte, into the logs folder under the drive's own name."""
    logs = tmp_path / "logs"
    monkeypatch.setattr(paths, "LOG_DIR", logs)
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        drive_declarations_probe,
        "run_capture",
        _fake_capture(calls, output=_OUTPUT, record=_record_with_inquiry()),
    )

    reading = drive_declarations_probe.probe("cyanrip", "/dev/sr0", _FORK_TAG)

    assert reading.declarations is not None
    assert not calls[0]["cwd"].exists(), "the temporary folder was left behind"
    [kept] = _kept(logs)
    assert kept.name.startswith(f"drivesetup{_KEY}")
    assert kept.read_text() == json.dumps(_record_with_inquiry())


def test_a_record_with_no_inquiry_is_kept_under_the_device(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A record that names no drive is still kept, as output we did not expect,
    under the device it came from; never dropped."""
    monkeypatch.setattr(paths, "LOG_DIR", tmp_path)
    monkeypatch.setattr(
        drive_declarations_probe,
        "run_capture",
        _fake_capture([], output=_OUTPUT, record={"not": "what cyanrip writes"}),
    )
    drive_declarations_probe.probe("cyanrip", "/dev/sr1", _FORK_TAG)
    [kept] = _kept(tmp_path)
    assert kept.name.startswith("drivesetupunidentifieddevsr1"), kept.name


def test_each_drive_keeps_its_newest_three(tmp_path: Path) -> None:
    """Bounded per drive: a fourth setup removes the oldest of that drive only.
    The second drive's name is the first's plus a digit, so a prefix match would
    have taken its record too."""
    source = tmp_path / "record.json"
    source.write_text("{}")
    folder = tmp_path / "logs"
    for hour in range(4):
        when = datetime(2026, 12, 21, hour, tzinfo=UTC)
        kept = drive_setup_record.keep(
            source, drive="ACME CD1", folder=folder, when=when
        )
        assert kept.path is not None, kept.note
    other = drive_setup_record.keep(
        source,
        drive="ACME CD12",
        folder=folder,
        when=datetime(2026, 12, 20, tzinfo=UTC),
    )

    assert kept.pruned == ("drivesetupacmecd120261221t000000z.json",)
    by_drive = drive_setup_record.kept_by_drive(folder)
    assert by_drive["acmecd1"] == [
        "drivesetupacmecd120261221t030000z.json",
        "drivesetupacmecd120261221t020000z.json",
        "drivesetupacmecd120261221t010000z.json",
    ]
    assert other.path is not None and by_drive["acmecd12"] == [other.path.name]


def test_the_drive_report_names_the_record_and_where_never_a_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Report this drive, --doctor and every bundle carry the same report: it
    names the kept record and the menu that opens its folder, not the folder's
    path, which holds the user's home."""
    monkeypatch.setattr(paths, "LOG_DIR", tmp_path / "logs")
    source = tmp_path / "record.json"
    source.write_text("{}")
    drive_setup_record.keep(
        source, drive="PIONEER BD-RW   BDR-209D", folder=paths.LOG_DIR
    )
    profile = DriveProfile(fingerprint="f", vendor="PIONEER", model="BD-RW  BDR-209D")
    other = DriveProfile(fingerprint="g", vendor="TSSTcorp", model="CDDVDW SH-224DB")

    text = drive_report.render(
        [profile, other], app_version="9", kept=drive_setup_record.kept_in_logs()
    )

    [kept] = _kept(paths.LOG_DIR)
    assert f"Raw setup record: {kept.name}, the only one kept" in text, text
    assert "Help → Report a problem → Open logs folder" in text, text
    assert str(tmp_path) not in text
    assert "Raw setup record: none kept" in text  # the other drive has none
    # Not looked up: nothing said either way.
    assert "Raw setup record" not in drive_report.render([profile], app_version="9")


def test_every_report_bundle_carries_the_record_through_its_redaction(
    tmp_path: Path,
) -> None:
    """The report bundle sweeps the logs folder's `.json` files; the kept record
    is one, and like every member its home folder is replaced before it leaves."""
    logs = tmp_path / "logs"
    source = tmp_path / "record.json"
    source.write_text(json.dumps(_record_with_inquiry(home="/home/someone")))
    kept = drive_setup_record.keep(source, drive="PIONEER BD-RW BDR-209D", folder=logs)
    assert kept.path is not None

    result = build_bundle(
        dest_dir=tmp_path / "out",
        stamp="20261221T000000Z",
        app_version="9",
        outcome="failed",
        log_dir=logs,
        homes=["/home/someone"],
        hosts=[],
        drive_report="the given report\n",
    )

    assert result.path is not None, result.error
    member = f"applog/{kept.path.name}"
    assert [e.included for e in result.entries if e.name == member] == [True]
    with tarfile.open(result.path, "r:gz") as tar:
        handle = tar.extractfile(member)
        assert handle is not None
        text = handle.read().decode("utf-8")
    assert "/home/someone" not in text
    assert "~/.local/bin/cyanrip" in text
    assert _INQUIRY_HEX in text  # the drive's own answers travel as given


def test_an_acceptance_session_names_the_kept_records(tmp_path: Path) -> None:
    """The acceptance session collects only what it names, so it names these."""
    logs = tmp_path / "logs"
    source = tmp_path / "record.json"
    source.write_text("{}")
    kept = drive_setup_record.keep(source, drive="PIONEER BD-RW BDR-209D", folder=logs)
    layout = plan_session(output=tmp_path, stamp="20261221T000000Z")

    sources = session_sources(layout, log_path=logs / "log.txt")

    assert kept.path in sources


@settings(max_examples=200, deadline=None)
@given(
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.text(max_size=80),
        lambda inner: (
            st.lists(inner, max_size=4)
            | st.dictionaries(
                st.sampled_from(["drive_declared", "inquiry", "bytes", "x"]),
                inner,
                max_size=4,
            )
        ),
        max_leaves=12,
    )
)
def test_reading_the_drives_name_from_a_record_never_raises(record: object) -> None:
    """The record is cyanrip's output, so its reader never raises (CLAUDE.md)."""
    assert isinstance(drive_setup_record.inquiry_name(record), str)


def test_the_drives_name_is_read_from_its_inquiry_reply() -> None:
    assert drive_setup_record.inquiry_name(_record_with_inquiry()) == (
        "PIONEER BD-RW BDR-209D"
    )
    assert drive_setup_record.drive_key("PIONEER BD-RW  BDR-209D") == _KEY
