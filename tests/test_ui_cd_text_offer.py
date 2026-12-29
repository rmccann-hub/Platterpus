"""The disc's CD-TEXT offered when MusicBrainz has no release (TASKS R206).

Drives the real window: a disc probe whose report carries CD-TEXT, a MusicBrainz
lookup that finds nothing, and the unknown-album offer that follows. What is
asserted is what lands in the track table (the tags an unknown rip is written
with), not that an offer was requested, and both orders Critical rule 5 keeps:
nothing is offered before MusicBrainz says "no release", and nothing replaces a
release it has.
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
from PySide6.QtWidgets import QApplication, QDialog, QLabel
from test_cyanrip_cd_text import INFO_WITH_CD_TEXT
from test_hold_for_user import _activate
from test_ui_main_window import _FakeBackend, _FakeMb, _FakeThread, _make_window

from platterpus.adapters.disc_look import text_was_left_out
from platterpus.adapters.rip_backend import RipError
from platterpus.cd_text_offer import offer_from_cd_text
from platterpus.parsers.cyanrip_cd_text import parse_cd_text
from platterpus.parsers.cyanrip_info import parse_cyanrip_info
from platterpus.ui.unknown_album import UnknownAlbumDialog

_INFO = parse_cyanrip_info(INFO_WITH_CD_TEXT)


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


def _answering(
    monkeypatch: pytest.MonkeyPatch, *, accept: bool, tick: bool | None
) -> list[UnknownAlbumDialog]:
    """Every unknown-album offer that opened, answered as the user would."""
    opened: list[UnknownAlbumDialog] = []

    def _exec(self: UnknownAlbumDialog) -> int:
        opened.append(self)
        if tick is not None and self._cd_text_check is not None:
            self._cd_text_check.setChecked(tick)
        return int(
            QDialog.DialogCode.Accepted if accept else QDialog.DialogCode.Rejected
        )

    monkeypatch.setattr(UnknownAlbumDialog, "exec", _exec)
    return opened


def _scan_with_no_match(qapp: QApplication, window: Any, mb: _FakeMb) -> None:
    """Run the real probe and lookup, and wait for the no-match path to settle."""
    window._on_drive_changed("/dev/sr0")
    deadline = time.monotonic() + 8.0
    while (
        window._disc_info_thread is not None or not mb.disc_id_calls
    ) and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    for _ in range(50):
        qapp.processEvents()
        time.sleep(0.002)


def _window_with_cd_text(make_window: Callable[..., Any]) -> tuple[Any, _FakeMb]:
    backend = _FakeBackend()
    backend.disc_info_return = _INFO
    mb = _FakeMb()  # finds no release
    window = make_window(backend=backend, mb_client=mb)
    _activate(window)
    return window, mb


def test_a_disc_musicbrainz_does_not_know_offers_its_cd_text(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The whole path: probe, no release, offer, accepted with the box ticked."""
    opened = _answering(monkeypatch, accept=True, tick=None)  # the default
    window, mb = _window_with_cd_text(make_window)
    _scan_with_no_match(qapp, window, mb)

    assert mb.disc_id_calls == [_INFO.musicbrainz_disc_id]  # asked first
    assert len(opened) == 1
    summary = opened[0].findChild(QLabel, "cdTextSummary")
    assert summary is not None
    assert summary.textFormat() == Qt.TextFormat.PlainText
    assert "Probe Disc Title" in summary.text()
    assert opened[0].use_cd_text() is True  # ticked by default, shown above it

    album = window._track_table.album_metadata()
    assert (album.artist, album.title) == ("Probe Disc Performer", "Probe Disc Title")
    assert [(t.title, t.artist_credit) for t in window._track_table.tracks()] == [
        ("Probe Track One", "Probe Artist One"),
        ("Probe Track Two", "Probe Artist Two"),
    ]
    assert window._rip_controls.is_unknown_mode()


