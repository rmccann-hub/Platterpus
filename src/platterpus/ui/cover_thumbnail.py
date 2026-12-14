"""The disc panel's cover thumbnail, and the window that shows the cover larger.

TASKS R350 (the owner, 2026-12-12): the front cover is shown before the rip, so a
person can check it against the CD in their hand. These two widgets only SHOW a
cover; loading it (a network fetch, an image decode) happens on a worker thread
(`cover_preview`, `ui/main_window_cover.py`), and what arrives here is an image
already decoded and scaled. Turning a ``QImage`` into a ``QPixmap`` must happen on
the GUI thread, and that is the only image work done here.

**The thumbnail is a button**, because pressing it does something (opens the
larger view): a button is focusable, announced as a button, and pressed with
Space or Enter as well as a click. Its accessible name says what it shows. With
no cover it is disabled and says "No cover" in words; the reason is the caption
beside it, so the state is never colour or an empty square alone.

**The larger view is a window, not a modal dialog**: it is parented to the main
window and shown with ``show()``, never ``exec()``, so it can sit beside the
window while the person compares it with the disc, and nothing behind it waits.

**No cover is drawn during a scripted run** (KDD-42 W5, Critical rule #8). A
disc's cover art is its label's copyright, and a scripted run photographs the
app: the walkthrough's pictures ship in the package, and an acceptance run's
screenshots are filed on the ``evidence`` branch. So while a script runs
(`quiet_presentation.presenting_quietly`) both widgets paint a placeholder in
the cover's place, at paint time, so a cover shown before the run started is
hidden too. The words beside it still say where the cover came from.
"""

from __future__ import annotations

from typing import Final

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPaintEvent, QPixmap
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QLabel,
    QSizePolicy,
    QStyle,
    QStyleOptionToolButton,
    QStylePainter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.ui.dialogs.quiet_presentation import (
    bring_to_front,
    presenting_quietly,
)
from platterpus.ui.plain_text import plain_tooltip

#: The thumbnail's side on screen, in pixels: big enough to recognise a cover at
#: a glance, small enough to sit beside the panel's rows without adding height.
THUMBNAIL_SIDE_PX: Final[int] = 96
#: What the thumbnail says while there is no cover to show.
NO_COVER_TEXT: Final[str] = "No cover"
#: The larger view's title.
VIEWER_TITLE: Final[str] = "Front cover"
#: What the thumbnail and the larger view draw in the cover's place while a
#: script runs (KDD-42 W5): two short lines, so they fit the 96 px square.
HIDDEN_IN_A_RUN: Final[str] = "Cover\nhidden"


