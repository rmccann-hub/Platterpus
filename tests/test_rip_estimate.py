"""The up-front rip time estimate (`rip_estimate`), held to the filed rips.

The model's constants come from the rig's filed rips, and these tests read those
rather than restating them. Two populations, told apart by the cyanrip build that
made each rip, because `platterpus.26` made the same drive read three times
faster (TASKS R172; `rip_estimate`'s docstring):

* the filed reports of rounds 8 to 40 (fixtures), which show the model's SHAPE:
  the overhead, and what a re-read costs. Each is judged at the speed its own
  build read at, worked out here from the same reports;
* the table of every first pass filed on `platterpus.26` and later
  (`fixtures/rig_first_reads.tsv`), which gives the stand-in speed and both
  ranges.
"""

from __future__ import annotations

import csv
import json
import statistics
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

import pytest
from evidence_paths import evidence_dir

from platterpus import read_rate, rip_estimate
from platterpus.adapters.accuraterip_offsets import normalize_drive_name
from platterpus.read_rate import ReadRate

#: The filed reports, through their fixtures (HR-2 moved the evidence folders off
#: `main`): slim extracts without `debug.lines`, made by
#: `scripts/evidence_fixtures.py`. The model reads the per-track timings, the
#: elapsed time and the read-speed block, none of which the extract removes.
#: `evidence_dir` refuses an empty tree, and each test below keeps its own floor.
_ARTIFACTS = evidence_dir("docs/handshake")


#: Every first pass filed on `platterpus.26` and later, one line each, made by
#: `scripts/refresh_run_estimate.py --first-reads` from the `evidence` branch.
_FIRST_READS: Final[Path] = (
    Path(__file__).resolve().parent / "fixtures" / "rig_first_reads.tsv"
)

#: The Full acceptance run's section J3 reads the disc with a second program
#: while the rip reads it, on purpose, so its rips say nothing about how fast the
#: drive reads for one. Named by their label; the test below holds them to being
#: the slowest rows, so the exemption cannot outlive its reason.
_SHARED_ON_PURPOSE: Final[str] = "secondreader"

#: The first cyanrip build that reads at today's speed.
_FAST_BUILD: Final[int] = 26


@dataclass(frozen=True)
class _Filed:
    name: str
    build: int
    mode: str | None
    matches: int
    retried: tuple[int, ...]
    elapsed: float
    lengths: dict[int, float]  # track number -> audio seconds
    extraction: float


