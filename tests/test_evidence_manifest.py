"""`scripts/evidence_manifest.py`: the checks that keep HR-2's manifest a promise.

Each case builds a real repository in a temporary directory the way HR-2 §5 says
a move is made: a run folder on `main`, an orphan `evidence` commit holding the
whole folder byte for byte, then a removal commit on `main` that deletes the
folder (keeping its README) and adds `docs/evidence-manifest.tsv`. Every check is
shown holding on that, then failing on one specific breakage, so none of them
can pass by finding nothing.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import evidence_manifest as em  # needs the path line above

FOLDER = "docs/handshake/artifactsround99"
FILES = {
    f"{FOLDER}/README.md": b"# round 99\n",
    f"{FOLDER}/full.log": b"track 1 ok\ntrack 2 ok\n",
    f"{FOLDER}/report.json": b'{"ok": true}\n',
}
HEADER = "path\tbytes\tsha256\tevidence_commit\tlast_default_commit"


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def _rows(evidence: str, last: str, files: dict[str, bytes]) -> str:
    lines = [HEADER]
    for path in sorted(files):
        data = files[path]
        digest = hashlib.sha256(data).hexdigest()
        lines.append(f"{path}\t{len(data)}\t{digest}\t{evidence}\t{last}")
    return "\n".join(lines) + "\n"


def _moved(tmp_path: Path, files: dict[str, bytes] = FILES) -> dict[str, str | Path]:
    """A repository after a move: (root, evidence commit, last default, removal)."""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    for path, data in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "a run filed on main")
    last = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", "--orphan", "evidence")
    _git(root, "rm", "-q", "-r", "--cached", ".")
    _git(root, "add", FOLDER)
    _git(root, "commit", "-q", "-m", "evidence: round 99")
    evidence = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", "-f", "main")
    for path in files:
        if not path.endswith("README.md"):
            _git(root, "rm", "-q", path)
    (root / "docs" / "evidence-manifest.tsv").write_text(_rows(evidence, last, files))
    _git(root, "add", "docs/evidence-manifest.tsv")
    _git(root, "commit", "-q", "-m", "the move")
    removal = _git(root, "rev-parse", "HEAD")
    return {"root": root, "evidence": evidence, "last": last, "removal": removal}


def _run(root: Path, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = em.main(["--root", str(root), *args])
    return code, out.getvalue()


@pytest.fixture
def moved(tmp_path: Path) -> dict[str, str | Path]:
    return _moved(tmp_path)


def _root(moved: dict[str, str | Path]) -> Path:
    root = moved["root"]
    assert isinstance(root, Path)
    return root


def test_a_correct_move_passes_every_check(moved: dict[str, str | Path]) -> None:
    root = _root(moved)
    assert _run(root, "format", "--base", "HEAD^") == (
        0,
        "evidence format: 0 problem(s)\n",
    )
    code, out = _run(root, "rows")
    assert code == 0 and "3 examined" in out, out
    code, out = _run(root, "branch")
    assert code == 0 and "1 examined" in out, out
    assert _run(root, "tags")[0] == 0
    code, out = _run(root, "move", "--removal", str(moved["removal"]), FOLDER)
    assert code == 0, out


def test_rows_since_the_base_examine_only_what_was_added(
    moved: dict[str, str | Path],
) -> None:
    code, out = _run(_root(moved), "rows", "--since", "HEAD")
    assert code == 0 and "0 examined" in out, out


def test_a_row_that_does_not_match_its_file_fails(moved: dict[str, str | Path]) -> None:
    root = _root(moved)
    wrong = dict(FILES)
    wrong[f"{FOLDER}/full.log"] = b"not what was filed\n"
    manifest = root / "docs" / "evidence-manifest.tsv"
    manifest.write_text(_rows(str(moved["evidence"]), str(moved["last"]), wrong))
    code, out = _run(root, "rows")
    assert code == 1 and "full.log: " in out and "its row says" in out, out


def test_a_changed_or_removed_row_breaks_append_only(
    moved: dict[str, str | Path],
) -> None:
    root = _root(moved)
    manifest = root / "docs" / "evidence-manifest.tsv"
    lines = manifest.read_text().splitlines(keepends=True)
    manifest.write_text("".join(lines[:-1]))
    code, out = _run(root, "format", "--base", "HEAD")
    assert code == 1 and "has been removed" in out, out
    manifest.write_text("".join(lines).replace("\t22\t", "\t23\t"))
    code, out = _run(root, "format", "--base", "HEAD")
    assert code == 1 and "has been changed" in out, out


def test_an_evidence_commit_that_changes_a_file_breaks_the_branch(
    moved: dict[str, str | Path],
) -> None:
    root = _root(moved)
    _git(root, "checkout", "-q", "evidence")
    (root / FOLDER / "full.log").write_bytes(b"rewritten\n")
    _git(root, "commit", "-q", "-am", "an edit, which evidence never takes")
    _git(root, "checkout", "-q", "-f", "main")
    code, out = _run(root, "branch")
    assert code == 1 and "changes or removes a file" in out, out


def test_a_merge_on_evidence_breaks_the_branch(moved: dict[str, str | Path]) -> None:
    root = _root(moved)
    _git(root, "checkout", "-q", "evidence")
    _git(
        root,
        "merge",
        "-q",
        "--allow-unrelated-histories",
        "-s",
        "ours",
        "main",
        "-m",
        "a merge, which evidence never takes",
    )
    _git(root, "checkout", "-q", "-f", "main")
    code, out = _run(root, "branch")
    assert code == 1 and "parents" in out, out


def test_a_tag_on_evidence_fails(moved: dict[str, str | Path]) -> None:
    root = _root(moved)
    _git(root, "tag", "v9.9.9", str(moved["evidence"]))
    code, out = _run(root, "tags")
    assert code == 1 and "refs/tags/v9.9.9" in out, out


def test_a_deleted_path_without_a_row_fails_the_move(
    moved: dict[str, str | Path],
) -> None:
    root = _root(moved)
    partial = {p: d for p, d in FILES.items() if not p.endswith("report.json")}
    _git(root, "checkout", "-q", "HEAD^")
    for path in FILES:
        if not path.endswith("README.md"):
            _git(root, "rm", "-q", path)
    (root / "docs" / "evidence-manifest.tsv").write_text(
        _rows(str(moved["evidence"]), str(moved["last"]), partial)
    )
    _git(root, "add", "docs/evidence-manifest.tsv")
    _git(root, "commit", "-q", "-m", "a move that forgot a row")
    code, out = _run(root, "move", "--removal", "HEAD", FOLDER)
    assert code == 1 and "report.json: deleted by" in out, out


def test_a_folder_whose_trees_differ_fails_the_move(
    moved: dict[str, str | Path],
) -> None:
    root = _root(moved)
    _git(root, "checkout", "-q", "evidence")
    (root / FOLDER / "extra.txt").write_text("not on main\n")
    _git(root, "add", FOLDER)
    _git(root, "commit", "-q", "-m", "evidence with one more file")
    other = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", "-f", str(moved["last"]))
    for path in FILES:
        if not path.endswith("README.md"):
            _git(root, "rm", "-q", path)
    (root / "docs" / "evidence-manifest.tsv").write_text(
        _rows(other, str(moved["last"]), FILES)
    )
    _git(root, "add", "docs/evidence-manifest.tsv")
    _git(root, "commit", "-q", "-m", "a move whose evidence tree differs")
    code, out = _run(root, "move", "--removal", "HEAD", FOLDER)
    assert code == 1 and "tree" in out and FOLDER in out, out


def test_a_move_check_of_no_folders_is_refused(moved: dict[str, str | Path]) -> None:
    code, out = _run(_root(moved), "move", "--removal", str(moved["removal"]))
    assert code == 1 and "not a check" in out, out


def test_before_the_move_there_is_nothing_to_check_and_it_says_so(
    tmp_path: Path,
) -> None:
    root = tmp_path / "plain"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / "a.txt").write_text("a\n")
    _git(root, "add", "a.txt")
    _git(root, "commit", "-q", "-m", "one")
    for mode in ("format", "rows", "branch", "tags"):
        code, out = _run(root, mode)
        assert code == 0, (mode, out)
    assert "0 examined" in _run(root, "rows")[1]


def test_laps_reports_citation_failures_and_nothing_else(
    moved: dict[str, str | Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`laps` re-checks citations (LSL.4). An old lap's other findings were its
    own round's business, so a REFUSED A3 must not fail the evidence job, and a
    REFUSED LSL.4 must."""
    from dataclasses import dataclass

    from laplang import cli

    root = _root(moved)
    lap = root / "docs" / "handshake" / "outbound" / "round-99-lap-01.md"
    lap.parent.mkdir(parents=True, exist_ok=True)
    lap.write_text(
        f"evidence: platterpus@{str(moved['evidence'])[:12]}:{FOLDER}/full.log\n"
    )

    @dataclass
    class P:
        rule: str
        severity: str
        line: int
        message: str

    @dataclass
    class L:
        problems: list[P]

    found = [P("A3", "REFUSED", 3, "not about evidence")]
    monkeypatch.setattr(cli, "check_path", lambda path, root: L(found))
    assert em.check_laps(root) == ([], 1)
    found.append(P("LSL.4", "REFUSED", 1, "hashes differently"))
    problems, examined = em.check_laps(root)
    assert examined == 1 and len(problems) == 1 and "hashes differently" in problems[0]


