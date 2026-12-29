"""Every status-bar note shows its whole text, at the owner's window width (R386).

The owner's screenshot of 0.7.138: in a window about 996 px wide the drive review
note shared the status bar's one row with the dependency sentence, wrapped into a
column about 150 px wide, and had its first and last lines cut off by the bar's
height. Every note was built the same way (``bar.addWidget(note, 1)``), so these
tests hold all of them, together, through the one way in that replaced it:
`ui/status_notes.add_to_status_area`.
"""

from __future__ import annotations

import re
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtCore import QLocale
from PySide6.QtWidgets import QApplication, QLabel, QStatusBar, QWidget
from test_ui_main_window import _make_window

from platterpus.ui import local_time
from platterpus.ui.main_window_cache_check import _new_cache_check_note
from platterpus.ui.main_window_deps import _new_dependency_status_label
from platterpus.ui.main_window_drive_review import _new_drive_review_note
from platterpus.ui.main_window_rip_on_insert import _new_rip_on_insert_note
from platterpus.ui.main_window_update import _new_rebuild_note
from platterpus.ui.status_notes import StatusNoteArea

_SRC = Path(__file__).resolve().parents[1] / "src" / "platterpus"

#: The owner's two lines, word for word, and a sentence of each other note.
_DEPENDENCY = (
    "18:41:04 · Dependency check finished: ✓ All required tools present. "
    "Optional not installed: MusicBrainz Picard (Flatpak)."
)
_REVIEW = (
    "✓ Drive review done (2 the same or new, 1 changed). It is saved with the "
    "drive's profile and in the log; Set up drive shows each part."
)
_CACHE = (
    "ⓘ This drive's audio-cache check has not run yet, so this rip's log says "
    "the cache was not measured. Set up drive measures it once, in a few minutes."
)
_COUNTDOWN = "ⓘ Rip on insert: starting the rip of A Long Album Title in 10 s"
_REBUILD = (
    "ⓘ This cyanrip was built without the release option the approved build "
    "asks for. Rebuild cyanrip to build it the way it was approved."
)


