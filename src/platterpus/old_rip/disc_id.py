# SPDX-License-Identifier: GPL-3.0-only
"""A disc's AccurateRip ID, from its TOC: the name of its database file.

During a rip, cyanrip prints this ID (``AccurateRip ID: 001d420f-013bb370-
e20dfe0e``) and ``adapters/accuraterip_db.py`` fetches the disc's answer by it.
An old rip has no such line we can trust (it may not be cyanrip's, or have no log
at all), so Check an old rip (TASKS R204) computes the ID from the TOC the files
make (``old_rip/geometry.py``).

**The algorithm** (public, and the same in every AccurateRip client: cyanrip,
CUETools, the ripper older versions used). With each track's start and the
lead-out as LSNs (sectors from track 1's start, the 150-sector lead-in NOT
added):

* ``id1`` = the sum of every track's start, plus the lead-out;
* ``id2`` = the sum of ``max(start, 1) × track number``, plus ``lead-out × (N + 1)``;
* the third word is the freedb (CDDB) disc ID: the digit sums of each track's
  start in whole seconds (lead-in added), modulo 255, in the top byte; the disc's
  length in whole seconds in the middle two; the track count in the low byte.

Each word is kept to 32 bits.

**Checked against the real thing**, not against this description:
``tests/test_old_rip_disc_id.py`` rebuilds the reference disc's TOC from a
committed cyanrip log's ``Start LSN`` rows and requires the ``AccurateRip ID``
that same log printed. Pure; never raises: a TOC is already validated
(``DiscToc.__post_init__``).
"""

from __future__ import annotations

from platterpus.adapters.accuraterip_db import AccurateRipDiscId
from platterpus.ctdb.toc import LEAD_IN_SECTORS, SECTORS_PER_SECOND, DiscToc

_WORD: int = 0xFFFFFFFF


def _digit_sum(value: int) -> int:
    return sum(int(digit) for digit in str(max(0, value)))


def cddb_id(toc: DiscToc) -> int:
    """The freedb disc ID of ``toc`` (its offsets carry the 150-sector lead-in)."""
    seconds = [offset // SECTORS_PER_SECOND for offset in toc.track_offsets]
    checksum = sum(_digit_sum(s) for s in seconds) % 255
    length = toc.leadout // SECTORS_PER_SECOND - seconds[0]
    return ((checksum << 24) | ((length & 0xFFFF) << 8) | toc.num_tracks) & _WORD


def accuraterip_disc_id(toc: DiscToc) -> AccurateRipDiscId:
    """The AccurateRip ID of an audio-only disc with this TOC."""
    starts = [offset - LEAD_IN_SECTORS for offset in toc.track_offsets]
    leadout = toc.leadout - LEAD_IN_SECTORS
    id1 = sum(starts) + leadout
    id2 = sum(max(start, 1) * number for number, start in enumerate(starts, start=1))
    id2 += leadout * (toc.num_tracks + 1)
    return AccurateRipDiscId(id1 & _WORD, id2 & _WORD, cddb_id(toc))
