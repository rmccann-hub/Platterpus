"""The rip report's ``ctdb.submission`` (schema v54, TASKS R43): built, eligible, sent, why not.

Every rip whose CTDB check ran says whether it could have gone to CTDB and why it
did not. In this release the answer to "why not" is always the gate first; the
eligibility beside it is the same rule the dry run uses.
"""

from __future__ import annotations

import pytest

from platterpus.config import Config
from platterpus.ctdb import submission_gate
from platterpus.ctdb.submission_gate import GATE_CLOSED, SETTING_OFF
from platterpus.ctdb.submission_record import submission_block
from platterpus.ctdb.verify import CtdbVerifyResult, Verdict
from platterpus.parsers.rip_log import RipLog
from platterpus.report_types import CtdbSubmissionBlock
from platterpus.rip_report import REPORT_SCHEMA_VERSION, build_report, build_settings

_KEYS = set(CtdbSubmissionBlock.__annotations__)


def test_every_report_with_a_ctdb_check_carries_it_and_says_the_gate_is_shut() -> None:
    report = build_report(
        RipLog(),
        ctdb_result=CtdbVerifyResult(Verdict.MATCH, confidence=1447),
        settings=build_settings(Config()),
    )
    block = report["ctdb"]["submission"]
    assert set(block) == _KEYS
    assert (block["built"], block["sent"], block["gate"]) == (False, False, "closed")
    assert block["not_sent_because"] == GATE_CLOSED
    assert block["setting"] is False, "off by default, the owner's answer"
    assert block["eligible"] is False, "an empty log lists no tracks"
    assert "no tracks" in block["reason"]
    assert report["settings"]["ctdb_submit_after_rip"] is False
    assert REPORT_SCHEMA_VERSION >= 54  # `ctdb.submission` since v54


def test_no_ctdb_check_no_block() -> None:
    assert build_report(RipLog())["ctdb"] is None


def _eligible_report(setting: bool | None) -> dict[str, object]:
    tracks = [
        {
            "number": n,
            "accuraterip_verified": True,
            "paranoia_counts": {"READ": 9},
            "record": {"kind": "first_read", "repaired": False},
        }
        for n in (1, 2)
    ]
    return {
        "outcome": {"status": "success"},
        "rip": {
            "rip_completed": True,
            "rip_completed_tracks": 2,
            "rip_completed_total": 2,
        },
        "ctdb": {"verdict": "match"},
        "tracks": tracks,
        "settings": {"ctdb_submit_after_rip": setting},
    }


def test_eligibility_is_given_whatever_the_gate_says() -> None:
    block = submission_block(_eligible_report(True))
    assert block["eligible"] is True and block["refusals"] == []
    assert block["not_sent_because"] == GATE_CLOSED


@pytest.mark.parametrize(
    ("setting", "eligible", "why"),
    [
        (False, True, SETTING_OFF),
        (None, True, SETTING_OFF),
        (True, False, "not eligible: AccurateRip has not verified track 2"),
        (True, True, "a rip builds and sends only once the gate is open"),
    ],
)
def test_with_the_gate_open_the_setting_then_the_rip_decide(
    monkeypatch: pytest.MonkeyPatch, setting: bool | None, eligible: bool, why: str
) -> None:
    """The order a sender meets them: gate, setting, eligibility."""
    monkeypatch.setattr(submission_gate, "SUBMISSION_ALLOWED", True)
    report = _eligible_report(setting)
    if not eligible:
        report["tracks"][1]["accuraterip_verified"] = False  # type: ignore[index]  # the test's own list of dicts
    block = submission_block(report)
    assert block["gate"] == "open"
    assert block["not_sent_because"] == why
