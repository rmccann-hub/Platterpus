# SPDX-License-Identifier: GPL-3.0-only
"""Settings' *Also make* row: one tick-box per format, read and written as one value.

**Why a widget of its own** (TASKS R216). Every setting has exactly one control
(``ui/setting_homes.py``), and the Settings dialog reads, resets and watches each
control through one small set of calls. A list of formats is one setting shown
as several tick-boxes, so this widget gathers them and answers like any single
control: :meth:`FormatTicks.value` is the stored text (``"opus,alac"``),
:meth:`FormatTicks.set_value` puts one back, and :attr:`FormatTicks.changed`
fires when any box is ticked or cleared.

**The Output format's own box.** The format already chosen in *Output format*
is made by that step, so its box here is greyed out with a tooltip saying why
(:meth:`FormatTicks.set_primary`). It keeps whatever tick it had, so switching
the Output format back and forth never loses a choice; a tick on it is
harmless, because a format is never made twice (``extra_formats.formats_to_make``).

No keyboard mnemonics (no single-character shortcuts, CLAUDE.md accessibility
rule 2) and no sizes of our own: the boxes take the style's size.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QGridLayout, QWidget

from platterpus.extra_formats import (
    FORMAT_NAMES,
    FORMAT_ORDER,
    join_format_list,
    split_format_list,
)
from platterpus.ui.plain_text import plain_tooltip

#: Boxes per row: four keeps the row inside a narrow Settings window.
_COLUMNS: int = 4


class FormatTicks(QWidget):
    """The *Also make* tick-boxes, read and written as one setting."""

    #: Any box was ticked or cleared (by the user or by :meth:`set_value`).
    changed = Signal()

    def __init__(self, value: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        #: One box per derived format, in the order Settings lists formats.
        self.checks: dict[str, QCheckBox] = {}
        for index, fmt in enumerate(FORMAT_ORDER):
            box = QCheckBox(FORMAT_NAMES[fmt], self)
            # A screen reader says which setting the box belongs to, not just
            # "MP3", which could be the Output format box's choice.
            box.setAccessibleName(f"Also make {FORMAT_NAMES[fmt]}")
            box.toggled.connect(self.changed)
            layout.addWidget(box, index // _COLUMNS, index % _COLUMNS)
            self.checks[fmt] = box
        self.setAccessibleName("Also make")
        self.set_value(value)

    def value(self) -> str:
        """The stored text: the ticked formats, comma-separated, in list order."""
        return join_format_list(
            [f for f, box in self.checks.items() if box.isChecked()]
        )

    def set_value(self, value: str) -> None:
        """Tick exactly the formats ``value`` names; an unknown name ticks nothing."""
        wanted = set(split_format_list(value))
        for fmt, box in self.checks.items():
            box.setChecked(fmt in wanted)

    def ticked(self) -> list[str]:
        """The ticked formats that will be made, in order: the Output format's own
        box left out, because that format is made by its own step."""
        return [
            fmt
            for fmt, box in self.checks.items()
            if box.isChecked() and box.isEnabled()
        ]

    def set_primary(self, primary: str) -> None:
        """Grey out the box of the format the Output format already makes."""
        for fmt, box in self.checks.items():
            is_primary = fmt == primary
            box.setEnabled(not is_primary)
            box.setToolTip(
                plain_tooltip(
                    f"{FORMAT_NAMES[fmt]} is the Output format, so it is already made."
                    if is_primary
                    else ""
                )
            )
