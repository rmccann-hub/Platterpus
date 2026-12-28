"""The committed rig scripts are checked by the real language, not by eye.

**Why this file exists.** `src/platterpus/rig_scripts/*.txt` are the tests this
project actually runs on hardware — `CLAUDE.md`'s *a new testing capability is a
SCRIPT VERB* means the script language is where the acceptance suite is written.
They are committed artifacts and until now **nothing parsed them**. So a step
naming a setting that does not exist looked identical to one that works, right up
until an unattended two-hour run recorded an ERROR for it — and then the run's own
summary line reported `error=3` without saying which three, so the defect survived
being measured.

They moved out of `docs/` and INTO the package on 2026-08-28, which is why the
constant below points where it does. A test the program cannot open is a test the
operator has to fetch by hand, and an AppImage user had no copy of the acceptance
script at all — see the `package-data` note in `pyproject.toml`.

Found the way it always is: the acceptance script carried

    set paranoia_passes 3
    expect paranoia_passes 3

and `paranoia_passes` has never been a field of :class:`~platterpus.config.Config`
in this repository's history. Both steps errored on every run of that script.
They are two of the three errors in the 2026-08-23 full acceptance pass.

**A comment where a check belongs is not a fix** (`CLAUDE.md`), so the fix is this
sweep rather than the corrected line. The population is DERIVED from the
directory, not listed here: a typed list is the hand-maintained field that rots,
inside a test written about an artifact that rotted.
"""

from __future__ import annotations

import dataclasses
import re
import sys
from pathlib import Path
from typing import Final

import pytest
from conftest import ROUND_STATES, repo_files, supply_round_state

from platterpus.config import Config
from platterpus.goal_presets import GOAL_CUSTOM, apply_preset
from platterpus.uiscript import script as uiscript
from platterpus.uiscript import script_files, verbs
from platterpus.uiscript.runner import _coerce_setting

#: The scripts themselves, INSIDE the package so the running program can open
#: them (`platterpus.test_session.builtin_acceptance_script`).
RIG_SCRIPTS: Path = (
    Path(__file__).resolve().parents[1] / "src" / "platterpus" / "rig_scripts"
)
#: The prose (`docs/rig-scripts/README.md` and friends), which stays under
#: `docs/`. The overnight/morning shell wrappers that also lived there were
#: retired once `--run-script` could reach the packaged scripts and Tools → Run
#: acceptance test… did their job in the app, and their tests went with them.
#: What those tests protected that still applies is tested where it now lives:
#: the sleep lock's probe and loud downgrade in `tests/test_sleep_inhibit.py`,
#: the session's precondition abort, lock release and one bundle in
#: `tests/test_ui_acceptance_session.py`. (The collector's own version-probe
#: bound has no successor: the app asks the adapter, whose bound it compared
#: against.) Two constants
#: rather than one plus `.parent` arithmetic: the old single constant was used
#: BOTH as "where the scripts are" and, via `.parent`, as "the docs root", so
#: moving the scripts would have silently repointed the doc lookups too.
DOCS: Path = Path(__file__).resolve().parents[1] / "docs"

#: Verbs that only make sense as a `set`/`expect` subject if the name is a real
#: config field. Kept as a tuple rather than inlined so a new settings verb has
#: one place to join.
SETTING_VERBS: tuple[str, ...] = ("set", "expect", "expect-contains")


def _scripts() -> list[Path]:
    return sorted(RIG_SCRIPTS.glob("*.txt"))


def test_there_are_scripts_to_check() -> None:
    """The floor. Every test below iterates a glob, and a glob that matches
    nothing passes each of them silently — `CLAUDE.md`'s *can this check be
    satisfied by finding nothing?* applied to the population rather than to a
    single assertion."""
    found = _scripts()
    assert len(found) >= 3, f"only {len(found)} rig script(s) under {RIG_SCRIPTS}"


@pytest.mark.parametrize("path", _scripts(), ids=lambda p: p.name)
def test_every_step_names_a_verb_that_exists_and_is_built(path: Path) -> None:
    """A verb with no handler is an ERROR at dispatch, hours into an unattended run.

    Both halves matter and they fail differently: an unknown verb is a typo, a
    known-but-unbuilt verb is a capability the generated reference advertises and
    the runner cannot serve. `expect-status` was the second kind and cost step 179
    of 288 on the 2026-08-23 run.
    """
    known = {v.name for v in verbs._VERB_LIST}
    built = {v.name for v in verbs._VERB_LIST if v.implemented}
    steps = uiscript.parse(path.read_text(encoding="utf-8"))
    assert steps, f"{path.name} parsed to no steps at all"
    problems = [
        f"line {step.line_no}: {step.verb!r} "
        + ("is not a verb" if step.verb not in known else "has no handler")
        for step in steps
        if step.verb not in built
    ]
    assert not problems, f"{path.name}\n" + "\n".join(problems)


def test_every_script_file_we_send_is_one_the_app_can_run() -> None:
    """A script kept outside the package is checked as the app checks a chosen file.

    `docs/rig-scripts/` holds a round's own script, sent to the owner to run from
    Run tests → Script file. Nothing in the package lists it, so no test above
    reads it: a step the app does not know would be met on the owner's machine.
    The settings it names are checked too, which the app's own check does not do.
    """
    sent = sorted((DOCS / "rig-scripts").glob("*.txt"))
    assert sent, "no script file under docs/rig-scripts/: drop this test with them"
    fields = set(Config.__dataclass_fields__)
    for path in sent:
        check = script_files.check_script_file(path)
        assert not check.problems, f"{path.name}: {check.problems}"
        unknown = [
            f"line {step.line_no}: {step.args[0]}"
            for step in uiscript.parse(check.text)
            if step.verb in SETTING_VERBS and step.args[0] not in fields
        ]
        assert not unknown, f"{path.name} names no setting of ours: {unknown}"


#: Steps that end a `rip` the script started: it finished, it was cancelled, or
#: the dialog in front of it stopped it before it began.
_RIP_ENDERS: Final[frozenset[str]] = frozenset(
    {"wait-for-rip", "cancel-rip", "expect-no-rip"}
)
#: Steps that read the rip's result or need the drive to themselves, so must
#: never run while a `rip` of the script's own is still reading.
_NEEDS_THE_RIP_ENDED: Final[frozenset[str]] = frozenset(
    {"record-accuracy", "cyanrip", "swap-disc", "expect-drive-free", "select-tracks"}
)


@pytest.mark.parametrize("path", _scripts(), ids=lambda p: p.name)
def test_no_step_reads_the_drive_or_the_result_while_a_rip_still_reads(
    path: Path,
) -> None:
    """Every `rip` is ended (`wait-for-rip`, `cancel-rip`, `expect-no-rip`) before
    a step that reads its result or needs the drive.

    The owner's Full acceptance run of 2026-12-08 (0.7.134) went 9 to 10 hours
    and stopped: X7 started a rip, its two eject steps returned at once (the
    lock was not held), and `record-accuracy` ran with the rip still reading.
    Every step after found it still reading and refused, the damaged disc was
    never asked for, and Z4 aborted the run. Nothing here checked that a `rip`
    is waited for before what depends on it.
    """
    pending: int | None = None
    problems: list[str] = []
    steps = uiscript.parse(path.read_text(encoding="utf-8"))
    for step in steps:
        if step.verb == "rip":
            if pending is not None:
                problems.append(
                    f"line {step.line_no}: a second rip while line {pending}'s "
                    "rip was never ended"
                )
            pending = step.line_no
        elif step.verb in _RIP_ENDERS:
            pending = None
        elif pending is not None and step.verb in _NEEDS_THE_RIP_ENDED:
            problems.append(
                f"line {step.line_no}: {step.verb!r} while line {pending}'s rip "
                "has not been waited for"
            )
            pending = None
    assert not problems, f"{path.name}\n" + "\n".join(problems)


def test_the_rip_ended_check_finds_the_x7_shape() -> None:
    """The check above can fail: X7 as it shipped in 0.7.134, with no wait."""
    text = (
        "select-tracks 1-3\nrip\nwait 60\neject-while-ripping\n"
        "press-eject-button 120\nrecord-accuracy lockedeject\n"
    )
    steps = uiscript.parse(text)
    assert [s.verb for s in steps][-1] == "record-accuracy"
    pending = None
    found = False
    for step in steps:
        if step.verb == "rip":
            pending = step.line_no
        elif step.verb in _RIP_ENDERS:
            pending = None
        elif pending is not None and step.verb in _NEEDS_THE_RIP_ENDED:
            found = True
    assert found


@pytest.mark.parametrize("path", _scripts(), ids=lambda p: p.name)
def test_every_setting_named_is_a_real_config_field(path: Path) -> None:
    """**The regression test for the defect that prompted this file.**

    `set`/`expect` take a *config.toml field name*, and the runner reports
    ``no setting called 'x'`` at run time — which is the right behaviour and the
    wrong moment. Checked here against the real dataclass, so the same mistake
    fails in CI in milliseconds instead of on a rig two hours in.
    """
    fields = {f.name for f in dataclasses.fields(Config())}
    assert fields, "Config has no fields — this check is measuring nothing"
    steps = uiscript.parse(path.read_text(encoding="utf-8"))
    problems = [
        f"line {step.line_no}: {step.verb} {step.args[0]!r} is not a Config field"
        for step in steps
        if step.verb in SETTING_VERBS and step.args and step.args[0] not in fields
    ]
    assert not problems, f"{path.name}\n" + "\n".join(problems)


@pytest.mark.parametrize("path", _scripts(), ids=lambda p: p.name)
def test_every_scripted_cyanrip_invocation_survives_the_sanitiser(path: Path) -> None:
    """A committed script must not carry a step the argv guard will refuse.

    `sanitise_cyanrip_args` re-establishes the `-N` chokepoint for the one route
    to the ripper that bypasses it. A refused step is not a safety failure — the
    guard did its job — but it *is* a step that will never run, recorded in a file
    somebody will run unattended. Delegating to the real function rather than
    restating its rule is the point: a second copy of a safety check is a second
    thing to drift.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    problems: list[str] = []
    for step in uiscript.parse(path.read_text(encoding="utf-8")):
        if step.verb != "cyanrip":
            continue
        # As the runner's preflight sees it: `(offset)` stands in as a valid value
        # here and is range-checked on the real one when the step runs.
        refusal = uiscript.sanitise_cyanrip_args(
            uiscript.args_as_preflight_sees_them(list(step.args))
        )
        marked = _refusal_is_declared(lines, step.line_no)
        argv = f"cyanrip {' '.join(step.args)}"
        if refusal is not None and not marked:
            problems.append(f"line {step.line_no}: {argv} -> {refusal}")
        # THE OTHER DIRECTION, and it is the half that rots. A marker left over a
        # step the guard now admits would read as "this is refused on purpose"
        # about an argv that runs — so the marker must be as falsifiable as the
        # refusal it documents.
        if refusal is None and marked:
            problems.append(
                f"line {step.line_no}: {argv} carries EXPECT-SANITISER-REFUSAL "
                f"but the sanitiser now allows it — remove the marker or the "
                f"comment is describing a guard that no longer fires"
            )
    assert not problems, f"{path.name}\n" + "\n".join(problems)


#: How far above a step the marker may sit. A window rather than "the line
#: directly above" because these scripts are heavily commented and the reason
#: belongs in prose with the step, not crammed onto one line.
_MARKER_WINDOW: int = 14
_MARKER: str = "EXPECT-SANITISER-REFUSAL:"


def _refusal_is_declared(lines: list[str], line_no: int) -> bool:
    """Does a comment shortly above ``line_no`` declare the refusal deliberate?

    The declaration lives in the SCRIPT, not in an allowlist here, for the reason
    `CLAUDE.md` gives about names that cross machines: a list in a test file is a
    second description of a fact the artifact can state itself, and the two drift.
    It also travels — the fork runs these scripts too.
    """
    start = max(0, line_no - 1 - _MARKER_WINDOW)
    return any(_MARKER in line for line in lines[start : line_no - 1])


@pytest.mark.parametrize("path", _scripts(), ids=lambda p: p.name)
def test_no_step_failed_to_parse(path: Path) -> None:
    """The parser records a per-step `error` instead of raising; read it.

    Without this the checks above skip a malformed line rather than failing on it,
    which is the quiet-truncation shape: a script with a broken step would pass
    every assertion in this file.
    """
    steps = uiscript.parse(path.read_text(encoding="utf-8"))
    broken = [f"line {s.line_no}: {s.source!r} -> {s.error}" for s in steps if s.error]
    assert not broken, f"{path.name}\n" + "\n".join(broken)


# --- The acceptance script and the pin under review are ONE key ---------------

ACCEPTANCE: Path = RIG_SCRIPTS / "fullacceptance.txt"

#: `expect-cyanrip platterpus-fork-g<sha>` — the build the acceptance run asserts
#: it is grading. Matched on the whole tail so a prefix cannot satisfy it.
_ASSERTED_BUILD = re.compile(
    r"^expect-cyanrip\s+platterpus-fork-g(?P<sha>[0-9a-f]{7,40})\s*$",
    re.MULTILINE,
)


def test_the_acceptance_script_hardcodes_no_cyanrip_build_tag() -> None:
    """**The regression test for a defect that recurred three times in two days.**

    Two surfaces answered *"which cyanrip build is this run about?"* with
    different keys: the script carried a literal `platterpus-fork-g796df32`, while
    the in-app install route resolves the fork's `release-manifest.json` `beta`
    channel. They then published `f2c0506` and `d9c058c` on that channel. Each
    time, an operator following our own instructions installed the build we sent
    them to and **failed section A in the first four seconds**, told they were on
    the wrong one.

    Changing the literal three times was not the fix. The fork named the shape in
    their round-14 lap 4 §C: *"a hardcoded build tag in a committed script is a
    second copy of a fact that lives in release-manifest.json. Two places holding
    one fact, and only one of them has a checker."*

    So the script now says `expect-ripper-under-test`, which reads
    `PIN_UNDER_REVIEW` — itself derived from the newest inbound handshake lap by
    `tests/test_handshake_pin_under_review.py`. One key, three surfaces. **This
    test asserts the ABSENCE of the second copy**, because a test that merely
    checked the literal was current would have passed on all three wrong days.
    """
    text = ACCEPTANCE.read_text(encoding="utf-8")
    steps = uiscript.parse(text)
    literals = [
        f"line {s.line_no}: {s.source.strip()}"
        for s in steps
        if s.verb == "expect-cyanrip"
        and s.args
        and re.fullmatch(r"platterpus-fork-g[0-9a-f]{7,40}", s.args[0] or "")
    ]
    assert not literals, (
        "fullacceptance.txt asserts a LITERAL cyanrip build tag:\n  "
        + "\n  ".join(literals)
        + "\nUse `expect-ripper-under-test`, which reads the constant the "
        "handshake record derives. A literal here is a second copy of a fact "
        "the fork publishes, and it went stale three times in two days."
    )
    assert any(s.verb == "expect-ripper-under-test" for s in steps), (
        "the acceptance script no longer asserts WHICH cyanrip build it is "
        "grading. That assertion is what stops a multi-hour pass running against "
        "the wrong ripper, which is the one mistake that invalidates the run."
    )

    # **THE COMMENTS TOO, and that is not padding — it is where the copy actually
    # survived.** The sweep above reads parsed STEPS, so it went green on
    # 2026-09-01 while the file's own "BEFORE YOU START" header told the operator
    # the wanted build was `0.9.4-rc2+platterpus.10` (`d9c058c`) and warned them
    # off `+platterpus.11` — which by then was the pin round 15 had opened on, so
    # the prose sent them to the one build section A would abort on. Nobody reads
    # a step to decide what to install; they read the header.
    #
    # `CLAUDE.md`: *enforce a rule across the codebase, not at the place it was
    # learned.* The rule was "no second copy of the build tag" and it was enforced
    # against the half a parser can see.
    prose = [
        f"line {n}: {line.strip()}"
        for n, line in enumerate(text.splitlines(), start=1)
        if line.lstrip().startswith("#")
        and re.search(r"platterpus-fork-g[0-9a-f]{7,40}|platterpus\.\d+", line)
    ]
    assert not prose, (
        "fullacceptance.txt names a cyanrip BUILD in prose:\n  "
        + "\n  ".join(prose)
        + "\nThe header must send the operator to `Help -> Check for cyanrip "
        "updates...`, never to a build tag. A tag written here is a second copy "
        "of a fact that moves every round, and it has now gone stale twice."
    )


def test_the_under_review_verb_matches_the_build_the_record_names() -> None:
    """The verb's expectation is the record's, not a copy of it.

    Asserted through the same construction the handler uses, so a change to
    either the branch name or the constant fails here rather than producing an
    assertion that can never match any real banner.
    """
    from platterpus.deps import fork_source

    expected = f"{fork_source.FORK_BRANCH}-g{fork_source.PIN_UNDER_REVIEW}"
    assert re.fullmatch(r"platterpus-fork-g[0-9a-f]{7,40}", expected), expected


def test_the_pin_under_review_has_a_release_sequence() -> None:
    """A build the acceptance run installs must be placeable in the fork's order —
    **when the fork has published it**, which is now declared rather than assumed.

    Without a row, `release_seq_for_commit` returns `None` and the ripper offer
    tells an operator sitting on a **published release** that they are on *"a
    mid-round test pin, or a commit installed by hand"* — every clause of it wrong.
    That was reported by the maintainer on 2026-08-17, fixed by adding one row, and
    the fork quoted our own prediction back a day later when it recurred: *"it
    returns every time you publish and we do not."*

    **What changed in round 16.** That harm presumes the pin IS a published
    release, which was true for rounds 14 and 15 and is not true now: the fork
    opened round 16 on `a9aedf0`, absent from their ledger and their manifest.
    Round 15 was *"the first pin chosen as a subject by having been released"* —
    one round, not a standing rule — so requiring a row unconditionally asserted
    something about the world that had stopped being true, and the fix is **not**
    to invent a sequence, which would make this check pass for the wrong reason.

    So the invariant is now the **pairing**: `PIN_UNDER_REVIEW_IS_PUBLISHED` must
    agree with whether a row exists, in both directions. Declaring published
    without a row still fails with the 2026-08-17 message; leaving a stale row
    after declaring unpublished fails too, because the offer would then place a
    build in an order the fork never gave it.
    """
    from platterpus.deps import fork_source

    pin = fork_source.PIN_UNDER_REVIEW
    seq = fork_source.release_seq_for_commit(pin)
    declared = fork_source.PIN_UNDER_REVIEW_IS_PUBLISHED

    if declared:
        assert seq is not None, (
            f"{pin} is declared a PUBLISHED release (PIN_UNDER_REVIEW_IS_PUBLISHED) "
            f"and has no row in FORK_RELEASE_SEQ_BY_PIN, so the ripper offer cannot "
            f"place it in the fork's release order — it will tell an operator on a "
            f"published release that they are on a hand-installed commit. Add the "
            f"row from the fork's release ledger, or set the flag False if they "
            f"have not published it."
        )
    else:
        assert seq is None, (
            f"{pin} is declared NOT published (PIN_UNDER_REVIEW_IS_PUBLISHED) yet "
            f"FORK_RELEASE_SEQ_BY_PIN gives it sequence {seq}. One of the two is "
            f"stale. A row for an unpublished build puts it in an order the fork "
            f"never gave it, which is the same defect as a missing row for a "
            f"published one, pointed the other way."
        )


def test_the_pin_under_review_is_resolved_in_the_consumer_flag_set() -> None:
    """**Regression for all nine rips of the 2026-08-24 run logging no consumer.**

    `--consumer` is gated on `BUILD_TAGS_ACCEPTING_CONSUMER_FLAG`, a hand-kept set
    of build tags. None of round 14's three betas were in it, so every rip logged
    `Consumer: not identified (no --consumer given)` — the tag that records which
    program drove the rip, missing throughout the round whose entire subject is
    provenance on a released pair.

    That is the third instance in two days of the same shape the fork named: *a
    second copy of a fact, and only one copy has a checker.* This is the checker.
    It does not assert the answer is "yes" — a build genuinely lacking the flag is
    a real state and must stay expressible. It asserts the question has been
    **asked** of the build we are about to install, so the next pin move cannot
    re-open the gap in silence.
    """
    from platterpus.deps import fork_source

    tag = f"{fork_source.FORK_BRANCH}-g{fork_source.PIN_UNDER_REVIEW}"
    known = {t.casefold() for t in fork_source.BUILD_TAGS_ACCEPTING_CONSUMER_FLAG}
    assert known, "the consumer-flag set is empty — this check measures nothing"
    assert tag.casefold() in known, (
        f"{tag} is the pin under review — the build the acceptance run installs — "
        f"and it is not in BUILD_TAGS_ACCEPTING_CONSUMER_FLAG, so every rip on it "
        f"will log 'Consumer: not identified (no --consumer given)'. Add it if the "
        f"fork's published flag table lists -u/--consumer for that build; if it "
        f"genuinely does not accept the flag, say so here in a comment and change "
        f"this test to expect that."
    )


def _round_of(path: Path) -> int | None:
    """The round a handshake file belongs to, from its canonical name."""
    match = re.match(r"^round-0*(\d+)", path.name)
    return int(match.group(1)) if match else None


def _closed_round_numbers() -> set[int]:
    """Rounds `scripts/handshake.py` reports as CLOSED — its logic, not a copy.

    An open round's laps must not contribute approved pins: both sides declare
    their verdict over several laps, and the side that says `GO` last leaves the
    other's newest file recording a stale verdict. Re-deriving closure here would
    give the repo a second opinion about the one thing the release gate turns on.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "_hs_status", DOCS.parent / "scripts" / "handshake.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["_hs_status"] = module
    spec.loader.exec_module(module)
    numbers: set[int] = set()
    for line in module.round_status():
        match = re.match(r"^round-0*(\d+):.*-> CLOSED\s*$", line)
        if match:
            numbers.add(int(match.group(1)))
    return numbers


