"""TASKS R388: the Full run asks for discs by what they are, in any order.

The owner, 2026-12-19: *"other users will not have the exact same disks as me ...
give generic names and ask for '2 disks in a set, in a row', '1 disk that was
burned if you have it' (a CD-R) ... do not ask for specific disk, as not all people have
that"*. The catalogue, the classifier, the ledger (one disc fills every need it
meets; no need filled twice; a set is two discs in a row) and the ``if-disc``
grammar, all pure.
"""

from __future__ import annotations

import re

from hypothesis import given
from hypothesis import strategies as st

from platterpus.parsers.rip_log import (
    RECORDABLE_CDR,
    RECORDABLE_CDROM,
    RECORDABLE_CDRW,
    RECORDABLE_UNKNOWN,
)
from platterpus.uiscript import disc_gates, disc_ledger, disc_roles
from platterpus.uiscript.disc_ledger import (
    DECLINED,
    FILLED,
    OPEN,
    NeedLedger,
    render_summary,
)
from platterpus.uiscript.disc_roles import (
    MB_KNOWN,
    MB_NOT_DETERMINED,
    MB_UNKNOWN,
    MEASURED,
    NEED_CDR,
    NEED_DAMAGED,
    NEED_SET,
    NEED_START,
    NEED_UNKNOWN,
    NEEDS,
    NOT_DETERMINED,
    OFFERED,
    RECOGNISED,
    DiscFacts,
)

#: A CD-R of one's own recordings: a disc ID no rig knows (28 characters).
OWN = "ownRecordingsCdr00000000000-"
POLICE = disc_roles.RIG_START_DISC
DAMAGED = disc_roles.RIG_DAMAGED_DISC


def _known(disc: str, tracks: int = 14, title: str = "Album") -> DiscFacts:
    return DiscFacts(disc, tracks, MB_KNOWN, "rel1", title)


def _set_disc(disc: str, number: int, release: str = "set1") -> DiscFacts:
    return DiscFacts(disc, 16, MB_KNOWN, release, "Roots", number, 4)


# --- The catalogue: generic words, one required need ---------------------------

#: Words that name the owner's own discs. A person is never asked for them.
_OWNERS: tuple[str, ...] = ("reference", "police", "roots music", "every breath")


def test_every_need_is_said_in_generic_words_with_its_why_and_test() -> None:
    assert [n.key for n in NEEDS] == [
        NEED_START,
        NEED_UNKNOWN,
        NEED_CDR,
        NEED_DAMAGED,
        NEED_SET,
    ]
    assert [n.key for n in NEEDS if n.required] == [NEED_START]
    for need in NEEDS:
        for words in (need.name, need.request, need.why, need.test):
            assert words.strip(), need.key
            assert not any(owner in words.lower() for owner in _OWNERS), words
    asked = disc_ledger.still_wanted(disc_roles.LOOP_NEEDS)
    short = disc_ledger.short_wanted(disc_roles.LOOP_NEEDS)
    for words in (asked, short):
        assert not any(owner in words.lower() for owner in _OWNERS), words
    # The owner's own words, in the run's: two discs of a set in a row, a CD-R
    # disc if you have one, and how to say a disc is damaged.
    assert "one after the other" in short and "CD-R you burned" in short
    assert "if you have one" in asked and "This disc is damaged" in asked


# --- The facts: tri-state, and how each is known -------------------------------


def test_a_cd_r_is_measured_from_the_drive_and_never_guessed() -> None:
    assert disc_roles.cdr_fact(RECORDABLE_CDR).value is True
    assert disc_roles.cdr_fact(RECORDABLE_CDRW).value is True
    pressed = disc_roles.cdr_fact(RECORDABLE_CDROM)
    assert (pressed.value, pressed.how) == (False, MEASURED)
    for unknown in ("", RECORDABLE_UNKNOWN, "unrecognised"):
        fact = disc_roles.cdr_fact(unknown)
        assert (fact.value, fact.how) == (None, NOT_DETERMINED), unknown


def test_damaged_is_recognised_or_offered_never_measured() -> None:
    rig = disc_roles.damaged_fact(DAMAGED, offered=False)
    assert (rig.value, rig.how) == (True, RECOGNISED)
    offered = disc_roles.damaged_fact(OWN, offered=True)
    assert (offered.value, offered.how) == (True, OFFERED)
    nobody = disc_roles.damaged_fact(OWN, offered=False)
    assert (nobody.value, nobody.how) == (None, NOT_DETERMINED), (
        "a disc nobody marked is not 'measured undamaged'"
    )
    assert all(f.how != MEASURED for f in (rig, offered, nobody)), (
        "damage is never measured here"
    )


def test_the_probe_s_recordable_line_is_read_by_the_one_parser() -> None:
    probe = "Recordable:     yes, CD-R (drive's current profile)\n"
    assert disc_roles.recordable_from_probe(probe) == RECORDABLE_CDR
    pressed = "Recordable:     no, CD-ROM (drive's current profile)\n"
    assert disc_roles.recordable_from_probe(pressed) == RECORDABLE_CDROM
    assert disc_roles.recordable_from_probe("no such line\n") == ""
    assert disc_roles.recordable_from_probe("") == ""


