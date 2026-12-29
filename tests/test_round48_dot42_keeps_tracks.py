# SPDX-License-Identifier: GPL-3.0-only
"""cyanrip `.42` keeps the finished tracks of a killed rip, and the app says so.

The fork's US-102 (its round 48 lap 9 S5 to S11, condition G5; TASKS R513 and R515):
each file is written when its track is done and again at the end, with the album's
ReplayGain. Until `.42` every file was written at the end, so a kill emptied them all.

The three logs under `fixtures/` are from **our own build** of `cyanrip@1cac8a8a`, made
on 2026-12-28 from the fork's test disc image and its shims, with only the folder names
made neutral: `killed` (SIGKILL in track 3 of 3), `laststep` (one file could not be
written again) and `discgone` (the disc left in track 3). `moved` is the same from the
build that took its place, `cyanrip@132256ae` (built here on 2026-12-29 at `bd23ae1b`,
whose sources are the same): track 2's file was renamed during the rip (TASKS R525). No
drive has printed any of these lines. Text only; no audio (Critical rule 8).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_ui_main_window import _make_window, stop_window_threads

from platterpus import ripper_line_wordings
from platterpus.deps import manager as dep_manager
from platterpus.finish_wording import (
    FORCE_STOP_COST,
    FORCE_STOP_COST_KEPT,
    cancelled_status,
    force_stop_cost,
    stall_next_step,
)
from platterpus.parsers import cyanrip_final_tags as notes
from platterpus.parsers.cyanrip_log import is_ripper_error_line, parse_cyanrip_log
from platterpus.parsers.rip_log import RipLog
from platterpus.rip_audit import LEVEL_NOTE, LEVEL_WARN, audit_album
from platterpus.rip_report import build_report
from platterpus.track_record_sources import keeps_finished_tracks

_FIXTURES: Final[Path] = Path(__file__).parent / "fixtures"
_DOT41: Final[str] = "cyanrip 0.9.4-rc3+platterpus.41 (platterpus-fork-g178ed48)"
_DOT42: Final[str] = "cyanrip 0.9.4-rc3+platterpus.42 (platterpus-fork-g1cac8a8)"
_FAILED: Final[str] = (
    "Unable to write /rips/a/1.flac again with its final tags: No space left on device; "
)


def _log(name: str) -> str:
    return (_FIXTURES / f"cyanrip_fork_dot42_{name}.log").read_text(encoding="utf-8")


def _gain_issues(log: RipLog) -> list[dict[str, Any]]:
    issues = build_report(log)["issues"]
    return [i for i in issues if i["code"] == notes.ALBUM_GAIN_MISSING_ISSUE]


# --- which build keeps them -------------------------------------------------


@pytest.mark.parametrize(
    ("number", "keeps"),
    [("42", True), ("43", True), ("142", True), ("41", False), ("4", False)],
)
def test_only_a_build_known_to_keep_them_is_said_to(number: str, keeps: bool) -> None:
    assert _DOT42.count("platterpus.42") == 1
    banner = _DOT42.replace("platterpus.42", f"platterpus.{number}")
    assert keeps_finished_tracks(banner) is keeps


@pytest.mark.parametrize(
    "banner", ["cyanrip 0.9.3 (release)", "cyanrip 42.0 (release)", ""]
)
def test_a_stock_or_unknown_ripper_is_never_said_to_keep_them(banner: str) -> None:
    assert keeps_finished_tracks(banner) is False


@given(st.text(max_size=300))
def test_the_rule_never_raises(banner: str) -> None:
    assert keeps_finished_tracks(banner) in (True, False)


# --- what the log says ------------------------------------------------------


def test_every_line_of_the_logs_is_read() -> None:
    for name in ("killed", "laststep", "discgone", "moved"):
        parsed = parse_cyanrip_log(_log(name))
        assert parsed.unrecognised_lines == (), name
        assert keeps_finished_tracks(parsed.log_creator), name


def test_a_whole_rip_has_every_tag_and_nothing_is_noted() -> None:
    text = _log("laststep").replace("given to 5 of 6", "given to 6 of 6")
    text = "".join(
        line
        for line in text.splitlines(keepends=True)
        if not line.startswith("Unable to write")
    )
    parsed = parse_cyanrip_log(text)
    assert parsed.final_tags == notes.FinalTags(6, 6, "given to 6 of 6 files")
    assert _gain_issues(parsed) == []


def test_a_failed_last_step_names_its_file_and_is_not_the_drive_s_fault() -> None:
    parsed = parse_cyanrip_log(_log("laststep"))
    tags = parsed.final_tags
    assert tags is not None and (tags.given, tags.files) == (5, 6)
    (failure,) = tags.failures
    assert failure.path == "/rips/disc/FLAC/1.flac" and failure.whole
    assert failure.reason == "No space left on device"
    parts = parsed.ripping_error_parts
    assert parts is not None and parts.unknown_total == 0
    assert parts.final_tag_writes_failed == 1
    # The ladder would otherwise read a full disk as a bad disc and rip it slower.
    assert parsed.ripping_errors == 1 and parsed.drive_read_errors == 0
    (issue,) = _gain_issues(parsed)
    assert issue["severity"] == "info"
    assert "1 of the 6 files" in issue["message"] and "lacks" in issue["message"]
    assert "No space left on device" in issue["message"]
    block = build_report(parsed)["rip"]["final_tags"]
    assert block["failures"] == [
        {
            "file": "/rips/disc/FLAC/1.flac",
            "reason": "No space left on device",
            "whole": True,
        }
    ]


def test_a_file_moved_during_the_rip_is_named_and_is_no_error() -> None:
    parsed = parse_cyanrip_log(_log("moved"))
    tags = parsed.final_tags
    assert tags is not None
    assert (tags.given, tags.files, tags.cannot_hold) == (2, 3, 3)
    assert tags.left == (
        notes.FinalTagsLeft("/rips/disc/FLAC/2.flac", "no longer there"),
    )
    assert parsed.ripping_errors == 0 and parsed.ripper_error_lines == ()
    (issue,) = _gain_issues(parsed)
    assert issue["severity"] == "info" and "1 of the 3 files" in issue["message"]
    assert "2.flac was left as it was: moved, renamed or deleted" in issue["message"]
    block = build_report(parsed)["rip"]["final_tags"]
    assert block["cannot_hold"] == 3 and block["left_as_they_were_total"] == 1
    assert block["left_as_they_were"] == [
        {"file": "/rips/disc/FLAC/2.flac", "reason": "no longer there"}
    ]


@pytest.mark.parametrize(
    ("reason", "words"),
    [
        ("changed since it was written", "changed during the rip"),
        ("a reason of a later build", "a reason of a later build"),
    ],
)
def test_the_other_reason_and_an_unknown_one_are_said(reason: str, words: str) -> None:
    text = _log("moved").replace("(no longer there)", f"({reason})")
    (issue,) = _gain_issues(parse_cyanrip_log(text))
    assert f"was left as it was: {words}." in issue["message"]


@pytest.mark.parametrize(
    ("value", "read"),
    [
        ("given to 14 of 14 files", (14, 14, None)),
        ("given to 1 of 1 file (1 more cannot hold them)", (1, 1, 1)),
        ("given to 2 of 2 files (2 more cannot hold them)", (2, 2, 2)),
        ("given to 2 of 2 files (some cannot hold them)", (None, None, None)),
    ],
)
def test_the_row_s_two_forms(value: str, read: tuple[int | None, ...]) -> None:
    tags = notes.read_final_tags(value)
    assert (tags.given, tags.files, tags.cannot_hold) == read and tags.text == value
    assert notes.final_tags_findings(tags) == []


def test_a_disc_that_left_leaves_files_without_the_album_s_gain() -> None:
    parsed = parse_cyanrip_log(_log("discgone"))
    assert parsed.final_tags is not None and parsed.final_tags.given == 0
    (issue,) = _gain_issues(parsed)
    assert "6 of the 6 files" in issue["message"] and "lack " in issue["message"]


def test_a_killed_rip_s_log_has_no_row_and_the_report_says_what_that_means() -> None:
    text = _log("killed")
    parsed = parse_cyanrip_log(text)
    assert parsed.final_tags is None and parsed.rip_completed is None
    assert len(parsed.tracks) == 2
    (issue,) = _gain_issues(parsed)
    assert "stopped before its end" in issue["message"]
    # The same log from `.41` says nothing of the kind: there the files are empty.
    older = parse_cyanrip_log(text.replace("platterpus.42", "platterpus.41"))
    assert _gain_issues(older) == []


def test_a_file_that_may_not_be_whole_is_a_warning() -> None:
    line = f"{_FAILED}it may not be whole"
    parsed = parse_cyanrip_log(
        _log("laststep").replace("it is whole without them", "it may not be whole")
    )
    (issue,) = _gain_issues(parsed)
    assert issue["severity"] == "warning" and "Rip it again" in issue["message"]
    assert is_ripper_error_line(line)


@pytest.mark.parametrize("ending", ["it is whole without them", "it may not be whole"])
def test_the_failed_step_is_that_exit_s_diagnosis(ending: str) -> None:
    line = _FAILED + ending
    assert (
        ripper_line_wordings.kind_of(line + "\n")
        == ripper_line_wordings.KIND_DIAGNOSTIC
    )
    assert ripper_line_wordings.kind_of("  " + line) == "", "an echoed copy"


@pytest.mark.parametrize("value", ["given to 7 of 6 files", "all files", "given to"])
def test_a_wording_we_do_not_know_is_kept_and_claims_nothing(value: str) -> None:
    tags = notes.read_final_tags(value)
    assert (tags.given, tags.files, tags.text) == (None, None, value)
    assert notes.final_tags_findings(tags) == []


def test_many_failures_are_counted_and_the_kept_ones_bounded() -> None:
    tags = None
    for _ in range(notes.MAX_FINAL_TAG_FAILURES + 5):
        tags = notes.read_final_tags_failure(f"{_FAILED}it is whole without them", tags)
        line = "Not written again with its final tags: /a/1 (x).flac (no longer there)"
        tags = notes.read_final_tags_left(line, tags)
    assert tags is not None
    assert len(tags.failures) == len(tags.left) == notes.MAX_FINAL_TAG_FAILURES
    assert tags.failures_total == notes.MAX_FINAL_TAG_FAILURES + 5
    assert tags.left_total == notes.MAX_FINAL_TAG_FAILURES + 5
    assert tags.left[0] == notes.FinalTagsLeft("/a/1 (x).flac", "no longer there")


@given(st.one_of(st.text(max_size=900), st.none(), st.integers(), st.binary()))
def test_the_readers_never_raise(value: object) -> None:
    readers = (
        notes.read_final_tags,
        notes.read_final_tags_failure,
        notes.read_final_tags_left,
    )
    for tags in [read(value) for read in readers]:
        assert isinstance(notes.final_tags_findings(tags), list)
        assert notes.final_tags_block(tags) is not None
    assert notes.final_tags_block(value) is None
    assert notes.final_tags_findings(value) == []


# --- what the check of an album folder says ----------------------------------


def _audited(tmp_path: Path, sizes: dict[str, int], **changes: Any) -> list[Any]:
    """The findings on empty files, from the killed log's own report beside ``sizes``."""
    report = build_report(parse_cyanrip_log(_log("killed")))
    report["outcome"] = {"status": "cancelled"}
    for key, value in changes.items():
        report[key] = value
    folder = tmp_path / "disc"
    folder.mkdir()
    for name, size in sizes.items():
        (folder / name).write_bytes(b"\0" * size)
    (folder / "a.platterpus.json").write_text(json.dumps(report), encoding="utf-8")
    album = audit_album(folder / "a.platterpus.json")
    return [f for f in album.findings if "empty" in f.text]


