"""The prices a section nobody measured is timed with, and the tests' lengths
worked out from them (TASKS R263).

Each price is re-derived from the filed Full acceptance runs, through their
fixtures; each test's length in the Run tests list is the run estimate of its
own script, so the list, the size question and the console say one figure; and
the sentence a person reads names no section code (the log's does).
"""

from __future__ import annotations

import csv
import importlib.util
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


#: What a step does whose time is counted somewhere else, or is a person's.
_COUNTED_ELSEWHERE: dict[str, str] = {
    "wait-for-rip": "the rip, priced from its tracks",
    "cyanrip -l": "a read, priced from its tracks",
    "wait": "its own number of seconds",
    "wait-for-status": "stands inside a rip, which is priced whole",
    "press-eject-button": "stands inside a rip, which is priced whole",
    "cyanrip-alongside": "runs beside a rip, which is priced whole",
    "swap-disc": "a person's time, said in words",
    "next-disc": "a person's time, said in words",
}

#: Fewer filed steps than this say nothing about what a step takes.
_ENOUGH_STEPS = 5


def _step_times() -> dict[str, list[float]]:
    """``{verb: every filed time}`` since round 45 (`tests/fixtures/README.md`)."""
    table = Path(__file__).resolve().parent / "fixtures" / "rig_step_times.tsv"
    times: dict[str, list[float]] = {}
    with table.open(encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            took = [float(t) for t in row["seconds"].split()]
            assert len(took) == int(row["steps"]), row["report"]
            times.setdefault(row["verb"], []).extend(took)
    return times


def _what_it_takes(times: list[float]) -> float:
    """The mean, its single longest left out: one hang is not what a step takes."""
    return statistics.mean(sorted(times)[:-1] if len(times) > 1 else times)


def _price(verb: str) -> float:
    named = {
        "cyanrip": step_costs.ASKS_NOTHING_S,
        "cyanrip -I": step_costs.LOOK_S,
        "cyanrip -f": step_costs.OFFSET_FINDER_S,
    }
    return named[verb] if verb in named else step_costs.step_cost(verb)


def test_every_kind_of_step_is_charged_what_it_takes() -> None:
    """The family, not the one step (TASKS R473).

    R471 was one step charged half a second that takes 16. Eleven more were: a
    rescan (28 s), a tray cycle (18 s), an install of the ripper (8 s)... Each verb
    a run has finished five times or more is held to its price here, so a new slow
    step cannot go on counting as instant once it has run.
    """
    times = _step_times()
    judged = {
        verb: _what_it_takes(took)
        for verb, took in times.items()
        if len(took) >= _ENOUGH_STEPS and verb not in _COUNTED_ELSEWHERE
    }
    assert len(judged) >= 60 and sum(map(len, times.values())) >= 10_000, "floor"
    wrong = {
        verb: (round(takes, 1), _price(verb))
        for verb, takes in judged.items()
        if abs(_price(verb) - takes) > max(1.0, takes * 0.1)
    }
    assert not wrong, f"{{step: (what it takes, what the estimate charges)}}: {wrong}"


def test_no_step_is_excused_that_no_run_has() -> None:
    assert _COUNTED_ELSEWHERE.keys() <= _step_times().keys()


def test_the_price_of_an_ordinary_step_is_what_the_ordinary_ones_take() -> None:
    ordinary = [
        took
        for verb, times in _step_times().items()
        if verb not in step_costs.VERB_COST_S
        and verb not in _COUNTED_ELSEWHERE
        and not verb.startswith("cyanrip")
        and _what_it_takes(times) < 1.0
        for took in times
    ]
    assert len(ordinary) >= 5000, "floor: the table was not read"
    assert statistics.mean(ordinary) == pytest.approx(step_costs.PER_STEP_S, abs=0.01)


def test_the_table_of_step_times_holds_every_filed_run() -> None:
    """Filing a run without its times would leave the test above on old ones."""
    script = Path(__file__).resolve().parents[1] / "scripts" / "refresh_run_estimate.py"
    spec = importlib.util.spec_from_file_location("refresh_run_estimate", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    filed = {n.removeprefix("docs/handshake/") for n in module.filed_script_reports()}
    table = Path(__file__).resolve().parent / "fixtures" / "rig_step_times.tsv"
    rows = table.read_text("utf-8").splitlines()[1:]
    held = {row.split("\t", 1)[0] for row in rows}
    assert len(filed) >= 14, "floor: the manifest names no script reports"
    assert held == filed, (
        "a filed run's step times are not in the table: unpack its script report and "
        "run `python3 scripts/refresh_run_estimate.py --step-times FOLDER`"
    )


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
        step_costs.ASKS_NOTHING_S,
        step_costs.ASKS_NOTHING_S,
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
    assert figure.reads_unpriced == 0 and 140 <= figure.low_s <= 180, figure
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
