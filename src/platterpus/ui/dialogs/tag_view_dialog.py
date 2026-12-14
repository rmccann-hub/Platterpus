"""Every tag: what a rip will write, and, after it, what the file holds (TASKS R351).

The owner, 2026-12-12: *"Right-click: every tag that will be written, and after
the rip, every tag that was."* Opened from the track list's right-click menu (the
tracks highlighted) and the disc panel's (the whole disc). Two sections:

* **Will be written**: worked out from the release as the person edited it, read
  off the rip's own arguments (`tag_preview`). Text the window hands in, ready.
* **In the file**: every tag in each FLAC the last rip of this disc wrote, read
  back with ``metaflac`` through its adapter (Critical rules #1 and #6), so a tag
  the encoder dropped shows by its absence. Reading runs ``metaflac`` once per
  file, so it runs on a daemon thread, never the GUI thread, and lands here
  through a queued signal. Until then the section says it is reading.

**Read-only, copyable, plain text.** The view is a read-only ``QPlainTextEdit``,
which renders no markup at all, and every value read from a file is screened
(`inbound_text.screen_line`): a tag is external text, and a control character in
one is shown as a visible escape rather than acted on (Critical rule #12,
inbound). *Copy all* puts the whole text on the clipboard.

**A window, not a modal dialog**: shown with ``show()``, and deleted on close by
the window that opens it, so it can sit beside the track list while the person
reads both.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from PySide6.QtCore import Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from platterpus.adapters.metaflac import MetaflacError
from platterpus.inbound_text import screen_line
from platterpus.ui.dialogs.centering import CenteredDialog

log = logging.getLogger(__name__)

#: The two sections' headings.
WILL_BE_WRITTEN: Final[str] = "WILL BE WRITTEN (worked out before the rip)"
IN_THE_FILE: Final[str] = "IN THE FILE (read back from the file with metaflac)"
#: While the files are read.
READING: Final[str] = "Reading the files…"
#: When there is no rip of this disc to read.
NO_RIP_YET: Final[str] = (
    "No rip of this disc in this session yet. After a rip, this shows every tag "
    "in each file it wrote, read back from the file itself."
)

#: Reads one file's tags; the adapter's `export_tags` in the app.
ReadTags = Callable[[Path], tuple[tuple[str, str], ...]]


@dataclass(frozen=True)
class FileTags:
    """One file's tags as read, or why they could not be."""

    number: int
    path: Path
    tags: tuple[tuple[str, str], ...] = ()
    error: str = ""


def read_files(files: Mapping[int, Path], read: ReadTags) -> list[FileTags]:
    """Read each file's tags (WORKER THREAD). Never raises.

    A file that cannot be read is a :class:`FileTags` with ``error`` set to the
    dependency's own sentence, shown as it said it.
    """
    results: list[FileTags] = []
    for number, path in sorted(files.items()):
        try:
            results.append(FileTags(number, path, read(path)))
        except MetaflacError as exc:
            results.append(FileTags(number, path, error=str(exc)))
        except Exception as exc:  # noqa: BLE001 — a view must never crash the app
            log.exception("reading the tags of %s failed", path)
            results.append(FileTags(number, path, error=f"{type(exc).__name__}: {exc}"))
    return results


def render_files(results: list[FileTags]) -> str:
    """The files' tags as plain text, every value screened. Pure."""
    lines: list[str] = []
    for result in results:
        lines.append(f"Track {result.number}: {screen_line(result.path.name).text}")
        if result.error:
            lines.append(f"  ⚠ Could not read it: {screen_line(result.error).text}")
        elif not result.tags:
            lines.append("  ⚠ The file holds no tags at all.")
        for name, value in result.tags:
            lines.append(f"  {screen_line(f'{name}={value}').text}")
        lines.append("")
    return "\n".join(lines).rstrip()


class TagViewDialog(CenteredDialog):
    """The tags view: planned tags at once, the files' tags when they are read."""

    #: Emitted from the reading thread; Qt queues it to the GUI thread.
    files_read = Signal(object)  # list[FileTags]

    def __init__(
        self,
        title: str,
        planned: str,
        files: Mapping[int, Path],
        read: ReadTags,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(False)
        self.resize(720, 560)
        self._planned: str = planned
        self._files_text: str = READING if files else NO_RIP_YET
        self._thread: threading.Thread | None = None

        layout = QVBoxLayout(self)
        self._view: QPlainTextEdit = QPlainTextEdit(self)
        self._view.setReadOnly(True)
        self._view.setAccessibleName("Tags")
        self._view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        layout.addWidget(self._view)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        copy = buttons.addButton("&Copy all", QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(self.copy_all)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)
        self.files_read.connect(self._on_files_read)
        self._render()
        if files:
            self._thread = threading.Thread(
                target=self._read_in_background,
                args=(dict(files), read),
                name="tag-view",
                daemon=True,
            )
            self._thread.start()

    def _read_in_background(self, files: dict[int, Path], read: ReadTags) -> None:
        """The reading thread: read every file, then hand the answer back."""
        results = read_files(files, read)
        try:
            self.files_read.emit(results)
        except RuntimeError:  # the window was closed and deleted meanwhile
            pass

    def _on_files_read(self, results: object) -> None:
        if isinstance(results, list):
            self._files_text = render_files(results) or NO_RIP_YET
            self._render()

    def _render(self) -> None:
        self._view.setPlainText(
            f"{WILL_BE_WRITTEN}\n\n{self._planned}\n\n\n"
            f"{IN_THE_FILE}\n\n{self._files_text}\n"
        )

    def text(self) -> str:
        """Everything the view shows, as plain text."""
        return self._view.toPlainText()

    def reading_thread(self) -> threading.Thread | None:
        """The thread reading the files, if one was started (for the harness)."""
        return self._thread

    def copy_all(self) -> None:
        """Put the whole view on the clipboard."""
        QGuiApplication.clipboard().setText(self.text())
