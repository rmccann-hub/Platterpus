"""Tests for platterpus.ui.main_window.

These are integration-flavored: we instantiate the real MainWindow with
fake backends and verify the high-level signal wiring and slot behavior.
We DON'T drive a real Qt event loop — tests poke slots directly.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

# The one canonical window teardown (see its docstring — a second copy of it
# is how CI segfaulted on 2026-07-28).
from conftest import (
    HardExitCalled,
    drain_mb_queue,
    poll_the_tray,
    settle_the_tray,
    stop_window_threads,
)
from evidence_paths import evidence
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from platterpus import report_writer, rip_report
from platterpus.adapters.ctdb_client import CTDBClient, CtdbLookupResult
from platterpus.adapters.derived_verify import DerivedVerifyResult
from platterpus.adapters.metaflac import MetaflacAdapter
from platterpus.adapters.musicbrainz_client import (
    MusicBrainzClient,
    ReleaseDetail,
    ReleaseSummary,
    TocSignature,
    TrackSummary,
)
from platterpus.adapters.rip_backend import (
    DiscInfo,
    RipBackend,
    RipError,
    RipHandle,
    RipMetadata,
)
from platterpus.config import Config
from platterpus.ctdb.verify import CtdbVerifyResult, Verdict
from platterpus.deps.manager import DependencyManager
from platterpus.drive_access import DriveAccessDiagnosis
from platterpus.drive_profiles import (
    Confidence,
    DriveProfile,
    OffsetRecord,
    OffsetSource,
    compute_fingerprint,
)
from platterpus.error_positions import NOTE
from platterpus.log_buffer import SessionLogBuffer, set_session_buffer
from platterpus.parsers.drive_list import DriveDescriptor
from platterpus.parsers.rip_log import AccurateRipResult, RipLog, TrackResult
from platterpus.paths import LOG_PATH
from platterpus.record_drive_declared import NOTE as DRIVE_DECLARED_NOTE
from platterpus.ui import message_boxes
from platterpus.ui.main_window import MainWindow, _fidelity_summary
from platterpus.ui.main_window_rip import TaggingResult
from platterpus.ui.release_picker import ReleasePickerDialog

# --- Fakes ---------------------------------------------------------------


class _FakeBackend(RipBackend):
    def __init__(self) -> None:
        self.drives: list[DriveDescriptor] = []
        self.disc_info_return: DiscInfo = DiscInfo()
        self.disc_info_raises: Exception | None = None
        self.disc_info_calls: list[str] = []

    def list_drives(self) -> list[DriveDescriptor]:
        return self.drives

    def disc_info(self, drive: str) -> DiscInfo:
        self.disc_info_calls.append(drive)
        if self.disc_info_raises:
            raise self.disc_info_raises
        return self.disc_info_return

    def rip(
        self,
        drive: str,
        release_id: str,
        output_dir: Path,
        track_template: str,
        unknown: bool = False,
        **kwargs: object,
    ) -> RipHandle:
        raise NotImplementedError  # the rip tests don't reach here

    def version(self) -> str:
        return "fake 0.0.0"

    # Claim to self-verify by default so the generic rip tests
    # don't trip the post-rip FLAC-verify path; the verify path has its own test
    # that flips this to False.
    self_verifies = True

    def self_verifies_encode(self) -> bool:
        return self.self_verifies


class _FakeMb(MusicBrainzClient):
    def __init__(self) -> None:
        self.disc_id_calls: list[str] = []
        self.toc_calls: list[TocSignature] = []
        self.mbid_calls: list[str] = []
        self.disc_id_calls: list[str] = []
        self.disc_id_result: list[ReleaseSummary] = []
        self.mbid_result: ReleaseDetail | None = None

    def releases_by_disc_id(self, disc_id: str) -> list[ReleaseSummary]:
        self.disc_id_calls.append(disc_id)
        return self.disc_id_result

    def releases_by_toc(self, toc: TocSignature) -> list[ReleaseSummary]:
        self.toc_calls.append(toc)
        return []

    def release_by_mbid(
        self,
        mbid: str,
        *,
        disc_id: str = "",
        disc_track_count: int | None = None,
    ) -> ReleaseDetail:
        self.mbid_calls.append(mbid)
        self.disc_id_calls.append(disc_id)
        assert self.mbid_result is not None
        return self.mbid_result

    def set_user_agent(self, app: str, version: str, contact: str) -> None:
        pass


def _detail() -> ReleaseDetail:
    return ReleaseDetail(
        summary=ReleaseSummary(
            mbid="some-mbid",
            title="Album",
            artist_credit="Artist",
            date="2024",
            track_count=2,
            genre="Rock",
        ),
        tracks=(
            TrackSummary(number=1, title="One", isrc="AAAAA0000001"),
            TrackSummary(number=2, title="Two"),
        ),
    )


def _mb_answering_a_fetch() -> _FakeMb:
    """A `_FakeMb` whose release fetch has an answer.

    A test that makes the window settle on a release (one candidate, or a picker
    answered) starts a REAL queued `fetch_release` on `_mb_thread`. With the
    default fake that fetch asserts on the worker thread, PySide prints the
    traceback and swallows it, and the run stayed green while printing it
    (TASKS R107). The harness now fails a test whose slot raised, so a test that
    reaches the fetch gives it something to return.
    """
    mb = _FakeMb()
    mb.mbid_result = _detail()
    return mb


def _make_window(
    qapp: QApplication,
    backend: _FakeBackend | None = None,
    mb_client: _FakeMb | None = None,
    config: Config | None = None,
    save_cfg: Any = None,
) -> MainWindow:
    backend = backend or _FakeBackend()
    mb_client = mb_client or _FakeMb()
    return MainWindow(
        config=config or Config(),
        backend=backend,
        mb_client=mb_client,
        metaflac=MetaflacAdapter(),
        dependency_manager=DependencyManager(specs=[]),
        save_config=save_cfg or (lambda _: None),
    )


@pytest.fixture()
def teardown_threads(qapp: QApplication):
    """Make sure any QThreads owned by windows are stopped before next test."""
    created: list[MainWindow] = []

    def factory(**kwargs: Any) -> MainWindow:
        window = _make_window(qapp, **kwargs)
        created.append(window)
        return window

    yield factory

    for window in created:
        # The joins live in `conftest.stop_window_threads` — one copy, because a
        # second one is a second chance to forget a thread, and forgetting one
        # segfaults the process during a later test's GC (2026-07-28).
        stop_window_threads(window)
        window.deleteLater()


# --- Construction --------------------------------------------------------


def test_constructs_without_crashing(teardown_threads) -> None:
    from platterpus import __version__

    window = teardown_threads()
    # The title carries the running version at a glance (v0.4.18 provenance).
    assert window.windowTitle() == f"Platterpus {__version__}"


def test_central_widget_contains_main_widgets(teardown_threads) -> None:
    """The five primary widgets are wired into the central layout."""
    window = teardown_threads()
    # Just check that the references are populated. Exhaustive layout
    # assertion would be brittle; the existence + types are what matter.
    assert window._drive_picker is not None
    assert window._disc_info_panel is not None
    assert window._track_table is not None
    assert window._rip_controls is not None
    assert window._rip_progress is not None


def test_menus_have_settings_but_not_duplicate_dep_check(teardown_threads) -> None:
    window = teardown_threads()
    menubar = window.menuBar()
    actions: list[str] = []
    for menu in menubar.findChildren(type(menubar.addMenu("tmp"))):
        for action in menu.actions():
            actions.append(action.text())
    # Configure Platterpus… under the Settings menu since TASKS R348.
    assert "&Configure Platterpus…" in actions, actions
    # The dependency check has ONE home: Tools → Check dependencies since R348
    # (a Settings button, then Setup & Updates, before). Never two doors.
    dep = [text for text in actions if "dependencies" in text.lower()]
    assert dep == ["Check &dependencies"], dep


def test_everyday_actions_have_keyboard_shortcuts(teardown_threads) -> None:
    # Quit / Settings / User Guide carry the platform-standard shortcuts so the
    # keyboard reaches them without hunting the menus (a11y, principle #10).
    from PySide6.QtGui import QKeySequence

    window = teardown_threads()
    menubar = window.menuBar()
    by_text: dict[str, object] = {}
    for menu in menubar.findChildren(type(menubar.addMenu("tmp"))):
        for action in menu.actions():
            if action.text():
                by_text[action.text()] = action

    def _shortcut_for(needle: str) -> QKeySequence:
        action = next(a for text, a in by_text.items() if needle in text)
        return action.shortcut()

    # Each resolves to a non-empty platform sequence (don't hard-code the keys;
    # StandardKey maps them per platform).
    assert not _shortcut_for("Quit").isEmpty()
    assert not _shortcut_for("Configure Platterpus").isEmpty()
    assert not _shortcut_for("User Guide").isEmpty()


# --- Drive change → disc_info → MB lookup pipeline -----------------------


def test_drive_change_runs_disc_info_off_thread_and_populates(
    teardown_threads,
    qapp,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end of the threaded drive-change path: _on_drive_changed starts
    a DiscInfoWorker, disc_info runs off the GUI thread, and the cascade
    populates the panel + kicks off the MB lookup."""
    backend = _FakeBackend()
    backend.disc_info_return = DiscInfo(
        cddb_disc_id="abc",
        musicbrainz_disc_id="mb-id",
    )
    mb = _FakeMb()
    window = teardown_threads(backend=backend, mb_client=mb)
    monkeypatch.setattr(window, "open_unknown_album_dialog", lambda: False)

    window._on_drive_changed("/dev/sr0")
    assert window._disc_info_thread is not None  # probe started off-thread

    # Pump the event loop until the disc probe finishes AND the MB query has
    # run on the MB worker thread (disc_id_calls records it) AND the result has
    # round-tripped back to the panel. The MB lookup is now genuinely async —
    # _on_disc_info_ready clears the disc thread ref then *emits* to the MB
    # worker — so waiting on the disc thread alone is not enough.
    deadline = time.monotonic() + 8.0
    while (
        window._disc_info_thread is not None or mb.disc_id_calls == []
    ) and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    # Flush the queued releases_returned → _on_mb_releases round-trip.
    for _ in range(50):
        qapp.processEvents()
        time.sleep(0.002)

    assert backend.disc_info_calls == ["/dev/sr0"]  # probed off-thread
    assert mb.disc_id_calls == ["mb-id"]  # MB query ran off-thread, not on GUI
    assert window._disc_info_panel._mb_id_value.text() == "mb-id"
    assert window._disc_info_panel._cddb_id_value.text() == "abc"
    assert "MusicBrainz" in window._disc_info_panel._mb_match_value.text()


def test_mb_lookup_runs_off_the_gui_thread(
    teardown_threads,
    qapp,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: a MusicBrainz lookup must run on the MB worker thread, not
    the GUI thread (a direct slot call on a moved-to-thread worker would run on
    the caller's thread and freeze the window on a slow lookup)."""
    import threading

    gui_ident = threading.get_ident()
    call_idents: list[int] = []

    class _IdentMb(_FakeMb):
        def releases_by_disc_id(self, disc_id: str) -> list[ReleaseSummary]:
            call_idents.append(threading.get_ident())
            return super().releases_by_disc_id(disc_id)

    window = teardown_threads(backend=_FakeBackend(), mb_client=_IdentMb())
    monkeypatch.setattr(window, "open_unknown_album_dialog", lambda: False)

    window._on_disc_info_ready("/dev/sr0", DiscInfo(musicbrainz_disc_id="mb-id"))

    deadline = time.monotonic() + 8.0
    while call_idents == [] and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)

    assert call_idents, "MB lookup never ran"
    assert call_idents[0] != gui_ident  # ran on the worker thread, not the GUI


def test_new_disc_scan_resets_unknown_mode(teardown_threads) -> None:
    """Regression: unknown-album mode latches True when a disc can't be
    identified; a new disc scan must clear it, or a later identified disc would
    rip through the unknown path (MBID dropped, generic filenames)."""
    window = teardown_threads(backend=_FakeBackend(), mb_client=_FakeMb())
    window._rip_controls.set_unknown_mode(True)  # a prior unknown rip latched it
    assert window._rip_controls.is_unknown_mode() is True

    window._start_disc_info("/dev/sr0")  # a fresh scan begins

    assert window._rip_controls.is_unknown_mode() is False


def test_a_rescan_stops_the_old_probe_as_superseded_not_as_a_fault(
    teardown_threads: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The call site half of TASKS (rig run 2026-08-20).

    `stop_thread` logs a declared supersession at INFO, and that only helps if
    the one caller that abandons by design declares it. The recorder stands in
    for `stop_thread` so the fake "still running" probe is never put in the
    module's abandoned list, where it would outlive this test.
    """
    from platterpus import workers

    calls: list[dict[str, object]] = []
    real_stop_thread = workers.stop_thread

    def recorder(thread: object, worker: object = None, **kwargs: object) -> None:
        calls.append({"thread": thread, **kwargs})

    window = teardown_threads(backend=_FakeBackend(), mb_client=_FakeMb())
    old_probe = type("RunningProbe", (), {"isRunning": lambda self: True})()
    window._disc_info_thread = old_probe
    window._disc_info_worker = None
    monkeypatch.setattr(workers, "stop_thread", recorder)
    try:
        window._start_disc_info("/dev/sr0")
    finally:
        # Restored before teardown, which stops the NEW probe for real.
        monkeypatch.setattr(workers, "stop_thread", real_stop_thread)

    superseding = [c for c in calls if c["thread"] is old_probe]
    assert len(superseding) == 1, calls
    assert superseding[0]["wait_ms"] == 0, "the no-wait supersession changed"
    assert "newer" in str(superseding[0].get("superseded_by", "")), (
        "the rescan no longer declares the old probe superseded, so its planned "
        "abandonment is logged as a WARNING again"
    )


def test_a_rescan_frees_the_superseded_probes_drive_before_the_new_probe(
    teardown_threads: Any,
    monkeypatch: pytest.MonkeyPatch,
    drive_frees: list[tuple[str, str]],
) -> None:
    """The superseded probe's `cyanrip -I` in the container outlives its cancel.

    On the owner's rig (2026-11-05) it read beside its replacement. The new
    worker is handed the old probe's drive to free before it reads, and does.
    """
    from platterpus import workers
    from platterpus.workers.disc_info_worker import DiscInfoWorker

    real_stop_thread = workers.stop_thread
    window = teardown_threads(backend=_FakeBackend(), mb_client=_FakeMb())
    old_probe = type("RunningProbe", (), {"isRunning": lambda self: True})()
    window._disc_info_thread = old_probe
    old_worker = DiscInfoWorker(_FakeBackend(), "/dev/sr0")
    # Connected as `_start_disc_info` connects a real probe, so the supersession
    # disconnects what is there rather than warning about what is not.
    old_worker.finished.connect(window._on_disc_info_ready)
    old_worker.failed.connect(window._on_disc_info_failed)
    window._disc_info_worker = old_worker
    monkeypatch.setattr(workers, "stop_thread", lambda *a, **k: None)
    try:
        window._start_disc_info("/dev/sr0")
    finally:
        monkeypatch.setattr(workers, "stop_thread", real_stop_thread)

    assert window._disc_info_worker._free_first == "/dev/sr0"
    deadline = time.monotonic() + 5.0
    while not drive_frees and time.monotonic() < deadline:
        time.sleep(0.01)
    assert drive_frees == [("probe", "/dev/sr0")], drive_frees


def test_no_drive_is_freed_under_a_rip_or_a_script_ripper_call(
    teardown_threads: Any,
) -> None:
    """The free is a device-scoped SIGKILL that cannot tell a probe's reader from
    a rip's; a rip's own stop is graceful, so a probe's free must stand aside."""
    from platterpus.workers.disc_info_worker import DiscInfoWorker

    window = teardown_threads(backend=_FakeBackend(), mb_client=_FakeMb())
    old_probe = type("RunningProbe", (), {"isRunning": lambda self: True})()
    window._disc_info_thread = old_probe
    window._disc_info_worker = DiscInfoWorker(_FakeBackend(), "/dev/sr0")
    try:
        assert window._superseded_probe_device() == "/dev/sr0", "the floor"
        window._rip_thread = object()
        assert window._superseded_probe_device() == ""
        window._rip_thread = None
        busy = type("Runner", (), {"cyanrip_in_flight": True})()
        window._script_console = type("Console", (), {"runner": busy})()
        assert window._superseded_probe_device() == ""
    finally:
        window._rip_thread = None
        window._script_console = None
        window._disc_info_thread = None
        window._disc_info_worker = None


def test_closing_with_a_probe_reading_frees_its_drive_as_exit_work(
    teardown_threads: Any,
    monkeypatch: pytest.MonkeyPatch,
    drive_frees: list[tuple[str, str]],
) -> None:
    """At close the probe's cancel kills its host side; the drive is freed as
    exit work, so the exit check reports what is left AFTER it (the rig,
    2026-11-05: `exit check: /dev/sr0 is STILL HELD ...`)."""
    from platterpus import exit_work, workers
    from platterpus.workers.disc_info_worker import DiscInfoWorker

    real_stop_thread = workers.stop_thread
    window = teardown_threads(backend=_FakeBackend(), mb_client=_FakeMb())
    old_probe = type("RunningProbe", (), {"isRunning": lambda self: True})()
    window._disc_info_thread = old_probe
    window._disc_info_worker = DiscInfoWorker(_FakeBackend(), "/dev/sr0")

    def stop_all_but_the_fake(thread: object, *args: object, **kwargs: object) -> None:
        if thread is not old_probe:
            real_stop_thread(thread, *args, **kwargs)  # type: ignore[arg-type]  # passthrough

    monkeypatch.setattr(workers, "stop_thread", stop_all_but_the_fake)
    window.close()
    window._disc_info_thread = None
    window._disc_info_worker = None
    assert exit_work.wait()
    assert drive_frees == [("probe", "/dev/sr0")], drive_frees


def test_disc_info_ready_no_mb_id_shows_blank_track_rows(
    teardown_threads,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unknown disc (no MB ID) still shows numbered blank rows.

    The ripper reports the track count even for a disc MusicBrainz can't
    identify; we render that many rows so the user sees the disc. (Drives the
    cascade handler directly — the threaded probe is covered above.)"""
    window = teardown_threads(backend=_FakeBackend())
    prompted: list[bool] = []
    monkeypatch.setattr(
        window,
        "open_unknown_album_dialog",
        lambda: prompted.append(True) or False,
    )

    window._on_disc_info_ready("/dev/sr0", DiscInfo(num_tracks=16))

    assert len(window._track_table.tracks()) == 16
    assert window._track_table.tracks()[0].number == 1
    assert window._track_table.tracks()[0].title == "Track 01"
    assert prompted == [True]  # unknown-album flow was offered


def test_disc_info_ready_zero_mb_results_shows_blank_track_rows(
    teardown_threads,
    qapp,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A disc with an MB ID but no registered release also gets blank rows.

    The MB lookup runs on the worker thread, so the no-match cascade
    (_on_mb_releases([]) → _handle_no_mb_match → placeholder rows) lands after
    the query round-trips — pump the event loop until it does."""
    window = teardown_threads(backend=_FakeBackend(), mb_client=_FakeMb())
    monkeypatch.setattr(window, "open_unknown_album_dialog", lambda: False)

    window._on_disc_info_ready(
        "/dev/sr0", DiscInfo(musicbrainz_disc_id="mb-id", num_tracks=12)
    )

    deadline = time.monotonic() + 8.0
    while len(window._track_table.tracks()) != 12 and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)

    assert len(window._track_table.tracks()) == 12


def test_mb_lookup_error_falls_back_to_placeholder_rows(
    teardown_threads,
) -> None:
    """A MusicBrainz lookup failure (e.g. the AppImage TLS bug) must not
    leave the track table empty — show numbered placeholder rows instead."""
    backend = _FakeBackend()
    backend.disc_info_return = DiscInfo(musicbrainz_disc_id="mb-id", num_tracks=10)
    window = teardown_threads(backend=backend)
    # Simulate disc_info having recorded the track count, then the worker
    # erroring out (as the SSL CERTIFICATE_VERIFY_FAILED did).
    window._current_num_tracks = 10
    window._current_disc_id = "mb-id"  # the disc the (failed) lookup was for
    window._on_mb_error(
        "mb-id", "MB disc-id lookup failed: SSL CERTIFICATE_VERIFY_FAILED"
    )

    assert len(window._track_table.tracks()) == 10
    assert "error" in window._disc_info_panel._mb_match_value.text().lower()


def test_drive_change_handles_rip_error(teardown_threads) -> None:
    window = teardown_threads(backend=_FakeBackend())

    # The worker turns a raised RipError into the `failed` signal; here we
    # drive the failure handler directly (worker→failed routing is unit-tested
    # in test_disc_info_worker).
    window._on_disc_info_failed("/dev/sr0", "no disc")
    settle_the_tray(window)  # the panel speaks once the drive has said (R428)

    text = window._disc_info_panel._mb_match_value.text()
    assert "error" in text.lower()


# --- MB result handling --------------------------------------------------


def test_mb_releases_single_match_fetches_detail(teardown_threads) -> None:
    mb = _FakeMb()
    mb.mbid_result = _detail()
    window = teardown_threads(mb_client=mb)

    # Single-match path goes through fetch_release on the MB worker;
    # We exercise it via the slot directly to avoid thread timing. The context
    # (disc-id) must match the current disc or the result is dropped as stale.
    window._current_disc_id = "mb-id"
    summary = ReleaseSummary(mbid="some-mbid", title="Album", artist_credit="Artist")
    window._on_mb_releases("mb-id", [summary])

    # The fetch is queued via signal; we can't deterministically observe
    # mbid_result without driving the event loop. Instead, assert that
    # the panel was updated.
    text = window._disc_info_panel._mb_match_value.text()
    assert "1 match" in text


def test_mb_release_detail_populates_track_table(teardown_threads) -> None:
    window = teardown_threads()

    window._current_disc_id = "mb-id"  # match the fetch context
    window._on_mb_release_detail("mb-id", _detail())

    assert window._track_table.album_metadata().artist == "Artist"
    assert len(window._track_table.tracks()) == 2
    assert window._current_release_id == "some-mbid"


def test_applying_a_release_updates_the_panels_musicbrainz_line(
    teardown_threads,
) -> None:
    """The wiring, not just the method. Regression (rig, 2026-08-18, app 0.6.16).

    `DiscInfoPanel.set_mb_applied` exists and is unit-tested next door, and that
    proves nothing on its own: this repo has shipped a fully-implemented
    `RipHandle.cancel` that was *called from nowhere* (`CLAUDE.md` rule #9). The
    defect here was exactly that shape — the panel kept saying "2 matches found —
    pick one" after a release had been chosen, its tags applied and the track
    table filled, because the slot that applies the release never told the panel.

    So this asserts against the panel's rendered text after driving the real
    slot, which is the only claim that covers both halves.
    """
    window = teardown_threads()
    window._current_disc_id = "mb-id"

    # Put the panel in the ambiguous state directly rather than through
    # `_on_mb_releases`: with two candidates that slot opens the release picker
    # with `dialog.exec()`, a MODAL, and an unattended test has nobody to answer
    # it — the first version of this test hung the suite for exactly that reason.
    # The state under test is the panel's, and this is the honest way to reach it
    # without also asserting things about a dialog this test is not about.
    window._disc_info_panel.set_mb_matches(
        [
            ReleaseSummary(mbid="some-mbid", title="Album", artist_credit="Artist"),
            ReleaseSummary(mbid="other", title="Album B", artist_credit="Artist B"),
        ]
    )
    assert "pick one" in window._disc_info_panel._mb_match_value.text()

    window._on_mb_release_detail("mb-id", _detail())

    text = window._disc_info_panel._mb_match_value.text()
    assert "pick one" not in text, (
        f"the panel still instructs the user to choose after they chose: {text!r}"
    )
    assert "Artist" in text and "Album" in text, text


def test_a_stale_release_detail_does_not_rewrite_the_panel_line(
    teardown_threads,
) -> None:
    """The new panel update must sit INSIDE the staleness guard.

    A fix that makes a slot do more work is a fix that can make it do that work
    on the path the slot was already built to reject. A late detail for disc A
    must not relabel disc B's panel any more than it may retag disc B's tracks —
    the wrong-album bug, arriving through the line added to fix a different one.
    """
    mb = _mb_answering_a_fetch()
    window = teardown_threads(mb_client=mb)
    window._current_disc_id = "disc-B"
    # One candidate, so the window fetches it: that fetch runs on `_mb_thread`.
    window._on_mb_releases(
        "disc-B", [ReleaseSummary(mbid="b", title="B", artist_credit="Beta")]
    )
    assert drain_mb_queue(window), "the fetch for disc B never ran"
    assert mb.mbid_calls == ["b"]
    before = window._disc_info_panel._mb_match_value.text()

    window._on_mb_release_detail("disc-A", _detail())

    assert window._disc_info_panel._mb_match_value.text() == before, (
        "a dropped stale result still rewrote the MusicBrainz line"
    )


def test_stale_mb_result_dropped_after_disc_change(teardown_threads) -> None:
    """Regression (#6): a MusicBrainz lookup fired for disc A can return *after*
    the user swapped to disc B. Each result echoes the disc-id it was fired for;
    if that no longer matches the disc on screen it must be dropped — otherwise
    disc A's release would repopulate disc B's tracks/release-id, tagging the
    new disc with the previous disc's metadata (the wrong-album bug)."""
    window = teardown_threads()
    window._current_disc_id = "disc-B"  # disc B is now on screen

    # A late candidate list for the *previous* disc A must be ignored.
    stale = ReleaseSummary(mbid="a-mbid", title="Album A", artist_credit="Artist A")
    window._on_mb_releases("disc-A", [stale])
    assert window._last_mb_answer == ("", 0)  # not stored

    # A late release-detail for disc A must be ignored too — no wrong-album tag.
    window._on_mb_release_detail("disc-A", _detail())
    assert window._current_release_id == ""
    assert len(window._track_table.tracks()) == 0

    # A late error for disc A must not overwrite disc B's panel.
    window._on_mb_error("disc-A", "network down")
    assert "error" not in window._disc_info_panel._mb_match_value.text().lower()

    # The matching disc-B result IS applied.
    window._on_mb_release_detail("disc-B", _detail())
    assert window._current_release_id == "some-mbid"


def test_a_rescan_between_opening_the_picker_and_answering_it_keeps_the_answer(
    teardown_threads,
) -> None:
    """**The rig failure of 2026-08-27, and it cost the whole run.**

    Measured from the operator's log:

        19:43:06,182  drive changed -> `_start_disc_info` clears
                      `_current_disc_id` and starts a fresh DiscInfoWorker
        19:43:06,432  the release picker (already open) is answered
        19:43:06,435  the release fetch is emitted for that disc
        19:43:06,928  the detail lands, `_current_disc_id` is STILL "" because
                      the new worker has not finished -> dropped as stale

    Zero track rows ever loaded and the script aborted at section E's
    precondition. The disc never changed: a rescan of the SAME disc landed
    inside the window between opening the picker and answering it.

    The predicate asked *"is this for the disc on screen?"* and got *"there is
    no disc on screen"*, which is not the same as *"this is for a different
    disc"* — and only the second is stale. `CLAUDE.md`: *what pins my input?*
    """
    window = teardown_threads()

    # The picker was opened and answered for this disc.
    window._current_disc_id = "disc-A"
    window._mb_release_chosen_for = "disc-A"

    # A concurrent rescan of the SAME disc empties the field mid-flight.
    window._current_disc_id = ""

    window._on_mb_release_detail("disc-A", _detail())
    assert window._current_release_id == "some-mbid", (
        "the detail we ourselves asked for was dropped while a rescan had the "
        "disc-id transiently empty — this is the rig failure"
    )
    assert len(window._track_table.tracks()) > 0, "no track rows loaded"


def test_a_real_disc_swap_still_rejects_the_previous_discs_detail(
    teardown_threads,
) -> None:
    """The half the fix must not trade away.

    Relaxing staleness for `_mb_release_chosen_for` would be a wrong-album bug if
    that marker survived a disc change. It does not — `_start_disc_info` clears it
    alongside `_current_disc_id` — so this drives the real swap path rather than
    asserting the pairing by reading the source.
    """
    window = teardown_threads()
    window._current_disc_id = "disc-A"
    window._mb_release_chosen_for = "disc-A"

    # A genuine swap goes through the reset that clears BOTH.
    window._start_disc_info("/dev/sr0")
    assert window._current_disc_id == ""
    assert window._mb_release_chosen_for == "", (
        "the chosen-release marker survived a disc change; disc A's detail could "
        "now tag disc B"
    )

    window._current_disc_id = "disc-B"
    window._on_mb_release_detail("disc-A", _detail())
    assert window._current_release_id == "", "disc A's detail tagged disc B"
    assert len(window._track_table.tracks()) == 0


def test_a_dropped_detail_unanswers_the_disc_so_the_picker_can_reopen(
    teardown_threads,
) -> None:
    """The belt, and the half that turned a duplicate picker into NO tracks.

    The already-answered guard added 2026-08-26 refuses a second picker for a
    disc a release was chosen for. That is right — but if the first choice's
    detail is then discarded, nothing loads the tracks and nothing can ask again.
    On the rig the recovery lookup arrived 5 seconds later and was suppressed by
    our own guard. A dropped answer must un-answer the question.
    """
    window = teardown_threads()
    window._current_disc_id = "disc-B"  # a different disc is on screen
    window._mb_release_chosen_for = "disc-A"  # but disc A was answered earlier

    window._on_mb_release_detail("disc-A", _detail())
    assert window._current_release_id == "", "stale detail was applied"
    assert window._mb_release_chosen_for == "", (
        "the disc is still marked answered after its answer was thrown away, so "
        "the recovery picker stays suppressed and no tracks can ever load"
    )


def test_a_FAILED_FETCH_unanswers_the_disc_so_the_picker_can_reopen(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The error path, which the belt above never covered (2026-09-25).

    The chosen marker is set BEFORE the fetch is emitted. When that fetch
    failed, the disc stayed marked answered with no answer loaded, and the next
    lookup for it was refused as "already chosen": placeholder rows, and no way
    to ask again short of a Rescan. The recovery lookup is driven here, so the
    test is about the user's symptom and not only the marker.
    """
    window = teardown_threads()
    window._current_disc_id = "disc-A"
    window._current_num_tracks = 3
    window._mb_release_chosen_for = "disc-A"  # the user chose; the fetch is out

    window._on_mb_release_fetch_failed("disc-A", "server gone")
    assert window._mb_release_chosen_for == "", "still marked answered"
    assert [t.title for t in window._track_table.tracks()] == [
        "Track 01",
        "Track 02",
        "Track 03",
    ]

    fetched: list[tuple[str, str]] = []
    monkeypatch.setattr(
        window, "_fetch_release_detail", lambda mbid, ctx: fetched.append((mbid, ctx))
    )
    window._on_mb_releases("disc-A", _releases(1))
    assert fetched == [("mbid-0", "disc-A")], (
        "the recovery lookup was refused, so the disc can never load its tracks"
    )


def test_a_REDUNDANT_lookup_failure_keeps_the_release_already_chosen(
    teardown_threads,
) -> None:
    """Two lookups can race for one disc. When the first was answered, the second
    one failing used to overwrite the chosen release's tracks with placeholders."""
    window = teardown_threads()
    window._current_disc_id = "disc-A"
    window._current_num_tracks = 2
    window._mb_release_chosen_for = "disc-A"
    window._on_mb_release_detail("disc-A", _detail())
    assert [t.title for t in window._track_table.tracks()] == ["One", "Two"]

    window._on_mb_error("disc-A", "timed out")
    assert [t.title for t in window._track_table.tracks()] == ["One", "Two"], (
        "a redundant lookup's failure replaced the chosen release with placeholders"
    )
    assert window._mb_release_chosen_for == "disc-A"


def test_a_lookup_failure_for_an_UNANSWERED_disc_still_shows_placeholders(
    teardown_threads,
) -> None:
    """The other half: the redundant-lookup rule must not swallow a real failure."""
    window = teardown_threads()
    window._current_disc_id = "disc-A"
    window._current_num_tracks = 2
    window._on_mb_error("disc-A", "timed out")
    assert [t.title for t in window._track_table.tracks()] == ["Track 01", "Track 02"]


def test_no_musicbrainz_answer_rewrites_the_table_or_opens_a_modal_UNDER_A_RIP(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A running rip owns the track table (TASKS `stateful:table-immutable-during-rip`
    and `stateful:no-modal-during-rip`, 2026-09-25).

    An unknown-album rip is tagged from a snapshot of the table taken when it
    finishes, so every MusicBrainz path that could land mid-rip is driven here:
    a release detail, a lookup error, a fetch failure, several candidates (which
    would open the picker) and none (which would open the unknown-album dialog).
    """
    window = teardown_threads()
    window._current_disc_id = "disc-A"
    window._current_num_tracks = 2
    window._track_table.set_placeholder_tracks(2)
    before = [t.title for t in window._track_table.tracks()]

    def _no_modal(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a modal opened over a running rip")

    monkeypatch.setattr(ReleasePickerDialog, "exec", _no_modal)
    monkeypatch.setattr(window, "open_unknown_album_dialog", _no_modal)
    window._rip_worker = object()  # type: ignore[assignment]  # a rip is running
    window._track_table.set_locked(True)
    try:
        window._mb_release_chosen_for = "disc-A"
        window._on_mb_release_detail("disc-A", _detail())
        assert window._mb_release_chosen_for == "", (
            "the dropped detail must un-answer the disc, so a Rescan asks again"
        )
        window._on_mb_error("disc-A", "timed out")
        window._on_mb_release_fetch_failed("disc-A", "server gone")
        window._on_mb_releases("disc-A", _releases(3))
        window._on_mb_releases("disc-A", [])
    finally:
        window._rip_worker = None
        window._track_table.set_locked(False)
    assert [t.title for t in window._track_table.tracks()] == before
    assert window._current_release_detail is None, "a detail was applied mid-rip"

    # NOT satisfied by a window that ignores MusicBrainz altogether: with the rip
    # over, the same detail loads.
    window._on_mb_release_detail("disc-A", _detail())
    assert [t.title for t in window._track_table.tracks()] == ["One", "Two"]


# --- Rip request: validation gate ---------------------------------------


def test_rip_requested_blocked_when_track_table_invalid(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Empty track table fails validation; a warning is shown and no
    rip worker is spun up."""
    window = teardown_threads()

    # Offset IS configured here so we exercise the track-table guard, not the
    # read-offset guard that now precedes it.
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _override: True
    )

    warnings: list[tuple[str, str]] = []

    def fake_warning(parent: Any, title: str, text: str) -> Any:
        warnings.append((title, text))
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr("platterpus.ui.message_boxes.warning", fake_warning)

    from platterpus.workers.rip_worker import RipParameters

    params = RipParameters(
        drive="/dev/sr0",
        release_id="x",
        output_dir=Path("/tmp"),
        track_template="t",
    )
    window._on_rip_requested(params)

    assert warnings  # at least one warning was raised
    assert window._rip_worker is None


def test_rip_requested_blocked_when_a_track_file_name_is_over_255_bytes(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R88: Start passes the track table the names the rip will need, and
    an over-long one is refused before any worker exists, naming the track and
    its byte count. Without `_rip_naming_for` in the Start path the rip would
    start and cyanrip would fail at file creation after reading the track."""
    from test_ui_track_table import _detail

    window = teardown_threads()
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _override: True
    )
    warnings: list[tuple[str, str]] = []

    def fake_warning(parent: Any, title: str, text: str) -> Any:
        warnings.append((title, text))
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr("platterpus.ui.message_boxes.warning", fake_warning)
    window._track_table.set_release(_detail())
    window._track_table.edit_track_title(2, "日" * 90)
    window._on_rip_requested(_known_params(Path("/tmp/unused")))

    assert window._rip_worker is None
    assert [title for title, _text in warnings] == ["Cannot start rip"]
    assert warnings[0][1].startswith("Track 2’s file name would be 279 bytes")


def test_rip_naming_carries_the_rip_snapshot_and_the_derived_extension(
    teardown_threads, tmp_path: Path
) -> None:
    from test_ui_track_table import _detail

    window = teardown_threads(config=Config(output_format="wavpack"))
    window._track_table.set_release(_detail())
    params = _known_params(tmp_path)
    naming = window._rip_naming_for(params)
    assert naming.metadata == window._rip_metadata_for(params)
    assert naming.track_template == params.track_template
    assert naming.derived_extension == "wv"
    assert naming.only_tracks == ()


def test_rip_requested_in_unknown_mode_skips_validation(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unknown-mode rips don't need pre-populated track metadata."""
    backend = _FakeBackend()
    # We intercept the rip() call so we don't actually fork a process.
    captured: list[dict[str, Any]] = []

    class _StubHandle:
        def log_lines(self) -> Any:
            return iter(())

        def wait(self, timeout: Any = None) -> int:
            return 0

        def cancel(self, term_timeout: float = 5.0) -> int:
            return -15

    def fake_rip(**kwargs: Any) -> Any:
        captured.append(kwargs)
        return _StubHandle()

    backend.rip = fake_rip  # type: ignore[assignment]
    window = teardown_threads(backend=backend)

    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _override: True
    )

    from platterpus.workers.rip_worker import RipParameters

    params = RipParameters(
        drive="/dev/sr0",
        release_id="",
        output_dir=Path("/tmp/unused"),
        track_template="t",
        unknown=True,
    )
    window._on_rip_requested(params)

    # Worker created; rip thread started (we don't wait for completion).
    assert window._rip_worker is not None
    # Clean up — quit the rip thread we just started.
    if window._rip_thread is not None and window._rip_thread.isRunning():
        window._rip_thread.quit()
        window._rip_thread.wait(2000)


def test_rip_requested_blocked_when_no_read_offset(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No read offset configured → the rip is blocked with a warning that
    points at the drive-setup wizard, no worker is started, and answering
    Yes opens the wizard."""

    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _override: False
    )
    window = teardown_threads()

    warnings: list[tuple[str, str]] = []

    def fake_warning(parent: Any, title: str, text: str, *args: Any) -> Any:
        warnings.append((title, text))
        return QMessageBox.StandardButton.Yes  # "open the wizard"

    monkeypatch.setattr("platterpus.ui.message_boxes.warning", fake_warning)
    opened: list[bool] = []
    monkeypatch.setattr(window, "_on_drive_setup", lambda: opened.append(True))

    from platterpus.workers.rip_worker import RipParameters

    window._on_rip_requested(
        RipParameters(
            drive="/dev/sr0",
            release_id="x",
            output_dir=Path("/tmp"),
            track_template="t",
        )
    )

    assert warnings, "a warning should be shown when no offset is configured"
    assert "offset" in (warnings[0][0] + warnings[0][1]).lower()
    # Regression (2026-10-07): this fires only for a drive whose offset is not
    # known, which is exactly when cyanrip offers no Detect button, so the
    # message used to send the user to a button that does not exist.
    assert "Detect" not in warnings[0][1]
    assert "Save offset" in warnings[0][1]
    assert window._rip_worker is None  # the rip did not start
    assert opened == [True]  # answering Yes opened the wizard


def test_auto_apply_known_offset_for_known_drive(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A drive whose offset is in the AccurateRip list is applied automatically
    (no wizard) — the user's Pioneer resolves to +667."""
    saved: list[Config] = []
    window = teardown_threads(save_cfg=saved.append)
    _pin_pioneer(window, monkeypatch)
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)

    assert window._auto_apply_known_offset() is True
    assert window._config.override_read_offset is True
    assert window._config.read_offset == 667
    assert saved and saved[-1].read_offset == 667
    # Recorded for THIS drive, from the list: the record a rip on it applies.
    decision = window._selected_drive_offset()
    assert decision.value == 667
    assert decision.record is not None
    assert decision.record.source is OffsetSource.ACCURATERIP_LIST


# --- Drive-profile ledger wiring (UX gap #6, KDD-23) ------------------------


_PIONEER = DriveDescriptor(
    device="/dev/sr0", vendor="PIONEER", model="BD-RW  BDR-209D", release="1.0"
)
_PIONEER_FP = compute_fingerprint("PIONEER", "BD-RW  BDR-209D")


def _pin_pioneer(window: MainWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    """Select the Pioneer and make its fingerprint deterministic (no sysfs)."""
    monkeypatch.setattr(window._drive_picker, "current_drive", lambda: _PIONEER)
    monkeypatch.setattr(window._drive_picker, "all_drives", lambda: [_PIONEER])
    # Don't let a real /sys/block/sr0 leak a serial/wwn into the fingerprint.
    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.read_drive_identity", lambda device: ("", "")
    )


def test_the_rip_estimate_uses_the_drives_own_rate_else_the_rigs_for_its_model(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A drive with rips of its own is estimated from them; the rig's drive model
    with none gets the rig's measurement; any other drive gets no estimate,
    because drives differ several-fold and a wrong figure is worse than none."""
    from dataclasses import replace

    from platterpus.drive_profiles import DriveProfile
    from platterpus.read_rate import ReadRate

    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    seeded = window._read_rate_for_current_drive()
    assert seeded is not None and seeded.rips == 0, "the rig's model got no seed"

    own = ReadRate(1800.0, 900.0, 4)
    window._drive_profiles.upsert(
        replace(
            DriveProfile(
                fingerprint=_PIONEER_FP, vendor="PIONEER", model="BD-RW  BDR-209D"
            ),
            read_rate=own,
        )
    )
    assert window._read_rate_for_current_drive() == own

    other = DriveDescriptor(device="", vendor="ACME", model="DVD-RW 9000", release="1")
    monkeypatch.setattr(window._drive_picker, "current_drive", lambda: other)
    assert window._read_rate_for_current_drive() is None


def test_a_finished_rip_teaches_the_drive_its_speed_but_a_uniform_rip_does_not(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a first pass that read each track once: a uniform `-Z` rip's
    extraction times hold every read, and would make the drive look slower."""
    from types import SimpleNamespace

    from platterpus.drive_profiles import DriveProfile

    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    window._drive_profiles.upsert(
        DriveProfile(fingerprint=_PIONEER_FP, vendor="PIONEER", model="BD-RW  BDR-209D")
    )
    track = SimpleNamespace(
        start_sector=0, end_sector=7499, extraction_elapsed_seconds=50.0
    )
    rip_log = SimpleNamespace(tracks=[track])  # 100 s of audio in 50 s

    window._rip_cancelled = False
    window._active_rip_params = SimpleNamespace(
        secure_rerip_matches=2, secure_rerip_dynamic=False
    )
    window._learn_read_rate(rip_log, success=True)
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.read_rate is None, "a uniform rip taught"

    window._active_rip_params = SimpleNamespace(
        secure_rerip_matches=2, secure_rerip_dynamic=True
    )
    window._learn_read_rate(rip_log, success=False)
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.read_rate is None, "a failed rip taught"

    # A disc the ladder read again: the log is its last pass's, at 2x (TASKS R456).
    from platterpus.read_speed_ladder import SpeedAttempt

    first = SpeedAttempt(1, 0, 0, clean=False)
    window._last_speed_attempts = [first, SpeedAttempt(2, 2, 0, clean=True)]
    window._learn_read_rate(rip_log, success=True)
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.read_rate is None, "a slow pass taught"

    window._last_speed_attempts = [first]
    window._learn_read_rate(rip_log, success=True)
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.read_rate is not None
    assert profile.read_rate.rips == 1 and profile.read_rate.multiple == 0.5
    window._active_rip_params = None


def test_a_track_with_paranoia_skips_does_not_teach_the_drive_its_speed(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """TASKS R63 (the plan of record, Appendix H §3): disc 1's 8,548 s track 18,
    read with 2,076 skips, made the drive read at 0.38x and the next estimate
    about 2.6 times too long. The struggled track is left out, and the log says so."""
    import logging
    from types import SimpleNamespace

    from platterpus.drive_profiles import DriveProfile

    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    window._drive_profiles.upsert(
        DriveProfile(fingerprint=_PIONEER_FP, vendor="PIONEER", model="BD-RW  BDR-209D")
    )
    clean = SimpleNamespace(
        start_sector=0, end_sector=7499, extraction_elapsed_seconds=50.0
    )
    hard = SimpleNamespace(
        start_sector=7500,
        end_sector=14999,
        extraction_elapsed_seconds=8548.0,
        paranoia_counts={"READ": 519522, "SKIP": 2076},
    )
    window._rip_cancelled = True  # the run's time limit stopped it
    window._active_rip_params = SimpleNamespace(
        secure_rerip_matches=2, secure_rerip_dynamic=True
    )
    with caplog.at_level(logging.INFO):
        window._learn_read_rate(SimpleNamespace(tracks=[clean, hard]), success=False)
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.read_rate is not None
    assert profile.read_rate.multiple == 0.5, profile.read_rate
    assert "left out 1 track(s) with paranoia skips" in caplog.text
    window._active_rip_params = None


def test_rip_lock_greys_conflicting_ui(teardown_threads) -> None:
    """During a rip the drive picker and conflicting menu actions grey out; Quit
    stays available (it force-stops on exit). Unlock restores.

    The **track table is deliberately excluded** from the greying. It used to be
    disabled too, and a disabled QTableView ignores the wheel and the arrow
    keys, so the list could not be scrolled for the whole rip — see
    `test_the_track_list_stays_scrollable_while_a_rip_runs`. It is locked
    read-only instead, which is what "don't let them edit it mid-rip" actually
    required.
    """
    window = teardown_threads()
    # Everything usable before a rip.
    assert window._drive_picker.isEnabled()
    assert window._track_table.isEnabled()
    assert all(a.isEnabled() for a in window._rip_locked_actions)

    window._set_rip_lock(True)
    assert not window._drive_picker.isEnabled()
    assert window._track_table.isEnabled(), "read-only, not disabled — it must scroll"
    assert all(not a.isEnabled() for a in window._rip_locked_actions)

    window._set_rip_lock(False)
    assert window._drive_picker.isEnabled()
    assert window._track_table.isEnabled()
    assert all(a.isEnabled() for a in window._rip_locked_actions)


def test_auto_apply_records_accuraterip_provenance(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)

    window._auto_apply_known_offset()

    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None
    assert profile.offset is not None
    assert profile.offset.value == 667
    assert profile.offset.source is OffsetSource.ACCURATERIP_LIST


def test_manual_save_records_manual_provenance(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)

    window._on_manual_offset_saved(123)

    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None
    assert profile.offset is not None
    assert profile.offset.value == 123
    assert profile.offset.source is OffsetSource.MANUAL


def test_detection_recorded_records_offset_find_and_cache(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    result = SimpleNamespace(offset=667, can_defeat_cache=True)

    window._on_detection_recorded(result)

    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None
    assert profile.offset is not None
    assert profile.offset.source is OffsetSource.OFFSET_FIND
    assert profile.offset.value == 667
    assert profile.cache_defeat is True


def test_record_drive_fact_does_not_mutate_config(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recording a fact never touches Config.read_offset / override.

    Since 2026-11-12 the drive's record IS its offset, and the config's
    ``read_offset`` is only a mirror that `_set_read_offset_override` alone
    writes; the master switch is the user's. A recorder that wrote either would
    be a second writer of the same fact (KDD-23 as amended).
    """
    saved: list[Config] = []
    window = teardown_threads(save_cfg=saved.append)
    _pin_pioneer(window, monkeypatch)

    window._record_drive_fact(
        _PIONEER, offset_value=667, source=OffsetSource.ACCURATERIP_LIST
    )

    assert window._config.read_offset == 0
    assert window._config.override_read_offset is False
    assert saved == []  # the recorder never writes config


def test_drive_change_populates_offset_provenance(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    # No offset configured in the sandbox, but a prior AccurateRip record:
    window._record_drive_fact(
        _PIONEER, offset_value=667, source=OffsetSource.ACCURATERIP_LIST
    )

    window._refresh_drive_profile_display()

    shown = window._disc_info_panel._offset_value.text()
    assert "+667" in shown
    assert "AccurateRip" in shown


def test_refreshing_the_drive_display_records_no_offset_of_its_own(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression for the removal of the leftover-config seed (2026-09-24).

    The refresh used to copy a per-drive offset out of the old ripper's config
    file into the ledger. Nothing reads that file now (pinned by
    `tests/test_offset_config.py`), so refreshing a drive with nothing recorded
    records its identity and no offset.
    """
    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)

    window._refresh_drive_profile_display()

    fingerprint = window._fingerprint_for(_PIONEER)[0]
    profile = window._drive_profiles.get(fingerprint)
    assert profile is not None, "the drive's identity was not recorded"
    assert profile.offset is None, f"an offset appeared from nowhere: {profile.offset}"


def test_auto_apply_returns_false_for_unknown_or_no_drive(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = teardown_threads()
    # No drive selected.
    monkeypatch.setattr(window._drive_picker, "current_drive", lambda: None)
    assert window._auto_apply_known_offset() is False
    # Unknown drive model.
    monkeypatch.setattr(
        window._drive_picker,
        "current_drive",
        lambda: DriveDescriptor(
            device="/dev/sr0", vendor="ACME", model="Frobnicator 9000", release="1"
        ),
    )
    assert window._auto_apply_known_offset() is False
    assert window._config.override_read_offset is False  # nothing applied


def test_rip_not_blocked_when_drive_offset_is_known(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Start with no saved offset but a known drive → auto-apply + rip proceeds,
    no 'set up your drive' warning."""

    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _override: False
    )

    backend = _FakeBackend()
    rip_kwargs: list[dict] = []

    class _StubHandle:
        def log_lines(self):
            return iter(())

        def wait(self, timeout=None):
            return 0

        def cancel(self, term_timeout: float = 5.0):
            return -15

    def _fake_rip(**kw):
        rip_kwargs.append(kw)
        return _StubHandle()

    backend.rip = _fake_rip  # type: ignore[assignment]
    window = teardown_threads(backend=backend)
    monkeypatch.setattr(
        window._drive_picker,
        "current_drive",
        lambda: DriveDescriptor(
            device="/dev/sr0", vendor="PIONEER", model="BD-RW  BDR-209D", release="1.0"
        ),
    )
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)
    warned: list[bool] = []
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.warning",
        lambda *a, **k: warned.append(True),
    )

    from platterpus.workers.rip_worker import RipParameters

    window._on_rip_requested(
        RipParameters(
            drive="/dev/sr0",
            release_id="",
            output_dir=Path("/tmp/x"),
            track_template="t",
            unknown=True,
        )
    )

    assert warned == []  # not blocked
    assert window._config.read_offset == 667  # auto-applied
    assert window._rip_worker is not None  # rip started
    # Crucially, cyanrip actually receives the offset (regression for the
    # "drive offset unconfigured" bug — params were built before auto-apply).
    # Drive the worker to completion by PUMPING the event loop, not wait(): the
    # worker's `finished → thread.quit` is a queued connection to the GUI
    # thread, so a bare wait() here would block that delivery and deadlock (and
    # leave the QThread running into teardown — see docs/testing.md).
    import time as _time

    from PySide6.QtWidgets import QApplication

    deadline = _time.monotonic() + 3.0
    while window._rip_worker is not None and _time.monotonic() < deadline:
        QApplication.processEvents()
        _time.sleep(0.005)
    assert rip_kwargs and rip_kwargs[0].get("read_offset_override") == 667


def _fake_rip_backend() -> tuple[object, list[dict]]:
    """A backend whose rip() records its kwargs and returns a no-op handle."""
    backend = _FakeBackend()
    rip_kwargs: list[dict] = []

    class _StubHandle:
        def log_lines(self):
            return iter(())

        def wait(self, timeout=None):
            return 0

        def cancel(self, term_timeout: float = 5.0):
            return -15

    def _fake_rip(**kw):
        rip_kwargs.append(kw)
        return _StubHandle()

    backend.rip = _fake_rip  # type: ignore[assignment]
    return backend, rip_kwargs


def _params_unknown() -> RipParameters:  # noqa: F821 - imported in-function below
    from platterpus.workers.rip_worker import RipParameters

    return RipParameters(
        drive="/dev/sr0",
        release_id="",
        output_dir=Path("/tmp/x"),
        track_template="t",
        unknown=True,
    )


def _pump_until_rip_started(window, rip_kwargs: list[dict]) -> None:
    import time as _time

    from PySide6.QtWidgets import QApplication

    deadline = _time.monotonic() + 3.0
    while not rip_kwargs and _time.monotonic() < deadline:
        QApplication.processEvents()
        _time.sleep(0.005)


def test_rip_self_heals_untrusted_wrong_offset(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stale UNTRUSTED saved offset (the bogus 0 the removed cyanrip detection
    left, provenance OFFSET_FIND) that disagrees with the AccurateRip list is
    offered for correction. Accepting heals config AND updates the ledger (so the
    trust line doesn't keep showing a now-false disagreement), and cyanrip gets
    the corrected -s. (Regression: offset review findings #1/#2.)"""
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _o: True
    )
    backend, rip_kwargs = _fake_rip_backend()
    window = teardown_threads(backend=backend)
    _pin_pioneer(window, monkeypatch)
    # The stale record as an older version left it, written straight into the
    # store: the window's own writer would first hand the global offset over.
    window._drive_profiles.upsert(
        DriveProfile(
            fingerprint=_PIONEER_FP,
            vendor="PIONEER",
            model="BD-RW  BDR-209D",
            offset=OffsetRecord(0, OffsetSource.OFFSET_FIND, Confidence.MEDIUM),
        )
    )
    window._config.override_read_offset = True
    window._config.read_offset = 0  # the bogus value the old detection saved
    assert window._selected_drive_offset().value == 0  # floor: the bogus value is live
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.warning",
        lambda *a, **k: QMessageBox.StandardButton.Yes,
    )

    window._on_rip_requested(_params_unknown())

    assert window._config.read_offset == 667  # healed to the list value
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.offset is not None
    assert profile.offset.value == 667  # ledger updated → no stale disagreement
    _pump_until_rip_started(window, rip_kwargs)
    assert rip_kwargs and rip_kwargs[0].get("read_offset_override") == 667


def test_starting_a_rip_hands_the_worker_the_drives_reading_speed(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The estimate is made in the worker, from the rate the start path gives
    it; a rate that never reaches the worker makes no estimate at all."""
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _o: True
    )
    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    started: list[object] = []
    monkeypatch.setattr(window, "_start_rip_worker", started.append)
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.warning",
        lambda *a, **k: QMessageBox.StandardButton.No,
    )

    window._on_rip_requested(_params_unknown())

    assert started, "floor: the rip never reached the worker"
    rate = getattr(started[0], "read_rate", None)
    assert rate is not None and rate.rips == 0, (
        f"the Pioneer's rig seed did not reach the worker: {rate}"
    )


def test_a_new_rip_forgets_the_force_stop_of_the_one_before(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its files are its own: a Cancel of it keeps the finished tracks (R511)."""
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _o: True
    )
    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    started: list[object] = []
    monkeypatch.setattr(window, "_start_rip_worker", started.append)
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)
    window._rip_force_stopped = True

    window._on_rip_requested(_params_unknown())

    assert started, "floor: the rip never reached the worker"
    assert window._rip_force_stopped is False


def test_starting_a_rip_hands_the_worker_each_tracks_length_from_the_scan(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R49 (2026-12-16): the album pass's -Z time limit is 5 x the longest
    track, from the scanned TOC; lengths that never reach the worker leave the
    album pass bounded by its read count alone. A scan with no TOC sends none."""
    from platterpus.ctdb.toc import DiscToc

    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _o: True
    )
    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    started: list[object] = []
    monkeypatch.setattr(window, "_start_rip_worker", started.append)
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.warning",
        lambda *a, **k: QMessageBox.StandardButton.No,
    )
    toc = DiscToc(track_offsets=(150, 14637, 28217), leadout=50070)
    monkeypatch.setattr(window, "_ctdb_disc_toc", lambda: toc)

    window._on_rip_requested(_params_unknown())

    assert started, "floor: the rip never reached the worker"
    assert getattr(started[0], "disc_track_seconds", None) == (
        14487 / 75,
        13580 / 75,
        21853 / 75,
    )
    monkeypatch.setattr(window, "_ctdb_disc_toc", lambda: None)
    window._on_rip_requested(_params_unknown())
    assert getattr(started[-1], "disc_track_seconds", None) == ()


def test_rip_does_not_heal_a_deliberate_manual_offset(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A DELIBERATE per-unit offset (provenance MANUAL, e.g. a measured +691 on
    one of two same-model drives) must NOT be silently overwritten with the
    model-list value — no disagreement prompt fires, and the rip uses the user's
    value. (Regression: offset review finding #2 — the self-heal must respect the
    same MANUAL authority reconcile_offset enforces.)"""
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _o: True
    )
    backend, rip_kwargs = _fake_rip_backend()
    window = teardown_threads(backend=backend)
    _pin_pioneer(window, monkeypatch)
    window._config.override_read_offset = True
    window._config.read_offset = 691  # deliberately measured for THIS unit
    window._record_drive_fact(_PIONEER, offset_value=691, source=OffsetSource.MANUAL)
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)
    warned: list[tuple] = []
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.warning",
        lambda *a, **k: warned.append(a) or QMessageBox.StandardButton.Yes,
    )

    window._on_rip_requested(_params_unknown())

    assert window._config.read_offset == 691  # respected, not clobbered
    assert warned == []  # no disagreement prompt for a deliberate value
    _pump_until_rip_started(window, rip_kwargs)
    assert rip_kwargs and rip_kwargs[0].get("read_offset_override") == 691


def test_auto_heal_retries_as_unknown_on_no_metadata_failure(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed known rip that flagged needs_unknown_retry triggers one
    rip-as-unknown retry."""
    from types import SimpleNamespace

    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads()
    # Simulate the just-finished worker reporting it needs a heal.
    window._rip_worker = SimpleNamespace(needs_unknown_retry=True)  # type: ignore[assignment]
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=Path("/tmp/x"),
        track_template="t",
        unknown=False,
    )
    window._rip_cancelled = False
    window._auto_retry_done = False

    retried: list[RipParameters] = []
    monkeypatch.setattr(window, "_start_rip_worker", lambda p: retried.append(p))
    # The retry is deferred via QTimer.singleShot; call synchronously instead.
    monkeypatch.setattr(
        "platterpus.ui.main_window.QTimer.singleShot", lambda _ms, fn: fn()
    )

    window._on_rip_finished(False, "")

    # Asserted, not awaited blindly: `flush` returns False on timeout, and an
    # unasserted one turns a genuine stall into a confusing FileNotFoundError
    # on the next line. Same defect the e2e test just paid for.
    assert report_writer.writer().flush(30.0), "the report write stalled"

    assert window._auto_retry_done is True
    assert len(retried) == 1
    assert retried[0].unknown is True  # retried as unknown-album
    assert retried[0].release_id == ""  # no release-id → no network needed
    # Named by Settings' pattern for a disc with no release (TASKS R430), not the
    # fixed one this route used to share with the unknown-album rip.
    assert retried[0].track_template == window._config.track_template_unknown


def test_rip_finished_shows_actionable_failure_hint(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    window = teardown_threads()
    window._rip_worker = SimpleNamespace(  # type: ignore[assignment]
        needs_unknown_retry=False,
        failure_hint="Track 3 couldn't be read — clean the disc.",
    )
    window._active_rip_params = None
    window._rip_cancelled = False
    window._auto_retry_done = True
    statuses: list[str] = []
    monkeypatch.setattr(window._rip_progress, "set_status", statuses.append)

    window._on_rip_finished(False, "")

    report_writer.writer().flush()  # the report write is off-thread now

    assert any("Track 3" in s for s in statuses)


def test_a_rip_cancelled_after_its_read_finished_says_cancelled_not_done(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The window, not only the helper: a cancel during the securing pass.

    The worker still reports the rip produced (the album pass finished), so the
    finish handler composes the fidelity line. It must say the rip was cancelled,
    as the report beside it does (the 2026-10-04 rig run read "Done").
    """
    from types import SimpleNamespace

    window = teardown_threads()
    window._rip_worker = SimpleNamespace(  # type: ignore[assignment]
        needs_unknown_retry=False, failure_hint=""
    )
    window._active_rip_params = None
    window._rip_cancelled = True
    window._auto_retry_done = True
    statuses: list[str] = []
    monkeypatch.setattr(window._rip_progress, "set_status", statuses.append)
    log_file = tmp_path / "rip.log"
    log_file.write_text(
        evidence(_ROUND30_OCT04_FULL_LOG).read_text(encoding="utf-8"), encoding="utf-8"
    )

    window._on_rip_finished(True, str(log_file))
    report_writer.writer().flush()  # the report write is off-thread now
    if window._post_rip_thread is not None:
        window._post_rip_thread.join(timeout=10)

    assert any(
        s.startswith("Rip cancelled after the read finished") for s in statuses
    ), statuses
    assert not any("Finished" in s[:12] for s in statuses), statuses


def test_the_fidelity_line_carries_a_disagreement_with_cyanrips_own_record(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """W6, on the success path that replaces the status with the fidelity line:
    a rip we call finished whose own record says interrupted says both."""
    from types import SimpleNamespace

    from platterpus.ripper_ending import STATE_READ, RipperEnding

    window = teardown_threads()
    window._rip_worker = SimpleNamespace(  # type: ignore[assignment]
        needs_unknown_retry=False,
        failure_hint="",
        ripper_exit_code=0,
        ripper_ending=RipperEnding(
            STATE_READ, exit_code=0, interrupted=True, interrupted_by="SIGTERM"
        ),
    )
    window._active_rip_params = None
    window._rip_cancelled = False
    window._auto_retry_done = True
    statuses: list[str] = []
    monkeypatch.setattr(window._rip_progress, "set_status", statuses.append)
    log_file = tmp_path / "rip.log"
    log_file.write_text(
        evidence(_ROUND30_OCT04_FULL_LOG).read_text(encoding="utf-8"), encoding="utf-8"
    )

    window._on_rip_finished(True, str(log_file))
    report_writer.writer().flush()  # the report write is off-thread now
    if window._post_rip_thread is not None:
        window._post_rip_thread.join(timeout=10)

    fidelity = [s for s in statuses if " Finished" in s[:12]]
    assert fidelity, statuses  # floor: the fidelity line was composed
    assert "⚠ Platterpus recorded the rip as finished" in fidelity[-1], fidelity


def test_a_replaced_reads_errors_are_placed_on_every_surface_the_finish_writes(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TASKS R59 (b), through the finish handler: run C's shape (2 skips in track
    2's first read, replaced by a chase read AccurateRip verified that printed
    none). The status line, the EAC-layout log and the report each state the
    reads kept, and the two that have room say what the replaced read had.

    All three call sites are driven here: a placement computed but not handed to
    one of them leaves that surface on the ripper's "2 ripping errors"."""
    from types import SimpleNamespace

    from test_replaced_read_errors import _error_positions, _retried, _rip_log

    import platterpus.ui.main_window_rip as main_window_rip

    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            drive_setup_prompted=True,
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
            write_eac_log_after_rip=True,
        )
    )
    from platterpus.read_speed_ladder import SpeedAttempt

    # Every pass a real worker runs appends a SpeedAttempt (`rip_worker`), and
    # the report's `read_speed` block, which carries `retried_tracks`, is None
    # without one: a stand-in with none would test a report no rip writes.
    window._rip_worker = SimpleNamespace(  # type: ignore[assignment]
        needs_unknown_retry=False,
        failure_hint="",
        retried_tracks=_retried(),
        speed_attempts=[SpeedAttempt(1, 0, 0, clean=False)],
        securing_pass_reading="the securing pass's reading",
    )
    # The worker's `-j` reading, as `disc.error_positions` records it.
    # Two arguments since TASKS R131: the reading and the worker's retried tracks;
    # and the securing pass's own reading since TASKS R44, which must be handed on.
    handed: list[object] = []

    def _block(
        _reading: object, _retried: object = None, securing: object = None
    ) -> object:
        handed.append(securing)
        return _error_positions()

    monkeypatch.setattr(main_window_rip, "error_positions_block", _block)
    rip_log = _rip_log()
    monkeypatch.setattr(window, "parse_rip_log_from_disk", lambda _path: rip_log)
    window._active_rip_params = None
    window._rip_cancelled = False
    window._auto_retry_done = True
    statuses: list[str] = []
    monkeypatch.setattr(window._rip_progress, "set_status", statuses.append)
    log_file = tmp_path / "Album.log"
    log_file.write_text("cyanrip 0.9.3\n", encoding="utf-8")

    window._on_rip_finished(True, str(log_file))
    report_writer.writer().flush()  # the report write is off-thread now
    if window._post_rip_thread is not None:
        window._post_rip_thread.join(timeout=10)
    report_writer.writer().flush()

    fidelity = [s for s in statuses if "Finished — " in s]
    assert fidelity and "all 2 tracks ripped cleanly, no read errors" in fidelity[-1]
    eac = (tmp_path / "Album (EAC-compatible).log").read_text(encoding="utf-8")
    assert (
        "Ripper's own count  : Ripping errors: 2 — all in the first read of "
        "track(s) 2, replaced by a read AccurateRip verified"
    ) in eac
    report = json.loads((tmp_path / "Album.platterpus.json").read_text("utf-8"))
    assert report["health_status"].startswith("No errors occurred in the reads kept")
    assert report["ripper_health_status"] == "2 ripping errors"
    # TASKS R44: the window hands the securing pass's own reading to the block.
    assert handed and set(handed) == {"the securing pass's reading"}


def test_a_track_unreadable_on_this_drive_is_said_on_every_surface_the_finish_writes(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TASKS R49, through the finish handler: track 18 of the 2026-12-14 damaged
    rip, its log counting no skip in its one counted read and its record 13,838
    over every read, so only the record's block decides it. The status line,
    the track table, the EAC-layout log and the report each say it: a block
    computed and not handed to one of them leaves that surface silent."""
    from types import SimpleNamespace

    from test_unreadable_track import _ALBUM_18, _damaged

    import platterpus.ui.main_window_rip as main_window_rip
    from platterpus.read_speed_ladder import SpeedAttempt
    from platterpus.unreadable_words import CELL_TEXT, EAC_VERDICT, ISSUE_UNREADABLE

    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            drive_setup_prompted=True,
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
            write_eac_log_after_rip=True,
        )
    )
    window._rip_worker = SimpleNamespace(  # type: ignore[assignment]
        needs_unknown_retry=False,
        failure_hint="",
        retried_tracks=[],
        speed_attempts=[SpeedAttempt(1, 0, 0, clean=False)],
    )

    def _block(
        _reading: object, _retried: object = None, securing: object = None
    ) -> object:
        return {"state": "read", "tracks": [{"number": 18, **_ALBUM_18}]}

    monkeypatch.setattr(main_window_rip, "error_positions_block", _block)
    rip_log = RipLog(
        log_creator="cyanrip 0.9.4-rc3+platterpus.38",
        tracks=(_damaged(paranoia_counts={"SKIP": 0}),),
    )
    monkeypatch.setattr(window, "parse_rip_log_from_disk", lambda _path: rip_log)
    window._active_rip_params = None
    window._rip_cancelled = False
    window._auto_retry_done = True
    statuses: list[str] = []
    monkeypatch.setattr(window._rip_progress, "set_status", statuses.append)
    log_file = tmp_path / "Album.log"
    log_file.write_text("cyanrip 0.9.3\n", encoding="utf-8")

    window._on_rip_finished(True, str(log_file))
    report_writer.writer().flush()
    if window._post_rip_thread is not None:
        window._post_rip_thread.join(timeout=10)
    report_writer.writer().flush()

    assert any(
        "⚠ Not verified: unreadable on this drive: track 18." in s for s in statuses
    ), statuses
    assert window._rip_progress.track_results()[18].status.text == CELL_TEXT
    eac = (tmp_path / "Album (EAC-compatible).log").read_text(encoding="utf-8")
    assert f"     {EAC_VERDICT}" in eac
    report = json.loads((tmp_path / "Album.platterpus.json").read_text("utf-8"))
    assert [i["code"] for i in report["issues"] if i["code"] == ISSUE_UNREADABLE] == [
        ISSUE_UNREADABLE
    ]


def test_a_cancelled_rips_track_does_not_stay_ripping(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R113, through the finish handler: the 2026-11-03 Full run's cancel
    left the track it was reading at "⟳ Ripping" after the rip had ended."""
    from platterpus.ui.track_table import _COL_STATUS

    window = teardown_threads()
    window._track_table.set_release(_detail())
    window._rip_worker = SimpleNamespace(  # type: ignore[assignment]
        needs_unknown_retry=False, failure_hint=""
    )
    window._active_rip_params = None
    window._rip_cancelled = True
    window._auto_retry_done = True
    window._track_table.mark_track_ripping(1)

    window._on_rip_finished(False, "")
    report_writer.writer().flush()

    model = window._track_table._model
    assert model.data(model.index(0, _COL_STATUS)) == "⚠ Stopped"


def test_the_disc_panel_names_a_subset_rip_as_the_last_rip(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TASKS R113, through the finish handler: the panel is handed the DISC's
    count, so a one-track rip of a 14-track disc does not read "verified — all 1
    tracks matched" as the disc's AccurateRip status (2026-11-03 Full run)."""
    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            drive_setup_prompted=True,
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
        )
    )
    window._rip_worker = SimpleNamespace(  # type: ignore[assignment]
        needs_unknown_retry=False, failure_hint=""
    )
    verified = AccurateRipResult(
        version=2, result="accurately ripped", confidence=200, local_crc="AAAA1111"
    )
    rip_log = RipLog(
        log_creator="cyanrip 0.9.3",
        tracks=(
            TrackResult(
                number=1,
                copy_crc="AAAA1111",
                status="ripped successfully",
                accuraterip_v2=verified,
            ),
        ),
        health_status="No errors occurred",
    )
    monkeypatch.setattr(window, "parse_rip_log_from_disk", lambda _path: rip_log)
    window._active_rip_params = None
    window._rip_cancelled = False
    window._auto_retry_done = True
    window._current_num_tracks = 14
    log_file = tmp_path / "Album.log"
    log_file.write_text("cyanrip 0.9.3\n", encoding="utf-8")

    window._on_rip_finished(True, str(log_file))
    report_writer.writer().flush()
    if window._post_rip_thread is not None:
        window._post_rip_thread.join(timeout=10)

    text = window._disc_info_panel._accuraterip_value.text()
    assert text == "last rip, 1 of 14 tracks: 1 matched", text


def test_no_auto_heal_when_not_flagged(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads()
    window._rip_worker = SimpleNamespace(  # type: ignore[assignment]
        needs_unknown_retry=False, failure_hint=""
    )
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=Path("/tmp/x"),
        track_template="t",
        unknown=False,
    )
    window._rip_cancelled = False
    window._auto_retry_done = False
    retried: list = []
    monkeypatch.setattr(window, "_start_rip_worker", lambda p: retried.append(p))
    window._on_rip_finished(False, "")
    report_writer.writer().flush()  # the report write is off-thread now
    assert retried == []  # ordinary failure → no heal


# --- closeEvent ----------------------------------------------------------


def test_close_event_stops_mb_thread(teardown_threads) -> None:
    window = teardown_threads()
    assert window._mb_thread.isRunning() is True
    window.close()
    # Thread should be stopped by closeEvent.
    assert window._mb_thread.isRunning() is False


# --- Dep summary popup ---------------------------------------------------


def test_dep_summary_with_no_failures_omits_failure_block(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Clean dep-check produces a minimal popup."""
    from platterpus.deps.manager import DependencyReport

    window = teardown_threads()
    captured: list[tuple[str, str]] = []

    def fake_info(parent: Any, title: str, text: str) -> Any:
        captured.append((title, text))
        return None

    monkeypatch.setattr("platterpus.ui.message_boxes.information", fake_info)

    report = DependencyReport(ok=[], missing=[], install_results=[])
    window._show_dep_summary(report)

    assert len(captured) == 1
    title, text = captured[0]
    assert title == "Dependency check complete"
    assert "Install failures" not in text  # no failure section
    assert "0 installed" in text


def test_dep_summary_includes_failure_details(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real install failures must surface in the popup, not just the log."""
    from platterpus.deps.checks import ProbeResult
    from platterpus.deps.manager import DependencyReport
    from platterpus.deps.registry import DependencySpec, Tier
    from platterpus.deps.resolvers import InstallResult

    spec = DependencySpec(
        dep_id="picard",
        display_name="MusicBrainz Picard (Flatpak)",
        probe=lambda: ProbeResult(present=False, version=None, location=None),
        min_version=(0, 0, 0),
        tier=Tier.AUTO,
        install_command=["flatpak", "install"],
        search_string="x",
    )
    failure = InstallResult(
        spec=spec,
        success=False,
        message="install failed: No remote refs found for 'flathub'",
        user_declined=False,
    )

    window = teardown_threads()
    captured: list[tuple[str, str]] = []

    def fake_info(parent: Any, title: str, text: str) -> Any:
        captured.append((title, text))
        return None

    monkeypatch.setattr("platterpus.ui.message_boxes.information", fake_info)

    report = DependencyReport(ok=[], missing=[], install_results=[failure])
    window._show_dep_summary(report)

    text = captured[0][1]
    assert "Install failures" in text
    assert "MusicBrainz Picard" in text
    assert "No remote refs found" in text
    assert "log.txt" in text  # points user at the log for full detail


def test_dep_summary_stamps_installed_versions(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OK deps are listed with the detected version (reproducibility), and
    a probed-but-version-unknown dep renders as 'unknown'."""
    from platterpus.deps.checks import ProbeResult
    from platterpus.deps.manager import DependencyReport
    from platterpus.deps.registry import DependencySpec, Tier

    def _spec(dep_id: str, name: str) -> DependencySpec:
        return DependencySpec(
            dep_id=dep_id,
            display_name=name,
            probe=lambda: ProbeResult(present=True, version=None, location=None),
            min_version=(0, 0, 0),
            tier=Tier.MANUAL,
            install_command=None,
            search_string="x",
        )

    cyanrip = _spec("cyanrip", "cyanrip")
    flac = _spec("flac", "FLAC")

    window = teardown_threads()
    captured: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.information",
        lambda parent, title, text: captured.append((title, text)),
    )

    report = DependencyReport(
        ok=[cyanrip, flac],
        ok_versions={"cyanrip": (0, 9, 3)},  # flac omitted → "unknown"
    )
    window._show_dep_summary(report)

    text = captured[0][1]
    assert "Installed:" in text
    assert "cyanrip 0.9.3" in text
    assert "FLAC unknown" in text


def test_dep_summary_does_not_show_user_declines_as_failures(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Declines are already conveyed by the dialog itself; they shouldn't
    appear in the summary as if they were errors."""
    from platterpus.deps.checks import ProbeResult
    from platterpus.deps.manager import DependencyReport
    from platterpus.deps.registry import DependencySpec, Tier
    from platterpus.deps.resolvers import InstallResult

    spec = DependencySpec(
        dep_id="picard",
        display_name="MusicBrainz Picard (Flatpak)",
        probe=lambda: ProbeResult(present=False, version=None, location=None),
        min_version=(0, 0, 0),
        tier=Tier.AUTO,
        install_command=None,
        search_string="x",
    )
    decline = InstallResult(
        spec=spec,
        success=False,
        message="user declined auto-install",
        user_declined=True,
    )

    window = teardown_threads()
    captured: list[tuple[str, str]] = []

    monkeypatch.setattr(
        "platterpus.ui.message_boxes.information",
        lambda parent, title, text: captured.append((title, text)) or None,
    )

    report = DependencyReport(ok=[], missing=[], install_results=[decline])
    window._show_dep_summary(report)

    text = captured[0][1]
    assert "Install failures" not in text  # decline isn't a failure


def _optional_missing_item(dep_id: str, **spec_kw: Any):
    """A MissingItem for an optional dep, for the install-offer tests."""
    from platterpus.deps.checks import ProbeResult
    from platterpus.deps.registry import DependencySpec, Tier
    from platterpus.deps.resolvers import MissingItem

    base = dict(
        dep_id=dep_id,
        display_name=dep_id,
        probe=lambda: ProbeResult(present=False, version=None, location=None),
        min_version=(0, 0, 0),
        tier=Tier.AUTO,
        install_command=["x"],
        search_string="x",
        optional=True,
    )
    base.update(spec_kw)
    spec = DependencySpec(**base)
    return MissingItem(spec=spec, probe=spec.probe())


def test_offer_optional_install_resolves_when_accepted(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Accepting the optional-install offer routes the deps through the SAME
    unified dialog the required deps use (no second install path)."""
    from PySide6.QtWidgets import QMessageBox

    item = _optional_missing_item("picard")
    resolved: list[Any] = []

    monkeypatch.setattr(
        "platterpus.ui.message_boxes.question",
        lambda *a, **k: QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr("platterpus.ui.message_boxes.information", lambda *a, **k: None)
    window = teardown_threads()
    # The optional deps resolve through the one unified dialog, not a second path.
    monkeypatch.setattr(
        window, "_resolve_missing_unified", lambda report: resolved.append(report)
    )
    window._offer_optional_install(SimpleNamespace(), [item])

    assert len(resolved) == 1
    assert resolved[0].missing == [item]


def test_offer_optional_install_skips_when_declined(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PySide6.QtWidgets import QMessageBox

    item = _optional_missing_item("flac")
    resolved: list[Any] = []
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.question",
        lambda *a, **k: QMessageBox.StandardButton.No,
    )
    window = teardown_threads()
    monkeypatch.setattr(
        window, "_resolve_missing_unified", lambda report: resolved.append(report)
    )
    window._offer_optional_install(SimpleNamespace(), [item])

    assert resolved == []  # declined → nothing resolved


def test_all_required_ok_with_optional_shows_one_offer_not_two_popups(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The healthy case — everything required present, only an optional extra
    missing — must show ONE outcome-first offer, not an info summary ("0
    missing") immediately followed by a surprise install question (the 0.4.2
    double-popup that read as a contradiction)."""
    item = _optional_missing_item("picard")
    report = SimpleNamespace(
        missing=[item], ok=[object()], ok_versions={}, install_results=[]
    )

    window = teardown_threads()
    summary_calls: list[Any] = []
    offer_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        window, "_show_dep_summary", lambda *a, **k: summary_calls.append((a, k))
    )
    monkeypatch.setattr(
        window,
        "_offer_optional_install",
        lambda mgr, opt, **k: offer_calls.append({"optional": opt, **k}),
    )

    window._apply_dependency_report(SimpleNamespace(), report, show_summary=True)

    # No info summary popup; exactly one offer, flagged as the all-good path.
    assert summary_calls == []
    assert len(offer_calls) == 1
    assert offer_calls[0]["optional"] == [item]
    assert offer_calls[0]["required_all_ok"] is True


def test_optional_purpose_strips_marker_and_takes_first_sentence() -> None:
    from platterpus.ui.main_window_deps import _optional_purpose

    item = _optional_missing_item(
        "picard",
        description="Optional. Auto-launched on unknown discs. More detail here.",
    )
    assert _optional_purpose(item) == "Auto-launched on unknown discs"


# --- Fidelity summary ------------------------------------------------------


def _crc_track(number: int, test: str, copy: str) -> TrackResult:
    return TrackResult(number=number, test_crc=test, copy_crc=copy, status="Copy OK")


def test_fidelity_summary_all_verified() -> None:
    rip_log = RipLog(
        tracks=(
            _crc_track(1, "AAAA", "AAAA"),
            _crc_track(2, "BBBB", "BBBB"),
        )
    )
    summary = _fidelity_summary(rip_log)
    # Honesty (trust-copy audit, 2026-07-08): agreeing Test/Copy CRCs prove a
    # *consistent read*, NOT the "one definition of verified" (AccurateRip
    # confidence >= 1). The bare word "verified" is reserved for AccurateRip, so
    # this CRC-agreement summary must say "read consistently", not "verified".
    assert "all 2 tracks read consistently" in summary
    assert "CRCs match" in summary
    assert "tracks verified" not in summary


def test_fidelity_summary_partial_verification() -> None:
    rip_log = RipLog(
        tracks=(
            _crc_track(1, "AAAA", "AAAA"),
            TrackResult(number=2, test_crc="BBBB", copy_crc="CCCC"),  # mismatch
        )
    )
    summary = _fidelity_summary(rip_log)
    assert "1/2 tracks CRC-verified" in summary


def test_fidelity_summary_mentions_accuraterip_when_matched() -> None:
    rip_log = RipLog(
        tracks=(_crc_track(1, "AAAA", "AAAA"),),
        accuraterip_summary="Found, exact match for all tracks",
    )
    assert "AccurateRip confirmed" in _fidelity_summary(rip_log)


def test_fidelity_summary_no_tracks() -> None:
    # "Finished.", no mark: with no audio track there is no verdict to carry.
    assert _fidelity_summary(RipLog(tracks=())) == "Finished."


def test_a_one_track_rip_is_counted_in_english() -> None:
    """TASKS R113 (the 2026-11-03 Full run): every one-track rip's status line
    read "Done — all 1 tracks ripped cleanly, no read errors. AccurateRip: all 1
    verified.", the offset check "matched 1 of 1 tracks", and a cancelled rip's
    health line "1 ripping errors". Each now counts one in the singular."""
    from dataclasses import replace

    from platterpus.parsers.cyanrip_log import parse_cyanrip_log
    from platterpus.read_offset_check import _reconfirmation

    verified = AccurateRipResult(
        version=2, result="accurately ripped", confidence=200, local_crc="AAAA1111"
    )
    track = TrackResult(
        number=1,
        copy_crc="AAAA1111",
        status="ripped successfully",
        accuraterip_v2=verified,
    )
    rip_log = RipLog(
        log_creator="cyanrip 0.9.4", tracks=(track,), health_status="No errors occurred"
    )
    assert _fidelity_summary(rip_log) == (
        "Finished — 1 of 1 track ripped cleanly, no read errors. "
        "AccurateRip: 1 of 1 verified."
    )
    two = RipLog(
        log_creator="cyanrip 0.9.4",
        tracks=(track, replace(track, number=2)),
        health_status="No errors occurred",
    )
    assert _fidelity_summary(two, verdict_level="ok").startswith(
        "✓ Finished — all 2 tracks ripped cleanly, no read errors. "
        "AccurateRip: all 2 verified."
    )
    why = _reconfirmation([track])[3]
    assert "matched 1 of 1 track at this offset" in why, why
    assert parse_cyanrip_log("Ripping errors: 1\n").health_status == "1 ripping error"
    assert parse_cyanrip_log("Ripping errors: 2\n").health_status == "2 ripping errors"
    # The placement of counted errors reads the new spelling and the old one,
    # which every report written before 2026-11-03 carries.
    from platterpus.replaced_read_errors import _COUNTED_ERRORS

    for tally in ("1 ripping error", "1 ripping errors"):
        match = _COUNTED_ERRORS.match(tally)
        assert match is not None and match.group("count") == "1", tally


def test_fidelity_summary_cyanrip_clean_rip() -> None:
    """cyanrip has no test+copy dual read — the verdict is worded around
    its actual checks (paranoia error count + AccurateRip)."""
    rip_log = RipLog(
        log_creator="cyanrip 0.9.3.1",
        tracks=(
            TrackResult(number=1, copy_crc="AAAA", status="ripped successfully"),
            TrackResult(number=2, copy_crc="BBBB", status="ripped successfully"),
        ),
        health_status="No errors occurred",
        accuraterip_summary="2/2 tracks ripped accurately (AccurateRip)",
    )
    summary = _fidelity_summary(rip_log)
    assert "all 2 tracks ripped cleanly" in summary
    assert "AccurateRip: 2/2" in summary
    assert "CRCs match" not in summary  # never claim a check that didn't run


#: Evidence moved off `main` (HR-2): named by its original path, read from its
#: fixture when a test runs, so a missing fixture fails that test, not the import.
_ROUND30_OCT04_FULL_LOG: str = "docs/handshake/artifactsround30/round30oct04full.log"


def test_fidelity_summary_does_not_call_a_track_with_unverified_skips_clean() -> None:
    """The 2026-10-04 rig run, track 18: 2,586 paranoia skips, one frame matched.

    cyanrip's own count read "Ripping errors: 0", and the status line said "all 18
    tracks ripped cleanly, no read errors". Read off the filed log itself.
    """
    from platterpus.parsers.cyanrip_log import parse_cyanrip_log

    rip_log = parse_cyanrip_log(
        evidence(_ROUND30_OCT04_FULL_LOG).read_text(encoding="utf-8")
    )
    assert rip_log.tracks[17].paranoia_counts.get("SKIP") == 2586, "floor: the subject"
    summary = _fidelity_summary(rip_log, expected_track_total=18)
    assert "ripped cleanly, no read errors" not in summary
    # 12, not 17 (TASKS R112): tracks 12-15, 17 and 18 matched frame 450 only, and
    # the verdict's one predicate calls each WRONG, as the EAC-layout log does.
    assert "12/18 tracks ripped cleanly" in summary
    assert "tracks 12, 13, 14, 15, 17, 18 are WRONG" in summary
    assert "On track(s) 18 the ripper could not verify every read" in summary


def test_skips_on_a_track_accuraterip_verified_do_not_count_against_it() -> None:
    """An exact AccurateRip match proves the audio however hard it was to read."""
    rip_log = RipLog(
        log_creator="cyanrip 0.9.4",
        tracks=(
            TrackResult(
                number=1,
                copy_crc="AAAA",
                status="ripped successfully",
                paranoia_counts={"SKIP": 40},
                accuraterip_v2=AccurateRipResult(version=2, confidence=12),
            ),
        ),
        health_status="No errors occurred",
    )
    assert "1 of 1 track ripped cleanly, no read errors" in _fidelity_summary(rip_log)


def test_fidelity_summary_says_cancelled_when_the_cancel_came_after_the_read() -> None:
    """The same run: cancelled during the securing pass, the line still read "Done"."""
    rip_log = RipLog(
        log_creator="cyanrip 0.9.4",
        tracks=(TrackResult(number=1, copy_crc="AAAA", status="ripped successfully"),),
        health_status="No errors occurred",
    )
    summary = _fidelity_summary(rip_log, cancelled=True)
    assert summary.startswith("Rip cancelled after the read finished")
    assert "Done" not in summary and "Finished" not in summary
    assert "stopped. 1 of 1 track ripped cleanly" in summary
    assert _fidelity_summary(rip_log).startswith("Finished — ")


def test_fidelity_summary_notes_partial_offset_variant_tracks() -> None:
    """A track that only matched frame 450 is called WRONG, not "partially
    accurate" and not clean: the owner's yardstick (plan of record, 2026-10-26)
    reads a frame match beside a whole-track miss as audio that differs from the
    pressing, and the EAC-layout log says so (TASKS R112). This test used to pin
    the softer one-frame note, which now gives way to the sentence naming it."""
    rip_log = RipLog(
        log_creator="cyanrip 0.9.3",
        tracks=(
            TrackResult(
                number=1,
                copy_crc="AAAA",
                status="ripped successfully",
                accuraterip_v2=AccurateRipResult(version=2, confidence=120),
            ),
            TrackResult(
                number=2,
                copy_crc="BBBB",
                status="ripped successfully",
                accuraterip_offset=AccurateRipResult(version=450, confidence=200),
            ),
        ),
        health_status="No errors occurred",
    )
    summary = _fidelity_summary(rip_log)
    assert summary.startswith(
        "⚠ Finished — 1 track needs attention (2). 1/2 tracks ripped cleanly. ⚠ "
    ), summary
    assert "AccurateRip says track 2 is WRONG (only frame 450 matched" in summary
    assert "the rest unverified" not in summary


def test_fidelity_summary_prefers_per_track_ar_over_summary_string() -> None:
    """When per-track AccurateRip data is present, the status line counts it with
    the SAME confidence>=1 rule as the verdict banner — not the summary string —
    so the two surfaces agree. Here the summary string would over-state (it says
    'all'), but only 1 of 2 tracks actually has a confidence>=1 match."""
    rip_log = RipLog(
        tracks=(
            TrackResult(
                number=1,
                test_crc="AAAA",
                copy_crc="AAAA",
                status="Copy OK",
                accuraterip_v1=AccurateRipResult(version=1, confidence=12),
            ),
            TrackResult(
                number=2,
                test_crc="BBBB",
                copy_crc="BBBB",
                status="Copy OK",
                accuraterip_v1=AccurateRipResult(version=1, confidence=0),  # no match
            ),
        ),
        accuraterip_summary="Found, exact match for all tracks",  # would over-state
    )
    summary = _fidelity_summary(rip_log)
    assert "AccurateRip: 1/2 verified" in summary
    assert "confirmed" not in summary  # the misleading string clause is not used


def test_fidelity_summary_cyanrip_with_errors() -> None:
    rip_log = RipLog(
        log_creator="cyanrip 0.9.3.1",
        tracks=(
            TrackResult(number=1, status="ripped successfully"),
            TrackResult(number=2, status="ripped with errors"),
        ),
        health_status="3 ripping errors",
        accuraterip_summary="0/2 tracks ripped accurately (AccurateRip)",
    )
    summary = _fidelity_summary(rip_log)
    assert "1/2 tracks ripped cleanly" in summary
    assert "AccurateRip" not in summary  # 0/2 isn't a confirmation


# --- Unknown-mode tag post-processing -------------------------------------


def _params(output_dir: Path, unknown: bool):
    from platterpus.workers.rip_worker import RipParameters

    return RipParameters(
        drive="/dev/sr0",
        release_id="" if unknown else "mbid",
        output_dir=output_dir,
        track_template="%A/%d/%t - %n",
        unknown=unknown,
    )


def test_unknown_rip_finish_runs_tag_post_processing(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    window = teardown_threads()
    calls: list[tuple[Path, bool]] = []
    snaps: list[tuple[object, object]] = []

    # The stand-in mirrors the real signature AND the real return type: the caller
    # now reads the TaggingResult back (that's how a tagging failure reaches the
    # user), so a stub returning None would test a shape the product never sees.
    def _record(out, picard, album=None, tracks=None, rip_log=None, track_template=""):
        calls.append((out, picard))
        snaps.append((album, tracks))
        return TaggingResult(ran=True, attempted=0, tagged=0)

    monkeypatch.setattr(window, "run_unknown_post_processing", _record)
    window._pending_picard_launch = True
    window._active_rip_params = _params(tmp_path, unknown=True)
    # The ripper writes the .log next to the FLACs; that folder (not the
    # configured output root) is what should be tagged.
    album_dir = tmp_path / "Unknown Artist" / "Unknown Album"
    album_dir.mkdir(parents=True)
    log_file = album_dir / "Unknown Album.log"
    log_file.write_text("", encoding="utf-8")

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now

    # Tagging now runs on the post-rip daemon thread (off the GUI thread) —
    # join it before asserting the call landed.
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)

    assert calls == [(album_dir, True)]  # scoped to the just-ripped folder
    # BUG-1: the track table was snapshotted on the GUI thread and handed in —
    # the daemon never read the widgets itself.
    assert snaps and snaps[0][0] is not None and snaps[0][1] is not None
    assert window._active_rip_params is None  # cleared for the next rip (sync)


def test_finish_handler_survives_non_utf8_log(teardown_threads, tmp_path: Path) -> None:
    """Regression: a rip log with a stray non-UTF-8 byte must not crash the
    finish handler. It runs on the GUI thread; a UnicodeDecodeError used to
    escape the `except OSError`, abort the whole post-rip chain, and leave the
    rip state uncleared (so shutdown thought a rip was still live)."""
    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            drive_setup_prompted=True,
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
        )
    )
    window._active_rip_params = _params(tmp_path, unknown=False)
    album_dir = tmp_path / "Artist" / "Album"
    album_dir.mkdir(parents=True)
    log_file = album_dir / "Album.log"
    # Invalid UTF-8 (a lone 0xFF/0x80) amid otherwise plausible cyanrip text.
    log_file.write_bytes(b"cyanrip log\nEAC CRC32: \xff\x80 DEADBEEF\n")

    # Must not raise, and must complete the handler (state cleared).
    window._on_rip_finished(True, str(log_file))
    report_writer.writer().flush()  # the report write is off-thread now

    assert window._active_rip_params is None  # chain completed, state cleared
    assert window._rip_thread is None


def test_stale_verify_result_dropped_when_a_newer_rip_starts(
    teardown_threads, tmp_path: Path, qapp
) -> None:
    """Regression: a post-rip verify daemon from album A must not write its
    result into album B's state if B started while A's verify was still running
    (A's report would otherwise get B's verdicts, or vice-versa). Each daemon
    captures the rip generation it launched under and drops a stale result."""
    from platterpus import checksums as _cs

    window = teardown_threads()
    window._rip_generation = 5
    album_a = window._open_post_rip_record()

    def fake_compute(rip_dir: Path) -> dict[str, str]:
        # Simulate a NEWER rip starting while this album's hashing runs.
        window._rip_generation += 1
        window._open_post_rip_record()
        return {"01 - A.flac": "deadbeef"}

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(_cs, "compute_digests", fake_compute)
    try:
        window._start_checksums(tmp_path, wait_for=None)
        if window._checksums_thread is not None:
            window._checksums_thread.join(timeout=5)
        qapp.processEvents()  # deliver any (should-be-suppressed) queued signal
    finally:
        monkeypatch.undo()

    # BOTH HALVES. The requirement is that album A's digests never land against
    # album B, and asserting only that B is empty would also pass if the result
    # had been thrown away — which is what this code used to do, and what cost
    # the 2026-09-15 MP3 rip its entire post-rip chain.
    assert window._post_rip_record().checksums is None  # album B: untouched
    assert album_a.checksums == {"01 - A.flac": "deadbeef"}  # album A: recorded


def test_checksums_skipped_when_post_rip_work_never_settles(
    teardown_threads, tmp_path: Path, qapp
) -> None:
    """Regression (#30): the checksum step joins the post-rip tagging/transcode
    thread with a timeout, then hashes. If that thread is STILL running when the
    timeout expires, the FLAC/derived files are mid-rewrite — hashing them would
    record a SHA256 that doesn't match the final file (a false integrity truth).
    The step must skip (record nothing) rather than hash unsettled files."""
    import threading

    from platterpus import checksums as _cs
    from platterpus.ui import main_window_rip as mwr

    window = teardown_threads()
    window._open_post_rip_record()

    # A post-rip thread that stays alive well past the (shortened) settle bound.
    release = threading.Event()
    never_settles = threading.Thread(target=release.wait, daemon=True)
    never_settles.start()

    computed: list[Path] = []
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(mwr, "_CHECKSUM_SETTLE_TIMEOUT_S", 0.05)
    monkeypatch.setattr(
        _cs, "compute_digests", lambda d: computed.append(d) or {"x": "y"}
    )
    try:
        window._start_checksums(tmp_path, wait_for=never_settles)
        if window._checksums_thread is not None:
            window._checksums_thread.join(timeout=5)
        qapp.processEvents()
    finally:
        # ORDER MATTERS, and getting it wrong used to segfault the whole suite.
        # The digest worker reads `_CHECKSUM_SETTLE_TIMEOUT_S` and resolves
        # `checksums.compute_digests` at CALL time, on its own thread. Undoing
        # the monkeypatches while it was still running therefore handed it the
        # real 120-second settle bound and the real `compute_digests`, so it
        # kept walking a `tmp_path` that pytest had already removed — for two
        # minutes, across dozens of later tests, until some other test's event
        # pump delivered a queued signal to the by-then-destroyed window.
        # So: release the stand-in first, then WAIT for the worker to actually
        # exit, and only then restore the module globals it reads.
        release.set()  # let the stand-in post-rip thread finish
        if window._checksums_thread is not None:
            window._checksums_thread.join(timeout=10)
            assert not window._checksums_thread.is_alive(), (
                "the digest worker outlived the test; undoing the monkeypatch "
                "now would let it run the real 120s settle path"
            )
        never_settles.join(timeout=10)
        monkeypatch.undo()

    assert computed == []  # never hashed the unsettled (mid-rewrite) files
    assert window._post_rip_record().checksums is None  # and recorded nothing


def test_metadata_contains_colon_checks_every_cyanrip_field() -> None:
    """Regression (#29): colon-restore must fire for a ':' in ANY value fed to
    cyanrip — not just album/track title+artist. A ':' in year, genre, ISRC, or
    the release id (musicbrainz_albumid) has to trigger it too, or the U+2236
    lookalike stays in the written tag forever."""
    from dataclasses import replace

    from platterpus.adapters.rip_backend import RipMetadata, TrackTag
    from platterpus.ui.main_window_rip import _metadata_contains_colon

    clean = RipMetadata(
        album_artist="A",
        album_title="B",
        year="1999",
        genre="Rock",
        tracks=(TrackTag(number=1, title="T", artist="A", isrc="X"),),
    )
    assert _metadata_contains_colon(clean, "mbid-no-colon") is False

    # Each previously-unchecked field, in isolation, now triggers restore.
    assert _metadata_contains_colon(replace(clean, year="1999: Remaster"), "m") is True
    assert _metadata_contains_colon(replace(clean, genre="Jazz: Fusion"), "m") is True
    assert (
        _metadata_contains_colon(
            replace(clean, tracks=(TrackTag(number=1, title="T", isrc="US:12"),)), "m"
        )
        is True
    )
    assert _metadata_contains_colon(clean, "urn:mbid") is True  # release id
    # …and the fields that were already covered still trigger it.
    assert _metadata_contains_colon(replace(clean, album_title="X: Y"), "m") is True
    # The classical work tags are escaped too (TASKS R213).
    from platterpus.classical_tags import ClassicalTags

    work = TrackTag(number=1, title="T", classical=ClassicalTags(work="Op. 47: No. 1"))
    assert _metadata_contains_colon(replace(clean, tracks=(work,)), "m") is True


def test_unknown_rip_tagging_runs_off_the_gui_thread(
    teardown_threads, tmp_path: Path
) -> None:
    """Post-rip tagging must not block the GUI thread (CLAUDE.md blood rule).

    With a metaflac whose write_tags blocks on an Event, _on_rip_finished
    must return *before* tagging completes — proof the work runs on a worker
    thread, not the GUI thread. Then release the gate, join, and confirm the
    tagging actually happened. (The AST fitness guard can't catch this: the
    blocking subprocess lives in the metaflac adapter, reached indirectly via
    apply_track_tags — so this behavioural test is the regression net.)
    """
    window = teardown_threads()
    gate = threading.Event()
    reached_write = threading.Event()
    tagged: list[Path] = []

    class _BlockingMetaflac:
        def write_tags(self, flac_path: Path, tags: dict[str, str]) -> None:
            reached_write.set()
            gate.wait(10)  # block the worker until the test releases it
            tagged.append(flac_path)

    window._metaflac = _BlockingMetaflac()  # type: ignore[assignment]
    window._active_rip_params = _params(tmp_path, unknown=True)
    album_dir = tmp_path / "Unknown Artist" / "Unknown Album"
    album_dir.mkdir(parents=True)
    (album_dir / "01 - Track 01.flac").write_bytes(b"")
    log_file = album_dir / "Unknown Album.log"
    log_file.write_text("", encoding="utf-8")

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now

    # The finish handler returned while tagging is still blocked → it ran on
    # a worker thread, not the GUI thread (had it been synchronous, this line
    # would only be reached after gate.wait timed out and tagging completed).
    assert window._post_rip_thread is not None
    assert reached_write.wait(5)  # the worker reached metaflac.write_tags…
    assert tagged == []  # …but hasn't finished — proof it's off the GUI thread
    assert window._active_rip_params is None  # cleared synchronously at finish

    gate.set()  # let the worker complete
    window._post_rip_thread.join(timeout=10)
    assert tagged == [album_dir / "01 - Track 01.flac"]


def test_known_rip_finish_skips_tag_post_processing(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    window = teardown_threads()
    calls: list[tuple[Path, bool]] = []
    monkeypatch.setattr(
        window,
        "run_unknown_post_processing",
        lambda out, picard, album=None, tracks=None: calls.append((out, picard)),
    )
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, "")

    report_writer.writer().flush()  # the report write is off-thread now

    assert calls == []  # identified discs are tagged by the ripper itself


def test_failed_unknown_rip_skips_tag_post_processing(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    window = teardown_threads()
    calls: list[tuple[Path, bool]] = []
    monkeypatch.setattr(
        window,
        "run_unknown_post_processing",
        lambda out, picard, album=None, tracks=None: calls.append((out, picard)),
    )
    window._active_rip_params = _params(tmp_path, unknown=True)

    window._on_rip_finished(False, "")  # rip failed

    assert calls == []  # nothing to tag


class _CapturingMetaflac(MetaflacAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[Path, dict[str, str]]] = []

    def write_tags(self, flac_path: Path, tags: dict[str, str]) -> None:
        self.calls.append((flac_path, dict(tags)))


def test_run_unknown_post_processing_applies_table_edits(
    teardown_threads, tmp_path: Path
) -> None:
    """The album fields the user edited in the track table reach the FLAC tags."""
    window = teardown_threads()
    fake = _CapturingMetaflac()
    window._metaflac = fake
    # Show two placeholder rows, then simulate the user editing the album.
    window._track_table.set_placeholder_tracks(2)
    window._track_table._album_artist_edit.setText("Various Artists")
    window._track_table._album_title_edit.setText("My Compilation")
    window._track_table._album_year_edit.setText("2001")
    for name in ("01 - Track 01.flac", "02 - Track 02.flac"):
        (tmp_path / name).write_bytes(b"")

    window.run_unknown_post_processing(tmp_path, launch_picard=False)

    assert len(fake.calls) == 2
    first_tags = fake.calls[0][1]
    assert first_tags["ALBUM"] == "My Compilation"
    assert first_tags["ALBUMARTIST"] == "Various Artists"
    assert first_tags["DATE"] == "2001"
    assert first_tags["TRACKNUMBER"] == "01"


def test_run_unknown_post_processing_uses_snapshot_not_widgets(
    teardown_threads, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BUG-1: given a GUI-thread snapshot, tagging uses it and must NOT read the
    track-table widgets (they aren't thread-safe on the post-rip daemon)."""
    window = teardown_threads()
    captured: dict = {}

    def _stub(mf, files, album, tracks, *, numbers):
        captured.update(album=album, tracks=tracks)
        # The real apply_track_tags returns the files that tagged successfully,
        # and the caller now uses that to work out which ones did NOT. A stub
        # returning None (what `dict.update` gives you) would make the stand-in
        # behave in a way the product never does.
        return list(files)

    monkeypatch.setattr("platterpus.ui.main_window_rip.apply_track_tags", _stub)

    def boom() -> None:
        raise AssertionError("the track table was read on the snapshot path")

    monkeypatch.setattr(window._track_table, "album_metadata", boom)
    monkeypatch.setattr(window._track_table, "tracks", boom)
    (tmp_path / "01 - A.flac").write_bytes(b"x")

    window.run_unknown_post_processing(tmp_path, False, album="ALBUM", tracks=["T"])

    assert captured == {"album": "ALBUM", "tracks": ["T"]}


def test_run_unknown_post_processing_rejects_off_gui_thread_read(
    teardown_threads, tmp_path: Path
) -> None:
    """BUG-1: called WITHOUT a snapshot from a non-GUI thread, it must refuse
    rather than silently race the Qt widgets.

    The refusal is a specific exception, not an `assert` (external review of
    2026-10-27, item 3.2): `python -O` strips asserts, so the old check vanished
    under exactly the flag a packager might set. Catching only
    `OffGuiThreadWidgetRead` is what makes this test fail on the old code."""
    import threading

    from platterpus.ui.main_window_rip import OffGuiThreadWidgetRead

    window = teardown_threads()
    errors: list[str] = []

    def run() -> None:
        try:
            window.run_unknown_post_processing(tmp_path, False)
        except OffGuiThreadWidgetRead as exc:
            errors.append(str(exc))

    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    assert errors and "GUI thread" in errors[0]


def test_finish_handler_clears_state_even_if_body_raises(
    teardown_threads, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BUG-5: if the finish body raises, the rip lock + state are STILL cleared.
    A linear clear used to be skipped on an exception, leaving _rip_thread set —
    and shutdown then treats a finished rip as live (drive left spinning)."""
    from types import SimpleNamespace

    window = teardown_threads()
    window._active_rip_params = _params(tmp_path, unknown=False)
    window._rip_thread = SimpleNamespace()  # sentinel "a rip is live"
    window._rip_worker = SimpleNamespace(needs_unknown_retry=False)

    def boom(*_a: object) -> None:
        raise RuntimeError("boom mid-finish")

    monkeypatch.setattr(window, "_finish_rip", boom)

    # Must NOT raise (the slot swallows + logs) and must clear all rip state.
    window._on_rip_finished(True, "")
    report_writer.writer().flush()  # the report write is off-thread now

    assert window._rip_thread is None
    assert window._rip_worker is None
    assert window._active_rip_params is None


# --- Drive-access diagnostics ---------------------------------------------


def _diag(severity: str, fix: str | None) -> DriveAccessDiagnosis:
    return DriveAccessDiagnosis(
        severity=severity, summary="s", detail="d", fix_command=fix
    )


def test_drives_unavailable_nudges_once_when_actionable(
    teardown_threads,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = teardown_threads()
    shown: list[DriveAccessDiagnosis] = []
    monkeypatch.setattr(window, "_present_drive_diagnosis", shown.append)
    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.diagnose_drive_access",
        lambda **kw: _diag("permission", "sudo usermod -aG cdrom $USER"),
    )

    window._on_drives_unavailable()
    window._on_drives_unavailable()  # refresh again — must NOT re-pop

    assert len(shown) == 1


def test_drives_unavailable_quiet_when_not_actionable(
    teardown_threads,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = teardown_threads()
    shown: list[DriveAccessDiagnosis] = []
    monkeypatch.setattr(window, "_present_drive_diagnosis", shown.append)
    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.diagnose_drive_access",
        lambda **kw: _diag("no_device", None),
    )

    window._on_drives_unavailable()

    assert shown == []  # nothing the user can do → don't interrupt


def test_tools_diagnose_always_shows(
    teardown_threads,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = teardown_threads()
    shown: list[DriveAccessDiagnosis] = []
    monkeypatch.setattr(window, "_present_drive_diagnosis", shown.append)
    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.diagnose_drive_access",
        lambda **kw: _diag("no_device", None),
    )

    window._show_drive_access_diagnosis()  # Tools → Diagnose

    assert len(shown) == 1  # shows regardless of severity


# --- An unknown disc's names come from what you typed (TASKS R430) --------


def _start_unknown_rip(
    teardown_threads, monkeypatch, tmp_path, *, tracks: int = 2, setup=None, **config
):
    """Press Start on an unknown disc; return ``(what the ripper got, warnings)``.

    What the ripper got is the ``rip()`` call's own arguments, or None when the
    window refused the start.
    """
    from platterpus.ui import message_boxes
    from platterpus.workers.rip_worker import RipParameters

    class _StubHandle:
        def log_lines(self):
            return iter(())

        def wait(self, timeout=None):
            return 0

        def cancel(self, term_timeout: float = 5.0):
            return -15

    sent: list[dict] = []
    backend = _FakeBackend()
    backend.rip = lambda **kw: (sent.append(kw), _StubHandle())[1]  # type: ignore[assignment]
    window = teardown_threads(backend=backend)
    warned: list[str] = []
    monkeypatch.setattr(
        message_boxes,
        "warning",
        lambda _parent, _title, text, *a, **k: warned.append(text),
    )
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _override: True
    )
    for name, value in config.items():
        setattr(window._config, name, value)
    window._current_num_tracks = tracks
    window._track_table.set_placeholder_tracks(tracks)
    if setup is not None:
        setup(window)
    window._on_rip_requested(
        RipParameters(
            drive="/dev/sr0",
            release_id="",
            output_dir=tmp_path,
            track_template="not this one",
            unknown=True,
        )
    )
    thread = window._rip_thread
    if thread is not None and thread.isRunning():
        thread.quit()
        thread.wait(2000)
    return (sent[0] if sent else None), warned


def _names_written(sent: dict) -> list[str]:
    """Each track's path as cyanrip would write it, from the call's own arguments."""
    from platterpus import naming
    from platterpus.adapters import cyanrip_backend

    meta = sent["metadata"]
    folder, file = cyanrip_backend._path_schemes(sent["track_template"], meta, None)
    album = {"album_artist": meta.album_artist, "album": meta.album_title}
    return [
        naming.render_scheme(
            f"{folder}/{file}", {**album, "track": str(t.number), "title": t.title}
        )
        for t in meta.tracks
    ]


def _type_titles(window) -> None:
    from dataclasses import replace

    _set_album(window, "Me", "My Mix")
    rows = window._track_table.tracks()
    window._track_table._model.set_tracks(
        [replace(rows[0], title="7 Years"), replace(rows[1], title="  ")]
    )


def test_an_unknown_discs_files_are_named_after_the_titles_you_typed(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """They were `1 - Track 1.flac` whatever you typed, while the tags carried the
    titles. A blank one stands as its placeholder."""
    sent, warned = _start_unknown_rip(
        teardown_threads, monkeypatch, tmp_path, setup=_type_titles
    )
    assert warned == [] and sent is not None
    assert _names_written(sent) == ["Me/My Mix/1 - 7 Years", "Me/My Mix/2 - Track 02"]


def test_an_unknown_disc_with_nothing_typed_keeps_its_placeholder_names(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    sent, warned = _start_unknown_rip(
        teardown_threads, monkeypatch, tmp_path, setup=lambda w: _set_album(w, "", "")
    )
    assert warned == [] and sent is not None
    assert _names_written(sent) == [
        "Unknown Artist/Unknown Album/1 - Track 01",
        "Unknown Artist/Unknown Album/2 - Track 02",
    ]


def test_the_unknown_discs_own_pattern_in_settings_is_used(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """*Track template (unknown)* did nothing: a fixed pattern replaced it."""
    sent, _warned = _start_unknown_rip(
        teardown_threads,
        monkeypatch,
        tmp_path,
        setup=_type_titles,
        track_template_unknown="Unsorted/%d/%n",
    )
    assert sent is not None
    assert _names_written(sent)[0] == "Unsorted/My Mix/7 Years"


def test_a_second_unknown_disc_never_lands_on_the_first(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Two different discs both left at "Unknown Album" name one folder, and the
    second would overwrite the first's master: it gets the next free number."""
    artist = tmp_path / "Unknown Artist"
    for folder in ("Unknown Album", "Unknown Album (2)"):
        (artist / folder).mkdir(parents=True)
        (artist / folder / "1 - Track 01.flac").write_bytes(b"not really audio")
    sent, _warned = _start_unknown_rip(teardown_threads, monkeypatch, tmp_path)
    assert sent is not None
    assert _names_written(sent)[0].startswith("Unknown Artist/Unknown Album (3)/")
    assert sent["metadata"].album_title == "Unknown Album", "the number is the folder's"
    assert sent["overwrite_existing"] is False


@pytest.mark.parametrize(
    ("character", "times", "ticked", "says"),
    [
        ("..", 1, True, "outside your output directory"),
        ("日", 90, True, "270 bytes"),
        ("Mix", 1, False, "No tracks selected"),
    ],
    ids=["a path, not a name", "too long", "nothing ticked"],
)
def test_an_unknown_disc_is_checked_before_start(
    teardown_threads,
    monkeypatch,
    tmp_path,
    character: str,
    times: int,
    ticked: bool,
    says: str,
) -> None:
    """The check a listed disc gets. With no track ticked the whole disc was
    ripped, because an empty selection reads as "every track" further on."""

    def type_it(window) -> None:
        _set_album(window, "Me", character * times)
        window._track_table.set_all_selected(ticked)

    sent, warned = _start_unknown_rip(
        teardown_threads, monkeypatch, tmp_path, setup=type_it
    )
    assert sent is None, "the rip started"
    assert len(warned) == 1 and says in warned[0], warned


# --- Known-disc overwrite confirm (2026-07-08 trust audit) ----------------


def _album(
    artist: str, title: str, year: str = "", *, disc: int = 1, discs: int = 1
) -> RipMetadata:
    """The album-level metadata the overwrite guard predicts a folder from."""
    return RipMetadata(
        album_artist=artist,
        album_title=title,
        year=year,
        disc_number=disc,
        total_discs=discs,
    )


def test_known_album_folder_matches_cyanrip_folder_derivation(tmp_path) -> None:
    """The folder a known-disc rip lands in is the TRACK template's folder part
    rendered from the tags — including cyanrip's ':' → '∶' path sanitisation."""
    from platterpus.ui.main_window_helpers import known_album_folders

    root = tmp_path
    folders = known_album_folders(
        root, "%A/%d/%t - %n", _album("The Police", "Best: Hits", "1995")
    )
    assert folders == (root / "The Police" / "Best∶ Hits",)
    # The year preset puts the 4-digit year in the folder, not the filename.
    folders2 = known_album_folders(
        root, "%A/%d (%Y)/%t - %n", _album("Air", "Moon Safari", "1998")
    )
    assert folders2 == (root / "Air" / "Moon Safari (1998)",)


def test_the_overwrite_guard_finds_a_folder_our_glyph_table_cannot_predict(
    tmp_path,
) -> None:
    """A completed 14-track archival rip was overwritten because of one character.

    Measured 2026-08-23, full-acceptance hardware run. An album titled
    ``full acceptance: angle<bracket …`` landed on disk as
    ``full acceptance∶ angle‹bracket …`` — the ``<`` mapped to U+2039, a mapping
    absent from `naming._VALUE_SANITISE`. `known_album_folder` therefore named a
    folder that did not exist, `_dir_has_audio` said "empty", the
    *"Album already ripped"* prompt never fired, and a 2-track rip replaced the
    14-track one with no warning. The old docstring called that direction
    fail-safe: *"it can only ever miss a collision, never invent one."* Missing
    the collision is the destructive outcome.

    So this test uses ``>`` — deliberately NOT a character our table maps — with a
    stand-in glyph we have never observed. It therefore exercises the *mechanism*
    (resolve the prediction against what is on disk) rather than the one table
    entry added alongside it. Reverting the resolver makes the first assertion
    return the unsanitised literal, which is the bug.
    """
    from platterpus.ui.main_window_helpers import _dir_has_audio, known_album_folders

    root = tmp_path
    # The subject is `"` — and since 2026-08-24 that choice is principled rather
    # than arbitrary. Our table is now derived from the fork's generated contract
    # (P7b) and covers every substituted character EXCEPT the double quote, which
    # has TWO rows there (U+201C and U+201D) because the glyph is chosen by a
    # parity flag that every substituted character toggles and that resets at each
    # `{tag}` boundary (P7d). A lookup table provably cannot predict it. So this
    # asserts the resolver handles the one case the contract itself says no table
    # can — which is the argument for reading the disk rather than predicting.
    real = root / "The Police" / "Songs “About” Nothing"
    real.mkdir(parents=True)
    (real / "01 - Roxanne.flac").write_bytes(b"audio")

    found = known_album_folders(
        root, "%A/%d/%t - %n", _album("The Police", 'Songs "About" Nothing')
    )
    assert found == (real,), (
        "the guard did not find the folder cyanrip actually wrote — this is the "
        "silent-overwrite defect: it would report an empty target and rip over a "
        f"finished archival master (looked at {found})"
    )
    assert _dir_has_audio(found[0]), "found the folder but not the audio in it"

    # A DIFFERENT album must not be captured. The two titles differ only in a
    # non-ASCII character, which is exactly the false match a naive "are both
    # sides odd glyphs?" rule makes — and the ONLY folder on disk is the other
    # one, so the scan genuinely runs. (Creating the probe's own folder here made
    # this assertion vacuous: the resolver took the literal branch and never
    # compared anything. Caught by `scripts/revert_probe.py`.)
    (root / "The Police" / "Cafè").mkdir()
    probe = known_album_folders(root, "%A/%d/%t - %n", _album("The Police", "Café"))
    assert probe == (root / "The Police" / "Café",), (
        "matched a near-identical title as a substitution — an accented letter is "
        "not a sanitiser stand-in, and treating it as one would warn about the "
        f"wrong album (got {probe})"
    )

    # Two candidates that could each be the rendering → BOTH come back, so the
    # prompt can name them (maintainer ruling, 2026-09-27). This used to fall back
    # to the literal prediction, a folder that does not exist, and the guard then
    # stood down: no dialog, over a folder that might hold a finished rip. The
    # quote's two glyphs make this a REAL ambiguity rather than a contrived one:
    # both are legitimate renderings of the same title, and which one cyanrip
    # picks depends on parity we cannot see.
    (root / "Ambiguous").mkdir()
    (root / "Ambiguous" / "a“b").mkdir()
    (root / "Ambiguous" / "a”b").mkdir()
    tied = known_album_folders(root, "%A/%d/%t - %n", _album("Ambiguous", 'a"b'))
    assert tied == (root / "Ambiguous" / "a“b", root / "Ambiguous" / "a”b"), (
        "a tie between two equally-plausible folders must return both, so the "
        f"overwrite prompt can ask about each; got {tied}"
    )


def test_known_album_folders_follows_every_look_alike_branch(tmp_path) -> None:
    """A tie at the ARTIST folder is followed into each artist, not dropped.

    The walk branches rather than ending at the first tie, so the album folder is
    looked for under every look-alike artist. Here only one of the two holds the
    album; the other branch contributes its literal (not-yet-created) path, which
    is still a place cyanrip could write, so it is still a candidate.
    """
    from platterpus.ui.main_window_helpers import known_album_folders

    left, right = tmp_path / "x“y", tmp_path / "x”y"
    (left / "Album").mkdir(parents=True)
    right.mkdir()
    # A FILE with a matching name is not a folder the rip can land in.
    (tmp_path / "x‹y").write_bytes(b"not a folder")

    folders = known_album_folders(tmp_path, "%A/%d/%t - %n", _album('x"y', "Album"))
    assert folders == (left / "Album", right / "Album"), folders


def test_an_existing_literal_folder_does_not_hide_its_look_alikes(tmp_path) -> None:
    """Review R3: `a"b` exists (empty) beside `a“b` (a finished rip).

    cyanrip never writes a `"` into a folder name (it writes `“` or `”`, P7d), but
    a folder can still carry one: an unknown-disc rip keeps the title as typed.
    The resolver took an existing literal and stopped, so `a“b` was never looked
    at and the guard saw one empty folder.
    """
    from platterpus.ui.main_window_helpers import _dir_has_audio, known_album_folders

    literal = tmp_path / "Art" / 'a"b'
    written = tmp_path / "Art" / "a“b"
    literal.mkdir(parents=True)
    written.mkdir()
    (written / "01 - One.flac").write_bytes(b"not really audio")

    folders = known_album_folders(tmp_path, "%A/%d/%t - %n", _album("Art", 'a"b'))
    assert written in folders, f"the full look-alike was hidden: {folders}"
    assert literal in folders, f"the existing literal was dropped: {folders}"
    assert [f for f in folders if _dir_has_audio(f)] == [written], folders


def test_free_album_folder_template_skips_a_suffix_taken_under_any_candidate(
    tmp_path,
) -> None:
    """The "Rip to a new folder" choice must not land on a look-alike with a rip.

    `a“b (2)` is empty but `a”b (2)` holds audio, and cyanrip may write either,
    so (2) is not free. Checking only one candidate would pick (2) and could
    overwrite the very rip the user chose a new folder to keep.
    """
    from platterpus.ui.main_window_helpers import free_album_folder_template

    artist = tmp_path / "Ambiguous"
    (artist / "a“b (2)").mkdir(parents=True)
    (artist / "a”b (2)").mkdir()
    (artist / "a”b (2)" / "01.flac").write_bytes(b"x")

    track_out = free_album_folder_template(
        tmp_path, "%A/%d/%t - %n", _album("Ambiguous", 'a"b')
    )
    assert track_out == "%A/%d (3)/%t - %n"


def test_suffix_album_folder_template_suffixes_only_the_album_folder() -> None:
    from platterpus.ui.main_window_helpers import suffix_album_folder_template

    # The suffix lands on the album's own folder (the file's parent), keeping the
    # tag tokens intact so the FLAC album tag is unchanged — only the folder gets
    # a "(2)".
    assert suffix_album_folder_template("%A/%d/%t - %n", 2) == "%A/%d (2)/%t - %n"
    assert suffix_album_folder_template("%A/%d (%Y)/%d", 3) == "%A/%d (%Y) (3)/%d"
    # A single-segment template has no folder of its own: its rip lands in
    # cyanrip's default `<album> [FLAC]`, so the numbered folder is that one,
    # written out. Returned unchanged, "Rip to a new folder" found nothing free.
    assert suffix_album_folder_template("%d", 2) == "%d [FLAC] (2)/%d"
    assert suffix_album_folder_template("%t - %n", 3) == "%d [FLAC] (3)/%t - %n"


def test_free_album_folder_template_finds_smallest_free_sibling(tmp_path) -> None:
    from platterpus.ui.main_window_helpers import free_album_folder_template

    root = tmp_path
    artist, title, year = "Air", "Moon Safari", "1998"
    for name in ("Moon Safari", "Moon Safari (2)"):  # occupy base + (2)
        d = root / artist / name
        d.mkdir(parents=True)
        (d / "01.flac").write_bytes(b"x")
    track_out = free_album_folder_template(
        root, "%A/%d/%t - %n", _album(artist, title, year)
    )
    assert track_out == "%A/%d (3)/%t - %n"


def _known_params(output_dir: Path):
    from platterpus.workers.rip_worker import RipParameters

    return RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=output_dir,
        track_template="%A/%d/%t - %n",
        unknown=False,
    )


def _set_album(window, artist: str, title: str) -> None:
    window._track_table._album_artist_edit.setText(artist)
    window._track_table._album_title_edit.setText(title)


def _occupy_album_folder(root: Path, artist: str, title: str) -> None:
    d = root / artist / title
    d.mkdir(parents=True)
    (d / "01.flac").write_bytes(b"not really audio")


def _pick_dialog_button(monkeypatch, text_prefix: str) -> None:
    """Make the next QMessageBox 'click' the button whose text starts with
    ``text_prefix`` (so a custom-button confirm can be driven in a test)."""

    def fake_exec(self) -> int:
        self._picked = next(
            (b for b in self.buttons() if b.text().startswith(text_prefix)), None
        )
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: self._picked)


def test_known_overwrite_no_existing_audio_proceeds_silently(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    window = teardown_threads()
    _set_album(window, "Air", "Moon Safari")

    def _boom(self) -> int:
        raise AssertionError("the overwrite dialog must not appear for an empty folder")

    monkeypatch.setattr(QMessageBox, "exec", _boom)
    params = _known_params(tmp_path)
    assert window._confirm_known_overwrite(params) is params
    # Nothing to replace, so no consent: `.37`'s refusal stays the backstop for a
    # file the guard did not know was there (round 44 lap 4 S10).
    assert params.overwrite_existing is False


def test_known_overwrite_replace_keeps_the_same_folder(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    window = teardown_threads()
    _set_album(window, "Air", "Moon Safari")
    _occupy_album_folder(tmp_path, "Air", "Moon Safari")
    _pick_dialog_button(monkeypatch, "Replace")
    result = window._confirm_known_overwrite(_known_params(tmp_path))
    assert result is not None
    assert result.track_template == "%A/%d/%t - %n"  # unchanged → replaces in place
    # The person's Replace is the consent cyanrip `.37` needs to overwrite
    # (`--overwrite-existing`, round 44 lap 4 S10); no other answer gives it.
    assert result.overwrite_existing is True


def test_known_overwrite_new_folder_suffixes_the_track_template(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    window = teardown_threads()
    _set_album(window, "Air", "Moon Safari")
    _occupy_album_folder(tmp_path, "Air", "Moon Safari")
    _pick_dialog_button(monkeypatch, "Rip to a new folder")
    result = window._confirm_known_overwrite(_known_params(tmp_path))
    assert result is not None
    assert result.track_template == "%A/%d (2)/%t - %n"
    assert result.overwrite_existing is False  # a free folder: no consent given


def test_known_overwrite_cancel_aborts(teardown_threads, monkeypatch, tmp_path) -> None:
    window = teardown_threads()
    _set_album(window, "Air", "Moon Safari")
    _occupy_album_folder(tmp_path, "Air", "Moon Safari")
    _pick_dialog_button(monkeypatch, "Cancel")
    assert window._confirm_known_overwrite(_known_params(tmp_path)) is None


def test_an_unknown_album_rip_never_carries_a_replace(
    teardown_threads, tmp_path
) -> None:
    """The auto-heal retry rewrites a known rip as unknown, into another folder:
    a Replace given for the first folder is not consent for that one."""
    from dataclasses import replace

    window = teardown_threads()
    _set_album(window, "Air", "Moon Safari")
    consented = replace(_known_params(tmp_path), overwrite_existing=True)
    assert window._as_unknown_params(consented).overwrite_existing is False


# --- Two look-alike folders: ask, name both, withhold Replace (2026-09-27) ---
#
# Maintainer ruling: when two folders on disk could each be this album's, the
# guard must not stand down. The tests below drive `_confirm_known_overwrite`,
# the production prompt, with real folders in tmp_path. `exec` is replaced so no
# event loop runs, but the box it receives is the one production built: its text,
# its buttons and its label are what a user would see.


def _record_dialog(monkeypatch, pick: str | None) -> list[dict[str, object]]:
    """Capture every QMessageBox that `exec`s, then 'click' ``pick`` on it.

    ``pick`` is a button-text prefix, or ``None`` to dismiss the box without a
    button (Esc / window close), which is what Qt reports as a None
    ``clickedButton()``.
    """
    from PySide6.QtWidgets import QLabel

    seen: list[dict[str, object]] = []

    def fake_exec(self) -> int:
        label = self.findChild(QLabel, "qt_msgbox_label")
        seen.append(
            {
                "title": self.windowTitle(),
                "text": self.text(),
                "informative": self.informativeText(),
                "buttons": [b.text().replace("&", "") for b in self.buttons()],
                "label_text": label.text() if label is not None else None,
                "label_format": label.textFormat() if label is not None else None,
            }
        )
        self._picked = (
            None
            if pick is None
            else next(
                b for b in self.buttons() if b.text().replace("&", "").startswith(pick)
            )
        )
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: self._picked)
    return seen


def _two_look_alikes(root: Path, *, audio_in: tuple[str, ...]) -> tuple[Path, Path]:
    """`Ambiguous/a“b` and `Ambiguous/a”b`, with audio in the ones named."""
    folders = (root / "Ambiguous" / "a“b", root / "Ambiguous" / "a”b")
    for folder in folders:
        folder.mkdir(parents=True)
        if folder.name in audio_in:
            (folder / "01 - Track.flac").write_bytes(b"not really audio")
    return folders


def test_known_overwrite_asks_when_two_look_alike_folders_could_be_the_target(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """The prompt appears, names BOTH folders, and offers no Replace.

    Only the SECOND folder holds a rip, deliberately: the old code stood down on
    the tie and checked a folder that did not exist, and a fix that checked only
    the first candidate would find it empty. Either would rip with no prompt.
    """
    from PySide6.QtCore import Qt

    window = teardown_threads()
    _set_album(window, "Ambiguous", 'a"b')
    left, right = _two_look_alikes(tmp_path, audio_in=("a”b",))
    seen = _record_dialog(monkeypatch, "Cancel")

    assert window._confirm_known_overwrite(_known_params(tmp_path)) is None
    assert len(seen) == 1, f"expected exactly one overwrite prompt, got {seen}"
    prompt = seen[0]
    assert prompt["title"] == "Album already ripped"
    text = str(prompt["text"])
    assert str(left) in text and str(right) in text, text
    assert f"{right} — ⚠ already holds a rip" in text, text
    assert f"{left} — no rip" in text, text
    # The label the user reads carries both names and cannot parse them as markup.
    assert prompt["label_text"] == text
    assert prompt["label_format"] == Qt.TextFormat.PlainText
    # Replace would mean "overwrite THE folder", and there is not one.
    buttons = prompt["buttons"]
    assert isinstance(buttons, list)
    assert not any(b.startswith("Replace") for b in buttons), buttons
    assert "Rip to a new folder" in buttons and "Cancel" in buttons, buttons
    assert "Replace is not offered" in str(prompt["informative"])


def test_known_overwrite_asks_when_an_empty_literal_sits_beside_a_full_look_alike(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Review R3, through the production prompt: the rip must not start silently.

    Before the fix the empty `a"b` was the only candidate, so the guard returned
    params with no dialog and cyanrip wrote into `a“b` over a finished rip.
    """
    window = teardown_threads()
    _set_album(window, "Ambiguous", 'a"b')
    literal = tmp_path / "Ambiguous" / 'a"b'
    literal.mkdir(parents=True)
    written = _two_look_alikes(tmp_path, audio_in=("a“b",))[0]
    written.parent.joinpath("a”b").rmdir()
    seen = _record_dialog(monkeypatch, "Cancel")

    assert window._confirm_known_overwrite(_known_params(tmp_path)) is None
    assert len(seen) == 1, f"no prompt over {written}, which holds a rip: {seen}"
    text = str(seen[0]["text"])
    assert f"{written} — ⚠ already holds a rip" in text, text
    assert seen[0]["title"] == "Album already ripped"


def test_known_overwrite_ambiguous_dismissal_is_not_consent_to_replace(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Closing the ambiguous prompt cancels; it must not read as Replace.

    With Replace withheld its button is None, and a dismissed box's clicked
    button is None too, so a bare `clicked is replace_btn` would be True.
    """
    window = teardown_threads()
    _set_album(window, "Ambiguous", 'a"b')
    _two_look_alikes(tmp_path, audio_in=("a“b", "a”b"))
    seen = _record_dialog(monkeypatch, None)

    assert window._confirm_known_overwrite(_known_params(tmp_path)) is None
    assert len(seen) == 1


def test_known_overwrite_ambiguous_new_folder_is_suffixed(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    window = teardown_threads()
    _set_album(window, "Ambiguous", 'a"b')
    _two_look_alikes(tmp_path, audio_in=("a“b", "a”b"))
    _record_dialog(monkeypatch, "Rip to a new folder")

    result = window._confirm_known_overwrite(_known_params(tmp_path))
    assert result is not None
    assert result.track_template == "%A/%d (2)/%t - %n"
    assert result.overwrite_existing is False


def test_known_overwrite_ambiguous_with_no_audio_still_asks_and_claims_no_rip(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """The maintainer's ruling (2026-09-28): a tie ALWAYS asks, because the rip
    would land in whichever look-alike cyanrip picks. With neither holding a rip,
    the prompt must not say one does: its title and its text say which it is.
    A single empty folder still asks nothing (the next test's neighbour case)."""
    window = teardown_threads()
    _set_album(window, "Ambiguous", 'a"b')
    left, right = _two_look_alikes(tmp_path, audio_in=())
    seen = _record_dialog(monkeypatch, "Cancel")

    assert window._confirm_known_overwrite(_known_params(tmp_path)) is None
    assert len(seen) == 1, seen
    prompt = seen[0]
    assert prompt["title"] == "Which album folder?"
    text = str(prompt["text"])
    assert "already holds a rip" not in text, text
    assert f"{left} — no rip" in text and f"{right} — no rip" in text, text
    assert "Neither holds a rip yet" in text, text
    buttons = prompt["buttons"]
    assert isinstance(buttons, list)
    assert not any(b.startswith("Replace") for b in buttons), buttons


def test_known_overwrite_single_empty_folder_still_asks_nothing(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """The neighbour the ruling does not change: ONE folder with no rip in it is
    not a tie and holds nothing to overwrite, so there is no prompt."""
    window = teardown_threads()
    _set_album(window, "Ambiguous", 'a"b')
    folder = _two_look_alikes(tmp_path, audio_in=())[0]
    folder.parent.joinpath("a”b").rmdir()
    seen = _record_dialog(monkeypatch, "Cancel")

    params = _known_params(tmp_path)
    assert window._confirm_known_overwrite(params) is params
    assert seen == []


# --- The folder checked is the folder cyanrip writes (R4, R5, 2026-09-28) ---
#
# cyanrip's `-D` is built from the TRACK template's folder part, filled with the
# disc position the rip sends as `-c`. The guard used to render the DISC template
# (which no rip read; removed, TASKS R431) as disc 1 of 1, so these two custom
# setups ripped over a finished rip without asking. The prompts below are the production
# prompt; only `exec` is replaced.


def test_known_overwrite_checks_the_track_templates_own_folder(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """A hand-edited track template whose folder is not the default layout's.

    `%A/%d (%Y)/…` writes into `Art/Alb (2000)`; `Art/Alb`, the default's, is
    empty. The guard must look where the rip goes, so the prompt fires and names
    `Alb (2000)`.
    """
    window = teardown_threads()
    _set_album(window, "Art", "Alb")
    window._track_table._album_year_edit.setText("2000")
    written = tmp_path / "Art" / "Alb (2000)"
    written.mkdir(parents=True)
    (written / "01 - One.flac").write_bytes(b"not really audio")
    (tmp_path / "Art" / "Alb").mkdir()  # the default layout's folder: empty
    seen = _record_dialog(monkeypatch, "Cancel")

    from dataclasses import replace

    params = replace(_known_params(tmp_path), track_template="%A/%d (%Y)/%t - %n")
    assert window._confirm_known_overwrite(params) is None
    assert len(seen) == 1, f"no prompt over {written}, which holds a rip: {seen}"
    assert seen[0]["title"] == "Album already ripped"
    assert str(written) in str(seen[0]["text"]), seen[0]["text"]


def test_rip_to_a_new_folder_tests_the_track_templates_suffixed_folder(
    tmp_path,
) -> None:
    """ "Rip to a new folder" must be free where the rip goes.

    With the track template `%A/%d (%Y)/…`, a (2) lands in `Alb (2000) (2)`. That
    one is taken here, and `Alb (2)` (the default layout's) is free, so testing the
    wrong folder picks (2) and rips over `Alb (2000) (2)`.
    """
    from platterpus.ui.main_window_helpers import free_album_folder_template

    taken = tmp_path / "Art" / "Alb (2000) (2)"
    taken.mkdir(parents=True)
    (taken / "01.flac").write_bytes(b"x")
    track_out = free_album_folder_template(
        tmp_path, "%A/%d (%Y)/%t - %n", _album("Art", "Alb", "2000")
    )
    assert track_out == "%A/%d (%Y) (3)/%t - %n", track_out


def _disc_of_a_set(mbid: str, disc: int, discs: int) -> ReleaseDetail:
    return ReleaseDetail(
        summary=ReleaseSummary(
            mbid=mbid,
            title="Alb",
            artist_credit="Art",
            disc_number=disc,
            total_discs=discs,
        ),
        tracks=(TrackSummary(number=1, title="One"),),
    )


def test_known_overwrite_checks_the_disc_of_the_set_being_ripped(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Disc 2 of 2, a `%N` folder, and disc 2 already ripped: the prompt fires.

    The guard used to predict disc 1's folder for every disc, so it found
    `Alb (Disc 1)` empty and asked nothing while the rip, sent `-c 2/2`, wrote
    over `Alb (Disc 2)`.
    """
    from dataclasses import replace

    window = teardown_threads()
    _set_album(window, "Art", "Alb")
    params = replace(_known_params(tmp_path), track_template="%A/%d (Disc %N)/%t - %n")
    window._current_release_detail = _disc_of_a_set(params.release_id, 2, 2)
    written = tmp_path / "Art" / "Alb (Disc 2)"
    written.mkdir(parents=True)
    (written / "01 - One.flac").write_bytes(b"not really audio")
    seen = _record_dialog(monkeypatch, "Cancel")

    assert window._confirm_known_overwrite(params) is None
    assert len(seen) == 1, f"no prompt over {written}, which holds a rip: {seen}"
    assert str(written) in str(seen[0]["text"]), seen[0]["text"]


def test_known_overwrite_does_not_name_disc_1_when_ripping_disc_2(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """The mirror case: disc 1 of the set is ripped, disc 2 is not.

    Disc 2's rip writes into `Alb (Disc 2)`, which is empty, so there is nothing
    to ask. The old guard named `Alb (Disc 1)` here and offered Replace, which
    would have written disc 2 somewhere the prompt never named.
    """
    from dataclasses import replace

    window = teardown_threads()
    _set_album(window, "Art", "Alb")
    params = replace(_known_params(tmp_path), track_template="%A/%d (Disc %N)/%t - %n")
    window._current_release_detail = _disc_of_a_set(params.release_id, 2, 2)
    other = tmp_path / "Art" / "Alb (Disc 1)"
    other.mkdir(parents=True)
    (other / "01 - One.flac").write_bytes(b"not really audio")
    seen = _record_dialog(monkeypatch, "Cancel")

    assert window._confirm_known_overwrite(params) is params
    assert seen == [], seen


def test_known_overwrite_checks_cyanrips_own_folder_when_the_template_has_none(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """No folder part: no `-D` is sent and cyanrip writes `<album> [FLAC]`.

    Until 2026-09-28 the guard logged "overwrite check not run" and let the rip
    overwrite that folder without a word. It now checks the folder cyanrip
    really writes, and "Rip to a new folder" numbers that folder."""
    from dataclasses import replace

    window = teardown_threads()
    _set_album(window, "Art", "Alb")
    written = tmp_path / "Alb [FLAC]"
    written.mkdir()
    (written / "01 - One.flac").write_bytes(b"not really audio")
    seen = _record_dialog(monkeypatch, "Rip to a new folder")
    params = replace(_known_params(tmp_path), track_template="%t - %n")
    result = window._confirm_known_overwrite(params)
    assert len(seen) == 1, "no prompt over the folder cyanrip writes"
    assert seen[0]["title"] == "Album already ripped", seen[0]
    assert "Replace" in seen[0]["buttons"], seen[0]["buttons"]
    assert str(written) in str(seen[0]["text"]), seen[0]["text"]
    assert result is not None
    assert result.track_template == "%d [FLAC] (2)/%t - %n", result


def test_known_overwrite_ignores_a_look_alike_branch_that_holds_no_album(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Two artist spellings the app itself makes: an unknown-disc rip turns `/`
    into `-` (`AC-DC`), cyanrip into `∕` (`AC∕DC`). The resolver returns a path
    under each, and one does not exist. That phantom was counted as a tie: a first
    rip was asked "which folder?" with no Replace, and a re-rip lost Replace."""
    from dataclasses import replace

    window = teardown_threads()
    _set_album(window, "AC/DC", "Highway to Hell")
    (tmp_path / "AC-DC" / "Live Bootleg").mkdir(parents=True)
    (tmp_path / "AC-DC" / "Live Bootleg" / "01.flac").write_bytes(b"x")
    ripped = tmp_path / "AC\u2215DC" / "Back in Black"
    ripped.mkdir(parents=True)
    (ripped / "01.flac").write_bytes(b"x")

    # A first rip of an album with no folder anywhere: nothing to ask.
    seen = _record_dialog(monkeypatch, "Cancel")
    params = _known_params(tmp_path)
    assert window._confirm_known_overwrite(params) is params
    assert seen == [], seen

    # A re-rip: the one real folder, with Replace, and a definite overwrite.
    _set_album(window, "AC/DC", "Back in Black")
    seen = _record_dialog(monkeypatch, "Replace")
    # The same folder and templates, now with the Replace's consent (round 44).
    assert window._confirm_known_overwrite(params) == replace(
        params, overwrite_existing=True
    )
    assert len(seen) == 1, seen
    assert seen[0]["title"] == "Album already ripped", seen[0]
    assert "Replace" in seen[0]["buttons"], seen[0]["buttons"]
    assert str(ripped) in str(seen[0]["text"]), seen[0]["text"]
    assert "will overwrite" in str(seen[0]["text"]), seen[0]["text"]
    assert "AC-DC" not in str(seen[0]["text"]), "the prompt names a phantom"


def test_known_overwrite_does_not_promise_an_overwrite_of_a_look_alike(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """The one existing folder is a look-alike of the predicted one (cyanrip may
    pick either glyph for a `"`): the prompt says it MAY write there."""
    window = teardown_threads()
    _set_album(window, "Art", 'a"b')
    from platterpus.adapters.cyanrip_backend import predicted_album_folder

    predicted = predicted_album_folder(
        "%A/%d/%t - %n", window._rip_metadata_for(_known_params(tmp_path))
    )
    literal = predicted.split("/")[-1]
    other = "a\u201db" if literal != "a\u201db" else "a\u201cb"
    ripped = tmp_path / "Art" / other
    ripped.mkdir(parents=True)
    (ripped / "01.flac").write_bytes(b"x")
    seen = _record_dialog(monkeypatch, "Cancel")
    assert window._confirm_known_overwrite(_known_params(tmp_path)) is None
    assert len(seen) == 1, seen
    assert "may write into it" in str(seen[0]["text"]), seen[0]["text"]
    assert "will overwrite" not in str(seen[0]["text"]), seen[0]["text"]


# --- First-run drive-setup offer + manual offset -------------------------


def test_should_offer_when_unconfigured_and_not_prompted(
    teardown_threads, monkeypatch
) -> None:

    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.is_offset_configured", lambda _override: False
    )
    window = teardown_threads(config=Config(drive_setup_prompted=False))
    assert window._should_offer_drive_setup() is True


def test_no_offer_when_already_prompted(teardown_threads, monkeypatch) -> None:

    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.is_offset_configured", lambda _override: False
    )
    window = teardown_threads(config=Config(drive_setup_prompted=True))
    assert window._should_offer_drive_setup() is False


def test_no_offer_when_offset_already_configured(teardown_threads, monkeypatch) -> None:

    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.is_offset_configured", lambda _override: True
    )
    window = teardown_threads(config=Config(drive_setup_prompted=False))
    assert window._should_offer_drive_setup() is False


def test_maybe_offer_records_prompt_and_launches_on_yes(
    teardown_threads, monkeypatch
) -> None:

    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.is_offset_configured", lambda _override: False
    )
    saved: list[Config] = []
    window = teardown_threads(
        config=Config(drive_setup_prompted=False), save_cfg=saved.append
    )
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
    )
    launched: list[bool] = []
    monkeypatch.setattr(window, "_on_drive_setup", lambda: launched.append(True))

    window._maybe_offer_drive_setup()

    # Recorded so it never re-nags, persisted, and the wizard was launched.
    assert window._config.drive_setup_prompted is True
    assert saved and saved[-1].drive_setup_prompted is True
    assert launched == [True]


def test_maybe_offer_promises_only_what_setup_does(
    teardown_threads, monkeypatch
) -> None:
    """What the first-run offer promises is what Set up drive does.

    It said "you can auto-detect it (insert a popular commercial CD)" before
    cyanrip's offset finder was wired in (found by the 2026-11-12 audit against
    the owner's EAC guide); then, from 2026-11-25 (TASKS R150) until 2026-12-21,
    "otherwise you enter it by hand", when setup could also find it from a disc
    (TASKS R399). The offer names the AccurateRip drive list, the disc search by
    the button's own words, and typing it in by hand."""
    from platterpus.ui.drive_setup_dialog import offset_button_label

    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.is_offset_configured", lambda _override: False
    )
    window = teardown_threads(config=Config(drive_setup_prompted=False))
    asked: list[str] = []

    def question(_parent: object, _title: str, text: str, *a: object) -> object:
        asked.append(text)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(message_boxes, "question", question)
    window._maybe_offer_drive_setup()
    assert len(asked) == 1
    assert "auto-detect" not in asked[0] and "popular commercial CD" not in asked[0]
    assert "AccurateRip's drive list" in asked[0] and "by hand" in asked[0]
    # The search is named by the button Set up drive shows for a drive with
    # no offset, and a sentence never carries Qt's mnemonic ampersand.
    assert offset_button_label(saved=False) == "Find &offset from this disc"
    assert "Find offset from this disc" in asked[0]
    assert "otherwise you enter it by hand" not in asked[0]


def test_maybe_offer_no_launch_on_no(teardown_threads, monkeypatch) -> None:

    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.is_offset_configured", lambda _override: False
    )
    window = teardown_threads(config=Config(drive_setup_prompted=False))
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.No
    )
    launched: list[bool] = []
    monkeypatch.setattr(window, "_on_drive_setup", lambda: launched.append(True))

    window._maybe_offer_drive_setup()

    assert launched == []
    assert window._config.drive_setup_prompted is True  # still recorded


def test_maybe_offer_skips_when_configured(teardown_threads, monkeypatch) -> None:

    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.is_offset_configured", lambda _override: True
    )
    window = teardown_threads(config=Config(drive_setup_prompted=False))
    launched: list[bool] = []
    monkeypatch.setattr(window, "_on_drive_setup", lambda: launched.append(True))

    window._maybe_offer_drive_setup()

    assert launched == []
    assert window._config.drive_setup_prompted is False  # never even offered


# --- First-run host-setup offer ------------------------------------------


def test_host_stack_ready_delegates_to_cyanrip_on_host(
    teardown_threads, monkeypatch
) -> None:
    """Regression (#36): _host_stack_ready must delegate to the dependency
    subsystem's cyanrip_on_host (Critical Rule #6) — which counts a PATH-native
    cyanrip, not just the exported wrapper — so a user who installed cyanrip
    natively isn't wrongly nagged to run host setup."""
    window = teardown_threads()
    monkeypatch.setattr("platterpus.deps.host_setup.cyanrip_on_host", lambda: False)
    assert window._host_stack_ready() is False
    monkeypatch.setattr("platterpus.deps.host_setup.cyanrip_on_host", lambda: True)
    assert window._host_stack_ready() is True


def test_first_run_offers_host_setup_when_not_ready(
    teardown_threads, monkeypatch
) -> None:
    window = teardown_threads()
    monkeypatch.setattr(window, "_host_stack_ready", lambda: False)
    calls: list[str] = []
    monkeypatch.setattr(window, "_maybe_offer_host_setup", lambda: calls.append("host"))
    monkeypatch.setattr(
        window, "_maybe_offer_drive_setup", lambda: calls.append("drive")
    )
    window._maybe_offer_first_run_setup()
    assert calls == ["host"]  # host stack first; drive offer not reached


def test_first_run_offers_drive_setup_when_host_ready(
    teardown_threads, monkeypatch
) -> None:
    window = teardown_threads()
    monkeypatch.setattr(window, "_host_stack_ready", lambda: True)
    calls: list[str] = []
    monkeypatch.setattr(window, "_maybe_offer_host_setup", lambda: calls.append("host"))
    monkeypatch.setattr(
        window, "_maybe_offer_drive_setup", lambda: calls.append("drive")
    )
    window._maybe_offer_first_run_setup()
    assert calls == ["drive"]


def test_maybe_offer_host_setup_records_and_opens_on_yes(
    teardown_threads, monkeypatch
) -> None:
    saved: list[Config] = []
    window = teardown_threads(
        config=Config(host_setup_prompted=False), save_cfg=saved.append
    )
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
    )
    opened: list[bool] = []
    monkeypatch.setattr(window, "open_host_setup_dialog", lambda: opened.append(True))

    window._maybe_offer_host_setup()

    assert window._config.host_setup_prompted is True
    assert saved and saved[-1].host_setup_prompted is True
    assert opened == [True]


def test_the_first_run_setup_question_offers_the_getting_started_guide(
    teardown_threads, monkeypatch
) -> None:
    """KDD-42 W6: the first run offers the guide. It is a sentence in the first-run
    question, not another modal on top of the three that launch already makes."""
    window = teardown_threads(config=Config(host_setup_prompted=False))
    asked: list[str] = []

    def question(_parent: object, _title: str, text: str, *_a: object) -> object:
        asked.append(text)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(message_boxes, "question", question)
    window._maybe_offer_host_setup()
    assert asked and "Help → Getting started…" in asked[0]


def test_maybe_offer_host_setup_skips_when_already_prompted(
    teardown_threads, monkeypatch
) -> None:
    window = teardown_threads(config=Config(host_setup_prompted=True))
    opened: list[bool] = []
    monkeypatch.setattr(window, "open_host_setup_dialog", lambda: opened.append(True))
    window._maybe_offer_host_setup()
    assert opened == []


def test_start_rip_worker_snapshots_track_table_metadata(
    teardown_threads, monkeypatch
) -> None:
    """The rip params must carry the track table's album/track tags so a
    metadata-fed backend (cyanrip -a/-t) tags exactly what the user sees."""
    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads()
    detail = _detail()
    window._track_table.set_release(detail)
    # genre + per-track ISRC are MB-only silent passthroughs read from the
    # stored release (normally set by _on_mb_release_detail); set it directly.
    window._current_release_detail = detail
    seen: list[RipParameters] = []

    class _NoopWorker:
        def __init__(self, backend, params, **_kwargs):
            seen.append(params)

        def moveToThread(self, thread):
            pass

        def start_rip(self):
            pass

        # Signal stand-ins that accept connect() without doing anything.
        class _Sig:
            def connect(self, *_a, **_k):
                pass

        log_line = progress = status = current_track = track_completed = error = (
            time_left
        ) = finished = _Sig()
        # Stop this track's two (TASKS R49), as the real worker declares them.
        stop_track_ready = track_stopped_on_request = _Sig()

    monkeypatch.setattr("platterpus.ui.main_window_rip.RipWorker", _NoopWorker)
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.QThread", lambda parent=None: _FakeThread()
    )

    window._start_rip_worker(
        RipParameters(
            drive="/dev/sr0",
            release_id="some-mbid",
            output_dir=Path("/tmp/out"),
            track_template="t",
        )
    )

    meta = seen[0].metadata
    assert meta is not None
    assert meta.album_artist == "Artist"
    assert meta.album_title == "Album"
    assert meta.year == "2024"
    # Editable fields (title/artist) come from the table; genre + ISRC are the
    # silent MB passthroughs pulled from the stored release detail.
    assert meta.genre == "Rock"
    assert [(t.number, t.title, t.artist, t.isrc) for t in meta.tracks] == [
        (1, "One", "", "AAAAA0000001"),
        (2, "Two", "", ""),
    ]


def test_starting_a_rip_blanks_the_disc_panels_accuraterip_row(
    teardown_threads, monkeypatch
) -> None:
    """Review B1 of the 2026-11-03 Full run: the row kept the last rip's result
    for the whole of the next rip. It is blanked when a rip's worker starts, and
    the finish handler fills it again."""
    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads()
    window._disc_info_panel._accuraterip_value.setText("13 of 14 tracks matched")

    class _NoopWorker:
        def __init__(self, backend, params, **_kwargs):
            pass

        def moveToThread(self, thread):
            pass

        def start_rip(self):
            pass

        class _Sig:
            def connect(self, *_a, **_k):
                pass

        log_line = progress = status = current_track = track_completed = error = (
            time_left
        ) = finished = _Sig()
        # Stop this track's two (TASKS R49), as the real worker declares them.
        stop_track_ready = track_stopped_on_request = _Sig()

    monkeypatch.setattr("platterpus.ui.main_window_rip.RipWorker", _NoopWorker)
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.QThread", lambda parent=None: _FakeThread()
    )
    window._start_rip_worker(
        RipParameters(
            drive="/dev/sr0",
            release_id="some-mbid",
            output_dir=Path("/tmp/out"),
            track_template="t",
        )
    )
    assert window._disc_info_panel._accuraterip_value.text() == "—"


def test_the_tags_a_rip_was_handed_are_kept_on_its_record(
    teardown_threads, monkeypatch
) -> None:
    """Run A on 0.7.112: section F graded the files against the track table, and
    a drive flicker had cleared it. The tags the rip was handed are frozen onto
    the album's record when its worker starts, and survive the window clearing."""
    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads()
    window._track_table.set_release(_detail())
    window._current_release_detail = _detail()
    seen: list[RipParameters] = []

    class _NoopWorker:
        def __init__(self, backend, params, **_kwargs):
            seen.append(params)

        def moveToThread(self, thread):
            pass

        def start_rip(self):
            pass

        class _Sig:
            def connect(self, *_a, **_k):
                pass

        log_line = progress = status = current_track = track_completed = error = (
            time_left
        ) = finished = _Sig()
        # Stop this track's two (TASKS R49), as the real worker declares them.
        stop_track_ready = track_stopped_on_request = _Sig()

    monkeypatch.setattr("platterpus.ui.main_window_rip.RipWorker", _NoopWorker)
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.QThread", lambda parent=None: _FakeThread()
    )
    window._rip_generation += 1
    record = window._open_post_rip_record()
    window._start_rip_worker(
        RipParameters(
            drive="/dev/sr0",
            release_id="some-mbid",
            output_dir=Path("/tmp/out"),
            track_template="t",
        )
    )
    window._set_rip_lock(False)
    window._track_table.clear()

    assert record.metadata is not None and record.metadata == seen[0].metadata
    assert record.metadata.album_title == "Album"
    assert [t.title for t in record.metadata.tracks] == ["One", "Two"]


class _FakeThread:
    """Minimal QThread stand-in: collects connects, never starts."""

    class _Sig:
        def connect(self, *_a, **_k):
            pass

    started = finished = _Sig()

    def start(self):
        pass

    def quit(self):
        pass

    def deleteLater(self):
        pass


# --- Update check (KDD-17b) -------------------------------------------------


def test_the_update_checks_are_reachable_from_the_menu(teardown_threads) -> None:
    """Both update checks, and the dependency check, each from its menu home.

    Through Setup & Updates from 2026-09-21 until TASKS R348 retired it (the
    owner's layout of 2026-12-12): Help → Check for updates… answers for
    Platterpus and cyanrip, Settings → Change cyanrip build… lists the builds,
    and Tools → Check dependencies runs the check. The requirement is that a
    user can reach each, so the test follows each item to the slot it runs.
    """
    from PySide6.QtWidgets import QMenu

    window = teardown_threads()
    by_text = {
        action.text().replace("&", ""): (menu.title().replace("&", ""), action)
        for menu in window.menuBar().findChildren(QMenu)
        for action in menu.actions()
    }
    for label, menu in (
        ("Check for updates…", "Help"),
        ("Change cyanrip build…", "Settings"),
        ("Check dependencies", "Tools"),
    ):
        assert label in by_text, sorted(by_text)
        assert by_text[label][0] == menu, (label, by_text[label][0])
        assert by_text[label][1].receivers("2triggered(bool)") >= 1, label


def _ripper_current() -> object:
    """A cyanrip answer with nothing to install: "your build is current"."""
    from platterpus.deps.ripper_offer import OFFER_UP_TO_DATE, RipperOffer

    return RipperOffer(
        verdict=OFFER_UP_TO_DATE,
        channel="stable",
        release=None,
        detail="Your cyanrip build is the newest stable build.",
    )


def _check_both(
    window: Any, monkeypatch: pytest.MonkeyPatch, info: object, offer: object = None
) -> list[Any]:
    """Feed Check for updates both answers and return the replies it showed.

    TASKS R262: one reply for Platterpus and cyanrip together, shown once both
    checks have landed. The cyanrip answer lands first here, as "current" unless
    ``offer`` is given.
    """
    from platterpus.update_reply import PendingChecks

    shown: list[Any] = []
    monkeypatch.setattr(window, "_show_updates_reply", shown.append)
    window._updates_check = PendingChecks(
        ripper=offer if offer is not None else _ripper_current(), ripper_landed=True
    )
    window._on_update_result(info)
    return shown


def _reply_box() -> QMessageBox:
    """The open Check for updates reply."""
    from PySide6.QtWidgets import QApplication

    boxes = [
        widget
        for widget in QApplication.topLevelWidgets()
        if isinstance(widget, QMessageBox)
        and widget.isVisible()
        and widget.windowTitle() == "Check for updates"
    ]
    assert boxes, "no Check for updates reply is open"
    return boxes[-1]


def _click_reply_action(window: Any, reply: Any, name: str) -> None:
    """Show ``reply`` in the real box and click the button whose text has ``name``."""
    window._show_updates_reply(reply)
    box = _reply_box()
    button = next(b for b in box.buttons() if name in b.text().replace("&", ""))
    button.click()


def test_check_for_updates_starts_both_checks_and_waits_for_both(
    teardown_threads, monkeypatch
) -> None:
    """TASKS R262 (the owner, 2026-12-04): one Check for updates answers for
    Platterpus and cyanrip together, so it starts both checks, and shows one
    reply only once both have answered, whichever lands first."""
    from platterpus import __version__
    from platterpus.update_check import ReleaseInfo

    window = teardown_threads()
    started: list[str] = []
    monkeypatch.setattr(
        "platterpus.workers.start_worker_thread",
        lambda worker, thread, run: started.append(type(worker).__name__),
    )
    monkeypatch.setattr(
        type(window),
        "_on_check_ripper_updates",
        lambda self, *, automatic=False: started.append("ripper"),
    )
    shown: list[Any] = []
    monkeypatch.setattr(window, "_show_updates_reply", shown.append)
    window._on_check_updates()
    assert started == ["UpdateCheckWorker", "ripper"]
    window._on_check_updates()  # a second click while it runs starts nothing
    assert started == ["UpdateCheckWorker", "ripper"]

    window._on_update_result(ReleaseInfo(version=__version__, url="x"))
    assert shown == [], "the reply came before the cyanrip answer"
    window._ripper_check_is_automatic = False
    window._on_ripper_update_result(_ripper_current())
    assert len(shown) == 1
    text = shown[0].text
    assert "Platterpus\n✓ You're up to date" in text
    assert "cyanrip\n✓ Your cyanrip build is the newest stable build." in text
    assert window._updates_check is None


def test_update_result_none_reports_check_failure(
    teardown_threads, monkeypatch
) -> None:
    window = teardown_threads()
    shown = _check_both(window, monkeypatch, None)
    assert shown and "Couldn't check" in shown[0].text
    assert shown[0].app_version == ""


def test_update_result_up_to_date(teardown_threads, monkeypatch) -> None:
    from platterpus import __version__
    from platterpus.update_check import ReleaseInfo

    window = teardown_threads()
    shown = _check_both(window, monkeypatch, ReleaseInfo(version=__version__, url="x"))
    assert shown and "up to date" in shown[0].text
    assert shown[0].app_version == "" and shown[0].ripper_commit == ""


def test_update_result_newer_without_appimage_opens_release_page(
    teardown_threads, monkeypatch
) -> None:
    """Source/pipx installs can't be file-swapped → offer the download page."""
    from PySide6.QtGui import QDesktopServices

    import platterpus.appimage_integration as ai
    from platterpus.update_check import ReleaseInfo

    window = teardown_threads()
    monkeypatch.setattr(ai, "appimage_path", lambda: None)
    shown = _check_both(
        window, monkeypatch, ReleaseInfo(version="99.0.0", url="https://example.com/r")
    )
    monkeypatch.undo()
    opened: list[str] = []
    monkeypatch.setattr(
        QDesktopServices,
        "openUrl",
        staticmethod(lambda url: opened.append(url.toString()) or True),
    )
    _click_reply_action(window, shown[0], "Open the download page")
    assert opened == ["https://example.com/r"]


def test_update_result_newer_as_appimage_starts_builtin_install(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Running as an AppImage → the built-in download/verify/install flow
    (KDD-17b amendment: no external tool, no manual download)."""
    import platterpus.appimage_integration as ai
    from platterpus.update_check import ReleaseInfo

    window = teardown_threads()
    monkeypatch.setattr(
        ai, "appimage_path", lambda: tmp_path / "platterpus-x86_64.AppImage"
    )
    shown = _check_both(
        window, monkeypatch, ReleaseInfo(version="99.0.0", url="https://x")
    )
    monkeypatch.undo()
    started: list[str] = []
    monkeypatch.setattr(window, "_begin_update_install", started.append)
    _click_reply_action(window, shown[0], "Update Platterpus")
    assert started == ["99.0.0"]


def test_the_reply_installs_the_cyanrip_build_it_offers(
    teardown_threads, monkeypatch
) -> None:
    """The cyanrip half of the one reply has its own install action, handed the
    check's own offer (TASKS R262)."""
    from platterpus import __version__
    from platterpus.deps.ripper_offer import OFFER_AVAILABLE, RipperOffer
    from platterpus.update_check import ReleaseInfo

    window = teardown_threads()
    offer = RipperOffer(
        verdict=OFFER_AVAILABLE,
        channel="stable",
        release=None,
        detail="the record's paragraph",
        install_commit="abcdef1",
        auto_installable=True,
    )
    shown = _check_both(
        window, monkeypatch, ReleaseInfo(version=__version__, url="x"), offer
    )
    reply = shown[0]
    assert reply.ripper_commit == "abcdef1"
    assert reply.details == "the record's paragraph"
    assert "A newer, tested ripper build is available" in reply.text
    monkeypatch.undo()
    installs: list[tuple[object, str]] = []
    monkeypatch.setattr(
        window, "_begin_ripper_install", lambda o, c: installs.append((o, c))
    )
    _click_reply_action(window, reply, "Install the cyanrip build")
    assert installs == [(offer, "abcdef1")]


def test_prerelease_offer_warns_and_does_not_default_to_yes(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """A beta offer must SAY it is a beta, and must not be the default button.

    The default-button half matters as much as the text: the one keypress a user
    makes without reading must not install a tester build.
    """
    import platterpus.appimage_integration as ai
    from platterpus.update_check import CHANNEL_BETA, ReleaseInfo

    window = teardown_threads()
    window._config.update_channel = CHANNEL_BETA
    monkeypatch.setattr(
        ai, "appimage_path", lambda: tmp_path / "platterpus-x86_64.AppImage"
    )
    shown = _check_both(
        window,
        monkeypatch,
        ReleaseInfo(version="99.0.0b1", url="https://x", is_prerelease=True),
    )
    assert shown, "no offer was shown"
    assert "PRE-RELEASE" in shown[0].text, shown[0].text
    monkeypatch.undo()
    window._show_updates_reply(shown[0])
    box = _reply_box()
    default = box.defaultButton()
    assert default is not None and "Update" not in default.text(), (
        "a pre-release must not be the default button"
    )
    box.close()


def test_stable_offer_carries_no_beta_warning(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """The converse — so the warning cannot be satisfied by always appearing."""
    import platterpus.appimage_integration as ai
    from platterpus.update_check import ReleaseInfo

    window = teardown_threads()
    monkeypatch.setattr(
        ai, "appimage_path", lambda: tmp_path / "platterpus-x86_64.AppImage"
    )
    shown = _check_both(
        window, monkeypatch, ReleaseInfo(version="99.0.0", url="https://x")
    )
    assert shown
    assert "PRE-RELEASE" not in shown[0].text
    assert shown[0].app_version == "99.0.0" and not shown[0].app_is_prerelease


def test_up_to_date_message_names_the_channel(teardown_threads, monkeypatch) -> None:
    """On stable, "newest release" alone is the accurate-but-misleading kind of
    true: a newer beta may exist and simply not be offered."""
    from platterpus import __version__
    from platterpus.update_check import CHANNEL_BETA, ReleaseInfo

    window = teardown_threads()
    seen = _check_both(window, monkeypatch, ReleaseInfo(version=__version__, url="x"))
    assert seen and "stable channel" in seen[0].text

    window._config.update_channel = CHANNEL_BETA
    seen += _check_both(window, monkeypatch, ReleaseInfo(version=__version__, url="x"))
    assert "BETA channel" in seen[1].text


def test_the_download_window_names_what_it_updates_and_its_bar_shows_text(
    teardown_threads, monkeypatch
) -> None:
    """TASKS R262: the window was titled "Updating" and its bar rendered empty.
    It names what it updates, and the bar shows its percentage, then the time
    left once the download's pace can be read."""
    from PySide6.QtCore import QObject, Signal

    from platterpus.ui.main_window_update import download_bar_text

    class _NoDownload(QObject):
        progress = Signal(float)
        status = Signal(str)
        finished = Signal(bool, str)

        def __init__(self, _version: str) -> None:
            super().__init__()

        def run(self) -> None:  # pragma: no cover — never started
            pass

        def cancel(self) -> None:
            pass

    window = teardown_threads()
    monkeypatch.setattr("platterpus.workers.start_worker_thread", lambda *a, **k: None)
    monkeypatch.setattr(
        "platterpus.workers.update_worker.UpdateInstallWorker", _NoDownload
    )
    window._begin_update_install("0.9.0")
    dialog = window._install_dialog
    try:
        assert dialog.windowTitle() == "Updating Platterpus to 0.9.0"
        bar = window._install_bar
        assert bar is not None and bar.isTextVisible()
        window._install_started_at -= 30  # thirty seconds in
        window._on_install_progress(25.0)
        assert bar.format() == "25% — about 1 min 30 s left"
        assert bar.text() == "25% — about 1 min 30 s left"
    finally:
        window._install_worker = None
        window._install_thread = None
        window._install_dialog = None
        dialog.close()
        dialog.deleteLater()
    assert download_bar_text(0, 0) == "0%"
    assert download_bar_text(50, 1) == "50%"
    assert download_bar_text(90, 45) == "90% — about 5 s left"


def test_update_channel_falls_back_to_stable_on_a_bad_value(teardown_threads) -> None:
    """A hand-edited config must not be able to widen what a user is offered."""
    from platterpus.update_check import CHANNEL_STABLE

    window = teardown_threads()
    window._config.update_channel = "nightly"  # not a channel
    assert window._update_channel() == CHANNEL_STABLE


def test_update_install_success_offers_restart(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """A verified install ends with re-integration + a restart into the
    new file (launch new, close old) — the 'old version stays open and the
    menu launches the old file' report, fixed."""
    import subprocess as subprocess_mod

    import platterpus.appimage_integration as ai

    window = teardown_threads()
    new_path = tmp_path / "Applications" / "platterpus-x86_64.AppImage"
    integrated: list[Path] = []
    monkeypatch.setattr(ai, "integrate", lambda p, **k: integrated.append(p))
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
    )
    # The check on the way out runs `fuser` and `pgrep`, through this stand-in too.
    monkeypatch.setattr("platterpus.exit_audit.audit", lambda device, **_k: None)
    launched: list[list[str]] = []
    monkeypatch.setattr(
        subprocess_mod, "Popen", lambda argv, **kw: launched.append(argv)
    )
    closed: list[bool] = []
    monkeypatch.setattr(window, "close", lambda: closed.append(True))

    class _FakeDialog:
        def close(self):
            pass

    # The handler reads the dialog from self (stashed by _begin_update_install)
    # so it can be a BOUND METHOD queued to the GUI thread, not a worker-thread
    # closure (the "Not Responding" freeze fix, 2026-06-27).
    window._install_dialog = _FakeDialog()
    # The handler ends by leaving the process without interpreter teardown (the
    # v0.5.8 SIGABRT fix — a relaunch can be holding a QThread blocked in a
    # container exec). In production that is `os._exit`; under test the conftest
    # `hard_exit_calls` fixture swaps in a stand-in that raises instead, because
    # os._exit never returns and letting the test fall through would exercise a
    # path production cannot reach. Asserting on it here is also the point: the
    # relaunch MUST skip teardown, and that is a behaviour worth pinning.
    with pytest.raises(HardExitCalled) as exit_info:
        window._on_update_install_finished(True, str(new_path))
    assert exit_info.value.code == 0  # a relaunch is a success, not a failure

    assert integrated == [new_path]  # menu entry repointed at the new file
    assert launched == [[str(new_path)]]  # new version started
    assert closed == [True]  # old session closed
    assert window._install_dialog is None  # handle cleared


def test_the_restart_after_an_update_finishes_freeing_the_drive_first(
    teardown_threads, monkeypatch, tmp_path, caplog
) -> None:
    """TASKS R465, from the owner's log of 2026-12-27: the restart left 2 ms after
    `closeEvent` began to stop the `cyanrip` still reading the disc, on a helper
    thread that leaving kills, so the old copy's reader read on beside the new
    one's. The close here is the window's own; only the disc read is stood in for."""
    import subprocess as subprocess_mod
    import time as time_mod

    import platterpus.appimage_integration as ai
    from platterpus import exit_audit, exit_work

    window = teardown_threads()
    monkeypatch.setattr(ai, "integrate", lambda p, **k: None)
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
    )
    monkeypatch.setattr(subprocess_mod, "Popen", lambda argv, **kw: None)
    monkeypatch.setattr(window, "_disc_probe_in_flight_device", lambda: "/dev/sr0")
    monkeypatch.setattr(window, "exit_audit_device", lambda: "/dev/sr0")
    order: list[str] = []

    def slow_stop(device: str, _run: object) -> None:
        time_mod.sleep(0.2)
        order.append(f"freed {device}")

    monkeypatch.setattr(exit_work, "probe_reader_stop", slow_stop)
    new_copy_since: list[float | None] = []

    def audit(device: str, *, replaced_at: float | None = None) -> None:
        order.append(f"checked {device}")
        new_copy_since.append(replaced_at)

    monkeypatch.setattr(exit_audit, "audit", audit)
    before = time_mod.monotonic()
    with pytest.raises(HardExitCalled):
        window._on_update_install_finished(True, str(tmp_path / "new.AppImage"))
    assert order == ["freed /dev/sr0", "checked /dev/sr0"]
    # And the check knows when the new copy began, so it does not take that one's
    # look at the disc for a reader this copy left (TASKS R484).
    [since] = new_copy_since
    assert since is not None and before <= since <= time_mod.monotonic() - 0.2


def test_update_install_failure_changes_nothing(teardown_threads, monkeypatch) -> None:
    window = teardown_threads()
    warnings: list[str] = []
    monkeypatch.setattr(
        message_boxes,
        "warning",
        lambda parent, title, text, *a, **k: warnings.append(text),
    )

    class _FakeDialog:
        def close(self):
            pass

    window._install_dialog = _FakeDialog()
    window._on_update_install_finished(False, "checksum verification failed")

    assert warnings and "checksum verification failed" in warnings[0]
    assert "Nothing was changed" in warnings[0]


def test_update_relaunch_failure_keeps_the_window_open(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Regression (the recurring 'updated but didn't restart / closed into
    nothing' battle): if spawning the new AppImage raises, we must tell the user
    and LEAVE THIS WINDOW OPEN — never close into nothing, leaving them with no
    app at all. The install still succeeded; only the auto-relaunch failed."""
    import subprocess as subprocess_mod

    import platterpus.appimage_integration as ai

    window = teardown_threads()
    new_path = tmp_path / "Applications" / "platterpus-x86_64.AppImage"
    monkeypatch.setattr(ai, "integrate", lambda p, **k: None)
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
    )

    def boom(*a, **k):
        raise OSError("Exec format error")

    monkeypatch.setattr(subprocess_mod, "Popen", boom)
    infos: list[str] = []
    monkeypatch.setattr(
        message_boxes,
        "information",
        lambda parent, title, text, *a, **k: infos.append(text),
    )
    closed: list[bool] = []
    monkeypatch.setattr(window, "close", lambda: closed.append(True))

    class _FakeDialog:
        def close(self):
            pass

    window._install_dialog = _FakeDialog()
    window._on_update_install_finished(True, str(new_path))

    # The relaunch failed → the user is told, and the window is NOT closed
    # (so they still have a working app, on the just-installed version).
    assert infos and "couldn't relaunch" in infos[0].lower()
    assert closed == []  # never closed into nothing


def test_update_decline_restart_neither_relaunches_nor_closes(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Regression: if the user answers No to 'Restart now?', we must not spawn a
    new process and must not close — the update is installed and takes effect
    the next time they open the app themselves."""
    import subprocess as subprocess_mod

    import platterpus.appimage_integration as ai

    window = teardown_threads()
    new_path = tmp_path / "Applications" / "platterpus-x86_64.AppImage"
    monkeypatch.setattr(ai, "integrate", lambda p, **k: None)
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.No
    )
    launched: list[object] = []
    monkeypatch.setattr(subprocess_mod, "Popen", lambda *a, **k: launched.append(a))
    closed: list[bool] = []
    monkeypatch.setattr(window, "close", lambda: closed.append(True))

    class _FakeDialog:
        def close(self):
            pass

    window._install_dialog = _FakeDialog()
    window._on_update_install_finished(True, str(new_path))

    assert launched == []  # declined → no relaunch
    assert closed == []  # …and the current session stays open


def test_update_relaunch_passes_scrubbed_env_and_new_session(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Regression (the '_relaunch_env' whack-a-mole, fought 3+ times): the spawn
    MUST pass the scrubbed environment and start_new_session=True. If a refactor
    ever drops `env=_relaunch_env()`, the new AppImage inherits the old mount's
    LD_LIBRARY_PATH/QT_PLUGIN_PATH/… and aborts on startup — the silent 'closed
    but didn't reopen'. Lock the *call*, not just _relaunch_env in isolation."""
    import subprocess as subprocess_mod

    import platterpus.appimage_integration as ai

    # An AppImage-mount var that _relaunch_env must scrub out of the child env.
    monkeypatch.setenv("APPDIR", "/tmp/.mount_old")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/.mount_old/usr/lib")

    window = teardown_threads()
    new_path = tmp_path / "Applications" / "platterpus-x86_64.AppImage"
    monkeypatch.setattr(ai, "integrate", lambda p, **k: None)
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
    )
    monkeypatch.setattr(window, "close", lambda: None)
    calls: list[dict] = []

    def record(argv, **kw):
        calls.append({"argv": argv, "kw": kw})

    # The check on the way out runs `fuser` and `pgrep`, through this stand-in too.
    monkeypatch.setattr("platterpus.exit_audit.audit", lambda device, **_k: None)
    monkeypatch.setattr(subprocess_mod, "Popen", record)

    class _FakeDialog:
        def close(self):
            pass

    window._install_dialog = _FakeDialog()
    # Ends by leaving the process without teardown — see the sibling relaunch test.
    # This test never ran before the `hard_exit_calls` fixture existed: the earlier
    # relaunch test called the real `os._exit(0)` first and took the whole session
    # with it, so everything after it was silently skipped while CI reported green.
    with pytest.raises(HardExitCalled):
        window._on_update_install_finished(True, str(new_path))

    assert len(calls) == 1
    kw = calls[0]["kw"]
    assert kw.get("start_new_session") is True  # detach from the dying process
    env = kw.get("env")
    assert env is not None, "the child MUST get an explicit (scrubbed) env"
    # The old-mount vars are gone — else the new instance loads the dead mount.
    assert "APPDIR" not in env
    assert "LD_LIBRARY_PATH" not in env


def test_update_restart_prompt_warns_about_cold_extract_delay(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Regression (the 'updated but did not restart' report, 2026-07-02): the app
    DID relaunch, but the new AppImage cold-extracts for 20–30s before its window
    appears, so it read as 'nothing happened' and the user reopened it by hand.
    We can't shrink the extract, but we CAN set the expectation — the restart
    prompt must tell the user the window can take a moment. Lock that text so a
    future edit can't silently drop the heads-up and reopen this battle."""
    import subprocess as subprocess_mod

    import platterpus.appimage_integration as ai

    window = teardown_threads()
    new_path = tmp_path / "Applications" / "platterpus-x86_64.AppImage"
    monkeypatch.setattr(ai, "integrate", lambda p, **k: None)
    prompts: list[str] = []

    def capture_question(parent, title, text, *a, **k):
        prompts.append(text)
        return QMessageBox.StandardButton.No  # decline → no spawn/close needed

    monkeypatch.setattr(message_boxes, "question", capture_question)
    monkeypatch.setattr(subprocess_mod, "Popen", lambda *a, **k: None)
    monkeypatch.setattr(window, "close", lambda: None)

    class _FakeDialog:
        def close(self):
            pass

    window._install_dialog = _FakeDialog()
    window._on_update_install_finished(True, str(new_path))

    assert prompts, "the restart confirmation must be shown"
    text = prompts[0].lower()
    # It sets the wait expectation (the fix) — some phrasing of "takes a moment"
    # and a concrete duration, so the user waits instead of thinking it failed.
    assert "20" in text or "30" in text or "second" in text
    assert "unpack" in text or "moment" in text or "reappear" in text


def test_install_progress_and_status_handlers_drive_the_dialog(
    teardown_threads,
) -> None:
    """The progress/status handlers are BOUND METHODS (so Qt queues them to the
    GUI thread instead of running them on the worker thread and touching widgets
    there — the freeze). They operate on self._install_dialog: determinate %
    while downloading, a busy bar (range 0,0) once past it."""

    class _FakeDialog:
        def __init__(self) -> None:
            self.range: tuple[int, int] | None = None
            self.value: int | None = None
            self.label: str = ""
            self.cancel_retired = False

        def setRange(self, lo: int, hi: int) -> None:
            self.range = (lo, hi)

        def setValue(self, v: int) -> None:
            self.value = v

        def setLabelText(self, t: str) -> None:
            self.label = t

        def setCancelButton(self, _b: object) -> None:
            self.cancel_retired = True

    window = teardown_threads()
    dialog = _FakeDialog()
    window._install_dialog = dialog
    window._install_post_download = False

    # Download phase: determinate percentage.
    window._on_install_status("Downloading Platterpus 0.3.3…")
    window._on_install_progress(42.0)
    assert dialog.range == (0, 100)
    assert dialog.value == 42
    assert dialog.cancel_retired is False

    # Past the download: cancel retired, busy bar, and late progress ignored.
    window._on_install_status("Verifying the download…")
    assert dialog.cancel_retired is True
    assert dialog.range == (0, 0)  # busy indicator, not a static 100%
    assert window._install_post_download is True
    dialog.value = None
    window._on_install_progress(100.0)  # a late download tick
    assert dialog.value is None  # ignored — stays a busy bar


def test_update_progress_phase_predicate() -> None:
    """Download phases drive a determinate %-bar; verify/install switch it to a
    busy bar so it never sits frozen-looking at 100% ("hanging on 100%" —
    real-user report 2026-06-27). These strings mirror the labels
    update_install.download_and_install emits via its status() callback."""
    from platterpus.ui.main_window_update import _is_download_phase

    # Still downloading → determinate percentage bar.
    assert _is_download_phase("Checking for the update…") is True
    assert _is_download_phase("Downloading Platterpus 0.3.3…") is True
    # Past the download → busy "working" bar (no meaningful percent).
    assert _is_download_phase("Verifying the download…") is False
    assert _is_download_phase("Installing — almost done, please don't close…") is False


# --- In-app Uninstaller wiring ---------------------------------------------


def test_tools_menu_has_uninstall_action(teardown_threads) -> None:
    window = teardown_threads()
    menubar = window.menuBar()
    actions: list[str] = []
    for menu in menubar.findChildren(type(menubar.addMenu("tmp"))):
        actions += [a.text() for a in menu.actions()]
    # `&` removed: where the Alt-key letter sits is not what this test is about
    # (it moved on 2026-09-24 when two Tools items shared Alt+U).
    assert any("Uninstall Platterpus" in t.replace("&", "") for t in actions)


def test_run_tests_is_a_tools_item_and_is_locked_during_a_rip(teardown_threads) -> None:
    """Tools → Run tests… since TASKS R348 (Tools → Advanced ▸ from D4 A of
    2026-09-25 until then; the submenu held only this item by 0.7.136).

    Read off the BUILT menu, not the source: `menuBar().findChildren(QMenu)`
    recurses, so the other menu tests would go on finding the item wherever it
    sat. This one says where, and that Tools has no submenu left.
    """
    from PySide6.QtWidgets import QMenu

    window = teardown_threads()
    tools = next(
        m for m in window.menuBar().findChildren(QMenu) if m.title() == "&Tools"
    )
    direct = [a.text().replace("&", "") for a in tools.actions()]
    assert [a for a in tools.actions() if a.menu() is not None] == [], direct
    # It is the ONLY door to a test since TASKS R262 (the owner, 2026-12-04).
    assert "Run tests…" in direct and "Run test script…" not in direct, direct
    # Uninstall stays where a user can see it.
    assert "Uninstall Platterpus…" in direct

    # It rips discs itself, so starting one on top of a live rip is refused.
    acceptance = next(a for a in tools.actions() if a.text() == "&Run tests…")
    assert acceptance.isEnabled()
    window._set_rip_lock(True)
    try:
        assert not acceptance.isEnabled(), acceptance.text()
    finally:
        window._set_rip_lock(False)
    assert acceptance.isEnabled()


def test_uninstall_finished_offers_quit_on_success(
    teardown_threads, monkeypatch
) -> None:
    window = teardown_threads()
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
    )
    closed: list[bool] = []
    monkeypatch.setattr(window, "close", lambda: closed.append(True))

    window._on_uninstall_finished(True)
    assert closed == [True]

    # An incomplete uninstall must NOT prompt or close.
    monkeypatch.setattr(
        message_boxes,
        "question",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("prompted")),
    )
    window._on_uninstall_finished(False)
    assert closed == [True]


# --- The host-setup wizard installs cyanrip (KDD-18) ----------------------


def test_build_host_setup_installs_cyanrip(teardown_threads) -> None:
    """The wizard installs cyanrip — the sole backend — into the container."""
    window = teardown_threads()
    setup = window._build_host_setup()
    assert "cyanrip" in setup.STEP_IDS


# --- First-run AppImage integration offer --------------------------------


def test_no_integration_offer_when_not_appimage(teardown_threads, monkeypatch) -> None:
    import platterpus.appimage_integration as ai

    monkeypatch.setattr(ai, "appimage_path", lambda: None)
    window = teardown_threads()
    integrated: list[bool] = []
    monkeypatch.setattr(ai, "integrate", lambda *a, **k: integrated.append(True))
    window._maybe_offer_appimage_integration()  # must be a no-op
    assert integrated == []


def test_integration_offer_runs_on_yes(teardown_threads, monkeypatch, tmp_path) -> None:
    import platterpus.appimage_integration as ai

    appimage = tmp_path / "platterpus-x86_64.AppImage"
    appimage.write_bytes(b"x")
    monkeypatch.setattr(ai, "appimage_path", lambda: appimage)
    monkeypatch.setattr(ai, "is_integrated", lambda *_a, **_k: False)
    saved: list[Config] = []
    window = teardown_threads(
        config=Config(appimage_integration_prompted=False), save_cfg=saved.append
    )
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
    )
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)
    integrated: list[Path] = []
    # Stub the relocation (identity) — its real behaviour is covered by
    # test_integration_offer_relocates_then_integrates and the
    # appimage_integration unit tests; here we only care about the wiring.
    monkeypatch.setattr(ai, "relocate_to_applications", lambda p: p)
    monkeypatch.setattr(ai, "integrate", lambda p: integrated.append(p))

    window._maybe_offer_appimage_integration()

    assert window._config.appimage_integration_prompted is True
    assert saved and saved[-1].appimage_integration_prompted is True
    assert integrated == [appimage]


def test_integration_offer_skips_only_the_declined_file(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Declining silences the offer for a given file AT A GIVEN VERSION.

    **This docstring used to say "a different file (a freshly downloaded
    update)", and that parenthetical was the bug.** An update does not arrive
    as a different file: ``update_install.install_update`` writes
    ``dest_dir / CANONICAL_APPIMAGE_NAME`` and calls ``part.replace(target)``,
    so it lands on the byte-identical path every time. The test was correct
    about what it asserts — a different PATH re-offers — and wrong about what
    it claimed that covered, which let the update case go untested while
    reading as tested.

    The missing half is the test directly below.
    """
    import platterpus.appimage_integration as ai
    from platterpus import __version__

    declined = tmp_path / "platterpus-x86_64.AppImage"
    declined.write_bytes(b"x")
    monkeypatch.setattr(ai, "appimage_path", lambda: declined)
    monkeypatch.setattr(ai, "is_integrated", lambda p: False)
    window = teardown_threads(
        # BOTH halves, because both are what silences it now. Setting only the
        # path here is what the pre-fix test did, and under the pair rule that
        # case correctly re-offers — which is the test two functions below.
        config=Config(
            integration_declined_path=str(declined),
            integration_declined_version=__version__,
        ),
        save_cfg=lambda c: None,
    )
    asked: list[bool] = []
    monkeypatch.setattr(
        message_boxes,
        "question",
        lambda *a, **k: (asked.append(True), QMessageBox.StandardButton.No)[1],
    )
    window._maybe_offer_appimage_integration()
    assert asked == []  # same file declined before → no nag


def test_integration_reoffers_after_an_IN_PLACE_update_at_the_same_path(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """REGRESSION (real-user report 2026-09-18): one "No" silenced it forever.

    **The same reporter, the same symptom, and the same shape as 2026-06-10 —
    one iteration later, inside the fix for it.** June retired a boolean because
    it "suppressed the offer FOREVER"; the replacement keyed on the AppImage
    path, on the stated reasoning that *"a new download/version offers again"*.
    That holds only if an update changes the path. Ours does not — every update
    replaces the canonical name in ``~/Applications`` — so the comparison matched
    on every launch and the offer never returned. Settings deliberately preserves
    the field, so there was no route back through the UI either.

    **The key changed and the lifetime did not.** Scoping the decision to
    ``(path, version)`` makes a decline last exactly one release.
    """
    import platterpus.appimage_integration as ai
    from platterpus import __version__

    # The SAME path the user declined at — which is what an in-place update
    # produces, and the whole point of the case.
    same_path = tmp_path / "platterpus-x86_64.AppImage"
    same_path.write_bytes(b"x")
    monkeypatch.setattr(ai, "appimage_path", lambda: same_path)
    monkeypatch.setattr(ai, "is_integrated", lambda p: False)
    window = teardown_threads(
        config=Config(
            integration_declined_path=str(same_path),
            integration_declined_version="0.0.1-an-older-release",
        ),
        save_cfg=lambda c: None,
    )
    asked: list[bool] = []
    monkeypatch.setattr(
        message_boxes,
        "question",
        lambda *a, **k: (asked.append(True), QMessageBox.StandardButton.No)[1],
    )

    window._maybe_offer_appimage_integration()

    assert asked == [True], (
        "the offer did not come back after an in-place update: the user declined "
        f"at an older version and is now running {__version__} from the same path, "
        "which is exactly the case that shipped broken twice"
    )


def test_a_config_declined_before_the_version_key_existed_is_released(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Anyone silenced by the 2026-09-18 defect un-sticks themselves by upgrading.

    Their config carries a declined path and **no** version, because the field did
    not exist when it was written. An empty version cannot equal any real one, so
    the pair cannot match and the offer returns on the next launch — with nothing
    to edit by hand. Pinned because "old configs migrate correctly" is the kind of
    claim that is made in a comment and never executed.
    """
    import platterpus.appimage_integration as ai

    path = tmp_path / "platterpus-x86_64.AppImage"
    path.write_bytes(b"x")
    monkeypatch.setattr(ai, "appimage_path", lambda: path)
    monkeypatch.setattr(ai, "is_integrated", lambda p: False)
    window = teardown_threads(
        # Exactly what a pre-fix config deserialises to: path set, version absent.
        config=Config(integration_declined_path=str(path)),
        save_cfg=lambda c: None,
    )
    asked: list[bool] = []
    monkeypatch.setattr(
        message_boxes,
        "question",
        lambda *a, **k: (asked.append(True), QMessageBox.StandardButton.No)[1],
    )

    window._maybe_offer_appimage_integration()

    assert asked == [True], "an old declined-path config must not stay silenced"


def test_integration_reoffers_for_a_new_file_despite_legacy_flag(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """REGRESSION (real-user report 2026-06-10): the legacy 'prompted once'
    boolean suppressed the offer forever, so a downloaded UPDATE never got
    its menu entry remade. A not-yet-integrated file must be offered even
    when the legacy flag is set."""
    import platterpus.appimage_integration as ai

    new_version = tmp_path / "platterpus-x86_64.AppImage"
    new_version.write_bytes(b"x")
    monkeypatch.setattr(ai, "appimage_path", lambda: new_version)
    monkeypatch.setattr(ai, "is_integrated", lambda p: False)
    monkeypatch.setattr(ai, "relocate_to_applications", lambda p: p)
    integrated: list[Path] = []
    monkeypatch.setattr(ai, "integrate", lambda p, **k: integrated.append(p))
    window = teardown_threads(
        config=Config(appimage_integration_prompted=True),  # legacy flag set
        save_cfg=lambda c: None,
    )
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
    )
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)

    window._maybe_offer_appimage_integration()

    assert integrated == [new_version]


def test_integration_decline_is_remembered_per_file(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    import platterpus.appimage_integration as ai

    appimage = tmp_path / "platterpus-x86_64.AppImage"
    appimage.write_bytes(b"x")
    monkeypatch.setattr(ai, "appimage_path", lambda: appimage)
    monkeypatch.setattr(ai, "is_integrated", lambda p: False)
    saved: list[Config] = []
    window = teardown_threads(config=Config(), save_cfg=saved.append)
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.No
    )

    window._maybe_offer_appimage_integration()

    assert saved and saved[-1].integration_declined_path == str(appimage)


def test_add_app_shortcut_integrates_when_appimage(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    import platterpus.appimage_integration as ai

    appimage = tmp_path / "platterpus-x86_64.AppImage"
    appimage.write_bytes(b"x")
    monkeypatch.setattr(ai, "appimage_path", lambda: appimage)
    integrated: list[Path] = []
    monkeypatch.setattr(ai, "relocate_to_applications", lambda p: p)
    monkeypatch.setattr(ai, "integrate", lambda p: integrated.append(p))
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)
    asked: list[str] = []
    monkeypatch.setattr(
        message_boxes,
        "question",
        lambda _p, title, *_a, **_k: (
            asked.append(title),
            QMessageBox.StandardButton.Yes,
        )[1],
    )
    window = teardown_threads()

    window._on_add_app_shortcut()

    assert integrated == [appimage]
    from platterpus.ui.main_window_provision import SHORTCUT_ASK_TITLE

    assert asked == [SHORTCUT_ASK_TITLE], "it must ask the first-run offer's question"


def test_add_app_shortcut_asks_first_and_does_nothing_on_no(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """REGRESSION (screen audit, 2026-12-04, TASKS R264): the button acted at once.

    It moved the AppImage and wrote the menu entry the moment it was pressed, so
    it was held to the 44 px commit size, the one double-height button in Setup &
    Updates. It now asks first; a No changes nothing and is not remembered as a
    decline of the first-run offer, because the person asked for this.
    """
    import platterpus.appimage_integration as ai

    appimage = tmp_path / "platterpus-x86_64.AppImage"
    appimage.write_bytes(b"x")
    monkeypatch.setattr(ai, "appimage_path", lambda: appimage)
    touched: list[str] = []
    monkeypatch.setattr(
        ai, "relocate_to_applications", lambda p: touched.append("move")
    )
    monkeypatch.setattr(ai, "integrate", lambda p: touched.append("integrate"))
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.No
    )
    saved: list[Config] = []
    window = teardown_threads(config=Config(), save_cfg=saved.append)

    window._on_add_app_shortcut()

    assert touched == []
    assert window._config.integration_declined_path == ""


def test_add_app_shortcut_noop_when_not_appimage(teardown_threads, monkeypatch) -> None:
    import platterpus.appimage_integration as ai

    monkeypatch.setattr(ai, "appimage_path", lambda: None)
    integrated: list[bool] = []
    monkeypatch.setattr(ai, "integrate", lambda *a, **k: integrated.append(True))
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)
    window = teardown_threads()

    window._on_add_app_shortcut()  # explains, doesn't integrate

    assert integrated == []


def _patch_force_stop(monkeypatch) -> list[dict]:
    """Record force-stop calls instead of touching a real drive/container.

    We patch only ``drive_control.force_stop_drive`` (resolved at call time by
    ``_do_force_stop``) and let the real daemon thread run the fast fake — we
    deliberately do NOT replace ``threading.Thread`` globally, which could
    interfere with other threads spawned during the test.
    """
    from platterpus import drive_control

    calls: list[dict] = []
    monkeypatch.setattr(
        drive_control,
        "force_stop_drive",
        lambda **kw: calls.append(kw),
    )
    return calls


def _join_force_stop(window) -> None:
    if window._force_stop_thread is not None:
        window._force_stop_thread.join(timeout=2)


def _patch_free_device_holders(monkeypatch) -> list[dict]:
    """Record the POST-CANCEL rescue's calls instead of touching a real drive.

    The rescue targets `rescue_after_cancel` — it waits for a reader the cancel
    reached to let go by itself (TASKS R357), then a device-scoped SIGTERM, no
    eject, that skips a ripper our own cancel already reached — rather than
    `force_stop_drive`. Patching the wrong one is not a silent no-op: the real
    function runs, so the test both fails and shells out. What it sends (SIGTERM,
    to whom) is asserted on its argv and `kill` calls in
    `tests/test_drive_control.py`.
    """
    from platterpus import cancel_rescue

    calls: list[dict] = []
    monkeypatch.setattr(
        cancel_rescue, "rescue_after_cancel", lambda **kw: calls.append(kw)
    )
    return calls


def _join_exit_work() -> None:
    """Wait for the shutdown stop, as `app.main` does before the process exits.

    Since 2026-09-30 the stop runs as exit work on a helper thread, so a test
    that asserts on it straight after the close races that thread. Joining here
    is what production does too (`app.main` calls `exit_work.wait()`), not a
    kindness the product lacks.
    """
    from platterpus import exit_work

    assert exit_work.wait(), "the shutdown stop did not finish within its budget"


def _patch_graceful_stop(monkeypatch, order: list[str] | None = None) -> list[dict]:
    """Record `drive_control.stop_reader_gracefully` calls (the shutdown stop:
    SIGTERM, a grace, then SIGKILL only if the drive is still held)."""
    from platterpus import drive_control

    calls: list[dict] = []

    def _record(**kw: object) -> str:
        calls.append(kw)
        if order is not None:
            order.append("graceful stop")
        return ""

    monkeypatch.setattr(drive_control, "stop_reader_gracefully", _record)
    return calls


def _patch_free_drive(monkeypatch) -> list[dict]:
    """Record `drive_control.free_drive` calls (the scan-stall recovery that
    kills the reader without ejecting), like `_patch_force_stop` does for rips."""
    from platterpus import drive_control

    calls: list[dict] = []
    monkeypatch.setattr(drive_control, "free_drive", lambda **kw: calls.append(kw))
    return calls


def test_help_menu_has_about_and_user_guide(teardown_threads) -> None:
    from PySide6.QtWidgets import QMenu

    window = teardown_threads()
    menus = window.menuBar().findChildren(QMenu)
    help_menus = [m for m in menus if m.title() == "&Help"]
    assert help_menus, f"no Help menu among {[m.title() for m in menus]}"
    labels = [a.text() for a in help_menus[0].actions()]
    assert any("About" in lbl for lbl in labels)
    assert any("User Guide" in lbl for lbl in labels)


def test_help_menu_starts_with_getting_started_and_keeps_one_window(
    teardown_threads,
) -> None:
    """KDD-42 W6: Getting started is non-modal, so asking twice raises the one
    already open. It was first in Help until TASKS R348: the owner's layout of
    2026-12-12 puts the User Guide (F1) first, as KDE's Help menu does, and
    Getting started… second."""
    from PySide6.QtWidgets import QMenu

    from platterpus.ui.getting_started_dialog import GettingStartedDialog

    window = teardown_threads()
    help_menu = next(
        m for m in window.menuBar().findChildren(QMenu) if m.title() == "&Help"
    )
    assert help_menu.actions()[0].text() == "&User Guide"
    first = help_menu.actions()[1]
    assert first.text() == "&Getting started…"
    first.trigger()
    dialog = window._getting_started
    assert isinstance(dialog, GettingStartedDialog) and dialog.isVisible()
    window._on_show_getting_started()
    assert window._getting_started is dialog
    dialog.hide()


def test_help_menu_has_open_logs_folder(teardown_threads) -> None:
    from PySide6.QtWidgets import QMenu

    window = teardown_threads()
    help_menu = next(
        m for m in window.menuBar().findChildren(QMenu) if m.title() == "&Help"
    )
    # Under Help → Report a problem ▸ since TASKS R348.
    problem = next(a.menu() for a in help_menu.actions() if a.menu() is not None)
    assert problem.title() == "Report a &problem"
    labels = [a.text() for a in problem.actions()]
    assert any("logs folder" in lbl.lower() for lbl in labels)


def test_open_logs_folder_opens_fresh_copies(teardown_threads, monkeypatch) -> None:
    """Help → Open logs folder opens the folder an "attach a file" window shows, even
    when it was deleted, and has its copies made again (TASKS R508)."""
    import shutil

    from PySide6.QtGui import QDesktopServices

    from platterpus import log_copies
    from platterpus.paths import LOG_COPIES_DIR

    asked: list[str] = []
    monkeypatch.setattr(log_copies, "refresh_soon", lambda: asked.append("copies"))
    shutil.rmtree(LOG_COPIES_DIR, ignore_errors=True)

    opened: list[str] = []
    monkeypatch.setattr(
        QDesktopServices,
        "openUrl",
        lambda url: (opened.append(url.toLocalFile()), True)[1],
    )
    window = teardown_threads()
    window._on_open_logs_folder()
    assert opened == [str(LOG_COPIES_DIR)]
    assert LOG_COPIES_DIR.is_dir() and asked == ["copies"]


def test_force_stop_during_scan_frees_without_eject(
    teardown_threads, monkeypatch
) -> None:
    """Force-stop while a scan is in flight (no rip) frees the drive via the
    no-eject path, NOT the rip eject+kill path, and flags the stop so the
    resulting scan failure shows a clean message."""
    free_calls = _patch_free_drive(monkeypatch)
    stop_calls = _patch_force_stop(monkeypatch)
    window = teardown_threads()
    window._rip_thread = None
    # A fake "running" scan thread; quit/wait are no-ops for the fixture teardown.
    window._disc_info_thread = SimpleNamespace(
        isRunning=lambda: True, quit=lambda: None, wait=lambda ms=0: True
    )
    window._on_force_stop_button()
    _join_force_stop(window)
    assert len(free_calls) == 1
    assert stop_calls == []
    assert window._scan_force_stopped is True


def test_force_stop_during_rip_uses_eject_path(teardown_threads, monkeypatch) -> None:
    """With a rip in flight, Force-stop is the rip escalation (eject + kill),
    not the scan free-drive path."""
    free_calls = _patch_free_drive(monkeypatch)
    stop_calls = _patch_force_stop(monkeypatch)
    window = teardown_threads()
    window._rip_thread = SimpleNamespace()  # a rip is in flight
    window._on_force_stop_button()
    _join_force_stop(window)
    assert len(stop_calls) == 1
    assert free_calls == []


def test_scan_timeout_auto_frees_drive(teardown_threads, monkeypatch) -> None:
    """A scan timeout auto-frees the drive (the in-container reader can stay
    wedged after the host subprocess gives up)."""
    free_calls = _patch_free_drive(monkeypatch)
    window = teardown_threads()
    device = window._drive_picker.current_device() or ""
    window._on_disc_info_failed(device, "cyanrip timed out after 120s")
    _join_force_stop(window)
    assert len(free_calls) == 1


def test_scan_non_timeout_failure_does_not_free(teardown_threads, monkeypatch) -> None:
    """An ordinary (non-timeout) scan failure leaves the drive alone — nothing
    is wedged, so freeing/ejecting would be gratuitous."""
    free_calls = _patch_free_drive(monkeypatch)
    window = teardown_threads()
    device = window._drive_picker.current_device() or ""
    window._on_disc_info_failed(device, "cyanrip failed: not in MusicBrainz")
    assert free_calls == []


def test_scan_force_stopped_shows_clean_message(teardown_threads, monkeypatch) -> None:
    """After a manual scan Force-stop, the resulting failure is shown as a clean
    'freed the drive' message, and it does NOT auto-free again."""
    free_calls = _patch_free_drive(monkeypatch)
    window = teardown_threads()
    window._scan_force_stopped = True
    device = window._drive_picker.current_device() or ""
    window._on_disc_info_failed(device, "cyanrip timed out after 120s")
    assert window._scan_force_stopped is False
    assert free_calls == []  # the flag short-circuits before the auto-free
    assert "freed" in window._disc_info_panel._mb_match_value.text().lower()
    # The user stopped this read on purpose: it is never retried behind them.
    assert window._disc_retries.pending is None
    assert not window._disc_retry_timer.isActive()


def test_relaunch_env_strips_appimage_runtime_vars(monkeypatch) -> None:
    """The updated AppImage must be relaunched without the current AppImage's
    injected env (LD_LIBRARY_PATH/PYTHONHOME/APPDIR…), or its bundled Python
    loads the old mount and crashes — the silent "didn't reopen" after update."""
    from platterpus.ui.main_window_update import _relaunch_env

    monkeypatch.setenv("APPDIR", "/tmp/.mount_old")
    monkeypatch.setenv("APPIMAGE", "/home/u/Applications/platterpus-x86_64.AppImage")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/.mount_old/usr/lib")
    monkeypatch.setenv("PYTHONHOME", "/tmp/.mount_old/usr")
    monkeypatch.setenv("PYTHONPATH", "/tmp/.mount_old/usr/lib/python")
    monkeypatch.setenv("HOME", "/home/u")  # an ordinary var must survive

    env = _relaunch_env()

    for stripped in (
        "APPDIR",
        "APPIMAGE",
        "LD_LIBRARY_PATH",
        "PYTHONHOME",
        "PYTHONPATH",
    ):
        assert stripped not in env
    assert env.get("HOME") == "/home/u"


def test_relaunch_env_scrubs_old_mount_by_value(monkeypatch) -> None:
    """Regression (0.4.6 "closed but didn't reopen"): a name blocklist misses
    vars like QT_PLUGIN_PATH that also point into the old mount, so the new Qt
    aborts loading its platform plugin. Scrub by VALUE: any var (or PATH segment)
    pointing into the old $APPDIR mount is dropped; session vars survive; a
    PATH-style list keeps its non-mount segments."""
    from platterpus.ui.main_window_update import _relaunch_env

    monkeypatch.setenv("APPDIR", "/tmp/.mount_old")
    # NOT in the name blocklist, but points into the old mount → must be dropped.
    monkeypatch.setenv("QT_PLUGIN_PATH", "/tmp/.mount_old/usr/plugins")
    monkeypatch.setenv("GI_TYPELIB_PATH", "/tmp/.mount_old/usr/lib/girepository")
    # A path list: the mount segment goes, the system ones stay.
    monkeypatch.setenv("PATH", "/tmp/.mount_old/usr/bin:/usr/bin:/bin")
    monkeypatch.setenv("XDG_DATA_DIRS", "/tmp/.mount_old/usr/share:/usr/share")
    # Ordinary session vars must survive untouched.
    monkeypatch.setenv("HOME", "/home/u")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")

    env = _relaunch_env()

    assert "QT_PLUGIN_PATH" not in env  # would crash the new instance
    assert "GI_TYPELIB_PATH" not in env
    assert env["PATH"] == "/usr/bin:/bin"  # mount segment filtered, rest kept
    assert env["XDG_DATA_DIRS"] == "/usr/share"
    assert env["HOME"] == "/home/u"
    assert env["WAYLAND_DISPLAY"] == "wayland-0"


def test_host_setup_finished_skips_drive_refresh_when_drive_selected(
    teardown_threads, monkeypatch
) -> None:
    """A later setup run (e.g. installing flac) must NOT re-scan the disc — that
    annoyed the user. Refresh only when no drive is selected yet."""
    window = teardown_threads()
    refreshed: list[bool] = []
    checked: list[bool] = []
    monkeypatch.setattr(window, "refresh_drives", lambda: refreshed.append(True))
    monkeypatch.setattr(
        window, "run_dependency_check_async", lambda **k: checked.append(True)
    )
    monkeypatch.setattr(window._drive_picker, "current_device", lambda: "/dev/sr0")

    window._on_host_setup_finished(True)

    assert refreshed == []  # drive already selected → no re-scan
    assert checked == [True]  # dep re-check still runs (off-thread now)


def test_host_setup_rereads_only_a_disc_that_failed_for_want_of_the_ripper(
    teardown_threads, monkeypatch
) -> None:
    """REGRESSION (the owner's log, 2026-11-25): after an uninstall and a fresh
    start, the disc read failed because cyanrip was not installed yet, and once
    setup installed it the window kept the failed read. That disc is read again;
    a disc whose read failed for any other reason, or none, is left alone, which
    is the 2026-06-27 report the test above holds."""
    window = teardown_threads()
    reread: list[str] = []
    monkeypatch.setattr(window, "run_dependency_check_async", lambda **k: None)
    monkeypatch.setattr(window, "_on_drive_changed", reread.append)
    monkeypatch.setattr(window._drive_picker, "current_device", lambda: "/dev/sr0")
    monkeypatch.setattr(window, "_handle_disc_probe_failure", lambda d, m: None)

    window._on_disc_info_failed("/dev/sr0", "cyanrip binary not found at cyanrip")
    window._on_host_setup_finished(True)
    assert reread == ["/dev/sr0"]

    # Once: a second ready setup does not read it again.
    window._on_host_setup_finished(True)
    assert reread == ["/dev/sr0"]

    # Another failure is not the ripper's absence: no re-read.
    window._on_disc_info_failed("/dev/sr0", "no disc in the drive")
    window._on_host_setup_finished(True)
    assert reread == ["/dev/sr0"]


def test_host_setup_finished_refreshes_drives_on_first_setup(
    teardown_threads, monkeypatch
) -> None:
    window = teardown_threads()
    refreshed: list[bool] = []
    monkeypatch.setattr(window, "refresh_drives", lambda: refreshed.append(True))
    monkeypatch.setattr(window, "run_dependency_check_async", lambda **k: None)
    monkeypatch.setattr(window._drive_picker, "current_device", lambda: "")

    window._on_host_setup_finished(True)

    assert refreshed == [True]  # no drive yet → first-time setup refreshes


def _colon_params(**meta_fields: object):
    """A RipParameters carrying a RipMetadata built from `meta_fields` — the
    source _metadata_has_colon now reads (the tags actually fed to cyanrip)."""
    from platterpus.adapters.rip_backend import RipMetadata
    from platterpus.workers.rip_worker import RipParameters

    return RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=Path("/tmp/x"),
        track_template="t",
        metadata=RipMetadata(**meta_fields),  # type: ignore[arg-type]
    )


def test_metadata_has_colon_detects_album_colon(teardown_threads) -> None:
    """The cyanrip colon-restore only fires when a value fed to cyanrip has ':'."""
    window = teardown_threads()
    window._active_rip_params = _colon_params(
        album_title="Every Breath You Take: The Classics"
    )
    assert window._metadata_has_colon() is True


def test_metadata_has_colon_false_for_clean_names(teardown_threads) -> None:
    window = teardown_threads()
    window._active_rip_params = _colon_params(
        album_title="Synchronicity", album_artist="The Police"
    )
    assert window._metadata_has_colon() is False


def test_repaint_belt_timer_idle_until_rip(teardown_threads) -> None:
    """The Wayland repaint belt is a ~2 Hz full-window redraw that runs ONLY
    during a rip (idle the rest of the time, so it costs nothing)."""
    window = teardown_threads()
    assert window._repaint_timer.isActive() is False
    assert window._repaint_timer.interval() == 500
    # The finish handler stops it (guard against a lingering timer after a rip).
    window._repaint_timer.start()
    assert window._repaint_timer.isActive() is True
    window._repaint_timer.stop()
    assert window._repaint_timer.isActive() is False


def test_cancel_arms_force_stop_timer(teardown_threads) -> None:
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
    )
    window._on_rip_cancel()
    try:
        assert window._rip_cancelled is True
        assert window._force_stop_timer.isActive()
        assert window._force_stop_done is False
    finally:
        window._force_stop_timer.stop()


def test_the_cancel_button_is_the_user_and_the_test_runner_is_named(
    teardown_threads, monkeypatch, tmp_path, caplog: pytest.LogCaptureFixture
) -> None:
    """TASKS R62 (the plan of record, Appendix H §3): on 2026-10-21 the
    acceptance run's six-hour limit cancelled disc 1, and the app log said "rip
    cancel requested by the user". The caller of the one Cancel names itself."""
    import logging

    from platterpus import cancel_cause as cc
    from platterpus import drive_control

    limit = cc.CancelCause(cc.BY_TIME_LIMIT, "`wait-for-rip 21600` (L325)")
    forced: list[str] = []
    monkeypatch.setattr(
        drive_control, "force_stop_drive", lambda device="": forced.append(device)
    )
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
    )
    try:
        with caplog.at_level(logging.INFO):
            window._on_rip_cancel(limit)
        assert window._rip_cancel_cause == limit
        assert "requested by the test run, whose time limit" in caplog.text
        assert "requested by the user" not in caplog.text
        # The rescue's Force stop afterwards does not rewrite who cancelled.
        window._do_force_stop("auto")
        assert window._rip_cancel_cause == limit

        caplog.clear()
        window._rip_cancel_cause = None
        with caplog.at_level(logging.INFO):
            window._on_rip_cancel()  # the button's signal carries nothing
        assert window._rip_cancel_cause == cc.USER
        assert "rip cancel requested by the user;" in caplog.text
        # And Force stop pressed by hand, with no cancel before it, is the user.
        window._rip_cancel_cause = None
        window._do_force_stop("manual")
        assert window._rip_cancel_cause == cc.USER
        # The EAC-layout log the window writes says who, from the report's outcome.
        from platterpus import rip_report

        window._config.write_eac_log_after_rip = True
        window._last_outcome = rip_report.build_outcome(
            status="cancelled", cancelled_by=limit
        )
        window._last_secure_rerip = {"interrupted": True}
        log_file = tmp_path / "Album.log"
        log_file.write_text("cyanrip 0.9.3\n", encoding="utf-8")
        window._write_eac_log(RipLog(tracks=(TrackResult(number=1),)), log_file)
        eac = (tmp_path / "Album (EAC-compatible).log").read_text(encoding="utf-8")
        assert "INTERRUPTED (the test run, whose time limit" in eac
        assert "you cancelled" not in eac
    finally:
        window._force_stop_timer.stop()
        thread = window._force_stop_thread
        if thread is not None:
            thread.join(timeout=5)
        window._rip_worker = None


def test_auto_force_stop_frees_the_DEVICE_and_never_ejects(
    teardown_threads, monkeypatch
) -> None:
    """The post-cancel rescue is device-scoped and must not eject.

    It called `force_stop_drive` (eject + broad kill) until 2026-09-07. Two
    reasons it no longer does, and both were paid for on hardware:

    * **Ejecting broke the only proof that cancelling released the drive.** §J of
      the acceptance run rips again afterwards; an empty tray reads as a failure
      that is not real, which is why the rescue was disarmed on the child's exit
      in the first place.
    * **`fuser -k <device>` is inherently conditional** — it kills whatever holds
      THIS device and finds nothing when the cancel already worked. That is what
      lets the rescue stay armed after a cancel, which is the fix for the reader
      that outlived its cancel by 15 minutes.

    The broad escalation (`free_drive` → host `pkill` → in-container) is
    deliberately NOT used: it is not device-scoped, so on a two-drive machine it
    could kill a healthy rip on the other one.
    """
    calls = _patch_free_device_holders(monkeypatch)
    eject_calls = _patch_force_stop(monkeypatch)
    window = teardown_threads()
    window._force_stop_device = "/dev/sr0"
    window._auto_force_stop()
    _join_force_stop(window)
    assert len(calls) == 1, f"expected one device-scoped free, got {calls}"
    assert calls[0]["device"] == "/dev/sr0"
    # SIGTERM, NOT SIGKILL, and that is the archival property: `fuser -k`
    # defaults to SIGKILL, which cannot be caught, so cyanrip never reaches the
    # end of its normal path, where it writes the log's completion footer and
    # `Log FUN512:` signature after a first SIGTERM (`atexit` only unlocks the
    # tray). `rescue_after_cancel` has no signal parameter:
    # it sends SIGTERM or nothing, and `tests/test_drive_control.py` holds its
    # argv and `kill` calls to that. With no rip worker, nothing our cancel
    # signalled is running. Since R377 it is also told which holder is the
    # cancelled rip's reader (none noted here: no worker) and handed the event a
    # new rip's Start sets to stop it.
    assert set(calls[0]) == {"device", "reached", "record_name", "stop"}, calls[0]
    assert calls[0]["reached"] is None, calls[0]
    assert calls[0]["record_name"] == "", calls[0]
    assert window._force_stop_done is True
    assert eject_calls == [], (
        "the post-cancel rescue ejected the disc. That is what made §J's "
        f"'can we rip again?' proof unanswerable: {eject_calls}"
    )


#: A cancelled pass's record, as `cyanrip_backend.diagnostics_record_name` names it.
_CANCELLED_RECORD = "cyanrip-diagnostics-20261215T101500Z.json"


def test_the_rescue_is_told_the_cancelled_rips_own_record_after_its_worker_is_gone(
    teardown_threads, monkeypatch
) -> None:
    """TASKS R377: the rescue signals only the holder whose command line names
    the cancelled rip's own `--diagnostics` record. The worker is cleared when
    the rip reports finished, usually inside the 5 s countdown (the wrapper is
    reaped at once), so the record is noted at the cancel, off the argv the
    worker spawned, and handed to the rescue when it fires."""
    calls = _patch_free_device_holders(monkeypatch)
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
        ripper_argv=(
            "/home/u/.local/bin/cyanrip",
            "-d",
            "/dev/sr0",
            "--diagnostics",
            _CANCELLED_RECORD,
        ),
    )
    window._active_rip_params = SimpleNamespace(drive="/dev/sr0")
    window._on_rip_cancel()
    try:
        window._rip_worker = None  # the rip reported finished; the worker is gone
        window._auto_force_stop()
        _join_force_stop(window)
    finally:
        window._force_stop_timer.stop()
    assert len(calls) == 1, calls
    assert calls[0]["record_name"] == _CANCELLED_RECORD, calls[0]


def test_a_new_rip_stops_a_post_cancel_rescue_still_waiting(
    teardown_threads, monkeypatch
) -> None:
    """TASKS R377, the owner's decision of 2026-12-16: the rescue's wait runs up
    to two minutes past the countdown, and a rip started inside it is not the
    cancel's to stop. The Start used to disarm only a countdown not yet fired;
    it now sets the running rescue's stop event too, and forgets the old rip's
    record. `tests/test_drive_control.py` holds what the rescue does with it."""
    calls = _patch_free_device_holders(monkeypatch)
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _o: True
    )
    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    started: list[object] = []
    monkeypatch.setattr(window, "_start_rip_worker", started.append)
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.warning",
        lambda *a, **k: QMessageBox.StandardButton.No,
    )
    window._force_stop_device = "/dev/sr0"
    window._force_stop_record = _CANCELLED_RECORD
    window._auto_force_stop()
    _join_force_stop(window)
    stop = calls[0]["stop"]
    assert isinstance(stop, threading.Event) and not stop.is_set(), (
        "floor: the rescue was handed a stop event that was not already set"
    )

    window._on_rip_requested(_params_unknown())

    assert started, "floor: the new rip never reached the worker"
    assert stop.is_set(), "a new rip started and the cancelled rip's rescue ran on"
    assert window._force_stop_record == ""


def test_the_rescue_says_the_ripper_may_take_minutes_while_the_rip_is_running(
    teardown_threads, monkeypatch
) -> None:
    """The countdown the status promised has run out; say what happens next.

    On the 2026-10-04 damaged disc one read took 54 s, and cyanrip stops only
    once the read in hand returns, so after the rescue the rip can stay
    "Cancelling" for a minute or two. A status still reading "force-stopped in
    5s" a minute later is a window that looks frozen. Only while the rip is
    running: after it finishes, its own final line ("Rip cancelled…") stands,
    and the rescue firing later must not overwrite it.
    """
    _patch_free_device_holders(monkeypatch)
    window = teardown_threads()
    window._force_stop_device = "/dev/sr0"
    label = window._rip_progress._status_label

    window._rip_progress.set_status("Rip cancelled by user.")
    window._rip_worker = None
    window._auto_force_stop()
    _join_force_stop(window)
    # `set_status` stamps the time in front, so the line is matched by its end.
    assert label.text().endswith("Rip cancelled by user."), (
        f"the rescue overwrote a finished rip's own status: {label.text()!r}"
    )

    window._force_stop_done = False
    # A rip in flight, whose cancel's signal reached nothing still running (the
    # Distrobox wrapper, reaped well inside the countdown).
    window._rip_worker = SimpleNamespace(stop_signal_reach=lambda: None)  # type: ignore[assignment]  # stand-in worker
    try:
        window._auto_force_stop()
        _join_force_stop(window)
        assert "minute or two" in label.text(), label.text()
        assert "Force stop" in label.text(), label.text()
    finally:
        window._rip_worker = None


def test_the_rescue_asks_what_the_cancel_reached_when_it_FIRES_not_when_armed(
    teardown_threads, monkeypatch
) -> None:
    """The fork's round 30 lap 9 S28: which process the cancel's SIGTERM reached
    decides whether the rescue may signal the drive's holder (a native cyanrip is
    that process; the reader behind the Distrobox wrapper is not). It is read where
    the rescue fires: in the five seconds between, the wrapper is reaped, and the
    worker's answer changes from "the wrapper" to "nothing still running".
    """
    from platterpus import drive_control

    calls = _patch_free_device_holders(monkeypatch)
    answers: list[drive_control.SignalledRipper | None] = [
        drive_control.SignalledRipper(pid=500, pgid=500, sent_at=0.0)
    ]
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: answers[-1],
    )
    window._active_rip_params = SimpleNamespace(drive="/dev/sr0")
    window._on_rip_cancel()
    try:
        native = drive_control.SignalledRipper(pid=700, pgid=700, sent_at=1.0)
        answers.append(native)  # what is true when the countdown runs out
        window._auto_force_stop()
        _join_force_stop(window)
    finally:
        window._force_stop_timer.stop()
        window._rip_worker = None
    assert len(calls) == 1, calls
    assert calls[0]["reached"] is native, (
        f"the rescue used a stale answer about what the cancel reached: {calls[0]}"
    )


def test_the_shutdown_stop_is_told_what_ITS_OWN_cancel_reached(
    teardown_threads, monkeypatch
) -> None:
    """Closing mid-rip cancels, then starts the graceful stop. On a native install
    that cancel's SIGTERM reached cyanrip, and the stop's own SIGTERM, milliseconds
    later, was its second. So the reach is read AFTER the close's own cancel, and
    handed over; `tests/test_drive_control.py` holds what the stop does with it."""
    from platterpus import drive_control

    graceful = _patch_graceful_stop(monkeypatch)
    native = drive_control.SignalledRipper(pid=700, pgid=700, sent_at=0.0)
    reach: list[drive_control.SignalledRipper | None] = [None]
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: reach.append(native),  # the SIGTERM leaves at the cancel
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: reach[-1],
    )
    window._rip_thread = SimpleNamespace()
    window._force_stop_done = False

    window._stop_rip_on_shutdown()
    _join_exit_work()

    assert len(graceful) == 1, graceful
    assert graceful[0]["reached"] is native, graceful[0]
    assert graceful[0]["already_signalled"] is False


def test_a_rescue_with_no_device_says_NOT_DETERMINED_rather_than_nothing(
    teardown_threads, monkeypatch
) -> None:
    """`fuser -k` with no path is a no-op returning False.

    So a rescue with no device would look like a rescue that ran and found the
    drive free — the tri-state rule: not determined is never a pass. It has to
    say so, because "we could not check" and "nothing was holding it" lead to
    different actions.
    """
    calls = _patch_free_device_holders(monkeypatch)
    window = teardown_threads()
    window._force_stop_device = ""
    monkeypatch.setattr(
        window._drive_picker, "current_device", lambda: "", raising=False
    )
    window._auto_force_stop()
    _join_force_stop(window)
    assert calls == [], (
        "a rescue with no device to scope to must not call fuser at all — "
        f"a no-op that returns False is indistinguishable from a free drive: {calls}"
    )


def test_shutdown_stops_in_container_reader_during_rip(
    teardown_threads, monkeypatch
) -> None:
    """Closing the app mid-rip must stop the IN-CONTAINER reader, not just the
    host wrapper. Regression for the real-user report (2026-07-01): the drive
    kept ripping the next track after the window closed, because cancel() only
    kills the host-side process group and podman doesn't forward that into the
    container. `_stop_rip_on_shutdown` must ALSO run the synchronous free_drive
    (which kills the in-container reader) — no eject, just stop the reader."""
    order: list[str] = []
    free_calls = _patch_graceful_stop(monkeypatch, order)
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: order.append("cancel"),
        # The worker's bounded wait for the ripper's log footer, released only
        # AFTER the graceful stop: a footer written inside the grace reaches the
        # report (the fork's round 30 S25). Recorded rather than merely tolerated:
        # a stand-in that only stops the AttributeError would let the release be
        # deleted silently.
        abandon_log_wait=lambda: order.append("release log wait"),
        stop_signal_reach=lambda: None,
    )
    window._rip_thread = SimpleNamespace()  # a rip is in flight
    window._force_stop_done = False

    window._stop_rip_on_shutdown()
    _join_exit_work()

    assert order == ["cancel", "graceful stop", "release log wait"], order
    assert len(free_calls) == 1  # the in-container reader is stopped
    assert "device" in free_calls[0]
    # Nothing has signalled this reader yet, so the graceful stop sends the SIGTERM.
    assert free_calls[0]["already_signalled"] is False


def test_a_quit_mid_rip_closes_the_window_without_waiting_out_the_grace(
    teardown_threads, monkeypatch
) -> None:
    """The fork's round 30 lap 5 S17, and our operator's option B.

    The grace outlasts the longest read on record, 20 s on the rig's drive, and
    until 2026-09-30 it was waited out on the GUI thread inside `closeEvent`, so
    a quit mid-rip froze the window for as long as the reader took. Now the stop
    is exit work: the close returns at once, and the stop is still running on a
    helper thread that `app.main` joins before the process exits.
    """
    import threading
    import time

    from platterpus import drive_control, exit_work

    release = threading.Event()
    order: list[str] = []

    def _slow_graceful_stop(**_kw: object) -> str:
        # Stands in for a reader mid-read: holds until released, up to 5 s.
        release.wait(5)
        order.append("graceful stop")
        return ""

    monkeypatch.setattr(drive_control, "stop_reader_gracefully", _slow_graceful_stop)
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: order.append("cancel"),
        abandon_log_wait=lambda: order.append("release log wait"),
        stop_signal_reach=lambda: None,
    )
    window._rip_thread = SimpleNamespace()

    started = time.monotonic()
    try:
        window.close()
        held_for = time.monotonic() - started
        assert held_for < 2.0, (
            f"closing mid-rip held the window for {held_for:.1f}s: the wait for "
            "the reader is back on the GUI thread"
        )
        assert exit_work.pending() == 1, "the stop was not handed over as exit work"
        # The close has returned and the reader has not been waited for yet.
        # (`cancel` may appear twice: `stop_thread` cancels the worker again.)
        assert order and order[0] == "cancel", order
        assert "graceful stop" not in order, order
    finally:
        release.set()
    _join_exit_work()
    # The log wait is released only AFTER the grace, from the helper thread.
    assert order[-2:] == ["graceful stop", "release log wait"], order


def test_shutdown_never_sends_a_second_SIGTERM_after_the_rescue(
    teardown_threads, monkeypatch
) -> None:
    """cyanrip's second SIGTERM force-exits without the footer. After the
    post-cancel rescue has signalled the reader, shutdown only waits for it."""
    free_calls = _patch_graceful_stop(monkeypatch)
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
    )
    window._rip_thread = SimpleNamespace()
    window._force_stop_done = True

    window._stop_rip_on_shutdown()
    _join_exit_work()

    assert free_calls and free_calls[0]["already_signalled"] is True


def test_shutdown_without_rip_leaves_drive_alone(teardown_threads, monkeypatch) -> None:
    """A normal close (no rip in flight) never touches the drive — no gratuitous
    pkill/fuser on every window close."""
    free_calls = _patch_free_drive(monkeypatch)
    graceful_calls = _patch_graceful_stop(monkeypatch)
    window = teardown_threads()
    window._rip_thread = None

    window._stop_rip_on_shutdown()
    _join_exit_work()

    assert free_calls == [] and graceful_calls == []


def test_close_event_stops_in_flight_rip_in_container(
    teardown_threads, monkeypatch
) -> None:
    """closeEvent is wired to the synchronous in-container stop — so quitting the
    app while a rip runs stops the drive (the 'exit = force stop' contract)."""
    free_calls = _patch_graceful_stop(monkeypatch)
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
    )
    window._rip_thread = SimpleNamespace()  # a rip is in flight

    window.close()
    _join_exit_work()

    assert len(free_calls) == 1


def test_auto_force_stop_is_noop_when_already_done(
    teardown_threads, monkeypatch
) -> None:
    calls = _patch_force_stop(monkeypatch)
    window = teardown_threads()
    window._force_stop_done = True
    window._auto_force_stop()
    _join_force_stop(window)
    assert calls == []


# --- Eject ---------------------------------------------------------------


def _patch_eject(monkeypatch) -> list[dict]:
    """Record eject_drive calls instead of touching a real drive."""
    from platterpus import drive_control

    calls: list[dict] = []
    monkeypatch.setattr(drive_control, "eject_drive", lambda **kw: calls.append(kw))
    return calls


def _join_eject(window) -> None:
    if window._eject_thread is not None:
        window._eject_thread.join(timeout=2)


def _rip_params(drive: str, unknown: bool = False):
    from platterpus.workers.rip_worker import RipParameters

    return RipParameters(
        drive=drive,
        release_id="mbid",
        output_dir=Path("/tmp"),
        track_template="t",
        unknown=unknown,
    )


def test_manual_eject_request_calls_drive_control(
    teardown_threads, monkeypatch
) -> None:
    calls = _patch_eject(monkeypatch)
    window = teardown_threads()

    window._on_eject_requested("/dev/sr0")
    _join_eject(window)

    assert calls == [{"device": "/dev/sr0"}]


def test_auto_eject_on_successful_rip_when_enabled(
    teardown_threads, monkeypatch
) -> None:
    calls = _patch_eject(monkeypatch)
    window = teardown_threads(config=Config(auto_eject_after_rip=True))
    window._active_rip_params = _rip_params("/dev/sr0")

    window._on_rip_finished(True, "")

    report_writer.writer().flush()  # the report write is off-thread now
    _join_eject(window)

    assert calls == [{"device": "/dev/sr0"}]


def test_no_auto_eject_when_disabled(teardown_threads, monkeypatch) -> None:
    calls = _patch_eject(monkeypatch)
    window = teardown_threads(config=Config(auto_eject_after_rip=False))
    window._active_rip_params = _rip_params("/dev/sr0")

    window._on_rip_finished(True, "")

    report_writer.writer().flush()  # the report write is off-thread now
    _join_eject(window)

    assert calls == []


def test_no_auto_eject_on_failed_rip(teardown_threads, monkeypatch) -> None:
    calls = _patch_eject(monkeypatch)
    window = teardown_threads(config=Config(auto_eject_after_rip=True))
    window._active_rip_params = _rip_params("/dev/sr0")

    window._on_rip_finished(False, "")

    report_writer.writer().flush()  # the report write is off-thread now
    _join_eject(window)

    assert calls == []


def test_force_stop_button_stops_timer_and_fires(teardown_threads, monkeypatch) -> None:
    calls = _patch_force_stop(monkeypatch)
    window = teardown_threads()
    window._force_stop_timer.start(60000)
    window._on_force_stop_button()
    _join_force_stop(window)
    assert window._force_stop_timer.isActive() is False
    assert len(calls) == 1


def test_manual_offset_saved_sets_override(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved: list[Config] = []
    window = teardown_threads(config=Config(), save_cfg=saved.append)
    _pin_pioneer(window, monkeypatch)

    window._on_manual_offset_saved(667)

    # The drive's own record is what a rip applies (2026-11-12) …
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.offset is not None
    assert (profile.offset.value, profile.offset.source) == (667, OffsetSource.MANUAL)
    assert window._selected_drive_offset().value == 667
    # … and the config keeps the value most recently saved, switched on.
    assert window._config.read_offset == 667
    assert window._config.override_read_offset is True
    assert saved and saved[-1].read_offset == 667


def test_an_offset_is_not_saved_when_no_drive_is_selected(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read offset belongs to one drive; with none selected it is refused, said,
    and nothing is written — never stored as a value every drive would get."""
    saved: list[Config] = []
    window = teardown_threads(config=Config(), save_cfg=saved.append)
    monkeypatch.setattr(window._drive_picker, "current_drive", lambda: None)
    warned: list[str] = []
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.warning",
        lambda _parent, title, *_a, **_k: warned.append(title),
    )

    assert window._set_read_offset_override(667) is False

    from platterpus.ui.main_window_helpers import NO_DRIVE_TITLE

    assert warned == [NO_DRIVE_TITLE]
    assert window._config.override_read_offset is False
    assert saved == []
    assert window._drive_profiles.all() == []


# --- Unified dependency dialog (items 2+6: one dialog, wizard once) --------


def test_resolve_missing_unified_opens_wizard_once_for_container_tools(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`from_setup_wizard` tools install via the host-setup wizard, opened once
    (it installs them all in one run), then re-probed for their result. They do
    NOT go through PendingInstallsDialog — that loop runs off the GUI thread and
    must never open a dialog from a worker thread."""
    from platterpus.deps.checks import ProbeResult
    from platterpus.deps.manager import DependencyReport
    from platterpus.deps.registry import DependencySpec, Tier
    from platterpus.deps.resolvers import MissingItem
    from platterpus.ui.dialogs.pending_installs import PendingInstallsDialog

    wizard_state = {"done": False}

    def _wizard_item(dep_id: str) -> MissingItem:
        # Probe reports "present" only after the wizard has run.
        spec = DependencySpec(
            dep_id=dep_id,
            display_name=dep_id,
            probe=lambda: ProbeResult(
                present=wizard_state["done"], version=(1, 0, 0), location=None
            ),
            min_version=(1, 0, 0),
            tier=Tier.MANUAL,
            install_command=None,
            search_string="x",
            from_setup_wizard=True,
        )
        return MissingItem(
            spec=spec, probe=ProbeResult(present=False, version=None, location=None)
        )

    # No PendingInstallsDialog should be built for wizard-only tools.
    dialogs_built: list[PendingInstallsDialog] = []
    orig_init = PendingInstallsDialog.__init__

    def counting_init(self, *a, **k):
        orig_init(self, *a, **k)
        dialogs_built.append(self)

    monkeypatch.setattr(PendingInstallsDialog, "__init__", counting_init)

    window = teardown_threads()
    wizard_opens: list[bool] = []

    def fake_wizard() -> None:
        wizard_opens.append(True)
        wizard_state["done"] = True

    monkeypatch.setattr(window, "open_host_setup_dialog", fake_wizard)

    report = DependencyReport(
        missing=[_wizard_item("cyanrip"), _wizard_item("metaflac")]
    )
    window._resolve_missing_unified(report)

    assert dialogs_built == []  # wizard tools don't use the install dialog
    assert wizard_opens == [True]  # wizard opened exactly once for both tools
    assert {r.spec.dep_id: r.success for r in report.install_results} == {
        "cyanrip": True,
        "metaflac": True,
    }


def test_wizard_reprobe_runs_off_the_gui_thread(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BUG-9: re-probing the container tools after the setup wizard must run OFF
    the GUI thread — probe() shells into the Distrobox container (a subprocess
    that can take minutes on a cold container), so on the GUI thread it froze
    the window right after the wizard closed."""
    import threading as _t

    from platterpus.deps.checks import ProbeResult
    from platterpus.deps.manager import DependencyReport
    from platterpus.deps.registry import DependencySpec, Tier
    from platterpus.deps.resolvers import MissingItem

    probe_threads: list[_t.Thread] = []

    def probe() -> ProbeResult:
        probe_threads.append(_t.current_thread())
        return ProbeResult(present=True, version=(1, 0, 0), location=None)

    spec = DependencySpec(
        dep_id="cyanrip",
        display_name="cyanrip",
        probe=probe,
        min_version=(1, 0, 0),
        tier=Tier.MANUAL,
        install_command=None,
        search_string="x",
        from_setup_wizard=True,
    )
    item = MissingItem(
        spec=spec, probe=ProbeResult(present=False, version=None, location=None)
    )
    window = teardown_threads()
    monkeypatch.setattr(window, "open_host_setup_dialog", lambda: None)

    report = DependencyReport(missing=[item])
    window._resolve_missing_unified(report)

    assert probe_threads, "the tool was never re-probed"
    assert all(t is not _t.main_thread() for t in probe_threads)
    assert report.install_results[0].success is True


def test_resolve_missing_unified_falls_back_to_manual_for_uninstallable(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dep that's neither wizard-provided nor has an install command (e.g. a
    broken bundled package) still gets its own manual dialog."""
    from platterpus.deps.checks import ProbeResult
    from platterpus.deps.manager import DependencyReport
    from platterpus.deps.registry import DependencySpec, Tier
    from platterpus.deps.resolvers import MissingItem

    spec = DependencySpec(
        dep_id="musicbrainzngs",
        display_name="musicbrainzngs",
        probe=lambda: ProbeResult(present=False, version=None, location=None),
        min_version=(0, 7, 1),
        tier=Tier.MANUAL,
        install_command=None,
        search_string="reinstall AppImage",
    )
    item = MissingItem(
        spec=spec, probe=ProbeResult(present=False, version=None, location=None)
    )

    window = teardown_threads()
    manual_shown: list[str] = []
    monkeypatch.setattr(
        window, "_gui_manual_dialog", lambda it: manual_shown.append(it.spec.dep_id)
    )

    report = DependencyReport(missing=[item])
    window._resolve_missing_unified(report)

    assert manual_shown == ["musicbrainzngs"]
    assert report.install_results[0].success is False


def test_friendly_disc_scan_error_for_cdrdao_toc_flake() -> None:
    """The cdrdao read-toc temp-file FileNotFoundError (drive not ready)
    becomes plain language pointing at the Rescan disc button."""
    from platterpus.ui.main_window import _friendly_disc_scan_error

    # Verbatim from the real-user report this branch was written for (2026-06-10),
    # which named the previous backend and its cdrdao temp file.
    raw = (
        "whipper failed: FileNotFoundError: [Errno 2] No such file or "
        "directory: '/tmp/tmp55rw20ax.cdrdao.read-toc.whipper.task'"
    )
    friendly = _friendly_disc_scan_error(raw)
    assert "Rescan disc" in friendly
    assert "table of contents" in friendly
    assert "FileNotFoundError" not in friendly  # no raw traceback text

    # Unrecognized errors pass through untouched — never hide information.
    assert _friendly_disc_scan_error("cyanrip failed: exit 1") == (
        "cyanrip failed: exit 1"
    )


def test_friendly_disc_scan_error_for_cold_container_timeout() -> None:
    """A disc-info timeout (cold-container start on the first scan of a
    session) becomes plain language pointing at the Rescan disc button rather
    than the raw "timed out after 120s" line (real-user report, 2026-06-27)."""
    from platterpus.ui.main_window import _friendly_disc_scan_error

    friendly = _friendly_disc_scan_error("cyanrip timed out after 120s")
    assert "Rescan disc" in friendly
    assert "container" in friendly
    assert "timed out" not in friendly  # raw wording replaced with plain language


def test_integration_offer_relocates_then_integrates(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Accepting the first-run offer settles the AppImage into
    ~/Applications BEFORE integrating, so the menu entry never points into
    Downloads (real-user feedback, 2026-06-10)."""
    import platterpus.appimage_integration as ai

    window = teardown_threads(
        config=Config(appimage_integration_prompted=False), save_cfg=lambda c: None
    )
    downloaded = tmp_path / "Downloads" / "platterpus-x86_64.AppImage"
    moved = tmp_path / "Applications" / "platterpus-x86_64.AppImage"
    calls: list[tuple[str, Path]] = []
    monkeypatch.setattr(ai, "appimage_path", lambda: downloaded)
    monkeypatch.setattr(ai, "is_integrated", lambda p: False)
    monkeypatch.setattr(
        ai,
        "relocate_to_applications",
        lambda p: (calls.append(("relocate", p)), moved)[1],
    )
    monkeypatch.setattr(
        ai, "integrate", lambda p, **k: (calls.append(("integrate", p)), None)[1]
    )
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
    )
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)

    window._maybe_offer_appimage_integration()

    # Relocate first, then integrate FROM THE NEW PATH.
    assert calls == [("relocate", downloaded), ("integrate", moved)]


def test_integration_offer_fires_when_integrated_but_unsettled(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """REGRESSION (real-user report 2026-06-10 #2): an update saved over the
    path the old menu entry pointed at IS 'integrated' (the Exec matches)
    but still lives in Downloads — the offer must fire so the file gets
    moved to ~/Applications and the icons remade."""
    import platterpus.appimage_integration as ai

    in_downloads = tmp_path / "Downloads" / "platterpus-x86_64.AppImage"
    in_downloads.parent.mkdir()
    in_downloads.write_bytes(b"x")
    monkeypatch.setattr(ai, "appimage_path", lambda: in_downloads)
    monkeypatch.setattr(ai, "is_integrated", lambda p: True)  # entry matches…
    # …but the file isn't settled (the real is_settled sees Downloads).
    moved = tmp_path / "Applications" / "platterpus-x86_64.AppImage"
    monkeypatch.setattr(ai, "relocate_to_applications", lambda p: moved)
    integrated: list[Path] = []
    monkeypatch.setattr(ai, "integrate", lambda p, **k: integrated.append(p))
    window = teardown_threads(config=Config(), save_cfg=lambda c: None)
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
    )
    monkeypatch.setattr(message_boxes, "information", lambda *a, **k: None)

    window._maybe_offer_appimage_integration()

    assert integrated == [moved]


# --- Post-rip cover art (backend-independent, 2026-06-13) -------------------


_JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"x" * 16


class _RecordingMetaflac:
    """Duck-typed MetaflacAdapter stand-in that records embed calls."""

    def __init__(self) -> None:
        self.embedded: list[Path] = []

    def embed_picture(self, flac_path: Path, image_path: Path) -> None:
        self.embedded.append(flac_path)


def _cover_album(tmp_path: Path) -> tuple[Path, Path]:
    """An album folder with one FLAC and the rip log next to it."""
    album = tmp_path / "Artist" / "Album"
    album.mkdir(parents=True)
    (album / "01 - Track.flac").write_bytes(b"flac")
    log_file = album / "Album.log"
    log_file.write_text("", encoding="utf-8")
    return album, log_file


def test_cyanrip_rip_finish_fetches_and_applies_cover_art(
    teardown_threads, tmp_path: Path
) -> None:
    """cyanrip never fetches art (the GUI bypasses its MB lookup), so the
    GUI fetches the front cover itself and embeds + saves it."""
    # save_additional_art off so this stays focused on the front-cover fetch
    # (the back/booklet manifest fetch is covered in test_cover_art).
    window = teardown_threads(
        config=Config(cover_art="complete", save_additional_art=False)
    )
    album, log_file = _cover_album(tmp_path)
    fake_metaflac = _RecordingMetaflac()
    window._metaflac = fake_metaflac
    urls: list[str] = []

    def fake_fetch(url: str) -> bytes:
        urls.append(url)
        return _JPEG_BYTES

    window._cover_art_fetcher = fake_fetch
    window._current_release_id = "release-mbid"
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)

    assert urls == ["https://coverartarchive.org/release/release-mbid/front"]
    assert (album / "cover.jpg").read_bytes() == _JPEG_BYTES
    assert fake_metaflac.embedded == [album / "01 - Track.flac"]


def test_unknown_heal_rip_fetches_cover_art_when_release_is_known(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The no-network heal re-rips as --unknown (which fetches no art),
    but the GUI still knows the release — so it supplies the art too."""
    window = teardown_threads(config=Config(cover_art="embed"))
    monkeypatch.setattr(
        window,
        "run_unknown_post_processing",
        lambda out, picard, album=None, tracks=None: None,
    )
    album, log_file = _cover_album(tmp_path)
    fake_metaflac = _RecordingMetaflac()
    window._metaflac = fake_metaflac
    window._cover_art_fetcher = lambda url: _JPEG_BYTES
    window._current_release_id = "release-mbid"
    window._active_rip_params = _params(tmp_path, unknown=True)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)

    assert fake_metaflac.embedded == [album / "01 - Track.flac"]
    # "embed" mode: the image was a temp file for metaflac, not kept.
    assert not (album / "cover.jpg").exists()


def test_unidentified_disc_skips_cover_art(teardown_threads, tmp_path: Path) -> None:
    """No release ID (MusicBrainz never matched) → nothing to look up."""
    window = teardown_threads(config=Config(cover_art="complete"))
    window._current_release_id = ""
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, "")

    report_writer.writer().flush()  # the report write is off-thread now

    assert window._post_rip_thread is None


def test_cover_art_off_skips_the_fetch(teardown_threads, tmp_path: Path) -> None:
    window = teardown_threads(config=Config(cover_art=""))
    window._current_release_id = "release-mbid"
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, "")

    report_writer.writer().flush()  # the report write is off-thread now

    assert window._post_rip_thread is None


def test_cover_art_outcome_lands_in_the_log_view(teardown_threads) -> None:
    window = teardown_threads()
    window._on_cover_art_done(
        window._rip_generation, "Cover art: embedded in 14 track(s)."
    )
    assert "Cover art: embedded in 14 track(s)." in (
        window._rip_progress._log_view.toPlainText()
    )


def test_wavpack_output_keeps_folder_cover_even_in_embed_mode(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """WavPack can't carry an embedded cover, so the GUI must keep the folder
    cover.<ext> even in 'embed' mode (which normally deletes it after embedding
    in the FLAC). Otherwise a WavPack rip would have no visible cover anywhere."""
    _stub_transcode(monkeypatch, [])  # don't run real ffmpeg
    window = teardown_threads(config=Config(cover_art="embed", output_format="wavpack"))
    album, log_file = _cover_album(tmp_path)
    window._metaflac = _RecordingMetaflac()
    window._cover_art_fetcher = lambda url: _JPEG_BYTES
    window._current_release_id = "release-mbid"
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)

    # Folder cover kept — it IS the WavPack rip's cover (the .wv can't embed it).
    assert (album / "cover.jpg").read_bytes() == _JPEG_BYTES


def test_mp3_output_does_not_force_folder_cover(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """MP3 carries the embedded cover through the transcode (ID3 APIC), so the
    'embed' mode still deletes the temp folder image — no forced folder save."""
    _stub_transcode(monkeypatch, [])
    window = teardown_threads(config=Config(cover_art="embed", output_format="mp3"))
    album, log_file = _cover_album(tmp_path)
    window._metaflac = _RecordingMetaflac()
    window._cover_art_fetcher = lambda url: _JPEG_BYTES
    window._current_release_id = "release-mbid"
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now
    window._post_rip_thread.join(timeout=10)

    # MP3 embeds its own cover, so 'embed' mode behaves as before (no folder file).
    assert not (album / "cover.jpg").exists()


def test_an_extra_format_that_cannot_embed_keeps_the_folder_cover(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TASKS R216: an Opus copy ticked under Also make cannot hold a cover, so
    the folder cover.<ext> is kept even in 'embed' mode with FLAC output, as it
    is for a WavPack Output format. (The copies themselves are stubbed.)"""
    made: list[tuple[str, ...]] = []

    def no_copies(formats, masters, **_kw):  # type: ignore[no-untyped-def]
        made.append(tuple(formats))
        return ()

    monkeypatch.setattr("platterpus.extra_formats.make_extra_formats", no_copies)
    window = teardown_threads(
        config=Config(
            cover_art="embed",
            output_format="flac",
            extra_output_formats="opus",
            hdcd_check_after_rip=False,
            deemphasised_copy=False,
        )
    )
    album, log_file = _cover_album(tmp_path)
    window._metaflac = _RecordingMetaflac()
    window._cover_art_fetcher = lambda url: _JPEG_BYTES
    window._current_release_id = "release-mbid"
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)
    assert (album / "cover.jpg").read_bytes() == _JPEG_BYTES
    assert made == [("opus",)]  # the step was asked for the ticked format


# --- Post-rip CTDB verify (opt-in, KDD-14 Phase 1) -------------------------


class _FakeCtdbClient(CTDBClient):
    """Returns a canned lookup result without touching the network.

    Optionally blocks in lookup() on an Event, to simulate a verify still in
    flight (used by the close-safety test)."""

    def __init__(
        self, result: CtdbLookupResult, gate: threading.Event | None = None
    ) -> None:
        self._result = result
        self._gate = gate
        self.calls = 0

    def lookup(self, toc):  # type: ignore[no-untyped-def]
        self.calls += 1
        if self._gate is not None:
            self._gate.wait(10)
        return self._result


def test_ctdb_verify_skipped_when_disabled(teardown_threads, tmp_path: Path) -> None:
    # CTDB is on by default now (0.4.5), so disable it explicitly for this case.
    window = teardown_threads(config=Config(ctdb_verify_after_rip=False))
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, "")

    report_writer.writer().flush()  # the report write is off-thread now

    assert window._ctdb_thread is None  # no verify when the toggle is off


def test_ctdb_verify_skipped_on_failed_rip(teardown_threads, tmp_path: Path) -> None:
    window = teardown_threads(config=Config(ctdb_verify_after_rip=True))
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(False, "")  # rip failed → nothing to verify

    assert window._ctdb_thread is None


def test_ctdb_verify_runs_off_the_gui_thread(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With the toggle on, a successful rip kicks off the CTDB verify on a
    daemon thread (the lookup runs there, off the GUI thread). Fake client +
    stubbed sample probe → no network, no subprocess."""
    window = teardown_threads(config=Config(ctdb_verify_after_rip=True))
    client = _FakeCtdbClient(CtdbLookupResult())  # not in CTDB → no decode
    window._ctdb_client = client
    # Stub the metaflac sample probe so building the TOC never shells out.
    monkeypatch.setattr("platterpus.ctdb.decode.total_samples", lambda _p: 1000)

    album_dir = tmp_path / "Artist" / "Album"
    album_dir.mkdir(parents=True)
    (album_dir / "01 - Track.flac").write_bytes(b"flac")
    log_file = album_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now
    assert window._ctdb_thread is not None  # verify started off-thread
    window._ctdb_thread.join(timeout=10)

    # The lookup ran on the worker thread (the verdict is delivered to the GUI
    # thread via the queued ctdb_verify_done signal; rendering is covered by
    # test_on_ctdb_verified_renders_verdict, which drives the slot directly).
    assert client.calls == 1


# --- A partial rip is not looked up in CTDB (the 2026-09-28 Full run) ---------
#
# Five 2-of-14 rips filed "this disc is not in CTDB" with `gates.ctdb: "ran"`.
# The worker decides "partial" from the rip's parsed log and, for a build with no
# footer, the probe's track count. These pin that the GUI HANDS it both — read at
# launch, not when the daemon runs, by which time they can belong to the next rip.

#: Evidence moved off `main` (HR-2): named by its original path, read from its
#: fixture when a test runs, so a missing fixture fails that test, not the import.
_ROUND27_PARTIAL_LOG: str = "docs/handshake/artifactsround27/round27fullderivedmp3.log"


def _partial_album(tmp_path: Path, *, with_log: bool) -> tuple[Path, RipLog]:
    """The filed 2-of-14 rip's album: its real log, parsed, and zero-byte stand-ins
    for the two files it names (never audio — Critical rule #8)."""
    from platterpus import rip_files
    from platterpus.parsers.cyanrip_log import parse_cyanrip_log

    text = evidence(_ROUND27_PARTIAL_LOG).read_text(encoding="utf-8")
    parsed = parse_cyanrip_log(text)
    album = tmp_path / "album"
    album.mkdir()
    names = rip_files.declared_names(parsed)
    assert len(names) == 2  # floor: the real log names the two tracks it ripped
    for name in names:
        (album / name).write_bytes(b"")
    if with_log:
        (album / "Album.log").write_text(text, encoding="utf-8")
    return album, parsed


def _captured_ctdb_compute(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch, album: Path
) -> Any:
    """Launch the CTDB verify, but keep its `compute` instead of running it."""
    captured: list[Any] = []
    monkeypatch.setattr(
        window,
        "_launch_post_rip_daemon",
        lambda **kwargs: captured.append(kwargs["compute"]),
    )
    window._start_ctdb_verify(album, wait_for=None)
    assert len(captured) == 1
    return captured[0]


def test_the_ctdb_verify_is_handed_the_rips_log_as_it_was_at_launch(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No log on disk here, so the parsed log the finish handler holds is the only
    witness that the rip is 2 of 14 — and it is cleared before the work runs."""
    window = teardown_threads(config=Config(ctdb_verify_after_rip=True))
    client = _FakeCtdbClient(CtdbLookupResult())
    window._ctdb_client = client
    album, parsed = _partial_album(tmp_path, with_log=False)
    window._last_rip_log = parsed
    window._current_num_tracks = 0

    compute = _captured_ctdb_compute(window, monkeypatch, album)
    window._last_rip_log = None  # the window has moved on by the time it runs
    result = compute(lambda: True)

    assert client.calls == 0
    assert result.verdict is Verdict.NOT_WHOLE_DISC


def test_the_ctdb_verify_is_handed_the_probes_track_count_as_it_was_at_launch(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No log anywhere: the probe's `Disc tracks:` count is the only witness."""
    window = teardown_threads(config=Config(ctdb_verify_after_rip=True))
    client = _FakeCtdbClient(CtdbLookupResult())
    window._ctdb_client = client
    album, _parsed = _partial_album(tmp_path, with_log=False)
    window._last_rip_log = None
    window._current_num_tracks = 14

    compute = _captured_ctdb_compute(window, monkeypatch, album)
    window._current_num_tracks = 0  # a disc change before the daemon runs
    result = compute(lambda: True)

    assert client.calls == 0
    assert result.verdict is Verdict.NOT_WHOLE_DISC


def test_a_partial_rips_report_and_details_line_say_ctdb_did_not_run(
    teardown_threads,
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """End to end on the real daemon, signal, record and report writer: what the
    five filed reports got wrong, now read back from a report the window wrote."""
    window = teardown_threads(config=Config(ctdb_verify_after_rip=True))
    client = _FakeCtdbClient(CtdbLookupResult())  # would say "not in CTDB"
    window._ctdb_client = client
    album, parsed = _partial_album(tmp_path, with_log=True)
    log_file = album / "Album.log"
    window._last_rip_log = parsed
    window._last_rip_log_file = log_file
    window._capture_post_rip_record(parsed, log_file)
    window._last_rip_timing = None
    monkeypatch.setattr(window, "_build_rip_debug_log", lambda rip_window=None: None)

    window._start_ctdb_verify(album, wait_for=None)
    assert window._ctdb_thread is not None
    window._ctdb_thread.join(timeout=10)
    qapp.processEvents()  # deliver the queued ctdb_verify_done
    window._flush_rip_report(wait=True)

    report = json.loads((album / "Album.platterpus.json").read_text(encoding="utf-8"))
    assert client.calls == 0
    assert report["ctdb"]["verdict"] == Verdict.NOT_WHOLE_DISC.value
    assert report["ctdb"]["trustworthy"] is None
    assert "2 of the disc's 14 tracks" in report["ctdb"]["message"]
    assert report["verification"]["gates"]["ctdb"] == rip_report.NOT_WHOLE_DISC_GATE
    shown = window._rip_progress._ctdb_label.text()
    assert "not run" in shown and "database" not in shown


# --- Post-rip FLAC encode-verify (opt-in, default on) ----------------------


def test_flac_verify_skipped_when_disabled(teardown_threads, tmp_path: Path) -> None:
    window = teardown_threads(config=Config(verify_flac_after_rip=False))
    window._backend.self_verifies = False  # would otherwise be eligible
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, "")

    report_writer.writer().flush()  # the report write is off-thread now

    assert window._flac_verify_thread is None


def test_flac_verify_skipped_for_self_verifying_backend(
    teardown_threads, tmp_path: Path
) -> None:
    # The default fake backend claims to self-verify → no redundant check
    # even with the toggle on.
    window = teardown_threads(config=Config(verify_flac_after_rip=True))
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, "")

    report_writer.writer().flush()  # the report write is off-thread now

    assert window._flac_verify_thread is None


def test_flac_verify_runs_for_non_self_verifying_backend(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A backend that doesn't self-verify (cyanrip) + toggle on → the post-rip
    FLAC verify runs off the GUI thread. The verifier is stubbed (no real flac)."""
    from platterpus.adapters.flac_verify import FlacVerifyResult

    window = teardown_threads(config=Config(verify_flac_after_rip=True))
    window._backend.self_verifies = False
    calls: list[Path] = []

    # Mirrors the real `verify_rip_dir` signature INCLUDING `still_current`.
    # Without it the stub raised TypeError, the launcher's broad `except`
    # recorded that as 'the check crashed', and this test failed with an empty
    # call list rather than naming the mismatch — the stub being kinder (or
    # here, narrower) than the product.
    def fake_verify(
        rip_dir: Path,
        *,
        wait_for: object = None,
        still_current: object = None,
        verifier: object = None,  # the counted check (TASKS R263)
    ) -> FlacVerifyResult:
        calls.append(rip_dir)
        return FlacVerifyResult(checked=2)

    monkeypatch.setattr("platterpus.ui.main_window_rip.verify_flac_dir", fake_verify)

    album_dir = tmp_path / "Artist" / "Album"
    album_dir.mkdir(parents=True)
    log_file = album_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now
    assert window._flac_verify_thread is not None  # started off-thread
    window._flac_verify_thread.join(timeout=10)
    assert calls == [album_dir]  # verified the album folder the rip wrote


def test_rip_report_accumulates_verify_results_and_checksums(
    teardown_threads, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each async post-rip result (FLAC verify, checksums, …) arrives separately
    and schedules a debounced re-write; because every write passes ALL
    accumulated results, the coalesced .platterpus.json holds every one
    regardless of order once flushed."""
    import json as _json

    from platterpus.adapters.flac_verify import FlacVerifyResult

    window = teardown_threads()
    log_file = tmp_path / "Album.log"
    log_file.write_text("log", encoding="utf-8")
    window._last_rip_log = RipLog(tracks=())
    window._last_rip_log_file = log_file
    window._capture_post_rip_record(window._last_rip_log, window._last_rip_log_file)
    window._last_rip_timing = None
    # Skip the session-log machinery — not what this test is about.
    monkeypatch.setattr(window, "_build_rip_debug_log", lambda rip_window=None: None)

    # Arrive out of order: checksums first, then FLAC verify. Each async result
    # schedules a coalesced write on the debounce timer; flush it (as window
    # close does) to serialize the accumulated state now, without a real wait.
    window._on_checksums_done(
        window._rip_generation, {"01 - A.flac": "deadbeef", "01 - A.mp3": "cafe"}
    )
    window._on_flac_verified(window._rip_generation, FlacVerifyResult(checked=3))
    window._flush_rip_report(wait=True)

    report = _json.loads((tmp_path / "Album.platterpus.json").read_text())
    # Compared to the constant, not a literal: these two tests care that the
    # window writes *the current* schema, and a bump should touch the one
    # deliberate pin in test_rip_report.py, not every test that reads a report.
    from platterpus.rip_report import REPORT_SCHEMA_VERSION

    assert report["schema_version"] == REPORT_SCHEMA_VERSION
    assert report["checksums"] == {"01 - A.flac": "deadbeef", "01 - A.mp3": "cafe"}
    assert report["verification"]["flac_integrity"]["checked"] == 3
    assert report["verification"]["flac_integrity"]["ok"] is True


def test_async_rip_report_rewrites_are_debounced_into_one_write(
    teardown_threads, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A burst of post-rip results (checksums + FLAC-verify + transcode) arms the
    debounce timer and coalesces to a SINGLE serialization on flush — not one
    write per result (the old ~5×/rip behaviour)."""
    from platterpus import rip_report as rr
    from platterpus.adapters.flac_verify import FlacVerifyResult
    from platterpus.adapters.transcode import TranscodeResult

    window = teardown_threads()
    log_file = tmp_path / "Album.log"
    log_file.write_text("log", encoding="utf-8")
    window._last_rip_log = RipLog(tracks=())
    window._last_rip_log_file = log_file
    window._capture_post_rip_record(window._last_rip_log, window._last_rip_log_file)
    window._last_rip_timing = None
    monkeypatch.setattr(window, "_build_rip_debug_log", lambda rip_window=None: None)

    writes: list[int] = []
    monkeypatch.setattr(rr, "write_report", lambda *a, **k: writes.append(1))

    window._on_checksums_done(window._rip_generation, {"01 - A.flac": "deadbeef"})
    window._on_flac_verified(window._rip_generation, FlacVerifyResult(checked=1))
    window._on_transcoded(window._rip_generation, TranscodeResult(transcoded=1))

    # All three coalesced onto the single-shot timer: it's armed, nothing written.
    assert window._rip_report_timer.isActive()
    assert writes == []
    # Flush (what window-close does) → exactly one write for the whole burst.
    window._flush_rip_report(wait=True)
    assert writes == [1]
    assert not window._rip_report_timer.isActive()


def test_successful_rip_starts_checksum_thread(
    teardown_threads, tmp_path: Path
) -> None:
    # Every successful rip fingerprints its files (all formats), off-thread.
    album_dir = tmp_path / "Artist" / "Album"
    album_dir.mkdir(parents=True)
    (album_dir / "01 - A.flac").write_bytes(b"audio")
    log_file = album_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")
    window = teardown_threads()
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now

    assert window._checksums_thread is not None
    window._checksums_thread.join(timeout=10)
    # The digest lands on the GUI thread via the queued checksums_done signal;
    # pump the event loop so it's delivered before we assert.
    from PySide6.QtWidgets import QApplication

    for _ in range(50):
        QApplication.processEvents()
        if window._post_rip_record().checksums:
            break
    import hashlib

    assert (
        window._post_rip_record().checksums["01 - A.flac"]
        == hashlib.sha256(b"audio").hexdigest()
    )


def test_on_flac_verified_surfaces_failure_loudly(teardown_threads) -> None:
    """The slot (GUI thread) hijacks the status line for a FAILURE but leaves it
    alone on a clean pass (which only notes the result in the log view)."""
    from platterpus.adapters.flac_verify import FlacVerifyResult

    window = teardown_threads()
    lines: list[str] = []
    window._rip_progress.append_log_line = lines.append  # type: ignore[method-assign]

    window._on_flac_verified(
        window._rip_generation,
        FlacVerifyResult(checked=2, failures=(Path("02 - Bad.flac"),)),
    )
    assert "FAILED" in window._rip_progress._status_label.text()
    assert any("FAILED" in line for line in lines)

    window._rip_progress.set_status("Done.")
    window._on_flac_verified(window._rip_generation, FlacVerifyResult(checked=2))
    assert window._rip_progress._status_label.text().endswith(
        "Done."
    )  # clean pass is quiet
    assert any("decode cleanly" in line for line in lines)


def test_report_records_v7_process_blocks(teardown_threads, tmp_path: Path) -> None:
    """v7 (0.4.10): the report records the PROCESS outcome, the asked-for
    settings (incl. the effective read offset), disc provenance, the runtime
    environment, and a build fingerprint — all snapshotted at finish, so a
    debounced re-write can't lose them."""
    import json as _json

    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            drive_setup_prompted=True,
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
            cover_art="",  # no post-rip cover-art thread — keep the test hermetic
            override_read_offset=True,
            read_offset=667,
        )
    )
    window._current_release_id = "release-xyz"
    # A launch-time dependency probe is stashed by _on_dependency_check_done; the
    # report's environment.dependencies reads it (it never re-probes on the GUI
    # thread — that enters the container and would freeze the window).
    from types import SimpleNamespace as _NS

    from platterpus.deps.manager import DependencyReport

    window._last_dependency_report = DependencyReport(
        ok=[_NS(dep_id="cyanrip")],
        ok_versions={"cyanrip": (0, 9, 3)},
        ok_probes={"cyanrip": _NS(location="/home/u/.local/bin/cyanrip")},
        measured_at="2026-09-24T17:00:00+00:00",
    )
    album_dir = tmp_path / "Artist" / "Album"
    album_dir.mkdir(parents=True)
    log_file = album_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=tmp_path,
        track_template="t",
        unknown=False,
        read_offset_override=667,
    )

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now

    report = _json.loads((album_dir / "Album.platterpus.json").read_text())
    # Compared to the constant, not a literal: these two tests care that the
    # window writes *the current* schema, and a bump should touch the one
    # deliberate pin in test_rip_report.py, not every test that reads a report.
    from platterpus.rip_report import REPORT_SCHEMA_VERSION

    assert report["schema_version"] == REPORT_SCHEMA_VERSION
    assert report["outcome"]["status"] == "success"
    assert report["settings"]["read_offset"] == {
        "configured": 667,
        "applied": True,
        "effective": 667,
    }
    # v34: no disc was scanned in this fixture, so there is no lookup ID and the
    # comparison is `not_determined` — said, and not a pass.
    identity = report["disc"].pop("identity_check")
    assert identity["status"] == "not_determined", identity
    assert report["disc"] == {
        "unknown": False,
        # v49 (R206): read at Start by `_start_rip_worker`, which this fixture
        # does not run, so the record holds no answer: null, not false.
        "tags_from_cd_text": None,
        # v50 (R207): also read at Start, so null here for the same reason.
        "release_found_by": None,
        "musicbrainz_release_id": "release-xyz",
        "lookup_disc_id": None,
        "catalog_number": None,
        "barcode": None,
        "label": None,
        # Which medium of a multi-disc release these tags came from, and how we
        # decided. All null/False here: this fixture rips without a fetched
        # release detail, so there was no medium to resolve — which is the
        # honest answer, not a claim that it resolved to disc 1.
        "medium_basis": None,
        "medium_detail": None,
        "medium_undetermined": False,
        # v28 (D14): a positive "nothing was replaced", not an absent key.
        "tag_control_characters_replaced": [],
        # v29 (D16): filled in when the EAC-layout log is written.
        "eac_log_signature_lines_defused": [],
        # v35 (R20): this fixture's worker read no -j record, and the block says
        # so rather than listing no tracks as if there were none to compare.
        "isrc_provenance": {
            "describes": "album pass",
            "state": "not_read",
            "detail": None,
            "tracks": [],
            "rows_not_read": 0,
            "prefer_disc_isrc_sent": None,
        },
        # v39 (R44): the same reading, the same "not read"; the note rides with
        # the block so an empty list is never read as a verified track.
        "error_positions": {
            "describes": "album pass",
            "state": "not_read",
            "detail": None,
            "note": NOTE,
            "tracks": [],
            "rows_not_read": 0,
        },
        # v44 (`.30`'s `/13`): what the drive declares, from the same reading;
        # null replies and a null `declared_state`, since no record was read.
        "drive_declared": {
            "describes": "album pass",
            "state": "not_read",
            "detail": None,
            "declared_state": None,
            "note": DRIVE_DECLARED_NOTE,
            "inquiry": None,
            "configuration": None,
            "cd_read_feature": None,
            "mode_sense_all_pages": None,
            "mode_sense_not_kept": 0,
            "vendor_settings": None,
        },
        # v58 (`.40`'s `/18`): the system that read it, from the same reading.
        "ripper_system": {
            "describes": "album pass",
            "state": "not_read",
            "detail": None,
            "system_state": None,
            "os": None,
            "release": None,
            "machine": None,
            "libcdio": None,
            "libcdio_paranoia": None,
        },
    }
    assert report["environment"]["install_channel"] in {"appimage", "pipx", "source"}
    assert report["environment"]["dependencies"]["cyanrip"] == {
        "present": True,
        "version": "0.9.3",
        "location": "/home/u/.local/bin/cyanrip",
        "min_version_met": True,
    }
    # v27: and WHEN those versions were measured, off the same probe.
    assert (
        report["environment"]["dependencies_measured_at"] == "2026-09-24T17:00:00+00:00"
    )
    assert report["generator"]["build_fingerprint"] == "source"
    # A disabled check is explicitly labelled, not an ambiguous null.
    assert report["verification"]["gates"]["ctdb"] == "disabled"


def test_failed_rip_with_no_log_writes_minimal_failure_report(
    teardown_threads, tmp_path: Path
) -> None:
    """Regression (0.4.10): a hard failure that produced NO log used to write no
    report at all — the most-broken rips were the least diagnosable. Now a
    minimal report lands beside the intended output dir with the failure."""
    import json as _json

    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads(
        config=Config(host_setup_prompted=True, drive_setup_prompted=True)
    )
    out_dir = tmp_path / "music"
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=out_dir,
        track_template="t",
        unknown=False,
    )
    window._last_rip_error = "cyanrip: could not open device /dev/sr0"

    window._on_rip_finished(False, "")  # hard failure, no log written
    assert report_writer.writer().flush(), "report write timed out"  # R403: off-thread

    report_path = out_dir / "platterpus-rip-failure.platterpus.json"
    assert report_path.is_file()
    report = _json.loads(report_path.read_text())
    assert report["outcome"]["status"] == "failed"
    assert "could not open device" in report["outcome"]["failure_hint"]
    assert any(i["code"] == "rip_failed" for i in report["issues"])


def test_a_failed_starts_report_names_the_drive_and_the_system(
    teardown_threads, tmp_path: Path
) -> None:
    """The fork's round 47 lap 1 S8 and S13: `.40`'s record names the drive where
    the run failed before the disc was set up. The report of that rip, which left
    no log, carries what the drive answered and which system read it."""
    import json as _json

    from platterpus import isrc_provenance
    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads(
        config=Config(host_setup_prompted=True, drive_setup_prompted=True)
    )
    out_dir = tmp_path / "music"
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=out_dir,
        track_template="t",
        unknown=False,
    )
    window._last_rip_error = "Unable to open device!"
    record = {
        "schema": "cyanrip-diagnostics/18",
        "rip": None,
        "system": dict.fromkeys(("os", "release", "machine"), "Linux")
        | {"libcdio": "2.1.0", "libcdio_paranoia": None},
        "drive_declared": {
            "inquiry": {
                "answered": True,
                "length": 2,
                "truncated": False,
                "bytes": "0580",
            }
        },
    }
    window._rip_worker = SimpleNamespace(
        isrc_reading=isrc_provenance.parse_isrcs(_json.dumps(record)),
        needs_unknown_retry=False,
        failure_hint="",
    )

    window._on_rip_finished(False, "")
    assert report_writer.writer().flush(), "report write timed out"

    report = _json.loads(
        (out_dir / "platterpus-rip-failure.platterpus.json").read_text()
    )
    assert report["disc"]["ripper_system"]["system_state"] == "read"
    assert report["disc"]["ripper_system"]["libcdio"] == "2.1.0"
    assert report["disc"]["drive_declared"]["inquiry"]["bytes"] == "0580"


def test_a_rip_cancelled_with_no_log_writes_a_report_that_says_cancelled(
    teardown_threads, tmp_path: Path
) -> None:
    """Reversed on 2026-12-21 (TASKS R403, KDD-53). This said a cancel with no log
    is not a failure, so it should leave no report. But a drive that hangs before
    cyanrip opens its log is cancelled by the person at it, and then the bundle
    they send held nothing about the rip. The report is written, and it says the
    rip was cancelled, not that it failed."""
    import json as _json

    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads(
        config=Config(host_setup_prompted=True, drive_setup_prompted=True)
    )
    out_dir = tmp_path / "music"
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=out_dir,
        track_template="t",
        unknown=False,
    )
    window._rip_cancelled = True

    window._on_rip_finished(False, "")

    assert report_writer.writer().flush(), "report write timed out"

    report = _json.loads(
        (out_dir / "platterpus-rip-failure.platterpus.json").read_text("utf-8")
    )
    assert report["outcome"]["status"] == "cancelled"


# --- Post-rip FLAC re-compress: removed 2026-10-07 --------------------------


def test_the_window_has_no_re_compress_step_signal_or_slot(teardown_threads) -> None:
    """The "Re-compress FLACs" setting was removed with the step it switched on.

    cyanrip already writes FLAC at maximum compression, so the post-rip `flac -8`
    re-encode could never run. Checked on the real window, because the signal,
    its slot and the record field were the three places a half-removal would
    leave a result with nowhere true to land.
    """
    window = teardown_threads()
    assert not hasattr(window, "flac_recompress_done")
    assert not hasattr(window, "_on_flac_recompressed")
    record = window._open_post_rip_record()
    assert not hasattr(record, "recompress")
    # Floor: the siblings that replaced none of this are still there, so the
    # three absences above are about the removed step and not a broken window.
    assert hasattr(window, "transcode_done") and hasattr(record, "transcode")


# --- Post-rip transcode (non-FLAC output format) --------------------------


def _stub_transcode(monkeypatch: pytest.MonkeyPatch, sink: list[dict]):
    """Replace the real transcode with a recorder; return its result."""
    from platterpus.adapters.transcode import TranscodeResult

    def fake(paths, *, fmt, mp3_vbr_quality=0, **_kw) -> TranscodeResult:
        sink.append({"paths": list(paths), "fmt": fmt, "q": mp3_vbr_quality})
        return TranscodeResult(transcoded=len(list(paths)))

    monkeypatch.setattr("platterpus.ui.main_window_rip.transcode_files", fake)


def test_transcode_skipped_for_flac_output(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Default output_format == "flac" → the rip IS the deliverable, no transcode.
    calls: list[dict] = []
    _stub_transcode(monkeypatch, calls)
    window = teardown_threads(config=Config(output_format="flac"))
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, "")

    report_writer.writer().flush()  # the report write is off-thread now
    if window._post_rip_thread is not None:
        window._post_rip_thread.join(timeout=10)

    assert calls == []


def test_transcode_runs_for_nonflac_output(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A non-FLAC output format → transcode runs on the post-rip thread over the
    FLACs the rip wrote (transcode is stubbed; no real ffmpeg runs)."""
    calls: list[dict] = []
    _stub_transcode(monkeypatch, calls)
    window = teardown_threads(config=Config(output_format="wavpack", mp3_vbr_quality=0))

    album_dir = tmp_path / "Artist" / "Album"
    album_dir.mkdir(parents=True)
    (album_dir / "02 - B.flac").write_bytes(b"")
    (album_dir / "01 - A.flac").write_bytes(b"")
    log_file = album_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now
    assert window._post_rip_thread is not None  # folded into post-rip processing
    window._post_rip_thread.join(timeout=10)

    assert len(calls) == 1
    assert calls[0]["fmt"] == "wavpack"
    assert [p.name for p in calls[0]["paths"]] == ["01 - A.flac", "02 - B.flac"]


def test_transcode_passes_mp3_quality(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[dict] = []
    _stub_transcode(monkeypatch, calls)
    window = teardown_threads(config=Config(output_format="mp3", mp3_vbr_quality=0))

    album_dir = tmp_path / "Artist" / "Album"
    album_dir.mkdir(parents=True)
    (album_dir / "01 - A.flac").write_bytes(b"")
    log_file = album_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now
    window._post_rip_thread.join(timeout=10)

    assert calls[0]["fmt"] == "mp3" and calls[0]["q"] == 0


def test_on_transcoded_logs_outcome(teardown_threads) -> None:
    """The slot (GUI thread) notes the count on success, the failed files on a
    partial failure, and a skip on a couldn't-run — none alarming (the FLAC
    master is always kept), so the status line is never hijacked."""
    from platterpus.adapters.transcode import TranscodeResult

    window = teardown_threads()
    lines: list[str] = []
    window._rip_progress.append_log_line = lines.append  # type: ignore[method-assign]
    window._rip_progress.set_status("Done.")

    window._on_transcoded(window._rip_generation, TranscodeResult(transcoded=3))
    assert any("3 file(s) written" in line for line in lines)

    window._on_transcoded(
        window._rip_generation,
        TranscodeResult(transcoded=1, failures=(Path("02 - Bad.flac"),)),
    )
    assert any("failed" in line and "02 - Bad.flac" in line for line in lines)

    window._on_transcoded(
        window._rip_generation, TranscodeResult(error="'ffmpeg' not found")
    )
    assert any("skipped" in line and "FLAC master kept" in line for line in lines)

    assert window._rip_progress._status_label.text().endswith("Done.")


# --- The step after the format copy: HDCD, de-emphasised copy, image ----------


def test_the_extras_step_runs_after_the_transcode_and_reaches_the_record(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, qapp
) -> None:
    """TASKS R201-R203: the step reads the FINAL FLACs, so it runs after the
    format copy on the same thread, over this rip's files only, with the plan
    frozen at the finish; its result lands on the album's own record."""
    from platterpus import derived_extras
    from platterpus.adapters.transcode import TranscodeResult
    from platterpus.ui import main_window_rip as mwr

    album, log_file = _album_with_leftovers(tmp_path)
    order: list[str] = []
    seen: dict[str, object] = {}
    result = derived_extras.ExtrasResult(failed="")

    def fake_transcode(files, **_kw):
        order.append("transcode")
        return TranscodeResult(transcoded=2)

    def fake_extras(plan, masters, rip_log, log_path, **_kw):
        order.append("extras")
        seen.update(plan=plan, masters=[p.name for p in masters], log=log_path)
        return result

    monkeypatch.setattr(mwr, "transcode_files", fake_transcode)
    monkeypatch.setattr(derived_extras, "run_extras_guarded", fake_extras)
    window = teardown_threads()
    plan = derived_extras.ExtrasPlan(disc_image="separate")

    window._start_post_rip_processing(
        album,
        tag=False,
        launch_picard=False,
        release_id="",
        embed=False,
        save_file=False,
        rip_log=_parsed_log(log_file),
        transcode_fmt="mp3",
        extras_plan=plan,
        log_file=log_file,
    )
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)
    qapp.processEvents()

    assert order == ["transcode", "extras"]
    assert seen == {"plan": plan, "masters": list(_THIS_RIP), "log": log_file}
    assert window._post_rip_record().derived_extras is result


def test_no_plan_means_no_extras_step(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from platterpus import derived_extras

    album, log_file = _album_with_leftovers(tmp_path)
    calls: list[object] = []
    monkeypatch.setattr(
        derived_extras, "run_extras_guarded", lambda *a, **k: calls.append(a)
    )
    window = teardown_threads()
    _run_post_rip(
        window,
        album,
        log_file,
        extras_plan=derived_extras.ExtrasPlan(hdcd=False, deemphasised_copy=False),
    )
    assert calls == []


def test_on_derived_extras_done_logs_each_line_for_the_album_on_screen(
    teardown_threads,
) -> None:
    from platterpus import derived_extras
    from platterpus.adapters.hdcd_detect import HdcdReport

    window = teardown_threads()
    lines: list[str] = []
    window._rip_progress.append_log_line = lines.append  # type: ignore[method-assign]
    result = derived_extras.ExtrasResult(hdcd=HdcdReport(error="ffmpeg: not found"))

    window._on_derived_extras_done(window._rip_generation, result)
    assert lines == ["⚠ HDCD: not determined (ffmpeg: not found)."]
    assert window._post_rip_record().derived_extras is result

    lines.clear()
    window._on_derived_extras_done(window._rip_generation - 1, result)
    assert lines == []  # another album's: recorded there, not shown here


def test_file_check_unsure_positions_opens_on_the_last_rip_s_report(
    teardown_threads, qapp, tmp_path: Path
) -> None:
    """TASKS R205: the entry exists (File → Check unsure positions… since TASKS
    R348) and opens the list on the album just ripped (read off the GUI thread),
    with no report to pick by hand. One window: asking again raises it."""
    from platterpus.ui.unsure_positions_dialog import UnsurePositionsDialog

    window = teardown_threads()
    file_menu = next(
        a.menu() for a in window.menuBar().actions() if a.text() == "&File"
    )
    assert "Check &unsure positions…" in [a.text() for a in file_menu.actions()]
    window._open_post_rip_record().log_file = tmp_path / "Album.log"

    dialog = window.open_unsure_positions()
    assert isinstance(dialog, UnsurePositionsDialog)
    for thread in dialog._threads:
        thread.join(timeout=10)
    qapp.processEvents()
    # The file does not exist here, so the list says it could not be read: the
    # point is that it was the last rip's report it tried.
    assert "Album.platterpus.json" in dialog._summary.text()
    assert window.open_unsure_positions() is dialog, "a second window opened"
    dialog.close()


def test_the_rip_s_emphasis_handling_is_read_off_its_argv(teardown_threads) -> None:
    """The de-emphasised copy is made only when the rip KEPT the emphasis."""
    from types import SimpleNamespace

    from platterpus import cue_emphasis

    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        ripper_argv=["cyanrip", "-W", "-N"], ripper_argv_first_pass=()
    )
    assert window._rip_emphasis_handling() == cue_emphasis.KEPT
    window._rip_worker = SimpleNamespace(
        ripper_argv=["cyanrip", "-W", "-E"], ripper_argv_first_pass=()
    )
    assert window._rip_emphasis_handling() == cue_emphasis.REMOVED
    window._rip_worker = None
    assert window._rip_emphasis_handling() == cue_emphasis.NOT_DETERMINED


def test_nonflac_rip_starts_derived_verify(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A non-FLAC output → after the transcode, the derived files are verified
    on their own daemon thread (waiting on the transcode thread first)."""
    started: list[tuple] = []
    window = teardown_threads(config=Config(output_format="mp3"))
    monkeypatch.setattr(
        window,
        "_start_derived_verify",
        lambda rip_dir, fmt, wait_for: started.append((rip_dir, fmt)),
    )
    album_dir = tmp_path / "Artist" / "Album"
    album_dir.mkdir(parents=True)
    (album_dir / "01 - A.flac").write_bytes(b"")
    log_file = album_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now
    if window._post_rip_thread is not None:
        window._post_rip_thread.join(timeout=10)

    assert started == [(album_dir, "mp3")]


def test_flac_only_rip_does_not_start_derived_verify(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # FLAC output → nothing is derived, so there's nothing to verify.
    started: list = []
    window = teardown_threads(config=Config(output_format="flac"))
    monkeypatch.setattr(
        window, "_start_derived_verify", lambda *a, **k: started.append(a)
    )
    window._active_rip_params = _params(tmp_path, unknown=False)
    window._on_rip_finished(True, "")
    report_writer.writer().flush()  # the report write is off-thread now
    if window._post_rip_thread is not None:
        window._post_rip_thread.join(timeout=10)
    assert started == []


def test_on_derived_verified_records_and_reports(
    teardown_threads, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = teardown_threads()
    log_file = tmp_path / "Album.log"
    log_file.write_text("log", encoding="utf-8")
    window._last_rip_log = RipLog(tracks=())
    window._last_rip_log_file = log_file
    window._capture_post_rip_record(window._last_rip_log, window._last_rip_log_file)
    window._last_rip_timing = None
    monkeypatch.setattr(window, "_build_rip_debug_log", lambda rip_window=None: None)

    window._on_derived_verified(
        window._rip_generation,
        DerivedVerifyResult(fmt="wavpack", lossless=True, checked=2, expected=2),
    )
    window._flush_rip_report(wait=True)

    import json as _json

    report = _json.loads((tmp_path / "Album.platterpus.json").read_text())
    dv = report["verification"]["derived"]
    assert dv["format"] == "wavpack" and dv["ok"] is True and dv["lossless"] is True


def test_on_derived_verified_lossless_mismatch_is_loud(teardown_threads) -> None:
    """A lossless (WavPack/WAV) file that isn't bit-identical to the master is a
    real defect → the status line is hijacked to say so."""
    window = teardown_threads()
    lines: list[str] = []
    window._rip_progress.append_log_line = lines.append  # type: ignore[method-assign]

    window._on_derived_verified(
        window._rip_generation,
        DerivedVerifyResult(
            fmt="wav",
            lossless=True,
            checked=2,
            expected=2,
            mismatches=(Path("02 - B.wav"),),
        ),
    )
    assert any("NOT bit-identical" in line and "02 - B.wav" in line for line in lines)
    assert "NOT bit-identical" in window._rip_progress._status_label.text()


def test_read_speed_summary_notes_escalation_in_results(teardown_threads) -> None:
    from platterpus.read_speed_ladder import SpeedAttempt

    window = teardown_threads()
    lines: list[str] = []
    window._rip_progress.append_log_line = lines.append  # type: ignore[method-assign]
    # Disc needed a slower re-read, then read clean.
    window._last_speed_attempts = [
        SpeedAttempt(1, 0, 0, clean=False),
        SpeedAttempt(2, 8, 0, clean=True),
    ]
    window._append_read_speed_summary()
    assert any("needed a slower re-read" in line and "8×" in line for line in lines)


def test_read_speed_summary_loud_when_unresolved(teardown_threads) -> None:
    from platterpus.read_speed_ladder import SpeedAttempt

    window = teardown_threads()
    lines: list[str] = []
    window._rip_progress.append_log_line = lines.append  # type: ignore[method-assign]
    window._last_speed_attempts = [
        SpeedAttempt(1, 0, 0, clean=False),
        SpeedAttempt(2, 2, 3, clean=False),
    ]
    window._append_read_speed_summary()
    assert any("still had read errors" in line for line in lines)
    assert "still had read errors" in window._rip_progress._status_label.text()


@pytest.mark.parametrize("clean", [True, False])
def test_read_speed_summary_never_says_slower_of_a_drive_that_was_not(
    teardown_threads, clean: bool
) -> None:
    """TASKS R456: the disc was read again, and not slower, and the window says both."""
    from platterpus.read_speed_ladder import SpeedAttempt

    window = teardown_threads()
    lines: list[str] = []
    window._rip_progress.append_log_line = lines.append  # type: ignore[method-assign]
    held = "asked for 8×, and the drive read no slower (3.0× before, 3.0× now)"
    window._last_speed_attempts = [
        SpeedAttempt(1, 0, 0, clean=False),
        SpeedAttempt(2, 8, 0, clean=False, slowed=False, speed_lock=held),
        SpeedAttempt(3, 0, 2, clean=clean, speed_lock=held),
    ]
    window._append_read_speed_summary()
    said = [line for line in lines if "Read-speed ladder" in line]
    assert len(said) == 1 and f"without slowing down ({held})" in said[0], lines
    assert "slower re-read" not in said[0] and "slowing to" not in said[0]
    assert ("still had read errors" in said[0]) is not clean


def test_read_speed_summary_says_slower_of_a_drive_that_was_until_its_floor(
    teardown_threads,
) -> None:
    """TASKS R480: it obeyed 8x and ignored 4x, and the window said "without slowing"."""
    from platterpus.read_speed_ladder import SpeedAttempt

    window = teardown_threads()
    lines: list[str] = []
    window._rip_progress.append_log_line = lines.append  # type: ignore[method-assign]
    held = "asked for 4×, and the drive read no slower (7.7× before, 7.7× now)"
    window._last_speed_attempts = [
        SpeedAttempt(1, 0, 0, clean=False),
        SpeedAttempt(2, 8, 0, clean=False, slowed=True),
        SpeedAttempt(3, 4, 0, clean=False, slowed=False, speed_lock=held),
        SpeedAttempt(4, 8, 2, clean=True, speed_lock=held),
    ]
    window._append_read_speed_summary()
    said = [line for line in lines if "Read-speed ladder" in line]
    assert len(said) == 1 and "slower re-read (down to 8×, its slowest)" in said[0]
    assert "without slowing" not in said[0]


def test_read_speed_summary_silent_on_clean_single_pass(teardown_threads) -> None:
    from platterpus.read_speed_ladder import SpeedAttempt

    window = teardown_threads()
    lines: list[str] = []
    window._rip_progress.append_log_line = lines.append  # type: ignore[method-assign]
    # A clean single-pass rip says nothing (no clutter).
    window._last_speed_attempts = [SpeedAttempt(1, 0, 0, clean=True)]
    window._append_read_speed_summary()
    assert lines == []


def test_read_speed_summary_flags_track_still_unstable_after_autofix(
    teardown_threads,
) -> None:
    """A track the auto-fix couldn't rescue (re-ripped, still didn't converge)
    must surface a loud caveat naming the track."""
    from platterpus.read_speed_ladder import SpeedAttempt

    window = teardown_threads()
    lines: list[str] = []
    window._rip_progress.append_log_line = lines.append  # type: ignore[method-assign]
    window._last_speed_attempts = [SpeedAttempt(1, 0, 2, clean=True)]
    window._last_unstable_tracks = [3]
    window._last_retried_tracks = [
        {"track": 3, "reripped_z": 3, "converged": False, "replaced": False}
    ]
    window._append_read_speed_summary()
    assert any("Read stability" in line and "track 3" in line for line in lines)
    assert "Read stability" in window._rip_progress._status_label.text()


def test_read_speed_summary_reports_auto_fixed_track(teardown_threads) -> None:
    """An unstable track the auto-fix rescued is reported plainly as a win — and
    it's NOT also flagged as a caveat (it's off the unstable list)."""
    from platterpus.read_speed_ladder import SpeedAttempt

    window = teardown_threads()
    lines: list[str] = []
    window._rip_progress.append_log_line = lines.append  # type: ignore[method-assign]
    window._last_speed_attempts = [SpeedAttempt(1, 0, 2, clean=True)]
    window._last_unstable_tracks = []  # rescued → nothing left unstable
    window._last_retried_tracks = [
        {"track": 3, "reripped_z": 3, "converged": True, "replaced": True}
    ]
    window._append_read_speed_summary()
    assert any("Auto-fix" in line and "track 3" in line for line in lines)
    assert not any("Read stability" in line for line in lines)  # no caveat


def test_on_derived_verified_mp3_states_decode_clean_not_bit_identity(
    teardown_threads,
) -> None:
    window = teardown_threads()
    lines: list[str] = []
    window._rip_progress.append_log_line = lines.append  # type: ignore[method-assign]
    window._rip_progress.set_status("Done.")

    window._on_derived_verified(
        window._rip_generation,
        DerivedVerifyResult(fmt="mp3", lossless=False, checked=3, expected=3),
    )
    # Honest wording: decode-clean, explicitly NOT bit-identity; not alarming so
    # the status line is untouched.
    assert any(
        "decode cleanly" in line and "not bit-identity" in line for line in lines
    )
    assert window._rip_progress._status_label.text().endswith("Done.")


def test_window_closes_during_ctdb_verify_without_blocking(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Closing the window mid-verify must not block or crash: the verify is a
    daemon thread, so closeEvent neither joins it nor destroys a running
    QThread (the §3.2 abort). Regression for the v0.2.7 close-safety bug."""
    window = teardown_threads(config=Config(ctdb_verify_after_rip=True))
    gate = threading.Event()
    client = _FakeCtdbClient(
        CtdbLookupResult(), gate=gate
    )  # blocks in lookup() until released
    window._ctdb_client = client
    monkeypatch.setattr("platterpus.ctdb.decode.total_samples", lambda _p: 1000)

    album_dir = tmp_path / "Artist" / "Album"
    album_dir.mkdir(parents=True)
    (album_dir / "01 - Track.flac").write_bytes(b"flac")
    log_file = album_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now
    verify_thread = window._ctdb_thread
    assert verify_thread is not None

    # The verify is wedged in lookup(); closing must return promptly (had it
    # joined the thread, this would hang until the 10s gate timeout).
    from PySide6.QtGui import QCloseEvent

    window.closeEvent(QCloseEvent())
    assert verify_thread.is_alive()  # close didn't wait on the verify

    gate.set()  # let the verify finish; daemon thread unwinds cleanly
    verify_thread.join(timeout=10)
    assert not verify_thread.is_alive()


def test_on_ctdb_verified_renders_verdict(teardown_threads) -> None:
    window = teardown_threads()
    window._on_ctdb_verified(
        window._rip_generation, CtdbVerifyResult(Verdict.NO_MATCH, crc_validated=False)
    )
    # Gate re-opened (crc_validated=False, KDD-16): an unvalidated no_match renders
    # as "not confirmed / experimental", never "your rip differs" (honesty guard).
    # The shipped default is now True; pin False here to keep this path covered.
    text = window._rip_progress._ctdb_label.text()
    assert "not confirmed" in text
    assert "differs" not in text


# --- Launch dependency check runs off the GUI thread (TASKS #11a) ----------


def test_run_dependency_check_async_probes_off_thread_and_applies(
    teardown_threads, qapp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The launch-time dependency check probes on a worker thread, then
    applies the report ON THE GUI THREAD (show_summary=False). Proves the
    worker→GUI-thread-apply wiring + cleanup, without freezing the window.

    The GUI-thread assertion is a regression guard: the finished signal was
    once connected to a lambda, which Qt delivered as a DirectConnection — so
    the report (which builds resolver dialogs) was applied on the *worker*
    thread. Connecting a bound method instead queues it to the GUI thread.
    """
    # First-run offers marked done so the processEvents poll below can't fire
    # a deferred _maybe_offer_* singleShot into a modal dialog (blocks headless).
    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            drive_setup_prompted=True,
            appimage_integration_prompted=True,
        )
    )
    applied: list[bool] = []
    applied_on_main_thread: list[bool] = []

    def fake_apply(_mgr, _report, show_summary: bool, **_k: object) -> None:
        applied.append(show_summary)
        applied_on_main_thread.append(
            threading.current_thread() is threading.main_thread()
        )

    monkeypatch.setattr(window, "_apply_dependency_report", fake_apply)

    window.run_dependency_check_async()
    assert window._dep_check_thread is not None  # a worker thread was started

    deadline = time.monotonic() + 8.0
    while not applied and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)

    assert applied, "async dependency check never applied its report"
    assert applied[0] is False  # launch path never forces the summary popup
    assert applied_on_main_thread == [True]  # applied on the GUI thread, not worker
    assert window._dep_check_thread is None  # cleaned up after finishing


def test_run_dependency_check_async_is_single_flight(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second async check while one is running is a no-op (one at a time)."""
    window = teardown_threads(
        config=Config(host_setup_prompted=True, drive_setup_prompted=True)
    )
    window.run_dependency_check_async()
    first_thread = window._dep_check_thread
    window.run_dependency_check_async()  # must not start a second
    assert window._dep_check_thread is first_thread


def test_refresh_button_uses_off_thread_drive_listing(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: the drive-picker Refresh button must route through the
    off-GUI-thread refresh_drives (list_drives enters the container), not the
    synchronous picker.refresh()."""
    window = teardown_threads(
        config=Config(host_setup_prompted=True, drive_setup_prompted=True)
    )
    called: list[bool] = []
    monkeypatch.setattr(window, "refresh_drives", lambda: called.append(True))
    # Synchronous refresh must NOT run when the async route is wired.
    monkeypatch.setattr(
        window._drive_picker,
        "refresh",
        lambda: called.append("sync"),  # pragma: no cover - must not be hit
    )

    window._drive_picker._refresh_button.click()

    assert called == [True]  # off-thread path, never the sync refresh()


# --- Launch drive listing runs off the GUI thread (TASKS #11b) -------------


def test_refresh_drives_lists_off_thread_and_populates(
    teardown_threads, qapp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """refresh_drives() probes list_drives on a worker thread, then populates
    the picker on the GUI thread — without freezing the window."""
    backend = _FakeBackend()
    backend.drives = [
        DriveDescriptor(device="/dev/sr0", vendor="ACME", model="CD", release="1")
    ]
    # First-run offers off so the processEvents poll can't pop a modal.
    window = teardown_threads(
        backend=backend,
        config=Config(host_setup_prompted=True, drive_setup_prompted=True),
    )
    # A selected drive cascades into the (off-thread) disc probe; stub the
    # disc backend call so this test stays focused on drive listing.
    monkeypatch.setattr(window, "_start_disc_info", lambda device: None)

    window.refresh_drives()
    assert window._drive_list_thread is not None  # listing started off-thread

    deadline = time.monotonic() + 8.0
    while window._drive_list_thread is not None and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)

    assert window._drive_picker.current_device() == "/dev/sr0"  # populated


def test_refresh_drives_is_single_flight(teardown_threads) -> None:
    window = teardown_threads(
        config=Config(host_setup_prompted=True, drive_setup_prompted=True)
    )
    window.refresh_drives()
    first = window._drive_list_thread
    window.refresh_drives()  # must not start a second
    assert window._drive_list_thread is first


def test_disc_info_ready_ignores_stale_result_after_drive_switch(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression (2026-06-14): a disc probe for a drive the user already left
    must not clobber the new drive's state. The old worker's queued result can
    arrive after a new drive change; _on_disc_info_ready ignores it when the
    device no longer matches the selection."""
    window = teardown_threads(backend=_FakeBackend(), mb_client=_FakeMb())
    # The user is now on /dev/sr1; a late result for the old /dev/sr0 arrives.
    monkeypatch.setattr(window._drive_picker, "current_device", lambda: "/dev/sr1")

    window._on_disc_info_ready(
        "/dev/sr0", DiscInfo(num_tracks=9, musicbrainz_disc_id="stale")
    )

    # Stale result ignored: track count not adopted, no rows rendered.
    assert window._current_num_tracks == 0
    assert len(window._track_table.tracks()) == 0


# --- Disc media auto-detect (cancel→eject→new-disc, and general insert) ----


def _poll_clock(window: MainWindow, step: float = 10.0) -> None:
    """Give the window's media watcher a clock that moves ``step`` s per reading.

    An empty tray is believed only once it has lasted
    (``drive_media.REMOVAL_CONFIRM_S``), so a removal needs two empty readings at
    least that far apart. The product's watcher reads the monotonic clock; this
    is the same class with the polls spaced without sleeping.
    """
    from platterpus.drive_media import MediaWatcher

    now = [0.0]

    def clock() -> float:
        now[0] += step
        return now[0]

    window._media_watcher = MediaWatcher(clock=clock)


def test_poll_disc_media_auto_rescans_when_a_disc_appears(teardown_threads) -> None:
    """A new disc inserted while idle auto-triggers the same rescan as the
    Rescan button — the fix for 'cancel the rip, put a new CD in, nothing
    happens' (cancel ejects the drive)."""
    window = teardown_threads()
    # Idle: no rip, no scan in flight.
    window._rip_thread = None
    window._disc_info_thread = None
    rescanned: list[str] = []
    window._start_disc_info = lambda device: rescanned.append(device)  # type: ignore[assignment]
    window._drive_picker.current_device = lambda: "/dev/sr0"  # type: ignore[assignment]
    window._media_watcher.reset()

    statuses = iter(["empty", "disc"])
    window._disc_status_probe = lambda _dev: next(statuses)  # type: ignore[assignment]

    poll_the_tray(window)  # baseline: empty tray
    assert rescanned == []
    poll_the_tray(window)  # a disc appeared → rescan
    assert rescanned == ["/dev/sr0"]


def test_poll_disc_media_resets_view_when_the_disc_leaves(teardown_threads) -> None:
    """A disc→empty transition (an eject or physical removal) clears the stale
    disc-identity view so the app doesn't look like it still holds the old disc."""
    window = teardown_threads()
    window._rip_thread = None
    window._disc_info_thread = None
    reset_calls: list[int] = []
    window._reset_disc_view = lambda: reset_calls.append(1)  # type: ignore[assignment]
    rescanned: list[str] = []
    window._start_disc_info = lambda device: rescanned.append(device)  # type: ignore[assignment]
    window._drive_picker.current_device = lambda: "/dev/sr0"  # type: ignore[assignment]
    _poll_clock(window)

    statuses = iter(["disc", "open", "open"])
    window._disc_status_probe = lambda _dev: next(statuses)  # type: ignore[assignment]

    poll_the_tray(window)  # baseline: a disc is present
    assert reset_calls == []
    poll_the_tray(window)  # tray open: not believed until it lasts
    assert reset_calls == []
    poll_the_tray(window)  # still open 10 s on → clear the view, no rescan
    assert reset_calls == [1]
    assert rescanned == []


def test_reset_disc_view_clears_disc_state(teardown_threads) -> None:
    """The removal reset blanks the disc-identity fields and disc/release state
    but leaves the results pane untouched (only 'what's in the drive now')."""
    window = teardown_threads()
    window._current_release_id = "rel-123"
    window._current_num_tracks = 12
    window._current_disc_id = "disc-abc"

    window._reset_disc_view()

    assert window._current_release_id == ""
    assert window._current_num_tracks == 0
    assert window._current_disc_id == ""


def test_a_disc_leaving_the_drive_keeps_the_drives_own_rows(teardown_threads) -> None:
    """The 2026-10-04 rig runs after a disc swap showed "—" for the read offset and
    the cache defeat until a Rescan: the removal reset cleared rows that describe
    the DRIVE, and inserting the next disc refilled nothing. A drive change still
    clears them, then refills them from the new drive's profile."""
    window = teardown_threads()
    panel = window._disc_info_panel
    panel.set_drive_offset_provenance("+667 — confirmed")
    panel.set_drive_cache_defeat("Yes — measured")
    panel._mb_id_value.setText("disc-abc")

    window._reset_disc_view()

    assert panel._offset_value.text() == "+667 — confirmed"
    assert panel._cache_value.text() == "Yes — measured"
    assert panel._mb_id_value.text() != "disc-abc", "floor: the disc rows did clear"
    panel.clear_disc_state()
    assert panel._offset_value.text() != "+667 — confirmed"


@pytest.mark.parametrize(
    "statuses",
    [
        # The route that still reaches INSERTED with no REMOVED: the poll is
        # skipped during a scan, so a tray opened DURING one is first read as a
        # baseline, and the next disc fires INSERTED with the old one on screen.
        ["open", "disc"],
        # The route this test was written for. Since 2026-09-28 the unknown
        # reading is bridged, so it now fires REMOVED first; kept so both orders
        # are held to the same clean scan. The empty tray is read twice: one
        # reading is too short to be believed a removal (2026-10-26).
        ["disc", "unknown", "empty", "empty", "disc"],
    ],
)
def test_a_disc_inserted_clears_the_previous_discs_identity_before_scanning(
    teardown_threads, statuses: list[str]
) -> None:
    """The removal reset does not always run before an insert.

    An INSERTED can arrive with no REMOVED before it (first parameter), and the
    new disc's scan then started on top of the old disc's release and disc id.
    The insert now resets first. Found 2026-09-25 by the TASKS triage.
    """
    window = teardown_threads()
    window._rip_thread = None
    window._disc_info_thread = None
    window._current_release_id = "old-release"
    window._current_release_detail = _detail()
    window._current_disc_id = "old-disc"
    seen_at_scan: list[tuple[str, object, str]] = []
    window._start_disc_info = lambda _device: seen_at_scan.append(  # type: ignore[assignment]
        (
            window._current_release_id,
            window._current_release_detail,
            window._current_disc_id,
        )
    )
    window._drive_picker.current_device = lambda: "/dev/sr0"  # type: ignore[assignment]
    _poll_clock(window)
    readings = iter(statuses)
    window._disc_status_probe = lambda _dev: next(readings)  # type: ignore[assignment]

    for _ in statuses:
        poll_the_tray(window)

    assert seen_at_scan == [("", None, "")], seen_at_scan


def test_a_disc_that_returns_through_an_unreadable_check_is_read_and_shown(
    teardown_threads,
    process_until,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The rig bug, end to end: the drive's own readings in, the disc on screen out.

    `round27fullplatterpusapplog1.txt` lines 34-35 record two removals and no
    insertion between. The return of the disc came through an unreadable status
    check, and the watcher swallowed it, so nothing read the disc until the app
    was restarted. Driven through the real poll, the real `_start_disc_info`, the
    real DiscInfoWorker on its thread and the real panel; only the drive's
    status and the ripper are faked.
    """
    backend = _FakeBackend()
    backend.disc_info_return = DiscInfo(
        musicbrainz_disc_id="returned-disc", cddb_disc_id="c0ffee01", num_tracks=3
    )
    window = teardown_threads(backend=backend)
    # The read is real, so its MusicBrainz lookup is too, and the fake finds no
    # match: the unknown-album dialog is a real modal. Opened inside the pump
    # below it blocked the worker until faulthandler killed it (2026-09-28, one
    # full run in two).
    monkeypatch.setattr(window, "open_unknown_album_dialog", lambda: False)
    window._rip_thread = None
    window._disc_info_thread = None
    window._drive_picker.current_device = lambda: "/dev/sr0"  # type: ignore[assignment]
    _poll_clock(window)
    # The tray reads open twice, ten seconds apart: long enough to be a removal.
    readings = iter(["disc", "open", "open", "unavailable", "disc"])
    window._disc_status_probe = lambda _dev: next(readings)  # type: ignore[assignment]

    with caplog.at_level(logging.INFO, logger="platterpus.ui.main_window_tray_poll"):
        for _ in range(5):
            poll_the_tray(window)

    shown = process_until(
        lambda: window._disc_info_panel._mb_id_value.text() == "returned-disc",
        timeout=8.0,
    )
    assert backend.disc_info_calls == ["/dev/sr0"], "the returned disc was never read"
    assert shown, window._disc_info_panel._mb_id_value.text()
    # The panel is filled before the read's thread has quit; wait for it, so the
    # harness does not find it still running at teardown.
    assert process_until(lambda: window._disc_info_thread is None, timeout=8.0)
    inserted = [
        r.getMessage() for r in caplog.records if "disc inserted" in r.getMessage()
    ]
    assert inserted == [
        "disc inserted in /dev/sr0 (drive reports disc, after 1 unreadable status "
        "check) — auto-rescanning"
    ], inserted
    removed = [
        r.getMessage() for r in caplog.records if "disc removed" in r.getMessage()
    ]
    assert removed == [
        "disc removed from /dev/sr0 (drive reports open) — clearing the disc view"
    ], removed


def _window_holding_an_edited_release(
    teardown_threads: Any, monkeypatch: pytest.MonkeyPatch, back_in_drive: str
) -> tuple[MainWindow, _FakeBackend, _FakeMb, list[float]]:
    """A window whose disc ``flicker-disc`` has a chosen release, a title the user
    edited and a track unticked; the drive reports ``back_in_drive`` when read.

    Returns the window, its backend and MusicBrainz fakes, and the media clock
    (a one-item list the test sets to each reading's time)."""
    from platterpus.drive_media import MediaWatcher

    backend = _FakeBackend()
    backend.disc_info_return = DiscInfo(musicbrainz_disc_id=back_in_drive, num_tracks=2)
    mb = _FakeMb()
    window = teardown_threads(backend=backend, mb_client=mb)
    monkeypatch.setattr(window, "open_unknown_album_dialog", lambda: False)
    window._rip_thread = None
    window._disc_info_thread = None
    window._drive_picker.current_device = lambda: "/dev/sr0"  # type: ignore[assignment]
    window._current_disc_id = "flicker-disc"
    window._mb_release_chosen_for = "flicker-disc"
    window._on_mb_release_detail("flicker-disc", _detail())
    assert window._track_table.edit_track_title(1, "Edited One") == ""
    window._track_table.set_only_selected([1])
    at = [0.0]
    window._media_watcher = MediaWatcher(clock=lambda: at[0])
    return window, backend, mb, at


def _poll_at(
    window: MainWindow, at: list[float], timed: list[tuple[float, str]]
) -> None:
    """Poll once per ``(seconds, reading)``, the drive answering ``reading``."""
    for when, reading in timed:
        at[0] = when
        window._disc_status_probe = lambda _dev, r=reading: r  # type: ignore[misc]
        poll_the_tray(window)


def _held(window: MainWindow) -> tuple[str, str, list[int]]:
    """The release id, track 1's title and the ticked tracks, as the window holds them."""
    tracks = window._track_table.tracks()
    return (
        window._current_release_id,
        tracks[0].title if tracks else "",
        window._track_table.selected_track_numbers(),
    )


def test_the_run_a_flicker_keeps_the_release_and_edits_and_asks_nothing(
    teardown_threads,
    process_until,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Run A on 0.7.112 (app log lines 649-705 of bundle
    platterpusbundle20261021t113505z): the drive read ``disc → open →
    unavailable → disc`` in 2.5 s with nobody there. The app cleared the chosen
    release, asked MusicBrainz again and opened the picker over the script; 57
    of 60 failures followed. Same readings, same times: the view is kept, the
    disc is re-read to check it, and no lookup runs."""
    window, backend, mb, at = _window_holding_an_edited_release(
        teardown_threads, monkeypatch, back_in_drive="flicker-disc"
    )
    before = _held(window)
    assert before == ("some-mbid", "Edited One", [1]), "floor: the edits are in"

    with caplog.at_level(logging.INFO):
        _poll_at(
            window,
            at,
            [(36.742, "disc"), (39.242, "open"), (39.301, "unavailable")],
        )
        assert _held(window) == before, "the view was cleared during the flicker"
        _poll_at(window, at, [(41.720, "disc")])
        assert process_until(lambda: window._disc_info_thread is None, timeout=8.0)
        process_until(lambda: False, timeout=0.3)  # let a lookup land, if one ran

    assert backend.disc_info_calls == ["/dev/sr0"], "the disc was not re-read"
    assert _held(window) == before
    assert mb.disc_id_calls == [] and mb.mbid_calls == [], "MusicBrainz was asked"
    assert window._mb_release_chosen_for == "flicker-disc"
    messages = [r.getMessage() for r in caplog.records]
    assert not [m for m in messages if "disc removed" in m], messages
    assert [m for m in messages if "keeping release some-mbid" in m], messages


def test_a_real_removal_then_the_same_disc_back_restores_the_release_and_edits(
    teardown_threads, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A removal the watcher believes clears the view, as before. The same disc
    put back is recognised by its disc ID, and the release and edits return."""
    window, backend, mb, at = _window_holding_an_edited_release(
        teardown_threads, monkeypatch, back_in_drive="flicker-disc"
    )
    _poll_at(window, at, [(0.0, "disc"), (2.5, "open"), (10.0, "open")])
    assert _held(window) == ("", "", []), "a believed removal clears the view"
    _poll_at(window, at, [(12.5, "disc")])
    assert process_until(lambda: window._disc_info_thread is None, timeout=8.0)
    process_until(lambda: False, timeout=0.3)

    assert _held(window) == ("some-mbid", "Edited One", [1])
    assert mb.disc_id_calls == [] and mb.mbid_calls == []
    assert window._rip_controls._release_id == "some-mbid"


def test_a_different_disc_after_a_flicker_is_cleared_and_looked_up(
    teardown_threads, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A quick swap looks like a flicker from the tray: the disc ID decides."""
    window, backend, mb, at = _window_holding_an_edited_release(
        teardown_threads, monkeypatch, back_in_drive="another-disc"
    )
    _poll_at(window, at, [(0.0, "disc"), (2.5, "open"), (5.0, "disc")])
    assert process_until(lambda: mb.disc_id_calls == ["another-disc"], timeout=8.0)
    assert process_until(lambda: window._disc_info_thread is None, timeout=8.0)

    assert window._current_release_id == ""
    titles = [t.title for t in window._track_table.tracks()]
    assert "Edited One" not in titles, titles


def test_a_rescan_forgets_the_parked_disc(teardown_threads) -> None:
    """A deliberate Rescan asks MusicBrainz again, so nothing parked comes back."""
    window = teardown_threads()
    window._park_disc()
    assert window._parked_disc is not None
    window._on_drive_changed("/dev/sr0")
    assert window._parked_disc is None


def test_the_panel_never_shows_only_dashes_after_a_removal_or_an_insertion(
    teardown_threads,
) -> None:
    """A removal says what the drive reported and what to do; an insertion says
    the disc is being read. Both used to leave only dashes, which is exactly what
    an app that noticed nothing looks like — the rig report's "nothing happens"."""
    window = teardown_threads()
    window._rip_thread = None
    window._disc_info_thread = None
    started: list[str] = []
    window._start_disc_info = lambda device: started.append(device)  # type: ignore[assignment]
    window._drive_picker.current_device = lambda: "/dev/sr0"  # type: ignore[assignment]
    _poll_clock(window)
    readings = iter(["disc", "open", "open", "disc"])
    window._disc_status_probe = lambda _dev: next(readings)  # type: ignore[assignment]
    match = window._disc_info_panel._mb_match_value

    poll_the_tray(window)  # baseline
    poll_the_tray(window)  # tray open, not yet believed
    poll_the_tray(window)  # removed
    assert match.text().startswith("the drive reports no disc"), match.text()
    assert "Rescan disc" in match.text()
    poll_the_tray(window)  # inserted
    assert started == ["/dev/sr0"]
    assert match.text() == "reading disc…", match.text()


# --- A failed disc read is retried on its own (disc_probe_retry) -----------
#
# The rig report of 2026-09-28: "sometimes I have to open the drive and close it
# again and restart the app". Every failed read ended on an error line and
# nothing else, ever. These drive the real window from the launch slot
# (`_on_drive_list_ready`, what `refresh_drives` delivers), the real worker
# thread and the real panel; only the ripper, the drive's status and the retry
# delay are stand-ins. The delay is shortened, which is the one thing the
# stand-in does that the product does not: it waits 20 ms instead of 4 s.


class _ScriptedDiscBackend(_FakeBackend):
    """`disc_info` answers from a script, one entry per call; the last repeats.

    An entry is a DiscInfo, an exception to raise, or a callable producing
    either (run on the worker thread, so it may block)."""

    def __init__(self, *outcomes: object) -> None:
        super().__init__()
        self._outcomes: list[object] = list(outcomes)
        self._lock = threading.Lock()

    def disc_info(self, drive: str) -> DiscInfo:
        with self._lock:
            self.disc_info_calls.append(drive)
            outcome = (
                self._outcomes.pop(0) if len(self._outcomes) > 1 else self._outcomes[0]
            )
        if callable(outcome):
            outcome = outcome()
        if isinstance(outcome, Exception):
            raise outcome
        assert isinstance(outcome, DiscInfo)
        return outcome


def _identified_album_mb() -> _FakeMb:
    """MusicBrainz knows the disc: one release, so no picker has to be answered."""
    mb = _FakeMb()
    mb.disc_id_result = [_detail().summary]
    mb.mbid_result = _detail()
    return mb


def _album_shown(window: MainWindow) -> bool:
    return "Artist — Album" in window._disc_info_panel._mb_match_value.text()


def _launch_with_the_pioneer(
    teardown_threads: Any,
    monkeypatch: pytest.MonkeyPatch,
    backend: _FakeBackend,
    tray: list[str],
) -> tuple[MainWindow, list[str]]:
    """Build a window whose drive reports ``tray[0]``, and deliver the drive list
    the way launch does. Returns the window and every "retrying" line it showed."""
    from platterpus.ui import main_window_drive

    monkeypatch.setattr(main_window_drive, "AUTO_RETRY_DELAY_MS", 20)
    window = teardown_threads(backend=backend, mb_client=_identified_album_mb())
    monkeypatch.setattr(window, "open_unknown_album_dialog", lambda: False)
    window._disc_status_probe = lambda _device: tray[0]  # type: ignore[assignment]
    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.read_drive_identity", lambda device: ("", "")
    )
    retrying: list[str] = []
    real = window._disc_info_panel.set_disc_info_retrying

    def _record(text: str) -> None:
        retrying.append(text)
        real(text)

    monkeypatch.setattr(window._disc_info_panel, "set_disc_info_retrying", _record)
    window._on_drive_list_ready([_PIONEER])
    return window, retrying


def test_a_launch_read_that_times_out_once_is_retried_and_the_album_shown(
    teardown_threads, process_until, monkeypatch
) -> None:
    """A cold container: the first read of the session times out, the second
    works. The user used to be left on "Reading the disc took too long … click
    Rescan"; now the app reads it again itself, once the drive has been freed."""
    free_calls = _patch_free_drive(monkeypatch)
    backend = _ScriptedDiscBackend(
        RipError("cyanrip timed out after 120s"),
        DiscInfo(musicbrainz_disc_id="mb-id", num_tracks=2),
    )
    window, retrying = _launch_with_the_pioneer(
        teardown_threads, monkeypatch, backend, ["disc"]
    )

    assert process_until(lambda: _album_shown(window), timeout=10.0), (
        window._disc_info_panel._mb_match_value.text()
    )
    assert backend.disc_info_calls == ["/dev/sr0", "/dev/sr0"]
    assert len(retrying) == 1 and "trying again automatically" in retrying[0]
    assert "timed out" in retrying[0], "the failure's own words were dropped"
    assert len(free_calls) == 1, "a timed-out read must still free the drive"


def test_a_retry_never_starts_while_the_drive_is_still_being_freed(
    teardown_threads, process_until, monkeypatch
) -> None:
    """After a timeout the drive is freed on a daemon thread (the in-container
    reader can outlive the host-side kill). A read started under that kill would
    be killed by it, so the retry waits — bounded — and reads once it is done."""
    from platterpus import drive_control

    freed = threading.Event()
    free_started = threading.Event()

    def _slow_free(**_kwargs: object) -> str:
        free_started.set()
        freed.wait(10.0)
        return "freed"

    monkeypatch.setattr(drive_control, "free_drive", _slow_free)
    # The wait is bounded in CHECKS (15 x 4 s in the product); at this test's 20 ms
    # delay that bound is 0.3 s, so it is widened here. The bound itself is held
    # by test_disc_probe_retry.py::test_a_due_retry_waits_for_the_drive_to_be_freed…
    monkeypatch.setattr("platterpus.disc_probe_retry.FREE_WAIT_CHECKS", 10_000)
    backend = _ScriptedDiscBackend(
        RipError("cyanrip timed out after 120s"),
        DiscInfo(musicbrainz_disc_id="mb-id", num_tracks=2),
    )
    try:
        window, retrying = _launch_with_the_pioneer(
            teardown_threads, monkeypatch, backend, ["disc"]
        )
        assert process_until(free_started.is_set)
        # Many retry delays pass while the kill runs: no read may start.
        process_until(lambda: False, timeout=0.4)
        assert backend.disc_info_calls == ["/dev/sr0"], "read under the kill"
        assert window._disc_retries.pending is not None
        assert window._disc_retries.pending.free_waits > 0
        assert len(retrying) == 1
        # The one line shown makes no promise the wait broke (code review R1: it
        # said "in 4 s" through up to a minute of waiting for the kill).
        shown = window._disc_info_panel._mb_match_value.text()
        assert "once the drive has been freed" in shown, shown
        assert " in 4 s" not in shown, shown

        freed.set()
        assert process_until(lambda: _album_shown(window), timeout=10.0)
        assert backend.disc_info_calls == ["/dev/sr0", "/dev/sr0"]
    finally:
        freed.set()
        _join_force_stop(window)


def test_a_read_refused_while_an_abandoned_read_holds_the_drive_is_retried(
    teardown_threads, process_until, monkeypatch
) -> None:
    """Rescan during the launch read: the old read is abandoned (by design,
    `wait_ms=0`) and its reader can still hold the drive, so the new read is
    refused as busy. The busy refusal is retried once the old read has let go,
    and the abandoned read's late answer is never applied."""
    from platterpus import workers

    old_read_done = threading.Event()
    busy = RipError(
        "cyanrip failed (exit 1). It said: Unable to open device: "
        "Device or resource busy"
    )

    def _old_read() -> DiscInfo:
        old_read_done.wait(10.0)
        return DiscInfo(musicbrainz_disc_id="stale-read", num_tracks=9)

    def _refused_while_held() -> Exception:
        # The old reader finishes just after the new read is refused.
        old_read_done.set()
        return busy

    def _after() -> DiscInfo | Exception:
        if not old_read_done.is_set():
            return busy
        return DiscInfo(musicbrainz_disc_id="mb-id", num_tracks=2)

    backend = _ScriptedDiscBackend(_old_read, _refused_while_held, _after)
    try:
        window, retrying = _launch_with_the_pioneer(
            teardown_threads, monkeypatch, backend, ["disc"]
        )
        assert process_until(lambda: len(backend.disc_info_calls) == 1)
        window._drive_picker._on_rescan_clicked()  # the user's Rescan

        assert process_until(lambda: _album_shown(window), timeout=10.0), (
            window._disc_info_panel._mb_match_value.text()
        )
        assert backend.disc_info_calls == ["/dev/sr0"] * 3
        assert len(retrying) == 1 and "Device or resource busy" in retrying[0]
        assert window._current_disc_id == "mb-id", "the abandoned read was applied"
        assert window._current_num_tracks == 2
    finally:
        old_read_done.set()
        process_until(lambda: workers.abandoned_thread_count() == 0, timeout=5.0)


def test_a_rescan_while_a_retry_waits_replaces_it_and_reads_once(
    teardown_threads, process_until, monkeypatch
) -> None:
    """A newer request owns the drive: the pending retry is dropped, not run on
    top of it, and the panel is left to the newer read."""
    from platterpus.ui import main_window_drive

    backend = _ScriptedDiscBackend(
        RipError(
            "cyanrip failed (exit 125). It said: Error: unable to start container"
        ),
        DiscInfo(musicbrainz_disc_id="mb-id", num_tracks=2),
    )
    window, _retrying = _launch_with_the_pioneer(
        teardown_threads, monkeypatch, backend, ["disc"]
    )
    # Long enough that the Rescan below lands inside the wait.
    monkeypatch.setattr(main_window_drive, "AUTO_RETRY_DELAY_MS", 500)
    window._disc_retry_timer.stop()
    assert process_until(lambda: window._disc_retries.pending is not None)
    window._disc_retry_timer.start(500)  # re-armed at the longer delay

    window._drive_picker._on_rescan_clicked()

    assert window._disc_retries.pending is None
    assert not window._disc_retry_timer.isActive()
    assert process_until(lambda: _album_shown(window), timeout=10.0)
    # Past the old retry's due time: it must not read a third time.
    process_until(lambda: False, timeout=0.8)
    assert backend.disc_info_calls == ["/dev/sr0", "/dev/sr0"]


def test_with_no_disc_in_the_tray_the_user_is_told_to_insert_one_and_it_is_read(
    teardown_threads, process_until, monkeypatch
) -> None:
    """An empty tray is not retried (the read would fail for certain) and the
    panel says what to do; inserting a disc then reads it with no click."""
    backend = _ScriptedDiscBackend(
        RipError("cyanrip failed (exit 1). It said: Unable to init cddap context!"),
        DiscInfo(musicbrainz_disc_id="mb-id", num_tracks=2),
    )
    tray = ["empty"]
    window, retrying = _launch_with_the_pioneer(
        teardown_threads, monkeypatch, backend, tray
    )

    assert process_until(
        lambda: "Insert one" in window._disc_info_panel._mb_match_value.text()
    )
    text = window._disc_info_panel._mb_match_value.text()
    assert "Unable to init cddap context!" in text, "the ripper's words were dropped"
    assert retrying == [] and window._disc_retries.pending is None

    poll_the_tray(window)  # the tray is empty: a baseline
    tray[0] = "disc"
    poll_the_tray(window)  # a disc arrives

    assert process_until(lambda: _album_shown(window), timeout=10.0)
    assert backend.disc_info_calls == ["/dev/sr0", "/dev/sr0"]


def test_the_retries_stop_at_the_limit_and_the_last_message_says_what_to_do(
    teardown_threads, process_until, monkeypatch
) -> None:
    from platterpus.disc_probe_retry import AUTO_RETRY_LIMIT

    backend = _ScriptedDiscBackend(
        RipError("cyanrip failed (exit 1). It said: Frame read failed!")
    )
    window, retrying = _launch_with_the_pioneer(
        teardown_threads, monkeypatch, backend, ["disc"]
    )

    assert process_until(
        lambda: "Rescan disc" in window._disc_info_panel._mb_match_value.text(),
        timeout=10.0,
    )
    process_until(lambda: False, timeout=0.3)  # nothing more may be scheduled
    reads = AUTO_RETRY_LIMIT + 1
    assert backend.disc_info_calls == ["/dev/sr0"] * reads
    assert len(retrying) == AUTO_RETRY_LIMIT
    text = window._disc_info_panel._mb_match_value.text()
    assert text.startswith("error: cyanrip failed (exit 1). It said: Frame read"), text
    assert f"Read {reads} times" in text
    assert not window._disc_retry_timer.isActive()


def test_a_rip_started_during_the_wait_stops_the_retry_and_the_panel_says_so(
    teardown_threads, process_until, monkeypatch
) -> None:
    """The fire-time check, not only the scheduling one: a rip holds the drive."""
    from platterpus.ui import main_window_drive

    backend = _ScriptedDiscBackend(
        RipError("cyanrip failed (exit 1). It said: Unable to open device!"),
        DiscInfo(musicbrainz_disc_id="mb-id", num_tracks=2),
    )
    window, _retrying = _launch_with_the_pioneer(
        teardown_threads, monkeypatch, backend, ["disc"]
    )
    monkeypatch.setattr(main_window_drive, "AUTO_RETRY_DELAY_MS", 500)
    assert process_until(lambda: window._disc_retries.pending is not None)
    window._rip_thread = object()  # type: ignore[assignment]  # a rip started
    try:
        window._on_disc_retry_due()  # the timer fires
        text = window._disc_info_panel._mb_match_value.text()
        assert "a rip is running" in text, text
        assert "trying again" not in text
        assert backend.disc_info_calls == ["/dev/sr0"]
    finally:
        window._rip_thread = None


def _inserted_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if "disc inserted" in r.getMessage()]


def test_a_retry_that_reads_the_disc_is_not_followed_by_a_phantom_insertion(
    teardown_threads,
    process_until,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The retry reads the disc; the next media poll must not read it again.

    Code review 2026-09-28 (R0). The launch read fails while the drive is still
    spinning up, and the media poll during the retry's wait reads `not_ready`,
    which the watcher stores as an empty tray. The retry then reads the disc, but
    nothing told the watcher, so the first poll after the album was shown saw
    `not_ready -> disc`, logged a disc insertion that never happened, cleared the
    view and read the disc a third time. Both timers are driven by hand so the
    order is the one the review measured: poll during the wait, then the retry.
    """
    backend = _ScriptedDiscBackend(
        RipError("cyanrip failed (exit 1). It said: Unable to open device!"),
        DiscInfo(musicbrainz_disc_id="mb-id", num_tracks=2),
    )
    tray = ["not_ready"]
    window, _retrying = _launch_with_the_pioneer(
        teardown_threads, monkeypatch, backend, tray
    )
    assert process_until(lambda: window._disc_retries.pending is not None)
    window._disc_retry_timer.stop()
    window._media_poll_timer.stop()
    with caplog.at_level(logging.INFO, logger="platterpus.ui.main_window_tray_poll"):
        poll_the_tray(window)  # during the wait: the drive is still spinning up
        window._on_disc_retry_due()  # the retry fires and reads the disc
        assert process_until(lambda: _album_shown(window), timeout=10.0)
        assert backend.disc_info_calls == ["/dev/sr0", "/dev/sr0"]

        tray[0] = "disc"
        poll_the_tray(window)  # the drive now says what the read already proved
        process_until(lambda: False, timeout=0.3)  # room for a third read to start

    assert backend.disc_info_calls == ["/dev/sr0", "/dev/sr0"], "read a third time"
    assert _inserted_lines(caplog) == [], "logged an insertion that did not happen"
    assert _album_shown(window), window._disc_info_panel._mb_match_value.text()


def test_a_disc_that_becomes_ready_after_every_retry_failed_is_still_read(
    teardown_threads,
    process_until,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The other half of the fix above: only a read that SUCCEEDED tells the
    watcher a disc is in. When every retry fails with the drive still saying
    `not_ready`, the drive's later `disc` is an insertion and is read: the rig's
    lost insertion of 2026-09-28 must stay fixed. (Resetting the watcher when a retry
    starts would also silence the phantom above, and would lose this one.)"""
    from platterpus.disc_probe_retry import AUTO_RETRY_LIMIT

    failure = RipError("cyanrip failed (exit 1). It said: Unable to open device!")
    backend = _ScriptedDiscBackend(
        *([failure] * (AUTO_RETRY_LIMIT + 1)),
        DiscInfo(musicbrainz_disc_id="mb-id", num_tracks=2),
    )
    tray = ["not_ready"]
    window, _retrying = _launch_with_the_pioneer(
        teardown_threads, monkeypatch, backend, tray
    )
    assert process_until(lambda: window._disc_retries.pending is not None)
    window._disc_retry_timer.stop()
    window._media_poll_timer.stop()
    with caplog.at_level(logging.INFO, logger="platterpus.ui.main_window_tray_poll"):
        poll_the_tray(window)  # during the first wait: still spinning up
        window._on_disc_retry_due()  # the rest of the retries run on their timer
        assert process_until(
            lambda: (
                "Rescan disc" in window._disc_info_panel._mb_match_value.text()
                and window._disc_info_thread is None
            ),
            timeout=10.0,
        )
        assert backend.disc_info_calls == ["/dev/sr0"] * (AUTO_RETRY_LIMIT + 1)

        tray[0] = "disc"
        poll_the_tray(window)  # the disc is finally ready
        assert process_until(lambda: _album_shown(window), timeout=10.0)

    assert backend.disc_info_calls == ["/dev/sr0"] * (AUTO_RETRY_LIMIT + 2)
    assert len(_inserted_lines(caplog)) == 1, _inserted_lines(caplog)


def test_a_disc_removed_while_a_retry_waits_ends_the_retry_and_the_no_disc_line_stays(
    teardown_threads, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Code review 2026-09-28 (R9): the removal ends the read the retry was for.

    The read failed and a retry was pending when the disc was ejected. The panel
    said "the drive reports no disc", and when the retry's timer fired it was
    replaced by an error about the read of the disc that had since left. The
    real timer is left to fire, so the check is the one the product makes.
    """
    backend = _ScriptedDiscBackend(
        RipError("cyanrip failed (exit 1). It said: Unable to open device!"),
        DiscInfo(musicbrainz_disc_id="mb-id", num_tracks=2),
    )
    tray = ["disc"]
    window, _retrying = _launch_with_the_pioneer(
        teardown_threads, monkeypatch, backend, tray
    )
    assert process_until(lambda: window._disc_retries.pending is not None)
    window._media_poll_timer.stop()
    window._disc_retry_timer.start(200)  # long enough for the eject to land first
    match = window._disc_info_panel._mb_match_value

    _poll_clock(window)
    poll_the_tray(window)  # baseline: the disc is in
    tray[0] = "open"
    poll_the_tray(window)  # tray open, not yet believed
    poll_the_tray(window)  # still open 10 s on: ejected
    no_disc = match.text()
    assert no_disc.startswith("the drive reports no disc"), no_disc
    pending_after_removal = window._disc_retries.pending
    timer_after_removal = window._disc_retry_timer.isActive()

    process_until(lambda: False, timeout=0.5)  # past the retry's old due time
    # The symptom first, then the mechanism, so a failure shows what the user saw.
    assert match.text() == no_disc, "an error about the removed disc replaced it"
    assert pending_after_removal is None, "the retry outlived the removal"
    assert not timer_after_removal, "the retry's timer outlived the removal"
    assert backend.disc_info_calls == ["/dev/sr0"]


def test_reset_disc_view_forgets_the_release_detail_too(teardown_threads) -> None:
    """The detail is cleared wherever the release id is, never only one of them."""
    window = teardown_threads()
    window._current_release_id = "rel-123"
    window._current_release_detail = _detail()
    window._reset_disc_view()
    assert window._current_release_detail is None


def _detail_with_medium(mbid: str) -> ReleaseDetail:
    from dataclasses import replace

    base = _detail()
    return ReleaseDetail(
        summary=replace(
            base.summary,
            mbid=mbid,
            medium_basis="disc-id",
            medium_detail="disc 2 of 2, matched by disc id",
        ),
        tracks=base.tracks,
    )


@pytest.mark.parametrize(
    ("release_id", "expected_basis"),
    [("", None), ("a-different-release", None), ("previous-mbid", "disc-id")],
)
def test_the_report_takes_medium_provenance_only_from_this_rips_release(
    teardown_threads, release_id: str, expected_basis: str | None
) -> None:
    """An unknown-album rip after a MusicBrainz one recorded the EARLIER disc's
    medium basis as its own: the report read the stored detail with no check that
    it belonged to this rip, while the rip-start snapshot did check. Both now use
    one predicate. The last case is the positive control: the matching release
    still reports its provenance."""
    from types import SimpleNamespace

    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads()
    window._current_release_detail = _detail_with_medium("previous-mbid")
    window._current_release_id = release_id
    window._rip_worker = SimpleNamespace(failure_hint="")  # type: ignore[assignment]
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id=release_id,
        output_dir=Path("/tmp/x"),
        track_template="t",
        unknown=not release_id,
    )

    window._finish_rip(success=False, log_path="")

    assert window._last_disc["medium_basis"] == expected_basis


def test_the_disc_record_says_which_tag_only_fields_were_cleaned(
    teardown_threads,
) -> None:
    """D14: the report records what the argv chokepoint replaced, computed from the
    same metadata with the same function, so the two cannot disagree."""
    from types import SimpleNamespace

    from platterpus.adapters.rip_backend import RipMetadata, TrackTag
    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads()
    window._rip_worker = SimpleNamespace(failure_hint="")  # type: ignore[assignment]
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=Path("/tmp/x"),
        track_template="t",
        metadata=RipMetadata(genre="Rock\nPop", tracks=(TrackTag(2, isrc="GB\x00X"),)),
    )
    window._finish_rip(success=False, log_path="")
    assert window._last_disc["tag_control_characters_replaced"] == [
        {"field": "genre", "replaced": 1},
        {"field": "track 2 isrc", "replaced": 1},
    ]


def test_notify_rip_complete_respects_toggle_and_cancel(teardown_threads) -> None:
    """The completion notification is gated by the setting and never fires for a
    user-cancelled rip; otherwise it reaches the tray step (None here → no-op)."""
    window = teardown_threads()
    asked: list[str] = []
    window._ensure_tray_icon = lambda: asked.append("icon") or None  # type: ignore[assignment]

    window._config.notify_on_completion = False
    window._rip_cancelled = False
    window._notify_rip_complete(True, "done")
    assert asked == []  # toggle off → doesn't even look for a tray

    window._config.notify_on_completion = True
    window._rip_cancelled = True
    window._notify_rip_complete(True, "done")
    assert asked == []  # a user cancel is not announced

    window._rip_cancelled = False
    window._notify_rip_complete(True, "done")
    assert asked == ["icon"]  # on + not cancelled → attempts the tray (no-op here)


def test_write_eac_log_respects_toggle(teardown_threads, tmp_path) -> None:
    """The EAC-layout companion log is written beside the rip only when the
    setting is on, named so it's never confused with cyanrip's own .log."""
    window = teardown_threads()
    log_file = tmp_path / "The Police - Album.log"
    log_file.write_text("cyanrip log", encoding="utf-8")
    rip_log = RipLog(tracks=(TrackResult(number=1),))
    companion = tmp_path / "The Police - Album (EAC-compatible).log"

    window._config.write_eac_log_after_rip = False
    window._write_eac_log(rip_log, log_file)
    assert not companion.exists()  # toggle off → nothing written

    window._config.write_eac_log_after_rip = True
    window._write_eac_log(rip_log, log_file)
    assert companion.exists()
    # Honest banner (clearly attributed, never a real signed EAC log), and not
    # opening with EAC's own first words (handshake round 29 lap 1 S31).
    assert companion.read_text(encoding="utf-8").startswith(
        "Platterpus rip log in EAC's layout, not produced by Exact Audio Copy"
    )


def test_a_defused_signature_line_reaches_the_report_and_the_log_is_still_written(
    teardown_threads, tmp_path
) -> None:
    """D16, end to end on the real write path. The rewritten lines land in the
    disc block the report reads, and recording them can never be the reason the
    companion log is missing: the first version read `self._last_disc` BEFORE the
    write, and a window without it lost the log to the broad except."""
    from platterpus.parsers.rip_log import RippingInfo

    window = teardown_threads()
    window._config.write_eac_log_after_rip = True
    log_file = tmp_path / "X - Album.log"
    log_file.write_text("cyanrip log", encoding="utf-8")
    rip_log = RipLog(
        ripping_info=RippingInfo(
            album_artist="==== Log checksum ABCD ====", album="Album"
        ),
        tracks=(TrackResult(number=1),),
    )
    companion = tmp_path / "X - Album (EAC-compatible).log"

    window._last_disc = {"eac_log_signature_lines_defused": []}
    window._write_eac_log(rip_log, log_file)
    assert companion.exists()
    recorded = window._last_disc["eac_log_signature_lines_defused"]
    assert len(recorded) == 1 and recorded[0].startswith("---- Log checksum ABCD ----")

    companion.unlink()
    del window._last_disc  # a window with no disc block still writes the log...
    rearmed: list[bool] = []
    window._schedule_rip_report_write = lambda: rearmed.append(True)  # type: ignore[method-assign]
    window._write_eac_log(rip_log, log_file)
    assert companion.exists()
    # ...and still re-arms the report, which is what embeds the log beside it.
    assert rearmed == [True]


def test_the_eac_log_is_written_again_when_ctdb_answers(
    teardown_threads, tmp_path
) -> None:
    """TASKS R51, on the window. The log is written at the rip's end, before
    CTDB; when CTDB's answer lands, the album's record re-renders it so a track
    whose only proof is CTDB per track says so in the log, as in the report."""
    from platterpus.ctdb.matching import CtdbTrackResult, TrackVerdict

    window = teardown_threads()
    window._config.write_eac_log_after_rip = True
    log_file = tmp_path / "Album.log"
    log_file.write_text("cyanrip 0.9.3", encoding="utf-8")
    rip_log = RipLog(
        tracks=(
            TrackResult(
                number=1,
                filename="01 - One.flac",
                copy_crc="0BADF00D",
                status="ripped successfully",
                accuraterip_v1=AccurateRipResult(version=1, result="x", local_crc="A"),
                accuraterip_lookup="not found in database",
            ),
        )
    )
    window._capture_post_rip_record(rip_log, log_file)
    window._write_eac_log(rip_log, log_file)
    companion = tmp_path / "Album (EAC-compatible).log"
    assert "Proof: none" in companion.read_text(encoding="utf-8")
    window._rip_report_timer.stop()

    window._on_ctdb_verified(
        window._rip_generation,
        CtdbVerifyResult(
            Verdict.MATCH,
            tracks=(
                CtdbTrackResult(track=1, verdict=TrackVerdict.MATCH, confidence=53),
            ),
        ),
    )

    text = companion.read_text(encoding="utf-8")
    assert "Proof: CTDB per track at confidence 53" in text, text
    # And the report is re-armed, so the copy it embeds is this one.
    assert window._rip_report_timer.isActive()


def _unknown_to_accuraterip_log() -> RipLog:
    """One track AccurateRip has no entry for, so CTDB is its strongest proof."""
    return RipLog(
        tracks=(
            TrackResult(
                number=1,
                filename="01 - One.flac",
                copy_crc="0BADF00D",
                status="ripped successfully",
                accuraterip_v1=AccurateRipResult(version=1, result="x", local_crc="A"),
                accuraterip_lookup="not found in database",
            ),
        )
    )


def _ctdb_agrees_on_track_1() -> CtdbVerifyResult:
    from platterpus.ctdb.matching import CtdbTrackResult, TrackVerdict

    return CtdbVerifyResult(
        Verdict.MATCH,
        tracks=(CtdbTrackResult(track=1, verdict=TrackVerdict.MATCH, confidence=53),),
    )


def _two_albums_with_eac_logs(
    window: MainWindow, rip_log: RipLog, first: Path, second: Path
) -> None:
    """Albums 3 and 4 finish in `first` and `second`, each writing its EAC log."""
    window._config.write_eac_log_after_rip = True
    for generation, folder in ((3, first), (4, second)):
        folder.mkdir(exist_ok=True)
        (folder / "Album.log").write_text("cyanrip 0.9.3", encoding="utf-8")
        window._rip_generation = generation
        window._capture_post_rip_record(rip_log, folder / "Album.log")
        window._write_eac_log(rip_log, folder / "Album.log")


def test_a_late_ctdb_answer_rewrites_its_own_album_s_log(
    teardown_threads, tmp_path: Path
) -> None:
    """TASKS R51 after the next Start: the answer renders from its own album's
    record into that album's folder, not the album now on screen."""
    window = teardown_threads()
    rip_log = _unknown_to_accuraterip_log()
    _two_albums_with_eac_logs(window, rip_log, tmp_path / "A", tmp_path / "B")

    window._on_ctdb_verified(3, _ctdb_agrees_on_track_1())

    own = (tmp_path / "A" / "Album (EAC-compatible).log").read_text("utf-8")
    assert "Proof: CTDB per track at confidence 53" in own, own
    other = (tmp_path / "B" / "Album (EAC-compatible).log").read_text("utf-8")
    assert "Proof: CTDB" not in other
    assert report_writer.writer().flush(), "report write timed out"


def test_a_late_ctdb_answer_leaves_a_reclaimed_folder_s_log_alone(
    teardown_threads, tmp_path: Path
) -> None:
    """The other half: a folder the next rip reclaimed (Overwrite) holds that
    rip's log, which a finished album's answer must not replace."""
    window = teardown_threads()
    shared = tmp_path / "Shared"
    _two_albums_with_eac_logs(window, _unknown_to_accuraterip_log(), shared, shared)
    theirs = shared / "Album (EAC-compatible).log"
    theirs.write_text("the newer rip's own log", encoding="utf-8")

    window._on_ctdb_verified(3, _ctdb_agrees_on_track_1())

    assert theirs.read_text(encoding="utf-8") == "the newer rip's own log"
    assert report_writer.writer().flush(), "report write timed out"


def test_no_eac_log_is_made_when_ctdb_answers_if_none_was_written(
    teardown_threads, tmp_path
) -> None:
    """The rewrite only ever rewrites: with the setting off there was no first
    write, and CTDB's answer must not create a companion log."""
    window = teardown_threads()
    window._config.write_eac_log_after_rip = False
    log_file = tmp_path / "Album.log"
    log_file.write_text("cyanrip 0.9.3", encoding="utf-8")
    rip_log = RipLog(tracks=(TrackResult(number=1),))
    window._capture_post_rip_record(rip_log, log_file)
    window._write_eac_log(rip_log, log_file)
    window._on_ctdb_verified(window._rip_generation, CtdbVerifyResult(Verdict.MATCH))
    assert not (tmp_path / "Album (EAC-compatible).log").exists()


def test_poll_disc_media_skips_while_ripping(teardown_threads) -> None:
    """The poll never touches the drive or rescans while a rip holds it."""
    window = teardown_threads()
    window._disc_info_thread = None
    window._rip_thread = object()  # type: ignore[assignment]  # a rip is in flight
    called: list[str] = []
    window._start_disc_info = lambda device: called.append(device)  # type: ignore[assignment]
    probed: list[str] = []

    def _probe(dev: str) -> str:
        probed.append(dev)
        return "disc"

    window._drive_picker.current_device = lambda: "/dev/sr0"  # type: ignore[assignment]
    window._disc_status_probe = _probe  # type: ignore[assignment]

    poll_the_tray(window)
    assert called == []  # no rescan while ripping
    assert probed == []  # didn't even probe the busy drive
    window._rip_thread = None


# --- Re-rip comparison banner (0.4.24) --------------------------------------


def _cmp_report(disc_id: str, *, crc: str, verified: bool, offset: int | None = None):
    import json as _json

    track = {
        "number": 1,
        "filename": "01 - Track.flac",
        "copy_crc": crc,
        "accuraterip_verified": verified,
        "accuraterip": {
            "v1": {"confidence": 200} if verified else None,
            "v2": None,
            "offset_450": {"confidence": offset} if offset is not None else None,
        },
    }
    return _json.dumps(
        {
            "schema_version": 9,
            "generator": {"name": "platterpus", "version": "0.4.24"},
            "generated_at": "2026-07-08T00:00:00",
            "rip": {"musicbrainz_disc_id": disc_id, "creation_date": "2026-07-08"},
            "disc": {"musicbrainz_release_id": "REL"},
            "tracks": [track],
        }
    )


def test_rip_comparison_finds_prior_and_shows_banner(
    teardown_threads, qapp: QApplication, tmp_path: Path
) -> None:
    root = tmp_path / "Music"
    prior_dir = root / "Album"
    cur_dir = root / "Album (2)"
    prior_dir.mkdir(parents=True)
    cur_dir.mkdir(parents=True)
    # Prior rip: track 1 an exact match. This rip: same disc, track 1 differs
    # (offset-variant only) — the regression the banner is meant to catch.
    (prior_dir / "Album.platterpus.json").write_text(
        _cmp_report("DISC1", crc="AAAA", verified=True), encoding="utf-8"
    )
    log_file = cur_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")
    (cur_dir / "Album.platterpus.json").write_text(
        _cmp_report("DISC1", crc="BBBB", verified=False, offset=200), encoding="utf-8"
    )

    window = teardown_threads(config=Config(output_dir=str(root)))
    window._start_rip_comparison(log_file)
    assert window._comparison_thread is not None
    window._comparison_thread.join(timeout=10)
    qapp.processEvents()  # deliver the queued rip_comparison_done

    label = window._rip_progress._comparison_label
    assert label.isHidden() is False
    assert "differ" in label.text().lower()


def _cmp_report_with_outcome(disc_id: str, status: str, crc: str) -> str:
    """A comparison report carrying an explicit ``outcome.status``.

    The existing `_cmp_report` omits `outcome` entirely, which `outcome_status`
    reads as "" and `report_completeness` classifies as COMPLETE — so no test
    built on it can distinguish a finished rip from an unfinalised snapshot. That
    is precisely the axis the race below lives on.
    """
    import json as _json

    return _json.dumps(
        {
            "schema_version": 9,
            "generator": {"name": "platterpus", "version": "0.6.21"},
            "generated_at": "2026-08-21T00:00:00",
            "outcome": {"status": status},
            "rip": {"musicbrainz_disc_id": disc_id, "creation_date": "2026-08-21"},
            "disc": {"musicbrainz_release_id": "REL"},
            "tracks": [
                {
                    "number": 1,
                    "filename": "01 - Track.flac",
                    "copy_crc": crc,
                    "accuraterip_verified": True,
                    "accuraterip": {
                        "v1": {"confidence": 200},
                        "v2": None,
                        "offset_450": None,
                    },
                }
            ],
        }
    )


def test_rip_comparison_waits_for_the_report_write_to_land(
    teardown_threads, qapp: QApplication, tmp_path: Path
) -> None:
    """A finished rip must never be described as "never finished".

    THE BUG, measured on the rig 2026-08-21. `_write_rip_report` SUBMITS the write
    to the report-writer thread; it does not perform it. The finish handler then
    calls `_start_rip_comparison` immediately, which read the PREVIOUS revision off
    disk — the mid-rip snapshot whose `outcome.status` is still `in_progress` — and
    rendered `_stopped_phrase(OUTCOME_IN_PROGRESS)`:

        "this rip never finished — its report is an unfinalised mid-rip snapshot"

    about a rip that had finished 73 ms earlier with `success=True` and all tracks
    AccurateRip-verified. The report on disk afterwards said `success`, so the
    contradiction proved the read beat the write.

    WHY THE EXISTING TESTS COULD NOT SEE IT: they write the final report to disk
    *before* calling `_start_rip_comparison`, so the fixture starts in the end
    state and the transition the bug lives in never happens (§5.ap's second
    corollary). This test reproduces the transition instead: disk holds the STALE
    revision, and the real writer thread is holding the final one.
    """
    import time

    from platterpus import report_writer

    root = tmp_path / "Music"
    prior_dir = root / "Album"
    cur_dir = root / "Album (2)"
    prior_dir.mkdir(parents=True)
    cur_dir.mkdir(parents=True)
    (prior_dir / "Album.platterpus.json").write_text(
        _cmp_report_with_outcome("DISC1", "success", "AAAA"), encoding="utf-8"
    )
    log_file = cur_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")
    report = cur_dir / "Album.platterpus.json"

    # Disk starts with the MID-RIP snapshot — what the bug read.
    report.write_text(
        _cmp_report_with_outcome("DISC1", "in_progress", "BBBB"), encoding="utf-8"
    )

    # ...and the real writer thread is about to replace it with the final one.
    # The sleep makes the race deterministic rather than hoping for a scheduling
    # order: without the flush, the stale read wins every time.
    def finalise() -> Path:
        time.sleep(0.4)
        report.write_text(
            _cmp_report_with_outcome("DISC1", "success", "BBBB"), encoding="utf-8"
        )
        return report

    report_writer.writer().submit(finalise)

    window = teardown_threads(config=Config(output_dir=str(root)))
    window._start_rip_comparison(log_file)
    assert window._comparison_thread is not None
    window._comparison_thread.join(timeout=30)
    qapp.processEvents()

    text = window._rip_progress._comparison_label.text().lower()
    assert "never finished" not in text, (
        "the comparison described a SUCCESSFUL rip as never finished, so it read "
        f"the report before the write landed: {text!r}"
    )
    assert "unfinalised" not in text, (
        f"the comparison read the mid-rip snapshot rather than the final report: {text!r}"
    )


def test_rip_comparison_no_banner_without_prior(
    teardown_threads, qapp: QApplication, tmp_path: Path
) -> None:
    root = tmp_path / "Music"
    cur_dir = root / "Album"
    cur_dir.mkdir(parents=True)
    log_file = cur_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")
    (cur_dir / "Album.platterpus.json").write_text(
        _cmp_report("ONLYDISC", crc="AAAA", verified=True), encoding="utf-8"
    )

    window = teardown_threads(config=Config(output_dir=str(root)))
    window._start_rip_comparison(log_file)
    window._comparison_thread.join(timeout=10)
    qapp.processEvents()

    assert window._rip_progress._comparison_label.isHidden() is True


def test_drive_diagnosis_fix_command_is_keyboard_copyable(
    teardown_threads,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The diagnosis dialog's whole point is copying the fix command — that
    must work by keyboard too: keyboard-selectable text, and the label
    tab-reachable (Qt gives keyboard-selectable labels only ClickFocus, so
    without the explicit StrongFocus Tab skips them). A11y gap #4."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel, QMessageBox

    window = teardown_threads()
    seen: list[QMessageBox] = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: seen.append(box) or 0)

    window._present_drive_diagnosis(_diag("permission", "sudo usermod -aG cdrom $USER"))

    assert len(seen) == 1
    box = seen[0]
    assert box.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByKeyboard
    focusable = [
        label
        for label in box.findChildren(QLabel)
        if label.focusPolicy() & Qt.FocusPolicy.TabFocus
    ]
    assert focusable  # at least the message text is in the tab chain


# --- Auto-move finished rips to the library (Settings library_dir) ----------


def _rip_folder(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A fake finished rip: (output root, album folder, its log file)."""
    out = tmp_path / "out"
    rip_dir = out / "Artist" / "Album"
    rip_dir.mkdir(parents=True)
    log_file = rip_dir / "Album.log"
    log_file.write_text("log")
    return out, rip_dir, log_file


def _move_params(out: Path) -> Any:
    from platterpus.workers.rip_worker import RipParameters

    return RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=out,
        track_template="t",
    )


def test_library_move_waits_for_settlement_then_moves(
    teardown_threads,
    process_until,
    tmp_path: Path,
) -> None:
    """The armed move fires only once every post-rip worker is done, moves the
    album folder, and repoints the post-rip buttons at the new home."""
    out, rip_dir, log_file = _rip_folder(tmp_path)
    library = tmp_path / "library"
    window = teardown_threads(
        config=Config(output_dir=str(out), library_dir=str(library))
    )
    window._last_rip_log_file = log_file
    params = _move_params(out)

    window._maybe_schedule_library_move(rip_dir, params)
    assert window._pending_library_move is not None

    # A fresh window has no live post-rip workers, so the poll should settle,
    # move the folder on a daemon thread, and deliver library_move_done.
    moved = process_until(
        lambda: (library / "Album").is_dir() and not rip_dir.exists(), timeout=10.0
    )
    assert moved
    settled = process_until(
        lambda: window._last_rip_log_file == library / "Album" / "Album.log",
        timeout=10.0,
    )
    assert settled
    assert window._rip_progress._log_path == library / "Album" / "Album.log"
    assert window._pending_library_move is None


def test_library_move_not_armed_when_feature_off_or_folder_unsafe(
    teardown_threads,
    tmp_path: Path,
) -> None:
    out, rip_dir, _log = _rip_folder(tmp_path)
    params = _move_params(out)

    # Feature off (empty library_dir) → never armed.
    window = teardown_threads(config=Config(output_dir=str(out)))
    window._maybe_schedule_library_move(rip_dir, params)
    assert window._pending_library_move is None

    # Album folder fell back to the OUTPUT ROOT (no rip log) → refused: moving
    # it would relocate the user's whole workspace.
    window2 = teardown_threads(
        config=Config(output_dir=str(out), library_dir=str(tmp_path / "library"))
    )
    window2._maybe_schedule_library_move(out, params)
    assert window2._pending_library_move is None


def test_library_move_abandoned_when_a_newer_rip_starts(
    teardown_threads,
    process_until,
    tmp_path: Path,
) -> None:
    out, rip_dir, _log = _rip_folder(tmp_path)
    library = tmp_path / "library"
    window = teardown_threads(
        config=Config(output_dir=str(out), library_dir=str(library))
    )
    params = _move_params(out)
    window._maybe_schedule_library_move(rip_dir, params)
    window._rip_generation += 1  # a newer rip began

    dropped = process_until(lambda: window._pending_library_move is None, timeout=10.0)
    assert dropped
    assert rip_dir.is_dir()  # the folder stayed put
    assert not (library / "Album").exists()


def test_post_rip_work_settled_respects_live_threads_and_report_timer(
    teardown_threads,
    tmp_path: Path,
) -> None:
    import threading as _threading

    window = teardown_threads(config=Config(output_dir=str(tmp_path)))
    assert window._post_rip_work_settled() is True

    gate = _threading.Event()
    worker = _threading.Thread(target=gate.wait, daemon=True)
    worker.start()
    window._ctdb_thread = worker
    try:
        assert window._post_rip_work_settled() is False
    finally:
        gate.set()
        worker.join(2.0)
    assert window._post_rip_work_settled() is True

    window._rip_report_timer.start()  # a debounced report write is pending
    try:
        assert window._post_rip_work_settled() is False
    finally:
        window._rip_report_timer.stop()


# --- Rip liveness watchdog (freeze visibility) -------------------------------
# The reported bug: the rip sat at ~99% for ~23 min with no way to tell whether
# it was frozen (an unsupported lead-out overread wedged the drive on the last
# track). The worker's progress-based stall detector can't fire when cyanrip
# blocks in a read and emits nothing, so a GUI-thread timer watches wall-clock
# silence and surfaces a stall notice instead.


def _arm_fake_rip(window: MainWindow, *, force_overread: bool = False) -> None:
    """Put the window into a 'rip in flight' state without a real thread."""
    from platterpus.workers.rip_worker import RipParameters

    window._rip_thread = object()  # type: ignore[assignment]  # sentinel: only tested for None
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="",
        output_dir=Path("/tmp/x"),
        track_template="%t",
        force_overread=force_overread,
    )


def test_liveness_watchdog_shows_stall_after_silence(teardown_threads) -> None:
    window = teardown_threads()
    _arm_fake_rip(window)
    # Last worker signal was long ago → the drive looks stuck.
    window._last_rip_signal_at = time.monotonic() - 600
    window._check_rip_liveness()
    label = window._rip_progress._stall_label
    assert label.isVisibleTo(window._rip_progress) is True
    assert "No progress" in label.text()


def test_liveness_watchdog_quiet_when_recent_signal(teardown_threads) -> None:
    window = teardown_threads()
    _arm_fake_rip(window)
    window._last_rip_signal_at = time.monotonic()  # just heard from the worker
    window._check_rip_liveness()
    assert window._rip_progress._stall_label.isVisibleTo(window._rip_progress) is False


def test_note_rip_signal_clears_a_showing_stall(teardown_threads) -> None:
    window = teardown_threads()
    _arm_fake_rip(window)
    window._last_rip_signal_at = time.monotonic() - 600
    window._check_rip_liveness()
    assert window._rip_progress._stall_label.isVisibleTo(window._rip_progress) is True
    # Output resumes → the notice clears and the clock advances.
    before = window._last_rip_signal_at
    window._note_rip_signal()
    assert window._rip_progress._stall_label.isVisibleTo(window._rip_progress) is False
    assert window._last_rip_signal_at > before


def test_liveness_watchdog_names_overread_when_on(teardown_threads) -> None:
    window = teardown_threads()
    _arm_fake_rip(window, force_overread=True)
    window._last_rip_signal_at = time.monotonic() - 600
    window._check_rip_liveness()
    assert "Overread" in window._rip_progress._stall_label.text()


def test_liveness_watchdog_no_op_when_no_rip(teardown_threads) -> None:
    window = teardown_threads()
    # No rip in flight (_rip_thread is None) → never shows a stall.
    window._last_rip_signal_at = time.monotonic() - 600
    window._check_rip_liveness()
    assert window._rip_progress._stall_label.isVisibleTo(window._rip_progress) is False


def test_a_rip_with_no_log_never_scopes_post_rip_work_to_the_output_root(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """Regression: the fallback pointed every post-rip step at the whole library.

    `rip_dir` was `Path(log_path).parent if log_path else params.output_dir` — and
    `output_dir` is the configured output ROOT, not one album. Every step below walks
    it recursively, so a missing log meant tagging, colon-restore, recompress,
    transcode and the checksum manifest all ran over **every album the user had ever
    ripped**: MP3s derived from the entire library, and a report that hashed it.

    Reachable, not theoretical: `_find_log_path` filters by wall-clock mtime, so a
    backward NTP step during a long rip drops the log it just wrote. The
    library-move step already refused this exact case, which is what makes the other
    five an oversight rather than a design choice.

    Asserts on the *sweeping* steps specifically — a guard that merely returned early
    would also skip auto-eject, which is about the drive, not the files.
    """
    window = teardown_threads()
    swept: list[Path] = []
    # Every post-rip entry point that walks a directory tree.
    for name in (
        "_start_post_rip_pipeline",
        "_start_checksums",
        "_maybe_schedule_library_move",
    ):
        if hasattr(window, name):
            monkeypatch.setattr(
                window, name, lambda *a, **k: swept.append(Path("CALLED"))
            )

    from platterpus.workers.rip_worker import RipParameters

    # `_on_rip_finished` reads `self._active_rip_params` — setting anything else
    # leaves the post-rip block unreached and makes this test pass by doing nothing.
    # (It did exactly that on the first attempt; caught by reverting the fix.)
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="",
        output_dir=tmp_path,  # the LIBRARY ROOT — must never be swept
        track_template="",
        unknown=True,
    )
    assert window._active_rip_params is not None

    # success=True with an EMPTY log path — the exact reachable state.
    window._on_rip_finished(True, "")
    report_writer.writer().flush()  # the report write is off-thread now

    assert not swept, (
        "a post-rip step ran with no known album folder, so it was scoped to the "
        f"output root {tmp_path} — the whole library. Steps called: {len(swept)}"
    )


# --- the reaped child is the WRAPPER, not the reader (rig, 2026-09-07) ------


def test_a_cancelled_rip_keeps_its_rescue_armed_when_the_child_is_reaped(
    teardown_threads,
) -> None:
    """**The regression test for the 2026-09-07 rig run, and the claim it kills
    is an inference rather than a bug in either function.**

    `_on_rip_finished` disarmed the rescue unconditionally, under the heading
    *"the reader is already gone"*, justified by its own docstring: *"The rip
    subprocess exited."* Across the Distrobox seam those are different
    statements. What we signal with `handle.terminate()` and then reap is the
    host-exported wrapper in `~/.local/bin/`; the reader runs inside the
    `ripping` container under a different process tree, and podman does not
    forward the signal to it.

    **That fact was already written down twice in this repository** — in
    `drive_control.free_drive`'s docstring (for a stuck disc *scan*) and in
    `test_shutdown_stops_in_container_reader_during_rip` (for *shutdown*, after a
    2026-07-01 user report). The cancel path, which is the one a user actually
    presses, never got it. `docs/testing.md` §5.o: enforce a rule across the
    codebase, not at the place it was learned.

    Measured: cancel at 00:04:52 sent one SIGTERM; the wrapper exited 498 ms
    later; this method disarmed the rescue; the reader ran until 00:20:25,
    finishing all three requested tracks. The next rip started at 00:05:39, so
    two cyanrips read /dev/sr0 concurrently for eleven minutes, and the rip's
    report (`cancelled`, 0 tracks) contradicts its own log (`Rip completed: yes
    (3 of 14 tracks)`, valid FUN512).

    Both directions are asserted. A normal completion must STILL disarm —
    otherwise the rescue fires on every successful rip, which is the 2026-08-18
    bug the disarm was added to fix, and a test of one direction would let this
    fix trade one for the other.
    """
    window = teardown_threads()

    # A rip that the user cancelled: the child is reaped, the reader may not be.
    window._rip_cancelled = True
    window._force_stop_done = False
    window._force_stop_timer.start(60_000)
    try:
        window._on_rip_finished(False, "")
        assert window._force_stop_timer.isActive(), (
            "the rescue was disarmed on a CANCELLED rip. The reaped process is "
            "the host wrapper; the in-container reader may still be holding the "
            "drive, and nothing else will ever stop it"
        )
        assert window._force_stop_done is False, (
            "_force_stop_done was set on a cancelled rip, which blocks the "
            "rescue just as effectively as stopping the timer"
        )
    finally:
        window._force_stop_timer.stop()

    # THE OTHER DIRECTION. A rip that finished on its own must still disarm.
    window._rip_cancelled = False
    window._force_stop_done = False
    window._force_stop_timer.start(60_000)
    try:
        window._on_rip_finished(True, "")
        assert not window._force_stop_timer.isActive(), (
            "a rip that completed normally left its rescue armed — it would fire "
            "on a drive nobody asked to touch, which is the 2026-08-18 defect"
        )
        assert window._force_stop_done is True
    finally:
        window._force_stop_timer.stop()


# --- the rescue must target the drive it was armed for (rig, 2026-07-30) ----


def test_cancel_captures_the_rip_device_so_a_later_picker_change_is_ignored(
    teardown_threads, monkeypatch
) -> None:
    """The 5 s rescue read the picker's *current* device when it FIRED, not when
    it was armed. So cancelling a rip on /dev/sr0 and then selecting /dev/sr1
    within the countdown made the rescue force-kill and eject **sr1** — a drive it
    had no business touching, possibly mid-rip in another window.

    Confirmed live on the rig: the log shows `force-stopping drive (auto trigger)`
    firing 5.1 s after a cancel, reading the picker at that moment.
    """
    calls = _patch_free_device_holders(monkeypatch)
    window = teardown_threads()
    # A rip is running on sr0.
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
    )
    window._active_rip_params = SimpleNamespace(drive="/dev/sr0")
    window._on_rip_cancel()
    try:
        assert window._force_stop_device == "/dev/sr0", (
            "the device must be captured when the rescue is ARMED"
        )
        # The user now switches the picker to a different drive, inside the window.
        monkeypatch.setattr(
            window._drive_picker, "current_device", lambda: "/dev/sr1", raising=False
        )
        window._auto_force_stop()
        _join_force_stop(window)
    finally:
        window._force_stop_timer.stop()

    assert len(calls) == 1
    assert calls[0]["device"] == "/dev/sr0", (
        "the rescue must stop the drive that was being ripped, NOT whichever "
        "drive the picker now points at"
    )


def test_shutdown_drive_free_targets_the_armed_device_and_is_bounded(
    teardown_threads, monkeypatch
) -> None:
    """Two properties of the shutdown drive-free, both learned the hard way.

    * It must target the armed device for the same reason the rescue does.
    * It must be BOUNDED. The kill sequence is up to seven subprocesses that
      were each capped at 20 s independently, so the worst case was a window
      frozen in a closing state for over a minute. It no longer runs on the GUI
      thread (it is exit work, joined before the process exits), but the budget
      still bounds how long the windowless process lingers.
    """
    free_calls = _patch_free_drive(monkeypatch)
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
    )
    window._rip_thread = SimpleNamespace()
    window._force_stop_device = "/dev/sr0"
    monkeypatch.setattr(
        window._drive_picker, "current_device", lambda: "/dev/sr1", raising=False
    )

    window._stop_rip_on_shutdown()
    _join_exit_work()

    assert len(free_calls) == 1
    assert free_calls[0]["device"] == "/dev/sr0"
    assert free_calls[0].get("runner") is not None, (
        "shutdown must pass a budgeted runner — without one the sequence is "
        "bounded only per-command, which is what froze the close"
    )


# --- The config-reset notice (audit, 2026-07-31) -----------------------------
#
# `config.load()` resets any value that fails validation to its default so an
# invalid value can never reach the ripper — right — but it did so with ONLY a log
# line, which is the "silent reset" the *validate every input* convention forbids.
# The dangerous instance was already written down in
# `main_window_drive._set_read_offset_override`'s docstring ("silently reset to 0
# by the next startup's `_sanitized()` … ripping at the wrong offset with only a
# log line") and closed on the WRITE path only.


def test_first_run_shows_the_config_reset_notice_first(
    teardown_threads, monkeypatch
) -> None:
    """The notice must come before the setup offers: it changes how the user reads
    every one of them (a reset read_offset most of all)."""
    from platterpus import config as config_module
    from platterpus import settings_validation as sv

    window = teardown_threads()
    monkeypatch.setattr(window, "_host_stack_ready", lambda: True)
    monkeypatch.setattr(
        config_module,
        "take_load_resets",
        lambda: [
            sv.ResetRecord(
                field="read_offset",
                message="Read offset must be between -5000 and 5000.",
                old_value="99999",
                new_value="0",
            )
        ],
    )
    shown: list[str] = []
    order: list[str] = []
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.warning",
        lambda parent, title, text: (order.append("notice"), shown.append(text))[0],
    )
    monkeypatch.setattr(
        window, "_maybe_offer_appimage_integration", lambda: order.append("appimage")
    )
    monkeypatch.setattr(
        window, "_maybe_offer_drive_setup", lambda: order.append("drive")
    )

    window._maybe_offer_first_run_setup()

    assert order[0] == "notice"
    assert len(shown) == 1
    assert "Read offset must be between -5000 and 5000." in shown[0]
    assert "99999" in shown[0]  # so the user can put their real value back


def test_an_unattended_launch_makes_no_first_run_offers(
    teardown_threads, monkeypatch
) -> None:
    """Regression (rig, 2026-08-18, app 0.6.16).

    A script drives the real GUI with nobody watching. Four seconds into a
    scripted run the AppImage's *"Add to your applications menu?"* offer opened
    on its own, failed the step that happened to be in flight, and was then
    swept up by the script's next click — which relocated the running AppImage
    out of `~/Downloads` mid-batch. Any answer such a dialog gets is an answer
    nobody gave.

    `app.py` had already refused to arm the automatic cyanrip check for exactly
    this reason. This asserts the rule at the gate every launch-time offer shares
    rather than at the one dialog where it was noticed (`docs/testing.md` §5.o).
    """
    from platterpus import config as config_module

    window = teardown_threads()
    monkeypatch.setattr(config_module, "take_load_resets", lambda: [])
    monkeypatch.setattr(window, "_host_stack_ready", lambda: False)
    fired: list[str] = []
    monkeypatch.setattr(
        window, "_maybe_offer_appimage_integration", lambda: fired.append("appimage")
    )
    monkeypatch.setattr(window, "_maybe_offer_host_setup", lambda: fired.append("host"))
    monkeypatch.setattr(
        window, "_maybe_offer_drive_setup", lambda: fired.append("drive")
    )
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.warning",
        lambda parent, title, text: fired.append("notice"),
    )

    window._unattended = True
    window._maybe_offer_first_run_setup()
    assert fired == [], f"an unattended launch raised offers: {fired}"

    # ...and the same window, told it has a person in front of it, still offers.
    # Without this the test above passes against a method that does nothing at
    # all, which is the "satisfied by finding nothing" shape (`CLAUDE.md`).
    window._unattended = False
    window._maybe_offer_first_run_setup()
    assert fired, "the interactive path made no offers either — vacuous test"


def test_no_notice_when_nothing_was_reset(teardown_threads, monkeypatch) -> None:
    """A notice on every launch would train the user to dismiss the real one."""
    from platterpus import config as config_module

    window = teardown_threads()
    monkeypatch.setattr(window, "_host_stack_ready", lambda: True)
    monkeypatch.setattr(config_module, "take_load_resets", lambda: [])
    shown: list[str] = []
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.warning",
        lambda parent, title, text: shown.append(text),
    )
    monkeypatch.setattr(window, "_maybe_offer_appimage_integration", lambda: None)
    monkeypatch.setattr(window, "_maybe_offer_drive_setup", lambda: None)

    window._maybe_offer_first_run_setup()
    assert shown == []


# --- Post-rip steps are scoped to THIS rip's files (2026-07-31) --------------
#
# Six sites walked the album folder with `rip_dir.rglob("*.flac")` and then
# MUTATED or DERIVED FROM whatever they found: unknown-mode tagging, the
# colon-restore metaflac pass, the FLAC re-compress, the transcode, and the two
# cover-art embed loops. Unlike the verification sites (which only read), a
# leftover from an earlier cancelled rip therefore got THIS disc's metadata
# written into it, got re-compressed, got transcoded into the user's library, and
# got this album's cover embedded — with the inflated count reported back to the
# user as "embedded in N track(s)".
#
# The reported sequence is reproduced below: cancel a rip (partial files remain),
# fix a track title, re-rip and choose *Replace* — the corrected titles produce
# NEW filenames, so the new files land BESIDE the old ones instead of over them.

_THIS_RIP: tuple[str, ...] = ("01 - Roxanne.flac", "02 - Message In A Bottle.flac")
_LEFTOVERS: tuple[str, ...] = ("01 - Roxane.flac", "02 - Message In A Bottel.flac")


def _cyanrip_log_text(names: tuple[str, ...], folder: str) -> str:
    """A minimal but real-shaped cyanrip log naming ``names``, one per track.

    Filenames are written the way cyanrip writes them — relative to the configured
    output *root*, not to the album folder — so this exercises the same basename
    mapping production does.
    """
    lines = ["cyanrip 0.9.3 (release)", "Device model:   PIONEER BD-RW BDR-209D", ""]
    for number, name in enumerate(names, start=1):
        lines += [
            f"Track {number} ripped and encoded successfully!",
            "  EAC CRC32:     A1B2C3D4",
            "  File(s):",
            f"    {folder}/{name}",
            "",
        ]
    lines += [f"Tracks ripped accurately: {len(names)}/{len(names)}", ""]
    return "\n".join(lines)


def _album_with_leftovers(tmp_path: Path) -> tuple[Path, Path]:
    """Album folder holding this rip's files AND a cancelled rip's leftovers.

    Returns ``(album_dir, log_file)``. The log names only this rip's files, which
    is the record `rip_files` reads to tell the two apart.
    """
    album = tmp_path / "The Police" / "Greatest Hits"
    album.mkdir(parents=True)
    for name in _THIS_RIP + _LEFTOVERS:
        (album / name).write_bytes(b"FLAC")
    log_file = album / "Greatest Hits.log"
    log_file.write_text(
        _cyanrip_log_text(_THIS_RIP, "The Police/Greatest Hits"), encoding="utf-8"
    )
    return album, log_file


def _parsed_log(log_file: Path):
    from platterpus.parsers.cyanrip_log import parse_cyanrip_log

    return parse_cyanrip_log(log_file.read_text(encoding="utf-8"))


def test_unknown_mode_tagging_skips_a_previous_rips_leftovers(
    teardown_threads, tmp_path: Path
) -> None:
    """Regression: tagging must write THIS disc's tags only to THIS rip's files.

    With the raw glob, a re-rip after a cancel wrote the new album/track metadata
    into the cancelled rip's abandoned FLACs too — silently editing files the user
    had not asked us to touch, and reporting nothing about it.
    """
    album, log_file = _album_with_leftovers(tmp_path)
    window = teardown_threads()
    fake = _CapturingMetaflac()
    window._metaflac = fake
    window._track_table.set_placeholder_tracks(2)

    result = window.run_unknown_post_processing(
        album, launch_picard=False, rip_log=_parsed_log(log_file)
    )

    tagged = sorted(path.name for path, _tags in fake.calls)
    assert tagged == sorted(_THIS_RIP)
    for leftover in _LEFTOVERS:
        assert leftover not in tagged
    # ...and the count reported back is this rip's, not the folder's.
    assert result.attempted == 2 and result.tagged == 2


def _run_post_rip(window, album: Path, log_file: Path, **kwargs) -> None:
    """Drive one post-rip processing pass to completion (it runs on a daemon)."""
    window._start_post_rip_processing(
        album,
        tag=False,
        launch_picard=False,
        release_id="",
        embed=False,
        save_file=False,
        rip_log=_parsed_log(log_file),
        **kwargs,
    )
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)
    assert not window._post_rip_thread.is_alive()


def test_colon_restore_skips_a_previous_rips_leftovers(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """Regression: the KDD-22 colon-restore metaflac pass rewrites tags, so it
    must be scoped to this rip's files like every other mutating step."""
    from platterpus.adapters import cyanrip_backend

    album, log_file = _album_with_leftovers(tmp_path)
    seen: list[list[Path]] = []
    monkeypatch.setattr(
        cyanrip_backend,
        "restore_substituted_colons",
        lambda mf, files: (seen.append(list(files)), 0)[1],
    )
    window = teardown_threads()

    _run_post_rip(window, album, log_file, restore_colons=True)

    assert seen, "the colon-restore step never ran"
    assert sorted(p.name for p in seen[0]) == sorted(_THIS_RIP)


def test_transcode_skips_a_previous_rips_leftovers(
    teardown_threads, tmp_path: Path, monkeypatch, qapp
) -> None:
    """Regression: the transcode DERIVES a new library file per input, so a
    leftover from a cancelled rip became an MP3/WavPack in the user's library."""
    from platterpus.adapters.transcode import TranscodeResult
    from platterpus.ui import main_window_rip as mwr

    album, log_file = _album_with_leftovers(tmp_path)
    seen: list[list[Path]] = []
    monkeypatch.setattr(
        mwr,
        "transcode_files",
        lambda files, **kw: (seen.append(list(files)), TranscodeResult(transcoded=2))[
            1
        ],
    )
    window = teardown_threads()

    _run_post_rip(window, album, log_file, transcode_fmt="mp3", mp3_vbr_quality=2)
    qapp.processEvents()

    assert seen, "the transcode step never ran"
    assert sorted(p.name for p in seen[0]) == sorted(_THIS_RIP)


def test_finish_handler_hands_the_parsed_log_to_the_post_rip_steps(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """The `rip_log=` seam is actually USED by the finish handler.

    Without this the four fixes above are only reachable from a test: the finish
    handler already has the parsed RipLog in scope, and passing it is what lets
    the post-rip steps scope themselves without re-reading the log off disk.
    """
    album, log_file = _album_with_leftovers(tmp_path)
    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            drive_setup_prompted=True,
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
        )
    )
    window._active_rip_params = _params(tmp_path, unknown=True)
    captured: dict = {}

    def _record(out, picard, album=None, tracks=None, rip_log=None, track_template=""):
        captured.update(rip_log=rip_log, track_template=track_template)
        return TaggingResult(ran=True, attempted=2, tagged=2)

    monkeypatch.setattr(window, "run_unknown_post_processing", _record)

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)

    passed = captured.get("rip_log")
    assert passed is not None, "the finish handler passed no parsed log through"
    # It is the log THIS rip wrote — it names this rip's files, not the leftovers.
    from platterpus import rip_files as _rf

    assert set(_rf.declared_names(passed)) == set(_THIS_RIP)
    # And the pattern this rip was named by, not whatever Settings holds by now.
    assert captured["track_template"] == _params(tmp_path, True).track_template


# --- Tagging failures are visible (2026-07-31) -------------------------------
#
# `apply_track_tags` logs a per-file MetaflacError at WARNING and returns the
# successes — and the caller discarded the return value. No signal, no status
# line, no report field. So "the disk filled during the metaflac pass, so every
# FLAC shipped untagged" ended with the window saying "Done."


class _FailingMetaflac(MetaflacAdapter):
    """A metaflac whose tag writes fail — the disk-full / missing-binary shape."""

    def __init__(self, fail_names: set[str] | None = None) -> None:
        super().__init__()
        self.fail_names = fail_names  # None = fail everything
        self.attempted: list[Path] = []

    def write_tags(self, flac_path: Path, tags: dict[str, str]) -> None:
        from platterpus.adapters.metaflac import MetaflacError

        self.attempted.append(flac_path)
        if self.fail_names is None or flac_path.name in self.fail_names:
            raise MetaflacError("No space left on device")


def test_a_title_that_opens_with_a_number_is_not_read_as_its_track(
    teardown_threads, tmp_path: Path
) -> None:
    """Named by title alone, track 1 "2 Become 1" must not get track 2's tags
    (TASKS R430: the pattern is the user's now, and a title can open with one)."""
    names = ("2 Become 1.flac", "Encore.flac")
    for name in names:
        (tmp_path / name).write_bytes(b"FLAC")
    log_file = tmp_path / "Mix.log"
    log_file.write_text(_cyanrip_log_text(names, "Me/Mix"), encoding="utf-8")
    window = teardown_threads()
    window._metaflac = fake = _CapturingMetaflac()
    window._track_table.set_placeholder_tracks(2)

    result = window.run_unknown_post_processing(
        tmp_path,
        launch_picard=False,
        rip_log=_parsed_log(log_file),
        track_template="%A/%d/%n",
    )

    assert result.tagged == 2
    written = {path.name: tags["TRACKNUMBER"] for path, tags in fake.calls}
    assert written == {"2 Become 1.flac": "01", "Encore.flac": "02"}


def test_total_tagging_failure_is_reported_not_swallowed(
    teardown_threads, tmp_path: Path
) -> None:
    """Regression: when NO file could be tagged, say so — loudly.

    The three surfaces that must learn about it: the status line (the one thing a
    user who walked away reads), the trust banner (a green ✓ over an album with no
    metadata at all is the silent success this codebase keeps having to fix), and
    the rip log view.
    """
    album, log_file = _album_with_leftovers(tmp_path)
    window = teardown_threads()
    window._metaflac = _FailingMetaflac()
    window._track_table.set_placeholder_tracks(2)

    result = window.run_unknown_post_processing(
        album, launch_picard=False, rip_log=_parsed_log(log_file)
    )

    assert result.ran is True
    assert result.tagged == 0 and result.attempted == 2
    assert sorted(result.failures) == sorted(_THIS_RIP)
    assert result.ok is False

    # Now the GUI-thread slot the daemon delivers it to.
    window._on_tagging_done(window._rip_generation, result)

    status = window._rip_progress.current_status()
    assert "Tagging FAILED" in status
    assert "2 of 2" in status
    assert window._post_rip_record().tagging is result
    # The trust banner must not stay green over an album that carries no tags.
    assert window._rip_progress._verdict_downgrades


def test_partial_tagging_failure_is_reported_with_the_failing_names(
    teardown_threads, tmp_path: Path
) -> None:
    """A partial failure is just as invisible as a total one, and worse to live
    with (half the album is tagged), so it gets the same treatment."""
    album, log_file = _album_with_leftovers(tmp_path)
    window = teardown_threads()
    window._metaflac = _FailingMetaflac(fail_names={_THIS_RIP[1]})
    window._track_table.set_placeholder_tracks(2)

    result = window.run_unknown_post_processing(
        album, launch_picard=False, rip_log=_parsed_log(log_file)
    )
    window._on_tagging_done(window._rip_generation, result)

    assert result.tagged == 1 and result.failures == (_THIS_RIP[1],)
    assert _THIS_RIP[1] in window._rip_progress.current_status()


def test_tagging_failure_reaches_the_json_report_as_an_issue(
    teardown_threads, tmp_path: Path
) -> None:
    """...and it lands in the one machine-readable record too.

    Recorded as an `issues` entry rather than a new `verification` sub-block:
    `issues` is the report's declared home for "what went wrong" and can grow a
    code without changing a key set consumers pin (see rip_report._tagging).
    """
    import json

    from platterpus.parsers.rip_log import RipLog

    album, log_file = _album_with_leftovers(tmp_path)
    window = teardown_threads()
    window._last_rip_log = RipLog()
    window._last_rip_log_file = log_file
    window._capture_post_rip_record(window._last_rip_log, window._last_rip_log_file)
    window._on_tagging_done(
        window._rip_generation,
        TaggingResult(ran=True, attempted=2, tagged=0, failures=tuple(_THIS_RIP)),
    )
    window._flush_rip_report(wait=True)

    report = json.loads((album / "Greatest Hits.platterpus.json").read_text())
    tagging_issues = [i for i in report["issues"] if i["code"] == "tagging_failed"]
    assert tagging_issues, (
        f"no tagging issue in {[i['code'] for i in report['issues']]}"
    )
    # Counted as "failed of attempted", and the failing names are spelled out —
    # a triager must not have to open log.txt to learn which files are untagged.
    assert "2 of 2 file(s)" in tagging_issues[0]["message"]
    assert _THIS_RIP[0] in tagging_issues[0]["message"]
    # The audio claim is separate from the metadata claim, and conflating them is
    # how a triager wastes an hour.
    assert "audio is unaffected" in tagging_issues[0]["message"]
    assert tagging_issues[0]["severity"] == "warning"


def test_a_clean_tagging_pass_does_not_alarm_or_add_an_issue(
    teardown_threads, tmp_path: Path
) -> None:
    """The other half of the check: a successful pass must stay quiet.

    Without this the fix could 'pass' by warning on every rip, which would train
    the user to ignore the warning that matters.
    """
    import json

    from platterpus.parsers.rip_log import RipLog

    album, log_file = _album_with_leftovers(tmp_path)
    window = teardown_threads()
    window._metaflac = _CapturingMetaflac()
    window._track_table.set_placeholder_tracks(2)
    window._last_rip_log = RipLog()
    window._last_rip_log_file = log_file
    window._capture_post_rip_record(window._last_rip_log, window._last_rip_log_file)

    result = window.run_unknown_post_processing(
        album, launch_picard=False, rip_log=_parsed_log(log_file)
    )
    window._on_tagging_done(window._rip_generation, result)
    window._flush_rip_report(wait=True)

    assert result.ok is True
    assert "FAILED" not in window._rip_progress.current_status()
    assert not window._rip_progress._verdict_downgrades
    report = json.loads((album / "Greatest Hits.platterpus.json").read_text())
    assert [i for i in report["issues"] if i["code"] == "tagging_failed"] == []


def test_tagging_crash_mid_pass_still_reaches_the_user(
    teardown_threads, tmp_path: Path, monkeypatch, qapp
) -> None:
    """A tagging step that RAISES is still a tagging outcome the user must hear
    about: some files may carry tags and the rest do not. Before this it went to
    log.txt and nowhere else."""
    album, log_file = _album_with_leftovers(tmp_path)
    window = teardown_threads()
    window._track_table.set_placeholder_tracks(2)

    def _boom(*a, **kw):
        raise RuntimeError("metaflac vanished")

    monkeypatch.setattr(window, "run_unknown_post_processing", _boom)

    window._start_post_rip_processing(
        album,
        tag=True,
        launch_picard=False,
        release_id="",
        embed=False,
        save_file=False,
        rip_log=_parsed_log(log_file),
    )
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)
    qapp.processEvents()  # deliver the queued tagging_done

    recorded = window._post_rip_record().tagging
    assert recorded is not None and recorded.ran is True
    assert "metaflac vanished" in recorded.error
    assert "Tagging FAILED" in window._rip_progress.current_status()


# --- A crashed post-rip check is not "settled successfully" (2026-07-31) -----


def test_a_crashed_post_rip_check_is_recorded_not_lost(
    teardown_threads, tmp_path: Path
) -> None:
    """Regression: an exception escaping `compute()` killed the daemon thread with
    no signal emitted and nothing recorded — and `_post_rip_work_settled` reads a
    dead thread as settled, so the library move went ahead exactly as if the check
    had passed."""
    window = teardown_threads()

    def _boom(_still_current) -> object:
        raise RuntimeError("CTDB lookup exploded")

    thread = window._launch_post_rip_daemon(
        compute=_boom, signal=window.ctdb_verify_done, thread_attr="_ctdb_thread"
    )
    thread.join(timeout=10)
    assert not thread.is_alive()
    QApplication.processEvents()  # its last word, which a crash does not skip

    # Still "settled" — nothing is touching the files, which is what that gate is
    # for — but the crash is no longer invisible to the code that reads it.
    assert window._post_rip_work_settled() is True
    summary = window._post_rip_failure_summary()
    assert "ctdb" in summary and "CTDB lookup exploded" in summary


def test_two_post_rip_checks_crashing_are_both_recorded(teardown_threads) -> None:
    """The record must not be a single slot: two checks can die in one rip (a
    vanished album folder takes out every one of them at once)."""
    window = teardown_threads()
    for attr, message in (
        ("_ctdb_thread", "ctdb died"),
        ("_checksums_thread", "hashing died"),
    ):
        thread = window._launch_post_rip_daemon(
            compute=lambda _sc, m=message: (_ for _ in ()).throw(RuntimeError(m)),
            signal=window.checksums_done,
            thread_attr=attr,
        )
        thread.join(timeout=10)

    summary = window._post_rip_failure_summary()
    assert "ctdb died" in summary and "hashing died" in summary


def test_library_move_announces_a_crashed_post_rip_check(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """The settlement gate in front of the library move must SAY that a check
    died before it files the album away. The move still happens (the audio is
    fine and stranding it in the workspace is worse) — it just isn't silent."""
    from platterpus import library_move as _lm

    window = teardown_threads()
    album = tmp_path / "Artist" / "Album"
    album.mkdir(parents=True)
    library = tmp_path / "library"
    moved: list[tuple[Path, Path]] = []
    monkeypatch.setattr(
        _lm,
        "move_album_folder",
        lambda src, dst, *, stop: moved.append((src, dst)) or SimpleNamespace(ok=True),
    )
    window._record_post_rip_failure("_ctdb_thread", "RuntimeError: boom")
    window._pending_library_move = (album, library, window._rip_generation)

    window._poll_library_move()
    if window._library_move_thread is not None:
        window._library_move_thread.join(timeout=10)

    lines = window._rip_progress._log_view.toPlainText()
    assert "post-rip check did not finish" in lines
    assert "ctdb" in lines
    assert moved == [(album, library)]  # the album was still filed


def test_library_move_says_nothing_extra_when_every_check_passed(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """The floor under the test above: with no crash there is no warning, so the
    check cannot pass by warning on every rip."""
    from platterpus import library_move as _lm

    window = teardown_threads()
    album = tmp_path / "Artist" / "Album"
    album.mkdir(parents=True)
    monkeypatch.setattr(
        _lm, "move_album_folder", lambda src, dst, *, stop: SimpleNamespace(ok=True)
    )
    window._pending_library_move = (album, tmp_path / "lib", window._rip_generation)

    window._poll_library_move()
    if window._library_move_thread is not None:
        window._library_move_thread.join(timeout=10)

    assert "did not finish" not in window._rip_progress._log_view.toPlainText()


# =============================================================================
# Characterization tests: cancel / force-stop / finish
# =============================================================================
#
# These pin BEHAVIOUR THAT ALREADY EXISTS in the least-tested paths of the rip
# mixin — 19% branch coverage against a project floor of 91%, and the source of
# every recent hardware bug. They are deliberately assertions about the *observed*
# behaviour, so a later refactor that changes one of these has to say so out loud.
# Where a path looked wrong it was reported rather than pinned.


def test_cancel_with_no_worker_is_a_silent_no_op(teardown_threads, monkeypatch) -> None:
    """Cancel before any worker exists must not arm the force-stop rescue.

    The rescue kills a reader and ejects a tray, so arming it with no rip in
    flight would act on a drive nobody asked us to touch.
    """
    calls = _patch_force_stop(monkeypatch)
    window = teardown_threads()
    window._rip_worker = None

    window._on_rip_cancel()

    assert window._force_stop_timer.isActive() is False
    assert window._rip_cancelled is False  # nothing to cancel → nothing recorded
    assert calls == []


def test_cancel_arms_the_rescue_and_records_the_cancellation(
    teardown_threads, monkeypatch
) -> None:
    """The full cancel path: flag the cancellation (so finish says "cancelled",
    not "failed"), tell the user what happens next, and arm the countdown."""
    _patch_force_stop(monkeypatch)
    window = teardown_threads()
    cancelled: list[bool] = []
    window._rip_worker = SimpleNamespace(
        cancel=lambda: cancelled.append(True),
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
    )
    window._active_rip_params = SimpleNamespace(drive="/dev/sr0")
    window._force_stop_done = True  # a previous rip's stale flag must be cleared

    try:
        window._on_rip_cancel()
        assert cancelled == [True]  # the worker was actually told to stop
        assert window._rip_cancelled is True
        assert window._force_stop_done is False
        assert window._force_stop_timer.isActive() is True
        status = window._rip_progress.current_status()
        assert "Cancelling rip" in status and "Force stop" in status
        # What happens next, not a promise nothing keeps: from R357 until 2026-12-27
        # this said "force-stopped in 5s", while the rescue waits two minutes for the
        # read in hand and ejects nothing.
        assert "force-stopped in" not in status, status
        assert "finishes the read in progress first" in status, status
    finally:
        window._force_stop_timer.stop()


def test_auto_force_stop_is_skipped_once_a_force_stop_already_happened(
    teardown_threads, monkeypatch
) -> None:
    """The countdown and the button can both fire. Whichever lands first wins;
    the second must not kill/eject a second time."""
    calls = _patch_force_stop(monkeypatch)
    window = teardown_threads()
    window._force_stop_done = True

    window._auto_force_stop()

    assert calls == []


def test_force_stop_records_the_users_choice_as_a_cancellation(
    teardown_threads, monkeypatch
) -> None:
    """Regression (audit 2026-07-29): Force stop on its own — without pressing
    Cancel first — used to leave `_rip_cancelled` False, so the user's deliberate
    stop was recorded as a MALFUNCTION: status "Rip failed.", outcome "failed" in
    the JSON, an INCOMPLETE RIP banner in the durable log, and a failure toast."""
    calls = _patch_force_stop(monkeypatch)
    window = teardown_threads()
    window._rip_thread = SimpleNamespace()  # a rip is in flight
    assert window._rip_cancelled is False

    window._on_force_stop_button()
    _join_force_stop(window)

    assert window._rip_cancelled is True
    assert len(calls) == 1
    assert "Force-stopping" in window._rip_progress.current_status()


def test_shutdown_drive_free_returns_early_when_nothing_is_reading(
    teardown_threads, monkeypatch
) -> None:
    """A normal window close must never touch the drive — only a live rip or a
    still-pending force-stop rescue justifies the kill."""
    free_calls = _patch_free_drive(monkeypatch)
    window = teardown_threads()
    window._rip_thread = None
    window._force_stop_timer.stop()

    window._stop_rip_on_shutdown()
    _join_exit_work()

    assert free_calls == []


def test_shutdown_drive_free_also_runs_while_a_rescue_is_still_pending(
    teardown_threads, monkeypatch
) -> None:
    """Regression (audit 2026-07-29): on Cancel the host wrapper dies at once, so
    `_rip_thread` is already cleared and only the 5-second rescue would have
    killed the in-container reader. Quitting inside that window left the drive
    ripping with no in-app recovery — and the physical eject button is ignored
    while a read holds the device, so there was no hardware recovery either."""
    free_calls = _patch_free_drive(monkeypatch)
    window = teardown_threads()
    window._rip_thread = None  # the finish handler already cleared it
    window._rip_worker = None
    window._force_stop_timer.start(60_000)  # ...but the rescue is still armed

    try:
        window._stop_rip_on_shutdown()
        _join_exit_work()
    finally:
        window._force_stop_timer.stop()

    assert len(free_calls) == 1


def test_shutdown_drive_free_swallows_a_failing_kill(
    teardown_threads, monkeypatch
) -> None:
    """Shutdown cleanup must never turn into a crash on close: the app is already
    going away and a failed kill has nowhere to be reported."""
    from platterpus import drive_control

    # STRENGTHENED 2026-08-20 (test audit). This test used to call
    # `_stop_rip_on_shutdown()` and assert NOTHING — the docstring's claim was
    # "must not raise", and an empty body satisfies that. So it passed equally
    # well against the defect it exists to prevent: a shutdown path that stops
    # calling `free_drive` at all raises nothing either, and leaves the drive
    # spinning with the next track still ripping (the real 2026-07-01 user bug).
    #
    # "Nothing was raised" and "nothing was attempted" are indistinguishable
    # without recording the attempt. So the attempt is recorded, and the swallow
    # is asserted on top of it — the same "did it HAPPEN, or was it merely
    # requested" discipline, applied to a test whose subject is an absence.
    attempts: list[dict[str, object]] = []

    def _boom(**kw):
        attempts.append(kw)
        raise OSError("no such process")

    monkeypatch.setattr(drive_control, "free_drive", _boom)
    window = teardown_threads()
    window._rip_thread = SimpleNamespace()
    window._rip_worker = None

    window._stop_rip_on_shutdown()  # must not raise
    _join_exit_work()

    assert attempts, (
        "shutdown never tried to free the drive — the OSError was 'swallowed' "
        "only because nothing was attempted. This is the 2026-07-01 bug: the "
        "window closes, the in-container reader keeps the drive, and the next "
        "track rips on until the disc is ejected by hand."
    )


def test_rip_error_is_remembered_for_the_failure_report(teardown_threads) -> None:
    """A hard error before any log exists is the ONLY record of why a rip failed,
    so it is stashed for `_write_minimal_failure_report` as well as shown."""
    window = teardown_threads()

    window._on_rip_error("cyanrip: could not open /dev/sr0")

    assert window._last_rip_error == "cyanrip: could not open /dev/sr0"
    assert "could not open" in window._rip_progress.current_status()


def test_a_start_failure_keeps_the_captured_error_on_screen(teardown_threads) -> None:
    """`_finish_rip` read only `worker.failure_hint`, never `_last_rip_error`.

    On every start/stream failure the ripper produced no stdout, so `failure_hint`
    is empty, so the last thing the user saw was "Rip failed." — while the
    *specific* sentence had been put on screen by `_on_rip_error` seconds earlier
    and stashed in `_last_rip_error`, where the JSON report reads it and the status
    line did not. The one surface a user actually looks at was the only one that
    threw the diagnosis away.
    """
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(failure_hint="")  # no stdout was produced
    window._on_rip_error("cyanrip: Unable to open device /dev/sr0!")

    window._finish_rip(success=False, log_path="")

    status = window._rip_progress.current_status()
    assert "Unable to open device /dev/sr0" in status
    assert status != "Rip failed."


def test_a_failure_with_no_diagnosis_at_least_names_the_log(teardown_threads) -> None:
    """When there genuinely is nothing captured, say so and point somewhere.

    The floor for this fallback: four words that name nothing are replaced by a
    sentence that admits no diagnosis was captured and gives the log path — which
    is the one place the user could look next.
    """
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(failure_hint="")
    window._last_rip_error = None

    window._finish_rip(success=False, log_path="")

    status = window._rip_progress.current_status()
    assert "no diagnosis was captured" in status
    assert str(LOG_PATH) in status


def test_a_failed_rip_followed_by_a_securing_pass_says_which_pass_exited_how(
    teardown_threads,
) -> None:
    """Ruling C1: a securing pass can now follow an album pass that exited 1.

    The status line names the album pass's exit and the securing pass's, so the
    securing pass's code is not read as the reason the rip failed, and the outcome
    snapshot carries both codes apart (schema v31). The twin below shows the suffix
    is not said when no securing pass ran.
    """
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        failure_hint="",
        ripper_exit_code=1,
        securing_pass_started=True,
        securing_pass_exit_code=0,
    )
    window._last_rip_error = None

    window._finish_rip(success=False, log_path="")

    status = window._rip_progress.current_status()
    # In the sentence, ahead of what cyanrip's own record says (W6), if anything.
    assert "(album pass exit 1; securing pass exit 0)" in status, status
    assert window._last_outcome["ripper_exit_code"] == 1
    assert window._last_outcome["securing_pass_started"] is True
    assert window._last_outcome["securing_pass_exit_code"] == 0


def test_a_failed_rip_with_no_securing_pass_names_no_pass(teardown_threads) -> None:
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(failure_hint="", ripper_exit_code=1)
    window._last_rip_error = None

    window._finish_rip(success=False, log_path="")

    assert "pass exit" not in window._rip_progress.current_status()
    assert window._last_outcome["securing_pass_started"] is False
    assert window._last_outcome["securing_pass_exit_code"] is None


def test_a_disc_or_drive_exit_reaches_the_status_line_and_the_report(
    teardown_threads,
) -> None:
    """`.25`'s exit 74 is said on the status line and classed in the outcome.

    The hint is composed by the worker (`ripper_exit_class.explain_failed_exit`,
    pinned in `test_rip_worker.py`); this pins the half the window owns: the
    status line shows it with cyanrip's own words first, and the snapshot reads
    the code by the build tag the worker kept (schema v39, `ripper_exit_class`).
    """
    from platterpus.ripper_exit_class import explain_failed_exit

    tag = "platterpus-fork-g5f1d036"  # `.25`, release 36
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        failure_hint="Unable to open device! — "
        + explain_failed_exit(74, tag, we_stopped_it=False),
        ripper_exit_code=74,
        ripper_build_tag=tag,
    )
    window._last_rip_error = None

    window._finish_rip(success=False, log_path="")

    status = window._rip_progress.current_status()
    # The ✖ (UX review E1), then cyanrip's own words first.
    assert status.startswith("✖ Unable to open device!"), status
    assert "The disc or the drive failed" in status, status
    assert window._last_outcome["ripper_exit_class"] == "disc_or_drive"
    assert window._last_outcome["ripper_exit_build_tag"] == tag


def test_a_worker_without_a_build_tag_classes_nothing(teardown_threads) -> None:
    """A worker that kept no tag gives `not_determined`, never a guessed class."""
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(failure_hint="", ripper_exit_code=74)
    window._last_rip_error = None

    window._finish_rip(success=False, log_path="")

    assert window._last_outcome["ripper_exit_class"] == "not_determined"
    assert window._last_outcome["ripper_exit_build_tag"] is None


def test_a_failed_rip_says_what_cyanrips_own_record_says(teardown_threads) -> None:
    """W6: the status line says how cyanrip's own record says the album pass
    ended, and the outcome snapshot carries the record, tri-state."""
    from platterpus.ripper_ending import STATE_READ, RipperEnding

    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        failure_hint="",
        ripper_exit_code=1,
        ripper_ending=RipperEnding(
            STATE_READ, exit_code=1, interrupted=True, interrupted_by="SIGTERM"
        ),
    )
    window._last_rip_error = None

    window._finish_rip(success=False, log_path="")

    status = window._rip_progress.current_status()
    assert status.endswith("cyanrip's own record: interrupted by SIGTERM (exit 1)."), (
        status
    )
    record = window._last_outcome["ripper_record"]
    assert (record["state"], record["interrupted_by"]) == (STATE_READ, "SIGTERM")


def test_a_finished_rip_the_record_calls_interrupted_says_both(
    teardown_threads,
) -> None:
    """Where the record and our own reading disagree, both are said, marked."""
    from platterpus.ripper_ending import STATE_READ, RipperEnding

    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        failure_hint="",
        ripper_exit_code=0,
        ripper_ending=RipperEnding(
            STATE_READ, exit_code=0, interrupted=True, interrupted_by="SIGINT"
        ),
    )

    window._finish_rip(success=True, log_path="")

    status = window._rip_progress.current_status()
    assert "⚠ Platterpus recorded the rip as finished" in status, status
    assert "interrupted by SIGINT" in status
    assert window._last_outcome["ripper_record"]["disagreements"]


def test_the_workers_hint_still_wins_when_it_has_one(teardown_threads) -> None:
    """Ordering is unchanged: a tailored hint scraped from the ripper's output
    still outranks the raw error line. This is the *fallback* that was missing, not
    a new precedence."""
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        failure_hint="Track 3 couldn't be read after repeated tries."
    )
    window._on_rip_error("cyanrip: some lower-level noise")

    window._finish_rip(success=False, log_path="")

    assert "Track 3" in window._rip_progress.current_status()


def test_a_report_rewrite_does_not_empty_the_rippers_captured_output(
    teardown_threads, tmp_path: Path
) -> None:
    """The report is written MORE than once, and the later writes used to blank it.

    Found in a real rig artifact (2026-08-04): a clean 14/14 rip whose
    `artifacts.ripper_stdout` was `{"path": null, "exists": false}` — while that
    block's own `source` string promised *"complete even when the ripper was
    killed"*. Accurate about the mechanism, false about the file.

    The mechanism: the first write happens in `_finish_rip` while the worker is
    alive; `_on_rip_finished`'s `finally` then sets `_rip_worker = None`; and every
    post-rip step (FLAC verify, transcode, CTDB, the self-check) triggers a debounced
    re-write that read `getattr(self._rip_worker, "captured_stdout", "")` — i.e.
    nothing. FLAC verify is on by default and the self-check always runs, so the file
    the user actually ships always lost it.

    This asserts the *second* write, with the worker already gone, which is the state
    that was broken.
    """
    window = teardown_threads()
    out = tmp_path / "Artist" / "Album"
    out.mkdir(parents=True)
    log_file = out / "rip.log"
    log_file.write_text("cyanrip 0.9.4-rc1" + chr(10), encoding="utf-8")

    window._last_ripper_stdout = (
        "cyanrip 0.9.4-rc1+platterpus.5-beta.1"
        + chr(10)
        + "Track 1 ripped and encoded successfully!"
        + chr(10)
    )
    # THE STATE THAT WAS BROKEN: the worker is gone, exactly as it is for every
    # re-write after the first.
    window._rip_worker = None

    window._write_rip_report(
        window._capture_post_rip_record(
            RipLog(log_creator="cyanrip 0.9.4-rc1"), log_file
        )
    )

    # The write is asynchronous now; wait for it before reading the

    # file, the same way closeEvent does.

    assert report_writer.writer().flush(), "report write timed out"

    report = json.loads((out / "rip.platterpus.json").read_text(encoding="utf-8"))
    stdout_block = (report["artifacts"] or {}).get("ripper_stdout") or {}
    assert "Track 1 ripped and encoded successfully!" in (
        stdout_block.get("text") or ""
    ), (
        "the re-write emptied the ripper's captured output — the kill-proof "
        "artifact is only in the FIRST write again"
    )


def test_cyanrips_records_reach_every_report_write_and_the_failure_report(
    teardown_threads, tmp_path: Path
) -> None:
    """R160: the records the worker read whole are snapshotted at finish, so a
    re-write with the worker gone still embeds them, and so does the report for a
    rip that left no log, the case where the record is the only evidence."""
    from platterpus.record_embed import DESCRIBES_ALBUM, parse_embedded

    window = teardown_threads()
    out = tmp_path / "Artist" / "Album"
    out.mkdir(parents=True)
    log_file = out / "rip.log"
    log_file.write_text("cyanrip 0.9.4-rc1" + chr(10), encoding="utf-8")
    data = b'{"schema": "cyanrip-diagnostics/14", "exit_code": 64, "rip": null}'
    record = parse_embedded(data, describes=DESCRIBES_ALBUM, file="r.json")
    # The snapshot `_finish_rip` takes off the worker, exactly as it reads it.
    window._rip_worker = SimpleNamespace(ripper_diagnostics=(record,))
    window._last_ripper_diagnostics = window._rip_worker.ripper_diagnostics
    window._rip_worker = None

    window._write_rip_report(
        window._capture_post_rip_record(
            RipLog(log_creator="cyanrip 0.9.4-rc1"), log_file
        )
    )
    assert report_writer.writer().flush(), "report write timed out"
    report = json.loads((out / "rip.platterpus.json").read_text(encoding="utf-8"))
    embedded = report["ripper_diagnostics"]["records"][0]["record"]
    assert embedded == json.loads(data)

    window._write_minimal_failure_report(SimpleNamespace(output_dir=str(out)))
    assert report_writer.writer().flush(), "report write timed out"
    failure = json.loads(
        (out / "platterpus-rip-failure.platterpus.json").read_text(encoding="utf-8")
    )
    assert failure["ripper_diagnostics"]["records"][0]["record"]["exit_code"] == 64


def test_the_failure_report_embeds_the_rippers_output_and_the_debug_log(
    teardown_threads, tmp_path: Path
) -> None:
    """The #1 diagnosability gap, ranked by the 2026-08-04 surfacing audit.

    This report exists for the rips that produced no log at all — precisely the
    most-broken ones. It passed no ``artifacts=`` and no ``debug_log=``, so on
    exactly those rips:

      * the worker's ``captured_stdout`` — built with a head, a counted elision and
        a tail *specifically to survive a kill* — was discarded;
      * the always-DEBUG session buffer was not embedded;
      * and ``log.txt`` is INFO by default while every ripper line is written with
        ``log.debug``, so it was not on disk either.

    The ripper's entire output existed in memory, in a variable the code already
    knew how to serialise, and reached nothing. Asserts the *content*, not the
    presence of a key, so an empty embed cannot satisfy it.
    """
    window = teardown_threads()
    out = tmp_path / "Artist" / "Album"
    # INSTALL THE REAL SESSION BUFFER. Production always has one (`configure_logging`
    # installs it at startup, always at DEBUG regardless of the log-file toggle); the
    # test harness does not, and asserting against a harness with no buffer would have
    # tested nothing — "what does my stand-in do that the real thing does not".
    buffer = SessionLogBuffer()
    set_session_buffer(buffer)
    pkg_log = logging.getLogger("platterpus")
    pkg_log.addHandler(buffer)
    was = pkg_log.level
    # DEBUG on the LOGGER, not only the handler: `configure_logging` sets the
    # package logger to DEBUG in production precisely so the buffer sees every
    # ripper line even when the log FILE is at INFO. A test that left the logger at
    # its default would have proved nothing about the path that matters.
    pkg_log.setLevel(logging.DEBUG)
    try:
        pkg_log.debug("cyanrip │ a line only DEBUG carries")
    finally:
        pkg_log.removeHandler(buffer)
        pkg_log.setLevel(was)
    window._rip_worker = SimpleNamespace(
        captured_stdout="cyanrip 0.9.4\ncyanrip: Unable to open device /dev/sr0!\n"
    )
    window._last_outcome = rip_report.build_outcome(
        status="failed", failure_hint="Unable to open device"
    )

    window._write_minimal_failure_report(SimpleNamespace(output_dir=str(out)))
    assert report_writer.writer().flush(), "report write timed out"

    written = out / "platterpus-rip-failure.platterpus.json"
    assert written.exists(), "no failure report was written at all"
    report = json.loads(written.read_text(encoding="utf-8"))

    # (1) The ripper's own words — the thing that was discarded.
    stdout_block = (report["artifacts"] or {}).get("ripper_stdout") or {}
    assert "Unable to open device /dev/sr0" in (stdout_block.get("text") or ""), (
        "the ripper's captured stdout did not reach the failure report"
    )
    # (2) The session DEBUG log, which `log.txt` does not carry by default.
    assert report["debug"] is not None, "the session debug log was not embedded"
    lines = report["debug"].get("lines") or []
    # NOT just "a list exists": the DEBUG line must actually be in it. An empty
    # list would satisfy a presence check while carrying nothing.
    assert any("a line only DEBUG carries" in line for line in lines), (
        "the session DEBUG buffer's lines did not reach the failure report"
    )
    # (3) And the enumerated diagnostics block travels with it.
    assert "diagnostics" in report
    set_session_buffer(None)


def test_the_failure_report_still_writes_when_there_is_no_captured_output(
    teardown_threads, tmp_path: Path
) -> None:
    """The fix's own new state: two extra embeds are two extra ways to fail.

    Each is guarded separately so a stdout capture that cannot be built cannot cost
    us the report it was meant to explain. `artifacts` is `null` rather than a
    fabricated empty block — "we had nothing" and "we had it and dropped it" must
    not render the same way.
    """
    window = teardown_threads()
    out = tmp_path / "Artist" / "Album"
    window._rip_worker = SimpleNamespace(captured_stdout="")
    window._last_outcome = rip_report.build_outcome(status="failed")

    window._write_minimal_failure_report(SimpleNamespace(output_dir=str(out)))
    assert report_writer.writer().flush(), "report write timed out"

    report = json.loads(
        (out / "platterpus-rip-failure.platterpus.json").read_text(encoding="utf-8")
    )
    assert report["artifacts"] is None
    assert report["outcome"]["status"] == "failed"


def test_a_written_failure_report_is_announced_at_warning_with_its_path(
    teardown_threads, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """It logged at INFO — the level `log.txt` keeps, but not the level a reader
    scanning for problems looks at — and the user was never told the file existed
    or where it was."""
    window = teardown_threads()
    out = tmp_path / "Artist" / "Album"
    window._rip_worker = SimpleNamespace(captured_stdout="boom\n")
    window._last_outcome = rip_report.build_outcome(status="failed")

    with caplog.at_level(logging.WARNING):
        window._write_minimal_failure_report(SimpleNamespace(output_dir=str(out)))
        # The writer thread logs it once the file lands (TASKS R403: off-thread).
        assert report_writer.writer().flush(), "report write timed out"

    assert "platterpus-rip-failure.platterpus.json" in caplog.text
    assert "wrote a rip-failure report (a failed rip)" in caplog.text
    # And on screen, not only in the log: where it is going, said before it lands.
    shown = window._rip_progress._log_view.toPlainText()
    assert "A report of this failed rip is being written to" in shown
    assert "platterpus-rip-failure.platterpus.json" in shown


def test_completion_notification_is_skipped_when_turned_off(teardown_threads) -> None:
    """The setting is honoured before anything else happens — no tray is created
    for a user who opted out."""
    window = teardown_threads(config=Config(notify_on_completion=False))

    window._notify_rip_complete(True, "Done.")

    assert window._tray_icon is None


def test_completion_notification_is_skipped_for_a_user_cancel(
    teardown_threads,
) -> None:
    """You just pressed Cancel; you do not need a toast telling you so."""
    window = teardown_threads()
    window._rip_cancelled = True

    window._notify_rip_complete(False, "Rip cancelled by user.")

    assert window._tray_icon is None


def test_completion_notification_degrades_when_there_is_no_system_tray(
    teardown_threads, monkeypatch
) -> None:
    """A desktop with no usable tray has nowhere to post the toast. That must be
    a logged no-op, never an exception out of the finish handler."""
    from PySide6.QtWidgets import QSystemTrayIcon

    monkeypatch.setattr(
        QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False)
    )
    window = teardown_threads()

    window._notify_rip_complete(True, "Done.")  # must not raise

    assert window._ensure_tray_icon() is None


def test_completion_notification_posts_through_the_tray_icon(
    teardown_threads, monkeypatch
) -> None:
    """The success path, and the reason it is worth a test: the notification's
    whole audience is a user who walked away, so "did it fire?" has to be
    answerable — v0.5.12 broke notifications inside a swallowed AttributeError."""
    posted: list[tuple[str, str]] = []
    window = teardown_threads()
    monkeypatch.setattr(
        window,
        "_ensure_tray_icon",
        lambda: SimpleNamespace(
            showMessage=lambda title, body, icon, ms: posted.append((title, body))
        ),
    )

    window._notify_rip_complete(True, "Bit-perfect: all 12 tracks verified")

    assert len(posted) == 1
    assert "12 tracks" in posted[0][1]


def test_completion_notification_carries_no_markup_to_the_server(
    teardown_threads, monkeypatch
) -> None:
    """TASKS R87 item 1, asserted where the toast is SENT, not where it is built.

    The failure hint can quote the ripper. A notification server advertising
    ``body-markup`` reads ``<`` and ``&`` as markup, so what reaches
    ``showMessage`` must carry neither, while the words survive."""
    posted: list[tuple[str, str]] = []
    window = teardown_threads()
    monkeypatch.setattr(
        window,
        "_ensure_tray_icon",
        lambda: SimpleNamespace(
            showMessage=lambda title, body, icon, ms: posted.append((title, body))
        ),
    )

    window._notify_rip_complete(
        False, 'cyanrip: <a href="https://x.invalid">open</a> <img src=x> &amp; done'
    )

    assert len(posted) == 1
    title, body = posted[0]
    for text in (title, body):
        assert not set("<>&") & set(text), text
    assert "open" in body and "done" in body


def test_tray_icon_is_created_once_and_reused(teardown_threads, monkeypatch) -> None:
    """`showMessage` needs a live tray icon, so it is cached — a second toast
    must not add a second icon to the user's system tray."""
    from PySide6.QtWidgets import QSystemTrayIcon

    monkeypatch.setattr(
        QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True)
    )
    window = teardown_threads()

    first = window._ensure_tray_icon()
    second = window._ensure_tray_icon()

    assert first is not None and first is second


def test_finish_refuses_to_run_post_rip_steps_when_the_log_is_missing(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """Regression (audit 2026-07-29): a successful rip whose `.log` could not be
    found used to fall back to `params.output_dir` — the configured output ROOT.
    Every post-rip step walks that folder recursively, so tagging, colon-restore,
    re-compress, transcode and the checksum manifest were pointed at the user's
    ENTIRE library. Reachable: `_find_log_path` filters by wall-clock mtime, so a
    backward NTP step during a long rip drops the log it just wrote."""
    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            drive_setup_prompted=True,
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
        )
    )
    window._active_rip_params = _params(tmp_path, unknown=True)
    started: list[Path] = []
    monkeypatch.setattr(
        window,
        "_start_post_rip_processing",
        lambda rip_dir, **kw: started.append(rip_dir),
    )

    window._on_rip_finished(True, "")  # success, but no log path at all

    assert started == [], "post-rip steps must not be scoped to the output root"
    status = window._rip_progress.current_status()
    assert "could not find the rip log" in status
    assert "post-rip checks were skipped" in status


def test_a_missing_log_names_the_folder_that_left(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """TASKS R436: *"Your audio is in the output folder"* was false of a folder
    deleted or moved while the disc was read; the sentence names what happened."""
    from types import SimpleNamespace

    from platterpus.folder_watch import DELETED, PRESENT, FolderFate

    window = teardown_threads(
        config=Config(host_setup_prompted=True, drive_setup_prompted=True)
    )
    said: list[str] = []
    monkeypatch.setattr(window._rip_progress, "set_status", said.append)
    for fate, wanted in (
        (FolderFate(DELETED), "was deleted while the disc was being read"),
        (FolderFate(PRESENT), "Your audio is in the output folder."),
        (None, "Your audio is in the output folder."),
    ):
        said.clear()
        window._active_rip_params = _params(tmp_path, unknown=True)
        window._rip_worker = SimpleNamespace(
            output_fate=fate, failure_hint="", needs_unknown_retry=False
        )
        window._on_rip_finished(True, "")
        lost = [text for text in said if "could not find the rip log" in text]
        assert len(lost) == 1 and wanted in lost[0], (fate, said)


def test_finish_survives_a_log_path_that_cannot_be_read(
    teardown_threads, tmp_path: Path
) -> None:
    """The `except OSError` arm of the render block: a log path that is a
    DIRECTORY (or has been swapped out from under us) must not abort the chain —
    the rip state has to be cleared regardless, or shutdown treats a finished rip
    as live and leaves the drive spinning."""
    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            drive_setup_prompted=True,
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
        )
    )
    window._active_rip_params = _params(tmp_path, unknown=False)
    album = tmp_path / "Artist" / "Album"
    album.mkdir(parents=True)
    unreadable = album / "Album.log"
    unreadable.mkdir()  # a directory where a file is expected

    window._on_rip_finished(True, str(unreadable))

    report_writer.writer().flush()  # the report write is off-thread now

    assert window._rip_thread is None
    assert window._active_rip_params is None


def test_finish_writes_a_minimal_report_for_a_failure_with_no_log(
    teardown_threads, tmp_path: Path
) -> None:
    """The most-broken rips used to be the LEAST diagnosable: a hard failure
    before any output wrote no report at all. A minimal one lands beside the
    intended output folder carrying the outcome, settings and environment."""
    import json

    window = teardown_threads()
    window._active_rip_params = _params(tmp_path, unknown=False)
    window._on_rip_error("cyanrip: device busy")

    window._on_rip_finished(False, "")

    report_writer.writer().flush()  # the report write is off-thread now

    report_file = tmp_path / "platterpus-rip-failure.platterpus.json"
    assert report_file.exists()
    report = json.loads(report_file.read_text())
    assert report["outcome"]["status"] == "failed"
    assert "device busy" in (report["outcome"]["failure_hint"] or "")


def test_a_cancelled_rip_with_no_log_still_writes_its_minimal_report(
    teardown_threads, tmp_path: Path
) -> None:
    """Reversed on 2026-12-21 (TASKS R403): a cancel with no log writes the report
    too, and the status line still calls the rip cancelled, never failed."""
    window = teardown_threads()
    window._active_rip_params = _params(tmp_path, unknown=False)
    window._rip_cancelled = True

    window._on_rip_finished(False, "")

    assert report_writer.writer().flush(), "report write timed out"

    report = json.loads(
        (tmp_path / "platterpus-rip-failure.platterpus.json").read_text("utf-8")
    )
    assert report["outcome"]["status"] == "cancelled"
    assert "cancelled" in window._rip_progress.current_status().lower()


def test_a_manual_cover_choice_forces_an_embed_even_with_art_turned_off(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """ "Set cover art from file…" is an explicit user choice, so it is honoured
    even when automatic cover art is off — otherwise the pick silently does
    nothing."""
    album, log_file = _album_with_leftovers(tmp_path)
    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            drive_setup_prompted=True,
            cover_art="",  # automatic art OFF
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
        )
    )
    window._active_rip_params = _params(tmp_path, unknown=False)
    window._manual_cover_path = str(tmp_path / "mine.png")
    kwargs: list[dict] = []
    monkeypatch.setattr(
        window,
        "_start_post_rip_processing",
        lambda rip_dir, **kw: kwargs.append(kw),
    )

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now

    assert kwargs and kwargs[0]["embed"] is True
    assert kwargs[0]["local_cover_path"] == str(tmp_path / "mine.png")


def test_library_move_refuses_to_relocate_the_whole_output_root(
    teardown_threads, tmp_path: Path
) -> None:
    """When the album folder could not be identified, `rip_dir` IS the output
    root — "moving" it would relocate the user's entire workspace into the
    library. This is the one place that hazard was already understood."""
    window = teardown_threads(
        config=Config(library_dir=str(tmp_path / "library"), output_dir=str(tmp_path))
    )
    params = _params(tmp_path, unknown=False)

    window._maybe_schedule_library_move(tmp_path, params)

    assert window._pending_library_move is None
    assert window._library_move_timer.isActive() is False


def test_library_move_poll_stops_itself_when_nothing_is_pending(
    teardown_threads,
) -> None:
    """A stray poll (the timer outliving its move) must disarm rather than spin."""
    window = teardown_threads()
    window._pending_library_move = None
    window._library_move_timer.start()

    window._poll_library_move()

    assert window._library_move_timer.isActive() is False


def test_library_move_is_abandoned_when_a_newer_rip_starts(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """Moving album A's folder while album B's post-rip state is live would race
    B, so a generation change abandons the move: A simply stays in the output
    folder, which is safe and visible."""
    from platterpus import library_move as _lm

    moved: list[object] = []
    monkeypatch.setattr(
        _lm, "move_album_folder", lambda src, dst, *, stop: moved.append((src, dst))
    )
    window = teardown_threads()
    album = tmp_path / "Artist" / "Album"
    album.mkdir(parents=True)
    window._pending_library_move = (album, tmp_path / "lib", window._rip_generation - 1)
    window._library_move_timer.start()

    window._poll_library_move()

    assert window._pending_library_move is None
    assert window._library_move_timer.isActive() is False
    assert moved == []


def test_library_move_keeps_polling_while_a_check_is_still_running(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """The gate's whole job: never hand a vanished path to a live verify."""
    import threading as _threading

    from platterpus import library_move as _lm

    moved: list[object] = []
    monkeypatch.setattr(
        _lm, "move_album_folder", lambda src, dst, *, stop: moved.append((src, dst))
    )
    window = teardown_threads()
    album = tmp_path / "Artist" / "Album"
    album.mkdir(parents=True)
    release = _threading.Event()
    busy = _threading.Thread(target=release.wait, daemon=True)
    busy.start()
    window._ctdb_thread = busy
    window._pending_library_move = (album, tmp_path / "lib", window._rip_generation)
    window._library_move_timer.start()

    try:
        window._poll_library_move()
        assert window._pending_library_move is not None  # still armed
        assert moved == []
    finally:
        release.set()
        busy.join(timeout=5)
        window._library_move_timer.stop()


def test_library_move_failure_reports_without_alarming(teardown_threads) -> None:
    """The rip already succeeded, so a failed move is news, not an emergency —
    the album just stays where it is."""
    window = teardown_threads()

    window._on_library_moved(
        window._rip_generation,
        SimpleNamespace(ok=False, destination=None, message="Permission denied"),
    )

    line = window._rip_progress._log_view.toPlainText()
    assert "Library move failed" in line and "Permission denied" in line


def test_library_move_success_repoints_the_view_log_button(
    teardown_threads, tmp_path: Path
) -> None:
    """After the folder moves, every button that pointed into it has to follow —
    otherwise "View log" opens a path that no longer exists."""
    window = teardown_threads()
    old_dir = tmp_path / "out" / "Artist" / "Album"
    old_dir.mkdir(parents=True)
    window._last_rip_log_file = old_dir / "Album.log"
    record = window._capture_post_rip_record(None, old_dir / "Album.log")
    new_dir = tmp_path / "library" / "Artist" / "Album"

    window._on_library_moved(
        window._rip_generation,
        SimpleNamespace(ok=True, destination=new_dir, message=""),
    )

    assert window._last_rip_log_file == new_dir / "Album.log"
    # The album's OWN record follows the folder too: a late post-rip result
    # rewrites this report, and it must land in the new home rather than
    # recreating the old one.
    assert record.log_file == new_dir / "Album.log"
    assert "filed in your library" in window._rip_progress._log_view.toPlainText()


def test_rip_as_unknown_requires_a_drive_first(teardown_threads, monkeypatch) -> None:
    """The unknown-album flow needs a device to rip from, so it stops with an
    explanation instead of opening a dialog that cannot lead anywhere."""
    from PySide6.QtWidgets import QMessageBox

    warned: list[str] = []
    monkeypatch.setattr(
        message_boxes,
        "warning",
        lambda *a, **k: warned.append(a[2]) or QMessageBox.StandardButton.Ok,
    )
    window = teardown_threads()
    opened: list[bool] = []
    monkeypatch.setattr(
        window, "open_unknown_album_dialog", lambda: opened.append(True) or True
    )
    monkeypatch.setattr(
        window._drive_picker, "current_device", lambda: "", raising=False
    )

    window._on_rip_as_unknown()

    assert opened == []
    assert warned and "drive" in warned[0].lower()


def test_accepting_the_unknown_album_dialog_arms_unknown_mode(
    teardown_threads, monkeypatch
) -> None:
    """Accepting the dialog is what lets Start proceed without a MusicBrainz
    release, and it stashes the Picard preference for after the rip."""
    from PySide6.QtWidgets import QDialog

    from platterpus.ui import main_window_picker as mwr

    class _Dialog:
        # The real dialog's flag: no newer scan closed this one (TASKS R400).
        superseded = False

        def __init__(self, **kwargs) -> None:
            pass

        # `window_modality.run_window_modal` reads the parent before `exec()`;
        # the stand-in has none, so nothing about its modality is set (TASKS R348).
        def parentWidget(self) -> None:  # Qt API
            return None

        def exec(self) -> int:
            return QDialog.DialogCode.Accepted

        def auto_launch_picard(self) -> bool:
            return True

    monkeypatch.setattr(mwr, "UnknownAlbumDialog", _Dialog)
    window = teardown_threads()

    assert window.open_unknown_album_dialog() is True
    assert window._pending_picard_launch is True
    # The dialog says so: the titles are typed after it closes, before Start.
    assert window._rip_thread is None, "accepting it started a rip"


def test_declining_the_unknown_album_dialog_changes_nothing(
    teardown_threads, monkeypatch
) -> None:
    """The floor: a cancelled dialog must not leave unknown mode armed."""
    from PySide6.QtWidgets import QDialog

    from platterpus.ui import main_window_picker as mwr

    class _Dialog:
        # The real dialog's flag: no newer scan closed this one (TASKS R400).
        superseded = False

        def __init__(self, **kwargs) -> None:
            pass

        # `window_modality.run_window_modal` reads the parent before `exec()`;
        # the stand-in has none, so nothing about its modality is set (TASKS R348).
        def parentWidget(self) -> None:  # Qt API
            return None

        def exec(self) -> int:
            return QDialog.DialogCode.Rejected

    monkeypatch.setattr(mwr, "UnknownAlbumDialog", _Dialog)
    window = teardown_threads()

    assert window.open_unknown_album_dialog() is False


def test_measured_cache_defeat_fills_a_gap_but_never_overwrites_the_log(
    teardown_threads, monkeypatch
) -> None:
    """cyanrip logs no cache line, so the parsed value is None and our own
    measured verdict fills it. It must ONLY fill a gap — a log that carried the
    fact is real data and is left exactly as parsed."""
    from platterpus.drive_profiles import DriveProfile
    from platterpus.parsers.rip_log import RipLog, RippingInfo

    window = teardown_threads()
    drive = DriveDescriptor(
        device="/dev/sr0", vendor="PIONEER", model="BD-RW BDR-209D", release="1.34"
    )
    monkeypatch.setattr(
        window._drive_picker, "current_drive", lambda: drive, raising=False
    )
    fingerprint = window._fingerprint_for(drive)[0]
    # A MEASURED cache-defeat verdict on record for this exact drive (the
    # cd-paranoia `-A` probe result, KDD-29).
    window._drive_profiles.upsert(
        DriveProfile(
            fingerprint=fingerprint,
            vendor=drive.vendor,
            model=drive.model,
            cache_defeat=True,
        )
    )

    filled = window._inject_measured_cache_defeat(
        RipLog(ripping_info=RippingInfo(defeat_audio_cache=None))
    )
    assert filled.ripping_info.defeat_audio_cache is True

    kept = window._inject_measured_cache_defeat(
        RipLog(ripping_info=RippingInfo(defeat_audio_cache=False))
    )
    assert kept.ripping_info.defeat_audio_cache is False  # never overwritten


def test_cache_defeat_injection_is_a_no_op_with_no_drive_selected(
    teardown_threads, monkeypatch
) -> None:
    """Best-effort enrichment: with no drive there is no measurement to inject,
    and the finish handler must carry on rather than raise."""
    from platterpus.parsers.rip_log import RipLog, RippingInfo

    window = teardown_threads()
    monkeypatch.setattr(
        window._drive_picker, "current_drive", lambda: None, raising=False
    )
    original = RipLog(ripping_info=RippingInfo(defeat_audio_cache=None))

    assert window._inject_measured_cache_defeat(original) is original


def test_the_post_rip_result_handlers_ignore_a_payload_of_the_wrong_type(
    teardown_threads,
) -> None:
    """Every `_on_*_done` slot is reachable from a queued `Signal(int, object)`,
    so it type-checks its payload and drops anything else. Pinned because a slot
    that trusted the payload would crash the GUI thread from a worker's mistake."""
    window = teardown_threads()
    record = window._open_post_rip_record()
    for handler in (
        window._on_checksums_done,
        window._on_flac_verified,
        window._on_transcoded,
        window._on_derived_verified,
        window._on_tagging_done,
        window._on_cover_art_done,
    ):
        handler(window._rip_generation, object())  # must not raise
    # None of them recorded anything either: an unrecognised payload is dropped,
    # not stored (a stored junk payload would reach the JSON report). Asserted
    # against the ALBUM'S record, which is where a result now lands — checking
    # the window's own attributes would pass while the junk sat in the report.
    for attr in (
        "checksums",
        "audio_md5",
        "flac_verify",
        "transcode",
        "derived_verify",
        "tagging",
        "cover_art",
    ):
        assert getattr(record, attr) is None, f"{attr} stored a junk payload"


def test_a_destroyed_window_does_not_break_a_late_post_rip_emit(
    teardown_threads,
) -> None:
    """The guarded-emit contract: a daemon that finishes after the window is gone
    swallows the RuntimeError Qt raises, because there is nothing left to update
    and an exception on a daemon thread is a crash nobody can act on."""
    window = teardown_threads()

    class _DeadSignal:
        # Same arity as the real `Signal(int, object)` — a stand-in taking a
        # single argument would raise TypeError instead of the RuntimeError this
        # test exists to pin, and would pass for the wrong reason.
        def emit(self, _generation: int, _payload: object) -> None:
            raise RuntimeError("Internal C++ object already deleted.")

    thread = window._launch_post_rip_daemon(
        compute=lambda _sc: {"ok": "yes"},
        signal=_DeadSignal(),
        thread_attr="_checksums_thread",
    )
    thread.join(timeout=10)

    assert not thread.is_alive()
    assert window._post_rip_failure_summary() == ""  # a dead window is not a crash


# --- Finish-path enrichment: making the log describe the SHIPPED bytes -------
#
# KDD-30. The album's whole-disc `.log` records only the FIRST read pass, so when
# the per-track auto-fix re-rips a track and swaps the better read into the album,
# every surface rendered from that log is describing bytes that were thrown away.
# Real-hardware bug, 2026-07-26 (tracks 3 and 5 of the Police disc).


def _ar(result: str, confidence: int = 10) -> AccurateRipResult:
    return AccurateRipResult(version=2, result=result, confidence=confidence)


def test_a_swapped_in_rerip_replaces_the_first_passs_measured_fields(
    teardown_threads,
) -> None:
    """The shipped read's own CRC/status/read-count win over the discarded pass's,
    while the album's identity fields (number, filename) stay put — the re-rip ran
    in a throwaway directory under the same track number."""
    window = teardown_threads()
    first_pass = TrackResult(
        number=3,
        filename="03 - Walking On The Moon.flac",
        copy_crc="DEAD0001",
        status="suspicious",
        rip_count=8,
    )
    window._last_swapped_tracks = {
        3: TrackResult(
            number=3,
            filename="track03.flac",
            copy_crc="BEEF0002",
            status="ok",
            rip_count=3,
        )
    }
    window._last_retried_tracks = [{"track": 3, "converged": True, "replaced": True}]

    merged = window._apply_auto_fix_results(RipLog(tracks=(first_pass,)))

    track = merged.tracks[0]
    assert track.copy_crc == "BEEF0002"  # the bytes on disk
    assert track.status == "ok" and track.rip_count == 3
    assert track.filename == "03 - Walking On The Moon.flac"  # identity kept
    assert track.secure_rerip_converged is True


def test_a_swapped_in_rerip_never_inherits_the_discarded_reads_verification(
    teardown_threads,
) -> None:
    """The one that matters most: an AccurateRip verdict is a claim that a shared
    database confirmed SPECIFIC BYTES. The first pass's verdict confirmed the bytes
    we threw away, so if the re-rip's log reported none, the shipped file's verdict
    becomes UNKNOWN — never inherited. A stale "verified" is the single worst thing
    this program can say."""
    window = teardown_threads()
    first_pass = TrackResult(
        number=5,
        filename="05 - Roxanne.flac",
        copy_crc="DEAD0005",
        test_crc="DEAD0005",
        accuraterip_v2=_ar("accurately ripped", 200),
    )
    # The re-rip's log reported a CRC but no AccurateRip result and no Test CRC.
    window._last_swapped_tracks = {
        5: TrackResult(number=5, filename="track05.flac", copy_crc="BEEF0005")
    }
    window._last_retried_tracks = [{"track": 5, "converged": True, "replaced": True}]

    track = window._apply_auto_fix_results(RipLog(tracks=(first_pass,))).tracks[0]

    assert track.copy_crc == "BEEF0005"
    assert track.accuraterip_v2 is None, "inherited a verification it never earned"
    assert track.test_crc in (None, ""), "half of a two-reads-agree pair, inherited"


def test_a_field_the_rerip_did_not_report_keeps_the_first_passs_value(
    teardown_threads,
) -> None:
    """The deliberate opposite rule for DESCRIPTIVE fields: an unreported field
    parses as None, and letting that overwrite a known fact would DELETE
    information — worse than the stale value being fixed."""
    window = teardown_threads()
    first_pass = TrackResult(
        number=1,
        filename="01 - A.flac",
        copy_crc="DEAD",
        peak_level=0.83,
        extraction_quality=99.8,
    )
    window._last_swapped_tracks = {1: TrackResult(number=1, copy_crc="BEEF")}
    window._last_retried_tracks = [{"track": 1, "converged": True, "replaced": True}]

    track = window._apply_auto_fix_results(RipLog(tracks=(first_pass,))).tracks[0]

    assert track.peak_level == 0.83 and track.extraction_quality == 99.8


def test_a_rerip_that_never_converged_is_recorded_as_not_reproducible(
    teardown_threads,
) -> None:
    """Measured non-reproducibility must be recorded as False, because cyanrip's
    own health line stays "No errors occurred" for it — so silence would let it
    pass as clean."""
    window = teardown_threads()
    window._last_retried_tracks = [{"track": 2, "converged": False, "replaced": False}]

    track = window._apply_auto_fix_results(
        RipLog(tracks=(TrackResult(number=2, filename="02 - B.flac"),))
    ).tracks[0]

    assert track.secure_rerip_converged is False


def test_a_rerip_that_converged_but_was_not_swapped_in_claims_nothing(
    teardown_threads,
) -> None:
    """Under-claim in BOTH directions: the shipped bytes are still the first pass,
    so neither "corroborated" nor "not reproducible" has been earned."""
    window = teardown_threads()
    window._last_retried_tracks = [{"track": 4, "converged": True, "replaced": False}]

    track = window._apply_auto_fix_results(
        RipLog(tracks=(TrackResult(number=4, filename="04 - D.flac"),))
    ).tracks[0]

    assert track.secure_rerip_converged is None


def test_auto_fix_enrichment_is_a_no_op_on_an_ordinary_rip(teardown_threads) -> None:
    """The floor: with no auto-fix history the parsed log is returned untouched
    (identity, not a rebuilt copy), so the common path costs nothing."""
    window = teardown_threads()
    window._last_retried_tracks = []
    window._last_swapped_tracks = {}
    original = RipLog(tracks=(TrackResult(number=1, filename="01 - A.flac"),))

    assert window._apply_auto_fix_results(original) is original


def test_auto_fix_enrichment_survives_a_malformed_history(teardown_threads) -> None:
    """Best-effort: the worker's history is plain dicts, so a shape change must
    degrade to "no enrichment" rather than abort the whole finish handler."""
    window = teardown_threads()
    window._last_retried_tracks = ["not a dict"]
    window._last_swapped_tracks = {}
    original = RipLog(tracks=(TrackResult(number=1, filename="01 - A.flac"),))

    assert window._apply_auto_fix_results(original) is original  # no raise


def test_a_non_integer_track_number_in_the_history_is_skipped(teardown_threads) -> None:
    """The history is external-ish data (JSON round-trips through the report), so
    a non-integer track key is ignored rather than trusted as a dict key."""
    window = teardown_threads()
    window._last_retried_tracks = [{"track": "3", "converged": False}]
    window._last_swapped_tracks = {}
    original = RipLog(tracks=(TrackResult(number=3, filename="03 - C.flac"),))

    assert window._apply_auto_fix_results(original) is original


# --- Finish-path: read-offset provenance and timing enrichment ---------------


def test_an_accuraterip_match_confirms_the_applied_read_offset(
    teardown_threads, monkeypatch
) -> None:
    """KDD-31, our honest analogue of EAC's Key-Disc offset finder: if a track
    verified against the AccurateRip consensus, the offset that produced it is
    empirically right on THIS drive — a stronger claim than one key disc, and it
    re-earns itself on every matching rip."""
    window = teardown_threads(config=Config(override_read_offset=True, read_offset=667))
    drive = DriveDescriptor(
        device="/dev/sr0", vendor="PIONEER", model="BD-RW BDR-209D", release="1.34"
    )
    monkeypatch.setattr(
        window._drive_picker, "current_drive", lambda: drive, raising=False
    )
    facts: list[tuple[int, OffsetSource]] = []
    monkeypatch.setattr(
        window,
        "_record_drive_fact",
        lambda d, offset_value, source: facts.append((offset_value, source)),
    )
    matched = RipLog(
        tracks=(TrackResult(number=1, accuraterip_v2=_ar("accurately ripped", 42)),)
    )

    # The offset THIS rip handed cyanrip, set by `_finish_rip` before the
    # confirmation runs; the config is no longer what a rip used (2026-11-12).
    window._last_read_offset_effective = 667

    window._confirm_offset_from_accuraterip(matched)

    assert facts == [(667, OffsetSource.ACCURATERIP_CONFIRMED)]


def test_no_offset_confirmation_without_an_accuraterip_match(
    teardown_threads, monkeypatch
) -> None:
    """The floor: a disc that matched nothing proves nothing about the offset, so
    nothing may be promoted. (A CD-R or an unsubmitted pressing looks like this.)"""
    window = teardown_threads(config=Config(override_read_offset=True, read_offset=667))
    facts: list[object] = []
    monkeypatch.setattr(window, "_record_drive_fact", lambda *a, **k: facts.append(a))

    window._confirm_offset_from_accuraterip(RipLog(tracks=(TrackResult(number=1),)))

    assert facts == []


def test_no_offset_confirmation_when_no_offset_override_was_applied(
    teardown_threads, monkeypatch
) -> None:
    """With no explicit offset applied there is no value to attribute the match
    to, so the promotion would be recording a number the rip never used."""
    window = teardown_threads(config=Config(override_read_offset=False))
    facts: list[object] = []
    monkeypatch.setattr(window, "_record_drive_fact", lambda *a, **k: facts.append(a))

    window._confirm_offset_from_accuraterip(
        RipLog(tracks=(TrackResult(number=1, accuraterip_v2=_ar("accurately ripped")),))
    )

    assert facts == []


def test_timing_is_enriched_with_the_realtime_multiplier(teardown_threads) -> None:
    """The honest archival metric that replaced cyanrip's ETA (it logged "822h" on
    a real disc): elapsed ÷ the disc's own audio length."""
    window = teardown_threads()
    window._last_rip_timing = {"elapsed_seconds": 600}

    window._enrich_timing_with_disc_duration(SimpleNamespace(disc_duration="00:05:00"))

    assert window._last_rip_timing["disc_seconds"] == 300
    assert window._last_rip_timing["realtime_multiplier"] == 2.0


def test_timing_enrichment_skips_an_unparseable_disc_duration(teardown_threads) -> None:
    """Best-effort: a missing/garbled duration leaves the multiplier off rather
    than inventing one."""
    window = teardown_threads()
    window._last_rip_timing = {"elapsed_seconds": 600}

    window._enrich_timing_with_disc_duration(SimpleNamespace(disc_duration="???"))

    assert "realtime_multiplier" not in window._last_rip_timing


# --- The post-rip daemon's own failure and staleness guards -------------------
#
# Every step in `_start_post_rip_processing` carries the same three guards, and
# each one exists because of a real bug: a best-effort try/except (a stray
# dependency failure must not take down the app), a rip-generation check (a slow
# step from album A must not write into album B's report), and a guarded emit (the
# window may be gone by the time the step finishes).


def test_a_cover_art_crash_becomes_a_reported_result_not_a_dead_daemon(
    teardown_threads, tmp_path: Path, monkeypatch, qapp
) -> None:
    """Cover art is the slowest, most failure-prone step (a network GET with a 30 s
    timeout). A crash there must still produce a result the report can record.

    **`save_additional_art=False` is load-bearing, not tidiness.** It defaults to
    True, and with it on the post-rip thread goes on from the crashed front-cover
    fetch to `save_additional_covers`, which this test stubs nothing for — so the
    unit test made a **live Cover Art Archive request**. It won the 10 s join when
    run alone and lost it under full-suite load, and because the read below is of
    an attribute that only exists once `_on_cover_art_done` has fired, the failure
    surfaced as a bare `AttributeError` rather than "the thread never finished".
    Sibling tests in this file already set this flag off for the same reason
    (search `save_additional_art=False`); this one had been missed.
    """
    from platterpus.adapters import cover_art as _ca

    album, log_file = _album_with_leftovers(tmp_path)
    monkeypatch.setattr(
        _ca,
        "apply_cover_art",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("CAA exploded")),
    )
    window = teardown_threads(
        config=Config(
            host_setup_prompted=True, cover_art="embed", save_additional_art=False
        )
    )

    window._start_post_rip_processing(
        album,
        tag=False,
        launch_picard=False,
        release_id="some-mbid",
        embed=True,
        save_file=False,
        rip_log=_parsed_log(log_file),
    )
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)
    # Say WHICH thing failed. Reading `_last_cover_art_result` straight after a
    # join that timed out raises AttributeError — the attribute is created by the
    # signal handler — so a thread that simply had not finished reported itself as
    # a missing attribute, in a test whose subject is the result object.
    assert not window._post_rip_thread.is_alive(), (
        "the post-rip thread was still running after 10s — nothing below is about "
        "cover art until this passes; check what in the thread is doing real I/O"
    )
    qapp.processEvents()

    result = window._post_rip_record().cover_art
    assert result is not None and result.found is False
    assert result.reason == "error"
    assert "rip unaffected" in result.message


def test_a_local_cover_choice_takes_the_local_path_not_the_archive(
    teardown_threads, tmp_path: Path, monkeypatch, qapp
) -> None:
    """The user's explicit pick must win over the archive fetch — and it must be
    the ONLY thing consulted, so an offline user's chosen image still lands."""
    from platterpus.adapters import cover_art as _ca

    album, log_file = _album_with_leftovers(tmp_path)
    image = tmp_path / "mine.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
    fetched: list[str] = []
    monkeypatch.setattr(
        _ca, "apply_cover_art", lambda *a, **k: fetched.append("archive")
    )
    window = teardown_threads(config=Config(host_setup_prompted=True))

    window._start_post_rip_processing(
        album,
        tag=False,
        launch_picard=False,
        release_id="",
        embed=True,
        save_file=False,
        local_cover_path=str(image),
        rip_log=_parsed_log(log_file),
    )
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)
    qapp.processEvents()

    assert fetched == [], "the archive was consulted despite an explicit local pick"
    result = window._post_rip_record().cover_art
    assert result is not None and result.mode == "local" and result.found is True


def test_additional_art_failure_does_not_lose_the_front_cover_result(
    teardown_threads, tmp_path: Path, monkeypatch, qapp
) -> None:
    """Back-cover/booklet scans are a bonus. A failure fetching them must not
    discard the front cover's outcome, which is the one the report needs."""
    from platterpus.adapters import cover_art as _ca

    album, log_file = _album_with_leftovers(tmp_path)
    monkeypatch.setattr(
        _ca,
        "save_additional_covers",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("manifest exploded")),
    )
    monkeypatch.setattr(
        _ca,
        "apply_cover_art",
        lambda *a, **k: _ca.CoverArtResult(
            mode="complete", found=True, reason="ok", embedded_count=2, message="ok"
        ),
    )
    window = teardown_threads(
        config=Config(
            host_setup_prompted=True, cover_art="complete", save_additional_art=True
        )
    )

    window._start_post_rip_processing(
        album,
        tag=False,
        launch_picard=False,
        release_id="some-mbid",
        embed=True,
        save_file=True,
        rip_log=_parsed_log(log_file),
    )
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)
    qapp.processEvents()

    result = window._post_rip_record().cover_art
    assert result is not None and result.found is True
    assert result.additional_saved == []


def test_a_slow_cover_fetch_that_lands_after_the_next_rip_is_dropped(
    teardown_threads, tmp_path: Path, monkeypatch, qapp
) -> None:
    """Regression (audit 2026-07-28): the cover fetch is the step most likely to
    finish AFTER the user has started the next rip, and `_on_cover_art_done` writes
    straight into whatever album's report is current — naming a release that album
    never used.

    `save_additional_art=False` for the reason spelled out in
    `test_a_cover_art_crash_becomes_a_reported_result_not_a_dead_daemon`: it
    defaults True, and with a real `release_id` and no local cover the thread goes
    on to `save_additional_covers`, which nothing here stubs — a live Cover Art
    Archive request from a unit test. Swept for on 2026-08-24; these two were the
    only reachable cases (every other post-rip test passes an empty `release_id`
    or a local cover path, both of which short-circuit that call).
    """
    from platterpus.adapters import cover_art as _ca

    album, log_file = _album_with_leftovers(tmp_path)
    window = teardown_threads(
        config=Config(host_setup_prompted=True, save_additional_art=False)
    )
    older = window._rip_generation
    window._capture_post_rip_record(None, None)  # the album about to be finished

    def _slow(*a, **k):
        # A NEWER rip starts while the GET is in flight — and it gets its own
        # record, exactly as a real Start does.
        window._rip_generation += 1
        window._capture_post_rip_record(None, None)
        return _ca.CoverArtResult(mode="embed", found=True, reason="ok", message="ok")

    monkeypatch.setattr(_ca, "apply_cover_art", _slow)

    window._start_post_rip_processing(
        album,
        tag=False,
        launch_picard=False,
        release_id="some-mbid",
        embed=True,
        save_file=False,
        rip_log=_parsed_log(log_file),
    )
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)
    # Read AFTER the join: the daemon is what bumps the generation, so reading it
    # before would race the thread and silently compare the wrong two records.
    newer = window._rip_generation
    # A thread that never finished also leaves the cover-art slot at None,
    # so without this the assertion below passes for the wrong reason — the exact
    # "can this check be satisfied by finding nothing?" shape.
    assert not window._post_rip_thread.is_alive(), (
        "the post-rip thread was still running after 10s, so 'no result was "
        "written' proves nothing about the generation guard"
    )
    qapp.processEvents()

    # THE REQUIREMENT IS UNCHANGED AND NOW HAS A SECOND HALF.
    #
    # This test's subject is that album A's result must not be written into album
    # B's report, and that still holds: the new album's record carries nothing.
    # What changed on 2026-09-15 is where the result goes INSTEAD. It used to be
    # thrown away — correct about B, and a silent loss for A — and it is now
    # recorded against A's own record, which is addressable precisely so a late
    # result has somewhere true to land.
    #
    # Both halves are asserted, because checking only the first passes just as
    # well when the result is destroyed, which is the state this used to describe.
    assert window._post_rip_record(newer).cover_art is None, (
        "the late result reached the album the window had moved on to"
    )
    assert window._post_rip_record(older).cover_art is not None, (
        "the late result was dropped rather than recorded against its own album"
    )


def test_a_transcode_crash_becomes_a_reported_result(
    teardown_threads, tmp_path: Path, monkeypatch, qapp
) -> None:
    """The FLAC master is always kept, so a transcode crash costs the user nothing
    — but it must still be recorded rather than leaving the report silent."""
    from platterpus.ui import main_window_rip as mwr

    album, log_file = _album_with_leftovers(tmp_path)
    monkeypatch.setattr(
        mwr,
        "transcode_files",
        lambda files, **kw: (_ for _ in ()).throw(RuntimeError("ffmpeg exploded")),
    )
    window = teardown_threads()

    _run_post_rip(window, album, log_file, transcode_fmt="mp3")
    qapp.processEvents()

    result = window._post_rip_record().transcode
    assert result is not None and result.error == "failed unexpectedly"


def test_a_stale_post_rip_result_is_dropped_and_the_later_step_still_runs(
    teardown_threads, tmp_path: Path, monkeypatch, qapp
) -> None:
    """Same staleness rule as the cover fetch, for the step that runs after it:
    a result from album A must never be recorded against album B.

    Until 2026-10-07 the generation flipped inside the FLAC re-compress (step 3
    of 4). That step was removed with its setting, so the flip now happens in the
    cover-art step and the transcode, now step 3 of 3, is the later work that must
    still be done. `save_additional_art=False` for the reason given in
    `test_a_slow_cover_fetch_that_lands_after_the_next_rip_is_dropped`: with a
    real release id it would otherwise make a live Cover Art Archive request.
    """
    from platterpus.adapters import cover_art as _ca
    from platterpus.adapters.transcode import TranscodeResult
    from platterpus.ui import main_window_rip as mwr

    album, log_file = _album_with_leftovers(tmp_path)
    window = teardown_threads(
        config=Config(host_setup_prompted=True, save_additional_art=False)
    )
    album_a = window._open_post_rip_record()

    def _slow(*_a, **_k):
        window._rip_generation += 1
        window._open_post_rip_record()  # album B, exactly as Start would
        return _ca.CoverArtResult(mode="embed", found=True, reason="ok", message="ok")

    monkeypatch.setattr(_ca, "apply_cover_art", _slow)
    transcoded: list[object] = []

    def _transcode(files, **_kw):
        transcoded.append(list(files))
        return TranscodeResult(transcoded=2)

    monkeypatch.setattr(mwr, "transcode_files", _transcode)

    window._start_post_rip_processing(
        album,
        tag=False,
        launch_picard=False,
        release_id="some-mbid",
        embed=True,
        save_file=False,
        transcode_fmt="mp3",
        rip_log=_parsed_log(log_file),
    )
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=10)
    assert not window._post_rip_thread.is_alive(), (
        "the post-rip thread was still running, so nothing below would mean anything"
    )
    qapp.processEvents()

    # Album B: untouched by either of album A's results.
    assert window._post_rip_record().cover_art is None
    assert window._post_rip_record().transcode is None
    # ...AND BOTH LANDED ON ALBUM A, which is the other half of the same
    # requirement. An assertion that only album B is clean would also pass if the
    # results had been thrown away — and that is precisely what this code once
    # did, so the half that would have caught it has to be here.
    assert album_a.cover_art is not None
    assert album_a.transcode == TranscodeResult(transcoded=2)
    # ...AND THE LATER STEP STILL RAN. The requirement is that a result from album
    # A is not RECORDED against album B — which the lines above check. Skipping
    # the work as well was never part of it, and the transcode is the last step,
    # so it was the first casualty and the least visible one.
    #
    # What that cost, on the 2026-09-15 acceptance run: the MP3 and WavPack rips
    # were each cut short ~3 seconds after finishing and wrote **no `.mp3` and no
    # `.wv` at all**, while their reports said `✓ Bit-perfect` and
    # `gates: {"derived": "ran"}`. Two ARCHIVAL acceptance sections passed over it.
    # The files belong to the previous album and are named from its own log, so
    # finishing them is safe; what must not happen is the result landing in the
    # new album's record, and that is the assertion above.
    assert transcoded != [], (
        "the transcode must still produce the user's chosen output format for the "
        "album that was ripped — only its RESULT is kept off the newer album"
    )


def test_a_destroyed_window_does_not_break_a_late_post_rip_step(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """Each step's emit is wrapped because Qt raises RuntimeError once the C++
    window is gone, and an exception on a daemon thread is a crash nobody can act
    on. Pinned for all three steps at once (a fourth, the FLAC re-compress, was
    removed with its setting on 2026-10-07)."""
    album, log_file = _album_with_leftovers(tmp_path)
    window = teardown_threads()

    class _DeadSignal:
        # Same arity as the real `Signal(int, object)` — a stand-in taking a
        # single argument would raise TypeError instead of the RuntimeError this
        # test exists to pin, and would pass for the wrong reason.
        def emit(self, _generation: int, _payload: object) -> None:
            raise RuntimeError("Internal C++ object already deleted.")

    for name in (
        "tagging_done",
        "cover_art_done",
        "transcode_done",
    ):
        monkeypatch.setattr(window, name, _DeadSignal(), raising=False)
    monkeypatch.setattr(window, "run_unknown_post_processing", lambda *a, **k: None)

    window._start_post_rip_processing(
        album,
        tag=True,
        launch_picard=False,
        release_id="",
        embed=False,
        save_file=False,
        transcode_fmt="mp3",
        rip_log=_parsed_log(log_file),
    )
    assert window._post_rip_thread is not None
    window._post_rip_thread.join(timeout=15)
    assert not window._post_rip_thread.is_alive()  # it finished, it did not die


def test_picard_is_launched_only_when_the_user_asked_and_files_exist(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """The unknown-disc hand-off. Gated on files actually existing, so an empty
    folder doesn't open Picard on nothing."""
    from platterpus.ui import main_window_rip as mwr

    album, log_file = _album_with_leftovers(tmp_path)
    launched: list[Path] = []
    monkeypatch.setattr(
        mwr, "launch_picard_for", lambda folder: launched.append(folder)
    )
    window = teardown_threads()
    window._metaflac = _CapturingMetaflac()
    window._track_table.set_placeholder_tracks(2)

    window.run_unknown_post_processing(
        album, launch_picard=True, rip_log=_parsed_log(log_file)
    )
    assert launched == [album]

    empty = tmp_path / "empty"
    empty.mkdir()
    window.run_unknown_post_processing(empty, launch_picard=True)
    assert launched == [album]  # nothing to hand over → not launched again


def test_the_eac_companion_log_is_only_written_when_asked_for(
    teardown_threads, tmp_path: Path
) -> None:
    """Written only when the setting is on (the default since 2026-11-12), and
    clearly named so it can never be confused with a real (signed) EAC log —
    KDD-11/13."""
    album = tmp_path / "Artist" / "Album"
    album.mkdir(parents=True)
    log_file = album / "Album.log"
    log_file.write_text("cyanrip 0.9.3\n", encoding="utf-8")

    off = teardown_threads(config=Config(write_eac_log_after_rip=False))
    off._write_eac_log(RipLog(tracks=(TrackResult(number=1),)), log_file)
    assert not (album / "Album (EAC-compatible).log").exists()

    on = teardown_threads(config=Config(write_eac_log_after_rip=True))
    on._write_eac_log(RipLog(tracks=(TrackResult(number=1),)), log_file)
    assert (album / "Album (EAC-compatible).log").exists()


def test_the_eac_companion_log_never_breaks_the_finish_handler(
    teardown_threads, tmp_path: Path
) -> None:
    """A courtesy artifact, so an unwritable target is logged and shrugged off."""
    window = teardown_threads(config=Config(write_eac_log_after_rip=True))
    missing = tmp_path / "gone" / "Album.log"  # parent does not exist

    window._write_eac_log(RipLog(tracks=(TrackResult(number=1),)), missing)  # no raise

    assert not missing.exists()


# --- The result handlers' message branches ------------------------------------
#
# Each `_on_*_done` slot turns a result into the one sentence the user reads, and
# the branch chosen is a claim about what was proved. Several of these wordings
# exist because an earlier version said something it had not earned.


def test_flac_verify_failure_is_loud_and_downgrades_the_trust_banner(
    teardown_threads,
) -> None:
    """A master that will not decode is a real problem, and a green "Bit-perfect"
    headline above it is the worst thing this screen can show (audit 2026-07-28)."""
    from platterpus.adapters.flac_verify import FlacVerifyResult

    window = teardown_threads()

    window._on_flac_verified(
        window._rip_generation,
        FlacVerifyResult(checked=2, failures=(Path("01 - A.flac"),)),
    )

    assert "FLAC verify FAILED" in window._rip_progress.current_status()
    assert window._rip_progress._verdict_downgrades


def test_flac_verify_that_could_not_run_is_a_skip_not_a_failure(
    teardown_threads,
) -> None:
    """ "We could not check" and "the check failed" are different facts. Reporting
    the first as the second is the honesty rule this project is built on."""
    from platterpus.adapters.flac_verify import FlacVerifyResult

    window = teardown_threads()

    window._on_flac_verified(
        window._rip_generation, FlacVerifyResult(error="flac is not installed")
    )

    line = window._rip_progress._log_view.toPlainText()
    assert "skipped" in line and "FAILED" not in line
    assert not window._rip_progress._verdict_downgrades


def test_a_lossy_mp3_pass_is_stated_honestly_and_never_as_bit_perfect(
    teardown_threads,
) -> None:
    """Critical rule #4: MP3 is lossy by design, so its proof is decodability +
    completeness — never bit-identity. The wording has to say which."""
    window = teardown_threads()

    window._on_derived_verified(
        window._rip_generation,
        DerivedVerifyResult(fmt="mp3", checked=2, expected=2, lossless=False),
    )

    line = window._rip_progress._log_view.toPlainText()
    assert "decode cleanly" in line and "not bit-identity" in line
    assert not window._rip_progress._verdict_downgrades


def test_a_lossless_derived_mismatch_downgrades_but_a_lossy_one_does_not(
    teardown_threads,
) -> None:
    """A WavPack that isn't bit-identical to its master is a defect; an MP3 that
    differs is expected by definition. Only the first may touch the banner."""
    lossless = teardown_threads()
    lossless._on_derived_verified(
        lossless._rip_generation,
        DerivedVerifyResult(
            fmt="wv",
            checked=2,
            expected=2,
            lossless=True,
            mismatches=(Path("01 - A.wv"),),
        ),
    )
    assert lossless._rip_progress._verdict_downgrades

    lossy = teardown_threads()
    lossy._on_derived_verified(
        lossy._rip_generation,
        DerivedVerifyResult(
            fmt="mp3",
            checked=2,
            expected=2,
            lossless=False,
            mismatches=(Path("01 - A.mp3"),),
        ),
    )
    assert not lossy._rip_progress._verdict_downgrades


def test_an_incomplete_transcode_reaches_the_status_line(teardown_threads) -> None:
    """Regression (audit 2026-07-28): a user who chose MP3 for their phone and got
    9 of 14 found out only by scrolling the log pane."""
    window = teardown_threads()

    window._on_derived_verified(
        window._rip_generation, DerivedVerifyResult(fmt="mp3", checked=9, expected=14)
    )

    assert "only 9/14" in window._rip_progress.current_status()


def test_a_derived_verify_that_could_not_run_keeps_the_master_claim_intact(
    teardown_threads,
) -> None:
    """A skip must not be read as a derived-file failure, and must never suggest
    the FLAC master is in doubt."""
    window = teardown_threads()

    window._on_derived_verified(
        window._rip_generation, DerivedVerifyResult(fmt="wv", error="wvunpack missing")
    )

    line = window._rip_progress._log_view.toPlainText()
    assert "skipped" in line and "FLAC master kept" in line
    assert not window._rip_progress._verdict_downgrades


# --- Cover art from a file: validated at pick time, not at rip end -----------


def test_choosing_a_cover_image_validates_it_immediately(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """The file is sniffed when it is PICKED, so a wrong file is caught while the
    user is still looking at the dialog — not silently at the end of a rip."""
    from PySide6.QtWidgets import QFileDialog

    good = tmp_path / "art.png"
    good.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(good), ""))
    )
    warned: list[str] = []
    monkeypatch.setattr(message_boxes, "warning", lambda *a, **k: warned.append(a[2]))
    window = teardown_threads()

    window._on_set_cover_art_from_file()

    assert window._manual_cover_path == str(good)
    assert warned == []
    assert "art.png" in window._rip_progress.current_status()


def test_choosing_a_non_image_is_refused_at_pick_time(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """...and a file that isn't a JPEG/PNG/GIF is refused, with nothing stored."""
    from PySide6.QtWidgets import QFileDialog

    bad = tmp_path / "notes.txt"
    bad.write_bytes(b"this is not an image")
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(bad), ""))
    )
    warned: list[str] = []
    monkeypatch.setattr(message_boxes, "warning", lambda *a, **k: warned.append(a[2]))
    window = teardown_threads()

    window._on_set_cover_art_from_file()

    assert getattr(window, "_manual_cover_path", None) is None
    assert warned and "JPEG" in warned[0]


def test_an_unreadable_cover_choice_is_refused_at_pick_time(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """A path that cannot be read at all (deleted between the dialog and the read,
    or a directory) is reported with the OS's own reason."""
    from PySide6.QtWidgets import QFileDialog

    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        staticmethod(lambda *a, **k: (str(tmp_path / "gone.png"), "")),
    )
    warned: list[str] = []
    monkeypatch.setattr(message_boxes, "warning", lambda *a, **k: warned.append(a[2]))
    window = teardown_threads()

    window._on_set_cover_art_from_file()

    assert getattr(window, "_manual_cover_path", None) is None
    assert warned and "Couldn't read" in warned[0]


def test_cancelling_the_cover_art_dialog_changes_nothing(
    teardown_threads, monkeypatch
) -> None:
    """The floor under the three tests above."""
    from PySide6.QtWidgets import QFileDialog

    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: ("", ""))
    )
    window = teardown_threads()

    window._on_set_cover_art_from_file()

    assert getattr(window, "_manual_cover_path", None) is None


# --- Cover art from a file lives with the album (2026-09-27) ------------------


def _cover_actions(window: MainWindow) -> tuple[Any, Any]:
    """``(the background menu's entry, the album menu's entry)`` for Set cover art
    from file…. It had a third home, in Tools, for 0.6.62 only; it went in 0.6.63."""
    panel = window._disc_info_panel
    background = panel.album_menu()
    in_background = next(a for a in background.actions() if "cover art" in a.text())
    background.deleteLater()
    menu = panel.album_menu(panel._mb_match_value)
    in_album = next(a for a in menu.actions() if "cover art" in a.text())
    menu.deleteLater()
    return in_background, in_album


def test_cover_art_from_file_is_one_action_in_both_album_menus_and_not_in_tools(
    teardown_threads,
) -> None:
    """The maintainer's 2026-09-27 decision: the item moves to the album's
    right-click menu. It stayed in Tools for ONE release, 0.6.62, and left it in
    0.6.63.

    **The same QAction, not two.** Identity is what makes "both entries call the
    same slot and are refused in the same states" true by construction; two
    actions wired to one slot would agree today and drift the first time one of
    them was disabled. The album menu (a right-click on the album's values) and
    the background menu (a right-click beside them) both offer it.
    """
    from PySide6.QtWidgets import QMenu

    window = teardown_threads()
    in_background, in_album = _cover_actions(window)
    assert in_album is in_background
    tools = next(
        m for m in window.menuBar().findChildren(QMenu) if m.title() == "&Tools"
    )
    assert not [a.text() for a in tools.actions() if "cover art" in a.text()]


def test_the_album_menu_cover_entry_runs_the_one_cover_slot(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """Triggered from the album menu, it reaches `_on_set_cover_art_from_file` —
    the validated pick the Tools entry always ran, not a second copy."""
    from PySide6.QtWidgets import QFileDialog

    good = tmp_path / "sleeve.png"
    good.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(good), ""))
    )
    window = teardown_threads()
    _in_background, in_album = _cover_actions(window)

    in_album.trigger()

    assert window._manual_cover_path == str(good)
    assert "sleeve.png" in window._rip_progress.current_status()


def test_the_album_menu_cover_entry_is_enabled_exactly_when_the_background_one_is(
    teardown_threads,
) -> None:
    """Refused in exactly the states the background menu's entry is — asserted
    across the states the window actually moves through, not only the one it
    opens in. (It was compared with the Tools entry until that left in 0.6.63.)

    Today that is none (the item was never rip-locked, and the slot refuses only
    a file that is not an image); the assertion is the relation, so a future
    lock applied to one entry is a failure here rather than a drift.
    """
    window = teardown_threads()
    in_background, in_album = _cover_actions(window)
    states: list[tuple[str, bool, bool]] = []
    states.append(("idle", in_background.isEnabled(), in_album.isEnabled()))
    window._set_rip_lock(True)
    try:
        states.append(("ripping", in_background.isEnabled(), in_album.isEnabled()))
    finally:
        window._set_rip_lock(False)
    states.append(("after the rip", in_background.isEnabled(), in_album.isEnabled()))
    assert all(back == album for _state, back, album in states), states


#: The release the transitional Tools entry for Set cover art from file… goes in.
#: It stays in Tools for 0.6.62 only (maintainer, 2026-09-27), so nobody who
#: learned it there loses it the day it moves to the album's menu.
_COVER_TOOLS_ENTRY_GOES_IN: tuple[int, int, int] = (0, 6, 63)


def _release_of(version: str) -> tuple[int, int, int]:
    """``"0.6.63"`` (or ``"0.6.63b1"``) as ``(0, 6, 63)``: leading digits only."""
    from itertools import takewhile

    digits = ["".join(takewhile(str.isdigit, part)) for part in version.split(".")]
    numbers = [int(d) if d else 0 for d in digits[:3]] + [0, 0, 0]
    return numbers[0], numbers[1], numbers[2]


def _transitional_cover_entry_overdue(version: str, tools_labels: list[str]) -> bool:
    """True once ``version`` is the removal release and Tools still offers it."""
    still_there = any("cover art from" in label for label in tools_labels)
    return still_there and _release_of(version) >= _COVER_TOOLS_ENTRY_GOES_IN


def test_the_transitional_tools_cover_entry_is_gone_by_its_release(
    teardown_threads,
) -> None:
    """The removal is a CHECK, not only a comment beside the entry.

    A comment saying "goes in 0.6.63" is read by whoever happens to open that
    method; this fails the 0.6.63 version bump until the Tools entry is gone, and
    its message says how (the comment in `_build_menus` lists the three edits).
    """
    from PySide6.QtWidgets import QMenu

    from platterpus import __version__

    window = teardown_threads()
    tools = next(
        m for m in window.menuBar().findChildren(QMenu) if m.title() == "&Tools"
    )
    labels = [a.text() for a in tools.actions()]
    assert not _transitional_cover_entry_overdue(__version__, labels), (
        f"Platterpus {__version__} still has Set cover art from file… in Tools. "
        "It was kept there for 0.6.62 only; it lives on the disc panel's "
        "right-click menu. Remove it as the comment beside it in "
        "MainWindow._build_menus says."
    )


def test_the_transitional_cover_entry_check_can_fail() -> None:
    """Non-triviality: the check above passes today by the calendar, so its
    predicate is pinned against the cases it has to tell apart."""
    tools = ["&Settings…", "Set cover art from &file…", "U&ninstall Platterpus…"]
    assert _transitional_cover_entry_overdue("0.6.63", tools)
    assert _transitional_cover_entry_overdue("0.6.63b1", tools)
    assert _transitional_cover_entry_overdue("0.7.100", tools)
    assert not _transitional_cover_entry_overdue("0.6.62", tools)
    assert not _transitional_cover_entry_overdue("0.6.63", tools[:1] + tools[2:])
    assert _release_of("0.6.61") < _COVER_TOOLS_ENTRY_GOES_IN


# --- The finish handler's outermost guards ------------------------------------


def test_finish_survives_a_report_write_that_raises(
    teardown_threads, tmp_path: Path, monkeypatch
) -> None:
    """The generic `except Exception` in the render block. A parser/report edge
    must not abort the post-rip chain — that would leave the rip state uncleared,
    so shutdown treats a finished rip as live and the drive keeps spinning."""
    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
        )
    )
    window._active_rip_params = _params(tmp_path, unknown=False)
    album = tmp_path / "Artist" / "Album"
    album.mkdir(parents=True)
    log_file = album / "Album.log"
    log_file.write_text("cyanrip 0.9.3 (release)\n", encoding="utf-8")
    monkeypatch.setattr(
        window,
        "_write_rip_report",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("report exploded")),
    )

    window._on_rip_finished(True, str(log_file))

    report_writer.writer().flush()  # the report write is off-thread now

    assert window._rip_thread is None  # the chain still cleared the rip state
    assert window._active_rip_params is None


def test_a_notification_failure_never_escapes_the_finish_handler(
    teardown_threads, monkeypatch
) -> None:
    """Regression (v0.5.12): notifications broke inside a swallowed
    AttributeError. The swallow stays — a toast is never load-bearing — but it is
    logged at exception level so the next one is findable."""
    window = teardown_threads()
    monkeypatch.setattr(
        window,
        "_ensure_tray_icon",
        lambda: (_ for _ in ()).throw(AttributeError("no such attribute")),
    )

    window._notify_rip_complete(True, "Done.")  # must not raise


def test_the_embedded_debug_log_excludes_other_albums_rips(teardown_threads) -> None:
    """The report is the single self-contained per-album debug artifact, so its
    embedded log must be THIS album's — other rips in the same session are
    filtered out, and this rip's own window is kept."""
    from platterpus.log_buffer import get_session_buffer

    window = teardown_threads()
    if get_session_buffer() is None:
        assert window._build_rip_debug_log() is None  # no buffer installed → None
        return
    window._rip_windows = []
    window._current_rip_window = None
    block = window._build_rip_debug_log()
    assert block is not None and set(block) >= {"scope", "truncated", "lines"}


def test_the_report_s_debug_block_carries_the_buffer_s_own_count(
    teardown_threads,
) -> None:
    """The WIRING half of the round-28 fix: the window hands the report the count
    the buffer kept, from the same read as the lines. A `build_debug_log` that can
    state a count is no use if the caller still passes only `truncated=True`."""
    from platterpus.log_buffer import (
        SessionLogBuffer,
        get_session_buffer,
        set_session_buffer,
    )

    window = teardown_threads()
    window._rip_windows = []
    window._current_rip_window = None
    small = SessionLogBuffer(head=2, tail=3)
    small.setFormatter(logging.Formatter("%(message)s"))
    for i in range(12):
        record = logging.LogRecord("t", logging.INFO, __file__, 0, f"l{i}", None, None)
        record.created = float(2_000 + i)
        small.emit(record)
    previous = get_session_buffer()
    set_session_buffer(small)
    try:
        block = window._build_rip_debug_log()
    finally:
        set_session_buffer(previous)
    assert block is not None
    assert small.dropped == 7
    assert block["truncated"] is True
    assert "7 line(s) of the session" in block["scope"], block["scope"]
    assert block["lines"][:2] == ["l0", "l1"] and block["lines"][-3:] == [
        "l9",
        "l10",
        "l11",
    ]
    assert block["lines"][2].startswith("… [7 line(s) of this session"), block["lines"]


def test_an_in_progress_report_does_not_claim_bit_perfect_for_the_whole_disc(
    teardown_threads, tmp_path: Path
) -> None:
    """Found on the rig, 2026-08-01, mid-rip: the JSON claimed the disc was done.

    The report is re-written throughout a rip. `disc_track_total` was read only
    from `_last_expected_track_total`, which is snapshotted at *finish* — so every
    in-progress write passed `None`, the verdict had no denominator, and a 2-of-14
    rip still running serialised:

        "✓ Bit-perfect: all 2 tracks verified against AccurateRip (confidence 129+)"

    The EAC-layout log written beside it used the live disc count and said "2 of
    14", so the two archival artifacts disagreed about the same rip. If the app
    dies or the rip is cancelled at that moment, that JSON is the record left on
    disk.

    Driven through the real debounced writer with the window in exactly the state
    the rig was in: params active, disc count known, finish never reached.
    """
    import json as _json

    from platterpus.parsers.rip_log import (
        AccurateRipResult,
        RipLog,
        TrackResult,
    )
    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            drive_setup_prompted=True,
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
            cover_art="",
        )
    )
    album_dir = tmp_path / "The Police" / "Album"
    album_dir.mkdir(parents=True)
    log_file = album_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")

    # Mid-rip state: the disc is known to have 14 tracks, params are live, and
    # `_on_rip_finished` has NOT run — so no snapshot exists.
    window._current_num_tracks = 14
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=tmp_path,
        track_template="t",
    )
    assert getattr(window, "_last_expected_track_total", None) is None, (
        "this test is only meaningful before the finish-time snapshot is taken"
    )

    def _ar(conf: int) -> AccurateRipResult:
        return AccurateRipResult(
            version=2,
            result=f"accurately ripped, confidence {conf}",
            confidence=conf,
            local_crc="AAAA1111",
        )

    window._last_rip_log = RipLog(
        log_creator="cyanrip 0.9.3",
        tracks=tuple(
            TrackResult(
                number=n,
                copy_crc=f"BBBB000{n}",
                status="ripped successfully",
                accuraterip_v2=_ar(200),
                accuraterip_lookup="disc found in database (max confidence: 200)",
            )
            for n in (1, 2)
        ),
    )
    window._last_rip_log_file = log_file
    # Freeze the record in that state — no finish-time snapshot, disc count known
    # — and write it. The denominator has to come from the live disc count, and
    # the record is where that fallback now runs.
    window._capture_post_rip_record(window._last_rip_log, log_file)
    window._flush_rip_report(wait=True)

    report = _json.loads((album_dir / "Album.platterpus.json").read_text())
    message = report["verdict"]["message"] or ""
    assert "all 2 tracks" not in message, (
        f"the report claimed the whole disc was done mid-rip: {message!r}"
    )
    assert "2 of 14" in message, (
        f"expected the disc's own count as the denominator; got {message!r}"
    )
    assert report["verdict"]["level"] != "ok", (
        "a rip with 12 tracks still to go must not be a green verdict"
    )


def test_the_json_report_embeds_the_three_files_written_beside_it(
    teardown_threads, tmp_path
) -> None:
    """Schema v12's whole point, driven through the window that assembles it.

    The maintainer can upload one file. Every hardware diagnosis so far has
    started by asking for a second one, so the report now carries the verbatim
    text of cyanrip's own .log, our EAC-layout render, and the .cue.
    """
    import json

    window = teardown_threads()
    window._config.write_eac_log_after_rip = True
    log_file = tmp_path / "The Police - Album.log"
    log_file.write_text("cyanrip 0.9.3\nDisc tracks:    14\n", encoding="utf-8")
    (tmp_path / "The Police - Album.cue").write_text(
        'FILE "01 - Roxanne.flac" WAVE\n', encoding="utf-8"
    )
    rip_log = RipLog(log_creator="cyanrip 0.9.3", tracks=(TrackResult(number=1),))

    window._write_eac_log(rip_log, log_file)
    window._write_rip_report(window._capture_post_rip_record(rip_log, log_file))
    # The write is asynchronous now; wait for it before reading the
    # file, the same way closeEvent does.
    assert report_writer.writer().flush(), "report write timed out"

    report = json.loads(
        (tmp_path / "The Police - Album.platterpus.json").read_text(encoding="utf-8")
    )
    artifacts = report["artifacts"]
    assert "Disc tracks:    14" in artifacts["rip_log"]["text"]
    assert "01 - Roxanne.flac" in artifacts["cue"]["text"]
    # This drives the two writes in order itself, so it pins the EMBEDDING.
    # That the app re-arms the report after writing the EAC log — the ordering
    # half, without which this would be false on a real rip — is pinned
    # separately by the next test.
    assert artifacts["eac_log"]["exists"] is True
    assert artifacts["eac_log"]["text"].startswith(
        "Platterpus rip log in EAC's layout, not produced by Exact Audio Copy"
    )


def test_writing_the_eac_log_rearms_the_report_so_it_can_be_embedded(
    teardown_threads, tmp_path
) -> None:
    """The ordering, pinned on its own.

    `_write_eac_log` runs after `_write_rip_report`, so without a re-arm the
    single uploaded file would say `eac_log.exists: false` about a log sitting
    directly beside it — the report would be wrong about its own folder. The
    re-write is debounced, so what's asserted is that the timer was armed, not
    that a second write happened synchronously.
    """
    window = teardown_threads()
    window._config.write_eac_log_after_rip = True
    log_file = tmp_path / "Album.log"
    log_file.write_text("cyanrip 0.9.3", encoding="utf-8")
    rip_log = RipLog(tracks=(TrackResult(number=1),))
    # _schedule_rip_report_write only arms when there IS something to write.
    window._last_rip_log = rip_log
    window._last_rip_log_file = log_file
    window._capture_post_rip_record(window._last_rip_log, window._last_rip_log_file)
    window._rip_report_timer.stop()

    window._write_eac_log(rip_log, log_file)

    assert window._rip_report_timer.isActive(), (
        "the EAC log must trigger a re-write, or the JSON can never contain it"
    )


def test_the_report_never_embeds_audio_even_if_asked(
    teardown_threads, tmp_path
) -> None:
    """Critical rule #8 at the surface the user is told to upload.

    The window derives the three artifact paths from the log path, so this
    cannot happen today — which is exactly why it is pinned: a future caller
    that derives them differently must still be unable to put a track in a
    file the maintainer forwards to a public issue.
    """
    import json

    window = teardown_threads()
    window._config.write_eac_log_after_rip = False
    log_file = tmp_path / "Album.flac"  # a caller that got it badly wrong
    log_file.write_bytes(b"fLaC\x00\x00\x00\x22" + b"\xde\xad\xbe\xef" * 64)
    window._write_rip_report(
        window._capture_post_rip_record(
            RipLog(tracks=(TrackResult(number=1),)), log_file
        )
    )
    # The write is asynchronous now; wait for it before reading the
    # file, the same way closeEvent does.
    assert report_writer.writer().flush(), "report write timed out"

    report = json.loads(
        (tmp_path / "Album.platterpus.json").read_text(encoding="utf-8")
    )
    entry = report["artifacts"]["rip_log"]
    assert entry["exists"] is False
    assert "text" not in entry
    assert "refusing to embed" in entry["error"]


def test_the_track_list_stays_scrollable_while_a_rip_runs(
    teardown_threads,
) -> None:
    """`_set_rip_lock` used `setEnabled(False)`, which in Qt also kills wheel
    and arrow-key scrolling — so for the whole rip the user could not scroll the
    one widget carrying live per-track status (report, 2026-08-02).

    Driven through the real window because the seam IS the wiring: the
    widget-level tests in `test_track_table_lock.py` pass either way, which is
    exactly what reverting the fix revealed.
    """
    window = teardown_threads()

    window._set_rip_lock(True)
    assert window._track_table.isEnabled(), (
        "a disabled QTableView cannot be scrolled — lock it read-only instead"
    )
    from PySide6.QtCore import Qt as _Qt

    from platterpus.ui.track_table import _COL_TITLE

    locked = window._track_table._model.flags(
        window._track_table._model.index(0, _COL_TITLE)
    )
    assert not (locked & _Qt.ItemFlag.ItemIsEditable), "but it must refuse edits"

    window._set_rip_lock(False)
    assert window._track_table.isEnabled()


# --- Dep summary: WHICH BUILD, not just which version -----------------------
#
# The regression these two pin was found by the maintainer reading this dialog.
# It printed a bare "cyanrip 0.9.3" and a headline of "0 missing/needs-attention"
# while the ripper was stock upstream, not the Platterpus fork. Both statements
# were true; together they were misleading. The fork keeps upstream's version
# string deliberately, so a version can never answer "is this my fork?".


def _build_note_spec(dep_id: str, raw: str):
    from platterpus.deps.build_notes import cyanrip_build_note
    from platterpus.deps.checks import ProbeResult
    from platterpus.deps.registry import DependencySpec, Tier

    probe = ProbeResult(present=True, version=None, location=None, raw_output=raw)
    return (
        DependencySpec(
            dep_id=dep_id,
            display_name=dep_id,
            probe=lambda: probe,
            min_version=(0, 0, 0),
            tier=Tier.MANUAL,
            install_command=None,
            search_string="x",
            build_note=cyanrip_build_note,
        ),
        cyanrip_build_note(probe),
    )


def _capture_boxes(monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], list[str]]:
    info: list[str] = []
    warn: list[str] = []
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.information",
        lambda parent, title, text: info.append(text),
    )
    monkeypatch.setattr(
        "platterpus.ui.message_boxes.warning",
        lambda parent, title, text: warn.append(text),
    )
    return info, warn


def test_dep_summary_counts_a_wrong_build_as_needing_attention(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stock cyanrip is present, current, and the WRONG BINARY. It is counted
    in the headline, described in its own block, and shown with a warning icon —
    an information ⓘ reads as "all fine, here are the details"."""
    from platterpus.deps.manager import DependencyReport

    window = teardown_threads()
    info, warn = _capture_boxes(monkeypatch)
    spec, note = _build_note_spec("cyanrip", "cyanrip 0.9.3 (release)")
    window._show_dep_summary(
        DependencyReport(
            ok=[spec],
            ok_versions={"cyanrip": (0, 9, 3)},
            build_notes={"cyanrip": note},
        )
    )

    assert info == [], "a wrong build must not be shown with an information icon"
    assert len(warn) == 1
    text = warn[0]
    assert "1 installed, 1 needs attention." in text
    assert "Wrong build:" in text
    assert "NOT the Platterpus fork" in text
    assert "Settings → Run setup again…" in text  # and how to fix it (R348)


def test_dep_summary_stays_informational_when_the_build_is_right(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other half of the control — without it the change above could be a
    dialog that warns unconditionally. It still NAMES the build."""
    from platterpus.deps.manager import DependencyReport

    window = teardown_threads()
    info, warn = _capture_boxes(monkeypatch)
    spec, note = _build_note_spec(
        "cyanrip", "cyanrip 0.9.4-rc1 (platterpus-fork-ga04a94b)"
    )
    window._show_dep_summary(
        DependencyReport(
            ok=[spec],
            ok_versions={"cyanrip": (0, 9, 4)},
            build_notes={"cyanrip": note},
        )
    )

    assert warn == []
    assert len(info) == 1
    assert "1 installed, 0 need attention." in info[0]
    assert "Wrong build:" not in info[0]
    assert "the Platterpus fork" in info[0]


def test_a_cancelled_rip_is_recorded_as_cancelled_even_when_every_track_landed(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """**MEASURED ON REAL HARDWARE, 2026-08-05.** The report said "success".

    `success` and `_rip_cancelled` are NOT mutually exclusive, which the old
    `if success: ... elif self._rip_cancelled:` assumed. The whole-disc pass
    completed all 14 tracks — so `success` was True — and the user then cancelled the
    *securing* pass that runs afterwards. Both were true, `success` won, and the
    report contained three mutually contradictory statements:

        outcome.status     = "success"     (the user had cancelled it)
        ripper_exit_code   = 1             (non-zero, because it was killed)
        failure_hint       = None

    …and the word "cancel" appeared **nowhere** in the report outside the embedded
    debug log, though the app log records it at INFO. The maintainer's report was
    just: *"I cancelled it early. It should be easy to tell that."* It was not.

    A run the user stopped is a cancelled run even if every track happened to land
    first — `completeness` carries the good news separately.
    """
    from types import SimpleNamespace

    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads()
    window._rip_worker = SimpleNamespace(  # type: ignore[assignment]
        needs_unknown_retry=False, failure_hint="", argv=(), first_pass_argv=None
    )
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=Path("/tmp/x"),
        track_template="t",
        unknown=False,
    )
    # THE CONDITION THAT WAS MISHANDLED: the rip succeeded AND was cancelled.
    window._rip_cancelled = True
    window._auto_retry_done = True  # no auto-heal path; keep this test to one subject
    monkeypatch.setattr(
        "platterpus.ui.main_window.QTimer.singleShot", lambda _ms, fn: None
    )

    window._on_rip_finished(True, "")

    report_writer.writer().flush()  # the report write is off-thread now

    outcome = window._last_outcome
    assert outcome is not None, "no outcome was recorded at all"
    assert outcome.get("status") == "cancelled", (
        "a rip the user cancelled was recorded as "
        f"{outcome.get('status')!r} — the report asserts the opposite of what "
        "happened, which is the worst thing this program can say"
    )


# --- the window opens with a usable track list -----------------------------------
#
# MEASURED, then fixed (2026-08-05, from screenshots the maintainer sent). At the old
# 960x720 default the track list showed **2 of 14 rows**: the splitter handed it 169
# of 647 px, of which the album-metadata form takes 84 and the header 20, leaving a
# 65 px viewport at a 30 px row height.
#
# The stretch factors were not the lever — measured at 0/2/3, 0/1/1, 0/3/4 and 0/5/6
# across four window sizes, every combination gave BYTE-IDENTICAL pane sizes, because
# Qt distributes by factor only what is left after each pane's sizeHint and the rip
# pane's hint already claims it all. `_apply_pane_shares` (an explicit `setSizes` on
# first show) is what actually divides the window; the taller default supplies the
# room. Both are needed and both are asserted below.


def _fourteen_track_release() -> ReleaseDetail:
    return ReleaseDetail(
        summary=ReleaseSummary(
            mbid="mbid-14", title="Fourteen", artist_credit="The Police", date="1995"
        ),
        tracks=tuple(
            TrackSummary(
                number=n,
                title=f"Track {n}",
                artist_credit="The Police",
                length_ms=200_000,
            )
            for n in range(1, 15)
        ),
    )


def _set_up() -> Config:
    """The config of the window the layout tests below measure: set up already.

    With a fresh config the first-run setup question fires on the first show;
    under the suite's default answer (No) the window then shows its "ripping
    tools not installed yet" strip (UX review of 0.7.127, F1), about 40 px in a
    window that cannot rip a disc anyway. These tests are about the window a
    person rips in, so they measure that one. A new Config each call, so no
    test sees another's changes.
    """
    return Config(host_setup_prompted=True)


def test_the_track_list_opens_showing_several_rows(
    qapp: QApplication, teardown_threads: Any
) -> None:
    """THE REGRESSION: it used to open on two rows of fourteen."""
    window = teardown_threads(config=_set_up())
    try:
        window.show()
        qapp.processEvents()
        table = window._track_table
        table.set_release(_fourteen_track_release())
        qapp.processEvents()
        view = table._view
        row_height = view.rowHeight(0)
        # FLOORS, so this cannot pass by measuring nothing: the disc really has 14
        # rows, and the rows really have a height (a collapsed view would otherwise
        # divide by the fallback 1 and report a huge count).
        assert table._model.rowCount() == 14, "the disc under test is not 14 tracks"
        assert row_height > 0, "the view reported no row height; nothing was laid out"
        visible = view.viewport().height() // row_height
        assert visible >= 4, (
            f"only {visible} of 14 track rows are visible at the default "
            f"{window.width()}x{window.height()} (splitter "
            f"{window._content_splitter.sizes()}) — the list opens unusable"
        )
    finally:
        window.close()


def test_the_initial_pane_split_is_applied_once_and_not_on_every_show(
    qapp: QApplication,
    teardown_threads: Any,
) -> None:
    """Applying it on every show would silently undo the user's own dragging — the
    fix's own new failure mode, so it gets its own test."""
    window = teardown_threads(config=_set_up())
    try:
        window.show()
        qapp.processEvents()
        assert window._pane_shares_applied, "the split was never applied"
        splitter = window._content_splitter
        total = sum(splitter.sizes())
        # The user drags the track list wide open.
        dragged = [10, total - 110, 100]
        splitter.setSizes(dragged)
        qapp.processEvents()
        after_drag = splitter.sizes()
        window.hide()
        window.show()
        qapp.processEvents()
        assert splitter.sizes() == after_drag, (
            f"re-showing the window reset the user's pane sizes: {after_drag} -> "
            f"{splitter.sizes()}"
        )
    finally:
        window.close()


def test_the_default_window_size_is_clamped_to_the_screen() -> None:
    """A 1366x768 laptop must not get a window whose bottom edge is off-screen.

    Pure — reads the helper, not a shown window — so it holds regardless of what
    display the suite happens to run on."""
    from PySide6.QtGui import QGuiApplication

    from platterpus.ui.main_window import (
        _DEFAULT_WINDOW_H,
        _DEFAULT_WINDOW_W,
        _default_window_size,
    )

    width, height = _default_window_size()
    assert width <= _DEFAULT_WINDOW_W and height <= _DEFAULT_WINDOW_H, (
        "the helper returned MORE than the preferred size, so the clamp is inverted"
    )
    screen = QGuiApplication.primaryScreen()
    if screen is not None:
        available = screen.availableGeometry()
        assert width <= available.width() and height <= available.height(), (
            f"{width}x{height} does not fit the available "
            f"{available.width()}x{available.height()}"
        )


def test_the_taller_default_is_what_buys_the_extra_rows(
    qapp: QApplication, teardown_threads: Any
) -> None:
    """The height change, tested where it is observable.

    `_default_window_size` clamps to the screen, and CI's virtual screen (800x800
    here) is smaller than both the old 960x720 and the new 1000x860 — so at the
    *default* size the two are indistinguishable and the row-count test above cannot
    see this change at all. Measured: reverting the constants leaves that test
    passing. Rather than leave the change unpinned, resize explicitly to each
    preferred size, which Qt honours for an already-created widget regardless of the
    screen, and assert the taller one shows strictly more of the disc.

    Counted on the ONE track list since R179 (UX review of 0.7.127, M2): the rip
    pane's own Tracks table is gone, so the extra height reaches the list a person
    reads. From 2026-11-03 to then this counted across both tables.
    """
    from platterpus.ui.main_window import _DEFAULT_WINDOW_H, _DEFAULT_WINDOW_W

    window = teardown_threads(config=_set_up())
    try:
        window.show()
        qapp.processEvents()
        table = window._track_table
        table.set_release(_fourteen_track_release())
        window._rip_progress.set_rip_log(
            RipLog(tracks=tuple(TrackResult(number=n) for n in range(1, 15)))
        )
        qapp.processEvents()
        view = table._view
        assert table.has_results(), "floor: the rip's results reached the list"

        def rows_at(width: int, height: int) -> int:
            window.resize(width, height)
            qapp.processEvents()
            window._apply_pane_shares()
            qapp.processEvents()
            row = view.rowHeight(0)
            assert row > 0, "nothing was laid out at this size"
            return view.viewport().height() // row

        was = rows_at(960, 720)  # the geometry that shipped through v0.6.4b8
        now = rows_at(_DEFAULT_WINDOW_W, _DEFAULT_WINDOW_H)
        assert now > was, (
            f"the preferred window size shows {now} track rows against {was} at "
            "the old 960x720 — the taller default buys nothing"
        )
        assert now >= 7, f"only {now} of 14 track-list rows at the preferred size"
    finally:
        window.close()


def test_default_pane_sizes_lift_the_first_two_panes_from_the_rip_pane() -> None:
    """The arithmetic behind the floors, without a window."""
    from platterpus.ui.main_window import _default_pane_sizes

    # Room for everything: the shares stand, untouched.
    assert _default_pane_sizes(1000, (0.2, 0.3, 0.5), (100, 200, 250)) == [
        200,
        300,
        500,
    ]
    # Short track list: lifted to its floor, and only the rip pane pays.
    assert _default_pane_sizes(700, (0.2, 0.3, 0.5), (100, 228, 200)) == [
        140,
        228,
        332,
    ]
    # Both short: both lifted, from the rip pane, which keeps its own floor.
    sizes = _default_pane_sizes(600, (0.2, 0.3, 0.5), (159, 228, 230))
    assert sizes == [159, 211, 230], sizes
    # No floor known (0): plain shares, nothing moved.
    assert _default_pane_sizes(800, (0.2, 0.3, 0.5), (0, 0, 0)) == [160, 240, 400]


def test_the_one_track_list_opens_showing_seven_rows_after_a_rip(
    qapp: QApplication, teardown_threads: Any
) -> None:
    """R179's measure (UX review of 0.7.127, M1/M2): the editable list gets room.

    Before R179, at the preferred size and after a rip, the upper track list sat
    at its four-row floor and the rip pane's own Tracks table showed about four
    more of the same tracks. With one table, the disc IDs folded into Disc
    details and the split at 0/0.60/0.40, the one list shows at least seven,
    with the finished-rip banner, status line and warnings all on screen (the
    strings of the owner's 0.7.117 screenshot, `_populate_like_a_finished_rip`).

    And the rip pane does not pay for it by drawing over itself: its header
    (bar, status, banner, reconciled line, warnings) never overlaps the tabs,
    because `RipProgress._fit_minimum_height` keeps its minimum honest.
    """
    from test_ui_rip_progress import (
        _overlapping_sibling_pairs,
        _populate_like_a_finished_rip,
    )

    from platterpus.ui.main_window import _DEFAULT_WINDOW_H, _DEFAULT_WINDOW_W

    window = teardown_threads(config=_set_up())
    try:
        window.resize(_DEFAULT_WINDOW_W, _DEFAULT_WINDOW_H)
        window.show()
        qapp.processEvents()
        window._track_table.set_release(_fourteen_track_release())
        pane = window._rip_progress
        pane.set_rip_log(
            RipLog(tracks=tuple(TrackResult(number=n) for n in range(1, 15)))
        )
        _populate_like_a_finished_rip(pane)
        qapp.processEvents()
        track_list = window._track_table._view
        # FLOORS, so this cannot pass by measuring nothing: the window is the
        # preferred size, the list really has 14 rows with a height and the
        # Verified column, and the banner whose height caused the report is shown.
        assert (window.width(), window.height()) == (
            _DEFAULT_WINDOW_W,
            _DEFAULT_WINDOW_H,
        ), "the window is not at the preferred size, so this measures nothing"
        assert window._track_table._model.rowCount() == 14
        assert window._track_table.has_results(), "the Verified column is missing"
        assert pane._verdict_banner.isVisible(), "the finished-rip banner is hidden"
        row_height = track_list.rowHeight(0)
        assert row_height > 0, "the track list reported no row height"
        visible = track_list.viewport().height() // row_height
        assert visible >= 7, (
            f"only {visible} of 14 track rows are visible after a rip at "
            f"{window.width()}x{window.height()} (splitter "
            f"{window._content_splitter.sizes()})"
        )
        clashes, examined = _overlapping_sibling_pairs(pane)
        assert examined >= 8, f"the overlap detector examined only {examined}"
        assert not clashes, f"the rip pane draws over itself: {clashes}"
    finally:
        window.close()


# --- Release picker: the wait must be visible in the log -------------------
#
# The maintainer closed the app on 2026-08-05 because it "looked hung" while the
# release picker was open: a 96-second silence in the log, and this path logged
# NOTHING on any branch -- not opened, not waiting, not accepted, not cancelled.
# A user reading a prompt and an app genuinely wedged produced byte-identical
# logs. The dialog-lifecycle half (presented / closed, on the shared
# `CenteredDialog` base) is pinned in `tests/test_dialog_lifecycle_logging.py`.


def _releases(count: int) -> list[ReleaseSummary]:
    return [
        ReleaseSummary(mbid=f"mbid-{i}", title=f"Album {i}", artist_credit="Artist")
        for i in range(count)
    ]


def test_multiple_candidates_log_the_wait_before_it_starts(
    teardown_threads, caplog: pytest.LogCaptureFixture, monkeypatch
) -> None:
    """The line that would have told the maintainer the app was not hung.

    It has to be emitted *before* `exec()` blocks — a line written afterwards is
    exactly as absent as no line at all for the whole time it matters.
    """
    window = teardown_threads()
    window._current_disc_id = "disc-A"
    # Cancel the picker the instant it opens, so the test never blocks.
    monkeypatch.setattr(
        ReleasePickerDialog, "exec", lambda self: QDialog.DialogCode.Rejected
    )
    with caplog.at_level(logging.INFO):
        window._on_mb_releases("disc-A", _releases(4))
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "4 candidates" in text, "the count is what makes the wait explicable"
    assert "not a hang" in text, (
        "the line must say so in words: the reader is a user deciding whether to "
        "kill the app"
    )
    assert "cancelled after" in text, "the outcome branch logged nothing"


def test_choosing_a_release_logs_which_one(
    teardown_threads, caplog: pytest.LogCaptureFixture, monkeypatch
) -> None:
    mb = _mb_answering_a_fetch()
    window = teardown_threads(mb_client=mb)
    window._current_disc_id = "disc-A"
    monkeypatch.setattr(
        ReleasePickerDialog, "exec", lambda self: QDialog.DialogCode.Accepted
    )
    monkeypatch.setattr(ReleasePickerDialog, "selected_mbid", lambda self: "mbid-2")
    with caplog.at_level(logging.INFO):
        window._on_mb_releases("disc-A", _releases(4))
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "user chose mbid-2" in text
    # And the choice the line names is the one fetched.
    assert drain_mb_queue(window), "the fetch for the chosen release never ran"
    assert mb.mbid_calls == ["mbid-2"]


def test_accepted_with_no_selection_is_a_warning_not_a_silent_return(
    teardown_threads, caplog: pytest.LogCaptureFixture, monkeypatch
) -> None:
    """The branch that shouldn't happen still has to be distinguishable.

    A silent return here reads exactly like a cancel, and "the OK button was
    somehow enabled with nothing selected" is a bug worth a line.
    """
    window = teardown_threads()
    window._current_disc_id = "disc-A"
    monkeypatch.setattr(
        ReleasePickerDialog, "exec", lambda self: QDialog.DialogCode.Accepted
    )
    monkeypatch.setattr(ReleasePickerDialog, "selected_mbid", lambda self: "")
    with caplog.at_level(logging.INFO):
        window._on_mb_releases("disc-A", _releases(4))
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert warnings, "the impossible branch logged nothing"
    # SEARCH the records, do not index [0]. `caplog` captures the whole test,
    # including the window construction above, so "the first warning in the
    # process" is not the same claim as "this branch warned" — and the two came
    # apart the moment anything else warned at startup. On PySide6 6.11.2 that is
    # exactly what happens: `standard_shortcut` logs two lines because Qt supplies
    # no binding for Quit or Preferences, so `warnings[0]` became a shortcut
    # message and this test failed for a reason it was not about (CI, 2026-08-18).
    # Order was never the property under test.
    assert any("no selected release" in r.getMessage() for r in warnings), (
        "no warning names the empty selection; got: "
        + repr([r.getMessage() for r in warnings])
    )


def test_a_single_candidate_does_not_claim_a_picker_was_opened(
    teardown_threads, caplog: pytest.LogCaptureFixture
) -> None:
    """Floor against the opposite failure: a log line that is always emitted.

    One match goes straight to the fetch with no dialog, so none of the picker
    lines may appear — otherwise the lines above would be satisfied by a
    `log.info` at the top of the method, which proves nothing.
    """
    mb = _mb_answering_a_fetch()
    window = teardown_threads(mb_client=mb)
    window._current_disc_id = "disc-A"
    with caplog.at_level(logging.INFO):
        window._on_mb_releases("disc-A", _releases(1))
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "release picker" not in text
    assert "candidates" not in text
    # "Straight to the fetch" is the claim, so the fetch is asserted too.
    assert drain_mb_queue(window), "the single candidate was never fetched"
    assert mb.mbid_calls == ["mbid-0"]


# --- The cancel rescue must not eject a drive the cancel already freed -------


def test_a_finished_rip_disarms_the_force_stop_rescue(
    qapp: QApplication, teardown_threads: Any
) -> None:
    """A cancel that works must not be followed by an eject five seconds later.

    **The defect.** `_on_rip_cancel` arms `_force_stop_timer` for 5 s "in case it
    doesn't stop on its own". When the reader *does* stop on its own — the normal
    case, often under two seconds — nothing disarmed it, so `_auto_force_stop`
    fired and ran `_do_force_stop("auto")`, whose own docstring is *"Eject + kill
    the in-container reader"*. The disc came out of a drive nobody asked to open.
    `stop()` was called in exactly two places: the START of the next rip (far too
    late) and inside the rescue itself.

    **Why it is worse than an annoyance.** The only honest test of *"does
    cancelling release the drive?"* is ripping again afterwards, and an
    unconditional eject-and-kill makes that unanswerable in BOTH directions: an
    empty tray reads as a failure that is not real, and a reader freed by the
    rescue reads as a success the cancel did not earn. It made the hardware round
    (task #53) incapable of proving the thing it exists to prove.

    Found 2026-08-18 by auditing the rig script, not by the suite.
    """
    window = teardown_threads()

    # Arm the rescue exactly as a cancel does, without needing a real rip.
    window._force_stop_done = False
    window._force_stop_timer.start(5000)
    assert window._force_stop_timer.isActive(), (
        "the rescue is not armed, so this test would pass without the fix"
    )

    window._on_rip_finished(False, "")

    assert not window._force_stop_timer.isActive(), (
        "the force-stop rescue is still armed after the rip finished — it will "
        "eject the disc seconds from now, for a reader that is already gone"
    )
    # Belt as well as braces: the manual Force-stop button stays enabled for the
    # whole rip, so a press landing after completion must also not eject.
    assert window._force_stop_done is True


def test_the_rescue_still_fires_for_a_rip_that_never_finishes(
    qapp: QApplication,
    teardown_threads: Any,
) -> None:
    """The counter-test: the fix must not disable the rescue it narrows.

    A cancel whose reader hangs never reaches `_on_rip_finished`, which is the
    entire case `_force_stop_timer` exists for. If the fix above had disarmed the
    rescue unconditionally it would have removed the drive recovery, so this pins
    that the timer survives when no completion arrives.
    """
    window = teardown_threads()
    window._force_stop_done = False
    window._force_stop_timer.start(5000)

    # No `_on_rip_finished` — the reader is wedged, which is the point.
    assert window._force_stop_timer.isActive()
    assert window._force_stop_done is False


# --- The one-file report bundle: three defects the rig's own artifacts found ---
#
# All three shipped in v0.6.17 and all three were caught by reading the
# maintainer's uploaded bundles rather than by any test — which is the reason
# these exist. Each is asserted at the level the defect lived at.


def _armed_bundle(window: MainWindow, tmp_path: Path, **kwargs: Any):
    """Arm a bundle the way `_on_rip_finished` does, and return the snapshot.

    Returns `window._pending_evidence_bundle`, so a test can read the outcome
    label and the facts block without the archive ever being built.
    """
    log_file = tmp_path / "album" / "album.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text("stand-in ripper log\n", encoding="utf-8")
    for name, value in kwargs.items():
        setattr(window, name, value)
    window._arm_evidence_bundle(kwargs.get("_success", True), str(log_file))
    window._evidence_bundle_timer.stop()  # no event loop in this test
    return window._pending_evidence_bundle


def test_the_bundle_facts_say_which_pass_each_exit_describes(
    qapp: QApplication, teardown_threads: Any, tmp_path: Path
) -> None:
    """Schema v31's split, in the one-file bundle: the album pass's verdict and
    the securing pass's exit, each under its own name."""
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        securing_pass_started=True, securing_pass_exit_code=1
    )
    ran = _armed_bundle(window, tmp_path, _success=False)
    window._rip_worker = SimpleNamespace(securing_pass_started=False)
    skipped = _armed_bundle(window, tmp_path / "second", _success=True)

    assert ran.facts["album pass exit ok"] == "False"
    assert ran.facts["securing pass exit"] == "1"
    assert skipped.facts["album pass exit ok"] == "True"
    assert skipped.facts["securing pass exit"] == "did not run"
    assert "ripper exit ok" not in ran.facts  # one name per fact, not two


def test_the_bundle_facts_say_what_became_of_the_securing_passs_record(
    qapp: QApplication, teardown_threads: Any, tmp_path: Path
) -> None:
    """TASKS R9, in the one-file rip bundle: kept and where, or MISSING and why.

    A stand-in worker without the attribute (an older worker, a test double)
    reads as "not determined", never as "none due", which would claim a fact.
    """
    from platterpus import record_fate

    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        securing_pass_started=True,
        securing_pass_exit_code=0,
        securing_pass_record=record_fate.RecordFate(
            record_fate.STATE_MISSING, None, "the rip was cancelled"
        ),
    )
    missing = _armed_bundle(window, tmp_path, _success=True)
    window._rip_worker = SimpleNamespace(securing_pass_started=False)
    unknown = _armed_bundle(window, tmp_path / "second", _success=True)

    assert missing.facts["securing pass -j record"] == "MISSING: the rip was cancelled"
    assert unknown.facts["securing pass -j record"].startswith("not determined")


def test_the_rips_diagnostics_records_reach_its_report_bundle(
    qapp: QApplication,
    teardown_threads: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    process_until: Any,
) -> None:
    """TASKS, the `-j` rows: the records must TRAVEL, not just exist.

    cyanrip writes the record in the rips root, which is in no folder the bundle
    walks, so the snapshot must name it and the launcher must hand it to the
    bundle. The worker is read at arming time because `_on_rip_finished` drops it
    straight afterwards.
    """
    from platterpus import evidence_bundle

    record = tmp_path / "rips" / "cyanrip-diagnostics-20260927T000000Z.json"
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(diagnostics_records=(record,))
    pending = _armed_bundle(window, tmp_path)
    window._rip_worker = None  # as `_on_rip_finished`'s `finally` leaves it

    left = record
    assert pending.diagnostics_files == {f"ripperdiagnostics/{left.name}": left}

    captured: list[dict[str, object]] = []

    def record(**kwargs: object) -> object:
        captured.append(kwargs)
        return type("R", (), {"path": None, "error": "stub"})()

    monkeypatch.setattr(evidence_bundle, "build_bundle", record)
    window._launch_evidence_bundle(pending, {})
    assert process_until(lambda: len(captured) == 1)
    assert captured[0]["files"] == {f"ripperdiagnostics/{left.name}": left}


def test_a_deliberate_single_track_rip_is_not_labelled_partial(
    qapp: QApplication, teardown_threads: Any, tmp_path: Path
) -> None:
    """v0.6.17 called the maintainer's own clean 1-track rip `partial`.

    The rip's UI said *"Done — all 1 tracks ripped cleanly, no read errors.
    AccurateRip: all 1 verified"*; the manifest in the archive of that same rip
    said `outcome: partial`. The denominator was the DISC's track count (14)
    rather than what the user selected, so every deliberate track selection came
    out as an incomplete rip — in the artifact a bug report is judged from.
    """
    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads()
    window._current_num_tracks = 14
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="x",
        output_dir=tmp_path,
        track_template="t",
        only_tracks=(1,),
    )
    window._last_rip_log = RipLog(tracks=[TrackResult(number=1)])

    pending = _armed_bundle(window, tmp_path)

    assert pending is not None
    assert pending.outcome == "success", (
        f"a 1-of-1 requested-track rip was labelled {pending.outcome!r}"
    )
    # The facts must let a reader re-derive the label — a verdict with no figures
    # beside it is the shape this project keeps replacing.
    assert pending.facts["tracks requested"] == "1"
    assert pending.facts["tracks on disc"] == "14"


def test_a_genuinely_short_rip_is_still_labelled_partial(
    qapp: QApplication, teardown_threads: Any, tmp_path: Path
) -> None:
    """The counter-test: the denominator fix must not retire the label.

    Asking for three tracks and getting one IS a partial rip, and if the fix
    above had simply stopped comparing counts this would have read `success`.
    """
    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads()
    window._current_num_tracks = 14
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="x",
        output_dir=tmp_path,
        track_template="t",
        only_tracks=(1, 2, 3),
    )
    window._last_rip_log = RipLog(tracks=[TrackResult(number=1)])

    pending = _armed_bundle(window, tmp_path)

    assert pending is not None
    assert pending.outcome == "partial", pending.outcome


def test_a_whole_disc_rip_still_measures_against_the_disc(
    qapp: QApplication, teardown_threads: Any, tmp_path: Path
) -> None:
    """`only_tracks` is empty for a whole-disc rip, which is why the fallback exists."""
    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads()
    window._current_num_tracks = 14
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="x",
        output_dir=tmp_path,
        track_template="t",
        only_tracks=(),
    )
    window._last_rip_log = RipLog(tracks=[TrackResult(number=n) for n in range(1, 5)])

    pending = _armed_bundle(window, tmp_path)

    assert pending is not None
    assert pending.outcome == "partial", (
        "4 of 14 tracks with no explicit selection is a partial rip"
    )


def test_the_bundle_waits_for_the_post_rip_checks_it_claims_to_have_waited_for(
    qapp: QApplication, teardown_threads: Any, tmp_path: Path
) -> None:
    """The headline v0.6.17 defect, asserted as the RELATION that was false.

    Measured on the maintainer's rig: the archive was sealed at 22:20:02.314, the
    FLAC verify landed at 22:20:02.680 and the CTDB verdict at 22:20:03.106 — so
    the report inside carried `checksums: null, ctdb: null, audio_md5: null`
    beneath a manifest line reading *"waited for post-rip: yes — post-rip
    processing finished first"*. Every field true, the sentence false.

    So the property is not "it waits" but "it does not seal while a check is
    still running", and the poll is driven directly rather than through a live
    event loop so the ordering is exact rather than probable.
    """
    window = teardown_threads()
    window._last_rip_log = RipLog(tracks=[TrackResult(number=1)])
    window._current_num_tracks = 1
    pending = _armed_bundle(window, tmp_path)
    assert pending is not None

    built: list[Any] = []
    window._launch_evidence_bundle = lambda p, f: built.append((p, f))  # type: ignore[method-assign]

    # A post-rip check is still running — exactly the state v0.6.17 sealed in.
    release = threading.Event()
    worker = threading.Thread(target=release.wait, daemon=True)
    worker.start()
    window._ctdb_thread = worker
    try:
        window._poll_evidence_bundle()
        assert not built, (
            "the bundle was sealed while the CTDB verify was still running — this "
            "is the defect that archived a report with null verification fields"
        )
        assert window._pending_evidence_bundle is not None, "it stopped polling"
    finally:
        release.set()
        worker.join(timeout=5)

    window._poll_evidence_bundle()
    assert built, "the bundle never sealed after the check finished"
    _p, facts = built[0]
    assert facts["waited for post-rip"].startswith("yes"), facts


def test_the_bundle_does_not_race_the_library_move_of_the_folder_it_reads(
    qapp: QApplication, teardown_threads: Any, tmp_path: Path
) -> None:
    """The new state the settlement fix created, and what tests it.

    `_post_rip_work_settled` is the gate the auto-move-to-library step waits on,
    so it is True at the instant the move is armed and again while the move's own
    daemon runs. Sharing it would put both 500 ms polls in the same tick in an
    order Qt does not define — and the loser walks a directory `shutil.move` is
    relocating, producing a bundle silently missing the album's log, report and
    cue. No exception, no manifest line, just fewer files.
    """
    window = teardown_threads()
    window._last_rip_log = RipLog(tracks=[TrackResult(number=1)])
    window._current_num_tracks = 1
    pending = _armed_bundle(window, tmp_path)
    assert pending is not None

    built: list[Any] = []
    window._launch_evidence_bundle = lambda p, f: built.append((p, f))  # type: ignore[method-assign]

    # Nothing is running, so the OLD predicate says "settled" — but a move is
    # queued against the very folder the bundle would read.
    assert window._post_rip_work_settled(), "precondition: the old gate is open"
    window._pending_library_move = (tmp_path / "album", tmp_path / "library", 0)

    window._poll_evidence_bundle()
    assert not built, (
        "the bundle sealed with a library move queued — it would read a folder "
        "that is about to be relocated"
    )
    assert "library move (queued)" in window._post_rip_still_running(), (
        "a bound that cannot name what it is waiting for is a bound nobody can act on"
    )

    window._pending_library_move = None
    window._poll_evidence_bundle()
    assert built, "the bundle never sealed once the move cleared"


def test_the_file_to_send_waits_until_the_window_knows_where_the_album_went(
    qapp: QApplication, teardown_threads: Any, tmp_path: Path
) -> None:
    """The mover's thread is over, and its answer is still queued (TASKS R455).

    The gate asked the thread alone, so a poll in that moment read the album at the
    folder it had just left, and the file to send held no log, report or cue. The
    move is a real one on a real thread; only the event loop is held back.
    """
    from platterpus.library_move import move_album_folder

    window = teardown_threads()
    window._last_rip_log = RipLog(tracks=[TrackResult(number=1)])
    window._current_num_tracks = 1
    pending = _armed_bundle(window, tmp_path)
    assert pending is not None
    window._last_rip_log_file = pending.album_dir / "album.log"

    built: list[Any] = []
    window._launch_evidence_bundle = lambda p, f: built.append((p, f))  # type: ignore[method-assign]

    mover = window._launch_post_rip_daemon(
        compute=lambda _current: move_album_folder(
            pending.album_dir, tmp_path / "library"
        ),
        signal=window.library_move_done,
        thread_attr="_library_move_thread",
    )
    mover.join(timeout=10)
    assert not mover.is_alive() and not pending.album_dir.exists()

    window._poll_evidence_bundle()
    assert not built, "packed from the folder the album had just left"
    assert "library_move" in window._post_rip_still_running()

    QApplication.processEvents()  # the move's answer, then the step's last word
    window._poll_evidence_bundle()
    assert [p.album_dir for p, _facts in built] == [tmp_path / "library" / "album"]


def test_the_sata_link_check_is_waited_for_like_every_other_step(
    qapp: QApplication, teardown_threads: Any, tmp_path: Path
) -> None:
    """Its answer writes the report and the EAC-layout log again (TASKS R455).

    It was in neither list of steps, so the album could move, and the file to send
    be packed, while the check ran; what it wrote then came too late for both.
    """
    window = teardown_threads()
    window._last_rip_log = RipLog(tracks=[TrackResult(number=1)])
    window._current_num_tracks = 1
    assert _armed_bundle(window, tmp_path) is not None
    built: list[Any] = []
    window._launch_evidence_bundle = lambda p, f: built.append((p, f))  # type: ignore[method-assign]

    release = threading.Event()
    checking = window._launch_post_rip_daemon(
        compute=lambda _current: release.wait(10) and None,
        signal=window.kernel_link_checked,
        thread_attr="_kernel_link_thread",
    )
    try:
        window._poll_evidence_bundle()
        assert not built and not window._post_rip_work_settled()
        assert "kernel_link" in window._post_rip_still_running()
    finally:
        release.set()
        checking.join(timeout=10)
    QApplication.processEvents()
    window._poll_evidence_bundle()
    assert built, "the file to send was never packed once the check was over"


def test_the_bundle_follows_the_album_folder_to_its_new_home(
    qapp: QApplication, teardown_threads: Any, tmp_path: Path
) -> None:
    """If the move already happened, the archive must read the NEW location.

    `_on_library_moved` repoints `_last_rip_log_file` — the same fact the View
    log and Open rip folder buttons use — so the bundle asks that rather than
    keeping its own older answer, and it records the relocation in the facts so a
    reader is never left guessing which directory was archived.
    """
    window = teardown_threads()
    window._last_rip_log = RipLog(tracks=[TrackResult(number=1)])
    window._current_num_tracks = 1
    pending = _armed_bundle(window, tmp_path)
    assert pending is not None
    assert pending.album_dir == tmp_path / "album"

    built: list[Any] = []
    window._launch_evidence_bundle = lambda p, f: built.append((p, f))  # type: ignore[method-assign]

    # The move finished between arming and sealing, as it does on a real rip.
    filed = tmp_path / "library" / "album"
    filed.mkdir(parents=True)
    window._last_rip_log_file = filed / "album.log"

    window._poll_evidence_bundle()

    assert built, "the bundle never sealed"
    sealed, facts = built[0]
    assert sealed.album_dir == filed, (
        f"the archive would have read {sealed.album_dir} — a folder that has moved"
    )
    assert "album folder moved after the rip" in facts, (
        "the relocation was not recorded; an archive that read a different "
        "directory than its manifest names is the failure being prevented"
    )


def test_the_audio_md5_snapshot_shares_a_lifetime_with_its_sibling() -> None:
    """`audio_md5` and `checksums` are one fact in two halves and must live and
    die together.

    Both are set by `_on_checksums_done` in the same instant and answer one
    question between them — "is this the same file" and "is this the same audio" —
    but only the SHA256 half was cleared when a new rip began. A second rip whose
    digests step failed, crashed or was superseded carried the FIRST rip's audio
    MD5 into its own archival record, under the one key whose entire purpose is
    identifying the audio. A stale answer there is worse than a missing one:
    `audio_md5: null` reads as "not computed"; a wrong hash reads as fact. (Found
    2026-08-19 while investigating a rig report whose `audio_md5` was null — not
    the cause of that, a second defect the investigation turned up.)

    **The guarantee changed shape on 2026-09-15 and got stronger.** It used to be
    "two reset lines sit in the same block", which this test asserted by reading
    the source, because the reset sat behind `_on_rip_requested`'s validation and
    reaching it needed a drive, a disc and a backend. Now both fields are
    attributes of `PostRipRecord`, one object created per album — so they share a
    lifetime *by construction*, and no reset block can forget one of them. What is
    asserted is therefore the structural fact rather than the textual one, which
    is also why this no longer has to read source text to say it.
    """
    from platterpus.ui.post_rip_record import PostRipRecord

    fresh = PostRipRecord(generation=0)
    assert fresh.checksums is None and fresh.audio_md5 is None

    carrying = PostRipRecord(generation=1)
    carrying.checksums = {"a.flac": "sha"}
    carrying.audio_md5 = {"a.flac": "md5"}
    # The next album is a NEW record, so there is no path by which it inherits
    # either half — which is the whole point of the album owning its own facts.
    nxt = PostRipRecord(generation=2)
    assert nxt.checksums is None, "a new album inherited the previous one's digests"
    assert nxt.audio_md5 is None, (
        "a new album inherited the previous one's audio identity — the exact "
        "stale-value defect this guards, arriving through the other half"
    )


def test_a_post_rip_check_stops_working_when_a_newer_rip_starts(
    teardown_threads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """MEASURED 2026-08-23: the guard was read at REPORTING time, not at WORKING
    time, and the difference was an ERROR in the user's own diagnostics.

    On the acceptance run the next rip started **2.4 s** after the previous one
    finished, into the same folder (the overwrite guard had missed — a separate
    fix). The evidence bundle abandoned itself at +0.1 s and logged that it had.
    The FLAC verify, CTDB verify and checksum sweep kept reading for another ten
    seconds, and the FLAC verify logged
    ``flac.verify_failed: 01 - Roxanne.flac: ERROR checking for ID3v2 tag`` —
    a claim that the user's archival master is corrupt, about a file that was
    simply being rewritten underneath it. Discarding the result afterwards does
    not unsay that.

    So the assertion is about the WORK, not the result: after the generation
    moves, the verifier must not be called at all. Asserting "no result was
    emitted" would pass against the old code too, which is the vacuous version.
    """
    from platterpus.adapters.flac_verify import FlacVerifyResult

    window = teardown_threads(config=Config(verify_flac_after_rip=True))
    window._backend.self_verifies = False
    calls: list[Path] = []

    # Two events instead of a sleep: the daemon must reach its guard AFTER the
    # generation has moved, and hoping it loses a race is how a test becomes a
    # coin flip. `entered` says the worker is in; `may_proceed` releases it once
    # the next rip has been simulated.
    entered = threading.Event()
    may_proceed = threading.Event()

    def fake_verify(
        rip_dir: Path,
        *,
        wait_for: object = None,
        still_current: object = None,
        verifier: object = None,  # the counted check (TASKS R263)
    ) -> FlacVerifyResult | None:
        entered.set()
        assert may_proceed.wait(10), "the test never released the worker"
        # Stand in for the real worker's own guard, so what is under test is that
        # the predicate ARRIVES and answers False — not a reimplementation of it.
        if callable(still_current) and not still_current():
            return None
        calls.append(rip_dir)
        return FlacVerifyResult(checked=2)

    monkeypatch.setattr("platterpus.ui.main_window_rip.verify_flac_dir", fake_verify)

    album_dir = tmp_path / "Artist" / "Album"
    album_dir.mkdir(parents=True)
    log_file = album_dir / "Album.log"
    log_file.write_text("", encoding="utf-8")
    window._active_rip_params = _params(tmp_path, unknown=False)

    window._on_rip_finished(True, str(log_file))
    finished_generation = window._rip_generation
    assert window._flac_verify_thread is not None
    assert entered.wait(10), "the FLAC verify daemon never started"
    # The next rip starts while the check is in flight — the 2.4 s window.
    window._rip_generation += 1
    may_proceed.set()
    window._flac_verify_thread.join(timeout=10)
    assert not window._flac_verify_thread.is_alive(), "the verify never finished"

    assert calls == [], (
        "the FLAC verify read the album folder after a newer rip had started. "
        "The launcher would discard the verdict, but the reading is what "
        "produced a false 'your master is corrupt' ERROR on the rig"
    )
    # ASSERTED AGAINST THE ALBUM'S OWN RECORD, which is where a verdict lands
    # now. This used to read `window._last_flac_verify_result`, a field the
    # record replaced — so once nothing wrote to it the assertion could only ever
    # pass, and a check that CAN'T fail is decoration. The record for the
    # generation this rip ran under is the one that would have received a verdict
    # had the abandoned check produced one.
    record = window._post_rip_record(finished_generation)
    assert record is not None, "the finished rip should have left a record"
    assert record.flac_verify is None, (
        "a verdict from an abandoned check reached the report"
    )


# --- A second MusicBrainz lookup for one disc must not re-ask ----------------


def test_a_second_lookup_for_the_same_disc_does_not_open_a_second_picker(
    teardown_threads: Any,
) -> None:
    """Two lookups raced for one disc and each opened its own modal picker.

    **Measured on the rig, 2026-08-26.** One `rescan` produced two disc probes;
    their MusicBrainz lookups returned **407 ms apart** for the same disc-id. The
    first picker was answered in 27 ms, the second opened 378 ms later, and it
    blocked every subsequent step of an *unattended* overnight run for **53.5 s**
    until a person clicked it — choosing a different release, which silently
    replaced the tags the first answer had already committed. Seven of that run's
    seven failures descend from this one thing.

    **`_is_stale_mb_result` could not catch it, and that is the lesson.** It asks
    *"is this result for the disc on screen?"* — a guard against a lookup landing
    after the user swapped discs. Both of these results were for the disc on
    screen, so both passed. "Already answered" is a different question and nothing
    was asking it.

    The picker is driven, not stubbed at the boundary: `exec` is patched so the
    test observes how many times the app tries to *present* a picker, which is the
    thing a user experiences.
    """
    from PySide6.QtWidgets import QDialog

    from platterpus.ui.release_picker import ReleasePickerDialog

    # The picker's answer is fetched for real on `_mb_thread` (TASKS R107).
    window = teardown_threads(mb_client=_mb_answering_a_fetch())
    disc = "pNtImOkdBm9RMBIalzx0w9cfsYY-"
    window._current_disc_id = disc
    window._mb_release_chosen_for = ""

    presented: list[int] = []

    def _fake_exec(self: object) -> int:
        presented.append(1)
        return int(QDialog.DialogCode.Accepted)

    original_exec = ReleasePickerDialog.exec
    original_selected = ReleasePickerDialog.selected_mbid
    ReleasePickerDialog.exec = _fake_exec  # type: ignore[method-assign]
    ReleasePickerDialog.selected_mbid = lambda self: (
        "aaaaaaaa-0000-0000-0000-000000000001"
    )  # type: ignore[method-assign,assignment]
    try:
        # Two candidates so the >1 branch (the picker) is the one taken; a single
        # candidate auto-fetches and would not exercise the modal at all.
        releases = [
            ReleaseSummary(
                mbid=f"aaaaaaaa-0000-0000-0000-00000000000{n}",
                title=f"Candidate {n}",
                artist_credit="The Police",
                date="2003",
                country="GB",
                track_count=14,
            )
            for n in (1, 2)
        ]

        window._on_mb_releases(disc, releases)
        assert presented == [1], f"first lookup should present the picker: {presented}"

        # The duplicate. Same disc, same candidates, arriving after the first was
        # answered — exactly the 407 ms race from the rig.
        window._on_mb_releases(disc, releases)
        assert presented == [1], (
            "a SECOND picker was presented for a disc already answered — this is "
            "the rig defect: an unattended run blocks on it, and a user is asked "
            "twice for one disc with the second answer overwriting the first"
        )

        # NON-TRIVIALITY, and it is the half that matters: the guard must suppress
        # a duplicate *answer*, not a deliberate second *question*. A new probe
        # clears it, and the picker must come back.
        window._mb_release_chosen_for = ""
        window._on_mb_releases(disc, releases)
        assert presented == [1, 1], (
            "after a rescan cleared the marker the picker did not re-open, so the "
            "guard is suppressing the question rather than the duplicate"
        )
    finally:
        ReleasePickerDialog.exec = original_exec  # type: ignore[method-assign]
        ReleasePickerDialog.selected_mbid = original_selected  # type: ignore[method-assign]


def test_a_lookup_that_lands_WHILE_the_picker_is_open_does_not_open_a_second(
    teardown_threads: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At most one release picker per disc per scan, including DURING the first.

    TASKS `stateful:one-picker-per-scan`. The test above covers a duplicate that
    lands after the first picker was ANSWERED, when `_mb_release_chosen_for` is
    already set. That marker is written only once the user answers, and
    `exec()` runs a nested event loop, so a second lookup's result queued behind
    the first is delivered INSIDE it, with the marker still empty. Before the fix
    that delivery opened a second picker over the first, and whichever the user
    answered last replaced the tags the other had chosen.

    Delivered the way production delivers it: a queued signal (the MB worker's
    `releases_returned` shape) flushed by the nested loop the stand-in `exec`
    runs, not a direct re-entrant call. And the delivery is asserted to have
    HAPPENED while the picker was open, because a stand-in loop that never
    delivered it would pass this test with the bug in place.
    """
    from PySide6.QtCore import QCoreApplication, QObject, Qt, Signal

    window = teardown_threads()
    disc = "pNtImOkdBm9RMBIalzx0w9cfsYY-"
    window._current_disc_id = disc
    window._mb_release_chosen_for = ""
    chosen = "aaaaaaaa-0000-0000-0000-000000000001"
    # Two candidates, so the picker branch is the one taken.
    releases = [
        ReleaseSummary(
            mbid=f"aaaaaaaa-0000-0000-0000-00000000000{n}",
            title=f"Candidate {n}",
            artist_credit="The Police",
            date="2003",
            country="GB",
            track_count=14,
        )
        for n in (1, 2)
    ]

    class _SecondLookup(QObject):
        releases_returned = Signal(str, list)  # (context, list[ReleaseSummary])

    second_lookup = _SecondLookup()
    open_pickers: list[int] = [0]
    #: How many pickers were open at each moment the second result was delivered.
    delivered_while_open: list[int] = []

    def _deliver(context: str, found: list[ReleaseSummary]) -> None:
        delivered_while_open.append(open_pickers[0])
        window._on_mb_releases(context, found)

    second_lookup.releases_returned.connect(
        _deliver, Qt.ConnectionType.QueuedConnection
    )

    presented: list[int] = []
    outcomes: list[QDialog.DialogCode] = []

    def _fake_exec(self: ReleasePickerDialog) -> int:
        presented.append(len(presented) + 1)
        open_pickers[0] += 1
        try:
            if len(presented) == 1:
                # The second lookup lands while this picker is on screen; the
                # nested loop exec() runs is what delivers it.
                second_lookup.releases_returned.emit(disc, releases)
                QCoreApplication.processEvents()
            return int(outcomes.pop(0) if outcomes else QDialog.DialogCode.Accepted)
        finally:
            open_pickers[0] -= 1

    fetched: list[tuple[str, str]] = []
    monkeypatch.setattr(ReleasePickerDialog, "exec", _fake_exec)
    monkeypatch.setattr(ReleasePickerDialog, "selected_mbid", lambda self: chosen)
    monkeypatch.setattr(
        window,
        "_fetch_release_detail",
        lambda mbid, context: fetched.append((mbid, context)),
    )

    window._on_mb_releases(disc, releases)

    assert delivered_while_open == [1], (
        "the second lookup's result was not delivered inside the open picker's "
        f"event loop ({delivered_while_open}), so this test proved nothing"
    )
    assert presented == [1], (
        f"{len(presented)} release pickers were presented for one disc in one "
        "scan: the second opened over the first while it was still waiting"
    )
    assert fetched == [(chosen, disc)], (
        f"expected one release fetch, for the one answer; got {fetched}"
    )
    assert window._mb_release_chosen_for == disc

    # THE NEW STATE IS RELEASED. Whatever says "a picker is open" must end with
    # the picker, on every exit: a deliberate new question for this disc (a
    # rescan clears the marker) must open a picker again after an answer, and
    # after a cancel too.
    window._mb_release_chosen_for = ""
    outcomes.append(QDialog.DialogCode.Rejected)
    window._on_mb_releases(disc, releases)
    assert presented == [1, 2], "no picker after the first one closed: it stuck open"
    window._on_mb_releases(disc, releases)
    assert presented == [1, 2, 3], "a cancelled picker left the disc unable to ask"


def test_every_place_that_clears_the_disc_id_also_clears_the_chosen_marker() -> None:
    """Two reset sites; updating one and not the other is how the next bug lands.

    `_current_disc_id` is cleared in two places (the disc probe in
    `main_window.py`, and the drive-state reset in `main_window_drive.py`). The
    "already chose a release" marker has to travel with it, or a stale value
    outlives the disc it described. It is not load-bearing today — a stale id
    cannot match a new disc's context — which is exactly why nothing would notice
    it drifting. `docs/testing.md` §5.o: enforce a rule across the codebase, not
    at the place it was learned.
    """
    import re
    from pathlib import Path

    ui = Path(__file__).resolve().parents[1] / "src" / "platterpus" / "ui"
    sites: list[str] = []
    for path in sorted(ui.glob("main_window*.py")):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r'^\s*self\._current_disc_id = ""', text, re.M):
            after = text[m.end() : m.end() + 700]
            sites.append(path.name)
            assert 'self._mb_release_chosen_for = ""' in after, (
                f"{path.name} clears _current_disc_id near offset {m.start()} but "
                "does not clear _mb_release_chosen_for within the same block — the "
                "marker would outlive the disc it describes"
            )
    assert len(sites) >= 2, (
        f"expected at least two reset sites to check, found {sites} — if the "
        "sweep stopped matching, it is asserting nothing"
    )


# --- the rip's own settings, and the checks a newer rip cut short -----------
#
# Both from the 2026-09-15 acceptance run, which passed 241/241 while holding
# reports that contradicted themselves.


def test_the_settings_block_describes_the_rip_not_the_moment_it_was_written(
    teardown_threads, monkeypatch
) -> None:
    """The report is re-written each time a post-rip check lands, and
    `build_settings` read the LIVE config — so a check that finished after the
    user changed a setting produced a record of a configuration the rip never ran
    under.

    Measured: the WAV rip's report says `output_format: "flac"` and
    `rip_goal: "archival"`, and its gates say `derived: "flac-only"`, beside a
    `verification.derived` in the same document reading `{"format": "wav"}`.
    """
    window = teardown_threads()
    window._config.output_format = "wav"
    window._config.rip_goal = "custom"
    from platterpus import rip_report

    window._rip_settings_snapshot = rip_report.build_settings(window._config)

    # The script moves on while the transcode is still finishing.
    window._config.output_format = "flac"
    window._config.rip_goal = "archival"

    settings = window._rip_settings_block()
    assert settings["output_format"] == "wav"
    assert settings["rip_goal"] == "custom"


def test_without_a_snapshot_the_settings_block_still_describes_something() -> None:
    """The fallback is deliberate: a stale-proof block is not worth an absent one."""
    from platterpus.ui.main_window_rip import RipMixin

    class _Stub:
        _config = type("C", (), {"output_format": "flac"})()
        _rip_settings_snapshot = None
        _last_read_offset_effective = 667

    settings = RipMixin._rip_settings_block(_Stub())  # type: ignore[arg-type]
    assert settings["output_format"] == "flac"
    assert settings["read_offset"]["effective"] == 667


def test_a_check_still_in_flight_when_the_next_rip_starts_is_sealed_superseded(
    teardown_threads,
) -> None:
    """The gate said "ran" over a null block on five of eight rips, because the
    only thing that recorded the drop was a log line."""
    window = teardown_threads()
    record = window._capture_post_rip_record(None, None)
    record.pending = {"ctdb", "derived"}

    window._seal_superseded_post_rip_work()

    assert record.superseded == {"ctdb", "derived"}


def test_a_cancelled_rips_superseded_checks_reach_the_report_as_superseded(
    teardown_threads,
) -> None:
    """The 2026-10-04 section I report, end to end through the window.

    A cancel during the securing pass leaves the album pass finished, so the
    chain starts: the launcher must record the check as launched (``pending``
    alone empties as checks return, so it cannot say the chain began), and
    ``_gates_for`` must hand that ledger to the report. Before 2026-10-05 the
    gate read "not run — the rip did not finish" for a check that had begun and
    was then superseded by section J's rip.
    """
    from platterpus import rip_report

    window = teardown_threads()
    record = window._capture_post_rip_record(None, None)
    record.gate_inputs = {
        "ctdb_enabled": True,
        "flac_verify_enabled": False,
        "backend_self_verifies": False,
        "transcode_requested": False,
    }
    record.outcome = {"status": "cancelled"}
    release = threading.Event()
    thread = window._launch_post_rip_daemon(
        compute=lambda _sc: release.wait(10) and None,
        signal=window.ctdb_verify_done,
        thread_attr="_ctdb_thread",
        gate="ctdb",
    )
    try:
        assert record.launched == {"ctdb"}
        window._seal_superseded_post_rip_work()  # the next rip's Start
    finally:
        release.set()
        thread.join(timeout=10)

    assert record.superseded == {"ctdb"}
    assert record.launched == {"ctdb"}, "the ledger of launched checks emptied"
    gates = window._gates_for(record)
    assert gates["ctdb"] == rip_report.SUPERSEDED_GATE, gates

    # The same cancel with no newer rip: the check began and landed, so it ran.
    # This half needs the ledger itself to reach the report, not only the order
    # in which the two relabellings are applied.
    record.superseded = set()
    record.ctdb = object()
    assert window._gates_for(record)["ctdb"] == "ran"


def test_a_check_that_landed_just_before_the_next_start_is_not_called_dropped(
    teardown_threads,
) -> None:
    """Both halves are required, in both directions. A result sitting in the
    report must not be labelled superseded, or the label stops meaning anything."""
    window = teardown_threads()
    record = window._capture_post_rip_record(None, None)
    record.pending = {"ctdb"}
    record.ctdb = object()  # came back microseconds before Start

    window._seal_superseded_post_rip_work()

    assert record.superseded == set()


def test_a_check_never_launched_is_not_reported_as_interrupted(
    teardown_threads,
) -> None:
    """The other half: a rip that never reached its post-rip phase has nothing to
    supersede, and saying otherwise claims work that was never begun."""
    window = teardown_threads()
    record = window._capture_post_rip_record(None, None)
    record.pending = set()

    window._seal_superseded_post_rip_work()

    assert record.superseded == set()


def test_a_result_that_lands_just_before_the_next_start_is_still_written(
    teardown_threads, monkeypatch
) -> None:
    """The report write is debounced by 750 ms; Start wipes what it would write.
    So a check that FINISHES in that window is the one at risk.

    Measured on the 2026-09-15 12:01 run: the MP3 rip's whole post-rip chain
    succeeded and the next rip started **655 ms** after the last result landed.
    Every result was correct, on time, and lost, and the report then said
    `gates: {"derived": "ran"}` over three null blocks.

    The seal used to `return` before flushing when nothing had been superseded,
    which is exactly this case: nothing was dropped, everything finished, and that
    is *why* there was a pending write to lose.
    """
    window = teardown_threads()
    record = window._capture_post_rip_record(None, None)
    record.pending = set()
    record.ctdb = object()
    record.flac_verify = object()
    record.derived_verify = object()
    flushed: list[bool] = []
    monkeypatch.setattr(
        type(window), "_flush_rip_report", lambda self, **kw: flushed.append(True)
    )

    window._seal_superseded_post_rip_work()

    assert record.superseded == set(), "nothing was dropped"
    assert flushed, (
        "the outgoing rip's report was not flushed, so a debounced write armed in "
        "the last 750 ms is destroyed by the state reset that follows"
    )


def test_the_flush_happens_even_when_checks_were_superseded(
    teardown_threads, monkeypatch
) -> None:
    """The other branch, so making the flush unconditional cannot regress it."""
    window = teardown_threads()
    record = window._capture_post_rip_record(None, None)
    record.pending = {"ctdb"}
    flushed: list[bool] = []
    monkeypatch.setattr(
        type(window), "_flush_rip_report", lambda self, **kw: flushed.append(True)
    )

    window._seal_superseded_post_rip_work()

    assert record.superseded == {"ctdb"}
    assert flushed


def test_a_late_result_does_not_write_into_a_folder_the_next_rip_claimed(
    teardown_threads, tmp_path: Path
) -> None:
    """A hazard the per-album record CREATED, so it gets its own regression test.

    Routing a late post-rip result back into its own album's report is the point
    of `ui/post_rip_record.py` — but "its own album's report" is a *path*, and a
    path is only that album's while it still holds that album. Choosing
    **Overwrite** on the already-ripped prompt sends the next rip into the same
    folder, so a late result arriving after that rip has written its own report
    would replace a live album's record with a finished one's: the contamination
    the generation guard exists to prevent, walking back in through the door the
    fix opened.

    Both halves are asserted, because "nothing was written" alone would also pass
    if late writes had simply been switched off — which would put back the data
    loss this whole change is about.
    """
    from platterpus.adapters.transcode import TranscodeResult

    window = teardown_threads()
    shared = tmp_path / "Artist" / "Album"
    shared.mkdir(parents=True)
    log_file = shared / "Album.log"
    log_file.write_text("cyanrip 0.9.4\n", encoding="utf-8")

    # Album A finished here...
    window._rip_generation = 7
    album_a = window._capture_post_rip_record(None, log_file)
    # ...and album B was started with Overwrite, into the very same folder.
    window._rip_generation = 8
    album_b = window._capture_post_rip_record(None, log_file)

    report = shared / "Album.platterpus.json"
    assert not report.exists(), "nothing should have been written yet"

    # A's transcode lands late. It belongs to A, and A's folder is now B's.
    window._record_post_rip_result(
        album_a.generation, "transcode", TranscodeResult(transcoded=2)
    )
    assert report_writer.writer().flush(), "report write timed out"

    assert album_a.transcode == TranscodeResult(transcoded=2), (
        "the result still belongs to album A and must be kept on its record — "
        "declining the WRITE is not a licence to drop the RESULT"
    )
    assert not report.exists(), (
        "album A's late result overwrote the report in a folder album B now owns"
    )
    assert album_b.transcode is None, "and it certainly must not land on album B"


def test_a_late_result_still_writes_when_the_folder_is_still_its_own(
    teardown_threads, tmp_path: Path
) -> None:
    """The other side of the guard above — the case it must NOT block.

    Without this, the reclaimed-folder check could be satisfied by refusing every
    late write, which passes that test and silently restores the 655 ms data loss
    the record was built to fix. Two albums, two folders, one late result.
    """
    from platterpus.adapters.transcode import TranscodeResult

    window = teardown_threads()
    dir_a = tmp_path / "Artist" / "Album A"
    dir_b = tmp_path / "Artist" / "Album B"
    dir_a.mkdir(parents=True)
    dir_b.mkdir(parents=True)
    (dir_a / "A.log").write_text("cyanrip 0.9.4\n", encoding="utf-8")
    (dir_b / "B.log").write_text("cyanrip 0.9.4\n", encoding="utf-8")

    window._rip_generation = 3
    album_a = window._capture_post_rip_record(None, dir_a / "A.log")
    window._rip_generation = 4
    window._capture_post_rip_record(None, dir_b / "B.log")

    window._record_post_rip_result(
        album_a.generation, "transcode", TranscodeResult(transcoded=2)
    )
    assert report_writer.writer().flush(), "report write timed out"

    assert (dir_a / "A.platterpus.json").exists(), (
        "a late result for an album whose folder is still its own must be written"
    )
    assert not (dir_b / "B.platterpus.json").exists(), (
        "and it must not have been written against the album that is current"
    )


# ---------------------------------------------------------------------------
# ONE INSTALL AT A TIME, WHATEVER OPENED IT.
#
# Three launch-time surfaces open modal dialogs, and only ONE of them asked
# whether something else already had the floor. `_interruption_blocker` was
# written for the cyanrip check and its docstring predicted this exact failure
# — *"stacking a window-modal box on top of an application-modal 'Set up
# Platterpus?' — input-blocked, and answering both runs the install pipeline
# twice"* — and it was never applied to the other two. That is `docs/testing.md`
# §5.o: a rule enforced at the place it was learned.
#
# The sequence on a machine with no cyanrip, which is every fresh install:
#
#   1. `app.py` arms `run_dependency_check_async()` — off-thread, and slow,
#      because probing cyanrip enters a cold Distrobox container.
#   2. `singleShot(0)` runs `_maybe_offer_first_run_setup`; the host stack is
#      not ready, so "Set up Platterpus?" opens a nested `exec()` loop.
#   3. The dependency worker finishes INSIDE that loop. `_on_dependency_check_done`
#      is a queued slot, so Qt delivers it there, and `_resolve_missing_unified`
#      calls `open_host_setup_dialog()` for the wizard items.
#   4. The user answers Yes to the question still underneath → a second
#      `open_host_setup_dialog()`.
#
# Each dialog owns its own `HostSetupWorker`, and that worker's guard is
# per-dialog (`if self._thread is not None`), so two of them run `git`, `meson`,
# `ninja`, `sudo install` and `distrobox-export` against the same container at
# once. The double dialog and the failed install are one defect.
# ---------------------------------------------------------------------------


class _StubSignal:
    def connect(self, *_a: object, **_k: object) -> None:
        return None


def test_the_setup_wizard_cannot_be_opened_on_top_of_itself(
    teardown_threads, monkeypatch
) -> None:
    """Re-entering `open_host_setup_dialog` during its own nested loop is refused.

    Modelled as the real thing does it: a queued slot arriving while the wizard's
    `exec()` is spinning. `exec()` blocks *clicks*, which is why this was never
    caught by hand — but it does not block a signal Qt delivers on the GUI thread.
    """
    import platterpus.ui.host_setup_dialog as hsd

    built: list[object] = []
    reentered: list[bool] = []

    class FakeDialog:
        def __init__(self, *_a: object, **_k: object) -> None:
            built.append(self)
            self.setup_finished = _StubSignal()
            self.raised = 0

        # `window_modality.run_window_modal` reads the parent before `exec()`;
        # the stand-in has none, so nothing about its modality is set (TASKS R348).
        def parentWidget(self) -> None:  # Qt API
            return None

        def exec(self) -> int:
            if not reentered:
                reentered.append(True)
                window.open_host_setup_dialog()
            return 1

        # The refusal RAISES the open wizard rather than dropping the request, so
        # the stand-in has to answer these or the test passes for the wrong reason
        # — a stub thinner than the product hides the product's behaviour.
        def raise_(self) -> None:
            self.raised += 1

        def activateWindow(self) -> None:  # Qt API
            return None

    monkeypatch.setattr(hsd, "HostSetupDialog", FakeDialog)
    window = teardown_threads()
    monkeypatch.setattr(window, "_build_host_setup", lambda: object())

    window.open_host_setup_dialog()

    assert reentered == [True], "the re-entry this test models did not happen"
    assert len(built) == 1, (
        f"{len(built)} setup wizards were constructed from one entry point "
        "re-entered during its own nested event loop; each owns a HostSetupWorker, "
        "so both build and `sudo install` into the same container concurrently"
    )
    # And the refusal is not a silent drop: the user asked for a setup window and
    # there is one, so it is put in front of them.
    assert built[0].raised == 1, "the already-open wizard was not raised"


def test_a_dependency_report_waits_for_the_floor_instead_of_stacking(
    teardown_threads, monkeypatch
) -> None:
    """The launch-time race, from the other side: the queued slot must not stack.

    `_on_dependency_check_done` is delivered on the GUI thread inside whatever
    nested `exec()` loop is spinning — at launch, routinely the first-run
    "Set up Platterpus?" box. Opening the wizard from there put a second modal
    over an unanswered one.
    """
    window = teardown_threads()
    resolved: list[object] = []
    monkeypatch.setattr(window, "_resolve_missing_unified", resolved.append)
    monkeypatch.setattr(
        window, "_modal_floor_blocker", lambda: "a dialog has the floor"
    )

    deferred: list[int] = []
    from PySide6.QtCore import QTimer

    monkeypatch.setattr(
        QTimer, "singleShot", staticmethod(lambda ms, *_cb: deferred.append(ms))
    )

    required = SimpleNamespace(spec=SimpleNamespace(optional=False))
    report = SimpleNamespace(missing=[required], install_results=[])
    window._apply_dependency_report(object(), report, show_summary=False)

    assert resolved == [], "the wizard was opened over a dialog that had the floor"
    assert deferred, "the report was dropped rather than re-delivered"


def test_a_deferred_dependency_report_gives_up_loudly_not_forever(
    teardown_threads, monkeypatch, caplog
) -> None:
    """The bound, and that it says so — for a report that only summarises.

    A summary the user asked for that surfaces minutes later is attached to
    nothing they are doing. Giving up is correct; giving up *silently* would be
    the no-op-failure shape this project forbids, so the log line is the
    assertion. A report with a missing REQUIRED tool has no bound since TASKS
    R96: the test below.
    """
    import logging as _logging

    from platterpus.ui import main_window_deps

    window = teardown_threads()
    monkeypatch.setattr(window, "_resolve_missing_unified", lambda _r: None)
    monkeypatch.setattr(
        window, "_modal_floor_blocker", lambda: "a dialog has the floor"
    )
    from PySide6.QtCore import QTimer

    monkeypatch.setattr(QTimer, "singleShot", staticmethod(lambda _ms, *_cb: None))

    report = SimpleNamespace(missing=[], install_results=[])
    with caplog.at_level(_logging.WARNING):
        for _ in range(main_window_deps._DEP_RESOLVE_MAX_DEFERRALS + 1):
            window._apply_dependency_report(object(), report, show_summary=True)

    assert any("gave up re-delivering" in r.message for r in caplog.records), (
        "the deferral budget ran out without saying so"
    )
    # And the budget resets, so a later report is not born already exhausted.
    assert window._dep_resolve_deferrals == 0


def test_a_held_report_of_a_missing_required_tool_is_never_given_up(
    teardown_threads, monkeypatch, caplog
) -> None:
    """TASKS R96: "deferred, never dropped" now holds past the old 30 s.

    A missing required tool is what stops the app working, and a user can stay
    in another dialog for minutes. Ten budgets' worth of holds later the report
    is still held, still re-armed, and delivered the moment the floor is free.
    """
    import logging as _logging

    from platterpus.ui import main_window_deps

    window = teardown_threads()
    resolved: list[object] = []
    monkeypatch.setattr(window, "_resolve_missing_unified", resolved.append)
    monkeypatch.setattr(window, "_show_dep_summary", lambda *_a, **_k: None)
    busy = ["a dialog has the floor"]
    monkeypatch.setattr(window, "_modal_floor_blocker", lambda: busy[0])
    from PySide6.QtCore import QTimer

    armed: list[object] = []
    monkeypatch.setattr(
        QTimer, "singleShot", staticmethod(lambda _ms, *cb: armed.append(cb[-1]))
    )
    required = SimpleNamespace(spec=SimpleNamespace(optional=False))
    report = SimpleNamespace(missing=[required], install_results=[])
    holds = 10 * main_window_deps._DEP_RESOLVE_MAX_DEFERRALS
    with caplog.at_level(_logging.INFO):
        window._apply_dependency_report(object(), report, show_summary=False)
        for _ in range(holds):
            armed[-1]()  # the retry, as the timer would fire it

    assert "gave up re-delivering" not in caplog.text, "a missing tool was dropped"
    assert len(armed) == holds + 1, "a hold was not re-armed"
    assert resolved == [], "resolved over a dialog that had the floor"
    assert caplog.text.count("holding the dependency report") <= 12, (
        "a hold with no bound logged every attempt"
    )
    busy[0] = ""
    armed[-1]()
    assert resolved == [report], "the held report was not delivered once free"


# --- The dependency line (About's Setup section since TASKS R348) -----------
#
# It renders a verdict, and a verdict rendered wrong is the failure this project
# cares about most: a window that says "all present" before anything has looked
# would be asserting something it cannot know. Setup & Updates showed it until
# R348 retired that window; Help → About Platterpus shows it now.


def test_the_dependency_line_is_tri_state_not_a_boolean() -> None:
    """ "Not checked yet" must never render as "nothing is wrong"."""
    from platterpus.ui.dependency_check_status import dependency_summary_line

    assert "Not checked yet" in dependency_summary_line(None)
    # And it is not accidentally the same string as the healthy case.
    healthy = dependency_summary_line(SimpleNamespace(missing=[]))
    assert "Not checked yet" not in healthy
    assert "✓" in healthy


def test_the_dependency_line_separates_required_from_optional() -> None:
    """A missing optional tool is not a problem; a missing required one is.

    They render with different markers because status is never colour alone —
    a greyscale screenshot or a forced-colors theme drops hue entirely.
    """
    from platterpus.ui.dependency_check_status import dependency_summary_line

    def item(name: str, *, optional: bool) -> object:
        return SimpleNamespace(name=name, spec=SimpleNamespace(optional=optional))

    required = dependency_summary_line(
        SimpleNamespace(missing=[item("cyanrip", optional=False)])
    )
    assert "⚠" in required and "cyanrip" in required

    optional_only = dependency_summary_line(
        SimpleNamespace(missing=[item("picard", optional=True)])
    )
    assert "✓" in optional_only, "a missing OPTIONAL tool must not read as a fault"
    assert "picard" in optional_only, "…but it must still be named"


# ---------------------------------------------------------------------------
# "CHECK DEPENDENCIES SEEMS TO FREEZE, NOT RESPOND, OR GIVE NO ERROR."
#
# The maintainer's report, 2026-09-28. The probe runs off the GUI thread, so the
# window never froze — it LOOKED dead four ways, and each test below drives the
# real path for one of them with probes that block: (1) nothing said a check was
# running; (2) a second click was silently ignored; (3) a wedged container meant
# minutes with no result, and a check that stopped early returned a partial report
# with no marker, which the summary then called complete; (4) a result held back
# for another dialog could be given up on with only a log line.
# ---------------------------------------------------------------------------


def _dep_spec(
    dep_id: str, probe: Any, *, optional: bool = False, display: str = ""
) -> Any:
    from platterpus.deps.registry import DependencySpec, Tier

    return DependencySpec(
        dep_id=dep_id,
        display_name=display or dep_id,
        probe=probe,
        min_version=(0, 0, 0),
        tier=Tier.MANUAL,
        install_command=None,
        search_string=f"install {dep_id}",
        optional=optional,
    )


def _blocking_probe(release: threading.Event, calls: list[str], dep_id: str) -> Any:
    """A probe that waits for the test, standing in for a cold container.

    It does NOT go through `VERSION_PROBE`, so the deadline cannot kill it: the
    tests that need a kill use a real sleeping child instead (see
    `test_the_deadline_stops_a_wedged_check_and_the_summary_says_what_it_skipped`).
    """
    from platterpus.deps.checks import ProbeResult

    def probe() -> ProbeResult:
        calls.append(dep_id)
        release.wait(10.0)
        return ProbeResult(present=True, version=(1, 0, 0), location=f"/x/{dep_id}")

    return probe


def _quiet_config() -> Config:
    """First-run offers answered, so no deferred offer opens a modal mid-poll."""
    return Config(
        host_setup_prompted=True,
        drive_setup_prompted=True,
        appimage_integration_prompted=True,
    )


def _capture_message_boxes(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    shown: list[tuple[str, str]] = []
    for kind in ("information", "warning"):
        monkeypatch.setattr(
            message_boxes,
            kind,
            lambda _parent, title, text, *_a, **_k: shown.append((title, text)),
        )
    return shown


def _pump_until(qapp: QApplication, done: Any, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while not done() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    assert done(), "timed out waiting for the dependency check"


def _status_bar_text(window: MainWindow) -> str:
    """What the status bar paints. A temporary message (a menu item's status tip)
    covers the bar's normal widgets, which Qt hides while one shows; otherwise it
    is the dependency sentence's label, if one was built and is not hidden."""
    bar = window.statusBar()
    if bar.currentMessage():
        return bar.currentMessage()
    label = window._dep_status_label
    if label is None or not label.isVisibleTo(window):
        return ""
    return str(label.text())


@pytest.mark.parametrize("tip", ["", "an item's own status tip"])
def test_opening_a_menu_does_not_wipe_the_dependency_sentence(
    teardown_threads, qapp: QApplication, tip: str
) -> None:
    """Code review 2026-09-28 (R8): the sentence went on the bar as a TEMPORARY
    message, and Qt replaces that with each menu item's status tip — empty for
    every Tools item — so opening Tools blanked it, while its tooltip kept the
    old text. `incomplete_background_message` tells the user to open Tools →
    Setup & Updates, and doing so wiped the only notice that the ripper's state
    was unknown. Driven through a real menu on a shown window, since the wipe is
    Qt's own status-tip handling. The second case is the state the fix creates:
    an item that HAS a tip covers the sentence while it is hovered, and the
    sentence must come back when the menu closes."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = teardown_threads()
    window.show()
    try:
        qapp.processEvents()
        window._show_dependency_status("ⓘ probe sentence")
        qapp.processEvents()  # a bar built on a shown window is shown by a queued call
        before = _status_bar_text(window)
        assert before.endswith("ⓘ probe sentence"), before

        bar = window.menuBar()
        tools = next(a for a in bar.actions() if "Tools" in a.text())
        menu = tools.menu()
        assert menu is not None and menu.actions(), "no Tools menu to open"
        for action in menu.actions():
            action.setStatusTip(tip)
        bar.setActiveAction(tools)
        qapp.processEvents()
        QTest.keyClick(menu, Qt.Key.Key_Down)  # moves through an item's status tip
        qapp.processEvents()
        assert _status_bar_text(window) == (tip or before), "the tip was not shown"
        QTest.keyClick(menu, Qt.Key.Key_Escape)
        qapp.processEvents()

        assert _status_bar_text(window) == before, "the menu wiped the sentence"
        label = window._dep_status_label
        # The tooltip goes through `plain_tooltip` (peer review 2.6).
        from platterpus.ui.plain_text import plain_tooltip

        assert label is not None and label.toolTip() == plain_tooltip(before)
        assert label.textFormat() == Qt.TextFormat.PlainText
        assert not window.statusBar().toolTip(), "a second copy that can go stale"
    finally:
        window.hide()


def _dep_check_action(window: Any) -> Any:
    """Tools → Check dependencies, the check's one menu home (TASKS R348)."""
    from PySide6.QtWidgets import QMenu

    for menu in window.menuBar().findChildren(QMenu):
        for action in menu.actions():
            if action.text() == "Check &dependencies":
                return action
    raise AssertionError("no Check dependencies item in the menus")


def _about_setup_line(window: Any, label: str) -> str:
    """The line About's Setup section would show now, by its label."""
    return dict(window._setup_standing_rows())[label]


def test_a_user_check_says_it_is_running_and_the_outcome_replaces_it(
    teardown_threads, qapp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(1) The click is visibly answered at once, and the answer is replaced.

    Driven through the real menu item (Setup & Updates' button until TASKS
    R348), because the item is what the maintainer presses and what looked dead.
    """
    window = teardown_threads(config=_quiet_config())
    release = threading.Event()
    calls: list[str] = []
    window._dependency_manager = DependencyManager(
        specs=[_dep_spec("slow", _blocking_probe(release, calls, "slow"))]
    )
    shown = _capture_message_boxes(monkeypatch)
    try:
        _dep_check_action(window).trigger()

        status = _status_bar_text(window)
        assert "Checking dependencies" in status, status
        assert "can take up to a minute" in status, status

        release.set()
        _pump_until(qapp, lambda: window._dep_check_thread is None and shown)

        status = _status_bar_text(window)
        assert "Checking" not in status, (
            f"the running message outlived its check: {status}"
        )
        assert "Dependency check finished" in status, status
        assert "All required tools present" in status, status
        assert "All required tools present" in _about_setup_line(window, "Dependencies")
        assert shown[0][0] == "Dependency check complete"
    finally:
        release.set()


def test_a_second_click_says_so_starts_no_second_probe_and_shows_the_result(
    teardown_threads, qapp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(2) The launch check is running silently; the user clicks anyway.

    Three claims: the click is answered on screen, no second probe starts, and
    the silent check is UPGRADED so its summary is shown — the user has now asked
    for exactly that result.
    """
    window = teardown_threads(config=_quiet_config())
    release = threading.Event()
    calls: list[str] = []
    window._dependency_manager = DependencyManager(
        specs=[_dep_spec("slow", _blocking_probe(release, calls, "slow"))]
    )
    shown = _capture_message_boxes(monkeypatch)
    window.run_dependency_check_async(show_summary=False)  # the launch check
    running = window._dep_check_thread
    assert running is not None
    try:
        _pump_until(qapp, lambda: calls == ["slow"])
        # A silent check puts nothing on the status bar.
        assert _status_bar_text(window) == ""

        _dep_check_action(window).trigger()

        assert window._dep_check_thread is running, "a second check was started"
        assert "already running" in _status_bar_text(window)
        assert window._dep_check_show_summary is True, (
            "the silent check was not upgraded"
        )

        release.set()
        _pump_until(qapp, lambda: window._dep_check_thread is None and shown)
        assert calls == ["slow"], f"the probe ran {len(calls)} times, not once"
        assert shown[0][0] == "Dependency check complete", (
            "the upgraded check landed without showing the summary the click asked for"
        )
    finally:
        release.set()


def test_the_deadline_stops_a_wedged_check_and_the_summary_says_what_it_skipped(
    teardown_threads, qapp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """(3) A wedged ripper is killed at the deadline, and nothing claims "all present".

    A real child that never answers, so the kill is real. The spec list is built
    so the pre-fix code would have said the ONE sentence an incomplete check must
    not: the only thing missing is optional, which used to lead to "✓ Everything
    required is installed — you're ready to rip", while cyanrip had not been
    checked at all.
    """
    from platterpus.deps import manager as dep_manager
    from platterpus.deps.checks import ProbeResult, check_cyanrip

    tool = tmp_path / "cyanrip"
    tool.write_text("#!/bin/sh\nexec sleep 20\n", encoding="utf-8")
    tool.chmod(0o755)
    reached_after: list[str] = []

    def after() -> ProbeResult:
        reached_after.append("after")
        return ProbeResult(present=True, version=(1, 0, 0), location="/x")

    monkeypatch.setattr(dep_manager, "CHECK_DEADLINE_S", 0.5)
    window = teardown_threads(config=_quiet_config())
    window._dependency_manager = DependencyManager(
        specs=[
            _dep_spec(
                "extra",
                lambda: ProbeResult(present=False, version=None, location=None),
                optional=True,
            ),
            _dep_spec("cyanrip", lambda: check_cyanrip(tool)),
            _dep_spec("after", after, display="metaflac (FLAC tag editor)"),
        ]
    )
    shown = _capture_message_boxes(monkeypatch)
    offers: list[bool] = []
    monkeypatch.setattr(
        window,
        "_offer_optional_install",
        lambda _m, _items, required_all_ok=False: offers.append(required_all_ok),
    )
    try:
        started = time.monotonic()
        window._on_check_dependencies()
        _pump_until(qapp, lambda: window._dep_check_thread is None and shown)
        assert time.monotonic() - started < 10.0, "the deadline did not stop the check"

        title, text = shown[0]
        assert title == "Dependency check incomplete", title
        assert "Not checked: cyanrip, metaflac (FLAC tag editor)." in text, text
        assert "stopped after 0.5 s" in text, text
        assert "Optional (not installed): extra." in text, text
        for claim in ("All required tools present", "Everything required is installed"):
            assert claim not in text, f"an incomplete check said {claim!r}"
        assert offers == [], "an incomplete check offered optional installs"
        assert reached_after == [], "a spec after the deadline was still probed"

        status = _status_bar_text(window)
        assert "Check incomplete" in status and "cyanrip" in status, status
        line = _about_setup_line(window, "Dependencies")
        assert line.startswith("⚠") and "cyanrip" in line, line
        assert "All required tools present" not in line, line
    finally:
        pass


def test_a_silent_check_that_did_not_finish_says_so_on_the_status_bar(
    teardown_threads, qapp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The launch check stays silent when it completes — but not when it stopped.

    A stopped launch check leaves the ripper's state unknown; one status line is
    the least that says so without a dialog nobody asked for.
    """
    from platterpus.deps.manager import DependencyReport

    window = teardown_threads()
    shown = _capture_message_boxes(monkeypatch)
    report = DependencyReport(
        unchecked=[_dep_spec("cyanrip", lambda: None)],
        unchecked_reason="the check stopped after 120 s because it was taking too long",
    )
    window._dep_check_manager = window._dependency_manager
    window._dep_check_show_summary = False
    window._on_dependency_check_done(report)
    status = _status_bar_text(window)
    assert "did not finish" in status and "cyanrip" in status, status
    assert shown == [], "a silent check opened a dialog"

    # The sentence now stays until it is replaced (code review R8), so a later
    # silent check that completes must replace it, or "did not finish" would
    # outlive the check that did finish.
    window._dep_check_manager = window._dependency_manager
    window._on_dependency_check_done(DependencyReport())
    status = _status_bar_text(window)
    assert "did not finish" not in status, status
    assert "All required tools present" in status, status
    assert shown == [], "a silent check opened a dialog"

    quiet = teardown_threads()
    quiet._dep_check_manager = quiet._dependency_manager
    quiet._dep_check_show_summary = False
    quiet._on_dependency_check_done(DependencyReport())
    assert _status_bar_text(quiet) == "", "a complete silent check nagged"


def test_giving_up_on_a_user_check_says_so_on_screen(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(4) The bounded wait for another dialog ends VISIBLY for a check the user asked for.

    And the launch check keeps its log-only behaviour: the same give-up there
    must put nothing on the status bar.
    """
    from PySide6.QtCore import QTimer

    from platterpus.ui import main_window_deps

    window = teardown_threads()
    monkeypatch.setattr(window, "_resolve_missing_unified", lambda _r: None)
    monkeypatch.setattr(
        window, "_modal_floor_blocker", lambda: "a dialog has the floor"
    )
    monkeypatch.setattr(QTimer, "singleShot", staticmethod(lambda _ms, *_cb: None))

    report = SimpleNamespace(missing=[], install_results=[])
    window._apply_dependency_report(object(), report, show_summary=True)
    assert "will be shown when the dialog" in _status_bar_text(window)
    for _ in range(main_window_deps._DEP_RESOLVE_MAX_DEFERRALS):
        window._apply_dependency_report(object(), report, show_summary=True)
    status = _status_bar_text(window)
    assert "was not shown" in status and "Help → About Platterpus" in status, status

    silent = teardown_threads()
    monkeypatch.setattr(silent, "_resolve_missing_unified", lambda _r: None)
    monkeypatch.setattr(
        silent, "_modal_floor_blocker", lambda: "a dialog has the floor"
    )
    required = SimpleNamespace(spec=SimpleNamespace(optional=False))
    silent_report = SimpleNamespace(missing=[required], install_results=[])
    for _ in range(main_window_deps._DEP_RESOLVE_MAX_DEFERRALS + 1):
        silent._apply_dependency_report(object(), silent_report, show_summary=False)
    assert _status_bar_text(silent) == "", "the launch check nagged"


def test_a_report_held_for_another_dialog_keeps_its_optional_tools(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The deferral must not drop part of the result it is holding.

    `report.missing` used to be narrowed to the required tools BEFORE the floor
    check, so a report that had to wait came back with its optional tools gone:
    the offer and the "Optional (not installed)" line vanished after the wait.
    """
    from PySide6.QtCore import QTimer

    window = teardown_threads()
    held: list[Any] = []
    monkeypatch.setattr(
        QTimer, "singleShot", staticmethod(lambda _ms, *cb: held.append(cb[-1]))
    )
    busy = ["a dialog has the floor"]
    monkeypatch.setattr(window, "_modal_floor_blocker", lambda: busy[0])
    offered: list[list[str]] = []
    monkeypatch.setattr(
        window,
        "_offer_optional_install",
        lambda _m, items, required_all_ok=False: offered.append(
            [i.spec.dep_id for i in items]
        ),
    )
    optional = SimpleNamespace(spec=SimpleNamespace(optional=True, dep_id="picard"))
    report = SimpleNamespace(missing=[optional], install_results=[])

    window._apply_dependency_report(object(), report, show_summary=True)
    assert held and offered == []
    busy[0] = ""
    held[0]()  # the re-delivery, once the dialog has closed
    assert offered == [["picard"]], "the optional tool was lost while the report waited"


def test_an_overrunning_check_is_reported_even_if_a_probe_ignores_the_deadline(
    teardown_threads, qapp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The backstop: it needs no cooperation from the check it is watching.

    Every real probe honours the deadline. This one does not (it never enters
    `VERSION_PROBE`), which is the day the backstop exists for: the user is told
    the check is overdue instead of watching "Checking…" forever.

    Driven with a SILENT check on purpose, because that is the harder half: a
    silent check does not normally write its outcome to the status bar, so an
    overdue warning it caused would otherwise outlive it.
    """
    from platterpus.deps import manager as dep_manager
    from platterpus.ui import main_window_deps

    monkeypatch.setattr(dep_manager, "CHECK_DEADLINE_S", 0.2)
    monkeypatch.setattr(main_window_deps, "_OVERDUE_GRACE_S", 0.2)
    window = teardown_threads(config=_quiet_config())
    release = threading.Event()
    calls: list[str] = []
    window._dependency_manager = DependencyManager(
        specs=[_dep_spec("deaf", _blocking_probe(release, calls, "deaf"))]
    )
    shown = _capture_message_boxes(monkeypatch)
    try:
        window.run_dependency_check_async(show_summary=False)
        _pump_until(qapp, lambda: "did not stop" in _status_bar_text(window), 5.0)
        assert window._dep_check_thread is not None, "the backstop fired too late"
        release.set()
        _pump_until(qapp, lambda: window._dep_check_thread is None)
        status = _status_bar_text(window)
        assert "did not stop" not in status, (
            "the overdue warning outlived the check it described"
        )
        assert "Dependency check finished" in status, status
        assert shown == [], "a silent check opened a dialog"
    finally:
        release.set()


def test_the_dependency_line_never_says_all_present_for_an_incomplete_check() -> None:
    """Whatever the checked tools said, a stopped check is ⚠ and names the rest."""
    from platterpus.deps.checks import ProbeResult
    from platterpus.deps.manager import DependencyReport
    from platterpus.deps.resolvers import MissingItem
    from platterpus.ui.dependency_check_status import dependency_summary_line

    cyanrip = _dep_spec("cyanrip", lambda: None)
    line = dependency_summary_line(
        DependencyReport(unchecked=[cyanrip], unchecked_reason="it stopped")
    )
    assert line.startswith("⚠"), line
    assert "cyanrip" in line and "it stopped" in line, line
    assert "All required tools present" not in line, line
    # And a REAL MissingItem is named by its spec, not rendered as "?".
    missing = MissingItem(
        spec=_dep_spec("metaflac", lambda: None, display="metaflac (FLAC tag editor)"),
        probe=ProbeResult(present=False, version=None, location=None),
    )
    named = dependency_summary_line(DependencyReport(missing=[missing]))
    assert "metaflac (FLAC tag editor)" in named and "?" not in named, named


# ---------------------------------------------------------------------------
# THE BUNDLE STAMP MAY NOT ASSERT THE FLUSH BEFORE THE FLUSH HAPPENS.
#
# Found by the cyanrip fork in our own 2026-09-19 evidence bundle (round 23 lap 1
# §H1): the stamp reads twelve seconds BEFORE the `generated_at` of the report it
# bundles. The sentence used to read "...and the report was flushed" and was
# composed five lines above the `_flush_rip_report()` call — so the archive
# asserted a state that came into being afterwards, about a revision of the report
# that did not exist yet.
#
# It is the shape their own §0.3 is built on, arriving in our tooling: *no line
# printed at time T can report a fact that comes into being at T+1.* Their
# per-track line claimed an encode that had not been joined; ours claimed a flush
# that had not been called.
# ---------------------------------------------------------------------------


def _seal_bundle(window, monkeypatch, *, flush):
    """Drive one bundle seal to completion and return its facts."""
    from platterpus.ui.main_window_rip import _PendingBundle

    built: list[tuple[object, dict[str, str]]] = []
    monkeypatch.setattr(
        window, "_launch_evidence_bundle", lambda p, f: built.append((p, f))
    )
    monkeypatch.setattr(window, "_album_folder_settled", lambda: True)
    monkeypatch.setattr(window, "_post_rip_failure_summary", lambda: "")
    monkeypatch.setattr(window, "_flush_rip_report", flush)
    window._pending_evidence_bundle = _PendingBundle(
        stamp="20260921t000000z",
        app_version="0.6.52",
        outcome="ok",
        album_dir=None,
        diagnostics="",
        generation=window._rip_generation,
        deadline=float("inf"),
        facts={},
    )
    window._poll_evidence_bundle()
    assert built, "the bundle never sealed"
    return built[0][1]


def test_the_bundle_stamp_reports_the_flush_it_actually_did(
    teardown_threads, monkeypatch
) -> None:
    """A flush that SUCCEEDED is reported, and one that FAILED is not claimed.

    The second half is the real assertion. The old stamp predicted the flush
    ("...and the report was flushed") five lines before calling it, then appended
    "The final report write could not be flushed." on the failure path — so a
    failed flush produced an archive asserting **both**. Deriving the sentence
    from the outcome is what makes the two mutually exclusive.
    """
    window = teardown_threads()
    ok = _seal_bundle(window, monkeypatch, flush=lambda: None)["waited for post-rip"]
    assert ok.startswith("yes"), ok
    assert "was then flushed" in ok, ok
    assert "could not be flushed" not in ok, ok


def test_a_failed_flush_is_never_reported_as_a_successful_one(
    teardown_threads, monkeypatch
) -> None:
    def boom() -> None:
        raise OSError("disk went away")

    window = teardown_threads()
    stamp = _seal_bundle(window, monkeypatch, flush=boom)["waited for post-rip"]
    assert "could not be flushed" in stamp, stamp
    assert "was then flushed" not in stamp, (
        "the stamp claims the flush succeeded AND failed — which is what "
        "predicting it above the call produced"
    )


def test_a_finished_dependency_probe_reaches_the_subsystem_store(
    qapp: QApplication,
    teardown_threads: Any,
) -> None:
    """The write half of the contract the Diagnostics dialog reads.

    `test_ui_diagnostics_dialog` proves the RENDERER reads
    `deps.manager.latest_report()`; deleting the write-through here left that
    test green, which is one half of a two-half contract — the shape this
    project has now paid for several times. So this drives the real handler on
    a real window and asserts the store ends up holding the probe.

    Scope, stated: it asserts the stash, not what `_apply_dependency_report`
    then does with it. The report carries no missing items so no resolver
    dialog can open.
    """
    from types import SimpleNamespace as _NS

    from platterpus.deps import manager as dep_manager
    from platterpus.deps.manager import DependencyReport

    dep_manager.remember_report(None)
    assert dep_manager.latest_report() is None, "the store must start empty"

    window = teardown_threads()
    try:
        report = DependencyReport(
            ok=[_NS(dep_id="cyanrip")],
            ok_versions={"cyanrip": (0, 9, 4)},
            ok_probes={"cyanrip": _NS(location="/home/u/.local/bin/cyanrip")},
        )
        window._dep_check_manager = window._dependency_manager
        window._dep_check_show_summary = False
        window._on_dependency_check_done(report)

        stored = dep_manager.latest_report()
        assert stored is not None, (
            "a completed probe left the subsystem store empty, so the "
            "Diagnostics dialog will still say nothing was probed"
        )
        assert [s.dep_id for s in stored.ok] == ["cyanrip"]
    finally:
        window.close()
        dep_manager.remember_report(None)


def test_settings_ok_does_not_revert_an_offset_saved_while_it_was_open(
    teardown_threads: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window-level reproduction of the 2026-09-23 offset race.

    With Settings open on 667, the drive wizard saved a detected 6 through
    `_set_read_offset_override`; pressing OK then saved the 667 the form was
    still showing. Measured save sequence before the fix: ``[6, 667]``. The
    dialog-level test pins `user_edits_applied_to`; this one pins that the
    window actually USES it, because a correct method nobody calls is the
    `cancel()`-called-from-nowhere shape in `CLAUDE.md`.
    """
    from platterpus.ui import settings_dialog

    saved: list[int] = []
    window = teardown_threads(
        config=Config(read_offset=667, override_read_offset=True),
        save_cfg=lambda cfg: saved.append(cfg.read_offset),
    )
    _pin_pioneer(window, monkeypatch)

    def exec_while_the_wizard_saves(self: settings_dialog.SettingsDialog) -> int:
        window._set_read_offset_override(6)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(
        settings_dialog.SettingsDialog, "exec", exec_while_the_wizard_saves
    )
    window._on_open_settings()
    assert window._config.read_offset == 6, f"save sequence was {saved}"
    assert saved and saved[-1] == 6, f"save sequence was {saved}"


def test_set_up_drive_has_one_menu_home_and_settings_opens_none(
    teardown_threads: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Settings → Set up drive… opens the wizard (TASKS R348).

    Settings' own Set up drive… button (TASKS R180) went with R348: the wizard
    has one menu home, and Configure Platterpus… only says where it is.
    """
    from PySide6.QtWidgets import QMenu

    window = teardown_threads()
    opened: list[bool] = []
    monkeypatch.setattr(window, "_on_drive_setup", lambda: opened.append(True))
    homes = [
        (menu.title(), action)
        for menu in window.menuBar().findChildren(QMenu)
        for action in menu.actions()
        if action.text() == "Set up &drive…"
    ]
    assert [title for title, _a in homes] == ["Setti&ngs"], homes
    # Connected at build time to the bound method, so trigger the slot the
    # action names rather than the patched attribute.
    window._on_drive_setup()
    assert opened == [True]


def test_a_shown_window_survives_being_garbage_collected() -> None:
    """A normal quit tears the window down this way; it must not segfault.

    Adding a scroll area around the page (so the window fits a 533 px screen)
    first built it by moving an existing widget into the scroll area, and a window
    that had been SHOWN then crashed inside `QWidget::~QWidget` when Python's
    garbage collector destroyed it — exit 139, reproduced standalone and under
    gdb (2026-09-23). A segfault kills the whole test run, so this runs the exact
    sequence in its own interpreter and reads the exit code.
    """
    import os
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    script = """
import gc, sys
from PySide6.QtWidgets import QApplication
app = QApplication([])
from platterpus.config import Config
from test_ui_main_window import _make_window
gc.disable()
window = _make_window(app, config=Config(
    host_setup_prompted=True, drive_setup_prompted=True,
    appimage_integration_prompted=True))
window.show(); app.processEvents(); window.hide(); window.show()
app.processEvents(); window.close()
del window
gc.collect()
print("collected")
"""
    env = {
        **os.environ,
        "QT_QPA_PLATFORM": "offscreen",
        "PYTHONPATH": os.pathsep.join([str(root / "src"), str(root / "tests")]),
    }
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0 and "collected" in proc.stdout, (
        f"exit {proc.returncode} — a shown window crashed when collected:\n"
        f"{proc.stderr[-2000:]}"
    )


def test_the_settings_dialog_and_release_picker_are_freed_after_use(
    teardown_threads, monkeypatch, qapp
) -> None:
    """Both are parented to the window, so dropping the Python name freed nothing.

    By the end of the 2026-09-24 acceptance run four hidden release pickers and
    two hidden Settings dialogs were still alive, and every screenshot step
    rendered all of them. Answer read, then handed back to Qt.
    """
    from PySide6.QtCore import QCoreApplication, QEvent

    from platterpus.ui import settings_dialog

    window = teardown_threads()
    window._current_disc_id = "disc-A"
    monkeypatch.setattr(
        ReleasePickerDialog, "exec", lambda self: QDialog.DialogCode.Rejected
    )
    monkeypatch.setattr(
        settings_dialog.SettingsDialog,
        "exec",
        lambda self: int(QDialog.DialogCode.Rejected),
    )

    def alive(kind: type) -> int:
        return sum(isinstance(w, kind) for w in window.findChildren(QDialog))

    before = (alive(ReleasePickerDialog), alive(settings_dialog.SettingsDialog))
    window._on_mb_releases("disc-A", _releases(3))
    window._on_open_settings()
    # `deleteLater` lands when control reaches the event loop; this is that.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    after = (alive(ReleasePickerDialog), alive(settings_dialog.SettingsDialog))
    assert after == before, f"dialogs left alive after use: {before} -> {after}"


def test_a_rips_own_bundle_lands_in_the_acceptance_session_folder(
    teardown_threads, monkeypatch, tmp_path: Path, process_until
) -> None:
    """Everything a session makes lives in its one folder — this one did not.

    On the 2026-09-24 run each rip's own evidence bundle went to the app's data
    directory (`~/.local/share/platterpus/bundles/`), one day after the
    maintainer's *"keep this all contained to 1 folder"*. Inside a session it
    goes to the session's `ripbundles/`; outside one, from R270 (2026-12-05), to
    the one folder of files to send, never the app's hidden data folder.
    """
    from platterpus import evidence_bundle, paths
    from platterpus.test_session import plan_session
    from platterpus.ui.main_window_rip import _PendingBundle

    destinations: list[Path] = []

    def record(**kwargs: object) -> object:
        destinations.append(kwargs["dest_dir"])  # type: ignore[arg-type]
        return type("R", (), {"path": None, "error": "stub"})()

    monkeypatch.setattr(evidence_bundle, "build_bundle", record)
    window = teardown_threads()
    pending = _PendingBundle(
        stamp="20260924T011616Z",
        app_version="0.6.55",
        outcome="rip failed",
        album_dir=None,
        diagnostics="",
        generation=1,
        deadline=0.0,
        facts={},
    )
    window._launch_evidence_bundle(pending, {})
    assert process_until(lambda: len(destinations) == 1)
    assert destinations[0] == paths.SEND_DIR, (
        "outside a session: the folder of files to send"
    )

    layout = plan_session(output=tmp_path, stamp="20260924T011421Z")
    window._acceptance_layout = layout
    window._launch_evidence_bundle(pending, {})
    assert process_until(lambda: len(destinations) == 2)
    assert destinations[1] == layout.rip_bundles
    assert layout.root in destinations[1].parents
    assert layout.evidence not in destinations[1].parents, (
        "inside evidence/ it would be archived into the session bundle — the same "
        "facts twice, and a .tar.gz the allowlist then has to refuse"
    )


def test_check_again_is_told_once_when_the_dependency_check_lands(
    qapp: QApplication,
    teardown_threads: Any,
) -> None:
    """The window half of Help → About's Check again.

    The listener is called once and then forgotten, and a listener the dialog
    has withdrawn is never called: a check that lands after About closes must
    not reach a deleted widget.
    """
    from types import SimpleNamespace as _NS

    from platterpus.deps import manager as dep_manager
    from platterpus.deps.manager import DependencyReport

    window = teardown_threads()
    try:
        # A check that is "already running", so the hook waits on it.
        window._dep_check_thread = object()  # type: ignore[assignment]  # stand-in
        told: list[str] = []
        window._recheck_dependencies_for(lambda: told.append("kept"))
        forget = window._recheck_dependencies_for(lambda: told.append("withdrawn"))
        forget()
        report = DependencyReport(
            ok=[_NS(dep_id="cyanrip")],
            ok_versions={"cyanrip": (0, 9, 4)},
            ok_probes={"cyanrip": _NS(location="/x")},
        )
        window._dep_check_manager = window._dependency_manager
        window._dep_check_show_summary = False
        window._on_dependency_check_done(report)
        assert told == ["kept"]
        assert window._dep_check_listeners == []
    finally:
        window._dep_check_thread = None
        window.close()
        dep_manager.remember_report(None)


def test_open_dependencies_in_a_script_probes_off_the_gui_thread(
    teardown_threads, qapp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A script's `open dependencies` froze the window until 2026-09-28.

    It named `run_dependency_check`, the synchronous form kept for tests, so every
    probe (a cold container's start included) ran on the GUI thread. Driven here
    through the real runner and a real window with the probe HELD: the step must
    return at once, the event loop must keep turning while the probe waits, the
    step must not record before its check lands, and the status bar must say a
    check is running. Released, the step passes and the summary is shown once.
    """
    from platterpus.uiscript.report import Outcome
    from platterpus.uiscript.runner import ScriptRunner
    from platterpus.uiscript.script import parse

    window = teardown_threads(config=_quiet_config())
    release = threading.Event()
    calls: list[str] = []
    window._dependency_manager = DependencyManager(
        specs=[_dep_spec("slow", _blocking_probe(release, calls, "slow"))]
    )
    summaries: list[object] = []
    monkeypatch.setattr(
        window,
        "_show_dep_summary",
        lambda report, optional_missing=None: summaries.append(report),
    )
    runner = ScriptRunner(window)
    try:
        started = time.monotonic()
        runner._execute(parse("open dependencies")[0])
        assert time.monotonic() - started < 2.0, "the step held the GUI thread"
        _pump_until(qapp, lambda: bool(calls))
        # The probe is running and held. The GUI thread is free: events are
        # processed and the wait is serviced without anything landing.
        turned = 0
        for _ in range(20):
            qapp.processEvents()
            runner._service_deadline()
            turned += 1
        assert turned == 20
        assert runner._deadline is not None, "the step ended before its check landed"
        assert not runner._report.steps, runner._report.steps
        assert "Checking dependencies" in _status_bar_text(window)
        assert not summaries

        release.set()
        until = time.monotonic() + 15.0
        while runner._deadline is not None and time.monotonic() < until:
            qapp.processEvents()
            runner._service_deadline()
            time.sleep(0.01)
        assert runner._deadline is None, "the step never saw its check land"
        record = runner._report.steps[-1]
        assert record.outcome is Outcome.PASS, record
        assert "the dependency check finished" in record.detail, record.detail
        assert len(summaries) == 1, summaries
    finally:
        release.set()
        _pump_until(qapp, lambda: window._dep_check_thread is None)


# --- a close from outside asks first while work is in flight (round 30 S25) ------


def _spontaneous_close():
    from PySide6.QtGui import QCloseEvent

    class _FromOutside(QCloseEvent):
        def spontaneous(self) -> bool:  # Qt's own name
            return True

    return _FromOutside()


def _answer(monkeypatch, button_name: str) -> list[str]:
    from PySide6.QtWidgets import QMessageBox

    from platterpus.ui import message_boxes

    asked: list[str] = []

    def _question(_parent, title, text, *_a, **_k):
        asked.append(text)
        return getattr(QMessageBox.StandardButton, button_name)

    monkeypatch.setattr(message_boxes, "question", _question)
    return asked


def test_a_close_from_outside_mid_rip_asks_and_no_keeps_the_rip(
    teardown_threads, monkeypatch
) -> None:
    graceful = _patch_graceful_stop(monkeypatch)
    asked = _answer(monkeypatch, "No")
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
    )
    window._rip_thread = SimpleNamespace()
    event = _spontaneous_close()

    window.closeEvent(event)

    assert asked and "a rip" in asked[0], asked
    assert not event.isAccepted(), "a declined close must be ignored"
    assert graceful == [], "a declined close must not stop the rip"
    window._rip_thread = None  # let the fixture's teardown close it normally


def test_the_quit_question_says_who_asked_so_a_run_can_record_it(
    teardown_threads, monkeypatch
) -> None:
    """TASKS R398: a close from outside and File → Quit each mark the question
    with the request it answers (`message_boxes.IN_ANSWER_TO_PROPERTY`), which a
    scripted run's 90 s guard records as a request the run declined."""
    from PySide6.QtWidgets import QMessageBox

    from platterpus.ui import message_boxes

    marks: list[str] = []

    def _question(_parent, _title, _text, *_a, in_answer_to: str = "", **_k):
        marks.append(in_answer_to)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(message_boxes, "question", _question)
    _patch_graceful_stop(monkeypatch)
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
    )
    window._rip_thread = SimpleNamespace()
    window.closeEvent(_spontaneous_close())
    window._on_quit_requested()
    assert marks == ["a close of the window from outside the app", "File → Quit"]
    window._rip_thread = None  # let the fixture's teardown close it normally


def test_quit_mid_rip_asks_and_yes_closes(teardown_threads, monkeypatch) -> None:
    graceful = _patch_graceful_stop(monkeypatch)
    asked = _answer(monkeypatch, "Yes")
    window = teardown_threads()
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
    )
    window._rip_thread = SimpleNamespace()

    window._on_quit_requested()
    _join_exit_work()

    assert asked, "Quit did not ask"
    assert len(graceful) == 1, "a confirmed Quit must stop the rip"


def test_our_own_closes_and_idle_closes_never_ask(
    teardown_threads, monkeypatch
) -> None:
    """Programmatic closes (tests, update relaunch, unattended runs) never block
    on a question, and neither does a close with nothing in flight."""
    _patch_graceful_stop(monkeypatch)
    asked = _answer(monkeypatch, "No")
    window = teardown_threads()
    window._rip_thread = None
    assert window._confirm_close_mid_work() is True
    window._rip_worker = SimpleNamespace(
        cancel=lambda: None,
        abandon_log_wait=lambda: None,
        stop_signal_reach=lambda: None,
    )
    window._rip_thread = SimpleNamespace()
    window._unattended = True
    assert window._confirm_close_mid_work() is True
    assert asked == []
    window._unattended = False
    window._rip_thread = None


# --- TASKS P1 #1: the disc ripped against the disc the tags were looked up for ---
#
# The pure comparison, the report and the audit are tested in
# tests/test_disc_identity.py; these two drive the WINDOW, where the ID is
# snapshotted at Start and the answer is shown at the end.

#: The reference disc's ID as cyanrip printed it on the rig, and another disc's.
_DISC_A = "pNtImOkdBm9RMBIalzx0w9cfsYY-"
_DISC_B = "oMp2k.ixH0QqrdaZzsARoRS.p6c-"
#: The 2026-10-13 run's whole-disc rip log, filed in our tree (disc A).
#: Read from its byte-for-byte fixture: the folder moved to the evidence branch
#: (HR-2).
_FILED_WHOLE_DISC_LOG: str = "docs/handshake/artifactsround32/round32fullwholedisc.log"


def test_start_snapshots_the_scanned_disc_id(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ID is taken when Start is pressed, so a later scan cannot rewrite it."""
    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads()
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _override: True
    )
    started: list[RipParameters] = []
    monkeypatch.setattr(window, "_start_rip_worker", started.append)
    window._current_disc_id = _DISC_A
    window._on_rip_requested(
        RipParameters(
            drive="/dev/sr0",
            release_id="",
            output_dir=Path("/tmp/unused"),
            track_template="t",
            unknown=True,
        )
    )
    assert [p.lookup_disc_id for p in started] == [_DISC_A]


def test_a_finished_rip_of_the_wrong_disc_says_so_everywhere(
    teardown_threads, tmp_path: Path
) -> None:
    """The real log of disc A, finished by a rip whose tags were looked up for B."""
    from platterpus.workers.rip_worker import RipParameters

    window = teardown_threads(
        config=Config(
            host_setup_prompted=True,
            drive_setup_prompted=True,
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
            cover_art="",
            override_read_offset=True,
            read_offset=667,
        )
    )
    album_dir = tmp_path / "Artist" / "Album"
    album_dir.mkdir(parents=True)
    log_file = album_dir / "Album.log"
    log_file.write_text(
        evidence(_FILED_WHOLE_DISC_LOG).read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="mbid",
        output_dir=tmp_path,
        track_template="t",
        read_offset_override=667,
        lookup_disc_id=_DISC_B,
    )

    window._on_rip_finished(True, str(log_file))
    report_writer.writer().flush()

    banner = window._rip_progress._verdict_banner.text()
    assert banner.startswith("⚠") and "NOT the disc" in banner, banner
    report = json.loads((album_dir / "Album.platterpus.json").read_text())
    assert report["disc"]["lookup_disc_id"] == _DISC_B
    assert report["disc"]["identity_check"]["status"] == "mismatch"
    assert "disc_identity_mismatch" in {i["code"] for i in report["issues"]}


def test_a_new_scan_closes_a_release_picker_an_older_scan_left_open(
    teardown_threads: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Run A on 0.7.112 (app log lines 690-705): a picker opened by the scan the
    drive flicker started stayed open 338 s; the script's `rescan` started a new
    scan behind it, and `pick-release` answered the OLD picker. While it stayed
    open, the new scan's candidates for the same disc were declined (one picker
    per disc), so the new scan could never ask. A new scan now closes it.

    **The rescan is a real probe, and its answer opens a modal** (TASKS R107's
    note: this test once sat 300 s in `open_unknown_album_dialog`). The fake
    drive's empty `DiscInfo` has no disc ID, so the probe's result offers the
    unknown-album rip, a modal `exec()`. Where that result landed was a race:
    inside this test's `processEvents()` on a loaded machine, or in whatever
    later code pumped events. The offer is answered here, and the test waits for
    it, so it lands in this test every time and is asserted, never left behind."""
    from PySide6.QtCore import QCoreApplication

    from platterpus.ui import main_window_picker as mwr

    offered: list[str] = []

    class _Offer:
        """The unknown-album offer, answered "no" without a nested event loop."""

        # The real dialog's flag: no newer scan closed this one (TASKS R400).
        superseded = False

        def __init__(self, **kwargs: object) -> None:
            pass

        # `window_modality.run_window_modal` reads the parent before `exec()`;
        # the stand-in has none, so nothing about its modality is set (TASKS R348).
        def parentWidget(self) -> None:  # Qt API
            return None

        def exec(self) -> int:
            offered.append("asked")
            return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(mwr, "UnknownAlbumDialog", _Offer)
    window = teardown_threads()
    disc = "pNtImOkdBm9RMBIalzx0w9cfsYY-"
    window._current_disc_id = disc
    releases = [
        ReleaseSummary(
            mbid=f"aaaaaaaa-0000-0000-0000-00000000000{n}",
            title=f"Candidate {n}",
            artist_credit="The Police",
            date="2003",
            country="GB",
            track_count=14,
        )
        for n in (1, 2)
    ]
    pickers: list[ReleasePickerDialog] = []

    def _fake_exec(self: ReleasePickerDialog) -> int:
        pickers.append(self)
        if len(pickers) == 1:  # only the first is shown: it is the one closed
            self.show()
            window._start_disc_info("/dev/sr0")  # the rescan, behind the picker
            QCoreApplication.processEvents()
        return int(self.result())

    monkeypatch.setattr(ReleasePickerDialog, "exec", _fake_exec)
    first_scan = window._disc_retries.request
    # `platterpus.ui`: the picker's lines come from `ui.main_window_picker`.
    with caplog.at_level(logging.INFO, logger="platterpus.ui"):
        window._on_mb_releases(disc, releases)

    assert pickers[0].scan_request == first_scan
    assert pickers[0].superseded and not pickers[0].isVisible()
    assert "a newer disc scan superseded it" in caplog.text, caplog.text
    # The new scan's own candidates now open the new scan's own picker.
    window._current_disc_id = disc
    window._on_mb_releases(disc, releases)
    assert len(pickers) == 2 and pickers[1].scan_request == first_scan + 1

    # The rescan's own result, delivered here rather than in a later test: its
    # empty answer offers the unknown-album rip exactly once.
    deadline = time.monotonic() + 10.0
    while not offered and time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.01)
    assert offered == ["asked"], "the rescan's result never arrived in this test"


def test_a_new_scan_closes_an_unknown_album_offer_an_older_scan_left_open(
    teardown_threads: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """TASKS R400, found while fixing R396. A disc MusicBrainz does not know opens
    "Rip as unknown album"; a newer disc going in while it is open left it open,
    and a Yes to it then set unknown-album mode on the NEWER disc, with the wrong
    disc's decision. In the owner's Full acceptance run of 2026-12-19, disc
    PKt4…'s offer opened at 13:20:59Z and stayed open after the damaged disc went
    in, until the run's unanswered-dialog guard closed it at 13:22:29Z.

    Through the real window: the offer opens by the no-match path, a newer disc
    scan starts behind it (`_start_disc_info`, what an insertion or a Rescan
    calls), and the person then says Yes to whatever is still on screen. The
    offer must be gone by then, closed as superseded and not as their Cancel, and
    the newer scan's own result asks its own question.

    **The scripted run must not see it either**: neither its offer reader nor the
    dialog the unanswered-dialog guard times (`runner._active_dialog`) may return
    the closed offer, so no step answers it and the guard has nothing to grade."""
    from PySide6.QtCore import QCoreApplication

    from platterpus.ui.unknown_album import UnknownAlbumDialog
    from platterpus.uiscript import runner

    window = teardown_threads()
    offers: list[UnknownAlbumDialog] = []
    the_run_saw: list[object] = []

    def _fake_exec(self: UnknownAlbumDialog) -> int:
        offers.append(self)
        if len(offers) == 1:  # the older scan's offer, open as the newer disc goes in
            self.show()
            window._start_disc_info("/dev/sr0")
            QCoreApplication.processEvents()
            the_run_saw.extend(
                [runner._unknown_album_dialog(), runner._active_dialog()]
            )
            if self.isVisible():
                self.accept()  # the person says Yes to what is still on screen
        # The newer scan's own offer is never shown or answered: No.
        return int(self.result())

    monkeypatch.setattr(UnknownAlbumDialog, "exec", _fake_exec)
    first_scan = window._disc_retries.request
    with caplog.at_level(logging.INFO, logger="platterpus.ui"):
        window._handle_no_mb_match()
        # The newer scan's result (the fake drive's empty `DiscInfo`, no disc ID)
        # offers again; waited for here, so it lands in this test.
        deadline = time.monotonic() + 10.0
        while len(offers) < 2 and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.01)

    # The symptom first, so a revert fails on it rather than on the mechanism.
    assert not window._rip_controls.is_unknown_mode(), (
        "the older disc's offer put the newer disc into unknown-album mode"
    )
    older = offers[0]
    assert older.scan_request == first_scan
    assert older.superseded and not older.isVisible(), "the older offer stayed open"
    assert older not in the_run_saw, the_run_saw
    assert "closing the unknown-album offer for scan" in caplog.text, caplog.text
    assert "a newer disc scan superseded it" in caplog.text, caplog.text
    assert len(offers) == 2, "the newer scan's own result never asked"
    assert offers[1].scan_request == first_scan + 1
    assert not offers[1].superseded


def test_a_new_scan_leaves_an_answered_unknown_album_offer_alone(
    teardown_threads: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The floor under the test above: only an offer still waiting for an answer
    is closed (TASKS R400). One the person has answered is hidden, and their Yes
    stands: unknown-album mode is set, and nothing calls it superseded."""
    from platterpus.ui.unknown_album import UnknownAlbumDialog

    window = teardown_threads()
    offers: list[UnknownAlbumDialog] = []

    def _fake_exec(self: UnknownAlbumDialog) -> int:
        offers.append(self)
        self.show()
        self.accept()  # the person's Yes
        window._close_superseded_unknown_offer()  # what a newer scan calls
        return int(self.result())

    monkeypatch.setattr(UnknownAlbumDialog, "exec", _fake_exec)
    assert window.open_unknown_album_dialog() is True
    assert len(offers) == 1 and not offers[0].superseded
    assert window._rip_controls.is_unknown_mode()
    assert window._open_unknown_offer is None, "the closed offer is still held"


def test_recording_a_drive_fact_keeps_every_field_it_does_not_set(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`_record_drive_fact` runs on every drive sighting. It rebuilt the profile
    from scratch and dropped `read_rate`, so the speed a rip had just learned was
    gone by the next rescan and every run's estimate fell back to the rig's seed
    (TASKS R109; the rig's app log said "folded over 1 rip(s)" on every rip).
    Every field the writer does not set is checked, derived from the dataclass,
    so a field added later is held too."""
    import dataclasses

    from platterpus.drive_profiles import DriveProfile
    from platterpus.read_rate import ReadRate

    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    window._drive_profiles.upsert(
        dataclasses.replace(
            DriveProfile(
                fingerprint=_PIONEER_FP, vendor="PIONEER", model="BD-RW  BDR-209D"
            ),
            read_rate=ReadRate(1800.0, 600.0, 3),
        )
    )
    before = window._drive_profiles.get(_PIONEER_FP)
    window._record_drive_fact(_PIONEER)
    after = window._drive_profiles.get(_PIONEER_FP)
    assert before is not None and after is not None
    written = {
        "vendor",
        "model",
        "release",
        "serial",
        "wwn",
        "offset",
        "cache_defeat",
        "cache_defeat_source",
        "last_seen_device",
        "last_seen_at",
    }
    kept = [f.name for f in dataclasses.fields(DriveProfile) if f.name not in written]
    assert "read_rate" in kept and len(kept) >= 2, "nothing left to check"
    for name in kept:
        assert getattr(after, name) == getattr(before, name), name
    assert after.read_rate == ReadRate(1800.0, 600.0, 3)


def test_a_second_rip_folds_into_the_first_across_a_rescan(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The symptom, end to end: learn, see the drive again, learn again; the
    second rip is folded over two, not one."""
    from types import SimpleNamespace

    from platterpus.drive_profiles import DriveProfile

    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    window._drive_profiles.upsert(
        DriveProfile(fingerprint=_PIONEER_FP, vendor="PIONEER", model="BD-RW  BDR-209D")
    )
    track = SimpleNamespace(
        start_sector=0, end_sector=7499, extraction_elapsed_seconds=50.0
    )
    rip_log = SimpleNamespace(tracks=[track])
    window._rip_cancelled = False
    window._active_rip_params = SimpleNamespace(
        secure_rerip_matches=2, secure_rerip_dynamic=True
    )
    window._learn_read_rate(rip_log, success=True)
    window._record_drive_fact(_PIONEER)  # a rescan sees the drive again
    window._learn_read_rate(rip_log, success=True)
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.read_rate is not None
    assert profile.read_rate.rips == 2
    window._active_rip_params = None


def test_a_learned_reading_speed_survives_a_rescan_and_a_restart_on_disk(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The 2026-11-03 Full run's symptom, through the file: the run estimate said
    "at 1.0x" (the rig's seed) while the drive read at 2.6x to 4.5x, because each
    rescan rewrote the profile without `read_rate` and SAVED it. The in-memory
    tests above cannot see the save; this one learns, rescans the way the media
    poll does (`_refresh_drive_profile_display`, which saves), reloads the store
    from disk as the next launch does, and asks for the estimate's rate."""
    from types import SimpleNamespace

    from platterpus.drive_profile_store import DriveProfileStore
    from platterpus.drive_profiles import DriveProfile

    window = teardown_threads()
    _pin_pioneer(window, monkeypatch)
    window._drive_profiles.upsert(
        DriveProfile(fingerprint=_PIONEER_FP, vendor="PIONEER", model="BD-RW  BDR-209D")
    )
    track = SimpleNamespace(
        start_sector=0, end_sector=7499, extraction_elapsed_seconds=25.0
    )
    window._rip_cancelled = False
    window._active_rip_params = SimpleNamespace(
        secure_rerip_matches=2, secure_rerip_dynamic=True
    )
    try:
        window._learn_read_rate(SimpleNamespace(tracks=[track]), success=True)
    finally:
        window._active_rip_params = None
    learned = window._drive_profiles.get(_PIONEER_FP)
    assert learned is not None and learned.read_rate is not None
    assert learned.read_rate.multiple == 0.25, "the fixture taught no 4x rate"

    window._refresh_drive_profile_display()  # a rescan: records and saves
    window._drive_profiles = DriveProfileStore.load()  # the next launch
    window._refresh_drive_profile_display()  # the drive is seen again

    rate = window._read_rate_for_current_drive()
    assert rate is not None, "the learned speed did not survive"
    assert rate.rips == 1, f"the estimate fell back to the seed: {rate}"
    assert rate.multiple == 0.25, rate
    on_disk = DriveProfileStore.load().get(_PIONEER_FP)
    assert on_disk is not None and on_disk.read_rate == learned.read_rate


def test_the_app_never_opens_the_drive_while_a_device_wide_signal_is_out(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The precondition `docs/dependency-contracts.md` relies on for the rescue's
    device-wide SIGTERM (review B9, 2026-11-03): `fuser -s -k -TERM <device>`
    signals every process holding the drive's node, and this app opens it for the
    media-status ioctl. Were it holding the node at that instant, the rescue would
    SIGTERM Platterpus itself, and its handler closes the window. So while any
    force-stop thread runs, neither the media poll nor a retry's check opens it.
    Both directions: with no such thread, both do."""
    import threading

    window = teardown_threads()
    monkeypatch.setattr(window._drive_picker, "current_device", lambda: "/dev/sr0")
    opened: list[str] = []
    decided: list[Any] = []

    def probe(device: str) -> str:
        opened.append(device)
        return "disc"

    monkeypatch.setattr(window, "_disc_status_probe", probe)
    window._rip_thread = None
    window._disc_info_thread = None
    release = threading.Event()
    holder = threading.Thread(target=release.wait, daemon=True)
    holder.start()
    window._force_stop_thread = holder
    try:
        poll_the_tray(window)
        window._with_tray_state("/dev/sr0", 0, decided.append)
        settle_the_tray(window)
        assert opened == [], f"the drive was opened while being freed: {opened}"
        assert [c.drive_being_freed for c in decided] == [True]
    finally:
        release.set()
        holder.join(timeout=2)
    poll_the_tray(window)
    window._with_tray_state("/dev/sr0", 0, decided.append)
    settle_the_tray(window)
    assert [c.media_status for c in decided] == ["unavailable", "disc"]
    assert opened == ["/dev/sr0", "/dev/sr0"], opened
    window._force_stop_thread = None


def test_a_crashed_dependency_check_box_ends_with_the_next_step(
    teardown_threads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gap G32 (TASKS R304): "The dependency check stopped with an unexpected
    error" named the traceback's file and stopped. It now ends with what to do:
    Help → Copy diagnostics, then the project's issue page."""
    from platterpus.help_content import ISSUES_URL

    window = teardown_threads()
    warnings: list[tuple[str, str]] = []

    def fake_warning(parent: Any, title: str, text: str) -> Any:
        warnings.append((title, text))
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr("platterpus.ui.message_boxes.warning", fake_warning)
    window._apply_dependency_report(object(), None, True)
    assert len(warnings) == 1
    _title, text = warnings[0]
    assert "Copy diagnostics" in text
    assert ISSUES_URL in text


#: A stand-in for `.38`'s cyanrip inside a damaged read (TASKS R357): its first
#: SIGTERM is caught, as cyanrip's `signal()` handler catches it, and the handler
#: is reset to the default, as System V `signal()` resets it, so a SECOND SIGTERM
#: kills it on the spot. It acts on the first only when the read in hand returns,
#: six seconds later (longer than the rescue's 5 s countdown), and then writes
#: the footer and signature on its normal path.
_DAMAGED_READER = r"""
import signal, sys, time
log = open(sys.argv[1], "a")
got = []
def on_term(signum, frame):
    got.append(time.monotonic())
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
signal.signal(signal.SIGTERM, on_term)
log.write("reading\n"); log.flush()
while not got:
    time.sleep(0.02)
end = got[0] + 6.0
while time.monotonic() < end:
    time.sleep(0.02)
log.write("Rip completed:  no (interrupted by SIGTERM)\nLog FUN512: stand-in\n")
log.flush()
"""


def test_the_rescue_never_sends_a_reader_inside_a_read_its_second_signal(
    teardown_threads, monkeypatch, tmp_path
) -> None:
    """TASKS R357 (the fork's round 45 lap 11 S10, S12; HW-22): the cancel's own
    SIGTERM reaches the reader, which is inside a read longer than the rescue's
    5 s countdown. The rescue used to SIGTERM it again at +5 s, its SECOND signal,
    which `.38` dies of with no footer. It must now wait while the reader holds
    the drive, and the reader must end with its footer written.

    The stand-ins, and what they do that the real ones do not: "holds the drive"
    is the stand-in process being alive (the real ask is `fuser -s`), and the
    rescue's SIGTERM is `os.kill` to that process (the real one is `fuser -k
    -TERM` on the device). The reader's signal handling is `.38`'s: first caught,
    second fatal."""
    import os
    import signal
    import subprocess
    import sys
    import time as _time

    from platterpus import drive_control

    log_path = tmp_path / "reader.log"
    reader = subprocess.Popen([sys.executable, "-c", _DAMAGED_READER, str(log_path)])
    try:
        end = _time.monotonic() + 10
        while (
            "reading" not in (log_path.read_text() if log_path.exists() else "")
            and _time.monotonic() < end
        ):
            _time.sleep(0.02)
        sent: list[str] = []

        def rescue_term(device, reached, runner=None):  # the rescue's SIGTERM
            sent.append(device)
            if reader.poll() is None:
                os.kill(reader.pid, signal.SIGTERM)
                return "signalled"
            return "nothing held it"

        monkeypatch.setattr(drive_control, "term_unsignalled_holders", rescue_term)
        monkeypatch.setattr(
            drive_control,
            "device_is_held",
            lambda _device, _runner=None: reader.poll() is None,
        )
        os.kill(reader.pid, signal.SIGTERM)  # the cancel's own, which reaches it
        window = teardown_threads()
        window._force_stop_device = "/dev/sr0"
        window._auto_force_stop()  # the countdown has run out: +5 s in the field
        thread = window._force_stop_thread
        assert thread is not None
        thread.join(timeout=30)
        assert not thread.is_alive(), "the rescue did not finish"
        assert reader.wait(timeout=10) == 0, (
            "the reader was killed: the rescue sent it a second signal inside its read"
        )
        text = log_path.read_text()
        assert "Log FUN512: stand-in" in text, text
        assert sent == [], "no signal of the rescue's: the cancel's reached it"
    finally:
        if reader.poll() is None:
            reader.kill()
            reader.wait(timeout=5)
