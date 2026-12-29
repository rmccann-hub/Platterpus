# SPDX-License-Identifier: GPL-3.0-only
"""One rule tells a rig script whether Platterpus is open (TASKS R198).

A script that needs the drive to itself has to know. On 2026-11-24 the round 42
wrapper searched the running programs for `platterpus.*AppImage`, found none, and
began beside a window that had been open since the evening before. The program itself
does not carry the AppImage's name: `platterpus_pids` in `drivetest.sh` says what it
does carry, and these tests run that function over lists of processes.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Final

import pytest

_REPO: Final[Path] = Path(__file__).resolve().parents[1]
_RIG_SCRIPTS: Final[Path] = _REPO / "docs" / "rig-scripts"
_HOME_OF_THE_RULE: Final[Path] = _RIG_SCRIPTS / "drivetest.sh"
_LISTS: Final[Path] = _REPO / "tests" / "fixtures" / "platterpus_process_lists.json"
_FUNCTION: Final[re.Pattern[str]] = re.compile(
    r"^platterpus_pids\(\) \{\n.*?^\}\n", re.MULTILINE | re.DOTALL
)
#: A search of the running programs for ours, by any of the tools that make one.
_ANOTHER_WAY: Final[re.Pattern[str]] = re.compile(
    r"\b(?:pgrep|pkill|pidof|killall|ps)\b[^\n]*(?:platterpus|appimage)", re.IGNORECASE
)


def _cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = json.loads(_LISTS.read_text(encoding="utf-8"))[
        "cases"
    ]
    return cases


def _rule() -> str:
    match = _FUNCTION.search(_HOME_OF_THE_RULE.read_text(encoding="utf-8"))
    assert match is not None, "platterpus_pids() is not in drivetest.sh"
    return match.group(0)


def _open_in(processes: dict[str, list[str]], tmp_path: Path) -> list[int]:
    """What the function prints for these processes, laid out as `/proc` is."""
    for pid, words in processes.items():
        folder = tmp_path / pid
        folder.mkdir()
        (folder / "cmdline").write_text(
            "".join(f"{word}\0" for word in words), encoding="utf-8"
        )
    # What else `/proc` holds, and a process that ended between the list and the read.
    (tmp_path / "self").mkdir()
    (tmp_path / "99999").mkdir()
    (tmp_path / "99999" / "cmdline").symlink_to(tmp_path / "gone")
    result = subprocess.run(
        ["bash", "-c", f"set -euo pipefail\n{_rule()}platterpus_pids"],
        env={"PATH": "/usr/bin:/bin", "PLATTERPUS_PROC": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert (result.returncode, result.stderr) == (0, "")
    return sorted(int(line) for line in result.stdout.split())


@pytest.mark.parametrize("number", [0, 1, 2, 3, 4, 5, 6])
def test_the_rule_finds_each_open_copy_and_nothing_else(
    number: int, tmp_path: Path
) -> None:
    case = _cases()[number]
    assert _open_in(case["processes"], tmp_path) == case["open"], case["name"]


def test_every_list_is_read() -> None:
    """The list of numbers above is literal, so a case added to the file is not run
    until it is added there; this says so."""
    assert len(_cases()) == 7
    assert sum(bool(case["open"]) for case in _cases()) == 6


def test_a_search_for_the_appimages_name_is_not_the_rule() -> None:
    """Why there is a rule: no open copy has the AppImage's name in its own command
    line, and in one of the lists no process matches the round 42 search at all."""
    missed = []
    for case in _cases():
        lines = {pid: " ".join(words) for pid, words in case["processes"].items()}
        for pid in case["open"]:
            assert "AppImage" not in lines[str(pid)], case["name"]
        if case["open"] and not any(
            re.search("platterpus.*AppImage", line) for line in lines.values()
        ):
            missed.append(case["name"])
    assert missed == ["a file that a launcher renamed, which the old search missed"]


def _shell_scripts() -> list[Path]:
    return sorted([*_RIG_SCRIPTS.glob("*.sh"), *_REPO.glob("*.sh")])


def _other_searches(text: str) -> list[str]:
    """The lines of a script, comments aside, that look for us in another way."""
    return [
        line.strip()
        for line in text.splitlines()
        if not line.lstrip().startswith("#") and _ANOTHER_WAY.search(line)
    ]


def test_no_script_looks_for_the_app_in_another_way() -> None:
    scripts = _shell_scripts()
    assert len(scripts) >= 4, [path.name for path in scripts]
    found = {
        path.name: lines
        for path in scripts
        if (lines := _other_searches(path.read_text(encoding="utf-8")))
    }
    assert not found, (
        f"{found} look for a running Platterpus by a name it does not carry. Copy "
        "platterpus_pids() from docs/rig-scripts/drivetest.sh and ask that."
    )


def test_every_copy_of_the_rule_is_the_same() -> None:
    """A rig script is one file that a person downloads, so it carries its own copy."""
    copies = [
        (path.name, match.group(0))
        for path in _shell_scripts()
        if (match := _FUNCTION.search(path.read_text(encoding="utf-8")))
    ]
    assert copies, "no script has the rule"
    assert [name for name, text in copies if text != _rule()] == []


@pytest.mark.parametrize(
    ("line", "wrong"),
    [
        ("while pgrep -f 'platterpus.*AppImage' >/dev/null; do", True),
        ('  ps -ef | grep -i "platterpus-x86_64.AppImage"', True),
        ("pgrep -x cyanrip >/dev/null 2>&1 || break", False),
        ("# pgrep -f platterpus found nothing", False),
        ('  while [ -n "$(platterpus_pids)" ]; do', False),
    ],
)
def test_the_sweep_can_fail_and_does_not_over_fire(line: str, wrong: bool) -> None:
    assert bool(_other_searches(line)) is wrong
