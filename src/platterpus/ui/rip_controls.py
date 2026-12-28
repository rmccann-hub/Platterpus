"""Rip controls widget — Start / Cancel / Force stop buttons, and the Rip menu's Start.

On Start click, assembles a `RipParameters` from the current state and
emits `rip_requested(params)`. On Cancel, emits `cancel_requested`.

State (drive, release_id, unknown flag) is pushed in from the main
window via setter methods rather than queried from sibling widgets,
so this widget stays decoupled and easy to unit-test.

The Start button enables only when the minimum required state is
present: a drive AND a release_id (or just a drive when the user has
opted into unknown-album mode). Cancel is only enabled while a rip
is active.

**Stop this track** (TASKS R49; cyanrip ``.39`` rebuilt's ``--stop-track-file``)
stops reading the track the ripper is on and goes on to the next one, EAC's way of
giving up on one track: cyanrip keeps a whole read if it has one, or leaves the
track unripped. It emits ``stop_track_requested``; the window writes the request
off the GUI thread (``ui/main_window_stop_track.py``). It is enabled only while a
rip is reading a track on a build that takes the option, and greyed out otherwise
with the reason on its tooltip and its accessible description.

The menu bar's **Rip → Start rip** (Ctrl+R) is a second door to the same Start
button, not a second implementation: `bind_start_action` gives the menu's action
the button's enabled state, from the one computation in `_refresh_button_state`,
and its trigger presses the button. See that method for why it is built that way.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Final

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from platterpus import stop_track
from platterpus.config import Config
from platterpus.ui.accessibility import COMMIT_HEIGHT_PX
from platterpus.ui.plain_text import plain_tooltip
from platterpus.workers.rip_worker import RipParameters

log = logging.getLogger(__name__)

#: The keyboard shortcut that starts a rip, shown beside **Rip → Start rip**.
#:
#: **Why Ctrl+R, and why not a single key.** EAC users reach for an accelerator
#: (UX review of 0.7.127, A2: only Alt+S, the button's mnemonic, started a rip).
#: A shortcut that is a bare character would fire while a speech-input user is
#: dictating (WCAG 2.1.4, `tests/test_accessibility_standards.py`), so it carries
#: Ctrl. Qt has no `QKeySequence.StandardKey` for "start the main job", so this is
#: a literal rather than a platform lookup; nothing else in the window binds
#: Ctrl+R (Quit Ctrl+Q, Settings Ctrl+comma, the User Guide F1), which
#: `tests/test_ui_rip_menu.py` checks on the built window rather than here.
START_RIP_SHORTCUT: Final[str] = "Ctrl+R"


class RipControls(QWidget):
    """Start / Cancel button pair plus the RipParameters assembly."""

    rip_requested = Signal(object)  # carries a RipParameters
    cancel_requested = Signal()
    force_stop_requested = Signal()  # drastic stop: eject + kill reader
    stop_track_requested = Signal()  # stop reading the current track, go on

    def __init__(
        self,
        config: Config,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config: Config = config
        self._drive: str = ""
        self._release_id: str = ""
        self._unknown_mode: bool = False
        self._rip_active: bool = False
        self._scan_active: bool = False
        # Whether a cancel of the running rip has been asked for, by any route
        # (the window's `_on_rip_cancel` says so through `set_cancel_requested`).
        self._cancel_requested: bool = False
        # The menu bar's Rip → Start rip, once the window hands it over
        # (`bind_start_action`). None until then, and in a test that builds
        # these controls on their own.
        self._start_action: QAction | None = None
        # *Stop this track*: the track the ripper is reading (0: none named yet)
        # and why the control cannot work, "" when it can (`set_stop_track`).
        self._stop_track_number: int = 0
        self._stop_track_why_not: str = stop_track.NOT_THIS_BUILD

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch(1)

        # "&" marks each button's Alt+<letter> mnemonic (keyboard reachability,
        # gap #4) — letters chosen to stay unique across the main window
        # (menus hold F/T/H; "F&orce stop" avoids the &File collision).
        self._start_button: QPushButton = QPushButton("&Start rip", self)
        self._cancel_button: QPushButton = QPushButton("&Cancel", self)
        # Force stop is the drastic escalation: kill the in-container reader for
        # when the drive keeps spinning. Shown during a rip only once a cancel
        # has been asked for (Cancel left it spinning → eject + kill), and during
        # a disc scan (a stuck TOC read wedges the drive too → free it without
        # ejecting, so the disc stays in for a Rescan). `_refresh_button_state`
        # says why it is hidden the rest of the time.
        self._force_stop_button: QPushButton = QPushButton("F&orce stop", self)
        self.set_force_stop_keeps(False)
        # Beside Cancel, because it is the gentler stop: one track, and the rip
        # goes on. Alt+K ("trac&k"): S, C and O are taken here, F, T and H by the
        # menus.
        self._stop_track_button: QPushButton = QPushButton("Stop this trac&k", self)

        # ALL THREE COMMIT, so all three are 44 px tall (WCAG 2.2 AA 2.5.8;
        # `CLAUDE.md` accessibility rule 3; TASKS R224). Start begins a rip the
        # moment it is pressed, Cancel stops one, and Force stop kills the
        # reader: none of them asks first. They had no height at all until
        # 2026-12-05, so they were the platform's default (about 30 px under
        # Breeze), the smallest targets for the biggest actions in the window. A
        # MINIMUM, not a fixed size, so a larger system font still grows them.
        # Stop this track commits too (nothing asks first), so it is 44 px as well.
        for commit_button in (
            self._start_button,
            self._cancel_button,
            self._stop_track_button,
            self._force_stop_button,
        ):
            commit_button.setMinimumHeight(COMMIT_HEIGHT_PX)

        self._start_button.clicked.connect(self._on_start)
        self._cancel_button.clicked.connect(self._on_cancel)
        self._force_stop_button.clicked.connect(self._on_force_stop)
        self._stop_track_button.clicked.connect(self._on_stop_track)

        layout.addWidget(self._start_button)
        layout.addWidget(self._cancel_button)
        layout.addWidget(self._stop_track_button)
        layout.addWidget(self._force_stop_button)

        self._refresh_button_state()

    # --- Setters (called by main window) ------------------------------------

    def set_config(self, config: Config) -> None:
        """Replace the Config used to assemble rip parameters.

        The main window calls this after the user saves Settings so the
        next rip reflects the edited output dir, templates, and the
        Continue-on-CD-R toggle. Without it the widget would keep using
        the Config it was constructed with.
        """
        self._config = config

    def set_drive(self, device: str) -> None:
        self._drive = device or ""
        self._refresh_button_state()

    def set_release_id(self, mbid: str) -> None:
        self._release_id = mbid or ""
        self._refresh_button_state()

    def set_unknown_mode(self, unknown: bool) -> None:
        self._unknown_mode = bool(unknown)
        self._refresh_button_state()

    def set_rip_active(self, active: bool) -> None:
        """Toggle button states during a rip.

        Active rip: Start disabled, Cancel enabled.
        Idle:       Start enabled (if can_start), Cancel disabled.
        """
        self._rip_active = bool(active)
        # A rip starting or ending is a new state of the drive: whatever cancel
        # was asked for belonged to the rip before.
        self._cancel_requested = False
        # And whatever track it was reading: the next rip names its own, and its
        # stop file is its own (`stop_track.py`).
        self._stop_track_number = 0
        self._stop_track_why_not = stop_track.NOT_THIS_BUILD
        self._refresh_button_state()

    def set_stop_track(self, number: int, why_not: str) -> None:
        """What *Stop this track* would stop, and why it cannot (``""``: it can).

        Called by the window as the rip names each track and as each pass is
        handed (or not) the rip's stop file. The button is enabled only while a
        rip is active, a track is named and ``why_not`` is empty.
        """
        self._stop_track_number = (
            number if isinstance(number, int) and number > 0 else 0
        )
        self._stop_track_why_not = why_not if isinstance(why_not, str) else ""
        self._refresh_button_state()

    def stop_track_number(self) -> int:
        """The track *Stop this track* names now; 0 when it names none."""
        return self._stop_track_number if self._stop_track_button.isEnabled() else 0

    def stop_track_why_not(self) -> str:
        """Why *Stop this track* is greyed out now; "" when it is enabled."""
        if self._stop_track_button.isEnabled():
            return ""
        return self._stop_track_button.accessibleDescription()

    def set_force_stop_keeps(self, keeps_finished: bool) -> None:
        """Say on the button what it costs with the installed ripper (TASKS R513).

        False until the window knows the build: the greater cost is the safe one.
        """
        cost = (
            "the finished tracks stay and the one it is working on is lost."
            if keeps_finished
            else "every audio file it made can then be empty, also those of "
            "finished tracks."
        )
        self._force_stop_button.setToolTip(
            plain_tooltip(
                "Stop the drive if it keeps spinning — after Cancel during a rip, "
                f"or if a disc scan gets stuck. In a rip, {cost}"
            )
        )

    def set_cancel_requested(self, requested: bool) -> None:
        """A cancel of the running rip was asked for; offer Force stop from now.

        Called by the window from `_on_rip_cancel`, which every cancel route goes
        through (the button, a disc taken out, a script), once the post-cancel
        countdown is armed. Cleared by `set_rip_active`.
        """
        self._cancel_requested = bool(requested)
        self._refresh_button_state()

    def set_scan_active(self, active: bool) -> None:
        """Toggle Start + Force-stop state during a disc scan.

        A scan holds the drive (the in-container TOC reader keeps the device
        open), so Start MUST be locked while one is in flight — starting a rip
        then would contend with the probe for the same device, and the scan/MB
        completion would pop a modal over an already-rip-locked UI (#37). A scan
        also enables Force-stop (a stuck TOC read can wedge the drive). Cancel is
        unaffected — there's no rip to cancel during a scan.
        """
        self._scan_active = bool(active)
        self._refresh_button_state()

    def bind_start_action(self, action: QAction) -> None:
        """Make ``action`` (Rip → Start rip) a second door to the Start button.

        **One predicate, two doors.** The action's enabled state and tooltip are
        set in `_refresh_button_state`, from the same ``can_start`` value as the
        button's, in the same call, so the menu item can never offer a rip the
        button refuses. Its trigger presses the button rather than calling the
        rip code itself, so a click, Alt+S and Ctrl+R all run one handler.

        The shortcut is set here, beside the button it stands for, and checked:
        an empty sequence would be a menu item that silently lost its key, the
        failure `main_window.standard_shortcut` exists for (CLAUDE.md rule #11).
        """
        sequence = QKeySequence(START_RIP_SHORTCUT)
        if sequence.isEmpty():
            log.warning(
                "Qt parsed the Start rip shortcut %r as empty; Rip → Start rip "
                "and Alt+S still start a rip",
                START_RIP_SHORTCUT,
            )
        action.setShortcut(sequence)
        action.triggered.connect(self._on_start_action)
        self._start_action = action
        self._refresh_button_state()

    # --- Read-back ----------------------------------------------------------

    def can_start(self) -> bool:
        """Return whether the Start button is currently enabled."""
        return self._start_button.isEnabled()

    def press_start(self) -> bool:
        """Press Start rip as a person would; True when it was enabled.

        Rip on insert's door (TASKS R214): the same handler as a click, Alt+S and
        Ctrl+R, so an automatic rip is the rip Start would have started, with
        the same settings and the same checks.
        """
        enabled = self.can_start()
        self._on_start_action()
        return enabled

    def is_unknown_mode(self) -> bool:
        """Whether unknown-album mode is currently set.

        Used by the main window to guard against re-prompting the
        Unknown Album dialog when the user has already accepted it
        once in the current session.
        """
        return self._unknown_mode

    # --- Internals ----------------------------------------------------------

    def _refresh_button_state(self) -> None:
        # Start is locked during a rip AND during a disc scan (the scan holds the
        # drive; starting a rip then would contend for the device — #37).
        can_start = (
            (not self._rip_active)
            and (not self._scan_active)
            and self._has_minimum_state()
        )
        self._start_button.setEnabled(can_start)
        # A disabled button with no explanation reads as "broken" — say *why*
        # it's greyed out (and what to do) so the user is never left guessing.
        tooltip = self._start_tooltip()
        self._start_button.setToolTip(plain_tooltip(tooltip))
        # The menu's Start rip follows the button from the SAME value, here, so
        # the two can never disagree (`bind_start_action`).
        if self._start_action is not None:
            self._start_action.setEnabled(can_start)
            self._start_action.setToolTip(plain_tooltip(tooltip))
        self._cancel_button.setEnabled(self._rip_active)
        # FORCE STOP IS SHOWN ONLY WHERE IT IS THE NEXT STEP (UX review M4).
        #
        # It used to sit beside Cancel, at the same weight, for the whole of every
        # rip, which made the drastic action (eject + kill the reader, and the
        # rip's log loses its footer) as easy to reach as the ordinary one. It
        # exists because a drive can hang where Cancel's signal does not reach the
        # in-container reader (CLAUDE.md rule #9; `drive_control`), and that is
        # only known AFTER Cancel: the window then arms a countdown and says
        # "… or hit Force stop". So during a rip it appears once a cancel has
        # been asked for, and stays for the rest of that rip (after the
        # countdown the status still offers it, for a reader finishing a slow
        # read).
        #
        # **Where it must stay, because it is the only way out.** A disc SCAN has
        # no Cancel: a stuck table-of-contents read can be freed only by Force
        # stop, so it is shown for the whole scan, as before. During a rip,
        # Cancel is enabled whenever Force stop used to be (both followed
        # `_rip_active`), and pressing it always reveals Force stop, so no state
        # loses its escape. Hidden is also disabled, so its Alt+O cannot fire.
        offered = self._scan_active or (self._rip_active and self._cancel_requested)
        self._force_stop_button.setVisible(offered)
        self._force_stop_button.setEnabled(offered)
        self._refresh_stop_track()

    def _refresh_stop_track(self) -> None:
        """Stop this track: enabled with what it stops, or greyed out with why.

        The reason is on the tooltip AND the accessible description, so a person
        who cannot hover still hears it (status is never colour, or greyness,
        alone). Text set as plain text: it carries no inbound text, but every
        tooltip here is plain (`plain_tooltip`).
        """
        if not self._rip_active:
            why = stop_track.NOT_RIPPING
        elif self._cancel_requested:
            why = "The rip is being cancelled."
        elif self._stop_track_why_not:
            why = self._stop_track_why_not
        elif not self._stop_track_number:
            why = stop_track.NO_TRACK_YET
        else:
            why = ""
        number = self._stop_track_number
        text = (
            f"Stop reading track {number} and go on to the next track: cyanrip "
            "keeps a whole read of it if it has one, or leaves it unripped. "
            "Cancel stops the whole rip."
            if not why
            else why
        )
        self._stop_track_button.setEnabled(not why)
        self._stop_track_button.setToolTip(plain_tooltip(text))
        self._stop_track_button.setAccessibleDescription(text)

    def _has_minimum_state(self) -> bool:
        if not self._drive:
            return False
        if self._unknown_mode:
            return True
        return bool(self._release_id)

    def _start_tooltip(self) -> str:
        """Explain the Start button's current state.

        When Start is greyed out we say exactly what's missing and how to fix
        it; when it's ready we confirm what a click will do. Mirrors the
        enable rule in `_has_minimum_state` so the two never disagree.
        """
        if self._rip_active:
            return "A rip is already running — use Cancel to stop it."
        if self._scan_active:
            return "Reading the disc… Start will be available once the scan finishes."
        if not self._drive:
            return "Insert a disc and choose a drive above to start a rip."
        if not self._unknown_mode and not self._release_id:
            return (
                "Identify the disc first: pick a MusicBrainz match, or use "
                "Rip → Rip as unknown album… to rip without metadata."
            )
        return f"Start ripping the disc in the selected drive ({START_RIP_SHORTCUT})."

    def _on_start(self) -> None:
        # An unknown disc has a pattern of its own (`_as_unknown_params`, which
        # also picks a free folder).
        if self._unknown_mode:
            track_template = self._config.track_template_unknown
        else:
            track_template = self._config.track_template
        params = RipParameters(
            drive=self._drive,
            release_id=self._release_id,
            output_dir=Path(self._config.output_dir),
            track_template=track_template,
            unknown=self._unknown_mode,
            # EAC parity-gap settings, carried from Settings (KDD-13).
            cover_art=self._config.cover_art,
            max_retries=self._config.max_retries,
            secure_rerip_matches=self._config.secure_rerip_matches,
            secure_rerip_dynamic=self._config.secure_rerip_dynamic,
            rerip_offset_variant=self._config.rerip_offset_variant,
            second_read_without_accuraterip=(
                self._config.second_read_without_accuraterip
            ),
            force_overread=self._config.force_overread,
            prefer_disc_isrc=self._config.prefer_disc_isrc,
            # Adaptive read-speed ladder (0.4.6), carried from Settings.
            read_speed_mode=self._config.read_speed_mode,
            read_speed=self._config.read_speed,
            # No read offset here: it belongs to the DRIVE (one per drive since
            # 2026-11-12), which these controls know only by its device node. The
            # window fills it in at Start from that drive's profile
            # (`_selected_drive_offset`), so the global config value can never
            # reach cyanrip's -s by this route.
            read_offset_override=None,
            output_format=self._config.output_format,
            extra_output_formats=self._config.extra_output_formats,
        )
        self.rip_requested.emit(params)

    def _on_start_action(self) -> None:
        """Rip → Start rip (or Ctrl+R): press the Start button, as Alt+S does.

        **Focus first, and the reason is the track list.** Alt+S, the button's
        mnemonic, moves keyboard focus to the button before clicking it, and
        moving focus out of a track-title cell still being edited is what
        commits the edit. A menu shortcut moves no focus, so without this line
        Ctrl+R pressed while typing a title would start the rip with the title
        as it was before the edit. ``click()`` on a disabled button does
        nothing, which backs up the disabled action.
        """
        self._start_button.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self._start_button.click()

    def _on_cancel(self) -> None:
        self.cancel_requested.emit()

    def _on_force_stop(self) -> None:
        self.force_stop_requested.emit()

    def _on_stop_track(self) -> None:
        self.stop_track_requested.emit()
