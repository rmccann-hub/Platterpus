"""The log of problems is in two places, and losing one does not lose it (R462)."""

from __future__ import annotations

import logging
import os
import shutil
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest

from platterpus import log_files, problem_log
from platterpus.log_files import LogFile


class _Both:
    """The two problem logs on their own logger, in a folder of the test's."""

    def __init__(self, root: Path) -> None:
        self.standard = root / "state" / "platterpus" / "problems.txt"
        self.copy = root / "Downloads" / "output-platterpus" / "logs" / "problems.txt"
        self.log = logging.getLogger("platterpus.test.problem_log")
        self.log.propagate = False
        self.log.setLevel(logging.DEBUG)
        self.said: list[str] = []

    def open(self) -> None:
        self.close()
        handlers, self.said = problem_log.open_logs(
            self.standard,
            self.copy,
            banner="──── Platterpus 9.9.9 ────",
            formatter=logging.Formatter("%(levelname)s %(message)s"),
        )
        for handler in handlers:
            self.log.addHandler(handler)

    def close(self) -> None:
        for handler in list(self.log.handlers):
            self.log.removeHandler(handler)
            handler.close()

    def texts(self) -> tuple[str, str]:
        return self.standard.read_text("utf-8"), self.copy.read_text("utf-8")


@pytest.fixture
def both(tmp_path: Path) -> Iterator[_Both]:
    logs = _Both(tmp_path)
    logs.open()
    yield logs
    logs.close()


def test_a_problem_is_in_both_places_and_an_ordinary_line_in_neither(
    both: _Both,
) -> None:
    both.log.info("an ordinary line")
    both.log.warning("a warning")
    try:
        raise ValueError("the reason")
    except ValueError:
        both.log.exception("a crash")
    for text in both.texts():
        assert "Platterpus 9.9.9" in text
        assert "WARNING a warning" in text
        assert "ERROR a crash" in text and "ValueError: the reason" in text
        assert "INFO" not in text


def test_a_run_with_no_problem_adds_nothing(both: _Both) -> None:
    both.log.info("an ordinary line")
    assert both.texts() == ("", "")
    both.log.warning("a warning")
    both.log.warning("another")
    for text in both.texts():
        assert text.count("Platterpus 9.9.9") == 1
        assert text.startswith("──── Platterpus 9.9.9")


def test_deleting_the_downloads_folder_loses_nothing(both: _Both) -> None:
    """The owner's case, 2026-12-27, with the app running and then started again."""
    both.log.error("before")
    shutil.rmtree(both.copy.parents[2])  # Downloads itself
    assert "ERROR before" in both.standard.read_text("utf-8")

    both.log.error("after")
    for text in both.texts():
        assert text.count("ERROR before") == 1
        assert text.count("ERROR after") == 1
    assert "brought back from" in both.copy.read_text("utf-8")

    both.close()
    shutil.rmtree(both.copy.parents[2])
    both.open()
    assert "ERROR before" in both.copy.read_text("utf-8")
    assert any("was missing; made again" in line for line in both.said)


def test_the_standard_one_comes_back_from_the_copy(both: _Both) -> None:
    both.log.error("before")
    both.close()
    shutil.rmtree(both.standard.parent)
    both.open()
    assert "ERROR before" in both.standard.read_text("utf-8")


def test_a_folder_moved_to_the_trash_counts_as_deleted(
    both: _Both, tmp_path: Path
) -> None:
    """The open file still has a name there, so only the missing path gives it away."""
    both.log.error("before")
    os.rename(both.copy.parents[1], tmp_path / "Trash")
    both.log.error("after")
    assert "ERROR after" in both.copy.read_text("utf-8")
    assert "ERROR after" not in (tmp_path / "Trash/logs/problems.txt").read_text(
        "utf-8"
    )


