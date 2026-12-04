"""The auto-fix swap addendum, and why it lives in a **sidecar** file.

## What this records

When the per-track auto-fix re-rips a track and swaps the improved read in, the
whole-disc log written by the first pass becomes *partly* untrue: its recorded
checksums for that track describe the bytes we discarded, not the file now on
disk. The archival claim has to stay honest, so something must say "that row is
superseded, here is the shipped file's read."

## Why a sidecar and not an append (round 7 lap 10, H1)

We used to append this block to the ripper's own ``.log``. That file ends with
cyanrip's ``Log FUN512:`` self-checksum line, and ``cyanrip --verify-log``
**rejects trailing content by design** — so every disc that needed an auto-fix
shipped with a log the ripper itself would call modified. The fork found it by
reading a real rig artifact.

Three things about that are worth keeping in the code rather than only in a
handshake file:

* **The question had already been asked and answered.** Round 5 asked whether an
  addendum could go after the checksum line; the answer was no, and the fork
  pinned it with a test. We appended anyway. A contract answer that lives only in
  a document is one nobody re-reads.
* **Our own integrity check could not see it.** ``self_check``'s ``log_integrity``
  verified *the EAC-style log we wrote* against *the checksum we computed* — a
  closed loop that agrees with itself no matter what we did to somebody else's
  file. Fixed alongside this (``rip_audit`` now runs ``cyanrip --verify-log`` on
  the ripper's log, which is an *independent* witness).
* **Modifying a dependency's artifact is never free.** A file another tool wrote,
  with its own verification, is that tool's evidence. Ours goes beside it.

So: the ripper's log is left **byte-exact**, and the addendum is written to
``<log stem>.platterpus-addendum.txt``. Reading a rip's log back means reading
both — :func:`read_log_with_addendum` is the single place that does it, so a
re-parse still honours the supersede (which is the bug that put the addendum in
the log's text in the first place: the GUI patched from live worker state and
only a re-parse from disk saw the stale CRCs).

## It now supersedes the whole per-track record, not just the CRC (H5)

The appended version named the CRC alone, leaving the archived AccurateRip v1/v2
values and the secure-re-read verdict describing the discarded read. Widening the
append field-by-field would have been the wrong fix — hence the record below,
which carries everything the re-rip measured about the shipped file.

Backwards compatibility: logs from before this change carry the block inline, and
:mod:`platterpus.parsers.cyanrip_log` still parses it there. The parser reads a
*shape*, not a position, so both layouts resolve to the same superseded CRCs.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus import sibling_names
from platterpus.track_proof import contradicted_tracks_sentence

log: Final[logging.Logger] = logging.getLogger(__name__)

#: The endings appended to the ripper log's stem. Defined in `sibling_names`, the
#: one place every name built from a cyanrip name lives, so the before-Start
#: name-length check leaves room for them (TASKS R88); re-exported here because
#: callers have always imported them from this module.
ADDENDUM_SUFFIX: Final[str] = sibling_names.ADDENDUM_SUFFIX

#: The block's opening marker. Kept identical to the text the appended version
#: used, so a parser (ours or a third party's) recognises both layouts.
ADDENDUM_MARKER: Final[str] = "[Platterpus auto-fix addendum]"

#: The addendum row for cyanrip's `Accurip 450`, and the label older sidecars
#: carry for the same row.
ONE_FRAME_LABEL: Final[str] = "AccurateRip frame 450:"
OLD_ONE_FRAME_LABEL: Final[str] = "AccurateRip +450:"

_RULE: Final[str] = "=" * 72

#: What a re-read did to a track's audio, as three mutually exclusive answers.
#: Tri-state on purpose (`CLAUDE.md`): "we could not tell" is a real answer and
#: must never be rendered as either of the other two.
OUTCOME_CONFIRMED: Final[str] = "confirmed"
OUTCOME_REPLACED: Final[str] = "replaced"
OUTCOME_UNDETERMINED: Final[str] = "not determined"

#: One sentence per outcome, for the per-track row. Kept beside the constants so
#: a new outcome cannot be added without a sentence to render it with.
_OUTCOME_SENTENCE: Final[dict[str, str]] = {
    OUTCOME_CONFIRMED: (
        "the re-read reproduced the first pass byte for byte (same CRC32) — the "
        "original read is CONFIRMED, not improved"
    ),
    OUTCOME_REPLACED: (
        "the re-read produced different audio and REPLACED the first pass, whose "
        "CRC32 was {previous}"
    ),
    OUTCOME_UNDETERMINED: (
        "whether the re-read changed the audio is NOT DETERMINED — one of the two "
        "CRC32 values was unavailable"
    ),
}


#: The outcome row for a re-read that reproduced a read AccurateRip contradicts:
#: the two CRCs agree, and that is all they show.
_REPRODUCED_BUT_CONTRADICTED: Final[str] = (
    "the re-read reproduced the first pass byte for byte (same CRC32), and "
    "AccurateRip contradicts that audio, so nothing is confirmed"
)


@dataclass(frozen=True)
class SupersededTrack:
    """Everything the re-rip measured about the file that actually shipped.

    One record per swapped track. Every field is a *string as rendered*, not a
    parsed value: this is archival text destined for a file a person reads, and
    the structured record is the ``.platterpus.json`` report's ``retried_tracks``.
    Empty strings render as ``n/a`` rather than being omitted — a row with a
    missing field silently reads as "unchanged", which is the H5 failure again.
    """

    number: int
    filename: str = ""
    #: The shipped file's EAC-style CRC32. The one field the old append carried.
    crc: str = ""
    #: AccurateRip v1/v2/offset-variant, recomputed for the shipped read.
    accuraterip_v1: str = ""
    accuraterip_v2: str = ""
    accuraterip_offset: str = ""
    #: The secure re-read verdict for the shipped read, e.g. "converged after 5
    #: reads". The archived first-pass block says "not attempted", which is true
    #: of the read it describes and false of the file on disk.
    secure_reread: str = ""
    #: The FIRST pass's CRC32 for this track — what the ripper's own log records,
    #: i.e. the read this addendum supersedes. Empty means "not determined".
    #:
    #: **Why it exists.** Without it the addendum could only assert that the
    #: *"improved read was swapped in"*, unconditionally — and on the J1 rip that
    #: was false: track 5's re-read produced CRC `6902BCF0`, the same value the
    #: album log already recorded. Nothing improved; the read was **confirmed**,
    #: which is a different and rather better fact. The fork caught it
    #: (round 7). An archival record that says "improved" where it means
    #: "reproduced" is an over-claim of exactly the kind this project treats as
    #: serious, so the outcome is now derived per track from the two CRCs and is
    #: **tri-state**: confirmed, replaced, or not determined.
    previous_crc: str = ""
    #: What ``verdict.track_accuraterip_contradiction`` said of the shipped read
    #: ("wrong", "differs"), or "" when it does not contradict it. A re-read that
    #: reproduces a read AccurateRip contradicts confirms nothing: the drive can
    #: return the same wrong audio twice (TASKS R112, review A2 of the 2026-11-03
    #: Full acceptance run, whose addendum called track 5 "CONFIRMED").
    contradiction: str = ""
    #: When the shipped read began, UTC, from the re-rip log's `Kept read began:`
    #: (`.27` and later; TASKS R226, the fork's PP-14). "" when the ripper did not
    #: print it, which renders as "not recorded by the ripper", never a guess.
    read_began: str = ""

    @property
    def outcome(self) -> str:
        """What the re-read actually did to this track's audio. Tri-state.

        Never guesses: an absent CRC on either side is *not determined*, and must
        never be reported as either of the two positive answers.
        """
        if not self.crc or not self.previous_crc:
            return OUTCOME_UNDETERMINED
        if self.crc.strip().upper() == self.previous_crc.strip().upper():
            return OUTCOME_CONFIRMED
        return OUTCOME_REPLACED


def addendum_path_for(log_path: str | Path) -> Path:
    """Where the sidecar for ``log_path`` goes.

    ``…/Album.log`` → ``…/Album.platterpus-addendum.txt``. Uses ``with_suffix("")``
    on the *name* only, so a folder containing a dot cannot lose part of its path.
    """
    path = Path(log_path)
    return path.with_name(sibling_names.addendum_name(path.name))


#: The securing pass's own ripper log, kept beside the album's (2026-10-05).
#: It was deleted with the pass's temp folder, so the per-read record of a pass
#: that swapped nothing, or that was stopped, was in no artifact (the 2026-10-04
#: run's cancelled pass). ``.txt``, never ``.log``: the album's log is found by
#: its suffix (``RipWorker._find_log_path``), and a second cyanrip ``.log`` in the
#: folder is a second candidate for THE log, here and in every log checker.
#: Its ending is defined in `sibling_names`, for the reason `ADDENDUM_SUFFIX` is.
SECURING_PASS_LOG_SUFFIX: Final[str] = sibling_names.SECURING_PASS_LOG_SUFFIX


def securing_pass_log_path_for(log_path: str | Path) -> Path:
    """Where the securing pass's log for the album log ``log_path`` is kept.

    ``…/Album.log`` → ``…/Album.platterpus-securing-pass.txt``, the same shape as
    :func:`addendum_path_for`.
    """
    path = Path(log_path)
    return path.with_name(sibling_names.securing_pass_log_name(path.name))


def _row(label: str, value: str) -> str:
    # 24, not 22: the longest label, "AccurateRip frame 450:", is 22 characters,
    # and a label as wide as its column runs straight into its value.
    return f"      {label:<24}{value or 'n/a'}"


#: The trigger :func:`merged_rows` gives when one rip swapped tracks for both
#: reasons: Archival Exact's securing pass re-reads tracks whose reads disagreed,
#: and its album-pass chase (round 39) tracks AccurateRip did not verify.
TRIGGER_MIXED: Final[str] = "mixed"


def merged_rows(
    earlier: list[SupersededTrack],
    earlier_trigger: str | None,
    rows: list[SupersededTrack],
    trigger: str,
) -> tuple[list[SupersededTrack], str]:
    """This rip's earlier swap rows joined with new ones, and the trigger for both.

    The sidecar is rewritten whole on each write, so a second swap in one rip
    must carry the first one's rows or erase them. A track swapped twice keeps
    its newer row (the file on disk is the newer read). Two different triggers
    give :data:`TRIGGER_MIXED`. Pure.
    """
    newer = {row.number for row in rows}
    joined = [row for row in earlier if row.number not in newer] + list(rows)
    if not earlier or earlier_trigger in (None, trigger):
        return joined, trigger
    return joined, TRIGGER_MIXED


def render_addendum(
    trigger: str, swapped: list[SupersededTrack], *, written_at: str = ""
) -> str:
    """The sidecar's full text. Pure — no I/O — so it is testable as text.

    ``written_at`` is when the sidecar was written, UTC (TASKS R226: the fork's
    PP-14 found the addendum carried no time, so nothing in it said when the
    supersede happened). "" leaves the line out: a rebuild from the report does
    not know when the file was first written, and does not invent it.

    ``trigger`` is why the re-rip happened: ``"accuraterip"``, ``""`` when the
    reason is not known, or anything else, which means read instability. The
    empty case is real: a supersede rebuilt from a report written by 0.6.19 to
    0.7.108 has no reason to read, because those reports dropped the field, and
    naming instability there would state a cause nobody recorded. Returns ``""``
    for an empty track list so a caller cannot write an empty file that reads as
    "no supersede happened" when it means "we had nothing to say".
    """
    if not swapped:
        return ""
    if trigger == "accuraterip":
        why = "did not match AccurateRip on the first pass"
    elif trigger == TRIGGER_MIXED:
        why = (
            "did not read consistently, or did not match AccurateRip, on the first "
            "pass (the report's retried_tracks says which, per track),"
        )
    elif not trigger:
        why = "were flagged on the first pass (the report did not record why)"
    else:
        why = "did not read consistently on the first pass"
    lines: list[str] = [
        _RULE,
        ADDENDUM_MARKER,
        _RULE,
        *([f"Written: {written_at}", ""] if written_at else []),
        "This file accompanies the ripper's whole-disc log in this folder and",
        "supersedes part of it. The ripper's log is left BYTE-EXACT so that",
        "`cyanrip --verify-log` still verifies it; that is why this is a separate",
        "file rather than text appended to it.",
        "",
        f"The track(s) below {why} and were re-ripped to secure them. Every value",
        "below describes the file ACTUALLY ON DISK and supersedes the value recorded",
        "for that track in the log beside it — including the AccurateRip results and",
        "the secure-re-read verdict, which the log records for the read that was",
        "superseded.",
        "",
        # NOT "the improved read was swapped in". That sentence was here,
        # unconditional, and on the J1 rip it was FALSE: track 5's re-read came
        # back with the same CRC32 the album log already held, so nothing was
        # improved — the read was reproduced, which is a *better* result and a
        # different claim. Each track now states its own outcome below.
        "A re-read does not necessarily change the audio. Each track says which",
        "happened: the first read CONFIRMED, REPLACED, or — when a CRC was",
        "unavailable — NOT DETERMINED. A confirmed read is a good outcome: it means",
        "the disc reproduced.",
        "",
    ]
    if any(entry.contradiction for entry in swapped):
        lines.extend(
            [
                "A read AccurateRip contradicts is not confirmed by reading it again:",
                "the drive can return the same wrong audio twice. Such a track says so.",
                "",
            ]
        )
    for entry in swapped:
        shown = entry.filename or f"track {entry.number}"
        # The "  Track N (name): CRC XXXXXXXX" line keeps the exact shape the
        # appended version used, because our parser matches on it and a real
        # rig log in output_reference/ still carries it inline.
        lines.append(f"  Track {entry.number} ({shown}): CRC {entry.crc or 'n/a'}")
        outcome = _OUTCOME_SENTENCE[entry.outcome].format(
            previous=entry.previous_crc or "n/a"
        )
        if entry.contradiction and entry.outcome == OUTCOME_CONFIRMED:
            outcome = _REPRODUCED_BUT_CONTRADICTED
        lines.append(_row("Re-read outcome:", outcome))
        wrong = contradicted_tracks_sentence([(entry.number, entry.contradiction)])
        if wrong:
            lines.append(_row("AccurateRip verdict:", wrong))
        lines.append(_row("AccurateRip v1:", entry.accuraterip_v1))
        lines.append(_row("AccurateRip v2:", entry.accuraterip_v2))
        # cyanrip's `Accurip 450`: ONE frame's checksum (see `one_frame_match`).
        # Labelled "frame 450", the words round 27 agreed for the EAC-compatible
        # log. It used to read "+450", which looks like a read offset of +450
        # samples (the §5.bs misreading). Nothing parses this row, so sidecars
        # already on disk keep the old label and lose nothing: only a person reads
        # it, and `test_rip_addendum` compares the value under either label.
        lines.append(_row(ONE_FRAME_LABEL, entry.accuraterip_offset))
        lines.append(_row("Secure re-read:", entry.secure_reread))
        lines.append(
            _row("Read began:", entry.read_began or "not recorded by the ripper")
        )
        lines.append("")
    lines.append(_RULE)
    return "\n".join(lines) + "\n"


def write_addendum(
    log_path: str | Path, trigger: str, swapped: list[SupersededTrack]
) -> Path | None:
    """Write the sidecar beside ``log_path``. Returns the path, or ``None``.

    Best-effort by design: a write failure is logged (at WARNING, and to the
    diagnostics collector, so it reaches a bug report) and swallowed, because
    losing the addendum must never abort a rip whose audio is already correct.
    The report's ``retried_tracks`` is the structured record either way.
    """
    from datetime import UTC, datetime

    written_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = render_addendum(trigger, swapped, written_at=written_at)
    if not text:
        return None
    target = addendum_path_for(log_path)
    try:
        target.write_text(text, encoding="utf-8")
    except OSError as exc:
        from platterpus import diagnostics

        diagnostics.warning(
            "addendum.write_failed",
            (
                f"could not write the auto-fix addendum to {target} — the rip's "
                "audio is unaffected, but the folder's text record does not say "
                "which track(s) were re-ripped; the .platterpus.json report's "
                "retried_tracks does"
            ),
            detail=str(exc),
        )
        return None
    return target


def addendum_text(log_path: str | Path) -> str:
    """The sidecar's text for ``log_path``, or ``""`` if there is none.

    Never raises. A missing sidecar is the *ordinary* case — most rips need no
    auto-fix — so absence is silent; an unreadable one that exists is not, and is
    recorded, because that is a fact we had and would otherwise discard.
    """
    sidecar = addendum_path_for(log_path)
    try:
        return sidecar.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        # NO SIDECAR: rebuild the block from the JSON report beside the log.
        #
        # The sidecar stopped being written in v0.6.4b12, on the maintainer's
        # question "why can't you just put the addendum into the normal log file?".
        # The answer for *cyanrip's* log is that it ends with that tool's own
        # `Log FUN512:` checksum and `--verify-log` rejects trailing content by
        # design — we appended there once and every auto-fixed rip shipped a log
        # the ripper itself called modified (round 7 lap 10). Our EAC-style log is
        # ours to write, but `write_eac_log_after_rip` was off by default until
        # 2026-11-12, so most folders had no such file and the supersede vanished.
        #
        # The `.platterpus.json` is always written, is ours, and ALREADY holds this
        # record structurally (`read_speed.retried_tracks` plus the per-track
        # `copy_crc` / `rip_count`). So the file was a rendered duplicate of data we
        # keep anyway. Reading it back here — rather than deleting the concept —
        # is what stops "fixing H1 by making the supersede invisible instead",
        # which this module's own docstring warns about.
        #
        # Legacy folders keep working: a sidecar that exists still wins, because it
        # is what that rip actually shipped.
        return _addendum_from_report(log_path)
    except OSError as exc:
        from platterpus import diagnostics

        diagnostics.warning(
            "addendum.log_unreadable",
            (
                f"an auto-fix addendum exists at {sidecar} but could not be read, so "
                "this rip's superseded checksums are not being applied — the values "
                "shown for any re-ripped track describe the read that was discarded"
            ),
            detail=str(exc),
        )
        return ""


def with_addendum(text: str, log_path: str | Path, extra: str | None = None) -> str:
    """``text`` (already-decoded log content) plus its sidecar, if any.

    Split out from :func:`read_log_with_addendum` because one caller decodes the
    log itself (``rip_files`` handles a BOM / UTF-16 log via ``decode_log_bytes``)
    and must not lose that handling to reach the addendum.

    ``extra`` is for a caller that already HOLDS the addendum — the report embeds
    it as ``artifacts.addendum.text``, and the self-audit reads only the report —
    so the join below stays the one place a log and its addendum are combined.
    """
    if extra is None:
        extra = addendum_text(log_path)
    if not extra.strip():
        return text
    if text and not text.endswith("\n"):
        text += "\n"
    return text + "\n" + extra


def _render_ar(block: dict[str, object]) -> str:
    """One AccurateRip result as the sidecar rendered it.

    ``<local CRC> — <result> — confidence <n>``, matching the text the sidecar
    carried so a re-parse of a v0.6.4b12 folder and a legacy one resolve to the
    same values. The confidence clause is omitted rather than written as
    ``confidence None`` when the ripper did not report one — a fabricated zero
    would read as "checked, no agreement" instead of "not reported".
    """
    crc = str(block.get("local_crc") or "").strip()
    result = str(block.get("result") or "").strip()
    confidence = block.get("confidence")
    parts = [part for part in (crc, result) if part]
    if isinstance(confidence, int):
        parts.append(f"confidence {confidence}")
    return " — ".join(parts)


def _addendum_from_report(log_path: str | Path) -> str:
    """Rebuild the supersede block from the JSON report beside ``log_path``.

    Returns ``""`` when there is no report, it cannot be parsed, or it records no
    replaced track — all three being the ordinary case, since most rips need no
    auto-fix. Never raises: this backs a best-effort read, and a re-parse that
    died because a report was truncated would be worse than one that reported the
    log alone.

    **Only tracks the report says were REPLACED are included.** A track that was
    re-read and did *not* end up swapped in has no superseded values — its
    original row is still the truth — and emitting a block for it would supersede
    correct data with identical data, which is noise that reads as a finding.
    """
    import json

    path = Path(log_path)
    report_path = path.with_name(sibling_names.report_name(path.name))
    try:
        data = json.loads(report_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    read_speed = data.get("read_speed")
    retried = read_speed.get("retried_tracks") if isinstance(read_speed, dict) else None
    if not isinstance(retried, list):
        return ""
    replaced = {
        int(entry["track"])
        for entry in retried
        if isinstance(entry, dict)
        and entry.get("replaced")
        and isinstance(entry.get("track"), int)
    }
    if not replaced:
        return ""
    tracks = data.get("tracks")
    by_number: dict[int, dict[str, object]] = {}
    if isinstance(tracks, list):
        for track in tracks:
            if isinstance(track, dict) and isinstance(track.get("number"), int):
                by_number[int(track["number"])] = track

    def _text(track: dict[str, object], key: str) -> str:
        value = track.get(key)
        return "" if value is None else str(value)

    swapped: list[SupersededTrack] = []
    for number in sorted(replaced):
        track = by_number.get(number, {})
        # The offset-variant block's key is `offset_450`, NOT `offset` — checked
        # against a real report rather than guessed. The first guess here rendered
        # that row as `n/a` while the other three matched, which is exactly the
        # three-of-four result that reads as done.
        accuraterip = track.get("accuraterip")
        rendered: dict[str, str] = {}
        if isinstance(accuraterip, dict):
            for key in ("v1", "v2", "offset_450"):
                block = accuraterip.get(key)
                if isinstance(block, dict):
                    rendered[key] = _render_ar(block)
        v1 = rendered.get("v1", "")
        v2 = rendered.get("v2", "")
        offset = rendered.get("offset_450", "")
        converged = track.get("secure_rerip_converged")
        rip_count = track.get("rip_count")
        reread = ""
        if converged and isinstance(rip_count, int):
            reread = f"converged after {rip_count} reads"
        swapped.append(
            SupersededTrack(
                number=number,
                filename=_text(track, "filename"),
                crc=_text(track, "copy_crc"),
                accuraterip_v1=v1,
                accuraterip_v2=v2,
                accuraterip_offset=offset,
                secure_reread=reread,
                contradiction=_text(track, "accuraterip_contradiction"),
                read_began=_text(track, "kept_read_began"),
            )
        )
    trigger = ""
    for entry in retried:
        if isinstance(entry, dict) and int(entry.get("track") or 0) in replaced:
            trigger = str(entry.get("trigger") or "")
            break
    return render_addendum(trigger, swapped)


def read_log_with_addendum(log_path: str | Path) -> str:
    """A rip log's text with its sidecar addendum appended, if one exists.

    **Every read-back of a rip log must go through here** (or
    :func:`with_addendum`). A re-parse that reads the log alone gets checksums for
    bytes that are not on disk — the original reason the addendum existed at all,
    and the trap moving it to a sidecar could have walked straight into:
    *fixing H1 by making the supersede invisible instead*.
    ``tests/test_rip_addendum.py`` sweeps the source for log-parsing reads that
    bypass these two functions, because a rule remembered is a rule that decays.

    Never raises: a missing or unreadable log yields ``""``.
    """
    path = Path(log_path)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return with_addendum(text, path)


def read_any_log(log_path: str | Path) -> str:
    """Any rip log's text — **encoding sniffed, addendum applied**. One reader.

    :func:`read_log_with_addendum` assumes UTF-8, right for cyanrip and legacy-format logs
    and wrong for EAC (UTF-16). The three CLI tools in ``scripts/`` all have to accept
    either, so each of them grew the same two-line ``decode_log_bytes(p.read_bytes())`` —
    and **all three of them thereby skipped the addendum.**

    Found 2026-08-04 when `scripts/eac_parity.py` reported the rig's Police rip as
    **13/14 NOT parity**: it read track 5's CRC as ``6902BCF0``, the pass Platterpus
    *discarded* after re-ripping, where the file on disk is ``E0036697`` — EAC's own value.
    The rip was 14/14. Widening the sweep that should have caught it then found
    ``render_eac_log.py`` and ``rip_report.py`` doing the same, so the archival
    EAC-compatible log and the regenerated report were both exposed to it too.

    **Three copies of a read is three chances to forget the sidecar**, which is the same
    argument that made `handshake.sort_key` public. So: one function, and the scripts call
    it rather than spelling the read themselves.

    Never raises: a missing or unreadable log yields ``""``.
    """
    from platterpus.parity import decode_log_bytes  # avoids a cycle

    path = Path(log_path)
    try:
        text = decode_log_bytes(path.read_bytes())
    except OSError:
        return ""
    return with_addendum(text, path)


__all__ = [
    "ADDENDUM_MARKER",
    "ADDENDUM_SUFFIX",
    "SECURING_PASS_LOG_SUFFIX",
    "SupersededTrack",
    "addendum_path_for",
    "addendum_text",
    "read_any_log",
    "read_log_with_addendum",
    "render_addendum",
    "securing_pass_log_path_for",
    "with_addendum",
    "write_addendum",
]
