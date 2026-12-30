"""`release.yml`'s steps that use git, run for real against throwaway repositories.

**Why this exists (the 2026-10-27 review).** Item 1.5: the CI gate checked that a
commit's checks were green, and a commit on any branch has green checks once its
pull request ran, so a release could be cut from a branch that never reached
`main`. The *branch gate* now refuses that. Item 2.8: `gh release create
--target` made every tag lightweight (no tagger, no date, no message). The *tag
step* now makes an annotated tag on the release commit, and the publish step uses
`--verify-tag`.

Each test extracts the step's own `run: |` script from `release.yml`, the way
`tests/test_release_uploads_while_draft.py` does, and runs it with bash inside a
clone of a bare repository made in `tmp_path`. Real git, not a fake: the step's
whole job is what git answers, and a fake would answer what the test expects.

**What the stand-in does that the runner does not.** `origin` is a local bare
repository reached by a `file://` URL instead of github.com, and git's global and
system configuration are switched off so a developer's settings (a signing key,
a hook path) cannot change the answer. The shallow clone is made with
`--depth 1`, as `actions/checkout` makes it. `sleep` only writes down how long it
was asked for, so a step that waits between its tries is not waited for here.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Final

import pytest

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
RELEASE_YML: Final[Path] = REPO_ROOT / ".github" / "workflows" / "release.yml"
PUBLISH_YML: Final[Path] = REPO_ROOT / ".github" / "workflows" / "publish-pypi.yml"
REF_GATE: Final[str] = "Ref gate — publish only a v* tag whose commit is on main"
BRANCH_GATE: Final[str] = "Branch gate — refuse to release a commit that is not on main"
TAG_STEP: Final[str] = "Tag the release commit (annotated)"
PUBLISH_STEP: Final[str] = "Publish to GitHub Release"
TAG: Final[str] = "v0.7.999"
BOT: Final[str] = "github-actions[bot]"


def _step_script(step_name: str, workflow: Path = RELEASE_YML) -> str:
    """The named step's `run: |` block, dedented, read from ``workflow``."""
    lines = workflow.read_text(encoding="utf-8").splitlines()
    start = next(
        i for i, ln in enumerate(lines) if ln.strip() == f"- name: {step_name}"
    )
    run_at = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    body: list[str] = []
    indent: int | None = None
    for line in lines[run_at + 1 :]:
        if line.strip() == "":
            body.append("")
            continue
        here = len(line) - len(line.lstrip(" "))
        if indent is None:
            indent = here
        if here < indent:
            break
        body.append(line[indent:])
    return "\n".join(body)


def _git_env() -> dict[str, str]:
    """An environment where only the test's own git settings apply."""
    return {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
        "GIT_TERMINAL_PROMPT": "0",
    }


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        env=_git_env(),
        timeout=60,
        check=True,
    )
    return done.stdout.strip()


def _commit(work: Path, name: str) -> str:
    (work / f"{name}.txt").write_text(name, encoding="utf-8")
    _git(work, "add", f"{name}.txt")
    _git(work, "commit", "-q", "-m", name)
    return _git(work, "rev-parse", "HEAD")


class _Origin:
    """A bare `origin` whose `main` has moved on past a commit a release names.

    History: ``a - b - d`` on `main`, ``b - c`` on `feature`, and `rel` at ``b``
    (on `main`, but no longer its tip, as when `main` moves after a dispatch).
    """

    def __init__(self, root: Path) -> None:
        self.bare = root / "origin.git"
        _git(root, "init", "-q", "--bare", "-b", "main", str(self.bare))
        seed = root / "seed"
        _git(root, "clone", "-q", str(self.bare), str(seed))
        _git(seed, "switch", "-q", "-c", "main")
        self.a = _commit(seed, "a")
        self.b = _commit(seed, "b")
        _git(seed, "branch", "rel")
        _git(seed, "switch", "-q", "-c", "feature")
        self.c = _commit(seed, "c")
        _git(seed, "switch", "-q", "main")
        self.d = _commit(seed, "d")
        _git(seed, "push", "-q", "origin", "main", "feature", "rel")
        self.url = f"file://{self.bare}"

    def shallow_clone(self, root: Path, branch: str) -> Path:
        """A one-commit clone of ``branch``, the shape `actions/checkout` makes."""
        dest = root / f"clone-{branch}"
        _git(
            root, "clone", "-q", "--depth", "1", "--branch", branch, self.url, str(dest)
        )
        assert _git(dest, "rev-parse", "--is-shallow-repository") == "true"
        return dest


