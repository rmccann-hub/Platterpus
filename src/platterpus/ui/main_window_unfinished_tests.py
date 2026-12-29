# SPDX-License-Identifier: GPL-3.0-only
"""UnfinishedTestsMixin: a test that was cut short gets its file to send at the next start.

The engine is `unfinished_tests`; this is the window's half (TASKS R510). `app.main`
calls :meth:`UnfinishedTestsMixin.pack_unfinished_tests` once the window is up, not on a
launch that runs a script by itself. Looking and packing are on a thread of their own,
because a test's logs can be many megabytes. When something was packed, a note in the
status area says so, with a button that opens the folder. No box: nobody asked for
anything, and the file is there whenever they want it.
"""

from __future__ import annotations

import json
import logging
import threading
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QStatusBar, QWidget

from platterpus.ui import local_time, status_notes
from platterpus.ui.main_window_shared import MainWindowShared

if TYPE_CHECKING:
    from platterpus.unfinished_tests import Unfinished

log = logging.getLogger(__name__)


class UnfinishedTestsMixin(MainWindowShared):
    """Packs what a crash or a closed window left, and says so."""

    def pack_unfinished_tests(self) -> threading.Thread:
        """Look for tests that were cut short, and pack each one. Never raises."""
        music = (self._config.output_dir, self._config.library_dir)

        def work() -> None:
            packed = _pack_all(music)
            if not packed:
                return
            try:
                self.unfinished_tests_packed.emit(packed)
            except RuntimeError:  # the window has closed meanwhile
                pass

        thread = threading.Thread(target=work, daemon=True, name="unfinished-tests")
        thread.start()
        return thread

    def _on_unfinished_tests_packed(self, packed: tuple[Unfinished, ...]) -> None:
        note = _new_note(
            self.statusBar(), packed_text(packed), self._on_open_send_folder
        )
        note.setVisible(True)


#: How long the packing waits for the start-up check of the tools, whose versions go
#: into the file. Without it the file says that they were not checked.
_TOOLS_WAIT_S: Final[float] = 60.0


def packed_text(packed: tuple[Unfinished, ...]) -> str:
    """What the note says. The days are parted by semicolons: an American date holds
    a comma of its own."""
    days = [_day_of(run) for run in packed]
    if len(packed) == 1:
        return (
            f"ⓘ The test of {days[0]} stopped before its file to send was made. That "
            "file is there now."
        )
    return (
        f"ⓘ {len(packed)} tests ({'; '.join(days)}) stopped before their files to send "
        "were made. Those files are there now, one for each."
    )


def _day_of(run: Unfinished) -> str:
    """The day the test began. A note that does not say holds 0, which is 1970."""
    began = run.note.started
    return (local_time.day(began) if began > 0 else "") or "an unknown date"


def _pack_all(music: tuple[str, str]) -> tuple[Unfinished, ...]:
    """The packing itself, on its own thread; the runs that now have a file."""
    from platterpus import log_copies, paths, unfinished_tests
    from platterpus.uiscript.scripted_rip_dirs import run_album_roots

    try:
        runs = unfinished_tests.find(paths.OUTPUT_DIR)
        if not runs:
            return ()
        texts = _records()
        packed = tuple(
            run
            for run in runs
            if not unfinished_tests.pack(
                run,
                output=paths.OUTPUT_DIR,
                texts=texts,
                music_folders=run_album_roots(*music),
            ).error
        )
        log_copies.refresh()
    except Exception:  # noqa: BLE001 — a start of the app must not fail on it
        log.exception("could not look for tests that were cut short")
        return ()
    return packed


def _records() -> dict[str, str]:
    """The records only a running app can make. They describe this start, which is
    also the one that found how the last run ended (`crash_trace`)."""
    from platterpus import build_info
    from platterpus.deps import manager
    from platterpus.ui.dialogs.diagnostics_dialog import build_diagnostics_text

    components = build_info.component_inventory(manager.report_within(_TOOLS_WAIT_S))
    return {
        "DIAGNOSTICS.txt": build_diagnostics_text(),
        "COMPONENTS.json": json.dumps(components, indent=2),
    }


def _new_note(bar: QStatusBar, text: str, open_folder: object) -> QWidget:
    """The status-area note: the sentence, *Open the folder*, and *Dismiss*.

    PlainText; the ``ⓘ`` carries its meaning without colour.
    """
    note = QWidget(bar)
    row = QHBoxLayout(note)
    row.setContentsMargins(0, 0, 0, 0)
    label = QLabel(text, note)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setAccessibleName("Unfinished test note")
    row.addWidget(label, 1)
    button = QPushButton("&Open the folder", note)
    if callable(open_folder):
        button.clicked.connect(lambda: open_folder())
    row.addWidget(button)
    dismiss = QPushButton("Dismiss", note)
    dismiss.setAccessibleName("Dismiss the unfinished test note")
    dismiss.clicked.connect(lambda: note.setVisible(False))
    row.addWidget(dismiss)
    status_notes.add_to_status_area(bar, note)
    return note
