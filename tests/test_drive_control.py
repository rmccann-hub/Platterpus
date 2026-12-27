"""Tests for platterpus.drive_control.

The runner is injected so we never touch a real drive or container. We assert
the right commands are issued and — crucially — the safety property earlier
attempts got wrong: no kill pattern may use `-f`, because a full-command-line
match can hit the GUI's own command line ("platterpus") or the pkill's own.
"""

from __future__ import annotations

import functools
import logging
import os
import signal
import threading
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from platterpus import cancel_rescue, drive_control
from platterpus.adapters.cyanrip_backend import (
    diagnostics_args as backend_diagnostics_args,
)
from platterpus.adapters.cyanrip_backend import (
    diagnostics_record_name as backend_diagnostics_record_name,
)


class _Recorder:
    """Fake runner: records argv calls, returns a chosen exit code."""

    def __init__(self, returncode: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.returncode = returncode

    def __call__(self, argv: list[str]) -> SimpleNamespace:
        self.calls.append(argv)
        return SimpleNamespace(returncode=self.returncode)


def _base(argv: list[str]) -> list[str]:
    """argv with the executable reduced to its basename, so assertions don't
    depend on whether a tool resolved to an absolute path."""
    return [os.path.basename(argv[0]), *argv[1:]]


# --- regex safety (the bugs that bit us in real use) ---------------------


def test_no_kill_pattern_matches_the_full_command_line() -> None:
    """Every pkill here matches a process NAME; none uses `-f`.

    The old ripper's orchestrator pattern was the one `-f` match, anchored
    carefully so it could not hit the GUI or itself. It was removed on
    2026-09-24 with nothing left for it to kill; this pins that no `-f` pattern
    comes back without someone reading why it was dangerous.
    """
    patterns = drive_control._pkill_arglists()
    assert patterns, "no kill patterns at all"
    assert all("-f" not in args for args in patterns), patterns
    assert any("cyanrip" in arg for args in patterns for arg in args)


# --- eject_drive ---------------------------------------------------------


def test_eject_success() -> None:
    rec = _Recorder(returncode=0)
    assert drive_control.eject_drive("/dev/sr0", runner=rec) is True
    assert _base(rec.calls[0]) == ["eject", "/dev/sr0"]


def test_eject_busy_returns_false() -> None:
    rec = _Recorder(returncode=1)
    assert drive_control.eject_drive("/dev/sr0", runner=rec) is False


# --- fuser (device-based kill) -------------------------------------------


def test_fuser_kills_device_holders() -> None:
    rec = _Recorder(returncode=0)
    assert drive_control.free_device_holders("/dev/sr0", runner=rec) is True
    assert _base(rec.calls[0]) == ["fuser", "-s", "-k", "/dev/sr0"]


def test_fuser_sends_the_NAMED_signal_and_SIGKILL_only_by_default() -> None:
    """The other half of the post-cancel rescue, and it was missing.

    `tests/test_ui_main_window.py` asserts the rescue *requests* `signal="TERM"`.
    That is a claim about the call site. Nothing asserted the signal reached
    fuser's argv, and `revert_probe.py` proved it: disabling the append here left
    every test green. `CLAUDE.md` — *am I asserting that a thing HAPPENED, or
    that it was REQUESTED?*

    WHY THE SIGNAL IS ARCHIVAL. SIGKILL cannot be caught, so cyanrip runs no
    `atexit`, and `atexit` is where the log's completion footer and `Log FUN512:`
    signature are written. A rescue that stops the drive with SIGKILL turns every
    cancelled rip's log into an unverifiable fragment — the exact loss §I of the
    acceptance run exists to detect.

    Both directions, because the default must stay SIGKILL: the stuck-scan path
    frees a *wedged* reader with no log to protect, and quietly softening it to
    SIGTERM would leave a reader that ignores it holding the drive. (The shutdown
    path used to share that default, and cost a log its footer; it now goes
    through `stop_reader_gracefully`, tested below.)
    """
    rec = _Recorder(returncode=0)
    assert (
        drive_control.free_device_holders("/dev/sr0", runner=rec, signal="TERM") is True
    )
    assert _base(rec.calls[0]) == ["fuser", "-s", "-k", "-TERM", "/dev/sr0"], (
        f"the named signal did not reach fuser's argv: {_base(rec.calls[0])}"
    )

    # Default: fuser's own default, which is SIGKILL. No signal flag at all.
    rec2 = _Recorder(returncode=0)
    assert drive_control.free_device_holders("/dev/sr0", runner=rec2) is True
    assert _base(rec2.calls[0]) == ["fuser", "-s", "-k", "/dev/sr0"], (
        f"the default gained a signal flag: {_base(rec2.calls[0])}"
    )


def test_fuser_noop_without_device() -> None:
    rec = _Recorder(returncode=0)
    assert drive_control.free_device_holders("", runner=rec) is False
    assert rec.calls == []


# --- host kill -----------------------------------------------------------


def test_host_kill_targets_the_readers_by_name() -> None:
    rec = _Recorder(returncode=0)
    assert drive_control.kill_reader_on_host(runner=rec) is True
    assert len(rec.calls) == 1
    only = _base(rec.calls[0])
    # The reader/ripper by name (NO -f). Includes cyanrip, which is its own
    # reader (so cancelling a cyanrip rip actually stops it).
    assert only == ["pkill", "-KILL", "cdparanoia|cd-paranoia|cdrdao|cyanrip"]
    assert "-f" not in rec.calls[0]


# --- in-container fallback ----------------------------------------------


def test_in_container_uses_distrobox_enter() -> None:
    rec = _Recorder(returncode=0)
    assert drive_control.force_stop_in_container("ripping", runner=rec) is True
    assert _base(rec.calls[0]) == [
        "distrobox",
        "enter",
        "ripping",
        "--",
        "pkill",
        "-KILL",
        "cdparanoia|cd-paranoia|cdrdao|cyanrip",
    ]


# --- force_stop_drive orchestration --------------------------------------


def _force_stop(drive: _Drive) -> str:
    """`force_stop_drive` on the stand-in host."""
    return drive_control.force_stop_drive(
        "/dev/sr0",
        runner=drive.run,  # type: ignore[arg-type]  # a fake runner
        kill=drive.kill,
        pgid_of=drive.pgid_of,
    )


def test_force_stop_host_path_no_container_call() -> None:
    # The device-scoped kill reaches the reader → the broad name pkill is
    # skipped, and no distrobox fallback. Precise kill only, then eject.
    reader = _Proc(_READER, _READER)
    drive = _Drive(reader)
    msg = _force_stop(drive)
    cmds = [os.path.basename(c[0]) for c in drive.calls]
    assert "distrobox" not in cmds
    assert cmds == ["fuser", "eject"]
    assert reader.signals == ["KILL"]
    assert "spin down" in msg.lower()


def test_force_stop_does_not_broadly_pkill_when_device_scoped_kill_works() -> None:
    """Regression (#23): the old code ran a name-matched `pkill cyanrip` FIRST,
    which would SIGKILL a cyanrip ripping a *different* disc on another drive.
    When the device-scoped kill succeeds, the broad pkill must not run at all:
    only the process holding THIS drive is touched."""
    drive = _Drive(_Proc(_READER, _READER))
    _force_stop(drive)
    cmds = [os.path.basename(c[0]) for c in drive.calls]
    assert "pkill" not in cmds  # no by-name kill that could hit an unrelated rip
    assert cmds[0] == "fuser"  # the precise, device-scoped kill went first


def test_force_stop_never_signals_this_app() -> None:
    """TASKS R428: the drive is asked about its tray on a thread now, so this app
    can be holding it when Force stop is pressed. `fuser -k` SIGKILLs every
    holder, this process included; the reader must go and this app must not."""
    reader, this_app = _Proc(_READER, _READER), _Proc(os.getpid(), os.getpgid(0))
    drive = _Drive(this_app, reader)
    _force_stop(drive)
    assert this_app.signals == [], "Force stop signalled Platterpus itself"
    assert reader.signals == ["KILL"], "the reader was not stopped"
    assert not any("-k" in call for call in drive.calls), "the blind form was used"


def test_force_stop_looks_for_the_reader_by_name_when_only_this_app_holds_it() -> None:
    """This app's own stuck question must not pass for a stopped reader."""
    this_app = _Proc(os.getpid(), os.getpgid(0))
    drive = _Drive(this_app)
    _force_stop(drive)
    assert this_app.signals == []
    cmds = [os.path.basename(c[0]) for c in drive.calls]
    assert cmds == ["fuser", "pkill", "distrobox", "eject"]


def test_force_stop_still_kills_when_fuser_names_no_process() -> None:
    """fuser says "held" and prints no PID: the blind form is what is left."""
    rec = _Recorder(returncode=0)
    drive_control.force_stop_drive("/dev/sr0", runner=rec)
    assert ["-k" in call for call in rec.calls[:2]] == [False, True]


def test_force_stop_falls_back_to_broad_pkill_then_container_when_fuser_misses() -> (
    None
):
    # rc 1 everywhere → fuser catches nothing → broad host pkill → distrobox.
    rec = _Recorder(returncode=1)
    drive_control.force_stop_drive("/dev/sr0", runner=rec)
    cmds = [os.path.basename(c[0]) for c in rec.calls]
    assert cmds == ["fuser", "pkill", "distrobox", "eject"]


def test_force_stop_kills_before_ejecting() -> None:
    drive = _Drive(_Proc(_READER, _READER))
    _force_stop(drive)
    order = [os.path.basename(c[0]) for c in drive.calls]
    assert order.index("fuser") < order.index("eject")


# --- free_drive (scan-stall recovery: kill the reader, do NOT eject) ------


def _free(drive: _Drive, **kw: object) -> str:
    """`free_drive` on the stand-in host, each holder named by its PID."""
    return drive_control.free_drive(
        "/dev/sr0",
        runner=drive.run,  # type: ignore[arg-type]  # a fake runner
        kill=drive.kill,
        pgid_of=drive.pgid_of,
        describe=lambda pid: f"reader{pid} (pid {pid})",
        **kw,  # type: ignore[arg-type]  # test kwargs
    )


def test_free_drive_kills_but_never_ejects() -> None:
    """A wedged disc *scan* frees the drive without ejecting, so the disc stays
    in for a Rescan — the (device-scoped) kill runs but `eject` never does."""
    reader = _Proc(_READER, _READER)
    drive = _Drive(reader)
    msg = _free(drive)
    cmds = [os.path.basename(c[0]) for c in drive.calls]
    assert "eject" not in cmds
    assert cmds == ["fuser"]  # device-scoped kill succeeded; no broad pkill
    assert reader.signals == ["KILL"]
    assert "free" in msg.lower()


# --- free_drive names what it kills, and spares ours (TASKS R245) ----------


def test_free_drive_names_each_process_it_killed() -> None:
    """The row's ask: say which it killed. In the message and in the log."""
    first, second = _Proc(901, 901), _Proc(902, 902)
    msg = _free(_Drive(first, second))
    assert first.signals == ["KILL"] and second.signals == ["KILL"]
    assert "reader901 (pid 901)" in msg and "reader902 (pid 902)" in msg


def test_free_drive_never_signals_this_app() -> None:
    """Our own PID holding the node (the media poll's open) is never killed, and
    the broad name-matched kill is not run in its place."""
    me = _Proc(os.getpid(), os.getpgrp())
    drive = _Drive(me)
    msg = _free(drive)
    assert me.signals == []
    assert [os.path.basename(c[0]) for c in drive.calls] == ["fuser"]
    assert drive_control.REFUSED_OWN_PROCESS in msg


def test_free_drive_spares_a_reader_platterpus_started() -> None:
    """A cache check's group is spared and named; a stranger beside it is not."""
    check = _Proc(950, 950)  # the cache probe leads its own group
    stray = _Proc(_READER, _READER)
    drive = _Drive(check, stray)
    msg = _free(drive, spare_groups=(950,))
    assert check.signals == [] and stray.signals == ["KILL"]
    assert f"reader{_READER} (pid {_READER})" in msg


def test_free_drive_with_only_our_reader_holding_kills_nothing_by_name() -> None:
    """Every holder spared: no pkill or in-container kill, which would reach a
    spared cd-paranoia by its name, and the message says what was left."""
    check = _Proc(951, 950)  # a child of the probe, in its group
    drive = _Drive(check)
    msg = _free(drive, spare_groups=(950,))
    assert check.signals == []
    assert [os.path.basename(c[0]) for c in drive.calls] == ["fuser"]
    assert drive_control.SPARED_OURS in msg and "Did not stop" in msg


def test_free_drive_that_cannot_list_holders_spares_a_running_check() -> None:
    """fuser has no answer while a reader of ours runs: nothing is killed."""
    rec = _Recorder(returncode=124)
    msg = drive_control.free_drive("/dev/sr0", runner=rec, spare_groups=(950,))
    assert [os.path.basename(c[0]) for c in rec.calls] == ["fuser"]
    assert "could not tell" in msg


def test_free_drive_that_cannot_list_holders_falls_back_by_name() -> None:
    """With nothing of ours running, an unanswered listing frees the drive by
    the reader names as before, and says the process was not determined."""
    rec = _Recorder(returncode=124)
    msg = drive_control.free_drive("/dev/sr0", runner=_KillsByName(rec))
    assert [os.path.basename(c[0]) for c in rec.calls] == ["fuser", "pkill"]
    assert "not determined" in msg


class _KillsByName:
    """fuser answers nothing usable; the host pkill kills something."""

    def __init__(self, rec: _Recorder) -> None:
        self.rec = rec

    def __call__(self, argv: list[str]) -> SimpleNamespace:
        self.rec.calls.append(argv)
        rc = 0 if os.path.basename(argv[0]) == "pkill" else 124
        return SimpleNamespace(returncode=rc)


def test_describe_process_reads_the_kernels_name(tmp_path: object) -> None:
    from pathlib import Path

    root = Path(str(tmp_path))
    (root / "4321").mkdir()
    (root / "4321" / "comm").write_text("cd-paranoia\x1b[2J\n", encoding="utf-8")
    assert drive_control.describe_process(4321, proc_root=root) == (
        "cd-paranoia[2J (pid 4321)"
    )
    assert drive_control.describe_process(99, proc_root=root) == (
        "pid 99 (name not read)"
    )


def test_free_drive_falls_back_to_container_when_host_misses() -> None:
    # rc 1 everywhere → fuser lists no holder → broad host pkill → distrobox
    # fallback, still without any eject.
    rec = _Recorder(returncode=1)
    drive_control.free_drive("/dev/sr0", runner=rec)
    cmds = [os.path.basename(c[0]) for c in rec.calls]
    assert cmds == ["fuser", "pkill", "distrobox"]
    assert "eject" not in cmds


# --- the bounded shutdown budget (found on the rig, 2026-07-30) -----------


def test_budgeted_runner_skips_remaining_steps_once_the_budget_is_spent() -> None:
    """Window close runs the kill sequence ON the GUI thread by design, so the
    total must be bounded — capping each of its up-to-seven subprocesses at 20 s
    independently let a closing window sit frozen for over a minute.

    `_run_bounded` is stubbed so nothing is really executed, and the clock is ours
    so the test is deterministic and instant. The floor that stops this passing
    vacuously: the FIRST call must be shown to dispatch. A budget that refuses
    everything would also "skip once spent", and would be a different bug.
    """
    dispatched: list[list[str]] = []
    now = [1000.0]
    real_run = drive_control._run_bounded
    real_clock = drive_control.time.monotonic

    def stub(argv: list[str], timeout: float) -> SimpleNamespace:
        dispatched.append(argv)
        return SimpleNamespace(returncode=0)

    drive_control._run_bounded = stub  # type: ignore[assignment]  # test double
    drive_control.time.monotonic = lambda: now[0]  # type: ignore[assignment]  # test clock
    try:
        run = drive_control.budgeted_runner(5.0)

        inside = run(["pkill", "-probe-a"])
        assert dispatched == [["pkill", "-probe-a"]], (
            "a call inside the budget must really be dispatched"
        )
        assert inside.returncode == 0

        now[0] += 6.0  # budget spent
        after = run(["pkill", "-probe-b"])
    finally:
        drive_control._run_bounded = real_run  # type: ignore[assignment]
        drive_control.time.monotonic = real_clock  # type: ignore[assignment]

    assert len(dispatched) == 1, "a step past the budget must NOT be dispatched"
    assert after.returncode == 124, (
        "a skipped step reports the conventional timeout code, which the callers "
        "already read as 'this step killed nothing' — so the sequence degrades "
        "exactly as it would have if the command had run and matched nothing"
    )


def test_budgeted_runner_never_exceeds_the_per_step_ceiling() -> None:
    """A generous total budget must not let one wedged command eat the whole
    thing — later steps still need their share."""
    captured: list[float] = []
    real = drive_control._run_bounded

    def spy(argv: list[str], timeout: float) -> object:
        captured.append(timeout)
        return real(["/bin/true"], timeout)

    drive_control._run_bounded = spy  # type: ignore[assignment]  # test double
    try:
        run = drive_control.budgeted_runner(600.0)
        run(["/bin/true"])
    finally:
        drive_control._run_bounded = real  # type: ignore[assignment]
    assert captured, "the runner must actually have dispatched something"
    assert captured[0] <= drive_control._STEP_TIMEOUT_S


def test_free_drive_accepts_a_budgeted_runner_and_still_kills() -> None:
    """The budget must not change WHAT gets killed on the happy path — only how
    long we are willing to keep trying."""
    rec = _Recorder(returncode=0)
    drive_control.free_drive(device="/dev/sr0", runner=rec)
    assert any("fuser" in _base(c)[0] for c in rec.calls), (
        "the device-scoped kill must still be the first thing tried"
    )


# --- shutdown: SIGTERM, a grace, then SIGKILL (the fork's round 30 S25) ---------


class _Scripted:
    """Fake runner: answers each argv by its shape, and records every call.

    `fuser -s -k -TERM <dev>` and `fuser -s <dev>` are told apart by argv, so a
    test states what the device holder does over time: `held` is consumed one
    answer per `fuser -s` probe (its last value repeats).
    """

    def __init__(
        self, *, term_rc: int = 0, kill_rc: int = 0, held: list[int | None]
    ) -> None:
        self.calls: list[list[str]] = []
        self.term_rc = term_rc
        self.kill_rc = kill_rc
        self.held = held

    def __call__(self, argv: list[str]) -> SimpleNamespace:
        self.calls.append(argv)
        base = _base(argv)
        if base == ["fuser", "-s", "-k", "-TERM", "/dev/sr0"]:
            return SimpleNamespace(returncode=self.term_rc)
        if base == ["fuser", "-s", "/dev/sr0"]:
            rc = self.held[0] if len(self.held) == 1 else self.held.pop(0)
            if rc is None:
                raise OSError("fuser could not start")
            return SimpleNamespace(returncode=rc)
        if base == ["fuser", "-s", "-k", "/dev/sr0"]:
            return SimpleNamespace(returncode=self.kill_rc)
        return SimpleNamespace(returncode=0)  # pkill / distrobox "kill"

    def sigkills(self) -> list[list[str]]:
        """Every call that kills without a TERM flag: fuser -k, pkill, distrobox."""
        return [
            _base(c)
            for c in self.calls
            if (_base(c)[:3] == ["fuser", "-s", "-k"] and "-TERM" not in c)
            or _base(c)[0] in ("pkill", "distrobox")
        ]


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _stop(run: _Scripted, clock: _Clock, **kw: object) -> str:
    return drive_control.stop_reader_gracefully(
        "/dev/sr0",
        runner=run,
        sleep=clock.sleep,
        clock=clock,
        **kw,  # type: ignore[arg-type]  # test kwargs
    )


def test_shutdown_sends_SIGTERM_first_and_no_SIGKILL_once_the_reader_lets_go() -> None:
    """The round-29 rip was SIGKILLed 191 ms after a SIGTERM and lost its footer.
    Here the reader lets go on the third probe, inside the grace: no SIGKILL at all."""
    run, clock = _Scripted(held=[0, 0, 1]), _Clock()
    message = _stop(run, clock)
    assert _base(run.calls[0]) == ["fuser", "-s", "-k", "-TERM", "/dev/sr0"]
    assert run.sigkills() == [], run.calls
    assert "allowed to finish" in message
    assert clock.now < drive_control.READER_TERM_GRACE_S


def test_shutdown_escalates_to_SIGKILL_only_after_the_whole_grace() -> None:
    run, clock = _Scripted(held=[0]), _Clock()
    _stop(run, clock)
    assert _base(run.calls[0])[-2:] == ["-TERM", "/dev/sr0"]
    assert run.sigkills(), "a reader still holding the drive must be killed"
    assert clock.now >= drive_control.READER_TERM_GRACE_S, (
        f"escalated after {clock.now}s, before the grace was out"
    )
    first_kill = next(i for i, c in enumerate(run.calls) if _base(c) in run.sigkills())
    assert all(_base(c) != ["fuser", "-s", "/dev/sr0"] for c in run.calls[first_kill:])


def test_shutdown_escalates_when_fuser_cannot_say_whether_the_drive_is_held() -> None:
    """Fail-safe direction: "not determined" is never read as "released", or a
    reader could be left ripping after the app has gone (2026-07-01)."""
    for held in ([None], [124]):
        run, clock = _Scripted(held=list(held)), _Clock()
        _stop(run, clock)
        assert run.sigkills(), f"{held}: no escalation on an undeterminable answer"


def test_a_reader_already_signalled_is_not_signalled_again() -> None:
    """cyanrip's second SIGTERM force-exits without the footer."""
    run, clock = _Scripted(held=[0, 1]), _Clock()
    _stop(run, clock, already_signalled=True)
    assert not any("-TERM" in c for c in run.calls), run.calls
    assert run.sigkills() == []


def test_nothing_on_the_host_to_SIGTERM_falls_back_to_the_broad_stop() -> None:
    """If the host sees no holder, the in-container fallback is all that is left."""
    run, clock = _Scripted(term_rc=1, kill_rc=1, held=[1]), _Clock()
    _stop(run, clock)
    assert [os.path.basename(c[0]) for c in run.calls][:1] == ["fuser"]
    assert any(os.path.basename(c[0]) in ("pkill", "distrobox") for c in run.calls)


def test_device_is_held_is_tri_state() -> None:
    assert drive_control.device_is_held("/dev/sr0", runner=_Recorder(0)) is True
    assert drive_control.device_is_held("/dev/sr0", runner=_Recorder(1)) is False
    assert drive_control.device_is_held("/dev/sr0", runner=_Recorder(124)) is None
    assert drive_control.device_is_held("", runner=_Recorder(0)) is None


def test_the_shutdown_grace_is_twice_the_longest_read_on_record() -> None:
    """The fork's round 30 lap 5 S17: a grace shorter than one read loses the log.

    cyanrip acts on SIGTERM only once the read in hand returns, so a grace shorter
    than a read SIGKILLs the reader before it writes its footer. The fork cited
    reads of 11 s; our own filed log from the same drive has one of 20 s, and
    their tree, searched whole, two of 21 s (their round 30 lap 7 S16, which
    found this test read only our tree). So the floor is read from the logs FILED
    IN THIS TREE (cyanrip's own `Read stalls:` summary line), not from a number in
    a comment, and the fork's longest is filed here too
    (`docs/handshake/inbound/artifacts/round-30-lap-07-accurip-gddc1e8c.log`), so
    the population is both trees'. The next longer read filed raises it, and one
    did: the 2026-10-04 rig run's damaged disc, a read of 54 s on track 18
    (`docs/handshake/artifactsround30/round30oct04full.log`).

    Only `.log` files count: the `.md` laps quote the line's FORMAT with
    invented values (`longest 187s`) taken from the fork's tests. The run folders
    moved to the evidence branch (HR-2), so their logs are read from their
    byte-for-byte fixtures, once each: the same population as before the move.
    """
    import re
    from pathlib import Path

    from evidence_population import with_moved_evidence

    docs = Path(__file__).resolve().parents[1] / "docs"
    stall = re.compile(r"^Read stalls:\s.*?longest (?P<s>\d{1,5})s\b", re.M)
    longest: list[tuple[int, str]] = []
    for path in with_moved_evidence(docs.rglob("*.log"), "docs/**/*.log"):
        for match in stall.finditer(path.read_text(encoding="utf-8", errors="replace")):
            longest.append((int(match.group("s")), path.name))
    assert longest, (
        "no filed ripper log has a `Read stalls: … longest Ns` line, so this "
        "floor is checking nothing; if the line's wording moved, follow it"
    )
    worst, where = max(longest)
    assert worst >= 54, (
        f"the 54 s read in the filed 2026-10-04 rig log is gone: {longest}"
    )
    assert drive_control.READER_TERM_GRACE_S >= 2 * worst, (
        f"the SIGTERM grace is {drive_control.READER_TERM_GRACE_S:.0f}s and {where} "
        f"records a single read of {worst}s: a quit during such a read loses the "
        "log's footer"
    )


# --- One SIGTERM per ripper (the fork's round 30 lap 9 S28) ---------------------
#
# The stand-in below DELIVERS signals instead of recording argv. `_Recorder` and
# `_Scripted` answer `fuser -k` with an exit code, so they cannot show which
# process a signal reached or that it was its second — which is exactly how a
# rescue that gave a native cyanrip a second SIGTERM passed every test here.


class _Proc:
    """A process holding the drive, and every signal it has received."""

    def __init__(self, pid: int, pgid: int, signals: tuple[str, ...] = ()) -> None:
        self.pid = pid
        self.pgid = pgid
        self.signals: list[str] = list(signals)

    @property
    def footer_written(self) -> bool:
        """cyanrip's own rule (`cyanrip@174a134:src/cyanrip_main.c:1216-1221`): the
        first SIGTERM sets `quit_now` and the log is signed on the way out; a second
        one `_exit(1)`s first, and SIGKILL runs nothing at all."""
        return self.signals.count("TERM") == 1 and "KILL" not in self.signals


class _Drive:
    """The host as `fuser` and `kill(2)` see it: who holds /dev/sr0, from one table.

    `run` answers the listing (`fuser <dev>`, in psmisc's merged form), the probe
    (`fuser -s <dev>`) and the kill (`fuser -s -k [-SIG] <dev>`, delivered to every
    holder, as fuser does). After `held_probes` probes have answered "held", the
    drive is let go. Everything else (pkill, distrobox) finds nothing.
    """

    def __init__(self, *procs: _Proc, held_probes: int = 10**9) -> None:
        self.procs = {p.pid: p for p in procs}
        self.held_probes = held_probes
        self.calls: list[list[str]] = []

    def run(self, argv: list[str]) -> SimpleNamespace:
        self.calls.append(argv)
        base = _base(argv)
        holders = list(self.procs.values())
        if base == ["fuser", "/dev/sr0"]:
            out = "/dev/sr0:" + "".join(f" {p.pid:>6}" for p in holders) + "\n"
            return SimpleNamespace(returncode=0 if holders else 1, stdout=out)
        if base[:3] == ["fuser", "-s", "-k"] and base[-1] == "/dev/sr0":
            sig = base[3].lstrip("-") if len(base) == 5 else "KILL"
            for proc in holders:
                proc.signals.append(sig)
            return SimpleNamespace(returncode=0 if holders else 1)
        if base == ["fuser", "-s", "/dev/sr0"]:
            if self.held_probes <= 0:
                self.procs.clear()
            self.held_probes -= 1
            return SimpleNamespace(returncode=0 if self.procs else 1)
        return SimpleNamespace(returncode=1)

    def kill(self, pid: int, sig: int) -> None:
        proc = self.procs.get(pid)
        if proc is None:
            raise ProcessLookupError(pid)
        proc.signals.append(signal.Signals(sig).name.removeprefix("SIG"))

    def pgid_of(self, pid: int) -> int:
        proc = self.procs.get(pid)
        if proc is None:
            raise ProcessLookupError(pid)
        return proc.pgid


#: A native cyanrip is its own process-group leader (started with
#: `start_new_session=True`); so is the wrapper, and the reader in the container
#: is in a group of its own, which the wrapper's killpg never reaches.
_CYANRIP, _WRAPPER, _READER = 700, 500, 900


def _reach(
    pid: int, pgid: int | None, sent_at: float = 0.0
) -> drive_control.SignalledRipper:
    return drive_control.SignalledRipper(pid=pid, pgid=pgid, sent_at=sent_at)


def _rescue(
    drive: _Drive, reached: drive_control.SignalledRipper | None, now: float
) -> str:
    return drive_control.term_unsignalled_holders(
        "/dev/sr0",
        reached,
        drive.run,  # type: ignore[arg-type]  # a fake runner
        clock=lambda: now,
        pgid_of=drive.pgid_of,
        kill=drive.kill,
    )


def test_the_old_rescue_call_gave_a_native_cyanrip_its_second_signal() -> None:
    """The finding, reproduced on the stand-in, which is also its proof it can fail.

    The rescue used to run `fuser -s -k -TERM <dev>` whoever held the drive. A
    native cyanrip that already had the cancel's SIGTERM, still in its read at
    +5 s, got a second one and lost its footer.
    """
    cyanrip = _Proc(_CYANRIP, _CYANRIP, signals=("TERM",))
    drive_control.free_device_holders(
        "/dev/sr0",
        runner=_Drive(cyanrip).run,  # type: ignore[arg-type]  # a fake runner
        signal="TERM",
    )
    assert cyanrip.signals == ["TERM", "TERM"]
    assert not cyanrip.footer_written


def test_native_path_the_rescue_inside_the_grace_sends_no_second_signal() -> None:
    cyanrip = _Proc(_CYANRIP, _CYANRIP, signals=("TERM",))  # the cancel's, at t=100
    drive = _Drive(cyanrip)
    outcome = _rescue(drive, _reach(_CYANRIP, _CYANRIP, sent_at=100.0), now=105.0)
    assert outcome == "refused"
    assert cyanrip.signals == ["TERM"], cyanrip.signals
    assert cyanrip.footer_written
    assert not any(_base(c)[:3] == ["fuser", "-s", "-k"] for c in drive.calls), (
        f"the blind device-scoped kill ran while our ripper was alive: {drive.calls}"
    )


def test_native_path_after_the_grace_the_rescue_signals_and_the_footer_is_lost() -> (
    None
):
    """What happens past the grace, said and pinned: the holder is signalled.

    That is cyanrip's second SIGTERM, so it exits with no footer. It is the point
    at which the rest of the cancel path has also stopped waiting for one (the
    worker's reap SIGKILLs the same process, `RipWorker._reap_ripper`). The rescue
    fires at +5 s, so this branch is reached only if the countdown is ever made
    longer than the grace, or the timer is held up (a suspended laptop).
    """
    grace = drive_control.READER_TERM_GRACE_S
    for now, expected in (
        (100.0 + grace - 0.01, ["TERM"]),
        (100.0 + grace, ["TERM", "TERM"]),
    ):
        cyanrip = _Proc(_CYANRIP, _CYANRIP, signals=("TERM",))
        _rescue(_Drive(cyanrip), _reach(_CYANRIP, _CYANRIP, sent_at=100.0), now)
        assert cyanrip.signals == expected, (now - 100.0, cyanrip.signals)


def test_wrapper_path_the_rescue_is_unchanged_once_the_wrapper_is_reaped() -> None:
    """The rig's path, as the 2026-10-05 cancel shows it: the wrapper exited at the
    cancel, so nothing our cancel signalled is running and the worker hands over
    `None`. The rescue is the same `fuser -s -k -TERM` it always was, and the
    reader in the container gets its first signal."""
    reader = _Proc(_READER, _READER)
    drive = _Drive(reader)
    assert _rescue(drive, None, now=5.0) == "signalled"
    assert reader.signals == ["TERM"] and reader.footer_written
    assert [_base(c) for c in drive.calls] == [
        ["fuser", "-s", "-k", "-TERM", "/dev/sr0"]
    ]


def test_wrapper_path_the_reader_is_signalled_even_while_the_wrapper_lingers() -> None:
    """The rescue's real purpose is kept when the wrapper has NOT been reaped yet:
    the reader in the container is not in the wrapper's process group, so the
    cancel never reached it, and it is signalled."""
    reader = _Proc(_READER, _READER)
    drive = _Drive(reader)
    assert _rescue(drive, _reach(_WRAPPER, _WRAPPER), now=5.0) == "signalled"
    assert reader.signals == ["TERM"] and reader.footer_written


def test_a_native_cyanrip_is_spared_and_any_other_holder_is_not() -> None:
    cyanrip = _Proc(_CYANRIP, _CYANRIP, signals=("TERM",))
    other = _Proc(800, 800)
    outcome = _rescue(_Drive(cyanrip, other), _reach(_CYANRIP, _CYANRIP), now=5.0)
    assert outcome == "signalled"
    assert cyanrip.signals == ["TERM"] and other.signals == ["TERM"]


def test_a_holder_in_the_signalled_process_group_is_spared_too() -> None:
    """The cancel's killpg reached the whole group: a cyanrip a `PATH` shim started
    as its child had the signal even though its PID is not the one we spawned."""
    child = _Proc(_CYANRIP + 1, _CYANRIP, signals=("TERM",))
    assert _rescue(_Drive(child), _reach(_CYANRIP, _CYANRIP), now=5.0) == "refused"
    assert child.signals == ["TERM"]


def test_when_fuser_cannot_name_the_holder_nothing_is_signalled() -> None:
    """Not determined is never guessed at: a guess could be the second signal."""
    cyanrip = _Proc(_CYANRIP, _CYANRIP, signals=("TERM",))
    drive = _Drive(cyanrip)
    calls: list[list[str]] = []

    def held_but_unnamed(argv: list[str]) -> SimpleNamespace:
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout="/dev/sr0:\n")

    outcome = drive_control.term_unsignalled_holders(
        "/dev/sr0",
        _reach(_CYANRIP, _CYANRIP),
        held_but_unnamed,  # type: ignore[arg-type]  # a fake runner
        clock=lambda: 5.0,
        pgid_of=drive.pgid_of,
        kill=drive.kill,
    )
    assert outcome == "not determined"
    assert cyanrip.signals == ["TERM"]
    assert [_base(c) for c in calls] == [["fuser", "/dev/sr0"]]


