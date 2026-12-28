"""The app keeps its own logs, and Downloads holds copies; either can go (TASKS R508).

The owner, 2026-12-28: *"this folder should only be an output folder ... keep the master
copy somewhere that makes sense near the app. only send duplicates here"*, and *"make
sure if the needed folders are removed, that they can be rebuilt from scratch"*.
"""

from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import (
    drive_setup_record,
    drive_speed_compare,
    log_copies,
    paths,
    setup_runs,
)
from platterpus.uiscript import section_history

REPO = Path(__file__).resolve().parents[1]
RECORD = "cyanrip-diagnostics-20261228T032030Z.json"


class _Folders:
    def __init__(self, root: Path) -> None:
        self.master = root / "state/platterpus"
        self.copies = root / "Downloads/output-platterpus/logs"

    def write(self, folder: Path, **files: str) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (folder / name).write_text(text, encoding="utf-8")

    def names(self, folder: Path) -> list[str]:
        return sorted(
            os.path.relpath(os.path.join(top, name), folder)
            for top, folders, files in os.walk(folder)
            for name in (*folders, *files)
        )

    def refresh(self) -> log_copies.Done:
        return log_copies.refresh(self.master, self.copies)

    def take_back(self) -> log_copies.Done:
        return log_copies.take_back(self.master, self.copies)


@pytest.fixture
def folders(tmp_path: Path) -> _Folders:
    return _Folders(tmp_path)


EVERY_FILE = {
    "log.txt": "now",
    "problems.txt": "a crash",
    drive_speed_compare.HISTORY_FILE_NAME: "{}",
    section_history.HISTORY_FILE_NAME: "{}",
    setup_runs.HISTORY_FILE_NAME: "{}",
    f"{drive_setup_record.PREFIX}pioneerbdrwbdr209d20261221t163000z.json": "{}",
}


def test_every_file_the_app_keeps_is_one_it_copies_and_takes_back(
    folders: _Folders,
) -> None:
    """The names come from the modules that write them, so a renamed one fails here."""
    folders.write(folders.master, **EVERY_FILE)
    folders.refresh()
    assert folders.names(folders.copies) == sorted(EVERY_FILE)
    shutil.rmtree(folders.master)
    folders.take_back()
    assert folders.names(folders.master) == sorted(EVERY_FILE)


def test_what_is_not_worth_a_copy_gets_none(folders: _Folders) -> None:
    folders.write(
        folders.master,
        **{
            "log.txt": "",
            "log.txt.1": "",
            "log.txt.2": "",
            "run-20261228T032030Z-9.txt": "",
            "log.txt.part": "",
        },
    )
    folders.refresh()
    assert folders.names(folders.copies) == ["log.txt", "log.txt.1"]


def test_a_copy_already_current_is_left_alone(folders: _Folders) -> None:
    folders.write(folders.master, **{"log.txt": "one", "problems.txt": "p"})
    assert set(folders.refresh().done) == {"log.txt", "problems.txt"}
    assert folders.refresh().done == ()
    time.sleep(0.01)
    folders.write(folders.master, **{"log.txt": "two"})
    assert folders.refresh().done == ("log.txt",)
    assert (folders.copies / "log.txt").read_text("utf-8") == "two"


def test_deleting_the_copies_costs_nothing(folders: _Folders) -> None:
    folders.write(folders.master, **{"log.txt": "all of it"})
    folders.refresh()
    shutil.rmtree(folders.copies.parents[1])  # Downloads itself
    assert folders.take_back() == log_copies.Done()
    folders.refresh()
    assert (folders.copies / "log.txt").read_text("utf-8") == "all of it"
    assert (folders.master / "log.txt").read_text("utf-8") == "all of it"


def test_with_both_gone_there_is_nothing_to_do_and_nothing_is_made(
    folders: _Folders, tmp_path: Path
) -> None:
    """Also an uninstall's last moment: neither folder may come back by itself."""
    assert folders.take_back() == log_copies.Done()
    assert folders.refresh() == log_copies.Done()
    assert list(tmp_path.iterdir()) == []


def test_an_installation_of_0_7_143_moves_over_whole(folders: _Folders) -> None:
    """Its masters were in Downloads: rotations, histories and cyanrip's records."""
    folders.write(
        folders.copies, **EVERY_FILE, **{"log.txt.1": "older", "log.txt.9": "oldest"}
    )
    folders.write(folders.copies / "riprecords", **{RECORD: "{}"})
    folders.take_back()
    assert folders.names(folders.master) == sorted(
        [*EVERY_FILE, "log.txt.1", "log.txt.9", "riprecords", f"riprecords/{RECORD}"]
    )
    assert folders.names(folders.copies) == []


