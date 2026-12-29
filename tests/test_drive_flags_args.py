# SPDX-License-Identifier: GPL-3.0-only
"""`.37`'s three new options: which builds take each, and the words (our round 44 lap 4 S10).

`--overwrite-existing`, `--lock-tray` and `--read-c2` are each sent only to a build
whose provider contract lists it in P1, because cyanrip refuses an option it does
not know and a refused rip reads as a missing ripper. These tests hold each set to
the contracts filed under `docs/handshake/inbound/artifacts/` (read from the
`.json` where the build filed one, as `test_argv_surface_agreement` reads them),
and the words and refusals of `adapters/drive_flags_args.py`. Which ROUTES send
each is held where the routes are: `test_overwrite_existing_routes.py`,
`test_lock_tray_sends.py` and `test_round44_drive_scripts.py`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import pytest
from test_argv_surface_agreement import contract_flags

from platterpus.adapters.drive_flags_args import (
    LOCK_TRAY_FLAG,
    MEASURE_ACCURATE_STREAM_FLAG,
    OVERWRITE_EXISTING_FLAG,
    READ_C2_FLAG,
    assert_no_measure_accurate_stream,
    assert_no_read_c2,
    lock_tray_args,
    lock_tray_args_for_build,
    overwrite_existing_args,
    read_c2_args_for_build,
    read_c2_problem,
)
from platterpus.adapters.rip_backend import RipError
from platterpus.deps import fork_source

_ARTIFACTS: Final[Path] = (
    Path(__file__).resolve().parent.parent / "docs/handshake/inbound/artifacts"
)
_TAG_35: Final[str] = "platterpus-fork-g1280aa4"
_TAG_36: Final[str] = "platterpus-fork-ged95bf2"
_TAG_37: Final[str] = "platterpus-fork-ga815ed3"
#: `.38`, round 45's build under test from 2026-12-09, not published.
_TAG_38: Final[str] = "platterpus-fork-g6366c07"
#: `.39` rebuilt, round 46's build under review from 2026-12-16, not published.
_TAG_39: Final[str] = "platterpus-fork-gb01dfff"
_TAG_40: Final[str] = "platterpus-fork-g9559c6f"
#: `.41`, round 48's build, approved by it, and `FORK_PIN` from its close.
_TAG_41: Final[str] = "platterpus-fork-g178ed48"
#: `.42`, round 49's build under review, released after round 48 closed.
_TAG_42: Final[str] = "platterpus-fork-g132256a"
#: Each build's filed provider contract.
_CONTRACTS: Final[dict[str, str]] = {
    _TAG_35: "round-42-lap-01-provider-contract-g11c2d91.md",
    _TAG_36: "round-43-lap-05-provider-contract-g93422c9.md",
    _TAG_37: "round-44-lap-05-provider-contract-g01fbb78.md",
    _TAG_38: "round-45-lap-09-provider-contract-g43349d5.md",
    _TAG_39: "round-46-lap-03-provider-contract-g8e710b4.md",
    _TAG_40: "round-47-lap-01-provider-contract-g4a7b8a6.md",
    _TAG_41: "round-48-lap-01-provider-contract-gb5be292.md",
    _TAG_42: "round-48-lap-09-provider-contract-g153d790.md",
}
#: Tags that must never be sent a gated option: stock cyanrip, nothing read, a
#: fork commit we have not read, and an older numbered release.
_UNLISTED: Final[tuple[str, ...]] = (
    "release",
    "",
    "platterpus-fork-g0000000",
    "platterpus-fork-gfb28088",
)


def _flags(tag: str) -> set[str]:
    return contract_flags(_ARTIFACTS / _CONTRACTS[tag])


# --- each set is exactly the builds whose contract lists the option -----------


@pytest.mark.parametrize(
    ("flag", "members"),
    [
        (OVERWRITE_EXISTING_FLAG, fork_source.BUILD_TAGS_ACCEPTING_OVERWRITE_EXISTING),
        (LOCK_TRAY_FLAG, fork_source.BUILD_TAGS_ACCEPTING_LOCK_TRAY),
        (READ_C2_FLAG, fork_source.BUILD_TAGS_ACCEPTING_READ_C2),
    ],
)
def test_each_set_is_the_builds_whose_contract_lists_it(
    flag: str, members: frozenset[str]
) -> None:
    listing = {tag for tag in _CONTRACTS if flag in _flags(tag)}
    # Floor: the two newest contracts were read and do list it.
    assert _TAG_37 in listing, flag
    assert _TAG_38 in listing, flag
    assert _TAG_39 in listing, flag
    assert _TAG_40 in listing, flag
    assert _TAG_41 in listing, flag
    assert _TAG_42 in listing, flag
    assert members == frozenset(listing), (flag, sorted(members), sorted(listing))


def test_the_sets_are_the_ones_the_fork_named() -> None:
    """The fork's lap 3 S33: `.36` already takes `--overwrite-existing` as a
    no-op; `--lock-tray` and `--read-c2` are new in `.37`. `.35`, FORK_PIN until
    round 44 closed (2026-12-07), gets none of the three; `.37` was FORK_PIN from
    then until round 45 closed (2026-12-14), when `.38`, its build under test from
    2026-12-09, became FORK_PIN; both keep all three (their contracts' P1), so an
    app rip on the approved build sends `--lock-tray`. `.39` rebuilt, round 46's
    build under review from 2026-12-16 and FORK_PIN from its close (2026-12-23),
    keeps all three too, and so do `.40`, round 47's build under review from
    2026-12-23 and FORK_PIN from its close (2026-12-26), `.41`, round 48's build
    under review from 2026-12-27 and FORK_PIN from its close (2026-12-29), and
    `.42`, whose contract lists all three in its P1."""
    assert fork_source.BUILD_TAGS_ACCEPTING_OVERWRITE_EXISTING == {
        _TAG_36,
        _TAG_37,
        _TAG_38,
        _TAG_39,
        _TAG_40,
        _TAG_41,
        _TAG_42,
    }
    assert fork_source.BUILD_TAGS_ACCEPTING_LOCK_TRAY == {
        _TAG_37,
        _TAG_38,
        _TAG_39,
        _TAG_40,
        _TAG_41,
        _TAG_42,
    }
    assert fork_source.BUILD_TAGS_ACCEPTING_READ_C2 == {
        _TAG_37,
        _TAG_38,
        _TAG_39,
        _TAG_40,
        _TAG_41,
        _TAG_42,
    }
    assert f"{fork_source.FORK_BRANCH}-g{fork_source.FORK_PIN}" == _TAG_41
    assert f"{fork_source.FORK_BRANCH}-g{fork_source.PIN_UNDER_REVIEW}" == _TAG_42


@pytest.mark.parametrize(
    "accepts",
    [
        fork_source.accepts_overwrite_existing,
        fork_source.accepts_lock_tray,
        fork_source.accepts_read_c2,
    ],
)
def test_the_accessors_take_dirty_and_case_and_refuse_the_rest(
    accepts: object,
) -> None:
    assert callable(accepts)
    for tag in (_TAG_37, _TAG_37 + "-dirty", _TAG_37.upper(), f"  {_TAG_37} "):
        assert accepts(tag) is True, tag
    for tag in (*_UNLISTED, _TAG_35, "-dirty"):
        assert accepts(tag) is False, tag


def test_36_takes_overwrite_but_not_the_two_drive_options() -> None:
    assert fork_source.accepts_overwrite_existing(_TAG_36)
    assert not fork_source.accepts_lock_tray(_TAG_36)
    assert not fork_source.accepts_read_c2(_TAG_36)


# --- the words ------------------------------------------------------------------


def test_overwrite_needs_consent_and_a_listed_build() -> None:
    assert overwrite_existing_args(_TAG_37, True) == [OVERWRITE_EXISTING_FLAG]
    assert overwrite_existing_args(_TAG_36, True) == [OVERWRITE_EXISTING_FLAG]
    assert overwrite_existing_args(_TAG_37, False) == []
    for tag in (*_UNLISTED, _TAG_35):
        assert overwrite_existing_args(tag, True) == [], tag


def test_lock_tray_goes_only_to_a_listed_build() -> None:
    assert lock_tray_args(_TAG_37, True) == [LOCK_TRAY_FLAG]
    assert lock_tray_args_for_build(_TAG_37) == [LOCK_TRAY_FLAG]
    assert lock_tray_args(_TAG_37, False) == []
    for tag in (*_UNLISTED, _TAG_35, _TAG_36):
        assert lock_tray_args(tag, True) == [], tag
        assert lock_tray_args_for_build(tag) == [], tag


def test_read_c2_goes_only_to_a_listed_build() -> None:
    assert read_c2_args_for_build(_TAG_37) == [READ_C2_FLAG]
    for tag in (*_UNLISTED, _TAG_35, _TAG_36):
        assert read_c2_args_for_build(tag) == [], tag


@pytest.mark.parametrize("value", [1, 0, "yes", None, 1.0])
def test_a_consent_that_is_not_a_bool_is_refused_not_read(value: object) -> None:
    """A truthy 1 or "yes" read as consent could overwrite a rip nobody agreed to."""
    with pytest.raises(RipError, match="overwrite_existing"):
        overwrite_existing_args(_TAG_37, value)  # type: ignore[arg-type]  # the refusal under test
    with pytest.raises(RipError, match="lock_tray"):
        lock_tray_args(_TAG_37, value)  # type: ignore[arg-type]  # the refusal under test


def test_read_c2_without_diagnostics_is_a_problem_as_cyanrip_refuses_it() -> None:
    """The fork's lap 5 S8: exit 64 without `--diagnostics`."""
    assert "needs" not in read_c2_problem(["-N", "-I"])
    assert read_c2_problem(["-N", "-I"]) == ""
    assert read_c2_problem(["-N", READ_C2_FLAG, "--diagnostics", "x.json"]) == ""
    problem = read_c2_problem(["-N", READ_C2_FLAG])
    assert "--diagnostics" in problem and "64" in problem
    # `-j` is not the spelling `.37` takes, so it does not satisfy the rule.
    assert read_c2_problem(["-N", READ_C2_FLAG, "-j", "x.json"]) != ""


def test_the_chokepoint_refuses_read_c2_in_an_app_rip() -> None:
    assert_no_read_c2(["cyanrip", "-N", LOCK_TRAY_FLAG])
    with pytest.raises(RipError, match="never from a rip"):
        assert_no_read_c2(["cyanrip", "-N", READ_C2_FLAG])


def test_the_chokepoint_refuses_measure_accurate_stream_in_an_app_rip() -> None:
    """`.38`'s `--measure-accurate-stream` (the fork's round 45 lap 9 S10) is
    never an app rip's: the chokepoint refuses it, and lets every other argv by."""
    assert MEASURE_ACCURATE_STREAM_FLAG == "--measure-accurate-stream"
    assert_no_measure_accurate_stream(["cyanrip", "-N", LOCK_TRAY_FLAG])
    with pytest.raises(RipError, match="do not measure accurate stream"):
        assert_no_measure_accurate_stream(
            ["cyanrip", "-N", MEASURE_ACCURATE_STREAM_FLAG]
        )
