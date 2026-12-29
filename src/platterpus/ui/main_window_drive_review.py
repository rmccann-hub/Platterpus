"""The main window's half of the drive review (TASKS R310).

**The owner's word (2026-12-05):** *"make sure a new install, a reinstall, an
update, everything where there is a change, makes a new drive setup and reivew,
and chache testinging and all the rest."* A drive's profile records what its
measurements were taken with (`drive_setup_stamp`). This mixin compares that
with what is installed now and acts on the answer:

1. **Says so, once.** When the profile is stale, a status-area note with the
   changes (``_refresh_drive_staleness``); Setup & Updates' drive row says the
   same through `install_health.drive_setup_line`. Once per drive and set of
   changes per session, and logged.
2. **Re-checks the drive.** When an audio CD has been read and nothing else is
   reading the drive (no rip, no disc read, no test run, no Set up drive window
   already open), Set up drive opens by itself in REVIEW mode
   (``_maybe_start_drive_review``): its automatic run re-measures everything it
   measures. Closing it, or *Later* on the note, postpones the review until the
   next start; it is offered once per start.
3. **Saves a review.** When the review run ends by itself
   (``_on_drive_review_completed``), the review (`drive_review`) is saved with
   the profile, written to the log, shown in the window and the note, and the
   profile is stamped with what the new measurements were taken with, so it is
   current again. The profile file is `paths.DRIVE_PROFILES_PATH`, which the
   drive report a bundle carries reads.

The offset is never replaced by a review (``_review_keeps_saved_offset``): a
different offset found on the disc is shown beside the saved one.

Nothing here blocks the GUI thread: the "now" stamp is assembled from values
already in memory (the dependency check's report, read on its worker thread,
the drive list, ``os.uname``), and the measuring is the dialog's worker.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStatusBar,
    QWidget,
)

from platterpus import drive_review, drive_setup_stamp
from platterpus.drive_profiles import DriveProfile, has_measurements
from platterpus.ui import local_time
from platterpus.ui.accessibility import announce
from platterpus.ui.main_window_shared import MainWindowShared
from platterpus.ui.status_notes import add_to_status_area

if TYPE_CHECKING:
    from platterpus.drive_setup_stamp import SetupStamp, Staleness

log = logging.getLogger(__name__)


def current_setup_stamp(drive: object, taken_at: str = "") -> SetupStamp:
    """What is installed now, for ``drive`` (a DriveDescriptor). Never raises.

    The ripper's banner and the container come from the newest dependency
    check this process ran (`deps.manager.latest_report`), the same capture
    Help → About reads; before one has finished both are "" (not compared).
    """
    from platterpus import __version__
    from platterpus.deps import build_notes
    from platterpus.deps import manager as dep_manager

    report = dep_manager.latest_report()
    banner = build_notes.ripper_banner(report) if report is not None else None
    container = getattr(report, "ripping_container", None)
    return drive_setup_stamp.current_stamp(
        app_version=__version__,
        ripper_banner=banner,
        container_id=str(getattr(container, "container_id", "") or ""),
        container_created=str(getattr(container, "created", "") or ""),
        firmware=str(getattr(drive, "release", "") or ""),
        kernel=drive_setup_stamp.kernel_release(),
        taken_at=taken_at,
    )


class DriveReviewMixin(MainWindowShared):
    """Notices a stale drive profile, re-checks the drive, saves the review."""

    #: Drives (fingerprints) whose review the person postponed this start.
    _drive_review_postponed: set[str] | None = None
    #: Drives whose review was offered this start (opened by itself once).
    _drive_review_offered: set[str] | None = None
    #: The (fingerprint, reasons) last said in the note, so it is said once.
    _drive_stale_announced: tuple[str, tuple[str, ...]] | None = None
    #: The profile as it was when a review run started, for its "before".
    _drive_review_before: DriveProfile | None = None
    #: Why the running review was started (`Staleness.reasons`).
    _drive_review_reasons: tuple[str, ...] = ()
    #: The status-area note and its label, built on first use.
    _drive_review_note: QWidget | None = None
    _drive_review_note_label: QLabel | None = None

    # --- What the profile says now ------------------------------------------

    def _selected_drive_staleness(self) -> tuple[str, Staleness] | None:
        """``(label, staleness)`` for the selected drive, or None with none."""
        drive = self._drive_picker.current_drive()
        if drive is None:
            return None
        profile = self._drive_profiles.get(self._fingerprint_for(drive)[0])
        staleness = drive_setup_stamp.compare_stamps(
            profile.measured_with if profile is not None else None,
            current_setup_stamp(drive),
            measured=has_measurements(profile),
        )
        label = f"{drive.vendor.strip()} {drive.model.strip()}".strip()
        return label or "This drive", staleness

    def _drive_review_reasons_now(self) -> tuple[str, ...]:
        """What changed for the selected drive, or () when it is current."""
        found = self._selected_drive_staleness()
        if found is None or not found[1].stale:
            return ()
        return found[1].reasons()

    def _refresh_drive_staleness(self) -> None:
        """Say once, in the status area and the log, that the drive is stale.

        Called on every drive refresh and when a dependency check lands (the
        ripper's banner and the container come from it). Best-effort: a note
        must never stop the window.
        """
        try:
            drive = self._drive_picker.current_drive()
            found = self._selected_drive_staleness()
            if drive is None or found is None:
                return
            label, staleness = found
            if not staleness.stale:
                return
            key = (self._fingerprint_for(drive)[0], staleness.reasons())
            if self._drive_stale_announced == key:
                return
            self._drive_stale_announced = key
            sentence = drive_setup_stamp.stale_sentence(staleness, label)
            log.warning("drive setup is stale: %s", sentence)
            self._show_drive_review_note(sentence, offer_recheck=True)
        except Exception:  # noqa: BLE001 — a note is never load-bearing
            log.warning("could not compare the drive's setup", exc_info=True)

    def _drive_setup_report_block(self) -> dict[str, object] | None:
        """``settings.drive_setup`` for a rip starting now (report v50). Never raises.

        Logged when stale, so the log says the rip ran on measurements taken
        with an older setup; the rip itself goes ahead.
        """
        try:
            drive = self._drive_picker.current_drive()
            if drive is None:
                return drive_review.report_block(None, None, None)
            profile = self._drive_profiles.get(self._fingerprint_for(drive)[0])
            found = self._selected_drive_staleness()
            staleness = found[1] if found is not None else None
            if staleness is not None and staleness.stale:
                log.warning(
                    "this rip's drive measurements were taken with an older setup "
                    "(%s); the rip goes ahead and its report says so",
                    "; ".join(staleness.reasons()),
                )
            block = drive_review.report_block(
                staleness,
                profile.measured_with if profile is not None else None,
                profile.last_review if profile is not None else None,
            )
            return {**block, "speed_check": self._speed_answer_report()}
        except Exception:  # noqa: BLE001 — a report field must never stop a rip
            log.warning("could not record the drive's setup state", exc_info=True)
            return None

    # --- Starting the review --------------------------------------------------

    def _drive_review_blocked_reason(self) -> str:
        """Why a review must not start now, or "" when it may (R310 rule 2)."""
        if getattr(self, "_rip_thread", None) is not None:
            return "a rip is running"
        if self._drive_setup_dialog is not None:
            return "Set up drive is already open"
        console = getattr(self, "_script_console", None)
        runner = console.runner if console is not None else None
        if runner is not None and runner.running:
            return "a test run is going"
        # A test session armed, or a script set to start by itself at launch:
        # an unattended run must not meet a window that holds the drive for
        # minutes before its first step reads it.
        if getattr(self, "_acceptance_layout", None) is not None:
            return "a test session is set up"
        if getattr(self._config, "test_script_autorun", False):
            return "a test script starts by itself at this launch"
        if self._drive_is_busy_for_setup():
            return "the drive is being read"
        return ""

    def _maybe_start_drive_review(self, device: str, num_tracks: int) -> bool:
        """An audio CD was read: open Set up drive in review mode if due.

        Returns whether it opened. Once per drive per start, never while the
        drive or the window is busy, never after *Later*.
        """
        try:
            if num_tracks <= 0:
                return False
            drive = self._drive_picker.current_drive()
            if drive is None or (device and getattr(drive, "device", "") != device):
                return False
            reasons = self._drive_review_reasons_now()
            if not reasons:
                return False
            fingerprint = self._fingerprint_for(drive)[0]
            postponed = self._drive_review_postponed or set()
            offered = self._drive_review_offered or set()
            if fingerprint in postponed or fingerprint in offered:
                return False
            blocked = self._drive_review_blocked_reason()
            if blocked:
                log.info("drive review for %s waits: %s", device, blocked)
                return False
            self._drive_review_offered = {*offered, fingerprint}
            log.info(
                "drive review for %s starts by itself: %s", device, "; ".join(reasons)
            )
            self._open_drive_setup(automatic=True)
            return True
        except Exception:  # noqa: BLE001 — a review must never break a disc read
            log.warning("could not start the drive review", exc_info=True)
            return False

    def _begin_drive_review(self, reasons: tuple[str, ...]) -> None:
        """Remember the drive, and its profile before a review for the "before"."""
        self._drive_set_up = self._drive_now()
        drive = self._drive_picker.current_drive()
        profile = (
            self._drive_profiles.get(self._fingerprint_for(drive)[0])
            if drive is not None
            else None
        )
        self._drive_review_before = profile
        self._drive_review_reasons = reasons

    def _end_drive_review_window(self) -> None:
        """Set up drive closed. A review still owed is postponed to next start."""
        if self._drive_review_reasons:
            # The drive the window was about, which need not be the selected one.
            self._postpone_drive_review(self._drive_set_up[1])
        self._drive_review_before = None
        self._drive_review_reasons = ()

    def _postpone_drive_review(self, fingerprint: str = "") -> None:
        """Postpone the review for this start; it comes back at the next one."""
        if not fingerprint:
            drive = self._drive_picker.current_drive()
            if drive is None:
                return
            fingerprint = self._fingerprint_for(drive)[0]
        self._drive_review_postponed = {
            *(self._drive_review_postponed or set()),
            fingerprint,
        }
        log.info("drive review postponed until the next start (%s)", fingerprint)
        self._show_drive_review_note(
            "ⓘ The drive review is postponed: it comes back the next time "
            "Platterpus starts. Set up drive runs it now when you open it.",
            offer_recheck=False,
        )

    def _review_keeps_saved_offset(self, found: int) -> bool:
        """During a review, True when ``found`` differs from the saved offset.

        Then the saved one is kept and the review shows both; the offset is the
        user's to save (R310). An equal value goes through the ledger as usual,
        where a second disc can confirm it.
        """
        if not self._drive_review_reasons:
            return False
        before = self._drive_review_before
        saved = before.offset.value if before is not None and before.offset else None
        return saved is not None and saved != found

    # --- The review ---------------------------------------------------------

    def _on_drive_review_completed(self, result: object) -> None:
        """Build the review, save it and the new stamp, log and show it."""
        from platterpus import drive_report

        drive = self._drive_picker.current_drive()
        if drive is None or not self._drive_set_up_is_selected():
            return
        fingerprint = self._fingerprint_for(drive)[0]
        before = self._drive_review_before
        now = self._now_iso()
        declared_after = getattr(result, "declarations", None)
        declarations_error = str(getattr(result, "declarations_error", "") or "")
        review = drive_review.build_review(
            reviewed_at=now,
            because=self._drive_review_reasons,
            declarations_before=(
                drive_report.declaration_lines(before.declared)
                if before is not None and before.declared is not None
                else None
            ),
            declarations_after=(
                drive_report.declaration_lines(declared_after)
                if declared_after is not None
                else None
            ),
            declarations_error=declarations_error or "the drive gave no answer",
            cache_before=before.cache_defeat if before is not None else None,
            cache_after=getattr(result, "can_defeat_cache", None),
            cache_error=str(getattr(result, "analyze_error", "") or ""),
            cache_asked=bool(getattr(result, "cache_attempted", True))
            and self._backend.supports_cache_analysis(),
            offset_saved=(
                before.offset.value if before is not None and before.offset else None
            ),
            offset_found=getattr(result, "offset", None),
            offset_error=str(getattr(result, "offset_error", "") or ""),
            offset_asked=self._backend.supports_offset_detection(),
            more=self._speed_review_items(before, result),  # R457
        )
        profile = self._drive_profiles.get(fingerprint) or DriveProfile(
            fingerprint=fingerprint,
            vendor=getattr(drive, "vendor", ""),
            model=getattr(drive, "model", ""),
        )
        self._drive_profiles.upsert(
            replace(
                profile,
                measured_with=current_setup_stamp(drive, taken_at=now),
                last_review=review,
            )
        )
        self._drive_profiles.save()
        for line in review.lines():
            (log.warning if review.changed else log.info)("drive review: %s", line)
        if self._drive_setup_dialog is not None:
            shown = review.lines(local_time.day_and_clock(review.reviewed_at))
            self._drive_setup_dialog.show_offset_outcome("\n".join(shown))
        self._drive_review_reasons = ()
        self._drive_review_before = None
        self._drive_stale_announced = None
        self._show_drive_review_note(
            f"✓ Drive review done ({review.summary()}). It is saved with the drive's "
            "profile and in the log; Set up drive shows each part.",
            offer_recheck=False,
        )
        self._refresh_setting_views()

    def _stamp_measurements(self, drive: object) -> None:
        """Stamp the profile after an ordinary (not review) drive-setup save.

        A review stamps on completion only, so a stopped review stays stale.
        """
        if self._drive_review_reasons:
            return
        fingerprint = self._fingerprint_for(drive)[0]
        profile = self._drive_profiles.get(fingerprint)
        if profile is None or not has_measurements(profile):
            return
        self._drive_profiles.upsert(
            replace(profile, measured_with=current_setup_stamp(drive, self._now_iso()))
        )
        self._drive_profiles.save()

    # --- The note -------------------------------------------------------------

    def _show_drive_review_note(self, text: str, *, offer_recheck: bool) -> None:
        """Show ``text`` in the status-area note (a widget, like the cache note),
        on a row of its own, as wide as the window (`ui/status_notes.py`, R386)."""
        if not isinstance(self, QMainWindow):
            return  # a test double; the log line is the record
        if self._drive_review_note is None or self._drive_review_note_label is None:
            label = _new_drive_review_note(self.statusBar(), self)
            self._drive_review_note_label = label
            self._drive_review_note = label.parentWidget()
        self._drive_review_note_label.setText(text)
        note = self._drive_review_note
        if note is not None:
            for button in note.findChildren(QPushButton):
                if button.objectName() in ("recheckNow", "postponeReview"):
                    button.setVisible(offer_recheck)
            note.setVisible(True)
        announce(self._drive_review_note_label, text)

    def _on_recheck_now_clicked(self) -> None:
        """*Re-check now*: open Set up drive, which runs the review."""
        self._open_drive_setup(automatic=False)


def _new_drive_review_note(bar: QStatusBar, window: DriveReviewMixin) -> QLabel:
    """Build the note: a wrapped PlainText label, *Re-check now*, *Later*, *Dismiss*.

    No single-character shortcut on any button (accessibility rule 2); the
    ``⚠``/``✓``/``ⓘ`` at the start of each text carries its meaning without colour.
    """
    note = QWidget(bar)
    row = QHBoxLayout(note)
    row.setContentsMargins(0, 0, 0, 0)
    label = QLabel(note)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setAccessibleName("Drive review note")
    row.addWidget(label, 1)
    recheck = QPushButton("Re-check now", note)
    recheck.setObjectName("recheckNow")
    recheck.setAccessibleName("Re-check the drive now in Set up drive")
    recheck.clicked.connect(window._on_recheck_now_clicked)
    row.addWidget(recheck)
    later = QPushButton("Later", note)
    later.setObjectName("postponeReview")
    later.setAccessibleName("Postpone the drive review until the next start")
    later.clicked.connect(lambda: window._postpone_drive_review())
    row.addWidget(later)
    dismiss = QPushButton("Dismiss", note)
    dismiss.setAccessibleName("Dismiss the drive review note")
    dismiss.clicked.connect(lambda: note.setVisible(False))
    row.addWidget(dismiss)
    add_to_status_area(bar, note)
    note.setVisible(False)
    return label
