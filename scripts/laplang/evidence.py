"""Evidence citations (HR-2 §6): files that live on a repository's `evidence` branch.

**Why this exists (HR-2, round 33's first task, agreed 2026-10-14).** Run evidence
moves off each default branch onto an orphan branch named `evidence`, append-only.
A lap then cites it as `<repo>@<evidence commit>:<path>` with its SHA-256, and the
default branch keeps `docs/evidence-manifest.tsv`, one row per file. Such a
citation is exempt from FROM-COMMIT and from the one-branch-per-side rule (§6a):
it resolves at the commit it names, which must be reachable from that repository's
`refs/heads/evidence`. A checker (§6b):

* treats `evidence` as a second ref of record, **for evidence citations only**;
* refuses one with no manifest row at the lap's FROM-COMMIT;
* fetches a missing commit by its hash into a temporary repository, never into
  the working clone (§7: a `--depth` fetch makes a full clone shallow);
* reports one it cannot fetch as unchecked, except in CI's evidence job
  (``HR2_EVIDENCE_STRICT=1``), which fails instead.

**What makes a citation an evidence citation here: its path has a manifest row**
in the cited repository's manifest at the commit the caller names (the lap's
FROM-COMMIT for the author's own tree, the peer's ref of record otherwise). A
citation of a commit that only the `evidence` branch reaches, with no row, is the
§6b refusal. Everything else falls through to the ordinary rules unchanged, so
nothing read before the move is read differently.

**The fetch is blobless.** `git fetch --depth 1 --filter=blob:none` brings the
commit and its trees; reading the one cited file then fetches that blob alone,
from the remote the fetch marked as a promisor (measured 2026-10-14 on a local
repository: 2 KiB fetched, not the whole commit). A depth-1 fetch of an evidence
commit WITHOUT the filter would download every file it holds, hundreds of MB.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from .commit_map import load as load_commit_map
from .gitio import run_git, run_git_bytes

MANIFEST_PATH: Final[str] = "docs/evidence-manifest.tsv"
HEADER: Final[str] = "path\tbytes\tsha256\tevidence_commit\tlast_default_commit"
#: HR-2.2 a (protocol v12): the six-field shape, which adds ``correcting_commit``.
#: HR-2.2 f: every reader of either side's manifest reads BOTH shapes before either
#: side changes its own, so a manifest at a commit from before the change (five
#: fields) and one after (six) parse alike; a five-field row's correcting_commit is
#: empty. Every row has as many fields as the header line names.
HEADER_SIX: Final[str] = HEADER + "\tcorrecting_commit"
EVIDENCE_BRANCH: Final[str] = "evidence"
#: `evidence` rewritten once (TASKS R394, 2026-12-19) and pushed under this name
#: for the owner to swap in, which they declined on 2026-12-21 (*"Stay
#: append-only"*): HR-2 §3 never rewrites the branch, and §6a rests a citation on
#: `refs/heads/evidence` (the fork's round 46 lap 9, S4 and S6). It stays on the
#: remote, unused; no reader takes it for `evidence`.
WITHDRAWN_BRANCH: Final[str] = "evidence-purged"
#: The two commits made on `WITHDRAWN_BRANCH` after the rewrite, which no map
#: names: its README and map, and its tip, the owner's Full acceptance run of
#: 2026-12-19. `evidence_manifest.py branch` refuses any other commit there.
WITHDRAWN_FILINGS: Final[frozenset[str]] = frozenset(
    {
        "2400e73220622c4e8e9da9d32224b57f0e2ae3c3",
        "d79118534b859bedd7cf50b38f379820c385bd48",
    }
)
#: The one lap that rests evidence citations on `WITHDRAWN_BRANCH`: our round 46
#: lap 8, released 2026-12-20, citing 26 files of its tip. A sent lap is never
#: edited (protocol §4a), so each file is still checked against its row and the
#: answer is `offrecord`, never `ok`; our round 46 lap 10 corrects them.
WITHDRAWN_BRANCH_CITED_BY: Final[frozenset[tuple[str, int, int]]] = frozenset(
    {("platterpus", 46, 8)}
)
STRICT_ENV: Final[str] = "HR2_EVIDENCE_STRICT"
#: The bound on anything that talks to a remote: a fetch, and a `show` in a
#: blobless repository, which fetches the blob it reads. Not the local 30 s: a
#: whole evidence commit is hundreds of MB, and a fetch killed part way leaves
#: `shallow.lock` behind, so every later fetch into that repository fails with
#: "remove the file manually to continue" (measured 2026-10-14, a dry run of
#: the 425 MB move).
NETWORK_TIMEOUT_S: Final[float] = 900.0

_SHA40: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{40}$")
_SHA256: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{64}$")

#: `offrecord` is `laplang.refs`'s: the file is right, and its commit is on a
#: branch other than the side's evidence branch (`WITHDRAWN_BRANCH_CITED_BY`).
Outcome = Literal["ok", "refused", "unchecked", "offrecord"]


@dataclass(frozen=True)
class Row:
    """One manifest row (HR-2 §4)."""

    path: str
    size: int
    sha256: str
    evidence_commit: str
    last_default_commit: str
    #: HR-2.2 a: empty, or the full commit that corrected the default branch's copy
    #: of a run folder's README since it was filed. Always empty in a five-field
    #: manifest (HR-2.2 f).
    correcting_commit: str = ""

    def same_but_correcting(self, other: Row) -> bool:
        """Every field but ``correcting_commit`` equal (HR-2.2 b's one exception)."""
        return (
            self.path,
            self.size,
            self.sha256,
            self.evidence_commit,
            self.last_default_commit,
        ) == (
            other.path,
            other.size,
            other.sha256,
            other.evidence_commit,
            other.last_default_commit,
        )


@dataclass(frozen=True)
class Answer:
    """What resolving an evidence citation found. `data` is the cited file's
    bytes when it was read, so the caller can check a line range."""

    outcome: Outcome
    message: str = ""
    data: bytes | None = None


def strict() -> bool:
    """CI's evidence job: what cannot be fetched fails instead of going unchecked."""
    return os.environ.get(STRICT_ENV) == "1"


def parse_manifest(text: str) -> tuple[dict[str, Row], list[str]]:
    """The manifest's rows by path, and every way it breaks HR-2 §4.

    Never raises: a malformed manifest is a list of problems, and a row that
    cannot be read is left out of the map rather than guessed at.
    """
    problems: list[str] = []
    rows: dict[str, Row] = {}
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    else:
        problems.append("the manifest does not end with a newline")
    if not lines or lines[0] not in (HEADER, HEADER_SIX):
        problems.append(
            f"the first line is not the header {HEADER!r} or {HEADER_SIX!r} (HR-2.2 f)"
        )
        return rows, problems
    width = 6 if lines[0] == HEADER_SIX else 5
    previous = ""
    for number, line in enumerate(lines[1:], start=2):
        cells = line.split("\t")
        if len(cells) != width:
            problems.append(f"line {number}: {len(cells)} cells, not {width}")
            continue
        path, size, sha, commit, last = cells[:5]
        correcting = cells[5] if width == 6 else ""
        bad = []
        if not path or path.startswith("/") or ".." in path.split("/"):
            bad.append("path is not a plain repository path")
        if not size.isdigit():
            bad.append("bytes is not a whole number")
        if not _SHA256.match(sha):
            bad.append("sha256 is not 64 lowercase hex digits")
        if not _SHA40.match(commit):
            bad.append("evidence_commit is not a full 40-character commit")
        if last and not _SHA40.match(last):
            bad.append("last_default_commit is neither empty nor a full commit")
        if correcting and not _SHA40.match(correcting):
            bad.append("correcting_commit is neither empty nor a full commit")
        if bad:
            problems.append(f"line {number} ({path}): " + "; ".join(bad))
            continue
        if path in rows:
            problems.append(f"line {number}: {path} has a second row")
            continue
        if path < previous:
            problems.append(f"line {number}: {path} is out of order (sorted by path)")
        previous = path
        rows[path] = Row(path, int(size), sha, commit, last, correcting)
    return rows, problems


def manifest_at(root: Path, commit: str) -> dict[str, Row] | None:
    """The manifest as it stands at `commit` in `root`, or None if it has none."""
    shown = run_git_bytes(root, "show", f"{commit}:{MANIFEST_PATH}")
    if shown is None or shown.returncode != 0:
        return None
    return parse_manifest(shown.stdout.decode("utf-8", errors="replace"))[0]


def withdrawn_commits(root: Path) -> frozenset[str]:
    """Every commit only `WITHDRAWN_BRANCH` holds: the new IDs of `root`'s
    withdrawn commit map, and `WITHDRAWN_FILINGS`."""
    rewrite, _ = load_commit_map(root, withdrawn=True)
    return frozenset(rewrite.pairs.values()) | WITHDRAWN_FILINGS


def _local_evidence_refs(root: Path) -> list[str]:
    """The refs in `root` that name an `evidence` branch, local or fetched."""
    listed = run_git(
        root,
        "for-each-ref",
        "--format=%(refname)",
        f"refs/heads/{EVIDENCE_BRANCH}",
        f"refs/remotes/*/{EVIDENCE_BRANCH}",
    )
    if listed is None or listed.returncode != 0:
        return []
    return [line.strip() for line in listed.stdout.splitlines() if line.strip()]


def on_local_evidence(root: Path, sha: str) -> bool:
    """Is `sha` reachable from an `evidence` branch this clone already holds?"""
    for ref in _local_evidence_refs(root):
        result = run_git(root, "merge-base", "--is-ancestor", sha, ref)
        if result is not None and result.returncode == 0:
            return True
    return False


class Fetcher:
    """Reads an evidence file by commit hash, fetching into a temporary bare
    repository when this clone does not hold the commit (HR-2 §6b, §7)."""

    def __init__(self) -> None:
        self._temps: dict[str, Path] = {}
        self._evidence_fetched: dict[str, bool] = {}
        #: Commits already fetched into a temporary repository, per URL, so a
        #: second file of one commit costs a `git show`, not another fetch.
        self._fetched: set[tuple[str, str]] = set()

    def _remote_url(self, root: Path) -> str | None:
        got = run_git(root, "remote", "get-url", "origin")
        if got is None or got.returncode != 0 or not got.stdout.strip():
            return None
        return got.stdout.strip()

    def _temp_for(self, url: str) -> Path | str:
        if url in self._temps:
            return self._temps[url]
        try:
            path = Path(tempfile.mkdtemp(prefix="hr2-evidence-"))
        except OSError as exc:
            return f"no temporary repository could be made ({exc})"
        made = run_git(path, "init", "--bare", "-q", ".")
        added = run_git(path, "remote", "add", "origin", url)
        if (
            made is None
            or made.returncode != 0
            or added is None
            or added.returncode != 0
        ):
            return "git could not set up a temporary repository"
        self._temps[url] = path
        return path

    def read(self, root: Path, sha: str, path: str) -> bytes | str:
        """The bytes of `path` at `sha`, or why they could not be read."""
        local = run_git_bytes(root, "show", f"{sha}:{path}")
        if local is not None and local.returncode == 0:
            return local.stdout
        url = self._remote_url(root)
        if url is None:
            return f"{sha} is not in this clone and it has no origin to fetch from"
        temp = self._temp_for(url)
        if isinstance(temp, str):
            return temp
        why = self._fetch(temp, url, sha, blobless=True)
        if why is not None:
            return why
        shown = run_git_bytes(temp, "show", f"{sha}:{path}", timeout=NETWORK_TIMEOUT_S)
        if shown is None or shown.returncode != 0:
            return f"{path} does not exist at {sha}"
        return shown.stdout

    def _fetch(self, temp: Path, url: str, sha: str, *, blobless: bool) -> str | None:
        """Fetch `sha` at depth 1 into `temp`, once; None, or why it failed."""
        if (url, sha) in self._fetched:
            return None
        # A commit the temporary repository already holds, because the whole
        # evidence branch was fetched, is not fetched again: a second fetch at
        # depth 1 would mark it shallow and cut it from its own history.
        held = run_git(temp, "cat-file", "-e", f"{sha}^{{commit}}")
        if held is not None and held.returncode == 0:
            self._fetched.add((url, sha))
            return None
        args = ["fetch", "-q", "--depth", "1"]
        if blobless:
            args.append("--filter=blob:none")
        fetched = run_git(temp, *args, "origin", sha, timeout=NETWORK_TIMEOUT_S)
        if fetched is None:
            return (
                f"could not fetch {sha} from {url} (no answer within "
                f"{NETWORK_TIMEOUT_S:.0f} s)"
            )
        if fetched.returncode != 0:
            said = (fetched.stderr.strip().splitlines() or [""])[-1]
            return f"could not fetch {sha} from {url} ({said or 'no message'})"
        self._fetched.add((url, sha))
        return None

    def prefetch(self, root: Path, sha: str) -> str | None:
        """Fetch a whole commit, blobs included, when many of its files will be
        read: one download instead of one lazy round trip per file. A no-op when
        this clone already holds it. None, or why it failed."""
        local = run_git(root, "cat-file", "-e", f"{sha}^{{commit}}")
        if local is not None and local.returncode == 0:
            return None
        url = self._remote_url(root)
        if url is None:
            return f"{sha} is not in this clone and it has no origin to fetch from"
        temp = self._temp_for(url)
        if isinstance(temp, str):
            return temp
        return self._fetch(temp, url, sha, blobless=False)

    def object_id(self, root: Path, sha: str, path: str) -> str | None:
        """The id of `path` (a tree or a blob) at `sha`, fetching the commit by
        hash when this clone lacks it; None when it cannot be told."""
        local = run_git(root, "rev-parse", "--verify", "--quiet", f"{sha}:{path}")
        if local is not None and local.returncode == 0:
            return local.stdout.strip()
        url = self._remote_url(root)
        if url is None:
            return None
        temp = self._temp_for(url)
        if isinstance(temp, str):
            return None
        if self._fetch(temp, url, sha, blobless=True) is not None:
            return None
        there = run_git(temp, "rev-parse", "--verify", "--quiet", f"{sha}:{path}")
        if there is None or there.returncode != 0:
            return None
        return there.stdout.strip()

    def reachable_from_evidence(self, root: Path, sha: str) -> bool | str:
        """Is `sha` on the cited repository's `evidence` branch? True, False, or
        why it could not be told. `WITHDRAWN_BRANCH` is never asked."""
        if on_local_evidence(root, sha):
            return True
        url = self._remote_url(root)
        if url is None:
            return "this clone has no origin to read the evidence branch from"
        temp = self._temp_for(url)
        if isinstance(temp, str):
            return temp
        if not self._evidence_fetched.get(url):
            # A file read before this fetched its commit at depth 1, which marks
            # that commit shallow: git then treats it as having no parents, and
            # an older evidence commit reads as off the branch. Round 41's lap 6
            # met this when it cited the evidence tip after an older commit. So
            # the branch is fetched with its whole history (`--unshallow`), its
            # commits and trees only; blobs stay where they are until read.
            shallow = (temp / "shallow").exists()
            fetched = run_git(
                temp,
                "fetch",
                "-q",
                "--filter=blob:none",
                *(["--unshallow"] if shallow else []),
                "origin",
                f"+refs/heads/{EVIDENCE_BRANCH}:refs/heads/{EVIDENCE_BRANCH}",
                timeout=NETWORK_TIMEOUT_S,
            )
            if fetched is None or fetched.returncode != 0:
                return f"could not fetch the {EVIDENCE_BRANCH} branch from {url}"
            self._evidence_fetched[url] = True
        result = run_git(temp, "merge-base", "--is-ancestor", sha, EVIDENCE_BRANCH)
        if result is None:
            return "git did not answer"
        return result.returncode == 0


def check_citation(
    fetcher: Fetcher,
    root: Path,
    row: Row,
    sha: str,
    label: str,
    *,
    record: bool = False,
) -> Answer:
    """Resolve an evidence citation whose path has manifest row `row` (§6a, §6b).

    A commit only `WITHDRAWN_BRANCH` holds is refused before anything is fetched,
    unless `record` says the lap is one `WITHDRAWN_BRANCH_CITED_BY` names: its
    file is then checked against its row and the answer is `offrecord`.
    """
    withdrawn = sha in withdrawn_commits(root)
    if withdrawn and not record:
        return Answer(
            "refused",
            f"{label}: {sha[:12]} is on `{WITHDRAWN_BRANCH}`, the rewrite never "
            "swapped in (the owner's word of 2026-12-21); a citation rests only on "
            f"refs/heads/{EVIDENCE_BRANCH} (HR-2 §6a)",
        )
    data = fetcher.read(root, sha, row.path)
    if isinstance(data, str):
        return _unfetchable(f"{label}: {data}")
    got = hashlib.sha256(data).hexdigest()
    if got != row.sha256:
        return Answer(
            "refused",
            f"{label}: the file at {sha[:12]} hashes {got[:16]}…, its manifest row "
            f"says {row.sha256[:16]}…",
        )
    if withdrawn:
        return Answer(
            "offrecord",
            f"{label}: on `{WITHDRAWN_BRANCH}` only, which was never swapped in for "
            f"`{EVIDENCE_BRANCH}`: a sent lap's citation, read as a record (HR-2 §6a)",
            data,
        )
    on_branch = fetcher.reachable_from_evidence(root, sha)
    if isinstance(on_branch, str):
        return _unfetchable(f"{label}: {on_branch}", data)
    if not on_branch:
        return Answer(
            "refused",
            f"{label}: {sha[:12]} is not reachable from refs/heads/{EVIDENCE_BRANCH} "
            "(HR-2 §6a)",
        )
    return Answer("ok", data=data)


def _unfetchable(message: str, data: bytes | None = None) -> Answer:
    if strict():
        return Answer("refused", f"{message} (CI's evidence job fails on this)")
    return Answer("unchecked", f"UNCHECKED {message}", data)
