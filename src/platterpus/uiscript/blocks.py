"""The catalogue of test blocks: each one's name, title, and what it needs.

**Why blocks exist** (TASKS R188, the owner's design of 2026-11-17). The Full
acceptance run and the Quick check used to be two long files, and every other
test that wanted "a whole-disc rip" or "identify the disc" copied lines out of
them. The owner's rule: *each test exists once*. So both files are cut, at their
section headers, into blocks under ``rig_scripts/blocks/``, and every pre-built
test (``uiscript/prebuilt.py``) is an ordered list of block names. The two big
files are now **generated** from their blocks by ``scripts/emit_rig_scripts.py``
and are byte-identical to what they were, which ``tests/test_prebuilt_tests.py``
proves against hashes of the files as they stood at ``origin/main``.

**What a block declares.** Its name (the file stem, and what ``run-block``
takes), its title (what a person reads on the Run tests screen: never the
internal name, which the owner's review of the first build caught), and what it
needs set up first. A need is one of the SETUP blocks, ``needripper``,
``needoffset`` and ``needdisc`` (and, for the bundles of TASKS R260,
``needreference`` and ``needdamaged``), which a combination gets once each,
before the first block that needs it, and names in its list.

**Blocks cut from a single test** (TASKS R260): the Full acceptance run's
extras and the bundles' parts are cut from each single test's own file by
``uiscript/derived_blocks.py``, so the single test stays as it is and is still
where its steps are written.

**Where the files live.** Inside the package, next to the scripts they were cut
from, so an AppImage has them (``pyproject.toml``'s package-data line for
``rig_scripts/blocks/*.txt``). Reading one is a small local file read; nothing
here blocks for long, and nothing touches Qt.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus.uiscript.find_script import packaged_scripts_dir

#: The folder name under ``rig_scripts/``.
BLOCKS_DIR_NAME: Final[str] = "blocks"

#: The setup blocks, in the order a combination runs them. The last two are for
#: the drive tests, which need the reference disc by name, and for the Damaged
#: disc bundle (TASKS R260).
NEED_RIPPER: Final[str] = "needripper"
NEED_OFFSET: Final[str] = "needoffset"
NEED_DISC: Final[str] = "needdisc"
NEED_REFERENCE: Final[str] = "needreference"
NEED_DAMAGED: Final[str] = "needdamaged"
SETUP_ORDER: Final[tuple[str, ...]] = (
    NEED_RIPPER,
    NEED_OFFSET,
    NEED_DISC,
    NEED_REFERENCE,
    NEED_DAMAGED,
)

#: What each need reads as after "needs": one word each, so the longest tick-box
#: still fits a Steam Deck at 150% text; the Combination tab explains the words.
NEED_WORDS: Final[dict[str, str]] = {
    NEED_RIPPER: "ripper",
    NEED_OFFSET: "offset",
    NEED_DISC: "disc",
    NEED_REFERENCE: "reference",
    NEED_DAMAGED: "damaged",
}

#: Kinds of block. Only COMBINABLE ones are offered on the Combination tab.
KIND_FULL: Final[str] = "full"
#: A part of the Full acceptance run that Standard and Quick do not have: every
#: other pre-built test on the reference disc, then the disc swaps (TASKS R260).
KIND_EXTRA: Final[str] = "extra"
KIND_QUICK: Final[str] = "quick"
KIND_SETUP: Final[str] = "setup"
KIND_DRIVE: Final[str] = "drive"
KIND_REPEAT: Final[str] = "repeat"
#: A part only a pre-built bundle runs (TASKS R260).
KIND_PART: Final[str] = "part"
#: The one-disc Full acceptance run's own opening (the owner, 2026-12-09).
KIND_ONE_DISC: Final[str] = "onedisc"

#: The placeholder a repeatable block carries, replaced with each run's label.
LABEL_PLACEHOLDER: Final[str] = "(label)"


@dataclass(frozen=True)
class Block:
    """One test block: a file under ``rig_scripts/blocks/``, and what it needs."""

    name: str
    title: str
    kind: str
    #: Setup blocks this one needs, from :data:`SETUP_ORDER`.
    needs: tuple[str, ...] = ()
    #: Offered on the Combination tab.
    combinable: bool = False

    def needs_text(self) -> str:
        """``"(needs the ripper, a disc identified)"``, or ``""`` for none."""
        if not self.needs:
            return ""
        return "(needs " + ", ".join(NEED_WORDS[n] for n in self.needs) + ")"


_ALL: Final[tuple[str, ...]] = (NEED_RIPPER, NEED_OFFSET, NEED_DISC)
_RO: Final[tuple[str, ...]] = (NEED_RIPPER, NEED_OFFSET)
_RD: Final[tuple[str, ...]] = (NEED_RIPPER, NEED_DISC)
_OFFSET: Final[tuple[str, ...]] = (NEED_OFFSET,)
_REF: Final[tuple[str, ...]] = (NEED_RIPPER, NEED_OFFSET, NEED_REFERENCE)
_DAMAGED: Final[tuple[str, ...]] = (NEED_RIPPER, NEED_OFFSET, NEED_DAMAGED)

#: Every block, in the fixed order a combination runs them: setup, the drive
#: check, then the Full acceptance run's sections in its own order.
BLOCKS: Final[tuple[Block, ...]] = (
    Block(NEED_RIPPER, "Setup: the ripper answers", KIND_SETUP),
    Block(NEED_OFFSET, "Setup: the drive's read offset", KIND_SETUP),
    Block(NEED_DISC, "Setup: the disc identified", KIND_SETUP),
    Block(NEED_REFERENCE, "Setup: the reference disc", KIND_SETUP),
    Block(NEED_DAMAGED, "Setup: the damaged disc", KIND_SETUP),
    Block("drivesetup", "Drive setup check", KIND_DRIVE, _RD, combinable=True),
    # --- The Full acceptance run, cut at its section headers --------------
    Block("fullstart", "Full acceptance run: header and settings baseline", KIND_FULL),
    # The second half of that header, cut off so the one-disc run can carry its
    # own first half (R324); named once, by the half before it (`UNTITLED`).
    Block("fullbaseline", "Full acceptance run: settings baseline", KIND_FULL),
    Block("identity", "Identity: which ripper build", KIND_FULL, combinable=True),
    Block("settingsdialogs", "Settings and dialogs", KIND_FULL, combinable=True),
    Block("disc", "Disc identification", KIND_FULL, _OFFSET, combinable=True),
    Block("drivespeedstart", "Read-speed cap at the start", KIND_FULL, _RD, True),
    Block("wholedisc", "Whole-disc rip and its checks", KIND_FULL, _ALL, True),
    Block("overwrite", "Overwrite prompt", KIND_FULL, _ALL, combinable=True),
    Block("cancelrecovery", "Cancel and recovery", KIND_FULL, _ALL, True),
    Block("permutations", "Setting permutations", KIND_FULL, _ALL, True),
    Block("outputformats", "Output formats", KIND_FULL, _ALL, combinable=True),
    Block("presetsnaming", "Goal presets and naming", KIND_FULL, combinable=True),
    Block("secureread", "Secure re-read", KIND_FULL, _ALL, combinable=True),
    Block("offsetfinder", "Offset finder (cyanrip -f)", KIND_FULL, _ALL, True),
    Block("cacheprobe", "Cache probe", KIND_FULL, _RD, combinable=True),
    Block("nooffsetrefusal", "No-offset refusal", KIND_FULL, _RD, combinable=True),
    # V, U and U2 left the Combination tab in round 44 at a 1,100 px screen's
    # height cap; back since the boxes flow into columns (R256).
    Block("forcederrors", "cyanrip's own refusals", KIND_FULL, _RD, True),
    Block("deemphasis", "De-emphasis pair", KIND_FULL, _RO, combinable=True),
    Block("buildcomparison", "Build comparison", KIND_FULL, _ALL, True),
    Block("thermalcold", "Thermal: a cold start", KIND_EXTRA, _ALL),  # R265: a pair
    Block("repeatrips", "Five repeat rips", KIND_FULL, _ALL, combinable=True),
    Block("thermalheat", "Thermal: after a heat soak", KIND_EXTRA, _ALL),
    # The fork's T4 and T3 (round 45 lap 1 S28): a cache probe while hot, then
    # an hour awake with nothing reading and the same two tracks again.
    Block("thermalcool", "Thermal: an hour to cool", KIND_EXTRA, _ALL),
    # --- The Full acceptance run's own extras (TASKS R260) -----------------
    # Every other reference-disc test, once, cut from its own file
    # (`derived_blocks.py`), less what Full already does: Drive speed (its -S
    # may lower the drive's cap, R255) before Read-speed cap (whose tray cycles
    # then show whether a reload restores it); after R and before U2, so the cap at
    # the end, P4's pregap comparison and Q come after every reference-disc rip.
    # On the Combination tab too, with their setup (TASKS R263). R260 fitted only
    # Disc ISRC: the fit stopped widening AT the 1,100 px screen's height cap.
    # Since it settles below the cap (2f5a6663) all five fit, on every tab
    # (`tests/test_ui_opens_full_size.py`, 2026-12-04).
    Block("drivemodetests", "Drive mode", KIND_EXTRA, _ALL, True),
    Block("isrctests", "Disc ISRC", KIND_EXTRA, _ALL, True),
    Block("overreadtests", "Over-read probe", KIND_EXTRA, _ALL, True),
    Block("drivespeedtests", "Drive speed", KIND_EXTRA, _ALL, True),
    Block("drivecaptests", "Read-speed cap", KIND_EXTRA, _ALL, True),
    Block("driveedges", "Speed ends: -S 1 and -S 40", KIND_EXTRA, _ALL),
    Block("drivespeedend", "Read-speed cap at the end", KIND_FULL, _RD, True),
    Block("pregaps", "Pregap agreement", KIND_FULL, combinable=True),
    Block(
        "installation",
        "The installation and the app's health",
        KIND_FULL,
        combinable=True,
    ),
    Block("defaults", "Leave on defaults", KIND_FULL, _OFFSET, combinable=True),
    # After Q: the parts that need another disc, each asked for in the console
    # (`swap-disc`; R277 the re-read and Z10). Never on the Combination tab.
    # THE ORDER IS THE OWNER'S (2026-12-14, TASKS R356, "Reorder, longer wait"):
    # every swap the person attends first, in one evening (the census, then the
    # unknown disc), and the damaged disc LAST of the swaps, because its
    # whole-disc secure re-read runs overnight, up to sixteen hours, and nothing
    # after it needs a person until Z9 asks for the reference disc in the morning.
    Block("censusloop", "Disc census of every other disc", KIND_EXTRA),
    # The fork's A (round 45): the reference disc and the census's last disc in
    # turn, so a change of disc is measured apart from heat.
    Block("censusalternate", "The census, alternating discs", KIND_EXTRA),
    Block("unknownswap", "An unknown disc, asked for", KIND_EXTRA),
    Block("damagedswap", "The damaged disc, asked for", KIND_EXTRA),
    Block("damagedtests", "Read-speed cap, damaged disc", KIND_EXTRA, _DAMAGED),
    Block("damagedsecure", "Secure re-read of the damaged disc", KIND_EXTRA, _DAMAGED),
    # Read-speed cap's last section, LAST of all: closing the console ends the run.
    Block("consoleclose", "Close the console mid-rip (PP-13)", KIND_EXTRA, _REF),
    # --- The Quick check, cut the same way ---------------------------------
    Block("quickstart", "Quick check: header", KIND_QUICK),
    Block("quickidentity", "Quick check: the ripper", KIND_QUICK),
    Block("quickoffset", "Quick check: the read offset", KIND_QUICK),
    Block("quicksettings", "Quick check: the settings", KIND_QUICK),
    Block("quickdisc", "Quick check: the disc", KIND_QUICK),
    Block("quickrip", "Quick check: one track", KIND_QUICK),
    Block("quicknotcovered", "Quick check: what it does not cover", KIND_QUICK),
    Block("quickdefaults", "Quick check: back to defaults", KIND_QUICK),
    # --- For `run-block <name> ×N as <label>`; then the bundles' own parts ---
    Block("repeatrip", "One repeat rip", KIND_REPEAT, _ALL),
    Block("censusdisc", "One more census disc", KIND_REPEAT, (NEED_RIPPER,)),
    Block("unknowndisc", "An unknown disc, as an unknown album", KIND_REPEAT, _RO),
    Block(
        "censushere", "Disc census of the disc in the drive", KIND_PART, (NEED_RIPPER,)
    ),
    Block(
        "onediscstart",
        "Full acceptance run, one disc: header and settings baseline",
        KIND_ONE_DISC,
    ),
)

#: Name → block.
BY_NAME: Final[dict[str, Block]] = {block.name: block for block in BLOCKS}

#: The Full acceptance run, in order: joined, these ARE ``fullacceptance.txt``.
FULL_ORDER: Final[tuple[str, ...]] = tuple(
    block.name for block in BLOCKS if block.kind in (KIND_FULL, KIND_EXTRA)
)

#: The Full acceptance run's extras (TASKS R260): every section in them is
#: Full-size, so a Standard or Quick run declines them, and does not list them
#: as what it runs.
EXTRAS: Final[frozenset[str]] = frozenset(
    block.name for block in BLOCKS if block.kind == KIND_EXTRA
)

#: The parts of the Full acceptance run that ask for another disc: the one-disc
#: run leaves them out (the owner, 2026-12-09: *"split up full acceptance into the
#: primary which will be mutiple disks and such, and one that is 1 disk at a
#: time"*). Read by the test that holds the one-disc run to "no swap".
MULTI_DISC: Final[frozenset[str]] = frozenset(
    {"damagedswap", "damagedtests", "damagedsecure", "censusloop", "unknownswap"}
    | {"censusalternate"}
)

#: Blocks a test's "Runs, in order" line does not name: each is the second half
#: of a header the block before it already names (R324). Naming it too made the
#: line one entry longer and Run tests one line taller, at its height cap.
UNTITLED: Final[frozenset[str]] = frozenset({"fullbaseline"})

#: The one-disc Full acceptance run, in order: its own header, then every block
#: of the Full acceptance run after the Full run's header except
#: :data:`MULTI_DISC`. Joined, these ARE ``fullacceptanceonedisc.txt``.
ONE_DISC_ORDER: Final[tuple[str, ...]] = ("onediscstart",) + tuple(
    name for name in FULL_ORDER if name != "fullstart" and name not in MULTI_DISC
)

#: The Quick check, in order: joined, these ARE ``quickcheck.txt``.
QUICK_ORDER: Final[tuple[str, ...]] = tuple(
    block.name for block in BLOCKS if block.kind == KIND_QUICK
)

#: The generated files and the blocks each is joined from.
GENERATED_FILES: Final[dict[str, tuple[str, ...]]] = {
    "fullacceptance.txt": FULL_ORDER,
    "fullacceptanceonedisc.txt": ONE_DISC_ORDER,
    "quickcheck.txt": QUICK_ORDER,
}


def blocks_dir() -> Path:
    """Where the block files live. Pure: answers even if the folder is missing."""
    return packaged_scripts_dir() / BLOCKS_DIR_NAME


def block_path(name: str) -> Path:
    """The file of block ``name`` (which need not exist)."""
    return blocks_dir() / f"{name}.txt"


def block_text(
    name: str, override: Mapping[str, str] | None = None
) -> tuple[str | None, str]:
    """``(text, problem)``: the block's text, or ``None`` and why not. Never raises.

    ``override`` is text to use instead of a file: the generator renders the
    derived blocks and the Full acceptance run from them in one pass, before
    writing.
    """
    if name not in BY_NAME:
        return None, f"no block called {name!r}"
    if override is not None and name in override:
        return override[name], ""
    path = block_path(name)
    try:
        return path.read_text(encoding="utf-8"), ""
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"block {name!r} could not be read from {path}: {exc}"


def title_of(name: str) -> str:
    """A block's title for a person; the name itself only if it is unknown."""
    block = BY_NAME.get(name)
    return block.title if block is not None else name


