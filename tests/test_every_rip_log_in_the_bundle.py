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

import json
import os
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from evidence_paths import evidence
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus import (
    chase_log_tally,
    evidence_bundle,
    overwrite_answers,
    rip_log_tally,
)
from platterpus.chase_record import attempt_block
from platterpus.evidence_bundle import BundleEntry, build_bundle
from platterpus.rip_log_tally import RipCount, rips_made, tally_text
from platterpus.run_bundle_records import gather
from platterpus.test_session import (
    ALBUM_FOLDER_LIMIT,
    finish_session,
    plan_session,
    prepare_session,
    session_album_dirs,
)
from platterpus.uiscript.report import Outcome, RunReport, StepRecord
from platterpus.verified_read_chase import chase_log_section
from platterpus.workers.chase_passes import keep_chase_logs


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
    layout = plan_session(output=tmp_path / "home", stamp="20261214T000000Z")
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


# --- TASKS R363: the shortfall names its rips ------------------------------------
#
# The Full acceptance run of 2026-12-14 said "SHORT BY 2" and nothing else, so
# finding WHICH two rips took a reader the report and the folder list by hand.
# They were L1020 (the overwrite prompt's Cancel: no rip) and L1024 (its
# Replace: into L1015's folder), three steps for one folder.


@dataclass
class _Line:
    line_no: int
    source: str
    outcome: Outcome
    detail: str = ""


_X = "20261214t225352 platterpus-fork-g6366c07"


def _album(line: int, title: str) -> _Line:
    return _Line(line, f"album {title}", Outcome.PASS, f"album title set to {title!r}")


def _cyanrip(line: int, folder: str) -> _Line:
    return _Line(line, f"cyanrip -N -l 1 -D {folder}", Outcome.PASS, "argv: x")


def _log_entry(
    folder_head: str, *, included: bool = True, reason: str = ""
) -> BundleEntry:
    return BundleEntry(f"{folder_head}/rip.log", "x", included, reason)


def test_the_shortfall_names_each_rip_by_line_and_title_or_folder() -> None:
    """The regression, in the run's own shape: three steps for one folder, a
    cyanrip folder whose log the budget refused, one never found on disk."""
    steps = [
        _album(836, f"full acceptance: angle<bracket {_X}"),
        _Line(838, "rip", Outcome.PASS, "start requested"),
        _Line(975, "rip", Outcome.PASS, "start requested"),  # Rip to a new folder
        _album(1014, f"overwrite answers {_X}"),
        _Line(1015, "rip", Outcome.PASS, "start requested"),
        _Line(1020, "rip", Outcome.PASS, "start requested"),  # Cancel
        _Line(1024, "rip", Outcome.PASS, "start requested"),  # Replace
        _cyanrip(1048, "owrefusal"),
        _cyanrip(1051, "owrefusal"),
        _cyanrip(1060, "gone"),
    ]
    rips = rips_made(steps)
    assert [m.line for m in rips.made] == [838, 975, 1015, 1020, 1024, 1048, 1051, 1060]
    assert (
        rips.made[2].name == f"overwrite answers {_X}" and rips.made[2].named_at == 1014
    )
    folders = [
        Path(f"/rips/full acceptance∶ angle‹bracket {_X}"),
        Path(f"/rips/full acceptance∶ angle‹bracket {_X} (2)"),
        Path(f"/rips/overwrite answers {_X}"),
        Path("/rips/owrefusal"),
    ]
    heads = rip_log_tally.album_heads(folders)
    entries = [_log_entry(head) for head, _f in heads[:3]] + [
        _log_entry(heads[3][0], included=False, reason="excluded: the budget was spent")
    ]
    named = rip_log_tally.rips_without_log(entries, heads, rips)
    assert named is not None
    text = "\n".join(named)
    assert "L1015, L1020, L1024: app rip(s) of 'overwrite answers" in text, text
    assert "(title set at L1014)" in text and "2 of these steps left no folder" in text
    assert (
        "L1048, L1051: cyanrip -D owrefusal: its log was refused by the bundle: "
        "excluded: the budget was spent" in text
    ), text
    assert "L1060: cyanrip -D gone: no folder of that name was found on disk" in text
    assert "full acceptance" not in text, "two rips, two folders: nothing missing"
    record = tally_text(entries, folders, rips)
    assert "WHICH RIPS LEFT NO LOG HERE" in record and "L1060" in record, record