def test_second_signal_refusal_names_which_condition_refused() -> None:
    pgids = {_CYANRIP: _CYANRIP, _CYANRIP + 1: _CYANRIP, _READER: _READER}

    def pgid_of(pid: int) -> int:
        if pid not in pgids:
            raise ProcessLookupError(pid)
        return pgids[pid]

    grace = drive_control.READER_TERM_GRACE_S
    reached = _reach(_CYANRIP, _CYANRIP, sent_at=10.0)

    def refusal(pid: int, r: drive_control.SignalledRipper | None, now: float) -> str:
        return drive_control.second_signal_refusal(pid, r, now=now, pgid_of=pgid_of)

    refused = drive_control.REFUSED_ALREADY_SIGNALLED
    assert refusal(_CYANRIP, reached, 15.0) == refused
    assert refusal(_CYANRIP + 1, reached, 15.0) == refused  # same group
    assert refusal(_READER, reached, 15.0) == ""  # never reached by our signal
    assert refusal(_CYANRIP, reached, 10.0 + grace) == ""  # the grace is spent
    assert refusal(_CYANRIP, None, 15.0) == ""  # nothing of ours is running
    assert refusal(123, reached, 15.0) == drive_control.REFUSED_GONE
    assert refusal(os.getpid(), reached, 15.0) == drive_control.REFUSED_OWN_PROCESS
    # Only the single process was signalled (the group kill fell back): its group
    # mates had no signal, so only the PID itself is spared.
    single = _reach(_CYANRIP, None, sent_at=10.0)
    assert refusal(_CYANRIP, single, 15.0) == refused
    assert refusal(_CYANRIP + 1, single, 15.0) == ""


