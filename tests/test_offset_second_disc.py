"""TASKS R250: Set up drive's offset search — a second disc confirms, a losing
value is shown.

KDD-50's two open ends. (1) The ledger recorded the source and not the disc, so a
second search could not be told from the same disc read twice; the offset record
now keeps the disc's AccurateRip ID, and a second, different disc that agrees
promotes the offset to CONFIRMED. (2) A found offset that lost to a saved one was
said in the log only; the Set up drive window now says it.
"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtWidgets import QApplication
from test_ui_main_window import _PIONEER_FP, _make_window, _pin_pioneer

from platterpus.drive_profile_store import DriveProfileStore
from platterpus.drive_profiles import (
    Confidence,
    DriveProfile,
    OffsetRecord,
    OffsetSource,
    reconcile_offset,
)
from platterpus.offset_search_outcome import outcome_line
from platterpus.workers.drive_setup_worker import DriveSetupResult

_DISC_A = "0012abcd-00aa00aa-aabbccdd"
_DISC_B = "0034ef01-00bb00bb-ccddeeff"


def _found(value: int, disc: str) -> OffsetRecord:
    return OffsetRecord(
        value, OffsetSource.OFFSET_FIND, Confidence.MEDIUM, "t", disc_id=disc
    )


def test_a_second_disc_that_agrees_confirms_the_offset() -> None:
    merged = reconcile_offset(_found(667, _DISC_A), _found(667, _DISC_B))
    assert merged.source is OffsetSource.CONFIRMED
    assert merged.confidence is Confidence.HIGH
    assert merged.disc_id == _DISC_A and merged.confirmed_by_disc == _DISC_B


def test_the_same_disc_twice_does_not_confirm() -> None:
    merged = reconcile_offset(_found(667, _DISC_A), _found(667, _DISC_A))
    assert merged.source is OffsetSource.OFFSET_FIND
    assert merged.confidence is Confidence.MEDIUM
    assert merged.confirmed_by_disc == ""


def test_an_unnamed_disc_cannot_confirm() -> None:
    """A record from before discs were named: two searches may be one disc."""
    for old, new in (
        (_found(667, ""), _found(667, _DISC_B)),
        (_found(667, _DISC_A), _found(667, "")),
    ):
        merged = reconcile_offset(old, new)
        assert merged.source is OffsetSource.OFFSET_FIND, (old, new)


def test_a_second_disc_that_disagrees_does_not_confirm() -> None:
    merged = reconcile_offset(_found(667, _DISC_A), _found(670, _DISC_B))
    assert merged.source is OffsetSource.OFFSET_FIND and merged.value == 670


def test_the_disc_ids_survive_the_store(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    store = DriveProfileStore(path=path)
    record = reconcile_offset(_found(667, _DISC_A), _found(667, _DISC_B))
    store.upsert(DriveProfile(fingerprint="vm:x", vendor="V", model="M", offset=record))
    store.save()
    loaded = DriveProfileStore.load(path).get("vm:x")
    assert loaded is not None and loaded.offset == record


# --- What the window says ---------------------------------------------------


def test_a_losing_value_names_both_values() -> None:
    held = OffsetRecord(6, OffsetSource.MANUAL, Confidence.MEDIUM, "t")
    line = outcome_line(667, _DISC_A, held)
    assert line.startswith("⚠") and "+6" in line and "+667" in line
    assert "entered by hand" in line


def test_a_confirmation_says_so_and_names_both_discs() -> None:
    held = reconcile_offset(_found(667, _DISC_A), _found(667, _DISC_B))
    line = outcome_line(667, _DISC_B, held, _found(667, _DISC_A))
    assert line.startswith("✓") and _DISC_A in line and _DISC_B in line


def test_the_same_disc_again_says_it_does_not_confirm_and_a_first_search_says_saved() -> (
    None
):
    """A first search's save has a line of its own since TASKS R345: the
    measured line above it no longer states the agreement rule."""
    first = _found(667, _DISC_A)
    saved = outcome_line(667, _DISC_A, first, None)
    assert saved.startswith("✓ Saved for this drive: +667"), saved
    assert "unless" not in saved
    line = outcome_line(667, _DISC_A, first, first)
    assert line.startswith("ⓘ") and "different disc" in line


class _OutcomeDialog:
    """The open Set up drive window, as far as the main window touches it."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        #: What each call said the drive keeps, and whether it was confirmed.
        self.kept: list[tuple[int | None, bool]] = []

    def show_offset_outcome(
        self, line: str, *, kept: int | None = None, confirmed: bool = False
    ) -> None:
        self.lines.append(line)
        self.kept.append((kept, confirmed))


