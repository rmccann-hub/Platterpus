"""Every colour Platterpus draws with, for a light and a dark background: the one place.

**Why a module of its own.** The status colours were measured and kept in
``ui/status_colours.py`` (the module docstring there has the measurement that
made them). That module is Qt: it chooses a variant from a widget's palette.
The pictures added by TASKS R314 to R316 are drawn as SVG by code with no Qt at
all: the drive-speed chart is built on a report bundle's worker thread, and the
diagrams by scripts. A second table of hex values for them would be a colour
nobody measured, so the values live here, Qt-free, and both read them:
``ui/status_colours.py`` for the widgets, :mod:`platterpus.svg_picture` for the
pictures. ``tests/test_readable_colours.py`` and ``tests/test_svg_pictures.py``
compute every ratio.

**Two kinds of colour, two bars** (WCAG 2.2 AA):

* text, the status levels and :data:`PICTURE_TEXT_ROLES`: 4.5:1 against every
  background it can sit on;
* a line or shape a reader needs to read the picture, :data:`PICTURE_GRAPHIC_ROLES`:
  3:1 against the picture's surface (1.4.11). The grid and the bands are
  decoration and are held to nothing, the way a chart's gridlines are not.

Colour is never the only signal anywhere they are used: every status carries its
mark (``✓`` / ``⚠`` / ``✖`` / ``ⓘ``) or its words beside it.

Pure; no Qt; never raises.
"""

from __future__ import annotations

from typing import Final, Literal

#: Which of the two value sets a colour is taken from.
Theme = Literal["light", "dark"]

#: For light windows (#ffffff … #dedede). Each is at least 5.2:1 on the darkest
#: background in that range.
LIGHT_VARIANTS: Final[dict[str, str]] = {
    "ok": "#116329",
    "warn": "#7d4e00",
    "neutral": "#4b535c",
    "error": "#a40e26",
}

#: For dark windows (#141618 … #3b4045 — Breeze Dark in Plasma 5 and 6, Fusion
#: dark). Each is at least 4.6:1 on the lightest background in that range.
DARK_VARIANTS: Final[dict[str, str]] = {
    "ok": "#56d364",
    "warn": "#e3b341",
    "neutral": "#b1bac4",
    "error": "#ff8b83",
}

#: The backgrounds each side is held to, used by the test. Named so a change to
#: the range is a visible edit rather than a silent widening.
LIGHT_BACKGROUNDS: Final[tuple[str, ...]] = (
    "#ffffff",
    "#fcfcfc",
    "#eff0f1",
    "#efefef",
    "#e3e5e7",
    "#dedede",
)
DARK_BACKGROUNDS: Final[tuple[str, ...]] = (
    "#141618",
    "#1b1e20",
    "#202326",
    "#232629",
    "#2a2e32",
    "#31363b",
    "#353535",
    "#3b4045",
)

#: The level used when a caller passes one this module does not know.
DEFAULT_LEVEL: Final[str] = "neutral"

#: A picture's colours by ROLE, each ``(light, dark)``. The roles, not the
#: values, are what drawing code names, so a dark theme is the same picture with
#: the second value of each pair (the visual-design rule: dark mode is a second
#: set of values for the same tokens, not a second design).
#:
#: ``surface`` is the picture's own background: every picture paints it first,
#: so it stays readable wherever it is shown, even on a page of the other theme.
#: ``panel`` fills a box drawn on the surface; ``band`` shades alternate runs of
#: a chart and the area around a group of boxes. ``accent`` is the one data
#: colour (the chart's line, a diagram's arrows). The status levels are the
#: widgets' own, above.
#:
#: **The values are the owner's one look for all their public projects** (TASKS
#: R514; *Default look*, version 1, in the public ``Samscreen/claude-code-skills``,
#: release 0.1.94), so a picture here and one in another of their projects look
#: like one family. The look's own name for each is beside it where it differs;
#: its status colours were these already. It has no value between the page and a
#: panel, so ``band`` is ours: two thirds of the way from one to the other, which
#: keeps the chart's shading as easy to see as it was (1.06 to 1 on the light page;
#: halfway was 1.04). Take a new version of the look by changing the values here
#: and running ``scripts/emit_diagrams.py``; the contrast tests, not the look,
#: decide whether a value may be used.
PICTURE_ROLES: Final[dict[str, tuple[str, str]]] = {
    "surface": ("#ffffff", "#1e1e20"),
    "panel": ("#f4f5f7", "#2b2b2e"),  # the look's `raised`
    "band": ("#f8f8fa", "#272729"),  # ours: two thirds of the way to `raised`
    "grid": ("#d4d6db", "#4a4a50"),  # the look's `edge`
    "border": ("#767b84", "#8b8f97"),  # the look's `control-edge`
    "ink": ("#1a1a1a", "#e8e8ea"),  # the look's `text`
    "muted": ("#55595f", "#b1b4ba"),
    "accent": ("#1a5fb4", "#8ab8f5"),
    "ok": (LIGHT_VARIANTS["ok"], DARK_VARIANTS["ok"]),
    "warn": (LIGHT_VARIANTS["warn"], DARK_VARIANTS["warn"]),
    "error": (LIGHT_VARIANTS["error"], DARK_VARIANTS["error"]),
    "neutral": (LIGHT_VARIANTS["neutral"], DARK_VARIANTS["neutral"]),
}

#: Roles a picture writes text in: 4.5:1 on ``surface``, ``panel`` and ``band``.
PICTURE_TEXT_ROLES: Final[tuple[str, ...]] = (
    "ink",
    "muted",
    "ok",
    "warn",
    "error",
    "neutral",
)

#: Roles a reader needs to see as a shape or line: 3:1 on ``surface``.
PICTURE_GRAPHIC_ROLES: Final[tuple[str, ...]] = ("border", "accent")

#: The backgrounds a picture's text can sit on.
PICTURE_BACKGROUND_ROLES: Final[tuple[str, ...]] = ("surface", "panel", "band")


def picture_colour(role: str, theme: Theme) -> str:
    """The ``#rrggbb`` of ``role`` in ``theme``; ``ink``'s for an unknown role."""
    light, dark = PICTURE_ROLES.get(role, PICTURE_ROLES["ink"])
    return dark if theme == "dark" else light


def relative_luminance(hex_colour: str) -> float:
    """WCAG 2.x relative luminance of ``#rrggbb``. Pure."""
    digits = hex_colour.lstrip("#")
    channels = [int(digits[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [
        c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(a: str, b: str) -> float:
    """WCAG contrast ratio between two ``#rrggbb`` colours, 1.0 … 21.0. Pure."""
    high, low = sorted((relative_luminance(a), relative_luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)
