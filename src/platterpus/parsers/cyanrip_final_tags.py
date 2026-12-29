# SPDX-License-Identifier: GPL-3.0-only
"""``Final tags:`` and a failed last step, from cyanrip ``.42`` (TASKS R515).

From ``.42`` a track's file is written when the track is done, and again at the end with
the tags only the end of a rip knows: the album's ReplayGain (and AcoustID's fingerprint
in a build that has it). So a rip that stopped before that leaves whole files without them
(the fork's US-102, its round 48 lap 9 S5 to S11). These say so:

* the closing row ``Final tags:     given to N of M files``, below ``Encoder errors:``. It
  counts files that can hold those tags, and says how many cannot, ``(2 more cannot hold
  them)``; no row under ``-K``, nor where no file can (``cyanrip@132256ae:src/cyanrip_log.c``);
* a line for each file that could not be written again, in cyanrip's own words, which says
  whether the audio is whole, and a line for each it left as it was, because the file had
  been moved or changed meanwhile (``cyanrip@132256ae:src/cyanrip_encode.c:1816-1836``);
* nothing at all, in the log of a rip that was killed: then only the build says what its
  files lack (`track_record_sources.keeps_finished_tracks`).

Readers of external output, so they never raise.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, replace
from typing import Final, TypedDict

from platterpus import diagnostics, inbound_text
from platterpus.ripper_line_wordings import FINAL_TAGS_NOT_WRITTEN

log = logging.getLogger(__name__)

#: ``Final tags:`` (``.42``) and its value, read the same way.
FINAL_TAGS_LINE: Final[re.Pattern[str]] = re.compile(
    r"^Final tags:[ \t]+(?P<value>\S[^\n]{0,500})$"
)
_FINAL_TAGS_COUNTS: Final[re.Pattern[str]] = re.compile(
    r"given to (?P<given>\d{1,6}) of (?P<files>\d{1,6}) files?"
    r"(?: \((?P<cannot>\d{1,6}) more cannot hold them\))?"
)
#: A file ``.42`` left as it was: not an error, and the rip ends 0 for it.
FINAL_TAGS_LEFT_LINE: Final[re.Pattern[str]] = re.compile(
    r"^Not written again with its final tags: (?P<path>[^\n]{1,4096}) "
    r"\((?P<reason>[^()\n]{1,300})\)$"
)
#: What to say for each of its two reasons; another is quoted as printed.
_LEFT_BECAUSE: Final[dict[str, str]] = {
    "no longer there": "moved, renamed or deleted during the rip",
    "changed since it was written": "changed during the rip",
}
#: The report's issue code for files without the album's ReplayGain.
ALBUM_GAIN_MISSING_ISSUE: Final[str] = "album_replaygain_missing"
#: How many failed files are kept by name; the rest are counted.
MAX_FINAL_TAG_FAILURES: Final[int] = 16


class FinalTagsFailureRow(TypedDict):
    """One file of ``rip.final_tags.failures``."""

    file: str
    reason: str
    whole: bool


class FinalTagsLeftRow(TypedDict):
    """One file of ``rip.final_tags.left_as_they_were``."""

    file: str
    reason: str


class FinalTagsBlock(TypedDict):
    """The report's ``rip.final_tags`` (schema v61, TASKS R515)."""

    given: int | None
    files: int | None
    #: Files no such tag fits in; None where the row does not say (TASKS R525).
    cannot_hold: int | None
    text: str
    failures: list[FinalTagsFailureRow]
    failures_total: int
    left_as_they_were: list[FinalTagsLeftRow]
    left_as_they_were_total: int


@dataclass(frozen=True)
class FinalTagsFailure:
    """One file whose second writing failed, from `.42`'s own sentence."""

    path: str
    reason: str
    #: cyanrip's word on the audio: whole without the tags, or it may not be whole.
    whole: bool


@dataclass(frozen=True)
class FinalTagsLeft:
    """One file cyanrip left as it was, and its reason in cyanrip's words."""

    path: str
    reason: str


@dataclass(frozen=True)
class FinalTags:
    """What the ``Final tags:`` row and the lines of a failed last step say.

    ``None`` counts with a ``text`` are a wording this build does not know, kept. A log
    with neither row nor lines has no :class:`FinalTags` at all, which is "not stated".
    """

    given: int | None = None
    files: int | None = None
    #: The row's value as printed, screened and bounded; "" where only lines came.
    text: str = ""
    failures: tuple[FinalTagsFailure, ...] = ()
    failures_total: int = 0
    cannot_hold: int | None = None
    left: tuple[FinalTagsLeft, ...] = ()
    left_total: int = 0


