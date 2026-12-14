# SPDX-License-Identifier: GPL-3.0-only
"""The fork's Q and I1 to I3 (round 45 lap 1 S28; our lap 2 S22, S23).

J3 runs one probe-only `cyanrip -I` beside a one-track rip (`cyanrip-alongside`,
the one step the `cyanrip` verb's live-rip refusal lets through, and only for a
`-I` line); I1 to I3 cancel a rip at three moments and read whether the log it
left is signed (`sigterm-world`).
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from test_uiscript_rip_verbs import _window

from platterpus.uiscript import alongside_verbs as av
from platterpus.uiscript.find_script import packaged_scripts_dir
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.run_block import expand_run_blocks
from platterpus.uiscript.runner import ScriptRunner, _CyanripJob
from platterpus.uiscript.script import parse


def test_only_a_probe_runs_beside_a_rip_and_only_while_one_reads() -> None:
    assert av.alongside_problem(["-N", "-I"], rip_reading=True) == ""
    assert "no rip is reading" in av.alongside_problem(["-N", "-I"], False)
    assert "probe-only" in av.alongside_problem(["-N", "-l", "3"], True)


def _runner(tmp_path: Path, *, reading: bool) -> ScriptRunner:
    win = _window(rip_worker=object() if reading else None)
    win._config.output_dir = str(tmp_path)
    runner = ScriptRunner(win)
    runner._report.steps.clear()
    return runner


def test_the_cyanrip_verb_still_refuses_beside_a_rip(
    qapp: object, tmp_path: Path
) -> None:
    runner = _runner(tmp_path, reading=True)
    runner._execute(parse("cyanrip -N -d /dev/sr0 -I")[0])
    record = runner._report.steps[-1]
    assert record.outcome is Outcome.FAIL and "READING THE DISC" in record.detail
    assert runner._cyanrip_alongside is False


def test_alongside_runs_the_probe_through_the_cyanrip_verb(
    qapp: object, tmp_path: Path, monkeypatch: Any
) -> None:
    calls: list[list[str]] = []
    entered = threading.Event()

    def fake(
        _tool: str, binary: str, args: list[str], **_kw: object
    ) -> tuple[int, str]:
        calls.append([binary, *args])
        entered.set()
        return 1, "Unable to open device!"

    monkeypatch.setattr("platterpus.adapters.rip_backend.run_capture", fake)
    runner = _runner(tmp_path, reading=True)
    runner._execute(parse("cyanrip-alongside -N -d /dev/sr0 -I")[0])
    assert not runner._report.steps, "it runs as a `cyanrip` job, off the GUI thread"
    job = runner._pending_cyanrip
    assert job is not None and job.alongside, "the job is marked as beside a rip"
    assert runner._cyanrip_alongside is False, "the flag lives for one call only"
    assert entered.wait(5.0)
    end = time.monotonic() + 5.0
    while runner._pending_cyanrip is not None and time.monotonic() < end:
        runner._service_cyanrip()
        time.sleep(0.01)
    record = runner._report.steps[-1]
    assert "exit: 1" in record.detail and "Unable to open device!" in record.detail
    assert calls and calls[0][1:] == ["-N", "-d", "/dev/sr0", "-I"]


def test_alongside_refuses_without_a_rip_or_without_i(
    qapp: object, tmp_path: Path
) -> None:
    idle = _runner(tmp_path, reading=False)
    idle._execute(parse("cyanrip-alongside -N -d /dev/sr0 -I")[0])
    assert idle._report.steps[-1].outcome is Outcome.ERROR
    reading = _runner(tmp_path, reading=True)
    reading._execute(parse("cyanrip-alongside -N -d /dev/sr0 -l 3")[0])
    record = reading._report.steps[-1]
    assert record.outcome is Outcome.ERROR and "probe-only" in record.detail
    assert reading._pending_cyanrip is None, "nothing was started"


def test_a_killed_alongside_probe_never_frees_the_rips_drive(
    qapp: object, tmp_path: Path, monkeypatch: Any
) -> None:
    """The drive is the app rip's: freeing it would stop the reader measured."""
    from platterpus.uiscript import runner as runner_mod

    freed: list[str] = []
    monkeypatch.setattr(
        runner_mod, "_free_the_jobs_drive", lambda *a, **_k: freed.append("x") or "d"
    )
    runner = _runner(tmp_path, reading=True)
    step = parse("cyanrip-alongside -N -d /dev/sr0 -I")[0]
    common = {"step": step, "argv": ["cyanrip"], "started": 0.0}
    beside = _CyanripJob(**common, done=threading.Event(), alongside=True)
    runner._free_reader(beside, "a cyanrip verb timed out")
    assert freed == []
    alone = _CyanripJob(**common, done=threading.Event())
    runner._free_reader(alone, "a cyanrip verb timed out")
    assert freed == ["x"], "floor: an ordinary killed call still frees its drive"


def test_the_full_run_cancels_at_three_moments_and_runs_a_second_reader() -> None:
    text = (packaged_scripts_dir() / "fullacceptance.txt").read_text(encoding="utf-8")
    steps = list(expand_run_blocks(parse(text)).steps)
    lines = [" ".join([s.verb, *s.args]) for s in steps]

    def section(letter: str) -> list[str]:
        at = lines.index(next(x for x in lines if x.startswith(f"log --- {letter}. ")))
        end = next(
            i for i in range(at + 1, len(lines)) if lines[i].startswith("log --- ")
        )
        return lines[at:end]

    for letter, moment in (
        ("I1", "wait 2"),
        ("I2", "wait-for-status 1800 track 1 done"),
    ):
        body = section(letter)
        assert moment in body and "cancel-rip" in body, letter
        assert (
            body.index(moment) < body.index("cancel-rip") < body.index("sigterm-world")
        )
        assert "expect-drive-free 600" in body
    i3 = section("I3")
    assert i3.index("set secure_rerip_dynamic off") < i3.index("rip")
    assert i3[-2:] == ["set secure_rerip_dynamic on", "expect secure_rerip_dynamic on"]
    j3 = section("J3")
    beside = [x for x in j3 if x.startswith("cyanrip-alongside ")]
    assert len(beside) == 1 and " -I " in f" {beside[0]} "
    assert j3.index("rip") < j3.index(beside[0]) < j3.index("wait-for-rip 3600")
    assert "record-accuracy secondreader" in j3
    assert sum(1 for x in lines if x.startswith("cyanrip-alongside ")) == 1
