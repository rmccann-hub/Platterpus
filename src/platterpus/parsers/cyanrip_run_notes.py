# SPDX-License-Identifier: GPL-3.0-only
"""Column-0 rows cyanrip adds to its log: where, the tray, its lock, and a tag.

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

``.40`` (``cyanrip@9559c6fd``, their round 47 lap 1 S5) adds a fourth:

* **``Speed at exit:  <value>``** (``.42``), where the rip sent ``-S`` and the drive took
  it: what came of asking for the drive's best speed again.
* **``Lock at exit:   <value>``**, in the closing block after ``Read stalls:`` (and
  after ``Disc stop:`` where that prints), last before the footer under ``-I``.
  Printed wherever the lock was held at the open, so also in the log of a refusal
  that came before the header, which has no ``Tray lock:``
  (``cyanrip@9559c6fd:src/cyanrip_log.c:1949``, ``src/cyanrip_main.c:413-429``, the
  wordings ``src/drive_caps.c:84-101``): held, NOT held, or not read with why. It is
  the DRIVE's lock state (MODE SENSE page 2Ah), read before cyanrip lets its own
  lock go, and **not whose lock it is**: a host's udev rule locks the tray too, so
  ``held`` does not say cyanrip held it, and ``NOT held`` does not say the tray
  moved. Until ``.40`` only the ``-j`` record carried it
  (``drive_declarations.lock_bits_at_exit``).

Pure, Qt-free, never raises; ``tests/test_round44_dot37_lines.py`` and
``tests/test_round47_dot40_lines.py`` hold every form on the fork's exact text,
with a never-raises property for each reader.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Final

from platterpus import diagnostics, inbound_text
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
#: ``Lock at exit:`` (``.40``) and its value, read the same way.
LOCK_AT_EXIT_LINE: Final[re.Pattern[str]] = re.compile(
    r"^Lock at exit:[ \t]+(?P<value>\S[^\n]{0,500})$"
)
#: ``Speed at exit:`` (``.42``) and its value, read the same way: what came of asking
#: the drive for its best speed again after a rip sent ``-S`` (the fork's US-91;
#: `cyanrip@94c041a0:src/cyanrip_log.c:1990`, both values in `src/drive_caps.c:182-186`).
SPEED_AT_EXIT_LINE: Final[re.Pattern[str]] = re.compile(
    r"^Speed at exit:[ \t]+(?P<value>\S[^\n]{0,500})$"
)
#: The report's issue code for a drive that may have been left slow.
SPEED_NOT_PUT_BACK_ISSUE: Final[str] = "drive_speed_not_put_back"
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


#: The drive's lock state read locked, before cyanrip released its own lock.
LOCK_AT_EXIT_HELD: Final[str] = "held"
#: It read unlocked: something let the lock go while cyanrip still asked for it.
LOCK_AT_EXIT_NOT_HELD: Final[str] = "not_held"
#: The state was not read; ``reason`` says why, in cyanrip's words.
LOCK_AT_EXIT_NOT_READ: Final[str] = "not_read"
#: A value in a wording this build does not know, kept as ``reason``.
LOCK_AT_EXIT_UNRECOGNISED: Final[str] = "unrecognised"
#: No row: the lock was not held at the open, was not asked for, or the build is
#: older than ``.40``. Never "not held".
LOCK_AT_EXIT_NOT_PRESENT: Final[str] = "not_present"
#: Every state :class:`LockAtExit` can hold.
LOCK_AT_EXIT_STATES: Final[frozenset[str]] = frozenset(
    {
        LOCK_AT_EXIT_HELD,
        LOCK_AT_EXIT_NOT_HELD,
        LOCK_AT_EXIT_NOT_READ,
        LOCK_AT_EXIT_UNRECOGNISED,
        LOCK_AT_EXIT_NOT_PRESENT,
    }
)

_EXIT_HELD_TEXT: Final[str] = (
    "held (the drive's lock state, read before cyanrip released it)"
)
_EXIT_NOT_HELD_TEXT: Final[str] = (
    "NOT held (the drive's lock state read unlocked before cyanrip released it)"
)
#: ``not read (<reason>)``. The four reasons ``.40`` gives are pinned by the test;
#: one it does not give yet is still "not read", its words kept.
_EXIT_NOT_READ: Final[re.Pattern[str]] = re.compile(
    r"not read \((?P<reason>\S[^\n]{0,300})\)"
)


@dataclass(frozen=True)
class LockAtExit:
    """What the ``Lock at exit:`` row says; :data:`LOCK_AT_EXIT_NOT_PRESENT` without one."""

    state: str = LOCK_AT_EXIT_NOT_PRESENT
    #: cyanrip's reason for ``not read``, or an unrecognised value (bounded and
    #: screened); "" otherwise.
    reason: str = ""


def read_lock_at_exit(value: object) -> LockAtExit:
    """Read a ``Lock at exit:`` value. Never raises (a parser of external output)."""
    if not isinstance(value, str):
        return LockAtExit(LOCK_AT_EXIT_UNRECOGNISED, "")
    text = value.strip()
    if text == _EXIT_HELD_TEXT:
        return LockAtExit(LOCK_AT_EXIT_HELD)
    if text == _EXIT_NOT_HELD_TEXT:
        return LockAtExit(LOCK_AT_EXIT_NOT_HELD)
    match = _EXIT_NOT_READ.fullmatch(text)
    if match is not None:
        return LockAtExit(
            LOCK_AT_EXIT_NOT_READ, inbound_text.screen_line(match.group("reason")).text
        )
    kept = inbound_text.screen_line(
        diagnostics.bounded_chars(text, head=100, tail=60)
    ).text
    log.warning(
        "cyanrip's Lock at exit: line reads %r, a wording this build does not "
        "recognise; recorded as unrecognised with the value kept",
        kept,
    )
    return LockAtExit(LOCK_AT_EXIT_UNRECOGNISED, kept)


def read_speed_at_exit(value: object) -> str:
    """A ``Speed at exit:`` value as printed, screened and bounded. Never raises."""
    if not isinstance(value, str):
        return ""
    return inbound_text.screen_line(
        diagnostics.bounded_chars(value.strip(), head=100, tail=60)
    ).text


def speed_at_exit_findings(value: object) -> list[tuple[str, str]]:
    """The report's note where the drive may have been left slow: ``(code, sentence)``.

    Only the failure is worth a note. "Reported no error" says the drive was asked, not
    that it went back, and the report keeps those words. Never raises.
    """
    if not isinstance(value, str) or "failed" not in value.lower():
        return []
    return [
        (
            SPEED_NOT_PUT_BACK_ISSUE,
            "This rip asked the drive for a slower speed, and cyanrip could not ask it "
            f"for its best speed again at the end ({value}). The drive may stay slow "
            "until it is switched off and on.",
        )
    ]


def read_output_folder(line: object) -> str | None:
    """The path an ``Output folder:`` line names, or ``None``. Never raises."""
    if not isinstance(line, str) or len(line) > 8192:
        return None
    match = OUTPUT_FOLDER_LINE.match(line.rstrip("\r\n"))
    return match.group("path").rstrip() if match is not None else None


def read_naming_warning(line: object) -> str | None:
    """The tag a naming-scheme warning names, or ``None``. Never raises."""
    return naming_scheme_tag(line)
