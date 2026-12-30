"""What else goes on while a disc's own titles are read (TASKS R532, issue #738).

The second look for every track's CD-TEXT takes minutes on a slow drive. The first
review of it asked how it ENDS; this file is the second one's question: what else can
the person, MusicBrainz, the drive's setup, or a disc changed by hand do in those
minutes, and does each still come out right? Ten did not (2026-12-30).

Every test drives the real window, with the look held open until the test lets it go.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel
from test_hold_for_user import _activate
from test_ui_cd_text_offer import (
    _INFO,
    _ONE_TRACK_OF_IT,
    _answering,
    _scanned,
    _settle,
    _TwoLooks,
    _until_the_whole_look,
    held_look,  # noqa: F401  # a fixture
    make_window,  # noqa: F401  # a fixture
)
from test_ui_main_window import _detail, _FakeMb, _pin_pioneer

from platterpus.adapters.rip_backend import RipError
from platterpus.config import Config
from platterpus.drive_media import MediaWatcher
from platterpus.parsers.cd_info import DiscInfo
from platterpus.parsers.cyanrip_cd_text import parse_cd_text
from platterpus.ui import hold_for_user
from platterpus.ui.main_window_disc_text import (
    CHECKING_DISC,
    READING_TITLES,
    TITLES_READ_LATER,
)
from platterpus.ui.main_window_rip_on_insert import AFTER_THE_STOP
from platterpus.ui.track_table import AlbumMetadata
from platterpus.ui.unknown_album import UnknownAlbumDialog

_OTHER = replace(_INFO, musicbrainz_disc_id="AnotherDiscsOwnId1234567890-")
_BOTH = ["Probe Track One", "Probe Track Two"]


class _Drive(_TwoLooks):
    """A drive whose whole look is held; what every later short read finds is set."""

    def __init__(self, whole: Any = _INFO) -> None:
        super().__init__(whole=whole, held=True)
        #: What a short read answers after the first one (the check of the disc).
        self.later: Any = _ONE_TRACK_OF_IT
        self.checked: list[str] = []

    def disc_info(self, drive: str, **asked: object) -> Any:
        if asked["every_track"] or not self.asked_every_track:
            return super().disc_info(drive, **asked)
        self.asked_every_track.append(False)
        if isinstance(self.later, Exception):
            raise self.later
        return self.later

    def supports_offset_detection(self) -> bool:
        return False

    def supports_cache_analysis(self) -> bool:
        return True

    def analyze_drive(self, device: str) -> bool:
        self.checked.append(device)
        return True

    def cancel_setup(self) -> None:
        pass


@pytest.fixture
def drive() -> Any:
    """Let go of whatever is still held, before the window is closed."""
    held = _Drive()
    yield held
    held.let_go.set()


def _pump(qapp: QApplication, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.005)


def _looking(qapp: QApplication, make: Callable[..., Any], drive: _Drive) -> Any:
    """A window whose second look is running now."""
    window, _mb = _scanned(make, drive)
    _until_the_whole_look(qapp, drive)
    return window


def _titles(window: Any) -> list[str]:
    return [track.title for track in window._track_table.tracks()]


def _artists(window: Any) -> list[str]:
    return [track.artist_credit for track in window._track_table.tracks()]


def _mb_line(window: Any) -> str:
    return str(window._disc_info_panel._mb_match_value.text())


# --- drive setup waits for the read to end ------------------------------------


@pytest.mark.parametrize("pressed", [False, True])
@pytest.mark.parametrize("ending", ["read", "failed", "force stop"])
def test_a_setup_check_that_waits_for_the_read_starts_when_it_ends(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
    ending: str,
    pressed: bool,
) -> None:
    """The window says "It starts by itself as soon as the drive has finished reading
    the disc", and nothing ever told it. Not while the drive is being freed, though:
    that ends whatever reads it."""
    _answering(monkeypatch, accept=False, tick=None)
    if ending != "read":
        drive.whole = RipError("cyanrip failed (exit 137)")
    window, _mb = _scanned(make_window, drive)
    _pin_pioneer(window, monkeypatch)
    _until_the_whole_look(qapp, drive)
    reviews: list[tuple[str, int]] = []
    monkeypatch.setattr(
        window, "_maybe_start_drive_review", lambda *a: reviews.append(a) or False
    )
    window._open_drive_setup(automatic=True)
    setup = window._drive_setup_dialog
    assert "as soon as the drive has finished" in setup._auto_note_label.text()
    if pressed:
        setup._detect_button.click()
    freed = threading.Event()
    if ending == "force stop":
        thread = threading.Thread(target=freed.wait, args=(8.0,), daemon=True)

        def free(_why: str) -> None:
            window._force_stop_thread = thread
            thread.start()

        window._free_drive_for_scan = free
        window._on_force_stop_button()
    drive.let_go.set()
    _settle(qapp, lambda: window._disc_info_thread is None)
    if ending == "force stop":
        _pump(qapp, 0.7)
        assert drive.checked == [], "a check begun while the drive is freed is ended"
        freed.set()
    _settle(qapp, lambda: bool(drive.checked))
    assert drive.checked == ["/dev/sr0"]
    assert reviews == [("/dev/sr0", 2)], "a drive review waits for the drive as well"
    setup.reject()


# --- what is typed ------------------------------------------------------------


def test_typing_the_album_artist_keeps_each_tracks_own(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The natural thing to type while a compilation is read, and it threw away every
    performer the disc names."""
    opened = _answering(monkeypatch, accept=True, tick=None)
    window = _looking(qapp, make_window, drive)
    window.show()
    field = window._track_table._album_artist_edit
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, "Various Artists")
    QTest.keyClick(field, Qt.Key.Key_Tab)
    assert _artists(window) == ["Various Artists", "Various Artists"]
    drive.let_go.set()
    _settle(qapp, lambda: bool(opened))
    assert window._track_table.album_metadata().artist == "Various Artists"
    own = [_INFO.cd_text.track(n).performer for n in (1, 2)]
    assert all(own), "floor: the disc names both"
    assert _artists(window) == own


