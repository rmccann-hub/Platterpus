"""Tests for the per-drive profile ledger (drive_profiles + drive_profile_store).

Covers the five tiers (easy/medium/hard/edge/unexpected per docs/testing.md):
the stable fingerprint priority/normalization/collision logic, a never-raises
property test on the fingerprint, sysfs identity reading with fake roots, the
store's never-raises load + atomic round-trip + migration, and the mismatch
guard's truth table. All of this is pure/off-hardware — no real drive needed.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.drive_profile_store import DriveProfileStore
from platterpus.drive_profiles import (
    SEVERITY_INFO,
    SEVERITY_WARN,
    WARNING_COLLISION,
    WARNING_DISAGREEMENT,
    WARNING_FIRMWARE_CHANGED,
    WARNING_LOW_CONFIDENCE,
    Confidence,
    DriveProfile,
    OffsetRecord,
    OffsetSource,
    compute_fingerprint,
    confidence_for,
    confidence_rank,
    describe_source,
    evaluate_drive_state,
    find_fingerprint_collisions,
    read_drive_identity,
    reconcile_offset,
)

# --- Fingerprint priority + tiers -------------------------------------------


def test_fingerprint_prefers_wwn_then_serial_then_model() -> None:
    # WWN wins outright.
    assert compute_fingerprint("PIONEER", "BD-RW BDR-209D", serial="S1", wwn="W1") == (
        "wwn:W1"
    )
    # No WWN → serial (scoped by normalized vendor/model).
    sn = compute_fingerprint("PIONEER", "BD-RW BDR-209D", serial="S1")
    assert sn == "sn:PIONEER BD-RW BDR-209D:S1"
    # Neither → vendor/model only.
    vm = compute_fingerprint("PIONEER", "BD-RW BDR-209D")
    assert vm == "vm:PIONEER BD-RW BDR-209D"


def test_fingerprint_tiers_never_cross_collide() -> None:
    # The same vendor/model on three tiers must produce three distinct keys.
    base = ("PIONEER", "BD-RW BDR-209D")
    keys = {
        compute_fingerprint(*base),
        compute_fingerprint(*base, serial="ABC"),
        compute_fingerprint(*base, wwn="WWN"),
    }
    assert len(keys) == 3


def test_fingerprint_normalizes_a_double_spaced_model() -> None:
    # Some drive listings emit a double-spaced model; the vm: key matches the
    # single-spaced AccurateRip form (shared canonicalization).
    a = compute_fingerprint("PIONEER", "BD-RW  BDR-209D")
    b = compute_fingerprint("pioneer", "BD-RW BDR-209D")
    assert a == b == "vm:PIONEER BD-RW BDR-209D"


def test_fingerprint_firmware_not_in_key() -> None:
    # release is intentionally absent from compute_fingerprint's signature: a
    # firmware change must NOT orphan a profile. Same inputs → same key.
    assert compute_fingerprint("LG", "BH16NS40") == compute_fingerprint(
        "LG", "BH16NS40"
    )


def test_fingerprint_gaining_a_serial_changes_the_key() -> None:
    # A drive that starts reporting a serial becomes a new (fail-safe) identity.
    assert compute_fingerprint("LG", "BH16NS40") != compute_fingerprint(
        "LG", "BH16NS40", serial="X"
    )


@settings(max_examples=300, deadline=None)
@given(
    vendor=st.text(),
    model=st.text(),
    serial=st.text(),
    wwn=st.text(),
)
def test_fingerprint_never_raises_and_is_nonempty(
    vendor: str, model: str, serial: str, wwn: str
) -> None:
    fp = compute_fingerprint(vendor, model, serial=serial, wwn=wwn)
    assert isinstance(fp, str)
    assert fp  # always a non-empty, stable key, even for empty inputs


# --- Collision detection ----------------------------------------------------


def test_collisions_flags_shared_fingerprint() -> None:
    fps = ["vm:A", "vm:A", "vm:B"]
    assert find_fingerprint_collisions(fps) == {"vm:A"}


def test_collisions_empty_when_all_distinct() -> None:
    assert find_fingerprint_collisions(["wwn:1", "sn:x:2", "vm:B"]) == set()


# --- sysfs identity reading -------------------------------------------------


def test_read_drive_identity_reads_serial_and_wwn(tmp_path: Path) -> None:
    dev = tmp_path / "sr0" / "device"
    dev.mkdir(parents=True)
    (dev / "serial").write_text("SER123\n")
    (dev / "wwn").write_text("0x5001\n")
    assert read_drive_identity("/dev/sr0", sys_block=tmp_path) == ("SER123", "0x5001")


def test_read_drive_identity_absent_returns_empty(tmp_path: Path) -> None:
    # No sysfs node at all (the common optical-drive case) → ("", "").
    assert read_drive_identity("/dev/sr9", sys_block=tmp_path) == ("", "")


# --- Confidence helpers -----------------------------------------------------


def test_confidence_for_maps_sources() -> None:
    # No LONE source is HIGH — HIGH is earned only by agreement (CONFIRMED).
    assert confidence_for(OffsetSource.OFFSET_FIND) is Confidence.MEDIUM
    assert confidence_for(OffsetSource.LEGACY_CONFIG) is Confidence.MEDIUM
    assert confidence_for(OffsetSource.ACCURATERIP_LIST) is Confidence.MEDIUM
    assert confidence_for(OffsetSource.MANUAL) is Confidence.MEDIUM
    assert confidence_for(OffsetSource.CONFIRMED) is Confidence.HIGH
    assert confidence_for(OffsetSource.UNKNOWN) is Confidence.LOW


def test_confidence_rank_orders() -> None:
    assert confidence_rank(Confidence.HIGH) > confidence_rank(Confidence.MEDIUM)
    assert confidence_rank(Confidence.MEDIUM) > confidence_rank(Confidence.LOW)


def test_unknown_enum_strings_decode_to_safe_defaults() -> None:
    # The never-raises contract: a future/garbled stored value never blows up.
    assert OffsetSource("not-a-real-source") is OffsetSource.UNKNOWN
    assert Confidence("???") is Confidence.LOW


def test_describe_source_labels() -> None:
    assert describe_source(OffsetSource.OFFSET_FIND) == "measured once on this drive"
    assert describe_source(OffsetSource.ACCURATERIP_LIST) == "from the AccurateRip list"
    assert describe_source(OffsetSource.MANUAL) == "entered by hand"
    assert "confirmed" in describe_source(OffsetSource.CONFIRMED).lower()


# --- Agreement-based reconciliation -----------------------------------------


def _rec(source: OffsetSource, confidence: Confidence, value: int = 1) -> OffsetRecord:
    return OffsetRecord(value=value, source=source, confidence=confidence)


def test_reconcile_records_when_nothing_stored() -> None:
    cand = _rec(OffsetSource.ACCURATERIP_LIST, Confidence.MEDIUM)
    assert reconcile_offset(None, cand) is cand


def test_reconcile_two_independent_sources_agreeing_is_confirmed_high() -> None:
    # The AccurateRip list said +667; the user hand-enters +667 → CONFIRMED/HIGH.
    listed = _rec(OffsetSource.ACCURATERIP_LIST, Confidence.MEDIUM, value=667)
    manual = _rec(OffsetSource.MANUAL, Confidence.MEDIUM, value=667)
    merged = reconcile_offset(listed, manual)
    assert merged.value == 667
    assert merged.source is OffsetSource.CONFIRMED
    assert merged.confidence is Confidence.HIGH


def test_reconcile_accuraterip_confirmed_agreeing_with_list_is_high() -> None:
    # KDD-31: a rip that matched AccurateRip records ACCURATERIP_CONFIRMED; when
    # it agrees with the drive-list value it promotes the offset to CONFIRMED/HIGH
    # (an independent empirical corroboration on the user's own unit).
    listed = _rec(OffsetSource.ACCURATERIP_LIST, Confidence.MEDIUM, value=667)
    confirmed = _rec(OffsetSource.ACCURATERIP_CONFIRMED, Confidence.MEDIUM, value=667)
    merged = reconcile_offset(listed, confirmed)
    assert merged.value == 667
    assert merged.source is OffsetSource.CONFIRMED
    assert merged.confidence is Confidence.HIGH


def test_accuraterip_confirmed_is_medium_alone_and_has_a_label() -> None:
    from platterpus.drive_profiles import confidence_for, describe_source

    assert confidence_for(OffsetSource.ACCURATERIP_CONFIRMED) is Confidence.MEDIUM
    assert "accuraterip" in describe_source(OffsetSource.ACCURATERIP_CONFIRMED).lower()


def test_reconcile_manual_disagreeing_wins_but_stays_medium() -> None:
    listed = _rec(OffsetSource.ACCURATERIP_LIST, Confidence.MEDIUM, value=667)
    manual = _rec(OffsetSource.MANUAL, Confidence.MEDIUM, value=6)
    merged = reconcile_offset(listed, manual)
    assert merged.value == 6
    assert merged.source is OffsetSource.MANUAL
    assert merged.confidence is Confidence.MEDIUM


def test_reconcile_disagreeing_auto_never_clobbers_the_incumbent() -> None:
    # Regression for the whole bug: a lone automatic reading (the fabricated 0)
    # must NOT overwrite the correct AccurateRip-list value.
    listed = _rec(OffsetSource.ACCURATERIP_LIST, Confidence.MEDIUM, value=667)
    bogus = _rec(OffsetSource.OFFSET_FIND, Confidence.MEDIUM, value=0)
    merged = reconcile_offset(listed, bogus)
    assert merged.value == 667
    assert merged.source is OffsetSource.ACCURATERIP_LIST


def test_reconcile_disagreeing_auto_never_clobbers_manual() -> None:
    manual = _rec(OffsetSource.MANUAL, Confidence.MEDIUM, value=667)
    bogus = _rec(OffsetSource.OFFSET_FIND, Confidence.MEDIUM, value=0)
    assert reconcile_offset(manual, bogus) is manual


def test_reconcile_disagreeing_auto_never_clobbers_confirmed() -> None:
    confirmed = _rec(OffsetSource.CONFIRMED, Confidence.HIGH, value=667)
    bogus = _rec(OffsetSource.OFFSET_FIND, Confidence.MEDIUM, value=0)
    assert reconcile_offset(confirmed, bogus) is confirmed


def test_reconcile_same_source_refreshes_but_keeps_confirmed() -> None:
    # A same-source refresh updates value/date...
    existing = _rec(OffsetSource.ACCURATERIP_LIST, Confidence.MEDIUM, value=10)
    candidate = _rec(OffsetSource.ACCURATERIP_LIST, Confidence.MEDIUM, value=20)
    assert reconcile_offset(existing, candidate) is candidate
    # ...but a same-source, same-value refresh never downgrades a CONFIRMED value.
    confirmed = _rec(OffsetSource.CONFIRMED, Confidence.HIGH, value=667)
    same = _rec(OffsetSource.CONFIRMED, Confidence.MEDIUM, value=667)
    assert reconcile_offset(confirmed, same) is confirmed


def _sample_profile() -> DriveProfile:
    return DriveProfile(
        fingerprint="vm:PIONEER BD-RW BDR-209D",
        vendor="PIONEER",
        model="BD-RW  BDR-209D",
        release="1.51",
        offset=OffsetRecord(
            value=667,
            source=OffsetSource.ACCURATERIP_LIST,
            confidence=Confidence.MEDIUM,
            detected_at="2026-06-29T00:00:00Z",
        ),
        cache_defeat=True,
        cache_defeat_source=OffsetSource.LEGACY_CONFIG,
        last_seen_device="/dev/sr0",
        last_seen_at="2026-06-29T00:00:00Z",
    )


def test_store_round_trips_through_disk(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    store = DriveProfileStore()
    profile = _sample_profile()
    store.upsert(profile)
    store.save(path)

    loaded = DriveProfileStore.load(path)
    got = loaded.get(profile.fingerprint)
    assert got == profile  # enums + nested OffsetRecord survive byte-for-byte


@pytest.mark.parametrize(
    ("kept", "speed"),
    [
        ("[0.4, 0.31, 0.3]", 0.31),
        # Written wrong by hand: not half believed, so the average stands.
        ('[0.4, "fast", 0.3]', 0.5),
        ("[0.4, -1, 0.3]", 0.5),
        ("[0.4, true, 0.3]", 0.5),
        ("[0.4, NaN, 0.3]", 0.5),
        ("0.31", 0.5),
        # From before 2026-12-24, which kept only the average.
        ("null", 0.5),
        # More than are kept: the newest five are read, 0.2 to 0.6.
        ("[9, 9, 9, 0.2, 0.3, 0.4, 0.5, 0.6]", 0.4),
    ],
)
def test_the_last_rips_speeds_come_back_from_disk_or_the_average_stands(
    tmp_path, kept: str, speed: float
) -> None:
    """The drive's speed is the middle of its last rips' (TASKS R172), so those
    are what the profile must hold; `ReadRate.multiple` falls back to the one
    figure an older file has."""
    path = tmp_path / "drive_profiles.json"
    path.write_text(
        '{"schema_version": 3, "profiles": {"vm:X": {"vendor": "V", "model": "M", '
        '"read_rate": {"audio_seconds": 100, "read_seconds": 50, "rips": 9, '
        f'"recent": {kept}}}}}}}}}'
    )
    rate = DriveProfileStore.load(path).get("vm:X").read_rate
    assert rate is not None and rate.multiple == speed
    store = DriveProfileStore.load(path)
    store.save(path)
    again = DriveProfileStore.load(path).get("vm:X").read_rate
    assert again == rate


def test_a_drives_read_rate_survives_the_store_and_an_old_file_has_none(
    tmp_path: Path,
) -> None:
    """The up-front time estimate rests on it, so it must round-trip; a file
    written before the field existed, or one with a mangled value, loads as
    "not measured" rather than failing or inventing a rate."""
    from dataclasses import replace

    from platterpus.read_rate import ReadRate

    path = tmp_path / "drive_profiles.json"
    store = DriveProfileStore()
    profile = replace(_sample_profile(), read_rate=ReadRate(3583.0, 3511.0, 3))
    store.upsert(profile)
    store.save(path)
    assert DriveProfileStore.load(path).get(profile.fingerprint) == profile

    path.write_text(
        '{"schema_version": 1, "profiles": {'
        '"vm:OLD": {"vendor": "V", "model": "M"}, '
        '"vm:BAD": {"vendor": "V", "model": "M", "read_rate": '
        '{"audio_seconds": "lots", "read_seconds": 10, "rips": 1}}, '
        '"vm:NEG": {"vendor": "V", "model": "M", "read_rate": '
        '{"audio_seconds": -5, "read_seconds": 10, "rips": 1}}}}'
    )
    loaded = DriveProfileStore.load(path)
    for key in ("vm:OLD", "vm:BAD", "vm:NEG"):
        got = loaded.get(key)
        assert got is not None, key
        assert got.read_rate is None, key


def test_store_missing_file_is_empty(tmp_path: Path) -> None:
    store = DriveProfileStore.load(tmp_path / "nope.json")
    assert store.all() == []
    assert store.global_offset_moved is False


def test_the_global_offset_moved_mark_survives_a_save_and_a_v1_file_lacks_it(
    tmp_path: Path,
) -> None:
    """Schema v2 (2026-11-12): the mark that the single global offset of older
    versions has been handed to its drive. A v1 file has none, which must read as
    "not moved yet"; anything but a real JSON true reads the same, because the
    move is safe to repeat and a wrongly-skipped move is not."""
    path = tmp_path / "drive_profiles.json"
    path.write_text('{"schema_version": 1, "profiles": {}}')
    assert DriveProfileStore.load(path).global_offset_moved is False
    path.write_text(
        '{"schema_version": 2, "global_offset_moved": "yes", "profiles": {}}'
    )
    assert DriveProfileStore.load(path).global_offset_moved is False

    store = DriveProfileStore.load(path)
    store.global_offset_moved = True
    store.save()
    assert DriveProfileStore.load(path).global_offset_moved is True


def test_store_corrupt_json_is_empty_and_leaves_file(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    path.write_text("{not valid json")
    store = DriveProfileStore.load(path)
    assert store.all() == []
    assert path.exists()  # the bad file is preserved for inspection, not clobbered


def test_store_drops_unusable_profile_keeps_good(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    path.write_text(
        '{"schema_version": 1, "profiles": {'
        '"vm:GOOD": {"vendor": "V", "model": "M"}, '
        '"vm:BAD": "this should be an object"}}'
    )
    store = DriveProfileStore.load(path)
    assert store.get("vm:GOOD") is not None
    assert store.get("vm:BAD") is None


def test_store_future_schema_version_does_not_crash(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    path.write_text('{"schema_version": 999, "profiles": {}}')
    assert DriveProfileStore.load(path).all() == []


def test_store_non_numeric_schema_version_does_not_crash(tmp_path: Path) -> None:
    # Regression: a corrupt schema_version ("abc", "v1", a list) must not raise
    # out of _migrate and crash GUI startup — load() promises never-raises.
    path = tmp_path / "drive_profiles.json"
    for bad in ('"abc"', '"v1"', "[1, 2]", "true"):
        path.write_text(
            '{"schema_version": ' + bad + ', "profiles": {"vm:X": '
            '{"vendor": "V", "model": "M"}}}'
        )
        store = DriveProfileStore.load(path)
        # The version field is ignored; the profile still loads.
        assert store.get("vm:X") is not None


def test_store_unknown_enum_string_loads_as_safe_default(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    path.write_text(
        '{"schema_version": 1, "profiles": {"vm:X": {"vendor": "V", "model": "M", '
        '"offset": {"value": 12, "source": "wat", "confidence": "huge"}}}}'
    )
    profile = DriveProfileStore.load(path).get("vm:X")
    assert profile is not None
    assert profile.offset is not None
    assert profile.offset.source is OffsetSource.UNKNOWN
    assert profile.offset.confidence is Confidence.LOW


def test_store_top_level_not_object_is_empty(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    path.write_text("[1, 2, 3]")  # valid JSON, but not the object we expect
    assert DriveProfileStore.load(path).all() == []


def test_store_profiles_not_a_dict_is_empty(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    path.write_text('{"schema_version": 1, "profiles": "oops"}')
    assert DriveProfileStore.load(path).all() == []


def test_store_unreadable_path_is_empty(tmp_path: Path) -> None:
    # Point at a directory: read_text raises IsADirectoryError (an OSError),
    # which load() must swallow into an empty store rather than propagate.
    a_dir = tmp_path / "is_a_dir"
    a_dir.mkdir()
    assert DriveProfileStore.load(a_dir).all() == []


def test_store_offset_with_non_int_value_is_dropped(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    path.write_text(
        '{"schema_version": 1, "profiles": {"vm:X": {"vendor": "V", "model": "M", '
        '"offset": {"value": "not-an-int", "source": "manual", "confidence": "medium"}}}}'
    )
    profile = DriveProfileStore.load(path).get("vm:X")
    assert profile is not None
    assert profile.offset is None  # the unusable offset is dropped, the profile kept


def test_store_atomic_save_leaves_no_tmp(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    store = DriveProfileStore()
    store.upsert(_sample_profile())
    store.save(path)
    assert path.exists()
    assert not path.with_suffix(".tmp").exists()


# --- Mismatch guard truth table ---------------------------------------------


def _stored(offset: OffsetRecord | None, release: str = "1.51") -> DriveProfile:
    return DriveProfile(
        fingerprint="vm:PIONEER BD-RW BDR-209D",
        vendor="PIONEER",
        model="BD-RW BDR-209D",
        release=release,
        offset=offset,
    )


def test_guard_consistent_state_is_quiet() -> None:
    stored = _stored(
        OffsetRecord(667, OffsetSource.OFFSET_FIND, Confidence.HIGH),
    )
    warnings = evaluate_drive_state(
        fingerprint="vm:PIONEER BD-RW BDR-209D",
        vendor="PIONEER",
        model="BD-RW BDR-209D",
        release="1.51",
        stored=stored,
        collisions=set(),
    )
    assert warnings == []


def test_guard_flags_identical_drive_collision() -> None:
    fp = "vm:PIONEER BD-RW BDR-209D"
    warnings = evaluate_drive_state(
        fingerprint=fp,
        vendor="PIONEER",
        model="BD-RW BDR-209D",
        release="1.51",
        stored=None,
        collisions={fp},
    )
    kinds = {w.kind for w in warnings}
    assert WARNING_COLLISION in kinds
    assert all(
        w.severity == SEVERITY_WARN for w in warnings if w.kind == WARNING_COLLISION
    )


def test_guard_collision_only_for_vm_tier() -> None:
    # A shared serial/WWN is the same physical unit, not the EAC-2007 case.
    fp = "sn:PIONEER BD-RW BDR-209D:ABC"
    warnings = evaluate_drive_state(
        fingerprint=fp,
        vendor="PIONEER",
        model="BD-RW BDR-209D",
        release="1.51",
        stored=None,
        collisions={fp},
    )
    assert all(w.kind != WARNING_COLLISION for w in warnings)


def test_guard_flags_firmware_change() -> None:
    stored = _stored(
        OffsetRecord(667, OffsetSource.OFFSET_FIND, Confidence.HIGH), release="1.50"
    )
    warnings = evaluate_drive_state(
        fingerprint="vm:PIONEER BD-RW BDR-209D",
        vendor="PIONEER",
        model="BD-RW BDR-209D",
        release="1.51",
        stored=stored,
        collisions=set(),
    )
    assert WARNING_FIRMWARE_CHANGED in {w.kind for w in warnings}


def test_guard_flags_accuraterip_list_disagreement() -> None:
    # The silent wrong-offset detector: the applied offset (0, the fabricated
    # value) disagrees with the AccurateRip drive list (+667). It must be
    # surfaced, naming both values and which the rip will use.
    stored = _stored(OffsetRecord(0, OffsetSource.OFFSET_FIND, Confidence.MEDIUM))
    warnings = evaluate_drive_state(
        fingerprint="vm:PIONEER BD-RW BDR-209D",
        vendor="PIONEER",
        model="BD-RW BDR-209D",
        release="1.51",
        stored=stored,
        collisions=set(),
        accuraterip_value=667,
    )
    disagreements = [w for w in warnings if w.kind == WARNING_DISAGREEMENT]
    assert len(disagreements) == 1
    assert "+667" in disagreements[0].message
    assert "+0" in disagreements[0].message


def test_guard_silent_when_applied_offset_matches_accuraterip_list() -> None:
    # Agreement between the applied offset and the list is not a warning.
    stored = _stored(OffsetRecord(667, OffsetSource.MANUAL, Confidence.MEDIUM))
    warnings = evaluate_drive_state(
        fingerprint="vm:PIONEER BD-RW BDR-209D",
        vendor="PIONEER",
        model="BD-RW BDR-209D",
        release="1.51",
        stored=stored,
        collisions=set(),
        accuraterip_value=667,
    )
    assert [w for w in warnings if w.kind == WARNING_DISAGREEMENT] == []


def test_guard_nudges_low_confidence_unmeasured_offset() -> None:
    stored = _stored(
        OffsetRecord(667, OffsetSource.ACCURATERIP_LIST, Confidence.MEDIUM)
    )
    warnings = evaluate_drive_state(
        fingerprint="vm:PIONEER BD-RW BDR-209D",
        vendor="PIONEER",
        model="BD-RW BDR-209D",
        release="1.51",
        stored=stored,
        collisions=set(),
    )
    nudges = [w for w in warnings if w.kind == WARNING_LOW_CONFIDENCE]
    assert len(nudges) == 1
    assert nudges[0].severity == SEVERITY_INFO


def test_a_profile_saved_with_the_legacy_token_still_loads_by_meaning() -> None:
    """Older versions wrote ``"whipper_conf"`` for an offset read from a leftover
    config. The member was renamed on 2026-09-24; the STORED value was not, so a
    saved profile keeps its provenance instead of degrading to UNKNOWN on load.
    """
    loaded = OffsetSource("whipper_conf")  # the real stored token, verbatim
    assert loaded is OffsetSource.LEGACY_CONFIG
    assert confidence_for(loaded) is Confidence.MEDIUM
    # The user-facing text must not name the previous backend by its real name.
    assert "whipper" not in describe_source(loaded).lower()
    assert "older version" in describe_source(loaded)
