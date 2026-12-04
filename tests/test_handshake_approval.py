"""Unit tests for the rip-time handshake verification (`handshake_approval`).

**Why this file exists.** The module was written to satisfy a direct maintainer
instruction — *"verify at the time of rip as well so we can confirm"* — and shipped
with **no test of its own**; the only thing touching it was
`test_report_types_completeness`, which asserts the report *carries* the keys, not
that the verdict in them is right. A check nobody checks is the shape of thing this
project keeps finding: it would have passed a release gate while answering every
question wrong.

The properties under test, in the order they matter:

1. **Tri-state, and `not_determined` is never a pass.** An absent banner and an
   unrecognised build tag are *absence of evidence*, and the whole point of the
   module is that they do not render as the negative.
2. **The approved build is the only `approved`.** Not "a fork build", not "the right
   version number" — the exact build tag a closed round named.
3. **A recognised-but-unapproved build says why it is here.** The test pin during a
   hardware session is *expected*; a verdict that cannot say so is the "accurate and
   useless" dependency-dialog failure again.
4. **Never raises.** It parses a dependency's output.
5. **The verdict off a *parsed* log matches the verdict off the banner** — added after
   the fork found (round 7 lap 10, H2) that it did not. See
   `test_the_real_fork_log_reads_unapproved_not_not_determined`, which reads the
   committed artifact rather than a fixture, because the fixture in this very file
   was what hid the bug: it fed `log_creator` a *whole* banner, a shape the parser
   never produces.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from platterpus import __version__
from platterpus import handshake_approval as ha
from platterpus.deps import fork_source
from platterpus.parsers.cyanrip_log import parse_cyanrip_log

APPROVED_BANNER = fork_source.FORK_EXPECTED_BANNER

_REPO = Path(__file__).resolve().parent.parent


def test_the_approved_build_tag_is_the_only_approval() -> None:
    """The exact build a closed round named, and nothing else, reads `approved`."""
    approval = ha.approve_ripper(APPROVED_BANNER)
    assert approval.verdict == ha.APPROVED
    assert approval.is_approved
    # The pair, both halves, in the sentence a support question would quote.
    assert fork_source.FORK_EXPECTED_BUILD_TAG in approval.detail
    assert ha.APPROVED_FOR_PLATTERPUS_VERSION in approval.detail
    assert str(ha.APPROVED_BY_ROUND) in approval.detail


@pytest.mark.parametrize(
    "banner",
    [
        None,
        "",
        "   ",
        # Recognisably cyanrip, but with no parenthetical build tag at all — which is
        # what stock upstream prints. NOT unapproved: we cannot tell.
        "cyanrip 0.9.3",
        "cyanrip 0.9.4-rc1",
    ],
)
def test_absent_or_untagged_banner_is_not_determined_and_not_a_pass(
    banner: str | None,
) -> None:
    """Absence of evidence is its own verdict, and it never counts as approval."""
    approval = ha.approve_ripper(banner)
    assert approval.verdict == ha.NOT_DETERMINED
    assert not approval.is_approved, "not_determined must never satisfy is_approved"
    assert not approval.verdict == ha.UNAPPROVED, (
        "an untagged build is absence of evidence, not evidence of an unapproved build"
    )
    assert approval.detail.strip(), "a verdict with no explanation is the useless kind"


def test_a_different_recognisable_build_is_unapproved() -> None:
    """The real negative: a build tag we can read that is not the approved one."""
    approval = ha.approve_ripper("cyanrip 0.9.4-rc1 (platterpus-fork-gdeadbee)")
    assert approval.verdict == ha.UNAPPROVED
    assert not approval.is_approved
    assert "deadbee" in approval.detail
    assert fork_source.FORK_EXPECTED_BUILD_TAG in approval.detail, (
        "the negative must name what WAS expected, or the user cannot act on it"
    )


def _round_shape(
    monkeypatch: pytest.MonkeyPatch,
    *,
    reviewed: str,
    reviewed_round: int,
    test_pin: str,
    test_round: int,
) -> None:
    """Put the fork-source pins into one round's shape, whatever round is open."""
    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW", reviewed)
    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW_ROUND", reviewed_round)
    monkeypatch.setattr(fork_source, "FORK_TEST_PIN", test_pin)
    monkeypatch.setattr(fork_source, "FORK_TEST_PIN_ROUND", test_round)
    monkeypatch.setattr(
        fork_source, "FORK_TEST_BUILD_TAG", f"{fork_source.FORK_BRANCH}-g{test_pin}"
    )


