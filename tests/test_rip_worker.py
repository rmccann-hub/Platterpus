"""Tests for platterpus.workers.rip_worker.

We drive the worker synchronously (no QThread, no event loop) — Qt
signals are callable regardless of whether an event loop is running.
Connected slots receive emissions immediately because we use direct
connections by default. This keeps the tests fast and deterministic.

The RipBackend is replaced with a fake so we don't need a real
cyanrip binary.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from collections.abc import Callable, Iterable
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import ReaderRelease
from evidence_paths import evidence
from PySide6.QtWidgets import QApplication

from platterpus import diagnostics, record_fate
from platterpus.adapters.rip_backend import (
    RipBackend,
    RipError,
    RipHandle,
    RipMetadata,
    TrackTag,
)
from platterpus.redraw_run import REDRAW_ELISION_PHRASE
from platterpus.rip_plan import PLAN_PREFIX
from platterpus.time_left import TimeLeft
from platterpus.workers import rip_worker as rip_worker_module
from platterpus.workers.rip_worker import (
    RipParameters,
    RipWorker,
    _describe_activity,
)

# The `qapp` fixture comes from tests/conftest.py. Worker tests don't
# strictly need a QApplication (QCoreApplication would be enough), but
# the UI tests in the same suite do — so we standardize on the wider
# fixture to avoid "QCoreApplication created, can't upgrade" crashes.


# --- Fakes ----------------------------------------------------------------


class _FakeHandle:
    """Implements the RipHandle interface for the worker to consume.

    **`wait()` honours its timeout.** It used to accept the argument and return the
    exit code anyway, which made this fake incapable of the failure it was standing
    in for: the real `wait()` on an undrained pipe blocks forever, and a fake that
    always returns instantly means no test can ever see that (`docs/testing.md`
    §5.t). `never_exits=True` makes it behave like the real thing does when the
    ripper is blocked writing to a full pipe.
    """

    def __init__(
        self,
        lines: Iterable[str] = (),
        exit_code: int = 0,
        *,
        never_exits: bool = False,
        cancel_returns: int | None = -15,
        build_tag: str = "",
    ) -> None:
        self._lines: list[str] = list(lines)
        # The real handle's banner build tag, read at spawn (`RipHandle.build_tag`):
        # what the exit code means depends on it (`ripper_exit_class`). "" is the
        # real handle's own value when no banner was read.
        self.build_tag: str = build_tag
        self._exit_code: int = exit_code
        self._never_exits: bool = never_exits
        self._cancel_returns: int | None = cancel_returns
        self.cancel_calls: int = 0
        self.terminate_calls: int = 0
        self.kill_calls: int = 0
        # Every signal this handle's process was sent, in order. The REAL
        # `cancel()` sends a SIGTERM before its SIGKILL, and to a cyanrip that
        # already had our SIGTERM that is its second signal: `_exit(1)`, no
        # footer. A fake whose `cancel()` only counted calls could not show that
        # (the round 30 lap 9 S28 review), so it records what the real one sends.
        self.signals: list[str] = []
        # Every timeout the worker asked us to wait for, so a test can assert the
        # wait was *bounded* rather than merely that it returned.
        self.wait_timeouts: list[float | None] = []
        # The real handle's process: a PID, and `returncode` set once reaped.
        self.pid: int = 424242
        self.returncode: int | None = None

    def log_lines(self) -> Iterable[str]:
        yield from self._lines

    def wait(self, timeout: float | None = None) -> int:
        self.wait_timeouts.append(timeout)
        if self._never_exits:
            if timeout is None:
                # The bug, made loud instead of infinite: an unbounded wait here is
                # what hung the rip worker's thread forever. Failing fast is the
                # only way a test can tell the difference.
                raise AssertionError(
                    "wait() was called with NO timeout while the ripper is still "
                    "running and its pipe is undrained — this is the deadlock. "
                    "Use RipWorker._reap_ripper, which bounds the wait."
                )
            raise subprocess.TimeoutExpired(cmd="cyanrip", timeout=timeout)
        self.returncode = self._exit_code
        return self._exit_code

    def terminate(self) -> int | None:
        # Non-blocking cancel path used from the GUI thread — the worker forwards
        # here so a wedged drive can't freeze the window. Returns the process
        # group signalled, as the real one does: the PID, since the ripper is
        # started in a session of its own.
        self.terminate_calls += 1
        self.signals.append("TERM")
        return self.pid

    def cancel(
        self, term_timeout: float = 5.0, kill_timeout: float = 5.0
    ) -> int | None:
        self.cancel_calls += 1
        self.signals.extend(["TERM", "KILL"])
        return self._cancel_returns

    def kill(self, timeout: float = 5.0) -> int | None:
        self.kill_calls += 1
        self.signals.append("KILL")
        return self._cancel_returns


class _FakeBackend(RipBackend):
    """Backend whose `rip()` returns a pre-baked _FakeHandle."""

    def __init__(self, handle: _FakeHandle | None = None) -> None:
        self._handle: _FakeHandle | None = handle
        self._raise_on_rip: Exception | None = None
        self.rip_calls: list[dict[str, object]] = []
        # Optional: called with each recorded rip-call dict, so a test can write
        # the log/FLAC files a real rip would produce (used by the auto-fix
        # tests). Default None → no files written (the other tests don't need it).
        self.rip_side_effect = None

    def set_handle(self, handle: _FakeHandle) -> None:
        self._handle = handle

    def raise_on_rip(self, exc: Exception) -> None:
        self._raise_on_rip = exc

    # ABC plumbing — not used by the worker tests but required to be a
    # non-abstract subclass.
    def list_drives(self) -> list:  # type: ignore[type-arg]
        return []

    def disc_info(self, drive: str, **_asked: object):  # type: ignore[no-untyped-def]
        raise NotImplementedError

    def rip(
        self,
        drive: str,
        release_id: str,
        output_dir: Path,
        track_template: str,
        unknown: bool = False,
        cover_art: str = "",
        max_retries: int = 5,
        secure_rerip_matches: int = 0,
        force_overread: bool = False,
        read_offset_override: int | None = None,
        metadata=None,
        # Mirrors the ABC exactly. A fake that quietly accepts **kwargs would
        # have hidden this widening, which is the harness-fidelity rule: a
        # stand-in must not be more permissive than the real thing.
        disc_track_total: int | None = None,
        read_speed: int = 0,
        only_tracks: tuple[int, ...] = (),
        prefer_disc_isrc: bool = False,
        reread_time_limit_s: int | None = None,
        reread_until_accuraterip: int | None = None,
        overwrite_existing: bool = False,
        lock_tray: bool = False,
        stop_track_file: str = "",
    ) -> RipHandle:
        self.rip_calls.append(
            {
                "drive": drive,
                "release_id": release_id,
                "output_dir": output_dir,
                "unknown": unknown,
                "cover_art": cover_art,
                "max_retries": max_retries,
                "secure_rerip_matches": secure_rerip_matches,
                "force_overread": force_overread,
                "read_offset_override": read_offset_override,
                "metadata": metadata,
                "read_speed": read_speed,
                "only_tracks": tuple(only_tracks),
                "prefer_disc_isrc": prefer_disc_isrc,
                "reread_time_limit_s": reread_time_limit_s,
                "reread_until_accuraterip": reread_until_accuraterip,
                "overwrite_existing": overwrite_existing,
                "lock_tray": lock_tray,
                "stop_track_file": stop_track_file,
            }
        )
        if self._raise_on_rip:
            raise self._raise_on_rip
        if self.rip_side_effect is not None:
            self.rip_side_effect(self.rip_calls[-1])
        assert self._handle is not None
        return self._handle  # type: ignore[return-value]

    def version(self) -> str:
        return "fake 0.0.0"


def _params(tmp_path: Path, **overrides: object) -> RipParameters:
    defaults: dict = {
        "drive": "/dev/sr0",
        "release_id": "mbid-abc",
        "output_dir": tmp_path,
        "track_template": "t",
    }
    defaults.update(overrides)
    return RipParameters(**defaults)


# --- Signal-collector helper ----------------------------------------------


def _ripper_lines(lines: list[str]) -> list[str]:
    """The log lines that came from the RIPPER, with our own plan removed.

    Every rip now opens by stating what it is about to do — the pre-rip plan, so
    a flag that is off is discovered before a 70-minute read rather than after
    it. Those lines share a prefix precisely so a consumer (a test, or the eye)
    can tell them from the ripper's own output. Filtering here keeps each test
    asserting its own subject rather than re-listing the plan.
    """
    return [line for line in lines if not line.startswith(PLAN_PREFIX)]


class _Signals:
    """Accumulates signal emissions for assertion."""

    def __init__(self) -> None:
        self.log_lines: list[str] = []
        self.progress: list[tuple[float, float]] = []  # (overall, task)
        self.statuses: list[str] = []
        self.current_tracks: list[int] = []
        self.completed_tracks: list[int] = []
        self.errors: list[str] = []
        self.finished: list[tuple[bool, str]] = []
        self.time_lefts: list[TimeLeft] = []

    def attach(self, worker: RipWorker) -> None:
        worker.log_line.connect(self.log_lines.append)
        worker.progress.connect(
            lambda overall, task: self.progress.append((overall, task))
        )
        worker.status.connect(self.statuses.append)
        worker.current_track.connect(self.current_tracks.append)
        worker.track_completed.connect(self.completed_tracks.append)
        worker.error.connect(self.errors.append)
        worker.finished.connect(lambda ok, path: self.finished.append((ok, path)))
        worker.time_left.connect(self.time_lefts.append)


# --- Happy-path tests -----------------------------------------------------


def test_emits_log_lines_in_order(qapp: QApplication, tmp_path: Path) -> None:
    handle = _FakeHandle(lines=["one", "two", "three"], exit_code=0)
    backend = _FakeBackend(handle=handle)
    worker = RipWorker(backend, _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    # The rip now opens with its own PLAN (rip_plan.describe_rip_plan) — what it
    # is about to do, before anything spawns. Those lines are ours, not the
    # ripper's, and they are all prefixed; strip them here so this test keeps
    # asserting the thing it is about, which is the ORDER of the ripper's output.
    assert _ripper_lines(sigs.log_lines) == ["one", "two", "three"]
    # …and the plan really did precede them, rather than being filtered into
    # nothing by a prefix that no longer matches.
    assert sigs.log_lines[0].startswith(PLAN_PREFIX)
    assert sigs.finished == [(True, "")]
    assert sigs.errors == []


def test_finished_reports_success_on_zero_exit(
    qapp: QApplication, tmp_path: Path
) -> None:
    handle = _FakeHandle(lines=[], exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    assert sigs.finished[0][0] is True


def test_secure_rerip_param_forwarded_to_backend(
    qapp: QApplication, tmp_path: Path
) -> None:
    """RipParameters.secure_rerip_matches must reach RipBackend.rip()."""
    handle = _FakeHandle(lines=[], exit_code=0)
    backend = _FakeBackend(handle=handle)
    worker = RipWorker(backend, _params(tmp_path, secure_rerip_matches=2))

    worker.start_rip()

    assert backend.rip_calls[0]["secure_rerip_matches"] == 2


def test_force_overread_param_forwarded_to_backend(
    qapp: QApplication, tmp_path: Path
) -> None:
    """RipParameters.force_overread (the Overread toggle → cyanrip -O) must
    reach RipBackend.rip(); off stays off."""
    handle = _FakeHandle(lines=[], exit_code=0)
    backend = _FakeBackend(handle=handle)
    worker = RipWorker(backend, _params(tmp_path, force_overread=True))

    worker.start_rip()

    assert backend.rip_calls[0]["force_overread"] is True


# --- Adaptive read-speed ladder -------------------------------------------


def test_fixed_speed_mode_is_single_pass_and_forwards_read_speed(
    qapp: QApplication, tmp_path: Path
) -> None:
    backend = _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0))
    worker = RipWorker(
        backend, _params(tmp_path, read_speed_mode="fixed", read_speed=4)
    )

    worker.start_rip()

    assert len(backend.rip_calls) == 1  # no ladder in fixed mode
    assert backend.rip_calls[0]["read_speed"] == 4


def test_auto_ladder_clean_disc_is_a_single_pass(
    qapp: QApplication, tmp_path: Path
) -> None:
    # No read errors (the default parse of no-log → no errors) → one pass, at max.
    backend = _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0))
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="auto_ladder"))

    worker.start_rip()

    assert len(backend.rip_calls) == 1
    assert backend.rip_calls[0]["read_speed"] == 0  # started at the drive's max
    assert worker.speed_attempts[0].clean is True


def test_auto_ladder_re_rips_slower_on_read_errors_then_stops_clean(
    qapp: QApplication, tmp_path: Path
) -> None:
    """A pass with unrecoverable read errors triggers a re-rip a rung slower;
    once a pass reads clean, the ladder stops.

    Stock cyanrip's shape: no completion footer, so the pass is judged finished by
    its finish report and its track blocks against the disc total we asked for.
    It exits 1 over its errors (`return !!err_cnt`), as the real one does; this
    test once faked exit 0 there, and a ladder gated on exit 0 passed it.
    """
    backend = _per_pass_backend(
        tmp_path, [(_stock_log(errors=3), 1), (_stock_log(errors=0), 0)]
    )
    worker = RipWorker(
        backend, _params(tmp_path, read_speed_mode="auto_ladder", disc_track_total=1)
    )
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    assert len(backend.rip_calls) == 2  # re-ripped once
    assert backend.rip_calls[0]["read_speed"] == 0  # max first
    assert backend.rip_calls[1]["read_speed"] == 8  # stepped down to 8×
    attempts = worker.speed_attempts
    assert [a.clean for a in attempts] == [False, True]
    assert len(sigs.finished) == 1 and sigs.finished[0][0] is True


def test_auto_ladder_hard_failure_is_not_marked_clean(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Regression: a pass that HARD-FAILS (non-zero exit) must be recorded as NOT
    clean, so the report's `unresolved` flag is right — even if its log shows no
    read-error line. Earlier code marked a failed rip clean (success short-circuit)."""
    from platterpus.read_speed_ladder import attempts_to_report

    backend = _FakeBackend(handle=_FakeHandle(lines=[], exit_code=1))  # hard fail
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="auto_ladder"))

    worker.start_rip()

    assert len(backend.rip_calls) == 1  # a hard failure is NOT re-ripped
    assert worker.speed_attempts[-1].clean is False
    assert attempts_to_report(worker.speed_attempts)["unresolved"] is True


def test_auto_ladder_flags_unresolved_after_exhausting_the_ladder(
    qapp: QApplication, tmp_path: Path
) -> None:
    """A disc that never reads clean escalates down the whole ladder + -Z, then
    stops (bounded) and is left FLAGGED as unresolved — quality never went down."""
    from platterpus.read_speed_ladder import MAX_ATTEMPTS, attempts_to_report

    backend = _per_pass_backend(tmp_path, [(_stock_log(errors=3), 1)])
    worker = RipWorker(
        backend, _params(tmp_path, read_speed_mode="auto_ladder", disc_track_total=1)
    )

    worker.start_rip()

    assert len(backend.rip_calls) <= MAX_ATTEMPTS  # bounded, never infinite
    assert worker.speed_attempts[-1].clean is False
    report = attempts_to_report(worker.speed_attempts)
    assert report["unresolved"] is True and report["escalated"] is True


def test_auto_fix_keeps_flag_when_rerip_yields_no_usable_log(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Safety path: an unstable track triggers an auto-fix re-rip, but if that
    re-rip produces no usable log (nothing to trust), the original is kept and the
    track stays honestly FLAGGED — no regression, no bogus swap."""
    from platterpus.read_speed_ladder import attempts_to_report

    rip_log = tmp_path / "Album" / "rip.log"
    rip_log.parent.mkdir(parents=True)
    rip_log.write_text(
        "cyanrip 0.9.3 (release)\n"
        "Disc tracks:    1\n"
        "Done; (no matches found, but hit repeat limit of 5)\n"
        "Track 1 ripped and encoded successfully!\n"
        "  EAC CRC32:     329DC760 (after 5 rips)\n"
        "Ripping errors: 0\n",  # cyanrip's whole-disc count stays 0 — the trap
        encoding="utf-8",
    )
    # No rip_side_effect → the re-rip writes no temp log, so auto-fix bails safely.
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="auto_ladder"))

    worker.start_rip()

    assert len(backend.rip_calls) == 2  # it TRIED the auto-fix re-rip…
    assert worker.retried_tracks == []  # …but nothing usable came back
    assert worker.unstable_tracks == [1]  # so track 1 stays flagged (no regression)
    # The pass had no HARD errors, so it's "clean" in the attempt sense; the
    # instability is carried by unstable_tracks, which drives `unresolved`.
    assert worker.speed_attempts[-1].clean is True
    report = attempts_to_report(worker.speed_attempts, worker.unstable_tracks)
    assert report["unresolved"] is True  # still flagged via the unstable track
    assert report["unstable_tracks"] == [1]


def test_auto_ladder_speed_locked_drive_escalates_z_never_sends_S(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Real-hardware safety fix: cyanrip ABORTS the rip if handed `-S` on a drive
    that reports its speed as "unchangeable" (the BDR-209D does). When a pass's
    log reveals that, the ladder must escalate via `-Z` ONLY and never send `-S`
    — otherwise a disc with read errors would turn every escalation into a crash.
    """
    # The drive can't slow down, and the pass has real unrecoverable errors, so
    # the ladder escalates. cyanrip exits 1 over them and writes a new log each
    # pass, as the real one does.
    backend = _per_pass_backend(
        tmp_path, [(_stock_log(errors=3, speed="default (unchangeable)"), 1)]
    )
    worker = RipWorker(
        backend, _params(tmp_path, read_speed_mode="auto_ladder", disc_track_total=1)
    )

    worker.start_rip()

    # It escalated (more than one pass) but NEVER handed cyanrip a slower speed.
    assert len(backend.rip_calls) >= 2
    assert all(call["read_speed"] == 0 for call in backend.rip_calls)
    # …and the escalation happened via -Z climbing instead (2, then 3).
    zs = [call["secure_rerip_matches"] for call in backend.rip_calls]
    assert zs == [0, 2, 3]


@pytest.mark.parametrize(
    ("speed", "locked"),
    [
        ("default (unchangeable)", True),
        # `.28`'s refused `-S` (the fork's round 37 lap 1 S8): the drive took no
        # speed, so asking again is futile.
        ("default (setting 8x failed)", True),
        # Answers we read as "not determined" lock too (TASKS R95, our round 36
        # lap 15 S5): upstream rc3's bare `default`, which a build that aborts on
        # a refused `-S` may print.
        ("default", True),
        ("default (disc image, 8x not applied)", True),
        # The controls: these are sent `-S`, so the rows above cannot pass because
        # the ladder never sends it. The second is what every build from `.28`
        # prints on a first pass, and those read on after a refusal. It locked the
        # ladder on every drive until 0.7.144 (R456, the fork's round 48 lap 3 S19).
        ("default (changeable)", False),
        ("default (drive not asked whether it can change speed)", False),
    ],
)
def test_the_speed_lock_engages_unless_a_speed_may_be_asked_for(
    qapp: QApplication, tmp_path: Path, speed: str, locked: bool
) -> None:
    backend = _per_pass_backend(tmp_path, [(_stock_log(errors=3, speed=speed), 1)])
    worker = RipWorker(
        backend, _params(tmp_path, read_speed_mode="auto_ladder", disc_track_total=1)
    )

    worker.start_rip()

    assert len(backend.rip_calls) >= 2, speed
    sent_speed = any(call["read_speed"] != 0 for call in backend.rip_calls)
    assert sent_speed is not locked, (speed, backend.rip_calls)


# --- The ladder steps down on a pass the DRIVE could not read cleanly --------
#
# cyanrip exits 1 whenever its drive error count is non-zero
# (`cyanrip@910dd99:src/cyanrip_main.c:3124`, `return (err_cnt || fatal_abort) ?
# 1 : 0;`; upstream `return !!err_cnt;` at `cyanrip@f8ebf48:src/cyanrip_main.c:
# 2128`). The ladder used to escalate only on `success and had_read_errors`, and
# `success` was exit 0, so the one case the ladder exists for ended it at full
# speed. The fork found it (round 30 lap 9 S27); our lap 8 S28 had said the
# opposite. And from `.20` the count includes paranoia's skips, with a suffix
# saying so, and a skip-only rip exits 0 (their S11-S13): that one stepped the
# whole disc down, against our rule that instability is handled per track.
#
# These start from a REAL filed log, the 2026-10-04 Full run on `.19` (18 tracks,
# 2,586 paranoia skips on track 18, `Ripping errors: 0`), rewritten line by line
# into each case by the shape the fork's source prints, and every rewrite is
# asserted to have landed. The fake writes a fresh log on every pass and sets the
# exit code cyanrip would give, because the real ripper does both; a fake that
# exits 0 over three read errors is the stand-in that hid this.

#: Both read from their byte-for-byte fixtures (the run folder moved to the
#: evidence branch, HR-2), and only when a test runs: a parametrize below used to
#: read one while the module was imported, so a missing file errored every test here.
_FILED_FULL_RUN = "docs/handshake/artifactsround30/round30oct04full.log"
_FILED_CANCELLED = "docs/handshake/artifactsround30/round30fullcancelme.log"


def _rewrite(text: str, old: str, new: str) -> str:
    """Replace ``old`` exactly once — a rewrite that misses is a test of nothing."""
    assert text.count(old) == 1, f"expected exactly one {old!r} in the filed log"
    return text.replace(old, new)


def _filed_full_run(
    *,
    track18: str = "read successfully!",
    ripping_errors: str = "0",
    encoder_errors: str = "none; 18 tracks encoded",
    speed_changeable: bool = False,
) -> str:
    """The real `.19` log, with track 18's outcome and the footer rewritten."""
    text = evidence(_FILED_FULL_RUN).read_text(encoding="utf-8")
    text = _rewrite(text, "Track 18 read successfully!\n", f"Track 18 {track18}\n")
    text = _rewrite(
        text, "\nRipping errors: 0\n", f"\nRipping errors: {ripping_errors}\n"
    )
    text = _rewrite(
        text,
        "\nEncoder errors: none; 18 tracks encoded\n",
        f"\nEncoder errors: {encoder_errors}\n",
    )
    if speed_changeable:
        text = _rewrite(
            text,
            "Speed:          default (unchangeable)\n",
            "Speed:          default (changeable)\n",
        )
    return text


#: The drives a request for a slower speed can meet (TASKS R456).
_OBEYS, _IGNORES, _REFUSES = "obeys", "ignores", "refuses"
#: Slows down to 8x and no further, whatever slower speed it is asked for.
_FLOOR_AT_8 = "goes no slower than 8x"


def _as_the_drive_read_it(text: str, call: dict[str, object], drive: str) -> str:
    """``text`` as cyanrip writes it for a pass that was sent this call's `-S`.

    A log says `Speed:          8x` where the request met no error and `default
    (setting 8x failed)` where it did (``cyanrip@178ed480:src/drive_caps.c:168-180``),
    and never what the drive then did. That is in each track's own `Extraction
    speed:`: at the speed asked for on a drive that obeys, unchanged on the others.
    """
    asked = call["read_speed"]
    if not asked:
        return text
    line = f"default (setting {asked}x failed)" if drive == _REFUSES else f"{asked}x"
    text = re.sub(r"(?m)^Speed:( +)\S.*$", rf"Speed:\g<1>{line}", text)
    if drive not in (_OBEYS, _FLOOR_AT_8):
        return text
    reached = float(str(asked)) if drive == _OBEYS else max(8.0, float(str(asked)))
    share = reached / 40.0  # against a first pass at the drive's own 40x
    return re.sub(
        r"(?m)^(    Extraction speed:  )(\d+\.\d)x$",
        lambda m: f"{m[1]}{float(m[2]) * share:.3f}x",
        text,
    )


def _per_pass_backend(
    tmp_path: Path, passes: list[tuple[str | None, int]], *, drive: str = _OBEYS
) -> _FakeBackend:
    """A ripper that writes pass N's log and exits with pass N's code.

    Each entry is ``(log text or None, exit code)``. ``None`` writes nothing,
    which is a pass that failed before cyanrip opened its log. The last entry
    repeats. Every written log carries its pass number in the finish line, as a
    real one carries its own timestamps, so no two passes write the same bytes.
    ``drive`` is what the drive does with a speed it is asked for.
    """
    album = tmp_path / "Album"
    album.mkdir(parents=True, exist_ok=True)
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))

    def side_effect(call: dict[str, object]) -> None:
        n = len(backend.rip_calls)
        text, code = passes[min(n, len(passes)) - 1]
        if text is not None:
            text = _as_the_drive_read_it(text, call, drive)
            anchor = "Ripping finished at 2026-10-04T15:06:22-04:00"
            stamped = (
                text.replace(anchor, f"{anchor} (pass {n})")
                if anchor in text
                else f"{text}Ripping finished at pass {n}\n"
            )
            (album / "rip.log").write_text(stamped, encoding="utf-8")
        backend.set_handle(_FakeHandle(lines=["ripping"], exit_code=code))

    backend.rip_side_effect = side_effect
    return backend


def test_a_pass_the_drive_failed_steps_the_speed_down_although_cyanrip_exits_1(
    qapp: QApplication, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """THE defect: a completed pass with drive read errors exits 1, and must step."""
    failed = _filed_full_run(
        track18="read with errors.", ripping_errors="3", speed_changeable=True
    )
    clean = _filed_full_run(speed_changeable=True)
    backend = _per_pass_backend(tmp_path, [(failed, 1), (clean, 0)])
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="auto_ladder"))
    sigs = _Signals()
    sigs.attach(worker)

    with caplog.at_level(logging.INFO, logger="platterpus.workers.rip_worker"):
        worker.start_rip()

    assert [call["read_speed"] for call in backend.rip_calls] == [0, 8]
    assert [a.clean for a in worker.speed_attempts] == [False, True]
    assert sigs.finished and sigs.finished[-1][0] is True
    # The step is said on screen AND in the app log, which a returned report
    # carries (the fork found no ladder step in any file our tree holds).
    assert any("[read-speed ladder]" in line for line in sigs.log_lines)
    stepped = [
        r.getMessage()
        for r in caplog.records
        if "[read-speed ladder]" in r.getMessage()
    ]
    assert len(stepped) == 1
    assert "the drive failed 3 read(s)" in stepped[0]


def test_on_the_rigs_drive_the_same_pass_steps_up_the_secure_reread(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The BDR-209D reports its speed unchangeable, so the step is `-Z`, not `-S`."""
    failed = _filed_full_run(track18="read with errors.", ripping_errors="3")
    clean = _filed_full_run()
    backend = _per_pass_backend(tmp_path, [(failed, 1), (clean, 0)])
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="auto_ladder"))

    worker.start_rip()

    assert [call["read_speed"] for call in backend.rip_calls] == [0, 0]
    assert [call["secure_rerip_matches"] for call in backend.rip_calls] == [0, 2]


def test_drive_errors_beside_20s_skip_suffix_still_step_the_disc_down(
    qapp: QApplication, tmp_path: Path
) -> None:
    """`.20`: N counts the drive's errors plus the skips, M of them; N - M is the drive's."""
    failed = _filed_full_run(
        track18="read with errors.",
        ripping_errors="2589 (including 2586 paranoia skips)",
        speed_changeable=True,
    )
    clean = _filed_full_run(speed_changeable=True)
    backend = _per_pass_backend(tmp_path, [(failed, 1), (clean, 0)])
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="auto_ladder"))

    worker.start_rip()

    assert [call["read_speed"] for call in backend.rip_calls] == [0, 8]


def test_a_skip_only_20_rip_does_not_step_the_whole_disc_down(
    qapp: QApplication, tmp_path: Path
) -> None:
    """`.20`'s skip-only rip exits 0 over a non-zero count; skips are per-track.

    Asserted against the same disc as `.19` wrote it: the ladder must decide the
    same way whichever build wrote the log, which is the policy of 4790a16a.
    """
    as_19 = _filed_full_run()
    as_20 = _filed_full_run(
        track18="read with errors.",
        ripping_errors="2586 (including 2586 paranoia skips)",
        speed_changeable=True,
    )
    decisions = []
    for name, text in (("19", as_19), ("20", as_20)):
        out = tmp_path / name
        backend = _per_pass_backend(out, [(text, 0)])
        worker = RipWorker(backend, _params(out, read_speed_mode="auto_ladder"))
        worker.start_rip()
        decisions.append(
            (
                [call["read_speed"] for call in backend.rip_calls],
                [a.clean for a in worker.speed_attempts],
            )
        )
    assert decisions[0] == ([0], [True])
    assert decisions[1] == decisions[0]


def test_a_pass_stopped_by_a_signal_does_not_step_the_disc_down(
    qapp: QApplication, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Exit 1 for a reason that is not a read: the real filed SIGTERM'd rip.

    Its footer reads `Rip completed:  no (interrupted by SIGTERM, 0 of 14 tracks)`
    beside `Ripping errors: 1` (the interrupted track). Nothing here cancelled it,
    so only the log can say the pass did not finish.
    """
    text = evidence(_FILED_CANCELLED).read_text(encoding="utf-8")
    assert "Rip completed:  no (interrupted by SIGTERM" in text
    assert "\nRipping errors: 1\n" in text
    backend = _per_pass_backend(tmp_path, [(text, 1)])
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="auto_ladder"))

    with caplog.at_level(logging.INFO, logger="platterpus.workers.rip_worker"):
        worker.start_rip()

    assert len(backend.rip_calls) == 1
    assert [a.clean for a in worker.speed_attempts] == [False]
    # And the app log says why a pass with an error count did not step.
    assert any(
        "no step after pass 1: the pass did not finish" in r.getMessage()
        and "interrupted by SIGTERM" in r.getMessage()
        for r in caplog.records
    )


def test_a_pass_with_an_encoder_failure_does_not_step_the_disc_down(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Slowing the drive cannot mend an encoder, even beside real read errors."""
    text = _filed_full_run(
        track18="read with errors.",
        ripping_errors="4",
        encoder_errors="1 track failed (3); 17 tracks encoded",
        speed_changeable=True,
    )
    backend = _per_pass_backend(tmp_path, [(text, 1)])
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="auto_ladder"))

    worker.start_rip()

    assert len(backend.rip_calls) == 1


def test_a_pass_killed_from_outside_does_not_step_the_disc_down(
    qapp: QApplication, tmp_path: Path
) -> None:
    """cyanrip's own exits are 0 and 1; 137 is a kill, whatever the log on disk says."""
    text = _filed_full_run(
        track18="read with errors.", ripping_errors="3", speed_changeable=True
    )
    backend = _per_pass_backend(tmp_path, [(text, 137)])
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="auto_ladder"))

    worker.start_rip()

    assert len(backend.rip_calls) == 1


def test_a_pass_that_wrote_no_log_of_its_own_does_not_step_again(
    qapp: QApplication, tmp_path: Path
) -> None:
    """New state the fix creates: a stale log must not keep the ladder stepping.

    Exit 1 never escalated before, so a pass that failed before cyanrip opened
    its log could not be judged by the previous pass's log. Now it could.
    """
    text = _filed_full_run(
        track18="read with errors.", ripping_errors="3", speed_changeable=True
    )
    backend = _per_pass_backend(tmp_path, [(text, 1), (None, 1)])
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="auto_ladder"))

    worker.start_rip()

    # Pass 1 stepped down; pass 2 wrote nothing, so the ladder stops there.
    assert [call["read_speed"] for call in backend.rip_calls] == [0, 8]


def test_a_disc_the_drive_never_reads_cleanly_stops_at_the_ladder_floor(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Every pass fails the same way: down the rungs, then `-Z`, then FLAGGED."""
    from platterpus.read_speed_ladder import MAX_ATTEMPTS, attempts_to_report

    text = _filed_full_run(
        track18="read with errors.", ripping_errors="3", speed_changeable=True
    )
    backend = _per_pass_backend(tmp_path, [(text, 1)])
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="auto_ladder"))

    worker.start_rip()

    sent = [
        (call["read_speed"], call["secure_rerip_matches"]) for call in backend.rip_calls
    ]
    assert sent == [(0, 0), (8, 0), (4, 0), (2, 0), (2, 2), (2, 3)]
    assert len(sent) <= MAX_ATTEMPTS
    report = attempts_to_report(worker.speed_attempts)
    assert report is not None
    assert report["unresolved"] is True and report["escalated"] is True
    # What each pass did, read off its tracks and not off what it was asked for.
    assert [row["slowed_down"] for row in report["attempts"][:4]] == [
        None,
        True,
        True,
        True,
    ]
    assert report["speed_lock_reason"] is None


#: `.28` and later, on a pass that was sent no speed (TASKS R456).
_NOT_ASKED = "default (drive not asked whether it can change speed)"


def _damaged_disc_on_dot28(first_line: str = _NOT_ASKED) -> str:
    """The filed full run with a track the drive failed, under `.28`'s speed line."""
    text = _filed_full_run(track18="read with errors.", ripping_errors="3")
    return _rewrite(
        text,
        "Speed:          default (unchangeable)\n",
        f"Speed:          {first_line}\n",
    )


@pytest.mark.parametrize(
    ("drive", "sent", "reason"),
    [
        # EAC's *Allow speed reduction*: 8x, 4x, 2x, then re-read until it agrees.
        (_OBEYS, [(0, 0), (8, 0), (4, 0), (2, 0), (2, 2), (2, 3)], None),
        # The owner's BDR-209D: one pass shows it took no notice, and the two more
        # it would have cost are not read. No speed is sent again.
        (
            _IGNORES,
            [(0, 0), (8, 0), (0, 2), (0, 3)],
            "asked for 8×, and the drive read no slower (1.2× before, 1.2× now)",
        ),
        (_REFUSES, [(0, 0), (8, 0), (0, 2), (0, 3)], "drive refused 8×"),
        # The harder reads keep the slowest speed that worked (TASKS R480); they were
        # made at full speed, on the disc that needed it slower.
        (
            _FLOOR_AT_8,
            [(0, 0), (8, 0), (4, 0), (8, 2), (8, 3)],
            "asked for 4×, and the drive read no slower",
        ),
    ],
)
def test_a_disc_with_read_errors_is_read_slower_on_a_drive_that_obeys(
    qapp: QApplication,
    tmp_path: Path,
    drive: str,
    sent: list[tuple[int, int]],
    reason: str | None,
) -> None:
    """THE defect (the fork's round 48 lap 3 S19): from `.28` no slower pass ran."""
    from platterpus.read_speed_ladder import attempts_to_report

    backend = _per_pass_backend(tmp_path, [(_damaged_disc_on_dot28(), 1)], drive=drive)
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="auto_ladder"))
    lines: list[str] = []
    worker.log_line.connect(lines.append)

    worker.start_rip()

    assert [
        (call["read_speed"], call["secure_rerip_matches"]) for call in backend.rip_calls
    ] == sent
    report = attempts_to_report(worker.speed_attempts)
    assert report is not None
    if drive == _FLOOR_AT_8:
        assert str(report["speed_lock_reason"]).startswith(str(reason))
    else:
        assert report["speed_lock_reason"] == reason
    assert report["attempts"][1]["slowed_down"] is (drive in (_OBEYS, _FLOOR_AT_8))
    # The person is told why nothing got slower, in the rip's own log pane.
    said = [line for line in lines if "[read-speed ladder]" in line]
    assert len(said) == len(sent) - 1, said
    if reason is not None:
        assert reason in said[1 if drive != _FLOOR_AT_8 else 2], said


