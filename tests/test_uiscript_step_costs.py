"""The prices a section nobody measured is timed with, and the tests' lengths
worked out from them (TASKS R263).

Each price is re-derived from the filed Full acceptance runs, through their
fixtures; each test's length in the Run tests list is the run estimate of its
own script, so the list, the size question and the console say one figure; and
the sentence a person reads names no section code (the log's does).
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

import pytest
from evidence_paths import evidence_dir

from platterpus import read_rate, rip_estimate
from platterpus.config import Config
from platterpus.uiscript import (
    prebuilt,
    run_estimate,
    run_lengths,
    run_progress,
    step_costs,
)
from platterpus.uiscript.runner import MAX_WAIT_S, TICK_MS
from platterpus.uiscript.script import parse

_FILED = evidence_dir("docs/handshake/artifactsround30")
_FILED_32 = evidence_dir("docs/handshake/artifactsround32")
_RIG = read_rate.seed_for(read_rate.RIG_MODEL)


def _load(folder: Any, name: str) -> dict[str, Any]:
    loaded = json.loads((folder / name).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _verb(source: str) -> str:
    verb = source.split(maxsplit=1)[0] if source else ""
    if verb == "cyanrip" and " -l " in f" {source} ":
        return "cyanrip-read"
    return verb


def test_the_reference_disc_is_the_filed_whole_disc_rip() -> None:
    report = _load(_FILED, "round30oct05fullwholediscreport.json")
    derived = tuple(
        round((t["end_sector"] - t["start_sector"] + 1) / 75, 2)
        for t in report["tracks"]
    )
    assert len(derived) == 14, "floor: the report's tracks were not read"
    assert derived == pytest.approx(step_costs.REFERENCE_DISC_S, abs=0.01)


def test_the_per_step_price_is_the_filed_runs_mean() -> None:
    report = _load(_FILED, "round30oct05fullscriptreport.json")
    times = [
        s["elapsed_s"]
        for s in report["steps"]
        if not s.get("structural")
        and _verb(s["source"].strip())
        not in {"rip", "wait-for-rip", "wait", "cyanrip-read", "log"}
    ]
    assert len(times) >= 200, "floor: the report's steps were not read"
    assert statistics.mean(times) == pytest.approx(step_costs.PER_STEP_S, abs=0.1)


def test_the_cache_check_is_priced_at_what_the_last_filed_ones_took() -> None:
    """Every filed cache check, oldest first (`tests/fixtures/README.md`).

    Apart from the other slow verbs, because its time changed: about 75 s in the
    runs the test below reads, about 125 s in most since.
    """
    table = Path(__file__).resolve().parent / "fixtures" / "rig_cache_checks.tsv"
    rows = [line.split("\t") for line in table.read_text("utf-8").splitlines()[1:]]
    times = [float(row[2]) for row in rows]
    assert len(times) >= 40, "floor: the table of filed checks was not read"
    price = step_costs.VERB_COST_S["cache-probe"]
    assert price == pytest.approx(statistics.median(times[-20:]), abs=1.0)


def test_the_slow_verbs_are_priced_at_what_they_took() -> None:
    reports = [
        _load(_FILED, "round30oct05fullscriptreport.json"),
        _load(_FILED_32, "round32fullscriptreport.json"),
    ]
    prices = {v: p for v, p in step_costs.VERB_COST_S.items() if v != "cache-probe"}
    assert len(prices) >= 3, "floor: nothing left to check"
    for verb, price in prices.items():
        times = [
            s["elapsed_s"]
            for r in reports
            for s in r["steps"]
            if _verb(s["source"].strip()) == verb
        ]
        assert times, f"no filed {verb} to price it from"
        # Whole seconds of slack: a price is quoted to the half second.
        assert min(times) - 1 <= price <= max(times) + 1, (verb, price, times)


def test_a_one_track_read_is_priced_as_the_filed_ones_took() -> None:
    """`cyanrip -l 1` of the reference disc took 177 to 186 s on the filed runs
    of 2026-10-05 and 2026-10-13: inside the range of the price, at the speed the
    drive read the whole disc at on the first of them."""
    disc = _load(_FILED, "round30oct05fullwholediscreport.json")["tracks"]
    reading = sum(t["extraction_elapsed_seconds"] for t in disc)
    low, high = step_costs.cyanrip_cost(
        ["-N", "-s", "(offset)", "-l", "1", "-D", "x"],
        step_costs.reference_lengths(),
        reading / sum(step_costs.REFERENCE_DISC_S),
    )  # type: ignore[misc]  # a price, not a reason, for a known track
    assert low == high
    range_low, range_high = rip_estimate.OWN_SPREAD
    for took in (177.2, 186.0):
        assert low * range_low <= took <= low * range_high, (low, took)


def test_a_secure_read_is_n_plus_one_reads_up_to_the_retry_ceiling() -> None:
    lengths = {5: 100.0}
    priced = step_costs.cyanrip_cost(["-r", "12", "-Z", "4", "-l", "5"], lengths, 1.0)
    assert priced == (
        5 * 100 + rip_estimate.OVERHEAD_S,
        12 * 100 + rip_estimate.OVERHEAD_S,
    )
    assert step_costs.cyanrip_cost(["-l", "(lasttrack)"], lengths, 1.0) == (
        100 + rip_estimate.OVERHEAD_S,
        100 + rip_estimate.OVERHEAD_S,
    )
    assert "no length is known" in str(
        step_costs.cyanrip_cost(["-l", "9"], lengths, 1.0)
    )
    assert step_costs.cyanrip_cost(["--version"], lengths, 1.0) == (
        step_costs.PER_STEP_S,
        step_costs.PER_STEP_S,
    )


def test_a_section_of_looks_is_priced_by_its_looks() -> None:
    """The test of 2026-12-28 looked at a disc 30 times in three sections: 6.9
    minutes, estimated at 5 seconds a section (TASKS R471). A look costs the same
    with no speed known: it reads the disc's contents, not a track."""
    source = "\n".join(
        ["log --- H. ten looks ---", "run-size full"]
        + ["cyanrip -N -d /dev/sr0 -I (consumer) (diagnostics)"] * 10
    )
    figure = run_estimate.estimate_run(
        parse(source),
        run_size="full",
        config=Config(),
        track_lengths={},
        rate=None,
        tick_s=TICK_MS / 1000,
        wait_cap_s=MAX_WAIT_S,
    )
    assert figure.reads_unpriced == 0 and 120 <= figure.low_s <= 160, figure
    assert run_estimate.MEASURED_OTHER_S["H"] == 5.0, "the premise moved"


