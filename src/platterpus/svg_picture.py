"""Pictures drawn as SVG from Python, readable in a light and a dark theme (R314 to R316).

**Why this exists.** The owner, 2026-12-09: *"use them if needed. not just for
reporting, but for help, FAQ, general help and other files"*: the guide's diagrams
(TASKS R314), the drive-speed chart (R315) and two contributor diagrams (R316).
No drawing library (no new dependency), and SVG is text: a generated file diffs,
and a test can say whether the committed copy is current.

**How one file serves both themes.** Every element names a colour ROLE as a
class (``f-ink`` fills with the ink, ``s-border`` strokes with the border), and
one style block, :data:`STYLE_AUTO`, gives each role its light value and, inside
``@media (prefers-color-scheme: dark)``, its dark one
(:data:`platterpus.colour_tokens.PICTURE_ROLES`). A browser, so GitHub, picks
the reader's theme by itself. **Qt's SVG renderer does not**: measured with
PySide6 6.11.3, it applies the class rules and ignores the media query, so a
window draws :func:`for_theme`'s copy, the style swapped for one theme's values
(``ui/svg_render.py``). Every picture paints its own ``surface`` first, so it
stays readable on a page of the other theme too.

**Text is measured by estimate**, with no font to measure: :func:`text_width`
reads character widths a little wider than DejaVu Sans, the widest face
:data:`FONT_FAMILY` names, so a label sized by it fits in any of them.

Pure; no Qt; never raises. Output is deterministic (no clock, no random), so a
generated picture is the same bytes every time it is generated.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Final, Literal
from xml.sax.saxutils import escape

from platterpus.colour_tokens import PICTURE_ROLES, Theme

#: The faces a picture asks for, in order. Named rather than ``system-ui`` because
#: Qt's renderer does not know that keyword; DejaVu Sans is on every Linux
#: desktop, and the widths below are sized for it.
FONT_FAMILY: Final[str] = "'Noto Sans', 'DejaVu Sans', 'Segoe UI', Arial, sans-serif"

#: Where text sits against the point it is drawn at.
Anchor = Literal["start", "middle", "end"]

#: The media query that marks the dark values in :data:`STYLE_AUTO`.
DARK_QUERY: Final[str] = "@media (prefers-color-scheme: dark)"


def _rules(theme: Theme) -> str:
    """One CSS rule per role and use: ``.f-ink{fill:#…}`` and ``.s-ink{stroke:#…}``."""
    out: list[str] = []
    for role, (light, dark) in PICTURE_ROLES.items():
        value = dark if theme == "dark" else light
        out.append(f".f-{role}{{fill:{value}}}.s-{role}{{stroke:{value}}}")
    return "".join(out)


def style_block(theme: Theme | Literal["auto"]) -> str:
    """The ``<style>`` element for ``theme``; ``auto`` carries both, for a browser."""
    if theme == "auto":
        body = f"{_rules('light')}{DARK_QUERY}{{{_rules('dark')}}}"
    else:
        body = _rules(theme)
    return f"<style>.f-none{{fill:none}}{body}</style>"


#: The style every committed picture carries. :func:`for_theme` finds it by this
#: exact text, so a picture made with other colours is left as it is (and its
#: generator's ``--check`` says it is stale).
STYLE_AUTO: Final[str] = style_block("auto")


def for_theme(svg: str, theme: Theme) -> str:
    """``svg`` with its two-theme style replaced by ``theme``'s values alone.

    For a renderer that cannot read the media query (Qt's). A picture without
    :data:`STYLE_AUTO` comes back unchanged.
    """
    return svg.replace(STYLE_AUTO, style_block(theme), 1)


#: Character widths in ems, a little wider than DejaVu Sans. Anything not listed
#: is :data:`_DEFAULT_EM`.
_WIDTHS: Final[dict[str, float]] = {
    **dict.fromkeys(" ", 0.32),
    **dict.fromkeys("il|!.,:;'`", 0.3),
    **dict.fromkeys("fjrtI()[]{}/\\-", 0.4),
    **dict.fromkeys("mwMW—", 0.95),
    **dict.fromkeys("ABCDEFGHJKLNOPQRSTUVXYZ&%@#", 0.74),
    **dict.fromkeys("0123456789$", 0.64),
    **dict.fromkeys("→←↑↓✓⚠✖ⓘ↻×", 0.9),
}
_DEFAULT_EM: Final[float] = 0.62
_BOLD_FACTOR: Final[float] = 1.1


def text_width(words: str, size: float, *, bold: bool = False) -> float:
    """The estimated width of ``words`` at ``size`` pixels. Pure."""
    em = sum(_WIDTHS.get(ch, _DEFAULT_EM) for ch in words)
    return em * size * (_BOLD_FACTOR if bold else 1.0)


def wrap(words: str, size: float, width: float, *, bold: bool = False) -> list[str]:
    """``words`` broken at spaces into lines no wider than ``width``. Pure. A word
    wider than that gets a line of its own: better overflowing than misspelled."""
    lines: list[str] = []
    current = ""
    for word in words.split():
        trial = f"{current} {word}" if current else word
        if current and text_width(trial, size, bold=bold) > width:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def num(value: float) -> str:
    """A coordinate, to one decimal place and no more, so output is stable."""
    text = f"{value:.1f}"
    text = text[:-2] if text.endswith(".0") else text
    return "0" if text == "-0" else text


#: What XML 1.0 cannot hold: control characters but tab and the newlines, lone
#: surrogates, U+FFFE and U+FFFF. A drive's own text can carry them (a disc ID with
#: a backspace, found by the chart's property test); each becomes U+FFFD.
_NOT_XML: Final[re.Pattern[str]] = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]"
)


