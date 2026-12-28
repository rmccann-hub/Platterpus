"""The log of problems alone, and a log that is made again when it is deleted (R462)."""

from __future__ import annotations

import logging
import os
import shutil
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest

from platterpus import log_copies, log_files, problem_log
from platterpus.log_files import LogFile


class _Problems:
    """The problem log on its own logger, in a folder of the test's."""

    def __init__(self, root: Path) -> None:
        self.path = root / "state" / "platterpus" / "problems.txt"
        self.copy = root / "Downloads" / "output-platterpus" / "logs" / "problems.txt"
        self.log = logging.getLogger("platterpus.test.problem_log")
        self.log.propagate = False
        self.log.setLevel(logging.DEBUG)
        self.said: str = ""

    def open(self) -> None:
        self.close()
        handler, self.said = problem_log.open_log(
            self.path,
            self.copy,
            banner="──── Platterpus 9.9.9 ────",
            formatter=logging.Formatter("%(levelname)s %(message)s"),
        )
        if handler is not None:
            self.log.addHandler(handler)

    def close(self) -> None:
        for handler in list(self.log.handlers):
            self.log.removeHandler(handler)
            handler.close()

    def text(self) -> str:
        return self.path.read_text("utf-8")


@pytest.fixture
def problems(tmp_path: Path) -> Iterator[_Problems]:
    logs = _Problems(tmp_path)
    logs.open()
    yield logs
    logs.close()


def test_a_problem_is_in_it_and_an_ordinary_line_is_not(problems: _Problems) -> None:
    problems.log.info("an ordinary line")
    problems.log.warning("a warning")
    try:
        raise ValueError("the reason")
    except ValueError:
        problems.log.exception("a crash")
    text = problems.text()
    assert "Platterpus 9.9.9" in text
    assert "WARNING a warning" in text
    assert "ERROR a crash" in text and "ValueError: the reason" in text
    assert "INFO" not in text


def test_a_run_with_no_problem_adds_nothing(problems: _Problems) -> None:
    problems.log.info("an ordinary line")
    assert problems.text() == ""
    problems.log.warning("a warning")
    problems.log.warning("another")
    assert problems.text().count("Platterpus 9.9.9") == 1
    assert problems.text().startswith("──── Platterpus 9.9.9")


def test_deleted_while_the_app_runs_it_comes_back_from_its_copy(
    problems: _Problems,
) -> None:
    problems.log.error("before")
    log_copies.refresh(problems.path.parent, problems.copy.parent)
    shutil.rmtree(problems.path.parents[1])
    problems.log.error("after")
    text = problems.text()
    assert text.count("ERROR before") == 1 and text.count("ERROR after") == 1
    assert "brought back from" in text


def test_with_no_copy_it_begins_again(problems: _Problems) -> None:
    problems.log.error("before")
    shutil.rmtree(problems.path.parents[1])
    problems.log.error("after")
    assert "ERROR after" in problems.text() and "begun again" in problems.text()


def test_a_folder_moved_to_the_trash_counts_as_deleted(
    problems: _Problems, tmp_path: Path
) -> None:
    """The open file still has a name there, so only the missing path gives it away."""
    problems.log.error("before")
    os.rename(problems.path.parent, tmp_path / "Trash")
    problems.log.error("after")
    assert "ERROR after" in problems.text()
    assert "ERROR after" not in (tmp_path / "Trash/problems.txt").read_text("utf-8")


def test_one_that_cannot_be_opened_does_not_stop_the_app(tmp_path: Path) -> None:
    logs = _Problems(tmp_path)
    logs.path.parent.parent.mkdir(parents=True)
    logs.path.parent.write_text("a file where the folder should be", encoding="utf-8")
    logs.open()
    logs.log.error("a problem")
    assert logs.log.handlers == []
    assert "could not be opened" in logs.said


def test_a_file_that_cannot_come_back_is_quiet_and_tried_again(
    problems: _Problems, capsys: pytest.CaptureFixture[str]
) -> None:
    """Not a traceback on the terminal for every record, and not for ever."""
    folder = problems.path.parent
    shutil.rmtree(folder)
    folder.write_text("in the way", encoding="utf-8")
    problems.log.error("while it is in the way")
    assert capsys.readouterr().err == ""
    folder.unlink()
    problems.log.error("after")
    assert "ERROR after" in problems.text()


def test_the_folder_is_for_its_owner_alone(problems: _Problems) -> None:
    assert stat.S_IMODE(problems.path.parent.stat().st_mode) == 0o700


