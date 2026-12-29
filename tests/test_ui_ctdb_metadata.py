# SPDX-License-Identifier: GPL-3.0-only
"""CTDB's second opinion in the real window: its albums and its cover (TASKS R209).

Drives the real ``MainWindow``: a disc probe whose MusicBrainz address carries the
reference disc's TOC, a MusicBrainz lookup that finds nothing, CTDB answering with
its live answer for that disc (``tests/fixtures/ctdb_metadata_police_classics_
default.xml``, served by a stand-in fetcher: no test reaches the network), and the
unknown-album offer that follows. What is asserted is what lands in the track
table and on the panel, and Critical rule 5's order: CTDB is asked only after
MusicBrainz said "no release", or after the Cover Art Archive said "no cover".
"""

from __future__ import annotations

import threading
import time
import urllib.error
from collections.abc import Callable, Iterator
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtCore import QBuffer, QByteArray, QCoreApplication, QEvent, QIODevice, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QListWidget
from test_hold_for_user import _activate
from test_ui_main_window import _FakeBackend, _FakeMb, _make_window

from platterpus.adapters import cover_art, ctdb_metadata
from platterpus.adapters.musicbrainz_client import TrackSummary
from platterpus.cd_text_offer import CdTextOffer
from platterpus.config import Config
from platterpus.ctdb.metadata import CtdbMetadata, parse_metadata
from platterpus.ctdb_metadata_offer import offer_from_ctdb
from platterpus.parsers.cd_info import DiscInfo
from platterpus.ui.unknown_album import UnknownAlbumDialog

_ANSWER = (
    Path(__file__).parent / "fixtures" / "ctdb_metadata_police_classics_default.xml"
).read_bytes()
_MBID = "3d1714e9-ab29-32f8-a3ca-5d5c7cbcfdad"
_RELATIVE = (
    0, 14487, 28067, 49920, 72570, 90642, 109175, 128757,
    145662, 159237, 178332, 200862, 224510, 246527,
)  # fmt: skip
#: cyanrip's MusicBrainz address for the reference disc: absolute sectors.
_URL = "https://musicbrainz.org/cdtoc/attach?id=x&tracks=14&toc=1+14+" + "+".join(
    str(n + 150) for n in (268707, *_RELATIVE)
)
_INFO = DiscInfo(
    musicbrainz_disc_id="reference-disc", musicbrainz_submit_url=_URL, num_tracks=14
)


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
def ctdb_asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """CTDB answers every album-details request with its live answer; URLs kept."""
    asked: list[str] = []

    def _serve(url: str) -> bytes:
        asked.append(url)
        return _ANSWER

    monkeypatch.setattr(ctdb_metadata, "_default_fetcher", _serve)
    return asked


def _settle(window: Any, *names: str) -> None:
    """Join the window's named daemon threads and deliver what they queued."""
    for name in names:
        thread = getattr(window, name, None)
        if thread is not None:
            thread.join(5.0)
    for _ in range(30):
        QCoreApplication.processEvents()
        time.sleep(0.002)


def _answering(
    monkeypatch: pytest.MonkeyPatch,
    *,
    tick_ctdb: bool,
    before: Callable[[UnknownAlbumDialog], None] | None = None,
) -> list[UnknownAlbumDialog]:
    """Every unknown-album offer that opened, accepted, CTDB's box as asked."""
    opened: list[UnknownAlbumDialog] = []

    def _exec(self: UnknownAlbumDialog) -> int:
        opened.append(self)
        if before is not None:
            before(self)
        section = self.ctdb_section()
        if section is not None:
            section.check.setChecked(tick_ctdb)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(UnknownAlbumDialog, "exec", _exec)
    return opened


def _scan_with_no_match(qapp: QApplication, make_window: Callable[..., Any]) -> Any:
    """A real probe and lookup that finds no release; the offer then opens."""
    backend = _FakeBackend()
    backend.disc_info_return = _INFO
    mb = _FakeMb()  # finds no release
    window = make_window(backend=backend, mb_client=mb)
    _activate(window)
    window._on_drive_changed("/dev/sr0")
    deadline = time.monotonic() + 8.0
    while (
        window._disc_info_thread is not None or not mb.disc_id_calls
    ) and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    _settle(window, "_ctdb_meta_thread")
    return window


