"""File-naming schemes (presets) + a live-preview renderer.

The rip output's folder/file layout is controlled by one of Platterpus's
%-token path *templates*, made of the tokens below. Hand-writing one is error-prone — the old
default (``%A/%d/%t - %n - %d - %A - %y``) repeated the album and artist in every
filename and tacked the full release date on the end, which looked terrible
(real-user report, 0.4.4). This module gives the Settings dialog a small set of
**named presets** that match what the popular music tools actually do, plus a
pure :func:`render_preview` so the dialog can show *exactly* what a filename will
look like before the user commits.

Why these presets — what the ecosystem converges on (researched 2026-06-30):

* **MusicBrainz Picard** default: ``AlbumArtist/Album/## Title`` (and
  ``## Artist - Title`` when the album has per-track artists).
* **beets** default (``$albumartist/$album/$track $title``) and **Plex**'s
  recommended layout (``Artist/Album/## - Title``) are the same shape.
* **Plex / Jellyfin / Kodi** for media servers like the year *in the album
  folder* — ``Album (Year)`` — never in the filename.
* **foobar2000**'s common scheme prefixes the folder with the year
  (``Year - Album``) so an artist's albums sort chronologically.

The consensus the presets encode: **per-track-variable fields go in the
filename (track number, title, and — for compilations — the track artist);
album-constant fields (album, artist, year) belong in the folder path; and the
year, when wanted, goes in the *folder*, not the filename, and never at the
end.**

Token reference (matches ``adapters/cyanrip_backend`` so a preset round-trips):
    %A = album artist   %a = track artist   %d = album (disc) title
    %t = track number   %n = track title    %y = release date
    %Y = release year (4-char)

The %y vs %Y distinction: cyanrip's own scheme has a ``{date}`` token (our %y)
that resolves to the *full* release date the tagger has (e.g. ``1995-09-12``),
but **no** year-only token. So Platterpus adds its own %Y — a 4-character year —
which the backend pre-expands to the literal year (from the fetched release
date) *before* handing the template to cyanrip, since cyanrip wouldn't
understand %Y. The year presets use %Y so a folder reads "Album (1995)", not
"Album (1995-09-12)"; :func:`render_preview` shows exactly that.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from platterpus import option_labels

# --- The token → sample-value substitution used ONLY for the preview ---------
# These mirror what cyanrip fills in at rip time. The preview is a faithful
# dry-run so the dialog can show the real result without touching a disc.

# cyanrip sanitises path-problematic characters inside a tag VALUE (not the
# template's own "/" separators) by swapping them for look-alike Unicode glyphs,
# so "Every Breath You Take: The Classics" lands on disk as "…∶ The Classics".
#
# **This table used to be a guess, and the guess destroyed a rip.** It held two
# entries under a comment saying "we reproduce the two the user will actually
# hit". On 2026-08-23 an album titled `full acceptance: angle<bracket …` landed as
# `full acceptance∶ angle‹bracket …` — the `<` mapped too, to U+2039, which was in
# no table of ours. `main_window_helpers.known_album_folders` renders this table to
# predict where a rip will land; the prediction missed by one character, the
# "Album already ripped" prompt never fired, and a completed 14-track archival rip
# was overwritten by a 2-track one in silence.
#
# Two things came out of that, and only the second is a real fix:
#
#  1. The table is now **derived, not observed**: read out of the fork's generated
#     provider contract (P7b), which is itself generated from
#     `crip_char_replacement[]` in their source. Guessing one glyph at a time is
#     what produced the two-entry version.
#  2. **Nothing safety-bearing may depend on this table at all.** The overwrite
#     guard resolves its prediction against what is actually on disk
#     (`main_window_helpers.resolve_sanitised_paths`), matching a name that differs
#     only where a substitution could have happened — so it works whatever glyph
#     cyanrip chose, including ones no table of ours holds. Same shape as
#     `uiscript/find_script.py`: legislate the name AND stop depending on it.
#     P7d proves this was the right call rather than belt-and-braces — see the
#     note on `"` below, which no lookup table can ever get right.
#
# The upstream cause of the original defect: cyanrip takes `-T`/`--sanitize` and
# **we had never passed it**, so every rip inherited whatever default that build
# shipped. A default is not a contract. `adapters/cyanrip_backend.SANITISE_MODE`
# pins it now — and the first attempt pinned the WRONG mode on inverted reasoning
# (`os_` means "substitute only what this OS forbids", so on Linux it would have
# left `<` and `:` alone and renamed every folder we have ever written). The fork
# caught that in round 13 §B1 by measuring all four modes; the mode we pin is
# `unicode`, which is their default, so the pin is a true no-op.
#: Read out of the fork's **generated** provider contract, P7b — the `unicode`
#: column of `crip_char_replacement[]` — rather than observed one glyph at a time.
#: `adapters.cyanrip_backend.SANITISE_MODE` pins that mode, so this table and the
#: rip agree by construction.
#:
#: `"` (U+0022) is DELIBERATELY ABSENT, and its absence is the most useful thing
#: here. P7b holds **two** rows for it — `“` U+201C and `”` U+201D — and P7d says
#: which one is used is chosen by a parity flag that **every** substituted
#: character toggles, including characters an `os_` mode then leaves unchanged,
#: and that the flag resets at every `{tag}` boundary in the naming scheme. A
#: lookup table cannot express that, so a table-driven prediction of a filename
#: containing a quote is *provably* incapable of being right in general. Which is
#: the case for `main_window_helpers.resolve_sanitised_paths`, not against it: the
#: guard reads what is on disk precisely because no table can be complete here.
_VALUE_SANITISE: dict[str, str] = {
    "<": "‹",  # U+2039 SINGLE LEFT-POINTING ANGLE QUOTATION MARK
    ">": "›",  # U+203A SINGLE RIGHT-POINTING ANGLE QUOTATION MARK
    ":": "∶",  # U+2236 RATIO
    "|": "│",  # U+2502 BOX DRAWINGS LIGHT VERTICAL
    "?": "？",  # U+FF1F FULLWIDTH QUESTION MARK
    "*": "∗",  # U+2217 ASTERISK OPERATOR
    "/": "∕",  # U+2215 DIVISION SLASH — a "/" inside a tag VALUE. A "/" in the
    #            template itself stays a real separator (P7d: the substitution is
    #            keyed on whether the text came from a tag, not on the mode).
    "\\": "⧹",  # U+29F9 BIG REVERSE SOLIDUS
}

#: Characters at which our prediction and cyanrip's real output may legitimately
#: differ: the ASCII characters a portable sanitiser has reason to replace (the
#: Windows/NTFS-reserved set, which is what the `os_*` modes target), plus the
#: look-alikes we already substitute ourselves. Used by the overwrite guard to
#: recognise cyanrip's rendering of a title without knowing its glyph table.
#:
#: Deliberately a SUPERSET of what cyanrip is known to map. Being too generous
#: here can only make the guard match a folder that is very nearly this album's
#: and ask the user about it; being too narrow is what silently destroyed a rip.
SUBSTITUTION_SOURCES: frozenset[str] = frozenset('<>:"/\\|?*') | frozenset(
    _VALUE_SANITISE.values()
)


#: What cyanrip writes for a track's number and its title in a FOLDER's name, where
#: there is no track: the key itself, and the album's own placeholder title
#: (``cyanrip@9559c6fd:src/cyanrip_main.c:5526``).
FOLDER_TRACK: Final[str] = "track"
FOLDER_TITLE: Final[str] = "Unknown track"


@dataclass(frozen=True)
class SampleTrack:
    """A representative track for rendering a naming preview."""

    album_artist: str
    track_artist: str
    album: str
    title: str
    track: int
    track_total: int
    date: str
    #: The disc's place in a set, for ``%N`` / ``%M``. A single disc is 1 of 1,
    #: which is what the backend sends as ``-c`` for one.
    disc: int = 1
    disc_total: int = 1

    def value_for(self, token: str) -> str:
        """The sample value for a ``%X`` token (already path-sanitised).

        Unknown tokens return "" so a stray code can never crash the preview.
        """
        raw: str
        if token == "A":
            raw = self.album_artist
        elif token == "a":
            raw = self.track_artist
        elif token == "d":
            raw = self.album
        elif token == "n":
            raw = self.title
        elif token == "y":
            raw = self.date
        elif token == "Y":
            # Platterpus-only year-only token: the first 4 chars of the release
            # date ("1995-09-12" → "1995", "1995" → "1995"). cyanrip has no
            # year-only token, so the backend pre-expands %Y to this literal
            # year before the template reaches cyanrip (see cyanrip_backend).
            raw = self.date[:4]
        elif token == "t":
            # Two digits at least, on every disc. cyanrip pads by the disc's track
            # count and the backend adds the 0 it leaves off a disc of nine or
            # fewer (`cyanrip_backend._path_schemes`).
            width = max(2, len(str(self.track_total)))
            raw = str(self.track).zfill(width)
        elif token == "N":
            # Filled in by the backend from the checked disc position, unpadded.
            raw = str(self.disc)
        elif token == "M":
            raw = str(self.disc_total)
        else:
            return ""
        return _sanitise_value(raw.strip())

    def folder_value_for(self, token: str) -> str:
        """The sample value for a ``%X`` token in a FOLDER's name.

        A folder holds the whole disc, so cyanrip has no track there: its number is
        the word ``track``, its title the placeholder ``Unknown track``, and its
        artist the album's (``cyanrip_backend._album_level_tags``).
        """
        if token == "t":
            return FOLDER_TRACK
        if token == "n":
            return FOLDER_TITLE
        return self.value_for("A" if token == "a" else token)


def _sanitise_value(value: str) -> str:
    """Swap path-illegal characters in a tag value for cyanrip's look-alikes."""
    for bad, good in _VALUE_SANITISE.items():
        value = value.replace(bad, good)
    return value


