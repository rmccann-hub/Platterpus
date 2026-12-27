"""Cover Art Archive adapter — backend-independent album cover fetching.

Why this exists (2026-06-13, user goal: "good music, good cover image,
good everything"): with the previous backend, cover art came from the
ripper itself. With the cyanrip backend the GUI feeds the tags itself and
deliberately skips cyanrip's own MusicBrainz lookup (Critical Rule #5 /
KDD-18 metadata model) — but that lookup was where cyanrip's cover art
would have come from, so cyanrip rips had no art. Same story for the
unknown-album path (no release ID → nothing to fetch art for).

The fix at the right altitude: the GUI fetches the front cover *itself*
from the Cover Art Archive (https://coverartarchive.org) using the
release MBID the user already picked in the release list, then embeds it
into the ripped FLACs via the existing metaflac adapter and/or saves it
as `cover.jpg` next to the tracks. Independent of the ripper (cyanrip).

Design rules:
- **Best-effort, never fatal.** A rip without art is still a perfect rip;
  every failure path here returns None / a human-readable outcome string,
  never an exception to the caller.
- **Stdlib only for the fetch.** The CAA API is one stable GET endpoint; no
  client library needed (and so nothing new for DEPENDENCIES.md). The optional
  size limit on the embedded copy (TASKS R210) is ``platterpus.cover_resize``,
  on Qt's ``QImage``, which is already a dependency.
- **Injectable fetcher** so tests never touch the network — the same
  hard-learned rule as the update downloader.
- **A failed connection is asked again, an answer is not** (TASKS R425):
  ``cover_retry.py``, which the rip passes in as ``retry``. Without one, a
  request is made once (the preview before the rip, a cover link CTDB named).
"""

from __future__ import annotations

import http.client
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from platterpus import cover_resize, diagnostics, rip_files
from platterpus.adapters.cover_retry import FETCH_ERRORS, CoverRetry, times_words
from platterpus.adapters.metaflac import MetaflacAdapter, MetaflacError

log = logging.getLogger(__name__)


def _tracks_to_embed_in(rip_dir: Path, rip_log: object | None) -> list[Path]:
    """The FLAC masters **this rip** wrote, in track order.

    Why not ``rip_dir.rglob("*.flac")`` (what this used to be): embedding art
    *mutates* the files it finds, and "the FLACs in the folder" is not "the FLACs
    this rip wrote". One ordinary sequence puts a stranger's file there — cancel a
    rip (partial files remain), fix a track title, re-rip and choose *Replace*: the
    new titles produce new filenames, so the new files land *beside* the old ones.
    A raw glob then embedded this album's cover into the leftovers too and told the
    user "embedded in N track(s)" with N inflated by files this rip never made.

    :mod:`platterpus.rip_files` is the one shared answer to "which files are
    mine?" (CLAUDE.md Critical rule #6) — it reads the rip's own log, and falls
    back to a folder scan (loudly, at WARNING) when there is no usable log, so an
    older rip or a folder a user points us at by hand still gets art. ``rip_log``
    is an already-parsed log when the caller has one, so the log isn't re-read.
    """
    return list(rip_files.rip_master_files(rip_dir, rip_log=rip_log).files)


