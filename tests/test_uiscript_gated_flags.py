# SPDX-License-Identifier: GPL-3.0-only
"""`(lock-tray)` and `(read-c2)` in a `cyanrip` step (our round 44 lap 4 S10).

Each expands to `.37`'s flag only for a build whose contract lists it, under the
gate the app's argv builder uses (`adapters/drive_flags_args.py`), and to nothing
otherwise, with a note; `(read-c2)` only beside a `--diagnostics` record, which
cyanrip refuses it without (the fork's round 44 lap 5 S8). The sanitiser refuses
a typed `--read-c2` with no record. And `cycle-tray … held-is-measured` grades a
tray that will not open after a SIGKILLed `--lock-tray` rip as a measurement.
"""

from __future__ import annotations

import pytest

from platterpus.drive_tray import TrayCycle
from platterpus.uiscript.drive_state_verbs import tray_held_outcome
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.script import (
    args_as_preflight_sees_them,
    expand_identity,
    sanitise_cyanrip_args,
)

_TAG_35 = "platterpus-fork-g1280aa4"
_TAG_36 = "platterpus-fork-ged95bf2"
_TAG_37 = "platterpus-fork-ga815ed3"
_RIP = ["-N", "-d", "/dev/sr0", "-o", "flac", "-l", "5"]


def test_37_gets_both_flags_beside_its_record() -> None:
    args, notes = expand_identity(
        [*_RIP, "(diagnostics)", "(lock-tray)", "(read-c2)"], build_tag=_TAG_37
    )
    assert "--lock-tray" in args and "--read-c2" in args
    assert "--diagnostics" in args
    assert not any("(lock-tray)" in n or "(read-c2)" in n for n in notes)
    assert sanitise_cyanrip_args(args) is None


@pytest.mark.parametrize("tag", [_TAG_35, _TAG_36, "", "release"])
def test_a_build_that_does_not_list_them_is_sent_nothing_and_told(tag: str) -> None:
    args, notes = expand_identity(
        [*_RIP, "(diagnostics)", "(lock-tray)", "(read-c2)"], build_tag=tag
    )
    assert "--lock-tray" not in args and "--read-c2" not in args
    assert "(lock-tray)" not in args and "(read-c2)" not in args
    assert any(n.startswith("(lock-tray) sent nothing") for n in notes)
    assert any(n.startswith("(read-c2) sent nothing") for n in notes)


def test_read_c2_without_a_record_expands_to_nothing() -> None:
    """A line with no `(diagnostics)`: the placeholder must not build the pair
    cyanrip refuses at exit 64."""
    args, notes = expand_identity([*_RIP, "(read-c2)"], build_tag=_TAG_37)
    assert "--read-c2" not in args
    assert any("no --diagnostics record" in n for n in notes)


def test_a_typed_read_c2_with_no_record_is_refused_by_the_sanitiser() -> None:
    refusal = sanitise_cyanrip_args([*_RIP, "--read-c2"])
    assert refusal is not None and "--diagnostics" in refusal
    paired = [*_RIP, "--read-c2", "--diagnostics", "x.json"]
    assert sanitise_cyanrip_args(paired) is None


def test_the_preflight_judges_the_line_as_for_the_production_build() -> None:
    """FORK_PIN is `.37` from round 44's close (2026-12-07), which lists both, so
    the preflight sees both flags, with `--diagnostics` beside `--read-c2`, and the
    line still passes the sanitiser. (Until then FORK_PIN was `.35`, which lists
    neither, and the preflight saw neither.)"""
    args = args_as_preflight_sees_them(
        [*_RIP, "(diagnostics)", "(read-c2)", "(lock-tray)"]
    )
    assert "--read-c2" in args and "--lock-tray" in args and "--diagnostics" in args
    assert "(read-c2)" not in args and "(lock-tray)" not in args
    assert sanitise_cyanrip_args(args) is None


# --- cycle-tray … held-is-measured ------------------------------------------------


def _cycle(opened: bool, closed: bool) -> TrayCycle:
    return TrayCycle(opened, closed, 3.0 if closed else None, "" if closed else "x")


def test_a_tray_that_will_not_open_is_a_measurement() -> None:
    outcome, said = tray_held_outcome([_cycle(False, False)], "cycle 1: x")
    assert outcome is Outcome.INFO
    assert "measurement, not a failure" in said and "HW-26" in said
    # R267: it never says a lock held; the rip's own row says whether one did.
    assert (
        "Tray lock: row" in said and "not held, and the lock is not the cause" in said
    )


def test_a_tray_that_opened_and_will_not_close_is_still_a_failure() -> None:
    outcome, _ = tray_held_outcome([_cycle(True, False)], "cycle 1: x")
    assert outcome is Outcome.FAIL


def test_a_cycle_that_worked_is_info_as_before() -> None:
    outcome, said = tray_held_outcome([_cycle(True, True)], "cycle 1: back")
    assert outcome is Outcome.INFO and said == "cycle 1: back"
