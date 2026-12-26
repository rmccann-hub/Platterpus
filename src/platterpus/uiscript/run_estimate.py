"""How long an acceptance run should take, said when it starts (TASKS D6).

The operator's first wording of the 2026-10-05 request: an overall estimate for
the acceptance run. The per-rip half exists (``rip_estimate``); this sums it over
the script's rips and adds the other steps. The parts, each with its source:

* each ``rip`` the chosen size runs: ``rip_estimate.estimate_rip`` for the tracks
  selected, at the settings the script has set by then (read with the runner's
  value parsers and the real ``apply_preset``), from this drive's reading speed.
  Low is the main pass; high is every read at the retry ceiling and, in dynamic
  mode, every track re-read too: a bound, not a forecast;
* each ``wait N``: N seconds, capped as the runner caps it;
* every other step, per section: what it took on the filed 2026-10-05 Full
  acceptance run (:data:`MEASURED_OTHER_S`, re-derived from the committed report
  by a test); a section that run never had is priced step by step
  (``step_costs.py``: a ``cyanrip`` read from its tracks, the slow verbs at their
  filed mean, any other step at the filed per-step mean) and named in the log;
* the runner's pause between steps (``TICK_MS``).

**Tri-state: unknown is not zero.** A rip or a read with no estimate (no track
length yet, or no measured speed) is counted and NAMED as not counted; so is the
time a person takes to change a disc (``swap-disc``). The figure stays "about",
never "at least": what it counts is a forecast a faster drive beats (2026-11-03:
"at least 6h 40m", run took 2 h 22 min), and a floor real runs come in under is
not a floor.

**Two sentences** (TASKS R263, the owner's 2026-12-04 design): :func:`describe`
is the one a person reads, a range in plain words ("about 14–17 h, plus the
time you take to change discs"); :func:`detail` is the log's, with every part
and every section left out or priced by step named. Each section's own figure
(:attr:`RunEstimate.sections`) feeds the console's running "Section 7 of 33"
line (:func:`run_progress`). Pure; the window reader is
``estimate_verbs.estimate_for_window``, which never raises.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from platterpus import rip_estimate
from platterpus.config import Config
from platterpus.goal_presets import GOAL_CUSTOM, apply_preset
from platterpus.read_rate import ReadRate
from platterpus.rip_estimate import rough
from platterpus.uiscript import run_sizes, run_timing, step_costs
from platterpus.uiscript.disc_gates import decide, parse_gate
from platterpus.uiscript.run_timing import section_of
from platterpus.uiscript.script import Step
from platterpus.uiscript.script_values import coerce_setting, parse_track_spec
from platterpus.uiscript.timing_verbs import section_will_skip
from platterpus.user_settings import with_values

#: The filed run the non-rip figures come from, and its date. A provenance label:
#: the path where the run was filed. Since HR-2 that file lives on the `evidence`
#: branch, and its fixture at ``tests/fixtures/evidence/<this path>`` is what
#: ``tests/test_uiscript_run_estimate.py`` re-derives the table below from.
MEASURED_FROM: Final[str] = (
    "docs/handshake/artifactsround30/round30oct05fullscriptreport.json"
)
MEASURED_ON: Final[str] = "2026-10-05"

#: Seconds each section's steps took on that run, leaving out ``rip``,
#: ``wait-for-rip`` (the rips, estimated instead) and ``wait`` (read from the
#: script instead). Whole seconds. ``""`` is the preamble before section A.
#: ``tests/test_uiscript_run_estimate.py`` re-derives this from the report.
MEASURED_OTHER_S: Final[dict[str, float]] = {
    "": 0.0,
    "A": 2.0,
    "B": 0.0,
    "C": 0.0,
    "D": 1.0,
    "E": 8.0,
    "F": 27.0,
    "G": 1.0,
    "H": 5.0,
    "I": 1.0,
    "J": 13.0,
    "K1": 9.0,
    "K2": 6.0,
    "K3": 6.0,
    "K4": 0.0,
    "L": 0.0,
    "M": 0.0,
    "N": 29.0,
    "P": 9.0,
    "P2": 6.0,
    "P3": 363.0,
    "Q": 0.0,
}

#: Every Config field a ``set`` line may name.
_CONFIG_FIELDS: Final[frozenset[str]] = frozenset(
    f.name for f in dataclasses.fields(Config)
)

#: The verbs that state a run's shape (the runner's ``_STRUCTURAL_VERBS``): a run
#: size never declines them. Tied to the runner's set by a test.
STRUCTURAL_VERBS: Final[frozenset[str]] = frozenset({"tier", "needs", "run-size"})


@dataclass(frozen=True)
class SectionCost:
    """One section's share of the run: where it starts, and what it costs."""

    #: The section's code ("A", "Z7"), "" for the preamble.
    name: str
    #: The index of its first step in the walked steps (its heading).
    first_step: int
    #: Seconds, on the main figure (every read agreeing).
    seconds: float
    #: True when it holds a step that waits on a person (a disc change).
    waits_on_a_person: bool = False
    #: Why part of it has no figure ("" when every step has one).
    uncounted: str = ""
    #: The real-time factor applied to its figure (``section_history``): 1.0
    #: when none; ``seconds`` already carries it, so the model's own figure is
    #: ``seconds / factor``.
    factor: float = 1.0