@dataclass
class CoverArtResult:
    """Structured outcome of the front-cover fetch/embed (for the rip report).

    Mirrors :class:`~platterpus.adapters.flac_verify.FlacVerifyResult` /
    ``TranscodeResult`` so the report has a real object to serialize instead of
    only a prose line — the biggest previously-unstructured field, and the one
    that answers the "good cover image?" half of the north star. ``found`` is
    True/False once art was attempted; ``reason`` is a short machine code
    (``"ok"``/``"404"``/``"network"``/``"oversize"``/``"not-image"``/
    ``"empty"``/``"write-failed"``/``"no-release"``). ``message`` is the human
    one-liner the log view shows — reason-specific, so "the release has no art"
    and "we could not reach the archive" never read the same (see
    :func:`no_art_message`). ``error`` carries the dependency's own diagnostic for
    that reason (the exception text, the HTTP status) so it is never swallowed.
    Best-effort throughout: no field is required.
    """

    mode: str = ""
    found: bool | None = None
    reason: str | None = None
    embedded_count: int = 0
    saved_as: str = ""
    release_id: str = ""
    bytes: int = 0
    format: str = ""
    error: str = ""
    message: str = ""
    # Extra images saved beside the audio (back.jpg / booklet-NN.jpg) — filled by
    # the caller from :func:`save_additional_covers` so the report records the
    # whole cover-art package, not just the front.
    additional_saved: list[str] = field(default_factory=list)
    # The embedded copy's resize under Settings' size limit (TASKS R210), as
    # "3000×3000 to 1000×1000"; "" when it was embedded as found. The saved
    # cover file is never resized.
    embed_resized: str = ""
    # How many times the front cover was asked for (TASKS R425); 0 when it was not
    # (a file the person chose, a disc with no release).
    tries: int = 0
    # Each request that brought no answer or no picture, in the dependency's own
    # words, oldest first. Kept when a later one worked, so a flaky connection is
    # on the record either way.
    failed_tries: list[str] = field(default_factory=list)
    # The back cover, booklet pages or their list we got no answer about, one line
    # each. Not the ones the archive said it does not have.
    additional_failed: list[str] = field(default_factory=list)


# `/front` redirects to the original full-resolution "front" image the
# community uploaded for this release — same image Picard shows. (The
# `/front-500` variants are downscaled thumbnails; we want the good one.)
COVER_URL_TEMPLATE: str = "https://coverartarchive.org/release/{mbid}/front"

# The same front cover at 500 pixels, which the archive makes from the original
# (TASKS R350: the panel shows the cover before the rip). A preview needs no
# more, and a 500-pixel copy is a fraction of an original that can run to megabytes,
# fetched for every disc put in. The rip still embeds the original (`/front`).
PREVIEW_URL_TEMPLATE: str = "https://coverartarchive.org/release/{mbid}/front-500"

# The typed-image manifest (JSON): lists every image for a release with its
# `types` (Front / Back / Booklet / …) and full-size `image` URL. Used to grab
# the back cover and booklet scans, which have no single-shot shortcut like
# `/front` for booklets.
MANIFEST_URL_TEMPLATE: str = "https://coverartarchive.org/release/{mbid}"

# The Cover Art Archive asks clients to identify themselves, same
# convention as MusicBrainz proper.
USER_AGENT: str = "platterpus (https://github.com/rmccann-hub/Platterpus)"

# How long a request may hear nothing, at each step of the connection.
_TIMEOUT_S: float = 30.0
# Covers are typically well under 5 MiB; cap the read so a misbehaving
# server can't balloon memory. Anything larger is treated as "no art".
_MAX_BYTES: int = 30 * 1024 * 1024

# A fetcher takes a URL and returns the response body. Swapped out in
# tests; the default uses urllib with the timeout + UA above.
Fetcher = Callable[[str], bytes]


def _default_fetcher(url: str, limit_s: float | None = None) -> bytes:
    """GET ``url`` with the certificate checked. Raises on failure.

    ``limit_s``, given for a repeated request, bounds the whole of it: the archive
    may keep sending a little at a time, which no timeout on silence ever ends.
    """
    began = time.monotonic()
    timeout_s = _TIMEOUT_S if limit_s is None else min(_TIMEOUT_S, limit_s)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310 — the coverartarchive.org https templates, or a URL that passed image_url_is_ours (http(s) on its own hosts)
    body = bytearray()
    with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 — URLs are the coverartarchive.org https templates or a URL that passed image_url_is_ours (http(s) on its own hosts)
        # Read one byte past the cap so the caller can tell "at the cap"
        # from "over the cap".
        while len(body) <= _MAX_BYTES:
            if limit_s is not None and time.monotonic() - began > limit_s:
                raise TimeoutError("the picture was still arriving when time ran out")
            piece: bytes = response.read1(min(65536, _MAX_BYTES + 1 - len(body)))
            if not piece:
                break
            body += piece
        # What the server said it would send and did not. A connection dropped part
        # way ends the reading without a word, and a JPEG missing its lower half
        # still looks like one to `image_extension`: it would be embedded.
        owed: int | None = response.length
    if owed and len(body) <= _MAX_BYTES:
        raise http.client.IncompleteRead(bytes(body), owed)
    return bytes(body)


