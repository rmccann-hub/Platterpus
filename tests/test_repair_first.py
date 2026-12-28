"""Would a CTDB repair do, instead of reading a track again and again? (R468, KDD-55)

On the owner's disc of 2026-12-27 track 5 was read again, singly, 101 times over
seven rips, about 2 hours 20 minutes, and came out right once; CTDB's repair put it
right all seven times it was needed. So a rip now asks first, and skips the reads
only when CTDB **and** AccurateRip both confirm what the repair would leave.

**The family these tests hold, not only that case.** A wrong "no" costs time. A
wrong "yes" leaves a track wrong that nobody read again, so every way to a "yes" is
held to one rule: *a promise is what the repair then does*. The sweep below puts
each promise beside the real repair of the same files, and every reason the repair
has to refuse must also stop the promise. What is said when the repair is not made
after all is at the end.

No copyrighted audio: the disc is ``tests/test_ctdb_repair.py``'s seeded random PCM
under a ``.flac`` name. **What that stand-in does that the real thing does not**: it
decodes by reading the file, so no ``flac`` runs here.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_accuraterip_db import DISC_ID_TEXT
from test_ctdb_repair import _Disc, _errors, _FakeRewriter, _with_strong
from test_ctdb_repair_auto import _frames, _read, _track
from test_repair_accuraterip import _database_of_the_files_on_disk, _Recording

from platterpus.accuraterip_db_answer import (
    AR_MATCHED,
    AR_NOT_DETERMINED,
    AR_NOT_IN_DATABASE,
    ArDbAnswer,
)
from platterpus.adapters import flac_rewrite
from platterpus.adapters.accuraterip_db import DbarLookup, LookupState
from platterpus.adapters.ctdb_client import CtdbEntry
from platterpus.config import Config
from platterpus.ctdb import decode
from platterpus.ctdb.repair_accuraterip import lookup_for_repair
from platterpus.ctdb.repair_first import (
    CHECK_OFF,
    READS_EVERYTHING,
    REPAIR_OFF,
    ExpectedTrack,
    RepairForecast,
    check_block,
    forecast_repair,
    forecast_sentence,
    why_not_repair_first,
)
from platterpus.ctdb.repair_promise import (
    never_repaired_text,
    tracks_left_to_the_repair,
    tracks_never_repaired,
)
from platterpus.ctdb.repair_run import repair_verified_rip
from platterpus.ctdb.repair_types import RepairStatus
from platterpus.ctdb.verify import CtdbVerifyResult, Verdict
from platterpus.goal_presets import GOAL_ARCHIVAL, PRESETS, apply_preset
from platterpus.verified_read_chase import CHASE_SKIPPED_REPAIR_CONFIRMED
from platterpus.workers.repair_first_check import RepairFirstCheck

_MATCHED = ArDbAnswer(AR_MATCHED, confidence=200)
_ABSENT = ArDbAnswer(AR_NOT_IN_DATABASE)


def _album_log(*numbers: int, verified: tuple[int, ...] = ()) -> object:
    return SimpleNamespace(
        tracks=[_track(n, verified=n in verified) for n in (numbers or (1, 2, 3))],
        accuraterip_disc_id=DISC_ID_TEXT,
        disc_tracks=len(numbers) or 3,
    )


def _database_of_the_clean_disc(disc: _Disc, folder: Path) -> _Recording:
    """AccurateRip as it is for a disc many people read right: the clean audio."""
    folder.mkdir()
    paths = [folder / p.name for p in disc.paths]
    for number, path in enumerate(paths, 1):
        path.write_bytes(disc.clean_track(number))
    return _Recording(_database_of_the_files_on_disk(paths))


def _forecast(disc: _Disc, database: _Recording, **changes: Any) -> RepairForecast:
    asked: dict[str, Any] = {
        "track_frames": [_frames(p) for p in disc.paths],
        "accuraterip_verified": {1: False, 2: False, 3: False},
        "accuraterip_lookup": lambda count: lookup_for_repair(
            database, _album_log(), count
        ),
        "decoder": _read,
        **changes,
    }
    result = asked.pop("result", disc.result)
    return forecast_repair(disc.paths, (1, 2, 3), result, **asked)


# --- a promise is what the repair then does ---------------------------------------


def _beyond_ctdb() -> dict[int, int]:
    """More errors in one column than the entry's parity can place."""
    column = 2 * 5880 + 321
    return {column + r * 11760: 0x0F0F + r for r in range(9)}


