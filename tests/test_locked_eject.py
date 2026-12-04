"""``eject-while-ripping``: the eject asked under a live tray lock (TASKS R265).

The owner's decision 2 of 2026-12-04, *"Allow, as a measurement (Recommended)"*:
a narrow exception to ``cycle-tray``'s refusal under a rip, only where a lock
can hold, never a FAIL, and a tray that opened is closed once the rip ends.
"""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from platterpus import drive_tray
from platterpus.drive_tray import TrayCycle
from platterpus.uiscript import locked_eject_verbs as lev
from platterpus.uiscript.find_script import packaged_scripts_dir
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.script import parse

_LOCKED = ("cyanrip", "-N", "-d", "/dev/sr0", "--lock-tray", "-l", "1-3")


# --- The rules ------------------------------------------------------------------


def test_each_precondition_is_said_and_all_four_let_it_run() -> None:
    def ask(**over: Any) -> str:
        base: dict[str, Any] = {
            "device": "/dev/sr0",
            "own_rip": True,
            "build_lists": True,
            "rip_argv": _LOCKED,
        }
        base.update(over)
        return lev.precondition_problem(**base)

    assert ask() == ""
    assert "no drive" in ask(device="")
    assert "no rip this script started" in ask(own_rip=False)
    assert "does not list --lock-tray" in ask(build_lists=False)
    assert "not started with --lock-tray" in ask(rip_argv=("cyanrip", "-l", "1-3"))


def test_the_line_says_refused_or_opened_plainly() -> None:
    refused = lev.describe_result(
        opened=False,
        said="eject: unable to eject",
        rip_ended=True,
        rip_status="Done — all 3 tracks ripped cleanly",
        closed=None,
    )
    assert refused.startswith("the eject request was REFUSED")
    assert "eject: unable to eject" in refused and "all 3 tracks" in refused
    opened = lev.describe_result(
        opened=True,
        said="",
        rip_ended=True,
        rip_status="Rip failed",
        closed=TrayCycle(True, True, 12.0, ""),
    )
    assert opened.startswith("THE TRAY OPENED") and "disc back after 12.0s" in opened
    stuck = lev.describe_result(
        opened=True, said="", rip_ended=False, rip_status="", closed=None
    )
    assert "still running" in stuck and "NOT closed" in stuck


def test_an_eject_answer_of_any_other_shape_is_a_refusal_said() -> None:
    assert lev.eject_answer((True, "")) == (True, "")
    assert lev.eject_answer(None) == (False, "the eject request gave no answer")
    assert lev.eject_answer(("yes", 1))[0] is False


def test_the_request_is_the_cdrom_method_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never the SCSI method, which allows removal first and so lifts the lock."""
    seen: list[list[str]] = []
    monkeypatch.setattr(
        drive_tray, "_eject", lambda args: (seen.append(args), (False, "busy"))[1]
    )
    assert drive_tray.request_eject("/dev/sr0") == (False, "busy")
    assert seen == [["-r", "/dev/sr0"]]


# --- The verb, end to end with stand-ins ------------------------------------------


class _Runner:
    """Just enough of `ScriptRunner`: a window, a recorder and the deadline."""

    def __init__(self, argv: tuple[str, ...], *, own: bool = True) -> None:
        self.mixin: Any = type("R", (lev.LockedEjectVerbsMixin,), {})()
        worker = SimpleNamespace(_ripper_argv=argv)
        status = SimpleNamespace(current_status=lambda: "Done — all 3 tracks")
        self.mixin._window = SimpleNamespace(_rip_worker=worker, _rip_progress=status)
        self.mixin._ripper_build_tag = "v0.6.37"
        self.mixin._own_rip_running = lambda: own
        self.records: list[tuple[Outcome, str]] = []
        self.mixin._record = lambda step, outcome, detail="", **_k: self.records.append(
            (outcome, detail)
        )
        self.predicate: Callable[[], bool] | None = None

        def arm(step: Any, seconds: float, predicate: Any = None) -> None:
            self.predicate = predicate

        self.mixin._arm_deadline = arm

    def settle(self, end_rip_after: int = 3) -> tuple[Outcome, str]:
        """Tick the predicate (as the runner would) until it settles."""
        import time

        assert self.predicate is not None
        for tick in range(2000):
            if tick == end_rip_after:
                self.mixin._window._rip_worker = None  # the rip ends
            if self.predicate():
                return self.mixin._deadline_outcome, self.mixin._deadline_detail
            time.sleep(0.005)
        raise AssertionError("the step never settled")


@pytest.fixture
def lockable(monkeypatch: pytest.MonkeyPatch) -> None:
    from platterpus.adapters import drive_flags_args
    from platterpus.uiscript import offset_grading

    monkeypatch.setattr(offset_grading, "selected_device", lambda _w: "/dev/sr0")
    monkeypatch.setattr(
        drive_flags_args, "lock_tray_args_for_build", lambda _t: ["--lock-tray"]
    )


def _step() -> Any:
    return SimpleNamespace(verb="eject-while-ripping", args=[], line_no=9, source="")


def test_without_a_locked_rip_it_is_not_measured_and_asks_nothing(
    lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(drive_tray, "request_eject", lambda d: asked.append(d))
    run = _Runner(("cyanrip", "-l", "1-3"))
    run.mixin._do_eject_while_ripping(_step())
    assert run.records == [
        (
            Outcome.INFO,
            "not measured: the rip under it was not started with --lock-tray, so no "
            "lock holds the tray",
        )
    ]
    assert asked == [] and run.predicate is None


def test_a_refused_eject_waits_for_the_rip_and_never_closes_a_shut_tray(
    lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed: list[str] = []
    monkeypatch.setattr(
        drive_tray, "request_eject", lambda d: (False, "eject: unable to eject")
    )
    monkeypatch.setattr(drive_tray, "close_and_wait", lambda d: closed.append(d))
    run = _Runner(_LOCKED)
    run.mixin._do_eject_while_ripping(_step())
    outcome, detail = run.settle()
    assert outcome is Outcome.INFO
    assert detail.startswith("the eject request was REFUSED")
    assert "the rip then ended: Done — all 3 tracks" in detail
    assert closed == []


def test_a_tray_that_opened_is_said_and_closed_only_after_the_rip_ends(
    lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    monkeypatch.setattr(drive_tray, "request_eject", lambda d: (True, ""))
    run = _Runner(_LOCKED)

    def close(device: str) -> TrayCycle:
        reading = run.mixin._window._rip_worker is not None
        order.append(f"close while {'reading' if reading else 'ended'}")
        return TrayCycle(True, True, 8.0, "")

    monkeypatch.setattr(drive_tray, "close_and_wait", close)
    run.mixin._do_eject_while_ripping(_step())
    outcome, detail = run.settle(end_rip_after=40)
    assert outcome is Outcome.INFO  # a finding, never a FAIL
    assert detail.startswith("THE TRAY OPENED")
    assert "closed after the rip ended; disc back after 8.0s" in detail
    assert order == ["close while ended"]


# --- Where it runs ---------------------------------------------------------------


def test_read_speed_cap_asks_it_under_its_own_rip_and_records_the_rip() -> None:
    for name in ("drivecap.txt", "fullacceptance.txt"):
        verbs = [
            s.verb
            for s in parse((packaged_scripts_dir() / name).read_text(encoding="utf-8"))
        ]
        at = verbs.index("eject-while-ripping")
        assert verbs.count("eject-while-ripping") == 1, name
        assert verbs[at - 2 : at] == ["rip", "wait"], name
        assert verbs[at + 1 : at + 3] == ["record-accuracy", "pick-release"], name
