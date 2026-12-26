# SPDX-License-Identifier: GPL-3.0-only
"""The menus and windows, one map: every item, every window, and who is over whom.

**Why this exists (TASKS R348, the owner, 2026-12-12).** *"who is over who, when
they can arrive, and what does what, where they are, take a toll and make things
hard ... i see things in a certain drop down menu bar i would expect to be in
another, i see things that are in multiple places"*. Found in the code that day:
File held only Quit, Settings sat under Tools rather than in KDE's Settings menu,
*Set up drive…* was a button in two windows and ten code paths opened it, and
Setup & Updates mixed the ripper's build, the dependencies, the drive and a
desktop shortcut. The owner approved one layout and one window rule; this file is
that map, read from the code, so a later change cannot quietly undo it:

* **every menu item** is listed below, in the owner's order, and the built menu
  bar must equal it (:data:`EXPECTED_MENUS`);
* **each action has one home**: no label in two menus; a second place is only a
  shortcut to the same QAction, named the same (the disc panel's album menu);
* **every button on the main window that opens a window** is such a shortcut, or
  is named here with the window it opens (:data:`WINDOW_BUTTONS`);
* **every window** (every dialog class in the package, found by reading the
  source) is on the map with its kind, where it opens from and how
  (:data:`WINDOWS`), so a new window must be placed before it can ship;
* **the window rule** is checked by driving the real window: a window to read or
  work in never blocks, opens once, and is parented to the main window; a
  question blocks only the window that asked; Settings blocks only the main
  window; and nothing opens while the window is built.

`tests/test_help_documents_the_menu.py` holds the Guide to the same menus; this
file holds the menus and windows to the owner's map.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final

import pytest
from conftest import stop_window_threads
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox, QPushButton
from test_ui_main_window import _make_window

from platterpus.ui import message_boxes, window_modality

SRC: Final[Path] = Path(__file__).resolve().parents[1] / "src" / "platterpus"

#: A separator in :data:`EXPECTED_MENUS`.
SEP: Final[str] = "—"

#: Each menu-bar menu: its title, then its items in order, as Qt shows them
#: (mnemonics included). A submenu is ``(title, items)``. The owner's layout of
#: 2026-12-12, approved for 0.7.137 (KDE's order: File, Rip, Tools, Settings,
#: Help). Settings is Alt+N and Rip Alt+I: Alt+S and Alt+R are the Start rip and
#: Refresh buttons'.
EXPECTED_MENUS: Final[tuple[tuple[str, tuple[object, ...]], ...]] = (
    ("&File", ("Check an &old rip…", "Check &unsure positions…", SEP, "&Quit")),
    (
        "R&ip",
        (
            "&Start rip",
            "Rip as &unknown album…",
            "Find the &release by hand…",
            "Set cover art from &file…",
        ),
    ),
    (
        "&Tools",
        (
            "Check &dependencies",
            "Dia&gnose drive access…",
            "&Run tests…",
            SEP,
            "&Clean up old files…",
            "U&ninstall Platterpus…",
        ),
    ),
    (
        "Setti&ngs",
        (
            "&Configure Platterpus…",
            "Set up &drive…",
            "Change cyanrip &build…",
            SEP,
            "Run &setup again…",
            "Add app shor&tcut…",
        ),
    ),
    (
        "&Help",
        (
            "&User Guide",
            "&Getting started…",
            "Check for up&dates…",
            (
                "Report a &problem",
                (
                    "Copy &diagnostics",
                    "&Report this drive",
                    "Open the &folder of files to send",
                    "Open &logs folder",
                ),
            ),
            SEP,
            "&About Platterpus",
        ),
    ),
)

#: The items that carry a keyboard shortcut, and no others: the platform's
#: standard ones (Quit, Preferences, Help contents) and Start rip's Ctrl+R.
WITH_SHORTCUTS: Final[frozenset[str]] = frozenset(
    {"&Quit", "&Configure Platterpus…", "&User Guide", "&Start rip"}
)

#: Buttons on the main window whose words end in "…" (they open a window), each
#: with the window it opens and why it is a button and not a menu item: a button
#: that acts on what is on screen. Empty: the rip pane's View buttons say
#: "View log" and the like, with no "…", and every other window opens from the
#: menus. A button added here needs a sentence somebody can disagree with.
WINDOW_BUTTONS: Final[dict[str, str]] = {}

#: How each kind of window behaves under the owner's window rule.
READING: Final[str] = "reading"  # modeless, one of each, never blocks
QUESTION: Final[str] = "question"  # blocks only the window that asked
SETTINGS: Final[str] = "settings"  # blocks only the main window

#: Every dialog class in the package: ``{class: (kind, where it opens from)}``.
#: Read from the source by :func:`_dialog_classes`; a class missing here fails.
WINDOWS: Final[dict[str, tuple[str, str]]] = {
    "AboutDialog": (READING, "Help → About Platterpus"),
    "HelpDialog": (READING, "Help → User Guide"),
    "GettingStartedDialog": (READING, "Help → Getting started…"),
    "DiagnosticsDialog": (READING, "Help → Report a problem → Copy diagnostics"),
    "DriveReportDialog": (READING, "Help → Report a problem → Report this drive"),
    "OldRipDialog": (READING, "File → Check an old rip…"),
    "UnsurePositionsDialog": (READING, "File → Check unsure positions…"),
    "RunTestsDialog": (READING, "Tools → Run tests…"),
    "ScriptConsoleDialog": (READING, "Tools → Run tests… → Edit script…"),
    "FileViewerDialog": (READING, "the rip pane's View log, report and cue buttons"),
    "SettingsDialog": (SETTINGS, "Settings → Configure Platterpus…"),
    "DriveSetupDialog": (
        QUESTION,
        "Settings → Set up drive…; and by itself for a drive review, with an "
        "audio CD in and the drive's setup out of date (TASKS R310, the owner's "
        "rule: test the drive once, up front, and again when it changes)",
    ),
    "HostSetupDialog": (QUESTION, "Settings → Run setup again…; the first-run Yes"),
    "RipperPickerDialog": (QUESTION, "Settings → Change cyanrip build…"),
    "UninstallDialog": (QUESTION, "Tools → Uninstall Platterpus…"),
    "CleanUpDialog": (QUESTION, "Tools → Clean up old files…"),
    "FindReleaseDialog": (QUESTION, "Rip → Find the release by hand…"),
    "UnknownAlbumDialog": (QUESTION, "Rip → Rip as unknown album…"),
    "ReleasePickerDialog": (
        QUESTION,
        "Pick a release: when MusicBrainz names more than one release for the "
        "disc, held until the main window is free (TASKS R96)",
    ),
    "CoverViewer": (
        READING,
        "the disc panel's cover thumbnail, pressed (TASKS R350): one, brought "
        "forward when pressed again",
    ),
    "TagViewDialog": (
        READING,
        "a right-click: the track list's Show the tags… or the disc panel's Show "
        "every tag… (TASKS R351): one, a new request replaces it",
    ),
    "ManualInstallDialog": (QUESTION, "Tools → Check dependencies, a tool missing"),
    "PendingInstallsDialog": (QUESTION, "Tools → Check dependencies, installs queued"),
}

#: The dialog classes the rest derive from.
_DIALOG_ROOTS: Final[frozenset[str]] = frozenset(
    {"QDialog", "QMessageBox", "CenteredDialog", "QWizard", "QProgressDialog"}
)


def _dialog_classes() -> dict[str, str]:
    """``{class name: module path}`` for every dialog class under ``src/platterpus``."""
    bases: dict[str, list[str]] = {}
    where: dict[str, str] = {}
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef):
                bases[node.name] = [
                    b.id if isinstance(b, ast.Name) else getattr(b, "attr", "")
                    for b in node.bases
                ]
                where[node.name] = str(path.relative_to(SRC))

    def is_dialog(name: str, depth: int = 0) -> bool:
        if name in _DIALOG_ROOTS:
            return True
        return depth < 10 and any(is_dialog(b, depth + 1) for b in bases.get(name, []))

    return {
        name: where[name]
        for name in bases
        if name not in _DIALOG_ROOTS and is_dialog(name)
    }


@pytest.fixture()
def window(qapp: QApplication) -> Iterator[Any]:
    """A real main window, its threads stopped afterwards."""
    made = _make_window(qapp)
    yield made
    for dialog in made.findChildren(QDialog):
        dialog.close()
    stop_window_threads(made)
    made.deleteLater()


def _shape(menu: QMenu) -> tuple[object, ...]:
    """A built menu in :data:`EXPECTED_MENUS`'s shape."""
    items: list[object] = []
    for action in menu.actions():
        if action.isSeparator():
            items.append(SEP)
        elif action.menu() is not None:
            sub = action.menu()
            assert isinstance(sub, QMenu)
            items.append((sub.title(), _shape(sub)))
        else:
            items.append(action.text())
    return tuple(items)