def _get(url: str, fetcher: Fetcher | None, retry: CoverRetry | None) -> bytes:
    """GET ``url``: once, or through ``retry``. Raises what the last request raised."""
    if retry is None:
        return (fetcher or _default_fetcher)(url)

    def request(address: str, limit_s: float | None) -> bytes:
        # An injected fetcher takes the address alone; it has no connection to time.
        if fetcher is not None:
            return fetcher(address)
        return _default_fetcher(address, limit_s)

    return retry.fetch(request, url)


def _image_name(extension: str, *, save_file: bool) -> str:
    """The on-disk name for the cover image we are about to write.

    ``metaflac --import-picture-from`` reads from a *file*, so the image always
    lands on disk even when the user only asked to embed it. That scratch write
    used to reuse the canonical library name ``cover.<ext>`` and then delete it
    — so the DEFAULT setting (embed, don't save) silently destroyed a
    ``cover.jpg`` the user had put in the album folder themselves, or one a
    previous save-enabled rip had left there. Re-ripping into an existing folder
    ("Replace") is a real path to that (audit finding, 2026-07-28).

    So the canonical name is used only when we actually intend to keep the file;
    otherwise we write a clearly-temporary sibling that is safe to delete. The
    leading dot keeps it out of the way in a file manager if a crash orphans it.
    """
    return f"cover{extension}" if save_file else f".platterpus-cover-tmp{extension}"


def image_extension(data: bytes) -> str:
    """Return ".jpg"/".png"/".gif" from the image's magic bytes, or "".

    CAA stores JPEG/PNG/GIF (plus PDF for booklets, which `/front` never
    serves). Sniffing the bytes beats trusting a Content-Type header and
    doubles as a sanity check that we got an image at all — an HTML error
    page or truncated body returns "" and is discarded upstream.
    Never raises, for any input.
    """
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    return ""


# The user-facing sentence for each way the fetch can come back empty.
#
# WHY this table exists (2026-07-31): every one of these used to collapse into
# the single line "Cover art: none found for this release", which told an OFFLINE
# user that the *release* has no art. Those are different facts — "nobody ever
# uploaded a cover for this disc" is final, "we could not reach the archive" is
# a temporary failure that says nothing at all about the release — and the
# project's honesty principle forbids reporting one as the other. The wording is
# in a plain dict (not built inline) so the report line, the log line and the
# tests all read the exact same sentence.
_NO_ART_MESSAGES: dict[str, str] = {
    # The archive answered "I have nothing for this release" — the one case where
    # "none found for this release" is the truth.
    "404": "Cover art: none found for this release in the Cover Art Archive "
    "(rip unaffected).",
    # We never got an answer, so we do NOT know whether art exists. Say so.
    "network": "Cover art: could not reach the Cover Art Archive — art was not "
    "fetched, so this release may still have one (rip unaffected).",
    # No release id: the disc was never identified, so there was nothing to ask
    # about. Again not the same as "the release has no art".
    "no-release": "Cover art: the disc was not identified, so there was no "
    "release to look art up for (rip unaffected).",
    # The server answered, but with something unusable. The art may well exist;
    # what failed was this response.
    "empty": "Cover art: the Cover Art Archive returned an empty image — art was "
    "not applied (rip unaffected).",
    "oversize": "Cover art: the image in the Cover Art Archive is too large to "
    "use — art was not applied (rip unaffected).",
    "not-image": "Cover art: the Cover Art Archive's reply was not a JPEG/PNG/GIF "
    "image — art was not applied (rip unaffected).",
}


