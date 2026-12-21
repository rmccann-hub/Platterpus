"""Read the words a README picture shows out of the code, or refuse to draw.

The README's pictures (:mod:`diagramgen.readme`, TASKS R399) name windows, buttons,
steps, files and flags. Each name is read here from the code that defines it, and
every helper raises ``ValueError`` when the code no longer says it, so
``scripts/emit_diagrams.py`` fails rather than draw a stale box. Words in a window
module are read from its source as text, because importing it would pull in Qt.
Split from ``readme.py`` to keep each module to one job (CLAUDE.md, ~300 lines).
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from platterpus.deps.host_setup import HostSetup
from platterpus.deps.step_engine import CommandRunner

REPO: Final[Path] = Path(__file__).resolve().parents[2]

#: The UI files whose words these pictures show.
MAIN_WINDOW: Final[str] = "src/platterpus/ui/main_window.py"
PROVISION: Final[str] = "src/platterpus/ui/main_window_provision.py"
DRIVE: Final[str] = "src/platterpus/ui/main_window_drive.py"
NOTICE: Final[str] = "src/platterpus/ui/setup_needed_notice.py"
SETUP_DIALOG: Final[str] = "src/platterpus/ui/host_setup_dialog.py"
BACKEND: Final[str] = "src/platterpus/adapters/cyanrip_backend.py"


def existing(path: str) -> str:
    """``path``, after checking the repository has it: a stale name fails the draw."""
    if not (REPO / path).is_file():
        raise ValueError(f"a README picture names {path}, which does not exist")
    return path


def source(path: str) -> str:
    """The text of a repository file the pictures read words from."""
    return (REPO / existing(path)).read_text(encoding="utf-8")


def says(path: str, literal: str) -> None:
    """Raise unless ``path`` holds ``literal``: the word a box shows is the code's."""
    if literal not in source(path):
        raise ValueError(f"{path} no longer holds {literal!r}; redraw the picture")


def label(path: str, literal: str) -> str:
    """A menu or button label as the app shows it: its source text, less the ``&``."""
    says(path, f'"{literal}"')
    return literal.replace("&", "")


def constant(path: str, name: str) -> str:
    """A module-level ``NAME: str = "…"`` constant, read from the source as text."""
    for line in source(path).splitlines():
        head, sep, value = line.partition(" = ")
        if sep and head.split(":")[0].strip() == name:
            text = value.strip()
            if len(text) >= 2 and text[0] == text[-1] == '"':
                return text[1:-1]
    raise ValueError(f"{path} has no string constant {name}")


def in_order(path: str, function: str, calls: tuple[str, ...]) -> None:
    """Raise unless ``function`` in ``path`` calls each of ``calls``, in this order."""
    text = source(path)
    start = text.find(f"def {function}(")
    if start < 0:
        raise ValueError(f"{path} has no {function}")
    end = text.find("\n    def ", start + 1)
    body = text[start : end if end > 0 else len(text)]
    places = [body.find(f"self.{call}(") for call in calls]
    if -1 in places or places != sorted(places):
        raise ValueError(f"{function} no longer calls {calls} in this order")


class _NoRunner:
    """A runner that runs nothing: the pictures read the plan's titles, never run it."""

    def which(self, name: str) -> bool:
        return False

    def exists(self, path: Path) -> bool:
        return False

    def run(self, argv: list[str]) -> tuple[int, str]:
        raise RuntimeError("a diagram never runs a setup command")


def setup_step_titles() -> list[str]:
    """The setup window's steps, by their own titles, in the order they run."""
    runner: CommandRunner = _NoRunner()
    plan = HostSetup(runner=runner)
    return [plan._TITLES[step] for step in plan.STEP_IDS]
