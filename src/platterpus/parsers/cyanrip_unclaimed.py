"""Column-0 lines of a cyanrip log that no rule read: counted, sampled, kept.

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
module only keeps the tally. **Indented lines are not counted**: an indented line
is a track's detail, and most of it is skimmed on purpose. Measured on 2026-12-21
over the 163 cyanrip logs in the repository: 24,332 indented lines no rule read, in
185 distinct shapes, nearly all the tag echo (whose keys are whatever tags
MusicBrainz or the person supplied, so no list can be complete) and the loudness
filter's detail. Counting them would flag every rip, which is a detector that
says nothing.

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


@dataclass
class UnclaimedLines:
    """One parse's tally of unclaimed column-0 lines. Owned by the parse loop."""

    #: Every unclaimed line counted, kept or not.
    total: int = 0
    head: list[str] = field(default_factory=list)
    tail: deque[str] = field(default_factory=lambda: deque(maxlen=SAMPLE_TAIL))
    #: Past the addendum's marker: what follows is Platterpus's text.
    ours: bool = False
    #: A rule line waiting to learn whether the addendum's marker follows it.
    held_rule: str | None = None

    def note(self, line: str) -> None:
        """Count one column-0 line the parser did not claim."""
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
