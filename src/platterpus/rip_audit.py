"""Audit a whole library of finished rips, without a CD or a re-rip.

The v0.6.1 hardware test plan was a checklist of things to open and read by
hand, and the maintainer's response was the correct one: *"either have them done
by the application or give me a command to do all of it at once."* A checklist a
human executes is a checklist a human skips, and every question on it is
answerable from artifacts already sitting on disk.

So this walks a rips folder and answers them all:

* **Which cyanrip built each rip** — fork, upstream, or not determined. The
  version number cannot tell, because the fork tracks upstream versions.
* **Did the rip finish**, according to the ripper's own footer rather than our
  count of how many tracks its log happened to mention.
* **Pre-gap provenance actually observed** — including how many albums read a
  pre-gap from the sub-channel: routine on fork rips now, though as of v0.6.1
  that path had never succeeded on real media.
* **Which disc of a multi-disc release** the tags came from, and whether that
  was determined or guessed.
* **Do the audio files the log claims actually exist and have bytes** — the
  check the fork's Q9 measurement made necessary (see :func:`_audit_files`).
* **What failed, in the ripper's own words**, with its exit code and the exact
  command line.

Read-only. It opens files and prints; it never writes, moves, deletes or
re-rips. Safe to run against a live library.

Never raises on a bad artifact: a library will contain half-written JSON from an
interrupted rip, and an auditor that dies on the first one is useless precisely
when it is needed. Anything unreadable is *reported* as unreadable.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from platterpus import handshake_note, rip_pass_exit
from platterpus.disc_identity import (
    IDENTITY_MATCH,
    IDENTITY_MISMATCH,
    check_disc_identity,
)
from platterpus.parsers.cyanrip_log import INTERRUPTED_MID_READ, interruption_point
from platterpus.parsers.rip_log import AccurateRipResult, accuraterip_is_match
from platterpus.replaced_read_errors import errors_in_replaced_reads
from platterpus.rip_health import contradicted_health
from platterpus.track_proof import contradicted_tracks_sentence
from platterpus.track_record_sources import keeps_finished_tracks

log = logging.getLogger(__name__)

#: A FLAC smaller than this is not plausibly a track. The fork measured that a
#: killed rip leaves **0-byte** files even for tracks its log reports complete
#: (handshake round 4, Q9). cyanrip holds every track's audio in memory and writes the
#: files after the last one, since an album's ReplayGain is known only then (the fork's
#: US-102, 2026-12-28), so the log record is there long before the audio. From `.42`
#: each file is written when its track is done (`keeps_finished_tracks`, TASKS R513).
#: A few hundred bytes is header-only; a real track is megabytes.
MIN_PLAUSIBLE_TRACK_BYTES: int = 4096

#: Version of the embedded `self_check` block's shape. Bumped when its keys
#: change, so a consumer can tell an old report from a new one — separate from
#: the report's own schema version, because checks are added far more often
#: than the report is restructured.
SELF_CHECK_SCHEMA: int = 1

#: Marks a finding the user should act on, versus one that is merely reported.
LEVEL_OK = "ok"
LEVEL_NOTE = "note"
LEVEL_WARN = "warn"

#: How the handshake check's open-round warning begins. A constant because the
#: acceptance grader recognises this one warning (on the build under test
#: only), and a second spelling there would drift from the one here.
OPEN_ROUND_WARNING: Final[str] = "the ripper says it is NOT a released build"
#: How the completion check's ripping-error warning begins, followed by the tally
#: (TASKS R59 (a)): named once for the same reason, so the grader that may expect it
#: (``uiscript/expected_warnings.py``) recognises it by these words, not a copy.
RIPPING_ERRORS_WARNING: Final[str] = "the ripper reports the rip completed with"


def ripping_errors_warning(health: str) -> str:
    """The completion check's whole warning for a tally that is not clean."""
    return (
        f"{RIPPING_ERRORS_WARNING} {health} — check the affected tracks before "
        "treating this as a clean rip"
    )


@dataclass
class Finding:
    """One thing worth saying about one album."""

    level: str
    text: str


@dataclass
class AlbumAudit:
    """Everything the audit could determine about one ripped album."""

    folder: Path
    title: str = ""
    findings: list[Finding] = field(default_factory=list)
    #: Facts the summary aggregates across the whole library.
    ripper_kind: str = ""
    pregap_sources: set[str] = field(default_factory=set)
    completed: bool | None = None
    empty_files: int = 0
    #: Which findings each registered check produced, by check name, and which
    #: checks were skipped — filled by :func:`run_checks`. So a caller grading
    #: one question (the acceptance run's `expect-album-audit`) can ask what THAT
    #: check said, instead of re-running the checks a second way.
    by_check: dict[str, list[Finding]] = field(default_factory=dict)
    skipped_checks: list[str] = field(default_factory=list)

    def add(self, level: str, text: str) -> None:
        self.findings.append(Finding(level, text))

    @property
    def worst(self) -> str:
        if any(f.level == LEVEL_WARN for f in self.findings):
            return LEVEL_WARN
        if any(f.level == LEVEL_NOTE for f in self.findings):
            return LEVEL_NOTE
        return LEVEL_OK


def _load_json(path: Path) -> dict[str, Any] | None:
    """Parse a report, or None. Never raises — half-written JSON is normal."""
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError) as exc:
        log.warning("unreadable report %s: %s", path, exc)
        return None
    return data if isinstance(data, dict) else None


def _audit_ripper(report: dict[str, Any], album: AlbumAudit) -> None:
    """Which cyanrip binary produced this rip."""
    rip = report.get("rip") or {}
    kind = rip.get("ripper_identity") or ""
    album.ripper_kind = str(kind)
    build = rip.get("ripper_build") or "(no build tag)"
    if kind == "fork":
        album.add(LEVEL_OK, f"ripped by the Platterpus fork ({build})")
    elif kind == "stock":
        album.add(
            LEVEL_NOTE,
            f"ripped by unmodified upstream cyanrip ({build}) — no pre-gap, "
            f"sample-peak or per-track timing rows",
        )
    else:
        # NOT "stock". An unrecognised tag is an absence of evidence.
        album.add(LEVEL_NOTE, f"ripper build not determined ({build})")


def _ar_matched(block: Any) -> bool:
    """True when an AccurateRip variant block records an actual match.

    A block's *presence* is not a match — cyanrip prints a line for "not found,
    either a new pressing, or bad rip" too, and counting the line was how a track
    that matched nothing once got reported as an offset-variant match.

    **Keyed on the confidence, through the rule every other reader uses**
    (:func:`platterpus.parsers.rip_log.accuraterip_is_match`: confidence >= 1 and
    never an all-zero CRC), not on the result text. Until 2026-09-26 this keyed on
    the words, rejecting any result containing "not found". cyanrip `.17` rewords
    its one-frame match to end *"whole-track checksums not found"*, so a text rule
    would have read a match as a miss. It was applied only to v1 and v2 lines, so
    nothing it reported had changed. The legacy log format's *"Found, exact
    match"* contains neither phrase the text rule looked for, so it counted a real
    legacy match as a miss; the confidence rule counts it.

    The report is read from disk, so a confidence that is not a plain integer
    reads as no match rather than raising.
    """
    if not isinstance(block, dict):
        return False
    confidence = block.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, int):
        return False
    local_crc = block.get("local_crc")
    return accuraterip_is_match(
        AccurateRipResult(
            version=0,
            confidence=confidence,
            local_crc=local_crc if isinstance(local_crc, str) else None,
        )
    )


