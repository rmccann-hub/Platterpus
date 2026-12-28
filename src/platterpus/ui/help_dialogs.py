"""Help-menu dialogs: About (version + environment) and User Guide.

Both are thin read-only viewers built on `QTextBrowser` so links are clickable
and the (Markdown) content renders nicely. They construct off whatever is
available without doing any I/O that could block the UI — the About box reports
*configured* paths and interpreter/Qt versions, and deliberately does NOT shell
out to the ripper (which would mean entering the container and could stall).
"""

from __future__ import annotations

import platform
from collections.abc import Callable

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtCore import Qt, qVersion
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from platterpus import (
    __version__,
    build_info,
    export_redaction,
    help_content,
    ripper_standing,
)
from platterpus.build_info import build_fingerprint
from platterpus.deps import build_notes
from platterpus.deps import manager as dep_manager
from platterpus.paths import (
    CONFIG_PATH,
    CYANRIP_BINARY_DEFAULT,
    LOG_PATH,
    OUTPUT_DIR,
    PROBLEM_LOG_PATH,
)
from platterpus.report_types import ComponentInventory
from platterpus.ui import guide_navigation
from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.ui.dialogs.fit_scroll_area import DocumentSizedBrowser

#: About's width; its height comes from the content, through the fit (R283).
#: 1,040 with the logo beside the text: a real install's page (Setup, every tool,
#: a build under test) needs 1,006 of the 1,036 px a 1,100 px screen allows. At 720,
#: under the logo, it scrolled by 128 px (both measured 2026-12-28).
ABOUT_WIDTH_PX: int = 1040


def _markdown_viewer(
    parent: QWidget | None,
    markdown: str,
    accessible_name: str,
    view_class: type[QTextBrowser] = QTextBrowser,
) -> QTextBrowser:
    """A read-only, link-clickable Markdown view.

    `accessible_name` names the document for screen readers (an anonymous
    QTextBrowser reads as just "text"). Links are keyboard-followable out of
    the box — QTextBrowser's default interaction flags include
    LinksAccessibleByKeyboard (Tab cycles the links, Enter opens).
    ``view_class`` is the view to build (About's asks for its height, R283).
    """
    view = view_class(parent)
    view.setOpenExternalLinks(True)  # open repo/issue links in the browser
    view.setAccessibleName(accessible_name)
    view.setMarkdown(markdown)
    return view


def _markdown_literal(text: str) -> str:
    """``text`` escaped so Markdown shows every character as written.

    CommonMark reads a backslash before any ASCII punctuation as that character, so
    escaping all of it is exact. For sentences quoting a dependency's own output.
    """
    return "".join(
        f"\\{ch}" if ch.isascii() and not ch.isalnum() and not ch.isspace() else ch
        for ch in text
    )


