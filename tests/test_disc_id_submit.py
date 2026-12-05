"""Offer "Submit this disc ID to MusicBrainz" for a disc it does not know (TASKS R211).

Three layers, each asserted on what happens rather than on what was requested:

* the address check (`parsers.cd_info.submittable_url`): the ripper's output is
  external input, and a click hands it to the browser, so only the page cyanrip
  prints is accepted, and every other shape is refused (never raised on);
* the unknown-album window: with an address it shows the button and what it does,
  and the browser is asked to open the page only when the button is pressed;
* the main window: the address is offered under the CD-TEXT offer's conditions
  (MusicBrainz said "no release" for this scan, none is loaded, this scan's facts).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from conftest import stop_window_threads
from hypothesis import given, settings
from hypothesis import strategies as st
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QUrl
from PySide6.QtWidgets import QApplication, QDialog, QLabel
from test_ui_cd_text_offer import _INFO
from test_ui_main_window import _make_window

from platterpus.parsers.cd_info import submittable_url
from platterpus.ui import message_boxes
from platterpus.ui.unknown_album import (
    SUBMIT_DISC_ID_ACTION,
    UnknownAlbumDialog,
)

#: The address as cyanrip prints it under `MusicBrainz URL:` (a 2-track TOC).
REAL: str = (
    "https://musicbrainz.org/cdtoc/attach?id=vbB5vZJfxGNa1ZZUhnZLsPH2pY4-"
    "&tracks=2&toc=1+2+40000+150+20000"
)


# --- the address check -------------------------------------------------------


def test_the_address_cyanrip_prints_is_accepted() -> None:
    assert submittable_url(REAL) == REAL
    beta = REAL.replace("://musicbrainz.org", "://beta.musicbrainz.org")
    assert submittable_url(beta) == beta


_REFUSED_ADDRESSES: list[str] = [
    "",
    REAL.replace("https://", "http://"),  # not https
    REAL.replace("musicbrainz.org", "musicbrainz.org.example.com"),  # lookalike
    REAL.replace("musicbrainz.org", "evilmusicbrainz.org"),  # suffix, no dot
    REAL.replace("https://", "https://user:pw@"),  # credentials
    REAL.replace("musicbrainz.org", "musicbrainz.org:8443"),  # a port
    REAL.replace("/cdtoc/attach", "/login"),  # another page
    REAL.replace("&tracks", " &tracks"),  # whitespace
    REAL.replace("&tracks", "\x07&tracks"),  # control character
    REAL + "&x=" + "a" * 3000,  # unbounded
    "file:///etc/passwd",
    "javascript:alert(1)",
    "https://[::1/cdtoc/attach",  # malformed host: urllib raises, we refuse
]


def test_the_refusal_table_is_complete() -> None:
    """Floor: every refused shape stays in the table (`tests/test_dynamic_sweeps_declare_a_floor.py`)."""
    assert len(_REFUSED_ADDRESSES) >= 13


@pytest.mark.parametrize("url", _REFUSED_ADDRESSES)
def test_every_other_address_is_refused(url: str) -> None:
    assert submittable_url(url) == ""


@settings(max_examples=300, deadline=None)
@given(st.text(max_size=300))
def test_the_check_never_raises(text: str) -> None:
    """Never raises, and only ever answers "" or its own input unchanged."""
    answer = submittable_url(text)
    assert answer in ("", text)


# --- the unknown-album window ------------------------------------------------


class _Opener:
    """A stand-in for QDesktopServices.openUrl: records, answers as told."""

    def __init__(self, accepts: bool = True) -> None:
        self.urls: list[str] = []
        self.accepts = accepts

    def __call__(self, url: QUrl) -> bool:
        self.urls.append(url.toString(QUrl.ComponentFormattingOption.FullyEncoded))
        return self.accepts


def test_the_window_offers_the_button_and_says_what_it_does(qapp: Any) -> None:
    opener = _Opener()
    dialog = UnknownAlbumDialog(submit_url=REAL, open_url=opener)
    assert dialog.offers_submit()
    explained = dialog.findChild(QLabel, "submitDiscIdExplained")
    assert explained is not None
    assert explained.textFormat() == Qt.TextFormat.PlainText
    assert "browser" in explained.text() and "account" in explained.text()
    assert dialog._submit_button is not None
    assert dialog._submit_button.text() == SUBMIT_DISC_ID_ACTION
    # Nothing opens on its own: building the window asks the browser for nothing.
    assert opener.urls == []
    dialog.deleteLater()


def test_pressing_it_opens_the_page_and_nothing_else(qapp: Any) -> None:
    opener = _Opener()
    dialog = UnknownAlbumDialog(submit_url=REAL, open_url=opener)
    assert dialog._submit_button is not None
    dialog._submit_button.click()
    assert len(opener.urls) == 1
    assert opener.urls[0].startswith("https://musicbrainz.org/cdtoc/attach?id=")
    assert "toc=1+2+40000+150+20000" in opener.urls[0]
    # The dialog stays open for the rip: pressing it neither accepts nor rejects.
    assert dialog.result() == 0
    dialog.deleteLater()


def test_a_desktop_with_no_browser_shows_the_address(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[str] = []
    monkeypatch.setattr(
        message_boxes,
        "information",
        lambda _parent, _title, text, *a, **k: shown.append(text),
    )
    dialog = UnknownAlbumDialog(submit_url=REAL, open_url=_Opener(accepts=False))
    assert dialog._submit_button is not None
    dialog._submit_button.click()
    assert len(shown) == 1 and REAL in shown[0]
    dialog.deleteLater()


def test_no_address_no_button(qapp: Any) -> None:
    dialog = UnknownAlbumDialog()
    assert not dialog.offers_submit()
    assert dialog.findChild(QLabel, "submitDiscIdExplained") is None
    dialog.deleteLater()


# --- the main window ---------------------------------------------------------


@pytest.fixture()
def window(qapp: QApplication) -> Iterator[Any]:
    built = _make_window(qapp)
    yield built
    for child in built.findChildren(QDialog):
        child.close()
    built.hide()
    stop_window_threads(built)
    built.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _opened(monkeypatch: pytest.MonkeyPatch) -> list[UnknownAlbumDialog]:
    """Every unknown-album window that opened, cancelled as soon as it shows."""
    opened: list[UnknownAlbumDialog] = []

    def _exec(self: UnknownAlbumDialog) -> int:
        opened.append(self)
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(UnknownAlbumDialog, "exec", _exec)
    return opened


def _unknown_disc(window: Any, url: str = REAL) -> None:
    """The window's state after a scan MusicBrainz found no release for."""
    window._remember_disc_facts(dataclasses.replace(_INFO, musicbrainz_submit_url=url))
    window._current_num_tracks = 2
    window._mb_found_no_release_for = window._disc_retries.request