def test_parse_fuser_pids_reads_the_pids_and_never_the_devices_digit() -> None:
    parse = drive_control.parse_fuser_pids
    # psmisc 23.7's own merged output, measured 2026-10-05: the name and a colon
    # on stderr, the PIDs on stdout.
    assert parse("/tmp/tmpuqylzkx7:    28377 28380\n", "/tmp/tmpuqylzkx7") == (
        28377,
        28380,
    )
    assert parse("/dev/sr0:   4321m 4321\n", "/dev/sr0") == (4321,)
    assert parse(
        "Cannot stat file /proc/99/fd/3: Permission denied\n/dev/sr0:   4321\n",
        "/dev/sr0",
    ) == (4321,)
    assert parse("/dev/sr0:\n", "/dev/sr0") == ()
    # A path whose last word is a number: only the name's own `:` is removed, so
    # the `2` stays glued to its colon and is never read as PID 2.
    assert parse("/run/media/disc 2:   4321\n", "/run/media/disc 2") == (4321,)
    assert parse("/dev/sr0: " + "9" * 4301, "/dev/sr0") == ()
    assert parse("", "/dev/sr0") == ()


def test_device_holders_is_tri_state() -> None:
    def answering(rc: int | None, out: str = "") -> drive_control.Runner:
        def run(argv: list[str]) -> SimpleNamespace:
            return SimpleNamespace(returncode=rc, stdout=out)

        return run  # type: ignore[return-value]  # a fake runner

    holders = drive_control.device_holders
    assert holders("/dev/sr0", answering(0, "/dev/sr0:  12 34\n")) == (12, 34)
    assert holders("/dev/sr0", answering(1)) == ()
    assert holders("/dev/sr0", answering(124)) is None
    assert holders("/dev/sr0", answering(0, "/dev/sr0:\n")) is None
    assert holders("", answering(0, "/dev/sr0:  12\n")) is None