def test_unchanged_holds_before_the_removal_and_says_when_a_file_drifted(
    moved: dict[str, str | Path],
) -> None:
    """HR-2.1 b: before the removal merges, each moved folder on the default
    branch must equal its tree at the evidence commit. Run against the commit
    the evidence was built from (`last`), then against one that changed a file."""
    root = _root(moved)
    code, out = _run(root, "unchanged", "--ref", str(moved["last"]))
    assert code == 0 and "1 examined" in out, out
    _git(root, "checkout", "-q", "-b", "drift", str(moved["last"]))
    (root / FOLDER / "full.log").write_bytes(b"edited after the build\n")
    _git(root, "commit", "-q", "-am", "a file changed after the build")
    _git(root, "checkout", "-q", "-f", str(moved["removal"]))
    code, out = _run(root, "unchanged", "--ref", "drift")
    assert code == 1 and "changed after the build" in out, out


def test_unchanged_skips_a_folder_already_removed(moved: dict[str, str | Path]) -> None:
    """After the removal merges only the README is left, and the check is over:
    it examines nothing rather than failing every later push."""
    code, out = _run(_root(moved), "unchanged", "--ref", str(moved["removal"]))
    assert code == 0 and "0 examined" in out, out


def test_a_removal_that_deletes_a_file_that_stays_fails_the_move(
    moved: dict[str, str | Path],
) -> None:
    root = _root(moved)
    _git(root, "rm", "-q", f"{FOLDER}/README.md")
    _git(root, "commit", "-q", "-m", "the README went too")
    code, out = _run(root, "move", "--removal", "HEAD", FOLDER)
    assert code == 1 and "stays on the default branch" in out, out


