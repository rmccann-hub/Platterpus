"""Every test run records its time per section and sets it against its estimate
(TASKS R263; the owner, 2026-12-04: *"we need to record timing for all our tests
when we run them otherwise, to at least compare to the estimate"*).

The comparison reads the report's own JSON, as a filed bundle is read back, so
it is held to "never raises" over any input; the run records it whole; and the
script that learns the per-section figures from filed runs re-derives today's
table from the run it was copied from.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any

import pytest
from evidence_paths import evidence
from hypothesis import given, settings
from hypothesis import strategies as st
from test_uiscript_rip_verbs import _window

from platterpus import read_rate
from platterpus.config import Config
from platterpus.uiscript import run_estimate, run_lengths, run_timing
from platterpus.uiscript.report import render
from platterpus.uiscript.run_estimate import MEASURED_FROM, MEASURED_OTHER_S
from platterpus.uiscript.script import parse

_REPO = Path(__file__).resolve().parent.parent
_SCRIPT = _REPO / "scripts" / "refresh_run_estimate.py"


def _step(
    source: str, elapsed: float, ended: str, outcome: str = "pass"
) -> dict[str, Any]:
    return {
        "source": source,
        "elapsed_s": elapsed,
        "ended_at": ended,
        "outcome": outcome,
    }


_STEPS = [
    _step("log --- A. first ---", 0.0, "2026-12-04T20:00:00+00:00"),
    _step("cyanrip -l 3", 120.0, "2026-12-04T20:02:00+00:00"),
    _step("log --- B. a disc change ---", 0.0, "2026-12-04T20:02:00+00:00"),
    _step("swap-disc 720 the damaged disc", 840.0, "2026-12-04T20:16:00+00:00"),
    _step("expect-tracks 5+", 30.0, "2026-12-04T20:16:30+00:00"),
    _step("log --- C. declined ---", 0.0, "2026-12-04T20:16:30+00:00"),
    _step("cyanrip -l 5", 0.0, "2026-12-04T20:16:30+00:00", "skipped"),
]
_ESTIMATE = run_timing.estimate_block(
    [
        ("A", 125.0, ""),
        ("B", 25.0, ""),
        ("C", 300.0, "no length is known for track(s) [18]"),
    ],
    line=0,
    sentence="Run estimate (full): about …",
)


def test_each_section_is_set_against_its_estimate_and_a_swap_is_yours() -> None:
    timing = run_timing.compare(_ESTIMATE, _STEPS)
    rows = {row.name: row for row in timing.rows}
    a = rows["A"]
    assert a.actual is not None and a.actual.run_s == 120.0
    assert a.actual.started_at == "2026-12-04T20:00:00+00:00"
    assert a.actual.ended_at == "2026-12-04T20:02:00+00:00"
    assert a.inside is True and a.ratio == 120.0 / 125.0
    b = rows["B"]
    assert b.actual is not None
    assert b.actual.run_s == 30.0 and b.actual.person_s == 840.0, (
        "a swap read as the drive's"
    )
    assert b.inside is True
    c = rows["C"]
    assert c.actual is not None and not c.actual.ran, (
        "a section that never ran is not 0 s"
    )
    assert c.inside is None and c.not_counted
    assert timing.person_s == 840.0 and timing.run_s == 150.0
    summary = timing.summary()
    assert summary.startswith("Estimated "), summary
    assert (
        "took 2 min (inside), for the sections that ran (1 estimated" in summary
        and "plus 14 min of your disc changes" in summary
    )
    table = "\n".join(timing.table())
    assert "did not run" in table and "14 min yours" in table


def test_a_run_with_no_estimate_still_records_what_it_took() -> None:
    timing = run_timing.compare(None, _STEPS)
    assert timing.low_s is None and timing.run_s == 150.0
    assert timing.summary().startswith("No estimate was recorded; took 2 min")


def test_the_sections_ranges_add_up_to_the_runs_range() -> None:
    """The console's sentence and the report's TIMING block are one estimate: a
    run timed at the test rig's speed has a wider range, and its sections must
    carry that range too, or the summary says "under" for a run that was inside
    what the person was told."""
    figure = run_estimate.estimate_run(
        parse("log --- A. x ---\nselect-tracks 1\nrip\nlog --- B. y ---\nwait 300"),
        run_size="full",
        config=Config(),
        track_lengths={1: 3600.0},
        rate=run_lengths.speed_for(None),
        tick_s=0.0,
        wait_cap_s=600.0,
    )
    block = run_timing.estimate_block(
        [(s.name, s.seconds, s.uncounted) for s in figure.sections],
        line=0,
        sentence="",
        spread=run_estimate.spread(figure),
    )
    rows = block["sections"]
    assert isinstance(rows, list) and len(rows) == 2
    low, high = run_estimate.figure_range(figure)
    assert sum(r["low_s"] for r in rows) == pytest.approx(low, abs=0.2)
    assert sum(r["high_s"] for r in rows) == pytest.approx(high, abs=0.2)
    assert low < figure.low_s * run_timing.SPREAD_LOW, "the premise: a wider range"


_JSONISH = st.recursive(
    st.none()
    | st.booleans()
    | st.floats(allow_nan=True, allow_infinity=True)
    | st.integers()
    | st.text(max_size=30),
    lambda children: (
        st.lists(children, max_size=5)
        | st.dictionaries(
            st.sampled_from(
                [
                    "source",
                    "elapsed_s",
                    "ended_at",
                    "outcome",
                    "sections",
                    "section",
                    "low_s",
                    "high_s",
                    "not_counted",
                ]
            ),
            children,
            max_size=6,
        )
    ),
    max_leaves=25,
)


@settings(max_examples=300, deadline=None)
@given(estimate=_JSONISH, steps=_JSONISH)
def test_the_comparison_never_raises_on_any_filed_shape(
    estimate: object, steps: object
) -> None:
    timing = run_timing.compare(estimate, steps)
    json.dumps(timing.as_dict())
    timing.table()
    timing.summary()


def test_a_run_records_its_estimate_as_numbers_and_its_time_per_section(
    qapp: Any, process_until: Any
) -> None:
    """Typed in the console or pre-built, every run: the start's estimate per
    section in `estimates`, each step on the clock, and the comparison in the
    report's JSON and its transcript."""
    from platterpus.uiscript.runner import ScriptRunner

    win = _window()
    win._read_rate_for_current_drive = lambda: read_rate.seed_for(
        "PIONEER BD-RW BDR-209D"
    )
    runner = ScriptRunner(win)
    finished: list[Any] = []
    runner.finished.connect(finished.append)
    runner.start(
        parse("log --- A. one ---\nwait 0.1\nlog --- B. two ---\nwait 0.1"), source="x"
    )
    assert process_until(lambda: bool(finished))
    report = finished[0]
    data = report.as_dict()
    [first] = data["estimates"]
    assert first["from_line"] == 0
    assert [row["section"] for row in first["sections"]] == ["A", "B"]
    assert all(step["ended_at"] for step in data["steps"])
    timing = data["timing"]
    assert timing["timing_version"] == run_timing.TIMING_VERSION
    assert [s["section"] for s in timing["sections"]] == ["A", "B"]
    assert all(s["actual"]["ran"] for s in timing["sections"])
    assert timing["summary"].startswith("Estimated ")
    assert "TIMING (estimate against what each section took):" in render(report)