def no_art_message(reason: str | None) -> str:
    """The user-facing one-liner for a fetch that produced no art.

    Pure and total: an unknown/None ``reason`` still gets an honest sentence that
    *names the reason code* rather than inventing a fact about the release, so a
    reason added later can never silently regress into "none found". Never raises
    — this is on the best-effort cover-art path, which must never break a rip.
    """
    known = _NO_ART_MESSAGES.get(reason or "")
    if known:
        return known
    code = reason or "unknown"
    return f"Cover art: not applied — {code} (rip unaffected)."


def _fetch_front_cover_detailed(
    release_id: str,
    fetcher: Fetcher | None = None,
    url_template: str = COVER_URL_TEMPLATE,
    retry: CoverRetry | None = None,
) -> tuple[bytes | None, str, str]:
    """Fetch the front cover, returning ``(data_or_None, reason, detail)``.

    Same behaviour as :func:`fetch_front_cover` but also reports WHY it came back
    empty, so the report can distinguish a genuine "not in the archive" (``404``)
    from a network problem, an oversized body, or a non-image response. ``reason``
    is ``"ok"`` on success. ``detail`` is the raw diagnostic we got from the
    dependency (the exception text, the HTTP status, the body size) — kept so it
    can land in the log AND in the report's ``error`` field instead of being
    swallowed; it is ``""`` when there is nothing extra to say. Never raises.
    """
    mbid = (release_id or "").strip()
    if not mbid:
        return None, "no-release", "no release id was chosen for this disc"
    # URL-encode the id before interpolating it into the request path. It comes
    # from a MusicBrainz response, so a value containing "/", "?" or "#" (a
    # non-UUID or a tampered response) could otherwise rewrite which resource we
    # fetch; quoting with safe="" turns those into %2F/%3F/%23 so the id can only
    # ever address a (possibly non-existent → 404) release, never escape the path.
    url = url_template.format(mbid=urllib.parse.quote(mbid, safe=""))
    return _fetch_checked(url, mbid, fetcher, retry)


def _fetch_checked(
    url: str, mbid: str, fetcher: Fetcher | None, retry: CoverRetry | None = None
) -> tuple[bytes | None, str, str]:
    """GET ``url`` and check it is an image; :func:`_fetch_front_cover_detailed`'s
    reasons and details, ``mbid`` naming the release in the log. Never raises."""
    try:
        data = _get(url, fetcher, retry)
    except urllib.error.HTTPError as exc:
        # A 404 (release simply has no cover) is the common, expected case —
        # distinguish it from any other HTTP status so the report can say which.
        # Any OTHER status means the archive did not tell us about the release at
        # all, so it is classed with the network failures, not with "no art".
        reason = "404" if exc.code == 404 else "network"
        log.info("cover art fetch for %s returned HTTP %s", mbid, exc.code)
        return None, reason, f"HTTP {exc.code}"
    except FETCH_ERRORS as exc:
        # urllib.error.URLError is an OSError subclass; timeouts are too.
        # ValueError covers a malformed URL from a weird MBID.
        log.info("cover art fetch failed for %s: %s", mbid, exc)
        return None, "network", f"{type(exc).__name__}: {exc}"
    if not data:
        log.info("cover art for %s was empty — ignoring", mbid)
        return None, "empty", "the response body was empty"
    if len(data) > _MAX_BYTES:
        log.info("cover art for %s oversized — ignoring", mbid)
        return None, "oversize", f"{len(data)} bytes exceeds the {_MAX_BYTES}-byte cap"
    if not image_extension(data):
        log.info("cover art response for %s is not a known image — ignoring", mbid)
        return None, "not-image", "the response is not a JPEG/PNG/GIF"
    return data, "ok", ""