def approved_pin_declared_by(text: str) -> str | None:
    """The pin a lap declares APPROVED, or ``None`` — **both verdicts, or neither**.

    Extracted from the sweep below so the rule can be driven directly. It has to
    be: on the committed record, requiring the peer verdict as well as ours is
    *unaffected* by a revert probe — the only pin it excludes is `9048082`, a
    withdrawn round-7 test pin the install menu does not offer. So the half of
    this rule that enforces `CLAUDE.md` rule #12 obligation (1) has **no real
    input that exercises it**, and a comment asserting it works is not a check.

    The rule, from that obligation: *a round closes only when BOTH sides declare
    GO — one side's GO against the other's HOLD is an open round.* A missing peer
    verdict is therefore not a pass either; it is the "we did not record their
    answer" state, which is the same one-half-of-a-two-half-contract failure.
    """
    pin = re.search(r"^HANDSHAKE-PIN:\s*([0-9a-f]{7,40})\b", text, re.M)
    if pin is None:
        return None
    ours = re.search(r"^HANDSHAKE-VERDICT:\s*\**\s*(\w+)", text, re.M)
    theirs = re.search(r"^HANDSHAKE-PEER-VERDICT:\s*\**\s*(\w+)", text, re.M)
    if ours is None or theirs is None:
        return None
    if ours.group(1).upper() == "GO" and theirs.group(1).upper() == "GO":
        return pin.group(1)
    return None


@pytest.mark.parametrize(
    ("ours", "theirs", "approved"),
    [
        ("GO", "GO", True),
        # The asymmetric cases rule #12 exists for. Both are real states from our
        # own record: round 7 lap 35 was GO/HOLD, round 8 lap 10 GO/OPEN.
        ("GO", "HOLD", False),
        ("GO", "OPEN", False),
        ("HOLD", "GO", False),
        ("OPEN", "GO", False),
        ("OPEN", "OPEN", False),
        ("HOLD", "HOLD", False),
    ],
)
def test_a_pin_is_approved_only_when_BOTH_verdicts_say_GO(
    ours: str, theirs: str, approved: bool
) -> None:
    """The rule, driven on every combination the record can produce.

    The sweep that uses this cannot exercise the peer half — a revert probe says
    so — so it is exercised here instead, which is the only place it can be.
    """
    text = (
        f"HANDSHAKE-PIN: abc1234\n"
        f"HANDSHAKE-VERDICT: {ours}\n"
        f"HANDSHAKE-PEER-VERDICT: {theirs}\n"
    )
    assert (approved_pin_declared_by(text) == "abc1234") is approved


def test_a_lap_with_no_peer_verdict_recorded_is_not_an_approval() -> None:
    """Absence is not agreement. Eleven round-7 laps carry a pin and no peer
    verdict at all; counting those as approval is how `2f950c8` — a build named
    only by `HOLD` laps — ended up in a set the menu was checked against."""
    assert (
        approved_pin_declared_by("HANDSHAKE-PIN: abc1234\nHANDSHAKE-VERDICT: GO\n")
        is None
    )


def test_the_bolded_verdict_spelling_is_still_read() -> None:
    """Laps write `**GO**` at a line start. A pattern that only matched a bare
    word would silently approve nothing, which fails safe here but would make the
    sweep vacuous rather than wrong — the harder failure to notice."""
    text = (
        "HANDSHAKE-PIN: abc1234\n"
        "HANDSHAKE-VERDICT: **GO**\n"
        "HANDSHAKE-PEER-VERDICT: **GO**\n"
    )
    assert approved_pin_declared_by(text) == "abc1234"


def test_the_install_menu_offers_the_build_the_acceptance_gate_demands() -> None:
    """The relation neither side's own tests can express.

    `ripper_choices()` is what `--install-ripper list` prints — the builds the app
    tells an operator it can install. `fullacceptance.txt` asserts
    `expect-ripper-under-test`, which keys on `PIN_UNDER_REVIEW`. Both were
    correct about themselves and their tests were green, and the defect lived
    strictly in the relation: the menu offered the round-**8** test pin while the
    gate demanded round **14**'s, so an operator following the app's own menu
    would have had the overnight run fail on its first ripper assertion — with a
    disc already in the drive, hours from anyone noticing.

    Exactly the shape `CLAUDE.md` names: *"do two surfaces answer this question,
    and do they use the same key?"* They now read one constant, and this asserts
    it, because a shared value with nothing comparing the readers is how the
    previous pair drifted for six rounds.
    """
    from platterpus.deps import fork_source

    offered = {c.pin for c in fork_source.ripper_choices()}
    assert offered, "the install menu is empty — nothing could be offered"

    demanded = fork_source.PIN_UNDER_REVIEW
    assert any(fork_source.same_commit(pin, demanded) for pin in offered), (
        f"--install-ripper list offers {sorted(offered)}, none of which is the "
        f"build under review ({demanded}) that fullacceptance.txt's "
        "`expect-ripper-under-test` requires. An operator following the menu "
        "cannot pass the acceptance run."
    )

    entries = [
        c
        for c in fork_source.ripper_choices()
        if fork_source.same_commit(c.pin, demanded)
    ]
    assert len(entries) == 1, f"expected one entry for {demanded}, got {entries}"

    # Non-triviality, and it is the half that matters: the assertion above also
    # passes if the menu offers EVERY commit it can think of. What makes the menu
    # trustworthy is that its approval LABEL agrees with the record.
    #
    # **The first version asserted the reviewed build is NOT approved, and that
    # expired the moment round 14 closed.** It encoded a state of the world rather
    # than a rule — the map-going-invisibly-stale failure `CLAUDE.md` names. The
    # durable form compares against the newest CLOSED round's verification, so it
    # means the same thing every round: a build the record approves is labelled
    # approved, and one it does not is not. "It is published" is not "a round
    # approved it", which was the point the first version was reaching for.
    # `outbound/` too: round 14's closing GO is lap 18, an ordinary outbound lap
    # whose bytes froze when it was sent. Same population `test_fork_source.py`
    # uses, for the same reason — one question, one population.
    #
    # **`inbound/` too, from round 32 (2026-10-14).** Round 32 is the first closed
    # round whose peer said `GO` AFTER we did: our closing lap 8 transcribed their
    # lap 7's `OPEN` as its peer verdict, and its bytes froze when it was sent, so no
    # lap of OURS records both verdicts as `GO`. Their lap 9 does, and our gate
    # resolves our lap 8's peer verdict from it (row C42). Reading only our own laps
    # here left the round our gate reads CLOSED with no approved pin, and the menu's
    # correct label for `.22` read as a disagreement. The both-verdicts rule still
    # binds every file: a peer lap counts only when it declares both `GO` itself.
    hs = DOCS / "handshake"
    verified = sorted(
        path
        for directory in ("verified", "outbound", "inbound")
        for path in (hs / directory).glob("round-*.md")
    )
    assert verified, "no verification files — nothing to check the label against"
    # **BOTH VERDICTS, and reading only the pin was a real defect.**
    #
    # This built `approved_pins` from every `HANDSHAKE-PIN:` in the population,
    # verdict-blind. `CLAUDE.md` rule #12 obligation (1): *a round closes only
    # when BOTH sides declare GO — one side's GO against the other's HOLD is an
    # open round.* A pin named by a lap that says `HOLD`, or `OPEN`, is not an
    # approved pin, and this counted it as one.
    #
    # Measured over the committed record, which is how bad it was: the
    # verdict-blind set contained `2f950c8` across **eleven** `HOLD` laps, plus
    # `c5fb909`, `f5e11ba` and `9048082` — every one a mid-round test pin the fork
    # explicitly withdrew, two of them with "INSTALL X, NOT Y" in the lap that
    # retired them. The check passed anyway, because `ripper_choices()` offers few
    # builds and those happened to be in a set that contained nearly everything.
    # **A set that large cannot refuse anything**, which is this project's
    # *"can it be satisfied by the wrong thing?"* in its purest form.
    #
    # It went unnoticed for the usual reason: between rounds `PIN_UNDER_REVIEW ==
    # FORK_PIN`, so no outbound lap had ever named a pin while a round was open.
    # Round 15 is the first, and our own laps 2 and 4 declare `978f9b0` with
    # `HANDSHAKE-VERDICT: OPEN` — which the old reading scored as approval of the
    # very build the round exists to review.
    # AND ONLY FROM ROUNDS THAT HAVE ACTUALLY CLOSED. The comment above says this
    # check *"compares against the newest CLOSED round's verification"*, and until
    # 2026-09-05 nothing implemented it — a comment where a check belongs.
    #
    # It became live the moment our round-15 lap 13 declared `GO` with the peer's
    # `GO` transcribed from their lap 12. That file honestly records both verdicts,
    # so `approved_pin_declared_by` approved `978f9b0` — while the round was still
    # OPEN, because a close reads the NEWEST file on each side and their lap 12
    # records our verdict as `OPEN` (true when written). `handshake_approval`
    # correctly still held round 14, so the menu and the rip verdict would have
    # disagreed about one pin: the 2026-08-18 defect exactly, where an offer said
    # "nothing to weigh" and every report stamped `unapproved`.
    #
    # Delegated to `handshake.py`'s own closure logic rather than re-derived here.
    # One question, one predicate — re-deriving "is this round closed?" from the
    # files is how the two answers drift apart in the first place.
    closed = _closed_round_numbers()
    assert closed, "no closed rounds — the population is empty and cannot refuse"
    approved_pins = {
        pin
        for path in verified
        if (number := _round_of(path)) is not None
        and number in closed
        and (pin := approved_pin_declared_by(path.read_text(encoding="utf-8")))
    }
    assert approved_pins, "no verification declares HANDSHAKE-PIN — nothing to compare"

    # **AN APPROVED PIN THE FORK HAS NOT PUBLISHED IS NOT YET OUR APPROVAL**, and
    # the condition is derived from their release manifest rather than allowlisted.
    #
    # Round 16 closed GO/GO on `a9aedf0`, which the fork has never released. Our
    # approval constants describe a *pair* — a ripper commit and the app version
    # whose evidence closed the round — and they move with `FORK_PIN`, which cannot
    # roll to an unpublished commit without pointing the setup wizard at a build it
    # cannot obtain. So for the window between a close and the fork's release, the
    # record legitimately says "approved" while the product legitimately says "not
    # the build this Platterpus was verified against".
    #
    # This is NOT an exemption. `release_seq_for_commit` is the fork's own answer,
    # so the moment `a9aedf0` is published it re-enters this population and the
    # assertion below fires unless the menu has caught up. A named-pin allowlist
    # would have to be remembered and would rot silently; this cannot.
    unpublished = {
        pin for pin in approved_pins if fork_source.release_seq_for_commit(pin) is None
    }
    approved_pins -= unpublished
    assert approved_pins, (
        "every record-approved pin is unpublished, so this check has nothing left "
        "to compare and would pass by finding nothing"
    )

    for choice in fork_source.ripper_choices():
        if any(fork_source.same_commit(choice.pin, pin) for pin in unpublished):
            continue
        in_record = any(
            fork_source.same_commit(choice.pin, pin) for pin in approved_pins
        )
        assert choice.is_approved == in_record, (
            f"{choice.pin} is offered with is_approved={choice.is_approved}, but the "
            f"verification record {'does' if in_record else 'does NOT'} declare it "
            "as an approved pin. The menu's label and the record must agree."
        )


def test_the_acceptance_script_asserts_the_build_it_was_written_for() -> None:
    """A floor on the test above: it is worthless if the script stopped asserting.

    `test_the_install_menu_offers_the_build_the_acceptance_gate_demands` compares
    the menu against `PIN_UNDER_REVIEW` on the strength of the acceptance script
    keying on it. If that step were dropped, the comparison would still pass and
    would be checking a relation nothing relies on — the "satisfied by finding
    nothing" shape, one level up.
    """
    text = (RIG_SCRIPTS / "fullacceptance.txt").read_text(encoding="utf-8")
    steps = [
        line.strip() for line in text.splitlines() if not line.lstrip().startswith("#")
    ]
    assert "expect-ripper-under-test" in steps, (
        "fullacceptance.txt no longer asserts which build it ran against, so the "
        "menu/gate relation test above is checking nothing"
    )


# --- P3: a verdict sentence that cannot be satisfied by the wrong input ------


def test_the_P3_verdict_warns_off_BOTH_readings_that_are_nearest_to_hand() -> None:
    """P3's prose must warn off the two readings nearest to hand.

    Until 2026-11-03 P3 did not decide its clause and a person read the verdict
    off the transcript, so **the sentence was the instrument**. It now grades
    two values (``expect-deemphasis-pair``), and the warning still matters: it
    is why the verb reads those two values and not the FLAC containers. And
    this test previously helped aim it at the wrong thing.

    **WHAT THIS TEST USED TO ASSERT, AND WHY IT COULD NEVER HAVE CAUGHT THE BUG.**
    It required P3 to say "decoded samples", and its own docstring explained why:
    *"true of the checksums cyanrip PRINTS, which are over the decoded samples."*
    That is false. `crip_process_checksums(&checksum_ctx, data, bytes)` runs at
    ``src/cyanrip_main.c:818``, ``:872`` and ``:965`` (read at ``ddc1e8c``) over the
    buffer as it came off the drive, at every site *before*
    ``cyanrip_send_pcm_to_encoders(..., t->dec_ctx, ...)`` at ``:821``, ``:879``,
    ``:968`` — where the filter graph and therefore ``aemphasis`` live.

    So the test was written from the same wrong premise as the text it guarded,
    and a test that shares the code's premise cannot catch the code; it makes the
    defect *harder* to remove, because the defect now has a green test defending
    it. That is the shape `CLAUDE.md` names, and it is the same shape the cyanrip
    fork found in their own clause-1 case and corrected at ``5bbb5ae``.

    **WHAT IT ASSERTS NOW.** Both nearest-to-hand readings are wrong, in opposite
    directions, and P3 must warn off each:

    * ``md5sum *.flac`` — DIFFERENT values for byte-identical audio, because a FLAC
      container carries a creation timestamp. A false PASS.
    * the checksums cyanrip PRINTS — the SAME value whatever the filter did. A
      false FAILURE, and it accuses the fork of a defect they have fixed.

    Naming one without the other leaves half the trap open, which is why both
    halves are asserted, and why the section must also name what *does* settle it.
    """
    text = (RIG_SCRIPTS / "fullacceptance.txt").read_text(encoding="utf-8")

    # Floor: this checks nothing if P3 is gone. Assert the subject exists first.
    assert "R16 CC2" in text, (
        "the P3 de-emphasis steps are gone from fullacceptance.txt, so this test "
        "is asserting a property of a section that no longer exists"
    )

    # NORMALISE THE COMMENT'S OWN WRAPPING BEFORE MATCHING. These phrases live in
    # a hand-wrapped comment block, so "a creation\n#   timestamp" is one phrase to
    # a reader and two strings to `in`. The first version of this assertion matched
    # the contiguous form and failed the moment the sentence was rewrapped — a
    # test made vacuous-or-red by reflow, which `CLAUDE.md` names as one of the
    # four measured ways to get a revert probe that lies. Collapse comment markers
    # and runs of whitespace so the test asserts the PROSE, not its line breaks.
    lowered = re.sub(r"\s*\n#\s*", " ", text).lower()
    lowered = re.sub(r"\s+", " ", lowered)
    assert "creation timestamp" in lowered or "creation_time" in lowered, (
        "P3 no longer warns off comparing the .flac files. That reading returns "
        "DIFFERING values for byte-identical audio, so it produces a PASS from an "
        "input that establishes nothing"
    )
    assert "false pass" in lowered and "false failure" in lowered, (
        "P3 no longer names BOTH wrong readings. The container md5 is a false "
        "pass and the printed checksum is a false failure; warning off one and "
        "not the other leaves half the trap open"
    )
    assert "decodes the samples" in lowered or "decoded samples" in lowered, (
        "P3 no longer names the reading that actually settles the clause"
    )


# --- Acceptance severity: which failures block a version ---------------------

_SEVERITY_START = "<!-- ACCEPTANCE-SEVERITY-TABLE:"
_SEVERITY_END = "<!-- END-ACCEPTANCE-SEVERITY-TABLE -->"