@pytest.fixture()
def window(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> Generator[Any]:
    made = _make_window(qapp)
    _pin_pioneer(made, monkeypatch)
    yield made
    made._drive_setup_dialog = None
    stop_window_threads(made)
    made.deleteLater()


def test_two_discs_through_the_window_confirm_and_the_window_says_so(
    window: Any,
) -> None:
    dialog = _OutcomeDialog()
    window._drive_setup_dialog = dialog
    window._begin_drive_review(())  # as opening the window does: for this drive

    window._on_detection_recorded(
        DriveSetupResult(offset=667, disc_accuraterip_id=_DISC_A)
    )
    first = window._drive_profiles.get(_PIONEER_FP)
    assert first is not None and first.offset is not None
    assert (
        first.offset.source is OffsetSource.OFFSET_FIND
        and first.offset.disc_id == _DISC_A
    )
    # The first save says so (TASKS R345), and is not a confirmation.
    assert len(dialog.lines) == 1 and dialog.lines[0].startswith("✓ Saved")
    assert dialog.kept == [(667, False)]

    window._on_detection_recorded(
        DriveSetupResult(offset=667, disc_accuraterip_id=_DISC_B)
    )
    second = window._drive_profiles.get(_PIONEER_FP)
    assert second is not None and second.offset is not None
    assert second.offset.source is OffsetSource.CONFIRMED
    assert second.offset.confirmed_by_disc == _DISC_B
    assert len(dialog.lines) == 2 and dialog.lines[1].startswith("✓ Confirmed")
    assert dialog.kept[1] == (667, True)


def test_a_found_offset_that_loses_is_shown_in_the_window(window: Any) -> None:
    dialog = _OutcomeDialog()
    window._drive_setup_dialog = dialog
    window._begin_drive_review(())  # as opening the window does: for this drive
    window._on_manual_offset_saved(6)

    window._on_detection_recorded(
        DriveSetupResult(offset=667, disc_accuraterip_id=_DISC_A)
    )

    profile = window._drive_profiles.get(_PIONEER_FP)
    assert (
        profile is not None and profile.offset is not None and profile.offset.value == 6
    )
    assert len(dialog.lines) == 1
    assert dialog.lines[0].startswith("⚠ Not saved") and "+667" in dialog.lines[0]
    assert dialog.kept == [(6, False)], "the drive keeps the typed value"


def test_the_dialog_adds_the_line_to_its_results(qapp: QApplication) -> None:
    from test_cache_check_auto import _CacheBackend

    from platterpus.ui.drive_setup_dialog import DriveSetupDialog

    dialog = DriveSetupDialog(_CacheBackend(), "/dev/sr0")
    try:
        dialog._show_results("✓ Read offset measured from this disc: +667 samples.")
        dialog.show_offset_outcome("⚠ Not saved: this drive keeps +6.")
        text = dialog._results_label.toPlainText()
        assert text.splitlines() == [
            "✓ Read offset measured from this disc: +667 samples.",
            "⚠ Not saved: this drive keeps +6.",
        ]
    finally:
        dialog.reject()
        dialog.deleteLater()


def test_the_found_offsets_disc_reaches_the_ledger_through_the_override(
    window: Any,
) -> None:
    window._set_read_offset_override(667, OffsetSource.OFFSET_FIND, disc_id=_DISC_A)
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.offset is not None
    assert profile.offset.disc_id == _DISC_A


# --- Set up drive after a disc confirms a saved offset (TASKS R345) -----------
#
# The owner's screenshot of 0.7.135, 2026-12-10: the top line still said 'click
# "Save offset" to use it' after the offset was saved and confirmed; the measured
# line hedged "saved for this drive, unless an offset already saved for it
# disagrees" above a line saying the two agreed; and the results box left a large
# empty area under its three lines.


def _known_line(dialog: Any) -> str:
    label = dialog._known_offset_label
    assert label is not None, "no known-offset line: the drive was not recognised"
    from PySide6.QtGui import QTextDocument

    document = QTextDocument()
    document.setHtml(label.text())
    return document.toPlainText()


def test_the_known_offset_line_stops_asking_for_a_save_once_a_disc_confirms(
    qapp: QApplication,
) -> None:
    from test_cache_check_auto import _CacheBackend

    from platterpus.ui.drive_setup_dialog import DriveSetupDialog

    dialog = DriveSetupDialog(
        _CacheBackend(),
        "/dev/sr0",
        known_offset=667,
        current_offset=667,
        saved_offset=667,
        drive_label="PIONEER BD-RW BDR-209D",
    )
    try:
        opened = _known_line(dialog)
        assert "Save offset" not in opened, opened
        assert "saved for this drive" in opened
        dialog.show_offset_outcome(
            "✓ Confirmed: +667 agrees with the offset this drive already had.",
            kept=667,
            confirmed=True,
        )
        after = _known_line(dialog)
        assert "Save offset" not in after and "confirmed" in after, after
    finally:
        dialog.reject()
        dialog.deleteLater()


def test_the_known_offset_line_asks_for_a_save_only_until_one_happens(
    qapp: QApplication,
) -> None:
    from test_cache_check_auto import _CacheBackend

    from platterpus.ui.drive_setup_dialog import DriveSetupDialog

    dialog = DriveSetupDialog(
        _CacheBackend(), "/dev/sr0", known_offset=667, drive_label="PIONEER"
    )
    try:
        assert 'click "Save offset"' in _known_line(dialog)
        dialog.show_offset_outcome("✓ Saved for this drive: +667.", kept=667)
        assert "Save offset" not in _known_line(dialog)
    finally:
        dialog.reject()
        dialog.deleteLater()


def test_the_measured_line_says_what_was_measured_not_the_rule() -> None:
    from platterpus.ui.drive_setup_dialog import _format_result

    text = _format_result(DriveSetupResult(offset=667, disc_accuraterip_id=_DISC_A))
    measured = text.splitlines()[0]
    assert measured.startswith("✓ Read offset measured from this disc: +667")
    assert "unless" not in text and "disagrees" not in text, text


def test_the_results_box_is_sized_to_its_text(qapp: QApplication) -> None:
    """Three lines of result, and no large empty area under them."""
    from test_cache_check_auto import _CacheBackend

    from platterpus.ui.drive_setup_dialog import DriveSetupDialog

    dialog = DriveSetupDialog(_CacheBackend(), "/dev/sr0", known_offset=667)
    try:
        dialog.show()
        dialog._show_results(
            "✓ Read offset measured from this disc: +667 samples.\n"
            "✓ Audio cache: re-reads reach the disc (measured and saved)."
        )
        dialog.show_offset_outcome(
            "✓ Confirmed: +667 agrees with the offset this drive already had.",
            kept=667,
            confirmed=True,
        )
        QApplication.processEvents()
        box = dialog._results_label
        assert box.isVisible()
        # Measured apart from the box's own answer, so a box that reports a
        # wrong size cannot vouch for itself: the text, in the box's font, laid
        # out at the width the box gives it, plus the frame.
        import math

        from PySide6.QtGui import QTextDocument

        text = QTextDocument()
        text.setDefaultFont(box.font())
        text.setDocumentMargin(box.document().documentMargin())
        text.setPlainText(box.toPlainText())
        text.setTextWidth(box.viewport().width())
        needed = math.ceil(text.size().height()) + 2 * box.frameWidth()
        assert len(box.toPlainText().splitlines()) == 3
        spacing = box.fontMetrics().lineSpacing()
        assert box.height() <= needed + spacing, (
            f"the results box is {box.height()} px for {needed} px of text"
        )
        assert box.height() >= needed - 2, "the box is cut short of its text"
    finally:
        dialog.reject()
        dialog.deleteLater()