def test_a_title_takes_its_own_folder_not_a_longer_titles() -> None:
    """Each folder goes to the LONGEST title it can be. 'Album Deluxe''s folder
    also starts with 'Album ' (a naming scheme may add to a title, so a folder is
    matched by how it begins), and given to the shorter title it would leave
    'Album Deluxe' named missing over a log that is here. And the run's own
    'secure reread X' is the tail of 'damaged secure reread X': a tail is no
    match at all."""
    steps = [
        _album(1, f"secure reread {_X}"),
        _Line(2, "rip", Outcome.PASS),
        _album(3, f"damaged secure reread {_X}"),
        _Line(4, "rip", Outcome.PASS),
        _album(5, "Album"),
        _Line(6, "rip", Outcome.PASS),
        _album(7, "Album Deluxe"),
        _Line(8, "rip", Outcome.PASS),
    ]
    folders = [
        Path(f"/r/damaged secure reread {_X}"),
        Path(f"/r/secure reread {_X}"),
        Path("/r/Album Deluxe"),
        Path("/r/Album"),
    ]
    heads = rip_log_tally.album_heads(folders)
    entries = [_log_entry(head) for head, _f in heads]
    assert rip_log_tally.rips_without_log(entries, heads, rips_made(steps)) == []


def test_a_folder_without_a_log_and_a_rip_with_no_title_are_said() -> None:
    steps = [
        _album(1, "Kept"),
        _Line(2, "rip", Outcome.PASS),
        _album(3, "Other"),
        _Line(4, "pick-release abc 600", Outcome.PASS),  # loads a release afresh
        _Line(5, "rip", Outcome.PASS),
    ]
    rips = rips_made(steps)
    assert rips.made[1].name == "" and rips.made[1].named_at is None
    folders = [Path("/r/Kept")]
    heads = rip_log_tally.album_heads(folders)
    named = rip_log_tally.rips_without_log(
        [BundleEntry("album/Kept.cue", "x", True, "")], heads, rips
    )
    text = "\n".join(named or [])
    assert "L2: app rip(s) of 'Kept'" in text and "has no log in it" in text, text
    assert "L5: app rip(s) whose album title the run's record does not name" in text
    assert rip_log_tally.rips_without_log([], heads, None) is None


def test_the_session_bundle_names_the_rips_without_a_log(tmp_path: Path) -> None:
    """End to end through finish_session: RIPLOGS.txt names the step by line."""
    _rip(tmp_path / "out", "Kept", mtime=3_000.0)
    layout = plan_session(output=tmp_path / "home", stamp="20261214T000000Z")
    prepare_session(layout)
    steps = [
        _album(10, "Kept"),
        _Line(11, "rip", Outcome.PASS),
        _album(20, "Lost"),
        _Line(21, "rip", Outcome.PASS),
    ]
    result = finish_session(
        layout,
        sources=[],
        album_dirs=session_album_dirs([tmp_path / "out"], since=2_000.0),
        rips_made=rips_made(steps),
    )
    assert result.ok and result.path is not None, result.error
    record = _text(result.path, rip_log_tally.RECORD_NAME)
    assert "SHORT BY 1" in record, record
    assert (
        "L21: app rip(s) of 'Lost' (title set at L20): no folder named for this title"
        in record
    ), record
    assert "L11" not in record.split("WHICH RIPS")[1], record


#: What `answer-dialog` records for the overwrite prompt's Cancel and Replace
#: (`runner._do_answer_dialog`), byte for byte as the Full acceptance runs of
#: rounds 40 to 43 recorded them at L900 and L904 (`evidence` branch,
#: `docs/handshake/artifactsround43/round43fullscriptreport.json`, read
#: 2026-12-21; no fixture carries one). The round 32 run's record of the third
#: answer, a fixture, holds the shape below.
_CANCEL = "clicked 'Cancel' on 'Album already ripped' (matched 'Album already ripped')"
_REPLACE = (
    "clicked 'Replace' on 'Album already ripped' (matched 'Album already ripped')"
)


