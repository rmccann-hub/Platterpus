"""The positions a rip was unsure of, listed and playable (TASKS R205).

Reports here are built by hand in the shape ``rip_report`` writes
(``disc.error_positions``, ``tracks[]``, ``read_speed.retried_tracks``); the
audio for the play test is synthetic noise in a tmp dir (Critical rule #8).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus.unsure_positions import (
    EXCERPT_LEAD_SECONDS,
    load_report,
    positions_from_report,
)


def _report(*, replaced: bool = False) -> dict[str, object]:
    return {
        "tracks": [
            {"number": 1, "filename": "/x/01 - A.flac", "start_sector": 0, "end_sector": 999},
            {"number": 2, "filename": "/x/02 - B.flac", "start_sector": 1000, "end_sector": 2999},
            {"number": 3, "filename": "/x/03 - C.flac", "start_sector": 3000, "end_sector": 3999},
        ],
        "disc": {
            "error_positions": {
                "tracks": [
                    {"number": 1, "state": "read", "positions": [],
                     "error_positions_dropped": 0, "error_positions_not_kept": 0},
                    {"number": 2, "state": "read",
                     "positions": [{"lsn": 1150, "kind": "read_error"},
                                   {"lsn": 0, "kind": "skip"}],
                     "error_positions_dropped": 3, "error_positions_not_kept": 1},
                    {"number": 3, "state": "not_present", "positions": None},
                ]
            }
        },
        "read_speed": {"retried_tracks": [{"track": 2, "replaced": replaced}]},
    }  # fmt: skip


def test_a_sector_becomes_a_time_in_its_track() -> None:
    listing = positions_from_report(_report())
    first = listing.positions[0]
    assert (first.track, first.file, first.lsn) == (2, "02 - B.flac", 1150)
    assert first.seconds == 2.0 and first.time_text == "0:02.00"
    assert first.kind_text == "read error"
    assert first.excerpt_window() == (2.0 - EXCERPT_LEAD_SECONDS, 5.0)


def test_a_position_outside_its_track_is_listed_and_not_playable() -> None:
    skip = positions_from_report(_report()).positions[1]
    assert skip.seconds is None and skip.time_text == "outside the track"
    assert skip.excerpt_window() is None


def test_not_recorded_is_not_none_and_drops_are_counted() -> None:
    listing = positions_from_report(_report())
    assert listing.tracks_not_recorded == (3,)
    assert listing.not_kept == 4
    summary = listing.summary()
    assert summary.startswith("ⓘ 2 position(s)")
    assert "4 more" in summary and "track(s) 3" in summary


def test_a_replaced_track_says_its_kept_read_is_another() -> None:
    assert positions_from_report(_report()).positions[0].note == ""
    note = positions_from_report(_report(replaced=True)).positions[0].note
    assert "re-read" in note


def test_a_report_without_positions_says_so_never_none() -> None:
    listing = positions_from_report({"disc": {}})
    assert listing.problem and listing.summary().startswith("⚠")
    assert positions_from_report([1, 2]).problem


def test_load_report_reads_a_file_and_refuses_a_bad_one(tmp_path: Path) -> None:
    good = tmp_path / "A.platterpus.json"
    good.write_text(json.dumps(_report()), encoding="utf-8")
    assert len(load_report(good).positions) == 2
    bad = tmp_path / "B.platterpus.json"
    bad.write_text("{not json", encoding="utf-8")
    assert "could not be read" in load_report(bad).problem
    assert "could not be read" in load_report(tmp_path / "missing.json").problem


@given(st.recursive(st.none() | st.booleans() | st.integers() | st.text(max_size=8),
                    lambda inner: st.lists(inner, max_size=4)
                    | st.dictionaries(st.text(max_size=8), inner, max_size=4),
                    max_leaves=30))  # fmt: skip
def test_positions_from_report_never_raises(report: object) -> None:
    positions_from_report(report)


@given(st.dictionaries(st.sampled_from(["lsn", "kind"]), st.integers() | st.text()))
def test_a_mangled_position_never_raises(entry: dict[str, object]) -> None:
    report = _report()
    report["disc"]["error_positions"]["tracks"][1]["positions"] = [entry]  # type: ignore[index]  # a hand-built dict
    positions_from_report(report)


# --- The dialog ------------------------------------------------------------


@pytest.fixture
def dialog_for(qapp, monkeypatch: pytest.MonkeyPatch):
    from platterpus.ui import unsure_positions_dialog as module

    made: list[module.UnsurePositionsDialog] = []

    def build(report: Path | None) -> module.UnsurePositionsDialog:
        dialog = module.UnsurePositionsDialog(report)
        made.append(dialog)
        return dialog

    yield build
    for dialog in made:
        for thread in dialog._threads:
            thread.join(timeout=10)
        dialog.close()
        dialog.deleteLater()
    qapp.processEvents()


def _settle(qapp, dialog) -> None:
    for thread in dialog._threads:
        thread.join(timeout=30)
    qapp.processEvents()


def test_the_dialog_lists_the_positions_off_the_gui_thread(
    qapp, dialog_for, tmp_path: Path
) -> None:
    report = tmp_path / "Album.platterpus.json"
    report.write_text(json.dumps(_report()), encoding="utf-8")
    dialog = dialog_for(report)
    assert dialog._threads, "the report was not read on a thread of its own"
    _settle(qapp, dialog)
    assert dialog._table.rowCount() == 2
    assert dialog._table.item(0, 1).text() == "0:02.00"
    assert dialog._table.item(1, 1).text() == "outside the track"
    assert dialog._summary.textFormat().name == "PlainText"
    assert dialog._play_button.isEnabled()  # row 0, inside its track
    dialog._table.selectRow(1)
    assert not dialog._play_button.isEnabled()  # outside: nothing to play


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_play_cuts_the_excerpt_and_hands_it_to_the_desktop(
    qapp, dialog_for, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from platterpus.ui import unsure_positions_dialog as module

    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "anoisesrc=d=20:c=pink:r=44100:a=0.3:seed=3", "-ac", "2",
         "-sample_fmt", "s16", str(tmp_path / "02 - B.flac")],
        check=True,
    )  # fmt: skip
    report = tmp_path / "Album.platterpus.json"
    report.write_text(json.dumps(_report()), encoding="utf-8")
    monkeypatch.setattr(module, "EXCERPT_DIR", tmp_path / "excerpts")
    opened: list[Path] = []
    monkeypatch.setattr(
        module, "open_path_externally", lambda path, **_k: opened.append(path) or True
    )
    dialog = dialog_for(report)
    _settle(qapp, dialog)

    dialog.play_selected()
    _settle(qapp, dialog)

    assert len(opened) == 1 and opened[0].suffix == ".wav"
    seconds = float(
        subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(opened[0])],
            capture_output=True, text=True, check=True,
        ).stdout
    )  # fmt: skip
    assert 4.9 < seconds < 5.1
    assert "Playing" in dialog._status.text()


# --- The window's consistency with the rest (screen audit, TASKS R264) ------


def test_every_header_but_the_last_is_shown_whole(qapp, dialog_for) -> None:
    """A header is never cut off: "What was reported" read "Vhat was reportec".

    Measured on screen, at the width the window opens at, with no report: the
    case the audit photographed, where only the headers set the widths.
    """
    from platterpus.ui.unsure_positions_dialog import _COLUMNS

    dialog = dialog_for(None)
    dialog.show()
    qapp.processEvents()
    header = dialog._table.horizontalHeader()
    for column in range(len(_COLUMNS) - 1):
        needed = header.sectionSizeFromContents(column).width()
        assert header.sectionSize(column) >= needed, (
            f"{_COLUMNS[column]!r} is {header.sectionSize(column)} px wide; its "
            f"header needs {needed}"
        )


def test_the_note_explains_an_empty_list_before_a_report_is_chosen(
    dialog_for,
) -> None:
    """The empty table is the case the note is for, so it is there from the start."""
    from platterpus.error_positions import NOTE
    from platterpus.ui.unsure_positions_dialog import note_text

    dialog = dialog_for(None)
    assert dialog._note.text() == note_text(NOTE)
    assert "not that the audio was verified" in dialog._note.text()


def test_it_closes_with_qts_standard_close_and_with_esc(qapp, dialog_for) -> None:
    """The house pattern: a QDialogButtonBox Close, and Esc reaches it."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialogButtonBox, QPushButton

    dialog = dialog_for(None)
    boxes = dialog.findChildren(QDialogButtonBox)
    assert len(boxes) == 1
    assert boxes[0].button(QDialogButtonBox.StandardButton.Close) is not None
    # No hand-made Close beside it.
    standard = boxes[0].button(QDialogButtonBox.StandardButton.Close)
    plain = [
        b
        for b in dialog.findChildren(QPushButton)
        if b.text().replace("&", "") == "Close" and b is not standard
    ]
    assert plain == []
    dialog.show()
    qapp.processEvents()
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert not dialog.isVisible()
