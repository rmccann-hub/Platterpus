# SPDX-License-Identifier: GPL-3.0-only
"""MusicBrainz Picard can look a disc up from our EAC-layout log (TASKS R212).

**Why this exists.** Picard reads EAC's log to find a disc (*Lookup CD* from a
ripping log), and the parity audit asked whether it reads ours (Part H.6 item
21). It does, for a rip of the whole disc: Picard's own reader, run unchanged on
every EAC-layout log filed on `evidence`, found the rip's own disc ID for 71 of
71 whole-disc rips (the sources are in `TASKS.md` R212). Nothing in Platterpus
calls Picard's reader, so nothing would notice the day a change to the log's
*TOC of the extracted CD* table stopped Picard reading it. This test is that
notice: it applies Picard's rule to the log our writer renders today.

**Picard's rule, copied from its source** (`metabrainz/picard` at
``75e0bc2794319e49c53351f35ffa6ae35d8f6c9a``, unchanged in substance since the
2.9 release): ``picard/disc/eaclog.py:39-85`` finds the table by a header line
of five columns between four ``|``, skips the line under it, and reads rows of
``track | start | length | start sector | end sector`` until one does not
match; ``picard/disc/utils.py:46-76`` drops a last track behind an 11,400-sector
data gap, requires tracks 1 to N, and makes the MusicBrainz TOC from the
lead-out (last end sector + 150 + 1) and each start sector + 150. Copied, not
imported: Picard is not a dependency (`DEPENDENCIES.md`), and two copies agreeing
would prove nothing, so the oracle is not our copy: it is the disc ID cyanrip
computed for the same disc (its ``DiscID:`` line), which EAC's own log of that
disc also gives through the same rule.

**A partial rip** (TASKS R369): its log listed only the selected tracks, and
Picard read the ID of a shorter disc from it (119 filed logs) or refused it (49).
Its table now lists the whole disc, from the scan's TOC checked against the
rip's own disc ID, and without one prints no rows, so Picard refuses the log
rather than misread it. The TOC handed to the writer in these tests is EAC's
own log of the disc read by the copied rule, not anything of ours.
"""

from __future__ import annotations

import base64
import hashlib
import re
from dataclasses import replace
from pathlib import Path
from typing import Final

import pytest

from platterpus.eac_log_export import render_eac_style_log
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.submit_url_toc import DiscToc

_REFERENCE: Final[Path] = Path(__file__).resolve().parents[1] / "output_reference"
_FORK_LOG: Final[Path] = (
    _REFERENCE / "cyanrip_fork_flac" / "cyanrip_fork_police_classics.log"
)
_EAC_LOG: Final[Path] = _REFERENCE / "EAC_flac" / "eac_baseline_police_classics.log"

# --- Picard's reader, as its source has it (see the module docstring) -------

_RE_TOC_TABLE_HEADER: Final[re.Pattern[str]] = re.compile(
    r""" \s*
    \s*.+\s+ \| # track
    \s+.+\s+ \| # start
    \s+.+\s+ \| # length
    \s+.+\s+ \| # start sector
    \s+.+\s*$   # end sector
    """,
    re.VERBOSE,
)
_RE_TOC_TABLE_LINE: Final[re.Pattern[str]] = re.compile(
    r"""
    \s*
    (?P<num>\d+)
    \s*\|\s*
    (?P<start_time>[0-9:.]+)
    \s*\|\s*
    (?P<length_time>[0-9:.]+)
    \s*\|\s*
    (?P<start_sector>\d+)
    \s*\|\s*
    (?P<end_sector>\d+)
    \s*$""",
    re.VERBOSE,
)
_PREGAP_LENGTH: Final[int] = 150
_DATA_TRACK_GAP: Final[int] = 11400


def _picard_toc(text: str) -> tuple[int, ...]:
    """The MusicBrainz TOC Picard reads from a log's text; raises as Picard does."""
    lines = iter(text.splitlines())
    for line in lines:
        if _RE_TOC_TABLE_HEADER.match(line):
            next(lines)
            break
    entries: list[tuple[int, int, int]] = []
    for line in lines:
        found = _RE_TOC_TABLE_LINE.search(line)
        if not found:
            break
        entries.append(
            (int(found["num"]), int(found["start_sector"]), int(found["end_sector"]))
        )
    if len(entries) > 1 and entries[-1][1] - entries[-2][2] == _DATA_TRACK_GAP + 1:
        entries = entries[:-1]
    if not entries:
        raise ValueError("Empty track list")
    if tuple(e[0] for e in entries) != tuple(range(1, len(entries) + 1)):
        raise ValueError("Non-standard track number sequence")
    lead_out = entries[-1][2] + _PREGAP_LENGTH + 1
    return (1, len(entries), lead_out) + tuple(e[1] + _PREGAP_LENGTH for e in entries)