def xml_text(text: str, *, attribute: bool = False) -> str:
    """``text`` safe inside an SVG: what XML cannot hold replaced, then escaped."""
    clean = _NOT_XML.sub("\ufffd", text)
    return escape(clean, {'"': "&quot;"}) if attribute else escape(clean)


@dataclass
class Picture:
    """One SVG picture, built element by element, then written by :meth:`svg`.

    ``title`` is what the picture says in one line; ``desc`` its text
    alternative in full (a screen reader reads both). ``source`` names what
    generated it, in a comment at the top, so nobody edits the file by hand.
    """

    width: int
    height: int
    title: str
    desc: str
    source: str
    _parts: list[str] = field(default_factory=list)

    def rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        *,
        fill: str = "panel",
        stroke: str | None = None,
        radius: float = 6.0,
        dash: bool = False,
        stroke_width: float = 1.0,
    ) -> None:
        """A rectangle with rounded corners, filled with the ``fill`` role."""
        classes = f"f-{fill}" + (f" s-{stroke}" if stroke else "")
        extra = f' stroke-width="{num(stroke_width)}"' if stroke else ""
        extra += ' stroke-dasharray="5 4"' if dash and stroke else ""
        self._parts.append(
            f'<rect class="{classes}" x="{num(x)}" y="{num(y)}" width="{num(w)}" '
            f'height="{num(h)}" rx="{num(radius)}"{extra}/>'
        )

    def line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        role: str = "border",
        width: float = 1.0,
        dash: bool = False,
    ) -> None:
        """A straight line in the ``role`` colour; dashed for a marker, not a grid."""
        dashes = ' stroke-dasharray="6 4"' if dash else ""
        self._parts.append(
            f'<line class="s-{role}" x1="{num(x1)}" y1="{num(y1)}" x2="{num(x2)}" '
            f'y2="{num(y2)}" stroke-width="{num(width)}" stroke-linecap="round"'
            f"{dashes}/>"
        )

    def polyline(
        self, points: list[tuple[float, float]], *, role: str, width: float = 2.0
    ) -> None:
        """A line through ``points``, unfilled, with round joins."""
        coords = " ".join(f"{num(x)},{num(y)}" for x, y in points)
        self._parts.append(
            f'<polyline class="f-none s-{role}" points="{coords}" '
            f'stroke-width="{num(width)}" stroke-linejoin="round" '
            'stroke-linecap="round"/>'
        )

    def polygon(self, points: list[tuple[float, float]], *, fill: str) -> None:
        """A closed shape filled with the ``fill`` role (an arrowhead, a diamond)."""
        coords = " ".join(f"{num(x)},{num(y)}" for x, y in points)
        self._parts.append(f'<polygon class="f-{fill}" points="{coords}"/>')

    def circle(
        self,
        cx: float,
        cy: float,
        r: float,
        *,
        fill: str,
        stroke: str | None = None,
        stroke_width: float = 2.0,
    ) -> None:
        """A dot; ``stroke`` draws a ring round it (the surface's, to set it apart)."""
        ring = (
            f' class="f-{fill} s-{stroke}" stroke-width="{num(stroke_width)}"'
            if stroke
            else f' class="f-{fill}"'
        )
        self._parts.append(
            f'<circle{ring} cx="{num(cx)}" cy="{num(cy)}" r="{num(r)}"/>'
        )

    def text(
        self,
        x: float,
        y: float,
        words: str,
        *,
        role: str = "ink",
        size: float = 13.0,
        bold: bool = False,
        anchor: Anchor = "start",
    ) -> None:
        """``words`` with their baseline at ``y``, in the ``role`` colour."""
        weight = ' font-weight="bold"' if bold else ""
        align = f' text-anchor="{anchor}"' if anchor != "start" else ""
        self._parts.append(
            f'<text class="f-{role}" x="{num(x)}" y="{num(y)}" '
            f'font-size="{num(size)}"{weight}{align}>{xml_text(words)}</text>'
        )

    def arrow(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        role: str = "accent",
        width: float = 2.0,
        head: float = 9.0,
        dash: bool = False,
    ) -> None:
        """A line from (x1, y1) with an arrowhead at (x2, y2). Horizontal or vertical."""
        dx, dy = x2 - x1, y2 - y1
        length = max(abs(dx), abs(dy), 1e-9)
        ux, uy = dx / length, dy / length
        base_x, base_y = x2 - ux * head, y2 - uy * head
        self.line(x1, y1, base_x, base_y, role=role, width=width, dash=dash)
        half = head * 0.55
        self.polygon(
            [
                (x2, y2),
                (base_x - uy * half, base_y + ux * half),
                (base_x + uy * half, base_y - ux * half),
            ],
            fill=role,
        )

    def svg(self) -> str:
        """The finished file: its comment, title, description, style and parts."""
        head = (
            f"<!-- Generated by {xml_text(self.source)}. Edit the generator, not this "
            "file. -->\n"
        )
        return (
            head + f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" '
            f'height="{self.height}" viewBox="0 0 {self.width} {self.height}" '
            'role="img" aria-labelledby="title desc">\n'
            f'<title id="title">{xml_text(self.title)}</title>\n'
            f'<desc id="desc">{xml_text(self.desc)}</desc>\n'
            f"{STYLE_AUTO}\n"
            f'<g font-family="{xml_text(FONT_FAMILY, attribute=True)}">\n'
            f'<rect class="f-surface" x="0" y="0" width="{self.width}" '
            f'height="{self.height}" rx="10"/>\n'
            + "\n".join(self._parts)
            + "\n</g>\n</svg>\n"
        )
