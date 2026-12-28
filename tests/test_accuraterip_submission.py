"""What an AccurateRip submission would hold, written down and never sent (TASKS R459).

The owner's word of 2026-12-27: *"build acuraterip what we would send but leave it
off for now"*. Two claims carry the feature, and each is checked against something
other than the module's own reading:

* **the values are the rip's own**, read here from the raw log of a real rip by a
  pattern of this test's, not through our parser;
* **nothing sends it**: the module can reach no network, and nothing in the
  program that knows AccurateRip's address sends a body to it.
"""

from __future__ import annotations

import ast
import copy
import json
import re
from pathlib import Path
from typing import Any, Final

import pytest
from evidence_paths import evidence
from hypothesis import given
from hypothesis import strategies as st

from platterpus.accuraterip_submission import (
    NO_SECOND_WITNESS,
    NOT_SENT_BECAUSE,
    OFFSET_NOT_PROVEN,
    VALUE_MISSING,
    accuraterip_submission_block,
)
from platterpus.adapters.accuraterip_db import ACCURATERIP_HOST
from platterpus.config import Config
from platterpus.ctdb.submission_eligibility import (
    CHOICE_NOT_DETERMINED,
    CHOSEN_BY_DATABASE,
    NOT_DETERMINED,
    NOT_FINISHED,
    NOT_WHOLE_DISC,
    READ_ERRORS,
    REJECTED,
    REPAIRED,
)
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.report_types import (
    AccurateRipSubmissionBlock,
    AccurateRipSubmissionTrackBlock,
)
from platterpus.rip_report import build_report

_SRC: Final[Path] = Path(__file__).resolve().parent.parent / "src" / "platterpus"
_ROUND37: Final[str] = "docs/handshake/artifactsround37/round37full1103awholedisc.log"
_ROUND40: Final[str] = (
    "docs/handshake/artifactsround40/round40fullrepeatrip1report.json"
)


def _track(number: int, **fields: object) -> dict[str, Any]:
    track: dict[str, Any] = {
        "number": number,
        "accuraterip_verified": True,
        "accuraterip_contradiction": None,
        "paranoia_counts": {"READ": 1250},
        "data_crc32": None,
        "unreadable_on_this_drive": None,
        "record": {"kind": "first_read", "repaired": False},
        "proof": {"kind": "accuraterip", "line": "AccurateRip v2"},
        "accuraterip": {
            "v1": {"local_crc": f"{number:08X}"},
            "v2": {"local_crc": f"{number + 256:08X}"},
            "offset_450": None,
        },
    }
    track.update(fields)
    return track


def _fit() -> dict[str, Any]:
    """A clean whole-disc rip, with NO CTDB check: the shape of a report."""
    return {
        "outcome": {"status": "success", "securing_pass_paranoia_counts": None},
        "rip": {
            "rip_completed": True,
            "rip_completed_tracks": 3,
            "rip_completed_total": 3,
            "accuraterip_disc_id": "00000672-0000130b-14000603",
            "drive": "PIONEER  BD-RW   BDR-209D",
            "read_offset_correction": 667,
            "read_offset_check": {
                "state": "matches",
                "accuraterip_reconfirms": "not_determined",
            },
        },
        "ctdb": None,
        "paranoia_counts": {"READ": 3750},
        "tracks": [_track(n) for n in (1, 2, 3)],
    }


def _codes(report: dict[str, Any]) -> list[str]:
    block = accuraterip_submission_block(report)
    refusals = block["refusals"]
    assert isinstance(refusals, list)
    assert block["eligible"] is (not refusals)
    return [str(r["code"]) for r in refusals]