def _run_step(
    step: str, cwd: Path, workflow: Path = RELEASE_YML, **env: str
) -> tuple[int, str]:
    done = subprocess.run(
        ["bash", "-e", "-c", _step_script(step, workflow)],
        cwd=cwd,
        capture_output=True,
        text=True,
        env={**_git_env(), **env},
        timeout=120,
    )
    return done.returncode, done.stdout + done.stderr


@pytest.fixture
def origin(tmp_path: Path) -> _Origin:
    return _Origin(tmp_path)


@pytest.fixture(autouse=True)
def stand_ins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder first on ``PATH``: a ``sleep`` that writes down what it was asked."""
    folder = tmp_path / "stand-ins"
    folder.mkdir()
    sleep = folder / "sleep"
    sleep.write_text(f'#!/bin/sh\necho "$1" >> "{folder}/slept"\n', encoding="utf-8")
    sleep.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    return folder


def _refuse_fetches(stand_ins: Path, how_many: int) -> None:
    """A ``git`` whose first ``how_many`` fetches fail as GitHub's 403 did; every other
    command, and every later fetch, is the real one's."""
    real = shutil.which("git")
    assert real is not None
    git = stand_ins / "git"
    git.write_text(
        f"""#!/bin/sh
if [ "$1" = fetch ]; then
  echo x >> "{stand_ins}/fetched"
  if [ "$(wc -l < "{stand_ins}/fetched")" -le {how_many} ]; then
    echo "fatal: unable to access: The requested URL returned error: 403" >&2
    exit 128
  fi
fi
exec "{real}" "$@"
""",
        encoding="utf-8",
    )
    git.chmod(0o755)


def _slept(stand_ins: Path) -> list[str]:
    log = stand_ins / "slept"
    return log.read_text(encoding="utf-8").split() if log.exists() else []


# --- a fetch GitHub refuses once ----------------------------------------------


@pytest.mark.parametrize("refused", [1, 2, 3])
@pytest.mark.parametrize("step", ["branch gate", "ref gate", "tag gate"])
def test_a_fetch_is_tried_three_times(
    origin: _Origin, tmp_path: Path, stand_ins: Path, step: str, refused: int
) -> None:
    """GitHub refused one fetch of CI's with a 403 on 2026-12-29. Here it would stop a
    release, or leave a published one off PyPI, over a moment's trouble."""
    _push_tag(tmp_path, origin.b, (BOT, BOT_EMAIL))
    clone = origin.shallow_clone(tmp_path, "rel")
    _refuse_fetches(stand_ins, refused)
    if step == "tag gate":
        code, out = _tag_gate(clone, origin.b)
    elif step == "ref gate":
        env = {"SHA": origin.b, "REF_TYPE": "tag", "REF_NAME": TAG}
        code, out = _run_step(REF_GATE, clone, PUBLISH_YML, **env)
    else:
        code, out = _run_step(BRANCH_GATE, clone, SHA=origin.b)
    fetches = (stand_ins / "fetched").read_text(encoding="utf-8").count("x")
    assert fetches == min(refused + 1, 3)
    assert _slept(stand_ins) == ["15", "30"][: min(refused, 2)]
    assert code == (1 if refused == 3 else 0), out
    assert ("Could not fetch" in out) is (refused == 3)


def test_no_workflow_gives_up_after_one_fetch() -> None:
    """The sweep behind it: every ``git fetch`` a workflow runs is one of three tries."""
    seen = 0
    for workflow in sorted(RELEASE_YML.parent.glob("*.yml")):
        lines = workflow.read_text(encoding="utf-8").splitlines()
        for at, line in enumerate(lines):
            if "git fetch " not in line or line.lstrip().startswith("#"):
                continue
            seen += 1
            before = "\n".join(lines[max(0, at - 4) : at])
            assert "for try in 1 2 3; do" in before, f"{workflow.name}:{at + 1}"
    assert seen >= 8, "the sweep found fewer fetches than the workflows have"