@settings(max_examples=200, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.sampled_from(
                ["album", "rip", "cyanrip -D", "pick-release", "answer-dialog", "x"]
            ),
            st.text(max_size=40),
            st.sampled_from(list(Outcome)),
            st.one_of(st.text(max_size=60), st.sampled_from([_CANCEL, _REPLACE])),
        ),
        max_size=12,
    )
)
def test_counting_and_naming_never_raise(
    rows: list[tuple[str, str, Outcome, str]],
) -> None:
    steps = [
        _Line(n, f"{verb} {words}", outcome, detail)
        for n, (verb, words, outcome, detail) in enumerate(rows)
    ]
    rips = rips_made(steps)
    assert 0 <= rips.app_replaced <= rips.app_rips, rips
    heads = rip_log_tally.album_heads([Path("/r/a"), Path("/r/b (2)")])
    assert rip_log_tally.rips_without_log([], heads, rips) is not None
    assert tally_text([], [Path("/r/a")], rips).startswith("RIP LOGS IN THIS BUNDLE")


# --- TASKS R401: the overwrite prompt's Cancel and Replace owe no folder ---------
#
# The owner's Full acceptance run of 0.7.138 with `.39`, 2026-12-19: RIPLOGS.txt
# said "SHORT BY 2: the run's record names 94 rip folder(s) and 92 log(s) are
# carried", and the two were section H2's, by design: L1576 rips the title,
# L1581's Cancel starts nothing, L1585's Replace rips into L1576's folder. The
# first three tests go through the real bundle builder (`gather` reads the run's
# report, `finish_session` packs it), so the count is the one a bundle carries.

_OW = "overwrite answers 20261219t130318 platterpus-fork-gb01dfff"


def _step(line: int, source: str, detail: str = "") -> StepRecord:
    return StepRecord(line, source, Outcome.PASS, detail)


def _overwrite_steps(*, answers: bool, title: str = _OW) -> list[StepRecord]:
    """Section H2's steps as the 2026-12-19 run recorded them, after a plain rip
    of another title; with ``answers`` False, the same three `rip` steps and no
    overwrite answer in the record (the floor case)."""
    steps = [
        _step(1500, "album Other", "album title set to 'Other'"),
        _step(1501, "rip", "start requested"),
        _step(
            1575,
            "album overwrite answers (run) (ripper)",
            f"album title set to {title!r}",
        ),
        _step(1576, "rip", "start requested"),
        _step(1577, "wait-for-rip 3600", "the rip finished"),
        _step(1581, "rip", "start requested"),
        _step(1582, "answer-dialog click=cancel 120 Album already ripped", _CANCEL),
        _step(1583, "expect-no-rip", "no rip started"),
        _step(1585, "rip", "start requested"),
        _step(1586, "answer-dialog click=replace 120 Album already ripped", _REPLACE),
        _step(1587, "wait-for-rip 3600", "the rip finished"),
    ]
    return [s for s in steps if answers or not s.source.startswith("answer-dialog")]


def _riplogs_of_run(
    tmp_path: Path, steps: list[StepRecord], folders: list[str]
) -> tuple[str, str, str]:
    """RIPLOGS.txt, UNGRADED.txt and MANIFEST.txt of the bundle a run with these
    steps and these rip folders on disk gets, through `gather` and
    `finish_session`."""
    for name in folders:
        _rip(tmp_path / "out", name, mtime=3_000.0)
    report = RunReport(started_at="2026-12-19T13:03:18+00:00", app_version="v")
    report.steps.extend(steps)
    records = gather(
        report=report,
        diagnostics="diagnostics",
        components="{}",
        settings="{}",
        windows_to_front="none\n",
        log_path=None,
        config_path=None,
        run_dir=None,
        device="",
    )
    layout = plan_session(output=tmp_path / "home", stamp="20261219T130318Z")
    prepare_session(layout)
    result = finish_session(
        layout,
        sources=[],
        album_dirs=session_album_dirs([tmp_path / "out"], since=2_000.0),
        records=records,
    )
    assert result.ok and result.path is not None, result.error
    return (
        _text(result.path, rip_log_tally.RECORD_NAME),
        _text(result.path, "UNGRADED.txt"),
        _text(result.path, "MANIFEST.txt"),
    )


