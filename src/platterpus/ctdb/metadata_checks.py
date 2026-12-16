# SPDX-License-Identifier: GPL-3.0-only
"""The checks every field of CTDB's album answer passes before it is kept (TASKS R209).

CTDB's answer is external input (Critical rule 12), over plain HTTP
(``adapters/ctdb_client.CTDB_SCHEME`` says why), so a value in it is a claim, not
a fact. These are the pure, testable functions ``ctdb/metadata.py`` runs at that
boundary (CLAUDE.md: inputs are validated by pure functions):

* :func:`clean_text`: a title or name is kept only with no control character and
  no longer than :data:`MAX_TEXT`. A control character would end a tag line or
  hide text in a label; a longer value is not a title.
* :func:`archive_image_url`: a cover link is kept only in the Cover Art Archive's
  own shape, which is the only shape CTDB's live answer used on 2026-12-16 (26
  of 26 links, ``tests/fixtures/ctdb_metadata_police_classics_extensive.xml``)
  and the one the server writes for a MusicBrainz release
  (``cuetools-database/phpctdb/ctdb.php:912-913``). A link is an instruction to
  fetch, and an answer naming another host (or ``file://``) would otherwise be
  followed: the reason ``adapters/cover_art.image_url_is_ours`` exists. ``http``
  becomes ``https``, as every other Cover Art Archive request of ours is.

Each never raises: ``tests/test_ctdb_metadata.py``.
"""

from __future__ import annotations

import re
from typing import Final

#: The longest text kept. A real album or track title is far shorter; a longer
#: value is not a title, and keeping it would only stretch the dialog.
MAX_TEXT: Final[int] = 300

#: A MusicBrainz ID, lower-case as MusicBrainz and CTDB write it. A literal, so
#: ``tests/test_regex_bounded_time.py``'s sweep can time it.
UUID: Final[re.Pattern[str]] = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.ASCII
)

#: A Cover Art Archive image link as the server writes them (``ctdb.php:912-913``):
#: the release, the image number, and an optional thumbnail size.
_ARCHIVE_IMAGE: Final[re.Pattern[str]] = re.compile(
    r"https?://coverartarchive\.org/release/"
    r"(?P<mbid>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/"
    r"(?P<image>[0-9]{1,20})(?P<size>-(?:250|500|1200))?\.jpg",
    re.ASCII,
)

#: The longest link looked at; an archive link is about 100 characters.
_MAX_LINK: Final[int] = 200


def clean_text(value: object) -> str | None:
    """``value`` stripped when it may be shown and written as a tag; else None.

    "" for an absent value. None (refused) for a non-string, a value with a
    control character, or one longer than :data:`MAX_TEXT`. Never raises.
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) > MAX_TEXT:
        return None
    if any(ord(ch) < 0x20 or 0x7F <= ord(ch) < 0xA0 for ch in text):
        return None
    return text


def archive_image_url(value: object) -> str:
    """``value`` as an https Cover Art Archive image link, or "" when it is not one.

    Only the archive's own link shape is kept: any other host or path is refused.
    Never raises.
    """
    if not isinstance(value, str) or len(value) > _MAX_LINK:
        return ""
    match = _ARCHIVE_IMAGE.fullmatch(value.strip())
    if match is None:
        return ""
    size = match["size"] or ""
    return (
        f"https://coverartarchive.org/release/{match['mbid']}/"
        f"{match['image']}{size}.jpg"
    )
