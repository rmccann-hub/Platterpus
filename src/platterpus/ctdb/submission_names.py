# SPDX-License-Identifier: GPL-3.0-only
"""Three values a CTDB submission needs that the rip does not state as CTDB wants them.

TASKS R43. Each is written from the source that defines it, cited, and tested
against a committed artifact where one exists:

* :func:`toc_id`: the server's own key for a disc, the ``TOCID`` EAC's CTDB plugin
  prints (``[CTDB TOCID: rbv6HzZ9MTKJWoGvgrfulbDjYqI-] found``,
  ``output_reference/EAC_flac/eac_baseline_police_classics.log:257``). The server
  makes it in ``phpCTDB::toc2tocid`` (``cuetools-database/phpctdb/ctdb.php:
  129-144``): each audio track's start after the first, and the lead-out, minus
  the first's, as 8 upper-case hex digits, the string padded with ``0`` to 800,
  SHA-1, base64 with ``+/=`` written ``._-``. The dry run prints it, so a person
  can see the submission is keyed to the disc EAC keyed.
* :func:`ctdb_drive_name`: the drive's name in the EAC plugin's form, which the
  server's drive list and its one-submission-per-user-and-drive rule read
  (``submit2.php:175-177,186-190``). The plugin splits EAC's drive name on spaces,
  pads the first word (the vendor) to 8 and joins the rest after ``" -"``
  (``CUETools.CTDB.EACPlugin/Plugin.cs:120-123``), so EAC's ``PIONEER BD-RW
  BDR-209D`` is sent as ``PIONEER  - BD-RW   BDR-209D``. cyanrip names the drive
  by the INQUIRY fields, vendor padded to 8 then the 16-character product
  (``PIONEER  BD-RW   BDR-209D 1.51 SCSI CD-ROM``, every report's ``rip.drive``),
  so we take vendor and product from those columns and hand the plugin's rule the
  string EAC would have.
* :func:`quality`: CUERipper's 0 to 100, ``100 * (1 - log(failed sectors + 1) /
  log(audio sectors + 1))`` (``CUERipper/frmCUERipper.cs:545-547``). The server
  refuses a new entry below 50 (``submit2.php:152``). A rip we submit has no read
  errors (``submission_eligibility``), so it is 100, as EAC's plugin also gives a
  rip whose test and copy agree (``Plugin.cs:284``).

Pure; each never raises.
"""

from __future__ import annotations

import base64
import hashlib
import math
from typing import Final

#: The INQUIRY vendor field's width, which both cyanrip's banner and the plugin pad to.
VENDOR_WIDTH: Final[int] = 8
#: The INQUIRY product field's width.
PRODUCT_WIDTH: Final[int] = 16
#: The longest banner read: a real one is about 45 characters.
_MAX_BANNER: Final[int] = 200


def toc_id(toc: str) -> str | None:
    """The server's TOCID for a ``toc=`` string (``0:14487:…:268707``), or None.

    A leading ``-`` marks a data track (``ctdb.php:199-218``); only the audio run
    counts, and an Enhanced CD's lead-out is taken back by its 11,400-sector gap
    (``:136-137``). None for a string that is not numbers. Never raises.
    """
    parts = toc.split(":") if isinstance(toc, str) else []
    if len(parts) < 2:
        return None
    data = [p.startswith("-") for p in parts]
    numbers: list[int] = []
    for part in parts:
        digits = part[1:] if part.startswith("-") else part
        if not (digits.isascii() and digits.isdigit()):
            return None
        numbers.append(int(digits))
    first = 1
    while first < len(parts) and data[first - 1]:
        first += 1
    audio = 0
    while first + audio < len(parts) and not data[first + audio - 1]:
        audio += 1
    if audio < 1:
        return None
    pregap = numbers[first - 1]
    text = "".join(f"{n - pregap:08X}" for n in numbers[first : first + audio - 1])
    enhanced = first == 1 and audio < len(parts) - 1
    lead_out = numbers[first + audio - 1] - (11400 if enhanced else 0)
    text = (text + f"{lead_out - pregap:08X}").ljust(800, "0")
    digest = base64.b64encode(hashlib.sha1(text.encode("ascii")).digest()).decode()  # noqa: S324 — the server's own key, not a security use
    return digest.replace("+", ".").replace("/", "_").replace("=", "-")


def eac_plugin_drive_name(eac_drive: str) -> str:
    """The EAC plugin's rule, on EAC's own drive name (``Plugin.cs:120-123``)."""
    words = eac_drive.split(" ")
    name = words[0].ljust(VENDOR_WIDTH) + " -"
    for word in words[1:]:
        name += " " + word
    return name


def ctdb_drive_name(banner: object) -> str:
    """The drive's name as EAC's plugin would send it, from cyanrip's banner; "" if unknown.

    ``banner`` is ``rip.drive`` (libcdio's ``vendor product revision interface
    CD-ROM``) or the fork's ``Drive used:`` value (``vendor product (revision
    r)``). Vendor and product are the fixed-width INQUIRY columns when the banner
    has them (a space after the 8th character); otherwise the first word and the
    rest, as the plugin itself splits. Never raises.
    """
    if not isinstance(banner, str) or not banner.strip() or len(banner) > _MAX_BANNER:
        return ""
    text = banner.split("(revision", 1)[0].rstrip()
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text):
        return ""
    if (
        len(text) > VENDOR_WIDTH
        and text[VENDOR_WIDTH] == " "
        and text[:VENDOR_WIDTH].strip()
    ):
        vendor = text[:VENDOR_WIDTH].strip()
        product = text[VENDOR_WIDTH + 1 : VENDOR_WIDTH + 1 + PRODUCT_WIDTH].rstrip()
    else:
        vendor, _, product = text.strip().partition(" ")
        product = product.strip()
    if not vendor or not product:
        return ""
    return eac_plugin_drive_name(f"{vendor} {product}")


def quality(failed_sectors: int, audio_sectors: int) -> int:
    """CUERipper's quality figure, 0 to 100; 0 for inputs that are not counts."""
    if (
        isinstance(failed_sectors, bool)
        or isinstance(audio_sectors, bool)
        or not isinstance(failed_sectors, int)
        or not isinstance(audio_sectors, int)
        or failed_sectors < 0
        or audio_sectors < 1
    ):
        return 0
    value = 100 * (1.0 - math.log(failed_sectors + 1) / math.log(audio_sectors + 1))
    return max(0, min(100, int(value)))
