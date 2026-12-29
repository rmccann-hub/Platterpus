"""The drive review: what a re-check measured, what changed, what stayed the same.

**Why this exists (TASKS R310).** When a drive's measurements were taken with an
older setup (`drive_setup_stamp`), drive setup re-runs everything it measures:
the drive's declarations (``cyanrip -I``), the audio-cache check
(``cd-paranoia -A``) and an offset check against the disc (``cyanrip -f``). The
owner asked for the result as a *review*: a short account a person can read,
saved with the profile, written to the log, and carried in every later bundle
(the profile file is in each bundle's drive report).

**The offset is the user's.** A re-check that finds a different offset never
replaces the saved one: the review shows both side by side, and saving the
other is a press of *Save offset* in Set up drive. That is why
:func:`build_review` takes the saved offset and the found one as two values and
only describes them.

Pure, never raises; the stored review is validated by :func:`validate_review`
at the boundary, like the stamp.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from platterpus.drive_setup_stamp import clean_field

log = logging.getLogger(__name__)

#: What each re-measured part came to.
SAME: Final[str] = "same"
CHANGED: Final[str] = "changed"
#: Measured now, with nothing saved before to compare with.
NEW: Final[str] = "new"
#: Asked for, and no answer came back; ``note`` says why.
NOT_MEASURED: Final[str] = "not_measured"
_OUTCOMES: Final[frozenset[str]] = frozenset({SAME, CHANGED, NEW, NOT_MEASURED})

#: The parts, in the order the review lists them.
PART_DECLARATIONS: Final[str] = "declarations"
PART_CACHE: Final[str] = "cache"
PART_OFFSET: Final[str] = "offset"
PART_SPEED: Final[str] = "speed"
_PART_LABELS: Final[dict[str, str]] = {
    PART_DECLARATIONS: "What the drive declares",
    PART_CACHE: "Audio cache",
    PART_OFFSET: "Read offset",
    PART_SPEED: "Slower when asked",
}

#: Caps on what a stored review may hold, so a hand-edited file cannot grow it.
_MAX_ITEMS: Final[int] = 8
_MAX_REASONS: Final[int] = 8

#: What a declaration line says about the moment it was read, not about the
#: drive, so it is never compared: the CURRENT read speed (it varies with the
#: disc and how long it has spun) and whether the tray is LOCKED NOW (page 2Ah
#: byte 6 bit 1: locked while a rip holds it; TASKS R391). *Can lock* (bit 0) is
#: the declaration, and stays compared. Each is a part of a line
#: ``drive_report.declaration_lines`` writes, and the review's test renders
#: through it, so a reworded line fails there rather than reading as a change.
_MOMENTARY_RE: Final[re.Pattern[str]] = re.compile(
    r", current [0-9.]+x|, locked now (?:yes|no|not read)"
)


@dataclass(frozen=True)
class ReviewItem:
    """One re-measured part: before, after, and what that came to."""

    part: str
    outcome: str
    before: str = ""
    after: str = ""
    note: str = ""

    def line(self) -> str:
        """One line for a person, marked so it is never colour alone."""
        label = _PART_LABELS.get(self.part, self.part)
        if self.outcome == SAME:
            return f"✓ {label}: the same as before ({self.after})."
        if self.outcome == NEW:
            return f"✓ {label}: measured ({self.after}); nothing was saved before."
        if self.outcome == CHANGED:
            text = f"⚠ {label}: changed, was {self.before}, now {self.after}."
            return f"{text} {self.note}" if self.note else text
        return f"ⓘ {label}: not re-measured ({self.note or 'no answer came back'})."


@dataclass(frozen=True)
class DriveReview:
    """The review of one re-check, as saved with the profile."""

    reviewed_at: str
    #: Why the drive was re-checked (`Staleness.reasons`).
    because: tuple[str, ...] = ()
    items: tuple[ReviewItem, ...] = ()

    def lines(self, when: str = "") -> list[str]:
        """One fact a line. ``when``: its time as a window writes it; the log's is UTC."""
        utc = f"{self.reviewed_at[:16].replace('T', ' ')} UTC"
        head = f"Drive review of {when or utc}"
        why = "; ".join(self.because)
        first = f"{head}, because {why}." if why else f"{head}."
        return [first, *(item.line() for item in self.items)]

    def summary(self) -> str:
        """One short line: how many parts changed, stayed or went unmeasured."""
        changed = sum(1 for i in self.items if i.outcome == CHANGED)
        same = sum(1 for i in self.items if i.outcome in (SAME, NEW))
        missed = sum(1 for i in self.items if i.outcome == NOT_MEASURED)
        parts = [f"{same} the same or new", f"{changed} changed"]
        if missed:
            parts.append(f"{missed} not re-measured")
        return ", ".join(parts)

    @property
    def changed(self) -> bool:
        """True when any re-measured part came out different."""
        return any(item.outcome == CHANGED for item in self.items)