def test_the_values_are_the_ones_a_real_log_printed() -> None:
    text = evidence(_ROUND37).read_text(encoding="utf-8")
    block = build_report(parse_cyanrip_log(text))["accuraterip_submission"]

    printed_id = re.search(r"AccurateRip ID:\s+(\S+)", text)
    assert printed_id is not None
    disc = block["disc_id"]
    assert f"{disc['id1']}-{disc['id2']}-{disc['cddb']}" == printed_id.group(1).lower()
    for version, key in (("v1", "crc_v1"), ("v2", "crc_v2")):
        printed = re.findall(
            rf"^\s+(?:Accurip|AccurateRip) {version}:\s+([0-9A-F]{{8}})", text, re.M
        )
        assert len(printed) == 14, "the log prints one per track of a 14-track disc"
        assert [row[key] for row in block["tracks"]] == printed
    printed_450 = re.findall(
        r"^\s+(?:Accurip|AccurateRip) 450:\s+([0-9A-F]{8})", text, re.M
    )
    kept = [r["crc_frame_450"] for r in block["tracks"] if r["crc_frame_450"]]
    assert kept == printed_450 and len(kept) == 1
    (why,) = block["not_known"]
    assert "frame 450" in why and "did not match" in why
    assert block["audio_tracks"] == 14


def test_every_report_carries_it_with_exactly_the_declared_fields() -> None:
    text = evidence(_ROUND37).read_text(encoding="utf-8")
    block = build_report(parse_cyanrip_log(text))["accuraterip_submission"]
    assert set(block) == set(AccurateRipSubmissionBlock.__annotations__)
    for row in block["tracks"]:
        assert set(row) == set(AccurateRipSubmissionTrackBlock.__annotations__)
    assert (block["sent"], block["not_sent_because"]) == (False, NOT_SENT_BECAUSE)


def test_the_rip_eac_sent_wrongly_would_be_refused_here() -> None:
    """Round 40's rip: track 5 read wrong, and its good audio came from CTDB."""
    report = json.loads(evidence(_ROUND40).read_text(encoding="utf-8"))
    codes = _codes(report)
    assert REJECTED in codes and REPAIRED in codes
    assert OFFSET_NOT_PROVEN not in codes and VALUE_MISSING not in codes
    assert NO_SECOND_WITNESS not in codes, "track 5 is refused once, as rejected"


def test_a_clean_rip_is_fit_without_a_ctdb_check() -> None:
    block = accuraterip_submission_block(_fit())
    assert block["eligible"] is True and block["refusals"] == []
    assert block["sent"] is False, "fit is not sent"
    assert (block["drive"], block["read_offset"]) == ("PIONEER  BD-RW   BDR-209D", 667)


@pytest.mark.parametrize("kind", ["reads_agree", "ctdb"])
def test_a_disc_accuraterip_does_not_have_is_fit_when_a_second_witness_agrees(
    kind: str,
) -> None:
    report = _fit()
    for track in report["tracks"]:
        track.update(accuraterip_verified=False, proof={"kind": kind, "line": ""})
    assert _codes(report) == []


def _with(path: str, value: object) -> dict[str, Any]:
    report = copy.deepcopy(_fit())
    *parents, last = path.split(".")
    at: Any = report
    for part in parents:
        at = at[int(part)] if part.isdigit() else at[part]
    at[last] = value
    return report


@pytest.mark.parametrize(
    ("path", "value", "code"),
    [
        ("outcome.status", "cancelled", NOT_FINISHED),
        ("rip.rip_completed_tracks", 2, NOT_WHOLE_DISC),
        ("tracks.1.paranoia_counts", {"READERR": 1}, READ_ERRORS),
        ("tracks.1.record", {"repaired": True}, REPAIRED),
        ("tracks.1.record", {"kind": "chase_attempt"}, CHOSEN_BY_DATABASE),
        ("tracks.1.record", None, CHOICE_NOT_DETERMINED),
        ("tracks.1.accuraterip_contradiction", "differs", REJECTED),
        ("tracks.1.proof", {"kind": "none", "line": ""}, NO_SECOND_WITNESS),
        ("tracks.1.proof", None, NO_SECOND_WITNESS),
        ("rip.read_offset_check", {"state": "drive_not_listed"}, OFFSET_NOT_PROVEN),
        ("rip.read_offset_check", None, OFFSET_NOT_PROVEN),
        ("rip.accuraterip_disc_id", None, VALUE_MISSING),
        ("rip.accuraterip_disc_id", "00000672-0000130b", VALUE_MISSING),
        ("tracks.1.accuraterip", {"v1": None, "v2": None}, VALUE_MISSING),
        ("tracks", [], NOT_DETERMINED),
    ],
)
def test_each_rule_refuses_by_itself(path: str, value: object, code: str) -> None:
    assert _codes(_with(path, value)) == [code]


