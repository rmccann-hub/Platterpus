"""A change to what measured a drive makes drive setup re-check it (TASKS R310).

The owner, 2026-12-05: *"make sure a new install, a reinstall, an update,
everything where there is a change, makes a new drive setup and reivew, and
chache testinging and all the rest."* These tests hold the pure half:

* each trigger on its own makes a profile stale — the Platterpus version, the
  cyanrip build, the ripping container, the drive's firmware, the kernel — and
  an unknown on either side never does (a regression test for each, proved by
  `scripts/revert_probe.py`);
* a profile measured before stamps existed is stale; one with nothing measured
  is not;
* the stored stamp and review are validated at the boundary and survive the
  profile store;
* the review says what changed, what stayed, and keeps the saved offset;
* Setup & Updates' line, the acceptance run's record and the rip report's
  field say the same thing.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_accessibility_standards import STATUS_MARKERS as _MARKERS

from platterpus import cache_check_plan, drive_review, drive_setup_stamp, install_health
from platterpus.drive_declarations import DriveDeclarations
from platterpus.drive_profile_store import DriveProfileStore
from platterpus.drive_profiles import (
    Confidence,
    DriveProfile,
    OffsetRecord,
    OffsetSource,
    has_measurements,
)
from platterpus.drive_setup_stamp import (
    CURRENT,
    NOT_STAMPED,
    NOTHING_MEASURED,
    STALE,
    SetupStamp,
    compare_stamps,
    validate_stamp,
)

STATUS_MARKERS: tuple[str, ...] = tuple(_MARKERS)

_BEFORE = SetupStamp(
    app_version="0.7.132",
    ripper="cyanrip 0.9.4-rc2+platterpus.36 (platterpus-fork-g1111111)",
    container_id="a" * 64,
    container_created="2026-11-30T10:00:00Z",
    firmware="1.30",
    kernel="6.17.7-ba14.fc43.x86_64",
    taken_at="2026-12-01T10:00:00+00:00",
)


# --- Each trigger, alone ---------------------------------------------------------


#: One case per compared field (the parametrize below reads it), so a field added
#: to `COMPARED_FIELDS` without a trigger test fails the floor test after it.
_TRIGGER_CASES: list[tuple[str, str, str]] = [
    ("app_version", "0.7.133", "Platterpus"),
    (
        "ripper",
        "cyanrip 0.9.4-rc2+platterpus.37 (platterpus-fork-g2222222)",
        "the cyanrip build",
    ),
    ("container_id", "b" * 64, "the ripping container"),
    ("firmware", "1.31", "the drive's firmware"),
    ("kernel", "6.18.1-ba1.fc43.x86_64", "the Linux kernel"),
]


def test_every_compared_field_has_a_trigger_case() -> None:
    """The floor under the sweep below: five fields, each with its own case."""
    assert len(_TRIGGER_CASES) >= 5
    assert [(f, label) for f, _, label in _TRIGGER_CASES] == list(
        drive_setup_stamp.COMPARED_FIELDS
    )


@pytest.mark.parametrize(
    ("field", "now_value", "label"),
    _TRIGGER_CASES,
    ids=["version", "ripper", "container", "firmware", "kernel"],
)
def test_each_change_alone_makes_the_profile_stale_and_says_what_changed(
    field: str, now_value: str, label: str
) -> None:
    now = replace(_BEFORE, **{field: now_value})
    staleness = compare_stamps(_BEFORE, now, measured=True)
    assert staleness.state == STALE
    assert staleness.stale
    assert [c.field for c in staleness.changes] == [field]
    reason = staleness.reasons()[0]
    assert reason == f"{label} {getattr(_BEFORE, field)} → {now_value}"


def test_the_same_setup_is_current() -> None:
    # `taken_at` and `container_created` are record only: a later time is not a change.
    now = replace(_BEFORE, taken_at="2026-12-05T10:00:00+00:00", container_created="")
    staleness = compare_stamps(_BEFORE, now, measured=True)
    assert staleness.state == CURRENT
    assert not staleness.stale
    assert staleness.changes == ()


@pytest.mark.parametrize(
    "field", ["app_version", "ripper", "container_id", "firmware", "kernel"]
)
def test_an_unknown_on_either_side_is_not_compared_never_a_change(field: str) -> None:
    """The safe direction: a field we could not read (no dependency check yet, a
    container we cannot see) must not start a multi-minute disc read."""
    unknown_now = replace(_BEFORE, **{field: ""})
    unknown_before = replace(_BEFORE, **{field: ""})
    for saved, now in ((_BEFORE, unknown_now), (unknown_before, _BEFORE)):
        staleness = compare_stamps(saved, now, measured=True)
        assert staleness.state == CURRENT
        assert len(staleness.uncompared) == 1


def test_a_profile_measured_before_stamps_existed_is_stale() -> None:
    staleness = compare_stamps(None, _BEFORE, measured=True)
    assert staleness.state == NOT_STAMPED
    assert staleness.stale
    assert "before Platterpus recorded" in staleness.reasons()[0]


def test_a_profile_with_nothing_measured_is_not_stale() -> None:
    """A list offset or a typed one is not a measurement of this drive."""
    assert compare_stamps(None, _BEFORE, measured=False).state == NOTHING_MEASURED
    assert not compare_stamps(None, _BEFORE, measured=False).stale


def test_what_counts_as_a_measurement() -> None:
    base = DriveProfile(fingerprint="vm:x", vendor="P", model="M")
    assert not has_measurements(None)
    assert not has_measurements(base)
    listed = OffsetRecord(667, OffsetSource.ACCURATERIP_LIST, Confidence.MEDIUM)
    assert not has_measurements(replace(base, offset=listed))
    assert has_measurements(replace(base, offset=replace(listed, disc_id="abc")))
    assert has_measurements(replace(base, cache_defeat=False))
    assert has_measurements(replace(base, declared=DriveDeclarations()))


def test_the_stale_sentence_names_every_change_and_carries_a_marker() -> None:
    now = replace(_BEFORE, app_version="0.7.133", kernel="6.18")
    staleness = compare_stamps(_BEFORE, now, measured=True)
    text = drive_setup_stamp.stale_sentence(staleness, "PIONEER BDR-209D")
    assert text.startswith(STATUS_MARKERS)
    assert "Platterpus 0.7.132 → 0.7.133" in text
    assert "the Linux kernel 6.17.7-ba14.fc43.x86_64 → 6.18" in text
    assert "re-check the drive" in text
    assert drive_setup_stamp.stale_sentence(
        compare_stamps(None, _BEFORE, measured=True), "X"
    ).startswith(STATUS_MARKERS)
    assert (
        drive_setup_stamp.stale_sentence(
            compare_stamps(_BEFORE, _BEFORE, measured=True), "X"
        )
        == ""
    )


# --- The boundary ------------------------------------------------------------------


def test_the_stored_stamp_is_validated_field_by_field() -> None:
    assert validate_stamp(None) is None
    assert validate_stamp("0.7.133") is None
    stamp = validate_stamp(
        {
            "app_version": "0.7.133",
            "ripper": 37,  # wrong type
            "kernel": "6.18\x1b[31m",  # a control character
            "firmware": "x" * 500,  # too long
            "container_id": "  abc  ",
        }
    )
    assert stamp is not None
    assert stamp.app_version == "0.7.133"
    assert stamp.ripper == "" and stamp.kernel == "" and stamp.firmware == ""
    assert stamp.container_id == "abc"


@given(
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.text(),
        lambda c: st.lists(c) | st.dictionaries(st.text(), c),
        max_leaves=20,
    )
)
def test_reading_a_stored_stamp_or_review_never_raises(raw: object) -> None:
    validate_stamp(raw)
    drive_review.validate_review(raw)
    drive_review.validate_review(
        {"reviewed_at": "2026-12-05T10:00", "items": [raw], "because": [raw]}
    )


def test_the_stamp_and_the_review_survive_the_profile_store(tmp_path: Path) -> None:
    review = drive_review.build_review(
        reviewed_at="2026-12-05T18:00:00+00:00",
        because=("Platterpus 0.7.132 → 0.7.133",),
        declarations_before=["Accurate stream: yes"],
        declarations_after=["Accurate stream: yes"],
        cache_before=True,
        cache_after=False,
        offset_saved=667,
        offset_found=667,
    )
    profile = DriveProfile(
        fingerprint="vm:x",
        vendor="P",
        model="M",
        measured_with=_BEFORE,
        last_review=review,
    )
    path = tmp_path / "drive_profiles.json"
    store = DriveProfileStore(path=path)
    store.upsert(profile)
    store.save()
    loaded = DriveProfileStore.load(path).get("vm:x")
    assert loaded is not None
    assert loaded.measured_with == _BEFORE
    assert loaded.last_review == review


def test_a_v2_file_loads_with_no_stamp(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    path.write_text(
        '{"schema_version": 2, "profiles": {"vm:x": {"vendor": "P", "model": "M",'
        ' "cache_defeat": true}}}',
        encoding="utf-8",
    )
    loaded = DriveProfileStore.load(path).get("vm:x")
    assert (
        loaded is not None
        and loaded.measured_with is None
        and loaded.last_review is None
    )


# --- The review ------------------------------------------------------------------------


def test_the_review_says_what_changed_and_what_stayed() -> None:
    review = drive_review.build_review(
        reviewed_at="2026-12-05T18:00:00+00:00",
        because=("the cyanrip build .36 → .37",),
        declarations_before=[
            "Accurate stream: yes",
            "Read-speed cap: 40.0x, current 8.0x (page 2Ah)",
            "Record: one",
        ],
        declarations_after=[
            "Accurate stream: yes",
            "Read-speed cap: 40.0x, current 24.0x (page 2Ah)",
            "Record: two",
        ],
        cache_before=True,
        cache_after=True,
        offset_saved=667,
        offset_found=None,
        offset_error="the disc is not in AccurateRip",
    )
    outcomes = {item.part: item.outcome for item in review.items}
    # The current speed and the record note vary between readings: not a change.
    assert outcomes == {
        "declarations": drive_review.SAME,
        "cache": drive_review.SAME,
        "offset": drive_review.NOT_MEASURED,
    }
    lines = review.lines()
    assert "because the cyanrip build .36 → .37" in lines[0]
    assert all(line.startswith(STATUS_MARKERS) for line in lines[1:])
    assert "the disc is not in AccurateRip" in lines[-1]
    assert not review.changed


def test_the_tray_locked_now_is_not_a_changed_declaration_and_can_lock_is() -> None:
    """REGRESSION (TASKS R391): the owner's drive review printed the tray lock as
    changed, *locked now yes* then *no*. Locked now (page 2Ah byte 6 bit 1) is
    the tray at that moment, held while a rip runs; can lock (bit 0) is what the
    drive declares. Rendered through the drive report's own lines, so a reworded
    line fails here rather than reading as a change."""
    from platterpus.drive_report import declaration_lines

    def review(
        before: DriveDeclarations, after: DriveDeclarations
    ) -> drive_review.ReviewItem:
        return drive_review.build_review(
            reviewed_at="2026-12-18T18:00:00+00:00",
            because=(),
            declarations_before=declaration_lines(before),
            declarations_after=declaration_lines(after),
            cache_asked=False,
            cache_before=None,
            cache_after=None,
            offset_asked=False,
            offset_saved=None,
            offset_found=None,
        ).items[0]

    held = DriveDeclarations(
        max_read_kb=7056, current_read_kb=7056, lock_supported=True, lock_state=True
    )
    assert "locked now yes" in "; ".join(declaration_lines(held)), "the floor"
    released = replace(held, lock_state=False, current_read_kb=1411)
    same = review(held, released)
    assert same.outcome == drive_review.SAME, same.line()
    assert "can lock yes" in same.line()
    cannot = review(held, replace(held, lock_supported=False))
    assert cannot.outcome == drive_review.CHANGED
    assert "can lock no" in cannot.after


def test_a_different_offset_is_shown_beside_the_saved_one_never_replacing_it() -> None:
    review = drive_review.build_review(
        reviewed_at="2026-12-05T18:00:00+00:00",
        because=(),
        declarations_before=None,
        declarations_after=[
            "Tray lock: can lock yes, locked now yes (page 2Ah byte 6)"
        ],
        cache_before=None,
        cache_after=False,
        offset_saved=667,
        offset_found=6,
    )
    by_part = {item.part: item for item in review.items}
    assert by_part["declarations"].outcome == drive_review.NEW
    assert by_part["cache"].outcome == drive_review.NEW
    offset = by_part["offset"]
    assert offset.outcome == drive_review.CHANGED
    assert "+667 (saved)" in offset.before and "+6" in offset.after
    assert "kept and still applied" in offset.line()
    assert review.changed


def test_a_part_the_backend_cannot_measure_is_left_out() -> None:
    review = drive_review.build_review(
        reviewed_at="2026-12-05T18:00:00+00:00",
        because=(),
        declarations_before=None,
        declarations_after=None,
        cache_before=None,
        cache_after=True,
        offset_saved=None,
        offset_found=None,
        declarations_asked=False,
        offset_asked=False,
    )
    assert [item.part for item in review.items] == ["cache"]


# --- The surfaces agree ---------------------------------------------------------------


class _Drive:
    vendor = "PIONEER"
    model = "BDR-209D"
    release = "1.31"


def _measured(stamp: SetupStamp | None) -> DriveProfile:
    return DriveProfile(
        fingerprint="vm:x",
        vendor="PIONEER",
        model="BDR-209D",
        release="1.31",
        cache_defeat=True,
        cache_defeat_release="1.31",
        offset=OffsetRecord(667, OffsetSource.MANUAL, Confidence.MEDIUM),
        measured_with=stamp,
    )


def test_setup_and_updates_and_the_acceptance_run_say_stale_first() -> None:
    now = replace(_BEFORE, firmware="1.31")
    facts = install_health.drive_setup_facts(_Drive(), _measured(_BEFORE), now)
    assert facts.staleness is not None and facts.staleness.stale
    line = install_health.drive_setup_line(facts)
    assert line.startswith("⚠") and "the drive's firmware 1.30 → 1.31" in line
    (finding,) = install_health.check_drive_setup_current(facts)
    assert finding.ok is None  # recorded, never a verdict
    assert (
        finding.text.startswith("stale:") and "no drive review has run" in finding.text
    )


def test_a_current_profile_says_when_its_review_ran() -> None:
    now = replace(_BEFORE, firmware="1.31")
    review = drive_review.DriveReview(reviewed_at="2026-12-05T18:00:00+00:00")
    profile = replace(_measured(now), last_review=review)
    facts = install_health.drive_setup_facts(_Drive(), profile, now)
    (finding,) = install_health.check_drive_setup_current(facts)
    assert finding.text.startswith("current:")
    assert "2026-12-05 18:00 UTC" in finding.text
    assert "last drive review ran on 2026-12-05" in install_health.drive_setup_line(
        facts
    )
    # With no current setup to compare with, it says so rather than guess.
    (unknown,) = install_health.check_drive_setup_current(
        install_health.drive_setup_facts(_Drive(), profile)
    )
    assert unknown.text.startswith("not determined")


def test_the_rip_reports_field_is_tri_state() -> None:
    stale = compare_stamps(_BEFORE, replace(_BEFORE, kernel="6.18"), measured=True)
    block = drive_review.report_block(stale, _BEFORE, None)
    assert block["state"] == STALE
    assert block["measured_with_older_setup"] is True
    assert block["changes"] == [
        {"what": "the Linux kernel", "before": _BEFORE.kernel, "now": "6.18"}
    ]
    assert block["measured_at"] == _BEFORE.taken_at
    current = drive_review.report_block(
        compare_stamps(_BEFORE, _BEFORE, measured=True), _BEFORE, None
    )
    assert current["measured_with_older_setup"] is False
    unknown = drive_review.report_block(None, None, None)
    assert unknown["state"] == "not_determined"
    assert unknown["measured_with_older_setup"] is None


def test_the_rip_report_carries_the_field_under_settings() -> None:
    from platterpus.config import Config
    from platterpus.rip_report import REPORT_SCHEMA_VERSION, build_settings

    assert REPORT_SCHEMA_VERSION >= 50  # `settings.drive_setup` since v50
    block = drive_review.report_block(None, None, None)
    assert build_settings(Config(), drive_setup=block)["drive_setup"] == block
    assert build_settings(Config())["drive_setup"] is None


def test_the_setup_dialogs_note_says_why_a_review_re_checks_everything() -> None:
    decision = cache_check_plan.decide_auto_check(
        can_analyze=True,
        verdict=cache_check_plan.REVIEW_DUE,
        audio_disc_present=True,
        drive_busy=False,
        already_attempted=False,
        offset_due=True,
        declarations_due=True,
        review_reasons=("Platterpus 0.7.132 → 0.7.133",),
    )
    assert decision.action == cache_check_plan.START
    assert (
        "measured with an older setup (Platterpus 0.7.132 → 0.7.133)"
        in decision.message
    )
    assert "the saved one is kept" in decision.message
    assert decision.message.startswith(STATUS_MARKERS)
    # REVIEW_DUE is never what `verdict_state` reads off a profile.
    assert cache_check_plan.auto_parts(
        can_analyze=True, verdict=cache_check_plan.REVIEW_DUE, offset_due=False
    ) == (True, False)