def test_the_overwrite_prompts_cancel_and_replace_owe_no_folder(
    tmp_path: Path,
) -> None:
    """The regression, in the 2026-12-19 run's shape: three `rip` steps of one
    title, a Cancel and a Replace recorded, one folder. Complete, not short, and
    the two steps named as the design they are."""
    riplogs, ungraded, manifest = _riplogs_of_run(
        tmp_path, _overwrite_steps(answers=True), ["Other", _OW]
    )
    assert "SHORT BY" not in riplogs, riplogs
    assert (
        "Every rip folder the run's record names has its log here (2 carried for 2)."
        in riplogs
    ), riplogs
    assert (
        f"L1581: app rip of {_OW!r}: the overwrite prompt's Cancel started no rip, "
        "so no folder" in riplogs
    ), riplogs
    assert (
        f"L1585: app rip of {_OW!r}: the overwrite prompt's Replace ripped into "
        "L1576's folder, so no folder of its own" in riplogs
    ), riplogs
    which = riplogs.split("WHICH RIPS LEFT NO LOG HERE")[1]
    assert "none: every rip of the run's record has its folder's log here" in which
    assert "L1581" not in ungraded and "L1585" not in ungraded, ungraded
    assert (
        "3 rip(s): 3 app rip(s) and 0 cyanrip rip(s) into 0 folder(s); by design, "
        "1 app rip(s) went into an earlier step's folder" in manifest
    ), manifest


def test_three_rips_of_one_title_with_no_answer_recorded_are_still_short(
    tmp_path: Path,
) -> None:
    """The floor: the same three `rip` steps and one folder, and no overwrite
    answer in the run's record. Nothing explains the missing two, so the count
    still says so and names them; a fix that matched on the title alone, or
    found no answer and called that design, fails here."""
    riplogs, _ungraded, _manifest = _riplogs_of_run(
        tmp_path, _overwrite_steps(answers=False), ["Other", _OW]
    )
    assert "SHORT BY 2: the run's record names 4 rip folder(s) and 2 log(s)" in (
        riplogs
    ), riplogs
    assert "By design" not in riplogs, riplogs
    assert (
        f"L1576, L1581, L1585: app rip(s) of {_OW!r} (title set at L1575): 3 rip "
        "step(s) and 1 folder(s) found" in riplogs
    ), riplogs
    assert "2 of these steps left no folder of their own" in riplogs, riplogs


def test_a_replace_whose_folder_is_missing_is_still_short(tmp_path: Path) -> None:
    """A Replace owes no folder of its OWN, never no folder at all: the folder it
    went into is still owed. Here L1576's folder is not on disk (so L1585's log
    is missing with it), and a Replace with no earlier rip of its title in the
    run (L1601: the folder it replaced was there before the run) owes that
    folder as any rip does. Two short, each named."""
    steps = [
        *_overwrite_steps(answers=True),
        _step(1600, "album Before the run", "album title set to 'Before the run'"),
        _step(1601, "rip", "start requested"),
        _step(1602, "answer-dialog click=replace 120 Album already ripped", _REPLACE),
    ]
    riplogs, ungraded, _manifest = _riplogs_of_run(tmp_path, steps, ["Other"])
    assert "SHORT BY 2: the run's record names 3 rip folder(s) and 1 log(s)" in (
        riplogs
    ), riplogs
    assert (
        f"L1576: app rip(s) of {_OW!r} (title set at L1575), and L1585, which the "
        "overwrite prompt's Replace sent into that rip's folder: no folder named "
        "for this title was found on disk" in riplogs
    ), riplogs
    assert (
        "L1601: app rip(s) of 'Before the run' (title set at L1600): no folder "
        "named for this title" in riplogs
    ), riplogs
    assert "L1601: app rip of" not in riplogs, "no earlier rip: not by design"
    assert "L1576" in ungraded and "L1601" in ungraded, ungraded


def test_a_real_run_records_its_overwrite_answer_in_the_shape_read() -> None:
    """The answer is read from what a run REALLY recorded, not from a string a
    test wrote: the round 32 Full acceptance run answered the prompt with *Rip
    to a new folder* (L783), which leaves a folder of its own, so it is read
    and owes one."""
    path = evidence("docs/handshake/artifactsround32/round32fullscriptreport.json")
    raw = json.loads(path.read_text(encoding="utf-8"))["steps"]
    steps = [
        StepRecord(s["line_no"], s["source"], Outcome(s["outcome"]), s["detail"])
        for s in raw
    ]
    answer = next(s for s in steps if s.line_no == 783)
    assert answer.source.startswith("answer-dialog click=new"), answer.source
    assert overwrite_answers.prompt_answer(answer.detail) == "rip to a new folder"
    rips = rips_made(steps)
    assert rips.app_cancelled == 0 and rips.app_replaced == 0, rips
    new_folder = next(m for m in rips.made if m.line == 782)
    assert new_folder.answer == "" and new_folder.kind == rip_log_tally.APP
    # The same record, its answer turned into the other two, is read as each.
    assert (
        overwrite_answers.prompt_answer(
            answer.detail.replace("'Rip to a new folder'", "'Cancel'")
        )
        == "cancel"
    )
    assert overwrite_answers.prompt_answer(_REPLACE) == "replace"


