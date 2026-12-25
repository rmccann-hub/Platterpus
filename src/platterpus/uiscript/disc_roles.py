"""What the Full acceptance run asks for, by what each disc IS (TASKS R388).

**Why** (the owner, 2026-12-19): *"other users will not have the exact same disks
as me. so instead of saying reference or such, give generic names and ask for '2
disks in a set, in a row', '1 disk that was burned if you have it' (a CD-R), etc. keep it
generic, but specific to what you need ... do not ask for specific disk, as not all
people have that."* And the same day: *"we are doing a lot of cd rotation here, try
to amalgomize what you can into one and keep the test as easy and simple as
possible"*. Until then the run asked for the owner's own discs by title (the
Police album, then the damaged disc of *Roots Music*), in a fixed order, and put
the first one back twice.

**What this module is.** The catalogue of NEEDS (each with a generic name, the
plain request a person reads, why the run wants it, whether it is required, and
the property a disc must have to fill it), a classifier that says which open
needs a disc fills from what the app already knows about it, and a ledger that
keeps, across one run, which disc filled which need (``uiscript/disc_ledger.py``,
with the summary the transcript renders). The verbs that read the window and
feed both are ``uiscript/disc_need_verbs.py``.

**The owner's four decisions of 2026-12-19, and where each lives:**

1. The run's own discs are asked for by what they are, never by title. The
   steps written for the owner's drive and discs stay, as RIG sections that run
   only on a disc this rig recognises by its MusicBrainz disc ID
   (:data:`RIG_DISCS`); anyone else's run declines them, recorded, not failed.
2. One disc fills every need it meets (``disc_ledger.NeedLedger.assign``): a CD-R of
   one's own recordings is both "a CD-R you burned" and "a disc MusicBrainz does
   not know", and every part for both runs while it is in.
3. A new, optional need: two discs from the same set, one straight after the
   other (:data:`NEED_SET`), filled by two discs in a row of one release with
   different disc numbers.
4. Any order: the run asks for "another disc" and lists what it still wants.

**Tri-state honesty.** Each fact says HOW it is known (:data:`MEASURED`,
:data:`OFFERED`, :data:`RECOGNISED` or :data:`NOT_DETERMINED`). "A CD-R" is
measured (the drive's own current profile, which the fork's ``cyanrip -I``
prints as ``Recordable:``). "Damaged" cannot be measured before the disc is read
the slow way, so it is either RECOGNISED (this rig's own damaged disc) or OFFERED
(the person clicked *This disc is damaged* in the console); a disc nobody marked
is "not offered", never "measured undamaged".

Pure and Qt-free. Nothing here raises; every function returns.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.parsers.rip_log import (
    DRIVE_FACT_NOT_PRESENT,
    RECORDABLE_CDR,
    RECORDABLE_CDROM,
    RECORDABLE_CDRW,
)

# --- The needs ----------------------------------------------------------------

#: The disc the run starts with: required, and the one most of the run reads.
NEED_START: Final[str] = "start"
#: A disc MusicBrainz does not know (the unknown-album path).
NEED_UNKNOWN: Final[str] = "unknown"
#: A CD-R or CD-RW (the drive's recordable-disc answer, end to end).
NEED_CDR: Final[str] = "cdr"
#: A scratched or damaged disc (the secure re-read where it matters).
NEED_DAMAGED: Final[str] = "damaged"
#: Two discs of one set, one straight after the other (disc number and total).
NEED_SET: Final[str] = "set"


@dataclass(frozen=True)
class Need:
    """One thing the run asks for, in the words a person reads."""

    key: str
    #: Short, for a list: "a disc MusicBrainz does not know".
    name: str
    #: The plain request, a whole sentence.
    request: str
    #: Why the run wants it, in a few words.
    why: str
    required: bool
    #: The property a disc must have to fill it, as a person reads it.
    test: str


#: Every need, in the order the console lists them. No title and no "reference
#: disc" anywhere in these words: a person reads them, and their discs are not
#: the owner's (`tests/test_disc_roles.py` holds that).
NEEDS: Final[tuple[Need, ...]] = (
    Need(
        NEED_START,
        "the disc you start with",
        "A CD that MusicBrainz knows, with at least 5 tracks, in the drive when "
        "you start (one AccurateRip knows too lets every accuracy check give a "
        "verdict).",
        "most of the run rips and re-reads this disc",
        True,
        "MusicBrainz knows it and it has at least 5 tracks",
    ),
    Need(
        NEED_UNKNOWN,
        "a disc MusicBrainz does not know",
        "A disc MusicBrainz does not know, if you have one (a CD-R of your own "
        "recordings is the surest).",
        "the run rips two of its tracks as an unknown album",
        False,
        "MusicBrainz offers no release for it, and it has at least 2 tracks",
    ),
    Need(
        NEED_CDR,
        "a CD-R you burned",
        "A CD-R you burned, if you have one.",
        "the run checks that the drive and the rip's report both say it is a "
        "recordable disc",
        False,
        "the drive's own answer for the disc in it is CD-R or CD-RW",
    ),
    Need(
        NEED_DAMAGED,
        "a scratched or damaged disc",
        "A scratched or damaged disc, if you have one: click 'This disc is "
        "damaged' in the test console before you close the tray on it.",
        "the run reads it with the secure re-read and records what the drive does",
        False,
        "you marked it as damaged in the console, or it is this rig's own damaged disc",
    ),
    Need(
        NEED_SET,
        "two discs from the same set, one after the other",
        "Two discs from the same set (disc 1 and disc 2 of one album, say), one "
        "straight after the other, if you have a set.",
        "the run checks each disc's number, the set's total, and that both carry "
        "the same album name",
        False,
        "two discs in a row of one MusicBrainz release that has two or more "
        "discs, each a different disc of it",
    ),
)

#: Key → need.
NEEDS_BY_KEY: Final[dict[str, Need]] = {need.key: need for need in NEEDS}

#: What the disc loop asks for: every need but the start disc's, in list order.
LOOP_NEEDS: Final[tuple[str, ...]] = tuple(
    need.key for need in NEEDS if need.key != NEED_START
)

#: The fewest tracks the disc the run starts with may have: the run selects
#: tracks 1 to 3 in several sections, and five leaves room.
START_MIN_TRACKS: Final[int] = 5
#: The fewest tracks the unknown-album part needs: it rips tracks 1 and 2.
UNKNOWN_MIN_TRACKS: Final[int] = 2

# --- How a fact is known -------------------------------------------------------

#: Read by the app or the ripper from the disc or from MusicBrainz.
MEASURED: Final[str] = "measured"
#: Said by the person, in the console.
OFFERED: Final[str] = "offered"
#: This rig's own disc, by its MusicBrainz disc ID (:data:`RIG_DISCS`).
RECOGNISED: Final[str] = "recognised"
#: Nobody knows: never read as a "no".
NOT_DETERMINED: Final[str] = "not determined"

#: What MusicBrainz said about a disc.
MB_KNOWN: Final[str] = "known"
MB_UNKNOWN: Final[str] = "unknown"
#: It lists the disc, and nobody chose which release it is (TASKS R434).
MB_NOT_CHOSEN: Final[str] = "listed, none chosen"
MB_NOT_DETERMINED: Final[str] = "not determined"


# --- This rig's own discs -------------------------------------------------------


@dataclass(frozen=True)
class RigDisc:
    """A disc this rig knows by its MusicBrainz disc ID, and what it is to the rig.

    ``role`` is what the rig's own sections were written for; ``damaged`` says
    the disc is known (RECOGNISED) to be damaged. Never shown as a request: a
    person is asked for discs by what they are, and these only decide whether a
    rig section runs on the disc that was put in.
    """

    disc_id: str
    role: str
    damaged: bool = False


#: The disc the owner starts every run with (its release is the club pressing
#: `d14a7546-815b-43c6-8af6-35cff6cee1d0`, the owner's choice of 2026-11-05;
#: 14 tracks; `docs/test-plan.md` names it). The fork's open drive rows (HW-25,
#: HW-8/9/28/31) read its tracks 3 and 5, which this drive reads oddly.
RIG_START_DISC: Final[str] = "pNtImOkdBm9RMBIalzx0w9cfsYY-"
#: The owner's damaged disc: disc 1 of a four-disc set, 18 tracks, track 18 the
#: damaged read (evidence `round30oct04full.log`: `DiscID: zxtbw2Jg…`, `-c 1/4`,
#: release `53d0f596-95a3-4e60-b4aa-09f5f7532b1e`; `docs/eac-parity.md` E6).
RIG_DAMAGED_DISC: Final[str] = "zxtbw2JgJ.kZBiyIcKOQvn2ZTUM-"
#: The release the owner's start disc is ripped as, preferred where the disc
#: offers it, so the owner's runs stay comparable with every run before them.
RIG_START_RELEASE: Final[str] = "d14a7546-815b-43c6-8af6-35cff6cee1d0"

RIG_DISCS: Final[dict[str, RigDisc]] = {
    RIG_START_DISC: RigDisc(RIG_START_DISC, "this rig's own start disc"),
    RIG_DAMAGED_DISC: RigDisc(RIG_DAMAGED_DISC, "this rig's own damaged disc", True),
}


def rig_disc(disc_id: str) -> RigDisc | None:
    """The rig's own disc with this ID, or ``None``. Never raises."""
    return RIG_DISCS.get(disc_id) if isinstance(disc_id, str) else None


