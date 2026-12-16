# SPDX-License-Identifier: GPL-3.0-only
"""A CTDB submission, built exactly as CUETools builds it, and never sent from here (TASKS R43).

**What a submission is.** After a rip, EAC's CTDB plugin and CUERipper tell the
CUETools database what they read: a multipart POST to ``submit2.php`` that either
confirms each entry the rip matches or adds a new one. Everything here is read in
CUETools' own source, ``gchudov/cuetools.net@f2ec33486c23``, and in the server's
published ``cuetools-database`` source (2016-03-18, the newest public):

* the fields and their ORDER, ``CUETools.CTDB/CUEToolsDB.cs:379-400`` (a
  ``NameValueCollection`` keeps the order keys were added): ``parityfile`` (only
  on the second POST), ``parity``, ``syndrome``, ``confirmid`` (a confirmation
  only), ``ctdb``, ``npar``, ``maxid``, ``toc``, ``crc32``, ``trackcrcs``,
  ``confidence``, ``userid``, ``quality``, then ``drivename``, ``barcode``,
  ``artist``, ``title`` only when not empty;
* the values: ``crc32`` the whole-disc CRC as a SIGNED decimal (``(int)``,
  ``:392``); ``trackcrcs`` each track's CRC as 8 lower-case hex digits, spaces
  between (``CUETools.AccurateRip/CDRepair.cs:90-96``); ``syndrome`` the first
  column's ``npar`` syndromes as little-endian 16-bit words, base64
  (``ParityToSyndrome.Syndrome2Bytes``, ``Parity2Syndrome.cs:42-55``); ``parity``
  the first column's 8 parity words, base64 (:mod:`platterpus.ctdb.syndrome_parity`);
* the body: each part ``--boundary``, its headers, a blank line, the value as
  UTF-8 and a CRLF, form fields before the file, then ``--boundary--``
  (``CUETools.CTDB/UploadHelper/HttpUploadHelper.cs:34-111``, ``MimePart.cs:30-48``;
  ``AppendLine`` is CRLF on Windows, where EAC runs). The file part is named
  ``parityfile``, ``filename="data.bin"``, ``application/octet-stream`` (``:381``);
* a SECOND POST, with the whole syndrome record as that file, only when the server
  answers ``parity needed`` (``CUEToolsDB.cs:310-335``).

One difference, on purpose: CUETools' boundary is ten dashes and the clock's ticks
in hex (``HttpUploadHelper.cs:67``). Ours is ten dashes and a hash of the body's
own content, so the same rip builds the same bytes twice, which is what TASKS
R43's acceptance step 3 compares. A boundary is any string the body does not hold
(RFC 2046 §5.1.1); the server's PHP reads either.

**What is sent about the person** (the owner's answer of 2026-12-16): a random ID
made once per install, never taken from the machine (:mod:`platterpus.ctdb_user_id`;
CUETools sends a hash of the machine's identifiers, ``CUEToolsDB.cs:282-308``),
and the drive's name in the EAC plugin's form (:mod:`platterpus.ctdb.submission_names`).
The server also keeps the sender's IP address (``submit2.php:100-107``).

Pure, no I/O, no network. Inputs are checked here (CLAUDE.md: outputs to a
dependency satisfy its contract, range as well as syntax): :func:`check` returns
each problem in words and :func:`form_fields` refuses a submission with any.
"""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from platterpus.ctdb.metadata_checks import clean_text
from platterpus.ctdb.syndrome_parity import MAX_NPAR, syndromes_to_parity
from platterpus.ctdb_user_id import valid_user_id

#: The protocol version CUETools sends (``CUEToolsDB.cs:388``).
PROTOCOL: Final[str] = "2"
#: How many syndromes the ``parity`` sample is made from (``GetSyndrome(8, 1, …)``).
PARITY_SAMPLE_NPAR: Final[int] = 8
#: The second POST's file part, as CUETools names it (``CUEToolsDB.cs:381``).
PARITY_FILE_NAME: Final[str] = "data.bin"
PARITY_FILE_TYPE: Final[str] = "application/octet-stream"
#: The words CUETools puts before the boundary's distinct part.
BOUNDARY_PREFIX: Final[str] = "----------"
#: CRLF, which .NET's ``AppendLine`` writes on Windows.
_CRLF: Final[bytes] = b"\r\n"


