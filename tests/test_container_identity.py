"""The ripping container's identity, read from podman's own list (TASKS R310).

A reinstall or a container rebuild gives the `ripping` container a new ID, and a
drive measured inside the old one is re-checked. These tests hold the reader:
it finds the container by name, keeps only well-formed values, reads no huge
file, says why when it cannot tell, and never raises on any input (a parser of
external output; CLAUDE.md).
"""

from __future__ import annotations

import json
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from platterpus.deps.container_identity import (
    MAX_FILE_BYTES,
    parse_containers_json,
    read_container_identity,
)
from platterpus.deps.manager import DependencyManager

_ID = "0123456789abcdef" * 4
_OTHER = "fedcba9876543210" * 4


def _listing(*entries: dict[str, object]) -> str:
    return json.dumps(list(entries))


def test_the_container_is_found_by_name() -> None:
    text = _listing(
        {"id": _OTHER, "names": ["something-else"], "created": "2026-01-01T00:00:00Z"},
        {
            "id": _ID,
            "names": ["ripping"],
            "image": _OTHER,
            "created": "2026-12-05T17:14:56.123456789Z",
        },
    )
    identity = parse_containers_json(text)
    assert identity.known
    assert identity.container_id == _ID
    assert identity.short == _ID[:12]
    assert identity.image_id == _OTHER
    assert identity.created == "2026-12-05T17:14:56.123456789Z"


def test_no_such_container_is_not_determined_with_a_reason() -> None:
    identity = parse_containers_json(_listing({"id": _ID, "names": ["other"]}))
    assert not identity.known
    assert "no container named 'ripping'" in identity.reason
    assert not parse_containers_json("not json").known
    assert not parse_containers_json('{"id": "x"}').known


def test_a_malformed_id_or_time_is_not_kept() -> None:
    identity = parse_containers_json(
        _listing({"id": "rm -rf /", "names": ["ripping"], "created": "\x1b[31m"})
    )
    assert not identity.known
    bad_time = parse_containers_json(
        _listing({"id": _ID, "names": ["ripping"], "created": "\x1b[31m"})
    )
    assert bad_time.known and bad_time.created == ""


@given(st.text(max_size=400))
def test_parsing_any_text_never_raises(text: str) -> None:
    parse_containers_json(text)


@given(
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.text(max_size=70),
        lambda c: (
            st.lists(c, max_size=4)
            | st.dictionaries(st.text(max_size=8), c, max_size=4)
        ),
        max_leaves=25,
    )
)
def test_parsing_any_json_shape_never_raises(value: object) -> None:
    parse_containers_json(json.dumps(value))


def test_the_reader_looks_in_each_driver_folder(tmp_path: Path) -> None:
    root = tmp_path / "storage"
    (root / "overlay-containers").mkdir(parents=True)
    (root / "overlay-containers" / "containers.json").write_text(
        _listing({"id": _ID, "names": ["ripping"]}), encoding="utf-8"
    )
    assert (
        read_container_identity(roots=[tmp_path / "missing", root]).container_id == _ID
    )


def test_the_reader_says_why_when_it_cannot_tell(tmp_path: Path) -> None:
    assert (
        "no podman container list" in read_container_identity(roots=[tmp_path]).reason
    )
    root = tmp_path / "big"
    (root / "vfs-containers").mkdir(parents=True)
    (root / "vfs-containers" / "containers.json").write_text(
        " " * (MAX_FILE_BYTES + 1), encoding="utf-8"
    )
    assert "larger than" in read_container_identity(roots=[root]).reason


def test_the_dependency_check_carries_the_identity(monkeypatch: object) -> None:
    """Read inside the check, on its worker thread, not by a window."""
    import pytest

    assert isinstance(monkeypatch, pytest.MonkeyPatch)
    monkeypatch.setattr(
        "platterpus.deps.manager.read_container_identity",
        lambda: parse_containers_json(_listing({"id": _ID, "names": ["ripping"]})),
    )
    report = DependencyManager(specs=[]).check_all()
    assert report.ripping_container is not None
    assert report.ripping_container.container_id == _ID