class AboutDialog(CenteredDialog):
    """Version number, every component's version, and support info (Help → About).

    **Every component, with when it was measured.** The versions are the same
    inventory Diagnostics, the rip report and the acceptance bundle carry
    (`build_info.component_inventory`), read from the newest dependency probe and
    never probed here: a probe enters the ripper's container. So the dependency
    versions are shown with their age, and **Check again** runs the app's own
    off-thread dependency check and refreshes this view when it lands.

    ``recheck`` is the window's hook for that: it starts the check and returns a
    function that stops this dialog being told, called when the dialog closes, so
    a check that finishes after the dialog is gone never reaches a deleted widget.
    Without it (a test, or no window) there is no button.

    ``standing`` gives the *Setup* section's lines (TASKS R348): what the last
    dependency check found, whether setup has anything left to do, and the
    selected drive's setup. Setup & Updates showed them beside its buttons until
    it was retired; the buttons are menu items now and the lines are here, read
    again when the dialog opens and after Check again.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        recheck: Callable[[Callable[[], None]], Callable[[], None]] | None = None,
        standing: Callable[[], list[tuple[str, str]]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("About Platterpus")
        self._standing: Callable[[], list[tuple[str, str]]] | None = standing
        # The width only: the fit sizes the height from the content (R283).
        self.resize(ABOUT_WIDTH_PX, 1)

        layout = QVBoxLayout(self)
        # The logo, beside the text: above it, it took 100 px of the height the text
        # needs. Best-effort — if it can't be loaded we just skip the image.
        body = QHBoxLayout()
        layout.addLayout(body)
        from platterpus.app_icon import logo_pixmap

        pixmap = logo_pixmap(96)
        if pixmap is not None:
            logo = QLabel(self)
            # A picture and no text, so the format changes nothing today. Stated
            # anyway: every label built without a literal states its format
            # (tests/test_labels_state_their_text_format.py), and an exemption
            # list is how a sweep stops enforcing anything.
            logo.setTextFormat(Qt.TextFormat.PlainText)
            logo.setPixmap(pixmap)  # type: ignore[arg-type]
            body.addWidget(logo, 0, Qt.AlignmentFlag.AlignTop)
        self._viewer: QTextBrowser = _markdown_viewer(
            self,
            self._build_markdown(standing_rows=self._standing_rows()),
            "About Platterpus details",
            DocumentSizedBrowser,
        )
        body.addWidget(self._viewer, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        self._recheck = recheck
        self._stop_listening: Callable[[], None] | None = None
        self._recheck_button: QPushButton | None = None
        if recheck is not None:
            self._recheck_button = buttons.addButton(
                "Check &again", QDialogButtonBox.ButtonRole.ActionRole
            )
            self._recheck_button.setToolTip(
                "Measure every dependency's version again, in the background, and "
                "update this list when it finishes."
            )
            self._recheck_button.clicked.connect(self._on_recheck)
            self.finished.connect(self._forget_recheck)
        layout.addWidget(buttons)

    def _on_recheck(self) -> None:
        """Start the app's dependency check; the list refreshes when it lands."""
        if self._recheck is None or self._recheck_button is None:
            return
        self._recheck_button.setEnabled(False)
        self._recheck_button.setText("Checking…")
        self._forget_recheck()
        self._stop_listening = self._recheck(self._on_recheck_done)

    def _on_recheck_done(self) -> None:
        """The check landed: show the new versions and their new age."""
        self._stop_listening = None
        self.refresh_setup()
        if self._recheck_button is not None:
            self._recheck_button.setText("Check &again")
            self._recheck_button.setEnabled(True)

    def refresh_setup(self) -> None:
        """Re-read the install's standing and show it, while the window is open.

        About stays open beside everything else (TASKS R348), so a drive set up,
        an offset saved or a dependency check that lands while it is open
        changes what its *Setup* section must say; the window calls this then.
        """
        self._viewer.setMarkdown(
            self._build_markdown(standing_rows=self._standing_rows())
        )

    def _forget_recheck(self) -> None:
        if self._stop_listening is not None:
            self._stop_listening()
            self._stop_listening = None

    def _standing_rows(self) -> list[tuple[str, str]]:
        """The window's Setup lines now, or none without a window (a test)."""
        return self._standing() if self._standing is not None else []

    @staticmethod
    def _standing_markdown(rows: list[tuple[str, str]]) -> str:
        """The Setup section: one line each, its own words escaped (R348)."""
        if not rows:
            return ""
        lines = "".join(
            f"- **{label}:** {_markdown_literal(text)}\n" for label, text in rows
        )
        return f"### Setup\n{lines}\n"

    @staticmethod
    def _ripper_markdown(banner: str | None) -> str:
        """What the installed ripper build is, and what that means for the rips.

        Words from :mod:`platterpus.ripper_standing`, whose verdict is the check each
        rip records (the maintainer's ask, 2026-09-28). Escaped, because the installed
        line quotes the ripper's own text, which must not be read as Markdown.
        """
        # A build's record sits under it as a "Details" line (TASKS R306), so its
        # plain sentence is what is read first.
        rows = "".join(
            f"  - *Details:* {_markdown_literal(text)}\n"
            if label == "Details"
            else f"- **{label}:** {_markdown_literal(text)}\n"
            for label, text in ripper_standing.about_lines(banner)
        )
        return (
            f"### Ripper\n{rows}\n"
            f"*{_markdown_literal(ripper_standing.HOW_TO_READ)}*\n\n"
        )

    @staticmethod
    def _components_markdown(
        inventory: ComponentInventory,
        unchecked_note: str = "",
    ) -> str:
        """The dependency rows, each with a text marker, never colour alone.

        ``unchecked_note`` is `deps.manager.describe_unchecked` of the same report:
        the tools a check that stopped part-way never reached. They are in neither
        list the inventory carries, so without the note this view is a silently
        shorter list that reads as the whole machine. It is passed beside the
        inventory rather than added to it because the inventory is also the
        acceptance bundle's ``components`` file, which crosses the handshake seam:
        a new key there is a shape change that has to be declared in a lap first.

        Each row shows the tool's own version text where the inventory has it
        (``version_text``, e.g. ``0.9.4-rc2+platterpus.18``) and the parsed
        ``version`` otherwise. It is read from the inventory, the same key the
        bundle's ``COMPONENTS.json`` carries, so this view and that file cannot
        name one binary two ways. (It used to arrive here beside the inventory as
        ``full_versions``, until the key was declared to the fork in round 30 lap 4,
        S43.)
        """
        deps = inventory["dependencies"]
        age = build_info.describe_measured_at(inventory["dependencies_measured_at"])
        note = f"- ⚠ {unchecked_note}\n" if unchecked_note else ""
        if deps is None:
            return (
                f"### Dependencies\n- {age}. The check runs at launch; "
                "**Check again** runs it now.\n\n"
            )
        rows = []
        for name in sorted(deps):
            entry = deps[name]
            if entry["present"] and entry["min_version_met"]:
                mark = "✓"
            elif entry["present"]:
                mark = "⚠ below the minimum version"
            else:
                mark = "⚠ missing"
            own = entry["version_text"] or ""
            version = (
                f"`{own.replace('`', '')}`"
                if own
                else _markdown_literal(entry["version"] or "version not reported")
            )
            where = f" — `{entry['location']}`" if entry["location"] else ""
            rows.append(f"- {name}: {version} {mark}{where}")
        listed = "\n".join(rows) + "\n" if rows else ""
        return f"### Dependencies ({age})\n{listed}{note}\n"

    @staticmethod
    def _build_markdown(
        inventory: ComponentInventory | None = None,
        unchecked_note: str = "",
        ripper_banner: str | None = None,
        standing_rows: list[tuple[str, str]] | None = None,
    ) -> str:
        if inventory is None:
            # One read of the store, so the rows, the note and the ripper section
            # all describe one report.
            report = dep_manager.latest_report()
            inventory = build_info.component_inventory(report)
            unchecked_note = dep_manager.describe_unchecked(report)
            ripper_banner = build_notes.ripper_banner(report)
        lit = _markdown_literal  # outside text, shown as written (R87)
        page = (
            f"# Platterpus\n\n"
            f"**Version {inventory['app']}**\n\n"
            f"{help_content.TAGLINE}\n\n"
            f"### Environment\n"
            f"- Build: {lit(inventory['build'])}\n"
            f"- Python: {lit(inventory['python'] or platform.python_version())}\n"
            f"- Qt: {lit(inventory['qt'] or qVersion())}\n"
            f"- PySide6: {lit(inventory['pyside6'] or PYSIDE_VERSION)}\n"
            f"- Platform: {lit(inventory['platform'] or platform.platform())}\n\n"
            + AboutDialog._standing_markdown(standing_rows or [])
            + AboutDialog._components_markdown(inventory, unchecked_note)
            + AboutDialog._ripper_markdown(ripper_banner)
            + f"### Paths\n"
            f"- Config: `{CONFIG_PATH}`\n"
            f"- Log: `{LOG_PATH}`\n"
            f"- Problems and crashes: `{PROBLEM_LOG_PATH}`\n"
            f"- Copies of both logs, and the files to send: `{OUTPUT_DIR}`\n"
            f"- cyanrip binary: `{CYANRIP_BINARY_DEFAULT}`\n\n"
            f"### Project\n"
            f"- [Source & releases]({help_content.REPO_URL})\n"
            f"- [Report an issue]({help_content.ISSUES_URL})\n"
            f"- License: {help_content.LICENSE_NAME}\n"
        )
        # People copy this page into a problem report, and a home folder carries the
        # person's name, so it is written `~`, as in every file we export (R426).
        homes = export_redaction.this_machines_homes()
        return export_redaction.redact_text(page, homes=homes)[0]