#: Every kind of damage the repair's own tests use, and whether it can be repaired.
_DAMAGE: dict[str, tuple[Callable[[], dict[int, int]], int, int]] = {
    "a burst and lone samples": (_errors, 0, 16),
    "the same at another pressing's offset": (_errors, 667, 16),
    "the same at a negative offset": (_errors, -1500, 16),
    "an older entry with less parity": (
        lambda: {2 * 5880 + 321 + r * 11760: 0x0F0F + r for r in range(4)},
        0,
        8,
    ),
    "more than the parity can place": (_beyond_ctdb, 0, 16),
}


@pytest.mark.parametrize(
    "damage",
    [
        "a burst and lone samples",
        "the same at another pressing's offset",
        "the same at a negative offset",
        "an older entry with less parity",
        "more than the parity can place",
    ],
)
def test_the_forecast_says_exactly_what_the_repair_then_does(
    tmp_path: Path, damage: str
) -> None:
    make, offset, npar = _DAMAGE[damage]
    folder = tmp_path / "album"
    folder.mkdir()
    disc = _Disc(folder, 31, make(), offset, npar)
    before = disc.snapshot()
    forecast = _forecast(disc, _database_of_the_clean_disc(disc, tmp_path / "clean"))
    assert disc.snapshot() == before, "asking changed a file"
    record = disc.repair()
    if record.status is not RepairStatus.REPAIRED:
        assert forecast.reason and forecast.tracks == ()
        assert forecast.why_not([1]) == forecast.reason
        return
    assert forecast.reason == ""
    assert [(t.track, t.samples, t.copy_crc, t.confirmed) for t in forecast.tracks] == [
        (r.track, r.samples_corrected, r.pcm_crc32_after, True) for r in record.tracks
    ]
    assert (forecast.entry_id, forecast.entry_confidence) == (
        record.entry_id,
        record.confidence,
    )
    assert forecast.why_not([t.track for t in record.tracks]) is None


def test_the_damage_sweep_holds_both_answers(tmp_path: Path) -> None:
    """Its floor: a sweep where nothing is refused, or all is, proves half of it."""
    statuses = set()
    for number, (make, offset, npar) in enumerate(_DAMAGE.values()):
        folder = tmp_path / str(number)
        folder.mkdir()
        statuses.add(_Disc(folder, 31, make(), offset, npar).repair().status)
    assert {RepairStatus.REPAIRED, RepairStatus.REFUSED} <= statuses


def _changed_since(disc: _Disc) -> dict[str, Any]:
    data = bytearray(disc.paths[2].read_bytes())
    data[4000] ^= 1
    disc.paths[2].write_bytes(bytes(data))
    return {}


def _undecodable(_disc: _Disc) -> dict[str, Any]:
    def broken(path: Path) -> bytes:
        raise RuntimeError(f"flac: {path.name} is damaged")

    return {"decoder": broken}


def _disc_crc_off(disc: _Disc) -> dict[str, Any]:
    """The entry's recovery data and its own checksum disagree: only the last proof,
    over the whole disc as it would be, can see that."""
    strong = next(e for e in disc.result.entries if e.entry_id == "32115")
    assert strong.crc is not None
    return {"result": _with_strong(disc.result, crc=strong.crc ^ 1)}


def _track_crc_off(disc: _Disc) -> dict[str, Any]:
    strong = next(e for e in disc.result.entries if e.entry_id == "32115")
    one, two, three = strong.track_crcs
    return {"result": _with_strong(disc.result, track_crcs=(one, two ^ 1, three))}


def _a_stronger_entry(disc: _Disc) -> dict[str, Any]:
    more = CtdbEntry(crc=0x0BADF00D, confidence=5000, entry_id="no-parity")
    entries = (*disc.result.entries, more)
    return {"result": dataclasses.replace(disc.result, entries=entries)}


#: What stops the repair, each with words its reason must hold. Every guard the
#: repair has (``repair_plan.py``, ``repair_apply.py``, the decoder and the tools)
#: is here, so a promise cannot skip one.
_STOPS: dict[str, tuple[Callable[[_Disc], dict[str, Any]], str]] = {
    "AccurateRip verified a track the repair would rewrite": (
        lambda _d: {"accuraterip_verified": {1: True, 2: False, 3: False}},
        "AccurateRip verified track 1",
    ),
    "a stronger entry that cannot be repaired toward": (
        _a_stronger_entry,
        "weaker entry is never made",
    ),
    "a file changed since the check": (_changed_since, "track 3"),
    "the whole disc would not match the entry": (
        _disc_crc_off,
        "repaired disc's CTDB CRC",
    ),
    "a repaired track would not match the entry": (
        _track_crc_off,
        "repaired track 2's CTDB CRC",
    ),
    "a file that will not decode": (_undecodable, "could not decode"),
}