def _declared_severities() -> dict[str, str]:
    """The per-section severity table from `docs/testing.md`, as a dict."""
    doc = (DOCS / "testing.md").read_text(encoding="utf-8")
    assert _SEVERITY_START in doc and _SEVERITY_END in doc, (
        "the acceptance-severity table markers are gone from docs/testing.md — "
        "either it was deleted or renamed, and this sweep now checks nothing"
    )
    block = doc.split(_SEVERITY_START, 1)[1].split(_SEVERITY_END, 1)[0]
    out: dict[str, str] = {}
    for line in block.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[1] in {"ARCHIVAL", "UX"}:
            out[cells[0]] = cells[1]
    return out


#: The acceptance runs whose sections the severity and tier tables declare: the
#: Full run, and the one-disc run cut from the same blocks. Until TASKS R362 the
#: one-disc run's sections were all the Full run's; since then Z9 (closing the
#: console mid-rip) runs in the one-disc run and not the Full one, which ends by
#: itself, so a table swept from the Full run alone would call Z9's row stale
#: while a run still carries it.
_ACCEPTANCE_RUNS: Final[tuple[str, ...]] = (
    "fullacceptance.txt",
    "fullacceptanceonedisc.txt",
)


def _run_lines(name: str) -> list[str]:
    """An acceptance run's lines as it runs them: each ``run-block`` expanded once.

    TASKS R388: the Full run's disc loop (`run-block discloop ×6 as disc`) holds
    real sections (the census of each disc, and the parts a disc fills), so a
    sweep over the file's own lines alone would not see them. Each block a
    ``run-block`` runs is read ONCE, in its place, from its committed file, with
    its comments, so every section in it is swept like any other.
    """
    from platterpus.uiscript.blocks import block_text
    from platterpus.uiscript.run_block import parse_run_block

    text = (RIG_SCRIPTS / name).read_text(encoding="utf-8")
    lines: list[str] = []
    for line in text.splitlines():
        words = line.split()
        if words[:1] == ["run-block"]:
            run, problem = parse_run_block(words[1:])
            assert run is not None, problem
            block, problem = block_text(run.block)
            assert block is not None, problem
            lines += block.replace("(label)", f"{run.label}1").splitlines()
            continue
        lines.append(line)
    return lines


def _script_sections() -> list[str]:
    """Section letters derived from the acceptance runs, not typed here.

    In the Full run's order, then any section only the one-disc run carries.
    """
    found: list[str] = []
    for name in _ACCEPTANCE_RUNS:
        for line in _run_lines(name):
            m = re.match(r"^log --- ([A-Z][0-9]*)\.\s", line)
            if m and m.group(1) not in found:
                found.append(m.group(1))
    return found


def test_the_sections_swept_include_z9_from_the_one_disc_run_alone() -> None:
    """TASKS R362: Z9 left the Full run and stays in the one-disc run, so the
    sweep's population must read both, or Z9's declared severity is called
    stale while a run still carries it; and the Full run must not carry it."""
    full = (RIG_SCRIPTS / "fullacceptance.txt").read_text(encoding="utf-8")
    one = (RIG_SCRIPTS / "fullacceptanceonedisc.txt").read_text(encoding="utf-8")
    assert "log --- Z9. " not in full, "closing the console ends a run: not Full's"
    assert "log --- Z9. " in one
    assert "Z9" in _script_sections() and "Z17" in _script_sections()


def test_every_acceptance_section_is_classified_in_advance() -> None:
    """A new section must be classified, not default to ignorable.

    **The maintainer's 2026-08-26 ruling makes severity load-bearing**: `0.7.100`
    needs zero failures in the ARCHIVAL sections, and UX failures are recorded but
    non-blocking. That is only safe while severity is a property of the *section*,
    fixed before the run — a severity decided after seeing a failure is *"the five
    failures were each understood"*, which 2026-08-19 disproved when all five
    descended from one unknown defect.

    So the population is derived from the script and every member must appear in
    the table. An unclassified section is a FAILURE rather than an implicit UX,
    because the direction that fails safe is the one that makes you decide.
    """
    declared = _declared_severities()
    sections = _script_sections()

    assert len(sections) >= 15, (
        f"only {len(sections)} sections parsed out of fullacceptance.txt — if the "
        "`log --- X.` shape changed, this sweep is checking almost nothing"
    )
    assert len(declared) >= 15, f"only {len(declared)} severities declared"

    missing = [s for s in sections if s not in declared]
    assert not missing, (
        f"acceptance sections with no declared severity: {missing}. Classify each "
        "in docs/testing.md → 'Acceptance severity' BEFORE it runs. An "
        "unclassified section cannot be graded, and deciding after the fact is the "
        "thing the ruling forbids."
    )

    stale = [s for s in declared if s not in sections]
    assert not stale, (
        f"severities declared for sections that no longer exist: {stale}. A table "
        "that outlives its subject is the invisible-decay shape — remove them."
    )

    # NON-TRIVIALITY: a table where everything is UX would satisfy every assertion
    # above and grade nothing. The archival set is the point of the table.
    archival = [s for s, v in declared.items() if v == "ARCHIVAL"]
    assert len(archival) >= 10, (
        f"only {len(archival)} sections are ARCHIVAL ({sorted(archival)}). The "
        "gate is 'zero failures in the archival sections'; if almost nothing is "
        "archival, the gate passes by classifying rather than by working."
    )


def test_the_severity_tables_own_count_matches_its_rows() -> None:
    """The prose under the table states the split; the rows are the fact.

    A count written beside a table goes stale the day a row is added, and it is
    the count a reader quotes. Read it off the rows instead of trusting it.
    """
    declared = _declared_severities()
    doc = (DOCS / "testing.md").read_text(encoding="utf-8")
    stated = re.search(r"\*\*(\d+) ARCHIVAL, (\d+) UX\.\*\*", doc)
    assert stated, "the severity table's stated split is gone from docs/testing.md"
    archival = sum(1 for v in declared.values() if v == "ARCHIVAL")
    ux = sum(1 for v in declared.values() if v == "UX")
    assert (int(stated.group(1)), int(stated.group(2))) == (archival, ux), (
        f"docs/testing.md says {stated.group(0)} and its rows say {archival} "
        f"ARCHIVAL, {ux} UX"
    )


def _section_bodies() -> dict[str, list[str]]:
    """Each acceptance section's executable lines, keyed by its letter.

    Derived from the shipped script rather than listed here, for the same reason
    `_script_sections` is: a hand-kept list of sections is a second map that goes
    stale the first time one is added.
    """
    bodies: dict[str, list[str]] = {}
    current: str | None = None
    for line in _run_lines("fullacceptance.txt"):
        m = re.match(r"^log --- ([A-Z][0-9]*)\.\s", line)
        if m:
            current = m.group(1)
            bodies.setdefault(current, [])
            continue
        stripped = line.strip()
        if current and stripped and not stripped.startswith("#"):
            bodies[current].append(stripped)
    return bodies


def test_the_cancel_section_waits_as_long_as_the_app_waits_for_the_log() -> None:
    """Section I grades the log a cancel left, so it must wait for that log.

    The app waits `cancelled_log_wait_s()` for a cancelled rip's log to be
    signed: the rescue, the read in hand, the flush. The section used to wait
    30 s, which on the 2026-10-04 damaged disc (a 54 s read) ends while the
    ripper is still in that read, so `expect-log-well-formed` would grade a log
    still being written. Held to the app's own number, so neither moves alone.
    """
    from platterpus.workers.rip_worker import cancelled_log_wait_s

    body = _section_bodies()["I"]
    assert "cancel-rip" in body, f"section I no longer cancels: {body}"
    after = body[body.index("cancel-rip") + 1 :]
    waits = [float(line.split()[1]) for line in after if line.startswith("wait ")]
    assert waits, f"section I does not wait after its cancel: {after}"
    graded = after.index("expect-log-well-formed")
    waited = sum(
        float(line.split()[1]) for line in after[:graded] if line.startswith("wait ")
    )
    assert waited >= cancelled_log_wait_s(), (
        f"section I waits {waited:.0f}s before grading the cancelled rip's log, "
        f"and the app waits up to {cancelled_log_wait_s():.0f}s for that log"
    )


def test_the_two_whole_disc_rips_each_pin_the_goal_that_makes_them_different() -> None:
    """F is the fast whole-disc rip and N is the uniform secure re-read. If either
    inherits its goal, the run can do one of them twice and report success.

    **Measured, not hypothetical.** The 2026-09-15 12:01 run began with the config
    already on `archival`. Section N sets that explicitly; section F set nothing,
    so both rips ran whole-disc under uniform secure re-read — 14/14 each, the
    same 13-converged/1-not, 3h10m each. **Six hours and twenty-one minutes to
    prove one thing twice**, with the `fast_verified` whole-disc path (the default
    configuration) getting no hardware coverage at all, and every section green
    because nothing asked.

    Third instance of one shape: N inherited `output_format` from a preset, K1/K2
    inherited their assertion from a witness that could not see it, F inherited its
    goal from whatever the config held. **A section's distinguishing property is
    asserted at the section.**
    """
    bodies = _section_bodies()
    assert len(bodies) >= 15, (
        f"only {len(bodies)} sections parsed — this sweep is checking almost nothing"
    )

    # Population derived: a section is whole-disc if it rips over `select-tracks all`.
    whole_disc: dict[str, str | None] = {}
    for letter, lines in bodies.items():
        everything = False
        goal: str | None = None
        for line in lines:
            if line == "select-tracks all":
                everything = True
            m = re.match(r"^set\s+rip_goal\s+(\S+)$", line)
            if m:
                goal = m.group(1)
            if line == "rip" and everything:
                whole_disc[letter] = goal
                break

    assert len(whole_disc) >= 2, (
        f"found {len(whole_disc)} whole-disc rip(s) ({sorted(whole_disc)}). The run "
        "is built around two of them differing; with fewer than two there is "
        "nothing for this sweep to compare and the acceptance run has lost its "
        "accuracy comparison."
    )
    unpinned = sorted(k for k, v in whole_disc.items() if v is None)
    assert not unpinned, (
        f"whole-disc section(s) that do not pin `rip_goal`: {unpinned}. Each one "
        "takes whatever the config happened to hold, so two sections meant to be "
        "different tests can silently become the same test — which is what "
        "happened on 2026-09-15, costing 3h10m of drive time and all coverage of "
        "the default configuration."
    )
    # NON-TRIVIALITY: pinning them all to the SAME goal satisfies every assertion
    # above and still runs one test twice, which is the defect itself.
    assert len(set(whole_disc.values())) >= 2, (
        f"every whole-disc section rips under the same goal ({whole_disc}). They "
        "are pinned, and they are still one test run twice — the run's accuracy "
        "comparison needs a fast rip AND a uniform secure re-read."
    )


def test_every_section_that_rips_in_a_derived_format_asserts_the_files_exist() -> None:
    """A section whose subject is a derived output must be able to FAIL over it.

    **This sweep exists because the probe that proved the fix found nothing.**
    `expect-derived-output` was added to K1-K3 on 2026-09-15, and
    `scripts/revert_probe.py` then reported `VACUOUS` for deleting it from the
    shipped script — correctly: nothing here required it, so the one real
    assertion in two ARCHIVAL sections could be removed and the suite stay green.
    That is the same shape as the defect it was added for, one level up.

    The original: K1 and K2 are graded ARCHIVAL — K1's reason in `docs/testing.md`
    is *"when a user selects MP3 the MP3 IS their library entry"* — and asserted
    only that the setting round-tripped, that `expect-rip-complete` passed, and
    `rig-check`. None of those can see a derived file. `expect-rip-complete`
    grades **cyanrip's own log**, and cyanrip is always invoked `-o flac` because
    FLAC is the archival master and every other format is derived afterwards by
    our transcode adapter (Critical rule #4) — so that witness is identical
    whether the transcode ran or never happened. On the 2026-09-15 run both
    sections passed while no `.mp3` and no `.wv` file existed at all.

    The population is derived: any section that sets `output_format` to a
    transcoded format and then rips. A section that merely restores the format
    (K4) does not rip and is not in it.
    """
    from platterpus.adapters.transcode import SUPPORTED_FORMATS

    bodies = _section_bodies()
    assert len(bodies) >= 15, (
        f"only {len(bodies)} sections parsed — if the `log --- X.` shape changed "
        "this sweep is checking almost nothing"
    )

    expected: dict[str, str] = {}
    for letter, lines in bodies.items():
        fmt = ""
        for line in lines:
            m = re.match(r"^set\s+output_format\s+(\S+)$", line)
            if m:
                fmt = m.group(1)
            if line == "rip" and fmt in SUPPORTED_FORMATS:
                expected[letter] = fmt
                break

    # NON-TRIVIALITY. Without a floor this test passes on a script that rips in
    # no derived format at all — which is precisely the "satisfied by finding
    # nothing" shape, and the reason the population is checked before it is used.
    assert len(expected) >= 3, (
        f"only {len(expected)} section(s) found ripping in a derived format "
        f"({sorted(expected)}). The acceptance run is supposed to exercise every "
        "output format the program offers; if this set has shrunk, the gate below "
        "has almost nothing left to hold."
    )
    assert set(expected.values()) == set(SUPPORTED_FORMATS), (
        f"the acceptance run rips in {sorted(set(expected.values()))} but the "
        f"program offers {sorted(SUPPORTED_FORMATS)} — a format nobody rips in is "
        "a format no hardware run has ever produced"
    )

    missing = [
        f"{letter} (rips in {fmt})"
        for letter, fmt in sorted(expected.items())
        if f"expect-derived-output {fmt}" not in bodies[letter]
    ]
    assert not missing, (
        f"acceptance section(s) that rip in a derived format without asserting "
        f"the derived files exist: {missing}. `expect-rip-complete` cannot state "
        "this claim — cyanrip is always invoked `-o flac` and the transcode "
        "happens after it, in us — so without `expect-derived-output <fmt>` the "
        "section passes whether or not the user's chosen output was ever written. "
        "That is not hypothetical: it is what the 2026-09-15 run did."
    )


#: Ripping sections that deliberately cannot assert a completed post-rip check,
#: each with the reason. A ratchet: it may shrink, never grow except by a new
#: section of the same kind with its own reason (Z4, 2026-12-04), and every entry
#: must name a section that actually rips (the converse below enforces that, so
#: an excuse cannot outlive its subject — a lesson from an allowlist whose two
#: entries named widgets the rule could never have reached).
_NO_COMPLETED_VERIFICATION: dict[str, str] = {
    "I": (
        "the rip is cancelled on purpose mid-track, so no post-rip check ever "
        "starts, let alone finishes. Its claim is about the LOG surviving the "
        "cancel, which `expect-log-well-formed` states."
    ),
    "Z4": (
        "I's shape on the damaged disc (TASKS R260, Read-speed cap, damaged disc's E): "
        "the rip of track 18 is cancelled 60 s in on purpose, so no post-rip check "
        "starts; Z5 states its claim, the log the stop left."
    ),
    "Z13": (
        "Unknown-disc acceptance's G (the disc loop's unknown-disc part, TASKS "
        "R388; swept since the sweep reads the sections a `run-block` runs): the "
        "rip is cancelled on purpose in its securing pass, so no post-rip check "
        "starts; `expect-log-well-formed` states its claim, the log the cancel left."
    ),
    "Z18": (
        "TASKS R49's Stop this track on the damaged disc's track 18, pressed about a "
        "minute in: the track is stopped before a whole read finished, so it is not "
        "ripped and no post-rip check has a file to read; "
        "`expect-stopped-on-request` states its claim from the log."
    ),
    "I1": (
        "the fork's I1 (round 45): the rip is cancelled on purpose two seconds in, "
        "so no post-rip check starts; `sigterm-world` records the log it left."
    ),
    "I2": (
        "the fork's I2: cancelled on purpose the moment track 1 is done, so no "
        "post-rip check starts; `sigterm-world` records the log it left."
    ),
    "I3": (
        "the fork's I3: cancelled on purpose during a `-Z 2` re-read of track 3, "
        "so no post-rip check starts; `sigterm-world` records the log it left."
    ),
    "J3": (
        "the fork's Q (round 45): a second reader runs beside this rip on purpose, "
        "and the rip's result is recorded as information (`record-accuracy`), "
        "never graded: our lap 2 S23 declared it never a failure of either build."
    ),
    "X7": (
        "TASKS R265's decision 2, the owner's \"Allow, as a measurement\": the tray "
        "is asked to open under the rip, and if the lock does not hold the rip "
        "stops with no post-rip check, which is the finding. Declared never a FAIL, "
        "so it may not assert a result it can lose by design; `record-accuracy` "
        "records the rip's CRCs and AccurateRip results instead."
    ),
}


def test_every_section_that_rips_asserts_its_post_rip_checks_left_a_result() -> None:
    """A section that switches a post-rip check on must be able to FAIL over it.

    **The sibling of the sweep above, and it exists for the same reason: the
    probe that proved the fix found nothing.** `expect-verification` was added to
    section F on 2026-09-22, and `scripts/revert_probe.py` then reported
    `unaffected` for deleting it from the shipped script — correctly, because
    nothing required it. A verb can be written, tested and wired and still be
    absent from the run it was written for.

    The original: F is graded ARCHIVAL and titled *"the main event: full-disc
    rip, all tracks, every post-rip check on"*. It switches
    `ctdb_verify_after_rip` and `verify_flac_after_rip` ON and then asserts that
    those SETTINGS round-tripped — a setting checked against itself, which is the
    vacuity K4 was demoted to UX for. On the 2026-09-22 run both checks were
    dropped unfinished, because section G is a 0.7s `rig-check` and a snapshot
    and then H starts a rip. F's own record said so — `gates.ctdb: "superseded"`
    beside `ctdb: null`, with the issue text *"an absent result is not a passed
    one"* — and the run reported 247 of 247, because no step read it. Three of
    the eight rips were in that state.

    The population is derived: any section containing a bare `rip`.
    """
    bodies = _section_bodies()
    assert len(bodies) >= 15, (
        f"only {len(bodies)} sections parsed — if the `log --- X.` shape changed "
        "this sweep is checking almost nothing"
    )

    ripping = {letter for letter, lines in bodies.items() if "rip" in lines}

    # NON-TRIVIALITY. Without a floor this passes on a script that never rips.
    assert len(ripping) >= 6, (
        f"only {len(ripping)} section(s) found ripping ({sorted(ripping)}). The "
        "acceptance run drives the drive repeatedly on purpose; if this set has "
        "shrunk, the gate below has almost nothing left to hold."
    )

    # THE CONVERSE, so an excuse cannot outlive its subject: every allowlisted
    # section must still be one that rips.
    stale = sorted(set(_NO_COMPLETED_VERIFICATION) - ripping)
    assert not stale, (
        f"{stale} are excused from asserting a post-rip result but no longer rip, "
        "so the exemption is excusing nothing and should be deleted"
    )

    missing = sorted(
        letter
        for letter in ripping
        if letter not in _NO_COMPLETED_VERIFICATION
        and "expect-verification" not in bodies[letter]
    )
    assert not missing, (
        f"acceptance section(s) that rip without asserting their post-rip checks "
        f"left a result: {missing}. `expect-rip-complete` cannot state this claim "
        "— it reads the ripper's log, which knows nothing about CTDB or our FLAC "
        "integrity pass — and reading the setting back states it about the "
        "REQUEST rather than the work. Without `expect-verification` the section "
        "passes whether or not the checks it switched on ever produced anything, "
        "which is what the 2026-09-22 run did on three rips out of eight."
    )


