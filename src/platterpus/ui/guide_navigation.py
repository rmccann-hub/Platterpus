"""Finding your way round the User Guide: its contents list and its find box.

**Why this exists** (TASKS R291, gap G18, the gap audit of 2026-12-05). The Guide
is one Markdown page of about 750 lines, and it had no contents and no search:
finding one answer meant scrolling the whole page. This module gives it both, in
the two halves Qt needs:

* **The contents list** is Markdown put in front of the first ``##`` heading
  (:func:`with_contents`): one in-page link per ``##`` heading, ``#section-1``,
  ``#section-2`` and so on. Qt's Markdown reader gives a heading no anchor of its
  own (measured on PySide6 6.11.3, the pinned minor: a heading's fragments carry
  no anchor names), so :func:`add_heading_anchors` names each level-2 heading
  block after the text is loaded. A link and its heading are paired by their
  ORDER, not by a slug of their words: the heading's words reach the document
  with their Markdown stripped (backticks, asterisks), and a slug computed on
  each side would disagree about exactly the headings with code in them.
  ``tests/test_ui_help_dialogs.py`` holds the two counts and texts equal.
* **The find box** (:class:`GuideFindBar`) searches the text as shown: Enter or
  *Next* finds the next match, Shift+Enter or *Previous* the one before, and a
  search that reaches the end starts again from the other end and says so. A
  miss is said in words with its ``⚠``, never by colour alone.

Clicking a contents link needs no code here: ``QTextBrowser`` follows a link to
``#name`` by scrolling to the anchor of that name (measured: with external links
on, a fragment-only link is still handled in the page, not sent to a browser).
"""

from __future__ import annotations

import logging
import re
from typing import Final

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import (
    QKeyEvent,
    QKeySequence,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextBrowser,
    QWidget,
)

log = logging.getLogger(__name__)

#: The contents list's caption. Bold text, not a heading: a ``##`` here would be
#: the first level-2 heading and push every link one section out of step.
CONTENTS_CAPTION: Final[str] = "**Contents**"

#: Each heading's anchor is this and its 1-based position: ``section-3``.
ANCHOR_PREFIX: Final[str] = "section-"

#: What the find box says when the words are not in the Guide, and when a search
#: went round the end and started again. Marked, never colour alone (WCAG 1.4.1).
NOT_FOUND: Final[str] = "⚠ Not in the guide: “{text}”"
WRAPPED: Final[str] = "ⓘ Reached the end, so searched again from the other end."

# A fenced code block's opening or closing line (``` or ~~~): a "## " line inside
# one is code, not a heading, and must not get a contents entry.
_FENCE: Final[re.Pattern[str]] = re.compile(r"^(```|~~~)")


def guide_headings(markdown: str) -> list[str]:
    """The Guide's ``##`` headings, as written, in order. Pure; never raises.

    Only a line that starts with exactly ``## `` counts (``###`` is a
    sub-heading, and a contents list of every sub-heading would be a second
    Guide). Lines inside a fenced code block are skipped.
    """
    headings: list[str] = []
    in_fence = False
    for line in markdown.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence and line.startswith("## "):
            headings.append(line[3:].strip())
    return headings


def anchor_name(position: int) -> str:
    """The anchor of the ``position``-th ``##`` heading, counting from 1."""
    return f"{ANCHOR_PREFIX}{position}"


def _link_text(heading: str) -> str:
    """``heading`` safe inside a Markdown link's square brackets."""
    return heading.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def with_contents(markdown: str) -> str:
    """``markdown`` with a contents list put in front of its first ``##`` heading.

    One line per heading, each an in-page link to :func:`anchor_name` of its
    position. A Guide with no ``##`` heading comes back unchanged. Pure.
    """
    headings = guide_headings(markdown)
    if not headings:
        return markdown
    lines = [
        f"- [{_link_text(text)}](#{anchor_name(position)})"
        for position, text in enumerate(headings, start=1)
    ]
    contents = f"{CONTENTS_CAPTION}\n\n" + "\n".join(lines) + "\n\n"
    first = markdown.find(f"\n## {headings[0]}")
    if first < 0:  # the first line of the text is itself the heading
        return contents + markdown
    return markdown[: first + 1] + contents + markdown[first + 1 :]