def test_a_section_code_reused_for_reads_is_priced_by_its_reads() -> None:
    """Drive mode's section C is twelve reads; the Full acceptance run's C took
    0 s. The filed figure must not stand for reads it never had."""
    source = "\n".join(
        ["log --- C. twelve reads ---", "run-size full"]
        + ["cyanrip -N -r 5 -l 3 -D x"] * 12
    )
    figure = run_estimate.estimate_run(
        parse(source),
        run_size="full",
        config=Config(),
        track_lengths=step_costs.reference_lengths(),
        rate=_RIG,
        tick_s=TICK_MS / 1000,
        wait_cap_s=MAX_WAIT_S,
    )
    assert _RIG is not None and _RIG.multiple is not None
    reads = 12 * step_costs.REFERENCE_DISC_S[2] * _RIG.multiple
    assert reads > 600 and figure.low_s >= reads, figure
    assert run_estimate.MEASURED_OTHER_S["C"] == 0.0, "the premise moved"


def test_the_runner_constants_are_the_runners() -> None:
    assert run_lengths.TICK_S == TICK_MS / 1000
    assert run_lengths.MAX_WAIT_S == MAX_WAIT_S


def test_every_listed_test_has_a_worked_out_length_in_plain_words() -> None:
    for test in prebuilt.PREBUILT:
        words = test.duration
        assert words.startswith(("about ", "time not known yet")), (test.name, words)
        assert "NOT counted" not in words and "section" not in words, words
    full = prebuilt.PREBUILT_BY_NAME["full"].duration
    assert "disc changes" in full and "test rig's speed" in full, full


def test_the_sentence_a_person_reads_names_no_section_and_the_log_names_them() -> None:
    test = prebuilt.PREBUILT_BY_NAME["full"]
    text, problem = test.text()
    assert not problem
    figure = run_lengths.estimate_text(text, "full", _RIG)
    shown = run_estimate.describe(figure)
    # Z17 (TASKS R362, 2026-12-16) is a section no filed run has had: named in
    # the log's sentence, never in the one a person reads. (Z9 was the example
    # until it left the Full run that day.)
    assert "section(s)" not in shown and "Z17" not in shown, shown
    assert "plus the time you take to change discs" in shown, shown
    logged = run_estimate.detail(figure)
    assert "Z17" in logged and "priced step by step" in logged, logged


def test_the_console_line_counts_sections_and_rebases_on_the_time_gone() -> None:
    source = "\n".join(
        [
            "log --- A. first ---",
            "wait 600",
            "log --- B. second ---",
            "wait 600",
            "log --- C. third ---",
            "wait 600",
        ]
    )
    steps = parse(source)
    figure = run_estimate.estimate_run(
        steps,
        run_size="full",
        config=Config(),
        track_lengths={},
        rate=None,
        tick_s=0.0,
        wait_cap_s=MAX_WAIT_S,
    )
    assert [s.name for s in figure.sections] == ["A", "B", "C"]
    position, count, left = run_progress.run_progress(figure, 0, 0.0)
    assert (position, count) == (1, 3) and left.kind == "range"
    # Into section B with A done and half of B; it went twice as slow as figured.
    position, count, left = run_progress.run_progress(figure, 3, 1800.0)
    assert (position, count) == (2, 3)
    assert left.kind == "point" and left.low_s == pytest.approx(900 * 2)


def test_the_help_and_the_glossary_carry_the_lists_full_figure() -> None:
    """One figure for the Full acceptance run (TASKS R263): the one the Run tests
    list works out at the rig's speed, in the User Guide and the glossary too."""
    from pathlib import Path

    from platterpus import help_content

    words = prebuilt.PREBUILT_BY_NAME["full"].duration
    span = words.removeprefix("about ").split(" h", 1)[0]  # "13–21"
    low, high = span.split("–")
    said = f"about {low} to {high} hours"
    # While a round tests a build other than the approved one (`.38` at `6366c07`
    # from 2026-12-09), the list adds the comparison sections, and both documents
    # give that figure in the parenthesis beside the approved build's one.
    during = f"({low} to {high} while"
    glossary = (
        Path(__file__).resolve().parent.parent / "docs" / "ux-design-principles.md"
    ).read_text(encoding="utf-8")
    assert said in glossary or during in glossary, (
        said,
        "docs/ux-design-principles.md",
    )
    guide = " ".join(
        " ".join(
            str(v) for v in vars(help_content).values() if isinstance(v, str)
        ).split()
    )
    assert said in guide or during in guide, (said, "help_content.py")
