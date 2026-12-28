# SPDX-License-Identifier: GPL-3.0-only
"""A test cut short gets its file to send at the next start of the app (TASKS R510).

The owner, 2026-12-28: *"make sure bundles have everything they need, like logs and the
conversation text if automated"*. Their first try at the short test, ended by closing
the window, was a folder nobody could send.
"""

from __future__ import annotations

import ast
import tarfile
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from platterpus import paths, session_marker, test_session, unfinished_tests
from platterpus.session_marker import Note
from platterpus.uiscript.transcript_so_far import UNFINISHED

STAMP = "2026-12-28T03:13:20+00:00"


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    state = tmp_path / "state"
    state.mkdir()
    (state / "log.txt").write_text("the app's log\n", encoding="utf-8")
    (state / "problems.txt").write_text("the problems\n", encoding="utf-8")
    config = tmp_path / "config.toml"
    config.write_text('output_format = "flac"\n', encoding="utf-8")
    monkeypatch.setattr(paths, "LOG_DIR", state)
    monkeypatch.setattr(paths, "LOG_PATH", state / "log.txt")
    monkeypatch.setattr(paths, "CONFIG_PATH", config)
    yield
    _end_of_the_process()


def _end_of_the_process() -> None:
    """What the system does with the locks when a process ends, however it ends."""
    for file in session_marker._held.values():
        file.close()
    session_marker._held.clear()


