"""TASKS R363: every record a run's bundle must carry, from one list, accounted for.

The Full acceptance run of 2026-12-14 was started from Run tests, and its bundle
carried no WINDOWS-TO-FRONT.txt: the session's bundle and the script console's
each kept a hand-written list of the records they embed, and only the console's
had it (R361). Both now build from `run_bundle_records` (that both hand the same
records is held on what reaches `build_bundle`, in
`tests/test_ui_acceptance_session.py::test_both_bundle_paths_carry_the_same_records`).
These tests hold the list itself, the accounting each bundle now carries at the
foot of SOURCES.txt (present with its size, present but empty, refused, absent
with why), and the readers behind UNGRADED.txt, end to end through
`finish_session`.
"""

from __future__ import annotations

import os
import tarfile
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from platterpus import run_bundle_records, ungraded_record
from platterpus.evidence_bundle import BundleEntry
from platterpus.run_bundle_records import (
    FILE_RECORDS,
    LATE_RECORDS,
    RECORDS,
    SOURCES_NAME,
    TEXT_RECORDS,
    gather,
    records_section,
)
from platterpus.test_session import finish_session, plan_session, prepare_session
from platterpus.uiscript.report import Outcome, RunReport, StepRecord

_TEXTS = {r.name for r in TEXT_RECORDS}


def _gather(**changes: object) -> run_bundle_records.RunRecords:
    args: dict[str, object] = {
        "report": RunReport(started_at="2026-12-14T22:53:52+00:00", app_version="v"),
        "diagnostics": "diagnostics",
        "components": "{}",
        "settings": "{}",
        "windows_to_front": "R346\nnone\n",
        "log_path": None,
        "config_path": None,
        "run_dir": None,
        "device": "",
    }
    args.update(changes)
    return gather(**args)  # type: ignore[arg-type]  # a test's keyword dict


def test_the_one_list_names_each_record_once_in_three_kinds() -> None:
    names = [r.name for r in RECORDS]
    assert len(names) == len(set(names)), names
    assert RECORDS == TEXT_RECORDS + LATE_RECORDS + FILE_RECORDS
    # Floors: the records R361 and R363 are about are on the list.
    assert {"WINDOWS-TO-FRONT.txt", "DIAGNOSTICS.txt", "SETTINGS.json"} <= _TEXTS
    assert {r.name for r in LATE_RECORDS} == {
        "RIPLOGS.txt",
        ungraded_record.RECORD_NAME,
        "drive-speed-history.svg",  # TASKS R315: the history, drawn
        SOURCES_NAME,
    }


def test_gather_carries_every_text_record_or_names_it_absent_with_why() -> None:
    full = _gather()
    assert set(full.texts) == _TEXTS and not full.absent
    empty = _gather(
        diagnostics="",
        components="",
        settings="",
        windows_to_front="",
        why_absent={"SETTINGS.json": "the run's settings could not be read"},
    )
    assert not empty.texts and set(empty.absent) == _TEXTS
    assert empty.absent["SETTINGS.json"] == "the run's settings could not be read"


def test_gather_reads_the_run_and_says_not_determined_without_one() -> None:
    report = RunReport(started_at="2026-12-14T22:53:52+00:00", app_version="v")
    report.steps = [StepRecord(line_no=7, source="rip", outcome=Outcome.PASS)]
    report.ended_reason = "stopped by the user"
    run = _gather(report=report)
    assert run.rips is not None and run.rips.app_rips == 1
    assert run.ended_reason == "stopped by the user"
    unknown = _gather(report=None)
    assert unknown.rips is None and unknown.ended_reason is None


def _entry(
    name: str, size: int, *, included: bool = True, why: str = ""
) -> BundleEntry:
    return BundleEntry(name, name, included, why, bytes_written=size)


def test_the_accounting_says_present_empty_refused_or_absent_for_each() -> None:
    run = _gather(
        settings="",
        why_absent={"SETTINGS.json": "no window, so no settings to record"},
        log_path=Path("/data/log.txt"),
        config_path=Path("/cfg/config.toml"),
        run_dir=Path("/run"),
    )
    entries = [
        _entry("applog/log.txt", 1_234),
        _entry("scriptrun/transcript.txt", 0),
        _entry("config.toml", 0, included=False, why="excluded: the budget was spent"),
    ]
    late = {"RIPLOGS.txt": "counted\n", ungraded_record.RECORD_NAME: ""}
    text = records_section(entries, run, late, {"report.json": False})
    rows = {
        line.split()[0]: line for line in text.splitlines() if line.startswith("  ")
    }
    assert "present, 11 bytes" in rows["DIAGNOSTICS.txt"]
    assert "ABSENT: no window, so no settings to record" in rows["SETTINGS.json"]
    assert "present as applog/log.txt, 1,234 bytes" in rows["log.txt"]
    assert "present but EMPTY as scriptrun/transcript.txt" in rows["transcript.txt"]
    assert "REFUSED as config.toml: excluded: the budget" in rows["config.toml"]
    assert "not on disk where this run looks for it" in rows["report.json"]
    assert "present but EMPTY" in rows[ungraded_record.RECORD_NAME]
    assert "present: this file" in rows[SOURCES_NAME]
    assert f"meant to carry {len(RECORDS)}:" in text, text
    assert "1 refused by the bundle" in text, text