@given(st.text(max_size=400))
def test_reading_a_probe_never_raises(text: str) -> None:
    assert isinstance(disc_roles.recordable_from_probe(text), str)


def test_the_start_disc_needs_musicbrainz_and_five_tracks() -> None:
    assert disc_roles.meets(NEED_START, _known(POLICE))[0]
    assert not disc_roles.meets(NEED_START, _known(OWN, tracks=4))[0]
    unknown = DiscFacts(OWN, 14, MB_UNKNOWN)
    assert not disc_roles.meets(NEED_START, unknown)[0]
    silent = DiscFacts(OWN, 14, MB_NOT_DETERMINED)
    assert not disc_roles.meets(NEED_START, silent)[0]


# --- The ledger: any order, one disc fills every need it meets ------------------


def test_one_disc_fills_every_need_it_meets() -> None:
    """The owner's decision 2: a CD-R of one's own recordings is both."""
    ledger = NeedLedger()
    own = DiscFacts(OWN, 16, MB_UNKNOWN, recordable=RECORDABLE_CDR)
    entry = ledger.assign("disc1", own)
    assert entry.fills == (NEED_UNKNOWN, NEED_CDR)
    assert ledger.needs[NEED_UNKNOWN].state == FILLED
    assert ledger.needs[NEED_CDR].by == ("disc1",)
    assert ledger.open_needs() == (NEED_DAMAGED, NEED_SET)


def test_no_need_is_filled_twice_so_its_part_runs_once() -> None:
    ledger = NeedLedger()
    ledger.assign("disc1", DiscFacts(OWN, 16, MB_UNKNOWN))
    second = ledger.assign("disc2", DiscFacts("x" * 27 + "-", 12, MB_UNKNOWN))
    assert second.fills == (), "the unknown need was filled by disc 1"
    assert ledger.needs[NEED_UNKNOWN].by == ("disc1",)


def test_the_rig_s_damaged_disc_fills_damaged_and_an_offered_one_does_too() -> None:
    ledger = NeedLedger()
    assert NEED_DAMAGED in ledger.assign("disc1", _set_disc(DAMAGED, 1)).fills
    other = NeedLedger()
    marked = DiscFacts(OWN, 12, MB_KNOWN, "r", "T", offered_damaged=True)
    assert other.assign("disc1", marked).fills == (NEED_DAMAGED,)
    unmarked = NeedLedger()
    assert NEED_DAMAGED not in unmarked.assign("disc1", _known(OWN)).fills


def test_a_set_is_two_discs_of_one_release_one_straight_after_the_other() -> None:
    """The owner's decision 4: '2 disks in a set, in a row'."""
    ledger = NeedLedger()
    first = ledger.assign("disc1", _set_disc("a" * 27 + "-", 1))
    assert NEED_SET in first.fills and ledger.needs[NEED_SET].state == OPEN
    second = ledger.assign("disc2", _set_disc("b" * 27 + "-", 2))
    assert NEED_SET in second.fills
    assert ledger.needs[NEED_SET].state == FILLED
    assert ledger.needs[NEED_SET].by == ("disc1", "disc2")


def test_a_disc_in_between_another_release_or_the_same_disc_is_no_pair() -> None:
    between = NeedLedger()
    between.assign("disc1", _set_disc("a" * 27 + "-", 1))
    between.assign("disc2", _known("c" * 27 + "-"))  # one disc, no set
    between.assign("disc3", _set_disc("b" * 27 + "-", 2))
    assert between.needs[NEED_SET].state == OPEN, "not one after the other"
    assert between.set_waiting == "disc3", "the third disc waits for its partner"
    other = NeedLedger()
    other.assign("disc1", _set_disc("a" * 27 + "-", 1, "set1"))
    other.assign("disc2", _set_disc("b" * 27 + "-", 2, "set2"))
    assert other.needs[NEED_SET].state == OPEN, "two releases are not one set"
    same = NeedLedger()
    same.assign("disc1", _set_disc("a" * 27 + "-", 1))
    same.assign("disc2", _set_disc("b" * 27 + "-", 1))
    assert same.needs[NEED_SET].state == OPEN, "the same disc number twice"


def test_ending_declines_the_optional_needs_and_never_the_required_one() -> None:
    ledger = NeedLedger()
    ledger.assign("disc1", _set_disc("a" * 27 + "-", 1))
    declined = ledger.decline_open("the tray was closed with no disc in it")
    assert declined == [NEED_UNKNOWN, NEED_CDR, NEED_DAMAGED, NEED_SET]
    assert all(ledger.needs[k].state == DECLINED for k in declined)
    assert "no other disc of that set" in ledger.needs[NEED_SET].why
    assert ledger.required_open() == (NEED_START,), "the start disc never declined"
    ok, _why = ledger.register_start(_known(POLICE))
    assert ok and ledger.required_open() == ()


