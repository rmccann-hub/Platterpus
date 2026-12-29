"""The transcript: what the run did, rendered for a human to paste back.

Two consumers, one source. The console shows this live, and the same records are
folded into the rip's JSON report so that **one file carries the whole session** —
the maintainer's standing preference: *"if there is a way to amalgamate logs or
anything into the json file this is the preferance, it must be below 25
megabytes."*

Every record carries its outcome, its elapsed time and its detail, and a run that
ended early says why. A transcript that stops without a verdict reads exactly
like a transcript of a run that passed, which is the failure this project keeps
paying for.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import ClassVar

from platterpus.uiscript.disc_ledger import render_summary
from platterpus.uiscript.folder_moves import FolderMove
from platterpus.uiscript.run_sizes import counts_as_evidence
from platterpus.uiscript.run_timing import Comparison, compare
from platterpus.uiscript.section_results import SectionResults, section_results
from platterpus.uiscript.step_label import without_label
from platterpus.uiscript.tiers import is_sweep


class Outcome(StrEnum):
    """What happened to one step.

    A ``StrEnum`` so it serialises into the JSON report without a converter, and
    so a transcript read by eye shows the word rather than an integer.
    """

    PASS = "pass"
    FAIL = "fail"  # an assertion did not hold — the script's finding
    ERROR = "error"  # the step could not run — our problem, not the script's
    # THESE TWO WERE SWAPPED RELATIVE TO THE AGREED VOCABULARY, AND WE FOUND IT
    # OURSELVES — round 18 §B2. Our `SKIPPED` was a CONSEQUENCE and the fork's is a
    # DECISION; our `BLOCKED` was a decision and theirs is a consequence. Two
    # vocabularies used the same two tokens for opposite halves of one distinction,
    # so *"adopt their word"* in either direction would have inverted both meanings
    # **in transcripts that still look well-formed**, and neither project's gate
    # could have seen it, because each side's tokens were internally consistent.
    #
    # Round 18 settled it structurally rather than by either side renaming quietly:
    # the spec names the CONCEPT and the TOKEN separately. These are ours moving to
    # the agreed spelling. The concepts are unchanged; only the words are.
    SKIPPED = (
        "skipped"  # DECLINED: we chose not to run it -> decide whether to escalate
    )
    BLOCKED = "blocked"  # PREVENTED: wanted to, could not -> fix the prerequisite; row stays unknown
    # Cannot be run on this equipment at all — different hardware, or permanently
    # unverified. Added in the same change: we had no machine state for it (our own
    # §B3 said so), so a step that is impossible here was reported as one we
    # declined, which reads as a choice we could reverse.
    UNREACHABLE = "unreachable"
    # A step that GATHERS rather than asserts. Added for `probe-ripper-wrapper`,
    # whose whole job is to record which link in the ripper chain fails to exit —
    # a fact worth having in the transcript and never a reason to fail a run,
    # because it changes no rip. Distinguishing it from PASS matters for honesty
    # in the other direction too: `[  ok  ]` beside a hanging wrapper would be a
    # transcript claiming an assertion held when none was made.
    INFO = "info"


#: The CONCEPT each token names, as round 18 settled it.
#:
#: **The concept and the token are separate columns, and this is that idea in code.**
#: Round 18's finding was that two projects can share a token and mean opposite
#: things by it; the structural fix was to name the concept independently of its
#: spelling, so a rename is one deliberate edit instead of two sides quietly
#: believing they agree.
#:
#: **A mapping rather than the enum's inline comments, because layout is not a data
#: structure.** The first conformance test read these meanings out of the comments
#: and `ruff format` broke it the same hour by wrapping one member onto two lines —
#: the reflowed-anchor failure this repo documents, arriving in a test written the
#: morning it was documented.
CONCEPT: dict[Outcome, str] = {
    Outcome.PASS: "pass",
    Outcome.FAIL: "assertion-failed",
    Outcome.ERROR: "harness-failed",
    Outcome.SKIPPED: "declined",
    Outcome.BLOCKED: "prevented",
    Outcome.UNREACHABLE: "unreachable",
    Outcome.INFO: "gathered",
}


#: Which OUTCOME VOCABULARY this report speaks. Bumped when a token changes
#: meaning — not when one is added.
#:
#: **Without this the rename would have created, inside our own archive, the exact
#: collision round 18 existed to fix.** ``"skipped"`` in a report written before
#: 2026-09-14 means *prevented*; in one written after it means *declined* —
#: opposite halves of one distinction, same six characters, and nothing in the file
#: to tell a reader which. Three committed handshake artifacts already carry the old
#: spelling and were sent to the fork as evidence
#: (``docs/handshake/outbound/artifacts/round-15-lap-13-run-report.json`` and the
#: two ``artifactsround08`` script reports); they are frozen and correct **for
#: vocabulary 1**.
#:
#: ``app_version`` was the only version this report carried, which makes the
#: vocabulary derivable only by looking up which release changed it — indirect,
#: and exactly the kind of provenance this project refuses elsewhere.
#:
#: **1** = pre-2026-09-14: ``skipped`` prevented, ``blocked`` declined, no
#: ``unreachable``.
#: **2** = round 18's agreed vocabulary: ``skipped`` declined, ``blocked``
#: prevented, ``unreachable`` added.
OUTCOME_VOCABULARY: int = 2

#: Outcomes that mean the step ran and did what it said.
#:
#: `INFO` belongs here: the step's contract is *"obtain a verdict"*, and it did.
#: Excluding it would count every gather-only step against the run's own tally
#: and make an acceptance pass look worse the more diagnostics it collected.
GOOD: frozenset[Outcome] = frozenset({Outcome.PASS, Outcome.INFO})

#: Outcomes that are a **verdict about the subject** rather than a statement about
#: the run. Only these three claim something is or is not true; the rest
#: (`SKIPPED`, `BLOCKED`, `UNREACHABLE`, `INFO`) say the step did not reach a
#: verdict, and say *why*.
#:
#: The distinction earns its place in tier 4, whose steps assert nothing (round 19
#: lap 1 §5.1) and whose outcomes are therefore converted to `INFO`. Converting the
#: non-verdicts too would be a real loss of fact: a pruned sweep step reported as
#: *gathered* claims data was collected from a step that never ran, which is the
#: same shape as the skipped-reads-like-passed defect the round was about. A sweep
#: may not assert; it must still be able to say it did not run.
VERDICTS: frozenset[Outcome] = frozenset({Outcome.PASS, Outcome.FAIL, Outcome.ERROR})


@dataclass
class StepRecord:
    """One executed step and its outcome."""

    line_no: int
    source: str
    outcome: Outcome
    detail: str = ""
    elapsed_s: float = 0.0
    #: Absolute path of anything the step produced (a screenshot). Recorded even
    #: when the file is later embedded elsewhere, because a reader needs to know
    #: it existed on disk.
    artifact: str = ""
    #: Tier of the block this step ran in, and that block's label. `None`/`""` on a
    #: run that declares no tiers — which is every committed script today, because
    #: round 18 agreed the procedure and round 19 assigns it. The fields arrive
    #: before their users on purpose: a transcript written now stays readable by a
    #: reader that expects them.
    #: True for a step that declares the run's SHAPE rather than testing anything —
    #: today `tier` and `needs`. Kept as a field rather than re-derived from
    #: `source` by the reader: the verb is known for certain at record time and
    #: guessing it back out of the script text is the kind of second, disagreeing
    #: surface this project keeps paying for.
    structural: bool = False
    tier: int | None = None
    tier_label: str = ""
    #: The run size this step belongs to (``None`` before any ``run-size`` line),
    #: and True when the chosen size DECLINED it. Only those declined steps are
    #: left out of :attr:`RunReport.ok`: the operator chose a smaller run, so the
    #: step is neither a failure nor a pass. Any other skip still fails ``ok``.
    run_size: str | None = None
    declined_by_size: bool = False
    #: True for a step of a Disc census the person ended (``swap-disc
    #: until-none``, TASKS R260): they chose how many discs to count, so the
    #: block's runs left over are declined, like a size's, and not a failure.
    declined_by_census: bool = False
    #: When the step was recorded, UTC ISO, to the second (TASKS R263): with
    #: ``elapsed_s`` it places the step on the clock, so a section's wall-clock
    #: start and end can be read back. "" on a record made before R263.
    ended_at: str = ""

    def as_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["outcome"] = self.outcome.value
        return data

    def headline(self) -> str:
        """This step's detail cut to its FIRST line, for a sentence that quotes it.

        **Why a quote is one line and not the whole detail.** `abort-if-failed`
        names the step that stopped a run, and it used to quote that step's whole
        detail. A failure such as `expect-ripper-under-test`'s is several lines
        — the sentence, the one command that fixes it, the banner it read — so the
        0.6.63 quick run printed it three times in the transcript (the step, the
        guard under it, and ENDED EARLY) and twice in the closing dialog, the
        second copy as "Why it stopped" directly under the first.

        **The cut is counted and says where the rest is**, because a quote that
        silently drops lines reads as the whole text (`CLAUDE.md`: a silent
        truncation reads as completeness). The full detail stays on the step's own
        entry, which every surface that quotes this also shows.
        """
        lines = self.detail.strip().splitlines()
        if not lines:
            return "no detail was recorded"
        more = len(lines) - 1
        if not more:
            return lines[0].strip()
        return (
            f"{lines[0].strip()} [{more} more line(s), printed in full with "
            f"L{self.line_no}]"
        )


@dataclass
class RunReport:
    """A whole run.

    ``ended_reason`` is empty for a run that reached the last step. Anything else
    is a real answer — "aborted at line 12", "stopped by the user", "the window
    closed" — and must survive into the JSON, because *why a batch stopped* is
    usually the finding.
    """

    started_at: str
    app_version: str
    #: The script EXACTLY as pasted, kept verbatim. A transcript that says which
    #: step failed but not what was asked of it is not reproducible, and this
    #: whole feature exists to produce evidence somebody else can act on. Bounded
    #: head-and-tail on the way into the JSON, never silently.
    script_source: str = ""
    steps: list[StepRecord] = field(default_factory=list)
    ended_reason: str = ""
    #: Which run size was chosen (`uiscript/run_sizes.py`). Anything but ``full``
    #: DECLINED part of the script on purpose, so its result is not evidence toward
    #: a version gate or a handshake close, and the transcript says so at the top.
    run_size: str = "full"
    #: The pre-built test this run is, and the blocks it ran (TASKS R188): "" and
    #: () for a hand run in the console. Evidence needs the Full test, or none.
    test_name: str = ""
    blocks: tuple[str, ...] = ()
    #: The run stopped because its drive had gone (``drive_gone_stop``, TASKS
    #: R419). Not in :meth:`as_dict`: ``ended_reason`` says it in words. Here so
    #: that :meth:`produced_no_artifacts` never drops such a run's bundle.
    stopped_for_drive: bool = False
    #: Directory holding this run's screenshots, if any were taken.
    artifact_dir: str = ""
    #: Problems found by reading the whole script BEFORE step 1 ran — today, the
    #: cyanrip invocations the sanitiser will refuse. One string per problem,
    #: naming the line.
    #:
    #: **Why up front rather than in situ.** A refusal is a run-time outcome, so
    #: on a 60-step hardware batch the operator learns about it forty minutes in,
    #: standing next to a drive, with the disc pass already spent. The information
    #: was available before the first step: the sanitiser is pure and the argv is
    #: in the file. Reporting it at the top costs nothing and turns an hour into a
    #: sentence. It does NOT stop the run — a refused step is still recorded as a
    #: failure in its own place, and stopping early would hide every finding
    #: behind it.
    preflight: list[str] = field(default_factory=list)
    #: How long the run should take, said when it started (TASKS D6,
    #: ``uiscript/run_estimate.py``). A sentence, not a number: what it could not
    #: count is part of it, and a bare figure would drop that.
    estimate: str = ""
    #: The same estimate as numbers, per section (TASKS R263,
    #: ``run_timing.estimate_block``): the run's start first, then one per
    #: ``run-estimate`` step, each stamped with its line. The first is the one
    #: the run's time is compared with (``timing`` in :meth:`as_dict`).
    estimates: list[dict[str, object]] = field(default_factory=list)
    #: The discs the run read and the needs each filled (TASKS R388,
    #: ``disc_ledger.NeedLedger.as_dict``): which disc filled which need, which
    #: needs were declined and why, which parts ran on each disc. Written each
    #: time it changes, so a run stopped early still says. ``{}`` for a run
    #: that asked for no disc this way.
    discs: dict[str, object] = field(default_factory=dict)
    #: Each folder of this run that left its place while it ran, and where it is
    #: now (TASKS R436, ``run_folder_watch``): the bundle packs from there too.
    folder_moves: list[FolderMove] = field(default_factory=list)

    #: Verbs whose EXECUTION can leave a file outside the transcript. A run that
    #: reached none of them has produced nothing the archive exists to carry:
    #: no album folder, no screenshot, no rig-check manifest.
    #:
    #: `snapshot` is deliberately absent — it renders into the transcript and
    #: writes no separate file, so counting it would make every run look like it
    #: had artifacts and the predicate below would always answer False.
    ARTIFACT_VERBS: ClassVar[frozenset[str]] = frozenset(
        {"rip", "screenshot", "rig-check"}
    )

    def produced_no_artifacts(self) -> bool:
        """True when this run's only output is its transcript and the app log.

        **Asked before building the evidence archive, and the asymmetry decides
        the shape of it.** Suppressing an archive that HAD evidence costs an
        overnight disc pass; building one nothing needed costs a dialog. So this
        answers True only when it is *certain* there is nothing — no executed
        `rip`, `screenshot` or `rig-check`, no `cyanrip` step that read the
        drive, and no `record-*` step (:meth:`_reads_the_drive`). A run that recorded NO steps also
        answers True: nothing executed, so nothing was produced.

        The genuinely doubtful case — a payload that is not a `RunReport` at all
        — cannot be judged here and belongs to the caller, which builds the
        archive rather than skipping it. Said explicitly because the first
        version of this docstring claimed False for an empty list while the code
        returned True, which is the kind of comment that outlives its code.

        Written 2026-09-08, after a run that aborted at section A four seconds in
        still packed a multi-hundred-megabyte archive (the app log dominates it)
        and put up a modal offering to open the folder. Three attempts produced
        three archives and three dialogs, and the maintainer's report was *"it
        keeps asking me to open a folder and makes a new compressed file"*.
        A precondition abort is exactly the run with nothing in it: 14 steps
        executed, 223 skipped, no disc touched.

        Never raises. A step whose source cannot be read is treated as an
        artifact-producing step, which is the safe direction here.
        """
        if self.stopped_for_drive:
            return False  # the app log says when the drive went: worth sending
        for step in self.steps:
            # PREVENTED — the batch aborted before this step, so it produced
            # nothing. Named `SKIPPED` until round 18's rename; the docstring
            # above ("223 skipped") describes this same state under the old word.
            if step.outcome is Outcome.BLOCKED:
                continue
            try:
                source = without_label(step.source)
                verb = source.split()[0].casefold()
            except Exception:  # noqa: BLE001 — an unreadable step is not proof
                return False
            if verb in self.ARTIFACT_VERBS or self._reads_the_drive(source):
                return False
        return True

    @staticmethod
    def _reads_the_drive(source: str) -> bool:
        """A `cyanrip` step naming the device, or any `record-*` step (TASKS R266:
        a census that passed 18 of 18 on 0.7.133 was told it had nothing to send)."""
        words = source.split()
        if not words:
            return False
        verb = words[0].casefold()
        if verb.startswith("record-"):
            return True
        cyanrip = verb in ("cyanrip", "cyanrip-alongside")
        return cyanrip and ("(device)" in words or "-d" in words)

    def counts(self) -> dict[str, int]:
        """Outcome tallies, every category present even at zero.

        Zeros are written out on purpose: "0 failures" is a measurement, and an
        absent key reads as "not checked" (`docs/testing.md` — record the
        denominator, don't recompute it).
        """
        tally = {outcome.value: 0 for outcome in Outcome}
        for step in self.steps:
            tally[step.outcome.value] += 1
        return tally

    @property
    def ok(self) -> bool:
        """True when nothing went wrong: every step passed or gathered, or was
        left out for a stated reason that is not a fault.

        Two reasons are forgiven, and only two: a step the chosen run SIZE
        declined, and a step this EQUIPMENT cannot run (``UNREACHABLE``: the
        offset refusal on a drive the AccurateRip list carries). Neither is a
        failure, and neither is a pass: ``UNREACHABLE`` stays out of
        :data:`GOOD`, so nothing counts it as one, and every sentence that states
        the verdict names the steps that did not run (:attr:`unreachable`,
        :func:`render`, the session's closing dialog). ``ok`` answers *did
        anything go wrong*; whether everything was CHECKED is a second question,
        asked separately, as :attr:`sweep_only` asks it for a sweep.

        **A sweep cannot rescue a failure, and the shape of this expression is why.**
        Round 19 lap 1 §5.1: *"a run whose tier 4 emits two hundred INFO rows and
        whose tier 2 emitted one FAIL is a FAILED run… a summary that lets the INFO
        count soften the FAIL is the skipped-reads-like-passed defect in a new
        suit."* ``all()`` over the steps cannot be outvoted by volume — there is no
        ratio here and there must never be one.
        """
        return (
            all(
                step.outcome in GOOD
                or step.outcome is Outcome.UNREACHABLE
                or (
                    (step.declined_by_size or step.declined_by_census)
                    and step.outcome is Outcome.SKIPPED
                )
                for step in self.steps
            )
            and not self.ended_reason
        )

    @property
    def unreachable(self) -> int:
        """How many steps could not run on this equipment at all.

        Emitted first by ``expect-offset-refusal`` (2026-10-06) on a drive the
        AccurateRip list carries, where the refusal it grades cannot happen.
        :attr:`ok` forgives them; this count is what keeps a forgiven step from
        reading as a checked one, in the RESULT line, the JSON and the dialog.
        """
        return sum(step.outcome is Outcome.UNREACHABLE for step in self.steps)

    @property
    def sweep_only(self) -> bool:
        """True when every step that ran was a sweep step, so nothing was asserted.

        The other half of §5.1: *"a green tier 4 is not evidence and must never be
        reported as any."* Such a run is legitimately :attr:`ok` — nothing failed,
        because nothing could — and rendering that as *"all checks passed"* would be
        a true flag on a false sentence, which is the failure mode this project
        keeps meeting (`cyanrip 0.9.3 / 0 missing`: every word accurate, the message
        wrong). ``ok`` answers *did anything go wrong*; this answers *was anything
        checked*, and only the pair is a verdict.

        Structural steps — the ``tier`` and ``needs`` declarations — are excluded:
        they state the shape of the run rather than testing anything, and counting
        them as checks would make a sweep look like it had asserted something merely
        because it announced itself.

        False for a run with no sweep steps at all, including an empty one. A run
        that asserted nothing because it never started is also not evidence, but it
        is a different problem and calling it a sweep would put a reassuring label
        on a harness that never ran.
        """
        real = [step for step in self.steps if not step.structural]
        return bool(real) and all(is_sweep(step.tier) for step in real)

    def timing(self) -> Comparison:
        """This run's time per section against its first estimate. Never raises."""
        return compare(
            self.estimates[0] if self.estimates else None,
            [step.as_dict() for step in self.steps],
        )

    def section_results(self) -> SectionResults:
        """The run by section, and which a release must pass (R165). Never raises."""
        return section_results([step.as_dict() for step in self.steps])

    @property
    def counts_as_evidence(self) -> bool:
        """Full size, and the Full test or no named test (`run_sizes`)."""
        return counts_as_evidence(self.run_size, self.test_name)

    def as_dict(self) -> dict[str, object]:
        """The shape embedded in the rip report's ``ui_script`` block."""
        return {
            "started_at": self.started_at,
            "app_version": self.app_version,
            # WHICH VOCABULARY THE `outcome` VALUES BELOW SPEAK. See
            # OUTCOME_VOCABULARY: two of the tokens changed meaning on 2026-09-14,
            # so a reader without this field cannot tell `"skipped"` meaning
            # *declined* from `"skipped"` meaning *prevented*.
            "outcome_vocabulary": OUTCOME_VOCABULARY,
            # The input, beside the outcome. The maintainer's instruction:
            # "you need to make sure errors and error logs record anything we
            # are inputting as well." A failure whose input is not recorded
            # cannot be reproduced by the person reading the report.
            "script_source": _bounded(self.script_source),
            "ended_reason": self.ended_reason or None,
            # A smaller run declined sections on purpose. Written beside `ok` so a
            # reader cannot count a green Quick run as the evidence a Full one is.
            "run_size": self.run_size,
            "test": self.test_name or None,
            "blocks": list(self.blocks),
            "counts_as_evidence": self.counts_as_evidence,
            "artifact_dir": self.artifact_dir or None,
            "preflight": list(self.preflight),
            "estimate": self.estimate or None,
            "estimates": list(self.estimates),
            # Which disc filled which need, and what ran on each (TASKS R388).
            "discs": self.discs or None,
            "folder_moves": [move.as_dict() for move in self.folder_moves] or None,
            # What each section took, set against the estimate (TASKS R263).
            "timing": self.timing().as_dict(),
            # Pass or fail by section, with the severity fixed for it (TASKS R165).
            "section_results": self.section_results().as_dict(),
            "counts": self.counts(),
            "ok": self.ok,
            # Beside `ok`, because `ok` forgives a step this equipment cannot run,
            # and a reader of `ok` alone would take that step for a checked one.
            "unreachable_lines": [
                step.line_no
                for step in self.steps
                if step.outcome is Outcome.UNREACHABLE
            ],
            "steps": [step.as_dict() for step in self.steps],
        }


#: Cap on the script text carried into `report.json`. Sized so every script we
#: SHIP fits whole. It was 20,000 under a comment saying it "only ever fires on an
#: accident", and it fired on every acceptance run: `rig_scripts/fullacceptance.txt`
#: is 69,020 characters (measured 2026-09-27), so the report kept 29% of the
#: script it ran. `tests/test_uiscript.py` reads the shipped scripts and fails when
#: one outgrows this, so the next raise is a decision rather than a surprise. It
#: stays a bound for an accidental paste: at most ~1.5 MB of JSON against the
#: maintainer's 25 MB ceiling, even if every character is escaped to six bytes.
MAX_SOURCE_CHARS: int = 256_000


def _bounded(text: str) -> str:
    """Head and tail, with the elision counted — never a silent truncation.

    Head *and* tail because the interesting part of an over-long paste is as
    likely to be at the end as the start, and a head-only cap drops exactly the
    line that explains it (`CLAUDE.md` — a silent truncation reads as
    completeness).
    """
    if len(text) <= MAX_SOURCE_CHARS:
        return text
    half = MAX_SOURCE_CHARS // 2
    dropped = len(text) - 2 * half
    return f"{text[:half]}\n… [{dropped} characters omitted] …\n{text[-half:]}"


def head_lines(report: RunReport) -> list[str]:
    """The transcript's top: which run this is, and what it counts for. Pure."""
    head = [
        "=" * 64,
        f"Platterpus UI script run — {report.started_at}",
        f"app: {report.app_version}",
    ]
    head.append(f"run size: {report.run_size}")
    if report.test_name:
        head.append(f"test: {report.test_name}; blocks: {', '.join(report.blocks)}")
    if report.estimate:
        head.append(report.estimate)
    if not counts_as_evidence(report.run_size):
        # At the top, where a reader starts: a smaller run declined sections on
        # purpose, and a reader who counts its green result
        # toward a version gate has been misled by the transcript, not by us.
        head.append(
            f"*** A {report.run_size.upper()} RUN: it declines part of the script, "
            "so it is NOT evidence toward a version or a handshake close ***"
        )
    elif not report.counts_as_evidence:
        head.append(
            f"*** NOT THE FULL TEST ({report.test_name}): it is NOT evidence toward "
            "a version or a handshake close ***"
        )
    if report.artifact_dir:
        # Named as the thing to upload, not as "where the screenshots went". The
        # runner writes `transcript.txt` and `report.json` into this same folder
        # when the run ends, so one path is the whole answer to "what do I send
        # back" — which is the question the operator actually has.
        head.append(f"saved to: {report.artifact_dir}")
        head.append("  (transcript.txt, report.json, and any screenshots)")
    if report.preflight:
        # Above the steps, because the point is that the reader sees it before
        # spending a disc pass finding out the same thing the slow way.
        head.append("")
        head.append(
            f"read before running — {len(report.preflight)} step(s) cannot run "
            "as written:"
        )
        head.extend(f"  {problem}" for problem in report.preflight)
    head.append("=" * 64)
    return head


def step_lines(step: StepRecord) -> list[str]:
    """One step's lines in the transcript. Pure."""
    mark = {
        Outcome.PASS: "  ok  ",
        Outcome.FAIL: " FAIL ",
        Outcome.ERROR: "ERROR ",
        Outcome.SKIPPED: " skip ",
        Outcome.BLOCKED: "BLOCK ",
        Outcome.UNREACHABLE: "N/A   ",
        Outcome.INFO: " info ",
    }[step.outcome]
    line = f"[{mark}] L{step.line_no:<4} {step.source}"
    if step.elapsed_s >= 0.05:
        line += f"   ({step.elapsed_s:.1f}s)"
    lines = [line]
    if step.detail:
        lines.extend(f"           {text}" for text in step.detail.splitlines())
    if step.artifact:
        lines.append(f"           -> {step.artifact}")
    return lines


def render(report: RunReport) -> str:
    """The transcript as plain text — what the console shows and the user pastes.

    Deliberately plain: it gets copied into a chat window, a GitHub issue and a
    JSON string, and anything relying on colour or terminal width would survive
    none of those.
    """
    tally = report.counts()
    head = head_lines(report)
    body = [line for step in report.steps for line in step_lines(step)]

    # What each section took against the estimate (TASKS R263): one table,
    # read from the same records the steps above are.
    timing = report.timing().table() if report.steps else []
    # Which disc filled which need, and what ran on each (TASKS R388): read
    # from the same ledger the report carries.
    discs = render_summary(report.discs) if report.discs else []
    # Which sections failed, and which of them a release must pass (TASKS R165).
    sections = report.section_results().table()
    tail = [
        "=" * 64,
        *discs,
        "=" * 64 if discs else "",
        *timing,
        "=" * 64 if timing else "",
        *sections,
        "=" * 64 if sections else "",
        "  ".join(f"{name}={count}" for name, count in tally.items()),
    ]
    tail = [line for line in tail if line]
    tail.extend(f"NOTE: {move.sentence()}" for move in report.folder_moves)
    if report.ended_reason:
        tail.append(f"ENDED EARLY: {report.ended_reason}")
    if report.ok and report.sweep_only:
        # A SWEEP IS NOT A PASS, and `ok` alone would say it was. Round 19 lap 1
        # §5.1: *"a green tier 4 is not evidence and must never be reported as
        # any."* Every step here reported INFO by construction, so "all checks
        # passed" would be a true flag on a false sentence — the `0 missing`
        # shape, where every word is accurate and the message is wrong.
        tail.append(
            "RESULT: gathered only — tier 4 asserts nothing, so this run is DATA "
            "for the next round, not evidence about this one"
        )
    elif report.ok and report.unreachable:
        # `ok`, because nothing went wrong, and NOT "all checks passed", because
        # a step this machine cannot run (an offset refusal on a drive the
        # AccurateRip list carries) was not checked. The same shape as a smaller
        # run's line below, which says the same thing about its declines.
        declined = (
            ""
            if counts_as_evidence(report.run_size)
            else (
                f"; this {report.run_size} run also declined the sections marked skip"
            )
        )
        tail.append(
            "RESULT: every step this equipment can run passed; "
            f"{report.unreachable} step(s) cannot run on it (marked N/A above), "
            f"so they are not passes and this run does not cover them{declined}"
        )
    elif report.ok and not counts_as_evidence(report.run_size):
        # `ok` is True when nothing failed; a smaller run is ok with sections
        # declined, and "all checks passed" would claim the ones it never ran.
        tail.append(
            f"RESULT: every step this {report.run_size} run ran passed; the "
            "sections it declined are marked skip above"
        )
    else:
        tail.append(
            "RESULT: " + ("all checks passed" if report.ok else "see failures above")
        )
    tail.append("=" * 64)
    return "\n".join(head + body + tail)