def test_the_tool_checks_clock_is_in_the_persons_own_form(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R514: ``2:05:09 PM · …`` on an American system, with the seconds kept."""
    for system, form in (
        ("en_US", r"1?\d:\d\d:\d\d [AP]M · ⓘ probe sentence"),
        ("de_DE", r"\d\d:\d\d:\d\d · ⓘ probe sentence"),
    ):
        monkeypatch.setattr(local_time, "_system", lambda name=system: QLocale(name))
        window._show_dependency_status("ⓘ probe sentence")
        assert re.fullmatch(form, window._dep_status_label.text()), system


def _settle(qapp: QApplication, rounds: int = 30) -> None:
    for _ in range(rounds):
        qapp.processEvents()
        time.sleep(0.005)


@pytest.fixture()
def window(qapp: QApplication) -> Generator[Any]:
    made = _make_window(qapp)
    yield made
    made.hide()
    stop_window_threads(made)
    made.deleteLater()


def _every_note(window: Any) -> list[QLabel]:
    """Build every status-bar item the app has, each with a sentence, shown."""
    bar: QStatusBar = window.statusBar()
    labels = [
        _new_dependency_status_label(bar),
        _new_drive_review_note(bar, window),
        _new_cache_check_note(bar),
        _new_rip_on_insert_note(bar, lambda: None),
    ]
    rebuild = _new_rebuild_note(bar, _REBUILD, None)
    for label, text in zip(
        labels, (_DEPENDENCY, _REVIEW, _CACHE, _COUNTDOWN), strict=True
    ):
        label.setText(text)
        parent = label.parentWidget()
        if parent is not None and not isinstance(parent, StatusNoteArea):
            parent.setVisible(True)
    rebuild.setVisible(True)
    labels.extend(rebuild.findChildren(QLabel))
    return labels


def _clipping(window: Any, labels: list[QLabel]) -> list[str]:
    """Each label short of its text's height, or drawn outside the status bar."""
    bar = window.statusBar()
    bad: list[str] = []
    for label in labels:
        assert label.isVisible(), f"not shown: {label.text()[:40]!r}"
        need = (
            label.heightForWidth(label.width())
            if label.wordWrap()
            else label.sizeHint().height()
        )
        top = label.mapTo(bar, label.rect().topLeft()).y()
        if label.height() < need or top < 0 or top + need > bar.height():
            bad.append(
                f"{label.text()[:40]!r}: {label.width()}x{label.height()}, needs "
                f"{need}, top {top} in a bar {bar.height()} px tall"
            )
    return bad


def _row_in(area: QWidget, label: QLabel) -> QWidget:
    """The area's row that holds ``label``: its ancestor directly under the area."""
    child: QWidget = label
    parent = child.parentWidget()
    while parent is not None and parent is not area:
        child = parent
        parent = child.parentWidget()
    assert parent is area, f"not in the note area: {label.text()[:40]!r}"
    return child


@pytest.mark.parametrize("width", [996, 760, 600])
def test_every_note_shows_its_whole_text_together(
    window: Any, qapp: QApplication, width: int
) -> None:
    """REGRESSION (R386): all of them at once, at the owner's width and two
    narrower ones; every line of every note inside the bar."""
    window.resize(width, 700)
    window.show()
    labels = _every_note(window)
    _settle(qapp)
    assert window.width() <= width + 1, "the premise: the window is that narrow"
    assert len(labels) == 5, "a note's builder changed: this sweep must see it"
    assert not _clipping(window, labels), _clipping(window, labels)
    # Rows, not a column (the owner's screenshot, where five notes split one row's
    # width): each note is a row of its own, as wide as the area, and no two rows
    # overlap. Asserted as that structure, not as a share of the window: the label
    # also shares its row with its own buttons, whose width follows the font, so
    # "half the window" failed by 2 px in CI's font at 600 px (Python 3.13) with
    # the rows exactly as built.
    area = window.statusBar().findChild(StatusNoteArea, "statusNoteArea")
    assert area is not None, "the bar has no note area"
    rows = [_row_in(area, label) for label in labels]
    assert len({id(row) for row in rows}) == len(rows), "two notes share a row"
    for label, row in zip(labels, rows, strict=True):
        assert row.width() >= area.contentsRect().width() - 1, (
            label.text()[:40],
            row.width(),
            area.width(),
        )
    spans = sorted((row.y(), row.y() + row.height()) for row in rows)
    for (_, above_bottom), (below_top, _) in zip(spans, spans[1:], strict=False):
        assert below_top >= above_bottom, f"rows overlap: {spans}"


def test_the_bar_follows_the_window_when_it_narrows_and_widens(
    window: Any, qapp: QApplication
) -> None:
    """A resize re-wraps the notes: the bar grows for the extra lines, and
    gives the height back when the window widens again."""
    window.resize(996, 700)
    window.show()
    labels = _every_note(window)
    _settle(qapp)
    wide = window.statusBar().height()
    window.resize(560, 700)
    _settle(qapp)
    narrow = window.statusBar().height()
    assert narrow > wide, "the narrower window's notes need more lines"
    assert not _clipping(window, labels), _clipping(window, labels)
    window.resize(996, 700)
    _settle(qapp)
    assert window.statusBar().height() == wide
    assert not _clipping(window, labels)


def test_a_hidden_note_gives_its_rows_back(window: Any, qapp: QApplication) -> None:
    window.resize(996, 700)
    window.show()
    labels = _every_note(window)
    _settle(qapp)
    tall = window.statusBar().height()
    for label in labels[1:]:
        parent = label.parentWidget()
        assert isinstance(parent, QWidget)
        parent.setVisible(False)  # what each note's Dismiss does
    _settle(qapp)
    assert window.statusBar().height() < tall


_STATUS_BAR_ADD = re.compile(
    r"(?:\bbar|statusBar\(\))\s*\.\s*(?:addWidget|addPermanentWidget|insertWidget"
    r"|insertPermanentWidget)\s*\("
)


def test_nothing_shares_the_status_bar_row_again() -> None:
    """The one way into the status bar is `add_to_status_area`; a widget added
    to the bar directly would share a row with the area and split its width,
    which is how the note became a column."""
    examined = 0
    offenders: list[str] = []
    for path in sorted(_SRC.rglob("*.py")):
        if path.name == "status_notes.py":
            continue
        examined += 1
        for number, line in enumerate(path.read_text().splitlines(), start=1):
            if _STATUS_BAR_ADD.search(line):
                offenders.append(f"{path.relative_to(_SRC)}:{number}: {line.strip()}")
    assert examined > 300, "the sweep found too few modules to mean anything"
    assert not offenders, offenders
    # The pattern finds what it is for (non-triviality): the old line.
    assert _STATUS_BAR_ADD.search("    bar.addWidget(note, 1)")
