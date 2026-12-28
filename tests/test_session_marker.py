# SPDX-License-Identifier: GPL-3.0-only
"""Each test run says of itself that it began, and whether it was packed (R510)."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import session_marker
from platterpus.session_marker import Note

NOTE = Note("20261228T032020Z", "Fileroundshort", 1_798_000_000.5, "0.7.144")


@pytest.fixture(autouse=True)
def _let_go() -> Iterator[None]:
    """This process holds its runs' notes to its end; a test must not leave one."""
    yield
    for file in session_marker._held.values():
        file.close()
    session_marker._held.clear()


def test_a_run_is_running_until_it_is_packed(tmp_path: Path) -> None:
    session_marker.begin(tmp_path, NOTE)
    assert session_marker.read(tmp_path) == NOTE
    assert session_marker.is_running(tmp_path)
    session_marker.packed(tmp_path, "platterpusFull1.tar.gz")
    note = session_marker.read(tmp_path)
    assert note is not None and note.packed == "platterpusFull1.tar.gz"
    assert note.stamp == NOTE.stamp and note.started == NOTE.started
    assert not session_marker.is_running(tmp_path)


def test_a_run_ends_with_its_process_however_that_ends(tmp_path: Path) -> None:
    """Another Platterpus sees a run that is going, and one whose process was killed."""
    code = (
        "import sys, time\nfrom pathlib import Path\n"
        "from platterpus import session_marker as m\n"
        "m.begin(Path(sys.argv[1]), m.Note('s', 'k'))\n"
        "print('up', flush=True)\ntime.sleep(60)\n"
    )
    other = subprocess.Popen(
        [sys.executable, "-c", code, str(tmp_path)], stdout=subprocess.PIPE, text=True
    )
    try:
        assert other.stdout is not None and other.stdout.readline() == "up\n"
        assert session_marker.is_running(tmp_path)
    finally:
        other.kill()
        other.wait(10)
    assert not session_marker.is_running(tmp_path)
    assert session_marker.read(tmp_path) == Note("s", "k")


def test_a_folder_of_an_older_version_has_no_note(tmp_path: Path) -> None:
    assert session_marker.read(tmp_path) is None
    assert not session_marker.is_running(tmp_path)
    session_marker.packed(tmp_path, "x.tar.gz")
    session_marker.tried(tmp_path)
    assert not list(tmp_path.iterdir()), "a note made up afterwards would be a guess"


def test_a_folder_that_left_stops_nothing(tmp_path: Path) -> None:
    gone = tmp_path / "gone"
    session_marker.begin(gone, NOTE)
    assert not session_marker.is_running(gone)
    gone.mkdir()
    session_marker.begin(gone, NOTE)
    (gone / session_marker.NAME).unlink()
    session_marker.packed(gone, "x.tar.gz")


def test_tries_are_counted(tmp_path: Path) -> None:
    session_marker.begin(tmp_path, NOTE)
    session_marker.tried(tmp_path)
    session_marker.tried(tmp_path)
    note = session_marker.read(tmp_path)
    assert note is not None and note.tries == 2 and not note.packed


@given(
    st.one_of(
        st.binary(max_size=200),
        st.recursive(
            st.none() | st.booleans() | st.integers() | st.floats() | st.text(),
            lambda x: st.lists(x) | st.dictionaries(st.sampled_from(
                ["stamp", "kind", "started", "version", "session", "packed", "tries"]
            ), x),
            max_leaves=12,
        ),
    )
)  # fmt: skip
def test_reading_a_note_never_raises(
    tmp_path_factory: pytest.TempPathFactory, content: object
) -> None:
    import json

    folder = tmp_path_factory.mktemp("note")
    data = content if isinstance(content, bytes) else json.dumps(content).encode()
    (folder / session_marker.NAME).write_bytes(data)
    note = session_marker.read(folder)
    if note is not None:
        assert all(
            type(getattr(note, f)) is type(getattr(Note(), f))
            for f in Note.__dataclass_fields__
        )
