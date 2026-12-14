# SPDX-License-Identifier: GPL-3.0-only
"""The fork's O (round 45 lap 1 S28; our lap 2 S24): H3, cyanrip's own refusal.

One track ripped three times into one folder: the second must be refused and
write nothing, the third, with `--overwrite-existing`, must replace every file;
each judged by the files' own hashes and times (`record-folder-files`,
`compare-folder-files`), never by the log.
"""

from __future__ import annotations

import os
from pathlib import Path

from platterpus.adapters.drive_flags_args import (
    OVERWRITE_EXISTING_FLAG,
    overwrite_existing_args_for_build,
)
from platterpus.uiscript import folder_files_verbs as ffv
from platterpus.uiscript.find_script import packaged_scripts_dir
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.run_block import expand_run_blocks
from platterpus.uiscript.script import expand_identity, parse, sanitise_cyanrip_args

_TAG_37 = "platterpus-fork-ga815ed3"


def _album(folder: Path, log: str = "log one") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "01 - One.flac").write_bytes(b"fLaC" + b"\x00" * 64)
    (folder / "album.log").write_text(log, encoding="utf-8")


def _snap(folder: Path) -> ffv.Snapshot:
    snapshot, problem = ffv.take_snapshot(folder)
    assert snapshot is not None, problem
    return snapshot


def test_nothing_written_is_same_and_anything_written_is_not(tmp_path: Path) -> None:
    _album(tmp_path)
    first = _snap(tmp_path)
    assert ffv.compare(first, _snap(tmp_path), ffv.SAME)[0] is Outcome.PASS
    # A refused rip that still wrote its log: the log is one of the files.
    (tmp_path / "album.log").write_text("log two", encoding="utf-8")
    outcome, detail = ffv.compare(first, _snap(tmp_path), ffv.SAME)
    assert outcome is Outcome.FAIL and "new content: album.log" in detail
    # A file added is a write too.
    (tmp_path / "album.log").write_text("log one", encoding="utf-8")
    (tmp_path / "extra.cue").write_text("x", encoding="utf-8")
    outcome, detail = ffv.compare(first, _snap(tmp_path), ffv.SAME)
    assert outcome is Outcome.FAIL and "added: extra.cue" in detail


def test_replaced_needs_every_file_written_again(tmp_path: Path) -> None:
    _album(tmp_path)
    first = _snap(tmp_path)
    # Only the log rewritten: the audio file was left as it was.
    (tmp_path / "album.log").write_text("log two", encoding="utf-8")
    outcome, detail = ffv.compare(first, _snap(tmp_path), ffv.REPLACED)
    assert outcome is Outcome.FAIL and "untouched: 01 - One.flac" in detail
    # The audio written again with the same bytes (a bit-perfect re-rip): a
    # replacement, said as the same content written again.
    audio = tmp_path / "01 - One.flac"
    stat = audio.stat()
    audio.write_bytes(audio.read_bytes())
    os.utime(audio, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    outcome, detail = ffv.compare(first, _snap(tmp_path), ffv.REPLACED)
    assert outcome is Outcome.PASS, detail
    assert "same content written again: 01 - One.flac" in detail
    # A file of the old rip gone is not a replacement.
    audio.unlink()
    assert ffv.compare(first, _snap(tmp_path), ffv.REPLACED)[0] is Outcome.FAIL


def test_an_empty_first_snapshot_is_not_a_pass(tmp_path: Path) -> None:
    tmp_path.joinpath("empty").mkdir()
    empty = _snap(tmp_path / "empty")
    outcome, detail = ffv.compare(empty, empty, ffv.SAME)
    assert outcome is Outcome.ERROR and "nothing to compare" in detail
    assert ffv.compare({}, {}, "maybe")[0] is Outcome.ERROR
    assert ffv.take_snapshot(tmp_path / "missing")[0] is None


def test_the_folder_must_be_inside_the_rips_folder(tmp_path: Path) -> None:
    assert ffv.folder_under(tmp_path, "owrefusal") == (tmp_path / "owrefusal", "")
    for bad in ("", "/etc", "../elsewhere", "a/../../b"):
        assert ffv.folder_under(tmp_path, bad)[0] is None, bad


def test_the_placeholder_is_the_apps_replace_gate() -> None:
    line = ["-N", "-l", "1", "-D", "owrefusal", "(overwrite-existing)"]
    sent, notes = expand_identity(line, build_tag=_TAG_37)
    assert OVERWRITE_EXISTING_FLAG in sent and not notes
    assert sanitise_cyanrip_args(sent) is None
    held, notes = expand_identity(line, build_tag="")
    assert OVERWRITE_EXISTING_FLAG not in held and notes
    assert overwrite_existing_args_for_build(_TAG_37) == [OVERWRITE_EXISTING_FLAG]


def test_the_full_run_rips_one_track_three_times_and_judges_by_the_files() -> None:
    text = (packaged_scripts_dir() / "fullacceptance.txt").read_text(encoding="utf-8")
    steps = list(expand_run_blocks(parse(text)).steps)
    lines = [" ".join([s.verb, *s.args]) for s in steps]
    rips = [i for i, line in enumerate(lines) if "-D owrefusal" in line]
    assert len(rips) == 3
    first, second, third = (lines[i] for i in rips)
    assert "(overwrite-existing)" not in first + second
    assert "(overwrite-existing)" in third
    assert lines[rips[1] + 1] == "expect-exit refused"
    tail = lines[rips[0] : rips[2] + 4]
    assert "compare-folder-files owfirst owsecond same" in tail
    assert "compare-folder-files owfirst owthird replaced" in tail


def test_the_verbs_snapshot_off_the_gui_thread(qapp: object, tmp_path: Path) -> None:
    from test_drive_state import _settle
    from test_uiscript_rip_verbs import _window

    from platterpus.uiscript.runner import ScriptRunner

    _album(tmp_path / "ow")
    win = _window()
    win._config.output_dir = str(tmp_path)
    runner = ScriptRunner(win)
    runner._report.steps.clear()
    runner._execute(parse("record-folder-files a ow")[0])
    assert not runner._report.steps, "it must wait on its thread"
    assert _settle(runner).outcome is Outcome.INFO
    runner._execute(parse("record-folder-files b ow")[0])
    _settle(runner)
    runner._execute(parse("compare-folder-files a b same")[0])
    record = runner._report.steps[-1]
    assert record.outcome is Outcome.PASS and "nothing was written" in record.detail
    runner._execute(parse("compare-folder-files a nope same")[0])
    assert runner._report.steps[-1].outcome is Outcome.ERROR