def _ladder(
    tmp_path: Path, drive: str, known: bool | None, **params: object
) -> tuple[list[tuple[int, int]], RipWorker, list[str]]:
    """A damaged disc on ``drive``, with ``known`` from drive setup: what was sent."""
    backend = _per_pass_backend(tmp_path, [(_damaged_disc_on_dot28(), 1)], drive=drive)
    settings: dict[str, object] = {"read_speed_mode": "auto_ladder", **params}
    worker = RipWorker(backend, _params(tmp_path, drive_obeys_speed=known, **settings))
    lines: list[str] = []
    worker.log_line.connect(lines.append)
    worker.start_rip()
    sent = [(c["read_speed"], c["secure_rerip_matches"]) for c in backend.rip_calls]
    return sent, worker, lines  # type: ignore[return-value]  # the fake's calls are ints


def test_a_drive_known_to_ignore_a_speed_is_not_asked_for_one(
    qapp: QApplication, tmp_path: Path
) -> None:
    """TASKS R457: the whole-disc pass that used to find it out is not read."""
    from platterpus.read_speed_ladder import attempts_to_report

    sent, worker, lines = _ladder(tmp_path, _IGNORES, False)
    assert sent == [(0, 0), (0, 2), (0, 3)], "one pass fewer than not knowing"
    report = attempts_to_report(worker.speed_attempts)
    assert report is not None
    why = "drive setup found that this drive reads no slower when asked"
    assert report["speed_lock_reason"] == why
    said = " ".join(lines)
    assert f"{why} — re-reading until" in said
    # And the plan said so before the disc was read.
    plan = next(line for line in lines if "Read speed (-S)" in line)
    assert "no later pass sends one either" in plan


