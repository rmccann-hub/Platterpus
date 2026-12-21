# SPDX-License-Identifier: GPL-3.0-only
"""A drive's serial number, hidden in what is sent or filed (TASKS R407, KDD-53).

**Why.** The owner's word of 2026-12-21: *"Hide it from now on."* cyanrip's
``--diagnostics`` record keeps the drive's GET CONFIGURATION reply raw, as hex, at
``drive_declared.configuration.bytes``, and its feature **0108h, Logical Unit
Serial Number**, is the drive's serial in ASCII (MMC-6). Every rip's ``-j``
record, every report that embeds one, drive setup's kept record and every bundle
carry it. We never need the serial to diagnose a drive, and it names one.

**What changes, and only that.** In a reply, 0108h's DATA bytes become ``*``
(``2A``), as many as there were, so the reply keeps its length and still parses
(:func:`mask_configuration`). Wherever else the text carries that serial, as hex
in either case (on a byte boundary of a hex run) or as text (not inside a longer
word), it becomes a mask of the same length (:func:`mask_serials`), counted.

**Only on what is sent or filed**: the bundle's members and Copy diagnostics
(``export_redaction.redact_all``) and ``scripts/evidence_file.py``'s staging.
The rips' own files and every other file on the user's machine keep the raw
reply: the copy that is sent is masked, never the file it was copied from.

**How a reply is found without a JSON parser**, so a record embedded in a report
or a pasted diagnostic is covered alike: a hex run that is a ``"configuration"``
object's ``"bytes"`` value, or, anywhere else, one with MMC's shape (an 8-byte
header, features in ascending order from 0000h, the Profile List, and an ASCII
serial), which a SHA-256 or a CRC does not have.

**Not searched for elsewhere:** a serial shorter than :data:`MIN_SEARCHED_CHARS`
or one character repeated (a blank, ``000000``, our own mask) is masked in its
reply only, since a search for ``0000`` would rewrite unrelated evidence.

Pure apart from :func:`this_machines_drive_serials`. Qt-free; never raises.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from platterpus.drive_declared_pages import hex_bytes

log = logging.getLogger(__name__)

#: GET CONFIGURATION feature 0108h, *Logical Unit Serial Number* (MMC-6).
SERIAL_FEATURE: Final[int] = 0x0108
MASK_BYTE: Final[int] = 0x2A  # what a serial's bytes become: ASCII ``*``
MASK_CHAR: Final[str] = "*"
#: The shortest serial searched for outside its own reply (see the docstring).
MIN_SEARCHED_CHARS: Final[int] = 6
#: A GET CONFIGURATION reply's header, before the first feature descriptor.
_HEADER_BYTES: Final[int] = 8
#: A feature descriptor's own header: code (2), version and flags (1), length (1).
_DESCRIPTOR_BYTES: Final[int] = 4
#: The most features walked in one reply; a feature code is 16 bits.
_MAX_FEATURES: Final[int] = 4096
#: The longest reply read out of one hex run: GET CONFIGURATION's largest one.
_MAX_REPLY_BYTES: Final[int] = 0xFFFF + _HEADER_BYTES
#: A hex run long enough to hold a header and one feature descriptor.
_REPLY_RUN: Final[re.Pattern[str]] = re.compile(r"[0-9A-Fa-f]{24,}")
#: A hex run long enough to hold a searched serial's hex (two digits a byte).
_SEARCH_RUN: Final[re.Pattern[str]] = re.compile(r"[0-9A-Fa-f]{12,}")
#: The JSON just before a ``"configuration"`` object's ``"bytes"`` value, read in
#: the :data:`_KEY_WINDOW` characters before a hex run.
_CONFIGURATION_KEY: Final[re.Pattern[str]] = re.compile(
    r'"configuration"[ \t\r\n]{0,8}:[ \t\r\n]{0,8}\{[^{}]{0,240}?'
    r'"bytes"[ \t\r\n]{0,8}:[ \t\r\n]{0,8}"\Z'
)
_KEY_WINDOW: Final[int] = 320
#: ASCII upper case to lower case, one character for one, so positions survive.
_ASCII_LOWER: Final[dict[int, int]] = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


@dataclass(frozen=True)
class Masked:
    """What :func:`mask_serials` did to one text. Never an exception."""

    text: str
    #: Occurrences masked: each reply's serial, and each hex or text occurrence
    #: of a serial elsewhere. A reply already masked counts zero.
    count: int = 0
    #: How many distinct serials were searched for. A number, never a value.
    serials: int = 0
    #: False only when the text could not be examined: zero then means "not looked".
    examined: bool = True


def _is_serial_text(data: bytes, *, padded: bool = True) -> bool:
    """MMC's serial is printable ASCII; a padding NUL is tolerated if ``padded``."""
    return all(0x20 <= b < 0x7F or (padded and b == 0) for b in data)