def test_this_rounds_test_pin_is_unapproved_but_explains_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A test pin the OPEN round nominated is installed on purpose during a session.

    It is still `unapproved` — no round has approved a test pin, and softening that
    would discard the check. What it must not do is read as a fault. (Round 21's
    shape, fixed here so the case stays checked whatever round is open.)
    """
    _round_shape(
        monkeypatch,
        reviewed="a1b2c3d",
        reviewed_round=21,
        test_pin="3952c03",
        test_round=21,
    )
    banner = f"cyanrip 0.9.4-rc2 ({fork_source.FORK_BRANCH}-g3952c03)"
    approval = ha.approve_ripper(banner)

    assert approval.verdict == ha.UNAPPROVED, "a test pin is not a release"
    assert not approval.is_approved
    detail = approval.detail
    assert "trial build" in detail.lower(), (
        "the message must say the build is a nominated test pin, or an expected "
        "state during a hardware session reads as a broken install"
    )
    assert "retired" not in detail.lower(), detail
    assert "3952c03" in detail and "21" in detail


def test_a_test_pin_from_an_earlier_round_is_retired_not_current(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Round 26's shape: the round names no test pin; the constant still holds 21's.

    Read off `FORK_TEST_PIN` directly, the report called `3952c03` *"the test pin
    — seeing it here during a test session is expected"* while round 26 was
    reviewing `df91ae7` — reassurance for exactly the wrong build (2026-09-24).
    """
    _round_shape(
        monkeypatch,
        reviewed="df91ae7",
        reviewed_round=26,
        test_pin="3952c03",
        test_round=21,
    )
    approval = ha.approve_ripper(
        f"cyanrip 0.9.4-rc2 ({fork_source.FORK_BRANCH}-g3952c03)"
    )
    assert approval.verdict == ha.UNAPPROVED
    assert "retired" in approval.detail.lower(), approval.detail
    assert "expected" not in approval.detail.lower(), approval.detail
    assert "df91ae7" in approval.detail, (
        "a retired pin must name the build the open round IS reviewing"
    )


def test_a_retired_test_pin_says_it_is_retired_and_names_the_current_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Evidence from a withdrawn pin is not the evidence the round is waiting for.

    Both retired pins were withdrawn for cause — `f750890`'s `-x` could hang with no
    diagnostic at all — so a rig log that quietly accepted it would send back a
    session's worth of unusable evidence. With a current test pin, the message
    names it; the round-26 shape, with none, is the test above.
    """
    _round_shape(
        monkeypatch,
        reviewed="a1b2c3d",
        reviewed_round=21,
        test_pin="3952c03",
        test_round=21,
    )
    assert fork_source.SUPERSEDED_TEST_PINS, "the retired list must not be empty"
    for retired in fork_source.SUPERSEDED_TEST_PINS:
        approval = ha.approve_ripper(f"cyanrip 0.9.4-rc1 (platterpus-fork-g{retired})")
        assert approval.verdict == ha.UNAPPROVED
        assert "retired" in approval.detail.lower(), retired
        assert "3952c03" in approval.detail, (
            f"{retired} is retired but the message does not name the current pin"
        )


def test_the_pin_under_review_says_the_round_is_open() -> None:
    """A build under review is unapproved — **and between rounds there is none.**

    This asserted `PIN_UNDER_REVIEW` reports `unapproved`, which held only while a
    round was open with a subject distinct from production. Round 14 closed on
    2026-08-26 with GO/GO and the production pin rolled forward onto that very
    commit, so `PIN_UNDER_REVIEW == FORK_PIN` and it now reports `approved` —
    correctly. The old assertion encoded a phase of the cycle rather than the rule,
    which is the map-going-stale failure `CLAUDE.md` names.

    The rule that survives every phase: **approval keys on the production pin.** A
    build that is not it is unapproved, whatever else is true of it; a build that
    is it, is approved. Expressed against a commit that is definitionally not the
    production pin, so this test cannot expire again.
    """
    # Distinct from FORK_PIN by construction — a 7-hex string that is not it.
    other = "0" * 7 if fork_source.FORK_PIN != "0" * 7 else "1" * 7
    approval = ha.approve_ripper(f"cyanrip 0.9.4-rc2 (platterpus-fork-g{other})")
    assert approval.verdict == ha.UNAPPROVED, (
        "a build that is not the production pin must never read as approved"
    )
    assert other in approval.detail, (
        "the detail must name the build it is judging, or a report cannot be traced "
        f"back to a binary: {approval.detail!r}"
    )

    # The other arm, so this cannot pass by refusing everything — the shape a
    # one-sided approval check always has.
    good = ha.approve_ripper(
        f"cyanrip {fork_source.FORK_EXPECTED_VERSION} "
        f"({fork_source.FORK_EXPECTED_BUILD_TAG})"
    )
    assert good.verdict == ha.APPROVED, (
        "the production pin — approved by the newest CLOSED round — must read as "
        f"approved, or nothing ever can: {good.detail!r}"
    )


def test_the_build_under_review_names_its_round_and_never_says_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression (2026-10-07 Full run on 0.6.66 with `.21`): every report said
    `.21` "is the pin an OPEN handshake round proposes … it has not been approved by
    either project yet". Round 31 had no lap, so no round was open, and the fork had
    published `.21`. The sentence was this module's own copy; it now delegates to
    `fork_source.pin_under_review_role`, which names the round instead.
    """
    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW", "0000000")
    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW_ROUND", 77)
    assert fork_source.a_round_is_reviewing_a_build() is True
    approval = ha.approve_ripper("cyanrip 0.9.4-rc2 (platterpus-fork-g0000000)")
    assert approval.verdict == ha.UNAPPROVED
    # Delegation, asserted as a relation: the report says what the one shared
    # sentence says, so the two cannot drift apart again.
    assert fork_source.pin_under_review_role() in approval.detail, approval.detail
    assert "handshake round 77 reviews" in approval.detail, approval.detail
    assert "OPEN" not in approval.detail, approval.detail
    assert "either project" not in approval.detail, approval.detail


