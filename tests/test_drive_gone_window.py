"""The window and a drive that goes away (TASKS R418).

Driven through the real poll, the real look on its thread, the real queued
signal and the real drive listing. The kernel is a directory tree shaped like
`/dev` and `/sys/block`, which the product's own code reads; unplugging the drive
is removing its entries. Only the ripper, MusicBrainz and the tray's status word
are faked.
"""

from __future__ import annotations

import logging
import shutil
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import poll_the_tray, stop_window_threads
from PySide6.QtWidgets import QApplication
from test_ui_main_window import _detail, _FakeBackend, _FakeMb, _make_window

from platterpus import drive_presence, drive_profiles
from platterpus.adapters.cyanrip_backend import CyanripImpl
from platterpus.drive_media import DISC, UNAVAILABLE
from platterpus.drive_watch import DriveWatch
from platterpus.parsers.cd_info import DiscInfo
from platterpus.parsers.drive_list import DriveDescriptor
from platterpus.ui.main_window import MainWindow

_PIONEER = ("PIONEER", "BD-RW   BDR-209D", "1.51")
_LG = ("HL-DT-ST", "BD-RE BU40N", "1.00")


class _Computer:
    """A `/dev` and a `/sys/block` whose drives can be plugged and unplugged."""

    def __init__(self, root: Path) -> None:
        self.dev, self.block = root / "dev", root / "block"
        self.dev.mkdir()
        self.block.mkdir()
        self.now = 0.0

    def plug(self, node: str, drive: tuple[str, str, str], serial: str = "") -> str:
        facts = self.block / node / "device"
        facts.mkdir(parents=True)
        for name, value in zip(("vendor", "model", "rev"), drive, strict=True):
            (facts / name).write_text(value + "\n")
        (facts / "state").write_text("running\n")
        if serial:
            (facts / "serial").write_text(serial + "\n")
        (self.dev / node).touch()
        return self.path(node)

    def unplug(self, node: str) -> None:
        shutil.rmtree(self.block / node)
        (self.dev / node).unlink()

    def path(self, node: str) -> str:
        return str(self.dev / node)


class _Backend(_FakeBackend):
    """The real drive listing over the invented computer; the ripper is faked."""

    def __init__(self, computer: _Computer) -> None:
        super().__init__()
        self._real = CyanripImpl(dev_root=computer.dev, sys_block=computer.block)
        self.listed_on: list[threading.Thread] = []
        self.disc_info_return = DiscInfo(musicbrainz_disc_id="the-disc", num_tracks=2)

    def list_drives(self) -> list[DriveDescriptor]:
        self.listed_on.append(threading.current_thread())
        return self._real.list_drives()


class _Rig:
    """The window, its computer, and the poll driven one tick at a time."""

    def __init__(
        self,
        window: MainWindow,
        computer: _Computer,
        backend: _Backend,
        until: Callable[..., bool],
    ) -> None:
        self.window, self.computer, self.backend = window, computer, backend
        self._until = until
        self.opened: list[str] = []
        window._disc_status_probe = self._tray

    def _tray(self, device: str) -> str:
        """As `probe_disc_status` answers: a drive that is not there cannot say."""
        self.opened.append(device)
        return DISC if Path(device).exists() else UNAVAILABLE

    def tick(self, seconds: float = 2.5) -> None:
        """One media poll, and whatever it started, to the end."""
        self.computer.now += seconds
        poll_the_tray(self.window)
        self.settle()

    def settle(self) -> None:
        look = self.window._drive_look_thread
        if look is not None and look.ident is not None:  # it was started
            look.join(5.0)
        QApplication.processEvents()  # the look's queued signal
        assert self._until(lambda: self.window._disc_info_thread is None, timeout=8.0)

    def row(self) -> str:
        return self.window._disc_info_panel._drive_value.text()

    def entry(self) -> str:
        return self.window._drive_picker._combo.currentText()