def read_final_tags(value: object, before: FinalTags | None = None) -> FinalTags:
    """Read a ``Final tags:`` value, keeping the files ``before`` names. Never raises."""
    kept = before if before is not None else FinalTags()
    text = value.strip() if isinstance(value, str) else ""
    shown = inbound_text.screen_line(
        diagnostics.bounded_chars(text, head=100, tail=60)
    ).text
    match = _FINAL_TAGS_COUNTS.fullmatch(text)
    given = int(match.group("given")) if match is not None else None
    files = int(match.group("files")) if match is not None else None
    more = match.group("cannot") if match is not None else None
    cannot = int(more) if more is not None else None
    if given is None or files is None or given > files:
        log.warning(
            "cyanrip's Final tags: line reads %r, which this build cannot read; "
            "kept as printed",
            shown,
        )
        given = files = cannot = None
    return replace(kept, given=given, files=files, cannot_hold=cannot, text=shown)


def _file_name(printed: str) -> str:
    """The file's own name behind the one printed, as ``tracks[].filename`` has it, so
    that a reader of the report can find the file the line speaks of (TASKS R527)."""
    return inbound_text.screen_line(inbound_text.ripper_name(printed)).text


def read_final_tags_failure(line: object, before: FinalTags | None = None) -> FinalTags:
    """Add one failed file to ``before``; another line changes nothing. Never raises."""
    kept = before if before is not None else FinalTags()
    if not isinstance(line, str) or len(line) > 8192:
        return kept
    match = FINAL_TAGS_NOT_WRITTEN.match(line.rstrip("\r\n"))
    if match is None:
        return kept
    failures = kept.failures
    if len(failures) < MAX_FINAL_TAG_FAILURES:
        failures += (
            FinalTagsFailure(
                _file_name(match.group("path")),
                inbound_text.screen_line(match.group("reason")).text,
                match.group("whole") == "it is whole without them",
            ),
        )
    return replace(kept, failures=failures, failures_total=kept.failures_total + 1)


def read_final_tags_left(line: object, before: FinalTags | None = None) -> FinalTags:
    """Add one file left as it was; another line changes nothing. Never raises."""
    kept = before if before is not None else FinalTags()
    if not isinstance(line, str) or len(line) > 8192:
        return kept
    match = FINAL_TAGS_LEFT_LINE.match(line.rstrip("\r\n"))
    if match is None:
        return kept
    left = kept.left
    if len(left) < MAX_FINAL_TAG_FAILURES:
        left += (
            FinalTagsLeft(
                _file_name(match.group("path")),
                inbound_text.screen_line(match.group("reason")).text,
            ),
        )
    return replace(kept, left=left, left_total=kept.left_total + 1)


def final_tags_block(tags: object) -> FinalTagsBlock | None:
    """The report's ``rip.final_tags``; None where the log states nothing. Never raises."""
    if not isinstance(tags, FinalTags):
        return None
    return {
        "given": tags.given,
        "files": tags.files,
        "cannot_hold": tags.cannot_hold,
        "text": tags.text,
        "failures": [
            {"file": one.path, "reason": one.reason, "whole": one.whole}
            for one in tags.failures
        ],
        "failures_total": tags.failures_total,
        "left_as_they_were": [
            {"file": one.path, "reason": one.reason} for one in tags.left
        ],
        "left_as_they_were_total": tags.left_total,
    }


def final_tags_findings(
    tags: object, *, killed_with_finished_tracks: bool = False
) -> list[tuple[str, str, str]]:
    """The report's note on files that lack their last tags: ``(severity, code, words)``.

    ``killed_with_finished_tracks``: the log has finished tracks and no closing block, from
    a build that writes each file as its track ends (`track_record_sources.keeps_finished_tracks`).
    Such a log has no row, so its silence is read here and nowhere else. Never raises.
    """
    if killed_with_finished_tracks:
        return [
            (
                "info",
                ALBUM_GAIN_MISSING_ISSUE,
                "This rip was stopped before its end. The tracks its log lists were read "
                "whole, and their files lack only the album's ReplayGain, which cyanrip "
                "adds last. The last of them may not have been written to its end.",
            )
        ]
    if not isinstance(tags, FinalTags):
        return []
    broken = [one for one in tags.failures if not one.whole]
    if broken:
        return [
            (
                "warning",
                ALBUM_GAIN_MISSING_ISSUE,
                f"cyanrip could not finish writing {broken[0].path} "
                f"({broken[0].reason}), and says it may not be whole. Rip it again.",
            )
        ]
    if tags.given is None or tags.files is None or tags.given >= tags.files:
        return []
    missing = tags.files - tags.given
    why = f" ({tags.failures[0].reason})" if tags.failures else ""
    if tags.left:
        # Its own words are a file's state; what a person did with it is why.
        first = tags.left[0]
        because = _LEFT_BECAUSE.get(first.reason, first.reason)
        why += f"; {first.path} was left as it was: {because}"
    return [
        (
            "info",
            ALBUM_GAIN_MISSING_ISSUE,
            f"{missing} of the {tags.files} files of this rip "
            f"{'lacks' if missing == 1 else 'lack'} the album's ReplayGain, which "
            f"cyanrip adds at the end{why}. That is a tag for a player's volume; the "
            "audio is not changed by it.",
        )
    ]
