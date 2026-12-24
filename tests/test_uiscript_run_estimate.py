"""The acceptance run's overall estimate (TASKS D6, "The acceptance run's overall
estimate").

**Held against the filed runs, not against numbers typed here.** The committed
2026-10-05 and 2026-09-30 Full runs carry their script, every step's time and the
whole-disc rip's sector spans (``docs/handshake/artifactsround30/``, read through
its fixtures under ``tests/fixtures/evidence/``). The
estimate of each run's own script, from those track lengths and the speed the
drive read at that day, must contain what the run actually took; the per-section
table is re-derived from the 2026-10-05 report. Those runs were made by cyanrip
builds that read three times slower than today's (TASKS R172), so today's figure
is held to the four one-disc runs filed since.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

import pytest
from evidence_paths import evidence, evidence_dir
from test_uiscript_rip_verbs import _run_one, _window

from platterpus import read_rate, rip_estimate
from platterpus.config import Config
from platterpus.uiscript import run_estimate as est
from platterpus.uiscript import run_lengths, run_timing, section_history
from platterpus.uiscript.report import Outcome, render
from platterpus.uiscript.run_block import expand_run_blocks
from platterpus.uiscript.runner import _STRUCTURAL_VERBS, MAX_WAIT_S, TICK_MS
from platterpus.uiscript.script import parse

_REPO = Path(__file__).resolve().parent.parent
#: The filed runs, through their fixtures (HR-2 moved `artifactsround30` off
#: `main`): slim extracts by `scripts/evidence_fixtures.py`. The script reports
#: carry no `debug.lines`, so their extracts drop nothing; the rip reports lose
#: only those, and this file reads their sector spans and timings.
_FILED = evidence_dir("docs/handshake/artifactsround30")
_ACCEPTANCE = _REPO / "src/platterpus/rig_scripts/fullacceptance.txt"
_RIG = read_rate.seed_for("PIONEER BD-RW BDR-209D")
_TICK = TICK_MS / 1000


def _load(name: str) -> dict[str, Any]:
    loaded = json.loads((_FILED / name).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _lengths(report: dict[str, Any]) -> dict[int, float]:
    """Track seconds from a filed rip report's sector spans (75 sectors a second)."""
    return {
        t["number"]: (t["end_sector"] - t["start_sector"] + 1) / 75
        for t in report["tracks"]
    }


def _speed_that_day(report: dict[str, Any]) -> read_rate.ReadRate:
    """The speed the drive read at in a filed whole-disc rip, as it would learn it."""
    reading = sum(t["extraction_elapsed_seconds"] for t in report["tracks"])
    return read_rate.fold(None, sum(_lengths(report).values()), reading)


def _estimate(source: str, size: str = "full", **kw: Any) -> est.RunEstimate:
    args: dict[str, Any] = {
        "run_size": size,
        "config": Config(),
        "track_lengths": {n: 240.0 for n in range(1, 15)},
        "rate": _RIG,
        "tick_s": _TICK,
        "wait_cap_s": MAX_WAIT_S,
    }
    args.update(kw)
    return est.estimate_run(parse(source), **args)


def test_the_measured_table_is_the_filed_runs() -> None:
    """Re-derived from the committed report: each section's steps other than
    `rip`, `wait-for-rip` and `wait`, in whole seconds."""
    # The provenance label names the filed path; the fixture standing for that
    # path is what is read, so the label and the data cannot name different files.
    assert est.MEASURED_FROM.endswith("round30oct05fullscriptreport.json")
    report = json.loads(evidence(est.MEASURED_FROM).read_text(encoding="utf-8"))
    assert isinstance(report, dict)
    derived: dict[str, float] = {}
    section = ""
    for step in report["steps"]:
        source = step["source"].strip()
        if source.startswith("log --- "):
            section = source[len("log --- ") :].split(".", 1)[0]
        derived.setdefault(section, 0.0)
        if source.split(maxsplit=1)[0] in {"rip", "wait-for-rip", "wait"}:
            continue
        derived[section] += step["elapsed_s"]
    assert len(derived) >= 20, "floor: the report's sections were not read"
    assert {k: float(round(v)) for k, v in derived.items()} == est.MEASURED_OTHER_S


