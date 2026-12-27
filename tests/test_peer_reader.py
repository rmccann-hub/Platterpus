"""The fork's own checkers are asked before a lap of ours is sent (TASKS R463).

A stand-in for the fork here is a real git clone holding two small ones: what is tested
is that the real one is taken from the fork's branch and its answer believed, and that
anything short of an answer refuses the lap.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Final

import pytest

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "scripts"))

import peer_reader  # noqa: E402

_ANSWERS: Final[str] = """
import pathlib, sys
lap, peer, ours = sys.argv[1], sys.argv[3], sys.argv[5]
assert sys.argv[2] == "--peer" and sys.argv[4] == "--ours"
text = pathlib.Path(lap).read_text()
# As the real one does: a reference is looked up among the laps beside it.
held = pathlib.Path(__file__).parent.parent / "docs" / "handshake" / "lap.md"
if not held.is_file():
    raise SystemExit("REFUSED: a cited lap is not held")
print("1 statement(s)")
if "bad" in text:
    print("REFUSED lap:1 S1: malformed")
    print("one\\ntwo\\nthree\\nfour\\nfive\\nsix\\n1 refusal(s)")
else:
    print("well formed, 0 warning(s)")
raise SystemExit(1 if "bad" in text else 0)
"""


_DETAILS: Final[str] = """
def local_names():
    return None
def findings(text, names):
    return [(2, "a hostname")] if "myhost" in text else []
def serial_findings(text):
    return [(3, "a drive's serial number")] if "SERIAL" in text else []
"""


def _fork(folder: Path, reader: str | None, details: str = _DETAILS) -> Path:
    """A clone whose `origin/platterpus-fork` holds ``reader``, and whose checkout
    does not: the branch is what is read, whatever is checked out."""
    (folder / "tools").mkdir(parents=True)
    (folder / "docs" / "handshake").mkdir(parents=True)
    (folder / "docs" / "handshake" / "lap.md").write_text("S1\n", "utf-8")
    path = folder / peer_reader.READER
    (folder / peer_reader.DETAILS).write_text(details, encoding="utf-8")
    if reader is not None:
        path.write_text(reader, encoding="utf-8")
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (
        ["init", "-q"],
        ["add", "."],
        [*who, "commit", "-q", "--no-verify", "-m", "x"],
        ["update-ref", "refs/remotes/origin/platterpus-fork", "HEAD"],
    ):
        subprocess.run(["git", "-C", str(folder), *args], check=True, timeout=60)
    path.write_text("raise SystemExit(0)\n", encoding="utf-8")
    return folder


@pytest.mark.parametrize(("said", "refused"), [("good", False), ("bad", True)])
def test_what_their_reader_says_is_the_answer(
    tmp_path: Path, said: str, refused: bool
) -> None:
    lap = tmp_path / "round-48-lap-06.md"
    lap.write_text(f"S1 NOTE: {said}.\n", encoding="utf-8")
    problems = peer_reader.reader_problems(lap, _fork(tmp_path / "fork", _ANSWERS))
    assert len(problems) == refused, problems
    assert not refused or "S1: malformed" in problems[0] and "exit 1" in problems[0]
    assert not refused or "1 refusal(s)" in problems[0], "how many there are"


@pytest.mark.parametrize(
    ("reader", "why"),
    [(None, "refuses it"), ("", "said nothing"), ("import time\n", "said nothing")],
)
def test_a_reader_that_does_not_answer_has_not_passed_the_lap(
    tmp_path: Path, reader: str | None, why: str
) -> None:
    lap = tmp_path / "lap.md"
    lap.write_text("S1 NOTE: good.\n", encoding="utf-8")
    (problem,) = peer_reader.reader_problems(lap, _fork(tmp_path / "fork", reader))
    assert why in problem
    (nowhere,) = peer_reader.reader_problems(lap, tmp_path / "nowhere")
    assert "could not be read from" in nowhere


@pytest.mark.parametrize(
    ("said", "kind"),
    [("on myhost", "line 2: a hostname"), ("SERIAL", "line 3: a drive's serial")],
)
def test_a_personal_detail_stops_the_lap_by_its_kind_and_line(
    tmp_path: Path, said: str, kind: str
) -> None:
    """And never by what it is: a refusal that quoted it would publish it itself."""
    lap = tmp_path / "lap.md"
    lap.write_text(f"S1 NOTE: {said}.\n", encoding="utf-8")
    (problem,) = peer_reader.reader_problems(lap, _fork(tmp_path / "fork", _ANSWERS))
    assert kind in problem and peer_reader.DETAILS in problem and said not in problem


def test_a_details_check_they_renamed_does_not_pass_the_lap(tmp_path: Path) -> None:
    """We call two functions of theirs by name, so a rename must be loud."""
    lap = tmp_path / "lap.md"
    lap.write_text("S1 NOTE: good.\n", encoding="utf-8")
    fork = _fork(tmp_path / "fork", _ANSWERS, "def other():\n    return []\n")
    (problem,) = peer_reader.reader_problems(lap, fork)
    assert "AttributeError" in problem


def test_a_reader_that_hangs_is_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(peer_reader, "_TIMEOUT_S", 1)
    fork = _fork(tmp_path / "fork", "import time\ntime.sleep(30)\n")
    lap = tmp_path / "lap.md"
    lap.write_text("S1 NOTE: good.\n", encoding="utf-8")
    (problem,) = peer_reader.reader_problems(lap, fork)
    assert "was not asked" in problem and "timed out" in problem
