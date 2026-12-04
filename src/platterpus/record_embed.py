# SPDX-License-Identifier: GPL-3.0-only
"""cyanrip's whole ``--diagnostics`` record, kept inside the report (TASKS R160).

**Why this exists.** Every rip asks cyanrip for a machine-readable record of the
run (``--diagnostics``; :mod:`platterpus.diagnostics_record` says where it lands).
The record stays in the rips root, because a rip leaves only its log, cue and
report in the album folder (the maintainer's ruling of 2026-09-27), and the
report read only PARTS of it: how the album pass ended (``outcome.ripper_record``),
each track's ISRCs, error positions and reads (``disc.isrc_provenance``,
``disc.error_positions``) and what the drive declares (``disc.drive_declared``).
Every other field reached a reader only through the evidence bundle. So the
``.platterpus.json``, the one file a user is asked to send, could not answer a
question about a field nobody had written a reader for yet. Our status block has
carried that as ``j-record-embedded`` since 2026-11-16.

**What is kept, and what a reader can rely on** (:data:`RELY_ON`, which the report
carries beside the records). The record's JSON value is parsed and kept whole:
every key, every value and their order, nothing trimmed, summarised or renamed.
Only its whitespace is the report's, so the ``sha256`` and ``bytes`` beside it are
of the FILE as cyanrip wrote it, and re-serialising the embedded value does not
reproduce them. A value JSON cannot carry strictly (``NaN``, ``Infinity``) would
have to be rewritten to be written, so such a record is not embedded; neither is
one over :data:`MAX_EMBED_BYTES`, nor one that is not a ``cyanrip-diagnostics/``
record. Each says why in ``state`` and ``detail``, and the file itself is still in
the rips root and in the bundle.

**Which records.** The album pass's (the last one, whose ending the rip's status
describes, W6) and the securing pass's kept copy (TASKS R9), each labelled with
the pass it describes. The verified-read chase's single-track reads keep records
too (``chase_record_keep.py``); those reach the bundle, not the report.

The first field read out of the whole record is ``encode_failures``, in
:mod:`platterpus.record_encode_failures`.

Pure except :func:`read_embedded`, which reads one file on the rip worker's thread
and never raises. Qt-free.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, TypedDict

from platterpus.ripper_ending import RECORD_SCHEMA_PREFIX

log = logging.getLogger(__name__)

#: The largest record embedded. A real 14-track record is tens of kilobytes (the
#: fork's golden reference is 15,610 bytes), and a ``-Z`` rip's per-read block
#: CRCs add a few hundred more at most. The bound is set against the evidence
#: bundle's 16 MiB per-file cap (``evidence_bundle.MAX_FILE_BYTES``), which cuts
#: the middle out of a larger file: a report holding two records at this bound
#: beside its own ~5 MB still fits.
MAX_EMBED_BYTES: Final[int] = 4 * 1024 * 1024

#: Which pass a record describes.
DESCRIBES_ALBUM: Final[str] = "album pass"
DESCRIBES_SECURING: Final[str] = "securing pass"

#: What became of a record. Only :data:`STATE_EMBEDDED` carries a ``record``.
STATE_EMBEDDED: Final[str] = "embedded"
STATE_NOT_REQUESTED: Final[str] = "not_requested"
STATE_ABSENT: Final[str] = "absent"
STATE_UNREADABLE: Final[str] = "unreadable"
STATE_UNRECOGNISED: Final[str] = "unrecognised"
STATE_TOO_LARGE: Final[str] = "too_large"

#: The sentence the report carries beside the records: what a reader may rely on.
RELY_ON: Final[str] = (
    "Each `record` is cyanrip's own --diagnostics record of the pass `describes` "
    "names, parsed and kept whole: every key, every value and their order as "
    "cyanrip wrote them, nothing trimmed, summarised or renamed. Only the "
    "whitespace is this report's, so re-serialising `record` does not reproduce "
    "`sha256`, which, with `bytes`, is of the file as written; `utf8_valid` false "
    "means bytes that are not UTF-8 were read as U+FFFD. A record is embedded only "
    "when it is a cyanrip-diagnostics/ record in strict JSON of at most "
    f"{MAX_EMBED_BYTES:,} bytes; otherwise `record` is null and `state` and "
    "`detail` say why. The files stay in the rips root and travel in the "
    "report bundle and the test bundle as written, with the chase reads' records, which are not "
    "embedded here."
)


class RipperDiagnosticsEntry(TypedDict):
    """One record in the report's ``ripper_diagnostics.records`` (schema v49)."""

    #: Which pass wrote it: :data:`DESCRIBES_ALBUM` or :data:`DESCRIBES_SECURING`.
    describes: str
    #: :data:`STATE_EMBEDDED`, or why not (absent, unreadable, too large, ...).
    state: str
    detail: str | None
    #: The file's name in the rips root, its size in bytes and its SHA-256.
    file: str | None
    bytes: int | None
    sha256: str | None
    #: Tri-state: false when bytes that are not UTF-8 were read as U+FFFD.
    utf8_valid: bool | None
    schema: str | None
    #: The record itself, parsed and kept whole; None unless embedded.
    record: dict[str, object] | None


class RipperDiagnosticsBlock(TypedDict):
    """The report's ``ripper_diagnostics`` (schema v49): the records, and the
    sentence saying what a reader can rely on (:data:`RELY_ON`)."""

    note: str
    records: list[RipperDiagnosticsEntry]


