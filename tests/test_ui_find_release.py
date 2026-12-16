"""Rip → Find the release by hand… (TASKS R207, the owner's word of 2026-12-05).

The search window (``ui/find_release_dialog.py``) on a real worker thread with a
fake MusicBrainz client, and the window's half (``ui/main_window_find_release.py``)
on a real ``MainWindow``. What is asserted is what lands: the cells of the
candidate list and the fit they say, the release in the track table, and the
report's ``disc.release_found_by``; not that a search was requested.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox
from test_ui_main_window import _FakeMb, _FakeThread, _make_window

from platterpus.adapters.musicbrainz_client import (
    MusicBrainzQueryError,
    ReleaseDetail,
    ReleaseSummary,
    TrackSummary,
)
from platterpus.parsers.cd_info import DiscInfo
from platterpus.release_query import Barcode, TextSearch
from platterpus.submit_url_toc import toc_from_submit_url
from platterpus.ui import find_release_dialog
from platterpus.ui.find_release_dialog import (
    FIT_COLUMN,
    FOUND_BY_LINK,
    FOUND_BY_TEXT,
    ChosenRelease,
    FindReleaseDialog,
)
from platterpus.ui.main_window_find_release import FOUND_BY_DISC_ID, FOUND_BY_NONE

_DISC_ID = "disc-in-the-drive"
#: Three tracks of 200 s, 180 s and 240 s (sectors of 1/75 s from 150).
_URL = (
    "https://musicbrainz.org/cdtoc/attach?toc=1+3+46650+150+15150+28650"
    f"&tracks=3&id={_DISC_ID}"
)
_TOC = toc_from_submit_url(_URL)
_GOOD = "11111111-1111-4111-8111-111111111111"
_OFF = "22222222-2222-4222-8222-222222222222"


def _summary(mbid: str, title: str, tracks: int = 3) -> ReleaseSummary:
    return ReleaseSummary(
        mbid=mbid, title=title, artist_credit="Artist", track_count=tracks
    )


def _detail(mbid: str, *lengths: int) -> ReleaseDetail:
    return ReleaseDetail(
        summary=_summary(mbid, f"Album {mbid[:2]}", len(lengths)),
        tracks=tuple(
            TrackSummary(number=n, title=f"Song {n}", length_ms=ms)
            for n, ms in enumerate(lengths, start=1)
        ),
    )


_DETAILS = {
    _GOOD: _detail(_GOOD, 200_500, 180_000, 239_500),  # fits
    _OFF: _detail(_OFF, 200_000, 180_000, 200_000),  # track 3 is 40 s short
}


class _SearchMb(_FakeMb):
    """A MusicBrainz client that answers a search, a barcode and a fetch."""

    def __init__(self) -> None:
        super().__init__()
        self.searches: list[tuple[str, str]] = []
        self.barcodes: list[tuple[str, ...]] = []
        self.fetched: list[tuple[str, str, int | None]] = []
        self.found: list[ReleaseSummary] = [
            _summary(_GOOD, "Good pressing"),
            _summary(_OFF, "Other pressing"),
        ]
        #: Set to hold one release's fetch until released.
        self.hold: dict[str, threading.Event] = {}
        self.fail_search: bool = False

    def search_releases(
        self, *, artist: str, title: str, limit: int
    ) -> list[ReleaseSummary]:
        self.searches.append((artist, title))
        if self.fail_search:
            raise MusicBrainzQueryError("MB release search failed: <503> busy")
        return list(self.found)

    def releases_by_barcode(
        self, barcodes: tuple[str, ...], *, limit: int
    ) -> list[ReleaseSummary]:
        self.barcodes.append(barcodes)
        return list(self.found[:1])

    def release_by_mbid(
        self, mbid: str, *, disc_id: str = "", disc_track_count: int | None = None
    ) -> ReleaseDetail:
        event = self.hold.get(mbid)
        if event is not None:
            event.wait(5)
        self.fetched.append((mbid, disc_id, disc_track_count))
        return _DETAILS[mbid]


def _pump_until(qapp: QApplication, condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 8.0
    while not condition() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    assert condition(), "timed out waiting"


@pytest.fixture()
def dialogs(qapp: QApplication) -> Iterator[list[FindReleaseDialog]]:
    made: list[FindReleaseDialog] = []
    yield made
    for dialog in made:
        dialog.reject()  # stops its thread, as every way out does
        dialog.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _dialog(made: list[FindReleaseDialog], mb: _SearchMb) -> FindReleaseDialog:
    dialog = FindReleaseDialog(mb, disc_id=_DISC_ID, disc_track_count=3, disc_toc=_TOC)
    made.append(dialog)
    return dialog


def _status(dialog: FindReleaseDialog) -> QLabel:
    label = dialog.findChild(QLabel, "findReleaseStatus")
    assert label is not None
    return label


def _fit_cell(dialog: FindReleaseDialog, row: int) -> str:
    item = dialog._table.item(row, FIT_COLUMN)
    return item.text() if item is not None else ""


# --- The search window ----------------------------------------------------------


def test_a_refused_input_is_said_and_nothing_is_sent(
    qapp: QApplication, dialogs: list[FindReleaseDialog]
) -> None:
    mb = _SearchMb()
    dialog = _dialog(dialogs, mb)
    dialog.set_mode(2)
    dialog._barcode_edit.setText("724384260928")  # wrong check digit
    dialog._on_search()
    for _ in range(20):
        qapp.processEvents()
    status = _status(dialog)
    assert status.textFormat() == Qt.TextFormat.PlainText
    assert status.text().startswith("⚠") and "need 7" in status.text()
    assert mb.barcodes == [] and mb.searches == []


def test_a_search_lists_candidates_and_says_how_each_fits_the_disc(
    qapp: QApplication, dialogs: list[FindReleaseDialog]
) -> None:
    mb = _SearchMb()
    dialog = _dialog(dialogs, mb)
    dialog._artist_edit.setText("Artist")
    dialog._on_search()
    _pump_until(qapp, lambda: len(mb.fetched) == 2 and _GOOD in dialog._details)
    _pump_until(qapp, lambda: _OFF in dialog._details)

    assert mb.searches == [("Artist", "")]
    # Each fetch was for THIS disc, so a multi-disc set resolves its medium.
    assert {(d, c) for _, d, c in mb.fetched} == {(_DISC_ID, 3)}
    assert dialog._table.item(0, 0).text() == "Good pressing"
    assert _fit_cell(dialog, 0).startswith("✓ fits")
    assert _fit_cell(dialog, 1).startswith("⚠") and "track 3" in _fit_cell(dialog, 1)
    dialog._table.selectRow(1)
    fit_line = dialog.findChild(QLabel, "findReleaseFit")
    assert fit_line is not None
    assert fit_line.textFormat() == Qt.TextFormat.PlainText
    assert "Does not fit: track 3 is 0:40 shorter on MusicBrainz" in fit_line.text()


def test_a_release_whose_count_differs_is_marked_before_any_fetch(
    qapp: QApplication, dialogs: list[FindReleaseDialog]
) -> None:
    mb = _SearchMb()
    mb.found = [_summary(_GOOD, "Good"), _summary(_OFF, "Bonus edition", tracks=5)]
    dialog = _dialog(dialogs, mb)
    dialog._album_edit.setText("Album")
    dialog._on_search()
    _pump_until(qapp, lambda: dialog._table.rowCount() == 2)
    assert "the disc has 3" in _fit_cell(dialog, 1)
    _pump_until(qapp, lambda: _GOOD in dialog._details)
    for _ in range(30):
        qapp.processEvents()
        time.sleep(0.002)
    # Known not to fit by its count, so not fetched until someone selects it.
    assert [m for m, _, _ in mb.fetched] == [_GOOD]


def test_a_pasted_link_fetches_that_one_release(
    qapp: QApplication, dialogs: list[FindReleaseDialog]
) -> None:
    mb = _SearchMb()
    dialog = _dialog(dialogs, mb)
    dialog.set_mode(1)
    dialog._link_edit.setText(f"https://musicbrainz.org/release/{_GOOD}")
    dialog._on_search()
    _pump_until(qapp, lambda: _GOOD in dialog._details)
    assert mb.searches == [] and [m for m, _, _ in mb.fetched] == [_GOOD]
    assert dialog._table.rowCount() == 1
    dialog._on_use()
    chosen = dialog.chosen()
    assert isinstance(chosen, ChosenRelease)
    assert chosen.found_by == FOUND_BY_LINK and chosen.detail.summary.mbid == _GOOD


def test_a_barcode_searches_both_of_its_forms(
    qapp: QApplication, dialogs: list[FindReleaseDialog]
) -> None:
    mb = _SearchMb()
    dialog = _dialog(dialogs, mb)
    dialog.set_mode(2)
    dialog._barcode_edit.setText("7 24384 26092 7")
    dialog._on_search()
    _pump_until(qapp, lambda: dialog._table.rowCount() == 1)
    assert mb.barcodes == [("724384260927", "0724384260927")]


def test_a_failed_search_shows_musicbrainzs_own_words(
    qapp: QApplication, dialogs: list[FindReleaseDialog]
) -> None:
    mb = _SearchMb()
    mb.fail_search = True
    dialog = _dialog(dialogs, mb)
    dialog._artist_edit.setText("Artist")
    dialog._on_search()
    _pump_until(qapp, lambda: "did not complete" in _status(dialog).text())
    assert "<503> busy" in _status(dialog).text()  # shown as written


def test_a_fitting_release_is_used_without_a_question(
    qapp: QApplication,
    dialogs: list[FindReleaseDialog],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(
        find_release_dialog.message_boxes,
        "question",
        lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.No,
    )
    mb = _SearchMb()
    dialog = _dialog(dialogs, mb)
    dialog._artist_edit.setText("Artist")
    dialog._on_search()
    _pump_until(qapp, lambda: _GOOD in dialog._details)
    dialog._table.selectRow(0)
    dialog._on_use()
    chosen = dialog.chosen()
    assert chosen is not None and chosen.found_by == FOUND_BY_TEXT
    assert chosen.fit.state == "fits" and asked == []
    assert dialog.result() == int(QDialog.DialogCode.Accepted)


@pytest.mark.parametrize("answer", ["no", "yes"])
def test_a_release_that_does_not_fit_is_asked_about_before_it_is_used(
    qapp: QApplication,
    dialogs: list[FindReleaseDialog],
    monkeypatch: pytest.MonkeyPatch,
    answer: str,
) -> None:
    asked: list[str] = []
    button = (
        QMessageBox.StandardButton.Yes
        if answer == "yes"
        else QMessageBox.StandardButton.No
    )

    def _question(*args: Any, **_k: Any) -> QMessageBox.StandardButton:
        asked.append(args[2])
        assert args[4] == QMessageBox.StandardButton.No  # the default is No
        return button

    monkeypatch.setattr(find_release_dialog.message_boxes, "question", _question)
    mb = _SearchMb()
    dialog = _dialog(dialogs, mb)
    dialog._artist_edit.setText("Artist")
    dialog._on_search()
    _pump_until(qapp, lambda: _OFF in dialog._details)
    dialog._table.selectRow(1)
    dialog._on_use()
    assert len(asked) == 1 and "track 3 is 0:40 shorter" in asked[0]
    chosen = dialog.chosen()
    if answer == "no":
        assert chosen is None
        assert dialog.result() != int(QDialog.DialogCode.Accepted)
    else:
        assert chosen is not None and chosen.fit.needs_warning


def test_choosing_before_the_track_list_arrives_waits_for_it_then_checks_it(
    qapp: QApplication,
    dialogs: list[FindReleaseDialog],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(
        find_release_dialog.message_boxes,
        "question",
        lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.No,
    )
    mb = _SearchMb()
    held = threading.Event()
    mb.hold[_GOOD] = held
    dialog = _dialog(dialogs, mb)
    dialog._artist_edit.setText("Artist")
    dialog._on_search()
    _pump_until(qapp, lambda: dialog._table.rowCount() == 2)
    dialog._table.selectRow(1)  # the one that does not fit, still unfetched
    dialog._on_use()
    assert dialog.chosen() is None and not dialog._use_button.isEnabled()
    assert "Fetching this release's track list" in _status(dialog).text()
    held.set()
    _pump_until(qapp, lambda: bool(asked))  # checked once it came, then asked
    assert "Does not fit: track 3" in asked[0]
    assert dialog.chosen() is None


def test_a_late_result_from_an_older_search_is_dropped(
    qapp: QApplication, dialogs: list[FindReleaseDialog]
) -> None:
    dialog = _dialog(dialogs, _SearchMb())
    dialog._generation = 2
    dialog._on_candidates(1, [_summary(_GOOD, "Old")])
    assert dialog._table.rowCount() == 0


def test_every_way_out_stops_the_search_thread(
    qapp: QApplication, dialogs: list[FindReleaseDialog]
) -> None:
    dialog = _dialog(dialogs, _SearchMb())
    assert dialog._search_thread is None  # no search, no thread
    dialog._artist_edit.setText("Artist")
    dialog._on_search()
    thread = dialog._search_thread
    assert thread is not None and thread.isRunning()
    dialog.reject()
    assert dialog._search_thread is None and dialog._search_worker is None
    assert thread.isFinished()


def test_the_worker_starts_nothing_after_cancel(qapp: QApplication) -> None:
    """The flag-only cancel's promise (`_FLAG_ONLY_CANCELS`): no request after it."""
    from platterpus.workers.mb_search_worker import ReleaseSearchWorker

    mb = _SearchMb()
    worker = ReleaseSearchWorker(mb, _DISC_ID, 3)
    worker.cancel()
    worker.run_search(1, TextSearch(artist="A", title=""))
    worker.run_search(2, Barcode("12345670", "EAN-8", ("12345670",)))
    worker._fetch_next()
    assert mb.searches == [] and mb.barcodes == [] and mb.fetched == []


