"""How a form field that fails validation is marked: a word, a shape, and a colour.

**Why this module exists (TASKS R225, WCAG items 2 and 3, measured 2026-12-16).**
Settings marked a field whose value it refused with one thing: a red or amber
1 px border, set as a style sheet. Measured from the rendered pixels on the
offscreen platform (``tests/test_accessibility_standards.py``,
*TestContrastFromPixels* and *TestFieldMarks*), that mark failed three ways:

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
the others do not: **a word** (its row's label starts with the same marker the
banner uses, ``✖`` for an error and ``⚠`` for a warning, and its accessible
description starts with the banner's sentence), **a shape** (a 2 px border, twice the
frame it replaces), and **a colour**, chosen for the palette in force each time
it is drawn, or the palette's own text colour under forced colours
(``status_colours.forced_colours``). The window that owns the fields marks them
again on every palette or theme change.

Qt only, on the GUI thread; no file, process or network access.
"""

from __future__ import annotations

from typing import Final

from PySide6.QtWidgets import QFormLayout, QLabel, QWidget

from platterpus.ui.status_colours import backdrop_palette, status_colour

#: The marker each level puts before its field's label: the banner's own.
MARKERS: Final[dict[str, str]] = {"error": "✖", "warn": "⚠"}

#: The border's width. Twice the 1 px frame it replaces, so the mark is a change
#: of shape as well as of colour; a shape is what forced colours leave.
BORDER_PX: Final[int] = 2

#: The dynamic property a marked label keeps its own text in, so unmarking puts
#: back exactly what the form wrote, whatever it was (a goal's ◆ included).
LABEL_TEXT_PROPERTY: Final[str] = "platterpusUnmarkedText"

#: The same for the field's own accessible description: a row a goal sets says
#: so there ("A goal sets this option.", `settings_groups`), and a mark must not
#: take that away, during or after.
DESCRIPTION_PROPERTY: Final[str] = "platterpusUnmarkedDescription"


def form_label_for(field: QWidget, root: QWidget) -> QLabel | None:
    """The label of the form row ``field`` sits in, under ``root``; None if none.

    The field may be the row's own widget or inside it (an edit beside its
    Choose a folder… button), so each of its ancestors up to ``root`` is asked
    of every form layout under ``root``.
    """
    forms = root.findChildren(QFormLayout)
    current: QWidget | None = field
    while current is not None and current is not root:
        for form in forms:
            label = form.labelForField(current)
            if isinstance(label, QLabel):
                return label
        current = current.parentWidget()
    return None


def border_style(level: str, root: QWidget) -> str:
    """The style sheet for a field's border at ``level``, for ``root``'s palette.

    Chosen from the WINDOW the form is in, not from the field or its row.
    Measured 2026-12-16 (offscreen, PySide6 6.11.3): when the desktop's palette
    changes, the window hears of it first, while the widgets inside it still
    report the old palette, so a colour chosen from the field's row in the
    window's ``changeEvent`` was the old theme's (the light side's red on a dark
    window).
    Under forced colours it is the palette's own text colour.
    """
    colour = status_colour(level, backdrop_palette(root))
    return f"border: {BORDER_PX}px solid {colour};"


def _unmarked_text(label: QLabel) -> str:
    kept = label.property(LABEL_TEXT_PROPERTY)
    return kept if isinstance(kept, str) else label.text()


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
    field.setStyleSheet(border_style(level, root))
    own = _unmarked_description(field)
    field.setProperty(DESCRIPTION_PROPERTY, own)
    field.setAccessibleDescription(f"{message} {own}".strip())
    label = form_label_for(field, root)
    if label is not None:
        text = _unmarked_text(label)
        label.setProperty(LABEL_TEXT_PROPERTY, text)
        label.setText(f"{MARKERS.get(level, MARKERS['error'])} {text}")


def clear_field(field: QWidget, root: QWidget) -> None:
    """Take every mark off ``field`` and put its own words back, label and all.

    A field never marked returns at once: Settings clears every field on every
    keystroke, and the label search walks the whole window.
    """
    field.setStyleSheet("")
    own = field.property(DESCRIPTION_PROPERTY)
    if not isinstance(own, str):
        return
    field.setAccessibleDescription(own)
    field.setProperty(DESCRIPTION_PROPERTY, None)
    label = form_label_for(field, root)
    if label is not None:
        kept = label.property(LABEL_TEXT_PROPERTY)
        if isinstance(kept, str):
            label.setText(kept)
            label.setProperty(LABEL_TEXT_PROPERTY, None)