# --- the branch gate (item 1.5) ----------------------------------------------


def test_a_commit_on_main_that_is_no_longer_its_tip_passes(
    origin: _Origin, tmp_path: Path
) -> None:
    """The common real case: `main` moved between the dispatch and the run."""
    clone = origin.shallow_clone(tmp_path, "rel")
    code, out = _run_step(BRANCH_GATE, clone, SHA=origin.b)
    assert code == 0, out
    assert "is on main" in out


def test_a_commit_only_on_a_feature_branch_is_refused(
    origin: _Origin, tmp_path: Path
) -> None:
    clone = origin.shallow_clone(tmp_path, "feature")
    code, out = _run_step(BRANCH_GATE, clone, SHA=origin.c)
    assert code == 1, out
    assert f"{origin.c} is not on main" in out


def test_main_s_own_tip_passes_from_a_full_clone(
    origin: _Origin, tmp_path: Path
) -> None:
    """A clone that already has all of `main` passes too (a hand-run, say)."""
    clone = tmp_path / "full"
    _git(tmp_path, "clone", "-q", origin.url, str(clone))
    code, out = _run_step(BRANCH_GATE, clone, SHA=origin.d)
    assert code == 0, out


def test_a_fetch_that_fails_is_a_refusal_not_a_pass(
    origin: _Origin, tmp_path: Path
) -> None:
    """No answer is not a yes: the gate's tri-state half."""
    clone = origin.shallow_clone(tmp_path, "rel")
    _git(clone, "remote", "set-url", "origin", f"file://{tmp_path / 'gone.git'}")
    code, out = _run_step(BRANCH_GATE, clone, SHA=origin.b)
    assert code == 1, out
    assert "Could not fetch main" in out
    # It stopped at the fetch. Going on would still refuse (merge-base has no
    # `main` to read), but by luck rather than by the step's own decision.
    assert "could not compare" not in out, out


def test_the_branch_gate_fetches_main_alone_and_runs_before_the_build() -> None:
    """A plain `git fetch` would pull the `evidence` branch; and a gate after the
    build would spend the build on a commit it then refuses."""
    script = _step_script(BRANCH_GATE)
    assert '"+refs/heads/main:refs/remotes/origin/main"' in script
    assert "--no-tags" in script
    text = RELEASE_YML.read_text(encoding="utf-8")
    assert text.index(f"- name: {BRANCH_GATE}") < text.index(
        "- name: Build the AppImage"
    )


# --- the PyPI publish's ref gate (follow-up review of 2026-10-27, item 2) -----


def _publish_gate(
    clone: Path, sha: str, ref_type: str, ref_name: str
) -> tuple[int, str]:
    return _run_step(
        REF_GATE,
        clone,
        PUBLISH_YML,
        SHA=sha,
        REF_TYPE=ref_type,
        REF_NAME=ref_name,
    )


def test_the_publish_gate_passes_a_release_tag_whose_commit_is_on_main(
    origin: _Origin, tmp_path: Path
) -> None:
    clone = origin.shallow_clone(tmp_path, "rel")
    code, out = _publish_gate(clone, origin.b, "tag", TAG)
    assert code == 0, out
    assert "is on main" in out


def test_the_publish_gate_refuses_a_branch_even_main(
    origin: _Origin, tmp_path: Path
) -> None:
    """A dispatch on a branch publishes nothing, `main` included: PyPI gets a
    release tag's build, never a moving branch's."""
    clone = origin.shallow_clone(tmp_path, "main")
    code, out = _publish_gate(clone, origin.d, "branch", "main")
    assert code == 1, out
    assert "publishes a release tag only" in out


def test_the_publish_gate_refuses_a_tag_whose_commit_is_not_on_main(
    origin: _Origin, tmp_path: Path
) -> None:
    """The case the gate exists for: a `v*` tag pushed on a feature commit."""
    clone = origin.shallow_clone(tmp_path, "feature")
    code, out = _publish_gate(clone, origin.c, "tag", TAG)
    assert code == 1, out
    assert f"{origin.c} is not on main" in out