def _shutdown(
    drive: _Drive, clock: _Clock, reached: drive_control.SignalledRipper | None
) -> str:
    return drive_control.stop_reader_gracefully(
        "/dev/sr0",
        runner=drive.run,  # type: ignore[arg-type]  # a fake runner
        sleep=clock.sleep,
        clock=clock,
        reached=reached,
        pgid_of=drive.pgid_of,
        kill=drive.kill,
    )


def test_native_path_shutdown_lets_the_cyanrip_our_cancel_reached_sign_its_log() -> (
    None
):
    """Closing the window mid-rip cancels first, and on a native install that
    SIGTERM reached cyanrip itself. The graceful stop's own SIGTERM, milliseconds
    later, was its second; now it only waits for the drive to be let go."""
    cyanrip = _Proc(_CYANRIP, _CYANRIP, signals=("TERM",))
    drive = _Drive(cyanrip, held_probes=3)
    _shutdown(drive, _Clock(), _reach(_CYANRIP, _CYANRIP, sent_at=0.0))
    assert cyanrip.signals == ["TERM"] and cyanrip.footer_written, cyanrip.signals


def test_native_path_shutdown_SIGKILLs_only_after_the_whole_grace() -> None:
    cyanrip = _Proc(_CYANRIP, _CYANRIP, signals=("TERM",))
    clock = _Clock()
    _shutdown(_Drive(cyanrip), clock, _reach(_CYANRIP, _CYANRIP, sent_at=0.0))
    assert cyanrip.signals == ["TERM", "KILL"], cyanrip.signals
    assert clock.now >= drive_control.READER_TERM_GRACE_S