@pytest.mark.parametrize(
    "stop",
    [
        "AccurateRip verified a track the repair would rewrite",
        "a stronger entry that cannot be repaired toward",
        "a file changed since the check",
        "the whole disc would not match the entry",
        "a repaired track would not match the entry",
        "a file that will not decode",
    ],
)
def test_whatever_stops_the_repair_stops_the_promise(tmp_path: Path, stop: str) -> None:
    """In the repair's own words: the promise and the repair give one reason."""
    folder = tmp_path / "album"
    folder.mkdir()
    disc = _Disc(folder, 32, _errors())
    database = _database_of_the_clean_disc(disc, tmp_path / "clean")
    assert _forecast(disc, database).why_not([1, 2]) is None, "floor: it is repairable"
    make, words = _STOPS[stop]
    changes = make(disc)
    forecast = _forecast(disc, database, **changes)
    assert forecast.tracks == () and words in forecast.reason
    assert forecast.why_not([1, 2]) == forecast.reason
    real = repair_verified_rip(
        disc.paths,
        changes.pop("result", disc.result),
        **{
            "samples_probe": _frames,
            "decoder": _read,
            "rewriter": _FakeRewriter(),
            **changes,
        },
    ).repair
    assert real is not None and real.status is not RepairStatus.REPAIRED
    assert real.reason == forecast.reason


def test_no_flac_to_write_with_stops_the_promise(tmp_path: Path) -> None:
    disc = _Disc(tmp_path, 32, _errors())
    forecast = _forecast(
        disc, _Recording(lambda *_a: None), missing_tool="flac not found on the host"
    )
    assert forecast.why_not([1]) == "flac not found on the host"


@pytest.mark.parametrize("answer", ["not in the database", "the lookup failed"])
def test_ctdb_alone_is_not_enough(tmp_path: Path, answer: str) -> None:
    """The repair would be made, and the track is still read again: one witness."""
    disc = _Disc(tmp_path, 33, _errors())
    # The damaged files' own checksums: the database holds the disc, and does not
    # hold the repaired tracks.
    held = _Recording(_database_of_the_files_on_disk(disc.paths))
    offline = _Recording(
        lambda *_a: DbarLookup(LookupState.FAILED, "http://x/", reason="offline")
    )
    forecast = _forecast(disc, held if answer == "not in the database" else offline)
    assert [t.track for t in forecast.tracks] == [1, 2]
    why = forecast.why_not([1])
    assert why is not None and why.startswith("AccurateRip does not confirm track 1")
    if answer == "the lookup failed":
        assert "offline" in why
        assert forecast.tracks[0].accuraterip_v2.answer == AR_NOT_DETERMINED


def test_all_the_tracks_or_none() -> None:
    """A read kept for one track changes the disc another's repair was worked out for."""
    good = ExpectedTrack(5, 3, 0xC96464AB, _ABSENT, _MATCHED)
    bad = ExpectedTrack(3, 1, 1, _ABSENT, _ABSENT)
    forecast = RepairForecast((good, bad), entry_id="32115", entry_confidence=1450)
    assert forecast.why_not([5]) is None
    assert "track 3" in str(forecast.why_not([5, 3]))
    assert "would change nothing on track 9" in str(forecast.why_not([5, 9]))
    assert forecast.why_not([]) is not None  # nothing asked is not a yes


def test_a_track_repaired_three_times_on_the_owners_disc_would_have_been_left() -> None:
    """Track 5 of the run filed for 2026-12-27, with its report's own numbers:
    v1 134C0B9D held by 129, v2 BCF4E815 by 200, entry 32115 by 1,450."""
    five = ExpectedTrack(
        5, 3, 0xC96464AB, ArDbAnswer(AR_MATCHED, confidence=129), _MATCHED
    )
    forecast = RepairForecast((five,), "", "32115", 1450, 41.237)
    assert forecast.why_not([5]) is None
    assert check_block(forecast, [5]) == {
        "confirmed": True,
        "reason": None,
        "entry_id": "32115",
        "entry_confidence": 1450,
        "seconds": 41.24,
        "tracks": [
            {
                "track": 5,
                "samples_corrected": 3,
                "pcm_crc32_after": "C96464AB",
                "accuraterip_v1_confidence": 129,
                "accuraterip_v2_confidence": 200,
            }
        ],
    }
    said = forecast_sentence(forecast, [5])
    assert "track 5: not read again" in said and "1,450 submissions" in said