def test_a_rotation_removed_on_purpose_stays_removed(folders: _Folders) -> None:
    folders.write(folders.master, **{"log.txt": "now"})
    folders.write(folders.copies, **{"log.txt": "now", "log.txt.1": "older"})
    folders.take_back()
    assert folders.names(folders.master) == ["log.txt"]


def test_an_old_setup_record_the_app_removed_does_not_come_back(
    folders: _Folders,
) -> None:
    """The app keeps each drive's newest few (`drive_setup_record`). Their copies stay
    in Downloads, and taking those back would undo it at every start."""
    ours = [f"drivesetuppioneer2026{month}01t000000z.json" for month in (10, 11, 12)]
    other = "drivesetupasus20261001t000000z.json"
    folders.write(folders.copies, **dict.fromkeys([*ours, other], "{}"))
    folders.write(folders.master, **{ours[2]: "{}"})
    assert folders.take_back().done == (other,), "only the drive we know nothing of"
    folders.master.joinpath(ours[2]).unlink()
    assert folders.take_back().done == tuple(ours), "nothing left of that drive"


def test_what_we_hold_is_never_replaced(folders: _Folders) -> None:
    folders.write(folders.master, **{"setup-runs.jsonl": "ours"})
    folders.write(folders.copies, **{"setup-runs.jsonl": "the copy"})
    folders.take_back()
    assert (folders.master / "setup-runs.jsonl").read_text("utf-8") == "ours"


def test_a_file_that_is_not_ours_is_never_taken(folders: _Folders) -> None:
    """Downloads is the person's own folder."""
    theirs = {
        "notes.txt": "",
        "Budget.jsonl": "",
        "drivesetup.pdf": "",
        "log.txt.bak": "",
    }
    folders.write(folders.copies, **theirs)
    assert folders.take_back() == log_copies.Done()
    assert folders.names(folders.copies) == sorted(theirs)


def test_a_link_is_not_followed_either_way(folders: _Folders, tmp_path: Path) -> None:
    secret = tmp_path / "secret"
    secret.write_text("theirs", encoding="utf-8")
    for folder in (folders.master, folders.copies):
        folder.mkdir(parents=True)
    (folders.copies / "log.txt").symlink_to(secret)
    assert folders.take_back() == log_copies.Done()
    (folders.master / "problems.txt").symlink_to(secret)
    assert folders.refresh() == log_copies.Done()


def test_a_copy_cut_short_is_never_taken_for_the_file(
    folders: _Folders, monkeypatch: pytest.MonkeyPatch
) -> None:
    folders.write(folders.copies, **{"log.txt": "all of it"})

    def full(_source: Path, target: Path) -> None:
        target.write_text("all", encoding="utf-8")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(log_copies.shutil, "copy2", full)
    done = folders.take_back()
    assert done.done == () and "No space left" in done.failed[0]
    assert folders.names(folders.master) == []
    assert (folders.copies / "log.txt").read_text("utf-8") == "all of it"


def test_a_downloads_that_cannot_be_written_is_said_once_and_no_more(
    folders: _Folders,
) -> None:
    folders.write(folders.master, **{"log.txt": "x"})
    folders.copies.parent.parent.mkdir(parents=True)
    folders.copies.parent.write_text("in the way", encoding="utf-8")
    assert folders.refresh().failed
    assert (folders.master / "log.txt").read_text("utf-8") == "x"


@given(st.text(max_size=40))
def test_any_name_gets_an_answer(name: str) -> None:
    assert log_copies.is_ours(name) in (True, False)
    assert not log_copies.is_ours(f"{name}/log.txt")


def test_a_closing_app_does_not_wait_for_a_stalled_disk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(log_copies, "refresh", lambda: time.sleep(1.0))
    began = time.monotonic()
    assert log_copies.refresh_within(0.05) is False
    assert time.monotonic() - began < 0.9


# --- the app's own start, in a home folder of its own ---------------------------------

_APP = """
import logging, shutil
from platterpus import crash_trace, log_copies, logging_setup, paths
logging_setup.configure_logging()
crash_trace.watch("Platterpus 9.9.9 (build test)")
log_copies.refresh_soon().join()
said = logging.getLogger("platterpus.test")
"""
_CLOSE = "\nlog_copies.refresh_within(log_copies.LAST_COPY_S)\n"