def fetch_front_cover_preview(
    release_id: str, fetcher: Fetcher | None = None
) -> tuple[bytes | None, str, str]:
    """The front cover at preview size: ``(data_or_None, reason, detail)``.

    For the disc panel, before the rip (TASKS R350). Asks for the archive's
    500-pixel copy first; a 404 there is asked again at full size, because a
    copy the archive has not made yet is not proof the release has no cover.
    Reasons and details are :func:`_fetch_front_cover_detailed`'s. Never raises.
    """
    data, reason, detail = _fetch_front_cover_detailed(
        release_id, fetcher=fetcher, url_template=PREVIEW_URL_TEMPLATE
    )
    if reason == "404":
        return _fetch_front_cover_detailed(release_id, fetcher=fetcher)
    return data, reason, detail


def fetch_archive_image(
    url: str, fetcher: Fetcher | None = None
) -> tuple[bytes | None, str, str]:
    """One image the Cover Art Archive serves, by its link: ``(data, reason, detail)``.

    For a cover link another service named (CTDB's album details, TASKS R209):
    a link that is not ``http(s)`` on the archive's own hosts is refused before
    any request (:func:`image_url_is_ours`), reason ``"refused"``. Otherwise the
    reasons and details are :func:`_fetch_front_cover_detailed`'s. Never raises.
    """
    if not image_url_is_ours(url):
        return None, "refused", "the link is not the Cover Art Archive's"
    return _fetch_checked(url, url, fetcher)


def fetch_front_cover(release_id: str, fetcher: Fetcher | None = None) -> bytes | None:
    """Return the front-cover image bytes for `release_id`, or None.

    None means "no art" for ANY reason — release not in the archive
    (HTTP 404 is common and normal), network down, oversized or
    unrecognizable response. Callers treat art as a bonus, never a
    requirement, so there is no error to propagate. (See
    :func:`_fetch_front_cover_detailed` for the reason-aware variant the report
    uses.)
    """
    data, _reason, _detail = _fetch_front_cover_detailed(release_id, fetcher=fetcher)
    return data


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


def picture_there(folder: Path, stem: str) -> Path | None:
    """The picture named ``stem`` (``cover``, ``back``…) already in ``folder``, or None."""
    for extension in (".jpg", ".png", ".gif"):
        path = folder / f"{stem}{extension}"
        if path.exists():
            return path
    return None


def save_additional_covers(
    rip_dir: Path,
    release_id: str,
    fetcher: Fetcher | None = None,
    retry: CoverRetry | None = None,
    keep_existing: bool = False,
) -> list[str]:
    """Save the release's BACK cover and BOOKLET scans into ``rip_dir``.

    Reads the Cover Art Archive typed-image manifest for ``release_id`` and
    downloads any Back/Booklet images, saving them as ``back.<ext>`` and
    ``booklet-NN.<ext>`` beside the audio (they can't be embedded in FLAC, so
    they live as files — the front cover is handled by :func:`apply_cover_art`).
    Returns the filenames written (empty when the release has none, or on any
    failure). Best-effort and **never raises** — extra art is a bonus. With
    ``retry``, a request that failed on the network is asked again, and
    ``retry.not_fetched()`` afterwards says what we got no answer about.
    ``keep_existing`` leaves a picture already in the folder alone and does not
    fetch it: the second time round (R427) it is one the first try saved, or one
    the person put there.
    """
    mbid = (release_id or "").strip()
    if not mbid:
        return []
    url = MANIFEST_URL_TEMPLATE.format(mbid=urllib.parse.quote(mbid, safe=""))
    try:
        raw = _get(url, fetcher, retry)
    except FETCH_ERRORS as e:
        log.info("cover-art manifest fetch failed for %s: %s", mbid, e)
        return []
    images = _manifest_images(raw)

    saved: list[str] = []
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
                "cover-art manifest for %s named an image off the archive's hosts; "
                "not fetched: %r",
                mbid,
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
        if keep_existing and picture_there(rip_dir, stem) is not None:
            have_back = have_back or stem == "back"
            continue
        if fetches >= MAX_EXTRA_IMAGES:
            log.warning(
                "cover-art manifest for %s names more than %d back/booklet images; "
                "fetched the first %d",
                mbid,
                MAX_EXTRA_IMAGES,
                MAX_EXTRA_IMAGES,
            )
            break
        fetches += 1
        try:
            data = _get(image_url, fetcher, retry)
        except FETCH_ERRORS as exc:
            log.info("cover image fetch failed (%s) for %s: %s", stem, mbid, exc)
            continue
        ext = image_extension(data or b"")
        if not data or len(data) > _MAX_BYTES or not ext:
            continue
        target = rip_dir / f"{stem}{ext}"
        try:
            target.write_bytes(data)
        except OSError as exc:
            log.warning("could not write %s: %s", target, exc)
            continue
        saved.append(target.name)
        if stem == "back":
            have_back = True
    if saved:
        log.info("saved %d extra cover image(s) for %s: %s", len(saved), mbid, saved)
    return saved


