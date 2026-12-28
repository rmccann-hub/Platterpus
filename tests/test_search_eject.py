"""TASKS R507: the drive's button pressed under ``cyanrip -f``, and the speed line.

The fork's round 48 lap 7 S23 asks two things of a drive that no fixture can show:
that a search whose disc goes ends in exit 74 (HW-36), and that a rip with ``-S``
says what came of asking for the drive's best speed again (HW-35). The first needs a
person's hand, so what is held here is everything around it: nobody is called over
for a build that has nothing to show, no search runs for an empty room, the words to
press wait until cyanrip is reading, and only what the output settles by itself fails.
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus.drive_tray import TrayCycle
from platterpus.uiscript import locked_eject, probe_grading, search_eject
from platterpus.uiscript import runner as runner_mod
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.runner import ScriptRunner
from platterpus.uiscript.script import parse

#: The fork's two lines for a disc that went, as `cyanrip@aae8b160` prints them.
_NO_DISC = (
    "Drive answered a read with no disc present (sense key 2h, ASC 3Ah, ASCQ 02h, "
    "tray open), stopping!"
)
_CHANGED = "Drive media changed, stopping!"
_READS = "Opening drive...\nLoading data for track 1...\n"
_FOUND = (
    _READS + "Offset of +667 found in track 1, trying to confirm with another track\n"
    "Drive offset of +667 found (confidence: 14)!\n"
)
_BANNER = "cyanrip 0.9.4-rc3+platterpus.{n} (platterpus-fork-g{sha})"


# --- The words ----------------------------------------------------------------


@pytest.mark.parametrize("line", [_NO_DISC, _CHANGED])
def test_a_search_that_ends_as_it_should_is_said_with_the_forks_line(line: str) -> None:
    stands, words = search_eject.search_verdict(
        exit_code=74, output=f"{_READS}\n{line}\n", tray_open=True
    )
    assert stands is True
    assert line in words and "exit 74, as it should" in words
    assert "the tray was found open" in words
    assert "not measured" not in words


@pytest.mark.parametrize("code", [0, 1, None])
def test_the_disc_gone_and_any_other_ending_fails(code: int | None) -> None:
    stands, words = search_eject.search_verdict(
        exit_code=code, output=f"{_READS}\n{_NO_DISC}\n", tray_open=True
    )
    assert stands is False
    assert "not 74" in words
    # An exit nobody saw is never written as a number.
    assert ("no exit code" in words) is (code is None)


@pytest.mark.parametrize(("tray_open", "stands"), [(True, False), (False, True)])
def test_a_search_killed_fails_only_over_an_open_tray(
    tray_open: bool, stands: bool
) -> None:
    """Killed with the disc still in is a slow drive; killed over an open tray is the
    fault `.42` was built to end: reading on with no disc."""
    may_stand, words = search_eject.search_verdict(
        exit_code=None, output=_READS, tray_open=tray_open
    )
    assert may_stand is stands
    assert "stopped at its limit" in words


@pytest.mark.parametrize(
    ("code", "output", "says"),
    [
        (0, _FOUND, "found +667, so its disc did not go"),
        (
            1,
            "No track has an AccurateRip entry, so the offset cannot be found.\n",
            "No track has an AccurateRip entry",
        ),
        # A 74 that no line explains is an I/O error of another kind.
        (74, _READS, "ended in exit 74, and not on a disc that went"),
        (66, "", "ended in exit 66"),
    ],
)
def test_a_search_whose_disc_stayed_is_not_measured(
    code: int, output: str, says: str
) -> None:
    stands, words = search_eject.search_verdict(
        exit_code=code, output=output, tray_open=False
    )
    assert stands is True
    assert words.startswith("not measured: ") and says in words


@given(
    code=st.none() | st.integers(-10, 300), output=st.text(), tray_open=st.booleans()
)
def test_the_verdict_never_raises(
    code: int | None, output: str, tray_open: bool
) -> None:
    stands, words = search_eject.search_verdict(
        exit_code=code, output=output, tray_open=tray_open
    )
    assert isinstance(stands, bool) and words


@pytest.mark.parametrize(
    ("build", "asked"), [(None, False), (0, False), (41, False), (42, True), (43, True)]
)
def test_only_a_build_that_ends_such_a_search_is_asked(
    build: int | None, asked: bool
) -> None:
    problem = search_eject.build_problem(build)
    assert (problem == "") is asked
    if not asked:
        assert problem.startswith("not measured: ")


def test_the_words_to_press_wait_for_a_track_to_be_read() -> None:
    assert not search_eject.reading([])
    assert not search_eject.reading(["Checking /dev/sr0 for cdrom...\n"])
    assert not search_eject.reading(["Opening drive...\n"])
    assert search_eject.reading(["Opening drive...\n", "Loading data for track 1...\n"])


def test_what_became_of_the_tray_is_said() -> None:
    assert search_eject.tray_words(None) == ""
    assert "disc back after 9.5s" in search_eject.tray_words(
        TrayCycle(True, True, 9.5, "")
    )
    stuck = search_eject.tray_words(TrayCycle(True, False, None, "eject said no"))
    assert "eject said no" in stuck and "was closed" not in stuck


# --- `Speed at exit:` ----------------------------------------------------------

_SPEED_ARGV = ["cyanrip", "-N", "-S", "4", "-l", "3"]


@pytest.mark.parametrize(
    ("argv", "output", "build", "says"),
    [
        (_SPEED_ARGV, "Speed at exit:  best asked for\n", 42, "best asked for"),
        # The line itself is read whatever the number says.
        (_SPEED_ARGV, "Speed at exit:  best asked for\n", None, "best asked for"),
        (_SPEED_ARGV, "", 41, "not measured: the installed ripper is .41"),
        (_SPEED_ARGV, "", None, "not measured: the installed ripper is a build"),
        (_SPEED_ARGV, "", 42, "this drive refused it"),
        (["cyanrip", "-N"], "Speed at exit:  x\n", 42, "sent no -S"),
        ([], "", 42, "sent no -S"),
    ],
)
def test_the_speed_line_is_said_or_why_not(
    argv: list[str], output: str, build: int | None, says: str
) -> None:
    assert says in probe_grading.speed_at_exit_words(argv, output, build)


@given(output=st.text())
def test_the_speed_words_never_raise(output: str) -> None:
    assert probe_grading.speed_at_exit_words(_SPEED_ARGV, output, 42)


# --- The steps, in a real runner -------------------------------------------------


def _runner(
    monkeypatch: pytest.MonkeyPatch, *, build: int | None = 42
) -> tuple[ScriptRunner, list[Any], list[str]]:
    from test_uiscript_rip_verbs import _window

    runner = ScriptRunner(_window())
    records: list[Any] = []
    said: list[str] = []
    runner.step_recorded.connect(records.append)
    runner.announced.connect(said.append)
    runner._ripper_build_number = build
    monkeypatch.setattr(
        "platterpus.uiscript.offset_grading.selected_device", lambda _w: "/dev/sr0"
    )
    monkeypatch.setattr(runner_mod, "selected_device", lambda _w: "/dev/sr0")
    return runner, records, said


def _drive(runner: ScriptRunner, until: Any, seconds: float = 10.0) -> None:
    """Tick as the runner's timer would, until ``until()``."""
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        if until():
            return
        if runner._pending_cyanrip is not None or runner._deadline is not None:
            runner._tick()
        time.sleep(0.01)
    raise AssertionError("the step did not get there in time")