def test_the_learning_script_re_derives_todays_table_from_its_filed_run(
    tmp_path: Path,
) -> None:
    filed = evidence(MEASURED_FROM)
    done = subprocess.run(
        [sys.executable, str(_SCRIPT), "--check", str(filed)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "MEASURED_OTHER_S: Final[dict[str, float]] = {" in done.stdout
    # A bundle is read in place; a table that differs is said and exits 1.
    report = json.loads(filed.read_text(encoding="utf-8"))
    report["steps"].append({"source": "log --- ZZ. new ---", "elapsed_s": 0.0})
    report["steps"].append({"source": "expect-tracks 2+", "elapsed_s": 42.0})
    bundle = tmp_path / "run.tar.gz"
    payload = json.dumps(report).encode("utf-8")
    with tarfile.open(bundle, "w:gz") as tar:
        info = tarfile.TarInfo("run/report.json")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
    differs = subprocess.run(
        [sys.executable, str(_SCRIPT), "--check", str(bundle)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert differs.returncode == 1, differs.stdout + differs.stderr
    assert "section 'ZZ': only in the runs (42 s)" in differs.stdout
    assert len(MEASURED_OTHER_S) >= 20, "floor: the table is the filed run's"


# --- A repeated block's steps carry their run's label (TASKS R438) ------------


def test_a_repeated_blocks_sections_are_timed_as_their_own() -> None:
    """The Full acceptance run of 2026-12-25: the disc loop's steps are recorded as
    `[disc1] log --- Z8. … ---`, and its table said that 25 sections did not run,
    gave their hours to Z7, and counted waiting for a disc as the test's time."""
    steps = [
        _step("log --- Z7. every other disc ---", 0.0, "2026-12-25T16:00:00+00:00"),
        _step(
            "run-block discloop ×6 as disc: run 1 of 6, disc1",
            0.0,
            "2026-12-25T16:00:00+00:00",
        ),
        _step("[disc1] log --- Z8. census ---", 0.0, "2026-12-25T16:00:00+00:00"),
        _step("[disc1] next-disc 720", 3600.0, "2026-12-25T17:00:00+00:00"),
        _step("[disc1] cyanrip -N -I", 30.0, "2026-12-25T17:00:30+00:00"),
        _step("[disc1] log --- N6. a rescue ---", 0.0, "2026-12-25T17:00:30+00:00"),
        _step("[disc1] rip", 900.0, "2026-12-25T17:15:30+00:00"),
        _step("[disc2] log --- Z8. census ---", 0.0, "2026-12-25T17:15:30+00:00"),
        _step("[disc2] next-disc 720", 60.0, "2026-12-25T17:16:30+00:00"),
        _step("[disc2] cyanrip -N -I", 25.0, "2026-12-25T17:16:55+00:00"),
    ]
    rows = {row.name: row for row in run_timing.section_actuals(steps)}
    assert list(rows) == ["Z7", "Z8", "N6"]
    assert rows["Z8"].ran and rows["Z8"].run_s == 55.0, "both runs, the work only"
    assert rows["Z8"].person_s == 3660.0, "waiting for a disc is a person's time"
    assert rows["N6"].ran and rows["N6"].run_s == 900.0
    assert rows["Z7"].run_s == 0.0 and rows["Z7"].person_s == 0.0


def test_the_full_runs_estimate_and_its_record_name_the_same_sections() -> None:
    """The shipped script, its loop written out, as the run records it: every
    section the estimate prices is one the record can find, and the other way."""
    from platterpus.uiscript.find_script import packaged_scripts_dir
    from platterpus.uiscript.run_block import expand_run_blocks

    text = (packaged_scripts_dir() / "fullacceptance.txt").read_text(encoding="utf-8")
    steps = expand_run_blocks(parse(text)).steps
    assert any(step.source.startswith("[disc6] ") for step in steps), "no loop"
    figure = run_estimate.estimate_run(
        steps,
        run_size="full",
        config=Config(),
        track_lengths={},
        rate=None,
        tick_s=0.05,
        wait_cap_s=60.0,
    )
    priced = {section.name for section in figure.sections if section.name}
    recorded = {
        row.name
        for row in run_timing.section_actuals(
            [_step(s.source, 1.0, "2026-12-25T16:00:00+00:00") for s in steps]
        )
        if row.name
    }
    assert priced == recorded and {"Z8", "N6", "Z18", "F", "R"} <= priced