def test_wrapper_path_shutdown_still_TERMs_the_reader_its_cancel_never_reached() -> (
    None
):
    """The close's own cancel signalled the wrapper, which is still alive
    milliseconds later; the reader in the container is not in its group and is
    signalled exactly as before."""
    reader = _Proc(_READER, _READER)
    drive = _Drive(reader, held_probes=2)
    message = _shutdown(drive, _Clock(), _reach(_WRAPPER, _WRAPPER, sent_at=0.0))
    assert reader.signals == ["TERM"] and reader.footer_written, reader.signals
    assert "allowed to finish" in message


# --- The post-cancel rescue waits past a read in flight (TASKS R357) -------------


class _RescueClock:
    """A clock the rescue's sleep advances, so a 120 s wait takes no time."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_the_rescue_sends_nothing_to_a_reader_that_lets_go_inside_the_wait(
    caplog: Any,
) -> None:
    """The cancel's SIGTERM reached it; it lets go 81 s in (the damaged disc's
    longest read, 2026-12-13): no signal, and the log says it let go on its own."""
    clock = _RescueClock()
    sent: list[str] = []
    with caplog.at_level(logging.INFO, logger="platterpus.cancel_rescue"):
        outcome = cancel_rescue.rescue_after_cancel(
            "/dev/sr0",
            None,
            is_held=lambda _d, _r: clock.now < 81.0,
            holders=lambda _d, _r: (4242,),
            describe=lambda pid: f"pid {pid}: cyanrip -d /dev/sr0",
            sleep=clock.sleep,
            clock=clock,
            term=lambda d, _reached, _runner: sent.append(d) or "signalled",
        )
    assert outcome == "released on its own" and sent == []
    assert cancel_rescue.RELEASED_ON_ITS_OWN_LINE in caplog.text
    assert 81.0 <= clock.now < cancel_rescue.RESCUE_READ_WAIT_S


def test_the_rescue_signals_a_reader_still_holding_the_drive_after_the_wait(
    caplog: Any,
) -> None:
    """Never reached, or inside a read longer than the wait: one SIGTERM, after
    the wait and not before, with the log saying which it saw."""
    for held, says in ((True, "is still held"), (None, "could not be asked")):
        clock = _RescueClock()
        sent: list[float] = []
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="platterpus.cancel_rescue"):
            outcome = cancel_rescue.rescue_after_cancel(
                "/dev/sr0",
                None,
                record_name=_RECORD,
                is_held=lambda _d, _r, h=held: h,
                holders=lambda _d, _r: (4242,),
                describe=lambda pid: f"pid {pid}: cyanrip -d /dev/sr0",
                argv=lambda _pid: _READER_ARGV,
                sleep=clock.sleep,
                clock=clock,
                term=lambda _d, _reached, _runner, spare, c=clock, out=sent: (
                    out.append(c.now) or "signalled"
                ),
            )
        assert outcome == "signalled" and len(sent) == 1, (held, sent)
        assert sent[0] >= cancel_rescue.RESCUE_READ_WAIT_S, "signalled inside the wait"
        assert says in caplog.text


def test_the_rescue_wait_outlasts_the_longest_read_measured() -> None:
    """81 s: the damaged disc's longest read on 2026-12-13 (the fork's round 45
    lap 11 S10). The wait must outlast it, and the worker's log wait must outlast
    the countdown, the rescue's wait, the read after its SIGTERM and the flush."""
    from platterpus.workers.rip_worker import cancelled_log_wait_s

    assert cancel_rescue.RESCUE_READ_WAIT_S > 81.0
    assert cancelled_log_wait_s() >= (
        drive_control.FORCE_STOP_COUNTDOWN_S
        + cancel_rescue.RESCUE_READ_WAIT_S
        + drive_control.READER_TERM_GRACE_S
    )
    assert cancel_rescue.rescue_after_cancel("", None) == "not determined"