def test_dirty_suffix_on_the_approved_commit_is_not_approved() -> None:
    """A `-dirty` build carries a tag for a tree that is not what was built.

    CLAUDE.md rule 12: *"a build tag names a commit; it does not name what was
    built."* Round 6 shipped two golden references whose banners named commits three
    behind the pin. So the approval must NOT tolerate `-dirty` — unlike
    `accepts_consumer_flag`, where tolerance is correct because a dirty build of a
    listed commit still has the flag.
    """
    dirty = f"cyanrip {fork_source.FORK_EXPECTED_VERSION} ({fork_source.FORK_EXPECTED_BUILD_TAG}-dirty)"
    approval = ha.approve_ripper(dirty)
    assert approval.verdict != ha.APPROVED, (
        "a -dirty banner does not describe the binary and cannot be an approval"
    )


@pytest.mark.parametrize(
    "junk",
    [
        "(",
        ")",
        "()",
        ")(",
        "cyanrip (",
        "cyanrip )",
        "\x00\x01",
        "(" * 500,
        "cyanrip 0.9.4 (" + "x" * 5000 + ")",
        "\n\n\n",
        "cyanrip (nested (parens) here)",
    ],
)
def test_never_raises_on_malformed_banners(junk: str) -> None:
    """It parses a dependency's output, so the never-raises rule applies."""
    approval = ha.approve_ripper(junk)
    assert approval.verdict in {ha.APPROVED, ha.UNAPPROVED, ha.NOT_DETERMINED}
    assert isinstance(approval.detail, str)


class _NoAttrs:
    """Stands in for a rip log the parser gave up on part-way."""


def test_approve_rip_log_survives_a_log_object_with_no_banner() -> None:
    """Called from the report builder, which must never raise on a partial parse."""
    assert ha.approve_rip_log(_NoAttrs()).verdict == ha.NOT_DETERMINED
    assert ha.approve_rip_log(None).verdict == ha.NOT_DETERMINED

    class _Log:
        # The shape the parser ACTUALLY produces: banner without the parenthetical,
        # tag in its own field. This fixture used to set
        # `log_creator = APPROVED_BANNER` — the whole banner, parens included — which
        # no real parse ever yields, and that is precisely why it passed while the
        # product returned `not_determined` on every real fork rip (lap 10, H2).
        log_creator = f"cyanrip {fork_source.FORK_EXPECTED_VERSION}"
        ripper_build = fork_source.FORK_EXPECTED_BUILD_TAG

    assert ha.approve_rip_log(_Log()).verdict == ha.APPROVED


# --------------------------------------------------------------------------------
# The regression that reads the artifact, not our memory of it (CLAUDE.md: *"when a
# committed artifact can settle a question, the test should read the artifact"*).
# --------------------------------------------------------------------------------


def _real_fork_logs() -> list[Path]:
    """Committed real fork rip logs — the input shape the product actually sees."""
    return sorted(
        p
        for p in (_REPO / "output_reference").glob("cyanrip_fork_*/*.log")
        if "EACcompatible" not in p.name
    )


