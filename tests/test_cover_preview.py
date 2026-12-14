"""The front cover shown before the rip (TASKS R350, the owner's word of 2026-12-12).

*"a panel to see the album art ... so people can verify it is what they expected
vs what is on the cover of the cd"*. The app fetched and embedded the front cover
after every rip and showed it nowhere. These tests hold the three halves:

* ``cover_preview``: the words (where the cover came from, or why there is none,
  then what the rip does with it), the plan (the rip's own decision), and the
  loading, through the Cover Art Archive adapter at preview size;
* the disc panel: a thumbnail, its line, *Set cover art from file…* beside it, and
  a larger view that is a window, not a modal dialog;
* the window: the load runs OFF the GUI thread, a late answer for a disc the
  person moved away from is dropped, and choosing a file updates the thumbnail.

Every image here is a few pixels, made by the test (Critical rule #8: no
copyrighted media, not even a cover, ever enters the repository).
"""

from __future__ import annotations

import threading
import urllib.error
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QDialog
from test_ui_main_window import _detail, _make_window

from platterpus import cover_preview
from platterpus.adapters import cover_art
from platterpus.config import Config
from platterpus.ui.disc_info_panel import DiscInfoPanel

MBID = "11111111-2222-3333-4444-555555555555"


def _png(width: int = 8, height: int = 6) -> bytes:
    """A tiny, made-here PNG: a solid colour, nobody's artwork."""
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(200, 30, 30))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    buffer.close()
    return bytes(data.data())


# --- The plan: the rip's own decision ----------------------------------------


@pytest.mark.parametrize(
    ("mode", "release", "manual", "expected"),
    [
        ("embed", MBID, "", (True, False)),
        ("file", MBID, "", (False, True)),
        ("complete", MBID, "", (True, True)),
        ("", MBID, "", (False, False)),
        # A file the person chose is always used: embedded even with art off,
        # and on an unidentified disc (no release), as the rip does.
        ("", MBID, "/x/cover.png", (True, False)),
        ("embed", "", "/x/cover.png", (True, False)),
        ("complete", MBID, "/x/cover.png", (True, True)),
    ],
)
def test_the_plan_is_the_rips_own_decision(
    mode: str, release: str, manual: str, expected: tuple[bool, bool]
) -> None:
    assert cover_preview.planned_actions(mode, release, manual) == expected


def test_each_plan_has_its_own_words() -> None:
    sentences = {
        cover_preview.plan_sentence(embed, save)
        for embed in (True, False)
        for save in (True, False)
    }
    assert len(sentences) == 4
    assert "embedded in each track" in cover_preview.plan_sentence(True, False)
    assert "saved beside" in cover_preview.plan_sentence(False, True)


def test_no_picture_promises_no_plan() -> None:
    """A caption for a cover that is not there says why, and nothing the rip
    cannot do with it."""
    missing = cover_preview.CoverImage("archive", False, "ⓘ No cover: x.")
    assert cover_preview.caption(missing, True, True) == "ⓘ No cover: x."
    found = cover_preview.CoverImage("archive", True, "✓ From y.")
    assert cover_preview.caption(found, True, False).startswith("✓ From y. At the rip")


# --- Loading, through the adapter, at preview size ---------------------------


def test_the_archive_is_asked_for_its_500_pixel_copy_and_the_cover_decodes() -> None:
    asked: list[str] = []

    def fetch(url: str) -> bytes:
        asked.append(url)
        return _png(800, 600)

    image = cover_preview.load_from_archive(MBID, fetcher=fetch)
    assert asked == [cover_art.PREVIEW_URL_TEMPLATE.format(mbid=MBID)]
    assert image.found and image.source == cover_preview.SOURCE_ARCHIVE
    assert image.sentence.startswith("✓") and MBID in image.sentence
    assert "Cover Art Archive" in image.sentence
    assert image.pixels == (800, 600)
    assert image.thumbnail is not None
    assert max(image.thumbnail.width(), image.thumbnail.height()) == (
        cover_preview.THUMBNAIL_PX
    )


def test_a_missing_500_pixel_copy_is_asked_again_at_full_size() -> None:
    """A 404 on the copy is not proof the release has no cover."""
    asked: list[str] = []

    def fetch(url: str) -> bytes:
        asked.append(url)
        if url.endswith("-500"):
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)  # type: ignore[arg-type]  # headers unused
        return _png()

    image = cover_preview.load_from_archive(MBID, fetcher=fetch)
    assert asked[-1] == cover_art.COVER_URL_TEMPLATE.format(mbid=MBID)
    assert image.found


def _archive_answer(kind: str) -> Any:
    """A stand-in archive giving one way of having no cover, by its name."""

    def fetch(url: str) -> bytes:
        if kind == "404":
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)  # type: ignore[arg-type]  # headers unused
        if kind == "network":
            raise OSError("no route to host")
        return b"<html>not an image</html>"

    return fetch


