"""`.38`'s `Accurate stream measured:` header line, read into the parse and the report.

The fork's round 45 lap 9 S10 says the rebuilt `.38` (`cyanrip@6366c078`) can
measure accurate stream, not only report the drive's declaration: under the
long-only flag `--measure-accurate-stream`, which the app's rips do not send, it
prints one header line at column 0 directly below `Accurate stream:`
(`cyanrip@6366c078:src/cyanrip_log.c:1544-1551`), whose value is built by
`crip_stream_measured_text()` (`cyanrip@6366c078:src/drive_caps.c:420-475`).

**Where the lines come from.** No published artifact carries one yet. Every
shape here is the source's own format string, copied from `drive_caps.c`, filled
in by Python's `%` (which formats `%i` as C's printf does), and set into the
`.26` golden reference directly below its `Accurate stream:` line, where the
source prints it. The constants the source fills in are its own:
`CRIP_STREAM_READS` 5, `CRIP_STREAM_READ_SECTORS` 25, 1176 samples and 6 ms, as
their S10 states them.

Text only; no audio (Critical rule 8).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import accurate_stream_measured as asm
from platterpus.accurate_stream_measured import AccurateStreamMeasured, read_measured
from platterpus.parsers import cyanrip_log
from platterpus.parsers.cyanrip_log import accurate_stream_state, parse_cyanrip_log
from platterpus.rip_report import REPORT_SCHEMA_VERSION, build_report

_FIXTURES: Final[Path] = Path(__file__).parent / "fixtures"
#: `cyanrip@cef0f629:docs/golden-reference.log`, verbatim (see
#: `tests/test_drive_header_and_pregap_searches.py`).
_R36_LOG: Final[Path] = _FIXTURES / "cyanrip_fork_golden_reference_r36.log"
_ACCURATE_LINE: Final[str] = "Accurate stream: unknown (image)\n"

#: The source's format strings (`cyanrip@6366c078:src/drive_caps.c`), copied.
_LABEL: Final[str] = "Accurate stream measured: %s"
#: `:450-452`, with `re-read%s` filled as the source fills it.
_LINED_UP: Final[str] = "%i of %i re-read%s lined up byte for byte with the first read"
#: `:465-466`, `:468-469`, `:471-474`.
_SHIFT: Final[str] = "%s%i started %i sample%s %s"
_NO_MATCH: Final[str] = "; %i matched it at no shift up to %i samples either way"
_AMBIGUOUS: Final[str] = "; %i matched it at more than one shift, so cannot be placed"
_CACHED: Final[str] = (
    "; %i more took under %i ms, faster than a seek, so came from the drive's "
    "cache, and %s not compared"
)
#: `:471-474`: the parenthesis every measured line ends with.
_TRAILER: Final[str] = (
    " (%i reads of %i sectors, starting 0 to %i sectors before LSN %i, each after "
    "reading %i sector%s from LSN %i)"
)
#: `:421-447`: the `not measured:` reasons.
_ALL_CACHED: Final[str] = (
    "not measured: all %i re-reads took under %i ms, faster than a seek, so came "
    "from the drive's cache"
)
#: `:430-431` and `:438-442`, the two reasons that carry a value.
_NO_ROOM: Final[str] = (
    "not measured: the reads need an audio track of %i sectors or more, and the disc "
    "has none"
)
_READ_FAILED: Final[str] = (
    'not measured: libcdio returned "%s" reading %i sector%s at LSN %i'
)
_NO_TRAILER_REASONS: Final[list[str]] = [
    "not measured: a disc image has no drive to measure",
    _NO_ROOM % 1229,
    "not measured: out of memory",
    _READ_FAILED % ("Input/output error", 1, "", 120000),
    _READ_FAILED % ("an error", 25, "s", 120000),
    "not measured: the run was stopped by a signal",
]


def _trailer(span: int = 120_000, flush: int = 1200, flush_lsn: int = 120_025) -> str:
    return _TRAILER % (5, 25, 4, span, flush, "" if flush == 1 else "s", flush_lsn)


def _lined_up(lined: int, compared: int) -> str:
    return _LINED_UP % (lined, compared, "" if compared == 1 else "s")


def _golden() -> str:
    return _R36_LOG.read_text(encoding="utf-8")


def _with_measured(value: str) -> str:
    """The golden reference with the line directly below `Accurate stream:`."""
    text = _golden()
    assert text.count(_ACCURATE_LINE) == 1  # floor: the anchor is there, once
    return text.replace(_ACCURATE_LINE, _ACCURATE_LINE + (_LABEL % value) + "\n", 1)


# --- every form the source prints ----------------------------------------------

_MEASURED: Final[list[tuple[str, AccurateStreamMeasured]]] = [
    # Every re-read lined up.
    (
        _lined_up(4, 4) + _trailer(),
        AccurateStreamMeasured(asm.MEASURED, 4, 4, (), "", 120_000, 1200, 120_025),
    ),
    # One compared: `re-read`, singular.
    (
        _lined_up(1, 1) + _trailer(),
        AccurateStreamMeasured(asm.MEASURED, 1, 1, (), "", 120_000, 1200, 120_025),
    ),
    # Shifts, each once, joined by `, `, then every other clause.
    (
        _lined_up(1, 4)
        + _SHIFT % ("; ", 2, 3, "s", "later")
        + _SHIFT % (", ", 1, 1, "", "earlier")
        + _NO_MATCH % (1, 1176)
        + _AMBIGUOUS % 1
        + _CACHED % (1, 6, "was")
        + _trailer(flush=1),
        AccurateStreamMeasured(
            asm.MEASURED,
            1,
            4,
            (
                "2 started 3 samples later, 1 started 1 sample earlier",
                "1 matched it at no shift up to 1176 samples either way",
                "1 matched it at more than one shift, so cannot be placed",
                "1 more took under 6 ms, faster than a seek, so came from the "
                "drive's cache, and was not compared",
            ),
            "",
            120_000,
            1,
            120_025,
        ),
    ),
    (
        _lined_up(0, 2) + _CACHED % (2, 6, "were") + _trailer(),
        AccurateStreamMeasured(
            asm.MEASURED,
            0,
            2,
            (
                "2 more took under 6 ms, faster than a seek, so came from the "
                "drive's cache, and were not compared",
            ),
            "",
            120_000,
            1200,
            120_025,
        ),
    ),
]


def test_the_case_tables_are_populated() -> None:
    assert len(_MEASURED) >= 4 and len(_NO_TRAILER_REASONS) >= 6  # floor


@pytest.mark.parametrize(("value", "expected"), _MEASURED)
def test_each_measured_form_is_read_into_the_header(
    value: str, expected: AccurateStreamMeasured
) -> None:
    log = parse_cyanrip_log(_with_measured(value))
    assert len(log.tracks) == 3  # floor: the whole log was read
    assert log.ripping_info.accurate_stream_measured == expected
    # The declaration above it is untouched: `Accurate stream:` is anchored and
    # does not take the new line (their S16).
    assert log.ripping_info.accurate_stream_reason == "image"


def test_all_cached_is_not_measured_with_its_span() -> None:
    value = _ALL_CACHED % (4, 6) + _trailer()
    measured = parse_cyanrip_log(
        _with_measured(value)
    ).ripping_info.accurate_stream_measured
    assert measured.state == asm.NOT_MEASURED
    assert measured.reason == (
        "all 4 re-reads took under 6 ms, faster than a seek, so came from the "
        "drive's cache"
    )
    assert (measured.lined_up, measured.total) == (None, None)
    assert (measured.span_lsn, measured.flush_sectors, measured.flush_lsn) == (
        120_000,
        1200,
        120_025,
    )


@pytest.mark.parametrize("value", _NO_TRAILER_REASONS)
def test_each_not_measured_reason_is_kept_in_cyanrips_words(value: str) -> None:
    measured = parse_cyanrip_log(
        _with_measured(value)
    ).ripping_info.accurate_stream_measured
    assert measured.state == asm.NOT_MEASURED
    assert measured.reason == value.removeprefix("not measured: ")
    assert measured.span_lsn is None and measured.lined_up is None


def test_the_anchored_declaration_pattern_does_not_take_the_line() -> None:
    line = _LABEL % (_lined_up(4, 4) + _trailer())
    assert cyanrip_log._ACCURATE_STREAM.match(line) is None
    rules = [r.name for r in cyanrip_log._ALL_LINE_RULES if r.pattern.match(line)]
    assert rules == ["accurate_stream_measured"]
    # And the declaration's own value reader never sees it as a state either.
    assert accurate_stream_state("measured: 4 of 4")[0] != asm.MEASURED


def test_an_app_rip_without_the_flag_reads_not_present() -> None:
    log = parse_cyanrip_log(_golden())
    assert log.ripping_info.accurate_stream_measured == AccurateStreamMeasured()
    block = build_report(log)["rip"]["accurate_stream_measured"]
    assert block["state"] == asm.NOT_PRESENT
    assert block["lined_up"] is None and block["clauses"] == []


# --- the report -----------------------------------------------------------------


def test_the_report_carries_the_measurement_beside_the_declaration() -> None:
    value = _lined_up(3, 4) + _NO_MATCH % (1, 1176) + _trailer()
    report = build_report(parse_cyanrip_log(_with_measured(value)))
    assert report["schema_version"] == REPORT_SCHEMA_VERSION >= 51  # since v51
    rip = report["rip"]
    assert rip["accurate_stream_reason"] == "image"  # the declaration, unchanged
    block = rip["accurate_stream_measured"]
    assert block["state"] == asm.MEASURED
    assert (block["lined_up"], block["total"]) == (3, 4)
    assert block["clauses"] == [
        "1 matched it at no shift up to 1176 samples either way"
    ]
    assert (block["span_lsn"], block["flush_sectors"], block["flush_lsn"]) == (
        120_000,
        1200,
        120_025,
    )
    assert block["reason"] is None and block["unrecognised"] is None
    assert "3 of 4 re-reads lined up" in block["sentence"]


# --- a wording we do not know -----------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "4 of 4 re-reads agreed with the first read",
        "measured: yes",
        "not measured:",
        "4 of four re-reads lined up byte for byte with the first read",
    ],
)
def test_a_variant_wording_is_kept_and_logged(
    value: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="platterpus.accurate_stream_measured"):
        measured = read_measured(value)
    assert measured.state == asm.UNRECOGNISED
    assert measured.unrecognised == value
    assert measured.lined_up is None and measured.reason == ""
    assert any("does not recognise" in r.getMessage() for r in caplog.records)
    assert asm.report_block(measured)["unrecognised"] == value


def test_an_absurd_value_is_bounded() -> None:
    measured = read_measured("9" * 5000 + " END")
    assert measured.state == asm.UNRECOGNISED
    assert measured.unrecognised.endswith("END")
    assert len(measured.unrecognised) < 600


def test_report_block_of_anything_else_is_not_present() -> None:
    assert asm.report_block(None)["state"] == asm.NOT_PRESENT
    assert asm.report_block("text")["state"] == asm.NOT_PRESENT


# --- never raises ---------------------------------------------------------------


@given(st.one_of(st.text(max_size=600), st.integers(), st.none(), st.floats()))
def test_the_reader_never_raises_and_never_invents_a_number(value: object) -> None:
    measured = read_measured(value)
    assert measured.state in asm.STATES
    if measured.state != asm.MEASURED:
        assert measured.lined_up is None and measured.total is None
    asm.report_block(measured)


@given(st.text(max_size=400))
def test_the_parser_never_raises_on_any_value(value: str) -> None:
    parse_cyanrip_log(_with_measured(value.replace("\n", " ").replace("\r", " ")))


@given(
    st.integers(0, 10**9 - 1),
    st.integers(0, 10**9 - 1),
    st.integers(-(10**9) + 1, 10**9 - 1),
    st.integers(0, 10**9 - 1),
    st.integers(-(10**9) + 1, 10**9 - 1),
)
def test_any_measured_numbers_the_source_can_print_read_exactly(
    lined: int, compared: int, span: int, flush: int, flush_lsn: int
) -> None:
    measured = read_measured(
        _lined_up(lined, compared) + _trailer(span, flush, flush_lsn)
    )
    assert (measured.state, measured.lined_up, measured.total) == (
        asm.MEASURED,
        lined,
        compared,
    )
    assert (measured.span_lsn, measured.flush_sectors, measured.flush_lsn) == (
        span,
        flush,
        flush_lsn,
    )
