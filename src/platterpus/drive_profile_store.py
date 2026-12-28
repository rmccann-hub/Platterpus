"""Persistence for the per-drive profile ledger (:mod:`drive_profiles`).

A thin store over a single JSON file keyed by drive fingerprint. It mirrors
``config.py``'s proven discipline — best-effort, never-raising load and an
atomic temp-file + ``os.replace`` save — because a corrupt *cache* of hardware
facts must never block a rip or crash the GUI.

JSON (not the project's usual TOML) because this is a machine-managed, nested
``dict[fingerprint, profile]`` that is never hand-edited; stdlib ``json`` reads
*and* writes it, so the write path needs no extra dependency.

This is the only writer of ``drive_profiles.json``. The single recorder in the
main window funnels every learned fact through it (no scattered writes), the
same "one subsystem" discipline Critical Rule #6 applies to dependency checks.
"""

from __future__ import annotations

import json
import logging
import math
from pathlib import Path

from platterpus import (
    c2_result,
    drive_declarations,
    drive_review,
    drive_setup_stamp,
    paths,
    speed_answer,
)
from platterpus.atomic_write import atomic_write_text
from platterpus.drive_profiles import (
    Confidence,
    DriveProfile,
    OffsetRecord,
    OffsetSource,
)
from platterpus.read_rate import RECENT_RIPS, ReadRate

log = logging.getLogger(__name__)


def _default_path() -> Path:
    """The drive-profiles path, read live so tests can redirect it.

    Resolved through the ``paths`` module (not a bound import) so an autouse
    test fixture monkeypatching ``platterpus.paths.DRIVE_PROFILES_PATH`` keeps
    the suite from touching the real user config dir.
    """
    return paths.DRIVE_PROFILES_PATH


# Bumped when the on-disk shape changes; _migrate() upgrades older files. A
# file from a *newer* version is treated as current (with a warning) rather
# than crashing an older build — same tolerance as config.py.
#
# v2 (2026-11-12): the top-level ``global_offset_moved`` flag, set once the
# single global offset of older versions has been handed to the drive it was
# set up on (``offset_config.plan_global_offset_move``). A v1 file has no flag,
# which reads as "not moved yet" — exactly the state such a file is in.
#
# v3 (2026-12-05, TASKS R310): each profile's optional ``measured_with`` (what its
# measurements were taken with) and ``last_review`` (the last drive review). A
# v2 profile has neither: no stamp reads as "measured before stamps existed",
# which `drive_setup_stamp.compare_stamps` treats as stale, the owner's rule.
SCHEMA_VERSION: int = 3


# --- (de)serialization helpers (never raise) --------------------------------


def _offset_to_dict(record: OffsetRecord) -> dict[str, object]:
    return {
        "value": record.value,
        "source": record.source.value,
        "confidence": record.confidence.value,
        "detected_at": record.detected_at,
        "disc_id": record.disc_id,
        "confirmed_by_disc": record.confirmed_by_disc,
    }


def _offset_from_dict(raw: object) -> OffsetRecord | None:
    """Rebuild an OffsetRecord from a JSON object; None if it isn't usable.

    Unknown enum strings decode to UNKNOWN/LOW (the enums' ``_missing_``), and a
    non-int value drops the record rather than raising — the never-raises
    contract reaches into deserialization.
    """
    if not isinstance(raw, dict):
        return None
    value = raw.get("value")
    if not isinstance(value, int):
        return None
    return OffsetRecord(
        value=value,
        source=OffsetSource(raw.get("source", "unknown")),
        confidence=Confidence(raw.get("confidence", "low")),
        detected_at=str(raw.get("detected_at", "")),
        disc_id=str(raw.get("disc_id", "") or "")[:40],
        confirmed_by_disc=str(raw.get("confirmed_by_disc", "") or "")[:40],
    )


def _profile_to_dict(profile: DriveProfile) -> dict[str, object]:
    """Serialize a profile WITHOUT its fingerprint (that's the map key)."""
    cache_source = profile.cache_defeat_source
    return {
        "vendor": profile.vendor,
        "model": profile.model,
        "release": profile.release,
        "serial": profile.serial,
        "wwn": profile.wwn,
        "offset": _offset_to_dict(profile.offset) if profile.offset else None,
        "cache_defeat": profile.cache_defeat,
        "cache_defeat_source": cache_source.value if cache_source else None,
        "cache_defeat_release": profile.cache_defeat_release,
        "cache_defeat_probe": profile.cache_defeat_probe,
        "cache_defeat_at": profile.cache_defeat_at,
        "declared": drive_declarations.to_dict(profile.declared)
        if profile.declared
        else None,
        "last_seen_device": profile.last_seen_device,
        "last_seen_at": profile.last_seen_at,
        "read_rate": _rate_to_dict(profile.read_rate),
        "c2_result": c2_result.to_dict(profile.c2_result),
        "speed_answer": speed_answer.to_dict(profile.speed_answer),
        "measured_with": drive_setup_stamp.stamp_to_dict(profile.measured_with)
        if profile.measured_with
        else None,
        "last_review": drive_review.review_to_dict(profile.last_review)
        if profile.last_review
        else None,
    }