# Literal cases (`tests/test_dynamic_sweeps_declare_a_floor.py`): the stand-in is
# built inside the test from the case's name, so the population cannot be empty.
@pytest.mark.parametrize(
    ("kind", "mark", "words"),
    [
        ("404", "ⓘ", "has none for MusicBrainz release"),
        ("network", "⚠", "Could not reach"),
        ("not-image", "⚠", "not a usable image"),
    ],
)
def test_each_way_of_having_no_cover_is_said_differently(
    kind: str, mark: str, words: str
) -> None:
    """'The release has none' and 'we could not ask' are different facts, each
    marked, never colour alone."""
    image = cover_preview.load_from_archive(MBID, fetcher=_archive_answer(kind))
    assert not image.found and image.thumbnail is None
    assert image.sentence.startswith(mark), image.sentence
    assert words in image.sentence


def test_a_file_of_your_own_shows_its_name_and_size(tmp_path: Path) -> None:
    path = tmp_path / "mine.png"
    path.write_bytes(_png(30, 20))
    image = cover_preview.load_from_file(str(path))
    assert image.found and image.source == cover_preview.SOURCE_FILE
    assert "mine.png" in image.sentence and "30 × 20 pixels" in image.sentence


def test_a_file_that_is_not_an_image_or_not_there_is_said(tmp_path: Path) -> None:
    text = tmp_path / "notes.png"
    text.write_text("not a picture")
    assert cover_preview.load_from_file(str(text)).sentence.startswith("⚠")
    gone = cover_preview.load_from_file(str(tmp_path / "gone.png"))
    assert not gone.found and gone.sentence.startswith("⚠")


# --- The panel ----------------------------------------------------------------


def test_the_panel_shows_the_cover_its_line_and_the_file_button(
    qapp: QApplication,
) -> None:
    panel = DiscInfoPanel()
    thumb = panel.cover_thumbnail()
    # No cover yet: said in words on the button, and nothing to enlarge.
    assert not thumb.isEnabled() and thumb.text() == "No cover"
    assert panel._cover_value.textFormat() == Qt.TextFormat.PlainText
    assert panel._cover_value.accessibleName() == "Cover art"
    assert thumb.accessibleName() == "Front cover"
    assert thumb.width() >= 24 and thumb.height() >= 24
    assert panel._cover_button.text() == "Set cover art from file…"

    image = cover_preview.decode(_png(40, 40))
    panel.set_cover(image[0], image[1], "✓ Front cover from your file a.png.")
    assert thumb.isEnabled() and thumb.has_cover()
    assert panel.cover_caption() == "✓ Front cover from your file a.png."
    # A disc that goes takes its cover with it.
    panel.clear_disc_state(keep_drive_rows=True)
    assert not thumb.has_cover() and panel.cover_caption() == "—"
    panel.deleteLater()


def test_the_file_button_asks_the_window(qapp: QApplication) -> None:
    panel = DiscInfoPanel()
    asked: list[bool] = []
    panel.cover_from_file_requested.connect(lambda: asked.append(True))
    panel._cover_button.click()
    assert asked == [True]
    panel.deleteLater()


def test_pressing_the_thumbnail_opens_a_window_not_a_modal_dialog(
    qapp: QApplication,
) -> None:
    panel = DiscInfoPanel()
    thumbnail, large, _pixels = cover_preview.decode(_png(50, 50))
    panel.set_cover(thumbnail, large, "✓ Front cover from your file b.png.")
    panel.cover_thumbnail().click()
    viewer = panel.cover_thumbnail().viewer()
    assert viewer is not None and viewer.isVisible()
    assert not viewer.isModal()
    assert isinstance(viewer, QDialog) and QApplication.activeModalWidget() is None
    assert viewer.caption_text() == "✓ Front cover from your file b.png."
    # Pressing again raises the same window rather than opening a second.
    panel.cover_thumbnail().click()
    assert panel.cover_thumbnail().viewer() is viewer
    viewer.close()
    panel.deleteLater()


