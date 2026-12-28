"""Tests for the adaptive read-speed ladder policy engine (pure, never raises)."""

from __future__ import annotations

from evidence_paths import evidence
from hypothesis import given
from hypothesis import strategies as st

from platterpus import read_speed_ladder as rsl
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.read_speed_ladder import (
    DEFAULT_LADDER,
    FLOOR_SPEED,
    MAX_SECURE_REREP,
    SpeedAttempt,
    attempts_to_report,
    next_step,
    read_errors_present,
    slowest_taken,
    tracks_failing_accuraterip,
    unstable_tracks,
)

# --- next_step: step DOWN the speed ladder, then escalate -Z at the floor -----


def test_next_step_steps_down_the_speed_ladder() -> None:
    # From the drive's max (0), the next rung is 8×, keeping -Z unchanged.
    step = next_step(current_speed=0, current_secure_rerip=0)
    assert step is not None
    assert step.speed == 8 and step.secure_rerip_matches == 0
    # 8× → 4× → 2× (the floor).
    assert next_step(current_speed=8, current_secure_rerip=0).speed == 4
    assert next_step(current_speed=4, current_secure_rerip=0).speed == FLOOR_SPEED


def test_next_step_escalates_z_at_the_floor() -> None:
    # At the floor speed, don't go slower — re-read harder (-Z 2, then 3).
    step = next_step(current_speed=FLOOR_SPEED, current_secure_rerip=0)
    assert step is not None
    assert step.speed == FLOOR_SPEED and step.secure_rerip_matches == 2
    step2 = next_step(current_speed=FLOOR_SPEED, current_secure_rerip=2)
    assert step2.speed == FLOOR_SPEED and step2.secure_rerip_matches == 3


def test_next_step_exhausted_returns_none() -> None:
    # Floor speed + max -Z → nothing left to try (the disc will be FLAGGED).
    assert (
        next_step(current_speed=FLOOR_SPEED, current_secure_rerip=MAX_SECURE_REREP)
        is None
    )


def test_next_step_unknown_speed_treated_as_top_rung() -> None:
    # A speed not on the ladder still makes progress toward the floor.
    step = next_step(current_speed=99, current_secure_rerip=0)
    assert step is not None
    assert step.speed == DEFAULT_LADDER[1]  # steps to the second rung


def test_next_step_preserves_z_while_stepping_speed() -> None:
    # If the user already had -Z=2, stepping the speed keeps it.
    step = next_step(current_speed=0, current_secure_rerip=2)
    assert step.speed == 8 and step.secure_rerip_matches == 2


def test_next_step_speed_locked_never_sends_a_slower_speed() -> None:
    # On a drive that can't change speed, cyanrip aborts on -S — so the ladder
    # must skip the speed rungs entirely and escalate ONLY -Z, staying at max (0).
    step = next_step(current_speed=0, current_secure_rerip=0, speed_locked=True)
    assert step is not None
    assert step.speed == 0  # NOT 8× — never leave max speed
    assert step.secure_rerip_matches == 2  # straight to -Z escalation
    step2 = next_step(current_speed=0, current_secure_rerip=2, speed_locked=True)
    assert step2.speed == 0 and step2.secure_rerip_matches == 3
    # Exhausted once -Z hits the ceiling — still no speed step.
    assert (
        next_step(
            current_speed=0, current_secure_rerip=MAX_SECURE_REREP, speed_locked=True
        )
        is None
    )


def test_a_drive_that_goes_no_slower_is_read_harder_at_its_slowest() -> None:
    """TASKS R480: such a drive was read harder at full speed instead."""
    step = next_step(
        current_speed=4, current_secure_rerip=0, speed_locked=True, slowest=8
    )
    assert step is not None
    assert (step.speed, step.secure_rerip_matches) == (8, 2)


def test_the_slowest_speed_taken_is_the_last_one_not_refused_or_ignored() -> None:
    def tried(speed: int, slowed: bool | None = None, lock: str = "") -> SpeedAttempt:
        return SpeedAttempt(1, speed, 0, clean=False, slowed=slowed, speed_lock=lock)

    first = tried(0)
    assert slowest_taken([]) == slowest_taken([first]) == 0
    assert slowest_taken([first, tried(8, True), tried(4, True)]) == 4
    assert slowest_taken([first, tried(8, None), tried(4, False, "ignored")]) == 8
    assert slowest_taken([first, tried(8, False, "refused"), tried(0, None, "x")]) == 0
    # The harder read at 8x is under a closed lock, and 8x is still the slowest.
    after = [first, tried(8, True), tried(4, False, "ignored"), tried(8, None, "x")]
    assert slowest_taken(after) == 8