def _rate_to_dict(rate: ReadRate | None) -> dict[str, object] | None:
    if rate is None:
        return None
    return {
        "audio_seconds": rate.audio_seconds,
        "read_seconds": rate.read_seconds,
        "rips": rate.rips,
        "recent": list(rate.recent),
    }


def _rate_from_dict(raw: object) -> ReadRate | None:
    """Rebuild a read rate; None if absent or unusable (an older file has none)."""
    if not isinstance(raw, dict):
        return None
    audio = raw.get("audio_seconds")
    reading = raw.get("read_seconds")
    rips = raw.get("rips")
    if not isinstance(audio, int | float) or isinstance(audio, bool):
        return None
    if not isinstance(reading, int | float) or isinstance(reading, bool):
        return None
    if not isinstance(rips, int) or isinstance(rips, bool):
        return None
    if audio <= 0 or reading <= 0 or rips < 0:
        return None
    return ReadRate(float(audio), float(reading), rips, _recent_from(raw, rips))


def _recent_from(raw: dict[str, object], rips: int) -> tuple[float, ...]:
    """Each recent rip's reading multiple; () when absent or not all usable.

    A file from before 2026-12-24 has none, and one hand-edited wrong is not
    half believed: either way the profile's one average still stands
    (`read_rate.ReadRate.multiple`).
    """
    recent = raw.get("recent")
    if not isinstance(recent, list) or rips <= 0:
        return ()
    values: list[float] = []
    for value in recent[-RECENT_RIPS:]:
        if not isinstance(value, int | float) or isinstance(value, bool):
            return ()
        if not math.isfinite(value) or value <= 0:
            return ()
        values.append(float(value))
    return tuple(values)


def _profile_from_dict(fingerprint: str, raw: object) -> DriveProfile | None:
    """Rebuild a profile from its map key + JSON object; None if unusable."""
    if not isinstance(raw, dict):
        return None
    cache_source_raw = raw.get("cache_defeat_source")
    cache_defeat = raw.get("cache_defeat")
    return DriveProfile(
        fingerprint=fingerprint,
        vendor=str(raw.get("vendor", "")),
        model=str(raw.get("model", "")),
        release=str(raw.get("release", "")),
        serial=str(raw.get("serial", "")),
        wwn=str(raw.get("wwn", "")),
        offset=_offset_from_dict(raw.get("offset")),
        cache_defeat=cache_defeat if isinstance(cache_defeat, bool) else None,
        cache_defeat_source=(
            OffsetSource(cache_source_raw) if cache_source_raw is not None else None
        ),
        # Absent from a file written before the field existed: "" (unknown).
        cache_defeat_release=str(raw.get("cache_defeat_release", "") or ""),
        cache_defeat_probe=str(raw.get("cache_defeat_probe", "") or "")[:80],
        cache_defeat_at=str(raw.get("cache_defeat_at", "") or "")[:40],
        declared=drive_declarations.from_dict(raw.get("declared")),
        last_seen_device=str(raw.get("last_seen_device", "")),
        last_seen_at=str(raw.get("last_seen_at", "")),
        read_rate=_rate_from_dict(raw.get("read_rate")),
        c2_result=c2_result.from_dict(raw.get("c2_result")),
        speed_answer=speed_answer.from_dict(raw.get("speed_answer")),
        # Validated at the boundary by pure functions (R310): a hand-edited value
        # is dropped field by field, never trusted and never a crash.
        measured_with=drive_setup_stamp.validate_stamp(raw.get("measured_with")),
        last_review=drive_review.validate_review(raw.get("last_review")),
    )


