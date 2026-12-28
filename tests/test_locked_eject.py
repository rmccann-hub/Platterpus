"""X7: the tray asked to open under a live tray lock (TASKS R265).

The owner's decision 2 of 2026-12-04, *"Allow, as a measurement (Recommended)"*,
then the reading of the same day: a software eject cannot reach the lock while
cyanrip holds the drive open (the kernel refuses it first), and what PREVENT
MEDIUM REMOVAL guards is the drive's own button. So `eject-while-ripping` words a
kernel refusal honestly, and `press-eject-button` asks a person to press the
button. Both only under a locked rip of this script's, never a FAIL, and a tray
that opened is closed once the rip ends.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus import drive_declarations, drive_media, drive_tray
from platterpus.adapters.rip_backend import RipBackend
from platterpus.drive_tray import TrayCycle
from platterpus.parsers import cyanrip_run_notes as notes
from platterpus.uiscript import locked_eject as le
from platterpus.uiscript import locked_eject_record as ler
from platterpus.uiscript import locked_eject_verbs as lev
from platterpus.uiscript import search_eject
from platterpus.uiscript.find_script import packaged_scripts_dir
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.script import parse
from platterpus.workers.rip_worker import RipParameters, RipWorker

_LOCKED = ("cyanrip", "-N", "-d", "/dev/sr0", "--lock-tray", "-l", "1-3")
_BUSY = "eject: unable to eject: Device or resource busy"
_CHANGED: str = le.MEDIA_CHANGED_WORDS
#: cyanrip's banner row when the lock held, and (TASKS R267) the row every one of
#: the 445 rips of the owner's Full acceptance run of 2026-12-04 printed, as the
#: fork's round 44 lap 7 S7 quotes it and the filed run shows.
_HELD = "Tray lock:      held by cyanrip (--lock-tray)"
_NOT_HELD = (
    'Tray lock:      not held: libcdio returned "driver operation not permitted", '
    "with no sense data"
)


# --- The rules and the words --------------------------------------------------


def test_each_precondition_is_said_and_all_four_let_it_run() -> None:
    def ask(**over: Any) -> str:
        base: dict[str, Any] = {
            "device": "/dev/sr0",
            "own_rip": True,
            "build_lists": True,
            "rip_argv": _LOCKED,
        }
        base.update(over)
        return le.precondition_problem(**base)

    assert ask() == ""
    assert "no drive" in ask(device="")
    assert "no rip this script started" in ask(own_rip=False)
    assert "does not list --lock-tray" in ask(build_lists=False)
    assert "not started with --lock-tray" in ask(rip_argv=("cyanrip", "-l", "1-3"))


def test_a_busy_refusal_is_the_kernels_and_never_the_drives_lock() -> None:
    words = le.request_words(False, _BUSY)
    assert words.startswith("the eject request was refused by the kernel")
    assert "the drive's lock was not reached" in words
    other = le.request_words(False, "eject: CD-ROM eject command failed")
    assert not other.startswith("the eject request was refused by the kernel")
    assert "the drive's lock was not reached" not in other
    assert le.request_words(True, "").startswith("THE TRAY OPENED")


def test_the_press_says_not_seen_open_opened_or_not_measured() -> None:
    """The fork's round 46 lap 11 S10: with no tray-open sense and no reading in
    the rip, the words say the tray was not seen open, never that it stayed shut
    or that the lock held."""
    pressed = le.press_words(True, 120, tray_open=False)
    assert pressed == (
        "you said you pressed the drive's eject button; the tray was not seen open; "
        f"{ler.NOT_DETERMINED}"
    )
    assert le.press_words(False, 120, tray_open=False) == (
        "not measured: nobody said they pressed the button within 120 s, the rip "
        "reported no media change, and the tray was not seen open; "
        f"{ler.NOT_DETERMINED}"
    )
    # R397: a tray found open AFTER the rip says nothing about the lock while it
    # held, since the app does not read the tray while a rip holds the drive.
    opened = le.press_words(True, 120, tray_open=True)
    assert opened.startswith("THE TRAY WAS OPEN after the rip")
    assert "whether the lock kept it shut until the rip let go is not determined" in (
        opened
    )
    assert "did not hold" not in opened


def test_a_media_change_is_a_press_the_drive_reported_not_nobody_pressing() -> None:
    """R397, the 2026-12-19 run: nobody clicked, cyanrip stopped on the drive's
    media change, and the app read the tray open 2 s after the rip ended."""
    words = le.press_words(
        False, 120, tray_open=False, stopped=_CHANGED, opened_after_s=2.2
    )
    assert words.startswith("a press reached the drive under the lock")
    assert f"('{le.MEDIA_CHANGED_WORDS}')" in words
    assert "nobody clicked the console's button" in words
    assert "the tray was first read open 2 s after the rip ended" in words
    assert "is not determined" in words and "not measured" not in words
    shut = le.press_words(True, 120, tray_open=False, stopped=_CHANGED)
    assert shut.endswith(ler.NOT_DETERMINED)
    assert "you said you pressed it" in shut


def test_a_media_change_without_the_tray_shown_open_names_no_press() -> None:
    """The fork's round 46 lap 9 S9: a media change has more than one cause. With
    no tray-open sense in the record and the tray never read open, the words say
    what the drive reported and that its cause is not shown, never that a press
    reached the drive."""
    for answered in (True, False):
        words = le.press_words(answered, 120, tray_open=False, stopped=_CHANGED)
        assert "a press reached the drive" not in words, words
        assert words.startswith("cyanrip stopped the rip on the drive's media-change")
        assert f"('{le.MEDIA_CHANGED_WORDS}')" in words
        assert "what made the drive report it is not shown" in words
        assert words.endswith(ler.NOT_DETERMINED)


def test_cyanrip_s_media_change_stop_is_found_in_its_output() -> None:
    found = le.disc_stop_line
    assert found(["Ripping track 1", "", "Drive media changed, stopping!"]) == _CHANGED
    assert found(["Drive media changed, stopping!\n"]) == _CHANGED
    assert not found(["Drive media change query failed (libcdio error -2)"])
    assert not found(["said: Drive media changed, stopping!"])
    assert not found([None, 7, b"Drive media changed"])


#: `.41`'s line for a read that met no disc (the fork's round 48 lap 1 S6), with what
#: `crip_no_disc_tray` puts after each ASCQ (`cyanrip@178ed480:src/drive_caps.c`).
_NO_DISC: str = (
    "Drive answered a read with no disc present (sense key 2h, ASC 3Ah, ASCQ {}), "
    "stopping!"
)
_NO_DISC_OPEN: str = _NO_DISC.format("02h, tray open")


@pytest.mark.parametrize("ascq", ["02h, tray open", "01h, tray closed", "00h"])
def test_dot41_s_no_disc_stop_is_found_too(ascq: str) -> None:
    """R452, their S8: this step looked for the old words alone, so on `.41` a press
    read as *the rip reported no media change* beside a tray it saw open."""
    line = _NO_DISC.format(ascq)
    assert le.disc_stop_line(["Ripping track 1", f"{line}\n"]) == line
    assert le.disc_stop_line([f"said: {line}"]) == ""


def test_the_drive_s_own_tray_open_in_dot41_s_line_shows_the_press() -> None:
    """The line carries the drive's word that its tray is open, which the media-change
    line never did, so it shows the press with no other evidence; `tray closed` and a
    bare ASCQ do not."""
    words = le.press_words(True, 120, tray_open=False, stopped=_NO_DISC_OPEN)
    assert words.startswith(
        "a press reached the drive under the lock: cyanrip stopped the rip on the "
        "drive's answer to a read"
    )
    assert f"('{_NO_DISC_OPEN}')" in words
    for ascq in ("01h, tray closed", "00h"):
        line = _NO_DISC.format(ascq)
        words = le.press_words(True, 120, tray_open=False, stopped=line)
        assert "a press reached the drive" not in words, words
        assert "what made the drive report it is not shown" in words


@given(st.lists(st.one_of(st.text(), st.none(), st.integers(), st.binary())))
@settings(max_examples=200, deadline=None)
def test_reading_any_output_for_a_media_change_never_raises(lines: list[Any]) -> None:
    assert isinstance(le.disc_stop_line(lines), str)


def test_the_time_box_is_bounded() -> None:
    assert le.press_seconds(()) == (le.PRESS_DEFAULT_S, "")
    assert le.press_seconds(("90",)) == (90, "")
    assert le.press_seconds(("5",))[0] is None
    assert le.press_seconds(("soon",))[0] is None


def test_the_prompt_says_the_tray_should_not_open_and_it_is_safe() -> None:
    assert "should NOT open" in le.PRESS_PROMPT and "safe" in le.PRESS_PROMPT
    # On 2026-12-28 the tray opened, another disc went in, and the checked rip that
    # followed had nothing to rip: nothing had said to keep the disc (TASKS R470).
    assert "LEAVE THE SAME DISC IN IT" in le.PRESS_PROMPT
    assert "I pressed the eject button" in le.PRESS_PROMPT


def test_the_request_is_the_cdrom_method_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never the SCSI method, which allows removal first and so lifts the lock."""
    seen: list[list[str]] = []
    monkeypatch.setattr(
        drive_tray, "_eject", lambda args: (seen.append(args), (False, "busy"))[1]
    )
    assert drive_tray.request_eject("/dev/sr0") == (False, "busy")
    assert seen == [["-r", "/dev/sr0"]]