def test_the_publish_gate_refuses_a_tag_that_is_not_a_version(
    origin: _Origin, tmp_path: Path
) -> None:
    clone = origin.shallow_clone(tmp_path, "rel")
    code, out = _publish_gate(clone, origin.b, "tag", "nightly")
    assert code == 1, out
    assert "publishes a release tag only" in out


def test_the_publish_gate_ends_in_release_s_branch_gate_line_for_line() -> None:
    """One gate in two workflows: the publish gate's on-main half is release.yml's
    branch gate, so a fix to one cannot leave the other behind."""
    release = _step_script(BRANCH_GATE)
    publish = _step_script(REF_GATE, PUBLISH_YML)
    assert release.strip() and publish.rstrip().endswith(release.rstrip()), (
        "the publish gate's on-main half no longer matches release.yml's branch gate"
    )


def test_the_publish_gate_runs_before_the_build() -> None:
    text = PUBLISH_YML.read_text(encoding="utf-8")
    assert text.index(f"- name: {REF_GATE}") < text.index(
        "- name: Build wheel + sdist and validate metadata"
    )


# --- the annotated tag (item 2.8) --------------------------------------------


def _tag_env(sha: str) -> dict[str, str]:
    return {"TAG": TAG, "SHA": sha, "GH_TOKEN": "not-a-real-token"}


def _remote_tag(origin: _Origin) -> tuple[str, str, str]:
    """(object type, commit it points to, tagger name) of `TAG` in the bare origin."""
    kind = _git(origin.bare, "cat-file", "-t", f"refs/tags/{TAG}")
    commit = _git(origin.bare, "rev-parse", f"refs/tags/{TAG}^{{commit}}")
    tagger = _git(
        origin.bare, "for-each-ref", "--format=%(taggername)", f"refs/tags/{TAG}"
    )
    return kind, commit, tagger


def test_a_new_release_gets_an_annotated_tag_on_its_commit(
    origin: _Origin, tmp_path: Path
) -> None:
    clone = origin.shallow_clone(tmp_path, "main")
    code, out = _run_step(TAG_STEP, clone, **_tag_env(origin.d))
    assert code == 0, out
    assert _remote_tag(origin) == ("tag", origin.d, BOT)
    assert f"created annotated {TAG}" in out


def test_a_re_run_on_the_same_commit_uses_the_tag_and_moves_nothing(
    origin: _Origin, tmp_path: Path
) -> None:
    first = origin.shallow_clone(tmp_path, "main")
    assert _run_step(TAG_STEP, first, **_tag_env(origin.d))[0] == 0
    before = _git(origin.bare, "rev-parse", f"refs/tags/{TAG}")
    again = tmp_path / "again"
    _git(tmp_path, "clone", "-q", "--depth", "1", origin.url, str(again))
    code, out = _run_step(TAG_STEP, again, **_tag_env(origin.d))
    assert code == 0, out
    assert "already exists" in out
    assert _git(origin.bare, "rev-parse", f"refs/tags/{TAG}") == before


def test_a_tag_on_another_commit_is_refused(origin: _Origin, tmp_path: Path) -> None:
    """A tag here cannot move (the `v*` ruleset), so the fix is a new version."""
    first = origin.shallow_clone(tmp_path, "rel")
    assert _run_step(TAG_STEP, first, **_tag_env(origin.b))[0] == 0
    later = origin.shallow_clone(tmp_path, "main")
    code, out = _run_step(TAG_STEP, later, **_tag_env(origin.d))
    assert code == 1, out
    assert f"already exists on {origin.b}, not on {origin.d}" in out
    assert _remote_tag(origin)[1] == origin.b


def test_a_lightweight_tag_someone_pushed_is_used_with_a_warning(
    origin: _Origin, tmp_path: Path
) -> None:
    """A hand-pushed tag (the `push: tags` trigger) is not replaced, only flagged."""
    seed = tmp_path / "seed"
    _git(seed, "tag", TAG, origin.d)
    _git(seed, "push", "-q", "origin", f"refs/tags/{TAG}")
    clone = origin.shallow_clone(tmp_path, "main")
    code, out = _run_step(TAG_STEP, clone, **_tag_env(origin.d))
    assert code == 0, out
    assert "::warning::" in out and "LIGHTWEIGHT" in out
    assert _remote_tag(origin)[0] == "commit"