# --- The rescue names what holds the drive by its command line (TASKS R376) -------
#
# The fork's round 46 lap 1 S20. The Full acceptance run of 2026-12-14, Z4: the
# rescue logged "the reader holding /dev/sr0 let go of it on its own ... 36s into
# the rescue's wait", but the cancelled rip's reader had ended, signed, at
# 10:18:28Z; what held the drive from 10:18:31Z was the script's own probe
# (app log, evidence f83d4637, line 33461, started 05:18:30.846 -0500).

#: The probe's argv as the app log gives it (the `--consumer` and record left
#: out), as `/proc/<pid>/cmdline` holds one: NUL-separated, NUL-terminated.
_Z4_PROBE = ["cyanrip", "-N", "-d", "/dev/sr0", "-I", "--read-vendor-settings"]


def _proc_with(tmp_path: Any, pid: int, argv: list[str], comm: str = "") -> Any:
    entry = tmp_path / str(pid)
    entry.mkdir()
    (entry / "cmdline").write_bytes(b"".join(a.encode() + b"\0" for a in argv))
    (entry / "comm").write_text(comm or (argv[0] if argv else "x"), encoding="utf-8")
    return tmp_path


def test_the_rescue_names_what_held_the_drive_by_its_command_line(
    caplog: Any, tmp_path: Any
) -> None:
    """Z4, reproduced: a probe holds the drive for 36 s of the wait, then lets go.
    The log names it by its command line and never calls it the reader."""
    proc = _proc_with(tmp_path, 4242, _Z4_PROBE)
    clock = _RescueClock()
    asked: list[str] = []
    with caplog.at_level(logging.INFO, logger="platterpus.cancel_rescue"):
        outcome = cancel_rescue.rescue_after_cancel(
            "/dev/sr0",
            None,
            is_held=lambda _d, _r: clock.now < 36.0,
            holders=lambda d, _r: asked.append(d) or (4242,),
            describe=lambda pid: cancel_rescue.command_line_of(pid, proc),
            sleep=clock.sleep,
            clock=clock,
            term=lambda *_a: "signalled",
        )
    assert outcome == "released on its own"
    assert asked, "floor: the holders were asked while the drive was held"
    released = next(
        r.getMessage() for r in caplog.records if "let go" in r.getMessage()
    )
    assert cancel_rescue.RELEASED_ON_ITS_OWN_LINE in released, "sigterm-world's key"
    assert "36s into the rescue's wait" in released
    assert (
        "What held it during the wait, by command line: pid 4242: cyanrip -N -d "
        "/dev/sr0 -I --read-vendor-settings"
    ) in released, released
    assert "the reader" not in released, "it named another process the reader"
    assert "the cancel's own SIGTERM reached it" not in released