def _actions(window: Any) -> list[tuple[str, Any]]:
    """``(menu path, action)`` for every item in every menu, submenus included."""
    found: list[tuple[str, Any]] = []

    def walk(menu: QMenu, path: str) -> None:
        for action in menu.actions():
            if action.isSeparator():
                continue
            sub = action.menu()
            if isinstance(sub, QMenu):
                walk(sub, f"{path} → {sub.title()}")
            else:
                found.append((path, action))

    for top in window.menuBar().actions():
        menu = top.menu()
        if isinstance(menu, QMenu):
            walk(menu, menu.title())
    return found


def _plain(label: str) -> str:
    return label.replace("&&", "\0").replace("&", "").replace("\0", "&")


# --- Every menu item, in the owner's layout ----------------------------------


def test_the_menu_bar_is_the_owners_layout(window: Any) -> None:
    built = tuple(
        (top.menu().title(), _shape(top.menu()))
        for top in window.menuBar().actions()
        if isinstance(top.menu(), QMenu)
    )
    assert built == EXPECTED_MENUS


def test_only_the_everyday_items_carry_a_shortcut(window: Any) -> None:
    with_keys = {
        action.text()
        for _path, action in _actions(window)
        if not action.shortcut().isEmpty()
    }
    assert with_keys == WITH_SHORTCUTS