class DriveProfileStore:
    """In-memory map of fingerprint → DriveProfile, with JSON load/save."""

    def __init__(
        self,
        profiles: dict[str, DriveProfile] | None = None,
        path: Path | None = None,
        *,
        global_offset_moved: bool = False,
    ) -> None:
        self._profiles: dict[str, DriveProfile] = dict(profiles or {})
        # Whether the one global offset older versions applied to every drive
        # has been handed to a drive (or found to need no hand-over). Kept in
        # THIS file, beside the record it writes, so the move and its "done"
        # mark land in one atomic write and can never disagree after a crash.
        self.global_offset_moved: bool = global_offset_moved
        # Remember where we were loaded from so save() round-trips to the same
        # file without the caller having to thread the path back through.
        self._path: Path = path if path is not None else _default_path()

    # --- queries / mutators (in-memory; caller decides when to save) --------

    def get(self, fingerprint: str) -> DriveProfile | None:
        return self._profiles.get(fingerprint)

    def upsert(self, profile: DriveProfile) -> None:
        """Insert or replace the profile for ``profile.fingerprint``."""
        self._profiles[profile.fingerprint] = profile

    def all(self) -> list[DriveProfile]:
        return list(self._profiles.values())

    # --- persistence --------------------------------------------------------

    @classmethod
    def load(cls, path: Path | None = None) -> DriveProfileStore:
        """Load the store. NEVER raises.

        A missing file is the normal first-run state (empty store). A
        corrupt/unreadable file is logged and treated as empty — and is left on
        disk, not clobbered, so it can be inspected. Unusable individual
        profiles are skipped with a log line rather than failing the whole load.
        """
        if path is None:
            path = _default_path()
        try:
            # errors="replace": a non-UTF-8 byte raises UnicodeDecodeError, which
            # is a ValueError — NOT an OSError — so it sailed past the guards below
            # and out of a method documented "NEVER raises", taking startup with it.
            # A mangled character then fails json.loads, which IS handled.
            text = path.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return cls(path=path)
        except OSError as exc:
            log.warning("could not read %s: %s", path, exc)
            return cls(path=path)

        try:
            raw = json.loads(text)
        except (json.JSONDecodeError, ValueError) as exc:
            log.warning("could not parse %s (%s); starting with no profiles", path, exc)
            return cls(path=path)

        if not isinstance(raw, dict):
            log.warning("%s is not a JSON object; starting with no profiles", path)
            return cls(path=path)

        raw = _migrate(raw)
        # Only a real JSON true counts; anything else (absent in a v1 file, or a
        # corrupt value) means "not moved yet", and the move is idempotent.
        moved = raw.get("global_offset_moved") is True

        profiles: dict[str, DriveProfile] = {}
        raw_profiles = raw.get("profiles")
        if isinstance(raw_profiles, dict):
            for fingerprint, entry in raw_profiles.items():
                profile = _profile_from_dict(str(fingerprint), entry)
                if profile is not None:
                    profiles[profile.fingerprint] = profile
                else:
                    log.warning("dropped unusable drive profile %r", fingerprint)
        return cls(profiles, path=path, global_offset_moved=moved)

    def save(self, path: Path | None = None) -> None:
        """Atomically and durably write the store.

        Writes to `path`, or the path this store was loaded from. Durability
        matters: a crash OR a power loss mid-write must never leave a
        half-written file. `atomic_write_text` fsyncs the temp file, `os.replace`s
        it (atomic on POSIX), then fsyncs the parent directory. Same helper
        `config.save` uses.
        """
        if path is None:
            path = self._path
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": SCHEMA_VERSION,
            "global_offset_moved": self.global_offset_moved,
            "profiles": {
                fp: _profile_to_dict(profile) for fp, profile in self._profiles.items()
            },
        }
        atomic_write_text(path, json.dumps(payload, indent=2, sort_keys=True))
        log.debug("drive profiles saved to %s", path)


def _migrate(raw: dict[str, object]) -> dict[str, object]:
    """Upgrade an older on-disk shape to the current one. Returns `raw`.

    v1 → v2 needs no rewrite: v2 only adds the optional ``global_offset_moved``
    flag, whose absence already means the right thing. v2 → v3 adds two optional
    per-profile fields whose absence means "not recorded" (R310). The seam exists from day one — schema
    migrations are cheap to add now and impossible to retrofit. A file claiming
    a *newer* version is treated as current with a warning, never a crash.

    Never raises: a corrupt/non-numeric ``schema_version`` (the field is
    attacker/format-controlled, since this runs before any shape validation) is
    treated as the current version rather than crashing GUI startup — the same
    "corrupt cache must never block a rip" tolerance load() promises.
    """
    # `raw` is untrusted on-disk JSON, so the value can be any type. Narrow to the
    # things `int()` actually accepts rather than annotating the parameter loosely —
    # the point of typing this function is to say "arbitrary mapping in", and that
    # obligation is to check here, not to widen there.
    declared = raw.get("schema_version", SCHEMA_VERSION)
    try:
        if not isinstance(declared, (int, float, str)):
            raise TypeError(f"schema_version is a {type(declared).__name__}")
        version = int(declared)
    except (TypeError, ValueError):
        log.warning("drive_profiles.json has a non-numeric schema_version; ignoring it")
        return raw
    if version == SCHEMA_VERSION:
        return raw
    if version > SCHEMA_VERSION:
        log.warning(
            "drive_profiles.json schema_version=%s newer than v%s; treating as current",
            version,
            SCHEMA_VERSION,
        )
    return raw