@dataclass(frozen=True)
class RunEstimate:
    """The parts of an acceptance run's estimate, known and unknown."""

    run_size: str
    #: Rip steps the size runs, and how many of them have an estimate.
    rips: int
    rips_estimated: int
    rips_low_s: float
    rips_high_s: float
    #: Why the rest have none ("" when every rip has one).
    rip_unknown_reason: str
    waits_s: float
    measured_s: float
    ticks_s: float
    #: Sections the run includes that the filed run never had: priced by step.
    unmeasured: tuple[str, ...]
    rate: ReadRate | None
    #: Seconds of those sections' steps, priced by `step_costs` (low, high).
    priced_low_s: float = 0.0
    priced_high_s: float = 0.0
    #: `cyanrip` reads that could not be priced, and why (the first reason).
    reads_unpriced: int = 0
    read_unknown_reason: str = ""
    #: Disc changes the run asks a person for (`swap-disc`), and whether one of
    #: them is a census (`until-none`), whose further discs are each a few minutes.
    swaps: int = 0
    census: bool = False
    #: Every section the size runs, in order, with its own figure.
    sections: tuple[SectionCost, ...] = ()
    #: Seconds added by real section times fed back (``section_history``), and
    #: the sections and factors that added them, for the log.
    learned_s: float = 0.0
    learned: tuple[tuple[str, float], ...] = ()

    @property
    def complete(self) -> bool:
        """True when nothing that will run was left out of the figure."""
        return (
            self.rips_estimated == self.rips
            and not self.unmeasured
            and not self.reads_unpriced
            and not self.swaps
        )

    @property
    def low_s(self) -> float:
        return (
            self.rips_low_s
            + self.waits_s
            + self.measured_s
            + self.ticks_s
            + self.priced_low_s
            + self.learned_s
        )

    @property
    def high_s(self) -> float:
        return (
            self.rips_high_s
            + self.waits_s
            + self.measured_s
            + self.ticks_s
            + self.priced_high_s
            + self.learned_s
        )


def _rip_cost(
    config: Config,
    selection: list[int] | None,
    lengths: Mapping[int, float],
    rate: ReadRate | None,
) -> tuple[float, float] | str:
    """``(low, high)`` seconds for one rip, or why it has no estimate."""
    if not lengths:
        return "no track length is known yet (the disc is not identified)"
    wanted = sorted(lengths) if selection is None else selection
    missing = [n for n in wanted if n not in lengths]
    if missing or not wanted:
        return f"no length is known for track(s) {missing or wanted}"
    audio = sum(lengths[n] for n in wanted)
    est = rip_estimate.estimate_rip(
        audio,
        rate,
        secure_rerip_matches=config.secure_rerip_matches,
        dynamic=config.secure_rerip_dynamic,
        max_retries=config.max_retries,
        second_read_without_accuraterip=config.second_read_without_accuraterip,
    )
    if est is None:
        return "this drive's reading speed is not known (it has finished no rip here)"
    high = est.seconds_high if est.seconds_high is not None else est.seconds
    if est.reread_high is not None:
        high += est.reread_high * audio
    return est.seconds, high