@dataclass(frozen=True)
class EmbeddedRecord:
    """One pass's record, as read for the report.

    ``value`` is the parsed record when ``state`` is :data:`STATE_EMBEDDED`, else
    None. ``size`` and ``sha256`` are of the file's bytes; ``file`` its name.
    """

    describes: str
    state: str
    detail: str = ""
    file: str | None = None
    size: int | None = None
    sha256: str | None = None
    utf8_valid: bool | None = None
    schema: str | None = None
    value: Mapping[str, object] | None = field(default=None, compare=False)


class _NotStrictJson(ValueError):
    """A ``NaN`` or ``Infinity`` in the record, which strict JSON cannot carry."""


def _refuse_constant(name: str) -> object:
    raise _NotStrictJson(f"the record holds {name}, which strict JSON cannot carry")


def parse_embedded(data: bytes, *, describes: str, file: str | None) -> EmbeddedRecord:
    """The record in ``data`` for embedding. Pure; never raises."""
    try:
        text = data.decode("utf-8")
        valid = True
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="replace")
        valid = False

    def _made(
        state: str,
        detail: str = "",
        *,
        schema: str | None = None,
        value: Mapping[str, object] | None = None,
    ) -> EmbeddedRecord:
        # Every outcome names the file's own size and digest, embedded or not.
        return EmbeddedRecord(
            describes=describes,
            state=state,
            detail=detail,
            file=file,
            size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            utf8_valid=valid,
            schema=schema,
            value=value,
        )

    repeated: list[str] = []

    def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
        out: dict[str, object] = {}
        for key, item in pairs:
            if key in out:
                repeated.append(key)
            out[key] = item
        return out

    try:
        parsed = json.loads(
            text, parse_constant=_refuse_constant, object_pairs_hook=_pairs
        )
    except _NotStrictJson as exc:
        return _made(STATE_UNREADABLE, str(exc))
    except (ValueError, RecursionError) as exc:
        return _made(STATE_UNREADABLE, f"not valid JSON: {exc}")
    if not isinstance(parsed, Mapping):
        return _made(STATE_UNRECOGNISED, "the record is not a JSON object")
    schema = parsed.get("schema")
    if not isinstance(schema, str) or not schema.startswith(RECORD_SCHEMA_PREFIX):
        return _made(STATE_UNRECOGNISED, f"its schema is not {RECORD_SCHEMA_PREFIX}…")
    detail = ""
    if repeated:
        # Kept as JSON keeps it, the last value; said, because it is a change.
        detail = (
            f"the record repeats {len(repeated)} key(s) ({', '.join(repeated[:5])}); "
            "the last value of each is kept"
        )
    return _made(STATE_EMBEDDED, detail, schema=schema, value=parsed)


def read_embedded(path: Path | None, *, describes: str) -> EmbeddedRecord:
    """Read the record at ``path`` for embedding. Never raises.

    ``None`` is a pass that named no record. Runs on the rip worker's thread: a
    file read and a JSON parse are not GUI-thread work.
    """
    if path is None:
        return EmbeddedRecord(describes=describes, state=STATE_NOT_REQUESTED)
    try:
        size = path.stat().st_size
        if size > MAX_EMBED_BYTES:
            return EmbeddedRecord(
                describes=describes,
                state=STATE_TOO_LARGE,
                detail=f"{size:,} bytes, over the {MAX_EMBED_BYTES:,}-byte bound",
                file=path.name,
                size=size,
            )
        data = path.read_bytes()
    except FileNotFoundError:
        return EmbeddedRecord(
            describes=describes,
            state=STATE_ABSENT,
            detail="none was found where cyanrip was told to write it",
            file=path.name,
        )
    except OSError as exc:
        log.warning("could not read cyanrip's record %s to embed: %r", path, exc)
        return EmbeddedRecord(
            describes=describes, state=STATE_UNREADABLE, detail=str(exc), file=path.name
        )
    record = parse_embedded(data, describes=describes, file=path.name)
    if record.state != STATE_EMBEDDED or record.detail:
        log.warning("record %s: %s %s", path, record.state, record.detail)
    return record


def report_entry(record: EmbeddedRecord) -> RipperDiagnosticsEntry:
    """One record's entry in the report's ``ripper_diagnostics.records``. Pure."""
    return {
        "describes": record.describes,
        "state": record.state,
        "detail": record.detail or None,
        "file": record.file,
        "bytes": record.size,
        "sha256": record.sha256,
        "utf8_valid": record.utf8_valid,
        "schema": record.schema,
        "record": dict(record.value) if record.value is not None else None,
    }


def report_block(
    records: Sequence[EmbeddedRecord] | None,
) -> RipperDiagnosticsBlock | None:
    """The report's ``ripper_diagnostics`` block (schema v49), or None. Pure.

    None when the writer was handed no reading at all (a report written outside
    a rip, or the ``--compare`` CLI); a rip that named no record still gets an
    entry saying so.
    """
    if records is None:
        return None
    return {"note": RELY_ON, "records": [report_entry(r) for r in records]}


def album_record(records: Sequence[EmbeddedRecord] | None) -> EmbeddedRecord | None:
    """The album pass's record among ``records``, or None. Pure."""
    for record in records or ():
        if record.describes == DESCRIBES_ALBUM:
            return record
    return None
