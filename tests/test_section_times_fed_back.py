"""R355's quick fix: the run estimate fed from real section times.

The one-disc Full acceptance run of 2026-12-10 took 4 to 5 hours over section
R, five default whole-disc rips, against an estimate of 1.5 to 2: the model
prices a rip's album pass at the drive's measured speed, and an R rip also
re-reads and chases the tracks AccurateRip does not verify, which no per-rip
figure can know in advance. So every run records what each section took over
the model's figure (`section_history`), and the next estimate multiplies each
section by the median of its recent ratios; before this machine has run R, the
filed measurement stands in.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from platterpus.config import Config
from platterpus.rip_estimate import ReadRate
from platterpus.uiscript import run_estimate, section_history, step_costs
from platterpus.uiscript.estimate_verbs import EstimateVerbsMixin
from platterpus.uiscript.find_script import packaged_scripts_dir
from platterpus.uiscript.report import Outcome, RunReport, StepRecord
from platterpus.uiscript.run_block import expand_run_blocks
from platterpus.uiscript.script import parse
from platterpus.uiscript.section_history import SectionKey

#: About the owner's drive on 2026-12-10: at its 14x cap the reference disc read
#: at about 3x (TASKS R255: 2.5x to 3.6x), a third of a second per second.
_OWNERS_RATE = ReadRate(3600.0, 1200.0, 10)

_R_TITLE = "five default whole-disc rips in a row"


def _full_steps() -> list:  # type: ignore[type-arg]  # Step list from the parser
    text = (packaged_scripts_dir() / "fullacceptanceonedisc.txt").read_text(
        encoding="utf-8"
    )
    return expand_run_blocks(parse(text)).steps


def _r_seconds(factors: dict[str, float] | None) -> float:
    est = run_estimate.estimate_run(
        _full_steps(),
        run_size="full",
        config=Config(),
        track_lengths=step_costs.reference_lengths(),
        rate=_OWNERS_RATE,
        tick_s=0.12,
        wait_cap_s=600.0,
        section_factors=factors,
    )
    return next(s.seconds for s in est.sections if s.name == "R")


def test_section_r_was_estimated_far_below_what_it_took_and_now_is_not() -> None:
    """The symptom, reproduced on the script and a drive at the owner's speed:
    the model put R near the 1.5 to 2 h the run showed; with the seed fed back
    its main figure lands inside the 4 to 5 h the run took (to the estimate's
    own spread, 0.8 to 1.2 of the main figure)."""
    model = _r_seconds(None)
    # The range the run showed is the main figure times 0.8 to 1.2.
    assert 1.5 * 3600 <= model * 1.2 and model * 0.8 <= 2.0 * 3600, (
        f"floor: R's model is {model / 3600:.2f} h"
    )
    factors = section_history.factors_for(_full_steps())
    assert factors == {"R": 2.6}
    fed = _r_seconds(factors)
    assert 4.0 * 3600 <= fed * 1.2 and fed * 0.8 <= 5.0 * 3600, fed / 3600


def test_a_factor_is_counted_apart_and_named_in_the_log() -> None:
    steps = parse("log --- A. one ---\nwait 600\nlog --- B. two ---\nwait 300\n")
    plain = run_estimate.estimate_run(
        steps,
        run_size="full",
        config=Config(),
        track_lengths={},
        rate=None,
        tick_s=0.0,
        wait_cap_s=600.0,
    )
    fed = run_estimate.estimate_run(
        steps,
        run_size="full",
        config=Config(),
        track_lengths={},
        rate=None,
        tick_s=0.0,
        wait_cap_s=600.0,
        section_factors={"A": 2.0, "C": 9.0},
    )
    assert fed.learned_s == 600.0
    assert fed.low_s == plain.low_s + 600.0 and fed.high_s == plain.high_s + 600.0
    by_name = {s.name: s for s in fed.sections}
    assert (by_name["A"].seconds, by_name["A"].factor) == (1200.0, 2.0)
    assert (by_name["B"].seconds, by_name["B"].factor) == (300.0, 1.0)
    assert fed.learned == (("A", 2.0),)
    assert "A x2.00" in run_estimate.detail(fed)


def test_learned_times_replace_the_seed_and_are_matched_by_title() -> None:
    steps = parse(f"log --- R. {_R_TITLE} ---\nwait 1\nlog --- C. other ---\n")
    history = [
        {"sections": [{"code": "R", "title": _R_TITLE, "ratio": r}]}
        for r in (3.0, 1.2, 1.4, 9.0, 1.3, 1.1)
    ]
    # The median of the last five: 1.2, 1.4, 9.0, 1.3, 1.1 -> 1.3.
    assert section_history.factors_for(steps, history) == {"R": 1.3}
    # Another script's R, by another title, is not this section.
    other = parse("log --- R. something else ---\nwait 1\n")
    assert section_history.factors_for(other, history) == {}
    # Clamped: one run that hung is not a model.
    hung = [{"sections": [{"code": "R", "title": _R_TITLE, "ratio": 40.0}]}]
    assert section_history.factors_for(steps, hung) == {
        "R": section_history.FACTOR_CEILING
    }
    junk = [{"sections": "x"}, {"sections": [None, {"code": "R"}]}, {}]
    assert section_history.factors_for(steps, junk) == {"R": 2.6}


def test_a_ratio_is_against_the_model_and_short_sections_are_not_kept() -> None:
    keys = [SectionKey("R", _R_TITLE), SectionKey("S", "s"), SectionKey("R", "x")]
    rows = section_history.history_rows(
        keys, {"R": 6000.0, "S": 30.0}, {"R": 16200.0, "S": 600.0}
    )
    assert [(r["code"], r["ratio"]) for r in rows] == [("R", 2.7)]


def test_a_finished_run_records_its_section_times(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The feed-back's first half, end to end through the mixin the runner
    calls as it saves a run: R took 4.5 h against a model of 1.75 h."""
    history = tmp_path / "history.jsonl"
    monkeypatch.setattr(section_history, "history_path", lambda: history)
    figure = run_estimate.RunEstimate(
        "full",
        5,
        5,
        6300.0,
        6300.0,
        "",
        0.0,
        0.0,
        0.0,
        (),
        None,
        sections=(
            run_estimate.SectionCost("R", 0, 6300.0),
            run_estimate.SectionCost("Z7", 1, 900.0, waits_on_a_person=True),
        ),
    )
    report = RunReport(started_at="2026-12-10T00:00:00+00:00", app_version="0")
    report.steps = [
        StepRecord(1, f"log --- R. {_R_TITLE} ---", Outcome.PASS),
        StepRecord(2, "rip", Outcome.PASS, elapsed_s=16200.0),
        StepRecord(3, "log --- Z7. census ---", Outcome.PASS),
        StepRecord(4, "swap-disc 720 until-none x", Outcome.INFO, elapsed_s=3000.0),
    ]
    runner = SimpleNamespace(
        _run_figure=figure,
        _report=report,
        _steps=parse(f"log --- R. {_R_TITLE} ---\nrip\nlog --- Z7. census ---\n"),
        _run_size="full",
    )
    EstimateVerbsMixin._record_section_times(runner)  # type: ignore[arg-type]  # a stand-in runner
    lines = [json.loads(x) for x in history.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 1
    assert lines[0]["sections"] == [
        {
            "code": "R",
            "title": _R_TITLE,
            "ratio": 2.571,
            "model_s": 6300.0,
            "actual_s": 16200.0,
        }
    ], "a section that waited on a person is not a model to learn from"
    # The second half: the next estimate reads it.
    assert section_history.factors_for(
        runner._steps, section_history.read_lines(history)
    ) == {"R": 2.571}


def test_the_history_reader_never_raises(tmp_path: Path) -> None:
    path = tmp_path / "h.jsonl"
    assert section_history.read_lines(path) == []
    path.write_text('not json\n[1]\n{"sections": []}\n', encoding="utf-8")
    assert section_history.read_lines(path) == [{"sections": []}]
    assert section_history.append_line(tmp_path / "d" / "h.jsonl", {"a": 1})
