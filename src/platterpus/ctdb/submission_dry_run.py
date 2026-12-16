# SPDX-License-Identifier: GPL-3.0-only
"""The CTDB submission dry run: build exactly what would be sent, and never send it.

TASKS R43's acceptance, step 1 (the owner's question of 2026-12-16, *"what do you
think the acceptance should be for this?"*): in the Full acceptance run, the
reference disc's rip builds the very submission a sender would POST, writes it
into the run's folder so the bundle carries it, and a checker
(``ctdb/submission_check.py``) compares it with what CTDB already holds for the
entry. Step 2 is the same call on the damaged disc, which must be refused with
its reason; step 3 is two runs giving one ``fingerprint``.

**What it does**, in the order a sender would (``adapters/ctdb_submit.py``):

1. the rule (``submission_eligibility``) on the rip's own report; a refused rip
   is reported with its reason and NOTHING else is done (no decode, no lookup),
   unless the caller asks to build it FOR COMPARISON ONLY and the rip is still a
   finished whole disc CTDB answered for. That is the reference disc on this rig:
   its track 5 is usually read wrong and repaired from CTDB (13 of round 42's 14
   whole-disc rips), which the rule refuses, yet the repaired audio is exactly
   what CTDB holds, so building it still tests the builder against entry 32115
   (step 1). Such a record says ``built_for_comparison_only`` and why the rip
   would not be sent;
2. the install's random ID (``ctdb_user_id``); none, nothing built;
3. the disc's TOC from the files, and a read-only lookup through the CTDB adapter
   (the same GET every rip's CTDB check makes) for the entries and ``maxid``;
4. ONE decode pass feeding both the CRC sweep (``ctdb/sweep.py``) and the
   syndromes (``ctdb/syndromes.py``, numpy, imported only once the dependency
   registry says it is installed, as ``localise`` does);
5. a confirmation for each entry our whole-disc CRC matches, at that entry's
   offset (CUETools confirms every matching entry, ``CUEToolsDB.cs:316-328``),
   else one new entry at offset 0; each with its first POST's exact body and the
   whole syndrome record a ``parity needed`` answer would ask for.

**What the file holds.** The fields in order, with the user ID REDACTED (the
bundle is evidence that may be published, and the ID is what CTDB's
one-submission-per-user rule keys on); the exact body's SHA-256 and length; the
record's SHA-256 and length; and a ``fingerprint`` over what the AUDIO and the
drive decide (TOC, CRCs, syndromes, parity, record, confirmation, quality, drive
name), leaving out what a test run changes on purpose (the album title its
script stamps, and ``maxid``, which moves as CTDB grows).

Runs on a worker thread (the script verb's helper); the decode and the syndromes
take tens of seconds. Never raises: every failure is ``not_built_because``.
"""

from __future__ import annotations

import hashlib
import logging
import subprocess
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Final

from platterpus import __version__
from platterpus.adapters.ctdb_client import USER_AGENT, CTDBClient, CtdbLookupError
from platterpus.adapters.ctdb_submit import SUBMIT_URL
from platterpus.ctdb import decode
from platterpus.ctdb.matching import match_disc
from platterpus.ctdb.submission import Submission, form_fields, multipart_body
from platterpus.ctdb.submission_eligibility import (
    NO_CTDB_ANSWER,
    NOT_DETERMINED,
    NOT_FINISHED,
    NOT_WHOLE_DISC,
    submission_eligibility,
)
from platterpus.ctdb.submission_gate import GATE_CLOSED
from platterpus.ctdb.submission_names import ctdb_drive_name, quality, toc_id
from platterpus.ctdb.sweep import DISC_OFFSET_RANGE, disc_frames, sweep_disc
from platterpus.ctdb.toc import SamplesProbe, disc_toc_from_files
from platterpus.ctdb_user_id import UserId
from platterpus.deps.registry import probe_dependency

log = logging.getLogger(__name__)