@settings(max_examples=300, deadline=None)
@given(
    st.one_of(
        st.text(max_size=120),
        st.builds(
            lambda verb, label, title, tail: (
                f"{verb} {label!r} on {title} (matched {tail}"
            ),
            st.sampled_from(["clicked", "dismissed", "accepted"]),
            st.text(max_size=30),
            st.one_of(st.just(repr(overwrite_answers.OVERWRITE_PROMPT)), st.text()),
            st.text(max_size=20),
        ),
    )
)
def test_reading_an_overwrite_answer_never_raises(detail: str) -> None:
    """The answer's reader parses a step's recorded detail: it never raises, and
    what it returns is a casefolded label or None."""
    got = overwrite_answers.prompt_answer(detail)
    assert got is None or got == got.casefold()


# --- TASKS R375: the chase re-reads, counted, and where their logs are ----------
#
# The fork's round 46 lap 1 S16 and S17. The Full acceptance run of 2026-12-14
# made 105 chase re-reads (the verified-read chase, R7), each into a temporary
# folder of its own; RIPLOGS.txt said "every rip's log, counted" and counted
# none of them. Their logs were in the bundle all along, one section each of 8
# `<album>.platterpus-verified-read.txt` files, and nothing said so. Each record
# below is written by the product's own writers (`chase_log_section`,
# `keep_chase_logs`, `attempt_block`), so the count reads what the rip writes.

#: A chase log the 2026-12-14 run's bundle carried: repeat rip 1's, byte for
#: byte (evidence `f83d4637`). Its report records 15 chase attempts
#: (`read_speed.retried_tracks[1].verified_read_chase.attempts`; all 105 of the
#: run's were counted against their reports in the R375 reproduction).
_FILED_CHASE_LOG = (
    "docs/handshake/artifactsround45/round45on137repeatrip1verifiedread.txt"
)


def _chased_rip(root: Path, name: str, *, recorded: int, logged: int) -> Path:
    """An app rip that ran the chase: its log, its report recording `recorded`
    reads, and the chase log beside it holding `logged` of them."""
    folder = _rip(root, name, mtime=3_000.0)
    attempts = [attempt_block(n, None, 0, kept=False) for n in range(1, recorded + 1)]
    report = {
        "read_speed": {
            "retried_tracks": [
                {"track": 2, "verified_read_chase": None},
                {"track": 3, "verified_read_chase": {"attempts": attempts}},
            ]
        }
    }
    (folder / f"{name}.platterpus.json").write_text(
        json.dumps(report), encoding="utf-8"
    )
    sections = [
        chase_log_section(3, n, ("cyanrip", "-l", "3"), 0, f"log of read {n}\n")
        for n in range(1, logged + 1)
    ]
    if sections:
        assert keep_chase_logs(str(folder / f"{name}.log"), sections) is not None
    return folder


def _entries_for(folders: list[Path], **refused: str) -> list[BundleEntry]:
    """Every file of each folder, carried, except a name given a refusal."""
    heads = rip_log_tally.album_heads(folders)
    return [
        BundleEntry(
            f"{head}/{f.name}", str(f), f.name not in refused, refused.get(f.name, "")
        )
        for head, folder in heads
        for f in sorted(folder.iterdir())
    ]


def test_the_chase_re_reads_are_counted_and_their_files_named(tmp_path: Path) -> None:
    """The regression: a rip whose chase made three reads, all carried."""
    folders = [
        _chased_rip(tmp_path, "Chased", recorded=3, logged=3),
        _rip(tmp_path, "Plain", mtime=3_000.0),
    ]
    text = tally_text(_entries_for(folders), folders, RipCount(2, 0, 0))
    assert text.startswith("RIP LOGS IN THIS BUNDLE (TASKS R355, R375)")
    assert "each count saying what it counts" in text
    assert "Chase re-reads the rips' reports record: 3, in 1 rip(s)." in text
    assert "Their logs carried here: 3, in 1 file(s)." in text
    assert "album/Chased/Chased.platterpus-verified-read.txt: 3 of 3 carried" in text
    assert "Every chase re-read the reports record has its log here." in text
    assert "NOT COUNTED HERE: a securing pass" in text and "`cyanrip -I`" in text
    # The folder count still counts folders: two rips, two folders, both whole.
    assert "carried here with their log: 2." in text


