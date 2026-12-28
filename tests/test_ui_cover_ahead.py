"""A rip's cover asked for while its disc is read (TASKS R512): the window's half.

The real window, its real rip worker and its real after-rip thread; the ripper, the
archive and ``metaflac`` are stand-ins. The archive answers on a thread, and the
ripper here ends when it is told to, so "while the disc is read" is something a test
can hold still and look at.
"""

from __future__ import annotations

import threading
import urllib.parse
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication
from test_cover_swap import JPEG, FakeMetaflac, write_track
from test_e2e_rip_pipeline import _ArtifactWritingBackend, _FakeHandle, _FakeMb
from test_rip_files import _cyanrip_log

from platterpus.adapters.cover_ahead import CoverAhead
from platterpus.config import Config
from platterpus.deps.manager import DependencyManager
from platterpus.flac_metadata import read_flac_metadata
from platterpus.ui.main_window import MainWindow
from platterpus.workers.rip_worker import RipParameters

_Pump = Callable[..., bool]
_TRACKS = ("01 - Track.flac", "02 - Track.flac")
_WAIT_S = 10.0  # only ever waited out by a test that fails


class _Rip(_FakeHandle):
    """A ripper that reads until it is told to end, or is cancelled."""

    def __init__(self) -> None:
        self.reading: threading.Event = threading.Event()
        self.may_end: threading.Event = threading.Event()
        self.exit_code: int = 0

    def log_lines(self) -> Iterator[str]:
        self.reading.set()
        yield "Ripping track 1 of 2"
        assert self.may_end.wait(_WAIT_S)

    def wait(self, timeout: Any = None) -> int:
        return self.exit_code

    pid: int = 0  # recorded by the worker, and nothing is sent to it from here

    @property
    def returncode(self) -> int | None:
        return self.exit_code if self.may_end.is_set() else None

    def terminate(self) -> int | None:
        self.exit_code = 1
        self.may_end.set()
        return None

    def cancel(self, term_timeout: float = 5.0) -> int:
        self.terminate()
        return 1


class _Ripper(_ArtifactWritingBackend):
    def __init__(self) -> None:
        self.handle: _Rip = _Rip()

    def rip(self, *, output_dir: Path, **kwargs: Any) -> _Rip:
        album = output_dir / "Artist" / "Album"
        album.mkdir(parents=True, exist_ok=True)
        for number in (1, 2):
            write_track(album, number)
        (album / "Album.log").write_text(
            _cyanrip_log(_TRACKS, folder="Artist/Album"), encoding="utf-8"
        )
        return self.handle


