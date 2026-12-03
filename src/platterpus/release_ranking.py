# SPDX-License-Identifier: GPL-3.0-only
"""Rank the release picker's candidates by the disc's MCN against each barcode (TASKS R208).

**What it is for (a win, after Sound Juicer).** When MusicBrainz offers several
releases for one disc ID, the user picks. The disc itself may carry its
catalogue number, the MCN (``disc_mcn.py``): the UPC/EAN printed as the barcode
on the case. A release whose MusicBrainz barcode is that number is very likely
the pressing in the drive, so it is listed first, and the picker says why.

**A hint, never a pick.** The ranking only orders the list. The picker still
opens and the user still chooses, because a barcode is a property of a product,
not of a pressing: a reissue can keep its barcode, and MusicBrainz's barcode can
be missing or mistyped. So nothing here selects a release on its own, and the
sentence says the match is a reason to look first, not proof.

**How a barcode is compared.** Only an MCN read as 13 ASCII digits, not all
zero (state ``read``), takes part. A barcode is compared as an EAN-13: 13 digits
as they are, a 12-digit UPC-A with the leading ``0`` an EAN-13 gives it, a
14-digit GTIN that starts with ``0`` without it. Anything else (letters, an
EAN-8, an empty barcode) matches nothing; a space or hyphen between digit groups,
which some entries carry, is ignored. ASCII digits only (``re.ASCII``), for the
same reason as ``disc_mcn.py``: ``str.isdigit`` takes characters no barcode has.

**The order.** Matching releases first, the rest after; within each group,
MusicBrainz's own order, so the ranking moves only what the MCN justifies.

Pure, Qt-free, never raises: ``tests/test_release_ranking.py``.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from platterpus.adapters.musicbrainz_client import ReleaseSummary
from platterpus.disc_mcn import MCN_READ, DiscMcn

log = logging.getLogger(__name__)

_DIGITS: Final[re.Pattern[str]] = re.compile(r"^[0-9]{8,14}$", re.ASCII)
_SEPARATORS: Final[re.Pattern[str]] = re.compile(r"[ \-]")


@dataclass(frozen=True)
class McnRanking:
    """The candidates in the order to show them, and the reason for it.

    ``matched`` is how many lead the list because their barcode is the disc's
    MCN; ``reason`` is the sentence the picker shows, "" when the MCN was not
    read and the list is MusicBrainz's order unchanged.
    """

    releases: tuple[ReleaseSummary, ...]
    matched: int = 0
    reason: str = ""

    def is_match(self, index: int) -> bool:
        """True when row ``index`` (in :attr:`releases`) matched the disc's MCN."""
        return 0 <= index < self.matched


def as_ean13(barcode: object) -> str | None:
    """``barcode`` as 13 ASCII digits, or None when it is not a UPC/EAN we compare.

    Never raises: anything that is not a string is None.
    """
    if not isinstance(barcode, str):
        return None
    digits = _SEPARATORS.sub("", barcode.strip())
    if not _DIGITS.match(digits):
        return None
    if len(digits) == 13:
        return digits
    if len(digits) == 12:
        return "0" + digits  # UPC-A is EAN-13 with a leading zero
    if len(digits) == 14 and digits.startswith("0"):
        return digits[1:]  # GTIN-14 with an indicator digit of 0
    return None


def rank_by_mcn(releases: Sequence[ReleaseSummary], mcn: object) -> McnRanking:
    """Put the releases whose barcode is the disc's MCN first, and say why.

    ``mcn`` is the probe's :class:`DiscMcn`; anything else, or an MCN not
    ``read``, leaves the order as MusicBrainz gave it with no reason. Never
    raises.
    """
    candidates = tuple(r for r in releases if isinstance(r, ReleaseSummary))
    if not isinstance(mcn, DiscMcn) or mcn.state != MCN_READ:
        return McnRanking(releases=candidates)
    code = mcn.value
    first = tuple(r for r in candidates if as_ean13(r.barcode) == code)
    rest = tuple(r for r in candidates if as_ean13(r.barcode) != code)
    reason = _reason(code, len(first), len(candidates))
    log.info(
        "release picker: the disc's MCN %s matches the barcode of %d of %d "
        "candidate(s); those are listed first and the user still picks",
        code,
        len(first),
        len(candidates),
    )
    return McnRanking(releases=first + rest, matched=len(first), reason=reason)


def _reason(code: str, matched: int, total: int) -> str:
    """The picker's sentence for ``matched`` of ``total`` barcodes being ``code``."""
    number = f"the catalogue number read from this disc (its MCN, {code})"
    if matched == 0:
        return (
            f"No release's barcode matches {number}, so the list is in "
            "MusicBrainz's order."
        )
    if matched == total:
        return (
            f"Every release's barcode matches {number}, so it does not tell them "
            "apart: pick by the other columns."
        )
    lead = (
        "The first release's barcode"
        if matched == 1
        else (f"The first {matched} releases' barcodes")
    )
    verb = "matches" if matched == 1 else "match"
    return (
        f"{lead} {verb} {number}, so {'it is' if matched == 1 else 'they are'} "
        "listed first and marked ✓. A barcode can be shared by reissues, so "
        "check the release before you pick it."
    )
