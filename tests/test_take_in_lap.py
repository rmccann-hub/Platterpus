"""Taking in one of the fork's laps is one command, and never opens a held one (R463).

The fork here is a real clone with a lap on its branch; our own checkers are left out,
because what they say of a lap is their own tests' subject. What is tested is what is
read, what is written and when it refuses.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "scripts"))

import take_in_lap  # noqa: E402

_NAME: Final[str] = "round-48-lap-05.md"
_LAP: Final[str] = (
    "HANDSHAKE-READY-TO-READ: {ready}\n\nS1 NOTE: caf\u00e9.\r\nS2 ASK: Will you?\n"
)


def _git(folder: Path, *args: str) -> None:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "-C", str(folder), *who, *args], check=True, timeout=60)


@pytest.fixture
def ours(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Our repository, with the shared texts and nothing filed."""
    root = tmp_path / "ours"
    (root / "docs" / "handshake" / "inbound").mkdir(parents=True)
    for here, _there in take_in_lap.SHARED:
        (root / here).write_text(f"{Path(here).name}\n", encoding="utf-8")
    monkeypatch.setattr(take_in_lap, "_REPO_ROOT", root)
    monkeypatch.setattr(take_in_lap, "left_out_by_them", lambda _place: None)
    return root


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Each checker as it was called, all of them content."""
    calls: list[tuple[str, ...]] = []

    def checked(what: str, *command: str) -> bool:
        calls.append((what, *command))
        return True

    monkeypatch.setattr(take_in_lap, "_checked", checked)
    return calls


@pytest.fixture
def fork(tmp_path: Path) -> Callable[..., Path]:
    """A clone of the fork whose branch holds a lap with this line, or none."""

    def made(ready: str | None = "yes \u2014 operator", same: bool = True) -> Path:
        folder = tmp_path / "fork"
        (folder / "docs" / "handshake").mkdir(parents=True)
        for here, there in take_in_lap.SHARED:
            text = f"{Path(here).name}\n" if same else "another\n"
            (folder / there).write_text(text, encoding="utf-8")
        if ready is not None:
            data = _LAP.format(ready=ready).encode()
            (folder / "docs" / "handshake" / _NAME).write_bytes(data)
        _git(folder, "init", "-q", "-b", "platterpus-fork")
        _git(folder, "add", ".")
        _git(folder, "commit", "-q", "--no-verify", "-m", "x")
        _git(folder, "remote", "add", "origin", str(folder))
        return folder

    return made


def _filed(ours: Path) -> Path:
    return ours / "docs" / "handshake" / "inbound" / _NAME


def test_a_sent_lap_is_filed_byte_for_byte_and_checked(
    ours: Path,
    asked: list[tuple[str, ...]],
    fork: Callable[..., Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert take_in_lap.take_in(48, 5, fork(), file_it=True) == 0
    sent = _LAP.format(ready="yes \u2014 operator").encode()
    assert _filed(ours).read_bytes() == sent, "its hash is over these bytes"
    assert [call[0] for call in asked] == [
        "the protocol",
        "the lap language",
        "the round so far",
    ]
    said = capsys.readouterr().out
    assert "our next lap answers: S2" in said and f"{len(sent)} bytes" in said


def test_reading_it_writes_nothing(
    ours: Path, asked: list[tuple[str, ...]], fork: Callable[..., Path]
) -> None:
    assert take_in_lap.take_in(48, 5, fork(), file_it=False) == 0
    assert not _filed(ours).exists()
    assert [call[0] for call in asked] == ["the protocol", "the lap language"]


@pytest.mark.parametrize("ready", ["no \u2014 not announced", "yesterday", ""])
def test_a_held_lap_is_not_opened(
    ours: Path,
    asked: list[tuple[str, ...]],
    fork: Callable[..., Path],
    capsys: pytest.CaptureFixture[str],
    ready: str,
) -> None:
    """Nothing filed, nothing checked, and nothing of it in what is printed."""
    assert take_in_lap.take_in(48, 5, fork(ready), file_it=True) == 2
    said = capsys.readouterr().out
    assert "held" in said and "S2" not in said and "sha256" not in said
    assert not _filed(ours).exists() and asked == []


def test_two_lines_that_disagree_are_a_held_lap() -> None:
    line = b"HANDSHAKE-READY-TO-READ: yes\n"
    assert take_in_lap.is_sent(line)
    assert not take_in_lap.is_sent(line + b"HANDSHAKE-READY-TO-READ: no\n")
    assert not take_in_lap.is_sent(b"a lap\n")


def test_a_lap_that_is_not_there_yet_is_said_so(
    ours: Path,
    asked: list[tuple[str, ...]],
    fork: Callable[..., Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert take_in_lap.take_in(48, 5, fork(None), file_it=True) == 2
    assert "not on their platterpus-fork yet" in capsys.readouterr().out
    assert take_in_lap.take_in(48, 5, ours / "nowhere", file_it=True) == 2
    assert "could not be fetched" in capsys.readouterr().out


def test_a_filed_lap_with_other_bytes_is_left_and_refused(
    ours: Path, asked: list[tuple[str, ...]], fork: Callable[..., Path]
) -> None:
    """One of the two is wrong, and writing over ours would hide which."""
    _filed(ours).write_bytes(b"other\n")
    assert take_in_lap.take_in(48, 5, fork(), file_it=True) == 1
    assert _filed(ours).read_bytes() == b"other\n" and asked == []


def test_a_shared_text_that_differs_is_named(
    ours: Path,
    asked: list[tuple[str, ...]],
    fork: Callable[..., Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert take_in_lap.take_in(48, 5, fork(same=False), file_it=True) == 1
    said = capsys.readouterr().out
    assert all(here in said for here, _there in take_in_lap.SHARED)


def test_a_checker_that_refuses_is_a_failure(
    ours: Path, fork: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(take_in_lap, "_checked", lambda what, *_c: "round" in what)
    assert take_in_lap.take_in(48, 5, fork(), file_it=True) == 1


def test_the_shared_texts_are_the_four_there_are() -> None:
    """Each by its path here. The fifth, the lap language, joins when it is shared."""
    assert len(take_in_lap.SHARED) == 4
    assert all((_REPO_ROOT / here).is_file() for here, _there in take_in_lap.SHARED)
