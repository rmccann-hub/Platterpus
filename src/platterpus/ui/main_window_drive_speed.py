# SPDX-License-Identifier: GPL-3.0-only
"""The selected drive's answer to *do you read slower when asked?*, kept and used (R457).

Drive setup measures it (``ui/drive_setup_speed``, ``workers/speed_check_step``); this
is the main window's half, one method for each use: tell the window whether it is due,
save what came back, show it beside the drive's other answers, hand it to a rip, and
put it in the rip's report.

Every one of them reads ``speed_answer``'s rule for the drive's firmware **now**, so an
answer from an older firmware is shown as not checked, starts the check again, and is
not acted on by a rip: one rule, not five.

Under ``DriveMixin`` (``docs/architecture.md`` §3.6).
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from platterpus import speed_answer
from platterpus.drive_review_speed import speed_item
from platterpus.ui.main_window_selected_drive import SelectedDriveMixin

if TYPE_CHECKING:
    from platterpus.adapters.speed_check_probe import SpeedCheckReading
    from platterpus.drive_profiles import DriveProfile
    from platterpus.drive_review import ReviewItem

log = logging.getLogger(__name__)

#: In the Set up drive window, when two checks of one drive came out differently.
CHECKS_DISAGREE: str = (
    "⚠ An earlier check of this drive came out the other way, so neither answer is "
    "used. The next check decides; press Check speed to run it, with another CD in "
    "if you have one."
)


def _release(drive: object) -> str:
    """The firmware revision the drive reports now, "" when it reports none."""
    return str(getattr(drive, "release", "") or "")


class DriveSpeedMixin(SelectedDriveMixin):
    """What the window does with the drive's saved speed answer."""

    def _selected_speed_answer(self) -> tuple[speed_answer.SpeedAnswer | None, str]:
        """The selected drive's saved answer and its firmware now; none: (None, "")."""
        drive = self._drive_picker.current_drive()
        if drive is None:
            return None, ""
        profile = self._drive_profiles.get(self._fingerprint_for(drive)[0])
        return profile.speed_answer if profile is not None else None, _release(drive)

    def _speed_answer_holds(self) -> bool | None:
        """Whether drive setup has nothing to check. None: it does not apply, since no
        drive is selected or the ripper cannot be asked, and nothing starts by itself."""
        if self._drive_picker.current_drive() is None:
            return None
        if not self._backend.supports_speed_check():
            return None
        return not speed_answer.check_due(*self._selected_speed_answer())

    def _drive_obeys_speed(self) -> bool | None:
        """What a rip starting now may take as known of the selected drive.

        Never raises: a rip goes ahead without it, finding out as it goes.
        """
        try:
            return speed_answer.drive_obeys(*self._selected_speed_answer())
        except Exception:  # noqa: BLE001 — a known answer must never stop a rip
            log.exception("could not read whether the drive reads slower when asked")
            return None

    def _keep_speed_answer(self, drive: object, reading: SpeedCheckReading) -> None:
        """Save what a check found, by ``speed_answer.keep``, and say where it stands.

        The profile is made first where the drive has none yet, so a check pressed for
        on a drive nothing else is known about is kept too.
        """
        from platterpus.adapters.speed_check_probe import stamped

        fingerprint = self._fingerprint_for(drive)[0]
        profile = self._drive_profiles.get(fingerprint)
        if profile is None:
            self._record_drive_fact(drive)
            profile = self._drive_profiles.get(fingerprint)
        if profile is None:
            log.warning("the drive's speed answer was not kept: it has no profile")
            return
        new = stamped(reading, _release(drive))
        kept = speed_answer.keep(profile.speed_answer, new)
        self._drive_profiles.upsert(replace(profile, speed_answer=kept))
        self._drive_profiles.save()
        log.info(
            "reads slower when asked: this check: %s; kept for the drive: %s",
            speed_answer.words(new),
            speed_answer.words(kept),
        )
        dialog = self._drive_setup_dialog
        if kept.why == speed_answer.WHY_DISAGREE and dialog is not None:
            dialog.show_offset_outcome(CHECKS_DISAGREE)

    def _speed_review_items(
        self, before: DriveProfile | None, result: object
    ) -> tuple[ReviewItem, ...]:
        """The drive review's line for this check; () when the review did not ask it.

        Built after the new answer was saved, so it can say what the drive now keeps.
        """
        step = getattr(result, "speed", None)
        reading = getattr(step, "reading", None)
        if step is None or not self._backend.supports_speed_check():
            return ()
        stopped = "the check was stopped" if step.stopped else ""
        return (
            speed_item(
                before.speed_answer if before is not None else None,
                reading.answer if reading is not None else None,
                error=step.error or stopped,
                kept=self._selected_speed_answer()[0],
            ),
        )

    def _show_speed_answer(self, drive: object, profile: DriveProfile | None) -> None:
        """The drive's row in Disc details, beside its cache verdict."""
        answer = profile.speed_answer if profile is not None else None
        told = speed_answer.words(answer, _release(drive))
        if speed_answer.check_due(answer, _release(drive)):
            told += " — runs in Set up drive with an audio CD in"
        self._disc_info_panel.set_drive_speed_answer(told)

    def _speed_answer_report(self) -> dict[str, object] | None:
        """``settings.drive_setup.speed_check`` for a rip starting now (schema 61)."""
        if self._drive_picker.current_drive() is None:
            return None
        return speed_answer.report_block(*self._selected_speed_answer())


__all__ = ["CHECKS_DISAGREE", "DriveSpeedMixin"]
