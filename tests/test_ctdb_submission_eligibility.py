"""Which rips may go to CTDB, and the reason one may not (TASKS R43, acceptance step 2).

One refusal per rule, each on a report that differs from an eligible one in that
rule alone, so a test cannot pass because some other rule refused. And two real
reports: round 40's repeat rip, where track 5 read wrong and was repaired from
CTDB, which is exactly the rip EAC's plugin sent (track 5 unverified) and we must
not; and the property that the rule never raises on anything.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus.ctdb.submission_dry_run import NOT_A_WHOLE_ANSWERED_DISC
from platterpus.ctdb.submission_eligibility import (
    CHOICE_NOT_DETERMINED,
    CHOSEN_BY_DATABASE,
    NO_CTDB_ANSWER,
    NOT_DETERMINED,
    NOT_FINISHED,
    NOT_VERIFIED,
    NOT_WHOLE_DISC,
    READ_ERRORS,
    REJECTED,
    REPAIRED,
    submission_eligibility,
)

_ROUND40: Final[Path] = (
    Path(__file__).parent
    / "fixtures/evidence/docs/handshake/artifactsround40/round40fullrepeatrip1report.json"
)


def _track(number: int, **fields: object) -> dict[str, Any]:
    track: dict[str, Any] = {
        "number": number,
        "status": "ripped successfully",
        "accuraterip_verified": True,
        "accuraterip_contradiction": None,
        "paranoia_counts": {"READ": 1250, "VERIFY": 85, "FIXUP_ATOM": 3},
        "data_crc32": None,
        "unreadable_on_this_drive": None,
        "record": {"kind": "first_read", "repaired": False},
    }
    track.update(fields)
    return track


def _eligible() -> dict[str, Any]:
    """A clean 14-track whole-disc rip CTDB answered: the shape of a report."""
    return {
        "outcome": {"status": "success", "securing_pass_paranoia_counts": None},
        "rip": {
            "rip_completed": True,
            "rip_completed_tracks": 14,
            "rip_completed_total": 14,
        },
        "paranoia_counts": {"READ": 21972, "VERIFY": 1597},
        "ctdb": {"verdict": "match", "repair": None, "after_repair": None},
        "tracks": [_track(n) for n in range(1, 15)],
    }


def _codes(report: object) -> list[str]:
    return [r.code for r in submission_eligibility(report).refusals]


def test_the_rip_of_2026_12_27_is_refused_for_the_reads_a_database_chose() -> None:
    """It was marked fit to send (``ctdb.submission.eligible: true`` in the report,
    evidence ``7454c96f``): track 3 kept at the read limit for AccurateRip's match,
    track 5 the eleventh of its single re-reads. TASKS R472."""
    report = _eligible()
    report["tracks"][2]["record"]["kind"] = "kept_at_limit_for_accuraterip"
    report["tracks"][4]["record"]["kind"] = "chase_attempt"
    verdict = submission_eligibility(report)
    assert _codes(report) == [CHOSEN_BY_DATABASE]
    assert "the read of tracks 3, 5 was kept because a database matched it" in (
        verdict.reason
    )


def test_a_read_nobody_says_the_choosing_of_is_refused_and_can_still_be_compared() -> (
    None
):
    """Refused, since a missing fact is never a pass; and not by the code that means
    "maybe not a whole disc", which would stop the dry run's comparison too."""
    report = _eligible()
    report["tracks"][6]["record"] = {}
    assert _codes(report) == [CHOICE_NOT_DETERMINED]
    assert CHOICE_NOT_DETERMINED not in NOT_A_WHOLE_ANSWERED_DISC
    assert CHOSEN_BY_DATABASE not in NOT_A_WHOLE_ANSWERED_DISC


def test_a_clean_verified_whole_disc_is_eligible() -> None:
    verdict = submission_eligibility(_eligible())
    assert verdict.eligible and verdict.refusals == ()
    assert verdict.reason.startswith("eligible:")
    assert verdict.failed_sectors == 0


@pytest.mark.parametrize("answer", ["match", "no_match", "not_in_db"])
def test_every_answer_ctdb_can_give_is_an_answer(answer: str) -> None:
    report = _eligible()
    report["ctdb"]["verdict"] = answer
    assert submission_eligibility(report).eligible


def _with(path: tuple[str | int, ...], value: object) -> dict[str, Any]:
    report = copy.deepcopy(_eligible())
    target: Any = report
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return report


