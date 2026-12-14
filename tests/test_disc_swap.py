"""``swap-disc`` and ``skip-rest-if-failed`` (TASKS R260, the owner's choices of 2026-12-04).

One run over more than one disc: the Full run asks for the damaged disc and then
counts every other disc in a Disc census. No drive here, so the window is a
stand-in carrying the attributes the real `MainWindow` has (checked against its
source below, so the stand-in cannot read a name the window lacks), and the
person is a callback that changes what the stand-in shows between ticks.
"""

from __future__ import annotations

import dataclasses
import threading
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from test_uiscript_rip_verbs import _window

from platterpus import drive_media, drive_tray
from platterpus.uiscript import disc_swap_verbs
from platterpus.uiscript.disc_swap import (
    DEFAULT_MINUTES,
    EMPTY_DONE_S,
    MAX_MINUTES,
    DriveView,
    SwapWatch,
    Verdict,
    parse_swap,
)
from platterpus.uiscript.report import Outcome, RunReport
from platterpus.uiscript.runner import ScriptRunner
from platterpus.uiscript.script import Step, parse

REFERENCE = "refDiscId0000000000000000000-"
DAMAGED = "damagedDiscId00000000000000-"
OTHER = "otherDiscId0000000000000000-"

# --- The pure half --------------------------------------------------------------


def test_the_grammar_minutes_first_then_until_none_then_the_words() -> None:
    request, problem = parse_swap(["the", "damaged", "disc"])
    assert request is not None and not problem
    assert (request.minutes, request.until_none, request.words) == (
        DEFAULT_MINUTES,
        False,
        "the damaged disc",
    )
    request, _ = parse_swap(["720", "until-none", "the", "next", "disc"])
    assert request is not None
    assert (request.minutes, request.until_none, request.words) == (
        720,
        True,
        "the next disc",
    )
    assert "12 hours" in request.announcement()
    assert "close the tray with no disc in it" in request.announcement()
    assert "close the tray with no disc" not in parse_swap(["x"])[0].announcement()  # type: ignore[union-attr]
    for bad in (["0", "x"], [str(MAX_MINUTES + 1), "x"], ["30"], ["until-none"], []):
        request, problem = parse_swap(bad)
        assert request is None and problem, bad


def _view(
    status: str | None, disc: str, tracks: int, scanning: bool = False
) -> DriveView:
    return DriveView(status, disc, tracks, scanning)


def test_nothing_counts_until_the_disc_taken_out_has_left() -> None:
    watch = SwapWatch(REFERENCE, frozenset({REFERENCE}), until_none=False)
    # The window still shows the old disc for the six seconds a removal takes.
    assert watch.observe(_view(drive_media.DISC, REFERENCE, 14), 0.0)[0] is Verdict.WAIT
    assert watch.observe(_view(drive_media.OPEN, REFERENCE, 14), 1.0)[0] is Verdict.WAIT
    # A quick swap: the drive reports a disc again before the window has read it,
    # so the screen still shows the old one. Not "the same disc back": the
    # window has not read the disc in the drive yet (the tray must not reopen).
    assert watch.observe(_view(drive_media.DISC, REFERENCE, 14), 3.0)[0] is Verdict.WAIT
    assert watch.observe(_view(drive_media.OPEN, "", 0), 7.0)[0] is Verdict.WAIT
    # The new disc is being read: not yet.
    assert watch.observe(_view(None, "", 0, scanning=True), 30.0)[0] is Verdict.WAIT
    assert watch.observe(_view(drive_media.DISC, DAMAGED, 18), 40.0) == (
        Verdict.NEW,
        DAMAGED,
    )