@dataclass
class _Tally:
    """One section's running figure during a walk."""

    name: str
    first_step: int
    #: Rips, waits and the runner's pauses, charged as they are met.
    seconds: float = 0.0
    waits_on_a_person: bool = False
    #: The filed run's figure for a section of that name, once per name.
    measured: float | None = None
    #: Its other steps, priced by `step_costs` (low, high).
    priced_low: float = 0.0
    priced_high: float = 0.0
    #: Why part of it has no figure ("" when every step has one).
    uncounted: str = ""
    #: The real-time factor its figure is multiplied by (1.0: none).
    factor: float = 1.0


@dataclass
class _Walk:
    """The running totals of one walk over a script (private to estimate_run)."""

    rips: int = 0
    estimated: int = 0
    low: float = 0.0
    high: float = 0.0
    waits: float = 0.0
    measured: float = 0.0
    ticks: float = 0.0
    priced_low: float = 0.0
    priced_high: float = 0.0
    reason: str = ""
    reads_unpriced: int = 0
    read_reason: str = ""
    swaps: int = 0
    census: bool = False
    unmeasured: list[str] = dataclasses.field(default_factory=list)
    sections: list[_Tally] = dataclasses.field(default_factory=list)
    learned: float = 0.0

    def add(self, seconds: float) -> None:
        """Charge ``seconds`` to the section being walked."""
        if self.sections:
            self.sections[-1].seconds += seconds