# --- What is known about one disc ------------------------------------------------


@dataclass(frozen=True)
class Fact:
    """One property of a disc: its value, how it is known, and in words.

    ``value`` is ``None`` when it is not determined: never a "no".
    """

    value: bool | None
    how: str
    said: str

    def as_dict(self) -> dict[str, object]:
        return {"value": self.value, "how": self.how, "said": self.said}


@dataclass(frozen=True)
class DiscFacts:
    """What the app concluded about the disc in the drive, read off the window.

    Every field is a fact some other part of the app already settled: the disc
    ID and track count from the app's own disc read, the MusicBrainz answer from
    the lookup that read started, the release's medium position and count from
    the release detail, and the drive's recordable answer from the ``cyanrip
    -I`` probe the run made of this disc. ``offered_damaged`` is the person's.
    """

    disc_id: str
    tracks: int
    musicbrainz: str
    release_id: str = ""
    title: str = ""
    disc_number: int | None = None
    total_discs: int | None = None
    #: The parser's state for the probe's ``Recordable:`` line
    #: (``parsers.rip_log.RECORDABLE_*``), or ``""`` when no probe was read.
    recordable: str = ""
    offered_damaged: bool = False

    def described(self) -> str:
        """ "Album title, disc ID …, 14 tracks": the disc as a person reads it."""
        if self.musicbrainz == MB_KNOWN and self.title:
            name = self.title
            if self.total_discs and self.total_discs > 1 and self.disc_number:
                name += f" (disc {self.disc_number} of {self.total_discs})"
        elif self.musicbrainz == MB_UNKNOWN:
            name = "a disc MusicBrainz does not know"
        elif self.musicbrainz == MB_NOT_CHOSEN:
            name = "a disc MusicBrainz lists, with no release chosen"
        else:
            name = "a disc MusicBrainz gave no answer about"
        disc = self.disc_id or "not identified"
        return f"{name}, disc ID {disc}, {self.tracks} tracks"

    def as_dict(self) -> dict[str, object]:
        return {
            "disc_id": self.disc_id,
            "tracks": self.tracks,
            "musicbrainz": self.musicbrainz,
            "release_id": self.release_id,
            "title": self.title,
            "disc_number": self.disc_number,
            "total_discs": self.total_discs,
            "recordable": self.recordable,
            "offered_damaged": self.offered_damaged,
            "described": self.described(),
            "facts": {key: fact.as_dict() for key, fact in facts_of(self).items()},
        }