# --- One home for each action --------------------------------------------------


def test_each_action_has_one_home_and_a_shortcut_is_the_same_action(
    window: Any,
) -> None:
    """No label in two menus; the album menu shows the Rip menu's own QActions."""
    labels = [_plain(action.text()) for _path, action in _actions(window)]
    assert len(labels) >= 22, f"floor: the menus were read ({len(labels)} items)"
    twice = sorted({label for label in labels if labels.count(label) > 1})
    assert twice == [], f"an action in two homes: {twice}"

    rip_actions = {
        id(action): action for path, action in _actions(window) if path == "R&ip"
    }
    album = window._disc_info_panel.album_menu()
    try:
        shown = [a for a in album.actions() if a.text() and id(a) in rip_actions]
        assert [a.text() for a in shown] == [
            "Set cover art from &file…",
            "Find the &release by hand…",
        ], "the album menu's shortcuts are not the Rip menu's own actions"
    finally:
        album.deleteLater()


def test_every_main_window_button_that_opens_a_window_is_on_the_map(
    window: Any,
) -> None:
    """A button whose words end in "…" opens a window; it is a shortcut to a
    menu item with the same words, or named in :data:`WINDOW_BUTTONS`."""
    menu_labels = {_plain(action.text()) for _path, action in _actions(window)}
    buttons = [_plain(b.text()) for b in window.findChildren(QPushButton) if b.text()]
    assert len(buttons) >= 5, f"floor: the window's buttons were read: {buttons}"
    opening = [b for b in buttons if b.endswith("…")]
    stray = [b for b in opening if b not in menu_labels and b not in WINDOW_BUTTONS]
    assert stray == [], f"buttons that open a window, on no map: {stray}"