class CoverThumbnail(QToolButton):
    """A square button showing the front cover; pressing it shows it larger."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._large: QImage | None = None
        self._caption: str = ""
        self._viewer: CoverViewer | None = None
        # An explicit size, and above the 24 px floor (WCAG 2.5.8) by a wide
        # margin; it opens a view and commits nothing, so 44 px is not owed. A
        # MINIMUM, with a fixed policy: the button keeps to its own size hint
        # where that is larger, so "No cover" at 150% text is not cut off
        # (`tests/test_ui_conformance.py`, cut_off_labels).
        self.setMinimumSize(THUMBNAIL_SIDE_PX, THUMBNAIL_SIDE_PX)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setIconSize(QSize(THUMBNAIL_SIDE_PX - 8, THUMBNAIL_SIDE_PX - 8))
        self.setAccessibleName("Front cover")
        self.clicked.connect(self.show_larger)
        self.clear()

    # `self` is annotated in the two methods that give the button its text, so
    # `tests/test_labels_given_text_later_state_their_format.py` can see the
    # receiver is this button (which shows text as written), not a label.
    def set_cover(
        self: CoverThumbnail,
        thumbnail: QImage | None,
        large: QImage | None,
        caption: str,
    ) -> None:
        """Show ``thumbnail`` (GUI thread); ``None`` shows the no-cover state.

        ``caption`` is the panel's sentence about the cover, repeated in the
        larger view and as this button's description for a screen reader.
        """
        self._caption = caption
        if thumbnail is None or thumbnail.isNull():
            self.clear(caption)
            return
        self._large = large if large is not None and not large.isNull() else thumbnail
        self.setIcon(QIcon(QPixmap.fromImage(thumbnail)))
        self.setText("")
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.setEnabled(True)
        self.setToolTip("Show the front cover larger")
        self.setAccessibleDescription(f"{caption} Press to show it larger.")
        if self._viewer is not None:
            self._viewer.set_cover(self._large, caption)

    def clear(self: CoverThumbnail, caption: str = "") -> None:
        """No cover: say so in words, and nothing to enlarge."""
        self._large = None
        self._caption = caption
        self.setIcon(QIcon())
        self.setText(NO_COVER_TEXT)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.setEnabled(False)
        # The caption quotes a release ID, outside text: shown as written (R87).
        self.setToolTip(plain_tooltip(caption or NO_COVER_TEXT))
        self.setAccessibleDescription(caption or NO_COVER_TEXT)
        if self._viewer is not None:
            self._viewer.close()

    def has_cover(self) -> bool:
        """True while a cover is shown (and can be enlarged)."""
        return self._large is not None

    def viewer(self) -> CoverViewer | None:
        """The open larger view, if any (for the window and for tests)."""
        return self._viewer

    def show_larger(self) -> CoverViewer | None:
        """Open, or raise, the larger view of the cover shown. Never blocks."""
        if self._large is None:
            return None
        if self._viewer is None:
            self._viewer = CoverViewer(self.window())
            # Deleted when closed: shown without waiting, it would otherwise
            # stay behind as a hidden child of the window
            # (`tests/test_dialogs_opened_without_waiting_are_deleted.py`).
            self._viewer.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self._viewer.destroyed.connect(self._forget_viewer)
        self._viewer.set_cover(self._large, self._caption)
        self._viewer.show()
        bring_to_front(self._viewer)  # the one place the app asks for the front
        return self._viewer

    def _forget_viewer(self) -> None:
        """The view was closed and deleted; the next press makes a new one."""
        self._viewer = None

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 — Qt override
        """The cover, or during a scripted run the placeholder in its place."""
        if self._large is None or not presenting_quietly():
            super().paintEvent(event)
            return
        painter = QStylePainter(self)
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.icon = QIcon()
        option.text = HIDDEN_IN_A_RUN
        option.toolButtonStyle = Qt.ToolButtonStyle.ToolButtonTextOnly
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)


class _CoverPicture(QLabel):
    """The larger view's picture, drawn as a placeholder during a scripted run."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 — Qt override
        if not presenting_quietly():
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.palette().window())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, HIDDEN_IN_A_RUN)


class CoverViewer(CenteredDialog):
    """The front cover at up to :data:`cover_preview.LARGE_PX`, with its caption.

    Non-modal; the thumbnail that opens it has it deleted when it closes. The
    caption is selectable plain text, so a release ID in it can be copied into a
    browser.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(VIEWER_TITLE)
        self.setModal(False)
        layout = QVBoxLayout(self)
        self._picture: QLabel = _CoverPicture(self)
        # A picture and no text, so the format changes nothing; stated anyway, as
        # every label states its format (`tests/test_labels_state_their_text_format.py`).
        self._picture.setTextFormat(Qt.TextFormat.PlainText)
        self._picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._picture.setAccessibleName("Front cover, enlarged")
        layout.addWidget(self._picture, stretch=1)
        self._caption: QLabel = QLabel(self)
        self._caption.setTextFormat(Qt.TextFormat.PlainText)
        self._caption.setWordWrap(True)
        self._caption.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self._caption.setAccessibleName("About this cover")
        layout.addWidget(self._caption)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)

    def set_cover(self, image: QImage, caption: str) -> None:
        """Show ``image``, fitted to the screen it opens on, and ``caption``."""
        pixmap = QPixmap.fromImage(image)
        screen = self.screen()
        if screen is not None:
            room = screen.availableGeometry().size() * 0.8
            if pixmap.width() > room.width() or pixmap.height() > room.height():
                pixmap = pixmap.scaled(
                    room,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
        self._picture.setPixmap(pixmap)
        self._caption.setText(caption)
        self.adjustSize()

    def caption_text(self) -> str:
        """The caption shown under the picture."""
        return self._caption.text()