def recordable_from_probe(output: str) -> str:
    """The drive's ``Recordable:`` answer in a ``cyanrip -I`` probe's output.

    The parser's state (``cdr``, ``cdrw``, ``cdrom``, ``unknown`` or
    ``unrecognised``), or ``""`` when the output carries no such line (an
    upstream build, or a probe that never reached the disc): not determined,
    never "pressed". The output is external input, so it goes through the one
    parser of cyanrip's output, which never raises.
    """
    if not isinstance(output, str) or not output:
        return ""
    state = parse_cyanrip_log(output).ripping_info.recordable
    return "" if state == DRIVE_FACT_NOT_PRESENT else str(state)


def cdr_fact(recordable: str) -> Fact:
    """Is the disc a CD-R or CD-RW? MEASURED from the drive's own profile."""
    if recordable in (RECORDABLE_CDR, RECORDABLE_CDRW):
        name = "CD-RW" if recordable == RECORDABLE_CDRW else "CD-R"
        return Fact(True, MEASURED, f"the drive's profile says {name}")
    if recordable == RECORDABLE_CDROM:
        return Fact(False, MEASURED, "the drive's profile says a pressed CD (CD-ROM)")
    if not recordable:
        return Fact(None, NOT_DETERMINED, "no probe of this disc was read")
    return Fact(
        None,
        NOT_DETERMINED,
        f"the drive's answer was {recordable!r}, which says neither way",
    )