@pytest.mark.parametrize(
    ("script_report", "disc_report"),
    [
        ("round30oct05fullscriptreport.json", "round30oct05fullwholediscreport.json"),
        ("round30fullscriptreport.json", "round30fullwholediscreport.json"),
    ],
)
def test_each_filed_full_run_took_what_its_own_script_was_estimated_at(
    script_report: str, disc_report: str
) -> None:
    """The estimate of the filed run's OWN script, at the speed the drive read at
    that day, against the wall time the run took (every step's time plus the
    runner's pause between steps): under the high bound, and the main figure no
    more than a fifth below it. Below, because these runs re-read tracks 3 and 5
    and nothing had yet been learned about how long that takes (R355)."""
    report = _load(script_report)
    assert report["run_size"] == "full" and not report["ended_reason"]
    actual = sum(s["elapsed_s"] for s in report["steps"]) + _TICK * len(report["steps"])
    disc = _load(disc_report)
    figure = _estimate(
        report["script_source"],
        track_lengths=_lengths(disc),
        rate=_speed_that_day(disc),
    )
    assert figure.rips == figure.rips_estimated == 8
    assert actual * 0.8 <= figure.low_s <= actual * 1.1, (figure.low_s, actual)
    assert actual <= figure.high_s, (actual, figure.high_s)


#: What the rig's four one-disc Full acceptance runs that finished took, in
#: seconds, from each filed report's own ``timing.run_s``, with the middle speed
#: of the five rips before it, from the app log filed beside it.
_ONE_DISC_RUNS: Final[dict[str, tuple[float, float]]] = {
    "artifactsround45/round45onediscscriptreport.json": (41376.4, 0.377),
    "artifactsround46/round46onediscscriptreport.json": (43367.3, 0.377),
    "artifactsround46/round46onedisc1222scriptreport.json": (44376.8, 0.325),
    "artifactsround47/round47onedisc1223scriptreport.json": (43577.3, 0.377),
}


def _one_disc(rate: read_rate.ReadRate) -> est.RunEstimate:
    """Today's one-disc script on the reference disc, on a machine with no history."""
    from platterpus.uiscript import step_costs

    text = _ACCEPTANCE.with_name("fullacceptanceonedisc.txt")
    steps = expand_run_blocks(parse(text.read_text(encoding="utf-8"))).steps
    return est.estimate_run(
        steps,
        run_size="full",
        config=Config(),
        track_lengths=step_costs.reference_lengths(),
        rate=rate,
        tick_s=_TICK,
        wait_cap_s=MAX_WAIT_S,
        section_factors=section_history.factors_for(steps),
    )


@pytest.mark.parametrize("report", _ONE_DISC_RUNS)
def test_each_one_disc_run_took_what_it_is_now_estimated_at(report: str) -> None:
    """TASKS R172 and R194. What the app had said for these four, before they
    began: 5h 55m to 8h 55m, 13h 25m to 20h 5m, 9h 25m to 14h 10m, 9h 40m to 14h
    30m, so two of the four ranges missed. All four are inside now, at the
    drive's own speed and at the stand-in alike."""
    took, multiple = _ONE_DISC_RUNS[report]
    own = read_rate.ReadRate(1.0, multiple, 5, (multiple,) * 5)
    low, high = est.figure_range(_one_disc(own))
    assert low <= took <= high, (low / 3600, took / 3600, high / 3600)
    fresh = _one_disc(run_lengths.speed_for(None))
    low, high = est.figure_range(fresh)
    assert low <= took <= high, (low / 3600, took / 3600, high / 3600)
    # At the old stand-in, 1.05, this script comes to 32 hours.
    assert fresh.low_s < 12 * 3600


def test_the_range_is_wider_when_the_speed_is_not_the_drives() -> None:
    """The stand-in's range has to cover the drive's fast state too, and only
    the part of the figure that is reading depends on the drive."""
    own = _one_disc(read_rate.ReadRate(1.0, 0.31, 5, (0.31,) * 5))
    fresh = _one_disc(run_lengths.speed_for(None))
    assert own.low_s == pytest.approx(fresh.low_s), "only the range may differ"
    assert est.spread(own) == (run_timing.SPREAD_LOW, run_timing.SPREAD_HIGH)
    low, high = est.spread(fresh)
    assert rip_estimate.SEED_SPREAD[0] < low < run_timing.SPREAD_LOW
    assert run_timing.SPREAD_HIGH < high < rip_estimate.SEED_SPREAD[1]
    waits_only = _estimate("wait 90")
    assert est.spread(waits_only) == pytest.approx(est.spread(own))


def test_a_rip_with_no_track_lengths_is_unknown_not_zero() -> None:
    source = "run-size quick\nselect-tracks 1-2\nrip\nwait-for-rip 600\nwait 5"
    figure = _estimate(source, track_lengths={})
    assert figure.rips == 1 and figure.rips_estimated == 0
    text = est.describe(figure)
    assert "no total yet" in text and "not identified" in text
    assert "about" not in text.split(":", 1)[1].split(".")[0], text


