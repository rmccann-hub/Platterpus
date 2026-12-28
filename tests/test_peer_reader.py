"""The fork's own checkers are asked before a lap of ours is sent (TASKS R463).

A stand-in for the fork here is a real git clone holding two small ones: what is tested
is that the real one is taken from the fork's branch and its answer believed, and that
anything short of an answer refuses the lap.
"""

from __future__ import annotations

import ast
import contextlib
import re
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
# "wrong" and not "bad": the text holds a commit id, and an id can spell "bad".
if "wrong" in text:
    print("REFUSED lap:1 S1: malformed")
    print("one\\ntwo\\nthree\\nfour\\nfive\\nsix\\n1 refusal(s)")
else:
    print("well formed, 0 warning(s)")
raise SystemExit(1 if "wrong" in text else 0)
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


def _lap(folder: Path, fork: Path, said: str) -> Path:
    """A lap whose D7 names the fork's own commit, as a real one does."""
    named = subprocess.run(
        ["git", "-C", str(fork), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout.strip()
    lap = folder / "round-48-lap-06.md"
    lap.write_text(
        f"S1 NOTE: {said}.\n\nS2 NOTE: D7 Versions: read by cyanrip@{named}.\n",
        encoding="utf-8",
    )
    return lap


@pytest.mark.parametrize(("said", "refused"), [("good", False), ("wrong", True)])
def test_what_their_reader_says_is_the_answer(
    tmp_path: Path, said: str, refused: bool
) -> None:
    fork = _fork(tmp_path / "fork", _ANSWERS)
    problems = peer_reader.reader_problems(_lap(tmp_path, fork, said), fork)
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
    fork = _fork(tmp_path / "fork", reader)
    lap = _lap(tmp_path, fork, "good")
    (problem,) = peer_reader.reader_problems(lap, fork)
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
    fork = _fork(tmp_path / "fork", _ANSWERS)
    (problem,) = peer_reader.reader_problems(_lap(tmp_path, fork, said), fork)
    assert kind in problem and peer_reader.DETAILS in problem and said not in problem


def test_a_details_check_they_renamed_does_not_pass_the_lap(tmp_path: Path) -> None:
    """We call two functions of theirs by name, so a rename must be loud."""
    fork = _fork(tmp_path / "fork", _ANSWERS, "def other():\n    return []\n")
    (problem,) = peer_reader.reader_problems(_lap(tmp_path, fork, "good"), fork)
    assert "AttributeError" in problem


def test_a_reader_that_hangs_is_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(peer_reader, "_TIMEOUT_S", 1)
    fork = _fork(tmp_path / "fork", "import time\ntime.sleep(30)\n")
    (problem,) = peer_reader.reader_problems(_lap(tmp_path, fork, "good"), fork)
    assert "was not asked" in problem and "timed out" in problem


def _commit(fork: Path, name: str, text: str) -> None:
    """One more commit on the fork's branch."""
    (fork / name).write_text(text, encoding="utf-8")
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (
        ["checkout", "-q", "--", peer_reader.READER],
        ["add", "."],
        [*who, "commit", "-q", "--no-verify", "-m", "x"],
        ["update-ref", "refs/remotes/origin/platterpus-fork", "HEAD"],
    ):
        subprocess.run(["git", "-C", str(fork), *args], check=True, timeout=60)


def test_the_checker_the_lap_names_is_the_one_that_read_it(tmp_path: Path) -> None:
    """Their branch may move on while a lap is held; their tools may not, or the lap
    says it was read by a checker that never saw it."""
    fork = _fork(tmp_path / "fork", _ANSWERS)
    lap = _lap(tmp_path, fork, "good")
    _commit(fork, "README.md", "news\n")
    assert peer_reader.reader_problems(lap, fork) == []
    _commit(fork, peer_reader.DETAILS, f"{_DETAILS}\n# stricter\n")
    (problem,) = peer_reader.reader_problems(lap, fork)
    assert "its D7 names cyanrip@" in problem and "are those of cyanrip@" in problem
    lap.write_text("S1 NOTE: good.\n", encoding="utf-8")
    (problem,) = peer_reader.reader_problems(lap, fork)
    assert "names no commit" in problem


#: What puts an id nobody chose into a text: a real commit, or a random token.
_MAKES_AN_ID: Final[re.Pattern[str]] = re.compile(
    r"\"commit\"|uuid4\(|token_hex|os\.urandom|secrets\."
)
#: Seven and more is an id somebody wrote; fewer is a word, or a number.
_SPELLABLE: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{1,6}")
#: Judged: that text holds only ids the test wrote.
_FIXED_TEXT: Final[frozenset[tuple[str, str]]] = frozenset(
    {("test_handshake_approval.py", "21")}
)


def _spellable_words(source: str) -> set[str]:
    """Words ``source`` looks for in a text that a commit id could spell by chance, in
    the test itself and in any program it writes out, such as the stand-in above."""
    trees = [ast.parse(source)]
    for node in ast.walk(trees[0]):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "\n" in node.value and " in " in node.value:
                with contextlib.suppress(SyntaxError, ValueError):
                    trees.append(ast.parse(node.value))
    return {
        node.left.value
        for tree in trees
        for node in ast.walk(tree)
        if isinstance(node, ast.Compare)
        and isinstance(node.ops[0], (ast.In, ast.NotIn))
        and isinstance(node.left, ast.Constant)
        and isinstance(node.left.value, str)
        and _SPELLABLE.fullmatch(node.left.value)
        and isinstance(node.comparators[0], (ast.Name, ast.Attribute, ast.Subscript))
    }


def test_no_test_looks_for_a_word_a_commit_id_can_spell() -> None:
    """2026-12-28: this file's stand-in looked for "bad", and a lap naming a commit
    whose id held those letters was refused: about one run in a hundred, in CI."""
    assert _spellable_words('x = """\nif "bad" in text:\n    pass\n"""\n') == {"bad"}
    assert _spellable_words('assert "wrong" in text\n') == set()
    found: set[tuple[str, str]] = set()
    read = 0
    for path in sorted((_REPO_ROOT / "tests").glob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        if _MAKES_AN_ID.search(source):
            read += 1
            found |= {(path.name, word) for word in _spellable_words(source)}
    assert read >= 25, "floor: the tests that make a commit or a random token"
    assert found == _FIXED_TEXT
