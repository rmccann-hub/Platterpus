"""``if-disc``: run the rest of a section only on the disc it was written for (R388).

**Why** (TASKS R388, the owner's decisions of 2026-12-19). The Full acceptance
run asks for discs by what they are, in any order, and one disc fills every need
it meets (``uiscript/disc_roles.py``). So each part of the run that needs a kind
of disc opens every one of its sections with a gate, and the gate declines the
rest of the section unless the disc in the drive is the one that part is for.
The steps written for the owner's own drive and discs (tracks 3 and 5 of their
start disc, which their drive reads oddly; tracks 17 and 18 of their damaged disc)
stay too, behind a gate that names the disc by its MusicBrainz disc ID: they run
on their discs and are declined on everyone else's, recorded, never failed.

**The grammar**, read by :func:`parse_gate`::

    if-disc fills <need>               the disc in the drive was given <need>
    if-disc is <disc id>[,<disc id>]   it is one of these discs (a rig section)
    if-disc not <disc id>[,<disc id>]  it is none of them (the rig's own
                                       version of the section runs instead)

and, after any of them, the words the transcript gives as the reason. A need is
one of ``disc_roles.LOOP_NEEDS``; a disc ID is a MusicBrainz disc ID (28
characters, ``disc_identity.MB_DISC_ID``), validated here, at the boundary, so a
mistyped ID is refused at its own line before the run and never quietly
declines every section it guards.

Pure and Qt-free; nothing here raises. The handler is
``uiscript/disc_need_verbs.py``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from platterpus.disc_identity import MB_DISC_ID
from platterpus.uiscript.disc_roles import LOOP_NEEDS, NEEDS_BY_KEY, rig_disc

#: The three forms.
FILLS: Final[str] = "fills"
IS: Final[str] = "is"
NOT: Final[str] = "not"
FORMS: Final[tuple[str, ...]] = (FILLS, IS, NOT)

#: The most disc IDs one gate may name: a rig has a handful of discs.
MAX_DISC_IDS: Final[int] = 8


@dataclass(frozen=True)
class Gate:
    """One parsed ``if-disc`` line."""

    form: str
    #: The need, for ``fills``.
    need: str = ""
    #: The disc IDs, for ``is`` and ``not``.
    disc_ids: tuple[str, ...] = ()
    #: The rest of the line: why the section is for that disc.
    reason: str = ""

    @property
    def part(self) -> str:
        """The part this gate's section belongs to, for the run's summary."""
        return self.need if self.form == FILLS else "rig"


def parse_gate(args: Sequence[str]) -> tuple[Gate | None, str]:
    """``(gate, problem)`` for the words after ``if-disc``. Never raises."""
    words = [str(word) for word in args]
    if len(words) < 2 or words[0].lower() not in FORMS:
        return None, (
            "write it as: if-disc fills <need> | is <disc id>[,<disc id>] | not "
            "<disc id>[,<disc id>] [reason]"
        )
    form, value, reason = words[0].lower(), words[1], " ".join(words[2:]).strip()
    if form == FILLS:
        need = value.lower()
        if need not in LOOP_NEEDS:
            known = ", ".join(LOOP_NEEDS)
            return None, f"{value!r} is not a need the run asks for: one of {known}"
        return Gate(FILLS, need=need, reason=reason), ""
    ids = tuple(part for part in value.split(",") if part)
    if not ids or len(ids) > MAX_DISC_IDS:
        return None, f"name 1 to {MAX_DISC_IDS} disc IDs, separated by commas"
    bad = [disc for disc in ids if not MB_DISC_ID.match(disc)]
    if bad:
        return None, (
            f"{bad[0][:40]!r} is not a MusicBrainz disc ID (28 characters of "
            "letters, digits, '.' and '_', ending in '-')"
        )
    return Gate(form, disc_ids=ids, reason=reason), ""


def decide(
    gate: Gate,
    disc_in_drive: str,
    filled_here: bool,
) -> tuple[bool, str]:
    """``(runs, words)``: does the section run on the disc in the drive? Pure.

    ``disc_in_drive`` is the window's disc ID (``""`` when none is identified);
    ``filled_here`` says the run gave ``gate.need`` to the disc in the drive (the
    caller checks the disc ID too, so a disc changed since is never taken for
    the one that was classified).
    """
    if gate.form == FILLS:
        need = NEEDS_BY_KEY[gate.need].name
        if filled_here:
            return True, f"this disc is {need}: this section runs"
        return False, f"this section is for {need}, and the disc in the drive is not it"
    named = ", ".join(_named(disc) for disc in gate.disc_ids)
    if not disc_in_drive:
        return False, f"no disc is identified, so it is not {named}"
    inside = disc_in_drive in gate.disc_ids
    if gate.form == IS:
        if inside:
            return True, f"the disc in the drive is {_named(disc_in_drive)}: it runs"
        return False, (
            f"this section is for {named}, and the disc in the drive is {disc_in_drive}"
        )
    if inside:
        return False, (
            f"the disc in the drive is {_named(disc_in_drive)}, which has its own "
            "version of this section"
        )
    return True, f"the disc in the drive is not {named}: this section runs"


def _named(disc_id: str) -> str:
    """ "this rig's own damaged disc (disc ID …)", or the ID alone."""
    rig = rig_disc(disc_id)
    return f"{rig.role} (disc ID {disc_id})" if rig else f"disc {disc_id}"
