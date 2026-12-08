#!/usr/bin/env python3
"""The two checks that compare a moved folder's tree with its evidence commit.

**Why these are their own module.** ``evidence_manifest.py`` checks the manifest
and the `evidence` branch; these two check the MOVE itself, from either side of
the removal pull request, and are the only checks that read a folder's tree on
the default branch and on `evidence` and compare them:

* ``check_unchanged`` -- HR-2.1 b, BEFORE the removal merges: every moved folder
  the default branch still holds has the same tree there as at its evidence
  commit. A file changed after the build means the removal waits.
* ``check_move``      -- HR-2 §5d, AFTER the removal commit: each moved folder's
  tree at the last default commit is its tree at the evidence commit, and every
  path the removal deletes has a manifest row and is not one that stays.
* ``check_default_copies`` -- HR-2.2 d (protocol v12): every row whose path the
  default branch holds, read with nothing fetched: the copy there is the row's
  bytes, or, where ``correcting_commit`` is set, the file at that commit.

They are run through ``evidence_manifest.py unchanged`` and ``... move``, so the
command line CI and the move procedure use is one script; this module builds on
that one's plumbing (`git`, `manifest_text`, `MOVING_FOLDERS`,
`stays_on_default`), so what moves and what stays is decided in one place.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evidence_manifest import (  # needs the path line above
    MOVING_FOLDERS,
    git,
    manifest_text,
    stays_on_default,
)
from laplang.evidence import (  # needs the path line above
    MANIFEST_PATH,
    Fetcher,
    parse_manifest,
)


def check_move(root: Path, removal: str, folders: Sequence[str]) -> list[str]:
    """HR-2 §5d, after the move commit `removal` on the default branch."""
    if not folders:
        return ["no folders named: a move check of nothing is not a check"]
    text = manifest_text(root, removal)
    if text is None:
        return [f"{removal} has no {MANIFEST_PATH}"]
    rows, problems = parse_manifest(text)
    parent = git(root, "rev-parse", f"{removal}^").stdout.strip()
    fetcher = Fetcher()
    for folder in folders:
        item = folder.rstrip("/")
        in_folder = [
            r for p, r in rows.items() if p == item or p.startswith(item + "/")
        ]
        commits = {r.evidence_commit for r in in_folder}
        lasts = {r.last_default_commit for r in in_folder}
        if len(commits) != 1 or len(lasts) != 1:
            problems.append(
                f"{folder}: its rows name {len(commits)} evidence commit(s) and "
                f"{len(lasts)} last default commit(s), not one of each"
            )
            continue
        (evidence,), (last,) = commits, lasts
        if last != parent:
            problems.append(
                f"{folder}: last_default_commit {last[:12]} is not {removal}^"
            )
        a = fetcher.object_id(root, last, item) or ""
        b = fetcher.object_id(root, evidence, item) or ""
        if not a or a != b:
            problems.append(
                f"{folder}: tree {a or '(none)'} at {last[:12]}, "
                f"{b or '(none)'} at {evidence[:12]}"
            )
    # `-z`, because without it git quotes any path holding a non-ASCII byte
    # ("…\342\210\266…") and the quoted form matches no manifest row: the
    # fork's move, verified here on 2026-10-15, has 29 such paths.
    deleted = git(
        root,
        "diff-tree",
        "--no-commit-id",
        "-r",
        "--name-only",
        "-z",
        "--diff-filter=D",
        removal,
    ).stdout.split("\0")
    for path in filter(None, deleted):
        if path not in rows:
            problems.append(f"{path}: deleted by {removal[:12]} with no manifest row")
        if stays_on_default(path):
            problems.append(
                f"{path}: deleted by {removal[:12]}, but it stays on the default "
                "branch (HR-2 §5a, HR-2.1 a)"
            )
    return problems


def moved_folder_of(path: str) -> str:
    """The moving folder `path` was moved with, else its own folder."""
    for folder in MOVING_FOLDERS:
        if path.startswith(folder + "/"):
            return folder
    return path.rsplit("/", 1)[0]


def check_unchanged(root: Path, ref: str) -> tuple[list[str], int]:
    """HR-2.1 b, before the removal merges: each moved folder that `ref` (the
    current default branch) still holds has the same tree there as at its
    evidence commit. A difference means a file changed after the build, and the
    removal waits until that is resolved. A folder `ref` no longer holds, or
    holds only what stays on the default branch (its README), has been removed
    already and is not this check's business. (problems, examined)"""
    text = manifest_text(root, None)
    if text is None:
        return [], 0
    rows, problems = parse_manifest(text)
    if problems:
        return [f"the manifest is malformed: {p}" for p in problems], 0
    folders: dict[str, set[str]] = {}
    for row in rows.values():
        if row.last_default_commit:  # moved from the default branch, not filed
            folders.setdefault(moved_folder_of(row.path), set()).add(
                row.evidence_commit
            )
    fetcher = Fetcher()
    examined = 0
    for folder, commits in sorted(folders.items()):
        held = git(root, "rev-parse", "--verify", "--quiet", f"{ref}:{folder}")
        if held.returncode != 0:
            continue
        files = git(root, "ls-tree", "-r", "--name-only", "-z", ref, "--", folder)
        if all(stays_on_default(f) for f in files.stdout.split("\0") if f):
            continue  # removed already: only what stays on the default branch is left
        examined += 1
        if len(commits) != 1:
            problems.append(f"{folder}: its rows name {len(commits)} evidence commits")
            continue
        (evidence,) = commits
        theirs = fetcher.object_id(root, evidence, folder)
        if held.stdout.strip() != theirs:
            problems.append(
                f"{folder}: its tree on {ref} is {held.stdout.strip()[:12]}, at the "
                f"evidence commit {evidence[:12]} it is {(theirs or '(none)')[:12]}: "
                "a file changed after the build, so the removal waits (HR-2.1 b)"
            )
    return problems, examined


