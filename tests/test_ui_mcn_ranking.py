"""The release picker ranked by the disc's MCN (TASKS R208): the dialog and the window.

What is asserted is the order the user sees, the words beside the match, and
that nothing is chosen for them: the picker still opens and waits.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication, QDialog, QLabel
from test_hold_for_user import _activate
from test_ui_main_window import _make_window

from platterpus.adapters.musicbrainz_client import ReleaseSummary
from platterpus.disc_mcn import read_value
from platterpus.parsers.cd_info import DiscInfo
from platterpus.ui.release_picker import _COLUMNS, MCN_MATCH_NOTE, ReleasePickerDialog

_DISC = "pNtImOkdBm9RMBIalzx0w9cfsYY-"
_MCN = read_value("0724384260927")
_RELEASES = [
    ReleaseSummary(
        mbid="aaaaaaaa-0000-0000-0000-000000000001",
        title="Reissue",
        artist_credit="A",
        barcode="5099902987620",
    ),
    ReleaseSummary(
        mbid="aaaaaaaa-0000-0000-0000-000000000002",
        title="Original",
        artist_credit="A",
        barcode="724384260927",
    ),
]
_BARCODE_COL = [i for i, (_, attr) in enumerate(_COLUMNS) if attr == "barcode"][0]


def test_the_matching_release_is_listed_first_and_marked(qapp: QApplication) -> None:
    dialog = ReleasePickerDialog(_RELEASES, disc_mcn=_MCN)
    assert dialog._table.item(0, 0).text() == "Original"
    barcode = dialog._table.item(0, _BARCODE_COL).text()
    assert barcode == f"724384260927 {MCN_MATCH_NOTE}"
    assert "✓" in barcode and "MCN" in barcode  # a mark and words
    assert dialog._table.item(1, _BARCODE_COL).text() == "5099902987620"
    note = dialog.findChild(QLabel, "mcnRanking")
    assert note is not None
    assert note.textFormat() == Qt.TextFormat.PlainText
    assert "0724384260927" in note.text()
    assert "check the release before you pick it" in note.text()
    # The order the user sees is the order `selected_mbid` reads.
    assert dialog.selected_mbid() == _RELEASES[1].mbid


def test_without_an_mcn_the_order_is_musicbrainzs_and_nothing_is_said(
    qapp: QApplication,
) -> None:
    dialog = ReleasePickerDialog(_RELEASES)
    assert dialog._table.item(0, 0).text() == "Reissue"
    assert dialog.findChild(QLabel, "mcnRanking") is None
    assert MCN_MATCH_NOTE not in dialog._table.item(1, _BARCODE_COL).text()


@pytest.fixture()
def make_window(qapp: QApplication) -> Iterator[Callable[..., Any]]:
    """A real MainWindow, its threads stopped and its dialogs closed afterwards."""
    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        window = _make_window(qapp, **kwargs)
        created.append(window)
        return window

    yield factory
    for window in created:
        for child in window.findChildren(QDialog):
            child.close()
        window.hide()
        stop_window_threads(window)
        window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture()
def pickers(monkeypatch: pytest.MonkeyPatch) -> list[ReleasePickerDialog]:
    """Every picker that opened, cancelled at once: nothing is picked for the user."""
    opened: list[ReleasePickerDialog] = []

    def _exec(self: ReleasePickerDialog) -> int:
        opened.append(self)
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(ReleasePickerDialog, "exec", _exec)
    return opened


def _window_on_disc(make_window: Callable[..., Any], disc_id: str) -> Any:
    window = make_window()
    _activate(window)
    window._remember_disc_facts(
        DiscInfo(musicbrainz_disc_id=disc_id, num_tracks=10, disc_mcn=_MCN)
    )
    window._current_disc_id = _DISC
    return window


def test_the_window_ranks_its_picker_by_the_probes_mcn(
    make_window: Callable[..., Any], pickers: list[ReleasePickerDialog]
) -> None:
    window = _window_on_disc(make_window, _DISC)
    window._on_mb_releases(_DISC, list(_RELEASES))

    assert len(pickers) == 1, "the picker must still open: the MCN never picks"
    assert pickers[0]._releases[0].title == "Original"
    assert window._current_release_id == ""  # nothing chosen for the user


def test_another_discs_mcn_does_not_rank_the_picker(
    make_window: Callable[..., Any], pickers: list[ReleasePickerDialog]
) -> None:
    window = _window_on_disc(make_window, "some-other-disc-id")
    window._on_mb_releases(_DISC, list(_RELEASES))

    assert pickers[0]._releases[0].title == "Reissue"
    assert pickers[0].findChild(QLabel, "mcnRanking") is None