def apply_local_cover_art(
    rip_dir: Path,
    image_path: Path,
    embed: bool,
    save_file: bool,
    metaflac: MetaflacAdapter,
    rip_log: object | None = None,
    max_embed_px: int = 0,
) -> CoverArtResult:
    """Embed/save a user-supplied local image as the cover for ``rip_dir``.

    The "load cover art from a file" path: instead of fetching from the archive,
    use ``image_path`` (an image the user picked) as the front cover — embed it
    into the FLACs and/or save it as ``cover.<ext>``. Mirrors
    :func:`apply_cover_art` so the rip report gets the same structured outcome;
    ``mode`` is recorded as ``"local"`` so the report shows the art came from a
    file. Never raises — a bad/unreadable file degrades to a populated result.

    ``rip_log`` is this rip's already-parsed log when the caller has one; it scopes
    the embed to the files THIS rip wrote (see :func:`_tracks_to_embed_in`).
    ``max_embed_px`` is Settings' limit on the embedded copy (0: none; R210).
    """
    result = CoverArtResult(mode="local")
    try:
        data = image_path.read_bytes()
    except OSError as exc:
        log.warning("could not read chosen cover image %s: %s", image_path, exc)
        result.found = False
        result.reason = "read-failed"
        result.error = str(exc)
        result.message = "Cover art: the chosen image could not be read."
        return result
    extension = image_extension(data)
    if not extension:
        result.found = False
        result.reason = "not-image"
        result.message = "Cover art: the chosen file is not a JPEG/PNG/GIF image."
        return result

    result.found = True
    result.reason = "ok"
    result.bytes = len(data)
    result.format = extension.lstrip(".")
    target = rip_dir / _image_name(extension, save_file=save_file)
    try:
        target.write_bytes(data)
    except OSError as exc:
        log.warning("could not write cover image %s: %s", target, exc)
        result.reason = "write-failed"
        result.error = str(exc)
        result.message = "Cover art: found, but could not be saved (rip unaffected)."
        return result

    embedded = 0
    if embed:
        # The embedded copy honours the size limit (R210); `target` stays full size.
        source, result.embed_resized = cover_resize.embed_source(
            target, data, max_embed_px
        )
        # Scoped to this rip's own masters, never a raw folder glob — see
        # _tracks_to_embed_in for the leftover-file hazard that motivates it.
        for flac_path in _tracks_to_embed_in(rip_dir, rip_log):
            try:
                metaflac.embed_picture(flac_path, source)
                embedded += 1
            except MetaflacError as exc:
                log.warning("cover embed failed for %s: %s", flac_path, exc)
        cover_resize.discard_embed_source(source, target)
    result.embedded_count = embedded
    if not save_file:
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("could not remove temporary cover %s: %s", target, exc)
    else:
        result.saved_as = target.name

    parts: list[str] = []
    if embed:
        parts.append(
            f"embedded in {embedded} track(s){_resized_note(result)}"
            if embedded
            else "chosen, but embedding failed (see the app log)"
        )
    if save_file:
        parts.append(f"saved as {target.name}")
    result.message = (
        "Cover art (from file): " + " and ".join(parts) + "."
        if parts
        else "Cover art: set from file."
    )
    return result


