# SPDX-License-Identifier: GPL-3.0-only
"""What cyanrip's log says when the disc leaves the drive under a rip (TASKS R439, R452).

**Where it comes from.** The fork's button test of 2026-12-26 pressed the drive's own
button during a rip of ``.40``
(``cyanrip@84870c59:docs/rig-2026-12-26-9559c6f/README.md``, points 4 and 5). The
tray opened, the drive refused 490 reads over 65 seconds, and of that log's 592
lines our reader knew 492 not at all. Nothing false was said, but a line we have
truly never seen would have been one among 492. On 2026-12-19 the same thing took
three refused reads. The lines, all at column 0:

* ``Drive media changed, stopping!``: cyanrip asks the drive about the disc between
  frames and stops when it answers that the disc changed
  (``cyanrip@9559c6fd:src/cyanrip_main.c:3168``; the same words at ``:2760``,
  ``:6001`` and ``:6137``). An opened tray answers so. It does **not** say who
  opened it;
* ``Drive media change query failed (libcdio error N): the drive stopped answering,
  so nothing more is read; stopping!`` (``:3173``; the fork's), when the question
  itself got no answer;
* ``Error ripping: <reason>`` (``:6205`` and ``:6054``): the error the rip ended
  with, in FFmpeg's words;
* the two messages libcdio's reading library prints for reads that brought nothing,
  the first of a run after cyanrip's ``cdio error: `` (``:1830``):
  ``007: Unknown, unrecoverable error reading data`` and
  ``010: Unable to access sector N: skipping...``. A damaged disc prints these too,
  so they are counted by themselves and never taken to mean that the disc left.

**What is counted is messages, not reads:** one read may be reported by neither, or
be tried again. The reads that failed are ``Ripping errors:``' and the paranoia
block's to state.

**From** ``.41`` (its US-83; its round 48 lap 1 S6;
``cyanrip@178ed480:src/cyanrip_main.c:3214-3220``) a rip ends at the first read the
drive answers with *medium not present*, sense key 2 and ASC ``3Ah``, and prints none
of the library's lines for it, but one of its own::

    Drive answered a read with no disc present (sense key 2h, ASC 3Ah, ASCQ 02h, tray open), stopping!

``, tray closed`` stands there for ASCQ ``01h`` and nothing for any other
(``src/drive_caps.c``, ``crip_no_disc_tray``). ``Drive media changed, stopping!`` stays
for a change the check between frames meets first, so a press of the button ends a rip
on either line, and an older log keeps the first shape. All are read here.

**The states** (:data:`STATES`): ``changed``, ``no_disc``, ``query_failed`` or
``not_printed``. ``not_printed`` is what the log says, never "the disc stayed": a log
cut short prints nothing either. **No line says what opened a tray**, and only
``no_disc`` says where the tray was.

Pure, Qt-free, never raises: ``tests/test_media_change.py``, with a property test.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Final, TypedDict

from platterpus import inbound_text

#: cyanrip stopped because the drive said the disc had changed.
CHANGED: Final[str] = "changed"
#: ``.41``: cyanrip stopped because the drive answered a read with no disc present.
NO_DISC: Final[str] = "no_disc"
#: cyanrip stopped because the drive no longer answered that question.
QUERY_FAILED: Final[str] = "query_failed"
#: Neither line is in the log.
NOT_PRINTED: Final[str] = "not_printed"
STATES: Final[frozenset[str]] = frozenset({CHANGED, NO_DISC, QUERY_FAILED, NOT_PRINTED})
#: The states in which cyanrip itself ended the rip over the disc.
STOPPED: Final[frozenset[str]] = STATES - {NOT_PRINTED}

#: The report's issue code for a rip that ended on any of the three lines.
STOPPED_ISSUE: Final[str] = "disc_changed_during_rip"

CHANGED_LINE: Final[re.Pattern[str]] = re.compile(
    r"^Drive media changed, stopping!\s{0,8}$"
)
NO_DISC_LINE: Final[re.Pattern[str]] = re.compile(
    r"^Drive answered a read with no disc present \(sense key 2h, ASC 3Ah, "
    r"ASCQ (?P<ascq>[0-9A-F]{2})h(?:, tray (?P<tray>open|closed))?\), "
    r"stopping!\s{0,8}$"
)
QUERY_FAILED_LINE: Final[re.Pattern[str]] = re.compile(
    r"^Drive media change query failed \(libcdio error (?P<code>-?[0-9]{1,6})\): "
    r"the drive stopped answering, so nothing more is read; stopping!\s{0,8}$"
)
RIP_ERROR_LINE: Final[re.Pattern[str]] = re.compile(
    r"^Error ripping: (?P<reason>\S[^\n]{0,300})$"
)
UNREADABLE_LINE: Final[re.Pattern[str]] = re.compile(
    r"^(?:cdio error: )?007: Unknown, unrecoverable error reading data\s{0,8}$"
)
SECTOR_SKIPPED_LINE: Final[re.Pattern[str]] = re.compile(
    r"^(?:cdio error: )?010: Unable to access sector (?P<lsn>-?[0-9]{1,10}): "
    r"skipping\.\.\.\s{0,8}$"
)

#: Every line read here, by the name the parser's rule table and our half of the
#: cyanrip contract give it.
LINES: Final[dict[str, re.Pattern[str]]] = {
    "media_changed": CHANGED_LINE,
    "media_no_disc": NO_DISC_LINE,
    "media_query_failed": QUERY_FAILED_LINE,
    "rip_error": RIP_ERROR_LINE,
    "read_unreadable": UNREADABLE_LINE,
    "read_sector_skipped": SECTOR_SKIPPED_LINE,
}


@dataclass(frozen=True)
class MediaChange:
    """What one log says of a disc that left, and of reads that brought nothing."""

    state: str = NOT_PRINTED
    #: Where ``.41``'s line says the tray was, ``open`` or ``closed``; "" when it does
    #: not say, or was not printed.
    tray: str = ""
    #: libcdio's error number from the query-failed line, verbatim; "" otherwise.
    query_error: str = ""
    #: ``Error ripping:``'s reason, screened; "" when the line was not printed.
    rip_error: str = ""
    #: libcdio-paranoia's ``007:`` lines in the log.
    unreadable_messages: int = 0
    #: libcdio-paranoia's ``010:`` lines in the log.
    sector_skipped_messages: int = 0


def with_line(change: MediaChange, match: re.Match[str]) -> MediaChange:
    """``change`` with what one matched line of :data:`LINES` adds. Never raises."""
    if match.re is CHANGED_LINE:
        return replace(change, state=CHANGED)
    if match.re is NO_DISC_LINE:
        return replace(change, state=NO_DISC, tray=match.group("tray") or "")
    if match.re is QUERY_FAILED_LINE:
        return replace(change, state=QUERY_FAILED, query_error=match.group("code"))
    if match.re is RIP_ERROR_LINE:
        return replace(change, rip_error=_screened(match.group("reason")))
    if match.re is UNREADABLE_LINE:
        return replace(change, unreadable_messages=change.unreadable_messages + 1)
    if match.re is SECTOR_SKIPPED_LINE:
        skipped = change.sector_skipped_messages + 1
        return replace(change, sector_skipped_messages=skipped)
    return change


class MediaChangeBlock(TypedDict):
    """``rip.media_change`` (schema v60, an addition)."""

    #: ``changed``, ``no_disc``, ``query_failed`` or ``not_printed``.
    state: str
    #: ``open`` or ``closed``, as ``.41``'s ``no_disc`` line says; null otherwise.
    tray: str | None
    #: The error cyanrip ended the rip with, in its words; null when it gave none.
    rip_error: str | None
    #: The reading library's two messages, counted. Messages, not reads.
    unreadable_messages: int
    sector_skipped_messages: int
    sentence: str


#: The two places the line can say the tray was.
_TRAY_SAID: Final[frozenset[str]] = frozenset({"open", "closed"})


def _screened(value: str) -> str:
    """A reason from the log as it may be stored and shown."""
    return inbound_text.screen_line(value).text


def _count(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(value, 0)


def _messages_clause(unreadable: int, skipped: int) -> str:
    total = unreadable + skipped
    if not total:
        return ""
    lines = "line" if total == 1 else "lines"
    return (
        f" The log also has {total} {lines} of the disc-reading library about reads "
        "that brought nothing."
    )


def _sentence(change: MediaChange) -> str:
    messages = _messages_clause(
        change.unreadable_messages, change.sector_skipped_messages
    )
    if change.state == CHANGED:
        return (
            "cyanrip stopped the rip because the drive reported that the disc had "
            "changed, which is how a drive answers once its tray has opened. The line "
            "does not say what opened it." + messages
        )
    if change.state == NO_DISC:
        where = f", with its tray {change.tray}" if change.tray in _TRAY_SAID else ""
        opened = (
            " The line does not say what opened it." if change.tray == "open" else ""
        )
        return (
            "cyanrip stopped the rip because the drive answered a read by saying that "
            f"it held no disc{where}." + opened + messages
        )
    if change.state == QUERY_FAILED:
        return (
            "cyanrip stopped the rip because the drive no longer answered when it was "
            f"asked about the disc (libcdio error {change.query_error or 'not given'})."
            + messages
        )
    return "The log does not say that the disc changed or left the drive." + messages


def report_block(change: object) -> MediaChangeBlock:
    """``rip.media_change`` from the parsed log's ``media_change``. Never raises."""
    known = change if isinstance(change, MediaChange) else MediaChange()
    if known.state not in STATES:
        known = MediaChange()
    return {
        "state": known.state,
        "tray": known.tray if known.tray in _TRAY_SAID else None,
        "rip_error": known.rip_error or None,
        "unreadable_messages": _count(known.unreadable_messages),
        "sector_skipped_messages": _count(known.sector_skipped_messages),
        "sentence": _sentence(known),
    }


def findings(block: object) -> list[tuple[str, str]]:
    """``(issue code, sentence)`` for a rip that ended this way. Never raises.

    The library's messages alone raise nothing: ``Ripping errors:`` already judges
    reads that failed, and a second word for them would count one fault twice.
    """
    if not isinstance(block, dict) or block.get("state") not in STOPPED:
        return []
    sentence = block.get("sentence")
    return [(STOPPED_ISSUE, sentence if isinstance(sentence, str) else "")]