def test_an_unreadable_remote_is_a_refusal(origin: _Origin, tmp_path: Path) -> None:
    clone = origin.shallow_clone(tmp_path, "main")
    _git(clone, "remote", "set-url", "origin", f"file://{tmp_path / 'gone.git'}")
    code, out = _run_step(TAG_STEP, clone, **_tag_env(origin.d))
    assert code == 1, out
    assert f"Could not read tag {TAG}" in out


def test_the_publish_step_verifies_the_tag_instead_of_making_one() -> None:
    """`--target` would let GitHub make a lightweight tag if ours were missing."""
    publish = _step_script(PUBLISH_STEP)
    assert "--verify-tag" in publish
    assert "--target" not in publish
    text = RELEASE_YML.read_text(encoding="utf-8")
    # After every gate (the attestation check is the last), before the publish.
    assert (
        text.index("- name: Check the attestation as the updater will")
        < text.index(f"- name: {TAG_STEP}")
        < text.index(f"- name: {PUBLISH_STEP}")
    )


# --- the PyPI publish's tag gate (TASKS R94) -----------------------------------
#
# The ref gate lets any `v*` tag on main through. A NEW tag pushed by hand on an
# older main commit would publish a version no release names, so the tag gate
# takes only release.yml's own annotated tag, or main's tip.

TAG_GATE: Final[str] = "Tag gate — publish only the tag release.yml made, or main's tip"
BOT_EMAIL: Final[str] = "41898282+github-actions[bot]@users.noreply.github.com"


def _push_tag(root: Path, sha: str, tagger: tuple[str, str] | None) -> None:
    """Put `TAG` on ``sha`` in origin: annotated by ``tagger``, or lightweight."""
    seed = root / "seed"
    if tagger is None:
        _git(seed, "tag", TAG, sha)
    else:
        subprocess.run(
            ["git", "tag", "-a", TAG, "-m", f"Platterpus {TAG}", sha],
            cwd=seed,
            capture_output=True,
            text=True,
            env={
                **_git_env(),
                "GIT_COMMITTER_NAME": tagger[0],
                "GIT_COMMITTER_EMAIL": tagger[1],
            },
            timeout=60,
            check=True,
        )
    _git(seed, "push", "-q", "origin", f"refs/tags/{TAG}")


def _tag_gate(clone: Path, sha: str) -> tuple[int, str]:
    return _run_step(TAG_GATE, clone, PUBLISH_YML, SHA=sha, TAG=TAG)


def test_the_tag_gate_passes_release_s_annotated_tag_on_an_older_commit(
    origin: _Origin, tmp_path: Path
) -> None:
    """A retry of a real release's publish, after main has moved on."""
    _push_tag(tmp_path, origin.b, (BOT, BOT_EMAIL))
    clone = origin.shallow_clone(tmp_path, "rel")
    code, out = _tag_gate(clone, origin.b)
    assert code == 0, out
    assert "is the annotated tag release.yml made" in out


@pytest.mark.parametrize(
    "tagger",
    [None, ("Some Maintainer", "someone@example.invalid")],
    ids=["lightweight", "annotated-by-a-person"],
)
def test_the_tag_gate_refuses_a_hand_pushed_tag_on_an_older_commit(
    origin: _Origin, tmp_path: Path, tagger: tuple[str, str] | None
) -> None:
    """The case R94 names: a new `v*` tag on an old main commit publishes nothing."""
    _push_tag(tmp_path, origin.b, tagger)
    clone = origin.shallow_clone(tmp_path, "rel")
    # The ref gate alone lets it through: that is the hole this gate closes.
    assert _publish_gate(clone, origin.b, "tag", TAG)[0] == 0
    code, out = _tag_gate(clone, origin.b)
    assert code == 1, out
    assert "an older main commit" in out
    assert "not the tag release.yml makes" in out


