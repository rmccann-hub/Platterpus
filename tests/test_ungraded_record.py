"""TASKS R363: UNGRADED.txt, what went wrong during a run that no step graded.

The Full acceptance run of 2026-12-14 (evidence ``f83d4637``) held two SATA
link resets (``ata2: hard resetting link`` at 08:07:36Z and 08:26:03Z) only in
its ``kernel*.txt`` captures, during ``cyanrip`` script steps that no rip report
covers; the notice window taking the keyboard only as INFO lines in the app
log; and the app log's warnings graded by nothing. These tests hold the record
that names them: each reset placed against the step running then and its
section, the app log's problems grouped, the script's own step lines left out
(they ARE the grades), "not determined" never written as "none", every list
bounded with a counted elision, and a builder that never raises.

The inputs below are shaped like the real ones: the kernel lines are the run's
own (``session/run/kernelfullrun.txt``), the step sources and times its report's.
"""

from __future__ import annotations

from dataclasses import dataclass

from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus import ungraded_record
from platterpus.kernel_log import KernelLine
from platterpus.ungraded_record import (
    FRONT_MARK,
    parse_app_line,
    parse_kernel_capture,
    render,
    worth_keeping,
)


@dataclass
class _Step:
    line_no: int
    source: str
    ended_at: str


#: The run's own steps around the two resets (report.json, L2589 to L2654).
_STEPS: list[_Step] = [
    _Step(
        2589, "log --- Y1. Drive speed C: no speed set ---", "2026-12-15T08:05:14+00:00"
    ),
    _Step(2594, "cyanrip -N -l 3 -D dsnospeed1", "2026-12-15T08:07:09+00:00"),
    _Step(2598, "cyanrip -N -l 3 -D dsnospeed2", "2026-12-15T08:09:02+00:00"),
    _Step(2616, "log --- Y2. Drive speed D: speed 4 ---", "2026-12-15T08:13:46+00:00"),
    _Step(2625, "cyanrip -N -S 4 -l 3 -D dsspeedfour3", "2026-12-15T08:19:22+00:00"),
    _Step(2643, "log --- Y3. Drive speed E: speed 24 ---", "2026-12-15T08:23:44+00:00"),
    _Step(
        2645, "cyanrip -N -S 24 -l 3 -D dsspeedtwentyfour1", "2026-12-15T08:25:36+00:00"
    ),
    _Step(
        2649, "cyanrip -N -S 24 -l 3 -D dsspeedtwentyfour2", "2026-12-15T08:27:29+00:00"
    ),
]

#: A capture as `record-kernel-log` writes it (the run's kernelfullrun.txt, cut).
_CAPTURE = """# /usr/bin/journalctl -k -o json --no-pager --since=@1797288832
# exit: 0
# problem: none
2026-12-15T08:07:36+00:00 ata2.00: exception Emask 0x10 SAct 0x0 SErr 0x0 action 0x6 frozen
2026-12-15T08:07:36+00:00 ata2.00: irq_stat 0x09000000, interface fatal error
2026-12-15T08:07:36+00:00 ata2.00: cmd a0/01:00:00:60:a5/00:00:00:00:00/a0 tag 19 dma 42336 in
         Volume set (in), Read cd be 04 00 00 7b 08 00 00 10 12 00 00res 50/00 Emask 0x10 (ATA bus error)
2026-12-15T08:07:36+00:00 ata2.00: status: { DRDY }
2026-12-15T08:07:36+00:00 ata2: hard resetting link
2026-12-15T08:07:37+00:00 ata2: SATA link up 1.5 Gbps (SStatus 113 SControl 300)
2026-12-15T08:07:37+00:00 ata2.00: configured for UDMA/100
2026-12-15T08:26:03+00:00 ata2.00: exception Emask 0x10 SAct 0x0 SErr 0x0 action 0x6 frozen
2026-12-15T08:26:03+00:00 ata2: hard resetting link
2026-12-15T08:26:03+00:00 ata2: SATA link up 1.5 Gbps (SStatus 113 SControl 300)
"""

_START = "2026-12-14T22:53:52+00:00"
_UNTIL = "2026-12-16T02:21:10+00:00"


def _render(**changes: object) -> str:
    kernel, _problem = parse_kernel_capture(_CAPTURE)
    args: dict[str, object] = {
        "started_at": _START,
        "until": _UNTIL,
        "ended_reason": "",
        "steps": _STEPS,
        "app_log": [],
        "app_log_note": "log.txt (1 file(s) from the run)",
        "kernel": kernel,
        "kernel_note": "1 capture(s) of record-kernel-log",
        "rips_without_log": [],
    }
    args.update(changes)
    return render(**args)  # type: ignore[arg-type]  # a test's keyword dict


