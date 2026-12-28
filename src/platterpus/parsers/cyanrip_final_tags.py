# SPDX-License-Identifier: GPL-3.0-only
"""``Final tags:`` and a failed last step, from cyanrip ``.42`` (TASKS R515).

From ``.42`` a track's file is written when the track is done, and again at the end with
the tags only the end of a rip knows: the album's ReplayGain (and AcoustID's fingerprint
in a build that has it). So a rip that stopped before that leaves whole files without them
(the fork's US-102, its round 48 lap 9 S5 to S11). Three things say so:

* the closing row ``Final tags:     given to N of M files``, below ``Encoder errors:``. It
  counts files given the tags, not files that can hold them; no row under ``-K``
  (``cyanrip@1cac8a8a:src/cyanrip_log.c:573-587``);
* a line for each file that could not be written again, in cyanrip's own words, which says
  whether the audio is whole (``cyanrip@1cac8a8a:src/cyanrip_encode.c:1594`` and ``:1597``);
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
)
#: The report's issue code for files without the album's ReplayGain.
ALBUM_GAIN_MISSING_ISSUE: Final[str] = "album_replaygain_missing"
#: How many failed files are kept by name; the rest are counted.
MAX_FINAL_TAG_FAILURES: Final[int] = 16


class FinalTagsFailureRow(TypedDict):
    """One file of ``rip.final_tags.failures``."""

    file: str
    reason: str
    whole: bool


class FinalTagsBlock(TypedDict):
    """The report's ``rip.final_tags`` (schema v61, TASKS R515)."""

    given: int | None
    files: int | None
    text: str
    failures: list[FinalTagsFailureRow]
    failures_total: int


@dataclass(frozen=True)
class FinalTagsFailure:
    """One file whose second writing failed, from `.42`'s own sentence."""

    path: str
    reason: str
    #: cyanrip's word on the audio: whole without the tags, or it may not be whole.
    whole: bool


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


def read_final_tags(value: object, before: FinalTags | None = None) -> FinalTags:
    """Read a ``Final tags:`` value, keeping ``before``'s failures. Never raises."""
    kept = before if before is not None else FinalTags()
    text = value.strip() if isinstance(value, str) else ""
    shown = inbound_text.screen_line(
        diagnostics.bounded_chars(text, head=100, tail=60)
    ).text
    match = _FINAL_TAGS_COUNTS.fullmatch(text)
    given = int(match.group("given")) if match is not None else None
    files = int(match.group("files")) if match is not None else None
    if given is None or files is None or given > files:
        log.warning(
            "cyanrip's Final tags: line reads %r, which this build cannot read; "
            "kept as printed",
            shown,
        )
        given = files = None
    return replace(kept, given=given, files=files, text=shown)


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
                inbound_text.screen_line(match.group("path")).text,
                inbound_text.screen_line(match.group("reason")).text,
                match.group("whole") == "it is whole without them",
            ),
        )
    return replace(kept, failures=failures, failures_total=kept.failures_total + 1)


def final_tags_block(tags: object) -> FinalTagsBlock | None:
    """The report's ``rip.final_tags``; None where the log states nothing. Never raises."""
    if not isinstance(tags, FinalTags):
        return None
    return {
        "given": tags.given,
        "files": tags.files,
        "text": tags.text,
        "failures": [
            {"file": one.path, "reason": one.reason, "whole": one.whole}
            for one in tags.failures
        ],
        "failures_total": tags.failures_total,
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
