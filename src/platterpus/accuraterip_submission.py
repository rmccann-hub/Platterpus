# SPDX-License-Identifier: GPL-3.0-only
"""The rip report's ``accuraterip_submission``: what we would send, and never do (TASKS R459).

The owner's word of 2026-12-27: *"build acuraterip what we would send but leave it
off for now"*. AccurateRip's maintainer accepts submissions from EAC and
dBpoweramp alone (PLANNING.md KDD-12), so this builds the CONTENT and there is **no
sender**: no gate to open, no setting, no network. CTDB's submission has both
(``ctdb/submission_gate.py``), because its server takes other clients.

**The form AccurateRip takes a submission in is not published**, so nothing here
claims to be it. The fields are the ones its database is known to hold, from what
it serves back: a disc under the three words of its AccurateRip ID, and for each
track a checksum and a checksum of frame 450 (``adapters/accuraterip_db.py``); and
the drive with its read offset, which its public list of offsets is kept by
(``adapters/accuraterip_offsets_data.py``).

**Which rips would be fit.** The rule CTDB's record uses
(``ctdb/submission_eligibility.py``) decides everything that is about the read: a
finished whole disc, no read errors, nothing repaired from CTDB, no track that
AccurateRip contradicts, and no read kept because a database matched it (TASKS R472,
``read_choice.py``). Three things differ, because the database is another one:

* CTDB need not have answered.
* A track AccurateRip has not verified is allowed, or no new disc could ever be
  added, but only where a second witness exists: its reads agreed, or CTDB has it.
* The read offset has to be proven for the drive, by AccurateRip's own list or by
  matches at that offset in this rip. A wrong offset makes every checksum wrong
  and agree with itself on every rip.

The safe direction is refusing: a refused good rip costs AccurateRip one entry,
and an accepted bad one puts a wrong checksum in front of everybody else's rips.
So a disc whose tracks all differ is refused too, though it may be a new pressing.

Pure: reads only the report's own blocks, imports no adapter, never raises
(property-tested in ``tests/test_accuraterip_submission.py``). The drive's serial
number is not in the report's drive name, and is not looked for.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

from platterpus.ctdb.submission_eligibility import (
    NO_CTDB_ANSWER,
    NOT_DETERMINED,
    NOT_VERIFIED,
    REPAIRED,
    Refusal,
    submission_eligibility,
)
from platterpus.read_offset_check import AR_CONFIRMED, OFFSET_MATCHES
from platterpus.track_proof import (
    PROOF_ACCURATERIP,
    PROOF_CTDB,
    PROOF_READS_AGREE,
    PROOF_VERIFIED_REREAD,
)

#: Why nothing is sent, on every rip: there is no other reason to give.
NOT_SENT_BECAUSE: Final[str] = (
    "AccurateRip accepts submissions from EAC and dBpoweramp only, so Platterpus "
    "writes down what it would send and sends nothing"
)

#: This rule's own refusal codes, beside the shared ones.
NO_SECOND_WITNESS: Final[str] = "read_once_only"
OFFSET_NOT_PROVEN: Final[str] = "read_offset_not_proven"
VALUE_MISSING: Final[str] = "value_missing"

#: The proofs that count as a second witness for a track (``track_proof``).
WITNESSED: Final[frozenset[str]] = frozenset(
    {PROOF_ACCURATERIP, PROOF_VERIFIED_REREAD, PROOF_CTDB, PROOF_READS_AGREE}
)

#: The shared rule's refusals this one does not take, or words itself.
_REPLACED: Final[frozenset[str]] = frozenset({NO_CTDB_ANSWER, NOT_VERIFIED, REPAIRED})

#: Three words of eight hex digits, as cyanrip prints ``AccurateRip ID:``.
_DISC_ID: Final[re.Pattern[str]] = re.compile(
    r"(?P<id1>[0-9a-f]{8})-(?P<id2>[0-9a-f]{8})-(?P<cddb>[0-9a-f]{8})"
)
_CRC: Final[re.Pattern[str]] = re.compile(r"[0-9A-Fa-f]{8}")


def _map(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _crc(block: object) -> str | None:
    """The checksum WE computed for a track, from one AccurateRip result row."""
    value = _map(block).get("local_crc")
    if isinstance(value, str) and _CRC.fullmatch(value):
        return value.upper()
    return None


def _whole(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _listed(numbers: list[int]) -> str:
    text = ", ".join(str(n) for n in numbers)
    return f"track {text}" if len(numbers) == 1 else f"tracks {text}"


def _tracks(report: Mapping[str, object]) -> list[Mapping[str, object]]:
    tracks = report.get("tracks")
    return [_map(track) for track in tracks] if isinstance(tracks, list) else []


def _track_rows(report: Mapping[str, object]) -> list[dict[str, object]]:
    """One row per audio track; a data track has no AccurateRip checksum."""
    rows: list[dict[str, object]] = []
    for index, track in enumerate(_tracks(report), start=1):
        if track.get("data_crc32") is not None:
            continue
        number = _whole(track.get("number"))
        results = _map(track.get("accuraterip"))
        kind = _map(track.get("proof")).get("kind")
        rows.append(
            {
                "number": index if number is None else number,
                "crc_v1": _crc(results.get("v1")),
                "crc_v2": _crc(results.get("v2")),
                "crc_frame_450": _crc(results.get("offset_450")),
                "witness": kind if isinstance(kind, str) else None,
            }
        )
    return rows


def _numbers(rows: list[dict[str, object]]) -> list[int]:
    return [n for n in (_whole(row["number"]) for row in rows) if n is not None]


def _refusals(
    report: Mapping[str, object],
    disc_id: Mapping[str, str] | None,
    rows: list[dict[str, object]],
) -> list[Refusal]:
    """Every rule this rip fails, the shared ones first (module docstring)."""
    shared = submission_eligibility(report).refusals
    found = [refusal for refusal in shared if refusal.code not in _REPLACED]
    if any(refusal.code == REPAIRED for refusal in shared):
        found.append(
            Refusal(REPAIRED, "a track's audio came from CTDB and not from this drive")
        )
    # Tracks the shared rule already refuses are not refused twice.
    contradicted = {
        _whole(track.get("number"))
        for track in _tracks(report)
        if track.get("accuraterip_contradiction")
    }
    alone = [
        n
        for n in _numbers([r for r in rows if r["witness"] not in WITNESSED])
        if n not in contradicted
    ]
    if alone:
        found.append(
            Refusal(
                NO_SECOND_WITNESS,
                f"nothing confirms {_listed(alone)}: no database has it and its "
                "reads were not seen to agree",
            )
        )
    check = _map(_map(report.get("rip")).get("read_offset_check"))
    if (
        check.get("state") != OFFSET_MATCHES
        and check.get("accuraterip_reconfirms") != AR_CONFIRMED
    ):
        found.append(
            Refusal(
                OFFSET_NOT_PROVEN,
                "neither AccurateRip's list nor a match in this rip proves the "
                "drive's read offset",
            )
        )
    if disc_id is None:
        found.append(Refusal(VALUE_MISSING, "the rip log gave no AccurateRip disc ID"))
    lacking = _numbers([r for r in rows if None in (r["crc_v1"], r["crc_v2"])])
    if lacking:
        found.append(
            Refusal(
                VALUE_MISSING,
                f"the rip log gave no AccurateRip checksum for {_listed(lacking)}",
            )
        )
    return found


def _disc_id(report: Mapping[str, object]) -> dict[str, str] | None:
    text = _map(report.get("rip")).get("accuraterip_disc_id")
    match = _DISC_ID.fullmatch(text.strip().lower()) if isinstance(text, str) else None
    return None if match is None else match.groupdict()


def _not_known(rows: list[dict[str, object]]) -> list[str]:
    """What the record lacks and why, so a null is never left to be guessed at."""
    unprinted = _numbers([row for row in rows if row["crc_frame_450"] is None])
    if not unprinted:
        return []
    return [
        f"the checksum of frame 450 for {_listed(unprinted)}: cyanrip prints it only "
        "for a track AccurateRip did not match"
    ]


def accuraterip_submission_block(report: object) -> dict[str, object]:
    """``accuraterip_submission`` for ``report`` (module docstring). Never raises."""
    try:
        blocks = _map(report)
        rip = _map(blocks.get("rip"))
        disc_id = _disc_id(blocks)
        rows = _track_rows(blocks)
        drive = rip.get("drive")
        refusals = _refusals(blocks, disc_id, rows)
        why = "; ".join(refusal.sentence for refusal in refusals)
        return {
            "sent": False,
            "not_sent_because": NOT_SENT_BECAUSE,
            "eligible": not refusals,
            "reason": (
                f"not fit to send: {why}"
                if refusals
                else "fit to send: a finished whole-disc rip with no read errors, "
                "every track confirmed a second way, no read chosen because a "
                "database matched it, and the drive's offset proven"
            ),
            "refusals": [{"code": r.code, "sentence": r.sentence} for r in refusals],
            "disc_id": disc_id,
            "audio_tracks": len(rows),
            "drive": drive if isinstance(drive, str) and drive else None,
            "read_offset": _whole(rip.get("read_offset_correction")),
            "tracks": rows,
            "not_known": _not_known(rows),
        }
    except Exception:  # noqa: BLE001 — a report field must never stop the report
        sentence = "the report could not be read"
        return {
            "sent": False,
            "not_sent_because": NOT_SENT_BECAUSE,
            "eligible": False,
            "reason": f"not fit to send: {sentence}",
            "refusals": [{"code": NOT_DETERMINED, "sentence": sentence}],
            "disc_id": None,
            "audio_tracks": 0,
            "drive": None,
            "read_offset": None,
            "tracks": [],
            "not_known": [],
        }
