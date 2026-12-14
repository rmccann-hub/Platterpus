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
import re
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
    # EMPTY. Held the Run tests dialog until r45-eta (TASKS R263) gave it the
    # standard Close.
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


# --- One failure mark -------------------------------------------------------

#: The house's failure mark, beside ✓ ⚠ ⓘ: the one already used most (13 uses
#: against ✗'s 10 and ❌'s one, counted 2026-12-04).
FAILURE_MARK: Final[str] = "✖"

#: Other glyphs that read as "failed". ✕ is not here: it names a title bar's
#: close button in prose, not a status.
_OTHER_FAILURE_MARKS: Final[str] = "✗✘❌❎"

#: The EAC-compatible log text is EAC's, not ours, and stays as close to EAC as
#: it can (docs/eac-parity.md). None of its files uses a mark today; one that
#: ever needs EAC's own would be listed here with its reason.
_EAC_FORMAT_FILES: Final[frozenset[str]] = frozenset()


def _package_texts() -> dict[str, str]:
    """``{path under src/platterpus: text}`` for every text file in the package."""
    return {
        str(path.relative_to(SRC)): path.read_text(encoding="utf-8")
        for path in sorted(SRC.rglob("*"))
        if path.suffix in {".py", ".md", ".txt", ".html", ".json"}
        and "__pycache__" not in path.parts
    }


def test_one_failure_mark_on_screen_and_in_our_logs() -> None:
    """Every file under ``src/platterpus`` uses ✖ for "failed", never another."""
    texts = _package_texts()
    # Floor: the scan reads the package, and the mark is in use where it should be.
    assert len(texts) >= 300, f"only {len(texts)} files read"
    using = [where for where, text in texts.items() if FAILURE_MARK in text]
    assert len(using) >= 8, f"✖ found in only {using}"
    offenders = [
        f"{where}: {mark!r}"
        for where, text in texts.items()
        if where not in _EAC_FORMAT_FILES
        for mark in _OTHER_FAILURE_MARKS
        if mark in text
    ]
    assert not offenders, (
        f"use {FAILURE_MARK} for a failure, as everywhere else:\n  "
        + "\n  ".join(offenders)
    )


def test_the_marker_set_has_the_house_failure_mark() -> None:
    """The WCAG marker set (1.4.1) names the same failure mark this file holds."""
    from test_accessibility_standards import STATUS_MARKERS

    assert FAILURE_MARK in STATUS_MARKERS
    assert not set(_OTHER_FAILURE_MARKS) & STATUS_MARKERS


# --- One file-picker label ---------------------------------------------------

#: The house's labels for a button that opens a picker: "Choose a file…", the
#: clearest of the three in use on 2026-12-04 ("Browse…" names an action, not
#: what you get back; "Choose report…" did not say it opens a file picker), and
#: its twin for the one thing a file picker cannot return, a folder.
PICKER_LABELS: Final[dict[str, str]] = {
    "getOpenFileName": "Choose a file…",
    "getExistingDirectory": "Choose a folder…",
}

#: Labels the audit found for the same job, refused anywhere in the UI.
_OLD_PICKER_LABELS: Final[frozenset[str]] = frozenset(
    {"Browse…", "Browse...", "Choose report…", "Choose…", "Choose file…"}
)

#: Files that open a picker from something other than a button, with why.
_PICKER_NOT_A_BUTTON: Final[dict[str, str]] = {
    "ui/main_window_rip.py": (
        "the cover-art picker opens from the album menu's Set cover art from "
        "file… action, a menu item, not a button"
    ),
}


def test_every_picker_button_says_choose_a_file_or_a_folder() -> None:
    """A button that opens a file picker says "Choose a file…" (or "…a folder…")."""
    labels = _push_button_labels(UI)
    old = [
        f"{where}: {label!r}"
        for where, label in labels
        if _shown(label) in _OLD_PICKER_LABELS
    ]
    assert not old, "use 'Choose a file…' or 'Choose a folder…':\n  " + "\n  ".join(old)
    checked = 0
    missing: list[str] = []
    for path in sorted(UI.rglob("*.py")):
        where = str(path.relative_to(SRC))
        text = path.read_text(encoding="utf-8")
        for call, label in PICKER_LABELS.items():
            if f"QFileDialog.{call}" not in text or where in _PICKER_NOT_A_BUTTON:
                continue
            checked += 1
            if label not in {_shown(b) for f, b in labels if f == where}:
                missing.append(f"{where} calls {call} with no {label!r} button")
    # Floor: Settings (a file and a folder), Unsure positions and Run tests.
    assert checked >= 4, f"only {checked} picker(s) checked"
    assert not missing, "\n".join(missing)
    for where in _PICKER_NOT_A_BUTTON:
        text = (SRC / where).read_text(encoding="utf-8")
        assert "QFileDialog.getOpenFileName" in text, (
            f"{where} no longer opens a picker: delete its _PICKER_NOT_A_BUTTON entry"
        )


# --- One title per situation -------------------------------------------------


def _message_box_calls(root: Path) -> list[tuple[str, ast.Call]]:
    """``(file, call)`` for every ``message_boxes.<kind>(…)`` call under ``root``."""
    calls: list[tuple[str, ast.Call]] = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "message_boxes"
            ):
                calls.append((str(path.relative_to(SRC)), node))
    return calls


