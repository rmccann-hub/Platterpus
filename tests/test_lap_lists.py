"""A lap of ours leaves nothing out of either side's list (TASKS R449, R460, R463).

The owner, 2026-12-27: is it live *"for every lap to look for and update open items,
parity or not, and send them and who is repsoncible, and ask for documentation to be
updated as things are finished and add new as thy come up?"* Then: *"enforce all on
our end"*. And: *"both sides to to align on lap/round testing, formatting, language,
etc."*, so the checks the fork's tool had first are here too. `scripts/lap_lists.py` compares a lap with both lists as it is sent; the
last tests here ask the same of the laps already sent, whoever marked them so.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Final

import pytest

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
_EARLIER: Final[tuple[int, int]] = (48, 4)
_PLACE: Final[tuple[int, int]] = (48, 6)


def _load(name: str) -> ModuleType:
    """A script of `scripts/`, loaded by path as the other gate tests load theirs."""
    spec = importlib.util.spec_from_file_location(
        name, _REPO_ROOT / "scripts" / f"{name}.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(_REPO_ROOT / "scripts"))
from roadmapgen.records import read_task_rows, row_closed  # noqa: E402

_STANDING: ModuleType = _load("lap_standing")
_LISTS: ModuleType = _load("lap_lists")

_ANSWERED: Final[str] = "Where: x. On: us. Closes when: built. Agreed: asked here."
_CHECKS: Final[str] = "S20 NOTE: " + " ".join(
    f"`{name}`" for name, _what in _STANDING.CHECKS
)
_DOCUMENTS: Final[str] = (
    "S7 NOTE: Ours: none. Yours: none.\n\nS8 ASK: Are yours up to date, and does your "
    "tool enforce the same?"
)
#: A parity table as long as the real one, every regard settled.
_GRADES: Final[tuple[str, ...]] = ("**match**",) * 34
#: Before anything `_Ours` commits, so the fork's list was already there.
_EARLY: Final[str] = "2026-01-01T00:00:00Z"


def _lap(**parts: str) -> str:
    """A lap whose parts are the good ones below, but for those given."""
    said = {
        "Landmarks": "S1 NOTE: none",
        "Closed": "S2 NOTE: none",
        "New": "S3 NOTE: none",
        "Pending": f"S4 NOTE: R1, a thing. {_ANSWERED}",
        "Open": f"S5 NOTE: US-2, another. {_ANSWERED}\n\nS6 ASK: Agreed?",
        "Documents": f"{_DOCUMENTS}\n\n{_CHECKS}",
    } | parts
    return "\n\n".join(f"{_STANDING.heading_of(n)}\n\n{s}" for n, s in said.items())


def _git(folder: Path, *args: str, when: str = "") -> None:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    env = os.environ | ({"GIT_COMMITTER_DATE": when} if when else {})
    command = ["git", "-C", str(folder), *who, *args]
    subprocess.run(command, check=True, timeout=60, env=env)


def _parity(grades: tuple[str, ...] = _GRADES) -> str:
    """Part F3 of the parity document, one row a grade."""
    rows = "".join(
        f"| {n} | a | b | c | {g} | d | e |\n" for n, g in enumerate(grades, 1)
    )
    return f"### F2. x\n\n### F3. The table\n\n{rows}\n### F4. y\n"


def _peer(folder: Path, body: str) -> Path:
    """A clone of the fork, freshly fetched: it is its own `origin` here."""
    (folder / "docs").mkdir(parents=True)
    (folder / "docs" / "OPEN-ITEMS.md").write_text(body, encoding="utf-8")
    _git(folder, "init", "-q", "-b", "platterpus-fork")
    _git(folder, "add", ".")
    _git(folder, "commit", "-q", "--no-verify", "-m", "x", when=_EARLY)
    _git(folder, "remote", "add", "origin", str(folder))
    _git(folder, "fetch", "-q", "origin")
    return folder


class _Ours:
    """A repository of ours with laps sent from it, for the reader to look back in."""

    def __init__(self, root: Path) -> None:
        self.root = root
        for side in ("outbound", "inbound"):
            (root / "docs" / "handshake" / side).mkdir(parents=True)
        _git(root, "init", "-q")
        self.write("docs/eac-parity.md", _parity())
        self.write("CHANGELOG.md", "# Changes\n")

    def write(self, path: str, text: str) -> None:
        (self.root / path).write_text(text, encoding="utf-8")

    def rows(self, text: str) -> None:
        self.write("TASKS.md", text)

    def lap(
        self, name: str, ready: str, side: str = "outbound", body: str = ""
    ) -> None:
        text = f"HANDSHAKE-READY-TO-READ: {ready}\n{body}"
        path = self.root / "docs" / "handshake" / side / name
        path.write_text(text, encoding="utf-8")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-q", "--no-verify", "-m", name)


@pytest.fixture
def ours(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Ours:
    """Lap 4 sent with R1 open and R8 done, and nothing changed since."""
    repo = _Ours(tmp_path / "ours")
    monkeypatch.setattr(_LISTS, "_REPO_ROOT", repo.root)
    repo.rows("| R1 | [~] x |\n| R8 | [x] y |\n")
    repo.lap("round-48-lap-04.md", "yes, sent")
    return repo


@pytest.fixture
def problems(ours: _Ours, tmp_path: Path) -> Callable[[str], list[str]]:
    """What stops a lap's sending, beside a fork whose list holds US-2 alone."""
    peer = _peer(tmp_path / "peer", "| US-2 | x |\n")
    return lambda text: _LISTS.release_problems(text, _PLACE, "lap", peer)