#: The file's kind and format, so a reader knows what it holds.
KIND: Final[str] = "platterpus-ctdb-submission-dry-run"
FORMAT: Final[int] = 1
#: The whole run's bound, decode included (the reference disc takes about 30 s).
BUDGET_S: Final[float] = 600.0
#: The syndromes a first POST carries (CUETools' ``maxNpar``).
FIRST_POST_NPAR: Final[int] = 16

PcmDecoder = Callable[[Path], bytes]

#: Refusals after which there is nothing meaningful to build even for comparison.
NOT_A_WHOLE_ANSWERED_DISC: Final[frozenset[str]] = frozenset(
    {NOT_FINISHED, NOT_WHOLE_DISC, NO_CTDB_ANSWER, NOT_DETERMINED}
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fingerprint(fields: Mapping[str, str], record: bytes) -> str:
    """SHA-256 over what the audio and the drive decide (module docstring)."""
    kept = ("toc", "crc32", "trackcrcs", "parity", "syndrome", "npar", "confirmid",
            "quality", "drivename")  # fmt: skip
    digest = hashlib.sha256()
    for name in kept:
        digest.update(f"{name}={fields.get(name, '')}\n".encode())
    digest.update(_sha(record).encode())
    return digest.hexdigest()


def _redacted(fields: Sequence[tuple[str, str]]) -> list[list[str]]:
    return [
        [
            n,
            f"(redacted: this install's random ID, {len(v)} characters)"
            if n == "userid"
            else v,
        ]
        for n, v in fields
    ]


def _not_built(base: dict[str, object], why: str) -> dict[str, object]:
    return {**base, "built": False, "not_built_because": why, "submissions": []}


def build_dry_run(
    flac_paths: Sequence[Path],
    report: Mapping[str, object],
    client: CTDBClient,
    user_id: UserId,
    *,
    artist: str = "",
    title: str = "",
    decoder: PcmDecoder | None = None,
    samples_probe: SamplesProbe | None = None,
    budget_s: float = BUDGET_S,
    build_when_refused: bool = False,
) -> dict[str, object]:
    """The dry run's record for one rip (module docstring). Never raises.

    ``build_when_refused`` builds a refused rip for comparison only, when every
    refusal is about the audio's provenance (not verified, rejected, repaired,
    read errors) and none says it is not a finished whole disc CTDB answered for.
    """
    verdict = submission_eligibility(report)
    base: dict[str, object] = {
        "kind": KIND,
        "format": FORMAT,
        "platterpus": __version__,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sent": False,
        "never_sent_because": f"a dry run never sends; and {GATE_CLOSED}",
        "url": SUBMIT_URL,
        "user_agent": USER_AGENT,
        "eligibility": {
            "eligible": verdict.eligible,
            "reason": verdict.reason,
            "refusals": [
                {"code": r.code, "sentence": r.sentence} for r in verdict.refusals
            ],
        },
    }
    comparable = build_when_refused and not any(
        r.code in NOT_A_WHOLE_ANSWERED_DISC for r in verdict.refusals
    )
    base["built_for_comparison_only"] = not verdict.eligible
    if not verdict.eligible and not comparable:
        return _not_built(base, verdict.reason)
    if user_id.value is None:
        return _not_built(base, f"no user ID: {user_id.problem}")
    base["user_id"] = {
        "created_now": user_id.created,
        "sha256_prefix": _sha(user_id.value.encode())[:12],
    }
    try:
        return _build(base, flac_paths, report, client, user_id.value, artist, title,
                      decoder or decode.decode_flac_to_pcm,
                      samples_probe or decode.total_samples, budget_s)  # fmt: skip
    except (decode.DecoderUnavailable, OSError, RuntimeError, ValueError,
            subprocess.TimeoutExpired) as exc:  # fmt: skip
        return _not_built(base, f"{type(exc).__name__}: {exc}")
    except Exception as exc:  # noqa: BLE001 — a dry run reports, it never raises
        log.exception("the CTDB dry run failed")
        return _not_built(base, f"unexpected {type(exc).__name__}: {exc}")


def _build(
    base: dict[str, object],
    flac_paths: Sequence[Path],
    report: Mapping[str, object],
    client: CTDBClient,
    user_id: str,
    artist: str,
    title: str,
    decoder: PcmDecoder,
    samples_probe: SamplesProbe,
    budget_s: float,
) -> dict[str, object]:
    toc = disc_toc_from_files(flac_paths, samples_probe)
    toc_text = toc.toc_string()
    base.update(toc=toc_text, tocid=toc_id(toc_text))
    try:
        lookup = client.lookup(toc)
    except CtdbLookupError as exc:
        return _not_built(base, f"the CTDB lookup failed: {exc}")
    ids = [int(e.entry_id) for e in lookup.entries if e.entry_id.isdigit()]
    max_id = max(ids, default=0)
    base["lookup"] = {"entries": len(lookup.entries), "max_id": max_id}
    probe = probe_dependency("numpy")
    if probe is None or not probe.present:
        return _not_built(
            base, "numpy is not installed, so the syndromes cannot be made"
        )
    from platterpus.ctdb import syndromes  # numpy: imported once the registry says so

    _starts, total_frames = disc_frames(toc)
    columns = syndromes.layout(total_frames)
    if columns is None:
        return _not_built(base, "the disc is too short to hold one parity row")
    accumulator = syndromes.SyndromeAccumulator(columns, time.monotonic() + budget_s)

    def chunks() -> Iterator[bytes]:
        for path in flac_paths:
            data = decoder(Path(path))
            accumulator.feed(data)
            yield data

    measured = sweep_disc(chunks(), toc, disc_range=DISC_OFFSET_RANGE)
    ours = accumulator.finish()
    if ours is None:
        return _not_built(
            base, "the syndromes did not finish (time bound or short audio)"
        )
    matched = match_disc(lookup.entries, measured.disc)
    plans: list[tuple[str | None, int]] = [
        (lookup.entries[i].entry_id, offset) for i, offset in sorted(matched.items())
    ]
    if not plans:
        plans = [(None, 0)]
    rip = report.get("rip")
    drive = ctdb_drive_name(rip.get("drive") if isinstance(rip, Mapping) else None)
    built: list[dict[str, object]] = []
    for confirm_id, offset in plans:
        crc = measured.disc.get(offset)
        tracks = [t.get(offset) for t in measured.tracks]
        shifted = syndromes.syndromes_at(ours, offset, FIRST_POST_NPAR)
        if crc is None or shifted is None or any(t is None for t in tracks):
            return _not_built(
                base, f"our CRCs or syndromes were not measured at offset {offset:+d}"
            )
        record = shifted.astype("<u2").tobytes()
        sub = Submission(
            toc=toc_text, crc32=crc, track_crcs=tuple(t for t in tracks if t is not None),
            syndromes=tuple(int(v) for v in shifted[:, 0]), max_id=max_id,
            quality=quality(0, total_frames // 588), user_id=user_id,
            confirm_id=confirm_id, drive_name=drive, artist=artist, title=title,
        )  # fmt: skip
        body, content_type = multipart_body(sub)
        fields = form_fields(sub)
        built.append({
            "kind": "confirmation" if confirm_id else "new_entry",
            "confirm_id": confirm_id,
            "offset": offset,
            "content_type": content_type,
            "body_bytes": len(body),
            "body_sha256": _sha(body),
            "fields": _redacted(fields),
            "parity_file": {"npar": FIRST_POST_NPAR, "bytes": len(record), "sha256": _sha(record)},
            "fingerprint": _fingerprint(dict(fields), record),
        })  # fmt: skip
    combined = hashlib.sha256("".join(str(b["fingerprint"]) for b in built).encode())
    return {**base, "built": True, "not_built_because": "", "submissions": built,
            "fingerprint": combined.hexdigest()}  # fmt: skip