# --- read_errors_present (the escalation trigger) -----------------------------


class _Track:
    def __init__(
        self,
        status: str = "",
        number: int = 0,
        secure_rerip_converged=None,
        accuraterip_v1=None,
        accuraterip_v2=None,
        accuraterip_offset=None,
    ) -> None:
        self.status = status
        self.number = number
        self.secure_rerip_converged = secure_rerip_converged
        self.accuraterip_v1 = accuraterip_v1
        self.accuraterip_v2 = accuraterip_v2
        self.accuraterip_offset = accuraterip_offset


class _Log:
    def __init__(self, health_status: str = "", tracks=()) -> None:
        self.health_status = health_status
        self.tracks = tracks


def test_read_errors_present_true_on_error_health() -> None:
    assert read_errors_present(_Log(health_status="3 ripping errors")) is True


def test_read_errors_present_false_on_clean_health() -> None:
    assert read_errors_present(_Log(health_status="No errors occurred")) is False


def test_read_errors_present_false_on_unknown_disc() -> None:
    # An empty health + no track errors (e.g. a disc not in AccurateRip) is NOT
    # an error — the ladder must not spin on it.
    assert read_errors_present(_Log(health_status="", tracks=())) is False


def test_read_errors_present_true_on_track_error_status() -> None:
    log = _Log(health_status="", tracks=(_Track("ripped with errors"),))
    assert read_errors_present(log) is True


def test_read_errors_present_never_raises_on_junk() -> None:
    assert read_errors_present(object()) is False
    assert read_errors_present(None) is False


def test_read_errors_present_swallows_internal_failure() -> None:
    # A log whose `tracks` is a truthy non-iterable makes the loop raise; the
    # predicate must swallow it and assume "no errors" rather than crash the rip.
    class _Bad:
        health_status = ""
        tracks = 5  # `5 or ()` → 5 → `for x in 5` raises TypeError

    assert read_errors_present(_Bad()) is False


# --- unstable_tracks (the flagged-not-re-ripped read-instability signal) ------


def test_unstable_tracks_flags_only_non_converged() -> None:
    log = _Log(
        tracks=(
            _Track(number=1, secure_rerip_converged=True),  # stable
            _Track(number=2, secure_rerip_converged=False),  # unstable
            _Track(number=3, secure_rerip_converged=True),  # stable (offset var.)
            _Track(number=4, secure_rerip_converged=None),  # no -Z / unknown
        )
    )
    # Only the track that never converged is flagged — a converged read (even an
    # offset-variant one) is not instability.
    assert unstable_tracks(log) == [2]


def test_unstable_tracks_none_when_all_converged() -> None:
    log = _Log(tracks=(_Track(number=1, secure_rerip_converged=True),))
    assert unstable_tracks(log) == []


def test_unstable_tracks_sorted_and_deduped() -> None:
    log = _Log(
        tracks=(
            _Track(number=5, secure_rerip_converged=False),
            _Track(number=2, secure_rerip_converged=False),
            _Track(number=5, secure_rerip_converged=False),
        )
    )
    assert unstable_tracks(log) == [2, 5]


def test_unstable_tracks_never_raises_on_junk() -> None:
    assert unstable_tracks(object()) == []
    assert unstable_tracks(None) == []

    class _Bad:
        tracks = 5  # non-iterable truthy → loop raises → swallowed

    assert unstable_tracks(_Bad()) == []


# --- tracks_failing_accuraterip (the dynamic-mode secure-rerip trigger) --------


def test_tracks_failing_accuraterip_flags_only_unproven() -> None:
    from platterpus.parsers.rip_log import AccurateRipResult

    matched = AccurateRipResult(version=1, confidence=200)
    offset = AccurateRipResult(version=450, confidence=200)
    log = _Log(
        tracks=(
            _Track(number=1, accuraterip_v1=matched),  # DB match → proven
            _Track(number=2),  # no match at all → needs a secure re-rip
            _Track(number=3, accuraterip_offset=offset),  # offset pressing → proven
            _Track(number=4, status="data track (skipped)"),  # data → skip
        )
    )
    assert tracks_failing_accuraterip(log) == [2]


