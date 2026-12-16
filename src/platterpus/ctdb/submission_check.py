# SPDX-License-Identifier: GPL-3.0-only
"""Compare a dry-run submission with what CTDB already holds for the entry (TASKS R43).

Step 1 of R43's acceptance: the reference disc's dry run must equal what CTDB
stores for entry 32115, *"the same TOC and CRCs, and our parity/recovery data
byte-identical to CTDB's stored copy"*. Each comparison is the one the server
itself makes on a confirmation (``submit2.php:133-147``), plus the record:

* ``toc``: the dry run's TOC is the one CTDB was looked up by (an exact,
  ``fuzzy=0`` lookup returns only entries with that track list);
* ``crc32``: the signed decimal, read back to 32 bits, equals the entry's;
* ``trackcrcs``: every track's, in order, equals the entry's ``trackcrcs``;
* ``syndrome``: our first column equals the entry's ``syndrome`` attribute, as
  the server compares them (the shorter length, ``:143-146``);
* ``parity``: equals the sample made from the ENTRY'S OWN stored syndrome. The
  server compares ours with its stored ``parity`` (``:141-142``), which no
  read-only request returns any more (``ctdb/syndrome_parity.py`` says why), and
  which it stored beside that syndrome from the same submission (``:201,215``);
* the record: the SHA-256 of our whole syndrome record equals the SHA-256 of the
  entry's record as CTDB serves it (``hasparity``, fetched read-only by
  ``adapters/ctdb_parity.py``), byte for byte.

Floor: every one of the six must have been compared; a value missing on either
side is "not determined", never a pass. Pure; never raises.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field

from platterpus.adapters.ctdb_client import CtdbEntry, parse_track_crcs
from platterpus.ctdb.syndrome_parity import syndromes_to_parity

#: The comparisons a pass needs, all of them.
CHECKS: tuple[str, ...] = ("toc", "crc32", "trackcrcs", "syndrome", "parity", "record")


@dataclass(frozen=True)
class SubmissionCheck:
    """Each comparison's line, and which ones failed or could not be made."""

    lines: tuple[str, ...]
    failed: tuple[str, ...] = ()
    not_determined: tuple[str, ...] = ()
    compared: tuple[str, ...] = field(default=())

    @property
    def passed(self) -> bool:
        return (
            not self.failed
            and not self.not_determined
            and set(self.compared) == set(CHECKS)
        )


def _words(text: str) -> list[int] | None:
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not raw or len(raw) % 2:
        return None
    return [int.from_bytes(raw[i : i + 2], "little") for i in range(0, len(raw), 2)]


def _b64_words(words: list[int]) -> str:
    return base64.b64encode(b"".join(w.to_bytes(2, "little") for w in words)).decode()


def check_against_entry(
    submission: Mapping[str, object],
    entry: CtdbEntry,
    looked_up_toc: str,
    record: bytes | None,
) -> SubmissionCheck:
    """Compare one dry-run ``submission`` (its JSON) with ``entry`` and its ``record``.

    ``looked_up_toc`` is the TOC string the read-only lookup used; ``record`` the
    entry's parity record as fetched (``None`` when it could not be). Never raises.
    """
    lines: list[str] = []
    failed: list[str] = []
    unknown: list[str] = []
    compared: list[str] = []

    def judge(name: str, ours: object, theirs: object, shown: str = "") -> None:
        if ours is None or theirs is None:
            unknown.append(name)
            lines.append(f"{name}: not determined ({shown or 'a side is missing'})")
            return
        compared.append(name)
        same = ours == theirs
        if not same:
            failed.append(name)
        lines.append(f"{name}: {'equal' if same else 'DIFFERS'} {shown}".rstrip())

    try:
        raw_fields = submission.get("fields")
        fields = {
            str(pair[0]): str(pair[1])
            for pair in (raw_fields if isinstance(raw_fields, list) else [])
            if isinstance(pair, list) and len(pair) == 2
        }
        judge("toc", fields.get("toc"), looked_up_toc or None)
        crc_text = fields.get("crc32", "")
        ours_crc = (
            (int(crc_text) & 0xFFFFFFFF) if crc_text.lstrip("-").isdigit() else None
        )
        judge(
            "crc32",
            ours_crc,
            entry.crc,
            f"{entry.crc:08X}" if entry.crc is not None else "",
        )
        tracks = parse_track_crcs(fields.get("trackcrcs")) or None
        judge(
            "trackcrcs",
            tracks,
            entry.track_crcs or None,
            f"{len(entry.track_crcs)} tracks",
        )
        ours_syn = _words(fields.get("syndrome", ""))
        theirs_syn = list(entry.syndrome) or None
        if ours_syn is not None and theirs_syn is not None:
            n = min(len(ours_syn), len(theirs_syn))
            ours_syn, theirs_syn = ours_syn[:n], theirs_syn[:n]
        judge("syndrome", ours_syn, theirs_syn, f"{len(entry.syndrome)} words")
        expected_parity = (
            _b64_words(list(syndromes_to_parity(entry.syndrome[:8])))
            if len(entry.syndrome) >= 8
            else None
        )
        judge(
            "parity", fields.get("parity"), expected_parity, "from CTDB's own syndrome"
        )
        parity_file = submission.get("parity_file")
        ours_hash = (
            parity_file.get("sha256") if isinstance(parity_file, Mapping) else None
        )
        theirs_hash = hashlib.sha256(record).hexdigest() if record else None
        judge("record", ours_hash, theirs_hash, f"{len(record or b'')} bytes served")
    except Exception as exc:  # noqa: BLE001 — a checker reports, it never raises
        unknown.append("all")
        lines.append(f"not determined: {type(exc).__name__}: {exc}")
    return SubmissionCheck(tuple(lines), tuple(failed), tuple(unknown), tuple(compared))
