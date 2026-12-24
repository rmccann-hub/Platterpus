"""Tests for the Help menu's About and User Guide dialogs."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from platterpus import __version__, help_content
from platterpus.ui.help_dialogs import AboutDialog, HelpDialog


def test_user_guide_content_is_substantive() -> None:
    guide = help_content.USER_GUIDE
    assert guide.strip().startswith("#")  # Markdown heading
    # Covers the key tasks the user needs.
    for topic in ("Start rip", "Force stop", "Rip as unknown album", "Settings"):
        assert topic in guide
    assert help_content.REPO_URL.startswith("https://")


def test_about_dialog_shows_version_and_paths(qapp: QApplication) -> None:
    dialog = AboutDialog()
    assert dialog.windowTitle() == "About Platterpus"
    md = AboutDialog._build_markdown()
    assert __version__ in md
    assert "cyanrip binary:" in md
    assert help_content.REPO_URL in md
    assert "Python:" in md and "Qt:" in md


def test_the_about_page_never_names_the_home_folder(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R426: the owner copied their About page to us on 2026-12-24, with seven
    paths in it carrying their user name. It is the page a problem report starts
    from, so its paths read `~/…`, tools' locations included."""
    from pathlib import Path

    from platterpus import build_info
    from platterpus.ui import help_dialogs

    home = "/var/home/somebody"
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: Path(home)))
    monkeypatch.setattr(help_dialogs, "CONFIG_PATH", f"{home}/.config/x.toml")
    inventory = build_info.component_inventory(None)
    inventory["dependencies"] = {
        "flac": {
            "present": True,
            "min_version_met": True,
            "version": "1.5.0",
            "version_text": "1.5.0",
            "location": "/home/somebody/.local/bin/flac",
        }
    }
    page = AboutDialog._build_markdown(inventory)
    assert "somebody" not in page
    assert "`~/.config/x.toml`" in page and "`~/.local/bin/flac`" in page


def test_help_dialog_constructs(qapp: QApplication) -> None:
    dialog = HelpDialog()
    assert "User Guide" in dialog.windowTitle()


def test_user_guide_shows_running_version() -> None:
    # The in-app guide stamps the running version at render time (sourced live
    # from __version__, so it never goes stale), the user-facing counterpart to
    # the docs' "Last updated for vX.Y.Z" footers.
    md = HelpDialog._guide_markdown()
    assert f"Platterpus v{__version__}" in md
    # The full guide content is still present (the footer is appended, not a
    # replacement).
    assert "Start rip" in md and "Troubleshooting" in md


def test_markdown_viewers_have_accessible_names(qapp: QApplication) -> None:
    """An anonymous QTextBrowser reads as just 'text' to a screen reader —
    both help documents carry names (a11y gap #4)."""
    from PySide6.QtWidgets import QTextBrowser

    for dialog in (AboutDialog(), HelpDialog()):
        views = dialog.findChildren(QTextBrowser)
        assert views and all(v.accessibleName() for v in views)


# --- Contents and find (TASKS R291, gap G18) ---------------------------------


def test_the_guide_opens_with_a_contents_list_of_every_section(
    qapp: QApplication,
) -> None:
    """REGRESSION (R291): about 750 lines on one page, no contents, no search.

    The contents list names every ``##`` heading, in order, each an in-page
    link; and the headings the reader SEES pair with it one for one, by
    position and by words, so no link lands a section out.
    """
    from platterpus.ui import guide_navigation

    raw = HelpDialog._guide_markdown()
    headings = guide_navigation.guide_headings(raw)
    # FLOOR: 25 sections measured 2026-12-14; a parse finding none must fail.
    assert len(headings) >= 20, headings
    dialog = HelpDialog()
    text = dialog._viewer.toPlainText()
    assert "Contents" in text.split(headings[0])[0], "no contents before section 1"
    shown = guide_navigation.add_heading_anchors(dialog._viewer.document())
    assert len(shown) == len(headings)
    for listed, seen in zip(headings, shown, strict=True):
        # The document shows the heading without its Markdown (backticks).
        assert seen == listed.replace("`", "").replace("**", ""), (listed, seen)
    markdown = guide_navigation.with_contents(raw)
    for position, heading in enumerate(headings, start=1):
        assert f"(#{guide_navigation.anchor_name(position)})" in markdown, heading
    dialog.deleteLater()


def test_a_contents_link_scrolls_to_its_section(qapp: QApplication) -> None:
    """Following a contents link moves the view to the heading it names.

    Through ``setSource``, the call ``QTextBrowser`` makes for a clicked link,
    and the page's text is still the Guide afterwards (a fragment link must not
    reload or blank it)."""
    from PySide6.QtCore import QUrl

    from platterpus.ui import guide_navigation

    dialog = HelpDialog()
    dialog.show()
    qapp.processEvents()
    viewer = dialog._viewer
    before = viewer.toPlainText()
    bar = viewer.verticalScrollBar()
    assert bar.value() == 0
    last = len(guide_navigation.guide_headings(HelpDialog._guide_markdown()))
    viewer.setSource(QUrl(f"#{guide_navigation.anchor_name(last)}"))
    qapp.processEvents()
    assert bar.value() > 0, "the link did not move the view"
    assert viewer.toPlainText() == before
    dialog.close()
    dialog.deleteLater()


def test_the_find_box_finds_goes_round_and_says_when_nothing_matches(
    qapp: QApplication,
) -> None:
    """Find next selects a match; past the last one it starts again and says so;
    words that are not there are said, with a mark, and move nothing."""
    from platterpus.ui import guide_navigation

    dialog = HelpDialog()
    bar = dialog._find_bar
    viewer = dialog._viewer
    bar._field.setText("Force stop")
    assert bar.find_next()
    assert viewer.textCursor().selectedText() == "Force stop"
    first = viewer.textCursor().position()
    # Round the end: keep finding until the search wraps back to the first.
    for _ in range(200):
        assert bar.find_next()
        if bar.status_text() == guide_navigation.WRAPPED:
            break
    assert bar.status_text() == guide_navigation.WRAPPED
    assert viewer.textCursor().position() == first
    assert bar.find_previous()
    where = viewer.textCursor().position()
    bar._field.setText("no such words zqxj")
    assert not bar.find_next()
    assert bar.status_text().startswith("⚠"), bar.status_text()
    assert "no such words zqxj" in bar.status_text()
    assert viewer.textCursor().position() == where, "a miss moved the view"
    dialog.deleteLater()


def test_ctrl_f_puts_the_cursor_in_the_find_box(qapp: QApplication) -> None:
    """The find box is reachable from the keyboard: Ctrl+F, not a mouse."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    dialog = HelpDialog()
    dialog.show()
    qapp.processEvents()
    dialog._viewer.setFocus()
    qapp.processEvents()
    QTest.keyClick(dialog, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    qapp.processEvents()
    assert dialog._find_bar._field.hasFocus()
    dialog.close()
    dialog.deleteLater()


def test_contents_skip_code_and_sub_headings() -> None:
    """Only ``## `` headings outside fenced code are sections."""
    from platterpus.ui import guide_navigation

    text = "# T\n\nintro\n\n## One\n\n### Sub\n\n```\n## not a heading\n```\n\n## Two\n"
    assert guide_navigation.guide_headings(text) == ["One", "Two"]
    out = guide_navigation.with_contents(text)
    assert out.index("**Contents**") < out.index("## One")
    assert "- [One](#section-1)" in out and "- [Two](#section-2)" in out
    assert guide_navigation.with_contents("no headings") == "no headings"
