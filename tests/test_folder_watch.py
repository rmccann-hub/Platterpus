"""A folder held open can say where it went (`folder_watch`, TASKS R436).

Real folders on a real disk, moved and deleted the way a file manager does it:
the module's whole claim is about what the kernel answers, so nothing is faked
but the one answer no test can provoke (a folder gone nobody knows where).
"""

from __future__ import annotations

import gc
import os
import shutil
from pathlib import Path

import pytest

from platterpus import folder_watch
from platterpus.folder_watch import (
    DELETED,
    GONE,
    MOVED,
    NOT_DETERMINED,
    PRESENT,
    FolderFate,
    FolderWatch,
    left_sentence,
)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    made = tmp_path / "session" / "evidence"
    made.mkdir(parents=True)
    return made


def test_a_folder_in_its_place_is_present(folder: Path) -> None:
    fate = FolderWatch(folder).fate()
    assert fate == FolderFate(PRESENT) and not fate.left


def test_a_folder_moved_by_its_parent_is_found(folder: Path, tmp_path: Path) -> None:
    """The run of 2026-12-26: the SESSION folder left, not the one watched."""
    watch = FolderWatch(folder)
    trash = tmp_path / "Trash" / "files"
    trash.mkdir(parents=True)
    folder.parent.rename(trash / "session")
    fate = watch.fate()
    assert fate == FolderFate(MOVED, trash / "session" / "evidence") and fate.left


def test_a_new_folder_with_the_old_name_does_not_hide_the_move(
    folder: Path, tmp_path: Path
) -> None:
    """The next rip makes its output folder again within minutes; the name being
    there is not the folder being there."""
    watch = FolderWatch(folder)
    folder.rename(tmp_path / "elsewhere")
    folder.mkdir()
    assert watch.fate() == FolderFate(MOVED, tmp_path / "elsewhere")


def test_a_deleted_folder_reads_as_deleted(folder: Path) -> None:
    watch = FolderWatch(folder)
    shutil.rmtree(folder.parent)
    assert watch.fate() == FolderFate(DELETED)


def test_deleted_and_made_again_is_still_deleted(folder: Path) -> None:
    watch = FolderWatch(folder)
    shutil.rmtree(folder)
    folder.mkdir()
    assert watch.fate().state == DELETED


def test_whereabouts_follows_a_second_move(folder: Path, tmp_path: Path) -> None:
    watch = FolderWatch(folder)
    folder.rename(tmp_path / "first")
    (tmp_path / "first").rename(tmp_path / "second")
    assert watch.whereabouts() == FolderFate(MOVED, tmp_path / "second")


def test_a_name_that_leads_to_another_folder_is_not_believed(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The kernel's answer is checked: a name is where the folder is only when it
    leads back to the same folder."""
    watch = FolderWatch(folder)
    other = tmp_path / "other"
    other.mkdir()
    folder.rename(tmp_path / "elsewhere")
    monkeypatch.setattr(folder_watch.os, "readlink", lambda _p: str(other))
    assert watch.fate() == FolderFate(GONE)


def test_a_look_that_cannot_be_made_is_not_a_departure(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    watch = FolderWatch(folder)

    def refuse(_path: object) -> os.stat_result:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(folder_watch.os, "stat", refuse)
    fate = watch.fate()
    assert fate == FolderFate(NOT_DETERMINED) and not fate.left


def test_a_folder_that_is_not_there_is_not_held(tmp_path: Path) -> None:
    watch = FolderWatch(tmp_path / "never")
    assert not watch.holding and watch.fate() == FolderFate(NOT_DETERMINED)
    watch.close()  # safe on one that never opened


def test_no_handle_is_left_open(folder: Path) -> None:
    """Closed by hand, twice, or never: the handle goes either way."""

    def held() -> int:
        links = (f"/proc/self/fd/{n}" for n in os.listdir("/proc/self/fd"))
        return sum(os.path.lexists(p) and os.readlink(p) == str(folder) for p in links)

    watch = FolderWatch(folder)
    assert held() == 1, "the count below could not have seen a leak"
    watch.close()
    watch.close()
    assert held() == 0 and not watch.holding
    forgotten = FolderWatch(folder)
    assert held() == 1
    del forgotten
    gc.collect()
    assert held() == 0


def test_what_a_person_is_told(tmp_path: Path) -> None:
    folder, there = tmp_path / "rips", tmp_path / "Trash" / "rips"
    moved = left_sentence(folder, FolderFate(MOVED, there))
    assert str(there) in moved and "This rip is there." in moved
    assert "are gone" in left_sentence(folder, FolderFate(DELETED))
    assert "could not be found out" in left_sentence(folder, FolderFate(GONE))
    for state in (PRESENT, NOT_DETERMINED):
        assert left_sentence(folder, FolderFate(state)) == ""
