"""Evidence citations in the lap checker (HR-2 §6, protocol v9).

After the move, run evidence lives on an orphan `evidence` branch and a lap cites
it as `<repo>@<evidence commit>:<path>` with its SHA-256. These drive
`laplang.refs.Trees` against real repositories built in a temporary directory:
a "GitHub" repository with `main` and `evidence`, and a session's clone that
fetched `main` only, which is what §7's refspec leaves a session with.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from laplang.evidence import (  # needs the path line above
    HEADER,
    STRICT_ENV,
    parse_manifest,
)
from laplang.model import Side
from laplang.refs import Trees, parse_artifact

RUN = "docs/handshake/artifactsround99/round99full.log"
LOG = b"line one\nline two\nline three\n"


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def _manifest(rows: list[tuple[str, bytes, str]]) -> str:
    lines = [HEADER]
    for path, data, commit in sorted(rows):
        sha = hashlib.sha256(data).hexdigest()
        lines.append(f"{path}\t{len(data)}\t{sha}\t{commit}\t{'b' * 40}")
    return "\n".join(lines) + "\n"


def _world(tmp_path: Path, *, row_data: bytes | None = LOG) -> dict[str, object]:
    """A remote with `main` and an orphan `evidence`, and a clone of `main` only."""
    remote = tmp_path / "remote"
    remote.mkdir()
    _git(remote, "init", "-q", "-b", "main")
    _git(remote, "config", "uploadpack.allowFilter", "true")
    _git(remote, "config", "uploadpack.allowAnySHA1InWant", "true")
    (remote / "README.md").write_text("main\n")
    _git(remote, "add", "README.md")
    _git(remote, "commit", "-q", "-m", "main one")
    # The evidence branch: an orphan commit holding the run file.
    _git(remote, "checkout", "-q", "--orphan", "evidence")
    _git(remote, "rm", "-q", "-r", "--cached", ".")
    (remote / "README.md").unlink()
    run = remote / RUN
    run.parent.mkdir(parents=True)
    run.write_bytes(LOG)
    _git(remote, "add", RUN)
    _git(remote, "commit", "-q", "-m", "evidence: one run")
    evidence_commit = _git(remote, "rev-parse", "HEAD")
    _git(remote, "checkout", "-q", "-f", "main")
    # The manifest row lands on main afterwards (HR-2 §10).
    if row_data is not None:
        (remote / "docs").mkdir(exist_ok=True)
        (remote / "docs" / "evidence-manifest.tsv").write_text(
            _manifest([(RUN, row_data, evidence_commit)])
        )
        _git(remote, "add", "docs/evidence-manifest.tsv")
        _git(remote, "commit", "-q", "-m", "manifest")
    clone = tmp_path / "clone"
    subprocess.run(
        [
            "git",
            "clone",
            "-q",
            "--single-branch",
            "--branch",
            "main",
            f"file://{remote}",
            str(clone),
        ],
        check=True,
        capture_output=True,
    )
    return {"remote": remote, "clone": clone, "evidence": evidence_commit}


def _resolve(root: Path, token: str) -> tuple[str, str]:
    ref = parse_artifact(token)
    assert ref is not None, token
    got = Trees({"platterpus": root, "cyanrip": None}, {"platterpus": "HEAD"}).artifact(
        ref, "platterpus"
    )
    return got.outcome, got.message


def test_a_filed_citation_is_fetched_by_hash_and_resolves(tmp_path: Path) -> None:
    """The session never fetched `evidence`: the checker fetches the one commit
    into a temporary repository and checks the file against its row."""
    world = _world(tmp_path)
    clone = world["clone"]
    assert isinstance(clone, Path)
    assert "evidence" not in _git(clone, "branch", "-a")
    outcome, message = _resolve(clone, f"platterpus@{world['evidence']}:{RUN}:2-3")
    assert outcome == "ok", message
    # The working clone was not made shallow or given the branch (§7).
    assert _git(clone, "rev-parse", "--is-shallow-repository") == "false"
    assert "evidence" not in _git(clone, "branch", "-a")


def test_a_line_range_past_the_file_is_still_refused(tmp_path: Path) -> None:
    world = _world(tmp_path)
    clone = world["clone"]
    assert isinstance(clone, Path)
    outcome, _ = _resolve(clone, f"platterpus@{world['evidence']}:{RUN}:2-9")
    assert outcome == "refused"


def test_a_file_that_does_not_hash_to_its_row_is_refused(tmp_path: Path) -> None:
    world = _world(tmp_path, row_data=b"not the bytes that were filed\n")
    clone = world["clone"]
    assert isinstance(clone, Path)
    outcome, message = _resolve(clone, f"platterpus@{world['evidence']}:{RUN}")
    assert outcome == "refused" and "manifest row says" in message


def test_an_evidence_commit_with_no_manifest_row_is_refused(tmp_path: Path) -> None:
    """HR-2 §6b: the row comes first. The clone here holds the evidence branch, so
    the commit is visibly on it, and the missing row is the refusal."""
    world = _world(tmp_path, row_data=None)
    clone = world["clone"]
    assert isinstance(clone, Path)
    _git(
        clone,
        "fetch",
        "-q",
        "origin",
        "+refs/heads/evidence:refs/remotes/origin/evidence",
    )
    outcome, message = _resolve(clone, f"platterpus@{world['evidence']}:{RUN}")
    assert outcome == "refused" and "no row" in message


def test_a_citation_made_before_the_move_keeps_the_old_rules(tmp_path: Path) -> None:
    """§6d: a commit on the ref of record resolves as it always did, even though
    its path now has a manifest row (the row's commit is on `evidence`)."""
    world = _world(tmp_path)
    clone = world["clone"]
    assert isinstance(clone, Path)
    head = _git(clone, "rev-parse", "HEAD")
    outcome, message = _resolve(clone, f"platterpus@{head}:README.md")
    assert outcome == "ok", message


def test_a_commit_that_cannot_be_fetched_is_unchecked_and_strict_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _world(tmp_path)
    clone = world["clone"]
    assert isinstance(clone, Path)
    _git(clone, "remote", "set-url", "origin", f"file://{tmp_path}/nowhere")
    token = f"platterpus@{world['evidence']}:{RUN}"
    monkeypatch.delenv(STRICT_ENV, raising=False)
    outcome, message = _resolve(clone, token)
    assert outcome == "unchecked" and message.startswith("UNCHECKED")
    monkeypatch.setenv(STRICT_ENV, "1")
    outcome, message = _resolve(clone, token)
    assert outcome == "refused" and "evidence job" in message


def test_a_commit_off_the_evidence_branch_is_refused(tmp_path: Path) -> None:
    """A manifest row naming a commit that `evidence` does not reach: the file is
    right, the branch is wrong (§6a)."""
    world = _world(tmp_path)
    remote = world["remote"]
    clone = world["clone"]
    assert isinstance(remote, Path) and isinstance(clone, Path)
    _git(remote, "checkout", "-q", "-b", "elsewhere", str(world["evidence"]))
    (remote / "extra.txt").write_text("x\n")
    _git(remote, "add", "extra.txt")
    _git(remote, "commit", "-q", "-m", "not evidence")
    stray = _git(remote, "rev-parse", "HEAD")
    _git(remote, "checkout", "-q", "main")
    (remote / "docs" / "evidence-manifest.tsv").write_text(
        _manifest([(RUN, LOG, stray)])
    )
    _git(remote, "commit", "-q", "-am", "row naming a stray commit")
    _git(clone, "pull", "-q", "--ff-only")
    outcome, message = _resolve(clone, f"platterpus@{stray}:{RUN}")
    assert outcome == "refused" and "not reachable" in message


def test_the_manifest_parser_names_every_way_a_row_breaks_hr2_section_4() -> None:
    good = f"{RUN}\t3\t{'a' * 64}\t{'c' * 40}\t"
    rows, problems = parse_manifest(f"{HEADER}\n{good}\n")
    assert problems == [] and RUN in rows and rows[RUN].last_default_commit == ""
    broken = "\n".join(
        [
            HEADER,
            f"z\t3\t{'a' * 64}\t{'c' * 40}\t",
            f"a\tx\t{'A' * 64}\tabc\tdef",
            f"/abs\t1\t{'a' * 64}\t{'c' * 40}\t",
            f"z\t3\t{'a' * 64}\t{'c' * 40}\t",
            "too\tfew",
        ]
    )
    _, problems = parse_manifest(broken)
    text = " | ".join(problems)
    for expected in (
        "does not end with a newline",
        "bytes is not a whole number",
        "sha256 is not 64",
        "evidence_commit is not a full",
        "last_default_commit is neither",
        "not a plain repository path",
        "has a second row",
        "cells, not 5",
    ):
        assert expected in text, (expected, problems)
    _, problems = parse_manifest(
        f"{HEADER}\nb\t1\t{'a' * 64}\t{'c' * 40}\t\na\t1\t{'a' * 64}\t{'c' * 40}\t\n"
    )
    assert any("out of order" in p for p in problems)
    assert parse_manifest("wrong header\n")[1]


def test_an_old_citation_of_a_moved_file_still_resolves_at_its_default_commit(
    tmp_path: Path,
) -> None:
    """§6d, the case that matters: a lap written before the move cites a run file
    at a default-branch commit; after the move that path HAS a manifest row. The
    citation keeps the old rules (the commit is on the ref of record), rather than
    being refused for naming a commit that `evidence` does not reach."""
    world = _world(tmp_path, row_data=None)
    remote = world["remote"]
    assert isinstance(remote, Path)
    (remote / RUN).parent.mkdir(parents=True, exist_ok=True)
    (remote / RUN).write_bytes(LOG)
    _git(remote, "add", RUN)
    _git(remote, "commit", "-q", "-m", "a run filed on main, before the move")
    before_move = _git(remote, "rev-parse", "HEAD")
    _git(remote, "rm", "-q", RUN)
    (remote / "docs").mkdir(exist_ok=True)  # `git rm` took the emptied folders
    (remote / "docs" / "evidence-manifest.tsv").write_text(
        HEADER
        + "\n"
        + f"{RUN}\t{len(LOG)}\t{hashlib.sha256(LOG).hexdigest()}\t"
        + f"{world['evidence']}\t{before_move}\n"
    )
    _git(remote, "add", "docs/evidence-manifest.tsv")
    _git(remote, "commit", "-q", "-m", "the move: removal and manifest")
    clone = world["clone"]
    assert isinstance(clone, Path)
    _git(clone, "pull", "-q", "--ff-only")
    outcome, message = _resolve(clone, f"platterpus@{before_move[:12]}:{RUN}:1-3")
    assert outcome == "ok", message


def test_the_fetcher_fetches_a_commit_once_and_reads_trees_it_lacks(
    tmp_path: Path,
) -> None:
    """A second file of one commit costs a `git show`, not a second fetch; and
    §5d's tree comparison works on a commit only the remote holds."""
    from laplang.evidence import Fetcher

    world = _world(tmp_path)
    clone = world["clone"]
    assert isinstance(clone, Path)
    sha = str(world["evidence"])
    fetcher = Fetcher()
    assert fetcher.read(clone, sha, RUN) == LOG
    remote_url = _git(clone, "remote", "get-url", "origin")
    assert fetcher._fetched == {(remote_url, sha)}
    # With the remote gone, the cached commit still answers; a new one cannot.
    _git(clone, "remote", "set-url", "origin", f"file://{tmp_path}/nowhere")
    fetcher._temps[f"file://{tmp_path}/nowhere"] = fetcher._temps[remote_url]
    fetcher._fetched.add((f"file://{tmp_path}/nowhere", sha))
    assert fetcher.read(clone, sha, RUN) == LOG
    folder = RUN.rsplit("/", 1)[0]
    remote = world["remote"]
    assert isinstance(remote, Path)
    assert fetcher.object_id(clone, sha, folder) == _git(
        remote, "rev-parse", f"{sha}:{folder}"
    )
    assert fetcher.object_id(clone, "f" * 40, folder) is None


def _second_evidence_commit(remote: Path) -> str:
    """Add a commit on top of `evidence` in `remote`, as each filing does."""
    _git(remote, "checkout", "-q", "evidence")
    later = remote / "docs/handshake/artifactsround99/round99probe.txt"
    later.write_bytes(b"a later filing\n")
    _git(remote, "add", str(later.relative_to(remote)))
    _git(remote, "commit", "-q", "-m", "evidence: a later run")
    tip = _git(remote, "rev-parse", "HEAD")
    _git(remote, "checkout", "-q", "-f", "main")
    return tip


@pytest.mark.parametrize("tip_first", [False, True])
def test_reading_the_evidence_tip_does_not_cut_older_commits_off(
    tmp_path: Path, tip_first: bool
) -> None:
    """Round 41's lap 6 cited the full run's commit, then the over-read probe's
    commit on top of it, then the full run's again, and the last was refused as
    "not reachable from refs/heads/evidence": reading the tip had fetched it at
    depth 1, which marks it shallow, so git saw no parents behind it. Either
    order of reads must leave every older evidence commit on the branch."""
    from laplang.evidence import Fetcher

    world = _world(tmp_path)
    clone, remote = world["clone"], world["remote"]
    assert isinstance(clone, Path) and isinstance(remote, Path)
    old = str(world["evidence"])
    tip = _second_evidence_commit(remote)
    probe = "docs/handshake/artifactsround99/round99probe.txt"
    fetcher = Fetcher()
    if tip_first:
        assert fetcher.read(clone, tip, probe) == b"a later filing\n"
        assert fetcher.reachable_from_evidence(clone, old) is True
    else:
        assert fetcher.read(clone, old, RUN) == LOG
        assert fetcher.reachable_from_evidence(clone, old) is True
        assert fetcher.read(clone, tip, probe) == b"a later filing\n"
    assert fetcher.reachable_from_evidence(clone, old) is True
    assert fetcher.reachable_from_evidence(clone, tip) is True
    assert fetcher.read(clone, old, RUN) == LOG


def _lap_citing(tmp_path: Path, clone: Path, citation: str) -> list[str]:
    """Check a one-statement lap whose evidence is `citation`; the LSL.4 refusals."""
    from laplang.cli import check_path

    lap = tmp_path / "round-99-lap-02.md"
    lap.write_text(
        "HANDSHAKE-PROTOCOL: 9\nHANDSHAKE-ROUND: 99\nHANDSHAKE-LAP: 2\n"
        "HANDSHAKE-FROM: platterpus\nHANDSHAKE-VERDICT: OPEN\n\nLSL: 1\n\n"
        "S1 FACT measured: The run is filed.\n"
        f"  evidence: {citation}\n",
        encoding="utf-8",
    )
    checked = check_path(lap, root=clone, amendments=frozenset())
    return [
        p.message
        for p in checked.problems
        if p.severity == "REFUSED" and p.rule == "LSL.4"
    ]


def test_the_sha256_a_lap_writes_beside_a_citation_is_checked(tmp_path: Path) -> None:
    """HR-2 §6a cites evidence "with its SHA-256". Until 2026-10-15 the checker
    compared the file with its manifest row and never read the hash the lap
    wrote, so one wrong hex digit passed (round 33 lap 6 D2)."""
    world = _world(tmp_path)
    clone = world["clone"]
    assert isinstance(clone, Path)
    good = hashlib.sha256(LOG).hexdigest()
    bad = good[:-1] + ("0" if good[-1] != "0" else "1")
    cite = f"platterpus@{world['evidence']}:{RUN}"
    assert _lap_citing(tmp_path, clone, f"{cite} sha256 {good}") == []
    refused = _lap_citing(tmp_path, clone, f"{cite} sha256 {bad}")
    assert len(refused) == 1, refused
    assert f"the lap quotes {bad}" in refused[0], refused
    assert f"the file hashes {good}" in refused[0], refused


def test_a_quoted_value_that_is_not_a_sha256_is_refused(tmp_path: Path) -> None:
    world = _world(tmp_path)
    clone = world["clone"]
    assert isinstance(clone, Path)
    refused = _lap_citing(
        tmp_path, clone, f"platterpus@{world['evidence']}:{RUN} sha256 e8e1d9c7"
    )
    assert any("is not a SHA-256" in m for m in refused), refused


def test_a_quoted_sha256_on_an_ordinary_citation_is_checked_too(tmp_path: Path) -> None:
    """Not only evidence: a file on the default branch, cited with a hash, must
    hash to it as well."""
    world = _world(tmp_path)
    clone = world["clone"]
    assert isinstance(clone, Path)
    head = _git(clone, "rev-parse", "HEAD")
    right = hashlib.sha256(b"main\n").hexdigest()
    cite = f"platterpus@{head}:README.md"
    assert _lap_citing(tmp_path, clone, f"{cite} sha256 {right}") == []
    wrong = "0" * 64
    refused = _lap_citing(tmp_path, clone, f"{cite} sha256 {wrong}")
    assert any(f"the lap quotes {wrong}" in m for m in refused), refused


def test_an_evidence_citation_without_its_sha256_is_refused(tmp_path: Path) -> None:
    """TASKS R148: our round 39 lap 2 S6 cited a file on the fork's evidence
    branch with no hash, HR-2 §6a's form, and ours passed it; theirs refused it
    (their round 39 lap 3 S1)."""
    world = _world(tmp_path)
    clone = world["clone"]
    assert isinstance(clone, Path)
    cite = f"platterpus@{world['evidence']}:{RUN}"
    refused = _lap_citing(tmp_path, clone, cite)
    assert any("cited with its SHA-256" in m for m in refused), refused
    good = hashlib.sha256(LOG).hexdigest()
    assert _lap_citing(tmp_path, clone, f"{cite} sha256 {good}") == []


def test_an_evidence_citation_by_a_short_commit_is_refused(tmp_path: Path) -> None:
    """The same lap cited `cyanrip@60b545ed`: an evidence file names its full commit."""
    world = _world(tmp_path)
    clone = world["clone"]
    assert isinstance(clone, Path)
    full = world["evidence"]
    assert isinstance(full, str) and len(full) == 40
    good = hashlib.sha256(LOG).hexdigest()
    refused = _lap_citing(tmp_path, clone, f"platterpus@{full[:8]}:{RUN} sha256 {good}")
    assert any("full 40-character commit" in m for m in refused), refused


def test_an_ordinary_citation_still_needs_no_hash(tmp_path: Path) -> None:
    """A file on the default branch keeps the old rules (§6d): no hash needed."""
    world = _world(tmp_path)
    clone = world["clone"]
    assert isinstance(clone, Path)
    head = _git(clone, "rev-parse", "HEAD")
    assert _lap_citing(tmp_path, clone, f"platterpus@{head[:8]}:README.md") == []


# --- the 2026-12-19 rewrite, withdrawn (TASKS R394) ----------------------------
#
# The evidence branch was rewritten once, so that no file on it named the owner's
# home folder, pushed as `evidence-purged`, and its map committed on `main`. On
# the owner's word of 2026-12-21 ("Stay append-only") it was never swapped in:
# HR-2 §6a rests a citation on `refs/heads/evidence` alone, the map is withdrawn,
# and the manifest names `evidence`'s commits again. These build that in
# miniature; the map's file name is the withdrawn one, as on `main`.

REDACTED = b"line one\nline ~\nline three\n"
REPO_ROOT = Path(__file__).resolve().parents[1]


def _rewrite(world: dict[str, object], *, with_map: bool = True) -> str:
    """On the remote, as R394 left it: the evidence commit rebuilt with its file
    changed, on `evidence-purged`, and `main`'s manifest moved to it (with the
    withdrawn map beside it, unless `with_map` is False). Returns the new commit."""
    remote, clone = world["remote"], world["clone"]
    assert isinstance(remote, Path) and isinstance(clone, Path)
    old = str(world["evidence"])
    _git(remote, "checkout", "-q", "--orphan", "evidence-purged", old)
    (remote / RUN).write_bytes(REDACTED)
    _git(remote, "add", RUN)
    _git(remote, "commit", "-q", "-m", "evidence: one run, rewritten")
    new = _git(remote, "rev-parse", "HEAD")
    _git(remote, "checkout", "-q", "-f", "main")
    if with_map:
        maps = remote / "docs" / "handshake"
        maps.mkdir(parents=True, exist_ok=True)
        (maps / "commit-map-2026-12-19.txt").write_text(f"old new\n{old} {new}\n")
    (remote / "docs" / "evidence-manifest.tsv").write_text(
        _manifest([(RUN, REDACTED, new)])
    )
    _git(remote, "add", "docs")
    _git(remote, "commit", "-q", "-m", "the map, and the manifest moved")
    _git(clone, "pull", "-q", "--ff-only")
    return new


@pytest.mark.parametrize("with_map", [False, True])
def test_a_new_lap_citing_a_commit_only_evidence_purged_holds_is_refused(
    tmp_path: Path, with_map: bool
) -> None:
    """HR-2 §6a: "reachable from that repository's refs/heads/evidence". The
    file is right and its row names it; the branch is the one never swapped in.
    With the withdrawn map on `main` the refusal names that branch."""
    world = _world(tmp_path)
    clone = world["clone"]
    assert isinstance(clone, Path)
    new = _rewrite(world, with_map=with_map)
    digest = hashlib.sha256(REDACTED).hexdigest()
    refused = _lap_citing(tmp_path, clone, f"platterpus@{new}:{RUN} sha256 {digest}")
    assert len(refused) == 1, refused
    assert "refs/heads/evidence (HR-2 §6a)" in refused[0], refused
    assert ("`evidence-purged`" in refused[0]) is with_map, refused


def test_an_old_evidence_id_resolves_on_evidence_and_not_through_the_map(
    tmp_path: Path,
) -> None:
    """The rows come back to `evidence`'s commits, and an old ID is today's ID:
    read through the withdrawn map it would be the rewritten file, which hashes
    to nothing its restored row says."""
    world = _world(tmp_path)
    remote, clone = world["remote"], world["clone"]
    assert isinstance(remote, Path) and isinstance(clone, Path)
    _rewrite(world)
    old = str(world["evidence"])
    (remote / "docs" / "evidence-manifest.tsv").write_text(_manifest([(RUN, LOG, old)]))
    _git(remote, "commit", "-q", "-am", "the rows back on evidence")
    _git(clone, "pull", "-q", "--ff-only")
    outcome, message = _resolve(clone, f"platterpus@{old}:{RUN}:2-3")
    assert outcome == "ok", message
    digest = hashlib.sha256(LOG).hexdigest()
    assert _lap_citing(tmp_path, clone, f"platterpus@{old}:{RUN} sha256 {digest}") == []


def test_a_lap_read_as_a_record_is_offrecord_and_its_file_still_checked(
    tmp_path: Path,
) -> None:
    """The one lap `WITHDRAWN_BRANCH_CITED_BY` names: a citation of the withdrawn
    branch warns, never passes, and a line past the file or a file that does not
    hash to its row is refused all the same."""
    world = _world(tmp_path)
    remote, clone = world["remote"], world["clone"]
    assert isinstance(remote, Path) and isinstance(clone, Path)
    new = _rewrite(world)
    ref = parse_artifact(f"platterpus@{new}:{RUN}")
    assert ref is not None
    roots: dict[Side, Path | None] = {"platterpus": clone, "cyanrip": None}
    got = Trees(roots, {"platterpus": "HEAD"}, withdrawn_record=True).artifact(
        ref, "platterpus"
    )
    assert got.outcome == "offrecord" and "`evidence-purged` only" in got.message
    past = parse_artifact(f"platterpus@{new}:{RUN}:2-9")
    assert past is not None
    got = Trees(roots, {"platterpus": "HEAD"}, withdrawn_record=True).artifact(
        past, "platterpus"
    )
    assert got.outcome == "refused", got
    (remote / "docs" / "evidence-manifest.tsv").write_text(
        _manifest([(RUN, b"other bytes\n", new)])
    )
    _git(remote, "commit", "-q", "-am", "a row that is wrong")
    _git(clone, "pull", "-q", "--ff-only")
    got = Trees(roots, {"platterpus": "HEAD"}, withdrawn_record=True).artifact(
        ref, "platterpus"
    )
    assert got.outcome == "refused" and "manifest row says" in got.message


#: Our round 46 lap 8's citations of the withdrawn branch's tip, counted when it
#: was released (the fork's round 46 lap 9 S4 counts the same 26).
LAP_8_CITATIONS_OF_THE_TIP = 26


def test_our_round_46_lap_8_is_a_record_and_its_bytes_in_a_new_lap_are_refused(
    tmp_path: Path,
) -> None:
    """The real lap, released before the owner's word: its 26 citations of
    `d7911853` warn and are never refused. The same bytes as our lap 10 are
    refused, each before anything is fetched, so the refusal needs no network."""
    from laplang.cli import check_path
    from laplang.evidence import WITHDRAWN_FILINGS

    lap8 = REPO_ROOT / "docs" / "handshake" / "outbound" / "round-46-lap-08.md"
    tip = "d79118534b859bedd7cf50b38f379820c385bd48"
    assert tip in WITHDRAWN_FILINGS
    text = lap8.read_text(encoding="utf-8")
    cited = [
        n
        for n, line in enumerate(text.splitlines(), 1)
        if f"evidence: platterpus@{tip}:" in line
    ]
    assert len(cited) == LAP_8_CITATIONS_OF_THE_TIP
    checked = check_path(lap8, at="HEAD")
    assert not [p for p in checked.problems if p.severity == "REFUSED"], [
        p.message for p in checked.problems if p.severity == "REFUSED"
    ]
    warned = {p.line: p.rule for p in checked.problems if p.line in cited}
    assert set(warned) == set(cited), warned
    assert set(warned.values()) <= {"LSL.offrecord", "LSL.unchecked"}, warned
    held = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "cat-file", "-e", f"{tip}^{{commit}}"],
        capture_output=True,
        check=False,
    )
    if held.returncode == 0:  # read here, so every one is the record warning
        assert set(warned.values()) == {"LSL.offrecord"}, warned
    copy = tmp_path / "round-46-lap-10.md"
    copy.write_text(
        text.replace("\nHANDSHAKE-LAP: 8\n", "\nHANDSHAKE-LAP: 10\n"), "utf-8"
    )
    refused = [
        p
        for p in check_path(copy, at="HEAD").problems
        if p.severity == "REFUSED" and "`evidence-purged`" in p.message
    ]
    assert sorted(p.line for p in refused) == cited, refused