class _Search:
    """Stands in for `run_capture`: says each line, then waits to be let go."""

    def __init__(self, code: int, *lines: str) -> None:
        self.code = code
        self.lines = lines
        self.calls: list[list[str]] = []
        self.go = False
        self.ended = False

    def __call__(
        self, _tool: str, _binary: str, args: list[str], **kwargs: Any
    ) -> tuple[int, str]:
        self.calls.append(list(args))
        on_line = kwargs["on_line"]
        on_line("Opening drive...\n")
        while not self.go:
            time.sleep(0.01)
        for line in self.lines:
            on_line(line + "\n")
        while not self.ended:
            time.sleep(0.01)
        return self.code, "\n".join(("Opening drive...", *self.lines)) + "\n"


def test_an_older_build_calls_nobody_over(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, records, said = _runner(monkeypatch, build=41)
    runner._execute(parse("ready-to-press 180")[0])
    assert records[-1].outcome is Outcome.INFO
    assert "the installed ripper is .41" in records[-1].detail
    assert runner.hand_prompt_line() == "" and said == []
    # And so no search runs, and there is none to read.
    for line in ("press-eject-in-search", "record-search-stopped"):
        runner._execute(parse(line)[0])
        assert records[-1].outcome is Outcome.INFO
        assert records[-1].detail.startswith("not measured: ")
        assert runner._pending_cyanrip is None and runner._deadline is None


def test_nobody_there_runs_no_search(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, records, _said = _runner(monkeypatch)
    monkeypatch.setattr(locked_eject, "press_seconds", lambda _args: (0, ""))
    runner._execute(parse("ready-to-press 180")[0])
    _drive(runner, lambda: records)
    assert records[-1].detail == "nobody said they were at the drive within 0 s"
    assert runner.hand_prompt_line() == ""
    runner._execute(parse("press-eject-in-search")[0])
    assert "nobody is at the drive" in records[-1].detail
    assert runner._pending_cyanrip is None


def test_a_time_box_out_of_range_is_refused(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, records, _said = _runner(monkeypatch)
    runner._execute(parse("ready-to-press 5")[0])
    assert records[-1].outcome is Outcome.ERROR
    assert runner._deadline is None


def test_the_whole_step_from_coming_over_to_the_disc_back(
    qapp: object, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """Ready, the search, the words at the right moment, the press, and the tray."""
    runner, records, said = _runner(monkeypatch)
    search = _Search(74, "Loading data for track 1...", _NO_DISC)
    monkeypatch.setattr("platterpus.adapters.rip_backend.run_capture", search)
    monkeypatch.setattr(runner_mod, "_ripper_workdir", lambda _w: (tmp_path, ""))
    closed: list[str] = []

    def close(device: str) -> TrayCycle:
        closed.append(device)
        return TrayCycle(True, True, 12.0, "")

    monkeypatch.setattr("platterpus.drive_media.probe_disc_status", lambda _d: "open")
    monkeypatch.setattr("platterpus.drive_tray.close_and_wait", close)

    runner._execute(parse("ready-to-press 180")[0])
    assert runner.hand_prompt_line() == search_eject.READY_PROMPT
    assert runner.hand_button_text() == search_eject.READY_BUTTON
    notice = runner.current_notice()
    assert notice is not None and notice.title == search_eject.READY_TITLE
    runner.answer_hand_prompt()
    _drive(runner, lambda: records)
    assert records[-1].detail == "you said you are at the drive"

    runner._execute(parse("press-eject-in-search")[0])
    assert runner._pending_cyanrip is not None
    _drive(runner, lambda: runner._pending_cyanrip.heard)
    # Opened, not reading yet: a press now would measure the opening.
    assert runner.hand_prompt_line() == ""
    search.go = True
    _drive(runner, lambda: runner.hand_prompt_line())
    assert runner.hand_prompt_line() == search_eject.PRESS_PROMPT
    assert runner.hand_button_text() == "", "nothing to click: the search says it"
    notice = runner.current_notice()
    assert notice is not None
    assert notice.title == "Your turn: press the drive's eject button once"
    search.ended = True
    _drive(runner, lambda: len(records) == 2)
    assert runner.hand_prompt_line() == "", "the words go when the search ends"
    assert search.calls == [["-N", "-d", "/dev/sr0", "-f"]]
    assert "exit: 74" in records[-1].detail and _NO_DISC in records[-1].detail

    runner._execute(parse("record-search-stopped")[0])
    _drive(runner, lambda: len(records) == 3)
    assert records[-1].outcome is Outcome.INFO
    assert "as it should when the disc goes" in records[-1].detail
    assert "disc back after 12.0s" in records[-1].detail
    assert closed == ["/dev/sr0"]
    # One search is read once: a second record has nothing to read.
    runner._execute(parse("record-search-stopped")[0])
    assert records[-1].detail == "not measured: no search ran to read"
    assert [text for text in said if search_eject.WAIT_WORDS in text]


def test_a_search_that_breaks_the_forks_promise_fails(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, records, _said = _runner(monkeypatch)
    monkeypatch.setattr(search_eject, "TRAY_LOOK_S", 1)
    monkeypatch.setattr("platterpus.drive_media.probe_disc_status", lambda _d: "empty")
    runner._search_ran = True
    runner._last_cyanrip_exit, runner._last_cyanrip_output = 1, _NO_DISC
    runner._execute(parse("record-search-stopped")[0])
    _drive(runner, lambda: records)
    assert records[-1].outcome is Outcome.FAIL
    assert "exit 1, not 74" in records[-1].detail


def test_a_new_run_forgets_who_was_at_the_drive(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, _records, _said = _runner(monkeypatch)
    runner._at_drive = runner._search_ran = True
    runner._hand_prompt = search_eject.READY_PROMPT
    runner.start(parse("log nothing"))
    runner.stop("the test is over")
    assert not runner._at_drive and not runner._search_ran
    assert runner.hand_prompt_line() == ""


def test_the_builds_number_is_latched_with_its_tag(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, _records, _said = _runner(monkeypatch, build=None)
    runner._latch_ripper_identity(_BANNER.format(n=41, sha="178ed48"))
    assert runner._ripper_build_number == 41
    runner._latch_ripper_identity("no banner in this output")
    assert runner._ripper_build_number == 41, "never forgotten"
    runner._latch_ripper_identity(_BANNER.format(n=42, sha="7ba72e8"))
    assert runner._ripper_build_number == 42
    # A build with no number of the fork's is a new build all the same.
    runner._latch_ripper_identity("cyanrip 0.9.4-rc3 (platterpus-fork-g7ba72e8)")
    assert runner._ripper_build_number is None


def test_the_speed_step_records_what_the_last_rip_said(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, records, _said = _runner(monkeypatch)
    runner._last_cyanrip_argv = _SPEED_ARGV
    runner._last_cyanrip_output = "Speed at exit:  best asked for\n"
    runner._execute(parse("record-speed-at-exit")[0])
    assert records[-1].outcome is Outcome.INFO
    assert "best asked for" in records[-1].detail