def _text_of(node: ast.expr) -> str:
    """A string argument's text, an f-string's literal parts, or ""."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(_text_of(v) for v in node.values)
    return ""


def test_every_no_drive_message_has_one_title() -> None:
    """ "No drive selected" is THE title, wherever a missing drive stops something.

    "Select a drive first." came under "Set up drive", "Select a drive first"
    and "Cannot rip" (TASKS R264); a person cannot tell three titles are one case.
    """
    from platterpus.ui.main_window_helpers import NO_DRIVE_TITLE

    titled: list[str] = []
    for where, call in _message_box_calls(UI):
        if len(call.args) < 3:
            continue
        title, body = call.args[1], _text_of(call.args[2])
        if "Select a drive first" in body or "no drive is selected" in body:
            assert isinstance(title, ast.Name) and title.id == "NO_DRIVE_TITLE", (
                f"{where}:{call.lineno} titles a no-drive message otherwise"
            )
            titled.append(f"{where}:{call.lineno}")
    # Floor: Set up drive, the read offset, and Rip as Unknown Album.
    assert len(titled) >= 3, titled
    assert NO_DRIVE_TITLE == "No drive selected"


def test_the_app_shortcut_has_one_set_of_titles() -> None:
    """The first-run offer and Settings → Add app shortcut… share their titles."""
    path = UI / "main_window_provision.py"
    text = path.read_text(encoding="utf-8")
    old = {
        "Add to your applications menu?",
        "Added to menu",
        "Shortcut added",
        "Couldn't add to menu",
        "Couldn't add shortcut",
    }
    back = [
        f"{where}:{call.lineno}: {_text_of(call.args[1])!r}"
        for where, call in _message_box_calls(UI)
        if len(call.args) >= 2 and _text_of(call.args[1]) in old
    ]
    assert not back, "an old shortcut title is back; use SHORTCUT_*:\n" + "\n".join(
        back
    )
    tree = ast.parse(text, filename=str(path))
    names: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in {
            "_on_add_app_shortcut",
            "_maybe_offer_appimage_integration",
        }:
            names[node.name] = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
    assert len(names) == 2, f"the two routes were not found: {sorted(names)}"
    for route, used in names.items():
        for title in ("SHORTCUT_ADDED_TITLE", "SHORTCUT_FAILED_TITLE"):
            assert title in used, f"{route} does not use {title}"


# --- What an ellipsis means --------------------------------------------------

#: A "…" closing a label, then a full stop: "Run setup….". Markdown emphasis may
#: sit between them ("**Set up drive…**."). A dot followed by a word character
#: is a file name (``….flac``), not the end of a sentence.
_ELLIPSIS_THEN_STOP: Final[re.Pattern[str]] = re.compile(r"…[*_`]*\.(?!\w)")


def _strings_shown(path: Path) -> list[str]:
    """Every string literal in ``path`` but its docstrings: what can reach a screen."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
            ):
                docstrings.add(id(body[0].value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


def test_no_ellipsis_is_followed_by_a_full_stop() -> None:
    """A label's "…" ends the label, not the sentence: reword, never "…."."""
    from platterpus.help_content import user_guide

    texts: dict[str, str] = {"help_content.user_guide()": user_guide()}
    for path in sorted((SRC / "guide").glob("*.md")):
        texts[str(path.relative_to(SRC))] = path.read_text(encoding="utf-8")
    texts["README.md"] = (SRC.parents[1] / "README.md").read_text(encoding="utf-8")
    for path in sorted(SRC.rglob("*.py")):
        texts[str(path.relative_to(SRC))] = "\n".join(_strings_shown(path))
    # Floor: the Guide, Getting started and the package were all read, and the
    # Guide is full of labels with an ellipsis, which is what is being checked.
    assert len(texts) >= 300, len(texts)
    assert texts["help_content.user_guide()"].count("…") >= 30
    offenders = [
        f"{where}: {text[max(0, m.start() - 40) : m.end()]!r}"
        for where, text in texts.items()
        for m in _ELLIPSIS_THEN_STOP.finditer(text)
    ]
    assert not offenders, (
        "an ellipsis then a full stop; reword so the label is not last:\n  "
        + "\n  ".join(offenders)
    )


def test_the_ellipsis_check_catches_each_shape() -> None:
    """It refuses "…." with and without emphasis, and passes a file name."""
    for bad in ("Run setup….", "**Set up drive…**.", "*Choose a build…*."):
        assert _ELLIPSIS_THEN_STOP.search(bad), bad
    for good in ("Run setup… now.", 'FILE "02 - ….flac"', "Set up drive…"):
        assert not _ELLIPSIS_THEN_STOP.search(good), good


# --- "Open … folder" asks nothing, so it has no ellipsis ----------------------


def test_opening_a_folder_has_no_ellipsis() -> None:
    """ "Open logs folder…" had one and "Open rip folder" did not; neither asks.

    An ellipsis says a further window opens that asks for something. Opening a
    folder in the file manager asks nothing, so neither label has one.
    """
    labels = [
        _shown(text)
        for path in sorted(UI.rglob("*.py"))
        for text in _strings_shown(path)
        if _shown(text).startswith("Open ") and "folder" in _shown(text)
    ]
    shown = {label for label in labels if len(label) < 40}
    # Floor: both labels the audit compared are found.
    assert {"Open logs folder", "Open rip folder"} <= shown, shown
    with_ellipsis = sorted(s for s in shown if s.endswith("…"))
    assert not with_ellipsis, with_ellipsis


def test_items_that_ask_nothing_have_no_ellipsis() -> None:
    """Gap G7 (TASKS R280): Help's User Guide, About Platterpus and Copy
    diagnostics, and the file viewer's Open externally, opened a window or handed
    off to another program with nothing asked, yet carried a "…". The ellipsis
    promises a question before anything happens, so these four have none.
    """
    shown = {
        _shown(text)
        for path in sorted(UI.rglob("*.py"))
        for text in _strings_shown(path)
    }
    for label in ("User Guide", "About Platterpus", "Copy diagnostics"):
        assert label in shown, label  # floor: the item is still found
        assert f"{label}…" not in shown, label
    assert "Open externally" in shown
    assert "Open externally…" not in shown