def test_it_stays_small(problems: _Problems, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(problem_log, "MAX_BYTES", 2_000)
    problems.open()
    for number in range(400):
        problems.log.warning("a warning that repeats, number %d", number)
    names = sorted(p.name for p in problems.path.parent.iterdir())
    assert names == [
        "problems.txt",
        *(f"problems.txt.{n}" for n in range(1, problem_log.BACKUPS + 1)),
    ]
    assert "number 399" in problems.text()


def test_a_log_let_go_of_stays_away(tmp_path: Path) -> None:
    """The uninstaller's case: the folder must not be back after it was removed."""
    root = logging.getLogger()
    inside = LogFile(tmp_path / "ours/logs/log.txt", banner="b", max_bytes=0, backups=0)
    outside = LogFile(tmp_path / "other/log.txt", banner="b", max_bytes=0, backups=0)
    root.addHandler(inside)
    root.addHandler(outside)
    try:
        assert log_files.let_go(tmp_path / "ours") == 1
        shutil.rmtree(tmp_path / "ours")
        logging.getLogger("platterpus.test").error("the uninstall is done")
        assert not (tmp_path / "ours").exists()
        assert "the uninstall is done" in outside.path.read_text("utf-8")
    finally:
        for handler in (inside, outside):
            root.removeHandler(handler)
            handler.close()


def test_the_uninstaller_lets_go_before_it_removes(tmp_path: Path) -> None:
    from platterpus.deps import host_teardown

    root = logging.getLogger()
    ours = LogFile(tmp_path / "ours/problems.txt", banner="b", max_bytes=0, backups=0)
    root.addHandler(ours)
    try:
        host_teardown._default_remove_tree(tmp_path / "ours")
        logging.getLogger("platterpus.test").error("said after the removal")
        assert not (tmp_path / "ours").exists()
    finally:
        root.removeHandler(ours)
        ours.close()


def test_the_bundles_take_it(tmp_path: Path) -> None:
    from platterpus.evidence_bundle import ALLOWED_SUFFIXES, _name_is_allowed
    from platterpus.test_session import plan_session, session_sources

    logs = tmp_path / "logs"
    logs.mkdir()
    for name in ("log.txt", "problems.txt", "problems.txt.1"):
        (logs / name).write_text("x", encoding="utf-8")
        assert _name_is_allowed(logs / name, ALLOWED_SUFFIXES)[0], name
    layout = plan_session(output=tmp_path / "out", stamp="20261227T000000Z")
    sources = session_sources(layout, log_path=logs / "log.txt")
    assert {logs / "problems.txt", logs / "problems.txt.1"} <= set(sources)


# --- a log must never keep the app from starting, or a folder from going ---------------


def _refuses(under: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Looking at anything under ``under`` fails as it does for a folder that belongs
    to someone else. A test run as root is refused nothing, so the look is what fails:
    `Path.exists` and `Path.is_file` before Python 3.14 pass the error on."""

    def look(name: str) -> object:
        real = getattr(Path, name)

        def asked(self: Path, *args: object, **kwargs: object) -> object:
            if self.is_relative_to(under):
                raise PermissionError(13, "Permission denied", str(self))
            return real(self, *args, **kwargs)

        return asked

    for name in ("exists", "is_file", "is_dir", "open", "mkdir", "stat"):
        monkeypatch.setattr(Path, name, look(name))


def test_a_folder_we_may_not_look_into_does_not_stop_the_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R481: one start as root left such a folder, and the app of the person it
    belongs to then ended before it had a window, with a traceback on no terminal."""
    logs = _Problems(tmp_path)
    for closed_to_us in (tmp_path / "state", tmp_path / "Downloads"):
        closed_to_us.mkdir()
        with monkeypatch.context() as patch:
            _refuses(closed_to_us, patch)
            # Named folders, so the test reaches both of the app's own first steps.
            back = log_copies.take_back(logs.path.parent, logs.copy.parent)
            made = log_copies.refresh(logs.path.parent, logs.copy.parent)
            logs.open()
        logs.close()
        assert back.done == () and made.done == ()
        assert ("could not be opened" in logs.said) == (closed_to_us.name == "state")


def test_settings_we_may_not_look_at_do_not_stop_the_app_either(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same mistake, one step later in the same start."""
    from platterpus import config

    folder = tmp_path / "config" / "platterpus"
    monkeypatch.setattr(config, "CONFIG_PATH", folder / "config.toml")
    _refuses(folder, monkeypatch)
    assert config.load() == config.Config()
    assert [reset.field for reset in config.take_load_resets()] == ["(whole file)"]


def _log_in(folder: Path) -> LogFile:
    handler = LogFile(folder / "log.txt", banner="b", max_bytes=0, backups=0)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logging.getLogger().addHandler(handler)
    return handler


def test_a_full_disk_does_not_keep_the_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R482: the last bytes could not be written, so the uninstall failed."""
    from platterpus.deps import host_teardown

    ours = _log_in(tmp_path / "ours")
    try:

        def full(_self: object) -> None:
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(logging.FileHandler, "close", full)
        host_teardown._default_remove_tree(tmp_path / "ours")
        assert not (tmp_path / "ours").exists()
    finally:
        monkeypatch.undo()
        logging.getLogger().removeHandler(ours)
        ours.close()


def test_a_folder_that_stays_has_the_reason_in_its_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The log was closed for good before the removal failed, so it never said why."""
    from platterpus.deps import host_teardown

    ours = _log_in(tmp_path / "ours")

    def refuse(_path: Path) -> None:
        raise OSError(16, "Device or resource busy")

    monkeypatch.setattr(host_teardown.shutil, "rmtree", refuse)
    try:
        with pytest.raises(OSError, match="busy"):
            host_teardown._default_remove_tree(tmp_path / "ours")
        logging.getLogger("platterpus.test").error("uninstall: failed: busy")
        text = ours.path.read_text("utf-8")
        assert "uninstall: failed: busy" in text
        assert "was deleted while" not in text, "it was not"
    finally:
        logging.getLogger().removeHandler(ours)
        ours.close()


def test_a_log_that_cannot_be_moved_aside_goes_on_in_the_full_file(
    problems: _Problems, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read-only folder refuses the move and not the writing. Each record was lost,
    and left a line that said the file had been deleted."""
    monkeypatch.setattr(problem_log, "MAX_BYTES", 200)
    problems.open()

    def refuse(*_args: object) -> None:
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr("logging.handlers.os.rename", refuse)
    for number in range(20):
        problems.log.warning("a warning that repeats, number %d", number)
    text = problems.text()
    assert all(f"number {n}\n" in text for n in range(20))
    assert "was deleted while" not in text
