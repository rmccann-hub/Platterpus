"""TASKS R355: every rip's log in a test run's bundle, and a count that says so.

The Full acceptance run of 2026-12-13 made about eighty rip folders; the
session's album-folder scan kept the newest forty (the app log: *"the
album-folder scan found 80 rip folder(s) and the cap of 40 kept the newest
40"*), so its bundle carried half the run's rip logs. Three changes, each held
here: the scan's cap is the records' (400); every folder's logs go into the
archive before any report, so the reports cannot spend the budget the logs need;
and the bundle's RIPLOGS.txt sets the rips the run made, by its own record,
against the logs it carries.
"""

from __future__ import annotations

import os
import tarfile
from dataclasses import dataclass
from pathlib import Path

import pytest

from platterpus import evidence_bundle, rip_log_tally
from platterpus.evidence_bundle import BundleEntry, build_bundle
from platterpus.rip_log_tally import RipCount, rips_made, tally_text
from platterpus.test_session import (
    ALBUM_FOLDER_LIMIT,
    finish_session,
    plan_session,
    prepare_session,
    session_album_dirs,
)
from platterpus.uiscript.report import Outcome


def _rip(root: Path, name: str, *, mtime: float) -> Path:
    """An app rip's folder: its report (the marker) and its logs."""
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    report = folder / f"{name}.platterpus.json"
    report.write_text('{"r": 1}', encoding="utf-8")
    os.utime(report, (mtime, mtime))
    (folder / f"{name}.log").write_text(f"log of {name}\n", encoding="utf-8")
    return folder


def _names(archive: Path) -> list[str]:
    with tarfile.open(archive) as tar:
        return tar.getnames()


def _text(archive: Path, name: str) -> str:
    with tarfile.open(archive) as tar:
        member = tar.extractfile(name)
        assert member is not None, name
        return member.read().decode("utf-8")


# --- the scan keeps a whole Full run's rip folders ------------------------------


def test_the_scan_keeps_more_than_forty_rip_folders(tmp_path: Path) -> None:
    """The regression: eighty rip folders, all kept (the cap was 40)."""
    for index in range(80):
        _rip(tmp_path / "out", f"Album {index:02}", mtime=3_000.0 + index)
    found = session_album_dirs([tmp_path / "out"], since=2_000.0)
    assert len(found) == 80
    assert found.dropped == 0
    assert ALBUM_FOLDER_LIMIT >= 400, "a Full run makes well over a hundred rips"


# --- logs before reports, so the reports cannot crowd them out ------------------


def test_every_folders_log_goes_in_before_any_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three folders, each a 30-byte log and a 1,500-byte report, against a
    budget of 3,089 bytes. Walked folder by folder (the old order), the first
    two logs and reports spend 3,060 and the third folder's log no longer fits;
    logs first, all three logs go in and reports are what the budget refuses.
    THE SIZES ARE THE TEST: a budget with more headroom lets the third log slip
    into the space a refused report left, and passes on the old order too."""
    monkeypatch.setattr(evidence_bundle, "MAX_TOTAL_BYTES", 3_089)
    albums: list[Path] = []
    for index in range(3):
        folder = tmp_path / "out" / f"Album{index}"
        folder.mkdir(parents=True)
        (folder / "rip.log").write_text("L" * 30, encoding="utf-8")
        (folder / "rip.platterpus.json").write_text("J" * 1_500, encoding="utf-8")
        albums.append(folder)
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    result = build_bundle(
        dest_dir=tmp_path / "dest",
        stamp="20261214T000000Z",
        app_version="0.0.0",
        outcome="acceptance test session",
        album_dirs=albums,
        log_dir=log_dir,
        drive_report="",
    )
    assert result.ok, result.error
    names = _names(result.path)
    logs = [n for n in names if n.endswith("rip.log")]
    assert len(logs) == 3, f"a rip's log was crowded out by reports: {names}"
    refused = [e.name for e in result.skipped if "budget" in e.reason]
    assert refused, "floor: the budget must have bitten, or order was not tested"
    assert all(name.endswith(".json") for name in refused), refused


def test_a_run_bundle_has_the_larger_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file the report bundle's budget refuses fits a test run's bundle."""
    monkeypatch.setattr(evidence_bundle, "MAX_TOTAL_BYTES", 1_000)
    monkeypatch.setattr(evidence_bundle, "MAX_RUN_TOTAL_BYTES", 100_000)
    folder = tmp_path / "out" / "Album"
    folder.mkdir(parents=True)
    (folder / "rip.platterpus.json").write_text("J" * 5_000, encoding="utf-8")
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    common = {
        "stamp": "20261214T000000Z",
        "app_version": "0.0.0",
        "outcome": "x",
        "album_dirs": [folder],
        "log_dir": log_dir,
        "drive_report": "",
    }
    small = build_bundle(dest_dir=tmp_path / "a", **common)  # type: ignore[arg-type]  # kwargs dict
    large = build_bundle(dest_dir=tmp_path / "b", run_bundle=True, **common)  # type: ignore[arg-type]  # kwargs dict
    assert not any(n.endswith(".json") and "album" in n for n in _names(small.path))
    assert any(n.endswith("rip.platterpus.json") for n in _names(large.path))
    assert "100000 B across" in _text(large.path, "MANIFEST.txt")


