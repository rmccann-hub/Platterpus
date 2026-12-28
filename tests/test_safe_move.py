# SPDX-License-Identifier: GPL-3.0-only
"""A move between two disks leaves the album whole in one place (TASKS R517).

Found on 0.7.144's code by an outside read and reproduced on a 3 MB disk: a library disk
that filled up kept half of the album under the album's own name, a second try made
``Album (2)`` out of empty files, and the reason shown was Python's list of tuples.
"""

from __future__ import annotations

import ast
import errno
import os
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from platterpus import safe_move
from platterpus.library_move import move_album_folder

_SRC = Path(__file__).resolve().parents[1] / "src" / "platterpus"
_FILES = {"CD 1/01.flac": b"one" * 700_000, "CD 1/02.flac": b"two", "Album.log": b"log"}


@pytest.fixture
def album(tmp_path: Path) -> Path:
    folder = tmp_path / "out" / "Artist - Album"
    (folder / "CD 1").mkdir(parents=True)
    for name, data in _FILES.items():
        (folder / name).write_bytes(data)
    return folder


@pytest.fixture
def two_disks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A library whose disk is not the one the rips are on: a rename there is refused."""
    library = tmp_path / "library"
    library.mkdir()
    real = os.rename

    def rename(source: object, target: object) -> None:
        inside = [Path(str(p)).is_relative_to(library) for p in (source, target)]
        if inside[0] != inside[1]:
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))
        real(str(source), str(target))

    monkeypatch.setattr(os, "rename", rename)
    return library


def _whole(folder: Path) -> bool:
    held = {
        str((Path(below) / name).relative_to(folder)): (Path(below) / name).read_bytes()
        for below, _folders, names in os.walk(folder)
        for name in names
    }
    return held == _FILES


def test_an_album_goes_to_a_library_on_another_disk(
    album: Path, two_disks: Path
) -> None:
    os.utime(album / "Album.log", (1_000_000, 1_000_000))
    result = move_album_folder(album, two_disks)
    assert result.ok and result.left == ""
    assert _whole(two_disks / album.name) and not album.exists()
    assert (two_disks / album.name / "Album.log").stat().st_mtime == 1_000_000
    assert [p.name for p in two_disks.iterdir()] == [album.name], "nothing hidden left"


def test_two_real_disks(album: Path) -> None:
    """The same with nothing stood in for, where this machine has a second one."""
    other = Path("/dev/shm")
    if not other.is_dir() or other.stat().st_dev == album.stat().st_dev:
        pytest.skip("this machine has no second filesystem to write to")
    with tempfile.TemporaryDirectory(dir=other) as folder:
        result = move_album_folder(album, Path(folder))
        assert result.ok and not album.exists()
        assert _whole(Path(folder) / album.name)


def _fails_at(name: str, number: int) -> Callable[[object, int], None]:
    """``os.fsync`` that finds the disk full once the file ``name`` is written."""
    real = os.fsync

    def fsync(handle: int) -> None:
        if Path(os.readlink(f"/proc/self/fd/{handle}")).name == name:
            raise OSError(number, os.strerror(number))
        real(handle)

    return fsync  # type: ignore[return-value]  # the one argument is all it gets


@pytest.mark.parametrize(
    ("number", "words"),
    [
        (errno.ENOSPC, "the disk is full"),
        (errno.EIO, "the disk could not be read or written"),
        (errno.EACCES, "Platterpus is not allowed to write there"),
        (errno.ENOTCONN, "the network folder is no longer connected"),
        (errno.EMFILE, "Too many open files"),
    ],
)
def test_a_copy_that_fails_leaves_nothing_and_says_why(
    album: Path,
    two_disks: Path,
    monkeypatch: pytest.MonkeyPatch,
    number: int,
    words: str,
) -> None:
    monkeypatch.setattr(os, "fsync", _fails_at("02.flac", number))
    for _attempt in range(2):
        result = move_album_folder(album, two_disks)
        assert (result.ok, result.message) == (False, words)
        assert _whole(album) and list(two_disks.iterdir()) == []


def test_too_little_room_is_said_before_the_copy(
    album: Path, two_disks: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    room = shutil.disk_usage(two_disks)._replace(free=1_000_000)
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: room)
    result = move_album_folder(album, two_disks)
    assert result.message == "that disk has 1 MB free and 2 MB is needed"
    assert _whole(album) and list(two_disks.iterdir()) == []


def test_a_copy_that_came_out_different_is_not_kept(
    album: Path, two_disks: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = os.fsync

    def fsync(handle: int) -> None:
        real(handle)
        path = Path(os.readlink(f"/proc/self/fd/{handle}"))
        if path.name == "01.flac":  # the disk changed one byte
            with path.open("r+b") as again:
                again.seek(1_500_000)
                again.write(b"!")

    monkeypatch.setattr(os, "fsync", fsync)
    result = move_album_folder(album, two_disks)
    assert result.message == "the copy of 01.flac came out different"
    assert _whole(album) and list(two_disks.iterdir()) == []


@pytest.mark.parametrize("pieces", [0, 1, 3, 5])
def test_a_stop_in_the_middle_leaves_the_album_where_it_was(
    album: Path, two_disks: Path, pieces: int
) -> None:
    asked: list[None] = []

    def stop() -> bool:
        asked.append(None)
        return len(asked) > pieces

    result = move_album_folder(album, two_disks, stop=stop)
    assert not result.ok and result.message == "it was stopped"
    assert _whole(album) and list(two_disks.iterdir()) == []


def test_a_file_that_changed_or_came_during_the_copy_is_never_deleted(
    album: Path, two_disks: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = safe_move._delete_original

    def late(source: Path, *rest: object) -> str:
        (album / "Album.log").write_bytes(b"a later log")
        (album / "CD 1" / "note.txt").write_text("written meanwhile")
        return real(source, *rest)  # type: ignore[arg-type]  # handed on as it came

    monkeypatch.setattr(safe_move, "_delete_original", late)
    result = move_album_folder(album, two_disks)
    assert result.ok and _whole(two_disks / album.name)
    assert result.left == "Album.log has changed since it was copied"
    assert sorted(p.name for p in album.rglob("*") if p.is_file()) == [
        "Album.log",
        "note.txt",
    ]


def test_an_original_that_cannot_be_deleted_is_said_and_the_move_stands(
    album: Path, two_disks: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unlink(self: Path, missing_ok: bool = False) -> None:
        raise PermissionError(errno.EACCES, "Permission denied", str(self))

    monkeypatch.setattr(Path, "unlink", unlink)
    result = move_album_folder(album, two_disks)
    assert result.ok and _whole(two_disks / album.name) and _whole(album)
    assert "not allowed" in result.left


def test_links_and_empty_folders_are_kept(album: Path, two_disks: Path) -> None:
    (album / "cover.jpg").symlink_to("CD 1/01.flac")
    (album / "more").symlink_to("CD 1")
    (album / "empty").mkdir()
    assert move_album_folder(album, two_disks).ok
    there = two_disks / album.name
    assert os.readlink(there / "cover.jpg") == "CD 1/01.flac"
    assert os.readlink(there / "more") == "CD 1" and (there / "empty").is_dir()
    assert not album.exists()


def test_only_an_old_hidden_folder_of_ours_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ours = tmp_path / f"{safe_move.WORK_PREFIX}abc" / "copy"
    ours.mkdir(parents=True)
    (ours / "01.flac").write_bytes(b"half")
    (tmp_path / ".another program's").mkdir()
    (tmp_path / "Album").mkdir()
    assert safe_move.remove_leftovers(tmp_path) == 0, "it may be another computer's"
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 2 * 3600)
    assert safe_move.remove_leftovers(tmp_path) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        ".another program's",
        "Album",
    ]


def test_one_file_is_moved_the_same_way_and_replaces_one(
    tmp_path: Path, two_disks: Path
) -> None:
    """As the app itself is, from Downloads to the applications folder."""
    app = tmp_path / "app.AppImage"
    app.write_bytes(b"new")
    app.chmod(0o755)
    target = two_disks / "app.AppImage"
    target.write_bytes(b"old")
    assert safe_move.move(app, target) == ""
    assert target.read_bytes() == b"new" and target.stat().st_mode & 0o777 == 0o755
    assert not app.exists() and list(two_disks.iterdir()) == [target]


def test_nothing_else_moves_a_file_between_disks_by_hand() -> None:
    """``shutil.move`` leaves a part of a file under its new name when it fails."""
    found, read = [], 0
    for folder, _below, names in os.walk(_SRC):
        for name in names:
            if not name.endswith(".py"):
                continue
            read += 1
            for node in ast.walk(ast.parse((Path(folder) / name).read_text("utf-8"))):
                if (
                    isinstance(node, ast.Attribute)
                    and node.attr == "move"
                    and isinstance(node.value, ast.Name)
                    and node.value.id == "shutil"
                ):
                    found.append(f"{name}:{node.lineno}")
    assert read > 300, "floor: the sweep read the package"
    assert found == []
