"""`app-log` and `sigterm-world`: this launch's own log, read by the run (A4).

TASKS *"Fold the hardware-only checks into the closing run"* (2026-10-05). Two
open rows are settled only by what the app logged during a drive run: whether a
probe waited for the first container command (*"Cold-container start"*), and
whether a cancel's SIGTERM reaches the ripper inside the container (*"If a podman
ever forwards the wrapper's SIGTERM"*).

**Tested against the filed run, not only against lines written here.** The
2026-10-05 Full run's app log and its cancelled rip's log are committed
(``docs/handshake/artifactsround30/round30oct05full*``, read from their fixtures
since HR-2 moved that folder to the evidence branch); the predicate is run on
them, and the log lines it keys on are tied to the product code that writes them.
"""

from __future__ import annotations

import inspect
import logging
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from evidence_paths import FIXTURE_ROOT as EVIDENCE_ROOT
from test_uiscript_rip_verbs import _run_one, _window

from platterpus import cancel_rescue, container_gate, drive_control, log_buffer
from platterpus.logging_setup import _LOG_FORMAT
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.ui.main_window_rip import RipMixin
from platterpus.uiscript import applog_verbs as av
from platterpus.uiscript import sigterm_world as sw
from platterpus.uiscript.report import Outcome

#: The round-30 run folder moved to the evidence branch (HR-2). The cancelled rip's
#: log is a byte-for-byte fixture; the app log is a slim extract, with cyanrip's
#: `Ripping track N, progress` lines removed and counted, which the cancel, the
#: rescue and the footer read here are none of. Joined, not checked, at import:
#: a missing fixture fails the test that opens it, not every test in this file.
_FILED = EVIDENCE_ROOT / "docs/handshake/artifactsround30"
_APPLOG = _FILED / "round30oct05fullplatterpusapplog1.txt"
_CANCELLED = _FILED / "round30oct05fullcancelme.log"


@pytest.fixture
def session_buffer() -> Iterator[log_buffer.SessionLogBuffer]:
    """A real session buffer on the root logger, formatted as the product's."""
    buffer = log_buffer.SessionLogBuffer()
    buffer.setFormatter(logging.Formatter(_LOG_FORMAT))
    buffer.setLevel(logging.DEBUG)
    root = logging.getLogger()
    before = (log_buffer.get_session_buffer(), root.level)
    root.addHandler(buffer)
    root.setLevel(logging.DEBUG)
    log_buffer.set_session_buffer(buffer)
    try:
        yield buffer
    finally:
        root.removeHandler(buffer)
        log_buffer.set_session_buffer(before[0])
        root.setLevel(before[1])


def _rescue_ends(outcome: str) -> None:
    """The rescue's last line, as `cancel_rescue` writes it on every path (R374)."""
    logging.getLogger("platterpus.cancel_rescue").info(
        "%s %s", cancel_rescue.ENDED_LINE, outcome
    )


# --- The keys are the product's own words --------------------------------------


def test_the_marks_are_the_lines_the_product_writes() -> None:
    cancel = inspect.getsource(RipMixin._on_rip_cancel)
    rescue = inspect.getsource(RipMixin._auto_force_stop)
    assert av.CANCEL_MARK in cancel
    assert sw.RESCUE_MARK in rescue
    gate = inspect.getsource(container_gate.FirstEntryGate)
    # The needle section A uses, in both of the gate's lines (waited / gave up).
    assert gate.count("for the first container command") == 2


def test_every_rescue_outcome_logs_a_line_the_reader_knows(
    session_buffer: log_buffer.SessionLogBuffer,
) -> None:
    """Driven through the real `term_unsignalled_holders`, each arm's own line."""

    def fuser(rc: int) -> Any:
        def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(argv, rc, "", "")

        return run

    assert (
        drive_control.term_unsignalled_holders("/dev/sr0", None, fuser(0))
        == "signalled"
    )
    signalled = session_buffer.snapshot_excluding([]).lines
    assert sw.rescue_outcome([f"x {sw.RESCUE_MARK}", *signalled]) == sw.SIGNALLED
    before = len(session_buffer.snapshot_excluding([]).lines)
    assert drive_control.term_unsignalled_holders("/dev/sr0", None, fuser(1)) == (
        "nothing held it"
    )
    free = session_buffer.snapshot_excluding([]).lines[before:]
    assert sw.rescue_outcome([f"x {sw.RESCUE_MARK}", *free]) == sw.NOTHING_HELD


