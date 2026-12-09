"""The acceptance script's graders, against the rip reports we actually have.

Every "passes" case below is a COMMITTED round-29 Full-run report
(`docs/handshake/artifactsround29/`, read through its fixtures under
`tests/fixtures/evidence/`), because `CLAUDE.md` says a test should read the
artifact when one can settle the question: a fixture shaped like a report is
our belief about a report. The "fails" cases are those same reports with one
field changed, so each failure is the only difference from a real pass.
"""

from __future__ import annotations

import copy
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from evidence_paths import evidence, evidence_dir

from platterpus import rip_audit
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.uiscript import artifact_grading as g
from platterpus.uiscript import expected_warnings
from platterpus.uiscript import record_grading as rg

#: Through its fixtures (HR-2 moved the evidence folders off `main`): the reports
#: as slim extracts without `debug.lines`, which grading does not read (it grades
#: the embedded artifacts, outcome and blocks, all kept). `evidence_dir` refuses
#: an empty folder, and the last test below keeps the population's floor.
_ROUND29 = evidence_dir("docs/handshake/artifactsround29")


def _report(name: str) -> dict[str, Any]:
    loaded = json.loads((_ROUND29 / f"round29full{name}report.json").read_text("utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _album(tmp_path: Path, report: dict[str, Any], *, with_audio: bool = True) -> Path:
    """An album folder holding `report`, and a stand-in file per ripped track.

    The stand-ins are NOT audio: filler bytes past the audit's size floor, named
    as the report names the tracks, so the audio-file check can count them. Real
    audio never enters the repository or a test (Critical rule #8).
    """
    folder = tmp_path / "album"
    folder.mkdir()
    path = folder / "rip.platterpus.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    if with_audio:
        for track in report.get("tracks") or []:
            name = Path(str(track.get("filename") or "")).name
            if name:
                (folder / name).write_bytes(
                    b"\0" * (rip_audit.MIN_PLAUSIBLE_TRACK_BYTES + 1)
                )
    return path


# --- settle_state ---------------------------------------------------------------


def test_the_settle_states_are_read_from_the_report_itself() -> None:
    assert g.settle_state(None) == g.SETTLE_ABSENT
    assert g.settle_state(_report("wholedisc")) == g.SETTLE_SETTLED
    assert g.settle_state(_report("cancelme")) == g.SETTLE_UNFINISHED
    in_progress = _report("wholedisc")
    in_progress["outcome"]["status"] = "in_progress"  # rip_worker's incremental write
    assert g.settle_state(in_progress) == g.SETTLE_PENDING
    dropped = _report("wholedisc")
    dropped["issues"].append(
        {"code": "verification_result_missing", "severity": "warning"}
    )
    assert g.settle_state(dropped) == g.SETTLE_PENDING


def _without_the_retired_recompress_keys(report: dict[str, Any]) -> dict[str, Any]:
    """`report` as schema v33 writes it: the four re-compress keys gone."""
    stripped = copy.deepcopy(report)
    del stripped["settings"]["recompress_flac_after_rip"]
    stripped["settings"].get("every_setting", {}).pop("recompress_flac_after_rip", None)
    del stripped["verification"]["gates"]["recompress"]
    del stripped["verification"]["recompress"]
    return stripped


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("wholedisc", g.SETTLE_SETTLED),
        # The Archival rip: its gate read "backend already maxes compression",
        # the one value a reader that matched on gate strings could trip over.
        ("securereread", g.SETTLE_SETTLED),
        ("cancelme", g.SETTLE_UNFINISHED),
    ],
)
def test_settle_state_reads_a_report_the_same_with_or_without_the_recompress_keys(
    name: str, expected: str
) -> None:
    """Schema v33 removed the re-compress keys (2026-10-07). Every report filed
    before that — these committed round-29 ones among them — still carries them,
    and the reports written from now on do not. The one predicate every artifact
    verb asks "is this record final?" must give the same answer for both shapes.
    """
    old = _report(name)
    # Floor: the committed report really is the old shape, or this would compare
    # a report with itself.
    assert "recompress" in old["verification"]["gates"]
    assert "recompress" in old["verification"]
    assert "recompress_flac_after_rip" in old["settings"]
    new = _without_the_retired_recompress_keys(old)
    assert "recompress" not in new["verification"]["gates"]
    assert g.settle_state(old) == expected
    assert g.settle_state(new) == expected