def _audit_handshake_note(report: dict[str, Any], album: AlbumAudit) -> None:
    """Do the ripper's **own** statement and *our* verdict agree about the round?

    **Two independent witnesses to one fact, which is why this is its own check.**
    ``ripper_handshake_approval`` is *our* verdict, computed by comparing the banner
    against the pin our record says a closed round approved.
    ``ripper_handshake_note`` is the *binary's own compiled-in sentence* about the
    round it was built from. Neither is derived from the other, so a disagreement is
    information that no amount of re-reading either one alone can produce.

    **The transition this exists to catch** (cyanrip fork's release-test request,
    2026-08-07): every rip ever made until the round-7 release carried

        Handshake:  round 7 lap 33 OPEN, verdict HOLD -- NOT a released build

    and the released build is the first to carry the closed/GO shape. Everything
    downstream of that line has only ever seen the "NOT a released build" form, and
    **the transition has never been exercised by anything**. A check that only ever
    saw one of two states has not been tested.

    Tri-state throughout: a build that emits no note at all is *not determined* (stock
    upstream has no such line), never a failure.
    """
    rip = report.get("rip") or {}
    note = str(rip.get("ripper_handshake_note") or "").strip()
    verdict = str(rip.get("ripper_handshake_approval") or "").strip()

    if not note:
        # Fork-only line. Absent means stock upstream, or a build predating it.
        album.add(
            LEVEL_NOTE,
            "the ripper stated no handshake note — that is stock upstream or a "
            "build older than the note, not evidence of an unreleased build",
        )
        return

    # Read off the note's own words, through the one shared reading: whether the
    # build says it was RELEASED, which is what this warning is about. The round
    # word is information beside it (round 31, E7: a release can be cut while a
    # round is open, and its note then names the open round).
    release = handshake_note.release_state(note)
    if release == "unreleased":
        album.add(
            LEVEL_WARN,
            f"{OPEN_ROUND_WARNING}: {note!r} — rips from "
            f"this build carry that sentence permanently in their log",
        )
    elif release == "released":
        built_while_open = handshake_note.round_state(note) == "open"
        album.add(
            LEVEL_OK,
            f"ripper says it is a released build: {note!r}"
            + (
                "; it was cut while a round was open, which is information"
                if built_while_open
                else ""
            ),
        )
    else:
        album.add(LEVEL_NOTE, f"handshake note not in a shape we recognise: {note!r}")

    # The cross-check, which is the actual point. Our verdict and their sentence are
    # about the same binary; if they disagree, one of the two is wrong and the
    # disagreement IS the bug report.
    if verdict == "approved" and release == "unreleased":
        album.add(
            LEVEL_WARN,
            # The arm after `--` is the build's declaration alone, set by
            # `-Ddeclare_released` when it was compiled; the round in the line is
            # information (the fork's round 43 lap 1 S52, `PROTOCOL.md` §7).
            "DISAGREEMENT: we score this ripper 'approved' while the binary itself "
            "says it was not declared released when it was built. Our pin and its "
            "compiled-in note describe the same build and cannot both be right",
        )
    elif verdict == "unapproved" and release == "released":
        album.add(
            LEVEL_NOTE,
            "the binary says it is a released build, but it is not the "
            "build OUR record approved — expected when their release is ahead of "
            "our verification, and the reason the two witnesses are kept separate",
        )


def _audit_checksum_inventory(report: dict[str, Any], album: AlbumAudit) -> None:
    """**Count the checksum lines before comparing them.**

    The fork's own lesson, sent to us after we caught it (release-test request §2.1):
    their comparison used a pattern that returned **4** where the real inventory was
    **12**, because the per-track lines are spelled ``Accurip``, not ``AccurateRip``.
    Every one of the four it found matched, so the comparison passed — truthfully,
    about a third of the evidence. *A pattern returning a plausible number is worse
    than one returning nothing*, because a plausible number gets cited.

    So this check counts, states the denominator, and **has a floor**: it asserts an
    expected count derived from the track count rather than reporting whatever it
    happened to find. A check that can be satisfied by finding nothing is decoration
    (`CLAUDE.md`), and "all the CRCs I found agreed" is exactly that check.
    """
    tracks = report.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        album.add(
            LEVEL_NOTE,
            "no track list in the report — checksum inventory not determined",
        )
        return

    ripped = [t for t in tracks if isinstance(t, dict)]
    expected = len(ripped)
    if expected == 0:
        album.add(LEVEL_NOTE, "no track entries — checksum inventory not determined")
        return

    with_copy = sum(1 for t in ripped if str(t.get("copy_crc") or "").strip())
    accurip_kinds = ("v1", "v2", "offset_450")
    accurip_present = 0
    for track in ripped:
        ar = track.get("accuraterip")
        if not isinstance(ar, dict):
            continue
        accurip_present += sum(
            1 for kind in accurip_kinds if isinstance(ar.get(kind), dict)
        )

    # The copy CRC is the one every ripped track must have; a gap here is a real
    # hole in the evidence rather than a database miss.
    if with_copy == expected:
        album.add(
            LEVEL_OK,
            f"checksum inventory: {with_copy}/{expected} tracks carry a copy CRC",
        )
    else:
        album.add(
            LEVEL_WARN,
            f"checksum inventory INCOMPLETE: only {with_copy} of {expected} tracks "
            f"carry a copy CRC — {expected - with_copy} track(s) have no checksum, "
            f"so any 'all CRCs matched' claim covers less than the whole disc",
        )

    # **The denominator is NOT 3 × tracks, and getting that wrong is the same class
    # of error this check was written to catch** (cyanrip fork, seam packet
    # 2026-08-10 §2.3). `Accurip 450:` prints *only where v1 and v2 both missed*, so
    # a disc where everything matches can never produce more than 2 × tracks. The
    # first version of this check reported "29 of a possible 42" on a 14-track disc,
    # implying 13 absent results where exactly **one** track could have had a 450
    # line at all. A ceiling that cannot be reached is as misleading as a subset
    # reported as the whole — we published this check as a fix for under-counting and
    # it shipped over-stating instead.
    #
    # Their rule, which we adopt: `2 × tracks + (tracks where v1 AND v2 both missed)`.
    both_missed = 0
    for track in ripped:
        ar = track.get("accuraterip")
        if not isinstance(ar, dict):
            continue
        if not _ar_matched(ar.get("v1")) and not _ar_matched(ar.get("v2")):
            both_missed += 1
    possible = expected * 2 + both_missed
    variants = "v1, v2, and 450 only where both of those missed"

    # GRADED, not hard-coded to `note`. A full inventory is a clean result and must
    # say so: an informational check pinned at note level makes an otherwise perfect
    # rip un-gradeable, which is the defect
    # `test_a_complete_rip_with_real_files_is_clean` was written for after it shipped
    # once already. A grade that can never be clean tells the user nothing.
    if accurip_present >= possible:
        album.add(
            LEVEL_OK,
            f"AccurateRip inventory complete: {accurip_present}/{possible} "
            f"({expected} tracks × 2, plus {both_missed} where both v1 and v2 "
            f"missed and a 450 line could appear)",
        )
    else:
        album.add(
            LEVEL_NOTE,
            f"AccurateRip results present: {accurip_present} of a possible "
            f"{possible} — {variants}. A shortfall means the disc or those "
            f"variants are absent from the database, not that the rip is worse; "
            f"the denominator is what makes the number readable",
        )


#: The ripper's health line when it counted no errors. The parser writes this
#: exact phrase for a zero count in both log formats, and every other reader of
#: `health_status` treats it as the clean marker; anything else is a finding.
_NO_ERRORS: Final[str] = "No errors occurred"