# --- The verbs, end to end with stand-ins ------------------------------------------


class _Runner:
    """Just enough of `ScriptRunner`: a window, a recorder, the deadline, a signal."""

    def __init__(
        self,
        argv: tuple[str, ...],
        *,
        own: bool = True,
        lines: tuple[str, ...] = ("cyanrip 0.6.37", _HELD),
    ) -> None:
        self.mixin: Any = type("R", (lev.LockedEjectVerbsMixin,), {})()
        worker = SimpleNamespace(_ripper_argv=argv, _stdout_lines=list(lines))
        status = SimpleNamespace(current_status=lambda: "Done — all 3 tracks")
        self.mixin._window = SimpleNamespace(_rip_worker=worker, _rip_progress=status)
        self.mixin._ripper_build_tag = "v0.6.37"
        self.mixin._own_rip_running = lambda: own
        self.mixin._search_press_line = lambda: ""  # no X8 search is on (R507)
        self.announced: list[str] = []
        self.mixin.announced = SimpleNamespace(emit=self.announced.append)
        self.records: list[tuple[Outcome, str]] = []
        self.mixin._record = lambda step, outcome, detail="", **_k: self.records.append(
            (outcome, detail)
        )
        self.predicate: Callable[[], bool] | None = None

        def arm(step: Any, seconds: float, predicate: Any = None) -> None:
            self.predicate = predicate

        self.mixin._arm_deadline = arm

    def settle(
        self, *, end_rip_after: int = 3, on_tick: Callable[[int], None] | None = None
    ) -> tuple[Outcome, str]:
        """Tick the predicate, as the runner would, until it settles."""
        import time

        assert self.predicate is not None
        for tick in range(3000):
            if on_tick is not None:
                on_tick(tick)
            if tick == end_rip_after:
                self.mixin._window._rip_worker = None  # the rip ends
            if self.predicate():
                return self.mixin._deadline_outcome, self.mixin._deadline_detail
            time.sleep(0.003)
        raise AssertionError("the step never settled")