def test_a_drive_known_to_obey_is_asked_on_a_disc_it_already_reads_slowly(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The limit R480 kept: this disc is read at 1.2x whatever is asked for, so no
    pass can show that the drive obeys. Setup showed it, on another disc."""
    sent, worker, lines = _ladder(tmp_path, _IGNORES, True)
    assert sent == [(0, 0), (8, 0), (4, 0), (2, 0), (2, 2), (2, 3)]
    assert all(not a.speed_lock for a in worker.speed_attempts)
    assert any("reads slower when asked" in ln for ln in lines if "(-S)" in ln)


def test_a_drive_nothing_is_known_about_is_found_out_as_before(
    qapp: QApplication, tmp_path: Path
) -> None:
    sent, _worker, lines = _ladder(tmp_path, _IGNORES, None)
    assert sent == [(0, 0), (8, 0), (0, 2), (0, 3)]
    assert not any("rive setup found" in line for line in lines)


def test_a_drive_that_refuses_is_believed_over_what_setup_found(
    qapp: QApplication, tmp_path: Path
) -> None:
    sent, _worker, _lines = _ladder(tmp_path, _REFUSES, True)
    assert sent == [(0, 0), (8, 0), (0, 2), (0, 3)]


def test_a_fixed_speed_is_the_persons_choice_and_is_still_sent(
    qapp: QApplication, tmp_path: Path
) -> None:
    """What setup found decides the slower passes, not a speed set in Settings."""
    sent, _worker, _lines = _ladder(
        tmp_path, _IGNORES, False, read_speed_mode="fixed", read_speed=8
    )
    assert [speed for speed, _z in sent] == [8]


# --- The securing pass after a pass the drive could not read cleanly ---------
#
# Ruling C1 (PLANNING.md KDD-41): the securing pass, which re-reads the tracks
# AccurateRip did not confirm, was keyed on exit 0, and cyanrip exits 1 whenever
# the drive failed a read. So in fixed mode, or after a ladder that ended on such
# a pass, those tracks were never re-read. It now runs after an exit-1 pass whose
# log shows it FINISHED (`securing_pass.why_no_securing_pass`); every case below
# that does not finish must still refuse. The filed `.19` full run is the subject:
# tracks 12-15, 17 and 18 did not match AccurateRip on that disc.

#: The tracks the filed full run's AccurateRip lines leave unconfirmed.
_FULL_RUN_UNCONFIRMED: tuple[int, ...] = (12, 13, 14, 15, 17, 18)


def _album_then_securing_backend(
    tmp_path: Path,
    album_passes: list[tuple[str | None, int]],
    *,
    securing_exit: int = 0,
    securing_lines: tuple[str, ...] = ("ripping",),
    on_album_pass: object = None,
) -> _FakeBackend:
    """Album passes as `_per_pass_backend` writes them, then a securing pass.

    The securing pass is the call into a folder other than the album's (the
    worker's temp dir). It writes nothing, so nothing is swapped, and exits
    ``securing_exit``: these tests are about WHETHER it runs and what is
    recorded about it, not about what it keeps. ``on_album_pass`` is called with
    the album pass's number before it returns, for a test that cancels there.
    """
    album = tmp_path / "Album"
    album.mkdir(parents=True, exist_ok=True)
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    album_calls: list[int] = []

    def side_effect(call: dict[str, object]) -> None:
        if call["output_dir"] != tmp_path:
            backend.set_handle(
                _FakeHandle(lines=list(securing_lines), exit_code=securing_exit)
            )
            return
        album_calls.append(1)
        n = len(album_calls)
        text, code = album_passes[min(n, len(album_passes)) - 1]
        if text is not None:
            text = _as_the_drive_read_it(text, call, _OBEYS)
            # Each pass's own bytes, as `_per_pass_backend` stamps them.
            anchor = "Ripping finished at 2026-10-04T15:06:22-04:00"
            stamped = (
                text.replace(anchor, f"{anchor} (pass {n})")
                if anchor in text
                else f"{text}Ripping finished at pass {n}\n"
            )
            (album / "rip.log").write_text(stamped, encoding="utf-8")
        backend.set_handle(_FakeHandle(lines=["ripping"], exit_code=code))
        if callable(on_album_pass):
            on_album_pass(n)

    backend.rip_side_effect = side_effect
    return backend


def _securing_calls(backend: _FakeBackend, tmp_path: Path) -> list[dict[str, object]]:
    return [call for call in backend.rip_calls if call["output_dir"] != tmp_path]


def _dynamic(tmp_path: Path, **overrides: object) -> RipParameters:
    """Fixed mode, dynamic secure re-rip at -Z 2: the securing pass's own trigger."""
    settings: dict[str, object] = {
        "secure_rerip_matches": 2,
        "secure_rerip_dynamic": True,
        "disc_track_total": 18,
    }
    settings.update(overrides)
    return _params(tmp_path, **settings)


def _drive_failed_full_run() -> str:
    """The filed full run with track 18 read with errors: a FINISHED exit-1 pass."""
    return _filed_full_run(track18="read with errors.", ripping_errors="3")


def test_a_finished_pass_the_drive_could_not_read_cleanly_is_secured(
    qapp: QApplication, tmp_path: Path
) -> None:
    """THE ruling: exit 1 over a finished pass now gets its securing pass.

    And the two passes' exit codes are kept apart: the album pass's stays the
    rip's (`success` is still False, the window's "failed" unchanged), and the
    securing pass's has its own field.
    """
    backend = _album_then_securing_backend(
        tmp_path, [(_drive_failed_full_run(), 1)], securing_exit=0
    )
    worker = RipWorker(backend, _dynamic(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    securing = _securing_calls(backend, tmp_path)
    assert len(securing) == 1, backend.rip_calls
    assert securing[0]["only_tracks"] == _FULL_RUN_UNCONFIRMED
    assert securing[0]["secure_rerip_matches"] == 2
    # One field per pass: the album's 1, the securing pass's 0.
    assert worker.ripper_exit_code == 1
    assert worker.securing_pass_started is True
    assert worker.securing_pass_exit_code == 0
    # The album pass's verdict is unchanged by the securing pass (S13 is open).
    assert sigs.finished == [(False, str(tmp_path / "Album" / "rip.log"))]
    report = worker.secure_rerip_report
    assert report is not None
    assert report["engaged"] is True and report["skipped_reason"] is None


def test_a_ladder_that_ends_on_a_pass_the_drive_could_not_read_is_secured(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The other half of the row: every rung exits 1, the ladder exhausts, and the
    tracks AccurateRip did not confirm are then re-read on their own."""
    failed = _filed_full_run(
        track18="read with errors.", ripping_errors="3", speed_changeable=True
    )
    backend = _album_then_securing_backend(tmp_path, [(failed, 1)])
    worker = RipWorker(backend, _dynamic(tmp_path, read_speed_mode="auto_ladder"))

    worker.start_rip()

    album = [c for c in backend.rip_calls if c["output_dir"] == tmp_path]
    securing = _securing_calls(backend, tmp_path)
    # Floor: the ladder really ran to its end — every rung, then the user's -Z 2,
    # which is the ceiling a dynamic rip's ladder may not pass.
    sent = [(c["read_speed"], c["secure_rerip_matches"]) for c in album]
    assert sent == [(0, 0), (8, 0), (4, 0), (2, 0), (2, 2)]
    assert [c["only_tracks"] for c in securing] == [_FULL_RUN_UNCONFIRMED]
    assert backend.rip_calls[-1] is securing[0]  # after the ladder, never during
    assert worker.ripper_exit_code == 1


@pytest.mark.parametrize(
    ("case", "passes", "reason"),
    [
        # The filed SIGTERM'd rip: exit 1, footer `no (interrupted by SIGTERM …)`.
        (
            "interrupted",
            lambda: [(evidence(_FILED_CANCELLED).read_text(encoding="utf-8"), 1)],
            "interrupted by SIGTERM",
        ),
        # A signal or crash exit, whatever the log on disk says.
        ("killed", lambda: [(_drive_failed_full_run(), 137)], "cyanrip exited 137"),
        # An exit-1 pass whose own footer says it did not finish.
        (
            "unfinished",
            lambda: [
                (
                    _rewrite(
                        _drive_failed_full_run(),
                        "Rip completed:  yes (18 of 18 tracks)",
                        "Rip completed:  no (aborted, 17 of 18 tracks)",
                    ),
                    1,
                )
            ],
            "did not complete (aborted)",
        ),
    ],
)
def test_an_album_pass_that_did_not_finish_is_not_secured(
    qapp: QApplication,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    case: str,
    passes: Callable[[], list[tuple[str | None, int]]],
    reason: str,
) -> None:
    """Exit 1 covers an interrupted or aborted run too, so the log decides.

    Each case's passes are BUILT here, not when the module is imported: they read
    a filed log, and a read at import time takes every test in the file down with
    it when that one file is missing."""
    backend = _album_then_securing_backend(tmp_path, passes())
    worker = RipWorker(backend, _dynamic(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    with caplog.at_level(logging.INFO, logger="platterpus.workers.rip_worker"):
        worker.start_rip()

    assert len(backend.rip_calls) == 1, case  # the album pass, and nothing after it
    assert _securing_calls(backend, tmp_path) == [], case
    assert worker.securing_pass_started is False
    assert worker.securing_pass_exit_code is None
    report = worker.secure_rerip_report
    assert report is not None and report["skipped_reason"] == "album_pass_unfinished"
    # The refusal is said in both logs, naming the condition that refused.
    said = [
        r.getMessage()
        for r in caplog.records
        if "securing pass not run" in r.getMessage()
    ]
    assert len(said) == 1 and reason in said[0], (case, said)
    assert any(line.startswith("[secure re-rip] not run: ") for line in sigs.log_lines)


def test_a_cancel_during_a_ladder_retry_is_not_secured(
    qapp: QApplication, tmp_path: Path
) -> None:
    """A cancel lands on pass 2 of the ladder. The loop leaves before reading
    pass 2's log, so the log in hand is pass 1's, which finished and has tracks
    AccurateRip did not confirm. Only the gate's "Platterpus stopped this pass"
    stands between that stale log and a securing pass the user cancelled.

    A cancel on pass 1 would not test the gate: no log has been read yet, so
    there would be nothing to secure whatever the gate said.
    """
    failed = _filed_full_run(
        track18="read with errors.", ripping_errors="3", speed_changeable=True
    )
    worker_box: list[RipWorker] = []

    def cancel_on_pass_2(n: int) -> None:
        if n == 2:
            worker_box[0].cancel()

    backend = _album_then_securing_backend(
        tmp_path, [(failed, 1)], on_album_pass=cancel_on_pass_2
    )
    worker = RipWorker(backend, _dynamic(tmp_path, read_speed_mode="auto_ladder"))
    worker_box.append(worker)

    worker.start_rip()

    album = [c for c in backend.rip_calls if c["output_dir"] == tmp_path]
    assert len(album) == 2  # floor: pass 1 finished and stepped; pass 2 was cancelled
    assert _securing_calls(backend, tmp_path) == []
    assert worker.securing_pass_started is False
    report = worker.secure_rerip_report
    assert report is not None and report["skipped_reason"] == "album_pass_unfinished"


def test_a_ladder_pass_that_wrote_no_log_of_its_own_is_not_secured(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The stale-log case: pass 2 failed before cyanrip opened its log, so the log
    on disk is pass 1's and says nothing about how pass 2 ended."""
    failed = _filed_full_run(
        track18="read with errors.", ripping_errors="3", speed_changeable=True
    )
    backend = _album_then_securing_backend(tmp_path, [(failed, 1), (None, 1)])
    worker = RipWorker(backend, _dynamic(tmp_path, read_speed_mode="auto_ladder"))

    worker.start_rip()

    album = [c for c in backend.rip_calls if c["output_dir"] == tmp_path]
    assert len(album) == 2  # floor: pass 2 really ran and wrote nothing
    assert _securing_calls(backend, tmp_path) == []


def test_the_securing_pass_does_not_overwrite_the_album_pass_exit_code(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The latent half, from before C1: an exit-0 album pass, a securing pass that
    exits 1 (its re-read hit drive errors). The album's 0 stayed the rip's status
    while `ripper_exit_code` became 1, and the report warned that a successful rip
    had exited 1. Each code now has its own field, and the report has no such
    warning."""
    from platterpus.rip_report import build_outcome, build_report

    backend = _album_then_securing_backend(
        tmp_path, [(_filed_full_run(), 0)], securing_exit=1
    )
    worker = RipWorker(backend, _dynamic(tmp_path))

    worker.start_rip()

    assert len(_securing_calls(backend, tmp_path)) == 1  # floor: it ran
    assert (worker.ripper_exit_code, worker.securing_pass_exit_code) == (0, 1)
    outcome = build_outcome(
        status="success",
        ripper_exit_code=worker.ripper_exit_code,
        securing_pass_started=worker.securing_pass_started,
        securing_pass_exit_code=worker.securing_pass_exit_code,
    )
    assert outcome["ripper_exit_code"] == 0
    assert outcome["securing_pass_started"] is True
    assert outcome["securing_pass_exit_code"] == 1
    from platterpus.parsers.cyanrip_log import parse_cyanrip_log

    report = build_report(parse_cyanrip_log(_filed_full_run()), outcome=outcome)
    codes = {issue["code"] for issue in report["issues"]}
    assert "ripper_nonzero_exit_on_success" not in codes


def test_the_failure_hint_stays_the_album_passs_after_a_securing_pass(
    qapp: QApplication, tmp_path: Path
) -> None:
    """New state C1 creates: a FAILED album pass followed by a securing pass. The
    hint is shown as why the rip failed, so the securing pass's give-up line must
    not join it; it is said in the live log instead, labelled."""
    backend = _album_then_securing_backend(
        tmp_path,
        [(_drive_failed_full_run(), 1)],
        securing_exit=1,
        securing_lines=("ripping", "giving up on track 18"),
    )
    worker = RipWorker(backend, _dynamic(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    assert len(_securing_calls(backend, tmp_path)) == 1  # floor: it ran
    assert worker.failure_hint == ""
    assert any(
        line.startswith("[auto-fix] the securing pass said: Track 18 couldn't be read")
        for line in sigs.log_lines
    ), sigs.log_lines


def test_an_error_the_securing_pass_hits_says_it_was_the_securing_pass(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The window keeps the last error as the reason a failed rip failed."""
    backend = _album_then_securing_backend(tmp_path, [(_drive_failed_full_run(), 1)])
    album_effect = backend.rip_side_effect

    def side_effect(call: dict[str, object]) -> None:
        if call["output_dir"] != tmp_path:
            raise RipError("the drive is busy")
        album_effect(call)  # type: ignore[misc]  # the helper's own side effect

    backend.rip_side_effect = side_effect
    worker = RipWorker(backend, _dynamic(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    assert sigs.errors == ["the securing pass: the drive is busy"]
    assert worker.securing_pass_started is False  # it never spawned


# --- The recovery re-read's own -Z stays inside the user's -r ---------------
#
# cyanrip's secure re-read converges only when N+1 whole-track reads are
# identical, and stops after -r of them (`cyanrip@faec4a8:src/cyanrip_main.c:
# 997-1012`). So a -Z N with -r <= N can never converge. The user's own -Z is
# refused at the settings boundary when that happens; the ladder's FALLBACK -Z
# (used when they left secure re-read Off) is ours, and was not capped: at
# Max retries 3 it sent `-Z 3 -r 3`, reading every track three times and
# verifying none. Found 2026-09-28 from the Full run's `-r 3` (section B).


def _stock_log(*, errors: int, speed: str = "default (changeable)") -> str:
    """A one-track log in stock cyanrip 0.9.3's shape, which has no footer."""
    status = (
        "ripped and encoded with errors."
        if errors
        else "ripped and encoded successfully!"
    )
    return (
        "cyanrip 0.9.3 (release)\n"
        f"Speed:          {speed}\n"
        "Disc tracks:    1\n"
        f"Track 1 {status}\n"
        "  EAC CRC32:     329DC760\n"
        "  File(s):\n"
        "    Artist/Album/01 - One.flac\n"
        f"Ripping errors: {errors}\n"
    )


@pytest.mark.parametrize(
    ("max_retries", "expected_z"),
    [
        # The shipped default: -r 5 lets -Z 2 and -Z 3 both converge.
        (5, [0, 2, 3]),
        # -r 3 allows three reads: -Z 2 (three identical) can converge, -Z 3
        # cannot, so the ladder stops at 2 instead of sending a doomed pass.
        (3, [0, 2]),
        # -r 2 allows two reads, so no -Z the ladder uses (its floor is 2) can
        # converge. It stops after the first pass rather than re-reading for
        # nothing.
        (2, [0]),
        # 0 sends no -r at all, so cyanrip's own default of 10 applies — the cap
        # is the ladder's own bound, not a limit the user never set.
        (0, [0, 2, 3]),
    ],
)
def test_the_ladders_fallback_z_never_outruns_the_retry_ceiling(
    qapp: QApplication, tmp_path: Path, max_retries: int, expected_z: list[int]
) -> None:
    from platterpus.cyanrip_cli import retries_flag_value, secure_reread_problem

    backend = _per_pass_backend(
        tmp_path, [(_stock_log(errors=3, speed="default (unchangeable)"), 1)]
    )
    worker = RipWorker(
        backend,
        _params(
            tmp_path,
            read_speed_mode="auto_ladder",
            max_retries=max_retries,
            disc_track_total=1,
        ),
    )

    worker.start_rip()

    zs = [call["secure_rerip_matches"] for call in backend.rip_calls]
    assert zs == expected_z
    # The property, not just the numbers: every pass sent could converge under
    # the -r it was sent with, judged by the same predicate the argv chokepoint
    # uses. Floor: at least one pass was checked.
    assert backend.rip_calls
    for call in backend.rip_calls:
        sent_z, sent_r = call["secure_rerip_matches"], call["max_retries"]
        assert isinstance(sent_z, int) and isinstance(sent_r, int)
        assert sent_r == max_retries
        problem = secure_reread_problem(
            repeat_rips=sent_z, retries=retries_flag_value(sent_r)
        )
        assert problem == "", problem


@pytest.mark.parametrize(
    ("max_retries", "expected_rerip_z"),
    [(5, [3]), (3, [2]), (1, [])],
)
def test_the_instability_auto_fix_z_stays_inside_the_retry_ceiling(
    qapp: QApplication,
    tmp_path: Path,
    max_retries: int,
    expected_rerip_z: list[int],
) -> None:
    """The auto-fix of a track that never converged uses the same capped -Z.

    `-r 1` allows one read, so no secure re-read can converge and no auto-fix
    pass is spawned at all — nothing attempted rather than something doomed.
    """
    rip_log = tmp_path / "Album" / "rip.log"
    rip_log.parent.mkdir(parents=True)
    rip_log.write_text(
        "cyanrip 0.9.3 (release)\n"
        "Disc tracks:    1\n"
        "Done; (no matches found, but hit repeat limit of 5)\n"
        "Track 1 ripped and encoded successfully!\n"
        "  EAC CRC32:     329DC760 (after 5 rips)\n"
        "Ripping errors: 0\n",
        encoding="utf-8",
    )
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", max_retries=max_retries),
    )

    worker.start_rip()

    # Pass 1 is the album pass with no -Z; everything after it is the auto-fix.
    assert backend.rip_calls, "floor: the album pass itself never ran"
    assert backend.rip_calls[0]["secure_rerip_matches"] == 0
    rerip_z = [call["secure_rerip_matches"] for call in backend.rip_calls[1:]]
    assert rerip_z == expected_rerip_z


# --- Per-track auto-fix (re-rip the unstable track alone, keep it if it converges)

_PASS1_UNSTABLE = (
    "cyanrip 0.9.3 (release)\n"
    "Disc tracks:    3\n"
    "Done; (2 out of 2 matches for current checksum AAAA1111)\n"
    "Track 1 ripped and encoded successfully!\n"
    "  EAC CRC32:     11111111\n"
    "  File(s):\n"
    "    Artist/Album/01 - A.flac\n"
    "Done; (no matches found, but hit repeat limit of 5)\n"  # track 3 unstable
    "Track 3 ripped and encoded successfully!\n"
    "  EAC CRC32:     33333333 (after 5 rips)\n"
    "  File(s):\n"
    "    Artist/Album/03 - C.flac\n"
    "Ripping errors: 0\n"  # whole-disc count stays 0 — instability, not errors
)


def _fake_rip_writer(pass1_log: str, rerip_log: str, rerip_makes_flac: bool):
    """Return a rip_side_effect that writes a whole-disc log on the full rip and a
    (temp) re-rip log — plus, optionally, track 3's re-ripped FLAC — on the -l pass."""

    def _write(call: dict) -> None:
        out = call["output_dir"]
        rel = out / "Artist" / "Album"
        rel.mkdir(parents=True, exist_ok=True)
        if call["only_tracks"]:
            (rel / "rerip.log").write_text(rerip_log, encoding="utf-8")
            if rerip_makes_flac:
                (rel / "03 - C.flac").write_bytes(b"FIXED-FLAC-BYTES")
        else:
            (rel / "rip.log").write_text(pass1_log, encoding="utf-8")

    return _write


def test_auto_fix_swaps_in_reripped_track_when_it_converges(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The auto-fix (user's call): an unstable track is re-ripped ALONE with a
    harder -Z; when the re-read now converges, its FLAC replaces the original and
    the track drops off the unstable list."""
    rerip_ok = (
        "cyanrip 0.9.3 (release)\n"
        "Disc tracks:    3\n"
        "Done; (2 out of 2 matches for current checksum BBBB2222)\n"  # now converges
        "Track 3 ripped and encoded successfully!\n"
        "  EAC CRC32:     99999999\n"
        "  File(s):\n"
        "    Artist/Album/03 - C.flac\n"
        "Ripping errors: 0\n"
    )
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    backend.rip_side_effect = _fake_rip_writer(_PASS1_UNSTABLE, rerip_ok, True)
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )

    worker.start_rip()

    # Two rips: the whole disc, then a -l re-rip of only the unstable track 3.
    assert len(backend.rip_calls) == 2
    assert backend.rip_calls[1]["only_tracks"] == (3,)
    assert backend.rip_calls[1]["read_speed"] == 0  # never -S
    # The re-rip uses the user's configured -Z (their number is the ceiling).
    assert backend.rip_calls[1]["secure_rerip_matches"] == 2
    # `.31`'s rule is asked for on every -Z pass (round 39; the fork's lap 3 S15):
    # this album pass reads with -Z 2 (uniform mode), so it asks too, as the
    # securing pass does. The backend's gate decides the build.
    assert backend.rip_calls[1]["reread_until_accuraterip"] == 2
    assert backend.rip_calls[0]["secure_rerip_matches"] == 2
    assert backend.rip_calls[0]["reread_until_accuraterip"] == 2
    # Track 3 was fixed → no longer unstable, recorded as replaced.
    assert worker.unstable_tracks == []
    assert worker.retried_tracks == [
        {
            "track": 3,
            "trigger": "instability",
            "reripped_z": 2,
            "converged": True,
            "replaced": True,
            "replaced_because": "converged",
        }
    ]
    # The improved FLAC was copied into the album folder.
    swapped = tmp_path / "Artist" / "Album" / "03 - C.flac"
    assert swapped.read_bytes() == b"FIXED-FLAC-BYTES"


class _ArgvHandle(_FakeHandle):
    """`_FakeHandle` plus the argv a real `RipHandle` reads off `Popen.args`."""

    argv: tuple[str, ...] = ()


def test_the_album_passs_record_stays_put_and_the_securing_passs_is_kept_beside_it(
    qapp: QApplication, tmp_path: Path
) -> None:
    """TASKS R9: both records end up in the rips root, and neither in the album.

    The album pass writes its record in the rips root, and the worker names it
    for the report bundle without moving it: a rip leaves only its .log, .cue and
    .platterpus.json in the album folder (the maintainer, 2026-09-27). The
    securing pass runs in a temp folder deleted when it ends, and until
    2026-10-14 its record was deleted with it, unsaid (two of the 2026-10-13 Full
    run's eleven invocations). It is now copied into the rips root under a name
    that says which pass wrote it, before the folder goes, and named too.

    The stand-in writes each record where cyanrip would: a relative name in the
    folder the pass ran in, which for the securing pass is the temp folder.
    """
    handle = _ArgvHandle(lines=["ripping"], exit_code=0)
    backend = _FakeBackend(handle=handle)
    write_logs = _fake_rip_writer(_PASS1_UNSTABLE, _rerip_ok_log(), True)
    names: list[str] = []
    temp_folders: list[Path] = []

    def rip_side_effect(call: dict) -> None:
        write_logs(call)
        # Like cyanrip: a relative name, written in the directory the pass ran in.
        name = f"cyanrip-diagnostics-2026092700000{len(names)}Z.json"
        names.append(name)
        handle.argv = ("cyanrip", "-N", "--diagnostics", name)
        (call["output_dir"] / name).write_text(f'{{"pass": {len(names)}}}\n')
        if call["only_tracks"]:
            temp_folders.append(call["output_dir"])

    backend.rip_side_effect = rip_side_effect
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )
    lines: list[str] = []
    worker.log_line.connect(lines.append)
    worker.start_rip()

    assert len(backend.rip_calls) == 2 and backend.rip_calls[1]["only_tracks"]
    kept = tmp_path / "cyanrip-diagnostics-20260927000001Z-securingpass.json"
    assert worker.diagnostics_records == (tmp_path / names[0], kept)
    assert (tmp_path / names[0]).read_text() == '{"pass": 1}\n', "it was moved"
    assert kept.read_text() == '{"pass": 2}\n', "the copy is not the pass's record"
    assert temp_folders and not temp_folders[0].exists(), "the temp folder stayed"
    fate = worker.securing_pass_record
    assert (fate.state, fate.path) == (record_fate.STATE_KEPT, kept)
    assert any(kept.name in line for line in lines), lines
    album = tmp_path / "Artist" / "Album"
    assert not list(album.glob("cyanrip-diagnostics-*.json")), (
        "a diagnostics record is in the album folder"
    )


def test_a_chase_reads_record_leaves_its_temp_folder_for_the_rips_root(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The fork's round 39 lap 1 S10: every rip's record in the bundle. A chase
    read (TASKS R7) runs in a temporary folder the chase deletes, so its record,
    the one with the wrong or right read's `block_crcs` G4 compares, went with
    it. `_read_once_for_chase` now copies it into the rips root, named for the
    track, and names it for the rip's bundle."""
    handle = _ArgvHandle(lines=["ripping"], exit_code=0)
    backend = _FakeBackend(handle=handle)
    folder = tmp_path / "chase-attempt"
    folder.mkdir()

    def rip_side_effect(call: dict) -> None:
        # Like cyanrip: a relative name, written in the directory the read ran in.
        handle.argv = (
            "cyanrip",
            "-l",
            "3",
            "--diagnostics",
            "cyanrip-diagnostics-X.json",
        )
        (call["output_dir"] / "cyanrip-diagnostics-X.json").write_text('{"read": 1}\n')

    backend.rip_side_effect = rip_side_effect
    worker = RipWorker(backend, _params(tmp_path / "rips"))
    (tmp_path / "rips").mkdir()
    worker._read_once_for_chase(3, folder)

    kept = tmp_path / "rips" / "cyanrip-diagnostics-X-chase-t03.json"
    assert kept.read_text() == '{"read": 1}\n'
    assert kept in worker.diagnostics_records
    # A second read of the same track never overwrites the first's record.
    worker._read_once_for_chase(3, folder)
    assert (tmp_path / "rips" / "cyanrip-diagnostics-X-chase-t03-2.json").is_file()
    # A read whose argv named no record keeps nothing and says nothing is lost.
    backend.rip_side_effect = lambda call: setattr(handle, "argv", ("cyanrip",))
    before = list(worker.diagnostics_records)
    worker._read_once_for_chase(3, folder)
    assert list(worker.diagnostics_records) == before


def test_a_securing_pass_that_wrote_no_record_is_named_missing_with_why(
    qapp: QApplication, tmp_path: Path
) -> None:
    """R9's other half: a pass ran, its record is not there, and that is said."""
    handle = _ArgvHandle(lines=["ripping"], exit_code=0)
    backend = _FakeBackend(handle=handle)
    write_logs = _fake_rip_writer(_PASS1_UNSTABLE, _rerip_ok_log(), True)

    def rip_side_effect(call: dict) -> None:
        write_logs(call)
        name = "cyanrip-diagnostics-20261013T162022Z.json"
        handle.argv = ("cyanrip", "-N", "--diagnostics", name)
        if not call["only_tracks"]:
            (call["output_dir"] / name).write_text("{}\n")  # the album pass's only

    backend.rip_side_effect = rip_side_effect
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )
    worker.start_rip()

    assert len(backend.rip_calls) == 2, "floor: the securing pass never ran"
    fate = worker.securing_pass_record
    assert fate.state == record_fate.STATE_MISSING
    assert fate.path is not None and fate.path.name == (
        "cyanrip-diagnostics-20261013T162022Z.json"
    )
    assert "was not there when the securing pass ended" in fate.detail
    assert worker.diagnostics_records == (
        tmp_path / "cyanrip-diagnostics-20261013T162022Z.json",
    ), "a missing record must not be named as if it were there"
    assert not list(tmp_path.glob("*securingpass*"))


def test_a_cancelled_securing_pass_names_its_missing_record_as_a_cancel(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Cancelled mid-pass: cyanrip writes the record as it exits, after we look.

    The reason says so, rather than reading like a crash, and the pass is not
    called ``not_run``: it ran, and its record is missing.
    """
    handle = _ArgvHandle(lines=["ripping"], exit_code=0)
    backend = _FakeBackend(handle=handle)
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )
    write_logs = _fake_rip_writer(
        _PASS1_TWO_UNSTABLE, _REFIX_STOPPED_DURING_TRACK_3, True
    )

    def rip_side_effect(call: dict) -> None:
        write_logs(call)
        handle.argv = ("cyanrip", "-N", "--diagnostics", "rec.json")
        if call["only_tracks"]:
            worker.cancel()
            worker.abandon_log_wait()

    backend.rip_side_effect = rip_side_effect
    worker.start_rip()

    assert len(backend.rip_calls) == 2, "floor: the securing pass never ran"
    fate = worker.securing_pass_record
    assert fate.state == record_fate.STATE_MISSING, fate
    assert "the rip was cancelled" in fate.detail, fate.detail


def _cancelled_securing_pass(
    tmp_path: Path, answer: bool | None, reader: ReaderRelease
) -> tuple[RipWorker, list[Path]]:
    """Run a rip whose securing pass is cancelled, the drive answering ``answer``."""
    reader.answer = answer
    handle = _ArgvHandle(lines=["ripping"], exit_code=0)
    backend = _FakeBackend(handle=handle)
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )
    write_logs = _fake_rip_writer(
        _PASS1_TWO_UNSTABLE, _REFIX_STOPPED_DURING_TRACK_3, True
    )
    folders: list[Path] = []

    def rip_side_effect(call: dict) -> None:
        write_logs(call)
        handle.argv = ("cyanrip", "-N", "--diagnostics", "rec.json")
        if call["only_tracks"]:
            folders.append(call["output_dir"])
            worker.cancel()
            worker.abandon_log_wait()

    backend.rip_side_effect = rip_side_effect
    worker.start_rip()
    assert len(backend.rip_calls) == 2, "floor: the securing pass never ran"
    assert len(folders) == 1, "floor: the securing pass had no folder"
    return worker, folders


def test_a_cancelled_pass_whose_reader_still_holds_the_drive_keeps_its_folder(
    qapp: QApplication, tmp_path: Path, reader_release_answers: ReaderRelease
) -> None:
    """TASKS R251 (the fork's round 43 lap 5 S13): collect only after the reader stops.

    On 2026-11-29 the folder was cleared while the in-container reader may still
    have been running, so a record it wrote as it exited was lost. Now the worker
    asks whether the drive is released; still held, the folder stays, and the
    record's fate says where it is.
    """
    import shutil

    worker, folders = _cancelled_securing_pass(tmp_path, False, reader_release_answers)
    try:
        assert reader_release_answers.asked, "the worker never asked about the drive"
        assert folders[0].is_dir(), "the folder was cleared while the drive was held"
        fate = worker.securing_pass_record
        assert fate.state == record_fate.STATE_MISSING, fate
        assert str(folders[0]) in fate.detail, fate.detail
        assert "had not been seen to let go of the drive" in fate.detail
    finally:
        shutil.rmtree(folders[0], ignore_errors=True)


def test_no_answer_about_the_drive_keeps_the_folder_too(
    qapp: QApplication, tmp_path: Path, reader_release_answers: ReaderRelease
) -> None:
    """Not knowing is not "released": `fuser` that cannot answer keeps the folder."""
    import shutil

    _worker, folders = _cancelled_securing_pass(tmp_path, None, reader_release_answers)
    try:
        assert folders[0].is_dir()
    finally:
        shutil.rmtree(folders[0], ignore_errors=True)


def test_a_cancelled_pass_whose_reader_let_go_clears_its_folder(
    qapp: QApplication, tmp_path: Path, reader_release_answers: ReaderRelease
) -> None:
    """Released: the reader has exited, its files are final, the folder goes."""
    worker, folders = _cancelled_securing_pass(tmp_path, True, reader_release_answers)
    assert not folders[0].exists()
    assert "the temporary folder was cleared" in worker.securing_pass_record.detail


def test_a_rip_with_no_securing_pass_has_no_record_due(
    qapp: QApplication, tmp_path: Path
) -> None:
    """``not_run`` is only for a pass that never started, so nothing is missing."""
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    worker = RipWorker(backend, _params(tmp_path))
    worker.start_rip()
    assert len(backend.rip_calls) == 1, "floor: a securing pass ran after all"
    assert worker.securing_pass_record.state == record_fate.STATE_NOT_RUN


_FORK_RECORDS: Path = (
    Path(__file__).resolve().parents[1] / "docs/handshake/inbound/artifacts"
)
_FORK_GOLDEN_RECORD = (
    _FORK_RECORDS / "round-12-lap-03-golden-reference-diagnostics-g6a23662.json"
)
_FORK_INTERRUPTED_RECORD = (
    _FORK_RECORDS / "round-12-lap-03-sample-interrupted-diagnostics-g6a23662.json"
)


def test_the_worker_reads_how_the_album_pass_ended_from_its_own_record(
    qapp: QApplication, tmp_path: Path
) -> None:
    """W6: the `-j` record reached the bundle and nothing read it. The worker now
    reads the LAST ALBUM pass's record, not the securing pass's, whose record is
    in a temp folder deleted with it. The album pass's record here is the fork's
    own SIGTERM'd sample and the securing pass's says it finished, so reading the
    wrong one cannot pass."""
    from platterpus.ripper_ending import STATE_READ, RipperEnding

    handle = _ArgvHandle(lines=["ripping"], exit_code=0)
    backend = _FakeBackend(handle=handle)
    write_logs = _fake_rip_writer(_PASS1_UNSTABLE, _rerip_ok_log(), True)
    names: list[str] = []

    def rip_side_effect(call: dict) -> None:
        write_logs(call)
        name = f"cyanrip-diagnostics-2026100600000{len(names)}Z.json"
        handle.argv = ("cyanrip", "-N", "--diagnostics", name)
        record = _FORK_GOLDEN_RECORD if names else _FORK_INTERRUPTED_RECORD
        names.append(name)
        (call["output_dir"] / name).write_text(record.read_text(encoding="utf-8"))

    backend.rip_side_effect = rip_side_effect
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )
    worker.start_rip()

    assert len(names) == 2  # floor: the securing pass wrote a record of its own
    assert worker.ripper_ending == RipperEnding(
        STATE_READ, exit_code=1, interrupted=True, interrupted_by="SIGTERM"
    )


def test_a_rip_that_named_no_record_reads_as_not_requested(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Tri-state: no `-j` in the argv is "not requested", never "not interrupted"."""
    from platterpus.ripper_ending import STATE_NOT_REQUESTED

    worker = RipWorker(
        _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0)),
        _params(tmp_path),
    )
    worker.start_rip()

    assert worker.ripper_ending is not None
    assert worker.ripper_ending.state == STATE_NOT_REQUESTED
    assert worker.ripper_ending.interrupted is None


def test_the_worker_reads_each_tracks_isrcs_from_the_album_pass_record(
    qapp: QApplication, tmp_path: Path
) -> None:
    """R20: the same record says which ISRC the files carry and what the disc
    itself says. The worker reads it from the ALBUM pass's record, beside the
    ending; the securing pass's record names a different code, so reading the
    wrong file cannot pass."""
    from platterpus.isrc_provenance import WRITTEN_ONLY

    handle = _ArgvHandle(lines=["ripping"], exit_code=0)
    backend = _FakeBackend(handle=handle)
    write_logs = _fake_rip_writer(_PASS1_UNSTABLE, _rerip_ok_log(), True)
    names: list[str] = []

    def rip_side_effect(call: dict) -> None:
        write_logs(call)
        name = f"cyanrip-diagnostics-2026101600000{len(names)}Z.json"
        handle.argv = ("cyanrip", "-N", "--diagnostics", name)
        code = "USABC1234567" if names else "GBAAM0201086"
        record = {
            "schema": "cyanrip-diagnostics/9",
            "rip": {
                "track_state": [
                    {
                        "number": 1,
                        "audio_ripped": True,
                        "isrc_written": code,
                        "isrc_disc": None,
                        "isrc_disc_reason": "libcdio returned none",
                    }
                ]
            },
        }
        names.append(name)
        (call["output_dir"] / name).write_text(json.dumps(record), encoding="utf-8")

    backend.rip_side_effect = rip_side_effect
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )
    worker.start_rip()

    assert len(names) == 2  # floor: the securing pass wrote a record of its own
    reading = worker.isrc_reading
    assert reading is not None
    assert [(t.number, t.written) for t in reading.tracks] == [(1, "GBAAM0201086")]
    from platterpus.isrc_provenance import agreement

    assert agreement(reading.tracks[0]) == WRITTEN_ONLY

    # R160: both passes' records are read WHOLE for the report, each labelled
    # with its pass, and each holds its own pass's code, so swapped or doubled
    # files cannot pass.
    embedded = worker.ripper_diagnostics
    assert embedded is not None
    assert [(r.describes, r.state) for r in embedded] == [
        ("album pass", "embedded"),
        ("securing pass", "embedded"),
    ]

    def _code(value: object) -> object:
        assert isinstance(value, dict)
        return value["rip"]["track_state"][0]["isrc_written"]

    assert _code(embedded[0].value) == "GBAAM0201086"
    assert _code(embedded[1].value) == "USABC1234567"


def test_a_rip_that_named_no_record_has_no_isrc_reading_to_claim(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Tri-state: no `-j` in the argv is "not requested", never "no ISRCs"."""
    from platterpus.ripper_ending import STATE_NOT_REQUESTED

    worker = RipWorker(
        _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0)),
        _params(tmp_path),
    )
    worker.start_rip()

    assert worker.isrc_reading is not None
    assert worker.isrc_reading.state == STATE_NOT_REQUESTED
    # R160: and the record read for the report says the same, never "empty".
    assert worker.ripper_diagnostics is not None
    assert [r.state for r in worker.ripper_diagnostics] == ["not_requested"]


def _rerip_ok_log(*, ar_v1: str = "AAAA0001", ar_v2: str = "BBBB0002") -> str:
    """A re-rip log for track 3 that CONVERGED, with its own AccurateRip results.

    The AccurateRip lines matter for the H5 half of this change: the addendum must
    supersede the whole per-track record, not just the CRC, so the fixture has to
    carry values that differ from the first pass or the assertion could not tell.
    """
    return (
        "cyanrip 0.9.3 (release)\n"
        "Disc tracks:    3\n"
        "Done; (2 out of 2 matches for current checksum BBBB2222)\n"
        "Track 3 ripped and encoded successfully!\n"
        "  EAC CRC32:     99999999\n"  # the shipped file's CRC
        # The REAL line shape, copied from the committed rig log
        # (output_reference/cyanrip_fork_flac/…): two-space indent under an
        # "Accurip:" header, bare CRC, verdict and confidence in parentheses. A
        # fixture that invents the shape tests our guess at cyanrip's output.
        "  Accurip:       disc found in database (max confidence: 200)\n"
        f"    Accurip v1:  {ar_v1} (accurately ripped, confidence 42)\n"
        f"    Accurip v2:  {ar_v2} (accurately ripped, confidence 42)\n"
        "  File(s):\n"
        "    Artist/Album/03 - C.flac\n"
        "Ripping errors: 0\n"
    )


def _run_auto_fix_rip(tmp_path: Path) -> Path:
    """Drive a rip whose track 3 is unstable and is rescued by the auto-fix.

    Returns the album folder. Shared by the addendum tests below so they cannot
    disagree about what "the rip that swapped a track in" means.
    """
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    backend.rip_side_effect = _fake_rip_writer(_PASS1_UNSTABLE, _rerip_ok_log(), True)
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )
    worker.start_rip()
    return tmp_path / "Artist" / "Album"


def test_auto_fix_leaves_the_rippers_own_log_byte_exact(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Regression (round 7 lap 10, H1): **do not touch the ripper's log.**

    We used to append the swap addendum to it. cyanrip's log ends with a
    ``Log FUN512:`` self-checksum and ``cyanrip --verify-log`` *rejects trailing
    content by design* — the fork had asked that exact question in round 5, answered
    no, and pinned it with a test — so every auto-fixed disc shipped a log the ripper
    itself would call modified. Found by them reading a real rig artifact, because
    our own integrity check verified the log **we** wrote against the checksum **we**
    computed and had nothing to say about theirs.

    This asserts the bytes, not the absence of a marker: an assertion that only
    looked for the old marker would pass for a differently-worded append.
    """
    album = _run_auto_fix_rip(tmp_path)
    log_path = album / "rip.log"
    album_log = log_path.read_text(encoding="utf-8")

    # The swap really happened — the floor under everything below. Without it this
    # test would pass on a rip that never auto-fixed anything, which is the
    # "satisfied by finding nothing" trap.
    assert (album / "03 - C.flac").read_bytes() == b"FIXED-FLAC-BYTES"

    assert album_log == _PASS1_UNSTABLE, (
        "the ripper's log is no longer byte-exact; something appended to it again"
    )
    assert "[Platterpus auto-fix addendum]" not in album_log
    assert "99999999" not in album_log, (
        "the shipped CRC leaked into the ripper's log — it belongs in the sidecar"
    )


def test_auto_fix_writes_the_supersede_record_to_a_sidecar(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The other half of H1: the supersede must still EXIST, beside the log.

    Leaving the ripper's log alone is only correct if the record moves rather than
    disappears — the first-pass log's CRC for a swapped track describes the bytes we
    deleted (#19), and a fix that made the supersede invisible would trade one wrong
    artifact for another.

    Also pins **H5**: the record supersedes the whole per-track block. The old
    appended version named the CRC alone, leaving the archived AccurateRip v1/v2 and
    the "not attempted" re-read verdict describing the discarded read.
    """
    from platterpus.rip_addendum import ADDENDUM_MARKER, addendum_path_for

    album = _run_auto_fix_rip(tmp_path)
    sidecar = addendum_path_for(album / "rip.log")

    assert sidecar.is_file(), f"no addendum sidecar at {sidecar}"
    text = sidecar.read_text(encoding="utf-8")
    assert ADDENDUM_MARKER in text
    assert "Track 3" in text
    assert "99999999" in text, "the shipped file's CRC is missing"
    # H5: the AccurateRip values and the re-read verdict, from the re-rip's own log.
    assert "AAAA0001" in text, "AccurateRip v1 was not superseded"
    assert "BBBB0002" in text, "AccurateRip v2 was not superseded"
    assert "converged" in text.lower(), "the secure re-read verdict was not recorded"
    # It says why it is a separate file, so a reader who finds it understands.
    assert "verify-log" in text


def test_reading_the_log_back_still_honours_the_supersede(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Moving the addendum must not make the supersede invisible to a re-parse.

    This is the trap the H1 fix could have walked into. The addendum existed in the
    first place because a re-parse from disk got CRCs for bytes that are not on disk
    — the GUI never saw it, since it patches from live worker state. So the sidecar
    is only a fix if the *reader* folds it back in.
    """
    from platterpus.parsers.cyanrip_log import parse_cyanrip_log
    from platterpus.rip_addendum import read_log_with_addendum

    album = _run_auto_fix_rip(tmp_path)
    log_path = album / "rip.log"

    # The ripper's log ALONE still carries the discarded read's CRC — proving the
    # sidecar is doing real work rather than being redundant.
    alone = parse_cyanrip_log(log_path.read_text(encoding="utf-8"))
    track3_alone = next(t for t in alone.tracks if t.number == 3)
    assert track3_alone.copy_crc != "99999999"

    # Read through the sanctioned reader and the shipped CRC wins.
    combined = parse_cyanrip_log(read_log_with_addendum(log_path))
    track3 = next(t for t in combined.tracks if t.number == 3)
    assert track3.copy_crc == "99999999", (
        "a re-parse through read_log_with_addendum did not pick up the supersede"
    )


def test_auto_fix_keeps_original_when_rerip_still_unstable(
    qapp: QApplication, tmp_path: Path
) -> None:
    """If the re-rip STILL doesn't converge, the original is kept untouched (no
    regression) and the track stays flagged unstable."""
    rerip_still_bad = (
        "cyanrip 0.9.3 (release)\n"
        "Disc tracks:    3\n"
        "Done; (no matches found, but hit repeat limit of 5)\n"  # still no converge
        "Track 3 ripped and encoded successfully!\n"
        "  EAC CRC32:     44444444 (after 5 rips)\n"
        "  File(s):\n"
        "    Artist/Album/03 - C.flac\n"
        "Ripping errors: 0\n"
    )
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    # rerip_makes_flac=True to prove we DON'T swap even when a temp file exists.
    backend.rip_side_effect = _fake_rip_writer(_PASS1_UNSTABLE, rerip_still_bad, True)
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )

    worker.start_rip()

    assert len(backend.rip_calls) == 2  # it did try the re-rip
    assert worker.unstable_tracks == [3]  # …but track 3 is still flagged
    assert worker.retried_tracks == [
        {
            "track": 3,
            "trigger": "instability",
            "reripped_z": 2,
            "converged": False,
            "replaced": False,
            "replaced_because": None,
        }
    ]
    # The original was NOT overwritten by the (non-converged) re-rip.
    assert not (tmp_path / "Artist" / "Album" / "03 - C.flac").exists()


_PASS1_TWO_UNSTABLE = (
    "cyanrip 0.9.3 (release)\n"
    "Disc tracks:    3\n"
    "Done; (no matches found, but hit repeat limit of 5)\n"
    "Track 2 ripped and encoded successfully!\n"
    "  EAC CRC32:     22222222 (after 5 rips)\n"
    "  File(s):\n"
    "    Artist/Album/02 - B.flac\n"
    "Done; (no matches found, but hit repeat limit of 5)\n"
    "Track 3 ripped and encoded successfully!\n"
    "  EAC CRC32:     33333333 (after 5 rips)\n"
    "  File(s):\n"
    "    Artist/Album/03 - C.flac\n"
    "Ripping errors: 0\n"
    # A footer, as every finished album pass has: without it the cancel makes
    # the worker wait out its whole settle deadline for this log too.
    "Log FUN512: pass1\n"
)

# The securing pass, cancelled while track 3 was being read: track 2 finished
# with a verdict, track 3 has none, and the ripper wrote its footer on the signal.
_REFIX_STOPPED_DURING_TRACK_3 = (
    "cyanrip 0.9.3 (release)\n"
    "Disc tracks:    3\n"
    "Done; (repeat limit of 5 reads reached; at most 1 read agreed)\n"
    "Track 2 ripped and encoded successfully!\n"
    "  EAC CRC32:     2222AAAA (after 5 rips)\n"
    "  File(s):\n"
    "    Artist/Album/02 - B.flac\n"
    "Ripping errors: 0\n"
    "Log FUN512: abc\n"
)


def test_a_stopped_securing_pass_keeps_the_verdicts_it_reached(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The 2026-10-04 rig run: a cancel during track 18 threw away tracks 12-17.

    The securing pass re-reads every track it was given in ONE ripper run and
    read its log only when that run succeeded, then deleted the temp folder
    holding it. A cancel during the last track therefore discarded the verdicts
    of every track already re-read (five reads each, no two agreeing), and the
    EAC-layout log printed "Copy OK" over them. A finished verdict is kept;
    nothing is swapped in; the track that was still being read gets no record.
    """
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )
    write_logs = _fake_rip_writer(
        _PASS1_TWO_UNSTABLE, _REFIX_STOPPED_DURING_TRACK_3, True
    )

    def rip_side_effect(call: dict) -> None:
        write_logs(call)
        if call["only_tracks"]:
            worker.cancel()  # the user stops the rip during the securing pass

    backend.rip_side_effect = rip_side_effect
    worker.start_rip()

    assert len(backend.rip_calls) == 2, "floor: the securing pass never ran"
    assert backend.rip_calls[1]["only_tracks"] == (2, 3)
    assert worker.retried_tracks == [
        {
            "track": 2,
            "trigger": "instability",
            "reripped_z": 2,
            "converged": False,
            "replaced": False,
            "replaced_because": None,
            "pass_unfinished": True,
            "not_replaced_because": "accuraterip_did_not_verify",
        }
    ]
    # Nothing from the stopped pass reached the album folder.
    assert not (tmp_path / "Artist" / "Album" / "02 - B.flac").exists()
    # And its count is kept beside its verdict, so the EAC-layout log can say "re-
    # reads did NOT agree", which the ripper's `at most 1 read agreed` proves
    # (2026-10-05), rather than only that they did not converge.
    from platterpus.parsers.rip_log import RereadAgreement

    assert worker.reread_agreements == {2: RereadAgreement(1, True)}


def test_a_stopped_securing_pass_whose_log_never_settles_keeps_its_whole_verdicts(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The 2026-10-04 case as it really ends: the log never reaches its footer.

    That disc took 54 s over one read, so a reader stopped mid-read cannot sign
    its log inside any wait we can afford. Until 2026-10-05 an unsigned log
    recorded nothing, which on the rig would have discarded tracks 12-17 again:
    the fixture this test replaced carried a footer the real case never has.

    The log here is cut where a log being written can be cut, at its end, in
    the middle of track 3's line. Track 2's verdict line is followed whole by its
    track line, so it is kept. Track 3's ``Done; (…)`` line is whole too, and
    must NOT be attributed: its track line is cut short.
    """
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )
    lines: list[str] = []
    worker.log_line.connect(lines.append)
    cut_short = _REFIX_STOPPED_DURING_TRACK_3.replace(
        "Ripping errors: 0\nLog FUN512: abc\n",
        "Done; (2 out of 2 matches for current checksum 3333AAAA)\nTrack 3 rip",
    )
    assert "FUN512" not in cut_short and cut_short.endswith("Track 3 rip")
    write_logs = _fake_rip_writer(_PASS1_TWO_UNSTABLE, cut_short, True)

    def rip_side_effect(call: dict) -> None:
        write_logs(call)
        if call["only_tracks"]:
            worker.cancel()
            worker.abandon_log_wait()  # do not sit out the real deadline

    backend.rip_side_effect = rip_side_effect
    worker.start_rip()

    assert len(backend.rip_calls) == 2, "floor: the securing pass never ran"
    assert worker.retried_tracks == [
        {
            "track": 2,
            "trigger": "instability",
            "reripped_z": 2,
            "converged": False,
            "replaced": False,
            "replaced_because": None,
            "pass_unfinished": True,
            "not_replaced_because": "accuraterip_did_not_verify",
        }
    ]
    joined = "\n".join(lines)
    assert "never reached its footer" in joined, joined


def _closed_flac(total_samples: int) -> bytes:
    """A FLAC header as an encoder leaves it once it has CLOSED the file.

    ``STREAMINFO`` carries the sample count and a non-zero audio MD5, the two
    values an encoder writes only when it finishes (`unfinished_refix.py`).
    ``total_samples`` 0 with a zero MD5 is the shape of a file never closed.
    """
    packed = (44100 << 44) | (1 << 41) | (15 << 36) | total_samples
    md5 = bytes(range(1, 17)) if total_samples else bytes(16)
    payload = bytes(10) + packed.to_bytes(8, "big") + md5
    return b"fLaC" + bytes([0x80, 0, 0, 34]) + payload + b"FRAMES"


# Run B of the 0.7.112 Full runs (2026-10-21), track 11 as its securing pass
# logged it: five reads, no two agreeing, and AccurateRip matching the read it
# kept (v1 confidence 12, v2 confidence 29), where the album pass's read of the
# track matched nothing. Re-shaped onto this file's 3-track fixture as track 2;
# the stop came during track 3, so track 3 has no verdict. 14113 sectors.
_REFIX_STOPPED_AFTER_A_VERIFIED_TRACK_2 = (
    "cyanrip 0.9.3 (release)\n"
    "Disc tracks:    3\n"
    "Done; (repeat limit of 5 reads reached; at most 1 read agreed)\n"
    "Track 2 read with errors.\n"
    "    Start LSN:   135147 (with offset: 135148)\n"
    "    End LSN:     149259 (with offset: 149261)\n"
    "  EAC CRC32:     10248071 (after 5 rips)\n"
    "    Accurip v1:  9FCC4FB0 (accurately ripped, confidence 12)\n"
    "    Accurip v2:  F90C8B07 (accurately ripped, confidence 29)\n"
    "  File(s):\n"
    "    Artist/Album/02 - B.flac\n"
    "Repeating ripping (0 out of 2 matches for current checksum AB84C427)\n"
    "Stopping, ripping incomplete!\n"
    "Ripping errors: 3390 (including 3389 paranoia skips)\n"
    "Rip completed:  no (interrupted by SIGTERM, 1 of 3 tracks)\n"
    "Log FUN512: abc\n"
)


def _stopped_pass_worker(
    tmp_path: Path, refix_log: str, track2_flac: bytes
) -> tuple[RipWorker, _FakeBackend, list[str]]:
    """Run an album pass with tracks 2 and 3 unstable, and a securing pass the
    user stops during track 3, which leaves ``track2_flac`` as track 2's file."""
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )
    lines: list[str] = []
    worker.log_line.connect(lines.append)
    write_logs = _fake_rip_writer(_PASS1_TWO_UNSTABLE, refix_log, False)

    def rip_side_effect(call: dict) -> None:
        write_logs(call)
        if call["only_tracks"]:
            folder = call["output_dir"] / "Artist" / "Album"
            (folder / "02 - B.flac").write_bytes(track2_flac)
            worker.cancel()  # the six-hour wait gives up during track 3

    backend.rip_side_effect = rip_side_effect
    album = tmp_path / "Artist" / "Album"
    album.mkdir(parents=True, exist_ok=True)
    (album / "02 - B.flac").write_bytes(b"FIRST-READ")
    worker.start_rip()
    return worker, backend, lines


def test_a_stopped_securing_pass_swaps_in_a_finished_re_read_accuraterip_verified(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Run B, 2026-10-21: the stopped pass's verified re-read was thrown away.

    The securing pass was stopped during track 18 and nothing was swapped from
    it, so the album kept track 11's unverified first read while the pass's own
    log showed the re-read matching AccurateRip at confidence 29. A track the
    pass finished, whose re-read AccurateRip verified and whose file was written
    whole, is now swapped in exactly as a finished pass's would be.
    """
    whole = _closed_flac(14113 * 588)
    worker, backend, lines = _stopped_pass_worker(
        tmp_path, _REFIX_STOPPED_AFTER_A_VERIFIED_TRACK_2, whole
    )

    assert len(backend.rip_calls) == 2, "floor: the securing pass never ran"
    assert worker.retried_tracks == [
        {
            "track": 2,
            "trigger": "instability",
            "reripped_z": 2,
            "converged": False,
            "replaced": True,
            "replaced_because": "accuraterip",
            "pass_unfinished": True,
            "not_replaced_because": None,
        }
    ]
    album = tmp_path / "Artist" / "Album"
    assert (album / "02 - B.flac").read_bytes() == whole
    assert 2 in worker.swapped_track_records
    assert 2 not in worker.unstable_tracks
    # The supersede sidecar describes the file now on disk.
    addenda = list(album.glob("*addendum*"))
    assert len(addenda) == 1, addenda
    assert "10248071" in addenda[0].read_text(encoding="utf-8")
    # Still a stopped pass: its report block says interrupted.
    report = worker.secure_rerip_report
    assert report is not None and report["interrupted"] is True
    assert any("replace the first reads" in line for line in lines), lines


def test_a_stopped_securing_pass_keeps_the_first_read_when_the_file_is_not_whole(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The twin of the test above: the same verified verdict, but the re-read's
    FLAC was never closed by its encoder (0 samples, no MD5), so ``File(s):``
    alone is not taken as proof the file is whole and the first read stays."""
    worker, _backend, _lines = _stopped_pass_worker(
        tmp_path, _REFIX_STOPPED_AFTER_A_VERIFIED_TRACK_2, _closed_flac(0)
    )

    assert worker.retried_tracks == [
        {
            "track": 2,
            "trigger": "instability",
            "reripped_z": 2,
            "converged": False,
            "replaced": False,
            "replaced_because": None,
            "pass_unfinished": True,
            "not_replaced_because": "file_not_whole",
        }
    ]
    album = tmp_path / "Artist" / "Album"
    assert (album / "02 - B.flac").read_bytes() == b"FIRST-READ"
    assert worker.swapped_track_records == {}


#: A dynamic-mode album pass: no `-Z`, so no track has a re-read verdict, and
#: AccurateRip holds the disc (track 1 verified) but matched neither 2 nor 3.
_DYNAMIC_PASS1_TWO_UNVERIFIED = (
    "cyanrip 0.9.3 (release)\n"
    "Disc tracks:    3\n"
    "Track 1 ripped and encoded successfully!\n"
    "  EAC CRC32:     11111111\n"
    "    Accurip v1:  5D3C90CB (accurately ripped, confidence 200)\n"
    "  File(s):\n"
    "    Artist/Album/01 - A.flac\n"
    "Track 2 ripped and encoded successfully!\n"
    "  EAC CRC32:     22222222\n"
    "    Accurip v1:  DEADBEEF (not found, either a new pressing, or bad rip)\n"
    "  File(s):\n"
    "    Artist/Album/02 - B.flac\n"
    "Track 3 ripped and encoded successfully!\n"
    "  EAC CRC32:     33333333\n"
    "    Accurip v1:  DEADBEEF (not found, either a new pressing, or bad rip)\n"
    "  File(s):\n"
    "    Artist/Album/03 - C.flac\n"
    "Ripping errors: 0\n"
    "Log FUN512: pass1\n"
)


def test_a_stopped_accuraterip_triggered_pass_flags_the_tracks_it_did_not_converge(
    qapp: QApplication, tmp_path: Path
) -> None:
    """TASKS R65 (the plan of record, Appendix H §3): disc 1 of 2026-10-21.

    The securing pass re-read tracks 11 to 18 on the AccurateRip trigger, hit
    the repeat limit on 11 to 17 with no two reads agreeing, and was stopped
    during 18. The verdict named 11 to 17 as not converged; the report's
    `read_speed.unstable_tracks` was `[]` and `unresolved` false, because only
    the album pass's list (no `-Z`, so empty) reached it. Here track 2 is the
    unconverged one and track 3 the one being read when the pass stopped.
    """
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    worker = RipWorker(
        backend,
        _params(
            tmp_path,
            read_speed_mode="auto_ladder",
            secure_rerip_matches=2,
            secure_rerip_dynamic=True,
        ),
    )
    write_logs = _fake_rip_writer(
        _DYNAMIC_PASS1_TWO_UNVERIFIED, _REFIX_STOPPED_DURING_TRACK_3, False
    )

    def rip_side_effect(call: dict) -> None:
        write_logs(call)
        if call["only_tracks"]:
            worker.cancel()  # the run's six-hour wait gives up during track 3

    backend.rip_side_effect = rip_side_effect
    worker.start_rip()

    assert len(backend.rip_calls) == 2, "floor: the securing pass never ran"
    assert backend.rip_calls[1]["only_tracks"] == (2, 3)
    assert [r["track"] for r in worker.retried_tracks] == [2]
    assert worker.retried_tracks[0]["converged"] is False
    assert worker.unstable_tracks == [2], worker.unstable_tracks
    # And the report block says what the verdict says: unresolved.
    from platterpus.read_speed_ladder import attempts_to_report

    block = attempts_to_report(
        worker.speed_attempts, worker.unstable_tracks, worker.retried_tracks
    )
    assert block is not None
    assert block["unstable_tracks"] == [2] and block["unresolved"] is True


def test_the_securing_pass_keeps_its_own_ripper_log_beside_the_albums(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The per-read record of a securing pass was deleted with its temp folder.

    On the 2026-10-04 run the cancelled pass's log is in no artifact, so
    whether its ripper signed it is not known. It is now kept as a ``.txt``
    sidecar, whatever the pass did, footer or not; never as a ``.log``, which
    would be a second candidate for the album's log.
    """
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )
    unsigned = _REFIX_STOPPED_DURING_TRACK_3.replace("Log FUN512: abc\n", "")
    write_logs = _fake_rip_writer(_PASS1_TWO_UNSTABLE, unsigned, True)

    def rip_side_effect(call: dict) -> None:
        write_logs(call)
        if call["only_tracks"]:
            worker.cancel()
            worker.abandon_log_wait()

    backend.rip_side_effect = rip_side_effect
    worker.start_rip()

    album = tmp_path / "Artist" / "Album"
    kept = album / "rip.platterpus-securing-pass.txt"
    assert len(backend.rip_calls) == 2, "floor: the securing pass never ran"
    assert kept.read_text(encoding="utf-8") == unsigned
    assert sorted(p.name for p in album.glob("*.log")) == ["rip.log"], (
        "the kept log is a second .log in the album folder"
    )


def test_auto_fix_keeps_a_re_read_that_matches_accuraterip_without_converging(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The 2026-09-28 Full run's track 3, in the worker: the re-read did not
    converge, but it matches AccurateRip and the first read did not, so it is the
    read the album keeps (`verdict.reread_supersedes`). Until that date it was
    deleted with its temp folder while the unverified first read was shipped.

    The twin of the test above, whose re-read matches nothing and is still
    refused; the only difference between the two fixtures is the AccurateRip line.
    """
    rerip_verified_not_converged = (
        "cyanrip 0.9.3 (release)\n"
        "Disc tracks:    3\n"
        "Done; (no matches found, but hit repeat limit of 5)\n"  # did not converge
        "Track 3 ripped and encoded successfully!\n"
        "  EAC CRC32:     44444444 (after 5 rips)\n"
        "    Accurip v1:  3C8BDDD2 (accurately ripped, confidence 128)\n"
        "  File(s):\n"
        "    Artist/Album/03 - C.flac\n"
        "Ripping errors: 0\n"
    )
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    backend.rip_side_effect = _fake_rip_writer(
        _PASS1_UNSTABLE, rerip_verified_not_converged, True
    )
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )

    worker.start_rip()

    assert len(backend.rip_calls) == 2
    # Kept, and the record says why: without the reason, `converged: False,
    # replaced: True` would read as a non-reproducible read swapped in blindly.
    assert worker.retried_tracks == [
        {
            "track": 3,
            "trigger": "instability",
            "reripped_z": 2,
            "converged": False,
            "replaced": True,
            "replaced_because": "accuraterip",
        }
    ]
    # The file on disk is now AccurateRip-verified, so it is not called unstable.
    assert worker.unstable_tracks == []
    swapped = tmp_path / "Artist" / "Album" / "03 - C.flac"
    assert swapped.read_bytes() == b"FIXED-FLAC-BYTES"
    # The supersede record says the read did not converge and why it was kept,
    # rather than the old "kept anyway only if it read cleanly".
    addenda = list((tmp_path / "Artist" / "Album").glob("*addendum*"))
    assert len(addenda) == 1, addenda
    text = addenda[0].read_text(encoding="utf-8")
    assert "did not converge; kept because it matches AccurateRip" in text
    assert "kept anyway only if it read cleanly" not in text


def test_auto_fix_records_how_many_reads_agreed_even_when_nothing_is_swapped(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The GUI gives a re-read track the RE-READ's verdict whether or not its file
    was swapped in, so it needs the re-read's agreement count in both cases too
    (2026-10-05). Swapped records alone would leave the 2026-10-04 shape, five
    reads and no two agreeing, unswapped and uncounted, and the EAC-layout log
    would say less than the re-rip's own log did.
    """
    from platterpus.parsers.rip_log import RereadAgreement

    rerip_no_two_agreed = (
        "cyanrip 0.9.4+platterpus.19 (platterpus-fork-g174a134)\n"
        "Disc tracks:    3\n"
        "Repeating ripping (0 out of 2 matches for current checksum D7C5EF7C)\n"
        "Repeating ripping (0 out of 2 matches for current checksum 1AC787A1)\n"
        "Done; (repeat limit of 3 reads reached; at most 1 read agreed)\n"
        "Track 3 read successfully!\n"
        "  EAC CRC32:     44444444 (after 3 rips)\n"
        "  File(s):\n"
        "    Artist/Album/03 - C.flac\n"
        "Ripping errors: 0\n"
    )
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    backend.rip_side_effect = _fake_rip_writer(
        _PASS1_UNSTABLE, rerip_no_two_agreed, True
    )
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )

    worker.start_rip()

    # Floor: the re-read ran and was refused, the case this record exists for.
    assert len(backend.rip_calls) == 2
    assert [(e["track"], e["replaced"]) for e in worker.retried_tracks] == [(3, False)]
    assert worker.swapped_track_records == {}
    assert worker.reread_agreements == {3: RereadAgreement(1, True)}


def test_dynamic_mode_ripps_fast_then_secures_only_unverified_track(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Dynamic secure-rerip (the user's ask): pass 1 runs FAST (no -Z); then only
    the track that didn't match AccurateRip is secure-re-ripped, and kept when it
    now converges. The track that matched the DB on the first read is left alone."""
    pass1 = (
        "cyanrip 0.9.3 (release)\n"
        "Disc tracks:    2\n"
        "Track 1 ripped and encoded successfully!\n"
        "  EAC CRC32:     11111111\n"
        "    Accurip v1:  5D3C90CB (accurately ripped, confidence 200)\n"  # proven
        "  File(s):\n"
        "    Artist/Album/01 - A.flac\n"
        "Track 2 ripped and encoded successfully!\n"
        "  EAC CRC32:     22222222\n"
        "    Accurip v1:  DEADBEEF (not found, either a new pressing, or bad rip)\n"
        "  File(s):\n"
        "    Artist/Album/02 - B.flac\n"
        "Ripping errors: 0\n"
    )
    rerip = (
        "cyanrip 0.9.3 (release)\n"
        "Disc tracks:    2\n"
        "Done; (2 out of 2 matches for current checksum ABCD1234)\n"  # now converges
        "Track 2 ripped and encoded successfully!\n"
        "  EAC CRC32:     99999999\n"
        "  File(s):\n"
        "    Artist/Album/02 - B.flac\n"
        "Ripping errors: 0\n"
    )

    def side_effect(call: dict) -> None:
        rel = call["output_dir"] / "Artist" / "Album"
        rel.mkdir(parents=True, exist_ok=True)
        if call["only_tracks"]:
            (rel / "rerip.log").write_text(rerip, encoding="utf-8")
            (rel / "02 - B.flac").write_bytes(b"SECURED-B")
        else:
            (rel / "rip.log").write_text(pass1, encoding="utf-8")

    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    backend.rip_side_effect = side_effect
    worker = RipWorker(
        backend,
        _params(
            tmp_path,
            read_speed_mode="auto_ladder",
            secure_rerip_matches=2,
            secure_rerip_dynamic=True,
        ),
    )

    worker.start_rip()

    # Pass 1 was FAST — no -Z, whole disc.
    assert backend.rip_calls[0]["secure_rerip_matches"] == 0
    assert backend.rip_calls[0]["only_tracks"] == ()
    # Then ONLY the unverified track 2 was secured, at the configured -Z 2.
    assert len(backend.rip_calls) == 2
    assert backend.rip_calls[1]["only_tracks"] == (2,)
    assert backend.rip_calls[1]["secure_rerip_matches"] == 2
    assert worker.retried_tracks == [
        {
            "track": 2,
            "trigger": "accuraterip",
            "reripped_z": 2,
            "converged": True,
            "replaced": True,
            "replaced_because": "converged",
        }
    ]
    assert worker.unstable_tracks == []
    assert (tmp_path / "Artist" / "Album" / "02 - B.flac").read_bytes() == b"SECURED-B"
    # The report can explain WHY the re-rip ran: dynamic mode, disc in the DB,
    # a track needed securing → engaged.
    assert worker.secure_rerip_report == {
        "mode": "dynamic",
        "engaged": True,
        "disc_in_accuraterip": True,
        "skipped_reason": None,
        # The securing pass ran to completion and recorded every track's outcome.
        # `True` here would mean it was cut short (app shutdown, cancel, a re-rip
        # that produced no log) — the state run 4 hit on real hardware, where an
        # engaged pass left an empty `retried_tracks` and said nothing about it.
        "interrupted": False,
        "accuraterip_standing": "in_database",
    }


#: A stock two-track pass whose AccurateRip lookup found no entry for the disc:
#: the disc-level line says so (`cyanrip@3861b266:src/cyanrip_log.c:1037-1041`),
#: and every track's v1 row says "not found".
_NOT_IN_AR_PASS: str = (
    "cyanrip 0.9.3 (release)\n"
    "Disc tracks:    2\n"
    "AccurateRip:    not found\n"
    "Track 1 ripped and encoded successfully!\n"
    "  EAC CRC32:     11111111\n"
    "    Accurip v1:  AAAAAAAA (not found, either a new pressing, or bad rip)\n"
    "  File(s):\n"
    "    Artist/Album/01 - A.flac\n"
    "Track 2 ripped and encoded successfully!\n"
    "  EAC CRC32:     22222222\n"
    "    Accurip v1:  BBBBBBBB (not found, either a new pressing, or bad rip)\n"
    "  File(s):\n"
    "    Artist/Album/02 - B.flac\n"
    "Ripping errors: 0\n"
)


def test_dynamic_mode_reads_a_disc_not_in_accuraterip_twice(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The owner's word of 2026-10-20: "yes, read twice by default".

    Until that date this disc kept its one fast read: no consensus to converge
    toward, so a re-read was judged wasted time. But single reads go wrong
    without saying so, and here nothing outside the drive checked this one. So
    every track is read again with -Z, and kept when its reads agree."""
    rerip = (
        "cyanrip 0.9.3 (release)\n"
        "Disc tracks:    2\n"
        "Done; (2 out of 2 matches for current checksum 11111111)\n"
        "Track 1 ripped and encoded successfully!\n"
        "  EAC CRC32:     11111111\n"
        "  File(s):\n"
        "    Artist/Album/01 - A.flac\n"
        "Done; (2 out of 2 matches for current checksum 22222222)\n"
        "Track 2 ripped and encoded successfully!\n"
        "  EAC CRC32:     22222222\n"
        "  File(s):\n"
        "    Artist/Album/02 - B.flac\n"
        "Ripping errors: 0\n"
    )

    def side_effect(call: dict) -> None:
        rel = call["output_dir"] / "Artist" / "Album"
        rel.mkdir(parents=True, exist_ok=True)
        if call["only_tracks"]:
            (rel / "rerip.log").write_text(rerip, encoding="utf-8")
            (rel / "01 - A.flac").write_bytes(b"READ-TWICE-A")
            (rel / "02 - B.flac").write_bytes(b"READ-TWICE-B")
        else:
            (rel / "rip.log").write_text(_NOT_IN_AR_PASS, encoding="utf-8")

    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    backend.rip_side_effect = side_effect
    worker = RipWorker(
        backend,
        _params(
            tmp_path,
            read_speed_mode="auto_ladder",
            secure_rerip_matches=2,
            secure_rerip_dynamic=True,
        ),
    )

    worker.start_rip()

    assert backend.rip_calls[0]["only_tracks"] == ()
    assert backend.rip_calls[0]["secure_rerip_matches"] == 0
    # Then EVERY track again, at the user's -Z.
    assert len(backend.rip_calls) == 2
    assert backend.rip_calls[1]["only_tracks"] == (1, 2)
    assert backend.rip_calls[1]["secure_rerip_matches"] == 2
    assert [r["trigger"] for r in worker.retried_tracks] == ["second_read"] * 2
    assert all(r["converged"] for r in worker.retried_tracks)
    assert worker.unstable_tracks == []
    assert worker.secure_rerip_report == {
        "mode": "dynamic",
        "engaged": True,
        "disc_in_accuraterip": False,
        "skipped_reason": None,
        "interrupted": False,
        "accuraterip_standing": "not_in_database",
    }


def test_dynamic_mode_keeps_one_read_when_the_second_read_is_off(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The opt-out the owner kept: off restores the old single fast read, and
    the report says which reason it was skipped for."""

    def side_effect(call: dict) -> None:
        rel = call["output_dir"] / "Artist" / "Album"
        rel.mkdir(parents=True, exist_ok=True)
        # A re-rip would be a bug here — write only the whole-disc pass log.
        if not call["only_tracks"]:
            (rel / "rip.log").write_text(_NOT_IN_AR_PASS, encoding="utf-8")

    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    backend.rip_side_effect = side_effect
    worker = RipWorker(
        backend,
        _params(
            tmp_path,
            read_speed_mode="auto_ladder",
            secure_rerip_matches=2,
            secure_rerip_dynamic=True,
            second_read_without_accuraterip=False,
        ),
    )

    worker.start_rip()

    assert len(backend.rip_calls) == 1  # ONE fast pass, no re-read
    assert worker.retried_tracks == []
    assert worker.secure_rerip_report == {
        "mode": "dynamic",
        "engaged": False,
        "disc_in_accuraterip": False,
        "skipped_reason": "disc_not_in_accuraterip",
        # Never started, so it cannot have been interrupted.
        "interrupted": False,
        "accuraterip_standing": "not_in_database",
    }


#: Section J of the 2026-09-24 acceptance run: tracks 1-2 ripped straight after a
#: cancel. Track 1 read ``0E91CD1A`` — wrong; the five other reads of that track
#: in the same bundle gave ``B0D122E7``, an exact AccurateRip match — and passed
#: on ``Accurip 450`` alone, a checksum over ONE frame
#: (``cyanrip@df91ae7:src/checksums.h:74-78``). Track 2 matched exactly. The real
#: log, not a fixture, because what matters is that the worker's decision is made
#: on the line cyanrip actually wrote.
#: Evidence moved off `main` (HR-2): named by its original path, read from its
#: fixture when a test runs, so a missing fixture fails that test, not the import.
_SECTION_J_LOG: str = "docs/handshake/artifactsround26/round26aftercancel.log"
_SECTION_J_ALBUM: tuple[str, str] = (
    "The Police",
    "after cancel 20260924t011421 platterpus-fork-gdf91ae7",
)


def _section_j_rip(
    tmp_path: Path, **overrides: object
) -> tuple[RipWorker, _FakeBackend]:
    """Run the worker over section J's real pass-1 log; a re-read converges."""
    pass1 = evidence(_SECTION_J_LOG).read_text(encoding="utf-8")
    rerip = (
        "cyanrip 0.9.3 (release)\n"
        "Disc tracks:    14\n"
        "Done; (2 out of 2 matches for current checksum B0D122E7)\n"
        "Track 1 ripped and encoded successfully!\n"
        "  EAC CRC32:     B0D122E7\n"
        "  File(s):\n"
        f"    {_SECTION_J_ALBUM[0]}/{_SECTION_J_ALBUM[1]}/01 - Roxanne.flac\n"
        "Ripping errors: 0\n"
    )

    def side_effect(call: dict) -> None:
        rel = call["output_dir"] / _SECTION_J_ALBUM[0] / _SECTION_J_ALBUM[1]
        rel.mkdir(parents=True, exist_ok=True)
        if call["only_tracks"]:
            (rel / "rerip.log").write_text(rerip, encoding="utf-8")
            (rel / "01 - Roxanne.flac").write_bytes(b"CONVERGED-READ")
        else:
            (rel / "rip.log").write_text(pass1, encoding="utf-8")

    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    backend.rip_side_effect = side_effect
    params: dict[str, object] = {
        "read_speed_mode": "auto_ladder",
        "secure_rerip_matches": 2,
        "secure_rerip_dynamic": True,
    }
    params.update(overrides)
    worker = RipWorker(backend, _params(tmp_path, **params))
    worker.start_rip()
    return worker, backend


def test_a_one_frame_offset_variant_match_is_re_read_by_default(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The regression test for the wrong read kept as "partially accurate".

    Built WITHOUT naming `rerip_offset_variant`, so it asserts what a default rip
    does. Before 2026-09-24 the default accepted track 1 on the fast read and the
    run shipped `0E91CD1A`; now the track is secured like an AccurateRip miss.
    """
    worker, backend = _section_j_rip(tmp_path)

    # Floor: the log really is the case — track 1 offset-variant only, track 2
    # exact — so a re-read of track 1 alone is a decision, not a coincidence.
    text = evidence(_SECTION_J_LOG).read_text(encoding="utf-8")
    assert "0E91CD1A" in text
    assert "track is partially accurately ripped" in text

    assert len(backend.rip_calls) == 2
    assert backend.rip_calls[0]["secure_rerip_matches"] == 0  # pass 1 still fast
    assert backend.rip_calls[1]["only_tracks"] == (1,)  # track 2 left alone
    assert backend.rip_calls[1]["secure_rerip_matches"] == 2
    assert worker.retried_tracks == [
        {
            "track": 1,
            "trigger": "accuraterip",
            "reripped_z": 2,
            "converged": True,
            "replaced": True,
            "replaced_because": "converged",
        }
    ]


def test_unticked_offset_variant_re_reads_accept_the_one_frame_match(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The setting still turns it off: one fast pass, track 1 kept as read.

    This is the non-triviality half of the test above — without it, a worker that
    re-read every track regardless of the setting would pass.
    """
    worker, backend = _section_j_rip(tmp_path, rerip_offset_variant=False)

    assert len(backend.rip_calls) == 1
    assert worker.retried_tracks == []


def test_secure_rerip_report_uniform_and_off_modes(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The report's secure_rerip block reflects the non-dynamic modes too:
    uniform (-Z on every track) is 'engaged' from the start; plain off (no -Z)
    has no block to show."""
    # Uniform: a -Z is set but dynamic is off → -Z applies to every track.
    backend = _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0))
    worker = RipWorker(
        backend,
        _params(tmp_path, secure_rerip_matches=2, secure_rerip_dynamic=False),
    )
    worker.start_rip()
    report = worker.secure_rerip_report
    assert report is not None
    assert report["mode"] == "uniform" and report["engaged"] is True

    # Off: no -Z at all → nothing to explain, so no block.
    worker_off = RipWorker(
        _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0)),
        _params(tmp_path, secure_rerip_matches=0),
    )
    worker_off.start_rip()
    assert worker_off.secure_rerip_report is None


def test_swap_in_reripped_track_never_corrupts_the_master(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: the auto-fix FLAC swap is atomic (temp + os.replace), so a
    failure mid-swap leaves the original archival master intact and no temp
    behind — never a truncated/corrupt FLAC where a good one was."""
    from types import SimpleNamespace

    rel = "Artist/Album/02 - B.flac"
    (tmp_path / "Artist" / "Album").mkdir(parents=True)
    dst = tmp_path / rel
    dst.write_bytes(b"ORIGINAL-GOOD-MASTER")
    tmp_root = tmp_path / "refix"
    (tmp_root / "Artist" / "Album").mkdir(parents=True)
    (tmp_root / rel).write_bytes(b"NEW-REREAD")

    worker = RipWorker(_FakeBackend(), _params(tmp_path))

    # Force the atomic replace to fail (disk full / crash surrogate).
    import os

    def boom(_src: object, _dst: object) -> None:
        raise OSError("simulated failure during swap")

    monkeypatch.setattr(os, "replace", boom)

    ok = worker._swap_in_reripped_track(
        SimpleNamespace(filename=rel, number=2), tmp_root
    )

    assert ok is False
    assert dst.read_bytes() == b"ORIGINAL-GOOD-MASTER"  # master untouched
    # No partial temp left in the album dir.
    assert not list((tmp_path / "Artist" / "Album").glob("*.tmp"))


def test_find_log_path_ignores_a_previous_albums_log(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Regression (#20): the output dir is the shared music root. A rip that
    fails before writing its own log must NOT adopt a previous album's log from
    a sibling folder (which rglob-most-recent would otherwise return) and parse
    it as this rip's. Logs older than the rip's start are scoped out."""
    import os

    # A prior album's log, aged an hour into the past.
    stale_dir = tmp_path / "Old Artist" / "Old Album"
    stale_dir.mkdir(parents=True)
    stale = stale_dir / "rip.log"
    stale.write_text("cyanrip 0.9.3\nRipping errors: 0\n", encoding="utf-8")
    old = stale.stat().st_mtime - 3600
    os.utime(stale, (old, old))

    worker = RipWorker(_FakeBackend(), _params(tmp_path))
    worker._rip_started_at = stale.stat().st_mtime + 1800  # this rip started later

    # Only the stale log exists → scoped out → nothing found for this rip.
    assert worker._find_log_path(tmp_path, since=worker._rip_started_at) is None

    # A log this rip actually wrote (newer than the rip start) IS found.
    fresh_dir = tmp_path / "New Artist" / "New Album"
    fresh_dir.mkdir(parents=True)
    fresh = fresh_dir / "rip.log"
    fresh.write_text("cyanrip 0.9.3\nRipping errors: 0\n", encoding="utf-8")
    found = worker._find_log_path(tmp_path, since=worker._rip_started_at)
    assert found == fresh


def _moved_mid_rip(tmp_path: Path) -> tuple[RipWorker, Path, Path]:
    """A worker whose output folder is moved while the ripper reads, and where to.

    cyanrip runs IN that folder, so the album it writes is wherever the folder is
    when it ends: written, then moved, is the same end state.
    """
    output = tmp_path / "rips"
    output.mkdir()
    moved = tmp_path / "Trash" / "rips"
    moved.parent.mkdir()
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))

    def write_then_move(call: dict[str, object]) -> None:
        album = output / "Artist" / "Album"
        album.mkdir(parents=True)
        (album / "Album.log").write_text(
            "cyanrip 0.9.3\nRipping errors: 0\n", encoding="utf-8"
        )
        output.rename(moved)
        # The next rip, or a test run that noticed, makes the folder again.
        output.mkdir()

    backend.rip_side_effect = write_then_move
    return RipWorker(backend, _params(output, read_speed_mode="fixed")), output, moved


def test_a_rip_whose_folder_was_moved_is_found_where_it_went(
    qapp: QApplication, tmp_path: Path
) -> None:
    """TASKS R436 (the owner's run of 2026-12-26 01:16): the rip ended well, its
    folder had been moved, and the app said it could not find the log and skipped
    every check. The album is where the folder is now."""
    worker, output, moved = _moved_mid_rip(tmp_path)
    ended: list[tuple[bool, str]] = []
    said: list[str] = []
    worker.finished.connect(lambda ok, log_path: ended.append((ok, log_path)))
    worker.log_line.connect(said.append)

    worker.start_rip()

    assert ended == [(True, str(moved / "Artist" / "Album" / "Album.log"))]
    folder_lines = [line for line in said if line.startswith("[folder]")]
    assert len(folder_lines) == 1, folder_lines
    assert f"{output} was moved to {moved}" in folder_lines[0]
    assert worker._output_watch is not None and not worker._output_watch.holding, (
        "the folder's handle outlived the rip"
    )


def test_a_rip_whose_folder_was_deleted_says_so(
    qapp: QApplication, tmp_path: Path
) -> None:
    import shutil

    from platterpus.folder_watch import DELETED

    output = tmp_path / "rips"
    output.mkdir()
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    backend.rip_side_effect = lambda _call: shutil.rmtree(output)
    worker = RipWorker(backend, _params(output, read_speed_mode="fixed"))
    ended: list[tuple[bool, str]] = []
    worker.finished.connect(lambda ok, log_path: ended.append((ok, log_path)))
    worker.start_rip()
    assert ended == [(True, "")]
    assert worker.output_fate is not None and worker.output_fate.state == DELETED


def test_fixed_mode_never_auto_fixes(qapp: QApplication, tmp_path: Path) -> None:
    """Fixed-speed mode is a single pass with no auto-fix, even if a track was
    unstable — the ladder (and its auto-fix) only run in auto_ladder mode."""
    rel = tmp_path / "Artist" / "Album"
    rel.mkdir(parents=True)
    (rel / "rip.log").write_text(_PASS1_UNSTABLE, encoding="utf-8")
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    worker = RipWorker(backend, _params(tmp_path, read_speed_mode="fixed"))

    worker.start_rip()

    assert len(backend.rip_calls) == 1  # no re-rip
    assert worker.retried_tracks == []


def test_cyanrip_progress_lines_drive_bars_and_track(
    qapp: QApplication, tmp_path: Path
) -> None:
    """cyanrip's \\r-redrawn progress lines (arriving as separate lines via
    universal newlines) must move both bars, set the current track, and
    produce a live status — KDD-18 progress parsing."""
    handle = _FakeHandle(
        lines=[
            "Disc tracks:    16",
            "Ripping track 1, progress - 25.00%, ETA - 3m, errors - 0",
            "Ripping and encoding track 1, progress - 75.00%",
            "Track 1 ripped and encoded successfully!",
            "Ripping track 2, progress - 10.00%",
        ],
        exit_code=0,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    # Track 1 at 25%: overall = 5 + (0 + .25)/16*90 ≈ 6.4; task = 25.
    overall_1, task_1 = sigs.progress[0]
    assert task_1 == 25.0
    assert 6.0 < overall_1 < 7.0
    # "and encoding" variant parses too.
    assert sigs.progress[1][1] == 75.0
    # Track-done pegs that track's slice (task 100).
    done_overall, done_task = sigs.progress[2]
    assert done_task == 100.0
    assert 10.0 < done_overall < 11.0  # 5 + 1/16*90 ≈ 10.6
    # Track follows along for the row highlight; once per track.
    assert sigs.current_tracks == [1, 2]
    # The completion line ("Track 1 ripped …") fires track_completed(1) so the
    # GUI can mark that row done in the live Status column.
    assert sigs.completed_tracks == [1]
    # Both cyanrip progress forms — the bare "Ripping track N" read and the
    # "Ripping and encoding track N" combined pass — are labelled "Ripping" (one
    # honest verb; "Encoding" hid the disc read, which is the slow part). cyanrip's
    # own per-op ETA is NOT echoed (it resets every phase and is wildly wrong
    # early). No ETA suffix here because the test rip elapses <8s (the minimum
    # before we project one).
    # "of 16" comes from the "Disc tracks: 16" banner (parsed first), so the
    # user sees position at a glance — "track 1 of 16" — from the first line.
    assert any(s.startswith("Ripping track 1 of 16… 25%") for s in sigs.statuses)
    assert any(s.startswith("Ripping track 1 of 16… 75%") for s in sigs.statuses)
    assert not any("Encoding track" in s for s in sigs.statuses)
    assert any(s.startswith("Track 1 done") for s in sigs.statuses)
    # cyanrip's raw "(ETA 3m)" is never surfaced verbatim.
    assert not any("(ETA" in s for s in sigs.statuses)


def test_album_eta_is_self_computed_from_elapsed(
    qapp: QApplication, tmp_path: Path
) -> None:
    """We compute our OWN album ETA from elapsed ÷ fraction — stable and
    self-correcting — instead of capturing cyanrip's per-op ETA (which once
    logged '822h' at 0.01%)."""
    worker = RipWorker(_FakeBackend(handle=_FakeHandle(lines=[])), _params(tmp_path))
    # Not started yet → no estimate.
    assert worker._album_eta_text(50.0) == ""
    # Pretend the rip started 100s ago and is 50% done → ~100s remain.
    worker._started_monotonic = time.monotonic() - 100.0
    text = worker._album_eta_text(50.0)
    assert "left" in text and ("1m" in text or "2m" in text)
    # Too early (disc-scan band ≤5%) → suppressed.
    assert worker._album_eta_text(3.0) == ""
    # cyanrip's obsolete first-ETA capture is gone.
    assert not hasattr(worker, "estimated_seconds")


def test_the_plan_states_a_time_estimate_and_the_status_uses_it_early(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The operator's request (2026-10-05): an overall estimate up front, in the
    log too. With the drive's measured rate and every track's length known, the
    plan carries the figure; for the first seconds, before the live estimate can
    measure anything, the status line shows it."""
    from platterpus.read_rate import ReadRate

    params = replace(
        _params_with_lengths(tmp_path, [200_000, 400_000]),
        read_rate=ReadRate(1200.0, 600.0, 3),  # reads at 2.0x
    )
    worker = RipWorker(_FakeBackend(handle=_FakeHandle(lines=[])), params)
    lines: list[str] = []
    worker.log_line.connect(lines.append)
    worker.start_rip()
    planned = [line for line in lines if "Time estimate" in line]
    assert planned, f"no estimate in the plan: {lines[:12]}"
    # 600 s of audio at 2.0x is 300 s of reading, plus the overhead: 310 s, said
    # as the range the drive's own speed has (0.7 to 1.4 of it), and whose it is.
    assert "about 4m to 7m" in planned[0] and "2.0x" in planned[0], planned[0]
    assert "this drive's own speed" in planned[0], planned[0]
    assert worker.estimate_seconds == pytest.approx(300.0 + 10.0)

    worker._started_monotonic = time.monotonic() - 2.0
    worker._eta_pass_started = worker._started_monotonic
    early = worker._album_eta_text(3.0)
    assert "(estimated)" in early and "left" in early, early


def test_with_no_measured_rate_the_plan_says_why_there_is_no_estimate(
    qapp: QApplication, tmp_path: Path
) -> None:
    worker = RipWorker(
        _FakeBackend(handle=_FakeHandle(lines=[])),
        _params_with_lengths(tmp_path, [200_000, None]),
    )
    lines: list[str] = []
    worker.log_line.connect(lines.append)
    worker.start_rip()
    planned = [line for line in lines if "Time estimate" in line]
    assert planned and "not identified" in planned[0], planned
    assert worker.estimate_seconds is None
    worker._started_monotonic = time.monotonic() - 2.0
    assert worker._album_eta_text(3.0) == "", "an estimate appeared from nothing"


def test_coarsen_eta_seconds_buckets() -> None:
    from platterpus.workers.rip_worker import _coarsen_eta_seconds

    assert _coarsen_eta_seconds(3998) == 3900  # ≥1h → nearest 5 min
    assert _coarsen_eta_seconds(1234) == 1260  # ≥10 min → nearest 1 min
    assert _coarsen_eta_seconds(137) == 150  # ≥2 min → nearest 30 s
    assert _coarsen_eta_seconds(43) == 40  # <2 min → nearest 10 s


def test_album_eta_is_smoothed(qapp: QApplication, tmp_path: Path) -> None:
    """The displayed ETA is an EMA, so a swing in the raw projection only nudges
    it — it doesn't jump the whole way (real-user 'smooth it out')."""
    worker = RipWorker(_FakeBackend(handle=_FakeHandle(lines=[])), _params(tmp_path))
    worker._started_monotonic = time.monotonic() - 100.0
    worker._album_eta_text(50.0)  # seeds the EMA at ~100s
    seeded = worker._smoothed_remaining_s
    assert seeded is not None
    # A pass that suddenly implies a much larger remaining shouldn't yank the
    # smoothed value all the way there.
    #
    # **THE STIMULUS CHANGED, NOT THE PROPERTY.** This used to jump 50% -> 10%, a
    # 40-POINT DROP. That is now classified as a pass RESTART (the auto-fix re-rip
    # is a second cyanrip invocation reporting progress from zero), which correctly
    # clears the estimate instead of blending two scales — so the old stimulus no
    # longer exercises smoothing at all. The sawtooth the EMA actually exists for is
    # FORWARD: the bar creeps a hair while time passes, so the projected remaining
    # balloons. That is what is fed here. The restart path has its own test
    # (`test_a_rerip_restarting_progress_resets_the_rate_estimate`), so both
    # behaviours are covered rather than one masking the other.
    worker._started_monotonic -= 800.0  # 900s elapsed at ~50% => raw ~900s
    worker._album_eta_text(50.001)
    assert worker._smoothed_remaining_s < 0.5 * (seeded + 900)


def test_eta_rebaselines_per_pass_not_whole_rip(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Regression (#21): the overall-progress fraction resets to 0 at the start
    of every pass, so the album ETA must measure elapsed from THIS pass's start.
    Measuring from the whole-rip start on pass 2+ divided a large elapsed by a
    tiny fresh fraction and projected a wildly inflated 'time left'."""
    worker = RipWorker(_FakeBackend(handle=_FakeHandle(lines=[])), _params(tmp_path))
    now = time.monotonic()
    worker._started_monotonic = now - 1000.0  # pass 1 ran ~1000s

    # A new pass begins: the reset drops the stale smoothing and re-baselines.
    worker._smoothed_remaining_s = 9999.0
    worker._reset_pass_progress()
    assert worker._smoothed_remaining_s is None

    # 20s into pass 2, at 10% of THIS pass's bar.
    worker._eta_pass_started = now - 20.0
    text = worker._album_eta_text(10.0)

    # Per-pass: raw = 20 * 0.9/0.1 = 180s (~3 min). The whole-rip baseline would
    # have given 1000 * 0.9/0.1 = 9000s (2.5h) — the inflation this fixes.
    assert "left" in text
    assert worker._smoothed_remaining_s is not None
    assert worker._smoothed_remaining_s < 600  # minutes, not the ~9000s inflation


def test_album_eta_uses_recent_rate_not_scan_biased_average(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression (real hardware, 2026-07-02): the disc-scan phase (first ~5%) and
    the disc's inner tracks read ~10-15x faster than the bulk, so averaging the
    rate from zero made the EARLY ETA absurdly low — at 5% done / 14s in it said
    "~4m left" with 58m to go. The ETA now projects from a trailing-window rate,
    so it tracks reality once real ripping is under way instead of being dominated
    by the fast start."""
    import platterpus.workers.rip_worker as rw

    clock = {"t": 0.0}
    monkeypatch.setattr(rw.time, "monotonic", lambda: clock["t"])
    worker = RipWorker(_FakeBackend(handle=_FakeHandle(lines=[])), _params(tmp_path))
    worker._started_monotonic = 0.0
    worker._eta_pass_started = 0.0

    # A fast scan (0→5% in 10s) then a steady 1%-per-40s audio read.
    def frac_at(elapsed: float) -> float:
        if elapsed <= 10.0:
            return 0.05 * (elapsed / 10.0)
        return 0.05 + (elapsed - 10.0) * 0.00025

    for elapsed in range(10, 220, 10):
        clock["t"] = float(elapsed)
        worker._album_eta_text(frac_at(float(elapsed)) * 100.0)

    smoothed = worker._smoothed_remaining_s
    assert smoothed is not None
    # At elapsed=210s / 10% done, the read rate is 0.00025 frac/s, so ~3600s truly
    # remain (total ≈ 10s scan + 0.95/0.00025 = 3810s). The OLD from-zero average
    # would have projected 210*(0.9/0.1) = 1890s — roughly half of reality, the
    # scan-biased error this fixes. The windowed estimate must track the truth.
    assert 2800 < smoothed < 4400, smoothed
    assert smoothed > 2500  # decisively above the ~1890s scan-biased cumulative


def test_album_eta_reports_stall_when_progress_flatlines(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression (real hardware: the Roots track-18 read hung for HOURS while the
    on-screen ETA still counted down "~4h left"). When the album fraction stops
    clearing a meaningful forward step for the stall threshold — even if it crawls
    a hair — the ETA must say the drive is STALLED, not show a misleading
    countdown."""
    import platterpus.workers.rip_worker as rw

    clock = {"t": 0.0}
    monkeypatch.setattr(rw.time, "monotonic", lambda: clock["t"])
    worker = RipWorker(_FakeBackend(handle=_FakeHandle(lines=[])), _params(tmp_path))
    worker._started_monotonic = 0.0
    worker._eta_pass_started = 0.0

    # Establish real forward progress at 50%.
    clock["t"] = 10.0
    first = worker._album_eta_text(50.0)
    assert "left" in first and "stalled" not in first

    # Now the read only crawls — +0.001% per tick, never clearing the 0.5% step —
    # for longer than the stall threshold. The timer must NOT reset on the crawl.
    text = ""
    for i in range(1, 30):
        clock["t"] = 10.0 + i * 10.0
        text = worker._album_eta_text(50.0 + i * 0.001)
    assert "stalled" in text
    assert "left" not in text  # no misleading countdown while stuck


def test_album_eta_recovers_after_stall_clears(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once the drive gets past the hard-to-read spot and the bar jumps forward
    again, the ETA returns to a normal estimate — the stall message is transient,
    not sticky."""
    import platterpus.workers.rip_worker as rw

    clock = {"t": 0.0}
    monkeypatch.setattr(rw.time, "monotonic", lambda: clock["t"])
    worker = RipWorker(_FakeBackend(handle=_FakeHandle(lines=[])), _params(tmp_path))
    worker._started_monotonic = 0.0
    worker._eta_pass_started = 0.0

    clock["t"] = 10.0
    worker._album_eta_text(50.0)
    clock["t"] = 10.0 + rw._ETA_STALL_THRESHOLD_S + 1.0
    assert "stalled" in worker._album_eta_text(50.02)  # stuck

    # Real progress resumes (bar jumps past the 0.5% step): back to a countdown.
    clock["t"] = clock["t"] + 30.0
    recovered = worker._album_eta_text(60.0)
    assert "stalled" not in recovered
    assert "left" in recovered


def test_slow_but_advancing_read_is_not_flagged_stalled(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A merely-slow drive that still makes real forward progress each tick must
    NEVER be mislabelled 'stalled' — only a genuine hang crosses the threshold.
    Guards against a false alarm scaring the user on a healthy (if slow) rip."""
    import platterpus.workers.rip_worker as rw

    clock = {"t": 0.0}
    monkeypatch.setattr(rw.time, "monotonic", lambda: clock["t"])
    worker = RipWorker(_FakeBackend(handle=_FakeHandle(lines=[])), _params(tmp_path))
    worker._started_monotonic = 0.0
    worker._eta_pass_started = 0.0

    # Advance 0.6% every 10s — clears the 0.5% step each tick — for well past the
    # stall threshold. Never a stall.
    text = ""
    for i in range(1, 40):
        clock["t"] = float(i * 10)
        text = worker._album_eta_text(min(99.0, 10.0 + i * 0.6))
    assert "stalled" not in text
    assert "left" in text


def test_stall_is_logged_once_on_entry_and_recovery_is_logged(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A stall must be RECORDED (log.txt + the report's embedded debug log), not
    just shown on the transient status line — the maintainer's "show up in either
    the log or json file". It's logged exactly once on entry (a warning), and the
    recovery is logged too; it does not re-log on every stuck tick."""
    import logging

    import platterpus.workers.rip_worker as rw

    clock = {"t": 0.0}
    monkeypatch.setattr(rw.time, "monotonic", lambda: clock["t"])
    worker = RipWorker(_FakeBackend(handle=_FakeHandle(lines=[])), _params(tmp_path))
    worker._started_monotonic = 0.0
    worker._eta_pass_started = 0.0

    clock["t"] = 10.0
    worker._album_eta_text(50.0)

    with caplog.at_level(logging.INFO, logger="platterpus.workers.rip_worker"):
        # Several stuck ticks past the threshold — the warning must appear ONCE.
        for i in range(1, 20):
            clock["t"] = 10.0 + rw._ETA_STALL_THRESHOLD_S + i * 5.0
            worker._album_eta_text(50.0 + i * 0.001)
        stall_warnings = [
            r for r in caplog.records if "stalled" in r.getMessage().lower()
        ]
        assert len(stall_warnings) == 1
        assert stall_warnings[0].levelno == logging.WARNING

        # Real progress resumes → a recovery line is logged.
        clock["t"] = clock["t"] + 30.0
        worker._album_eta_text(60.0)
        assert any("recovered from stall" in r.getMessage() for r in caplog.records)


def _params_with_lengths(tmp_path: Path, lengths_ms: list[int | None]) -> RipParameters:
    """RipParameters carrying MB per-track durations (1-based) for the ETA weighting."""
    tracks = tuple(
        TrackTag(number=i, title=f"T{i}", length_ms=ln)
        for i, ln in enumerate(lengths_ms, start=1)
    )
    return _params(tmp_path, metadata=RipMetadata(tracks=tracks))


def test_overall_bar_is_duration_weighted_when_lengths_known(
    qapp: QApplication, tmp_path: Path
) -> None:
    """With per-track durations, a track's slice of the 5-95% read band is sized by
    its real length — a long track is a bigger slice — so the bar advances with
    audio position (and thus ~wall-clock), which is what stops the ETA oscillating.
    """
    # Tracks 1min / 2min / 1min (total 4min). Track 2 is half the disc.
    worker = RipWorker(
        _FakeBackend(handle=_FakeHandle(lines=[])),
        _params_with_lengths(tmp_path, [60_000, 120_000, 60_000]),
    )
    worker._total_tracks = 3

    # End of track 1 (task=100): duration-weighted = 5 + (60/240)*90 = 27.5,
    # NOT the equal-slice 5 + (1/3)*90 = 35.
    assert worker._overall_from_track(1, 100.0) == pytest.approx(27.5)
    # End of track 2: 5 + (180/240)*90 = 72.5 (equal-slice would be 65).
    assert worker._overall_from_track(2, 100.0) == pytest.approx(72.5)
    # End of the last track always reaches the full read band (95%).
    assert worker._overall_from_track(3, 100.0) == pytest.approx(95.0)
    # Mid track 2 (50%): 5 + (60 + 60)/240*90 = 50.0.
    assert worker._overall_from_track(2, 50.0) == pytest.approx(50.0)


def test_overall_bar_falls_back_to_equal_slices_without_lengths(
    qapp: QApplication, tmp_path: Path
) -> None:
    """No metadata (unknown disc) → equal-per-track slices, exactly today's
    behaviour. The weighting is a best-effort refinement, never a dependency."""
    worker = RipWorker(_FakeBackend(handle=_FakeHandle(lines=[])), _params(tmp_path))
    worker._total_tracks = 3
    assert worker._track_ms == {}  # nothing to weight with
    assert worker._overall_from_track(1, 100.0) == pytest.approx(35.0)  # 5 + 1/3*90
    assert worker._overall_from_track(2, 0.0) == pytest.approx(35.0)


def test_overall_bar_ignores_incomplete_lengths(
    qapp: QApplication, tmp_path: Path
) -> None:
    """If ANY track is missing a (positive) duration, the whole weighting is
    dropped — a partial weight would be worse than honest equal slices."""
    worker = RipWorker(
        _FakeBackend(handle=_FakeHandle(lines=[])),
        _params_with_lengths(tmp_path, [60_000, None, 60_000]),  # track 2 unknown
    )
    worker._total_tracks = 3
    assert worker._track_ms == {}  # refused to build a partial map
    assert worker._overall_from_track(1, 100.0) == pytest.approx(35.0)  # equal-slice


def test_eta_trace_records_both_estimates_speed_and_clock(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The 'for posterity' trace samples pair the PC clock with BOTH estimates
    and the read speed in effect (raw material for a future ETA model)."""
    worker = RipWorker(_FakeBackend(handle=_FakeHandle(lines=[])), _params(tmp_path))
    worker._started_monotonic = time.monotonic() - 100.0
    worker._current_read_speed = 8
    worker._last_cyanrip_eta = "49m"

    worker._album_eta_text(50.0)

    trace = worker.eta_trace
    assert len(trace) == 1
    s = trace[0]
    assert s["read_speed"] == 8
    assert s["cyanrip_eta"] == "49m"
    assert isinstance(s["our_eta_seconds"], int) and s["our_eta_seconds"] > 0
    assert s["at"] and "T" in s["at"]  # an ISO wall-clock timestamp
    assert s["overall_percent"] == 50.0


def test_cyanrip_eta_stripped_from_forwarded_log(
    qapp: QApplication, tmp_path: Path
) -> None:
    """cyanrip's own 'ETA - …' is scrubbed from the forwarded log line so it
    can't contradict our smoothed album ETA in the status."""
    handle = _FakeHandle(
        lines=[
            "Disc tracks:    1",
            "Ripping and encoding track 1, progress - 50.00%, ETA - 49m",
        ],
        exit_code=0,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    progress_lines = [ln for ln in sigs.log_lines if "progress - 50.00%" in ln]
    assert progress_lines, "the progress line should be forwarded"
    assert all("ETA" not in ln for ln in progress_lines)  # cyanrip ETA stripped
    # …and cyanrip's ETA was still captured for the posterity trace.
    assert worker._last_cyanrip_eta == "49m"


def test_stripping_cyanrip_eta_keeps_the_error_count(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Only the ETA clause is scrubbed: a redraw's `, errors - N`, which
    follows it, stays in the forwarded line. The pattern used to match to the
    end of the line, so the log pane never showed the running error count
    (the fork's round 42 lap 1 S25)."""
    handle = _FakeHandle(
        lines=[
            "Disc tracks:    1",
            "Ripping and encoding track 1, progress - 50.00%, ETA - 49m, errors - 2",
        ],
        exit_code=0,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    progress_lines = [ln for ln in sigs.log_lines if "progress - 50.00%" in ln]
    assert progress_lines, "the progress line should be forwarded"
    assert all("ETA" not in ln for ln in progress_lines)
    assert all(ln.endswith(", errors - 2") for ln in progress_lines), progress_lines


def test_progress_redraws_are_rate_limited_in_the_log(
    qapp: QApplication, tmp_path: Path
) -> None:
    """A flood of cyanrip progress redraws must NOT each hit the log pane — that
    flood (one expensive text-append per redraw) starved repaints and blacked out
    the window when overlapped (real-user report, 2026-06-27). Processed in a
    tight loop (well under the 0.1s window), only the first redraw is logged;
    the bar signal stays unthrottled so progress still moves smoothly."""
    handle = _FakeHandle(
        lines=[
            "Ripping track 1, progress - 10.00%",
            "Ripping track 1, progress - 11.00%",
            "Ripping track 1, progress - 12.00%",
            "Ripping track 1, progress - 13.00%",
        ],
        exit_code=0,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    # Only the first redraw reaches the log pane (the rest are within 0.1s).
    # The ripper's lines only: our own plan names the output folder, and pytest
    # names that folder after this test, "progress" and all.
    ripper = _ripper_lines(sigs.log_lines)
    assert len([line for line in ripper if "progress" in line]) == 1
    # …but every redraw still moved the progress bar (cheap, unthrottled) —
    # all four task percentages, plus the final 100% emitted after the loop.
    assert [task for _, task in sigs.progress] == [10.0, 11.0, 12.0, 13.0, 100.0]


def test_non_progress_lines_are_never_throttled(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The rate limit applies ONLY to progress redraws — ordinary log lines
    (errors, phase markers) must always reach the pane, even back-to-back."""
    handle = _FakeHandle(lines=["one", "two", "three", "four"], exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    assert _ripper_lines(sigs.log_lines) == ["one", "two", "three", "four"]


def test_cyanrip_progress_without_disc_total_keeps_task_bar_moving(
    qapp: QApplication, tmp_path: Path
) -> None:
    """If the 'Disc tracks:' line was missed, the overall bar can't be
    computed — but the task bar must still track the percentage."""
    handle = _FakeHandle(
        lines=["Ripping track 3, progress - 50.00%"],
        exit_code=0,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    overall, task = sigs.progress[0]
    assert task == 50.0
    assert overall == 5.0  # banded floor, no regression to 0


def test_metadata_param_forwarded_to_backend(
    qapp: QApplication, tmp_path: Path
) -> None:
    """RipParameters.metadata (the GUI's tag snapshot) must reach the
    backend so cyanrip can be fed -a/-t."""
    from platterpus.adapters.rip_backend import RipMetadata, TrackTag

    meta = RipMetadata(album_title="X", tracks=(TrackTag(1, "One", "A"),))
    handle = _FakeHandle(lines=[], exit_code=0)
    backend = _FakeBackend(handle=handle)
    worker = RipWorker(backend, _params(tmp_path, metadata=meta))

    worker.start_rip()

    assert backend.rip_calls[0]["metadata"] == meta


def test_finished_reports_failure_on_nonzero_exit(
    qapp: QApplication, tmp_path: Path
) -> None:
    handle = _FakeHandle(lines=[], exit_code=1)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    assert sigs.finished[0][0] is False


def test_needs_unknown_retry_set_on_no_metadata_abort(
    qapp: QApplication, tmp_path: Path
) -> None:
    """A known rip that aborts for lack of online metadata flags a heal."""
    handle = _FakeHandle(
        lines=[
            "Reading TOC 100 %",
            "WARNING: network error: (NetworkError(),)",
            "CRITICAL: unable to retrieve disc metadata, --unknown argument not passed",
        ],
        exit_code=1,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path, unknown=False))
    worker.start_rip()
    assert worker.needs_unknown_retry is True


def test_no_unknown_retry_when_already_unknown(
    qapp: QApplication, tmp_path: Path
) -> None:
    """An already-unknown rip never asks to heal (nothing better to retry)."""
    handle = _FakeHandle(
        lines=["CRITICAL: unable to retrieve disc metadata, --unknown ..."],
        exit_code=1,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path, unknown=True))
    worker.start_rip()
    assert worker.needs_unknown_retry is False


def test_no_unknown_retry_on_clean_rip(qapp: QApplication, tmp_path: Path) -> None:
    handle = _FakeHandle(lines=["Reading TOC 100 %"], exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    assert worker.needs_unknown_retry is False


def test_failure_hint_set_on_track_giveup(qapp: QApplication, tmp_path: Path) -> None:
    """An unreadable track yields an actionable hint, not a bare failure."""
    handle = _FakeHandle(
        lines=["giving up on track 3 after 5 times"],
        exit_code=1,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    assert "Track 3" in worker.failure_hint
    # Actionable, backend-neutral advice (no stale "Keep going" setting, which
    # was removed with the previous backend, and no false >587 cd-paranoia claim).
    assert "scratched or dirty" in worker.failure_hint


def test_a_giveup_line_does_not_overwrite_the_rippers_own_fatal(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The branch above this one is commented "first error wins" — and this branch
    assigned unconditionally, so a verbatim cyanrip fatal matched ONE LINE EARLIER
    was replaced by canned "clean the disc" advice. The comment described a rule the
    code did not implement here. The tool's own sentence now leads and the advice
    follows, so neither is lost.
    """
    handle = _FakeHandle(
        lines=[
            # A REAL cyanrip format string, taken from the generated inventory —
            # not one I invented, which would test the fixture rather than the matcher.
            "Unable to read track 3 subchannel info!",
            "giving up on track 3 after 5 times",
        ],
        exit_code=1,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()

    hint = worker.failure_hint
    # The ripper's own words, first.
    assert hint.startswith("Unable to read track 3 subchannel info!")
    # And the actionable advice is still there, appended rather than substituted.
    assert "scratched or dirty" in hint


def test_no_failure_hint_on_clean_rip(qapp: QApplication, tmp_path: Path) -> None:
    handle = _FakeHandle(lines=["Reading TOC 100 %"], exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    assert worker.failure_hint == ""


# --- Progress parsing -----------------------------------------------------


def test_progress_two_tier_overall_monotonic_and_task_resets(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Overall bar moves forward across the whole rip; the task bar
    tracks the current operation and resets per phase (T32 feedback:
    "bar goes by track; want an overall bar and a task bar")."""
    handle = _FakeHandle(
        lines=[
            "Reading TOC  50 %",  # scan → 0-5% band
            "Reading table  100 %",
            "Reading track 1 of 2 (1 of 9) ...  50 %",  # track → 5-95% band
            "Verifying track 1 of 2 (3 of 9) ... 100 %",
            "Reading track 2 of 2 (1 of 9) ...  50 %",
            "Getting length of audio track (2 of 2) ... 100 %",  # 95-100%
        ],
        exit_code=0,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    overalls = [o for o, _ in sigs.progress]
    tasks = [t for _, t in sigs.progress]
    # Overall is monotonic non-decreasing and ends at 100 (success peg).
    assert overalls == sorted(overalls)
    assert overalls[-1] == 100.0
    # Disc scan occupied the low band before any track work.
    assert sigs.progress[0] == (2.5, 50.0)
    assert sigs.progress[1] == (5.0, 100.0)
    # The task bar reset back down when a new operation started.
    assert 50.0 in tasks and 100.0 in tasks


def test_emits_current_track_once_per_new_track(
    qapp: QApplication, tmp_path: Path
) -> None:
    """current_track fires once when the ripper moves to a new track — not on
    every per-percent line for the same track — so the GUI can follow the
    rip by highlighting the active row."""
    handle = _FakeHandle(
        lines=[
            "Reading TOC  100 %",  # no track yet
            "Reading track 1 of 3 (1 of 9) ...  10 %",  # → track 1
            "Reading track 1 of 3 (1 of 9) ...  90 %",  # same track, no re-emit
            "Verifying track 1 of 3 (3 of 9) ... 100 %",  # still track 1
            "Reading track 2 of 3 (1 of 9) ...  50 %",  # → track 2
            "Reading track 3 of 3 (1 of 9) ...  50 %",  # → track 3
        ],
        exit_code=0,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    # One emission per distinct track, in order; no duplicate for track 1.
    assert sigs.current_tracks == [1, 2, 3]


def test_progress_for_ignores_lines_without_usable_percent(
    qapp: QApplication, tmp_path: Path
) -> None:
    worker = RipWorker(_FakeBackend(handle=_FakeHandle([], 0)), _params(tmp_path))
    # Encode/tag sub-phases carry no meaningful percent → no progress emit
    # (the status label covers them; the task bar holds its last value).
    assert worker._progress_for("Encoding track to FLAC (5 of 9) ...   0 %") is None
    assert worker._progress_for("INFO: CRCs match") is None
    assert worker._progress_for("") is None


# --- Status / phase descriptions ------------------------------------------


def test_describe_activity_recognizes_disc_scan() -> None:
    assert _describe_activity("Reading TOC  50 %") == "Reading disc TOC… 50%"
    assert _describe_activity("Reading table  12 %") == "Reading disc table… 12%"


def test_describe_activity_recognizes_track_phases() -> None:
    assert (
        _describe_activity("Reading track 3 of 16 (1 of 9) ...  42 %")
        == "Reading track 3 of 16… 42%"
    )
    assert (
        _describe_activity("Verifying track 3 of 16 (3 of 9) ... 100 %")
        == "Verifying track 3 of 16… 100%"
    )


def test_describe_activity_recognizes_named_subphases() -> None:
    assert (
        _describe_activity("Encoding track to FLAC (5 of 9) ...   0 %")
        == "Encoding to FLAC…"
    )
    assert (
        _describe_activity("Getting length of audio track (1 of 16) ... 100 %")
        == "Checking track 1 of 16…"
    )


def test_describe_activity_cyanrip_shows_track_x_of_y_when_total_known() -> None:
    # When the worker knows the disc's track count it renders "of M" so the user
    # sees position at a glance ("track 12 of 17"). Real cyanrip progress line.
    line = "Ripping and encoding track 12, progress - 42.37%, ETA - 3m, errors - 0"
    assert _describe_activity(line, 17) == "Ripping track 12 of 17… 42%"


def test_describe_activity_cyanrip_omits_total_when_unknown() -> None:
    # With no known total (0 — e.g. before the disc banner on an unknown disc) we
    # omit "of M" rather than show a wrong count. Default keeps old callers happy.
    line = "Ripping track 3, progress - 7.00%"
    assert _describe_activity(line, 0) == "Ripping track 3… 7%"
    assert _describe_activity(line) == "Ripping track 3… 7%"


def test_describe_activity_returns_none_for_unrelated_lines() -> None:
    assert _describe_activity("INFO: CRCs match") is None
    assert _describe_activity("") is None


def test_status_signal_fires_for_disc_scan_phase(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The pre-track disc scan must drive the status so the GUI doesn't
    look frozen on "Starting rip…" (T32 feedback)."""
    statuses: list[str] = []
    handle = _FakeHandle(
        lines=[
            "Reading TOC  50 %",
            "Reading table  10 %",
            "Reading track 1 of 16 (1 of 9) ...  20 %",
        ],
        exit_code=0,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.status.connect(statuses.append)

    worker.start_rip()

    assert "Reading disc TOC… 50%" in statuses
    assert "Reading disc table… 10%" in statuses
    assert "Reading track 1 of 16… 20%" in statuses


def test_status_signal_deduplicates_repeated_phase(
    qapp: QApplication, tmp_path: Path
) -> None:
    handle = _FakeHandle(
        lines=["Encoding track to FLAC (5 of 9) ...   0 %"] * 3,
        exit_code=0,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    statuses: list[str] = []
    worker.status.connect(statuses.append)

    worker.start_rip()

    assert statuses == ["Encoding to FLAC…"]


# --- Error paths ----------------------------------------------------------


def test_rip_error_on_start_emits_error_and_finished_false(
    qapp: QApplication, tmp_path: Path
) -> None:
    backend = _FakeBackend()
    backend.raise_on_rip(RipError("device busy"))
    worker = RipWorker(backend, _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    assert sigs.errors == ["device busy"]
    assert sigs.finished == [(False, "")]


def test_unexpected_exception_on_start_emits_error(
    qapp: QApplication, tmp_path: Path
) -> None:
    backend = _FakeBackend()
    backend.raise_on_rip(RuntimeError("kaboom"))
    worker = RipWorker(backend, _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    assert len(sigs.errors) == 1
    assert "kaboom" in sigs.errors[0]
    assert sigs.finished == [(False, "")]


# --- Cancellation ---------------------------------------------------------


def test_cancel_before_start_stops_the_subprocess_once_it_exists(
    qapp: QApplication, tmp_path: Path
) -> None:
    """A cancel that lands during rip() startup — before the handle is set —
    must still stop the subprocess. cancel() can only flip the flag then (it
    finds _handle is None); start_rip re-checks the flag after it has the
    handle and cancels it. Regression for the startup-window race where the
    flag was set but the subprocess kept running and wait() blocked on it."""
    handle = _FakeHandle(lines=["one", "two"], exit_code=-15)
    backend = _FakeBackend(handle=handle)
    worker = RipWorker(backend, _params(tmp_path))

    # Cancel before start: the handle isn't set yet, so only the flag is set.
    worker.cancel()
    assert handle.terminate_calls == 0

    worker.start_rip()  # gets the handle, sees the flag, and stops the rip

    # The subprocess was terminated (non-blocking SIGTERM), not the blocking
    # cancel() — a GUI-thread cancel must never wait.
    #
    # `== 1`, and the count IS what this test is about now. This assertion used to
    # read `>= 1`, with a comment blessing the double-terminate as deliberate
    # because "SIGTERM is idempotent and free". It is idempotent for `Popen` and
    # NOT for cyanrip, whose second-signal branch is `_exit(1)` — no `atexit`, so
    # no completion footer and no FUN512 checksum. See
    # `test_cancel_sends_exactly_one_sigterm`: the loosened assertion is what let
    # the defect through, so tightening it is part of the fix.
    assert handle.terminate_calls == 1
    assert handle.cancel_calls == 0, (
        "the blocking cancel() ran on a path that must stay non-blocking — it is "
        "only reached when a bounded wait has already timed out."
    )


def test_cancel_after_start_forwards_to_handle(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The normal path: with the handle set, cancel() forwards to it."""
    handle = _FakeHandle(lines=["one", "two"], exit_code=0)
    backend = _FakeBackend(handle=handle)
    worker = RipWorker(backend, _params(tmp_path))

    worker.start_rip()  # no cancel → completes; the startup re-check is a no-op
    assert handle.terminate_calls == 0

    worker.cancel()  # handle exists now → forwarded (non-blocking terminate)
    assert handle.terminate_calls == 1
    assert handle.cancel_calls == 0


def test_a_ripper_that_will_not_exit_is_reaped_instead_of_waited_on_forever(
    qapp: QApplication, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Regression: the rip worker used to end with a bare `self._handle.wait()`.

    The read loop does not always run to EOF — on cancel it `break`s — so the
    ripper's stdout pipe stops being drained while the ripper may still be writing.
    A pipe holds ~64 KiB; once full the child blocks in `write()`, never exits, and
    an unbounded `wait()` never returns. It waits on the rip worker's own thread,
    so that thread never finishes and gets abandoned at shutdown.

    `never_exits=True` is the fake being honest about that: it raises if asked to
    wait with no timeout at all, and otherwise times out the way the real call
    would. The worker must bound the wait and then escalate.
    """
    handle = _FakeHandle(lines=["one", "two"], exit_code=0, never_exits=True)
    backend = _FakeBackend(handle=handle)
    worker = RipWorker(backend, _params(tmp_path))

    with caplog.at_level("WARNING"):
        worker.start_rip()  # must return, not hang

    # Bounded: a real timeout was passed, not None.
    assert handle.wait_timeouts, "wait() was never called"
    assert all(t is not None for t in handle.wait_timeouts), (
        f"wait() was called with no timeout: {handle.wait_timeouts}. That is the "
        "deadlock — an undrained pipe means the child never exits."
    )
    # Escalated to the SIGTERM→SIGKILL group kill, which is what actually ends the
    # writer and so what actually breaks the deadlock.
    assert handle.cancel_calls == 1, (
        "the wait timed out but RipHandle.cancel() was not called, so nothing "
        "escalated — the ripper keeps holding the drive."
    )
    # And it said so, loudly enough to appear in a bug report.
    assert any("escalating to SIGTERM/SIGKILL" in r.message for r in caplog.records), (
        f"no diagnostic logged; records were {[r.message for r in caplog.records]}"
    )


def test_a_ripper_that_survives_sigkill_is_reported_not_hung(
    qapp: QApplication, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The new state the fix creates: `cancel()` can now return None.

    A reader wedged in a drive ioctl sits in uninterruptible sleep where not even
    SIGKILL lands, so the escalation itself can fail to reap. That must be a logged,
    unsuccessful rip — never a hang, and never a silent success.
    """
    handle = _FakeHandle(
        lines=["one"], exit_code=0, never_exits=True, cancel_returns=None
    )
    backend = _FakeBackend(handle=handle)
    worker = RipWorker(backend, _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    with caplog.at_level("ERROR"):
        worker.start_rip()

    assert handle.cancel_calls == 1
    assert sigs.finished, "the worker never reported a result"
    assert sigs.finished[-1][0] is False, (
        "an unreapable ripper was reported as a SUCCESSFUL rip — exit code None "
        "must never compare equal to 0."
    )
    assert any("even after SIGKILL" in r.message for r in caplog.records)


class _NativeCyanripHandle(_FakeHandle):
    """A native cyanrip cancelled in the middle of a long read.

    No Distrobox wrapper: the process the worker spawned and signals IS cyanrip.
    Its handler prints the stop notice at once, so the read loop breaks, but it
    stops only when the read in hand returns (54 s on 2026-10-04), so ``wait()``
    times out (``never_exits``). Records what the worker says its signal reached,
    from inside the rip, where the window's rescue would read it.
    """

    def __init__(self) -> None:
        super().__init__(lines=(), never_exits=True, cancel_returns=-9)
        self.worker: RipWorker | None = None
        self.reach_mid_rip: object = "never read"

    def log_lines(self):  # type: ignore[no-untyped-def]
        yield "Ripping and encoding track 18, progress - 61.20%"
        assert self.worker is not None
        self.worker.cancel()
        self.reach_mid_rip = self.worker.stop_signal_reach()
        yield "\r"
        yield "Trying to quit"


def test_a_native_cyanrip_gets_SIGKILL_after_the_grace_and_never_a_second_SIGTERM(
    qapp: QApplication, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The fork's round 30 lap 9 S28, at the door it did not name.

    The reap's escalation is ``RipHandle.cancel()``: SIGTERM, then SIGKILL. On a
    native install the process we signalled at the cancel is cyanrip itself, so
    that SIGTERM was its SECOND, and cyanrip ``_exit()``s on a second signal with
    no footer (``cyanrip@174a134:src/cyanrip_main.c:1216-1221``). It was sent 15 s
    after the read loop broke, well inside a 54 s read. Now the reap waits until
    ``READER_TERM_GRACE_S`` after our signal, then SIGKILLs alone.
    """
    from platterpus import drive_control

    handle = _NativeCyanripHandle()
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    handle.worker = worker
    before = time.monotonic()
    with caplog.at_level("WARNING"):
        worker.start_rip()

    assert handle.signals.count("TERM") == 1, (
        f"the native cyanrip was sent {handle.signals}: a second SIGTERM makes it "
        "exit at once with no log footer"
    )
    assert handle.signals == ["TERM", "KILL"], handle.signals
    assert handle.cancel_calls == 0 and handle.kill_calls == 1
    # The wait before the SIGKILL ran to the grace, measured from our signal.
    longest = max(t for t in handle.wait_timeouts if t is not None)
    assert longest >= drive_control.READER_TERM_GRACE_S - (time.monotonic() - before), (
        f"the reap gave a signalled cyanrip {longest:.1f}s, not the "
        f"{drive_control.READER_TERM_GRACE_S:.0f}s grace: {handle.wait_timeouts}"
    )
    assert any("no second SIGTERM" in r.message for r in caplog.records), [
        r.message for r in caplog.records
    ]


def test_stop_signal_reach_names_the_signalled_process_only_while_it_runs(
    qapp: QApplication, tmp_path: Path
) -> None:
    """What the window's rescue and shutdown stop read to spare a native cyanrip.

    Mid-rip, after the cancel: the PID and process group the SIGTERM went to, and
    when. Before any signal, and once the process is reaped (its PID could then be
    reused), nothing.
    """
    from platterpus import drive_control

    handle = _NativeCyanripHandle()
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    handle.worker = worker
    assert worker.stop_signal_reach() is None, "nothing has been signalled yet"
    worker.start_rip()

    reach = handle.reach_mid_rip
    assert isinstance(reach, drive_control.SignalledRipper), reach
    assert reach.pid == handle.pid and reach.pgid == handle.pid, reach

    handle.returncode = -9  # what the real handle reports once SIGKILL reaped it
    assert worker.stop_signal_reach() is None, (
        "a reaped process's PID can be reused, so it must not be named"
    )
    # A later pass is a new handle that has had no signal of ours.
    worker._handle = _FakeHandle()  # type: ignore[assignment]  # the next pass
    assert worker.stop_signal_reach() is None


class _CancellingHandle(_FakeHandle):
    """Yields real lines, then cancels the worker mid-stream and speaks again.

    Stands in for cyanrip's signal handler, whose first act is a single
    ``write(2)`` of ``"\\r\\nTrying to quit\\n"`` — so the first line the read loop
    sees after the cancel is the **blank terminator** of the progress redraw that
    was mid-line, and the actual message is the one after it.

    A plain list-of-lines fake cannot express this test: the flag has to flip
    *during* iteration, at a known point, with output still to come. This is the
    fixture-starts-in-the-end-state trap (`CLAUDE.md`) — a fake that is cancelled
    before it ever yields cannot see a line be dropped.
    """

    def __init__(self) -> None:
        super().__init__(lines=(), exit_code=1)
        self.worker: RipWorker | None = None

    def log_lines(self):  # type: ignore[no-untyped-def]
        yield "cyanrip 0.9.4 (platterpus-fork-gTEST)"
        yield "Ripping and encoding track 1, progress - 39.60%"
        assert self.worker is not None
        self.worker.cancel()
        # cyanrip's handler output, split the way a line iterator splits it.
        yield "\r"
        yield "Trying to quit"
        yield "never reached — the loop must leave after the last words"


def test_cancel_sends_exactly_one_sigterm(qapp: QApplication, tmp_path: Path) -> None:
    """ONE signal per cancel. A second one destroys the ripper's log.

    ``Popen.terminate()`` is idempotent, so three call sites in the worker each
    sent their own on the reasoning that a repeat is free. **cyanrip's handler is
    not idempotent**: its second-signal branch is
    ``SIG_WRITE_LIT("Force quitting"); _exit(1)`` — an escape hatch for a user
    hammering Ctrl-C. ``_exit`` runs no ``atexit``, so the ripper writes neither
    the completion footer nor the FUN512 checksum and the log it leaves is an
    unverifiable fragment.

    Measured on the real code path (a real subprocess, the real ``RipHandle``,
    real ``killpg``) at **0.445 ms** between the two signals — which is not an
    impatient human by any reading. It cost the 2026-08-24 rig run's cancelled rip
    its whole verifiable log, and we spent a handshake round attributing the
    damage to the ripper (fork round 14 §D; `docs/testing.md` §5.ay).
    """
    # Path 1: cancel lands during the startup window (no handle yet), so the
    # startup re-check sends the only signal and the reap must not add one.
    handle = _FakeHandle(lines=["a", "b"], exit_code=1)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.cancel()
    worker.start_rip()
    assert handle.terminate_calls == 1, (
        f"a cancelled rip signalled the ripper {handle.terminate_calls}x; cyanrip "
        "treats the second signal as 'force quit' and skips writing its log's "
        "completion footer and checksum"
    )

    # Path 2: cancel lands mid-stream, which is what a user clicking Cancel does.
    mid = _CancellingHandle()
    worker2 = RipWorker(_FakeBackend(handle=mid), _params(tmp_path))
    mid.worker = worker2
    worker2.start_rip()
    assert mid.terminate_calls == 1, (
        f"a mid-stream cancel signalled the ripper {mid.terminate_calls}x"
    )


def test_cancel_keeps_the_rippers_last_words(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The line the ripper printed in answer to our signal must be RETAINED.

    The read loop's cancel `break` sat above the retention code, so the line it
    had just pulled off the pipe was discarded — silently, every time. The one
    line guaranteed to be dropped was the ripper's own account of why it was
    stopping, which is the single most useful line in the capture.

    That is how the fork came to conclude, from our log, that cyanrip's signal
    handler *"did not run at all"*: its ``"Trying to quit"`` had been handed to
    this loop and thrown away. Measured — a stand-in's message was seen to be
    yielded to the loop and absent from ``captured_stdout``.

    Also pins the ``\\r\\n`` shape: retaining only *one* more line keeps a bare
    ``"\\r"`` and still loses the sentence, so a fix that reads one line would
    pass a weaker version of this test while losing the same information.
    """
    handle = _CancellingHandle()
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    handle.worker = worker
    worker.start_rip()

    captured = worker.captured_stdout
    assert "Trying to quit" in captured, (
        "the ripper's response to our cancel was dropped from the diagnostic "
        f"record; captured tail was {captured.splitlines()[-3:]!r}"
    )
    # And it still LEAVES — the last-words drain is bounded, not a re-drain.
    assert "never reached" not in captured, (
        "the cancel path kept reading past the ripper's message; the point of the "
        "break is that a cancel stops promptly"
    )


def test_cancellation_makes_finished_report_false(
    qapp: QApplication, tmp_path: Path
) -> None:
    """When the cancel flag is set during iteration, success must be
    False even if the subprocess exits with 0."""
    handle = _FakeHandle(lines=["x"], exit_code=0)
    backend = _FakeBackend(handle=handle)
    worker = RipWorker(backend, _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    # Pre-cancel so the loop's first iteration sees the flag.
    worker.cancel()
    worker.start_rip()

    assert sigs.finished[0][0] is False


# --- Log path discovery ---------------------------------------------------


def test_finished_includes_log_path_when_log_present(
    qapp: QApplication, tmp_path: Path
) -> None:
    rip_log = tmp_path / "Artist" / "Album" / "rip.log"
    rip_log.parent.mkdir(parents=True)
    rip_log.write_text("dummy log content")

    handle = _FakeHandle(lines=[], exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    success, path = sigs.finished[0]
    assert success is True
    assert path == str(rip_log)


def test_finished_log_path_empty_when_no_log_file(
    qapp: QApplication, tmp_path: Path
) -> None:
    handle = _FakeHandle(lines=[], exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)

    worker.start_rip()

    _, path = sigs.finished[0]
    assert path == ""


def test_find_log_path_skips_a_candidate_that_vanishes_mid_scan(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BUG-2: a `.log` that disappears between the rglob and its stat is skipped,
    not a fatal FileNotFoundError escaping into start_rip (which would leave
    `finished` un-emitted and the GUI's rip lock stuck)."""
    worker = RipWorker(_FakeBackend(), _params(tmp_path))
    good = tmp_path / "good.log"
    good.write_text("x", encoding="utf-8")
    (tmp_path / "bad.log").write_text("x", encoding="utf-8")
    real_stat = Path.stat

    def flaky_stat(self: Path, *a: object, **k: object):
        if self.name == "bad.log":
            raise FileNotFoundError("vanished mid-scan")
        return real_stat(self, *a, **k)

    monkeypatch.setattr(Path, "stat", flaky_stat)
    # No raise, and the surviving candidate is returned.
    assert worker._find_log_path(tmp_path) == good


def test_start_rip_belt_emits_finished_on_unexpected_error(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BUG-2: any unexpected error in the rip body still emits finished(False,
    "") — a rip that never emits finished leaves the GUI rip lock on forever."""
    worker = RipWorker(
        _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0)), _params(tmp_path)
    )
    finished: list[tuple[bool, str]] = []
    worker.finished.connect(lambda ok, path: finished.append((ok, path)))

    def boom() -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(worker, "_run_rip", boom)
    worker.start_rip()
    assert finished == [(False, "")]


# --- Incremental report snapshot (crash/kill durability) ------------------

_INCREMENTAL_LOG = """\
cyanrip 0.9.3 (release)
Device model:   PIONEER  BD-RW   BDR-209D 1.51 SCSI CD-ROM
Offset:         +667 samples
Disc tracks:    2
Album:          Test Album

Track 1 ripped and encoded successfully!
  Duration:    03:51.44
  EAC CRC32:     A1B2C3D4
  Accurip:       found in database (max confidence: 3)
    Accurip v1:  12345678 (accurately ripped, confidence 3)
  File(s):
    Test Album/01 - One.flac
"""


def test_incremental_report_snapshot_written_on_track_completion(
    qapp: QApplication, tmp_path: Path
) -> None:
    """A PARTIAL .platterpus.json is written beside the growing cyanrip .log as
    each track completes, so a hard stop (SIGKILL/power-loss) that never reaches
    the GUI finish handler still leaves the tracks-so-far on disk. Its outcome is
    'in_progress' (the GUI overwrites with the real status at finish)."""
    import json

    album = tmp_path / "Test Album"
    album.mkdir()
    log_file = album / "Test Album.log"

    def side_effect(_call: dict) -> None:
        # cyanrip writes its .log incrementally; emulate the log existing with
        # track 1's summary by the time track 1's "done" line streams.
        log_file.write_text(_INCREMENTAL_LOG, encoding="utf-8")

    handle = _FakeHandle(
        lines=[
            "Ripping and encoding track 1, progress - 99.00%",
            "Track 1 ripped and encoded successfully!",
        ],
        exit_code=0,
    )
    backend = _FakeBackend(handle=handle)
    backend.rip_side_effect = side_effect
    worker = RipWorker(backend, _params(tmp_path))

    worker.start_rip()

    report = album / "Test Album.platterpus.json"
    assert report.is_file(), "a partial report must exist once a track completes"
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["outcome"]["status"] == "in_progress"
    assert len(data["tracks"]) >= 1


def test_incremental_report_snapshot_skipped_before_any_log(
    qapp: QApplication, tmp_path: Path
) -> None:
    """No .log yet (cyanrip hasn't written one) → the snapshot is a silent no-op,
    never a crash. The auto-fix temp rip (output_dir set) also never snapshots."""
    handle = _FakeHandle(
        lines=["Track 1 ripped and encoded successfully!"], exit_code=0
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    # No side_effect → no .log is ever written; must not raise, no report appears.
    worker.start_rip()
    assert not list(tmp_path.rglob("*.platterpus.json"))


# --- the rip-aborting never-raises hole (audit, 2026-07-31) ------------------


def test_a_corrupt_progress_line_never_raises_and_never_ends_the_rip(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The worst instance of the 4300-digit `int()` hole, because of WHERE it was.

    v0.5.19 closed this class in eight parsers, where a raise degrades a field to
    "unknown". It missed `_progress_for`, where the consequence is different in
    kind: it is called from the stdout read loop, inside a `try` whose handler
    terminates the child and emits an error. **One corrupt line ended the rip.**

    It was invisible to the new structural sweep for one reason — that sweep's
    module roster is hand-maintained and nobody had added this file.

    Every shape below made the real `_progress_for` raise before the fix:
    `ValueError` from `int()` on the track/total/percent groups, and — the quieter
    one — `float()` returning `inf` rather than raising, which then blew up as
    `OverflowError` inside `int()` on the GUI thread.

    Built with the real constructor, not `__new__`: `_progress_for` reads
    attributes (`_track_ms_total` among them) that only `__init__` sets, so a
    hand-populated stand-in would have been a *different* object testing a
    *different* method — and it duly failed on an attribute the bug never touched
    (`docs/testing.md` §5.t — "what does my stand-in do that the real thing does
    not?").
    """
    worker = RipWorker(_FakeBackend(handle=_FakeHandle([], 0)), _params(tmp_path))

    huge = "9" * 5000
    lines = [
        f"Ripping and encoding track {huge}, progress - 42.37%",
        f"Ripping and encoding track 3, progress - {huge}%",
        f"Disc tracks:    {huge}",
        f"Track {huge} ripped and encoded successfully!",
        f"Reading track {huge} of 14 ... 50 %",
        f"Reading track 1 of {huge} ... 50 %",
        f"Reading TOC {huge} %",
        f"Getting length of audio track ({huge} of 14)",
    ]
    for line in lines:
        # The contract is "never raises". Any return value is acceptable.
        result = worker._progress_for(line)
        assert result is None or isinstance(result, tuple), line


def test_a_progress_bar_never_receives_a_value_it_cannot_display() -> None:
    """The second half, on the GUI thread.

    `float()` does not raise on a long digit run — it returns `inf`. That reached
    `set_progress`, where `int(inf)` raises `OverflowError` inside a queued slot,
    producing a crash dialog over a progress bar. `nan` did the same with
    `ValueError`.
    """
    from platterpus.ui.rip_progress import _bar_value

    assert _bar_value(float("inf")) == 0
    assert _bar_value(float("-inf")) == 0
    assert _bar_value(float("nan")) == 0
    # And it still does its ordinary job, so the guard is not a mute button.
    assert _bar_value(0.0) == 0
    assert _bar_value(42.7) == 42
    assert _bar_value(100.0) == 100
    assert _bar_value(-5.0) == 0, "clamped, not negative"
    assert _bar_value(150.0) == 100, "clamped, not out of range"


# --- the log is read only AFTER the child has exited ---------------------------
# cyanrip's logfile and cue were block-buffered, so a process killed mid-rip lost
# up to a 4096-byte stdio block — the round-1 finding, reproduced against a real
# cancelled rip whose log ended mid-token at `REPLAYGAIN_TRACK_GA`. The fork's
# `setvbuf` removed the buffering at the source (round 2), and our half of the
# invariant is ordering: never look for the log until the child is reaped.
#
# Structurally that is one code path today (`_reap_ripper()` then
# `_find_log_path()`), and a refactor could invert it with nothing complaining.
# So this is a BEHAVIOURAL test rather than a source-shape one: the fake writes
# the log from inside `wait()`, so a read that happened first would find nothing.


class _WritesLogOnWait:
    """A ripper whose log only exists once it has been waited on.

    Stands in for the real thing more faithfully than a handle that pre-writes
    the file: cyanrip flushes its logfile as it exits, so *before* the wait there
    is either no log or a truncated one. A fake that has the log ready from the
    start cannot exhibit the bug, which is the harness-fidelity rule — a stand-in
    must not be safer than the product.
    """

    def __init__(self, album: Path, text: str) -> None:
        self.argv: tuple[str, ...] = ("cyanrip", "-d", "/dev/sr0")
        self._album: Path = album
        self._text: str = text
        self.waited: bool = False

    def log_lines(self) -> Iterable[str]:
        yield "ripping"

    def wait(self, timeout: float | None = None) -> int:
        self.waited = True
        self._album.mkdir(parents=True, exist_ok=True)
        (self._album / "rip.log").write_text(self._text, encoding="utf-8")
        return 0

    def cancel(self, term_timeout: float = 5.0) -> int:
        return 0


def test_the_rip_log_is_not_read_before_the_child_is_reaped(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Reap, then read. Inverting the two loses whatever was still buffered."""
    album = tmp_path / "Artist" / "Album"
    text = (
        "cyanrip 0.9.4-rc1 (platterpus-fork-g2f950c8)\n"
        "Invoked as: cyanrip -d /dev/sr0\n"
        "Disc tracks:    1\n"
        "Track 1 ripped and encoded successfully!\n"
        "  EAC CRC32:     DEADBEEF\n"
        "  File(s):\n"
        "    Artist/Album/01 - A.flac\n"
        "Ripping errors: 0\n"
    )
    handle = _WritesLogOnWait(album, text)
    backend = _FakeBackend(handle=handle)  # type: ignore[arg-type]
    worker = RipWorker(backend, _params(tmp_path))

    finished: list[tuple[bool, str]] = []
    worker.finished.connect(lambda ok, path: finished.append((ok, path)))
    worker.start_rip()

    assert handle.waited, "the worker never waited on the child at all"
    assert finished, "the worker never emitted finished"
    ok, log_path = finished[-1]
    assert ok, "a clean rip must report success"
    # THE assertion: the log the worker found is the one `wait()` wrote. Had the
    # search run before the reap, there would have been no file to find and this
    # would be empty — which is the data loss, reported as "no log".
    assert log_path, (
        "the worker found no rip log, which is what happens when the search runs "
        "before the child has flushed and exited"
    )
    assert Path(log_path).read_text(encoding="utf-8") == text


# --- the ETA must never print 62 hours -------------------------------------------
#
# MEASURED ON REAL HARDWARE, from the rip's own `eta_trace` (2026-08-05, the Police
# baseline disc on b6 + cyanrip f5e11ba). During track 5's auto-fix re-rip the album
# ETA climbed across eight consecutive samples:
#
#     51m -> 59m -> 70m -> 85m -> 115m -> 175m -> 335m -> 3715m   then snapped to 11m
#
# 3715 minutes is 62 HOURS, on a 60-minute disc, with ~6 minutes of work left. The
# maintainer reported it as "track 5 went from hours to minutes and such".
#
# CAUSE: `raw_remaining = (1 - frac) * window_dt / window_dfrac`, guarded only by
# `window_dfrac > 0`. The re-rip is a SECOND cyanrip invocation, so `overall_percent`
# first went BACKWARDS (94.79 -> 29.35) and then FROZE at 35.45 while work continued.
# A frozen bar still wobbles by a rounding step, and 0.01 percentage points is
# greater than zero, so an hour of remaining work got divided by noise.


class _Clock:
    """A controllable monotonic clock.

    The real trace samples every ~10 seconds. Calling `_album_eta_text` in a tight
    loop instead makes the window's `dt` a few microseconds, so the measured rate
    looks near-infinite and a pre-existing guard returns "" — an artifact of the
    test, not the product. Driving time explicitly is what makes these tests
    reproduce the field behaviour rather than a harness quirk.
    """

    def __init__(self, start: float = 10_000.0) -> None:
        self.now: float = start

    def __call__(self) -> float:
        return self.now

    def tick(self, seconds: float) -> None:
        self.now += seconds


def _eta_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[RipWorker, _Clock]:
    """A worker whose ETA clock we drive, with 10 minutes already elapsed."""
    clock = _Clock()
    monkeypatch.setattr(rip_worker_module.time, "monotonic", clock)
    worker = RipWorker(
        _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0)), _params(tmp_path)
    )
    worker._started_monotonic = clock.now - 600.0
    worker._eta_pass_started = worker._started_monotonic
    return worker, clock


def _feed(worker: RipWorker, clock: _Clock, percents: list[float]) -> list[str]:
    """Feed album percentages 10 seconds apart, as the real sampler does."""
    out: list[str] = []
    for pct in percents:
        clock.tick(10.0)
        out.append(worker._album_eta_text(pct))
    return out


def test_a_frozen_progress_bar_never_produces_an_absurd_eta(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The regression. A bar that stops advancing must not divide by its own noise."""
    worker, clock = _eta_worker(tmp_path, monkeypatch)
    # Establish a believable estimate from real forward movement...
    _feed(worker, clock, [20.0, 22.0, 24.0, 26.0, 28.0, 30.0, 33.0, 35.44])
    assert worker._smoothed_remaining_s is not None, (
        "no baseline estimate was established — the test proves nothing"
    )
    # ...then freeze the bar, wobbling by a rounding step exactly as the measured
    # trace did (35.44 -> 35.45 -> 35.44 …). THIS produced 3715 minutes.
    shown = _feed(worker, clock, [35.45, 35.44] * 20)
    worst = worker._smoothed_remaining_s or 0.0
    assert worst < 24 * 60 * 60, (
        f"the estimate reached {worst / 3600:.1f} hours on a frozen bar — the "
        "divide-by-noise bug is back"
    )
    # Precise, not a substring: the first version tested `"d " not in text`, which
    # matches "har**d-**to-read spot" in the stall message. A check that fires on the
    # wrong thing is the failure CLAUDE.md warns about, arriving in the test itself.
    for text in shown:
        for hours in re.findall(r"(\d+)h", text):
            assert int(hours) < 24, f"an ETA of {hours}h was displayed: {text!r}"


def test_the_estimate_is_held_not_reinvented_while_the_bar_is_frozen(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A frozen bar means "rate unmeasurable", so the last estimate stands.

    **THE STALL DETECTOR IS DISABLED HERE ON PURPOSE.** The first version of this
    test passed with the fix reverted, which makes it worthless as written: after
    `_ETA_STALL_THRESHOLD_S` (180 s) without >=0.5% progress, the pre-existing stall
    detector returns "stalled …" *before* any projection runs, so the estimate stops
    moving whatever the arithmetic below it does. The test was measuring a different
    mechanism than its name claims.

    Raising the threshold out of the way is what makes this test about the hold
    path. It also matters for the real bug: the field freeze lasted ~160 s, i.e.
    **under** the stall threshold, so the explosion lived in exactly the window the
    stall detector does not cover.
    """
    monkeypatch.setattr(rip_worker_module, "_ETA_STALL_THRESHOLD_S", 1e9)
    worker, clock = _eta_worker(tmp_path, monkeypatch)
    _feed(worker, clock, [20.0, 24.0, 28.0, 32.0, 35.0])
    before = worker._smoothed_remaining_s
    assert before is not None
    # Freeze for LONGER THAN THE RATE WINDOW (90s) before expecting a hold. For the
    # first 90s of a freeze the window still contains real forward movement, so a
    # growing estimate is correct there — the rate genuinely is falling. Holding is
    # for when the window is entirely frozen and there is no rate left to measure.
    _feed(worker, clock, [35.0] * 12)  # 120s > _ETA_RATE_WINDOW_S
    settled = worker._smoothed_remaining_s
    assert settled is not None
    held = _feed(worker, clock, [35.0, 35.0])
    assert worker._smoothed_remaining_s == settled, (
        "the smoothed estimate moved on a fully-frozen window — recomputed from "
        "noise instead of held"
    )
    # Holding must still SHOW something. Suppressing the ETA entirely while the
    # drive works is its own bug: the user reads a vanished estimate as a hang.
    assert all(text for text in held), (
        f"the ETA vanished while holding instead of showing the last value: {held!r}"
    )
    assert before is not None  # floor: a baseline really was established first


def test_a_rerip_restarting_progress_resets_the_rate_estimate(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """94.79% -> 29.35% is a new pass, not a regression: measure it on its own."""
    worker, clock = _eta_worker(tmp_path, monkeypatch)
    _feed(worker, clock, [80.0, 85.0, 90.0, 94.79])
    assert len(worker._eta_rate_window) > 1, "no window built; the test proves nothing"
    _feed(worker, clock, [29.35])  # the measured re-rip restart
    assert len(worker._eta_rate_window) == 1, (
        "the album's rate window survived a progress restart, so two different "
        "scales are being averaged together"
    )


def test_the_measured_62_hour_sequence_cannot_happen_again(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replay the field sequence — with the wobble the trace's own rounding hid.

    Samples 338-382 of the 2026-08-05 rip: track 14 finishing, then track 5's
    re-rip restarting progress and freezing it. The old code printed
    51 -> 59 -> 70 -> 85 -> 115 -> 175 -> 335 -> **3715** minutes across it.

    **THE FIRST VERSION OF THIS TEST PASSED WITH THE BUG RESTORED**, and the reason
    is worth keeping: `eta_trace` rounds `overall_percent` to two decimals, so the
    frozen samples all read exactly `35.45`. Feeding those literal values makes
    `window_dfrac` exactly **zero**, which even the buggy code handled — it fell to
    the cumulative branch and produced a sane number. The explosion needed a delta
    that was *tiny but positive*, i.e. movement below the trace's own resolution.

    So the sub-0.01pp wobble here is **inferred, not observed**: cyanrip was
    actively re-reading, so its true percentage cannot have been bit-for-bit
    constant, and only a positive delta explains the measured 3715. Stating that
    plainly because the evidence chain matters — the percentages are measured, the
    wobble is a deduction from them plus the arithmetic.

    **THE STALL DETECTOR IS DISABLED HERE, and the field data is why.** The rip's
    own debug log contains `rip stalled: no forward progress for 3m 0s at 35.5%
    (track 5)` — so in the field the stall detector *did* eventually take over and
    replace the countdown. That means the bug lives in the **first 180 seconds** of a
    freeze, before the rescue, and the 3715-minute reading landed about 80 s in. A
    test that lets the stall detector fire is testing the rescue, not the bug: that
    is precisely why the first version of this test passed with the fix reverted.
    """
    monkeypatch.setattr(rip_worker_module, "_ETA_STALL_THRESHOLD_S", 1e9)
    measured = [
        93.66,
        93.95,
        94.24,
        94.52,
        94.79,  # track 14 finishing
        29.35,
        29.69,
        29.89,
        30.13,
        30.47,
        30.68,  # the re-rip restarts progress
        31.28,
        31.75,
        32.09,
        32.56,
        33.04,
        33.64,
        34.18,
        34.66,
        34.99,
        35.26,
        35.45,
    ]
    # The freeze: 15 samples x 10 s = 150 s, under the 180 s stall threshold, with
    # the inferred sub-resolution wobble.
    frozen = [35.45 + (0.004 if i % 2 else 0.0) for i in range(15)]
    worker, clock = _eta_worker(tmp_path, monkeypatch)
    peak = 0.0
    for text in _feed(worker, clock, [*measured, *frozen]):
        peak = max(peak, worker._smoothed_remaining_s or 0.0)
        for hours in re.findall(r"(\d+)h", text):
            assert int(hours) < 24, f"an absurd ETA was displayed: {text!r}"
    assert peak < 24 * 60 * 60, (
        f"replaying the measured sequence still peaks at {peak / 3600:.1f} hours"
    )
    # FLOOR: the replay must actually have driven the estimator, or it proves nothing.
    assert worker._smoothed_remaining_s is not None, "no estimate was ever produced"


# --- a secure re-read is not a scratched disc, and not an exploding ETA ----------
#
# MEASURED ON REAL HARDWARE (2026-08-05, b8 + cyanrip f5e11ba, the Police baseline
# disc). Two DIFFERENT bugs, one cause, both in the shipped artifacts:
#
#   the rip's own debug log:
#     01:38:57 WARNING rip stalled: no forward progress for 3m 2s at 21.7% (track 3)
#                      — the drive is stuck on a hard-to-read spot
#     01:38:50 DEBUG   cyanrip │ Ripping track 3, progress - 52.29%
#     01:38:55 DEBUG   cyanrip │ Ripping track 3, progress - 54.50%
#
#   the rip's own eta_trace (samples 372-380), the same minutes:
#     21.73% -> 21.73% -> ... (frozen) ... and the ETA 54m -> 65 -> 75 -> 85
#     -> 110 -> 135 -> 195 -> 340 -> 500 minutes, then a snap back to 46m
#
# The drive was reading PERFECTLY, at 1x, printing a steady climb — because this is
# the secure re-read (`-Z`), which reads the SAME track again. `_overall_from_track`
# maps that read into a span of the album the bar has already covered and
# `_bump_overall` refuses to regress, so the album fraction is pinned for the whole
# re-read. Watching only the album fraction, that is indistinguishable from a wedged
# drive — so we told the maintainer twice in one rip that a good disc was scratched,
# and divided (1 - 0.2173) of an album by whatever noise was left in the window.
#
# The floor added for the 62-hour bug could not catch this one: for the first 90 s of
# the freeze the window still holds real pre-freeze movement, so the floor is
# legitimately met and the divisor is legitimately tiny.


# The Police baseline disc's real per-track lengths, from the TOC of the rip's own
# EAC-compatible log (MM:SS.FF at 75 frames/s). Used so the replay weights the album
# bar exactly as the field run did — an equal-slices fallback would put the freeze at
# a different percentage and stop being a replay.
_POLICE_TOC_MMSSFF: list[tuple[int, int, int]] = [
    (3, 13, 12),
    (3, 1, 5),
    (4, 51, 28),
    (5, 2, 0),
    (4, 0, 72),
    (4, 7, 8),
    (4, 21, 7),
    (3, 45, 30),
    (3, 1, 0),
    (4, 14, 45),
    (5, 0, 30),
    (5, 15, 23),
    (4, 53, 42),
    (4, 55, 55),
]


def _police_lengths_ms() -> list[int]:
    return [
        (m * 60 + s) * 1000 + round(f * 1000 / 75) for m, s, f in _POLICE_TOC_MMSSFF
    ]


def _rip_lines_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[RipWorker, _Clock]:
    """A worker fed by REAL cyanrip stdout lines, with the Police disc's lengths.

    Deliberately not `_eta_worker`: these tests are about a signal that only exists
    in the per-track progress line, so calling `_album_eta_text` with a bare
    percentage would bypass the very code under test. Driving the actual parser is
    what makes the sequence below a replay rather than an assertion about numbers I
    chose.
    """
    clock = _Clock()
    monkeypatch.setattr(rip_worker_module.time, "monotonic", clock)
    worker = RipWorker(
        _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0)),
        _params_with_lengths(tmp_path, list(_police_lengths_ms())),
    )
    worker._total_tracks = 14
    worker._started_monotonic = clock.now - 600.0
    worker._eta_pass_started = worker._started_monotonic
    return worker, clock


def _eta_elapsed(worker: RipWorker, clock: _Clock) -> float:
    """Seconds of THIS PASS elapsed, as `_album_eta_text` computes it.

    A helper because the two floors below first open-coded it as `clock.now - 600`
    — which is not the elapsed time at all (the fake clock starts at 10_000, and the
    baseline is the pass start), so one floor was ~8800 against a 90-second bound and
    could never fail. A floor that cannot fail is the decoration CLAUDE.md warns
    about, and it arrived in the check written to prevent exactly that.
    """
    return clock.now - (worker._eta_pass_started or 0.0)


def _feed_lines(
    worker: RipWorker, clock: _Clock, track: int, percents: list[float], step: float
) -> list[str]:
    """Feed cyanrip progress lines for `track`, `step` seconds apart.

    Returns the status suffix `_album_eta_text` produced for each, which is exactly
    what the user reads on the progress line.
    """
    out: list[str] = []
    for pct in percents:
        clock.tick(step)
        prog = worker._progress_for(f"Ripping track {track}, progress - {pct:.2f}%")
        assert prog is not None, f"the progress line for {pct}% did not parse"
        out.append(worker._album_eta_text(prog[0]))
    return out


def test_a_secure_reread_is_not_reported_as_a_stalled_or_scratched_disc(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The field bug, verbatim: a healthy re-read must never say "scratch".

    Track 3's re-read ran for ~10 minutes with the album bar pinned, so the
    album-fraction-only stall detector fired twice — while cyanrip's own line climbed
    steadily. A user reading "the drive is stuck on a hard-to-read spot (a scratch or
    smudge)" about a disc that is fine will go clean or replace it for nothing.
    """
    worker, clock = _rip_lines_worker(tmp_path, monkeypatch)
    # Track 3's first read, to 100% — this is what pins the bar at 21.73%.
    _feed_lines(worker, clock, 3, [float(p) for p in range(10, 101, 5)], 10.0)
    pinned = worker._overall
    # Now the re-read: cyanrip restarts the same track at ~0% and climbs. Run it for
    # WELL past the stall threshold — in the field it ran for two full 4:51 passes.
    reread = [float(p) for p in range(2, 100, 2)]
    shown = _feed_lines(worker, clock, 3, reread, 10.0)
    assert _eta_elapsed(worker, clock) > rip_worker_module._ETA_STALL_THRESHOLD_S * 2, (
        "the replay did not run long enough to reach the stall threshold, so it "
        "cannot prove the detector stays quiet"
    )
    assert worker._overall == pinned, (
        "the album bar moved during the re-read, so this replay is not reproducing "
        "the frozen-bar condition the bug needs"
    )
    assert worker._reread_pass == 1, (
        f"the re-read was not recognised (pass={worker._reread_pass}); the rest of "
        "this test would then be checking the wrong code path"
    )
    for text in shown:
        assert "stalled" not in text, f"a healthy re-read was called a stall: {text!r}"
        assert "scratch" not in text, (
            f"a healthy re-read was blamed on a scratch: {text!r}"
        )
    assert not worker._eta_stalled, "the worker still believes the rip is stalled"


def test_a_genuinely_wedged_drive_is_still_reported_stalled(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The converse, and the reason the fix is a SECOND signal rather than an
    exemption: when the drive really does stop, cyanrip stops printing progress
    lines too, so both signals go quiet and the detector must still fire. A fix that
    silenced the detector during re-reads would have passed the test above and
    reintroduced the hours-long silent hang the detector exists for."""
    worker, clock = _rip_lines_worker(tmp_path, monkeypatch)
    _feed_lines(worker, clock, 3, [float(p) for p in range(10, 61, 5)], 10.0)
    # The drive wedges: no more progress lines at all, just the passage of time.
    clock.tick(rip_worker_module._ETA_STALL_THRESHOLD_S + 30.0)
    text = worker._album_eta_text(worker._overall)
    assert "stalled" in text, (
        f"a wedged drive was not reported as stalled: {text!r} — the liveness "
        "signal is being treated as permanent instead of as a timestamp"
    )
    assert worker._eta_stalled


def test_the_eta_holds_and_says_why_during_a_secure_reread(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replay the measured climb. The album fraction is pinned, so there is nothing
    to project from; the honest output is the last estimate plus the reason.

    The field numbers this replaces: 54m -> 1h5m -> 1h15m -> 1h25m -> 1h50m ->
    2h15m -> 3h15m -> 5h40m, across 70 seconds, on a disc with ~22 minutes to go.
    """
    worker, clock = _rip_lines_worker(tmp_path, monkeypatch)
    _feed_lines(worker, clock, 3, [float(p) for p in range(10, 101, 5)], 10.0)
    baseline = worker._smoothed_remaining_s
    assert baseline is not None, (
        "no estimate was established from the first read, so a 'held' assertion "
        "below would be vacuously true"
    )
    # The measured re-read percentages from the trace's own `activity` strings.
    shown = _feed_lines(
        worker, clock, 3, [5.0, 7.0, 11.0, 14.0, 17.0, 21.0, 24.0], 10.0
    )
    assert worker._smoothed_remaining_s == baseline, (
        "the smoothed estimate moved while the album bar was pinned by a re-read — "
        "it is still being recomputed from a frozen fraction"
    )
    for text in shown:
        assert "verifying track 3" in text, (
            f"the user is not told why the estimate stopped moving: {text!r}"
        )
        assert "left" in text, f"the estimate vanished during the re-read: {text!r}"
        for hours in re.findall(r"(\d+)h", text):
            assert int(hours) < 2, f"the ETA climbed during a re-read: {text!r}"


def test_the_eta_resumes_on_a_fresh_window_after_a_reread(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No rate window may ever SPAN a freeze — the jump on the far side is catch-up,
    not speed.

    Measured: the first sample after track 3's re-read read 21.73% -> 29.55% and
    projected 13 minutes for 12 minutes of work it had not started. That jump is
    everything the pinned bar hid arriving at once, and dividing it by a window whose
    other end predates the freeze reads the rate as far faster than the drive can go.

    The window is emptied when the re-read STARTS, which is what makes this hold. A
    SHORT re-read is what tests it: the discarded points have to still be inside the
    90-second window at the moment the next track appends, or their absence proves
    nothing but the pruning that would have happened anyway.
    """
    worker, clock = _rip_lines_worker(tmp_path, monkeypatch)
    _feed_lines(worker, clock, 3, [float(p) for p in range(10, 101, 5)], 10.0)
    pre_freeze = list(worker._eta_rate_window)
    assert len(pre_freeze) > 1, "no pre-freeze window was built; nothing to poison"
    _feed_lines(worker, clock, 3, [5.0, 40.0, 75.0, 100.0], 10.0)  # 40 s: sub-window
    assert worker._reread_pass == 1, "the re-read was not detected; nothing to leave"
    _feed_lines(worker, clock, 5, [3.0, 8.0, 14.0], 10.0)
    assert worker._reread_pass == 0, "the re-read state survived the track change"
    newest_pre_freeze = max(elapsed for elapsed, _ in pre_freeze)
    assert (
        _eta_elapsed(worker, clock) - newest_pre_freeze
        < rip_worker_module._ETA_RATE_WINDOW_S
    ), (
        "the pre-freeze points would have aged out of the window on their own, so "
        "this test cannot tell the fix from ordinary pruning"
    )
    survivors = [p for p in worker._eta_rate_window if p[0] <= newest_pre_freeze]
    assert not survivors, (
        f"{len(survivors)} pre-freeze point(s) are still in the rate window, so the "
        "measured rate is the catch-up jump divided by the frozen period"
    )


def test_every_eta_branch_records_a_trace_sample(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The diagnostic hole. `eta_trace` used to record only fresh measurements, so
    it went silent on exactly the minutes worth analysing — the b8 trace has a
    541-second gap where the re-read and the stall were. A trace with holes over the
    interesting part cannot answer the question it exists for."""
    worker, clock = _rip_lines_worker(tmp_path, monkeypatch)
    _feed_lines(worker, clock, 3, [float(p) for p in range(10, 101, 5)], 10.0)
    _feed_lines(worker, clock, 3, [2.0, 6.0, 10.0], 10.0)  # re-read
    clock.tick(rip_worker_module._ETA_STALL_THRESHOLD_S + 30.0)
    worker._album_eta_text(worker._overall)  # wedged
    states = [s.get("state") for s in worker.eta_trace]
    assert "computed" in states, "no measurement was recorded at all"
    assert "rereading" in states, (
        f"the re-read minutes are missing from the trace: {states}"
    )
    assert "stalled" in states, (
        f"the stalled minutes are missing from the trace: {states}"
    )
    # A held sample must be LABELLED, or it reads as a fresh measurement — which is
    # the mistake that made the field peak un-analysable.
    for sample in worker.eta_trace:
        assert "state" in sample and "reread_pass" in sample, (
            f"a trace sample carries no provenance: {sample}"
        )
    rereads = [s for s in worker.eta_trace if s.get("state") == "rereading"]
    assert rereads and all(s["reread_pass"] >= 1 for s in rereads), (
        "a 'rereading' sample recorded reread_pass 0, so the two fields disagree"
    )


# --- The post-rip auto-fix ("securing") pass -------------------------------
#
# THE FIELD BUG these cover, read off the 2026-08-05 rig rip's own `eta_trace`
# (Police, "Every Breath You Take: The Classics", 14 tracks, app v0.6.4b11,
# ripper cyanrip 0.9.4-rc1+platterpus.5-beta.5):
#
#   our_eta_seconds  = 2580 (43m), FROZEN across 47 consecutive samples
#   actual_remaining = 4 seconds at the last of them
#   overall_percent  = 35.45, having been 94.77 when the album pass ended
#   activity         = "Ripping track 5 of 14... 99% - about 43m 0s left …"
#   cyanrip_eta      = "3s"   (the ripper's own estimate — and it was right)
#
# The cause was not a bad formula. It was the ALBUM model being applied to a
# pass that is not an album pass: a second cyanrip run, launched after all 14
# tracks were already on disk, re-reading ONE track (`-l 5`) to secure it. The
# fix is to make the worker *know* which kind of pass it is in — declared by the
# call site, never inferred from the numbers — and give the securing pass its
# own progress, wording and estimate.


class _TickingHandle(_FakeHandle):
    """A `_FakeHandle` whose output ADVANCES the fake clock as it is consumed.

    Every rate measurement in the worker divides by wall-clock. A fake that
    yields its whole script inside one microsecond makes every such division
    degenerate, so a test built on it measures the harness, not the product —
    and, worse, it is *safer* than the real thing, which is the gap
    `docs/testing.md` warns stand-ins about. Ticking per line is what makes this
    fake behave like a ripper that prints over minutes.
    """

    def __init__(self, lines: Iterable[str], clock: _Clock, step: float) -> None:
        super().__init__(lines=lines, exit_code=0)
        self._clock: _Clock = clock
        self._step: float = step

    def log_lines(self) -> Iterable[str]:
        for line in self._lines:
            self._clock.tick(self._step)
            yield line


def _cyanrip_read_lines(track: int, reads: int, *, step_pct: int = 4) -> list[str]:
    """cyanrip's real progress-redraw shape for `reads` successive reads of one track.

    Each read sweeps 0→100%, which is exactly what a `-Z` secure re-read looks
    like on the wire (measured 2026-08-05: "progress - 100%" then "progress - 5%",
    twice). The per-op ETA clause is included because it is part of the line the
    ripper actually prints and one of the tests is about that field.
    """
    lines: list[str] = []
    for _ in range(reads):
        for pct in range(step_pct, 101, step_pct):
            # A plausible per-op ETA: 2.5 s of work per remaining percentage point.
            eta = max(1, int((100 - pct) * 2.5))
            lines.append(f"Ripping track {track}, progress - {pct:.2f}%, ETA - {eta}s")
    return lines


def _police_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[RipWorker, _Clock, _FakeBackend, _Signals]:
    """A worker on the Police disc with a driveable clock and captured signals."""
    clock = _Clock()
    monkeypatch.setattr(rip_worker_module.time, "monotonic", clock)
    backend = _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0))
    worker = RipWorker(backend, _params_with_lengths(tmp_path, _police_lengths_ms()))
    signals = _Signals()
    signals.attach(worker)
    return worker, clock, backend, signals


def _run_pass(
    worker: RipWorker,
    backend: _FakeBackend,
    clock: _Clock,
    lines: list[str],
    *,
    pass_kind: str,
    only_tracks: tuple[int, ...] = (),
    output_dir: Path | None = None,
    step: float = 5.0,
) -> None:
    """Drive one real `_rip_once` pass over `lines`, declaring what kind it is.

    Deliberately the production entry point rather than poking `_pass_kind`
    directly: the thing under test is that the declaration reaches the progress
    model, the label and the ETA, and a test that sets the flag by hand would
    pass even if `_rip_once` never wired it up.
    """
    backend.set_handle(_TickingHandle(lines, clock, step))
    worker._rip_once(
        read_speed=0,
        secure_rerip_matches=10 if pass_kind == rip_worker_module._PASS_REFIX else 0,
        output_dir=output_dir,
        only_tracks=only_tracks,
        pass_kind=pass_kind,
    )


def _album_tail_lines() -> list[str]:
    """The last two tracks of the whole-disc pass, which take the album bar to 95%.

    Enough to establish a believed album estimate and a high-water bar mark — the
    two things the securing pass then has to not destroy.
    """
    lines: list[str] = ["Disc tracks:    14"]
    for track in (13, 14):
        for pct in range(5, 101, 5):
            lines.append(f"Ripping track {track}, progress - {pct:.2f}%, ETA - 2m")
        lines.append(f"Track {track} ripped and encoded successfully!")
    return lines


def test_the_auto_fix_rerip_is_declared_as_its_own_pass_not_inferred(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The mechanism, checked at the wiring rather than at the model.

    `_auto_fix_tracks` must tell `_rip_once` that its invocation is a securing
    pass. Everything else in this section keys off that declaration, so if the
    call site stopped making it, every other test here would still be exercising
    the flag it set by hand and would stay green while the product regressed.

    The pass kind is sampled at the instant the backend is invoked — i.e. from
    inside the pass — because that is when it has to be right.
    """
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))
    writer = _fake_rip_writer(_PASS1_UNSTABLE, _rerip_ok_log(), True)
    seen: list[tuple[tuple[int, ...], str]] = []
    worker = RipWorker(
        backend,
        _params(tmp_path, read_speed_mode="auto_ladder", secure_rerip_matches=2),
    )

    def _record(call: dict) -> None:
        seen.append((tuple(call["only_tracks"]), worker._pass_kind))
        writer(call)

    backend.rip_side_effect = _record

    worker.start_rip()

    assert len(seen) == 2, (
        f"expected a whole-disc pass and one securing re-rip, saw {seen} — this "
        "test cannot say anything about how the two are distinguished if only one "
        "of them ran"
    )
    assert seen[0] == ((), rip_worker_module._PASS_ALBUM), (
        f"the whole-disc pass did not declare itself an album pass: {seen[0]}"
    )
    assert seen[1] == ((3,), rip_worker_module._PASS_REFIX), (
        f"the auto-fix re-rip of track 3 did not declare itself a securing pass: "
        f"{seen[1]} — without that declaration it inherits the album progress "
        "model, which is the 94.77% -> 35.45% regression"
    )


def _securing_samples(worker: RipWorker) -> list[dict]:
    return [
        s
        for s in worker.eta_trace
        if s.get("pass_kind") == rip_worker_module._PASS_REFIX
    ]


def test_the_securing_pass_estimate_counts_down_instead_of_freezing(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The headline symptom: 43 minutes shown, frozen, with 4 seconds to go.

    The album pass runs to its end, then a securing pass re-reads track 5 three
    times. The estimate the user sees must track the work that is actually left —
    which, in this phase, is the read that is running — and must therefore MOVE.
    """
    worker, clock, backend, signals = _police_worker(tmp_path, monkeypatch)
    _run_pass(worker, backend, clock, _album_tail_lines(), pass_kind="album")
    _run_pass(
        worker,
        backend,
        clock,
        ["Disc tracks:    14", *_cyanrip_read_lines(5, reads=3)],
        pass_kind=rip_worker_module._PASS_REFIX,
        only_tracks=(5,),
        output_dir=tmp_path / "refix-tmp",
    )

    samples = _securing_samples(worker)
    assert len(samples) >= 10, (
        f"only {len(samples)} securing sample(s) were recorded, which is too few to "
        "tell a moving estimate from a frozen one — the replay is not reaching the "
        "code under test"
    )
    values = [s["our_eta_seconds"] for s in samples if s["our_eta_seconds"] is not None]
    assert len(values) >= 10, "the securing pass produced almost no estimates at all"
    # THE BUG, stated as an assertion: 47 samples all reading 2580 seconds.
    assert len(set(values)) >= 4, (
        f"the securing estimate took only {len(set(values))} distinct value(s) "
        f"across {len(values)} samples ({sorted(set(values))}) — that is the frozen "
        "reading the field trace showed, not an estimate"
    )
    assert max(values) < 2400, (
        f"the securing pass still projects album-scale time ({max(values)}s): the "
        "field freeze was 2580s for a four-second job"
    )
    # Within the FINAL read (nothing restarts after it) the estimate must fall.
    last_read = max(s["reread_pass"] for s in samples)
    tail = [
        s["our_eta_seconds"]
        for s in samples
        if s["reread_pass"] == last_read and s["our_eta_seconds"] is not None
    ]
    assert len(tail) >= 4, (
        f"only {len(tail)} sample(s) in the final read; a countdown cannot be "
        "demonstrated from that few"
    )
    assert tail == sorted(tail, reverse=True), (
        f"the estimate did not decrease as the read progressed: {tail}"
    )
    assert tail[-1] < tail[0] / 2, (
        f"the estimate barely moved across the whole read ({tail[0]}s -> "
        f"{tail[-1]}s) — it is being held, not measured"
    )
    # The status line names the read and says no time: the time is the whole
    # pass's, on the progress bar (TASKS R263), and it is a RANGE, because how
    # many more re-reads the track needs is not known until its reads agree.
    securing_status = [s for s in signals.statuses if "secure it" in s]
    assert len(securing_status) >= 10, (
        f"only {len(securing_status)} securing status line(s) were emitted"
    )
    assert not [s for s in securing_status if "left" in s], securing_status[:5]
    assert any("re-read" in s for s in securing_status), securing_status[:5]
    # The securing pass begins where the bar first hears "re-reading until the
    # reads agree"; from there on, the bar's figures are the whole pass's.
    lefts = signals.time_lefts
    first = next(
        i for i, left in enumerate(lefts) if left.reason.startswith("re-reading")
    )
    figures = [left for left in lefts[first:] if left.kind != "unknown"]
    assert len(figures) >= 5, (
        f"the securing phase almost never gave the bar a figure: {lefts[first:]}"
    )
    # `-Z 10` reads each track 11 times at least, past the ceiling of 5: the whole
    # pass is then those reads, so the figure is at least the reads still to come.
    assert max(f.low_s or 0 for f in figures) > 1000, figures


def test_the_securing_pass_never_rewinds_the_album_bar_or_says_track_n_of_m(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Defects (2) and (3): the bar regressed 94.77% -> 35.45% and relabelled
    itself "Ripping track 5 of 14…" after all 14 tracks were on disk — while the
    same sentence carried a 99% track-local figure beside that 35.45% bar.

    **REVERT-PROOFED, and the result is worth knowing before you touch either
    fix.** Two independent changes prevent the rewind, and *each one alone is
    enough to keep this test green*:

    1. ``_reset_pass_progress`` no longer zeroes ``self._overall`` for a refix pass
       (b11 zeroed it unconditionally, which restarted the no-regress clamp and let
       35% be accepted after 94.77%);
    2. ``_progress_for`` returns the reserved post-rip band for a refix pass
       instead of mapping the track into the album's read band.

    So reverting **one** of them does NOT fail this test — measured, both ways.
    Reverting **both** fails it at **35.36%**, which is the field value (35.45%) to
    within the fixture's rounding. That is defence in depth, not redundancy, but it
    has a consequence: a green run here is *not* evidence that either fix is
    individually unnecessary. Do not delete one because the suite still passes —
    that is precisely the reasoning this note exists to block.
    """
    worker, clock, backend, signals = _police_worker(tmp_path, monkeypatch)
    _run_pass(worker, backend, clock, _album_tail_lines(), pass_kind="album")
    album_peak = max(overall for overall, _ in signals.progress)
    album_emissions = len(signals.progress)
    assert album_peak > 90.0, (
        f"the album pass only reached {album_peak:.2f}%, so a later 'did the bar "
        "regress' assertion would have nothing meaningful to regress from"
    )

    _run_pass(
        worker,
        backend,
        clock,
        ["Disc tracks:    14", *_cyanrip_read_lines(5, reads=3)],
        pass_kind=rip_worker_module._PASS_REFIX,
        only_tracks=(5,),
        output_dir=tmp_path / "refix-tmp",
    )

    securing_progress = signals.progress[album_emissions:]
    assert len(securing_progress) >= 20, (
        f"only {len(securing_progress)} progress emission(s) came from the securing "
        "pass; there is not enough here to prove the bar behaved"
    )
    worst = min(overall for overall, _ in securing_progress)
    assert worst >= album_peak, (
        f"the album bar REGRESSED to {worst:.2f}% during the securing pass (it was "
        f"{album_peak:.2f}% when the album finished) — the field symptom exactly"
    )
    overalls = [overall for overall, _ in signals.progress]
    assert overalls == sorted(overalls), (
        "the overall bar went backwards somewhere across the two passes"
    )
    assert max(overalls) < 100.0, (
        "the securing pass drove the album bar to 100%, which claims the rip is "
        "finished while a file may still be swapped in"
    )
    # The task bar is where the phase's motion lives, so it must still be moving.
    tasks = [task for _, task in securing_progress]
    assert len(set(tasks)) >= 10, (
        "the task bar barely moved during the securing pass, so the user has no "
        "live signal at all while the album bar deliberately holds"
    )

    # The album leg only ever touched tracks 13 and 14, so every status naming
    # track 5 came from the securing pass — no index arithmetic needed, and the
    # selector cannot silently pick up an album line if the fixture changes.
    about_track_5 = [s for s in signals.statuses if "track 5" in s]
    assert len(about_track_5) >= 10, (
        f"only {len(about_track_5)} status line(s) mentioned track 5; the securing "
        "pass is not reaching the status label"
    )
    for text in about_track_5:
        assert "of 14" not in text, (
            f"the securing pass still describes itself in album terms: {text!r} — "
            "there is no 'track 5 of 14' left to do, all 14 are already on disk"
        )
    # The label answers "did it stop saying the wrong thing"; this answers "did it
    # say the right thing". A check that only requires an absence passes when the
    # label disappears entirely.
    assert any("Re-ripping track 5 to secure it" in s for s in about_track_5), (
        f"the securing phase never names what it is doing: {about_track_5[:3]}"
    )


def test_the_same_lines_are_modelled_differently_by_pass_kind(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The declaration is what does the work — proved by holding the input fixed.

    Byte-identical cyanrip output is fed to two workers; the only difference is
    what the call site said the pass was. The album-declared run reproduces the
    field behaviour (a ~35% bar for track 5 of 14); the securing-declared run does
    not. If the distinguishing mechanism were a heuristic over the numbers, both
    runs would have to behave the same, because the numbers are the same.
    """
    lines = ["Disc tracks:    14", *_cyanrip_read_lines(5, reads=2)]

    as_album, clock_a, backend_a, sig_a = _police_worker(tmp_path, monkeypatch)
    _run_pass(as_album, backend_a, clock_a, lines, pass_kind="album")

    as_refix, clock_b, backend_b, sig_b = _police_worker(tmp_path, monkeypatch)
    _run_pass(
        as_refix,
        backend_b,
        clock_b,
        lines,
        pass_kind=rip_worker_module._PASS_REFIX,
        only_tracks=(5,),
        output_dir=tmp_path / "refix-tmp",
    )

    album_peak = max(overall for overall, _ in sig_a.progress)
    refix_peak = max(overall for overall, _ in sig_b.progress)
    assert album_peak < 45.0, (
        f"the album-declared run reached {album_peak:.2f}%, so it is NOT reproducing "
        "the album mapping (track 5 of 14 lands near 35%) and this comparison "
        "proves nothing"
    )
    assert refix_peak > 90.0, (
        f"the securing-declared run put the bar at {refix_peak:.2f}%; the securing "
        "pass must hold in the reserved post-rip band, not rewind into the read band"
    )
    assert any("of 14" in s for s in sig_a.statuses), (
        "the album-declared run did not produce the 'of 14' wording, so the "
        "contrast below is not measuring the label"
    )
    assert not any("of 14" in s for s in sig_b.statuses), (
        "the securing-declared run still labels itself in album terms"
    )


def test_the_secure_reread_hold_inside_the_album_pass_is_unchanged(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Case (i) must be untouched. A `-Z` re-read INSIDE the whole-disc pass is a
    different situation from the post-rip securing pass: there the album's
    remaining work genuinely has not changed, so holding the album estimate is the
    honest answer, and recomputing it from the pinned fraction is the b8 explosion
    (54m -> 5h40m in 70 seconds).

    Written as the converse of the change above, because "give the securing pass
    its own model" is one careless generalisation away from "stop holding during
    every re-read", which would silently restore that explosion.
    """
    worker, clock = _rip_lines_worker(tmp_path, monkeypatch)
    _feed_lines(worker, clock, 3, [float(p) for p in range(10, 101, 5)], 10.0)
    baseline = worker._smoothed_remaining_s
    assert baseline is not None, (
        "no album estimate was established, so 'it was held' would be vacuous"
    )
    assert worker._pass_kind == rip_worker_module._PASS_ALBUM, (
        "the fixture is not in an album pass; this test would then be checking the "
        "securing path and calling it the album path"
    )
    shown = _feed_lines(worker, clock, 3, [5.0, 9.0, 13.0, 17.0, 21.0, 25.0], 10.0)
    assert worker._reread_pass == 1, "no re-read was detected; nothing was held"
    assert worker._smoothed_remaining_s == baseline, (
        "the album estimate moved while the album bar was pinned by an in-pass "
        "re-read — the b8 hold has been lost"
    )
    assert len(shown) >= 5
    for text in shown:
        assert "verifying track 3" in text, (
            f"the in-pass re-read stopped explaining itself: {text!r}"
        )
        assert "left" in text, f"the held estimate vanished: {text!r}"
        # The securing wording must not leak into the album pass: it would tell a
        # user mid-album that the disc was finished and being checked.
        assert "left in this read" not in text and "left in re-read" not in text, (
            f"the securing pass's per-read wording leaked into an album pass: {text!r}"
        )
    states = [s.get("state") for s in worker.eta_trace]
    assert "rereading" in states, f"the in-pass hold stopped being traced: {states}"
    assert not [s for s in states if str(s).startswith("securing")], (
        f"an album pass recorded a securing state: {states}"
    )


def test_the_securing_pass_borrows_the_rippers_eta_only_where_we_have_none(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """cyanrip's own per-op ETA is a SECOND signal here, not a replacement.

    CLAUDE.md: "the fix for a signal going quiet is a second signal, not an
    exemption". Our own measurement does not exist for the first tick of a read
    (there is no window yet) — and that is the only place the ripper's number is
    used. Once we can measure, ours wins, and every borrowed sample is labelled so
    the trace never passes the dependency's claim off as our measurement.

    On the field rip the ripper said "3s" and was right while our album model said
    43 minutes; that is why it is worth having, and its history of printing "822h"
    at 0.01% is why it is not promoted.
    """
    worker, clock, backend, _signals = _police_worker(tmp_path, monkeypatch)
    _run_pass(
        worker,
        backend,
        clock,
        [
            # One read: the first line has no window behind it, the rest do.
            "Ripping track 5, progress - 4.00%, ETA - 40s",
            *[
                f"Ripping track 5, progress - {pct:.2f}%, ETA - 40s"
                for pct in range(8, 101, 4)
            ],
        ],
        pass_kind=rip_worker_module._PASS_REFIX,
        only_tracks=(5,),
        output_dir=tmp_path / "refix-tmp",
    )
    samples = _securing_samples(worker)
    assert len(samples) >= 5, f"too few securing samples to judge: {len(samples)}"
    borrowed = [s for s in samples if s["state"] == "securing_from_ripper"]
    measured = [s for s in samples if s["state"] == "securing"]
    assert len(borrowed) == 1, (
        f"expected exactly one borrowed sample (the first tick of the read, before "
        f"a rate window exists); got {len(borrowed)}: "
        f"{[s['state'] for s in samples]}"
    )
    assert borrowed[0]["our_eta_seconds"] == 40, (
        f"the borrowed value is not the ripper's own number: {borrowed[0]}"
    )
    assert len(measured) >= 4, (
        f"only {len(measured)} sample(s) came from our own measurement — the "
        "ripper's estimate has become the primary source, which it must not be"
    )
    # Ours diverges from the ripper's constant 40s, which is the proof that the
    # later samples are measurements and not the borrowed number carried forward.
    assert any(s["our_eta_seconds"] != 40 for s in measured), (
        "every 'measured' sample equals the ripper's own figure, so nothing here "
        "distinguishes a measurement from a passthrough"
    )


def test_a_reads_opening_estimate_is_not_a_warning_and_is_said_once_a_pass(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The owner's run of 2026-12-23 logged "securing pass: computed 189720s
    remaining" 116 times as warnings. Every one was cyanrip's own estimate at
    0.00 % of a read, which it opens with on nearly every read, before we have
    measured anything. It is noted once per pass, for a debug log."""
    worker, clock, backend, _signals = _police_worker(tmp_path, monkeypatch)
    reads = [
        line
        for _read in range(6)
        for line in (
            "Ripping track 5, progress - 0.00%, ETA - 52h 42m",
            "Ripping track 5, progress - 0.01%, ETA - 27h 1m",
            *(
                f"Ripping track 5, progress - {pct:.2f}%, ETA - 40s"
                for pct in range(4, 101, 8)
            ),
        )
    ]
    with caplog.at_level(logging.DEBUG, logger=rip_worker_module.__name__):
        for said in (1, 2):  # twice: a second pass says it again, once
            _run_pass(
                worker,
                backend,
                clock,
                reads,
                pass_kind=rip_worker_module._PASS_REFIX,
                only_tracks=(5,),
                output_dir=tmp_path / "refix-tmp",
            )
            noted = [r for r in caplog.records if "no time is shown" in r.message]
            assert [r.levelno for r in noted] == [logging.DEBUG] * said
            assert "cyanrip's own opening estimate is 189720s" in noted[-1].message
    held = [s for s in _securing_samples(worker) if s["state"] == "securing_held"]
    assert len(held) >= 12, "the reads never opened with a refused estimate"


def test_a_time_left_we_worked_out_ourselves_and_refused_is_a_warning(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The other kind, kept loud: our own figure can only leave the range when a
    percentage is wrong, so quietening cyanrip's must not quieten ours."""
    worker, clock, backend, _signals = _police_worker(tmp_path, monkeypatch)
    with caplog.at_level(logging.DEBUG, logger=rip_worker_module.__name__):
        _run_pass(
            worker,
            backend,
            clock,
            [
                f"Ripping track 5, progress - {pct:.2f}%, ETA - 40s"
                for pct in range(80, 131, 5)
            ],
            pass_kind=rip_worker_module._PASS_REFIX,
            only_tracks=(5,),
            output_dir=tmp_path / "refix-tmp",
        )
    noted = [r for r in caplog.records if "no time is shown" in r.message]
    assert [r.levelno for r in noted] == [logging.WARNING], [r.message for r in noted]
    assert "we computed -" in noted[0].message


_PROVIDER_CONTRACT = (
    Path(__file__).resolve().parents[1]
    / "docs"
    / "handshake"
    / "inbound"
    / "artifacts"
    / "round-07-lap-25-provider-contract-g9048082.md"
)


def test_cyanrip_eta_parser_covers_every_shape_the_provider_contract_publishes(
    qapp: QApplication,
) -> None:
    """Read the shapes out of the FORK'S OWN published contract, not out of memory.

    CLAUDE.md: when a committed artifact can settle the question, the test should
    read the artifact — anything else pins a belief about it. §P2a of the round-7
    provider contract lists cyanrip's ETA segment formats; each is turned into a
    concrete string here and put through the real parser.
    """
    assert _PROVIDER_CONTRACT.is_file(), (
        f"the provider contract is missing at {_PROVIDER_CONTRACT}; this test "
        "cannot verify against an artifact that is not there"
    )
    text = _PROVIDER_CONTRACT.read_text(encoding="utf-8")
    formats = re.findall(
        r"^\|\s*\d+\s*\|\s*`,\s*ETA\s*-\s*([^`]+)`\s*\|\s*$", text, re.M
    )
    assert len(formats) >= 3, (
        f"found {len(formats)} ETA format row(s) in the provider contract "
        f"({formats}); the parser's coverage claim cannot be checked against fewer "
        "than the three shapes it is written for"
    )
    checked = 0
    for fmt in formats:
        # printf → a concrete sample. `%ih %im` → "7h 7m", `%llds` → "42s".
        sample = fmt.replace("%lld", "42").replace("%i", "7").strip()
        parsed = rip_worker_module._cyanrip_eta_seconds(sample)
        assert parsed is not None and parsed > 0, (
            f"the parser could not read {sample!r}, built from the contract's own "
            f"format {fmt!r} — a shape cyanrip is documented to print"
        )
        checked += 1
    assert checked >= 3, "fewer shapes were actually exercised than were found"
    # The exact values, so "it returned a number" is not mistaken for "it returned
    # the right number".
    assert rip_worker_module._cyanrip_eta_seconds("1h 5m") == 3900
    assert rip_worker_module._cyanrip_eta_seconds("3m") == 180
    assert rip_worker_module._cyanrip_eta_seconds("3s") == 3


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "   ",
        "soon",
        "-3s",
        "3 seconds",
        "99999999999999999999h",
        "ETA - 3s",
        "3s3s3s",
        "\x00s",
        "m",
    ],
)
def test_cyanrip_eta_parser_refuses_junk_without_raising(
    qapp: QApplication, raw: str | None
) -> None:
    """It parses EXTERNAL text on the rip's read loop, where an exception ends the
    rip — so it must never raise, and it must not answer confidently about input it
    does not understand. The empty/whitespace cases are the specific trap: every
    group in the pattern is optional, so a naive version matches "" and reports a
    confident zero seconds remaining."""
    assert rip_worker_module._cyanrip_eta_seconds(raw) is None


def test_the_trace_says_which_kind_of_pass_each_sample_came_from(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Why the field trace was hard to read: 47 samples said "Ripping track 5 of
    14" at 35.45% and nothing in the record said they came from a separate
    one-track re-rip that ran after the album finished. Two samples with the same
    `overall_percent` mean different things depending on the pass, so the pass has
    to be in the sample."""
    worker, clock, backend, _signals = _police_worker(tmp_path, monkeypatch)
    _run_pass(worker, backend, clock, _album_tail_lines(), pass_kind="album")
    _run_pass(
        worker,
        backend,
        clock,
        ["Disc tracks:    14", *_cyanrip_read_lines(5, reads=2)],
        pass_kind=rip_worker_module._PASS_REFIX,
        only_tracks=(5,),
        output_dir=tmp_path / "refix-tmp",
    )
    trace = worker.eta_trace
    assert len(trace) >= 15, f"only {len(trace)} trace sample(s) recorded"
    assert all("pass_kind" in s for s in trace), (
        "a sample carries no pass kind, so it cannot be attributed to a pass"
    )
    kinds = {s["pass_kind"] for s in trace}
    assert kinds == {rip_worker_module._PASS_ALBUM, rip_worker_module._PASS_REFIX}, (
        f"the trace does not distinguish the two passes it recorded: {kinds}"
    )
    album = [s for s in trace if s["pass_kind"] == rip_worker_module._PASS_ALBUM]
    refix = [s for s in trace if s["pass_kind"] == rip_worker_module._PASS_REFIX]
    assert len(album) >= 5 and len(refix) >= 5, (
        f"one side is nearly empty (album={len(album)}, refix={len(refix)}), so the "
        "state assertions below would be near-vacuous"
    )
    assert all(str(s["state"]).startswith("securing") for s in refix), (
        f"a securing sample was labelled with an album branch: "
        f"{sorted({str(s['state']) for s in refix})}"
    )
    assert not any(str(s["state"]).startswith("securing") for s in album), (
        f"an album sample was labelled with a securing branch: "
        f"{sorted({str(s['state']) for s in album})}"
    )


# --- Waiting for the ripper to finish WRITING its log ------------------------
#
# The 2026-09-09 rig run, §I: a cancelled rip's log was read 6.1 s before the
# ripper finished writing it, and three archival surfaces published the absence as
# a finding. The wrapper we signal is the host-side Distrobox export; the process
# that writes the log lives in the container and outlives it, so the wrapper's exit
# proves nothing. `_await_ripper_log` is what closes that window.


def _log_with_footer(tmp_path: Path) -> Path:
    """A log carrying a REAL cyanrip footer line, read out of the corpus.

    Not a hand-typed `Log FUN512:`: the shape is the whole subject, and a typed
    one pins my belief about it rather than the parser's behaviour.
    """
    corpus = (
        Path(__file__).resolve().parent.parent
        / "output_reference"
        / "cyanrip_fork_flac"
        / "cyanrip_fork_police_classics.log"
    )
    footer = next(
        line
        for line in corpus.read_text(errors="replace").splitlines()
        if line.startswith("Log FUN512:")
    )
    path = tmp_path / "signed.log"
    path.write_text(f"Ripping finished at 2026-09-09\n{footer}\n", encoding="utf-8")
    return path


def test_a_rip_read_to_eof_does_not_wait_for_its_log(tmp_path: Path) -> None:
    """The normal path must cost nothing.

    `_cancelled` is False, so the read loop reached EOF, so the writer closed its
    stdout, so the footer is already there. A wait here would tax every successful
    rip for a bug that only exists on a cancel.
    """
    worker = RipWorker(_FakeBackend(), _params(tmp_path))
    lines: list[str] = []
    worker.log_line.connect(lines.append)
    log = _log_with_footer(tmp_path)

    settle = worker._await_ripper_log(str(log))

    assert settle.is_settled
    assert settle.waited_s == 0.0
    # AND it says nothing. The zero-wait assertion above holds even if the
    # cancelled branch were taken, because the settle short-circuits on a log
    # that already has its footer — so on its own it does not distinguish the two
    # paths (`revert_probe.py` graded it `unaffected` when the branch was forced).
    # A successful rip announcing "the rip was cancelled, so the ripper may still
    # be writing its log" is a false sentence in the log a user reads, and this is
    # the assertion that catches it.
    assert lines == [], f"a clean finish narrated a wait it did not perform: {lines}"


def test_a_cancelled_rip_waits_for_the_footer_and_says_so(tmp_path: Path) -> None:
    """The regression test. The wait is announced, not silent.

    A 20-second pause with no explanation is the "working feature that FEELS
    broken" the maintainer reports as a bug, so the reason goes to the rip log
    before the wait, not after it.
    """
    worker = RipWorker(_FakeBackend(), _params(tmp_path))
    lines: list[str] = []
    worker.log_line.connect(lines.append)
    worker._cancelled = True
    # Abandon immediately so the test does not actually sit out the deadline —
    # what is under test here is that the wait was ENTERED and narrated.
    worker.abandon_log_wait()
    unsigned = tmp_path / "unsigned.log"
    unsigned.write_text("Ripping...\n", encoding="utf-8")

    settle = worker._await_ripper_log(str(unsigned))

    assert not settle.is_settled
    joined = "\n".join(lines)
    assert "the rip was cancelled" in joined, joined
    assert "writing its log" in joined, joined
    # The not-settled reason is surfaced too: a diagnosis we captured and never
    # showed is the same bug from the user's side.
    assert "NOT DETERMINED" in joined, joined


def test_the_wait_budget_outlasts_the_force_stop_rescue(tmp_path: Path) -> None:
    """The number is DERIVED, and this is what it has to be bigger than.

    The in-container reader normally writes its footer *because* the GUI's
    force-stop rescue reaches it — measured at +4.9 s, footer at +6.6 s. A budget
    shorter than that countdown could never see the footer, so the wait would be
    theatre.

    **Asserted on the budget the worker ANNOUNCES, not on a mention of the
    constant in its source.** The first version of this test grepped
    `inspect.getsource` for ``drive_control.FORCE_STOP_COUNTDOWN_S`` — and passed
    with the budget reverted to zero, because the method's own **docstring** names
    that constant. `scripts/revert_probe.py` graded it VACUOUS, which is the
    second time in this repo a detector has looked for a *mention* where a
    *behaviour* was meant. The lesson generalises: when a check matches on a
    label, the subject's own prose is the likeliest place to satisfy it.
    """
    import re

    from platterpus import drive_control

    worker = RipWorker(_FakeBackend(), _params(tmp_path))
    lines: list[str] = []
    worker.log_line.connect(lines.append)
    worker._cancelled = True
    worker.abandon_log_wait()  # so the test does not sit out the real budget
    unsigned = tmp_path / "unsigned.log"
    unsigned.write_text("Ripping...\n", encoding="utf-8")

    worker._await_ripper_log(str(unsigned))

    announced = re.search(r"Waiting up to (\d+(?:\.\d+)?)s", "\n".join(lines))
    assert announced, f"the wait announced no budget at all: {lines}"
    budget = float(announced.group(1))
    assert budget > drive_control.FORCE_STOP_COUNTDOWN_S, (
        f"the wait budget ({budget}s) does not outlast the force-stop rescue "
        f"({drive_control.FORCE_STOP_COUNTDOWN_S}s), so it could never see the "
        f"footer the rescue causes to be written"
    )
    # And the read the rescue's SIGTERM lands in: cyanrip stops only once it
    # returns, and the 2026-10-04 disc took 54 s over one. A budget that ends
    # before the longest read filed (half the grace) cannot see that footer.
    longest_read_filed = drive_control.READER_TERM_GRACE_S / 2
    assert budget >= drive_control.FORCE_STOP_COUNTDOWN_S + longest_read_filed, (
        f"the wait budget ({budget}s) ends before a reader in the longest read "
        f"filed ({longest_read_filed:.0f}s) can answer the rescue's SIGTERM"
    )


def test_the_budget_derives_from_the_countdown_rather_than_restating_it() -> None:
    """One number, two readers — checked in the CODE, with the prose stripped.

    Companion to the test above, and narrower on purpose: that one proves the
    budget is big enough *today*, this one proves it cannot silently stop being so
    when somebody raises the countdown. The docstring is cut off before matching,
    because the docstring is what made the first version of this check vacuous.
    """
    import inspect

    from platterpus.workers.rip_worker import cancelled_log_wait_s

    body = inspect.getsource(RipWorker._await_ripper_log)
    # Everything after the closing triple-quote of the docstring. A literal-text
    # match against a method that documents its own constants is not a check.
    _, _, method_code = body.partition('"""')
    _, _, method_code = method_code.partition('"""')
    assert method_code.strip(), "could not separate the method body from its docstring"
    # The wait asks the one function for its number rather than summing its own.
    assert "cancelled_log_wait_s()" in method_code, (
        "the wait no longer takes its budget from `cancelled_log_wait_s`, so the "
        "acceptance script's cancel section is held to a different number"
    )
    _, _, code = inspect.getsource(cancelled_log_wait_s).partition('"""')
    _, _, code = code.partition('"""')
    assert code.strip(), "could not separate the function body from its docstring"
    assert "drive_control.FORCE_STOP_COUNTDOWN_S" in code, (
        "the wait budget does not derive from the rescue countdown it must "
        "outlast — two expressions of one number is how they came to disagree"
    )
    assert "_RIPPER_EXIT_GRACE_S" in code, (
        "the budget does not include the ripper's own flush allowance for "
        "closing the FLAC it was writing"
    )
    assert "drive_control.READER_TERM_GRACE_S" in code, (
        "the budget does not derive from the read grace, so raising the grace "
        "for a slower disc would leave this wait short of it"
    )


def test_abandon_log_wait_is_reachable_from_the_windows_shutdown_path() -> None:
    """A cancel that nothing calls is a false promise (`CLAUDE.md`, rule 9).

    `RipHandle.cancel` was fully implemented and called from nowhere for months,
    and the docstring that described the escalation was documentation of an
    intention. So this greps for the CALL SITE, in the teardown path, rather than
    trusting that the method exists.
    """
    import inspect

    from platterpus.ui.main_window_rip import RipMixin

    source = inspect.getsource(RipMixin._stop_rip_on_shutdown)
    assert "abandon_log_wait()" in source, (
        "nothing releases the rip worker from its bounded log wait at window "
        "close, so closing the app mid-cancel can sit out a deadline it cannot "
        "meet — the frozen-window bug"
    )


def test_the_verification_is_told_whether_the_writer_finished(tmp_path: Path) -> None:
    """The plumbing, asserted end to end at the worker's own boundary.

    Two surfaces used to answer *"is this log complete"* — the verifier and the
    window's parse — and both read a file that was still being written. This pins
    the half the worker owns: whatever `_await_ripper_log` concluded is what the
    backend is told, unchanged.
    """
    seen: list[bool] = []

    class _RecordingBackend(_FakeBackend):
        def verify_log(self, log_path, *, writer_finished: bool = True):  # type: ignore[no-untyped-def]
            seen.append(writer_finished)
            return super().verify_log(log_path, writer_finished=writer_finished)

    worker = RipWorker(_RecordingBackend(), _params(tmp_path))
    worker._verify_ripper_log(str(_log_with_footer(tmp_path)), writer_finished=False)
    worker._verify_ripper_log(str(_log_with_footer(tmp_path)), writer_finished=True)
    assert seen == [False, True], seen


# --- Who ended the rip: a signal Platterpus did not send ------------------


def test_a_ripper_killed_from_outside_is_explained_not_called_undiagnosed(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Exit 137 with no cancel must reach the user as what it is.

    The 2026-09-24 acceptance run's whole-disc rip printed ``Trying to quit``,
    exited 137 (SIGKILL through the Distrobox wrapper) 87 ms later, and the next
    call through the wrapper found the container stopped. Nobody had cancelled.
    The status line read *"Rip failed — no diagnosis was captured"*, because the
    only feed into ``failure_hint`` was a matched line of the ripper's output — and
    a killed process prints no diagnosis of its own. The exit status WAS the
    diagnosis, and it was on the worker the whole time.
    """
    handle = _FakeHandle(
        lines=[
            "Tracks:",
            "Ripping and encoding track 1, progress - 40.68%",
            "Trying to quit",
        ],
        exit_code=137,
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)
    worker.start_rip()

    assert sigs.finished and sigs.finished[0][0] is False
    hint = worker.failure_hint
    assert "stopped from outside Platterpus" in hint, hint
    assert "SIGKILL" in hint and "exit 137" in hint, hint
    assert "Trying to quit" in hint, (
        "the ripper's own stop notice is evidence it was asked to stop before it "
        f"was killed, and the sentence dropped it: {hint!r}"
    )
    assert handle.terminate_calls == 0, "the test's premise: WE sent no signal"


def test_a_rip_we_stopped_is_never_described_as_stopped_from_outside(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The mirror, and the direction that would be a false accusation.

    Two ways Platterpus ends the ripper itself: the user's Cancel, and the reaper's
    escalation when the ripper outlives its output (SIGTERM then SIGKILL on the
    group). Either ends in a signal death, and telling the user "something on this
    computer" did it would send them looking for a culprit that is us.
    """
    cancelled = _FakeHandle(lines=["x"], exit_code=143)
    worker = RipWorker(_FakeBackend(handle=cancelled), _params(tmp_path))
    worker.cancel()
    worker.start_rip()
    assert "outside" not in worker.failure_hint, worker.failure_hint

    escalated = _FakeHandle(lines=["x"], never_exits=True, cancel_returns=-9)
    worker2 = RipWorker(_FakeBackend(handle=escalated), _params(tmp_path))
    worker2.start_rip()
    assert escalated.cancel_calls == 1, "the premise: the reaper escalated"
    assert "outside" not in worker2.failure_hint, worker2.failure_hint


def test_an_ordinary_failure_exit_gets_no_signal_story(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Exit 1 is cyanrip's own "I refused / I failed", whose reason is in its
    output. Explaining it as a signal would be inventing a cause."""
    handle = _FakeHandle(lines=["x"], exit_code=1)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    assert worker.failure_hint == "", worker.failure_hint


# --- Which kind of failure: the fork's exit classes from release 36 ---------

#: `.25`, fork release 36, the first build that emits the classes; and `.24`,
#: release 35, the last that does not (`fork_source.FORK_RELEASE_SEQ_BY_PIN`).
_WITH_CLASSES_TAG = "platterpus-fork-g5f1d036"
_BEFORE_CLASSES_TAG = "platterpus-fork-g93afa15"


def test_a_disc_or_drive_exit_says_so_after_cyanrips_own_words(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Exit 74 from `.25` reaches the user as a disc-or-drive failure.

    The status line is built from `failure_hint`, and until the classes were read
    a 74 produced the same hint as a 1: whatever line cyanrip printed, or nothing.
    The ripper had said which KIND of failure it was, and we did not pass it on.
    cyanrip's own sentence still leads (CLAUDE.md: show the dependency's own
    sentence), and the album pass's build tag is kept for the report.
    """
    handle = _FakeHandle(
        lines=["Unable to open device!"], exit_code=74, build_tag=_WITH_CLASSES_TAG
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    hint = worker.failure_hint
    assert hint.startswith("Unable to open device!"), hint
    assert "The disc or the drive failed" in hint and "exited 74" in hint, hint
    assert worker.ripper_exit_code == 74
    assert worker.ripper_build_tag == _WITH_CLASSES_TAG


def test_a_refused_argument_exit_says_cyanrip_refused_it(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Exit 64 from `.25` says cyanrip refused an argument or flag, not the drive."""
    handle = _FakeHandle(lines=["x"], exit_code=64, build_tag=_WITH_CLASSES_TAG)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    hint = worker.failure_hint
    assert "cyanrip refused an argument or a flag" in hint, hint
    assert "disc or the drive failed" not in hint, hint


@pytest.mark.parametrize("tag", [_BEFORE_CLASSES_TAG, "release", "", "g1a2b3c4"])
@pytest.mark.parametrize("code", [64, 74])
def test_a_build_without_the_classes_is_never_given_one(
    qapp: QApplication, tmp_path: Path, tag: str, code: int
) -> None:
    """A 64 or 74 from a build that cannot emit the classes gets no class story.

    `.24` and stock cyanrip exit 1 for a refusal and for a drive failure alike, so
    a 74 from them is not cyanrip saying "the drive"; an unplaceable build is not
    determined. Telling the user the drive failed would be inventing a cause.
    """
    handle = _FakeHandle(lines=["x"], exit_code=code, build_tag=tag)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    assert worker.failure_hint == "", worker.failure_hint


def test_a_cancelled_rip_gets_no_class_story(
    qapp: QApplication, tmp_path: Path
) -> None:
    """A rip the user cancelled is described by the cancel, whatever it exited."""
    handle = _FakeHandle(lines=["x"], exit_code=74, build_tag=_WITH_CLASSES_TAG)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.cancel()
    worker.start_rip()
    assert "disc or the drive" not in worker.failure_hint, worker.failure_hint


@pytest.mark.parametrize(
    ("line", "outcome"),
    [
        ("Track 1 read successfully!", "✓"),  # .14 and later — the pinned build
        ("Track 1 read with errors.", "with errors"),
        ("Track 1 ripped and encoded successfully!", "✓"),  # <= .13, archived logs
        # The fork's proposed rename (round 36 lap 8 S26), read before it ships.
        ("Track 1 read with no error reported.", "✓"),
    ],
)
def test_a_finished_track_is_marked_done_on_every_build_wording(
    qapp: QApplication, tmp_path: Path, line: str, outcome: str
) -> None:
    """The live "track done" signal must fire on the wording the pinned build prints.

    The worker kept its own copy of this pattern, matching only `<= .13`'s
    "ripped and encoded" — so on `.14` (our pin) and `.15` it never fired. On the
    2026-09-24 real test every row still read "⟳ Ripping" under "Done — all 14
    tracks ripped cleanly", and the per-track partial report, the one record that
    survives a SIGKILL, was never written. The parser had the new wording; the
    worker now reads the parser's pattern.
    """
    handle = _FakeHandle(lines=["Disc tracks:    2", line], exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)
    worker.start_rip()
    assert sigs.completed_tracks == [1], (line, sigs.completed_tracks)
    assert any(s.startswith(f"Track 1 done {outcome}") for s in sigs.statuses), (
        sigs.statuses
    )


def test_the_rippers_output_is_screened_for_the_record_and_the_log_pane(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Critical rule #12, the inbound half, at the worker that reads the pipe.

    Control characters become visible escapes, an over-long line keeps its head
    and tail, a byte that was not UTF-8 is counted, and the capture says what was
    screened. Until 2026-09-25 nothing did any of this: the rule described a
    screen the code did not have.
    """
    from platterpus import inbound_text

    long_line = "Invoked as: " + "x" * (inbound_text.MAX_LINE_CHARS + 500) + " END"
    handle = _FakeHandle(
        [
            "cyanrip 0.9.4",
            "Track 1 title: bad\x00byte\x1b[2J",
            long_line,
            "not \ufffd utf-8",
            "an ordinary line",
        ]
    )
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    shown: list[str] = []
    worker.log_line.connect(shown.append)
    worker.start_rip()

    captured = worker.captured_stdout
    assert "bad\\x00byte\\x1b[2J" in captured
    assert "\x00" not in captured and "\x1b" not in captured
    assert "characters of this line elided here" in captured and " END" in captured
    assert "an ordinary line" in captured
    assert captured.splitlines()[-1].startswith(
        "[platterpus] 3 line(s) of this output were screened"
    ), captured.splitlines()[-1][:200]
    pane = [s for s in shown if "bad" in s or "Invoked" in s]
    assert pane and all("\x00" not in s and "\x1b" not in s for s in pane)
    assert max(len(s) for s in shown) < inbound_text.MAX_LINE_CHARS + 200


def test_clean_ripper_output_carries_no_screening_note(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The note appears only when screening changed something, or it is noise."""
    handle = _FakeHandle(["cyanrip 0.9.4", "Track 1 title: Café"])
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    assert "Track 1 title: Café" in worker.captured_stdout
    assert "were screened" not in worker.captured_stdout


# --- A track's outcome line is kept in the capture (round 30 lap 9 S29) -----------
#
# The fork read the 2026-10-05 Full run's capture
# (cyanrip@89e9b4d:docs/rig-2026-10-05-174a134/rips/
# full-acceptance-angle-bracket.ripper-stdout.txt) and found no `Track N read
# successfully!` in it. Counted there: 16 `Flushing encoders...` lines (the album
# pass's 14 tracks and the securing pass's 2), every one followed directly by
# `Summary:`, where the outcome line belongs. The worker classed it as a redraw
# (`_progress_for` returns a value for it, to peg the bar) and kept only lines that
# were not progress. From cyanrip `.20` that line is the one that says a track read
# with errors (their lap 9 S9/S10), so the drop lost a verdict.

#: cyanrip's stdout around two tracks, in the order `cyanrip_main.c` prints it:
#: the redraws (each a `\r` turned into its own line by universal newlines), then
#: `\nFlushing encoders...\n` (stdout only), then the outcome line.
#: (cyanrip@f6d72c0:src/cyanrip_main.c:1031-1037 for the redraw, :1282 for the
#: flush notice, :1352-1354 for the outcome.)
_TWO_TRACK_STDOUT: tuple[str, ...] = (
    "Disc tracks:    4",
    "Ripping and encoding track 3, progress - 0.01%, ETA - 3m, errors - 0",
    "Ripping and encoding track 3, progress - 50.00%, ETA - 1m, errors - 0",
    "Ripping and encoding track 3, progress - 99.99%, ETA - 0s, errors - 0",
    "Ripping and encoding track 3, progress - 100.00%, ETA - 0s, errors - 0",
    "Flushing encoders...",
    "Track 3 read successfully!",
    "Summary:",
    "Ripping and encoding track 4, progress - 0.01%, ETA - 3m, errors - 0",
    "Ripping and encoding track 4, progress - 100.00%, ETA - 0s, errors - 7",
    "Flushing encoders...",
    "Track 4 read with errors.",
    "Summary:",
)


def test_a_tracks_outcome_line_is_kept_in_the_capture_in_order(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Both outcome lines are in the capture the report embeds, where cyanrip put them."""
    handle = _FakeHandle(lines=_TWO_TRACK_STDOUT, exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()

    kept = worker.captured_stdout.splitlines()
    for outcome in ("Track 3 read successfully!", "Track 4 read with errors."):
        assert outcome in kept, (
            f"{outcome!r} was dropped from the capture, which the report calls the "
            f"record of what the ripper said; kept: {kept!r}"
        )
    # In stream order: each outcome after its track's flush notice, before its block.
    i3 = kept.index("Track 3 read successfully!")
    i4 = kept.index("Track 4 read with errors.")
    assert kept[i3 - 1] == "Flushing encoders..." and kept[i3 + 1] == "Summary:"
    assert kept[i4 - 1] == "Flushing encoders..." and kept[i4 + 1] == "Summary:"
    assert i3 < i4


def test_redraw_runs_keep_first_and_last_and_count_the_rest(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Redraws are thinned, not dropped unmarked: what the capture leaves out, it counts.

    Track 3's run has four redraws (two kept, two counted), track 4's has two (both
    kept, nothing to count). Every redraw the ripper printed is either in the
    capture or in a marker's count, which is the claim the report's label makes.
    """
    handle = _FakeHandle(lines=_TWO_TRACK_STDOUT, exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()

    kept = worker.captured_stdout.splitlines()
    marker = f"[platterpus] … 2 {REDRAW_ELISION_PHRASE} …"
    assert kept == [
        "Disc tracks:    4",
        "Ripping and encoding track 3, progress - 0.01%, ETA - 3m, errors - 0",
        marker,
        "Ripping and encoding track 3, progress - 100.00%, ETA - 0s, errors - 0",
        "Flushing encoders...",
        "Track 3 read successfully!",
        "Summary:",
        "Ripping and encoding track 4, progress - 0.01%, ETA - 3m, errors - 0",
        "Ripping and encoding track 4, progress - 100.00%, ETA - 0s, errors - 7",
        "Flushing encoders...",
        "Track 4 read with errors.",
        "Summary:",
    ], kept
    fed = sum("progress - " in line for line in _TWO_TRACK_STDOUT)
    shown = sum("progress - " in line for line in kept)
    counted = sum(
        int(m.group(1))
        for m in (re.match(r"\[platterpus\] … (\d+) progress", ln) for ln in kept)
        if m
    )
    assert fed == 6 and shown + counted == fed, (fed, shown, counted)


def test_outcome_lines_reach_the_pane_and_app_log_while_redraws_stay_throttled(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The throttle still applies to redraws, and only to redraws.

    The clock is frozen, so every redraw after the first falls inside the 0.1 s
    window whatever the machine's load: exactly one reaches the pane. Each outcome
    line used to go through that same throttle, which is how one of six app logs
    on 2026-10-04 carried one (the fork's lap 9 S29).
    """
    import logging

    monkeypatch.setattr(rip_worker_module.time, "monotonic", lambda: 1_000.0)
    handle = _FakeHandle(lines=_TWO_TRACK_STDOUT, exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)
    with caplog.at_level(logging.DEBUG, logger="platterpus.workers.rip_worker"):
        worker.start_rip()

    pane = _ripper_lines(sigs.log_lines)
    assert sum("progress - " in line for line in pane) == 1, pane
    for outcome in ("Track 3 read successfully!", "Track 4 read with errors."):
        assert outcome in pane, pane
        assert any(r.getMessage() == f"cyanrip │ {outcome}" for r in caplog.records)


def test_the_app_log_collapses_a_run_of_redraws_and_counts_the_rest(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R14: a run's first and last redraw reach the app log as the ripper wrote them,
    with a marker counting the redraws between; and each run is written before the
    line that ends it, so the log keeps the stream's order."""
    import logging

    monkeypatch.setattr(rip_worker_module.time, "monotonic", lambda: 1_000.0)
    handle = _FakeHandle(lines=_TWO_TRACK_STDOUT, exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    with caplog.at_level(logging.DEBUG, logger="platterpus.workers.rip_worker"):
        worker.start_rip()

    logged = [
        r.getMessage().split("cyanrip │ ", 1)[1]
        for r in caplog.records
        if r.getMessage().startswith("cyanrip │ ")
    ]
    assert logged[: logged.index("Summary:") + 1] == [
        "Disc tracks:    4",
        "Ripping and encoding track 3, progress - 0.01%, ETA - 3m, errors - 0",
        "[platterpus] … 2 progress redraws elided here …",
        "Ripping and encoding track 3, progress - 100.00%, ETA - 0s, errors - 0",
        "Flushing encoders...",
        "Track 3 read successfully!",
        "Summary:",
    ], logged


def test_a_stream_that_ends_mid_read_still_logs_the_runs_last_line(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R14: when the ripper's output stops inside a run (a crash, a kill), the log
    must still say how far the read got, not stop on the run's first line."""
    import logging

    monkeypatch.setattr(rip_worker_module.time, "monotonic", lambda: 1_000.0)
    lines = (
        "Disc tracks:    4",
        "Ripping and encoding track 3, progress - 0.01%, ETA - 3m, errors - 0",
        "Ripping and encoding track 3, progress - 12.00%, ETA - 3m, errors - 0",
        "Ripping and encoding track 3, progress - 37.50%, ETA - 2m, errors - 1",
    )
    handle = _FakeHandle(lines=lines, exit_code=1)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    with caplog.at_level(logging.DEBUG, logger="platterpus.workers.rip_worker"):
        worker.start_rip()

    logged = [
        r.getMessage().split("cyanrip │ ", 1)[1]
        for r in caplog.records
        if r.getMessage().startswith("cyanrip │ ")
    ]
    assert logged[-3:] == [
        "Ripping and encoding track 3, progress - 0.01%, ETA - 3m, errors - 0",
        "[platterpus] … 1 progress redraws elided here …",
        "Ripping and encoding track 3, progress - 37.50%, ETA - 2m, errors - 1",
    ], logged


def test_outcome_lines_still_drive_the_live_display(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The bar, the status line and the row's Done mark still follow outcome lines.

    The capture's decision changed; `_progress_for` did not. Each outcome line
    still pegs its track's slice (task 100), names the track in the status, and
    marks the row done.
    """
    handle = _FakeHandle(lines=_TWO_TRACK_STDOUT, exit_code=0)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)
    worker.start_rip()

    assert sigs.completed_tracks == [3, 4]
    assert any(s.startswith("Track 3 done ✓") for s in sigs.statuses), sigs.statuses
    assert any(s.startswith("Track 4 done with errors") for s in sigs.statuses)
    # Six redraws and two outcomes each emitted progress; the outcomes peg 100.
    tasks = [task for _, task in sigs.progress]
    assert tasks[:8] == [0.01, 50.0, 99.99, 100.0, 100.0, 0.01, 100.0, 100.0], tasks


def test_a_run_of_redraws_never_spans_two_passes(
    qapp: QApplication, tmp_path: Path
) -> None:
    """A pass that ends mid-run and a pass that opens on redraws stay two runs.

    Without the close at the start of each pass, the second pass's first redraw
    would be counted into the first pass's run, and the capture would show the
    second pass's line as where the first pass's read ended.
    """
    backend = _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0))
    worker = RipWorker(backend, _params(tmp_path))
    first = [f"Ripping track 5, progress - {p}.00%, errors - 0" for p in (1, 2, 3)]
    second = [f"Ripping track 9, progress - {p}.00%, errors - 0" for p in (7, 8, 9)]
    for lines in (first, second):
        backend.set_handle(_FakeHandle(lines=lines, exit_code=0))
        worker._rip_once(read_speed=0, secure_rerip_matches=0)

    marker = f"[platterpus] … 1 {REDRAW_ELISION_PHRASE} …"
    assert worker.captured_stdout.splitlines() == [
        first[0],
        marker,
        first[-1],
        second[0],
        marker,
        second[-1],
    ]


def test_the_bar_moves_on_exactly_the_redraws_and_the_outcomes(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Two surfaces, one split: `_progress_for` answers for a line exactly when the
    redraw predicate or the outcome predicate does, and never both.

    `_progress_for` used to BE the redraw test. Now it gives the bar's values and
    the two predicates decide what the capture keeps, so this relation is what says
    the split lost no line the bar used and invented none.
    """
    worker = RipWorker(_FakeBackend(handle=_FakeHandle()), _params(tmp_path))
    lines = [
        "Disc tracks:    14",
        "Ripping track 5, progress - 42.37%, ETA - 3m, errors - 0",
        "Ripping and encoding track 5, progress - 100.00%",
        "Track 5 read successfully!",
        "Track 5 read with errors.",
        "Track 5 ripped and encoded successfully!",
        "Track 5 ripped and encoded with errors.",
        "Track 6 is data:",
        "Flushing encoders...",
        "Done; (2 out of 2 matches for current checksum ABCD1234)",
        "Repeating ripping (1 out of 3 matches for current checksum ABCD1234)",
        "Summary:",
        # The previous backend's shapes (inert under cyanrip, KDD-18).
        "Reading TOC  50 %",
        "Reading track 3 of 16 (1 of 9) ...  42 %",
        "Getting length of audio track (1 of 16) ... 100 %",
        "Encoding track to FLAC (5 of 9) ...   0 %",
    ]
    redraws = 0
    outcomes = 0
    for line in lines:
        is_redraw = rip_worker_module._is_progress_redraw(line)
        is_outcome = rip_worker_module.cyanrip_log.finished_track(line) is not None
        assert not (is_redraw and is_outcome), line
        moves_bar = worker._progress_for(line) is not None
        assert moves_bar == (is_redraw or is_outcome), (line, moves_bar)
        redraws += is_redraw
        outcomes += is_outcome
    # Floors, so the relation cannot hold by finding nothing on either side.
    assert redraws == 5 and outcomes == 4, (redraws, outcomes)


# --- The secure re-read verdict is graded by its direction, and names its track --
#
# The round-28 Full run (2026-09-28, `docs/handshake/artifactsround28/`, filed on the
# session branch): its diagnostics file read `errors: 0  warnings: 1  info: 17 /
# worst: warning`, and the one warning was a deliberate negative test. Four of the
# seventeen `info` items were `Done; (no matches found, but hit repeat limit of 3)` —
# tracks whose reads never agreed — filed beside thirteen that converged, and not
# one of them named its track. The streams below are the ripper's lines exactly as
# that run's app log recorded them (the `cyanrip │ ` prefix is the log's, not the
# ripper's), cited by line so the fixture can be re-derived from the artifact.

#: `round28fullplatterpusapplog1.txt` L33111-33113 and L38357-38359: the whole-disc
#: rip's automatic re-read of tracks 3 and 5 (`-Z 2 -l 3,5`), whose reads never
#: agreed for either track. The lines between the two verdicts (track 3's block and
#: track 5's first ~5,000 progress redraws) are elided; nothing in them names a
#: track other than 3's block and 5's progress, which the two lines kept stand for.
_R28_NOT_CONVERGED_STREAM: tuple[str, ...] = (
    "Ripping and encoding track 3, progress - 99.92%",
    "Ripping and encoding track 3, progress - 99.96%",
    "Done; (no matches found, but hit repeat limit of 3)",
    "Ripping and encoding track 5, progress - 99.91%",
    "Ripping and encoding track 5, progress - 99.97%",
    "Done; (no matches found, but hit repeat limit of 3)",
)
#: `round28fullplatterpusapplog1.txt` L58074-58076: the uniform secure re-read rip
#: (`-Z 2` over the disc), track 1, whose reads converged.
_R28_CONVERGED_STREAM: tuple[str, ...] = (
    "Ripping and encoding track 1, progress - 99.86%",
    "Ripping and encoding track 1, progress - 99.93%",
    "Done; (2 out of 2 matches for current checksum 4F2EDD18)",
)


def _verdict_diagnostics(
    lines: tuple[str, ...], tmp_path: Path
) -> list[diagnostics.Diagnostic]:
    """Run one ripper pass over ``lines`` and return the verdicts it recorded."""
    diagnostics.clear()
    worker = RipWorker(
        _FakeBackend(handle=_FakeHandle(lines=list(lines), exit_code=0)),
        _params(tmp_path),
    )
    worker.start_rip()
    items = [
        item
        for item in diagnostics.default_log().items()
        if item.code == "ripper.secure_rerip_verdict"
    ]
    diagnostics.clear()
    return list(items)


def test_a_verdict_whose_reads_never_agreed_is_a_warning_on_its_track(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The round-28 finding: a non-converged re-read is filed at WARNING, with the
    track it concerns, instead of at INFO with no track."""
    items = _verdict_diagnostics(_R28_NOT_CONVERGED_STREAM, tmp_path)
    # Floor first: both verdicts were recorded. A test that found none would pass
    # every assertion below vacuously.
    assert len(items) == 2, items
    assert [i.severity for i in items] == ["warning", "warning"], (
        "a track whose reads never agreed was not graded a warning: "
        + repr([(i.severity, i.message) for i in items])
    )
    # WHICH track, per verdict — the pair is the check. A constant track number
    # (the last one seen, say) would fail on the first item.
    assert [i.track for i in items] == [3, 5]
    # The ripper's own sentence is kept verbatim; the grade is ours, the words theirs.
    assert all(
        i.message == "Done; (no matches found, but hit repeat limit of 3)"
        for i in items
    )


def test_a_verdict_whose_reads_converged_stays_info_on_its_track(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The control. Without it the warning above could be satisfied by grading
    EVERY verdict a warning, which would bury the four real ones among thirteen
    converged verdicts — the same defect from the other side."""
    items = _verdict_diagnostics(_R28_CONVERGED_STREAM, tmp_path)
    assert len(items) == 1, items
    assert items[0].severity == "info"
    assert items[0].track == 1


def test_a_verdict_before_any_progress_line_names_no_track(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Tri-state: with no progress line to say which track is being read, the
    verdict is filed disc-level (`track: None`), never against a guessed track 0."""
    items = _verdict_diagnostics(
        ("Done; (no matches found, but hit repeat limit of 3)",), tmp_path
    )
    assert len(items) == 1, items
    assert items[0].track is None
    assert items[0].severity == "warning"


def test_the_forks_proposed_repeat_limit_wording_is_graded_like_the_old_one(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Round 29 lap 1 S38: the same verdict in the fork's proposed wording.

    Graded a warning on its track, kept word for word (that is where its "at most
    2 reads agreed" count survives — the parser stores no field for it), and never
    promoted to the rip's failure hint. The worker learns all of that from the
    parser's predicate, so this is the relation, checked from the stream end.
    """
    line = "Done; (repeat limit of 3 reads reached; at most 2 reads agreed)"
    diagnostics.clear()
    worker = RipWorker(
        _FakeBackend(
            handle=_FakeHandle(
                lines=["Ripping and encoding track 5, progress - 99.97%", line],
                exit_code=0,
            )
        ),
        _params(tmp_path),
    )
    worker.start_rip()
    items = [
        item
        for item in diagnostics.default_log().items()
        if item.code == "ripper.secure_rerip_verdict"
    ]
    diagnostics.clear()
    # Floor: the verdict was recorded at all — every assertion below is vacuous
    # on an empty list.
    assert len(items) == 1, items
    assert items[0].severity == "warning"
    assert items[0].track == 5
    assert items[0].message == line
    assert worker.failure_hint == "", worker.failure_hint


def test_the_round28_fixture_is_the_artifacts_own_text() -> None:
    """The streams above are copied from the committed app log; hold them to it.

    Every line of both streams must appear in it, as the rip worker's own
    `cyanrip │` record, in order. It used to skip where the artifact was not in the
    tree, which passed on nothing; the app log now travels as a slim extract (HR-2:
    cyanrip's `Ripping track N, progress` lines removed and counted, a kind of line
    neither stream holds), so it is always here and the skip is gone.
    """
    source = evidence(
        "docs/handshake/artifactsround28/round28fullplatterpusapplog1.txt"
    )
    recorded = [
        line.split(" cyanrip │ ", 1)[1]
        for line in source.read_text(encoding="utf-8").splitlines()
        if " platterpus.workers.rip_worker: cyanrip │ " in line
    ]
    for stream in (_R28_NOT_CONVERGED_STREAM, _R28_CONVERGED_STREAM):
        position = 0
        for wanted in stream:
            position = recorded.index(wanted, position) + 1
        # Non-triviality: the search really walked the artifact, not an empty list.
        assert position > len(stream)


def test_the_report_carries_the_securing_pass_s_own_paranoia_counts(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The 2026-11-03 Full run's whole-disc report had `paranoia_counts` READ
    21,972, the album pass's disc block, and nothing of its securing pass, which
    re-read track 5 three times (its own block: READ 4,422). The worker now reads
    the kept securing log's disc block, and the report's outcome carries it as
    the securing pass's, never summed into the album's. Real filed text: the
    2026-10-13 whole-disc securing pass, READ 15,282."""
    from platterpus.rip_report import build_outcome

    worker = RipWorker(_FakeBackend(), _params(tmp_path))
    assert worker.securing_pass_paranoia_counts is None, "not run is not empty"
    assert build_outcome(status="success")["securing_pass_paranoia_counts"] is None

    tmp_root = tmp_path / "securing"
    tmp_root.mkdir()
    (tmp_root / "pass.log").write_text(
        evidence(
            "docs/handshake/artifactsround32/round32fullwholediscsecuringpass.txt"
        ).read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    album = tmp_path / "album"
    album.mkdir()
    worker._keep_securing_pass_log(tmp_root, str(album / "rip.log"))

    counts = worker.securing_pass_paranoia_counts
    assert counts is not None and counts.get("READ") == 15282, counts
    assert counts.get("VERIFY") == 3065, counts
    outcome = build_outcome(
        status="success",
        securing_pass_started=True,
        securing_pass_paranoia_counts=counts,
    )
    assert outcome["securing_pass_paranoia_counts"] == counts


def test_a_rip_with_clearly_too_little_room_is_refused_before_anything_spawns(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No free-space check existed anywhere (review C10, 2026-11-03): a rip to a
    nearly full disk read the disc and then failed writing. The worker now asks,
    on its own thread, before the ripper is spawned, and refuses with the
    specific sentence. Tri-state: with no track lengths nothing is known, so the
    same full disk does NOT stop the rip."""
    from platterpus import disk_space

    monkeypatch.setattr(disk_space, "free_bytes", lambda _folder: 1_000_000)
    backend = _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0))
    worker = RipWorker(backend, _params_with_lengths(tmp_path, [240_000] * 10))
    sigs = _Signals()
    sigs.attach(worker)
    worker.start_rip()
    assert backend.rip_calls == [], "the ripper was spawned onto a full disk"
    assert sigs.finished == [(False, "")], sigs.finished
    assert sigs.errors and "Not enough free space" in sigs.errors[0], sigs.errors
    assert str(tmp_path) in sigs.errors[0] and "1 MB free" in sigs.errors[0]

    unknown = _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0))
    worker = RipWorker(unknown, _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)
    worker.start_rip()
    assert len(unknown.rip_calls) == 1, "an unknown length refused a rip"
    assert sigs.finished[0][0] is True and sigs.errors == []
    assert any("free space not checked" in line for line in sigs.log_lines)


def test_an_output_folder_that_cannot_be_written_is_refused_before_anything_spawns(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rip to a folder this user could not write to started, and failed inside
    the backend's mkdir with "unexpected error: [Errno 13] Permission denied",
    naming neither the folder nor the remedy (0.7.119, the owner's item 3). The
    worker now asks on its own thread, before the ripper is spawned and before
    the free-space check, and refuses with a sentence naming the folder.
    Tri-state: a filesystem that gives no answer does NOT stop the rip."""
    from platterpus import output_writable

    real = output_writable.check_output_writable

    def denied(folder: Path) -> output_writable.WriteCheck:
        return real(folder, access=lambda _path, _mode: False)

    monkeypatch.setattr(output_writable, "check_output_writable", denied)
    backend = _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0))
    worker = RipWorker(backend, _params(tmp_path / "rips"))
    sigs = _Signals()
    sigs.attach(worker)
    worker.start_rip()
    assert backend.rip_calls == [], "the ripper was spawned into an unwritable folder"
    assert sigs.finished == [(False, "")], sigs.finished
    assert len(sigs.errors) == 1, sigs.errors
    assert sigs.errors[0].startswith(
        f"Cannot rip into the output folder {tmp_path / 'rips'}:"
    ), sigs.errors
    assert f"not allowed to create it in {tmp_path}" in sigs.errors[0]
    assert any(sigs.errors[0] in line for line in sigs.log_lines)

    # A file where the folder should be: refused with no permission trick at all.
    monkeypatch.setattr(output_writable, "check_output_writable", real)
    blocker = tmp_path / "Music"
    blocker.write_text("a file, not a folder", encoding="utf-8")
    backend = _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0))
    worker = RipWorker(backend, _params(blocker))
    sigs = _Signals()
    sigs.attach(worker)
    worker.start_rip()
    assert backend.rip_calls == []
    assert sigs.errors and "exists, but it is not a folder" in sigs.errors[0]

    def no_answer(folder: Path) -> output_writable.WriteCheck:
        def broken(_path: Path, _mode: int) -> bool:
            raise OSError(5, "Input/output error")

        return real(folder, access=broken)

    monkeypatch.setattr(output_writable, "check_output_writable", no_answer)
    unknown = _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0))
    worker = RipWorker(unknown, _params(tmp_path))
    sigs = _Signals()
    sigs.attach(worker)
    worker.start_rip()
    assert len(unknown.rip_calls) == 1, "an unanswered check refused a rip"
    assert sigs.finished[0][0] is True and sigs.errors == []
    assert any("output folder not checked" in line for line in sigs.log_lines)


# --- TASKS R44: the securing pass's own record, read per track --------------------


def test_the_securing_passs_kept_record_is_read_for_its_positions(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The securing pass's `-j` record was kept (R9) and embedded (R160), but its
    rows were never read: track 12's skip at LSN 151669 on the damaged disc of
    2026-10-21 reached no report. Keeping it now also reads it per track, on the
    worker's thread, for the report's `disc.error_positions.securing_pass`."""
    worker = RipWorker(
        _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0)), _params(tmp_path)
    )
    told = tmp_path / "platterpus-refix-x" / "cyanrip-diagnostics-x.json"
    told.parent.mkdir()
    told.write_text(
        json.dumps(
            {
                "schema": "cyanrip-diagnostics/10",
                "rip": {
                    "track_state": [
                        {
                            "number": 12,
                            "audio_ripped": True,
                            "paranoia_all_reads": {"READERR": 0, "SKIP": 1},
                            "error_positions": [{"lsn": 151669, "kind": "skip"}],
                            "error_positions_dropped": 0,
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    assert worker.securing_pass_reading is None
    worker._securing_record_source = told
    worker._securing_pass_started = True

    worker._keep_securing_pass_record()

    reading = worker.securing_pass_reading
    assert reading is not None
    (track,) = reading.tracks
    assert track.number == 12
    assert [p.lsn for p in track.reads.positions] == [151669]
