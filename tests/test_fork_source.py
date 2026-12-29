"""The wizard's plan for installing the pinned Platterpus fork of cyanrip.

The commands cannot be executed here — there is no Distrobox, no container, and
no compiler for a foreign source tree in CI — so what is testable is the *plan*:
its order, its shape, the safety of how values reach the shell, and the fact that
the pin the code builds is the pin the handshake record says was verified.

That last one is the point of this file. A pin that lives only in a constant
drifts from the round that approved it, and "which commit is my ripper" then has
two answers. So the constant is checked against the committed handshake
document — reading the artifact, not remembering it.
"""

from __future__ import annotations

import importlib.util
import re
import shlex
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from conftest import ROUND_STATES, supply_round_state

from platterpus.deps import fork_source
from platterpus.deps.host_setup import DEFAULT_CONTAINER


def _handshake() -> ModuleType:
    """Load `scripts/handshake.py`, which owns the handshake file ordering.

    Imported rather than re-implemented: `sort_key` is the single definition of "which
    handshake file is newer", and this file used to carry the third copy of it.
    """
    script = Path(__file__).resolve().parents[1] / "scripts" / "handshake.py"
    spec = importlib.util.spec_from_file_location("handshake_ordering", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


REPO_ROOT = Path(__file__).resolve().parents[1]
CONTAINER = DEFAULT_CONTAINER


# --- provenance: the pin matches the record ---------------------------------


#: A sent GO of ours whose HEADER named the wrong pin: file -> (what it declares,
#: the build its GO approves). A sent lap is never edited, so the record is
#: corrected here, where it is read, and only while three things hold
#: (:func:`_verification_text`): its bytes are the sent ones
#: (`test_sent_laps_are_immutable.py`), its own text approves the build, and the
#: peer's closing lap DECLARES that build. **No second entry**: `--announce` now
#: refuses a GO whose header names another pin (`closing_pin_problem`, TASKS R412).
_MISDECLARED_CLOSING_PINS: dict[str, tuple[str, str]] = {
    # Its header was carried over from lap 10; its S17 to S19 approve `.39` at
    # `b01dfff`, and the fork's lap 13 declares `HANDSHAKE-PIN: b01dfff` and says
    # `FORK_PIN` moves to it on the close (its HANDSHAKE-PIN-POLICY).
    "round-46-lap-12.md": ("6366c07", "b01dfff"),
}


def _verification_text(path: Path) -> str:
    """A lap of ours as read for the pin it approves (see the table above)."""
    text = path.read_text(encoding="utf-8")
    entry = _MISDECLARED_CLOSING_PINS.get(path.name)
    if entry is None:
        return text
    declared, approves = entry
    header = f"HANDSHAKE-PIN: {declared}\n"
    assert text.count(header) == 1, f"{path.name} does not declare {declared}"
    assert re.search(rf"`\.39` at `{approves}`, and `FORK_PIN` moves to it", text), (
        f"{path.name}'s own text does not approve {approves}"
    )
    number = _handshake().sort_key(path)[0]
    peer = _peer_closing_lap(number).read_text(encoding="utf-8")
    assert re.search(rf"^HANDSHAKE-PIN: {approves}$", peer, re.M), (
        f"the peer's closing lap of round {number} does not declare {approves}, so "
        "nothing on their side corrects ours"
    )
    return text.replace(header, f"HANDSHAKE-PIN: {approves}\n")


def test_only_one_closing_lap_misdeclares_its_pin_and_it_is_corrected() -> None:
    """Round 46 lap 12 (TASKS R412). The table is a record of one mistake, not a
    way past the check: it holds one file, and the reading corrects that one."""
    assert set(_MISDECLARED_CLOSING_PINS) == {"round-46-lap-12.md"}
    lap = REPO_ROOT / "docs" / "handshake" / "outbound" / "round-46-lap-12.md"
    assert "HANDSHAKE-PIN: 6366c07\n" in lap.read_text(encoding="utf-8")
    assert "HANDSHAKE-PIN: b01dfff\n" in _verification_text(lap)


def test_the_pin_is_the_one_the_newest_closed_handshake_round_verified() -> None:
    """Read the artifact, do not trust the memory of it.

    ``docs/handshake/verified/round-N.md`` is our own GO for a specific commit.
    If the constant and the document disagree, one of them is wrong and the
    disagreement IS the bug report — exactly the reasoning the fork and we agreed
    on for two independent expressions of one contract.

    **This test was passing for the wrong reason and lap 35 exposed it**
    (2026-08-06). Its name says *the newest CLOSED round*; its body used to take
    the last element of a sort keyed on ``int(round)`` alone. Every
    ``round-07-lap-NN.md`` file therefore shares one key, Python's sort is stable,
    and the tie was broken by **directory iteration order** — so "the newest
    verification" was whichever round-7 lap the filesystem happened to yield last.
    It named ``2f950c8`` by luck for eight laps, and adding a ninth changed the
    answer. `docs/testing.md` §5.aa: a gate whose subject is chosen by chance is
    not a gate.

    Two fixes, and the second is the substantive one:

    * order with the **shared** :func:`sort_key` — `(round, lap, stem)`, total by
      construction, the single definition of "newer" both projects agreed on;
    * ask the question the name asks. ``FORK_PIN`` is the *production* pin, which
      is approved by a **closed** round. The newest file overall is a lap of the
      round currently OPEN, and an open round's laps are not approvals — that is
      the whole point of the bilateral-GO rule. The test-pin half is a separate
      check (:func:`test_the_wizard_target_is_named_in_the_handshake_record`), and
      conflating them is what let an open round's file stand in for an approval.
    """
    handshake = _handshake()
    # **`outbound/` AS WELL AS `verified/`, because our closing GO does not always
    # live in the latter.** Round 14 closed with lap 18, an ordinary outbound lap
    # carrying `HANDSHAKE-VERDICT: GO` — and once SENT its bytes were frozen (the
    # fork's lap 19 digest covers them), so it could not be moved into `verified/`,
    # whose files must additionally open with a bolded `**GO on <pin>` line.
    # `handshake.py --status` already reads our verdict correctly from `outbound/`;
    # only this check looked at one directory, so two surfaces answered "is round
    # 14 verified by us?" differently. One question, one population.
    root = REPO_ROOT / "docs" / "handshake"
    verified = sorted(
        [
            path
            for directory in ("verified", "outbound")
            for path in (root / directory).glob("round-*.md")
        ],
        key=handshake.sort_key,
    )
    assert verified, "no verification files — cannot check the pin against the record"

    # Which rounds are CLOSED, read off the tooling rather than re-derived here.
    closed_rounds = {
        int(match.group(1))
        for line in handshake.round_status()
        if (match := re.match(r"round-(\d+):.*-> CLOSED", line))
    }
    assert closed_rounds, (
        "no closed handshake round — the production pin cannot have been approved"
    )
    newest_closed = max(closed_rounds)
    candidates = [
        path for path in verified if handshake.sort_key(path)[0] == newest_closed
    ]
    assert candidates, (
        f"round {newest_closed} reports CLOSED but has no verification file"
    )
    newest = candidates[-1]
    text = _verification_text(newest)

    # **THE DECLARED FIELD, NOT A SUBSTRING**, and the difference is not academic.
    # This read `FORK_PIN in text` — a bare substring — so any mention anywhere in
    # a 19 KB prose file satisfied it. Round 14's verification discusses `ddf7ac3`
    # at length *precisely because it was the wrong value*: it had stood in our
    # `HANDSHAKE-OUR-PIN` for nine laps and §2 is the correction. So the check
    # passed on the strength of the defect it should have caught, while the round
    # actually approved `d9c058c`.
    #
    # Exactly `CLAUDE.md`'s *"can it be satisfied by the wrong thing?"* — the same
    # shape as the handshake gate whose §I was satisfied by the sentence *"I wrote,
    # of your continuation-line sweep:"*. Where a check matches on a label, make it
    # require the subject; only the pair is a check.
    declared = re.search(r"^HANDSHAKE-PIN:\s*([0-9a-f]{7,40})\b", text, re.M)
    assert declared is not None, (
        f"{newest.name} — the newest CLOSED round's verification — declares no "
        "HANDSHAKE-PIN, so there is nothing to hold the production pin to"
    )
    approved = declared.group(1)
    matches = approved.startswith(
        fork_source.FORK_PIN
    ) or fork_source.FORK_PIN.startswith(approved)

    # **THE ROLL WAITS FOR A RELEASE, AND THE WAIT IS DERIVED, NOT ALLOWLISTED.**
    #
    # Round 16 closed approving `a9aedf0`, which the fork has never published. The
    # obligation this test states is real and the roll is genuinely blocked: the
    # in-app ripper offer computes what it can install from the fork's RELEASE
    # MANIFEST, so pointing `FORK_PIN` at an unpublished commit would leave the
    # setup path proposing a build it cannot obtain — `CLAUDE.md`'s *what is this
    # surface's population, and is the answer I need inside it?*, which this
    # project has already paid for once.
    #
    # So the condition is the manifest's own answer, and it is NOT an exemption:
    # the moment the approved build is published this branch stops applying and the
    # strict assertion below fires. A named-file allowlist would have to be
    # remembered and would go stale silently; `release_seq_for_commit` cannot.
    approved_is_published = fork_source.release_seq_for_commit(approved) is not None
    if not matches and not approved_is_published:
        # The waiting branch still asserts two things, because a branch that
        # asserts nothing is the hole this whole test exists to refuse.
        assert fork_source.release_seq_for_commit(fork_source.FORK_PIN) is not None, (
            f"FORK_PIN is {fork_source.FORK_PIN!r}, which the fork has not "
            "published either. While the approved build is unreleased the "
            "production pin must at least remain one a user can actually install."
        )
        approved_anywhere = {
            m.group(1)
            for path in verified
            if handshake.sort_key(path)[0] in closed_rounds
            for m in re.finditer(
                r"^HANDSHAKE-PIN:\s*([0-9a-f]{7,40})\b",
                path.read_text(encoding="utf-8"),
                re.M,
            )
        }
        assert any(
            fork_source.FORK_PIN.startswith(pin) or pin.startswith(fork_source.FORK_PIN)
            for pin in approved_anywhere
        ), (
            f"FORK_PIN is {fork_source.FORK_PIN!r}, which no CLOSED round has ever "
            f"declared. Waiting for {approved} to be released does not licence "
            "pointing the wizard at an unapproved build."
        )
        return

    assert matches, (
        f"{newest.name} declares HANDSHAKE-PIN: {approved}, but "
        f"FORK_PIN is {fork_source.FORK_PIN!r} — and {approved} IS published "
        f"(release {fork_source.release_seq_for_commit(approved)}), so nothing is "
        "blocking the roll. A CLOSED round approves the pin it DECLARES. Rolling "
        "it forward is the post-close step; do not relax this check."
    )


def _newest_closed_round_verification() -> tuple[int, Path]:
    """``(round number, verification file)`` for the newest CLOSED round, naming the pin.

    Shared by the pin check's siblings below. Picks the **last** lap of that round
    that mentions :data:`fork_source.FORK_PIN`, because a round can be re-declared
    across laps — round 7 named ``422d12a`` in lap 40 and corrected it to ``ddf7ac3``
    in lap 41, and the correction is the one that describes what we install.
    """
    handshake = _handshake()
    # **`outbound/` AS WELL AS `verified/`, because our closing GO does not always
    # live in the latter.** Round 14 closed with lap 18, an ordinary outbound lap
    # carrying `HANDSHAKE-VERDICT: GO` — and once SENT its bytes were frozen (the
    # fork's lap 19 digest covers them), so it could not be moved into `verified/`,
    # whose files must additionally open with a bolded `**GO on <pin>` line.
    # `handshake.py --status` already reads our verdict correctly from `outbound/`;
    # only this check looked at one directory, so two surfaces answered "is round
    # 14 verified by us?" differently. One question, one population.
    root = REPO_ROOT / "docs" / "handshake"
    verified = sorted(
        [
            path
            for directory in ("verified", "outbound")
            for path in (root / directory).glob("round-*.md")
        ],
        key=handshake.sort_key,
    )
    closed_rounds = {
        int(match.group(1))
        for line in handshake.round_status()
        if (match := re.match(r"round-(\d+):.*-> CLOSED", line))
    }
    assert closed_rounds, "no closed handshake round"

    # THE ROUND THAT APPROVED THE PIN WE INSTALL — not simply the newest closed one.
    #
    # **Those coincided until round 9 closed, and the difference has release
    # consequences.** Round 9 approved `b56f936`, which is **not a numbered fork
    # release**: the fork's round-9 lap 11 §F says its logs still read *"NOT a
    # released build"* and that the line *"moves when `release-manifest.json` names a
    # commit, and not before"*. `FORK_RELEASE_SEQ_BY_PIN` has no sequence for it, and
    # `fork_source` records at length why installing such a build is the worse error:
    # every archival log it writes would carry that sentence.
    #
    # So `FORK_PIN` legitimately stays at `ddf7ac3` — round **8**'s approved release —
    # while round 9 is the newest closed round. Keying on recency made the constants
    # demand a pin we must not install; keying on the pin asks the question that
    # actually matters: *which closed round approved the build we ship?*
    #
    # This is the same shape as round 7 vs `ddf7ac3` already documented in
    # `fork_source`: an approval and an installable release are different commits, and
    # the gap between them is normal rather than exceptional.
    # **BILATERAL, because "approved" means both sides declared it.** §5's whole point.
    #
    # Round 10 exposed why one side is not enough: our lap 2 declared
    # `HANDSHAKE-PIN: ddf7ac3` — the pin we *install* — while the fork's lap 1 used the
    # same field for `b809cfc`, the pin under *review*. **Two meanings of one field
    # across the seam inside one round.** Keying on our side alone made round 10 look
    # like the round that approved `ddf7ac3`, and it approved `56413d2`; a rip report
    # would have credited the wrong round for the build it installs, which is the exact
    # failure this test exists to catch.
    #
    # Requiring the pin in a lap of OURS *and* a lap of THEIRS is the property that
    # actually matters and cannot be satisfied by one side's bookkeeping. Round 8
    # qualifies (our lap 18 and their lap 17 both declare `ddf7ac3`); round 10 does not.
    inbound_dir = REPO_ROOT / "docs" / "handshake" / "inbound"
    theirs_by_round: dict[int, list[Path]] = {}
    for path in sorted(inbound_dir.glob("round-*.md")):
        if _declares_pin(path.read_text(encoding="utf-8"), fork_source.FORK_PIN):
            theirs_by_round.setdefault(handshake.sort_key(path)[0], []).append(path)

    by_round: dict[int, list[Path]] = {}
    for path in verified:
        number = handshake.sort_key(path)[0]
        if (
            number in closed_rounds
            and number in theirs_by_round
            and _declares_pin(_verification_text(path), fork_source.FORK_PIN)
        ):
            by_round.setdefault(number, []).append(path)
    assert by_round, (
        f"no CLOSED round has a verification file DECLARING pin "
        f"{fork_source.FORK_PIN!r} in HANDSHAKE-PIN or HANDSHAKE-RELEASE. Closed "
        f"rounds: {sorted(closed_rounds)}. Either the pin moved without a round "
        "approving it, or a round's verification does not name the pin it approved."
    )
    approving = max(by_round)
    # A floor, so this cannot silently pick an ancient round while a newer closed one
    # approved the same pin and was skipped for an unrelated reason.
    assert approving <= max(closed_rounds), (approving, sorted(closed_rounds))
    return approving, by_round[approving][-1]


#: Wire fields in which naming the pin is a **declaration about** it, rather than a
#: mention of it. `HANDSHAKE-RELEASE` counts because round 7 lap 41 used it for
#: exactly the case it exists for: the same approved C source at a new release
#: commit, with `HANDSHAKE-PIN` deliberately left where it was.
_PIN_DECLARING_FIELDS: tuple[str, ...] = ("HANDSHAKE-PIN", "HANDSHAKE-RELEASE")


def _declares_pin(text: str, pin: str) -> bool:
    """Does this lap **declare** ``pin``, or merely contain the string?

    **The old check was `pin in text`, and that is the "satisfied by the wrong
    thing" shape** this project keeps finding: a label matched without its subject.
    Round 7's lap 41 declares `HANDSHAKE-PIN: 104f6d4` and contains `ddf7ac3` four
    times — in a build tag (`platterpus-fork-gddf7ac3`), in `HANDSHAKE-RELEASE`, and
    twice in prose about a `git diff`. Three of those four are not declarations, and
    a bare substring test cannot tell them apart.

    It happened to select the right file, because lap 41's `HANDSHAKE-RELEASE` **is**
    a real declaration. But it would equally have selected a lap that merely argued
    *against* the pin, or one whose only occurrence was inside another build's tag —
    and then `APPROVED_BY_ROUND` and the app version would have been read out of a
    file that declares nothing about the pin we install. Every rip report and every
    EAC-compatible log carries those two values.

    So: the pin must be the **value of a pin-declaring field**, matched whole. A
    build tag like `platterpus-fork-gddf7ac3` is excluded because the value is not
    the pin, it merely ends with it.
    """
    stripped = re.sub(r"^```.*?^```", "", text, flags=re.MULTILINE | re.DOTALL)
    for field in _PIN_DECLARING_FIELDS:
        for match in re.finditer(
            rf"^{re.escape(field)}:[ \t]*(?P<value>.*)$", stripped, re.MULTILINE
        ):
            # First whitespace-delimited token, so `ddf7ac3 — supersedes ...` counts
            # and `cyanrip 0.9.4 (platterpus-fork-gddf7ac3)` does not.
            head = match.group("value").strip().split()
            if head and head[0].strip("`") == pin:
                return True
    return False


def _peer_closing_lap(round_number: int) -> Path:
    """The inbound lap that closed ``round_number`` — their newest declaring GO.

    Separate from :func:`_newest_closed_round_verification`, which finds *our* side.
    A close is bilateral, and the two halves answer different questions: ours says
    which pin we install, theirs says which build of ours they approved.
    """
    handshake = _handshake()
    inbound = sorted(
        (REPO_ROOT / "docs" / "handshake" / "inbound").glob(
            f"round-{round_number:02d}-lap-*.md"
        ),
        key=handshake.sort_key,
    )
    go = [
        path
        for path in inbound
        if re.search(
            r"^HANDSHAKE-VERDICT:\s*GO\b", path.read_text(encoding="utf-8"), re.M
        )
    ]
    assert go, (
        f"round {round_number} is reported CLOSED but no inbound lap declares GO — "
        "the close and the record disagree"
    )
    return go[-1]


def test_the_approval_round_and_app_version_match_the_record() -> None:
    """``handshake_approval``'s two constants, derived from the record like the pin.

    **This is a regression test for a defect that shipped in two releases**
    (2026-08-07). ``FORK_PIN`` moved to the round-7 release when round 7 closed, and
    the test above confirmed it against the record — while ``APPROVED_BY_ROUND`` and
    ``APPROVED_FOR_PLATTERPUS_VERSION``, one import away, stayed at ``6`` and
    ``"0.6.3"``. So v0.6.4 and v0.6.5 stamped *"handshake round 6 approved, for
    Platterpus 0.6.3"* into every rip report and every EAC-compatible log, about a
    pin that round **7** approved — round 6 approved a different commit entirely.

    **Why the existing tests could not see it.** They asserted
    ``str(APPROVED_BY_ROUND) in approval.detail`` — that the number we print is the
    number we hold. That passes for *every* value, including a wrong one: a list
    checked against itself is consistent, not verified (`CLAUDE.md`). The fix is to
    check against the artifact, which is what the pin beside it already did.

    Both values are read out of the newest closed round's own verification file, so
    the round number, the app version and the pin move together or this fails.
    """
    import platterpus.handshake_approval as ha

    newest_closed, verification = _newest_closed_round_verification()

    assert ha.APPROVED_BY_ROUND == newest_closed, (
        f"handshake_approval.APPROVED_BY_ROUND is {ha.APPROVED_BY_ROUND} but the "
        f"newest CLOSED round is {newest_closed} ({verification.name}). Every rip "
        f"report would credit the wrong round for approving pin {fork_source.FORK_PIN}."
    )

    # THE APP VERSION COMES FROM THE PEER'S CLOSING LAP, NOT FROM OUR NEWEST ONE.
    #
    # **An approval is what the other side granted, so it is read from them.** This
    # used to take `HANDSHAKE-APP-VERSION` off the last lap of ours that mentions
    # the pin, on the reasoning that a round can re-declare a pin across laps and
    # the correction is the one that counts (round 7's lap 40 → 41). Sound for a lap
    # that re-declares; wrong for a lap written *after* the close.
    #
    # Round 15 lap 15 is exactly that: a post-close disclosure lap that asks nothing,
    # re-declares nothing, and — correctly — carries the app version doing the
    # writing, `0.6.40`. Under the old key it became "the version round 15 approved",
    # which would have stamped *"approved for Platterpus 0.6.40"* into every rip
    # report and EAC-compatible log for a pairing whose evidence is an eight-rip
    # bundle produced by **0.6.37**. Same shape as the 2026-08-07 defect this test
    # exists for: a constant naming a pairing no evidence covers.
    #
    # The peer's closing lap cannot drift that way — `HANDSHAKE-PEER-VERSION` is
    # them attesting which build of ours they approved, and nothing we write later
    # changes it. **Verified against history, not just adopted:** round 14's closing
    # lap 19 declares `platterpus/0.6.28`, which is the value that constant already
    # held, so this key reproduces the record rather than redefining it.
    closing = _peer_closing_lap(newest_closed)
    header = re.search(
        r"^HANDSHAKE-PEER-VERSION:\s*platterpus[/ ]\s*(?P<version>\S+)",
        closing.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert header is not None, (
        f"{closing.name} has no HANDSHAKE-PEER-VERSION line — the protocol requires "
        "one, so the app version this pin was approved for is not derivable"
    )
    declared = header.group("version")
    assert ha.APPROVED_FOR_PLATTERPUS_VERSION == declared, (
        f"handshake_approval.APPROVED_FOR_PLATTERPUS_VERSION is "
        f"{ha.APPROVED_FOR_PLATTERPUS_VERSION!r} but {closing.name} — the peer's "
        f"closing lap for round {newest_closed}, which approved pin "
        f"{fork_source.FORK_PIN} — declares {declared!r}. That field is THEIR "
        "attestation of which build of ours they approved; a lap of ours written "
        "after the close does not change it."
    )


def test_the_approval_constants_check_is_not_vacuous() -> None:
    """The floor for the test above: it must be comparing to something real.

    A check that reads a file and finds nothing passes just as quietly as one that
    finds agreement. Assert the subject exists and is non-trivial — a closed round
    numbered at least 1, a file that actually names the pin, and a declared app
    version that looks like a version rather than an empty match.
    """
    newest_closed, verification = _newest_closed_round_verification()
    assert newest_closed >= 1
    text = verification.read_text(encoding="utf-8")
    assert fork_source.FORK_PIN in text
    header = re.search(
        r"^HANDSHAKE-APP-VERSION:\s*platterpus\s+(?P<version>\d+\.\d+\S*)",
        text,
        re.MULTILINE,
    )
    assert header is not None, (
        f"{verification.name} declares no parseable app version — the sibling test "
        f"would then be asserting against whatever the regex happened to catch"
    )


def test_the_pin_check_reads_a_closed_round_not_whatever_sorts_last() -> None:
    """The non-triviality floor for the test above.

    Without this, the check could quietly go back to "the newest file of any
    round" and still pass, because today the two happen to agree often enough.
    Assert the *subject* explicitly: the round it examines must be CLOSED, and it
    must not be the round that is currently open.
    """
    handshake = _handshake()
    statuses = handshake.round_status()
    closed = {
        int(m.group(1))
        for line in statuses
        if (m := re.match(r"round-(\d+):.*CLOSED", line))
    }
    open_rounds = {
        int(m.group(1))
        for line in statuses
        if (m := re.match(r"round-(\d+):.*-> OPEN", line))
    }
    assert closed, "expected at least one closed round"
    assert max(closed) not in open_rounds
    # And the constants are two different things, deliberately: the production pin
    # is what a release installs, the test pin is what an open round nominates.
    # If they were ever equal, a round could approve itself.
    assert fork_source.FORK_PIN != fork_source.FORK_TEST_PIN


def test_the_expected_build_tag_is_derived_not_typed() -> None:
    """cyanrip prints ``(<PROJECT_FORK_ID>-g<short sha>)``. Deriving the expected
    tag from the branch and pin means bumping the pin cannot leave a stale
    literal behind that silently accepts the wrong binary."""
    assert fork_source.FORK_EXPECTED_BUILD_TAG == (
        f"{fork_source.FORK_BRANCH}-g{fork_source.FORK_PIN}"
    )


def test_build_and_verify_cannot_be_given_different_builds() -> None:
    """The property the ``ForkTarget`` seam exists for.

    Before it, the build step read ``FORK_PIN`` and the verify step read
    ``FORK_EXPECTED_BUILD_TAG`` — two module constants that agreed only because one
    derived from the other. With two installable builds (a production pin and a
    mid-round test pin) "build X, assert it printed Y" became two independent edits,
    and getting one wrong installs one binary while checking for another.

    Asserted over BOTH targets, not just the current default: a check that only
    exercises the value in force cannot fail when the *other* one is wrong.
    """
    for target in (fork_source.PRODUCTION_TARGET, fork_source.TEST_TARGET):
        commands = fork_source.fork_build_commands(CONTAINER, target)
        build_argv, verify_argv = commands[1], commands[-1]
        assert target.pin in build_argv, f"{target.pin} is not what gets built"
        assert target.build_tag in verify_argv, (
            f"the verify does not check for {target.build_tag} — the build and the "
            f"check are looking at different binaries"
        )
        # And the pair really is distinguishable, so this cannot pass vacuously by
        # both targets happening to be the same commit.
    assert fork_source.PRODUCTION_TARGET.pin != fork_source.TEST_TARGET.pin, (
        "the two targets are the same commit, so the test above proves nothing"
    )


def test_the_wizard_target_is_named_in_the_handshake_record() -> None:
    """Whatever the wizard installs must be a build the record actually names.

    The production pin is checked against the newest *verified* round (above). A
    **test** pin is nominated by the fork, so it is checked against the newest
    *inbound* round — and that check is the thing that catches a stale one. This
    round's test pin moved twice, each time retiring a build the previous lap told
    us to install; `f750890` in particular could hang an `-x` probe with no
    diagnostic at all, which is precisely the failure the hardware session exists
    to observe.
    """
    target = fork_source.WIZARD_TARGET
    if target == fork_source.PRODUCTION_TARGET:
        return  # covered by the verified-round check above
    # `handshake.sort_key`, not a local sort. This test had its own `(round, name)`
    # key and it was the THIRD copy of that ordering in the repo; all three broke when
    # the naming migration mixed `round-7.md` with `round-07-lap-16.md`, because
    # lexically `"round-07-lap-16" < "round-7"`. This one then read the fork's lap-1
    # file as the newest round and reported the test pin as unnamed.
    inbound = sorted(
        (REPO_ROOT / "docs" / "handshake" / "inbound").glob("round-*.md"),
        key=_handshake().sort_key,
    )
    assert inbound, "no inbound files — cannot check a test pin against the record"
    newest = inbound[-1]
    text = newest.read_text(encoding="utf-8")

    # OUR OWN NEWEST LAP COUNTS TOO, but only if it DECLARES the pin in the wire
    # header — not if the sha merely appears somewhere in its prose.
    #
    # **Why this arm exists** (round 7 lap 34). A test pin is the fork's to nominate,
    # which is why the check reads the *inbound* record and why that is the right
    # default. But `beta.8` / `92ceeed` reached us **out of band** — reported by the
    # maintainer, who is the one holding the rig — while both sides' newest laps still
    # named `4a35604`. The record and the machine disagreed, with hardware about to
    # run on the machine.
    #
    # Refusing outright would mean shipping an app that installs a build the rig does
    # not have. Accepting silently would defeat the whole guard. So: we may declare a
    # pin first, and the declaration has to be a `HANDSHAKE-TEST-PIN` line in a lap we
    # actually wrote and sent — which lap 34 is, and which asks them to confirm it in
    # as many words. A sha mentioned in passing still fails, because "the record names
    # it" has to mean *declared*, not *discussed*.
    if target.pin not in text:
        ours = sorted(
            (REPO_ROOT / "docs" / "handshake" / "verified").glob("round-*.md"),
            key=_handshake().sort_key,
        )
        declared = ""
        if ours:
            for line in ours[-1].read_text(encoding="utf-8").splitlines():
                if line.startswith("HANDSHAKE-TEST-PIN:"):
                    declared = line.split(":", 1)[1].strip()
                    break
        assert declared == target.pin, (
            f"{newest.name} does not name test pin {target.pin!r}, and our newest lap "
            f"({ours[-1].name if ours else 'none'}) does not DECLARE it either "
            f"(HANDSHAKE-TEST-PIN reads {declared!r}) — the wizard would build a commit "
            "no side put in the record, which is how a retired pin gets installed for a "
            "hardware session"
        )
    for retired in fork_source.SUPERSEDED_TEST_PINS:
        assert retired != target.pin, f"{retired} is both current and retired"


def test_the_pin_is_a_short_sha_not_a_branch_or_tag() -> None:
    """A branch name here would install whatever is newest, which is the thing
    the pin exists to prevent."""
    assert re.fullmatch(r"[0-9a-f]{7,40}", fork_source.FORK_PIN)


def test_the_clone_url_is_the_fork_over_https() -> None:
    """HTTPS, not SSH: the wizard runs unattended and must not need a key agent."""
    assert fork_source.FORK_REPO_URL.startswith("https://")
    assert "rmccann-hub/cyanrip" in fork_source.FORK_REPO_URL


# --- the plan ---------------------------------------------------------------


def test_the_step_runs_deps_build_install_export_verify_in_that_order() -> None:
    commands = fork_source.fork_build_commands(CONTAINER)
    joined = [" ".join(c) for c in commands]
    assert len(commands) == 5

    assert "dnf install -y" in joined[0]
    assert "ninja -C" in joined[1]
    assert "install -Dm0755" in joined[2]
    assert "distrobox-export --bin" in joined[3]
    assert "-V" in joined[4]


def test_verification_is_last_because_it_checks_what_was_just_installed() -> None:
    """A verify that ran first could only ever confirm the previous state — which
    on a re-run is the very thing being replaced."""
    commands = fork_source.fork_build_commands(CONTAINER)
    assert commands[-1] == fork_source.verify_command(CONTAINER)


def test_the_verify_fails_the_step_on_a_binary_that_is_not_the_pinned_fork() -> None:
    """The command must actually compare against the expected tag. A verify that
    only ran the binary and ignored its output would pass for stock cyanrip."""
    argv = fork_source.verify_command(CONTAINER)
    assert fork_source.WIZARD_TARGET.build_tag in argv
    assert fork_source.FORK_INSTALL_PATH in argv
    script = next(a for a in argv if "banner=" in a)
    assert "exit 1" in script, "the verify script must fail, not merely print"


def test_every_command_goes_through_distrobox_enter() -> None:
    """Critical rule #3: container work is driven only through Distrobox, and
    only in setup. Nothing here may shell out to podman directly."""
    for argv in fork_source.fork_build_commands(CONTAINER):
        assert argv[:4] == ["distrobox", "enter", CONTAINER, "--"]
        assert "podman" not in argv


def test_the_fork_is_installed_where_it_outranks_the_copr_package() -> None:
    """``/usr/local/bin`` precedes ``/usr/bin`` on Fedora's PATH, so the fork wins
    inside the container too — not only via the host export."""
    assert fork_source.FORK_INSTALL_PATH == "/usr/local/bin/cyanrip"


# --- shell safety -----------------------------------------------------------


def test_no_value_is_spliced_into_the_build_script() -> None:
    """Every value arrives as a positional argument, so nothing in a URL, a
    branch name or a path can be reinterpreted by the shell. The same discipline
    the COPR repo stanza uses.
    """
    argv = fork_source.build_command(CONTAINER)
    script = argv[argv.index("-c") + 1]
    for value in (
        fork_source.FORK_REPO_URL,
        fork_source.FORK_BRANCH,
        fork_source.WIZARD_TARGET.pin,
        fork_source.FORK_SOURCE_SUBPATH,
    ):
        assert value not in script, f"{value!r} is spliced into the script body"
        assert value in argv, f"{value!r} must be passed as its own argument"


def test_the_build_script_has_a_label_argument_so_values_are_not_eaten_as_argv0() -> (
    None
):
    """``sh -c SCRIPT NAME ARG1 …`` binds NAME to ``$0``. Without a throwaway
    label the first real value would land in ``$0`` and every ``$1``… would be
    off by one — a silent, total misconfiguration."""
    argv = fork_source.build_command(CONTAINER)
    after_script = argv[argv.index("-c") + 2 :]
    assert after_script[0] == "build-cyanrip-fork"
    assert after_script[1:] == [
        fork_source.FORK_SOURCE_SUBPATH,
        fork_source.FORK_REPO_URL,
        fork_source.FORK_BRANCH,
        fork_source.WIZARD_TARGET.pin,
        # $5 — the build tag the pre-install guard compares against, so a wrong
        # build is refused before `sudo install` and `distrobox-export` make the
        # change irreversible.
        fork_source.WIZARD_TARGET.build_tag,
        # $6 — `meson setup` options for this pin, space-joined; empty for every
        # pin that predates `meson_options.txt` (round 11 §0), which is our
        # current one. Asserted through the target rather than as a literal ""
        # so this test keeps checking the *wiring* after the pin moves.
        " ".join(fork_source.WIZARD_TARGET.meson_options),
        # $7 — the full commit HEAD must equal before anything is built (the
        # claude-code-skills review of 2026-10-26, item 2.1), read off the target.
        fork_source.WIZARD_TARGET.full_commit,
    ]


def test_the_build_script_aborts_on_the_first_failure() -> None:
    """Without ``set -e`` a failed clone falls through to "build whatever is
    already in that directory", which installs a stale binary while reporting
    success — the silent-wrong-answer class this project keeps hunting."""
    argv = fork_source.build_command(CONTAINER)
    script = argv[argv.index("-c") + 1]
    assert script.startswith("set -eu")


def test_the_build_detaches_onto_the_pin_rather_than_trusting_the_branch() -> None:
    argv = fork_source.build_command(CONTAINER)
    script = argv[argv.index("-c") + 1]
    assert "checkout --force --detach" in script
    # And it fetches before checking out, so a pin newer than a cached clone
    # still resolves.
    assert script.index("fetch") < script.index("checkout --force --detach")


# --- build dependencies -----------------------------------------------------


def test_build_deps_are_requested_as_pkgconfig_provides_not_package_names() -> None:
    """Fedora's ``ffmpeg-free-devel`` and RPM Fusion's ``ffmpeg-devel`` conflict
    and cannot both be named, so the library deps are requested by the
    pkg-config file they provide and dnf resolves whichever package ships it —
    the same trick the cd-paranoia step uses.
    """
    libs = [p for p in fork_source.FORK_BUILD_PACKAGES if p.startswith("pkgconfig(")]
    assert len(libs) >= 9, "floor: expected the fork's full pkg-config dependency set"
    toolchain = [
        p for p in fork_source.FORK_BUILD_PACKAGES if not p.startswith("pkgconfig(")
    ]
    assert set(toolchain) == {"git", "meson", "ninja-build", "gcc"}


@pytest.mark.parametrize(
    "module",
    [
        # Read off the fork's own src/meson.build at the pin — every
        # `dependency('x')` line it declares.
        "libavcodec",
        "libavformat",
        "libswresample",
        "libavfilter",
        "libavutil",
        "libcdio",
        "libcdio_paranoia",
        "libmusicbrainz5",
        "libcurl",
    ],
)
def test_every_meson_dependency_of_the_fork_is_installed(module: str) -> None:
    """A missing devel package makes ``meson setup`` fail with a message about a
    library rather than about a wizard, so this list is the difference between a
    one-click install and a support thread."""
    assert f"pkgconfig({module})" in fork_source.FORK_BUILD_PACKAGES


# --- The `$HOME` defect: paths, expansion, and the guard --------------------


def test_the_source_subpath_carries_no_shell_variable() -> None:
    """REGRESSION (real-user log, 2026-08-04, v0.6.4b2).

    This constant was the literal ``"$HOME/.cache/platterpus/cyanrip-fork"`` with a
    comment claiming the container's shell would expand it. **Parameter expansion
    does not recurse:** the script did ``src="$1"``, so ``$HOME`` stayed 5 literal
    characters and every path became relative to a directory *named* ``$HOME``. The
    user's own log said::

        Source dir: ~/$HOME/.cache/platterpus/cyanrip-fork

    The build still succeeded — right commit, right version, 31/31 targets — because
    clone, configure, compile and install all used the same wrong string and agreed
    with each other. The only casualty was meson's ``vcs_tag``, which fell back to
    upstream's literal ``release``, so the binary reported
    ``platterpus-fork-grelease``: a build tag naming no commit.
    """
    assert "$" not in fork_source.FORK_SOURCE_SUBPATH
    assert not fork_source.FORK_SOURCE_SUBPATH.startswith("/"), (
        "the subpath is relative to $HOME by design — the script prefixes it"
    )
    assert not hasattr(fork_source, "FORK_SOURCE_DIR"), (
        "FORK_SOURCE_DIR was the `$HOME`-bearing constant; it must not come back"
    )


def test_no_command_ships_an_unexpanded_variable_to_the_container() -> None:
    """The sweep, not the single case. ANY argv with a `$` is the same defect.

    Checked across the whole plan rather than the two commands known to have had
    it, because the failure mode is invisible when every consumer is wrong the same
    way — which is exactly how it survived.
    """
    for argv in fork_source.fork_build_commands(CONTAINER):
        # The script BODIES legitimately contain `$1`/`$HOME` — that is the fix.
        # It is the *arguments* that must be literal.
        script_idx = argv.index("-c") + 1 if "-c" in argv else -1
        for i, arg in enumerate(argv):
            if i == script_idx:
                continue
            assert "$" not in arg, (
                f"argv element {arg!r} carries an unexpanded shell variable; it will "
                f"arrive at the container literally (full argv: {argv})"
            )


def test_the_build_and_install_scripts_expand_home_at_the_point_of_use() -> None:
    """Both must prefix `$HOME` themselves, and both must agree.

    Fixing only the build would leave the install copying from a path that no
    longer exists — the two were consistent in being wrong, so they have to stay
    consistent in being right.
    """
    build = fork_source.build_command(CONTAINER)
    install = fork_source.install_command(CONTAINER)
    for argv in (build, install):
        script = argv[argv.index("-c") + 1]
        assert 'src="$HOME/$1"' in script, (
            f"script does not expand $HOME at the point of use:\n{script[:200]}"
        )
        assert fork_source.FORK_SOURCE_SUBPATH in argv, (
            "the subpath must arrive as its own argument, never spliced into the body"
        )


@pytest.mark.parametrize(
    "bad",
    [
        "$HOME/.cache/platterpus/cyanrip-fork",  # the actual defect
        "/absolute/path",
        "../escape",
        "a/../../b",
        "has space; rm -rf /",
        "back`tick`",
        "quote'd",
        'double"quote',
        "pipe|it",
        "amp&it",
        "glob*star",
        "",
        "  padded  ",
    ],
)
def test_the_chokepoint_guard_rejects_what_a_shell_would_mangle(bad: str) -> None:
    """CLAUDE.md: validate outputs to dependencies **at the argv chokepoint**, in
    code — not merely stated in a doc. The `$` case is the one that shipped."""
    with pytest.raises(ValueError):
        fork_source.assert_shell_safe_subpath(bad)


def test_the_chokepoint_guard_accepts_the_real_subpath() -> None:
    """The converse — so the guard cannot pass by rejecting everything."""
    assert (
        fork_source.assert_shell_safe_subpath(fork_source.FORK_SOURCE_SUBPATH)
        == fork_source.FORK_SOURCE_SUBPATH
    )


def test_the_build_script_reports_the_paths_it_resolved() -> None:
    """The diagnostics that would have ended this in seconds instead of two rounds.

    The failure was *entirely* visible in a path, and nothing printed the path.
    """
    argv = fork_source.build_command(CONTAINER)
    script = argv[argv.index("-c") + 1]
    for needed in (
        "HOME=$HOME",
        "cwd=$(pwd)",
        "source tree=$src",
        "rev-parse HEAD",
        "status --porcelain",
        "built banner=",
    ):
        assert needed in script, f"the build script never reports {needed!r}"


def test_the_build_script_refuses_a_relative_or_variable_bearing_source_tree() -> None:
    """Belt to the Python guard's braces — the shell checks its own `$src` too.

    Two independent expressions, deliberately: the Python guard protects the value
    we pass, and this protects against a `$HOME` that is itself unset or odd inside
    the container, which Python cannot see.
    """
    argv = fork_source.build_command(CONTAINER)
    script = argv[argv.index("-c") + 1]
    assert "is not an absolute path" in script
    assert "unexpanded variable" in script


def test_the_verify_error_names_the_banner_it_ACTUALLY_saw() -> None:
    """The single missing string that cost two sessions.

    The old message said only "does not identify as the pinned fork build ($2)" —
    what we EXPECTED. The observed banner was printed one line earlier on stdout,
    and `HostSetup._run_commands` keeps only the LAST line for the UI, so the one
    fact that mattered was discarded exactly when it mattered. The answer was
    `platterpus-fork-grelease` — not a wrong commit, a tag naming *no* commit.
    """
    argv = fork_source.verify_command(CONTAINER)
    script = argv[argv.index("-c") + 1]
    assert "reports" in script and "$banner" in script, (
        f"the verify error does not quote the observed banner:\n{script}"
    )
    assert "grelease" in script, (
        "the vcs_tag-fallback case has a specific cause and deserves its own "
        "sentence — a user should not need to know meson internals to act on it"
    )


# --- the release gate's floor ------------------------------------------------


def test_an_in_flight_round_with_no_committed_files_is_still_OPEN(
    tmp_path: Path,
) -> None:
    """The state that let four releases out during round 8.

    Round 8 ran for seven laps with its files uncommitted. `round-*.md` found
    nothing for it, so the gate reported every *filed* round CLOSED and allowed
    a release — and it was not wrong about anything it could see. The
    empty-record branch did not fire either: it only triggers when there are **no**
    rounds at all, and rounds 1-7 were sitting right there.

    So the defect is the empty-record one arriving a level up — an in-flight round
    with no files is indistinguishable from no round — and `CURRENT_ROUND` is the
    floor that closes it. This test builds exactly that world: every round below
    the current one filed and CLOSED, the current one absent.
    """
    handshake = _handshake()
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
    for number in range(1, handshake.CURRENT_ROUND):
        for name in ("outbound", "inbound", "verified"):
            sender = "cyanrip" if name == "inbound" else "platterpus"
            (tmp_path / name / f"round-{number}.md").write_text(
                f"HANDSHAKE-ROUND: {number}\n"
                "HANDSHAKE-LAP: 1\n"
                f"HANDSHAKE-FROM: {sender}\n"
                "HANDSHAKE-VERDICT: GO\n\n**GO on ddf7ac3**\n",
                encoding="utf-8",
            )

    lines = handshake.round_status(tmp_path, floor=handshake.CURRENT_ROUND)
    current = [ln for ln in lines if ln.startswith(f"round-{handshake.CURRENT_ROUND}:")]
    assert current, (
        f"round {handshake.CURRENT_ROUND} vanished from the status report because "
        "it has no files — which is the entire bug"
    )
    assert "OPEN" in current[0], current[0]
    assert any("do not switch the pin" in ln for ln in lines), lines


def test_the_floor_does_not_make_every_round_open(tmp_path: Path) -> None:
    """The companion question: can this be satisfied by the wrong thing?

    A floor that reported OPEN unconditionally would pass the test above while
    making the gate useless — every round open forever, and the first person to
    need a release would delete the check. Rounds below the current one must
    still be able to close.
    """
    handshake = _handshake()
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
        sender = "cyanrip" if name == "inbound" else "platterpus"
        (tmp_path / name / "round-1.md").write_text(
            "HANDSHAKE-ROUND: 1\nHANDSHAKE-LAP: 1\n"
            f"HANDSHAKE-FROM: {sender}\nHANDSHAKE-VERDICT: GO\n\n**GO on ddf7ac3**\n",
            encoding="utf-8",
        )
    lines = handshake.round_status(tmp_path)
    assert any(ln.startswith("round-1:") and "CLOSED" in ln for ln in lines), lines


def test_the_floor_tracks_the_newest_round_on_disk() -> None:
    """`CURRENT_ROUND` is maintained by hand, so it can go stale. Staleness in the
    safe direction (too low relative to reality) is the dangerous one — that is
    the invisible-round bug returning — so pin it against the record: the floor
    must be at least the highest round anyone has filed a file for."""
    handshake = _handshake()
    base = REPO_ROOT / "docs" / "handshake"
    filed = {
        number
        for name in ("outbound", "inbound", "verified")
        for path in (base / name).glob("round-*.md")
        if (number := handshake.round_number(path)) is not None
    }
    assert filed, "no handshake files at all — this test is measuring nothing"
    assert handshake.CURRENT_ROUND >= max(filed), (
        f"CURRENT_ROUND is {handshake.CURRENT_ROUND} but round {max(filed)} has "
        "files on disk; bump it or the newer round is invisible to the gate"
    )


class TestInstallingTheApprovedPinByName:
    """`--install-ripper <approved pin>` must not call it unapproved.

    **Measured on the rig, 2026-08-14.** The operator ran
    ``--install-ripper ddf7ac3`` — naming the pin a closed round approved — and
    the installer answered:

        cyanrip build: ddf7ac3 — ... NOT a pinned build, and no round has
        approved it. Every rip with this installed reports
        ripper_handshake_approval: unapproved, which is the correct answer

        NOTE: this is not the handshake-approved build (ddf7ac3).

    A sentence of the form *"this is not X (X)"*. Ninety seconds later
    ``--rig-check`` reported ``OK ripper/handshake approved`` for the very same
    binary, because approval is decided by the installed build tag and not by how
    the install was requested.

    Two surfaces disagreeing about one fact is the failure `CLAUDE.md` names by
    name. The cause was a whole-object comparison — ``target_for_commit`` builds a
    ForkTarget whose ``version`` and ``why`` differ by construction, so
    ``target != PRODUCTION_TARGET`` was true even when the pins matched. Only the
    commit may decide approval.
    """

    def test_the_approved_pin_is_not_described_as_unapproved(self) -> None:
        target = fork_source.target_for_commit(fork_source.PRODUCTION_TARGET.pin)
        assert "no round has approved it" not in target.why, (
            "installing the approved pin by name claims no round approved it — "
            f"this is the 2026-08-14 rig contradiction. why={target.why!r}"
        )
        assert "unapproved" not in target.why, (
            "the install predicts rips will report unapproved; --rig-check "
            f"reports approved for this exact build. why={target.why!r}"
        )
        assert "approved" in target.why

    def test_a_genuinely_different_commit_is_still_called_unapproved(self) -> None:
        """The non-triviality floor. A fix that called *everything* approved
        would pass the test above and destroy the warning that matters."""
        target = fork_source.target_for_commit("0badc0de")
        assert "NOT the approved build" in target.why
        assert "unapproved" in target.why

    def test_same_commit_treats_a_short_sha_as_the_full_one(self) -> None:
        """Git abbreviations are prefixes, so both spellings are one commit."""
        short = fork_source.PRODUCTION_TARGET.pin
        assert fork_source.same_commit(short, short)
        assert fork_source.same_commit(short, short + "9f2c1ab4d5e6")
        assert fork_source.same_commit(short.upper(), short)

    def test_same_commit_refuses_the_cases_that_would_approve_by_accident(
        self,
    ) -> None:
        """An empty pin must never match: returning True there would silently
        approve a build nobody named."""
        assert not fork_source.same_commit("", fork_source.PRODUCTION_TARGET.pin)
        assert not fork_source.same_commit(fork_source.PRODUCTION_TARGET.pin, "")
        assert not fork_source.same_commit("", "")
        assert not fork_source.same_commit("0badc0de", "ddf7ac3")


class TestTheBuildRefusesBeforeInstalling:
    """The build step must reject a wrong binary BEFORE anything irreversible.

    The step order is build → install → export → verify. `sudo install` writes
    `/usr/local/bin/cyanrip` and `distrobox-export` rewrites the host wrapper;
    both are irreversible and both used to run *before* the only build-tag
    check. A failing verify therefore reported the problem accurately and left
    the wrong ripper on the ripping path with no rollback — the guard meant to
    be the last word running after the point of no return.

    These tests EXECUTE the shipped shell rather than pattern-match it. A shell
    guard that merely looks correct is a known failure mode here: the fork's own
    `sed` once produced non-compiling C while build output was suppressed, so a
    stale binary ran the test and passed.
    """

    #: The guard, lifted verbatim out of the shipped script so the test cannot
    #: drift from what we actually run.
    MARKER = "# --- REFUSE HERE, BEFORE ANYTHING IS INSTALLED"

    def _guard_fragment(self) -> str:
        script = fork_source._BUILD_SCRIPT
        assert self.MARKER in script, (
            "the pre-install guard is gone from the build script — the binary "
            "would be installed before its build tag is ever checked"
        )
        return script[script.index(self.MARKER) :]

    def _run(self, banner: str, expected_tag: str) -> subprocess.CompletedProcess[str]:
        """Run the real guard with a given banner, as `sh` would."""
        fragment = f"_banner={shlex.quote(banner)}\n" + self._guard_fragment()
        return subprocess.run(
            ["sh", "-c", fragment, "guard-test", "", "", "", "somepin", expected_tag],
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_a_matching_banner_is_accepted(self) -> None:
        done = self._run(
            "cyanrip 0.9.4-rc1+platterpus.5 (platterpus-fork-gddf7ac3)",
            "platterpus-fork-gddf7ac3",
        )
        assert done.returncode == 0, f"correct build refused: {done.stderr}"
        assert "safe to install" in done.stdout

    def test_a_wrong_banner_is_refused_and_says_nothing_changed(self) -> None:
        done = self._run(
            "cyanrip 0.9.4-rc1+platterpus.6-beta.4 (platterpus-fork-g2ce8993)",
            "platterpus-fork-gddf7ac3",
        )
        assert done.returncode != 0, "a mismatched build tag was allowed through"
        # NAME WHAT WE GOT, not only what we wanted.
        assert "g2ce8993" in done.stderr, "the refusal does not quote the actual banner"
        assert "gddf7ac3" in done.stderr, "the refusal does not name what was expected"
        assert "UNCHANGED" in done.stderr, (
            "the refusal does not tell the operator the previous ripper is still "
            "in place — which is the whole point of refusing early"
        )

    def test_a_binary_that_answers_no_version_flag_is_refused(self) -> None:
        done = self._run("", "platterpus-fork-gddf7ac3")
        assert done.returncode != 0
        assert "none of: -V --version" in done.stderr

    def test_the_release_fallback_tag_is_named_specifically(self) -> None:
        """`vcs_tag` falling back to its literal default is the v0.6.4b2 symptom
        and deserves its own sentence, not a generic mismatch."""
        # The fork's build tag is `platterpus-fork-g<vcs_tag>`, so when meson's
        # vcs_tag falls back to its literal default the tag reads
        # `platterpus-fork-grelease` — which is why the pattern keys on `-grelease`
        # rather than on the bare word.
        done = self._run(
            "cyanrip 0.9.4-rc1+platterpus.5 (platterpus-fork-grelease)",
            "platterpus-fork-gddf7ac3",
        )
        assert done.returncode != 0
        assert "names no commit at all" in done.stderr

    def test_the_guard_runs_before_the_install_script_exists(self) -> None:
        """Structural: the check lives in the BUILD script, and the install and
        export scripts are separate later steps. If the guard ever moves into
        the verify script, this fails — which is the regression."""
        assert self.MARKER in fork_source._BUILD_SCRIPT

        def _code_only(script: str) -> str:
            # Comments mention `sudo install` to explain WHY the guard is here,
            # so match on executable lines only. (The first version of this test
            # matched its own explanatory comment and failed — a check satisfied
            # by the wrong thing, caught immediately because it was run.)
            return "\n".join(
                line
                for line in script.splitlines()
                if not line.lstrip().startswith("#")
            )

        assert "sudo install" not in _code_only(fork_source._BUILD_SCRIPT), (
            "the build script now installs, so 'refuse before installing' is "
            "no longer a meaningful ordering claim"
        )
        assert "sudo install" in _code_only(fork_source._INSTALL_SCRIPT)

    def test_the_expected_tag_is_passed_from_the_target_not_rebuilt_in_shell(
        self,
    ) -> None:
        """One object owns the pin→tag relationship. A shell reconstruction from
        $3 and $4 would be a second spelling, free to drift."""
        target = fork_source.PRODUCTION_TARGET
        cmd = fork_source.build_command("ripping", target)
        # $6 (the per-pin meson options) now trails the tag, so index off the end
        # by name rather than assuming the tag is last — the reason this test
        # broke when the argument was added, and the reason it says so here.
        # $7, the full commit, trails the options (2026-10-26), so the tag moved
        # one further from the end.
        assert cmd[-1] == target.full_commit
        assert cmd[-2] == " ".join(target.meson_options)
        assert cmd[-3] == target.build_tag, (
            f"the build tag is not where it should be: {cmd[-5:]}"
        )
        assert cmd[-4] == target.pin

    def test_every_shipped_script_is_valid_shell(self) -> None:
        """`sh -n` parses without executing. Cheap, and it catches the case this
        project keeps hitting: shell that reads correctly and does not run."""
        for name in ("_BUILD_SCRIPT", "_INSTALL_SCRIPT", "_VERIFY_SCRIPT"):
            script = getattr(fork_source, name)
            done = subprocess.run(
                ["sh", "-n"], input=script, capture_output=True, text=True, timeout=30
            )
            assert done.returncode == 0, f"{name} is not valid shell: {done.stderr}"


class TestTheRipperBuildMenu:
    """`--install-ripper list` must name the build TAG, not only a role.

    A menu offering "the newest beta" without naming
    `platterpus-fork-g<sha>` asks an operator to choose a build they cannot
    later identify in a log. That is the confusion that cost a rig session's
    evidence on 2026-08-13, when a rip turned out to be on `g2ce8993` while the
    round under review was `ddf7ac3` — every artifact looked fine and answered a
    question nobody had asked.
    """

    def test_every_choice_carries_its_build_tag(self) -> None:
        choices = fork_source.ripper_choices()
        assert choices, "the menu is empty"
        for choice in choices:
            assert choice.build_tag.startswith(fork_source.FORK_BRANCH + "-g"), (
                f"{choice.pin} has no usable build tag: {choice.build_tag!r}"
            )
            assert choice.pin in choice.build_tag
            assert choice.build_tag in choice.label, (
                f"the menu line hides the tag: {choice.label!r}"
            )

    def test_the_approved_build_leads_and_is_marked_approved(self) -> None:
        """Ordering is by trust, not by date. For the ripper the newest build is
        the *least* checked one, which inverts the app's own 'newest wins'."""
        choices = fork_source.ripper_choices()
        assert choices[0].is_approved, "the approved build is not first"
        assert choices[0].pin == fork_source.PRODUCTION_TARGET.pin
        assert choices[0].kind == "approved"

    def test_an_unapproved_choice_is_visibly_marked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Non-triviality floor: a menu that marked everything approved would
        pass the test above and destroy the distinction it exists for.

        **The open round is supplied, not read.** This read the live constants
        and failed the day round 26 closed, because a closed round leaves nothing
        unapproved to mark — the property had become a claim about which round
        was open. An under-review build distinct from the approved one is what an
        open round looks like, so the test builds exactly that.
        """
        import dataclasses

        monkeypatch.setattr(
            fork_source,
            "UNDER_REVIEW_TARGET",
            dataclasses.replace(fork_source.UNDER_REVIEW_TARGET, pin="abc1234"),
        )
        unapproved = [c for c in fork_source.ripper_choices() if not c.is_approved]
        assert unapproved, (
            "no unapproved build in the menu — either the test pin has been "
            "promoted (fine, drop this assertion then) or the flag is stuck True"
        )
        for choice in unapproved:
            assert "⚠" in choice.label and "✓" not in choice.label

    def test_a_duplicate_pin_is_listed_once(self) -> None:
        """When a round closes, the test pin is promoted and the two constants
        coincide. One build shown twice under two names reads as two options."""
        pins = [c.pin for c in fork_source.ripper_choices()]
        assert len(pins) == len(set(pins)), f"a build is listed twice: {pins}"

    def test_a_known_pin_typed_by_hand_gets_its_MEASURED_version(self) -> None:
        """**The same false sentence as the production branch, one branch over.**

        `target_for_commit`'s production branch carries a comment saying that
        *"version not known"* about a commit we DO pin *"printed a false sentence
        about our own pin"* and that *"a sentence false in a small way is how a
        night gets lost"*. Both true — and the reviewed pin and the test pin fell
        through to the arbitrary-commit default anyway, so `--install-ripper
        ddc1e8c` told an operator the version was unpredictable for the one commit
        round 16 agreed on, whose pairing both projects declared at column 0.

        `docs/testing.md` §5.o at the scale of one function: the rule was written,
        then applied only where it was learned.
        """
        for pin, expected in (
            (fork_source.FORK_PIN, fork_source.FORK_EXPECTED_VERSION),
            (fork_source.FORK_TEST_PIN, fork_source.FORK_TEST_VERSION),
            (fork_source.PIN_UNDER_REVIEW, fork_source.UNDER_REVIEW_TARGET.version),
        ):
            target = fork_source.target_for_commit(pin)
            assert target.version == expected, (
                f"{pin} is a pin we hold a measured pairing for, but "
                f"target_for_commit reported {target.version!r}"
            )
            assert "not known" not in target.version

    def test_an_ARBITRARY_commit_still_says_the_version_is_unknown(self) -> None:
        """The non-triviality floor, and the honest half of the same rule.

        Without this the fix above is satisfiable by inventing a version for
        every commit — which is the defect its own docstring warns against:
        *"inventing one would put a number we never measured into a banner
        comparison."*
        """
        target = fork_source.target_for_commit("deadbee")
        assert "not known" in target.version, (
            "an arbitrary commit must NOT be given a version we never measured: "
            f"{target.version!r}"
        )
        assert not target.version_known

    def test_a_known_non_approved_pin_says_WHICH_pin_it_is(self) -> None:
        """Naming it is the point: the operator is deciding what to install.

        *"NOT the approved pin"* alone reads as a warning to heed. *"NOT the
        approved pin, but it IS the round-16 agreed test pin"* is the same fact
        with the reason attached, which is what the acceptance script's header
        spends four paragraphs explaining.
        """
        why = fork_source.target_for_commit(fork_source.FORK_TEST_PIN).why
        assert "TRIAL BUILD" in why and str(fork_source.FORK_TEST_PIN_ROUND) in why, why
        assert "unapproved" in why, (
            "it must still say the rip reports unapproved — that is correct and "
            f"the operator needs to expect it: {why!r}"
        )

    @pytest.mark.parametrize("round_state", ROUND_STATES)
    def test_exactly_one_choice_tells_the_operator_to_install_it(
        self, round_state: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """**The menu offered two candidates and named the wrong one mandatory.**

        `UNDER_REVIEW_TARGET.why` read *"what an acceptance run must be on"* —
        true for every round up to 15, and false for round 16, the first to name
        a **separate** test pin. Protocol §6a's sequence is *agree a test pin →
        both install it → run the session*, so the reviewed build is the round's
        subject and the test pin is what goes on the drive.

        Nothing aborted on it: `expect-ripper-under-test` accepts both pins, and
        the two round-16 builds have identical `src/`. What it would have cost is
        provenance — a rip tagged `ga9aedf0` when both projects' records say the
        session ran `gddc1e8c`.
        """
        # Every state, supplied: read live, the test-pin half ran only in a round
        # that named one, and none has since round 21 (2026-09-26).
        supply_round_state(monkeypatch, round_state)
        choices = fork_source.ripper_choices()
        marked = [c for c in choices if "INSTALL THIS ONE" in c.why]
        if not fork_source.rig_installs_the_test_pin():
            assert not marked, (
                "no separate test pin exists, so nothing should claim to be the "
                f"one to install: {[c.pin for c in marked]}"
            )
            return
        assert len(marked) == 1, (
            f"expected exactly one build marked for installation, got "
            f"{[c.pin for c in marked]} out of {[c.pin for c in choices]}"
        )
        assert marked[0].pin == fork_source.FORK_TEST_PIN, (
            f"the menu points at {marked[0].pin} but the round's agreed test pin "
            f"is {fork_source.FORK_TEST_PIN}"
        )

    def test_no_other_choice_also_claims_an_acceptance_run_needs_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The contradiction half, which is what an operator actually reads.

        One entry saying *"INSTALL THIS ONE"* while another says *"what an
        acceptance run must be on"* is a menu that answers one question twice,
        differently. Asserted separately from the test above because that one
        passes on a menu where BOTH entries make the claim.
        """
        # The state it is about is supplied. It returned early in every round
        # without a separate test pin, so it had not checked anything since round 21.
        supply_round_state(monkeypatch, "round-with-test-pin")
        for choice in fork_source.ripper_choices():
            if choice.pin == fork_source.FORK_TEST_PIN:
                continue
            assert "acceptance run must be on" not in choice.why, (
                f"{choice.pin} still claims an acceptance run needs it, while "
                f"{fork_source.FORK_TEST_PIN} is marked INSTALL THIS ONE: "
                f"{choice.why!r}"
            )

    def test_no_choice_refers_to_another_by_its_POSITION(self) -> None:
        """*"the test pin above"* is a fact about the renderer, not the record.

        The first version of the fix said "above" about an entry `ripper_choices`
        prints **below** — ordering is by trust and can change, so a positional
        word is wrong the moment it does. Naming the pin is true whatever order
        the caller picks, and a caller may sort or filter this list.
        """
        for choice in fork_source.ripper_choices():
            for word in (" above", " below", "the entry above", "listed first"):
                assert word not in choice.why.casefold(), (
                    f"{choice.pin}'s reason points at a POSITION ({word!r}), "
                    f"which the renderer owns and can change: {choice.why!r}"
                )

    def test_rig_installs_the_test_pin_is_derived_from_the_two_pins(self) -> None:
        """Both directions, so the predicate is not stuck on one answer.

        It must be False when the pins coincide — which is what a closed round
        looks like — or it would send an operator to a "test pin" that is really
        the approved production build.
        """
        assert fork_source.rig_installs_the_test_pin() is (
            fork_source.a_round_is_reviewing_a_build()
            and fork_source.FORK_TEST_PIN_ROUND == fork_source.PIN_UNDER_REVIEW_ROUND
            and not fork_source.same_commit(
                fork_source.FORK_TEST_PIN, fork_source.PIN_UNDER_REVIEW
            )
        )
        assert not fork_source.same_commit("abc1234", "def5678")
        assert fork_source.same_commit("ddc1e8c", "ddc1e8c")

    def test_the_word_list_cannot_collide_with_a_commit(self) -> None:
        """`list` is a literal in the same slot as a COMMIT. Git requires at
        least 4 hex characters for an abbreviation, and 'list' is not hex, so
        the two can never be confused."""
        assert not all(ch in "0123456789abcdef" for ch in "list")


# --- Round 11 §0: the build flag is per-pin, and the default under-claims ---


def test_the_approved_pin_is_built_as_the_fork_publishes_it() -> None:
    """The measured trap, pinned as a test.

    Round 11 §0: `meson_options.txt` is **absent** at `ddf7ac3`, and meson fails the
    *entire* configure on an unknown `-D` — not just the option:

        meson.build:1:0: ERROR: Unknown options: "declare_released"

    Verified independently against the fork's tree rather than taken from their lap:
    `git ls-tree ddf7ac3 -- meson_options.txt` is empty, and the same file at
    `c4d1a00` declares `option('declare_released', ... value: false)`.

    So a constant `-Ddeclare_released=true` in our build step would make our *own
    current pin* unbuildable, and would kill the downgrade path to the one build with
    rig evidence behind it. This asserts the default is the safe one.
    """
    # **THE TRIPWIRE FIRED WHEN THE PIN ROLLED TO `d9c058c`, AND THE ANSWER
    # CHANGED — which is exactly what it is for.** Re-checked against the fork's
    # tree rather than assumed: `meson_options.txt` at `d9c058c` is **present**,
    # 973 bytes, and declares `declare_released`. So the old reason for the empty
    # default — *"the pin cannot accept the option and meson fails the entire
    # configure on an unknown -D"* — no longer holds.
    #
    # The default stays empty for a BETTER reason, and it is a provenance one.
    # Their own comment on that option says it is *"a CLAIM, not a measurement"*
    # that the build is a published release. **We build from source, in a
    # container, on the operator's machine — our binary is not their published
    # release artifact even when it is built from the released commit.** Passing
    # `-Ddeclare_released=true` would stamp a claim we are not entitled to make
    # into an archival log. Declining is the honest default.
    #
    # **IT FIRED AGAIN ON THE ROLL TO `978f9b0` (round 15 close, 2026-09-06), AND
    # THIS TIME THE ANSWER DID NOT CHANGE — re-derived rather than assumed.**
    # `git diff d9c058c 978f9b0 -- meson_options.txt` in the fork's own tree is
    # **empty**: the file still declares exactly one option, `declare_released`,
    # `value: false`, release-path only. So the provenance reasoning below carries
    # over unaltered, and it carries over because it was re-checked, not because
    # nothing looked different.
    #
    # **IT FIRED A THIRD TIME ON THE ROLL TO `fe4d2c4` (round 17 close,
    # 2026-09-12), AND THE ANSWER AGAIN DID NOT CHANGE — re-derived, not carried
    # over.** `git diff 978f9b0 fe4d2c4 -- meson_options.txt` in the fork's own
    # tree is **empty**: still exactly one option, `declare_released`,
    # `value: false`, and its own comment still calls it *"a CLAIM, not a
    # measurement"* that is *"release path only"*.
    #
    # Checked one thing further this time, because their manifest is now the thing
    # a user installs from: `release-manifest.json` names the build command
    # `meson setup build -Ddeclare_released=true && ninja -C build`. That is THEIR
    # release path setting the flag on THEIR artifact, and it reads at a glance
    # like an instruction to us. It is not, and the manifest at `978f9b0` said the
    # same thing, so nothing changed — but the reason we decline is unchanged too:
    # we build from source, in a container, on the operator's machine, so our
    # binary is not their published artifact even when compiled from the published
    # commit. Passing the flag would stamp a claim we are not entitled to make into
    # an archival log, which their own comment says must never happen.
    #
    # **IT FIRED A FOURTH TIME ON THE ROLL TO `2cce60d` (round 22 close,
    # 2026-09-21), AND THE ANSWER AGAIN DID NOT CHANGE — derived from their tree,
    # not carried over.** `git diff fe4d2c4 2cce60d -- meson_options.txt` in the
    # fork's own checkout is **empty**, and the file at `2cce60d` is 973 bytes
    # declaring exactly one option, `declare_released`, `value: false`, with the
    # same *"a CLAIM, not a measurement"* / *"release path only"* comment. So the
    # provenance reasoning below carries over unaltered — and it carries over
    # because it was re-checked against `rmccann-hub/cyanrip`, which is public and
    # cheap for us to read, not because the diff was assumed to be empty.
    #
    # **FIFTH TIME, ON THE ROLL TO `3e01bb3` (round 24 close, 2026-09-23), AND THE
    # ANSWER AGAIN DID NOT CHANGE.** Re-derived, not carried: in an unshallowed
    # clone of their tree, `meson_options.txt` at `3e01bb3` and at `2cce60d` hash
    # identically (sha256 `0a32b1f7ac8efbde…`), 973 bytes, the one option still
    # `declare_released`, `value: false`. Their round 24 lap 1 built its tarball
    # WITH `-Ddeclare_released=true` — which is exactly the release path the
    # option is for, and exactly why a build we compile must not set it.
    #
    # **SIXTH TIME, ON THE ROLL TO `df91ae7` (round 26 close, 2026-09-24), AND THE
    # ANSWER AGAIN DID NOT CHANGE.** Re-derived: `meson_options.txt` at `df91ae7`
    # and at `3e01bb3` hash identically (sha256 `0a32b1f7ac8efbde…`), 973 bytes, the
    # one option still `declare_released`, `value: false`. Their release manifest
    # builds `df91ae7` with `-Ddeclare_released=true` — the release path again.
    #
    # **SEVENTH TIME, ON THE ROLL TO `221a1df` (round 27 close, 2026-09-26), AND THE
    # ANSWER AGAIN DID NOT CHANGE.** Re-derived: `meson_options.txt` at `221a1df`
    # and at `df91ae7` hash identically (sha256 `0a32b1f7ac8efbde…`), 973 bytes, the
    # one option still `declare_released`, `value: false`. Their release manifest at
    # `eb9bc06` builds `221a1df` with `-Ddeclare_released=true` — the release path.
    #
    # **EIGHTH TIME, ON THE ROLL TO `e0471f4` (round 28 close, 2026-09-28), AND THE
    # ANSWER AGAIN DID NOT CHANGE.** Re-derived: `meson_options.txt` at `e0471f4`
    # and at `221a1df` hash identically (sha256 `0a32b1f7ac8efbde…`), 973 bytes, the
    # one option still `declare_released`, `value: false`. Their release manifest at
    # `8ea8bee` builds `e0471f4` with `-Ddeclare_released=true` — the release path.
    #
    # **NINTH TIME, ON THE ROLL TO `51cc789` (round 29 close, 2026-09-29), AND THE
    # ANSWER AGAIN DID NOT CHANGE.** Re-derived in an unshallowed clone of their tree:
    # `meson_options.txt` at `51cc789` and at `e0471f4` hash identically (sha256
    # `0a32b1f7ac8efbde…`), 973 bytes, `git diff e0471f4 51cc789 -- meson_options.txt`
    # empty, the one option still `declare_released`, `value: false`. Their release
    # manifest at `ef34a96` builds `51cc789` with `-Ddeclare_released=true` on both
    # channels — the release path.
    #
    # **TENTH TIME, ON THE ROLL TO `174a134` (round 30 close, 2026-10-07), AND THE
    # ANSWER AGAIN DID NOT CHANGE.** Re-derived in an unshallowed clone of their
    # tree: `meson_options.txt` at `174a134` hashes as at `51cc789` (sha256
    # `0a32b1f7ac8efbde…`), 973 bytes, `git diff 51cc789 174a134 --
    # meson_options.txt` empty, the one option still `declare_released`,
    # `value: false`. `release-manifest.json` at `174a134` builds with
    # `-Ddeclare_released=true` on both channels — the release path.
    #
    # **ELEVENTH TIME, ON THE ROLL TO `ca3f3ea` (round 31 close, 2026-10-11), AND THE
    # ANSWER AGAIN DID NOT CHANGE.** Re-derived in the fork's tree: `git diff 174a134
    # ca3f3ea -- meson_options.txt` empty, the file hashes as before (sha256
    # `0a32b1f7ac8efbde…`), 973 bytes, the one option still `declare_released`,
    # `value: false`.
    #
    # **TWELFTH TIME, ON THE ROLL TO `200530e` (round 32 close, 2026-10-14), AND THE
    # ANSWER AGAIN DID NOT CHANGE.** Re-derived in the fork's tree: `git diff ca3f3ea
    # 200530e -- meson_options.txt` empty, the file hashes as before (sha256
    # `0a32b1f7ac8efbde…`), 973 bytes, the one option still `declare_released`,
    # `value: false`; `release-manifest.json` at `aa45b97` builds with
    # `-Ddeclare_released=true` on both channels, the release path.
    #
    # **THIRTEENTH TIME, ON THE ROLL TO `891c79e` (round 34 close, 2026-10-16), AND
    # THE ANSWER AGAIN DID NOT CHANGE.** Re-derived in the fork's tree: `git diff
    # 200530e 891c79e -- meson_options.txt` empty, the file hashes as before (sha256
    # `0a32b1f7ac8efbde…`), 973 bytes. `.23`'s new `libchromaprint` and
    # `libqrencode` are optional dependencies (`src/meson.build:141,151`), not
    # options, so there is still nothing to pass.
    #
    # **FOURTEENTH TIME, ON THE ROLL TO `5f1d036` (round 35 close, 2026-10-20), AND
    # THE ANSWER AGAIN DID NOT CHANGE.** Re-derived in the fork's tree: `git diff
    # 891c79e 5f1d036 -- meson_options.txt` empty, sha256 `0a32b1f7ac8efbde…`, 973
    # bytes. `.25`'s exit classes, error positions and bounded overread are code,
    # not options, so there is still nothing to pass.
    #
    # **FIFTEENTH TIME, ON THE ROLL TO `5aeefc4` (round 36 close, 2026-10-28), AND
    # THE ANSWER AGAIN DID NOT CHANGE.** Re-derived in the fork's tree: `git diff
    # 5f1d036 5aeefc4 -- meson_options.txt` empty, sha256 `0a32b1f7ac8efbde…`, 973
    # bytes. `.27`'s `Recordable:`, disc ISRC read, pregap search and AccurateRip
    # preference are code and flags, not options, so there is still nothing to pass.
    #
    # **SIXTEENTH TIME, ON THE ROLL TO `3f288fb` (round 37 close, 2026-11-03), AND
    # THE ANSWER AGAIN DID NOT CHANGE, though the file did.** `git diff 5aeefc4
    # 3f288fb -- meson_options.txt` adds one option, `fuzz` (boolean, default false:
    # "Also build the fuzz harnesses for libFuzzer (clang only)"), sha256
    # `f93d5dfb5a761a2f…`, 1,318 bytes at `3f288fb`. It builds test harnesses for
    # their CI and changes nothing a rip runs, so production still passes nothing.
    #
    # **SEVENTEENTH TIME, ON THE ROLL TO `5cc1c6b` (round 38 close, 2026-11-11), AND
    # THE ANSWER DID NOT CHANGE.** `git diff 3f288fb 5cc1c6b -- meson_options.txt`
    # in the fork's tree is empty: sha256 `f93d5dfb5a761a2f…`, 1,318 bytes, two
    # options (`declare_released`, `fuzz`), so the reasons above carry over.
    #
    # **EIGHTEENTH TIME, ON THE ROLL TO `e531a33` (round 39 close, 2026-11-13), AND
    # THE ANSWER DID NOT CHANGE.** `meson_options.txt` at `e531a33` in the fork's
    # tree hashes `f93d5dfb5a761a2f…`, 1,318 bytes, the same file as at `5cc1c6b`,
    # so the reasons above carry over.
    #
    # **NINETEENTH TIME, ON THE ROLL TO `edb73dd` (round 40 close, 2026-11-16), AND
    # THE ANSWER DID NOT CHANGE.** `git diff --stat e531a33 edb73dd --
    # meson_options.txt` in the fork's tree is empty: sha256 `f93d5dfb5a761a2f…`,
    # 1,318 bytes, so the reasons above carry over.
    #
    # **TWENTIETH TIME, ON THE ROLL TO `fb28088` (round 41 close, 2026-11-18), AND
    # THE ANSWER DID NOT CHANGE.** `git diff --stat edb73dd fb28088 --
    # meson_options.txt` in the fork's tree is empty: sha256 `f93d5dfb5a761a2f…`,
    # 1,318 bytes, so the reasons above carry over.
    #
    # **TWENTY-FIRST TIME, ON THE ROLL TO `1280aa4` (round 42 close, 2026-11-25),
    # AND THE ANSWER DID NOT CHANGE.** `git diff --stat fb28088 1280aa4 --
    # meson_options.txt` in the fork's tree is empty: sha256 `f93d5dfb5a761a2f…`,
    # 1,318 bytes, so the reasons above carry over.
    #
    # **REVERSED ON 2026-11-25 (PLANNING KDD-49), AND THE REASON IS THAT ONE
    # COMMIT HAD TWO ANSWERS.** The decision above held for the setup wizard, but
    # the in-app update offer and `--install-ripper latest` always passed the
    # manifest's options (`ripper_offer.py`, `ripper_latest.py`). So `.35` at
    # `1280aa4` said `-- released build` when the owner installed it through the
    # offer (his log of 2026-11-24) and `-- NOT a released build` after a
    # reinstall through the wizard (his Full run of 2026-11-25), and once round 42
    # approved it, every rip's audit reported the DISAGREEMENT: eight failures.
    # Two install paths built one commit two ways, and no test compared them.
    #
    # The direction chosen is the manifest's. The fork's CI calls
    # `-Ddeclare_released=true` "the build our release manifest tells the
    # consumer to make" (`cyanrip@52bde2d:.github/workflows/ci.yml:68-69`), and
    # the binary prints "(declared at build time, not verified by cyanrip)" under
    # the line (`cyanrip@52bde2d:src/cyanrip_log.c:1227-1228`), so the claim is
    # labelled as declared, not proved. We build the commit the manifest names,
    # with the build line it names, and refuse a build whose tag or full commit
    # differ. The other direction (no option on either path) would print `NOT a
    # released build` into every rip of an approved pin and turn the audit's
    # cross-check into noise. If the fork says otherwise, KDD-49 says how to undo
    # it: empty the two `*_MESON_OPTIONS` constants and drop the options from the
    # offer path in the same change, so the paths still agree.
    #
    # **ASKED AGAIN ON THE ROLL TO `a815ed3` (round 44 close, 2026-12-07), AND THE
    # ANSWER DID NOT CHANGE.** `git diff --stat 1280aa4 a815ed3 -- meson_options.txt`
    # in the fork's tree is empty (sha256 `f93d5dfb5a761a2f…`, 1,318 bytes), and the
    # fork's manifest names `.37`'s build line with `-Ddeclare_released=true`, the
    # option `PIN_UNDER_REVIEW_MESON_OPTIONS` already carried for it.
    #
    # **AND AGAIN ON THE ROLL TO `6366c07` (round 45 close, 2026-12-14), SAME
    # ANSWER.** `meson_options.txt` at `6366c078` hashes `f93d5dfb5a761a2f…` as at
    # `a815ed3`, and the fork's manifest names `.38`'s build line with
    # `-Ddeclare_released=true` (their `7074c462`, release_seq 54).
    #
    # **AND AGAIN ON THE ROLL TO `b01dfff` (round 46 close, 2026-12-23), SAME
    # ANSWER.** `meson_options.txt` at `b01dfff0` hashes `f93d5dfb5a761a2f…` as at
    # `6366c078`, and the fork's manifest names `.39`'s build line with
    # `-Ddeclare_released=true` (release_seq 57, both channels, at `794f06fe`).
    #
    # **AND AGAIN ON THE ROLL TO `9559c6f` (round 47 close, 2026-12-26), SAME
    # ANSWER.** `meson_options.txt` at `9559c6fd` hashes `f93d5dfb5a761a2f…` as at
    # `b01dfff0`, and the fork's manifest names `.40`'s build line with
    # `-Ddeclare_released=true` (release_seq 59, both channels, at `a73b1626`).
    #
    # **AND AGAIN ON THE ROLL TO `178ed48` (round 48 close, 2026-12-29), SAME
    # ANSWER.** `meson_options.txt` at `178ed480` hashes `f93d5dfb5a761a2f…` as at
    # `9559c6fd`, and the fork's manifest names `.41`'s build line with
    # `-Ddeclare_released=true` (release_seq 60, both channels, at `94c041a0`).
    #
    # Keyed on the CURRENT production pin so the next roll asks the question again.
    assert fork_source.PRODUCTION_TARGET.pin == fork_source.FORK_PIN
    assert fork_source.PRODUCTION_TARGET.pin == "178ed48", (
        "the pin moved — re-check meson_options.txt and the manifest's build line "
        "at the new pin, and move FORK_PIN_MESON_OPTIONS with it"
    )
    assert fork_source.PRODUCTION_TARGET.meson_options == ("-Ddeclare_released=true",)


def _manifest_rows_for(pin: str) -> list[object]:
    """Every channel row of every filed fork manifest that names ``pin``."""
    from platterpus.deps import ripper_manifest

    rows: list[object] = []
    for path in sorted(
        (Path(__file__).parent / "fixtures").glob("fork_release_manifest_*.json")
    ):
        manifest = ripper_manifest.parse_manifest(path.read_text(encoding="utf-8"))
        if manifest is None:
            continue
        for row in manifest.channels.values():
            if fork_source.same_commit(row.commit, pin):
                rows.append(row)
    return rows


def test_the_wizard_builds_each_pin_with_the_options_the_manifest_names() -> None:
    """REGRESSION (the owner's Full run of 2026-11-25): the wizard and the update
    offer must build one commit one way. The offer takes the manifest's options;
    the wizard's targets carry the same, read off the filed manifest."""
    for target in (fork_source.PRODUCTION_TARGET, fork_source.UNDER_REVIEW_TARGET):
        rows = _manifest_rows_for(target.pin)
        if (
            target is fork_source.UNDER_REVIEW_TARGET
            and not fork_source.PIN_UNDER_REVIEW_IS_PUBLISHED
        ):
            # An unpublished build under review (`.38` at `6366c07` from
            # 2026-12-09) has no manifest row, and must have none; until it
            # does, its options are those the fork states it was built with
            # (their round 45 lap 9 S8, `-Ddeclare_released=true`), which are
            # the approved pin's, so the wizard still builds both one way.
            assert rows == [], f"{target.pin} is declared unpublished but is filed"
            assert target.meson_options == fork_source.PRODUCTION_TARGET.meson_options
            continue
        assert rows, f"no filed manifest names {target.pin}: file the one that does"
        for row in rows:
            assert tuple(row.meson_options) == target.meson_options, (
                f"{target.pin}: the manifest says {row.meson_options}, the wizard "
                f"would pass {target.meson_options}"
            )


def test_install_ripper_on_a_known_pin_gets_its_options_and_any_other_none() -> None:
    approved = fork_source.target_for_commit(fork_source.FORK_PIN)
    assert approved.meson_options == fork_source.PRODUCTION_TARGET.meson_options
    told = fork_source.target_for_commit(fork_source.FORK_PIN, meson_options=("-Dx=y",))
    assert told.meson_options == ("-Dx=y",)
    assert fork_source.target_for_commit("abc1234").meson_options == ()


def test_the_build_argv_carries_the_pins_options_and_nothing_else() -> None:
    """The options reach the container as one positional argument, or as empty."""
    argv = fork_source.build_command("ripping")
    # [-2]: $7, the full commit, is last since 2026-10-26. Our pin is built as the
    # manifest says (KDD-49).
    assert argv[-2] == "-Ddeclare_released=true"

    with_option = fork_source.ForkTarget(
        pin="c4d1a00",
        version="0.9.4-rc1+platterpus.6",
        why="round 11's published release",
        meson_options=("-Ddeclare_released=true",),
    )
    assert fork_source.build_command("ripping", with_option)[-2] == (
        "-Ddeclare_released=true"
    )


def test_the_build_script_never_interpolates_a_command_string() -> None:
    """The security boundary, asserted on the script text itself.

    Round 11 §J1 asked us to take the build command from their manifest. We take the
    *options* and keep our own command, because executing a string from a remote JSON
    document — on a path whose later steps run `sudo install` — hands the machine to
    whoever can write that file.

    So the script must reference `$6` only as `meson setup`'s options, and must never
    `eval` it or run it as a command in its own right.
    """
    script = fork_source._BUILD_SCRIPT
    assert "meson_opts" in script, "the options parameter vanished from the script"
    for forbidden in (
        "eval ",
        '$meson_opts "$@"',
        'sh -c "$meson_opts',
        "`$meson_opts`",
    ):
        assert forbidden not in script, (
            f"the build script may execute the manifest's text ({forbidden!r})"
        )
    # It is used exactly where it should be: as arguments to `meson setup`.
    assert script.count("$meson_opts") == 2, (
        "expected the options in both the --wipe and the fresh-configure branch"
    )


# -----------------------------------------------------------------------------
# "Is a handshake round open?" — ONE predicate, and every surface delegates
# -----------------------------------------------------------------------------
# Three surfaces answered this question with three implementations, and two of
# them were wrong inside the same hour on 2026-08-27, hours after round 14 closed:
#
#   * `uiscript.runner._pin_role_phrase()` — computed it itself. Correct, and it
#     was the third implementation, added because the second was wrong.
#   * `fork_source.UNDER_REVIEW_TARGET.why` — a hard-coded sentence reading
#     "round 14 is the round that would [approve], and it is open". Stale.
#   * the acceptance script's wrong-ripper FAIL — a hard-coded sentence saying
#     the installed build was not "the build the open handshake round is
#     reviewing". Stale, and it is the one an operator reads at 2am.
#
# The last one is why this matters rather than being a wording nit: it told an
# operator who had installed the fork's *newer* release that they had the wrong
# build for a round that was not running. Every word deliberate, the sentence
# false, and false in the direction that says you are behind when you are ahead.
#
# These test the RELATION, which is a property no test of a single surface can
# express (`CLAUDE.md`: *"do two surfaces answer this question, and do they use
# the same key?"*).


class TestTheRoundStatePredicate:
    def test_the_predicate_is_derived_from_the_pins_not_from_a_remembered_flag(
        self,
    ) -> None:
        """A flag someone must clear when a round closes is a flag that stays set.

        The two pins already carry the fact: a round is reviewing something
        exactly when `PIN_UNDER_REVIEW` names a build other than the approved
        one, because closing a round *is* the act of making them the same.
        """
        expected = not fork_source.same_commit(
            fork_source.PIN_UNDER_REVIEW, fork_source.FORK_PIN
        )
        assert fork_source.a_round_is_reviewing_a_build() is expected

    def test_the_phrase_and_the_predicate_cannot_disagree(self) -> None:
        """Both directions, so neither branch can rot unnoticed.

        Asserted as an if-and-only-if rather than one implication: a phrase that
        says "open" while the predicate says closed and one that says "closed"
        while the predicate says open are both this defect.
        """
        phrase = fork_source.pin_under_review_role()
        # The reviewing branch names its round and never calls it open
        # (2026-10-07: a round has a subject before it has a lap).
        says_open = (
            f"handshake round {fork_source.PIN_UNDER_REVIEW_ROUND} reviews" in phrase
        )
        says_closed = "no handshake round is open" in phrase
        assert says_open != says_closed, (
            f"the phrase must say exactly one of the two things: {phrase!r}"
        )
        assert says_open is fork_source.a_round_is_reviewing_a_build(), (
            f"the phrase and the predicate disagree: predicate="
            f"{fork_source.a_round_is_reviewing_a_build()}, phrase={phrase!r}"
        )

    def test_the_phrase_always_names_the_pin_it_is_about(self) -> None:
        """A standing claim with no subject is the shape that misled twice.

        "the build the open handshake round is reviewing" does not say *which*
        build, so a reader cannot check it against what they installed.
        """
        assert fork_source.PIN_UNDER_REVIEW in fork_source.pin_under_review_role()

    def test_the_install_menus_reason_delegates_rather_than_restating(self) -> None:
        """`UNDER_REVIEW_TARGET.why` is text an operator reads at install time.

        Asserted as a substring relation, not by reading the source: the claim is
        that the two cannot diverge, and a source check would pass against a
        second copy that happened to match today.
        """
        assert (
            fork_source._pin_under_review_role_clause()
            in fork_source.UNDER_REVIEW_TARGET.why
        ), (
            "UNDER_REVIEW_TARGET.why no longer contains the derived clause, so it "
            f"is carrying its own sentence again: {fork_source.UNDER_REVIEW_TARGET.why!r}"
        )
        assert "round 14" not in fork_source.UNDER_REVIEW_TARGET.why, (
            "a hard-coded round NUMBER is the stale-sentence defect returning: it "
            "is correct only until the next round opens"
        )

    def test_the_script_runners_phrase_is_the_same_function_not_a_copy(self) -> None:
        """The surface that produced the 2am message.

        Byte-identical output is the assertion, because "equivalent logic" is
        what the three implementations each believed they had.
        """
        from platterpus.uiscript import runner

        assert runner._pin_role_phrase() == fork_source.pin_under_review_role()

    def test_the_predicate_reports_OPEN_for_a_pin_that_is_not_the_approved_one(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Both branches exercised, because today only one of them is reachable.

        With round 14 closed the pins coincide, so every assertion above runs
        against the "closed" branch only — and a branch nothing runs is a branch
        nobody has run. This drives the other one.
        """
        monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW", "0000000")
        monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW_ROUND", 77)
        assert fork_source.a_round_is_reviewing_a_build() is True
        phrase = fork_source.pin_under_review_role()
        assert "handshake round 77 reviews" in phrase, phrase
        assert "no handshake round has approved it yet" in phrase, phrase
        assert "0000000" in phrase, phrase
        # Never "open": the build is the round's subject before its first lap.
        assert "open" not in phrase.casefold(), phrase


#: Declarative assertions that a round IS OPEN. A CONDITIONAL phrasing —
#: "during an open round", "while a round is open" — states when something holds
#: and is correct; `rig_check.py` has one. So the lookbehinds are load-bearing:
#: without them the sweep would demand a rewrite of a right string, and a false
#: positive is how a sweep acquires an allowlist and stops meaning anything.
_ROUND_IS_OPEN_CLAIM: re.Pattern[str] = re.compile(
    # Shape 1: "the round is open" / "the open handshake round is reviewing".
    r"(?<!\bduring an )(?<!\bwhile )"
    r"the (open )?(handshake )?round is (open|reviewing)"
    r"|the open handshake round is reviewing"
    r"|round is open and no round has approved"
    # Shape 3 (2026-10-07): "an OPEN handshake round proposes", in capitals, from
    # `handshake_approval`, which composed its own sentence instead of delegating.
    r"|(?i:\ban open handshake round\b)"
    # Shape 2: a literal round NUMBER with a present-tense claim about its
    # state. This is the one `UNDER_REVIEW_TARGET.why` used — "round 14 is the
    # round that would [approve], and it is open" — and it needs its own branch
    # because it never contains the phrase from shape 1.
    #
    # Scoped to PRESENT TENSE on purpose. `round 14 approved`, `round 7 lap 10
    # H1`, `round 12 §D5` are historical PROVENANCE citations: they name a past
    # round as the source of a fact, they are correct, and there are 14 of them
    # in the package. A blanket ban on a literal round number would flag every
    # one, and a sweep that needs a 14-entry allowlist enforces nothing.
    r"|round \d+ is (the round|open|reviewing|currently|still)"
)


def _logical_text(source: str) -> str:
    """`source` with comments dropped and split string literals rejoined.

    **Why rejoining matters, measured.** The first version of this sweep matched
    line by line and MISSED the very string it was written for, because
    `ruff format` had split it:

        f"the installed cyanrip is NOT {expected}, the build the open "
        f"handshake round is reviewing. Every later section would be ..."

    Neither line contains the phrase; the string does. That is the same
    formatter-reflow hazard `CLAUDE.md` records for revert anchors, arriving in a
    detector instead of a patch — and a sweep defeated by an automatic reformat is
    a sweep that goes quiet without anyone touching the string.

    Comments are dropped because a comment is not what a user reads, and because
    the comments explaining this very defect would otherwise trip it. That has
    already happened once in this session.
    """
    kept: list[str] = []
    for line in source.splitlines():
        kept.append("" if line.strip().startswith("#") else line)
    text = "\n".join(kept)
    # Collapse implicit concatenation: a closing quote, whitespace (possibly a
    # newline and an `f` prefix), then an opening quote. Repeat to catch chains.
    joiner = re.compile(r"""(['"])\s*(?:[frbu]{0,2})(['"])""")
    for _ in range(8):
        collapsed = joiner.sub("", text)
        if collapsed == text:
            break
        text = collapsed
    return text


def test_no_module_asserts_a_handshake_round_IS_OPEN_in_a_user_facing_string() -> None:
    """The sweep, because fixing this at three sites is not fixing it.

    Round 14 closed on 2026-08-27 and **three** separate user-facing strings said
    a round was open. Two were wrong within the hour:

    * the acceptance script's wrong-ripper FAIL — the one an operator reads at 2am;
    * `fork_source.UNDER_REVIEW_TARGET.why` — install-time text with a hard-coded
      round *number* in it;
    * `app.py`'s `--install-ripper` note — *"the round is open and no round has
      approved a test pin"*, printed unconditionally for any non-approved build,
      and **between rounds is exactly when an operator installs one by hand**.

    `docs/testing.md` §5.o: enforce a rule across the codebase, not at the place it
    was learned. This is that enforcement.

    Every string that legitimately needs to say a round is open must route
    through :func:`fork_source.pin_under_review_role`, which decides it from the
    pins rather than from what somebody typed.
    """
    src_root = Path(fork_source.__file__).resolve().parents[1]
    modules = sorted(src_root.rglob("*.py"))
    assert len(modules) >= 120, (
        f"only {len(modules)} modules under {src_root} — the sweep is not reaching "
        "the package, so a clean result means nothing"
    )

    offenders: list[str] = []
    for path in modules:
        # The predicate's own definition is the one place the sentence belongs.
        if path.name == "fork_source.py":
            continue
        text = _logical_text(path.read_text(encoding="utf-8"))
        for match in _ROUND_IS_OPEN_CLAIM.finditer(text):
            line_no = text.count("\n", 0, match.start()) + 1
            offenders.append(
                f"{path.relative_to(src_root.parent)}:~{line_no}: "
                f"...{text[max(0, match.start() - 40) : match.end() + 40]}..."
            )

    assert not offenders, (
        "these assert that a handshake round IS OPEN, which is false between "
        "rounds — and between rounds is when an operator most often reads them:\n  "
        + "\n  ".join(offenders)
        + "\n\nCall fork_source.pin_under_review_role() (or "
        "a_round_is_reviewing_a_build()) instead of writing the sentence. A "
        "CONDITIONAL phrasing — 'during an open round', 'while a round is open' — "
        "is fine and is not matched."
    )


def test_the_round_claim_sweep_would_catch_all_three_strings_that_shipped() -> None:
    """Non-triviality, against the exact text of each of the three sites.

    A sweep that caught only one spelling would report one problem where there
    were three, which `CLAUDE.md` calls worse than failing. Case 1 is given in the
    **reflowed** form it actually had in the file, which is the form the first
    version of this sweep could not see — so this also pins `_logical_text`.

    The last two cases must NOT match: without them the sweep would demand a
    rewrite of correct strings.
    """
    shipped_and_wrong = [
        # Case 1, exactly as `ruff format` had left it: split mid-phrase.
        'f"the installed cyanrip is NOT {expected}, the build the open "\n'
        '            f"handshake round is reviewing. Every later section would be "',
        # Case 2: UNDER_REVIEW_TARGET.why.
        '"pin, but no round has approved it: round 14 is the round that would, "\n'
        '        "and it is open. A rip with this installed reports `unapproved`"',
        # Case 3: app.py's install note.
        'f"      round is open and no round has approved a test pin.\\n"',
        # Case 4: handshake_approval's own copy, printed in every report on `.21`
        # by the 2026-10-07 Full run while round 31 had no lap.
        'f" That build is the pin an OPEN handshake round proposes"\n'
        '            f" ({under_review}); it has not been approved by either project yet."',
    ]
    for i, text in enumerate(shipped_and_wrong, 1):
        assert _ROUND_IS_OPEN_CLAIM.search(_logical_text(text)), (
            f"the sweep would MISS shipped case {i}: {text!r}"
        )

    correct_and_conditional = [
        'f"pin is expected to differ during an open round.",',
        '"no release, no pin switch while a round is open"',
        # Historical PROVENANCE citations — past tense, naming a past round as
        # the source of a fact. There are 14 of these in the package and every
        # one is correct; flagging them would force an allowlist, and a sweep
        # with a list of excuses enforces nothing.
        '"the build round 14 approved, GO on both sides"',
        '"root-caused by the cyanrip fork in round 14 lap 7 B2"',
        '"a bound, or an explicit unknown (round 14 T3)"',
    ]
    for text in correct_and_conditional:
        assert not _ROUND_IS_OPEN_CLAIM.search(_logical_text(text)), (
            f"the sweep FALSELY flags a correct conditional: {text!r}"
        )


def test_installing_the_approved_pin_by_name_names_its_KNOWN_banner() -> None:
    """`--install-ripper d9c058c` printed a false sentence about our own pin.

    The preamble reads `target.expectation`, and for a hand-supplied commit that
    used to be *"the version string is not predictable for a commit we do not
    pin"* — printed for the commit we DO pin, in the preamble of the exact command
    an operator is told to run.

    The pairing is measured, not inferred: `FORK_EXPECTED_VERSION` with `FORK_PIN`
    is what both projects declared at column 0 in round 14 laps 17, 18 and 19. So
    the assertion is against `FORK_EXPECTED_BANNER` rather than a typed string —
    one source, and it cannot drift when the pin next moves.
    """
    target = fork_source.target_for_commit(fork_source.FORK_PIN)
    assert target.version_known is True, (
        "the approved pin's version is a fact this repository holds; reporting it "
        "as unknown makes `expectation` claim we do not pin our own pin"
    )
    assert target.expectation == fork_source.FORK_EXPECTED_BANNER, (
        f"expectation is {target.expectation!r}, not the banner our record pairs "
        f"with the pin ({fork_source.FORK_EXPECTED_BANNER!r})"
    )
    assert "we do not pin" not in target.expectation, target.expectation


def test_an_arbitrary_commit_still_declares_its_version_unknown() -> None:
    """The other half, and the half that must NOT be relaxed.

    An operator-supplied commit's `meson.build` is genuinely unknown to us, and
    inventing a number would put an unmeasured value into a banner comparison.
    Both branches asserted, because a fix that made the first one honest by making
    the second one dishonest would pass the test above.
    """
    target = fork_source.target_for_commit("0123abc")
    assert target.version_known is False
    assert "not predictable" in target.expectation, target.expectation
    assert "platterpus-fork-g0123abc" in target.expectation, (
        "the build TAG is still verified for an arbitrary commit — that is what "
        "makes the honest 'version unknown' safe rather than a hole"
    )


def test_the_same_program_flag_is_redeclared_whenever_either_pin_moves() -> None:
    """`TEST_PIN_IS_SAME_PROGRAM_AS_REVIEWED` must not rot into a lie.

    **The flag cannot be derived at test time and that is the whole problem.**
    Settling it needs `git diff <reviewed>..<test> -- src/ meson.build` in the
    fork's tree, which CI does not have and a rig certainly does not. So it is a
    declared fact, and a declared fact about two moving values is exactly the
    shape that goes stale silently — which is what this test is for.

    The mechanism is a pinned triple rather than a re-derivation: move either pin
    without re-declaring the flag and this fails, naming the diff to run. That
    turns "remember to re-check" into "the suite refuses until you have".

    **Why it matters more than it looks.** The flag decides whether
    `expect-ripper-under-test` accepts the reviewed pin. Getting it wrong in
    the `True` direction restores the 2026-09-17 defect exactly: a six-hour
    acceptance session, 247 of 247 green, on a build that could not answer the
    round's close condition — and nothing in the run able to say so.

    The trivial case is asserted too: when the two pins are the same commit they
    are necessarily the same program, and a `False` there would be incoherent.
    """
    from platterpus.deps import fork_source

    #: The triple this flag was last derived for. Update ALL THREE together, and
    #: only after running the diff named in the failure message.
    # Re-derived 2026-10-07 when the pin under review moved to `.21`: `git diff
    # ca3f3ea..3952c03 -- src/ meson.build` in an unshallowed clone of the fork is
    # 12 files, 281 insertions, 1287 deletions. Different programs, so False.
    # Re-derived 2026-10-12 when the pin under review moved to `.22` (`200530e`):
    # the fork's tree read through the GitHub contents API, since a fetch of it is
    # refused from this environment. `src/cyanrip_log.c` and `src/cyanrip_main.c`
    # have different blob ids at the two commits (`91c4b7da`/`d4d7ec34` at
    # `3952c03`, `47a3a3dc`/`bbb198c3` at `200530e`). Different programs, so False.
    # Re-derived 2026-10-15 when the pin under review moved to `.23` (`891c79e`):
    # `git diff --shortstat 3952c03 891c79e -- src meson.build` in a clone of the
    # fork is 29 files, 3399 insertions, 633 deletions. Different programs, so False.
    # Re-derived 2026-10-16 when the pin under review moved to `.24` (`93afa15`):
    # `git diff --shortstat 3952c03 93afa15 -- src meson.build` in a clone of the
    # fork is 29 files, 3514 insertions, 633 deletions. Different programs, so False.
    # Re-derived 2026-10-19 when round 35's pin moved to `.25` (`5f1d036`, their lap
    # 15's R4 override): `git diff --shortstat 3952c03 5f1d036 -- src meson.build`
    # in a clone of the fork is 30 files, 3997 insertions, 701 deletions. Different
    # programs, so False.
    # Re-derived 2026-10-21 when round 36's pin moved to `.26` (`ca0f097`, on the
    # owner's word of that day): `git diff --shortstat 3952c03 ca0f097 -- src
    # meson.build` in a clone of the fork is 33 files, 4681 insertions, 848
    # deletions. Different programs, so False.
    # Re-derived 2026-10-26 when round 36's pin moved to `.27` (`5aeefc4`, on the
    # owner's word of that day): `git diff --shortstat 3952c03 5aeefc4 -- src
    # meson.build` in a clone of the fork is 34 files, 5004 insertions, 858
    # deletions. Different programs, so False.
    # Re-derived 2026-11-03 when round 37's pin moved to `.28` (`3f288fb`, at its
    # release): `git diff --shortstat 3952c03 3f288fb -- src meson.build` in a
    # clone of the fork is 38 files, 7081 insertions, 1011 deletions. Different
    # programs, so False.
    # Re-derived 2026-11-04 when round 38's pin moved to `.29` (`8d2ca72`, at its
    # release): `git diff --shortstat 3952c03 8d2ca72 -- src meson.build` in a
    # clone of the fork is 39 files, 7517 insertions, 1035 deletions. Different
    # programs, so False.
    # Re-derived 2026-11-05 when round 38's pin moved to `.30` (`5cc1c6b`, at its
    # release): `git diff --shortstat 3952c03 5cc1c6b -- src meson.build` in a
    # clone of the fork is 40 files, 8205 insertions, 1039 deletions. Different
    # programs, so False.
    # Re-derived 2026-11-11 when round 39 named `.31` (`e531a33`, their lap 1):
    # `git diff --shortstat 3952c03 e531a33 -- src meson.build` in a clone of the
    # fork is 41 files, 8402 insertions, 1048 deletions. Different programs, so
    # False.
    # Re-derived 2026-11-13 when round 40 named `.32` (`edb73dd`, their lap 1):
    # `git diff --shortstat 3952c03 edb73dd -- src meson.build` in a clone of the
    # fork is 41 files, 8448 insertions, 1048 deletions. Different programs, so
    # False.
    # Re-derived 2026-11-16 when round 41 named `.33` (`13bec0a`, their lap 1):
    # `git diff --shortstat 3952c03 13bec0a -- src meson.build` in a clone of the
    # fork is 41 files, 8576 insertions, 1049 deletions. Different programs, so
    # False.
    # Re-derived 2026-11-16 when round 41 moved to `.34` (`fb28088`, their lap 3
    # S9): `git diff --shortstat 3952c03 fb28088 -- src meson.build` in a clone of
    # the fork is 41 files, 8660 insertions, 1063 deletions. Different programs,
    # so False.
    # Re-derived 2026-11-23 when round 42 named `.35` (`1280aa4`, their lap 1):
    # `git diff --shortstat 3952c03 1280aa4 -- src meson.build` in a clone of the
    # fork is 42 files, 8830 insertions, 1073 deletions. Different programs, so
    # False.
    # Re-derived 2026-11-30 when `.36` (`ed95bf2`) became the build under review:
    # `git diff --shortstat 3952c03 ed95bf2 -- src meson.build` in a clone of the
    # fork is 43 files, 9662 insertions, 1119 deletions. Different programs, so
    # False.
    # Re-derived 2026-12-03 when `.37` (`a815ed3`) became the build under review:
    # `git diff --shortstat 3952c03 a815ed3 -- src meson.build` in a clone of the
    # fork is 43 files, 11101 insertions, 1299 deletions. Different programs, so
    # False.
    # Re-derived 2026-12-09 when `.38` (`6366c07`) became round 45's build under
    # test: `git diff --shortstat 3952c03 6366c078 -- src meson.build` in a clone of
    # the fork is 43 files, 12615 insertions, 1327 deletions. Different programs,
    # so False.
    # Re-derived 2026-12-16 when `.39` rebuilt (`b01dfff`) became round 46's build
    # under review: `git diff --shortstat 3952c03 b01dfff0 -- src meson.build` in a
    # clone of the fork is 43 files, 13042 insertions, 1330 deletions. Different
    # programs, so False.
    # Re-derived 2026-12-23 when `.40` (`9559c6f`) became round 47's build under
    # review: `git diff --shortstat 3952c03 9559c6fd -- src meson.build` in a clone
    # of the fork is 43 files, 13357 insertions, 1329 deletions. Different programs,
    # so False.
    # Re-derived 2026-12-27 when `.41` (`178ed48`) became round 48's build under
    # review: `git diff --shortstat 3952c03 178ed480 -- src meson.build` in a clone
    # of the fork is 43 files, 13554 insertions, 1343 deletions. Different programs,
    # so False.
    # Re-derived 2026-12-29 when `.42` (`132256a`) became the build under review: the
    # same diff to `132256ae` is 45 files, 14788 insertions, 1571 deletions: False.
    DECLARED_FOR: tuple[str, str, bool] = ("132256a", "3952c03", False)

    reviewed, test_pin, flag = DECLARED_FOR
    assert (fork_source.PIN_UNDER_REVIEW, fork_source.FORK_TEST_PIN) == (
        reviewed,
        test_pin,
    ), (
        f"a pin moved since TEST_PIN_IS_SAME_PROGRAM_AS_REVIEWED was declared: "
        f"declared for reviewed={reviewed} test={test_pin}, now "
        f"reviewed={fork_source.PIN_UNDER_REVIEW} test={fork_source.FORK_TEST_PIN}. "
        f"Run `git diff {fork_source.PIN_UNDER_REVIEW}..{fork_source.FORK_TEST_PIN} "
        f"-- src/ meson.build` in the cyanrip fork, set the flag from the RESULT, "
        f"and update DECLARED_FOR here. Do not carry the old value forward — that "
        f"is the 2026-09-17 defect, where a guard kept passing against a build "
        f"that could not answer the round."
    )
    assert fork_source.TEST_PIN_IS_SAME_PROGRAM_AS_REVIEWED is flag, (
        "the flag was changed without updating DECLARED_FOR, so nothing records "
        "which pair it was derived for"
    )

    if fork_source.same_commit(fork_source.PIN_UNDER_REVIEW, fork_source.FORK_TEST_PIN):
        assert fork_source.TEST_PIN_IS_SAME_PROGRAM_AS_REVIEWED, (
            "the reviewed pin and the test pin are the SAME COMMIT, so they are "
            "necessarily the same program and the flag cannot be False"
        )


def test_the_production_menu_line_names_the_round_and_lap_that_approved_the_pin() -> (
    None
):
    """`PRODUCTION_TARGET.why` describes the approval record as it stands.

    **Why this exists (2026-10-14).** The line the install menu shows beside the
    production build was hand-written at each roll, and at round 31's roll it was
    not rewritten: 0.7.104 shipped `FORK_PIN = ca3f3ea` (`.21`, round 31) with a menu
    line still describing `.19`, round 30 and `round-30-lap-17.md`. Every word was
    once accurate. Nothing compared the sentence with the constants beside it, so
    it is compared here: the round it names is `APPROVED_BY_ROUND`, the release
    sequence it quotes is the pin's own, and the lap it cites exists in our record,
    belongs to that round and declares `FORK_PIN` as its pin.

    **2026-12-04 (TASKS R261):** the menu line says it in words (*handshake
    round 43*, *the fork's release 47*); the lap's path moved to
    `PRODUCTION_TARGET.record`, because the install menu showed readers lap
    paths and rule numbers. The same three facts are checked.
    """
    from platterpus import handshake_approval

    why = fork_source.PRODUCTION_TARGET.why
    round_number = handshake_approval.APPROVED_BY_ROUND
    assert f"approved it in handshake round {round_number}" in why, why
    assert f"the fork's release {fork_source.FORK_PIN_RELEASE_SEQ}" in why, why
    assert "docs/handshake/" not in why, "a lap path is not a reader's word"
    why = fork_source.PRODUCTION_TARGET.record
    cited = re.findall(r"docs/handshake/\w+/round-(\d+)-lap-\d+\.md", why)
    assert len(cited) == 1, f"the line should cite one lap, cites {cited}: {why}"
    assert int(cited[0]) == round_number, why
    path_text = re.search(r"docs/handshake/\S+\.md", why)
    assert path_text is not None
    lap = REPO_ROOT / path_text.group(0)
    assert lap.is_file(), f"the cited lap {lap} does not exist"
    pin = re.search(
        r"^HANDSHAKE-PIN:\s*([0-9a-f]{7,40})\b", lap.read_text(encoding="utf-8"), re.M
    )
    assert pin is not None and fork_source.same_commit(
        pin.group(1), fork_source.FORK_PIN
    ), f"{lap.name} declares {pin and pin.group(1)}, not {fork_source.FORK_PIN}"


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        ("approved", "Approved build"),
        ("under-review", "Build under test"),
        ("test-pin", "Trial build"),
    ],
)
def test_the_picker_names_each_build_in_the_glossarys_words(
    kind: str, name: str
) -> None:
    """A screen audit of 2026-12-04 (TASKS R261) found the build picker showing
    `⚠ under-review: a815ed3`: the program's key, not a word a reader is told."""
    choice = fork_source.RipperChoice(
        pin="abc1234",
        kind=kind,
        why="",
        build_tag="platterpus-fork-gabc1234",
        is_approved=kind == "approved",
    )
    assert f" {name}: abc1234 " in choice.label, choice.label
    assert f"{kind}:" not in choice.label, choice.label