# --- the kernel: each reset against the step running then -----------------------


def test_each_reset_is_placed_against_the_step_and_section_running_then() -> None:
    """The regression: the two resets of 2026-12-14 were in no graded record."""
    text = _render()
    assert "2 incident(s)" in text, text
    first = text.index("2026-12-15T08:07:36Z")
    second = text.index("2026-12-15T08:26:03Z")
    block_one, block_two = text[first:second], text[second:]
    assert "a link RESET" in block_one and "L2598" in block_one, block_one
    assert "Y1. Drive speed C: no speed set" in block_one, block_one
    assert "SATA link up 1.5 Gbps" in block_one, "the recovery's speed is the lead"
    assert "L2649" in block_two and "Y3. Drive speed E: speed 24" in block_two


def _part(text: str, heading: str, following: str) -> str:
    """One numbered part of the record: from its heading to the next one's."""
    return text.split(heading, 1)[1].split(following, 1)[0]


def test_a_reset_repeated_by_a_later_capture_is_counted_once() -> None:
    """Every capture reads from the run's start, so each repeats the last's
    lines. Read twice, the incidents AND their lines must count as once: the
    incidents alone would agree either way, since a repeat joins its own."""
    kernel, _ = parse_kernel_capture(_CAPTURE)
    once = _part(_render(), "2. THE KERNEL", "3. THE APP LOG")
    twice = _part(_render(kernel=kernel + kernel), "2. THE KERNEL", "3. THE APP LOG")
    assert "2 incident(s), 6 link-error line(s)" in once, once
    assert twice == once, twice


def test_a_capture_continues_a_wrapped_line_and_reads_its_problem() -> None:
    lines, problem = parse_kernel_capture(_CAPTURE)
    assert problem == ""
    assert "(ATA bus error)" in lines[2].message, lines[2]
    none, said = parse_kernel_capture("# problem: journalctl is not installed\n")
    assert none == [] and said == "journalctl is not installed"


def test_an_unread_kernel_is_not_determined_and_a_quiet_one_is_none() -> None:
    """Read inside the part itself: the record's opening sentence says "not
    determined" too, so a check over the whole head would pass on it alone."""
    unread = _part(_render(kernel=None), "2. THE KERNEL", "3. THE APP LOG")
    assert "not determined" in unread and "none" not in unread, unread
    quiet = [KernelLine("2026-12-15T08:07:37+00:00", "ata2: SATA link up 1.5 Gbps")]
    part = _part(_render(kernel=quiet), "2. THE KERNEL", "3. THE APP LOG")
    assert "none: 1 kernel line(s)" in part, part


def test_a_reset_outside_the_runs_window_is_not_this_runs() -> None:
    before = [KernelLine("2026-12-14T20:00:00+00:00", "ata2: hard resetting link")]
    assert "none: 0 kernel line(s)" in _render(kernel=before)


# --- the app log: problems grouped, the grades left out -------------------------

_APP_LOG = [
    "2026-12-14 20:25:44,100-0500 WARNING platterpus.workers.rip_worker: securing "
    "pass: computed 71580s remaining for the current read",
    "2026-12-14 20:32:03,023-0500 WARNING platterpus.workers.rip_worker: securing "
    "pass: computed 71520s remaining for the current read",
    "2026-12-15 03:58:35,000-0500 ERROR platterpus.diagnostics: cyanrip timed out "
    "after 30s and was killed",
    "2026-12-15 03:58:36,000-0500 WARNING platterpus.uiscript.runner: ui script "
    "L3428 fail: the rip was still running",
    "2026-12-15 04:08:15,000-0500 INFO platterpus.ui.dialogs.quiet_presentation: "
    f"{FRONT_MARK}activated RunNoticeWindow 'Your turn'",
    "2026-12-15 04:51:25,000-0500 INFO platterpus.ui.dialogs.quiet_presentation: "
    f"{FRONT_MARK}activated RunNoticeWindow 'Your turn'",
    # Before the run began: not this run's.
    "2026-12-13 11:14:26,887-0500 WARNING platterpus.x: an older run's warning",
]