# --- expect-album-audit ---------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["wholedisc", "overwrite", "derivedwav", "securereread"]
)
def test_every_finished_round29_rip_passes_the_whole_audit(
    tmp_path: Path, name: str
) -> None:
    """The floor, measured: every check ran and reached ok on every finished rip."""
    grade = g.grade_album_audit(_album(tmp_path, _report(name)))
    assert grade.passed, grade.detail
    assert f"all {len(rip_audit.CHECKS)} audit check(s)" in grade.detail


def test_a_missing_audio_file_fails_the_audit(tmp_path: Path) -> None:
    grade = g.grade_album_audit(
        _album(tmp_path, _report("overwrite"), with_audio=False)
    )
    assert not grade.passed and "audio_files" in grade.detail


def test_a_cancelled_rip_fails_the_whole_audit_but_passes_the_log_check(
    tmp_path: Path,
) -> None:
    """§I's question after a cancel is only whether cyanrip signed off its log."""
    path = _album(tmp_path, _report("cancelme"))
    whole = g.grade_album_audit(path)
    assert not whole.passed and "completion warned" in whole.detail
    assert g.grade_album_audit(path, ["ripper_log_integrity"]).passed


def test_a_rejected_ripper_log_fails(tmp_path: Path) -> None:
    report = _report("overwrite")
    report["ripper_log_verification"]["verdict"] = "failed"
    grade = g.grade_album_audit(_album(tmp_path, report), ["ripper_log_integrity"])
    assert not grade.passed and "ripper_log_integrity warned" in grade.detail


def test_a_check_that_reached_only_not_determined_verified_nothing(
    tmp_path: Path,
) -> None:
    """No EAC log written: the checksum check notes, and a note is not a pass."""
    report = _report("overwrite")
    del report["artifacts"]["eac_log"]
    grade = g.grade_album_audit(_album(tmp_path, report), ["our_log_integrity"])
    assert not grade.passed and "verified nothing" in grade.detail


def test_an_unknown_check_name_is_refused_not_ignored(tmp_path: Path) -> None:
    grade = g.grade_album_audit(
        _album(tmp_path, _report("overwrite")), ["cue_integrty"]
    )
    assert not grade.passed and "no audit check is called cue_integrty" in grade.detail


# --- the audit's new check: the EAC-style log agrees with the ripper's ---------


def test_the_eac_log_agrees_with_the_ripper_log_on_a_real_rip() -> None:
    album = rip_audit.AlbumAudit(folder=Path("."))
    rip_audit._audit_eac_log_agreement(_report("wholedisc"), album)
    assert [(f.level, f.text) for f in album.findings] == [
        (
            "ok",
            "the EAC-style log's copy CRCs match the ripper's log on all 14 track(s)",
        )
    ]


def test_an_auto_fixed_rip_agrees_once_its_addendum_is_applied() -> None:
    """THE REGRESSION, from a committed report. Round 27's whole-disc rip re-read
    track 3; cyanrip's log keeps the discarded read's CRC, the addendum the kept
    one, and the EAC-style log was rendered from the kept one. Compared without
    the addendum, track 3 disagrees."""
    loaded = json.loads(
        evidence(
            "docs/handshake/artifactsround27/round27fullwholediscreport.json"
        ).read_text("utf-8")
    )
    assert loaded["artifacts"]["addendum"]["text"], "the fixture lost its addendum"
    album = rip_audit.AlbumAudit(folder=Path("."))
    rip_audit._audit_eac_log_agreement(loaded, album)
    assert [f.level for f in album.findings] == ["ok"], album.findings


def test_an_eac_log_with_a_changed_crc_is_a_warning() -> None:
    report = _report("wholedisc")
    eac = report["artifacts"]["eac_log"]
    assert "Copy CRC B0D122E7" in eac["text"]  # track 1's, as the ripper computed it
    eac["text"] = eac["text"].replace("Copy CRC B0D122E7", "Copy CRC 00000000")
    album = rip_audit.AlbumAudit(folder=Path("."))
    rip_audit._audit_eac_log_agreement(report, album)
    assert (
        album.findings[0].level == "warn" and "on track(s) 1" in album.findings[0].text
    )


# --- the open-round warning on the build under review (2026-10-06) -------------