def test_the_rescues_r377_outcomes_log_lines_the_reader_knows(
    session_buffer: log_buffer.SessionLogBuffer,
) -> None:
    """TASKS R377: a holder left alone, a rescue a new rip stopped, and one that
    could not tell the reader apart, each from the line the product writes, so
    `sigterm-world` never reads them as a refusal or as no outcome at all."""

    def fuser(argv: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 0, "/dev/sr0:  4242\n", "")

    def lines_of(run: Any) -> list[str]:
        before = len(session_buffer.snapshot_excluding([]).lines)
        run()
        return [
            f"x {sw.RESCUE_MARK}",
            *session_buffer.snapshot_excluding([]).lines[before:],
        ]

    left = lines_of(
        lambda: drive_control.term_unsignalled_holders(
            "/dev/sr0", None, fuser, spare=lambda pid: f"pid {pid}: a probe"
        )
    )
    assert sw.rescue_outcome(left) == sw.LEFT_ALONE
    assert any(drive_control.LEFT_ALONE_LINE in line for line in sw.signal_lines(left))
    stop = threading.Event()
    stop.set()
    stopped = lines_of(
        lambda: cancel_rescue.rescue_after_cancel(
            "/dev/sr0", None, record_name="r.json", stop=stop, is_held=lambda *_a: True
        )
    )
    assert sw.rescue_outcome(stopped) == sw.STOPPED_BY_A_NEW_RIP
    unidentified = lines_of(
        lambda: cancel_rescue.rescue_after_cancel(
            "/dev/sr0",
            None,
            wait_s=0.0,
            is_held=lambda *_a: True,
            holders=lambda *_a: (4242,),
            describe=lambda pid: f"pid {pid}: a reader",
        )
    )
    assert sw.rescue_outcome(unidentified) == sw.NOT_IDENTIFIED