def serial_span(reply: bytes, *, strict: bool = False) -> tuple[int, int] | None:
    """Where 0108h's data bytes lie in a GET CONFIGURATION reply, or None.

    ``strict`` asks the reply to have MMC's shape as well (Profile List first,
    codes ascending, an ASCII serial), for a hex run nothing labels as a reply.
    A feature cut short by the reply's end is kept as far as it goes. A zero-length
    0108h has no data, so it gives None.
    """
    if len(reply) < _HEADER_BYTES + _DESCRIPTOR_BYTES:
        return None
    end = len(reply)
    if strict:
        end = min(end, 4 + int.from_bytes(reply[0:4], "big"))
    index, last = _HEADER_BYTES, -1
    for _ in range(_MAX_FEATURES):
        if index + _DESCRIPTOR_BYTES > end:
            return None
        code = int.from_bytes(reply[index : index + 2], "big")
        if strict and (code <= last or (last < 0 and code != 0)):
            return None
        length = reply[index + 3]
        if code == SERIAL_FEATURE:
            start = index + _DESCRIPTOR_BYTES
            stop = min(len(reply), start + length)
            if stop <= start or (strict and not _is_serial_text(reply[start:stop])):
                return None
            return start, stop
        if strict and code > SERIAL_FEATURE:
            return None
        last = code
        index += _DESCRIPTOR_BYTES + length
    return None


def serial_from_configuration(reply: bytes | str | None) -> bytes | None:
    """The serial's bytes as the drive gave them (padding kept), or None.

    ``reply`` is the bytes, or their hex as the record keeps them. Never raises.
    """
    raw = reply if isinstance(reply, bytes) else hex_bytes(reply)
    span = serial_span(raw) if raw is not None else None
    return None if raw is None or span is None else raw[span[0] : span[1]]


def mask_configuration(reply: bytes) -> bytes:
    """``reply`` with only 0108h's data bytes replaced by ``*``. Never raises.

    Same length, every other byte the drive's own, so the reply still parses.
    """
    span = serial_span(reply)
    if span is None:
        return reply
    start, stop = span
    return reply[:start] + bytes([MASK_BYTE]) * (stop - start) + reply[stop:]


def _core(data: bytes) -> bytes:
    """A serial without the spaces and NULs a drive pads it with."""
    return data.strip(b" \x00")


def _searchable(core: bytes) -> bool:
    """Long enough and varied enough to search for without rewriting other text."""
    return (
        len(core) >= MIN_SEARCHED_CHARS
        and len(set(core)) >= 2
        and any(chr(b).isalnum() for b in core if b < 0x80)
    )