def _comparable(lines: Sequence[str]) -> list[str]:
    """Declaration lines with what varies between readings taken out."""
    return [
        _MOMENTARY_RE.sub("", line) for line in lines if not line.startswith("Record:")
    ]


def _declarations_item(
    before: Sequence[str] | None, after: Sequence[str] | None, error: str
) -> ReviewItem:
    if after is None:
        return ReviewItem(PART_DECLARATIONS, NOT_MEASURED, note=error)
    now = _comparable(after)
    shown_now = "; ".join(now)
    if before is None:
        return ReviewItem(PART_DECLARATIONS, NEW, after=shown_now)
    was = _comparable(before)
    if was == now:
        return ReviewItem(PART_DECLARATIONS, SAME, after=shown_now)
    gone = [line for line in was if line not in now]
    came = [line for line in now if line not in was]
    return ReviewItem(
        PART_DECLARATIONS, CHANGED, before="; ".join(gone), after="; ".join(came)
    )


def _yes_no(verdict: bool) -> str:
    return "re-reads reach the disc" if verdict else "re-reads come from the cache"


def _cache_item(before: bool | None, after: bool | None, error: str) -> ReviewItem:
    if after is None:
        return ReviewItem(PART_CACHE, NOT_MEASURED, note=error)
    if before is None:
        return ReviewItem(PART_CACHE, NEW, after=_yes_no(after))
    outcome = SAME if before == after else CHANGED
    return ReviewItem(PART_CACHE, outcome, before=_yes_no(before), after=_yes_no(after))


def _offset_item(saved: int | None, found: int | None, error: str) -> ReviewItem:
    if found is None:
        return ReviewItem(PART_OFFSET, NOT_MEASURED, note=error)
    if saved is None:
        return ReviewItem(PART_OFFSET, NEW, after=f"{found:+d}")
    if saved == found:
        return ReviewItem(PART_OFFSET, SAME, after=f"{found:+d}")
    return ReviewItem(
        PART_OFFSET,
        CHANGED,
        before=f"{saved:+d} (saved)",
        after=f"{found:+d} (found on this disc)",
        note=(
            f"The saved {saved:+d} is kept and still applied; to use "
            f"{found:+d}, enter it in Set up drive and press Save offset."
        ),
    )


def build_review(
    *,
    reviewed_at: str,
    because: Sequence[str],
    declarations_before: Sequence[str] | None,
    declarations_after: Sequence[str] | None,
    declarations_error: str = "",
    declarations_asked: bool = True,
    cache_before: bool | None,
    cache_after: bool | None,
    cache_error: str = "",
    cache_asked: bool = True,
    offset_saved: int | None,
    offset_found: int | None,
    offset_error: str = "",
    offset_asked: bool = True,
    more: Sequence[ReviewItem] = (),
) -> DriveReview:
    """The review of one re-check from what was saved and what came back. Pure.

    A part that was not asked for (its backend cannot measure it) is left out,
    so the review lists only what drive setup re-ran. ``more``: parts built by their
    own module (``drive_review_speed``), listed last.
    """
    items: list[ReviewItem] = []
    if declarations_asked:
        items.append(
            _declarations_item(
                declarations_before, declarations_after, declarations_error
            )
        )
    if cache_asked:
        items.append(_cache_item(cache_before, cache_after, cache_error))
    if offset_asked:
        items.append(_offset_item(offset_saved, offset_found, offset_error))
    items.extend(more)
    return DriveReview(
        reviewed_at=clean_field(reviewed_at),
        because=tuple(clean_field(b) for b in because if clean_field(b)),
        items=tuple(items),
    )


