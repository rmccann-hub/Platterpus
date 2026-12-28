"""Tools → Run tests… — choose a test, see what it will do, run it.

**The owner's design** (TASKS R188, 2026-11-17; screenshots approved
2026-11-23). One screen in place of *Run acceptance test…*, *Run acceptance test
with an unknown disc…* and the script console's Load…, Choose… and Use built-in
buttons. Those pickers could reach only the full acceptance test among the
scripts packed inside the AppImage, so a script we named to the owner (the
over-read probe) was one they could not pick.

Three tabs choose the test, each producing one
:class:`~platterpus.uiscript.chosen_test.ChosenTest`:

* **Pre-built and yours**: the pre-built tests (``uiscript/prebuilt.py``), then
  every file in ``~/.config/platterpus/scripts/``, scanned when the screen opens
  and marked "(yours)".
* **Combination**: tick built-in blocks, each saying what it needs. They run in
  the catalogue's fixed order, and the setup they need is added once and named.
* **Script file**: any file, checked by content before Run is enabled.

Under the choice a box says what will run (by title), how long it takes and
whether it counts as evidence. **Run** starts the same session the old menu item
did (session folder, sleep lock, settings restored, one bundle), through the
window's callable; **Edit script…** opens the chosen script in the console; *Run
this at start-up* holds the two start-up settings, homed here
(``ui/setting_homes.py``).

**Nothing here blocks.** The work on a selection is reading a small packaged
file and parsing it (the Full acceptance run, 2,073 lines, parses in milliseconds) and the
estimate, which walks the steps in memory; the folder scan lists one small
folder once. The session's own slow parts (the sleep lock, the bundle) run on
the window's daemon threads, as they always have.

Every label that can carry a file name is PlainText (CLAUDE.md, inbound seam).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialogButtonBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from platterpus.config import Config
from platterpus.read_rate import ReadRate
from platterpus.ui.accessibility import COMMIT_HEIGHT_PX
from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.ui.dialogs.current_page_tabs import CurrentPageTabWidget
from platterpus.ui.dialogs.fit_scroll_area import FitScrollArea, RowsWrappedList
from platterpus.ui.dialogs.script_settings_box import ScriptSettingsBox
from platterpus.ui.dialogs.tick_box_columns import ColumnFlowLayout
from platterpus.ui.plain_text import plain_tooltip
from platterpus.uiscript import blocks, chosen_test, prebuilt, script_files
from platterpus.uiscript.chosen_test import ChosenTest
from platterpus.uiscript.run_lengths import ThisMachine
from platterpus.user_settings import SettingWrite

log = logging.getLogger(__name__)

#: The line at the top of the screen, the owner's words.
#: Its last clause says where the file goes (TASKS R294, the owner's route of
#: 2026-12-09); the box at the end of the run gives the address and the
#: too-large route in full (`send_folder.send_folder_lines`).
#: One line, on purpose: at two it was 14 px of the 1,100 px screen's height
#: the Any drive test's row needed (TASKS R137, 2026-12-16; measured at the
#: pinned font, `tests/test_ui_opens_full_size.py`).
INTRO: Final[str] = (
    "Choose a test and press Run: it uses its own folder, restores your settings "
    "and packs one file for a new GitHub issue."
)

#: The one line pointing at the C2 probe (the owner, 2026-11-23: it stays a rig
#: script run by hand, because it reads raw sectors inside the container).
#: Gap G31 (TASKS R303): it used to give a source-checkout path, which an
#: AppImage user does not have. It is a developer's tool, so the line says so and
#: gives the file's address on GitHub, which every user can open.
C2_NOTE: Final[str] = (
    "The C2 probe is a developer's tool, run by hand from a source checkout: "
    # Written out whole, not built from `help_content.REPO_URL`, so the rig-script
    # path sweep (`tests/test_rig_scripts.py`) reads the address it links to; the
    # dialog's test holds it to REPO_URL.
    "https://github.com/rmccann-hub/Platterpus/blob/main/docs/rig-scripts/drivetest.sh"
)

#: The tab indexes.
TAB_PREBUILT: Final[int] = 0
TAB_COMBINATION: Final[int] = 1
TAB_FILE: Final[int] = 2


class RunTestsDialog(CenteredDialog):
    """Choose a test; Run starts a session, Edit script… opens the console."""

    def __init__(
        self,
        parent: QWidget | None,
        *,
        config: Config,
        start: Callable[[ChosenTest], bool],
        edit: Callable[[ChosenTest], None],
        estimate: Callable[[ChosenTest], str] | None = None,
        read_rate: ReadRate | None = None,
        machine: ThisMachine | None = None,
        save_setting: Callable[[str, object], SettingWrite] | None = None,
        scripts_dir: Path = script_files.USER_SCRIPTS_DIR,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Run tests")
        self.resize(760, 760)
        self._start: Callable[[ChosenTest], bool] = start
        self._edit: Callable[[ChosenTest], None] = edit
        self._estimate: Callable[[ChosenTest], str] | None = estimate
        # The drive's reading speed, for each test's worked-out length in the
        # list (TASKS R263); None: the test rig's, and the list says so.
        self._read_rate: ReadRate | None = read_rate
        #: What else the window's estimate knows, so a row agrees with it (R413).
        self._machine: ThisMachine | None = machine
        self._scripts_dir: Path = scripts_dir
        self._chosen_file: Path | None = None

        outer = QVBoxLayout(self)
        # THE BODY SCROLLS, THE BUTTONS DO NOT. Everything above Run sits in one
        # `FitScrollArea`, invisible while the screen has room (it asks for its
        # content's whole height) and scrolling on a small one (a Steam Deck at
        # 150% text), so Run and Close stay reachable. It is the ONLY scroll
        # surface: the test list shows every row and the Combination tab's boxes
        # flow into columns (R256), because an inner surface with nothing left
        # to scroll swallows the wheel (`fit_scroll_area`'s docstring).
        body = QWidget(self)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        intro = QLabel(INTRO, body)
        intro.setWordWrap(True)
        intro.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(intro)

        self._tabs: CurrentPageTabWidget = CurrentPageTabWidget(body)
        self._tabs.addTab(self._build_prebuilt_tab(), "&Pre-built and yours")
        self._tabs.addTab(self._build_combination_tab(), "Com&bination")
        self._tabs.addTab(self._build_file_tab(), "Script &file")
        self._tabs.currentChanged.connect(lambda _index: self._refresh())
        # Refit once more with the new tab's summary in the box (`refit_window`).
        self._tabs.currentChanged.connect(self._tabs.refit_window)
        layout.addWidget(self._tabs)

        what = QGroupBox("What will run", self)
        what_layout = QVBoxLayout(what)
        self._summary: QLabel = QLabel("", what)
        self._summary.setWordWrap(True)
        self._summary.setTextFormat(Qt.TextFormat.PlainText)
        self._summary.setAccessibleName("What will run")
        self._summary.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        what_layout.addWidget(self._summary, alignment=Qt.AlignmentFlag.AlignTop)
        # THE DESCRIPTION TAKES THE SPARE HEIGHT, NOT THE PAGE (TASKS R284). The
        # window keeps the height its tallest visited page needed (the fit never
        # shrinks a window), and the tabs used to take what a shorter page left:
        # 572 px of nothing under Script file's three rows. With the stretch here
        # the tabs stop at the page in view and What will run grows instead.
        layout.addWidget(what, stretch=1)

        #: Run this at start-up: the two start-up settings, in their home.
        self._startup: ScriptSettingsBox = ScriptSettingsBox(
            self,
            script_path=config.test_script_path,
            autorun=config.test_script_autorun,
            save_setting=save_setting,
            chosen_path=self.startup_path_for_choice,
        )
        #: The controls the home table names (`ui/setting_homes.py`).
        self._startup_script_edit: QLineEdit = self._startup.startup_script_edit
        self._autorun_check: QCheckBox = self._startup.autorun_check
        layout.addWidget(self._startup)
        self._scroll: FitScrollArea = FitScrollArea(self)
        self._scroll.setAccessibleName("Choose a test")
        self._scroll.setWidget(body)
        outer.addWidget(self._scroll, stretch=1)
        # Outside the part that scrolls, so it is in view at any window height
        # when Run is pressed (`show_version_note`). Takes no room until then.
        self._version_label: QLabel = QLabel("", self)
        self._version_label.setWordWrap(True)
        self._version_label.setTextFormat(Qt.TextFormat.PlainText)
        self._version_label.hide()
        outer.addWidget(self._version_label)

        buttons = QHBoxLayout()
        self._run_button: QPushButton = QPushButton("&Run", self)
        self._run_button.setDefault(True)
        self._run_button.setMinimumHeight(COMMIT_HEIGHT_PX)
        self._run_button.setAccessibleName("Run the chosen test")
        self._run_button.clicked.connect(self._on_run)
        buttons.addWidget(self._run_button)
        self._edit_button: QPushButton = QPushButton("&Edit script…", self)
        self._edit_button.setToolTip(
            "Open the chosen test's script in the test-script console, to read it "
            "or change it before running it from there."
        )
        self._edit_button.clicked.connect(self._on_edit)
        buttons.addWidget(self._edit_button)
        buttons.addStretch(1)
        # Qt's standard Close: the desktop's style labels and places it, and Esc
        # reaches it, as in every other window (tests/test_screen_consistency.py).
        closing = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        closing.rejected.connect(self.reject)
        buttons.addWidget(closing)
        outer.addLayout(buttons)

        if self._prebuilt_list.count():
            self._prebuilt_list.setCurrentRow(0)
        self._refresh()

    # --- The three tabs -------------------------------------------------------

    def _build_prebuilt_tab(self) -> QWidget:
        page = QWidget(self)
        box = QVBoxLayout(page)
        # Rows wrap to the list's width and the list is as tall as its rows
        # (TASKS R284: the two longest rows were cut off behind a sideways scroll).
        self._prebuilt_list: RowsWrappedList = RowsWrappedList(page)
        self._prebuilt_list.setAccessibleName("Pre-built tests and your scripts")
        for test in prebuilt.PREBUILT:
            item = QListWidgetItem(
                f"{test.title} — {test.duration_at(self._read_rate, self._machine)}"
            )
            item.setData(Qt.ItemDataRole.UserRole, ("prebuilt", test.name))
            item.setToolTip(plain_tooltip(test.about))
            self._prebuilt_list.addItem(item)
        #: The owner's scripts, as found when the screen opened.
        self._user_scripts: tuple[Path, ...] = script_files.user_scripts(
            self._scripts_dir
        )
        for path in self._user_scripts:
            item = QListWidgetItem(f"{path.name} (yours)")
            item.setData(Qt.ItemDataRole.UserRole, ("yours", str(path)))
            item.setToolTip(plain_tooltip(str(path)))
            self._prebuilt_list.addItem(item)
        self._prebuilt_list.currentRowChanged.connect(lambda _row: self._refresh())
        # Every row shown, whole, with no scroll bar of its own in either
        # direction (see the body's comment): `RowsWrappedList` wraps each row at
        # the list's width and asks for the height of all of them.
        box.addWidget(self._prebuilt_list)
        # Where your own scripts come from is said on the Script file tab, not
        # here: the screen opens at the height of its tallest page, which is
        # this one, and at a 1,100 px screen's cap that sentence's two lines
        # were the room the one-disc Full acceptance run's row needed (R324).
        # Keeps the list at the top of a page taller than its rows.
        box.addStretch(1)
        return page

    def _build_combination_tab(self) -> QWidget:
        page = QWidget(self)
        outer = QVBoxLayout(page)
        note = QLabel(
            "Tick the tests to run. They run in a fixed order, and the setup they "
            "need is added once and named below: ripper (the installed ripper "
            "answers), offset (the drive's read offset is set), disc (the disc "
            "is read and identified).",
            page,
        )
        note.setWordWrap(True)
        note.setTextFormat(Qt.TextFormat.PlainText)
        outer.addWidget(note)
        #: Each combinable block's tick-box, by block name.
        self._block_checks: dict[str, QCheckBox] = {}
        # As many columns as the width holds, filled down each column in the
        # order Tab visits them (TASKS R256; the why is `tick_box_columns.py`).
        self._block_columns: ColumnFlowLayout = ColumnFlowLayout()
        for block in blocks.combinable_blocks():
            text = f"{block.title} {block.needs_text()}".strip()
            check = QCheckBox(text, page)
            check.toggled.connect(lambda _on: self._refresh())
            self._block_columns.addWidget(check)
            self._block_checks[block.name] = check
        outer.addLayout(self._block_columns)
        outer.addStretch(1)
        c2 = QLabel(C2_NOTE, page)
        c2.setWordWrap(True)
        c2.setTextFormat(Qt.TextFormat.PlainText)
        # Selectable, so the address can be copied into a browser.
        c2.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        outer.addWidget(c2)
        return page

    def _build_file_tab(self) -> QWidget:
        page = QWidget(self)
        box = QVBoxLayout(page)
        row = QHBoxLayout()
        label = QLabel("Script file:", page)
        row.addWidget(label)
        self._file_edit: QLineEdit = QLineEdit(page)
        self._file_edit.setReadOnly(True)
        self._file_edit.setPlaceholderText("(none chosen)")
        self._file_edit.setAccessibleName("Script file")
        label.setBuddy(self._file_edit)
        row.addWidget(self._file_edit, stretch=1)
        choose = QPushButton("C&hoose a file…", page)
        choose.clicked.connect(self._on_choose_file)
        row.addWidget(choose)
        box.addLayout(row)
        explain = QLabel(
            "Any file name. It is checked before Run is enabled: plain UTF-8 text, "
            f"at most {script_files.MAX_SCRIPT_BYTES // 1024} KB, and every line a "
            "step the script language knows. Your own scripts are also read from "
            f"{self._scripts_dir} when this screen opens, and listed on the first "
            "tab, each marked (yours).",
            page,
        )
        explain.setWordWrap(True)
        explain.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(explain)
        #: The check's verdict, with its mark (status is never colour alone).
        self._file_status: QLabel = QLabel("", page)
        self._file_status.setWordWrap(True)
        self._file_status.setTextFormat(Qt.TextFormat.PlainText)
        self._file_status.setAccessibleName("Script file check")
        box.addWidget(self._file_status)
        box.addStretch(1)
        return page

    # --- The choice -----------------------------------------------------------

    def current_choice(self) -> ChosenTest:
        """The test the screen would run now, on whichever tab is showing."""
        tab = self._tabs.currentIndex()
        if tab == TAB_COMBINATION:
            ticked = [n for n, c in self._block_checks.items() if c.isChecked()]
            return chosen_test.from_combination(ticked)
        if tab == TAB_FILE:
            if self._chosen_file is None:
                return ChosenTest(
                    "", "A script file", "full", "", None, problem="Choose a file."
                )
            return chosen_test.from_file(
                script_files.check_script_file(self._chosen_file)
            )
        item = self._prebuilt_list.currentItem()
        data = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if isinstance(data, tuple) and data[0] == "prebuilt":
            return chosen_test.from_prebuilt(prebuilt.PREBUILT_BY_NAME[data[1]])
        if isinstance(data, tuple) and data[0] == "yours":
            check = script_files.check_script_file(Path(data[1]))
            return chosen_test.from_file(check, yours=True)
        return ChosenTest("", "Nothing", "full", "", None, problem="Choose a test.")

    def select_prebuilt(self, name: str) -> bool:
        """Show the Pre-built tab with test ``name`` selected (also a test seam)."""
        for row in range(self._prebuilt_list.count()):
            item = self._prebuilt_list.item(row)
            data = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(data, tuple) and data[1] == name:
                self._tabs.setCurrentIndex(TAB_PREBUILT)
                self._prebuilt_list.setCurrentRow(row)
                return True
        return False

    def choose_file(self, path: Path) -> None:
        """Show the Script file tab with ``path`` chosen (the picker's result)."""
        self._chosen_file = path
        self._file_edit.setText(str(path))
        self._tabs.setCurrentIndex(TAB_FILE)
        self._refresh()

    def show_version_note(self, note: str) -> None:
        """Say ``note`` (a newer Platterpus is out) above Run; ``""`` says nothing."""
        self._version_label.setText(note)
        self._version_label.setVisible(bool(note))

    def summary_text(self) -> str:
        return self._summary.text()

    def _refresh(self) -> None:
        """Re-describe the choice, and enable Run and Edit only for a runnable one."""
        choice = self.current_choice()
        estimate = ""
        if choice.runnable and self._estimate is not None:
            estimate = self._estimate(choice)
        self._summary.setText(chosen_test.summary(choice, estimate))
        if self._chosen_file is not None and self._tabs.currentIndex() == TAB_FILE:
            self._file_status.setText(
                "✓ Checked: plain UTF-8 text, and every line a valid step."
                if choice.runnable
                else "⚠ Run stays off until this is fixed:\n" + choice.problem
            )
        self._run_button.setEnabled(choice.runnable)
        self._edit_button.setEnabled(bool(choice.text.strip()))
        self._startup.use_button.setEnabled(choice.runnable)

    # --- Buttons --------------------------------------------------------------

    def _on_choose_file(self) -> None:
        start = str(self._chosen_file or Path.home())
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Choose a test script", start, "All files (*)"
        )
        if chosen:
            self.choose_file(Path(chosen))

    def _on_run(self) -> bool:
        """Start the chosen test's session; close when it started."""
        choice = self.current_choice()
        if not choice.runnable:
            return False
        log.info("run tests: starting %s (%s)", choice.name, choice.title)
        if self._start(choice):
            self.accept()
            return True
        return False

    def _on_edit(self) -> None:
        choice = self.current_choice()
        if choice.text.strip():
            self._edit(choice)
            self.accept()

    def startup_path_for_choice(self) -> tuple[str, str]:
        """``(path, note)`` to save as the start-up script, or ``("", why not)``.

        A test that is a file is that file. A test made of blocks is written to
        the scripts folder first, under its name, so the start-up run has a file
        to read; the note says where, and that the screen lists it as yours.
        """
        choice = self.current_choice()
        if not choice.runnable:
            return "", choice.problem or "the chosen test cannot run"
        note = ""
        if choice.size != "full":
            note = "At start-up the whole script runs, at Full size."
        if choice.path is not None:
            return str(choice.path), note
        target = self._scripts_dir / f"{choice.name}.txt"
        try:
            self._scripts_dir.mkdir(parents=True, exist_ok=True)
            target.write_text(choice.text, encoding="utf-8")
        except OSError as exc:
            log.warning("run tests: could not write %s: %s", target, exc)
            return "", f"could not write {target}: {exc}"
        return str(target), (note + f" Written to {target}; it is listed as yours.")

    def refresh_settings(self, config: Config) -> None:
        """Show ``config``'s start-up settings; the window calls it on a change."""
        self._startup.refresh_settings(config)