# --- The window's half --------------------------------------------------------------


@pytest.fixture()
def make_window(qapp: QApplication) -> Iterator[Callable[..., Any]]:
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


def _window_with_a_disc(make_window: Callable[..., Any]) -> Any:
    window = make_window(mb_client=_SearchMb())
    window._remember_disc_facts(
        DiscInfo(
            musicbrainz_disc_id=_DISC_ID, musicbrainz_submit_url=_URL, num_tracks=3
        )
    )
    window._current_disc_id = _DISC_ID
    window._current_num_tracks = 3
    window._track_table.set_placeholder_tracks(3)
    return window


def _chosen(mbid: str = _GOOD, found_by: str = FOUND_BY_TEXT) -> ChosenRelease:
    from platterpus.release_fit import fit_of

    detail = _DETAILS[mbid]
    fit = fit_of(detail.summary, detail.tracks, _TOC.track_lengths_ms(), 3)  # type: ignore[union-attr]  # _TOC is read from a fixed URL
    return ChosenRelease(detail=detail, found_by=found_by, fit=fit)


def test_a_release_found_by_hand_is_loaded_as_a_disc_id_match_is(
    make_window: Callable[..., Any],
) -> None:
    window = _window_with_a_disc(make_window)
    window._rip_controls.set_unknown_mode(True)  # the offer was accepted earlier
    window._use_release_found_by_hand(_chosen(), _DISC_ID)

    assert window._current_release_id == _GOOD
    assert [t.title for t in window._track_table.tracks()] == [
        "Song 1",
        "Song 2",
        "Song 3",
    ]
    assert window._track_table.album_metadata().title == "Album 11"
    assert not window._rip_controls.is_unknown_mode()
    assert window._mb_release_chosen_for == _DISC_ID
    assert "found by hand" in window._disc_info_panel._mb_match_value.text()


