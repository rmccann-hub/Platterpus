"""A recorded step's own words, without the label of the run it belongs to.

``run-block discloop ×6 as disc`` runs one block of steps up to six times, and
each step's recorded source starts with its run's label:
``[disc3] log --- Z8. Disc census B … ---`` (``run_block.expand``). Whoever reads
a source for its verb or its section reads it through here. Three readers did
not, and the Full acceptance run of 2026-12-25 said that its 25 disc sections
*"did not run"*, gave their hours to the section before them, and counted five
hours of waiting for a disc as the test's own time (TASKS R438).

Standard library only: ``run_timing`` reads a filed bundle with nothing else.
"""

from __future__ import annotations

import re
from typing import Final

#: ``[census3] `` in front of a step's own words.
_LABEL: Final[re.Pattern[str]] = re.compile(r"^\[[^\]]{1,64}\]\s+")


def without_label(source: object) -> str:
    """The step as it is written in its block. "" for anything not text."""
    if not isinstance(source, str):
        return ""
    return _LABEL.sub("", source.strip(), count=1)


def verb_of(source: object) -> str:
    """The step's verb, in lower case; "" for a step with no words."""
    words = without_label(source).split(maxsplit=1)
    return words[0].lower() if words else ""