_ROUND30 = evidence_dir("docs/handshake/artifactsround30")

#: The finished rips of round 30's closing run. Each failed `expect-album-audit`
#: on the handshake check's open-round warning alone (transcript lines 441 to
#: 1083), so each is the real case the narrowing is for.
_CLOSING_RUN_RIPS = (
    "wholedisc",
    "overwrite",
    "derivedwav",
    "derivedmp3",
    "derivedwavpack",
    "securereread",
    "permutations",
    "aftercancel",
)


def _closing_report(name: str) -> dict[str, Any]:
    loaded = json.loads(
        (_ROUND30 / f"round30oct06full{name}report.json").read_text("utf-8")
    )
    assert isinstance(loaded, dict)
    return loaded


@pytest.fixture
def reviewing_5704062(monkeypatch: pytest.MonkeyPatch) -> None:
    """The handshake state the closing run was graded in: round 30 reviewing
    `5704062` while `51cc789` is the approved pin. Pinned here so these tests
    describe that run, and do not change meaning when round 30 closes."""
    from platterpus.deps import fork_source

    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW", "5704062")
    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW_ROUND", 30)
    monkeypatch.setattr(fork_source, "FORK_PIN", "51cc789")


@pytest.mark.usefixtures("reviewing_5704062")
@pytest.mark.parametrize("name", _CLOSING_RUN_RIPS)
def test_the_closing_runs_rips_fail_without_the_report_and_pass_with_it(
    tmp_path: Path, name: str
) -> None:
    """Regression (round 30's closing run): the warning failed every rip by
    construction. With the report, the grader can see the binary is the build
    under review, and the passing sentence says why the warning was expected."""
    report = _closing_report(name)
    path = _album(tmp_path, report)
    without = g.grade_album_audit(path)
    assert not without.passed
    assert without.detail.startswith("handshake_note warned:"), without.detail
    assert ";" not in without.detail  # that warning, and nothing else
    graded = g.grade_album_audit(path, (), report)
    assert graded.passed, graded.detail
    assert "expected on the build under test" in graded.detail
    assert "platterpus-fork-g5704062" in graded.detail


@pytest.mark.usefixtures("reviewing_5704062")
def test_the_product_audit_still_warns_on_the_build_under_review(
    tmp_path: Path,
) -> None:
    """Only the acceptance grader expects the warning. A user ripping with an
    unreleased build is still told, by the product's own audit."""
    album = rip_audit.audit_album(_album(tmp_path, _closing_report("wholedisc")))
    warned = [
        f.text
        for f in album.by_check["handshake_note"]
        if f.level == rip_audit.LEVEL_WARN
    ]
    assert len(warned) == 1 and warned[0].startswith(rip_audit.OPEN_ROUND_WARNING)


@pytest.mark.usefixtures("reviewing_5704062")
@pytest.mark.parametrize(
    ("field", "value", "why"),
    [
        ("ripper_build", "platterpus-fork-g174a134", "another build"),
        ("ripper_build", "platterpus-fork-g5704062-dirty", "a dirty build"),
        ("ripper_build", "someone-else-g5704062", "another fork's id"),
        ("ripper_handshake_approval", "approved", "our verdict disagrees"),
        ("ripper_handshake_approval", "not_determined", "no verdict"),
        (
            "ripper_handshake_note",
            "round 29 lap 3 OPEN, verdict OPEN -- NOT a released build",
            "a different round",
        ),
    ],
)
def test_the_warning_is_a_failure_unless_every_condition_holds(
    tmp_path: Path, field: str, value: str, why: str
) -> None:
    """Each condition, broken alone, leaves the warning a failure: a label is
    never enough without the binary it describes."""
    report = _closing_report("wholedisc")
    report["rip"][field] = value
    assert expected_warnings.expected_open_round_warning(report) == "", why
    grade = g.grade_album_audit(_album(tmp_path, report), (), report)
    assert not grade.passed, why
    assert "handshake_note warned" in grade.detail