def _disc_id(toc: tuple[int, ...]) -> str:
    """The MusicBrainz disc ID of a TOC (https://musicbrainz.org/doc/Disc_ID_Calculation)."""
    first, last, lead_out, *offsets = toc
    text = f"{first:02X}{last:02X}{lead_out:08X}" + "".join(
        f"{offsets[i] if i < len(offsets) else 0:08X}" for i in range(99)
    )
    digest = base64.b64encode(hashlib.sha1(text.encode("ascii")).digest())  # noqa: S324 — MusicBrainz's own definition of the ID, not security
    return digest.decode("ascii").replace("+", ".").replace("/", "_").replace("=", "-")


def _cyanrip_disc_id(text: str) -> str:
    found = re.search(r"^DiscID:\s+(?P<id>\S{28})\s*$", text, re.MULTILINE)
    assert found is not None, "the reference cyanrip log lost its DiscID line"
    return found["id"]


def test_the_copied_rule_reads_eacs_own_log_of_the_reference_disc() -> None:
    """The copy of Picard's rule is checked on EAC's own log first: it must give
    the disc ID cyanrip computed for the same disc, an independent source."""
    eac = _EAC_LOG.read_text(encoding="utf-16")
    expected = _cyanrip_disc_id(_FORK_LOG.read_text(encoding="utf-8"))
    assert _disc_id(_picard_toc(eac)) == expected == "pNtImOkdBm9RMBIalzx0w9cfsYY-"


def test_picard_reads_the_disc_id_from_the_log_our_writer_renders() -> None:
    """REGRESSION GUARD (R212): the EAC-layout log of a whole-disc rip, as the
    writer renders it now, gives Picard the disc's own ID."""
    raw = _FORK_LOG.read_text(encoding="utf-8")
    parsed = parse_cyanrip_log(raw)
    assert len(parsed.tracks) == 14, "the reference rip is the whole 14-track disc"
    ours = render_eac_style_log(parsed, disc_track_total=14)
    toc = _picard_toc(ours)
    assert toc[1] == 14
    assert _disc_id(toc) == _cyanrip_disc_id(raw)


def _reference_toc() -> DiscToc:
    """The reference disc's TOC as EAC's own log of it gives it, read by the rule."""
    first, last, lead_out, *offsets = _picard_toc(_EAC_LOG.read_text(encoding="utf-16"))
    return DiscToc(
        first_track=first, last_track=last, lead_out=lead_out, offsets=tuple(offsets)
    )


def _partial_log(selected: tuple[int, ...], disc_toc: DiscToc | None) -> str:
    """The writer's EAC-layout log of a rip of ``selected`` from the reference disc."""
    parsed = parse_cyanrip_log(_FORK_LOG.read_text(encoding="utf-8"))
    kept = tuple(t for t in parsed.tracks if t.number in selected)
    assert len(kept) == len(selected), "the reference rip lost a track"
    return render_eac_style_log(
        replace(parsed, tracks=kept), disc_track_total=14, disc_toc=disc_toc
    )


@pytest.mark.parametrize("selected", [(1, 2), (3, 5), (14,)])
def test_picard_reads_the_whole_discs_id_from_a_partial_rips_log(
    selected: tuple[int, ...],
) -> None:
    """REGRESSION GUARD (R369): a rip of some of the disc's tracks gives Picard
    the disc's own ID. Before, tracks 1 and 2 gave a two-track disc's ID with no
    warning, and tracks 3 and 5 were refused."""
    raw = _FORK_LOG.read_text(encoding="utf-8")
    toc = _picard_toc(_partial_log(selected, _reference_toc()))
    assert toc[1] == 14
    assert _disc_id(toc) == _cyanrip_disc_id(raw)


@pytest.mark.parametrize(
    "disc_toc",
    [
        pytest.param(None, id="no-toc"),
        pytest.param(
            replace(_reference_toc(), lead_out=_reference_toc().lead_out + 1),
            id="another-discs-toc",
        ),
    ],
)
def test_a_partial_rips_log_without_its_own_discs_toc_gives_picard_no_rows(
    disc_toc: DiscToc | None,
) -> None:
    """Without the disc's own TOC (none, or one whose disc ID is not the rip's),
    the table has no rows and says why: Picard refuses the log, where a table of
    the selected tracks would have given it a shorter disc's ID."""
    ours = _partial_log((1, 2), disc_toc)
    assert "Not printed: the whole disc's table of contents" in ours
    with pytest.raises(ValueError, match="Empty track list"):
        _picard_toc(ours)
