"""Change cyanrip build… — the one window for choosing and installing a ripper build.

**Why one window** (the owner, 2026-12-04, TASKS R262: *"if i can download a beta
cyanrip from one button, why do we need two?"*). Setup & Updates had *Check for
cyanrip updates*, which read the fork's published list online, and *Choose a
build…*, which listed the builds built into this Platterpus (approved, under
test, trial). Both ended in the same install. This window lists both: the
built-in builds at once, and the fork's newest published builds once the online
check answers, with the beta tick-box that decides whether a beta is listed.

**It never blocks.** The online check runs on the main window's worker thread
(``request_check``, the same `RipperUpdateWorker` the launch check uses); this
window says "Checking…" and the window hands it the answer
(:meth:`show_published`), or the check's own sentence when it failed.

**It installs nothing itself.** It returns a commit (and, for a published row,
the offer carrying its build options) for `_begin_ripper_install`, the one
install path (Critical rule #6), which builds on `HostSetupWorker`'s thread.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialogButtonBox,
    QLabel,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from platterpus.deps import fork_source, published_builds
from platterpus.deps.ripper_manifest import CHANNEL_BETA, CHANNEL_STABLE
from platterpus.deps.ripper_offer import RipperOffer
from platterpus.ui.accessibility import COMMIT_HEIGHT_PX, announce
from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.ui.dialogs.fit_scroll_area import FitScrollArea
from platterpus.ui.status_colours import SECONDARY_STYLE

if TYPE_CHECKING:
    from collections.abc import Callable

    from platterpus.deps.ripper_manifest import RipperRelease
    from platterpus.user_settings import SettingWrite

#: The window's title, and the Setup & Updates button that opens it, less its
#: "…" and mnemonic: one name for one thing (TASKS R262).
TITLE: str = "Change cyanrip build"

#: The published section's line while the online check runs.
CHECKING: str = "ⓘ Checking which builds the cyanrip fork has published…"


def _plain_label(text: str, parent: QWidget) -> QLabel:
    """A wrapped PlainText label: Qt's AutoText would swallow a ``<`` (rule 12)."""
    label = QLabel(text, parent)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


