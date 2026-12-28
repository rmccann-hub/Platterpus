"""Rip on insert: a disc MusicBrainz knows goes in, and the rip starts by itself (R214).

Asserted on what happens, on the real window:

* the pure decision (`auto_start_refusal`): each rule refuses on its own, and
  only all of them together allow;
* the insertion arms it (the media watcher's ``INSERTED``), a release on screen
  starts a countdown with a visible PlainText line and a 44 px Cancel button, and
  at zero Start rip is PRESSED (the press is recorded; `press_start` itself is
  held to emitting the rip a click would);
* it never starts for an unknown disc, while a rip or a test run is going, with
  the setting off, for a disc that did not go in, after Cancel, after a newer disc
  read, or once the window closes, each checked again at the moment it would start.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import poll_the_tray, stop_window_threads
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from test_ui_main_window import _detail, _make_window, _poll_clock

from platterpus.config import Config
from platterpus.ui.accessibility import COMMIT_HEIGHT_PX
from platterpus.ui.main_window_rip_on_insert import (
    CANCEL_AUTOMATIC_RIP,
    REFUSED_CANNOT_START,
    REFUSED_NOT_INSERTED,
    REFUSED_OFF,
    REFUSED_RIP_RUNNING,
    REFUSED_TEST_RUNNING,
    REFUSED_UNKNOWN,
    RIP_ON_INSERT_DELAY_S,
    auto_start_refusal,
)
from platterpus.ui.rip_controls import RipControls

# --- the pure decision -------------------------------------------------------

_ALL_GO: dict[str, Any] = {
    "enabled": True,
    "inserted_disc_on_screen": True,
    "release_id": "some-mbid",
    "unknown_mode": False,
    "rip_running": False,
    "test_running": False,
    "can_start": True,
}


def test_everything_in_place_allows_the_rip() -> None:
    assert auto_start_refusal(**_ALL_GO) == ""


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"enabled": False}, REFUSED_OFF),
        ({"inserted_disc_on_screen": False}, REFUSED_NOT_INSERTED),
        ({"release_id": ""}, REFUSED_UNKNOWN),
        ({"release_id": "   "}, REFUSED_UNKNOWN),
        ({"unknown_mode": True}, REFUSED_UNKNOWN),
        ({"rip_running": True}, REFUSED_RIP_RUNNING),
        ({"test_running": True}, REFUSED_TEST_RUNNING),
        ({"can_start": False}, REFUSED_CANNOT_START),
    ],
)
def test_each_rule_refuses_on_its_own(change: dict[str, Any], reason: str) -> None:
    assert auto_start_refusal(**{**_ALL_GO, **change}) == reason


# --- press_start is the rip a click would start -------------------------------


def test_press_start_emits_the_rip_and_says_it_was_enabled(qapp: Any) -> None:
    controls = RipControls(Config())
    started: list[object] = []
    controls.rip_requested.connect(started.append)
    assert controls.press_start() is False and started == []  # no drive: refused
    controls.set_drive("/dev/sr0")
    controls.set_release_id("some-mbid")
    assert controls.press_start() is True
    assert len(started) == 1 and started[0].release_id == "some-mbid"  # type: ignore[attr-defined]
    controls.deleteLater()


# --- the window ----------------------------------------------------------------


@pytest.fixture()
def window(qapp: QApplication) -> Iterator[Any]:
    built = _make_window(qapp, config=dataclasses.replace(Config(), rip_on_insert=True))
    built._rip_thread = None
    built._disc_info_thread = None
    built._drive_picker.current_device = lambda: "/dev/sr0"
    yield built
    built.cancel_rip_on_insert("test teardown")
    built.hide()
    stop_window_threads(built)
    built.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _presses(window: Any, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Every press of Start rip; the rip itself is not started in a test."""
    pressed: list[bool] = []
    monkeypatch.setattr(
        window._rip_controls, "press_start", lambda: pressed.append(True) or True
    )
    return pressed


def _inserted_and_known(window: Any) -> None:
    """A disc went in (a new read, armed), was read, and MusicBrainz matched it."""
    window._begin_disc_request()
    window._arm_rip_on_insert("/dev/sr0")
    window._current_num_tracks = 2
    window._rip_controls.set_drive("/dev/sr0")
    window._on_mb_release_detail("", _detail())


def _run_out(window: Any) -> None:
    for _ in range(RIP_ON_INSERT_DELAY_S):
        window._rip_on_insert_tick()


