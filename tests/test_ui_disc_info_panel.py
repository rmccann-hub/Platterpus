"""Tests for platterpus.ui.disc_info_panel."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from platterpus.adapters.musicbrainz_client import ReleaseSummary
from platterpus.parsers.cd_info import DiscInfo
from platterpus.parsers.drive_list import DriveDescriptor
from platterpus.parsers.rip_log import AccurateRipResult, RipLog, TrackResult
from platterpus.ui.disc_info_panel import DiscInfoPanel, format_drive_summary


def _track(number: int, *, matched: bool) -> TrackResult:
    """A TrackResult whose AccurateRip v1 either matched or wasn't in the DB.

    A real match always carries a confidence ≥ 1 (how many submitted rips
    share the CRC); a "not present" track has no confidence — mirror that so
    the fixture exercises the real confidence-based verification rule.
    """
    if matched:
        ar = AccurateRipResult(version=1, result="Found, exact match", confidence=12)
    else:
        ar = AccurateRipResult(
            version=1, result="Track not present in AccurateRip database"
        )
    return TrackResult(number=number, accuraterip_v1=ar)


def _release(
    mbid: str = "x",
    title: str = "Album",
    artist: str = "Artist",
) -> ReleaseSummary:
    return ReleaseSummary(mbid=mbid, title=title, artist_credit=artist)


# --- Initial state -------------------------------------------------------


def test_default_state_shows_placeholders(qapp: QApplication) -> None:
    panel = DiscInfoPanel()

    assert panel._drive_value.text() == "(no drive)"
    assert panel._mb_id_value.text() == "—"
    assert panel._cddb_id_value.text() == "—"
    assert panel._mb_match_value.text() == "—"
    # AccurateRip is a post-rip fact — blank until a rip log lands, never a
    # premature "verified".
    assert panel._accuraterip_value.text() == "—"


def test_value_labels_have_accessible_names(qapp: QApplication) -> None:
    # Each value sits beside a cosmetic QFormLayout label that a screen reader
    # can't tie to the value, so every value carries its own accessible name
    # (a11y, principle #10).
    panel = DiscInfoPanel()
    assert panel._drive_value.accessibleName()
    assert panel._mb_id_value.accessibleName()
    assert panel._cddb_id_value.accessibleName()
    assert panel._mb_match_value.accessibleName()
    assert panel._accuraterip_value.accessibleName()
    assert panel._offset_value.accessibleName()


# --- Drive selection -----------------------------------------------------


def test_set_drive_updates_label(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    panel.set_drive("/dev/sr0")
    assert panel._drive_value.text() == "/dev/sr0"


def test_set_drive_shows_make_model_firmware(qapp: QApplication) -> None:
    """With the full descriptor, the panel identifies the exact drive —
    make, model, firmware, and device — not just the /dev node."""
    panel = DiscInfoPanel()
    panel.set_drive(
        "/dev/sr0",
        DriveDescriptor(
            device="/dev/sr0",
            vendor="PIONEER",
            model="BD-RW  BDR-209D",  # sysfs double-spacing is collapsed
            release="1.51",
        ),
    )
    assert (
        panel._drive_value.text() == "PIONEER BD-RW BDR-209D · firmware 1.51 · /dev/sr0"
    )


def test_format_drive_summary_variants() -> None:
    """The pure formatter: full record, missing firmware, and no record."""
    full = DriveDescriptor(
        device="/dev/sr1", vendor="HL-DT-ST", model="BD-RE WH16NS40", release="1.05"
    )
    assert (
        format_drive_summary(full)
        == "HL-DT-ST BD-RE WH16NS40 · firmware 1.05 · /dev/sr1"
    )
    # A drive whose firmware sysfs node was unreadable ("" release) just omits it.
    no_fw = DriveDescriptor(
        device="/dev/sr0", vendor="PIONEER", model="BDR-209D", release=""
    )
    assert format_drive_summary(no_fw) == "PIONEER BDR-209D · /dev/sr0"
    # No descriptor at all → bare device, then the placeholder.
    assert format_drive_summary(None, "/dev/sr0") == "/dev/sr0"
    assert format_drive_summary(None, None) == "(no drive)"


def test_set_drive_none_shows_placeholder(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    panel.set_drive("/dev/sr0")
    panel.set_drive(None)
    assert panel._drive_value.text() == "(no drive)"


def test_set_drive_clears_disc_fields(qapp: QApplication) -> None:
    """Switching drives must wipe the previously-loaded disc's info."""
    panel = DiscInfoPanel()
    panel.set_disc_info(
        DiscInfo(
            cddb_disc_id="abc",
            musicbrainz_disc_id="mb-id",
            musicbrainz_submit_url="",
        )
    )
    panel.set_mb_matches([_release()])

    panel.set_drive("/dev/sr1")

    assert panel._mb_id_value.text() == "—"
    assert panel._cddb_id_value.text() == "—"
    assert panel._mb_match_value.text() == "—"