# --- Every window, and the rule it follows -------------------------------------


def test_every_window_in_the_source_is_on_the_map() -> None:
    found = _dialog_classes()
    assert len(found) >= 15, f"floor: the dialog classes were read: {sorted(found)}"
    missing = sorted(set(found) - set(WINDOWS))
    assert missing == [], (
        "these windows are on no map; give each its kind and where it opens "
        f"in WINDOWS: {[(name, found[name]) for name in missing]}"
    )
    gone = sorted(set(WINDOWS) - set(found))
    assert gone == [], f"the map names windows the source no longer has: {gone}"


def test_the_map_names_only_menu_items_that_exist(window: Any) -> None:
    """Each "Menu → Item" the map gives as a window's home is a real item."""
    paths = {
        f"{_plain(path)} → {_plain(action.text())}" for path, action in _actions(window)
    }
    for name, (_kind, where) in WINDOWS.items():
        for home in where.split(";"):
            home = home.strip()
            first = home.split(" → ")[0]
            if first not in {"File", "Rip", "Tools", "Settings", "Help"}:
                continue
            menu_path = " → ".join(home.split(" → ")[:3]).split(",")[0]
            assert any(menu_path.startswith(p) for p in paths), (name, home)


#: The reading windows a menu item opens, by the item's words.
_READING_ITEMS: Final[dict[str, str]] = {
    "User Guide": "HelpDialog",
    "About Platterpus": "AboutDialog",
    "Copy diagnostics": "DiagnosticsDialog",
    "Report this drive": "DriveReportDialog",
    "Getting started…": "GettingStartedDialog",
    "Check an old rip…": "OldRipDialog",
    "Check unsure positions…": "UnsurePositionsDialog",
    "Run tests…": "RunTestsDialog",
}


def test_a_reading_window_never_blocks_opens_once_and_sits_on_the_window(
    window: Any, qapp: QApplication
) -> None:
    """The owner's rule for windows to read or work in, driven through the menus."""
    assert set(_READING_ITEMS.values()) <= {
        name for name, (kind, _w) in WINDOWS.items() if kind == READING
    }
    by_label = {_plain(action.text()): action for _path, action in _actions(window)}
    for label, class_name in _READING_ITEMS.items():
        by_label[label].trigger()
        by_label[label].trigger()
        qapp.processEvents()
        open_now = [
            d
            for d in window.findChildren(QDialog)
            if type(d).__name__ == class_name and d.isVisible()
        ]
        assert len(open_now) == 1, f"{label}: {len(open_now)} windows open"
        dialog = open_now[0]
        assert not dialog.isModal(), f"{label} blocks"
        assert dialog.windowModality() == Qt.WindowModality.NonModal, label
        assert dialog.parentWidget() is window, f"{label} is not over the window"
        dialog.close()
        qapp.processEvents()
    # Edit script…, the one reading window a button opens, behaves the same.
    console = window.open_script_console()
    assert window.open_script_console() is console
    assert not console.isModal() and console.parentWidget() is window
    console.close_for("the test is done")


