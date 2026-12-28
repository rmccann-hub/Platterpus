"""The SVG toolkit every generated picture uses, and the colours it draws with (R314-R316).

``platterpus.svg_picture`` writes the guide's diagrams, the contributor diagrams
and the drive-speed chart; ``platterpus.colour_tokens`` holds the colours, light
and dark, by role. The NUMBERS are computed here, the way
``tests/test_readable_colours.py`` computes the widgets': text 4.5:1 on every
background a picture puts text on, the lines a reader needs 3:1 on the surface
(WCAG 2.2 AA, 1.4.3 and 1.4.11).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from platterpus import colour_tokens as ct
from platterpus.svg_picture import (
    DARK_QUERY,
    STYLE_AUTO,
    Picture,
    for_theme,
    num,
    style_block,
    text_width,
    wrap,
)

AA_TEXT: float = 4.5
AA_GRAPHIC: float = 3.0


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_text_role_meets_aa_on_every_picture_background(theme: ct.Theme) -> None:
    failures = [
        f"{role} on {bg}: {ct.contrast_ratio(ct.picture_colour(role, theme), ct.picture_colour(bg, theme)):.2f}"
        for role in ct.PICTURE_TEXT_ROLES
        for bg in ct.PICTURE_BACKGROUND_ROLES
        if ct.contrast_ratio(
            ct.picture_colour(role, theme), ct.picture_colour(bg, theme)
        )
        < AA_TEXT
    ]
    assert not failures, failures
    assert len(ct.PICTURE_TEXT_ROLES) >= 6


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_graphic_role_meets_3_to_1_on_every_background(theme: ct.Theme) -> None:
    """On the page, and on the band and the panel: a box's edge is drawn on the band
    of its group, and an arrow crosses it, so the page alone was not enough."""
    failures = [
        f"{role} on {bg}: {ct.contrast_ratio(ct.picture_colour(role, theme), ct.picture_colour(bg, theme)):.2f}"
        for role in ct.PICTURE_GRAPHIC_ROLES
        for bg in ct.PICTURE_BACKGROUND_ROLES
        if ct.contrast_ratio(
            ct.picture_colour(role, theme), ct.picture_colour(bg, theme)
        )
        < AA_GRAPHIC
    ]
    assert not failures, failures
    assert len(ct.PICTURE_BACKGROUND_ROLES) >= 3


#: The owner's one look for all their public projects, copied from its own table
#: (*Default look*, version 1: ``skills/visual-design/references/default-look.md`` in
#: ``Samscreen/claude-code-skills``, release 0.1.94), by the names used there.
THE_LOOK: dict[str, tuple[str, str]] = {
    "surface": ("#ffffff", "#1e1e20"),
    "raised": ("#f4f5f7", "#2b2b2e"),
    "text": ("#1a1a1a", "#e8e8ea"),
    "muted": ("#55595f", "#b1b4ba"),
    "edge": ("#d4d6db", "#4a4a50"),
    "control-edge": ("#767b84", "#8b8f97"),
    "accent": ("#1a5fb4", "#8ab8f5"),
    "ok": ("#116329", "#56d364"),
    "warn": ("#7d4e00", "#e3b341"),
    "error": ("#a40e26", "#ff8b83"),
}


def test_the_pictures_use_the_owners_one_look() -> None:
    """TASKS R514: a picture here and one in another of the owner's projects are one
    family. A value changed here alone would break that without anybody seeing it."""
    ours = {
        "surface": "surface",
        "raised": "panel",
        "text": "ink",
        "muted": "muted",
        "edge": "grid",
        "control-edge": "border",
        "accent": "accent",
        "ok": "ok",
        "warn": "warn",
        "error": "error",
    }
    assert set(ours) == set(THE_LOOK)
    assert {name: ct.PICTURE_ROLES[role] for name, role in ours.items()} == THE_LOOK


def test_the_pictures_status_colours_are_the_widgets() -> None:
    """One set of measured status colours, not a second set for pictures."""
    for level in ("ok", "warn", "error", "neutral"):
        assert ct.PICTURE_ROLES[level] == (
            ct.LIGHT_VARIANTS[level],
            ct.DARK_VARIANTS[level],
        )


def test_both_themes_style_every_role_and_auto_carries_both() -> None:
    for role, (light, dark) in ct.PICTURE_ROLES.items():
        assert f".f-{role}{{fill:{light}}}" in style_block("light")
        assert f".s-{role}{{stroke:{dark}}}" in style_block("dark")
        assert f".f-{role}{{fill:{dark}}}" not in style_block("light") or light == dark
    assert DARK_QUERY in STYLE_AUTO
    assert DARK_QUERY not in style_block("dark")


def test_for_theme_swaps_the_style_and_leaves_a_foreign_picture_alone() -> None:
    svg = _picture().svg()
    assert for_theme(svg, "dark").count(style_block("dark")) == 1
    assert STYLE_AUTO not in for_theme(svg, "light")
    foreign = '<svg xmlns="http://www.w3.org/2000/svg"><style>.x{}</style></svg>'
    assert for_theme(foreign, "dark") == foreign


def _picture() -> Picture:
    pic = Picture(200, 100, "A <title> & more", "Its description.", "a test")
    pic.rect(10, 10, 80, 40, stroke="border", dash=True)
    pic.text(20, 30, "Tom & Jerry <3", bold=True, anchor="middle")
    pic.arrow(90, 30, 150, 30)
    pic.arrow(150, 30, 150, 80, role="warn", dash=True)
    pic.circle(50, 80, 4, fill="accent", stroke="surface")
    pic.polyline([(10, 90), (60, 70)], role="accent")
    return pic


def test_a_picture_is_well_formed_escaped_and_the_same_every_time() -> None:
    svg = _picture().svg()
    root = ET.fromstring(svg.split("-->\n", 1)[1])  # noqa: S314 — our own text, not untrusted input
    assert root.tag.endswith("svg")
    ns = "{http://www.w3.org/2000/svg}"
    assert root.find(f"{ns}title").text == "A <title> & more"  # type: ignore[union-attr]  # found above
    texts = [t.text for t in root.iter(f"{ns}text")]
    assert "Tom & Jerry <3" in texts
    assert svg == _picture().svg(), "a picture must be the same bytes every time"
    assert svg.startswith("<!-- Generated by a test.")


def test_numbers_are_written_short_and_stable() -> None:
    assert [num(v) for v in (1.0, 1.25, -0.04, 12.06)] == ["1", "1.2", "0", "12.1"]


def test_wrapping_keeps_every_line_within_its_width_but_never_cuts_a_word() -> None:
    words = (
        "The drive's read-speed cap was read 14 times in 3 runs supercalifragilistic"
    )
    lines = wrap(words, 12, 120)
    assert " ".join(lines) == words
    for line in lines:
        assert text_width(line, 12) <= 120 or " " not in line
    assert text_width("mmm", 12) > text_width("iii", 12)
    assert text_width("ab", 12, bold=True) > text_width("ab", 12)


def test_text_xml_cannot_hold_is_replaced_never_written() -> None:
    """A drive's own text can carry a control character (the chart's property
    test found a disc ID with a backspace); the picture must still parse."""
    pic = Picture(100, 40, "Title\x00", "Desc\x1b", "a test")
    pic.text(5, 20, "disc\x08id\ud800")
    svg = pic.svg()
    root = ET.fromstring(svg.split("-->\n", 1)[1])  # noqa: S314 — our own text, not untrusted input
    texts = [t.text for t in root.iter("{http://www.w3.org/2000/svg}text")]
    assert texts == ["disc\ufffdid\ufffd"]