# A clean single-artist album (Led Zeppelin IV) and a metadata-heavy stress
# case (a compilation with a colon in the title and a featured/per-track artist)
# so the preview shows how a preset copes with the awkward cases, not just the
# easy one. These are display-only samples; nothing is ripped.
SAMPLE_EASY: SampleTrack = SampleTrack(
    album_artist="Led Zeppelin",
    track_artist="Led Zeppelin",
    album="Led Zeppelin IV",
    title="Black Dog",
    track=1,
    track_total=8,
    date="1971-11-08",
)
SAMPLE_STRESS: SampleTrack = SampleTrack(
    album_artist="Various Artists",
    track_artist="Eric Clapton feat. B.B. King",
    album="Riding with the King: Deluxe Edition",
    title="Key to the Highway",
    track=3,
    track_total=15,
    date="2020-06-12",
)


@dataclass(frozen=True)
class NamingPreset:
    """A named track template shown in the Settings dropdown."""

    key: str
    label: str
    track_template: str
    note: str = ""


# The presets, in menu order. The first is the recommended default. "Custom"
# is represented by `None` (the free-text fields stay whatever the user typed).
PRESETS: tuple[NamingPreset, ...] = (
    NamingPreset(
        key="artist_album_track_title",
        label="Artist / Album / 01 - Title — simple, no year clutter (recommended)",
        track_template="%A/%d/%t - %n",
        note="The clean default used by Picard, beets and Plex. No year clutter.",
    ),
    NamingPreset(
        key="artist_album_track_title_nodash",
        label="Artist / Album / 01 Title — same layout, no dash",
        track_template="%A/%d/%t %n",
        note="Same layout without the dash separator.",
    ),
    NamingPreset(
        key="artist_album_year_track_title",
        label="Artist / Album (Year) / 01 - Title — Plex and Jellyfin style",
        track_template="%A/%d (%Y)/%t - %n",
        note="Plex/Jellyfin style — the 4-digit year in the folder.",
    ),
    NamingPreset(
        key="artist_year_album_track_title",
        label="Artist / Year - Album / 01 - Title — chronological, foobar2000 style",
        track_template="%A/%Y - %d/%t - %n",
        note="foobar2000 style — albums sort by year.",
    ),
    NamingPreset(
        key="compilation",
        label=(
            "Artist / Album / 01 - Track Artist - Title — compilations, various artists"
        ),
        track_template="%A/%d/%t - %a - %n",
        note="Keeps the per-track artist in the name — best for Various-Artists discs.",
    ),
)

