"""The handshake protocol must execute, not just be written down.

``docs/cyanrip-handshake.md`` describes a bidirectional protocol: two files per
round, two verifications, no release until both are in. That was prose, and this
project's own rule is that **a rule nothing executes is not a rule**
(``docs/testing.md`` §5.m). A round came back missing a required section twice,
and both times it was caught by someone happening to notice.

``scripts/handshake.py`` makes it executable in both directions — emit our
outbound file with every required section, validate their inbound one — and this
file holds it to the same bar the protocol holds us to.

The assertions that matter most are the ones proving the checker can **fail**.
A validator that always returns "fine" is decoration, and it is the specific
shape of decoration that gets trusted for a year before anyone tests it.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Final

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = _REPO_ROOT / "scripts" / "handshake.py"
_PROTOCOL = _REPO_ROOT / "docs" / "cyanrip-handshake.md"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("handshake", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def hs() -> ModuleType:
    return _load()


def test_announce_refuses_a_lap_whose_BODY_still_says_it_is_held(
    hs: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """REGRESSION (cyanrip fork, round 22 lap 3 §H1): released header, held body.

    Our round-22 lap 2 declared ``HANDSHAKE-READY-TO-READ: yes`` on line 9 and, on
    line 283 — its §F, **the section a reader opens to find out whether they may
    read it** — still said *"This lap is HELD: HANDSHAKE-READY-TO-READ reads no"*.
    Both gates read the field, so nothing mis-parsed; the exposure is the human,
    and the half a human reads was the stale one.

    **The cause is ``announce_lap`` itself**, which rewrites the declaration and
    leaves the prose. So this is not a mistake a careful author avoids — it is a
    thing the tool does to any lap that restates the field, which is why the check
    belongs in the tool and at the moment of release, when one sentence can still
    be fixed.
    """
    lap = tmp_path / "outbound" / "round-30-lap-02.md"
    lap.parent.mkdir(parents=True)
    lap.write_text(
        "HANDSHAKE-READY-TO-READ: no — held\n"
        "HANDSHAKE-ROUND: 30\n"
        "\n---\n\n"
        "## F. Where to read this\n\n"
        "**This lap is HELD**: `HANDSHAKE-READY-TO-READ` reads `no` until our\n"
        "operator announces it.\n",
        encoding="utf-8",
    )
    before = lap.read_text(encoding="utf-8")

    assert hs.announce_lap(lap) == 2, "a self-contradicting lap must not release"

    err = capsys.readouterr().err
    assert "declares itself HELD in its own body" in err
    # Assert it quotes the SENTENCE, not that it reports a particular line number.
    # The operator has to find and rewrite one sentence in a 20 KB document; a bare
    # "this lap contradicts itself" would be a true message they cannot act on.
    assert "This lap is HELD" in err, f"the offending sentence must be quoted: {err}"
    assert "line " in err, f"and located: {err}"
    assert lap.read_text(encoding="utf-8") == before, (
        "a refused announce must change nothing — a partial release is worse than "
        "none, because the declaration would then be the half that is wrong"
    )


def test_announce_releases_the_very_lap_that_REPORTS_the_held_body_defect(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The first version of this guard refused the lap that reports the defect.

    **Found by running it, within the hour, on round-22 lap 4** — the lap whose
    whole subject is the fork's §H1. It quotes lap 2's offending sentence three
    times while explaining the fix, and every quotation read as a fresh claim, so
    `--announce` refused a lap that asserts nothing of the kind.

    That is ``CLAUDE.md``'s *"a declaration is what a file states, never what it
    quotes … a format's own documentation is the likeliest place to trip its
    parser"* — the rule this repo already holds for wire fields via
    ``_strip_fences`` — arriving inside a parser written the same hour and not
    applying it.

    **The narrowness test above did not cover this**, because it covers discussing
    OTHER laps; the uncovered case was a lap quoting ITSELF. Two different false
    alarms, and only one had a test.
    """
    lap = tmp_path / "outbound" / "round-30-lap-06.md"
    lap.parent.mkdir(parents=True)
    lap.write_text(
        "HANDSHAKE-READY-TO-READ: no — held\n"
        "\n---\n\n"
        "## Corrections\n\n"
        'Our lap 2 said *"This lap is HELD"* in its §F while its header declared\n'
        "`yes`, which is the defect you found. The offending text was\n"
        "`HANDSHAKE-READY-TO-READ` reads `no` and it is corrected here.\n\n"
        "> This lap is HELD: HANDSHAKE-READY-TO-READ reads no\n\n"
        "```\n"
        "**This lap is HELD**\n"
        "```\n",
        encoding="utf-8",
    )

    assert hs.announce_lap(lap) == 0, (
        "a lap that QUOTES the defect it reports must still release — refusing it "
        "makes the finding unreportable, which is worse than the finding"
    )
    assert hs.ready_to_read(lap.read_text(encoding="utf-8")) is True