def test_the_warning_is_a_failure_once_no_round_is_reviewing_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After round 30 closes, `5704062` is the approved pin, not a build under
    review, and a binary still calling itself unreleased is a real finding."""
    from platterpus.deps import fork_source

    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW", "5704062")
    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW_ROUND", 30)
    monkeypatch.setattr(fork_source, "FORK_PIN", "5704062")
    report = _closing_report("wholedisc")
    assert expected_warnings.expected_open_round_warning(report) == ""
    assert not g.grade_album_audit(_album(tmp_path, report), (), report).passed


@pytest.mark.usefixtures("reviewing_5704062")
def test_the_expectation_never_raises_on_a_malformed_report() -> None:
    for bad in (None, {}, {"rip": None}, {"rip": {"ripper_build": 7}}, {"rip": []}):
        assert expected_warnings.expected_open_round_warning(bad) == ""  # type: ignore[arg-type]  # malformed on purpose


# --- a ripping-error tally placed on replaced reads (TASKS R59 (a), 2026-11-16) --

#: Run C of the four 0.7.112 Full runs (2026-10-22, bundle 20261022t114515z), disc
#: 3 of *Roots Music*, through its slim fixtures. The secure re-read counted 2
#: ripping errors, both skips in the first read of track 16, which chase read 5
#: replaced at AccurateRip v1 confidence 11 and v2 24: the case the narrowing is
#: for. The whole-disc rip counted 1, in track 16's first read, which no read
#: replaced: a ripping error on a read the album KEEPS, which must still fail.
_RUN_C = "docs/handshake/artifactsround36/round36full1022a{}report.json"


def _run_c(name: str) -> dict[str, Any]:
    loaded = json.loads(evidence(_RUN_C.format(name)).read_text("utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _completion_only_fails(detail: str) -> bool:
    """The grade failed on the completion check's tally warning and nothing else."""
    opening = f"completion warned: {rip_audit.RIPPING_ERRORS_WARNING}"
    return detail.startswith(opening) and ";" not in detail


def test_run_c_secure_reread_fails_without_the_report_and_passes_with_it(
    tmp_path: Path,
) -> None:
    """THE REGRESSION: the tally alone failed run C's secure re-read, whose files
    hold none of the reads that erred. With the report the grader can place them."""
    report = _run_c("securereread")
    # Floor: the fixture is the case, or this would pass on a clean report.
    assert report["health_status"] == "2 ripping errors"
    assert report["schema_version"] == 39
    path = _album(tmp_path, report)
    without = g.grade_album_audit(path)
    assert not without.passed
    assert _completion_only_fails(without.detail), without.detail
    graded = g.grade_album_audit(path, (), report)
    assert graded.passed, graded.detail
    placed = "first read of track(s) 16, replaced by a read AccurateRip verified"
    assert placed in graded.detail
    # Schema 39 carries the superseded read's counters (R61): never called clean.
    assert "vouched for by AccurateRip alone" in graded.detail
    assert "show no read error" not in graded.detail
    # Asking only the completion check gives the same answer.
    assert g.grade_album_audit(path, ["completion"], report).passed


def test_the_product_audit_still_warns_on_run_c(tmp_path: Path) -> None:
    """Only the acceptance grader expects the warning; the user is still told."""
    album = rip_audit.audit_album(_album(tmp_path, _run_c("securereread")))
    assert [(f.level, f.text) for f in album.by_check["completion"]] == [
        ("warn", rip_audit.ripping_errors_warning("2 ripping errors"))
    ]


def test_a_ripping_error_on_a_kept_read_still_fails(tmp_path: Path) -> None:
    """Run C's whole-disc rip: the one skip is in the read the album keeps."""
    report = _run_c("wholedisc")
    assert report["health_status"] == "1 ripping errors"  # floor: the case is here
    assert expected_warnings.expected_ripping_error_warning(report) is None
    grade = g.grade_album_audit(_album(tmp_path, report), (), report)
    assert not grade.passed
    assert _completion_only_fails(grade.detail), grade.detail


def _retried(report: dict[str, Any]) -> dict[str, Any]:
    entry = report["read_speed"]["retried_tracks"][0]
    assert isinstance(entry, dict) and entry["track"] == 16
    return entry


def _track(report: dict[str, Any], number: int) -> dict[str, Any]:
    row = next(t for t in report["tracks"] if t.get("number") == number)
    assert isinstance(row, dict)
    return row


def _not_replaced(report: dict[str, Any]) -> None:
    _retried(report)["replaced_because"] = None


def _not_verified(report: dict[str, Any]) -> None:
    _track(report, 16)["accuraterip_verified"] = False