@pytest.fixture
def rig(
    qapp: QApplication,
    process_until: Callable[..., bool],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Callable[..., _Rig]]:
    windows: list[MainWindow] = []

    def build(plugged: Callable[[_Computer], object] | None = None) -> _Rig:
        computer = _Computer(tmp_path)
        if plugged is None:
            computer.plug("sr0", _PIONEER)
        else:
            plugged(computer)
        # The product's readers, over the invented /sys/block.
        monkeypatch.setattr(
            drive_presence,
            "read_drive_identity",
            lambda device: drive_profiles.read_drive_identity(device, computer.block),
        )
        backend = _Backend(computer)
        mb = _FakeMb()
        window = _make_window(qapp, backend=backend, mb_client=mb)
        windows.append(window)
        # The poll is driven by hand, so a slow machine cannot add a tick.
        window._media_poll_timer.stop()
        monkeypatch.setattr(window, "open_unknown_album_dialog", lambda: False)
        window._drive_presence_probe = lambda device: drive_presence.read_presence(
            device, computer.block
        )
        window._drive_watch = DriveWatch(lambda: computer.now)
        window._drive_picker.populate(backend._real.list_drives())
        made = _Rig(window, computer, backend, process_until)
        made.settle()
        return made

    yield build
    for window in windows:
        stop_window_threads(window)
        window.deleteLater()


def _choose_a_release(window: MainWindow) -> None:
    """The disc on screen has a chosen release and a title the user edited."""
    window._mb_release_chosen_for = window._current_disc_id
    window._on_mb_release_detail(window._current_disc_id, _detail())
    assert window._track_table.edit_track_title(1, "Edited One") == ""


def test_the_floor_the_window_starts_on_the_drive(rig: Callable[..., _Rig]) -> None:
    here = rig()
    assert here.window._current_disc_id == "the-disc"
    assert "BDR-209D" in here.row() and "⚠" not in here.row()
    assert here.window._drive_watch.has_seen(here.computer.path("sr0"))


def test_a_drive_that_went_is_said_after_ten_seconds_and_not_before(
    rig: Callable[..., _Rig], caplog: pytest.LogCaptureFixture
) -> None:
    here = rig()
    _choose_a_release(here.window)
    before = here.row()
    here.computer.unplug("sr0")
    # The first look is the start of the absence; the fifth is 10 s after it.
    for tick in range(4):
        here.tick()
        assert here.row() == before, f"said after {tick * 2.5} s"
    with caplog.at_level(logging.WARNING):
        for _ in range(4):
            here.tick()
    assert here.row() == (
        f"⚠ PIONEER BD-RW BDR-209D ({here.computer.path('sr0')}) is not answering: "
        "Linux has lost contact with it. Check its power and its data cable. "
        "Platterpus keeps looking, and uses it again when it comes back."
    )
    assert here.entry().startswith("⚠ ") and here.entry().endswith(", not answering")
    said = [r for r in caplog.records if "has been gone for" in r.getMessage()]
    assert len(said) == 1, "said once, not every poll"
    # The disc on screen, its release and the edit are untouched.
    assert here.window._current_release_id == "some-mbid"
    assert here.window._track_table.tracks()[0].title == "Edited One"


def test_one_missed_poll_says_nothing(rig: Callable[..., _Rig]) -> None:
    here = rig()
    before, entry = here.row(), here.entry()
    here.computer.unplug("sr0")
    here.tick()
    here.computer.plug("sr0", _PIONEER)
    reads = len(here.backend.disc_info_calls)
    for _ in range(6):
        here.tick()
        assert (here.row(), here.entry()) == (before, entry)
    assert len(here.backend.disc_info_calls) == reads, "nothing asked for a re-read"


def test_a_busy_drive_has_not_gone(rig: Callable[..., _Rig]) -> None:
    """EBUSY, held by a rip or by another program: every open fails, for an hour,
    and Linux still lists the drive."""
    here = rig()
    before = here.row()
    here.window._disc_status_probe = lambda _device: UNAVAILABLE
    for _ in range(30):
        here.tick(seconds=120.0)
    assert here.row() == before
    assert not here.window._drive_watch.absent


def test_a_drive_linux_calls_offline_is_said(rig: Callable[..., _Rig]) -> None:
    """Its node is still there; the kernel has stopped talking to it."""
    here = rig()
    here.window._disc_status_probe = lambda _device: UNAVAILABLE
    state = here.computer.block / "sr0" / "device" / "state"
    state.write_text("offline\n")
    for _ in range(5):
        here.tick()
    assert "is not answering" in here.row()


