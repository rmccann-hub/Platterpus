# SPDX-License-Identifier: GPL-3.0-only
"""Header rows of the EAC-layout log that need a decision table.

Split from :mod:`platterpus.eac_log_export` on 2026-12-03 (TASKS R219 and R220)
because both rows changed and the renderer was already far past the module-size
heuristic. A row here states a *policy or a provenance*, not a measurement the
ripper prints as-is, so it needs a decision table and the reason for it; the
renderer only places the row. ``eac_log_export`` imports them under their old
names (``_gap_handling``, ``_UNREPORTED``), so its callers and tests read
unchanged.

* :func:`gap_handling` is EAC's ``Gap handling`` row. From R219 a pregap the
  ripper could not decide no longer turns the whole row into "undetermined": the
  row states the policy the other tracks show and names the undecided track in
  parentheses, e.g. ``Appended to previous track (track 9's pregap undecided: 94
  or 95 frames)``. Round 42 printed "undetermined" in 50 of 54 logs because of
  that one track (``docs/eac-parity.md`` Part H, C1).
* :func:`encoder_lines` names the program that encoded the files (R220): cyanrip
  itself, in-process through libavcodec, with the versions its own ``Encoder:``
  row states. Until 2026-12-03 the header said ``FLAC encoder: flac 1.5.0,
  metaflac 1.5.0``, the host tools the launch-time probe found, which encoded
  nothing on most rips. Host ``flac`` encodes only a track a CTDB repair
  rewrote (``adapters/flac_rewrite.py``), so it is named for those tracks only,
  and ``metaflac`` writes tags and pictures, which is not encoding.

Pure; no Qt, no I/O; never raises.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from typing import Final

from platterpus import diagnostics, inbound_text
from platterpus.parsers.rip_log import RippingInfo
from platterpus.safe_int import int_or_none

log = logging.getLogger(__name__)

# The one wording for "EAC prints a value here and cyanrip doesn't report it".
# A single constant so no row invents its own phrasing, and so a reader can grep
# the log for everything we couldn't fill. Defined here, not in the renderer,
# because this module's rows use it and the renderer imports this module.
UNREPORTED: Final[str] = "(not reported by the ripper)"

#: EAC's two Gap handling phrases this log may print, spelled once.
APPENDED: Final[str] = "Appended to previous track"
NOT_DETECTED: Final[str] = "Not detected, thus appended to previous track"

# cyanrip's `Gaps:` line reporting that the disc's TOC declared no pregaps. It is
# free text, so match the sense rather than the exact phrasing: 0.9.3 prints
# "None signalled" and a future wording change must not silently flip the row.
_GAP_NONE_SIGNALLED: Final[re.Pattern[str]] = re.compile(r"\bnone\b", re.IGNORECASE)
# The fork enumerates the block per track instead of summarising it:
#   "0 frame pregap in track 1, unmerged"
# Read the FRAME COUNT and the mode, because the literal word "none" is absent
# from that wording — so a `\bnone\b`-only test fell through to the STRONGER
# claim ("Appended to previous track") for a disc where cyanrip had reported
# zero frames and "unmerged". Same category error that cost v0.5.18,
# reintroduced by a ripper wording change rather than by a code change
# (audit, 2026-07-31).
# The fork's proposed line for a pregap its sub-channel search could not determine
# (round 31 lap 1 S27): `pregap of track N unknown (reason)`. "None signalled" is
# then printed only when every search succeeded.
# `.29` (the fork's round 38 lap 3 S4, `cyanrip@f932d6c2:src/cyanrip_log.c:617-641`)
# prints a search narrowed to one sector as `pregap of track 9: 94 or 95 frames
# (undecided)`: no more decided than `unknown`, so it decides the row the same way.
# The groups (R219) carry what the row now names: the reason an unknown gives, and
# the two lengths an undecided search left. Bounded, like every value we echo.
_GAP_UNKNOWN: Final[re.Pattern[str]] = re.compile(
    r"\bpregap\s+of\s+track\s+(?P<track>\d{1,4})"
    r"(?:\s+unknown\b(?:\s+\((?P<reason>[^()\n;]{1,80})\))?"
    r"|:\s+(?P<shorter>\d{1,9})\s+or\s+(?P<longer>\d{1,9})\s+frames\s+\(undecided\))",
    re.I,
)
_GAP_PER_TRACK: Final[re.Pattern[str]] = re.compile(
    r"(?P<frames>\d{1,9})\s+frames?\s+pregap\s+in\s+track\s+(?P<track>\d{1,4})"
    r"\s*,\s*(?P<mode>[^;]+)"
)
# The fork's pregap ACTIONS, verbatim from its published provider contract
# (`docs/handshake/inbound/round-6.md`, `cyanrip_main.c:1090`-`1111`): `unmerged`,
# `merging into track %i`, `dropping`, `merging`, `splitting off into a new track,
# number %i`. Only the two `merging` forms fold the gap's audio into the previous
# track, which is what EAC's "Appended to previous track" asserts. COPIED, never
# guessed: a list of four tokens the fork emits none of (`merged`, not `merging`)
# cost this row on every disc with a real pregap until the rig showed it
# (2026-08-04), and `tests/test_eac_log_export.py` reads their published block.
_GAP_MODE_APPENDED: Final[tuple[str, ...]] = ("merging",)
#: Actions with **no EAC equivalent**: they discard or relocate the gap's audio rather
#: than appending it. Claiming either EAC phrase for these would be false, so the row
#: goes unreported and the mode is named in the log.
_GAP_MODE_NO_EAC_EQUIVALENT: Final[tuple[str, ...]] = ("dropping", "splitting off")


def _safe_track_number(raw: str) -> int | None:
    """A track number off the fork's Gaps block, or ``None``. Never raises.

    The regex already bounds it to 1–4 digits, so this is belt rather than braces —
    but this module renders an archival artifact and the parse-never-raises rule
    applies to every value that came from a dependency's text.
    """
    return int_or_none(raw)


def _undecided_notes(text: str) -> list[str]:
    """One note per track after the first whose pregap the ripper could not decide.

    ``track 9's pregap undecided: 94 or 95 frames`` for `.29`'s narrowed search,
    ``track 3's pregap unknown: sub-channel unreadable`` for an unknown with a
    reason, and ``track 3's pregap unknown`` without one. Track 1's pregap cannot
    be appended anywhere, so an unknown there changes nothing this row says.
    The reason is the ripper's own text, screened, because it is echoed into an
    archival file (``inbound_text``).
    """
    notes: list[str] = []
    for match in _GAP_UNKNOWN.finditer(text):
        number = _safe_track_number(match.group("track"))
        if number is None or number == 1:
            continue
        if match.group("shorter") is not None:
            notes.append(
                f"track {number}'s pregap undecided: {match.group('shorter')} or "
                f"{match.group('longer')} frames"
            )
            continue
        reason = (match.group("reason") or "").strip()
        note = f"track {number}'s pregap unknown"
        if reason:
            note += f": {inbound_text.screen_line(reason).text}"
        notes.append(note)
    return notes


def gap_handling(info: RippingInfo, cyanrip: bool) -> str:
    """EAC's Gap handling row — a *policy*, stated in EAC's own vocabulary.

    The distinction that cost a release: cyanrip's `Gaps:` block reports what the
    disc **signalled** ("None signalled"), while EAC's row states what the ripper
    **did with** the gaps; echoing the one into the other put a detection result
    in a policy field (found on the rig, 2026-07-30).

    Both EAC values are used, and both halves of each are evidenced:

    * "Not detected, thus appended to previous track" — when cyanrip signals none.
      "Not detected" is cyanrip's own report; "appended to previous track" is its
      documented default, which Platterpus never overrides (it passes no `-p` —
      see docs/dependency-contracts.md).
    * "Appended to previous track" — when gaps *were* signalled. Same policy, no
      detection caveat to add.

    **A pregap the ripper could not decide (TASKS R219).** Until 2026-12-03 one
    unknown or undecided pregap on any track after the first made the whole row
    read "(undetermined: the ripper could not measure a pregap)". The rule was
    honest and the row useless: `.35` reports track 9 of the reference disc as
    `94 or 95 frames (undecided)` in every whole-disc rip, so 50 of 54 round 42
    logs said "undetermined" for a disc where every other pregap was measured and
    merged. Now the policy is decided from the tracks that WERE measured, and the
    undecided track is named beside it: ``Appended to previous track (track 9's
    pregap undecided: 94 or 95 frames)``. It never says "Not detected" beside an
    undecided track: that would turn an unknown into a negative. The policy half
    is still true of the undecided track, because the merge is cyanrip's default
    for every gap, and this parenthetical says the length is what is not known.

    A log from some other ripper gets `UNREPORTED`: its gap policy is not knowable
    from a parsed engine name, and every sibling row in this block already says so
    rather than guess.

    **On stock cyanrip 0.9.3 this row disagrees with a real EAC log of the same
    disc, and that is the point**: 0.9.3 finds no pregap where EAC lists ten, so
    it renders "Not detected, thus appended". The fork reads the pregaps from the
    sub-channel and finds exactly EAC's ten, to the hundredth (measured
    2026-08-04 against `output_reference/EAC_flac/`), so on the fork the row reads
    EAC's phrase because the evidence earns it. Both are pinned in
    `tests/test_eac_log_export.py` on the real baseline.
    """
    if not cyanrip:
        return UNREPORTED
    text = info.gap_detection or ""
    if not text:
        return UNREPORTED
    policy = _gap_policy(text)
    notes = _undecided_notes(text)
    if not notes:
        return policy
    log.warning(
        "cyanrip could not decide every pregap (%s), so EAC's Gap handling row "
        "names those tracks beside the policy the measured ones show",
        "; ".join(notes),
    )
    if policy in (APPENDED, NOT_DETECTED):
        # Never "Not detected" beside an undecided track: see the docstring.
        return f"{APPENDED} ({'; '.join(notes)})"
    # A row left unreported for another reason stays unreported: an undecided
    # length does not make a policy EAC lacks any more reportable.
    return policy


def _gap_policy(text: str) -> str:
    """The row from the gaps the ripper DID measure; undecided lines match nothing here.

    An undecided or unknown line has no frame count and no action, so neither
    pattern below reads it: the decision is the measured tracks' alone, and
    :func:`gap_handling` names the undecided ones beside it.
    """
    if _GAP_NONE_SIGNALLED.search(text):
        return NOT_DETECTED
    # The fork's per-track enumeration. Decide from the MEASURED frame counts:
    # all-zero means the ripper found no gap audio at all, which is the same fact
    # "None signalled" states, so it must render the same way.
    per_track = _GAP_PER_TRACK.findall(text)
    if not per_track:
        return APPENDED
    # DECIDE FROM THE APPENDABLE GAPS ONLY — non-zero, and on a track that HAS a
    # previous track. Track 1's pregap cannot be appended anywhere, so its mode
    # (typically `unmerged`) is not a deviation from EAC, which likewise reports
    # its track-1 pre-gap without appending it to anything.
    appendable = [
        m for m in per_track if int(m[0]) > 0 and _safe_track_number(m[1]) != 1
    ]
    if not appendable:
        # No gap this rip could have appended. That is the same fact
        # "None signalled" states, so it must render the same way.
        return NOT_DETECTED
    modes = " ".join(m[2].casefold() for m in appendable)
    blocked = [t for t in _GAP_MODE_NO_EAC_EQUIVALENT if t in modes]
    if blocked:
        # These change what audio exists, which EAC never does. Naming the mode
        # is the point: the old message quoted 120 chars of the whole block and
        # left the reader to spot which word was the problem.
        log.warning(
            "cyanrip gap action(s) %s have no EAC equivalent (they discard or "
            "relocate the gap's audio), so EAC's Gap handling row is left "
            "unreported rather than claiming a policy EAC does not have",
            ", ".join(blocked),
        )
        return UNREPORTED
    if any(token in modes for token in _GAP_MODE_APPENDED):
        return APPENDED
    if "unmerged" in modes:
        # Detected and deliberately NOT appended. EAC has no string for this —
        # its own row only ever asserts appending — so say nothing rather than
        # pick whichever phrase is closer.
        log.warning(
            "cyanrip left pregap(s) unmerged on track(s) after the first, which "
            "EAC's Gap handling row has no wording for — leaving it unreported"
        )
        return UNREPORTED
    # A mode outside their published set: a fork change we have not consumed.
    log.warning(
        "unrecognised cyanrip gap action in %r — not one of the five in the "
        "fork's published contract (docs/handshake/inbound/); leaving EAC's Gap "
        "handling row unreported rather than guessing the policy",
        diagnostics.bounded_chars(text, head=100, tail=100),
    )
    return UNREPORTED


def encoder_lines(
    cyanrip: bool,
    info: RippingInfo,
    encoder_versions: Mapping[str, str],
    repaired_tracks: Iterable[int],
) -> list[str]:
    """The header's encoder provenance: what wrote the files, and what rewrote any.

    * cyanrip encodes every track itself, in-process through libavcodec, so the
      line names cyanrip and the libraries its own ``Encoder:`` row states. A
      log without that row (a build before it was printed) still names cyanrip,
      and says the version was not stated rather than borrowing the host's.
    * A log another ripper wrote gets no encoder line: what encoded it is not
      knowable from the log, and a host tool's version would be a guess.
    * A track a CTDB repair rewrote was re-encoded by host ``flac``
      (``adapters/flac_rewrite.py``), so that line names ``flac`` with the
      version the launch-time probe measured, and the tracks. The log is
      rendered again when a repair lands (G3), which is when this line appears.

    ``encoder_versions`` is ``build_info.encoder_versions``'s answer; only its
    ``flac`` entry is read here (``ffmpeg`` is the derived-format line's).
    """
    out: list[str] = []
    if cyanrip:
        fmt = (info.output_formats or "").strip()
        label = "FLAC" if not fmt or "flac" in fmt.casefold() else fmt.upper()
        stated = (info.encoder or "").strip()
        libraries = (
            f"with {stated}"
            if stated
            else "through libavcodec (its log does not state the version)"
        )
        out.append(f"  {label} encoder: cyanrip, in-process, {libraries}.")
    repaired = sorted({n for n in repaired_tracks if isinstance(n, int)})
    if repaired:
        flac = encoder_versions.get("flac")
        tool = f"flac {flac}" if flac else "flac (version not measured)"
        listed = ", ".join(str(n) for n in repaired)
        noun = "track" if len(repaired) == 1 else "tracks"
        out.append(f"  Re-encoded after a CTDB repair, by {tool}: {noun} {listed}.")
    return out


def used_interface(read_libraries: str) -> str:
    """EAC's ``Used interface`` row: the method, and the libraries that read the disc.

    EAC names the interface it read through; ours named the library and no
    version, so two rips read through different libcdio-paranoia releases could
    not be told apart (our parity table's Part B). cyanrip ``.39`` prints
    ``Read libraries:``, each library as it reports itself at run time (the
    fork's round 46 lap 1 S9), and the row carries it as printed. A log from an
    earlier build keeps the row it always had. Pure, never raises.
    """
    method = "Native Linux SCSI/MMC"
    libraries = read_libraries.strip() if isinstance(read_libraries, str) else ""
    return f"{method} ({libraries})" if libraries else f"{method} (libcdio-paranoia)"