def test_the_parser_splits_the_banner_so_log_creator_alone_cannot_be_classified() -> (
    None
):
    """The mechanism behind H2, pinned off the real artifact.

    This is the *floor* under the next test: it proves the premise (the parser drops
    the parenthetical from `log_creator`) rather than asserting it in a comment. If a
    future parser change ever put the tag back into `log_creator`, this fails loudly
    and tells the next reader why `approve_rip_log` bothers to reassemble.
    """
    logs = _real_fork_logs()
    assert logs, "no committed real fork log — this regression would test nothing"
    for path in logs:
        parsed = parse_cyanrip_log(path.read_text(encoding="utf-8", errors="replace"))
        assert parsed.ripper_build, f"{path.name}: no build tag parsed"
        assert "(" not in parsed.log_creator, (
            f"{path.name}: log_creator carries the parenthetical "
            f"({parsed.log_creator!r}) — H2's premise has changed"
        )
        # And the tag is not recoverable from log_creator by any means: the two fields
        # together are the banner, and only together.
        assert parsed.ripper_build not in parsed.log_creator, path.name


def test_the_real_fork_log_reads_unapproved_not_not_determined() -> None:
    """The H2 regression: every real fork rip must reach the *verdict*, not the shrug.

    Reverting `approve_rip_log` to read `log_creator` alone makes this fail — the
    check that a test earns its keep. The maintainer's own instruction predicted the
    right answer (*"expect ripper_handshake_approval: unapproved on every rip"*),
    which is what makes the shipped `not_determined` a wrong verdict rather than a
    terse one.
    """
    logs = _real_fork_logs()
    assert logs, "no committed real fork log — this regression would test nothing"
    for path in logs:
        parsed = parse_cyanrip_log(path.read_text(encoding="utf-8", errors="replace"))
        approval = ha.approve_rip_log(parsed)

        assert approval.verdict == ha.UNAPPROVED, (
            f"{path.name}: verdict {approval.verdict!r} — a build we extracted and "
            "can name must never report as 'not determined'"
        )
        # The observed banner must be the *whole* first line, reassembled, so a bug
        # report quotes what the binary printed rather than half of it.
        first_line = path.read_text(encoding="utf-8", errors="replace").split("\n", 1)[
            0
        ]
        assert approval.observed_banner == first_line.strip(), (
            f"{path.name}: observed_banner {approval.observed_banner!r} is not the "
            f"banner line {first_line.strip()!r}"
        )
        # And it explains itself: this build is the round-7 test pin, deliberately
        # installed for the hardware session.
        assert "trial build" in approval.detail.lower(), path.name
        assert parsed.ripper_build in approval.detail, path.name


def test_the_archived_report_is_the_evidence_the_bug_shipped() -> None:
    """The bug is provable from the artifact, not only from the fork's report of it.

    The committed `.platterpus.json` was written on the rig by the shipped code, so it
    still carries the pre-fix answer — and its *detail* sentence is the confession:
    it says the ripper reported a banner **"with no build tag"** while the log's own
    first line ends in `(platterpus-fork-g9003e6f)`. Two artifacts from the same rip,
    disagreeing, both committed.

    Kept rather than regenerated because a regenerated artifact would erase the only
    hardware evidence that the wrong verdict reached a real report. What this test
    pins is that the *fixed* classifier no longer agrees with it — so if someone ever
    "fixes" the discrepancy by reverting the code instead, this fails.
    """
    import json

    reports = sorted((_REPO / "output_reference").glob("cyanrip_fork_*/*.json"))
    assert reports, "no committed fork report — nothing to cross-check"
    checked = 0
    for path in reports:
        report = json.loads(path.read_text(encoding="utf-8"))
        rip = report.get("rip") or {}
        archived = str(rip.get("ripper_handshake_approval") or "")
        if not archived:
            continue
        checked += 1
        assert archived == ha.NOT_DETERMINED, (
            f"{path.name}: archived verdict is {archived!r}. If this artifact was "
            "regenerated with the fixed code, update this test to read the new value "
            "rather than deleting it — the H2 evidence is what it is for."
        )
        assert "no build tag" in str(
            rip.get("ripper_handshake_approval_detail") or ""
        ), f"{path.name}: the archived detail no longer shows the H2 symptom"
        # The live classifier, over the log beside it, must now disagree with the
        # archive. Same rip, same bytes, different answer — that IS the fix.
        log = path.with_suffix("").with_suffix(".log")
        if not log.exists():
            continue
        parsed = parse_cyanrip_log(log.read_text(encoding="utf-8", errors="replace"))
        assert ha.approve_rip_log(parsed).verdict != archived, (
            f"{log.name}: the fixed classifier still returns the archived verdict — "
            "the H2 fix is not in effect"
        )
    assert checked, "no archived approval block found — this check examined nothing"