def _wait_for_the_answer(dialog: UnknownAlbumDialog) -> None:
    """Inside the open offer: let CTDB's answer land (before or while it is open)."""
    window = dialog.parent()
    _settle(window, "_ctdb_meta_thread")


# --- Albums ---------------------------------------------------------------------


def test_a_disc_musicbrainz_does_not_know_is_offered_ctdbs_albums(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    ctdb_asked: list[str],
) -> None:
    """The whole path: no release, CTDB asked with the disc's TOC, offer, chosen."""
    opened = _answering(monkeypatch, tick_ctdb=True, before=_wait_for_the_answer)
    window = _scan_with_no_match(qapp, make_window)

    assert len(ctdb_asked) == 1  # once for the scan, after MusicBrainz
    assert "ctdb=0" in ctdb_asked[0] and "metadata=default" in ctdb_asked[0]
    assert "toc=0%3A14487%3A28067" in ctdb_asked[0]
    assert len(opened) == 1
    status = opened[0].findChild(QLabel, "ctdbAlbumStatus")
    assert status is not None and status.textFormat() == Qt.TextFormat.PlainText
    assert "has 4 albums for this disc" in status.text()

    album = window._track_table.album_metadata()
    assert (album.artist, album.title, album.year) == (
        "The Police",
        "Every Breath You Take: The Classics",
        "1986",
    )
    titles = [t.title for t in window._track_table.tracks()]
    assert titles[:2] == ["Roxanne", "Can't Stand Losing You"] and len(titles) == 14
    assert window._rip_controls.is_unknown_mode()


def test_ctdbs_album_keeps_what_was_typed_and_which_tracks_are_ticked(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    ctdb_asked: list[str],
) -> None:
    """CTDB can take a while to answer, and the list can be typed in meanwhile."""

    def typed_while_ctdb_was_asked(dialog: UnknownAlbumDialog) -> None:
        _wait_for_the_answer(dialog)
        table = dialog.parent()._track_table
        table._album_title_edit.setText("My own title")
        table.edit_track_title(1, "My first track")
        table.set_only_selected([2, 3])

    _answering(monkeypatch, tick_ctdb=True, before=typed_while_ctdb_was_asked)
    table = _scan_with_no_match(qapp, make_window)._track_table

    album = table.album_metadata()
    assert (album.artist, album.title) == ("The Police", "My own title")
    titles = [t.title for t in table.tracks()]
    assert titles[:2] == ["My first track", "Can't Stand Losing You"]
    assert table.selected_track_numbers() == [2, 3]


def test_ctdbs_box_is_unticked_by_default_so_the_placeholders_stay(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    ctdb_asked: list[str],
) -> None:
    seen: list[bool] = []

    def look(dialog: UnknownAlbumDialog) -> None:
        _wait_for_the_answer(dialog)
        section = dialog.ctdb_section()
        assert section is not None
        seen.append(section.check.isChecked())

    opened: list[UnknownAlbumDialog] = []

    def _exec(self: UnknownAlbumDialog) -> int:
        opened.append(self)
        look(self)
        return int(QDialog.DialogCode.Accepted)  # accepted, box left as it was

    monkeypatch.setattr(UnknownAlbumDialog, "exec", _exec)
    window = _scan_with_no_match(qapp, make_window)

    assert seen == [False]
    assert window._track_table.album_metadata().title == "Unknown Album"
    assert window._track_table.tracks()[0].title == "Track 01"


