"""Draw one of our SVG pictures for the window's theme (TASKS R314, R315).

Our pictures carry both themes' colours, the dark ones inside a
``prefers-color-scheme`` media query that a browser reads and Qt's SVG renderer
ignores (measured on PySide6 6.11.3: the class rules apply, the query does not),
so Qt left to itself always draws the light picture. This module draws the copy
:func:`platterpus.svg_picture.for_theme` makes for the theme the widget is
actually on, chosen the way the status colours are chosen
(:func:`platterpus.ui.status_colours.palette_is_dark`).

Small vector pictures, drawn in a few milliseconds, so on the GUI thread.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPalette
from PySide6.QtSvg import QSvgRenderer

from platterpus.colour_tokens import Theme
from platterpus.svg_picture import for_theme
from platterpus.ui.status_colours import palette_is_dark

log = logging.getLogger(__name__)


def svg_image(svg: str, palette: QPalette, *, pixel_ratio: float = 1.0) -> QImage:
    """``svg`` drawn in ``palette``'s theme, at its own size, sharp at ``pixel_ratio``.

    A picture Qt cannot read comes back as a null ``QImage`` and is logged; the
    caller shows its alt text instead, as for any picture that cannot load.
    """
    theme: Theme = "dark" if palette_is_dark(palette) else "light"
    renderer = QSvgRenderer(QByteArray(for_theme(svg, theme).encode("utf-8")))
    if not renderer.isValid():
        log.warning("an SVG picture could not be read by Qt's renderer")
        return QImage()
    size = renderer.defaultSize()
    ratio = max(pixel_ratio, 1.0)
    image = QImage(
        round(size.width() * ratio),
        round(size.height() * ratio),
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    renderer.render(painter, QRectF(0, 0, image.width(), image.height()))
    painter.end()
    image.setDevicePixelRatio(ratio)
    return image
