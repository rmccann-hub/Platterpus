"""The install's random CTDB user ID: made once, never from the machine (TASKS R43).

The owner's answer of 2026-12-16: *"Random, made once per install (Recommended)"*.
CUETools hashes the machine's name, processor ID and board serial
(``CUETools.CTDB/CUEToolsDB.cs:282-308``); these tests hold that ours is random,
kept, and checked before it is ever used.
"""

from __future__ import annotations

import inspect
import os
import stat
from pathlib import Path

import pytest

from platterpus import ctdb_user_id, paths
from platterpus.ctdb_user_id import (
    USER_ID_LENGTH,
    load_or_create,
    new_user_id,
    valid_user_id,
)


def test_a_new_id_is_43_base64url_characters_and_never_the_same_twice() -> None:
    made = {new_user_id() for _ in range(200)}
    assert len(made) == 200
    assert all(valid_user_id(v) and len(v) == USER_ID_LENGTH for v in made)


@pytest.mark.parametrize(
    "value",
    ["", "A" * 42, "A" * 44, "A" * 42 + "=", "A" * 42 + "+", None, 43, "Á" * 43],
)
def test_anything_else_is_not_an_id(value: object) -> None:
    assert not valid_user_id(value)


def test_it_is_made_once_kept_private_and_read_back_after(tmp_path: Path) -> None:
    target = tmp_path / "config" / "ctdb_user_id"
    first = load_or_create(target)
    assert first.created and valid_user_id(first.value)
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600
    again = load_or_create(target)
    assert (again.value, again.created) == (first.value, False)


def test_the_default_place_is_read_when_called_not_at_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The suite redirects it per test (`tests/conftest.py`), as the drive
    profiles; an import-time copy would write to the real config folder."""
    target = tmp_path / "elsewhere"
    monkeypatch.setattr(paths, "CTDB_USER_ID_PATH", target)
    made = load_or_create()
    assert made.created and target.read_text(encoding="ascii").strip() == made.value


def test_a_damaged_file_is_kept_aside_and_a_new_id_made(tmp_path: Path) -> None:
    target = tmp_path / "ctdb_user_id"
    target.write_text("not an id\n", encoding="ascii")
    made = load_or_create(target)
    assert made.created and valid_user_id(made.value)
    assert (tmp_path / "ctdb_user_id.bad").read_text(encoding="ascii") == "not an id\n"


def test_a_place_it_cannot_reach_gives_no_id_and_why(tmp_path: Path) -> None:
    """Its folder is a file: neither read nor written, and nothing raised."""
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="ascii")
    made = load_or_create(blocker / "ctdb_user_id")
    assert made.value is None and "could not be read" in made.problem
    assert blocker.read_text(encoding="ascii") == "x", "nothing was replaced"


def test_a_folder_it_cannot_create_gives_no_id_and_why(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="ascii")
    made = load_or_create(blocker / "deeper" / "ctdb_user_id")
    assert made.value is None and "could not be" in made.problem


def test_bytes_that_are_not_text_are_kept_aside(tmp_path: Path) -> None:
    target = tmp_path / "ctdb_user_id"
    target.write_bytes(b"\xff\xfe not ascii")
    made = load_or_create(target)
    assert made.created and valid_user_id(made.value)
    assert (tmp_path / "ctdb_user_id.bad").read_bytes() == b"\xff\xfe not ascii"


def test_nothing_of_the_machine_goes_into_it() -> None:
    """Read the source: no machine name, MAC address, machine-id or hardware call."""
    source = inspect.getsource(ctdb_user_id)
    code = source.split('"""', 2)[2]  # past the module docstring, which names them
    for forbidden in (
        "getnode",
        "gethostname",
        "platform.node",
        "machine-id",
        "uuid1",
        "/sys/class/dmi",
        "uname",
    ):
        assert forbidden not in code, forbidden
    assert "secrets.token_urlsafe(32)" in code