def test_the_same_disc_put_back_is_never_the_one_asked_for() -> None:
    watch = SwapWatch(REFERENCE, frozenset({REFERENCE}), until_none=False)
    watch.observe(_view(drive_media.OPEN, "", 0), 0.0)
    assert watch.observe(_view(drive_media.DISC, REFERENCE, 14), 10.0) == (
        Verdict.SAME_BACK,
        REFERENCE,
    )
    # Still the same disc on the next tick: waiting, not counted twice.
    assert (
        watch.observe(_view(drive_media.DISC, REFERENCE, 14), 11.0)[0] is Verdict.WAIT
    )
    watch.observe(_view(drive_media.OPEN, "", 0), 20.0)
    assert watch.observe(_view(drive_media.DISC, DAMAGED, 18), 30.0)[0] is Verdict.NEW


def test_a_census_never_counts_a_disc_twice_and_a_repeat_ends_it() -> None:
    watch = SwapWatch(DAMAGED, frozenset({REFERENCE, DAMAGED}), until_none=True)
    watch.observe(_view(drive_media.OPEN, "", 0), 0.0)
    assert watch.observe(_view(drive_media.DISC, REFERENCE, 14), 10.0) == (
        Verdict.DONE_REPEAT,
        REFERENCE,
    )
    assert watch.refused == [REFERENCE]


def test_a_census_ends_when_the_tray_is_closed_empty_and_stays_so() -> None:
    watch = SwapWatch(OTHER, frozenset({OTHER}), until_none=True)
    # Empty before the tray was ever seen open is the tray on its way: no answer.
    assert watch.observe(_view(drive_media.EMPTY, "", 0), 0.0)[0] is Verdict.WAIT
    assert watch.observe(_view(drive_media.EMPTY, "", 0), 60.0)[0] is Verdict.WAIT
    watch.observe(_view(drive_media.OPEN, "", 0), 61.0)
    watch.observe(_view(drive_media.EMPTY, "", 0), 70.0)
    assert (
        watch.observe(_view(drive_media.EMPTY, "", 0), 70.0 + EMPTY_DONE_S - 1)[0]
        is Verdict.WAIT
    )
    assert (
        watch.observe(_view(drive_media.EMPTY, "", 0), 70.0 + EMPTY_DONE_S)[0]
        is Verdict.DONE_EMPTY
    )
    # A required swap is never ended by an empty tray.
    required = SwapWatch(OTHER, frozenset(), until_none=False)
    required.observe(_view(drive_media.OPEN, "", 0), 0.0)
    required.observe(_view(drive_media.EMPTY, "", 0), 1.0)
    assert required.observe(_view(drive_media.EMPTY, "", 0), 999.0)[0] is Verdict.WAIT


# --- The verb, against a stand-in window ----------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr(disc_swap_verbs, "_clock", fake)
    return fake


