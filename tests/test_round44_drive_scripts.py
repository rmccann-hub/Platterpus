# SPDX-License-Identifier: GPL-3.0-only
"""The damaged-disc part of the Drive cap test (`drivecapdamaged.txt`).

Promised in our round 44 lap 2 S24 and accepted in the fork's lap 3 S42: with
the damaged disc in, track 17 ripped under ``-P 0`` (the fork's HW-8), and one
SIGTERM 60 s into a rip of track 18 with our app log in the bundle (HW-22, and
HW-3's last case, a ``File(s):`` line naming a file not written whole).

Only the drive can say what happens; these tests hold the SCRIPT to what the lap
promised, so a later edit cannot quietly turn the stop into a SIGKILL, move it
off track 18, or probe a drive the stopped reader still holds.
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