class _Archive:
    """Records each address, and whether the rip was still being read when asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.may_answer: threading.Event = threading.Event()
        self.may_answer.set()

    def __call__(self, url: str) -> bytes:
        self.asked.append(urllib.parse.urlsplit(url).path)
        assert self.may_answer.wait(_WAIT_S)
        return JPEG if url.endswith("/front") else b'{"images": []}'


class _Window:
    """A window with a rip to start, and what a test wants to know of it."""

    def __init__(self, window: MainWindow, pump: _Pump, folder: Path) -> None:
        self.window: MainWindow = window
        self.pump: _Pump = pump
        self.archive: _Archive = _Archive()
        self.ripper: _Ripper = _Ripper()
        self.album: Path = folder / "Artist" / "Album"
        self._folder: Path = folder
        window._backend = self.ripper
        window._metaflac = FakeMetaflac()
        window._cover_art_fetcher = self.archive
        window._current_release_id = "12345678"

    def start(self) -> None:
        self.window._on_rip_requested(
            RipParameters(
                drive="/dev/sr0",
                release_id="",
                output_dir=self._folder,
                track_template="t",
                unknown=True,
            )
        )
        assert self.pump(self.ripper.handle.reading.is_set)

    @property
    def ahead(self) -> CoverAhead:
        ahead = self.window._cover_ahead
        assert ahead is not None
        return ahead

    def end(self) -> None:
        """The ripper ends; everything after the rip has ended too."""
        self.ripper.handle.may_end.set()
        window = self.window
        assert self.pump(
            lambda: window._rip_worker is None and window._album_folder_settled(),
            timeout=15,
        )

    def pictures(self) -> list[int]:
        return [len(read_flac_metadata(self.album / t).pictures) for t in _TRACKS]


@pytest.fixture
def make(
    qapp: QApplication,
    process_until: _Pump,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Callable[..., _Window]]:
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _override: True
    )
    made: list[MainWindow] = []

    def build(**settings: object) -> _Window:
        chosen: dict[str, object] = dict(
            output_dir=str(tmp_path / "out"),
            host_setup_prompted=True,
            drive_setup_prompted=True,
            appimage_integration_prompted=True,
            override_read_offset=True,
            read_offset=667,
            ctdb_verify_after_rip=False,
            hdcd_check_after_rip=False,
        )
        chosen.update(settings)
        window = MainWindow(
            config=Config(**chosen),  # type: ignore[arg-type]  # each test names real fields
            backend=_Ripper(),
            mb_client=_FakeMb(),
            metaflac=FakeMetaflac(),
            dependency_manager=DependencyManager(specs=[]),
            save_config=lambda _cfg: None,
        )
        made.append(window)
        return _Window(window, process_until, tmp_path / "out")

    yield build
    for window in made:
        stop_window_threads(window)
        window.deleteLater()


_FRONT = "/release/12345678/front"
_LIST = "/release/12345678"


def test_the_cover_is_there_before_the_rip_ends_and_put_in_after_it(
    make: Callable[..., _Window],
) -> None:
    rip = make()
    rip.start()
    rip.ahead.thread.join(_WAIT_S)
    assert rip.archive.asked == [_FRONT, _LIST], "asked while the disc is read"
    assert rip.pictures() == [0, 0], "and nothing is written before the rip has ended"
    assert list(rip.album.glob("*cover*")) == []
    rip.end()
    assert rip.pictures() == [1, 1]
    assert rip.archive.asked == [_FRONT, _LIST], "and not asked again after it"
    assert rip.window._cover_ahead is None, "handed to the rip it was asked for"


def test_a_cover_still_on_its_way_when_the_rip_ends_is_waited_for(
    make: Callable[..., _Window],
) -> None:
    rip = make(save_additional_art=False)
    rip.archive.may_answer.clear()
    rip.start()
    assert rip.pump(lambda: rip.archive.asked == [_FRONT])
    threading.Timer(0.1, rip.archive.may_answer.set).start()
    rip.end()
    assert rip.pictures() == [1, 1] and rip.archive.asked == [_FRONT]


@pytest.mark.parametrize(
    ("settings", "release"),
    [({"cover_art": ""}, "12345678"), ({}, "")],
    ids=["cover art off", "no release"],
)
def test_nothing_is_asked_for_that_will_not_be_wanted(
    make: Callable[..., _Window], settings: dict[str, object], release: str
) -> None:
    rip = make(**settings)
    rip.window._current_release_id = release
    rip.start()
    assert rip.window._cover_ahead is None
    rip.end()
    assert rip.archive.asked == [] and rip.pictures() == [0, 0]


def test_a_cover_of_the_persons_own_is_used_and_nothing_asked_for(
    make: Callable[..., _Window], tmp_path: Path
) -> None:
    own = tmp_path / "own.jpg"
    own.write_bytes(JPEG + b"the person's own")
    rip = make()
    rip.window._manual_cover_path = str(own)
    rip.start()
    assert rip.window._cover_ahead is None
    rip.end()
    assert rip.archive.asked == [] and rip.pictures() == [1, 1]


def test_a_cover_chosen_while_the_disc_is_read_wins_over_the_one_that_came(
    make: Callable[..., _Window], tmp_path: Path
) -> None:
    own = tmp_path / "own.jpg"
    own.write_bytes(JPEG + b"the person's own")
    rip = make()
    rip.start()
    ahead = rip.ahead
    ahead.thread.join(_WAIT_S)
    rip.window._manual_cover_path = str(own)
    rip.end()
    assert rip.pictures() == [1, 1]
    assert own.read_bytes() in (rip.album / _TRACKS[0]).read_bytes()
    assert rip.window._cover_ahead is None and ahead._over


def test_cancel_asks_for_nothing_more(
    make: Callable[..., _Window], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The wait for a cancelled ripper to finish writing its log; this one has none
    # to finish, and the wait is not what is asked about here.
    monkeypatch.setattr(
        "platterpus.workers.rip_worker.cancelled_log_wait_s", lambda: 0.0
    )
    rip = make()
    rip.archive.may_answer.clear()
    rip.start()
    ahead = rip.ahead
    assert rip.pump(lambda: rip.archive.asked == [_FRONT])
    rip.window._on_rip_cancel()
    assert rip.window._cover_ahead is None
    rip.archive.may_answer.set()
    rip.end()
    ahead.thread.join(_WAIT_S)
    assert rip.archive.asked == [_FRONT] and rip.pictures() == [0, 0]


def test_a_rip_that_fails_lets_go_of_what_was_asked(
    make: Callable[..., _Window],
) -> None:
    rip = make()
    rip.start()
    ahead = rip.ahead
    ahead.thread.join(_WAIT_S)
    rip.ripper.handle.exit_code = 1
    rip.end()
    assert rip.window._cover_ahead is None and ahead._over and not ahead._asked


def test_the_next_rip_has_its_own_and_leaves_the_last_ones_alone(
    make: Callable[..., _Window],
) -> None:
    """Two rips in a row, the second begun before the first one's cover is in.

    The first rip's request is under way when it ends, so its after-rip work is
    waiting for it when the second rip starts and asks for its own.
    """
    rip = make(save_additional_art=False)
    rip.archive.may_answer.clear()
    rip.start()
    first = rip.ahead
    assert rip.pump(lambda: rip.archive.asked == [_FRONT])
    rip.ripper.handle.may_end.set()
    assert rip.pump(lambda: rip.window._rip_worker is None)
    after_first = rip.window._post_rip_thread
    assert after_first is not None and after_first.is_alive()
    rip.window._current_release_id = "87654321"
    rip.window._ask_for_cover_ahead()  # what Start does for the second rip
    assert rip.ahead is not first
    assert rip.pump(lambda: len(rip.archive.asked) == 2)
    rip.archive.may_answer.set()
    after_first.join(_WAIT_S)
    assert rip.pictures() == [1, 1], "the first rip got the cover asked for it"
    assert rip.archive.asked == [_FRONT, "/release/87654321/front"]
    assert not rip.ahead._over


def test_closing_the_window_waits_for_no_picture(make: Callable[..., _Window]) -> None:
    rip = make()
    rip.archive.may_answer.clear()
    rip.start()
    ahead = rip.ahead
    assert rip.pump(lambda: rip.archive.asked == [_FRONT])
    rip.window.closeEvent(QCloseEvent())  # this ends the ripper as well
    assert ahead.thread.is_alive() and ahead.thread.daemon, "closed, and not waited"
    rip.archive.may_answer.set()
    ahead.thread.join(_WAIT_S)
    assert rip.archive.asked == [_FRONT], "and nothing more was asked for"