def test_a_drive_with_no_measured_speed_is_unknown_not_zero() -> None:
    figure = _estimate("select-tracks 1\nrip", rate=None)
    assert figure.rips_estimated == 0
    assert "reading speed is not known" in est.describe(figure)


def test_the_sentence_says_whose_speed_it_was_timed_at() -> None:
    own = read_rate.ReadRate(1.0, 0.37, 286, (0.38, 0.37, 0.36, 0.38, 0.28))
    said = est.describe(_estimate("select-tracks 1\nrip", rate=own))
    assert "2.7x, this drive's own speed, the middle of its last 5 rips" in said, said
    model = est.describe(_estimate("select-tracks 1\nrip", rate=_RIG))
    assert "test rig measured for this drive model" in model, model
    other = est.describe(
        _estimate("select-tracks 1\nrip", rate=run_lengths.speed_for(None))
    )
    assert "test rig's speed: this drive has finished no rip" in other, other


def test_the_learned_times_are_said_to_be_whose_they_are() -> None:
    """The log said "what each took on the runs before" on 2026-12-23, on a
    machine whose history had been cleared: the factor was the test rig's."""
    source = "log --- R. x ---\nrun-size full\nselect-tracks 1\nrip"
    logged = est.detail(_estimate(source, section_factors={"R": 2.27}))
    assert "R x2.27" in logged and "or on the test rig's" in logged, logged


def test_a_section_no_filed_run_had_is_priced_by_step_and_named_in_the_log() -> None:
    """Since TASKS R263 such a section is priced step by step (`step_costs`) and
    named in the log's sentence, never in the one a person reads."""
    source = (
        "log --- Z9. a section nobody measured ---\nrun-size quick\nexpect-tracks 2+"
    )
    figure = _estimate(source)
    assert figure.unmeasured == ("Z9",) and not figure.complete
    assert figure.priced_low_s > 0
    logged = est.detail(figure)
    assert "Z9" in logged and "priced step by step" in logged, logged
    assert "Z9" not in est.describe(figure)


def test_an_incomplete_figure_is_about_never_at_least() -> None:
    """The 2026-11-03 Full run was estimated at "at least 6h 40m ... at 1.0x" and
    took 2 h 22 min: the drive read at 2.6x to 4.5x. What the figure counts is a
    forecast a faster drive beats, so a part left out cannot turn it into a floor.
    Both shapes: rips with no figure, and a section never measured."""
    rip_left_out = "\n".join(["select-tracks 1", "rip", "select-tracks 1,99", "rip"])
    unmeasured = "log --- Z9. a section nobody measured ---\nexpect-tracks 2+"
    for source in (rip_left_out, unmeasured):
        figure = _estimate(source)
        assert not figure.complete and figure.low_s > 0, figure
        text = est.describe(figure)
        assert "at least" not in text, text
        assert "floor" not in text, text
        assert text.startswith(f"Run estimate ({figure.run_size}): about "), text
        logged = est.detail(figure)
        assert "NOT counted" in logged or "priced step by step" in logged, logged


def test_a_smaller_run_counts_only_the_rips_it_runs_and_their_settings() -> None:
    """A declined section does nothing, its `set` lines included, as in the runner."""
    source = "\n".join(
        [
            "log --- A. quick ---",
            "run-size quick",
            "select-tracks 1",
            "rip",
            "log --- B. full only ---",
            "run-size full",
            "set secure_rerip_dynamic off",
            "select-tracks all",
            "rip",
            "log --- C. quick again ---",
            "run-size quick",
            "select-tracks 1",
            "rip",
        ]
    )
    quick = _estimate(source, size="quick")
    full = _estimate(source, size="full")
    assert (quick.rips, full.rips) == (2, 3)
    # In the quick run B's `set` never ran, so C's rip is dynamic: no uniform
    # re-reads in its low figure, unlike the full run's C.
    assert quick.rips_low_s < full.rips_low_s


def test_waits_come_from_the_script_and_are_capped_as_the_runner_caps_them() -> None:
    figure = _estimate("wait 90\nwait 100000")
    assert figure.waits_s == 90 + MAX_WAIT_S


def test_the_high_bound_in_dynamic_mode_re_reads_every_track_at_the_ceiling() -> None:
    """Dynamic mode cannot know which tracks AccurateRip will not confirm, so the
    bound assumes all of them, each re-read at the retry ceiling (`rip_estimate`'s
    per-track cost, applied to the whole selection)."""
    figure = _estimate("select-tracks 1\nrip", track_lengths={1: 240.0})
    single = rip_estimate.estimate_rip(
        240.0, _RIG, secure_rerip_matches=2, dynamic=True, max_retries=5
    )
    assert single is not None and single.reread_high is not None
    assert figure.rips_low_s == pytest.approx(single.seconds)
    assert figure.rips_high_s == pytest.approx(
        single.seconds + single.reread_high * 240
    )
    assert figure.rips_high_s > figure.rips_low_s