def _member(archive: Path, name: str) -> str:
    with tarfile.open(archive) as tar:
        member = tar.extractfile(name)
        assert member is not None, (name, tar.getnames())
        return member.read().decode("utf-8")


def test_a_session_bundle_carries_the_accounting_and_what_no_step_graded(
    tmp_path: Path,
) -> None:
    """End to end: the real `finish_session` with records `gather` made. The app
    log's warning inside the run's window and a link reset in the run's kernel
    capture reach UNGRADED.txt, placed against the step that was running; a
    rotation last written before the run is not read; SOURCES.txt ends with the
    accounting."""
    layout = plan_session(output=tmp_path / "home", stamp="20261214T225352Z")
    prepare_session(layout)
    data = tmp_path / "data"
    data.mkdir()
    log_path = data / "log.txt"
    log_path.write_text(
        "2026-12-15 03:07:40,000-0500 WARNING platterpus.workers.rip_worker: "
        "rip stalled: no forward progress\n"
        "2026-12-15 03:07:41,000-0500 INFO platterpus.x: fine\n",
        encoding="utf-8",
    )
    old = data / "log.txt.1"
    old.write_text(
        "2026-12-15 03:07:42,000-0500 WARNING platterpus.old: from a stale file\n",
        encoding="utf-8",
    )
    os.utime(old, (1_000.0, 1_000.0))  # last written in 1970: before the run
    (layout.run_dir / "kernelfullrun.txt").write_text(
        "# problem: none\n2026-12-15T08:07:36+00:00 ata2: hard resetting link\n",
        encoding="utf-8",
    )
    report = SimpleNamespace(
        started_at="2026-12-14T22:53:52+00:00",
        ended_reason="",
        steps=[
            SimpleNamespace(
                line_no=2589,
                source="log --- Y1. Drive speed C: no speed set ---",
                outcome=Outcome.PASS,
                detail="",
                ended_at="2026-12-15T08:05:14+00:00",
            ),
            SimpleNamespace(
                line_no=2598,
                source="cyanrip -N -l 3 -D dsnospeed2",
                outcome=Outcome.PASS,
                detail="argv: x",
                ended_at="2026-12-15T08:09:02+00:00",
            ),
        ],
    )
    records = _gather(
        report=report, log_path=log_path, run_dir=layout.run_dir, settings=""
    )
    result = finish_session(layout, sources=[log_path], records=records)
    assert result.ok and result.path is not None, result.error
    ungraded = _member(result.path, ungraded_record.RECORD_NAME)
    assert "rip stalled: no forward progress" in ungraded, ungraded
    assert "from a stale file" not in ungraded, "a rotation older than the run"
    assert "2026-12-15T08:07:36Z  a link RESET" in ungraded, ungraded
    assert "during L2598" in ungraded and "Y1. Drive speed C" in ungraded, ungraded
    assert "the journal was not read at packing (no drive named)" in ungraded
    sources = _member(result.path, SOURCES_NAME)
    assert sources.startswith("PLATTERPUS ACCEPTANCE SESSION"), sources[:80]
    assert "RECORDS THIS BUNDLE WAS MEANT TO CARRY" in sources, sources
    assert "SETTINGS.json" in sources and "ABSENT" in sources, sources
    riplogs = _member(result.path, "RIPLOGS.txt")
    assert "L2598: cyanrip -D dsnospeed2: no folder of that name" in riplogs, riplogs


def test_a_bundle_with_no_run_still_writes_every_late_record(tmp_path: Path) -> None:
    """A caller with no run (no `records`) gets the late records all the same,
    each saying what it could not know rather than leaving a gap."""
    layout = plan_session(output=tmp_path / "home", stamp="20261214T000000Z")
    prepare_session(layout)
    result = finish_session(layout, sources=[], embedded_text={"DIAGNOSTICS.txt": "d"})
    assert result.ok and result.path is not None, result.error
    with tarfile.open(result.path) as tar:
        names = set(tar.getnames())
    assert {r.name for r in LATE_RECORDS} <= names, sorted(names)
    ungraded = _member(result.path, ungraded_record.RECORD_NAME)
    # Each part, not the opening sentence (which says "not determined" too).
    assert "not determined: the run's report could not be read" in ungraded
    assert "not read: no app log was named" in ungraded, ungraded
    sources = _member(result.path, SOURCES_NAME)
    assert "its caller did not hand it to the bundle" in sources, sources


def test_the_console_bundles_sources_opening_says_how_it_was_packed() -> None:
    run = _gather()
    written = run_bundle_records.late_records(
        [],
        run,
        sources_head=run_bundle_records.script_run_sources_head(Path("/run")),
        album_dirs=[],
        until=datetime(2026, 12, 16, tzinfo=UTC),
    )
    assert set(written) == {r.name for r in LATE_RECORDS}
    assert written[SOURCES_NAME].startswith("PLATTERPUS SCRIPT RUN")
    assert "RECORDS THIS BUNDLE WAS MEANT TO CARRY" in written[SOURCES_NAME]