@pytest.fixture
def trays(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each tray opening, by the thread that asked: never the GUI thread."""
    opened: list[str] = []

    def open_tray(_device: str) -> tuple[bool, str]:
        opened.append(threading.current_thread().name)
        return True, ""

    monkeypatch.setattr(drive_tray, "open_tray", open_tray)
    return opened


#: What `swap-disc` reads off the window, each set in `MainWindow.__init__`.
_READ_OFF_THE_WINDOW = (
    "_media_watcher",
    "_disc_info_thread",
    "_current_disc_id",
    "_current_num_tracks",
    "_current_release_id",
)


def test_every_name_the_swap_reads_is_one_the_real_window_sets() -> None:
    import inspect

    from platterpus.ui.main_window import MainWindow

    source = inspect.getsource(MainWindow.__init__)
    for name in _READ_OFF_THE_WINDOW:
        assert f"self.{name}" in source, name
    assert hasattr(drive_media.MediaWatcher(), "last_status")


def _swap_window(disc: str = REFERENCE, tracks: int = 14) -> Any:
    win = _window()
    win._media_watcher = SimpleNamespace(last_status=drive_media.DISC)
    win._current_disc_id = disc
    win._current_num_tracks = tracks
    win._disc_info_thread = None
    win._current_release_id = ""
    return win


def _runner(win: Any) -> tuple[ScriptRunner, list[str]]:
    runner = ScriptRunner(win)
    runner._report = RunReport(started_at="t", app_version="test")
    runner._reset_swap_state()
    said: list[str] = []
    runner.announced.connect(said.append)
    return runner, said


def _run_steps(
    runner: ScriptRunner,
    steps: list[Step],
    clock: _Clock,
    person: Callable[[float], None] = lambda _t: None,
) -> None:
    """Execute each step; tick a waiting one, letting the person act each tick."""
    for step in steps:
        runner._execute(step)
        ticks = 0
        while runner._deadline is not None:
            ticks += 1
            assert ticks < 20_000, "the step never resolved"
            clock.now += 5.0
            person(clock.now)
            runner._service_deadline()


def _wait_for_threads() -> None:
    for thread in threading.enumerate():
        if thread.name == "swap-disc":
            thread.join(timeout=5)


def test_a_swap_opens_the_tray_off_the_gui_thread_says_why_and_takes_the_new_disc(
    qapp: Any, clock: _Clock, trays: list[str]
) -> None:
    win = _swap_window()
    runner, said = _runner(win)
    start = clock.now

    def person(now: float) -> None:
        _wait_for_threads()
        if now - start < 60:
            win._media_watcher.last_status = drive_media.OPEN
            win._current_disc_id, win._current_num_tracks = "", 0
        else:
            win._media_watcher.last_status = drive_media.DISC
            win._current_disc_id, win._current_num_tracks = DAMAGED, 18

    _run_steps(
        runner, parse("swap-disc 720 the damaged disc (18 tracks)"), clock, person
    )
    record = runner._report.steps[-1]
    assert record.outcome is Outcome.PASS, record.detail
    assert DAMAGED in record.detail and REFERENCE in record.detail
    assert trays == ["swap-disc"], "the tray must open on the worker thread, once"
    assert threading.main_thread().name not in trays
    assert len(said) == 1 and "put in the damaged disc (18 tracks)" in said[0]
    assert "12 hours" in said[0]
    assert runner._swap_seen == [REFERENCE, DAMAGED]


def test_a_required_swap_that_runs_out_fails_and_holds_its_steps_to_the_next_swap(
    qapp: Any, clock: _Clock, trays: list[str]
) -> None:
    win = _swap_window()
    runner, _said = _runner(win)
    script = "\n".join(
        [
            "swap-disc 1 the damaged disc",
            "log --- Z2. the damaged disc's steps ---",
            "log on the damaged disc",
            "swap-disc 1 until-none the next disc",
            "log after the census swap",
        ]
    )

    def person(_now: float) -> None:
        # Nobody comes: the tray stays open and empty.
        win._media_watcher.last_status = drive_media.OPEN
        win._current_disc_id, win._current_num_tracks = "", 0

    _run_steps(runner, parse(script), clock, person)
    rows = runner._report.steps
    assert (
        rows[0].outcome is Outcome.FAIL
        and "no new disc within 1 minute" in rows[0].detail
    )
    assert [r.outcome for r in rows[1:3]] == [Outcome.BLOCKED, Outcome.BLOCKED]
    assert "the damaged disc was never put in" in rows[2].detail
    # The next swap is not held: it runs, and (a census, nobody came) ends it.
    assert rows[3].outcome is Outcome.INFO and "the census ended" in rows[3].detail
    assert rows[4].outcome is Outcome.PASS, (
        "outside a run-block nothing more is skipped"
    )


def _census_steps() -> list[Step]:
    """Three census runs as `run-block` expands them: every step shares line 9."""
    body = "\n".join(
        [
            "swap-disc 30 until-none the next disc to count",
            "log counting (label)",
        ]
    )
    out: list[Step] = []
    for n in (1, 2, 3):
        for step in parse(body.replace("(label)", f"census{n}")):
            out.append(
                dataclasses.replace(
                    step, line_no=9, source=f"[census{n}] {step.source}"
                )
            )
    out += parse("\n" * 11 + "log --- Z9. after the census ---")
    return out


def test_a_census_counts_each_new_disc_and_ends_on_a_disc_already_read(
    qapp: Any, clock: _Clock, trays: list[str]
) -> None:
    win = _swap_window(DAMAGED, 18)
    runner, _said = _runner(win)
    runner._swap_seen = [REFERENCE]  # put in earlier in the run, as in the Full run
    queue = [OTHER, REFERENCE]  # the person's discs, one per swap
    phase: dict[str, float] = {}

    def person(now: float) -> None:
        _wait_for_threads()
        started = phase.setdefault(f"swap{len(trays)}", now)
        if now - started < 30:
            win._media_watcher.last_status = drive_media.OPEN
            win._current_disc_id, win._current_num_tracks = "", 0
        elif queue and phase.get("given") != len(trays):
            phase["given"] = len(trays)
            win._media_watcher.last_status = drive_media.DISC
            win._current_disc_id, win._current_num_tracks = queue.pop(0), 12
            win._current_release_id = "release-1"

    _run_steps(runner, _census_steps(), clock, person)
    rows = runner._report.steps
    outcomes = [(r.outcome, r.declined_by_census) for r in rows]
    assert outcomes[0] == (Outcome.PASS, False) and OTHER in rows[0].detail
    assert outcomes[1] == (Outcome.PASS, False)
    assert rows[2].outcome is Outcome.INFO and "already read" in rows[2].detail
    # The third run never ran, and is declined by the person, not failed.
    assert outcomes[3:6] == [(Outcome.SKIPPED, True)] * 3
    assert rows[6].source.endswith("after the census ---")
    assert rows[6].outcome is Outcome.PASS
    assert runner._report.ok, [r.detail for r in rows if r.outcome is not Outcome.PASS]
    assert runner._swap_seen == [REFERENCE, DAMAGED, OTHER]


def test_a_census_disc_s_release_picker_is_closed_with_cancel(
    qapp: Any, clock: _Clock, trays: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from platterpus.uiscript import runner as runner_module

    picker = SimpleNamespace(rejected=False)
    picker.reject = lambda: setattr(picker, "rejected", True)
    shown: dict[str, Any] = {}
    monkeypatch.setattr(runner_module, "_release_picker", lambda: shown.get("picker"))
    win = _swap_window(DAMAGED, 18)
    runner, _said = _runner(win)
    start = clock.now

    def person(now: float) -> None:
        _wait_for_threads()
        if now - start < 30:
            win._media_watcher.last_status = drive_media.OPEN
            win._current_disc_id, win._current_num_tracks = "", 0
        else:
            win._media_watcher.last_status = drive_media.DISC
            win._current_disc_id, win._current_num_tracks = OTHER, 10
            if now - start > 60:
                shown["picker"] = picker

    _run_steps(runner, parse("swap-disc until-none the next disc"), clock, person)
    record = runner._report.steps[-1]
    assert record.outcome is Outcome.PASS and "closed with Cancel" in record.detail
    assert picker.rejected


def test_a_swap_refuses_while_a_rip_reads_and_with_no_words(qapp: Any) -> None:
    runner, _ = _runner(_swap_window())
    runner._window._rip_worker = object()
    runner._execute(parse("swap-disc the damaged disc")[0])
    assert runner._report.steps[-1].outcome is Outcome.FAIL
    runner._window._rip_worker = None
    runner._execute(parse("swap-disc 30")[0])
    assert runner._report.steps[-1].outcome is Outcome.ERROR


def test_skip_rest_if_failed_holds_the_section_and_not_the_run(qapp: Any) -> None:
    runner, _ = _runner(_swap_window())
    script = "\n".join(
        [
            "log --- T4. a section whose precondition fails ---",
            "abort",  # stands in for any failure below; replaced next
            "skip-rest-if-failed the installed ripper does not bound -O",
            "log a read that must not run",
            "log --- T5. the next section ---",
            "log runs",
        ]
    )
    steps = parse(script)
    runner._execute(steps[0])
    runner._record(steps[1], Outcome.FAIL, "a precondition failed")
    for step in steps[2:]:
        runner._execute(step)
    rows = runner._report.steps
    assert rows[3].outcome is Outcome.BLOCKED and "does not bound -O" in rows[3].detail
    assert [r.outcome for r in rows[4:]] == [Outcome.PASS, Outcome.PASS]
    assert not runner._report.ended_reason, "the run itself carries on"
    # With no failure in its section it holds nothing.
    runner2, _ = _runner(_swap_window())
    for step in parse("log --- T4. fine ---\nskip-rest-if-failed x\nlog runs"):
        runner2._execute(step)
    assert [r.outcome for r in runner2._report.steps] == [Outcome.PASS] * 3


def test_a_swap_counts_down_while_it_waits_and_stops_when_it_ends(
    qapp: Any, clock: _Clock, trays: list[str]
) -> None:
    """TASKS R263: the console shows a live countdown, not "it waits up to N
    minutes" once; it goes when the swap ends."""
    win = _swap_window()
    runner, _said = _runner(win)
    seen: list[str] = []
    start = clock.now

    def person(now: float) -> None:
        _wait_for_threads()
        seen.append(runner.swap_countdown_line())
        if now - start < 60:
            win._media_watcher.last_status = drive_media.OPEN
            win._current_disc_id, win._current_num_tracks = "", 0
        else:
            win._media_watcher.last_status = drive_media.DISC
            win._current_disc_id, win._current_num_tracks = DAMAGED, 18

    _run_steps(runner, parse("swap-disc 30 the damaged disc"), clock, person)
    assert seen[0].startswith("Waiting for the damaged disc: 29 min 55 s left"), seen[0]
    assert seen[1].startswith("Waiting for the damaged disc: 29 min 50 s left"), seen[1]
    assert "(until " in seen[0]
    assert runner.swap_countdown_line() == "", "the countdown outlived its swap"


# --- TASKS R277: `optional`, `back` and `decline-if-known` ------------------------
#
# The owner's word of 2026-12-05, "make the full acceptance run test for
# everything it can": the Full acceptance run asks for a disc MusicBrainz does not
# know after the census, which the person may skip, and its last step asks for the
# reference disc back. Skipping, or a disc MusicBrainz knows, DECLINES the part:
# never a failure.


def test_the_grammar_reads_optional_and_back_and_says_how_to_skip() -> None:
    optional, problem = parse_swap(["720", "optional", "an", "unknown", "disc"])
    assert optional is not None and not problem
    assert (optional.optional, optional.until_none, optional.back) == (
        True,
        False,
        False,
    )
    assert optional.may_end_without_disc
    said = optional.announcement()
    assert "To skip this part" in said and "declined, not failed" in said
    assert "To finish" not in said, "an optional part is skipped, not finished"
    back, _ = parse_swap(["back", "the", "reference", "disc"])
    assert back is not None and back.back and not back.may_end_without_disc
    assert back.minutes == DEFAULT_MINUTES
    assert "put back the reference disc" in back.announcement()
    assert "Only that disc ends the wait" in back.announcement()
    for bad in (["optional"], ["720", "back"]):
        request, problem = parse_swap(bad)
        assert request is None and problem, bad


def test_back_answers_before_the_tray_opens() -> None:
    from platterpus.uiscript.disc_swap import back_check

    assert back_check(False, "", OTHER)[0] == "in", "nothing was swapped"
    assert back_check(True, REFERENCE, REFERENCE)[0] == "in"
    assert back_check(True, "", OTHER)[0] == "unknown"
    assert back_check(True, REFERENCE, OTHER) == ("swap", "")


def test_back_waits_for_that_disc_alone_and_another_reopens_the_tray() -> None:
    watch = SwapWatch(OTHER, frozenset({REFERENCE, OTHER}), False, wanted=REFERENCE)
    watch.observe(_view(drive_media.OPEN, "", 0), 0.0)
    assert watch.observe(_view(drive_media.DISC, DAMAGED, 18), 10.0) == (
        Verdict.WRONG,
        DAMAGED,
    )
    watch.observe(_view(drive_media.OPEN, "", 0), 20.0)
    assert watch.observe(_view(drive_media.DISC, REFERENCE, 14), 30.0) == (
        Verdict.NEW,
        REFERENCE,
    )


def test_back_keeps_the_tray_shut_when_the_first_disc_is_in(
    qapp: Any, clock: _Clock, trays: list[str]
) -> None:
    runner, said = _runner(_swap_window(REFERENCE))
    runner._swap_started, runner._swap_first = True, REFERENCE
    _run_steps(runner, parse("swap-disc 720 back the reference disc"), clock)
    record = runner._report.steps[-1]
    assert record.outcome is Outcome.PASS and "tray stays shut" in record.detail
    assert trays == [] and said == []
    # A run that swapped nothing (the Drive tests bundle) asks for nothing either.
    runner2, _ = _runner(_swap_window(OTHER))
    _run_steps(runner2, parse("swap-disc 720 back the reference disc"), clock)
    assert runner2._report.steps[-1].outcome is Outcome.PASS and trays == []


def test_back_asks_for_the_first_disc_when_another_is_in(
    qapp: Any, clock: _Clock, trays: list[str]
) -> None:
    win = _swap_window(OTHER, 16)
    runner, said = _runner(win)
    runner._swap_started, runner._swap_first = True, REFERENCE
    start = clock.now

    def person(now: float) -> None:
        _wait_for_threads()
        if now - start < 30:
            win._media_watcher.last_status = drive_media.OPEN
            win._current_disc_id, win._current_num_tracks = "", 0
        else:
            win._media_watcher.last_status = drive_media.DISC
            win._current_disc_id, win._current_num_tracks = REFERENCE, 14

    _run_steps(runner, parse("swap-disc 720 back the reference disc"), clock, person)
    record = runner._report.steps[-1]
    assert record.outcome is Outcome.PASS and REFERENCE in record.detail
    assert trays == ["swap-disc"] and "put back the reference disc" in said[0]


def test_the_first_swap_records_the_disc_the_run_began_with(
    qapp: Any, clock: _Clock, trays: list[str]
) -> None:
    win = _swap_window(REFERENCE)
    runner, _said = _runner(win)
    start = clock.now

    def person(now: float) -> None:
        _wait_for_threads()
        early = now - start < 30
        win._media_watcher.last_status = drive_media.OPEN if early else drive_media.DISC
        win._current_disc_id = "" if early else DAMAGED
        win._current_num_tracks = 0 if early else 18

    _run_steps(runner, parse("swap-disc 720 the damaged disc"), clock, person)
    assert (runner._swap_started, runner._swap_first) == (True, REFERENCE)


def _unknown_part_steps() -> list[Step]:
    """Full's own Z10, as the run expands it, then Z9's heading."""
    from platterpus.uiscript import blocks
    from platterpus.uiscript.run_block import expand_run_blocks

    text, problem = blocks.block_text("unknownswap")
    assert text is not None, problem
    steps = expand_run_blocks(parse(text)).steps
    return [*steps, *parse("\n" * 99 + "log --- Z9. the last step ---")]


@pytest.mark.parametrize(
    "how", ["the reference disc put back", "the tray closed empty"]
)
def test_full_s_unknown_disc_part_is_declined_when_the_person_skips_it(
    qapp: Any, clock: _Clock, trays: list[str], how: str
) -> None:
    win = _swap_window(REFERENCE)
    runner, said = _runner(win)
    start = clock.now

    def person(now: float) -> None:
        _wait_for_threads()
        if now - start < 30:
            win._media_watcher.last_status = drive_media.OPEN
            win._current_disc_id, win._current_num_tracks = "", 0
        elif how == "the tray closed empty":
            win._media_watcher.last_status = drive_media.EMPTY
        else:
            win._media_watcher.last_status = drive_media.DISC
            win._current_disc_id, win._current_num_tracks = REFERENCE, 14

    _run_steps(runner, _unknown_part_steps(), clock, person)
    rows = runner._report.steps
    swap = next(r for r in rows if r.source.startswith("[unknown1] swap-disc"))
    assert swap.outcome is Outcome.INFO and swap.detail.startswith("skipped: ")
    after = rows[rows.index(swap) + 1 : -1]
    assert len(after) >= 30, "the floor: the whole part was there to decline"
    assert {(r.outcome, r.declined_by_census) for r in after} == {
        (Outcome.SKIPPED, True)
    }
    assert rows[-1].outcome is Outcome.PASS, "Z9 runs: the decline ends with the part"
    assert runner._report.ok, "a skipped part is declined, never failed"
    assert any("To skip this part" in line for line in said)


def test_full_s_unknown_disc_part_is_declined_on_a_disc_musicbrainz_knows(
    qapp: Any, clock: _Clock, trays: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    rescans: list[int] = []

    def rescan(self: ScriptRunner, step: Step) -> None:
        rescans.append(1)
        self._record(step, Outcome.PASS)

    monkeypatch.setattr(ScriptRunner, "_do_rescan", rescan)
    win = _swap_window(REFERENCE)
    runner, _said = _runner(win)
    start = clock.now

    def person(now: float) -> None:
        _wait_for_threads()
        if now - start < 30:
            win._media_watcher.last_status = drive_media.OPEN
            win._current_disc_id, win._current_num_tracks = "", 0
        else:  # a disc never read before, which MusicBrainz knows
            win._media_watcher.last_status = drive_media.DISC
            win._current_disc_id, win._current_num_tracks = OTHER, 11
            win._current_release_id = "4d5c3b2a-1f0e-4d9c-8b7a-6f5e4d3c2b1a"

    _run_steps(runner, _unknown_part_steps(), clock, person)
    rows = runner._report.steps
    decline = next(r for r in rows if "decline-if-known" in r.source)
    assert decline.outcome is Outcome.INFO and "MusicBrainz knows" in decline.detail
    after = rows[rows.index(decline) + 1 : -1]
    assert len(after) >= 30 and rescans == [1], "E's own rescan never ran"
    assert {(r.outcome, r.declined_by_census) for r in after} == {
        (Outcome.SKIPPED, True)
    }
    assert runner._report.ok, "a known disc declines the part, never fails it"


def test_decline_if_known_lets_the_part_run_on_a_disc_musicbrainz_does_not_know(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from platterpus.uiscript import runner as runner_module

    offer = SimpleNamespace(rejected=False)
    offer.reject = lambda: setattr(offer, "rejected", True)
    monkeypatch.setattr(runner_module, "_unknown_album_dialog", lambda: offer)
    runner, _ = _runner(_swap_window(OTHER, 16))
    for step in parse("decline-if-known x\nlog runs"):
        runner._execute(step)
    rows = runner._report.steps
    assert rows[0].outcome is Outcome.PASS and "does not know" in rows[0].detail
    assert offer.rejected, "the offer is closed; the part's own rescan asks again"
    assert rows[1].outcome is Outcome.PASS


def test_decline_if_known_outside_a_run_block_declines_the_rest_of_its_section(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from platterpus.uiscript import runner as runner_module

    picker = SimpleNamespace(rejected=False, _releases=[1, 2])
    picker.reject = lambda: setattr(picker, "rejected", True)
    monkeypatch.setattr(runner_module, "_release_picker", lambda: picker)
    runner, _ = _runner(_swap_window(OTHER, 11))
    script = "\n".join(
        ["log --- A. a part ---", "decline-if-known", "log declined", "log too"]
        + ["log --- B. the next ---", "log runs"]
    )
    for step in parse(script):
        runner._execute(step)
    rows = runner._report.steps
    assert rows[1].outcome is Outcome.INFO and "2 release(s)" in rows[1].detail
    assert picker.rejected
    assert [(r.outcome, r.declined_by_census) for r in rows[2:4]] == [
        (Outcome.SKIPPED, True)
    ] * 2
    assert [r.outcome for r in rows[4:]] == [Outcome.PASS, Outcome.PASS]


# --- `again` (the fork's A, round 45; our lap 2 S26) --------------------------


def test_again_parses_and_names_the_disc_to_put_in_again() -> None:
    request, problem = parse_swap(["720", "again", "the", "last", "census", "disc"])
    assert request is not None, problem
    assert request.again and not request.back and not request.may_end_without_disc
    said = request.announcement()
    assert said.startswith("NOW: put in again the last census disc")
    assert "Only that disc ends the wait" in said


def test_again_answers_before_the_tray_opens() -> None:
    from platterpus.uiscript.disc_swap import again_check

    assert again_check("", REFERENCE)[0] == "none", "no census disc: nothing to do"
    assert again_check(OTHER, OTHER)[0] == "in"
    assert again_check(OTHER, REFERENCE) == ("swap", "")


def test_a_census_remembers_its_last_disc_and_again_asks_for_it(
    qapp: Any, clock: _Clock, trays: list[str]
) -> None:
    """The census counts OTHER, ends on the reference disc; `again` asks for OTHER
    by name, waits for that disc alone, and a third disc reopens the tray."""
    win = _swap_window(DAMAGED, 18)
    runner, said = _runner(win)
    runner._swap_seen = [REFERENCE]
    queue = [OTHER, REFERENCE]
    phase: dict[str, float] = {}

    def person(now: float) -> None:
        _wait_for_threads()
        started = phase.setdefault(f"swap{len(trays)}", now)
        if now - started < 30:
            win._media_watcher.last_status = drive_media.OPEN
            win._current_disc_id, win._current_num_tracks = "", 0
        elif queue and phase.get("given") != len(trays):
            phase["given"] = len(trays)
            win._media_watcher.last_status = drive_media.DISC
            win._current_disc_id, win._current_num_tracks = queue.pop(0), 12
            win._current_release_id = "release-1"

    _run_steps(runner, _census_steps(), clock, person)
    assert runner._swap_census_last == OTHER, "the census's last NEW disc"
    # Now `again`, with the reference disc in: the tray opens for OTHER.
    queue[:] = [DAMAGED, OTHER]  # the wrong disc first, then the one asked for
    before = len(trays)
    _run_steps(
        runner, parse("swap-disc 720 again the last disc of the census"), clock, person
    )
    record = runner._report.steps[-1]
    assert record.outcome is Outcome.PASS and OTHER in record.detail, record.detail
    assert len(trays) - before == 2, "the wrong disc reopened the tray once"
    assert any("put in again the last disc of the census" in s for s in said)


def test_again_with_no_census_disc_declines_the_rest_of_the_section(
    qapp: Any, clock: _Clock, trays: list[str]
) -> None:
    runner, said = _runner(_swap_window(REFERENCE))
    _run_steps(runner, parse("swap-disc 720 again the last census disc"), clock)
    record = runner._report.steps[-1]
    assert record.outcome is Outcome.INFO and "declined" in record.detail
    assert runner._section_declined.startswith("declined:")
    assert trays == [] and said == []
    # With that disc in already, the tray stays shut and it passes.
    runner2, _ = _runner(_swap_window(OTHER))
    runner2._swap_census_last = OTHER
    _run_steps(runner2, parse("swap-disc 720 again the last census disc"), clock)
    assert runner2._report.steps[-1].outcome is Outcome.PASS and trays == []