def check_default_copies(root: Path, ref: str) -> tuple[list[str], int]:
    """HR-2.2 d: every row whose path `ref` (the default branch) holds, with
    nothing fetched. With ``correcting_commit`` empty, `ref`'s copy is the row's
    bytes and SHA-256. With it set, the path is a run folder's README, the commit
    is an ancestor of `ref` and changes that path, and `ref`'s copy is the file at
    that commit. (problems, examined)"""
    import hashlib

    from laplang.gitio import run_git_bytes

    text = manifest_text(root, None)
    if text is None:
        return [], 0
    rows, problems = parse_manifest(text)
    if problems:
        return [f"the manifest is malformed: {p}" for p in problems], 0
    examined = 0
    for row in rows.values():
        shown = run_git_bytes(root, "show", f"{ref}:{row.path}")
        if shown is None or shown.returncode != 0:
            continue  # not on the default branch: the rows check reads it on evidence
        examined += 1
        data = shown.stdout
        fix = row.correcting_commit
        if not fix:
            got = hashlib.sha256(data).hexdigest()
            if got != row.sha256 or len(data) != row.size:
                problems.append(
                    f"{row.path}: on {ref} it is {len(data)} bytes hashing {got[:12]}, "
                    f"its row says {row.size} bytes, {row.sha256[:12]}, and its "
                    "correcting_commit is empty (HR-2.2 d)"
                )
            continue
        if not row.path.endswith("/README.md"):
            problems.append(
                f"{row.path}: correcting_commit is set on a row that is not a run "
                "folder's README (HR-2.2 a)"
            )
            continue
        if git(root, "merge-base", "--is-ancestor", fix, ref).returncode != 0:
            problems.append(
                f"{row.path}: correcting_commit {fix[:12]} is not an ancestor of {ref}"
            )
            continue
        touched = git(
            root,
            "diff-tree",
            "--no-commit-id",
            "-r",
            "--name-only",
            fix,
            "--",
            row.path,
        )
        if touched.stdout.strip() != row.path:
            problems.append(
                f"{row.path}: correcting_commit {fix[:12]} does not change it"
            )
            continue
        at_fix = run_git_bytes(root, "show", f"{fix}:{row.path}")
        if at_fix is None or at_fix.returncode != 0 or at_fix.stdout != data:
            problems.append(
                f"{row.path}: its copy on {ref} is not the file at correcting_commit "
                f"{fix[:12]} (HR-2.2 d)"
            )
    return problems, examined
