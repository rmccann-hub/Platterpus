"""The typing seam shared by ``MainWindow`` and its mixins.

Why this file exists
--------------------
``MainWindow`` is a Qt "god-object" split into cohesive ``*Mixin`` classes it
inherits (see ``docs/architecture.md`` §3.6). At **runtime** a mixin method's
``self`` *is* the concrete ``MainWindow``, so ``self._config``,
``self._rip_progress``, ``self.refresh_drives()`` and friends all work — the
attribute or sibling-mixin method is really there on the assembled object.

A **type checker**, though, sees a mixin in isolation: inside ``RipMixin`` the
type of ``self`` is ``RipMixin``, which declares none of the attributes that
``MainWindow.__init__`` sets nor the methods that *other* mixins define. Without
help, mypy reports hundreds of "has no attribute" errors and the whole UI
god-object has to be excluded from the type gate.

This class is that help. It is a **type-only declaration** of everything the
window provides to its mixins — the injected dependencies, the child widgets,
the per-session state, the Qt signals, and the cross-mixin methods. Every mixin
(and the concrete ``MainWindow``) inherits it, so mypy can resolve
``self._x`` / ``self.some_sibling_method()`` from *any* mixin.

It changes **no runtime behaviour**:

* The attribute lines are *bare annotations* (``name: Type`` with no ``=``).
  Annotations do not create attributes — they only populate ``__annotations__``
  — so at runtime this class has no instance state. Every attribute is really
  assigned in ``MainWindow.__init__`` (or a mixin's reset helper), exactly as
  before.
* The method declarations live under ``if TYPE_CHECKING:`` and so **do not
  exist at runtime at all** — the real implementations (in the concrete window
  or a sibling mixin) are the only ones ever called. They are here purely so
  mypy can see the cross-mixin call sites; keep each stub's signature in step
  with its real implementation.
* The base it inherits is chosen by ``TYPE_CHECKING`` (see ``_SeamBase`` below):
  ``QWidget`` for the type checker, plain ``object`` at runtime. This is the one
  and only bit of indirection here, and it is a well-known, non-magic typing
  idiom (no metaclass tricks, no dynamic class creation, no monkey-patching) —
  it exists so mypy knows ``self`` inside a mixin really is a Qt widget (the
  concrete window is one), which lets it both resolve the Qt methods a mixin
  calls on ``self`` (``self.close()``, ``self.update()`` …) *and* accept ``self``
  where a ``QWidget`` parent is expected (``message_boxes.information(self, …)``).

  Why ``QWidget`` and not ``QMainWindow``: ``MainWindow`` lists ``QMainWindow``
  first in its own bases, so if the seam also derived ``QMainWindow`` the C3
  linearisation would need ``QMainWindow`` both *before* the mixins (base order)
  and *after* them (it would be a mixin ancestor) — an unsatisfiable order.
  ``QWidget`` is never a *direct* base of ``MainWindow``, so it slots in after
  everything with no contradiction. And at runtime the base is ``object``, so
  the mixins gain no Qt base at all: the MRO and the (Shiboken) metaclass are
  exactly what they were before this file existed. Verified: the full test
  suite is unchanged.

So: the single source of truth for the *shared surface* — "what does the window
expose to its mixins" — written once, read by the next contributor, and enforced
by the type gate.

A note on the annotation convention, so the split doesn't puzzle you: the few
attributes whose type was *changed* for the seam (the workers/dialogs/manager
that used to be ``object | None``) drop their inline annotation in
``MainWindow.__init__`` — a bare ``self._x = None  # type on MainWindowShared``
— so the concrete type lives in exactly one place (here). The rest keep their
inline ``__init__`` annotation *and* are declared here; that duplication is
deliberate (the assignment stays self-documenting at its site) and harmless —
mypy holds the two in sync, and would flag any drift. Either way, this class is
the declaration the mixins actually type-check against.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from PySide6.QtCore import QThread, QTimer, Signal
    from PySide6.QtWidgets import (
        QDialog,
        QMessageBox,
        QProgressDialog,
        QSplitter,
        QStatusBar,
        QSystemTrayIcon,
    )

    # At type-check time the seam IS a QWidget (the concrete window is one), so
    # mypy resolves the Qt methods a mixin calls on ``self`` and accepts ``self``
    # where a QWidget parent is expected. See the module docstring for why this
    # is QWidget (not QMainWindow) and why it is runtime-neutral. The import-as
    # form (not ``_SeamBase = QWidget``) matters: mypy 2.3 stopped accepting a
    # conditionally re-assigned *variable* as a base class, but an imported
    # name is a class to it, so the conditional-base pattern stays valid.
    from PySide6.QtWidgets import QWidget as _SeamBase

    from platterpus.adapters import cover_art
    from platterpus.adapters.accuraterip_offsets import OffsetDatabase
    from platterpus.adapters.cover_ahead import CoverAhead
    from platterpus.adapters.ctdb_client import CTDBClient
    from platterpus.adapters.metaflac import MetaflacAdapter
    from platterpus.adapters.musicbrainz_client import (
        MusicBrainzClient,
        ReleaseDetail,
    )
    from platterpus.adapters.rip_backend import RipBackend, RipMetadata
    from platterpus.c2_result import C2Result
    from platterpus.cancel_cause import CancelCause
    from platterpus.config import Config
    from platterpus.cover_again_job import CoverAgainJob
    from platterpus.ctdb.toc import DiscToc
    from platterpus.ctdb.verify import CtdbVerifyResult
    from platterpus.deps.manager import DependencyManager, DependencyReport
    from platterpus.disc_probe_retry import DiscReadRetries, RetryConditions
    from platterpus.drive_declarations import DriveDeclarations
    from platterpus.drive_media import MediaWatcher
    from platterpus.drive_presence import DrivePresence
    from platterpus.drive_profile_store import DriveProfileStore
    from platterpus.drive_profiles import DriveProfile, OffsetSource
    from platterpus.drive_review import ReviewItem
    from platterpus.drive_watch import DriveWatch
    from platterpus.install_health import DriveSetupFacts
    from platterpus.offset_config import DriveOffset
    from platterpus.parsers.cd_info import DiscInfo
    from platterpus.parsers.rip_log import RereadAgreement, RipLog
    from platterpus.read_rate import ReadRate
    from platterpus.read_speed_ladder import SpeedAttempt
    from platterpus.report_types import EtaSampleBlock, RetriedTrackBlock, TimingBlock
    from platterpus.submit_url_toc import DiscToc as ScanToc
    from platterpus.test_session import SessionLayout
    from platterpus.tray_reading import TrayReader
    from platterpus.ui.dialogs.script_console import ScriptConsoleDialog
    from platterpus.ui.disc_info_panel import DiscInfoPanel
    from platterpus.ui.drive_picker import DrivePicker
    from platterpus.ui.drive_setup_dialog import DriveSetupDialog
    from platterpus.ui.host_setup_dialog import HostSetupDialog
    from platterpus.ui.main_window_disc_return import ParkedDisc
    from platterpus.ui.main_window_helpers import FinishedLine
    from platterpus.ui.main_window_remake import FinishedRip

    # TYPE_CHECKING-only, and it has to be: ``main_window_rip`` imports THIS
    # module at runtime (every mixin inherits the seam), so a real import here
    # would be a cycle. Under ``from __future__ import annotations`` the
    # reference below is a string mypy resolves and the interpreter never does.
    from platterpus.ui.main_window_rip import _PendingBundle
    from platterpus.ui.post_rip_record import PostRipRecord
    from platterpus.ui.release_picker import ReleasePickerDialog
    from platterpus.ui.rip_controls import RipControls
    from platterpus.ui.rip_progress import RipProgress
    from platterpus.ui.track_table import TrackTable
    from platterpus.user_settings import SettingWrite
    from platterpus.work_progress import WorkCounter
    from platterpus.workers.ctdb_repair_worker import CtdbRepairWorker
    from platterpus.workers.dependency_worker import DependencyCheckWorker
    from platterpus.workers.disc_info_worker import DiscInfoWorker
    from platterpus.workers.drive_list_worker import DriveListWorker
    from platterpus.workers.mb_worker import MusicBrainzWorker
    from platterpus.workers.rip_worker import RipParameters, RipWorker
    from platterpus.workers.ripper_update_worker import RipperUpdateWorker
    from platterpus.workers.update_worker import (
        UpdateCheckWorker,
        UpdateInstallWorker,
    )
else:
    # At runtime the seam is a plain object subclass — it adds no Qt base to the
    # mixins, so the MRO and metaclass are exactly as they were before.
    _SeamBase = object


class MainWindowShared(_SeamBase):
    """Type-only declaration of the surface every ``MainWindow`` mixin shares.

    See the module docstring for the full rationale. In short: inheriting this
    lets mypy resolve cross-mixin ``self._x`` / ``self.sibling_method()`` access;
    it adds no runtime state or behaviour.
    """

    # --- Injected dependencies (set in MainWindow.__init__) ----------------
    _config: Config
    _backend: RipBackend
    _mb_client: MusicBrainzClient
    _metaflac: MetaflacAdapter
    _dependency_manager: DependencyManager
    _ctdb_client: CTDBClient
    _offset_db: OffsetDatabase
    _drive_profiles: DriveProfileStore
    _save_config: Callable[[Config], None]

    # --- Per-session state -------------------------------------------------
    _current_release_id: str
    _current_release_detail: ReleaseDetail | None
    _last_mb_answer: tuple[str, int]
    _manual_cover_path: str | None
    _archive_has_none_for: tuple[str, ...]  # CtdbCoverMixin (R209)
    _current_disc_id: str
    #: A disc's chosen release and edits, kept while it may be leaving the drive
    #: (``ui/main_window_disc_return.py``); None when nothing is parked.
    _parked_disc: ParkedDisc | None
    #: The disc-id we have already committed a MusicBrainz release for, in the
    #: current scan. Empty until one is chosen; reset by every new disc probe.
    #:
    #: **Not the same question as `_current_disc_id`, and that is the whole
    #: point.** `_is_stale_mb_result` asks *"is this result for the disc on
    #: screen?"*, which protects against a lookup landing after the user swapped
    #: discs. It has no opinion on a **second** result for the disc you are still
    #: looking at — so two lookups that race for one disc both pass it, and each
    #: opens its own modal picker.
    #:
    #: Measured on the rig 2026-08-26: a rescan produced two disc probes, their
    #: MusicBrainz lookups returned **407 ms apart** for the same disc-id, and the
    #: second picker opened 378 ms after the first was answered. It blocked every
    #: step for **53.5 s** until a person clicked it — in an unattended overnight
    #: run — and they picked a *different* release than the first answer, which
    #: silently replaced the tags already chosen. Seven of that run's seven
    #: failures descend from it.
    _mb_release_chosen_for: str
    #: The disc whose release picker is open, waiting to open, and that picker
    #: (``ui/main_window_picker.py``); "" and None when there is none.
    _mb_picker_open_for: str
    _mb_picker_held_for: str
    _open_release_picker: ReleasePickerDialog | None
    _current_num_tracks: int
    #: The reading windows open now, one each, by key (``"about"``, ``"guide"``…;
    #: ``MainWindow._show_single_window``, TASKS R348).
    _single_windows: dict[str, QDialog]
    #: True when this launch is driving the GUI from a script rather than for a
    #: person (``--run-script``, or the saved autorun pair). Set by ``app.py``
    #: after the window is built and before the event loop starts; read at the
    #: moment a spontaneous modal would appear, never at the moment one is
    #: scheduled. See ``ProvisioningMixin._maybe_offer_first_run_setup``.
    _unattended: bool
    _acceptance_layout: SessionLayout | None

    # Active rip's worker/thread (concrete types so member access resolves).
    _rip_worker: RipWorker | None
    _rip_thread: QThread | None
    # Update check + install workers/threads and the install progress dialog.
    _update_worker: UpdateCheckWorker | None
    _update_thread: QThread | None
    # The *ripper* update check (Help → Check for updates… and Change cyanrip build…). A separate
    # slot from the app's own check on purpose: they are different subjects with
    # different consequences — taking a newer app is routine, taking a newer ripper
    # changes what every subsequent rip can claim about itself.
    _ripper_update_worker: RipperUpdateWorker | None
    _ripper_update_thread: QThread | None
    #: True while the in-flight ripper check is the AUTOMATIC one (launch-time), so
    #: its result stays silent unless there is something to act on. A menu-driven
    #: check always answers, including "you're current" — an explicit question
    #: deserves an explicit answer, and an unasked one must not interrupt.
    _ripper_check_is_automatic: bool
    #: The one-click install offer while it is on screen, plus what it would install.
    #: Held here rather than closed over because the dialog is shown with `open()`
    #: (non-blocking) and its answer arrives later on a bound method — see
    #: `UpdateMixin._offer_ripper_install` for why `exec()` is not an option there.
    _ripper_offer_box: QMessageBox | None
    _ripper_offer: object  # RipperOffer | None — Qt gives us no better type here
    _ripper_offer_commit: str
    #: The automatic check's offer waiting for the main window (UpdateMixin's
    #: class default); the setup wizard drops it, since setup installs the build.
    _held_ripper_offer: object | None
    #: Setup runs finished this launch (ProvisioningMixin's class default); the
    #: dependency resolver reads it to tell a run from a wizard closed unused.
    _host_setup_runs: int
    _disc_waits_for_ripper: str
    _install_worker: UpdateInstallWorker | None
    _install_thread: QThread | None
    _install_dialog: QProgressDialog | None
    _install_post_download: bool
    # Launch-time dependency probe + its GUI-backed manager.
    _dep_check_worker: DependencyCheckWorker | None
    _dep_check_thread: QThread | None
    _dep_check_manager: DependencyManager | None
    _dep_check_listeners: list[Callable[[], None]]
    _dep_check_show_summary: bool
    # Disc probe (per drive change) + scan force-stop flag.
    _disc_info_worker: DiscInfoWorker | None
    _disc_info_thread: QThread | None
    _scan_force_stopped: bool
    # A failed disc read's bounded automatic retry (DriveMixin, disc_probe_retry).
    _disc_retries: DiscReadRetries
    _disc_retry_timer: QTimer
    _retry_waits: Callable[[str], None] | None  # for the drive's answer (R428)
    _retry_wait_timer: QTimer
    # Launch-time drive listing.
    _drive_list_worker: DriveListWorker | None
    _drive_list_thread: QThread | None
    # The automatic CTDB repair after a rip (CtdbRepairMixin, TASKS R133). A
    # QThread worker, unlike the read-only post-rip checks: it rewrites the master,
    # so closing the window must be able to stop it (`cancel()` kills its child).
    _ctdb_repair_worker: CtdbRepairWorker | None
    _ctdb_repair_thread: QThread | None
    #: True from the moment a repair may start until it has landed; the library
    #: move and the unattended quit wait on it (`main_window_ctdb_repair`).
    _ctdb_repair_busy: bool
    #: The album the running repair belongs to, and the read's verdict it started
    #: from (recorded with a "closed" outcome if the app closes mid-repair).
    _ctdb_repair_generation: int | None
    _ctdb_repair_pending: CtdbVerifyResult | None

    # In-flight rip bookkeeping.
    _active_rip_params: RipParameters | None
    _start_in_hand: bool
    _rip_cancelled: bool
    _rip_cancel_cause: CancelCause | None
    _auto_retry_done: bool
    _force_stop_done: bool
    _rip_force_stopped: bool
    _force_stop_timer: QTimer
    _force_stop_thread: threading.Thread | None
    #: What the last post-cancel rescue came to, appended by its thread when it
    #: ends; empty while it runs. A finished test run reads it (TASKS R409).
    _rescue_outcome: list[str]
    _repaint_timer: QTimer
    _rip_report_timer: QTimer
    _rip_liveness_timer: QTimer
    _last_rip_signal_at: float

    # Freshly-inserted-disc auto-detect (drive_media).
    _disc_status_probe: Callable[[str], str]
    _media_watcher: MediaWatcher
    _tray_reader: TrayReader
    # The drive itself, as the pair above is for its disc (DriveGoneMixin, R418).
    _drive_presence_probe: Callable[[str], DrivePresence]
    _drive_watch: DriveWatch
    _drive_look_thread: threading.Thread | None
    _media_poll_timer: QTimer
    _eject_thread: threading.Thread | None

    # Post-rip work (cover art, tagging) daemon + injected fetcher.
    _cover_art_fetcher: cover_art.Fetcher | None
    _cover_fetch_stop: threading.Event
    _post_rip_thread: threading.Thread | None

    # The last parsed rip log + file path (kept for the coalesced report re-write).
    _last_rip_log: RipLog | None
    _last_rip_log_file: Path | None
    # Wall-clock timing of the in-flight / just-finished rip.
    _rip_started_monotonic: float | None
    _rip_started_at: str
    _last_rip_timing: TimingBlock | None
    # Per-rip histories folded into the report at finish.
    _last_speed_attempts: list[SpeedAttempt]
    _last_unstable_tracks: list[int]
    _last_retried_tracks: list[RetriedTrackBlock]
    _last_swapped_tracks: dict[int, object]
    _last_reread_agreements: dict[int, RereadAgreement]
    _last_eta_trace: list[EtaSampleBlock]
    # Rip time-windows for per-report debug-log filtering.
    _rip_epoch_start: float | None
    _rip_windows: list[tuple[float, float]]
    _current_rip_window: tuple[float, float] | None
    _pending_picard_launch: bool

    # Post-rip async-check daemon threads.
    _ctdb_thread: threading.Thread | None
    _flac_verify_thread: threading.Thread | None
    _derived_verify_thread: threading.Thread | None
    _checksums_thread: threading.Thread | None
    _comparison_thread: threading.Thread | None
    _library_move_thread: threading.Thread | None
    _library_move_stop: threading.Event
    #: Post-rip steps whose answer has not landed yet, counted by step.
    _post_rip_landing: dict[str, int]

    # Auto-move to the library: the armed pending move — (album folder,
    # library folder, rip generation) — plus the settlement poll timer that
    # fires the move once every post-rip worker above has wound down.
    _pending_library_move: tuple[Path, Path, int] | None
    _library_move_timer: QTimer
    #: Drives `_poll_evidence_bundle`: a 500 ms GUI-thread settlement poll
    #: that waits for EVERY post-rip check before the report bundle is
    #: sealed. v0.6.17 joined one thread of six and then asserted the
    #: pipeline had finished; see `_arm_evidence_bundle`.
    _evidence_bundle_timer: QTimer
    #: The queued bundle's GUI-thread snapshot, or None when none is armed.
    _pending_evidence_bundle: _PendingBundle | None

    # Per-rip facts captured at finish. The nine post-rip RESULT snapshots that
    # used to sit here — the CTDB and FLAC-integrity verdicts, the transcode and
    # its verification, the re-compress (removed with its setting, 2026-10-07),
    # the cover art, the tagging, and the two digest maps — moved to
    # `ui/post_rip_record.py`, which is owned by the album rather than by the
    # window. They were declared here so a coalesced
    # report re-write could read every outcome regardless of completion order,
    # and that worked right up until the *next rip* started, at which point the
    # window they hung on was describing a different album and had to clear them.
    # What remains below is what genuinely belongs to "the rip the window is
    # showing" rather than to a finished album.
    _last_rip_error: str | None
    _last_outcome: dict[str, object] | None
    # The system-tray icon, created lazily by `_ensure_tray_icon` for the
    # rip-complete notification. Declared here (not only assigned in the
    # mixin) because this module is the single source of truth for the
    # shared surface — a `getattr` read of an undeclared attribute was
    # exactly the untyped hole the audit flagged.
    _tray_icon: QSystemTrayIcon | None
    _last_disc: dict[str, object] | None
    _last_read_offset_effective: int | None
    _last_secure_rerip: object | None
    _last_dependency_report: DependencyReport | None

    # Rip generation guard (drops a stale previous rip's late verify).
    _rip_generation: int
    #: The finished rip's status line and what it was built from (R181).
    _finished_line: FinishedLine | None
    #: This rip's `settings` block and gate inputs, FROZEN AT START.
    #:
    #: Added 2026-09-15. `build_settings`/`build_gates` read the live `Config`, and
    #: the report is re-written every time a post-rip check lands — so a report
    #: finalized after the user changed a setting described the wrong rip. Measured
    #: on that night's acceptance run: the WAV rip's report says
    #: `output_format: "flac"`, `rip_goal: "archival"`, and its gates say
    #: `derived: "flac-only"` — beside a `verification.derived` in the same
    #: document reading `{"format": "wav", "ran": true}`. The report contradicted
    #: itself because half of it was read six seconds late.
    #:
    #: `None` means "no snapshot for this rip", and every reader falls back to the
    #: live config rather than dropping the block — a missing snapshot must cost a
    #: stale field, never the whole `settings` record.
    _rip_settings_snapshot: dict[str, object] | None
    _rip_gate_inputs: dict[str, bool] | None
    #: One record per finished album, by the rip generation that produced it —
    #: see `ui/post_rip_record.py`. This is where a rip's own facts live now; the
    #: `_last_*` fields above are the window's working copy while a rip is in
    #: flight, and are frozen into a record at finish. Keeping the records keyed
    #: by generation is what lets a post-rip result that lands after the next
    #: Start be written into the album it actually describes.
    _post_rip_records: dict[int, PostRipRecord]
    _drive_access_nudged: bool
    #: The script console, while it is open. Owned by ProvisioningMixin; declared
    #: here for the same reason: SettingsMixin re-renders its script options when
    #: a script's `set` changes one.
    _script_console: ScriptConsoleDialog | None

    # --- Child widgets -----------------------------------------------------
    _drive_picker: DrivePicker
    _disc_info_panel: DiscInfoPanel
    _track_table: TrackTable
    _rip_controls: RipControls
    _rip_progress: RipProgress
    _content_splitter: QSplitter

    # --- MusicBrainz worker (its own thread) -------------------------------
    _mb_worker: MusicBrainzWorker
    _mb_thread: QThread

    # --- Qt signals (declared as class attrs on the concrete MainWindow) ---
    # Accessed on the instance as SignalInstances; the PySide6 stubs let a
    # ``Signal``-typed attribute resolve ``.emit`` / ``.connect``.
    rip_post_processing_done: Signal
    cover_art_done: Signal
    tagging_done: Signal
    ctdb_verify_done: Signal
    flac_verify_done: Signal
    transcode_done: Signal
    derived_extras_done: Signal
    lyrics_done: Signal  # (generation, lyrics.LyricsResult)
    derived_verify_done: Signal
    evidence_bundle_done: Signal  # (evidence_bundle.BundleResult)
    unfinished_tests_packed: Signal  # (tuple[unfinished_tests.Unfinished, ...])
    checksums_done: Signal
    rip_comparison_done: Signal
    kernel_link_checked: Signal
    library_move_done: Signal
    post_rip_step_landed: Signal
    eject_finished: Signal  # (ok: bool, device: str)
    drive_looked: Signal  # (look: DriveLook)
    tray_read: Signal  # (reading: TrayReading)
    _mb_lookup_disc_id_requested: Signal
    _mb_fetch_release_requested: Signal  # (mbid, disc_id, disc_track_count)

    if TYPE_CHECKING:
        # --- Cross-mixin / Qt methods a mixin calls on ``self`` -----------
        # Real implementations live in the concrete MainWindow or a sibling
        # mixin (see docs/architecture.md §3.6 for the ownership map). These
        # type-only stubs exist so mypy can resolve the call sites; keep their
        # signatures in step with the real methods.

        # Defined on the concrete MainWindow (main_window.py):
        def refresh_drives(self) -> None: ...
        def _on_open_send_folder(self) -> None: ...
        def statusBar(self) -> QStatusBar: ...  # noqa: N802 — QMainWindow's
        def _set_rip_lock(self, active: bool) -> None: ...

        # The rip, its repair and the update check ask one another (TASKS R477):
        def _no_one_to_ask(self) -> str: ...
        def _test_run_going(self) -> bool: ...
        def _ask_before_closing(
            self,
            doing: str,
            ask: Callable[[str], QMessageBox.StandardButton],
            *,
            app_stays: bool = ...,
        ) -> bool: ...
        def _ask_and_start_rip(self, params: RipParameters) -> None: ...
        def cancel_rip_on_insert(self, why: str) -> bool: ...
        def _post_rip_step_busy(self, step: str) -> bool: ...
        def _a_new_rip_may_start(self) -> bool: ...
        def _a_new_rip_would_cost(self) -> tuple[bool, tuple[int, ...]] | None: ...
        def _give_up_without_a_check(self) -> None: ...
        def _give_up_without_an_answer(self) -> None: ...
        def _give_up_for_a_newer_rip(self) -> None: ...
        def _start_disc_info(
            self,
            device: str,
            *,
            automatic_retry: bool = ...,
        ) -> None: ...
        def _on_disc_info_ready(self, device: str, info: DiscInfo) -> None: ...
        def _on_disc_info_failed(self, device: str, message: str) -> None: ...
        def _free_drive_for_scan(self, trigger: str) -> None: ...  # RipMixin
        def _hold_unknown_album_offer(self) -> None: ...  # ReleasePickerMixin

        # Defined in DiscTextMixin and DiscFactsMixin (TASKS R532):
        _text_look_for: int | None
        _mb_found_no_release_for: int | None
        _cd_text_applied_for: int | None

        def _titles_are_being_read(self) -> bool: ...
        def _close_superseded_picker(self) -> None: ...  # and these two
        def _close_superseded_unknown_offer(self) -> None: ...
        def _is_stale_disc_result(self, device: str) -> bool: ...
        def _disc_retry_conditions(
            self, device: str, request: int, media_status: str
        ) -> RetryConditions: ...
        def _on_drive_changed(self, device: str) -> None: ...
        def _is_stale_mb_result(self, context: str) -> bool: ...
        def _fetch_release_detail(self, mbid: str, context: str) -> None: ...
        def _on_mb_release_detail(
            self, context: str, detail: ReleaseDetail
        ) -> None: ...

        # Defined in StopTrackMixin (main_window_stop_track.py, TASKS R49):
        def _wire_stop_track(self, worker: RipWorker) -> None: ...
        def _on_stop_track_requested(self) -> None: ...

        # Defined in KernelLinkMixin (main_window_kernel_link.py, TASKS R254):
        def _start_kernel_link_check(self, device: str) -> None: ...
        def _rip_device_for_link_check(self) -> str: ...

        # Defined in DiscReturnMixin (main_window_disc_return.py):
        def _park_disc(self) -> None: ...
        def _on_disc_returned(self, device: str, status: str, gap_s: float) -> None: ...

        # Defined in DriveGoneMixin (main_window_drive_gone.py, TASKS R418):
        def _watch_selected_drive(self, device: str) -> None: ...
        def _look_for_drive(self) -> None: ...

        # Defined in CoverPreviewMixin (main_window_cover.py) and RipMixin:
        def _refresh_cover_preview(self) -> None: ...
        def _on_set_cover_art_from_file(self) -> None: ...
        # CTDB's second opinion (main_window_ctdb_metadata.py, _ctdb_cover.py; R209):
        def _ask_ctdb_for_album(self) -> None: ...
        def _ctdb_disc_toc(self) -> DiscToc | None: ...  # the scan's TOC; R49 too
        def _ctdb_cover_line(self) -> str: ...
        def _ctdb_cover_source(self, path: str) -> str: ...
        def _on_use_ctdb_cover(self) -> None: ...
        def _rip_metadata_for(self, params: RipParameters) -> RipMetadata: ...
        # Defined in DiscFactsMixin (main_window_disc_facts.py; R369):
        def _disc_toc_now(self) -> ScanToc | None: ...  # MusicBrainz's TOC, not CTDB's

        # Defined in DriveMixin (main_window_drive.py):
        def _reset_disc_view(self) -> None: ...
        def _on_drive_changed(self, device: str) -> None: ...
        def _sync_no_drive_notice(self) -> None: ...

        # Defined in ProvisioningMixin (main_window_provision.py):
        def open_host_setup_dialog(self) -> None: ...
        def run_setup_wizard(self, build: Callable[[], HostSetupDialog]) -> None: ...
        def _host_stack_ready(self) -> bool: ...
        def _first_run_question_pending(self) -> bool: ...

        # Defined in DependencyMixin (main_window_deps.py):
        def _setup_notice_shown(self) -> bool: ...
        def run_dependency_check_async(
            self, show_summary: bool = ..., *, launch: bool = ...
        ) -> None: ...
        # The first-run answer and the "not installed yet" strip (UX review F1);
        # ProvisioningMixin calls them from the question and the wizard's finish.
        def _record_first_run_setup_answer(self) -> None: ...
        def _show_setup_needed_notice(self) -> None: ...
        def _setup_tools_found(self) -> None: ...

        # Defined in RipMixin (main_window_rip.py); the restart after an update asks
        # which drive the exit check looks at (TASKS R465).
        def exit_audit_device(self) -> str: ...

        # Defined in RipMixin (main_window_rip.py); the acceptance session asks
        # them before it packs (run B, 2026-10-21):
        def _album_folder_settled(self) -> bool: ...

        def post_cancel_rescue_running(self) -> bool: ...
        def _post_rip_still_running(self) -> str: ...
        def open_unknown_album_dialog(self) -> bool: ...  # ReleasePickerMixin
        def _tags_came_from_cd_text(self, unknown: bool) -> bool: ...  # DiscFactsMixin
        def _release_found_by_now(
            self, unknown: bool, release_id: str
        ) -> str: ...  # R207

        # WorkTimeMixin (main_window_work_time.py): the post-rip jobs' time-left
        # lines, begun and ended by RipMixin and CtdbRepairMixin (TASKS R263).
        def _work_begin(self, key: str, counter: WorkCounter) -> None: ...
        def _work_end(self, key: str) -> None: ...
        def _work_end_all(self) -> None: ...

        # Also RipMixin: the post-rip chain the CTDB repair records into and runs
        # again after a repair (CtdbRepairMixin, main_window_ctdb_repair.py).
        def _post_rip_record(
            self, generation: int | None = ...
        ) -> PostRipRecord | None: ...
        def _record_post_rip_result(
            self, generation: int, attribute: str, value: object
        ) -> None: ...
        def _launch_post_rip_daemon(
            self,
            compute: Callable[[Callable[[], bool]], object],
            signal: object,
            thread_attr: str,
            gate: str | None = ...,
        ) -> threading.Thread: ...
        def _start_derived_verify(
            self, rip_dir: Path, fmt: str, wait_for: threading.Thread | None
        ) -> None: ...
        def _start_checksums(
            self, rip_dir: Path, wait_for: threading.Thread | None
        ) -> None: ...
        def _start_flac_verify(
            self, rip_dir: Path, wait_for: threading.Thread | None
        ) -> None: ...
        # Also RipMixin: renders the EAC-layout log again; the repair calls it
        # when it lands, so a repaired track's Record: row names it (G3).
        def _rewrite_eac_log_with_ctdb(
            self, generation: int, result: object
        ) -> None: ...

        # Defined in CtdbRepairMixin (main_window_ctdb_repair.py); RipMixin calls
        # them from the finish handler and the CTDB check's landing:
        def _init_ctdb_repair_state(self) -> None: ...
        def _arm_ctdb_repair(self, generation: int, result: object) -> None: ...
        def _route_ctdb_result(
            self, generation: int, result: object
        ) -> object | None: ...
        def _refresh_finished_line(self, result: object) -> None: ...
        def _land_ctdb_repair_on_close(self) -> None: ...
        def _ctdb_repair_running(self) -> bool: ...

        # RemakeMixin and CoverAgainMixin (main_window_remake.py,
        # main_window_cover_again.py, TASKS R427); RipMixin calls them from the
        # finish handler and the cover step's landing:
        def _note_finished_rip(self, rip: FinishedRip) -> None: ...
        def _watch_for_cover_again(self, generation: int) -> None: ...

        _cover_again_running: tuple[int, CoverAgainJob] | None

        # CoverAheadMixin (main_window_cover_ahead.py, TASKS R512), likewise:
        def _ask_for_cover_ahead(self) -> None: ...
        def _take_cover_ahead(self) -> CoverAhead | None: ...
        def _drop_cover_ahead(self) -> None: ...

        # Defined in ClosingMixin (main_window_closing.py), what a close stops:
        def _say_cut_short(self, generation: int, files: tuple[str, ...]) -> None: ...

        # Defined in RipMixin: the rip each after-rip step was last started for.
        _post_rip_step_rip: dict[str, int]

        # Defined in UpdateMixin (main_window_update.py). Declared on the seam
        # because it answers "may I raise a dialog right now?" for EVERY surface
        # that raises one, not just the cyanrip check it was written for — which
        # is the whole of docs/testing.md §5.o applied to this predicate.
        def _interruption_blocker(self) -> str: ...
        def _modal_floor_blocker(self) -> str: ...

        # Also UpdateMixin — the update checks the Help and Settings menus offer.
        # Declared here because ProvisioningMixin owns that window and calls them
        # on ``self``; the window is a placement, so the actions stay where their
        # logic lives.
        def _on_check_updates(self) -> None: ...
        def _on_check_ripper_updates(self, *, automatic: bool = ...) -> None: ...
        def _on_pick_ripper_build(self) -> None: ...

        # Defined in RunTestsMixin (main_window_run_tests.py); the test-script
        # console ProvisioningMixin opens hands its Run to it (TASKS R262):
        def run_console_script(self, text: str, size: str) -> bool: ...

        # Defined in DependencyMixin (main_window_deps.py):
        def _on_check_dependencies(self) -> None: ...

        # Defined in SettingsMixin (main_window_settings.py) — each setting
        # saved from its one home (`ui/setting_homes.py`):
        def _save_user_setting(self, field: str, value: object) -> SettingWrite: ...
        def _refresh_setting_views(self) -> None: ...
        def _save_config_or_report(
            self, what: str, *, tell_user: bool = ...
        ) -> bool: ...
        def _on_offset_applied_changed(self, applied: bool) -> None: ...

        # Defined in DriveMixin (main_window_drive.py):
        def _set_read_offset_override(
            self, value: int, source: OffsetSource = ...
        ) -> bool: ...
        def _selected_drive_offset(self) -> DriveOffset: ...
        def _selected_drive_setup_facts(self) -> DriveSetupFacts | None: ...
        def _refresh_drive_profile_display(self) -> None: ...
        def _record_drive_fact(
            self,
            drive: object,
            *,
            offset_value: int | None = ...,
            source: OffsetSource | None = ...,
            cache_defeat: bool | None = ...,
            disc_id: str = ...,
            cache_probe: str = ...,
            declarations: DriveDeclarations | None = ...,
        ) -> None: ...
        def _on_drive_setup(self) -> None: ...
        def _open_drive_setup(self, *, automatic: bool) -> None: ...
        def _now_iso(self) -> str: ...

        # Defined in DriveReviewMixin (main_window_drive_review.py), TASKS R310:
        def _refresh_drive_staleness(self) -> None: ...
        def _drive_setup_report_block(self) -> dict[str, object] | None: ...
        def _speed_answer_report(self) -> dict[str, object] | None: ...
        def _drive_obeys_speed(self) -> bool | None: ...
        def _speed_review_items(
            self, before: DriveProfile | None, result: object
        ) -> tuple[ReviewItem, ...]: ...
        def _drive_review_reasons_now(self) -> tuple[str, ...]: ...
        def _maybe_start_drive_review(self, device: str, num_tracks: int) -> bool: ...
        def _begin_drive_review(self, reasons: tuple[str, ...]) -> None: ...

        _drive_set_up: tuple[str, str]

        def _drive_now(self) -> tuple[str, str]: ...
        def _drive_set_up_is_selected(self) -> bool: ...
        def _end_drive_review_window(self) -> None: ...
        def _review_keeps_saved_offset(self, found: int) -> bool: ...
        def _stamp_measurements(self, drive: object) -> None: ...
        def _on_drive_review_completed(self, result: object) -> None: ...
        def _show_drive_access_diagnosis(self) -> None: ...
        def _maybe_offer_drive_setup(self) -> None: ...
        def _fingerprint_for(self, drive: object) -> tuple[str, str, str]: ...
        def _read_rate_for_current_drive(self) -> ReadRate | None: ...
        def _learn_read_rate(self, rip_log: object, *, success: bool) -> None: ...
        def _learn_c2_result(self, device: str, result: C2Result) -> None: ...
        def _auto_apply_known_offset(self) -> bool: ...
        def _drive_being_freed(self) -> bool: ...
        def _a_stop_could_reach_a_new_rip(self) -> bool: ...
        def _drive_free_refusal(self, device: str) -> str: ...

        _rescue_thread: threading.Thread | None  # RipMixin

        def _begin_disc_request(self) -> None: ...
        def _reset_disc_view(self) -> None: ...

        # Defined in CacheCheckMixin (main_window_cache_check.py), the
        # automatic cache check's window half (TASKS R53):
        _drive_setup_dialog: DriveSetupDialog | None

        def _note_cache_check_at_rip_start(self) -> None: ...
        def _show_cache_check_note(self, text: str | None) -> None: ...
        def _drive_is_busy_for_setup(self) -> bool: ...

        # Defined in RipOnInsertMixin (main_window_rip_on_insert.py, TASKS R214):
        def _arm_rip_on_insert(self, device: str) -> None: ...
        def _maybe_start_rip_on_insert(self) -> None: ...
        def _offer_ripper_rebuild(self, rip_log: object) -> None: ...
        def _disc_read_waits_for_setup_check(self, device: str) -> bool: ...
        def _on_setup_check_released(self, device: str) -> None: ...
        def _tell_drive_setup_disc_ready(
            self, device: str, num_tracks: int
        ) -> None: ...
