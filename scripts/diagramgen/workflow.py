"""Four diagrams of how work moves (the owner, 2026-12-21: *"add options, diagrams, flow
charts, whatever to make our readme and such easy to use. make it accurate"*).

* :func:`release_prep` and :func:`release_workflow` are ``docs/architecture.md``
  §6's: what happens by hand before a release is dispatched (``CLAUDE.md`` → *CI /
  release*), and the steps ``release.yml`` then runs, read from the workflow.
* :func:`where_tests_run` is ``docs/testing.md`` §7's: what ``scripts/check.py`` runs,
  what CI runs, and what runs beyond the gate.
* :func:`branch_flow` is ``docs/github-workflow-sop.md``'s: a change from a session
  branch to ``main``'s merge commit, judged.

What these pictures name in the code is read from it: the release workflow's step
names, ``check.py``'s gates and floor, CI's Python versions, the collected-tests
floor, the steward's verdicts, and every file a box names, which is checked to
exist. A renamed step or file makes ``scripts/emit_diagrams.py`` fail rather than
draw a stale picture. A new file beside ``code_map.py`` for the same reason that
one is: four more pictures would take one module far past ~300 lines.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import check
import pr_steward

from diagramgen.contributor import WIDTH
from diagramgen.shapes import SOURCE, Step, box, box_height, column, heading
from platterpus.svg_picture import Picture

REPO: Final[Path] = Path(__file__).resolve().parents[2]


def _file(path: str) -> str:
    """``path``, after checking the repository has it: a stale name fails the draw."""
    if not (REPO / path).is_file():
        raise ValueError(f"a workflow picture names {path}, which does not exist")
    return path


def release_prep(alt: str) -> Picture:
    """``docs/diagrams/release-prep.svg``: the steps before ``release.yml`` is dispatched."""
    pic = Picture(WIDTH, 0, "Before a release is dispatched", alt, SOURCE)
    heading(
        pic,
        "Before a release is dispatched",
        "CLAUDE.md → CI / release; the reason for each step is architecture.md §6.3",
    )
    version_file = _file("src/platterpus/__init__.py")
    steps = (
        Step(
            "The owner's word, for this one release",
            "Releases are held since 2026-10-12; each word covers only the release "
            "it names.",
            "accent",
        ),
        Step(
            f"Bump __version__ in {version_file}",
            "The single source; pyproject.toml reads it.",
        ),
        Step(
            "Move CHANGELOG.md's [Unreleased] under ## [X.Y.Z] — <date>",
            "With its compare link, and the release added to the AppStream file.",
        ),
        Step(
            f"pytest {_file('tests/test_no_stale_version_claims.py')}",
            "The version-bump gate: the parity and roadmap lines name the release "
            f"too. Then restamp what {_file('tests/test_doc_version_stamps.py')} "
            "lists.",
        ),
        Step(
            "Re-run the generators, after the bump",
            f"{_file('scripts/emit_script_language.py')}, "
            f"{_file('scripts/emit_dependency_contract.py')}, "
            f"{_file('scripts/emit_bom.py')}",
        ),
        Step(
            "Merge the pull request with a merge commit",
            "Never a squash: laps and TASKS cite the branch's commits.",
        ),
        Step(
            "Wait for main's own CI on the merge commit",
            "Not the pull request's run: release.yml's CI gate reads main's.",
        ),
        Step(
            f"Dispatch {_file('.github/workflows/release.yml')} with the tag",
            "It makes the tag itself; never a hand build or a hand upload.",
            "accent",
        ),
    )
    spans = column(pic, 20, 70, WIDTH - 40, steps, gap=20.0)
    pic.height = int(spans[-1][1] + 20)
    return pic


#: The release workflow's steps this picture shows, each by the start of its
#: ``- name:`` in ``release.yml``, in the workflow's order, with what it does.
#: The steps left out install, verify the update files or rename the AppImage.
RELEASE_STEPS: Final[tuple[tuple[str, str], ...]] = (
    ("Handshake record", "Prints every open round; refuses nothing (protocol v8 §6b)."),
    ("CI gate", "Refuses a commit whose own CI is not green, or never ran."),
    ("Branch gate", "Refuses a commit that is not on main."),
    ("Changelog gate", "Refuses a non-empty [Unreleased], or no section for the tag."),
    ("Build the AppImage", "build/build_appimage.sh, the one recipe."),
    ("Sanity-check the built AppImage", "Its --version must name the tag."),
    ("Check the bundled attestation verifier", "The AppImage's own Python can verify."),
    ("Attest AppImage build provenance", "The build attestation the updater checks."),
    (
        "Check the attestation as the updater will",
        "Checked as an installed app will check it, before the release is seen.",
    ),
    (
        "Tag the release commit",
        "Made just before publishing, so a refusal leaves none.",
    ),
    (
        "Publish to GitHub Release",
        "A draft with every file, then published: immutable.",
    ),
    ("Trigger the PyPI publish", "publish-pypi.yml: the wheel and sdist, by OIDC."),
)


def _release_step_names() -> list[str]:
    """Every ``- name:`` of ``release.yml``, in order.

    String operations rather than a pattern: a ``\\s*(.+?)\\s*$`` pattern is
    super-linear on a long run of whitespace (``tests/test_regex_bounded_time.py``).
    """
    text = (REPO / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    names: list[str] = []
    for line in text.splitlines():
        head, sep, name = line.strip().partition("- name:")
        if sep and not head:
            names.append(name.strip())
    return names


def release_workflow(alt: str) -> Picture:
    """``docs/diagrams/release-workflow.svg``: what ``release.yml`` runs, gates first."""
    pic = Picture(WIDTH, 0, "What release.yml runs", alt, SOURCE)
    heading(
        pic,
        "What release.yml runs",
        "Its steps in order, by their names in the workflow; three gates before the build",
    )
    names = _release_step_names()
    at = 0
    steps: list[Step] = []
    for prefix, detail in RELEASE_STEPS:
        found = next(
            (i for i in range(at, len(names)) if names[i].startswith(prefix)), None
        )
        if found is None:
            raise ValueError(f"release.yml has no step {prefix!r} after step {at}")
        at = found + 1
        title = names[found].split(" — ", 1)[0]
        steps.append(
            Step(title, detail, "warn" if title.endswith("gate") else "border")
        )
    spans = column(pic, 20, 70, WIDTH - 40, tuple(steps), gap=14.0)
    pic.height = int(spans[-1][1] + 20)
    return pic


def ci_pythons(text: str) -> tuple[list[str], str]:
    """The ``test`` job's Python versions and the one that measures coverage.

    Both from ``ci.yml``'s own text. The coverage leg was taken for the newest version
    until 2026-12-28, which was true only while it was: with 3.15 in the matrix the
    picture would have put the floor on a leg that does not measure it (TASKS R101).
    """
    found = re.search(r"python-version:\s*\[([^\]]+)\]", text)
    legs = re.findall(r'- python-version: "([^"]+)"\n\s+coverage: true', text)
    if found is None or len(legs) != 1:
        raise ValueError("ci.yml has no python-version matrix with one coverage leg")
    pythons = [v.strip().strip("\"'") for v in found.group(1).split(",")]
    if legs[0] not in pythons:
        raise ValueError(f"ci.yml measures coverage on {legs[0]}, not in its matrix")
    return pythons, legs[0]


def where_tests_run(alt: str) -> Picture:
    """``docs/diagrams/test-gates.svg``: what runs where, and what each run proves."""
    pic = Picture(WIDTH, 0, "Where the tests run", alt, SOURCE)
    heading(
        pic,
        "Where the tests run",
        "check.py runs the gates of CI's lint, typecheck and test jobs, each exit code read",
    )
    baseline = _file("tests/collected-tests-baseline.txt")
    pythons, coverage_leg = ci_pythons(
        (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    gates = check._build_gates(set(), coverage=True)
    col_w = (WIDTH - 80) / 3
    xs = (20.0, 40.0 + col_w, 60.0 + 2 * col_w)
    titles = (
        "On your machine: python3 scripts/check.py",
        "CI: every push and pull request",
        "Beyond the gate",
    )
    local = tuple(
        Step(
            gate.name, f"floor {check.COVERAGE_FLOOR}%" if "pytest" in gate.name else ""
        )
        for gate in gates
    )
    ci = (
        Step(
            f"test, on Python {', '.join(pythons)}",
            f"Coverage floor {check.COVERAGE_FLOOR}% on the {coverage_leg} leg; a leg "
            f"that collects fewer tests than {baseline} names fails.",
        ),
        Step("ui-conformance", "The window matrix, once, on its own."),
        Step(
            "lint, typecheck and the rest",
            "The ruleset's required checks: read them live, never from prose.",
        ),
    )
    beyond = (
        Step(
            f"Weekly: {_file('scripts/mutation_sweep.py')}",
            "Mutation testing; never gates a merge.",
        ),
        Step(
            f"{_file('scripts/revert_probe.py')}",
            "Reverts a fix and runs its tests: detected, VACUOUS, REFUSED or "
            "NO EVIDENCE.",
        ),
        Step(
            "Real hardware: the Full acceptance run",
            "What no CI runner can show; the only run that counts as evidence.",
            "accent",
        ),
    )
    # The three headers share one height, so the columns start level below them.
    header = max(box_height(col_w, title, ()) for title in titles)
    bottom = 0.0
    for x, title, steps in zip(xs, titles, (local, ci, beyond), strict=True):
        box(pic, x, 66, col_w, title=title, fill="band", height=header)
        spans = column(pic, x, 66 + header + 16, col_w, steps, gap=16.0)
        bottom = max(bottom, spans[-1][1])
    pic.height = int(bottom + 20)
    return pic


def branch_flow(alt: str) -> Picture:
    """``docs/diagrams/branch-flow.svg``: one change, from a branch to ``main``."""
    pic = Picture(WIDTH, 0, "One change, from a branch to main", alt, SOURCE)
    heading(
        pic,
        "One change, from a branch to main",
        "CLAUDE.md → Commit & PR hygiene, which wins where this file differs",
    )
    verdicts = ", ".join(
        (
            pr_steward.GREEN,
            pr_steward.FAILED,
            pr_steward.PENDING,
            pr_steward.BLOCKED,
            pr_steward.CANCELLED,
        )
    )
    steward = _file("scripts/pr_steward.py")
    steps = (
        Step(
            "git switch -C <session branch> origin/main",
            "GitHub deleted the last one when it merged; the push makes it again.",
        ),
        Step(
            "Atomic commits, each test-green",
            "type(scope): a lowercase subject; the CHANGELOG bullet in the same "
            "commit; both trailers.",
        ),
        Step(
            "git push",
            "The proxy is fast-forward-only: no force-push, no branch delete, no tag.",
        ),
        Step("A pull request, when one is asked for", "Never a push to main."),
        Step(
            "Every required check green",
            f"Read from the default-branch ruleset: python3 {steward} --pr <N>.",
        ),
        Step(
            "Merge with a merge commit",
            "Squash and rebase are off: laps cite the branch's own commits.",
        ),
        Step(
            "Judge main's merge commit",
            f"python3 {steward} --sha <merge sha>: {verdicts}.",
            "accent",
        ),
    )
    spans = column(pic, 20, 70, WIDTH - 40, steps, gap=18.0)
    pic.height = int(spans[-1][1] + 20)
    return pic
