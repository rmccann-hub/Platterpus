"""A test run's results by section and severity (TASKS R165, third point).

The severity of a section is `docs/testing.md`'s, fixed before the section first
runs. The program keeps a copy to print beside the results, so the first tests here
hold the copy to the document, in both directions; the rest are what a reader sees.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from evidence_paths import evidence
from hypothesis import given
from hypothesis import strategies as st
from test_rig_scripts import _declared_severities
from test_unknown_disc_acceptance import _declared as _unknown_severities

from platterpus.uiscript import section_results as sr
from platterpus.uiscript.report import Outcome, RunReport, StepRecord, render

#: A Full acceptance run filed as evidence: 430 steps, none failed (0.7.104).
_FILED_RUN = "docs/handshake/artifactsround32/round32fullscriptreport.json"


def _steps(*rows: tuple[str, str]) -> list[dict[str, object]]:
    """Step records from ``(source, outcome)``, numbered from line 1."""
    return [
        {"line_no": n, "source": source, "outcome": outcome}
        for n, (source, outcome) in enumerate(rows, start=1)
    ]


def _heading(code: str) -> str:
    """A graded section's own first line, as the shipped script has it."""
    title = next(title for c, title in sr.declared() if c == code)
    return f"log --- {code}. {title} ---"


# --- The severities are the document's -------------------------------------------


def test_the_severities_are_the_documents_and_no_others() -> None:
    assert len(sr.FULL_SEVERITY) >= 90 and len(sr.UNKNOWN_DISC_SEVERITY) >= 6
    assert dict(sr.FULL_SEVERITY) == _declared_severities()
    assert dict(sr.UNKNOWN_DISC_SEVERITY) == _unknown_severities()


def test_a_code_in_both_tables_has_one_severity() -> None:
    """A graded section is one row by its code, whichever table named it."""
    both = sr.FULL_SEVERITY.keys() & sr.UNKNOWN_DISC_SEVERITY.keys()
    assert len(both) >= 6
    for code in both:
        assert sr.FULL_SEVERITY[code] == sr.UNKNOWN_DISC_SEVERITY[code], code


def test_every_graded_section_is_found_in_a_shipped_script() -> None:
    """Its title is what a run is matched by, so a section with none is never graded."""
    assert {code for code, _ in sr.declared()} == set(sr.FULL_SEVERITY)


# --- What a run reads as ------------------------------------------------------------


def _filed() -> list[dict[str, Any]]:
    steps = json.loads(evidence(_FILED_RUN).read_text(encoding="utf-8"))["steps"]
    assert len(steps) == 430
    return list(steps)


def test_a_real_runs_failures_are_told_apart_by_what_a_release_needs() -> None:
    """The filed run, with one step made to fail in F and one in D."""
    steps = _filed()
    clean = sr.section_results(steps).sentence()
    assert clean == (
        "Sections a release must pass: 0 of 19 failed. "
        "Sections that are only recorded: 0 of 3 failed."
    )
    broken = []
    for code in ("F", "D"):
        start = next(
            i for i, s in enumerate(steps) if s["source"].startswith(f"log --- {code}.")
        )
        row = next(s for s in steps[start + 1 :] if s["outcome"] == "pass")
        row["outcome"] = "fail"
        broken.append(row["line_no"])
    found = sr.section_results(steps)
    assert found.sentence() == (
        "Sections a release must pass: 1 of 19 failed (F). "
        "Sections that are only recorded: 1 of 3 failed (D)."
    )
    lines = found.table()
    must = next(i for i, line in enumerate(lines) if line.startswith("A RELEASE MUST"))
    only = next(i for i, line in enumerate(lines) if line.startswith("THESE ARE ONLY"))
    assert must < only
    assert lines[must + 1].startswith("  ✖ F. ") and f"L{broken[0]}" in lines[must + 1]
    assert lines[only + 1].startswith("  ✖ D. ") and f"L{broken[1]}" in lines[only + 1]
    assert lines[-1].startswith("A failure that is only recorded still counts when")


@pytest.mark.parametrize(
    ("outcomes", "verdict"),
    [
        (["pass", "info"], "passed"),
        (["info"], "passed"),
        (["pass", "fail"], "failed"),
        (["blocked", "error"], "failed"),
        (["pass", "blocked"], "unfinished"),
        (["pass", "skipped"], "unfinished"),
        (["unreachable"], "not_run"),
        ([], "not_run"),
    ],
)
def test_the_verdict_of_a_section(outcomes: list[str], verdict: str) -> None:
    """Stopped short is not a pass, and neither is a section that never ran."""
    steps = _steps((_heading("F"), "pass"), *(("rip", o) for o in outcomes))
    (row,) = sr.section_results(steps).rows
    assert (row.code, row.severity, row.verdict) == ("F", sr.ARCHIVAL, verdict)