# --- the run's own count of its rips --------------------------------------------


@dataclass
class _Step:
    source: str
    outcome: Outcome
    detail: str = ""


def test_rips_are_counted_from_the_runs_own_record() -> None:
    steps = [
        _Step("rip", Outcome.PASS),
        _Step("rip", Outcome.FAIL, "no disc identified"),  # Start never pressed
        _Step("[repeat2] rip", Outcome.PASS),
        _Step("cyanrip -N -d (device) -l 3 -D dcthree", Outcome.INFO, "argv: x"),
        _Step("cyanrip -N -d (device) -l 3 -D dcthree", Outcome.INFO, "argv: x"),
        _Step("cyanrip -N -d (device) -l 5 -D dcfive", Outcome.FAIL, "argv: y"),
        # Refused by the sanitiser: ran nothing, so no argv.
        _Step("cyanrip -d (device) -l 5 -D refused", Outcome.FAIL, "refusing"),
        # A probe writes no rip folder.
        _Step("cyanrip -N -d (device) -I -D probe", Outcome.INFO, "argv: z"),
        _Step("wait-for-rip 600", Outcome.PASS),
    ]
    count = rips_made(steps)
    assert count == RipCount(app_rips=2, cyanrip_rips=3, cyanrip_folders=2)
    assert count.total == 5 and count.folders == 4
    assert rips_made([object(), _Step("", Outcome.PASS)]) == RipCount()


def _entry(name: str, included: bool = True) -> BundleEntry:
    return BundleEntry(name, name, included, "")


def test_the_tally_names_a_folder_carried_without_its_log() -> None:
    folders = [Path("/rips/One"), Path("/rips/Two")]
    entries = [
        _entry("album/One/One.log"),
        _entry("album/One/One.platterpus.json"),
        _entry("album/Two/Two.log", included=False),
        _entry("album/Two/Two.cue"),
    ]
    text = tally_text(entries, folders, RipCount(2, 0, 0), dropped_by_scan=1)
    assert "carried here with their log: 1." in text
    assert "/rips/Two" in text and "WITHOUT a log" in text
    assert "SHORT BY 1" in text
    assert "(1 more dropped by the scan's cap)" in text
    whole = tally_text(
        [_entry("album/One/One.log"), _entry("album/Two/Two.log")],
        folders,
        RipCount(1, 1, 1),
    )
    assert "Every rip folder the run's record names has its log here" in whole
    assert "NOT DETERMINED" in tally_text(entries, folders, None)


def test_the_tally_never_raises_on_odd_input() -> None:
    text = tally_text([object(), None], [Path("/x")], RipCount())  # type: ignore[list-item]  # junk on purpose
    assert text.startswith("RIP LOGS IN THIS BUNDLE")


def test_the_session_bundle_carries_the_count(tmp_path: Path) -> None:
    """End to end through finish_session: the fact and RIPLOGS.txt."""
    for index in range(3):
        _rip(tmp_path / "out", f"Album {index}", mtime=3_000.0 + index)
    layout = plan_session(home=tmp_path / "home", stamp="20261214T000000Z")
    prepare_session(layout)
    result = finish_session(
        layout,
        sources=[],
        album_dirs=session_album_dirs([tmp_path / "out"], since=2_000.0),
        rips_made=RipCount(3, 0, 0),
    )
    assert result.ok and result.path is not None, result.error
    record = _text(result.path, rip_log_tally.RECORD_NAME)
    assert "Rip folders this session's scan found: 3." in record
    assert "carried here with their log: 3." in record
    assert "Every rip folder the run's record names has its log here" in record
    assert "3 rip(s): 3 app rip(s)" in _text(result.path, "MANIFEST.txt")