def test_an_answer_that_lands_while_the_offer_is_open_reaches_it(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The offer opens on "asking"; CTDB's answer then fills the open section."""
    release = threading.Event()

    def _slow(url: str) -> bytes:
        release.wait(5.0)
        return _ANSWER

    monkeypatch.setattr(ctdb_metadata, "_default_fetcher", _slow)
    lines: list[str] = []

    def while_open(dialog: UnknownAlbumDialog) -> None:
        section = dialog.ctdb_section()
        assert section is not None
        lines.append(section.status_text())
        release.set()
        _wait_for_the_answer(dialog)
        lines.append(section.status_text())

    _answering(monkeypatch, tick_ctdb=True, before=while_open)
    window = _scan_with_no_match(qapp, make_window)

    assert lines[0].startswith("Asking the CUETools database")
    assert "has 4 albums" in lines[1]
    assert window._track_table.tracks()[0].title == "Roxanne"


def test_no_ctdb_request_before_musicbrainz_has_said_no_release(
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    ctdb_metadata_requests: list[str],
) -> None:
    """Rip → Rip as unknown album… while the lookup is out: CTDB is not asked."""
    opened = _answering(monkeypatch, tick_ctdb=True)
    window = make_window()
    window._remember_disc_facts(_INFO)
    window._current_num_tracks = 14
    window._track_table.set_placeholder_tracks(14)

    assert window.open_unknown_album_dialog() is True
    assert opened[0].ctdb_section() is None
    assert ctdb_metadata_requests == []


def test_an_answer_for_an_older_scan_is_dropped(
    make_window: Callable[..., Any],
) -> None:
    window = make_window()
    window._on_ctdb_metadata_ready(
        window._disc_retries.request - 1, parse_metadata(_ANSWER)
    )
    assert window._ctdb_answer is None


def test_a_failed_lookup_says_ctdb_could_not_be_asked(
    qapp: QApplication,
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """conftest's offline stand-in: the offer says why, and offers no album."""
    seen: list[str] = []

    def look(dialog: UnknownAlbumDialog) -> None:
        _wait_for_the_answer(dialog)
        section = dialog.ctdb_section()
        assert section is not None
        seen.append(section.status_text())
        assert not section.check.isVisible()

    _answering(monkeypatch, tick_ctdb=True, before=look)
    window = _scan_with_no_match(qapp, make_window)

    assert seen and seen[0].startswith("ⓘ CTDB could not be asked for album details")
    assert window._track_table.tracks()[0].title == "Track 01"


def test_ctdbs_box_starts_unticked_when_the_answer_is_already_in(
    qapp: QApplication,
) -> None:
    """The other order: CTDB answered before the offer opened. Its albums are
    listed and the first is chosen, but nothing is applied until the box is
    ticked (the window-level test above meets the late answer instead)."""
    offer = offer_from_ctdb(parse_metadata(_ANSWER), 14)
    dialog = UnknownAlbumDialog(ctdb_offer=offer)
    section = dialog.ctdb_section()
    assert section is not None and not section.check.isHidden()
    assert section.check.isChecked() is False
    assert dialog.ctdb_choice() is None
    section.check.setChecked(True)
    choice = dialog.ctdb_choice()
    assert choice is not None and choice.album.source_id == _MBID
    dialog.deleteLater()


def test_the_album_list_owns_no_height_of_its_own(qapp: QApplication) -> None:
    """A list sized one row per album was 17 px tall for one album, under the
    24 px floor for a size we own; it keeps Qt's own height instead."""
    one = CtdbMetadata(albums=parse_metadata(_ANSWER).albums[:1])
    dialog = UnknownAlbumDialog(ctdb_offer=offer_from_ctdb(one, 14))
    section = dialog.ctdb_section()
    assert section is not None
    album_list = section.findChild(QListWidget, "ctdbAlbumChoices")
    assert album_list is not None and album_list.count() == 1
    assert album_list.minimumHeight() == 0
    assert album_list.maximumHeight() == 16777215  # QWIDGETSIZE_MAX: not fixed
    dialog.deleteLater()


def test_the_cd_text_and_ctdb_boxes_are_never_both_ticked(qapp: QApplication) -> None:
    cd_text = CdTextOffer(
        album_artist="A",
        album_title="B",
        tracks=tuple(TrackSummary(n, f"T{n}") for n in range(1, 15)),
        titled=14,
        from_disc_album=True,
    )
    offer = offer_from_ctdb(parse_metadata(_ANSWER), 14)
    dialog = UnknownAlbumDialog(cd_text_offer=cd_text, ctdb_offer=offer)
    section = dialog.ctdb_section()
    assert section is not None and dialog.use_cd_text() is True

    section.check.setChecked(True)
    assert dialog.use_cd_text() is False and dialog.ctdb_choice() is not None
    assert dialog._cd_text_check is not None
    dialog._cd_text_check.setChecked(True)
    assert dialog.ctdb_choice() is None
    dialog.deleteLater()


# --- The cover -------------------------------------------------------------------


def _png() -> bytes:
    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(0x336699)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data.data())


def _archive_without_a_cover(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The archive: 404 for the release's own cover, an image for CTDB's link."""
    asked: list[str] = []
    image = _png()

    def _serve(url: str) -> bytes:
        asked.append(url)
        if f"/release/{_MBID}/5376473725.jpg" in url:
            return image
        raise urllib.error.HTTPError(url, 404, "Not Found", Message(), None)

    monkeypatch.setattr(cover_art, "_default_fetcher", _serve)
    return asked


def _window_with_a_release(make_window: Callable[..., Any], **kwargs: Any) -> Any:
    window = make_window(**kwargs)
    window._remember_disc_facts(_INFO)
    window._current_num_tracks = 14
    window._current_release_id = "release-the-archive-has-no-cover-for"
    return window


def test_when_the_archive_has_no_cover_ctdbs_is_offered_and_used(
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    ctdb_asked: list[str],
) -> None:
    archive = _archive_without_a_cover(monkeypatch)
    window = _window_with_a_release(make_window)
    panel = window._disc_info_panel

    window._refresh_cover_preview()
    _settle(window, "_cover_thread")
    assert len(ctdb_asked) == 1  # asked because the archive had none
    _settle(window, "_ctdb_meta_thread")
    assert not panel.ctdb_cover_button().isHidden()
    assert (
        f"CTDB has a front cover for this disc, from MusicBrainz release {_MBID}"
        in (panel.cover_caption())
    )
    assert not any("5376473725" in url for url in archive)  # nothing fetched yet

    panel.ctdb_cover_button().click()
    _settle(window, "_ctdb_cover_thread")
    chosen = Path(window._manual_cover_path)
    assert chosen.read_bytes() == _png()
    _settle(window, "_cover_thread")
    assert panel.cover_caption().startswith(
        f"✓ Front cover from CTDB, MusicBrainz release {_MBID}"
    )
    assert panel.ctdb_cover_button().isHidden()  # a cover is chosen; none offered


def test_no_ctdb_cover_with_cover_art_off(
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    ctdb_asked: list[str],
) -> None:
    _archive_without_a_cover(monkeypatch)
    window = _window_with_a_release(make_window, config=Config(cover_art=""))
    window._ctdb_answer = (window._disc_retries.request, parse_metadata(_ANSWER))
    window._archive_has_none_for = (window._current_release_id,)

    window._refresh_cover_preview()
    assert window._disc_info_panel.ctdb_cover_button().isHidden()
    assert ctdb_asked == []


def test_no_ctdb_cover_while_the_archive_has_one(
    make_window: Callable[..., Any], ctdb_asked: list[str]
) -> None:
    window = _window_with_a_release(make_window)
    window._ctdb_answer = (window._disc_retries.request, parse_metadata(_ANSWER))
    window._refresh_cover_preview()  # conftest: the archive could not be reached
    _settle(window, "_cover_thread")
    assert window._disc_info_panel.ctdb_cover_button().isHidden()
    assert ctdb_asked == []  # "could not reach" is not "has none"


def test_a_cover_link_that_is_not_the_archives_is_refused_before_any_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    def _record(url: str) -> bytes:
        asked.append(url)
        return b""

    monkeypatch.setattr(cover_art, "_default_fetcher", _record)
    data, reason, _ = cover_art.fetch_archive_image("http://192.168.0.1/cover.jpg")
    assert (data, reason, asked) == (None, "refused", [])


def test_the_answer_type_is_checked_where_it_lands(
    make_window: Callable[..., Any],
) -> None:
    window = make_window()
    window._on_ctdb_metadata_ready(window._disc_retries.request, "not an answer")
    assert window._ctdb_answer is None
    window._on_ctdb_metadata_ready(window._disc_retries.request, CtdbMetadata())
    assert window._ctdb_answer is not None