@pytest.fixture
def lockable(monkeypatch: pytest.MonkeyPatch) -> None:
    from platterpus.adapters import drive_flags_args
    from platterpus.uiscript import offset_grading

    monkeypatch.setattr(offset_grading, "selected_device", lambda _w: "/dev/sr0")
    monkeypatch.setattr(
        drive_flags_args, "lock_tray_args_for_build", lambda _t: ["--lock-tray"]
    )
    monkeypatch.setattr(le, "AFTER_RIP_WATCH_S", 0.0)  # R397's watch, off here


def _step(verb: str, *args: str) -> Any:
    return SimpleNamespace(verb=verb, args=list(args), line_no=9, source=verb)


def test_without_a_locked_rip_neither_asks_anything(
    lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(drive_tray, "request_eject", lambda d: asked.append(d))
    run = _Runner(("cyanrip", "-l", "1-3"))
    run.mixin._do_eject_while_ripping(_step("eject-while-ripping"))
    assert [o for o, _ in run.records] == [Outcome.INFO]
    assert run.records[0][1].startswith(
        "not measured: the rip under it was not started"
    )
    assert run.predicate is None
    # R347: the press step measures nothing either, but waits for the rip to end,
    # so the step after it never meets that rip.
    run.mixin._do_press_eject_button(_step("press-eject-button"))
    outcome, detail = run.settle()
    assert outcome is Outcome.INFO
    assert detail.startswith("not measured: the rip under it was not started")
    assert run.mixin._window._rip_worker is None
    assert asked == [] and run.announced == []
    assert run.mixin.hand_prompt_line() == ""


def test_a_kernel_refusal_settles_at_once_with_the_rip_still_reading(
    lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """So the button step can follow under the SAME locked rip."""
    monkeypatch.setattr(drive_tray, "request_eject", lambda d: (False, _BUSY))
    run = _Runner(_LOCKED)
    run.mixin._do_eject_while_ripping(_step("eject-while-ripping"))
    outcome, detail = run.settle(end_rip_after=10**6)
    assert outcome is Outcome.INFO
    assert detail.startswith("the eject request was refused by the kernel")
    assert detail.endswith("the rip reads on")
    assert run.mixin._window._rip_worker is not None


def test_a_request_that_opened_the_tray_closes_it_only_after_the_rip(
    lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    monkeypatch.setattr(drive_tray, "request_eject", lambda d: (True, ""))
    monkeypatch.setattr(drive_media, "probe_disc_status", lambda d: drive_media.OPEN)
    run = _Runner(_LOCKED)

    def close(device: str) -> TrayCycle:
        reading = run.mixin._window._rip_worker is not None
        order.append("close while reading" if reading else "close after the rip")
        return TrayCycle(True, True, 8.0, "")

    monkeypatch.setattr(drive_tray, "close_and_wait", close)
    run.mixin._do_eject_while_ripping(_step("eject-while-ripping"))
    outcome, detail = run.settle(end_rip_after=40)
    assert outcome is Outcome.INFO  # a finding, never a FAIL
    assert detail.startswith("THE TRAY OPENED")
    assert "closed after the rip ended; disc back after 8.0s" in detail
    assert order == ["close after the rip"]


def test_a_pressed_button_with_the_tray_shut_is_the_lock_holding(
    lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed: list[str] = []
    monkeypatch.setattr(drive_media, "probe_disc_status", lambda d: drive_media.DISC)
    monkeypatch.setattr(drive_tray, "close_and_wait", lambda d: closed.append(d))
    run = _Runner(_LOCKED)
    run.mixin._do_press_eject_button(_step("press-eject-button", "60"))
    prompts: list[str] = []

    def person(tick: int) -> None:
        if run.announced and not prompts:  # asked once the row said held
            prompts.append(run.mixin.hand_prompt_line())
            run.mixin.answer_hand_prompt()  # the console's button

    outcome, detail = run.settle(end_rip_after=20, on_tick=person)
    assert "should NOT open" in run.announced[0]
    assert prompts == [le.PRESS_PROMPT]
    assert outcome is Outcome.INFO
    assert detail.startswith(
        "you said you pressed the drive's eject button; the tray was not seen open"
    )
    assert "the rip then ended: Done — all 3 tracks" in detail
    assert closed == [] and run.mixin.hand_prompt_line() == ""


def test_nobody_pressing_is_not_measured_and_the_run_goes_on(
    lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(drive_media, "probe_disc_status", lambda d: drive_media.DISC)
    monkeypatch.setattr(le, "PRESS_DEFAULT_S", 0)
    run = _Runner(_LOCKED)
    run.mixin._do_press_eject_button(_step("press-eject-button"))
    outcome, detail = run.settle(end_rip_after=5)
    assert outcome is Outcome.INFO
    assert detail.startswith(
        "not measured: nobody said they pressed the button within 0 s"
    )


def test_a_tray_found_open_after_the_press_is_said_and_closed(
    lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(drive_media, "probe_disc_status", lambda d: drive_media.OPEN)
    monkeypatch.setattr(
        drive_tray, "close_and_wait", lambda d: TrayCycle(True, True, 5.0, "")
    )
    run = _Runner(_LOCKED)
    run.mixin._do_press_eject_button(_step("press-eject-button", "30"))

    def person(tick: int) -> None:
        if run.announced:
            run.mixin.answer_hand_prompt()

    outcome, detail = run.settle(end_rip_after=5, on_tick=person)
    assert outcome is Outcome.INFO
    assert detail.startswith("THE TRAY WAS OPEN after the rip (you said you pressed it")
    assert "disc back after 5.0s" in detail


def test_the_owner_s_press_of_2026_12_19_reads_as_a_press_not_nobody(
    lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R397 through the step: the lock row held, the prompt shown, nobody clicks
    the console's button; cyanrip's output ends with its media-change stop and
    the window lets the worker go; two ticks later the media poll reads the tray
    open, then the person pushes it back with the disc in, before the step looks.
    0.7.138 said "nobody pressed the button (the tray stayed shut)" here."""
    monkeypatch.setattr(drive_media, "probe_disc_status", lambda d: drive_media.DISC)
    monkeypatch.setattr(le, "PRESS_DEFAULT_S", 0)
    monkeypatch.setattr(le, "AFTER_RIP_WATCH_S", 0.2)  # ~60 ticks of the harness
    run = _Runner(_LOCKED)
    win = run.mixin._window
    win._media_watcher = SimpleNamespace(last_status=drive_media.DISC)  # stale
    worker = win._rip_worker
    run.mixin._do_press_eject_button(_step("press-eject-button"))

    def drive(tick: int) -> None:
        if tick == 4:  # the rip's last lines, before the window lets it go
            worker._stdout_lines += [
                "cdio error: 007: Unknown, unrecoverable error reading data",
                "Drive media changed, stopping!",
                "Error ripping: Input/output error",
            ]
        if win._rip_worker is None:
            ended = drive.__dict__.setdefault("ended", tick)
            if tick == ended + 2:
                win._media_watcher.last_status = drive_media.OPEN
            if tick == ended + 6:
                win._media_watcher.last_status = drive_media.DISC

    outcome, detail = run.settle(end_rip_after=5, on_tick=drive)
    assert outcome is Outcome.INFO
    assert detail.startswith("a press reached the drive under the lock"), detail
    assert "nobody clicked the console's button" in detail
    assert "the tray was first read open 0 s after the rip ended" in detail
    assert "the tray was shut again by the time the step looked" in detail
    assert "nobody said they pressed" not in detail and "not measured" not in detail


# --- The console's button --------------------------------------------------------


def test_the_console_shows_the_button_only_while_the_step_waits(qapp: Any) -> None:
    from PySide6.QtWidgets import QWidget

    from platterpus.ui.dialogs.script_console import ScriptConsoleDialog

    window = QWidget()
    console = ScriptConsoleDialog(window)
    answered: list[bool] = []
    text = [le.PRESSED_BUTTON]
    try:
        assert console._pressed_button.isHidden()  # hidden until a step asks
        console._runner = SimpleNamespace(  # type: ignore[assignment]  # a stand-in runner
            running=True,
            progress_line=lambda: "",
            swap_countdown_line=lambda: "",
            hand_prompt_line=lambda: le.PRESS_PROMPT,
            hand_button_text=lambda: text[0],
            answer_hand_prompt=lambda: answered.append(True),
            # The real runner's R353 surface: no notice, so no notice window.
            current_notice=lambda: None,
            # TASKS R388's: no disc loop asking, so no damaged-disc offer.
            disc_offer_open=lambda: False,
            disc_offered_damaged=lambda: False,
        )
        console._refresh_status()
        assert not console._pressed_button.isHidden()
        assert console._damaged_button.isHidden(), "offered only while the loop asks"
        assert le.PRESS_PROMPT in console.status_text()
        assert console._pressed_button.text() == le.PRESSED_BUTTON
        console._pressed_button.click()
        assert answered == [True] and console._pressed_button.isHidden()
        # X8 (TASKS R507): its first step's button says what that click means, and
        # its press shows the words with nothing to click.
        text[0] = search_eject.READY_BUTTON
        console._refresh_status()
        assert not console._pressed_button.isHidden()
        assert console._pressed_button.text() == search_eject.READY_BUTTON
        text[0] = ""
        console._refresh_status()
        assert console._pressed_button.isHidden()
        assert le.PRESS_PROMPT in console.status_text()
    finally:
        console._runner = None
        console.close()
        console.deleteLater()
        window.deleteLater()


# --- Where it runs ---------------------------------------------------------------


def test_read_speed_cap_asks_both_under_its_own_rip_and_records_the_rip() -> None:
    for name in ("drivecap.txt", "fullacceptance.txt"):
        verbs = [
            s.verb
            for s in parse((packaged_scripts_dir() / name).read_text(encoding="utf-8"))
        ]
        at = verbs.index("eject-while-ripping")
        assert verbs.count("eject-while-ripping") == 1, name
        assert verbs.count("press-eject-button") == 1, name
        assert verbs[at - 2 : at] == ["rip", "wait"], name
        # R312: the rip has ended before its result is read. R347: the press
        # step waits it out on every path, so the step after it asks that no
        # rip is left rather than waiting for one.
        assert verbs[at + 1 : at + 5] == [
            "press-eject-button",
            "expect-no-rip",
            "record-accuracy",
            "pick-release",
        ], name


# --- R267: only a lock the rip's own banner says is HELD lets either step ask ----


def test_only_a_held_row_lets_a_step_ask() -> None:
    assert le.lock_gate(_HELD, rip_reading=True) == (True, "")
    go, why = le.lock_gate(_NOT_HELD, rip_reading=True)
    assert not go
    assert why == f"not measured: the drive's lock was not held ({_NOT_HELD})"
    go, why = le.lock_gate("Tray lock:      clamped shut", rip_reading=True)
    assert not go and "a wording this build does not read" in why
    assert "within 300 s" in le.lock_gate(None, rip_reading=True)[1]
    assert "the rip ended before" in le.lock_gate(None, rip_reading=False)[1]


def test_the_row_is_found_in_the_rips_output() -> None:
    assert le.lock_line(["Opening drive...", _NOT_HELD + "\r\n", _HELD]) == _NOT_HELD
    assert le.lock_line(["Opening drive...", "Track 1"]) is None
    assert le.lock_line([None, 3, _HELD]) == _HELD


@settings(max_examples=300, deadline=None)
@given(
    st.lists(
        st.one_of(
            st.text(max_size=120),
            st.text(max_size=80).map(lambda t: "Tray lock:      " + t),
            st.none(),
            st.integers(),
        ),
        max_size=12,
    ),
    st.booleans(),
)
def test_reading_any_output_for_the_row_never_raises(
    lines: list[object], reading: bool
) -> None:
    line = le.lock_line(lines)
    go, why = le.lock_gate(line, rip_reading=reading)
    assert go is (line is not None and why == "")
    assert go or why.startswith("not measured:")


@pytest.mark.parametrize("verb", ["press-eject-button", "eject-while-ripping"])
def test_the_forks_not_held_row_asks_nobody_and_sends_nothing(
    verb: str, lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner's 2026-12-04 run: the lock never held, so the button would have
    opened the tray and ended the rip. Neither step may prompt or eject then."""
    asked: list[str] = []
    monkeypatch.setattr(drive_tray, "request_eject", lambda d: asked.append(d))
    run = _Runner(_LOCKED, lines=("cyanrip 0.6.37", _NOT_HELD))
    getattr(run.mixin, f"_do_{verb.replace('-', '_')}")(_step(verb))
    pressing = verb == "press-eject-button"
    # The request step leaves the rip reading for the press step; the press step
    # waits it out (R347), so here the rip ends a few ticks in.
    outcome, detail = run.settle(end_rip_after=3 if pressing else 10**6)
    assert outcome is Outcome.INFO
    assert detail.startswith(
        f"not measured: the drive's lock was not held ({_NOT_HELD})"
    )
    assert "nothing was sent and nobody was asked" in detail
    assert asked == [] and run.announced == []
    assert run.mixin.hand_prompt_line() == ""
    assert (run.mixin._window._rip_worker is None) is pressing


def test_a_step_waits_for_the_row_then_asks_once_it_says_held(
    lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = _Runner(_LOCKED, lines=("cyanrip 0.6.37", "Opening drive..."))
    run.mixin._do_press_eject_button(_step("press-eject-button", "30"))
    worker = run.mixin._window._rip_worker
    seen: list[int] = []

    def tick(n: int) -> None:
        if n == 5:
            worker._stdout_lines.append(_HELD)  # the header reaches the row
        if run.announced and not seen:
            seen.append(n)
            run.mixin.answer_hand_prompt()

    monkeypatch.setattr(drive_media, "probe_disc_status", lambda d: drive_media.DISC)
    outcome, detail = run.settle(end_rip_after=40, on_tick=tick)
    assert seen and seen[0] > 5, "the person was asked before the row said held"
    assert "you said you pressed the drive's eject button; the tray was not" in detail
    assert "lock held" not in detail  # the row says it was taken, not that it held


def test_no_row_within_the_bound_is_not_measured(
    lockable: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(le, "LOCK_LINE_WAIT_S", 0.0)
    run = _Runner(_LOCKED, lines=("cyanrip 0.6.37",))
    run.mixin._do_press_eject_button(_step("press-eject-button"))
    outcome, detail = run.settle()
    assert outcome is Outcome.INFO and "printed no Tray lock: line" in detail
    assert run.announced == []


# --- R402: the rip's own record says what the drive reported under the lock ------

#: The BDR-209D's own MODE SENSE (10) reply under the ``current`` page control at
#: the open, as ``tests/test_drive_declared_pages.py`` pins it: page 2Ah's byte 6
#: is ``2B``, *Lock* 1 and *Lock State* 1 (``...2A363F17F1632B23...``, the bytes the
#: 2026-12-19 record held at the open).
_OPEN_REPLY = (
    "00B2000000000000010A00030000000000000000053260C7081000000000000000200096"
    "000000000000000000000000000000000000000000000000000000000000000000000000"
    "080A040000000000000000000E0E04000000004B01FF02FF000000001A0A0003000000C8"
    "000012C01D0A000000000078151800032A363F17F1632B23"
    "09A501000FA009A5"
    "00001B901B900001000000001B90000600001B900000160D0000108A00000B07000006E4000002C2"
)
#: ``declared_at_exit.capabilities_page.bytes``: the run's own first 16 bytes
#: (``004A0000000000002A423F17F1632923``: MODE SENSE (10)'s 8-byte header, then page
#: 2Ah with byte 6 ``29``, *Lock* 1, *Lock State* 0); past them, the open's page
#: bytes, padded with zeros to the 76 bytes the header declares.
_EXIT_UNLOCKED = (
    "004A0000000000002A423F17F1632923"
    "09A501000FA009A5"
    "00001B901B900001000000001B90000600001B900000160D0000108A00000B07000006E4000002C2"
    + "00"
    * 12
)
_EXIT_LOCKED = _EXIT_UNLOCKED.replace("F1632923", "F1632B23", 1)
#: The first of the run's three failed reads as its record kept it; the other two
#: are shaped like it, later (their own times are not quoted in TASKS R402).
_TRAY_OPEN_READS: list[dict[str, Any]] = [
    {
        "lsn": 15436 + 25 * n,
        "sectors": 25,
        "ms_since_open": 84805 + 9 * n,
        "utc": f"2026-12-19T16:25:43.{29 + 9 * n:03d}Z",
        "sense": "700002000000000e000000003a020000000000000000",
        "sense_key": 2,
        "asc": 58,
        "ascq": 2,
    }
    for n in range(3)
]


def _record(
    reads: list[dict[str, Any]] | None, *, exit_bytes: str = _EXIT_UNLOCKED
) -> dict[str, Any]:
    """A ``cyanrip-diagnostics/17`` record shaped like the 2026-12-19 rip's: track
    1's reads failed, tracks 2 and 3 were never read."""
    reply = {"answered": True, "truncated": False}
    return {
        "schema": "cyanrip-diagnostics/17",
        "drive_declared": {
            "mode_sense_all_pages": [
                {"page_control": "current", "length": 180, "bytes": _OPEN_REPLY}
                | reply,
                {"page_control": "saved", "answered": False, "bytes": None},
            ],
            "declared_at_exit": {
                "capabilities_page": {"length": 76, "bytes": exit_bytes} | reply,
                "read_performance": None,
            },
        },
        "rip": {
            "track_state": [
                {"number": 1, "failed_reads": reads, "failed_reads_dropped": 0},
                {"number": 2, "failed_reads": None, "failed_reads_dropped": None},
                {"number": 3, "failed_reads": None, "failed_reads_dropped": None},
            ]
        },
    }


def _press_under_a_record(
    monkeypatch: pytest.MonkeyPatch,
    records: tuple[Path, ...],
    *,
    stop_on_media_change: bool = True,
    stop_line: str = _CHANGED,
    read_open_after: bool = True,
    exit_lock: str = "",
) -> tuple[Outcome, str]:
    """The step as the 2026-12-19 run met it (R397's test): the lock row held,
    nobody clicks; optionally cyanrip's media-change stop and the media poll
    reading the tray open 2 ticks after the rip; then the rip's records are read."""
    monkeypatch.setattr(drive_media, "probe_disc_status", lambda d: drive_media.DISC)
    monkeypatch.setattr(le, "PRESS_DEFAULT_S", 0)
    monkeypatch.setattr(le, "AFTER_RIP_WATCH_S", 0.2)
    run = _Runner(_LOCKED)
    win = run.mixin._window
    win._media_watcher = SimpleNamespace(last_status=drive_media.DISC)
    worker = win._rip_worker
    worker.diagnostics_records = records  # an attribute, as the real property reads
    run.mixin._do_press_eject_button(_step("press-eject-button"))

    def drive(tick: int) -> None:
        if tick == 4 and stop_on_media_change:
            worker._stdout_lines += [stop_line]
        if tick == 4 and exit_lock:  # `.40`'s closing block, before the rip ends
            worker._stdout_lines += [f"Lock at exit:   {exit_lock}"]
        if win._rip_worker is None and read_open_after:
            ended = drive.__dict__.setdefault("ended", tick)
            if tick == ended + 2:
                win._media_watcher.last_status = drive_media.OPEN
            if tick == ended + 6:
                win._media_watcher.last_status = drive_media.DISC

    return run.settle(end_rip_after=5, on_tick=drive)


def _written(tmp_path: Path, record: object, name: str = "x7.json") -> tuple[Path]:
    path = tmp_path / name
    path.write_text(json.dumps(record), encoding="utf-8")
    return (path,)


def test_the_lock_bits_are_read_at_the_open_and_at_exit() -> None:
    record = _record(_TRAY_OPEN_READS)
    assert drive_declarations.lock_bits(record) == (True, True)
    assert drive_declarations.lock_bits_at_exit(record) == (True, False)
    locked = _record([], exit_bytes=_EXIT_LOCKED)
    assert drive_declarations.lock_bits_at_exit(locked) == (True, True)
    del locked["drive_declared"]["declared_at_exit"]
    assert drive_declarations.lock_bits_at_exit(locked) == (None, None)


def test_the_2026_12_19_record_says_the_tray_opened_under_the_lock(
    lockable: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """R402: the drive's own sense (tray open, 16:25:43.029Z) while cyanrip held
    the drive, and Lock State 1 at the open, 0 at exit: the R397 words' "not
    determined" is settled, and the lock is never said to have held."""
    records = _written(tmp_path, _record(_TRAY_OPEN_READS))
    outcome, detail = _press_under_a_record(monkeypatch, records)
    assert outcome is Outcome.INFO  # a measurement, never a FAIL (X7)
    assert detail.startswith("a press reached the drive under the lock"), detail
    assert (
        "the drive reported its tray OPEN at 2026-12-19T16:25:43.029Z while the rip "
        "held the drive (a failed read's sense: key 2, ASC 3Ah, ASCQ 02h"
    ) in detail
    assert "so the lock did not keep it shut" in detail
    assert "the lock was off by the rip's end" in detail
    assert "Lock State 1 at the open and 0 at exit" in detail
    assert "not determined" not in detail and "lock held" not in detail
    assert "the tray was first read open 0 s after the rip ended" in detail


def test_dot40_s_lock_at_exit_line_reaches_the_step_s_words(
    lockable: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The fork's round 47 lap 1 S20, their PP-21: the step says what the drive
    reported at the end, from cyanrip's own line, and without the line (`.39`)
    says exactly what it said."""
    records = _written(tmp_path, _record(_TRAY_OPEN_READS))
    _, without = _press_under_a_record(monkeypatch, records)
    _, said = _press_under_a_record(monkeypatch, records, exit_lock=_EXIT_NOT_HELD)
    clause = (
        "cyanrip's Lock at exit: says the drive's lock state read NOT held at the end"
    )
    assert clause in said and clause not in without
    assert "Lock at exit" not in without
    assert without.split("; the rip then ended")[0] in said


def test_dot41_s_no_disc_stop_reaches_the_step_s_words(
    lockable: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """R452, the fork's round 48 lap 1 S8, through the step itself: `.41` ends the rip
    on the read that met the open tray, and the step says a press reached the drive,
    in that line's own words. Until 2026-12-27 it said the rip reported no change."""
    records = _written(tmp_path, _record(_TRAY_OPEN_READS))
    _, detail = _press_under_a_record(monkeypatch, records, stop_line=_NO_DISC_OPEN)
    assert "a press reached the drive under the lock" in detail, detail
    assert f"('{_NO_DISC_OPEN}')" in detail, detail
    _, before = _press_under_a_record(monkeypatch, records)
    assert _NO_DISC_OPEN not in before and f"('{_CHANGED}')" in before, before


def test_the_record_alone_says_open_when_the_tray_was_back_before_the_step_looked(
    lockable: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The media poll never read it open, but the drive's sense did: R397's words
    would have said the lock held; the record says it did not."""
    records = _written(tmp_path, _record(_TRAY_OPEN_READS))
    _, detail = _press_under_a_record(monkeypatch, records, read_open_after=False)
    assert "so the lock did not keep it shut" in detail
    assert "lock held" not in detail and "stayed SHUT" not in detail


def test_ascq_01h_is_no_disc_with_the_tray_closed_never_the_tray_open(
    lockable: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    closed = [
        dict(read, ascq=1, sense=read["sense"].replace("3a02", "3a01"))
        for read in _TRAY_OPEN_READS
    ]
    records = _written(tmp_path, _record(closed))
    _, detail = _press_under_a_record(monkeypatch, records)
    assert (
        "a failed read at 2026-12-19T16:25:43.029Z reported no disc with the tray "
        "CLOSED (sense key 2, ASC 3Ah, ASCQ 01h), not the tray open"
    ) in detail
    assert "tray OPEN" not in detail and "did not keep it shut" not in detail
    # The lock was off by the end, so what is left open is when the tray opened.
    assert "the lock was off by the rip's end" in detail
    assert "whether the tray opened before the rip let go is not determined" in detail


def test_no_failed_reads_and_a_lock_still_on_claim_nothing_against_the_lock(
    lockable: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Nobody clicked, cyanrip did not stop, the tray was not seen open: whether
    a press happened is not determined, and no failed read is no claim at all."""
    records = _written(tmp_path, _record([], exit_bytes=_EXIT_LOCKED))
    _, detail = _press_under_a_record(
        monkeypatch, records, stop_on_media_change=False, read_open_after=False
    )
    assert detail.startswith(
        "not measured: nobody said they pressed the button within 0 s, the rip "
        "reported no media change, and the tray was not seen open; the rip's own "
        "record reads page 2Ah's Lock State 1 at the open and still 1 at exit"
    ), detail
    assert "did not keep it shut" not in detail and "lock was off" not in detail
    assert "lock held" not in detail


@pytest.mark.parametrize(
    ("content", "why"),
    [
        (None, "x7.json was not written"),
        ("{not json", "x7.json is not JSON"),
        ('["cyanrip-diagnostics/17"]', "the record is not a JSON object"),
        ('{"schema": "other/1"}', "the file is not a cyanrip diagnostics record"),
    ],
)
def test_a_missing_or_malformed_record_is_not_determined(
    content: str | None,
    why: str,
    lockable: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    path = tmp_path / "x7.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    _, detail = _press_under_a_record(monkeypatch, (path,))
    assert f"{ler.NOT_DETERMINED} (the rip's own record was not read: {why}" in (detail)
    assert "tray OPEN" not in detail and "lock held" not in detail
    assert str(tmp_path) not in detail, "a folder in the words"


def test_two_passes_read_as_one_rip() -> None:
    """The earliest tray seen; the lock at the first open and the last exit."""
    first = ler.read_record(_record([], exit_bytes=_EXIT_LOCKED))
    second = ler.read_record(_record(_TRAY_OPEN_READS[1:]))
    both = ler.combine([first, ler.TrayLockRecord(), second])
    assert both.tray_open_reported is True
    assert both.tray_open_utc == "2026-12-19T16:25:43.038Z"
    assert (both.lock_at_open, both.lock_at_exit) == (True, False)
    assert ler.combine([]) == ler.TrayLockRecord()
    assert ler.record_paths(SimpleNamespace(diagnostics_records=7)) == ()
    assert ler.record_paths(None) == ()


def test_the_real_workers_records_are_found(qapp: object, tmp_path: Path) -> None:
    """TASKS R424: on the owner's one-disc run of 2026-12-23 the press step said *"no
    record was named for this rip"* of a rip whose record was in the bundle. It
    called ``RipWorker.diagnostics_records``, a property, as a method; the stand-in
    above had a function there, so every test passed."""
    worker = RipWorker(
        cast(RipBackend, SimpleNamespace()),
        RipParameters(
            drive="/dev/sr0",
            release_id="mbid-abc",
            output_dir=tmp_path,
            track_template="t",
        ),
    )
    assert ler.record_paths(worker) == ()  # before a pass has started
    (path,) = _written(tmp_path, _record(_TRAY_OPEN_READS))
    worker._diagnostics_records.append(path)
    assert ler.record_paths(worker) == (path,)
    assert ler.load_records(ler.record_paths(worker)).tray_open_reported is True


_JSONISH = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=30),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(st.text(max_size=12), inner, max_size=4)
    ),
    max_leaves=16,
)
_FAILED_READ = st.fixed_dictionaries(
    {},
    optional={
        "lsn": st.integers(-200, 500_000) | _JSONISH,
        "sectors": st.integers(0, 30) | _JSONISH,
        "sense": st.sampled_from([_TRAY_OPEN_READS[0]["sense"], "zz"]) | _JSONISH,
        "sense_key": st.integers(0, 16) | _JSONISH,
        "asc": st.sampled_from([0x3A, 0, 300]) | _JSONISH,
        "ascq": st.integers(0, 3) | _JSONISH,
        "utc": st.sampled_from(["2026-12-19T16:25:43.029Z", "noon"]) | _JSONISH,
    },
)
_REPLY = st.fixed_dictionaries(
    {},
    optional={
        "page_control": st.sampled_from(["current", "saved"]) | _JSONISH,
        "answered": st.booleans() | _JSONISH,
        "bytes": st.sampled_from([_OPEN_REPLY, _EXIT_UNLOCKED, "2A", "0"]) | _JSONISH,
    },
)
_RECORDISH = st.fixed_dictionaries(
    {"schema": st.just("cyanrip-diagnostics/17") | _JSONISH},
    optional={
        "rip": st.fixed_dictionaries(
            {
                "track_state": st.lists(
                    st.fixed_dictionaries(
                        {},
                        optional={
                            "failed_reads": st.lists(_FAILED_READ, max_size=4)
                            | _JSONISH
                        },
                    )
                    | _JSONISH,
                    max_size=3,
                )
            }
        )
        | _JSONISH,
        "drive_declared": st.fixed_dictionaries(
            {},
            optional={
                "mode_sense_all_pages": st.lists(_REPLY, max_size=3) | _JSONISH,
                "declared_at_exit": st.fixed_dictionaries(
                    {}, optional={"capabilities_page": _REPLY}
                )
                | _JSONISH,
            },
        )
        | _JSONISH,
    },
)


@settings(max_examples=300, deadline=None)
@given(st.one_of(_JSONISH, _RECORDISH), st.booleans(), st.booleans())
def test_reading_any_record_never_raises_and_never_says_the_lock_held(
    data: object, opened: bool, changed: bool
) -> None:
    reading = ler.read_record(data)
    assert reading.state in {"read", "unrecognised"}
    if reading.state != "read":
        assert reading.tray_open_reported is None and reading.lock_at_exit is None
    for each in (reading, ler.combine([reading, ler.TrayLockRecord()])):
        clause = ler.record_clause(each)
        assert clause and "lock held" not in clause
        if each.tray_open_reported is not True:
            assert "did not keep it shut" not in clause
        # The fork's round 46 lap 11 S10: no branch, pressed or not, says the
        # tray stayed shut or the lock held; nothing in a rip can show either.
        for answered in (False, True):
            stopped = _CHANGED if changed else ""
            words = le.press_words(answered, 120, opened, stopped=stopped, record=each)
            assert words and "lock held" not in words, words
            assert "stayed shut" not in words.lower(), words
            # Their lap 13 S8: a press nothing but the person reports is theirs.
            assert "button was pressed" not in words, words


# --- S20: X7 says what the drive's lock read at the end (`.40`) -----------------

#: The fork's `.40` closing-block values, `cyanrip@9559c6fd:src/drive_caps.c:84-101`.
_EXIT_HELD = "held (the drive's lock state, read before cyanrip released it)"
_EXIT_NOT_HELD = (
    "NOT held (the drive's lock state read unlocked before cyanrip released it)"
)
_EXIT_REASON = "the run was stopped by a signal"


def _x7(value: str | None, **kw: Any) -> str:
    lines = [] if value is None else ["Read stalls: none", f"Lock at exit:   {value}\n"]
    return le.press_words(True, 120, False, exit_lock=le.lock_at_exit(lines), **kw)


def test_x7_says_what_the_drive_reported_at_the_end() -> None:
    plain = le.press_words(True, 120, False)
    assert _x7(None) == plain, "with no line the words must be what they were"
    gone = _x7(_EXIT_NOT_HELD)
    assert gone.startswith(plain + "; ")
    assert "lock state read NOT held at the end" in gone
    assert "does not say what, nor that the tray moved" in gone
    assert "still read held at the end" in _x7(_EXIT_HELD)
    assert _EXIT_REASON in _x7(f"not read ({_EXIT_REASON})")
    assert "does not read (held, mostly)" in _x7("held, mostly")


def test_not_held_alone_never_says_the_press_moved_the_tray() -> None:
    """The line is the lock's, not the tray's: a press nobody else shows stays the
    person's report, and a run nobody pressed in stays not measured."""
    for answered in (True, False):
        words = le.press_words(
            answered,
            120,
            False,
            exit_lock=notes.LockAtExit(notes.LOCK_AT_EXIT_NOT_HELD),
        )
        assert "a press reached the drive" not in words
        assert "THE TRAY" not in words
    assert words.startswith("not measured: nobody said they pressed")


def test_x7_takes_the_last_closing_block_s_line() -> None:
    lines = [f"Lock at exit:   {_EXIT_HELD}", "x", f"Lock at exit:   {_EXIT_NOT_HELD}"]
    assert le.lock_at_exit(lines).state == notes.LOCK_AT_EXIT_NOT_HELD
    assert le.lock_at_exit(["  Lock at exit:   " + _EXIT_HELD]) == notes.LockAtExit()
    assert le.lock_at_exit([None, 3]) == notes.LockAtExit()  # never raises


@given(st.text(max_size=400))
def test_no_lock_at_exit_value_makes_the_words_raise(value: str) -> None:
    assert le.exit_lock_clause(notes.read_lock_at_exit(value))
    assert isinstance(le.lock_at_exit([f"Lock at exit:   {value}"]).state, str)
