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
    # R267: F's and G2's comments, asking for the lock is not holding it.
    # Was a619549b….
    "drivecap.txt": "c5c7b0c769b16ddc037c27df8badf44c1ef130d096675d3e736471516389bb1b",
    "drivespeed.txt": "24ed1eca16c5e1e23bf05d026e30d071fc755801d5dc6c541ac9cfada2fde7a5",
    "drivemode.txt": "2776ac5041d24cc1e9742ede2bc4054b6662a6112dee3726c871aaa2c6d26ca0",
    "isrcdisc.txt": "493c5b9d65ef3a912128952acb7d87ebf3704c942d77034bad69b40114761f25",
    "overreadprobe.txt": "545e88d542713808783d9442a2576256e6327c863981acfb70df920fec524cb7",
    "rigcancelandoverread.txt": (
        "577798d3c292d89a643a39bda2b59e17b7fcbda2f1bfdbe93bde40e1654ceffc"
    ),
    "securereread.txt": "48bfb9489d88c69f698257229598182aaad1e2fecc0d0f026757ae8e3c523ed2",
    "disccensus.txt": "8c6f05647616f69dd7461070d270684d47208f2171e65ee3208c47b46a6c026f",
    "drivecapdamaged.txt": (
        "7ddc5f447ba8841cbd872cb1ff314d2f78a39a2ed22eae7ce32fd93072a3916e"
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
    "drivecap": "drivecaptests",
    "drivecapdamaged": "damagedtests",
    "disccensus": "censusloop",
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
        "standard",
        "quick",
        "drivetests",
        "allcensus",
        "damageddisc",
        "shortchecks",
        "unknowndisc",  # a disc MusicBrainz does not know
        "walkthrough",  # pictures for the guide; not evidence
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
    # The speed ends come after Read-speed cap's measurements, before U2.
    assert (
        order.index("drivecaptests")
        < order.index("driveedges")
        < order.index("drivespeedend")
    )


def test_full_runs_each_of_them_exactly_once() -> None:
    order = blocks.FULL_ORDER
    assert len(order) == len(set(order)), "a block twice"
    for block in IN_FULL.values():
        assert order.count(block) == 1, block


def test_what_full_already_did_is_really_there() -> None:
    joined = [s.joined() for s in _full_steps()]
    sources = [f"{s.verb} {s.joined()}".strip() for s in _full_steps()]
    for test, markers in DUPLICATES.items():
        for marker in markers:
            assert marker in sources or marker in joined, (test, marker)


def test_full_ends_with_q_then_the_swaps_then_the_console_close() -> None:
    text = (packaged_scripts_dir() / "fullacceptance.txt").read_text(encoding="utf-8")
    sections = [m.group(1) for line in text.splitlines() if (m := _HEADER.match(line))]
    q = sections.index("Q")
    assert sections[q + 1 :] == ["Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7", "Z9"]
    assert sections[-1] == "Z9", "closing the console ends the run: it is last"
    steps = _full_steps()
    swaps = [i for i, s in enumerate(steps) if s.verb == "swap-disc"]
    q_at = next(i for i, s in enumerate(steps) if s.source.startswith("log --- Q."))
    assert swaps and min(swaps) > q_at, "every swap comes after the reference disc"
    required = [steps[i] for i in swaps if "until-none" not in steps[i].args]
    census = [steps[i] for i in swaps if "until-none" in steps[i].args]
    assert len(required) == 1 and "damaged disc" in required[0].joined()
    assert len(census) == 20, "the census asks for up to twenty discs"
    last_rip = max(i for i, s in enumerate(steps) if s.verb == "rip")
    assert last_rip > max(swaps), "PP-13's rip is after every swap"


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
    assert set(prebuilt.PREBUILT_BY_NAME["full"].run_titles()) >= {
        blocks.title_of(b) for b in blocks.EXTRAS
    }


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
    assert len(folders) >= 30 and not [k for k, n in folders.items() if n > 1]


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
    assert ("select-tracks", "all") in verbs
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