def test_a_lap_that_leaves_nothing_out_is_let_through(
    problems: Callable[[str], list[str]],
) -> None:
    """The control for every refusal below."""
    assert problems(_lap()) == []


@pytest.mark.parametrize("mark", ["[ ]", "[~]", "[?]", "waiting"])
def test_every_row_that_is_not_done_is_open(
    ours: _Ours, problems: Callable[[str], list[str]], mark: str
) -> None:
    """R230 has waited as `[?]`, to be decided, and no lap was asked for it until
    2026-12-27; a row with no mark at all is open too."""
    ours.rows(f"| R1 | [~] x |\n| R8 | [x] y |\n| R7 | {mark} z |\n")
    (problem,) = problems(_lap(New="S3 NOTE: R7, found."))
    assert problem.startswith("lap: open in our TASKS.md") and "': R7 (" in problem


def test_an_item_of_theirs_left_out_is_named(ours: _Ours, tmp_path: Path) -> None:
    peer = _peer(tmp_path / "wider", "| US-2 | x |\n| HW-8 | y |\n")
    (problem,) = _LISTS.release_problems(_lap(), _PLACE, "lap", peer)
    assert "the fork's list" in problem and "': HW-8 (" in problem


def test_an_item_named_elsewhere_in_the_lap_is_not_listed() -> None:
    text = "S0 NOTE: R9 is elsewhere.\n\n" + _lap(Closed="S2 NOTE: R9.")
    assert _LISTS.missing_items(text, ["R1", "US-2", "R9"]) == ["R9"]


def test_what_opened_since_our_last_lap_is_said_to_be_new(
    ours: _Ours, problems: Callable[[str], list[str]]
) -> None:
    """Listed as open is not said to be new: the other side cannot tell which is."""
    ours.rows("| R1 | [~] x |\n| R8 | [x] y |\n| R9 | [ ] z |\n")
    listed = f"S4 NOTE: R1 and R9, things. {_ANSWERED}"
    (problem,) = problems(_lap(Pending=listed))
    assert _STANDING.heading_of("New") in problem and ": R9 (" in problem
    assert problems(_lap(Pending=listed, New="S3 NOTE: R9, found.")) == []