def test_a_release_that_does_not_fit_keeps_its_warning_on_the_panel(
    make_window: Callable[..., Any],
) -> None:
    window = _window_with_a_disc(make_window)
    window._use_release_found_by_hand(_chosen(_OFF), _DISC_ID)
    text = window._disc_info_panel._mb_match_value.text()
    assert "found by hand" in text and "⚠" in text


def test_a_release_for_a_disc_that_left_is_not_loaded(
    make_window: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[str] = []
    monkeypatch.setattr(
        "platterpus.ui.main_window_find_release.message_boxes.information",
        lambda *a, **k: told.append(a[2]),
    )
    window = _window_with_a_disc(make_window)
    window._current_disc_id = "another-disc"
    window._use_release_found_by_hand(_chosen(), _DISC_ID)
    assert window._current_release_id == ""
    assert told and "changed" in told[0]


def test_a_late_disc_id_answer_does_not_replace_the_hand_pick(
    make_window: Callable[..., Any],
) -> None:
    window = _window_with_a_disc(make_window)
    window._use_release_found_by_hand(_chosen(), _DISC_ID)
    window._on_mb_release_detail(_DISC_ID, _DETAILS[_OFF])  # a fetch in flight
    assert window._current_release_id == _GOOD
    # Another disc's answer is not this rule's business: the stale guard's.
    window._current_release_id = ""
    window._on_mb_release_detail(_DISC_ID, _DETAILS[_OFF])
    assert window._current_release_id == _OFF


def test_how_the_release_was_found_is_read_for_the_report(
    make_window: Callable[..., Any],
) -> None:
    window = _window_with_a_disc(make_window)
    assert window._release_found_by_now(True, "") == FOUND_BY_NONE
    window._use_release_found_by_hand(_chosen(found_by=FOUND_BY_LINK), _DISC_ID)
    assert window._release_found_by_now(False, _GOOD) == FOUND_BY_LINK
    assert window._release_found_by_now(True, _GOOD) == FOUND_BY_NONE
    assert window._release_found_by_now(False, _OFF) == FOUND_BY_DISC_ID
    window._current_disc_id = "another-disc"
    assert window._release_found_by_now(False, _GOOD) == FOUND_BY_DISC_ID


def test_how_it_was_found_is_frozen_at_start_into_the_reports_disc_block(
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from platterpus.workers.rip_worker import RipParameters

    window = _window_with_a_disc(make_window)
    window._use_release_found_by_hand(_chosen(found_by="barcode"), _DISC_ID)

    class _Sig:
        def connect(self, *_a: object, **_k: object) -> None:
            pass

    class _NoopWorker:
        log_line = progress = status = current_track = track_completed = _Sig()
        error = finished = time_left = _Sig()
        # Stop this track's two (TASKS R49), as the real worker declares them.
        stop_track_ready = track_stopped_on_request = _Sig()

        def __init__(self, backend: object, params: object) -> None:
            pass

        def moveToThread(self, thread: object) -> None:
            pass

        def start_rip(self) -> None:
            pass

    monkeypatch.setattr("platterpus.ui.main_window_rip.RipWorker", _NoopWorker)
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.QThread", lambda parent=None: _FakeThread()
    )
    params = RipParameters(
        drive="/dev/sr0",
        release_id=_GOOD,
        output_dir=tmp_path,
        track_template="t",
        disc_template="d",
    )
    window._open_post_rip_record()
    window._start_rip_worker(params)
    record = window._post_rip_record()
    assert record is not None and record.release_found_by == "barcode"

    window._current_disc_id = ""  # the window moves on; the record does not
    window._rip_worker = SimpleNamespace(failure_hint="")
    window._active_rip_params = params
    window._finish_rip(success=False, log_path="")
    assert window._last_disc["release_found_by"] == "barcode"


def test_with_no_disc_read_the_search_does_not_open(
    make_window: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[str] = []
    monkeypatch.setattr(
        "platterpus.ui.main_window_find_release.message_boxes.information",
        lambda *a, **k: told.append(a[2]),
    )
    opened: list[object] = []
    monkeypatch.setattr(FindReleaseDialog, "exec", lambda self: opened.append(self))
    window = make_window()
    window.open_find_release()
    assert opened == [] and told and "Insert a disc" in told[0]


def test_the_menu_opens_the_search_for_the_disc_and_loads_its_answer(
    make_window: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through Rip → Find the release by hand…, the action a person clicks."""
    window = _window_with_a_disc(make_window)
    seen: list[FindReleaseDialog] = []

    def _exec(self: FindReleaseDialog) -> int:
        seen.append(self)
        assert window._find_release_dialog is self  # closable by the window
        self._chosen = _chosen()
        self.done(int(QDialog.DialogCode.Accepted))
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(FindReleaseDialog, "exec", _exec)
    rip_menu = next(a.menu() for a in window.menuBar().actions() if a.text() == "R&ip")
    action = next(
        a for a in rip_menu.actions() if a.text() == "Find the &release by hand…"
    )
    assert action in window._rip_locked_actions
    action.trigger()
    assert len(seen) == 1 and seen[0]._disc_count == 3
    assert seen[0]._disc_lengths == _TOC.track_lengths_ms()  # type: ignore[union-attr]  # fixed URL
    assert window._find_release_dialog is None
    assert window._current_release_id == _GOOD


def test_closing_the_window_closes_an_open_search_and_stops_its_thread(
    qapp: QApplication, make_window: Callable[..., Any]
) -> None:
    window = _window_with_a_disc(make_window)
    dialog = FindReleaseDialog(
        window._mb_client,
        disc_id=_DISC_ID,
        disc_track_count=3,
        disc_toc=_TOC,
        parent=window,
    )
    dialog._artist_edit.setText("Artist")
    dialog._on_search()
    thread = dialog._search_thread
    window._find_release_dialog = dialog
    window._close_find_release("the main window was closed")
    assert dialog._search_thread is None
    assert thread is not None and thread.isFinished()


@pytest.mark.parametrize("found_by_hand", [False, True])
def test_a_waiting_unknown_album_offer_does_not_open_over_a_release_found_by_hand(
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    found_by_hand: bool,
) -> None:
    """The no-match offer holds while another window is in use; once a release
    is loaded (here, found by hand), it is no longer wanted. The control (no
    release) shows the offer would otherwise open."""
    from test_hold_for_user import _activate, _wait

    from platterpus.ui.unknown_album import UnknownAlbumDialog

    opened: list[object] = []
    monkeypatch.setattr(
        UnknownAlbumDialog,
        "exec",
        lambda self: opened.append(self) or int(QDialog.DialogCode.Rejected),
    )
    window = _window_with_a_disc(make_window)
    if found_by_hand:
        window._use_release_found_by_hand(_chosen(), _DISC_ID)
    _activate(window)
    window._hold_unknown_album_offer()
    _wait(0.3)
    assert (opened == []) is found_by_hand