def _kept_read_skipped(report: dict[str, Any]) -> None:
    # From schema 40 the counters are the read kept's own (R61's fix): SKIP 1.
    report["schema_version"] = 40


def _kept_read_printed_none(report: dict[str, Any]) -> None:
    report["schema_version"] = 40
    _track(report, 16)["paranoia_counts"] = {}


def _no_schema(report: dict[str, Any]) -> None:
    del report["schema_version"]


def _contradicted(report: dict[str, Any]) -> None:
    _track(report, 3)["accuraterip_contradiction"] = "contradicted"


def _tally_disagrees(report: dict[str, Any]) -> None:
    report["health_status"] = "3 ripping errors"


def _ripper_sentence_differs(report: dict[str, Any]) -> None:
    # The placement closes over the ripper's own sentence (schema 42's field),
    # but the warning names another one: the label is not the subject.
    report["ripper_health_status"] = report["health_status"]
    report["health_status"] = "There were errors"


def _an_error_elsewhere(report: dict[str, Any]) -> None:
    # The same two errors, one moved to track 2, whose first read is kept.
    rows = report["disc"]["error_positions"]["tracks"]
    row16 = next(r for r in rows if r.get("number") == 16)
    row2 = next(r for r in rows if r.get("number") == 2)
    assert row16["skips"] == 2 and row2["skips"] == 0
    row16["skips"], row2["skips"] = 1, 1


@pytest.mark.parametrize(
    ("break_it", "why"),
    [
        (_not_replaced, "the first read was not replaced on AccurateRip's word"),
        (_not_verified, "the replacing read's row is not AccurateRip-verified"),
        (_kept_read_skipped, "the read kept printed a skip (schema 40)"),
        (_kept_read_printed_none, "the read kept printed no counters"),
        (_no_schema, "the report states no schema"),
        (_contradicted, "a track carries an AccurateRip contradiction"),
        (_tally_disagrees, "the tally does not close over the positions"),
        (_ripper_sentence_differs, "the warning names another sentence"),
        (_an_error_elsewhere, "one counted error is in a kept read"),
    ],
)
def test_the_tally_warning_is_a_failure_unless_every_condition_holds(
    tmp_path: Path, break_it: Callable[[dict[str, Any]], None], why: str
) -> None:
    """Each condition, broken alone on the real report, leaves the warning a
    failure: a placement that does not close is never excused."""
    report = _run_c("securereread")
    assert expected_warnings.expected_ripping_error_warning(report) is not None
    break_it(report)
    assert expected_warnings.expected_ripping_error_warning(report) is None, why
    grade = g.grade_album_audit(_album(tmp_path, report), (), report)
    assert not grade.passed, why


@pytest.mark.parametrize(
    ("value", "why"),
    [
        (15, "a count that disagrees: a second warning"),
        (None, "a count that is absent: a note"),
    ],
)
def test_the_tally_must_be_the_completion_checks_only_finding(
    tmp_path: Path, value: object, why: str
) -> None:
    report = _run_c("securereread")
    report["rip"]["rip_completed_tracks"] = value
    # The placement still holds; the grader refuses on the extra finding.
    assert expected_warnings.expected_ripping_error_warning(report) is not None
    grade = g.grade_album_audit(_album(tmp_path, report), (), report)
    assert not grade.passed, why
    assert grade.detail.startswith("completion"), grade.detail


def test_another_checks_warning_still_fails(tmp_path: Path) -> None:
    """The excuse is the completion check's alone: the files missing still fail."""
    report = _run_c("securereread")
    grade = g.grade_album_audit(_album(tmp_path, report, with_audio=False), (), report)
    assert not grade.passed
    assert "audio_files" in grade.detail
    assert "completion" not in grade.detail  # excused, so not among the problems


def test_a_clean_read_kept_needs_no_excuse_from_schema_40(tmp_path: Path) -> None:
    """From R61's fix the counters are the read kept's own: chase read 5 printed
    no skip (``tests/test_auto_fix_convergence.py::_run_c_track_16``), and then the
    product's own audit places the tally and reaches ok, so nothing is excused."""
    report = _run_c("securereread")
    report["schema_version"] = 40
    _track(report, 16)["paranoia_counts"] = {"READ": 180, "VERIFY": 40}
    found = expected_warnings.expected_ripping_error_warning(report)
    assert found is not None and "show no read error" in found.reason
    grade = g.grade_album_audit(_album(tmp_path, report), (), report)
    assert grade.passed, grade.detail
    assert "none warned" in grade.detail


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        {"health_status": 7},
        {"health_status": "2 ripping errors", "tracks": "x"},
        {"health_status": "2 ripping errors", "tracks": [], "disc": []},
        {"health_status": "2 ripping errors", "tracks": [None], "read_speed": 3},
    ],
)
def test_the_tally_expectation_never_raises_on_a_malformed_report(
    bad: dict[str, Any] | None,
) -> None:
    assert expected_warnings.expected_ripping_error_warning(bad) is None


