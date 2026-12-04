"""The house style a screen audit found broken, held so it stays fixed.

**Where this came from.** A screenshot audit of every window on 2026-12-04
(TASKS R264) found the same thing done several ways: two Close styles, three
failure marks, three labels on a button that opens a file picker, and an
ellipsis followed by a full stop. None was a decision; each was drift, and drift
comes back unless something fails when it does. Each test below reads the
source, the way ``test_accessibility_standards.py`` does, and each has a floor so
that a scan which stopped matching cannot pass by finding nothing.

**Why a file of its own.** The homes considered and rejected:
``test_accessibility_standards.py`` holds WCAG criteria (its marker set is
updated beside this file, not duplicated here); ``test_help_documents_the_menu.py``
holds the menu and the Guide against each other (it gets the exact-path test);
``test_terms_both_projects_use.py`` is driven by the glossary's table of words,
which has no row for a mark or a button; ``test_option_labels.py`` is the
Settings combos' naming rule.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

SRC: Final[Path] = Path(__file__).resolve().parents[1] / "src" / "platterpus"
UI: Final[Path] = SRC / "ui"


def _push_button_labels(root: Path) -> list[tuple[str, str]]:
    """``(file, label)`` for every ``QPushButton("literal", …)`` under ``root``."""
    found: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and getattr(node.func, "id", getattr(node.func, "attr", ""))
                == "QPushButton"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                found.append((str(path.relative_to(SRC)), node.args[0].value))
    return found


def _shown(label: str) -> str:
    """A label as the user reads it: Qt's ``&`` mnemonic marks removed."""
    literal = "\x00"
    return label.replace("&&", literal).replace("&", "").replace(literal, "&")


# --- One Close style --------------------------------------------------------

#: Windows still on a hand-made Close, each with why it is not fixed here. A
#: hold must still be needed: the test below fails once the file no longer has
#: one, so the entry is deleted with the fix rather than left to excuse the next.
_CLOSE_HELD: Final[dict[str, str]] = {
    "ui/dialogs/run_tests_dialog.py": (
        "the Run tests dialog is being reworked on another branch (r45-eta, "
        "2026-12-04); its Close moves to the standard one there"
    ),
}


def test_every_close_is_qts_standard_close() -> None:
    """A window closes with ``QDialogButtonBox.StandardButton.Close``.

    The desktop's style places and labels it, and Esc reaches it. A hand-made
    "Close" button looked and sat differently in three windows (the script
    console, Run tests and Unsure positions).
    """
    labels = _push_button_labels(UI)
    # Floor: the scan reads the buttons at all.
    # 36 measured 2026-12-04.
    assert len(labels) >= 30, f"only {len(labels)} QPushButton labels found"
    standard = sum(
        p.read_text(encoding="utf-8").count("StandardButton.Close")
        for p in UI.rglob("*.py")
    )
    assert standard >= 10, f"only {standard} standard Close buttons found"
    hand_made = sorted({f for f, label in labels if _shown(label) == "Close"})
    assert [f for f in hand_made if f not in _CLOSE_HELD] == [], (
        "a hand-made Close button; use QDialogButtonBox.StandardButton.Close"
    )
    assert sorted(_CLOSE_HELD) == hand_made, (
        "a held file no longer has a hand-made Close: delete its _CLOSE_HELD entry"
    )