def combinable_blocks() -> tuple[Block, ...]:
    """The blocks a person can tick on the Combination tab, in run order."""
    return tuple(block for block in BLOCKS if block.combinable)


def combination(chosen: Iterable[str]) -> tuple[str, ...]:
    """The blocks a combination runs: setup once each, then ``chosen`` in order.

    The order is the catalogue's, never the order the boxes were ticked: a
    block's place in the Full acceptance run is where its preconditions hold
    (the pregap check after every rip). Unknown and non-combinable names are
    dropped; the caller only ever passes ticked boxes, which are combinable by
    construction.
    """
    wanted = {name for name in chosen if name in BY_NAME and BY_NAME[name].combinable}
    needs = {need for name in wanted for need in BY_NAME[name].needs}
    return tuple(
        block.name
        for block in BLOCKS
        if block.name in wanted or (block.kind == KIND_SETUP and block.name in needs)
    )


def joined_text(
    names: Iterable[str], override: Mapping[str, str] | None = None
) -> tuple[str, str]:
    """``(text, problem)``: the named blocks' texts joined, in order.

    A block meant to be repeated has its :data:`LABEL_PLACEHOLDER` replaced with
    its own name, so it runs once under that label. ``problem`` is the first
    block that could not be read; the text is then ``""``.
    """
    parts: list[str] = []
    for name in names:
        text, problem = block_text(name, override)
        if text is None:
            return "", problem
        if BY_NAME[name].kind == KIND_REPEAT:
            text = text.replace(LABEL_PLACEHOLDER, name)
        parts.append(text)
    return "".join(parts), ""