def test_what_stays_on_the_default_branch() -> None:
    assert em.stays_on_default("docs/handshake/artifactsround32/README.md")
    assert em.stays_on_default("docs/handshake/outbound/artifacts/lsl-amendments-1.md")
    assert not em.stays_on_default(
        "docs/handshake/outbound/artifacts/round-15-lap-13-run-report.json"
    )
    assert "docs/handshake/outbound/artifacts" in em.MOVING_FOLDERS


#: A run file named the way the fork's 2026-10-13 run names its album folders,
#: with a ratio colon and a single angle quote. git quotes such a path unless asked
#: for `-z`, and the quoted form matches no manifest row.
NON_ASCII: dict[str, bytes] = {
    **FILES,
    f"{FOLDER}/full acceptance\u2236 angle\u2039bracket.log": b"track 3 ok\n",
}


def test_a_moved_path_with_non_ascii_bytes_matches_its_row(tmp_path: Path) -> None:
    """Found verifying the fork's move (round 33): 29 of its 997 deleted paths hold
    non-ASCII bytes, and the move check read each one in git's quoted form, so it
    reported a missing manifest row the manifest has."""
    moved = _moved(tmp_path, NON_ASCII)
    root = _root(moved)
    code, out = _run(root, "move", "--removal", str(moved["removal"]), FOLDER)
    assert code == 0, out
    code, out = _run(root, "rows")
    assert code == 0 and "4 examined" in out, out