def test_what_finished_since_our_last_lap_is_said_to_be_closed(
    ours: _Ours, problems: Callable[[str], list[str]]
) -> None:
    """R1 done, R2 opened and done between two laps, and R8, done before, not asked."""
    ours.rows("| R1 | [x] x |\n| R8 | [x] y |\n| R2 | [x] z |\n| R3 | [ ] z |\n")
    still = f"S4 NOTE: R3, a thing. {_ANSWERED}"
    new = "S3 NOTE: R2 and R3, found."
    (problem, _unlogged) = problems(_lap(Pending=still, New=new))
    assert _STANDING.heading_of("Closed") in problem and ": R1, R2 (" in problem
    closed = "S2 NOTE: R1 and R2, built. Documents: none, a test's name."
    (unlogged,) = problems(_lap(Pending=still, New=new, Closed=closed))
    assert "CHANGELOG.md" in unlogged and ": R1, R2 (" in unlogged
    ours.write("CHANGELOG.md", "# Changes\n\n- One (R1).\n- Another (R2).\n")
    assert problems(_lap(Pending=still, New=new, Closed=closed)) == []


def test_what_the_fork_closed_since_our_last_lap_is_said_to_be_closed(
    ours: _Ours, tmp_path: Path
) -> None:
    """Their row leaves their list when it is done, so nothing else would show it."""
    peer = _peer(tmp_path / "peer", "| US-2 | x |\n| HW-8 | y |\n")
    (peer / "docs" / "OPEN-ITEMS.md").write_text("| US-2 | x |\n", encoding="utf-8")
    _git(peer, "commit", "-aq", "--no-verify", "-m", "closed", when="2099-01-01T00:00Z")
    _git(peer, "fetch", "-q", "origin")
    (problem,) = _LISTS.release_problems(_lap(), _PLACE, "lap", peer)
    assert _STANDING.heading_of("Closed") in problem and ": HW-8 (" in problem
    closed = _lap(Closed="S2 NOTE: HW-8, run.")
    assert _LISTS.release_problems(closed, _PLACE, "lap", peer) == []


def test_an_open_row_taken_out_of_the_table_is_said_to_be_closed(
    ours: _Ours, problems: Callable[[str], list[str]]
) -> None:
    """Else deleting a row would be the one way to stop being asked about it."""
    ours.rows("| R3 | [ ] z |\n")
    ours.write("CHANGELOG.md", "# Changes\n\n- Gone (R1).\n")
    still = f"S4 NOTE: R3, a thing. {_ANSWERED}"
    (problem,) = problems(_lap(Pending=still, New="S3 NOTE: R3, found."))
    assert _STANDING.heading_of("Closed") in problem and ": R1 (" in problem


@pytest.mark.parametrize(
    ("said", "refused"),
    [
        ("R8, built.", "does not say `Documents: `"),
        ("R8, built. Documents: soon.", "does not say `Documents: `"),
        ("R8, built. Documents: `TASKS.md`.", "does not say `Documents: `"),
        ("R8, built. Documents: `pages/old.md`.", "has not changed since our last lap"),
        ("R8, built. Documents: `README.md`, `pages/old.md`.", "pages/old.md"),
        ("R8, built. Documents: `README.md`.", ""),
        ("R8, built. Documents: `pages/guides/`, the two.", ""),
        ("R8, built. Documents: none, nothing said it.", ""),
        ("US-7, published.", ""),
    ],
)
def test_a_closed_item_says_which_documents_changed_and_they_did(
    ours: _Ours,
    problems: Callable[[str], list[str]],
    said: str,
    refused: str,
) -> None:
    """The change, and not the promise of it; and the row's own table is no answer,
    because closing the row changed it."""
    (ours.root / "pages" / "guides").mkdir(parents=True)
    for name in ("README.md", "pages/old.md", "pages/guides/a.md"):
        (ours.root / name).write_text("as it was\n", encoding="utf-8")
    ours.lap("round-48-lap-04.md", "yes, sent again")
    for name in ("README.md", "pages/guides/a.md"):
        (ours.root / name).write_text("brought up to date\n", encoding="utf-8")
    updated = _DOCUMENTS.replace("Ours: none", "Ours: `README.md`")
    found = problems(
        _lap(Closed=f"S2 NOTE: {said}", Documents=f"{updated}\n\n{_CHECKS}")
    )
    assert len(found) == (1 if refused else 0), found
    assert not refused or refused in found[0]


