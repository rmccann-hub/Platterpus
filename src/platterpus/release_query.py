# SPDX-License-Identifier: GPL-3.0-only
"""What a person types to find a release by hand, checked before it is sent (TASKS R207).

**What it is for (parity, after dBpoweramp, XLD and Sound Juicer).** A disc
MusicBrainz cannot match by its disc ID can still be on MusicBrainz: a pressing
whose disc ID nobody has attached yet, or a release entered from the case. The
*Find the release by hand* window (``ui/find_release_dialog.py``) offers three
ways to name it, and this module checks each one at the boundary, before any of
it reaches MusicBrainz (CLAUDE.md: validate every input, in a pure function, with
a visible, specific error and a log line):

* **artist and album words** (:func:`read_text_search`): either may be empty, not
  both; each at most :data:`MAX_WORDS_CHARS` characters, with no control
  characters, runs of spaces folded to one;
* **a MusicBrainz release link or its ID** (:func:`read_release_link`): the page
  address of one release (``https://musicbrainz.org/release/<id>``, with or
  without the scheme, ``www.`` or ``beta.``, and with anything after the ID), or
  the bare ID. A link to anything else on MusicBrainz (a release group, an
  artist, a recording) is refused with what to do instead; a link to another
  site is refused by name (Discogs is not asked: it would need a new dependency
  and the owner's word, TASKS R207);
* **a barcode** (:func:`read_barcode`): the digits under the bars on the case, a
  12-digit UPC-A, a 13-digit EAN-13 or an 8-digit EAN-8, spaces and hyphens
  allowed between groups, its last digit checked as the GS1 check digit, so a
  mistyped digit is caught here, not by an empty answer.

Each reader returns its value, or :class:`Rejected` with the sentence to show,
never raises (a hypothesis property, ``tests/test_release_query.py``), and logs a
refusal with a bounded copy of what was typed. A barcode carries more than one
form because MusicBrainz stores it as entered: one UPC may be on file as its 12
digits or as the EAN-13 with a leading 0, and the adapter asks for either.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

#: The longest artist or album text taken. Real titles run far shorter; a longer
#: one is a paste of something else, and MusicBrainz's search would only drown.
MAX_WORDS_CHARS: Final[int] = 200

#: The longest link taken. A release page's address is under 100 characters; this
#: leaves room for a query string a browser adds, and refuses a pasted page.
MAX_LINK_CHARS: Final[int] = 2048

#: How many characters of a refused input the log line keeps.
_LOGGED_CHARS: Final[int] = 80

#: A MusicBrainz ID: a UUID, hexadecimal, ASCII only.
_MBID: Final[re.Pattern[str]] = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.ASCII | re.IGNORECASE,
)

#: The hosts a release link may name. ``beta.`` serves the same database.
_MB_HOSTS: Final[frozenset[str]] = frozenset(
    {"musicbrainz.org", "www.musicbrainz.org", "beta.musicbrainz.org"}
)

#: What a MusicBrainz page's first path part names, for a link to something that
#: is not a release: the words used in the refusal.
_OTHER_ENTITIES: Final[dict[str, str]] = {
    "release-group": "a release group",
    "artist": "an artist",
    "recording": "a recording",
    "work": "a work",
    "label": "a label",
    "cdtoc": "a disc ID",
    "track": "a track",
    "search": "a search page",
}

#: Spaces and hyphens a printed barcode may carry between its digit groups.
_BARCODE_SEPARATORS: Final[re.Pattern[str]] = re.compile(r"[ \-]")
_DIGITS: Final[re.Pattern[str]] = re.compile(r"[0-9]+", re.ASCII)
_SPACES: Final[re.Pattern[str]] = re.compile(r"\s+")

#: Barcode lengths taken, and what each is called.
_BARCODE_KINDS: Final[dict[int, str]] = {8: "EAN-8", 12: "UPC-A", 13: "EAN-13"}


@dataclass(frozen=True)
class Rejected:
    """An input refused, and the sentence that says why and what to do."""

    reason: str


@dataclass(frozen=True)
class TextSearch:
    """Artist and album words to search MusicBrainz with; one may be empty."""

    artist: str
    title: str


@dataclass(frozen=True)
class ReleaseLink:
    """One release named by its MusicBrainz ID (lower case)."""

    mbid: str


@dataclass(frozen=True)
class Barcode:
    """A barcode whose check digit is right, and the forms to search it by."""

    digits: str
    kind: str
    search_forms: tuple[str, ...]


#: Whichever of the three a search window sends to the worker.
type ReleaseQuery = TextSearch | ReleaseLink | Barcode


def _refuse(what: str, typed: object, reason: str) -> Rejected:
    """Log a refusal with a bounded copy of the input, and return it."""
    shown = typed if isinstance(typed, str) else repr(typed)
    if len(shown) > _LOGGED_CHARS:
        shown = shown[:_LOGGED_CHARS] + "…"
    log.info("find the release by hand: %s refused (%r): %s", what, shown, reason)
    return Rejected(reason)


def _has_control(text: str) -> bool:
    """True when ``text`` holds a control character (a tab or newline included)."""
    return any(unicodedata.category(char) == "Cc" for char in text)


def read_text_search(artist: object, title: object) -> TextSearch | Rejected:
    """The artist and album words, tidied, or why they cannot be searched."""
    if not isinstance(artist, str) or not isinstance(title, str):
        return _refuse("search words", (artist, title), "Type an artist or an album.")
    tidied: list[str] = []
    for name, text in (("artist", artist), ("album", title)):
        if _has_control(text):
            return _refuse(
                "search words",
                text,
                f"The {name} has a control character in it (a tab or a line "
                "break, perhaps from a paste). Type it on one line.",
            )
        words = _SPACES.sub(" ", text).strip()
        if len(words) > MAX_WORDS_CHARS:
            return _refuse(
                "search words",
                text,
                f"The {name} is {len(words)} characters long; at most "
                f"{MAX_WORDS_CHARS} are searched. Shorten it to the main words.",
            )
        tidied.append(words)
    if not tidied[0] and not tidied[1]:
        return _refuse("search words", "", "Type an artist, an album, or both.")
    return TextSearch(artist=tidied[0], title=tidied[1])


def read_release_link(text: object) -> ReleaseLink | Rejected:
    """The release a MusicBrainz link or ID names, or why it names none."""
    if not isinstance(text, str):
        return _refuse("link", text, "Paste a MusicBrainz release link.")
    pasted = text.strip()
    if not pasted:
        return _refuse(
            "link",
            text,
            "Paste the address of the release's page on MusicBrainz, or its ID.",
        )
    if len(pasted) > MAX_LINK_CHARS:
        return _refuse(
            "link",
            text,
            f"That is {len(pasted)} characters long, too long to be a "
            "MusicBrainz link. Copy just the address of the release's page.",
        )
    if _has_control(pasted) or " " in pasted:
        return _refuse(
            "link",
            text,
            "A link has no spaces or line breaks. Copy just the address of the "
            "release's page.",
        )
    if _MBID.fullmatch(pasted):
        return ReleaseLink(mbid=pasted.lower())
    address = pasted if "://" in pasted else f"https://{pasted}"
    try:
        parts = urlsplit(address)
        host = (parts.hostname or "").lower()
    except ValueError:
        return _refuse(
            "link", text, "That is not a web address. Paste the release's page link."
        )
    if parts.scheme.lower() not in ("http", "https"):
        return _refuse(
            "link",
            text,
            "That is not a web address. Paste the link that starts with "
            "https://musicbrainz.org/release/.",
        )
    if host not in _MB_HOSTS:
        if host == "discogs.com" or host.endswith(".discogs.com"):
            return _refuse(
                "link",
                text,
                "That is a Discogs link. Platterpus finds releases on "
                "MusicBrainz only; search there for the same release and paste "
                "its link.",
            )
        return _refuse(
            "link",
            text,
            f"That is not a MusicBrainz link: it points to {host or 'no site'}. "
            "Paste a link from musicbrainz.org.",
        )
    segments = [part for part in parts.path.split("/") if part]
    kind = segments[0].lower() if segments else ""
    if kind != "release":
        what = _OTHER_ENTITIES.get(kind, "a page that is not a release")
        advice = (
            " Open it, choose the release that matches your disc, and paste "
            "that release's link."
            if kind == "release-group"
            else " Paste a link with /release/ in it."
        )
        return _refuse("link", text, f"That link is to {what} on MusicBrainz.{advice}")
    if len(segments) < 2 or not _MBID.fullmatch(segments[1]):
        return _refuse(
            "link",
            text,
            "That release link has no release ID after /release/. Copy the "
            "whole address of the release's page.",
        )
    return ReleaseLink(mbid=segments[1].lower())


def _check_digit_ok(digits: str) -> tuple[bool, int]:
    """Whether the GS1 check digit (the last) agrees, and the digit it should be.

    GS1's rule for EAN-8, UPC-A and EAN-13 alike: from the digit left of the
    check digit, going left, weigh the digits 3, 1, 3, 1…; the check digit makes
    the weighted sum a multiple of ten.
    """
    body = digits[:-1]
    total = sum(
        int(char) * (3 if index % 2 == 0 else 1)
        for index, char in enumerate(reversed(body))
    )
    expected = (10 - total % 10) % 10
    return expected == int(digits[-1]), expected


def read_barcode(text: object) -> Barcode | Rejected:
    """The barcode typed, with its check digit checked, or why it is not one."""
    if not isinstance(text, str):
        return _refuse("barcode", text, "Type the digits under the barcode.")
    digits = _BARCODE_SEPARATORS.sub("", text.strip())
    if not digits:
        return _refuse(
            "barcode", text, "Type the digits printed under the barcode on the case."
        )
    if not _DIGITS.fullmatch(digits):
        stray = next((char for char in digits if not ("0" <= char <= "9")), digits[:1])
        return _refuse(
            "barcode",
            text,
            f"A barcode is digits only; this has {stray!r} in it. Type just the "
            "digits under the bars.",
        )
    kind = _BARCODE_KINDS.get(len(digits))
    if kind is None:
        return _refuse(
            "barcode",
            text,
            f"That is {len(digits)} digits. A barcode on a CD has 12 (a UPC, "
            "used in North America) or 13 (an EAN, used elsewhere); a small one "
            "has 8. Check for a missed or extra digit.",
        )
    ok, expected = _check_digit_ok(digits)
    if not ok:
        return _refuse(
            "barcode",
            text,
            f"The last digit of a barcode checks the others, and here it does "
            f"not: it is {digits[-1]}, and the other digits need {expected}. "
            "One digit is probably mistyped.",
        )
    if kind == "UPC-A":
        forms: tuple[str, ...] = (digits, "0" + digits)
    elif kind == "EAN-13" and digits.startswith("0"):
        forms = (digits, digits[1:])
    else:
        forms = (digits,)
    return Barcode(digits=digits, kind=kind, search_forms=forms)
