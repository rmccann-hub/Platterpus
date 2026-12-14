# SPDX-License-Identifier: GPL-3.0-only
"""What Set up drive says after an offset search is saved, or is not (R250).

**Why this exists** (KDD-50's two open ends, TASKS R250). Set up drive's offset
search (``cyanrip -f``, R150) saves a found offset through the drive ledger,
whose agreement rule (``drive_profiles.reconcile_offset``) keeps an offset the
user typed, or one already confirmed, over a disagreeing found one. Two things
followed that the window never said:

* **A losing value was said in the log only.** The window printed "measured …
  saved for this drive, unless an offset already saved disagrees", and the user
  could not tell which had happened. :func:`outcome_line` names both values.
* **A second disc could not confirm.** The ledger recorded the source, not the
  disc, so a second search could not be told from the same disc read twice. The
  offset record now carries the disc's AccurateRip ID, and a second, different
  disc that agrees promotes the offset to CONFIRMED; this line says so.

Pure; never raises. The main window calls it after the save and hands the line
to the open Set up drive window (``DriveSetupDialog.show_offset_outcome``).
"""

from __future__ import annotations

from platterpus.drive_profiles import OffsetRecord, OffsetSource, describe_source


def outcome_line(
    found: int,
    disc_id: str,
    held: OffsetRecord | None,
    before: OffsetRecord | None = None,
) -> str:
    """The sentence for the window: what the drive keeps after the search.

    ``found`` is the offset the search measured on the disc whose AccurateRip ID
    is ``disc_id`` (``""`` unread); ``held`` is what the drive keeps afterwards,
    ``before`` what it kept before the search was saved.
    Every non-empty line starts with a status mark, never colour alone.

    ``""`` only when nothing was saved (``held`` is None). **The plain save has
    a line of its own since TASKS R345**: the measured line above it used to
    carry "saved, unless an offset already saved disagrees", the rule rather
    than the outcome, and now says only what was measured, so this line is the
    one place that says what happened.
    """
    if held is None:
        return ""
    if held.value != found:
        return (
            f"⚠ Not saved: this drive keeps its read offset {held.value:+d} "
            f"({describe_source(held.source)}), which disagrees with the "
            f"{found:+d} found on this disc. Both are in the log. If you trust the "
            "found value, type it in the field below and press Save offset."
        )
    if held.confirmed_by_disc and disc_id and held.confirmed_by_disc == disc_id:
        return (
            f"✓ Confirmed: a second disc agrees on {found:+d} (AccurateRip discs "
            f"{held.disc_id} and {held.confirmed_by_disc}), so this drive's offset "
            "is now confirmed."
        )
    if held.source is OffsetSource.CONFIRMED:
        return (
            f"✓ Confirmed: {found:+d} agrees with the offset this drive already had, "
            "so it is now confirmed by two independent sources."
        )
    if before is not None and disc_id and before.disc_id == disc_id:
        return (
            "ⓘ Measured on the same disc as before, so it does not confirm the "
            "offset: a different disc in AccurateRip that agrees would."
        )
    return (
        f"✓ Saved for this drive: {found:+d}. It was measured on one disc; a "
        "second disc in AccurateRip, or the AccurateRip drive list, that agrees "
        "will confirm it."
    )


def is_confirmed(found: int, disc_id: str, held: OffsetRecord | None) -> bool:
    """Whether the line :func:`outcome_line` gives says the offset is confirmed.

    Set up drive's known-offset line reads it (TASKS R345), so the two lines
    cannot disagree: it is true exactly for the two "✓ Confirmed" branches.
    """
    if held is None or held.value != found:
        return False
    if held.confirmed_by_disc and disc_id and held.confirmed_by_disc == disc_id:
        return True
    return held.source is OffsetSource.CONFIRMED