def test_the_rescue_names_what_it_will_signal_and_signals_as_before(
    caplog: Any,
) -> None:
    """At the bound the warning names the holders now, then the SIGTERM step runs
    once, with the same device, reach and runner, and the cancelled rip's own
    record as what it may signal (R377): naming changes nothing that is signalled."""
    clock = _RescueClock()
    sent: list[tuple[str, object, object]] = []
    spares: list[Any] = []
    reached = drive_control.SignalledRipper(pid=11, pgid=11, sent_at=0.0)
    argv = {4242: ("prog4242", "--flag"), 77: _READER_ARGV}
    with caplog.at_level(logging.INFO, logger="platterpus.cancel_rescue"):
        outcome = cancel_rescue.rescue_after_cancel(
            "/dev/sr0",
            reached,
            "runner",  # type: ignore[arg-type]  # a marker, passed through untouched
            record_name=_RECORD,
            is_held=lambda _d, _r: True,
            holders=lambda _d, _r: (4242, 77),
            describe=lambda pid: f"pid {pid}: prog{pid} --flag",
            argv=argv.get,
            sleep=clock.sleep,
            clock=clock,
            term=lambda d, r, run, spare: (
                sent.append((d, r, run)) or spares.append(spare) or "signalled"
            ),
        )
    assert outcome == "signalled"
    assert sent == [("/dev/sr0", reached, "runner")]
    assert spares[0](77) == "" and "not the cancelled rip's reader" in spares[0](4242)
    warning = next(
        r.getMessage() for r in caplog.records if "SIGTERM now" in r.getMessage()
    )
    assert "what holds it now, by command line: pid 4242: prog4242 --flag; pid 77" in (
        warning
    )
    assert "pid 77: prog77 --flag [the cancelled rip's own reader]" in warning


def test_naming_the_holders_never_signals_anything() -> None:
    """Through the real `device_holders`: every command the naming runs, and the
    wait's own asks, are `fuser` without `-k`. Only the SIGTERM step, stood in for
    here, may signal (Critical rule #3's exception, unchanged)."""
    import subprocess

    ran: list[list[str]] = []

    def runner(argv: list[str]) -> subprocess.CompletedProcess[str]:
        ran.append(argv)
        out = "/dev/sr0:  4242" if "-s" not in argv else ""
        return subprocess.CompletedProcess(argv, 0, out, "")

    clock = _RescueClock()
    cancel_rescue.rescue_after_cancel(
        "/dev/sr0",
        None,
        runner,
        record_name=_RECORD,
        wait_s=3.0,
        sleep=clock.sleep,
        clock=clock,
        term=lambda *_a, **_k: "signalled",
        describe=lambda pid: f"pid {pid}",
        argv=lambda _pid: _READER_ARGV,
    )
    assert any("-s" not in argv for argv in ran), "floor: the holders were named"
    assert all(os.path.basename(argv[0]) == "fuser" for argv in ran), ran
    assert not any(
        "-k" in argv or any(a.startswith("-TERM") for a in argv) for argv in ran
    )


def test_a_command_line_is_read_quoted_bounded_and_never_raises(tmp_path: Any) -> None:
    proc = _proc_with(tmp_path, 1, ["cyanrip", "-a", "album=two words", "x\x1by"])
    assert cancel_rescue.command_line_of(1, proc) == (
        "pid 1: cyanrip -a 'album=two words' 'x?y'"
    )
    long = _proc_with(tmp_path, 2, ["cyanrip", "-t", "x" * 2000])
    bounded = cancel_rescue.command_line_of(2, long)
    assert bounded.startswith("pid 2: cyanrip -t") and "character(s) omitted" in bounded
    assert len(bounded) < 400
    empty = _proc_with(tmp_path, 3, [], comm="kworker")
    assert cancel_rescue.command_line_of(3, empty) == (
        "kworker (pid 3), with no command line"
    )
    assert "could not be read" in cancel_rescue.command_line_of(9, tmp_path)
    mine = cancel_rescue.command_line_of(os.getpid())
    assert mine.startswith(f"pid {os.getpid()}: ") and "python" in mine.lower()


# --- The rescue signals only the cancelled rip's own reader (TASKS R377) ----------
#
# The owner's decision of 2026-12-16, *"Only the cancelled rip (Recommended)"*, with
# the fork's agreement (its round 46 lap 3 S18). The rescue's SIGTERM was the blind
# `fuser -s -k -TERM <device>`, which reached every process holding the drive up to
# 125 s after the cancel: on 2026-12-14 (Z4) the script's own probe held the drive
# for 35 s of the wait, and a rip started inside the wait was not guarded at all.
# Driven through the real `term_unsignalled_holders` and `device_holders` on the
# `_Drive` stand-in, which delivers each signal to the process it reaches.

#: The cancelled pass's record, named by the product's own builder.
_RECORD = backend_diagnostics_record_name(datetime(2026, 12, 15, 10, 15, 0, tzinfo=UTC))
#: The cancelled rip's reader, as the host's /proc shows it behind the wrapper.
_READER_ARGV = (
    "/usr/bin/cyanrip",
    "-N",
    "-d",
    "/dev/sr0",
    *backend_diagnostics_args(datetime(2026, 12, 15, 10, 15, 0, tzinfo=UTC)),
    "-D",
    "cancel me",
)
#: Z4's probe, with the record a script step names (a different second's).
_PROBE_ARGV = (
    *_Z4_PROBE,
    *backend_diagnostics_args(datetime(2026, 12, 15, 10, 18, 30, tzinfo=UTC)),
)