def add_heading_anchors(document: QTextDocument) -> list[str]:
    """Name every level-2 heading block ``section-N``, in order; return their texts.

    Run after the Markdown is loaded, because Qt's reader gives a heading no
    anchor of its own. The returned texts are the headings as the document shows
    them, so a caller (and a test) can check they pair with the contents list.
    """
    texts: list[str] = []
    block = document.begin()
    while block.isValid():
        if block.blockFormat().headingLevel() == 2:
            texts.append(block.text())
            cursor = QTextCursor(block)
            cursor.movePosition(
                QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor
            )
            anchor = QTextCharFormat()
            anchor.setAnchor(True)
            anchor.setAnchorNames([anchor_name(len(texts))])
            cursor.mergeCharFormat(anchor)
        block = block.next()
    return texts


def anchor_the_contents(browser: QTextBrowser, markdown: str) -> bool:
    """Anchor ``browser``'s headings for the contents list in ``markdown``.

    True when the headings shown and the headings listed pair one for one. When
    they do not, every link after the first stray heading would land a section
    out, so it is logged as a warning rather than left to be found by a reader.
    """
    shown = add_heading_anchors(browser.document())
    listed = guide_headings(markdown)
    if len(shown) != len(listed):
        log.warning(
            "the guide shows %d section headings but its contents list has %d; "
            "the contents links may land on the wrong section",
            len(shown),
            len(listed),
        )
        return False
    return True


def find_key() -> QKeySequence:
    """The platform's Find key, or Ctrl+F where the platform theme binds none.

    The window's own helper, so the check made of every menu shortcut (a theme
    can leave a standard key unbound) is made of this one too. Imported at the
    call, because the window module imports the Help dialogs.
    """
    from platterpus.ui.main_window import standard_shortcut

    return standard_shortcut(QKeySequence.StandardKey.Find, "Ctrl+F")


class GuideFindBar(QWidget):
    """A find box for a ``QTextBrowser``: type, then Enter for the next match.

    Shift+Enter finds the previous one. Ctrl+F, wired by the dialog, puts the
    cursor here. The status line beside it says when nothing matched, and when a
    search went round the end of the Guide and started again from the other end.
    """

    def __init__(self, browser: QTextBrowser, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._browser: QTextBrowser = browser
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self._field: QLineEdit = QLineEdit(self)
        self._field.setPlaceholderText("Find in the guide (Ctrl+F)")
        self._field.setAccessibleName("Find in the guide")
        self._field.setClearButtonEnabled(True)
        self._field.returnPressed.connect(self.find_next)
        # Shift+Enter is not a signal of QLineEdit's, so it is read off the key
        # event (`eventFilter`); plain Enter is `returnPressed` above.
        self._field.installEventFilter(self)
        self._next: QPushButton = QPushButton("Find &next", self)
        self._next.clicked.connect(self.find_next)
        self._previous: QPushButton = QPushButton("Find pre&vious", self)
        self._previous.clicked.connect(self.find_previous)
        self._status: QLabel = QLabel("", self)
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setAccessibleName("Find result")
        row.addWidget(self._field, stretch=2)
        row.addWidget(self._next)
        row.addWidget(self._previous)
        row.addWidget(self._status, stretch=1)

    def focus_field(self) -> None:
        """Put the cursor in the find box with its text selected (Ctrl+F)."""
        self._field.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self._field.selectAll()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 — Qt override
        """Shift+Enter in the box finds the previous match."""
        if (
            watched is self._field
            and event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.find_previous()
            return True
        return super().eventFilter(watched, event)

    def find_next(self) -> bool:
        """Select the next match after the cursor; True when one was found."""
        return self._find(backward=False)

    def find_previous(self) -> bool:
        """Select the match before the cursor; True when one was found."""
        return self._find(backward=True)

    def status_text(self) -> str:
        """What the status line says now (for a test, and a screen reader)."""
        return self._status.text()

    def _find(self, *, backward: bool) -> bool:
        """Find ``backward`` or forward, going round the end once if need be."""
        text = self._field.text()
        if not text:
            self._status.setText("")
            return False
        flags = (
            QTextDocument.FindFlag.FindBackward
            if backward
            else QTextDocument.FindFlag(0)
        )
        if self._browser.find(text, flags):
            self._status.setText("")
            return True
        # Not between the cursor and the end: start again from the other end,
        # keeping where we were in case there is no match anywhere.
        where = self._browser.textCursor()
        restart = QTextCursor(self._browser.document())
        restart.movePosition(
            QTextCursor.MoveOperation.End
            if backward
            else QTextCursor.MoveOperation.Start
        )
        self._browser.setTextCursor(restart)
        if self._browser.find(text, flags):
            self._status.setText(WRAPPED)
            return True
        self._browser.setTextCursor(where)
        self._status.setText(NOT_FOUND.format(text=text))
        log.debug("guide find: no match for %r", text)
        return False
