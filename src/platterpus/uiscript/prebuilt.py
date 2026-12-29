"""The pre-built tests: each one an ordered list of blocks, or one packaged script.

**The owner's design** (TASKS R188, 2026-11-17): one **Run tests…** screen,
where a person chooses a pre-built test, a hand-picked combination of blocks, or
a script file. This module is the first of those three: the list of pre-built
tests, each defined once, here, as data.

* **Full, Standard and Quick acceptance** are the same blocks, joined in the Full
  run's order, and run at three sizes (``uiscript/run_sizes.py``): the sizes
  were always cut from one file, and they still are. **Full also runs its
  extras** (TASKS R260, the owner's *"Everything, one run"*): every other
  pre-built test that uses the reference disc, once, cut from its own file
  (``uiscript/derived_blocks.py``) less what Full already does, and the parts
  that need another disc. **Since TASKS R388** those are one disc loop: it asks
  for every other disc the person has, in any order, says what it still wants
  (a disc MusicBrainz does not know, a CD-R, a damaged disc, two discs of one
  set), and runs every part a disc fills while it is in; a part nobody has a
  disc for is declined, not failed. **Every part that needs the person runs
  first** (TASKS R362, the owner's *"Your turns first"*: ``blocks.YOUR_TURNS``),
  then the disc the run started with runs the rest alone and the run ends by
  itself; Read-speed
  cap's console-close step, which ends a run, is its own test since. Each extra
  section is Full-size, so Standard and Quick decline them (and never ask for a
  disc), and their lists leave them out, so a person reads only what those
  sizes run.
* **Four bundles** (the owner's choice of all four, 2026-12-04): Drive tests,
  All discs census, Damaged disc and Short checks, each its tests' blocks
  joined, with setup once. The single tests ALL stay as they are, each its own
  file run whole: *"leave the single run options as they are"*.
* **The Quick check** is the Quick check's eight blocks.
* **Repeat rips ×5** is the three setup blocks, then
  ``run-block repeatrip ×5 as repeat`` and the comparisons that must hold across
  the five runs, each declared here in advance with its severity, as the owner
  asked (2026-11-17: *a block, a count and the comparison that must hold*). The
  Full acceptance run's own five repeat rips stay one fixed block, so Full's steps do not
  change (the owner, 2026-11-23).
* **The drive setup check** is the drive setup block with what it needs.
* **Every other packaged script** the owner may be told to run (the over-read
  probe among them, which R188 began with) is listed by its file, whole, until it
  is cut into blocks. Three leave the list, named in :data:`LEFT_OFF_THE_LIST`
  with why; their files stay, because docs and tests use them.

**Evidence is unchanged.** A run counts as evidence only when it is a Full-size
run of the Full test (or an unnamed hand run, which is what it was before), read
by :func:`platterpus.uiscript.run_sizes.counts_as_evidence`.

The owner's own scripts, and the check any chosen file passes, are
``uiscript/script_files.py``.

Pure and Qt-free. The only disk access is reading a small packaged file.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from platterpus.read_rate import ReadRate
from platterpus.uiscript import blocks, run_sizes
from platterpus.uiscript.find_script import packaged_scripts_dir

if TYPE_CHECKING:
    from platterpus.uiscript.run_lengths import ThisMachine

#: Packaged scripts that are NOT offered, each with why (TASKS R188). Their files
#: stay: documents and tests read them.
LEFT_OFF_THE_LIST: Final[dict[str, str]] = {
    "round08joint.txt": "a joint script of round 8, kept as the record of it",
    "police-rerip.txt": "one album's re-rip of 2026-08, the language's worked example",
    "track3abba.txt": "a one-off measurement of track 3, kept with its results",
}


@dataclass(frozen=True)
class Repeat:
    """A block run N times under one label, and what must hold across the runs.

    Each rule is an ``expect-repeats`` rule (``same-crc``, ``verified``,
    ``at-least K of N``). Its severity is declared here, before any run: every
    rule below is a FAIL when it does not hold, because each one is what the
    owner asked a repeat to prove.
    """

    block: str
    count: int
    label: str
    rules: tuple[str, ...]

    def script(self) -> str:
        """The lines that run it: one ``run-block`` and one check per rule."""
        lines = [f"run-block {self.block} ×{self.count} as {self.label}"]
        lines += [f"expect-repeats {self.label} {rule}" for rule in self.rules]
        return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class PrebuiltTest:
    """One pre-built test: its name, what a person reads, and what it runs."""

    name: str
    title: str
    #: One line saying what it is for and how long it takes.
    about: str
    size: str = run_sizes.FULL
    #: The blocks it runs, in order; empty for a whole packaged script.
    blocks: tuple[str, ...] = ()
    #: Repeats run after the blocks.
    repeats: tuple[Repeat, ...] = ()
    #: A packaged script run whole, for a test not yet cut into blocks.
    script_file: str = ""
    #: What its length cannot count, in words, said after it ("the damaged
    #: disc's hard tracks"). Its length itself is worked out (TASKS R263).
    uncounted: str = ""
    #: When to run it, one sentence (TASKS R290, gap G17). The User Guide's list
    #: of tests is built from :attr:`about` and this at render time
    #: (`help_content.prebuilt_test_lines`), so the Guide and the list cannot
    #: describe two different sets of tests.
    when: str = ""

    def duration_at(
        self, rate: ReadRate | None, machine: ThisMachine | None = None
    ) -> str:
        """How long it takes at ``rate`` (the rig's when None), worked out.

        From the run estimate of its own script (``uiscript/run_lengths.py``);
        with ``machine``, on the same inputs as the console's, so the two cannot
        disagree (TASKS R413). Never raises.
        """
        from platterpus.uiscript.run_lengths import duration_for

        text, problem = self.text()
        if problem:
            return "time not known yet (its script could not be read)"
        return duration_for(text, self.size, rate, self.uncounted, machine)

    @property
    def duration(self) -> str:
        """How long it takes at the test rig's speed: :meth:`duration_at`."""
        return self.duration_at(None)

    def run_titles(self) -> tuple[str, ...]:
        """What it runs, in order, by TITLE (never a block's internal name)."""
        if self.script_file:
            return (self.title,)
        names = [
            name
            for name in self.blocks
            # A smaller size declines the Full acceptance run's extras: not what it runs.
            if (self.size == run_sizes.FULL or name not in blocks.EXTRAS)
            and name not in blocks.UNTITLED
        ]
        # The Full run's turns for the person, all of them in a row, are ONE
        # entry (TASKS R362): it says where they fall, and eight titles made
        # Run tests' description two lines taller, over its 1,100 px height cap.
        turns = tuple(name for name in names if name in blocks.YOUR_TURNS)
        titles: list[str] = []
        for name in names:
            if turns == blocks.YOUR_TURNS and name in turns:
                if name == turns[0]:
                    titles.append(blocks.YOUR_TURNS_TITLE)
                continue
            titles.append(blocks.title_of(name))
        for repeat in self.repeats:
            titles.append(f"{blocks.title_of(repeat.block)} ×{repeat.count}")
        return tuple(titles)

    def block_names(self) -> tuple[str, ...]:
        """Every block it runs, for the report: blocks, then repeated ones."""
        return self.blocks + tuple(repeat.block for repeat in self.repeats)

    def text(self) -> tuple[str, str]:
        """``(script text, problem)``: what this test runs. Never raises."""
        if self.script_file:
            path = packaged_scripts_dir() / self.script_file
            try:
                return path.read_text(encoding="utf-8"), ""
            except (OSError, UnicodeDecodeError) as exc:
                return "", f"{self.title}: {path} could not be read: {exc}"
        joined, problem = blocks.joined_text(self.blocks)
        if problem:
            return "", problem
        return joined + "".join(repeat.script() for repeat in self.repeats), ""

    def packaged_path(self) -> Path | None:
        """The packaged file this test IS byte for byte, if it is one."""
        if self.script_file:
            return packaged_scripts_dir() / self.script_file
        for name, order in blocks.GENERATED_FILES.items():
            if self.blocks == order and not self.repeats:
                return packaged_scripts_dir() / name
        return None


#: The Full acceptance test's name: the one test whose Full-size run is evidence.
FULL_TEST: Final[str] = run_sizes.FULL_TEST_NAME

_REPEAT_FIVE: Final[Repeat] = Repeat("repeatrip", 5, "repeat", ("verified", "same-crc"))

#: The Drive tests bundle: Drive mode, Drive speed and Read-speed cap on the
#: reference disc, with setup once, and Read-speed cap's console-close step last.
DRIVE_TESTS: Final[tuple[str, ...]] = (
    blocks.NEED_RIPPER,
    blocks.NEED_OFFSET,
    blocks.NEED_REFERENCE,
    "drivemodetests",
    "drivespeedtests",
    "drivecaptests",
    "consoleclose",
)

#: The All discs census: the disc in the drive now, then each disc asked for.
ALL_DISCS_CENSUS: Final[tuple[str, ...]] = (
    blocks.NEED_RIPPER,
    "censushere",
    "censusloop",
)

#: What a test with the damaged disc's re-read cannot count (TASKS R263's
#: `uncounted`). The estimate prices every rip on the reference disc's fourteen
#: track lengths, so since TASKS R360 the re-read of tracks 1 to 17 (about an
#: hour on 2026-12-15) is left out of the figure, as the hard tracks always were.
_DAMAGED_UNCOUNTED: Final[str] = "the damaged disc's hour or more"

#: What the Full run cannot count of its disc loop (TASKS R388): the parts run
#: on whichever discs the person has, so a damaged disc's reads, if one is put
#: in, are said in words, as the damaged disc's always were.
_LOOP_UNCOUNTED: Final[str] = "a damaged disc's reads, an hour or more"

#: The Damaged disc bundle: everything that uses the damaged disc.
DAMAGED_DISC: Final[tuple[str, ...]] = (
    blocks.NEED_RIPPER,
    blocks.NEED_OFFSET,
    blocks.NEED_DAMAGED,
    "damagedtests",
    "damagedsecure",
)

#: Short checks: the Quick check, then Drive setup check, Disc ISRC and the
#: over-read probe, before the Quick check's own last two blocks.
SHORT_CHECKS: Final[tuple[str, ...]] = (
    *blocks.QUICK_ORDER[:-2],
    "drivesetup",
    "isrctests",
    "overreadtests",
    *blocks.QUICK_ORDER[-2:],
)

#: The New release, short test (TASKS R523): what only a drive can show of what a
#: release changed, before anyone starts the Full acceptance run.
NEW_RELEASE: Final[tuple[str, ...]] = (
    "newreleasestart",
    "fullbaseline",  # every setting at its shipped default, as the Full run starts
    blocks.NEED_RIPPER,
    blocks.NEED_OFFSET,
    blocks.NEED_DISC,
    "searchpress",
    "forcestop",
    *blocks.QUICK_ORDER[-1:],
)

#: Every pre-built test, in the order the screen lists them.
PREBUILT: Final[tuple[PrebuiltTest, ...]] = (
    PrebuiltTest(
        FULL_TEST,
        "Full acceptance",
        "First, for an hour or two, it asks for your other discs in any order "
        "and says what it still wants; then every test runs on the disc you "
        "started with, alone. The one run that counts as evidence.",
        run_sizes.FULL,
        blocks.FULL_ORDER,
        uncounted=_LOOP_UNCOUNTED,
        when="Before a release or a handshake close, when you can stay for its "
        "first hour or two with your other discs to hand.",
    ),
    PrebuiltTest(
        "fullonedisc",
        "Full acceptance, one disc",
        "Every test on the disc you start with, once, overnight, with no disc to "
        "change: the Full acceptance run without your other discs. Its last step "
        "is yours.",
        run_sizes.FULL,
        blocks.ONE_DISC_ORDER,
        when="Overnight when nobody can swap discs; it is not evidence.",
    ),
    PrebuiltTest(
        "standard",
        "Standard acceptance",
        "The Full acceptance run's sections that say whether a normal rip is right.",
        run_sizes.STANDARD,
        blocks.FULL_ORDER,
        when="After a change to how a rip is made, with an hour or two to spare.",
    ),
    PrebuiltTest(
        "quick",
        "Quick acceptance",
        "The Full acceptance run's quickest sections: does it still work?",
        run_sizes.QUICK,
        blocks.FULL_ORDER,
        when="After an update, to see that a rip still works, in under ten minutes.",
    ),
    # --- The four bundles (TASKS R260) ----------------------------------------
    PrebuiltTest(
        "drivetests",
        "Drive tests",
        "Drive mode, Drive speed and Read-speed cap on the reference disc, in one run; "
        "its last step is yours.",
        run_sizes.FULL,
        DRIVE_TESTS,
        when="With a new drive, or when its reads or speed seem to change from rip "
        "to rip.",
    ),
    PrebuiltTest(
        "allcensus",
        "All discs census",
        "The Disc census of every disc you have, in one run: it asks for each.",
        run_sizes.FULL,
        ALL_DISCS_CENSUS,
        when="When you want every disc you have measured, one after another.",
    ),
    PrebuiltTest(
        "damageddisc",
        "Damaged disc",
        "With the damaged disc in: Read-speed cap's damaged-disc test, then a secure "
        "re-read of tracks 1 to 17.",
        run_sizes.FULL,
        DAMAGED_DISC,
        uncounted=_DAMAGED_UNCOUNTED,
        when="When the damaged disc is to hand and the drive can be left most of a "
        "day.",
    ),
    PrebuiltTest(
        "shortchecks",
        "Short checks",
        "Quick check, Drive setup check, Disc ISRC and the over-read probe, in "
        "one run.",
        run_sizes.FULL,
        SHORT_CHECKS,
        when="Before a long run, to catch a setup problem in minutes.",
    ),
    PrebuiltTest(
        "newrelease",
        "New release, short test",
        "What only a drive can show of what changed: the eject button during a "
        "search, a Force stop, a rip after it, and the drive's speed. Stay for the "
        "first five minutes.",
        run_sizes.FULL,
        NEW_RELEASE,
        when="After updating Platterpus or cyanrip, before a Full acceptance run.",
    ),
    # --- The single tests, each as it was ------------------------------------
    PrebuiltTest(
        "quickcheck",
        "Quick check",
        "One track, graded like the Full acceptance run's rips, before you start one.",
        run_sizes.FULL,
        blocks.QUICK_ORDER,
        when="Just before a Full acceptance run, to see one rip come out right.",
    ),
    PrebuiltTest(
        "repeatrips",
        "Repeat rips ×5",
        "Five default whole-disc rips: every track verified in every run, and "
        "each track's CRC the same in all five.",
        run_sizes.FULL,
        blocks.BY_NAME[_REPEAT_FIVE.block].needs,  # not SETUP_ORDER: R265
        (_REPEAT_FIVE,),
        when="When rips of one disc seem to come out differently from run to run.",
    ),
    PrebuiltTest(
        "drivesetup",
        "Drive setup check",
        "Once per drive: its read offset, cyanrip's own offset finder, its cache, "
        "whether it reads slower when asked.",
        run_sizes.FULL,
        blocks.combination(("drivesetup",)),
        when="Once for each new drive, and again after its firmware changes.",
    ),
    # TASKS R137, part 2: the drive tests for a drive and a disc that are not
    # the test rig's. Built from blocks (`blocks.ANY_DRIVE_ORDER`), so its
    # file is generated and pinned like the Full acceptance run's.
    PrebuiltTest(
        "anydrive",
        "Any drive",
        "Your drive on any disc AccurateRip knows: what it declares, its offset "
        "and cache, a set speed, and three whole-disc rips compared.",
        run_sizes.FULL,
        blocks.ANY_DRIVE_ORDER,
        when="With a drive that is not the test rig's, to see how it reads and to "
        "send us its test bundle.",
    ),
    PrebuiltTest(
        "overreadprobe",
        "Over-read probe",
        "One bounded -O read of the last track, then of track 1.",
        script_file="overreadprobe.txt",
        when="When we ask you to: it tests whether the drive reads past the edges "
        "of the disc.",
    ),
    PrebuiltTest(
        "isrcdisc",
        "Disc ISRC",
        "For a disc whose sub-channel carries ISRCs: two tracks, with and "
        "without --prefer-disc-isrc.",
        script_file="isrcdisc.txt",
        when="With a disc whose tracks carry ISRCs, when we ask you to.",
    ),
    PrebuiltTest(
        "drivemode",
        "Drive mode",
        "Do tracks 3 and 5 read the same way every time? Twelve rips.",
        script_file="drivemode.txt",
        when="When a track reads differently from one rip to the next, or when we "
        "ask you to.",
    ),
    PrebuiltTest(
        "drivespeed",
        "Drive speed",
        "Does a set speed change track 3, or the drive's own cap? 18 rips.",
        script_file="drivespeed.txt",
        when="When a set read speed seems to change a rip, or when we ask you to.",
    ),
    PrebuiltTest(
        "drivecap",
        "Read-speed cap",
        "What moves the drive's read-speed cap: idle, cache probe, hard tracks, tray.",
        script_file="drivecap.txt",
        when="When the drive reads slower than it should, or when we ask you to.",
    ),
    # The damaged-disc part of Read-speed cap (our round 44 lap 2 S24; the fork's
    # HW-8, HW-22 and HW-3's last case). Its own test, not a second part of
    # drivecap.txt: a script cannot swap the disc, and each disc's run packs its
    # own bundle. The script's header says why its stop is the app's Cancel.
    PrebuiltTest(
        "drivecapdamaged",
        "Read-speed cap, damaged disc",
        "With the damaged disc: track 17 at -P 0 and with C2, 18 timed, one stop.",
        script_file="drivecapdamaged.txt",
        uncounted="the damaged disc's hard tracks, which can add hours",
        when="With the damaged disc in, when we ask you to.",
    ),
    # Read-speed cap's J, the Full acceptance run's last step until TASKS R362:
    # closing the console ends a run, and the Full run now ends by itself, so
    # the step is a short test of its own (the owner's "Your turns first").
    PrebuiltTest(
        "closeconsole",
        "Close the console mid-rip",
        "With the reference disc in, a rip starts and you close the test window "
        "while it reads (the fork's PP-13): two minutes if you close it.",
        run_sizes.FULL,
        blocks.CLOSE_CONSOLE_ORDER,
        when="Straight after a Full acceptance run, with the reference disc still "
        "in: it was that run's last step.",
    ),
    PrebuiltTest(
        "disccensus",
        "Disc census",
        "What one disc declares, and the drive's read-speed cap. Nothing ripped.",
        script_file="disccensus.txt",
        when="For any disc you want measured, and after a suspend, a restart and "
        "a power-off at the end of a Full acceptance run.",
    ),
    PrebuiltTest(
        "securereread",
        "Secure re-read",
        "The whole-disc secure re-read on its own: one disc, one rip.",
        script_file="securereread.txt",
        when="When a disc rips with errors and you want only the slow, careful read.",
    ),
    PrebuiltTest(
        "rigcancelandoverread",
        "Cancel and over-read",
        "The cancel path, the completed re-rip after it, and the PlainText fix.",
        script_file="rigcancelandoverread.txt",
        when="After a change to cancelling a rip, or when we ask you to.",
    ),
    PrebuiltTest(
        "unknowndisc",
        "Unknown-disc acceptance",
        "With a disc MusicBrainz does not know: the unknown-album path.",
        script_file="unknowndiscacceptance.txt",
        when="With a disc MusicBrainz does not know, such as a CD-R of your own.",
    ),
    PrebuiltTest(
        "walkthrough",
        "Walkthrough pictures",
        "Shoots the getting-started guide's pictures. Not acceptance evidence.",
        script_file="walkthrough.txt",
        when="When the getting-started guide's pictures need taking again, on a "
        "fresh account.",
    ),
)

#: Name → pre-built test.
PREBUILT_BY_NAME: Final[dict[str, PrebuiltTest]] = {t.name: t for t in PREBUILT}

#: The two sentences the screen shows for evidence, with their marks (WCAG:
#: status is never colour alone).
EVIDENCE_YES: Final[str] = "✓ Counts as evidence toward a version or a handshake close."
EVIDENCE_NO: Final[str] = "ⓘ Not evidence: only the whole Full acceptance run is."


def evidence_sentence(size: str, test_name: str) -> str:
    """What the screen says about evidence for this test at this size."""
    if run_sizes.counts_as_evidence(size, test_name):
        return EVIDENCE_YES
    return EVIDENCE_NO


def combination_test(chosen: Sequence[str]) -> PrebuiltTest:
    """A hand-picked combination as a test: setup once, then the ticked blocks."""
    names = blocks.combination(chosen)
    return PrebuiltTest(
        "combination",
        "Combination",
        "Your choice of built-in tests, in their fixed order.",
        run_sizes.FULL,
        names,
    )