def estimate_run(
    steps: Sequence[Step],
    *,
    run_size: str,
    config: Config,
    track_lengths: Mapping[int, float],
    rate: ReadRate | None,
    tick_s: float,
    wait_cap_s: float,
    start_index: int = 0,
    section_factors: Mapping[str, float] | None = None,
    disc_id: str = "",
) -> RunEstimate:
    """The estimate for ``steps[start_index:]``, as the runner would run them.

    ``disc_id`` is the disc in the drive, when the window has identified one
    (TASKS R388): a section written for one rig's own disc (``if-disc is`` or
    ``not``) is then counted only where it will run, as the runner decides it,
    so a run on anyone else's disc is not told of hours it will decline. Only
    outside a ``run-block``: the disc loop's discs are not in the drive yet.
    With no disc identified, every section is counted, as before.

    Every step from the first is walked, because a ``run-size`` or a ``set``
    before ``start_index`` decides what the later steps do; only steps from
    ``start_index`` on are counted. A step the size declines does nothing, as in
    the runner, so its ``set`` lines do not apply either.

    ``section_factors`` are real section times fed back
    (``section_history.factors_for``): each named section's figure, once
    settled, is multiplied by its factor, and the seconds that adds are counted
    apart (:attr:`RunEstimate.learned_s`) so the log can say so.
    """
    declared: str | None = None
    section = ""
    selection: list[int] | None = None
    counted: set[str] = set()
    census_sections: set[str] = set()
    # TASKS R388: a section opened by `if-disc fills <need>` runs on one disc
    # of the loop at most (no need is filled twice), so it is counted once,
    # however many of the loop's runs carry it.
    once_sections: set[str] = set()
    repeat_census = False
    walk = _Walk()
    skipping = False
    multiple = rate.multiple if rate is not None else None
    for index, step in enumerate(steps):
        if not step.ok:
            continue
        verb, args = step.verb, step.args
        # `run-block`'s own line for each run ("run 2 of 6") opens no section: the
        # block's headings do, and the run's record is read the same way (R438).
        header = section_of(step.source) is not None
        if header:
            section = step.joined().strip("- ").split(".", 1)[0].strip()
            skipping = False
            # A census section repeats once per disc (a run-block of it); only
            # the first disc is counted, the rest are said in words.
            repeat_census = (
                section in census_sections or section in once_sections
            ) and section in counted
        elif skipping and verb not in STRUCTURAL_VERBS:
            continue  # N/A in the run: P5 and P6 with one build (TASKS R109)
        if verb == "run-size" and args:
            declared = run_sizes.parse_size(args[0])
        if not (
            verb in STRUCTURAL_VERBS or header or run_sizes.includes(run_size, declared)
        ):
            continue
        counting = index >= start_index and not repeat_census
        if counting and (header or not walk.sections):
            walk.sections.append(_Tally(section, index))
        if counting:
            walk.ticks += tick_s
            walk.add(tick_s)
        if verb == "if-disc" and args and args[0].lower() == "fills":
            once_sections.add(section)
        elif verb == "if-disc" and disc_id and not step.source.startswith("["):
            # Not inside a `run-block` (its steps' sources carry their run's
            # label): the disc loop's discs are not the one in the drive now.
            gate, _problem = parse_gate(args)
            if gate is not None:
                skipping = not decide(gate, disc_id, False)[0]
                continue
        if verb == "skip-if-same-build":
            skipping = section_will_skip(args)
            continue
        if verb == "set" and len(args) >= 2 and args[0] in _CONFIG_FIELDS:
            value, problem = coerce_setting(
                getattr(config, args[0]), " ".join(args[1:])
            )
            if not problem:
                config = with_values(config, {args[0]: value})
                if args[0] == "rip_goal" and value != GOAL_CUSTOM:
                    config = apply_preset(config, str(value))
        elif verb == "select-tracks" and args:
            spec = args[0].strip().lower()
            if spec == "all":
                selection = None
            elif spec == "none":
                selection = []
            else:
                numbers, problem = parse_track_spec(spec)
                selection = numbers if not problem else selection
        if not counting or verb in STRUCTURAL_VERBS or header:
            continue
        _count_step(
            walk,
            step,
            section,
            counted,
            census_sections,
            config,
            selection,
            track_lengths,
            rate,
            multiple,
            wait_cap_s,
        )
    _settle_sections(walk)
    _apply_factors(walk, section_factors or {})
    return RunEstimate(
        run_size,
        walk.rips,
        walk.estimated,
        walk.low,
        walk.high,
        walk.reason,
        walk.waits,
        walk.measured,
        walk.ticks,
        tuple(walk.unmeasured),
        rate,
        walk.priced_low,
        walk.priced_high,
        walk.reads_unpriced,
        walk.read_reason,
        walk.swaps,
        walk.census,
        tuple(
            SectionCost(
                s.name,
                s.first_step,
                s.seconds,
                s.waits_on_a_person,
                s.uncounted,
                s.factor,
            )
            for s in walk.sections
        ),
        walk.learned,
        tuple((s.name, s.factor) for s in walk.sections if s.factor != 1.0),
    )


