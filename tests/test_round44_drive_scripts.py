# SPDX-License-Identifier: GPL-3.0-only
"""Round 44's drive scripts: the damaged-disc part of the Read-speed cap test, and more.

Promised in our round 44 lap 2 S24 and accepted in the fork's lap 3 S42: with
the damaged disc in, track 17 ripped under ``-P 0`` (the fork's HW-8), and one
SIGTERM 60 s into a rip of track 18 with our app log in the bundle (HW-22, and
HW-3's last case, a ``File(s):`` line naming a file not written whole).

Then two more of round 44's drive steps (our self-review of 2026-12-03): the
fork's PP-13, the script console closed mid-rip, as ``drivecap.txt``'s last
section; and the fork's HW-9, ``drivespeed.txt`` asking for a speed above the
drive's declared maximum.

Only the drive can say what happens; these tests hold the SCRIPTS to what the
laps promised, so a later edit cannot quietly turn the stop into a SIGKILL, move
it off track 18, probe a drive the stopped reader still holds, put a step after
the console's close, or grade the over-speed request on its exit code.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import pytest

from platterpus.uiscript import prebuilt
from platterpus.uiscript.applog_verbs import CANCEL_MARK
from platterpus.uiscript.find_script import packaged_scripts_dir
from platterpus.uiscript.script import Step, parse

_SRC: Final[Path] = Path(__file__).resolve().parents[1] / "src" / "platterpus"


@pytest.fixture(scope="module")
def steps() -> list[Step]:
    text = (packaged_scripts_dir() / "drivecapdamaged.txt").read_text(encoding="utf-8")
    parsed = parse(text)
    assert [s.error for s in parsed if not s.ok] == []
    assert len(parsed) > 40, "the floor: a script that parsed to nothing passes nothing"
    return parsed


def _index(steps: list[Step], verb: str, *, start: int = 0) -> int:
    for i in range(start, len(steps)):
        if steps[i].verb == verb:
            return i
    raise AssertionError(f"no {verb!r} after step {start}")


def test_it_is_offered_on_the_prebuilt_tab_and_needs_the_damaged_disc(
    steps: list[Step],
) -> None:
    test = prebuilt.PREBUILT_BY_NAME["drivecapdamaged"]
    assert test.script_file == "drivecapdamaged.txt"
    assert test.title not in {"drivecapdamaged"}, "a title, never the internal name"
    assert [s.joined() for s in steps if s.verb == "expect-tracks"] == ["18+"]
    first_rip = _index(steps, "cyanrip", start=_index(steps, "expect-tracks"))
    guard = _index(steps, "abort-if-failed", start=_index(steps, "expect-tracks"))
    assert guard < first_rip, "a wrong disc must stop the run before anything reads"


def test_track_17_is_ripped_once_with_paranoia_off(steps: list[Step]) -> None:
    """HW-8: `-P 0` on track 17, by the scripted ripper, with -N and our words."""
    rips = [
        s for s in steps if s.verb == "cyanrip" and "-P" in s.args and "17" in s.args
    ]
    assert len(rips) == 1
    args = list(rips[0].args)
    assert args[args.index("-P") + 1] == "0"
    assert args[args.index("-l") + 1] == "17"
    for word in ("-N", "(device)", "(offset)", "(consumer)", "(diagnostics)"):
        assert word in args, word
    # Long enough for a damaged track: the step's limit kills with SIGKILL, which
    # would cost the log its footer, so it must not be the probes' 900 s.
    at = steps.index(rips[0])
    limits = [s for s in steps[:at] if s.verb == "cyanrip-timeout"]
    assert int(limits[-1].args[0]) >= 3600


def test_no_speed_is_set_anywhere(steps: list[Step]) -> None:
    """-S moves the very cap this test measures (drivespeed.txt's question)."""
    for step in steps:
        if step.verb == "cyanrip":
            assert "-S" not in step.args, step.source


def test_track_18_is_stopped_once_by_the_app_s_cancel_60_s_in(
    steps: list[Step],
) -> None:
    """HW-22: the app's own Cancel (one SIGTERM to the reader, logged with its
    time), 60 s into a rip of track 18 alone, never a step's SIGKILL limit."""
    rip = _index(steps, "rip")
    assert steps[rip - 2].verb == "select-tracks" and steps[rip - 2].args == ("18",)
    cancel = _index(steps, "cancel-rip", start=rip)
    between = steps[rip + 1 : cancel]
    assert {s.verb for s in between} <= {"log", "wait", "snapshot"}
    assert sum(float(s.args[0]) for s in between if s.verb == "wait") == 60
    assert [s.verb for s in steps].count("rip") == 1
    assert [s.verb for s in steps].count("cancel-rip") == 1


def test_after_the_stop_the_time_is_recorded_and_the_drive_is_free_before_a_probe(
    steps: list[Step],
) -> None:
    cancel = _index(steps, "cancel-rip")
    free = _index(steps, "expect-drive-free", start=cancel)
    assert int(steps[free].args[0]) >= 300, "a damaged read can take minutes to end"
    next_probe = _index(steps, "cyanrip", start=cancel)
    guard = _index(steps, "abort-if-failed", start=free)
    assert free < guard < next_probe
    evidence = steps[free:guard]
    # The cancel's line, by the very words the app logs it with.
    assert any(s.verb == "app-log" and s.joined() == CANCEL_MARK for s in evidence)
    app_source = (_SRC / "ui" / "main_window_rip.py").read_text(encoding="utf-8")
    assert f'"{CANCEL_MARK} %s' in app_source
    assert any(s.verb == "sigterm-world" for s in evidence)
    # HW-3's last case is read from the log the stop left: it must be signed.
    after = [s.verb for s in steps[guard:next_probe]]
    assert "expect-log-well-formed" in after


def test_the_cap_is_probed_around_each_phase_and_compared(steps: list[Step]) -> None:
    labels: list[str] = []
    for i, step in enumerate(steps):
        if step.verb == "record-drive-speed":
            before = steps[i - 1]
            assert before.verb == "cyanrip" and "-I" in before.args, step.source
            labels.append(step.args[0])
    assert labels == ["damagedstart", "afterpzero", "aftersigterm"]
    last = max(i for i, s in enumerate(steps) if s.verb == "record-drive-speed")
    assert _index(steps, "compare-drive-speed", start=last) > last
    assert any(s.verb == "record-kernel-log" for s in steps)


# --- drivecap.txt's last section: PP-13, the console closed mid-rip -----------


def _script(name: str) -> list[Step]:
    parsed = parse((packaged_scripts_dir() / name).read_text(encoding="utf-8"))
    assert [s.error for s in parsed if not s.ok] == []
    assert len(parsed) > 30, f"the floor: {name} parsed to almost nothing"
    return parsed


def test_pp13_is_the_last_section_of_drivecap_and_uses_an_app_rip() -> None:
    """Closing the console ends the script, so nothing may follow the rip but
    the line saying it did not happen; and it must be an APP rip, the one the
    session waits for before it packs (a `cyanrip` step's reader is not
    waited for, so the bundle could hold its log before the footer)."""
    steps = _script("drivecap.txt")
    rips = [i for i, s in enumerate(steps) if s.verb == "rip"]
    # Two app rips since TASKS R265: G2's, with the tray asked to open under it
    # (`eject-while-ripping` its only eject), and J's, the last step.
    assert len(rips) == 2
    assert steps[rips[0] + 2].verb == "eject-while-ripping"
    rip = rips[-1]
    # After every measurement: the comparison, the kernel log and the tray.
    for verb in ("compare-drive-speed", "record-kernel-log", "cycle-tray"):
        assert max(i for i, s in enumerate(steps) if s.verb == verb) < rip, verb
    assert steps[rip - 2].verb == "select-tracks" and steps[rip - 2].args == ("all",)
    tail = steps[rip + 1 :]
    assert {s.verb for s in tail} == {
        "wait",
        "log",
        "wait-for-rip",
        "expect-rip-complete",
    }
    told = " ".join(s.joined() for s in tail if s.verb == "log")
    assert "CLOSE THIS SCRIPT CONSOLE" in told and "not Esc" in told
    assert tail[-1].verb == "log" and "PP-13 NOT RUN" in tail[-1].joined()
    assert _index(steps, "wait-for-rip", start=rip) == len(steps) - 3


def test_the_pp13_instruction_matches_what_closing_the_console_does() -> None:
    """The script tells the owner the X stops the run and Esc does not, and the
    fork reads the close's time from the app log by this line's words."""
    console = (_SRC / "ui" / "dialogs" / "script_console.py").read_text(
        encoding="utf-8"
    )
    assert '"script console closing with a run in flight (%s; %s)"' in console
    assert "self._runner.stop(reason)" in console
    assert "Esc ignored while a run is in flight" in console
    runner = (_SRC / "uiscript" / "runner.py").read_text(encoding="utf-8")
    assert "self._cancel_own_rip(reason, cancel_by)" in runner


# --- drivespeed.txt: a speed above the drive's declared maximum (HW-9) ---------


def test_drivespeed_asks_once_for_more_than_the_drive_declares() -> None:
    from platterpus.settings_validation import READ_SPEED_MAX

    steps = _script("drivespeed.txt")
    over = [
        (i, s)
        for i, s in enumerate(steps)
        if s.verb == "cyanrip"
        and "-S" in s.args
        and int(s.args[s.args.index("-S") + 1]) > 40  # the drive's declared 40x
    ]
    assert len(over) == 1
    at, rip = over[0]
    speed = int(rip.args[rip.args.index("-S") + 1])
    assert speed <= READ_SPEED_MAX, "inside our own validated range"
    # A measurement: nothing between it and the next ripper call can fail on
    # its exit code, and that next call is a probe whose cap is recorded.
    probe = _index(steps, "cyanrip", start=at + 1)
    assert "expect-exit" not in {s.verb for s in steps[at + 1 : probe]}
    assert "-I" in steps[probe].args and "-S" not in steps[probe].args
    assert steps[probe + 1].verb == "record-drive-speed"
    # Before section F's unset rip, which shows whether the speed stayed set.
    unset_after = [
        i
        for i, s in enumerate(steps)
        if s.verb == "cyanrip" and "dsnospeedafter1" in s.args
    ]
    assert unset_after and unset_after[0] > probe


# --- our round 44 lap 4 S10: `--read-c2` and `--lock-tray` from the drive scripts ---


def _rips(steps: list[Step]) -> list[Step]:
    """The `cyanrip` steps that READ the disc: not `-I`, not `--version`."""
    return [
        s
        for s in steps
        if s.verb == "cyanrip" and "-I" not in s.args and "--version" not in s.args
    ]


@pytest.mark.parametrize(
    ("name", "floor"), [("drivecap.txt", 3), ("drivespeed.txt", 18)]
)
def test_every_rip_of_the_two_drive_scripts_reads_c2_beside_its_record(
    name: str, floor: int
) -> None:
    """Our lap 2 S19: `--read-c2` from drivecap.txt and drivespeed.txt only, by
    the placeholder (so a build that lacks it is sent nothing), always beside
    `(diagnostics)`, without which `.37` refuses it at 64 (their lap 5 S8)."""
    rips = _rips(_script(name))
    assert len(rips) >= floor, "floor: the rips were found"
    for rip in rips:
        assert "(read-c2)" in rip.args, rip.source
        assert "(diagnostics)" in rip.args, rip.source
        assert "--read-c2" not in rip.args, "typed, it would refuse every .35 rip"


def test_read_c2_is_in_no_other_shipped_script() -> None:
    """Never from an app rip, and from no other script until a round says so."""
    checked = 0
    folder = packaged_scripts_dir()
    sources = {"drivecap.txt", "drivespeed.txt"}
    # Round 45 says so for the damaged disc (the fork's K1 and K2, their lap 1
    # S28, our lap 2 S19 and S20): Read-speed cap, damaged disc's D and D2.
    sources.add("drivecapdamaged.txt")
    # TASKS R260: the Full run carries Read-speed cap's and Drive speed's rips, cut
    # from their files, so a line there must be one of those files' own lines.
    theirs = {
        line
        for name in sources
        for line in (folder / name).read_text(encoding="utf-8").splitlines()
    }
    carriers = {"fullacceptance.txt", "drivecaptests.txt", "drivespeedtests.txt"}
    carriers.add("damagedtests.txt")  # cut from drivecapdamaged.txt (Z3, Z15)
    # TASKS R388: the Full acceptance run's disc loop cuts the same sections
    # (`discdamagedcap`) and joins them into its one run (`discloop`).
    carriers.update({"discdamagedcap.txt", "discloop.txt"})
    # R324: the one-disc run is joined from the same blocks, so its lines are theirs.
    carriers.add("fullacceptanceonedisc.txt")
    # TASKS R362: the Full run's Read-speed cap less X7, cut from drivecap.txt.
    carriers.add("drivecapunattended.txt")
    # TASKS R265, the owner's word of 2026-12-04 ("cool down, heat up, speed low
    # hi ... odd hardware edge cases"): the cold and hot reads (R1, R2) and the
    # speed ends (Y8) record C2 the same way, a measurement in a `cyanrip` step,
    # never an app rip; said to the fork in our round 45 lap 1. Their lines are
    # their own, written once, in these three blocks.
    ours = ("thermalcold.txt", "thermalheat.txt", "driveedges.txt")
    # The fork's T3 (round 45): R4 reads the same two tracks the same way, cooled.
    ours += ("thermalcool.txt",)
    theirs |= {
        line
        for name in ours
        for line in (folder / "blocks" / name).read_text(encoding="utf-8").splitlines()
        if "(read-c2)" in line
    }
    carriers |= set(ours)
    scripts = [*folder.glob("*.txt"), *(folder / "blocks").glob("*.txt")]
    for path in sorted(scripts):
        if path.name in sources:
            continue
        # The steps, not the comments (a script's comments may name the flag).
        steps = [
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")
        ]
        for line in steps:
            if "(read-c2)" in line or "--read-c2" in line:
                assert path.name in carriers and line in theirs, (path.name, line)
        checked += 1
    assert checked > 10, "floor: the other scripts were read"


def test_drivecaps_killed_rip_locks_the_tray_and_g_measures_what_is_left() -> None:
    """HW-26: F's SIGKILLed rip holds the tray; SIGKILL sends no release, so G's
    tray cycles record a tray that will not open as a measurement."""
    steps = _script("drivecap.txt")
    killed = [s for s in _rips(steps) if "dckilled" in s.args]
    assert len(killed) == 1
    assert "(lock-tray)" in killed[0].args
    at = steps.index(killed[0])
    limits = [s for s in steps[:at] if s.verb == "cyanrip-timeout"]
    # R313: `planned` says the kill is the test, so it is recorded as info.
    assert limits[-1].args == ("30", "planned"), "the step's limit is what kills it"
    cycles = [s for s in steps if s.verb == "cycle-tray"]
    assert len(cycles) == 3
    for cycle in cycles:
        assert steps.index(cycle) > at
        assert cycle.args == ("1", "held-is-measured"), cycle.source
    # Only F's rip locks the tray among the `cyanrip` steps; the app rip of
    # section J sends it as every app rip does.
    assert [s for s in _rips(steps) if "(lock-tray)" in s.args] == killed


def test_nothing_waits_for_a_rip_the_press_step_already_waited_out() -> None:
    """R347: `press-eject-button` waits for X7's rip to end itself, so a
    `wait-for-rip` after it found no rip and FAILED, in the one-disc run of
    2026-12-10 and the Full acceptance run of 2026-12-12. Every script that
    presses asks that no rip is left instead."""
    from pathlib import Path

    scripts = Path(__file__).resolve().parents[1] / "src" / "platterpus" / "rig_scripts"
    checked = 0
    for path in sorted(scripts.rglob("*.txt")):
        steps = [
            line.strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        for at, line in enumerate(steps[:-1]):
            if line.startswith("press-eject-button"):
                checked += 1
                assert not steps[at + 1].startswith("wait-for-rip"), (
                    f"{path.name}: {steps[at + 1]!r} after {line!r} waits for a rip "
                    "the press step already waited out"
                )
                assert steps[at + 1] == "expect-no-rip", (path.name, steps[at + 1])
    assert checked >= 4, f"only {checked} press step(s) found: the scan broke"