@dataclass(frozen=True)
class Submission:
    """One POST's content, before it is turned into bytes.

    ``syndromes`` are the first column's syndromes at the alignment submitted
    (CUETools' ``GetSyndrome(npar, 1, offset)``): 16 on the first POST, the
    server's ``npar`` on a second. ``parity_file`` is the whole record a second
    POST carries (``npar`` rows of 11,760 little-endian words), ``None`` on the
    first. ``confirm_id`` is the entry a matching rip confirms, ``None`` for a new
    entry. ``crc32`` and ``track_crcs`` are unsigned 32-bit values.
    """

    toc: str
    crc32: int
    track_crcs: tuple[int, ...]
    syndromes: tuple[int, ...]
    max_id: int
    quality: int
    user_id: str
    confirm_id: str | None = None
    drive_name: str = ""
    artist: str = ""
    title: str = ""
    barcode: str = ""
    #: CUETools sends 1 for every confirmation (``CUEToolsDB.cs:320``) and the EAC
    #: plugin 1 for a new entry too (``CUETools.CTDB.EACPlugin/Plugin.cs:277``);
    #: the server never reads it (``submit2.php`` has no ``$_POST['confidence']``).
    confidence: int = 1
    parity_file: bytes | None = None


def _u32(value: object) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 0 <= value <= 0xFFFFFFFF
    )


def check(sub: Submission) -> list[str]:
    """Every way ``sub`` breaks the server's contract, in words; ``[]`` when none.

    Range and character set, not only type: a TOC of colon-separated numbers, 32-bit
    CRCs, 1 to 16 syndromes of 16 bits with at least the 8 the parity sample needs,
    a whole-number id, quality 0 to 100, a valid random ID, and texts with no control
    character and at most 300 characters (``metadata_checks.clean_text``, the rule
    CTDB's own answers meet on the way in). Never raises.
    """
    problems: list[str] = []
    parts = sub.toc.split(":") if isinstance(sub.toc, str) else []
    if len(parts) < 2 or not all(
        p.lstrip("-").isdigit() and p.isascii() for p in parts
    ):
        problems.append(f"the TOC {sub.toc!r} is not colon-separated sector numbers")
    if not _u32(sub.crc32):
        problems.append(f"the disc CRC {sub.crc32!r} is not a 32-bit value")
    if not sub.track_crcs or not all(_u32(c) for c in sub.track_crcs):
        problems.append("the track CRCs are missing or not 32-bit values")
    words = sub.syndromes
    if not PARITY_SAMPLE_NPAR <= len(words) <= MAX_NPAR or not all(
        isinstance(w, int) and not isinstance(w, bool) and 0 <= w <= 0xFFFF
        for w in words
    ):
        problems.append(
            f"the syndromes must be {PARITY_SAMPLE_NPAR} to {MAX_NPAR} 16-bit words"
        )
    if (
        isinstance(sub.max_id, bool)
        or not isinstance(sub.max_id, int)
        or sub.max_id < 0
    ):
        problems.append(f"maxid {sub.max_id!r} is not a whole number")
    if sub.confirm_id is not None and not (
        sub.confirm_id.isascii() and sub.confirm_id.isdigit()
    ):
        problems.append(f"confirmid {sub.confirm_id!r} is not an entry number")
    if (
        isinstance(sub.quality, bool)
        or not isinstance(sub.quality, int)
        or not 0 <= sub.quality <= 100
    ):
        problems.append(f"quality {sub.quality!r} is not 0 to 100")
    if not valid_user_id(sub.user_id):
        problems.append("the user ID is not this install's random ID")
    for name in ("drive_name", "artist", "title", "barcode"):
        value = getattr(sub, name)
        if clean_text(value) != value:
            problems.append(
                f"{name} has a control character, edge spaces or is too long"
            )
    if sub.parity_file is not None and (
        not sub.parity_file or len(sub.parity_file) % (2 * 11760)
    ):
        problems.append("the parity file is not whole rows of 11,760 words")
    return problems