def _resized_note(result: CoverArtResult) -> str:
    """`` (resized from 3000×3000 to 1000×1000)`` after a resize; ``""`` without."""
    return f" (resized from {result.embed_resized})" if result.embed_resized else ""


def plan_actions(
    mode: str,
    ripper_fetches_art: bool,
    release_id: str,
) -> tuple[bool, bool]:
    """Decide what the GUI should do about cover art: (embed, save_file).

    `mode` is the Config.cover_art value — vocabulary inherited from the
    previous backend, reused backend-independently: "" (off), "embed",
    "file", "complete" (both). `ripper_fetches_art` is True when the ripper
    handles art itself (the previous backend did, given a release ID and
    `--cover-art`; cyanrip never does, so the caller passes False) — then
    the GUI stays out of the way. No release ID means the disc was never
    identified, so there is nothing to look up.
    """
    if ripper_fetches_art or not (release_id or "").strip():
        return (False, False)
    embed = mode in ("embed", "complete")
    save_file = mode in ("file", "complete")
    return (embed, save_file)


def fetch_for_rip(
    release_id: str,
    *,
    mode: str,
    fetcher: Fetcher | None = None,
    retry: CoverRetry | None = None,
) -> tuple[bytes | None, CoverArtResult]:
    """Fetch a rip's front cover, and say what came of it. Writes no file.

    The half of :func:`apply_cover_art` that asks, on its own because a cover asked
    for again after the rip (``cover_again``, TASKS R427) needs the same request,
    the same reasons and the same record, and puts the picture in another way.
    Without a picture the result is complete, ``message`` included. Never raises.
    """
    result = CoverArtResult(mode=mode, release_id=(release_id or "").strip())
    data, reason, detail = _fetch_front_cover_detailed(
        release_id, fetcher=fetcher, retry=retry
    )
    stopped = _note_tries(result, reason, detail, retry)
    if data is None:
        result.found = False
        result.reason = reason
        # Keep the dependency's own diagnostic (exception text / HTTP status) on
        # the result so the rip report carries it too — never swallowed.
        result.error = detail
        # Reason-specific wording: an offline user must NOT be told the release
        # has no art (see _NO_ART_MESSAGES).
        result.message = no_art_message(reason)
        if result.tries > 1 or stopped:
            result.message += f" Asked {times_words(result.tries)}{stopped}."
        # ...and the same fact goes to the log file, with the machine-readable
        # reason code, so a bug report explains itself without the user having to
        # remember what the GUI said.
        log.warning(
            "cover art not applied for release %r: reason=%s (%s), asked %s%s",
            result.release_id,
            reason,
            detail or "no further detail",
            times_words(result.tries),
            stopped,
        )
        # Enumerate it too. "good cover image" is a third of the north star, and a
        # missing cover reached the report only as a `cover_art.reason` string that
        # nothing listed as a problem — so a rip with no art looked, in the one list
        # a triager opens, exactly like a rip with art.
        #
        # `info` when the release genuinely has no art (nothing went wrong), and
        # `warning` when we could not find out — the distinction the reason code
        # already carries and no severity reflected.
        diagnostics.record(
            diagnostics.INFO if reason == "404" else diagnostics.WARNING,
            "coverart.fetch_failed",
            f"cover art was not applied (reason: {reason}) — {result.message}",
            tool="Cover Art Archive (HTTP)",
            detail=f"release {result.release_id or '(unknown)'}, "
            f"asked {times_words(result.tries)}{stopped}: "
            + ("; then ".join(result.failed_tries) or detail or "no further detail"),
            where="adapters.cover_art.fetch_and_apply",
        )
        return None, result

    result.found = True
    result.reason = "ok"
    result.bytes = len(data)
    result.format = (image_extension(data) or ".jpg").lstrip(".")
    return data, result


