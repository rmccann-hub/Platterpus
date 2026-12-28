# SPDX-License-Identifier: GPL-3.0-only
"""A file a script's `cyanrip` step names is found by name, not by spelling (R338).

The round 8 case: a script named an EAC log with no space after a hyphen, the disk
had one, `cyanrip --verify-log` exited non-zero because the file could not be
opened, and `expect-exit 1` passed. It said "the log was refused" about a log
nobody had read.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QApplication
from test_uiscript_cyanrip_verb import _FakeCapture, _pump, _window_with_rips_folder

from platterpus.uiscript import find_script
from platterpus.uiscript import runner as runner_mod
from platterpus.uiscript.find_script import normalise
from platterpus.uiscript.read_paths import READ_OPTIONS, resolve_read_paths
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.script import parse

#: The names of the real case, as the script had it and as the disk had it.
_TYPED = "The Police - Every Breath You Take-The Classics.log"
_ON_DISK = "The Police - Every Breath You Take- The Classics.log"


@pytest.fixture
def rips(tmp_path: Path) -> Path:
    folder = tmp_path / "rips" / "Old EAC rips"
    folder.mkdir(parents=True)
    (folder / _ON_DISK).write_text("a log", encoding="utf-8")
    return tmp_path / "rips"


@pytest.mark.parametrize("option", ["--verify-log", "-Y", "--cover", "-C"])
def test_a_file_off_by_a_space_is_found_and_said(rips: Path, option: str) -> None:
    got = resolve_read_paths(["-N", option, f"Old EAC rips/{_TYPED}"], rips)
    assert not got.problem
    assert got.args == ("-N", option, str(rips / "Old EAC rips" / _ON_DISK))
    # Said, never silent: the record has to name both.
    assert _TYPED in got.note and _ON_DISK in got.note


def test_a_folder_on_the_way_is_matched_too(rips: Path) -> None:
    got = resolve_read_paths([f"--verify-log=old_eac-rips/{_TYPED}"], rips)
    assert got.args == (f"--verify-log={rips / 'Old EAC rips' / _ON_DISK}",)


def test_a_file_that_is_there_as_typed_is_handed_over_untouched(rips: Path) -> None:
    """An exact name wins, with a near one beside it, and nothing is said."""
    (rips / "Old EAC rips" / _TYPED).write_text("the other", encoding="utf-8")
    args = ("-N", "--verify-log", f"Old EAC rips/{_TYPED}")
    got = resolve_read_paths(args, rips)
    assert (got.args, got.note, got.problem) == (args, "", "")


@pytest.mark.parametrize("beside", ["none", "two"])
def test_no_file_or_more_than_one_stops_the_step(rips: Path, beside: str) -> None:
    """A guess between two would check the wrong file and say it was the right one."""
    folder = rips / "Old EAC rips"
    if beside == "two":
        (folder / _TYPED.replace("-The", "_The")).write_text("x", encoding="utf-8")
        said = "could be any of 2 names"
    else:
        (folder / _ON_DISK).unlink()
        said = "nothing named"
    args = ("-N", "--verify-log", f"Old EAC rips/{_TYPED}")
    got = resolve_read_paths(args, rips)
    assert said in got.problem and str(folder) in got.problem
    assert got.args == args


@pytest.mark.parametrize(
    "args",
    [
        ("-N", "-D", "a new folder", "--diagnostics", "record.json"),  # written
        ("-N", "--stop-track-file", "stop now"),  # may appear during the read
        ("-C", "https://example.org/a cover.jpg"),  # fetched, not opened
        ("-N", "--verify-log"),  # no value: the ripper says so itself
    ],
)
def test_what_need_not_be_on_disk_is_left_alone(
    rips: Path, args: tuple[str, ...]
) -> None:
    got = resolve_read_paths(args, rips)
    assert (got.args, got.note, got.problem) == (args, "", "")


def test_a_cover_keeps_what_comes_before_its_path(rips: Path) -> None:
    (rips / "Front cover.jpg").write_bytes(b"x")
    got = resolve_read_paths(["-C", "Front=front_cover.jpg"], rips)
    assert got.args == ("-C", f"Front={rips / 'Front cover.jpg'}")


@settings(max_examples=150, deadline=None)
@given(
    st.lists(
        st.one_of(st.sampled_from(sorted(READ_OPTIONS)), st.text(max_size=20)),
        max_size=6,
    )
)
def test_it_never_raises_and_never_drops_an_argument(args: list[str]) -> None:
    got = resolve_read_paths(args, Path("/nowhere at all"))
    assert len(got.args) == len(args)


# --- The step itself -------------------------------------------------------------


def _run(rips: Path, text: str, monkeypatch: pytest.MonkeyPatch) -> tuple[object, ...]:
    """The run's rows, and what reached the ripper."""
    fake = _FakeCapture((1, "FUN512: the log was changed\n"))
    fake.released.set()
    monkeypatch.setattr("platterpus.adapters.rip_backend.run_capture", fake)
    window = _window_with_rips_folder(str(rips))
    run = runner_mod.ScriptRunner(window)
    steps = parse(text)
    assert all(step.ok for step in steps), [s.error for s in steps]
    run.start(steps)
    _pump(run)
    window.deleteLater()
    return run._report.steps, fake.calls


def test_a_missing_file_cannot_pass_as_a_refused_log(
    qapp: QApplication, rips: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REGRESSION: the exact pair of steps, with a file that is not there."""
    rows, calls = _run(
        rips,
        'cyanrip -N --verify-log "Old EAC rips/Another album.log"\nexpect-exit 1',
        monkeypatch,
    )
    assert calls == [], "the ripper was run on a file that is not there"
    asked, graded = rows
    assert asked.outcome is Outcome.ERROR
    assert "the ripper was not run" in asked.detail
    assert graded.outcome is Outcome.ERROR, "a step that ran nothing was graded"


def test_the_file_that_was_found_is_what_the_ripper_and_the_record_get(
    qapp: QApplication, rips: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows, calls = _run(
        rips,
        f'cyanrip -N --verify-log "Old EAC rips/{_TYPED}"\nexpect-exit 1',
        monkeypatch,
    )
    found = str(rips / "Old EAC rips" / _ON_DISK)
    assert [call[-1] for call in calls] == [found]
    asked, graded = rows
    assert f"--verify-log {found}" in asked.detail, "the argv sent is not recorded"
    assert "note: --verify-log was given" in asked.detail
    assert graded.outcome is Outcome.PASS
    assert found in graded.detail or graded.detail == "exit was 1"


# --- The same rule for the script's own name ---------------------------------------


def test_two_names_in_another_script_are_not_one_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REGRESSION: characters outside ASCII were dropped from the key, so these two
    were both `txt` and typing one ran the other."""
    assert normalise("日本.txt") != normalise("中国.txt")
    (tmp_path / "中国.txt").write_text("log x", encoding="utf-8")
    monkeypatch.setattr(find_script, "FALLBACK_DIRS", ())
    found, why = find_script.resolve_script_path(str(tmp_path / "日本.txt"))
    assert found is None, why


def test_an_accent_written_two_ways_is_one_name() -> None:
    """One character here, a letter and a mark on a disk written by a Mac."""
    assert normalise("Björk.txt") == normalise("Bjo\u0308rk.txt")