# ==========================================================================
# The acceptance script's PROSE, checked against the pin it depends on
# ==========================================================================
#
# Everything above checks the script's *steps*. Its header is prose, and on
# 2026-08-28 the prose was the defect: it told the operator
#
#     Be on the newest cyanrip. Settings -> tick the ripper **beta** channel
#
# and both halves had gone wrong. The fork had published `+platterpus.11`
# (`978f9b0`) since, which is newer and reviewed by no closed round — so taking
# it makes every rip report `unapproved` and section A refuses to run, aborting
# the night in about five seconds. That is the same five-second abort that cost
# the 2026-08-27 run.
#
# What made it hard to see is that naming a CHANNEL was not obviously false:
# `d9c058c` **is** a beta-channel build, so "tick beta" reads correctly and only
# "the newest" breaks. The sentence was written while a round was open, when
# "the build the open round is reviewing" *was* the newest; with rounds 1-14 all
# closed it resolves to the approved production pin instead.
#
# The app was right the whole time — `ripper_offer.auto_installable` is true only
# for a build our own record approves. The gap was between a constant the code
# reads and a paragraph a person reads, with nothing comparing them. So: tie the
# prose to the constant, and let the pin moving be what fails this test.


#: "Take the newest one" as an INSTRUCTION, and only about the ripper. The
#: subject has to be named: the header's first line says "Be on the newest
#: Platterpus", which is correct advice — the app has no reviewed-build
#: constraint, the ripper does.
_TAKE_THE_NEWEST: re.Pattern[str] = re.compile(
    r"\b(be on|take|install|use|get)\b[^.]{0,40}\bnewest\b[^.]{0,40}"
    r"\b(cyanrip|ripper)\b",
    re.IGNORECASE,
)


def _acceptance_header() -> str:
    """The comment block before the first executable step."""
    lines = ACCEPTANCE.read_text(encoding="utf-8").splitlines()
    header: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            break
        header.append(line)
    return "\n".join(header)


def test_the_header_names_no_build_and_routes_to_the_app_instead() -> None:
    """**This asserts the opposite of what it asserted until 2026-09-01**, and the
    reversal is the finding.

    The old version required the header to name `FORK_PIN` and
    `FORK_EXPECTED_VERSION`, reasoning that tying the prose to a constant makes a
    stale header fail in CI. Two things were wrong with it, and round 15 opening
    exposed both on the same morning.

    **1. It keyed on a different constant from the thing it described.** The
    header explains what section A will accept; section A is
    `expect-ripper-under-test`, which reads `PIN_UNDER_REVIEW`. This test read
    `FORK_PIN`. While a round is closed those are equal *by definition* — closing
    a round is the act of making them equal — so the split was invisible for
    exactly as long as no round was open. The moment round 15 opened on
    `978f9b0`, this test began demanding a header that named `d9c058c`, the build
    section A now aborts on. **It would have enforced the abort it was written to
    prevent.** `CLAUDE.md`: *do two surfaces answer this question, and do they use
    the same key?* — same shape as the ripper-offer/verdict mismatch of §5.al.

    **2. A committed test cannot keep a SHIPPED header current.** This file is
    packaged inside the release. CI binds `main`; the operator reads the copy
    inside the AppImage they downloaded, which froze at its release and cannot
    learn that a round opened afterwards. That is not a hypothetical: 0.6.32's
    packaged header named `+platterpus.10` and warned the operator off
    `+platterpus.11` — which by then was round 15's pin. Currency was being
    enforced in the one place it could not be delivered.

    So the header names no build at all, and this checks that plus the routing
    that replaces it. The value the operator needs is held in one place that
    ships as *code* and is checked — `PIN_UNDER_REVIEW` — and the header's job is
    to send them to it.
    """
    from platterpus.deps import fork_source

    header = _acceptance_header()
    assert len(header) > 500, (
        f"the acceptance header is only {len(header)} characters — the block "
        f"detector has stopped finding it and this check is measuring nothing"
    )
    for value, label in (
        (fork_source.FORK_PIN, "production pin"),
        (fork_source.PIN_UNDER_REVIEW, "pin under review"),
        (fork_source.FORK_EXPECTED_VERSION, "expected version"),
    ):
        assert value not in header, (
            f"the acceptance header names the {label} ({value!r}). It must not "
            f"name any build: this file ships inside a release, so the copy an "
            f"operator reads cannot be updated when the pin moves, and every "
            f"version of this sentence has gone stale — a channel name by "
            f"2026-08-28, a build tag by 2026-09-01. Send them to "
            f"'Help -> Check for updates...' instead."
        )
    # "Check for cyanrip updates" until TASKS R262 (2026-12-04): Check for
    # updates now answers for Platterpus and cyanrip together.
    assert "Help -> Check for updates... works too" in header, (
        "the header no longer routes the operator to the in-app ripper check. "
        "Having removed the build tag, that route is the ONLY answer left — "
        "without it the header says what not to do and nothing else."
    )


def test_the_header_names_the_route_that_reaches_an_UNPUBLISHED_build() -> None:
    """The in-app check cannot offer a build the fork never released.

    `evaluate_offer` reads the fork's **release manifest**, so the set it can
    offer is the set of published builds. A handshake round may open on a commit
    the fork has nominated and not released — round 16 did, on `a9aedf0` — and
    then the dialog's most honest answer is *"your build is current"*: true of
    the manifest, and not the build section A wants. An operator who follows the
    header's only route takes it and the run aborts at section A, four seconds
    in, having produced no evidence. **That is the same five-second abort that
    cost the 2026-08-27 run, reached by a third distinct path** — first a stale
    channel name, then a stale build tag, now a route that is correct and cannot
    see the answer.

    So the header carries a second route, and it must stay build-free for the
    reason the test above gives: this file ships inside a release, so any commit
    written here freezes on build day. `--install-ripper list` is generated from
    `ripper_choices()` — the same record section A checks — so it cannot be the
    stale half of a pair.

    Asserted as a pair, because either half alone is useless: the command, and
    the labels that tell the operator which entry to pick.
    """
    header = _acceptance_header()

    # Floor: this checks nothing if the header block stopped being found.
    assert len(header) > 500, (
        f"the acceptance header is only {len(header)} characters — the block "
        f"detector has stopped finding it and this check is measuring nothing"
    )

    # **THE ROUTE IS A MENU ITEM AS OF 0.6.45, AND THE TERMINAL ONE REMAINS.**
    # Both are required: the click is what an operator uses, and the command is
    # what still works on a build whose GUI predates the menu — this file ships
    # inside a release and gets read by whoever has it, not only by whoever has
    # the newest.
    # The label moved into the consolidated window on 2026-09-21 ("Install a
    # cyanrip build…" -> Setup & Updates… -> "Choose a build…", and on 2026-12-04
    # "Change cyanrip build…", TASKS R262). The ASSERTION IS
    # ABOUT THE ROUTE, not the wording, so it tracks the wording rather than being
    # relaxed: an operator follows a menu path as an exact string, and a header
    # naming a path that no longer exists is the dead end this test prevents.
    assert "Change cyanrip build" in header, (
        "the header no longer names the GUI route onto a build the fork has not "
        "published. The in-app update check cannot offer one, so while a round "
        "is open on an unreleased pin this is the operator's way onto the build "
        "section A demands"
    )
    assert "--install-ripper list" in header, (
        "the terminal route is gone from the header. It is the fallback for a "
        "build whose menu predates the picker, and this file is read on builds "
        "older than the one it shipped in"
    )
    # **THE INSTRUCTION, NOT ONLY THE EXPLANATION — and the mechanism changed
    # rather than the requirement.** A first version asserted `label in header`
    # and `revert_probe.py` showed that satisfiable by the wrong occurrence:
    # each label appeared twice, once explaining the markers and once saying
    # which to install, so deleting either left it green.
    #
    # The operator no longer picks: the dialog pre-selects the build this run
    # needs, from the same constant section A checks. So the instruction the
    # header must carry is that fact — *"already selected"* — and asserting the
    # label twice would now be asserting a sentence we deliberately removed.
    # The claim is backed where it can actually be checked:
    # `tests/test_ripper_picker.py::test_the_preselected_build_is_the_one_the_rig_needs`
    # asserts the dialog really does it. Header and behaviour, as a pair.
    assert "already selected" in header, (
        "the header explains the markers but never tells the operator what to "
        "do. The explanation without the instruction says what the words mean "
        "and not which build to end up on"
    )
    # The picker's own words since TASKS R261 (`fork_source._CHOICE_NAMES`).
    for label in ("Build under", "Trial build"):
        assert header.count(label) >= 1, (
            f"the header never explains the {label!r} marker. An operator who "
            f"opens the dialog sees the word and cannot tell what it means for "
            f"the run they are about to start"
        )
    # **THE OPERATIVE SENTENCE, in the form the mechanism now takes.** Until
    # 0.6.45 this matched *"install the `under-review` or `test-pin` entry"* —
    # correct then, because the operator chose. The dialog now pre-selects the
    # build from the same constant section A checks, so the operative content is
    # that they need choose nothing and simply commit. Matched as the PAIR
    # (already-selected + the click) because either half alone is a description:
    # "already selected" without an action leaves them looking for one, and
    # "click Install" without saying what is selected is the guess this whole
    # route exists to remove.
    assert re.search(r"already\s+selected", header, re.IGNORECASE), (
        "the header no longer states that the needed build is pre-selected. "
        "That fact is the whole operative content of the GUI route — without it "
        "the dialog is a list and the operator is guessing again"
    )
    assert re.search(r"click\s+install", header, re.IGNORECASE), (
        "the header says which build is selected but never says to commit it. "
        "An operator who reads a status and no action goes looking for the "
        "instruction, which is where the terminal command used to be"
    )

    # And the second route must not smuggle a build tag back in: same freeze
    # argument as the test above, which is what makes a COMMAND the right answer.
    from platterpus.deps import fork_source

    for value, what in (
        (fork_source.PIN_UNDER_REVIEW, "pin under review"),
        (fork_source.FORK_TEST_PIN, "test pin"),
    ):
        assert value not in header, (
            f"the header names the {what} ({value!r}). The route is a command "
            f"precisely so the commit does not have to be written here, where it "
            f"ships frozen inside a release and cannot learn that the pin moved"
        )


def test_the_header_does_not_tell_the_operator_to_take_the_NEWEST_ripper() -> None:
    """The regression test for the 2026-08-28 defect.

    Narrow in TWO directions, and the second was found by running it. The header
    legitimately *discusses* newer builds — it has to, to explain why they abort
    — so this cannot flag the word "newest" anywhere. And its first line is
    "Be on the newest Platterpus", which is **correct**: for the app, newest is
    right, because the app is not the thing a closed round approved. Only the
    RIPPER has a reviewed build that is not always the latest.

    So the match requires the subject to be named. A check that fires on correct
    advice is a check somebody deletes.
    """
    header = _acceptance_header()
    offenders = [
        line.strip() for line in header.splitlines() if _TAKE_THE_NEWEST.search(line)
    ]
    assert not offenders, (
        "the acceptance header instructs the operator onto the NEWEST cyanrip. "
        "The newest is not always the reviewed one — a build no closed round has "
        "approved makes every rip report `unapproved` and section A aborts the "
        "run:\n  " + "\n  ".join(offenders)
    )


def test_the_newest_ripper_check_can_fire_and_does_not_over_fire() -> None:
    """Non-triviality, both directions — the second half is why it is a regex
    over verbs rather than a search for one word."""
    pattern = _TAKE_THE_NEWEST
    assert pattern.search("# 2. Be on the newest cyanrip. Settings -> tick the"), (
        "the exact sentence this test exists for is no longer detected"
    )
    for allowed in (
        "#    the newest one. Help -> Check for cyanrip updates...",
        "#    which is **not** always the newest build.",
        "#    An offer that WARNS you is a newer build no closed round reviewed.",
        # CORRECT ADVICE, and the reason this pattern names its subject: for the
        # APP, newest is always right. This line is in the real header.
        "# 1. Be on the newest Platterpus. Help -> Check for updates, or download",
    ):
        assert not pattern.search(allowed), (
            f"prose explaining WHY the newest is wrong is being flagged as the "
            f"instruction to take it: {allowed}"
        )


# ==========================================================================
# A WAIT THE HARNESS WILL CLAMP IS A WAIT THAT LIES
# ==========================================================================
#
# `wait-for-rip 21600` in §N of `fullacceptance.txt` met a `MAX_RIP_WAIT_S` of
# three hours. The clamp is honest about itself — it logs, it marks the outcome
# `[CLAMPED …]`, and it waits the cap rather than skipping the wait — but past
# the cap **the batch keeps going while the rip is still running**, and §N is
# followed by `rig-check` (reading a half-written album) and §P's `cyanrip -x -I`
# (touching the drive the ripper still holds). Every step after the timeout
# measures a state the script does not think it is in.
#
# The old cap's own note said *"a full disc is ~50-70 minutes on this hardware;
# three hours is generous"* — true of an ordinary rip, and set against the wrong
# operation: §N is a whole-disc uniform secure re-read, which the rig sheet puts
# at 2 to 2.5 hours. The cap sat barely above the expected duration of the step
# most likely to exceed it.
#
# So the number is no longer chosen from a remembered duration. BOTH SIDES ARE
# DERIVED — the constant from the runner, the requests from the committed
# scripts — so a suite that grows a slower step fails here rather than on a rig
# at 3am.


def _wait_requests(text: str, verb: str) -> list[tuple[int, float]]:
    """Every `(line number, seconds)` a script asks of one waiting verb."""
    found: list[tuple[int, float]] = []
    for step in uiscript.parse(text):
        if step.verb != verb or not step.args:
            continue
        try:
            found.append((step.line_no, float(step.args[0])))
        except ValueError:
            # A non-numeric argument is a different defect and belongs to the
            # verb-and-argument sweeps above; ignoring it here keeps this test
            # about the one question it asks.
            continue
    return found


@pytest.mark.parametrize(
    ("verb", "cap_name"),
    [("wait-for-rip", "MAX_RIP_WAIT_S"), ("wait", "MAX_WAIT_S")],
)
def test_no_script_asks_for_a_wait_the_runner_will_clamp(
    verb: str, cap_name: str
) -> None:
    """The cap must be at least as large as the longest wait any script requests.

    Derived from the runner rather than restated, so lowering the constant fails
    here instead of silently shortening a rig night.
    """
    from platterpus.uiscript import runner

    cap = float(getattr(runner, cap_name))
    assert cap > 0, f"{cap_name} is not a positive number"

    offenders: list[str] = []
    examined = 0
    for path in _scripts():
        text = path.read_text(encoding="utf-8")
        # TASKS R356: a `wait-for-rip` that says `overnight` has its own ceiling,
        # read from the runner as the step would read it; every other step is
        # held to the ordinary one.
        own_cap = {
            step.line_no: runner.rip_wait_ceiling(step.args[1:])[0]
            for step in uiscript.parse(text)
            if verb == "wait-for-rip" and step.verb == verb
        }
        for line_no, seconds in _wait_requests(text, verb):
            examined += 1
            step_cap = own_cap.get(line_no, cap)
            if seconds > step_cap:
                offenders.append(
                    f"{path.name}:{line_no} asks {seconds:.0f}s, cap is {step_cap:.0f}s"
                )
    # The floor. If the parse stopped yielding these steps this test would pass
    # having compared nothing — the shape this file's own header refuses.
    assert examined >= 1, (
        f"no `{verb}` step was found in any committed script, so this check "
        f"compared nothing against {cap_name}"
    )
    assert not offenders, (
        f"these steps ask for longer than {cap_name} and would be CLAMPED — past "
        f"the clamp the batch continues while the rip runs, so every later step "
        f"measures a state the script does not think it is in:\n  "
        + "\n  ".join(offenders)
    )


def test_no_committed_script_asks_for_the_overnight_ceiling() -> None:
    """TASKS R356 made sixteen hours for ONE step; TASKS R360 took it off again.

    The owner chose a longer wait for the damaged disc's whole-disc secure
    re-read (N3) on 2026-12-14, after the run was reordered so it was the
    night's last unattended work. Sixteen hours ran out too (track 18 alone took
    11 h 39 min a round), and on 2026-12-16 the owner chose *"Tracks 1-17 only
    (Recommended)"*: about an hour, under the ordinary ceiling. So no committed
    script asks for the word now, and a step quietly using it again would be
    the global cap raised by another name: every committed script is swept, and
    the Damaged disc bundle runs the same block as Full's N3.

    A sweep that expects to find nothing needs a floor: it must have READ the
    waits it found nothing in.
    """
    from platterpus.uiscript import runner

    assert runner.MAX_OVERNIGHT_RIP_WAIT_S == 16 * 60 * 60, "the owner's number"
    assert runner.MAX_RIP_WAIT_S == 10 * 60 * 60, "the global ceiling did not move"
    users: list[str] = []
    waits = 0
    for path in _scripts():
        section = ""
        for step in uiscript.parse(path.read_text(encoding="utf-8")):
            if step.verb == "log" and step.joined().startswith("--- "):
                section = step.joined().split(".")[0].removeprefix("--- ")
            if step.verb != "wait-for-rip":
                continue
            waits += 1
            if runner.OVERNIGHT_WORD in step.args:
                users.append(f"{path.name}:{section}")
    assert waits >= 40, f"floor: only {waits} wait-for-rip steps were read"
    assert users == [], users


def test_the_clamp_check_can_actually_fail() -> None:
    """Non-triviality: the comparison must fire on a script that over-asks."""
    over = "rip\nwait-for-rip 999999\n"
    assert _wait_requests(over, "wait-for-rip") == [(2, 999999.0)]
    under = "rip\nwait-for-rip 60\n"
    assert _wait_requests(under, "wait-for-rip") == [(2, 60.0)]
    # And it must not harvest a DIFFERENT waiting verb into the same budget.
    assert _wait_requests("wait 30\n", "wait-for-rip") == []


# ==========================================================================
# A DOC NAMING A RIG SCRIPT MUST NAME WHERE IT ACTUALLY IS
# ==========================================================================
#
# The `.txt` scripts moved out of the old `docs/rig-scripts/` directory and into
# the package on 2026-08-28, so the running program could open them. Several
# live surfaces went on naming the former location for four more days —
# `dependency-contracts.md` and `TASKS.md` were still doing it on 2026-09-01,
# after two separate passes that went looking for exactly this.
#
# (This comment names the old directory as a LABEL and never as a path with a
# filename on the end, because the sweep below would flag its own docstring —
# the same reason `CLAUDE.md` says to write ``the former `x.md` `` rather than
# a prefixed path when retiring a file.)
#
# A path is an exact-match string, which is the whole reason `CLAUDE.md` has a
# rule about artifact filenames crossing machines. A doc pointing at a file that
# is not there costs somebody a search, and the reader most likely to follow it
# is the one who does not already know where the file lives.
#
# The dated record is exempt: `CHANGELOG.md`, the session log and the handshake
# correspondence are supposed to say what was true on a date.