def test_the_app_logs_problems_are_grouped_and_the_grades_left_out() -> None:
    text = _render(app_log=_APP_LOG)
    part = text.split("3. THE APP LOG")[1].split("4. WINDOWS")[0]
    assert "ERROR    platterpus.diagnostics  1 line(s)" in part, part
    assert "platterpus.workers.rip_worker  2 line(s)" in part, part
    assert "first 2026-12-15T01:25:44Z, last 2026-12-15T01:32:03Z" in part, part
    assert part.index("   ERROR    ") < part.index("   WARNING  "), "most severe first"
    assert "ui script L3428" not in part, "a step's own line is a grade"
    assert "1 of the script's own step lines" in part, part
    assert "an older run's warning" not in part


def test_each_app_log_group_names_the_step_running_at_its_first_line() -> None:
    """REGRESSION GUARD (R365): the run of 2026-12-14's ERROR, *cyanrip timed out
    after 30s and was killed*, read as a fault; the step it fell in (a rip whose
    kill was the test) was found only by reading the app log by hand. Each group
    now names the step running at its first line, as the kernel's resets do."""
    steps = [
        *_STEPS,
        _Step(2783, "log the next one's kill is the test", "2026-12-15T08:58:05+00:00"),
        _Step(2785, "cyanrip -N -l 5 -D dckilled", "2026-12-15T08:58:36+00:00"),
    ]
    killed = (
        "2026-12-15 03:58:35,917-0500 ERROR platterpus.diagnostics: "
        "platterpus-diagnostic [error] deps.command_failed: cyanrip timed out "
        "after 30s and was killed — it never reported an exit status"
    )
    late = "2026-12-15 04:10:00,000-0500 WARNING platterpus.x: after every step"
    part = _render(steps=steps, app_log=[killed, late]).split("3. THE APP LOG")[1]
    part = part.split("4. WINDOWS")[0]
    assert (
        "first during L2785 `cyanrip -N -l 5 -D dckilled`, which ended "
        "2026-12-15T08:58:36Z" in part
    ), part
    assert "first after the run's last recorded step ended (2026-12-15T08:58:36Z)" in (
        part
    ), part
    no_times = _render(steps=[], app_log=[killed]).split("3. THE APP LOG")[1]
    assert "the step running then is not determined (no step times)" in no_times


def test_each_app_log_group_names_the_section_its_first_line_fell_in() -> None:
    """REGRESSION GUARD (R363, read on the Full acceptance run of 2026-12-18):
    that run's planned kill, *cyanrip timed out after 30s and was killed*, was
    placed at L2595 (`cyanrip … -D dckilled`), and only the section's own title
    said the kill was meant (*X4. Read-speed cap F: a rip of track 5 killed 30 s
    in, then the cap*). Part 2 named a reset's section; part 3 named none. The
    steps and the line are that run's own (report.json L2592 to L2596)."""
    steps = [
        *_STEPS,
        _Step(
            2592,
            "log --- X4. Read-speed cap F: a rip of track 5 killed 30 s in, "
            "then the cap ---",
            "2026-12-19T04:23:23+00:00",
        ),
        _Step(2594, "cyanrip-timeout 30 planned", "2026-12-19T04:23:23+00:00"),
        _Step(2595, "cyanrip -N -l 5 -D dckilled", "2026-12-19T04:23:53+00:00"),
        _Step(2596, "cyanrip-timeout 900", "2026-12-19T04:23:53+00:00"),
    ]
    killed = (
        "2026-12-18 23:23:53,412-0500 ERROR platterpus.diagnostics: "
        "platterpus-diagnostic [error] deps.command_failed: cyanrip timed out "
        "after 30s and was killed — it never reported an exit status"
    )
    text = _render(steps=steps, app_log=[killed], until="2026-12-19T05:47:28+00:00")
    part = _part(text, "3. THE APP LOG", "4. WINDOWS")
    at = part.index("first during L2595")
    assert (
        "in section 'X4. Read-speed cap F: a rip of track 5 killed 30 s in, then "
        "the cap'" in part[at:]
    ), part
    # Before any heading, no section is claimed: the line is left out, not guessed.
    bare = _part(
        _render(steps=[steps[-2]], app_log=[killed], until="2026-12-19T05:47:28Z"),
        "3. THE APP LOG",
        "4. WINDOWS",
    )
    assert "first during L2595" in bare and "in section" not in bare, bare