def test_what_is_open_has_a_row_before_a_lap_speaks_of_it(
    problems: Callable[[str], list[str]],
) -> None:
    """A thing found and only mentioned is on nobody's list, and is lost with the
    lap. So is a number nobody gave a row."""
    (nameless,) = problems(_lap(New="S3 NOTE: The window flickers."))
    assert "S3 under" in nameless and "names no item" in nameless
    (rowless,) = problems(_lap(New="S3 NOTE: R77, the window flickers."))
    assert "R77 under" in rowless and "no row of TASKS.md" in rowless


def test_a_held_lap_is_not_the_last_one_sent(
    ours: _Ours, problems: Callable[[str], list[str]]
) -> None:
    """The peer has not read a held lap, so what it says has not been said."""
    ours.rows("| R1 | [~] x |\n| R8 | [x] y |\n| R9 | [ ] z |\n")
    ours.lap("round-48-lap-05.md", "no, held")
    listed = f"S4 NOTE: R1 and R9, things. {_ANSWERED}"
    (problem,) = problems(_lap(Pending=listed))
    assert _STANDING.heading_of("New") in problem and ": R9 (" in problem


def test_an_item_their_last_lap_left_out_is_said_to_them(
    ours: _Ours, problems: Callable[[str], list[str]]
) -> None:
    """Their lap 5 answers our lap 4, and says nothing of R1, which is still open."""
    ours.lap("round-48-lap-05.md", "yes", "inbound", "S1 NOTE: R10 and US-2.\n")
    (problem,) = problems(_lap())
    assert "round-48-lap-05.md left out R1," in problem
    told = f"{_DOCUMENTS}\n\n{_CHECKS} Your lap 5 left out R1."
    assert problems(_lap(Documents=told)) == []
    ours.lap("round-48-lap-05.md", "yes", "inbound", "S1 NOTE: R1 and US-2.\n")
    assert problems(_lap()) == []


def test_every_check_is_named_to_the_other_side(
    problems: Callable[[str], list[str]],
) -> None:
    """Asking *do you enforce the same?* about nothing in particular is not asking."""
    (problem,) = problems(_lap(Documents=f"{_DOCUMENTS}\n\nS20 NOTE: `new`."))
    left = [name for name, _what in _STANDING.CHECKS if name != "new"]
    assert ", ".join(left[:3]) in problem and left[-1] in problem


def test_a_line_the_skeleton_left_to_be_written_stops_the_sending(
    problems: Callable[[str], list[str]],
) -> None:
    """In any section: a Diagnostics line nobody wrote is as empty as a landmark."""
    ending = "\n\n## Diagnostics\n\nS30 NOTE: D1 Instructions: TODO: what there is."
    lap = _lap(Landmarks="S1 NOTE: TODO: what was reached.") + ending
    (problem,) = problems(lap)
    assert "a TODO is left in S1, S30 (" in problem


def test_a_list_older_than_the_forks_branch_stops_the_sending(
    ours: _Ours, tmp_path: Path
) -> None:
    """A row the fork added after our last fetch would be missing from the lap, and
    nothing would say so."""
    there = _peer(tmp_path / "there", "| US-2 | x |\n")
    here = tmp_path / "here"
    _git(tmp_path, "clone", "-q", str(there), str(here))
    assert _LISTS.release_problems(_lap(), _PLACE, "lap", here) == []
    (there / "docs" / "OPEN-ITEMS.md").write_text("| US-2 | |\n| US-3 | |\n", "utf-8")
    _git(there, "commit", "-aq", "--no-verify", "-m", "a row")
    (stale,) = _LISTS.release_problems(_lap(), _PLACE, "lap", here)
    assert "its branch is at" in stale and "fetch origin platterpus-fork" in stale
    _git(here, "remote", "set-url", "origin", str(tmp_path / "nowhere"))
    (unasked,) = _LISTS.release_problems(_lap(), _PLACE, "lap", here)
    assert "could not be asked" in unasked