def _mask_hex(digits: int, run: str) -> str:
    """``2A`` repeated over ``digits`` hex digits, in ``run``'s letter case."""
    lower = any(c in "abcdef" for c in run) and not any(c in "ABCDEF" for c in run)
    return ("2a" if lower else "2A") * (digits // 2)


def _mask_replies(text: str) -> tuple[str, int, set[bytes]]:
    """Every reply's serial masked in place; the count and the serials found."""
    pieces: list[str] = []
    at = count = 0
    found: set[bytes] = set()
    for run in _REPLY_RUN.finditer(text):
        digits = run.group(0)[: 2 * _MAX_REPLY_BYTES]
        digits = digits[: len(digits) - len(digits) % 2]
        reply = bytes.fromhex(digits)
        keyed = _CONFIGURATION_KEY.search(
            text, max(0, run.start() - _KEY_WINDOW), run.start()
        )
        span = serial_span(reply, strict=keyed is None)
        if span is None:
            continue
        data = reply[span[0] : span[1]]
        if data != bytes([MASK_BYTE]) * len(data):
            count += 1
        start, stop = run.start() + 2 * span[0], run.start() + 2 * span[1]
        pieces += [text[at:start], _mask_hex(stop - start, run.group(0))]
        at = stop
        if _searchable(_core(data)):
            found.add(_core(data))
    pieces.append(text[at:])
    return "".join(pieces), count, found


def _mask_hex_occurrences(text: str, core: bytes) -> tuple[str, int]:
    """``core``'s hex, either case, on a byte boundary of a hex run, masked."""
    needle = core.hex()
    pieces: list[str] = []
    at = count = 0
    for run in _SEARCH_RUN.finditer(text):
        low = run.group(0).lower()
        pos = low.find(needle)
        while pos >= 0:
            if pos % 2:
                pos = low.find(needle, pos + 1)
                continue
            start = run.start() + pos
            pieces += [text[at:start], _mask_hex(len(needle), run.group(0))]
            at = start + len(needle)
            count += 1
            pos = low.find(needle, pos + len(needle))
    pieces.append(text[at:])
    return "".join(pieces), count


def _is_word_char(text: str, index: int) -> bool:
    """Whether ``text[index]`` is an ASCII letter or digit (False off either end)."""
    return 0 <= index < len(text) and text[index].isascii() and text[index].isalnum()


def _mask_text_occurrences(text: str, serial: str) -> tuple[str, int]:
    """``serial`` as text, in any letter case, not inside a longer word, masked."""
    # `str.lower` keeps an ASCII text's length; elsewhere only ASCII is folded.
    low = text.lower() if text.isascii() else text.translate(_ASCII_LOWER)
    needle = serial.translate(_ASCII_LOWER)
    pieces: list[str] = []
    at = count = 0
    pos = low.find(needle)
    while pos >= 0:
        stop = pos + len(needle)
        if _is_word_char(text, pos - 1) or _is_word_char(text, stop):
            pos = low.find(needle, pos + 1)
            continue
        pieces += [text[at:pos], MASK_CHAR * len(needle)]
        at, count = stop, count + 1
        pos = low.find(needle, stop)
    pieces.append(text[at:])
    return "".join(pieces), count


def _as_core(value: str | bytes) -> bytes:
    return _core(
        value if isinstance(value, bytes) else value.encode("utf-8", "replace")
    )


def declared_serials(text: str) -> list[bytes]:
    """Every searchable serial a reply in ``text`` declares. Never raises.

    For a caller that redacts in pieces, so each is searched for every serial.
    """
    try:
        return sorted(_mask_replies(text)[2])
    except Exception:  # noqa: BLE001 — a parser of external text never raises
        log.warning("could not look for drive serial numbers", exc_info=True)
        return []


def mask_serials(text: str, known: Iterable[str | bytes] = ()) -> Masked:
    """``text`` with every drive serial masked, each occurrence counted.

    The serials are the ones a GET CONFIGURATION reply in ``text`` declares, plus
    ``known`` (a drive's serial as this machine's drive profiles hold it, or ones
    found in other texts). The text keeps its length. Never raises: on a failure
    nobody foresaw, the text comes back unchanged with ``examined`` False.
    """
    try:
        masked, count, found = _mask_replies(text)
        found |= {core for core in map(_as_core, known) if _searchable(core)}
        for core in sorted(found, key=lambda core: (-len(core), core)):
            masked, n = _mask_hex_occurrences(masked, core)
            count += n
            if _is_serial_text(core, padded=False):
                masked, n = _mask_text_occurrences(masked, core.decode("ascii"))
                count += n
        return Masked(masked, count, len(found))
    except Exception:  # noqa: BLE001 — a parser of external text never raises
        log.warning("could not mask drive serial numbers", exc_info=True)
        return Masked(text, examined=False)


def this_machines_drive_serials() -> list[str]:
    """The serial of each drive this machine has a profile for. Never raises.

    As the kernel reports it (``drive_profiles.read_drive_identity``); a profile's
    key carries it (``sn:<drive>:<serial>``), so a log line naming a profile names
    a serial with no reply beside it. Empty when no profile holds one.
    """
    try:
        # Here, not at the top: the store imports the drive model, which the
        # redaction every bundle member passes through has no other need for.
        from platterpus.drive_profile_store import DriveProfileStore

        return sorted({p.serial for p in DriveProfileStore.load().all() if p.serial})
    except Exception:  # noqa: BLE001 — a bundle or a paste must still be made
        log.warning("could not read the drive profiles' serials", exc_info=True)
        return []