# --- the two independent witnesses, compared ---------------------------------
#
# `approve_ripper` reads the build tag against OUR record. The `Handshake:` line is
# what the fork's build system compiled into the BINARY. Neither is derived from the
# other — the only reason comparing them is worth anything, and the reason a build
# from an open-round tree says so permanently in a way no banner can.
#
# Our own round-7 lap-10 file told the fork "when the two disagree, the disagreement
# is the finding". Nothing compared them until this existed.

_OPEN_ROUND_NOTE = "round 7 lap 7 OPEN, verdict HOLD -- NOT a released build"


def test_the_real_forks_note_is_the_one_under_test() -> None:
    """Floor: the note used below is the artifact's, not one we invented.

    A fixture of our guess at their wording is what the H1/H5 lessons were about.
    """
    logs = _real_fork_logs()
    assert logs, "no committed fork log"
    notes = {
        parse_cyanrip_log(
            p.read_text(encoding="utf-8", errors="replace")
        ).handshake_note
        for p in logs
    }
    assert _OPEN_ROUND_NOTE in notes, (
        f"the committed logs carry {notes}, not the note these tests use"
    )


def test_approved_against_a_not_a_release_note_is_a_disagreement() -> None:
    """The dangerous direction, and the reason this is an ERROR downstream.

    We approved a build whose own compiled-in text says it came from a tree whose
    round had not closed. One of the two witnesses is wrong, and both possibilities
    are serious: the approved pin is not what we think, or the binary carries a build
    tag for a different tree (CLAUDE.md rule 12 — a build tag names a commit, not
    what was built).
    """
    message = ha.cross_check_note(ha.APPROVED, _OPEN_ROUND_NOTE)
    assert message, "an approved build claiming to be unreleased raised nothing"
    assert "disagree" in message
    assert _OPEN_ROUND_NOTE in message, "the finding does not quote the note"


def test_unapproved_against_the_same_note_is_agreement_not_a_finding() -> None:
    """The real artifact's state. It must NOT fire, or every test-pin rip cries wolf.

    This is the false-positive half, and it is the half that decides whether the
    check survives contact with a hardware session: a finding on every deliberate
    test-pin rip trains people to ignore the entry.
    """
    assert ha.cross_check_note(ha.UNAPPROVED, _OPEN_ROUND_NOTE) == ""


def test_not_determined_says_the_note_is_the_only_witness() -> None:
    """Not a disagreement — a statement about what the provenance claim rests on."""
    message = ha.cross_check_note(ha.NOT_DETERMINED, _OPEN_ROUND_NOTE)
    assert "only statement" in message
    assert _OPEN_ROUND_NOTE in message


@pytest.mark.parametrize("note", [None, "", "   "])
def test_no_note_is_no_finding(note: str | None) -> None:
    """Stock cyanrip prints no `Handshake:` line. Absence is not evidence."""
    for verdict in (ha.APPROVED, ha.UNAPPROVED, ha.NOT_DETERMINED):
        assert ha.cross_check_note(verdict, note) == ""


def test_an_approved_build_with_a_released_note_is_silent() -> None:
    """The state a closed round should produce. It must be quiet, or the check is
    a permanent finding rather than a detector."""
    assert ha.cross_check_note(ha.APPROVED, "round 8 CLOSED, released build") == ""


@pytest.mark.parametrize(
    "junk", ["(", "\x00", "OPEN" * 5000, "\n\n", "hold", "HOLD", "Not A Released Build"]
)
def test_cross_check_never_raises(junk: str) -> None:
    """It reads a dependency's prose, so the never-raises rule applies."""
    for verdict in (ha.APPROVED, ha.UNAPPROVED, ha.NOT_DETERMINED, "", "weird"):
        assert isinstance(ha.cross_check_note(verdict, junk), str)


def test_version_pair_line_names_both_versions() -> None:
    """The maintainer's ask, literally: *include what versions you both are.*"""
    line = ha.version_pair_line()
    assert __version__ in line, "our version is missing from the pair line"
    assert fork_source.FORK_EXPECTED_BANNER in line, "the ripper's build is missing"
    assert str(ha.APPROVED_BY_ROUND) in line


