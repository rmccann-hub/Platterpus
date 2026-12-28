# SPDX-License-Identifier: GPL-3.0-only
"""The saved answer to "does this drive slow down when asked?" (TASKS R457)."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import speed_answer
from platterpus.speed_answer import (
    FIRMWARE_CHANGED,
    IGNORES,
    NOT_CHECKED,
    NOT_DETERMINED,
    OBEYS,
    SpeedAnswer,
)

DAY = "2026-12-28T15:00:00+00:00"
OBEYED = SpeedAnswer(OBEYS, 33.8, 4.0, release="1.34", measured_at=DAY)
IGNORED = SpeedAnswer(IGNORES, 8.6, 8.6, release="1.34", measured_at=DAY)
UNKNOWN = SpeedAnswer(NOT_DETERMINED, why=speed_answer.WHY_SHORT, release="1.34")
NO_FIRMWARE = replace(IGNORED, release="")
REFUSED = replace(IGNORED, why=speed_answer.WHY_REFUSED)
#: It went down to its own lowest speed; and the two sides of what counts as 4x.
AT_8X = replace(OBEYED, at_asked_x=8.0)
AT_5_2X = replace(OBEYED, at_asked_x=5.2)
AT_5_3X = replace(OBEYED, at_asked_x=5.3)
NAN = float("nan")


@pytest.mark.parametrize(
    ("answer", "release", "state", "due", "obeys"),
    [
        (None, "1.34", NOT_CHECKED, True, None),
        (OBEYED, "1.34", OBEYS, False, True),
        (IGNORED, "1.34", IGNORES, False, False),
        (UNKNOWN, "1.34", NOT_DETERMINED, True, None),
        # A new firmware: neither answer holds, and the check is due again.
        (OBEYED, "1.50", FIRMWARE_CHANGED, True, None),
        (IGNORED, "1.50", FIRMWARE_CHANGED, True, None),
        # Nothing to compare the firmware with: the answer stands.
        (IGNORED, "", IGNORES, False, False),
        (NO_FIRMWARE, "1.50", IGNORES, False, False),
        # It went down to its own lowest speed, 8x: not worth asking for 4x and 2x.
        (AT_8X, "1.34", OBEYS, False, None),
        (AT_5_2X, "1.34", OBEYS, False, True),
        (AT_5_3X, "1.34", OBEYS, False, None),
    ],
)
def test_what_holds_now(
    answer: SpeedAnswer | None, release: str, state: str, due: bool, obeys: bool | None
) -> None:
    assert speed_answer.state_now(answer, release) == state
    assert speed_answer.check_due(answer, release) is due
    assert speed_answer.drive_obeys(answer, release) is obeys


@pytest.mark.parametrize(
    ("answer", "release", "says"),
    [
        (None, "", "not checked yet"),
        (OBEYED, "1.34", "yes: 33.8× by itself, 4.0× when asked for 4×"),
        (IGNORED, "1.34", "no: 8.6× by itself and still 8.6× when asked for 4×"),
        (OBEYED, "1.50", "not checked yet with the drive's new firmware"),
        (
            UNKNOWN,
            "1.34",
            "not determined: this disc is too short for the check; "
            "a full-length CD works",
        ),
        (
            AT_8X,
            "1.34",
            "yes: 33.8× by itself, 8.0× when asked for 4×, which is probably its slowest",
        ),
        (
            REFUSED,
            "1.34",
            "no: 8.6× by itself and still 8.6× when asked for 4× "
            "(the drive answered the request with an error)",
        ),
    ],
)
def test_the_words(answer: SpeedAnswer | None, release: str, says: str) -> None:
    assert speed_answer.words(answer, release) == says


def test_the_answer_survives_the_file() -> None:
    for answer in (OBEYED, IGNORED, UNKNOWN):
        stored = json.loads(json.dumps(speed_answer.to_dict(answer)))
        assert speed_answer.from_dict(stored) == answer
    assert speed_answer.to_dict(None) is None


@pytest.mark.parametrize(
    "change",
    [
        {"state": "perhaps"},
        {"state": None},
        {"own_x": None},
        {"at_asked_x": "4"},
        {"own_x": NAN},
        {"own_x": 10**400},
        {"own_x": True},
        {"at_asked_x": -4.0},
        {"asked_x": "4"},
        {"asked_x": True},
        {"asked_x": 0},
    ],
)
def test_a_damaged_answer_is_dropped_so_the_check_runs_again(
    change: dict[str, object],
) -> None:
    stored = {**(speed_answer.to_dict(OBEYED) or {}), **change}
    assert speed_answer.from_dict(stored) is None


def test_the_report_records_what_the_rip_could_use() -> None:
    block = speed_answer.report_block(IGNORED, "1.34")
    assert block == {
        "answer": IGNORES,
        "asked_speed_x": 4,
        "own_speed_x": 8.6,
        "speed_when_asked_x": 8.6,
        "why": None,
        "firmware": "1.34",
        "checked_at": DAY,
        "ripper": None,
    }
    assert speed_answer.report_block(IGNORED, "1.50")["answer"] == FIRMWARE_CHANGED
    none = speed_answer.report_block(None, "1.34")
    assert none["answer"] == NOT_CHECKED
    assert {v for k, v in none.items() if k != "answer"} == {None}


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=60),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(), inner),
    max_leaves=8,
)


@given(
    raw=_JSON
    | st.fixed_dictionaries(
        {
            "state": st.sampled_from([OBEYS, IGNORES, NOT_DETERMINED]) | _JSON,
            "own_x": _JSON,
            "at_asked_x": _JSON,
            "asked_x": st.integers(1, 99) | _JSON,
            "why": _JSON,
            "release": _JSON,
        }
    ),
    release=st.text(max_size=20),
)
def test_reading_and_saying_an_answer_never_raises(raw: object, release: str) -> None:
    answer = speed_answer.from_dict(raw)
    assert speed_answer.words(answer, release)
    assert speed_answer.report_block(answer, release)["answer"]
    assert speed_answer.drive_obeys(answer, release) in (True, False, None)
    if answer is not None:
        assert speed_answer.from_dict(speed_answer.to_dict(answer)) == answer
