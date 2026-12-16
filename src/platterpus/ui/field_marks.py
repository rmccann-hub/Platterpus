"""How a form field that fails validation is marked: an icon, a shape, and a colour.

**Why this module exists (TASKS R225, WCAG items 2 and 3, measured 2026-12-16).**
Settings marked a field whose value it refused with one thing: a red or amber
1 px border, set as a style sheet. Measured from the rendered pixels on the
offscreen platform (``tests/test_accessibility_standards.py``,
*TestContrastFromPixels* and *TestForcedColours*), that mark failed three ways:

* **Colour alone (1.4.1).** Every field already has a 1 px frame; the error
  changed only its colour. In greyscale, to a person with red-green colour
  blindness, or under the desktop's forced high-contrast colours (which replace
  an application's colours with the person's), the field looked like every
  other one. The banner above the form said what was wrong, in words, but not
  WHICH field.
* **A theme change left it wrong (1.4.11).** The colour was chosen once, for the
  palette in force, and a style sheet freezes the field's own palette: switched
  from light to dark with the error showing, the field stayed a white box with
  the light theme's dark red border, 1.45:1 against the dark window around it,
  under the 3:1 a control's boundary needs.
* **Under high contrast it kept our colour**, where forced colours would have
  used the person's.

So a marked field now carries its meaning in three ways, each surviving what
the others do not: **an icon** inside the field, at its end, the desktop's own
error or warning icon (two different shapes, which greyscale, colour blindness
and forced colours all leave), with the banner's sentence as its tooltip and as
the field's accessible description, so a screen reader says it with the field;
**a shape** (a 2 px border, twice the frame it replaces); and **a colour**,
chosen for the palette in force each time it is drawn, or the palette's own
text colour under forced colours (``status_colours.forced_colours``). The window
that owns the fields marks them again on every palette or theme change.

**Why an icon in the field, not a marker on its label.** The first build put
``✖`` before the row's label text. That label is built by Qt's form layout, not
by us, so where its text format is stated cannot be seen, and the project holds
every label given text later to stating it
(``tests/test_labels_given_text_later_state_their_format.py``). An icon is not
text: it has no format to state, and it sits on the field itself.

Qt only, on the GUI thread; no file, process or network access.
"""

from __future__ import annotations

from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QStyle,
    QWidget,
)

from platterpus.ui.plain_text import plain_tooltip
from platterpus.ui.status_colours import backdrop_palette, status_colour

#: The desktop's own icon for each level: two different shapes.
ICONS: Final[dict[str, QStyle.StandardPixmap]] = {
    "error": QStyle.StandardPixmap.SP_MessageBoxCritical,
    "warn": QStyle.StandardPixmap.SP_MessageBoxWarning,
}

#: The object name of the icon a mark adds, so clearing takes off ours alone.
MARK_ICON_NAME: Final[str] = "platterpusFieldMark"

#: The room the icon takes at the field's end, beyond its own width.
_ICON_GAP_PX: Final[int] = 6

#: The dynamic property the icon keeps its level in, for the tests to read.
MARK_LEVEL_PROPERTY: Final[str] = "platterpusMarkLevel"

#: The border's width. Twice the 1 px frame it replaces, so the mark is a change
#: of shape as well as of colour; a shape is what forced colours leave.
BORDER_PX: Final[int] = 2

#: The dynamic property a marked field keeps its own accessible description in:
#: a row a goal sets says so there ("A goal sets this option.",
#: `settings_groups`), and a mark must not take that away, during or after.
DESCRIPTION_PROPERTY: Final[str] = "platterpusUnmarkedDescription"


def border_style(level: str, field: QWidget, root: QWidget) -> str:
    """The style sheet for ``field``'s border at ``level``, for ``root``'s palette.

    Scoped to the field's own class: a bare ``border:`` would also draw round
    every child, the icon included (measured: a red box round the icon).

    Chosen from the WINDOW the form is in, not from the field or its row.
    Measured 2026-12-16 (offscreen, PySide6 6.11.3): when the desktop's palette
    changes, the window hears of it first, while the widgets inside it still
    report the old palette, so a colour chosen from the field's row in the
    window's ``changeEvent`` was the old theme's (the light side's red on a dark
    window).
    Under forced colours it is the palette's own text colour.
    """
    colour = status_colour(level, backdrop_palette(root))
    selector = field.metaObject().className()
    return f"{selector} {{ border: {BORDER_PX}px solid {colour}; }}"