def test_a_question_blocks_only_the_window_that_asked(window: Any) -> None:
    """Every question runs through `run_window_modal`, which makes it
    window-modal: `exec()` alone made each one application-modal."""
    seen: list[Qt.WindowModality] = []
    box = QMessageBox(window)
    box.exec = lambda: seen.append(box.windowModality()) or 0  # type: ignore[method-assign]  # record, do not block
    window_modality.run_window_modal(box)
    assert seen == [Qt.WindowModality.WindowModal]
    # The four stock boxes go the same way (`_run_modal`).
    stock = message_boxes.build(QMessageBox.Icon.Question, window, "Sure?", "Sure?")
    stock.exec = lambda: seen.append(stock.windowModality()) or 0  # type: ignore[method-assign]  # record, do not block
    message_boxes._run_modal(stock)
    assert seen[-1] == Qt.WindowModality.WindowModal
    # A box with no window to be modal to stays application-modal.
    orphan = QMessageBox()
    orphan.exec = lambda: seen.append(orphan.windowModality()) or 0  # type: ignore[method-assign]  # record, do not block
    window_modality.run_window_modal(orphan)
    assert seen[-1] != Qt.WindowModality.WindowModal
    orphan.deleteLater()


def test_settings_blocks_only_the_main_window(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from platterpus.ui.settings_dialog import SettingsDialog

    seen: list[tuple[Qt.WindowModality, object]] = []

    def record(self: SettingsDialog) -> int:
        seen.append((self.windowModality(), self.parentWidget()))
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(SettingsDialog, "exec", record)
    by_label = {_plain(action.text()): action for _path, action in _actions(window)}
    by_label["Configure Platterpus…"].trigger()
    assert seen == [(Qt.WindowModality.WindowModal, window)]


def test_no_window_in_the_ui_runs_its_own_exec(window: Any) -> None:
    """Every ``exec()`` in ``ui/`` is the one in `run_window_modal`.

    A bare ``dialog.exec()`` is application-modal: it is how the User Guide,
    About and every question used to freeze every window. Floor: the runner is
    called from at least ten places, so a scan that read nothing cannot pass.
    """
    bare: list[str] = []
    callers = 0
    for path in sorted((SRC / "ui").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for func in ast.walk(tree):
            if not isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in ast.walk(func):
                if not isinstance(node, ast.Call):
                    continue
                target = node.func
                if isinstance(target, ast.Name) and target.id == "run_window_modal":
                    callers += 1
                if (
                    isinstance(target, ast.Attribute)
                    and target.attr == "run_window_modal"
                ):
                    callers += 1
                # A `QEventLoop` named `loop` runs `exec()` too; it is no window.
                if (
                    isinstance(target, ast.Attribute)
                    and target.attr == "exec"
                    and not node.args
                    and func.name != "run_window_modal"
                    and not (
                        isinstance(target.value, ast.Name) and target.value.id == "loop"
                    )
                ):
                    bare.append(f"{path.relative_to(SRC)}:{node.lineno} in {func.name}")
    assert callers >= 10, f"floor: run_window_modal called {callers} times"
    assert bare == [], "a window runs its own exec():\n" + "\n".join(bare)


def test_nothing_opens_while_the_window_is_built(
    window: Any, qapp: QApplication
) -> None:
    """Nothing opens unasked: building the window shows no dialog."""
    qapp.processEvents()
    shown = [
        type(w).__name__
        for w in QApplication.topLevelWidgets()
        if isinstance(w, QDialog) and w.isVisible()
    ]
    assert shown == [], f"windows opened that nobody asked for: {shown}"


def test_an_open_about_follows_the_install_as_it_changes(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """About stays open beside every other window (TASKS R348) and carries the
    status lines Setup & Updates used to, so what its *Setup* section says must
    follow the install while it is open: a drive set up or an offset saved
    (`_refresh_setting_views`), and a dependency check that lands."""
    rows = [("Drive", "the line before")]
    monkeypatch.setattr(window, "_setup_standing_rows", lambda: list(rows))
    window._on_show_about()
    about = window._single_windows["about"]
    assert "the line before" in about._viewer.toPlainText()
    rows[0] = ("Drive", "the line after a drive setup")
    window._refresh_setting_views()
    text = about._viewer.toPlainText()
    assert "the line after a drive setup" in text and "the line before" not in text
    rows[0] = ("Dependencies", "the line after a check")
    window._on_dependency_check_landed(None, show_summary=False)
    assert "the line after a check" in about._viewer.toPlainText()
    about.close()
