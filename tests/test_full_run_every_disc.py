"""TASKS R260: Full runs every reference-disc test once, then the swaps; four bundles.

The owner's choices of 2026-12-04: *"Everything, one run (Recommended)"* (Full
acceptance is every pre-built test that uses the reference disc, duplicates
removed, then a prompt to swap discs for the census and the damaged disc),
*"Yes, add a swap step"*, and all four bundles beside the single tests, which
*"leave the single run options as they are"*.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from typing import Final

import pytest

from platterpus.uiscript import blocks, derived_blocks, prebuilt, run_sizes
from platterpus.uiscript.derived_blocks import Cut, Derived, derive
from platterpus.uiscript.find_script import packaged_scripts_dir
from platterpus.uiscript.run_block import expand_run_blocks
from platterpus.uiscript.script import Step, parse

_HEADER: Final[re.Pattern[str]] = re.compile(r"^log --- ([A-Z][0-9]*)\. ")


def _full_steps() -> list[Step]:
    text = (packaged_scripts_dir() / "fullacceptance.txt").read_text(encoding="utf-8")
    return expand_run_blocks(parse(text)).steps


def _sha(name: str) -> str:
    text = (packaged_scripts_dir() / name).read_text(encoding="utf-8")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- Every single test stays as it is ------------------------------------------

#: Each single test's file, by SHA-256, as it stood at origin/main e271f4b1 when
#: R260 began: the owner's "leave the single run options as they are". Full and
#: the bundles cut their parts from these files; they never change them.
#: isrcdisc.txt alone changed in R260, for two defects found cutting it: its
#: build check named `.24`'s own tag, so it stopped before its first rip on
#: every later build (R24's defect, fixed for the over-read probe in 2026-11),
#: and its two rips' folders had no `(run)`, so a second run met the overwrite
#: prompt with nobody to answer it. Was 1fcbb4fd…69954f5.
#: securereread.txt changed for TASKS R261, the owner's "Rename outright" of
#: 2026-12-04: its identity check is `expect-ripper-under-test`, no step added.
#: Was d46548e8…bf0820f95.
#: drivecap.txt, drivecapdamaged.txt, drivespeed.txt, disccensus.txt and
#: overreadprobe.txt changed the same day for R261: their headers and `log`
#: lines say the glossary's words (the test is "Read-speed cap", the owner's
#: "Rename to 'Read-speed cap'"; "Full acceptance run"; "read-speed cap"),
#: no step added or changed. Their file names stay (program words). Were
#: a2303dfe…, b79fde97…, 061a6d48…, 6191486a… and c2623d2d….
#: drivecap.txt changed for TASKS R265's decision 2, the owner's "Allow, as a
#: measurement (Recommended)" of 2026-12-04: section G2 (the tray asked to
#: open under a live lock, `eject-while-ripping`) and its costs. Was 1b2c38ea….
#: Then G2's by-hand step, the drive's own button (`press-eject-button`).
#: Was 8a803d6d….
SINGLE_TESTS: Final[dict[str, str]] = {
    # TASKS R348 (2026-12-14): the menu bar's redesign moved every menu path these
    # files name (`Tools -> Advanced -> Run tests...` is `Tools -> Run tests...`,
    # Setup and Updates' Set up drive is `Settings, Set up drive`, the folder of files
    # to send is under Help → Report a problem): comments, `log` lines and the words
    # of `abort-if-failed` only, no step added, removed or reordered. Were:
    # drivecap.txt 14055243…, drivespeed.txt 24ed1eca…, drivemode.txt 2776ac50…,
    # isrcdisc.txt 493c5b9d…, overreadprobe.txt 545e88d5…, rigcancelandoverread.txt
    # 577798d3…, securereread.txt 48bfb948…, disccensus.txt 8c6f0564…,
    # drivecapdamaged.txt 7ddc5f44…, unknowndiscacceptance.txt 4199113f….
    # R347 (2026-12-13): G2's `wait-for-rip` after the press step is `expect-no-rip`.
    # Before R347, 3546368e…. R313 (2026-12-09): F's kill is `planned`. R312 (2026-12-08): G2 waits for
    # its rip before `record-accuracy`. Before R313, 3fbe369b…. Was
    # c5c7b0c7…; before R267's comments, a619549b….
    "drivecap.txt": "83ac0418cb529a65ab1bb29a70b8955164161cc8817cfb88e07c868b1111459d",
    "drivespeed.txt": "b90e16ac34b0d20176a60d6136fb632aa71cb46629e9a54e2646237af3299b95",
    "drivemode.txt": "38f78e606827a51652c53e46815a4409d30bba4103c060c3ffd6b63e2e31130a",
    "isrcdisc.txt": "9efb74e525aa69e7074b574bff0146dc0ec93b1bd9de885b3996621b84048219",
    "overreadprobe.txt": "4068ead4cbf583dcc7c3bb34a94cbccfb279b6aa06526730f8b527ee0f34de36",
    "rigcancelandoverread.txt": (
        "b17fb334c9e816b8dfc7d43cb18fafc015461d07ab41a28a14533f2cc5df687c"
    ),
    # TASKS R49 (2026-12-16): E2, Stop this track on track 18 (Z18 in Full).
    # Was 75ef706a….
    "securereread.txt": "b3d08a302debd01a38fb4eae67c4a47fb9ce0b28600a1b424c1e039069df939b",
    "disccensus.txt": "558ec3b7be688d6c2837add9a4ace22e368ff224dfc988f842b63f7078bdc5ab",
    # The fork's K1, K2 and W (round 45, 2026-12-14): D's rip gains `(read-c2)`
    # and `compare-c2-positions`; D2 and D3 are new (Z15, Z16). Was 7ddc5f44….
    "drivecapdamaged.txt": (
        "3de3336609c9bc23f99aa83731509d295128c2747fed5e6d0d744472050e953e"
    ),
    # TASKS R277: the Full acceptance run cuts its E, F and G (Z11 to Z13);
    # never changed by the cut. R270 changed its closing DONE lines (the one
    # folder of files to send), after its last section, so no cut moved. Was
    # a17070fa… at origin/main c051cb1b.
    # Re-pinned 2026-12-07 on r45-batch: its baseline gains the settings
    # R210, R214 and R216-R218 added (rip on insert, the cover size limit, the
    # extra formats, the playlist, Opus bitrate, Vorbis quality), line for line
    # with the Full acceptance run's, before its first section, so no cut moved.
    # Was c22eb5b5….
    # Re-pinned 2026-12-16 for TASKS R43: its baseline gains `set
    # ctdb_submit_after_rip off`, the new Settings row's shipped default, line for
    # line with the Full acceptance run's, before its first section, so no cut
    # moved. Was 0deef863…; with R318's AAC line beside it, 47917e08…; with R352's `set fetch_lyrics off`, 742ec72c….
    "unknowndiscacceptance.txt": (
        "742ec72c15518ae78c1aa5f955e907bba9055ea1a03331006bf53e401c0c0d5e"
    ),
}


@pytest.mark.parametrize("name", sorted(SINGLE_TESTS))
def test_each_single_test_is_still_its_own_file_and_still_offered(name: str) -> None:
    assert _sha(name) == SINGLE_TESTS[name], f"{name} changed"
    offered = [t for t in prebuilt.PREBUILT if t.script_file == name]
    assert len(offered) == 1, f"{name} is no longer a pre-built test of its own"


def test_the_isrc_test_no_longer_stops_on_every_build_but_24() -> None:
    steps = parse((packaged_scripts_dir() / "isrcdisc.txt").read_text(encoding="utf-8"))
    checks = [s.joined() for s in steps if s.verb == "expect-cyanrip"]
    assert checks == ["platterpus-fork"], "a typed build tag stops every other build"
    albums = [s.joined() for s in steps if s.verb == "album"]
    assert len(albums) == 2 and all("(run)" in a for a in albums)


def test_drive_speed_says_how_many_rips_it_makes() -> None:
    """Its description said 17 after the 48x step made it 18 (TASKS R260)."""
    text = (packaged_scripts_dir() / "drivespeed.txt").read_text(encoding="utf-8")
    rips = [s for s in parse(text) if s.verb == "cyanrip" and "-l" in s.args]
    assert len(rips) == 18
    assert "18 rips" in prebuilt.PREBUILT_BY_NAME["drivespeed"].about


# --- Full: every reference-disc test once, then the swaps, then PP-13 ----------

#: The pre-built tests that use the reference disc and are IN Full, by the
#: block cut from their file.
IN_FULL: Final[dict[str, str]] = {
    "drivemode": "drivemodetests",
    "isrcdisc": "isrctests",
    "overreadprobe": "overreadtests",
    "drivespeed": "drivespeedtests",
    # TASKS R362: Full runs Read-speed cap less X7 here, and X7 cut alone among
    # the parts that need the person (`lockedeject`); both are checked below.
    "drivecap": "drivecapunattended",
    "drivecapdamaged": "damagedtests",
    "disccensus": "censusloop",
    # TASKS R277: a disc MusicBrainz does not know, asked for after the census;
    # Z10 runs the block cut from its file (`unknowndisc`) once.
    "unknowndisc": "unknownswap",
}

#: The ones Full already did before R260, each with the steps of Full's that
#: are its steps: these were removed as duplicates, from the added parts, never
#: from what Full had.
DUPLICATES: Final[dict[str, tuple[str, ...]]] = {
    # A (identity), E (identify), J (a short rip graded the same way).
    "quickcheck": (
        "expect-ripper-under-test",
        "expect-identified",
        "expect-ctdb partial",
    ),
    # R: five default whole-disc rips, each verified, compared across the five.
    "repeatrips": ("snapshot repeatrip5",),
    # B and E2 (the offset), O (cyanrip -f), P (the cache probe).
    "drivesetup": (
        "cyanrip -N -d (device) -f",
        "cyanrip -N -d (device) --cache-probe -I",
    ),
    # N: the whole-disc uniform secure re-read.
    "securereread": ("set rip_goal archival", "expect-secure-rerip"),
    # D (dialogs), F (the angle-bracket title), H (Album already ripped, New),
    # I (cancel mid-rip), J (rip again after it).
    "rigcancelandoverread": (
        "open drive",
        "album full acceptance: angle<bracket (run) (ripper)",
        "answer-dialog click=new 120 Album already ripped",
        "cancel-rip",
        "album after cancel (run) (ripper)",
    ),
}

#: Pre-built tests that are not about the reference disc, or are Full's sizes,
#: or are bundles of tests above: none of them is Full's to run.
NOT_FULLS: Final[frozenset[str]] = frozenset(
    {
        "full",
        "fullonedisc",  # the Full run less its disc swaps (the owner, 2026-12-09)
        "standard",
        "quick",
        "drivetests",
        "allcensus",
        "damageddisc",
        "shortchecks",
        "walkthrough",  # pictures for the guide; not evidence
        # TASKS R362: Read-speed cap's J (Z9), the Full run's last step until
        # 2026-12-16. Closing the console ends a run, and the Full run now ends
        # by itself, so it is a test of its own and not Full's to run.
        "closeconsole",
        # TASKS R137 (2): for a drive and a disc that are not the test rig's.
        # On the reference disc its parts are Full's own U, U3, B, O, P, R and
        # U2, which Full already runs; the set speed on track 1 is Drive
        # speed's question asked of any disc, and Full runs Drive speed.
        "anydrive",
    }
)


def test_every_prebuilt_test_is_in_full_a_duplicate_or_not_fulls() -> None:
    names = {t.name for t in prebuilt.PREBUILT}
    accounted = set(IN_FULL) | set(DUPLICATES) | NOT_FULLS
    assert names == accounted, sorted(names ^ accounted)
    assert not (set(IN_FULL) & set(DUPLICATES))


def test_the_cold_read_r_and_the_hot_read_are_adjacent_in_full() -> None:
    """TASKS R265: the heat soak IS R, so the hot read must follow it at once,
    and the cold read must come straight before it (nothing warms the drive)."""
    order = blocks.FULL_ORDER
    at = [order.index(n) for n in ("thermalcold", "repeatrips", "thermalheat")]
    assert at == [at[0], at[0] + 1, at[0] + 2], "R1, R and R2 must be adjacent"
    # The fork's T4 and T3 (round 45): the cache probe while hot and the hour's
    # cooling follow R2 at once, or the drive is not hot when it starts to cool.
    assert order.index("thermalcool") == at[2] + 1
    # The speed ends come after Read-speed cap's measurements, before U2.
    assert (
        order.index("drivecapunattended")
        < order.index("driveedges")
        < order.index("drivespeedend")
    )


def test_full_runs_each_of_them_exactly_once() -> None:
    order = blocks.FULL_ORDER
    assert len(order) == len(set(order)), "a block twice"
    for block in IN_FULL.values():
        assert order.count(block) == 1, block
    # TASKS R362: Read-speed cap's sections are all in Full exactly once, split
    # between its unattended part and X7, and its whole block is not run too.
    assert order.count("lockedeject") == 1 and "drivecaptests" not in order


def test_what_full_already_did_is_really_there() -> None:
    joined = [s.joined() for s in _full_steps()]
    sources = [f"{s.verb} {s.joined()}".strip() for s in _full_steps()]
    for test, markers in DUPLICATES.items():
        for marker in markers:
            assert marker in sources or marker in joined, (test, marker)


def test_your_turns_come_first_and_the_run_ends_by_itself_at_q() -> None:
    """TASKS R362, the owner's *"Your turns first (Recommended)"* of 2026-12-16.

    Every section that needs the person comes straight after the opening (A to
    E2, U and U3): the census, Z14, the unknown disc, the damaged disc's part
    and its re-read, the reference disc back (Z17) and X7's press. Then the
    reference disc runs from F, and the run's LAST section is Q, which needs
    nobody: Z9 (closing the console) left it, since closing the console ends a
    run. Read from the shipped file, by section letter and by step.
    """
    text = (packaged_scripts_dir() / "fullacceptance.txt").read_text(encoding="utf-8")
    sections = [m.group(1) for line in text.splitlines() if (m := _HEADER.match(line))]
    u3 = sections.index("U3")
    assert sections[: u3 + 1] == ["A", "B", "C", "D", "D2", "E", "E2", "U", "U3"]
    assert sections[u3 + 1 : sections.index("F")] == [
        "Z7",
        "Z14",  # the fork's A (round 45): the census alternates, after it
        "Z10",  # TASKS R277: a disc MusicBrainz does not know
        # Z15 and Z16 (the fork's K2 and W) run in their file's order, after Z3.
        *("Z1", "Z2", "Z3", "Z15", "Z16", "Z4", "Z5", "Z6"),
        *("N2", "N3", "N4"),  # the damaged disc's secure re-read, 1 to 17
        "Z18",  # TASKS R49: Stop this track on track 18, archival's -Z still set
        "N5",  # the secure re-read's settings restored
        "Z17",  # the reference disc back: the last disc change
        "X7",  # the eject-button press, a few minutes after
    ]
    assert sections[-1] == "Q", "the run ends by itself, at Q"
    assert "Z9" not in sections, "closing the console ends a run: not Full's"
    steps = _full_steps()
    at = {
        letter: next(
            i for i, s in enumerate(steps) if s.source.startswith(f"log --- {letter}.")
        )
        for letter in ("U3", "Z7", "Z17", "X7", "F")
    }
    # Every step that waits for the person is between U3 and F, and none after.
    by_hand = [
        i for i, s in enumerate(steps) if s.verb in ("swap-disc", "press-eject-button")
    ]
    assert by_hand and min(by_hand) > at["U3"] and max(by_hand) < at["F"], (
        "a step that needs the person is outside the run's first part"
    )
    swaps = [i for i in by_hand if steps[i].verb == "swap-disc"]

    def mode(step: Step) -> str:  # the word after the minutes, if it is a mode
        word = step.args[1] if step.args[0].isdigit() else step.args[0]
        return word if word in ("until-none", "optional", "back", "again") else ""

    required = [steps[i] for i in swaps if not mode(steps[i])]
    census = [steps[i] for i in swaps if mode(steps[i]) == "until-none"]
    optional = [steps[i] for i in swaps if mode(steps[i]) == "optional"]
    back = [steps[i] for i in swaps if mode(steps[i]) == "back"]
    again = [steps[i] for i in swaps if mode(steps[i]) == "again"]
    assert len(required) == 1 and "damaged disc" in required[0].joined()
    assert len(census) == 20, "the census asks for up to twenty discs"
    assert len(optional) == 1 and "MusicBrainz does not know" in optional[0].joined()
    # Z14 (the fork's A): the reference disc, the census's last disc again, the
    # reference disc again; then Z17's, the last swap of all, the reference disc.
    assert len(again) == 1 and "census" in again[0].joined()
    assert len(back) == 3 and swaps[-1] == steps.index(back[-1]) > at["Z17"], (
        "the last swap asks for the disc the run began with, in Z17"
    )
    assert all("reference disc (The Police" in s.joined() for s in back), back
    z14 = [steps.index(back[0]), steps.index(again[0]), steps.index(back[1])]
    assert z14 == sorted(z14) and max(z14) < steps.index(optional[0]), (
        "Z14 alternates the discs, then the unknown disc is asked for"
    )
    probes = [
        s.args[0] for s in steps[z14[0] : z14[2] + 3] if s.verb == "record-drive-speed"
    ]
    assert probes == ["altrefone", "altother", "altreftwo"], probes
    presses = [i for i in by_hand if steps[i].verb == "press-eject-button"]
    assert len(presses) == 1 and at["X7"] < presses[0], "X7's press, after Z17"
    # X7 runs hours before the rest of Read-speed cap now, so it asks for the
    # reference release itself before its rip, holding only itself if not.
    x7 = [(s.verb, s.joined()) for s in _section_steps("X7")]
    assert x7[1:4] == [
        ("pick-release", f"{derived_blocks.REFERENCE_RELEASE} 600"),
        ("expect-tracks", "5+"),
        ("skip-rest-if-failed", x7[3][1]),
    ], x7[:5]
    assert x7.index(("select-tracks", "1-3")) == 4
    # The parts before Z17 set `cyanrip-timeout` (600, 900); the reference
    # disc's part always started from the runner's own 300, and does again.
    timeouts = [s.args[0] for s in steps[: at["F"]] if s.verb == "cyanrip-timeout"]
    assert timeouts and timeouts[-1] == "300", timeouts[-3:]
    # The census's first disc is compared with the reference disc U probed:
    # U's probe comes before the first swap.
    u_probe = next(
        i
        for i, s in enumerate(steps)
        if s.joined() == "start" and s.verb == "record-drive-speed"
    )
    assert u_probe < at["Z7"] < min(swaps)


def _section_steps(letter: str) -> list[Step]:
    """The steps of one Full section, by its letter, expanded."""
    out: list[Step] = []
    inside = False
    for step in _full_steps():
        if step.verb == "log" and step.joined().startswith("--- "):
            inside = step.joined().startswith(f"--- {letter}. ")
            continue
        if inside:
            out.append(step)
    return out


def test_the_damaged_disc_is_secure_reread_while_it_is_still_in() -> None:
    """TASKS R277, the owner's word of 2026-12-05: the damaged disc's secure
    re-read joins Full right after Z6, so it costs no swap of its own, and its
    wait cancels nothing inside the rip's own limits (R253).

    TASKS R356, the owner's word of 2026-12-14 (*"Reorder, longer wait"*): it
    comes after the census and the unknown disc. TASKS R362 (*"Your turns
    first"*, 2026-12-16): all of them before the reference disc's part, and Z17
    asks for the reference disc back straight after N5, so N5 must leave debug
    logging on for the eleven hours that follow, and Z17 checks it.

    TASKS R360, the owner's word of 2026-12-16 (*"Tracks 1-17 only
    (Recommended)"*): R356's sixteen hours ran out too, track 18 alone taking
    11 h 39 min a re-read round, so it rips tracks 1 to 17 (about an hour on
    2026-12-15) and EXPECTS three hours under the ORDINARY ceiling: no
    `overnight`. Track 18's stall is Z16's, which must still be there.
    """
    from platterpus.uiscript.runner import MAX_RIP_WAIT_S, OVERNIGHT_WORD

    order = blocks.FULL_ORDER
    assert (
        order.index("censusloop")
        < order.index("unknownswap")
        < order.index("damagedswap")
        < order.index("damagedtests")
        < order.index("damagedsecure")
        < order.index("referenceback")
        < order.index("wholedisc")
    )
    assert order.index("referenceback") == order.index("damagedsecure") + 1
    steps = _full_steps()
    z1 = next(i for i, s in enumerate(steps) if s.source.startswith("log --- Z1."))
    rip = next(
        i
        for i, s in enumerate(steps)
        if i > z1
        and s.verb == "rip"
        and "damaged secure reread" in steps[i - 1].joined()
    )
    swaps = [i for i, s in enumerate(steps) if z1 < i < rip and s.verb == "swap-disc"]
    assert len(swaps) == 1, "only Z1's swap stands between Z10 and the re-read"
    n3 = _section_steps("N3")
    verbs = [s.verb for s in n3]
    selections = [s.args for s in n3 if s.verb == "select-tracks"]
    # Exactly one selection, before the one rip, and it is 1 to 17: a second
    # `select-tracks all` after it would put track 18 back unseen.
    assert verbs.count("rip") == 1 and selections == [("1-17",)], selections
    assert verbs.index("select-tracks") < verbs.index("rip")
    waits = [s.args for s in n3 if s.verb == "wait-for-rip"]
    assert waits == [("10800",)], "it expects three hours, under the ordinary ceiling"
    assert int(waits[0][0]) < MAX_RIP_WAIT_S and OVERNIGHT_WORD not in waits[0]
    assert "cancel-rip" not in verbs and "cyanrip-timeout" not in verbs
    assert ("set", ("rip_goal", "archival")) in [(s.verb, s.args) for s in n3]
    # Track 18's stall is still measured, by Z16, on the same disc.
    z16 = [s.joined() for s in _section_steps("Z16") if s.verb == "cyanrip"]
    assert any("--stall-secs 2" in line and "-l 18" in line for line in z16), z16
    # And the transcript says why the selection stops at 17.
    said = [s.joined() for s in n3 if s.verb == "log"]
    assert any("tracks 1 to 17 only" in line and "R360" in line for line in said)
    # TASKS R362: N5 runs before the reference disc's eleven hours now, so it
    # must not turn debug logging off (only Q may), and Z17 asserts it is on.
    n5 = [(s.verb, s.joined()) for s in _section_steps("N5")]
    assert ("set", "debug_logging off") not in n5, n5
    assert any(v == "log" and "debug logging stays" in line for v, line in n5)
    z17 = [(s.verb, s.joined()) for s in _section_steps("Z17")]
    assert ("expect", "debug_logging on") in z17, z17
    offs = [
        i
        for i, s in enumerate(steps)
        if (s.verb, s.joined()) == ("set", "debug_logging off")
    ]
    q = next(i for i, s in enumerate(steps) if s.source.startswith("log --- Q."))
    assert offs and min(offs) > q, "debug logging goes off only in Q, at the end"


def test_the_unknown_disc_part_is_asked_for_after_the_census_and_can_be_declined() -> (
    None
):
    """TASKS R277: Z10 runs Unknown-disc acceptance's E, F and G once, inside one
    run-block, so an optional swap the person skips, or a disc MusicBrainz
    knows, declines all of it. Since TASKS R356 the damaged disc comes after
    it, and since TASKS R362 Z17 then asks for the reference disc back."""
    order = blocks.FULL_ORDER
    assert (
        order.index("censusloop")
        < order.index("unknownswap")
        < order.index("damagedswap")
        < order.index("referenceback")
    )
    steps = _full_steps()
    z10 = [s for s in steps if s.source.startswith("[unknown1]")]
    assert z10, "the unknown-disc block did not expand"
    line = {s.line_no for s in z10}
    assert len(line) == 1, "every step of the part shares the run-block's line"
    first = [s for s in z10 if s.verb not in ("log", "run-size")]
    assert first[0].verb == "swap-disc" and first[0].args[1] == "optional"
    assert [s.verb for s in first[1:3]] == ["rescan", "decline-if-known"]
    assert "abort-if-failed" not in [s.verb for s in z10], (
        "a stop inside Full would end the run before the reference disc's part"
    )
    rips = [i for i, s in enumerate(z10) if s.verb == "rip"]
    assert len(rips) == 2
    for at in rips:  # each rip is held, never run, if the disc is not ready
        section = max(
            i for i in range(at) if z10[i].verb == "log" and "--- Z1" in z10[i].joined()
        )
        held = [s.verb for s in z10[section:at]]
        assert "expect-unidentified" in held and "skip-rest-if-failed" in held
    # TASKS R362: Z17 asks for the disc the run began with, then identifies
    # it, and stops the run if it never came (every rip after it is about it).
    z17 = [s for s in _section_steps("Z17") if s.verb not in ("log", "run-size")]
    assert z17[0].verb == "swap-disc" and z17[0].args[1] == "back", z17[0]
    assert [s.verb for s in z17[1:4]] == [
        "pick-release",
        "expect-tracks",
        "abort-if-failed",
    ]
    assert z17[1].args[0] == derived_blocks.REFERENCE_RELEASE


def test_every_step_of_your_turns_runs_only_in_a_full_size_run() -> None:
    """TASKS R277: a cut section keeps its source's own `run-size` line, and
    Unknown-disc acceptance's sections say Quick, which inside Full's run-block
    would run the unknown-disc rips in a Standard or Quick run. The cut makes
    them Full-size; this reads the size each step of the parts that need the
    person runs at: after Q until TASKS R356's order, and since TASKS R362
    between U3 and F, where Standard and Quick go straight on to F."""
    declared: str | None = None
    inside = False  # from the first section after U3 (Z7) to F, since R362
    counted = 0
    seen_u3 = False
    for step in _full_steps():
        if step.source.startswith("log --- U3."):
            seen_u3 = True
        elif step.source.startswith("log --- F."):
            inside = False
            seen_u3 = False
        elif seen_u3 and _HEADER.match(step.source):
            inside = True
        if step.verb == "run-size":
            declared = step.args[0]
            continue
        if inside and step.verb != "log":
            counted += 1
            assert declared == run_sizes.FULL, (step.source, declared)
    assert counted >= 200, f"floor: only {counted} steps of your turns were read"


def test_standard_and_quick_never_ask_for_a_disc() -> None:
    """Each extra section is Full-size, so the smaller runs decline every swap."""
    declared: str | None = None
    for step in _full_steps():
        if step.verb == "run-size":
            declared = step.args[0]
        if step.verb == "swap-disc":
            for size in (run_sizes.STANDARD, run_sizes.QUICK):
                assert not run_sizes.includes(size, declared), step.source
    for name in ("standard", "quick"):
        titles = prebuilt.PREBUILT_BY_NAME[name].run_titles()
        extras = {blocks.title_of(b) for b in blocks.EXTRAS}
        assert not set(titles) & extras, (name, set(titles) & extras)
        assert "Leave on defaults" in titles
    # Every extra the Full run carries is named in its list. Since TASKS R362
    # two extras are not Full's: Read-speed cap whole (Full runs it less X7)
    # and Z9, which ends a run and so is its own test. And the parts that need
    # the person are named as ONE entry, where they fall: after U and U3, before
    # the first reference-disc rip (Run tests' height cap, `blocks.py`).
    full = prebuilt.PREBUILT_BY_NAME["full"].run_titles()
    assert set(full) >= {
        blocks.title_of(b)
        for b in blocks.EXTRAS
        if b in blocks.FULL_ORDER and b not in blocks.YOUR_TURNS
    }
    assert blocks.EXTRAS - set(blocks.FULL_ORDER) == {"drivecaptests", "consoleclose"}
    at = full.index(blocks.YOUR_TURNS_TITLE)
    assert full.count(blocks.YOUR_TURNS_TITLE) == 1
    assert full[at - 1] == blocks.title_of("drivespeedstart")
    assert full[at + 1] == blocks.title_of("wholedisc")
    for name in ("standard", "quick"):  # they run none of the person's turns
        assert (
            blocks.YOUR_TURNS_TITLE not in prebuilt.PREBUILT_BY_NAME[name].run_titles()
        )


@pytest.mark.parametrize("name", sorted(blocks.EXTRAS))
def test_every_extra_section_declares_full_size_first(name: str) -> None:
    text, problem = blocks.block_text(name)
    assert text is not None, problem
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
    headers = [i for i, ln in enumerate(lines) if ln.startswith("log --- ")]
    assert headers, name
    for i in headers:
        assert lines[i + 1] == "run-size full", (name, lines[i])


def test_no_label_or_folder_is_used_twice_in_the_full_run() -> None:
    """A probe, an accuracy record, a snapshot or a rip folder named twice would
    overwrite or confuse the first: Read-speed cap's first probe was `start`, the
    Full run's U probe's name, and is `capstart` in the Full run."""
    steps = _full_steps()
    for verb in (
        "record-drive-speed",
        "record-accuracy",
        "snapshot",
        "record-kernel-log",
    ):
        names = Counter(s.args[0] for s in steps if s.verb == verb and s.args)
        assert len(names) >= 3, verb
        assert not [k for k, n in names.items() if n > 1], verb
    folders = Counter(
        s.args[s.args.index("-D") + 1]
        for s in steps
        if s.verb == "cyanrip" and "-D" in s.args
    )
    # The one exception, on purpose: H3 (the fork's O) rips one track three
    # times into one folder, to see cyanrip refuse and then replace. Exactly
    # three, and no other folder repeated.
    assert folders.pop("owrefusal") == 3
    assert len(folders) >= 30 and not [k for k, n in folders.items() if n > 1]
    snapshots = Counter(s.args[0] for s in steps if s.verb == "record-folder-files")
    assert len(snapshots) == 3 and not [k for k, n in snapshots.items() if n > 1]


def test_full_says_how_long_it_takes_from_its_parts() -> None:
    """Worked out from its own script (TASKS R263), not typed: the figure the
    Run tests list gives, with the disc changes and the damaged disc's hard
    tracks said in words."""
    from platterpus.uiscript.run_lengths import duration_for

    full = prebuilt.PREBUILT_BY_NAME["full"]
    text, problem = full.text()
    assert not problem
    assert full.duration == duration_for(text, "full", None, full.uncounted)
    assert full.duration.startswith("about "), full.duration
    assert "disc changes" in full.duration and "damaged disc" in full.duration


# --- The four bundles -----------------------------------------------------------


def test_the_four_bundles_hold_what_the_owner_chose() -> None:
    by = prebuilt.PREBUILT_BY_NAME
    assert by["drivetests"].blocks == (
        "needripper",
        "needoffset",
        "needreference",
        "drivemodetests",
        "drivespeedtests",
        "drivecaptests",
        "consoleclose",
    )
    assert by["allcensus"].blocks == ("needripper", "censushere", "censusloop")
    assert by["damageddisc"].blocks == (
        "needripper",
        "needoffset",
        "needdamaged",
        "damagedtests",
        "damagedsecure",
    )
    short = by["shortchecks"].blocks
    assert set(blocks.QUICK_ORDER) <= set(short)
    assert {"drivesetup", "isrctests", "overreadtests"} <= set(short)
    assert short[-1] == "quickdefaults", "the Quick check still ends on the defaults"
    for name in ("drivetests", "allcensus", "damageddisc", "shortchecks"):
        test = by[name]
        assert test.duration and test.about, name
        assert test.size == run_sizes.FULL
        assert not run_sizes.counts_as_evidence(test.size, test.name)
        assert test.packaged_path() is None, "a bundle is its blocks, not a file"


def test_the_damaged_disc_bundle_secure_rereads_the_disc_it_found() -> None:
    text, problem = prebuilt.PREBUILT_BY_NAME["damageddisc"].text()
    assert not problem
    verbs = [(s.verb, s.joined()) for s in expand_run_blocks(parse(text)).steps]
    assert ("expect-tracks", "18+") in verbs
    assert ("set", "rip_goal archival") in verbs
    # TASKS R360: the bundle runs the same block as Full's N3, so it re-reads
    # tracks 1 to 17 too, and never the whole disc.
    assert ("select-tracks", "1-17") in verbs
    assert ("select-tracks", "all") not in verbs
    assert ("rescan", "") not in verbs, "it rips the disc it found, without a rescan"


# --- Cutting a section out of a single test's file ------------------------------

_SOURCE: Final[str] = "\n".join(
    [
        "# header",
        "log --- A. identity ---",
        "cyanrip --version",
        "",
        "# --- B. the comment above B",
        "log --- B. the part to cut ---",
        "record-drive-speed start",
        "wait 5",
        "",
        "log --- C. the next part ---",
        "wait 1",
        "",
        "log =============",
        "log DONE",
        "",
    ]
)


def test_a_cut_renames_declares_full_size_and_keeps_every_line() -> None:
    spec = Derived(
        "x",
        "x.txt",
        "Thing",
        (Cut("B", "W7", ("wait 2",), ("wait 3",)), Cut("C", "C")),
        (("record-drive-speed start", "record-drive-speed thingstart"),),
    )
    text, problem = derive(_SOURCE, spec)
    assert not problem
    lines = [ln for ln in text.splitlines() if ln and not ln.startswith("#")]
    assert lines == [
        "log --- W7. Thing B: the part to cut ---",
        "run-size full",
        "wait 2",
        "record-drive-speed thingstart",
        "wait 5",
        "wait 3",
        "log --- C. Thing: the next part ---",
        "run-size full",
        "wait 1",
    ], "the DONE banner after the last section is not part of it"
    assert "# --- B. the comment above B" in text


@pytest.mark.parametrize(
    ("spec", "said"),
    [
        (Derived("x", "x.txt", "T", (Cut("Q", "Q"),)), "no single section 'Q'"),
        (
            Derived("x", "x.txt", "T", (Cut("B", "B"),), (("nope", "x"),)),
            "no line 'nope'",
        ),
    ],
)
def test_a_cut_that_cannot_be_made_says_why_and_writes_nothing(
    spec: Derived, said: str
) -> None:
    text, problem = derive(_SOURCE, spec)
    assert text == "" and said in problem
    twice = _SOURCE + "log --- B. again ---\nwait 9\n"
    assert derive(twice, Derived("x", "x.txt", "T", (Cut("B", "B"),)))[0] == ""


@pytest.mark.parametrize("spec", derived_blocks.DERIVED, ids=lambda d: d.name)
def test_every_derived_block_keeps_its_source_sections_lines_in_order(
    spec: Derived,
) -> None:
    """Nothing of the single test's section is dropped or reordered: each cut
    section's steps, less the lines the cut added after its header and at its
    end, are the source section's steps (with the named labels replaced)."""
    source = (packaged_scripts_dir() / spec.source).read_text(encoding="utf-8")
    text, problem = derive(source, spec)
    assert not problem, problem
    replaced = {new: old for old, new in spec.replacements}
    steps = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
    headers = [i for i, ln in enumerate(steps) if ln.startswith("log --- ")]
    assert len(headers) == len(spec.cuts)
    for n, cut in enumerate(spec.cuts):
        end = headers[n + 1] if n + 1 < len(headers) else len(steps)
        section = steps[headers[n] + 1 : end]
        assert section[: 1 + len(cut.insert)] == ["run-size full", *cut.insert]
        section = section[1 + len(cut.insert) :]
        if cut.append:
            assert tuple(section[-len(cut.append) :]) == cut.append
            section = section[: -len(cut.append)]
        body = [replaced.get(ln, ln) for ln in section]
        wanted: list[str] = []
        inside = False
        for line in source.splitlines():
            if line.startswith("log --- "):
                inside = line.startswith(f"log --- {cut.letter}. ")
                continue
            if line.startswith("log ====="):
                inside = False
            if inside and line.strip() and not line.startswith("#"):
                wanted.append(line)
        assert body == wanted, cut.letter
        assert wanted, f"floor: {cut.letter} found its section"