def icon_host(field: QWidget) -> QLineEdit | None:
    """Where the icon goes: the field itself, or a spin box's own edit; else none."""
    if isinstance(field, QLineEdit):
        return field
    if isinstance(field, QAbstractSpinBox):
        return field.lineEdit()
    return None


def _icon_label(host: QLineEdit, *, create: bool) -> QLabel | None:
    """The icon a mark shows inside ``host``; built, once, when ``create``.

    A plain label holding a picture, laid out at the field's end by a layout on
    the field itself, so it follows the field's size. Not the line edit's own
    ``addAction`` icon: Qt draws that as a tool button squeezed below the
    style's height (measured, `tests/test_ui_conformance.py`'s button floor),
    and an icon that does nothing should not be a button anyway.
    """
    found = host.findChild(
        QLabel, MARK_ICON_NAME, Qt.FindChildOption.FindDirectChildrenOnly
    )
    if found is not None or not create:
        return found
    icon = QLabel(host)
    # It shows a picture, never text; stated all the same, as every label is.
    icon.setTextFormat(Qt.TextFormat.PlainText)
    icon.setObjectName(MARK_ICON_NAME)
    layout = host.layout()
    if layout is None:
        row = QHBoxLayout(host)
        row.setContentsMargins(0, 0, _ICON_GAP_PX // 2, 0)
        row.addStretch(1)
        layout = row
    layout.addWidget(icon)
    return icon


def mark_level(field: QWidget) -> str:
    """The level of the icon a mark shows on ``field``, or ``""`` if none shows."""
    host = icon_host(field)
    icon = _icon_label(host, create=False) if host is not None else None
    if icon is None or icon.isHidden():
        return ""
    level = icon.property(MARK_LEVEL_PROPERTY)
    return level if isinstance(level, str) else ""


def _take_icon_off(field: QWidget) -> None:
    host = icon_host(field)
    icon = _icon_label(host, create=False) if host is not None else None
    if host is None or icon is None:
        return
    icon.hide()
    host.setTextMargins(0, 0, 0, 0)


def _unmarked_description(field: QWidget) -> str:
    kept = field.property(DESCRIPTION_PROPERTY)
    return kept if isinstance(kept, str) else field.accessibleDescription()


def mark_field(field: QWidget, level: str, message: str, root: QWidget) -> None:
    """Mark ``field`` at ``level`` (``error`` or ``warn``) with ``message``.

    Calling it again with the palette changed re-chooses the colour: the sheet
    is cleared first, so the field's own palette follows the new theme before
    the border is set on it.
    """
    field.setStyleSheet("")
    field.setStyleSheet(border_style(level, field, root))
    own = _unmarked_description(field)
    field.setProperty(DESCRIPTION_PROPERTY, own)
    field.setAccessibleDescription(f"{message} {own}".strip())
    host = icon_host(field)
    icon = _icon_label(host, create=True) if host is not None else None
    if host is not None and icon is not None:
        known = level if level in ICONS else "error"
        size = QApplication.style().pixelMetric(QStyle.PixelMetric.PM_SmallIconSize)
        icon.setPixmap(QApplication.style().standardIcon(ICONS[known]).pixmap(size))
        icon.setProperty(MARK_LEVEL_PROPERTY, known)
        icon.setAccessibleName("Error" if known == "error" else "Warning")
        # The banner's sentence may quote what was typed: shown as written.
        icon.setToolTip(plain_tooltip(message))
        icon.show()
        # Typed text stops short of the icon rather than running under it.
        host.setTextMargins(0, 0, size + _ICON_GAP_PX, 0)


def clear_field(field: QWidget) -> None:
    """Take every mark off ``field`` and put its own description back.

    A field never marked returns at once: Settings clears every field on every
    keystroke.
    """
    field.setStyleSheet("")
    own = field.property(DESCRIPTION_PROPERTY)
    if not isinstance(own, str):
        return
    field.setAccessibleDescription(own)
    field.setProperty(DESCRIPTION_PROPERTY, None)
    _take_icon_off(field)
