"""How a question blocks: only the window that asked it (TASKS R348).

**THE WINDOW RULE FOR QUESTIONS** (the owner's approved design of 2026-12-12).
Qt's ``QDialog.exec()`` on its own makes a dialog APPLICATION-modal: a yes/no box
the main window asked froze the User Guide, About, Run tests and every other
window too, and a question asked by one window could hide behind another it had
frozen (TASKS R96). Window-modal blocks the window that asked, its parent, and
nothing else, so a person can keep reading the Guide while Platterpus waits for
an answer.

Every question in the app runs through :func:`run_window_modal`: the four stock
message boxes (``message_boxes._run_modal``), and the release picker, Find the
release, Album already ripped, Settings and the rest directly.
``tests/test_window_map.py`` refuses a bare ``.exec()`` anywhere else in ``ui/``.

**Why a module of its own.** It sat in ``message_boxes`` first, but that module
offers exactly the four stock boxes, and its tests count its public functions as
the boxes it offers (``tests/test_message_boxes_are_plaintext.py``). How a dialog
blocks is a different question from what a box says, and every window uses it,
not only the boxes.

GUI thread only, like every widget. ``exec()`` runs a nested event loop, so the
GUI stays responsive while it waits; it does not block the thread the way a
``subprocess.run`` would.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog


def run_window_modal(dialog: QDialog) -> int:
    """Show ``dialog`` until it is answered, blocking only the window that asked.

    A dialog with no parent has no window to be modal to, and stays
    application-modal, as Qt makes it: there is nothing narrower it could block.
    (Every dialog the app opens has the main window, or the window that asked, as
    its parent; ``tests/test_window_map.py`` checks the parented case and the
    orphan both.) The modality is set before ``exec()`` because ``exec()`` keeps
    a modality already set and only fills in application-modal when none is.

    Returns what ``exec()`` returns: the ``QDialog.DialogCode`` as an int, or the
    button a message box closed on.
    """
    if dialog.parentWidget() is not None:
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
    return dialog.exec()
