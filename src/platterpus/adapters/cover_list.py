# SPDX-License-Identifier: GPL-3.0-only
"""Which of a release's pictures are asked for: the archive's list, read and walked.

The Cover Art Archive has one address for a release's front cover and none for its back
cover or its booklet. Those are named in a list (JSON), which a server wrote, so nothing
in it is trusted: any shape may arrive, and an address in it is followed only on the
archive's own hosts. Split out of ``cover_art.py`` (2026-12-28, TASKS R512) when the
pictures came to be asked for from two places: while the disc is read, and after.

Never raises on anything the archive answers (``tests/test_server_answers_never_raise``).
"""

from __future__ import annotations

import json
import logging
import urllib.parse
from collections.abc import Callable

from platterpus import diagnostics
from platterpus.adapters.cover_retry import FETCH_ERRORS

log = logging.getLogger(__name__)

# The typed-image manifest (JSON): lists every image for a release with its
# `types` (Front / Back / Booklet / …) and full-size `image` URL. Used to grab
# the back cover and booklet scans, which have no single-shot shortcut like
# `/front` for booklets.
MANIFEST_URL_TEMPLATE: str = "https://coverartarchive.org/release/{mbid}"

#: The most back-cover and booklet images one release's manifest may make us
#: fetch. A real booklet runs to a few dozen pages; the file names are numbered
#: to two digits. A manifest naming more is cut here and the cut is logged.
MAX_EXTRA_IMAGES: int = 60

#: Hosts the Cover Art Archive serves its images from: its own, and the Internet
#: Archive that stores them (an image URL redirects there).
_IMAGE_HOSTS: tuple[str, ...] = ("coverartarchive.org", "archive.org")


def image_url_is_ours(url: str) -> bool:
    """True for an ``http(s)`` URL on the Cover Art Archive's own hosts.

    The manifest NAMES the URLs we then fetch, so a URL in it is an instruction
    from a server, not a fact. ``urllib`` follows ``file://`` and any host, so an
    answer naming ``file:///…`` or a machine on the user's own network would have
    been fetched (peer review 2.8, 2026-10-26). Never raises.
    """
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme in ("http", "https") and any(
        host == ours or host.endswith("." + ours) for ours in _IMAGE_HOSTS
    )


def _manifest_images(raw: bytes) -> list[dict[str, object]]:
    """The image entries of a Cover Art Archive manifest, or ``[]``. Never raises.

    The manifest is a server's answer: any shape is possible, and every one that is
    not ``{"images": [ {…}, … ]}`` is no images rather than an exception out of a
    function documented never to raise (a non-list ``images``, or a document nested
    deeper than the interpreter allows, both raised until 2026-10-26).
    """
    try:
        manifest = json.loads(raw)
    except (ValueError, RecursionError, TypeError) as exc:
        log.info("cover-art manifest unreadable: %s", type(exc).__name__)
        return []
    images = manifest.get("images") if isinstance(manifest, dict) else None
    if not isinstance(images, list):
        return []
    return [img for img in images if isinstance(img, dict)]


def each_additional_cover(
    list_url: str,
    *,
    get: Callable[[str], bytes],
    there: Callable[[str], bool],
    keep: Callable[[str, bytes], bool],
) -> None:
    """Ask for a release's list of pictures, then for its back cover and booklet.

    The one place that says which pictures are asked for and in which order, for
    ``cover_art.save_additional_covers`` and for the asking ahead (``cover_ahead``,
    TASKS R512). ``get`` fetches an address, or raises one of ``FETCH_ERRORS``.
    ``there`` says a picture by that name (``back``, ``booklet-01``) is not wanted.
    ``keep`` takes the name and what arrived, and says whether it is a picture that
    could be kept; a back cover that is not is asked for under the next back cover's
    address, when the list has one.
    """
    try:
        raw = get(list_url)
    except FETCH_ERRORS as e:
        log.info("cover-art manifest fetch failed (%s): %s", list_url, e)
        return
    images = _manifest_images(raw)

    have_back = False
    booklet_n = 0
    fetches = 0
    for img in images:
        raw_types = img.get("types")
        types = (
            [t.lower() for t in raw_types if isinstance(t, str)]
            if isinstance(raw_types, list)
            else []
        )
        image_url = img.get("image")
        if not isinstance(image_url, str) or not image_url:
            continue
        if not image_url_is_ours(image_url):
            log.warning(
                "cover-art manifest %s named an image off the archive's hosts; "
                "not fetched: %r",
                list_url,
                diagnostics.bounded_chars(image_url, head=160, tail=40),
            )
            continue
        if "back" in types and not have_back:
            stem = "back"
        elif "booklet" in types:
            booklet_n += 1
            stem = f"booklet-{booklet_n:02d}"
        else:
            continue
        if there(stem):
            have_back = have_back or stem == "back"
            continue
        if fetches >= MAX_EXTRA_IMAGES:
            log.warning(
                "cover-art manifest %s names more than %d back/booklet images; "
                "fetched the first %d",
                list_url,
                MAX_EXTRA_IMAGES,
                MAX_EXTRA_IMAGES,
            )
            break
        fetches += 1
        try:
            data = get(image_url)
        except FETCH_ERRORS as exc:
            log.info("cover image fetch failed (%s) of %s: %s", stem, list_url, exc)
            continue
        if keep(stem, data) and stem == "back":
            have_back = True