DEFAULT_PRESET: NamingPreset = PRESETS[0]

# Sentinel shown in the dropdown when the template doesn't match any preset
# (i.e. the user hand-edited it). Not in PRESETS so it never overwrites a
# custom template by being "selected".
#
# Re-exported from `option_labels` rather than spelled again here: the Settings
# dialog needs the same row for its *Goal* combo and used to carry its own copy
# of the literal, four hundred lines away from this one. Two spellings of one
# label in one dialog is drift waiting to happen, and it was already logged as
# a hazard when the labels were renamed (docs/archive/tasks-closed-to-2026-11-16.md, rig findings 2026-08-05).
CUSTOM_LABEL: str = option_labels.CUSTOM_LABEL


def preset_for_template(track_template: str) -> NamingPreset | None:
    """Return the preset matching this template, or None if it's custom."""
    for preset in PRESETS:
        if preset.track_template == track_template:
            return preset
    return None


#: How the backend writes a brace that is typed in a template.
_LITERAL_BRACES: dict[str, str] = {"{": "(", "}": ")"}


def template_tokens(template: str) -> list[str]:
    """The letter of every ``%X`` in ``template``, in order, repeats included.

    ``%%`` is a literal percent and a trailing bare ``%`` is no token.
    """
    tokens: list[str] = []
    i = template.find("%")
    while 0 <= i < len(template) - 1:
        if template[i + 1] != "%":
            tokens.append(template[i + 1])
        i = template.find("%", i + 2)
    return tokens


