"""Main window — composes the entire GUI.

Lays out the widgets in the order the brief specifies (drive picker →
disc info → track table → rip controls → progress) and wires worker
signals into widget slots.

This module is the only place that knows about ALL the pieces — every
other module is either a pure widget or a pure adapter. The signal
graph is documented inline.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QMainWindow,
    # Kept importable here: tests patch `platterpus.ui.main_window.QMessageBox`
    # by path, and the class is shared, so the patch reaches every mixin.
    QMessageBox,
    QScrollArea,
    QSplitter,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from platterpus import __version__
from platterpus.adapters import cover_art
from platterpus.adapters.accuraterip_offsets import OffsetDatabase
from platterpus.adapters.ctdb_client import CTDBClient, CtdbHttpImpl
from platterpus.adapters.metaflac import MetaflacAdapter
from platterpus.adapters.musicbrainz_client import (
    MusicBrainzClient,
    ReleaseDetail,
    ReleaseSummary,
)
from platterpus.adapters.rip_backend import (
    DiscInfo,
    RipBackend,
)
from platterpus.cancel_cause import CancelCause
from platterpus.config import Config
from platterpus.deps.manager import DependencyManager
from platterpus.disc_probe_retry import DiscReadRetries
from platterpus.drive_profile_store import DriveProfileStore
from platterpus.parsers.rip_log import RereadAgreement
from platterpus.read_speed_ladder import SpeedAttempt
from platterpus.report_types import EtaSampleBlock, RetriedTrackBlock, TimingBlock
from platterpus.ui.dialogs.quiet_presentation import bring_to_front
from platterpus.ui.disc_info_panel import DiscInfoPanel
from platterpus.ui.drive_picker import DrivePicker
from platterpus.ui.getting_started_dialog import GettingStartedDialog
from platterpus.ui.main_window_cache_check import CacheCheckMixin
from platterpus.ui.main_window_cover import CoverPreviewMixin
from platterpus.ui.main_window_cover_again import CoverAgainMixin
from platterpus.ui.main_window_ctdb_repair import CtdbRepairMixin
from platterpus.ui.main_window_deps import DependencyMixin
from platterpus.ui.main_window_disc_return import DiscReturnMixin, ParkedDisc
from platterpus.ui.main_window_drive import DriveMixin
from platterpus.ui.main_window_drive_gone import DriveGoneMixin
from platterpus.ui.main_window_drive_report import DriveReportMixin
from platterpus.ui.main_window_drive_review import DriveReviewMixin
from platterpus.ui.main_window_find_release import FindReleaseMixin
from platterpus.ui.main_window_helpers import FinishedLine

# fidelity_summary / friendly_disc_scan_error are re-exported
# for the test-facing API (`from ...main_window import _fidelity_summary`); their
# callers now live in the mixins, so they're intentionally unused *in this module*.
from platterpus.ui.main_window_helpers import (  # noqa: F401
    fidelity_summary as _fidelity_summary,
)
from platterpus.ui.main_window_helpers import (  # noqa: F401
    friendly_disc_scan_error as _friendly_disc_scan_error,
)
from platterpus.ui.main_window_kernel_link import KernelLinkMixin
from platterpus.ui.main_window_picker import ReleasePickerMixin
from platterpus.ui.main_window_provision import ProvisioningMixin
from platterpus.ui.main_window_rip import RipMixin, _PendingBundle
from platterpus.ui.main_window_rip_on_insert import RipOnInsertMixin
from platterpus.ui.main_window_run_tests import RunTestsMixin
from platterpus.ui.main_window_settings import SettingsMixin
from platterpus.ui.main_window_stop_track import StopTrackMixin
from platterpus.ui.main_window_tags import TagViewMixin
from platterpus.ui.main_window_tray_poll import TrayPollMixin
from platterpus.ui.main_window_update import UpdateMixin
from platterpus.ui.main_window_work_time import WorkTimeMixin
from platterpus.ui.old_rip_dialog import OldRipDialog
from platterpus.ui.post_rip_record import PostRipRecord
from platterpus.ui.release_picker import ReleasePickerDialog
from platterpus.ui.rip_controls import RipControls
from platterpus.ui.rip_progress import RipProgress
from platterpus.ui.track_table import TrackTable
from platterpus.workers.mb_worker import MusicBrainzWorker
from platterpus.workers.rip_worker import RipParameters, RipWorker

log = logging.getLogger(__name__)

# How often the rip liveness watchdog wakes to check for a stalled drive. Cheap
# (it only reads a timestamp), so a few seconds is plenty responsive without
# adding timer noise. The stall *threshold* itself lives with the check logic in
# main_window_rip (_RIP_STALL_THRESHOLD_S).
_RIP_LIVENESS_INTERVAL_MS: int = 5000

# --- Default window geometry and the initial pane split --------------------------
#
# MEASURED, then changed (2026-08-05, from two screenshots the maintainer sent with
# "make sure to keep formatting in mind too"). At the old 960x720 default, on a
# 14-track disc, the track list showed **2 of 14 rows** — the splitter handed it 169
# of 647 px, of which the album-metadata form above the grid takes 84 and the header
# 20, leaving a 65 px viewport at a 30 px row height.
#
# THE STRETCH FACTORS DO NOT DO THIS. Below, the splitter's factors are set 0/2/3, and
# they are inert here: measured at four different factor sets (0/2/3, 0/1/1, 0/3/4,
# 0/5/6) across four window sizes, every combination produced BYTE-IDENTICAL pane
# sizes. Qt distributes by stretch factor only the space left over after each pane's
# sizeHint, and the rip pane's hint (progress bars + AccurateRip table + log view)
# already claims everything — so there is no remainder to distribute. The factors are
# kept because they ARE the mechanism on a style or DPI where the hints do not fill,
# but they are not what balances this window, and a reader who assumes they are will
# tune them and see nothing change.
#
# So two changes, both measured (rows visible on a 14-track disc):
#
#     960x720, hints only ............ 2 / 14      <- shipped through v0.6.4b8
#     1000x860, hints only ........... 5 / 14
#     1000x860 + explicit setSizes ... 7 / 14      <- now
#
# and the rip pane ends at 315 px against 326 before, so this is not taken out of it
# — the extra comes from the taller default.
_DEFAULT_WINDOW_W: int = 1000
_DEFAULT_WINDOW_H: int = 860
# Leave this much for the desktop's panels/decorations when clamping to the screen,
# so the window never opens with its bottom edge off a 1366x768 laptop display.
_SCREEN_MARGIN_PX: int = 48
# Initial share of the splitter for (disc info, track list, controls+progress). Only
# a STARTING point: the user drags freely afterwards and Qt keeps their sizes.
#
# 0.40/0.40 -> 0.30/0.50 (2026-11-03, the owner's screenshot on 0.7.117): after a
# rip the rip pane's bars, status, banner and tabs took ~240 of its ~300 px, so its
# Tracks table showed ~1.5 rows. Measured offscreen at 1000x860 in that finished
# state (`tests/test_ui_main_window.py`), table rows lower / upper:
#     0.40/0.40 ... 2 / 6        0.30/0.50 ... 4 / 4      <- now
# The upper list keeps at least `_MIN_DEFAULT_TRACK_ROWS` on a smaller screen.
#
# 0.20/0.30/0.50 -> 0.00/0.60/0.40 (2026-11-23, UX review of 0.7.127, M1 and M2;
# TASKS R179). There is one track table now (the rip pane's Tracks table is
# gone), and the disc panel folds its IDs into Disc details, so the panel takes
# exactly its own height (share 0, lifted to its size hint by the floor) and the
# track list takes the room the second table had.
_PANE_SHARES: tuple[float, float, float] = (0.00, 0.60, 0.40)
_MIN_DEFAULT_TRACK_ROWS: int = 4


def _default_pane_sizes(
    total: int, shares: tuple[float, float, float], floors: tuple[int, int, int]
) -> list[int]:
    """Split ``total`` px by ``shares``, then lift the first two panes to their floors.

    Every shortfall comes out of the rip pane (never below its own floor), the
    one the bigger share fed. Done here rather than left to Qt: Qt meets a pane's
    minimum by taking from its neighbours as it sees fit, and measured, it took
    the disc-info pane's 8 px from the track list's floor. Pure, so the
    arithmetic is testable without a window.
    """
    sizes = [int(total * share) for share in shares]
    for pane in (0, 1):
        shortfall = max(0, floors[pane] - sizes[pane])
        moved = min(shortfall, max(0, sizes[2] - floors[2]))
        sizes[pane] += moved
        sizes[2] -= moved
    return sizes


def _panel_height(panel: QWidget, width: int) -> int:
    """The height ``panel``'s rows need at ``width``: its height-for-width.

    Falls back to the size hint when the panel's layout does not trade height
    for width (it always does here: its values are word-wrapped labels).
    """
    height = panel.heightForWidth(width) if width > 0 else -1
    return height if height > 0 else panel.sizeHint().height()


# How long after launch the automatic cyanrip check waits before running. Long
# enough that the dependency probe and the drive listing — both of which enter the
# same container — are past their cold start, short enough that a user who sees the
# offer still connects it to opening the app. Not user-tunable: a knob for it would
# be a knob for how long to defer being told the ripping path is wrong.
_RIPPER_CHECK_DELAY_MS: int = 8_000


def standard_shortcut(
    standard: QKeySequence.StandardKey, fallback: str
) -> QKeySequence:
    """A ``QKeySequence`` for ``standard``, or ``fallback`` when Qt supplies none.

    **A platform theme is a dependency, and this one moved under us.** Every menu
    shortcut here is a :class:`QKeySequence.StandardKey` on purpose — the
    accessibility convention in `CLAUDE.md` names it as the way to avoid a bare
    single-character shortcut, because it resolves to a modified key per platform.
    What that convention assumed, and never checked, is that Qt actually *has* a
    binding for the key we ask about.

    On **PySide6 6.11.2 it stopped having two of them.** Measured on 2026-08-18,
    same machine, same ``QT_QPA_PLATFORM=offscreen``, only the wheel changed::

        6.11.1   Quit -> 'Exit'     Preferences -> 'Settings'    HelpContents -> 'F1'
        6.11.2   Quit -> ''         Preferences -> ''            HelpContents -> 'F1'

    So on 6.11.2 the **Quit** and **Settings** menu items shipped with *no keyboard
    shortcut at all* — a silent WCAG 2.1.1 regression introduced by a routine
    dependency release, with no change to our code. CI caught it because
    ``test_everyday_actions_have_keyboard_shortcuts`` asserts the *requirement*
    rather than the mechanism; that is the test earning its place.

    This is `CLAUDE.md` Critical rule #11 one level out. That rule pins the tools
    that *gate* CI, on the reasoning that a floating version turns CI red with no
    change to our code. The same is true of a floating **runtime** dependency, and
    the consequence is worse: not a red build, a shipped accessibility regression.
    Pinning PySide6 would stop this instance; asking Qt and then *checking the
    answer* stops the whole class, on every Qt, forever.

    ``fallback`` must carry a modifier — the a11y sweep in
    ``tests/test_accessibility_standards.py`` enforces that on the literal, and a
    bare letter is the thing StandardKey existed to avoid.

    Typed with the real ``QKeySequence`` rather than ``object``. The first version
    used ``object`` because this module imported ``QKeySequence`` lazily — and that
    made every ``setShortcut(standard_shortcut(...))`` call a type error, which is
    the same trap as the ``buttonClicked`` payload one commit earlier. Rule #10 cuts
    both ways: a type loose enough to be "safe" stops describing the value, and the
    call site is where that surfaces.
    """
    resolved = QKeySequence(standard)
    if not resolved.isEmpty():
        return resolved
    # INFO: nothing is lost, and at WARNING these were two lines in the problem log at
    # every start of the app (TASKS R462).
    log.info(
        "Qt supplied no binding for %s — falling back to %r so the action stays "
        "keyboard-reachable (PySide6 6.11.2 dropped Quit and Preferences)",
        standard,
        fallback,
    )
    return QKeySequence(fallback)


def _default_window_size() -> tuple[int, int]:
    """The startup window size, clamped to the screen that will show it.

    Best-effort: with no screen information (offscreen, a headless test) the
    preferred size stands, which is what every previous version did unconditionally.
    Never raises — a geometry helper must not be able to stop the app opening.
    """
    try:
        from PySide6.QtGui import QGuiApplication

        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return _DEFAULT_WINDOW_W, _DEFAULT_WINDOW_H
        available = screen.availableGeometry()
        return (
            min(_DEFAULT_WINDOW_W, max(640, available.width() - _SCREEN_MARGIN_PX)),
            min(_DEFAULT_WINDOW_H, max(480, available.height() - _SCREEN_MARGIN_PX)),
        )
    except Exception:  # noqa: BLE001 — never let sizing stop the window opening
        log.exception("could not read the screen geometry; using the preferred size")
        return _DEFAULT_WINDOW_W, _DEFAULT_WINDOW_H


class MainWindow(
    QMainWindow,
    RipMixin,
    CtdbRepairMixin,
    CoverAgainMixin,
    WorkTimeMixin,
    UpdateMixin,
    ProvisioningMixin,
    RunTestsMixin,
    DriveMixin,
    CacheCheckMixin,
    DriveReviewMixin,
    DriveReportMixin,
    DiscReturnMixin,
    DriveGoneMixin,
    TrayPollMixin,
    KernelLinkMixin,
    StopTrackMixin,
    CoverPreviewMixin,
    TagViewMixin,
    ReleasePickerMixin,
    FindReleaseMixin,
    RipOnInsertMixin,
    DependencyMixin,
    SettingsMixin,
):
    """The main window. Built by app.py with all dependencies injected.

    Cohesive concern-groups are factored into mixins (the ``*Mixin`` bases)
    to keep this file focused on construction and wiring; their methods run
    with ``self`` being this window. See ``docs/architecture.md`` for the
    map of which mixin owns what.
    """

    # Tests can connect to this to know when a slot completed (used so
    # the user-side "after a rip finishes, helpers run" flow is testable).
    rip_post_processing_done = Signal()
    # Emitted (from the cover-art daemon thread; cross-thread emission is
    # queued by Qt, so the slot runs on the GUI thread) with the post-rip
    # cover-art outcome — a CoverArtResult (folded into the rip report), or a
    # bare string for back-compat. `object` so it can carry either.
    cover_art_done = Signal(int, object)  # (rip generation, result)
    # Emitted (from the post-rip processing daemon thread; queued to the GUI
    # thread) with a main_window_rip.TaggingResult — how the unknown-album
    # tagging pass went. It exists because `apply_track_tags` reported per-file
    # failures ONLY to the log file, so an album that shipped entirely untagged
    # still ended with the window saying "Done."
    tagging_done = Signal(int, object)  # (rip generation, result)
    # Emitted (from the post-rip CTDB-verify daemon thread; queued to the GUI
    # thread) with the CtdbVerifyResult, so the verdict renders on the GUI
    # thread.
    ctdb_verify_done = Signal(int, object)  # (rip generation, result)
    # Emitted (from the post-rip FLAC-verify daemon thread; queued to the GUI
    # thread) with the FlacVerifyResult, so the integrity outcome renders on the
    # GUI thread.
    flac_verify_done = Signal(int, object)  # (rip generation, result)
    # Emitted (from the post-rip processing daemon thread; queued to the GUI
    # thread) with the TranscodeResult, so the FLAC→MP3/WavPack/WAV transcode
    # outcome renders on the GUI thread.
    transcode_done = Signal(int, object)  # (rip generation, result)
    # The step after it (HDCD, de-emphasised copy, disc image; TASKS R201-R203).
    derived_extras_done = Signal(int, object)  # (generation, ExtrasResult)
    # The lyrics step, between the cover and the copies (TASKS R352).
    lyrics_done = Signal(int, object)  # (generation, lyrics.LyricsResult)
    # Emitted (from the evidence-bundle daemon thread; queued to the GUI thread)
    # with the BundleResult, so the "Report bundle" button is enabled on the GUI
    # thread. Fires for EVERY rip outcome — success, partial, cancelled, failed.
    evidence_bundle_done = Signal(object)  # evidence_bundle.BundleResult
    # Emitted (from the acceptance session's sleep-lock daemon thread; queued to
    # the GUI thread) with a sleep_inhibit.InhibitOutcome — the TRI-STATE verdict
    # on whether idle/sleep/lid suspend is actually held off for the run.
    # `acquire()` runs a real probe with a 10 s budget, so it cannot be called on
    # the GUI thread; this signal is how its answer gets back. The run starts when
    # it lands, whatever the verdict says (a downgrade must not abort the night —
    # it must be reported).
    acceptance_inhibitor_done = Signal(object)  # sleep_inhibit.InhibitOutcome
    # Emitted (from the acceptance session's bundle daemon thread; queued to the
    # GUI thread) with the BundleResult for the whole session, so the "send this
    # one file" dialog opens on the GUI thread. Fires whether the archive was
    # written or failed — `.error` is a real answer and reaches the user.
    acceptance_bundle_done = Signal(object)  # evidence_bundle.BundleResult
    # Emitted (from the post-transcode derived-verify daemon thread; queued to
    # the GUI thread) with the DerivedVerifyResult, so the per-format proof of
    # the derived MP3/WavPack/WAV files renders on the GUI thread.
    derived_verify_done = Signal(int, object)  # (rip generation, result)
    # Emitted (from a daemon thread; queued to the GUI thread) once every audio
    # file (masters + any derived) has been hashed, so the report's checksums
    # land on the GUI thread. The payload is the {relpath: sha256} digest map.
    checksums_done = Signal(int, object)  # (rip generation, dict[str, str])
    # Emitted (from the re-rip-comparison daemon thread; queued to the GUI
    # thread) with a rip_compare.RipComparison when a prior rip of the same disc
    # was found in the library, so the comparison banner renders on the GUI
    # thread. Never emitted when there's no prior rip.
    rip_comparison_done = Signal(int, object)  # (rip generation, comparison)
    # Emitted (from the SATA link check's daemon; queued to the GUI thread) with
    # a kernel_link.LinkCheck for the rip that just finished (TASKS R254).
    kernel_link_checked = Signal(int, object)  # (rip generation, LinkCheck)
    # Emitted (from the library-move daemon thread; queued to the GUI thread)
    # with a library_move.MoveResult once a finished rip's folder has been
    # moved into the configured library (or the move failed) — so the post-rip
    # buttons can be repointed at the new location on the GUI thread.
    library_move_done = Signal(int, object)  # (rip generation, MoveResult)
    # Emitted by every post-rip step as the last thing it does, so the window knows
    # that the step's answer has been dealt with, not only that its thread ended.
    post_rip_step_landed = Signal(str)  # the attribute the step's thread is kept in
    # (ok, device) — emitted from the eject daemon thread; queued to the GUI
    # thread so a tray that never opened is CORRECTED on screen. Before this the
    # `eject_drive` bool was discarded and the status line went on reading
    # "Ejecting the disc…" indefinitely — an on-screen statement that was untrue.
    eject_finished = Signal(bool, str)
    # A look for the drive landed (from its daemon thread; queued to the GUI
    # thread): is it still there, and what else is listed (DriveGoneMixin).
    drive_looked = Signal(object)  # DriveLook
    # The drive said whether a disc is in (from its daemon thread; queued to the
    # GUI thread): TrayPollMixin (R428).
    tray_read = Signal(object)  # tray_reading.TrayReading
    # Requests to the persistent MusicBrainz worker. Emitting these (instead of
    # calling the worker's slots directly) is what actually runs the query on
    # the worker's thread: a direct method call would run on the *caller's* (GUI)
    # thread regardless of moveToThread — freezing the window on a slow lookup.
    # Connected to the worker's slots in __init__ (queued, cross-thread).
    _mb_lookup_disc_id_requested = Signal(str)
    # (mbid, context) — context is the disc-id the fetch belongs to, echoed back
    # so a late fetch for an already-ejected disc is dropped (wrong-album guard).
    # (mbid, disc_id_context, disc_track_count) — the last two identify WHICH
    # medium of a multi-disc release is in the drive (medium_select.py).
    _mb_fetch_release_requested = Signal(str, str, int)

    def __init__(
        self,
        config: Config,
        backend: RipBackend,
        mb_client: MusicBrainzClient,
        metaflac: MetaflacAdapter,
        dependency_manager: DependencyManager,
        save_config: Callable[[Config], None] | None = None,
        ctdb_client: CTDBClient | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        # Show the running version at a glance — the title bar is the one
        # always-visible surface, so a rip's provenance no longer requires
        # opening Help → About (which still carries the build fingerprint too).
        self.setWindowTitle(f"Platterpus {__version__}")
        self.resize(*_default_window_size())

        # --- Injected dependencies -----------------------------------------
        self._config: Config = config
        self._backend: RipBackend = backend
        self._mb_client: MusicBrainzClient = mb_client
        self._metaflac: MetaflacAdapter = metaflac
        self._dependency_manager: DependencyManager = dependency_manager
        # CTDB lookup adapter (KDD-14 Phase 1). Injected so tests pass a fake;
        # defaults to the real HTTP client. Only reached when the user opts in
        # to "Verify with CTDB after a rip" (off by default — it's a network
        # call), so the default real client never touches the net in tests.
        self._ctdb_client: CTDBClient = ctdb_client or CtdbHttpImpl()
        # Read-offset lookup by drive model (the disc-free primary path that
        # replaces relying on the ripper's flaky offset detection). Cheap to build
        # — a curated in-code table overlaid with an optional user CSV.
        self._offset_db: OffsetDatabase = OffsetDatabase.load_default()
        # Per-drive profile ledger (KDD-23): records the provenance/confidence of
        # each drive's learned read offset, keyed by a stable hardware
        # fingerprint, and guards against silent wrong-offset rips. A
        # record/display layer only — it never decides which offset a rip uses.
        # load() never raises (a corrupt cache must not block ripping).
        self._drive_profiles: DriveProfileStore = DriveProfileStore.load()
        # save_config is injectable so tests don't need to monkeypatch
        # platterpus.config.save. Defaults to the real save() function.
        if save_config is None:
            from platterpus import config as config_module

            save_config = config_module.save
        self._save_config: Callable[[Config], None] = save_config

        # --- Per-session state ---------------------------------------------
        self._current_release_id: str = ""
        self._current_release_detail: ReleaseDetail | None = None
        self._last_mb_answer: tuple[str, int] = ("", 0)  # disc ID, releases offered
        # A cover image the user picked with "Set cover art from file…"; used for
        # the next rip's front cover instead of the archive fetch. Per-disc —
        # cleared whenever the disc/drive changes. None = use the archive.
        self._manual_cover_path: str | None = None
        # Help → Getting started, kept while open: it is non-modal (read while you
        # work), so a second request raises this one instead of opening another.
        self._getting_started: GettingStartedDialog | None = None
        # File → Check an old rip… (TASKS R204), kept and raised like the guide;
        # closeEvent closes it, which stops its worker thread.
        self._old_rip_dialog: OldRipDialog | None = None
        # The other reading windows a menu opens (TASKS R348's window rule): the
        # User Guide, About, Copy diagnostics and Check unsure positions. One of
        # each, kept while open, by name (`_show_single_window`).
        self._single_windows: dict[str, QDialog] = {}
        # The disc-id of the disc currently on screen. MB lookups echo the
        # disc-id they were fired for; a returned result whose context doesn't
        # match this is stale (from a disc the user already swapped away from)
        # and is dropped, so a slow lookup can't tag the *next* disc with the
        # *previous* disc's release. Set when a probe identifies a disc, cleared
        # at the start of every new scan.
        self._current_disc_id: str = ""
        self._mb_release_chosen_for: str = ""
        # A disc that may be leaving the drive, kept so its return restores it.
        self._parked_disc: ParkedDisc | None = None
        # The disc whose release picker is on screen right now, "" when none is.
        # Cleared as the picker closes (`_ask_release_picker`); see `_on_mb_releases`.
        self._mb_picker_open_for: str = ""
        # That picker itself, so a newer scan can close it (`_close_superseded_picker`).
        self._open_release_picker: ReleasePickerDialog | None = None
        # The disc whose picker waits for the main window (`ui/hold_for_user.py`).
        self._mb_picker_held_for: str = ""
        # Track count for the current disc (from cyanrip cd info). Used to
        # render numbered blank rows when MusicBrainz has no match.
        self._current_num_tracks: int = 0
        # Default False: a window built by a person is the normal case, and a
        # harness that forgets to say so gets the *interactive* behaviour, which
        # is the safe direction to be wrong in.
        self._unattended: bool = False
        # Active rip's worker/thread; set during a rip, cleared on finish.
        self._rip_worker: RipWorker | None = None
        self._rip_thread: QThread | None = None
        # Update-check worker/thread (Help → Check for updates…); one at a
        # time, joined in closeEvent so a slow check can't outlive the window.
        # Type declared on MainWindowShared (the mixins share it); a bare
        # assignment here so there's one source of truth for the type.
        self._update_worker = None
        self._update_thread: QThread | None = None
        # The RIPPER update check (Help → Check for updates… and Change cyanrip build…). Its own
        # slot rather than sharing the one above: the two checks answer different
        # questions and a user can plausibly run both, so sharing would make the
        # second silently no-op while the first was in flight.
        self._ripper_update_worker = None
        self._ripper_update_thread: QThread | None = None
        self._ripper_check_is_automatic: bool = False
        self._ripper_offer_box = None  # type on MainWindowShared
        self._ripper_offer: object = None
        self._ripper_offer_commit: str = ""
        # In-flight update INSTALL (download+verify+swap); cancelled+joined
        # in closeEvent so a half-downloaded update can't outlive the window.
        self._install_worker = None  # type on MainWindowShared
        self._install_thread: QThread | None = None
        # The update progress dialog + a "past the download phase" flag, stashed
        # on self so the worker→GUI signal handlers can be BOUND METHODS (queued
        # to the GUI thread) instead of closures that would run on the worker
        # thread and touch widgets there (the "Not Responding" freeze).
        self._install_dialog = None  # type on MainWindowShared
        self._install_post_download: bool = False
        # Launch-time dependency probe, run off-thread so a cold-container
        # `cyanrip --version` can't freeze the just-shown window; joined in
        # closeEvent. (DependencyMixin.run_dependency_check_async)
        self._dep_check_worker = None  # type on MainWindowShared
        self._dep_check_thread: QThread | None = None
        #: Called once when the running dependency check lands — Help → About's
        #: "Check again" waits on it. Per instance, never a shared class default.
        self._dep_check_listeners: list[Callable[[], None]] = []
        # The GUI-backed DependencyManager for the in-flight async check. Stashed
        # so the finished handler can be a plain bound method (which Qt queues to
        # the GUI thread) instead of a lambda (which Qt delivers DIRECTLY on the
        # worker thread — building resolver dialogs there is a cross-thread bug).
        self._dep_check_manager = None  # type on MainWindowShared
        # Whether the in-flight async dep check should show its end-of-check
        # summary popup (True for the user-clicked Tools/Settings paths).
        self._dep_check_show_summary: bool = False
        # Disc probe (disc_info enters the container + reads the disc — slow);
        # run off-thread per drive change so selecting a drive never freezes
        # the window. Joined in closeEvent.
        self._disc_info_worker = None  # type on MainWindowShared
        self._disc_info_thread: QThread | None = None
        # Set when the user Force-stops a *scan* (a stuck TOC read wedged the
        # drive). The kill makes the scan subprocess fail, so `_on_disc_info_failed`
        # reads this to show a clean "drive freed" message instead of the raw
        # error, and to avoid auto-freeing again.
        self._scan_force_stopped: bool = False
        # A failed disc read is retried on its own, bounded (disc_probe_retry;
        # the window side is in DriveMixin). Stopped in closeEvent.
        self._disc_retries: DiscReadRetries = DiscReadRetries()
        self._disc_retry_timer: QTimer = QTimer(self)
        self._disc_retry_timer.setSingleShot(True)
        self._disc_retry_timer.timeout.connect(self._on_disc_retry_due)
        # The retry waiting for the drive's answer, and how long it waits (R428).
        self._retry_waits: Callable[[str], None] | None = None
        self._retry_wait_timer: QTimer = QTimer(self)
        self._retry_wait_timer.setSingleShot(True)
        self._retry_wait_timer.timeout.connect(self._on_tray_answer_late)
        # Launch-time drive listing (the scan enters the container);
        # run off-thread so it can't freeze the just-shown window. Joined in
        # closeEvent. (The Refresh button stays synchronous — user-initiated.)
        self._drive_list_worker = None  # type on MainWindowShared
        self._drive_list_thread: QThread | None = None
        # Params of the in-flight rip, captured at start so the finish
        # handler knows whether it was an unknown-mode rip (and where the
        # FLACs landed) without depending on the controls' current state.
        self._active_rip_params: RipParameters | None = None
        # Set when the user hits Cancel, so the finish handler reports a
        # cancellation rather than a failure.
        self._rip_cancelled: bool = False
        # WHO cancelled it, named by the caller (TASKS R62, `cancel_cause.py`).
        self._rip_cancel_cause: CancelCause | None = None
        # Guards the one-shot auto-heal (rip-as-unknown) per Start.
        self._auto_retry_done: bool = False
        # Auto-escalation: after Cancel, if the in-container reader keeps the
        # drive spinning, force-stop it once the countdown elapses. Guard so
        # we force-stop at most once per cancel.
        # How many tracks the finished rip was ASKED to produce, snapshotted at
        # finish because the debounced report re-writes happen after the rip params
        # are cleared. See `platterpus.verdict.expected_track_total`.
        self._last_expected_track_total: int | None = None
        # The finished rip's status line and its inputs (R181): rebuilt when a
        # confirmed CTDB repair lands, while it is still the line on screen.
        self._finished_line: FinishedLine | None = None
        self._force_stop_done: bool = False
        # The device the pending rescue is FOR, captured when the timer is armed.
        # It must not be read at fire time: `_do_force_stop` used to ask the drive
        # picker for its *current* device five seconds later, so cancelling a rip
        # on /dev/sr0 and then selecting /dev/sr1 within the countdown made the
        # rescue force-kill and eject **sr1** — a drive it had no business
        # touching, possibly mid-rip in another window. Empty means "we never
        # armed one; fall back to the picker".
        self._force_stop_device: str = ""
        # The post-cancel rescue's own (TASKS R377), declared on `RipMixin`.
        self._force_stop_record = ""
        self._rescue_stop = None
        self._rescue_outcome = []
        self._force_stop_timer: QTimer = QTimer(self)
        self._force_stop_timer.setSingleShot(True)
        self._force_stop_timer.timeout.connect(self._auto_force_stop)
        # Handle to the daemon thread that runs the (blocking) force-stop, so
        # callers/tests can join it; None when no force-stop is in flight.
        self._force_stop_thread: threading.Thread | None = None
        # Belt for the Plasma 6 Wayland repaint bug (the real fix is the
        # XWayland preference in app.py): while a rip runs, force a full-window
        # redraw periodically so a region exposed by another window can't stay
        # black. Started/stopped with the rip; cheap (one repaint ~2×/second).
        self._repaint_timer: QTimer = QTimer(self)
        self._repaint_timer.setInterval(500)
        self._repaint_timer.timeout.connect(self.update)
        # Liveness watchdog: a GUI-thread timer that watches wall-clock time
        # since the last signal from the rip worker. When the drive wedges (e.g.
        # an unsupported lead-out overread on the last track), cyanrip blocks in a
        # read and emits nothing, so the worker's progress-based stall detector
        # can't fire — this timer notices the silence and surfaces a stall notice
        # so a freeze is visible instead of a mystery 99% hang. Started/stopped
        # with the rip. `_last_rip_signal_at` is a monotonic timestamp (0.0 = no
        # signal yet); updated by _note_rip_signal on every worker signal.
        self._rip_liveness_timer: QTimer = QTimer(self)
        self._rip_liveness_timer.setInterval(_RIP_LIVENESS_INTERVAL_MS)
        self._rip_liveness_timer.timeout.connect(self._check_rip_liveness)
        self._last_rip_signal_at: float = 0.0
        # Debounce for the JSON rip-report re-writes. The post-rip async checks
        # (CTDB / FLAC-verify / checksums / transcode) each finish at their own
        # time and each wants the report re-serialized with its result. Rather
        # than write the file once per check (up to ~5×/rip), the async handlers
        # schedule a single coalesced write on this single-shot timer, so a burst
        # of results that land close together costs one serialization. Flushed
        # synchronously on window close so a pending write is never lost. (The
        # very first write, from _on_rip_finished, stays immediate so the report
        # exists the moment the rip ends.) See main_window_rip._flush_rip_report.
        self._rip_report_timer: QTimer = QTimer(self)
        self._rip_report_timer.setSingleShot(True)
        self._rip_report_timer.setInterval(750)
        self._rip_report_timer.timeout.connect(self._flush_rip_report)
        # Auto-detect a freshly-inserted disc so a new CD is picked up without a
        # manual Rescan — the "cancel the rip, put a new CD in, nothing happens"
        # gap (cancel force-stops AND ejects the drive, so the new disc was
        # invisible until a manual Rescan). A lightweight CDROM_DRIVE_STATUS poll
        # (best-effort, never spins the disc) feeds a pure MediaWatcher; a real
        # empty→disc transition, while idle, auto-rescans. The probe is injectable
        # so tests never touch a device, and runs on a thread (R428). See
        # drive_media, tray_reading and TrayPollMixin.
        from platterpus.drive_media import MediaWatcher, probe_disc_status
        from platterpus.tray_reading import TrayReader

        self._disc_status_probe = probe_disc_status
        self._media_watcher = MediaWatcher()
        self._tray_reader = TrayReader(self.tray_read.emit)
        self._media_poll_timer: QTimer = QTimer(self)
        self._media_poll_timer.setInterval(2500)
        self._media_poll_timer.timeout.connect(self._poll_disc_media)
        self._media_poll_timer.start()
        # The drive itself, beside its disc: a poll that cannot read the drive
        # asks the kernel whether it is still there (DriveGoneMixin, TASKS R418).
        # Injectable like the disc probe, so tests never depend on a real /sys.
        from platterpus.drive_presence import read_presence
        from platterpus.drive_watch import DriveWatch

        self._drive_presence_probe = read_presence
        self._drive_watch = DriveWatch()
        self._drive_look_thread: threading.Thread | None = None
        # Holds the daemon thread for a manual/auto eject so tests can join it.
        self._eject_thread: threading.Thread | None = None
        # Post-rip cover-art fetch (backend-independent, 2026-06-13): the
        # URL fetcher is injectable so tests never reach the real Cover
        # Art Archive (same hard-learned rule as _begin_update_install — an
        # unstubbed network call can hang the suite). None = the adapter's
        # real urllib fetcher.
        self._cover_art_fetcher: cover_art.Fetcher | None = None
        # Set by closeEvent: a cover fetch waiting to ask again stops at once.
        self._cover_fetch_stop: threading.Event = threading.Event()
        # Single daemon thread that runs all post-rip work (unknown-mode
        # tagging THEN cover art, sequentially — both shell out to metaflac
        # on the same FLACs, so they must not race). Stored so tests can
        # join it deterministically; not joined in closeEvent (it's a daemon
        # and guards its own signal emit).
        self._post_rip_thread: threading.Thread | None = None
        # The last parsed rip log + its file path, kept so the CTDB-verify
        # handler can re-write the JSON rip report with the CTDB verdict once
        # that async check finishes (see main_window_rip).
        self._last_rip_log = None  # type on MainWindowShared
        self._last_rip_log_file: Path | None = None
        # Wall-clock timing of the in-flight rip. `_rip_started_monotonic` is the
        # elapsed-time clock (immune to system-clock changes); `_rip_started_at`
        # is the human start timestamp for the report. `_last_rip_timing` is the
        # finished rip's timing dict, kept so the CTDB re-write preserves it.
        self._rip_started_monotonic: float | None = None
        self._rip_started_at: str = ""
        self._last_rip_timing: TimingBlock | None = None
        # The adaptive read-speed ladder's per-pass history for the just-finished
        # rip (read off the worker at finish, before it's cleared), folded into
        # the report so a slow re-read — or a still-unresolved disc — is recorded.
        self._last_speed_attempts: list[SpeedAttempt] = []
        # Tracks whose secure re-read never converged on the just-finished rip
        # and that the per-track auto-fix couldn't rescue — flagged in the report
        # + results pane.
        self._last_unstable_tracks: list[int] = []
        # Per-track auto-fix history for the just-finished rip (which unstable
        # tracks were re-ripped alone, whether they converged, whether swapped in).
        self._last_retried_tracks: list[RetriedTrackBlock] = []
        # Parsed records of the re-rips SWAPPED INTO the album on the
        # just-finished rip, keyed by track number — the shipped files' own
        # reads, which the whole-disc first-pass log cannot describe.
        self._last_swapped_tracks: dict[int, object] = {}
        # How many reads agreed in each of those re-reads, swapped in or not,
        # from the re-rip's own log (`RipWorker.reread_agreements`).
        self._last_reread_agreements: dict[int, RereadAgreement] = {}
        # The just-finished rip's ETA trace (PC clock + cyanrip's ETA + our ETA +
        # read speed) — recorded in the report "for posterity" / future modelling.
        self._last_eta_trace: list[EtaSampleBlock] = []
        # Rip time-windows (epoch start, end) for every rip THIS session, used to
        # strip *other* albums' rip lines out of each report's embedded debug log
        # (the report stays a self-contained, single-album debug record). The
        # current rip's own window is remembered separately so its lines are
        # never filtered out of its own report.
        self._rip_epoch_start: float | None = None
        self._rip_windows: list[tuple[float, float]] = []
        self._current_rip_window: tuple[float, float] | None = None
        # Whether the user asked to launch Picard after an unknown rip.
        self._pending_picard_launch: bool = False
        # Post-rip CTDB verify (KDD-14 Phase 1, opt-in). Runs the lookup +
        # local decode on a daemon thread (NOT a QThread) so the long decode
        # can't be destroyed-while-running on window close (§3.2); the verdict
        # comes back via the ctdb_verify_done signal. Stored so tests can join
        # it; not joined in closeEvent (daemon + guarded emit), like cover art.
        self._ctdb_thread: threading.Thread | None = None
        # The rip's SATA link check (TASKS R254, `main_window_kernel_link.py`): a
        # read-only journal read on a post-rip daemon, stored so tests can join it.
        self._kernel_link_thread: threading.Thread | None = None
        # The automatic CTDB repair that may follow it (TASKS R133): a QThread
        # worker with a real cancel(), stopped in closeEvent — it rewrites the
        # master, so unlike the read-only checks it must be stoppable on demand.
        self._init_ctdb_repair_state()
        # The post-rip jobs' time-left lines and their timer (TASKS R263).
        self._init_work_time(self)
        # Post-rip FLAC encode-verify (opt-in, default on). Same daemon-thread +
        # queued-signal pattern as CTDB; only runs for a backend that doesn't
        # already self-verify (cyanrip, the sole backend, does not — so it runs
        # whenever the setting is on). Stored so tests can join it.
        self._flac_verify_thread: threading.Thread | None = None
        # Post-transcode derived-file verify (MP3/WavPack/WAV). Same daemon-thread
        # + queued-signal pattern; only runs when a non-FLAC output was produced.
        # Stored so tests can join it. The last result is folded into the report.
        self._derived_verify_thread: threading.Thread | None = None
        # Rip generation, bumped on each Start (see main_window_rip). Post-rip
        # verify daemons capture it and drop their result if a newer rip has begun
        # since, so a previous album's late verify can't contaminate this one.
        self._rip_generation: int = 0
        # The settings this rip runs under, frozen at Start (see
        # `main_window_shared`), and the post-rip ledger that says which
        # checks were begun and which a newer rip cut short.
        self._rip_settings_snapshot: dict[str, object] | None = None
        self._rip_gate_inputs: dict[str, bool] | None = None
        self._post_rip_records: dict[int, PostRipRecord] = {}
        # The system-tray icon for the rip-complete notification, created lazily
        # by `_ensure_tray_icon`. Initialised HERE, at runtime, and not only
        # declared on `MainWindowShared`: that seam's declarations live under
        # `if TYPE_CHECKING`, so they inform mypy and create nothing. v0.5.12
        # replaced a `getattr(self, "_tray_icon", None)` with a plain attribute
        # read to satisfy the type checker, and the read came *before* the only
        # assignment — so every completed rip raised AttributeError and the
        # desktop notification silently never fired (real-hardware finding,
        # 2026-07-28). A type-only declaration is not an initialisation.
        self._tray_icon: QSystemTrayIcon | None = None
        # Auto-move to the library (Settings "Move finished rips to", "" = off).
        # A finished rip may only move once EVERY post-rip worker has settled
        # (nothing may verify/hash a file mid-move), so the move is armed as a
        # pending entry + a poll timer that watches the workers wind down —
        # (album folder, library folder, rip generation); the generation lets a
        # newer rip abandon a superseded move. See main_window_rip.
        self._pending_library_move: tuple[Path, Path, int] | None = None
        self._library_move_thread: threading.Thread | None = None
        # Post-rip steps whose answer has not landed yet, counted by step.
        self._post_rip_landing: dict[str, int] = {}
        self._library_move_timer: QTimer = QTimer(self)
        self._library_move_timer.setInterval(500)
        self._library_move_timer.timeout.connect(self._poll_library_move)
        # Same shape, same interval, same predicate (`_post_rip_work_settled`) —
        # the report bundle must not seal before the verification results it
        # exists to carry have landed.
        self._pending_evidence_bundle: _PendingBundle | None = None
        self._evidence_bundle_timer: QTimer = QTimer(self)
        self._evidence_bundle_timer.setInterval(500)
        self._evidence_bundle_timer.timeout.connect(self._poll_evidence_bundle)
        # Guard so the "no drive — here's the fix" nudge auto-shows at most
        # once per session (refreshing shouldn't re-pop the dialog).
        self._drive_access_nudged: bool = False

        # --- Widgets -------------------------------------------------------
        # BUILT TOP-DOWN: every widget is created under the parent it ends up in.
        # The first version of the page scroll (below) created `central` under the
        # window and let `setWidget` move it into the scroll area — and a window
        # that had been SHOWN then segfaulted when Python's garbage collector
        # destroyed it, in `QWidget::~QWidget` walking up a parent chain
        # (reproduced standalone and under gdb, 2026-09-23). A normal quit ends
        # exactly that way, so it would have crashed on every exit. What crashed
        # was a POPULATED widget moved into a container created after it; even a
        # plain extra `QWidget` layer did it. Revert probes found the trigger
        # order-sensitive (the same parts in another creation order did not
        # crash), so the rule is the construction, not a mechanism we can name:
        # create the container first, and every child inside its final parent.
        # Pinned by
        # `tests/test_ui_main_window.py::test_a_shown_window_survives_being_garbage_collected`.
        self._page_scroll: QScrollArea = QScrollArea(self)
        central = QWidget(self._page_scroll.viewport())
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        self._drive_picker: DrivePicker = DrivePicker(backend, central)
        self._disc_info_panel: DiscInfoPanel = DiscInfoPanel(central)
        self._track_table: TrackTable = TrackTable(central)
        self._rip_controls: RipControls = RipControls(config, central)
        self._rip_progress: RipProgress = RipProgress(central)

        # The drive selector stays a fixed top bar; everything below it lives in
        # a vertical splitter so the user can drag the boundaries to give more
        # room to the track list or the progress/log — in both normal and
        # maximized states (a cramped default was reported, 2026-06-29). The
        # Start/Cancel buttons are glued to the top of the progress block (so the
        # splitter handle never lands on the thin button bar).
        root.addWidget(self._drive_picker)

        rip_section = QWidget(central)
        rip_layout = QVBoxLayout(rip_section)
        rip_layout.setContentsMargins(0, 0, 0, 0)
        rip_layout.setSpacing(8)
        rip_layout.addWidget(self._rip_controls)
        rip_layout.addWidget(self._rip_progress, stretch=1)

        self._content_splitter: QSplitter = QSplitter(Qt.Orientation.Vertical, central)
        # Don't let a pane be dragged shut to nothing — each stays usable.
        self._content_splitter.setChildrenCollapsible(False)
        self._content_splitter.addWidget(self._disc_info_panel)
        self._content_splitter.addWidget(self._track_table)
        self._content_splitter.addWidget(rip_section)
        # Initial proportions: the disc-info panel takes its compact natural
        # size; the track list and the progress/log block share the rest.
        #
        # These are Qt's fallback, NOT what balances this window — see the
        # `_PANE_SHARES` block at the top of this module for the measurement that
        # shows every factor set produces identical sizes here. `_apply_pane_shares`
        # is what actually does it, on first show.
        self._content_splitter.setStretchFactor(0, 0)  # disc info
        self._content_splitter.setStretchFactor(1, 2)  # track table
        self._content_splitter.setStretchFactor(2, 3)  # controls + progress/log
        root.addWidget(self._content_splitter, stretch=1)
        # Set once, on the first show, when the panes have real geometry to divide.
        # Doing it in __init__ is too early (nothing is laid out yet) and doing it on
        # every show would undo the user's own dragging.
        self._pane_shares_applied: bool = False
        # ONE track table (UX review M2, R179): the rip pane renders each
        # track's result cells and the table shows them, in the Status column
        # and the Verified column it gains after a rip. A direct, GUI-thread
        # connection: both widgets live on the GUI thread.
        self._rip_progress.track_results_changed.connect(self._track_table.set_results)
        # Opening or closing Disc details changes how tall the disc panel needs
        # to be, and a splitter pane does not grow by itself (UX review M1).
        self._disc_info_panel.details_toggled.connect(self._on_disc_details_toggled)
        self._init_cover_preview()  # the cover before the rip (R350)
        self._init_tag_view()  # every tag, before and after the rip (R351)

        # Cover-art outcome lands in the rip log view (not the status line —
        # that's showing the fidelity verdict by then, which matters more).
        self.cover_art_done.connect(self._on_cover_art_done)
        # Post-rip tagging outcome — a failure reaches the status line, the rip
        # log view and the JSON report instead of only log.txt.
        self.tagging_done.connect(self._on_tagging_done)
        # CTDB verdict (opt-in) lands under the AccurateRip table.
        self.ctdb_verify_done.connect(self._on_ctdb_verified)
        # FLAC encode-verify outcome (opt-in) lands in the rip log view.
        self.flac_verify_done.connect(self._on_flac_verified)
        # Transcode outcome (when a non-FLAC output format is selected) lands in
        # the rip log view.
        self.transcode_done.connect(self._on_transcoded)
        self.derived_extras_done.connect(self._on_derived_extras_done)
        self.lyrics_done.connect(self._on_lyrics_done)
        # Derived-file verify outcome (MP3/WavPack/WAV) lands in the rip log view.
        self.derived_verify_done.connect(self._on_derived_verified)
        # The one-file report bundle — enables the "Report bundle" button.
        self.evidence_bundle_done.connect(self._on_evidence_bundle_done)
        # The overnight acceptance session's two off-thread steps: the sleep lock
        # (its verdict starts the batch) and the session bundle (its result names
        # the one file to send). Both daemons emit these; the slots run here.
        self.acceptance_inhibitor_done.connect(self._on_acceptance_inhibitor_ready)
        self.acceptance_bundle_done.connect(self._on_acceptance_bundle_done)
        self.checksums_done.connect(self._on_checksums_done)
        # Re-rip comparison banner (when a prior rip of the same disc exists).
        self.rip_comparison_done.connect(self._on_rip_comparison_done)
        # The kernel's SATA link errors during a rip, into its records (R254).
        self.kernel_link_checked.connect(self._on_kernel_link_checked)
        # Library move outcome (when "Move finished rips to" is configured).
        self.library_move_done.connect(self._on_library_moved)
        self.post_rip_step_landed.connect(self._on_post_rip_step_landed)
        # Eject outcome — only speaks when the eject FAILED (see _on_eject_finished).
        self.eject_finished.connect(self._on_eject_finished)
        self.drive_looked.connect(self._on_drive_looked)
        self.tray_read.connect(self._on_tray_read)

        # THE PAGE SCROLLS WHEN THE SCREEN IS SHORTER THAN THE WINDOW'S FLOOR.
        # The panes above refuse to shrink below a usable size — collapsing them
        # once left a 14-track disc showing 2 rows — and together that floor is
        # about 605 px. Measured 2026-09-23 on the standard-resolution matrix in
        # `tests/test_ui_conformance.py`: on a Steam Deck at 150%
        # (533 px), a 1080p laptop at 200% (540 px) and a 1024x600 netbook, the
        # window was forced taller than the screen and its bottom — Start rip and
        # the verdict — was off it. Wrapping the page in a scroll area lowers the
        # window's own floor to what the screen can give; on any screen tall
        # enough the scroll area is invisible, because the page is resized to fit.
        # The frame is off so it never reads as a nested panel.
        self._page_scroll.setWidget(central)
        self._page_scroll.setWidgetResizable(True)
        self._page_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._page_scroll.setAccessibleName("Platterpus main window")
        self.setCentralWidget(self._page_scroll)

        # --- MusicBrainz worker --------------------------------------------
        # One worker for the lifetime of the window. Lives on its own
        # QThread so HTTP queries don't block the GUI.
        self._mb_worker: MusicBrainzWorker = MusicBrainzWorker(mb_client)
        self._mb_thread: QThread = QThread(self)
        self._mb_worker.moveToThread(self._mb_thread)
        # Dispatch queries by *emitting* to the worker's slots. The worker lives
        # on _mb_thread, so these AutoConnections resolve to QueuedConnection and
        # the HTTP call runs off the GUI thread (see the signal declarations).
        self._mb_lookup_disc_id_requested.connect(self._mb_worker.lookup_disc_id)
        self._mb_fetch_release_requested.connect(self._mb_worker.fetch_release)
        self._mb_thread.start()
        # Stop the thread cleanly when the window closes.
        self.destroyed.connect(self._mb_thread.quit)

        # --- Menus ---------------------------------------------------------
        self._build_menus()

        # --- Signal wiring -------------------------------------------------
        self._wire_signals()

        # First-run: if no read offset is configured yet, offer the drive-setup
        # wizard once (dismissible). Deferred to the event loop so it appears
        # after the window is shown.
        #
        # A CHILD TIMER, not `QTimer.singleShot` (TASKS R107, 2026-11-03). This
        # comment used to say "in tests it never fires", and that was wrong: a
        # bare `singleShot(0, callback)` lives on an internal timer nothing can
        # reach, so any LATER test that pumped events ran it on a window an
        # earlier test had torn down (a test that made the config write fail had
        # its first-run offer raise inside an unrelated settings-dialog test). A
        # child timer dies with the window and is stopped by anything that stops
        # the window's timers. The context form, `singleShot(0, self, callback)`,
        # was tried first and is worse: PySide6 6.11.2 keeps the callback, and
        # with it the whole window, alive forever when the posted call is
        # dropped or the window is destroyed before it runs (measured).
        self._first_run_timer: QTimer = QTimer(self)
        self._first_run_timer.setSingleShot(True)
        self._first_run_timer.setInterval(0)
        self._first_run_timer.timeout.connect(self._maybe_offer_first_run_setup)
        self._first_run_timer.start()
        # The automatic cyanrip check is armed by `app.py`, NOT here — see
        # `schedule_ripper_update_check` below for why constructing a window must
        # not schedule it.

    # --- Top-level lifecycle ------------------------------------------------

    def schedule_ripper_update_check(self) -> None:
        """Arm the automatic cyanrip check, a few seconds after launch.

        **Called by `app.py`, deliberately not by `__init__`.** Constructing a
        window must not schedule work that can pop a modal: the suite builds
        `MainWindow` directly in dozens of tests, several of which then spin a
        nested event loop for longer than this delay — and when the timer fired,
        the check found no fork ripper on the test machine, produced a
        one-click install offer, and `exec()`d a `QMessageBox` **with nobody to
        click it**. The run hung there, at 56%, indefinitely (measured
        2026-08-18, while building this).

        That is not a test-only problem dressed up as one, which is why the fix
        is structural rather than a flag the harness sets: *"a window exists"*
        and *"the application started"* are different events, and only the second
        one licenses interrupting somebody. `refresh_drives()` above is called
        from `app.py` for the same reason and says so in its own docstring.

        The delay lets the launch dependency probe and the drive listing get past
        their cold `distrobox enter` first — a third one alongside them is slow
        for everyone, and this check is silent unless it has something to offer,
        so waiting costs nothing.
        """
        QTimer.singleShot(_RIPPER_CHECK_DELAY_MS, self._maybe_check_ripper_updates)

    def refresh_drives(self) -> None:
        """Populate the drive picker — `list_drives` runs OFF the GUI thread.

        Called at launch (app.py) and after host setup. `list_drives` shells
        into the container (slow on a cold start), so it's probed on
        a worker and the result is applied to the picker on the GUI thread; the
        window stays responsive. (The picker's own Refresh button stays
        synchronous — that's user-initiated.)
        """
        from platterpus.workers import start_worker_thread
        from platterpus.workers.drive_list_worker import DriveListWorker

        if self._drive_list_thread is not None and self._drive_list_thread.isRunning():
            return  # one refresh at a time
        self._drive_list_worker = DriveListWorker(self._backend)
        self._drive_list_thread = QThread(self)
        # Connect our result slots first (so they run before the thread quits);
        # `failed` is a distinct outcome that must also stop the thread.
        self._drive_list_worker.finished.connect(self._on_drive_list_ready)
        self._drive_list_worker.failed.connect(self._on_drive_list_failed)
        start_worker_thread(
            self._drive_list_worker,
            self._drive_list_thread,
            self._drive_list_worker.run,
            also_quit_on=(self._drive_list_worker.failed,),
        )

    def _on_drive_list_ready(self, drives: object) -> None:
        """Drive list fetched — populate the picker on the GUI thread."""
        self._drive_list_worker = None
        self._drive_list_thread = None
        self._drive_picker.populate(drives)  # type: ignore[arg-type]
        # The first-run Yes covers Set up drive, which waits for a drive to be
        # listed (`_open_drive_setup_after_host_setup`).
        if self._drive_setup_after_host_setup:
            self._hold_drive_setup_after_host_setup()

    def _on_drive_list_failed(self, message: str) -> None:
        self._drive_list_worker = None
        self._drive_list_thread = None
        self._drive_picker.show_error(message)

    def showEvent(self, event: object) -> None:  # noqa: N802 — Qt API
        """Apply the initial pane split, once, the first time the window appears."""
        super().showEvent(event)  # type: ignore[arg-type]  # Qt's QShowEvent
        if not self._pane_shares_applied:
            self._pane_shares_applied = True
            self._apply_pane_shares()

    def _apply_pane_shares(self) -> None:
        """Divide the splitter by `_PANE_SHARES`, so the track list opens usable.

        The default split leaves 2 of 14 track rows visible because the rip pane's
        size hint claims the space and the stretch factors have no remainder to work
        with (measurement in the `_PANE_SHARES` block). Best-effort and idempotent:
        a failure leaves Qt's own distribution, which is what shipped before.
        """
        try:
            total = sum(self._content_splitter.sizes())
            if total <= 0:
                return
            splitter = self._content_splitter
            rip_section = splitter.widget(2)  # the controls + progress pane
            floors = (
                # With a share of 0 the floor IS the panel's height: what its rows
                # need at the splitter's width. Not its minimum (a word-wrapped
                # label's minimum is one line) and not its size hint (which wraps
                # at a width of Qt's choosing and measured two lines too tall).
                _panel_height(self._disc_info_panel, splitter.width()),
                self._track_table.height_for_rows(_MIN_DEFAULT_TRACK_ROWS),
                rip_section.minimumSizeHint().height() if rip_section else 0,
            )
            splitter.setSizes(_default_pane_sizes(total, _PANE_SHARES, floors))
        except Exception:  # noqa: BLE001 — layout polish must never break startup
            log.exception("could not apply the initial pane split; keeping Qt's")

    def _on_disc_details_toggled(self, _expanded: bool) -> None:
        """Give the disc panel the height its rows need now, from the track list.

        Opening Disc details adds four rows to a pane the splitter sized for
        three, and Qt neither grows the pane nor clips it cleanly; closing them
        leaves a gap. So the pane is set to its new size hint, and the track list
        below it pays or gains the difference: it is the neighbour, and the rip
        pane's own height is what its header needs. Best-effort, like the first
        split: a failure leaves Qt's own distribution.
        """
        try:
            splitter = self._content_splitter
            sizes = splitter.sizes()
            if len(sizes) != 3 or sum(sizes) <= 0:
                return
            panel_layout = self._disc_info_panel.layout()
            if panel_layout is not None:
                panel_layout.activate()
            wanted = _panel_height(self._disc_info_panel, splitter.width())
            delta = wanted - sizes[0]
            sizes[0] = wanted
            sizes[1] = max(0, sizes[1] - delta)
            splitter.setSizes(sizes)
        except Exception:  # noqa: BLE001 — layout polish must never break the window
            log.exception("could not resize the disc panel for Disc details")

    def _work_in_flight(self) -> str:
        """What a close would interrupt, in words, or "" when nothing would."""
        if self._rip_thread is not None:
            return "a rip"
        if self._acceptance_layout is not None:
            return "the acceptance test"
        return self._last_repair_in_flight()

    def _confirm_close_mid_work(self, asked_by: str = "File → Quit") -> bool:
        """Ask before a close ends a rip or the acceptance test. True to close.

        Asked only for closes a person or the desktop makes, never for our own:
        the unattended mode, an update relaunch and the tests close on purpose.
        The round-29 Full acceptance run lost a rip's log footer to a close nobody confirmed
        (the fork's round 30 S25).
        """
        work = self._work_in_flight()
        if not work or self._unattended:
            return True
        from platterpus.ui import message_boxes

        detail = (
            " The rip is stopped, and its log is finished where it stopped."
            if self._rip_thread is not None
            else ""
        )
        answer = message_boxes.question(
            self,
            "Quit Platterpus?",
            f"Quitting now stops {work}.{detail} Quit anyway?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
            in_answer_to=asked_by,  # a run's guard records it as declined (R398)
        )
        return answer == QMessageBox.StandardButton.Yes

    def _on_quit_requested(self) -> None:
        """File → Quit: the same question as a close from outside, then close."""
        if self._confirm_close_mid_work():
            self.close()

    def closeEvent(self, event: object) -> None:  # noqa: N802 — Qt API
        """Tear down worker threads cleanly on window close.

        Every worker thread is stopped via ``stop_thread``, which cancels + waits
        briefly + **abandons** a still-running thread instead of blocking the GUI
        thread on a wedged subprocess or destroying a live QThread (a hard abort
        that could happen when a bounded wait timed out against a much longer
        subprocess timeout — disc probe up to 120s vs the old 3s wait).

        All of the stops share ONE ``ShutdownDeadline``. That is deliberate: there
        are six of them, so a per-worker timeout long enough to cover a cold
        container exec (measured at 3.45s) would let close freeze the window for
        the sum of them. The budget bounds the whole teardown instead, and workers
        that run out of it are abandoned — which is safe, because
        ``hard_exit`` stops interpreter shutdown from destroying a live QThread."""
        from platterpus.workers import ShutdownDeadline, stop_thread

        spontaneous = isinstance(event, QCloseEvent) and event.spontaneous()
        outside = "a close of the window from outside the app"
        if spontaneous and not self._confirm_close_mid_work(outside):
            event.ignore()  # type: ignore[attr-defined]  # a QCloseEvent here
            log.info("window close from outside the app declined: work in flight")
            return
        # Shutdown wrote nothing to the log until now, so a log could not answer
        # the two questions that matter after a bad quit: did the app begin closing
        # at all, and was a rip live when it did. The rig's A11 run turned on
        # exactly that — the log's last line was a disc-removal repaint, which
        # says the window was still alive but not whether close had started
        # (rig session, 2026-07-30). One line, at the top, before anything can
        # block or abandon.
        # And WHERE the close came from. Round 29's log could say the window closed
        # mid-rip and not whether a person, the window manager or our own code
        # closed it (the fork's round 30 S25).
        log.info(
            "window close requested (%s); tearing down workers (rip active=%s)",
            "from outside the app" if spontaneous else "from the app itself",
            self._rip_worker is not None,
        )

        # The overnight acceptance session, if one is armed. Disarmed and its
        # sleep lock released BEFORE the console is closed, and that order is
        # load-bearing on both counts:
        #
        #   * The lock is a `systemd-inhibit` CHILD PROCESS. A leaked one keeps
        #     the machine awake until reboot, with nothing left on screen to say
        #     why — so it is dropped on every exit path, this one included.
        #   * Closing the console *ends the run*, which fires `run_finished`,
        #     which would otherwise start a bundle daemon in the middle of a
        #     teardown. Clearing the session first makes that slot a no-op.
        self._end_acceptance_session("the window was closed")

        # The test-script console holds a QTimer-driven runner and, possibly, a
        # ripper subprocess. Close it FIRST: its own closeEvent stops the run and
        # kills any in-flight child, so the teardown below is not racing a script
        # that is still opening dialogs on the window being destroyed.
        if self._script_console is not None:
            self._script_console.close_for("the main window was closed")
            self._script_console = None
        # A Set up drive the drive review opened without blocking (TASKS R310)
        # owns a worker thread; its own reject() cancels and stops it.
        if self._drive_setup_dialog is not None:
            self._drive_setup_dialog.reject()
            self._drive_setup_dialog = None
        self._close_find_release("the main window was closed")  # its thread (R207)
        # Check an old rip (TASKS R204) owns a worker thread; closing the window
        # stops it (its `done` cancels the job and waits, bounded).
        if self._old_rip_dialog is not None:
            self._old_rip_dialog.close()
            self._old_rip_dialog = None

        # One budget for the whole close, not one per worker — see the docstring.
        deadline = ShutdownDeadline()

        # NB: the auto-force-stop timer is disarmed LATER, after
        # `_stop_rip_on_shutdown()` has had a chance to read it — that pending
        # rescue is the only signal that a cancelled rip's in-container reader may
        # still be running. Disarming it here (as this did) meant a Quit within
        # five seconds of Cancel left the drive reading with nothing left to stop
        # it. See `_stop_rip_on_shutdown`.
        self._rip_liveness_timer.stop()  # disarm the stall watchdog
        self._cover_fetch_stop.set()  # no cover is asked for again (R425)
        self.cancel_rip_on_insert("the window is closing")  # never a rip at close
        self._disc_retry_timer.stop()  # no disc re-read may start during teardown
        self._stop_waiting_for_tray()  # nor be decided by a late answer
        self._tray_reader.close()  # nor any disc be noticed (R428)
        # Disarm a pending library move — the folder simply stays in the output
        # directory (safe default); moving during teardown would race close.
        self._library_move_timer.stop()
        self._drop_pending_evidence_bundle()  # not built at close; logged (R403)
        self._pending_library_move = None
        stop_thread(self._mb_thread, deadline=deadline)  # idle loop quits fast
        stop_thread(self._update_thread, deadline=deadline)  # short HTTP check
        # TWO blocking calls, not one, and the WORKER is passed for both: a bounded
        # HTTPS GET (its `cancel()` closes the socket — the only thing that can break a
        # thread blocked in `read()`) *and* a version probe that runs inside a
        # `distrobox enter` at a 60 s timeout per flag, which only
        # `cancel_version_probes()` can end. Omitting the worker would make both
        # interrupters dead code.
        #
        # This comment said "One bounded HTTPS GET" for one commit, after the probe was
        # added — the description of the seam went stale in the same change that
        # widened it, which is how the worker's `cancel()` came to cover half of what
        # it blocks on.
        stop_thread(
            self._ripper_update_thread, self._ripper_update_worker, deadline=deadline
        )
        # In-flight update download: cancel polls between 1 MiB chunks.
        stop_thread(self._install_thread, self._install_worker, deadline=deadline)
        # Both of these block in a CONTAINER EXEC (60 s / 120 s ceilings) that
        # `QThread.quit()` cannot reach, so the worker MUST be passed: that is what
        # lets `stop_thread` call `cancel()` and kill the child. Omitting it — which
        # is how these two lines read for one commit — turns a prompt close into a
        # ~10-second "Not Responding" window followed by an abandoned thread, and
        # makes the workers' `cancel()` dead code (CLAUDE.md rule 9: grep for a call
        # site before believing a cancel works — including your own, same day).
        stop_thread(self._dep_check_thread, self._dep_check_worker, deadline=deadline)
        probe_device = self._disc_probe_in_flight_device()  # before the stop ends it
        stop_thread(self._disc_info_thread, self._disc_info_worker, deadline=deadline)
        stop_thread(self._drive_list_thread, deadline=deadline)
        # The post-rip CTDB verify runs on a DAEMON thread (not a QThread), so
        # it's intentionally not joined here — it dies with the process and
        # guards its own emit. Joining it would risk blocking close on a long
        # decode; that's exactly why it isn't a QThread (§3.2).
        # Quitting during a rip force-stops it. cancel() alone only kills the
        # HOST-side wrapper group — podman doesn't forward that into the
        # container, so the in-container cyanrip kept ripping the next track
        # until the disc was ejected by hand (real-user report, 2026-07-01).
        # _stop_rip_on_shutdown() stops the in-container reader SYNCHRONOUSLY
        # (the app is exiting, so a daemon thread would be killed mid-kill — see
        # its docstring). This is the "exit = force stop" contract, done right.
        self._stop_rip_on_shutdown()
        # A cancelled probe's in-container reader outlives the kill (DriveMixin).
        self._free_drive_after_probe_cancel(probe_device, "the window closed")
        # …and then stop the rip THREAD, which nothing used to do.
        #
        # `_stop_rip_on_shutdown` cancels the *worker* and frees the drive, but
        # `_rip_thread` is parented to this window, so leaving it running means
        # `~QMainWindow` deletes a live QThread → qFatal → SIGABRT. And the usual
        # safety net does not apply: `worker.finished → thread.quit` is a QUEUED
        # connection whose receiver lives on the GUI thread, so once `app.exec()`
        # has returned that `quit()` is never delivered — a worker that finished
        # *cleanly* still leaves its thread spinning in its own event loop.
        # Closing the window mid-rip therefore aborted deterministically. Found by
        # a threading audit (2026-07-29) and reproduced to exit 134; the tests
        # never caught it because `tests/conftest.py`'s window fixture stops
        # `_rip_thread` itself, silently compensating for this gap.
        stop_thread(self._rip_thread, self._rip_worker, deadline=deadline)
        # The automatic CTDB repair (TASKS R133). Its worker is passed, so its
        # cancel() runs: it SIGKILLs the `flac`/`metaflac` child the repair is
        # blocked in and refuses every later one (`killable.KillableJob`). A kill is
        # safe by construction, since those children write only a hidden candidate
        # beside the original. Then what it did (or that the app closed first) is
        # recorded against its album BEFORE the flush below writes the report.
        stop_thread(
            self._ctdb_repair_thread, self._ctdb_repair_worker, deadline=deadline
        )
        self._land_ctdb_repair_on_close()
        # A cover asked for again: ended, and what it did recorded, before the
        # flush below for the same reason (TASKS R427).
        self._stop_cover_again(deadline)
        # Now it is safe to disarm: the reader has been dealt with synchronously
        # above, so the timer has nothing left to rescue and must not fire into a
        # torn-down window.
        self._force_stop_timer.stop()
        # Flush any debounced rip-report write so closing mid-verify never loses
        # the last result that had been queued for serialization.
        #
        # `wait=True` ONLY here. The write is asynchronous now (it moved off this
        # thread because a 5 MB serialize + two fsyncs was freezing the window
        # six to eight times per rip), so on the way out someone has to wait for
        # the bytes to land or the final report dies with the process. Bounded
        # by what is LEFT of the shared deadline above, not a bound of its own
        # (R128), and it reports rather than swallows when the deadline passes.
        #
        # AND IT MUST NOT RAISE OUT OF HERE (R118: on 0.7.115 a SIGTERM close
        # raised `ImportError` from it). An exception leaving a Qt virtual stays
        # pending while Qt finishes the close and fails every Python event filter
        # Qt calls meanwhile (`auto_center.DialogCenterFilter`'s docstring). So it
        # is logged, with its traceback, and Qt's own close still runs.
        try:
            self._flush_rip_report(wait=True, deadline=deadline)
        except Exception:  # noqa: BLE001 — a close must finish; the failure is logged
            log.exception(
                "closing: the rip report could not be flushed; the report on disk "
                "may be missing its last revision"
            )
        super().closeEvent(event)  # type: ignore[arg-type]

    # --- Menus --------------------------------------------------------------

    def _build_menus(self) -> None:
        """The menu bar: File, Rip, Tools, Settings, Help, in KDE's order.

        **THE OWNER'S LAYOUT (TASKS R348, approved 2026-12-12).** The owner:
        *"i see things in a certain drop down menu bar i would expect to be in
        another, i see things that are in multiple places"*. File held only Quit,
        Settings sat under Tools rather than in KDE's Settings menu, and Setup &
        Updates was one window mixing the ripper's build, the dependencies, the
        drive and a desktop shortcut. Each action now has ONE home, in the menu
        KDE's guidelines put it in; Setup & Updates is retired and each of its
        buttons is an item below, its status lines in Help → About Platterpus.

        A second place is only ever a SHORTCUT to the same home, named the same:
        the disc panel's album menu shows the very QActions the Rip menu holds.
        `tests/test_window_map.py` holds the whole map (every menu item, every
        window, how each opens), so a later change cannot give one action two
        homes without that test saying so.

        Standard, platform-aware shortcuts (QKeySequence's StandardKey: Ctrl+Q,
        Ctrl+, and F1 on Linux) on the everyday actions, checked by
        `standard_shortcut` (a PySide6 patch release once removed two of them).
        """
        menubar = self.menuBar()

        # --- File: the files Platterpus made (KDE: open, check, quit) ---------
        file_menu = menubar.addMenu("&File")
        # Verify, and fix, a rip already on disk (TASKS R204). No-argument
        # lambdas: `triggered` hands its slot a `checked` bool.
        old_rip_action = file_menu.addAction("Check an &old rip…")
        old_rip_action.triggered.connect(lambda: self.open_old_rip_check())
        # Where the last rip was unsure, listed and playable (TASKS R205).
        unsure_action = file_menu.addAction("Check &unsure positions…")
        unsure_action.triggered.connect(lambda: self.open_unsure_positions())
        file_menu.addSeparator()
        quit_action = file_menu.addAction("&Quit")
        quit_action.setShortcut(
            standard_shortcut(QKeySequence.StandardKey.Quit, "Ctrl+Q")
        )
        quit_action.triggered.connect(self._on_quit_requested)

        # --- Rip: the disc in the drive ---------------------------------------
        # Start rip (Ctrl+R) shares the button's state and handler
        # (`RipControls.bind_start_action`). Alt+I: Alt+R is Refresh.
        rip_menu = menubar.addMenu("R&ip")
        self._rip_controls.bind_start_action(rip_menu.addAction("&Start rip"))
        unknown_action = rip_menu.addAction("Rip as &unknown album…")
        unknown_action.triggered.connect(self._on_rip_as_unknown)
        # For a disc MusicBrainz did not match by its ID (TASKS R207).
        find_action = rip_menu.addAction("Find the &release by hand…")
        find_action.triggered.connect(lambda: self.open_find_release())
        # It acts on the album on screen (maintainer, 2026-09-27), so its home
        # is the Rip menu, and the disc panel's album menu shows the SAME two
        # QActions as shortcuts: one slot, one enabled state, one wording, by
        # construction rather than kept in step by hand (`ui/album_menu.py`).
        cover_from_file_action = rip_menu.addAction("Set cover art from &file…")
        cover_from_file_action.triggered.connect(self._on_set_cover_art_from_file)
        self._disc_info_panel.set_album_actions([cover_from_file_action, find_action])

        # --- Tools: checks and tests that change nothing on their own --------
        tools_menu = menubar.addMenu("&Tools")
        # Its result says itself (the status bar and a summary); it opens no
        # window to finish in, so no "…".
        dep_check_action = tools_menu.addAction("Check &dependencies")
        dep_check_action.triggered.connect(self._on_check_dependencies)
        diagnose_action = tools_menu.addAction("Dia&gnose drive access…")
        diagnose_action.triggered.connect(self._show_drive_access_diagnosis)
        # Every test, one screen (TASKS R188). A direct Tools item since R348:
        # the Advanced submenu held only this.
        run_tests_action = tools_menu.addAction("&Run tests…")
        run_tests_action.triggered.connect(lambda: self.open_run_tests_dialog())
        # The in-app Uninstaller, separated at the bottom so it is not
        # mis-clicked among the everyday items. Alt+N: Alt+U is not free in
        # every menu this has lived in, and the destructive item should need the
        # less obvious key.
        tools_menu.addSeparator()
        # Beside the Uninstaller, which it is often the answer instead of: the two
        # items here that take something off the disk (TASKS R446).
        clean_up_action = tools_menu.addAction("&Clean up old files…")
        clean_up_action.triggered.connect(self.open_clean_up_dialog)
        uninstall_action = tools_menu.addAction("U&ninstall Platterpus…")
        uninstall_action.triggered.connect(self.open_uninstall_dialog)

        # --- Settings: what Platterpus, the drive and the ripper are set to ---
        # KDE's Settings menu (*Configure <app>…*). Alt+N, not Alt+S: Alt+S is
        # the Start rip button's.
        settings_menu = menubar.addMenu("Setti&ngs")
        configure_action = settings_menu.addAction("&Configure Platterpus…")
        configure_action.setShortcut(
            standard_shortcut(QKeySequence.StandardKey.Preferences, "Ctrl+,")
        )
        configure_action.triggered.connect(self._on_open_settings)
        # Ten code paths opened the drive wizard; this is its one menu home
        # (Settings' own button went with R348, its offset row says where).
        drive_setup_action = settings_menu.addAction("Set up &drive…")
        drive_setup_action.triggered.connect(self._on_drive_setup)
        ripper_build_action = settings_menu.addAction("Change cyanrip &build…")
        ripper_build_action.triggered.connect(self._on_pick_ripper_build)
        settings_menu.addSeparator()
        host_setup_action = settings_menu.addAction("Run &setup again…")
        host_setup_action.triggered.connect(self.open_host_setup_dialog)
        shortcut_action = settings_menu.addAction("Add app shor&tcut…")
        shortcut_action.triggered.connect(self._on_add_app_shortcut)

        # --- Help: learning it, updates, and telling us about a problem -------
        help_menu = menubar.addMenu("&Help")
        guide_action = help_menu.addAction("&User Guide")
        guide_action.setShortcut(
            standard_shortcut(QKeySequence.StandardKey.HelpContents, "F1")
        )
        guide_action.triggered.connect(self._on_show_help)
        started_action = help_menu.addAction("&Getting started…")
        started_action.triggered.connect(self._on_show_getting_started)
        # Platterpus AND cyanrip, one reply (`_on_check_updates`). Alt+D: Alt+U
        # is the User Guide's.
        updates_action = help_menu.addAction("Check for up&dates…")
        updates_action.triggered.connect(self._on_check_updates)
        # The ways to send us information, one submenu (TASKS R262, R270).
        problem_menu = help_menu.addMenu("Report a &problem")
        # No "…" on these four: each copies or opens a folder and asks nothing.
        diagnostics_action = problem_menu.addAction("Copy &diagnostics")
        diagnostics_action.triggered.connect(self._on_show_diagnostics)
        # The drive report, copied for the user to send if they choose (R137).
        problem_menu.addAction("&Report this drive").triggered.connect(
            self._on_report_this_drive
        )
        # The words are `send_folder.OPEN_SEND_FOLDER_LABEL`, which the closing
        # dialogs' button uses too (a test holds the two equal).
        problem_menu.addAction("Open the &folder of files to send").triggered.connect(
            self._on_open_send_folder
        )
        logs_action = problem_menu.addAction("Open &logs folder")
        logs_action.triggered.connect(self._on_open_logs_folder)
        help_menu.addSeparator()
        about_action = help_menu.addAction("&About Platterpus")
        about_action.triggered.connect(self._on_show_about)

        # Actions that would conflict with an in-flight rip: they change a
        # setting, use the drive, install or uninstall something, or replace the
        # app. `_set_rip_lock` greys them while a rip runs; Quit, the Guide, the
        # folders, About and the old-rip and unsure-positions readers stay
        # available (Quit force-stops the rip on the way out — see closeEvent).
        # Each was locked before as a button of Setup & Updates, whose menu
        # item was locked; the lock now names them one by one.
        self._rip_locked_actions = [
            unknown_action,
            find_action,
            configure_action,
            drive_setup_action,
            ripper_build_action,
            host_setup_action,
            shortcut_action,
            dep_check_action,
            diagnose_action,
            updates_action,
            uninstall_action,
            # An acceptance session rips discs itself, so starting one on top
            # of a live rip would have two sessions driving one drive.
            run_tests_action,
        ]

    def _set_rip_lock(self, active: bool) -> None:
        """Lock the UI down to Cancel / Force stop / Quit while a rip runs.

        Greys out everything that would conflict with an in-flight rip — the
        drive selector (combo + Refresh/Rescan/Eject), the editable track list,
        and the conflicting menu actions — so the only things you can do mid-rip
        are watch progress, Cancel, Force stop, or Quit (which force-stops the
        rip on the way out). Re-enables it all when the rip ends. Paired with
        ``RipControls.set_rip_active`` so the button row and the lock share one
        lifecycle. Idempotent.
        """
        self._drive_picker.setEnabled(not active)
        # Read-only, NOT disabled. A disabled QTableView ignores the wheel and
        # the arrow keys, so `setEnabled(False)` here left the track list
        # unscrollable for the whole rip — the one time it is the most
        # interesting widget on screen, since it carries the live per-track
        # status (user report, 2026-08-02). Locking the model refuses edits and
        # Rip? toggles while keeping every row legible and reachable.
        self._track_table.set_locked(active)
        for action in self._rip_locked_actions:
            action.setEnabled(not active)

    # --- Signal wiring ------------------------------------------------------

    def _wire_signals(self) -> None:
        # Drive selection → disc info + MB lookup pipeline.
        self._drive_picker.drive_changed.connect(self._on_drive_changed)
        # Route the Refresh button through the off-GUI-thread drive-list fetch
        # so clicking it on a cold container can't freeze the window. Wrapped in
        # a closure (resolved at click time) rather than a captured bound method
        # — a plain stored callback invoked on the GUI thread, not a cross-thread
        # signal connection, so the no-lambda-connection rule doesn't apply.
        self._drive_picker.set_async_refresh(lambda: self.refresh_drives())
        # No drive found → offer an actionable diagnosis (once per session).
        self._drive_picker.drives_unavailable.connect(self._on_drives_unavailable)
        # Manual Eject button.
        self._drive_picker.eject_requested.connect(self._on_eject_requested)

        # MB worker responses.
        self._mb_worker.releases_returned.connect(self._on_mb_releases)
        self._mb_worker.release_returned.connect(self._on_mb_release_detail)
        self._mb_worker.error.connect(self._on_mb_error)
        self._mb_worker.release_fetch_failed.connect(self._on_mb_release_fetch_failed)

        # Rip controls.
        self._rip_controls.rip_requested.connect(self._on_rip_requested)
        self._rip_controls.cancel_requested.connect(self._on_rip_cancel)
        self._rip_controls.force_stop_requested.connect(self._on_force_stop_button)
        self._rip_controls.stop_track_requested.connect(self._on_stop_track_requested)

    # --- Slots: drive selection --------------------------------------------

    def _on_drive_changed(self, device: str) -> None:
        """User picked a drive — read the disc off-thread, then look up MB.

        `disc_info()` enters the container and reads the disc (slow), so it
        runs on a DiscInfoWorker; `_on_disc_info_ready` / `_on_disc_info_failed`
        pick up on the GUI thread. The window stays responsive throughout.
        """
        log.info("drive changed: %s", device)
        # A Rescan or a drive change asks again: nothing parked comes back.
        self._parked_disc = None
        # New drive → forget the media baseline so the auto-detect re-establishes
        # it on the next poll without mistaking "this drive already has a disc"
        # for a fresh insertion (this manual change already scans it below).
        self._media_watcher.reset()
        # Pass the full descriptor (make/model/firmware) so the panel identifies
        # the exact drive, not just its /dev node. current_drive() is the drive
        # the picker just selected (the signal fires after the index change);
        # None only for a placeholder/error selection, which set_drive handles.
        self._disc_info_panel.set_drive(device, self._drive_picker.current_drive())
        # Remember who this drive is while it can say so, and put the warning
        # back when it is the one that is away (DriveGoneMixin, R418).
        self._watch_selected_drive(device)
        # Refresh the read-offset trust line (provenance + any guard warnings)
        # for the newly-selected drive from the drive-profile ledger.
        self._refresh_drive_profile_display()
        self._track_table.clear()
        self._current_release_id = ""
        self._current_release_detail = None
        self._current_num_tracks = 0
        self._rip_controls.set_release_id("")
        self._rip_controls.set_drive(device)

        self._disc_info_panel.set_disc_info_loading()
        self._start_disc_info(device)

    def _start_disc_info(self, device: str, *, automatic_retry: bool = False) -> None:
        """Probe the disc on a worker thread. Replaces any in-flight probe
        (a previous probe's result would be stale). Every call but the automatic
        retry's is a new request, with a fresh retry budget (DriveMixin)."""
        from platterpus.workers import start_worker_thread, stop_thread
        from platterpus.workers.disc_info_worker import DiscInfoWorker

        # Set up drive's check is the drive's one reader while it runs (R245).
        if self._disc_read_waits_for_setup_check(device):
            return
        if not automatic_retry:
            self._begin_disc_request()
            self._close_superseded_picker()
            self._close_superseded_unknown_offer()

        # A new disc scan resets unknown-album mode: it latches True when a disc
        # can't be identified (the auto-offer / Rip → Rip as unknown album…), and if it
        # were never cleared a *later* identified disc would rip through the
        # unknown path — MBID dropped, validation skipped, generic "Track N"
        # filenames. _handle_no_mb_match re-sets it for this disc if it too is
        # unknown, so resetting here (before the lookup) is safe.
        self._rip_controls.set_unknown_mode(False)

        # Clear the current disc-id so any MB lookup still in flight for the
        # *previous* disc is dropped when it lands (its echoed context won't
        # match ""). The new disc's probe sets this again once it identifies it.
        self._current_disc_id = ""
        # A NEW PROBE MEANS THE USER MAY CHOOSE AGAIN. Cleared here rather than
        # never, so a deliberate Rescan still offers the picker — the guard below
        # suppresses a *duplicate* answer, not a *second* question.
        self._mb_release_chosen_for = ""
        # A hand-picked cover was for the previous disc — forget it so it can't
        # bleed onto a different album, and stop showing it.
        self._manual_cover_path = None
        self._refresh_cover_preview()

        # Supersede any in-flight probe. DISCONNECT its result signals first so a
        # late finish (even for the SAME device — the device-only stale check
        # can't tell two probes of one drive apart) can't clobber the new probe's
        # state, then stop it WITHOUT blocking the GUI thread: quit() can't
        # interrupt a mid-read subprocess, so the old 2s wait was a dead stutter
        # on every rescan and risked destroying a running thread. `stop_thread`
        # ABANDONS it instead (retaining the reference — Qt has no "detach"), and
        # its disconnected result is simply ignored.
        #
        # **The worker is passed**: `cancel()` kills the superseded probe's child, which
        # otherwise kept the drive busy while the new probe contended for it. Underneath,
        # the `INFO_PROBE` slot tracks EVERY live child (2026-11-05), so the cancel
        # reaches it even with another run in the slot beside it; until then it tracked
        # one, an overlapping run could strand the older child unkillable, and two
        # `cyanrip -I` ran on one drive on the rig until both timed out. The version
        # probe has its own slot, so this cancel cannot kill a rip's build-tag read.
        #
        # `superseded_by` makes the log say this abandonment is planned, at INFO.
        # Without it every rescan wrote a WARNING into the rig transcript.
        free_first = self._superseded_probe_device()  # read before it is stopped
        if self._disc_info_thread is not None and self._disc_info_thread.isRunning():
            if self._disc_info_worker is not None:
                try:
                    self._disc_info_worker.finished.disconnect(self._on_disc_info_ready)
                    self._disc_info_worker.failed.disconnect(self._on_disc_info_failed)
                except (RuntimeError, TypeError):
                    pass  # already disconnected / never connected
            stop_thread(
                self._disc_info_thread,
                self._disc_info_worker,
                wait_ms=0,
                superseded_by="a newer disc probe",
            )

        # A scan can wedge the drive (a stuck in-container TOC reader), so make
        # Force-stop available for the duration and clear any prior stop flag.
        self._scan_force_stopped = False
        self._rip_controls.set_scan_active(True)
        self._disc_info_worker = DiscInfoWorker(
            self._backend, device, free_first=free_first
        )
        self._disc_info_thread = QThread(self)
        self._disc_info_worker.finished.connect(self._on_disc_info_ready)
        self._disc_info_worker.failed.connect(self._on_disc_info_failed)
        start_worker_thread(
            self._disc_info_worker,
            self._disc_info_thread,
            self._disc_info_worker.run,
            also_quit_on=(self._disc_info_worker.failed,),
        )

    def _on_disc_info_ready(self, device: str, info: DiscInfo) -> None:
        """Disc probe succeeded — render it and kick off the MB lookup."""
        if self._is_stale_disc_result(device):
            return
        self._disc_info_worker = None
        self._disc_info_thread = None
        self._rip_controls.set_scan_active(False)
        self._remember_disc_facts(info)  # its CD-TEXT and MCN (R206, R208)
        # The read proves a disc is in. Without this, a retry that succeeded
        # after the poll read "not ready" made the next poll report a phantom
        # insertion and read the disc again (drive_media.note_disc_present).
        self._media_watcher.note_disc_present()
        # An open Set up drive waiting for a CD starts its cache check now
        # (TASKS R53) — the read that delivered this has finished with the drive.
        self._tell_drive_setup_disc_ready(device, info.num_tracks)
        # A drive measured with an older setup is re-checked now that an audio
        # CD is in and the read has let go of the drive (TASKS R310).
        self._maybe_start_drive_review(device, info.num_tracks)
        # The same disc back after a removal or a flicker keeps its release and
        # edits, with no lookup (main_window_disc_return.py).
        if self._restore_parked_disc(info):
            self._disc_info_panel.set_disc_info(info)
            self._current_num_tracks = info.num_tracks
            return
        self._disc_info_panel.set_disc_info(info)
        # Remember the disc's track count so we can show numbered blank
        # rows if MusicBrainz turns up nothing.
        self._current_num_tracks = info.num_tracks
        if info.musicbrainz_disc_id:
            # Remember which disc the upcoming lookup belongs to; its result
            # (and any follow-on release fetch) echoes this back, and a
            # mismatch on return means the user moved on — drop it.
            self._current_disc_id = info.musicbrainz_disc_id
            self._disc_info_panel.set_mb_loading()
            # Run the MB query on the worker thread (emit, don't call — a direct
            # call would run on this GUI thread). A 0-result response routes to
            # _handle_no_mb_match (same as an empty disc ID).
            self._mb_lookup_disc_id_requested.emit(info.musicbrainz_disc_id)
        else:
            # Empty disc ID means the backend couldn't retrieve metadata
            # (the disc isn't in MusicBrainz). Surface "not in MusicBrainz"
            # instead of leaving the panel stuck on "reading disc…" forever.
            self._disc_info_panel.set_mb_matches([])
            self._handle_no_mb_match()

    def _on_disc_info_failed(self, device: str, message: str) -> None:
        """Disc probe failed — show a friendly, actionable error.

        Two special cases beyond the friendly message:
          * the user just Force-stopped the scan — the kill is *why* it failed,
            so show a clean "drive freed" message, not the raw kill error;
          * a timeout — the in-container reader can still be holding the drive
            (podman doesn't forward the host-side kill), so free it in the
            background so the drive doesn't stay wedged.
        """
        if self._is_stale_disc_result(device):
            return
        self._disc_info_worker = None
        self._disc_info_thread = None
        self._rip_controls.set_scan_active(False)
        if self._scan_force_stopped:
            self._scan_force_stopped = False
            self._disc_info_panel.set_disc_info_error(
                "Stopped the scan and freed the drive. The disc is still in "
                "the tray — click “Rescan disc” to try again."
            )
            return
        # No ripper installed yet: setup reads this disc again when it is.
        self._disc_waits_for_ripper = device if "binary not found" in message else ""
        if "timed out" in message:
            # The reader may still be wedged inside the container — free it.
            self._free_drive_for_scan("auto")
        # Shown, and retried automatically when that can help (bounded).
        self._handle_disc_probe_failure(device, message)

    def _is_stale_disc_result(self, device: str) -> bool:
        """True if a disc-probe result is for a drive the user already left.

        The old probe's `finished`/`failed` can already be queued to the GUI
        thread when a new drive change starts; applying it would clobber the
        new drive's "reading…" state. Ignore it. (When no drive is selected —
        e.g. unit tests calling the handler directly — nothing is stale.)
        """
        current = self._drive_picker.current_device()
        return current is not None and current != device

    # --- Slots: MusicBrainz results ----------------------------------------

    def _is_stale_mb_result(self, context: str) -> bool:
        """True if an MB result is for a disc the user already left.

        MB queries are async: a lookup fired for disc A can return *after* the
        user swapped to disc B. Each result echoes the disc-id it was fired for
        (`context`); if that no longer matches the disc on screen, applying it
        would tag the current disc with the previous disc's release — the
        wrong-album bug. Mirror of `_is_stale_disc_result`, for the MB path.
        """
        # **A DETAIL WE ASKED FOR IS NEVER STALE, even while `_current_disc_id`
        # is transiently empty.** Measured on the rig 2026-08-27, and it cost the
        # whole run:
        #
        #   19:43:06,182  drive changed -> `_start_disc_info` clears
        #                 `_current_disc_id` and starts a fresh DiscInfoWorker
        #   19:43:06,432  the release picker (already open) is answered
        #   19:43:06,435  we emit the release fetch for that disc
        #   19:43:06,928  the detail lands. `_current_disc_id` is still "" —
        #                 the new DiscInfoWorker has not finished — so
        #                 `context != ""` and the detail is DROPPED as stale.
        #
        # Zero tracks ever loaded, and the run aborted at section E. The disc had
        # never changed; a rescan of the SAME disc landed inside the window
        # between opening the picker and answering it.
        #
        # `CLAUDE.md`: *what pins my input?* This predicate reads a field that a
        # concurrent rescan deliberately empties, so "is this for the disc on
        # screen?" answers "there is no disc on screen" — which is not the same
        # as "this is for a different disc", and only the second one is stale.
        #
        # `_mb_release_chosen_for` is the safe key because it is set only when we
        # opened a picker for THAT disc and got an answer, and it is cleared by
        # every real disc change alongside `_current_disc_id`. So a genuine disc
        # swap still rejects the old detail — the wrong-album guard this method
        # exists for is untouched.
        # SCOPED TO THE EMPTY WINDOW, and the scope is load-bearing. Relaxing on
        # `_mb_release_chosen_for` ALONE re-opens the wrong-album bug: this method
        # exists to stop disc A's detail tagging disc B, and `_on_disc_info_ready`
        # sets `_current_disc_id` to a new disc WITHOUT clearing the marker — so
        # marker="disc-A" with "disc-B" on screen is reachable, and a late disc-A
        # detail would have been applied to disc B. My own belt test caught that
        # before it shipped, which is the only reason it is not in this commit.
        #
        # So: relax only while there is NO disc on screen. That is precisely the
        # rescan window the rig hit, and it cannot be a different disc, because a
        # different disc would have set `_current_disc_id` to a non-empty value.
        if context and not self._current_disc_id:
            return context != self._mb_release_chosen_for
        return context != self._current_disc_id

    def _rip_holds_the_track_table(self, context: str, what: str) -> bool:
        """True, and logged, when a MusicBrainz answer must wait for a rip to end.

        A running rip owns the track table: an unknown-album rip is tagged from a
        snapshot of it taken when the rip FINISHES (`_finish_rip`), so a lookup
        landing mid-rip that rewrote the table changed what that rip was tagged
        with, and a picker or the unknown-album dialog would open over the live
        progress view (TASKS `stateful:table-immutable-during-rip`,
        `stateful:no-modal-during-rip`). The answer is not applied; the rip keeps
        the tags it started with. Deliberately does NOT touch the chosen marker:
        duplicate candidates for a disc already answered must leave it answered,
        so only the caller that drops an ANSWER (a release detail) un-answers.
        """
        if self._rip_worker is None:
            return False
        log.info(
            "MusicBrainz %s for disc %r arrived while a rip is running; not "
            "applied, so the rip keeps the tags it started with. Rescan after "
            "the rip to use it.",
            what,
            context,
        )
        return True

    def _on_mb_releases(self, context: str, releases: list[ReleaseSummary]) -> None:
        """MB lookup returned candidates."""
        if self._is_stale_mb_result(context):
            log.debug("dropping stale MB releases for disc %r", context)
            return
        if self._rip_holds_the_track_table(context, "candidates"):
            return
        # ALREADY ANSWERED IS A DIFFERENT QUESTION FROM STALE, and only the second
        # one was being asked. `_is_stale_mb_result` compares against the disc on
        # screen, so two lookups racing for the SAME disc both pass it — and each
        # one then opens its own modal picker. See `_mb_release_chosen_for` for
        # the measured cost (rig, 2026-08-26: a second picker 378 ms behind the
        # first, blocking an unattended run for 53.5 s, and its answer silently
        # replacing tags already chosen).
        #
        # Logged at INFO, not debug: this is the app declining to ask a question
        # it already has the answer to, and a reader comparing the log against
        # what they saw on screen needs to see the decision rather than infer it
        # from a picker that did not appear.
        if self._mb_release_chosen_for == context:
            log.info(
                "MusicBrainz returned %d candidates for disc %r again, but a "
                "release was already chosen for this disc in this scan — not "
                "re-opening the picker. Rescan to choose a different release.",
                len(releases),
                context,
            )
            return
        # AND NOT WHILE ITS PICKER IS STILL OPEN. The marker above is written only
        # once the user answers, and `exec()` below runs a nested event loop, so
        # a second lookup's result queued behind the first lands inside it with
        # the marker still empty. It opened a second picker over the first, and
        # the later answer replaced the earlier one's tags (TASKS
        # `stateful:one-picker-per-scan`). The open picker is already asking.
        if self._mb_picker_open_for == context:
            log.info(
                "MusicBrainz returned %d candidates for disc %r while its release "
                "picker is still open — not opening a second one; the open "
                "picker's answer is the one used.",
                len(releases),
                context,
            )
            return
        # Nor while one waits for the main window to be free (TASKS R96): the
        # held picker asks when it opens.
        if self._mb_picker_held_for == context:
            log.info(
                "MusicBrainz returned %d candidates for disc %r while its release "
                "picker waits for the main window — not holding a second one",
                len(releases),
                context,
            )
            return
        self._last_mb_answer = (context, len(releases))
        self._disc_info_panel.set_mb_matches(releases)

        if len(releases) == 1:
            # Marked before the fetch, not after: the fetch is an *emit* to a
            # worker thread, so a duplicate result landing in between would
            # otherwise slip past the guard and fetch the same release twice.
            self._mb_release_chosen_for = context
            self._fetch_release_detail(releases[0].mbid, context)
        elif len(releases) > 1:
            # Defer to the user, once the main window is the one in use (TASKS
            # R96): the picker and its hold are `ui/main_window_picker.py`.
            self._hold_release_picker(list(releases), context)
        else:
            # 0 matches: the disc had a MusicBrainz disc ID but no release
            # is registered for it. Same outcome as a disc with no ID —
            # show blank track rows and offer the unknown-album rip.
            self._handle_no_mb_match()

    def _on_mb_release_detail(self, context: str, detail: ReleaseDetail) -> None:
        if self._is_stale_mb_result(context):
            # RELEASE THE SUPPRESSION WHEN WE DROP THE ANSWER. Belt to the fix in
            # `_is_stale_mb_result`, and it is the half that turned a duplicate
            # picker into no tracks at all: the already-answered guard added
            # 2026-08-26 stops a second picker for a disc we chose for, so if the
            # first choice's detail is discarded there is nothing left to load the
            # tracks and no way to ask again. A dropped answer must un-answer the
            # question.
            if context and context == self._mb_release_chosen_for:
                log.info(
                    "the release detail for disc %r was dropped, so the disc is "
                    "no longer answered — a later lookup may re-open the picker",
                    context,
                )
                self._mb_release_chosen_for = ""
            log.debug("dropping stale MB release detail for disc %r", context)
            return
        if self._rip_holds_the_track_table(context, "release detail"):
            # Dropping the answer un-answers the disc, as for a stale drop above.
            if context and context == self._mb_release_chosen_for:
                self._mb_release_chosen_for = ""
            return
        if self._release_pick_overrules(context, detail):  # found by hand (R207)
            return
        self._current_release_detail = detail
        self._current_release_id = detail.summary.mbid
        self._track_table.set_release(detail)
        self._rip_controls.set_release_id(detail.summary.mbid)
        # Close the loop on the disc panel's MusicBrainz line. Without this it
        # keeps saying "N matches found — pick one" after the user has picked
        # one and the tags are on screen (rig run 2026-08-18, app 0.6.16).
        self._disc_info_panel.set_mb_applied(
            detail.summary.artist_credit, detail.summary.title
        )
        self._refresh_cover_preview()  # this release's front cover (R350)
        self._maybe_start_rip_on_insert()  # a disc that went in, now known (R214)

    def _on_mb_error(self, context: str, message: str) -> None:
        """A LOOKUP failed. A failed fetch is `_on_mb_release_fetch_failed`."""
        if self._is_stale_mb_result(context):
            log.debug("dropping stale MB error for disc %r: %s", context, message)
            return
        log.warning("MB worker error: %s", message)
        # A REDUNDANT LOOKUP FAILING IS NOT THE DISC FAILING. Two lookups can race
        # for one disc (2026-08-26), and if the first was answered, the second's
        # failure used to overwrite the chosen release's tracks with placeholders
        # and its panel line with an error. The release chosen stands.
        if context and context == self._mb_release_chosen_for:
            log.info(
                "a second MusicBrainz lookup for disc %r failed, but a release "
                "was already chosen for it; keeping that release",
                context,
            )
            return
        self._show_mb_failure(context, message)

    def _on_mb_release_fetch_failed(self, context: str, message: str) -> None:
        """The release the user chose could not be fetched.

        UN-ANSWER THE DISC, on every path. The chosen marker is set before the
        fetch is emitted, so a fetch that fails used to leave the disc marked
        answered with no answer loaded, and the next lookup for it was refused
        as "already chosen": no tracks, and no way to ask again short of a
        Rescan (TASKS `stateful:answered-implies-answerable`). Same rule as a
        dropped detail in `_on_mb_release_detail`.
        """
        if context and context == self._mb_release_chosen_for:
            log.info(
                "the release chosen for disc %r could not be fetched, so the disc "
                "is no longer answered; a later lookup may re-open the picker",
                context,
            )
            self._mb_release_chosen_for = ""
        if self._is_stale_mb_result(context):
            log.debug(
                "dropping stale MB fetch failure for disc %r: %s", context, message
            )
            return
        log.warning("MB release fetch failed: %s", message)
        self._show_mb_failure(context, message)

    def _show_mb_failure(self, context: str, message: str) -> None:
        """Show a lookup or fetch failure, and fall back to placeholder rows."""
        self._disc_info_panel.set_mb_error(message)
        if self._rip_holds_the_track_table(context, "failure"):
            return
        # A lookup *failure* (network down, TLS error, rate limit) must not
        # leave the track table empty the way it did before — fall back to
        # numbered placeholder rows so the user can still see the disc and
        # start an unknown-album rip. We don't auto-open the unknown dialog
        # here (unlike a definitive no-match): an error isn't proof the disc
        # is unknown, so we let the user choose via Rip → Rip as unknown album….
        if self._current_num_tracks > 0:
            self._track_table.set_placeholder_tracks(self._current_num_tracks)

    def _handle_no_mb_match(self) -> None:
        """No MusicBrainz match for the inserted disc.

        Shared by the empty-disc-ID path and the 0-result lookup path.
        Shows numbered blank track rows (so the user sees the disc's
        contents) and offers the unknown-album rip once the main window is
        the one in use (`_hold_unknown_album_offer`, TASKS R96), never twice
        for one scan, nor once the user has accepted in this session.
        """
        if self._current_num_tracks > 0:
            self._track_table.set_placeholder_tracks(self._current_num_tracks)
        self._refresh_cover_preview()  # says why there is no cover (R350)
        self._hold_unknown_album_offer()

    def _fetch_release_detail(self, mbid: str, context: str) -> None:
        # Emit (don't call) so the fetch runs on the MB worker thread. `context`
        # (the disc-id) rides along and is echoed back, so a fetch that finishes
        # after the user swapped discs is dropped rather than tagging the new one.
        self._mb_fetch_release_requested.emit(
            mbid, context, int(getattr(self, "_current_num_tracks", 0) or 0)
        )

    # --- Slots: menu actions -----------------------------------------------

    def _show_single_window(self, key: str, build: Callable[[], QDialog]) -> QDialog:
        """Show the window ``key``, built by ``build`` if none is open. Never blocks.

        **THE WINDOW RULE FOR READING AND TOOL WINDOWS** (TASKS R348, the
        owner's approved design of 2026-12-12: *"who is over who, when they can
        arrive ... take a toll"*). They never block: the User Guide, About and
        Copy diagnostics were opened with ``exec()``, so reading the Guide froze
        every other window until it was closed. There is one of each: choosing
        it again brings the open one forward (`bring_to_front`, which does
        nothing while another program is in front, so it comes forward over
        Platterpus only). Each is parented to this window, so the desktop keeps
        it over this one and it closes with it. Deleted when it closes and
        forgotten then, so the next request builds a fresh one with what is
        true now.
        """
        existing = self._single_windows.get(key)
        if existing is not None:
            try:
                if existing.isVisible():
                    bring_to_front(existing)
                    return existing
            except RuntimeError:
                log.debug("the %s window's C++ side is already gone", key)
            self._single_windows.pop(key, None)
        dialog = build()
        dialog.setModal(False)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.destroyed.connect(
            lambda _gone=None, k=key, d=dialog: self._forget_single_window(k, d)
        )
        self._single_windows[key] = dialog
        dialog.show()
        return dialog

    def _forget_single_window(self, key: str, dialog: QDialog) -> None:
        """``dialog`` was deleted: drop it, unless a newer one has taken its key."""
        if self._single_windows.get(key) is dialog:
            del self._single_windows[key]

    def _on_show_help(self) -> None:
        """Help → User Guide: beside the window, never blocking it (R348)."""
        # Imported lazily so the Help dialogs aren't a startup-import cost.
        from platterpus.ui.help_dialogs import HelpDialog

        self._show_single_window("guide", lambda: HelpDialog(self))

    def _on_show_getting_started(self) -> None:
        """Help → Getting started: open the guide beside the window, or raise it."""
        if self._getting_started is None:
            self._getting_started = GettingStartedDialog(self)
        self._getting_started.show()
        bring_to_front(self._getting_started)

    def open_unsure_positions(self) -> QDialog:
        """File → Check unsure positions… (TASKS R205), on the last rip's report.

        Non-modal, one at a time (R348), and deleted on close; it reads the
        report off the GUI thread. With no rip this session it opens empty, with
        Choose a file… to pick one.
        """
        from platterpus.rip_report import report_path_for
        from platterpus.ui.unsure_positions_dialog import UnsurePositionsDialog

        record = self._post_rip_records.get(self._rip_generation)
        log_file = record.log_file if record is not None else None
        report = report_path_for(log_file) if log_file is not None else None
        return self._show_single_window(
            "unsure", lambda: UnsurePositionsDialog(report, self)
        )

    def open_old_rip_check(self) -> OldRipDialog:
        """File → Check an old rip… (TASKS R204): open the window, or raise the open one."""
        if self._old_rip_dialog is None:
            # The AccurateRip client is the dialog's default (the adapter's HTTP
            # one); CTDB's is the window's, so a test's stand-in reaches it.
            # Deleted when it closes (its `done` has stopped its thread by then),
            # and the slot cleared, so the next open builds a fresh one.
            dialog = OldRipDialog(self, ctdb=self._ctdb_client)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.destroyed.connect(lambda: setattr(self, "_old_rip_dialog", None))
            self._old_rip_dialog = dialog
        self._old_rip_dialog.show()
        bring_to_front(self._old_rip_dialog)
        return self._old_rip_dialog

    def _on_show_about(self) -> None:
        """Help → About: version, what is installed, and how setup stands (R348).

        It carries the status lines Setup & Updates used to show (the ripper's
        build, the dependency check, setup and the drive), read from values the
        window already holds: nothing here probes.
        """
        from platterpus.ui.help_dialogs import AboutDialog

        self._show_single_window(
            "about",
            lambda: AboutDialog(
                parent=self,
                recheck=self._recheck_dependencies_for,
                standing=self._setup_standing_rows,
            ),
        )

    def _on_show_diagnostics(self) -> None:
        """Help → Report a problem → Copy diagnostics: a selectable, copyable session report.

        Deliberately NOT rip-scoped. The per-rip `.platterpus.json` is the richer
        bundle, but it exists only for a rip and is reachable only from the rip
        pane — so a setup failure, a dependency-check crash, a failed update or a
        drive probe had no copyable surface at all.
        """
        from platterpus.ui.dialogs.diagnostics_dialog import DiagnosticsDialog

        self._show_single_window("diagnostics", lambda: DiagnosticsDialog(parent=self))

    def _on_open_send_folder(self) -> None:
        """Help → Report a problem → Open the folder of files to send (the owner, 2026-12-05, R270).

        Every test bundle and report bundle is written to ``paths.SEND_DIR``;
        this is the way back to it at any time. Created first, so the file
        manager opens an empty folder rather than an error before the first
        bundle; opening hands off to the desktop and returns at once.
        """
        from platterpus import paths
        from platterpus.ui.external_open import open_path_externally

        folder = paths.SEND_DIR
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            log.warning(
                "could not create the folder of files to send %s: %s", folder, exc
            )
        open_path_externally(folder, parent=self, what="folder of files to send")

    def _on_open_logs_folder(self) -> None:
        """Help → Report a problem → Open logs folder: reveal the app's log directory.

        Opens the folder (not the file) so the user can grab `log.txt` and any
        rotated logs to share when reporting a problem — no terminal needed.
        Hands off to the desktop's file manager via QDesktopServices (which is
        non-blocking: it spawns the file manager and returns). Falls back to a
        dialog showing the path if no file manager is wired up — that fallback
        now lives in `ui/external_open.py` so the rip pane's two buttons and the
        viewer's "Open externally" get it too; they were written without it and
        were silently dead on a desktop with no handler.
        """
        from platterpus.paths import LOG_DIR
        from platterpus.ui.external_open import open_path_externally

        # The dir may not exist yet if nothing has been logged — create it so the
        # file manager has something to open (cheap: one mkdir, GUI-thread safe).
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            log.warning("could not create log dir %s: %s", LOG_DIR, exc)
        open_path_externally(LOG_DIR, parent=self, what="logs folder")