def test_a_match_in_this_rip_proves_the_offset_of_a_drive_not_on_the_list() -> None:
    check = {"state": "drive_not_listed", "accuraterip_reconfirms": "confirmed"}
    assert _codes(_with("rip.read_offset_check", check)) == []


def test_a_data_track_is_left_out() -> None:
    report = _fit()
    report["tracks"].append(
        _track(4, data_crc32="0BADF00D", accuraterip=None, proof={"kind": "none"})
    )
    report["rip"].update(rip_completed_tracks=4, rip_completed_total=4)
    block = accuraterip_submission_block(report)
    assert block["audio_tracks"] == 3 and block["eligible"] is True


_JSON: Final[st.SearchStrategy[object]] = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=8),
    lambda inner: (
        st.lists(inner, max_size=3)
        | st.dictionaries(
            st.sampled_from(sorted({*_fit(), *_fit()["rip"], *_track(1), "kind"})),
            inner,
            max_size=5,
        )
    ),
    max_leaves=20,
)


@given(_JSON)
def test_never_raises_and_never_says_sent(report: object) -> None:
    block = accuraterip_submission_block(report)
    assert set(block) == set(AccurateRipSubmissionBlock.__annotations__)
    assert block["sent"] is False and block["eligible"] is False
    json.dumps(block)


# --- nothing sends it ---------------------------------------------------------

#: AccurateRip's address as the one reader of it spells it, with or without `www.`.
_AR_DOMAIN: Final[str] = ACCURATERIP_HOST.removeprefix("www.").lower()


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module or "")
    return names


def test_the_record_can_reach_no_network() -> None:
    names = _imports(_SRC / "accuraterip_submission.py")
    assert "platterpus.ctdb.submission_eligibility" in names, "the walk found them"
    allowed = {
        "__future__",
        "re",
        "collections.abc",
        "typing",
        "platterpus.ctdb.submission_eligibility",
        "platterpus.read_offset_check",
        "platterpus.track_proof",
    }
    assert names <= allowed, "this module builds a record; a sender is another word"


def test_nothing_that_knows_accuraterips_address_sends_it_a_body() -> None:
    """A request with ``data=`` or a method other than GET is how one would go out."""
    knowing = [
        path
        for path in sorted(_SRC.rglob("*.py"))
        if _AR_DOMAIN in path.read_text(encoding="utf-8").lower()
    ]
    assert _SRC / "adapters" / "accuraterip_db.py" in knowing, "the reader is found"
    for path in knowing:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                sent = {k.arg for k in node.keywords} & {"data", "json", "files"}
                name = ast.unparse(node.func)
                if name.endswith(("Request", "urlopen", "request", "post", "put")):
                    assert not sent and len(node.args) <= 1, (path.name, node.lineno)
                    assert not name.endswith((".post", ".put")), (path.name, name)


def test_only_the_report_reads_the_record() -> None:
    users = {
        path.relative_to(_SRC).as_posix()
        for path in _SRC.rglob("*.py")
        if "platterpus.accuraterip_submission" in _imports(path)
    }
    assert users == {"rip_report.py"}


def test_there_is_no_setting_that_would_send_it() -> None:
    names = {name for name in Config.__dataclass_fields__ if "submit" in name}
    assert names == {"ctdb_submit_after_rip"}, "CTDB's, which is shut by its own gate"