def test_the_backups_come_back_only_with_the_file(both: _Both) -> None:
    both.close()
    for path in (both.standard, both.copy):
        path.with_name("problems.txt.1").write_text("older", encoding="utf-8")
    copy_backup = both.copy.with_name("problems.txt.1")

    copy_backup.unlink()  # removed on its own: on purpose
    both.open()
    assert not copy_backup.exists()

    both.close()
    shutil.rmtree(both.copy.parent)  # the whole folder: not on purpose
    both.open()
    assert copy_backup.read_text("utf-8") == "older"


@pytest.mark.parametrize("broken", ["standard", "copy"])
def test_one_that_cannot_be_opened_leaves_the_other(
    tmp_path: Path, broken: str
) -> None:
    both = _Both(tmp_path)
    folder: Path = getattr(both, broken).parent
    folder.parent.mkdir(parents=True)
    folder.write_text("a file where the folder should be", encoding="utf-8")
    both.open()
    try:
        both.log.error("a problem")
        other = both.copy if broken == "standard" else both.standard
        assert "ERROR a problem" in other.read_text("utf-8")
        assert any("could not be opened" in line for line in both.said)
    finally:
        both.close()


def test_a_file_that_cannot_come_back_is_quiet_and_tried_again(
    both: _Both, capsys: pytest.CaptureFixture[str]
) -> None:
    """Not a traceback on the terminal for every record, and not for ever."""
    logs = both.copy.parent
    shutil.rmtree(logs)
    logs.write_text("in the way", encoding="utf-8")
    both.log.error("while it is in the way")
    assert capsys.readouterr().err == ""
    logs.unlink()
    both.log.error("after")
    text = both.copy.read_text("utf-8")
    assert "while it is in the way" in text, "the other log had it, so it comes back"
    assert "ERROR after" in text


def test_the_standard_folder_is_for_its_owner_alone(both: _Both) -> None:
    assert stat.S_IMODE(both.standard.parent.stat().st_mode) == 0o700


def test_each_place_stays_small(both: _Both, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(problem_log, "MAX_BYTES", 2_000)
    both.open()
    for number in range(400):
        both.log.warning("a warning that repeats, number %d", number)
    for path in (both.standard, both.copy):
        names = sorted(p.name for p in path.parent.iterdir())
        assert names == [
            "problems.txt",
            *(f"problems.txt.{n}" for n in range(1, problem_log.BACKUPS + 1)),
        ]
        assert "number 399" in path.read_text("utf-8")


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


@pytest.mark.parametrize("closed_to_us", ["state", "Downloads"])
def test_a_folder_we_may_not_look_into_leaves_the_other_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, closed_to_us: str
) -> None:
    """TASKS R481: one start as root left such a folder, and the app of the person it
    belongs to then ended before it had a window, with a traceback on no terminal."""
    logs = _Both(tmp_path)
    (tmp_path / closed_to_us).mkdir()
    _refuses(tmp_path / closed_to_us, monkeypatch)
    # The handler opens its file by name, which root is allowed: refuse that too.
    real_open = logging.FileHandler._open

    def _open(self: logging.FileHandler) -> object:
        if Path(self.baseFilename).is_relative_to(tmp_path / closed_to_us):
            raise PermissionError(13, "Permission denied", self.baseFilename)
        return real_open(self)

    monkeypatch.setattr(logging.FileHandler, "_open", _open)
    logs.open()
    logs.log.error("said anyway")
    monkeypatch.undo()
    logs.close()
    kept = logs.copy if closed_to_us == "state" else logs.standard
    assert "said anyway" in kept.read_text("utf-8")
    assert any("could not be opened" in line for line in logs.said)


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
    both: _Both, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read-only folder refuses the move and not the writing. Each record was lost,
    and left a line that said the file had been deleted."""
    monkeypatch.setattr(problem_log, "MAX_BYTES", 200)
    both.open()

    def refuse(*_args: object) -> None:
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr("logging.handlers.os.rename", refuse)
    for number in range(20):
        both.log.warning("a warning that repeats, number %d", number)
    for text in both.texts():
        assert all(f"number {n}\n" in text for n in range(20))
        assert "was deleted while" not in text
