"""One folder for everything Platterpus makes, and the move into it (TASKS R442).

The owner, 2026-12-26: *"bundles, logs, etc, should all be in 1 location"*.
"""

from __future__ import annotations

import errno
import logging
import os
from pathlib import Path

import pytest

from platterpus import (
    logging_setup,
    old_places,
    paths,
    rip_records_folder,
    setup_runs,
    user_dirs,
)
from platterpus.deps import system_packages_marker
from platterpus.uiscript import section_history

# --- The one folder ---------------------------------------------------------


def test_what_is_for_a_person_is_in_the_one_folder_and_what_we_need_is_not() -> None:
    """TASKS R442, and R508: *"this folder should only be an output folder"*."""
    for place in (paths.LOG_COPIES_DIR, paths.SEND_DIR, paths.TESTS_DIR):
        assert place.is_relative_to(paths.OUTPUT_DIR), place
    assert paths.OUTPUT_DIR == paths.DOWNLOADS_DIR / "output-platterpus"
    # What the person picks, or the app needs, is NOT in a folder people empty.
    for place in (
        paths.CONFIG_DIR,
        paths.CONFIG_PATH,
        paths.DEFAULT_OUTPUT_DIR,
        paths.LOG_DIR,
        paths.LOG_PATH,
        paths.PROBLEM_LOG_PATH,
        rip_records_folder.rip_records_dir(),
        section_history.history_path(),
        setup_runs.history_path(),
    ):
        assert not place.is_relative_to(paths.DOWNLOADS_DIR), place
    assert system_packages_marker.MARKER_PATH.is_relative_to(paths.CONFIG_DIR)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", "Downloads"),
        ('XDG_DOWNLOAD_DIR="$HOME/Telechargements"\n', "Telechargements"),
        ('XDG_DOWNLOAD_DIR="$HOME/"\n', "Downloads"),  # switched off: never loose
        ('XDG_DESKTOP_DIR="$HOME/Bureau"\n', "Downloads"),
        ('XDG_DOWNLOAD_DIR="nonsense"\n', "Downloads"),
    ],
)
def test_downloads_is_where_the_desktop_says(
    tmp_path: Path, text: str, expected: str
) -> None:
    (tmp_path / "user-dirs.dirs").write_text(text, encoding="utf-8")
    home = tmp_path / "home"
    assert user_dirs.downloads_folder(tmp_path, home) == home / expected


def test_downloads_that_cannot_be_a_folder_falls_back_to_home(tmp_path: Path) -> None:
    """A plain file, or a link to a disk that is not plugged in."""
    (tmp_path / "Downloads").write_text("not a folder", encoding="utf-8")
    assert user_dirs.downloads_folder(tmp_path, tmp_path) == tmp_path
    (tmp_path / "Downloads").unlink()
    (tmp_path / "Downloads").symlink_to(tmp_path / "unplugged")
    assert user_dirs.downloads_folder(tmp_path, tmp_path) == tmp_path


# --- The move ---------------------------------------------------------------


def _old_folder(tmp_path: Path) -> Path:
    old = tmp_path / "old"
    old.mkdir()
    for name in ("log.txt", "log.txt.1", "drive-speed-history.jsonl"):
        (old / name).write_text(name, encoding="utf-8")
    return old


def test_the_log_and_its_histories_move_and_the_old_folder_goes(tmp_path: Path) -> None:
    old, new = _old_folder(tmp_path), tmp_path / "one" / "logs"
    done = old_places.bring_old_logs(old, new, tmp_path / "cfg" / "note.txt")
    assert (done.moved, done.left) == (3, ())
    assert sorted(p.name for p in new.iterdir()) == [
        "drive-speed-history.jsonl",
        "log.txt",
        "log.txt.1",
    ]
    assert not old.exists()
    assert "moved 3 file(s)" in done.line(old, new)
    # A second start finds nothing to do and says nothing.
    again = old_places.bring_old_logs(old, new, tmp_path / "cfg" / "note.txt")
    assert again.line(old, new) == ""


def test_a_name_already_taken_is_never_overwritten(tmp_path: Path) -> None:
    old, new = _old_folder(tmp_path), tmp_path / "logs"
    new.mkdir()
    (new / "log.txt").write_text("the newer log", encoding="utf-8")
    done = old_places.bring_old_logs(old, new, tmp_path / "note.txt")
    assert (new / "log.txt").read_text(encoding="utf-8") == "the newer log"
    assert (old / "log.txt").read_text(encoding="utf-8") == "log.txt"
    assert done.moved == 2 and len(done.left) == 1
    assert "log.txt" in done.line(old, new)


def test_sub_folders_stay_for_the_person_to_decide(tmp_path: Path) -> None:
    old = _old_folder(tmp_path)
    (old / "bundles").mkdir()
    (old / "bundles" / "platterpusReportbundle1.tar.gz").write_text("x")
    old_places.bring_old_logs(old, tmp_path / "logs", tmp_path / "note.txt")
    assert sorted(p.name for p in old.iterdir()) == ["bundles"]


def test_the_note_of_installed_packages_goes_with_the_settings(tmp_path: Path) -> None:
    """The uninstaller decides by it, and people empty Downloads."""
    old = _old_folder(tmp_path)
    (old / system_packages_marker.MARKER_NAME).write_text("podman\n")
    note = tmp_path / "cfg" / system_packages_marker.MARKER_NAME
    old_places.bring_old_logs(old, tmp_path / "logs", note)
    assert note.read_text(encoding="utf-8") == "podman\n"
    assert not (tmp_path / "logs" / note.name).exists()


