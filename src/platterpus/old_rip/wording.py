# SPDX-License-Identifier: GPL-3.0-only
"""Check an old rip's findings in plain words: the window's text and the saved report.

One function writes every sentence (:func:`report_text`), so the window and the
text file it saves cannot say the same check two ways (``CLAUDE.md``: one
predicate, N callers). Each track gets one line: what it is, and for anything
short of verified, what to do. Status is never colour alone (WCAG 2.2 AA, the
accessibility convention): each line starts with ``✓``, ``⚠`` or ``ⓘ``.

Pure; never raises; plain text only (the window shows it in a PlainText widget).
"""

from __future__ import annotations

from datetime import datetime
from typing import Final

from platterpus.adapters.accuraterip_db import LookupState
from platterpus.old_rip.check import OldRipCheck
from platterpus.old_rip.judge import (
    NOT_DETERMINED,
    NOT_IN_DATABASE,
    SHIFTED,
    VERIFIED,
    WRONG,
    TrackJudgement,
)

#: What to do about a wrong track, said once.
WRONG_ADVICE: Final[str] = (
    "Rip this track again: clean the disc and try once more, or use another drive."
)
#: Why a disc that is in neither database cannot be checked, said once.
NOT_IN_EITHER: Final[str] = (
    "Neither AccurateRip nor CTDB holds this disc, so it cannot be checked: nobody "
    "has submitted a rip of this pressing yet. (A disc with a data track, an "
    "Enhanced CD, gets an ID the audio files alone cannot rebuild, so it can read "
    "as missing when it is not.)"
)

_MARK: Final[dict[str, str]] = {
    VERIFIED: "✓",
    SHIFTED: "⚠",
    WRONG: "⚠",
    NOT_IN_DATABASE: "ⓘ",
    NOT_DETERMINED: "ⓘ",
}


def offset_sentence(offset: int) -> str:
    """What a found offset means and what the correction does, in one sentence."""
    size = abs(offset)
    if offset > 0:
        fix = (
            f"a corrected copy drops the first {size:,} samples and adds {size:,} "
            "samples of silence at the end"
        )
    else:
        fix = (
            f"a corrected copy adds {size:,} samples of silence at the start and "
            f"drops the last {size:,}"
        )
    return (
        f"This rip matches only with the audio moved {offset:+,} samples, so it was "
        f"most likely made with a read offset {size:,} samples off (or it is a "
        f"pressing the databases hold only shifted). The audio itself is good: {fix}."
    )


def track_line(judgement: TrackJudgement, name: str, offset: int | None) -> str:
    """One track's line: the mark, the number and file, the verdict, what to do."""
    mark = _MARK.get(judgement.verdict, "ⓘ")
    head = f"{mark} Track {judgement.track} ({name}): "
    conf = judgement.confidence
    agree = f" (confidence {conf:,})" if conf is not None else ""
    if judgement.verdict == VERIFIED:
        return f"{head}verified by {judgement.by}{agree}."
    if judgement.verdict == SHIFTED:
        moved = f"{offset:+,}" if offset is not None else "a shifted"
        return f"{head}matches {judgement.by}{agree} only with the audio moved {moved} samples."
    if judgement.verdict == WRONG:
        return (
            f"{head}wrong: {judgement.by} holds this disc, and its entry for this "
            f"track differs from this file. {WRONG_ADVICE}"
        )
    if judgement.verdict == NOT_IN_DATABASE:
        return f"{head}not in AccurateRip or CTDB."
    return f"{head}not determined: {judgement.reason or 'nothing could be compared'}."


def disc_sentence(check: OldRipCheck) -> str:
    """The whole disc in one or two sentences."""
    if check.cancelled:
        return "ⓘ The check was stopped before it finished; nothing was decided."
    if check.problem:
        return f"⚠ {check.problem}"
    verdict = check.verdict
    tracks = check.tracks
    if verdict == VERIFIED:
        return f"✓ Every track ({len(tracks)}) is verified."
    if check.offset is not None and any(t.verdict == SHIFTED for t in tracks):
        sentence = f"⚠ {offset_sentence(check.offset.offset)}"
        wrong = [t.track for t in tracks if t.verdict == WRONG]
        if wrong:
            sentence += (
                f" Even shifted, track(s) {', '.join(map(str, wrong))} still differ."
            )
        return sentence
    if verdict == WRONG:
        wrong = [t.track for t in tracks if t.verdict == WRONG]
        return (
            f"⚠ {len(wrong)} of {len(tracks)} tracks are wrong (track(s) "
            f"{', '.join(map(str, wrong))}); the rest are listed below."
        )
    if verdict == NOT_IN_DATABASE:
        return f"ⓘ {NOT_IN_EITHER}"
    return "ⓘ Some tracks could not be decided; each one's reason is below."


def accuraterip_line(check: OldRipCheck) -> str:
    """What AccurateRip said about the disc as a whole."""
    lookup = check.accuraterip
    if lookup is None:
        return "AccurateRip: not asked."
    if lookup.state is LookupState.FOUND:
        cut = "" if lookup.complete else " (the reply was cut short)"
        return f"AccurateRip: holds this disc ({len(lookup.responses)} responses){cut}."
    if lookup.state is LookupState.NOT_IN_DATABASE:
        return "AccurateRip: does not hold this disc."
    return f"AccurateRip: the lookup failed: {lookup.reason or 'no reason given'}."


def _file_of(check: OldRipCheck, track: int) -> str:
    """The file a track is in (the image's name for every track of an image)."""
    plan = check.plan
    if plan is None or not 1 <= track <= len(plan.tracks):
        return "?"
    index = plan.tracks[track - 1].file_index
    return plan.files[index] if 0 <= index < len(plan.files) else "?"


def report_text(check: OldRipCheck, when: datetime, *, version: str) -> str:
    """The whole report: the window's text and the saved file's, the same words."""
    lines = [
        f"Platterpus {version}: Check an old rip",
        f"Checked: {when.strftime('%Y-%m-%d %H:%M:%S')} UTC",
        f"Folder: {check.folder}",
    ]
    plan = check.plan
    if plan is not None:
        how = f"cue sheet {plan.cue_name}" if plan.cue_name else "file names"
        lines.append(
            f"Files: {len(plan.files)} FLAC file(s), track order from the {how}."
        )
    if check.disc_id:
        lines.append(f"AccurateRip disc ID: {check.disc_id}")
    if not check.problem and not check.cancelled:
        lines.append(accuraterip_line(check))
        if check.ctdb is not None:
            lines.append(f"CTDB: {check.ctdb.message}")
    lines += ["", disc_sentence(check), ""]
    offset = check.offset.offset if check.offset is not None else None
    for judgement in check.tracks:
        lines.append(track_line(judgement, _file_of(check, judgement.track), offset))
        if judgement.crcs is not None:
            lines.append(
                f"    As the rip stands: AccurateRip v1 {judgement.crcs.v1_hex}, "
                f"v2 {judgement.crcs.v2_hex}"
            )
    if check.can_fix_offset:
        lines += [
            "",
            "Next: Write corrected copies… makes fixed copies in a new folder; the originals are not changed.",
        ]
    if check.can_repair:
        lines += [
            "",
            "Next: CTDB may be able to repair the damaged samples. Repair into a new folder… tries it on copies; the originals are not changed.",
        ]
    if check.notes:
        lines += ["", "Notes:"] + [f"- {note}" for note in check.notes]
    return "\n".join(lines) + "\n"