def test_the_empty_holder_arm_now_logs_its_outcome(
    session_buffer: log_buffer.SessionLogBuffer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one arm that returned without a line; `sigterm-world` would read its
    silence as no outcome at all."""
    monkeypatch.setattr(drive_control, "device_holders", lambda *_a, **_k: [])
    reached = drive_control.SignalledRipper(pid=99999, pgid=99999, sent_at=0.0)
    assert drive_control.term_unsignalled_holders("/dev/sr0", reached) == (
        "nothing held it"
    )
    lines = session_buffer.snapshot_excluding([]).lines
    assert sw.rescue_outcome([f"x {sw.RESCUE_MARK}", *lines]) == sw.NOTHING_HELD


# --- The pure answers ------------------------------------------------------------


def test_matching_lines_keeps_head_and_tail_and_counts_the_gap() -> None:
    lines = [f"line {n} First Container Command" for n in range(30)]
    shown = av.matching_lines(lines, "first container command")
    assert len(shown) == av.APP_LOG_LINES_SHOWN + 1
    assert shown[0] == lines[0] and shown[-1] == lines[-1]
    assert "18 more line(s)" in shown[av.APP_LOG_LINES_SHOWN // 2]
    assert av.matching_lines(lines[:3], "FIRST") == lines[:3]


@pytest.mark.parametrize(
    ("rescue", "footer", "says"),
    [
        (sw.SIGNALLED, True, "ONE SIGNAL"),
        (sw.RELEASED_ON_ITS_OWN, True, "FORWARDED (the cancel's own"),
        (sw.RELEASED_ON_ITS_OWN, False, "FORWARDED, YET UNSIGNED"),
        (sw.SIGNALLED, False, "SECOND SIGNAL"),
        (sw.NOTHING_HELD, True, "FORWARDED"),
        (sw.REFUSED, True, "NOT THE CONTAINER PATH"),
        (sw.LEFT_ALONE, True, "FORWARDED, probably (TASKS R377)"),
        (sw.LEFT_ALONE, False, "NOT DETERMINED, UNSIGNED"),
        (sw.STOPPED_BY_A_NEW_RIP, True, "NOT DETERMINED: a new rip started"),
        (sw.NOT_IDENTIFIED, True, "NOT DETERMINED: the cancelled rip named no"),
        (sw.NOT_LOGGED, True, "NOT DETERMINED"),
        (sw.NO_RESCUE, True, "NOT DETERMINED"),
        (sw.SIGNALLED, None, "NOT DETERMINED"),
    ],
)
def test_each_world_is_named_and_unknown_is_never_an_answer(
    rescue: str, footer: bool | None, says: str
) -> None:
    assert sw.sigterm_world(rescue, footer).startswith(says)


def test_the_filed_2026_10_05_cancel_reads_one_signal() -> None:
    """The committed run: the rescue fired 4.75 s after Cancel, `fuser` exit 0,
    and the log was signed one second later. One signal, read from the artifacts."""
    lines = _APPLOG.read_text(encoding="utf-8", errors="replace").splitlines()
    after = av.lines_after_last(lines, av.CANCEL_MARK)
    assert after is not None, "the filed app log holds no cancel"
    rescue = sw.rescue_outcome(after)
    assert rescue == sw.SIGNALLED
    signed = parse_cyanrip_log(_CANCELLED.read_text(encoding="utf-8")).rip_completed
    assert signed is not None, "the filed cancelled log has no footer"
    assert sw.sigterm_world(rescue, signed is not None).startswith("ONE SIGNAL")


# --- The handlers ----------------------------------------------------------------


def test_app_log_copies_matching_lines_and_says_what_it_could_see(
    qapp: Any, session_buffer: log_buffer.SessionLogBuffer
) -> None:
    logging.getLogger("platterpus.container_gate").info(
        "cyanrip --version waits for the first container command of this session "
        "to finish, so the container is not started twice at once"
    )
    record, _runner = _run_one(_window(), "app-log for the first container command")
    assert record.outcome is Outcome.INFO
    assert "waits for the first container command" in record.detail
    assert "logged since launch" in record.detail

    record, _runner = _run_one(_window(), "app-log nothing logs this sentence")
    assert record.outcome is Outcome.INFO and record.detail.startswith("no line")


def test_app_log_without_a_buffer_is_not_determined(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(log_buffer, "get_session_buffer", lambda: None)
    record, _runner = _run_one(_window(), "app-log anything")
    assert record.outcome is Outcome.INFO and "not determined" in record.detail


def test_sigterm_world_reads_a_cancel_and_the_logs_footer(
    qapp: Any, session_buffer: log_buffer.SessionLogBuffer
) -> None:
    log = logging.getLogger("platterpus.ui.main_window_rip")
    log.info("%s; arming the 5s force-stop rescue", av.CANCEL_MARK)
    log.info("%s to whatever holds /dev/sr0", sw.RESCUE_MARK)
    logging.getLogger("platterpus.drive_control").info("fuser -k TERM /dev/sr0 rc=0")
    _rescue_ends("signalled")
    parsed = parse_cyanrip_log(_CANCELLED.read_text(encoding="utf-8"))
    win = _window(last_rip_log=parsed, last_rip_log_file=_CANCELLED)
    record, _runner = _run_one(win, "sigterm-world")
    assert record.outcome is Outcome.INFO
    assert record.detail.startswith("ONE SIGNAL"), record.detail
    assert "fuser -k TERM /dev/sr0 rc=0" in record.detail


def test_sigterm_world_reads_past_the_app_log_step_that_echoed_the_cancel(
    qapp: Any, session_buffer: log_buffer.SessionLogBuffer
) -> None:
    """The fork's round 45 lap 11 S18, the 2026-12-13 rerun's L2994: Z4 runs
    `app-log rip cancel requested by` straight before `sigterm-world`. That step's
    INFO detail copies the cancel line, and the runner logs every non-PASS step
    into the app log, so the LAST line holding the cancel mark was the script's
    echo: everything after it was the script's, and the rescue's SIGTERM, logged
    before it, read as "no rescue". Reproduced through the real runner and the real
    buffer, in the run's own order."""
    from platterpus.uiscript.runner import ScriptRunner
    from platterpus.uiscript.script import parse

    log = logging.getLogger("platterpus.ui.main_window_rip")
    log.info("%s the user; arming the 5s force-stop rescue", av.CANCEL_MARK)
    log.info("%s to whatever holds /dev/sr0", sw.RESCUE_MARK)
    logging.getLogger("platterpus.drive_control").info("fuser -k TERM /dev/sr0 rc=0")
    _rescue_ends("signalled")
    parsed = parse_cyanrip_log(_CANCELLED.read_text(encoding="utf-8"))
    win = _window(last_rip_log=parsed, last_rip_log_file=_CANCELLED)
    runner = ScriptRunner(win)
    runner._report.steps.clear()
    for line in ("app-log rip cancel requested by", "sigterm-world"):
        runner._execute(parse(line)[0])
    echo, world = runner._report.steps[-2:]
    assert av.CANCEL_MARK in echo.detail, "floor: the echo the defect needs happened"
    assert any(
        av.RUNNER_ECHO in line and av.CANCEL_MARK in line
        for line in session_buffer.snapshot_excluding([]).lines
    ), "floor: the runner logged the echo into the app log"
    assert world.detail.startswith("ONE SIGNAL"), world.detail
    assert "Rescue: signalled" in world.detail


def test_sigterm_world_with_no_cancel_is_not_determined(
    qapp: Any, session_buffer: log_buffer.SessionLogBuffer
) -> None:
    record, _runner = _run_one(_window(), "sigterm-world")
    assert record.outcome is Outcome.INFO and record.detail.startswith("NOT DETERMINED")


# --- TASKS R374: it waits for the rescue's last line (the fork's round 46 lap 1 S21)


#: Z4 of the Full acceptance run of 2026-12-14 on 0.7.137, verbatim from its app
#: log (``docs/handshake/artifactsround45/round45on137platterpusapplog.txt``,
#: evidence ``f83d4637``, sha256 ``afc27805…39f``; lines 33438, 33439, 33443,
#: 33444, 33460, 33461 and 33466; the ripper's own lines between them left out).
#: ``sigterm-world`` (L3329) read the log at 05:18:29.455, between the fourth and
#: the fifth: 1.2 s before the rescue's first line.
_Z4_BEFORE_THE_READ: list[str] = [
    "2026-12-15 05:18:25,813-0500 INFO platterpus.ui.main_window_rip: rip cancel requested by a step of the test script (`cancel-rip` (L3324)); arming the 5s force-stop rescue",
    "2026-12-15 05:18:25,813-0500 INFO platterpus.workers.rip_worker: signalling the ripper to stop (SIGTERM, user cancel)",
    "2026-12-15 05:18:28,754-0500 INFO platterpus.ui.main_window_rip: rip finished: success=False log=~/platterpus-rig/platterpustestsession20261214t225352z/rips/Various Artists/damaged sigterm 20261214t225352 platterpus-fork-g6366c07/damaged sigterm 20261214t225352 platterpus-fork-g6366c07 CD1.log",
    "2026-12-15 05:18:28,754-0500 INFO platterpus.ui.main_window_rip: rip reported finished after a cancel — LEAVING the force-stop rescue armed, because the reaped process is the host wrapper and the in-container reader may still hold the drive",
]
_Z4_AFTER_THE_READ: list[str] = [
    "2026-12-15 05:18:30,688-0500 INFO platterpus.ui.main_window_rip: post-cancel rescue: device-scoped SIGTERM to whatever holds /dev/sr0, only if it still holds it after 120s (no eject, no SIGKILL: a reader the cancel reached signs its log once the read in hand returns, and a second signal inside that read would end it first)",
    "2026-12-15 05:18:30,846-0500 DEBUG platterpus.adapters.rip_backend: cyanrip: ~/.local/bin/cyanrip -N -d /dev/sr0 -I --read-vendor-settings --consumer platterpus/0.7.137 --diagnostics cyanrip-diagnostics-20261215T101830Z.json (cwd=~/platterpus-rig/platterpustestsession20261214t225352z/rips)",
    "2026-12-15 05:19:06,759-0500 INFO platterpus.cancel_rescue: post-cancel rescue: the reader holding /dev/sr0 let go of it on its own, with no signal of the rescue's 36s into the rescue's wait: the cancel's own SIGTERM reached it, it finished the read in hand, and no process was signalled",
]


def test_the_filed_z4_was_read_before_its_rescue_began() -> None:
    """The reproduction: at the moment L3329 read, the log after the cancel held
    no rescue line, so the old verb answered "no rescue"; the rescue it missed
    is in the lines that came after. The wait rule says WAIT at that moment, and
    answers only once the rescue's last line is in."""
    read = av.lines_after_last(_Z4_BEFORE_THE_READ, av.CANCEL_MARK)
    assert read is not None and sw.rescue_outcome(read) == sw.NO_RESCUE
    assert sw.rescue_wait_over(read, waited=0.0, armed=True) is None
    assert sw.rescue_wait_over(read, waited=0.0, armed=None) is None
    whole = [*read, *_Z4_AFTER_THE_READ]
    assert sw.rescue_outcome(whole) == sw.RELEASED_ON_ITS_OWN, "floor: it was there"
    # 0.7.137 wrote no last line, so its rescue has not ended by this rule...
    assert sw.rescue_wait_over(whole, waited=40.0, armed=False) is None
    # ...and the line every path now ends with ends the wait.
    ended = [*whole, f"x INFO platterpus.cancel_rescue: {cancel_rescue.ENDED_LINE} x"]
    assert sw.rescue_wait_over(ended, waited=40.0, armed=False) == ""


def test_the_rescue_logs_its_last_line_on_every_path(
    session_buffer: log_buffer.SessionLogBuffer,
) -> None:
    """No device, let go inside the wait, signalled at the bound, a SIGTERM step
    that raises, no record to tell the reader by, and a new rip's stop (R377):
    each ends with the line `sigterm-world` waits for."""

    def boom(*_a: object, **_k: object) -> str:
        raise OSError("fuser vanished")

    def last_rescue_line() -> str:
        lines = session_buffer.snapshot_excluding([]).lines
        return [ln for ln in lines if "platterpus.cancel_rescue" in ln][-1]

    stopped = threading.Event()
    stopped.set()
    record = "cyanrip-diagnostics-20261215T101500Z.json"
    signalled = lambda *_a, **_k: "signalled"  # noqa: E731 — a stand-in step
    paths = (
        ("", None, None, record, None, "not determined"),
        ("/dev/sr0", lambda _d, _r: False, None, record, None, "released on its own"),
        ("/dev/sr0", lambda _d, _r: True, signalled, record, None, "signalled"),
        ("/dev/sr0", lambda _d, _r: True, boom, record, None, "not determined"),
        ("/dev/sr0", lambda _d, _r: True, signalled, "", None, "not determined"),
        ("/dev/sr0", lambda _d, _r: True, signalled, record, stopped, "stopped"),
    )
    for device, held, term, name, stop, outcome in paths:
        got = cancel_rescue.rescue_after_cancel(
            device,
            None,
            record_name=name,
            stop=stop,
            wait_s=0.0,
            is_held=held,
            sleep=lambda _s: None,
            term=term,
            holders=lambda _d, _r: (),
        )
        assert got.startswith(outcome), (got, outcome)
        assert last_rescue_line().endswith(f"{cancel_rescue.ENDED_LINE} {got}")


@pytest.mark.parametrize(
    ("lines", "waited", "armed", "over"),
    [
        # Not begun, the countdown running: wait, up to the whole bound.
        ([], 0.0, True, None),
        ([], sw.SIGTERM_WORLD_WAIT_S - 1, True, None),
        ([], sw.SIGTERM_WORLD_WAIT_S, True, "no rescue had begun"),
        # Not begun, no countdown: none will begin.
        ([], 0.0, False, "no rescue was armed"),
        # Not begun, the window cannot say: the countdown and a margin.
        ([], sw.RESCUE_BEGIN_WAIT_S - 1, None, None),
        ([], sw.RESCUE_BEGIN_WAIT_S, None, "does not say whether one is armed"),
        # Begun: wait for its last line, up to the bound, whatever `armed` says.
        ([sw.RESCUE_MARK], 60.0, False, None),
        ([sw.RESCUE_MARK], sw.SIGTERM_WORLD_WAIT_S, False, "had not logged its last"),
        ([sw.RESCUE_MARK, cancel_rescue.ENDED_LINE], 0.0, None, ""),
        # A last line from an EARLIER rescue does not end this one.
        ([cancel_rescue.ENDED_LINE, sw.RESCUE_MARK], 0.0, False, None),
    ],
)
def test_the_wait_ends_on_the_rescues_last_line_or_its_bounds(
    lines: list[str], waited: float, armed: bool | None, over: str | None
) -> None:
    got = sw.rescue_wait_over(lines, waited, armed)
    if over is None:
        assert got is None
    else:
        assert got is not None and over in got, got


def test_the_bound_outlasts_the_countdown_and_the_rescues_wait() -> None:
    """And the verb's own help says the bound the code keeps."""
    from platterpus.uiscript.verbs import VERBS

    assert sw.SIGTERM_WORLD_WAIT_S > (
        drive_control.FORCE_STOP_COUNTDOWN_S + cancel_rescue.RESCUE_READ_WAIT_S
    )
    assert sw.RESCUE_BEGIN_WAIT_S > drive_control.FORCE_STOP_COUNTDOWN_S
    assert f"up to {sw.SIGTERM_WORLD_WAIT_S:.0f} s" in VERBS["sigterm-world"].help


class _Countdown:
    """The window's force-stop timer, as `rescue_armed` reads it."""

    def __init__(self, active: bool) -> None:
        self.active = active

    def isActive(self) -> bool:
        return self.active


def _settle(runner: Any, timeout: float = 5.0) -> Any:
    end = time.monotonic() + timeout
    while runner._deadline is not None and time.monotonic() < end:
        runner._service_deadline()
        time.sleep(0.01)
    assert runner._deadline is None, "the step never resolved"
    return runner._report.steps[-1]


def test_sigterm_world_waits_through_the_countdown_and_the_rescue(
    qapp: Any,
    session_buffer: log_buffer.SessionLogBuffer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Z4's order, and I2's and I3's: the step runs while the 5 s countdown is
    still running. It must not answer then; it answers once the rescue, driven
    through the real `rescue_after_cancel`, has logged its last line."""
    monkeypatch.setattr(av, "_REREAD_S", 0.0)
    logging.getLogger("platterpus.ui.main_window_rip").info(
        "%s a step of the test script; arming the 5s force-stop rescue",
        av.CANCEL_MARK,
    )
    parsed = parse_cyanrip_log(_CANCELLED.read_text(encoding="utf-8"))
    win = _window(last_rip_log=parsed, last_rip_log_file=_CANCELLED)
    win._force_stop_timer = _Countdown(active=True)
    record, runner = _run_one(win, "sigterm-world")
    assert record is None, "it answered before the rescue began"
    for _ in range(5):
        runner._service_deadline()
    assert runner._deadline is not None, "it stopped waiting with the countdown armed"
    # The countdown fires: the rescue's first line, then its thread's.
    win._force_stop_timer.active = False
    logging.getLogger("platterpus.ui.main_window_rip").info(
        "%s to whatever holds /dev/sr0", sw.RESCUE_MARK
    )
    for _ in range(5):
        runner._service_deadline()
    assert runner._deadline is not None, "it answered before the rescue ended"
    cancel_rescue.rescue_after_cancel(
        "/dev/sr0", None, is_held=lambda _d, _r: False, sleep=lambda _s: None
    )
    record = _settle(runner)
    assert record.outcome is Outcome.INFO
    assert record.detail.startswith("FORWARDED (the cancel's own"), record.detail
    assert "Rescue: let go on its own." in record.detail
    assert cancel_rescue.ENDED_LINE in record.detail, "the last line is shown"


def test_sigterm_world_answers_at_once_when_no_rescue_is_armed(
    qapp: Any, session_buffer: log_buffer.SessionLogBuffer
) -> None:
    logging.getLogger("platterpus.ui.main_window_rip").info(
        "%s the user; arming the 5s force-stop rescue", av.CANCEL_MARK
    )
    win = _window()
    win._force_stop_timer = _Countdown(active=False)
    record, _runner = _run_one(win, "sigterm-world")
    assert record is not None and record.outcome is Outcome.INFO
    assert "Rescue: no rescue (no rescue was armed" in record.detail, record.detail


# --- The closing run carries each check, naming its row ---------------------------

_ACCEPTANCE = Path(__file__).resolve().parent.parent / (
    "src/platterpus/rig_scripts/fullacceptance.txt"
)


def _sections() -> dict[str, list[str]]:
    """``{section letter: its step lines}`` of the full acceptance script."""
    out: dict[str, list[str]] = {}
    current = ""
    for raw in _ACCEPTANCE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("log --- "):
            current = line[len("log --- ") :].split(".", 1)[0]
        if current and line and not line.startswith("#"):
            out.setdefault(current, []).append(line)
    return out


def test_each_folded_check_is_a_step_that_names_its_tasks_row() -> None:
    """A4: the bundle closes the rows, so each step's neighbour names its row."""
    sections = _sections()
    assert len(sections) >= 20, "floor: the script's sections were not read"
    a, i = sections["A"], sections["I"]
    assert "app-log for the first container command" in a
    assert any('TASKS "Cold-container start"' in ln for ln in a)
    assert i.index("cancel-rip") < i.index("sigterm-world")
    assert any("forwards the wrapper's SIGTERM" in ln for ln in i)
    assert any('TASKS "S25 on hardware"' in ln for ln in i)
    # The screenshot row: named beside each screenshot that follows a long or
    # post-cancel rip, where the 2026-09-30 run's screenshots failed.
    for section, shot in (
        ("F", "screenshot afterfullrip"),
        ("H", "screenshot afteroverwrite"),
        ("J", "screenshot afterrecovery"),
        ("K3", "screenshot afterwav"),
        ("N", "screenshot aftersecurereread"),
    ):
        lines = sections[section]
        named = lines[lines.index(shot) - 1]
        assert "Three screenshot steps found no window on screen" in named, section
