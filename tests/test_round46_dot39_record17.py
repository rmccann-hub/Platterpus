# SPDX-License-Identifier: GPL-3.0-only
"""``cyanrip-diagnostics/17``, read into the rip report (the fork's round 46 lap 3 S8).

``.39`` rebuilt moves the ``-j`` record to ``/17``, additions only:

* per track ``stopped_on_request`` (``between_reads``, ``during_read``,
  ``before_a_whole_read`` or null) and ``stopped_read`` (``{"read", "began",
  "us"}`` or null), ``cyanrip@b01dfff0:src/diagnostics.c:1002-1020``;
* on each entry of ``reads[]``, ``times``: one ``{"read", "began", "us"}`` per
  whole read that gave the checksum, in read order, or null when memory for one
  could not be had (``:1084-1102``).

The layout below is the fork's own, from ``cyanrip@b01dfff0:tests/diagrecord.c``
(its ``test_reads`` and the stopped read the lap's S8 quotes), put into the rows
of their filed ``/15`` golden record (``tests/fixtures/
cyanrip_fork_diagnostics15_golden_dot37.json``). Both forms are read: a ``/16``
record, which lacks every key, reads as ``not_present`` throughout.

And the *unreadable on this drive* row (TASKS R49), which said *"cyanrip times a
track's reads together, not each read"*, gives each read's own time where the
record has them, numbered as cyanrip numbers its reads.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Final

import pytest

from platterpus.error_positions import report_block
from platterpus.isrc_provenance import parse_isrcs
from platterpus.reread_limit import STOPPED_BY_REPEAT_LIMIT, RereadLimitStop
from platterpus.unreadable_track import judge
from platterpus.unreadable_words import eac_row
from platterpus.unreadable_words import report_block as unreadable_block

_GOLDEN: Final[Path] = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "cyanrip_fork_diagnostics15_golden_dot37.json"
)

#: `tests/diagrecord.c`'s two reads at `b01dfff0`, verbatim but for `block_crcs`
#: and `file`, which this test does not read: read 1 and 3 gave `0BADF00D`, read
#: 4 gave `CAFEF00D`, the read kept.
_READS: Final[list[dict[str, Any]]] = [
    {
        "eac_crc": "0BADF00D",
        "count": 2,
        "last_read": 3,
        "kept": False,
        "accurip_v1": "00000001",
        "accurip_v2": "FFFFFFFF",
        "block_crcs": None,
        "file": None,
        "times": [
            {"read": 1, "began": "2027-01-15T08:00:00Z", "us": 1000000},
            {"read": 3, "began": "2027-01-15T08:00:10Z", "us": 2500000},
        ],
    },
    {
        "eac_crc": "CAFEF00D",
        "count": 1,
        "last_read": 4,
        "kept": True,
        "accurip_v1": "0000000A",
        "accurip_v2": "0000000B",
        "block_crcs": None,
        "file": None,
        "times": [{"read": 4, "began": "2027-01-15T08:00:13Z", "us": 900000}],
    },
]
#: The lap's S8 example of a read stopped midway.
_STOPPED_READ: Final[dict[str, Any]] = {
    "read": 3,
    "began": "2027-01-15T08:01:00Z",
    "us": 1234567,
}


def _record(schema: str = "cyanrip-diagnostics/17", *, v17: bool = True) -> str:
    data = json.loads(_GOLDEN.read_text(encoding="utf-8"))
    data["schema"] = schema
    rows = data["rip"]["track_state"]
    if v17:
        rows[0]["reads"] = copy.deepcopy(_READS)
        rows[0]["stopped_on_request"] = None
        rows[0]["stopped_read"] = None
        rows[1]["stopped_on_request"] = "during_read"
        rows[1]["stopped_read"] = dict(_STOPPED_READ)
        rows[2]["stopped_on_request"] = "before_a_whole_read"
        rows[2]["stopped_read"] = {"read": 1, "began": "2027-01-15T08:02:00Z", "us": 5}
        rows[2]["reads"] = None
    return json.dumps(data)


def _rows(text: str) -> list[dict[str, Any]]:
    block = report_block(parse_isrcs(text))
    rows = block["tracks"]
    assert len(rows) == 3, "floor: the golden record's three tracks were read"
    return [dict(row) for row in rows]


def test_each_read_carries_its_own_time() -> None:
    one = _rows(_record())[0]
    first, kept = one["distinct_reads"]
    assert first["times"] == [
        {"read": 1, "began": "2027-01-15T08:00:00Z", "us": 1000000},
        {"read": 3, "began": "2027-01-15T08:00:10Z", "us": 2500000},
    ]
    assert kept["times"] == [{"read": 4, "began": "2027-01-15T08:00:13Z", "us": 900000}]
    assert first["times_state"] == kept["times_state"] == "read"
    assert first["times_complete"] and kept["times_complete"]


def test_the_stop_and_the_read_it_stopped_are_carried() -> None:
    one, two, three = _rows(_record())
    assert (one["stopped_on_request"], one["stopped_on_request_state"]) == (
        None,
        "not_stated",
    )
    assert (one["stopped_read"], one["stopped_read_state"]) == (None, "not_stated")
    assert (two["stopped_on_request"], two["stopped_on_request_state"]) == (
        "during_read",
        "read",
    )
    assert two["stopped_read"] == _STOPPED_READ
    assert two["stopped_read_state"] == "read"
    assert three["stopped_on_request"] == "before_a_whole_read"
    assert three["distinct_reads"] is None  # null `reads`: never read whole


def test_a_record_before_17_reads_as_not_present() -> None:
    for row in _rows(_record("cyanrip-diagnostics/16", v17=False)):
        assert row["stopped_on_request_state"] == "not_present"
        assert row["stopped_read_state"] == "not_present"
        assert row["stopped_on_request"] is None and row["stopped_read"] is None
        for read in row["distinct_reads"] or ():
            assert (read["times"], read["times_state"]) == (None, "not_present")


@pytest.mark.parametrize(
    ("value", "state", "kept"),
    [
        ("on a whim", "unrecognised", "on a whim"),
        (7, "unrecognised", None),
        ("between_reads", "read", "between_reads"),
    ],
)
def test_a_word_outside_the_three_is_kept_and_never_guessed(
    value: object, state: str, kept: object
) -> None:
    data = json.loads(_record())
    data["rip"]["track_state"][1]["stopped_on_request"] = value
    row = _rows(json.dumps(data))[1]
    assert (row["stopped_on_request"], row["stopped_on_request_state"]) == (kept, state)


def test_unreadable_times_are_said_and_never_filled() -> None:
    data = json.loads(_record())
    data["rip"]["track_state"][0]["reads"][0]["times"] = [{"read": 0, "us": "x"}, 5]
    data["rip"]["track_state"][0]["reads"][1]["times"] = None
    data["rip"]["track_state"][1]["stopped_read"] = {"read": 2, "began": None, "us": 1}
    one, two, _ = _rows(json.dumps(data))
    first, kept = one["distinct_reads"]
    assert first["times"] == [{"read": None, "began": None, "us": None}]
    assert (first["times_state"], first["times_complete"]) == ("read", False)
    assert (kept["times"], kept["times_state"]) == (None, "not_stated")
    assert two["stopped_read"] == {"read": 2, "began": None, "us": 1}
    assert two["stopped_read_state"] == "unrecognised"


# --- R49's Unreadable: row, each read's own time ----------------------------------


class _Track:
    """The parsed read the album keeps, as `unreadable_track.judge` reads it."""

    number = 1
    copy_crc = "CAFEF00D"
    other_reads = ()
    rip_count = 3
    extraction_elapsed_seconds = 4.4
    paranoia_counts = {"SKIP": 40, "READERR": 2}
    secure_rerip_converged = False
    secure_rerip_limit_stop = RereadLimitStop(
        kind=STOPPED_BY_REPEAT_LIMIT, repeat_limit_reads=3
    )
    accuraterip_v1 = None
    accuraterip_v2 = None
    accuraterip_offset = None
    is_data = False
    status = "ripped with errors"


def _album_row(with_times: bool) -> dict[str, Any]:
    row = _rows(_record())[0]
    row["skips"], row["read_errors"], row["counts_from"] = 40, 2, "counters"
    if not with_times:
        for read in row["distinct_reads"]:
            read["times"], read["times_state"] = None, "not_present"
    return row


def test_the_unreadable_row_gives_each_read_its_own_time() -> None:
    verdict = judge(_Track(), album_row=_album_row(with_times=True))
    assert verdict is not None, "floor: the track is judged unreadable"
    row = eac_row(verdict)
    assert "each read timed by cyanrip's record" in row
    assert "0BADF00D (read 1 1 s, read 3 2.5 s)" in row
    # 0.9 s, never `0:00:00`: a short read keeps its own digits (S21's shape).
    assert "CAFEF00D (read 4 0.9 s, kept)" in row
    assert "times a track's reads together" not in row
    seen = unreadable_block(verdict)["passes"][0]["seen"]  # type: ignore[index]  # judged above
    assert seen[0]["each"] == [
        {"read": 1, "seconds": 1.0},
        {"read": 3, "seconds": 2.5},
    ]


def test_without_the_record_s_times_the_row_says_they_were_timed_together() -> None:
    verdict = judge(_Track(), album_row=_album_row(with_times=False))
    assert verdict is not None
    row = eac_row(verdict)
    assert "(cyanrip times a track's reads together, not each read)" in row
    assert "read 1 " not in row
    seen = unreadable_block(verdict)["passes"][0]["seen"]  # type: ignore[index]  # judged above
    assert all(entry["each"] == [] for entry in seen)