def _filed_rips() -> list[_Filed]:
    """Every filed rip report that finished and carries per-track timings."""
    rips: list[_Filed] = []
    for path in sorted(_ARTIFACTS.glob("artifactsround*/*report.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if (data.get("outcome") or {}).get("status") != "success":
            continue
        tracks = [t for t in data.get("tracks") or [] if isinstance(t, dict)]
        lengths: dict[int, float] = {}
        extraction = 0.0
        usable = bool(tracks)
        for track in tracks:
            start, end = track.get("start_sector"), track.get("end_sector")
            took = track.get("extraction_elapsed_seconds")
            number = track.get("number")
            if not (
                isinstance(start, int)
                and isinstance(end, int)
                and isinstance(took, int | float)
                and isinstance(number, int)
            ):
                usable = False
                break
            lengths[number] = (end - start + 1) / 75
            extraction += float(took)
        elapsed = (data.get("timing") or {}).get("elapsed_seconds")
        if not usable or not isinstance(elapsed, int | float):
            continue
        speed = data.get("read_speed") or {}
        rips.append(
            _Filed(
                name=path.name,
                build=int(str(data["log_creator"]).rsplit(".", 1)[1]),
                mode=(speed.get("secure_rerip") or {}).get("mode"),
                matches=int(speed.get("final_secure_rerip_matches") or 0),
                retried=tuple(
                    r["track"]
                    for r in speed.get("retried_tracks") or []
                    if isinstance(r, dict) and isinstance(r.get("track"), int)
                ),
                elapsed=float(elapsed),
                lengths=lengths,
                extraction=extraction,
            )
        )
    return rips


def _first_passes() -> list[_Filed]:
    """Rips whose album pass read each track once (no `-Z` on the first pass)."""
    return [r for r in _filed_rips() if r.mode == "dynamic" and r.matches == 0]


def _rate_of_the_build(rip: _Filed) -> ReadRate:
    """The speed ``rip``'s generation of builds read at, from the filed reports.

    A drive that had made these rips would have learned this speed, so it is what
    its estimate would have used; the stand-in is only for today's builds.
    """
    if rip.build >= _FAST_BUILD:
        rate = read_rate.seed_for("PIONEER BD-RW BDR-209D")
        assert rate is not None
        return rate
    old = [r for r in _first_passes() if r.build < _FAST_BUILD]
    assert len(old) >= 20, f"only {len(old)} filed first passes on the old builds"
    middle = statistics.median(r.extraction / sum(r.lengths.values()) for r in old)
    return ReadRate(1.0, middle, len(old))


@dataclass(frozen=True)
class _FirstRead:
    """One row of the table: a first pass on `platterpus.26` or later."""

    report: str
    multiple: float
    audio: float
    reading: float


def _first_reads() -> list[_FirstRead]:
    """The table, oldest rip first."""
    with _FIRST_READS.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    assert len(rows) >= 200, f"the table holds only {len(rows)} rips"
    rows.sort(key=lambda row: datetime.fromisoformat(row["started_at"]))
    return [
        _FirstRead(
            row["report"],
            float(row["read_s"]) / float(row["audio_s"]),
            float(row["audio_s"]),
            float(row["read_s"]),
        )
        for row in rows
    ]


def _judged() -> list[_FirstRead]:
    """The table without the rips two programs read at once."""
    return [r for r in _first_reads() if _SHARED_ON_PURPOSE not in r.report]


# --- the constants, against the artifacts -----------------------------------


def test_the_rigs_speed_is_what_its_filed_rips_read_at() -> None:
    """TASKS R172: the stand-in is today's builds' speed, not the old ones'.

    It stood at 1.05, the old builds' median, long after `platterpus.26` read the
    same disc three times faster, so every estimate on a fresh install was about
    three times too long (R194's 1.0x)."""
    rows = _first_reads()
    pooled = sum(r.reading for r in rows) / sum(r.audio for r in rows)
    seed = read_rate.MODEL_SEEDS[normalize_drive_name("PIONEER", "BD-RW BDR-209D")]
    assert seed == pytest.approx(pooled, rel=0.05), f"the rips read at {pooled:.3f}"
    # The premise: the old builds really were another population.
    old = [r for r in _first_passes() if r.build < _FAST_BUILD]
    slowest_new = max(r.multiple for r in _judged() if r.audio > 1000)
    assert min(r.extraction / sum(r.lengths.values()) for r in old) > 2 * slowest_new


def test_every_row_of_the_table_is_a_filed_report() -> None:
    """A row nobody can trace is a number nobody can check."""
    manifest = Path(__file__).resolve().parents[1] / "docs" / "evidence-manifest.tsv"
    filed = {
        line.split("\t", 1)[0]
        for line in manifest.read_text(encoding="utf-8").splitlines()
    }
    strangers = [
        r.report for r in _first_reads() if f"docs/handshake/{r.report}" not in filed
    ]
    assert not strangers, strangers[:5]


def test_the_table_is_what_its_script_makes_of_the_filed_reports() -> None:
    """`scripts/refresh_run_estimate.py --first-reads`, run on the reports this
    repository holds, writes the same lines the table has for them, so the table
    is the script's work and not a hand's."""
    repo = Path(__file__).resolve().parents[1]
    made = subprocess.run(
        [
            sys.executable,
            str(repo / "scripts" / "refresh_run_estimate.py"),
            "--first-reads",
            str(_ARTIFACTS.parents[1]),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    lines = made.stdout.splitlines()
    table = _FIRST_READS.read_text(encoding="utf-8").splitlines()
    assert lines[0] == table[0], "the columns differ"
    assert len(lines) > 3, f"only {len(lines) - 1} of the reports here count"
    assert not set(lines) - set(table), sorted(set(lines) - set(table))[:3]
    assert "made by a build before platterpus.26" in made.stderr


def test_the_rips_left_out_are_the_ones_two_programs_read_at_once() -> None:
    shared = [r for r in _first_reads() if _SHARED_ON_PURPOSE in r.report]
    assert shared, "no such rip is in the table, so nothing needs leaving out"
    usual = statistics.median(r.multiple for r in _judged())
    # One of the four read at full speed (its second reader came and went); the
    # other three are the three slowest rips in the table.
    assert sum(r.multiple > 2 * usual for r in shared) >= len(shared) - 1, shared


def test_the_overhead_is_inside_what_the_filed_rips_show() -> None:
    """Elapsed minus reading, on rips with no re-read: the per-rip overhead."""
    plain = [r for r in _first_passes() if not r.retried]
    assert len(plain) >= 10, f"only {len(plain)} filed rips without a re-read"
    overheads = [r.elapsed - r.extraction for r in plain]
    assert min(overheads) <= rip_estimate.OVERHEAD_S <= max(overheads), overheads


def test_every_filed_uniform_rip_falls_inside_the_estimates_range() -> None:
    """Uniform `-Z 2`: at least N+1 reads, at most the retry ceiling.

    The rip of another disc on `platterpus.26`, once named here as an exception,
    is judged like the rest since the stand-in is that build's speed (R172)."""
    uniform = [r for r in _filed_rips() if r.mode == "uniform" and r.matches > 0]
    assert len(uniform) >= 3, f"only {len(uniform)} filed uniform rips"
    assert any(r.build >= _FAST_BUILD for r in uniform), "none on today's builds"
    for rip in uniform:
        estimate = rip_estimate.estimate_rip(
            sum(rip.lengths.values()),
            _rate_of_the_build(rip),
            secure_rerip_matches=rip.matches,
            dynamic=False,
            max_retries=5,
        )
        assert estimate is not None and estimate.seconds_high is not None
        # 10% below the minimum: the speed is a middle, and a rip a little
        # faster than it is still the model working.
        assert estimate.seconds * 0.9 <= rip.elapsed <= estimate.seconds_high, (
            rip.name,
            rip.elapsed,
            estimate,
        )


def test_every_filed_dynamic_rip_with_re_reads_falls_inside_the_model() -> None:
    """The main pass plus, per re-read track, N+1 reads at least and at most the
    re-read's ceiling and the single reads' time budget.

    Rounds 36 and 40's rips, on another disc and on `.26` and `.32`, were left
    out by name until the stand-in was today's speed (R172); none is now."""
    reread = [r for r in _first_passes() if r.retried]
    assert len(reread) >= 6, f"only {len(reread)} filed rips with a re-read"
    assert sum(r.build >= _FAST_BUILD for r in reread) >= 3, "none on today's builds"
    for rip in reread:
        estimate = rip_estimate.estimate_rip(
            sum(rip.lengths.values()),
            _rate_of_the_build(rip),
            secure_rerip_matches=2,
            dynamic=True,
            max_retries=5,
        )
        assert estimate is not None
        assert estimate.reread_high is not None
        extra = sum(rip.lengths[n] for n in rip.retried if n in rip.lengths)
        low = (estimate.seconds + extra * 3 * estimate.multiple) * 0.9
        high = estimate.seconds * 1.1 + extra * estimate.reread_high
        assert low <= rip.elapsed <= high, (rip.name, rip.elapsed, low, high)


# --- the ranges, against the table ------------------------------------------


def test_the_stand_ins_range_holds_what_a_drive_of_the_model_did() -> None:
    """Before a drive's first rip: 249 of the 251 filed rips fall inside, the
    drive's fast state (a 40x cap, TASKS R255) included."""
    seed = read_rate.seed_for("PIONEER BD-RW BDR-209D")
    assert seed is not None and seed.multiple is not None
    low, high = rip_estimate.SEED_SPREAD
    rows = _judged()
    inside = [r for r in rows if low <= r.multiple / seed.multiple <= high]
    assert len(inside) / len(rows) >= 0.98, f"{len(inside)} of {len(rows)}"
    # Honest is not the same as wide: the range the drive's own speed gets
    # would not have done, so the stand-in's is no wider than it has to be.
    own_low = rip_estimate.OWN_SPREAD[0]
    assert sum(own_low <= r.multiple / seed.multiple for r in rows) / len(rows) < 0.9


def test_the_drives_own_range_holds_the_next_rip_nine_times_in_ten() -> None:
    """Each filed rip forecast from the ones before it, as the app would have."""
    low, high = rip_estimate.OWN_SPREAD
    rate: ReadRate | None = None
    inside = judged = 0
    for row in _first_reads():
        if rate is not None and _SHARED_ON_PURPOSE not in row.report:
            assert rate.multiple is not None
            judged += 1
            inside += low <= row.multiple / rate.multiple <= high
        rate = read_rate.fold(rate, row.audio, row.reading)
    assert judged >= 200 and inside / judged >= 0.9, f"{inside} of {judged}"


# --- the folding ------------------------------------------------------------


def test_a_seed_is_replaced_by_the_drives_first_rip() -> None:
    seed = read_rate.seed_for("PIONEER BD-RW BDR-209D")
    assert seed is not None and seed.rips == 0 and not seed.borrowed
    first = read_rate.fold(seed, 600.0, 300.0)
    assert first == ReadRate(600.0, 300.0, 1, (0.5,)), "a stand-in was mixed in"
    assert first.multiple == 0.5
    borrowed = read_rate.fold(read_rate.rig_rate(), 600.0, 300.0)
    assert borrowed == first, "another drive's speed was mixed in"


def test_one_odd_rip_does_not_move_the_drives_speed() -> None:
    """The run of 2026-12-23: a rip read by two programs at once (291 s of audio
    in 359 s) took the drive's learned speed from 2.7x to 1.8x."""
    rate: ReadRate | None = None
    for _ in range(4):
        rate = read_rate.fold(rate, 374.2, 141.0)
    assert rate is not None
    before = rate.multiple
    after = read_rate.fold(rate, 291.4, 359.0).multiple
    assert after == before


def test_three_rips_follow_a_drive_that_changed_speed() -> None:
    """The other half of the trade: the drive's own read-speed cap moves (TASKS
    R255), and the estimate must not take a week to notice."""
    rate: ReadRate | None = None
    for reading in (380.0, 380.0, 380.0, 380.0, 380.0, 160.0, 160.0, 160.0):
        rate = read_rate.fold(rate, 1000.0, reading)
    assert rate is not None and rate.multiple == 0.16
    assert rate.rips == 8 and len(rate.recent) == read_rate.RECENT_RIPS


def test_a_profile_from_before_the_list_was_kept_still_counts() -> None:
    """Its one figure, an average over its rips, stands as the oldest of them."""
    old = ReadRate(1000.0, 400.0, 286)
    assert old.multiple == 0.4 and "own speed" in old.source
    after = read_rate.fold(old, 100.0, 30.0)
    assert after.recent == (0.4, 0.3) and after.rips == 287


def test_an_unknown_model_has_no_seed() -> None:
    assert read_rate.seed_for("SOME OTHER DRIVE") is None
    assert (
        rip_estimate.estimate_rip(
            600, None, secure_rerip_matches=0, dynamic=False, max_retries=5
        )
        is None
    )


class _Track:
    def __init__(self, start: object, end: object, took: object) -> None:
        self.start_sector = start
        self.end_sector = end
        self.extraction_elapsed_seconds = took


def test_the_first_pass_sample_counts_only_complete_tracks() -> None:
    sample = read_rate.first_pass_sample(
        [
            _Track(0, 7499, 110.0),  # 100 s of audio in 110 s
            _Track(7500, 14999, None),  # no extraction time: left out
            _Track(None, None, 50.0),  # no span: left out
            _Track(20000, 10000, 5.0),  # backwards span: left out
            _Track(15000, 22499, float("nan")),  # not a number: left out
        ]
    )
    assert sample == (100.0, 110.0)
    assert read_rate.first_pass_sample([]) is None


class _Read(_Track):
    def __init__(self, start: int, end: int, took: float, counts: object) -> None:
        super().__init__(start, end, took)
        self.paranoia_counts = counts


def test_a_track_paranoia_skipped_on_does_not_teach_the_drive_its_speed() -> None:
    """The plan of record, Appendix H §3 (TASKS R63), on disc 1's shape.

    The 2026-10-21 Full run's whole-disc log (`round36full1021bwholedisc.log`,
    evidence `08de9851`): track 17 read 15,037 sectors in 139.36 s with 28
    skips and track 18 20,063 sectors in 8,548.47 s with 2,076; track 1, clean,
    13,035 in 26.53 s. With every track the sample read at 0.38x, and the next
    estimate for the drive was about 2.6 times too long.
    """
    tracks = [
        _Read(0, 13034, 26.53, {"READ": 1058, "VERIFY": 71, "OVERLAP": 13}),
        _Read(227425, 242461, 139.36, {"READ": 10513, "SKIP": 28}),
        _Read(242462, 262524, 8548.47, {"READ": 519522, "SKIP": 2076}),
    ]
    assert [read_rate.struggled(t) for t in tracks] == [False, True, True]
    sample = read_rate.first_pass_sample(tracks)
    assert sample == (13035 / 75, 26.53)
    # Floor: the skipped tracks WOULD have dominated, so leaving them out matters.
    everything = sum(t.extraction_elapsed_seconds for t in tracks)
    assert everything > 100 * sample[1]


@pytest.mark.parametrize(
    "counts", [None, {}, {"SKIP": 0}, {"SKIP": "3"}, {"SKIP": True}]
)
def test_no_skip_count_is_not_a_struggle(counts: object) -> None:
    """Tri-state at the edge: a missing, zero or malformed count leaves the track in."""
    assert not read_rate.struggled(_Read(0, 74, 1.0, counts))


# --- the sentences ----------------------------------------------------------


@pytest.mark.parametrize(
    ("seconds", "said"),
    [(45, "45s"), (413, "7m"), (3762, "1h 5m"), (10996, "3h 5m"), (7200, "2h")],
)
def test_rough_durations(seconds: float, said: str) -> None:
    assert rip_estimate.rough(seconds) == said


def test_the_sentences_say_a_range_and_whose_speed_it_is() -> None:
    seed = read_rate.seed_for("PIONEER BD-RW BDR-209D")
    dynamic = rip_estimate.estimate_rip(
        3583, seed, secure_rerip_matches=2, dynamic=True, max_retries=5
    )
    said = rip_estimate.describe(dynamic)
    assert said.startswith("Time estimate: about 7m to 26m for 1h of audio, at 3.2x"), (
        said
    )
    # Five reads at 0.31, five times its length of single reads, one more read:
    # the reference disc's track 5 took 6.6 to 6.9 times its length on many of
    # the filed repeat rips since round 44, where this said "3 to 5 times".
    assert "test rig" in said and "takes up to 7 times" in said, said
    own = rip_estimate.describe(
        rip_estimate.estimate_rip(
            600,
            ReadRate(1200, 300, 4, (0.25, 0.2, 0.25, 0.3)),
            secure_rerip_matches=0,
            dynamic=False,
            max_retries=5,
        )
    )
    assert "own speed, the middle of its last 4 rips" in own and "4.0x" in own, own
    assert "about 112s to 4m" in own or "about 1m 52s to 4m" in own, own
    assert "finished no rip" in rip_estimate.describe(None)
    assert "not identified" in rip_estimate.describe(None, known=False)


def test_a_borrowed_speed_is_never_said_to_be_the_drives() -> None:
    """The lengths of the tests may use the rig's speed for another drive, and
    then they say so; a rip's own estimate does not use it at all."""
    said = read_rate.rig_rate().source
    assert "test rig" in said and "has finished no rip" in said, said
    assert "this drive model" not in said, "it is another model's"


def test_the_forecast_reaches_a_disc_read_twice_and_says_why_it_has_none() -> None:
    rate = read_rate.ReadRate(3600.0, 3600.0, 2)
    twice = rip_estimate.estimate_rip(
        3600.0,
        rate,
        secure_rerip_matches=2,
        dynamic=True,
        max_retries=5,
        second_read_without_accuraterip=True,
    )
    assert twice is not None and twice.unvouched_seconds is not None
    assert rip_estimate.forecast_range(twice)[1] == twice.unvouched_seconds
    assert "not identified" in rip_estimate.forecast_left(None, known=False).reason
    assert "not finished a rip" in rip_estimate.forecast_left(None).reason