def test_a_chase_short_of_its_report_is_named_in_both_records(tmp_path: Path) -> None:
    """Fewer logs than reads, a file the bundle refused, and a report whose
    chase log is gone: each named, in RIPLOGS.txt and in the list UNGRADED.txt
    reads (`every_rip_without_log`), so the two records name the same rips."""
    folders = [
        _chased_rip(tmp_path, "Fewer", recorded=3, logged=2),
        _chased_rip(tmp_path, "Refused", recorded=2, logged=2),
        _chased_rip(tmp_path, "Gone", recorded=4, logged=0),
    ]
    entries = _entries_for(
        folders,
        **{"Refused.platterpus-verified-read.txt": "refused: the budget is spent"},
    )
    heads = rip_log_tally.album_heads(folders)
    chases = chase_log_tally.count(entries, heads)
    text = tally_text(entries, folders, RipCount(3, 0, 0), chases=chases)
    assert "SHORT: 3 rip(s) whose chase re-reads' logs are not all here:" in text
    assert "2 of the 3 chase re-read(s) the report records have their log" in text
    assert "the file was not carried: refused: the budget is spent" in text
    assert "the report records 4 chase re-read(s) and the folder holds no" in text
    which = text.split("WHICH RIPS LEFT NO LOG HERE")[1]
    named = rip_log_tally.every_rip_without_log(
        entries, heads, RipCount(3, 0, 0), chases
    )
    assert named is not None and len(chases.short_lines()) == 3
    for line in chases.short_lines():
        assert line in which and line in named


def test_the_filed_runs_chase_log_counts_its_reads() -> None:
    """The count read off a chase log the 2026-12-14 run's bundle carried."""
    path = evidence(_FILED_CHASE_LOG)
    assert chase_log_tally.carried_sections(path) == 15


def test_a_report_says_how_many_chase_reads_it_records(tmp_path: Path) -> None:
    report = tmp_path / "r.platterpus.json"
    for body, reads in (
        ('{"r": 1}', 0),  # no chase block: not parsed
        ('{"read_speed": {"retried_tracks": [{"verified_read_chase": null}]}}', 0),
        ('{"verified_read_chase": "x"', None),  # the key, and no JSON
        ('{"read_speed": [], "verified_read_chase": 1}', 0),
    ):
        report.write_text(body, encoding="utf-8")
        assert chase_log_tally.recorded_reads(report) == reads, body
    assert chase_log_tally.recorded_reads(tmp_path / "absent.json") is None


def test_the_session_bundle_counts_the_chase_and_carries_its_log(
    tmp_path: Path,
) -> None:
    """End to end through finish_session: the chase log is IN the archive, and
    RIPLOGS.txt and UNGRADED.txt both name the rip whose chase fell short."""
    _chased_rip(tmp_path / "out", "Whole", recorded=2, logged=2)
    _chased_rip(tmp_path / "out", "Short", recorded=3, logged=1)
    layout = plan_session(output=tmp_path / "home", stamp="20261216T000000Z")
    prepare_session(layout)
    result = finish_session(
        layout,
        sources=[],
        album_dirs=session_album_dirs([tmp_path / "out"], since=2_000.0),
        rips_made=RipCount(2, 0, 0),
    )
    assert result.ok and result.path is not None, result.error
    members = _names(result.path)
    assert any(m.endswith("Whole.platterpus-verified-read.txt") for m in members)
    record = _text(result.path, rip_log_tally.RECORD_NAME)
    assert "Chase re-reads the rips' reports record: 5, in 2 rip(s)." in record
    assert "Their logs carried here: 3, in 2 file(s)." in record
    assert "1 of the 3 chase re-read(s) the report records" in record
    ungraded = _text(result.path, "UNGRADED.txt")
    assert "1 of the 3 chase re-read(s) the report records" in ungraded, ungraded


@settings(max_examples=150, deadline=None)
@given(st.binary(max_size=400))
def test_reading_a_report_never_raises(body: bytes) -> None:
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "x.platterpus.json"
        report.write_bytes(b'{"verified_read_chase": ' + body)
        got = chase_log_tally.recorded_reads(report)
        assert got is None or got >= 0
        found = chase_log_tally.chase_logs([object()], [("album", Path(folder))])
        assert found is not None
        assert chase_log_tally.ChaseCount(tuple(found)).section()
