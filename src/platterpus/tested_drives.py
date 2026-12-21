# SPDX-License-Identifier: GPL-3.0-only
"""The drives the Platterpus project has tested, and what to say about the rest.

**Why this exists (PLANNING.md KDD-53, the owner's word of 2026-12-21).** *"We
can't know what we don't know, like other drives."* Every hardware result in
this project comes from one drive on one machine (``docs/eac-parity.md`` Part F
row 29), and no screen said so: a person with another drive met an app that
looked as sure of their drive as of ours. Drive setup now says, when it
finishes on a drive not listed here, that we have not tested it and how to
tell us how it behaves (Help → Report a problem → Report this drive).

**What counts as tested.** A drive the project has run its Full acceptance run
on, named as the drive answers INQUIRY (vendor, then model). Today that is the
one rig drive, which ``uiscript/run_lengths.RIG_MODEL`` names too, for its
speed. Add a drive here only when a Full acceptance run on it has been filed.

Pure, Qt-free, never raises.
"""

from __future__ import annotations

from typing import Final

#: Vendor and model, as the drive answers INQUIRY. Compared after
#: :func:`_normalised`, so the double space some drives pad with does not count.
TESTED_DRIVES: Final[tuple[str, ...]] = ("PIONEER BD-RW BDR-209D",)

#: What drive setup says when it finishes on a drive not in :data:`TESTED_DRIVES`.
#: Plain text; the ``ⓘ`` says it is information, not a fault, without colour.
UNTESTED_DRIVE_LINE: Final[str] = (
    "ⓘ This drive hasn't been tested by the Platterpus project yet. "
    "Help → Report a problem → Report this drive tells us how it behaves."
)


def _normalised(name: str) -> str:
    """``"PIONEER  BD-RW   BDR-209D "`` → ``"pioneer bd-rw bdr-209d"``."""
    return " ".join(name.split()).casefold()


_TESTED: Final[frozenset[str]] = frozenset(_normalised(d) for d in TESTED_DRIVES)


def is_tested(vendor_model: str) -> bool | None:
    """Whether the project has tested this drive; ``None`` when it is not named.

    Tri-state: a drive we cannot name is "not determined", never "untested".
    The firmware is not compared: a tested model on other firmware is still the
    model we know best, and naming it untested would be noise.
    """
    name = _normalised(vendor_model or "")
    if not name:
        return None
    return name in _TESTED


def untested_line(vendor_model: str) -> str:
    """:data:`UNTESTED_DRIVE_LINE` for a named drive we have not tested, else ``""``."""
    return UNTESTED_DRIVE_LINE if is_tested(vendor_model) is False else ""