def test_announce_releases_a_lap_with_no_separator_whose_held_value_is_bare_no(
    hs: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """REGRESSION (2026-10-11, our round 31 lap 5): no `---`, and the field reads `no`.

    The body scan starts after a `---` separator, and our laps since round 25 have
    none, so it scanned the header too. The skeleton's `no — not announced` slipped
    past through the pattern's lookahead, but a bare `no` refused its own announce:
    the guard flagged the one line `--announce` exists to rewrite. The other half
    must still hold, or this is an exemption: a held claim in the body refuses.
    """
    lap = tmp_path / "outbound" / "round-31-lap-05.md"
    lap.parent.mkdir(parents=True)
    lap.write_text(
        "HANDSHAKE-READY-TO-READ: no\n\n## Verdict\n\nGO.\n", encoding="utf-8"
    )
    assert hs.announce_lap(lap) == 0, capsys.readouterr().err
    assert hs.ready_to_read(lap.read_text(encoding="utf-8")) is True

    held = tmp_path / "outbound" / "round-31-lap-06.md"
    held.write_text(
        "HANDSHAKE-READY-TO-READ: no\n\n## Status\n\nThis lap is HELD until Monday.\n",
        encoding="utf-8",
    )
    assert hs.announce_lap(held) == 2
    assert "declares itself HELD" in capsys.readouterr().err


def test_announce_still_releases_a_lap_that_only_DISCUSSES_held_laps(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The narrowing has to be narrow, or it gets switched off rather than obeyed.

    A lap legitimately talks about held laps — its own ``-OBSERVED`` cell, the
    peer's drafts, the rule itself. A check that fired on the word "held" would
    refuse almost every lap we write, and a gate that cries wolf is removed. This
    pins that the refusal keys on a claim about **this** lap's own state.
    """
    lap = tmp_path / "outbound" / "round-30-lap-04.md"
    lap.parent.mkdir(parents=True)
    lap.write_text(
        "HANDSHAKE-READY-TO-READ: no — held\n"
        "HANDSHAKE-INBOUND-OBSERVED: none — we hold no unreleased lap of yours.\n"
        "\n---\n\n"
        "We observed your held lap 4 before release and recorded its digest.\n",
        encoding="utf-8",
    )

    assert hs.announce_lap(lap) == 0
    assert hs.ready_to_read(lap.read_text(encoding="utf-8")) is True


def _closing(**overrides: str | None) -> str:
    """A complete §5 closing header. ``None`` omits a field.

    Needed since conformance row C9: a close requires the four identity fields as
    well as the close set, so a bare `HANDSHAKE-VERDICT: GO` no longer closes a
    non-grandfathered round. Built from a dict so a future required field is added
    in one place rather than in every fixture that happens to close a round.
    """
    fields: dict[str, str | None] = {
        "HANDSHAKE-PROTOCOL": "2",
        "HANDSHAKE-ROUND": "9",
        "HANDSHAKE-LAP": "1",
        "HANDSHAKE-FROM": "platterpus",
        "HANDSHAKE-VERDICT": "GO",
        "HANDSHAKE-APP-VERSION": "platterpus 0.6.4",
        "HANDSHAKE-RIPPER-VERSION": "cyanrip 0.9.4-rc1 (platterpus-fork-gabc1234)",
        "HANDSHAKE-PIN": "abc1234",
        "HANDSHAKE-PEER-VERDICT": "GO",
        "HANDSHAKE-OUR-VERSION": "platterpus/0.6.4",
        "HANDSHAKE-OUR-PIN": "def5678",
        "HANDSHAKE-PEER-VERSION": "0.9.4-rc1+platterpus.4",
        "HANDSHAKE-PEER-PIN": "abc1234",
        # WHAT THE LAP HOLDS, AND THE LEDGER (2026-09-25). Every real lap from round 9
        # on carries INBOUND-HELD (row C23), and every one since round 22 the other
        # two; the stand-in carried none of them, which was invisible while the gate
        # read none of them. Once it did, this stand-in stopped closing — the gate was
        # right and the stand-in was more permissive than the record it stands for.
        # WHO IT IS FROM AND TO (row C25), read by the gate since 2026-12-24. Every real
        # lap since round 19 carries the four; the addressee follows the sender (C26).
        "HANDSHAKE-FROM-REPO": "https://github.com/rmccann-hub/Platterpus",
        "HANDSHAKE-FROM-COMMIT": "def5678",
        "HANDSHAKE-TO-REPO": "https://github.com/rmccann-hub/cyanrip",
        "HANDSHAKE-TO-VERSION": "cyanrip 0.9.4-rc1+platterpus.4",
        "HANDSHAKE-INBOUND-HELD": "none",
        "HANDSHAKE-INBOUND-OBSERVED": "none",
        "HANDSHAKE-AGREED-CHANGES": "none",
        # Long enough to clear the evidence floor, because the FIXTURE WAS THINNER
        # THAN THE REAL RECORDS: it read "the suite, on the pair above" — 28
        # characters that name nothing — and six close/status tests depended on that
        # passing. When `evidence_blockers` started refusing content-free evidence
        # (2026-08-18) they went red, which is the right way round: the gate was
        # correct and the stand-in was more permissive than the product. CLAUDE.md,
        # "what does my stand-in do that the real thing does not?"
        "HANDSHAKE-TESTED": (
            "the full suite on the pair above, green under CI's import path with "
            "PYTEST_EXIT read from pytest's own status. NOT tested: any drive."
        ),
    }
    fields.update(overrides)
    # Row C26: a lap from the fork is addressed to us, unless the test says otherwise.
    if (
        fields.get("HANDSHAKE-FROM") == "cyanrip-fork"
        and "HANDSHAKE-TO-REPO" not in overrides
    ):
        fields["HANDSHAKE-FROM-REPO"], fields["HANDSHAKE-TO-REPO"] = (
            fields["HANDSHAKE-TO-REPO"],
            fields["HANDSHAKE-FROM-REPO"],
        )
    return "\n".join(f"{k}: {v}" for k, v in fields.items() if v is not None) + "\n"


def _body(hs: ModuleType, section: object) -> str:
    """Filler long enough to clear the length floor, containing the section's
    own subject keywords.

    The keywords are what makes this a *complete* file under the round-6 rule:
    a heading lettered §G over 300 characters of `xxxx` is not a revert-proof
    section, and the checker now says so. Padding with the subject rather than
    with `x` keeps this fixture honest instead of teaching the product that
    filler counts as content.
    """
    subject = " ".join(getattr(section, "keywords", ()) or ("content",))
    return (subject + " ") * 4 + "x" * (hs.MIN_SECTION_CHARS + 250)


def _complete_inbound(hs: ModuleType) -> str:
    """A file that satisfies every rule, built from the spec itself.

    Built from ``INBOUND_SECTIONS`` rather than hand-written so that adding a
    required section cannot leave this fixture quietly incomplete — the
    "positive control" stays positive by construction.
    """
    return "# cyanrip → Platterpus\n\n" + "\n\n".join(
        f"## {s.key}\n\n{_body(hs, s)}" for s in hs.INBOUND_SECTIONS
    )


# --- the checker can pass, and more importantly can fail ---------------------


def test_a_complete_file_passes(hs: ModuleType, tmp_path: Path) -> None:
    """The positive control. Without it, every failure below could be the
    checker rejecting everything."""
    path = tmp_path / "round.md"
    path.write_text(_complete_inbound(hs), encoding="utf-8")
    assert hs.check_inbound(path) == []


@pytest.mark.parametrize("dropped", [s.key for s in _load().INBOUND_SECTIONS])
def test_dropping_any_single_section_is_caught(
    hs: ModuleType, tmp_path: Path, dropped: str
) -> None:
    """Swept over every section, not spot-checked on one. A checker that
    enforced eight of ten would look identical from the outside."""
    text = "# cyanrip → Platterpus\n\n" + "\n\n".join(
        f"## {s.key}\n\n{_body(hs, s)}" for s in hs.INBOUND_SECTIONS if s.key != dropped
    )
    path = tmp_path / "round.md"
    path.write_text(text, encoding="utf-8")
    problems = hs.check_inbound(path)
    assert any(f"§{dropped}" in p for p in problems), (
        f"dropping §{dropped} was not reported: {problems}"
    )


def test_a_section_present_but_empty_is_caught(hs: ModuleType, tmp_path: Path) -> None:
    """The failure worse than a missing section: a heading with nothing under
    it passes a naive "is the heading there" check while telling us nothing."""
    section_f = next(s for s in hs.INBOUND_SECTIONS if s.key == "F")
    text = _complete_inbound(hs).replace(
        f"## F\n\n{_body(hs, section_f)}",
        # Long enough to carry the subject (so the ABSENT floor does not fire
        # instead) yet under the length floor — the "heading with nothing real
        # under it" case this test is named for.
        "## F\n\nverified: TODO",
    )
    path = tmp_path / "round.md"
    path.write_text(text, encoding="utf-8")
    problems = hs.check_inbound(path)
    assert any("§F" in p and "present but" in p for p in problems), problems


def test_a_silent_null_case_is_caught_for_the_explicit_sections(
    hs: ModuleType, tmp_path: Path
) -> None:
    """§D (log-format delta) and §H (found in our output) are the two where
    silence and "nothing to report" are indistinguishable, and only one of those
    is safe. A short, non-committal section must be rejected."""
    explicit = [s.key for s in hs.INBOUND_SECTIONS if s.must_be_explicit]
    assert len(explicit) >= 2, "the must-be-explicit set collapsed"
    for key in explicit:
        section = next(s for s in hs.INBOUND_SECTIONS if s.key == key)
        # ONE keyword, not all of them. §H's keyword list literally contains
        # "nothing found", which is also an `_EXPLICIT_NOTHING` phrase — joining
        # the whole list made this fixture assert the null case it was supposed
        # to be withholding, and the test passed for the wrong reason.
        text = _complete_inbound(hs).replace(
            f"## {key}\n\n{_body(hs, section)}",
            f"## {key}\n\n{section.keywords[0]}: we looked at this "
            f"area during the round and moved on.",
        )
        path = tmp_path / f"round-{key}.md"
        path.write_text(text, encoding="utf-8")
        assert any(f"§{key}" in p for p in hs.check_inbound(path)), (
            f"§{key} trailed off without stating the null case and was accepted"
        )


def test_an_explicit_nothing_is_accepted(hs: ModuleType, tmp_path: Path) -> None:
    """The other half: "no changes" *is* a complete answer and must not be
    nagged, or the check trains people to pad sections with filler."""
    section_d = next(s for s in hs.INBOUND_SECTIONS if s.key == "D")
    text = _complete_inbound(hs).replace(
        f"## D\n\n{_body(hs, section_d)}",
        "## D\n\nNo changes to the log format this round. Byte-identical to round 3.",
    )
    path = tmp_path / "round.md"
    path.write_text(text, encoding="utf-8")
    assert not any("§D" in p for p in hs.check_inbound(path)), hs.check_inbound(path)


# --- robustness: a validator that crashes is a validator people stop running --


@pytest.mark.parametrize(
    "content", ["", "   \n\n  ", "#" * 5000, "\x00\x01", "no headings at all"]
)
def test_it_reports_rather_than_raising(
    hs: ModuleType, tmp_path: Path, content: str
) -> None:
    path = tmp_path / "round.md"
    path.write_text(content, encoding="utf-8")
    problems = hs.check_inbound(path)
    assert isinstance(problems, list)
    assert problems, "a file with no sections must produce problems, not silence"


def test_a_missing_file_is_reported_not_raised(hs: ModuleType, tmp_path: Path) -> None:
    assert hs.check_inbound(tmp_path / "nope.md")


def test_heading_decoration_does_not_matter(hs: ModuleType, tmp_path: Path) -> None:
    """The fork is a different project with its own habits. Rejecting a complete
    file over `### §A —` vs `## A` would be theatre, and would get the checker
    switched off."""
    styles = ["## {k}", "### §{k} — Title", "## {k}. Title", "**{k}**"]
    text = "# r\n\n" + "\n\n".join(
        styles[i % len(styles)].format(k=s.key) + f"\n\n{_body(hs, s)}"
        for i, s in enumerate(hs.INBOUND_SECTIONS)
    )
    path = tmp_path / "round.md"
    path.write_text(text, encoding="utf-8")
    assert hs.check_inbound(path) == []


# --- the outbound half --------------------------------------------------------


def test_our_own_skeleton_satisfies_our_own_outbound_spec(hs: ModuleType) -> None:
    """The emitter and the outbound checker must agree, or we ship a skeleton
    that our own rules reject."""
    assert hs.check_outbound(hs.emit_outbound(99)) == []


def test_the_emitted_skeleton_declares_every_required_wire_field(
    hs: ModuleType, tmp_path: Path
) -> None:
    """**REGRESSION. The generator emitted a file our own header check refuses.**

    `--emit 9 > f && --check f` reported *"missing required field HANDSHAKE-PROTOCOL
    (§3)"* — the first entry in `REQUIRED_WIRE_FIELDS`, absent from the emitter's
    hand-maintained header list in the same module. `check_outbound` did not catch it
    because it sweeps *sections*, not the wire header, so the existing
    "our skeleton satisfies our own spec" test was green throughout.

    The instructive part is where it happened: `handshake_filename` exists because a
    hand-typed *name* is a third description of a fact the header declares. The header
    that instruction points at was itself hand-typed, three definitions away from the
    tuple that says what it must contain.

    **Derived from `REQUIRED_WIRE_FIELDS`, so adding a required field cannot silently
    skip the emitter** — and asserted through `check_wire_header`, the real checker,
    rather than by string-matching the field names, so it is the production judgement
    that has to be satisfied.
    """
    skeleton = hs.emit_outbound(9)
    for field in hs.REQUIRED_WIRE_FIELDS:
        assert f"\n{field}: " in f"\n{skeleton}", (
            f"the emitted skeleton does not declare {field}, which §3 requires of "
            "every file — our own --check would refuse what our own --emit produced"
        )
    # Floor: the loop above passes trivially if the tuple is empty.
    assert len(hs.REQUIRED_WIRE_FIELDS) >= 8, hs.REQUIRED_WIRE_FIELDS

    # And through the real checker, on a canonically-named file so the round agrees.
    path = tmp_path / hs.handshake_filename(9, 1)
    path.write_text(skeleton, encoding="utf-8")
    problems = hs.check_wire_header(path, expect_from="platterpus")
    assert problems == [], problems


def test_the_skeleton_carries_the_inbound_spec_inline(hs: ModuleType) -> None:
    """The fork does not have this repo, so linking to the spec is useless. Every
    required inbound section must appear in the file we actually send."""
    skeleton = hs.emit_outbound(99)
    for section in hs.INBOUND_SECTIONS:
        assert f"**{section.key}**" in skeleton, (
            f"§{section.key} not in the outbound spec"
        )


def test_the_spec_we_send_is_the_spec_we_enforce(hs: ModuleType) -> None:
    """The asymmetry that rots a protocol: asking for a section nobody checks, or
    checking one nobody was asked for. Both come from one list, and this pins that
    they still do: one LSL `NOTE` per section in the skeleton we send, since a
    table is not LSL (TASKS R381)."""
    skeleton = hs.emit_outbound(99)
    spec = skeleton.split("## The return-file spec\n", 1)[1].split("\n## ", 1)[0]
    notes = re.findall(r"^S\d+ NOTE: \*\*(\w+)\*\* ([^:]+): (.+)$", spec, re.M)
    assert [key for key, _title, _why in notes] == [
        s.key for s in hs.INBOUND_SECTIONS
    ], notes
    for (_key, title, why), section in zip(notes, hs.INBOUND_SECTIONS, strict=True):
        assert title == section.title and why.startswith(section.why), (title, why)


def test_the_round_4_outbound_we_actually_sent_is_complete(hs: ModuleType) -> None:
    """Not the skeleton — the real file. A generator that passes its own check
    proves nothing about what a human then wrote."""
    real = _REPO_ROOT / "docs" / "handshake" / "outbound" / "round-4.md"
    if not real.exists():
        pytest.skip("round-4 outbound not recorded")
    assert hs.check_outbound(real.read_text(encoding="utf-8")) == []


# --- the protocol doc and the tool must not drift -----------------------------


def test_every_enforced_section_appears_in_the_protocol_doc(hs: ModuleType) -> None:
    """The doc is what a human reads and the script is what runs. If they
    disagree, the one that runs wins silently — so they are pinned together."""
    doc = _PROTOCOL.read_text(encoding="utf-8")
    for section in hs.INBOUND_SECTIONS:
        assert f"**{section.key}**" in doc, (
            f"§{section.key} is enforced by scripts/handshake.py but is not in "
            f"{_PROTOCOL.name} — a reader following the doc would send an "
            f"incomplete file and only find out from the checker"
        )


def test_the_protocol_doc_names_the_checker(hs: ModuleType) -> None:
    """So the next person reading the doc knows the tool exists at all."""
    doc = _PROTOCOL.read_text(encoding="utf-8")
    assert "scripts/handshake.py" in doc


def test_the_section_list_is_not_trivially_small(hs: ModuleType) -> None:
    """Floor. Every sweep above is "for each section", which an empty list
    satisfies perfectly."""
    assert len(hs.INBOUND_SECTIONS) >= 8
    assert len(hs.OUTBOUND_SECTIONS) >= 6
    assert len({s.key for s in hs.INBOUND_SECTIONS}) == len(hs.INBOUND_SECTIONS)


# --- round status -------------------------------------------------------------


def test_status_reports_an_incomplete_round_as_open(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The release gate, exercised against a CONSTRUCTED state.

    The first version of this asserted "round 4 is OPEN" against the real
    `docs/handshake/` — and then round 4 closed, and the test failed on
    progress. A test that pins today's state is not testing the logic; it is
    testing the calendar. `round_status` takes a root so both branches can be
    driven deterministically.
    """
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
    (tmp_path / "outbound" / "round-9.md").write_text("sent", encoding="utf-8")
    (tmp_path / "inbound" / "round-9.md").write_text("back", encoding="utf-8")

    lines = hs.round_status(tmp_path)
    assert any(ln.startswith("round-9") and ln.endswith("OPEN") for ln in lines), lines
    assert any("do not switch the pin" in ln for ln in lines), (
        "an open round must say the release is blocked; that sentence IS the gate"
    )


def test_status_reports_a_complete_round_as_closed(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The other branch. Without it, "reports OPEN" could be satisfied by a
    function that reports OPEN unconditionally."""
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "round-9.md").write_text("x", encoding="utf-8")
    # The verification must DECLARE a verdict; presence alone no longer closes a
    # round (see `test_a_verification_that_holds_does_not_close_the_round`).
    (tmp_path / "verified" / "round-9.md").write_text(_closing(), encoding="utf-8")
    (tmp_path / "inbound" / "round-9.md").write_text(_closing(), encoding="utf-8")

    lines = hs.round_status(tmp_path)
    assert any(ln.startswith("round-9") and ln.endswith("CLOSED") for ln in lines)
    assert not any("do not switch the pin" in ln for ln in lines)


def test_the_verification_is_what_closes_a_round(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Step 5 is the one that gets skipped, so it is the one pinned: sent and
    returned is NOT enough, and the missing piece must be ours."""
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
    (tmp_path / "outbound" / "round-9.md").write_text("x", encoding="utf-8")
    (tmp_path / "inbound" / "round-9.md").write_text(_closing(), encoding="utf-8")
    assert hs.round_status(tmp_path)[0].endswith("OPEN")

    (tmp_path / "verified" / "round-9.md").write_text(_closing(), encoding="utf-8")
    assert hs.round_status(tmp_path)[0].endswith("CLOSED")


def test_no_rounds_at_all_is_reported_not_silently_fine(
    hs: ModuleType, tmp_path: Path
) -> None:
    """An empty record must not read as "everything is closed"."""
    lines = hs.round_status(tmp_path)
    assert lines and "no handshake rounds" in lines[0]


#: Rounds our record shows OPEN **only because we do not hold the lap that closes
#: them** — our half is `GO`, the peer's closing lap has not reached us.
#:
#: **A ratchet: it may shrink, never grow, and every entry carries the reason.**
#: This is not an exemption from the rule above; it is the protocol v3 §4a
#: `RECONCILE` state written down. The two sides demonstrably hold different
#: records, and the honest report is "open on our record, closed on theirs" —
#: not a silent pass and not a red suite for a state the spec explicitly defines.
#:
#: **Guarded so it cannot hide a genuinely open round**: the test below asserts,
#: for every entry, that OUR newest lap in that round already declares `GO`. An
#: entry for a round where we still have work to do fails, which is the whole
#: difference between "waiting on them" and "waiting on us".
#: **Empty, and it should stay that way.** Round 13's entry lived here for exactly
#: one round: our lap 7 declared GO/GO, their newest round-13 file we held was lap
#: 6 whose `HANDSHAKE-PEER-VERDICT: HOLD` was true when written, and their closing
#: lap 8 had been written but never sent. We asked for it in round-14 lap 2 §H;
#: it arrived in their round-14 lap 3 envelope and `--status` now reports round 13
#: CLOSED, so the entry is retired the moment it stopped being true rather than
#: left as a standing exemption. Their own account of why it went missing is worth
#: keeping: *"a lap with nothing attached is exactly the one that gets forgotten"*
#: — lap 8 was a closing lap with no artifacts, so no envelope was ever built for
#: it, and the one-file transport rule only fires when there is a file to carry.
_AWAITING_PEER_CLOSE: dict[int, str] = {}


def test_every_awaiting_peer_close_entry_is_waiting_on_them_not_on_us() -> None:
    """The guard on the ratchet above, and it is the part that matters.

    Without it, `_AWAITING_PEER_CLOSE` is a place to park any round that will not
    close — including one held open by our own unfinished work. So each entry must
    show OUR newest lap in that round already declaring `GO`: we have done our
    half, and only the peer's file is missing.
    """
    for round_number, reason in _AWAITING_PEER_CLOSE.items():
        ours = sorted(
            (
                p
                for p in (_REPO_ROOT / "docs" / "handshake" / "verified").glob("*.md")
                if f"HANDSHAKE-ROUND: {round_number}\n" in p.read_text(encoding="utf-8")
            ),
            key=lambda p: p.name,
        )
        assert ours, f"round {round_number} has no verification file of ours at all"
        newest = ours[-1].read_text(encoding="utf-8")
        assert "\nHANDSHAKE-VERDICT: GO" in f"\n{newest}", (
            f"round {round_number} is listed as awaiting the peer, but our own "
            f"newest lap ({ours[-1].name}) does not declare GO — we are the ones "
            "holding it open"
        )
        assert len(reason) > 80, (
            f"round {round_number}'s reason is too short to be a reason"
        )


def test_the_real_record_has_no_round_left_open_behind_a_closed_one(
    hs: ModuleType,
) -> None:
    """The actual repo state — asserted as well-formedness, not as "all closed".

    **This test used to assert every round was closed, and that was wrong in the
    same way its own predecessor was wrong.** The predecessor pinned "round 4 is
    OPEN" and failed when round 4 closed; this one failed the moment round 5 was
    *opened*. A round is open by definition between sending our file and sending
    our verification, so a test forbidding that reddens CI for ordinary work —
    and, worse, it was the *only* thing enforcing "no release while a round is
    open", which meant the rule was enforced where releases do not happen and
    not where they do. The release gate now lives in `release.yml` (via
    `handshake.py --release-gate`), where it belongs.

    What is still worth asserting is the shape the record must always have: an
    open round may only be the **newest** one. A round left open *behind* a
    closed one is the real bug this file was written for — round 3 was never
    verified back while round 4 closed, and nothing noticed.
    """
    lines = hs.round_status()
    rounds = [ln for ln in lines if ln.startswith("round-")]
    assert len(rounds) >= 4, "the correspondence record has shrunk"

    def number(line: str) -> int:
        return int(line.split(":")[0].removeprefix("round-"))

    ordered = sorted(rounds, key=number)
    open_numbers = [number(ln) for ln in ordered if ln.endswith("OPEN")]
    newest = number(ordered[-1])
    stale = [n for n in open_numbers if n != newest and n not in _AWAITING_PEER_CLOSE]
    assert not stale, (
        "a handshake round is open behind a newer one, which is how round 3 went "
        f"unverified while round 4 closed: round(s) {stale} open, newest is {newest}"
    )
    # Floor: an all-CLOSED record must not make this vacuous. Every round needs a
    # file from us, or the record has a hole rather than a state.
    #
    # **`sent=yes` is the wrong shape for that, and protocol v3 §1a is why.** It
    # asks for an *outbound* file, which assumed we open every round. The provider
    # opens — "only the provider can mint the unit of work" — so a round cyanrip
    # opens has no outbound file of ours and never will; our contribution to it is
    # a verification. Round 9 is the first such round and this assertion failed on
    # it, correctly reporting a hole that is not one.
    #
    # What the floor actually wants is that *we participated*: an outbound file OR
    # a verification. A round with neither is the hole it was written to catch.
    #
    # **The NEWEST round is exempt, and only the newest.** When the provider opens
    # a round, there is a real interval between filing their opener and sending our
    # reply — and during it we have neither an outbound file nor a verification, so
    # the assertion below fired on the ordinary state of a round in progress. It
    # did, on round 15, for a record that had nothing wrong with it. A gate whose
    # failure state is "work is underway" is a gate that gets ignored.
    #
    # Scoped to the newest round on purpose: an older round in this state is the
    # round-3 hole this test exists for, and stays a failure. The exemption also
    # requires their file to be present (`returned=yes`), so "no files at all" is
    # still a hole — otherwise the exemption would swallow the floor it sits under,
    # which is *"can this check be satisfied by finding nothing?"* arriving through
    # the exemption rather than the assertion.
    holes = [
        ln
        for ln in rounds
        if "sent=yes" not in ln
        and "we-verified=yes" not in ln
        and not (number(ln) == newest and "returned=yes" in ln)
    ]
    assert not holes, (
        "a round exists that we neither opened nor answered: " + "; ".join(holes)
    )


def test_the_release_gate_permits_and_names_every_open_round(
    hs: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Protocol v8 §6b (E1, E9): a release is permitted with a round open, and the
    gate prints every open round first, so the release is never quiet.

    **What this replaced, and why it still has teeth.** Until 2026-10-11 this test
    asserted the gate REFUSED in each state below. Under v8 it permits in all of
    them, so an exit code alone would be a check that cannot fail. What can fail is
    the PRINTING: every open state must name round 9 on stderr, and the closed
    state must not, and must say so on stdout. Exercised through `main` so it is
    the code path the release workflow runs.
    """
    (tmp_path / "outbound").mkdir()
    (tmp_path / "inbound").mkdir()
    (tmp_path / "verified").mkdir()
    # Round 9, deliberately: rounds 1-3 are grandfathered past the verdict
    # requirement (`RETROSPECTIVE_ROUNDS`), so building this scenario on round 1
    # would exercise the exemption instead of the gate.
    (tmp_path / "outbound" / "round-9.md").write_text("x", encoding="utf-8")
    monkeypatch.setattr(hs, "HANDSHAKE_DIR", tmp_path)
    # Pin CURRENT_ROUND to the fixture's own world, or the gate enumerates every
    # round up to the REAL current one and reports rounds with no files here.
    monkeypatch.setattr(hs, "CURRENT_ROUND", 9)

    def permitted_and_named_open() -> None:
        capsys.readouterr()
        assert hs.main(["--release-gate"]) == 0
        captured = capsys.readouterr()
        assert "round-9:" in captured.err and "OPEN" in captured.err, captured.err
        assert "release allowed with a round OPEN" in captured.err, captured.err

    # Sent, nothing back.
    permitted_and_named_open()
    # Their return arrives but we have not verified it.
    (tmp_path / "inbound" / "round-9.md").write_text(_closing(), encoding="utf-8")
    permitted_and_named_open()
    # Our verification exists but declares no verdict.
    verified = tmp_path / "verified" / "round-9.md"
    verified.write_text("x", encoding="utf-8")
    permitted_and_named_open()
    # A verification that HOLDS is not a close (the round-7 case).
    verified.write_text(_closing(**{"HANDSHAKE-VERDICT": "HOLD"}), encoding="utf-8")
    permitted_and_named_open()

    # Both directions done AND both verdicts GO: closed, and nothing named open.
    verified.write_text(_closing(), encoding="utf-8")
    capsys.readouterr()
    assert hs.main(["--release-gate"]) == 0
    captured = capsys.readouterr()
    assert "every round is closed" in captured.out, captured.out
    assert "round-9:" not in captured.err, captured.err


def test_the_release_workflow_actually_calls_the_gate() -> None:
    """The wiring, not the gate: grep for the call site rather than believing the
    subcommand runs (CLAUDE.md rule 9's lesson, applied to a workflow).

    **From protocol v8 the gate prints and does not refuse** (§6b, E1, E9), so
    what refuses a release for its suite is THE CI GATE, and that is asserted here
    too: §6b's *"whenever its whole suite passes on the release commit"* is only
    true while that step exists and runs before the build. A wiring test that
    checked only the printing step would pass with nothing left able to refuse.
    """
    workflow = (
        Path(__file__).resolve().parents[1] / ".github" / "workflows" / "release.yml"
    ).read_text(encoding="utf-8")
    call = 'python scripts/handshake.py --release-gate --tag "$TAG"'
    assert call in workflow, "the handshake record is no longer printed with the tag"
    assert workflow.index(call) < workflow.index("Build the AppImage")
    # The suite half of §6b: the step that asks GitHub for the release commit's own
    # check runs and refuses a failed one.
    assert "# THE CI GATE." in workflow, "the CI gate's step is gone from release.yml"
    assert workflow.index("# THE CI GATE.") < workflow.index("Build the AppImage")


def test_the_release_workflows_handshake_step_runs_as_written(tmp_path: Path) -> None:
    """Run the step's own `run:` line, not a paraphrase of it.

    Protocol v8 made the step one call, and no release had run it when it landed
    (2026-10-11). Executed here from the workflow text, with the workflow's `TAG`
    variable set, so a typo in the flags, a renamed subcommand or a non-zero exit
    on today's record fails a commit rather than a release.
    """
    workflow = (
        Path(__file__).resolve().parents[1] / ".github" / "workflows" / "release.yml"
    ).read_text(encoding="utf-8")
    match = re.search(
        r"- name: Handshake record[^\n]*\n(?:\s+[^\n]*\n)*?\s+run: (?P<cmd>[^\n]+)\n",
        workflow,
    )
    assert match is not None, "the handshake step or its run: line is gone"
    command = match.group("cmd")
    assert "--release-gate" in command, command
    result = subprocess.run(  # a line we just read out of our own repo
        ["sh", "-c", command.replace("python ", f"{sys.executable} ", 1)],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "TAG": "v0.0.0-test"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, (result.stdout[-2000:], result.stderr[-2000:])
    assert "handshake:" in result.stdout + result.stderr, "the step printed nothing"


@pytest.mark.parametrize(
    ("tag", "prerelease"),
    [
        ("v0.6.14", True),  # every tag in the project's history so far
        ("v0.6.14b3", True),
        ("v1.0.0", False),  # the first tag that publishes as a stable release
        ("v1.0.1b1", True),  # the shape the gate's old list once disagreed about
        ("v1.2.3-rc1", True),
        ("v10.0.0", False),  # `v1*` must not accidentally match `v0.*`
    ],
)
def test_the_tag_routing_is_run_not_read(tag: str, prerelease: bool) -> None:
    """Execute the publish step's `case` statement instead of reasoning about globs.

    Shell pattern matching is easy to read wrongly (`v0.*` versus `v10.0.0` is one
    character from being a bug), so the block is extracted from the workflow and
    run by `sh`. Until protocol v8 a second `case` block routed the handshake gate
    on the same list and a test diffed the two; v8 retired that routing (§6b, E1),
    so this is the one list left, and it decides whether GitHub publishes a tag
    as a pre-release.
    """
    workflow = (
        Path(__file__).resolve().parents[1] / ".github" / "workflows" / "release.yml"
    ).read_text(encoding="utf-8")
    block = re.search(r'(case "\$TAG" in\n.*?PRERELEASE=.*?esac)', workflow, re.S)
    assert block is not None, "the publish step's `case` block is gone from release.yml"
    script = block.group(1) + '\necho "PRERELEASE=[$PRERELEASE]"'
    result = subprocess.run(  # text we just read out of our own repo
        ["sh", "-c", script],
        env={"TAG": tag, "PATH": os.environ.get("PATH", "")},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    chosen = result.stdout.strip()
    assert chosen in ("PRERELEASE=[--prerelease]", "PRERELEASE=[]"), chosen
    assert (chosen == "PRERELEASE=[--prerelease]") is prerelease, (
        f"tag {tag} published as {chosen!r}; expected "
        f"{'a pre-release' if prerelease else 'a stable release'}"
    )


# --- the round-6 lesson: the gate that guards the handshake had never been -----
# --- asked "can this be satisfied by finding nothing?" ------------------------


def test_prose_beginning_a_line_does_not_satisfy_a_section(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Round 6's §I passed on the sentence "I wrote, of your continuation-line
    sweep:".

    Every required section is single-lettered, and English sentences begin with
    "A ", "I " and "We ". The first checker accepted a bare letter at line start
    as a heading, so ordinary writing satisfied structure — and the section it
    credited (the provider contract) really was in the file, which is what made
    the bug invisible: a right answer for a wrong reason.

    Swept over every section, because getting this right for §I and wrong for §A
    would look identical from outside.
    """
    for section in hs.INBOUND_SECTIONS:
        subject = " ".join(section.keywords or ("content",))
        # A whole file of prose: each required subject IS discussed (so the
        # keyword floor is satisfied) and every line begins with the section's
        # letter — but not one heading marker anywhere.
        prose = "\n\n".join(
            f"{s.key} sentence about {' '.join(s.keywords or ('content',))} "
            + "written as flowing prose with no heading marker at all. " * 4
            for s in hs.INBOUND_SECTIONS
        )
        path = tmp_path / f"prose-{section.key}.md"
        path.write_text(prose, encoding="utf-8")
        problems = hs.check_inbound(path)
        assert any(f"§{section.key}" in p for p in problems), (
            f"§{section.key} ({subject}) was satisfied by a line of prose "
            f"beginning with '{section.key} ': {problems}"
        )


def test_a_relettered_section_covering_a_different_subject_is_caught(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Round 6's §G ("Revert-proof") passed because they lettered an unrelated
    section `## G. Asks back`. The word "revert" appears **zero** times in that
    file. The checker reported one problem; there were two.

    The letter answers "did you label it", the keywords answer "did you write
    it", and only the pair is a check. Relettering alone must still be tolerated
    — see the next test — so this asserts specifically on the *subject* being
    absent while the letter is present.
    """
    section_g = next(s for s in hs.INBOUND_SECTIONS if s.key == "G")
    assert section_g.keywords, "§G lost its subject keywords; this test is vacuous"
    text = _complete_inbound(hs).replace(
        f"## G\n\n{_body(hs, section_g)}",
        "## G. Asks back\n\n" + "Things I would like from you next round. " * 12,
    )
    path = tmp_path / "relettered.md"
    path.write_text(text, encoding="utf-8")
    problems = hs.check_inbound(path)
    assert any("§G" in p and "ABSENT" in p for p in problems), problems
    # And it says WHY, naming both halves — a bare "missing" would send them
    # hunting for a heading that is right there.
    assert any("lettered G" in p for p in problems), problems


def test_the_real_round_6_file_reproduces_what_the_old_checker_missed(
    hs: ModuleType,
) -> None:
    """The revert-proof for the checker fix, against the committed artifact.

    `docs/testing.md` §5.u: when a committed artifact can settle a question, the
    test reads the artifact. The question is whether the fix catches what it was
    written for, and the round-6 correspondence is in this repo.

    Checked against round 6 **alone**, which is what the old checker was run on
    when the file arrived. It reported one problem (§J). There were three more:
    §G's subject ("revert") appears zero times while a section is lettered G,
    §B's provenance markers are absent, and §I was credited to a line of prose
    beginning "I wrote,". Their amendment later supplied the revert-proof
    unprompted — see the next test — which is why this reads the file the finding
    was actually made against rather than the pair.
    """
    six = _REPO_ROOT / "docs" / "handshake" / "inbound" / "round-6.md"
    assert six.exists(), "round-6.md is not committed"
    problems = hs.check_inbound(six)
    keys = {p.split(" ")[0] for p in problems}
    assert {"§B", "§G", "§I", "§J"} <= keys, (
        f"the round-6 misses are no longer reproduced: {problems}"
    )
    # The two that the LETTER matched, so a bare "missing" would have sent them
    # hunting for a heading that is right there.
    assert any("§G" in p and "lettered G" in p for p in problems), problems


def test_the_amendment_supplies_what_the_return_file_lacked(hs: ModuleType) -> None:
    """Validating the pair is strictly better than validating either half.

    Round 6b's §2 carries the revert-proof round 6 did not — *"reverting the
    cachemodel to upstream's 1 fails four of its checks"* — so §G is satisfied by
    the pair. That is the behaviour the multi-file check exists for: requiring an
    amendment to restate all ten sections would make sending a correction within
    hours score worse in the record than folding it into the next round.
    """
    inbound = _REPO_ROOT / "docs" / "handshake" / "inbound"
    six, six_b = inbound / "round-6.md", inbound / "round-6b.md"
    assert six_b.exists(), "the round-6 amendment is not committed"
    pair = hs.check_inbound(six, six_b)
    assert not any("§G" in p for p in pair), (
        "§G is reported for the pair, but round 6b states the revert-proof: "
        + str(pair)
    )
    # Floor, both directions: the pair must beat each half, or the union is doing
    # nothing and this test would pass on a checker that ignored the second file.
    assert len(pair) < len(hs.check_inbound(six))
    assert len(pair) < len(hs.check_inbound(six_b))
    assert len(pair) >= 1, "the pair is now clean — update the finding, not the test"


def test_an_amendment_belongs_to_its_round_rather_than_being_one(
    hs: ModuleType, tmp_path: Path
) -> None:
    """`round-6b.md` is round 6, not round 6b.

    Counting an amendment as its own round would report two open rounds where one
    was corrected — and would make sending a correction within hours score worse
    in the record than folding it silently into the next round. The wrong
    incentive, encoded in the tooling.
    """
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name / "round-6.md").write_text("x", encoding="utf-8")
    (tmp_path / "inbound" / "round-6b.md").write_text("x", encoding="utf-8")
    (tmp_path / "verified" / "round-6.md").write_text(
        "**GO on pin `abc1234`.**", encoding="utf-8"
    )

    # Round 6 is grandfathered on BOTH sides (pre-wire-format), so our prose GO
    # and their absent header both resolve to GO — which keeps this test about
    # amendment NUMBERING rather than about verdicts.
    lines = [ln for ln in hs.round_status(tmp_path) if ln.startswith("round-")]
    assert lines == [
        "round-6: sent=yes returned=yes we-verified=yes (GO) "
        "they-verified=yes (GO)  -> CLOSED"
    ], lines
    assert hs.round_number(Path("round-6b.md")) == 6
    assert hs.round_number(Path("round-6.md")) == 6
    # A name that is not a round must be ignored, not crash the report.
    assert hs.round_number(Path("notes.md")) is None


# --- the round-7 lesson: a HOLD is not a close --------------------------------
# The gate keyed on the verification file EXISTING. Round 7's verification is a
# deliberate mid-round HOLD — the fork's §15 asked us to hold — so `--status`
# reported it CLOSED and `--release-gate` allowed a release, while the deviation
# policy forbids releasing or moving the pin with a round open. Same shape as the
# round-6 finding one file up: the check was satisfied by the *wrong thing*, and
# it reported the right-looking answer for a reason that had nothing to do with
# the question.


def test_a_verification_that_holds_does_not_close_the_round(
    hs: ModuleType, tmp_path: Path
) -> None:
    """A HOLD and a GO must land on opposite sides of the gate.

    Both branches, in one test, off the same files — so "reports OPEN" cannot be
    satisfied by a function that ignores the verdict and reports OPEN always.
    """
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "round-9.md").write_text("x", encoding="utf-8")
    verified = tmp_path / "verified" / "round-9.md"
    # Their half GOes throughout, so this test isolates OUR verdict.
    (tmp_path / "inbound" / "round-9.md").write_text(_closing(), encoding="utf-8")

    verified.write_text(
        "HANDSHAKE-ROUND: 9\nHANDSHAKE-VERDICT: HOLD\n\n"
        "# Round 9 — Platterpus verification\n\nMid-round lap.\n",
        encoding="utf-8",
    )
    held = hs.round_status(tmp_path)
    assert held[0].endswith("OPEN"), held
    assert "HOLD" in held[0], "the status must say WHY it is open, not just that"
    assert any("do not switch the pin" in ln for ln in held)

    verified.write_text(_closing(), encoding="utf-8")
    went = hs.round_status(tmp_path)
    assert went[0].endswith("CLOSED"), went
    assert not any("do not switch the pin" in ln for ln in went)


def test_a_verification_with_no_verdict_does_not_close_a_round(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Fail closed. A verification that never says GO or HOLD has not answered
    the only question the protocol asks of it, and the safe reading of an
    unanswered question is "not yet"."""
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "round-9.md").write_text(
            "Plenty of prose, no verdict anywhere in it.", encoding="utf-8"
        )
    lines = hs.round_status(tmp_path)
    assert lines[0].endswith("OPEN"), lines
    assert "verified=NO" in lines[0], lines


def test_prose_about_the_verdict_is_not_the_verdict(hs: ModuleType) -> None:
    """The specific way this could have gone wrong.

    Round 7's file says, in its opening paragraph, *"this is a mid-round reply,
    not a closing GO"* — and declares **HOLD** further down. A pattern searching
    anywhere in the text for "GO" reads that file as a GO and closes the round
    off a sentence saying the opposite. Anchored to the line start, so the
    marker is a *declaration* and prose is prose.
    """
    prose = (
        "This is a mid-round reply, not a closing GO. Your §15 asked us to hold.\n"
        "We will send a GO when the corpus lands.\n"
        "\n"
        "**HOLD on `d5d12ec`.**\n"
    )
    assert hs.verification_verdict(prose) == "HOLD"
    # And the converse: a bolded GO at a line start IS the declaration.
    assert hs.verification_verdict("**GO on pin `abc1234`.** Everything checked.") == (
        "GO"
    )
    assert hs.verification_verdict("no verdict here at all") is None
    # A word merely starting with the letters must not match.
    assert hs.verification_verdict("**GONE, and HOLDINGS aside, we agree.**") is None


def test_conflicting_verdicts_read_as_hold(hs: ModuleType) -> None:
    """A file that declares both changed its mind mid-draft. A release wrongly
    blocked is a delay; a release wrongly allowed ships an unverified pin."""
    assert hs.verification_verdict("**GO on `a`.**\n\n**HOLD on `a`.**\n") == "HOLD"


def test_the_newest_verification_file_supplies_the_verdict(
    hs: ModuleType, tmp_path: Path
) -> None:
    """An amendment supersedes what it corrects — in *this* direction too.

    Reading the oldest file would let a since-withdrawn GO keep a round closed,
    which is exactly the situation round 6b created on the fork's side: a pin
    asked for in the morning and withdrawn by evening.
    """
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "round-9.md").write_text("x", encoding="utf-8")
    (tmp_path / "inbound" / "round-9.md").write_text(_closing(), encoding="utf-8")
    (tmp_path / "verified" / "round-9.md").write_text(_closing(), encoding="utf-8")
    assert hs.round_status(tmp_path)[0].endswith("CLOSED")

    (tmp_path / "verified" / "round-9b.md").write_text(
        _closing(**{"HANDSHAKE-VERDICT": "HOLD", "HANDSHAKE-LAP": "2"}),
        encoding="utf-8",
    )
    lines = hs.round_status(tmp_path)
    # **Since 2026-09-25 (row C13a) the round STAYS CLOSED**, because it closed at lap
    # 1 and a terminal state is final (§4a). This asserted OPEN, which was v2's
    # reopen. What the test protects — a since-withdrawn GO must not be what a
    # release rests on — still holds, by a different route: the withdrawal is
    # refused as an illegal transition and holds the release until a later round.
    assert lines[0].endswith("CLOSED"), lines
    refused = [ln for ln in lines if ln.startswith(hs.ILLEGAL_TRANSITION_PREFIX)]
    assert refused and "round-9b.md declares HOLD" in refused[0], lines
    assert hs.illegal_transition_blockers(lines) == refused

    # And while the round is still OPEN, the newest file is what speaks: their file
    # withdraws its GO, so nothing closed, and our lap-2 HOLD is our verdict.
    (tmp_path / "inbound" / "round-9.md").write_text(
        _closing(**{"HANDSHAKE-VERDICT": "OPEN"}), encoding="utf-8"
    )
    lines = hs.round_status(tmp_path)
    assert lines[0].endswith("OPEN"), lines
    assert "we-verified=yes (HOLD" in lines[0], lines


def test_the_real_verification_files_all_declare_a_verdict(hs: ModuleType) -> None:
    """Read the committed artifacts, not my memory of them.

    CLAUDE.md: *when a committed artifact can settle a question, the test should
    read the artifact.* Every verification file from round 4 on must declare a
    verdict; rounds 1–3 are the named retrospective exceptions and are the only
    ones allowed to be silent.
    """
    files = sorted(hs.VERIFIED_DIR.glob("round-*.md"))
    assert len(files) >= 6, "the verification record has shrunk"
    silent: list[str] = []
    verdicts: dict[str, str] = {}
    for path in files:
        num = hs.round_number(path)
        assert num is not None, path
        text = path.read_text(encoding="utf-8")
        # Same precedence the product uses: the shared wire header is
        # authoritative, our older bolded prose is the fallback for the files that
        # predate it. A test that knew only one representation would fail the
        # moment we adopted the other — which is exactly what happened.
        verdict = hs.wire_verdict(text) or hs.verification_verdict(text)
        if verdict is None:
            if num not in hs.RETROSPECTIVE_ROUNDS:
                silent.append(path.name)
        else:
            verdicts[path.name] = verdict
    assert not silent, (
        "verification file(s) declare no GO/HOLD verdict, so the round cannot be "
        f"read as closed or open: {silent}"
    )
    # Floor + non-triviality: this must not pass by finding nothing, and it must
    # have seen BOTH verdicts, or it is only testing one branch of the parser
    # against the real corpus.
    assert len(verdicts) >= 4, verdicts
    # Non-triviality: BOTH closing verdicts must appear, or this is only exercising
    # one branch of the parser against the real corpus.
    #
    # **`OPEN` joined the set on 2026-08-17 and the equality had to give way.** Round
    # 10 lap 2 is ours, it participates in a round neither side has closed, and §4's
    # vocabulary makes `OPEN` the correct declaration for it — the previous rounds all
    # happened to have our first lap be a HOLD, so `{GO, HOLD}` held by accident of
    # the record rather than by rule. Requiring the two *closing* verdicts is the
    # property that was actually meant; forbidding a third legal value was a
    # coincidence the equality had frozen.
    assert {"GO", "HOLD"} <= set(verdicts.values()), (
        "the real record no longer contains one of each CLOSING verdict, so this test "
        f"has stopped comparing them: {verdicts}"
    )
    assert set(verdicts.values()) <= set(hs.VERDICT_VOCABULARY), (
        "a verification file declares a verdict outside §4's closed set: "
        f"{sorted(set(verdicts.values()) - set(hs.VERDICT_VOCABULARY))}"
    )


def test_the_retrospective_grandfather_list_may_not_grow(hs: ModuleType) -> None:
    """A ratchet, not a preference.

    Rounds 1–3 were reconstructed in one sitting long after they closed, before
    the verdict convention existed. That is a closed historical set. Left
    unpinned, "add the round to RETROSPECTIVE_ROUNDS" is a one-line way to make
    an open round read as closed — which is the defect this whole section exists
    to prevent, re-introduced through the exemption instead of the check.
    """
    assert hs.RETROSPECTIVE_ROUNDS == frozenset({1, 2, 3}), (
        "the retrospective grandfather list may shrink, never grow: a round that "
        "needs an exemption to close needs a verdict instead"
    )


# --- the correspondence index must not fall behind the correspondence ---------
# `docs/handshake/README.md` described the closing rule as "all three files
# exist" — the rule that was wrong — and its round-by-round map named exactly one
# round, four rounds in. `docs/README.md` links it as "the round-by-round map",
# so a stale map is a broken promise in the canonical index.


def test_the_handshake_readme_covers_every_round_on_disc(hs: ModuleType) -> None:
    """Every round with a file must have a row in the correspondence index.

    Derived from the directories rather than from a list kept here, so the check
    cannot drift the same way the map did.
    """
    readme = (hs.HANDSHAKE_DIR / "README.md").read_text(encoding="utf-8")
    rounds: set[int] = set()
    for sub in ("outbound", "inbound", "verified"):
        for path in (hs.HANDSHAKE_DIR / sub).glob("round-*.md"):
            num = hs.round_number(path)
            if num is not None:
                rounds.add(num)
    assert len(rounds) >= 4, f"only {len(rounds)} rounds found — glob broken?"

    # A row, not a mention: the round number must open a table row, which is what
    # makes it an entry in the map rather than a passing reference in prose.
    rows = {
        int(m.group("n"))
        for m in re.finditer(
            r"^\|\s*\**\s*(?P<n>\d{1,4})\s*\**\s*\|", readme, re.MULTILINE
        )
    }
    missing = sorted(rounds - rows)
    assert not missing, (
        "docs/handshake/README.md has no round-by-round row for round(s) "
        f"{missing} — docs/README.md links it as the map, so a stale map is a "
        "broken promise in the canonical index"
    )


def test_the_handshake_readme_states_the_verdict_rule(hs: ModuleType) -> None:
    """The index must not teach the rule the gate no longer uses.

    It said a round is closed "when all three exist". That sentence was the
    defect, written down — and a reader who believes it will read `--status`'s
    output as agreement.
    """
    readme = (hs.HANDSHAKE_DIR / "README.md").read_text(encoding="utf-8")
    assert "GO" in readme and "HOLD" in readme, (
        "the correspondence index never mentions the GO/HOLD verdict that decides "
        "whether a round is closed"
    )
    # And it must not still assert the presence-only rule as sufficient.
    assert not re.search(r"CLOSED\*{0,2}\s+only when all three exist", readme), (
        "docs/handshake/README.md still states the presence-only closing rule"
    )


# --- readiness: the shapes the fork's NEXT file could arrive in ----------------
# Round 7 is open and their reply is expected. Two shapes are legitimate — an
# amendment to round 7, or a fresh round 8 — and the machinery must handle both
# without a human deciding which. Written as readiness rather than after the fact,
# because the last two rounds each surprised the tooling once.


def test_their_amendment_to_an_open_round_keeps_it_open_on_our_hold(
    hs: ModuleType, tmp_path: Path
) -> None:
    """`inbound/round-7b.md` is round 7, and our HOLD still governs.

    Their reply to a mid-round verification is an amendment (protocol §7.4), so it
    must not read as a new round — and it must not close the old one either. Only
    *our* verdict closes a round; a new file from them is more input, not a
    decision.
    """
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "round-7.md").write_text("x", encoding="utf-8")
    (tmp_path / "verified" / "round-7.md").write_text(
        "**HOLD on `d5d12ec`.** Mid-round lap.", encoding="utf-8"
    )
    (tmp_path / "inbound" / "round-7b.md").write_text(
        "HANDSHAKE-VERDICT: GO\n\nour reply to your lap 1", encoding="utf-8"
    )  # round 7 is grandfathered, so a bare verdict is legal here

    lines = [ln for ln in hs.round_status(tmp_path) if ln.startswith("round-")]
    assert lines == [
        "round-7: sent=yes returned=yes we-verified=yes (HOLD — not closed) "
        "they-verified=yes (GO)  -> OPEN"
    ], lines
    # And once we send a GO — as `round-7c.md`, the newest verified file — it closes.
    (tmp_path / "verified" / "round-7c.md").write_text(
        "**GO on `d5d12ec`.** Lap 2 closes it.", encoding="utf-8"
    )
    closed = [ln for ln in hs.round_status(tmp_path) if ln.startswith("round-")]
    assert closed[0].endswith("CLOSED"), closed


def test_a_fresh_round_from_them_before_we_send_ours_reads_as_unsent(
    hs: ModuleType, tmp_path: Path
) -> None:
    """`inbound/round-8.md` with no `outbound/round-8.md` is OPEN, and says why.

    The protocol is that we send first, so their opening a round out of order is a
    real state the record must represent rather than paper over — `sent=NO` is the
    line that tells a reader which half is missing and whose it is.
    """
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
    for name in ("outbound", "inbound"):
        (tmp_path / name / "round-7.md").write_text("x", encoding="utf-8")
    (tmp_path / "verified" / "round-7.md").write_text(
        "**GO on `d5d12ec`.**", encoding="utf-8"
    )
    (tmp_path / "inbound" / "round-8.md").write_text("we opened one", encoding="utf-8")

    lines = [ln for ln in hs.round_status(tmp_path) if ln.startswith("round-")]
    assert len(lines) == 2, lines
    assert lines[0].endswith("CLOSED"), lines[0]
    assert "sent=NO" in lines[1] and lines[1].endswith("OPEN"), lines[1]
    # The release gate must block on it: an unanswered round of theirs is still an
    # open round, and "we did not start it" is not an exemption.
    assert any("do not switch the pin" in ln for ln in hs.round_status(tmp_path))


def test_check_inbound_reports_the_missing_provider_contract(hs: ModuleType) -> None:
    """Their round-7 file has no §I, and `--check` must say so, by name.

    Read off the committed artifact rather than a synthetic file (§5.u). This is
    the finding our reply's §7 asked them to fix, and the assertion is here so
    that when they send it, this test is what confirms it landed — rather than my
    reading the file and forming an opinion.
    """
    # Located by WHAT IT IS — round 7's first inbound file — not by its name. It was
    # `round-7.md` until the 2026-08-04 naming migration renamed it to
    # `round-07-lap-01.md`, and this assertion broke on a rename that changed nothing
    # about the file. A test that reads a committed artifact should identify it the way
    # the code does, or it pins the filename rather than the artifact.
    round_seven = hs._round_files(hs.INBOUND_DIR, 7)
    assert round_seven, "no committed round-7 inbound file"
    path = round_seven[0]
    assert path.is_file(), f"{path} is not a file"
    problems = hs.check_inbound(path)
    assert any("§I" in p for p in problems), (
        "the checker no longer reports round 7's absent provider contract — if "
        "they have since supplied it, update this test to assert the round is "
        f"clean instead of deleting it: {problems}"
    )


# --- the shared wire format (protocol §8) -------------------------------------
# ONE language, both repos. Both projects built a release gate within a day of
# each other, to the same four properties, in two different vocabularies: ours
# read bolded prose, theirs read `HANDSHAKE-VERDICT:` headers. Two gates, one
# protocol, neither able to read the other's files — which is what CLAUDE.md rule
# 12's "this rule lives in both repos" exists to prevent, arriving in the tooling
# instead of the prose. Their form wins on the merits and is adopted here.


def test_the_verdict_comes_from_the_header_and_go_is_the_only_close(
    hs: ModuleType,
) -> None:
    """The core of the format, all four cases."""
    assert hs.wire_verdict("HANDSHAKE-VERDICT: GO\n") == "GO"
    assert hs.wire_verdict("HANDSHAKE-VERDICT: HOLD\n") == "HOLD"
    # OPEN is a real value in the vocabulary and it is not a close. Reported as
    # itself so `--status` can say WHICH non-closing state a round is in.
    assert hs.wire_verdict("HANDSHAKE-VERDICT: OPEN\n") == "OPEN"
    assert hs.wire_verdict("HANDSHAKE-VERDICT: OPEN\n") != hs.AFFIRMATIVE
    # An unrecognised verdict is NOT consent. Mapping it to anything else would be
    # a guess wearing a derivation's clothes (the fork's phrase, their hazard too).
    assert hs.wire_verdict("HANDSHAKE-VERDICT: MAYBE\n") == "HOLD"
    assert hs.wire_verdict("no header at all") is None


def test_an_indented_or_quoted_verdict_does_not_match(hs: ModuleType) -> None:
    """Column 0 only — and this is the exact bait both suites now carry.

    A round file legitimately quotes the header in prose to *explain* the format;
    their lap-2 file does it, and ours documents it. A parser matching anywhere
    would read a documentation example as the file's own verdict.
    """
    assert hs.wire_verdict("    HANDSHAKE-VERDICT: GO\n") is None
    assert hs.wire_verdict("> HANDSHAKE-VERDICT: GO\n") is None
    # **THIS ASSERTION USED TO SAY THE OPPOSITE**, with a confident comment about
    # not parsing markdown. It was wrong, and the fork found it the hard way: their
    # gate read the example block in our own lap-3 §1 and compiled an illustrated
    # `HANDSHAKE-PEER-VERSION` into their binary as a fact about us. Ours had the
    # same hole and did not fire only because the illustrated verdict happened to
    # match the real one. A declaration is a statement the file MAKES, not one it
    # QUOTES (PROTOCOL.md §2 rule 2).
    assert hs.wire_verdict("```\nHANDSHAKE-VERDICT: GO\n```\n") is None, (
        "a fenced field is an illustration, not a declaration"
    )
    # The real file: header at column 0, plus the word GO in prose several times.
    real = (
        "HANDSHAKE-VERDICT: HOLD\n\n"
        "This is not a closing GO. We will send a GO when the corpus lands.\n"
    )
    assert hs.wire_verdict(real) == "HOLD"


def test_two_verdict_lines_are_ambiguous_not_the_first_one(hs: ModuleType) -> None:
    """Adopted from their gate, with their reasoning: picking either is a guess."""
    assert hs.wire_verdict("HANDSHAKE-VERDICT: GO\nHANDSHAKE-VERDICT: HOLD\n") == "HOLD"
    assert hs.wire_verdict("HANDSHAKE-VERDICT: HOLD\nHANDSHAKE-VERDICT: GO\n") == "HOLD"


def test_a_round_closes_only_when_BOTH_sides_declare_go(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The maintainer's directive, as a gate: *"both happy"* means both verdicts.

    Reading only our own verdict made their HOLD unable to block our release —
    one half of a two-half contract, for the third time in this protocol's life.
    """
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
    (tmp_path / "outbound" / "round-9.md").write_text("x", encoding="utf-8")
    inbound = tmp_path / "inbound" / "round-9.md"
    verified = tmp_path / "verified" / "round-9.md"

    def status() -> str:
        return next(ln for ln in hs.round_status(tmp_path) if ln.startswith("round-9"))

    # They GO, we HOLD -> open.
    inbound.write_text(_closing(), encoding="utf-8")
    verified.write_text(_closing(**{"HANDSHAKE-VERDICT": "HOLD"}), encoding="utf-8")
    assert status().endswith("OPEN"), status()

    # We GO, they HOLD -> open. This is the direction that used to close.
    verified.write_text(_closing(), encoding="utf-8")
    inbound.write_text(
        _closing(**{"HANDSHAKE-FROM": "cyanrip-fork", "HANDSHAKE-VERDICT": "HOLD"}),
        encoding="utf-8",
    )
    line = status()
    assert line.endswith("OPEN"), line
    assert "they-verified=yes (HOLD" in line, line

    # They state nothing at all -> open. Silence is not consent.
    inbound.write_text("a file with no verdict\n", encoding="utf-8")
    assert status().endswith("OPEN"), status()

    # BOTH GO -> closed. The only affirmative combination.
    inbound.write_text(_closing(), encoding="utf-8")
    assert status().endswith("CLOSED"), status()


def test_the_grandfather_sets_are_pinned_and_may_only_shrink(hs: ModuleType) -> None:
    """Both sides' pre-format rounds, ratcheted.

    Without this, "add the round to the exemption list" is a one-line way to make
    an open round read as closed — the same defect the verdict check exists to
    prevent, re-introduced through the exemption instead of the check.
    """
    assert hs.OUR_PRE_HEADER_ROUNDS == frozenset({1, 2, 3, 4, 5, 6, 7})
    assert hs.THEIR_PRE_HEADER_ROUNDS == frozenset({1, 2, 3, 4, 5, 6, 7})
    assert hs.RETROSPECTIVE_ROUNDS == frozenset({1, 2, 3})


#: Why our gate implements a protocol version below the shared spec's.
#:
#: **Empty means "no bootstrap in progress"**, and the test above requires a
#: non-empty reason whenever the two numbers differ — so this cannot become
#: permanent by nobody noticing. Clear it in the same commit the gate reaches the
#: spec's version.
_BOOTSTRAP_REASON: str = (
    "v12 landed 2026-12-05 in both trees, byte-identical: the fork first, at "
    "cyanrip@5fe8b803 (their round 44 lap 7 S4), then ours, copied from there in "
    "the commit that files that lap (our lap 6 S9). v12 §20: neither gate "
    "implements 12 until this file is byte-identical in both trees, round 44 "
    "closes under v11, and v12 governs from round 45. Unlike v10 and v11, v12 adds "
    "two conformance rows (C50, C51: §5b step 5) and HR-2.2's sixth manifest "
    "column, which our gate builds in round 45 (our lap 6 S9). Clear this in the "
    "commit that teaches the gate 12, before our first lap of round 45."
)
#: History of this constant, newest first. **2026-12-05: non-empty**, the v12
#: bootstrap (v12 §20). **Empty again from 2026-11-30, the
#: same day**: the gate implements 11 (v11 adds no field and no row), cleared in
#: that commit, before our first lap of round 44, as the reason required. It had
#: read: *"v11 landed 2026-11-30 in both trees, byte-identical … Clear this in the
#: commit that teaches the gate 11, before our first lap of round 44."*
#: **2026-11-30: non-empty**, the v11 bootstrap (v11 §19). **Empty again from 2026-11-23**: the gate
#: implements 10 (v10 adds no field and no row, so the step is `PROTOCOL_VERSION`),
#: cleared in that commit, before our round 42 lap 2, as the reason required. It
#: had read: *"v10 landed 2026-11-17 in both trees, byte-identical: the fork first,
#: at cyanrip@1989c762 (their round 41 lap 5 S6), then ours … Clear this in the
#: commit that teaches the gate 10, before our first lap of round 42."*
#: **2026-11-17: non-empty**, the v10
#: bootstrap (v10 §18). **Empty again from 2026-10-14, the same
#: day**: the gate implements 9, in the commit after the fork's round 33 lap 1 (HR-2
#: order C), cleared there as the reason required. It had read: *"v9 (HR-2 and
#: HR-2.1) landed 2026-10-14 in both trees, byte-identical: the fork first, at
#: cyanrip@8f847271 (PR #12), then ours, copied from there (HR-2 order B) … Clear
#: this in the commit that teaches the gate 9 … before our round 33 lap."* **2026-10-14:
#: non-empty**, the v9 bootstrap (HR-2 order B). **Empty again from 2026-10-11, the same day**:
#: v8 landed byte-identical in both trees and the gate was taught 8 (E9's release rule,
#: C19 amended, C47 to C49 with row-named tests) in the same change, as the reason it
#: briefly held required. **Empty again from 2026-10-05**: the gate
#: implements 7 (row C46, `HANDSHAKE-NEXT-LAP`, with a row-named test), cleared in that
#: commit as the reason itself required. It had read: *"v7 landed 2026-09-30 in both
#: trees as round 30's close condition S9 … v7 §15: 'Neither gate implements 7 until
#: this file is byte-identical in both trees' … Clear this in the commit that teaches
#: the gate C46 (HANDSHAKE-NEXT-LAP) with a row-named test, before our round 31 lap
#: 1."* **2026-09-30: non-empty again**, the v7 bootstrap. **Empty again from 2026-09-25**: the gate
#: implements 6 (C43-C45, the amended C13a, the K2 field split, each with a row-named
#: test), cleared in that commit as the reason itself required. It had read: *"v6
#: landed 2026-09-23 as round 25 §0.1's close condition, ahead of the fork. v6 §14:
#: 'Neither gate implements 6 until this file is byte-identical in both trees' … Clear
#: this in the commit that teaches the gate C43-C45, the amended C13a and the K2 field
#: split, with a row-named test for each."* **2026-09-23: non-empty again**, the v6
#: bootstrap. **Empty again from 2026-09-22 (later the
#: same day)**: the gate implements and declares 5, the shared file is v5, and the
#: C37-C42 rows have tests — cleared in that commit, as the reason itself required.
#: **2026-09-22, for one day: non-empty**, the v5 bootstrap — *"v5 landed as round 23
#: §0.1's close condition … our gate still implements and declares 4 … Clear this in
#: the commit that teaches close-resolution §5b/§5c and the C37-C42 rows."* **Round 9 → 2026-09-22: empty** — the shared file was v4 and our
#: gate implemented and declared 4, round 9's close condition 1; before that it held
#: a reason for one day, between adopting v3's text and the fork's v4 landing with
#: both of our amendments in it. (Until the 2026-09-22 document audit this note still
#: read "Empty because the bootstrap is over", directly beneath a non-empty reason.)


def test_the_required_field_set_matches_the_published_spec(hs: ModuleType) -> None:
    """The spec is a document the fork reads; the parser must not diverge from it.

    Derived from the protocol doc rather than restated here, so the two cannot
    drift — which is the whole point of writing the format down once.
    """
    # The spec is the SHARED file now, not our restatement of it — one document in
    # both repos, adopted verbatim. Checking our parser against our own paraphrase
    # would be checking a copy against a copy.
    shared = hs.PROTOCOL_SPEC.read_text(encoding="utf-8")
    for field in hs.REQUIRED_WIRE_FIELDS + hs.REQUIRED_CLOSE_FIELDS:
        assert field in shared, (
            f"{field} is required by our gate and absent from the shared "
            "docs/handshake-protocol.md — one of the two has drifted"
        )
    assert len(hs.REQUIRED_WIRE_FIELDS) >= 8, hs.REQUIRED_WIRE_FIELDS
    assert len(hs.REQUIRED_CLOSE_FIELDS) >= 6, hs.REQUIRED_CLOSE_FIELDS
    # The version we implement must be the version the shared file describes —
    # EXCEPT during a bootstrap, which is a real state the spec itself creates.
    #
    # A gate reading a HIGHER protocol than it implements must refuse (§3), so a
    # lap proposing v3 cannot declare v3 without being unreadable by the gate that
    # has to adopt it. The spec therefore lands first and the gates follow, and in
    # that window `spec > gate` is correct rather than drift. The window is bounded
    # both ways: a gate AHEAD of the spec is always wrong, and the bootstrap is
    # named in `_BOOTSTRAP_REASON` so it cannot become permanent by inattention.
    spec_version = int(shared.split("\n", 1)[0].rsplit("v", 1)[1])
    assert hs.PROTOCOL_VERSION <= spec_version, (
        f"our gate implements v{hs.PROTOCOL_VERSION} but the shared spec is only "
        f"v{spec_version} — a gate ahead of the spec is drift in the direction "
        "nothing else catches"
    )
    if hs.PROTOCOL_VERSION < spec_version:
        assert _BOOTSTRAP_REASON, (
            f"our gate implements v{hs.PROTOCOL_VERSION} against a v{spec_version} "
            "spec with no recorded reason — see _BOOTSTRAP_REASON"
        )
    else:
        # The spec must DESCRIBE the version we implement, not merely mention it.
        # This asserted the literal `HANDSHAKE-PROTOCOL: N` appeared somewhere in the
        # file, which held for v5 only because row C41's text happened to quote it —
        # v6 quotes no such line, so the check measured a coincidence. The changes
        # section is where a version says what it is.
        assert re.search(
            rf"^## \d+[a-z]?\. Changes in v{hs.PROTOCOL_VERSION}\s*$", shared, re.M
        ), (
            f"we implement protocol v{hs.PROTOCOL_VERSION} and the shared spec has no "
            f"'Changes in v{hs.PROTOCOL_VERSION}' section describing it"
        )
    # And our own doc must route a reader to the shared file rather than restating it.
    ours = hs.PROTOCOL_DOC.read_text(encoding="utf-8")
    assert "handshake-protocol.md" in ours


def test_a_declared_round_that_contradicts_the_filename_is_an_error(
    hs: ModuleType, tmp_path: Path
) -> None:
    """§8.3 rule 6. The one check a filename convention cannot make for itself."""
    path = tmp_path / "round-7b.md"
    path.write_text(
        "HANDSHAKE-PROTOCOL: 2\nHANDSHAKE-ROUND: 8\nHANDSHAKE-LAP: 2\n"
        "HANDSHAKE-FROM: cyanrip-fork\nHANDSHAKE-VERDICT: HOLD\n"
        "HANDSHAKE-APP-VERSION: platterpus 0.6.3\n"
        "HANDSHAKE-RIPPER-VERSION: cyanrip 0.9.4-rc1 (platterpus-fork-gabc1234)\n"
        "HANDSHAKE-PIN: abc1234\n",
        encoding="utf-8",
    )
    problems = hs.check_wire_header(path)
    assert any("HANDSHAKE-ROUND: 8" in p and "round 7" in p for p in problems), problems
    # And a compliant file produces none — the positive control.
    good = tmp_path / "round-8.md"
    good.write_text(
        path.read_text(encoding="utf-8").replace(
            "HANDSHAKE-ROUND: 8", "HANDSHAKE-ROUND: 8"
        ),
        encoding="utf-8",
    )
    assert hs.check_wire_header(good, expect_from="cyanrip-fork") == []


def test_a_mid_round_lap_is_not_held_to_the_full_section_list(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Over-strictness is the failure whose fix is switching the checker off.

    A round opens with a complete file and then both sides exchange *replies*.
    Round 7 lap 2 legitimately has no golden log and no commit table, because
    nothing about those changed in that exchange. `HANDSHAKE-LAP` is what makes
    that decidable rather than a judgement — the field earning its place.
    """
    lap2 = tmp_path / "round-9b.md"
    lap2.write_text(
        "HANDSHAKE-PROTOCOL: 2\nHANDSHAKE-ROUND: 9\nHANDSHAKE-LAP: 2\n"
        "HANDSHAKE-FROM: cyanrip-fork\nHANDSHAKE-VERDICT: HOLD\n"
        "HANDSHAKE-APP-VERSION: platterpus 0.6.3\n"
        "HANDSHAKE-RIPPER-VERSION: cyanrip 0.9.4-rc1 (platterpus-fork-gabc1234)\n"
        "HANDSHAKE-PIN: abc1234\n"
        # Rows C23 and C25: every real round-9 lap carries these, so the stand-in does.
        "HANDSHAKE-FROM-REPO: https://github.com/rmccann-hub/cyanrip\n"
        "HANDSHAKE-FROM-COMMIT: abc1234\n"
        "HANDSHAKE-TO-REPO: https://github.com/rmccann-hub/Platterpus\n"
        "HANDSHAKE-TO-VERSION: platterpus 0.6.3\n"
        "HANDSHAKE-INBOUND-HELD: none\n\n"
        "# Round 9 lap 2\n\nA reply to your verification, scoped to what it answers.\n",
        encoding="utf-8",
    )
    assert hs.check_inbound(lap2) == [], hs.check_inbound(lap2)

    # But a LAP 1 file is an OPENER and is held to the opener floor. It used to
    # be swept against the A–J *return-file* table, which is the defect
    # `OPENER_SUBJECTS` documents — this lap 1 states no close condition, so the
    # floor still refuses it, and refuses it for the reason that is actually true
    # of the document rather than for nine that are not.
    lap1 = tmp_path / "round-9.md"
    lap1.write_text(
        lap2.read_text(encoding="utf-8").replace(
            "HANDSHAKE-LAP: 2", "HANDSHAKE-LAP: 1"
        ),
        encoding="utf-8",
    )
    problems = hs.check_inbound(lap1)
    assert any("Close conditions" in p for p in problems), problems
    assert not any("§I" in p for p in problems), (
        f"the A–J return-file table must not run on an opener: {problems}"
    )


def test_our_own_committed_files_satisfy_the_format_we_publish(hs: ModuleType) -> None:
    """We must not ask the fork for a header we do not emit ourselves.

    Reads the committed artifacts (§5.u). Scoped to files from lap 3 on — every
    earlier file predates the format, which is what `OUR_PRE_HEADER_ROUNDS`
    records — and identified by *carrying* a header rather than by a hardcoded
    list, so adding a file cannot leave this test silently not checking it.
    """
    # Scoped to files declaring `HANDSHAKE-PROTOCOL`, i.e. the v2 adopters. Earlier
    # files are grandfathered, and — importantly — **a sent file is never edited**
    # (`docs/handshake/README.md`), so `verified/round-07-lap-03.md` keeps the v1
    # header it went out with rather than being retro-fitted to a spec written after
    # it. (That file was `round-7b.md` before the 2026-08-04 naming migration; the
    # rename touched the name, never the contents.)
    checked = 0
    problems: list[str] = []
    for path in sorted(hs.VERIFIED_DIR.glob("round-*.md")):
        fields = hs.wire_fields(path.read_text(encoding="utf-8"))
        if "HANDSHAKE-PROTOCOL" not in fields:
            continue
        checked += 1
        problems.extend(hs.check_wire_header(path, expect_from="platterpus"))
    assert checked >= 1, (
        "no verification file declares HANDSHAKE-PROTOCOL, so this test is "
        "checking nothing — the first v2 file is verified/round-07-lap-05.md"
    )
    assert not problems, "our own files violate the format we ask them to use: " + str(
        problems
    )


def test_the_shared_spec_is_present_and_not_paraphrased(hs: ModuleType) -> None:
    """The spec must exist as ONE shared file, not as two descriptions of it.

    **This test used to assert something that is no longer correct.** Lap 3 had to
    reproduce the format inside the round file, because the fork did not have it —
    and in doing so our `docs/cyanrip-handshake.md` §8 became a *second copy* of the
    spec, which is the two-vocabularies problem in miniature. In lap 4 the fork
    wrote it up as a standalone shared document; we adopted that verbatim, and the
    test's premise moved with it.

    What matters now: the shared file is here, our doc routes to it rather than
    restating it, and every round file says which protocol version it speaks so a
    reader can tell which rules applied.
    """
    shared = hs.PROTOCOL_SPEC
    assert shared.is_file(), "the shared protocol spec is not in this tree"
    text = shared.read_text(encoding="utf-8")
    # **Whitespace-normalised, and that is the fix — not a loosening.** Until lap 31
    # this matched the raw text, and what it was matching was a Platterpus-only HTML
    # comment we had added at the top of the file. The shared file's own sentence
    # says the same thing wrapped across a newline ("neither owns\nit."), so the
    # substring never matched it. Removing our annotation — because a local comment
    # inside a file whose whole purpose is byte-identity IS the drift it exists to
    # prevent — is what exposed that the check had been passing for the wrong
    # reason. It asserted a property of our comment while claiming to assert one of
    # the shared spec.
    flowed = " ".join(text.split())
    assert "neither owns it" in flowed or "neither project owns it" in flowed, (
        "the shared file does not say it is shared, which is the one thing that "
        "stops either side editing it unilaterally"
    )
    # Our own doc must POINT at it, not paraphrase it: a section restating the rules
    # is a copy that can drift.
    ours = hs.PROTOCOL_DOC.read_text(encoding="utf-8")
    assert "handshake-protocol.md" in ours

    # And every v2 round file from our side declares a version we implement.
    v2_files = [
        path
        for path in sorted(hs.VERIFIED_DIR.glob("round-*.md"))
        if "HANDSHAKE-PROTOCOL" in hs.wire_fields(path.read_text(encoding="utf-8"))
    ]
    assert v2_files, "no verification file declares HANDSHAKE-PROTOCOL"
    for path in v2_files:
        declared = hs.wire_fields(path.read_text(encoding="utf-8"))[
            "HANDSHAKE-PROTOCOL"
        ]
        assert int(declared) <= hs.PROTOCOL_VERSION, (
            f"{path.name} declares protocol v{declared} but our gate implements "
            f"v{hs.PROTOCOL_VERSION} — we would refuse our own file"
        )


# --------------------------------------------------------------------------
# `--check` must apply the spec that MATCHES the file's direction.
#
# Found 2026-08-06 while validating the round-8 outbound file. `check_outbound`
# existed, was correct, and **had no caller**: the CLI ran `check_inbound`
# against everything. So checking one of our own files reported six sections
# "missing" that the outbound spec never asks for, plus a wrong-sender
# complaint — seven bogus problems on a correct file.
#
# The same shape as `RipHandle.cancel`, which was fully implemented and called
# from nowhere: grep for the call site before believing a capability is
# reachable. These tests assert the *routing*, and — the part that matters —
# that each checker can still FAIL.
# --------------------------------------------------------------------------


def test_direction_is_read_from_the_directory_not_the_header(hs: ModuleType) -> None:
    """Routing must not trust the field most likely to be wrong.

    A file with a mistyped ``HANDSHAKE-FROM`` is exactly the file that needs
    checking, and routing on that field would hand it to the checker that cannot
    see the mistake.
    """
    assert hs.direction_of(hs.OUTBOUND_DIR / "round-08-lap-01.md") == "outbound"
    assert hs.direction_of(hs.INBOUND_DIR / "round-07-lap-25.md") == "inbound"
    assert hs.direction_of(hs.VERIFIED_DIR / "round-07-lap-27.md") == "verified"


def test_our_real_outbound_round_openers_pass_the_outbound_spec(
    hs: ModuleType,
) -> None:
    """Every round-opening file we have sent satisfies the spec we publish.

    Reads the committed artifacts rather than a fixture (§5.u). Scoped to **round
    openers** — a lap-1 file, or a grandfathered ``round-N.md`` — because the
    section sweep is a full-round obligation; a mid-round lap answers what it
    answers, which is the same carve-out ``check_inbound`` makes for them. Asking
    more of ourselves than of them would be a different kind of wrong, but asking
    it *only* of ourselves in a way no real file can satisfy is how a test gets
    deleted.
    """
    # Rounds 1-3 predate `OUTBOUND_SECTIONS` and legitimately do not carry its
    # sections; a sent file is never edited, so they stay as they went out. This
    # is a floor on the ROUND, deliberately not a new grandfather set — those may
    # only shrink (`test_the_grandfather_sets_are_pinned_and_may_only_shrink`),
    # and a `>=` on the round number cannot be quietly extended to excuse a new
    # failure the way a hand-maintained exception list can.
    first_round_held_to_the_spec = 4
    checked = 0
    problems: list[str] = []
    for path in sorted(hs.OUTBOUND_DIR.glob("round-*.md")):
        num = hs.round_number(path)
        if num is None or num < first_round_held_to_the_spec:
            continue
        # OPENERS ONLY, as the docstring above has always said — lap 1, or a
        # grandfathered `round-N.md` with no lap in its name. The loop did not
        # filter, and nothing noticed because every committed outbound file
        # happened to be one until round 8, which the fork opened: our first
        # outbound file for it is lap **2**, a mid-round reply, and holding a
        # reply to the full-round section sweep asks it to restate a spec it is
        # not the place for.
        if hs.sort_key(path)[1] != 1:
            continue
        checked += 1
        problems.extend(hs.check_outbound_paths(path))
    assert checked >= 4, (
        f"only {checked} outbound files from round {first_round_held_to_the_spec} "
        "on were examined — rounds 4, 5, 6 and 7 each have one, so this test is "
        "not seeing the record it claims to check"
    )
    assert not problems, "our own outbound files fail our own spec: " + str(problems)


def test_the_outbound_checker_can_fail(hs: ModuleType, tmp_path: Path) -> None:
    """The assertion that stops this being decoration.

    A file with one section must be rejected, and the message must NAME the
    missing sections — "invalid" without a subject is the generic-error-code
    defect the seam rules call a defect in its own right.
    """
    directory = tmp_path / "outbound"
    directory.mkdir()
    thin = directory / "round-08-lap-99.md"
    thin.write_text(
        "HANDSHAKE-PROTOCOL: 2\nHANDSHAKE-ROUND: 8\nHANDSHAKE-LAP: 1\n"
        "HANDSHAKE-FROM: platterpus\nHANDSHAKE-VERDICT: OPEN\n\n"
        "# Round 8\n\n## Corrections\n\nnothing\n",
        encoding="utf-8",
    )
    problems = hs.check_outbound_paths(thin)
    assert problems, "an outbound file with one section was accepted"
    joined = " ".join(problems).casefold()
    for required in ("confirmations", "requirements", "behaviour asks"):
        assert required in joined, (
            f"the failure does not name the missing '{required}' section, so a "
            f"reader cannot act on it: {problems}"
        )


def test_an_outbound_file_claiming_to_be_from_the_fork_is_rejected(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Direction and sender must agree, or one of the two is a mistake."""
    directory = tmp_path / "outbound"
    directory.mkdir()
    # Built from a real sent file rather than a hand-made one, so the ONLY thing
    # wrong with it is the sender. A fixture that also happened to be missing a
    # section would pass this test for the wrong reason.
    openers = [
        p
        for p in sorted(hs.OUTBOUND_DIR.glob("round-*.md"))
        if not hs.check_outbound_paths(p)
    ]
    assert openers, "no outbound file currently passes, so this test has no source"
    real = openers[-1].read_text(encoding="utf-8")
    impostor = directory / "round-08-lap-98.md"
    impostor.write_text(
        real.replace("HANDSHAKE-FROM: platterpus", "HANDSHAKE-FROM: cyanrip-fork"),
        encoding="utf-8",
    )
    problems = hs.check_outbound_paths(impostor)
    assert any("HANDSHAKE-FROM" in p for p in problems), (
        f"an outbound file declaring the fork as its sender was accepted: {problems}"
    )


def test_a_verification_without_a_bolded_verdict_is_rejected(
    hs: ModuleType, tmp_path: Path
) -> None:
    """A verification's whole job is the verdict, and a missing one fails closed.

    The dangerous file is not the malformed one — it is the one that reads like a
    close to a human and carries no verdict a gate can find.
    """
    directory = tmp_path / "verified"
    directory.mkdir()
    silent = directory / "round-08-lap-02.md"
    silent.write_text(
        "HANDSHAKE-PROTOCOL: 2\nHANDSHAKE-ROUND: 8\nHANDSHAKE-LAP: 2\n"
        "HANDSHAKE-FROM: platterpus\nHANDSHAKE-VERDICT: GO\n\n"
        "# Verification\n\nEverything looks fine to me.\n",
        encoding="utf-8",
    )
    problems = hs.check_verification_paths(silent)
    assert any("verdict" in p.casefold() for p in problems), (
        f"a verification file with no bolded verdict was accepted: {problems}"
    )


# --- The shared files carry no per-project stamp (round 7 lap 33) --------------


#: Logical name → our path for each file that is byte-identical in both repos.
#: The logical names are the fork's (lap 32 §F/J2): the two projects put these at
#: *different* paths, so a path-keyed comparison would never match and would read
#: as drift every round.
_SHARED_FILE_PATHS: dict[str, str] = {
    "protocol": "docs/handshake-protocol.md",
    # **A version-qualified alias, and it is not redundant.** cyanrip's round-9
    # lap 3 declared `protocol(v4)=…` alongside `protocol(v3, the copy you
    # adopted)=…` during the version change, because for one lap the useful claim
    # was *which* copy each side held. Our lap 4 follows the same spelling. Without
    # this row the checker refuses the declaration as naming an unknown file —
    # which it did, correctly, on the first run.
    "protocol(v4)": "docs/handshake-protocol.md",
    # **v5, landed 2026-09-22 (round 23 §0.1).** The alias is version-qualified
    # by design, so a version bump is exactly when this map goes stale — and it
    # did, on the first run after v5: the peer declared `protocol(v5)` and the
    # checker reported "a shared file we know no path for", which reads as THEM
    # adding a file rather than US being behind. The older keys stay: sent laps
    # declare them and those declarations are immutable history.
    "protocol(v5)": "docs/handshake-protocol.md",
    # **v6, landed on our side 2026-09-23 (round 25 §0.1)**, first this time: our
    # lap 2 lands the texts and the fork's next lap lands ours byte for byte.
    "protocol(v6)": "docs/handshake-protocol.md",
    # **v7, landed 2026-09-30 in both trees (round 30's close condition S9)**: the
    # fork first, at `cyanrip@a3a49647`, then ours in the commit that files their
    # lap 7. Round 30 still closes under v6; v7 governs from round 31.
    "protocol(v7)": "docs/handshake-protocol.md",
    # **v8, landed 2026-10-11 (round 31's close condition S28)**: the fork first, at
    # `cyanrip@5cadca3`, then ours in the commit that files their lap 4. Round 31
    # still closes under v7; v8 governs from round 32 (v8 §16).
    "protocol(v8)": "docs/handshake-protocol.md",
    # **v9, landed 2026-10-14 (HR-2 order B)**: the fork first, at
    # `cyanrip@8f847271`, then ours, copied byte for byte from there.
    "protocol(v9)": "docs/handshake-protocol.md",
    # v10, landed 2026-11-17 in both trees (the fork's round 41 lap 5 S6, ours in
    # our lap 6 S7): declared as `protocol(v10)` from their lap 5 on.
    "protocol(v10)": "docs/handshake-protocol.md",
    # v11, landed 2026-11-30 in both trees (the fork's round 43 lap 5 S3 at
    # `cyanrip@93422c96`, merged at `ed95bf2d`; ours in our lap 6 S3): declared as
    # `protocol(v11)` from their lap 5 on, while both gates stay at 10 (v11 §19).
    "protocol(v11)": "docs/handshake-protocol.md",
    # v12, landed 2026-12-05 in both trees (the fork's round 44 lap 7 S4 from
    # `cyanrip@5fe8b803`; ours in the commit that files that lap, our lap 6 S9):
    # declared as `protocol(v12)` from their lap 7 on, while both gates stay at 11
    # (v12 §20: round 44 closes under v11, v12 governs from round 45).
    "protocol(v12)": "docs/handshake-protocol.md",
    # v13, landed 2026-12-09 (the fork's round 45 lap 7 S5, `cyanrip@0d31782c`; ours
    # in the commit that files that lap): declared as `protocol(v13)` from their
    # lap 7 on, while both gates stay at 12 (v13 §21: round 45 closes under v12).
    "protocol(v13)": "docs/handshake-protocol.md",
    # v14, landed 2026-12-26 from the draft both sides accepted by hash (their round
    # 47 lap 5 S10), after the round closed; both gates stay at 13 until both trees
    # hold it (v14 §22).
    "protocol(v14)": "docs/handshake-protocol.md",
    # v15, landed 2026-12-29 from the draft both sides accepted by hash (our round 48
    # lap 8 S14), after the round closed; both gates stay at 14 until both trees hold it.
    "protocol(v15)": "docs/handshake-protocol.md",
    # The fifth shared text, with it: how a lap is written, checked and tested.
    "lap-format": "docs/lap-format.md",
    "seam-rules": "docs/seam-rules.md",
    "seam-commands": "docs/seam-commands.md",
    # Adopted round 14 lap 17. Same mechanism as the three above: a file NEITHER
    # project owns, held byte-identical in both repos, so a divergence is a
    # comparison rather than a promise. Fetched from the fork's branch and its
    # hash verified against their declaration before it was committed.
    "ownership": "docs/OWNERSHIP.md",
}


def _latest_lap_with_shared_hashes() -> tuple[Path, dict[str, str]] | None:
    """Our newest SENT file that declares `HANDSHAKE-SHARED-HASHES`.

    **`outbound/` as well as `verified/`, and the omission was not cosmetic.** This
    read `verified/` alone, whose newest declaring file is `round-13-lap-07.md` —
    so across the whole of round 14 our **eight** outbound laps each declared these
    hashes and *not one of them was checked*. The docstring below says "our own
    declaration must be true of our own tree"; it was true of a round-13 file and
    silent about every lap since.

    Found 2026-08-26 while adopting `OWNERSHIP.md` v2, immediately after telling
    the fork (lap 18 §3) that we *do* compare these — a claim that was overstated
    by exactly this gap. Same shape as the message-box sweep `CLAUDE.md` names:
    scoping a sweep is fine, scoping it silently while the rule claims everything
    is the defect.

    Sorted by (round, lap) rather than filename so `round-14-lap-9` cannot sort
    above `round-14-lap-18`.
    """

    def _key(path: Path) -> tuple[int, int, str]:
        m = re.search(r"round-(\d+)(?:-lap-(\d+))?", path.name)
        if not m:
            return (0, 0, path.name)
        return (int(m.group(1)), int(m.group(2) or 0), path.name)

    candidates = [
        path
        for directory in ("outbound", "verified")
        for path in (_REPO_ROOT / "docs" / "handshake" / directory).glob("round-*.md")
    ]
    for path in sorted(candidates, key=_key, reverse=True):
        match = re.search(
            r"^HANDSHAKE-SHARED-HASHES: (.+)$", path.read_text(encoding="utf-8"), re.M
        )
        if match:
            pairs = dict(
                part.split("=", 1) for part in match.group(1).split() if "=" in part
            )
            return path, pairs
    return None


def test_no_shared_file_carries_a_platterpus_version_stamp() -> None:
    """A per-project release stamp inside a byte-identical file is drift.

    **The fork found this, and our own test already contained the argument.**
    `tests/test_doc_version_stamps.py` exempted the protocol spec from the stamp
    requirement with the reasoning *"stamping it with our version would fork the
    one file whose entire purpose is not being forked"* — and then enumerated one
    file while the reasoning covered three. Their evidence (lap 32 §H1) was the
    clean kind: the two shared files carrying our footer were exactly the two that
    drifted, and the footerless one matched byte-for-byte first try. Every
    Platterpus beta broke the other two by construction.

    Same lesson as `docs/testing.md` §5.o — a rule enforced at the place it was
    learned is not enforced — so this checks all of them.
    """
    offenders = []
    for name, rel in _SHARED_FILE_PATHS.items():
        path = _REPO_ROOT / rel
        assert path.is_file(), f"{name} ({rel}) is missing from the tree"
        if "Last updated for Platterpus" in path.read_text(encoding="utf-8"):
            offenders.append(rel)
    assert not offenders, (
        "shared file(s) carry a Platterpus-only version stamp, which breaks the "
        f"byte-identity they exist to have: {', '.join(offenders)}"
    )


#: Laps, on EITHER side, whose shared-hash declaration both trees are correctly
#: ahead of because a shared text landed in both after the lap was sent, and before
#: either side's next lap. Keyed by ``(lap, declared name)``; the value is the hash
#: the landed file has in BOTH trees.
#:
#: **Why this is not ``_PEER_HASHES_SUPERSEDED_BY_OUR_LANDING``.** That one covers a
#: landing that OUR newest lap declares, so it can check our side against our own
#: lap. HR-2's order puts the copy (order B) before either side's next lap (order
#: C): the fork lands v9 in its tree and reports it, we copy it byte for byte, and
#: only then does their round 33 lap 1 open the round. In that window NEITHER newest
#: lap declares the new bytes, so the evidence that both trees agree is the fork's
#: tree itself, read at the commit named below, not a lap.
#:
#: **Bounded three ways.** An entry is honoured only while our file still hashes to
#: the recorded value, so a later divergence fails. It names a lap that must still
#: be its side's newest declaring lap (:func:`test_the_landing_record_is_not_stale`),
#: so the next lap on either side retires it. And the next lap must then declare
#: the landed hash, which the two checks compare normally.
_LANDED_AFTER_THE_LAP: dict[tuple[str, str], str] = {
    # v9, 2026-10-14. `sha256sum` of `docs/handshake/PROTOCOL.md` at
    # `cyanrip@8f847271` (PR #12, 100,692 bytes) and of our
    # `docs/handshake-protocol.md` copied from it: both c0539096…. The other three
    # shared files are unchanged and equal at that commit.
    # Our lap 8's entry left with our round 33 lap 2, which declares
    # protocol(v9)=c0539096… (its S5). EMPTY from 2026-10-14: each side's newest lap
    # is compared normally.
    # The fork's lap 9 entry left on 2026-10-14 with the filing of their round 33
    # lap 1, which declares protocol(v9)=c0539096… and is their newest.
    # Our round 36 lap 6's seam-commands entry left with our lap 9, which declares
    # add9024f…, the fork's lap 7 copy filed at 6177b3e7.
    # Our round 38 lap 9's seam-commands entry left with our lap 11, which
    # declares a5968c79…, the fork's lap 10 copy filed at fcb75b5f.
    # Our round 38 lap 11's seam-commands entry left with our lap 13, which
    # declares c76a54e9…, the fork's lap 12 copy filed at 1fa67602.
    # Round 39, 2026-11-11: our round 38 lap 17 declares seam-commands=67e7f928…;
    # the fork's round 39 lap 1 (S4) adds the `--reread-until-accuraterip` row, PP
    # `?`, at `cyanrip@85808ae6`, and our copy of their file hashes to 8bd556f6…,
    # which their lap 1 declares. Our cell for the row (we send it on the securing
    # pass) goes in our round 39 lap 2, which retires this entry: it declares
    # 8bd556f6… and states our cells in its S7, the file staying byte-identical.
    # Round 39, 2026-11-11: the fork's lap 3 (S5) wrote two of our cells into the
    # file (9fcf4b4b…); our lap 4 declares it, which retired that entry.
    # Round 39, 2026-11-12: the fork's lap 5 (S6) wrote our lap 4's two cells into
    # the file at `cyanrip@d884f005` (3c0972c5…); our lap 6 declares it, which
    # retired that entry.
    # Round 44, 2026-12-03: our lap 4 declares seam-commands=4ffe9d77… (v11's
    # text); the fork's lap 5 (S10) sends `.37`'s text by its hash, 5c4978dc…,
    # 74,504 bytes, at `cyanrip@a815ed3d`, and our copy of it, landed byte for
    # byte in the commit that files their lap 5, hashes the same. Our lap 6
    # declares it, which retired this entry on 2026-12-03 (seam-commands=5c4978dc…).
    # Round 44, 2026-12-05: our lap 6 declares protocol(v11)=31057b3c… and
    # seam-commands=5c4978dc…; the fork's lap 7 (S3, S4) sends v12, 091e3863…,
    # 120,059 bytes, at `cyanrip@5fe8b803`, and `seam-commands.md` with the three
    # rows moved to §1, 7a3e1912…, 74,944 bytes, at `cyanrip@2fe24eae` and
    # `cyanrip@90e5dede`; both land here byte for byte in the commit that files
    # their lap 7 (our lap 6 S9). Our lap 8 declares protocol(v12)=091e3863… and
    # seam-commands=10fad76d… (their text with our cells filled, its S3), which
    # retired both entries on 2026-12-05.
    # Round 45, 2026-12-09: our lap 8 and the fork's lap 7 both declare
    # seam-commands=0d2ae588…. The fork's lap 9 (S13) sends the rebuilt `.38`'s
    # text by its hash, b873fac4…, 76,996 bytes, at `cyanrip@6366c078` (one new
    # §1b row, `--measure-accurate-stream`, our cell `?`), and our copy of it,
    # landed byte for byte from that commit before their lap 9 is filed, hashes
    # the same. Our lap 10, declaring the hash our tree then holds, retires our
    # lap 8's entry. Their lap 7's entry left on 2026-12-09 with the filing of
    # their lap 9, which declares seam-commands=b873fac4… and is their newest.
    # Our lap 10 fills our cell for that row (its S6) and declares
    # seam-commands=a2d01a0d…, which retired our lap 8's entry on 2026-12-10.
    # Round 46, 2026-12-16: our lap 2 declared seam-commands=51ecf83d…; the fork's
    # lap 3 landed it and added their `--stop-track-file` row (b60922ea…), which we
    # landed byte for byte; our cell for it moved our file to 90fadd3b…. Our lap 4,
    # declaring 90fadd3b…, retired this entry on 2026-12-16.
    # Round 47, 2026-12-26: v14 (3b11ae1d…) and `seam-rules.md` v12 (12c50cf1…)
    # landed after the round closed, as its lap 5 S10 asked of each side in its first
    # pull request after the close. Round 48's laps 1 and 2 declare them, which
    # retired all four entries (two laps, two files) on 2026-12-27.
    # Round 48, 2026-12-29: v15, `seam-rules.md` v13 and `seam-commands.md` landed after
    # the round closed, byte for byte from the fork's draft
    # (`cyanrip@830bb24e:docs/handshake/draft-shared-v15/`), accepted by hash in our
    # lap 8 S14. Round 49's lap 1 declares them, which retired the three entries of
    # their lap 9 when it was filed on 2026-12-29; its lap 2, ours, retires the rest.
    **{
        (lap, name): landed
        for lap in ("round-48-lap-10.md",)
        for name, landed in (
            (
                "protocol(v14)",
                "abcbc105e745ceba428f4d44e7aa55ae0891708edc914614398a0ba5959d91ed",
            ),
            (
                "seam-rules",
                "79fe6003994a72e611fe091a7571a779d3b3841ca75e3d0e50da31987f0216d2",
            ),
            (
                "seam-commands",
                "f102897557c5c1db89a55f2cabc6764b9cb822a475404d625df49e6d0f7984da",
            ),
        )
    },
}


def _landed_since(lap: str, name: str, actual: str) -> bool:
    """`name`'s declaration in `lap` is superseded by a recorded landing.

    True only when the record names this pair AND our file still hashes to the
    landed value, so a record cannot excuse a file that has moved on again.
    """
    return _LANDED_AFTER_THE_LAP.get((lap, name)) == actual


def test_the_landing_record_is_not_stale() -> None:
    """Each entry names its side's NEWEST declaring lap; a newer lap retires it."""
    ours = _latest_lap_with_shared_hashes()
    theirs = _latest_inbound_with_shared_hashes()
    assert ours is not None and theirs is not None
    newest = {ours[0].name, theirs[0].name}
    stale = sorted(lap for lap, _ in _LANDED_AFTER_THE_LAP if lap not in newest)
    assert not stale, (
        f"{stale} are no longer a side's newest declaring lap (ours "
        f"{ours[0].name}, theirs {theirs[0].name}); the newer lap is compared "
        "normally now, so remove the entry from _LANDED_AFTER_THE_LAP"
    )
    for (lap, name), landed in _LANDED_AFTER_THE_LAP.items():
        assert re.fullmatch(r"[0-9a-f]{64}", landed), (lap, name, landed)
        rel = _SHARED_FILE_PATHS.get(name)
        assert rel is not None, (lap, name)
        actual = hashlib.sha256((_REPO_ROOT / rel).read_bytes()).hexdigest()
        assert actual == landed, (
            f"{rel} hashes to {actual}, not the landed {landed} recorded for "
            f"{lap}: the file has moved on, so the record no longer describes it"
        )


def test_the_declared_shared_hashes_match_the_files_on_disk() -> None:
    """A declared hash nobody recomputes is a second description of a fact.

    The set of shared files is **derived from the newest lap's
    `HANDSHAKE-SHARED-HASHES` declaration**, not from a list in this file — so a
    fourth shared file added to the protocol is covered the round it appears, and
    a name we stop declaring fails here rather than going quiet.

    We have told the fork we do not yet compare their hashes against ours (lap 33
    §F/J3, round-8 work). This is the half we *can* do unilaterally: our own
    declaration must be true of our own tree.
    """
    found = _latest_lap_with_shared_hashes()
    assert found is not None, (
        "no verification file declares HANDSHAKE-SHARED-HASHES — the field was "
        "adopted in round 7 lap 33 and every lap from then on should carry it"
    )
    lap, declared = found
    # Floor: a declaration parsed down to nothing would make this pass by finding
    # nothing, which is the shape this whole suite exists to refuse.
    assert len(declared) >= 3, f"{lap.name} declares only {len(declared)} hash(es)"
    for name, claimed in declared.items():
        rel = _SHARED_FILE_PATHS.get(name)
        assert rel is not None, (
            f"{lap.name} declares a hash for unknown shared file {name!r}; add it to "
            "_SHARED_FILE_PATHS or fix the declaration"
        )
        actual = hashlib.sha256((_REPO_ROOT / rel).read_bytes()).hexdigest()
        if actual != claimed and _landed_since(lap.name, name, actual):
            continue  # recorded in _LANDED_AFTER_THE_LAP, with its evidence
        assert actual == claimed, (
            f"{lap.name} declares {name}={claimed} but {rel} hashes to {actual} — a "
            "declared hash that does not match the file is worse than none"
        )


def _shared_hashes_of(path: Path) -> dict[str, str]:
    """``name -> value`` from a lap's `HANDSHAKE-SHARED-HASHES`, empty if none."""
    match = re.search(
        r"^HANDSHAKE-SHARED-HASHES: (.+)$", path.read_text(encoding="utf-8"), re.M
    )
    declared: dict[str, str] = {}
    for token in match.group(1).split() if match else []:
        if "=" in token:
            name, _, value = token.partition("=")
            declared[name] = value
    return declared


def _latest_inbound_with_shared_hashes() -> tuple[Path, dict[str, str]] | None:
    """The peer's newest lap that declares `HANDSHAKE-SHARED-HASHES`.

    Same ordering rule as its outbound twin: by (round, lap), never by filename.
    """

    def _key(path: Path) -> tuple[int, int, str]:
        match = re.search(r"round-(\d+)-lap-(\d+)", path.name)
        if not match:
            return (0, 0, path.name)
        return (int(match.group(1)), int(match.group(2)), path.name)

    inbound = _REPO_ROOT / "docs" / "handshake" / "inbound"
    for path in sorted(inbound.glob("round-*-lap-*.md"), key=_key, reverse=True):
        declared = _shared_hashes_of(path)
        if declared:
            return path, declared
    return None


#: A peer lap that declares a shared hash it MISQUOTED: not a divergence of the
#: files, a transcription of the hash. Keyed by ``(lap, name)``, and honoured only
#: when the declared value is not a sha256 at all (not 64 hex digits) AND is the
#: file's real hash with at most two characters dropped, so a real divergence, or
#: a different file, still fails.
#:
#: ``round-30-lap-07.md`` declares ``protocol(v7)=b9611d3b18fff42a…``, 62 digits,
#: in its header and again in its S9: the real hash, ``b9611d3b1b18fff4…``, with
#: ``1b`` dropped after the eighth digit. The file itself is byte-identical in
#: both trees, checked by the full hash of their landed ``docs/handshake/
#: PROTOCOL.md`` at ``cyanrip@4371a501``. Reported in our round 30 lap 8. A
#: sent lap is immutable, so this row never leaves; the sweep below keeps a
#: new one from arriving silently.
_PEER_HASHES_MISQUOTED: dict[tuple[str, str], str] = {
    ("round-30-lap-07.md", "protocol(v7)"): "62 digits: '1b' dropped after digit 8",
}


def _is_a_misquote(claimed: str, actual: str) -> bool:
    """``claimed`` is ``actual`` with one run of one or two characters dropped.

    So it is always shorter than a sha256, and a well-formed hash is never one.
    """
    return any(
        actual[:i] + actual[i + k :] == claimed
        for k in (1, 2)
        for i in range(len(actual) - k + 1)
    )


def test_a_misquote_is_the_real_hash_with_a_character_or_two_dropped() -> None:
    """What the record above honours, and what it still refuses."""
    real = "b9611d3b1b18fff42a48c49136ab13dd8682dfd66a160eda3ad4fc77757f0094"
    assert _is_a_misquote(real[:8] + real[10:], real)  # lap 7's: "1b" dropped
    assert _is_a_misquote(real[:-1], real)
    assert not _is_a_misquote(real, real)  # a sha256 is never a misquote
    assert not _is_a_misquote(real[:8] + real[11:], real)  # three dropped
    assert not _is_a_misquote("0" + real[1:-1], real)  # changed, not dropped
    assert not _is_a_misquote(real[2:], "0" * 64)  # another file's hash


def test_every_hash_a_peer_lap_declares_is_a_sha256() -> None:
    """A declared hash that is not 64 hex digits cannot be anybody's sha256.

    Nothing refused a declared hash on its FORM, so the fork's round 30 lap 7
    went out with a 62-digit one. Our ``handshake.py --check`` and our lap
    checker read that lap as well formed; the fork's ``tools/seam-check.py``
    matches only 64 digits, so it read the value as no hash at all, a warning
    (``cyanrip@4371a501:tools/seam-check.py:402``). This is the inbound half of
    the check, over every lap we hold; our outbound half is
    :func:`test_the_declared_shared_hashes_match_the_files_on_disk`. Each
    misquote already sent is recorded above, with what it drops.
    """
    bad: list[str] = []
    examined = 0
    for path in sorted(
        (_REPO_ROOT / "docs" / "handshake" / "inbound").glob("round-*.md")
    ):
        fields = _shared_hashes_of(path)
        for name, claimed in fields.items():
            examined += 1
            if re.fullmatch(r"[0-9a-f]{64}", claimed):
                continue
            if (path.name, name) not in _PEER_HASHES_MISQUOTED:
                bad.append(f"{path.name}: {name}={claimed} ({len(claimed)} characters)")
    assert examined >= 20, f"only {examined} declared hash(es) parsed; the parse broke"
    assert not bad, "declared hashes that are not a sha256:\n  " + "\n  ".join(bad)


#: Peer laps whose shared-hash declaration our tree is CORRECTLY ahead of, because a
#: round's close condition is landing new shared texts and we landed first.
#:
#: **Why the window exists at all (round 25, 2026-09-23).** Round 23 landed v5 with the
#: fork going first, so their newest lap already declared the new hashes when ours
#: landed and this check never saw a gap. Round 25 runs the other way: their lap 1
#: proposes PROTOCOL v6 / OWNERSHIP v3 / seam-rules v6, our lap 2 lands them (one
#: amended), and their lap 3 lands ours byte for byte. For one lap their newest
#: declaration names the OLD bytes and ours the new — a divergence by construction,
#: not by drift.
#:
#: **Keyed on the superseded peer lap, so it expires by itself**: the moment their
#: next lap is filed, that lap is the one compared, and its hashes must match ours.
#: And it may not outlive its need — :func:`test_the_landing_window_is_not_stale`.
_PEER_HASHES_SUPERSEDED_BY_OUR_LANDING: dict[str, str] = {
    # EMPTY since round 25 closed (2026-09-23): their lap 5 declares
    # `protocol(v6)=05abdfde…` and the three others, byte-identical to ours, so
    # the one-lap window this exemption covered has ended. It held keys for their
    # laps 1, 2 and 3 in turn — re-keyed each lap because each still predated or
    # awaited the landing — and a peer lap that matches needs no entry.
    # Round 44, 2026-12-05: their lap 7 declares seam-commands=7a3e1912…, the text
    # its S3 sends with our cells open; our lap 8 fills our cells (its S3) and
    # declares seam-commands=10fad76d…, for them to land byte for byte. Their lap
    # 9, declaring that hash, retired this entry on 2026-12-07: it declares
    # seam-commands=10fad76d…, landed in their tree at `3b63ccc0`.
    # Round 45, 2026-12-08: their lap 3 (S12) declared seam-commands=5eb0eccb…,
    # `.38`'s text with our cell open; our lap 4 filled it and declared 0d2ae588….
    # Their lap 5, declaring 0d2ae588…, landed at `cyanrip@81f79d37` (its S5),
    # retired this entry on 2026-12-08.
    # Round 45, 2026-12-10: their lap 9 (S13) declared seam-commands=b873fac4…,
    # the rebuilt `.38`'s text with our cell open; our lap 10 filled it (its S6) and
    # declared a2d01a0d…. Their lap 11, declaring a2d01a0d…, landed at
    # `cyanrip@ec3c7894`, retired this entry on 2026-12-14.
    # Round 46, 2026-12-16: their lap 1 declares seam-commands=a2d01a0d…, the text
    # both trees held; our lap 2 (its S35) corrects our two cells, as our round 45
    # lap 12 S6 promised, and declares 51ecf83d… for them to land byte for byte.
    # Their lap 3 landed 51ecf83d… byte for byte (its S10), added their row for
    # `--stop-track-file` and declared b60922ea…; we landed that byte for byte on
    # 2026-12-16, which retired this entry.
    # Round 46, 2026-12-16: their lap 3 declared seam-commands=b60922ea…; our
    # cell moved our file to 90fadd3b…, declared by our lap 4. Their lap 5
    # landed it byte for byte (its S4, `cyanrip@e58e764e`) and declares it,
    # which retired this entry on 2026-12-17.
    # Round 46, 2026-12-20: their lap 7 declares seam-commands=90fadd3b…, the
    # text both trees held. Our cell for `--stop-track-file` was wrong twice
    # (every pass of 0.7.138 sends it, not the album pass alone, and from our
    # 0.7.139 the file is in the temporary folder, not beside the run files), so
    # our lap 8 corrects it (its S6, TASKS R392) and declares dc5a8a51… for them
    # to land byte for byte. Their lap 9 landed dc5a8a51… byte for byte (its S2)
    # and declares it, which retired this entry on 2026-12-21.
}


def test_the_landing_window_is_not_stale() -> None:
    """An exemption names the peer lap it covers; a newer peer lap retires it."""
    found = _latest_inbound_with_shared_hashes()
    assert found is not None
    lap, _ = found
    stale = sorted(k for k in _PEER_HASHES_SUPERSEDED_BY_OUR_LANDING if k != lap.name)
    assert not stale, (
        f"{stale} no longer name the peer's newest declaring lap ({lap.name}); their "
        "newer lap is compared normally now, so remove the entry"
    )


def test_the_PEERS_declared_shared_hashes_match_our_copies() -> None:
    """The other half of a two-half check, which said so in its own docstring.

    The test above verifies **our** declaration against **our** tree. Its
    docstring then admits the gap in writing: *"We have told the fork we do not
    yet compare their hashes against ours… This is the half we can do
    unilaterally."* That was accurate when written and is the exact shape
    `CLAUDE.md` names — *if the contract has two halves, did I check both?* — with
    the missing half identified, recorded, and left undone.

    **It is unilateral too, and always was.** It needs no network and no clone of
    their repository: we hold their laps, they declare the hashes in the wire
    header, and the files are supposed to be byte-identical in both trees. So the
    comparison is `their declaration` against `our bytes`.

    **What it catches that nothing else does.** These four files are jointly
    owned — neither project may edit one unilaterally — so a divergence is not a
    merge conflict anybody sees. It is silent: two projects reading two different
    rulebooks, each internally consistent. The wire field exists precisely so a
    lap carries the evidence, and a declared hash nobody compares is a second
    description of a fact rather than a check on it.

    **Scope, stated rather than implied.** This compares only the names the peer
    declares AND that we know a path for. A file they declare and we do not know
    fails loudly (below). A file *we* hold and they never declare is invisible
    here — that asymmetry is the remaining third of the problem, and it belongs to
    whichever side adds a shared file without announcing it.
    """
    found = _latest_inbound_with_shared_hashes()
    assert found is not None, (
        "no INBOUND lap declares HANDSHAKE-SHARED-HASHES. The field has been on "
        "the wire since round 7 lap 33 and the peer carries it in every lap, so "
        "an empty result means the parse broke, not that they stopped declaring."
    )
    lap, declared = found
    # THE FLOOR. Every clause below iterates the declaration, so a declaration
    # that parsed to nothing would pass by not looking — the shape this file
    # exists to refuse, and the reason its twin carries the same assertion.
    assert len(declared) >= 3, (
        f"{lap.name} parsed down to {len(declared)} hash(es); the peer declares "
        "four, so the parser has stopped matching"
    )
    mismatches: list[str] = []
    ahead: dict[str, str] = {}  # shared name -> our CURRENT hash, where it differs
    for name, claimed in declared.items():
        rel = _SHARED_FILE_PATHS.get(name)
        if rel is None:
            mismatches.append(
                f"{name}: the peer declares a shared file we know no path for — "
                "either they added one without telling us, or _SHARED_FILE_PATHS "
                "is behind"
            )
            continue
        actual = hashlib.sha256((_REPO_ROOT / rel).read_bytes()).hexdigest()
        if (lap.name, name) in _PEER_HASHES_MISQUOTED:
            # Recorded above: the right file with a wrongly copied hash. Honoured
            # only while it IS a misquote of this file's hash, so a later
            # divergence of the file itself still fails here.
            assert _is_a_misquote(claimed, actual), (
                f"{lap.name}'s {name} is recorded as a misquote of our "
                f"{rel}, but {claimed} is not {actual} with a character or two "
                "dropped: the files have diverged, or the record is wrong"
            )
            continue
        if actual != claimed and _landed_since(lap.name, name, actual):
            continue  # recorded in _LANDED_AFTER_THE_LAP, with its evidence
        if actual != claimed:
            ahead[name] = actual
            mismatches.append(
                f"{name}: they declare {claimed[:16]}… and our {rel} hashes to "
                f"{actual[:16]}…"
            )
    if lap.name in _PEER_HASHES_SUPERSEDED_BY_OUR_LANDING:
        # The window must be REAL — a landing that no longer differs does not need
        # the exemption — and our side of it must be declared: every file we are
        # ahead on is one our own newest lap states the new hash for.
        assert mismatches, (
            f"{lap.name} is exempted as superseded by our landing, but nothing "
            "differs any more; remove it from _PEER_HASHES_SUPERSEDED_BY_OUR_LANDING"
        )
        # Compared against what our lap DECLARES, never against the disk again: a
        # first draft of this block hashed the files on both sides of the
        # comparison, so it could not fail — caught by reading it back.
        ours = _latest_lap_with_shared_hashes()
        assert ours is not None
        our_lap, our_declared = ours
        undeclared = sorted(
            name for name, now in ahead.items() if now not in our_declared.values()
        )
        assert not undeclared, (
            f"we are ahead of {lap.name} on {undeclared}, and our newest lap "
            f"{our_lap.name} does not declare the new hash — landing a text without "
            "saying so is the divergence this check exists for"
        )
        return
    assert not mismatches, (
        f"the shared files have DIVERGED between the two repositories, per "
        f"{lap.name}:\n  " + "\n  ".join(mismatches) + "\n"
        "These four are jointly owned and neither project may edit one alone. A "
        "divergence is not a merge conflict anybody sees — it is two projects "
        "reading two different rulebooks. Reconcile before the round closes."
    )


# --- closed-set fields must be bare tokens on OUTPUT -------------------------------
#
# WHAT HAPPENED (2026-08-17, round 9 lap 7 §F2). The fork's gate anchors its verdict
# pattern to end-of-line; ours takes the first whitespace-delimited token. So
# `HANDSHAKE-PEER-VERDICT: HOLD — transcribed from...` reads as HOLD to us and as
# ABSENT to them. Their gate reported "our verdict GO, but no peer verdict declared"
# on a lap that declared one. Neither side noticed for four laps, because inbound
# files sit outside each gate's own glob and neither of us ran the other's file
# through our own parser.
#
# The failure that matters is not cosmetic: a closing GO their gate reads as
# verdict-less refuses a close both sides agreed to.

#: Laps of ours that carry prose in a closed-set field and can never be fixed.
#:
#: **A ratchet that can only shrink, and here it can never shrink at all** — every
#: entry is `SENT`, the fork holds those exact bytes, and v4 §4a forbids editing a
#: sent lap. So this is a frozen historical set, not a backlog. Adding a row means a
#: lap went out non-conforming, which is the thing the test exists to prevent.
_PROSE_IN_CLOSED_SET_FIELD: frozenset[str] = frozenset(
    {
        "round-08-lap-10.md",  # PEER-VERDICT: OPEN — relayed, not held; sent 2026-08-15
        "round-09-lap-04.md",  # PEER-VERDICT: HOLD — transcribed…; sent 2026-08-16
        "round-09-lap-06.md",  # PEER-VERDICT: HOLD — transcribed…; sent 2026-08-17
    }
)


#: Laps of OURS that carry prose in a PIN field, frozen because they are SENT.
#:
#: **The fork's round-16 lap 17 §1a found this and asked us to check our side.**
#: Their `PEER_PIN_RE` anchors to end of line, so `HANDSHAKE-PEER-PIN: 2d0d260 —
#: your lap 15's…` reads to their gate as the field being ABSENT; it refused their
#: own closing lap over exactly that. Ours accepted it, which is a real divergence
#: between two implementations of one spec — `handshake-protocol.md` §5 says
#: `HANDSHAKE-PEER-PIN: <commit sha>` and means it.
#:
#: All four are round-16 laps of ours and all four are SENT, so none can be
#: corrected — §4a makes a correction a new lap, not an edit. **A ratchet: it may
#: shrink, never grow.** Anything written from now on emits the bare SHA with the
#: provenance in `HANDSHAKE-PEER-PIN-SOURCE`, which is the remedy our own
#: `closed_set_prose` has recommended since round 12 for the field family it did
#: cover.
_PROSE_IN_PIN_FIELD: frozenset[str] = frozenset(
    {
        "round-16-lap-10.md",  # PEER-PIN: 59cb5a9 — …; sent 2026-09-10
        "round-16-lap-12.md",  # PEER-PIN: f50e3ab — …; sent 2026-09-11
        "round-16-lap-14.md",  # PEER-PIN: 13654d3 — …; sent 2026-09-11
        "round-16-lap-16.md",  # PEER-PIN: 2d0d260 — …; sent 2026-09-12
    }
)


def test_our_laps_declare_PIN_fields_as_bare_shas() -> None:
    """The same sweep as the verdict one, on the family it never covered.

    We had the guard and aimed it one field family away: `closed_set_prose` has
    said since round 12 that prose after a token makes the peer read the field as
    ABSENT, and it checked the verdicts only. Four laps went out with prose in
    `HANDSHAKE-PEER-PIN` and nothing objected — *enforce a rule across the surface
    it governs, not at the place it was learned* (`docs/testing.md` §5.o), arriving
    inside the checker written for §5.o.
    """
    hs = _load()
    offenders: dict[str, list[str]] = {}
    checked = 0
    for directory in ("outbound", "verified"):
        for path in sorted(
            (_REPO_ROOT / "docs" / "handshake" / directory).glob("round-*.md")
        ):
            checked += 1
            problems = hs.pin_field_prose(path.read_text(encoding="utf-8"))
            if problems and path.name not in _PROSE_IN_PIN_FIELD:
                offenders[f"{directory}/{path.name}"] = problems
    assert checked >= 10, f"only {checked} of our laps swept"
    assert not offenders, (
        "these laps of ours carry prose in a pin field, so the fork's gate reads "
        f"the field as ABSENT: {offenders}. Declare the bare SHA and move the "
        "provenance to <FIELD>-SOURCE."
    )


def test_the_frozen_PIN_prose_list_names_real_offenders_and_only_sent_laps() -> None:
    """The pin exemption cannot widen, and must not cover a fixable file.

    Same two directions as its verdict twin: a named file must still offend, or the
    exemption is dead and hiding that it is dead; and it must be pinned as SENT,
    because being unsendable-back is the only reason it cannot just be corrected.
    """
    hs = _load()
    from test_sent_laps_are_immutable import SENT_LAPS

    sent_names = {name.split("/")[-1] for name in SENT_LAPS}
    for name in sorted(_PROSE_IN_PIN_FIELD):
        matches = [
            p
            for d in ("outbound", "verified")
            for p in (_REPO_ROOT / "docs" / "handshake" / d).glob(name)
        ]
        assert len(matches) == 1, f"{name}: expected exactly one, found {matches}"
        assert hs.pin_field_prose(matches[0].read_text(encoding="utf-8")), (
            f"{name} no longer carries prose in a pin field — remove it from the "
            "frozen list rather than leaving a dead exemption"
        )
        assert name in sent_names, (
            f"{name} is exempted as unfixable but is not pinned in SENT_LAPS. Only a "
            "SENT lap cannot be corrected; if it was never sent, fix it instead."
        )


def test_the_pin_guard_accepts_the_forks_corrected_shape() -> None:
    """Non-triviality, and it is the fork's own artifact rather than a mock.

    A guard that flags everything is as useless as one that flags nothing, and the
    natural mistake here is a pattern so strict that the *fixed* form fails too.
    Their lap 17 is the first file either side wrote with the bare-SHA pin and a
    separate `-SOURCE`, so it is the exact positive case.
    """
    hs = _load()
    fixed = _REPO_ROOT / "docs" / "handshake" / "inbound" / "round-16-lap-17.md"
    assert fixed.is_file(), "the fork's corrected lap is not filed; this proves nothing"
    text = fixed.read_text(encoding="utf-8")
    assert "HANDSHAKE-PEER-PIN-SOURCE:" in text, "wrong file — no -SOURCE companion"
    assert hs.pin_field_prose(text) == []


def test_our_laps_declare_closed_set_fields_as_bare_tokens() -> None:
    """Every lap of OURS, except the three frozen ones, emits a bare verdict token."""
    hs = _load()
    offenders: dict[str, list[str]] = {}
    checked = 0
    for directory in ("outbound", "verified"):
        for path in sorted(
            (_REPO_ROOT / "docs" / "handshake" / directory).glob("round-*.md")
        ):
            checked += 1
            problems = hs.closed_set_prose(path.read_text(encoding="utf-8"))
            if problems and path.name not in _PROSE_IN_CLOSED_SET_FIELD:
                offenders[f"{directory}/{path.name}"] = problems
    assert checked >= 10, f"only {checked} of our laps swept"
    assert not offenders, (
        "these laps of ours carry prose in a closed-set field, so the fork's gate "
        f"reads the field as ABSENT: {offenders}. Declare the bare token and move "
        "provenance to <FIELD>-SOURCE."
    )


def test_the_frozen_prose_list_names_real_offenders_and_only_sent_laps() -> None:
    """The exemption cannot quietly widen, and must not cover a fixable file.

    Two directions, because either alone is satisfiable by the wrong thing: every
    named file must actually still offend (a stale name is an exemption for nothing,
    hiding that it is stale), and every named file must be pinned as SENT — which is
    the only reason it cannot simply be corrected.
    """
    hs = _load()
    from test_sent_laps_are_immutable import SENT_LAPS

    sent_names = {name.split("/")[-1] for name in SENT_LAPS}
    for name in sorted(_PROSE_IN_CLOSED_SET_FIELD):
        matches = [
            p
            for d in ("outbound", "verified")
            for p in (_REPO_ROOT / "docs" / "handshake" / d).glob(name)
        ]
        assert len(matches) == 1, f"{name}: expected exactly one, found {matches}"
        assert hs.closed_set_prose(matches[0].read_text(encoding="utf-8")), (
            f"{name} no longer carries prose in a closed-set field — remove it from "
            "the frozen list rather than leaving a dead exemption"
        )
        assert name in sent_names, (
            f"{name} is exempted as unfixable but is not pinned in SENT_LAPS. Only a "
            "SENT lap cannot be corrected; if it was never sent, fix it instead."
        )


def test_the_guard_ignores_a_fenced_example() -> None:
    """§2 rule 2, and the bug the first version of the sweep actually had.

    It flagged the fork's conforming lap 7, because that lap *quotes* the bad shape
    inside a fence in order to explain it. A compliance checker that reads a
    document's own example as a violation is the "satisfied by the wrong thing"
    failure, one level up.
    """
    hs = _load()
    documenting = (
        "HANDSHAKE-VERDICT: GO\n"
        "HANDSHAKE-PEER-VERDICT: GO\n"
        "\n"
        "Do not write this:\n"
        "```\n"
        "HANDSHAKE-PEER-VERDICT: GO — transcribed from round-09-lap-04.md, which we\n"
        "```\n"
    )
    assert hs.closed_set_prose(documenting) == []
    # And prove it still catches the real thing, or the fence-stripping made it vacuous.
    offending = "HANDSHAKE-PEER-VERDICT: GO — transcribed from round-09-lap-04.md\n"
    problems = hs.closed_set_prose(offending)
    assert problems and "ABSENT" in problems[0], problems


# --- Our OWN verification files go through our own --check ------------------
#
# `--check` validates a file the fork sends us. Nothing ran it over the files we
# send them, and on 2026-08-17 that hole was demonstrated rather than argued: the
# round-11 closing lap was written without the bolded `**GO on <pin>` line every
# verification file from round 4 on must carry, `--status` closed the round anyway
# (it reads the column-0 `HANDSHAKE-VERDICT` wire header, which was correct), the
# release gate went green, and the whole handshake suite passed. The defect was
# caught by running `--check` by hand.
#
# Enforce a rule across the surface, not at the place it was learned
# (`docs/testing.md` §5.o). This is the outbound half of a check that only ever ran
# on the inbound half — the same one-half-of-a-two-half-contract shape §7 of the
# protocol already records more than once.

#: Verification files `--check` does not pass, each with the reason it may not be
#: fixed. **A ratchet: it may shrink, never grow.** Every entry here is either
#: pre-header or already sent, and a sent lap is immutable — correcting one would
#: rewrite a document the peer holds, which is the failure `SENT_LAPS` exists to
#: prevent. New laps must pass; that is the point.
_CHECK_EXEMPT: dict[str, str] = {
    # Pre-header rounds: the verdict is stated in prose in a shape that predates
    # the §5 wire header entirely. The grandfather clause the status gate already
    # applies via OUR_PRE_HEADER_ROUNDS.
    "round-1.md": "pre-header round",
    "round-2.md": "pre-header round",
    "round-3.md": "pre-header round",
    "round-07-lap-03.md": "round 7 adopted the wire header mid-round, at lap 3",
    "round-07-lap-05.md": "round 7, pre-adoption lap",
    "round-07-lap-07.md": "round 7, pre-adoption lap",
    "round-07-lap-09.md": "round 7, pre-adoption lap",
    "round-07-lap-40.md": "round 7, sent — immutable",
    "round-07-lap-41.md": "round 7, sent — immutable",
    # Post-header and SENT. The fork's own HANDSHAKE-INBOUND-HELD lists each of
    # these as held by them, so they cannot be corrected here. They carry a valid
    # column-0 `HANDSHAKE-VERDICT`, which is what the gate reads and what protocol
    # v4 §5 makes authoritative; what they lack is the older bolded-prose form.
    # That divergence — two spellings of one fact, one of which drifted — is the
    # NEXT-ROUND item this exemption records rather than hides.
    "round-09-lap-10.md": "sent — immutable; has the wire verdict, not the prose one",
    "round-10-lap-02.md": "sent — immutable; has the wire verdict, not the prose one",
    "round-10-lap-04.md": "sent — immutable; has the wire verdict, not the prose one",
}


def test_our_own_verification_files_pass_our_own_check() -> None:
    """Every file we send the fork must satisfy the validator we apply to theirs."""
    verified = sorted(
        (_REPO_ROOT / "docs" / "handshake" / "verified").glob("round-*.md")
    )
    assert len(verified) >= 30, (
        f"only {len(verified)} verification files found — the glob is wrong and this "
        "sweep has gone vacuous."
    )

    offenders: list[str] = []
    for path in verified:
        if path.name in _CHECK_EXEMPT:
            continue
        result = subprocess.run(
            [sys.executable, str(_SCRIPT), "--check", str(path)],
            capture_output=True,
            text=True,
            cwd=_REPO_ROOT,
        )
        if result.returncode != 0:
            offenders.append(f"{path.name}: {result.stdout.strip().splitlines()[-1:]}")

    assert not offenders, (
        "these verification files of ours fail our own `--check`:\n  "
        + "\n  ".join(offenders)
        + "\nA file we send must satisfy the validator we apply to what we receive."
    )


def test_the_check_exemptions_all_still_exist_and_still_fail() -> None:
    """A ratchet entry that no longer applies must be deleted, not left to rot.

    Two ways an allowlist goes wrong and both are covered: naming a file that is
    gone (so the entry is noise), and naming one that now **passes** (so the entry
    is silently excusing nothing while implying it excuses something).
    """
    verified_dir = _REPO_ROOT / "docs" / "handshake" / "verified"
    missing = sorted(n for n in _CHECK_EXEMPT if not (verified_dir / n).exists())
    assert not missing, f"exemptions naming files that do not exist: {missing}"

    now_passing: list[str] = []
    for name in sorted(_CHECK_EXEMPT):
        result = subprocess.run(
            [sys.executable, str(_SCRIPT), "--check", str(verified_dir / name)],
            capture_output=True,
            text=True,
            cwd=_REPO_ROOT,
        )
        if result.returncode == 0:
            now_passing.append(name)
    assert not now_passing, (
        f"these files are exempted but now pass `--check`: {now_passing}. "
        "Remove them from _CHECK_EXEMPT — the ratchet may shrink, and should."
    )


# --- `HANDSHAKE-TESTED` must carry evidence, not merely exist -------------------


def test_a_content_free_handshake_tested_cannot_close_a_round() -> None:
    """The close check read the LABEL and never the SUBJECT.

    ``HANDSHAKE-TESTED`` was validated for presence and non-duplication only, so a
    round could close — and a release go out — on ``HANDSHAKE-TESTED: n/a``. That is
    both failure shapes `CLAUDE.md` names at once: satisfied by finding nothing, and
    satisfied by the wrong thing. The module's own docstring warned about a section
    that is "present but empty" passing; the warning was written for *sections* and
    never applied to the one FIELD whose whole purpose is content. Found by the
    2026-08-18 enforcement audit.
    """
    hs = _load()

    refused = [
        "",
        "   ",
        "n/a",
        "N/A",
        "none",
        "None.",
        "nothing",
        "tbd",
        "See above",
        "ok",
        "yes",
        "-",
        "ran the suite",  # honest, and still does not say what ran
    ]
    for value in refused:
        problems = hs.evidence_blockers({"HANDSHAKE-TESTED": value})
        assert problems, f"{value!r} was accepted as evidence for closing a round"

    accepted = (
        "Full suite green under CI's import path, PYTEST_EXIT read from pytest's own "
        "status. Their lap 3's three digests re-derived here rather than transcribed. "
        "NOT tested: any drive; no rip was performed for this round."
    )
    assert not hs.evidence_blockers({"HANDSHAKE-TESTED": accepted})

    # An ABSENT field is the presence check's finding, not this one's — reporting it
    # twice would make one defect look like two.
    assert hs.evidence_blockers({}) == []
    assert hs.evidence_blockers({"HANDSHAKE-TESTED": hs.AMBIGUOUS}) == []


def test_the_evidence_check_accepts_every_record_we_have_already_closed() -> None:
    """A gate that refuses the record it was written against is the wrong gate.

    The point of running it over the committed files rather than over invented ones:
    this check could easily have been calibrated so tightly that it rejected real
    history, and the only way to know is to read the artifacts. `CLAUDE.md`: when a
    committed artifact can settle a question, the test reads the artifact.
    """
    hs = _load()

    verified = _REPO_ROOT / "docs" / "handshake" / "verified"
    refused: list[str] = []
    checked = 0
    for path in sorted(verified.glob("*.md")):
        match = re.search(r"^HANDSHAKE-TESTED:(.*)$", path.read_text(), re.M)
        if match is None:
            continue
        checked += 1
        problems = hs.evidence_blockers({"HANDSHAKE-TESTED": match.group(1).strip()})
        if problems:
            refused.append(f"{path.name}: {problems[0]}")

    # Floor: a glob that matched nothing would make the assertion below vacuous.
    assert checked >= 5, (
        f"only {checked} verification file(s) carry HANDSHAKE-TESTED — the sweep has "
        "gone stale and this check is passing by finding nothing"
    )
    assert not refused, (
        "the evidence check refuses records that are already closed:\n  "
        + "\n  ".join(refused)
    )


# --- A declared absence is not a build -------------------------------------


def test_a_declared_none_test_pin_is_not_read_as_a_build(hs: ModuleType) -> None:
    """`HANDSHAKE-TEST-PIN: none.` declares an ABSENCE, not a build called "none.".

    The cyanrip fork found this in their own gate and asked us to check ours
    (round 14 lap 11 §F2). We had the same hole. It never fired, because the only
    blocker consulting the field also requires `HANDSHAKE-PIN` and both sides
    always declare one — so the latent output was a blocker complaining that a
    test pin was declared, quoting a value whose entire content disclaims it.

    Same shape as the fork's `Cache defeat:` label and our own `(ripper)`
    placeholder: a field whose value says "nothing" being rendered as something.
    """
    assert hs.declares_no_test_pin("none")
    assert hs.declares_no_test_pin("none.")
    assert hs.declares_no_test_pin("  None.  ")
    assert hs.declares_no_test_pin("NONE")


def test_only_an_exact_none_reads_as_an_absence(hs: ModuleType) -> None:
    """A gate that GUESSES at absence is worse than one that cannot see it.

    An unrecognised value must read as a build. `nonesuch1` is a plausible build
    tag, and treating it as "no test pin" would let a real designated build vanish
    from the gate's view — the failure the field exists to prevent.
    """
    for value in ("nonesuch1", "none-ish", "9f8592e", "abc none", "no", ""):
        assert not hs.declares_no_test_pin(value), value


def test_a_declared_absence_does_not_demand_an_agreed_pin(hs: ModuleType) -> None:
    """The blocker must not fire on a file that declared no test pin at all.

    Non-triviality in the same test: a REAL test pin with no `HANDSHAKE-PIN` must
    still block, so this cannot pass by the blocker never firing.
    """
    # **GO, not HOLD.** `close_blockers` returns early on any non-GO verdict, so a
    # HOLD fixture never reaches the test-pin check at all — both halves of this
    # test passed for that reason before the non-triviality assertion below caught
    # it. A fixture that cannot reach the code under test is the vacuous shape
    # `CLAUDE.md` names; it took an assertion that the blocker DOES fire to see it.
    absent = (
        "HANDSHAKE-PROTOCOL: 4\nHANDSHAKE-ROUND: 14\nHANDSHAKE-LAP: 11\n"
        "HANDSHAKE-FROM: cyanrip-fork\nHANDSHAKE-VERDICT: GO\n"
        "HANDSHAKE-TEST-PIN: none.\n"
    )
    hits = [b for b in hs.close_blockers(absent, 14) if hs.TEST_PIN_FIELD in b]
    assert not hits, f"a declared absence was treated as a build: {hits}"

    real = absent.replace("HANDSHAKE-TEST-PIN: none.", "HANDSHAKE-TEST-PIN: 9f8592e")
    assert [b for b in hs.close_blockers(real, 14) if hs.TEST_PIN_FIELD in b], (
        "a real test pin with no HANDSHAKE-PIN stopped blocking — the recogniser "
        "is swallowing genuine pins"
    )


def _history_is_available() -> bool:
    """False in a shallow clone, where git can answer nothing about the past.

    **A check that cannot see its subject must say so, not pass.** CI's default
    `actions/checkout` is `fetch-depth: 1` — one commit, no tags — so every
    question these tests ask git ("which commit introduced this version?", "does
    this sha resolve?") comes back empty. Returning "no problems found" from an
    empty record is the satisfied-by-finding-nothing shape, so the tests below
    skip instead; `ci.yml` sets `fetch-depth: 0` so the skip is not the normal
    path. Measured 2026-08-26 by reproducing the shallow clone locally, after a
    branch run went green and the same tests went red against main.
    """
    shallow = subprocess.run(
        ["git", "rev-parse", "--is-shallow-repository"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
    )
    return shallow.stdout.strip() != "true"


# --- OUR-PIN is a commit in OUR repo; PEER-PIN is not ------------------------


#: Laps that were **already sent** carrying the fork's commit in `HANDSHAKE-OUR-PIN`.
#:
#: **A ratchet: it may shrink, never grow.** Every entry is a file that has left
#: this repository and been filed by the other side — a record of what we said, not
#: a draft. Editing one now would make our copy disagree with theirs, which §5a's
#: whole checksum mechanism exists to detect; "both gates reported healthy while the
#: records differed" is the failure that produced §5a in the first place. So the
#: wrong value stays on the wire and the correction is made *forward*, in lap 18,
#: where the fork can see the transition rather than find our history quietly
#: rewritten under them.
#:
#: The defect is one value repeated: `ddf7ac3` is cyanrip's `0.9.4-rc1+platterpus.5`,
#: which `deps/fork_source.py` holds as `FORK_PIN` and which belongs in
#: `HANDSHAKE-PIN`. It reached us correctly — their `PEER-PIN` named it and the
#: protocol says to transcribe — and landed in the wrong field, which is ours.
#: Found by the fork, round 14 lap 17 §H2a, after nine laps.
#:
#: Two older laps predate the round-13 value and are wrong the same way:
#: `round09lap08platterpus.md` (`a26d381`) and `round11lap04platterpus.md`
#: (`e0bd975`) are *envelopes*, not laps, so the `round-*.md` glob does not reach
#: them; they are named here so the record is not silently narrower than the defect.
#: Both envelopes were retired from the tree on 2026-10-06; `52dfe0a2` is the commit
#: that last wrote them, and `docs/handshake/README.md` → *Retired transport
#: envelopes* records them. The laps they carried are still in `verified/`.
_PIN_FIELD_SENT_WRONG: frozenset[tuple[str, str]] = frozenset(
    (name, "HANDSHAKE-OUR-PIN")
    for name in (
        "round-13-lap-02.md",
        "round-13-lap-05.md",
        "round-14-lap-02.md",
        "round-14-lap-06.md",
        "round-14-lap-08.md",
        "round-14-lap-10.md",
        "round-14-lap-12.md",
        "round-14-lap-13.md",
        "round-14-lap-16.md",
    )
)


def test_our_pin_resolves_here_and_peer_pin_does_not() -> None:
    """`HANDSHAKE-OUR-PIN` must name a Platterpus commit. Ours named a cyanrip one.

    **Found by the fork, round 14 lap 17 §H2a, after it stood in nine of our laps.**
    `ddf7ac3` is *their* `0.9.4-rc1+platterpus.5` — the value our `fork_source.py`
    holds as `FORK_PIN`, i.e. the cyanrip build we pin *to*. We put it in the field
    that names our own commit, so every lap declared their commit as ours.

    **They shipped the value first** — their `PEER-PIN` named it in eleven sent
    laps, two of which closed rounds — and we transcribed it correctly, because
    the protocol says to transcribe. A wrong value that survives transcription
    belongs to the sender; the *field* it landed in belongs to us.

    The check is theirs, three lines, and it is offline: our own pin must resolve
    in this repository and the peer's must not. It would have fired in round 7.
    """
    if not _history_is_available():
        pytest.skip("shallow clone: git cannot resolve historical commits")
    outbound = sorted(
        (_REPO_ROOT / "docs" / "handshake" / "outbound").glob("round-*.md")
    )
    assert len(outbound) >= 5, f"only {len(outbound)} outbound laps to check"

    _resolves = _resolves_in_repo

    enforced: dict[str, int] = {"HANDSHAKE-OUR-PIN": 0, "HANDSHAKE-PEER-PIN": 0}
    for path in outbound:
        text = path.read_text(encoding="utf-8", errors="replace")
        for field, must_resolve in (
            ("HANDSHAKE-OUR-PIN", True),
            ("HANDSHAKE-PEER-PIN", False),
        ):
            m = re.search(rf"^{field}:\s*([0-9a-f]{{7,40}})\b", text, re.M)
            if m is None:
                continue
            sha = m.group(1)
            if (path.name, field) in _PIN_FIELD_SENT_WRONG:
                continue
            enforced[field] += 1
            if must_resolve:
                assert _resolves(sha), (
                    f"{path.name} declares {field}: {sha}, which does NOT resolve in "
                    "this repository — so it names somebody else's commit. "
                    "OUR-PIN is a Platterpus commit; the cyanrip build we pin TO "
                    "belongs in HANDSHAKE-PIN. `scripts/handshake.py --emit` fills "
                    "this field from `our_pin()`; do not retype it."
                )
            else:
                assert not _resolves(sha), (
                    f"{path.name} declares {field}: {sha}, which DOES resolve here — "
                    "the peer's pin must not be one of our own commits"
                )

    # **The floor that matters here is not "did we look", it is "did we look at
    # anything the allowlist does not cover".** With every historical lap exempt,
    # the loop above runs to completion asserting nothing — the decoration shape
    # `CLAUDE.md` names ("can this check be satisfied by finding nothing?"). This
    # is the check on the check: at least one lap outside the allowlist, or the
    # exemption has quietly swallowed the rule.
    # Per field, not in total: `PEER-PIN` is never exempt, so a single combined
    # counter would sit comfortably above zero while every `OUR-PIN` in the repo
    # was allowlisted — the rule that actually broke, passing on the strength of
    # the one that did not.
    for field, count in enforced.items():
        assert count >= 1, (
            f"every {field} in all {len(outbound)} outbound laps is on "
            "_PIN_FIELD_SENT_WRONG, so this test asserted nothing about it. The "
            "allowlist is a record of already-sent files; it cannot also be the "
            "whole population."
        )


def test_the_sent_wrong_allowlist_is_a_ratchet_not_a_hiding_place() -> None:
    """The exemption above may shrink, never grow — and every entry must be real.

    Two ways an allowlist stops being a ratchet, both of which have happened in
    this repo: an entry for a file that no longer exists (so nobody notices the
    list is stale), and an entry for a file that *does not have the defect* (so
    the list is granting permission nothing asked for). Either one turns "9 known
    historical offenders" into "9 unexamined lines", which is the state the
    allowlist was supposed to replace.
    """
    outbound = _REPO_ROOT / "docs" / "handshake" / "outbound"
    for name, field in _PIN_FIELD_SENT_WRONG:
        path = outbound / name
        assert path.is_file(), (
            f"_PIN_FIELD_SENT_WRONG exempts {name}, which does not exist. Remove "
            "the entry — the list may shrink, never grow."
        )
        m = re.search(
            rf"^{field}:\s*([0-9a-f]{{7,40}})\b",
            path.read_text(encoding="utf-8", errors="replace"),
            re.M,
        )
        assert m is not None, (
            f"_PIN_FIELD_SENT_WRONG exempts {name} for {field}, which the file does "
            "not declare. Remove the entry."
        )
        assert not _resolves_in_repo(m.group(1)), (
            f"{name} declares {field}: {m.group(1)}, which resolves here — the file "
            "is CORRECT and does not need an exemption. Remove the entry; that is "
            "the ratchet turning."
        )


def _resolves_in_repo(sha: str) -> bool:
    """Shared by the two tests above so they cannot disagree about 'resolves'.

    An ID from before the 2026-10-12 history rewrite resolves through the
    commit map (`_current_id`); a peer's ID is in no map of ours, so it is
    asked of git unchanged and still does not resolve.
    """
    sha = _current_id(_REPO_ROOT, sha)
    return (
        subprocess.run(
            ["git", "cat-file", "-e", f"{sha}^{{commit}}"],
            cwd=_REPO_ROOT,
            capture_output=True,
        ).returncode
        == 0
    )


def test_the_emitter_fills_our_pin_with_a_commit_that_resolves_here(
    hs: ModuleType,
) -> None:
    """The durable half of the §H2a fix: the value is generated, not retyped.

    Scoping the check to new laps stops the defect *recurring in a file somebody
    hand-writes*. It does nothing about the reason it happened, which is that
    `OUR-PIN` had no source and `HANDSHAKE-PIN` did — so the field naming the fork
    was read from `fork_source.py` and could not drift, while the field naming us
    was copied from the previous lap and did. `our_pin()` closes that asymmetry.

    Non-triviality: the emitted pin must differ from the fork pin. A generator that
    filled both fields from `FORK_PIN` would satisfy "a value is present" and be
    the exact bug.
    """
    if not _history_is_available():
        pytest.skip("shallow clone: our_pin() has no history to pickaxe")
    pin = hs.our_pin()
    assert re.fullmatch(r"[0-9a-f]{7}", pin), f"not a short sha: {pin!r}"
    assert _resolves_in_repo(pin), f"our_pin() returned {pin}, which is not our commit"
    assert pin != hs._fork_pin()[: len(pin)], (
        "our_pin() returned the fork pin — the field naming us must not be sourced "
        "from the field naming them"
    )

    skeleton = hs.emit_outbound(99)
    m = re.search(r"^HANDSHAKE-OUR-PIN:\s*([0-9a-f]{7,40})\b", skeleton, re.M)
    assert m is not None, "the emitted skeleton declares no HANDSHAKE-OUR-PIN"
    assert m.group(1) == pin, "the skeleton's OUR-PIN disagrees with our_pin()"


def test_our_pin_names_a_commit_that_survives_the_squash_merge(hs: ModuleType) -> None:
    """`resolves locally` is weaker than `resolves for the peer`, and it shipped.

    This repository squash-merged until 2026-09-26, so every commit on a session
    branch was discarded at merge and replaced by one new commit on the default
    branch. (It now merges with a merge commit; a branch commit is still off
    `main` until then.) The
    first `our_pin()` pickaxed the version literal with no scope, so on a branch
    it returned a branch commit: `git cat-file -e` passed in the author's clone
    and the sha was **unfetchable for the cyanrip fork**, which is the opposite of
    what a pin is for. Lap 18 went out with `ed4f300`; after the merge, all four
    CI matrix legs failed on this file's own pin check, and the commit that
    actually carries 0.6.28 is `b524936`.

    Same defect class as the one `our_pin()` was written to fix — a value that is
    correct about the wrong scope — which is why this is a test and not a comment.

    Asserted as a property of the search rather than against a fixed sha: the pin
    must be reachable from the default branch whenever the default branch is
    available here. Skipped rather than passed when it is not, because a check
    that quietly succeeds on a clone with no `origin/main` is the "satisfied by
    finding nothing" shape — and this test exists because of that shape.

    **WHY THE MAIN-REACHABILITY CLAIM IS GATED ON HEAD BEING PUBLISHED.** The
    first version asserted it unconditionally, and that made it fail on **every
    release PR** — necessarily, and by construction: a release commit bumps
    `__version__`, so the commit `our_pin()` finds for the new version is the one
    on the unmerged branch, which cannot be on `main` until the PR lands. It cost
    a red run on 2026-08-27 with nothing wrong. `CLAUDE.md` names this shape when
    it explains why the `tests-touched` gate is escapable by saying why rather
    than by silence: *what stops it being a false-failure machine*.

    So the claim is stated for the state in which it is answerable — "once this
    commit is published, the pin must name a published commit" — and the mid-
    flight case keeps its own, weaker, still-real assertion rather than becoming
    a bare skip. The original defect is untouched: `ed4f300` was found **after**
    its merge, when HEAD *was* published and the full assertion runs, which is
    exactly the state that caught it on all four matrix legs.
    """
    if not _history_is_available():
        pytest.skip("shallow clone: reachability is unanswerable")
    default = None
    for ref in ("origin/main", "main"):
        if (
            subprocess.run(
                ["git", "rev-parse", "--verify", "--quiet", ref],
                cwd=_REPO_ROOT,
                capture_output=True,
            ).returncode
            == 0
        ):
            default = ref
            break
    if default is None:
        pytest.skip("no local main/origin-main to check reachability against")

    def _is_ancestor(rev: str, of: str) -> bool:
        return (
            subprocess.run(
                ["git", "merge-base", "--is-ancestor", rev, of],
                cwd=_REPO_ROOT,
                capture_output=True,
            ).returncode
            == 0
        )

    pin = hs.our_pin()

    if not _is_ancestor("HEAD", default):
        # MID-FLIGHT: an unmerged branch, so the version's own commit is not on
        # the default branch yet and cannot be. The weaker claim is still real and
        # still fails on a broken search — the unscoped pickaxe that caused the
        # original defect could return a commit from an unrelated local branch,
        # which is NOT reachable from HEAD.
        assert _is_ancestor(pin, "HEAD"), (
            f"our_pin() returned {pin}, which is not even reachable from HEAD. "
            "The search has found a commit on some other branch — a pin no peer "
            "could fetch and no reader could locate."
        )
        pytest.skip(
            f"HEAD is not published on {default} yet (an unmerged branch, e.g. a "
            f"release PR), so the pin naming an unpublished commit is expected. "
            f"Verified what is answerable here: {pin} is reachable from HEAD. The "
            f"full claim is asserted once this commit lands."
        )

    assert _is_ancestor(pin, default), (
        f"our_pin() returned {pin}, which is NOT reachable from {default}. A "
        "branch commit is not on main until the branch is merged, so a pin taken "
        "from a branch may name a commit the peer cannot fetch. Take the pin "
        "after the merge, or search the published history first."
    )


def test_the_skeleton_names_the_round_it_is_ABOUT_not_the_production_pin(
    hs: ModuleType,
) -> None:
    """**`HANDSHAKE-PIN` is the pin under review, and it was read from production.**

    `_fork_pin()` returned `FORK_PIN` unconditionally. That is the *same value* as
    `PIN_UNDER_REVIEW` while no round is open — closing a round is the act of
    making them equal — so fourteen rounds of correct output proved nothing about
    the branch that matters. The first open round after the split (round 15, whose
    subject is `978f9b0`) would have emitted `HANDSHAKE-PIN: d9c058c`: our own
    skeleton naming a different build from the lap it exists to answer.

    Both halves are asserted, because the banner and the pin are one statement.
    `HANDSHAKE-RIPPER-VERSION` was composed from `FORK_EXPECTED_BANNER` — also
    production — so the pair could have gone out as `+platterpus.10 (…gd9c058c)`
    beside `HANDSHAKE-PIN: 978f9b0`, a combination no binary has ever printed.

    Driven through BOTH branches with a monkeypatch, since only one is reachable
    from the live record on any given day, and a branch nothing runs is a branch
    nobody has run.
    """
    from platterpus.deps import fork_source

    text = hs.emit_outbound(99)
    expected_pin = (
        fork_source.PIN_UNDER_REVIEW
        if fork_source.a_round_is_reviewing_a_build()
        else fork_source.FORK_PIN
    )
    assert f"HANDSHAKE-PIN: {expected_pin}" in text, (
        f"the skeleton does not declare the pin the record says this round is "
        f"about ({expected_pin!r}):\n"
        + "\n".join(
            line for line in text.splitlines() if line.startswith("HANDSHAKE-PIN")
        )
    )
    # The banner must name the same commit — parsed out rather than substring-
    # matched, so "the tag appears somewhere in the file" cannot satisfy it.
    banner = re.search(
        r"^HANDSHAKE-RIPPER-VERSION:.*\((?P<tag>[^)]+)\)", text, re.MULTILINE
    )
    assert banner is not None, "the skeleton declares no parseable ripper banner"
    assert banner.group("tag").strip().endswith(expected_pin), (
        f"HANDSHAKE-PIN says {expected_pin!r} but the banner names "
        f"{banner.group('tag').strip()!r} — a pin and a banner from two different "
        f"builds is the pairing defect, not a formatting nit"
    )


@pytest.mark.parametrize("round_open", [True, False])
def test_both_branches_of_the_skeletons_pin_choice_are_exercised(
    hs: ModuleType, monkeypatch: pytest.MonkeyPatch, round_open: bool
) -> None:
    """The branch the live record cannot reach today, driven explicitly.

    With round 15 open, only the under-review arm runs above; when it closes,
    only the production arm will. Neither state should leave half the logic
    unexecuted, so both are forced here.
    """
    from platterpus.deps import fork_source

    monkeypatch.setattr(fork_source, "a_round_is_reviewing_a_build", lambda: round_open)
    text = hs.emit_outbound(99)
    expected = fork_source.PIN_UNDER_REVIEW if round_open else fork_source.FORK_PIN
    assert f"HANDSHAKE-PIN: {expected}" in text, (
        f"round_open={round_open} should select {expected!r}"
    )


# --- HANDSHAKE-FROM-COMMIT reachability -------------------------------------
#
# **Adopted from the cyanrip fork's round-15 lap 3 §7, and it found one here.**
# They swept their 43 laps and found a single orphan: a `git commit --amend` had
# left the field naming the pre-amend SHA, which `git log -1` resolves happily
# because a local clone holds every object its reflog still names. `git gc`
# destroys it; a fresh clone never had it. So the lap named a build the peer
# could not fetch.
#
# Their invitation was "compare if it is cheap". It was cheap and **we had no
# check at all** — not reachability, not existence. The sweep below found
# `verified/round-09-lap-02.md` declaring `d97adae`, which does not resolve in
# this clone at all: a session-branch commit the squash-merge deleted. Worse in
# kind than theirs, since theirs at least resolved locally.
#
# The distinction they name is the whole finding: **resolving is not reachable.**

_FROM_COMMIT: Final[re.Pattern[str]] = re.compile(
    r"^HANDSHAKE-FROM-COMMIT:[ \t]*(?P<value>.+)$", re.MULTILINE
)
_BARE_SHA: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{7,40}$")

#: Laps whose `HANDSHAKE-FROM-COMMIT` names a commit this repository cannot
#: reach. **A ratchet that may shrink and must never grow.** Each entry is a lap
#: already sent — we cannot un-send it — so it is inventoried with what went
#: wrong rather than silently tolerated.
_UNREACHABLE_FROM_COMMITS: Final[dict[str, str]] = {
    # Declared `d97adae`, which does not resolve here at all. Round 9 predates the
    # `our_pin()` rule (`scripts/handshake.py`) that resolves pins against
    # `origin/main` precisely because this repository squash-merged (until
    # 2026-09-26) and a branch sha did not survive the merge. Same root cause as lap 18's `ed4f300`, which
    # our own CI pin check caught on all four matrix legs; this one was never
    # checked because nothing checked this field.
    "round-09-lap-02.md": "d97adae — squash-deleted session-branch commit",
}


def _laps_declaring_a_from_commit() -> list[tuple[Path, str]]:
    """Every committed lap carrying the field, with its declared value."""
    base = _REPO_ROOT / "docs" / "handshake"
    out: list[tuple[Path, str]] = []
    for sub in ("outbound", "verified"):
        for path in sorted((base / sub).glob("*.md")):
            match = _FROM_COMMIT.search(path.read_text(encoding="utf-8"))
            if match is not None:
                out.append((path, match.group("value").strip().strip("`")))
    return out


def _stale_clone_hint() -> str:
    """`scripts/check.py`'s STALE_CLONE_HINT, loaded by path (scripts/ is not a
    package). One sentence, one home: the script that warns about a stale clone
    and the tests that fail because of one give the same answer."""
    spec = importlib.util.spec_from_file_location(
        "_check_for_clone_hint", _REPO_ROOT / "scripts" / "check.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    hint: str = module.STALE_CLONE_HINT
    return hint


_COMMIT_MAP_PY: Final[Path] = _REPO_ROOT / "scripts" / "laplang" / "commit_map.py"


def _current_id(root: Path, token: str) -> str:
    """`token` as it names a commit TODAY: through the commit map if it is an ID
    from before the 2026-10-12 history rewrite, unchanged otherwise.

    Sent laps keep the IDs they were sent with, and every one of our IDs changed
    in that rewrite, so "does this pin resolve here" has to ask the map first.
    The map is read by `scripts/laplang/commit_map.py`, the one module the lap
    checker and `tests/test_cited_commits_are_reachable.py` also use, so the
    three cannot disagree about what an old ID means.
    """
    name = "platterpus_commit_map"
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(name, _COMMIT_MAP_PY)
        assert spec is not None and spec.loader is not None, _COMMIT_MAP_PY
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    cmap, _ = module.load(root)
    current: str | None = cmap.current(token)
    return current or token


def _from_commit_problem(root: Path, token: str) -> str | None:
    """Why the peer cannot fetch `token` from `root`'s origin/main, or None if it can."""
    token = _current_id(root, token)
    resolves = (
        subprocess.run(
            ["git", "cat-file", "-e", f"{token}^{{commit}}"],
            cwd=root,
            capture_output=True,
        ).returncode
        == 0
    )
    reachable = resolves and (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", token, "origin/main"],
            cwd=root,
            capture_output=True,
        ).returncode
        == 0
    )
    if reachable:
        return None
    return (
        "resolves locally but is NOT an ancestor of origin/main — the peer cannot "
        "fetch it"
        if resolves
        else "does not resolve at all"
    )


def _unreachable_message(problems: list[str]) -> str:
    """The failure text. The stale-clone check comes BEFORE the exemption list.

    A fresh cloud session starts shallow with an old origin/main, and there this
    check failed for 50 laps that were fine. The text then went straight to "inventory
    it in _UNREACHABLE_FROM_COMMITS", which would have exempted all 50 from a
    check that was right (2026-09-29 configuration re-check, A21).
    """
    return (
        "a lap names a HANDSHAKE-FROM-COMMIT the peer cannot fetch:\n  "
        + "\n  ".join(problems)
        + "\n\n"
        + _stale_clone_hint()
        + "\n\nIf the clone is current, resolve the pin against `origin/main` (see "
        "`scripts/handshake.py::our_pin`), because a branch commit is not on main "
        "until the merge. If the lap is already sent and cannot be corrected, "
        "inventory it in _UNREACHABLE_FROM_COMMITS with what went wrong."
    )


def test_there_are_laps_declaring_a_from_commit() -> None:
    """The floor, because everything below is satisfiable by an empty sweep."""
    found = _laps_declaring_a_from_commit()
    assert len(found) >= 10, f"only {len(found)} laps declare HANDSHAKE-FROM-COMMIT"


def test_every_declared_from_commit_is_reachable_not_merely_resolvable() -> None:
    """**Reachable from `origin/main`, not merely resolvable locally.**

    `git cat-file -e` passes on any object the local clone still holds — including
    one only the reflog keeps alive, which is exactly the object this check exists
    to catch. `git merge-base --is-ancestor` is the question that matters: *can
    the peer fetch this?*

    A value that is prose rather than a sha is reported UNPROBED out loud rather
    than skipped silently — the fork's point, and 28 of their 43 laps are in that
    state. Silence would make an unprobed field indistinguishable from a passing
    one.
    """
    unprobed: list[str] = []
    problems: list[str] = []
    probed = 0
    for path, value in _laps_declaring_a_from_commit():
        token = value.split()[0].strip("`,.") if value else ""
        if not _BARE_SHA.match(token):
            unprobed.append(f"{path.name}: {value[:50]!r}")
            continue
        probed += 1
        why = _from_commit_problem(_REPO_ROOT, token)
        if why is None or path.name in _UNREACHABLE_FROM_COMMITS:
            continue
        problems.append(f"{path.name}: {token} {why}")

    assert probed >= 1, (
        f"no lap declared a bare sha, so nothing was actually probed. "
        f"UNPROBED: {unprobed}"
    )
    assert not problems, _unreachable_message(problems)


def test_a_held_back_origin_main_fails_with_the_clone_named_before_the_exemption(
    tmp_path: Path,
) -> None:
    """The case behind A21 (2026-09-29), built in a throwaway clone.

    The commit is on the remote's main. Only this clone's origin/main is behind
    it, as in a fresh cloud session. The probe must still fail (it cannot tell a
    stale clone from a stranded commit), and the message must say "check the
    clone" before it says "exempt the lap".
    """

    def git(root: Path, *args: str) -> str:
        return subprocess.run(
            ["git", "-c", "commit.gpgsign=false", *args],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout.strip()

    upstream = tmp_path / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-q", "-b", "main")
    git(upstream, "config", "user.email", "test@example.invalid")
    git(upstream, "config", "user.name", "test")
    for name in ("base", "cited"):
        (upstream / name).write_text(name, encoding="utf-8")
        git(upstream, "add", name)
        git(upstream, "commit", "-q", "-m", name)
    base, cited = (
        git(upstream, "rev-parse", "HEAD~1"),
        git(upstream, "rev-parse", "HEAD"),
    )
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(upstream), str(clone))
    assert _from_commit_problem(clone, cited[:7]) is None, "a fresh clone reaches it"

    git(clone, "update-ref", "refs/remotes/origin/main", base)
    why = _from_commit_problem(clone, cited[:7])
    assert why is not None and "NOT an ancestor of origin/main" in why

    message = _unreachable_message([f"lap.md: {cited[:7]} {why}"])
    hint = _stale_clone_hint()
    assert hint in message
    assert message.index(hint) < message.index("_UNREACHABLE_FROM_COMMITS")
    assert message.index(hint) < message.index("resolve the pin")


def test_the_unreachable_inventory_carries_no_dead_entries() -> None:
    """A ratchet that may shrink, never grow — and never carry a stale excuse.

    An entry for a lap that is now fine is an excuse outliving its reason, which
    is how an allowlist stops meaning anything.
    """
    names = {p.name for p, _ in _laps_declaring_a_from_commit()}
    stale = sorted(set(_UNREACHABLE_FROM_COMMITS) - names)
    assert not stale, f"inventory names laps that declare no from-commit: {stale}"


def test_a_commit_that_resolves_but_is_not_an_ancestor_is_still_a_failure() -> None:
    """**The fork's actual defect shape, which our real record cannot exercise.**

    Their orphan RESOLVED locally — a clone holds every object its reflog names —
    and failed only the ancestor test. Our one bad entry does not resolve at all,
    so weakening `resolves and ancestor` to `resolves or ancestor` is *unaffected*
    against the committed record. A revert probe says so out loud, which is the
    definition of a branch nothing runs.

    So it is driven synthetically: a real commit object that is genuinely not an
    ancestor of `origin/main`. Built here rather than mocked, because the claim is
    about what git answers, and a mock would be asserting our belief about git.
    """
    made = subprocess.run(
        [
            "git",
            "commit-tree",
            "-m",
            "orphan for the reachability probe",
            "HEAD^{tree}",
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if made.returncode != 0:  # pragma: no cover - only if commit-tree is unavailable
        pytest.skip(f"could not construct an orphan commit: {made.stderr.strip()}")
    orphan = made.stdout.strip()

    # It resolves — this is the trap.
    assert (
        subprocess.run(
            ["git", "cat-file", "-e", f"{orphan}^{{commit}}"],
            cwd=_REPO_ROOT,
            capture_output=True,
        ).returncode
        == 0
    ), "the constructed orphan does not resolve, so it cannot demonstrate the trap"

    # And it is NOT reachable, which is the question that matters.
    assert (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", orphan, "origin/main"],
            cwd=_REPO_ROOT,
            capture_output=True,
        ).returncode
        != 0
    ), "the constructed orphan is an ancestor of origin/main, which cannot happen"


def test_an_anchor_named_artifact_must_match_the_anchor_the_file_declares() -> None:
    """The anchor branch's own driver — the real directory cannot refute it.

    Every filed artifact agrees with its name today, so reverting the comparison
    is *unaffected* against the committed set (a probe reports exactly that). The
    logic therefore needs inputs that violate it, the same reasoning
    `naming_disagreement`'s own docstring gives for the build-tag path.
    """
    from test_handshake_artifact_naming import naming_disagreement

    real = "**Source anchor:** `sha256/16 = 96262d1ea8f282c3` over `src/*.c`\n"

    assert (
        naming_disagreement("round-15-lap-01-x-a96262d1ea8f282c3.md", real) is None
    ), "an artifact filed under the anchor it declares must pass"

    why = naming_disagreement("round-15-lap-01-x-adeadbeefdeadbeef.md", real)
    assert why is not None, "a mismatched anchor is not caught"
    assert "deadbeefdeadbeef" in why and "96262d1ea8f282c3" in why, (
        f"the reason must name BOTH anchors or the reader cannot act on it: {why}"
    )

    missing = naming_disagreement("round-15-lap-01-x-a96262d1ea8f282c3.md", "no anchor")
    assert missing is not None and "declares none" in missing, missing


def test_section_F_recognises_the_word_its_OWN_DESCRIPTION_uses(
    hs: ModuleType, tmp_path: Path
) -> None:
    """A check can fail for the wrong reason, and that is the expensive direction.

    §F's entry describes itself as *"proven (with how) vs not proven (with what it
    takes)"* and its keyword list required only ``verif``. Round 16 lap 1 headed
    the section **"Proven, and not"** and wrote exactly what the description asks
    for — *"Proven here, each with the method"* against *"Not proven, and no green
    suite implies otherwise"* — and ``--check`` reported §F **ABSENT**.

    Round 6's lesson was that a check can pass for the wrong reason; this is its
    mirror. And it is worse here than a false pass would be, because the output is
    an instruction to the peer to change a file that was already right — the
    section letters are **ours**, not the shared protocol's, which defines no A–J
    table at all.
    """
    section_f = next(s for s in hs.INBOUND_SECTIONS if s.key == "F")
    assert "proven" in section_f.keywords, (
        "§F's description says 'proven … vs not proven' and its keywords must "
        f"recognise that word: {section_f.keywords}"
    )

    # The real shape, not a synthetic one: the peer's own wording.
    text = _complete_inbound(hs).replace(
        f"## F\n\n{_body(hs, section_f)}",
        "## F. Proven, and not\n\n"
        "**Proven here**, each with the method: every item in the table above was "
        "revert-proved individually with the build confirmed green during the "
        "revert, and the digest re-derives on this side.\n\n"
        "**Not proven, and no green suite implies otherwise:** nothing in this "
        "round has been on a drive, and the response path has never seen a real "
        "response.",
    )
    path = tmp_path / "round.md"
    path.write_text(text, encoding="utf-8")
    problems = hs.check_inbound(path)
    assert not any("§F" in p for p in problems), problems


def test_widening_F_did_not_let_the_REVERT_PROOF_section_stand_in_for_it(
    hs: ModuleType,
) -> None:
    """`proven` is precise, not loose — the non-vacuity half of the fix above.

    The keyword search runs over the whole document, so a word that also appears
    in a neighbouring section would let that section satisfy §F. §G is the
    dangerous neighbour: it is *"Revert-proof"*, and its natural vocabulary is
    ``proof`` / ``proved`` / ``revert-proved``. None of those contains ``proven``,
    which is why that exact word was chosen over a ``prove`` prefix.
    """
    section_f = next(s for s in hs.INBOUND_SECTIONS if s.key == "F")
    neighbours = ("revert-proof", "revert-proved", "proof", "proved", "prove")
    for word in neighbours:
        assert not any(k in word for k in section_f.keywords), (
            f"§F's keywords {section_f.keywords} match {word!r}, which is §G's "
            "vocabulary — §G could then satisfy §F, which is exactly the "
            "round-6 defect this table exists to prevent"
        )


# --- unresolved placeholders in a provenance field --------------------------
#
# **The hole the reachability sweep leaves open, found in our own lap 5.** That
# sweep probes a `HANDSHAKE-FROM-COMMIT` only when it matches `_BARE_SHA`;
# anything else is counted UNPROBED, and UNPROBED is reported out loud only when
# NOTHING was probed. So a single lap carrying `OUR_PIN_PENDING` sits in a green
# run: the `probed >= 1` floor is satisfied by the other thirty laps, and the one
# field that names the tree a peer must fetch says nothing at all.
#
# That is the shape `CLAUDE.md` names — *can this check be satisfied by finding
# nothing?* — arriving one level up: the floor stops an EMPTY sweep and does not
# stop an INDIVIDUALLY empty row. Round-16 lap 5 was written with the placeholder
# in both fields, `handshake.py --check` passed, all four gates passed, and the
# lap was one step from being handed over naming a commit that does not exist.
#
# The check has to tell a placeholder from a DELIBERATE prose value, because we
# have eleven of the latter: rounds 8-11 wrote *"see §G — a lap cannot carry the
# hash of a tree containing it"*, which is true, useful to a reader, and must keep
# passing. The distinction is that prose is a sentence a peer can act on and a
# placeholder is a token that means nothing outside the author's head.

#: Tokens that mean "not filled in yet" wherever they appear in a wire value.
#:
#: **The boundary is `(?<![A-Za-z0-9])`, not `\b`, and that is not a style
#: choice.** The first version of this pattern used `\b(?:...|PENDING)\b` and
#: PASSED against `OUR_PIN_PENDING` — the literal value it was written for — because
#: `_` is a word character, so there is no word boundary between `PIN` and
#: `PENDING`. The positive-shape test below is what failed and reported it.
#:
#: Worth the comment because it is this repository's own recurring lesson at
#: minimum size: a check written for one specific value, which does not catch that
#: value, in a green run. The pair caught it; either one alone would not have.
_PLACEHOLDER: Final[re.Pattern[str]] = re.compile(
    r"(?<![A-Za-z0-9])(?:TODO|TBD|FIXME|XXX|PENDING)(?![A-Za-z0-9])"
    r"|<[^>\n]{1,40}>",
    re.IGNORECASE,
)

#: Wire fields that name a commit and therefore cannot hold a placeholder.
_PROVENANCE_FIELDS: Final[tuple[str, ...]] = (
    "HANDSHAKE-OUR-PIN",
    "HANDSHAKE-FROM-COMMIT",
)


def _wire_value(text: str, key: str) -> str | None:
    """The value of wire field ``key``, or None when the field is absent."""
    match = re.search(rf"^{re.escape(key)}:[ \t]*(?P<v>.+)$", text, re.MULTILINE)
    return match.group("v").strip() if match is not None else None


def _provenance_values() -> list[tuple[str, str, str]]:
    """``(lap name, field, value)`` for every provenance field we have written."""
    base = _REPO_ROOT / "docs" / "handshake"
    out: list[tuple[str, str, str]] = []
    for sub in ("outbound", "verified"):
        for path in sorted((base / sub).glob("*.md")):
            text = path.read_text(encoding="utf-8")
            for key in _PROVENANCE_FIELDS:
                value = _wire_value(text, key)
                if value:
                    out.append((path.name, key, value))
    return out


def test_there_are_provenance_fields_to_check() -> None:
    """The floor. Everything below passes trivially over an empty list."""
    found = _provenance_values()
    assert len(found) >= 40, f"only {len(found)} provenance fields found"


def test_no_provenance_field_carries_an_unresolved_placeholder() -> None:
    """`OUR_PIN_PENDING`, `TODO`, `<sha>` — a value the peer cannot resolve.

    Refused wherever it appears, in both fields, because the failure is the same
    either way: the lap claims a provenance and names nothing.
    """
    problems = [
        f"{name}: {field} = {value!r} contains {m.group(0)!r}"
        for name, field, value in _provenance_values()
        if (m := _PLACEHOLDER.search(value)) is not None
    ]
    assert not problems, (
        "a lap's provenance field is not filled in:\n  "
        + "\n  ".join(problems)
        + "\n\nResolve it with `scripts/handshake.py::our_pin` (which searches "
        "`origin/main` first, because main is what the peer reads) before the "
        "lap is handed over. A placeholder here is INVISIBLE to "
        "test_every_declared_from_commit_is_reachable_not_merely_resolvable, "
        "which probes bare shas and silently skips everything else."
    )


def test_every_provenance_value_is_a_sha_or_a_sentence() -> None:
    """The converse, so a new placeholder spelling cannot slip the list above.

    `_PLACEHOLDER` enumerates tokens, and an enumeration only knows the ones
    somebody thought of — `OUR_PIN_UNSET` would pass it. So the shape is pinned
    positively as well: a provenance value is either a bare sha (the normal case,
    and the only thing `our_pin()` can return) or **prose of at least four
    words**, which is what the rounds-8-11 *"see §G — a lap cannot carry the hash
    of a tree containing it"* values are. A lone SCREAMING_SNAKE token is neither.
    """
    problems: list[str] = []
    shas = 0
    sentences = 0
    for name, field, value in _provenance_values():
        first = value.split()[0].strip("`,.")
        if _BARE_SHA.match(first):
            shas += 1
        elif len(value.split()) >= 4:
            sentences += 1
        else:
            problems.append(f"{name}: {field} = {value!r} is neither")
    assert shas >= 30 and sentences >= 5, (
        f"population looks wrong — {shas} shas, {sentences} sentences; this test "
        "should be measuring both kinds"
    )
    assert not problems, (
        "a provenance value is neither a bare sha nor a sentence a peer can act "
        "on:\n  " + "\n  ".join(problems)
    )


# --- A lap is not live because it is committed ---------------------------------
#
# Maintainer directive, 2026-09-14: *"a lap should not be seen as ready to read and
# use until I am told to do so and let the other repo know. And it should confirm
# that in the file as well."*
#
# This corrects a rule written ONE DAY EARLIER. When transport moved to git, this
# repo wrote *"publishing IS sending"* — which collapses two acts that had been
# separate for eighteen rounds. Under hand transport the operator **was** the
# transport, so a lap nobody had weighed simply never moved; under git, nothing stops
# a peer reading a draft, a lap found wrong ten minutes later, or one the operator
# has not yet stood behind. The fix is not a convention: the FILE declares its own
# state, so a reader never has to infer it from a commit date.


def test_the_emitted_skeleton_is_born_UNRELEASED(hs: ModuleType) -> None:
    """A lap must default to held. A default of `yes` is the old bug with a field."""
    emitted = hs.emit_outbound(19)
    assert "HANDSHAKE-READY-TO-READ:" in emitted, (
        "the emitted skeleton carries no HANDSHAKE-READY-TO-READ line, so a lap "
        "written from it declares nothing about whether it may be read"
    )
    assert hs.ready_to_read(emitted) is False, (
        "the emitted skeleton reads as RELEASED. A lap is born unannounced; "
        "--announce is the act that releases it, on the operator's instruction."
    )


def test_ready_to_read_is_TRI_STATE_and_absent_is_not_yes(hs: ModuleType) -> None:
    """`None` is a real answer and it is not consent.

    The same shape as this project's ripper-approval rule — *an unrecognised build
    tag is never reported as unapproved* — read from the other side: an absent
    release declaration is never reported as released.
    """
    assert hs.ready_to_read("HANDSHAKE-READY-TO-READ: yes — released 2026-09-14")
    assert hs.ready_to_read(f"HANDSHAKE-READY-TO-READ: {hs.READY_TO_READ_NO}") is False
    assert hs.ready_to_read("HANDSHAKE-ROUND: 19\nHANDSHAKE-VERDICT: GO") is None

    # Declared twice with different values -> refuse, per protocol §2 rule 3. A held
    # lap and a released lap in one file is the worst case to guess in.
    both = "HANDSHAKE-READY-TO-READ: yes\nHANDSHAKE-READY-TO-READ: no\n"
    assert hs.ready_to_read(both) is False

    # A declaration is what a file STATES, never what it QUOTES (§2 rule 2).
    fenced = "```\nHANDSHAKE-READY-TO-READ: yes — example only\n```\n"
    assert hs.ready_to_read(fenced) is None


def test_the_grandfather_boundary_is_pinned_and_exempts_only_hand_carried_rounds(
    hs: ModuleType,
) -> None:
    """Rounds 1-18 were hand-carried, so delivery WAS the announcement.

    Pinned as a constant and asserted here for the same reason the shared protocol
    pins its own round-8 boundary: widening an exemption has to be a visible edit,
    not a side effect. Without the boundary every historical lap would read as held
    and all eighteen closed rounds would reopen — a correctness fix that breaks the
    record it was meant to protect.
    """
    assert hs.READY_TO_READ_REQUIRED_FROM_ROUND == 19, (
        "the boundary moved. Rounds up to 18 were hand-delivered and cannot carry a "
        "field that did not exist; from 19 on, silence is not consent. Moving this "
        "later exempts rounds that COULD have declared."
    )
    assert hs.is_released_for_reading("HANDSHAKE-ROUND: 18") is True
    assert hs.is_released_for_reading("HANDSHAKE-ROUND: 19") is False
    # An explicit declaration beats the grandfather in BOTH directions.
    assert (
        hs.is_released_for_reading("HANDSHAKE-ROUND: 18\nHANDSHAKE-READY-TO-READ: no")
        is False
    )
    assert (
        hs.is_released_for_reading("HANDSHAKE-ROUND: 19\nHANDSHAKE-READY-TO-READ: yes")
        is True
    )
    # A file we cannot place at all fails closed.
    assert hs.is_released_for_reading("HANDSHAKE-VERDICT: GO") is False


def _round19(hs: ModuleType, root: Path, *, ours: str, theirs: str) -> None:
    """Write a complete round 19 whose two laps carry the given release states."""
    # The build under review is the one these laps name, as a real round's is:
    # `--announce` refuses a `GO` naming another (TASKS R412). `hs` is a module
    # loaded afresh for each test, so nothing else sees this.
    hs._fork_pin = lambda: "abc1234"
    for name in ("outbound", "inbound", "verified"):
        (root / name).mkdir(exist_ok=True)
    header = _closing(
        **{"HANDSHAKE-ROUND": "19", "HANDSHAKE-LAP": "2", "HANDSHAKE-PROTOCOL": "4"}
    )
    (root / "verified" / "round-19-lap-02.md").write_text(
        header + f"HANDSHAKE-READY-TO-READ: {ours}\n", encoding="utf-8"
    )
    (root / "outbound" / "round-19-lap-02.md").write_text(
        header + f"HANDSHAKE-READY-TO-READ: {ours}\n", encoding="utf-8"
    )
    (root / "inbound" / "round-19-lap-01.md").write_text(
        _closing(
            **{
                "HANDSHAKE-ROUND": "19",
                "HANDSHAKE-LAP": "1",
                "HANDSHAKE-PROTOCOL": "4",
                "HANDSHAKE-FROM": "cyanrip-fork",
            }
        )
        + f"HANDSHAKE-READY-TO-READ: {theirs}\n",
        encoding="utf-8",
    )


def _round19_line(hs: ModuleType, root: Path) -> str:
    return next(ln for ln in hs.round_status(root) if ln.startswith("round-19"))


def test_an_unreleased_lap_of_OURS_does_not_speak_for_us(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Committing a GO is not declaring one.

    The failure this prevents: write the lap, commit it, and the round closes — which
    makes `git commit` the release mechanism and leaves the operator, the only party
    who can weigh it, out of the loop entirely.
    """
    _round19(hs, tmp_path, ours=hs.READY_TO_READ_NO, theirs="yes — released")
    line = _round19_line(hs, tmp_path)
    assert line.endswith("OPEN"), line
    # AND IT SAYS WHY. "no verdict" and "a verdict we have not released" are
    # different states; a gate that renders them identically sends the next reader
    # looking for a missing file.
    assert "NOT released to read" in line and "round-19-lap-02.md" in line, (
        f"the status line does not name the held lap: {line!r}. A reader must be "
        "able to see that --announce is the fix, without reading the source."
    )


def test_an_unreleased_lap_of_THEIRS_does_not_speak_for_them(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The direction that only exists because we can now read their tree.

    Under git transport we can fetch their repo before their operator has released a
    lap. A file we CAN read is not one we may act on, and closing a round on their
    draft would make their draft our decision.
    """
    _round19(hs, tmp_path, ours="yes — released", theirs=hs.READY_TO_READ_NO)
    line = _round19_line(hs, tmp_path)
    assert line.endswith("OPEN"), line
    assert "NOT released to read" in line and "round-19-lap-01.md" in line, line


def test_releasing_both_laps_lets_the_round_close(
    hs: ModuleType, tmp_path: Path
) -> None:
    """THE FLOOR: this gate must still be able to say yes.

    Every assertion above is a refusal, and a gate that can only refuse is a wall.
    Without this, narrowing the release rule until nothing ever closes would pass the
    whole file — `CLAUDE.md`'s *can this check be satisfied by finding nothing?*
    asked of a set of refusals.
    """
    _round19(hs, tmp_path, ours="yes — released", theirs="yes — released")
    assert _round19_line(hs, tmp_path).endswith("CLOSED"), _round19_line(hs, tmp_path)


def test_announce_flips_exactly_one_lap_and_proves_the_edit_landed(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The act that releases a lap, and its read-back.

    `announce_lap` re-reads the file and re-derives the answer rather than trusting
    its own write. A tool that reports success without changing the result is the
    failure this field exists to prevent, arriving through the tool that sets it —
    and this repo has four recorded instances of an edit that silently did not land.
    """
    lap = tmp_path / "verified" / "round-19-lap-02.md"
    _round19(hs, tmp_path, ours=hs.READY_TO_READ_NO, theirs="yes — released")

    assert hs.announce_lap(lap, on="2026-09-14") == 0
    text = lap.read_text(encoding="utf-8")
    assert hs.ready_to_read(text) is True
    assert "2026-09-14" in text, "the release date is not recorded in the file"
    assert "operator" in text, (
        "the released line does not say WHO released it. The field exists to record "
        "that a person stood behind the lap, not merely that a flag moved."
    )


@pytest.mark.parametrize(
    ("case", "expect_in_stderr"),
    [
        ("missing", "no such lap"),
        ("inbound", "INBOUND"),
        ("already", "already released"),
        ("nofield", "nothing to flip"),
    ],
)
def test_announce_REFUSES_rather_than_guessing(
    hs: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    case: str,
    expect_in_stderr: str,
) -> None:
    """Four ways to release something nobody meant to, each refused by name.

    `inbound` is the one worth stating out loud: the peer's operator releases the
    peer's laps. Announcing one here would record OUR operator standing behind THEIR
    file, which is a claim we have no standing to make.
    """
    _round19(hs, tmp_path, ours=hs.READY_TO_READ_NO, theirs=hs.READY_TO_READ_NO)
    targets = {
        "missing": tmp_path / "verified" / "round-19-lap-99.md",
        "inbound": tmp_path / "inbound" / "round-19-lap-01.md",
        "already": tmp_path / "verified" / "round-19-lap-02.md",
        "nofield": tmp_path / "verified" / "round-19-lap-03.md",
    }
    if case == "already":
        assert hs.announce_lap(targets["already"], on="2026-09-14") == 0
        capsys.readouterr()
    if case == "nofield":
        targets["nofield"].write_text(
            "HANDSHAKE-ROUND: 19\nHANDSHAKE-VERDICT: GO\n", encoding="utf-8"
        )

    assert hs.announce_lap(targets[case]) == 2, f"{case} was not refused"
    assert expect_in_stderr in capsys.readouterr().err


def test_the_real_record_did_not_reopen_when_this_rule_landed(hs: ModuleType) -> None:
    """The regression the grandfather boundary exists to prevent, checked directly.

    A correctness fix expands the reachable state space, and the states a bug was
    hiding arrive already believed-in (`CLAUDE.md`). Here the risk runs the other
    way: getting the boundary wrong would mark every historical lap held and reopen
    eighteen closed rounds, blocking every release. Asserted against the real
    `docs/handshake/` rather than a fixture, because that is the artifact that would
    actually break.
    """
    lines = [ln for ln in hs.round_status() if ln.startswith("round-")]
    numbers = [int(re.match(r"round-(\d+)", ln).group(1)) for ln in lines]  # type: ignore[union-attr]
    assert len(lines) >= 19, (
        f"only {len(lines)} round(s) found in the real record; this check would pass "
        "by not looking"
    )
    # THE NEWEST ROUND IS ALLOWED TO BE OPEN — that is what a round in flight is,
    # and it is the normal state for most of a round's life. What this test exists
    # to catch is a *closed* round being reopened by the release rule, so the
    # population is every round the newest one supersedes. Scoping it to "all
    # rounds" made it fail the moment round 19 opened, which would have taught the
    # next reader that the fix is to delete the assertion.
    in_flight = max(numbers)
    settled = [ln for ln, n in zip(lines, numbers, strict=True) if n != in_flight]
    assert len(settled) >= 18, (
        f"only {len(settled)} settled round(s) to check; this check would pass by "
        "not looking"
    )
    reopened = [ln for ln in settled if ln.endswith("OPEN")]
    assert not reopened, (
        "the release rule reopened closed round(s) in the real record:\n  "
        + "\n  ".join(reopened)
        + "\nEvery lap up to round 18 was hand-carried, so delivery WAS the "
        "announcement — check READY_TO_READ_REQUIRED_FROM_ROUND."
    )


# --------------------------------------------------------------------------- #
# The opener floor (§1a — the provider opens, so their lap 1 is not a reply).
# --------------------------------------------------------------------------- #


def test_the_opener_floor_is_not_empty(hs: ModuleType) -> None:
    """A floor of zero subjects is an exemption wearing a check's name.

    ``check_inbound`` stops applying the A–J return-file table to an inbound
    lap 1. That narrowing is right and it is also the exact shape this repo
    refuses elsewhere — *can this check be satisfied by finding nothing?* — so
    the replacement has to have something in it, and every subject has to have
    something to match on.
    """
    assert hs.OPENER_SUBJECTS, "an opener floor with no subjects is a free pass"
    for subject in hs.OPENER_SUBJECTS:
        assert subject.keywords, f"{subject.key} has no keywords to match on"
        assert subject.why.strip(), f"{subject.key} does not say why it is required"


def test_every_committed_opener_passes_the_opener_floor(hs: ModuleType) -> None:
    """The artifacts settle it, not my memory of them (§5.u).

    Nine of the thirteen inbound lap-1 files failed ``check_inbound`` before this
    branch existed — every opener from round 15 on except round 16, which is the
    lone one that happened to letter its sections ``## A``…``## J``. Each of those
    complaints was ours. Scoped to the rounds that carry a declared lap, because a
    pre-header file has no ``HANDSHAKE-LAP`` to be recognised by and those rounds
    predate §1a anyway — we opened them.
    """
    inbound = _REPO_ROOT / "docs" / "handshake" / "inbound"
    openers = [
        path
        for path in sorted(inbound.glob("round-*-lap-01.md"))
        if hs.wire_fields(path.read_text(encoding="utf-8")).get("HANDSHAKE-LAP") == "1"
    ]
    assert len(openers) >= 11, (
        f"only {len(openers)} declared opener(s) found — this check would pass by "
        "not looking"
    )
    # Scoped to SECTION-shaped complaints. Header conformance is a different
    # check with its own grandfathering, and round 8 lap 1 really is missing
    # three required fields — a true complaint, predating this branch, and not
    # the thing under test. Folding it in here would make this test fail for a
    # reason it does not describe.
    failures = {
        path.name: [
            problem
            for problem in hs.check_inbound(path)
            if not problem.startswith(f"{path.name}:")
        ]
        for path in openers
    }
    assert not any(failures.values()), {k: v for k, v in failures.items() if v}


def test_an_opener_that_fixes_no_close_condition_is_REFUSED(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The one property a lap 1 cannot be a lap 1 without (§6a-bis R1 / S-13).

    Round 7 ran 37 laps because it had no closing condition that could not be
    extended. A gate that accepts an opener which fixes none is the gate that
    would let it happen again, and "we relaxed the opener check" is exactly how
    it would be reintroduced.
    """
    header = (
        "HANDSHAKE-PROTOCOL: 4\nHANDSHAKE-ROUND: 20\nHANDSHAKE-LAP: 1\n"
        "HANDSHAKE-FROM: cyanrip-fork\nHANDSHAKE-VERDICT: OPEN\n"
        "HANDSHAKE-APP-VERSION: platterpus 0.6.47\n"
        "HANDSHAKE-RIPPER-VERSION: cyanrip 0.9.4 (platterpus-fork-gfe4d2c4)\n"
        "HANDSHAKE-PIN: fe4d2c4\n\n"
    )
    body = "# Round 20, lap 1\n\nHere is a pin and some prose about it.\n"

    bare = tmp_path / "round-20-lap-01.md"
    bare.write_text(header + body, encoding="utf-8")
    problems = hs.check_inbound(bare)
    assert any("Close conditions" in p for p in problems), problems

    # And it passes the moment the subject is written, so the refusal is about
    # the content and not about the file being synthetic.
    fixed = tmp_path / "round-20-lap-01-fixed.md"
    fixed.write_text(
        header
        + body
        + "\n## 0. Close conditions, fixed here under S-13\n\nCC-1: one rip on "
        "real hardware with the report's provenance fields populated.\n",
        encoding="utf-8",
    )
    assert hs.check_inbound(fixed) == [], hs.check_inbound(fixed)


def test_the_opener_and_reply_tables_are_never_both_applied(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Two tables over one document reproduces the phantom complaints.

    The opener branch runs *instead of* the A–J sweep, never as well as it. Uses
    the real shape — a numbered opener, which is what every opener since round 15
    has been — so a regression here fails against the document the fork actually
    sends rather than against a fixture built to pass.
    """
    path = tmp_path / "round-20-lap-01.md"
    path.write_text(
        "HANDSHAKE-PROTOCOL: 4\nHANDSHAKE-ROUND: 20\nHANDSHAKE-LAP: 1\n"
        "HANDSHAKE-FROM: cyanrip-fork\nHANDSHAKE-VERDICT: OPEN\n"
        "HANDSHAKE-APP-VERSION: platterpus 0.6.47\n"
        "HANDSHAKE-RIPPER-VERSION: cyanrip 0.9.4 (platterpus-fork-gfe4d2c4)\n"
        "HANDSHAKE-PIN: fe4d2c4\n\n"
        "# Round 20, lap 1\n\n"
        "## 0. Close conditions, fixed here under S-13\n\n"
        "CC-1: one rip on real hardware.\n\n"
        "## 1. What this round does not do\n\nIt does not move the pin.\n",
        encoding="utf-8",
    )
    problems = hs.check_inbound(path)
    lettered = [p for p in problems if re.match(r"^§[A-J] ", p)]
    assert not lettered, (
        "the return-file table leaked onto an opener — this is the defect, and "
        f"it is the one that produced 9 phantom complaints per lap: {lettered}"
    )


# --------------------------------------------------------------------------- #
# The reply floor — the outbound mirror of the opener floor above.
# --------------------------------------------------------------------------- #


def test_the_reply_floor_is_a_strict_subset_and_is_not_empty(hs: ModuleType) -> None:
    """Narrowing, not replacing — and not narrowing to nothing.

    `REPLY_SECTIONS` is derived from `OUTBOUND_SECTIONS` rather than retyped, so a
    section cannot exist in the floor without existing in the full spec. The floor
    still has to contain something: an empty one would make `check_outbound` a
    function that always returns `[]` for every lap we actually send.
    """
    assert hs.REPLY_SECTIONS, "a reply floor with no sections is a free pass"
    assert set(hs.REPLY_SECTIONS) < set(hs.OUTBOUND_SECTIONS), (
        "the reply floor must be a strict subset of the outbound spec"
    )


def test_the_OPENER_ONLY_sections_are_gone_from_the_reply_floor(
    hs: ModuleType,
) -> None:
    """The three a reply has no business carrying, named rather than counted.

    Two of them are not merely misplaced but **false**: *"they do not have this
    repo"* was wrong for the whole life of this protocol, and the shared rigour
    bar now lives in the two jointly-owned files where a per-lap restatement would
    be a second copy that can drift.
    """
    keys = {section.key for section in hs.REPLY_SECTIONS}
    for opener_only in ("ReturnSpec", "Rigour", "Requirements"):
        assert opener_only not in keys, (
            f"{opener_only} is an opener's work — §1a gave the opening to the "
            "provider, so a lap of ours is a reply"
        )


def test_a_lap_1_of_OURS_is_still_held_to_the_full_spec(hs: ModuleType) -> None:
    """§1a's E3: the operator may hand us the opening, in writing.

    Rare and bounded, but real — and an opener genuinely does owe the return-file
    spec and the pin's binding terms. Failing closed also covers a file whose lap
    cannot be read at all.
    """
    for header in ("HANDSHAKE-LAP: 1\n", ""):
        problems = hs.check_outbound(header + "# a lap with no sections at all\n")
        missing = {p.split("'")[1] for p in problems}
        assert "The return-file spec" in missing, (header, problems)


def test_every_committed_outbound_lap_is_free_of_ROLE_shaped_complaints(
    hs: ModuleType,
) -> None:
    """The measurement that made this a defect rather than a preference.

    Nine of our thirty-two committed outbound laps failed our own outbound
    checker, every one of them over sections an opener owes and a reply does not.
    What may remain are **true** complaints about historical laps that really did
    omit a section — round 14's fast exchanges carry no *Corrections* heading —
    and those are a record of a gap rather than a category error.
    """
    outbound = _REPO_ROOT / "docs" / "handshake" / "outbound"
    laps = sorted(outbound.glob("round-*-lap-*.md"))
    assert len(laps) >= 25, f"only {len(laps)} committed outbound laps found"
    offenders: dict[str, list[str]] = {}
    for path in laps:
        problems = hs.check_outbound(path.read_text(encoding="utf-8", errors="replace"))
        role = [
            p
            for p in problems
            if any(t in p for t in ("return-file", "rigour", "Requirements"))
        ]
        if role:
            offenders[path.name] = role
    assert not offenders, offenders


def test_CONFIRMATIONS_recognises_the_words_a_real_lap_uses(
    hs: ModuleType,
) -> None:
    """The §F lesson, applied one direction over and in the same file.

    Round 19 lap 2 headed this section *"Your claims, re-derived rather than
    accepted"* and did precisely what the section's own description asks — the
    peer's claims run against their own tree, with the commands. `--check`
    reported it missing, because the keyword list required a word the section had
    no reason to use.
    """
    section = next(s for s in hs.REPLY_SECTIONS if s.key == "Confirmations")
    for word in ("re-derived", "reproduced", "verified"):
        assert word in section.keywords, (word, section.keywords)
    text = (
        "HANDSHAKE-LAP: 2\n\n# lap\n\n## Corrections\n\n## Your claims, "
        "re-derived rather than accepted\n\n## Questions\n\n## Explicitly not asking\n"
    )
    assert hs.check_outbound(text) == [], hs.check_outbound(text)


def test_close_by_never_reaches_a_verdict() -> None:
    """R2: `HANDSHAKE-CLOSE-BY` is advisory. It must not decide anything.

    Round 20 §0.1 — both sides answered *enforce* in R2's own sense of the word,
    **print, never block**, and both built it. The fork's structural argument is
    better than the guard we would have written and is adopted verbatim: *"a rule
    that must not affect a verdict is safest when it cannot reach the code that
    forms one"*, rather than reaching it behind a condition a later reader can
    simplify away.

    So this asserts the SEPARATION rather than the behaviour: `round_status` — the
    function that forms the verdict and whose output the release gate greps — must
    not call `close_by_lines`, transitively or otherwise. Checked against the
    source, because the property is "does not depend on", and a value-level test
    cannot see a dependency that happens to be inert today.
    """
    import inspect

    hs = _load()
    body = inspect.getsource(hs.round_status)
    assert "close_by" not in body, (
        "round_status now references close_by — the advisory report has reached "
        "the function that forms the verdict, which is exactly what R2 forbids"
    )
    # And the release gate's own text, for the same reason one directory over.
    gate = inspect.getsource(hs.main)
    status_branch = gate[gate.find("if args.release_gate") :]
    assert "close_by" not in status_branch, (
        "the release-gate branch references close_by; CLOSE-BY must never gate"
    )


def test_the_close_by_report_refuses_a_bare_date_rather_than_assuming_midnight() -> (
    None
):
    """A bare date names no timezone, and guessing gave two answers in one afternoon.

    `datetime.fromisoformat` parses `2026-08-14` happily and returns a NAIVE
    datetime, so the only thing between that and a confident wrong answer is the
    `tzinfo` branch. Asserted on the WORDING, not merely on the word "timezone":
    the fork reported that their first version of this test passed with the guard
    reverted, because both branches' messages contained that word — a pattern
    matching both branches asserts nothing about either.
    """
    hs = _load()
    bare = hs._close_by_verdict("2026-08-14")
    assert bare.startswith("unknown (a bare date"), (
        f"a bare date must be refused as unreadable, not defaulted; got {bare!r}"
    )
    instant = hs._close_by_verdict("2099-01-01T00:00:00Z")
    assert "day(s) remaining" in instant and "unknown" not in instant, (
        f"a well-formed future instant must report remaining days; got {instant!r}"
    )
    passed = hs._close_by_verdict("2020-01-01T00:00:00Z")
    assert "has PASSED" in passed, f"a past instant must say so; got {passed!r}"


def test_status_prints_close_by_only_for_rounds_that_are_not_closed() -> None:
    """TASKS row *--status prints close-by countdowns for CLOSED rounds* (docs/archive/tasks-closed-to-2026-11-16.md): a countdown on a finished round is noise above the one that
    matters, so `--status` drops it at the PRINT SITE, and counts what it dropped.

    Three states are pinned: a CLOSED round's lines go; an OPEN round's stay; and a
    round with no status line at all stays, so a round the filter cannot read is
    never hidden. The dropped rounds are named on a line of their own, because a
    list that shrank without saying so reads as "no other round declared one".
    """
    hs = _load()
    status = [
        "round-19: sent=yes returned=yes we-verified=yes they-verified=yes -> CLOSED",
        "round-28: sent=yes returned=yes we-verified=NO they-verified=yes -> OPEN",
    ]
    close_by = [
        "round 19 close-by: 2026-09-28T23:59:59Z, 1 day(s) remaining",
        "round 19 close-by: set in lap 3, not lap 1 -- R2 says lap 1",
        "round 28 close-by: 2026-10-24T23:59:59Z, 27 day(s) remaining",
        "round 29 close-by: none declared -- R2 requires one in lap 1",
    ]
    printed = hs.close_by_lines_to_print(close_by, status)
    assert not any(line.startswith("round 19 ") for line in printed), printed
    assert "round 28 close-by: 2026-10-24T23:59:59Z, 27 day(s) remaining" in printed
    assert "round 29 close-by: none declared -- R2 requires one in lap 1" in printed
    assert printed[-1].startswith("close-by: not shown for 1 CLOSED round(s) (19)")
    # Nothing to drop, nothing added: the count line appears only for a real drop.
    assert hs.close_by_lines_to_print(close_by[2:], status) == close_by[2:]


def test_status_on_the_real_record_counts_the_closed_rounds_it_leaves_out(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The same, through `main`, on the committed record, where rounds 8 to 27 are
    CLOSED and each declared (or failed to declare) a close-by. The exit status is
    still read from the verdict lines alone.
    """
    hs = _load()
    status_exit = hs.main(["--status"])
    out = capsys.readouterr().out
    verdict_lines = hs.round_status()
    assert status_exit == (
        1
        if any(ln.endswith("OPEN") for ln in verdict_lines)
        or hs.illegal_transition_blockers(verdict_lines)
        else 0
    )
    closed = [
        int(m.group(1))
        for ln in verdict_lines
        if (m := re.match(r"^round-(\d+): .* -> CLOSED", ln))
        and int(m.group(1)) >= hs.CLOSE_BY_FROM_ROUND
    ]
    # NON-TRIVIALITY: the record has closed rounds that declare a close-by, so the
    # filter has something to drop.
    assert len(closed) >= 10, closed
    for num in closed:
        assert f"round {num:2d} close-by:" not in out, num
    assert f"not shown for {len(closed)} CLOSED round(s)" in out, out


def test_close_by_is_attributed_to_the_earliest_lap_across_every_directory() -> None:
    """Round 20 §1, found by the fork in our code within hours of it shipping.

    The first version built its lap list **directory-major** — all of `outbound/`,
    then all of `inbound/` — with `sorted()` inside each directory. `declared[0]`
    was therefore not the earliest lap but *the earliest lap in the first directory
    that had one*, and that tuple order has nothing to do with laps.

    Rounds 13 and 14 were reported as "set in lap 2, not lap 1" when their lap 1 —
    the fork's, so it lives in `inbound/` — declares the field. Rounds 8 and 19 came
    out right only because no outbound lap of ours declared it at all, which is the
    uncomfortable kind of agreement: the output matched wherever our own side
    happened to stay silent.

    Asserted against the REAL record rather than a fixture, because the committed
    files are what settled the disagreement: two implementations of one spec
    disagreeing on byte-identical input, resolved by reading the files.
    """
    hs = _load()
    lines = hs.close_by_lines()
    for round_number in (13, 14):
        provenance = [
            line
            for line in lines
            if line.startswith(f"round {round_number:2d} close-by:")
            and "set in lap" in line
        ]
        assert not provenance, (
            f"round {round_number}'s CLOSE-BY is declared in its lap 1 (the fork's, "
            f"in inbound/) and must not be attributed to a later lap: {provenance}"
        )
    # NON-TRIVIALITY: the check above passes if the reporter emits nothing at all,
    # and a provenance line that CAN still fire is what makes its absence mean
    # something. Round 19's really was set in lap 3 and must still say so.
    assert any(
        line.startswith("round 19 close-by:") and "set in lap 3" in line
        for line in lines
    ), "round 19's CLOSE-BY was set in lap 3 and the reporter must still report it"


def test_a_later_lap_declaring_another_close_by_is_reported_whichever_side() -> None:
    """The fork's round 36 lap 5 S15: our laps 2 and 3 declared 2026-11-30 against
    their lap 1's 2026-11-20, and R2 sets the field once. Our report read only the
    first declaration, so it said nothing. Asserted against the real record: both
    of our laps are reported, and a lap that repeats lap 1's instant is not."""
    hs = _load()
    lines = [
        line for line in hs.close_by_lines() if line.startswith("round 36 close-by:")
    ]
    differing = [line for line in lines if "never extended" in line]
    assert any("round-36-lap-02.md" in line for line in differing), lines
    assert any("round-36-lap-03.md" in line for line in differing), lines
    # Their lap 4 and lap 5 carry lap 1's own instant, so neither may be reported.
    assert not any(
        "round-36-lap-04.md" in line or "round-36-lap-05.md" in line
        for line in differing
    ), lines


def test_a_laps_number_is_read_from_its_declaration_not_its_filename() -> None:
    """The filename is a SECOND description of the lap number, so it needs a check.

    `docs/handshake-protocol.md` orders laps by the declared `HANDSHAKE-LAP`. The
    fork reads that field and pins it; ours read the filename until round 20 lap 3
    pointed at the line. Two descriptions of one fact, with nothing comparing them,
    is the shape this repo refuses everywhere else.
    """
    from pathlib import Path

    hs = _load()
    # A file whose NAME says lap 9 and whose DECLARATION says lap 2: the declaration
    # wins, or the ordering above is decided by the wrong key.
    assert hs._declared_lap(Path("round-20-lap-09.md"), {"HANDSHAKE-LAP": "2"}, 20) == 2
    # No declaration (the pre-header rounds) falls back to the name, then to lap 1.
    assert hs._declared_lap(Path("round-20-lap-09.md"), {}, 20) == 9
    assert hs._declared_lap(Path("notes.md"), {}, 20) == hs.DEFAULT_LAP


# ---------------------------------------------------------------------------
# A STALE PEER TRANSCRIPTION MUST NOT HOLD A CLOSED ROUND OPEN.
#
# `HANDSHAKE-PEER-VERDICT` is the author transcribing what the OTHER side had
# declared when they wrote. On a round's final lap somebody speaks last, and the
# side that spoke FIRST can only ever have transcribed `OPEN` — the closing
# verdict did not exist yet. Requiring that transcription to read `GO` therefore
# made the gate satisfiable only by rounds the PEER closes.
#
# Round 22 is the first round we closed. Their lap 3 declared `GO` with a
# pre-commit — *"if your lap declares GO this round closes at four"* — so no lap
# 5 of theirs exists to record our GO, and `--status` printed its own
# contradiction: `we-verified=yes (GO) they-verified=yes (GO)  -> OPEN`, with
# `--release-gate` refusing every future release off the back of it.
#
# The tests below pin the discharge AND its two limits, because a discharge with
# no limit is just a deleted check.
# ---------------------------------------------------------------------------


def _pair(tmp_path: Path, *, our_lap: int, their_lap: int, their_peer: str) -> None:
    """Lay down one round as two closing files, ours and theirs.

    Round 9 deliberately: it predates the release-state field, so these fixtures
    exercise the verdict logic without also having to satisfy
    `HANDSHAKE-READY-TO-READ` — which is a different gate with its own tests.
    """
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir(exist_ok=True)
    (tmp_path / "inbound" / f"round-09-lap-{their_lap:02d}.md").write_text(
        _closing(
            **{
                "HANDSHAKE-FROM": "cyanrip-fork",
                "HANDSHAKE-LAP": str(their_lap),
                "HANDSHAKE-PEER-VERDICT": their_peer,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "outbound" / f"round-09-lap-{our_lap:02d}.md").write_text(
        _closing(**{"HANDSHAKE-LAP": str(our_lap)}),
        encoding="utf-8",
    )


def test_a_round_closes_when_WE_speak_last_and_they_transcribed_OPEN(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The round-22 shape: their lap 3 GO, our lap 4 GO, their copy of us stale."""
    _pair(tmp_path, our_lap=4, their_lap=3, their_peer="OPEN")
    line = hs.round_status(tmp_path)[0]
    assert line.endswith("CLOSED"), line


def test_a_transcribed_peer_HOLD_still_blocks_the_close(
    hs: ModuleType, tmp_path: Path
) -> None:
    """`HOLD` is an OBJECTION, not silence, and the discharge must not reach it.

    This is the case the original check was written for, and the one a careless
    widening would have taken with it: "they did not object" is never "they
    agreed".
    """
    _pair(tmp_path, our_lap=4, their_lap=3, their_peer="HOLD")
    line = hs.round_status(tmp_path)[0]
    assert line.endswith("OPEN"), line


def test_an_OPEN_transcription_is_NOT_discharged_when_our_GO_came_FIRST(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Staleness is what excuses the `OPEN`, and staleness needs the ordering.

    If our verdict predates their file and they *still* wrote `OPEN`, the two
    sides disagree about what we said. That is a real discrepancy, not a
    transcription lag, and dropping the ordering condition would have silently
    accepted it.
    """
    _pair(tmp_path, our_lap=2, their_lap=3, their_peer="OPEN")
    line = hs.round_status(tmp_path)[0]
    assert line.endswith("OPEN"), line


def test_close_blockers_reports_the_not_yet_spoken_case_as_its_own_blocker(
    hs: ModuleType,
) -> None:
    """Per-file, an `OPEN` transcription is still a blocker — just a NAMED one.

    The round-level caller is the only one holding the evidence that discharges
    it (our own first-hand verdict plus the lap ordering), so the per-file check
    must keep reporting it rather than guessing at a round-level fact.
    """
    text = _closing(**{"HANDSHAKE-PEER-VERDICT": "OPEN"})
    blockers = hs.close_blockers(text, round_hint=9)
    assert hs.PEER_VERDICT_NOT_YET_SPOKEN in blockers, blockers
    # And it is distinguishable from the objection case, which is the whole point
    # of naming it: matching on "peer verdict" alone would catch both.
    hold = hs.close_blockers(
        _closing(**{"HANDSHAKE-PEER-VERDICT": "HOLD"}), round_hint=9
    )
    assert hs.PEER_VERDICT_NOT_YET_SPOKEN not in hold, hold
    assert hold, "a transcribed HOLD must still block"


# --- The pin-roll trigger: a lap may not promise what the code does not do --------
#
# Round 24 lap 2 wrote, by hand, that our `FORK_PIN` would roll "when round 24
# closes on BOTH gates". Our suite rolls it on OUR gate's close and forbids waiting.
# The sent lap is immutable; these pin the mechanism that stops the next one.


def _round_25_outbound(hs: ModuleType, tmp_path: Path, text: str) -> Path:
    outbound = tmp_path / "outbound"
    outbound.mkdir(parents=True, exist_ok=True)
    path = outbound / "round-25-lap-02.md"
    path.write_text(text.replace("HANDSHAKE-LAP: 1", "HANDSHAKE-LAP: 2"), "utf-8")
    return path


def _pin_policy_problems(problems: list[str]) -> list[str]:
    return [p for p in problems if "HANDSHAKE-PIN-POLICY" in p]


def test_the_emitted_skeleton_states_the_pin_roll_trigger_our_code_enforces(
    hs: ModuleType,
) -> None:
    """The skeleton writes the trigger, and the check it cites really exists — a
    citation to a test that has been renamed away is the stale-promise shape again."""
    skeleton = hs.emit_outbound(hs.PIN_ROLL_TRIGGER_FROM_ROUND)
    policy = hs.wire_fields(skeleton).get("HANDSHAKE-PIN-POLICY")
    assert policy is not None and hs.PIN_ROLL_TRIGGER in policy, policy
    test_file, test_name = hs.PIN_ROLL_ENFORCED_BY.split("::")
    source = (_REPO_ROOT / test_file).read_text(encoding="utf-8")
    assert f"def {test_name}(" in source, (
        f"{hs.PIN_ROLL_ENFORCED_BY} no longer exists, so every lap we emit cites a "
        "check that is not there"
    )
    # And the check's own failure text still says what the trigger says: it rolls on
    # a CLOSED round and forbids waiting. If that test is ever relaxed to wait for the
    # peer's gate, this constant is the thing that must change with it.
    assert "A CLOSED round approves the pin it DECLARES" in source


def test_a_round_25_lap_promising_another_pin_roll_trigger_is_refused(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Round 24 lap 2's own wording, in a round-25 lap, fails `--check`."""
    skeleton = hs.emit_outbound(25)
    ok = _round_25_outbound(hs, tmp_path, skeleton)
    assert _pin_policy_problems(hs.check_outbound_paths(ok)) == []

    promised = re.sub(
        r"^HANDSHAKE-PIN-POLICY: .*$",
        "HANDSHAKE-PIN-POLICY: **Our `FORK_PIN` rolls `2cce60d` → `3e01bb3` when "
        "round 24 closes on BOTH gates** — on your pre-committed next lap",
        skeleton,
        flags=re.M,
    )
    assert promised != skeleton
    bad = _round_25_outbound(hs, tmp_path / "bad", promised)
    problems = _pin_policy_problems(hs.check_outbound_paths(bad))
    assert problems and "does not state the roll trigger" in problems[0], problems

    absent = re.sub(r"^HANDSHAKE-PIN-POLICY: .*\n", "", skeleton, flags=re.M)
    gone = _round_25_outbound(hs, tmp_path / "gone", absent)
    problems = _pin_policy_problems(hs.check_outbound_paths(gone))
    assert problems and "declares no HANDSHAKE-PIN-POLICY" in problems[0], problems


def test_the_sent_round_24_lap_is_grandfathered_not_rewritten() -> None:
    """Round 24 lap 2 is SENT and immutable; the rule starts at round 25, and the
    correction travels as prose in our next lap. Checking it must not fail."""
    hs = _load()
    lap = _REPO_ROOT / "docs" / "handshake" / "outbound" / "round-24-lap-02.md"
    assert "closes on BOTH gates" in lap.read_text(encoding="utf-8")
    assert hs.PIN_ROLL_TRIGGER_FROM_ROUND == 25
    assert _pin_policy_problems(hs.check_outbound_paths(lap)) == []


# --- Recorded overrides at release: printed, and no longer waited on (v8) --------
#
# Until protocol v8 a release our updater offers on stable was held while a round
# was open (N4, 2026-09-23) unless a released lap of ours recorded a §6b override
# naming its tag. v8 retired the hold (§6b, E1, E9). Rows C31 and C32 still bind:
# an override without -BY/-WHY, or in a held lap, is refused, and an honoured one
# is printed every time the round's state is. These tests hold both, at the one
# place our gate reads overrides.


def _open_round_world(
    hs: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Round 9 OPEN — sent, nothing back — as the gate's own tests build it."""
    for sub in ("outbound", "inbound", "verified"):
        (tmp_path / sub).mkdir()
    (tmp_path / "outbound" / "round-9.md").write_text("x", encoding="utf-8")
    monkeypatch.setattr(hs, "HANDSHAKE_DIR", tmp_path)
    monkeypatch.setattr(hs, "CURRENT_ROUND", 9)
    return tmp_path


def _override_lap(root: Path, **fields: str | None) -> Path:
    """A lap of ours in round 9 recording an override. ``None`` omits a field."""
    header: dict[str, str | None] = {
        "HANDSHAKE-PROTOCOL": "2",
        "HANDSHAKE-ROUND": "9",
        "HANDSHAKE-LAP": "2",
        "HANDSHAKE-FROM": "platterpus",
        "HANDSHAKE-VERDICT": "OPEN",
        "HANDSHAKE-READY-TO-READ": "yes — released by the operator on 2026-09-23",
        "HANDSHAKE-OVERRIDE": "§6b — release v0.6.54 while round 9 is open",
        "HANDSHAKE-OVERRIDE-BY": "operator (rmccann), 2026-09-23",
        "HANDSHAKE-OVERRIDE-WHY": "a data-loss fix that cannot wait for the round",
    }
    header.update(fields)
    body = "\n".join(f"{k}: {v}" for k, v in header.items() if v is not None)
    path = root / "outbound" / "round-09-lap-02.md"
    path.write_text(body + "\n\nlap body\n", encoding="utf-8")
    return path


def test_a_stable_offered_tag_is_permitted_with_a_round_open(
    hs: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The N4 case under v8: a final `v0.*` our updater offers on stable, released
    with round 9 open and no override, with and without `--prerelease`. Permitted,
    and the open round is named, because v8 §6b permits any release on any channel
    once its suite passes, and the gate no longer asks the updater."""
    _open_round_world(hs, tmp_path, monkeypatch)
    for argv in (
        ["--release-gate", "--tag", "v0.6.54"],
        ["--release-gate", "--prerelease", "--tag", "v0.6.54"],
    ):
        capsys.readouterr()
        assert hs.main(argv) == 0, argv
        err = capsys.readouterr().err
        assert "round-9:" in err and "release allowed with a round OPEN" in err, err
    assert not hasattr(hs, "offered_on_stable_channel"), (
        "the gate kept its copy of the stable-channel question, which v8 retired"
    )


def test_a_recorded_section_6b_override_is_printed_beside_the_open_round(
    hs: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """C32: an honoured override is printed every time the round's state is, though
    nothing waits on it under v8. It names ONE tag, so another release prints none."""
    root = _open_round_world(hs, tmp_path, monkeypatch)
    _override_lap(root)
    capsys.readouterr()
    assert hs.main(["--release-gate", "--tag", "v0.6.54"]) == 0
    out = capsys.readouterr().out
    assert "OVERRIDE round 9" in out and "a data-loss fix" in out, out
    for other in ("v0.6.55", "v0.6.5"):
        assert hs.main(["--release-gate", "--tag", other]) == 0
        assert "OVERRIDE round 9" not in capsys.readouterr().out, other


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        ({"HANDSHAKE-OVERRIDE-WHY": None}, "C31"),
        ({"HANDSHAKE-OVERRIDE-BY": None}, "C31"),
        ({"HANDSHAKE-READY-TO-READ": "no — not announced"}, "not released"),
        ({"HANDSHAKE-OVERRIDE": "R4 — release v0.6.54 while round 9 is open"}, None),
    ],
)
def test_an_incomplete_or_unreleased_override_is_refused_and_says_why(
    hs: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fields: dict[str, str | None],
    why: str | None,
) -> None:
    """C31: an unrecorded override did not happen. Missing `-BY`/`-WHY` or a held
    lap is printed as refused, with the reason; an override of another rule is not
    read as one for this release at all. The release is permitted either way (v8)."""
    root = _open_round_world(hs, tmp_path, monkeypatch)
    _override_lap(root, **fields)
    capsys.readouterr()
    assert hs.main(["--release-gate", "--tag", "v0.6.54"]) == 0
    captured = capsys.readouterr()
    assert "OVERRIDE round 9" not in captured.out, captured.out
    if why is not None:
        assert "refused override" in captured.err and why in captured.err, captured.err
    else:
        assert "refused override" not in captured.err, captured.err


# --- K1 at release: a number the peer has already released is taken -------------


def _peer_lap_2(root: Path, ready: str) -> None:
    (root / "inbound" / "round-19-lap-02.md").write_text(
        _closing(
            **{
                "HANDSHAKE-ROUND": "19",
                "HANDSHAKE-LAP": "2",
                "HANDSHAKE-PROTOCOL": "4",
                "HANDSHAKE-FROM": "cyanrip-fork",
            }
        )
        + f"HANDSHAKE-READY-TO-READ: {ready}\n",
        encoding="utf-8",
    )


def test_announce_refuses_a_lap_number_the_peer_has_already_released(
    hs: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Round 25: their lap 2 was released at 04:56 UTC and we released a lap 2 of our
    own eight hours later. Under K1 the number was theirs from the moment they
    released it; the announce must refuse and name the number to use instead."""
    lap = tmp_path / "verified" / "round-19-lap-02.md"
    _round19(hs, tmp_path, ours=hs.READY_TO_READ_NO, theirs="yes — released")
    _peer_lap_2(tmp_path, "yes — released")
    before = lap.read_bytes()
    assert hs.announce_lap(lap, on="2026-09-23") == 2
    err = capsys.readouterr().err
    assert "already RELEASED round-19-lap-02.md" in err and "renumber" in err, err
    assert "to 3" in err, err
    assert lap.read_bytes() == before, "a refused announce changed the file"


def test_announce_is_not_blocked_by_a_peer_lap_that_is_still_HELD(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The contrast: a held peer lap claims nothing — K1 claims on release — so it
    must not block ours. Without this the guard could refuse every crossing draft."""
    lap = tmp_path / "verified" / "round-19-lap-02.md"
    _round19(hs, tmp_path, ours=hs.READY_TO_READ_NO, theirs="yes — released")
    _peer_lap_2(tmp_path, "no — published, NOT yet released for reading")
    assert hs.announce_lap(lap, on="2026-09-23") == 0


def test_announce_is_not_blocked_by_a_HIGHER_number_the_peer_released(
    hs: ModuleType, tmp_path: Path
) -> None:
    """K1 claims a number, not every number above it: round 36's operators numbered
    the fork's lap 4 to come before our lap 3, and two released laps with DIFFERENT
    numbers are not ambiguous (§2 rule 3). Our lap 2 must release past their lap 3."""
    lap = tmp_path / "verified" / "round-19-lap-02.md"
    _round19(hs, tmp_path, ours=hs.READY_TO_READ_NO, theirs="yes — released")
    (tmp_path / "inbound" / "round-19-lap-03.md").write_text(
        _closing(
            **{
                "HANDSHAKE-ROUND": "19",
                "HANDSHAKE-LAP": "3",
                "HANDSHAKE-PROTOCOL": "4",
                "HANDSHAKE-FROM": "cyanrip-fork",
            }
        )
        + "HANDSHAKE-READY-TO-READ: yes — released\n",
        encoding="utf-8",
    )
    assert hs.announce_lap(lap, on="2026-10-21") == 0


def test_wire_fields_is_cached_but_never_shares_its_result() -> None:
    """The parse is cached by text (2026-09-26: 9,389 calls, 3.3 s per `--status`),
    so the one thing that must not happen is two callers getting the same dict.

    A caller that edits the dict it was handed would otherwise change what every
    later caller reads for that file, and a gate would grade a lap on a field it
    does not contain.
    """
    hs = _load()
    text = "HANDSHAKE-ROUND: 7\nHANDSHAKE-VERDICT: GO\n"
    first = hs.wire_fields(text)
    first["HANDSHAKE-VERDICT"] = "HOLD"
    first["INJECTED"] = "x"
    second = hs.wire_fields(text)
    assert second == {"HANDSHAKE-ROUND": "7", "HANDSHAKE-VERDICT": "GO"}
    assert second is not hs.wire_fields(text)
    # And the cache is real: the parse ran once for the three calls above.
    info = hs._parse_wire_fields.cache_info()
    assert info.hits >= 2, info


# ---------------------------------------------------------------------------
# R6: a pre-commit is mandatory from lap 5, and names an event, never a lap number
# (TASKS row C5, "No R6 gate"). From round 29, so no sent lap changes meaning.
# ---------------------------------------------------------------------------


def _r6_lap(round_no: int, lap_no: int, body: str, verdict: str = "OPEN") -> str:
    return (
        f"HANDSHAKE-ROUND: {round_no}\nHANDSHAKE-LAP: {lap_no}\n"
        f"HANDSHAKE-VERDICT: {verdict}\n\n# lap\n\n{body}\n"
    )


@pytest.mark.parametrize(
    ("body", "verdict", "expect"),
    [
        # R6's own right form, and ours from round 28 lap 4.
        (
            "Our next lap is `GO` unless your run finds a defect in the pin.",
            "OPEN",
            None,
        ),
        (
            "S33 WILL: Our lap after the Full run's bundle is committed to our tree "
            "is `GO` unless our reading of it finds a defect.",
            "OPEN",
            None,
        ),
        # A peer's lap number INSIDE the event is R6's own example, and is fine.
        (
            "The first lap we send after receiving your lap 10 is **GO** unless it "
            "shows a regression.",
            "OPEN",
            None,
        ),
        # Our round 28 laps 5 and 6, word for word: the subject is an event, and
        # "our lap" followed by no number is not the numbered form.
        (
            "S46 WILL: Our lap after the Full run's bundle is committed to our tree "
            "is `GO` unless …",
            "OPEN",
            None,
        ),
        # The form R6 forbids by name.
        ("Our lap 15 is `GO` unless the rerun fails.", "OPEN", "names a lap NUMBER"),
        ("Our lap 15, after the run, is `GO` unless X.", "HOLD", "names a lap NUMBER"),
        # RECALLING a correct pre-commit is not making a numbered one (R12): the
        # subject of "is GO unless" is "our next lap", after a colon and a quote.
        # Nor is it making one at all (Q7): the quoted promise is an earlier
        # lap's, so a lap whose only pre-commit text is the quotation carries
        # none of its own. One problem, and it is not the numbered one.
        (
            'Our lap 3 bound us: *"our next lap is `GO` unless the run fails."*',
            "HOLD",
            "carries no pre-commit",
        ),
        (
            'This honours the pre-commit our lap 2 made — *"our next lap is GO '
            'unless the run fails"*.',
            "OPEN",
            "carries no pre-commit",
        ),
        # The same with curly quotes, and with a quotation that wraps a line, as
        # the record's do.
        (
            "Our lap 3 bound us: “our next lap is `GO` unless the run fails.”",
            "HOLD",
            "carries no pre-commit",
        ),
        (
            'Our lap 3 bound us: *"our next lap is `GO` unless\nthe run fails."*',
            "HOLD",
            "carries no pre-commit",
        ),
        # A recall beside the lap's OWN pre-commit, stated unquoted, passes.
        (
            'Our lap 3 bound us: *"our next lap is `GO` unless the run fails."* '
            "It failed. Our next lap is `GO` unless the re-run fails too.",
            "HOLD",
            None,
        ),
        # A quotation INSIDE the lap's own pre-commit is not the pre-commit.
        (
            'Our next lap is `GO` unless the "Full" run fails.',
            "HOLD",
            None,
        ),
        # Backticks are code, not quotation marks, and a `"` in a code span
        # opens no quotation that could swallow the pre-commit after it.
        (
            'The marker is `"`. Our next lap is `GO` unless the run fails, "as" '
            "agreed.",
            "HOLD",
            None,
        ),
        # A stray `"` (an inch mark) can hide at most the rest of its own
        # paragraph, never the pre-commit in the next one, even with another
        # stray one after it for it to pair with.
        (
            'A 5" disc was used.\n\nOur next lap is `GO` unless the run fails.'
            '\n\nThe next was a 12" one.',
            "HOLD",
            None,
        ),
        # And a `>` blockquote is how the fork sets out its OWN pre-commit
        # (their round 21 lap 3), so it is not read as a quotation.
        (
            "> **Our next lap is `GO` unless the hardware session fails.**",
            "HOLD",
            None,
        ),
        # Absent from lap 5 on.
        ("We have nothing to promise.", "OPEN", "carries no pre-commit"),
        # Our reading: a lap that is itself GO has nothing left to promise, and
        # is exempt from BOTH halves, as the CHANGELOG says (R12, in 0.6.62).
        ("We have nothing to promise.", "GO", None),
        ("Our lap 15 is `GO` unless the rerun fails.", "GO", None),
    ],
)
def test_r6_refuses_a_missing_or_numbered_pre_commit(
    body: str, verdict: str, expect: str | None
) -> None:
    hs = _load()
    problems = hs.pre_commit_problems(
        _r6_lap(29, 5, body, verdict), "round-29-lap-05.md"
    )
    if expect is None:
        assert problems == [], problems
    else:
        assert len(problems) == 1 and expect in problems[0], problems


def _relabelled(relative: str, **fields: str) -> str:
    """A committed lap with some header fields rewritten, as if sent later."""
    text = (_REPO_ROOT / "docs" / "handshake" / relative).read_text(encoding="utf-8")
    for name, value in fields.items():
        text, n = re.subn(
            rf"(?m)^HANDSHAKE-{name}: .*$", f"HANDSHAKE-{name}: {value}", text
        )
        assert n == 1, (relative, name, n)
    return text


def test_r6_reads_the_record_s_recalled_pre_commits_as_recalls() -> None:
    """Review findings R12 and Q7, on the record rather than a paraphrase of it.
    The fork's round 21 lap 5 and our round 23 lap 4 each RECALL, in quotation
    marks, a pre-commit an earlier lap made in R6's form, and make none of their
    own. Sent in round 29 or later:

    * as `GO` laps, as they were sent, neither is refused: a `GO` lap has
      nothing left to promise;
    * as HOLD laps, each gets exactly one problem, "carries no pre-commit". Not
      the numbered-form refusal, which fired on both before R12 though the
      subject of "is GO unless" is "our next lap"; and not a pass, which is what
      R12's fix gave them, because the quotation stood in for a pre-commit of
      their own (Q7). A HOLD lap that recalls a promise is the lap after its X
      happened, and the one R6 most needs a fresh promise from.
    """
    hs = _load()
    for relative, lap in (
        ("inbound/round-21-lap-05.md", "5"),
        ("outbound/round-23-lap-04.md", "5"),
    ):
        go = _relabelled(relative, ROUND="29", LAP=lap, VERDICT="GO")
        assert hs.pre_commit_problems(go, relative) == [], relative
        hold = _relabelled(relative, ROUND="29", LAP=lap, VERDICT="HOLD")
        problems = hs.pre_commit_problems(hold, relative)
        assert len(problems) == 1, (relative, problems)
        assert "carries no pre-commit" in problems[0], (relative, problems)
        assert "names a lap NUMBER" not in problems[0], (relative, problems)
    # NON-TRIVIALITY, both halves: the recall is in each file, where the numbered
    # form's old reading (anything after "our lap N" up to "is GO unless") still
    # finds it, and where the pre-commit form finds it too until the quotations
    # are set aside. So each file is a real recall, and it is the quotation that
    # the presence half no longer counts.
    old = re.compile(
        r"\bour\s+lap\s+\d+\b[^.\n]{0,120}?\bis\s+[`*_]*GO[`*_]*\s+unless\b", re.I
    )
    for relative in ("inbound/round-21-lap-05.md", "outbound/round-23-lap-04.md"):
        body = hs._unfenced_body(
            (_REPO_ROOT / "docs" / "handshake" / relative).read_text(encoding="utf-8")
        )
        assert old.search(body), relative
        assert hs._PRE_COMMIT.search(body), relative
        assert not hs._PRE_COMMIT.search(hs._unquoted(body)), relative


#: Every lap of rounds 1-27 whose only prose pre-commit text is inside quotation
#: marks, so that setting quotations aside (Q7) takes away its pre-commit. Each
#: was read, and each is a RECALL of an earlier lap's promise, or of R6's own
#: form, not a promise of its own: round 8 lap 11 quotes its lap 9 (and restates
#: its own across a line break, which the pattern does not read either way);
#: round 21 lap 5 its lap 3; round 22 lap 5 R6's form; round 15 lap 7 its lap 6;
#: round 23 lap 4 its lap 2.
_QUOTED_ONLY_RECALLS: Final[frozenset[str]] = frozenset(
    {
        "inbound/round-08-lap-11.md",
        "inbound/round-21-lap-05.md",
        "inbound/round-22-lap-05.md",
        "outbound/round-15-lap-07.md",
        "outbound/round-23-lap-04.md",
    }
)

#: The newest round whose laps are all sent, so the population below is closed.
_Q7_CLOSED_TO_ROUND: Final[int] = 27


def test_setting_quotations_aside_changes_presence_only_for_the_known_recalls() -> None:
    """Q7's effect on the whole closed record, not a sample of it: across every
    lap of rounds 1-27, the laps whose pre-commit disappears once quotations are
    set aside are exactly the five recalls named above. So the change takes no
    lap's OWN pre-commit away, which a quotation rule that also took backticks,
    apostrophes or blockquotes would have done."""
    hs = _load()
    examined = 0
    lost: set[str] = set()
    for direction in ("inbound", "outbound"):
        for path in sorted(
            (_REPO_ROOT / "docs" / "handshake" / direction).glob("round-*.md")
        ):
            match = re.match(r"round-(\d+)", path.name)
            if match is None or int(match.group(1)) > _Q7_CLOSED_TO_ROUND:
                continue
            examined += 1
            body = hs._unfenced_body(path.read_text(encoding="utf-8", errors="replace"))
            if hs._PRE_COMMIT.search(body) and not hs._PRE_COMMIT.search(
                hs._unquoted(body)
            ):
                lost.add(f"{direction}/{path.name}")
    # A floor, so an emptied or moved record cannot pass by finding nothing.
    assert examined >= 150, examined
    assert lost == _QUOTED_ONLY_RECALLS, sorted(lost ^ _QUOTED_ONLY_RECALLS)


def test_r6_still_finds_every_numbered_pre_commit_in_the_record() -> None:
    """The other direction: narrowing the numbered form must not lose a real one.
    Every `our lap N is GO unless` the whole committed record holds, found by the
    pattern as it now stands. Each is a lap 1, which R6 does not bind, so the gate
    refuses none of them; the point is that the pattern still sees them. A floor,
    not an equality, so a later lap 1 that makes one does not fail it."""
    hs = _load()
    found: set[str] = set()
    for direction in ("inbound", "outbound"):
        for path in sorted(
            (_REPO_ROOT / "docs" / "handshake" / direction).glob("round-*.md")
        ):
            body = hs._unfenced_body(path.read_text(encoding="utf-8", errors="replace"))
            if hs._PRE_COMMIT_BY_NUMBER.search(body):
                found.add(f"{direction}/{path.name}")
    assert {
        "inbound/round-13-lap-01.md",
        "inbound/round-18-lap-01.md",
        "inbound/round-23-lap-01.md",
    } <= found, found


#: LSL's structured pre-commit (amendment A2), in the form `tests/
#: test_lap_language.py` uses for it. The cases below add to it by concatenation,
#: never by a call, so the population stays written out
#: (`tests/test_dynamic_sweeps_declare_a_floor.py`).
_A2_HEAD: Final[str] = "LSL: 3\n\nS2 WILL: Declare GO in our next lap.\n"
_A2_GO_UNLESS: Final[str] = "  verdict: GO\n  unless: the Full run fails\n"
#: The same WILL in LSL 1, which defines neither `verdict:` nor `unless:`, and
#: in LSL 2, which switches A2 on (review finding Q6).
_A2_HEAD_LSL1: Final[str] = "LSL: 1\n\nS2 WILL: Declare GO in our next lap.\n"
_A2_HEAD_LSL2: Final[str] = "LSL: 2\n\nS2 WILL: Declare GO in our next lap.\n"


@pytest.mark.parametrize(
    ("body", "expect"),
    [
        # R15 (a): the structured form, which lap_language.py accepts and holds
        # its author to, is a pre-commit here too.
        (_A2_HEAD + "  owner: us\n  when: our next lap\n" + _A2_GO_UNLESS, None),
        (_A2_HEAD_LSL2 + "  owner: us\n  when: our next lap\n" + _A2_GO_UNLESS, None),
        # Q6: ... but only where A2 is in force. LSL 1 refuses both fields, so
        # the same WILL in an LSL 1 lap is not a pre-commit, and the refusal
        # says why.
        (
            _A2_HEAD_LSL1 + "  owner: us\n  when: our next lap\n" + _A2_GO_UNLESS,
            "but this lap declares LSL 1, which does not define those fields",
        ),
        # ... and it names no lap NUMBER in its when:, or it is refused as one.
        (
            _A2_HEAD + "  owner: us\n  when: our lap 15\n" + _A2_GO_UNLESS,
            "S2 WILL's when: 'our lap 15'",
        ),
        # Not R6's form: a HOLD, no X named, or a promise the author cannot make.
        (
            _A2_HEAD + "  owner: us\n  when: our next lap\n  verdict: HOLD\n"
            "  unless: the Full run passes\n",
            "carries no pre-commit",
        ),
        (
            _A2_HEAD + "  owner: us\n  when: our next lap\n  verdict: GO\n",
            "carries no pre-commit",
        ),
        (
            _A2_HEAD + "  owner: them\n  when: our next lap\n" + _A2_GO_UNLESS,
            "carries no pre-commit",
        ),
        # Quoted in a fence, it is quoted, not stated.
        (
            "```\n"
            + _A2_HEAD
            + "  owner: us\n  when: our next lap\n"
            + _A2_GO_UNLESS
            + "```\n",
            "carries no pre-commit",
        ),
        # R15 (b): a dot that ends no sentence may stand in the subject...
        ("Our next lap after v0.6.62 ships is `GO` unless the run fails.", None),
        (
            "Our lap 15, after v0.6.62 ships, is `GO` unless the run fails.",
            "names a lap NUMBER",
        ),
        # ... and one that ends a sentence still stops it.
        ("That lap is late. It is `GO` unless the run fails.", "carries no pre-commit"),
    ],
)
def test_r6_reads_lsl_s_structured_pre_commit_and_a_dotted_subject(
    body: str, expect: str | None
) -> None:
    """Review finding R15: R6 read only a one-line prose sentence with no dot in
    its subject, so LSL's own pre-commit and "our next lap after v0.6.62 ships"
    were both refused as carrying none."""
    hs = _load()
    problems = hs.pre_commit_problems(
        _r6_lap(29, 5, body, "HOLD"), "round-29-lap-05.md"
    )
    if expect is None:
        assert problems == [], problems
    else:
        assert len(problems) == 1 and expect in problems[0], problems


#: Our round 28 laps 5 and 6's pre-commit, word for word, in the LSL 1 form they
#: are written in: an unquoted sentence, with LSL 1's own WILL fields and no
#: `verdict:` or `unless:`. Neither Q6 (the structured form counts only where A2
#: is in force) nor Q7 (a quotation does not count) may refuse it.
_OUR_ROUND_28_PRE_COMMIT: Final[str] = (
    "LSL: 1\n\n"
    "S46 WILL: Our lap after the Full run's bundle is committed to our tree is "
    "`GO` unless our reading of it finds a defect in 0.6.62 or `.17` that breaks "
    "the pin, or the run does not complete.\n"
    "  owner: us\n"
    "  when: once the Full run's bundle is committed to our tree\n"
)


@pytest.mark.parametrize("verdict", ["OPEN", "HOLD"])
def test_r6_passes_our_round_28_lsl_1_pre_commit_word_for_word(verdict: str) -> None:
    hs = _load()
    lap = _r6_lap(29, 5, _OUR_ROUND_28_PRE_COMMIT, verdict)
    assert hs.pre_commit_problems(lap, "round-29-lap-05.md") == []
    # NON-TRIVIALITY: it is the sentence that passes it, not a WILL counted in
    # fields (it has none of A2's, and LSL 1 is not A2's), and without the
    # sentence the same lap is refused.
    wills = hs._lsl_structured_wills(lap)
    assert wills.version == 1 and wills.counted == () and wills.found == ()
    bare = lap.replace("is `GO` unless", "is due, unless")
    assert bare != lap
    [problem] = hs.pre_commit_problems(bare, "round-29-lap-05.md")
    assert "carries no pre-commit" in problem


def test_r6_binds_from_lap_5_of_round_29_only() -> None:
    """The floor, pinned on both axes, so a later edit cannot quietly widen it
    over sent laps (a gate that refuses what was legal when sent rewrites the
    record) or narrow it to nothing."""
    hs = _load()
    bare = "Nothing to promise."
    assert hs.R6_GATE_FROM_ROUND == 29 and hs.R6_FROM_LAP == 5
    assert hs.pre_commit_problems(_r6_lap(28, 9, bare), "x") == []
    assert hs.pre_commit_problems(_r6_lap(29, 4, bare), "x") == []
    assert hs.pre_commit_problems(_r6_lap(29, 5, bare), "x") != []
    # A bad pre-commit QUOTED in a fence is quoted, not stated.
    fenced = "```\nOur lap 15 is `GO` unless X.\n```\nOur next lap is `GO` unless X."
    assert hs.pre_commit_problems(_r6_lap(29, 6, fenced), "x") == []


def test_r6_runs_on_both_directions_of_check(tmp_path: Path) -> None:
    """Wired into both checkers: a gate function with no caller is the failure
    `check_outbound_paths`'s own docstring records."""
    hs = _load()
    for directory in ("outbound", "inbound"):
        folder = tmp_path / directory
        folder.mkdir()
        path = folder / "round-29-lap-05.md"
        path.write_text(
            _r6_lap(29, 5, "Our lap 15 is `GO` unless X."), encoding="utf-8"
        )
        checker = (
            hs.check_outbound_paths if directory == "outbound" else hs.check_inbound
        )
        assert any("R6" in p for p in checker(path)), directory


def test_status_prints_what_each_verdict_rests_on_and_never_grades_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """ROUND-24 row: our gate read CLOSED on two GO verdicts while one of them
    rested on an unmet condition. `--status` now prints each side's stated basis
    beside the verdict, for every round not CLOSED and the newest CLOSED one, and
    the exit status is still decided from the verdict lines alone."""
    hs = _load()
    status = hs.round_status()
    lines = hs.verdict_source_lines(status)
    states = {
        int(m.group(1)): m.group(2)
        for ln in status
        if (m := re.match(r"^round-(\d+): .* -> ([A-Z-]+)", ln))
    }
    closed = sorted(n for n, s in states.items() if s == "CLOSED")
    shown = {int(ln.split()[1]) for ln in lines}
    expected = {n for n, s in states.items() if s != "CLOSED"} | set(closed[-1:])
    assert shown == expected, (shown, expected)
    # NON-TRIVIALITY: the record has a closed round older than the newest, which
    # must NOT be shown, and each shown round prints a line per side.
    assert len(closed) >= 2 and closed[-2] not in shown
    for num in expected:
        assert sum(1 for ln in lines if ln.startswith(f"round {num:2d} ")) == 2, num
    assert all("rests on:" in ln or "no lap yet" in ln for ln in lines)
    hs.main(["--status"])
    out = capsys.readouterr().out
    assert all(ln in out for ln in lines)


def test_a_long_verdict_source_is_cut_with_its_count(tmp_path: Path) -> None:
    """Bounded, and the elision says how much it dropped."""
    hs = _load()
    (tmp_path / "outbound").mkdir()
    (tmp_path / "inbound").mkdir()
    source = "x" * (hs.VERDICT_SOURCE_PRINT_CHARS + 37)
    (tmp_path / "outbound" / "round-40-lap-02.md").write_text(
        "HANDSHAKE-ROUND: 40\nHANDSHAKE-LAP: 2\nHANDSHAKE-VERDICT: OPEN\n"
        f"HANDSHAKE-VERDICT-SOURCE: {source}\n\n# lap\n",
        encoding="utf-8",
    )
    lines = hs.verdict_source_lines(["round-40: sent=yes -> OPEN"], tmp_path)
    assert len(lines) == 2 and lines[0].endswith("[... 37 more characters]"), lines
    assert lines[1] == "round 40 theirs, no lap yet, so nothing rests on it", lines


def test_a_round_one_side_has_not_answered_says_so_for_that_side(
    tmp_path: Path,
) -> None:
    """A round the peer opened and we have not answered printed only THEIR line, so
    "our lap says nothing" and "we have no lap" looked the same. Each side of each
    shown round now has a line, and the missing side's says it is missing (the
    state round 29 was in when their lap 1 was filed, 2026-09-28)."""
    hs = _load()
    (tmp_path / "outbound").mkdir()
    (tmp_path / "inbound").mkdir()
    (tmp_path / "inbound" / "round-41-lap-01.md").write_text(
        "HANDSHAKE-ROUND: 41\nHANDSHAKE-LAP: 1\nHANDSHAKE-VERDICT: OPEN\n"
        "HANDSHAKE-VERDICT-SOURCE: lap 1\n\n# lap\n",
        encoding="utf-8",
    )
    lines = hs.verdict_source_lines(["round-41: sent=NO -> OPEN"], tmp_path)
    assert lines == [
        "round 41 ours, no lap yet, so nothing rests on it",
        "round 41 theirs, lap 1 (NOT released), OPEN, rests on: lap 1",
    ], lines


def test_the_skeleton_states_the_maintainers_objective_in_their_words() -> None:
    """TASKS row G12: round 8 lap 10 §A says the objective is carried into every
    round after it, and rounds 20-24 carried it once. `--emit` states it, and each
    quoted sentence is checked against the file it quotes, not against a copy."""
    hs = _load()
    assert hs.LEAVING_BETA_OBJECTIVE in hs.emit_outbound(29)
    source = " ".join(
        (_REPO_ROOT / "docs/handshake/verified/round-08-lap-10.md")
        .read_text(encoding="utf-8")
        .replace(">", " ")
        .replace("*", " ")
        .split()
    )
    assert len(hs.LEAVING_BETA_WORDS) == 2
    for words in hs.LEAVING_BETA_WORDS:
        assert words in hs.LEAVING_BETA_OBJECTIVE
        assert " ".join(words.split()) in source, words


def test_status_names_the_blocker_that_holds_a_GO_GO_round_open(
    hs: ModuleType, tmp_path: Path
) -> None:
    """REGRESSION (round 30, 2026-10-06): `GO`/`GO -> OPEN`, with no reason.

    The fork's lap 15 declared GO at protocol 6 without
    HANDSHAKE-AGREED-CHANGES (row C44). `close_blockers` refused it, `both_go`
    went false, and `--status` printed the round OPEN with nothing saying why:
    `our_blockers` and `their_blockers` decided the state and were never shown.

    Driven on round 29's real closing pair (their lap 3, our lap 4, both GO),
    copied into a constructed record so the test does not depend on today's
    round. Unchanged, the pair closes and names no blocker; with the ledger
    struck from their lap, the round is OPEN and the line names that file and
    row C44, and ends in ")" so the gate never reads it as a round.
    """
    real = _REPO_ROOT / "docs" / "handshake"
    for name in ("outbound", "inbound", "verified"):
        (tmp_path / name).mkdir()
    theirs = (real / "inbound" / "round-29-lap-03.md").read_text(encoding="utf-8")
    ours = (real / "outbound" / "round-29-lap-04.md").read_text(encoding="utf-8")
    # The round's first two laps as well: a closing lap declares the digest of the laps
    # before it (rows C21 and C22), so a record without them does not close.
    for earlier in ("inbound/round-29-lap-01.md", "outbound/round-29-lap-02.md"):
        (tmp_path / earlier).write_bytes((real / earlier).read_bytes())
    (tmp_path / "outbound" / "round-29-lap-04.md").write_text(ours, encoding="utf-8")
    (tmp_path / "inbound" / "round-29-lap-03.md").write_text(theirs, encoding="utf-8")

    closed = hs.round_status(tmp_path, floor=29)
    head = next(ln for ln in closed if ln.startswith("round-29"))
    assert head.endswith("CLOSED"), closed
    assert not any(hs.BLOCKS_CLOSE_PREFIX in ln for ln in closed), closed

    struck = re.sub(r"^HANDSHAKE-AGREED-CHANGES:.*\n", "", theirs, flags=re.M)
    assert struck != theirs, "round 29 lap 3 no longer carries the ledger"
    (tmp_path / "inbound" / "round-29-lap-03.md").write_text(struck, encoding="utf-8")

    held = hs.round_status(tmp_path, floor=29)
    head = next(ln for ln in held if ln.startswith("round-29"))
    assert head.endswith("OPEN"), held
    named = [ln for ln in held if hs.BLOCKS_CLOSE_PREFIX in ln]
    assert len(named) == 1, held
    assert "inbound/round-29-lap-03.md" in named[0] and "row C44" in named[0]
    assert named[0].endswith(")") and not named[0].endswith("OPEN")


def test_an_lsl_term_set_counts_as_the_openers_close_condition(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Round 36 lap 1 fixed its close as `S18 TERM set:` without the phrase
    "close condition"; the statement is the condition (LSL A1). A lap with
    neither the phrase nor a TERM set still fails: the floor is not lowered."""
    stated = tmp_path / "stated.md"
    stated.write_text("## The close\n\nS18 TERM set: the Full run, filed and read.\n")
    bare = tmp_path / "bare.md"
    bare.write_text("## The close\n\nS18 NOTE: the Full run, filed and read.\n")
    assert hs.check_opener(stated) == []
    assert any("Close conditions" in p for p in hs.check_opener(bare))


# --- The shared-file versions a lap declares (TASKS R382, R387) ---------------
#
# The fork's round 46 lap 3 S13 and S14 found that no gate read the number a lap
# declares for `seam-rules.md` and `OWNERSHIP.md`, and R382 held it to the file's
# own. Our round 46 lap 4 S13 showed that rule would have refused our round 45
# laps 8, 10 and 12, which declared 10 under protocol 12 while our file said 11;
# the fork's lap 5 S5 agreed and changed their gate (`cyanrip@97f59878`). R387: the
# number is the one the lap's declared protocol names, read from that protocol's
# "The versions vN names" sentence as the fork's gate reads it.

_OUTBOUND_DIR: Final[Path] = _REPO_ROOT / "docs" / "handshake" / "outbound"
_INBOUND_DIR: Final[Path] = _REPO_ROOT / "docs" / "handshake" / "inbound"


def _versioned_lap(
    folder: Path,
    lap: int,
    versions: str,
    *,
    sender: str = "platterpus",
    protocol: int = 13,
) -> Path:
    """A round 46 lap declaring ``protocol`` and carrying ``versions`` as written."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"round-46-lap-{lap:02d}.md"
    path.write_text(
        f"HANDSHAKE-PROTOCOL: {protocol}\nHANDSHAKE-ROUND: 46\nHANDSHAKE-LAP: {lap}\n"
        f"HANDSHAKE-FROM: {sender}\nHANDSHAKE-VERDICT: OPEN\n\n{versions}\nLSL: 4\n",
        encoding="utf-8",
    )
    return path


def _versions(problems: list[str]) -> list[str]:
    """The problems R382 and R387 raise, and no other rule's."""
    return [p for p in problems if "R382" in p or "R387" in p]


@pytest.mark.parametrize(
    ("protocol", "seam_rules", "ownership", "line"),
    [
        (10, 9, 4, 1903),
        (11, 10, 4, 1974),
        (12, 10, 4, 2086),
        (13, 11, 5, 2130),
        (14, 12, 5, 2173),
        (15, 13, 5, 2218),
    ],
    ids=["v10", "v11", "v12", "v13", "v14", "v15"],
)
def test_each_protocol_sentence_is_read_for_the_versions_it_names(
    hs: ModuleType, protocol: int, seam_rules: int, ownership: int, line: int
) -> None:
    """The six sentences in our protocol file, each read for its two numbers and
    the line that says them; the line is read independently and says the same."""
    named = {v.field: v for v in hs.protocol_named_versions(protocol)}
    assert {field: v.version for field, v in named.items()} == {
        "SEAM-RULES-VERSION": seam_rules,
        "OWNERSHIP-VERSION": ownership,
    }
    assert {v.line for v in named.values()} == {line}
    text = hs.PROTOCOL_SPEC.read_text(encoding="utf-8").splitlines()[line - 1]
    assert text.startswith(f"**The versions v{protocol} names**: "), text
    assert f"`seam-rules.md` v{seam_rules}" in text, text


@pytest.mark.parametrize("protocol", [1, 9, 16])
def test_a_protocol_naming_no_versions_names_none(
    hs: ModuleType, protocol: int
) -> None:
    """Before v10 no section says which versions it names, and v16 is not in our
    file: each field is named by nothing, at no line."""
    named = hs.protocol_named_versions(protocol)
    assert [(v.version, v.line) for v in named] == [(None, 0), (None, 0)]


def test_each_sentence_is_read_within_its_own_paragraph(hs: ModuleType) -> None:
    """The fork's window is the 400 characters after the colon, which could reach
    past a short sentence into the next section's. For every sentence in our file,
    it occurs once and its paragraph alone gives the same two numbers, so neither
    gate reads a neighbour's today; a protocol step that changes that fails here."""
    text = hs.PROTOCOL_SPEC.read_text(encoding="utf-8")
    sentences = list(hs._PROTOCOL_NAMES.finditer(text))
    numbers = [m.group(1) for m in sentences]
    assert numbers == ["10", "11", "12", "13", "14", "15"], numbers  # floor and order
    for match in sentences:
        paragraph = text[match.start() :].split("\n\n", 1)[0]
        own = {
            f"{m.group(1)}.md": int(m.group(2))
            for m in hs._NAMED_FILE.finditer(paragraph)
        }
        read = {
            Path(v.path).name: v.version
            for v in hs.protocol_named_versions(int(match.group(1)))
        }
        assert own == read, (match.group(1), own, read)


def test_the_version_patterns_name_exactly_the_shared_files(hs: ModuleType) -> None:
    """The patterns are literals, so the regex sweep can time them; this holds the
    names they spell to the list of shared files they are read for."""
    fields = {field for field, _path in hs.SHARED_VERSION_FILES}
    stems = {Path(path).stem for _field, path in hs.SHARED_VERSION_FILES}
    assert len(fields) == len(stems) == 2, (fields, stems)
    in_lap = re.search(r"\(([A-Z|-]+)\)", hs._VERSION_IN_LAP.pattern)
    assert in_lap is not None and set(in_lap.group(1).split("|")) == fields
    in_protocol = re.search(r"\(([A-Za-z|-]+)\)", hs._NAMED_FILE.pattern)
    assert in_protocol is not None and set(in_protocol.group(1).split("|")) == stems


def test_emit_writes_the_versions_its_declared_protocol_names(
    hs: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--emit` declares what the reader returns for the protocol its header
    declares (13 → 11 and 5 today), and the skeleton's S3 cites that sentence."""
    real = hs.emit_outbound(99)
    declared = re.search(r"(?m)^HANDSHAKE-PROTOCOL: (\d+)$", real)
    assert declared is not None
    protocol = int(declared.group(1))
    for v in hs.protocol_named_versions(protocol):
        assert f"\n{v.field}: {v.version}\n" in real, v
        assert f":docs/handshake-protocol.md:{v.line}\n" in real, v
    if protocol == 13:
        assert "\nSEAM-RULES-VERSION: 11\nOWNERSHIP-VERSION: 5\n" in real

    asked: list[int] = []

    def moved(protocol: int, spec: Path = hs.PROTOCOL_SPEC) -> tuple[object, ...]:
        asked.append(protocol)
        return (
            hs.NamedVersion("SEAM-RULES-VERSION", "docs/seam-rules.md", 12, 7),
            hs.NamedVersion("OWNERSHIP-VERSION", "docs/OWNERSHIP.md", 6, 7),
        )

    monkeypatch.setattr(hs, "protocol_named_versions", moved)
    skeleton = hs.emit_outbound(99)
    assert asked == [protocol], asked  # the header's protocol, read once
    assert "\nSEAM-RULES-VERSION: 12\nOWNERSHIP-VERSION: 6\n" in skeleton
    assert "`seam-rules.md` v12 and `OWNERSHIP.md` v6" in skeleton
    assert ":docs/handshake-protocol.md:7\n" in skeleton


@pytest.mark.parametrize(
    ("protocol", "versions", "expect"),
    [
        (13, "SEAM-RULES-VERSION: 11\nOWNERSHIP-VERSION: 5\n", []),
        (12, "SEAM-RULES-VERSION: 10\nOWNERSHIP-VERSION: 4\n", []),
        (
            13,
            "SEAM-RULES-VERSION: 10\nOWNERSHIP-VERSION: 4\n",
            [
                "SEAM-RULES-VERSION: 10, and protocol 13, which it declares, "
                "names `seam-rules.md` v11",
                "OWNERSHIP-VERSION: 4, and protocol 13, which it declares, "
                "names `OWNERSHIP.md` v5",
            ],
        ),
        (
            12,
            "SEAM-RULES-VERSION: 11\nOWNERSHIP-VERSION: 5\n",
            ["SEAM-RULES-VERSION: 11, and protocol 12", "OWNERSHIP-VERSION: 5, and"],
        ),
        (13, "SEAM-RULES-VERSION: 011\nOWNERSHIP-VERSION: 5\n", ["VERSION: 011, and"]),
        (
            9,
            "SEAM-RULES-VERSION: 8\nOWNERSHIP-VERSION: 3\n",
            ["SEAM-RULES-VERSION: 8 under protocol 9", "OWNERSHIP-VERSION: 3 under"],
        ),
        (13, "OWNERSHIP-VERSION: 5\n", ["SEAM-RULES-VERSION 0 time(s)"]),
        (
            13,
            "SEAM-RULES-VERSION: 11\nSEAM-RULES-VERSION: 11\nOWNERSHIP-VERSION: 5\n",
            ["SEAM-RULES-VERSION 2 time(s)"],
        ),
        (
            13,
            "```\nSEAM-RULES-VERSION: 11\n```\nOWNERSHIP-VERSION: 5\n",
            ["SEAM-RULES-VERSION 0 time(s)"],
        ),
    ],
    ids=[
        "v13s-own",
        "v12s-own",
        "v12s-under-13",
        "v13s-under-12",
        "leading-zero",
        "v9-not-determined",
        "absent",
        "twice",
        "only-quoted",
    ],
)
def test_a_lap_of_ours_declares_the_versions_its_protocol_names(
    hs: ModuleType, tmp_path: Path, protocol: int, versions: str, expect: list[str]
) -> None:
    """Through `--check`'s own routing, so the wiring is what is tested. A lap
    declaring 12 is checked against v12's numbers whatever our files say now, and
    one declaring 9 is not determined: never passed."""
    path = _versioned_lap(tmp_path / "outbound", 4, versions, protocol=protocol)
    found = _versions(hs.check_outbound_paths(path))
    assert len(found) == len(expect), found
    for problem, wanted in zip(found, expect, strict=True):
        assert wanted in problem, (wanted, problem)
    if protocol == 9:
        assert all("not determined" in p and "never passed" in p for p in found)


def test_the_forks_case_our_round_45_laps_pass(hs: ModuleType) -> None:
    """Our lap 4 S13, the fork's lap 5 S7: our round 45 laps 8, 10 and 12 declared
    protocol 12 with 10 and 4, which v12 names, while our files said 11 and 5. Read
    with the floor lowered, so the rule passes them and not the floor."""
    for name in ("round-45-lap-08.md", "round-45-lap-10.md", "round-45-lap-12.md"):
        path = _OUTBOUND_DIR / name
        text = path.read_text(encoding="utf-8")
        assert "\nSEAM-RULES-VERSION: 10\n" in text, name  # floor: what it declares
        assert hs.declared_protocol(text) == 12, name
        assert hs.shared_version_problems(path, ours=True, floor=(0, 0)) == [], name


def test_announce_refuses_a_lap_naming_versions_its_protocol_does_not(
    hs: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _versioned_lap(
        tmp_path / "outbound",
        4,
        "SEAM-RULES-VERSION: 10\nOWNERSHIP-VERSION: 5\n"
        "HANDSHAKE-READY-TO-READ: no — not announced\n",
    )
    before = path.read_bytes()
    assert hs.announce_lap(path) == 2
    assert path.read_bytes() == before
    assert "SEAM-RULES-VERSION: 10, and protocol 13" in capsys.readouterr().err


def test_laps_before_the_floor_are_records_and_not_held_to_the_number(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The gate starts where the fork's does; a wrong number before it is a record."""
    wrong = "SEAM-RULES-VERSION: 10\nOWNERSHIP-VERSION: 4\n"
    assert hs.SHARED_VERSIONS_FROM == (46, 3)
    ours = _versioned_lap(tmp_path / "outbound", 2, wrong)
    theirs = _versioned_lap(tmp_path / "inbound", 1, wrong, sender="cyanrip-fork")
    assert _versions(hs.check_outbound_paths(ours)) == []
    assert _versions(hs.check_inbound(theirs)) == []


def test_a_lap_of_theirs_naming_another_version_is_reported(
    hs: ModuleType, tmp_path: Path
) -> None:
    """Reported, never excused as a version step (their lap 3 S13)."""
    right = _versioned_lap(
        tmp_path / "ok" / "inbound",
        3,
        "SEAM-RULES-VERSION: 11\nOWNERSHIP-VERSION: 5\n",
        sender="cyanrip-fork",
    )
    assert _versions(hs.check_inbound(right)) == []
    behind = _versioned_lap(
        tmp_path / "behind" / "inbound",
        3,
        "SEAM-RULES-VERSION: 11\nOWNERSHIP-VERSION: 4\n",
        sender="cyanrip-fork",
    )
    found = _versions(hs.check_inbound(behind))
    assert len(found) == 1 and "never excused as a version step" in found[0], found


def _laps_declaring_versions() -> list[tuple[str, Path]]:
    """Every lap of either side with a version line, as (folder, path)."""
    found = []
    for folder in (_OUTBOUND_DIR, _INBOUND_DIR):
        for path in sorted(folder.glob("round-*.md")):
            if re.search(
                r"(?m)^(SEAM-RULES|OWNERSHIP)-VERSION:", path.read_text("utf-8")
            ):
                found.append((folder.name, path))
    return found


def test_every_lap_of_both_sides_reads_by_the_rule_or_is_a_named_record(
    hs: ModuleType,
) -> None:
    """Every lap either side sent with a version line, read by the gate's own call
    with the floor lowered. A lap whose protocol names versions (v10 on) passes,
    or is named in `VERSION_REFUSED_RECORDS` and still refused; a lap whose
    protocol names none is reported not determined, never passed."""
    laps = _laps_declaring_versions()
    named_population = 0
    refused: dict[str, list[str]] = {}
    for folder, path in laps:
        problems = hs.shared_version_problems(
            path, ours=folder == "outbound", floor=(0, 0)
        )
        protocol = hs.declared_protocol(path.read_text(encoding="utf-8"))
        names = protocol is not None and all(
            v.version is not None for v in hs.protocol_named_versions(protocol)
        )
        if names:
            named_population += 1
            if problems:
                refused[f"{folder}/{path.name}"] = problems
        else:
            assert any("not determined" in p for p in problems), (path, problems)
            assert not any("which it declares, names" in p for p in problems), path
    # Floors, so a broken glob cannot pass by finding nothing: 269 laps carried a
    # version line on 2026-12-17, 37 of them (round 42 lap 3 to round 46 lap 4)
    # under a protocol naming versions.
    assert len(laps) >= 269 and named_population >= 37, (len(laps), named_population)
    assert set(refused) == set(hs.VERSION_REFUSED_RECORDS), refused
    for name, why in hs.VERSION_REFUSED_RECORDS.items():
        folder, _, file = name.partition("/")
        directory = _OUTBOUND_DIR if folder == "outbound" else _INBOUND_DIR
        assert hs._gate_place(directory / file) < hs.SHARED_VERSIONS_FROM, name
        assert why.strip(), name


def test_a_go_whose_header_names_another_pin_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Round 46 lap 12 went out GO on `.39` with `HANDSHAKE-PIN: 6366c07`, `.38`,
    in its header (TASKS R412). A sent lap is never edited, so the refusal is at
    the release, on that lap's own header, held back to `no`."""
    hs = _load()
    monkeypatch.setattr(hs, "_fork_pin", lambda: "b01dfff")
    sent = _REPO_ROOT / "docs" / "handshake" / "outbound" / "round-46-lap-12.md"
    held = re.sub(
        r"^HANDSHAKE-READY-TO-READ:.*$",
        "HANDSHAKE-READY-TO-READ: no",
        sent.read_text(encoding="utf-8"),
        flags=re.MULTILINE,
    )
    lap = tmp_path / "outbound" / "round-46-lap-12.md"
    lap.parent.mkdir()
    lap.write_text(held, encoding="utf-8")
    assert hs.announce_lap(lap) == 2
    said = capsys.readouterr().err
    assert "HANDSHAKE-PIN is 6366c07" in said and "b01dfff" in said, said
    assert "HANDSHAKE-READY-TO-READ: no" in lap.read_text(encoding="utf-8")


def test_the_closing_pin_is_judged_only_on_a_go() -> None:
    """The pure half: OPEN approves nothing; a GO naming its build, short or full,
    passes; a GO naming none is refused."""
    problem = _load().closing_pin_problem
    assert problem("HANDSHAKE-VERDICT: OPEN\nHANDSHAKE-PIN: 6366c07\n", "b01dfff") == ""
    go = "HANDSHAKE-VERDICT: GO\n"
    assert problem(go + "HANDSHAKE-PIN: b01dfff\n", "b01dfff") == ""
    full = "HANDSHAKE-PIN: b01dfff08ce5bf0125e95cab548e68e723e34c6c\n"
    assert problem(go + full, "b01dfff") == ""
    assert "6366c07" in problem(go + "HANDSHAKE-PIN: 6366c07\n", "b01dfff")
    assert "declares no HANDSHAKE-PIN" in problem(go, "b01dfff")


def _copy_round(root: Path, number: int) -> None:
    """Copy every filed lap of one round into a constructed record."""
    real = _REPO_ROOT / "docs" / "handshake"
    for side in ("outbound", "inbound", "verified"):
        (root / side).mkdir()
        for lap in (real / side).glob(f"round-{number}-lap-*.md"):
            (root / side / lap.name).write_bytes(lap.read_bytes())


def test_two_gos_on_two_builds_do_not_close_a_round(
    hs: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REGRESSION (round 46, 2026-12-23; TASKS R422, their round 47 lap 3 S5).

    Our lap 12's `GO` named `6366c07` in its header and the fork's lap 13's named
    `b01dfff`, and both gates read the round closed. Driven on those two real laps.
    Under the rule the round is OPEN and the line names both builds and both files.
    Before it takes effect, round 46 stays closed: a sent lap is never edited.
    """
    _copy_round(tmp_path, 46)
    before = hs.round_status(tmp_path, floor=46)
    assert next(ln for ln in before if ln.startswith("round-46:")).endswith("CLOSED")

    monkeypatch.setattr(hs, "PINS_AGREE_FROM_ROUND", 46)
    after = hs.round_status(tmp_path, floor=46)
    assert next(ln for ln in after if ln.startswith("round-46:")).endswith("OPEN")
    named = [ln for ln in after if hs.BLOCKS_CLOSE_PREFIX in ln]
    assert len(named) == 1, after
    for part in ("6366c07", "b01dfff", "round-46-lap-12.md", "round-46-lap-13.md"):
        assert part in named[0], named
    assert hs.main(["--status", "--handshake-dir", str(tmp_path)]) == 1


def test_two_closing_pins_are_compared_as_hashes_and_fail_closed(
    hs: ModuleType, tmp_path: Path
) -> None:
    """The pure half: a short and a full hash of one build agree; two builds, an
    absent pin, a doubled one and one that is no hash each refuse, naming the lap."""
    full = "9559c6fd15f1206bf99830568ed4a35cdf476d5d"
    ours, theirs = tmp_path / "round-47-lap-04.md", tmp_path / "round-47-lap-05.md"

    def problem(our_pin: str, their_header: str, number: int = 47) -> str:
        ours.write_text(f"HANDSHAKE-PIN: {our_pin}\n", encoding="utf-8")
        theirs.write_text(their_header, encoding="utf-8")
        return str(hs.two_builds_problem(ours, theirs, number))

    assert problem("9559c6f", f"HANDSHAKE-PIN: {full}\n") == ""
    assert problem(full, "HANDSHAKE-PIN: `9559c6f`\n") == ""
    other = problem("9559c6f", "HANDSHAKE-PIN: b01dfff\n")
    assert "9559c6f" in other and "b01dfff" in other
    assert problem("9559c6f", "HANDSHAKE-PIN: b01dfff\n", 46) == ""
    for header in (
        "HANDSHAKE-VERDICT: GO\n",
        "HANDSHAKE-PIN: 9559c6f\nHANDSHAKE-PIN: b01dfff\n",
        "HANDSHAKE-PIN: the build under test\n",
    ):
        assert "round-47-lap-05.md declares no one" in problem("9559c6f", header)


def test_round_46_is_the_only_closed_round_that_named_two_builds(
    hs: ModuleType,
) -> None:
    """Why the rule starts at 47: of rounds 8 to 46, each closed on two `GO`s, one
    names two builds. The fork counted the same 39 and the same one from its side."""
    real = _REPO_ROOT / "docs" / "handshake"
    differ: list[int] = []
    for number in range(8, 47):
        ours = sorted(
            hs._round_files(real / "outbound", number)
            + hs._round_files(real / "verified", number),
            key=hs.sort_key,
        )
        theirs = hs._round_files(real / "inbound", number)
        assert ours and theirs, f"round {number} has no closing pair to compare"
        pins = [
            hs.wire_fields(lap.read_text(encoding="utf-8"))["HANDSHAKE-PIN"][:7]
            for lap in (ours[-1], theirs[-1])
        ]
        if pins[0].strip("`") != pins[1].strip("`"):
            differ.append(number)
    assert differ == [46]
    assert max(differ) + 1 == hs.PINS_AGREE_FROM_ROUND