def test_an_unknown_disc_is_offered_its_submit_page(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = _opened(monkeypatch)
    _unknown_disc(window)
    window.open_unknown_album_dialog()
    assert opened and opened[0].offers_submit()
    assert opened[0]._submit_url == REAL


_SPOILS: list[Callable[[Any], object]] = [
    # MusicBrainz has not said "no release" for this scan (lookup out or failed).
    lambda w: setattr(w, "_mb_found_no_release_for", None),
    # A release MusicBrainz gave is loaded.
    lambda w: setattr(w, "_current_release_id", "a-release-musicbrainz-gave"),
    # The disc left the drive.
    lambda w: setattr(w, "_current_num_tracks", 0),
    # A newer scan: the facts are the last disc's.
    lambda w: w._begin_disc_request(),
]


def test_the_spoil_table_is_complete() -> None:
    """Floor: each condition that withholds the offer stays in the table (`tests/test_dynamic_sweeps_declare_a_floor.py`)."""
    assert len(_SPOILS) >= 4


@pytest.mark.parametrize("spoil", _SPOILS)
def test_no_offer_unless_musicbrainz_said_no_for_this_disc(
    window: Any,
    monkeypatch: pytest.MonkeyPatch,
    spoil: Callable[[Any], None],
) -> None:
    opened = _opened(monkeypatch)
    _unknown_disc(window)
    spoil(window)
    window.open_unknown_album_dialog()
    assert opened and not opened[0].offers_submit()


def test_a_bad_address_from_the_ripper_is_not_offered(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = _opened(monkeypatch)
    _unknown_disc(window, url="https://example.com/cdtoc/attach?id=x")
    window.open_unknown_album_dialog()
    assert opened and not opened[0].offers_submit()