def _cut_short(output: Path, **more: object) -> test_session.SessionLayout:
    """A test of *Run tests…* that a crash ended after its second step."""
    layout = test_session.plan_session(
        output=output, stamp=STAMP, test_name="Disc census"
    )
    test_session.prepare_session(layout)
    note = Note(layout.stamp, layout.kind, time.time() - 5, "0.7.144")
    session_marker.begin(layout.root, note)
    (layout.run_dir / "transcript.txt").write_text(
        f"{UNFINISHED}\n[  ok  ] L1 rip\n[  ok  ] L2 wait-for-rip\n", encoding="utf-8"
    )
    (layout.run_dir / "01start.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 60)
    album = layout.rips / "Artist" / "Album"
    album.mkdir(parents=True)
    (album / "Album.log").write_text("cyanrip log\n", encoding="utf-8")
    (album / "Album.platterpus.json").write_text("{}\n", encoding="utf-8")
    return layout


def _members(bundle: Path) -> dict[str, str]:
    with tarfile.open(bundle) as tar:
        found: dict[str, str] = {}
        for member in tar.getmembers():
            file = tar.extractfile(member)
            if file is not None:
                found[member.name] = file.read().decode("utf-8", "replace")
    return found


def test_it_is_packed_with_its_logs_and_its_transcript(tmp_path: Path) -> None:
    output = tmp_path / "output-platterpus"
    layout = _cut_short(output)
    assert not unfinished_tests.find(output), "it is still running"
    _end_of_the_process()

    (run,) = unfinished_tests.find(output)
    made = unfinished_tests.pack(run, output=output, texts={"DIAGNOSTICS.txt": "diag"})

    assert made.path == layout.bundle, made.error
    members = _members(layout.bundle)
    text = "\n".join(members.values())
    for wanted in ("L2 wait-for-rip", "the app's log", "the problems", "cyanrip log",
                   "diag", 'output_format = "flac"'):  # fmt: skip
        assert wanted in text, wanted
    assert "session/transcript.txt" in "\n".join(members)
    assert any(name.endswith("01start.png") for name in members)
    assert (
        "before its file to send was made" in members[_ending(members, "MANIFEST.txt")]
    )
    # And once only.
    assert not unfinished_tests.find(output)
    note = session_marker.read(layout.root)
    assert note is not None and note.packed == layout.bundle.name


def _ending(names: object, end: str) -> str:
    (name,) = [n for n in names if n.endswith(end)]  # type: ignore[attr-defined]  # a dict
    return str(name)


def test_a_scripts_own_run_is_packed_too(tmp_path: Path) -> None:
    output = tmp_path / "output-platterpus"
    folder = output / "tests" / "scriptrun20261228t031320z"
    folder.mkdir(parents=True)
    note = Note(STAMP, "Quickcheck", time.time() - 5, "0.7.144", session=False)
    session_marker.begin(folder, note)
    (folder / "transcript.txt").write_text("[  ok  ] L1 rip\n", encoding="utf-8")
    music = tmp_path / "music"
    (music / "Artist" / "Album").mkdir(parents=True)
    (music / "Artist/Album/Album.log").write_text("cyanrip log\n", encoding="utf-8")
    (music / "Artist/Album/Album.platterpus.json").write_text("{}\n", encoding="utf-8")
    _end_of_the_process()

    (run,) = unfinished_tests.find(output)
    made = unfinished_tests.pack(run, output=output, texts={}, music_folders=[music])

    assert made.path is not None, made.error
    assert made.path.name == "platterpusQuickcheck20261228t031320z.tar.gz"
    text = "\n".join(_members(made.path).values())
    for wanted in ("L1 rip", "the app's log", "the problems", "cyanrip log"):
        assert wanted in text, wanted


def test_one_that_cannot_be_packed_is_left_alone_after_a_few_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "output-platterpus"
    layout = _cut_short(output)
    _end_of_the_process()

    def broken(*_a: object, **_k: object) -> object:
        raise RuntimeError("no")

    monkeypatch.setattr(test_session, "finish_session", broken)
    for _start in range(unfinished_tests.MOST_TRIES):
        (run,) = unfinished_tests.find(output)
        assert unfinished_tests.pack(run, output=output, texts={}).error
    assert not unfinished_tests.find(output)
    assert (layout.run_dir / "transcript.txt").exists()


def test_what_older_versions_left_is_not_touched(tmp_path: Path) -> None:
    output = tmp_path / "output-platterpus"
    (output / "tests" / "platterpustestsession20261101t000000z").mkdir(parents=True)
    assert unfinished_tests.find(output) == []
    assert unfinished_tests.find(tmp_path / "nothing here") == []


def test_a_scripts_run_writes_as_it_goes_and_says_when_it_is_packed(
    qapp: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real runner, from its first step to its file to send."""
    from test_uiscript_drive_offset import _Window

    from platterpus.uiscript import runner as runner_module
    from platterpus.uiscript import script
    from platterpus.uiscript.runner import ScriptRunner

    monkeypatch.setattr(runner_module, "selected_device", lambda _window: None)
    output = tmp_path / "output-platterpus"
    monkeypatch.setattr(paths, "TESTS_DIR", paths.tests_dir(output))
    monkeypatch.setattr(paths, "SEND_DIR", paths.send_dir(output))
    runner = ScriptRunner(_Window())  # type: ignore[arg-type]  # a stand-in window
    runner.name_script_file("quickcheck.txt")
    first, second = script.parse("log the first\nlog the second\n")
    runner._report.started_at = STAMP
    runner._execute(first)
    (folder,) = paths.TESTS_DIR.iterdir()
    assert folder.name == "scriptrun20261228t031320z"
    text = (folder / "transcript.txt").read_text("utf-8")
    assert UNFINISHED in text and "log the first" in text
    assert session_marker.is_running(folder)
    runner._execute(second)
    text = (folder / "transcript.txt").read_text("utf-8")
    assert text.count("log the first") == 1 and "log the second" in text

    runner._persist()
    assert runner._bundle_thread is not None
    runner._bundle_thread.join(30)
    whole = (folder / "transcript.txt").read_text("utf-8")
    assert UNFINISHED not in whole and "RESULT:" in whole
    note = session_marker.read(folder)
    assert note is not None
    assert note.packed == "platterpusQuickcheck20261228t031320z.tar.gz"
    assert (paths.SEND_DIR / note.packed).is_file()
    assert not session_marker.is_running(folder)


def test_a_transcript_that_cannot_be_written_stops_nothing(
    qapp: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_uiscript_drive_offset import _Window

    from platterpus.uiscript import script
    from platterpus.uiscript.runner import ScriptRunner

    monkeypatch.setattr(paths, "TESTS_DIR", tmp_path / "tests")
    runner = ScriptRunner(_Window())  # type: ignore[arg-type]  # a stand-in window
    runner._report.started_at = STAMP
    (tmp_path / "tests/scriptrun20261228t031320z/transcript.txt").mkdir(parents=True)
    for step in script.parse("log one\nlog two\n"):
        runner._execute(step)
    assert len(runner._report.steps) == 2


def test_the_app_looks_for_them_at_a_start_a_person_made() -> None:
    """Not on a launch that runs a script by itself: that test would be packed with
    the wrong machine's state, and nobody is there to be told."""
    source = (Path(paths.__file__).parent / "app.py").read_text("utf-8")
    launches = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.If) and ast.unparse(node.test) == "not _autorun"
    ]
    assert any(
        "window.pack_unfinished_tests()" in ast.unparse(statement)
        for node in launches
        for statement in node.body
    )
    assert source.count("pack_unfinished_tests") == 1