def test_the_committed_manifest_is_well_formed_and_sorted() -> None:
    """CI's evidence job checks the manifest's format, order included, but only
    in CI: the 2026-11-03 filing appended its 155 rows at the end, passed every
    local test, and failed `gitleaks` on the pull request. The same parser runs
    here on the committed file, so a filing is checked before it is pushed."""
    from laplang.evidence import parse_manifest

    text = (
        Path(__file__).resolve().parents[1] / "docs" / "evidence-manifest.tsv"
    ).read_text(encoding="utf-8")
    rows, problems = parse_manifest(text)
    assert len(rows) >= 1800, "the manifest was not read"
    assert problems == [], problems[:5]


# --- HR-2.2 (protocol v12): the six-field manifest, read in both shapes ----------

_C1 = "a" * 40
_C2 = "b" * 40
_C3 = "c" * 40
_SHA = "d" * 64


def _five(*rows: tuple[str, str]) -> str:
    from laplang.evidence import HEADER

    body = "".join(f"{p}\t10\t{_SHA}\t{_C1}\t{last}\n" for p, last in rows)
    return HEADER + "\n" + body


def _six(*rows: tuple[str, str, str]) -> str:
    from laplang.evidence import HEADER_SIX

    body = "".join(f"{p}\t10\t{_SHA}\t{_C1}\t{last}\t{fix}\n" for p, last, fix in rows)
    return HEADER_SIX + "\n" + body


def test_a_five_field_and_a_six_field_manifest_read_alike() -> None:
    """HR-2.2 f: every reader reads both shapes before either side changes its
    own; a five-field row's correcting_commit is empty."""
    from laplang.evidence import parse_manifest

    five, p5 = parse_manifest(_five(("a/README.md", ""), ("a/x.txt", "")))
    six, p6 = parse_manifest(_six(("a/README.md", "", _C2), ("a/x.txt", "", "")))
    assert p5 == [] and p6 == [], (p5, p6)
    assert five["a/README.md"].correcting_commit == ""
    assert six["a/README.md"].correcting_commit == _C2
    assert six["a/x.txt"].same_but_correcting(five["a/x.txt"])
    assert six["a/x.txt"] == five["a/x.txt"]


def test_a_row_must_have_as_many_fields_as_its_header() -> None:
    """A five-field row under the six-field header, and the reverse, are refused,
    as is a correcting_commit that is not a full commit."""
    from laplang.evidence import HEADER, HEADER_SIX, parse_manifest

    short = HEADER_SIX + f"\na/x.txt\t10\t{_SHA}\t{_C1}\t\n"
    long = HEADER + f"\na/x.txt\t10\t{_SHA}\t{_C1}\t\t{_C2}\n"
    bad = HEADER_SIX + f"\na/x.txt\t10\t{_SHA}\t{_C1}\t\tabc123\n"
    assert any("not 6" in p for p in parse_manifest(short)[1])
    assert any("not 5" in p for p in parse_manifest(long)[1])
    assert any("correcting_commit" in p for p in parse_manifest(bad)[1])