def render_preview(template: str, sample: SampleTrack) -> str:
    """Render `template` with `sample`'s values — a faithful filename preview.

    Mirrors cyanrip: ``%X`` tokens are substituted with sanitised tag values,
    a literal ``%%`` becomes ``%``, the template's own ``/`` stay as path
    separators, the spaces at both ends of a tag and of a name go
    (`ripper_path_names`, rules 1 and 3), and ``.flac`` is appended to the final
    segment so the user sees a real filename. NEVER raises (it backs the live preview as the user types):
    an unknown ``%X`` and a trailing bare ``%`` are passed through verbatim.
    """
    out: list[str] = []
    i = 0
    n = len(template)
    file_starts = template.rfind("/")
    while i < n:
        ch = template[i]
        if ch != "%":
            # A literal brace becomes a parenthesis, as the backend writes it:
            # `{...}` is cyanrip's own substitution syntax
            # (`cyanrip_backend.scheme_from_template`). The preview used to show
            # the brace the real file never gets.
            # And a character a name cannot hold becomes its look-alike here too, as
            # it does in a tag: only the "/" differs, which stays a folder's end.
            out.append(
                ch if ch == "/" else _sanitise_value(_LITERAL_BRACES.get(ch, ch))
            )
            i += 1
            continue
        # A "%" at the very end has no token — keep it literally.
        if i + 1 >= n:
            out.append("%")
            break
        token = template[i + 1]
        if token == "%":
            out.append("%")
        else:
            in_folder = i < file_starts
            value = (
                sample.folder_value_for(token) if in_folder else sample.value_for(token)
            )
            # Unknown token (value "") → pass through verbatim so a typo is
            # visible in the preview rather than silently vanishing.
            typed = "%" + _LITERAL_BRACES.get(token, token)
            out.append(value or (typed if token == "/" else _sanitise_value(typed)))
        i += 2
    return "/".join(name.strip(" \t") for name in "".join(out).split("/")) + ".flac"


#: A ``{key}`` in a cyanrip naming scheme. The schemes we build hold no other
#: brace: `adapters.cyanrip_backend.scheme_from_template` writes a typed brace as a
#: parenthesis, so every ``{`` it leaves opens a key it put there.
SCHEME_KEY: Final[re.Pattern[str]] = re.compile(r"\{([^{}]*)\}")


def render_scheme(scheme: str, tags: Mapping[str, str]) -> str:
    """Render a cyanrip ``{key}`` scheme the way cyanrip does, as a prediction.

    Each ``{key}`` becomes its tag's value with path-illegal characters swapped
    for cyanrip's look-alikes (the table above); a key with no value becomes the
    key's own NAME; text outside the braces is kept as typed; and spaces at the
    ends of a value and of a name go. The work is
    :func:`platterpus.ripper_path_names.path_names`, the one renderer, without the
    name rules of cyanrip ``.28`` and later: what the overwrite guard checks is
    that function's answer, not this one's.

    The Settings preview keeps :func:`render_preview`, which renders the template a
    person typed. Pure; never raises.
    """
    from platterpus.ripper_path_names import path_names  # it reads the table above

    return "/".join(item.name for item in path_names(scheme, tags, rules=False))


#: The longest name ONE path component may have on Linux: ``NAME_MAX``, counted
#: in BYTES, not characters. Every filesystem the target distros ship (ext4,
#: btrfs, xfs) enforces it per component, so a 90-character Japanese title (270
#: UTF-8 bytes) is too long while a 255-character English one is not.
NAME_MAX_BYTES: Final[int] = 255

#: The byte length of the glyph cyanrip writes for a ``"`` (U+201C or U+201D).
#: Which of the two it picks depends on a parity flag no table can predict (the
#: note on ``_VALUE_SANITISE``), but both are 3 bytes in UTF-8, so the LENGTH is
#: predictable even where the glyph is not.
_QUOTE_GLYPH_BYTES: Final[int] = len("“".encode())