def test_neither_pair_line_says_cyanrip_twice() -> None:
    """**REGRESSION, in the one line whose job is to be quotable.**

    Both renderers wrote ``f"… + cyanrip {banner}"`` while every banner they are handed
    already begins ``cyanrip ``, so the maintainer-requested pair line rendered
    *"Platterpus 0.6.4b3 + cyanrip cyanrip 0.9.4-rc1 (platterpus-fork-g2f950c8)"* — in the
    Copy-diagnostics bundle, the place it is most likely to be pasted into a bug report.

    **The two tests above were green throughout, and could not have failed**: both assert
    *containment* of the banner, and `"cyanrip cyanrip 0.9.4…"` contains `"cyanrip
    0.9.4…"`. A containment assertion is structurally blind to a duplicated prefix — *can
    this check be satisfied by the wrong thing?*

    Asserted by **counting**, which is the observation that separates them, and over both
    renderers plus the shapes a banner can arrive in: a full banner, a bare build tag, and
    nothing at all.
    """
    lines = {
        "version_pair_line": ha.version_pair_line(),
        "observed/full banner": ha.observed_version_pair_line(
            "cyanrip 0.9.4-rc1+platterpus.5-beta.2 (platterpus-fork-gc5fb909)"
        ),
        "observed/bare tag": ha.observed_version_pair_line("platterpus-fork-gc5fb909"),
        "observed/none": ha.observed_version_pair_line(None),
    }
    for label, line in lines.items():
        assert line.count("cyanrip") == 1, (
            f"{label} names the tool {line.count('cyanrip')} times: {line!r}"
        )
        # And it names it AT ALL — the fix must not be "drop the word".
        assert "cyanrip" in line, f"{label} no longer says which ripper: {line!r}"
    # Floor: all four shapes were actually exercised, so this cannot pass on an empty
    # dict if the helper is ever refactored into something that returns nothing.
    assert len(lines) == 4


def test_observed_pair_line_reports_what_ran_not_what_should_have() -> None:
    """An archival log naming the approved pair while another binary produced it is
    the stale-build-tag failure with the roles swapped."""
    other = "cyanrip 0.9.4-rc1 (platterpus-fork-gdeadbee)"
    line = ha.observed_version_pair_line(other)
    assert "deadbee" in line
    assert fork_source.FORK_EXPECTED_BUILD_TAG not in line, (
        "the observed line must not quote the approved build it did not run"
    )
    assert ha.UNAPPROVED in line

    missing = ha.observed_version_pair_line(None)
    assert ha.NOT_DETERMINED in missing
    assert "no banner" in missing


# --- The RELATION between the offer and the rip verdict -------------------------
#
# docs/testing.md §5.al: two surfaces answering one question by different keys will
# disagree, and the defect lives strictly in the relation — no test of either side
# alone can express it. This is that test.


APPROVAL_RELATION_INPUTS: list[tuple[str, str]] = [
    ("the pin exactly", fork_source.FORK_PIN),
    ("the pin upper-cased", fork_source.FORK_PIN.upper()),
    ("the pin with surrounding whitespace", f"  {fork_source.FORK_PIN}  "),
    ("the pin with a -dirty suffix", f"{fork_source.FORK_PIN}-dirty"),
    # THE CASE THAT MADE THE PREDICATE EXACT rather than prefix-tolerant: a full sha
    # beginning with the pin passes `same_commit` and prints a DIFFERENT build tag.
    (
        "a full 40-char sha beginning with the pin",
        fork_source.FORK_PIN + "a" * (40 - len(fork_source.FORK_PIN)),
    ),
    ("a short prefix of the pin", fork_source.FORK_PIN[:6]),
    ("the round-8 test pin", "cb440bd"),
    ("the build the fork withdrew", "422d12a"),
    ("the empty string", ""),
    ("whitespace only", "   "),
    ("not a sha at all", "not-a-sha"),
]


@pytest.mark.parametrize(
    ("label", "commit"),
    APPROVAL_RELATION_INPUTS,
    ids=[c[0] for c in APPROVAL_RELATION_INPUTS],
)
def test_the_offer_and_the_rip_never_disagree_about_approval(
    label: str, commit: str
) -> None:
    """``approves_commit(c)`` must equal *"a rip with that build reports approved"*.

    **The property the 2026-08-18 defect violated.** The install offer decided approval
    from the manifest's round label while :func:`approve_ripper` decided it from the
    build tag, so a build could be offered as *"one our record approves"* with nothing
    to weigh and then stamp ``unapproved`` into every report, log and EAC export. Both
    modules' own tests passed the whole time; only this relation could see it.

    Parameterised over hostile inputs rather than the happy path, because the
    interesting rows are the ones where a *plausible* implementation diverges — a
    ``-dirty`` tag, and above all a full 40-character sha beginning with the pin, which
    the prefix-tolerant :func:`~platterpus.deps.fork_source.same_commit` calls the same
    commit while the binary prints a different tag.
    """
    from platterpus.handshake_approval import (
        APPROVED,
        approve_ripper,
        approved_build_tag_for,
        approves_commit,
    )

    offered = approves_commit(commit)
    banner = (
        f"cyanrip {fork_source.FORK_EXPECTED_VERSION} ({approved_build_tag_for(commit)})"
        if commit.strip()
        else f"cyanrip {fork_source.FORK_EXPECTED_VERSION}"
    )
    reported = approve_ripper(banner).verdict
    assert offered is (reported == APPROVED), (
        f"{label}: the offer says approves_commit={offered} while a rip with that build "
        f"reports {reported!r}. One of these lands in an archival record; they must be "
        f"one computation, not two agreeing opinions (docs/testing.md §5.al)."
    )