def test_correcting_commit_may_be_filled_and_replaced_but_never_emptied(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """HR-2.2 b: the manifest stays append-only but for one field, which may be
    filled and later replaced, never emptied; every other field still may not
    change. Read through `_base_rows_kept`, the append-only check CI runs."""
    import evidence_manifest as em

    texts: dict[str | None, str] = {}
    monkeypatch.setattr(em, "manifest_text", lambda _root, ref: texts.get(ref))
    from laplang.evidence import parse_manifest

    def kept(before: str, after: str) -> list[str]:
        texts["base"] = before
        return em._base_rows_kept(tmp_path, "base", parse_manifest(after)[0])

    five = _five(("a/README.md", ""))
    assert kept(five, _six(("a/README.md", "", ""))) == [], "the shape change"
    assert kept(five, _six(("a/README.md", "", _C2))) == [], "filled"
    filled = _six(("a/README.md", "", _C2))
    assert kept(filled, _six(("a/README.md", "", _C3))) == [], "replaced"
    emptied = kept(filled, _six(("a/README.md", "", "")))
    assert emptied and "emptied" in emptied[0], emptied
    changed = kept(five, _six(("a/README.md", _C3, "")))
    assert changed and "has been changed" in changed[0], changed


def _git_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "runs" / "run1").mkdir(parents=True)
    (root / "docs").mkdir()
    for args in (
        ["init", "-q", "-b", "main"],
        ["config", "user.email", "t@example.invalid"],
        ["config", "user.name", "t"],
    ):
        subprocess.run(["git", "-C", str(root), *args], check=True)
    return root


def _commit(root: Path, message: str) -> str:
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", message], check=True)
    return subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _write_manifest(root: Path, readme: bytes, correcting: str) -> None:
    from laplang.evidence import HEADER_SIX

    digest = hashlib.sha256(readme).hexdigest()
    row = (
        f"runs/run1/README.md\t{len(readme)}\t{digest}\t{'a' * 40}\t{'b' * 40}"
        f"\t{correcting}\n"
    )
    (root / "docs" / "evidence-manifest.tsv").write_text(HEADER_SIX + "\n" + row)


def test_hr_2_2_d_reads_a_default_branch_copy_against_its_row(tmp_path: Path) -> None:
    """HR-2.2 d (protocol v12): a README the default branch still holds is the
    row's bytes while correcting_commit is empty; once corrected, it fails until
    the row names the correcting commit, and then passes."""
    import evidence_trees

    root = _git_repo(tmp_path)
    filed = b"# run 1\n"
    (root / "runs" / "run1" / "README.md").write_bytes(filed)
    _write_manifest(root, filed, "")
    _commit(root, "file run 1")
    problems, examined = evidence_trees.check_default_copies(root, "HEAD")
    assert (problems, examined) == ([], 1)

    (root / "runs" / "run1" / "README.md").write_bytes(b"# run 1, corrected\n")
    fix = _commit(root, "correct the README")
    problems, _ = evidence_trees.check_default_copies(root, "HEAD")
    assert problems and "correcting_commit is empty" in problems[0], problems

    _write_manifest(root, filed, fix)
    _commit(root, "name the correcting commit")
    problems, examined = evidence_trees.check_default_copies(root, "HEAD")
    assert (problems, examined) == ([], 1), problems

    _write_manifest(root, filed, "c" * 40)
    _commit(root, "name a commit that is not there")
    problems, _ = evidence_trees.check_default_copies(root, "HEAD")
    assert problems and "not an ancestor" in problems[0], problems


def test_the_committed_manifest_has_six_fields_and_its_default_copies_match() -> None:
    """Our manifest is at six fields from 2026-12-08 (HR-2.2 f's last step), and
    every row the default branch holds matches its copy there."""
    import evidence_trees
    from laplang.evidence import HEADER_SIX

    root = Path(__file__).resolve().parents[1]
    first = (root / "docs" / "evidence-manifest.tsv").read_text().split("\n", 1)[0]
    assert first == HEADER_SIX
    problems, examined = evidence_trees.check_default_copies(root, "HEAD")
    assert examined >= 10, f"only {examined} row(s) on the default branch were read"
    assert problems == [], problems