@pytest.mark.parametrize(
    ("path", "value", "code", "words"),
    [
        (("outcome", "status"), "cancelled", NOT_FINISHED, "did not finish"),
        (("rip", "rip_completed"), False, NOT_FINISHED, "did not finish"),
        (("rip", "rip_completed_tracks"), 2, NOT_WHOLE_DISC, "2 of the disc's 14"),
        (("ctdb", "verdict"), "not_whole_disc", NOT_WHOLE_DISC, "whole discs"),
        (("ctdb", "verdict"), "lookup_error", NO_CTDB_ANSWER, "lookup_error"),
        (("ctdb",), None, NO_CTDB_ANSWER, "did not run"),
        (("ctdb", "repair"), {"status": "repaired"}, REPAIRED, "repaired from CTDB"),
        (("ctdb", "after_repair"), {"verdict": "match"}, REPAIRED, "repaired"),
        (("tracks", 4, "accuraterip_verified"), False, NOT_VERIFIED, "track 5"),
        (("tracks", 4, "accuraterip_verified"), None, NOT_VERIFIED, "track 5"),
        (
            ("tracks", 4, "accuraterip_contradiction"),
            "wrong",
            REJECTED,
            "rejects track 5",
        ),
        (("tracks", 4, "paranoia_counts"), {"SKIP": 3}, READ_ERRORS, "track 5"),
        (("tracks", 4, "paranoia_counts"), {"READERR": 1}, READ_ERRORS, "track 5"),
        (
            ("tracks", 4, "unreadable_on_this_drive"),
            {"verdict": "x"},
            READ_ERRORS,
            "track 5",
        ),
        (("tracks", 4, "record"), {"repaired": True}, REPAIRED, "track 5"),
        (("paranoia_counts",), {"SKIP": 1}, READ_ERRORS, "during the rip"),
        (
            ("outcome", "securing_pass_paranoia_counts"),
            {"READERR": 2},
            READ_ERRORS,
            "during",
        ),
        (("outcome",), {}, NOT_DETERMINED, "whether the rip finished"),
        (("tracks",), [], NOT_DETERMINED, "no tracks"),
    ],
)
def test_each_rule_refuses_alone_and_says_why(
    path: tuple[str | int, ...], value: object, code: str, words: str
) -> None:
    verdict = submission_eligibility(_with(path, value))
    assert not verdict.eligible
    assert [r.code for r in verdict.refusals] == [code], verdict.refusals
    assert words in verdict.reason, verdict.reason


def test_a_rejected_track_is_named_once_not_also_as_unverified() -> None:
    report = _with(("tracks", 4, "accuraterip_contradiction"), "wrong")
    report["tracks"][4]["accuraterip_verified"] = False
    assert _codes(report) == [REJECTED]


def test_a_data_track_is_not_judged_by_accuraterip() -> None:
    report = _eligible()
    report["tracks"].append(
        _track(15, data_crc32="1A2B3C4D", accuraterip_verified=None)
    )
    assert submission_eligibility(report).eligible


def test_the_damaged_disc_is_refused_naming_each_track() -> None:
    """The 2026-12-14 shape: tracks 12 to 18 unverified, 12, 13, 15, 17 and 18
    unreadable on this drive with skips counted (TASKS R49)."""
    report = _eligible()
    report["tracks"] = [_track(n) for n in range(1, 19)]
    report["rip"]["rip_completed_tracks"] = report["rip"]["rip_completed_total"] = 18
    report["ctdb"]["verdict"] = "no_match"
    for n in range(12, 19):
        report["tracks"][n - 1]["accuraterip_verified"] = False
    for n in (12, 13, 15, 17, 18):
        report["tracks"][n - 1]["paranoia_counts"] = {"SKIP": 100 * n}
        report["tracks"][n - 1]["unreadable_on_this_drive"] = {"verdict": "unreadable"}
    verdict = submission_eligibility(report)
    assert _codes(report) == [NOT_VERIFIED, READ_ERRORS]
    assert (
        "AccurateRip has not verified tracks 12, 13, 14, 15, 16, 17, 18"
        in verdict.reason
    )
    assert "read errors on tracks 12, 13, 15, 17, 18" in verdict.reason
    assert verdict.failed_sectors == 100 * (12 + 13 + 15 + 17 + 18)


def test_round_40s_repeat_rip_is_refused_for_track_5_as_eac_was_not() -> None:
    """The real report: track 5 read wrong (AccurateRip's contradiction) and was
    repaired from CTDB. EAC's plugin sent its own wrong track 5 (its log, line
    258); our rule refuses both the wrong read and the repair."""
    report = json.loads(_ROUND40.read_text(encoding="utf-8"))
    assert report["ctdb"]["repair"]["status"] == "repaired", "floor: the fixture"
    verdict = submission_eligibility(report)
    assert set(_codes(report)) == {REJECTED, REPAIRED}
    assert "AccurateRip rejects track 5" in verdict.reason


@given(
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.text(max_size=8),
        lambda inner: (
            st.lists(inner, max_size=4)
            | st.dictionaries(
                st.sampled_from(
                    [
                        "outcome",
                        "rip",
                        "ctdb",
                        "tracks",
                        "status",
                        "verdict",
                        "number",
                        "paranoia_counts",
                        "SKIP",
                        "repair",
                        "record",
                        "repaired",
                    ]
                ),
                inner,
                max_size=5,
            )
        ),
        max_leaves=20,
    )
)
def test_it_never_raises_and_never_passes_garbage(report: object) -> None:
    verdict = submission_eligibility(report)
    assert isinstance(verdict.reason, str)
    if not isinstance(report, dict) or not report.get("tracks"):
        assert not verdict.eligible
