# SPDX-License-Identifier: GPL-3.0-only
"""Three column-0 rows ``.37`` adds to cyanrip's log: where, the tray, and a tag.

The fork's ``.37`` (``cyanrip@a815ed3``) prints three new kinds of line our log
parser reads (our round 44 lap 4 S9); ``.35`` and ``.36`` print none of them, so
an older log reads as "not present", never as a negative:

* **``Output folder:  <path>``** (their round 44 lap 3 S23), after ``Rip
  completed:``, one line per output format whose folder the rip wrote into, in
  ``-o``'s order (``cyanrip@a815ed3:src/cyanrip_log.c:1818-1836``). The path is
  escaped as every logged value is. A rip that wrote no folder, ``-I`` and a
  refusal print none. Read as the folder each format wrote; the app still finds
  its files where it always has (:mod:`platterpus.workers.rip_worker`), so this
  is the record's statement, kept beside ours.
* **``Tray lock:      <value>``** (their lap 3 S18, the forms in their lap 5 S5),
  a header row printed only under ``--lock-tray``
  (``cyanrip@a815ed3:src/cyanrip_log.c:1503-1511``, the wordings
  ``src/drive_caps.c:129-166``): ``held by cyanrip (--lock-tray)``, or ``not
  held: <reason>``, the reason one of the drive's sense (key, ASC and ASCQ, or
  raw bytes), libcdio's message with no sense data or with sense not read on
  this platform, or ``a disc image has no tray``.
* **``Naming scheme: {<tag>} has no value in this rip's tags, so it is written as
  "<tag>".``** (their lap 3 S29, ``cyanrip@a815ed3:src/naming.c:347-348``), once
  per scheme and tag. A warning: the rip went on. Our names come from our own
  templates and tags we always send, so an app rip should never print it; if one
  does, the defect is ours (our lap 4 S12), and the rip's messages show it.

Pure, Qt-free, never raises; ``tests/test_round44_dot37_lines.py`` holds every
form on the fork's exact text, with a never-raises property for each reader.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Final

from platterpus import diagnostics
from platterpus.ripper_line_wordings import naming_scheme_tag

log = logging.getLogger(__name__)

#: ``Output folder:`` and its path (two spaces after the colon, as the header's
#: other rows align; any run of blanks is accepted). Greedy, with no trailing
#: ``\s*`` against a lazy group (that pairing is quadratic on a run of blanks):
#: trailing blanks are stripped by the reader instead.
OUTPUT_FOLDER_LINE: Final[re.Pattern[str]] = re.compile(
    r"^Output folder:[ \t]+(?P<path>\S[^\n]{0,4095})$"
)
#: ``Tray lock:`` and its value, read the same way.
TRAY_LOCK_LINE: Final[re.Pattern[str]] = re.compile(
    r"^Tray lock:[ \t]+(?P<value>\S[^\n]{0,500})$"
)
#: The naming-scheme warning, matched by :func:`ripper_line_wordings.naming_scheme_tag`;
#: this cheap prefix is the row's key in the parser's tables.
NAMING_SCHEME_LINE: Final[re.Pattern[str]] = re.compile(r"^Naming scheme: \{")

#: The tray was locked: cyanrip holds it shut until it exits.
TRAY_LOCK_HELD: Final[str] = "held"
#: The lock was asked for and not held; ``reason`` says why, in cyanrip's words.
TRAY_LOCK_NOT_HELD: Final[str] = "not_held"
#: A ``Tray lock:`` value in a wording this build does not know, kept as ``reason``.
TRAY_LOCK_UNRECOGNISED: Final[str] = "unrecognised"
#: No ``Tray lock:`` row: the rip did not ask (no ``--lock-tray``), or an older
#: build. Never "not held": nothing was asked.
TRAY_LOCK_NOT_PRESENT: Final[str] = "not_present"
#: Every state :class:`TrayLock` can hold.
TRAY_LOCK_STATES: Final[frozenset[str]] = frozenset(
    {TRAY_LOCK_HELD, TRAY_LOCK_NOT_HELD, TRAY_LOCK_UNRECOGNISED, TRAY_LOCK_NOT_PRESENT}
)

_HELD_TEXT: Final[str] = "held by cyanrip (--lock-tray)"
_NOT_HELD_PREFIX: Final[str] = "not held: "
#: SPC's fixed and descriptor sense, as ``crip_tray_lock_text`` prints both.
_SENSE: Final[re.Pattern[str]] = re.compile(
    r"\(sense key (?P<key>[0-9A-F])h, ASC (?P<asc>[0-9A-F]{2})h, "
    r"ASCQ (?P<ascq>[0-9A-F]{2})h\)"
)


@dataclass(frozen=True)
class TrayLock:
    """What the ``Tray lock:`` row says; :data:`TRAY_LOCK_NOT_PRESENT` without one."""

    state: str = TRAY_LOCK_NOT_PRESENT
    #: cyanrip's reason after ``not held: ``, or an unrecognised value (bounded);
    #: "" when held or not present.
    reason: str = ""
    #: The drive's sense key, ASC and ASCQ where the reason gives SPC's form.
    sense_key: int | None = None
    asc: int | None = None
    ascq: int | None = None


def read_tray_lock(value: object) -> TrayLock:
    """Read a ``Tray lock:`` value. Never raises (a parser of external output)."""
    if not isinstance(value, str):
        return TrayLock(TRAY_LOCK_UNRECOGNISED, "")
    text = value.strip()
    if text == _HELD_TEXT:
        return TrayLock(TRAY_LOCK_HELD)
    if text.startswith(_NOT_HELD_PREFIX) and len(text) > len(_NOT_HELD_PREFIX):
        reason = diagnostics.bounded_chars(
            text[len(_NOT_HELD_PREFIX) :], head=300, tail=100
        )
        sense = _SENSE.search(reason)
        if sense is None:
            return TrayLock(TRAY_LOCK_NOT_HELD, reason)
        return TrayLock(
            TRAY_LOCK_NOT_HELD,
            reason,
            int(sense.group("key"), 16),
            int(sense.group("asc"), 16),
            int(sense.group("ascq"), 16),
        )
    kept = diagnostics.bounded_chars(text, head=100, tail=60)
    log.warning(
        "cyanrip's Tray lock: line reads %r, a wording this build does not "
        "recognise; recorded as unrecognised with the value kept",
        kept,
    )
    return TrayLock(TRAY_LOCK_UNRECOGNISED, kept)


def read_output_folder(line: object) -> str | None:
    """The path an ``Output folder:`` line names, or ``None``. Never raises."""
    if not isinstance(line, str) or len(line) > 8192:
        return None
    match = OUTPUT_FOLDER_LINE.match(line.rstrip("\r\n"))
    return match.group("path").rstrip() if match is not None else None


def read_naming_warning(line: object) -> str | None:
    """The tag a naming-scheme warning names, or ``None``. Never raises."""
    return naming_scheme_tag(line)