# --- Cache-defeat verdict (KDD-29) ---------------------------------------


def test_set_drive_cache_defeat_shows_verdict(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    panel.set_drive_cache_defeat("Yes — cache defeated on re-read (measured)")
    assert "Yes" in panel._cache_value.text()


def test_cache_defeat_row_is_copy_selectable_and_named(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    assert panel._cache_value.accessibleName()  # named for screen readers
    # blank text falls back to the placeholder, never an empty label
    panel.set_drive_cache_defeat("")
    assert panel._cache_value.text() == "—"


def test_drive_change_clears_stale_cache_verdict(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    panel.set_drive_cache_defeat("Yes — measured")
    panel.set_drive("/dev/sr1")  # a new drive: the old verdict must not linger
    assert panel._cache_value.text() == "—"


# --- Disc info -----------------------------------------------------------


def test_set_disc_info_loading_shows_status(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    panel.set_disc_info_loading()

    assert panel._mb_id_value.text() == "…"
    assert panel._cddb_id_value.text() == "…"
    assert panel._mb_match_value.text() == "reading disc…"


def test_set_disc_info_populates_ids(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    info = DiscInfo(
        cddb_disc_id="940A6A0B",
        musicbrainz_disc_id="wzr8h2ssXg4F2.x8L3KqB9PHevc-",
        musicbrainz_submit_url="https://example",
    )
    panel.set_disc_info(info)

    assert panel._mb_id_value.text() == "wzr8h2ssXg4F2.x8L3KqB9PHevc-"
    assert panel._cddb_id_value.text() == "940A6A0B"


def test_set_disc_info_empty_ids_show_placeholder(
    qapp: QApplication,
) -> None:
    panel = DiscInfoPanel()
    info = DiscInfo()
    panel.set_disc_info(info)

    assert panel._mb_id_value.text() == "—"
    assert panel._cddb_id_value.text() == "—"


def test_set_disc_info_error_shows_message(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    panel.set_disc_info_error("disc not present")
    assert "disc not present" in panel._mb_match_value.text()


def test_a_pending_retry_is_shown_as_work_in_progress_not_an_error(
    qapp: QApplication,
) -> None:
    panel = DiscInfoPanel()
    panel.set_disc_info_retrying("couldn't read the disc yet — trying again")
    assert panel._mb_match_value.text() == "couldn't read the disc yet — trying again"
    assert panel._mb_id_value.text() == "…"
    assert not panel._mb_match_value.text().startswith("error")


def test_a_removed_disc_says_what_the_drive_reported_and_what_to_do(
    qapp: QApplication,
) -> None:
    """Dashes alone look like an app that saw nothing (rig report 2026-09-28)."""
    panel = DiscInfoPanel()
    panel.set_no_disc()
    text = panel._mb_match_value.text()
    assert text.startswith("the drive reports no disc")
    assert "read automatically" in text and "Rescan disc" in text


def test_every_value_label_renders_plain_text(qapp: QApplication) -> None:
    """The error line carries the ripper's own words. Under Qt's default AutoText
    a `<` in them starts markup and the rest of the sentence is not rendered.

    The format is what is asserted: `text()` returns the string as set under
    either format, so reading it back could not tell the two apart."""
    from PySide6.QtCore import Qt

    panel = DiscInfoPanel()
    labels = [
        panel._drive_value,
        panel._mb_id_value,
        panel._cddb_id_value,
        panel._catalogue_value,
        panel._mb_match_value,
        panel._accuraterip_value,
        panel._offset_value,
        panel._cache_value,
    ]
    assert all(label.textFormat() == Qt.TextFormat.PlainText for label in labels), (
        "a value label was built on AutoText — see _value_label()"
    )


# --- MusicBrainz match ---------------------------------------------------


def test_set_mb_loading_shows_status(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    panel.set_mb_loading()
    assert panel._mb_match_value.text() == "querying MusicBrainz…"


def test_set_mb_matches_empty_shows_not_in_database(
    qapp: QApplication,
) -> None:
    panel = DiscInfoPanel()
    panel.set_mb_matches([])
    assert panel._mb_match_value.text() == "not in MusicBrainz"


def test_set_mb_matches_single_shows_release_name(
    qapp: QApplication,
) -> None:
    panel = DiscInfoPanel()
    panel.set_mb_matches([_release(artist="Pink Floyd", title="Dark Side")])

    text = panel._mb_match_value.text()
    assert "1 match" in text
    assert "Pink Floyd" in text
    assert "Dark Side" in text


def test_set_mb_matches_multiple_shows_count_and_hint(
    qapp: QApplication,
) -> None:
    panel = DiscInfoPanel()
    panel.set_mb_matches([_release(), _release(mbid="y"), _release(mbid="z")])
    text = panel._mb_match_value.text()
    assert "3 matches" in text
    assert "pick" in text.lower()


def test_set_mb_matches_handles_missing_metadata(
    qapp: QApplication,
) -> None:
    panel = DiscInfoPanel()
    panel.set_mb_matches([_release(title="", artist="")])
    text = panel._mb_match_value.text()
    assert "Unknown Title" in text
    assert "Unknown Artist" in text


def test_set_mb_error_shows_message(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    panel.set_mb_error("network down")
    text = panel._mb_match_value.text()
    assert "network down" in text


# --- AccurateRip outcome -------------------------------------------------


def test_accuraterip_none_matched_reports_not_in_database(
    qapp: QApplication,
) -> None:
    """A CD-R (nothing in the DB) must NOT read as 'verified'."""
    panel = DiscInfoPanel()
    rip_log = RipLog(tracks=tuple(_track(n, matched=False) for n in range(1, 17)))
    panel.set_accuraterip_result(rip_log)
    assert panel._accuraterip_value.text() == "not in database"


def test_accuraterip_all_matched_reports_verified(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    rip_log = RipLog(tracks=tuple(_track(n, matched=True) for n in range(1, 4)))
    panel.set_accuraterip_result(rip_log)
    text = panel._accuraterip_value.text()
    assert "verified" in text
    assert "3" in text


def test_accuraterip_partial_match_reports_fraction(
    qapp: QApplication,
) -> None:
    panel = DiscInfoPanel()
    rip_log = RipLog(
        tracks=(
            _track(1, matched=True),
            _track(2, matched=False),
            _track(3, matched=True),
        )
    )
    panel.set_accuraterip_result(rip_log)
    assert panel._accuraterip_value.text() == "2 of 3 tracks matched"


def test_accuraterip_no_tracks_stays_placeholder(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    panel.set_accuraterip_result(RipLog(tracks=()))
    assert panel._accuraterip_value.text() == "—"


def test_accuraterip_confidence_zero_exact_match_is_not_verified(
    qapp: QApplication,
) -> None:
    """Regression: a confidence-0 'exact match' must NOT read as verified.

    The old string-only check ("exact match" in result) counted this as a
    match while the results-pane banner did not — two surfaces disagreeing on
    the same screen. Both now share the confidence ≥ 1 rule.
    """
    panel = DiscInfoPanel()
    rip_log = RipLog(
        tracks=(
            TrackResult(
                number=1,
                copy_crc="ABCD1234",
                accuraterip_v1=AccurateRipResult(
                    version=1, result="Found, exact match", confidence=0
                ),
            ),
        )
    )
    panel.set_accuraterip_result(rip_log)
    assert panel._accuraterip_value.text() == "not in database"


def test_accuraterip_counts_cyanrip_style_match(qapp: QApplication) -> None:
    """Regression: cyanrip writes 'accurately ripped, confidence N' — no
    'exact match' substring — so the old string check missed EVERY cyanrip
    verification. The confidence-based rule counts it correctly."""
    panel = DiscInfoPanel()
    rip_log = RipLog(
        tracks=(
            TrackResult(
                number=1,
                accuraterip_v1=AccurateRipResult(
                    version=1, result="accurately ripped, confidence 3", confidence=3
                ),
            ),
        )
    )
    panel.set_accuraterip_result(rip_log)
    assert "verified" in panel._accuraterip_value.text()


def test_a_subset_rip_is_named_as_the_last_rip_not_the_disc(
    qapp: QApplication,
) -> None:
    """TASKS R113 (the 2026-11-03 Full run): after the full rip found track 5
    wrong, a one-track rip left this row reading "verified — all 1 tracks
    matched", the disc's status as far as the panel could say. A rip of fewer
    tracks than the disc has is named as the last rip's, and never "verified"."""
    panel = DiscInfoPanel()
    panel.set_accuraterip_result(
        RipLog(tracks=(_track(1, matched=True),)), disc_track_total=14
    )
    text = panel._accuraterip_value.text()
    assert text == "last rip, 1 of 14 tracks: 1 matched"
    assert "verified" not in text
    panel.set_accuraterip_result(
        RipLog(tracks=(_track(1, matched=False), _track(2, matched=False))),
        disc_track_total=14,
    )
    assert (
        panel._accuraterip_value.text() == "last rip, 2 of 14 tracks: not in database"
    )


def test_a_whole_disc_rip_keeps_the_disc_wording_and_counts_in_english(
    qapp: QApplication,
) -> None:
    """The mirror case, and the grammar: one track is "1 of 1 track", never
    "all 1 tracks" (TASKS R113)."""
    panel = DiscInfoPanel()
    panel.set_accuraterip_result(
        RipLog(tracks=tuple(_track(n, matched=True) for n in range(1, 15))),
        disc_track_total=14,
    )
    assert panel._accuraterip_value.text() == "verified — all 14 tracks matched"
    panel.set_accuraterip_result(
        RipLog(tracks=(_track(1, matched=True),)), disc_track_total=1
    )
    assert panel._accuraterip_value.text() == "verified — 1 of 1 track matched"
    panel.set_accuraterip_result(
        RipLog(tracks=(_track(1, matched=True), _track(2, matched=False))),
        disc_track_total=2,
    )
    assert panel._accuraterip_value.text() == "1 of 2 tracks matched"


def test_set_drive_clears_accuraterip_result(qapp: QApplication) -> None:
    """A new disc means the old AccurateRip verdict no longer applies."""
    panel = DiscInfoPanel()
    panel.set_accuraterip_result(RipLog(tracks=(_track(1, matched=True),)))
    panel.set_drive("/dev/sr1")
    assert panel._accuraterip_value.text() == "—"


# --- Lifecycle: drive change after data ----------------------------------


def test_set_drive_called_twice_resets_in_between(
    qapp: QApplication,
) -> None:
    """A user changing drives mid-flow must always see a clean panel."""
    panel = DiscInfoPanel()
    panel.set_drive("/dev/sr0")
    panel.set_disc_info(DiscInfo(cddb_disc_id="aaa", musicbrainz_disc_id="bbb"))
    panel.set_drive("/dev/sr1")
    panel.set_disc_info_loading()

    # The previous disc's IDs must not leak.
    assert "aaa" not in panel._cddb_id_value.text()
    assert "bbb" not in panel._mb_id_value.text()


# --- Read-offset provenance row (UX gap #6) ------------------------------


def test_offset_provenance_row_starts_blank(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    assert panel._offset_value.text() == "—"


def test_set_drive_offset_provenance_renders(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    panel.set_drive_offset_provenance("+667 — from the AccurateRip list (medium)")
    assert "+667" in panel._offset_value.text()
    # Accessible name is set so screen readers announce the row (principle #10).
    assert panel._offset_value.accessibleName() == "Read offset provenance"


def test_set_drive_clears_offset_provenance(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    panel.set_drive_offset_provenance("+667 — measured on this drive (high)")
    panel.set_drive("/dev/sr1")  # picking a new drive clears the stale line
    assert panel._offset_value.text() == "—"


# --- Keyboard reachability + announcements (a11y gap #4) ---------------------


def test_value_labels_are_tab_reachable(qapp: QApplication) -> None:
    """Qt gives keyboard-selectable labels only ClickFocus, so without an
    explicit StrongFocus a keyboard-only user could never Tab to a disc ID to
    copy it — the flag would be dead. Regression for the gap-#4 sweep fix."""
    from PySide6.QtCore import Qt

    panel = DiscInfoPanel()
    for label in (
        panel._drive_value,
        panel._mb_id_value,
        panel._cddb_id_value,
        panel._catalogue_value,
        panel._mb_match_value,
        panel._accuraterip_value,
        panel._offset_value,
    ):
        assert label.focusPolicy() & Qt.FocusPolicy.TabFocus
        assert (
            label.textInteractionFlags()
            & Qt.TextInteractionFlag.TextSelectableByKeyboard
        )


def _capture_announcements(monkeypatch) -> list[str]:
    heard: list[str] = []
    monkeypatch.setattr(
        "platterpus.ui.disc_info_panel.announce",
        lambda _source, message: heard.append(message) or True,
    )
    return heard


def test_mb_outcomes_are_announced(qapp: QApplication, monkeypatch) -> None:
    """Disc identification is the async status the user is waiting on after
    inserting a disc — its outcomes must be audible without focus (gap #4)."""
    heard = _capture_announcements(monkeypatch)
    panel = DiscInfoPanel()

    panel.set_mb_loading()  # transient — deliberately NOT announced
    panel.set_mb_matches([])
    panel.set_mb_error("rate limited")
    panel.set_disc_info_error("no disc")

    assert heard == [
        "MusicBrainz: not in MusicBrainz",
        "MusicBrainz error: rate limited",
        "error: no disc",
    ]


def test_offset_guard_warning_is_announced(qapp: QApplication, monkeypatch) -> None:
    """The wrong-offset guard line is trust-critical; the plain provenance
    line is routine and stays silent."""
    heard = _capture_announcements(monkeypatch)
    panel = DiscInfoPanel()

    panel.set_drive_offset_provenance("+667 — AccurateRip list (medium)")
    panel.set_drive_offset_provenance("⚠ two identical drives share this profile")

    assert heard == ["⚠ two identical drives share this profile"]


# --- Layout: a long value must not set the panel's minimum width --------------
#
# Same real-hardware report as the results pane (2026-07-28): the window looked
# right maximised and fell apart when made smaller. Every *value* label here is
# populated at runtime, and some of those values are sentences — "+667 —
# confirmed — two independent sources agree (high confidence)", an album title
# with its year and label. Un-wrapped, each one's whole line became the panel's
# minimum width: 208 px empty, 575 px once a real rip had filled it in.
#
# Pinned as an invariant, not a pixel count: a longer value must not widen the
# panel. Field-*name* labels ("Drive:", "CDDB disc ID:") are fixed short captions
# and stay un-wrapped by design.


# A wrapped label's minimum width is its longest *word*, which is irreducible —
# a word cannot be broken. So the invariant under test is specifically that the
# *number* of words does not matter: same vocabulary, ten times the sentence.
_WORDS: str = "confirmed by two sources at offset plus six six seven "


def test_sentence_length_does_not_widen_the_panel(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    panel._offset_value.setText(_WORDS)
    narrow = panel.minimumSizeHint().width()

    panel._offset_value.setText(_WORDS * 10)
    wide = panel.minimumSizeHint().width()

    assert wide == narrow, (
        "a value's length is driving the panel's minimum width "
        f"({narrow} px → {wide} px), which stops the window being resized "
        "narrower and makes the layout overflow onto its neighbours."
    )


def test_a_long_album_title_does_not_widen_the_panel(qapp: QApplication) -> None:
    """The MusicBrainz match line carries arbitrary user data — the worst case."""
    panel = DiscInfoPanel()
    panel._mb_match_value.setText(_WORDS)
    narrow = panel.minimumSizeHint().width()

    panel._mb_match_value.setText(_WORDS * 10)
    assert panel.minimumSizeHint().width() == narrow


def test_every_value_label_wraps(qapp: QApplication) -> None:
    """One helper builds them all, so the rule holds by construction."""
    panel = DiscInfoPanel()
    values = [
        panel._drive_value,
        panel._mb_id_value,
        panel._cddb_id_value,
        panel._catalogue_value,
        panel._mb_match_value,
        panel._accuraterip_value,
        panel._offset_value,
        panel._cache_value,
    ]
    assert all(label.wordWrap() for label in values), (
        "a value label was built without word wrap — see _value_label()"
    )


# --- The MusicBrainz line has to reach an END state ------------------------


def test_picking_a_release_clears_the_pick_one_instruction(qapp: QApplication) -> None:
    """Regression (rig, 2026-08-18, app 0.6.16).

    With four candidates the panel said *"4 matches found — pick one"*. Once the
    user picked one, nothing replaced that text: the panel went on instructing
    them to do a thing they had already done, indefinitely, while the track table
    beside it was full of that release's tags and "Start rip" was enabled. Every
    word was true when written; the sentence was false by the time it was read.
    """
    panel = DiscInfoPanel()
    panel.set_mb_matches(
        [
            _release("aaaa1111-0000-0000-0000-000000000000"),
            _release("d14a7546-815b-43c6-8af6-35cff6cee1d0"),
        ]
    )
    assert "pick one" in panel._mb_match_value.text()

    panel.set_mb_applied("The Police", "Every Breath You Take: The Classics")

    text = panel._mb_match_value.text()
    assert "pick one" not in text, f"still telling the user to choose: {text!r}"
    assert "The Police" in text and "Every Breath You Take" in text, text


def test_the_applied_state_survives_empty_fields(qapp: QApplication) -> None:
    """A release with no artist credit must not render an empty dash sandwich.

    MusicBrainz data is external input; a missing artist or title is a value we
    receive, not an impossible one.
    """
    panel = DiscInfoPanel()
    panel.set_mb_applied("", "")
    text = panel._mb_match_value.text()
    assert "Unknown Artist" in text and "Unknown Title" in text, text


# --- The album's right-click menu (2026-09-27) --------------------------------
#
# "Set cover art from file…" moved to the album it acts on (maintainer decision,
# 2026-09-27). The panel's values are copy-selectable, and their own right-click
# menu (Copy / Select All) is replaced by the album's, which keeps both — so these
# pin the two halves: the album's actions are reachable from a value, from the
# panel around the values, and from the keyboard; and nothing Copy did is lost.


def _album_action(panel: DiscInfoPanel) -> object:
    """A stand-in for a window-owned per-album action, handed to the panel."""
    from PySide6.QtGui import QAction

    action = QAction("Set cover art from &file…", panel)
    panel.set_album_actions([action])
    return action


def _open_popup(qapp: QApplication) -> object:
    """The popup menu Qt has open now, or None. Closed by the caller."""
    for _ in range(3):
        qapp.processEvents()
    return QApplication.activePopupWidget()


def test_right_clicking_a_value_opens_the_album_menu_with_copy(
    qapp: QApplication,
) -> None:
    """The route most right-clicks take: the values cover most of the panel."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QMenu

    panel = DiscInfoPanel()
    action = _album_action(panel)
    panel.show()
    try:
        panel._mb_id_value.customContextMenuRequested.emit(QPoint(2, 2))
        popup = _open_popup(qapp)
        assert isinstance(popup, QMenu), "right-clicking a value opened no menu"
        try:
            items = [a.text() for a in popup.actions() if not a.isSeparator()]
            assert items == ["&Copy", "Select &All", "Set cover art from &file…"]
            # The window's own action, not a copy of it.
            assert popup.actions()[-1] is action
        finally:
            popup.close()
    finally:
        panel.close()


def test_right_clicking_around_the_values_opens_the_album_menu(
    qapp: QApplication,
) -> None:
    """A row caption is not selectable, so its right-click reaches the panel;
    there is no value to copy there, so the menu holds only the album's actions."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QMenu

    panel = DiscInfoPanel()
    action = _album_action(panel)
    panel.show()
    try:
        panel.customContextMenuRequested.emit(QPoint(1, 1))
        popup = _open_popup(qapp)
        assert isinstance(popup, QMenu), "right-clicking the panel opened no menu"
        try:
            assert popup.actions() == [action]
        finally:
            popup.close()
    finally:
        panel.close()


def test_the_album_menu_is_reachable_from_the_keyboard(qapp: QApplication) -> None:
    """The Menu key (or Shift+F10) on a focused value is the keyboard's only way
    into the album's actions: the values are the panel's only tab stops."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QContextMenuEvent
    from PySide6.QtWidgets import QMenu

    panel = DiscInfoPanel()
    action = _album_action(panel)
    panel.show()
    try:
        label = panel._mb_match_value
        event = QContextMenuEvent(
            QContextMenuEvent.Reason.Keyboard,
            QPoint(3, 3),
            label.mapToGlobal(QPoint(3, 3)),
        )
        QApplication.sendEvent(label, event)
        popup = _open_popup(qapp)
        assert isinstance(popup, QMenu), "the Menu key on a value opened no menu"
        try:
            assert action in popup.actions()
        finally:
            popup.close()
    finally:
        panel.close()


def test_every_value_label_offers_the_album_menu(qapp: QApplication) -> None:
    """Swept, not listed: every selectable label on the panel wires the menu,
    so a value row added later cannot keep Qt's menu and lose the album's."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel

    panel = DiscInfoPanel()
    selectable = [
        label
        for label in panel.findChildren(QLabel)
        if label.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse
    ]
    assert len(selectable) >= 7, f"only {len(selectable)} value labels found"
    custom = Qt.ContextMenuPolicy.CustomContextMenu
    assert all(label.contextMenuPolicy() == custom for label in selectable)
    assert panel.contextMenuPolicy() == custom


def test_copy_takes_the_whole_value_when_nothing_is_selected(
    qapp: QApplication,
) -> None:
    """The label's own Copy was greyed until you had dragged across the text;
    this one copies the whole disc ID in one click, and a selection when there
    is one."""
    panel = DiscInfoPanel()
    panel.set_disc_info(DiscInfo(musicbrainz_disc_id="abc-DEF_123.", cddb_disc_id=""))
    menu = panel.album_menu(panel._mb_id_value)
    try:
        copy = next(a for a in menu.actions() if a.text() == "&Copy")
        assert copy.isEnabled()
        copy.trigger()
        assert QApplication.clipboard().text() == "abc-DEF_123."

        panel._mb_id_value.setSelection(0, 3)
        copy.trigger()
        assert QApplication.clipboard().text() == "abc"
    finally:
        menu.deleteLater()


def test_copy_and_select_all_are_greyed_on_the_placeholder(
    qapp: QApplication,
) -> None:
    """A field with no data yet shows a dash; copying that is never the intent."""
    panel = DiscInfoPanel()
    menu = panel.album_menu(panel._cddb_id_value)
    try:
        by_text = {a.text(): a for a in menu.actions()}
        assert not by_text["&Copy"].isEnabled()
        assert not by_text["Select &All"].isEnabled()
    finally:
        menu.deleteLater()


def test_select_all_selects_every_character_including_an_emoji(
    qapp: QApplication,
) -> None:
    """Qt counts UTF-16 units and Python counts code points; an album title with
    an emoji would otherwise lose its last character from the selection."""
    panel = DiscInfoPanel()
    panel.set_mb_applied("Artist", "Title 🎵 End")
    label = panel._mb_match_value
    menu = panel.album_menu(label)
    try:
        next(a for a in menu.actions() if a.text() == "Select &All").trigger()
        assert label.selectedText() == label.text(), label.selectedText()
    finally:
        menu.deleteLater()


def test_an_empty_album_menu_is_not_shown_and_not_left_behind(
    qapp: QApplication,
) -> None:
    """Before the window hands over its actions, a background right-click has
    nothing to offer. Qt does not show an empty popup — so the menu never
    closes, and ``WA_DeleteOnClose`` would never free it: one leaked QMenu per
    right-click. Both halves are asserted, because the first holds without the
    guard (measured: the revert probe called the first-only version VACUOUS)."""
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtWidgets import QMenu

    panel = DiscInfoPanel()
    panel.show()
    try:
        before = len(panel.findChildren(QMenu))
        panel.customContextMenuRequested.emit(QPoint(1, 1))
        assert _open_popup(qapp) is None
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert len(panel.findChildren(QMenu)) == before, "the empty menu leaked"
    finally:
        panel.close()


# --- The disc's catalogue number (TASKS R176) ----------------------------------
#
# A row of Disc details that is there only while the disc in the drive has one.
# Every case goes through the real `-I` reader, so a line the reader refuses can
# not be turned into a number by a stand-in that skips it.


def _info_with(mcn_line: str) -> DiscInfo:
    """What the ripper's disc check says, with this ``Disc MCN:`` line in it."""
    from platterpus.parsers.cyanrip_info import parse_cyanrip_info

    return parse_cyanrip_info(
        "cyanrip 0.9.4-rc1+platterpus.42 (platterpus-fork-g1cac8a8)\n"
        "System device:  /dev/sr0\n"
        "Disc tracks:    14\n"
        "DiscID:         xA2hjkk0Jl0gKKtIdYuTje4JTXY-\n"
        "CDDB ID:        c50a780f\n"
        f"{mcn_line}"
        "Total time:     58:06:33\n"
    )


def test_a_disc_with_a_catalogue_number_shows_it_in_plain_words(
    qapp: QApplication,
) -> None:
    panel = DiscInfoPanel()
    panel.set_disc_info(_info_with("Disc MCN:       0724352190201\n"))
    assert panel._catalogue_value.text() == (
        "0724352190201 (stored on the disc, usually the case's barcode)"
    )
    # Folded with the rest until Disc details is opened, and folded again.
    assert panel._catalogue_value.isHidden()
    panel.set_details_expanded(True)
    assert not panel._catalogue_value.isHidden()
    panel.set_details_expanded(False)
    assert panel._catalogue_value.isHidden()


@pytest.mark.parametrize(
    "mcn_line",
    [
        "Disc MCN:       none (libcdio returned none)\n",
        "Disc MCN:       unknown (the driver does not report reading MCN)\n",
        "Disc MCN:       0000000000000\n",
        "Disc MCN:       07243521902\n",
        "",
    ],
)
def test_a_disc_without_one_has_no_such_row(qapp: QApplication, mcn_line: str) -> None:
    """Not a dash and not the ripper's reason: no row at all."""
    panel = DiscInfoPanel()
    panel.set_details_expanded(True)
    panel.set_disc_info(_info_with(mcn_line))
    assert not panel._cddb_id_value.isHidden(), "floor: Disc details is open"
    assert panel._catalogue_value.isHidden()
    assert panel._catalogue_value.text() == "—"
    # Closing and opening the rows again must not bring the empty one back.
    panel.set_details_expanded(False)
    panel.set_details_expanded(True)
    assert panel._catalogue_value.isHidden()


def test_the_number_goes_with_the_disc_it_was_read_from(qapp: QApplication) -> None:
    """Every way a disc's facts are cleared takes the number too: a number left
    beside the next disc is a wrong fact about that disc."""
    for clear in (
        DiscInfoPanel.clear_disc_state,
        DiscInfoPanel.set_disc_info_loading,
        lambda p: p.set_disc_info_retrying("trying again"),
        lambda p: p.set_disc_info_error("no disc"),
        lambda p: p.set_drive("/dev/sr1"),
        lambda p: p.set_disc_info(_info_with("")),
    ):
        panel = DiscInfoPanel()
        panel.set_details_expanded(True)
        panel.set_disc_info(_info_with("Disc MCN:       0724352190201\n"))
        assert not panel._catalogue_value.isHidden(), "floor: the row was showing"
        clear(panel)
        assert panel._catalogue_value.isHidden()
        assert panel._catalogue_value.text() == "—"