def test_the_structural_verbs_are_the_runners() -> None:
    assert est.STRUCTURAL_VERBS == _STRUCTURAL_VERBS


def test_the_shipped_script_is_estimated_after_the_disc_is_identified() -> None:
    lines = [ln.strip() for ln in _ACCEPTANCE.read_text(encoding="utf-8").splitlines()]
    at = lines.index("run-estimate")
    assert lines.index("expect-identified") < at < lines.index("rip")


# --- The runner and the verb ------------------------------------------------------


class _Track:
    def __init__(self, number: int, length_ms: int | None) -> None:
        self.number = number
        self.length_ms = length_ms


class _Table:
    def __init__(self, tracks: list[_Track]) -> None:
        self._tracks = tracks

    def tracks(self) -> list[_Track]:
        return list(self._tracks)


def test_a_run_states_its_estimate_before_step_one_in_the_record(
    qapp: Any, process_until: Any
) -> None:
    from platterpus.uiscript.runner import ScriptRunner

    win = _window(track_table=_Table([_Track(1, 200_000), _Track(2, 180_000)]))
    win._read_rate_for_current_drive = lambda: _RIG
    runner = ScriptRunner(win)
    finished: list[Any] = []
    runner.finished.connect(finished.append)
    runner.start(parse("select-tracks 1-2\nwait 0.1"), source="x")
    assert runner.estimate.startswith("Run estimate (full): about"), runner.estimate
    assert process_until(lambda: bool(finished))
    report = finished[0]
    assert report.as_dict()["estimate"] == runner.estimate
    assert runner.estimate in render(report)


def test_run_estimate_records_the_rest_of_the_run_as_info(qapp: Any) -> None:
    win = _window(track_table=_Table([_Track(1, None)]))  # a placeholder row
    win._read_rate_for_current_drive = lambda: _RIG
    record, _runner = _run_one(win, "run-estimate")
    assert record.outcome is Outcome.INFO
    assert record.detail.startswith("for the rest of this run: Run estimate")


def test_the_window_reader_never_raises(qapp: Any) -> None:
    from platterpus.uiscript.estimate_verbs import estimate_for_window

    win = _window()

    def broken() -> object:
        raise RuntimeError("no profile store")

    win._read_rate_for_current_drive = broken
    text = estimate_for_window(
        win, parse("rip"), run_size="full", tick_s=_TICK, wait_cap_s=MAX_WAIT_S
    )
    assert text.startswith("Run estimate: none") and "no profile store" in text


def test_a_section_the_run_will_mark_na_is_left_out_of_the_estimate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P5 and P6 are N/A when the build under review is the approved one, and the
    2026-10-29 Full run's estimate still counted their twelve rips: "at least
    6h 40m" for a run whose steps summed to 1h 37m (TASKS R109). The estimate asks
    the verb's own predicate, so it skips exactly when the runner does."""
    from platterpus.uiscript import timing_verbs

    source = "\n".join(
        [
            "log --- A. a rip ---",
            "run-size full",
            "select-tracks 1",
            "rip",
            "log --- P5. two builds ---",
            "run-size full",
            "skip-if-same-build (fork-pin) (under-test)",
            "select-tracks 1-3",
            "rip",
            "rip",
            "log --- Q. after ---",
            "run-size full",
            "select-tracks 1",
            "rip",
        ]
    )
    monkeypatch.setattr(timing_verbs, "section_will_skip", lambda args: True)
    monkeypatch.setattr(est, "section_will_skip", lambda args: True)
    one = _estimate(source, size="full")
    assert one.rips == 2, "the N/A section's rips were counted"
    monkeypatch.setattr(est, "section_will_skip", lambda args: False)
    two = _estimate(source, size="full")
    assert two.rips == 4, "the skip reached past its section, or never applied"


def test_the_skip_predicate_matches_the_runners_on_the_record() -> None:
    """One question, two callers: the runner's handler and the estimate resolve
    the same placeholders. On today's record the two are different builds
    exactly when `PIN_UNDER_REVIEW` is not `FORK_PIN`."""
    from platterpus.deps import fork_source
    from platterpus.uiscript.timing_verbs import section_will_skip

    differ = fork_source.PIN_UNDER_REVIEW != fork_source.FORK_PIN
    assert section_will_skip(["(fork-pin)", "(under-test)"]) is (not differ)
    assert section_will_skip(["(fork-pin)", "(fork-pin)"]) is True
    assert (
        section_will_skip(["(fork-pin)"]) is False
    )  # malformed: the runner refuses it