class RipperPickerDialog(CenteredDialog):
    """Choose a built-in or a published cyanrip build to install.

    The built-in rows are :func:`fork_source.ripper_choices`, the list
    ``--install-ripper list`` prints; the pre-selected one is
    :func:`fork_source.pin_the_rig_should_install`, the predicate the acceptance
    script's abort message uses. Constructed with no callables (a test), it has no
    online check and no beta tick-box saves.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        channel: str = CHANNEL_STABLE,
        save_setting: Callable[[str, object], SettingWrite] | None = None,
        request_check: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self._chosen: str = ""
        self._chosen_offer: RipperOffer | None = None
        self._channel: str = channel
        self._save_setting: Callable[[str, object], SettingWrite] | None = save_setting
        self._request_check: Callable[[], None] | None = request_check
        #: The built-in rows, in `ripper_choices()` order.
        self._buttons: list[tuple[QRadioButton, str]] = []
        #: The published rows the last check listed.
        self._published: list[tuple[QRadioButton, RipperRelease]] = []
        #: Every row's radio button, by commit: what `tests/test_setting_homes.py`
        #: names as one control (they choose a build and store nothing).
        self._build_radios: dict[str, QRadioButton] = {}
        #: The offer the last check answered with, so a published row the check
        #: itself offered keeps everything it decided.
        self._check_offer: RipperOffer | None = None

        root = QVBoxLayout(self)
        # The body scrolls; Install and Cancel do not (a 1080p panel at 200% is
        # 540 px tall, and the reasons are paragraphs; real-user report,
        # 2026-09-23). `FitScrollArea` is invisible whenever the content fits.
        body = QWidget(self)
        self._layout: QVBoxLayout = QVBoxLayout(body)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._body_scroll: FitScrollArea = FitScrollArea(self)
        self._body_scroll.setWidget(body)
        self._body_scroll.setAccessibleName("Available cyanrip builds")
        root.addWidget(self._body_scroll, stretch=1)

        self._layout.addWidget(
            _plain_label(
                "Platterpus builds cyanrip from source inside its container. Pick "
                "the build you want; the install is verified before anything is "
                "replaced, so if the binary does not identify as the build you "
                "asked for, your current ripper keeps working.",
                body,
            )
        )
        self._layout.addWidget(self._heading("Built into this Platterpus", body))
        wanted = fork_source.pin_the_rig_should_install()
        for choice in fork_source.ripper_choices():
            button = self._add_row(
                choice.label, choice.plain, choice.why, choice.pin, body
            )
            if fork_source.same_commit(choice.pin, wanted):
                button.setChecked(True)
            self._buttons.append((button, choice.pin))

        self._layout.addWidget(self._heading("Published by the cyanrip fork", body))
        self._published_status: QLabel = _plain_label("", body)
        self._published_status.setAccessibleName("Published builds check")
        self._layout.addWidget(self._published_status)
        self._published_rows: QVBoxLayout = QVBoxLayout()
        self._layout.addLayout(self._published_rows)
        # Moved here from Setup & Updates (TASKS R262): it decides what this
        # window lists, so it lives beside the list (`ui/setting_homes.py`).
        self._beta_check: QCheckBox = QCheckBox(
            "Offer &beta (pre-release) cyanrip builds", body
        )
        self._beta_check.setChecked(channel == CHANNEL_BETA)
        self._beta_check.setToolTip(
            "ON: the fork's newest beta build is listed too. OFF (default): only "
            "its newest stable build.\n\nThis tick-box installs nothing. Saved as "
            "soon as you click it. Leave this off unless you are testing."
        )
        self._beta_check.toggled.connect(self._on_beta_toggled)
        self._layout.addWidget(self._beta_check)
        self._settings_status: QLabel = _plain_label("", body)
        self._layout.addWidget(self._settings_status)

        # Said once, not per row: every rip with a build no round approved
        # records its ripper as not yet approved (the glossary's words), and
        # that is the record being honest.
        self._layout.addWidget(
            _plain_label(
                "Every rip made with a build no handshake round has approved "
                "records its ripper as not yet approved. That is correct, not a "
                "fault — it is what a test session exists to change.",
                body,
            )
        )

        box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        install = box.button(QDialogButtonBox.StandardButton.Ok)
        install.setText("&Install")
        install.setMinimumHeight(COMMIT_HEIGHT_PX)
        install.setAccessibleName("Install the selected cyanrip build")
        box.accepted.connect(self._accept_choice)
        box.rejected.connect(self.reject)
        root.addWidget(box)

        self._published_status.setText(
            CHECKING if request_check is not None else "ⓘ Not checked."
        )

    def _heading(self, text: str, parent: QWidget) -> QLabel:
        label = _plain_label(text, parent)
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        return label

    def _add_row(
        self,
        label: str,
        plain: str,
        why: str,
        pin: str,
        parent: QWidget,
        into: QVBoxLayout | None = None,
    ) -> QRadioButton:
        """One choice: its radio button and, indented under it, what it is.

        ``plain`` is the build's one plain first sentence; ``why`` is its record
        (the round, the release, what changed), shown under it on a *Details*
        line (TASKS R306, the owner's word of 2026-12-09): the record used to be
        the description, and its first words were "both projects approved it in
        handshake round 44".
        """
        layout = into if into is not None else self._layout
        button = QRadioButton(label, parent)
        button.setMinimumHeight(COMMIT_HEIGHT_PX)
        # The plain sentence too: the identity alone has none of the standing,
        # and the standing is the whole decision for a screen-reader user.
        button.setAccessibleName(f"{label} — {plain}")
        layout.addWidget(button)
        reason = _plain_label(plain, parent)
        reason.setContentsMargins(28, 0, 0, 0)
        layout.addWidget(reason)
        details = _plain_label(f"Details: {why}", parent)
        details.setContentsMargins(28, 0, 0, 8)
        details.setStyleSheet(SECONDARY_STYLE)
        details.setAccessibleDescription(why)
        layout.addWidget(details)
        self._build_radios[pin] = button
        return button

    # --- The online check ----------------------------------------------------

    def start_check(self) -> None:
        """Ask the window for the published builds (off the GUI thread there)."""
        if self._request_check is None:
            return
        self._published_status.setText(CHECKING)
        self._request_check()

    def show_published(self, offer: object) -> None:
        """The check answered: list its published rows, or say why there are none.

        An answer for a channel other than the one now ticked (the box changed
        while it was out) is not shown; the check is asked again.
        """
        if not isinstance(offer, RipperOffer):
            return
        if offer.channel != self._channel:
            self.start_check()
            return
        self._check_offer = offer
        self._clear_published()
        parent = self._body_scroll.widget() or self
        for row in offer.published:
            if any(fork_source.same_commit(row.commit, p) for _b, p in self._buttons):
                continue  # already a built-in row; one build, one row
            button = self._add_row(
                published_builds.row_label(row),
                published_builds.row_plain(row),
                published_builds.row_why(row),
                row.commit,
                parent,
                self._published_rows,
            )
            self._published.append((button, row))
        listed = "" if offer.published else "\n\nNo published build to list."
        self._published_status.setText(f"{offer.detail}{listed}")
        announce(self._published_status, self._published_status.text())
        self._fit_content_to_screen()

    def _clear_published(self) -> None:
        while self._published_rows.count():
            item = self._published_rows.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        for _button, row in self._published:
            self._build_radios.pop(row.commit, None)
        self._published = []

    def _on_beta_toggled(self, beta: bool) -> None:
        """Save the channel, then list what it offers."""
        if self._save_setting is None:
            return
        result = self._save_setting(
            "ripper_channel", CHANNEL_BETA if beta else CHANNEL_STABLE
        )
        if not result.applied:
            self._beta_check.blockSignals(True)
            self._beta_check.setChecked(not beta)
            self._beta_check.blockSignals(False)
            self._settings_status.setText(f"⚠ Not changed: {result.message}")
            return
        self._channel = CHANNEL_BETA if beta else CHANNEL_STABLE
        what = "beta and stable" if beta else "only stable"
        self._settings_status.setText(
            f"✓ Saved: {what} cyanrip builds will be offered. {result.message}"
        )
        self.start_check()

    # --- The answer ----------------------------------------------------------

    def _accept_choice(self) -> None:
        """Record the checked row, then accept (one source of truth: the buttons)."""
        for button, pin in self._buttons:
            if button.isChecked():
                self._chosen, self._chosen_offer = pin, None
        for button, row in self._published:
            if button.isChecked():
                self._chosen = row.commit
                self._chosen_offer = published_builds.offer_for_row(
                    row, self._check_offer
                )
        self.accept()

    def chosen_pin(self) -> str:
        """The commit chosen, or ``""`` if cancelled: then nothing is installed."""
        return self._chosen

    def chosen_offer(self) -> RipperOffer | None:
        """For a published row, the offer carrying its build options; else None."""
        return self._chosen_offer
