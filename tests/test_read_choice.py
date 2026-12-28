# SPDX-License-Identifier: GPL-3.0-only
"""A read kept because a database matched it is no new evidence for one (TASKS R472)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import verdict
from platterpus.accuraterip_submission import accuraterip_submission_block
from platterpus.ctdb.submission_eligibility import submission_eligibility
from platterpus.deps.fork_source import AR_GUIDED_CONVERGENCE_BUILDS
from platterpus.read_choice import (
    CHOSEN_BY_A_DATABASE,
    NOT_CHOSEN_BY_A_DATABASE,
    ReadChoices,
    read_choices,
)
from platterpus.track_record import RECORD_KINDS

_ROUND40: Path = (
    Path(__file__).parent / "fixtures/evidence/docs/handshake/artifactsround40"
)


def _report(kind: object = "first_read", **more: object) -> dict[str, Any]:
    return {
        "log_creator": "cyanrip 0.9.4-rc3+platterpus.41 (platterpus-fork-g178ed48)",
        "tracks": [{"number": 1, "record": {"kind": kind, "repaired": False}}],
        **more,
    }


def _retried(because: object, converged: object) -> dict[str, Any]:
    entry = {"track": 1, "replaced_because": because, "converged": converged}
    return {"read_speed": {"retried_tracks": [entry]}}


def test_every_way_a_read_can_be_kept_has_been_judged() -> None:
    """The family, not the two cases found: a new kind of record, or a new reason to
    keep a re-read, fails here until somebody says who chose the read."""
    assert CHOSEN_BY_A_DATABASE | NOT_CHOSEN_BY_A_DATABASE == RECORD_KINDS
    assert not CHOSEN_BY_A_DATABASE & NOT_CHOSEN_BY_A_DATABASE
    assert len(CHOSEN_BY_A_DATABASE) >= 3, "floor"
    reasons = {
        value
        for name, value in vars(verdict).items()
        if name.startswith("REREAD_KEPT_FOR_")
    }
    assert reasons == {"accuraterip", "converged"}, "the second is the reads' own"


@pytest.mark.parametrize(
    ("kind", "kept_because", "reads_agreed", "chosen"),
    [
        ("first_read", None, None, False),
        ("reread", None, None, False),
        ("not_verified", None, None, False),
        # The repair rule's own, not counted twice.
        ("repaired_from_ctdb", None, None, False),
        ("kept_at_limit_for_accuraterip", None, None, True),
        ("accuraterip_guided_convergence", None, None, True),
        ("chase_attempt", None, None, True),
        # A later pass replaced the first read. AccurateRip's reason alone is the
        # database choosing; reads that agreed would have been kept in silence.
        ("reread", "accuraterip", False, True),
        ("reread", "accuraterip", None, True),
        ("reread", "accuraterip", True, False),
        ("reread", "converged", True, False),
    ],
)
def test_who_chose_the_read(
    kind: str, kept_because: str | None, reads_agreed: bool | None, chosen: bool
) -> None:
    more = {} if kept_because is None else _retried(kept_because, reads_agreed)
    assert read_choices(_report(kind, **more)) == ReadChoices((1,) if chosen else ())


@pytest.mark.parametrize("kind", [None, "", "a_kind_from_later", ["reread"], 3])
def test_a_read_the_report_does_not_explain_is_unknown(kind: object) -> None:
    assert read_choices(_report(kind)) == ReadChoices(unknown=(1,))


def test_a_reread_by_a_build_we_cannot_read_is_unknown() -> None:
    later = f"cyanrip 0.9.4-rc3+platterpus.{max(AR_GUIDED_CONVERGENCE_BUILDS) + 1}"
    assert read_choices(_report("reread", log_creator=later)).unknown == (1,)
    assert read_choices(_report("first_read", log_creator=later)) == ReadChoices()
    assert read_choices(_report("reread", log_creator="cyanrip 0.9.3")) == ReadChoices()


def test_a_data_track_is_in_no_database() -> None:
    report = _report()
    report["tracks"].append({"number": 2, "data_crc32": "0B1C2D3E", "record": None})
    assert read_choices(report) == ReadChoices()


def test_a_real_report_names_the_tracks_a_database_chose() -> None:
    """Round 40's second repeat rip: the numbers are read from the file's own rows,
    and both submissions refuse it for them."""
    report = json.loads((_ROUND40 / "round40fullrepeatrip2report.json").read_text())
    named = tuple(
        t["number"]
        for t in report["tracks"]
        if t["record"]["kind"] in CHOSEN_BY_A_DATABASE
    )
    assert named, "floor: the fixture has one"
    assert read_choices(report) == ReadChoices(chosen=named)
    assert "kept because a database matched it" in submission_eligibility(report).reason
    assert "kept because a database matched it" in str(
        accuraterip_submission_block(report)["reason"]
    )


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=6),
    lambda inner: (
        st.lists(inner, max_size=3)
        | st.dictionaries(
            st.sampled_from(
                ["tracks", "read_speed", "retried_tracks", "track", "number", "record"]
                + ["kind", "replaced_because", "converged", "data_crc32", "log_creator"]
            ),
            inner,
            max_size=4,
        )
    ),
    max_leaves=25,
)


@given(_JSON | st.fixed_dictionaries({"tracks": st.lists(_JSON, max_size=4)}))
def test_it_never_raises(report: object) -> None:
    choices = read_choices(report)
    tracks = report.get("tracks") if isinstance(report, dict) else None
    listed = len(tracks) if isinstance(tracks, list) else 0
    assert len(choices.chosen) + len(choices.unknown) <= listed