#: The byte length of U+FFFD, which cyanrip writes in place of a byte that is not
#: valid UTF-8 (``cyanrip@eca33dc:src/naming.c:163-192``). A lone surrogate in a
#: Python string is what such a byte becomes on its way through ``os.fsencode``.
_REPLACEMENT_CHAR_BYTES: Final[int] = len("�".encode())


def name_bytes_on_disk(component: str) -> int:
    """How many bytes ONE path component takes on disk once cyanrip writes it.

    ``component`` is a single folder or file name (no ``/``) as this module
    predicts it, from :func:`render_scheme` or :func:`render_preview`. The count
    is of what cyanrip actually writes, which is not always the predicted text:

    * cyanrip swaps each path-illegal ASCII character for a 3-byte look-alike,
      **in literal template text as well as in tag values**: the literal text
      outside ``{}`` goes through the same ``crip_bprint_sanitize`` as a value
      (``cyanrip@eca33dc:src/naming.c:266-272``; only a ``/`` is passed through
      there, and a component holds none). So ``:`` costs 3 bytes wherever it is.
    * a ``"`` becomes one of two 3-byte quotes; which one cannot be predicted,
      but the length can, and the length is all this answers.
    * an unencodable lone surrogate becomes U+FFFD, 3 bytes.

    The look-alike table is the one above (``_VALUE_SANITISE``), not a second
    copy of it. Compared against :data:`NAME_MAX_BYTES` by
    ``adapters.cyanrip_name_lengths``, which refuses an over-long name before a
    rip starts. Pure; never raises.
    """
    if not isinstance(component, str):
        return 0
    total = 0
    for ch in _sanitise_value(component):
        if ch == '"':
            total += _QUOTE_GLYPH_BYTES
        elif "\ud800" <= ch <= "\udfff":
            total += _REPLACEMENT_CHAR_BYTES
        else:
            total += len(ch.encode("utf-8"))
    return total


#: The ``{key}`` names in a cyanrip scheme, in order, for saying WHICH value made a
#: rendered name long. Uses the one pattern :func:`render_scheme` substitutes by.
def scheme_keys(scheme: str) -> tuple[str, ...]:
    """Every ``{key}`` name in ``scheme``, in order. Pure; never raises."""
    if not isinstance(scheme, str):
        return ()
    return tuple(match.group(1) for match in SCHEME_KEY.finditer(scheme))


#: Why a naming template or a rendered cyanrip scheme would write outside the
#: output directory — empty when it stays put.
#:
#: **One decision, two callers, and the second one is the argv chokepoint.**
#: `settings_validation._validate_template` refuses an absolute or traversing
#: template at the Settings boundary, and a hand-edited config is reset on load,
#: so today nothing invalid reaches `-D`. That is the *input* half of
#: `CLAUDE.md`'s validation rule; the *output* half says the check "must be
#: enforced by code at the argv chokepoint — not merely stated", and the seam
#: rules add that a new route to the ripper re-establishes the guard by
#: **delegating** to the chokepoint rather than restating it. A second copy of a
#: safety check is a second thing to drift.
#:
#: Sharpened by the cyanrip fork's round-15 lap 14 §5 item 4, held for round 16:
#: an empty path component makes their `-D` **absolute**, and a rip lands in
#: `/Some Album` with exit 0. Their change makes the consequence concrete; the
#: argv is ours to police either way.
#:
#: Checked against the SCHEME as well as the template because both spellings
#: carry the hazard identically — translation rewrites `%A` to `{album_artist}`
#: and leaves a leading `/` or a `..` segment exactly where it was.
def path_escape_reasons(text: str) -> tuple[str, ...]:
    """Every reason ``text`` escapes: ``"absolute"``, ``"traversal"``, or neither.

    **ALL of them, not the first.** ``/..`` is both, and returning one would make a
    user fix the leading slash only to meet the ``..`` error on the next attempt —
    the inline code this replaced appended both issues, and a `hypothesis` property
    test pins that a ``..`` template is *always* reported as a traversal. Collapsing
    them into a single verdict was caught by that test within the hour.

    Pure; never raises. The separator is always ``/`` regardless of host OS — that
    is the template language's separator, not the platform's — so the split is
    unconditional.
    """
    if not isinstance(text, str) or not text:
        return ()
    reasons: list[str] = []
    if text.startswith("/"):
        reasons.append("absolute")
    if ".." in text.split("/"):
        reasons.append("traversal")
    return tuple(reasons)