# --- expect-accuraterip ---------------------------------------------------------


def _log(report: dict[str, Any]) -> object:
    return parse_cyanrip_log(report["artifacts"]["rip_log"]["text"])


def test_accuraterip_passes_a_real_rip_and_names_the_one_frame_tracks() -> None:
    report = _report("wholedisc")
    grade = g.grade_accuraterip(_log(report), report)
    assert grade.passed, grade.detail
    assert "frame 450 only: 3, 5" in grade.detail  # the rig disc's two marginal tracks
    # The plan of record, Appendix I §2, defect 5: a frame-450-only match is not
    # labelled with a cause (`offset-variant`) our screens stopped naming.
    assert "offset-variant" not in grade.detail, grade.detail


def test_every_accuraterip_state_the_grade_can_print_has_a_transcript_word() -> None:
    """The relation: each state the grade can print is worded by the one map
    the accuracy transcript uses, so no raw verdict key reaches a row. The grade
    reads `verdict.track_accuraterip_state` (TASKS R73), whose states are
    `verdict.AR_STATES`."""
    from platterpus.uiscript.accuracy_grading import STATE_WORDS
    from platterpus.verdict import AR_STATES

    assert len(AR_STATES) >= 6  # floor: the six states, not an empty set
    assert set(AR_STATES) <= set(STATE_WORDS), set(AR_STATES) - set(STATE_WORDS)


def test_accuraterip_fails_when_the_report_disagrees_with_the_log() -> None:
    report = _report("wholedisc")
    report["tracks"][0]["accuraterip_verified"] = False
    grade = g.grade_accuraterip(_log(report), report)
    assert not grade.passed and "disagree about whether track(s) 1" in grade.detail


def test_accuraterip_fails_when_no_lookup_happened() -> None:
    report = _report("overwrite")
    text = report["artifacts"]["rip_log"]["text"]
    lines = [line for line in text.splitlines() if "Accurip" not in line]
    grade = g.grade_accuraterip(parse_cyanrip_log("\n".join(lines) + "\n"), report)
    assert not grade.passed and "gave no answer" in grade.detail


# --- expect-ctdb ----------------------------------------------------------------


def test_ctdb_whole_passes_a_whole_disc_and_partial_passes_a_partial() -> None:
    assert rg.grade_ctdb(_report("wholedisc"), "whole").passed
    assert rg.grade_ctdb(_report("overwrite"), "partial").passed


def test_ctdb_fails_the_wrong_scope_either_way() -> None:
    """A partial rip looked up is the 2026-09-28 defect; a whole disc declined is a skip."""
    assert not rg.grade_ctdb(_report("wholedisc"), "partial").passed
    assert not rg.grade_ctdb(_report("overwrite"), "whole").passed


def test_ctdb_fails_a_lookup_error_and_a_missing_block() -> None:
    report = _report("wholedisc")
    broken = copy.deepcopy(report)
    broken["ctdb"]["verdict"] = "lookup_error"
    assert not rg.grade_ctdb(broken, "whole").passed
    broken["ctdb"] = None
    assert "holds no CTDB result" in rg.grade_ctdb(broken, "whole").detail
    assert not rg.grade_ctdb(report, "some").passed


def test_the_real_reports_are_where_the_tests_say(tmp_path: Path) -> None:
    """Floor for this file: the committed artifacts exist and are what we read."""
    names = sorted(p.name for p in _ROUND29.glob("round29full*report.json"))
    assert "round29fullwholediscreport.json" in names and len(names) >= 8
    shutil.copy(
        _ROUND29 / "round29fullwholediscreport.json", tmp_path / "x.platterpus.json"
    )
    assert g.report_path(tmp_path) == tmp_path / "x.platterpus.json"