def damaged_fact(disc_id: str, offered: bool) -> Fact:
    """Is the disc damaged? Never MEASURED here: RECOGNISED, OFFERED, or not."""
    rig = rig_disc(disc_id)
    if rig is not None and rig.damaged:
        return Fact(True, RECOGNISED, f"{rig.role} (disc ID {disc_id})")
    if offered:
        return Fact(True, OFFERED, "you marked it as damaged in the console")
    return Fact(None, NOT_DETERMINED, "not marked as damaged (damage is not measured)")


def musicbrainz_fact(facts: DiscFacts) -> Fact:
    """Does MusicBrainz know the disc? MEASURED: the app asked it."""
    if facts.musicbrainz == MB_KNOWN:
        return Fact(True, MEASURED, f"MusicBrainz knows it ({facts.release_id})")
    if facts.musicbrainz == MB_UNKNOWN:
        return Fact(False, MEASURED, "MusicBrainz has no release for it")
    if facts.musicbrainz == MB_NOT_CHOSEN:
        said = "MusicBrainz lists it, and no release was chosen for it"
        return Fact(True, MEASURED, said)
    return Fact(None, NOT_DETERMINED, "MusicBrainz gave no answer in time")


def set_fact(facts: DiscFacts) -> Fact:
    """Is it one disc of a set? MEASURED from the MusicBrainz release."""
    if facts.musicbrainz != MB_KNOWN:
        return Fact(None, NOT_DETERMINED, "no MusicBrainz release, so no set")
    total, number = facts.total_discs, facts.disc_number
    if total is None or number is None:
        return Fact(None, NOT_DETERMINED, "the release does not say which disc it is")
    if total >= 2:
        return Fact(True, MEASURED, f"disc {number} of {total} of its release")
    return Fact(False, MEASURED, "its release has one disc")


def facts_of(facts: DiscFacts) -> dict[str, Fact]:
    """Each property the needs test, with how it is known."""
    return {
        "musicbrainz": musicbrainz_fact(facts),
        "cdr": cdr_fact(facts.recordable),
        "damaged": damaged_fact(facts.disc_id, facts.offered_damaged),
        "set": set_fact(facts),
    }


def meets(key: str, facts: DiscFacts) -> tuple[bool, str]:
    """``(meets, why)``: does this disc have the property ``key`` asks for?

    For :data:`NEED_SET` it answers whether the disc is ONE disc of a set; a
    pair is the ledger's question (``disc_ledger.NeedLedger.assign``). Never raises.
    """
    if key == NEED_START:
        if facts.musicbrainz != MB_KNOWN:
            return False, musicbrainz_fact(facts).said
        if facts.tracks < START_MIN_TRACKS:
            return False, (
                f"it has {facts.tracks} tracks, and the run needs at least "
                f"{START_MIN_TRACKS}"
            )
        return True, f"MusicBrainz knows it and it has {facts.tracks} tracks"
    if key == NEED_UNKNOWN:
        if facts.musicbrainz != MB_UNKNOWN:
            return False, musicbrainz_fact(facts).said
        if facts.tracks < UNKNOWN_MIN_TRACKS:
            return False, f"it has {facts.tracks} track(s), and the part rips two"
        return True, "MusicBrainz has no release for it"
    if key == NEED_CDR:
        fact = cdr_fact(facts.recordable)
        return fact.value is True, fact.said
    if key == NEED_DAMAGED:
        fact = damaged_fact(facts.disc_id, facts.offered_damaged)
        return fact.value is True, fact.said
    if key == NEED_SET:
        fact = set_fact(facts)
        return fact.value is True, fact.said
    return False, f"no need called {key!r}"


def same_set(first: DiscFacts, second: DiscFacts) -> bool:
    """Two discs of one release, each a different disc of it. Never raises."""
    return bool(
        meets(NEED_SET, first)[0]
        and meets(NEED_SET, second)[0]
        and first.release_id
        and first.release_id == second.release_id
        and first.disc_number != second.disc_number
        and first.disc_id != second.disc_id
    )
