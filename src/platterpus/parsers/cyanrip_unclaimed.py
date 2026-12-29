"""Lines of a cyanrip log that no rule read: counted, sampled, kept.

**Why this exists (TASKS R405, ``PLANNING.md`` KDD-53, the audit of 2026-12-21).**
We cannot test the drives we do not have, so a stranger's rip has to tell us when
cyanrip printed something we do not read. Until this module the parser counted
such lines into a DEBUG log line and nowhere else: two new drive-style lines put
into a fixture log left the parsed result identical, recorded no diagnostic and
reached no report. A line nothing reads is a fact the ripper stated and we
dropped, which is how ``Total time:``, ``Invoked as:`` and ``Rip completed:`` were
found, so the count and a bounded sample now travel on the parsed log
(``RipLog.unrecognised_lines`` / ``unrecognised_lines_total``) to the rip report
and an info diagnostic (``unrecognised_output.py``).

**What counts.** A column-0 line that no line rule, section header or written-down
ignore (``cyanrip_log._IGNORED_DISC_LINES``) claimed. The parser decides that; this
module only keeps the tally.

**And a row of a track's own block that is not on the list of what we skim**
(:class:`TrackDetail`, 2026-12-29, TASKS R527). Until then no indented line counted:
of 24,332 that no rule read, nearly all were the tag echo and the loudness filter's
detail, and counting those would have flagged every rip. But `.43`'s first new row
about the audio itself, ``Filled in:``, is indented, and an app older than it would
have passed it over in silence. The tag echo is a section with a heading, and so is
every other part whose rows are someone else's text; what is left of 895 real logs is
some twenty labels, written down below.

**Platterpus's own text is not cyanrip's.** A rip that the auto-fix re-read is
parsed with its addendum appended (``rip_addendum.with_addendum``): a rule of
``=`` signs, ``[Platterpus auto-fix addendum]``, and our prose. Measured on the
round-32 whole-disc log with its addendum: 17 of our own lines read as
unrecognised. So the marker line ends the count, and a rule line directly before
it is ours too. A rule line is held back until the next unclaimed line shows
whether the marker follows it, rather than treating every ``=`` line as ours: an
entry matching our wording could mask a future cyanrip row that looked the same
(the reason ``tests/test_parsers_cyanrip_log.py`` cuts the addendum off by its
position, not by a pattern).

**Bounded, head and tail, the gap counted.** A corrupt or enormous input must not
turn the tally into unbounded memory, and a head-only sample drops the line
nearest the end, where a ripper's last words are. Each kept line is bounded
(``diagnostics.bounded_chars``) and screened (``inbound_text.screen_line``): this
is display and storage, and the parser already read the raw line.

Pure and Qt-free; nothing here raises on any line.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from typing import Final

from platterpus.diagnostics import bounded_chars
from platterpus.inbound_text import screen_line

#: The line that opens Platterpus's own auto-fix addendum. The same words as
#: ``rip_addendum.ADDENDUM_MARKER``; written out here, not imported, because the
#: addendum's module imports the verdict layer and a parser must not, and
#: ``tests/test_unrecognised_output.py`` holds the two to one value.
ADDENDUM_MARKER: Final[str] = "[Platterpus auto-fix addendum]"

#: A line made of ``=`` signs only: the rule our addendum opens with.
_RULE_LINE: Final[re.Pattern[str]] = re.compile(r"^=+[^\S\n]*$")

#: How many unclaimed lines are kept from the start and from the end.
SAMPLE_HEAD: Final[int] = 10
SAMPLE_TAIL: Final[int] = 10

#: How many characters of one kept line, head and tail, the middle counted.
_LINE_HEAD_CHARS: Final[int] = 160
_LINE_TAIL_CHARS: Final[int] = 60


def _kept(line: str) -> str:
    """One line as it is stored: bounded first, then screened. Never raises."""
    return screen_line(
        bounded_chars(line.rstrip(), head=_LINE_HEAD_CHARS, tail=_LINE_TAIL_CHARS)
    ).text


#: A row of cyanrip's in a track's block: two spaces, or four inside a section. A tab
#: or any other depth is a library's message, never one of these.
_TRACK_ROW: Final[re.Pattern[str]] = re.compile(
    r"^(?P<indent> {2}| {4})(?P<label>[^\s:][^:]{0,60})(?P<colon>:?)(?P<rest>[^\n]*)$"
)

#: The sections whose rows are not cyanrip's words but a tag, a path, a picture's
#: description or the disc's own text. Nothing in them can be told from a new row.
_OTHERS_TEXT: Final[frozenset[str]] = frozenset(
    {"Metadata", "File(s)", "Embedded cover art", "CD-TEXT"}
)

#: What a track's block holds that we skim on purpose: headings, and figures the log
#: also gives in a form we do read.
_SKIMMED: Final[frozenset[str]] = frozenset(
    {
        "Properties",
        "Duration",
        "Samples",
        "Frames",
        "HDCD detected",
        # A data track's size, which its sector count gives.
        "Data bytes",
        # The loudness filter's detail (FFmpeg's `ebur128`), and cyanrip's own R128 rows.
        "Integrated loudness",
        "Loudness range",
        "I",
        "Threshold",
        "LRA",
        "LRA low",
        "LRA high",
        "Peak",
        "True peak level",
        "Integrated loudness (R128)",
        "Loudness range (R128)",
    }
)


#: `.35`'s ``Pregap LSN:`` where the search ended on two answers. Left unread on
#: purpose: ``Pregap length:`` below it gives both, and is read.
_PREGAP_UNDECIDED: Final[re.Pattern[str]] = re.compile(
    r"^ {4}Pregap LSN: {1,4}\d{1,9} or \d{1,9} \(undecided\)\s{0,8}$"
)


@dataclass
class TrackDetail:
    """Which section of a track's block the parse is in, to know a new row by.

    ``see`` is given every line before any rule reads it, because a row that a rule
    reads can be the one that opens or ends a section.
    """

    #: The last two-space label seen, or "" outside a track's block.
    section: str = ""

    def see(self, line: str) -> None:
        """Follow the block's headings. Never raises."""
        if not line.strip():
            return
        if not line[0].isspace():
            self.section = ""
            return
        row = _TRACK_ROW.match(line)
        if row is not None and len(row["indent"]) == 2:
            self.section = row["label"].rstrip()

    def is_new_row(self, line: str) -> bool:
        """Is ``line``, which no rule read, a row of the track's we do not know?"""
        row = _TRACK_ROW.match(line)
        if row is None or row["label"].rstrip() in _SKIMMED:
            return False
        if _PREGAP_UNDECIDED.match(line):
            return False
        return len(row["indent"]) == 2 or self.section not in _OTHERS_TEXT