def _rig_script_path_mentions(text: str) -> list[str]:
    """Every `<dir>/<name>.txt` or `.sh` reference that looks like a rig script.

    `.sh` joined on the day the overnight and morning wrappers were retired: a
    path to a deleted wrapper is the same dead pointer as a path to a moved
    `.txt`, and `CLAUDE.md` rule #7 says retiring a file retires every inbound
    link to it in the same commit.
    """
    return [
        m.group(0)
        for m in re.finditer(r"[\w./-]*rig[_-]scripts/[\w-]+\.(?:txt|sh)", text)
    ]


#: The shell wrappers retired once the app did their job — Tools → Run
#: acceptance test… for the night, and `--run-script` reaching the scripts
#: packaged inside the app. `platterpuscollect.sh` is NOT here: it is a separate
#: collector and it stays.
_RETIRED_RIG_WRAPPERS: Final[tuple[str, ...]] = (
    "platterpusovernight.sh",
    "platterpusmorning.sh",
)


def _retired_wrapper_invocations(text: str) -> list[str]:
    """Every instruction to RUN a retired wrapper: `bash x.sh`, `sh x.sh`, `./x.sh`.

    A bare-name mention is not a claim — "the former `platterpusmorning.sh`" is
    exactly how `CLAUDE.md` says to name a dead file — but a command naming it is
    an instruction an operator will follow, into a file that is not there.
    """
    names = "|".join(re.escape(name) for name in _RETIRED_RIG_WRAPPERS)
    pattern = rf"(?:\b(?:bash|sh)\s+|\./)[\w./~-]*?(?:{names})"
    return [m.group(0) for m in re.finditer(pattern, text)]


def _live_text_files() -> list[tuple[str, Path]]:
    """The live surfaces a reader would follow, as ``(repo-relative, path)``.

    The dated record is left out (it is supposed to say what was true on a
    date), and so is THIS FILE, because its non-triviality twins must contain
    example paths — including deliberately dead ones — and a sweep that
    harvested its own fixtures would report them forever. Scope, not an
    exemption: there is no version of this check that can read the file
    defining its own examples.
    """
    root = Path(__file__).resolve().parents[1]
    dated = ("CHANGELOG.md", "docs/session-log.md", "docs/handshake/", "docs/archive/")
    found: list[tuple[str, Path]] = []
    # The shared walker (`conftest.repo_files`): a whole-tree `rglob` here met a
    # tool cache vanishing under a parallel worker (2026-10-17).
    for path in repo_files(root):
        if path.suffix.lower() not in {".md", ".py", ".sh", ".txt", ".toml", ".yml"}:
            continue
        rel = path.relative_to(root).as_posix()
        if rel.startswith(
            (".git/", ".venv/", "build/", "mutants/", ".claude/worktrees/")
        ):  # a worktree-isolated agent's full copy of the repo (gitignored)
            continue
        if path.resolve() == Path(__file__).resolve():
            continue
        # A run-evidence fixture (HR-2) is a byte-for-byte copy of a filed file,
        # kept at `tests/fixtures/evidence/<its original path>`: judge it by the
        # path it stands for, so a copy of the dated record stays out of scope
        # and nothing else does.
        original = rel.removeprefix("tests/fixtures/evidence/")
        if any(original == d or original.startswith(d) for d in dated):
            continue
        found.append((rel, path))
    return found


#: A download link to a file in this repository, up to and including its ref:
#: `https://raw.githubusercontent.com/<owner>/<repo>/<ref>/`. What follows it is a
#: repo-relative path, and the sweep below must resolve THAT, not the URL.
_RAW_URL_PREFIX: Final[re.Pattern[str]] = re.compile(
    # Anchored at the start: the mention regex captures a link from its `//`
    # (`https:` is outside its character class), so nothing may come before it.
    r"^/*(?:raw\.githubusercontent\.com/[^/]+/[^/]+/[^/]+/"
    # Or a page link, `https://github.com/<owner>/<repo>/blob/<ref>/` (the Run
    # tests screen's C2 line, gap G31): it names a repo path the same way.
    r"|github\.com/[^/]+/[^/]+/blob/[^/]+/)"
)


def _repo_path_of(mention: str) -> str:
    """The repo-relative path a rig-script mention names.

    A raw download link names a path too, and it is the link an operator pastes,
    so it is the one that most needs to resolve (``drivetest.sh``, 2026-11-05: the
    sweep met its first ``curl`` of a ``.sh`` and could not read it). Teaching the
    sweep to read the link, rather than exempting it, keeps a dead link reported.
    """
    return _RAW_URL_PREFIX.sub("", mention).lstrip("./")


def test_a_raw_download_link_is_judged_by_the_path_it_names() -> None:
    """Non-triviality for the URL reading: both a live and a dead link resolve to
    their paths, so a link to a file that is gone is reported, not skipped."""
    root = Path(__file__).resolve().parents[1]
    base = "https://raw.githubusercontent.com/rmccann-hub/Platterpus/main/"
    live = _rig_script_path_mentions(
        f"curl -L -o x {base}docs/rig-scripts/drivetest.sh"
    )
    dead = _rig_script_path_mentions(f"curl -L -o x {base}docs/rig-scripts/gone.sh")
    assert [_repo_path_of(m) for m in live] == ["docs/rig-scripts/drivetest.sh"]
    assert (root / _repo_path_of(live[0])).is_file()
    assert [_repo_path_of(m) for m in dead] == ["docs/rig-scripts/gone.sh"]
    assert not (root / _repo_path_of(dead[0])).is_file()
    page = "https://github.com/rmccann-hub/Platterpus/blob/main/"
    for name, exists in (("drivetest.sh", True), ("gone.sh", False)):
        found = _rig_script_path_mentions(f"see {page}docs/rig-scripts/{name}")
        assert [_repo_path_of(m) for m in found] == [f"docs/rig-scripts/{name}"]
        assert (root / _repo_path_of(found[0])).is_file() is exists


def test_no_live_doc_names_a_rig_script_path_that_does_not_exist() -> None:
    """The regression test for the four-day-stale paths.

    Resolved against the filesystem rather than compared to a known-good prefix:
    the question is not *"does it say the new location"* but *"is the file
    where this sentence says it is"*, which keeps working after the next move.
    """
    root = Path(__file__).resolve().parents[1]

    offenders: list[str] = []
    examined = 0
    for rel, path in _live_text_files():
        for mention in _rig_script_path_mentions(
            path.read_text(encoding="utf-8", errors="replace")
        ):
            examined += 1
            candidate = _repo_path_of(mention)
            # TWO ROOTS, because both spellings are legitimate: a doc names
            # the path from the repo root, while `rig_session.sh` names its
            # siblings package-relative (`rig_scripts/x.txt`) — and it is
            # right to, since it ships inside the package and that is where
            # it will look at run time.
            if not any(
                (base / candidate).is_file()
                for base in (root, root / "src" / "platterpus")
            ):
                offenders.append(f"{rel}: {mention}")

    # The floor. A pattern that stopped matching would pass this silently.
    assert examined >= 3, (
        f"only {examined} rig-script path mention(s) found across the tree — the "
        "pattern has stopped matching and this check is measuring nothing"
    )
    assert not offenders, (
        "these live surfaces name a rig script at a path that does not exist:\n  "
        + "\n  ".join(offenders)
    )


def test_no_live_surface_tells_the_operator_to_run_a_retired_wrapper() -> None:
    """The overnight and morning wrappers are gone; nothing live may say to run one.

    `securereread.txt` ended by telling the operator *"for everything else: bash
    platterpusmorning.sh"* — the instruction a person reads at the end of a
    three-hour run, pointing at the collector retired in the same commit as
    this test. The files' absence is asserted too, so this check cannot pass
    against a tree where they quietly came back and the instructions with them.
    """
    root = Path(__file__).resolve().parents[1]
    for name in _RETIRED_RIG_WRAPPERS:
        assert not (root / "docs" / "rig-scripts" / name).exists(), (
            f"{name} is back in docs/rig-scripts/; it was retired because two "
            "routes to one bundle is two answers to 'which file do I upload'"
        )

    files = _live_text_files()
    assert len(files) >= 100, f"only {len(files)} live file(s) examined"
    offenders = [
        f"{rel}: {hit}"
        for rel, path in files
        for hit in _retired_wrapper_invocations(
            path.read_text(encoding="utf-8", errors="replace")
        )
    ]
    assert not offenders, (
        "these live surfaces tell an operator to run a retired wrapper:\n  "
        + "\n  ".join(offenders)
    )


def test_the_rig_path_check_can_actually_fail() -> None:
    """Non-triviality, both directions."""
    assert _rig_script_path_mentions(
        "see `docs/rig-scripts/fullacceptance.txt` for the batch"
    ) == ["docs/rig-scripts/fullacceptance.txt"]
    assert _rig_script_path_mentions(
        "`src/platterpus/rig_scripts/securereread.txt`"
    ) == ["src/platterpus/rig_scripts/securereread.txt"]
    assert _rig_script_path_mentions(
        "to be `docs/rig-scripts/platterpusovernight.sh`, which took this lock"
    ) == ["docs/rig-scripts/platterpusovernight.sh"]
    # Prose naming a script WITHOUT a directory is not a path claim and must not
    # be harvested — the scripts are referred to by bare name constantly.
    assert _rig_script_path_mentions("run fullacceptance.txt overnight") == []


def test_the_retired_wrapper_check_can_actually_fail() -> None:
    """Both directions: a command is caught, a label is not."""
    assert _retired_wrapper_invocations(
        "log Then, for everything else:  bash platterpusmorning.sh"
    ) == ["bash platterpusmorning.sh"]
    assert _retired_wrapper_invocations("./platterpusovernight.sh") == [
        "./platterpusovernight.sh"
    ]
    assert (
        _retired_wrapper_invocations(
            "the former `platterpusovernight.sh` held the lock itself"
        )
        == []
    )
    assert _retired_wrapper_invocations("bash platterpuscollect.sh") == [], (
        "the collector that stays must not be reported"
    )


#: Stand-in `release_seq` for `_offer_for` when the fork has not published the
#: commit under review. Deliberately far above any real sequence so it can never be
#: mistaken for one in a failure message, and deliberately NOT written back into
#: `FORK_RELEASE_SEQ_BY_PIN`.
_SYNTHETIC_SEQ: Final[int] = 9000


def _offer_for(commit: str):  # RipperOffer, imported lazily
    """The offer the app would make when `commit` is what the fork published.

    Built through the real `evaluate_offer` with a real manifest row, so the flags
    under test are the ones a user's dialog would carry — not a hand-made object
    asserting what we hope the producer does.
    """
    from platterpus.deps import fork_source, ripper_manifest, ripper_offer

    # A SYNTHETIC SEQUENCE WHEN THE FORK HAS NOT PUBLISHED THE COMMIT, and the
    # distinction matters. This helper asks a question about the offer's LOGIC —
    # *"when `commit` is what the fork published, what does the dialog say?"* — and
    # that question is well posed for a commit they have not published yet. It used
    # to `assert seq is not None`, which fused the logic question to a fact about
    # their manifest, so round 16 opening on an unpublished pin turned four
    # logic tests red for a reason none of them is about. **One signal reported
    # five times is not five findings.**
    #
    # Whether they HAVE published it is a separate claim and keeps its own check,
    # `test_the_pin_under_review_has_a_release_sequence`, which is the only place
    # that fact is allowed to be asserted. Nothing here writes a synthetic sequence
    # into `FORK_RELEASE_SEQ_BY_PIN`: inventing a row would make the real check
    # pass for the wrong reason, which is the failure mode this repository names
    # most often.
    seq = fork_source.release_seq_for_commit(commit) or _SYNTHETIC_SEQ
    release = ripper_manifest.RipperRelease(
        channel=ripper_offer.CHANNEL_BETA,
        version=fork_source.UNDER_REVIEW_TARGET.version,
        commit=commit,
        release_seq=seq,
        handshake_round=15,
        round_closed=False,
        install_url="https://github.com/rmccann-hub/cyanrip",
        meson_options=(),
    )
    manifest = ripper_manifest.RipperManifest(
        schema=1,
        project="cyanrip",
        default_channel=ripper_offer.CHANNEL_BETA,
        channels={ripper_offer.CHANNEL_BETA: release},
    )
    return ripper_offer.evaluate_offer(
        manifest,
        ripper_offer.CHANNEL_BETA,
        installed_commit=fork_source.FORK_PIN,
    )