def test_the_tag_gate_passes_any_tag_on_main_s_tip(
    origin: _Origin, tmp_path: Path
) -> None:
    """main's tip is what release.yml would release next, however it was tagged."""
    _push_tag(tmp_path, origin.d, None)
    clone = origin.shallow_clone(tmp_path, "main")
    code, out = _tag_gate(clone, origin.d)
    assert code == 0, out
    assert "is on main's tip" in out


def test_the_tag_gate_refuses_a_tag_that_no_longer_names_this_commit(
    origin: _Origin, tmp_path: Path
) -> None:
    """The run builds ``SHA``; a tag on GitHub naming another commit is refused,
    even release.yml's own."""
    _push_tag(tmp_path, origin.d, (BOT, BOT_EMAIL))
    clone = origin.shallow_clone(tmp_path, "rel")
    code, out = _tag_gate(clone, origin.b)
    assert code == 1, out
    assert f"names {origin.d}, not {origin.b}" in out


def test_the_tag_gate_refuses_when_it_cannot_read_the_tag(
    origin: _Origin, tmp_path: Path
) -> None:
    """No answer is not a yes."""
    _push_tag(tmp_path, origin.b, (BOT, BOT_EMAIL))
    clone = origin.shallow_clone(tmp_path, "rel")
    _git(clone, "remote", "set-url", "origin", f"file://{tmp_path / 'gone.git'}")
    code, out = _tag_gate(clone, origin.b)
    assert code == 1, out
    assert f"Could not fetch tag {TAG}" in out


def test_the_tag_gate_names_the_tagger_release_yml_sets() -> None:
    """Two files, one identity: if release.yml's tagger changed, every real
    release would be refused here, so the two are held equal."""
    gate = _step_script(TAG_GATE, PUBLISH_YML)
    tag_step = _step_script(TAG_STEP)
    assert f'GIT_COMMITTER_NAME="{BOT}"' in tag_step
    assert f'GIT_COMMITTER_EMAIL="{BOT_EMAIL}"' in tag_step
    assert f'bot="{BOT} <{BOT_EMAIL}>"' in gate


def test_the_tag_gate_runs_after_the_ref_gate_and_before_the_build() -> None:
    text = PUBLISH_YML.read_text(encoding="utf-8")
    assert (
        text.index(f"- name: {REF_GATE}")
        < text.index(f"- name: {TAG_GATE}")
        < text.index("- name: Build wheel + sdist and validate metadata")
    )


# --- an older `main` commit (TASKS R126 (b)) ---------------------------------
#
# The branch gate passes a commit that is on `main` but behind its tip, on
# purpose (`test_a_commit_on_main_that_is_no_longer_its_tip_passes`: `main` moves
# between a dispatch and its run). The audits of 2026-10-27/28 asked whether that
# lets a stale commit go out as a new version. It does not, because the later
# gates read the CHECKED-OUT commit and key on the TAG, so an older commit can
# only be released as the version it names itself, and only once:
#
#   * the changelog gate wants that commit's own CHANGELOG to carry a non-empty
#     `## [X.Y.Z]` for the tag under an empty `[Unreleased]`, which, of the
#     commits on `main`, only release commits have;
#   * the version check wants the binary built from that commit to print exactly
#     the tag's version (its `__version__`), which pins it to ONE release commit;
#   * the tag step refuses a tag that already names another commit, and the
#     publish step refuses a release that is already published
#     (`test_a_tag_on_another_commit_is_refused`,
#     `tests/test_release_uploads_while_draft.py`).
#
# A dispatch names a branch or a tag, never a SHA, so a dispatch on `main`
# releases its tip; an older commit arrives only by a tag pushed onto it, which
# takes push rights to tags and is then the deliberate release of that commit's
# own version. The PyPI half is publish-pypi.yml's tag gate (TASKS R94).

CHANGELOG_GATE: Final[str] = (
    "Changelog gate — refuse to tag with a non-empty [Unreleased]"
)
VERSION_CHECK: Final[str] = "Sanity-check the built AppImage"