def test_a_repeated_blocks_heading_is_a_section_too() -> None:
    """TASKS R438: a step of a repeated block carries its run's label, and its
    heading was read as no heading, so a problem in the disc loop was placed in
    the section before it."""
    steps = [
        *_STEPS,
        _Step(860, "[disc2] log --- N6. A rescue ---", "2026-12-15T08:58:05+00:00"),
        _Step(860, "[disc2] rip", "2026-12-15T08:58:36+00:00"),
    ]
    late = "2026-12-15 03:58:30,000-0500 WARNING platterpus.x: in the loop"
    part = _render(steps=steps, app_log=[late]).split("3. THE APP LOG")[1]
    assert "in section 'N6. A rescue'" in part.split("4. WINDOWS")[0], part


def test_the_windows_that_came_forward_are_counted_by_window_and_kind() -> None:
    part = _render(app_log=_APP_LOG).split("4. WINDOWS")[1]
    assert "2 event(s): 2 activated" in part, part
    assert "RunNoticeWindow: 'Your turn'  2 time(s)" in part, part


def test_an_unread_app_log_is_not_determined_never_none() -> None:
    text = _render(app_log=None, app_log_note="not read: no app log at /x")
    for part in ("3. THE APP LOG", "4. WINDOWS"):
        section = text.split(part)[1].split("\n\n")[0]
        assert "not determined" in section and "none" not in section, section


def test_a_long_list_keeps_its_head_and_tail_and_counts_the_rest() -> None:
    many = [
        f"2026-12-15 0{n % 10}:00:00,000-0500 WARNING platterpus.m{n}: problem {n}"
        for n in range(60)
    ]
    part = _render(app_log=many).split("3. THE APP LOG")[1].split("4. WINDOWS")[0]
    hidden = 60 - ungraded_record.LIST_HEAD - ungraded_record.LIST_TAIL
    assert f"[{hidden} more group(s) not shown here]" in part, part
    assert "platterpus.m0 " in part and "platterpus.m59 " in part, part


# --- the ending, and the rips without a log -------------------------------------


def test_the_ending_and_the_rips_are_said_or_not_determined() -> None:
    early = _render(ended_reason="`wait-for-rip 57600 overnight` (L3428) ran out")
    assert "ENDED EARLY: `wait-for-rip 57600 overnight` (L3428)" in early
    assert "it reached its last step" in _render()
    ended = _part(_render(ended_reason=None), "1. HOW THE RUN ENDED", "2. THE KERNEL")
    assert "not determined" in ended, ended
    named = _render(rips_without_log=["L1020: app rip(s) of 'x': no folder"])
    assert "L1020: app rip(s) of 'x'" in named.split("5. RIPS")[1]
    assert "not determined" in _render(rips_without_log=None).split("5. RIPS")[1]


def test_the_reader_keeps_only_problems_and_window_lines() -> None:
    assert worth_keeping(_APP_LOG[0]) and worth_keeping(_APP_LOG[4])
    assert not worth_keeping("2026-12-15 03:58:35,000-0500 INFO platterpus.x: fine")
    line = parse_app_line(_APP_LOG[2])
    assert line is not None and line.at is not None and line.level == "ERROR"
    assert line.at.isoformat() == "2026-12-15T08:58:35+00:00"
    unplaced = parse_app_line("2026-11-01 10:00:00,000 WARNING platterpus.x: no offset")
    assert unplaced is not None and unplaced.at is None


# --- never raises ---------------------------------------------------------------


@settings(max_examples=150, deadline=None)
@given(
    app=st.one_of(st.none(), st.lists(st.text(max_size=120), max_size=12)),
    kernel=st.one_of(
        st.none(),
        st.lists(st.builds(KernelLine, st.text(max_size=30), st.text(max_size=80))),
    ),
    started=st.text(max_size=30),
    until=st.text(max_size=30),
    ended=st.one_of(st.none(), st.text(max_size=60)),
    rips=st.one_of(st.none(), st.lists(st.text(max_size=60), max_size=5)),
)
def test_the_record_never_raises(
    app: list[str] | None,
    kernel: list[KernelLine] | None,
    started: str,
    until: str,
    ended: str | None,
    rips: list[str] | None,
) -> None:
    text = render(
        started_at=started,
        until=until,
        ended_reason=ended,
        steps=[object(), _Step(1, "log --- --- ---", started), *_STEPS],
        app_log=app,
        app_log_note="n",
        kernel=kernel,
        kernel_note="n",
        rips_without_log=rips,
    )
    assert text.startswith("WHAT WENT WRONG IN THIS RUN THAT NO STEP GRADED")


@settings(max_examples=300, deadline=None)
@given(st.text(max_size=300))
def test_the_parsers_never_raise(text: str) -> None:
    parse_app_line(text)
    parse_kernel_capture(text)
    worth_keeping(text)
    ungraded_record.message_shape(text)
