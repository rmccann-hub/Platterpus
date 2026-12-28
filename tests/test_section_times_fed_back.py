"""The run estimate fed from real section times (TASKS R355, R194).

The one-disc Full acceptance run of 2026-12-10 took 4 to 5 hours over section
R, five default whole-disc rips, against an estimate of 1.5 to 2: the model
prices a rip's album pass at the drive's measured speed, and an R rip also
re-reads and chases the tracks AccurateRip does not verify, which no per-rip
figure can know in advance. So every run records what each section took over
the model's figure (`section_history`), and the next estimate multiplies each
section by the median of its recent ratios. Before this machine has run a
section, the test rig's own runs stand in, worked out again here from the rig's
filed history.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path
from types import SimpleNamespace

import pytest
from evidence_paths import evidence

from platterpus.config import Config
from platterpus.read_rate import ReadRate
from platterpus.uiscript import (
    prebuilt,
    run_estimate,
    run_lengths,
    section_history,
    step_costs,
)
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


#: The rig's history after four runs, 2026-12-16 to 2026-12-22.
_FILED_HISTORY = (
    "docs/handshake/artifactsround46/round46onedisc1222runsectiontimes.jsonl"
)
#: The fifth run's ratios, 2026-12-23, from
#: ``artifactsround47/round47onedisc1223runsectiontimes.jsonl``. Its file starts
#: afresh, because the app's data folder had been cleared the day before.
_FIFTH_RUN = {"F": 2.226, "N": 1.737, "R": 1.955, "Z9": 1.812}


def test_the_stand_ins_are_what_the_rigs_five_runs_took() -> None:
    """Each stand-in is the median of the filed ratios, and the sections that
    have one are exactly the long ones that ran well over the model, so a new
    long section that does the same cannot be left out quietly."""
    lines = section_history.read_lines(evidence(_FILED_HISTORY))
    assert len(lines) == 4, "floor: the filed history was not read"
    seen: dict[SectionKey, list[tuple[float, float]]] = {}
    for line in lines:
        rows = line["sections"]
        assert isinstance(rows, list)
        for row in rows:
            key = SectionKey(row["code"], row["title"])
            seen.setdefault(key, []).append((row["ratio"], row["model_s"]))
    worked_out = {}
    for key, rows in seen.items():
        ratios = [ratio for ratio, _model in rows]
        if key.code in _FIFTH_RUN:
            ratios.append(_FIFTH_RUN[key.code])
        long = statistics.median(model for _ratio, model in rows) >= 900
        if long and statistics.median(ratios) >= 1.4:
            worked_out[key] = statistics.median(ratios)
    assert section_history.SEEDS == pytest.approx(worked_out, abs=0.005)


def test_every_stand_in_names_a_section_of_the_one_disc_script() -> None:
    """A section renamed in the script would lose its stand-in without a word."""
    keys = set(section_history.section_keys(_full_steps()))
    assert set(section_history.SEEDS) <= keys


@pytest.mark.parametrize(
    ("test", "section", "took_s"),
    [
        # What the section doing the same work took on 2026-12-23, alone, from
        # `round47onedisc1223scriptreport.json`'s timing block.
        ("repeatrips", "R", 13270.3),
        ("securereread", "N", 7022.4),
        ("closeconsole", "Z9", 2533.4),
    ],
)
def test_a_single_test_is_as_long_as_the_same_work_in_the_full_run(
    test: str, section: str, took_s: float
) -> None:
    """TASKS R194: five default rips are five default rips under either heading.
    Repeat rips was listed without the time its re-reads take."""
    entry = prebuilt.PREBUILT_BY_NAME[test]
    text, problem = entry.text()
    assert not problem
    steps = expand_run_blocks(parse(text)).steps
    stood_in = {
        key.code
        for seed in map(
            section_history.stand_in_key, section_history.section_keys(steps)
        )
        if (key := seed) is not None
    }
    assert stood_in == {section}
    low, high = run_estimate.figure_range(
        run_lengths.estimate_text(text, entry.size, None)
    )
    assert low <= took_s <= high, (low, took_s, high)


def test_a_section_learned_here_beats_the_same_work_elsewhere() -> None:
    steps = parse("log --- repeat rip a: one default whole-disc rip ---\nwait 1\n")
    [key] = section_history.section_keys(steps)
    r = {"code": "R", "title": _R_TITLE, "ratio": 1.8}
    own = {"code": key.code, "title": key.title, "ratio": 1.2}
    assert section_history.factors_for(steps, [{"sections": [r]}]) == {key.code: 1.8}
    assert section_history.factors_for(steps, [{"sections": [r, own]}]) == {
        key.code: 1.2
    }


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
    assert factors["R"] == section_history.SEEDS[SectionKey("R", _R_TITLE)]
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
    assert section_history.factors_for(steps, junk) == {
        "R": section_history.SEEDS[SectionKey("R", _R_TITLE)]
    }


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


#: Section P3 of the owner's one-disc run of 2026-12-27: two sections under one
#: letter, whose model figures were 363 s and 72.8 s and whose times add to 174.6.
_P3_FIRST = "R16 CC2: -H -E (forced de-emphasis)"
_P3_SECOND = "R16 CC2: -H -W (de-emphasis disabled), the control"
_P3_SCRIPT = (
    f"log --- P3. {_P3_FIRST} ---\nwait 1\nlog --- P3. {_P3_SECOND} ---\nwait 1\n"
)
#: What 0.7.143 kept for it: both times over the second's figure alone.
_P3_KEPT_WRONG = {
    "code": "P3",
    "title": _P3_FIRST,
    "ratio": 2.399,
    "model_s": 72.8,
    "actual_s": 174.6,
}


def test_two_sections_under_one_letter_are_judged_together(tmp_path: Path) -> None:
    """TASKS R467: P3 took 3 minutes and was estimated at 11 to 17, because the
    row kept for it divided both sections' time by one's figure."""
    history = tmp_path / "h.jsonl"
    figure = run_estimate.RunEstimate(
        "full",
        0,
        0,
        0.0,
        0.0,
        "",
        0.0,
        0.0,
        0.0,
        (),
        None,
        sections=(
            # A factor already applied to the shown figure is taken off again.
            run_estimate.SectionCost("P3", 0, 726.0, factor=2.0),
            run_estimate.SectionCost("P3", 2, 145.6, factor=2.0),
        ),
    )
    report = RunReport(started_at="2026-12-27T13:38:21+00:00", app_version="0")
    report.steps = [
        StepRecord(1, f"log --- P3. {_P3_FIRST} ---", Outcome.PASS),
        StepRecord(2, "cyanrip -H -E", Outcome.PASS, elapsed_s=90.0),
        StepRecord(3, f"log --- P3. {_P3_SECOND} ---", Outcome.PASS),
        StepRecord(4, "cyanrip -H -W", Outcome.PASS, elapsed_s=84.6),
    ]
    steps = parse(_P3_SCRIPT)
    assert section_history.record_run(figure, report, steps, "full", history) == 1
    [line] = section_history.read_lines(history)
    assert line["sections"] == [
        {
            "code": "P3",
            "title": _P3_FIRST,
            "ratio": 0.401,
            "model_s": 435.8,
            "actual_s": 174.6,
            "parts": 2,
        }
    ]
    # The next estimate learns from it, and not from the rows kept wrong before.
    wrong = {"sections": [_P3_KEPT_WRONG]}
    floor = section_history.FACTOR_FLOOR
    assert section_history.factors_for(steps, [wrong] * 4 + [line]) == {"P3": floor}
    assert section_history.factors_for(steps, [wrong] * 5) == {}


def test_a_letter_with_a_part_that_has_no_figure_is_not_learned_from() -> None:
    """Its time would be both parts', over the figure of one."""
    parts = (
        run_estimate.SectionCost("P3", 0, 363.0),
        run_estimate.SectionCost("P3", 2, 72.8, uncounted="its reads have no price"),
        run_estimate.SectionCost("P5", 4, 900.0),
    )
    figure = SimpleNamespace(sections=parts)
    assert section_history._model_by_code(figure) == {"P5": 900.0}  # type: ignore[arg-type]  # only its sections are read


def test_the_full_run_really_has_two_sections_under_one_letter() -> None:
    """The case above is the shipped script's, not an invented one."""
    codes = [key.code for key in section_history.section_keys(_full_steps())]
    assert codes.count("P3") == 2


def test_the_history_reader_never_raises(tmp_path: Path) -> None:
    path = tmp_path / "h.jsonl"
    assert section_history.read_lines(path) == []
    path.write_text('not json\n[1]\n{"sections": []}\n', encoding="utf-8")
    assert section_history.read_lines(path) == [{"sections": []}]
    assert section_history.append_line(tmp_path / "d" / "h.jsonl", {"a": 1})