#: The CHANGELOG of an older release commit: 0.7.5's, with nothing unreleased.
_OLD_CHANGELOG: Final[str] = (
    "# Changelog\n\n## [Unreleased]\n\n## [0.7.5] — 2026-10-01\n\n### Changed\n\n"
    "- What 0.7.5 shipped.\n\n## [0.7.4] — 2026-09-30\n\n- Before.\n"
)


def _python_on_path() -> dict[str, str]:
    """PATH with this interpreter's directory first: the gate runs `python`."""
    return {"PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"}


@pytest.mark.parametrize(
    ("tag", "passes"),
    [
        ("v0.7.5", True),  # the version this commit's CHANGELOG released
        ("v0.7.6", False),  # a newer version this commit knows nothing of
        ("v0.8.0", False),
    ],
)
def test_the_changelog_gate_refuses_an_older_commit_under_a_newer_tag(
    tmp_path: Path, tag: str, passes: bool
) -> None:
    (tmp_path / "CHANGELOG.md").write_text(_OLD_CHANGELOG, encoding="utf-8")
    code, out = _run_step(CHANGELOG_GATE, tmp_path, TAG=tag, **_python_on_path())
    assert (code == 0) is passes, out
    if not passes:
        assert f"no '## [{tag[1:]}]' section" in out, out


def test_the_changelog_gate_refuses_an_older_commit_with_entries_unreleased(
    tmp_path: Path,
) -> None:
    """An ordinary commit between releases: its [Unreleased] is not empty."""
    text = _OLD_CHANGELOG.replace(
        "## [Unreleased]\n\n", "## [Unreleased]\n\n- Not released yet.\n\n"
    )
    (tmp_path / "CHANGELOG.md").write_text(text, encoding="utf-8")
    code, out = _run_step(CHANGELOG_GATE, tmp_path, TAG="v0.7.5", **_python_on_path())
    assert code == 1, out
    assert "still has 1 line(s) under [Unreleased]" in out, out


def _fake_appimage(where: Path, version: str) -> None:
    """A stand-in that answers `--version` the way the built AppImage does.

    What it does that the real one does not: nothing else. The step under test
    reads only the first line of `--version`, so that is all it prints.
    """
    stub = where / "platterpus-x86_64.AppImage"
    stub.write_text(
        f'#!/bin/sh\necho "platterpus {version} (abc1234)"\n', encoding="utf-8"
    )


@pytest.mark.parametrize(
    ("built", "tag", "passes"),
    [
        ("0.7.5", "v0.7.5", True),
        ("0.7.5", "v0.7.6", False),  # an older commit under a newer tag
        ("0.7.5", "v0.7.4", False),  # and under an older one
        ("0.7.50", "v0.7.5", False),  # a prefix is not a match
        ("0.7.5", "v0.7.50", False),
    ],
)
def test_the_version_check_releases_a_build_only_under_its_own_version(
    tmp_path: Path, built: str, tag: str, passes: bool
) -> None:
    _fake_appimage(tmp_path, built)
    code, out = _run_step(VERSION_CHECK, tmp_path, TAG=tag)
    assert (code == 0) is passes, out
    if not passes:
        assert f"built version ('{built}'" in out, out


def test_the_gates_that_make_an_older_commit_safe_run_before_the_tag() -> None:
    """They refuse before anything is tagged or published, and they read the
    checkout (`$SHA`), never `main`'s tip, which is not what is being built."""
    text = RELEASE_YML.read_text(encoding="utf-8")
    order = [
        text.index(f"- name: {BRANCH_GATE}"),
        text.index(f"- name: {CHANGELOG_GATE}"),
        text.index(f"- name: {VERSION_CHECK}"),
        text.index(f"- name: {TAG_STEP}"),
        text.index(f"- name: {PUBLISH_STEP}"),
    ]
    assert order == sorted(order), order
    for step in (CHANGELOG_GATE, VERSION_CHECK):
        assert "origin/main" not in _step_script(step), step
    # The branch gate's own comment says why an older main commit passes it, so
    # the next reader of the gate finds the reasoning where the question arises.
    head = text[: text.index(f"- name: {BRANCH_GATE}")]
    gate_comment = head[head.rindex("# THE BRANCH GATE") :]
    assert "OLDER" in gate_comment and "R126" in gate_comment, gate_comment