def test_the_approval_relation_is_not_vacuously_true() -> None:
    """Floor: the parameter set must contain both answers, or the relation proves nothing.

    A table of only-rejected inputs would satisfy the test above for an
    ``approves_commit`` that returns ``False`` unconditionally.
    """
    from platterpus.handshake_approval import approves_commit

    answers = {approves_commit(commit) for _, commit in APPROVAL_RELATION_INPUTS}
    assert answers == {True, False}, (
        f"the relation table produces only {answers} — it cannot distinguish a working "
        "predicate from one that always answers the same way"
    )


def test_the_pair_line_says_which_question_it_answers() -> None:
    """It names the APPROVED pair, and a reader must not take it for the installed one.

    Measured in the 2026-09-03 acceptance bundle. Its diagnostics dump opened:

        === Platterpus diagnostics ===

        Platterpus 0.6.34 + cyanrip 0.9.4-rc2+platterpus.10 (platterpus-fork-gd9c058c)
        — pair verified by handshake round 14 (approved for Platterpus 0.6.28)

    Every clause true. The session it describes ran `978f9b0` — the build under
    review — for all seven of its rips, and the folder names, the rip logs and the
    structured reports all say so. Directly under a `diagnostics` banner, a
    version pair reads as *"here is your setup"*, so the one artifact whose job is
    to be quotable in a bug report pointed at the wrong binary.

    Same shape as the offer/verdict split and the manifest round-label: two
    surfaces answering one question from different keys. The value here is right
    and worth keeping — a support reader wants the approved pair beside the
    observed one — so the fix is the label, and this test pins the label rather
    than the wording around it.
    """
    line = ha.version_pair_line()
    lowered = line.casefold()
    assert "approved pair" in lowered, (
        f"the pair line no longer says whose pair it is:\n{line}"
    )
    assert "not what is installed" in lowered, (
        "the line no longer disclaims the reading that made it misleading — a "
        f"reader under the diagnostics banner takes it for their setup:\n{line}"
    )
    # Non-triviality: it must still carry both halves it exists to name, or the
    # disclaimer would be satisfied by a line that says nothing.
    assert __version__ in line, line
    assert ha.APPROVED_BY_ROUND is not None
    assert str(ha.APPROVED_BY_ROUND) in line, line


#: The app half of the pair, as the line spells it: `Approved pair: Platterpus X + …`.
_PAIR_APP_HALF = r"^Approved pair: Platterpus (?P<app>\S+) \+ "


def test_the_approved_pair_names_the_app_the_record_approved_not_the_running_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**The round-28 Full run's diagnostics header contradicted itself.**

    Line 3 of `round28fulldiagnostics.txt` (2026-09-28, on the session branch):

        Approved pair: Platterpus 0.6.61 + cyanrip 0.9.4-rc2+platterpus.16
        (platterpus-fork-g221a1df) — verified by handshake round 27 (approved for
        Platterpus 0.6.60)

    It named the RUNNING app as half of the approved pair and then said the pair was
    approved for another. That run's own values are set here, so the test reproduces
    the sentence rather than today's constants happening to agree or differ.
    """
    monkeypatch.setattr(ha, "APPROVED_FOR_PLATTERPUS_VERSION", "0.6.60")
    line = ha.version_pair_line(app_version="0.6.61")
    half = re.match(_PAIR_APP_HALF, line)
    assert half is not None, f"the line no longer opens with the pair:\n{line}"
    assert half.group("app") == "0.6.60", (
        f"the pair's app half is {half.group('app')}, but the record approved "
        f"0.6.60 — the pair is the record's, not this installation's:\n{line}"
    )
    # The running version is still named, separately, and plainly as NOT approved.
    assert "This app is Platterpus 0.6.61, which that round did NOT approve" in line
    # The exact contradiction, by its shape: the running version never appears as a
    # half of the pair. A containment check on "0.6.61" alone would pass either way.
    assert "Platterpus 0.6.61 +" not in line, line


def test_the_running_app_clause_is_tri_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Approved, not approved, and not determined — each reads differently.

    The pair and the running app agree → it says so, with no negative in it. The
    record names no app version → *not determined*, never "did NOT approve", because
    a record that names nothing makes no claim to contradict.
    """
    monkeypatch.setattr(ha, "APPROVED_FOR_PLATTERPUS_VERSION", "0.6.60")
    same = ha.version_pair_line(app_version="0.6.60")
    assert "This app is Platterpus 0.6.60, the version that round approved." in same
    assert "NOT approve" not in same and "not determined" not in same, same

    other = ha.version_pair_line(app_version="0.6.61")
    assert "did NOT approve" in other and "not determined" not in other, other

    monkeypatch.setattr(ha, "APPROVED_FOR_PLATTERPUS_VERSION", "")
    unnamed = ha.version_pair_line(app_version="0.6.61")
    assert "not determined" in unnamed, unnamed
    assert "NOT approve" not in unnamed, (
        f"a record naming no app version was read as a refusal:\n{unnamed}"
    )
    assert "This app is Platterpus 0.6.61" in unnamed
    # Floor: the three states produced three different sentences.
    assert len({same, other, unnamed}) == 3


