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

from platterpus.uiscript import blocks, derived_blocks, disc_roles, prebuilt, run_sizes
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
    # 2026-12-26 (TASKS R442): the closing lines name the one folder,
    # `~/Downloads/output-platterpus/bundles/`; no step changed. Were drivecap.txt
    # 4d928838…, drivespeed.txt c02a9278…, drivemode.txt a7b01def…,
    # rigcancelandoverread.txt b4dffd31…, securereread.txt 2834d980…, disccensus.txt
    # 558ec3b7…, drivecapdamaged.txt 3de33366… and unknowndiscacceptance.txt 2520b82a….
    # The documentation pass of 2026-12-23: the lengths the headers gave had gone stale,
    # so they name Run tests' own figure; comments and `log` lines only, no step changed.
    # Were: drivespeed.txt b90e16ac…, drivemode.txt 38f78e60…,
    # rigcancelandoverread.txt b17fb334…, securereread.txt b3d08a30…,
    # unknowndiscacceptance.txt 742ec72c….
    # TASKS R348 (2026-12-14): the menu bar's redesign moved every menu path these
    # files name (`Tools -> Advanced -> Run tests...` is `Tools -> Run tests...`,
    # Setup and Updates' Set up drive is `Settings, Set up drive`, the folder of files
    # to send is under Help → Report a problem): comments, `log` lines and the words
    # of `abort-if-failed` only, no step added, removed or reordered. Were:
    # drivecap.txt 14055243…, drivespeed.txt 24ed1eca…, drivemode.txt 2776ac50…,
    # isrcdisc.txt 493c5b9d…, overreadprobe.txt 545e88d5…, rigcancelandoverread.txt
    # 577798d3…, securereread.txt 48bfb948…, disccensus.txt 8c6f0564…,
    # drivecapdamaged.txt 7ddc5f44…, unknowndiscacceptance.txt 4199113f….
    # 2026-12-24 (TASKS R172, R194): drivecap's header and `log` line say Run tests
    # gives the length, no longer "1.5 to 2 hours", which was the drive's speed on
    # older builds; no step changed. Was 83ac0418….
    # R347 (2026-12-13): G2's `wait-for-rip` after the press step is `expect-no-rip`.
    # Before R347, 3546368e…. R313 (2026-12-09): F's kill is `planned`. R312 (2026-12-08): G2 waits for
    # its rip before `record-accuracy`. Before R313, 3fbe369b…. Was
    # c5c7b0c7…; before R267's comments, a619549b….
    # 2026-12-28 (TASKS R473): drivecap's request to close the console also says to
    # leave the app open and the disc in; one `log` line, no step. Was 30ac8e3d….
    # 2026-12-28 (TASKS R507): drivecap's G3, the button pressed while cyanrip
    # searches (was ecb4d6d1…), and drivespeed's `record-speed-at-exit` after the
    # first rip at each set speed (was 2f087e7b…).
    # The same day (TASKS R165, R338): rigcancelandoverread's comments, on which rip
    # `rig-check` grades and on the colon net that came down; no step. Was a2a794a5….
    "drivecap.txt": "06d7422dfb2d12af100da02c78fb27e2e26386457b3e09f5489668e0d9aafe62",
    "drivespeed.txt": "e45a573415437fd594dc8b098f910decd4fd063c9ef026d71374125f981531d4",
    "drivemode.txt": "3e51d3dc392488705c8f2da44963a44bc5d8c9bbbf2855f4d80c4baee5eeeeb4",
    "isrcdisc.txt": "9efb74e525aa69e7074b574bff0146dc0ec93b1bd9de885b3996621b84048219",
    "overreadprobe.txt": "4068ead4cbf583dcc7c3bb34a94cbccfb279b6aa06526730f8b527ee0f34de36",
    "rigcancelandoverread.txt": (
        "d545b304e470bc705d620d9dfd4b59384f660ea2dd0f27c13cbd52b8cfb6d75d"
    ),
    # TASKS R49 (2026-12-16): E2, Stop this track on track 18 (Z18 in Full).
    # Was 75ef706a….
    "securereread.txt": "48cd9acf6318a5bb813de1a76ec6684b381689df7aec10ecc88c1257497f5807",
    "disccensus.txt": "34f05c79cb447bf9268cd7a0c7b55105ed3b019d519b91ea1a3684c96f52f2e8",
    # The fork's K1, K2 and W (round 45, 2026-12-14): D's rip gains `(read-c2)`
    # and `compare-c2-positions`; D2 and D3 are new (Z15, Z16). Was 7ddc5f44….
    # 2026-12-29, TASKS R530 (the fork's round 49 lap 1 S60): D4 is new (Z22), track
    # 17 ripped twice plainly and the two compared. Was 7c636754….
    "drivecapdamaged.txt": (
        "0fa5896892c925fab59426f1bc2bcd2ad6eea3be76b0580fab3890852b557811"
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
    # Re-pinned 2026-12-24 for TASKS R430: F types track 1's title, which now names
    # its file, and the baseline loses the setting that did nothing. The Full run's
    # Z12 is the same F, line for line. Was f20d8532….
    # The same day, TASKS R431: the baseline's `set disc_template` went with the
    # setting, one step. Was 640c4857….
    "unknowndiscacceptance.txt": (
        "82937f972d59c19a365c71aa7a43803a16458e511783dc4151ef84b076747d48"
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
    # TASKS R388: the disc loop's parts, each cut from its own test's file and
    # joined into `discloop`, which the Full run runs once per disc.
    "drivecapdamaged": "discdamagedcap",
    "disccensus": "discnext",
    "unknowndisc": "discunknown",
}


def _full_blocks() -> list[str]:
    """Every block the Full run runs: its order, and each block a `run-block`
    in it runs, with a joined block's parts (TASKS R388), in place."""
    out: list[str] = []
    for name in blocks.FULL_ORDER:
        out.append(name)
        text, problem = blocks.block_text(name)
        assert text is not None, problem
        for inner in expand_run_blocks(parse(text)).blocks:
            out.append(inner)
            out += derived_blocks.COMPOSED.get(inner, ())
    return out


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
    # B and E2 (the offset), O (cyanrip -f), P (the cache probe), U2 (its speed).
    "drivesetup": (
        "cyanrip -N -d (device) -f",
        "cyanrip -N -d (device) --cache-probe -I",
        "speed-check",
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
        # TASKS R523: X8 and the speed check are Full's; its Force stop is not, since
        # it opens the tray under a rip and a laptop's drive cannot close its own.
        "newrelease",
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
    order = _full_blocks()
    assert len(order) == len(set(order)), "a block twice"
    assert "discloop" in order and "discnext" in order, "the loop's parts were read"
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
    """TASKS R362, the owner's *"Your turns first (Recommended)"* of 2026-12-16,
    and TASKS R388, the owner's words of 2026-12-19 (*"use the order in any way"*;
    *"amalgomize what you can into one and keep the test as easy and simple as
    possible"*).

    Every section that needs the person comes straight after the opening (A to
    E2, U and U3): the disc loop (Z7) and its summary (Z21), the disc the run
    started with back (Z17, the one return), Z14's probe and the two presses of
    the drive's button (X8, X7). Then
    that disc runs from F, and the run's LAST section is Q, which needs nobody.
    Read from the shipped file, by section letter and by step.
    """
    text = (packaged_scripts_dir() / "fullacceptance.txt").read_text(encoding="utf-8")
    sections = [m.group(1) for line in text.splitlines() if (m := _HEADER.match(line))]
    u3 = sections.index("U3")
    assert sections[: u3 + 1] == ["A", "B", "C", "D", "D2", "E", "E2", "U", "U3"]
    assert sections[u3 + 1 : sections.index("F")] == [
        "Z7",  # the disc loop: every other disc, any order, each read once
        "Z21",  # which disc filled which need, which were declined
        "Z17",  # the disc the run started with, back: the one return
        "Z14",  # the fork's A, with no disc change of its own since R388
        "X8",  # the button pressed while cyanrip searches (R507), over in minutes
        "X7",  # the button pressed under a rip, which reads on for up to an hour
    ]
    assert sections[-1] == "Q", "the run ends by itself, at Q"
    assert "Z9" not in sections, "closing the console ends a run: not Full's"
    steps = _full_steps()
    at = {
        letter: next(
            i for i, s in enumerate(steps) if s.source.startswith(f"log --- {letter}.")
        )
        for letter in ("U3", "Z7", "Z17", "X8", "X7", "F")
    }
    asks = (
        "swap-disc",
        "next-disc",
        "press-eject-button",
        "ready-to-press",
        "press-eject-in-search",
    )
    by_hand = [i for i, s in enumerate(steps) if s.verb in asks]
    assert by_hand and min(by_hand) > at["U3"] and max(by_hand) < at["F"], (
        "a step that needs the person is outside the run's first part"
    )
    loop = [steps[i] for i in by_hand if steps[i].verb == "next-disc"]
    swaps = [steps[i] for i in by_hand if steps[i].verb == "swap-disc"]
    # One ask per disc, six at most; the person ends it. The ONE return: Z17's
    # `back`, after the loop. No other swap: no disc is asked for by name.
    assert len(loop) == 6 and {s.args for s in loop} == {("720",)}
    assert len(swaps) == 1 and swaps[0].args[1] == "back", swaps
    assert steps.index(swaps[0]) > at["Z17"] > max(steps.index(s) for s in loop)
    assert "the disc you started with" in swaps[0].joined()
    presses = [i for i in by_hand if steps[i].verb == "press-eject-button"]
    assert len(presses) == 1 and at["X7"] < presses[0], "X7's press, after Z17"
    # X8 comes to its press by asking the person over first, and is over before
    # X7 starts its rip.
    in_search = [i for i in by_hand if steps[i].verb == "press-eject-in-search"]
    ready = [i for i in by_hand if steps[i].verb == "ready-to-press"]
    assert len(in_search) == len(ready) == 1
    assert at["X8"] < ready[0] < in_search[0] < at["X7"]
    x8 = [s.verb for s in _section_steps("X8")]
    assert x8[1:] == [
        "pick-release",
        "skip-rest-if-failed",
        "ready-to-press",
        "press-eject-in-search",
        "record-search-stopped",
        "pick-release",
    ], x8
    # X7 runs hours before the rest of Read-speed cap, so it asks for the disc
    # the run started with itself before its rip, holding only itself if not.
    x7 = [(s.verb, s.joined()) for s in _section_steps("X7")]
    assert x7[1:4] == [
        ("pick-release", "started 600"),
        ("expect-tracks", "5+"),
        ("skip-rest-if-failed", x7[3][1]),
    ], x7[:5]
    assert x7.index(("select-tracks", "1-3")) == 4
    # The parts before Z17 set `cyanrip-timeout` (600, 900); the long part
    # always started from the runner's own 300, and does again.
    timeouts = [s.args[0] for s in steps[: at["F"]] if s.verb == "cyanrip-timeout"]
    assert timeouts and timeouts[-1] == "300", timeouts[-3:]
    # The loop's first disc is compared with the disc U probed, and Z14 probes
    # that disc again straight after Z17, with no disc change of its own.
    u_probe = next(
        i
        for i, s in enumerate(steps)
        if s.joined() == "start" and s.verb == "record-drive-speed"
    )
    assert u_probe < at["Z7"] < steps.index(loop[0])
    z14 = [(s.verb, s.joined()) for s in _section_steps("Z14")]
    assert ("record-drive-speed", "startagain") in z14
    assert ("compare-drive-speed", "") in z14
    assert not [v for v, _ in z14 if v in asks]


def _section_steps(letter: str) -> list[Step]:
    """The steps of one Full section, by its letter, expanded: a section inside
    the disc loop is read from its first run only."""
    out: list[Step] = []
    inside = False
    seen = False
    for step in _full_steps():
        if step.verb == "log" and step.joined().startswith("--- "):
            starts = step.joined().startswith(f"--- {letter}. ")
            if starts and seen:
                break
            inside = starts
            seen = seen or starts
            continue
        if inside:
            out.append(step)
    return out


def _one_run_of_the_loop() -> list[Step]:
    """The first of the disc loop's runs, as the runner expands it."""
    return [s for s in _full_steps() if s.source.startswith("[disc1] ")]


def test_each_disc_s_parts_run_while_it_is_in_and_each_opens_with_its_gate() -> None:
    """TASKS R388: one disc in, every part it fills, then the next disc. The
    loop's run is Z8 (the ask, the probe, `classify-disc`), then the set, the
    unknown, the CD-R and the damaged parts; every section of a part opens
    with `if-disc fills <need>` (and a rig section with `if-disc is` too), so a
    disc runs only the parts it fills; no section of it asks for a disc."""
    run = _one_run_of_the_loop()
    headers = [
        m.group(1)
        for s in run
        if s.verb == "log" and (m := re.match(r"--- ([A-Z][0-9]*)\. ", s.joined()))
    ]
    assert headers == [
        "Z8",
        "Z20",
        "Z11",
        "Z12",
        "Z13",
        "Z19",
        *("Z2", "Z3", "Z15", "Z16", "Z22", "Z4", "Z5", "Z6"),
        *("N2", "N3", "N6", "N4", "Z18", "N5"),
    ], headers
    assert [s.verb for s in run].count("next-disc") == 1
    assert "swap-disc" not in [s.verb for s in run], "no disc is asked for by name"
    z8 = [s.verb for s in _section_steps("Z8")]
    assert z8.index("next-disc") < z8.index("cyanrip") < z8.index("classify-disc")
    part_of = {
        "Z20": "set",
        **dict.fromkeys(("Z11", "Z12", "Z13"), "unknown"),
        "Z19": "cdr",
        **dict.fromkeys(
            ("Z2", "Z3", "Z15", "Z16", "Z22", "Z4", "Z5", "Z6", "N2", "N3", "N6"),
            "damaged",
        ),
        **dict.fromkeys(("N4", "Z18", "N5"), "damaged"),
    }
    rig = {"Z3", "Z15", "Z16", "Z22", "Z4", "Z5", "N3", "Z18"}
    for letter, need in part_of.items():
        body = [s for s in _section_steps(letter) if s.verb != "run-size"]
        assert (body[0].verb, body[0].args[:2]) == ("if-disc", ("fills", need)), letter
        gates = [s.args for s in body if s.verb == "if-disc"]
        if letter in rig:
            assert gates[1][:2] == ("is", disc_roles.RIG_DAMAGED_DISC), letter
        elif letter == "N6":
            assert gates[1][:2] == ("not", disc_roles.RIG_DAMAGED_DISC)
        else:
            assert len(gates) == 1, letter
    # A part's stop would end the whole run before the long part: only Z4's
    # stays (a reader that will not let go of the drive), as it always was.
    aborts = [s for s in run if s.verb == "abort-if-failed"]
    assert len(aborts) == 1 and "reader still holds the drive" in aborts[0].joined()


def test_the_rig_s_own_sections_open_with_its_disc_id_and_no_title_is_asked() -> None:
    """The owner's decision 2 of 2026-12-19 ("Rig section if recognised"): the
    drive tests on tracks 3 and 5 of their start disc run only on that disc, by
    its MusicBrainz disc ID; and no step of the run names their discs, or the
    reference disc, in words a person reads."""
    steps = _full_steps()
    gated = {
        letter
        for letter in ("R1", "R2", "R4", "P6", "W1", "W2", "W3", "X3", "X4", "Y8")
        + tuple(f"Y{n}" for n in range(1, 8))
        if (
            ("if-disc", ("is", disc_roles.RIG_START_DISC))
            in [(s.verb, s.args[:2]) for s in _section_steps(letter)]
        )
    }
    assert len(gated) == 17, sorted(gated)
    said = [
        s.joined().lower()
        for s in steps
        if s.verb in ("log", "swap-disc", "abort-if-failed", "skip-rest-if-failed")
    ]
    for words in ("reference disc", "the police", "roots music", "every breath"):
        assert not [w for w in said if words in w], words
    picks = {s.joined() for s in steps if s.verb == "pick-release"}
    assert picks == {
        f"{derived_blocks.REFERENCE_RELEASE} or 1 600",  # E: the rig's, or the first
        "started 600",  # X7, Z17, X5: the release E chose
        "1 120",  # J: the same disc again after the cancel, whichever it is
    }, picks


def test_a_damaged_disc_is_secure_reread_while_it_is_still_in() -> None:
    """TASKS R277, R360 and R362, kept by R388: the damaged disc's part and its
    secure re-read run while it is in, with no disc change between them. The
    rig's own damaged disc re-reads tracks 1 to 17 (R360: a round of its track
    18 takes 11 to 12 hours), expecting three hours under the ordinary ceiling;
    any other damaged disc (N6) re-reads every track. Z16 still measures track
    18's stall on the rig's disc. N5 leaves debug logging on, Z17 checks it."""
    from platterpus.uiscript.runner import MAX_RIP_WAIT_S, OVERNIGHT_WORD

    run = _one_run_of_the_loop()

    def at(letter: str) -> int:
        return next(
            i
            for i, s in enumerate(run)
            if s.verb == "log" and s.joined().startswith(f"--- {letter}. ")
        )

    z2, n5 = at("Z2"), at("N5")
    assert not [s for s in run[z2:n5] if s.verb in ("swap-disc", "next-disc")]
    n3 = _section_steps("N3")
    verbs = [s.verb for s in n3]
    selections = [s.args for s in n3 if s.verb == "select-tracks"]
    assert verbs.count("rip") == 1 and selections == [("1-17",)], selections
    assert verbs.index("select-tracks") < verbs.index("rip")
    waits = [s.args for s in n3 if s.verb == "wait-for-rip"]
    assert waits == [("10800",)], "it expects three hours, under the ordinary ceiling"
    assert int(waits[0][0]) < MAX_RIP_WAIT_S and OVERNIGHT_WORD not in waits[0]
    assert "cancel-rip" not in verbs and "cyanrip-timeout" not in verbs
    assert ("set", ("rip_goal", "archival")) in [(s.verb, s.args) for s in n3]
    said = [s.joined() for s in n3 if s.verb == "log"]
    assert any("tracks 1 to 17 only" in line and "R360" in line for line in said)
    n6 = _section_steps("N6")
    assert [s.args for s in n6 if s.verb == "select-tracks"] == [("all",)]
    assert ("set", ("rip_goal", "archival")) in [(s.verb, s.args) for s in n6]
    assert "expect-verification" in [s.verb for s in n6]
    z16 = [s.joined() for s in _section_steps("Z16") if s.verb == "cyanrip"]
    assert any("--stall-secs 2" in line and "-l 18" in line for line in z16), z16
    n5 = [(s.verb, s.joined()) for s in _section_steps("N5")]
    assert ("set", "debug_logging off") not in n5, n5
    assert any(v == "log" and "debug logging stays" in line for v, line in n5)
    z17 = [(s.verb, s.joined()) for s in _section_steps("Z17")]
    assert ("expect", "debug_logging on") in z17, z17
    steps = _full_steps()
    offs = [
        i
        for i, s in enumerate(steps)
        if (s.verb, s.joined()) == ("set", "debug_logging off")
    ]
    q = next(i for i, s in enumerate(steps) if s.source.startswith("log --- Q."))
    assert offs and min(offs) > q, "debug logging goes off only in Q, at the end"


def test_the_unknown_disc_part_holds_each_rip_and_z17_asks_for_the_start_disc() -> None:
    """TASKS R277, kept by R388: the unknown-disc part rips twice, each rip held
    (never run) if the disc is not ready to rip as unknown, and stops nothing;
    Z17 asks for the disc the run started with, picks the release E chose, and
    stops the run if it never came (every rip after it is about it)."""
    z11 = [s.verb for s in _section_steps("Z11") if s.verb != "run-size"]
    assert z11[:3] == ["if-disc", "rescan", "answer-dialog"], z11
    for letter in ("Z12", "Z13"):
        body = _section_steps(letter)
        verbs = [s.verb for s in body]
        rip = verbs.index("rip")
        held = verbs[:rip]
        assert "expect-unidentified" in held and "skip-rest-if-failed" in held
    z17 = [s for s in _section_steps("Z17") if s.verb not in ("log", "run-size")]
    assert z17[0].verb == "swap-disc" and z17[0].args[1] == "back", z17[0]
    assert [s.verb for s in z17[1:4]] == [
        "pick-release",
        "expect-tracks",
        "abort-if-failed",
    ]
    assert z17[1].args[0] == "started"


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
    asked = 0
    for step in _full_steps():
        if step.verb == "run-size":
            declared = step.args[0]
        if step.verb in ("swap-disc", "next-disc"):
            asked += 1
            for size in (run_sizes.STANDARD, run_sizes.QUICK):
                assert not run_sizes.includes(size, declared), step.source
    assert asked >= 7, "floor: the loop's six asks and Z17's were read"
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
    Full run's U probe's name, and is `capstart` in the Full run.

    TASKS R388: the disc loop's parts are read from ONE run of it. A label in
    a part a need gates is used on one disc at most (no need is filled twice),
    and a label each disc needs carries the run's own (`disc1`, `disc2`, …),
    which the second half holds."""
    steps = [s for s in _full_steps() if not re.match(r"\[disc[2-9]\] ", s.source)]
    loop = [s for s in _full_steps() if s.source.startswith("[disc")]
    for verb in ("record-drive-speed", "record-kernel-log", "snapshot"):
        per_run = {
            s.args[0] for s in loop if s.verb == verb and s.args[0].startswith("disc")
        }
        assert len(per_run) >= 6, (verb, per_run)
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
        # The spec's replacements, then this cut's own (TASKS R388), undone.
        own = {new: old for old, new in cut.replace}
        body = [own.get(ln, ln) for ln in (replaced.get(ln, ln) for ln in section)]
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