def test_the_summary_says_which_disc_filled_what_and_what_ran_on_each() -> None:
    ledger = NeedLedger()
    ledger.register_start(_known(POLICE, title="Album"))
    ledger.assign("disc1", DiscFacts(OWN, 16, MB_UNKNOWN, recordable=RECORDABLE_CDR))
    ledger.note_part("disc1", NEED_UNKNOWN, "Z11", ran=True)
    ledger.note_part("disc1", NEED_DAMAGED, "Z2", ran=False)
    ledger.decline_open("the tray was closed with no disc in it")
    text = "\n".join(render_summary(ledger.as_dict()))
    assert "the disc you started with: Album, disc ID " + POLICE in text
    assert "disc 1: a disc MusicBrainz does not know" in text
    assert "CD-R: the drive's profile says CD-R (measured)" in text
    assert "ran: the unknown-album rips (Z11)" in text
    assert "declined: the damaged-disc reads (Z2)" in text
    assert "✓ a CD-R you burned: filled by disc 1" in text
    assert "ⓘ a scratched or damaged disc: declined, not failed" in text
    assert "the tray was closed with no disc in it" in text


_JUNK = st.recursive(
    st.none() | st.text(max_size=20) | st.integers(),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(st.text(max_size=10), inner, max_size=4)
    ),
    max_leaves=20,
)


@given(_JUNK)
def test_rendering_any_stored_summary_never_raises(data: object) -> None:
    """The summary reads a dict back out of a report, so it takes any shape."""
    lines = render_summary({"discs": data, "needs": data})
    assert isinstance(lines, list)


# --- if-disc: the gate's grammar and its decision -------------------------------


def test_the_gate_reads_its_three_forms_and_keeps_the_reason() -> None:
    gate, problem = disc_gates.parse_gate(["fills", "damaged", "a", "reason"])
    assert gate is not None and not problem
    assert (gate.form, gate.need, gate.reason, gate.part) == (
        "fills",
        NEED_DAMAGED,
        "a reason",
        NEED_DAMAGED,
    )
    gate, _ = disc_gates.parse_gate(["is", f"{POLICE},{DAMAGED}"])
    assert gate is not None and gate.disc_ids == (POLICE, DAMAGED)
    assert gate.part == "rig"
    gate, _ = disc_gates.parse_gate(["not", DAMAGED, "its", "own", "N3"])
    assert gate is not None and gate.reason == "its own N3"


def test_the_gate_refuses_a_mistyped_disc_id_or_need_at_its_own_line() -> None:
    for bad in (
        [],
        ["fills"],
        ["fills", "start"],  # the start disc is not asked for in the loop
        ["fills", "reference"],
        ["is", "pNtImOkd"],  # a prefix is not an ID: it would decline everything
        ["is", POLICE + "x"],
        ["maybe", POLICE],
        ["is", ",".join([POLICE] * (disc_gates.MAX_DISC_IDS + 1))],
    ):
        gate, problem = disc_gates.parse_gate(bad)
        assert gate is None and problem, bad


def test_the_gate_decides_from_the_disc_in_the_drive() -> None:
    rig = disc_gates.Gate("is", disc_ids=(POLICE,))
    assert disc_gates.decide(rig, POLICE, False)[0]
    runs, said = disc_gates.decide(rig, OWN, False)
    assert not runs and "this rig's own start disc" in said
    assert not disc_gates.decide(rig, "", False)[0], "no disc is never the rig's"
    other = disc_gates.Gate("not", disc_ids=(DAMAGED,))
    assert disc_gates.decide(other, OWN, False)[0]
    assert not disc_gates.decide(other, DAMAGED, False)[0]
    need = disc_gates.Gate("fills", need=NEED_UNKNOWN)
    assert disc_gates.decide(need, OWN, True)[0]
    assert not disc_gates.decide(need, OWN, False)[0]


@given(st.lists(st.text(max_size=40), max_size=6))
def test_parsing_a_gate_never_raises(words: list[str]) -> None:
    gate, problem = disc_gates.parse_gate(words)
    assert (gate is None) == bool(problem)
    if gate is not None and gate.disc_ids:
        assert all(re.fullmatch(r"[A-Za-z0-9._]{27}-", d) for d in gate.disc_ids)


def test_the_transcript_ends_with_the_summary_whatever_its_steps_say() -> None:
    """The report's own `discs` block is rendered at the transcript's foot, not
    only quoted in `disc-needs`'s step: a run stopped before Z21 still says
    which discs it read (TASKS R388)."""
    from platterpus.uiscript.report import RunReport, render

    ledger = NeedLedger()
    ledger.register_start(_known(POLICE, title="Album"))
    report = RunReport(started_at="t", app_version="test", discs=ledger.as_dict())
    text = render(report)
    assert "Discs, and what each was used for:" in text
    assert "the disc you started with: Album" in text
    assert text.index("Discs, and what") < text.index("RESULT:")
    assert "Discs, and what" not in render(RunReport(started_at="t", app_version="x"))