# --- Stored form ----------------------------------------------------------------


def review_to_dict(review: DriveReview) -> dict[str, object]:
    """The review as it is stored in the profile."""
    return {
        "reviewed_at": review.reviewed_at,
        "because": list(review.because),
        "items": [
            {
                "part": item.part,
                "outcome": item.outcome,
                "before": item.before,
                "after": item.after,
                "note": item.note,
            }
            for item in review.items
        ],
    }


def _long_text(value: object) -> str:
    """A stored item's text: printable and bounded at 600 characters, else ""."""
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    if len(text) > 600 or any(ord(c) < 32 or ord(c) == 127 for c in text):
        return ""
    return text


def validate_review(raw: object) -> DriveReview | None:
    """The review stored in a profile, validated. Pure; never raises.

    ``None`` when absent or not an object, or with no review date. Items of an
    unknown part or outcome are dropped and logged; texts are bounded.
    """
    if not isinstance(raw, Mapping):
        return None
    reviewed_at = clean_field(raw.get("reviewed_at"))
    if not reviewed_at:
        log.warning("stored drive review has no usable date; ignored")
        return None
    because_raw = raw.get("because")
    because = (
        tuple(c for c in (clean_field(b) for b in because_raw[:_MAX_REASONS]) if c)
        if isinstance(because_raw, list)
        else ()
    )
    items: list[ReviewItem] = []
    items_raw = raw.get("items")
    for entry in items_raw[:_MAX_ITEMS] if isinstance(items_raw, list) else []:
        if not isinstance(entry, Mapping):
            continue
        part, outcome = entry.get("part"), entry.get("outcome")
        if part not in _PART_LABELS or outcome not in _OUTCOMES:
            log.warning(
                "stored drive review item %r/%r not known; dropped", part, outcome
            )
            continue
        items.append(
            ReviewItem(
                str(part),
                str(outcome),
                before=_long_text(entry.get("before")),
                after=_long_text(entry.get("after")),
                note=_long_text(entry.get("note")),
            )
        )
    return DriveReview(reviewed_at, because, tuple(items))


# --- The rip report's record ------------------------------------------------------


def report_block(
    staleness: object | None,
    saved: object | None,
    review: DriveReview | None,
) -> dict[str, object]:
    """``settings.drive_setup`` for a rip report (schema v50, TASKS R310). Pure.

    ``staleness`` is a `drive_setup_stamp.Staleness` (None when no drive was
    selected, which records ``state: "not_determined"``), ``saved`` the profile's
    `SetupStamp`, ``review`` its last review. A rip on a stale profile is never
    blocked; this is how its report says the drive's measurements were taken
    with an older setup. ``measured_with_older_setup`` is tri-state: null when
    it could not be determined, never false for "unknown".
    """
    state = str(getattr(staleness, "state", "") or "not_determined")
    stale = getattr(staleness, "stale", None)
    changes = getattr(staleness, "changes", ()) or ()
    return {
        "state": state,
        "measured_with_older_setup": bool(stale) if staleness is not None else None,
        "changes": [
            {
                "what": str(getattr(change, "label", "")),
                "before": str(getattr(change, "before", "")),
                "now": str(getattr(change, "now", "")),
            }
            for change in changes
        ],
        "not_compared": list(getattr(staleness, "uncompared", ()) or ()),
        "measured_at": str(getattr(saved, "taken_at", "") or "") or None,
        "last_review_at": review.reviewed_at if review is not None else None,
    }