def test_the_default_pair_line_describes_this_build() -> None:
    """With no argument the line speaks for THIS app — the production call shape —
    and its pair half is the record's constant, whatever the running version is."""
    line = ha.version_pair_line()
    half = re.match(_PAIR_APP_HALF, line)
    assert half is not None and half.group("app") == ha.APPROVED_FOR_PLATTERPUS_VERSION
    assert f"This app is Platterpus {__version__}" in line, line
    agrees = __version__ == ha.APPROVED_FOR_PLATTERPUS_VERSION
    assert ("the version that round approved" in line) is agrees, line
    assert ("did NOT approve" in line) is (not agrees), line


#: EVERY `Handshake:` shape the fork's build can emit, DERIVED from their source
#: rather than remembered (TASKS row E1): `cyanrip@fd05b12:tools/gen-handshake-state.py:112-156`
#: builds the state, and `cyanrip@fd05b12:src/cyanrip_log.c:813-815` appends the
#: release suffix and, for a declared release, the indented disclaimer. Each row is
#: (the rendered lines, whether the binary says it is NOT a released build).
_FORK_HANDSHAKE_SHAPES: list[tuple[str, bool]] = [
    ("unknown (no handshake record found) -- NOT a released build", True),
    (
        "round 28 lap 6 closed, verdict GO -- released build\n"
        "                (declared at build time, not verified by cyanrip)",
        False,
    ),
    ("round 28 lap 6 closed, verdict GO -- NOT a released build", True),
    ("round 28 lap 3 OPEN, verdict OPEN -- NOT a released build", True),
    (
        "round 28 lap 5 OPEN, verdict GO (draft — lap not released for reading)"
        " -- NOT a released build",
        True,
    ),
]

_GOLDEN_R25_LOG = (
    Path(__file__).resolve().parents[1]
    / "docs/handshake/inbound/artifacts/round-25-lap-02-golden-reference-gbceb35d.log"
)


@pytest.mark.parametrize(
    ("shape", "says_unreleased"),
    _FORK_HANDSHAKE_SHAPES,
    ids=["unknown", "closed-released", "closed-unreleased", "open", "open-draft"],
)
def test_every_handshake_shape_the_fork_can_emit_reads_and_cross_checks(
    shape: str, says_unreleased: bool
) -> None:
    """Round 23's draft qualifier shipped in `.15` (`cyanrip@20a5aca`), and our half
    of E1 was to re-run the banner shapes through OUR code when it did: the real
    parser, on a real log, then the cross-check that reads its note.

    * the parser keeps the whole state, and for a declared release it keeps the
      disclaimer too, never only the confident half;
    * an APPROVED verdict disagrees exactly when the binary says it is not a
      released build, the draft shape included;
    * an UNAPPROVED verdict is never a finding, whatever the shape.
    """
    text = _GOLDEN_R25_LOG.read_text(encoding="utf-8")
    old = "Handshake:      round 25 lap 2 OPEN, verdict OPEN -- NOT a released build"
    assert text.count(old) == 1, "the reference log's Handshake line moved"
    parsed = parse_cyanrip_log(text.replace(old, f"Handshake:      {shape}", 1))
    note = parsed.handshake_note
    assert note is not None
    first, *rest = shape.split("\n")
    assert note.startswith(first), note
    if rest:
        assert "(declared at build time, not verified by cyanrip)" in note, note
    assert bool(ha.cross_check_note(ha.APPROVED, note)) is says_unreleased, note
    assert ha.cross_check_note(ha.UNAPPROVED, note) == ""
    assert first in ha.cross_check_note(ha.NOT_DETERMINED, note)