def _rescue_on(drive: _Drive, proc: Any, **kwargs: Any) -> str:
    """The rescue as the window runs it, on `drive`, to its bound."""
    clock = _RescueClock()
    kwargs.setdefault("sleep", clock.sleep)
    kwargs.setdefault("record_name", _RECORD)
    return cancel_rescue.rescue_after_cancel(
        "/dev/sr0",
        None,
        drive.run,  # type: ignore[arg-type]  # a fake runner
        clock=clock,
        term=functools.partial(
            drive_control.term_unsignalled_holders,
            kill=drive.kill,
            pgid_of=drive.pgid_of,
        ),
        describe=lambda pid: cancel_rescue.command_line_of(pid, proc),
        argv=lambda pid: cancel_rescue.argv_of(pid, proc),
        **kwargs,
    )


def test_a_holder_that_is_not_the_cancelled_rips_reader_is_never_signalled(
    caplog: Any, tmp_path: Any
) -> None:
    """Z4's probe, had it held the drive past the bound: named, left alone, and
    no blind `fuser -k` ran. It is not the cancel's to stop."""
    probe = _Proc(4242, 4242)
    proc = _proc_with(tmp_path, 4242, list(_PROBE_ARGV))
    drive = _Drive(probe)
    with caplog.at_level(logging.INFO):
        outcome = _rescue_on(drive, proc)
    assert outcome == "left alone"
    assert probe.signals == [], f"the probe was signalled: {probe.signals}"
    assert not any("-k" in argv for argv in drive.calls), drive.calls
    assert ["fuser", "/dev/sr0"] in [_base(c) for c in drive.calls], "floor: asked"
    left = [r.getMessage() for r in caplog.records if "left alone" in r.getMessage()]
    assert any(
        drive_control.LEFT_ALONE_LINE in line
        and "cyanrip -N -d /dev/sr0 -I --read-vendor-settings" in line
        and f"does not name {_RECORD}" in line
        for line in left
    ), left


def test_the_cancelled_rips_own_reader_is_signalled_and_no_other_holder(
    caplog: Any, tmp_path: Any
) -> None:
    """The reader the cancel never reached (the wrapper path) still holds the
    drive at the bound, beside the probe: one SIGTERM, to the reader alone."""
    reader, probe = _Proc(_READER, _READER), _Proc(4242, 4242)
    proc = _proc_with(tmp_path, _READER, list(_READER_ARGV))
    _proc_with(tmp_path, 4242, list(_PROBE_ARGV))
    drive = _Drive(reader, probe)
    with caplog.at_level(logging.INFO, logger="platterpus.cancel_rescue"):
        outcome = _rescue_on(drive, proc)
    assert outcome == "signalled"
    assert reader.signals == ["TERM"] and reader.footer_written, reader.signals
    assert probe.signals == [], f"the probe was signalled: {probe.signals}"
    warning = next(
        r.getMessage() for r in caplog.records if "SIGTERM now" in r.getMessage()
    )
    assert f"pid {_READER}: /usr/bin/cyanrip" in warning
    assert "[the cancelled rip's own reader]" in warning


def test_a_new_rip_stops_the_rescue_and_nothing_is_signalled(tmp_path: Any) -> None:
    """A Start 30 s into the wait: the rescue stops at its next ask, before its
    bound, and signals nothing, not even the cancelled rip's own reader."""
    reader = _Proc(_READER, _READER)
    proc = _proc_with(tmp_path, _READER, list(_READER_ARGV))
    drive = _Drive(reader)
    clock = _RescueClock()
    stop = threading.Event()

    def sleep(seconds: float) -> None:
        clock.sleep(seconds)
        if clock.now >= 30.0:
            stop.set()  # the window's `_stop_post_cancel_rescue`, at the Start

    outcome = cancel_rescue.rescue_after_cancel(
        "/dev/sr0",
        None,
        drive.run,  # type: ignore[arg-type]  # a fake runner
        record_name=_RECORD,
        stop=stop,
        sleep=sleep,
        clock=clock,
        term=functools.partial(
            drive_control.term_unsignalled_holders,
            kill=drive.kill,
            pgid_of=drive.pgid_of,
        ),
        describe=lambda pid: cancel_rescue.command_line_of(pid, proc),
        argv=lambda pid: cancel_rescue.argv_of(pid, proc),
    )
    assert outcome == cancel_rescue.STOPPED
    assert reader.signals == [], reader.signals
    assert 30.0 <= clock.now < cancel_rescue.RESCUE_READ_WAIT_S


def test_a_stop_that_lands_at_the_bound_still_signals_nothing() -> None:
    """The step itself refuses once the stop is set: a Start between the
    rescue's last ask and its SIGTERM cannot have its reader signalled."""
    stop = threading.Event()
    stop.set()
    spare = cancel_rescue.cancelled_reader_only(
        _RECORD, stop, lambda _pid: _READER_ARGV, lambda pid: f"pid {pid}"
    )
    assert "a new rip started" in spare(_READER)
    assert (
        cancel_rescue.cancelled_reader_only(
            _RECORD, threading.Event(), lambda _pid: _READER_ARGV, str
        )(_READER)
        == ""
    )


def test_with_no_record_the_reader_cannot_be_told_apart_and_nothing_is_signalled(
    caplog: Any, tmp_path: Any
) -> None:
    """A build that withholds `--diagnostics` (stock cyanrip): no holder can be
    shown to be the cancelled rip's reader, so none is signalled, and the log
    says NOT DETERMINED and that Force stop ends it."""
    reader = _Proc(_READER, _READER)
    proc = _proc_with(tmp_path, _READER, list(_READER_ARGV))
    drive = _Drive(reader)
    with caplog.at_level(logging.INFO, logger="platterpus.cancel_rescue"):
        outcome = _rescue_on(drive, proc, record_name="")
    assert outcome == "not determined"
    assert reader.signals == []
    assert cancel_rescue.UNIDENTIFIED_LINE in caplog.text
    assert "NOT DETERMINED" in caplog.text and "Force stop" in caplog.text


def test_the_record_is_read_off_the_argv_as_cyanrip_reads_it(tmp_path: Any) -> None:
    """The flag's one spelling, the last one wins, a folder is dropped, and an
    argv naming none, or a /proc entry that cannot be read, names nothing."""
    assert cancel_rescue.record_name_in(_READER_ARGV) == _RECORD
    assert cancel_rescue.record_name_in(["x", f"--diagnostics=/rips/{_RECORD}"]) == (
        _RECORD
    )
    assert cancel_rescue.record_name_in(
        ["x", "--diagnostics", "a.json", "--diagnostics", "b.json"]
    ) == ("b.json")
    assert cancel_rescue.record_name_in(["x", "--diagnostics"]) == ""
    assert cancel_rescue.record_name_in(_Z4_PROBE) == ""
    proc = _proc_with(tmp_path, 5, list(_READER_ARGV))
    assert cancel_rescue.argv_of(5, proc) == _READER_ARGV
    assert cancel_rescue.argv_of(6, proc) is None


def test_the_shutdown_stop_still_signals_every_holder_as_before() -> None:
    """R377 is the rescue's: the shutdown stop passes no `spare`, so with nothing
    our cancel reached still running it is the same `fuser -s -k -TERM`."""
    probe = _Proc(4242, 4242)
    drive = _Drive(probe)
    assert _rescue(drive, None, now=5.0) == "signalled"
    assert probe.signals == ["TERM"]
    assert [_base(c) for c in drive.calls] == [
        ["fuser", "-s", "-k", "-TERM", "/dev/sr0"]
    ]