def _count_step(
    walk: _Walk,
    step: Step,
    section: str,
    counted: set[str],
    census_sections: set[str],
    config: Config,
    selection: list[int] | None,
    track_lengths: Mapping[int, float],
    rate: ReadRate | None,
    multiple: float | None,
    wait_cap_s: float,
) -> None:
    """Charge one counted step to the walk. Never raises."""
    verb, args = step.verb, step.args
    if verb == "rip":
        walk.rips += 1
        cost = _rip_cost(config, selection, track_lengths, rate)
        if isinstance(cost, str):
            walk.reason = walk.reason or cost
            if walk.sections:
                walk.sections[-1].uncounted = walk.sections[-1].uncounted or cost
        else:
            walk.estimated += 1
            walk.low, walk.high = walk.low + cost[0], walk.high + cost[1]
            walk.add(cost[0])
        return
    if verb == "wait" and args:
        try:
            seconds = float(args[0])
        except ValueError:
            seconds = 0.0
        waited = min(max(seconds, 0.0), wait_cap_s) if math.isfinite(seconds) else 0.0
        walk.waits += waited
        walk.add(waited)
        return
    if verb == "next-disc":
        # The disc loop's ask (TASKS R388): a census's, each further disc a few
        # minutes and said in words; the person's time is not counted.
        walk.swaps += 1
        walk.census = True
        census_sections.add(section)
        if walk.sections:
            walk.sections[-1].waits_on_a_person = True
        counted.add(section)
        return
    if verb == "swap-disc":
        if any(a.lower() == "back" for a in args[:2]):
            # Back to the disc the run began with (TASKS R277): it asks only
            # when an earlier swap changed the disc, which that swap counted,
            # and it passes at once in a run that swaps nothing (Drive tests).
            counted.add(section)
            return
        walk.swaps += 1
        if walk.sections:
            walk.sections[-1].waits_on_a_person = True
        if any(a.lower() == "until-none" for a in args):
            walk.census = True
            census_sections.add(section)
        counted.add(section)
        return
    tally = walk.sections[-1] if walk.sections else None
    if tally is None:
        return
    if section in MEASURED_OTHER_S and section not in counted:
        tally.measured = MEASURED_OTHER_S[section]
    counted.add(section)
    if verb == "cyanrip":
        priced = step_costs.cyanrip_cost(args, track_lengths, multiple)
        if isinstance(priced, str):
            walk.reads_unpriced += 1
            walk.read_reason = walk.read_reason or priced
            tally.uncounted = tally.uncounted or priced
            return
        low, high = priced
    else:
        low = high = step_costs.step_cost(verb)
    tally.priced_low += low
    tally.priced_high += high


def _settle_sections(walk: _Walk) -> None:
    """Charge each section its filed figure or its priced one, whichever is more.

    **Why the larger.** The filed figures are keyed by section code, and the
    single tests reuse the Full acceptance run's codes for other work: Drive
    mode's section C is twelve reads of tracks 3 and 5, the Full acceptance run's
    section C took 0 s. A section whose priced reads come to more than the filed
    figure is not the section that was filed, so its price stands; otherwise the
    filed figure, which is the better witness, does. A section priced step by
    step is named in :func:`detail`.
    """
    for tally in walk.sections:
        if tally.measured is not None and tally.measured >= tally.priced_low:
            walk.measured += tally.measured
            tally.seconds += tally.measured
            continue
        if tally.priced_low <= 0 and tally.priced_high <= 0:
            continue
        walk.priced_low += tally.priced_low
        walk.priced_high += tally.priced_high
        tally.seconds += tally.priced_low
        if tally.name not in walk.unmeasured:
            walk.unmeasured.append(tally.name)


def _apply_factors(walk: _Walk, factors: Mapping[str, float]) -> None:
    """Multiply each named section's settled figure by its factor. Never raises.

    The seconds a factor adds are counted apart (``walk.learned``), so the total
    and the log both carry them; a section with no figure gains nothing.
    """
    for tally in walk.sections:
        factor = factors.get(tally.name)
        if (
            not isinstance(factor, int | float)
            or isinstance(factor, bool)
            or not math.isfinite(factor)
            or factor <= 0
            or factor == 1.0
            or tally.seconds <= 0
        ):
            continue
        added = tally.seconds * (float(factor) - 1.0)
        tally.seconds += added
        tally.factor = float(factor)
        walk.learned += added


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def person_note(est: RunEstimate) -> str:
    """What the figure leaves to a person, in words ("" when nothing)."""
    if not est.swaps:
        return ""
    if est.census:
        return (
            "plus the time you take to change discs, and a few minutes for each "
            "census disc"
        )
    return "plus the time you take to change discs"


def figure_range(est: RunEstimate) -> tuple[float, float]:
    """The total as the range a person is shown: the main figure's :func:`spread`.

    The main figure has every read agreeing. The retry-ceiling bound, which no
    filed run came near, is the log's.
    """
    low, high = spread(est)
    return est.low_s * low, est.low_s * high