def test_tracks_failing_accuraterip_include_offset_variant() -> None:
    """With include_offset_variant, an offset-variant-only track is also flagged
    for re-read (the opt-in reproducibility setting); an exact match still isn't.

    Real-hardware finding (2026-07-23): an offset-variant match confirms a
    pressing but doesn't prove the read is reproducible.
    """
    from platterpus.parsers.rip_log import AccurateRipResult

    matched = AccurateRipResult(version=1, confidence=200)
    offset = AccurateRipResult(version=450, confidence=200)
    log = _Log(
        tracks=(
            _Track(number=1, accuraterip_v1=matched),  # exact → still proven
            _Track(number=2),  # no match → always re-read
            _Track(number=3, accuraterip_offset=offset),  # offset-variant
            _Track(number=4, status="data track (skipped)"),  # data → skip
        )
    )
    # Default (off): offset-variant track 3 is treated as proven → only 2.
    assert tracks_failing_accuraterip(log) == [2]
    # Opt-in (on): offset-variant track 3 joins the re-read list; exact 1 doesn't.
    assert tracks_failing_accuraterip(log, include_offset_variant=True) == [2, 3]


def test_tracks_failing_accuraterip_never_raises_on_junk() -> None:
    assert tracks_failing_accuraterip(object()) == []
    assert tracks_failing_accuraterip(None) == []
    assert tracks_failing_accuraterip(object(), include_offset_variant=True) == []


def test_disc_in_accuraterip_true_when_any_track_matched() -> None:
    from platterpus.parsers.rip_log import AccurateRipResult
    from platterpus.read_speed_ladder import disc_in_accuraterip

    matched = AccurateRipResult(version=1, confidence=200)
    offset = AccurateRipResult(version=450, confidence=200)
    # A v1/v2 match anywhere → in the DB.
    assert disc_in_accuraterip(
        _Log(tracks=(_Track(number=1), _Track(number=2, accuraterip_v1=matched)))
    )
    # An offset-variant match also counts as "in the DB".
    assert disc_in_accuraterip(
        _Log(tracks=(_Track(number=1, accuraterip_offset=offset),))
    )


def test_disc_in_accuraterip_false_when_no_track_matched() -> None:
    """A CD-R / obscure pressing: no track has any AR match → not in the DB."""
    from platterpus.read_speed_ladder import disc_in_accuraterip

    assert not disc_in_accuraterip(_Log(tracks=(_Track(number=1), _Track(number=2))))


def test_disc_in_accuraterip_never_raises_on_junk() -> None:
    from platterpus.read_speed_ladder import disc_in_accuraterip

    assert disc_in_accuraterip(object()) is False
    assert disc_in_accuraterip(None) is False


# --- attempts_to_report -------------------------------------------------------


def test_attempts_to_report_records_history_and_resolution() -> None:
    attempts = [
        SpeedAttempt(1, 0, 0, clean=False),
        SpeedAttempt(2, 8, 0, clean=True),
    ]
    report = attempts_to_report(attempts)
    assert report is not None
    assert report["escalated"] is True
    assert report["unresolved"] is False
    assert report["final_speed"] == 8 and report["final_speed_label"] == "8×"
    assert len(report["attempts"]) == 2
    assert report["attempts"][0]["speed_label"] == "max speed"


def test_attempts_to_report_flags_unresolved_disc() -> None:
    # The disc never read clean, even at the floor → unresolved (FLAGGED).
    attempts = [
        SpeedAttempt(1, 0, 0, clean=False),
        SpeedAttempt(2, 2, 3, clean=False),
    ]
    report = attempts_to_report(attempts)
    assert report["unresolved"] is True


def test_attempts_to_report_single_clean_pass_not_escalated() -> None:
    report = attempts_to_report([SpeedAttempt(1, 0, 0, clean=True)])
    assert report["escalated"] is False and report["unresolved"] is False
    assert report["unstable_tracks"] == []


def test_attempts_to_report_flags_unstable_without_escalating() -> None:
    # The "flag it, don't auto re-rip" case: a single pass (no escalation) that
    # left a track unstable must still read as unresolved and name the track.
    report = attempts_to_report([SpeedAttempt(1, 0, 2, clean=False)], unstable=[3])
    assert report["escalated"] is False  # we did NOT re-rip
    assert report["unresolved"] is True  # …but it's honestly flagged
    assert report["unstable_tracks"] == [3]


