# SPDX-License-Identifier: GPL-3.0-only
"""The disc's track lengths, read from the MusicBrainz URL cyanrip prints (TASKS R207).

**Why from this URL.** *Find the release by hand* shows how well each candidate
fits the disc in the drive, track by track, so the person does not pick another
pressing (``release_fit.py``). That needs the disc's own track lengths, and the
disc scan already has them: ``cyanrip -I`` prints MusicBrainz's submission URL
(``parsers/cyanrip_info.py`` keeps it as ``DiscInfo.musicbrainz_submit_url``),
whose ``toc`` parameter is the table of contents MusicBrainz's disc ID is made
from: ``first last lead-out offset1 offset2 …``, every value in sectors (1/75 s)
from the start of the disc. A captured example from the fixtures::

    https://musicbrainz.org/cdtoc/attach?id=wzr8h2ssXg4F2.x8L3KqB9PHevc-&tracks=10&toc=1+10+201195+150+24445+47245…

So no second read of the disc, and no new line of cyanrip's output to depend on.

**Which tracks.** MusicBrainz's TOC holds the AUDIO tracks only; on an Enhanced
CD its lead-out is where the audio session ends, which is also how MusicBrainz
measures that release's track lengths. So a length here and a length on
MusicBrainz describe the same span.

**A parser of external output never raises** (CLAUDE.md): this one returns
``None`` for anything it cannot read whole and consistent (a missing ``toc``, a
non-number, offsets out of order, a count that disagrees), logging why, and is
held by a hypothesis "never raises" property in ``tests/test_release_fit.py``.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Final
from urllib.parse import parse_qs, urlsplit

log = logging.getLogger(__name__)

#: CD audio runs at 75 sectors a second.
SECTORS_PER_SECOND: Final[int] = 75

#: The furthest a lead-out can be: about 100 minutes of sectors, past any
#: pressed CD (an 80-minute disc ends near 360,000). Larger is not a CD's TOC.
_MAX_SECTOR: Final[int] = 100 * 60 * SECTORS_PER_SECOND

#: Red Book allows tracks 1 to 99.
_MAX_TRACK: Final[int] = 99

#: One TOC value: up to six ASCII digits (bounded, so a long run cannot cost
#: quadratic time; six already exceeds :data:`_MAX_SECTOR`'s length).
_NUMBER: Final[re.Pattern[str]] = re.compile(r"[0-9]{1,6}", re.ASCII)

#: Longest URL read; cyanrip's is a few hundred characters for 99 tracks.
_MAX_URL_CHARS: Final[int] = 4096


@dataclass(frozen=True)
class DiscToc:
    """The audio tracks' start sectors and the audio lead-out, as MusicBrainz has them."""

    first_track: int
    last_track: int
    lead_out: int
    offsets: tuple[int, ...]

    @property
    def track_count(self) -> int:
        """How many audio tracks the TOC lists."""
        return len(self.offsets)

    def track_lengths_ms(self) -> tuple[int, ...]:
        """Each track's length in milliseconds, start to the next start (or lead-out)."""
        ends = (*self.offsets[1:], self.lead_out)
        return tuple(
            round((end - start) * 1000 / SECTORS_PER_SECOND)
            for start, end in zip(self.offsets, ends, strict=True)
        )


def _unread(why: str) -> None:
    """Log why the TOC was not read; the caller returns None."""
    log.info("the disc's TOC was not read from its MusicBrainz URL: %s", why)


def toc_from_submit_url(url: object) -> DiscToc | None:
    """The TOC in cyanrip's MusicBrainz submission URL, or None. Never raises."""
    if not isinstance(url, str) or not url:
        return None
    if len(url) > _MAX_URL_CHARS:
        _unread(f"the URL is {len(url)} characters long")
        return None
    try:
        query = parse_qs(urlsplit(url).query, keep_blank_values=True)
    except ValueError as exc:
        _unread(f"the URL could not be split ({exc})")
        return None
    values = query.get("toc", [])
    if len(values) != 1:
        _unread(f"it carries {len(values)} toc values, not one")
        return None
    # `parse_qs` turns the URL's `+` separators into spaces; take either.
    parts = values[0].replace("+", " ").split()
    if len(parts) < 4 or not all(_NUMBER.fullmatch(part) for part in parts):
        _unread(f"its toc is not a list of numbers: {values[0][:80]!r}")
        return None
    first, last, lead_out, *offsets = (int(part) for part in parts)
    if not 1 <= first <= last <= _MAX_TRACK:
        _unread(f"its track numbers {first} to {last} are out of range")
        return None
    if len(offsets) != last - first + 1:
        _unread(f"it lists {len(offsets)} offsets for tracks {first} to {last}")
        return None
    starts = (*offsets, lead_out)
    if any(b <= a for a, b in zip(starts, starts[1:], strict=False)):
        _unread("its offsets and lead-out are not in increasing order")
        return None
    if lead_out > _MAX_SECTOR:
        _unread(f"its lead-out {lead_out} is past any CD")
        return None
    return DiscToc(
        first_track=first, last_track=last, lead_out=lead_out, offsets=tuple(offsets)
    )