def spread(est: RunEstimate) -> tuple[float, float]:
    """The range's two ends, as multiples of the main figure. Never raises.

    At the drive's own speed, how far a whole filed run fell from its figure
    (``run_timing.SPREAD_LOW`` to ``SPREAD_HIGH``). When the test rig's speed
    stands in (``ReadRate.rips`` is 0), the part of the figure that is reading
    has the wider range one such rip has (``rip_estimate.SEED_SPREAD``): the
    run's many rips are then all wrong the same way, so they do not even out.
    """
    whole = run_timing.SPREAD_LOW, run_timing.SPREAD_HIGH
    if est.rate is None or est.rate.rips > 0 or est.low_s <= 0:
        return whole
    reading = (est.rips_low_s + est.priced_low_s + est.learned_s) / est.low_s
    reading = min(1.0, max(0.0, reading))
    low, high = (
        reading * one_rip + (1 - reading) * run
        for one_rip, run in zip(rip_estimate.SEED_SPREAD, whole, strict=True)
    )
    return low, high


def _basis(est: RunEstimate) -> str:
    multiple = est.rate.multiple if est.rate is not None else None
    if not (est.rips or est.priced_low_s) or est.rate is None or not multiple:
        return ""
    return f"timed at {1 / multiple:.1f}x, {est.rate.source}"


def describe(est: RunEstimate) -> str:
    """The sentence a person reads: a range in plain words. Never names a section.

    What it cannot count is said in words ("plus the time you take to change
    discs"); which sections were priced by step, or left out, is :func:`detail`'s,
    for the log (the owner's 2026-12-04 design: no wall of section codes).
    """
    other = est.measured_s + est.waits_s + est.ticks_s + est.priced_low_s
    if est.rips and not est.rips_estimated:
        return (
            f"Run estimate ({est.run_size}): no total yet, because its "
            f"{_plural(est.rips, 'rip')} have no figure: {est.rip_unknown_reason}. "
            f"The other steps take about {rough(other)}."
        )
    low, high = figure_range(est)
    amount = (
        f"{rough(low)} to {rough(high)}" if rough(low) != rough(high) else rough(low)
    )
    sentence = f"Run estimate ({est.run_size}): about {amount}"
    note = person_note(est)
    if note:
        sentence += f", {note}"
    basis = _basis(est)
    if basis:
        sentence += f" ({basis})"
    if est.rips_estimated < est.rips or est.reads_unpriced:
        sentence += "; a few parts have no figure yet, named in the log"
    return sentence + "."


def detail(est: RunEstimate) -> str:
    """The log's sentence: every part, and everything priced by step or left out."""
    other = est.measured_s + est.waits_s + est.ticks_s
    parts = [
        f"Run estimate ({est.run_size}) in full: main figure {rough(est.low_s)}, "
        f"up to {rough(est.high_s)} if reads disagree and tracks need re-reading "
        "at the retry ceiling",
        f"{est.rips_estimated} of {_plural(est.rips, 'rip')} {rough(est.rips_low_s)}",
        f"measured steps and waits {rough(other)} (the {MEASURED_ON} Full "
        "acceptance run, plus this script's waits)",
    ]
    if est.learned:
        parts.append(
            f"real section times fed back, {rough(est.learned_s)} added: "
            + ", ".join(
                f"{name or 'preamble'} x{factor:.2f}" for name, factor in est.learned
            )
            + " (what each took over the model's figure, on this machine's own "
            "runs, or on the test rig's where this machine has not run it)"
        )
    if est.unmeasured:
        parts.append(
            f"priced step by step, {rough(est.priced_low_s)}: section(s) "
            f"{', '.join(s or 'preamble' for s in est.unmeasured)}, never measured "
            "on a filed run"
        )
    missing: list[str] = []
    if est.rips_estimated < est.rips:
        missing.append(
            f"{est.rips - est.rips_estimated} rip(s), because {est.rip_unknown_reason}"
        )
    if est.reads_unpriced:
        missing.append(
            f"{est.reads_unpriced} cyanrip read(s), because {est.read_unknown_reason}"
        )
    if est.swaps:
        missing.append(f"{_plural(est.swaps, 'disc change')} (a person's time)")
    sentence = "; ".join(parts)
    if missing:
        sentence += "; NOT counted: " + "; ".join(missing)
    return sentence + "."