def test_a_list_that_cannot_be_read_stops_the_sending(
    ours: _Ours, tmp_path: Path
) -> None:
    """Fails closed: not read is not *nothing open*, on either side, then or now."""
    nowhere = _LISTS.release_problems(_lap(), _PLACE, "lap", tmp_path / "nowhere")
    assert any("the fork's open list was not read" in problem for problem in nowhere)
    peer = _peer(tmp_path / "peer", "| US-2 | x |\n")
    (ours.root / "docs/handshake/outbound/round-48-lap-04.md").unlink()
    for unsent in _LISTS.release_problems(_lap(), _PLACE, "lap", peer):
        assert "as our last lap was sent could not be read" in unsent
    assert len(_LISTS.release_problems(_lap(), _PLACE, "lap", peer)) == 2
    ours.rows("no table\n")
    empty, *_unread = _LISTS.release_problems(_lap(), _PLACE, "lap", peer)
    assert "no open row could be read from TASKS.md" in empty


def test_an_earlier_lap_is_held_to_what_it_was_sent_under(
    ours: _Ours, tmp_path: Path
) -> None:
    """Every open item since round 48 lap 2, and none of what R460 added."""
    peer = _peer(tmp_path / "peer", "| US-2 | x |\n")
    ours.rows("| R1 | [~] x |\n| R9 | [ ] z |\n")
    bare = _lap(Documents="S7 NOTE: none", New="S3 NOTE: The window flickers.")
    (problem,) = _LISTS.release_problems(bare, _EARLIER, "lap", peer)
    assert "': R9 (" in problem
    assert _LISTS.release_problems("", (47, 4), "lap", peer) == []


def test_both_real_tables_are_read_and_not_found_empty() -> None:
    """With floors, since a reader that finds nothing would refuse nothing."""
    tasks = (_REPO_ROOT / "TASKS.md").read_text(encoding="utf-8")
    rows = _LISTS.our_rows(tasks)
    assert len(rows) >= 280 and sum(rows.values()) >= 200, "rows, and those done"
    assert "R230" in _LISTS.our_open_items(tasks), "the row marked [?]; see above"
    # The roadmap's reader counts the same rows as open (`docs/testing.md` §5.al).
    counted = read_task_rows(tasks, "")
    not_done = [row for row in counted.live if not row_closed(row, counted)]
    assert sorted(_LISTS.our_open_items(tasks)) == sorted(not_done)
    table = "| Id | Item |\n|---|---|\n| US-86 | **Read** | x |\n| — | None open | |\n"
    assert _LISTS._THEIR_ROW.findall(table) == ["US-86"]


def test_every_lap_we_sent_left_nothing_of_ours_out() -> None:
    """At the commit that sent it, whoever marked it as sent: `--announce` asks this
    first, and a lap marked by hand would have passed nobody."""
    shallow = _LISTS.git(_REPO_ROOT, "rev-parse", "--is-shallow-repository")
    if shallow is None or shallow.strip() != "false":
        pytest.skip("shallow clone: the commits that sent the laps are not in it")
    folder = _REPO_ROOT / "docs" / "handshake" / "outbound"
    asked = []
    for path in sorted(folder.glob("round-*.md")):
        place = _LISTS.place_of(path.name)
        text = path.read_text(encoding="utf-8")
        if place is None or place < (48, 2) or not _LISTS._SENT.search(text):
            continue
        edited = _LISTS.git(_REPO_ROOT, "status", "--porcelain", "--", str(path))
        at = None if edited else _LISTS.commit_of(path)
        assert _LISTS.our_side_problems(text, place, path.name, at) == []
        asked.append(place)
    assert {(48, 2), (48, 4)} <= set(asked), "found no lap to ask it of"
