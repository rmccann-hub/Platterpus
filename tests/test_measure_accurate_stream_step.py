# SPDX-License-Identifier: GPL-3.0-only
"""TASKS R342: the Full acceptance run's `--measure-accurate-stream` drive step.

The fork's HW-30 and our cell in the shared commands table: one drive step sends
`.38`'s flag, to a build whose provider contract lists it, through the route the
rip argv chokepoint allows (a gated `cyanrip` placeholder whose line then passes
the same sanitiser and chokepoint every scripted argv passes), never from an app
rip. `record-accurate-stream` then reads the line the step printed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import pytest
from test_argv_surface_agreement import contract_flags

from platterpus.adapters.cyanrip_backend import assert_metadata_lookup_disabled
from platterpus.adapters.drive_flags_args import (
    MEASURE_ACCURATE_STREAM_FLAG,
    assert_no_measure_accurate_stream,
    measure_accurate_stream_args_for_build,
)
from platterpus.adapters.rip_backend import RipError
from platterpus.deps import fork_source
from platterpus.uiscript.accurate_stream_verbs import grade, measured_line
from platterpus.uiscript.find_script import packaged_scripts_dir
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.run_block import expand_run_blocks
from platterpus.uiscript.script import expand_identity, parse, sanitise_cyanrip_args

_ARTIFACTS: Final[Path] = (
    Path(__file__).resolve().parent.parent / "docs/handshake/inbound/artifacts"
)
_TAG_37: Final[str] = "platterpus-fork-ga815ed3"
_TAG_38: Final[str] = "platterpus-fork-g6366c07"
_TAG_39: Final[str] = "platterpus-fork-gb01dfff"
_TAG_40: Final[str] = "platterpus-fork-g9559c6f"
#: `.41`, round 48's build, approved by it, and `FORK_PIN` from its close.
_TAG_41: Final[str] = "platterpus-fork-g178ed48"
#: `.42`, round 49's build under review, released after round 48 closed.
_TAG_42: Final[str] = "platterpus-fork-g132256a"
_CONTRACTS: Final[dict[str, str]] = {
    "platterpus-fork-g1280aa4": "round-42-lap-01-provider-contract-g11c2d91.md",
    "platterpus-fork-ged95bf2": "round-43-lap-05-provider-contract-g93422c9.md",
    _TAG_37: "round-44-lap-05-provider-contract-g01fbb78.md",
    _TAG_38: "round-45-lap-09-provider-contract-g43349d5.md",
    _TAG_39: "round-46-lap-03-provider-contract-g8e710b4.md",
    _TAG_40: "round-47-lap-01-provider-contract-g4a7b8a6.md",
    _TAG_41: "round-48-lap-01-provider-contract-gb5be292.md",
    _TAG_42: "round-48-lap-09-provider-contract-g153d790.md",
}
_PROBE: Final[list[str]] = [
    "-N",
    "-d",
    "/dev/sr0",
    "-I",
    "(measure-accurate-stream)",
    "(consumer)",
    "(diagnostics)",
]
#: `.38`'s line, in the fork's own words (`accurate_stream_measured.py`).
_MEASURED: Final[str] = (
    "Accurate stream measured: 4 of 4 re-reads lined up byte for byte with the "
    "first read (5 reads of 25 sectors, starting 0 to 4 sectors before LSN 120000, "
    "each after reading 1200 sectors from LSN 120025)"
)


def test_the_set_is_the_builds_whose_contract_lists_the_flag() -> None:
    listing = {
        tag
        for tag, name in _CONTRACTS.items()
        if MEASURE_ACCURATE_STREAM_FLAG in contract_flags(_ARTIFACTS / name)
    }
    assert listing == {_TAG_38, _TAG_39, _TAG_40, _TAG_41, _TAG_42}, "floor: .38 to .42"
    assert fork_source.BUILD_TAGS_ACCEPTING_MEASURE_ACCURATE_STREAM == listing


def test_the_placeholder_sends_the_flag_only_to_a_build_that_lists_it() -> None:
    args, notes = expand_identity(_PROBE, build_tag=_TAG_38)
    assert MEASURE_ACCURATE_STREAM_FLAG in args
    assert not any("measure-accurate-stream" in n for n in notes)
    # ...and the line it builds passes the chokepoint every scripted argv passes.
    assert sanitise_cyanrip_args(args) is None
    assert_metadata_lookup_disabled(["cyanrip", *args])
    for tag in (_TAG_37, "release", "", _TAG_38 + "x"):
        args, notes = expand_identity(_PROBE, build_tag=tag)
        assert MEASURE_ACCURATE_STREAM_FLAG not in args, tag
        assert "(measure-accurate-stream)" not in args, tag
        assert any(
            n.startswith("(measure-accurate-stream) sent nothing") for n in notes
        )
    assert measure_accurate_stream_args_for_build(_TAG_38 + "-dirty") == [
        MEASURE_ACCURATE_STREAM_FLAG
    ]


def test_an_app_rip_still_never_sends_it() -> None:
    """The step is the scripts' route; the app rip's chokepoint still refuses."""
    with pytest.raises(RipError):
        assert_no_measure_accurate_stream(
            ["cyanrip", "-N", MEASURE_ACCURATE_STREAM_FLAG]
        )


def test_the_full_run_sends_it_in_exactly_one_drive_step_then_reads_it() -> None:
    text = (packaged_scripts_dir() / "fullacceptance.txt").read_text(encoding="utf-8")
    steps = expand_run_blocks(parse(text)).steps
    sends = [
        i
        for i, s in enumerate(steps)
        if s.verb == "cyanrip" and "(measure-accurate-stream)" in s.args
    ]
    assert len(sends) == 1, "one drive step, as our cell promises"
    probe = steps[sends[0]]
    assert "-I" in probe.args, "a probe that rips nothing"
    assert "(diagnostics)" in probe.args
    typed = [
        s
        for s in steps
        if s.verb == "cyanrip" and MEASURE_ACCURATE_STREAM_FLAG in s.args
    ]
    assert not typed, "never typed: only the gate sends it"
    after = [s.verb for s in steps[sends[0] + 1 : sends[0] + 3]]
    assert after == ["expect-exit", "record-accurate-stream"]
    header = max(
        i
        for i in range(sends[0])
        if steps[i].verb == "log" and steps[i].joined().startswith("--- ")
    )
    assert steps[header].joined().startswith("--- U3. ")


@pytest.mark.parametrize(
    ("argv", "output", "outcome", "said"),
    [
        (
            ["cyanrip", "-N", "-I", MEASURE_ACCURATE_STREAM_FLAG],
            _MEASURED,
            Outcome.INFO,
            "measured: ",
        ),
        (
            ["cyanrip", "-N", "-I", MEASURE_ACCURATE_STREAM_FLAG],
            "Accurate stream measured: not measured: a disc image has no drive to measure",
            Outcome.INFO,
            "not_measured",
        ),
        (
            ["cyanrip", "-N", "-I", MEASURE_ACCURATE_STREAM_FLAG],
            "Accurate stream measured: something new entirely",
            Outcome.INFO,
            "unrecognised",
        ),
        # Sent and no line: the contract says this cannot happen, so it fails.
        (
            ["cyanrip", "-N", "-I", MEASURE_ACCURATE_STREAM_FLAG],
            "Opening drive...",
            Outcome.FAIL,
            "printed no",
        ),
        # Not sent (a build that does not list it): said, never a finding.
        (
            ["cyanrip", "-N", "-I"],
            "Opening drive...",
            Outcome.INFO,
            "not measured: the step",
        ),
        # No step before: nothing to read.
        ([], "", Outcome.ERROR, "no `cyanrip` step"),
    ],
)
def test_record_accurate_stream_grades_every_answer(
    argv: list[str], output: str, outcome: Outcome, said: str
) -> None:
    got, detail = grade(argv, output)
    assert got is outcome, detail
    assert said in detail


def test_the_line_is_found_among_the_rest_of_the_output() -> None:
    output = f"cyanrip 0.9.4\nAccurate stream: yes\n{_MEASURED}\nTracks:\n"
    found, reading = measured_line(output)
    assert found and reading.state == "measured"
    assert (reading.lined_up, reading.total) == (4, 4)
    assert measured_line("Accurate stream: yes\n") == (False, reading.__class__())


def test_the_verb_is_wired_to_the_runner(qapp: object) -> None:
    from test_uiscript_rip_verbs import _run_one, _window

    win = _window()
    record, _ = _run_one(win, "record-accurate-stream start")
    assert record.outcome is Outcome.ERROR, record.detail
    assert record.detail.startswith("start: no `cyanrip` step")