def test_no_cover_is_drawn_while_a_script_runs(qapp: QApplication) -> None:
    """KDD-42 W5 and Critical rule #8: a scripted run photographs the app (the
    walkthrough's pictures ship; an acceptance run's screenshots are filed on
    the evidence branch), and a disc's cover is its label's copyright. While a
    script runs, the thumbnail and the larger view paint a placeholder, at
    paint time, so a cover shown before the run started is hidden too."""
    from platterpus.ui.dialogs import quiet_presentation

    cover = QColor(30, 90, 160)
    panel = DiscInfoPanel()
    thumbnail, large, _pixels = cover_preview.decode(_png(64, 64))
    panel.set_cover(thumbnail, large, "✓ Front cover from your file c.png.")
    thumb = panel.cover_thumbnail()
    middle = (thumb.width() // 2, thumb.height() // 2)

    def shows_the_cover() -> bool:
        pixel = thumb.grab().toImage().pixelColor(*middle)
        return abs(pixel.red() - 200) < 30 and pixel.green() < 80

    assert shows_the_cover(), "the premise: outside a run the cover is drawn"
    thumb.click()
    viewer = thumb.viewer()
    assert viewer is not None
    quiet_presentation.present_quietly(True)
    try:
        assert not shows_the_cover(), "a scripted run's capture holds the cover"
        picture = viewer._picture.grab().toImage()
        centre = picture.pixelColor(picture.width() // 2, picture.height() // 2)
        assert centre != cover and not (abs(centre.red() - 200) < 30), centre
    finally:
        quiet_presentation.present_quietly(False)
    assert shows_the_cover()
    viewer.close()
    panel.deleteLater()


# --- The window ---------------------------------------------------------------


@pytest.fixture()
def window(qapp: QApplication) -> Generator[Any]:
    made = _make_window(qapp)
    yield made
    stop_window_threads(made)
    made.deleteLater()


def test_the_window_loads_the_cover_off_the_gui_thread(
    window: Any, monkeypatch: pytest.MonkeyPatch, process_until: Any
) -> None:
    """REGRESSION (R350): a release loads, and its cover appears, fetched on a
    worker thread, never the GUI thread."""
    threads: list[threading.Thread] = []
    real = cover_preview.load_from_archive
    data = _png()

    def load(release_id: str, fetcher: Any = None) -> cover_preview.CoverImage:
        threads.append(threading.current_thread())
        return real(release_id, fetcher=lambda _u: data)

    monkeypatch.setattr(cover_preview, "load_from_archive", load)
    window._current_release_id = MBID
    window._refresh_cover_preview()
    panel = window._disc_info_panel
    assert process_until(lambda: panel.cover_thumbnail().has_cover())
    assert threads and threads[0] is not threading.main_thread()
    assert MBID in panel.cover_caption()
    assert "embedded in each track" in panel.cover_caption()


def test_the_release_loading_shows_its_cover(
    window: Any, monkeypatch: pytest.MonkeyPatch, process_until: Any
) -> None:
    """The wiring: a release chosen for the disc puts its cover in the panel,
    through the same slot every lookup, pick and hand-found release goes through."""
    real = cover_preview.load_from_archive
    data = _png()
    monkeypatch.setattr(
        cover_preview,
        "load_from_archive",
        lambda release_id, fetcher=None: real(release_id, fetcher=lambda _u: data),
    )
    window._current_disc_id = "disc-1"
    window._on_mb_release_detail("disc-1", _detail())
    panel = window._disc_info_panel
    assert process_until(lambda: panel.cover_thumbnail().has_cover())
    assert "some-mbid" in panel.cover_caption()


def test_a_late_cover_for_a_disc_already_gone_is_dropped(
    window: Any, monkeypatch: pytest.MonkeyPatch, process_until: Any
) -> None:
    """The wrong-album guard: an answer for a release no longer on screen lands
    and is not shown."""
    release = threading.Event()
    real = cover_preview.load_from_archive
    data = _png()

    def slow(release_id: str, fetcher: Any = None) -> cover_preview.CoverImage:
        release.wait(5)
        return real(release_id, fetcher=lambda _u: data)

    monkeypatch.setattr(cover_preview, "load_from_archive", slow)
    window._current_release_id = MBID
    window._refresh_cover_preview()
    window._current_release_id = ""  # the disc went before the cover arrived
    window._disc_info_panel.clear_disc_state(keep_drive_rows=True)
    release.set()
    assert process_until(lambda: not window._cover_pending)
    assert not window._disc_info_panel.cover_thumbnail().has_cover()


def test_choosing_a_file_updates_the_thumbnail(
    window: Any, monkeypatch: pytest.MonkeyPatch, process_until: Any, tmp_path: Path
) -> None:
    """Set cover art from file… shows the chosen image beside the line."""
    from PySide6.QtWidgets import QFileDialog

    path = tmp_path / "chosen.png"
    path.write_bytes(_png(12, 12))
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(path), "")
    )
    window._disc_info_panel._cover_button.click()
    panel = window._disc_info_panel
    assert process_until(lambda: panel.cover_thumbnail().has_cover())
    assert window._manual_cover_path == str(path)
    assert "chosen.png" in panel.cover_caption()


def test_with_cover_art_off_nothing_is_fetched_and_it_says_so(
    qapp: QApplication, cover_art_requests: list[str]
) -> None:
    made = _make_window(qapp, config=Config(cover_art=""))
    try:
        made._current_release_id = MBID
        made._refresh_cover_preview()
        assert "off in Settings" in made._disc_info_panel.cover_caption()
        assert made._cover_thread is None and not cover_art_requests
    finally:
        stop_window_threads(made)
        made.deleteLater()


def test_with_no_release_it_says_why_there_is_no_cover(window: Any) -> None:
    window._current_release_id = ""
    window._refresh_cover_preview()
    assert "no MusicBrainz release" in window._disc_info_panel.cover_caption()
