# SPDX-License-Identifier: GPL-3.0-only
"""TASKS R164: ``build_report`` on inputs nobody wrote an example for.

*Never raises* alone would prove nothing here: ``build_report`` catches everything
and answers a three-key envelope saying the report could not be built, so that claim
holds even if every report came out empty. What a user loses is the report. So the
first property asks for the REAL one: whatever a damaged ripper log parses to, the
report is built, says what schema it is, and can be written as JSON. The second hands
rubbish to each optional argument, where the envelope is a fair answer and an
exception is not.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Final

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.rip_report import REPORT_SCHEMA_VERSION, build_report

_LOG: Final[list[str]] = (
    (
        Path(__file__).resolve().parents[1]
        / "output_reference"
        / "cyanrip_fork_flac"
        / "cyanrip_fork_police_classics.log"
    )
    .read_text(encoding="utf-8")
    .splitlines()
)

#: What can happen to one line of a log: it is lost, printed twice, cut short, or its
#: value is something no build prints. The value kinds are the ones that have broken a
#: reader before: empty, not a number, negative, and past Python's 4,300-digit limit.
_VALUES: Final[tuple[str, ...]] = ("", "nan", "-1", "9" * 5000, "\x00\u202e", "none")
_damage = st.lists(
    st.tuples(
        st.integers(0, len(_LOG) - 1),
        st.sampled_from(("drop", "twice", "cut", "value")),
        st.sampled_from(_VALUES),
    ),
    min_size=1,
    max_size=25,
)


def _damaged(edits: list[tuple[int, str, str]]) -> str:
    lines: dict[int, list[str]] = {i: [line] for i, line in enumerate(_LOG)}
    for at, kind, value in edits:
        line = _LOG[at]
        lines[at] = {
            "drop": [],
            "twice": [line, line],
            "cut": [line[: len(line) // 2]],
            "value": [line.split(":", 1)[0] + ": " + value],
        }[kind]
    return "\n".join(x for i in sorted(lines) for x in lines[i])


def _is_a_real_report(report: dict[str, object]) -> None:
    assert "error" not in report, "the report fell back to its empty envelope"
    assert report["schema_version"] == REPORT_SCHEMA_VERSION
    json.dumps(report)


def test_the_undamaged_log_gives_a_report_with_its_tracks() -> None:
    """The floor: the property below is about this log, so this log must be read."""
    report = build_report(parse_cyanrip_log("\n".join(_LOG)))
    _is_a_real_report(report)
    assert len(report["tracks"]) >= 10


@settings(max_examples=60, deadline=None)
@given(edits=_damage)
def test_a_damaged_log_still_gives_a_real_report(
    edits: list[tuple[int, str, str]],
) -> None:
    _is_a_real_report(build_report(parse_cyanrip_log(_damaged(edits))))


@settings(max_examples=60, deadline=None)
@given(text=st.text(max_size=400))
def test_any_text_at_all_still_gives_a_real_report(text: str) -> None:
    _is_a_real_report(build_report(parse_cyanrip_log(text)))


_junk = st.one_of(
    st.none(), st.booleans(), st.integers(), st.text(max_size=8), st.lists(st.none())
)
_ARGUMENTS: Final[tuple[str, ...]] = (
    "ctdb_result",
    "flac_verify_result",
    "transcode_result",
    "derived_verify_result",
    "cover_art_result",
    "tagging_result",
    "read_speed",
    "secure_rerip",
    "eta_trace",
    "checksums",
    "audio_md5",
    "timing",
    "debug_log",
    "outcome",
    "settings",
    "disc",
    "environment",
    "gates",
    "log_parse",
    "disc_track_total",
    "artifacts",
    "ripper_log_verification",
    "offset_lookup",
    "verification_cut_short",
    "ripper_diagnostics",
    "derived_extras_result",
    "kernel_link",
)


def test_every_optional_argument_is_in_the_list() -> None:
    import inspect

    taken = set(inspect.signature(build_report).parameters) - {
        "rip_log",
        "generated_at",
    }
    assert taken == set(_ARGUMENTS)


@pytest.mark.parametrize("name", _ARGUMENTS)
@settings(max_examples=12, deadline=None)
@given(value=_junk)
def test_rubbish_in_one_argument_never_raises(name: str, value: object) -> None:
    report = build_report(parse_cyanrip_log("\n".join(_LOG[:60])), **{name: value})  # type: ignore[arg-type]  # the wrong type is the point
    assert report["schema_version"] == REPORT_SCHEMA_VERSION