def test_the_drive_is_never_opened_while_it_is_away(rig: Callable[..., _Rig]) -> None:
    here = rig()
    here.computer.unplug("sr0")
    here.tick()
    here.opened.clear()
    for _ in range(6):
        here.tick()
    assert here.opened == []


def test_the_look_runs_off_the_gui_thread(rig: Callable[..., _Rig]) -> None:
    here = rig()
    here.backend.listed_on.clear()
    here.computer.unplug("sr0")
    here.tick()
    assert here.backend.listed_on
    assert threading.main_thread() not in here.backend.listed_on


def test_the_same_drive_back_is_used_again_with_its_release_and_edits(
    rig: Callable[..., _Rig],
) -> None:
    here = rig()
    _choose_a_release(here.window)
    before, entry = here.row(), here.entry()
    here.computer.unplug("sr0")
    for _ in range(6):
        here.tick()
    assert "not answering" in here.row()
    here.computer.plug("sr0", _PIONEER)
    reads = len(here.backend.disc_info_calls)
    here.tick()
    assert (here.row(), here.entry()) == (before, entry)
    assert len(here.backend.disc_info_calls) == reads + 1, "its disc was not re-read"
    assert here.window._current_release_id == "some-mbid"
    assert here.window._track_table.tracks()[0].title == "Edited One"


def test_the_window_follows_the_drive_to_another_name(
    rig: Callable[..., _Rig],
) -> None:
    """The kernel hands a reconnected drive the next free name: sr0 becomes sr1."""
    here = rig()
    _choose_a_release(here.window)
    here.computer.unplug("sr0")
    for _ in range(6):
        here.tick()
    new = here.computer.plug("sr1", _PIONEER)
    here.tick()
    assert here.window._drive_picker.current_device() == new
    assert new in here.row() and "⚠" not in here.row() + here.entry()
    assert here.backend.disc_info_calls[-1] == new
    # The same disc: the chosen release and the edit came along.
    assert here.window._current_release_id == "some-mbid"
    assert here.window._track_table.tracks()[0].title == "Edited One"
    # And it is watched under its new name from here on.
    here.computer.unplug("sr1")
    for _ in range(6):
        here.tick()
    assert "not answering" in here.row() and new in here.row()


def test_another_disc_in_the_returned_drive_is_a_new_disc(
    rig: Callable[..., _Rig],
) -> None:
    here = rig()
    _choose_a_release(here.window)
    here.computer.unplug("sr0")
    for _ in range(6):
        here.tick()
    here.backend.disc_info_return = DiscInfo(
        musicbrainz_disc_id="another-disc", num_tracks=2
    )
    here.computer.plug("sr1", _PIONEER)
    here.tick()
    assert here.window._current_disc_id == "another-disc"
    assert here.window._current_release_id == ""


def test_a_drive_told_apart_by_its_serial_is_followed_by_its_serial(
    rig: Callable[..., _Rig],
) -> None:
    """A twin with another serial takes its place; the lost one is waited for."""
    here = rig(lambda pc: pc.plug("sr0", _PIONEER, serial="AAA"))
    here.computer.unplug("sr0")
    here.tick()
    here.computer.plug("sr1", _PIONEER, serial="BBB")
    for _ in range(6):
        here.tick()
    assert here.window._drive_picker.current_device() == here.computer.path("sr0")
    assert "not answering" in here.row()
    new = here.computer.plug("sr2", _PIONEER, serial="AAA")
    here.tick()
    assert here.window._drive_picker.current_device() == new


def test_a_twin_that_was_there_all_along_is_not_taken_for_it(
    rig: Callable[..., _Rig],
) -> None:
    def two(pc: _Computer) -> None:
        pc.plug("sr0", _PIONEER)
        pc.plug("sr1", _PIONEER)

    here = rig(two)
    here.computer.unplug("sr0")
    for _ in range(6):
        here.tick()
    assert here.window._drive_picker.current_device() == here.computer.path("sr0")
    assert "not answering" in here.row()