def test_the_discs_own_text_leaves_the_year_an_album_gave(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CD-TEXT has no year. Taken after an album from CTDB, it blanked that one's."""
    opened = _answering(monkeypatch, accept=False, tick=None)
    window = _looking(qapp, make_window, drive)
    drive.let_go.set()
    _settle(qapp, lambda: bool(opened))
    table = window._track_table
    album = AlbumMetadata(artist="CTDB Artist", title="CTDB Album", year="1999")
    table.fill_keeping_typed(album, table.tracks())
    window._apply_cd_text_offer(window._cd_text_offer())
    assert table.album_metadata().title == "Probe Disc Title"
    assert table.album_metadata().year == "1999"


@pytest.mark.parametrize("first", ["none", "error"])
@pytest.mark.parametrize("second", ["none", "error"])
def test_a_second_answer_from_musicbrainz_wipes_nothing(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
    first: str,
    second: str,
) -> None:
    """A Rescan while the first lookup is still out gives one scan two answers."""
    _answering(monkeypatch, accept=False, tick=None)
    window = _looking(qapp, make_window, drive)
    disc = window._current_disc_id

    def answer(kind: str) -> None:
        if kind == "none":
            window._on_mb_releases(disc, [])
        else:
            window._on_mb_error(disc, "network down")

    if first == "error":  # as if that one had come before any "none"
        window._mb_found_no_release_for = None
        window._text_look_for, held = None, window._text_look_for
        answer("error")
        window._text_look_for = held
    window._track_table._album_title_edit.setText("Mine")
    window._track_table.edit_track_title(1, "Mine 1")
    before = _mb_line(window)
    answer(second)
    assert window._track_table.album_metadata().title == "Mine"
    assert _titles(window) == ["Mine 1", "Track 02"]
    if first == "none":
        assert _mb_line(window) == before == READING_TITLES


@pytest.mark.parametrize("accept", [True, False])
def test_a_second_answer_after_the_offer_changes_nothing(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
    accept: bool,
) -> None:
    opened = _answering(monkeypatch, accept=accept, tick=None)
    window = _looking(qapp, make_window, drive)
    drive.let_go.set()
    _settle(qapp, lambda: bool(opened))
    titles = _titles(window)
    assert titles == (_BOTH if accept else ["Track 01", "Track 02"])
    window._on_mb_releases(window._current_disc_id, [])
    window._on_mb_error(window._current_disc_id, "network down")
    _pump(qapp, 0.4)
    assert _titles(window) == titles and len(opened) == 1
    assert _mb_line(window) == "not in MusicBrainz"


def test_a_new_scan_writes_its_own_rows(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The floor under the two above: a Rescan is a fresh start, rows and all."""
    opened = _answering(monkeypatch, accept=False, tick=None)
    drive.let_go.set()
    window, _mb = _scanned(make_window, drive)
    _settle(qapp, lambda: bool(opened))
    window._track_table.edit_track_title(1, "Mine 1")
    window._on_drive_changed("/dev/sr0")
    _settle(qapp, lambda: len(opened) == 2)
    assert _titles(window) == ["Track 01", "Track 02"] and len(opened) == 2


# --- the offer, accepted from the menu before the read has ended ----------------


@pytest.mark.parametrize("tick", [True, False])
def test_accepting_from_the_menu_gets_the_rest_of_the_titles_too(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
    tick: bool,
) -> None:
    """It said "Rescan disc" reads the other titles while they were being read, and
    then dropped them without a word. Declined, they stay out."""
    opened = _answering(monkeypatch, accept=True, tick=tick)
    window = _looking(qapp, make_window, drive)
    window._on_rip_as_unknown()
    said = opened[0].findChild(QLabel, "cdTextSummary").text()
    assert "being read now" in said and "1 of 2" in said and "Rescan" not in said
    assert _titles(window) == ([_BOTH[0]] if tick else ["Track 01"]) + ["Track 02"]
    window._track_table.edit_track_title(1, "Mine 1")
    drive.let_go.set()
    _settle(qapp, lambda: window._disc_info_thread is None)
    assert _titles(window) == ["Mine 1", _BOTH[1] if tick else "Track 02"]
    assert len(opened) == 1 and window._tags_came_from_cd_text(True) is tick
    assert window.statusBar().currentMessage() != TITLES_READ_LATER


def test_titles_that_arrive_while_the_question_is_open_are_taken_with_it(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = _looking(qapp, make_window, drive)
    opened: list[object] = []

    def answered_after_the_read(self: UnknownAlbumDialog) -> int:
        opened.append(self)
        drive.let_go.set()
        _settle(qapp, lambda: window._disc_info_thread is None)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(UnknownAlbumDialog, "exec", answered_after_the_read)
    # As the real, modal question holds every other one until it is answered.
    busy = hold_for_user.busy_reason
    monkeypatch.setattr(
        hold_for_user,
        "busy_reason",
        lambda main: (
            "the question is open" if window._open_unknown_offer else busy(main)
        ),
    )
    window._on_rip_as_unknown()
    _pump(qapp, 0.3)
    assert _titles(window) == _BOTH and len(opened) == 1


def test_titles_the_menus_offer_did_not_know_of_are_not_dropped_silently(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first track names nothing, so the menu's question had no box for them."""
    opened = _answering(monkeypatch, accept=True, tick=None)
    window = _looking(qapp, make_window, drive)
    bare = replace(_ONE_TRACK_OF_IT, cd_text=parse_cd_text(""))
    window._disc_facts = (window._disc_retries.request, bare)
    window._on_rip_as_unknown()
    assert opened[0].findChild(QLabel, "cdTextSummary") is None, "floor"
    drive.let_go.set()
    _settle(qapp, lambda: window._disc_info_thread is None)
    assert _titles(window) == ["Track 01", "Track 02"], "never filled in unasked"
    assert window.statusBar().currentMessage() == TITLES_READ_LATER
    window._on_rip_as_unknown()
    assert _titles(window) == _BOTH


# --- a disc changed by hand while the drive reads ------------------------------


@pytest.mark.parametrize(
    "failure", ["cyanrip failed: medium changed", "cyanrip timed out after 3600s"]
)
def test_a_disc_changed_during_a_look_that_fails_is_the_one_read(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    drive_frees: list[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    """The first disc was offered, and Start would have ripped the second one under
    its titles: the tray is not watched while the drive is read."""
    opened = _answering(monkeypatch, accept=True, tick=None)
    drive.whole, drive.later = RipError(failure), _OTHER
    window = _looking(qapp, make_window, drive)
    window._track_table.edit_track_title(1, "The first disc's title")
    drive.let_go.set()
    _settle(qapp, lambda: bool(opened))
    assert window._current_disc_id == _OTHER.musicbrainz_disc_id
    assert _titles(window) == _BOTH and len(opened) == 1
    freed = [("probe", "/dev/sr0")] if "timed out" in failure else []
    assert drive_frees == freed, "a reader that ran out of time may still hold it"


def test_force_stop_ends_the_check_of_the_disc_too(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened = _answering(monkeypatch, accept=False, tick=None)
    drive.whole, drive.later = RipError("read error"), RipError("exit 137")
    window = _looking(qapp, make_window, drive)
    window._free_drive_for_scan = lambda _why: None
    start = window._start_disc_worker

    def stopped_at_once(*args: Any, **kwargs: Any) -> None:
        start(*args, **kwargs)
        assert _mb_line(window) == CHECKING_DISC
        window._on_force_stop_button()

    window._start_disc_worker = stopped_at_once
    drive.let_go.set()
    _settle(qapp, lambda: bool(opened))
    assert drive.asked_every_track == [False, True, False] and len(opened) == 1
    assert _mb_line(window) == "not in MusicBrainz"


def test_a_disc_that_cannot_be_read_any_more_is_not_offered(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It is an ordinary scan that failed then: shown, tried again by itself, and what
    was typed is still there when the same disc answers."""
    opened = _answering(monkeypatch, accept=False, tick=None)
    drive.whole, drive.later = RipError("read error"), RipError("no answer")
    window = _looking(qapp, make_window, drive)
    window._disc_retry_timer.setInterval(20)
    window._disc_status_probe = lambda _device: "disc"
    window._track_table.edit_track_title(1, "Mine 1")
    failures: list[str] = []
    ask = window._handle_disc_probe_failure

    def failed(device: str, message: str) -> None:
        failures.append(message)
        assert opened == [] and window._rip_controls.can_start() is False
        drive.later = _ONE_TRACK_OF_IT  # it can be read again now
        ask(device, message)

    window._handle_disc_probe_failure = failed
    drive.let_go.set()
    _settle(qapp, lambda: bool(opened))
    assert failures == ["no answer"] and len(opened) == 1
    assert drive.asked_every_track == [False, True, False, False]
    assert _titles(window) == ["Mine 1", "Track 02"]


# --- a release found by hand ----------------------------------------------------


@pytest.mark.parametrize("armed", [True, False])
def test_a_release_found_by_hand_ends_the_look_and_start_is_ready(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
    armed: bool,
) -> None:
    """Start stayed shut for as long as titles nobody needs any more were read, up to
    an hour, and Rip on insert gave its rip up."""
    opened = _answering(monkeypatch, accept=True, tick=None)
    drive.whole = RipError("cyanrip failed (exit 137)")
    config = replace(Config(), rip_on_insert=armed)
    window = make_window(backend=drive, mb_client=_FakeMb(), config=config)
    _activate(window)
    window._drive_picker.current_device = lambda: "/dev/sr0"
    window._rip_controls.set_drive("/dev/sr0")
    window._start_disc_info("/dev/sr0")
    window._arm_rip_on_insert("/dev/sr0")
    _until_the_whole_look(qapp, drive)
    freed: list[str] = []

    def free(why: str) -> None:
        freed.append(why)
        drive.let_go.set()

    window._free_drive_for_scan = free
    fit = SimpleNamespace(needs_warning=False, short="", words="fits")
    chosen = SimpleNamespace(detail=_detail(), found_by="text_search", fit=fit)
    window._use_release_found_by_hand(chosen, _INFO.musicbrainz_disc_id)
    assert freed == ["a release is loaded"]
    assert window._rip_on_insert_counting is None, "not while the drive is read"
    _settle(qapp, lambda: window._disc_info_thread is None)
    assert window._rip_controls.can_start() and opened == []
    assert drive.asked_every_track == [False, True], "and the disc is not read again"
    assert (window._rip_on_insert_counting is not None) is armed
    window.cancel_rip_on_insert("the test is over")


# --- a rip never starts under a stop that could end it ---------------------------


@pytest.mark.parametrize(
    ("which", "reaches"), [("a scan's free", True), ("a cancelled rip's rescue", False)]
)
def test_only_a_stop_that_could_reach_the_new_rip_holds_it(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    which: str,
    reaches: bool,
) -> None:
    """A free kills by the ripper's name too, so the rip Start begins would go with it.
    The rescue after a Cancel is told to stop by that Start (TASKS R377)."""
    window = make_window(backend=_Drive(), mb_client=_FakeMb())
    over = threading.Event()
    thread = threading.Thread(target=over.wait, args=(8.0,), daemon=True)
    thread.start()
    window._force_stop_thread = thread
    if not reaches:
        window._rescue_thread = thread
    assert window._a_stop_could_reach_a_new_rip() is reaches
    over.set()
    thread.join(5.0)
    assert window._a_stop_could_reach_a_new_rip() is False


def test_rip_on_insert_waits_for_a_stop_that_is_still_running(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = replace(Config(), rip_on_insert=True)
    window = make_window(backend=_Drive(), mb_client=_FakeMb(), config=config)
    window._drive_picker.current_device = lambda: "/dev/sr0"
    pressed: list[bool] = []
    controls = window._rip_controls
    monkeypatch.setattr(controls, "press_start", lambda: pressed.append(True) or True)
    stopping = [True]
    window._a_stop_could_reach_a_new_rip = lambda: stopping[0]
    window._begin_disc_request()
    window._arm_rip_on_insert("/dev/sr0")
    window._current_num_tracks = 2
    controls.set_drive("/dev/sr0")
    window._on_mb_release_detail("", _detail())
    for _ in range(30):
        window._rip_on_insert_tick()
    assert pressed == [] and AFTER_THE_STOP in window._rip_on_insert_label.text()
    stopping[0] = False
    for _ in range(30):
        window._rip_on_insert_tick()
    assert pressed == [True]


# --- a window that is closing ----------------------------------------------------


@pytest.mark.parametrize("ending", ["the look's end", "MusicBrainz's answer"])
def test_nothing_opens_or_reads_once_the_window_is_closing(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
    ending: str,
) -> None:
    """An answer already on its way when the window closed still opened the question."""
    opened = _answering(monkeypatch, accept=True, tick=None)
    window = _looking(qapp, make_window, drive)
    disc = window._current_disc_id
    window._last_mb_answer = ("", 0)
    drive.let_go.set()  # its answer is queued, or about to be
    window.close()
    if ending == "the look's end":
        window._on_disc_info_ready("/dev/sr0", _INFO)
        assert window._all_disc_text_read_for is None, "the late answer was used"
    else:
        window._mb_found_no_release_for = window._text_look_for = None
        window._text_look_asked_for = None
        window._on_mb_releases(disc, [])
        assert window._last_mb_answer == ("", 0), "the late answer was used"
    window._start_disc_info("/dev/sr0")
    _pump(qapp, 0.6)
    assert opened == [] and drive.asked_every_track == [False, True]


# --- the disc leaves the drive and comes back -------------------------------------


@pytest.mark.parametrize("gap", ["a flicker", "a removal"])
@pytest.mark.parametrize("how", ["typed", "from the disc"])
def test_a_disc_with_no_release_keeps_its_titles_when_it_comes_back(
    qapp: QApplication,
    make_window: Callable[..., Any],  # noqa: F811
    drive: _Drive,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    gap: str,
    how: str,
) -> None:
    """A drive that says "no disc" for two seconds with nobody there cost every title
    typed for an album MusicBrainz does not know. With a release they were kept."""
    opened = _answering(monkeypatch, accept=how == "from the disc", tick=None)
    drive.let_go.set()
    window, _mb = _scanned(make_window, drive)
    _settle(qapp, lambda: bool(opened))
    if how == "typed":
        window._track_table.edit_track_title(2, "Mine 2")
    expected = _BOTH if how == "from the disc" else ["Track 01", "Mine 2"]
    window._track_table.set_only_selected([2])
    at = [0.0]
    window._media_watcher = MediaWatcher(clock=lambda: at[0])
    readings = [(0.0, "disc"), (2.0, "open")]
    readings += (
        [(10.0, "open"), (12.0, "disc")] if gap == "a removal" else [(4.0, "disc")]
    )
    monkeypatch.setattr(UnknownAlbumDialog, "exec", lambda _self: 0)  # asked, declined
    with caplog.at_level(logging.INFO):
        for when, reading in readings:
            at[0] = when
            window._on_tray_state("/dev/sr0", reading, window._media_watcher.generation)
        _settle(qapp, lambda: len(drive.asked_every_track) == 4)
        _pump(qapp, 0.4)
    assert _titles(window) == expected
    assert window._track_table.selected_track_numbers() == [2]
    assert window._tags_came_from_cd_text(True) is (how == "from the disc")
    # The floor: another disc gets rows of its own, never this one's.
    drive.later, drive.whole = _OTHER, _OTHER
    for when, reading in [(20.0, "open"), (30.0, "open"), (32.0, "disc")]:
        at[0] = when
        window._on_tray_state("/dev/sr0", reading, window._media_watcher.generation)
    _settle(qapp, lambda: window._current_disc_id == _OTHER.musicbrainz_disc_id)
    _pump(qapp, 0.4)
    assert _titles(window) == ["Track 01", "Track 02"]
    assert window._tags_came_from_cd_text(True) is False


def test_the_floor_the_two_discs_differ() -> None:
    assert isinstance(_OTHER, DiscInfo)
    assert _OTHER.musicbrainz_disc_id != _INFO.musicbrainz_disc_id