@dataclass
class UnclaimedLines:
    """One parse's tally of unclaimed lines. Owned by the parse loop."""

    #: Every unclaimed line counted, kept or not.
    total: int = 0
    head: list[str] = field(default_factory=list)
    tail: deque[str] = field(default_factory=lambda: deque(maxlen=SAMPLE_TAIL))
    #: Past the addendum's marker: what follows is Platterpus's text.
    ours: bool = False
    #: A rule line waiting to learn whether the addendum's marker follows it.
    held_rule: str | None = None

    def note(self, line: str) -> None:
        """Count one line the parser did not claim."""
        if self.ours:
            return
        if line.strip() == ADDENDUM_MARKER:
            # The rule directly above the marker opens the addendum: ours.
            self.held_rule = None
            self.ours = True
            return
        self._release_held_rule()
        if _RULE_LINE.match(line):
            self.held_rule = line
            return
        self._count(line)

    def sample(self) -> tuple[str, ...]:
        """The kept lines, head then tail, after settling a held rule line."""
        self._release_held_rule()
        return (*self.head, *self.tail)

    def counted(self) -> int:
        """The total, after settling a held rule line (no marker came after it)."""
        self._release_held_rule()
        return self.total

    def _release_held_rule(self) -> None:
        if self.held_rule is not None:
            rule, self.held_rule = self.held_rule, None
            self._count(rule)

    def _count(self, line: str) -> None:
        self.total += 1
        if len(self.head) < SAMPLE_HEAD:
            self.head.append(_kept(line))
        else:
            self.tail.append(_kept(line))
