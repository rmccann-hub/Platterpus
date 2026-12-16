"""The front cover, before the rip: what to show, and the words that go with it.

**Why this exists** (the owner, 2026-12-12, TASKS R350: *"a panel to see the album
art ... so people can verify it is what they expected vs what is on the cover of
the cd"*). The app fetched and embedded the front cover after every rip and showed
it nowhere, so a wrong cover was found in the music library, not in the app. The
disc panel now shows it as soon as the release loads. This module is the part of
that with no window in it:

* **What will happen to the cover at the rip** (:func:`planned_actions`), the same
  decision the rip makes, from the same function (`cover_art.plan_actions`) and
  the same rule for a file the user chose (it is always used, so it is embedded
  even with cover art off).
* **Loading the picture** (:func:`load_from_archive`, :func:`load_from_file`):
  run on a worker thread, never the GUI thread, because one is a network fetch
  and both decode an image. Each returns a :class:`CoverImage` and never raises.
* **The words** (:func:`caption`): where the cover came from (the Cover Art
  Archive and which release, or your file), or why there is none, then what the
  rip will do with it. A status is never colour alone: each sentence that
  reports a problem starts with its ``⚠`` or ``ⓘ``.

The decoding uses Qt's ``QImage``, which is safe off the GUI thread (``QPixmap``
is not; the panel turns the image into one on the GUI thread).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QImage

from platterpus.adapters import cover_art

log = logging.getLogger(__name__)

#: The thumbnail's longest side, in pixels: twice the 96 px the panel shows it
#: at, so it stays sharp on a 2x screen.
THUMBNAIL_PX: Final[int] = 192
#: The enlarged view's longest side. A file the user chose can be 3000 pixels;
#: the view never needs more than this, and the worker scales it, not the GUI.
LARGE_PX: Final[int] = 1000

#: Where a picture came from.
SOURCE_ARCHIVE: Final[str] = "archive"
SOURCE_FILE: Final[str] = "file"
SOURCE_NONE: Final[str] = "none"


@dataclass(frozen=True)
class CoverImage:
    """One loaded (or not loaded) front cover, ready for the panel.

    ``found`` is True when there is a picture to show. ``sentence`` says where
    it came from, or why there is none, in words a person can act on.
    ``thumbnail`` and ``large`` are scaled copies (``None`` without a picture);
    ``pixels`` is the decoded picture's own ``(width, height)``.
    ``archive_has_none`` is True only for the archive's own "no cover for this
    release" (HTTP 404), the answer that makes CTDB's cover worth offering (R209).
    """

    source: str
    found: bool
    sentence: str
    thumbnail: QImage | None = None
    large: QImage | None = None
    pixels: tuple[int, int] | None = None
    archive_has_none: bool = False


def planned_actions(mode: str, release_id: str, manual_path: str) -> tuple[bool, bool]:
    """``(embed, save_file)``: what the rip will do with the front cover.

    The rip's own decision (`main_window_rip`, where the post-rip steps are
    chosen): `cover_art.plan_actions` for the Settings mode, and a file the user
    chose is embedded even when the mode says neither, because an explicit
    choice is always honoured. Pure.
    """
    embed, save_file = cover_art.plan_actions(mode, False, release_id)
    if manual_path and not (embed or save_file):
        embed = True
    return embed, save_file


def plan_sentence(embed: bool, save_file: bool) -> str:
    """What the rip will do with the cover, in one sentence. Pure."""
    if embed and save_file:
        return "At the rip it is embedded in each track and saved beside them."
    if embed:
        return "At the rip it is embedded in each track."
    if save_file:
        return "At the rip it is saved beside the tracks as a cover file."
    return "Cover art is off in Settings, so the rip neither embeds nor saves it."


def caption(image: CoverImage | None, embed: bool, save_file: bool) -> str:
    """The panel's line: where the cover is from, then what the rip does with it.

    With no picture, only the why: a plan for a cover that is not there would
    promise something the rip cannot do. Pure.
    """
    if image is None:
        return ""
    if not image.found:
        return image.sentence
    return f"{image.sentence} {plan_sentence(embed, save_file)}"


def no_release_sentence() -> str:
    """The line while no MusicBrainz release is chosen for the disc."""
    return (
        "ⓘ No cover yet: no MusicBrainz release is chosen for this disc, so none is "
        "looked up. Set cover art from file… uses an image of your own."
    )


def cover_off_sentence() -> str:
    """The line when Settings turn cover art off and no file was chosen."""
    return (
        "ⓘ Cover art is off in Settings (Cover art: Don't fetch), so no cover is "
        "looked up or embedded. Set cover art from file… still uses one you choose."
    )


def decode(data: bytes) -> tuple[QImage | None, QImage | None, tuple[int, int] | None]:
    """``(thumbnail, large, pixels)`` from image bytes; all ``None`` if undecodable.

    Never raises: ``QImage.loadFromData`` reports a failure as ``False``.
    """
    image = QImage()
    if not data or not image.loadFromData(QByteArray(data)) or image.isNull():
        return None, None, None
    pixels = (image.width(), image.height())
    return _fit(image, THUMBNAIL_PX), _fit(image, LARGE_PX), pixels


def _fit(image: QImage, longest: int) -> QImage:
    """``image`` scaled down so its longest side is at most ``longest``."""
    if max(image.width(), image.height()) <= longest:
        return image
    return image.scaled(
        longest,
        longest,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def load_from_archive(
    release_id: str, fetcher: cover_art.Fetcher | None = None
) -> CoverImage:
    """Fetch and decode the release's front cover (WORKER THREAD). Never raises.

    Through the Cover Art Archive adapter (Critical rule #1), at preview size.
    Each way of coming back empty is its own sentence, because "the release has
    no cover" and "we could not ask" are different facts (`cover_art`'s
    ``_NO_ART_MESSAGES`` says why that matters).
    """
    mbid = (release_id or "").strip()
    data, reason, detail = cover_art.fetch_front_cover_preview(mbid, fetcher=fetcher)
    if data is None:
        log.info("cover preview for %r: none (%s; %s)", mbid, reason, detail or "-")
        return CoverImage(
            SOURCE_ARCHIVE,
            False,
            _archive_miss(mbid, reason, detail),
            archive_has_none=reason == "404",
        )
    thumbnail, large, pixels = decode(data)
    if thumbnail is None:
        log.warning(
            "cover preview for %r: %d bytes Qt could not decode", mbid, len(data)
        )
        return CoverImage(
            SOURCE_ARCHIVE,
            False,
            "⚠ The Cover Art Archive sent a cover for release "
            f"{mbid} that could not be shown here; the rip still uses it.",
        )
    return CoverImage(
        SOURCE_ARCHIVE,
        True,
        f"✓ Front cover from the Cover Art Archive, MusicBrainz release {mbid}.",
        thumbnail,
        large,
        pixels,
    )


def _archive_miss(mbid: str, reason: str, detail: str) -> str:
    """Why the archive gave no picture, as the panel says it."""
    if reason == "404":
        return (
            f"ⓘ No cover: the Cover Art Archive has none for MusicBrainz release "
            f"{mbid}. Set cover art from file… uses an image of your own."
        )
    if reason == "network":
        return (
            "⚠ Could not reach the Cover Art Archive, so the cover cannot be shown; "
            f"the rip asks again ({detail or 'no answer'})."
        )
    return (
        f"⚠ The Cover Art Archive's answer for release {mbid} was not a usable "
        f"image ({detail or reason})."
    )


def load_from_file(path: str, ctdb_source: str = "") -> CoverImage:
    """Read and decode an image the user chose (WORKER THREAD). Never raises.

    ``ctdb_source`` names where CTDB's cover came from when the person took it
    with *Use CTDB's cover* (R209), so the panel does not call it their file.
    """
    name = Path(path).name
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        log.warning("cover preview: could not read %s: %s", path, exc)
        return CoverImage(
            SOURCE_FILE, False, f"⚠ Your file {name} could not be read: {exc}"
        )
    if not cover_art.image_extension(data):
        return CoverImage(
            SOURCE_FILE, False, f"⚠ Your file {name} is not a JPEG, PNG or GIF image."
        )
    thumbnail, large, pixels = decode(data)
    if thumbnail is None or pixels is None:
        return CoverImage(
            SOURCE_FILE,
            False,
            f"⚠ Your file {name} could not be shown here; the rip still uses it.",
        )
    width, height = pixels
    origin = (
        f"CTDB, {ctdb_source}, chosen by you" if ctdb_source else f"your file {name}"
    )
    return CoverImage(
        SOURCE_FILE,
        True,
        f"✓ Front cover from {origin} ({width} × {height} pixels).",
        thumbnail,
        large,
        pixels,
    )
