"""A size limit for the cover art embedded in each track (TASKS R210).

What is asserted is what lands in the tracks and on disk, decoded back from the
bytes, not that a resize was requested:

* `cover_resize.fit_for_embed` shrinks the longer side to the limit, keeps the
  shape and a PNG's transparency, never enlarges, and never raises;
* the cover adapter embeds the resized copy, keeps the saved cover file at full
  size, removes its temporary copy, and says so in its result and the report;
* the setting is validated at the boundary (0 or 100 to 10000) and Settings can
  only offer sizes the validator accepts;
* the window reads the limit on the GUI thread and hands it to the post-rip
  daemon, where the resize runs.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from hypothesis import given, settings
from hypothesis import strategies as st
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QColor, QImage
from test_ui_main_window import _make_window

from platterpus import cover_resize, rip_report
from platterpus.adapters import cover_art
from platterpus.config import Config
from platterpus.settings_validation import (
    COVER_ART_MAX_PX_MAX,
    COVER_ART_MAX_PX_MIN,
    cover_art_limit_issues,
    validate_config,
)


def _image_bytes(width: int, height: int, fmt: str, *, alpha: bool = False) -> bytes:
    """A real encoded image of the given size, made with Qt."""
    image = QImage(
        width,
        height,
        QImage.Format.Format_ARGB32 if alpha else QImage.Format.Format_RGB32,
    )
    image.fill(QColor(200, 30, 30, 128 if alpha else 255))
    raw = QByteArray()
    buffer = QBuffer(raw)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, fmt)  # type: ignore[call-overload]  # the runtime takes str
    buffer.close()
    return bytes(raw.data())


def _size_of(data: bytes) -> tuple[int, int]:
    image = QImage.fromData(data)
    assert not image.isNull()
    return image.width(), image.height()


# --- the resize --------------------------------------------------------------


def test_a_large_cover_is_shrunk_to_the_limit_keeping_its_shape(qapp: Any) -> None:
    fitted = cover_resize.fit_for_embed(_image_bytes(3000, 1500, "JPG"), 1000)
    assert fitted.reason == "resized"
    assert fitted.data is not None and fitted.extension == ".jpg"
    assert _size_of(fitted.data) == (1000, 500) == fitted.size
    assert fitted.original == (3000, 1500)
    assert fitted.summary() == "3000×1500 to 1000×500"


def test_a_transparent_png_stays_a_transparent_png(qapp: Any) -> None:
    fitted = cover_resize.fit_for_embed(
        _image_bytes(1600, 1600, "PNG", alpha=True), 800
    )
    assert fitted.data is not None and fitted.extension == ".png"
    image = QImage.fromData(fitted.data)
    assert (image.width(), image.height()) == (800, 800)
    assert image.hasAlphaChannel()
    assert image.pixelColor(10, 10).alpha() < 255


@pytest.mark.parametrize(
    ("data_size", "limit", "reason"),
    [
        ((900, 900), 1000, "within-limit"),
        ((1000, 400), 1000, "within-limit"),
        ((3000, 3000), 0, "no-limit"),
    ],
)
def test_nothing_is_resized_within_the_limit_or_without_one(
    qapp: Any, data_size: tuple[int, int], limit: int, reason: str
) -> None:
    fitted = cover_resize.fit_for_embed(_image_bytes(*data_size, "JPG"), limit)
    assert (fitted.data, fitted.reason) == (None, reason)


def test_bytes_qt_cannot_decode_are_embedded_as_found(qapp: Any) -> None:
    fitted = cover_resize.fit_for_embed(b"\xff\xd8\xff\xe0 not really a jpeg", 500)
    assert (fitted.data, fitted.reason) == (None, "not-decoded")


@settings(max_examples=150, deadline=None)
@given(st.binary(max_size=256), st.integers(min_value=-5, max_value=12000))
def test_the_resize_never_raises(qapp: Any, data: bytes, limit: int) -> None:
    fitted = cover_resize.fit_for_embed(data, limit)
    assert fitted.reason in {
        "resized",
        "no-limit",
        "within-limit",
        "not-decoded",
        "encode-failed",
    }


def test_embed_source_writes_a_hidden_copy_and_discard_removes_only_it(
    qapp: Any, tmp_path: Path
) -> None:
    original = _image_bytes(2400, 2400, "JPG")
    image_path = tmp_path / "cover.jpg"
    image_path.write_bytes(original)
    source, summary = cover_resize.embed_source(image_path, original, 600)
    assert source != image_path and source.name.startswith(".")
    assert _size_of(source.read_bytes()) == (600, 600)
    assert summary == "2400×2400 to 600×600"
    cover_resize.discard_embed_source(source, image_path)
    assert not source.exists()
    assert image_path.read_bytes() == original  # the original is never touched
    cover_resize.discard_embed_source(image_path, image_path)
    assert image_path.exists()  # discarding "the original as source" is a no-op


# --- the adapter: what lands in the tracks and on disk -----------------------


class _DecodingMetaflac:
    """Records the SIZE of every picture embedded, read from the file at embed time."""

    def __init__(self) -> None:
        self.embedded: list[tuple[str, tuple[int, int]]] = []

    def embed_picture(self, flac_path: Path, image_path: Path) -> None:
        self.embedded.append((flac_path.name, _size_of(image_path.read_bytes())))


def _album(tmp_path: Path) -> Path:
    album = tmp_path / "album"
    album.mkdir()
    for name in ("01 - One.flac", "02 - Two.flac"):
        (album / name).write_bytes(b"fLaC")
    return album


def test_the_archive_cover_is_embedded_resized_and_saved_full_size(
    qapp: Any, tmp_path: Path
) -> None:
    album = _album(tmp_path)
    original = _image_bytes(3000, 3000, "JPG")
    flac = _DecodingMetaflac()
    result = cover_art.apply_cover_art(
        album,
        "12345678-90ab-cdef-1234-567890abcdef",
        embed=True,
        save_file=True,
        metaflac=flac,  # type: ignore[arg-type]  # a recording stand-in
        fetcher=lambda _url: original,
        max_embed_px=1000,
    )
    assert [size for _name, size in flac.embedded] == [(1000, 1000), (1000, 1000)]
    assert (album / "cover.jpg").read_bytes() == original
    assert not list(album.glob(".platterpus-embed-cover*"))
    assert result.embed_resized == "3000×3000 to 1000×1000"
    assert "resized from 3000×3000 to 1000×1000" in result.message
    assert rip_report._cover_art(result)["embed_resized"] == result.embed_resized


def test_a_local_cover_is_embedded_resized_too(qapp: Any, tmp_path: Path) -> None:
    album = _album(tmp_path)
    chosen = tmp_path / "scan.png"
    chosen.write_bytes(_image_bytes(2000, 1000, "PNG"))
    flac = _DecodingMetaflac()
    result = cover_art.apply_local_cover_art(
        album,
        chosen,
        embed=True,
        save_file=False,
        metaflac=flac,  # type: ignore[arg-type]  # a recording stand-in
        max_embed_px=500,
    )
    assert [size for _name, size in flac.embedded] == [(500, 250), (500, 250)]
    assert result.embed_resized == "2000×1000 to 500×250"
    assert not list(album.iterdir())[2:]  # only the two tracks are left


def test_without_a_limit_the_found_image_is_embedded_byte_for_byte(
    qapp: Any, tmp_path: Path
) -> None:
    album = _album(tmp_path)
    original = _image_bytes(3000, 3000, "JPG")
    seen: list[bytes] = []

    class _Bytes:
        def embed_picture(self, _flac: Path, image_path: Path) -> None:
            seen.append(image_path.read_bytes())

    result = cover_art.apply_cover_art(
        album,
        "12345678-90ab-cdef-1234-567890abcdef",
        embed=True,
        save_file=False,
        metaflac=_Bytes(),  # type: ignore[arg-type]  # a recording stand-in
        fetcher=lambda _url: original,
    )
    assert seen == [original, original]
    assert result.embed_resized == ""
    assert rip_report._cover_art(result)["embed_resized"] is None


# --- the setting -------------------------------------------------------------


@pytest.mark.parametrize("value", [0, COVER_ART_MAX_PX_MIN, 1000, COVER_ART_MAX_PX_MAX])
def test_valid_limits_pass(value: int) -> None:
    assert cover_art_limit_issues(value) == []


@pytest.mark.parametrize(
    "value",
    [-1, 1, COVER_ART_MAX_PX_MIN - 1, COVER_ART_MAX_PX_MAX + 1, True, "500", 5.0],
)
def test_invalid_limits_are_refused_with_a_specific_message(value: object) -> None:
    issues = cover_art_limit_issues(value)
    assert len(issues) == 1 and issues[0].field == "cover_art_max_px"
    assert "Embedded cover art size" in issues[0].message


def test_the_config_validator_runs_the_rule() -> None:
    bad = dataclasses.replace(Config(), cover_art_max_px=50)
    assert any(i.field == "cover_art_max_px" for i in validate_config(bad))
    assert not any(i.field == "cover_art_max_px" for i in validate_config(Config()))


def test_settings_offers_only_sizes_the_validator_accepts() -> None:
    values = [value for _label, value in cover_resize.SIZE_CHOICES]
    assert values[0] == 0 == Config().cover_art_max_px  # off is first, and the default
    assert all(cover_art_limit_issues(v) == [] for v in values)


def test_the_settings_control_round_trips_and_keeps_a_hand_edited_size(
    qapp: Any,
) -> None:
    from platterpus.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(dataclasses.replace(Config(), cover_art_max_px=1200))
    assert dialog.to_config().cover_art_max_px == 1200
    dialog.deleteLater()
    odd = SettingsDialog(dataclasses.replace(Config(), cover_art_max_px=750))
    assert odd.to_config().cover_art_max_px == 750  # shown as its own entry
    assert "config.toml" in odd._cover_art_size_combo.currentText()
    odd.deleteLater()


# --- the window: the limit reaches the post-rip daemon -----------------------


def test_the_window_hands_the_limit_to_the_post_rip_work(
    qapp: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, Any]] = []

    def _record(*_args: Any, **kwargs: Any) -> cover_art.CoverArtResult:
        seen.append(kwargs)
        return cover_art.CoverArtResult()

    monkeypatch.setattr(cover_art, "apply_cover_art", _record)
    window = _make_window(
        qapp, config=dataclasses.replace(Config(), cover_art_max_px=800)
    )
    try:
        window._start_post_rip_processing(
            _album(tmp_path),
            tag=False,
            launch_picard=False,
            release_id="12345678-90ab-cdef-1234-567890abcdef",
            embed=True,
            save_file=False,
        )
        assert window._post_rip_thread is not None
        window._post_rip_thread.join(timeout=10)
    finally:
        stop_window_threads(window)
        window.deleteLater()
    assert [kw.get("max_embed_px") for kw in seen] == [800]