def test_a_known_disc_that_went_in_counts_down_then_presses_start(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pressed = _presses(window, monkeypatch)
    _inserted_and_known(window)
    assert window._rip_on_insert_timer is not None
    assert window._rip_on_insert_timer.isActive()
    label = window._rip_on_insert_label
    assert isinstance(label, QLabel)
    assert label.textFormat() == Qt.TextFormat.PlainText
    assert label.text().startswith("ⓘ Rip on insert")
    assert (
        "Artist — Album" in label.text()
        and f"{RIP_ON_INSERT_DELAY_S} s" in label.text()
    )
    assert window._rip_on_insert_note.isVisibleTo(window.statusBar())
    for _ in range(RIP_ON_INSERT_DELAY_S - 1):
        window._rip_on_insert_tick()
    assert pressed == []  # not a moment early
    window._rip_on_insert_tick()
    assert pressed == [True]
    assert not window._rip_on_insert_timer.isActive()
    assert not window._rip_on_insert_note.isVisibleTo(window.statusBar())


def test_the_cancel_button_is_44px_and_stops_it(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pressed = _presses(window, monkeypatch)
    _inserted_and_known(window)
    buttons = [
        b
        for b in window._rip_on_insert_note.findChildren(QPushButton)
        if b.text() == CANCEL_AUTOMATIC_RIP
    ]
    assert len(buttons) == 1
    assert buttons[0].minimumHeight() >= COMMIT_HEIGHT_PX
    buttons[0].click()
    _run_out(window)
    assert pressed == []
    assert "cancelled" in window.statusBar().currentMessage()


_COUNTDOWN_SPOILS: list[Callable[[Any], object]] = [
    # MusicBrainz did not match: an unknown-album rip.
    lambda w: w._rip_controls.set_unknown_mode(True),
    # A rip is already running.
    lambda w: setattr(w, "_rip_thread", SimpleNamespace()),
    # A test run is going.
    lambda w: setattr(w, "_acceptance_layout", object()),
    # A newer disc read replaced the disc that went in.
    lambda w: w._begin_disc_request(),
    # The disc left the drive.
    lambda w: setattr(w, "_current_num_tracks", 0),
]


def test_the_countdown_spoil_table_is_complete() -> None:
    """Floor: each change that cancels a countdown stays in the table (`tests/test_dynamic_sweeps_declare_a_floor.py`)."""
    assert len(_COUNTDOWN_SPOILS) >= 5


@pytest.mark.parametrize("spoil", _COUNTDOWN_SPOILS)
def test_a_change_during_the_countdown_cancels_it(
    window: Any, monkeypatch: pytest.MonkeyPatch, spoil: Any
) -> None:
    pressed = _presses(window, monkeypatch)
    _inserted_and_known(window)
    spoil(window)
    _run_out(window)
    assert pressed == []
    assert window._rip_on_insert_counting is None
    window._acceptance_layout = None  # leave the fixture's teardown a plain window


def test_no_countdown_with_the_setting_off(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pressed = _presses(window, monkeypatch)
    window._config = dataclasses.replace(window._config, rip_on_insert=False)
    _inserted_and_known(window)
    _run_out(window)
    assert window._rip_on_insert_counting is None and pressed == []


def test_no_countdown_for_a_disc_that_did_not_go_in(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The disc that was in at start-up, a Rescan or a drive change: no arm."""
    pressed = _presses(window, monkeypatch)
    window._begin_disc_request()
    window._current_num_tracks = 2
    window._rip_controls.set_drive("/dev/sr0")
    window._on_mb_release_detail("", _detail())
    _run_out(window)
    assert window._rip_on_insert_counting is None and pressed == []


def test_one_countdown_per_insertion(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second release applied for the same disc starts no second rip."""
    pressed = _presses(window, monkeypatch)
    _inserted_and_known(window)
    _run_out(window)
    assert pressed == [True]
    window._on_mb_release_detail("", _detail())
    _run_out(window)
    assert pressed == [True]
    assert window._rip_on_insert_counting is None


def test_the_insertion_arms_it_and_nothing_else_does(window: Any) -> None:
    """The media watcher's empty -> disc arms the read the insertion started."""
    started: list[str] = []
    window._start_disc_info = lambda device: (  # type: ignore[assignment]
        started.append(device),
        window._begin_disc_request(),
    )
    _poll_clock(window)
    readings = iter(["empty", "disc"])
    window._disc_status_probe = lambda _dev: next(readings)  # type: ignore[assignment]
    poll_the_tray(window)
    assert window._rip_on_insert_armed is None  # an empty tray arms nothing
    poll_the_tray(window)
    assert started == ["/dev/sr0"]
    assert window._rip_on_insert_armed == ("/dev/sr0", window._disc_retries.request)


def test_closing_the_window_cancels_a_pending_rip(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pressed = _presses(window, monkeypatch)
    _inserted_and_known(window)
    window.close()
    assert window._rip_on_insert_counting is None
    assert not window._rip_on_insert_timer.isActive()
    _run_out(window)  # a tick that slipped through still refuses: nothing armed
    assert pressed == []


def test_the_count_stands_still_until_the_last_albums_repair_is_made(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R477: starting would cost that album its repair, and with rip on insert
    nobody may be there to answer the question that Start asks."""
    pressed = _presses(window, monkeypatch)
    _inserted_and_known(window)
    cost: list[object] = [(False, (5,))]
    monkeypatch.setattr(window, "_a_new_rip_would_cost", lambda: cost[0])
    _run_out(window)
    _run_out(window)
    assert pressed == [] and window._rip_on_insert_timer.isActive()
    assert "when the last disc's repair ends" in window._rip_on_insert_label.text()
    cost[0] = None
    _run_out(window)
    assert pressed == [True]