@pytest.mark.parametrize("round_state", ROUND_STATES)
def test_the_app_can_install_every_build_its_acceptance_run_demands(
    round_state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """**The contradiction of 2026-09-03, as a standing check.**

    The maintainer's run aborted at L165 — *"the installed cyanrip is NOT
    platterpus-fork-g978f9b0"* — which is section A working exactly as designed.
    The update dialog for that same build then said *"Platterpus will not install
    this one for you"* and printed a shell command.

    So the product demanded a build, refused to install it, and handed back a
    terminal line — in the program whose premise is that there is no terminal
    (KDD-17), and whose `CLAUDE.md` says a procedure handed back in prose is work
    handed back.

    The cause is this repository's most-repeated defect: **two surfaces answering
    one question from different keys.** `expect-ripper-under-test` reads
    `PIN_UNDER_REVIEW`; the offer read `approve_ripper`, which keys on `FORK_PIN`.
    Between rounds those coincide — which is why it never fired — and with a round
    open they cannot.

    The relation, so neither surface can drift: **whatever the acceptance run
    demands, the app must be able to install from inside the GUI.** Not
    necessarily as a no-consequence one-click — `installable_with_consent` is the
    honest form while a round is open — but never *"we will not; here is a
    command"*.
    """
    from platterpus.deps import fork_source

    # Supplied, so both branches below run every time; read live, each ran only
    # in the rounds whose state it describes (2026-09-26).
    supply_round_state(monkeypatch, round_state)
    offer = _offer_for(fork_source_pin_under_review())

    # **BOTH BRANCHES ASSERT, because between rounds there is genuinely nothing to
    # install and a test that only knows the round-open shape fails on a close
    # rather than on a defect.** It did exactly that when round 15 closed
    # (2026-09-06): `PIN_UNDER_REVIEW` and `FORK_PIN` coincide the moment a round
    # closes — which `a_round_is_reviewing_a_build()` exists to say — so the offer
    # for that build correctly became "you are on the newest published" and this
    # test read the correct answer as the 2026-09-03 contradiction returning.
    #
    # Branching on the module's own predicate rather than restating the rule: that
    # function is the single place this codebase decides whether a round is open,
    # and a second copy here is the drift its own docstring records twice.
    if fork_source.a_round_is_reviewing_a_build():
        assert offer.install_commit, "the offer names no build to install"
        assert offer.auto_installable or offer.installable_with_consent, (
            "the acceptance run demands this build and the app offers no way to "
            "install it from inside the GUI — the 2026-09-03 contradiction"
        )
    else:
        # No round is open, so the build the acceptance run demands IS the approved
        # production pin. The claim still worth making is that the two agree — if
        # they did not, the run would demand a build nothing has approved.
        assert fork_source.same_commit(
            fork_source_pin_under_review(), fork_source.FORK_PIN
        ), (
            "no round is reviewing a build, yet the acceptance run demands a pin "
            "that is not the production one — one of the two constants is stale"
        )
        assert offer.verdict == "up_to_date", (
            "the installed build is the production pin and nothing is under "
            f"review, so the offer should say so; it says {offer.verdict!r}"
        )


def fork_source_pin_under_review() -> str:
    """The pin the acceptance run demands, read from the one constant it reads."""
    from platterpus.deps import fork_source

    return fork_source.PIN_UNDER_REVIEW


@pytest.mark.parametrize("round_state", ROUND_STATES)
def test_the_offer_no_longer_hands_back_a_shell_command_for_that_build(
    round_state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The *symptom* the maintainer reported, not just the flag behind it.

    A future change could set the flag and leave the sentence, so the sentence is
    asserted too — and the in-app route is required to be present, because
    removing the command while naming no alternative is a worse dialog, not a
    better one.
    """
    from platterpus.deps import fork_source

    supply_round_state(monkeypatch, round_state)
    offer = _offer_for(fork_source_pin_under_review())

    # UNCONDITIONAL. The symptom the maintainer reported is a shell command in a
    # program whose premise is that there is no terminal (KDD-17), and there is no
    # state of the handshake in which handing one back becomes acceptable. Guarding
    # this behind "is a round open" would make the product's worst dialog legal for
    # part of every cycle.
    assert "--install-ripper" not in offer.detail, (
        f"the dialog still hands back a shell command:\n{offer.detail}"
    )
    assert "will not install this one for you" not in offer.detail, offer.detail

    # CONDITIONAL, and only this half. "Install it anyway" is the button that
    # replaces the command — it is required when there is something to install, and
    # naming it between rounds would offer a button for a build already installed.
    if fork_source.a_round_is_reviewing_a_build():
        assert "Install it anyway" in offer.detail, (
            "the dialog dropped the command without naming the button that "
            f"replaces it:\n{offer.detail}"
        )


def test_the_two_install_axes_are_never_both_true() -> None:
    """They mean opposite things about the consequence, so both is incoherent.

    `auto_installable` is held equal to the rip verdict by the relation test
    above — that is what stops a one-click install of a build that then stamps
    every artifact `unapproved`. `installable_with_consent` exists exactly for the
    case where that verdict is negative and the user may accept it knowingly.
    Asserted on what the PRODUCER emits, for both the approved and the
    under-review build, rather than on a hand-constructed object.
    """
    from platterpus.deps import fork_source

    for commit in (fork_source.PIN_UNDER_REVIEW, fork_source.FORK_PIN):
        offer = _offer_for(commit)
        assert not (offer.auto_installable and offer.installable_with_consent), (
            f"{commit} is marked both costless and consequential"
        )


def test_the_operators_instructions_agree_with_the_offer_they_will_actually_see() -> (
    None
):
    """Every surface that tells an operator which cyanrip offer to take.

    **Two surfaces, not one, and the second is the one that matters more.**
    `docs/rig-scripts/README.md` is read before a run; the header of
    `fullacceptance.txt` is read *inside the app*, by the person about to start
    it. Both carried the same instruction and both had it backwards:

        take the offer only if it is a plain one-click install. An offer that
        WARNS you first is a build no closed round has reviewed, and section A
        will refuse to run on it.

    Every clause true except the conclusion. While a round is OPEN the pin the
    acceptance run demands **is** the build no closed round has reviewed — that
    is what "under review" means — so the offer to accept is exactly the warned
    one, and section A asserts *that* build rather than refusing it. Following
    either page ends the night at L165, four seconds in, with no drive time spent
    and no evidence produced. It has now done that twice.

    It was true when written: between rounds `FORK_PIN` and `PIN_UNDER_REVIEW`
    are one commit and there is no warned offer to refuse. It became false the
    moment a round opened — which is the only time anybody re-reads it.

    **Fixed on both, and swept across both**, because a rule enforced at the
    place it was learned is the failure `docs/testing.md` §5.o names: the README
    was found first, and the acceptance header — the more consequential copy —
    would have been left saying the opposite in the same release.

    Held to the PRODUCT rather than to a proofread: whatever `ripper_offer` emits
    for the pin under review, both surfaces must name that route. Asserted in
    both branches so it cannot pass by finding nothing, and matched against
    whitespace- and blockquote-normalised prose so an editor's re-flow cannot
    silently defeat it (found exactly that way — `revert_probe.py` reported
    VACUOUS twice before the normalisation was complete).
    """
    surfaces = {
        "docs/rig-scripts/README.md": DOCS / "rig-scripts" / "README.md",
        "fullacceptance.txt": RIG_SCRIPTS / "fullacceptance.txt",
    }
    offer = _offer_for(fork_source_pin_under_review())

    for name, path in surfaces.items():
        raw = path.read_text(encoding="utf-8")
        # Strip the leading quote / list / comment furniture per line BEFORE
        # collapsing whitespace. A blockquote `>` or a script comment `#` survives
        # a plain collapse and turns "section A refuses" into "section A > refuses",
        # so half-done normalisation reads as a passing check.
        text = " ".join(
            " ".join(
                line.lstrip().lstrip(">#").lstrip().lstrip("*-").strip()
                for line in raw.splitlines()
            ).split()
        )
        assert "Check for updates" in text, (
            f"{name} no longer carries the update-check instruction this test "
            "exists to hold to the product — it was renamed or removed, and the "
            "check has been passing by not looking"
        )

        if offer.installable_with_consent:
            assert "Install it anyway" in text, (
                f"{name}: the app offers the build the acceptance run demands "
                "ONLY behind the consent dialog, and this page never names that "
                "button — a reader following it declines the build section A "
                "requires"
            )
            assert "section A refuses to run on one" not in text, (
                f"{name} still carries the unconditional refusal that cost the "
                "2026-09-03 night; that sentence is only correct between rounds"
            )
            assert "will refuse to run on it" not in text, (
                f"{name} still carries the unconditional refusal in its other "
                "wording — the two surfaces phrased the same wrong instruction "
                "differently, which is why this asserts both shapes"
            )
        else:
            assert "one-click" in text, (
                f"{name}: no round is reviewing a build, so the plain offer is "
                "the right one and the page should say so"
            )


#: Seconds a whole-disc rip needs when the secure re-read is active.
#:
#: **Measured, not chosen.** The 2026-09-03 hardware run timed out at
#: `10800.1s` with `"Re-ripping track 5 to secure it - 43% - about 1m 50s left in
#: re-read 2"` still on the status line: roughly 3h02m of work against a 3h
#: budget. Section N already used 21600 for the same workload, so this is that
#: number, and the margin is deliberate — the cost of over-budgeting is an
#: unattended run finishing early, and the cost of under-budgeting is four
#: cascading failures and no §H evidence.
_SECURE_REREAD_BUDGET_S: Final[int] = 21600


def test_every_whole_disc_rip_is_budgeted_for_a_secure_re_read() -> None:
    """**The 2026-09-03 cascade, as a standing check.**

    Four of that run's five failures were one stale number.
    `fullacceptance.txt:366` waited `10800` on a `select-tracks all` rip; line 621
    waited `21600` on the same workload. Both do a whole-disc secure re-read —
    `secure_rerip_matches` **defaults to 2** (`config.py`), so cyanrip is invoked
    `-Z 2 -r 3` for both, confirmed from the run's own rip log.

    The budget's comment reasoned from *"a full disc on this hardware is 50-70
    minutes"*, which is true of a rip **without** the re-read. So the number was
    not stale in the ordinary sense — it was derived from a wrong model of what
    the step does, and no amount of re-measuring the wrong thing would have
    caught it.

    What followed is why this is not a UX nit: the status was not `Done` because
    the rip was still running, the next `rip` collided with the live one, and the
    overwrite prompt §H exists to raise never appeared. **One number, four
    failures, and a section that produced no evidence.**

    The rule is derived from the script rather than hard-coded per line: a
    `wait-for-rip` whose most recent `select-tracks` is `all` must budget for the
    re-read. Partial rips (1-2 tracks) legitimately use less.
    """
    text = ACCEPTANCE.read_text(encoding="utf-8")
    selecting_all = False
    checked = 0
    offenders: list[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if line.startswith("#"):
            continue
        if line.startswith("select-tracks "):
            selecting_all = line.split(None, 1)[1].strip() == "all"
        match = re.match(r"wait-for-rip\s+(\d+)", line)
        if match is None or not selecting_all:
            continue
        checked += 1
        budget = int(match.group(1))
        if budget < _SECURE_REREAD_BUDGET_S:
            offenders.append(
                f"L{number}: wait-for-rip {budget} follows `select-tracks all`, "
                f"but a whole-disc rip does a secure re-read and needs "
                f"{_SECURE_REREAD_BUDGET_S}"
            )

    assert checked >= 2, (
        f"only {checked} whole-disc rips found; the script is expected to have at "
        f"least two (sections F and N). If they have been renamed or removed, this "
        f"check is measuring almost nothing."
    )
    assert not offenders, "\n  ".join(
        ["a whole-disc rip is under-budgeted:", *offenders]
    )


def test_the_secure_re_read_is_on_by_default_which_is_what_makes_that_true() -> None:
    """The premise the check above rests on, asserted rather than assumed.

    If `secure_rerip_matches` ever defaulted to 0, a whole-disc rip would NOT
    re-read, the budget could safely drop, and the check above would be enforcing
    a cost nobody pays. It is the load-bearing fact, so it gets its own assertion
    — and if it changes, this fails and points at the reasoning instead of
    leaving a mysterious 6-hour wait behind.
    """
    from platterpus.config import Config

    assert Config().secure_rerip_matches >= 2, (
        "secure_rerip_matches no longer defaults to a re-reading value, so the "
        "whole-disc budget above may be enforcing time that is never spent"
    )


# --- Every rip asserts that it finished, and from the log rather than a label --

#: Words that only appear in the status line after a CLEAN rip, so asserting any
#: of them is asserting a property of the DISC and not of the run.
#:
#: `ui/rip_progress.py` overwrites the completion line with the read-stability
#: summary when a track's re-reads disagreed — deliberately, so an unattended
#: user is never told "all tracks ripped cleanly" over a track that never read
#: reproducibly. Any `expect-status` matching one of these therefore fails on an
#: ordinary CD, which every one of these scripts promises to accept.
_CLEAN_ONLY_STATUS_WORDS: Final[tuple[str, ...]] = (
    "done",
    "cleanly",
    "no read errors",
    "all verified",
)


def _rip_wait_sites() -> list[tuple[Path, int, list[str]]]:
    """Every `wait-for-rip` in every committed script, with the steps after it.

    The window runs forward to the next `rip` or the next section header, and
    **skips comments and blanks** — they are not steps. Getting that wrong is how
    this sweep would pass by not looking: section F's assertion sits twenty
    comment lines below its `wait-for-rip`, so a fixed lookahead of a few lines
    reports it as a gap and a fixed lookahead of a few *steps* reports it as
    present only by luck.
    """
    sites: list[tuple[Path, int, list[str]]] = []
    for path in sorted(RIG_SCRIPTS.glob("*.txt")):
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if not re.match(r"^\s*wait-for-rip\b", line):
                continue
            window: list[str] = []
            for later in lines[i + 1 :]:
                stripped = later.strip()
                if stripped.startswith("log ") and "---" in stripped:
                    break
                if not stripped or stripped.startswith("#"):
                    continue
                verb = stripped.split()[0]
                if verb == "rip":
                    break
                window.append(verb)
            sites.append((path, i + 1, window))
    return sites


#: `wait-for-rip` sites whose rip is a MEASUREMENT declared in advance in
#: `docs/testing.md`'s acceptance-severity table, where every outcome is info, so
#: an `expect-rip-complete` (which can FAIL) would contradict the declaration.
#: Each is named by the result its `record-accuracy` records, which says how the
#: rip ended. X7 (the tray asked to open under a locked rip): its `wait-for-rip`
#: was added on 2026-12-08 after the owner's Full run went on without it (TASKS
#: R312); the rip is ended there, and what it read is recorded, never graded.
_DECLARED_MEASUREMENT_RIPS: Final[frozenset[str]] = frozenset(
    {
        "lockedeject",
        # J3 (the fork's Q, round 45): a second reader beside this rip is the
        # case measured, graded as information, never as either build's failure.
        "secondreader",
    }
)


def _is_a_declared_measurement(path: Path, line_no: int) -> bool:
    """True when the step after this `wait-for-rip` is a `record-accuracy` of a
    rip named in :data:`_DECLARED_MEASUREMENT_RIPS`."""
    lines = path.read_text(encoding="utf-8").splitlines()
    for later in lines[line_no:]:
        stripped = later.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        return (
            parts[0] == "record-accuracy"
            and len(parts) > 1
            and parts[1] in _DECLARED_MEASUREMENT_RIPS
        )
    return False


def test_every_rip_asserts_that_it_actually_finished() -> None:
    """**Five of seven rips in the acceptance script asserted nothing about
    completion, and every one of those five sections is ARCHIVAL.**

    Found 2026-09-04 while fixing something else. Sections H, J, K1, K2 and K3
    ripped a disc and then ran `snapshot`, `screenshot` and `rig-check` — and
    `rig-check`'s only completion-adjacent row, `parser/interrupted`, is INFO and
    *deliberately* not graded. So a rip that stopped halfway would have been
    recorded as a passing archival section. That is the same defect as section
    F's timeout, which graded a still-running rip as a finished one, one section
    earlier in the same file.

    Four more sites in the other four committed scripts had the same gap. The
    sweep covers all of them, because a rule enforced at the place it was learned
    is not enforced (`docs/testing.md` §5.o) — `securereread.txt` is the script
    the operator's page actually recommends for this test, and it was the worst
    of them: `wait-for-rip 10800` *and* `expect-status Done`.

    The floor is the site count. A sweep over an empty population passes, and
    this one would if the verb were ever renamed or the scripts moved.
    """
    sites = _rip_wait_sites()
    assert len(sites) >= 11, (
        f"only {len(sites)} `wait-for-rip` sites found across "
        f"{len(list(RIG_SCRIPTS.glob('*.txt')))} scripts — the sweep has lost its "
        "population and is passing by not looking"
    )
    gaps = [
        f"{path.name}:{line_no} (steps after it: {window or ['<none>']})"
        for path, line_no, window in sites
        if "expect-rip-complete" not in window
        # TASKS R49: a rip whose selected track the person stopped on request.
        # `expect-stopped-on-request` asks the same of the log as
        # `expect-rip-complete` (the footer says completed, no interruption),
        # which would refuse it for carrying no track block, as it must refuse
        # an empty rip.
        and "expect-stopped-on-request" not in window
        and not _is_a_declared_measurement(path, line_no)
    ]
    assert not gaps, (
        "these rips assert nothing about whether they finished, so a rip that "
        "stopped halfway would be recorded as a pass:\n  " + "\n  ".join(gaps)
    )


def test_no_script_asserts_completion_from_the_status_LABEL() -> None:
    """`expect-status Done` is a claim about the disc wearing a claim about the run.

    It cost section N — ARCHIVAL, *"the accuracy claim itself"* — on 2026-09-03,
    on a rip that wrote all 14 tracks with `Ripping errors: 0` and an intact
    completion footer, because three tracks on that disc will not converge and
    the status line says so instead of saying "Done".

    The old comment beside it is worth keeping in mind: *"matching one
    disc-agnostic word keeps this working on any CD."* The word is disc-agnostic.
    The **line** is not. A confident comment where a check belongs.

    `expect-status` itself stays legal and useful — `expect-status cancelled` in
    section I asserts the cancel message, which genuinely is a UI claim. Only
    completion words are refused.
    """
    offenders: list[str] = []
    checked = 0
    for path in sorted(RIG_SCRIPTS.glob("*.txt")):
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if not stripped.startswith("expect-status"):
                continue
            checked += 1
            rest = stripped[len("expect-status") :].casefold()
            hit = next((w for w in _CLEAN_ONLY_STATUS_WORDS if w in rest), None)
            if hit is not None:
                offenders.append(f"{path.name}:{i} matches {hit!r} — {stripped}")
    assert checked >= 1, (
        "no `expect-status` line found in any committed script — this check has "
        "nothing to grade and would pass on a renamed verb"
    )
    assert not offenders, (
        "these assert a CLEAN rip from the status label, which the app overwrites "
        "with the read-stability warning on an ordinary disc — use "
        "`expect-rip-complete`, which reads the ripper's own log:\n  "
        + "\n  ".join(offenders)
    )


def _section_a(banner: str) -> tuple[object, str]:
    """Drive the REAL `expect-ripper-under-test` against one banner."""
    from platterpus.uiscript.runner import ScriptRunner

    runner = ScriptRunner.__new__(ScriptRunner)
    recorded: list[tuple[object, str]] = []
    runner._record = (  # type: ignore[method-assign]
        lambda step, outcome, detail="": recorded.append((outcome, detail))
    )
    runner._last_cyanrip_argv = ["cyanrip", "--version"]
    runner._last_cyanrip_output = banner
    runner._do_expect_ripper_under_test(uiscript.parse("expect-ripper-under-test")[0])
    assert recorded, "the verb recorded nothing at all"
    return recorded[-1]


#: (scenario, reviewed pin, its round, test pin, its round, same program?) and
#: which of the two builds section A must accept. Each row is a round this
#: protocol has actually had, named for it.
_ROUND_SHAPES: list[tuple[str, str, int, str, int, bool, set[str]]] = [
    # Round 26 (2026-09-24): no test pin of its own; FORK_TEST_PIN still held
    # round 21's. Section A accepted ONLY that stale pin and refused the build
    # the round reviews — the maintainer's run stopped at its first assertion.
    ("round-26: stale test pin", "df91ae7", 26, "3952c03", 21, False, {"reviewed"}),
    # Round 21 (2026-09-17): this round's test pin, a different program.
    (
        "round-21: own test pin, different program",
        "a1b2c3d",
        21,
        "3952c03",
        21,
        False,
        {"test"},
    ),
    # Round 16 (2026-09-08): this round's test pin, byte-identical in src/.
    (
        "round-16: own test pin, same program",
        "a9aedf0",
        16,
        "ddc1e8c",
        16,
        True,
        {"reviewed", "test"},
    ),
]


@pytest.mark.parametrize(
    (
        "scenario",
        "reviewed_pin",
        "reviewed_round",
        "test_pin",
        "test_round",
        "same",
        "passes",
    ),
    _ROUND_SHAPES,
    ids=[row[0] for row in _ROUND_SHAPES],
)
def test_section_a_accepts_exactly_the_builds_the_round_allows(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
    reviewed_pin: str,
    reviewed_round: int,
    test_pin: str,
    test_round: int,
    same: bool,
    passes: set[str],
) -> None:
    """Every round shape, through the real verb and real banner text.

    **This replaces a test that pinned the bug.** Its predecessor read the live
    constants and asserted, for round 21's shape, that the reviewed pin must be
    REFUSED. When round 26 opened with no test pin of its own, that assertion went
    on passing — and it was now asserting the defect: the build under review
    refused, a build five rounds retired accepted. A test that reads the current
    constants can only ever check the current round's shape. These rows are fixed,
    so every shape the protocol has had stays checked whatever round is open.
    """
    from platterpus.deps import fork_source
    from platterpus.uiscript.report import Outcome

    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW", reviewed_pin)
    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW_ROUND", reviewed_round)
    monkeypatch.setattr(fork_source, "FORK_TEST_PIN", test_pin)
    monkeypatch.setattr(fork_source, "FORK_TEST_PIN_ROUND", test_round)
    monkeypatch.setattr(
        fork_source, "FORK_TEST_BUILD_TAG", f"{fork_source.FORK_BRANCH}-g{test_pin}"
    )
    monkeypatch.setattr(fork_source, "TEST_PIN_IS_SAME_PROGRAM_AS_REVIEWED", same)
    # Every shape is an OPEN round, and "open" is derived from the approved pin
    # differing from the reviewed one — so the approved pin is fixed too, to the one
    # round 26 opened on. Read live, this row failed the day round 26 closed.
    monkeypatch.setattr(fork_source, "FORK_PIN", "3e01bb3")
    assert fork_source.a_round_is_reviewing_a_build(), "fixture: a round must be open"
    tags = {
        "reviewed": f"{fork_source.FORK_BRANCH}-g{reviewed_pin}",
        "test": f"{fork_source.FORK_BRANCH}-g{test_pin}",
    }
    for which, tag in tags.items():
        outcome, detail = _section_a(f"cyanrip 0.9.4-rc2+platterpus.15 ({tag})")
        if which in passes:
            assert outcome is Outcome.PASS, (
                f"{scenario}: {which} ({tag}) refused: {detail}"
            )
        else:
            assert outcome is not Outcome.PASS, (
                f"{scenario}: {which} ({tag}) passed section A: {detail}"
            )
            accepted_tag = tags[next(iter(passes))]
            assert accepted_tag in detail, (
                f"{scenario}: refused without naming the right build: {detail!r}"
            )
    # The build the app TELLS the operator to install must be one it accepts.
    wanted = f"{fork_source.FORK_BRANCH}-g{fork_source.pin_the_rig_should_install()}"
    assert _section_a(f"cyanrip ({wanted})")[0] is Outcome.PASS, (
        f"{scenario}: the install instruction names {wanted}, and section A refuses it"
    )
    # A build that is neither is still refused, or the check was widened to nothing.
    outcome, detail = _section_a("cyanrip 0.9.3 (platterpus-fork-gdeadbee)")
    assert outcome is not Outcome.PASS, (
        f"{scenario}: an unrelated build passed: {detail}"
    )


def test_the_build_the_app_installs_is_the_build_section_a_accepts_TODAY() -> None:
    """The relation, on the live constants — what failed on the maintainer's rig.

    Three surfaces answer "which build must the rig have?": the install
    instruction (`pin_the_rig_should_install`), section A
    (`accepted_rig_builds`), and the evidence manifest. Each module's own tests
    passed while section A and the instruction disagreed. So the property is
    asserted between them, not of either.
    """
    from platterpus.deps import fork_source
    from platterpus.evidence_bundle import _expected_ripper_build
    from platterpus.uiscript.report import Outcome

    wanted = f"{fork_source.FORK_BRANCH}-g{fork_source.pin_the_rig_should_install()}"
    assert wanted in fork_source.accepted_rig_builds()
    outcome, detail = _section_a(f"cyanrip 0.9.4-rc2+platterpus.15 ({wanted})")
    assert outcome is Outcome.PASS, detail
    assert wanted in _expected_ripper_build(), _expected_ripper_build()


# ---------------------------------------------------------------------------
# P3 / CLAUSE 2 — the section must not claim it can settle what it cannot.
# ---------------------------------------------------------------------------


def test_P3_does_not_assert_the_printed_checksums_must_differ() -> None:
    """**The rule P3 used to state was arithmetically impossible to satisfy.**

    It read: *"the two runs' track-1 checksums, AS PRINTED BY cyanrip IN THE
    TRANSCRIPT, MUST DIFFER"*, with identical checksums meaning the fork's
    ``b866900`` cascade defect was still present.

    Every checksum cyanrip prints is accumulated over the buffer as it came off
    the drive — ``crip_process_checksums(&checksum_ctx, data, bytes)`` at
    ``src/cyanrip_main.c:818``, ``:872`` and ``:965`` (read at ``ddc1e8c``),
    every one of them *before* ``cyanrip_send_pcm_to_encoders(..., t->dec_ctx,
    ...)`` at ``:821``, ``:879`` and ``:968``, which is where the filter graph and
    therefore ``aemphasis`` live. So the two arms are **forced** to print the
    same value whatever de-emphasis did, and the old rule reported a peer's
    defect as present on every run that will ever be made.

    That is the one thing `CLAUDE.md` is most explicit about — never put a defect
    on the fork that is not theirs — and it was not hypothetical: the 2026-09-11
    rig run printed ``B0D122E7`` for both arms, exactly as it must.

    The phrase may still appear **quoted inside the paragraph that refutes it**,
    because deleting the wrong claim would leave the next reader free to have the
    idea again. What it may not do is stand as an instruction.
    """
    text = (RIG_SCRIPTS / "fullacceptance.txt").read_text(encoding="utf-8")

    # Floor: if the section itself vanished, the assertions below would pass by
    # finding nothing.
    assert "P3. R16 CC2: -H -E" in text, "the P3 section is gone — this test is vacuous"
    assert "P3. R16 CC2: -H -W" in text

    lines = text.splitlines()
    refutation = next(
        (i for i, ln in enumerate(lines) if "WHAT THIS COMMENT USED TO SAY" in ln),
        None,
    )
    assert refutation is not None, (
        "the paragraph that refutes the old rule is gone; without it a surviving "
        "'MUST DIFFER' is an instruction again"
    )

    for i, ln in enumerate(lines):
        if "MUST DIFFER" not in ln:
            continue
        # Allowed only inside the refutation, which is ~6 lines long.
        assert refutation <= i <= refutation + 8, (
            f"line {i + 1} states the refuted rule outside the paragraph that "
            f"refutes it: {ln.strip()!r}"
        )

    assert "is over the DECODED SAMPLES." not in text, (
        "the false premise is stated as fact again — cyanrip's printed checksum "
        "is over the raw read buffer, not the decoded samples"
    )


def test_P3_decides_clause_2_and_carries_its_derivation() -> None:
    """P3 now DECIDES its clause, and its text must say so and say why.

    **What this test used to assert** (2026-09-13 to 2026-11-03): that P3 said
    plainly it could NOT settle clause 2, that clause 2 was "closed only by Run
    A", and that it "ran and got no answer". That was true while cyanrip measured
    loudness before the filter graph. From the fork's ``.20`` it measures the
    delivered audio (``measure_frame``, ``cyanrip@239adda:src/cyanrip_encode.c:818``),
    while its checksums stay on the read, so the pair CRCs-agree and
    loudness-moved settles the clause, and ``expect-deemphasis-pair`` grades it
    (the review of the 2026-11-03 Full run, C5). A test that kept requiring the
    old sentence would have kept a false claim in the script.

    **What it asserts now.** The section says it decides the clause, carries the
    derivation with citations for BOTH halves (checksums on the read, loudness on
    the delivered audio), names the floor, names the fork's answer on the
    measurement point (their round 37 lap 7 S4 (d); their round 41 lap 5 S19 found
    the section still asking), and does not keep the scoping phrase a peer misread
    once.
    That the verb actually follows the two arms is
    `tests/test_uiscript_deemphasis.py::test_p3_grades_its_two_arms_right_after_them`.
    """
    text = (RIG_SCRIPTS / "fullacceptance.txt").read_text(encoding="utf-8")
    lowered = re.sub(r"\s+", " ", re.sub(r"\s*\n#\s*", " ", text))

    assert "P3. R16 CC2: -H -E" in text, "the P3 section is gone — this test is vacuous"
    assert "UNPROBED by this section" not in text
    assert "closed only by Run A" not in text, (
        "P3 says Run A alone closes clause 2 again; from the fork's .20 the "
        "section decides it (expect-deemphasis-pair)"
    )
    assert "THIS SECTION DECIDES THE CLAUSE" in text
    assert "0.3 LU" in lowered, "the floor is not named"
    assert "S4 (d)" in lowered, (
        "the fork's answer on the measurement point is not named"
    )
    assert "fork is asked to confirm" not in lowered, "the answered question is back"
    for citation in (
        "cyanrip@239adda:src/cyanrip_main.c:1680",
        "cyanrip@239adda:src/cyanrip_encode.c:818",
    ):
        assert citation in lowered, f"the derivation lost its citation {citation}"


# --- Acceptance tiers: what each section costs, and what it rests on ---------

_TIER_START = "<!-- ACCEPTANCE-TIER-TABLE:"
_TIER_END = "<!-- END-ACCEPTANCE-TIER-TABLE -->"


def _declared_tiers() -> dict[str, tuple[int, str, str]]:
    """The per-section tier table from `docs/testing.md` as ``{section: (tier, label, needs)}``."""
    doc = (DOCS / "testing.md").read_text(encoding="utf-8")
    assert _TIER_START in doc and _TIER_END in doc, (
        "the acceptance-tier table markers are gone from docs/testing.md — either "
        "it was deleted or renamed, and this sweep now checks nothing"
    )
    block = doc.split(_TIER_START, 1)[1].split(_TIER_END, 1)[0]
    out: dict[str, tuple[int, str, str]] = {}
    for line in block.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 4 and re.fullmatch(r"\d", cells[1]):
            out[cells[0]] = (int(cells[1]), cells[2], cells[3])
    # THE FLOOR IS HERE, IN THE READER, so it protects every test that calls it.
    # Three of the four sweeps below iterate this dict, and each of them passes
    # cheerfully over an empty one — a reformatted table, a changed column order,
    # or a row shape the regex stops matching would silently turn four checks into
    # four no-ops. `Can this check be satisfied by finding nothing?` answered once,
    # where the nothing would come from.
    assert len(out) >= 15, (
        f"only {len(out)} tier row(s) parsed out of docs/testing.md — the table "
        "shape changed and these sweeps are now checking almost nothing"
    )
    return out


def test_every_acceptance_section_has_a_declared_TIER() -> None:
    """Same shape as the severity sweep, and for the same reason.

    Round 19 lap 1 §5.4 assigns this classification to us — *"you can measure
    where your checks naturally sit and we can only infer it"* — which makes an
    unclassified section our gap rather than an open question. The population is
    derived from the script so a **new** section has to be placed rather than
    defaulting to nothing.
    """
    declared = _declared_tiers()
    sections = _script_sections()
    assert len(sections) >= 15, (
        f"only {len(sections)} sections parsed out of fullacceptance.txt — if the "
        "`log --- X.` shape changed, this sweep is checking almost nothing"
    )
    missing = [s for s in sections if s not in declared]
    assert not missing, (
        f"acceptance sections with no declared tier: {missing}. Place each in "
        "docs/testing.md → 'Acceptance tiers'."
    )


def test_every_tier_is_in_the_range_the_ENGINE_accepts() -> None:
    """The doc and the parser must agree about what a tier is.

    A table naming `tier 5` would read as settled procedure and be refused by
    `parse_tier` the first time anyone wrote it into a script — a disagreement
    between the map and the mechanism, discovered at the rig.
    """
    from platterpus.uiscript.tiers import MAX_TIER, MIN_TIER

    for section, (tier, _label, _needs) in _declared_tiers().items():
        assert MIN_TIER <= tier <= MAX_TIER, f"{section} declares tier {tier}"


def test_every_declared_NEEDS_names_a_label_that_exists() -> None:
    """A dependency on a label nothing defines prunes nothing, silently.

    This is the `needs`-side version of *can this be satisfied by finding
    nothing?* — `PruneLedger.pruned_by` matches labels, so a typo'd prerequisite
    is not an error, it is a step that can never be pruned. The table is the one
    place that mistake is visible before a rig run.
    """
    declared = _declared_tiers()
    labels = {label for _tier, label, _needs in declared.values()}
    assert len(labels) == len(declared), (
        "two sections share a label, so `needs` cannot tell them apart: "
        f"{sorted(labels)}"
    )
    for section, (_tier, _label, needs) in declared.items():
        if needs in {"", "—", "-"}:
            continue
        assert needs in labels, (
            f"{section} needs {needs!r}, which no row defines — a prerequisite "
            "nothing declares is a step that can never be pruned"
        )


def test_a_section_never_depends_on_something_at_a_HIGHER_tier() -> None:
    """Tiers are a cost order: cheap work must not rest on expensive work.

    A tier-1 section needing a tier-3 label would make the cheap tier unrunnable
    without the three-hour one, which is the whole thing tiering exists to avoid.
    Equal tiers are allowed — J rests on I and both are tier 2, which is exactly
    why the prunable unit is the label rather than the tier.
    """
    declared = _declared_tiers()
    by_label = {label: tier for tier, label, _needs in declared.values()}
    for section, (tier, _label, needs) in declared.items():
        if needs in {"", "—", "-"}:
            continue
        assert by_label[needs] <= tier, (
            f"{section} is tier {tier} but needs {needs!r}, which is tier "
            f"{by_label[needs]} — a cheap section cannot rest on an expensive one"
        )


def test_every_WHOLE_DISC_rip_pins_the_format_it_writes_in() -> None:
    """A whole-disc rip is an archival master, and it must not take its format on trust.

    **The gap this closes was real and had no live symptom.** Section N — the T1
    uniform secure re-read, the accuracy claim itself — inherited its output format
    from `set rip_goal archival` and asserted nothing about it. Section L checked
    that preset's effect on `secure_rerip_dynamic` and `rerip_offset_variant` and
    skipped `output_format`, while checking exactly that for the other two presets.
    Section M's comment asserted the protection in prose — *"the rip in section N
    runs on the restored default"* — which is a comment where a check belongs.  And
    section K4 looked like the guard and was not: L reassigns the format twice
    within twenty lines of it.

    Nothing was broken, because `GOAL_ARCHIVAL.output_format` is `"flac"`. Change
    that one field and the archival accuracy test silently rips to another format
    with every section still green.

    **Scoped to whole-disc rips, and the narrowing is deliberate rather than
    silent.** The population is derived — a section containing `rip` over
    `select-tracks all` — not listed. The two-track rips in H, I and J are archival
    for other reasons (the collision guard, the cancel's log integrity, drive
    state) and their format is not what they establish; requiring it there would
    need an allowlist of excuses, and a list of excuses enforces nothing.
    """
    text = (RIG_SCRIPTS / "fullacceptance.txt").read_text(encoding="utf-8")
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        match = re.match(r"^log --- ([A-Z][0-9]*)\.\s", line)
        if match:
            current = match.group(1)
            sections[current] = []
        elif current is not None:
            sections[current].append(line.strip())

    whole_disc = [
        key
        for key, body in sections.items()
        if any(ln == "select-tracks all" for ln in body)
        and any(re.match(r"^rip\b", ln) for ln in body)
    ]
    assert len(whole_disc) >= 2, (
        f"only {whole_disc} parsed as whole-disc rips — if the `select-tracks all` or "
        "`rip` spelling changed, this sweep is checking almost nothing"
    )
    missing = [
        key
        for key in whole_disc
        if not any(ln.startswith("expect output_format ") for ln in sections[key])
    ]
    assert not missing, (
        f"whole-disc rip section(s) {missing} never assert the format they write in. "
        "An archival master that takes its format from an unasserted preset field is "
        "one config change from being silently written in the wrong one."
    )


def test_the_pin_role_label_and_the_clause_beside_it_never_disagree() -> None:
    """One sentence must not give two answers to "what is this pin?".

    Section A's pass message on the 2026-09-15 run read:

        installed build is platterpus-fork-gfe4d2c4 — the build under review
        (fe4d2c4 is the APPROVED production pin (no handshake round is open, so
        there is no build under review))

    The clause was derived from `fork_source`; the label was a dict literal in
    `uiscript/runner.py`, written when a round happened to be open. Both are now
    derived from the same predicate, and this asserts they agree in BOTH states
    rather than in whichever one happens to hold today — a test that only checked
    the current state would have passed while the bug was live.
    """
    from platterpus.deps import fork_source

    # The glossary's words since 2026-12-04 (TASKS R261): "build under test" and
    # "approved build" (`docs/ux-design-principles.md` → Terms both projects use).
    for open_round, expected in ((True, "under test"), (False, "approved build")):
        original = fork_source.a_round_is_reviewing_a_build
        fork_source.a_round_is_reviewing_a_build = (  # type: ignore[assignment]
            lambda state=open_round: state
        )
        try:
            label = fork_source.pin_under_review_label()
            clause = fork_source.pin_under_review_role()
        finally:
            fork_source.a_round_is_reviewing_a_build = original  # type: ignore[assignment]

        assert expected in label, (label, open_round)
        # The clause's own wording differs, so agreement is checked on the claim:
        # a label saying "under test" beside a clause denying there is one is
        # exactly what shipped.
        denies = "no build under test" in clause
        assert denies is not (expected == "under test"), (label, clause)


# --- the acceptance run leaves the rig on the shipped defaults -------------


#: The two fields section Q deliberately does NOT return to the default, with
#: the reason. `read_offset` is the drive's true calibration (+667 on the rig,
#: triple-sourced -- see the script's own section B comment) and resetting it to
#: the shipped 0 would be the misconfiguration, not the restore. Its override
#: flag travels with it for the same reason: the number is inert alone.
_DELIBERATELY_NOT_RESTORED: dict[str, str] = {
    "read_offset": "the rig's true drive calibration; 0 would be the wrong value",
    "override_read_offset": "travels with read_offset — the number is inert alone",
}


#: The rig drive's read offset, for the simulation of `set-drive-offset` only.
_RIG_OFFSET: int = 667

#: What `set-library-scratch` writes on the rig is `<rips folder>/libraryscratch`,
#: known only at run time. The simulation needs only a value that is NOT the
#: default, so a script that forgot to turn the library move off is seen.
_RIG_SCRATCH_LIBRARY: str = "/rig/session/rips/libraryscratch"


def _simulate(script_text: str) -> Config:
    """Replay every `set` in the script against a real Config.

    Uses the REAL `apply_preset`, never a restatement of it, for the same reason
    `runner._do_set` does: `rip_goal` is not a setting, it is a name for seven of
    them, and a test that treated it as one field would miss exactly the changes
    that reach a rip.

    **And the REAL tokenizer** (`uiscript.parse`), since section J2's
    `set library_dir ""` (2026-10-05). This split each line on whitespace, which
    is not what the runner does: it read `""` as a two-character value, where the
    runner reads an empty one. A stand-in that tokenises differently from the
    product reports the stand-in.
    """
    config = Config()
    for step in uiscript.parse(script_text):
        # `set-drive-offset` writes the two offset fields through the app's own
        # writer. On the rig that is the BDR-209D's +667 with the override on;
        # the value only has to be non-default for this simulation to see it.
        if step.verb == "set-drive-offset":
            config = dataclasses.replace(
                config, read_offset=_RIG_OFFSET, override_read_offset=True
            )
            continue
        if step.verb == "set-library-scratch":
            config = dataclasses.replace(config, library_dir=_RIG_SCRATCH_LIBRARY)
            continue
        if step.verb != "set" or len(step.args) < 2:
            continue
        # The runner's own join (`_do_set`), so a value is the value it sets.
        field, value = step.args[0], " ".join(step.args[1:])
        if not hasattr(config, field):  # pragma: no cover - a typo'd field
            raise AssertionError(f"script sets unknown field {field!r}")
        coerced, problem = _coerce_setting(getattr(config, field), value)
        assert not problem, f"{field}: {problem}"
        config = dataclasses.replace(config, **{field: coerced})
        if field == "rip_goal" and coerced != GOAL_CUSTOM:
            config = apply_preset(config, str(coerced))
    return config


def test_acceptance_run_ends_on_the_shipped_defaults() -> None:
    """Section Q's promise, derived rather than read.

    The section used to be headed *"restoring what this run changed"* and two
    fields had fallen out of it — `max_retries` (set to 3 in section B) and
    `ripper_channel` (switched to beta in section B), both left that way. Nobody
    reviews a list for what is *not* on it, which is why this is a sweep and not
    a longer comment.

    The simulation expands `rip_goal` through the real preset because that one
    verb writes several fields. **That expansion is fidelity, not detection, and
    this docstring said otherwise until a revert probe refuted it**: removing the
    expansion leaves this assertion green, because the script's last goal is
    `fast_verified`, whose values *are* the shipped defaults — so the end state is
    identical either way. The expansion is pinned by
    :func:`test_the_simulation_expands_goal_presets` instead. Recorded rather
    than quietly corrected, because a confident comment on an assertion that
    cannot fail is the thing this repo keeps finding.
    """
    script = (RIG_SCRIPTS / "fullacceptance.txt").read_text(encoding="utf-8")
    ended = _simulate(script)
    defaults = Config()

    # Non-triviality floor: a simulation that applied nothing would trivially
    # equal the defaults and this test would pass having measured nothing.
    assert ended != defaults or _DELIBERATELY_NOT_RESTORED == {}, (
        "the simulation changed nothing at all — it is not reading the script"
    )

    drifted = {
        f.name: (getattr(defaults, f.name), getattr(ended, f.name))
        for f in dataclasses.fields(Config)
        if getattr(defaults, f.name) != getattr(ended, f.name)
    }
    unexplained = {
        k: v for k, v in drifted.items() if k not in _DELIBERATELY_NOT_RESTORED
    }
    assert not unexplained, (
        "the acceptance run leaves these settings off their shipped default and "
        "section Q does not put them back: "
        + "; ".join(f"{k}: {d!r} -> {e!r}" for k, (d, e) in sorted(unexplained.items()))
        + ". Either restore it in section Q or add it to "
        "_DELIBERATELY_NOT_RESTORED with the reason."
    )
    # And the converse, so the allowlist cannot outlive its subject: every
    # entry must actually still be an exception.
    stale = sorted(set(_DELIBERATELY_NOT_RESTORED) - set(drifted))
    assert not stale, (
        f"_DELIBERATELY_NOT_RESTORED lists settings that no longer drift: {stale}"
    )


def test_the_simulation_expands_goal_presets() -> None:
    """`_simulate` must treat `rip_goal` as the preset it is, not as one field.

    Split out because the end-state sweep above cannot see this: its final goal
    is `fast_verified`, which equals the defaults, so a simulation that ignored
    presets entirely would agree with one that honours them. This asserts on a
    goal whose preset genuinely moves other fields, which is where a stand-in
    that is simpler than the product would show up.
    """
    # Starts off-preset on purpose: `output_format` is moved to mp3 FIRST, so the
    # preset has to write it back for the second assertion below to hold.
    expanded = _simulate("set output_format mp3\nset rip_goal archival")
    assert expanded.rip_goal == "archival"
    # Two fields the preset writes that a field-only `set` would leave alone.
    # (`rerip_offset_variant` was the second until 2026-09-24, when it became the
    # default in every goal, and `recompress_flac_after_rip` until 2026-10-07,
    # when the setting was removed; neither can tell the two apart any more.)
    assert expanded.secure_rerip_dynamic is False
    assert expanded.output_format == "flac"
    # Floor: prove those are not what a preset-blind replay would give, or the
    # assertions above would pass against a simulation that applied nothing.
    fresh = Config()
    assert fresh.secure_rerip_dynamic is True
    assert _simulate("set output_format mp3").output_format == "mp3"


# --- the baseline: every user setting set or kept --------------------------


#: Baseline values that are deliberately NOT the shipped default, with the reason.
_BASELINE_NOT_DEFAULT: dict[str, str] = {
    "debug_logging": "the run logs verbosely so a 4am defect is diagnosable",
}


def _baseline() -> tuple[dict[str, str], list[str], list[str]]:
    """``(set values, kept fields, lines)`` from the script's preamble.

    The preamble is everything before section A: it runs in every size, so a
    baseline anywhere else would not be a baseline for every run.
    """
    lines = (
        (RIG_SCRIPTS / "fullacceptance.txt").read_text(encoding="utf-8").splitlines()
    )
    end = next(i for i, raw in enumerate(lines) if raw.startswith("log --- A. "))
    preamble = lines[:end]
    sets: dict[str, str] = {}
    kept: list[str] = []
    for raw in preamble:
        parts = raw.strip().split(maxsplit=2)
        if len(parts) == 3 and parts[0] == "set":
            # The script's own reading of the value, so `set x ""` is the empty
            # text the runner writes (TASKS R216's `extra_output_formats`), not
            # two quote marks.
            from platterpus.uiscript.script import _tokenise

            tokens, _problem = _tokenise(parts[2])
            sets[parts[1]] = " ".join(tokens)
        elif len(parts) == 2 and parts[0] == "keep":
            kept.append(parts[1])
    return sets, kept, preamble


def test_the_baseline_sets_or_keeps_every_user_setting() -> None:
    """A setting added tomorrow must be decided here, not borrowed from the operator.

    Derived from the dataclass through `user_setting_names`, the same list the
    rip report and the Settings dialog use, so this cannot drift from what a
    user can actually set.
    """
    from platterpus.user_settings import user_setting_names

    sets, kept, _lines = _baseline()
    names = set(user_setting_names())
    assert len(names) >= 30, "floor: the user-setting list has collapsed"
    both = sorted(set(sets) & set(kept))
    assert not both, f"set AND kept, so neither is the decision: {both}"
    missing = sorted(names - set(sets) - set(kept))
    assert not missing, (
        "the acceptance baseline neither sets nor keeps these user settings, so a "
        f"run would borrow the operator's values: {missing}"
    )
    extra = sorted((set(sets) | set(kept)) - names)
    assert not extra, f"the baseline names settings that are not user settings: {extra}"


def test_every_baseline_value_is_the_shipped_default_unless_named() -> None:
    sets, _kept, _lines = _baseline()
    defaults = Config()
    wrong = {}
    for field, value in sets.items():
        coerced, problem = _coerce_setting(getattr(defaults, field), value)
        assert not problem, f"{field}: {problem}"
        if coerced != getattr(defaults, field) and field not in _BASELINE_NOT_DEFAULT:
            wrong[field] = (value, getattr(defaults, field))
    assert not wrong, f"baseline values that are not the shipped default: {wrong}"
    stale = sorted(
        f
        for f in _BASELINE_NOT_DEFAULT
        if f not in sets
        or _coerce_setting(getattr(defaults, f), sets[f])[0] == getattr(defaults, f)
    )
    assert not stale, (
        f"_BASELINE_NOT_DEFAULT lists fields that no longer differ: {stale}"
    )


def test_every_kept_setting_says_why_on_the_line_above() -> None:
    """A `keep` is a decision, and a decision nobody wrote down is a gap."""
    _sets, kept, lines = _baseline()
    assert kept, "floor: the baseline keeps nothing, so this test measured nothing"
    for index, raw in enumerate(lines):
        if not raw.strip().startswith("keep "):
            continue
        above = index - 1
        while above >= 0 and lines[above].strip().startswith("keep "):
            above -= 1
        assert above >= 0 and lines[above].strip().startswith("#"), (
            f"`{raw.strip()}` has no reason written above it"
        )


# --- every rip runs on the shipped retry ceiling ------------------------------


def _acceptance_lines() -> list[str]:
    return (RIG_SCRIPTS / "fullacceptance.txt").read_text(encoding="utf-8").splitlines()


#: Sections whose rip runs OFF the shipped retry ceiling on purpose, with the
#: reason. A ratchet: it may shrink, never grow, and the converse in the test
#: below holds every entry to a section that still does it.
_OFF_CEILING_ON_PURPOSE: dict[str, str] = {
    "J2": (
        "the permutations section: its subject is a rip with no `-r` (Max "
        "retries 0), the path no other rip takes. It turns the secure re-read "
        "off as well, so there is no `-Z` for the ceiling to starve, and it puts "
        "both back before K1"
    ),
}


def test_every_acceptance_rip_runs_on_the_shipped_retry_ceiling() -> None:
    """**The 2026-09-28 Full run's secure re-reads all ran at `-r 3 -Z 2`.**

    Section B set `max_retries 3` to prove the validator round-trips it, and left
    it there until section Q, so every rip in between — F and N, the two
    whole-disc accuracy sections, and their automatic re-reads — ran with a
    ceiling of three whole-track reads for a `-Z 2` that needs three identical
    ones: no room for a single read that disagrees (cyanrip@faec4a8:
    src/cyanrip_main.c:997-1012). The shipped default is 5.

    Replayed rather than read: the script is simulated up to each `rip` step and
    the ceiling that rip would run on is checked, so a `set` added anywhere above
    a rip is seen. Two properties per rip: `max_retries` is the shipped default,
    and whatever secure re-read it runs leaves room for at least one read that
    disagrees (the property the first one exists to protect).
    """
    from platterpus.cyanrip_cli import retries_flag_value, whole_track_reads_allowed

    lines = _acceptance_lines()
    shipped = Config()
    sites: list[int] = []
    offenders: list[str] = []
    off_ceiling: set[str] = set()
    section = ""
    for index, raw in enumerate(lines):
        header = re.match(r"^log --- ([A-Z][0-9]*)\.\s", raw)
        if header:
            section = header.group(1)
            continue
        parts = raw.split()
        if not parts or parts[0] != "rip":
            continue
        sites.append(index + 1)
        state = _simulate("\n".join(lines[:index]))
        if state.max_retries != shipped.max_retries:
            off_ceiling.add(section)
            if section not in _OFF_CEILING_ON_PURPOSE:
                offenders.append(
                    f"L{index + 1}: rips at max_retries {state.max_retries}, not "
                    f"the shipped {shipped.max_retries}"
                )
        matches = state.secure_rerip_matches
        if matches > 0:
            reads = whole_track_reads_allowed(retries_flag_value(state.max_retries))
            if reads < matches + 2:
                offenders.append(
                    f"L{index + 1}: -Z {matches} needs {matches + 1} identical reads "
                    f"and -r allows {reads}, so one bad read fails a track"
                )
    # Floor: the nine rips this file has (F, H, I, J, J2, K1-K3, N). Fewer means
    # the scan stopped finding them, and the check above would pass by not looking.
    assert len(sites) >= 9, f"only {len(sites)} rip step(s) found: {sites}"
    assert not offenders, "\n  ".join(["a rip runs on the wrong ceiling:", *offenders])
    # THE CONVERSE, so an excuse cannot outlive its subject: every exempt section
    # must still rip off the shipped ceiling, or the exemption excuses nothing.
    stale = sorted(set(_OFF_CEILING_ON_PURPOSE) - off_ceiling)
    assert not stale, (
        f"{stale} are excused from the shipped retry ceiling but no longer rip "
        "off it, so the exemption should be deleted"
    )


def test_every_expect_on_a_retry_setting_matches_what_the_script_set() -> None:
    """An `expect` on the retry pair must agree with the replayed state above it.

    Moving section B's restore changed what section C's floor must expect (3 to
    5), and nothing but the rig would have noticed a mismatch. **Scope, stated:**
    the two retry fields only. Every other `expect` is checked by the rig run,
    not here — widening this to all fields is a separate sweep that has not been
    audited, and saying so is better than implying it.
    """
    lines = _acceptance_lines()
    checked = 0
    for index, raw in enumerate(lines):
        parts = raw.split()
        if len(parts) != 3 or parts[0] != "expect":
            continue
        field = parts[1]
        if field not in ("max_retries", "secure_rerip_matches"):
            continue
        state = _simulate("\n".join(lines[:index]))
        assert getattr(state, field) == int(parts[2]), (
            f"L{index + 1}: `{raw.strip()}`, but the script has set {field} to "
            f"{getattr(state, field)} by then"
        )
        checked += 1
    assert checked >= 4, f"floor: only {checked} retry expect(s) found"


#: Flags that a script reaches for to PROBE something, not to rip. cyanrip has no
#: probe-only mode for them: with no other action its default is to rip the whole
#: disc, so a probe step without `-I` starts an unasked-for whole-disc rip after
#: the probe (found 2026-10-19 in `police-rerip.txt`, whose `--cache-probe -N`
#: and `--diagnostics … -N` steps had no `-I`).
_PROBE_FLAGS: frozenset[str] = frozenset({"--cache-probe", "-x", "--diagnostics"})

#: Flags that scope a step to a deliberate rip (a track list, a folder, an offset),
#: which is a rip the script asked for rather than one a probe fell into.
_RIP_SCOPE_FLAGS: frozenset[str] = frozenset({"-l", "-D", "-s"})


def _probe_steps_without_info_only(text: str) -> list[tuple[int, str]]:
    """Every `cyanrip` step that carries a probe flag, rips nothing on purpose,
    and lacks `-I` — the steps that would fall through into a whole-disc rip."""
    from platterpus.uiscript.script import parse

    found: list[tuple[int, str]] = []
    for step in parse(text):
        words = step.source.split()
        if not words or words[0] != "cyanrip":
            continue
        args = set(words[1:])
        if args & _PROBE_FLAGS and not args & _RIP_SCOPE_FLAGS and "-I" not in args:
            found.append((step.line_no, step.source))
    return found


@pytest.mark.parametrize("path", _scripts(), ids=lambda p: p.name)
def test_a_probe_step_never_falls_through_into_a_whole_disc_rip(path: Path) -> None:
    offenders = _probe_steps_without_info_only(path.read_text(encoding="utf-8"))
    assert not offenders, (
        f"{path.name}: these probe steps carry no -I, so cyanrip rips the whole "
        f"disc after probing: {offenders}"
    )


def test_the_probe_sweep_sees_a_probe_with_no_info_flag() -> None:
    """Non-triviality: the sweep refuses the exact shape it was written for and
    passes the two fixed shapes, so it cannot pass by finding nothing."""
    bad = "cyanrip --cache-probe -N\ncyanrip --diagnostics /tmp/d.json -N\n"
    good = "cyanrip --cache-probe -I -N\ncyanrip -N -s 667 -l 1 -D x --diagnostics d\n"
    assert [n for n, _ in _probe_steps_without_info_only(bad)] == [1, 2]
    assert _probe_steps_without_info_only(good) == []


# ==========================================================================
# `quickcheck.txt`: ONE track, overread never on, and short enough to be quick
# ==========================================================================
#
# TASKS R22: a ten-minute check the operator runs before a Full acceptance run.
# Its value is that it is short and safe, so those two properties are asserted
# here rather than left to its header comment. The sweeps above already hold it
# to the language (every verb built, every setting real, every rip asserted
# finished); these hold it to its own promise.

QUICKCHECK: Path = RIG_SCRIPTS / "quickcheck.txt"

#: The reference disc's filed rip report, committed text (Critical rule #8): it
#: carries each track's sector span and whether AccurateRip confirmed it.
_REFERENCE_REPORT: Path = (
    Path(__file__).resolve().parents[1]
    / "output_reference"
    / "cyanrip_fork_flac"
    / "cyanrip_fork_police_classics.platterpus.json"
)


def _quickcheck_steps() -> list[uiscript.Step]:
    steps = uiscript.parse(QUICKCHECK.read_text(encoding="utf-8"))
    assert steps, "quickcheck.txt parsed to no steps"
    assert all(not s.error for s in steps)
    return steps


def test_the_quick_check_rips_exactly_one_track_and_never_turns_overread_on() -> None:
    """One `rip`, of one track, with overread set off, read back off, and
    graded off in the argv the rip actually spawned."""
    from platterpus.uiscript.script_values import parse_track_spec

    steps = _quickcheck_steps()
    rips = [i for i, s in enumerate(steps) if s.verb == "rip"]
    assert len(rips) == 1, f"quickcheck must rip once, found {len(rips)} rip steps"
    rip = rips[0]

    # The selection in force at the rip is ONE track (the last select-tracks
    # before it), and nothing anywhere selects the whole disc.
    selections = [s for s in steps[:rip] if s.verb == "select-tracks"]
    assert selections, "no select-tracks before the rip, so it would rip every track"
    numbers, problem = parse_track_spec(selections[-1].args[0])
    assert not problem and len(numbers) == 1, selections[-1].source
    assert not any(
        s.verb == "select-tracks" and s.args[0].lower() == "all" for s in steps
    )
    # The floor for that selection: enough tracks are loaded for it to exist.
    assert any(
        s.verb == "expect-tracks"
        and s.args[0].endswith("+")
        and int(s.args[0].rstrip("+")) >= numbers[0]
        for s in steps[:rip]
    )

    # Overread: never set on, set off and read back before the rip, and the
    # spawned argv graded for `-O` absent and `-l` present after it.
    settings = [
        (s.args[0], " ".join(s.args[1:]).lower())
        for s in steps
        if s.verb in ("set", "expect") and s.args
    ]
    assert ("force_overread", "on") not in settings
    before = [
        (s.verb, s.args[0], " ".join(s.args[1:]).lower())
        for s in steps[:rip]
        if s.verb in ("set", "expect") and s.args
    ]
    assert ("set", "force_overread", "off") in before
    assert ("expect", "force_overread", "off") in before
    after = [tuple(s.args) for s in steps[rip:] if s.verb == "expect-rip-argv"]
    assert ("without", "-O") in after
    assert ("with", "-l") in after
    assert not any(s.verb == "cyanrip" and "-O" in s.args for s in steps)


def test_the_quick_check_grades_its_rip_as_the_acceptance_run_does() -> None:
    """The ripper check comes first, then the one rip and every grade a
    partial acceptance rip carries (CTDB `partial`: one track is not a disc)."""
    steps = _quickcheck_steps()
    verbs_in_order = [s.verb for s in steps]
    rip = verbs_in_order.index("rip")
    version = next(
        i
        for i, s in enumerate(steps)
        if s.verb == "cyanrip" and tuple(s.args) == ("--version",)
    )
    assert version < rip
    assert steps[version + 1].verb == "expect-exit"
    assert tuple(steps[version + 1].args) == ("0",)
    # Every precondition stops the run before the rip, never after it.
    assert verbs_in_order[:rip].count("abort-if-failed") >= 3
    assert "abort-if-failed" not in verbs_in_order[rip:]
    for needed in ("set-drive-offset", "rescan", "pick-release", "expect-identified"):
        assert needed in verbs_in_order[:rip], needed
    graded = verbs_in_order[rip:]
    for needed in (
        "wait-for-rip",
        "expect-rip-complete",
        "expect-verification",
        "expect-album-audit",
        "expect-accuraterip",
        "expect-tags",
        "expect-cover-art",
    ):
        assert needed in graded, needed
    assert any(
        s.verb == "expect-ctdb" and tuple(s.args) == ("partial",) for s in steps[rip:]
    )


def test_the_quick_check_is_quick_on_the_reference_disc() -> None:
    """**Derived, not asserted from the header**: the run estimate the app
    itself makes, over the reference disc's own track lengths, at the rig
    drive's measured speed. The expected run (AccurateRip confirms the track,
    as it did on the filed reference rip) is under ten minutes, and the rip's
    wait covers the worst case, every re-read up to the retry ceiling."""
    import json

    from platterpus import read_rate
    from platterpus.uiscript import run_estimate
    from platterpus.uiscript.runner import MAX_WAIT_S, TICK_MS

    report = json.loads(_REFERENCE_REPORT.read_text(encoding="utf-8"))
    tracks = {t["number"]: t for t in report["tracks"]}
    assert len(tracks) >= 10, "floor: the reference report lost its tracks"
    lengths = {
        n: (t["end_sector"] - t["start_sector"] + 1) / 75 for n, t in tracks.items()
    }

    steps = _quickcheck_steps()
    [chosen] = [s for s in steps if s.verb == "select-tracks"]
    track = int(chosen.args[0])
    # Neither edge of the disc, and a track the reference rip saw confirmed.
    assert 1 < track < max(tracks), "the quick check's track touches a disc edge"
    assert tracks[track]["accuraterip_verified"] is True

    rate = read_rate.seed_for("PIONEER BD-RW BDR-209D")
    assert rate is not None
    estimate = run_estimate.estimate_run(
        steps,
        run_size="full",
        config=Config(),
        track_lengths=lengths,
        rate=rate,
        tick_s=TICK_MS / 1000,
        wait_cap_s=MAX_WAIT_S,
    )
    assert estimate.rips == 1 and estimate.rips_estimated == 1
    # Non-triviality: a rip of the chosen track was actually costed.
    assert rate.multiple is not None
    assert estimate.rips_low_s >= lengths[track] * rate.multiple
    assert estimate.rips_low_s + 60 <= 600, (
        f"the rip alone is estimated at {estimate.rips_low_s:.0f}s; with a minute "
        "for the disc lookup and the checks that is no longer a ten-minute check"
    )
    [wait] = [s for s in steps if s.verb == "wait-for-rip"]
    assert estimate.rips_high_s <= float(wait.args[0]), (
        f"worst case {estimate.rips_high_s:.0f}s exceeds wait-for-rip {wait.args[0]}s"
    )


def test_the_four_new_format_sections_are_in_the_full_runs_estimate() -> None:
    """K5 to K9 (TASKS R217; K9, AAC, TASKS R318) are priced in the run estimate the Run tests list,
    the console and the header's figure come from, each a rip of its own: a
    section the estimate left at nothing would make every stated length short."""
    from platterpus import read_rate
    from platterpus.uiscript import run_estimate, run_lengths

    text = (RIG_SCRIPTS / "fullacceptance.txt").read_text(encoding="utf-8")
    rate = read_rate.seed_for(read_rate.RIG_MODEL)
    est = run_lengths.estimate_text(text, "full", rate)
    priced = {s.name: s.seconds for s in est.sections}
    for letter in ("K5", "K6", "K7", "K8", "K9"):
        assert priced.get(letter, 0.0) > 60.0, (letter, priced.get(letter))
    low, high = run_estimate.figure_range(est)
    without = sum(priced[k] for k in ("K5", "K6", "K7", "K8", "K9"))
    # Each is a one-track rip of about 70 s at today's speed.
    assert without > 5 * 60 and low > without, (low, high, without)