def test_the_note_is_still_read_where_an_older_version_left_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`uninstall.sh` moves nothing, so it may meet the old place."""
    old = tmp_path / "old.txt"
    old.write_text("podman\n", encoding="utf-8")
    monkeypatch.setattr(system_packages_marker, "MARKER_PATH", tmp_path / "new.txt")
    monkeypatch.setattr(system_packages_marker, "OLD_MARKER_PATH", old)
    read = system_packages_marker.read_installed(tmp_path / "new.txt")
    assert list(read) == ["podman"]


def test_two_disks_are_a_copy_and_a_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old, new = _old_folder(tmp_path), tmp_path / "logs"

    held = {path.name: path.read_bytes() for path in old.iterdir()}
    rename = os.rename

    def across_disks(source: Path, target: Path) -> None:
        # Only between the two: on the new disk a rename works, as it does on a real one.
        if Path(source).is_relative_to(old):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        rename(source, target)

    monkeypatch.setattr(os, "rename", across_disks)
    done = old_places.bring_old_logs(old, new, tmp_path / "note.txt")
    assert done.moved == 3 and not old.exists()
    assert {path.name: path.read_bytes() for path in new.iterdir()} == held


def test_a_move_that_fails_is_said_and_never_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = _old_folder(tmp_path)

    def refused(_source: object, _target: object) -> None:
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(os, "rename", refused)
    done = old_places.bring_old_logs(old, tmp_path / "logs", tmp_path / "note.txt")
    assert done.moved == 0 and len(done.left) == 3
    assert "is not allowed to write there" in done.line(old, tmp_path / "logs")
    assert (old / "log.txt").exists()


# --- Logging starts, moved log or none --------------------------------------


@pytest.fixture()
def fresh_root(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]  # a generator fixture
    """The root logger as a new process has it, put back afterwards."""
    root = logging.getLogger()
    before = list(root.handlers)
    level = root.level
    held = {
        name: root.__dict__.pop(name)
        for name in list(root.__dict__)
        if name.startswith("_platterpus")
    }
    root.handlers = []
    yield root
    for handler in root.handlers:
        handler.close()
    for name in [n for n in root.__dict__ if n.startswith("_platterpus")]:
        del root.__dict__[name]
    root.__dict__.update(held)
    root.handlers = before
    root.setLevel(level)


def _point_logging_at(
    monkeypatch: pytest.MonkeyPatch, old: Path, new: Path, note: Path
) -> None:
    monkeypatch.setattr(logging_setup, "LOG_DIR", new)
    monkeypatch.setattr(logging_setup, "LOG_PATH", new / "log.txt")
    # Its own as well: the suite's is shared, and a log another test left in it is taken
    # back at the start, before the old folder's (three CI jobs, 2026-12-28).
    monkeypatch.setattr(logging_setup, "LOG_COPIES_DIR", new.with_name("copies"))
    monkeypatch.setattr(logging_setup, "OLD_LOG_DIR", old)
    monkeypatch.setattr(paths, "OLD_LOG_DIR", old)
    monkeypatch.setattr(old_places.bring_old_logs, "__defaults__", (None, None, note))


def test_the_history_goes_on_in_the_moved_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fresh_root: logging.Logger
) -> None:
    old, new = _old_folder(tmp_path), tmp_path / "logs"
    _point_logging_at(monkeypatch, old, new, tmp_path / "note.txt")
    logging_setup.configure_logging()
    text = (new / "log.txt").read_text(encoding="utf-8")
    assert text.startswith("log.txt"), "the old log's lines come first"
    assert "moved 3 file(s) from the old log folder" in text


def test_a_log_that_cannot_be_written_does_not_stop_the_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fresh_root: logging.Logger,
    capsys: pytest.CaptureFixture[str],
) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("a file where the folder should be", encoding="utf-8")
    _point_logging_at(
        monkeypatch, tmp_path / "none", blocked / "logs", tmp_path / "note.txt"
    )
    logging_setup.configure_logging()
    logging_setup.set_debug_logging(True)  # must not need the file either
    assert "no log file" in capsys.readouterr().err


# --- cyanrip's loose records leave the music folder -------------------------


def test_the_records_leave_the_music_folder_and_nothing_else_does(
    tmp_path: Path,
) -> None:
    music, folder = tmp_path / "rips", tmp_path / "riprecords"
    music.mkdir()
    record = music / "cyanrip-diagnostics-20261226T010203Z.json"
    record.write_text("{}", encoding="utf-8")
    (music / "cover.txt").write_text("theirs", encoding="utf-8")
    filed = rip_records_folder.file_away([record, music / "gone.json"], folder)
    assert filed == [folder / record.name]
    assert sorted(p.name for p in music.iterdir()) == ["cover.txt"]


def test_a_record_already_filed_is_left_where_it_is(tmp_path: Path) -> None:
    folder = tmp_path / "riprecords"
    folder.mkdir()
    record = tmp_path / "r.json"
    record.write_text("second", encoding="utf-8")
    (folder / "r.json").write_text("first", encoding="utf-8")
    assert rip_records_folder.file_away([record], folder) == []
    assert record.read_text(encoding="utf-8") == "second"
    assert (folder / "r.json").read_text(encoding="utf-8") == "first"


def test_filing_never_raises(tmp_path: Path) -> None:
    record = tmp_path / "r.json"
    record.write_text("x", encoding="utf-8")
    blocked = tmp_path / "file"
    blocked.write_text("x", encoding="utf-8")
    assert rip_records_folder.file_away([record], blocked / "in") == []
    assert record.exists()