def test_a_section_a_smaller_run_leaves_out_did_not_run() -> None:
    steps = _steps(
        (_heading("F"), "pass"), ("run-size full", "pass"), ("rip", "skipped")
    )
    steps[-1]["declined_by_size"] = True
    found = sr.section_results(steps)
    assert found.rows[0].verdict == "not_run"
    assert found.sentence() == "Sections a release must pass: 0 of 1 failed, 1 not run."
    assert "  - not run: F" in found.table()


def test_another_scripts_section_does_not_borrow_a_severity_by_its_letter() -> None:
    found = sr.section_results(
        _steps(("log --- F. my own idea ---", "pass"), ("rip", "fail"))
    )
    assert found.rows[0].severity is None
    assert found.sentence() == ""
    assert found.table() == [
        "RESULTS BY SECTION",
        "NOT GRADED (no severity was decided for these): 1 of 1 failed (F)",
        "  ✖ F. my own idea: 1 of 2 step(s) failed (L2)",
    ]


def test_a_section_run_once_per_disc_is_one_row() -> None:
    steps = _steps(
        (f"[disc1] {_heading('Z8')}", "pass"),
        ("[disc1] record-disc-census", "pass"),
        (f"[disc2] {_heading('Z8')}", "pass"),
        ("[disc2] record-disc-census", "fail"),
    )
    (row,) = sr.section_results(steps).rows
    assert (row.code, row.steps, row.verdict) == ("Z8", 4, "failed")


def test_a_failure_before_the_first_section_is_not_lost() -> None:
    steps = _steps(("set output_format flac", "fail"), (_heading("A"), "pass"))
    table = "\n".join(sr.section_results(steps).table())
    assert f"✖ {sr.BEFORE}: 1 of 1 step(s) failed (L1)" in table


# --- Where it is written -------------------------------------------------------------


def _report() -> RunReport:
    return RunReport(
        started_at="2026-12-28T00:00:00+00:00",
        app_version="0",
        steps=[
            StepRecord(1, _heading("F"), Outcome.PASS),
            StepRecord(2, "rip", Outcome.FAIL, "no disc"),
        ],
    )


def test_the_transcript_and_the_report_carry_it() -> None:
    report = _report()
    text = render(report)
    assert "A RELEASE MUST PASS THESE (archival): 1 of 1 failed (F)" in text
    assert text.index("RESULTS BY SECTION") < text.index("RESULT: ")
    block = report.as_dict()["section_results"]
    assert isinstance(block, dict)
    json.dumps(block)
    assert block["version"] == sr.SECTION_RESULTS_VERSION
    assert block["sections"][0]["severity"] == sr.ARCHIVAL
    assert block["sections"][0]["failed_lines"] == [2]


def test_a_script_with_no_sections_gets_no_table() -> None:
    report = RunReport("t", "0", steps=[StepRecord(1, "wait 1", Outcome.PASS)])
    assert "RESULTS BY SECTION" not in render(report)


def test_the_closing_box_and_the_manifest_say_it(qapp: Any) -> None:
    from conftest import stop_window_threads
    from test_ui_main_window import _make_window

    window = _make_window(qapp)
    try:
        said = "Sections a release must pass: 1 of 1 failed (F)."
        assert window._acceptance_run_headline(_report()).endswith(said)
        assert window._acceptance_run_facts(_report())["run by section"] == said
        other = window._acceptance_run_facts(RunReport("t", "0"))
        assert other["run by section"] == "no section with a severity"
    finally:
        stop_window_threads(window)
        window.deleteLater()


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=12),
    lambda inner: (
        st.lists(inner, max_size=3)
        | st.dictionaries(st.text(max_size=6), inner, max_size=3)
    ),
    max_leaves=6,
)
_SOURCE = st.sampled_from(
    ["log --- F. x ---", "log --- . ---", "rip", "", "[d1] log ---"]
)
_STEP = st.fixed_dictionaries(
    {},
    optional={
        "source": _SOURCE | _JSON,
        "outcome": st.sampled_from([str(o) for o in Outcome]) | _JSON,
        "line_no": _JSON,
        "declined_by_size": _JSON,
    },
)


@given(st.lists(_STEP | _JSON, max_size=8) | _JSON)
def test_no_filed_report_makes_it_raise(steps: Any) -> None:
    found = sr.section_results(steps)
    assert all(isinstance(line, str) for line in found.table())
    assert isinstance(found.sentence(), str)
    json.dumps(found.as_dict())