# --- which rips ask at all ---------------------------------------------------------


def _config(**changes: object) -> Config:
    return dataclasses.replace(Config(), **changes)  # type: ignore[arg-type]  # a test's own values


def test_which_rips_ask() -> None:
    assert why_not_repair_first(Config()) is None  # Fast Verified, the default
    assert why_not_repair_first(_config(secure_rerip_dynamic=False)) == READS_EVERYTHING
    assert why_not_repair_first(_config(ctdb_verify_after_rip=False)) == CHECK_OFF
    assert why_not_repair_first(_config(ctdb_repair_after_rip=False)) == REPAIR_OFF
    assert why_not_repair_first(object()) == READS_EVERYTHING  # a missing setting


def test_only_archival_exact_goes_on_reading_among_the_goals() -> None:
    """Every goal is judged, so a new one cannot arrive undecided."""
    asks = {
        name: why_not_repair_first(apply_preset(Config(), name)) is None
        for name in PRESETS
    }
    assert len(asks) >= 3, "floor"
    assert [name for name, yes in asks.items() if not yes] == [GOAL_ARCHIVAL]


# --- the check, during a rip --------------------------------------------------------


@pytest.fixture
def raw_files(monkeypatch: pytest.MonkeyPatch) -> None:
    """The stand-in album's "FLAC" is its PCM, so decoding is reading."""
    monkeypatch.setattr(decode, "decode_flac_to_pcm", lambda p, **_k: _read(p))
    monkeypatch.setattr(decode, "total_samples", lambda p, **_k: _frames(p))
    monkeypatch.setattr(flac_rewrite.FlacRewriter, "missing", lambda _self: None)


def test_the_check_asks_both_databases_about_the_album_as_it_is(
    tmp_path: Path, raw_files: None
) -> None:
    folder = tmp_path / "album"
    folder.mkdir()
    disc = _Disc(folder, 34, _errors())
    database = _database_of_the_clean_disc(disc, tmp_path / "clean")
    ticks = iter([100.0, 130.5])
    check = RepairFirstCheck(disc.client, database, clock=lambda: next(ticks))
    heard: list[None] = []
    found = check.forecast(folder, _album_log(), {}, working=lambda: heard.append(None))
    assert found.why_not([1, 2]) is None, found.reason
    assert found.seconds == 30.5
    # As each file is read, so 45 quiet seconds still mean the drive is stuck.
    assert len(heard) >= 3
    assert len(database.asked) == 1


def test_a_read_kept_since_the_album_pass_is_the_one_judged(
    tmp_path: Path, raw_files: None
) -> None:
    """AccurateRip verified the read swapped in for track 1. The album log still
    describes the read before it, and a repair must not rewrite a verified track."""
    folder = tmp_path / "album"
    folder.mkdir()
    disc = _Disc(folder, 35, _errors())
    database = _database_of_the_clean_disc(disc, tmp_path / "clean")
    check = RepairFirstCheck(disc.client, database)
    assert check.forecast(folder, _album_log(), {}).why_not([2]) is None, "floor"
    found = check.forecast(folder, _album_log(), {1: _track(1, verified=True)})
    assert "AccurateRip verified track 1" in str(found.why_not([2]))


def test_a_right_album_and_a_cancelled_check_promise_nothing(
    tmp_path: Path, raw_files: None
) -> None:
    disc = _Disc(tmp_path, 36, {})
    database = _Recording(_database_of_the_files_on_disk(disc.paths))
    check = RepairFirstCheck(disc.client, database)
    assert "CTDB gives no repair to make" in str(
        check.forecast(tmp_path, _album_log(), {}).why_not([1])
    )
    check.cancel()
    assert "stopped" in str(check.forecast(tmp_path, _album_log(), {}).why_not([1]))


def test_a_log_that_does_not_fit_the_files_promises_nothing(
    tmp_path: Path, raw_files: None
) -> None:
    disc = _Disc(tmp_path, 37, _errors())
    check = RepairFirstCheck(disc.client, _Recording(lambda *_a: None))
    for album in (None, object(), _album_log(1, 2)):
        assert check.forecast(tmp_path, album, {}).why_not([1]) is not None


# --- never raises -------------------------------------------------------------------

_JUNK = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=5),
    lambda inner: (
        st.lists(inner, max_size=3)
        | st.dictionaries(
            st.sampled_from(
                ["track", "verified_read_chase", "outcome", "repair", "tracks"]
            ),
            inner | st.just(CHASE_SKIPPED_REPAIR_CONFIRMED),
            max_size=4,
        )
    ),
    max_leaves=10,
)