class HelpDialog(CenteredDialog):
    """The user guide, on Help → User Guide, with a contents list and a find box.

    The contents list and the find box are TASKS R291 (gap G18); how each works,
    and why a link finds its heading by position, is in ``ui/guide_navigation``.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Platterpus — User Guide")
        self.resize(720, 580)

        layout = QVBoxLayout(self)
        markdown = guide_navigation.with_contents(self._guide_markdown())
        self._viewer: QTextBrowser = _markdown_viewer(
            self, markdown, "User Guide content"
        )
        # Name the headings the contents list links to (they have no anchors).
        guide_navigation.anchor_the_contents(self._viewer, markdown)
        self._find_bar: guide_navigation.GuideFindBar = guide_navigation.GuideFindBar(
            self._viewer, self
        )
        layout.addWidget(self._find_bar)
        layout.addWidget(self._viewer)
        # Ctrl+F puts the cursor in the find box.
        find_key = QShortcut(guide_navigation.find_key(), self)
        find_key.activated.connect(self._find_bar.focus_field)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

    @staticmethod
    def _guide_markdown() -> str:
        """The user guide with a version footer stamped in at render time.

        The version is read live from ``__version__`` (not a hardcoded string in
        the guide text) so it always matches the app you're running and can never
        go stale — the same reason the About dialog shows the version dynamically.
        This is the user-facing counterpart to the docs' "Last updated for vX.Y.Z"
        stamps: the in-app guide is read where git history isn't visible, so a
        visible version is a real currency signal.

        ``user_guide()``, never the raw ``USER_GUIDE`` constant: the same
        render-time reasoning applies to the guide's command examples, which name
        *this* install rather than a program name that exists on one channel only.
        """
        return (
            f"{help_content.user_guide()}\n\n---\n\n"
            f"*User Guide for **Platterpus v{__version__}** "
            f"(build {build_fingerprint()}).*\n"
        )
