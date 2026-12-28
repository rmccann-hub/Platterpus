"""Parse the legacy disc-info FORMAT into a DiscInfo record.

This parses the disc-info output of the ripper older versions used (the
previous backend, before cyanrip — KDD-18); the current cyanrip backend
gathers disc info via `-I -N` instead, so this parser is kept for old
paths and test fixtures. That ripper emitted three lines for its `Info`
command (verified against its upstream master branch; citation, kept because a
source claim needs one: whipper-team/whipper, command/cd.py):

    CDDB disc id: 940A6A0B
    MusicBrainz disc id wzr8h2ssXg4...
    MusicBrainz lookup URL https://musicbrainz.org/cdtoc/attach?id=...

Note the deliberate inconsistency: "CDDB disc id:" has a colon, but
"MusicBrainz disc id" and "MusicBrainz lookup URL" do not. That's
upstream's choice; the parser accepts both styles via named-group
regex alternation.

Missing fields are returned as empty strings rather than None — a CDDB
disc id is always derivable from a TOC, so a missing one would only
happen if this log format changed, which we'd notice immediately.
"""

from __future__ import annotations

import logging
import re
import urllib.parse
from dataclasses import dataclass, field

from platterpus.disc_mcn import DiscMcn
from platterpus.parsers.cyanrip_cd_text import CdText
from platterpus.safe_int import int_or_none

log = logging.getLogger(__name__)

#: The only host a disc-ID submission may be opened on (TASKS R211). cyanrip
#: prints ``https://musicbrainz.org/cdtoc/attach?id=…&tracks=…&toc=…``
#: (``parsers/cyanrip_info.py``); MusicBrainz's beta site is a subdomain.
SUBMIT_HOST: str = "musicbrainz.org"
#: The page on that host that attaches a disc ID to a release, or adds one.
SUBMIT_PATH: str = "/cdtoc/attach"
#: Longer than any real one: a 99-track TOC is under 900 characters.
_SUBMIT_URL_MAX: int = 2048

_CDDB_DISC_ID = re.compile(r"^CDDB disc id:\s*(?P<value>\S+)\s*$")
_MB_DISC_ID = re.compile(r"^MusicBrainz disc id\s+(?P<value>\S+)\s*$")
_MB_URL = re.compile(r"^MusicBrainz lookup URL\s+(?P<value>\S+)\s*$")
# "Disc duration: 01:02:08.026, 16 audio tracks". The track count lets
# the GUI show numbered (blank) rows for a disc MusicBrainz doesn't know,
# so the user still sees what's on the disc before an unknown-album rip.
# Bounded quantifier, deliberately. An unbounded `\d+` here is quadratic on a long
# run of digits, because every prefix of the run is a candidate the engine must
# reject before failing the whole match:
#
#     500 digits → 2.26 ms · 1000 → 8.82 ms · 2000 → 35.11 ms · 4000 → 141.36 ms
#
# `{1,4}` is linear (4000 digits → 0.295 ms) and loses nothing: a Red Book CD holds
# at most 99 tracks, so four digits is already two more than the format allows.
# Parsers of external output must be bounded in time as well as never-raising —
# this input is a subprocess's stdout, so its length is not ours to trust.
_NUM_TRACKS = re.compile(r"(?P<value>\d{1,4})\s+audio\s+tracks?")


@dataclass(frozen=True)
class DiscInfo:
    """What a disc probe reports — backend-neutral.

    Returned alike by :func:`parse_cd_info` (the legacy format) and by
    cyanrip's ``-I`` parser (``parsers/cyanrip_info.py``).
    """

    cddb_disc_id: str = ""
    musicbrainz_disc_id: str = ""
    musicbrainz_submit_url: str = ""
    num_tracks: int = 0
    #: cyanrip's ``Disc MCN:`` row (``disc_mcn.py``); the legacy format has none,
    #: so it stays ``not_present`` there.
    disc_mcn: DiscMcn = field(default_factory=DiscMcn)
    #: The disc's own CD-TEXT, as cyanrip's ``CD-TEXT:`` lines print it
    #: (``parsers/cyanrip_cd_text.py``, TASKS R206); ``not_present`` in the legacy
    #: format, which has none. Offered as tags for a disc MusicBrainz does not know.
    cd_text: CdText = field(default_factory=CdText)


def submittable_url(url: str) -> str:
    """``url`` if it is safe to hand to the browser as a disc-ID submission, else "".

    **Why a check at all (TASKS R211).** The address comes from the ripper's
    output, which is external input (Critical rule 12), and the person's click
    hands it to their browser. So it is opened only when it is exactly what
    cyanrip prints: ``https`` on MusicBrainz (or a subdomain of it, such as the
    beta site), on the disc-ID page (:data:`SUBMIT_PATH`), with no credentials,
    no port, no whitespace or control character, and a bounded length. Anything
    else is refused with a log line naming why, and the window then offers no
    button rather than a button to somewhere unknown.

    Pure and never raises: ``urllib.parse`` raises ``ValueError`` on a malformed
    port or address, which is caught and read as a refusal.
    """
    if not url:
        return ""
    reason = ""
    if len(url) > _SUBMIT_URL_MAX:
        reason = f"longer than {_SUBMIT_URL_MAX} characters"
    elif any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url):
        reason = "it holds a space or control character"
    else:
        try:
            parts = urllib.parse.urlsplit(url)
            host = (parts.hostname or "").lower()
            port = parts.port
        except ValueError as exc:
            reason = f"it is not a well-formed address ({exc})"
        else:
            if parts.scheme != "https":
                reason = "it is not https"
            elif parts.username is not None or parts.password is not None:
                reason = "it carries credentials"
            elif port is not None:
                reason = "it names a port"
            elif host != SUBMIT_HOST and not host.endswith("." + SUBMIT_HOST):
                reason = f"its host is {host or 'missing'}, not {SUBMIT_HOST}"
            elif parts.path != SUBMIT_PATH:
                reason = f"its page is {parts.path or '/'}, not {SUBMIT_PATH}"
    if reason:
        log.warning(
            "not offering the ripper's MusicBrainz submit address: %s (%.120r)",
            reason,
            url,
        )
        return ""
    return url


def parse_cd_info(stdout: str) -> DiscInfo:
    """Parse legacy-format disc-info stdout into a DiscInfo.

    Missing fields default to empty strings. The parser tolerates extra
    lines (that ripper sometimes emitted warnings or library noise) by
    matching on a per-line basis and ignoring anything that doesn't fit
    the known patterns.
    """
    cddb = ""
    mb_id = ""
    mb_url = ""
    num_tracks = 0

    for line in stdout.splitlines():
        match = _CDDB_DISC_ID.match(line)
        if match:
            cddb = match.group("value")
            continue

        match = _MB_DISC_ID.match(line)
        if match:
            mb_id = match.group("value")
            continue

        match = _MB_URL.match(line)
        if match:
            mb_url = match.group("value")
            continue

        # `search`, not `match`: the track count is embedded mid-line
        # ("Disc duration: ..., 16 audio tracks"), not anchored.
        match = _NUM_TRACKS.search(line)
        if match:
            # Keep the 0 default when the count is unusable — "we don't know how
            # many tracks" is what 0 already means to every caller here.
            num_tracks = (
                int_or_none(match.group("value"), field="cd-info track count") or 0
            )
            continue

    return DiscInfo(
        cddb_disc_id=cddb,
        musicbrainz_disc_id=mb_id,
        musicbrainz_submit_url=mb_url,
        num_tracks=num_tracks,
    )