class _Home:
    def __init__(self, home: Path) -> None:
        home.mkdir()
        self.state = home / ".local/state/platterpus"
        self.output = home / "Downloads/output-platterpus"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")} | {
            "HOME": str(home),
            "PYTHONPATH": str(REPO / "src"),
        }

    def run(self, then: str) -> None:
        done = subprocess.run(
            [sys.executable, "-c", _APP + textwrap.dedent(then) + _CLOSE],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        assert done.returncode == 0, done.stderr

    def logs(self) -> tuple[str, str]:
        return (
            (self.state / "log.txt").read_text("utf-8"),
            (self.output / "logs/log.txt").read_text("utf-8"),
        )


def test_each_folder_deleted_with_the_app_closed_is_there_after_the_next_start(
    tmp_path: Path,
) -> None:
    home = _Home(tmp_path / "home")
    home.run("said.info('first run')")
    assert all("first run" in text for text in home.logs())

    shutil.rmtree(home.output)
    home.run("said.info('second run')")
    assert all("first run" in t and "second run" in t for t in home.logs())

    shutil.rmtree(home.state)  # taken back from the copies
    home.run("said.info('third run')")
    assert all("first run" in t and "third run" in t for t in home.logs())

    shutil.rmtree(home.state)
    shutil.rmtree(home.output)  # from nothing
    home.run("said.info('fourth run')")
    assert all("fourth run" in t and "first run" not in t for t in home.logs())


def test_each_folder_deleted_with_the_app_running_comes_back(tmp_path: Path) -> None:
    home = _Home(tmp_path / "home")
    home.run("""
        said.info("before")
        shutil.rmtree(paths.OUTPUT_DIR)
        said.info("after Downloads went")
        log_copies.refresh()
        shutil.rmtree(paths.LOG_DIR)
        said.info("after our own went")
        shutil.rmtree(paths.OUTPUT_DIR)
        shutil.rmtree(paths.LOG_DIR)
        said.info("after both went")
        said.error("and a problem")
    """)
    for text in home.logs():
        assert "after both went" in text and "and a problem" in text
    assert "and a problem" in (home.output / "logs/problems.txt").read_text("utf-8")


def test_the_running_app_writes_nothing_of_its_own_in_downloads(tmp_path: Path) -> None:
    """A Downloads folder that cannot be written must not cost a line of the log."""
    home = _Home(tmp_path / "home")
    (tmp_path / "home/Downloads").mkdir()
    home.output.write_text("a file where the folder should be", encoding="utf-8")
    home.run("said.warning('still logged')")
    assert "still logged" in (home.state / "log.txt").read_text("utf-8")
    assert "still logged" in (home.state / "problems.txt").read_text("utf-8")


def test_the_app_makes_the_copies_at_its_start_and_as_its_last_act() -> None:
    """The tests above call the two; this reads that `app` does, and in what order.

    After `crash_trace.watch`, so an earlier run's crash report is in the first copy,
    and after `exit_audit.audit`, which writes the log's last lines.
    """
    tree = ast.parse((REPO / "src/platterpus/app.py").read_text("utf-8"))
    calls = sorted(
        (node.lineno, ast.unparse(node.func))
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
    )
    order = [
        name
        for _line, name in calls
        if name.startswith("log_copies.")
        or name in ("crash_trace.watch", "exit_audit.audit")
    ]
    assert order == [
        "crash_trace.watch",
        "log_copies.refresh_soon",
        "exit_audit.audit",
        "log_copies.refresh_within",
    ]


def test_the_real_folders_are_two() -> None:
    assert not paths.LOG_DIR.is_relative_to(paths.OUTPUT_DIR)
    assert paths.LOG_COPIES_DIR.parent == paths.OUTPUT_DIR


def test_copies_the_person_cleared_stay_away_until_something_asks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """*Clean up old files* clears them; closing the app a moment later must not put
    them back (TASKS R509). The next file to send, or the next start, does."""
    master, copies = tmp_path / "state", tmp_path / "logs"
    master.mkdir()
    (master / "log.txt").write_text("lines", encoding="utf-8")
    monkeypatch.setattr(paths, "LOG_DIR", master)
    monkeypatch.setattr(paths, "LOG_COPIES_DIR", copies)
    log_copies.pause()
    assert log_copies.refresh_within(5)
    assert not copies.exists()
    log_copies.refresh()
    assert (copies / "log.txt").exists()
    (copies / "log.txt").unlink()
    assert log_copies.refresh_within(5)
    assert (copies / "log.txt").exists(), "it stayed paused after a copy was asked for"