def _b64_words(words: Sequence[int]) -> str:
    """Little-endian 16-bit words, base64 (``Syndrome2Bytes`` for one column)."""
    return base64.b64encode(b"".join(w.to_bytes(2, "little") for w in words)).decode()


def signed32(value: int) -> int:
    """``value`` as C#'s ``(int)`` cast reads a ``uint``: above 2**31 goes negative."""
    return value - (1 << 32) if value >= 1 << 31 else value


def form_fields(sub: Submission) -> tuple[tuple[str, str], ...]:
    """The POST's fields, name and value, in CUETools' order (module docstring).

    ``ValueError`` naming every problem :func:`check` finds: a submission that
    breaks the server's contract is not built at all.
    """
    problems = check(sub)
    if problems:
        raise ValueError("; ".join(problems))
    fields: list[tuple[str, str]] = []
    if sub.parity_file is not None:
        fields.append(("parityfile", "1"))
    sample = syndromes_to_parity(sub.syndromes[:PARITY_SAMPLE_NPAR])
    fields.append(("parity", _b64_words(sample)))
    fields.append(("syndrome", _b64_words(sub.syndromes)))
    if sub.confirm_id is not None:
        fields.append(("confirmid", sub.confirm_id))
    fields += [
        ("ctdb", PROTOCOL),
        ("npar", str(len(sub.syndromes))),
        ("maxid", str(sub.max_id)),
        ("toc", sub.toc),
        ("crc32", str(signed32(sub.crc32))),
        ("trackcrcs", " ".join(f"{c:08x}" for c in sub.track_crcs)),
        ("confidence", str(sub.confidence)),
        ("userid", sub.user_id),
        ("quality", str(sub.quality)),
    ]
    for name, value in (
        ("drivename", sub.drive_name),
        ("barcode", sub.barcode),
        ("artist", sub.artist),
        ("title", sub.title),
    ):
        if value:
            fields.append((name, value))
    return tuple(fields)


def _parts(
    fields: Sequence[tuple[str, str]], parity_file: bytes | None, boundary: str
) -> bytes:
    out = bytearray()
    for name, value in fields:
        out += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        out += value.encode("utf-8") + _CRLF
    if parity_file is not None:
        out += (
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="parityfile"; filename="{PARITY_FILE_NAME}"\r\n'
            f"Content-Type: {PARITY_FILE_TYPE}\r\n\r\n"
        ).encode()
        out += parity_file + _CRLF
    out += f"--{boundary}--\r\n".encode()
    return bytes(out)


def boundary_for(fields: Sequence[tuple[str, str]], parity_file: bytes | None) -> str:
    """Ten dashes and 16 hex digits of a hash of the content: the same rip, the same bytes."""
    digest = hashlib.sha256()
    for name, value in fields:
        digest.update(name.encode() + b"\0" + value.encode("utf-8") + b"\0")
    digest.update(parity_file or b"")
    return BOUNDARY_PREFIX + digest.hexdigest()[:16]


def multipart_body(sub: Submission) -> tuple[bytes, str]:
    """``(body, content type)`` for ``sub``: the bytes CUETools would put on the wire.

    ``ValueError`` from :func:`form_fields`, or when the boundary occurs in a value
    (a body that holds its own boundary would end early on the server).
    """
    fields = form_fields(sub)
    boundary = boundary_for(fields, sub.parity_file)
    if any(boundary in value for _name, value in fields) or (
        sub.parity_file is not None and boundary.encode() in sub.parity_file
    ):
        raise ValueError("the body holds its own boundary")
    body = _parts(fields, sub.parity_file, boundary)
    return body, f"multipart/form-data; boundary={boundary}"