def apply_cover_art(
    rip_dir: Path,
    release_id: str,
    embed: bool,
    save_file: bool,
    metaflac: MetaflacAdapter,
    fetcher: Fetcher | None = None,
    mode: str = "",
    rip_log: object | None = None,
    max_embed_px: int = 0,
    retry: CoverRetry | None = None,
) -> CoverArtResult:
    """Fetch the front cover and embed/save it in `rip_dir`'s FLACs.

    Returns a :class:`CoverArtResult` — a structured outcome the rip report
    serializes, whose ``message`` is the one-line human summary for the log view
    (this runs after the rip, so the status line already shows the fidelity
    verdict — this goes to the log instead). ``mode`` is the Config.cover_art
    value, recorded so the report knows art was *requested*. ``rip_log`` is this
    rip's already-parsed log when the caller has one; it scopes the embed to the
    files THIS rip wrote (see :func:`_tracks_to_embed_in`). ``max_embed_px`` is
    Settings' limit on the embedded copy (0: none; R210). ``retry`` asks again
    when the connection failed (R425); without it, once. Never raises:
    per-file embed failures are logged and counted, everything else degrades to
    a populated result.
    """
    data, result = fetch_for_rip(release_id, mode=mode, fetcher=fetcher, retry=retry)
    if data is None:
        return result
    # metaflac imports from a file, so the image always lands on disk
    # first; when only embedding was requested it's removed afterwards.
    extension = f".{result.format}"
    image_path = rip_dir / _image_name(extension, save_file=save_file)
    try:
        image_path.write_bytes(data)
    except OSError as exc:
        log.warning("could not write cover image %s: %s", image_path, exc)
        result.reason = "write-failed"
        result.error = str(exc)
        result.message = "Cover art: found, but could not be saved (rip unaffected)."
        return result

    embedded = 0
    # Scoped to this rip's own masters, never a raw folder glob — see
    # _tracks_to_embed_in for the leftover-file hazard that motivates it.
    flac_files = _tracks_to_embed_in(rip_dir, rip_log)
    if embed:
        # The embedded copy honours the size limit (R210); the saved file does not.
        source, result.embed_resized = cover_resize.embed_source(
            image_path, data, max_embed_px
        )
        for flac_path in flac_files:
            try:
                metaflac.embed_picture(flac_path, source)
                embedded += 1
            except MetaflacError as exc:
                log.warning("cover embed failed for %s: %s", flac_path, exc)
        cover_resize.discard_embed_source(source, image_path)
    result.embedded_count = embedded

    if not save_file:
        try:
            image_path.unlink(missing_ok=True)
        except OSError as exc:  # purely cosmetic leftover; log and move on
            log.warning("could not remove temporary cover %s: %s", image_path, exc)
    else:
        result.saved_as = image_path.name

    # Build the outcome line from what actually happened.
    parts: list[str] = []
    if embed:
        if embedded:
            parts.append(f"embedded in {embedded} track(s){_resized_note(result)}")
        else:
            parts.append("found, but embedding failed (see the app log)")
    if save_file:
        parts.append(f"saved as {image_path.name}")
    result.message = (
        "Cover art: " + " and ".join(parts) + "." if parts else "Cover art: fetched."
    )
    if result.failed_tries:
        result.message += f" The archive answered on try {result.tries}."
    return result


def _note_tries(
    result: CoverArtResult, reason: str, detail: str, retry: CoverRetry | None
) -> str:
    """Put how often the cover was asked for on ``result``.

    Returns why we stopped before the last try, as words to append to a sentence
    ("; Platterpus was closing"), or "".
    """
    if reason == "no-release":  # nothing to ask about, so nothing was asked
        return ""
    record = retry.last() if retry is not None else None
    if record is None:  # asked once, with no retry
        result.tries = 1
        result.failed_tries = [detail] if reason in ("network", "404") else []
        return ""
    result.tries = record.tries
    result.failed_tries = list(record.errors)
    return f"; {record.stopped}" if record.stopped else ""