_WHOLE: Final[int] = 200_000


def test_the_audit_of_a_killed_rip_expects_only_the_unfinished_file(
    tmp_path: Path,
) -> None:
    (found,) = _audited(tmp_path, {"1.flac": _WHOLE, "2.flac": _WHOLE, "3.flac": 0})
    assert found.level == LEVEL_NOTE and "expected" in found.text


def test_the_audit_names_a_finished_track_whose_file_is_empty(tmp_path: Path) -> None:
    """The `.41` fault, were it to come back in a build that says it is cured."""
    (found,) = _audited(tmp_path, {"1.flac": 0, "2.flac": _WHOLE, "3.flac": 0})
    assert found.level == LEVEL_WARN
    assert "Re-rip: 1.flac" in found.text and "3.flac" not in found.text


def test_the_audit_of_an_older_build_is_as_it_was(tmp_path: Path) -> None:
    (found,) = _audited(
        tmp_path,
        {"1.flac": 0, "2.flac": 0, "3.flac": 0},
        log_creator="cyanrip 0.9.4-rc3+platterpus.41",
    )
    assert found.level == LEVEL_WARN and "EXPECTED, not corruption" in found.text


@pytest.mark.parametrize(
    "changes", [{"tracks": None}, {"log_parse": {"ok": True, "note": "cut short"}}]
)
def test_the_audit_claims_neither_where_the_log_cannot_say(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    (found,) = _audited(tmp_path, {"1.flac": 0, "2.flac": _WHOLE}, **changes)
    assert found.level == LEVEL_WARN and "not determined" in found.text


# --- what the window says ---------------------------------------------------


@pytest.fixture()
def make_window(qapp: Any) -> Iterator[Callable[[], Any]]:
    """Windows made by the test, their threads joined before the next test."""
    made: list[Any] = []

    def factory() -> Any:
        made.append(_make_window(qapp))
        return made[-1]

    yield factory
    for window in made:
        stop_window_threads(window)
        window.deleteLater()


def test_the_words_go_by_the_build() -> None:
    assert force_stop_cost(False) == FORCE_STOP_COST
    assert force_stop_cost(True) == FORCE_STOP_COST_KEPT
    assert "finished stay" in FORCE_STOP_COST_KEPT and "empty" in FORCE_STOP_COST
    assert stall_next_step(True, keeps_finished=True) == FORCE_STOP_COST_KEPT
    assert stall_next_step(True) == FORCE_STOP_COST
    kept = cancelled_status("", "/music", forced=True, keeps_finished=True)
    lost = cancelled_status("", "/music", forced=True)
    assert "are kept" in kept and "/music" in kept and "cancelled" in kept
    assert "rip the disc again" in lost
    # An ordinary cancel says the same with every build.
    assert cancelled_status("", "/music", keeps_finished=True) == cancelled_status(
        "", "/music"
    )


@pytest.mark.parametrize(
    ("banner", "keeps"), [(_DOT42, True), (_DOT41, False), (None, False)]
)
def test_the_window_asks_the_installed_ripper(
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    banner: str | None,
    keeps: bool,
) -> None:
    """The four places of the window: a cancel, its button, a stuck drive, the end."""
    report = (
        None
        if banner is None
        else SimpleNamespace(
            ok_probes={"cyanrip": SimpleNamespace(raw_output=f"{banner}\n")}
        )
    )
    window = make_window()
    monkeypatch.setattr(dep_manager, "latest_report", lambda: report)
    window._rip_controls.set_rip_active(True)
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
        failure_hint="",
    )
    try:
        window._on_rip_cancel()
        assert force_stop_cost(keeps) in window._rip_progress.current_status()
        tip = window._rip_controls._force_stop_button.toolTip()
        assert ("finished tracks stay" in tip) is keeps
        assert ("can then be empty" in tip) is not keeps

        notices: list[str] = []
        monkeypatch.setattr(window._rip_progress, "set_stall_notice", notices.append)
        window._rip_thread = object()
        window._last_rip_signal_at = 1e-9  # long ago, and not the 0.0 of "no rip"
        window._check_rip_liveness()
        window._rip_thread = None
        assert notices and force_stop_cost(keeps) in notices[-1]

        statuses: list[str] = []
        monkeypatch.setattr(window._rip_progress, "set_status", statuses.append)
        window._rip_force_stopped = True
        window._finish_rip(success=False, log_path="")
        assert statuses, "floor: the finish set no status"
        assert any("are kept" in s for s in statuses) is keeps, statuses
        assert any("rip the disc again" in s for s in statuses) is not keeps
    finally:
        window._rip_thread = None
        window._force_stop_timer.stop()
