"""The single, pure AccurateRip "is this rip trustworthy?" verdict.

This lives in its own Qt-free module because **more than one surface needs the
same answer**: the results-pane verdict banner (`ui/rip_progress`), the
machine-readable rip report (`rip_report`), and any future consumer. Keeping it
here (not in a UI module) is the "one definition of verified" rule from
docs/ux-design-principles.md — duplicating it is exactly the bug that made the
disc-info panel disagree with the banner.

It builds on the per-track predicate in `parsers/rip_log`
(`track_accuraterip_verified`, confidence ≥ 1), so the whole-disc verdict and
the per-track checkmarks can never diverge.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Final

from platterpus.accuraterip_standing import (
    AR_STANDING_IN_DATABASE,
    accuraterip_standing,
)
from platterpus.data_tracks import (
    audio_track_totals,
    data_track_numbers,
    data_track_sentence,
    is_data_track,
)
from platterpus.parsers.rip_log import accuraterip_is_match, track_accuraterip_verified
from platterpus.reread_limit import stopped_on_request


def _audio_tracks(rip_log: object) -> list[object]:
    """Tracks AccurateRip has *anything* to say about (a Copy CRC or any result).

    Split out because the verdict needs both this list and the log's full track
    list: a track that failed outright produces neither a CRC nor an AR line, so
    it is invisible here — and comparing the two is what stops a dead track from
    being silently dropped from the denominator (audit finding, 2026-07-28).
    """
    tracks = getattr(rip_log, "tracks", ()) or ()
    return [
        t
        for t in tracks
        # A data track never carries a Copy CRC or an AccurateRip row (the parser
        # files its `CRC32:` as `data_crc32`), so this is belt and braces: it keeps
        # the list audio-only even if a future shape gives one a CRC.
        if not is_data_track(t)
        and (
            bool(getattr(t, "copy_crc", ""))
            or getattr(t, "accuraterip_v1", None) is not None
            or getattr(t, "accuraterip_v2", None) is not None
            or getattr(t, "accuraterip_offset", None) is not None
        )
    ]


def track_has_unverified_skips(track: object) -> bool:
    """True when paranoia gave up verifying a read and AccurateRip did not prove it.

    A ``SKIP`` in a track's paranoia counts is libcdio-paranoia giving up on a
    read it could not verify within its retries and keeping what it had
    (cdparanoia shows it as an uncorrected error). cyanrip's ``Ripping errors:``
    counts only reads that failed outright (``cyanrip@174a134:src/cyanrip_main.c:
    537-553``), so a track can carry thousands of skips under "No errors
    occurred": track 18 of the 2026-10-04 rig run had 2,586. An exact
    AccurateRip match proves the audio however it was read, so only a track
    without one counts. Any skip counts: unlike the other counters, a skip is
    not routine work, so zero is the line, not a threshold. Never raises.
    """
    counts = getattr(track, "paranoia_counts", None) or {}
    skips = counts.get("SKIP", 0) if isinstance(counts, dict) else 0
    return (
        isinstance(skips, int) and skips > 0 and not track_accuraterip_verified(track)
    )


def track_accuraterip_partial(track: object) -> bool:
    """True when only one frame of a track (cyanrip's ``Accurip 450``) matched.

    Named "offset-variant" in code and reports for historical reasons; what it
    establishes is in :mod:`platterpus.one_frame_match`, and it is not a pressing.

    The single definition, because three surfaces used to compute it three ways.
    An ``accuraterip_offset`` *attribute* is set whenever cyanrip printed an
    "Accurip 450:" line at all — **including** ``(not found, either a new
    pressing, or bad rip)``. Counting the line's presence therefore reported a
    partial match for a track that matched nothing, so the banner said "matched
    an offset-variant pressing" while the table beside it said "—" (audit
    finding, 2026-07-28). A partial is a *match* (confidence ≥ 1) at the variant
    offset and no exact match. Reads via ``getattr``; never raises.
    """
    if track_accuraterip_verified(track):
        return False
    return accuraterip_is_match(getattr(track, "accuraterip_offset", None))


def accuraterip_counts(rip_log: object) -> tuple[int, int, int]:
    """Return ``(total_audio, verified, partial)`` for a rip log.

    ``total_audio`` counts tracks AccurateRip has anything to say about (a Copy
    CRC or any AR result), ``verified`` those that matched exactly (confidence
    ≥ 1), and ``partial`` those where only one frame ("Accurip 450") matched,
    with no exact match (see :mod:`platterpus.one_frame_match`). The single source both
    :func:`accuraterip_verdict` and :func:`reconcile_ar_ctdb` read, so the
    banner, the JSON, and the reconciliation line can never disagree on the
    tally. Pure; reads via ``getattr`` and never raises.

    Note the denominator: ``total_audio`` can be **smaller** than the log's track
    count when a track failed outright. Callers that render a "clean sweep"
    headline must compare it against ``len(rip_log.tracks)`` themselves — or use
    :func:`accuraterip_verdict`, which already does.
    """
    audio = _audio_tracks(rip_log)
    total = len(audio)
    verified = sum(1 for t in audio if track_accuraterip_verified(t))
    partial = sum(1 for t in audio if track_accuraterip_partial(t))
    return total, verified, partial


_SUMMARY: Final[re.Pattern[str]] = re.compile(
    r"^(?P<hit>\d{1,3})/(?P<total>\d{1,3}) tracks? ripped accurately(?P<rest>.{0,80})$"
)


def recount_accuraterip_summary(
    summary: str | None, tracks: Sequence[object]
) -> str | None:
    """The ripper's ``N/M tracks ripped accurately`` line, ``N`` recounted.

    cyanrip prints the line once, from the first pass. After a securing pass
    swaps a re-read in, the report and the window's fallback still quoted it, so
    a round-27 report said ``12/14`` beside a verdict of 13 of 14 (2026-10-19,
    P4). ``N`` becomes the tracks AccurateRip verified in ``tracks``, capped at
    the ripper's ``M``; any other shape is returned unchanged. Never raises.
    """
    if not summary:
        return summary
    match = _SUMMARY.match(summary)
    if match is None:
        return summary
    try:
        total = int(match.group("total"))
        hit = sum(1 for t in tracks if track_accuraterip_verified(t))
    except (TypeError, ValueError):
        return summary
    return f"{min(hit, total)}/{total} tracks ripped accurately{match.group('rest')}"


def accuraterip_rejected_count(rip_log: object) -> int:
    """Tracks AccurateRip compared and did not verify, one-frame matches included.

    A track the database has no entry for is not counted: AccurateRip made no
    finding about it. Used to keep a CTDB match from showing green beside a
    track AccurateRip rejected (2026-10-19, P1). Pure; never raises.
    """
    try:
        return sum(
            1
            for t in _audio_tracks(rip_log)
            if track_accuraterip_contradiction(t) is not None
        )
    except (AttributeError, TypeError, ValueError):
        return 0


#: :func:`track_accuraterip_contradiction`: frame 450 matched AccurateRip and the
#: whole track did not. The owner's yardstick (plan of record, 2026-10-26, §2)
#: calls such a track WRONG: the frame match places the pressing, so a whole-track
#: mismatch means the audio differs from it.
AR_CONTRADICTION_WRONG: Final[str] = "wrong"
#: :func:`track_accuraterip_contradiction`: AccurateRip has an entry for this
#: track, compared it, and nothing matched, not even frame 450. Not proven wrong,
#: because no frame places the pressing, but contradicted all the same.
AR_CONTRADICTION_DIFFERS: Final[str] = "differs"


def track_accuraterip_contradiction(track: object) -> str | None:
    """How AccurateRip contradicts this track's copy, or None when it does not.

    **The one predicate behind "never a clean word over a track AccurateRip
    contradicts"** (row 8 of the plan of record, 2026-10-26). The EAC-layout log's
    per-track verdict and disc-level sentence, the report's per-track
    ``accuraterip_contradiction`` and the results table's Status cell all ask it,
    so no surface can call a track fine that another calls wrong. The worst
    outcome the owner names, *a wrong track reported as fine*, is a disagreement
    between this answer and a clean word printed beside it.

    * :data:`AR_CONTRADICTION_WRONG` when only frame 450 matched
      (:func:`track_accuraterip_partial`). On the Police disc's secure re-read of
      2026-10-21, track 3 read ``3D8FCF0C`` four times, matched frame 450 at
      confidence 200 and no whole-track checksum, and the EAC-layout log said
      "confirmed across 4 secure re-reads … Copy OK" over it.
    * :data:`AR_CONTRADICTION_DIFFERS` when either version's state is
      :data:`AR_STATE_NO_MATCH`: compared, and the read is not one of the copies.
    * None for an exact match (it proves the bytes however they were read), for a
      track AccurateRip has no entry for or was never asked about, and for a data
      track, which AccurateRip does not cover.

    Reads with ``getattr``; never raises.
    """
    try:
        if is_data_track(track) or track_accuraterip_verified(track):
            return None
        if track_accuraterip_partial(track):
            return AR_CONTRADICTION_WRONG
        offset = getattr(track, "accuraterip_offset", None)
        lookup = getattr(track, "accuraterip_lookup", None)
        for name in ("accuraterip_v1", "accuraterip_v2"):
            state = accuraterip_state(getattr(track, name, None), offset, lookup)
            if state == AR_STATE_NO_MATCH:
                return AR_CONTRADICTION_DIFFERS
        return None
    except (AttributeError, TypeError, ValueError):
        return None


def accuraterip_contradictions(rip_log: object) -> list[tuple[object, str]]:
    """``(track number, finding)`` for each track :func:`track_accuraterip_contradiction`
    contradicts, in log order; ``[]`` when none is.

    The rip-level form of that one predicate, for every surface that words a
    whole rip: the status line, the report's ``health_status``, the EAC-layout
    log's health lines and the disc panel's AccurateRip row (TASKS R112, the
    2026-11-03 Full acceptance run's review A1/A2). Never raises.
    """
    try:
        tracks = getattr(rip_log, "tracks", ()) or ()
        return [
            (getattr(t, "number", "?"), kind)
            for t in tracks
            if (kind := track_accuraterip_contradiction(t)) is not None
        ]
    except (AttributeError, TypeError, ValueError):
        return []


# --- The one AccurateRip state classification --------------------------------
#
# Lifted here from `ui/rip_progress` (2026-07-30). Two surfaces render this fact
# — the EAC-compatible log's per-track line and the results table's v1/v2 cells —
# and they had *different state sets*: the log grew a fourth state ("cannot be
# verified as accurate") in 2026-07-28 on the grounds that saying "not present in
# the database" about a track the database DOES have is a false claim, and the
# table never got it. So the screen made the exact claim the log fix removed.
#
# A cross-surface test now guards their agreement, but a test that watches two
# copies is weaker than one definition. This is that definition: both renderers
# ask it *which state* a track is in and only decide how to word it. The states
# themselves therefore cannot diverge, and the test's job becomes exhaustiveness —
# every state must be rendered distinctly by every surface — which is a stronger
# property than agreement by coincidence.
#
# Plain strings rather than an Enum: they are only ever compared against these
# constants, and a string keeps log and debugger output readable.
AR_STATE_VERIFIED: str = "verified"  # exact checksum match, confidence >= 1
# The VALUE is historical and stays (reports carry it); the state is "only frame
# 450 matched", which is not a pressing — see `one_frame_match`.
AR_STATE_OFFSET_VARIANT: str = "offset-variant"
AR_STATE_NO_MATCH: str = "no-match"  # in the database, our read matched nothing
AR_STATE_ABSENT: str = "absent"  # nothing in the database to compare against
AR_STATE_NO_DATA: str = "no-data"  # this AR version reported nothing at all
# No lookup happened, so the database has said NOTHING about this track either
# way. Distinct from `absent` ("looked, the disc is not there") and from
# `no-match` ("looked, the disc is there, our read is not one of the copies").
AR_STATE_NOT_CHECKED: str = "not-checked"

# Every state the classifier can return. A renderer that handles a subset of
# these is a renderer with a silent hole, which is precisely what happened — so
# the set is exported for the consistency test to enumerate rather than being
# rediscovered by reading if-chains.
AR_STATES: frozenset[str] = frozenset(
    {
        AR_STATE_VERIFIED,
        AR_STATE_OFFSET_VARIANT,
        AR_STATE_NO_MATCH,
        AR_STATE_ABSENT,
        AR_STATE_NO_DATA,
        AR_STATE_NOT_CHECKED,
    }
)


# The `Accurip:` status texts that mean NO comparison took place. Matched as
# substrings, casefolded, so a reworded variant still lands — and negatives are
# listed rather than positives because a *positive* list would have to be complete
# to be safe, while a negative list only has to be right about what it names.
_LOOKUP_DID_NOT_HAPPEN: tuple[str, ...] = ("disabled", "error", "not attempted")
# ...and the ones that mean the lookup ran and the disc simply is not there.
_LOOKUP_FOUND_NOTHING: tuple[str, ...] = ("not found", "not present", "not in database")


def accuraterip_lookup_happened(lookup: str | None) -> bool | None:
    """Did a database lookup take place? True / False / None for "not stated".

    Pure, and never raises. ``lookup`` is the verbatim text of cyanrip's per-track
    ``Accurip:`` row.
    """
    if not lookup:
        return None
    text = lookup.casefold()
    if any(token in text for token in _LOOKUP_DID_NOT_HAPPEN):
        return False
    if any(token in text for token in _LOOKUP_FOUND_NOTHING):
        # The lookup ran; the disc was not there. That IS a comparison attempt, so
        # it is "happened" — the classifier separates it from a match below.
        return True
    return True


#: The database's best confidence for this track, inside cyanrip's per-track
#: ``Accurip:`` status text: ``disc found in database (max confidence: 200)``.
_DB_MAX_CONFIDENCE: re.Pattern[str] = re.compile(
    r"max\s+confidence:\s*(?P<value>\d+)", re.IGNORECASE
)


def accuraterip_db_max_confidence(lookup: str | None) -> int | None:
    """The highest confidence AccurateRip holds for this track, or ``None``.

    **Why this is worth surfacing at all.** A track's own confidence answers "how
    many other people got this same checksum". The database's *maximum* answers
    "how many got the most popular one". Alone, the first is close to
    meaningless: confidence 3 is excellent on an obscure disc and a warning sign
    on a famous one. Together they are the **different-pressing** signal — the one
    AccurateRip fact that changes what a person should actually do, because a
    low own-confidence against a high maximum means most people's discs disagree
    with yours, and that is a pressing difference rather than a bad rip.

    We have been throwing it away. cyanrip has printed it on every per-track
    ``Accurip:`` row all along; we captured the row as free text for the
    lookup-happened predicate and never read the number (found 2026-08-24 by a
    capability audit against the previous backend, which structures both and
    renders ``(confidence 3 of 200)`` — ``whipper-team/whipper:result/accurip.py:229-237``,
    cited by repository because a source claim needs one).

    Pure, never raises, and deliberately **not** a stored field: the raw status
    text is already in the report, so parsing it into a second place would be one
    fact in two slots — the shape `CLAUDE.md` names as a lifetime mismatch. One
    function, N callers, derived on demand.
    """
    if not lookup:
        return None
    match = _DB_MAX_CONFIDENCE.search(lookup)
    if match is None:
        return None
    try:
        return int(match.group("value"))
    except ValueError:  # pragma: no cover — the pattern only matches digits
        return None


def accuraterip_confidence_text(result: object, lookup: str | None) -> str:
    """``"200 of 200"``, or just ``"3"`` when the database maximum is unknown.

    The single renderer for the pair, so the results table, the report and any
    future surface cannot describe one track's standing three different ways.
    Returns ``""`` when the track has no confidence of its own to report.
    """
    own = getattr(result, "confidence", None)
    if own is None:
        return ""
    db_max = accuraterip_db_max_confidence(lookup)
    # Only ever "N of M" where M is genuinely the larger figure. A max BELOW the
    # track's own confidence is not a comparison we can explain, so we show the
    # number we are sure of rather than an ordering that reads as a bug.
    if db_max is None or db_max < own:
        return str(own)
    return f"{own} of {db_max}"


def accuraterip_compared(result: object, lookup: str | None = None) -> bool:
    """True when this AR result proves a database comparison actually happened.

    ``lookup`` is cyanrip's per-track ``Accurip:`` status text and is consulted
    FIRST, because it is the only thing in the log that states this directly.

    The fallback evidence is ``local_crc`` — the checksum *we* computed for the
    track. That used to be the whole test, on the stated reasoning that cyanrip
    only prints a per-track ``Accurip v1/v2:`` row when the disc was found. **That
    reasoning was false.** cyanrip prints those rows in every state, `disabled`
    included, so the predicate was effectively unconditional: it made
    :data:`AR_STATE_ABSENT` unreachable for a cyanrip log, and a disc nobody had
    ever looked up rendered as "in DB, no match" — a claim both that the disc is
    in the database and that our read disagreed with it (audit, 2026-07-31).

    The CRC fallback is kept for logs that carry no status row at all — the
    legacy format's, where a local CRC really does evidence a comparison — so
    this change cannot reclassify an existing legacy-format rip.

    Reads via ``getattr`` so it never raises on an unexpected shape.
    """
    stated = accuraterip_lookup_happened(lookup)
    if stated is not None:
        return stated
    return bool(getattr(result, "local_crc", None))


def accuraterip_state(
    result: object, offset_result: object, lookup: str | None = None
) -> str:
    """Classify one AR column (v1 or v2) into exactly one of :data:`AR_STATES`.

    ``result`` is the track's v1 or v2 result; ``offset_result`` is its +450
    frame-450 result (cyanrip's "Accurip 450:"), shared by both columns
    because it describes the same track. ``lookup`` is the track's ``Accurip:``
    status text — defaulted so a caller without it degrades to the previous
    behaviour rather than failing. Pure and never raises.
    """
    # An exact match outranks everything — a real match is never downgraded.
    if accuraterip_is_match(result):
        return AR_STATE_VERIFIED
    # Partially accurate: the whole-track checksums missed, frame 450 hit.
    if accuraterip_is_match(offset_result):
        return AR_STATE_OFFSET_VARIANT
    # Nothing matched. Did we have anything to match *against*? Either result
    # carrying our computed checksum means the disc was in the database and this
    # read simply is not one of the stored copies.
    # Nothing matched. Before deciding *why*, ask whether anyone looked: a
    # comparison that never happened cannot have failed, and saying it did is the
    # sharpest way this screen can mislead.
    if accuraterip_lookup_happened(lookup) is False:
        return AR_STATE_NOT_CHECKED
    if lookup and any(token in lookup.casefold() for token in _LOOKUP_FOUND_NOTHING):
        # Looked, and the disc is not in the database. Says nothing about the rip.
        return AR_STATE_ABSENT
    if accuraterip_compared(result, lookup) or accuraterip_compared(
        offset_result, lookup
    ):
        return AR_STATE_NO_MATCH
    if result is None:
        return AR_STATE_NO_DATA
    return AR_STATE_ABSENT


#: Which of a track's two columns (v1, v2) summarises it: the best one, so an
#: exact match in either column is a verified track, as
#: ``track_accuraterip_verified`` says. `no-data` ranks above `not-checked`
#: because a lookup that left no result is nearer an answer than no lookup.
_TRACK_STATE_RANK: Final[tuple[str, ...]] = (
    AR_STATE_VERIFIED,
    AR_STATE_OFFSET_VARIANT,
    AR_STATE_NO_MATCH,
    AR_STATE_ABSENT,
    AR_STATE_NO_DATA,
    AR_STATE_NOT_CHECKED,
)


def track_accuraterip_state(track: object) -> str:
    """One track's AccurateRip state: the best of its v1 and v2 columns.

    The per-column classifier is :func:`accuraterip_state`; this is the one
    summary of a whole track, for a caller that reports a track rather than a
    column (the paired rips of section P6, ``uiscript/accuracy_grading.py``).
    ``uiscript/artifact_grading._track_ar_state`` delegates here (TASKS R73),
    so ``expect-accuraterip`` grades a track by this same ranking. Pure; never
    raises (an unexpected shape reads as ``not-checked``).
    """
    try:
        offset = getattr(track, "accuraterip_offset", None)
        lookup = getattr(track, "accuraterip_lookup", None)
        states = [
            accuraterip_state(getattr(track, column, None), offset, lookup)
            for column in ("accuraterip_v1", "accuraterip_v2")
        ]
    except (AttributeError, TypeError, ValueError):
        return AR_STATE_NOT_CHECKED
    return min(states, key=_TRACK_STATE_RANK.index)


def expected_track_total(
    disc_track_total: int | None, only_tracks: Sequence[int] | None
) -> int | None:
    """How many tracks this rip was **asked** to produce. The missing concept.

    This tiny function exists because the same bug has now shipped four times
    (v0.5.9, twice in v0.5.12, and again in this cycle), and every fix corrected
    one surface instead of naming the thing they disagreed about. There are three
    defensible meanings of "how many tracks should there be", and code that says
    `total` picks one by accident:

    * **the disc's** track count — right for "did we get the whole disc?";
    * **the logged** track count — what a parsed log happens to contain, which
      shrinks when a rip stops early (that is the bug fixed a few hours ago);
    * **the requested** count — the disc's, unless the user deselected tracks in
      the Rip? column, in which case it is what they asked for.

    The last one is what a completeness verdict actually needs, and getting it
    wrong is visible in *both* directions. Using the logged count let a cancelled
    2-of-14 rip call itself "Bit-perfect: all 2 tracks". Then using the disc count
    made a **deliberate** 2-of-14 rip — the Rip? column exists precisely so that is
    possible — warn that "12 tracks were never ripped", which is not a fault, it is
    the user's own choice reported as a failure. Both readings are wrong; neither is
    fixed by patching one renderer.

    ``only_tracks`` is ``RipParameters.only_tracks``: empty means "all of them".
    Returns ``None`` when the disc total is unknown, which callers already treat as
    "fall back to whatever the log contains".
    """
    if only_tracks:
        # A deliberate subset. The user asked for these, so these are all there
        # should be — a complete rip of a selection is COMPLETE.
        return len(only_tracks)
    if disc_track_total and disc_track_total > 0:
        return disc_track_total
    return None


def _shortfall_phrase(never_ripped: int, no_result: int, outcome_status: str) -> str:
    """Name *why* the verdict's numerator falls short of the disc's track count.

    Kept separate and pure so the wording is testable on its own. The two causes
    read very differently to a user — "never extracted" is something they did (or
    a failure that stopped the rip), while "produced no result" means the track is
    on disk but AccurateRip had nothing to say about it — so they are never
    collapsed into one number. When the rip's own outcome explains the first
    cause, it is named: "the rip was cancelled" is the sentence that turns a
    confusing shortfall into an obvious one.
    """
    status = (outcome_status or "").strip().casefold()
    parts: list[str] = []
    if never_ripped:
        noun = "track was" if never_ripped == 1 else "tracks were"
        reason = (
            f"the rip was {status} so " if status in {"cancelled", "failed"} else ""
        )
        parts.append(f"{reason}{never_ripped} {noun} never ripped")
    if no_result:
        noun = "track" if no_result == 1 else "tracks"
        # Wording preserved verbatim from the 2026-07-28 fix — its regression test
        # asserts this exact phrase, and the phrase is right.
        parts.append(f"{no_result} {noun} produced no result at all")
    return "; ".join(parts) if parts else "the rip did not cover the whole disc"


def _unconverged_clause(audio: list[object]) -> str:
    """``"; and on track 3 the re-reads did not converge, …"``, or ``""``.

    **Why the headline needs it** (round 30's closing run, 2026-10-06). Section F's
    headline said *"12 of 14 tracks verified exactly; on the other 2, only one
    frame matched"*. Track 5's re-reads had converged on EAC's value; track 3's
    had not, and the table, the issues and the EAC-layout log each said its copy
    was not confirmed. The headline put both in one group, so the one place a
    reader looks first was the one place that did not say so. AccurateRip and
    re-read convergence are two axes; this names the second where it fails.

    Only tracks AccurateRip did not verify exactly: an exact match proves the
    bytes whatever the re-reads did. ``secure_rerip_converged is False`` is a
    measured negative; ``None`` (never re-read) says nothing and is not counted.
    """
    numbers = [
        n
        for t in audio
        if getattr(t, "secure_rerip_converged", None) is False
        and not track_accuraterip_verified(t)
        and isinstance(n := getattr(t, "number", None), int)
    ]
    if not numbers:
        return ""
    # A track the person stopped (`.39`'s `--stop-track-file`, the fork's round
    # 46 lap 3 S5) is said as their choice, never as reads that failed to agree.
    asked = [
        n
        for t in audio
        if stopped_on_request(getattr(t, "secure_rerip_limit_stop", None))
        and isinstance(n := getattr(t, "number", None), int)
        and n in numbers
    ]
    if asked and len(asked) == len(numbers):
        which = (
            f"track {asked[0]}"
            if len(asked) == 1
            else "tracks " + ", ".join(str(n) for n in asked)
        )
        return (
            f"; and {which} stopped re-reading on request before the reads "
            "converged, so not confirmed either"
        )
    if len(numbers) == 1:
        return (
            f"; and on track {numbers[0]} the re-reads did not converge, so its "
            "copy is not confirmed either"
        )
    named = ", ".join(str(n) for n in numbers[:-1]) + f" and {numbers[-1]}"
    return (
        f"; and on tracks {named} the re-reads did not converge, so those copies "
        "are not confirmed either"
    )


def tracks_differing_from_entry(rip_log: object) -> list[tuple[int, int | None]]:
    """``(track, database confidence)`` for each track that differs from AccurateRip.

    **The question the old headline answered wrongly** (the owner's known-fixes
    list, 2026-10-21, item 12). For 12 of 14 verified, the headline said the rest
    "aren't in the database or didn't match", though the parser reads cyanrip's
    disc-level ``AccurateRip:`` line and the disc was in the database. When
    :func:`~platterpus.accuraterip_standing.accuraterip_standing` says the disc
    is in the database, a track that matched nothing (not even one frame) and
    whose own row records a comparison (:data:`AR_STATE_NO_MATCH`) differs from
    AccurateRip's entry: a finding about our read, not about the database.

    The confidence is the database's best for that track (the ``max confidence``
    on its ``Accurip:`` row), or None where the row does not give one.

    Returns ``[]`` unless the standing is in the database AND every unverified,
    non-one-frame track is such a mismatch: a track with no comparison on record
    is not named as differing, and then the old wording, which allows for it,
    stays. Pure; never raises.
    """
    try:
        if accuraterip_standing(rip_log) != AR_STANDING_IN_DATABASE:
            return []
        differing: list[tuple[int, int | None]] = []
        for track in _audio_tracks(rip_log):
            if track_accuraterip_verified(track) or track_accuraterip_partial(track):
                continue
            lookup = getattr(track, "accuraterip_lookup", None)
            offset = getattr(track, "accuraterip_offset", None)
            states = {
                accuraterip_state(getattr(track, name, None), offset, lookup)
                for name in ("accuraterip_v1", "accuraterip_v2")
            }
            number = getattr(track, "number", None)
            if AR_STATE_NO_MATCH not in states or not isinstance(number, int):
                return []
            differing.append((number, accuraterip_db_max_confidence(lookup)))
        return differing
    except (AttributeError, TypeError, ValueError):
        return []


def differing_tracks_phrase(differing: Sequence[tuple[int, int | None]]) -> str:
    """The words for :func:`tracks_differing_from_entry`'s list, or ``""``.

    ``track 5 differs from AccurateRip's entry (confidence 200): most likely a
    misread``, or the plural. One wording, shared by the headline and the CTDB
    reconciliation line, so the two cannot describe one track two ways.
    """
    if not differing:
        return ""
    if len(differing) == 1:
        number, confidence = differing[0]
        conf = f" (confidence {confidence})" if confidence else ""
        return (
            f"track {number} differs from AccurateRip's entry{conf}: most likely "
            "a misread"
        )
    names = [
        f"{number} (confidence {confidence})" if confidence else str(number)
        for number, confidence in differing
    ]
    joined = ", ".join(names[:-1]) + f" and {names[-1]}"
    return f"tracks {joined} differ from AccurateRip's entry: most likely misreads"


#: The report's ``verdict.basis`` for :func:`reads_agree_without_accuraterip`: its
#: own name, so no reader can take a consistent read for a verified one.
VERDICT_BASIS_READS_AGREE: Final[str] = "reads_agree"


def reads_agree_without_accuraterip(
    rip_log: object, *, disc_track_total: int | None = None
) -> bool:
    """True when nothing matched AccurateRip and every track's repeated reads agreed.

    **The named verdict for a disc AccurateRip can't vouch for** (the owner's word
    of 2026-10-20, *"yes, read twice by default"*). Its evidence is the drive
    agreeing with itself: ``-Z`` kept reading each track until its reads matched
    (``secure_rerip_converged is True``). That is a real finding and a weaker one
    than AccurateRip's, because a drive that misreads a scratch the same way every
    time agrees with itself too. So it is its own verdict, never "verified".

    Every audio track must have converged, on the whole disc: a track never
    re-read says nothing about agreement, and a stopped rip's missing tracks were
    never read at all. Pure; never raises.
    """
    try:
        total, verified, partial = accuraterip_counts(rip_log)
        if total == 0 or verified or partial:
            return False
        audio = _audio_tracks(rip_log)
        # Audio tracks only, on both sides: a data track is never re-read and
        # has no result, so counting it made a mixed disc unable to earn this
        # verdict however its audio read (TASKS R13).
        expected, _logged = audio_track_totals(rip_log, disc_track_total)
        if len(audio) < expected or total < expected:
            return False
        return all(getattr(t, "secure_rerip_converged", None) is True for t in audio)
    except (AttributeError, TypeError, ValueError):
        return False


def accuraterip_verdict(
    rip_log: object,
    *,
    disc_track_total: int | None = None,
    outcome_status: str = "",
) -> tuple[str, str]:
    """At-a-glance AccurateRip verdict: ``(message, level)``.

    ``level`` is "ok" (all audio tracks verified — bit-perfect against the
    shared AccurateRip database), "warn" (some but not all matched), or
    "neutral" (none matched — typically a disc nobody has submitted, e.g. a
    CD-R). An empty ``message`` means "show nothing" (no audio tracks parsed).

    ``disc_track_total`` is the number of tracks **on the disc**, and it is what
    makes the word "all" mean anything. Without it the denominator can only be
    the number of tracks *in the log*, which is not the same number the moment a
    rip stops early — see below. It is cyanrip's ``Disc tracks:``, which counts
    an Enhanced CD's data tracks; this docstring used to say "audio tracks", and
    the code believed it (TASKS R13). The verdict counts audio only, so every data
    track the log holds is taken out of it
    (:func:`platterpus.data_tracks.audio_track_totals`) and named
    at the end of the message. ``outcome_status`` is the rip's own outcome
    ("success" / "cancelled" / "failed"), used only to explain a shortfall in
    words the reader will recognise. Both are keyword-only and defaulted, so a
    caller that cannot supply them keeps the old behaviour rather than breaking.

    Pure and never-raises (reads via ``getattr``) so it accepts both the
    cyanrip and legacy-format ``RipLog`` shapes and any partially-parsed log. The
    wording never claims more than AccurateRip returned — this is the trust
    headline, so it must be honest above all.
    """
    message, level = _accuraterip_verdict(
        rip_log, disc_track_total=disc_track_total, outcome_status=outcome_status
    )
    if not message:
        return message, level
    if level == "neutral":
        message, level = _with_read_errors(message, rip_log)
    # A data track is left out of every count above, so say so: "all 2 tracks"
    # beside a 3-track TOC is otherwise a question the reader cannot answer.
    return message + data_track_sentence(data_track_numbers(rip_log)), level


def _with_read_errors(message: str, rip_log: object) -> tuple[str, str]:
    """A neutral headline, amber once cyanrip counted read errors (TASKS R474).

    Neutral means no database could judge the rip, so cyanrip's own count is the only
    evidence against it, and it stood one line lower than the headline. Reads that agree
    do not answer it: the fork's US-96 is a rip whose every sample is byte-reversed,
    noise, and it comes out the same each time. The person's ears are the check left.
    """
    counted = _counted_against_the_sound(rip_log)
    if not counted:
        return message, "neutral"
    return (
        f"⚠ {message.removeprefix('ⓘ ')} cyanrip also counted {counted} in this rip, "
        "so listen to these tracks before you rely on them.",
        "warn",
    )


def _counted_against_the_sound(rip_log: object) -> str:
    """What cyanrip counted that the sound could be wrong for, in words; else "".

    Its one total also holds a cover it could not write, a refused setting and a
    failed encoder (TASKS R478), so the parts are asked for: the reads the drive
    failed, and the skips, where a read never settled. A log that names no parts says
    "errors", which is all it told us.
    """
    drive = getattr(rip_log, "drive_read_errors", None)
    skips = getattr(rip_log, "ripping_errors_paranoia_skips", None)
    if drive is None:
        drive, word = getattr(rip_log, "ripping_errors", None), "error"
    else:
        word = "read error"
    said = [
        f"{count:,} {what}{'' if count == 1 else 's'}"
        for count, what in ((drive, word), (skips, "skip"))
        if isinstance(count, int) and not isinstance(count, bool) and count > 0
    ]
    return " and ".join(said)


def _accuraterip_verdict(
    rip_log: object, *, disc_track_total: int | None, outcome_status: str
) -> tuple[str, str]:
    """:func:`accuraterip_verdict` over the audio tracks, before the data-track note."""
    total, verified, partial = accuraterip_counts(rip_log)
    if total == 0:
        return "", "neutral"
    audio = _audio_tracks(rip_log)
    # Two different ways a track can be absent from `total`, and the earlier fix
    # only closed one of them:
    #
    #   • It was ripped and failed — present in the log, no CRC, no AccurateRip
    #     line. Caught since 2026-07-28 by comparing against the log's own track
    #     count.
    #   • **It was never ripped at all** — so it is absent from the log entirely,
    #     and the log's track count shrinks with it. Both sides of that comparison
    #     moved together, `missing` stayed 0, and the headline went GREEN.
    #
    # A cancelled rip is exactly the second case, and it shipped: cancelling
    # after two tracks of fourteen produced "✓ Bit-perfect: all 2 tracks verified
    # against AccurateRip (confidence 129+)" — green, on 14% of the disc — while
    # the EAC log beside it correctly said "covers 2 of 14 disc tracks" (found on
    # the rig, 2026-07-30). The exporter was right because it is *given* the disc
    # total; this function had to be given it too. Only the disc's own count can
    # be the denominator, because it is the one number a stopped rip cannot move.
    #
    # A THIRD way the two counts went wrong, in the other direction (TASKS R13): a
    # data track is in both the log's track list and the disc total, and it has no
    # AccurateRip result, so it read as an audio track that "produced no result".
    # `audio_track_totals` takes each data track out of both numbers.
    expected, logged = audio_track_totals(rip_log, disc_track_total)
    never_ripped = max(0, expected - logged)
    no_result = max(0, logged - total)
    missing = never_ripped + no_result
    if verified == total and missing:
        return (
            f"⚠ {verified} of {expected} tracks verified against AccurateRip — "
            f"{_shortfall_phrase(never_ripped, no_result, outcome_status)} "
            "(see the table)",
            "warn",
        )
    if verified == total:
        # Only count confidences of ACTUAL matches (>= 1, same as
        # accuraterip_is_match). A track can be verified on its v2 while its v1
        # is "present, no match" with confidence 0 — including that 0 would
        # render a misleading "confidence 0+" floor.
        confidences = [
            conf
            for t in audio
            for conf in (
                getattr(getattr(t, "accuraterip_v1", None), "confidence", None),
                getattr(getattr(t, "accuraterip_v2", None), "confidence", None),
            )
            if conf is not None and conf >= 1
        ]
        tail = f" (confidence {min(confidences)}+)" if confidences else ""
        return (
            f"✓ Bit-perfect: all {total} tracks verified against AccurateRip{tail}",
            "ok",
        )
    # Past here not every track verified exactly, so a track whose re-reads did
    # not converge either is named in the headline (see `_unconverged_clause`).
    unconverged = _unconverged_clause(audio)
    # A one-frame match is the WRONG case of `track_accuraterip_contradiction`
    # (partial implies contradicted), so the banner says so in the EAC-layout
    # log's word rather than "the rest unverified" (TASKS R112, review A2 of the
    # 2026-11-03 Full acceptance run: one verdict on every surface).
    wrong = "it is WRONG" if partial == 1 else "each is WRONG"
    if verified > 0:
        if partial and verified + partial == total:
            # Every track has SOME AccurateRip finding: some exact, the rest
            # one frame only. Say what matched rather than implying the rest
            # "didn't match" at all — and stay amber, because one frame verifies
            # one frame (see `one_frame_match`; it once named a pressing here).
            return (
                f"⚠ {verified} of {total} tracks verified exactly against "
                f"AccurateRip; on the other {partial}, only one frame matched, so "
                f"AccurateRip says {wrong}{unconverged} (see the table)",
                "warn",
            )
        tail = (
            f"; on {partial}, only one frame matched, so AccurateRip says {wrong}"
            if partial
            else ""
        )
        # A disc AccurateRip holds: name each failing track as differing from its
        # entry, never "not in the database" (item 12, 2026-10-21).
        differing = differing_tracks_phrase(tracks_differing_from_entry(rip_log))
        if differing:
            return (
                f"⚠ {verified} of {total} tracks verified against AccurateRip; "
                f"{differing}{tail}{unconverged} (see the table)",
                "warn",
            )
        return (
            f"⚠ {verified} of {total} tracks verified against AccurateRip — "
            f"the rest aren't in the database or didn't match{tail}{unconverged} "
            "(see the table)",
            "warn",
        )
    # None verified exactly, but on some only one frame matched. That shows the
    # disc is in AccurateRip, so it is amber rather than grey, and it verifies no
    # track, so it is never worded as a partial success.
    if partial:
        return (
            f"⚠ AccurateRip: on {partial} of {total} tracks only one frame "
            f"matched, so it says {wrong} and none is verified{unconverged} — "
            "see the table",
            "warn",
        )
    # Nothing matched. When the tracks were read more than once (the second read
    # a disc AccurateRip can't vouch for now gets by default, the owner's word of
    # 2026-10-20), what the reads did is the only evidence left, so say it: amber
    # when a track's reads disagreed, and the named "reads agree" verdict when
    # every track's did. It is never "verified".
    if unconverged:
        return (
            "⚠ Not verified: AccurateRip couldn't vouch for these tracks"
            f"{unconverged} (see the table)",
            "warn",
        )
    if reads_agree_without_accuraterip(rip_log, disc_track_total=disc_track_total):
        return (
            f"ⓘ Reads agree: all {total} tracks read the same on repeated reads, "
            "not verified by AccurateRip. Matching reads show your drive returned "
            "the same audio each time; they cannot show that the audio is right, "
            "because a drive can misread a scratch the same way twice.",
            "neutral",
        )
    # Nothing matched, and AccurateRip HOLDS this disc (cyanrip's disc-level
    # `AccurateRip: found`): the database had an answer and every track differs
    # from it. That is evidence against the read, so amber, and the sentence
    # below, which blames a missing entry or an unreachable database, would be
    # false (item 12, 2026-10-21).
    if accuraterip_standing(rip_log) == AR_STANDING_IN_DATABASE:
        return (
            "⚠ Not verified: AccurateRip has an entry for this disc and none of "
            f"the {total} tracks matched it. A wrong read offset or misreads look "
            "like this (see the table).",
            "warn",
        )
    # The leading "ⓘ" (like ✓/⚠ above) means the status is conveyed by symbol +
    # text, never colour alone — colour-blind and screen-reader users get the
    # same signal as the green/amber/grey tint (ux-design-principles.md #10).
    return (
        "ⓘ AccurateRip: none of these tracks matched the database. That can mean "
        "the disc isn't in AccurateRip (e.g. a burned CD-R or an obscure "
        "pressing), AccurateRip couldn't be reached, or the read offset is wrong "
        "— so the audio is NOT independently verified. The per-track Copy CRCs "
        "below only show the FLAC losslessly encodes what was read; they don't "
        "prove the read itself was correct.",
        "neutral",
    )


def apply_downgrades(
    message: str, level: str, reasons: Sequence[str]
) -> tuple[str, str]:
    """The trust headline with every downgrade reason applied: ``(text, level)``.

    One assembly for every surface that downgrades: the window's banner
    (``RipProgressWidget._render_verdict_banner``) and the report's ``verdict``,
    which gains a reason when the disc ripped is not the disc the tags were
    looked up for (``disc_identity``). Two assemblies of one sentence are two
    sentences, and the window and the report would describe the same rip
    differently. With no reasons, ``message`` and ``level`` come back unchanged.
    A leading ``✓`` is dropped, because the tick is a claim the reasons withdraw.
    """
    kept = [reason for reason in reasons if reason]
    if not kept:
        return message, level
    headline = message.lstrip("✓ ").strip() if message.startswith("✓") else message
    joined = "; ".join(kept)
    return (f"⚠ {headline} — {joined}" if headline else f"⚠ {joined}"), "warn"


def reconcile_ar_ctdb(rip_log: object, ctdb_result: object) -> str | None:
    """Explain an AccurateRip-vs-CTDB result that *looks* contradictory.

    The two checks read as if they disagree to a non-expert: AccurateRip can say
    "12/14 accurate" while CTDB says "no match". They don't actually disagree —
    CTDB folds the WHOLE disc into one CRC, so if even a couple of tracks match
    no AccurateRip submission as a whole (including a track where only one frame
    matched), the whole-disc CRC won't be in CTDB either. That's the *same* finding AccurateRip
    already reported, seen from a different angle — not a second problem.

    Returns a one-line reconciliation to show under the CTDB verdict, or None
    when there's nothing to reconcile (CTDB matched, isn't a validated no-match,
    or there was no AccurateRip signal to compare against). Pure; reads via
    ``getattr`` and never raises — it backs a results-pane label populated from a
    best-effort parse.

    This only speaks when the CTDB CRC is *hardware-validated* (KDD-16,
    ``crc_validated`` True); before that a no-match is expected noise and
    :func:`platterpus.ui.rip_progress.ctdb_verdict_line` already says so, so
    adding a reconciliation would over-explain a placeholder.
    """
    try:
        verdict = getattr(getattr(ctdb_result, "verdict", None), "value", None)
        if verdict != "no_match":
            return None
        if not getattr(ctdb_result, "crc_validated", False):
            return None
        total, verified, partial = accuraterip_counts(rip_log)
        if total == 0 or (verified == 0 and partial == 0):
            # No AccurateRip signal at all → the two aren't in apparent conflict;
            # the standalone CTDB line already stands alone. (A disc where only
            # one frame matched on every track — verified 0 but partial > 0 — DOES
            # look contradictory next to a CTDB no-match, so it falls through to
            # the partial branch.)
            return None
        if partial > 0:
            return (
                f"Why this and AccurateRip seem to disagree: on {partial} track(s) "
                "only one frame matched AccurateRip and the track as a whole "
                "matched no submission, so the whole-disc CTDB CRC cannot match "
                "either — this is the SAME finding as AccurateRip above, not a "
                "separate problem."
            )
        if verified == total:
            return (
                "AccurateRip verified every track, but CTDB has no matching "
                "whole-disc entry — most likely this exact pressing just hasn't "
                "been submitted to CTDB. AccurateRip is the authority here."
            )
        # The disc is in AccurateRip and the rest differ from its entry: the same
        # finding as the headline, by the same function (item 12, 2026-10-21).
        differing = differing_tracks_phrase(tracks_differing_from_entry(rip_log))
        if differing:
            return (
                f"Why this and AccurateRip seem to disagree: {differing}, so the "
                "whole-disc CTDB CRC cannot match either — this is the SAME finding "
                "as AccurateRip above, not a separate problem."
            )
        # verified > 0 and the rest are NOT in AccurateRip at all (not even one
        # frame matched). AccurateRip made no finding about those tracks, so
        # this is NOT "the same finding" — a CTDB no-match here is unsurprising
        # and doesn't mean the rip is wrong. Say exactly that, and don't claim a
        # mismatch AccurateRip never reported.
        return (
            "Some of these tracks aren't in AccurateRip at all, so the whole-disc "
            "CTDB CRC has nothing in the database to match against — this doesn't "
            "mean your rip is wrong; AccurateRip is the per-track authority."
        )
    except Exception:  # noqa: BLE001 — a results-pane footnote must never crash
        return None


# --- Which read of a track to keep -------------------------------------------
#
# The auto-fix re-reads a track that did not match AccurateRip, or did not read
# the same way twice, and then has to decide which file the album keeps: the
# first pass's, or the re-read's. These are the two reasons it may keep the
# re-read, as the report records them (`read_speed.retried_tracks[].replaced_because`).

#: The re-read matched AccurateRip and the first pass did not.
REREAD_KEPT_FOR_ACCURATERIP: Final[str] = "accuraterip"
#: The re-read converged (cyanrip's `-Z`: enough reads agreed) and AccurateRip
#: did not say the first pass was the better read.
REREAD_KEPT_FOR_CONVERGENCE: Final[str] = "converged"


def reread_supersedes(first_pass: object | None, reread: object) -> str | None:
    """Should a track's re-read replace the first pass's file? Returns why, or None.

    **AccurateRip decides first, in both directions, and convergence decides the
    rest.** The two are different kinds of evidence. Convergence is our drive
    agreeing with itself: `-Z N` kept reading until N more reads matched. An
    AccurateRip match is other people's rips of the same pressing agreeing with
    ours, which is independent of this drive and this disc's scratches. So when
    they point different ways, AccurateRip wins:

    * **The re-read matches AccurateRip and the first pass does not: keep the
      re-read**, even if it did not converge. On the 2026-09-28 Full acceptance run the
      first whole-disc rip read track 3 as ``15D16895`` (no whole-track match).
      The re-read's reads were ``59D352DD``, ``E5BEB068``, ``59D352DD`` (cyanrip
      prints each read's EAC CRC with its bits inverted,
      ``cyanrip@faec4a8:src/checksums.h:61`` and ``:86``): two agreed, which is one short of what ``-Z 2`` asks, so it "did not converge"
      and the old rule deleted it. The read it deleted matched AccurateRip v1
      (confidence 128) and v2 (confidence 200), and it was the read the secure
      re-read rip of the same disc converged on three times
      (``docs/handshake/artifactsround28/README.md``).
    * **The first pass matches AccurateRip and the re-read does not: keep the
      first pass**, even if the re-read converged. The old rule would have
      swapped a converged read over a verified one on the instability trigger,
      where the first pass can match AccurateRip and still have read unevenly.
      A converged read the database rejects is not better than one it accepts.
    * **Otherwise the old rule stands:** keep the re-read only if it converged.
      Neither read has an independent witness, so our drive agreeing with itself
      is the best evidence either has.

    ``first_pass`` may be None when the first pass's record for the track is not
    known; it then counts as unverified, because keeping a verified read cannot
    make a track worse than one nothing verified. Reads every field with
    ``getattr``; never raises.
    """
    reread_verified = track_accuraterip_verified(reread)
    first_verified = (
        track_accuraterip_verified(first_pass) if first_pass is not None else False
    )
    if reread_verified and not first_verified:
        return REREAD_KEPT_FOR_ACCURATERIP
    if first_verified and not reread_verified:
        return None
    if getattr(reread, "secure_rerip_converged", None) is True:
        return REREAD_KEPT_FOR_CONVERGENCE
    return None