def test_attempts_to_report_unstable_list_sorted_deduped() -> None:
    report = attempts_to_report(
        [SpeedAttempt(1, 0, 0, clean=False)], unstable=[5, 2, 5]
    )
    assert report["unstable_tracks"] == [2, 5]


def test_attempts_to_report_empty_is_none() -> None:
    assert attempts_to_report([]) is None


# --- Never-raises property ----------------------------------------------------


@given(
    st.integers(min_value=-5, max_value=100),
    st.integers(min_value=-5, max_value=10),
)
def test_next_step_never_raises(speed: int, z: int) -> None:
    result = next_step(current_speed=speed, current_secure_rerip=z)
    assert result is None or isinstance(result, rsl.LadderStep)


def _boom(*_a, **_k):
    raise RuntimeError("internal failure")


def test_next_step_swallows_internal_failure(monkeypatch) -> None:
    # Belt-and-braces: even if an internal helper blew up, next_step degrades to
    # "stop escalating" (None) rather than crashing the rip.
    monkeypatch.setattr(rsl, "_speed_label", _boom)
    assert next_step(current_speed=0, current_secure_rerip=0) is None


def test_attempts_to_report_swallows_internal_failure(monkeypatch) -> None:
    monkeypatch.setattr(rsl, "_speed_label", _boom)
    assert attempts_to_report([SpeedAttempt(1, 0, 0, clean=True)]) is None


# --- the ladder keys on the same thing whichever build wrote the log --------
#
# From `+platterpus.20` the fork moves a track to `read with errors.` when
# paranoia skipped on it or its `-Z` re-read hit the repeat limit
# (`cyanrip@1770d3c:src/cyanrip_main.c:1276-1282`); up to `.19` only a read the
# drive failed did. These rewrite real filed `.19`-era logs into `.20`'s arm, by
# `.20`'s own condition, and require the ladder to decide the same way.

#: Read from their byte-for-byte fixtures: the run folders moved to the evidence
#: branch (HR-2).
_ARTIFACTS = "docs/handshake"
_FILED = (
    "artifactsround30/round30oct04full.log",  # track 18: 2,586 paranoia skips
    "artifactsround27/round27fullsecurereread.log",  # a -Z track at the limit
    "artifactsround28/round28fullsecurereread.log",
    "artifactsround26/round26securereread.log",
)


def _as_written_by_20(text: str) -> tuple[str, int]:
    """The same log with `.20`'s arm, and how many tracks it moved."""
    moved = 0
    for track in parse_cyanrip_log(text).tracks:
        counts = track.paranoia_counts or {}
        skips = counts.get("SKIP", 0) if isinstance(counts, dict) else 0
        if (skips or track.secure_rerip_converged is False) and (
            track.status == "ripped successfully"
        ):
            old = f"Track {track.number} read successfully!"
            if old in text:
                text = text.replace(old, f"Track {track.number} read with errors.")
                moved += 1
    return text, moved


def test_instability_moved_into_the_errors_arm_does_not_step_the_disc_down() -> None:
    moved_total = 0
    for name in _FILED:
        text = evidence(f"{_ARTIFACTS}/{name}").read_text(
            encoding="utf-8", errors="replace"
        )
        rewritten, moved = _as_written_by_20(text)
        moved_total += moved
        before = parse_cyanrip_log(text)
        after = parse_cyanrip_log(rewritten)
        if moved:
            assert any("error" in t.status for t in after.tracks), name
        assert read_errors_present(after) == read_errors_present(before), name
    # The floor: without a moved track the comparison above is silence against
    # silence.
    assert moved_total >= 4, f"only {moved_total} tracks moved across {_FILED}"


def test_a_failed_read_still_steps_the_disc_down_beside_instability() -> None:
    """The drive's own failures are what the ladder is for, and stay counted."""
    unstable = _Track("ripped with errors", secure_rerip_converged=False)
    unstable.paranoia_counts = {"SKIP": 12}
    failed = _Track("ripped with errors")
    failed.paranoia_counts = {"SKIP": 0}
    assert read_errors_present(_Log("", (unstable,))) is False
    assert read_errors_present(_Log("", (unstable, failed))) is True
    assert read_errors_present(_Log("1 ripping errors", (unstable,))) is True
