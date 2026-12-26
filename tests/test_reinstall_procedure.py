"""TASKS R292 (gap G19): one uninstall-and-reinstall procedure, findable from Help.

The owner offered on 2026-12-05 to uninstall and reinstall for testing and asked
for *"all the steps and checks"*. They were two copies in `docs/test-plan.md`,
both run from a terminal (Part A's `bash uninstall.sh`, `ls`, `distrobox list`
and `wget`; Test 9's lists before and after). Now they are one, Part A, in the
app's own windows, linked from the User Guide. These tests hold that: the link
lands on the heading, the procedure names every check the row asks for, no step
is typed into a terminal, and the second copy stays retired.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

from platterpus.help_content import USER_GUIDE

_REPO: Final[Path] = Path(__file__).resolve().parents[1]
_PLAN: Final[Path] = _REPO / "docs" / "test-plan.md"
_HEADING: Final[str] = (
    "## Part A — Uninstall and reinstall, then the Full acceptance run"
)
_LINK: Final[str] = (
    "https://github.com/rmccann-hub/Platterpus/blob/main/docs/test-plan.md#"
)


def _github_slug(heading: str) -> str:
    """GitHub's anchor for a Markdown heading: lower case, punctuation dropped
    (an em dash and a comma included), each space a hyphen."""
    text = heading.lstrip("#").strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def _part_a() -> str:
    text = _PLAN.read_text(encoding="utf-8")
    start = text.index(_HEADING)
    end = text.index("\n### A6 ", start)
    return text[start:end]


def test_the_user_guide_links_to_the_procedure_and_the_link_lands() -> None:
    """Findable from Help: the Uninstalling section's link names Part A's anchor."""
    section = USER_GUIDE[USER_GUIDE.index("## Uninstalling") :]
    section = section[: section.index("\n## ", 3)]
    anchors = re.findall(re.escape(_LINK) + r"(\S+)", section)
    assert anchors == [_github_slug(_HEADING)], anchors
    assert _github_slug(_HEADING) == (
        "part-a--uninstall-and-reinstall-then-the-full-acceptance-run"
    )
    assert _PLAN.read_text(encoding="utf-8").count(f"\n{_HEADING}\n") == 1


def test_the_procedure_is_three_steps_and_names_every_check_the_row_asks_for() -> None:
    part = _part_a()
    for step in ("1. **Uninstall.**", "2. **Install fresh.**", "3. **Run the file.**"):
        assert step in part, step
    # Each check TASKS R292 names, in the words the windows use.
    for check in (
        "My settings and measured drive data",
        "Logs, test runs and report bundles",
        "MusicBrainz Picard",
        "Your music is never removed",
        "found nothing of Platterpus's left behind",
        "~/.local/bin/cyanrip",
        "`ripping` container",
        "~/.config/platterpus",
        "menu entry",
        "Check an old rip",
        "Releases page",
        "expect-installed setup",
        "R293",
        "approved cyanrip build",
        "+667",
        "Save offset",
        "Full acceptance",
    ):
        assert check in part, check


def test_no_step_of_the_procedure_is_typed_into_a_terminal() -> None:
    """The owner's rule: three steps and a file to run, nothing typed."""
    part = _part_a()
    assert "```" not in part
    for command in ("wget", "bash uninstall.sh", "distrobox list", "chmod", "ls ~"):
        assert command not in part, command


def test_the_procedure_says_what_only_the_owners_machine_can_show() -> None:
    """Honest about the checks no script can make."""
    part = _part_a()
    assert "only your desktop can show" in part
    assert "Only your machine and your network can give this figure" in part


def test_the_second_copy_stays_retired_and_points_here() -> None:
    text = _PLAN.read_text(encoding="utf-8")
    test9 = text[text.index("## Test 9 ") : text.index("## Test 10 ")]
    assert test9.startswith("## Test 9 — retired (2026-12-16)")
    assert "Part A" in test9 and "R292" in test9
    assert "podman images" in test9  # named as what it was, in prose only
    assert "```" not in test9