def test_unticking_the_box_keeps_the_placeholders(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Offered, not applied: the user's untick wins."""
    _answering(monkeypatch, accept=True, tick=False)
    window, mb = _window_with_cd_text(make_window)
    _scan_with_no_match(qapp, window, mb)

    assert window._track_table.album_metadata().title == "Unknown Album"
    assert [t.title for t in window._track_table.tracks()] == ["Track 01", "Track 02"]


def test_a_cancelled_offer_changes_no_tag(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answering(monkeypatch, accept=False, tick=True)
    window, mb = _window_with_cd_text(make_window)
    _scan_with_no_match(qapp, window, mb)

    assert [t.title for t in window._track_table.tracks()] == ["Track 01", "Track 02"]
    assert not window._rip_controls.is_unknown_mode()


def test_no_offer_before_musicbrainz_has_said_no_release(
    make_window: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rip → Rip as unknown album… while the lookup is out (or after it failed):
    the facts are there, but MusicBrainz has not said it has no release."""
    opened = _answering(monkeypatch, accept=True, tick=True)
    window = make_window()
    window._remember_disc_facts(_INFO)
    window._current_num_tracks = 2
    window._track_table.set_placeholder_tracks(2)

    assert window.open_unknown_album_dialog() is True
    assert opened[0]._cd_text_check is None  # nothing offered
    assert window._track_table.album_metadata().title == "Unknown Album"


def test_no_offer_over_a_release_musicbrainz_gave(
    make_window: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = _answering(monkeypatch, accept=True, tick=True)
    window = make_window()
    window._remember_disc_facts(_INFO)
    window._current_num_tracks = 2
    window._mb_found_no_release_for = window._disc_retries.request
    window._current_release_id = "a-release-musicbrainz-gave"

    window.open_unknown_album_dialog()
    assert opened[0]._cd_text_check is None


def test_an_older_scans_text_is_not_offered(
    make_window: Callable[..., Any],
) -> None:
    """A Rescan or a new disc asks again: the last probe's text is not this one's."""
    window = make_window()
    window._remember_disc_facts(_INFO)
    window._current_num_tracks = 2
    window._mb_found_no_release_for = window._disc_retries.request
    assert window._cd_text_offer() is not None  # the control

    window._begin_disc_request()
    window._mb_found_no_release_for = window._disc_retries.request
    assert window._cd_text_offer() is None


def test_a_removed_discs_text_is_not_offered(make_window: Callable[..., Any]) -> None:
    window = make_window()
    window._remember_disc_facts(_INFO)
    window._mb_found_no_release_for = window._disc_retries.request
    window._current_num_tracks = 0  # what a removal or a drive change sets
    assert window._cd_text_offer() is None


# --- The dialog on its own -----------------------------------------------------


def test_the_dialog_without_an_offer_has_no_box(qapp: QApplication) -> None:
    dialog = UnknownAlbumDialog()
    assert dialog.use_cd_text() is False
    assert dialog.findChild(QLabel, "cdTextSummary") is None


def test_the_dialog_shows_markup_in_the_discs_text_as_written(
    qapp: QApplication,
) -> None:
    report = INFO_WITH_CD_TEXT.replace("Probe Disc Title", "<b>Bold</b>")
    offer = offer_from_cd_text(parse_cd_text(report), 2)
    dialog = UnknownAlbumDialog(cd_text_offer=offer)
    summary = dialog.findChild(QLabel, "cdTextSummary")
    assert summary is not None and "<b>Bold</b>" in summary.text()
    assert summary.textFormat() == Qt.TextFormat.PlainText


# --- the report says the tags came from CD-TEXT (R206, round 44) --------------------


def test_a_ticked_offer_marks_an_unknown_rip_of_this_disc_as_cd_text_tagged(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answering(monkeypatch, accept=True, tick=None)
    window, mb = _window_with_cd_text(make_window)
    _scan_with_no_match(qapp, window, mb)
    assert window._track_table.album_metadata().title == "Probe Disc Title"  # floor

    assert window._tags_came_from_cd_text(True) is True
    assert window._tags_came_from_cd_text(False) is False  # a known rip never
    window._begin_disc_request()  # a Rescan or another disc: not this list
    assert window._tags_came_from_cd_text(True) is False


def test_an_unticked_offer_marks_nothing(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answering(monkeypatch, accept=True, tick=False)
    window, mb = _window_with_cd_text(make_window)
    _scan_with_no_match(qapp, window, mb)
    assert window._tags_came_from_cd_text(True) is False


def test_the_mark_is_frozen_at_start_and_reaches_the_reports_disc_block(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Read at Start onto the rip's own record, and written into `disc` at the
    finish from that record, not re-asked of the window an hour later."""
    from platterpus.workers.rip_worker import RipParameters

    _answering(monkeypatch, accept=True, tick=None)
    window, mb = _window_with_cd_text(make_window)
    _scan_with_no_match(qapp, window, mb)

    class _Sig:
        def connect(self, *_a: object, **_k: object) -> None:
            pass

    class _NoopWorker:
        log_line = progress = status = current_track = track_completed = _Sig()
        error = finished = time_left = _Sig()
        # Stop this track's two (TASKS R49), as the real worker declares them.
        stop_track_ready = track_stopped_on_request = _Sig()

        def __init__(self, backend: object, params: object, **_kwargs: object) -> None:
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
        release_id="",
        output_dir=tmp_path,
        track_template="t",
        unknown=True,
    )
    window._open_post_rip_record()
    window._start_rip_worker(params)
    record = window._post_rip_record()
    assert record is not None and record.tags_from_cd_text is True

    window._begin_disc_request()  # the window moves on; the record does not
    window._rip_worker = SimpleNamespace(failure_hint="")
    window._active_rip_params = params
    window._finish_rip(success=False, log_path="")
    assert window._last_disc["tags_from_cd_text"] is True


# --- TASKS R532: a scan prints one track's text; the rest is read when needed ---

#: The same disc as a scan prints it now: the header counts two tracks with text, and
#: only track 1's block follows (measured with `.42` and `.43` on a disc image).
_ONE_TRACK_OF_IT = parse_cyanrip_info(INFO_WITH_CD_TEXT.split("Track 2 info:")[0])


class _TwoLooks(_FakeBackend):
    """Answers a scan with one track's text, and a whole look with every track's."""

    def __init__(self, whole: Any = _INFO) -> None:
        super().__init__()
        self.whole: Any = whole
        self.asked_every_track: list[bool] = []

    def disc_info(self, drive: str, **asked: object) -> Any:
        every_track = bool(asked["every_track"])
        self.asked_every_track.append(every_track)
        if not every_track:
            return _ONE_TRACK_OF_IT
        if isinstance(self.whole, Exception):
            raise self.whole
        return self.whole


def _settle(qapp: QApplication, done: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 8.0
    while not done() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    for _ in range(50):
        qapp.processEvents()
        time.sleep(0.002)


def test_the_floor_one_block_of_two_is_known_to_be_short() -> None:
    assert text_was_left_out(_ONE_TRACK_OF_IT.cd_text)
    assert not text_was_left_out(_INFO.cd_text)
    assert not text_was_left_out(parse_cd_text(""))


def test_every_tracks_text_is_read_before_the_offer(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One offer, with both titles, after one short look and one whole one."""
    opened = _answering(monkeypatch, accept=True, tick=None)
    backend = _TwoLooks()
    window = make_window(backend=backend, mb_client=_FakeMb())
    _activate(window)
    window._drive_picker.current_device = lambda: "/dev/sr0"
    window._on_drive_changed("/dev/sr0")
    _settle(qapp, lambda: bool(opened))
    assert backend.asked_every_track == [False, True]
    assert len(opened) == 1
    assert [t.title for t in window._track_table.tracks()] == [
        "Probe Track One",
        "Probe Track Two",
    ]


def test_a_whole_look_that_fails_still_ends_in_the_offer(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The text is a help, never a condition: the header's album name is offered,
    and the whole look is not asked for a second time in the same scan."""
    from platterpus.ui import main_window_drive

    monkeypatch.setattr(main_window_drive, "AUTO_RETRY_DELAY_MS", 20)
    opened = _answering(monkeypatch, accept=True, tick=None)
    backend = _TwoLooks(whole=RipError("cyanrip failed: exit 1"))
    window = make_window(backend=backend, mb_client=_FakeMb())
    _activate(window)
    window._drive_picker.current_device = lambda: "/dev/sr0"
    window._on_drive_changed("/dev/sr0")
    _settle(qapp, lambda: bool(opened))
    assert backend.asked_every_track == [False, True, False]
    assert len(opened) == 1
    assert window._track_table.album_metadata().title == "Probe Disc Title"


def test_no_whole_look_is_started_while_a_rip_has_the_drive(
    qapp: QApplication, make_window: Callable[..., Any]
) -> None:
    window = make_window(backend=_TwoLooks(), mb_client=_FakeMb())
    window._drive_picker.current_device = lambda: "/dev/sr0"
    window._current_num_tracks = 2
    window._remember_disc_facts(_ONE_TRACK_OF_IT)
    started: list[object] = []
    window._start_disc_info = lambda *a, **k: started.append((a, k))
    window._rip_thread = _FakeThread()
    assert window._read_all_disc_text_first() is False and started == []
    window._rip_thread = None
    # Asked once a scan: a refusal is not tried again behind the offer.
    assert window._read_all_disc_text_first() is False and started == []
    window._all_disc_text_asked_for = None
    assert window._read_all_disc_text_first() is True
    assert started == [(("/dev/sr0",), {"automatic_retry": True, "every_track": True})]


def test_a_long_read_says_how_it_is_going(
    qapp: QApplication, make_window: Callable[..., Any]
) -> None:
    """The words reach the panel while the read runs, and never after it."""
    window = make_window(backend=_FakeBackend(), mb_client=_FakeMb())
    label = window._disc_info_panel._mb_match_value
    window._on_disc_info_words("/dev/sr0", "too late")
    assert label.text() != "too late"
    window._disc_info_worker = SimpleNamespace(cancel=lambda: None)
    window._on_disc_info_words("/dev/sr0", "reading disc… 2 min so far.")
    assert label.text() == "reading disc… 2 min so far."
    assert label.textFormat() == Qt.TextFormat.PlainText
    window._disc_info_worker = None


def test_the_rippers_words_reach_the_window_from_the_scans_own_thread(
    qapp: QApplication, make_window: Callable[..., Any]
) -> None:
    """The whole path: the backend says how it is going, the worker passes it on, and
    the window shows it before the scan ends."""
    seen = threading.Event()

    class _Slow(_FakeBackend):
        def disc_info(self, drive: str, **asked: Any) -> Any:
            asked["on_words"]("reading disc… 40 s so far.")
            seen.wait(8.0)  # still scanning until the window has shown it
            return super().disc_info(drive)

    window = make_window(backend=_Slow(), mb_client=_FakeMb())
    label = window._disc_info_panel._mb_match_value
    window._on_drive_changed("/dev/sr0")
    deadline = time.monotonic() + 6.0
    while "40 s so far" not in label.text() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    shown = label.text()
    seen.set()
    assert shown == "reading disc… 40 s so far."