def _count(value: object) -> int | None:
    """``value`` as a track count, or None. A bool is not a count."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _grade_a_reported_completion(
    report: dict[str, Any], album: AlbumAudit, done: object, total: object
) -> None:
    """Grade a rip whose ripper said it completed. OK only if its own numbers agree.

    **Why this is its own function.** Until 2026-09-25 this was one line: OK off
    the boolean, with ``done`` and ``total`` printed in the same sentence and
    compared with nothing, and the ripper's error count read nowhere in this
    module. So a footer saying *completed* over *12 of 14 tracks*, or over
    *3 ripping errors*, graded OK. Raised as our round-21 §C and held for that
    round's release; built on a constructed case, since every real disc since
    has come back clean.

    Three checks, each able to withhold the OK on its own:

    * **The counts must be present.** Without them the claim cannot be
      cross-checked, which is a NOTE rather than an OK: not proven wrong, not
      shown right.
    * **They must agree, and be non-zero.** *Completed* over fewer tracks than
      the rip was ASKED for is the ripper contradicting itself, a WARN. "Asked
      for" is the report's own ``completeness.tracks_expected``, which is the
      disc's count or fewer when a subset was ticked; only when it is absent do
      we fall back to the disc total. The first version of this check compared
      with the disc total alone, so every deliberate partial rip (`-l 1,2` reads
      "2 of 14") would have been graded as contradicting itself. Caught on the
      maintainer's quick run of 2026-09-26, before it merged.
    * **The error tally must be clean.** The same footer carries
      ``Ripping errors:``; a completed rip that counted errors is a WARN naming
      them. An absent tally beside a present footer is a NOTE.

    And a fourth, about the clean word only: a track the report records as
    contradicted by AccurateRip takes "no errors" out of the OK and puts it in a
    NOTE naming the track (TASKS R112).
    """
    n_done, n_total = _count(done), _count(total)
    asked = _count((report.get("completeness") or {}).get("tracks_expected"))
    # What the ripper's "done" should equal: the tracks requested, else the disc.
    expected = asked if asked else n_total
    health = report.get("health_status")
    # The report's per-track `accuraterip_contradiction` is the verdict's one
    # predicate, recorded (TASKS R112). From 2026-11-03 `health_status` names
    # those tracks too, after "There were errors"; when that is all it says, the
    # ripper itself counted none, and the tally below is graded as the ripper's.
    found = [
        (t.get("number"), t.get("accuraterip_contradiction"))
        for t in report.get("tracks") or ()
        if isinstance(t, dict) and t.get("accuraterip_contradiction")
    ]
    wrong = contradicted_tracks_sentence(found)
    if found and health == contradicted_health(_NO_ERRORS, [n for n, _ in found]):
        health = _NO_ERRORS
    if n_done is None or n_total is None:
        album.add(
            LEVEL_NOTE,
            "the ripper reports the rip completed, but its track counts were not "
            f"recorded ({done} of {total}), so the claim could not be cross-checked",
        )
    elif n_total == 0 or n_done != expected:
        asked_for = f", and {asked} were asked for" if asked else ""
        album.add(
            LEVEL_WARN,
            f"the ripper reports the rip completed, but its own count reads "
            f"{n_done} of {n_total} tracks{asked_for} — the record contradicts "
            "itself, so do not treat it as a complete rip",
        )
    # Scoped to the reads the album KEEPS (run C, 2026-10-22; TASKS R59): see
    # `replaced_read_errors`. From schema 42 the tally is `ripper_health_status`.
    placed = errors_in_replaced_reads(report) if health != _NO_ERRORS else None
    if placed is not None and placed.reads_kept_are_clean:
        replaced = ", ".join(str(n) for n in placed.tracks)
        clean = (
            f"no errors in the reads it keeps: the ripper's {placed.counted} were "
            f"all in the first read of track(s) {replaced}, replaced by a read "
            "AccurateRip verified"
        )
    elif isinstance(health, str) and health == _NO_ERRORS:
        clean = "no errors"
    else:
        clean = ""
    if not isinstance(health, str) or not health:
        album.add(
            LEVEL_NOTE,
            "the ripper's error tally (its `Ripping errors:` line) is absent, so "
            "whether it counted any errors is not determined",
        )
    elif not clean:
        album.add(LEVEL_WARN, ripping_errors_warning(health))
    if (
        n_done is not None
        and n_total is not None
        and n_total > 0
        and n_done == expected
        and clean
    ):
        subset = f", the {asked} asked for" if asked and asked < n_total else ""
        if not wrong:
            album.add(
                LEVEL_OK,
                f"rip completed ({n_done} of {n_total} tracks{subset}, {clean})",
            )
        else:
            # The completion claim checks out; the clean word does not. A NOTE,
            # not a WARN: this check grades the ripper's completion record, and
            # the contradiction is the disc's AccurateRip finding, which the
            # status line, the EAC-layout log and the report already warn about.
            album.add(LEVEL_OK, f"rip completed ({n_done} of {n_total} tracks{subset})")
            album.add(
                LEVEL_NOTE,
                f"the ripper counted {clean}, but {wrong}, so this is not a clean rip",
            )


def _audit_completion(report: dict[str, Any], album: AlbumAudit) -> None:
    """Did the ripper say it finished, and does our own count agree?"""
    rip = report.get("rip") or {}
    outcome = report.get("outcome") or {}
    completeness = report.get("completeness") or {}

    completed = rip.get("rip_completed")
    album.completed = completed if isinstance(completed, bool) else None
    done = rip.get("rip_completed_tracks")
    total = rip.get("rip_completed_total")
    reason = rip.get("rip_completed_reason") or ""

    if completed is True:
        _grade_a_reported_completion(report, album, done, total)
    elif completed is False:
        detail = f" — {reason}" if reason else ""
        album.add(LEVEL_WARN, f"rip did NOT complete: {done} of {total} tracks{detail}")
    else:
        # The footer is absent — and there are TWO reasons for that, which mean
        # very different things. Reported separately since round 14 lap 7.
        #
        # **ATTESTED TRUNCATION is the one that matters, and we had no name for
        # it.** The fork root-caused a defect in which
        # `cyanrip_log_finish_report()` sat *above* the `end:` label while
        # twenty-four `goto end` sites jumped past it — so an aborted run wrote a
        # log with no `Ripping errors:`, no `Read stalls:`, no `Rip completed:`
        # and no `Interrupted at:`, and then `cyanrip_log_end()`, which IS inside
        # `end:`, **signed that truncated body with a FUN512 as though it were a
        # whole record.**
        #
        # So the ripper verifying its own checksum and the footer being absent are
        # both true at once, and each on its own reads as reassuring: one says
        # *"the ripper stands behind this log"*, the other *"it may just be an old
        # build"*. Together they say something neither says alone — the producer
        # attested an incomplete record — and a reader who cites it as an archival
        # log is citing a signed fragment.
        #
        # Two facts in one report, never related. Both rows existed and both were
        # friendly. This is `CLAUDE.md`'s *do two surfaces answer this question* in
        # its other form: two surfaces answering different questions whose
        # CONJUNCTION is the finding.
        #
        # Their fix is not in the pin and cannot be retroactive: every log already
        # written by an affected build keeps this shape permanently, so the
        # consumer has to be able to say it.
        expected = completeness.get("tracks_expected")
        verification = report.get("ripper_log_verification")
        attested = (
            isinstance(verification, dict)
            and str(verification.get("verdict") or "") == "verified"
        )
        if attested:
            album.add(
                LEVEL_WARN,
                "the ripper's completion footer is absent, AND the ripper "
                "verified this log against its own checksum — so the truncation "
                "is ATTESTED, not merely observed: the producer signed an "
                "incomplete record. This is not an old build and it is not a log "
                "cut off by something else. Do not cite it as a complete archival "
                f"record (disc has {expected or '?'} tracks). Known defect, "
                "root-caused by the cyanrip fork in round 14 lap 7 §B2: the "
                "completion footer sat above the abort label while 24 exit paths "
                "jumped past it, and the checksum was written inside it.",
            )
        else:
            album.add(
                LEVEL_NOTE,
                "the ripper's completion footer is absent — the log was cut off, "
                f"or predates the fork pin (disc has {expected or '?'} tracks). "
                "The checksum was not verified either, so this is an incomplete "
                "record rather than an attested one",
            )

    status = outcome.get("status")
    if status and status != "success":
        hint = outcome.get("failure_hint") or "no diagnosis captured"
        album.add(LEVEL_WARN, f"outcome {status}: {hint}")
        # WHICH PASS each code describes (schema v31): the album pass's is the
        # one `status` describes; a securing pass that followed it has its own.
        # `null` is a real answer — a child never reaped — and reads differently
        # from exit 0. An older report does not say which pass, so it keeps the
        # plain label rather than guessing one.
        exits = rip_pass_exit.PassExits.from_outcome(outcome)
        label = "album pass ripper" if exits.pass_recorded else "ripper"
        album.add(
            LEVEL_NOTE, f"{label} exit code: {rip_pass_exit.exit_text(exits.album)}"
        )
        if exits.securing_started:
            album.add(
                LEVEL_NOTE,
                "securing pass ripper exit code: "
                f"{rip_pass_exit.exit_text(exits.securing)}",
            )
        argv = outcome.get("ripper_command_display")
        if argv:
            # The LAST command run, which after a securing pass is that pass's,
            # not the album pass's whose code leads above.
            which = (
                " (the securing pass's, the last run)" if exits.securing_started else ""
            )
            album.add(LEVEL_NOTE, f"command{which}: {argv}")


def _audit_medium(report: dict[str, Any], album: AlbumAudit) -> None:
    """Which disc of a multi-disc release these tags came from."""
    disc = report.get("disc") or {}
    basis = disc.get("medium_basis")
    if not basis and disc.get("unknown") is True:
        # **An unknown-disc rip has no release, so no disc of a set to pick**
        # (the Full acceptance run of 2026-12-14, Z10, the first run to reach it:
        # the note below failed `expect-album-audit`, which reads a check that
        # reaches only a note as "verified nothing"). The report SAYS so
        # (`disc.unknown`), which is a fact, not an absence; the old note stays
        # for the report that says nothing. Fail-safe against the wrong thing:
        # unknown mode that still names a MusicBrainz release contradicts itself,
        # and its tags may be a release's after all, so that warns.
        release = disc.get("musicbrainz_release_id")
        if release:
            album.add(
                LEVEL_WARN,
                "recorded as an unknown-disc rip, yet it names the MusicBrainz "
                f"release {release}: which disc of it this is was not recorded",
            )
        else:
            album.add(
                LEVEL_OK,
                "no disc of a set to identify: an unknown-disc rip, with no "
                "MusicBrainz release (its tags are the ones typed for it)",
            )
        return
    if not basis:
        # Speak rather than return. No basis recorded is the pre-v0.6.1 report
        # shape, or a rip with no MusicBrainz release at all — both legitimate,
        # and both meaning "we cannot tell you which disc of a set this is".
        # Returning silently made that indistinguishable from "disc confirmed".
        album.add(
            LEVEL_NOTE,
            "which disc of a multi-disc release this is was not recorded — "
            "either an unknown-disc rip with no MusicBrainz release, or a "
            "report written before Platterpus recorded medium selection",
        )
        return
    if disc.get("medium_undetermined"):
        album.add(
            LEVEL_WARN,
            "could not determine which disc of a multi-disc release this is — "
            "the track titles may belong to a different disc. "
            + str(disc.get("medium_detail") or ""),
        )
    else:
        album.add(LEVEL_OK, f"disc identified by {basis}")


def _audit_pregaps(report: dict[str, Any], album: AlbumAudit) -> None:
    """What pre-gap provenance this rip actually observed.

    Includes whether ``sub-channel`` appears: the fork's Q-subchannel path
    (upstream PR #115) had only ever run its *failure* branch as of v0.6.1, and
    fork rips on real discs now take it routinely. :func:`render` counts them.
    """
    tracks = [t for t in (report.get("tracks") or []) if isinstance(t, dict)]
    for track in tracks:
        source = track.get("pregap_source")
        if source:
            album.pregap_sources.add(str(source))
        state = track.get("pregap_state")
        if state == "unknown":
            reason = str(track.get("pregap_unknown_reason") or "?")
            album.pregap_sources.add("unknown: " + reason)
            # Name what the sub-channel search saw (`.27`'s `Pregap search:`,
            # report v40), so a drive run tells reads that failed the CRC from
            # frames that answered for another sector. The reason alone cannot:
            # `sub-channel CRC mismatches` is printed for both (the fork's round
            # 36 lap 8 S5). One finding per track, kept out of the library-wide
            # source set, which counts kinds rather than tracks.
            search = track.get("pregap_search")
            summary = search.get("summary") if isinstance(search, dict) else None
            # `.38`'s raw P-W re-read of the sector that search left undecided
            # (report v51, `pregap_reread.py`): what it came to, in the same
            # finding, since it is the second half of the same search.
            reread = track.get("pregap_reread")
            reread_summary = reread.get("summary") if isinstance(reread, dict) else None
            if isinstance(summary, str) and summary:
                then = (
                    f"; then {reread_summary}"
                    if isinstance(reread_summary, str) and reread_summary
                    else ""
                )
                album.add(
                    LEVEL_NOTE,
                    f"track {track.get('number', '?')}: pre-gap unknown ({reason}); "
                    f"the sub-channel search: {summary}{then}",
                )

    # Say something either way. This check used to feed only the library-wide
    # summary set, so an album whose tracks carried no pre-gap rows produced no
    # album finding at all — which on the first real-hardware run of the
    # embedded self-check meant a check listed as "run" that had said nothing.
    # The floor in `run_checks` would catch that now; speaking here says *why*,
    # which is the part the user can act on.
    observed = sorted(album.pregap_sources)
    if observed:
        album.add(
            LEVEL_OK if len(tracks) else LEVEL_NOTE,
            f"pre-gap provenance across {len(tracks)} track(s): " + ", ".join(observed),
        )
    else:
        album.add(
            LEVEL_NOTE,
            f"no pre-gap provenance recorded for any of {len(tracks)} track(s) — "
            "pre-gap length and source are fork-only rows, so a rip made with "
            "unmodified upstream cyanrip cannot report them",
        )


def _audit_files_check(report: dict[str, Any], album: AlbumAudit) -> None:
    """Do the audio files the log claims actually exist, with bytes in them?

    **This is the check the fork's Q9 measurement made necessary**, and it is
    the reason a "successful" track cannot be trusted on a cancelled rip:
    cyanrip writes a track's log record, CRC and all, when the track is read, and its
    audio only after the album's last track (:data:`MIN_PLAUSIBLE_TRACK_BYTES`). Kill
    the process and you get a 0-byte FLAC for a track the log calls complete. From
    `.42` only a track it had not finished should be empty, so a finished one that is
    empties the word "expected" (TASKS R513).

    So a track's presence in the log is *not* evidence its file is playable, and
    an app that reports such a track as verified is making a claim it cannot
    support. Nothing here deletes anything; it reports.

    **The converse, since 2026-09-28**: a file with bytes in it is not evidence it
    is a track. A cancelled rip leaves a partial read of the track in progress,
    which no track record in the log names, and this check used to count it into
    "N audio files, all with content" at OK (the Full acceptance run, F6). Such a file is now
    named on its own line — see :func:`_audio_accounting` — and never counted into
    the OK.
    """
    folder = album.folder
    try:
        flacs = sorted(folder.glob("*.flac"))
    except OSError as exc:
        album.add(LEVEL_NOTE, f"could not list audio files: {exc}")
        return

    if not flacs:
        # Not necessarily wrong — a WAV/MP3-only rip, or the audio was moved to
        # a library folder. Reported, not judged.
        album.add(LEVEL_NOTE, "no .flac files in this folder")
        return

    empty = []
    for path in flacs:
        try:
            size = path.stat().st_size
        except OSError:
            empty.append((path.name, -1))
            continue
        if size < MIN_PLAUSIBLE_TRACK_BYTES:
            empty.append((path.name, size))

    album.empty_files = len(empty)
    unfinished = _rip_did_not_finish(report, album)
    # A file the ripper's log does not name is reported on its own line, and it
    # is never counted into the OK below — that OK is what graded the Full acceptance run's
    # partial read of track 1 as "1 audio files, all with content" (F6).
    unaccounted, floor_reason = _audio_accounting(report, flacs)
    if unaccounted:
        _report_unaccounted(report, album, unaccounted, floor_reason, unfinished)
    if not empty:
        if not unaccounted:
            album.add(LEVEL_OK, f"{len(flacs)} audio files, all with content")
        elif len(unaccounted) < len(flacs):
            album.add(
                LEVEL_OK,
                f"{len(flacs) - len(unaccounted)} audio file(s) the ripper's log "
                "accounts for, all with content",
            )
        return

    names = ", ".join(f"{n} ({s} B)" for n, s in empty[:5])
    more = f" and {len(empty) - 5} more" if len(empty) > 5 else ""
    if unfinished and _keeps_finished(report):
        # Whether the log's own list says which files it finished (`_audio_accounting`).
        named = (
            (report.get("log_parse") or {}).get("ok") is True
            and isinstance(report.get("tracks"), list)
            and not floor_reason
        )
        _report_empty_after_a_stop(
            album, empty, {path.name for path in unaccounted} if named else None
        )
    elif unfinished:
        album.add(
            LEVEL_WARN,
            f"{len(empty)} empty/truncated audio file(s) after an incomplete rip "
            f"— EXPECTED, not corruption; the ripper logs a track long before it "
            f"writes its audio. Re-rip this disc. {names}{more}",
        )
    else:
        album.add(
            LEVEL_WARN,
            f"{len(empty)} empty/truncated audio file(s) in a rip that reports "
            f"SUCCESS — this should not happen; please report it. {names}{more}",
        )


def _keeps_finished(report: dict[str, Any]) -> bool:
    """True when the build that made this rip writes each file as its track ends."""
    return keeps_finished_tracks(str(report.get("log_creator") or ""))


def _report_empty_after_a_stop(
    album: AlbumAudit, empty: list[tuple[str, int]], unnamed: set[str] | None
) -> None:
    """Empty files of a stopped rip from a build that keeps the finished ones (R513).

    A file whose track the log does not list was never finished: expected, a NOTE. One the
    log does list should hold its audio, but for the last, which the stop can catch as it
    is written: a WARN that names them. ``unnamed`` is None when the report cannot say
    which files the log names, and then neither is claimed.
    """
    if unnamed is None:
        album.add(
            LEVEL_WARN,
            f"{len(empty)} empty/truncated audio file(s) after an incomplete rip; which "
            "of them the ripper had finished is not determined. Re-rip this disc: "
            + ", ".join(name for name, _size in empty[:5])
            + (f" and {len(empty) - 5} more" if len(empty) > 5 else ""),
        )
        return
    lost = [name for name, _size in empty if name not in unnamed]
    if not lost:
        album.add(
            LEVEL_NOTE,
            f"{len(empty)} empty audio file(s) of tracks the ripper had not finished "
            "when the rip stopped: expected",
        )
        return
    more = f" and {len(lost) - 5} more" if len(lost) > 5 else ""
    album.add(
        LEVEL_WARN,
        f"{len(lost)} empty/truncated audio file(s) of tracks the ripper's log lists as "
        "read. This cyanrip writes each file when its track is done, so only the last can "
        f"be cut short by a stop. Re-rip: {', '.join(lost[:5])}{more}",
    )


def _rip_did_not_finish(report: dict[str, Any], album: AlbumAudit) -> bool:
    """True when the ripper's footer or our outcome says the rip stopped early.

    One predicate for both findings in :func:`_audit_files_check`, so an empty file
    and an unnamed one are never judged against two different ideas of "finished".
    """
    status = (report.get("outcome") or {}).get("status")
    return album.completed is False or status != "success"


def _audio_accounting(
    report: dict[str, Any], flacs: list[Path]
) -> tuple[list[Path], str]:
    """The audio files the ripper's log does NOT name, and why that may be a floor.

    **What "accounts for" means.** Each track block in the ripper's log ends with a
    ``File(s):`` line; the report carries it as that track's ``filename``. A file in
    the folder whose name no track record carries is one the ripper never claimed
    to have finished. On the Full acceptance run of 2026-09-28 that was the cancelled rip's
    partial read of track 1: the log listed no track at all, and this check called
    the file a track "with content" (F6).

    Returns ``(unaccounted, floor_reason)``. ``floor_reason`` is ``""`` when the
    report's track list is a complete account, and otherwise says why it is not:
    a truncated log (``log_parse.note``), or a track record with no file name. A
    file named in the floor case may be a track the ripper finished and never
    recorded, so the caller must not call it incomplete.

    **Not determined** — an empty list — when the report cannot say which files
    its log names at all: no parsed log (``log_parse.ok`` not true) or no track
    list. Old reports and hand-built ones land here and keep the old finding,
    rather than having every file in them called unaccounted for. Matching is on
    the file's base name, because the log records the path the ripper wrote (in
    its own container), not the path this folder has on the host.
    """
    log_parse = report.get("log_parse")
    tracks = report.get("tracks")
    if not (isinstance(log_parse, dict) and log_parse.get("ok") is True):
        return [], ""
    if not isinstance(tracks, list):
        return [], ""
    named: set[str] = set()
    unnamed = 0
    for track in tracks:
        filename = track.get("filename") if isinstance(track, dict) else None
        if isinstance(filename, str) and filename.strip():
            named.add(filename.strip().rsplit("/", 1)[-1])
        else:
            unnamed += 1
    note = log_parse.get("note")
    if isinstance(note, str) and note.strip():
        floor_reason = f"the report says its track list is incomplete ({note})"
    elif unnamed:
        floor_reason = f"{unnamed} of its track record(s) name no file"
    else:
        floor_reason = ""
    return [path for path in flacs if path.name not in named], floor_reason


def _report_unaccounted(
    report: dict[str, Any],
    album: AlbumAudit,
    unaccounted: list[Path],
    floor_reason: str,
    unfinished: bool,
) -> None:
    """Name every audio file the ripper's log does not account for, and grade it.

    Three cases, three grades, read off what this module's levels mean:

    * **The rip did not finish** — a NOTE. A cancelled rip is expected to leave the
      file it was reading, so this is a statement of fact, not a fault: the rip's
      own WARN (``rip did NOT complete``) already tells the user what to do. It is
      not OK either, because the file is not a finished track. When the ripper
      recorded ``Interrupted at: track K, mid-read``, the finding says so, read
      through the same :func:`interruption_point` the EAC-compatible log uses.
    * **The rip reports success** — a WARN. No track record names the file, so
      nothing in this rip vouches for it, and that should not happen.
    * **The track list is a floor** (``floor_reason``) — a NOTE that says whether
      they are tracks is not determined, because it is not.
    """
    count = len(unaccounted)
    them = "it" if count == 1 else "them"
    shown: list[str] = []
    for path in unaccounted[:5]:
        try:
            shown.append(f"{path.name} ({path.stat().st_size} B)")
        except OSError:
            shown.append(f"{path.name} (size unreadable)")
    names = ", ".join(shown) + (f" and {count - 5} more" if count > 5 else "")
    lead = f"{count} audio file(s) the ripper's log does not account for: {names}"
    if floor_reason:
        album.add(
            LEVEL_NOTE,
            f"{lead} — {floor_reason}, so whether they are tracks the ripper "
            "finished is not determined",
        )
        return
    if not unfinished:
        album.add(
            LEVEL_WARN,
            f"{lead} — in a rip that reports SUCCESS, and no track record in the "
            "log names them, so check where they came from before trusting this "
            "folder",
        )
        return
    point = interruption_point((report.get("rip") or {}).get("interrupted_at"))
    if point is not None and point.kind == INTERRUPTED_MID_READ:
        album.add(
            LEVEL_NOTE,
            f"{lead}. The rip stopped while reading track {point.track} (the ripper "
            f'records "Interrupted at: {point.where}"), so a partial file of that '
            f"track is expected here: treat {them} as incomplete, not as a "
            "finished track of this rip",
        )
        return
    album.add(
        LEVEL_NOTE,
        f"{lead}. The rip did not finish and its log claims no finished track in "
        f"{them}: treat {them} as incomplete, not as a finished track of this rip",
    )


def _audit_argv_agreement(report: dict[str, Any], album: AlbumAudit) -> None:
    """Do the argv we SENT and the argv the ripper says it RECEIVED agree?

    Both halves were captured in v0.6.1 and nothing compared them, which made
    the pair decorative: we asked the fork for its ``Invoked as:`` line
    (handshake A3) precisely so that a wrapper, a shell, or the Distrobox
    host-export mangling an argument would become visible — and a difference
    that nothing looks at is not visible.

    Compared as **sets of tokens**, not as strings. The two are legitimately
    formatted differently: we record the vector as spawned, the ripper prints a
    shell-ish line with quoting, and its argv[0] is the resolved absolute path
    behind the export while ours is the wrapper we invoked. Comparing the
    strings would cry wolf on every rip. Comparing the *flags* catches the case
    that matters — an argument that changed, vanished or appeared in transit.
    """
    outcome = report.get("outcome") or {}
    # Compare against the FIRST pass when the rip had more than one.
    #
    # `invoked_as` is read out of the whole-disc log, which is always the first
    # pass — the auto-fix addendum states that outright. `ripper_argv` is the
    # *last* invocation, so on any rip where auto-fix fired the two describe
    # different commands and the extra `-Z`/`-l` looked like injected arguments.
    # Real-hardware false alarm, 2026-08-03: a clean 14-track rip whose self-heal
    # re-ripped 2 tracks was told its command line had been altered in transit.
    #
    # Like-for-like, or not at all: a check comparing two different commands is
    # not a weaker check, it is a wrong one.
    multi_pass = bool(outcome.get("ripper_argv_first_pass"))
    sent = outcome.get("ripper_argv_first_pass") or outcome.get("ripper_argv")
    received = (report.get("rip") or {}).get("invoked_as")
    if not sent or not received:
        # NOT silent. This used to `return` with a comment calling the silence
        # legitimate — an older rip, a stock cyanrip that does not print the
        # line, a rip that never launched. Those are legitimate *reasons*, and
        # they are exactly what the user needs told: one of their integrity
        # cross-checks is unavailable for this rip. Reported as "not determined"
        # rather than passing by omission.
        if not sent and not received:
            album.add(
                LEVEL_NOTE,
                "command-line agreement not determined — neither the argv we "
                "sent nor the ripper's own 'Invoked as:' line was recorded",
            )
        elif not received:
            album.add(
                LEVEL_NOTE,
                "command-line agreement not determined — the ripper did not "
                "print an 'Invoked as:' line, so what it actually received "
                "cannot be cross-checked (stock cyanrip does not print one; the "
                "Platterpus fork does)",
            )
        else:
            album.add(
                LEVEL_NOTE,
                "command-line agreement not determined — the ripper reported "
                "the command line it received, but the argv we sent was not "
                "recorded in this report",
            )
        return

    def flags(tokens: list[str]) -> set[str]:
        """The option tokens, short and long.

        Short options only, originally — which made the check blind to a **long**
        option appearing in transit, the exact class of injection it exists to
        catch. Found by T14's own tamper case
        (`tests/test_multi_pass_rip_end_to_end.py`), which injected
        `--injected-by-a-wrapper` and was not noticed.

        Still options only, never *values*: `-s 667`'s `667` and argv[0]'s
        resolved path legitimately differ between what we spawn and what the
        ripper prints, so comparing those would cry wolf on every rip.
        """
        return {
            tok
            for tok in tokens
            if re.fullmatch(r"-[A-Za-z]", tok) or re.fullmatch(r"--[A-Za-z][\w-]*", tok)
        }

    sent_flags = flags([str(x) for x in sent])
    received_flags = flags(received.split())

    # Name WHICH pass was compared. A reader who sees "the 9 flags we sent" on a
    # rip that ran the ripper twice is entitled to know the check covered the
    # whole-disc pass and not the auto-fix one — whose `Invoked as:` line the
    # addendum consumed, so there is nothing to compare it against.
    which = " on the whole-disc pass" if multi_pass else ""
    missing = sorted(sent_flags - received_flags)
    extra = sorted(received_flags - sent_flags)
    if not missing and not extra:
        album.add(
            LEVEL_OK,
            f"the ripper received the {len(sent_flags)} flags we sent{which}",
        )
        return
    parts = []
    if missing:
        parts.append(f"we sent but it did not receive: {' '.join(missing)}")
    if extra:
        parts.append(f"it received but we did not send: {' '.join(extra)}")
    album.add(
        LEVEL_WARN,
        f"the command line changed in transit between Platterpus and cyanrip{which}"
        " — "
        + "; ".join(parts)
        + ". Something between us (the host export wrapper, a shell) altered it.",
    )


def _audit_log_integrity(report: dict[str, Any], album: AlbumAudit) -> None:
    """Does the EAC-style log still match its own SHA-256 footer?

    We publish that checksum as an openly-verifiable integrity claim (KDD-28) —
    anyone can re-run `sha256sum` over the body. Publishing a claim and never
    checking it ourselves is the weaker half of a promise, so the audit checks
    it on the copy embedded in the report.

    Tri-state, because the verifier is: ``True`` matches, ``False`` means the
    log was altered after rendering, ``None`` means there is no Platterpus
    footer at all (a real EAC log, or output from before the checksum shipped).
    ``None`` is reported as a note, never as a pass — "no checksum to check" is
    not "the checksum checked out".
    """
    from platterpus.eac_log_export import verify_eac_style_log_checksum

    entry = (report.get("artifacts") or {}).get("eac_log") or {}
    text = entry.get("text")
    if not text:
        album.add(
            LEVEL_NOTE,
            "no EAC-style log is embedded in this report, so its published "
            "SHA-256 footer could not be re-checked from the report alone",
        )
        return
    if entry.get("truncated"):
        # A truncated copy cannot verify, and reporting it as a mismatch would
        # be a false accusation against an intact file.
        album.add(
            LEVEL_NOTE,
            "the embedded EAC log is truncated, so its checksum cannot be "
            "re-checked from the report (the file on disk is unaffected)",
        )
        return
    verdict = verify_eac_style_log_checksum(str(text))
    if verdict is True:
        album.add(LEVEL_OK, "the EAC-style log matches its own SHA-256 footer")
    elif verdict is False:
        album.add(
            LEVEL_WARN,
            "the EAC-style log does NOT match its own SHA-256 footer — it was "
            "altered after it was written. Its contents can no longer be "
            "treated as an archival record of this rip.",
        )
    else:
        album.add(LEVEL_NOTE, "the EAC-style log carries no Platterpus checksum footer")


def _audit_ripper_log_integrity(report: dict[str, Any], album: AlbumAudit) -> None:
    """Did the RIPPER accept its own log? The independent half of log integrity.

    **Why this exists as a second check rather than an extension of the first**
    (round 7 lap 10, J3). :func:`_audit_log_integrity` verifies *the file we wrote*
    against *the checksum we computed* — a closed loop that agrees with itself no
    matter what. On the rig it reported *"the EAC-style log matches its own SHA-256
    footer"* on a rip that shipped a cyanrip log cyanrip itself would reject,
    because we had appended the auto-fix addendum past its `Log FUN512:` line. The
    fork's words: *"asserting against the thing you wrote rather than against an
    independent artifact."*

    So the two checks stay separate and both run: one says our rendering is intact,
    the other says the ripper's own record is. Neither substitutes for the other,
    and merging them would let a pass on the easy one imply the hard one.

    Reads the RECORDED verdict rather than probing. The probe lives in the rip
    worker (`adapters/ripper_log_verify`) because it spawns a container exec, and
    this registry runs inside `write_report`, which runs in a GUI slot — a
    subprocess here would freeze the window (CLAUDE.md, never block the GUI
    thread). `needs_files=False` for exactly that reason: there is nothing to open.

    Four states, all reported, none silently dropped — a check that says nothing is
    the confusion `run_checks`'s floor exists to prevent.
    """
    block = report.get("ripper_log_verification")
    if not isinstance(block, dict) or not block:
        album.add(
            LEVEL_NOTE,
            "this rip did not record whether the ripper accepts its own log "
            "(the report predates that check, or the rip ended before a log "
            "existed) — that is not a failed verification",
        )
        return
    verdict = str(block.get("verdict") or "")
    detail = str(block.get("detail") or "").strip()
    if verdict == "verified":
        album.add(
            LEVEL_OK,
            detail or "the ripper verified its own log against its own checksum",
        )
        return
    if verdict == "failed":
        # WARN, and it names the evidence: exit code and argv, so the user can
        # re-run the same command themselves. An accusation against an archival
        # artifact has to be checkable.
        exit_code = block.get("exit_code")
        argv = " ".join(str(part) for part in (block.get("argv") or []))
        shown = detail or "the ripper REJECTED its own log's checksum"
        album.add(
            LEVEL_WARN,
            f"{shown} — verified with `{argv}`"
            + (
                f", which exited {exit_code}"
                if isinstance(exit_code, int)
                else ", which never returned an exit status"
            ),
        )
        return
    album.add(
        LEVEL_NOTE,
        detail
        or "the ripper could not be asked to verify its own log, so its integrity "
        "is not determined — an absent verifier is not a failed verification",
    )


def _audit_eac_log_agreement(report: dict[str, Any], album: AlbumAudit) -> None:
    """Do the EAC-style log's per-track copy CRCs match the RIPPER's own log?

    :func:`_audit_log_integrity` asks whether the EAC-style log still matches the
    checksum we printed under it — a closed loop, true of any text we render,
    including a wrong one. This asks the question a tracker's reader relies on:
    are the CRCs in the log we hand them the ones the ripper computed? The
    ripper's log is the independent artifact (``CLAUDE.md``: *assert against the
    source artifact*), and :func:`platterpus.parity.compare_logs` is the one
    per-track comparison the EAC-parity tooling already uses, so this is a second
    caller of it rather than a second comparison.

    Reads the texts EMBEDDED in the report, like the checks beside it, so it needs
    no files and runs inside ``write_report``'s GUI slot without touching disk.
    """
    from platterpus.parity import compare_logs
    from platterpus.rip_addendum import with_addendum

    artifacts = report.get("artifacts") or {}
    eac = artifacts.get("eac_log") or {}
    ripper = artifacts.get("rip_log") or {}
    if not eac.get("text"):
        album.add(
            LEVEL_NOTE,
            "no EAC-style log is embedded in this report, so whether its CRCs "
            "agree with the ripper's log is not determined",
        )
        return
    if not ripper.get("text") or eac.get("truncated") or ripper.get("truncated"):
        album.add(
            LEVEL_NOTE,
            "the ripper's log or the EAC-style log is missing or truncated in this "
            "report, so whether their CRCs agree is not determined",
        )
        return
    # WITH THE ADDENDUM. When the auto-fix re-read a track, cyanrip's log still
    # carries the discarded first read's CRC and the addendum carries the kept
    # one; the EAC-style log is rendered from the kept one. Without this, every
    # auto-fixed rip read as a disagreement (the round-27 whole-disc report's
    # track 3; `tests/test_rip_addendum.py`'s sweep caught it before it shipped).
    addendum = (artifacts.get("addendum") or {}).get("text") or ""
    ripper_text = with_addendum(str(ripper["text"]), "", extra=str(addendum))
    parity = compare_logs(ripper_text, str(eac["text"]))
    if parity.baseline.is_ours:
        # The reference side is meant to be cyanrip's own log. If it is one of our
        # EAC-layout exports, the comparison is our export against itself and every
        # track matches: `parity.ok` refuses it, and this says why rather than
        # falling through to a "DISAGREE" no track actually showed.
        album.add(
            LEVEL_WARN,
            f"the ripper's log embedded in this report is {parity.baseline.describe()}"
            ", so comparing the EAC-style log with it would compare our export with "
            "itself; whether its CRCs agree with the ripper's is not determined",
        )
        return
    if not parity.tracks:
        album.add(
            LEVEL_NOTE,
            "the ripper's log carries no per-track copy CRC, so there is nothing "
            "for the EAC-style log to agree with",
        )
    elif parity.ok:
        album.add(
            LEVEL_OK,
            f"the EAC-style log's copy CRCs match the ripper's log on all "
            f"{parity.total} track(s)",
        )
    else:
        wrong = [str(t.number) for t in parity.tracks if not t.ok]
        extra = [str(n) for n in parity.extra]
        album.add(
            LEVEL_WARN,
            "the EAC-style log's copy CRCs DISAGREE with the ripper's log"
            + (f" on track(s) {', '.join(wrong)}" if wrong else "")
            + (
                f"; it lists track(s) {', '.join(extra)} the ripper did not"
                if extra
                else ""
            )
            + " — the log a tracker reads is not describing this rip's audio",
        )


def _audit_cue_integrity(report: dict[str, Any], album: AlbumAudit) -> None:
    """Is the ``.cue`` we shipped actually right? It is external input.

    **Why this check exists.** The cue is written by cyanrip, copied into the
    album folder by us, and handed to the user as part of the archival record —
    and until v0.6.4 nothing in Platterpus had read a line of it. The rig rip of
    2026-08-05 proved two separate things wrong in one cue and neither was
    noticed: 9 of 14 ``ISRC`` lines missing (exactly the tracks carrying an
    ``INDEX 00`` marker), and the album ``TITLE`` still carrying the U+2236
    escaping artefact we already undo in the FLAC tags and the EAC-style log.
    Both were detectable from facts already in this report.

    The judging is in :mod:`platterpus.cue_validate` — pure, no I/O — so it can
    be tested against real committed cues and cannot freeze a GUI slot. This
    function's whole job is to assemble what we know **independently of the
    cue**: the ISRCs and titles out of the argv we sent, the pre-gap lengths out
    of the ripper's own log rows. Checking the cue against itself would be
    consistent rather than verified.

    Tri-state throughout: an absent, empty or truncated cue is *not determined*,
    never a pass.
    """
    from platterpus.cue_validate import (
        COLON_SUBSTITUTE,
        ExpectedCue,
        sent_album_metadata,
        sent_track_metadata,
        sent_track_selection,
        validate_cue,
    )

    entry = (report.get("artifacts") or {}).get("cue") or {}
    text = entry.get("text")
    if not text:
        album.add(
            LEVEL_NOTE,
            "cue sheet — not determined: no .cue is embedded in this report, so "
            "its contents could not be checked (a rip that ended before the "
            "ripper wrote one, or a report from before cues were embedded)",
        )
        return
    if entry.get("truncated"):
        # A truncated copy is missing its tail, and every check here reports
        # *absence* — a missing ISRC, a missing INDEX 00. Judging a cut-off copy
        # would manufacture findings against a file that is intact on disk.
        album.add(
            LEVEL_NOTE,
            "cue sheet — not determined: the embedded copy is truncated, so a "
            "missing line cannot be told from a cut-off one (the file on disk is "
            "unaffected)",
        )
        return

    # What we SENT. The first pass, for the same reason `_audit_argv_agreement`
    # uses it: on a rip where the auto-fix fired, the last argv describes a
    # two-track re-rip and would claim the cue is missing twelve tracks' ISRCs.
    outcome = report.get("outcome") or {}
    argv = outcome.get("ripper_argv_first_pass") or outcome.get("ripper_argv") or []
    sent_tracks = sent_track_metadata([str(part) for part in argv])
    sent_album = sent_album_metadata([str(part) for part in argv])

    def real_colons(value: str) -> str:
        """The true text, with our U+2236 workaround undone."""
        return value.replace(COLON_SUBSTITUTE, ":")

    isrcs = {
        number: pairs["isrc"]
        for number, pairs in sent_tracks.items()
        if pairs.get("isrc")
    }
    # The disc's own codes, when we asked the ripper to prefer them (runs A and
    # D, 2026-10-21/22): the log's `Disc ISRC:` row, as the report carries it.
    from platterpus.isrc_provenance import PREFER_FLAG

    disc_isrcs: dict[int, str] = {}
    if PREFER_FLAG in [str(part) for part in argv]:
        for track in report.get("tracks") or []:
            if not isinstance(track, dict) or track.get("disc_isrc_state") != "code":
                continue
            number, code = track.get("number"), track.get("disc_isrc")
            if isinstance(number, int) and isinstance(code, str) and code.strip():
                disc_isrcs[number] = code.strip()
    titles = {
        number: real_colons(pairs["title"])
        for number, pairs in sent_tracks.items()
        if pairs.get("title")
    }

    # What the RIPPER measured. Only pre-gaps whose state is "known": an unknown
    # pre-gap must not become an accusation in either direction (a missing marker
    # we cannot justify, or a spurious one we cannot rule out).
    tracks = [t for t in (report.get("tracks") or []) if isinstance(t, dict)]
    pregaps: dict[int, int] = {}
    for track in tracks:
        number = track.get("number")
        frames = track.get("pregap_length_frames")
        if (
            isinstance(number, int)
            and isinstance(frames, int)
            and track.get("pregap_state") == "known"
        ):
            pregaps[number] = frames

    # How long each track's own audio is, in CD frames, straight off the sector
    # numbers the ripper recorded. This is what lets the INDEX 00 placement check
    # say *how far* past the end of a file a misplaced pre-gap marker lands
    # instead of only that it is in the wrong one. Inclusive of both ends: a
    # one-sector track has start == end and is 1 frame long.
    track_frames: dict[int, int] = {}
    for track in tracks:
        number = track.get("number")
        start = track.get("start_sector")
        end = track.get("end_sector")
        if (
            isinstance(number, int)
            and isinstance(start, int)
            and isinstance(end, int)
            and end >= start
        ):
            track_frames[number] = end - start + 1

    # Only claim a track count when the rip actually finished. A cancelled rip
    # legitimately leaves a shorter cue, and accusing it of one would train the
    # reader to ignore this check.
    completed = (report.get("rip") or {}).get("rip_completed")
    track_count = len(tracks) if completed is True and tracks else None

    # Which tracks the ripper was told to rip. Read from the SAME (first-pass)
    # argv as the ISRCs above, which is what makes the pair like-for-like: the
    # user's per-track selection lives in the first pass's `-l`, while the
    # auto-fix re-rip's `-l` is in the *last* pass and must not be mistaken for
    # it. `-t` tag arguments are built from the metadata and ignore the
    # selection, so without this a two-track rip expects fourteen ISRCs in a
    # two-track cue and warns about twelve of them.
    expected = ExpectedCue(
        isrcs=isrcs,
        disc_isrcs=disc_isrcs,
        pregap_frames=pregaps,
        track_frames=track_frames,
        track_titles=titles,
        album_title=real_colons(sent_album["album"])
        if sent_album.get("album")
        else None,
        track_count=track_count,
        ripped_tracks=sent_track_selection([str(part) for part in argv]),
    )
    for finding in validate_cue(str(text), expected=expected):
        album.add(finding.level, finding.text)

    # FLAGS PRE, against what the ripper was told (every pass's argv: -W kept the
    # disc's samples, -E or no -W removed the emphasis) and which tracks cyanrip's
    # own `Preemphasis:` row flagged. The rule is `cue_emphasis`'s.
    from platterpus.cue_emphasis import check_flags_pre, handling_of_passes
    from platterpus.cue_validate import parse_cue

    passes = [outcome.get("ripper_argv_first_pass"), outcome.get("ripper_argv")]
    emphasis: dict[int, bool | None] = {
        t["number"]: t.get("pre_emphasis")
        if isinstance(t.get("pre_emphasis"), bool)
        else None
        for t in tracks
        if isinstance(t.get("number"), int)
    }
    handling = handling_of_passes([p for p in passes if isinstance(p, list)])
    for finding in check_flags_pre(parse_cue(str(text)), emphasis, handling):
        album.add(finding.level, finding.text)


def _audit_disc_identity(report: dict[str, Any], album: AlbumAudit) -> None:
    """Record the TOC-derived disc identity, and whether it is the disc looked up.

    The MusicBrainz Disc ID and CDDB ID are computed from the physical TOC, so
    they identify the same *pressing* across re-rips independently of any
    metadata edit. Without them in the audit, "is this the same disc as last
    time?" needs the JSON opened by hand — which is the thing this command
    exists to avoid.

    **And whether it is the disc the tags were looked up for** (TASKS P1 #1).
    Recording the ripped disc's ID only said which disc was READ; nothing asked
    whether it was the disc whose MusicBrainz release supplied the tags, so a
    disc swapped after the scan archived one album's audio under another's tags
    with a clean audit. Asked of the same predicate the report used
    (`disc_identity.check_disc_identity`), on the report's own two fields, so the
    audit of an old report re-derives the answer rather than trusting a block a
    later version wrote. A mismatch is ``warn``, the audit's strongest level; not
    determined is a ``note``, because it is not a pass.
    """
    rip = report.get("rip") or {}
    disc = report.get("disc") or {}
    disc_id = rip.get("musicbrainz_disc_id")
    cddb = rip.get("cddb_id")
    if disc_id or cddb:
        # LEVEL_OK, not LEVEL_NOTE. Recording the pressing's identity is a check
        # that SUCCEEDED, and levelling it as a note made `worst` read "note" for
        # a flawless rip — which is what the first real-hardware self_check block
        # said. A level that is always at least "note" is not a verdict.
        album.add(
            LEVEL_OK,
            f"disc identity — MusicBrainz {disc_id or '(none)'} / CDDB {cddb or '(none)'}",
        )
    else:
        album.add(
            LEVEL_NOTE,
            "no TOC-derived disc identity recorded, so this rip cannot be "
            "matched to the same physical pressing later",
        )
    identity = check_disc_identity(disc.get("lookup_disc_id"), disc_id)
    if identity.status == IDENTITY_MATCH:
        album.add(LEVEL_OK, identity.detail)
    elif identity.status == IDENTITY_MISMATCH:
        album.add(LEVEL_WARN, identity.detail)
    else:
        album.add(LEVEL_NOTE, identity.detail)


@dataclass(frozen=True)
class Check:
    """One named question the audit asks of a rip.

    A **registry entry**, not a hard-coded call. Adding a future check is one
    function plus one row in :data:`CHECKS` — it then runs automatically in
    every rip's embedded ``self_check`` block *and* in ``--audit-rips``, with
    no third place to remember. Removing one is equally local.

    ``needs_files`` marks a check that touches the filesystem. Those are the
    ones that can be *unavailable* rather than merely negative — the album
    folder may have been moved, or the report may be read on another machine —
    and an unavailable check is recorded as **skipped**, never as passed.
    """

    name: str
    question: str
    needs_files: bool
    run: Callable[[dict[str, Any], AlbumAudit], None]


#: Every check, in report order. This tuple IS the audit — nothing else
#: enumerates the checks, so the JSON block, the CLI report and the tests
#: cannot disagree about which ones exist.
CHECKS: tuple[Check, ...] = (
    Check("ripper_build", "Which cyanrip built this rip?", False, _audit_ripper),
    Check("completion", "Did the ripper say it finished?", False, _audit_completion),
    Check(
        # Added 2026-08-07 for the first rip on the round-7 RELEASE. The binary's
        # own compiled-in handshake sentence changes shape for the first time with
        # that build, and nothing had ever seen the second shape.
        "handshake_note",
        "Do the ripper's own handshake note and our verdict agree?",
        False,
        _audit_handshake_note,
    ),
    Check(
        # Added 2026-08-07. Counts the evidence and states the denominator, because
        # a checksum comparison over a silently-partial inventory passes.
        "checksum_inventory",
        "How many of the disc's checksums do we actually hold?",
        False,
        _audit_checksum_inventory,
    ),
    Check("medium", "Which disc of a multi-disc release?", False, _audit_medium),
    Check("pregap", "What pre-gap provenance was observed?", False, _audit_pregaps),
    Check(
        "audio_files",
        "Do the claimed audio files have bytes?",
        True,
        _audit_files_check,
    ),
    Check(
        "argv_agreement",
        "Did the ripper receive the command line we sent?",
        False,
        _audit_argv_agreement,
    ),
    Check(
        # Renamed from "log_integrity" in v0.6.4. The old name read as "is the log
        # intact", which is the claim the fork correctly said it was not making: it
        # checks OUR rendering against OUR footer. The name now says whose.
        "our_log_integrity",
        "Does the EAC-style log WE wrote match the checksum WE published?",
        False,
        _audit_log_integrity,
    ),
    Check(
        # The independent half. Kept as its own row rather than folded into the one
        # above so a pass on ours can never imply a pass on theirs.
        "ripper_log_integrity",
        "Does the RIPPER accept the log it wrote?",
        False,
        _audit_ripper_log_integrity,
    ),
    Check(
        "eac_log_agreement",
        "Do the EAC-style log's CRCs match the ripper's own log?",
        False,
        _audit_eac_log_agreement,
    ),
    Check(
        # Added v0.6.4b12. The cue is the one artifact we ship that nothing had
        # ever read — see `_audit_cue_integrity`. `needs_files=False`: the cue's
        # text is embedded in the report, so this runs on a report read anywhere.
        "cue_integrity",
        "Is the .cue we shipped consistent with what we sent and measured?",
        False,
        _audit_cue_integrity,
    ),
    Check(
        "disc_identity",
        "Which physical pressing was this?",
        False,
        _audit_disc_identity,
    ),
)


def run_checks(
    report: dict[str, Any],
    folder: Path | None,
    album: AlbumAudit,
) -> tuple[list[str], list[str]]:
    """Run every registered check. Returns ``(ran, skipped)`` check names.

    A check that cannot run is **skipped and named**, never silently omitted:
    a report whose findings list is short because a check did not execute reads
    identically to one that is short because nothing was wrong, and this
    codebase has shipped that confusion three times.

    Never raises. A check that throws is recorded as a finding against itself,
    because an auditor that dies halfway through a library is worse than one
    that reports a broken check.
    """
    ran: list[str] = []
    skipped: list[str] = []
    for check in CHECKS:
        if check.needs_files and folder is None:
            skipped.append(check.name)
            continue
        before = len(album.findings)
        try:
            check.run(report, album)
        except Exception as exc:  # noqa: BLE001 — a broken check must not stop the audit
            log.exception("audit check %s raised", check.name)
            album.add(LEVEL_NOTE, f"check '{check.name}' could not run: {exc}")
            skipped.append(check.name)
            album.by_check[check.name] = album.findings[before:]
            continue
        ran.append(check.name)
        if len(album.findings) == before:
            # THE FLOOR. A check that ran and said nothing is the third state
            # this function originally missed: `checks_run` listed it, no finding
            # mentioned it, and the report was indistinguishable from one where
            # the check had found everything in order. The first real-hardware
            # run of the embedded self-check hit it immediately — `pregap` and
            # `argv_agreement` both ran silently on a stock-cyanrip rip, because
            # stock does not emit the rows they read.
            #
            # "A silent truncation reads as completeness" (CLAUDE.md), and the
            # same is true of a silent check. Individual checks are written to
            # say why they have nothing; this is the backstop that makes a future
            # silent check impossible rather than merely discouraged, and
            # tests/test_rip_audit.py asserts every registered check speaks.
            album.add(
                LEVEL_NOTE,
                f"check '{check.name}' ({check.question}) ran but had nothing to "
                f"report for this rip — treat this as 'not determined', not 'ok'",
            )
        album.by_check[check.name] = album.findings[before:]
    album.skipped_checks = list(skipped)
    return ran, skipped


def self_check_block(report: dict[str, Any], folder: Path | None) -> dict[str, Any]:
    """The audit, as a JSON block to embed in the rip report itself.

    So every rip carries its own verdict at the moment it was written, and the
    user never has to remember to run anything. ``--audit-rips`` runs the same
    registry over a whole library later — same checks, same wording, because
    both go through :data:`CHECKS`.

    ``checks_skipped`` is populated rather than implied. "This check found
    nothing" and "this check never ran" are different facts.
    """
    album = AlbumAudit(folder=folder or Path("."))
    ran, skipped = run_checks(report, folder, album)
    return {
        "schema": SELF_CHECK_SCHEMA,
        "checks_run": ran,
        "checks_skipped": skipped,
        "worst": album.worst,
        "findings": [{"level": f.level, "text": f.text} for f in album.findings],
    }


def audit_album(report_path: Path) -> AlbumAudit:
    """Audit one album from its ``.platterpus.json``. Never raises."""
    folder = report_path.parent
    album = AlbumAudit(folder=folder)
    report = _load_json(report_path)
    if report is None:
        album.add(LEVEL_WARN, f"report is unreadable or not JSON: {report_path.name}")
        return album

    disc = report.get("disc") or {}
    rip = report.get("rip") or {}
    album.title = str(
        report.get("album") or disc.get("album") or rip.get("album") or folder.name
    )

    run_checks(report, folder, album)

    verdict = (report.get("verdict") or {}).get("message")
    if verdict:
        album.add(LEVEL_OK, str(verdict))
    return album


def find_reports(root: Path) -> list[Path]:
    """Every ``*.platterpus.json`` under ``root``, sorted. Never raises."""
    try:
        return sorted(root.rglob("*.platterpus.json"))
    except OSError as exc:
        log.warning("could not walk %s: %s", root, exc)
        return []


_ICON = {LEVEL_OK: "  ok  ", LEVEL_NOTE: " note ", LEVEL_WARN: " WARN "}


def render(audits: list[AlbumAudit], root: Path) -> str:
    """The whole report as text. Pure — takes audits, returns a string."""
    out: list[str] = [
        f"Platterpus rip audit — {root}",
        "=" * 72,
        "",
    ]
    if not audits:
        out += [
            "No .platterpus.json reports found.",
            "",
            "Every rip writes one beside its audio. If this folder holds rips made",
            "before reports existed, there is nothing to audit — re-rip to get one.",
        ]
        return "\n".join(out) + "\n"

    for album in audits:
        out.append(f"{album.title}")
        out.append(f"  {album.folder}")
        for finding in album.findings:
            out.append(f"  [{_ICON[finding.level]}] {finding.text}")
        out.append("")

    # --- the aggregate answers, which are the point of doing this in bulk ----
    out += ["=" * 72, "SUMMARY", ""]
    total = len(audits)
    kinds: dict[str, int] = {}
    for album in audits:
        kinds[album.ripper_kind or "unknown"] = (
            kinds.get(album.ripper_kind or "unknown", 0) + 1
        )
    out.append(f"albums audited: {total}")
    out.append(
        "  ripper: "
        + ", ".join(
            f"{n}× {k}" for k, n in sorted(kinds.items(), key=lambda kv: -kv[1])
        )
    )

    incomplete = [a for a in audits if a.completed is False]
    unknown_completion = [a for a in audits if a.completed is None]
    out.append(f"  completed: {sum(1 for a in audits if a.completed is True)}")
    if incomplete:
        out.append(f"  DID NOT complete: {len(incomplete)} — re-rip these:")
        out += [f"      {a.title}" for a in incomplete]
    if unknown_completion:
        out.append(
            f"  completion not stated (older rip or cut-off log): {len(unknown_completion)}"
        )

    empties = [a for a in audits if a.empty_files]
    if empties:
        out.append(f"  albums with empty/truncated audio: {len(empties)}")
        out += [f"      {a.title} ({a.empty_files} file(s))" for a in empties]

    sources: set[str] = set()
    for album in audits:
        sources |= album.pregap_sources
    out.append("")
    out.append("pre-gap provenance seen across the library:")
    if sources:
        out += [f"  - {s}" for s in sorted(sources)]
    else:
        out.append("  - none reported (stock cyanrip, or no disc had a pre-gap)")

    # An informational count, no longer a headline. As of v0.6.1 no sub-channel
    # pre-gap read had ever succeeded, so the first one got a banner asking for the
    # report. Fork rips now do it routinely — 13 of 14 tracks in
    # docs/handshake/artifactsround29/round29fullwholediscreport.json — and a
    # banner on every ordinary rip reads as an alarm. The wording keeps the phrase
    # the audit tests pin; nothing here asks the user to send anything.
    sub_channel = [
        a for a in audits if any(s.startswith("sub-channel") for s in a.pregap_sources)
    ]
    if sub_channel:
        out.append(
            f"  SUB-CHANNEL pre-gap read SUCCEEDED on {len(sub_channel)} album(s)"
        )

    warns = [a for a in audits if a.worst == LEVEL_WARN]
    out += ["", f"albums needing attention: {len(warns)}"]
    out += [f"  - {a.title}" for a in warns]
    return "\n".join(out) + "\n"


def run_audit(root: Path) -> int:
    """Audit every rip under ``root``, print the report, return an exit code.

    ``0`` when nothing needs attention, ``1`` when something does. Never ``2`` —
    a library with problems in it is a successful audit, not a failed one.
    """
    audits = [audit_album(p) for p in find_reports(root)]
    print(render(audits, root), end="")
    return 1 if any(a.worst == LEVEL_WARN for a in audits) else 0