# --- the one rewrite: 2026-12-19, the owner's word (TASKS R394) ----------------
#
# The evidence branch was rewritten once so that no file on it names the owner's
# home folder. Every commit got a new ID (a commit map, HR-1's shape), files that
# named the folder got new bytes, and the new branch waits under a second name
# until the owner swaps it in. These build that in miniature.

STAGED = "evidence-purged"


def _rewritten(moved: dict[str, str | Path]) -> tuple[Path, str]:
    """`moved`, after a rewrite: a `STAGED` branch holding the folder with
    `full.log` changed, its map, and the manifest moved to it. Not committed, so
    `--base HEAD` is the manifest from before the rewrite."""
    root = _root(moved)
    _git(root, "checkout", "-q", "--orphan", STAGED, str(moved["evidence"]))
    (root / FOLDER / "full.log").write_bytes(b"track 1 ok\n")
    _git(root, "add", FOLDER)
    _git(root, "commit", "-q", "-m", "evidence: round 99")
    new = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", "-f", "main")
    maps = root / "docs" / "handshake"
    (maps / "commit-map-2099-01-01.txt").write_text(
        f"old new\n{moved['evidence']} {new}\n"
    )
    after = dict(FILES)
    after[f"{FOLDER}/full.log"] = b"track 1 ok\n"
    (root / "docs" / "evidence-manifest.tsv").write_text(
        _rows(new, str(moved["last"]), after)
    )
    return root, new


def test_a_row_carried_through_the_rewrite_keeps_append_only(
    moved: dict[str, str | Path],
) -> None:
    root, _ = _rewritten(moved)
    assert _run(root, "format", "--base", "HEAD")[0] == 0
    code, out = _run(root, "rows", "--since", "HEAD")
    assert code == 0 and "3 examined" in out, out
    code, out = _run(root, "branch")
    assert code == 0 and "2 examined" in out, out  # both names, one commit each


def test_a_row_changed_any_other_way_still_breaks_append_only(
    moved: dict[str, str | Path],
) -> None:
    """The map moves a row's commit; it does not license any other edit."""
    root, new = _rewritten(moved)
    manifest = root / "docs" / "evidence-manifest.tsv"
    # A commit the map does not name: the old row, with only its hash changed.
    manifest.write_text(manifest.read_text().replace(new, str(moved["evidence"])))
    code, out = _run(root, "format", "--base", "HEAD")
    assert code == 1 and "full.log: its row at HEAD has been changed" in out, out
    # The mapped commit, with a different last_default_commit.
    manifest.write_text(
        manifest.read_text()
        .replace(str(moved["evidence"]), new)
        .replace(str(moved["last"]), "f" * 40)
    )
    code, out = _run(root, "format", "--base", "HEAD")
    assert code == 1 and out.count("has been changed") == 3, out


def test_a_rewritten_row_is_checked_against_its_new_file(
    moved: dict[str, str | Path],
) -> None:
    """`format` trusts nothing about the new bytes; `rows` reads them."""
    root, _ = _rewritten(moved)
    manifest = root / "docs" / "evidence-manifest.tsv"
    manifest.write_text(manifest.read_text().replace("\t11\t", "\t12\t"))
    code, out = _run(root, "rows", "--since", "HEAD")
    assert code == 1 and "full.log: 11 bytes, its row says 12" in out, out


def test_after_the_swap_only_evidence_answers(moved: dict[str, str | Path]) -> None:
    """Without the staged name, a commit only it reached is off the branch."""
    root, _ = _rewritten(moved)
    _git(root, "branch", "-q", "-D", STAGED)
    code, out = _run(root, "rows", "--since", "HEAD")
    assert code == 1 and "no origin to read the evidence branch from" in out, out