def test_another_model_under_the_old_name_is_a_drive_change(
    rig: Callable[..., _Rig],
) -> None:
    here = rig()
    _choose_a_release(here.window)
    here.computer.unplug("sr0")
    for _ in range(6):
        here.tick()
    here.computer.plug("sr0", _LG)
    here.backend.disc_info_return = DiscInfo(musicbrainz_disc_id="lg", num_tracks=2)
    here.tick()
    assert "BU40N" in here.row() and "BU40N" in here.entry()
    assert "⚠" not in here.row() + here.entry()
    assert here.window._current_release_id == ""


def test_a_rescan_while_it_is_away_keeps_the_warning_and_the_drive(
    rig: Callable[..., _Rig],
) -> None:
    here = rig(lambda pc: pc.plug("sr0", _PIONEER, serial="AAA"))
    here.computer.unplug("sr0")
    for _ in range(6):
        here.tick()
    here.window._drive_picker._on_rescan_clicked()
    here.settle()
    assert "not answering" in here.row()
    new = here.computer.plug("sr1", _PIONEER, serial="AAA")
    here.tick()
    assert here.window._drive_picker.current_device() == new


def test_a_refresh_that_empties_the_list_does_not_stop_the_waiting(
    rig: Callable[..., _Rig],
) -> None:
    here = rig()
    here.computer.unplug("sr0")
    here.tick()
    here.window._drive_picker.populate(here.backend._real.list_drives())
    assert here.window._drive_picker.current_device() is None
    here.tick()
    here.computer.plug("sr0", _PIONEER)
    here.tick()
    assert here.window._drive_picker.current_device() == here.computer.path("sr0")
    assert "BDR-209D" in here.row() and "⚠" not in here.row()


def test_choosing_another_drive_stops_the_waiting(rig: Callable[..., _Rig]) -> None:
    def two(pc: _Computer) -> None:
        pc.plug("sr0", _PIONEER)
        pc.plug("sr1", _LG)

    here = rig(two)
    here.computer.unplug("sr0")
    for _ in range(6):
        here.tick()
    picker = here.window._drive_picker
    picker._combo.setCurrentIndex(1)
    here.settle()
    assert "BU40N" in here.row() and "⚠" not in here.row()
    here.computer.plug("sr0", _PIONEER)
    for _ in range(3):
        here.tick()
    assert picker.current_device() == here.computer.path("sr1"), "it was taken back"


@pytest.mark.parametrize("busy", ["rip", "cyanrip step", "freeing"])
def test_nothing_follows_the_drive_while_something_of_ours_uses_it(
    rig: Callable[..., _Rig], busy: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The look was started while idle and lands after a rip or a command began:
    a disc read then would put a second reader on the drive."""
    # The look is held until the drive is in use. Left alone, a fast one can land
    # inside `poll_the_tray` itself, while the drive is still free, and this failed
    # so on a busy machine, 2026-12-27.
    may_look = threading.Event()
    take_look = drive_presence.take_look

    def held(*args: object, **kwargs: object) -> object:
        assert may_look.wait(10.0), "nobody let the look go"
        return take_look(*args, **kwargs)  # type: ignore[arg-type]  # passed on as given

    may_look.set()
    monkeypatch.setattr(drive_presence, "take_look", held)
    here = rig()
    here.computer.unplug("sr0")
    for _ in range(6):
        here.tick()
    here.computer.plug("sr0", _PIONEER)
    reads = len(here.backend.disc_info_calls)
    window = here.window
    may_look.clear()
    poll_the_tray(window)  # the look starts here
    stop = threading.Event()
    holder = threading.Thread(target=stop.wait, daemon=True)
    if busy == "rip":
        window._rip_thread = SimpleNamespace(isRunning=lambda: True)  # type: ignore[assignment]  # only its presence is read
    elif busy == "freeing":
        holder.start()
        window._force_stop_thread = holder
    else:
        window._script_console = SimpleNamespace(  # type: ignore[assignment]  # the one attribute read
            runner=SimpleNamespace(cyanrip_in_flight=True)
        )
    may_look.set()
    here.settle()
    assert len(here.backend.disc_info_calls) == reads
    assert "not answering" in here.row()
    # The next look, once the drive is free again, does the work.
    window._rip_thread = None
    window._script_console = None
    stop.set()
    if holder.ident is not None:
        holder.join(5.0)
    here.tick()
    assert len(here.backend.disc_info_calls) == reads + 1
    assert "not answering" not in here.row()