@given(_JUNK, _JUNK)
def test_no_record_makes_the_rule_raise(first: object, second: object) -> None:
    assert why_not_repair_first(first) is not None
    assert isinstance(tracks_left_to_the_repair(first), tuple)
    text = never_repaired_text(first, second)
    assert text is None or text.startswith("⚠")
    result = CtdbVerifyResult(Verdict.LOOKUP_ERROR)
    found = forecast_repair(
        [Path("a.flac")],
        (1,),
        result,
        track_frames=first,  # type: ignore[arg-type]  # junk on purpose
        accuraterip_verified=second,  # type: ignore[arg-type]  # junk on purpose
        accuraterip_lookup=lambda _count: None,
        decoder=_read,
    )
    assert found.why_not([1]) is not None


# --- a repair the rip counted on and did not get -------------------------------------


def _left(*numbers: int) -> list[Mapping[str, object]]:
    return [
        {
            "track": n,
            "verified_read_chase": {"outcome": CHASE_SKIPPED_REPAIR_CONFIRMED},
        }
        for n in numbers
    ]


def _ended(status: RepairStatus | None, *tracks: int, reason: str = "") -> object:
    repair = (
        None
        if status is None
        else SimpleNamespace(
            status=status,
            reason=reason,
            tracks=[SimpleNamespace(track=n) for n in tracks],
        )
    )
    return SimpleNamespace(repair=repair, message="CTDB lookup failed: offline")


def test_a_track_nobody_read_again_or_repaired_is_named() -> None:
    read = {"track": 3, "verified_read_chase": {"outcome": "no_read_verified"}}
    retried = [*_left(5, 7), read]
    assert tracks_left_to_the_repair(retried) == (5, 7)
    assert tracks_never_repaired(retried, _ended(RepairStatus.REPAIRED, 5, 7)) == ()
    assert never_repaired_text(retried, _ended(RepairStatus.REPAIRED, 5, 7)) is None
    assert tracks_never_repaired(retried, _ended(RepairStatus.REPAIRED, 5)) == (7,)
    # Every way it can end other than repaired, so a new status cannot slip by.
    others = [s for s in RepairStatus if s is not RepairStatus.REPAIRED]
    assert len(others) >= 2, "floor"
    for status in (None, *others):
        assert tracks_never_repaired(retried, _ended(status)) == (5, 7), status
    offline = never_repaired_text(retried, _ended(None))
    assert offline is not None
    assert offline.startswith("⚠ Tracks 5, 7 were not read again")
    assert "CTDB lookup failed: offline" in offline
    assert "File → Check an old rip…" in offline
    refused = never_repaired_text(
        _left(5), _ended(RepairStatus.REFUSED, reason="a guard said no")
    )
    assert refused is not None
    assert "Track 5 was" in refused and "a guard said no" in refused
    assert never_repaired_text([read], _ended(None)) is None


def test_the_check_watches_both_lookups_and_a_cancel_ends_them(
    tmp_path: Path, raw_files: None
) -> None:
    """TASKS R479. The clients' own half is in `test_accuraterip_db.py`."""
    disc = _Disc(tmp_path, 38, _errors())
    asked: dict[str, bool] = {}

    class _Watched:
        """What each client gives back: the client itself, asking at each lookup."""

        def __init__(self, inner: Any, go_on: Any, name: str) -> None:
            self.inner, self.go_on, self.name = inner, go_on, name

        def lookup(self, *args: Any) -> Any:
            asked[self.name] = self.go_on()
            return self.inner.lookup(*args)

        def __getattr__(self, name: str) -> Any:
            return getattr(self.inner, name)

    database = _database_of_the_clean_disc(disc, tmp_path / "clean")
    ctdb = SimpleNamespace(
        watched=lambda go_on: _Watched(disc.client, go_on, "CTDB"),
        lookup=disc.client.lookup,
        fetch_parity=disc.client.fetch_parity,
    )
    accuraterip = SimpleNamespace(
        watched=lambda go_on: _Watched(database, go_on, "AccurateRip"),
        lookup=database.lookup,
    )
    check = RepairFirstCheck(ctdb, accuraterip)
    heard: list[None] = []
    found = check.forecast(
        tmp_path, _album_log(), {}, working=lambda: heard.append(None)
    )
    assert found.why_not([1, 2]) is None, "floor: the check ran to its end"
    assert asked == {"CTDB": True, "AccurateRip": True} and heard
    check.cancel()
    check.forecast(tmp_path, _album_log(), {})
    assert asked["CTDB"] is False, "and a server is not tried again after a cancel"
