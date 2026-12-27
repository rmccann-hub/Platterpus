"""*Get the cover*: the window's half of asking for a finished rip's cover again (R427).

A rip is finished the way the app finishes one (``_on_rip_finished``, with a ripper's
log on the disk), its archive does not answer, and what the person then sees and
presses is driven. The archive is a function here, and ``metaflac`` is
``test_cover_swap.FakeMetaflac``, which embeds in Python.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import stop_window_threads
from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from test_cover_again import finished_album, no_answer
from test_cover_swap import JPEG, FakeMetaflac, contents, write_track
from test_rip_files import _cyanrip_log
from test_ui_main_window import _make_window

from platterpus import cover_again, derived_extras, report_writer
from platterpus.adapters.transcode import TranscodeResult
from platterpus.config import Config
from platterpus.cover_again import Outcome
from platterpus.cover_swap import WORK_FOLDER
from platterpus.flac_metadata import read_flac_metadata
from platterpus.library_move import move_album_folder
from platterpus.rip_report import report_path_for
from platterpus.ui import main_window_cover_again, main_window_remake
from platterpus.ui.main_window import MainWindow
from platterpus.workers.rip_worker import RipParameters

_Pump = Callable[..., bool]

_TRACKS = ("01 - Track.flac", "02 - Track.flac")


@dataclass
class _Rip:
    """A finished rip in a window, and the archive it asks."""

    window: MainWindow
    pump: _Pump
    folder: Path
    #: What the archive does with a request; replaced by a test between tries.
    answer: Callable[[str], bytes]
    metaflac: FakeMetaflac = field(default_factory=FakeMetaflac)

    @property
    def generation(self) -> int:
        return self.window._rip_generation

    @property
    def row(self) -> object:
        return self.window._rip_progress.cover_again

    def said(self) -> str:
        return self.window._rip_progress.cover_again.text()

    def offered(self) -> bool:
        return self.window._rip_progress.cover_again.offers()

    def press(self) -> None:
        button = self.window._rip_progress.cover_again.findChild(QPushButton)
        assert isinstance(button, QPushButton)
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)

    def settle(self) -> None:
        """Until no after-rip work is left, its queued answers delivered."""
        window = self.window
        assert self.pump(
            lambda: (
                window._cover_again_running is None and window._album_folder_settled()
            ),
            timeout=15,
        )
        report_writer.writer().flush()

    def never_offered(self) -> bool:
        """Whether the offer's own steps have all been and gone without one.

        Waited for, not timed: the offer waits for the report's own delayed write,
        so a short sleep here would pass before the question was even asked.
        """
        self.settle()
        window = self.window
        timer = window._cover_again_timer
        assert self.pump(lambda: timer is None or not timer.isActive())
        look = window._cover_again_look_thread
        if look is not None:
            look.join(timeout=5)
        QApplication.processEvents()  # its answer, queued before it ended
        return not self.offered()

    def pictures(self) -> list[int]:
        """How many pictures each track holds; a track that is not there is a fault."""
        paths = [self.folder / name for name in _TRACKS]
        assert all(path.is_file() for path in paths)
        return [len(read_flac_metadata(path).pictures) for path in paths]

    def report(self) -> dict[str, object]:
        path = report_path_for(self.folder / "Album.log")
        data: object = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
        return data


def _down(url: str) -> bytes:
    raise ConnectionResetError("reset by peer")


def _up(url: str) -> bytes:
    return JPEG


@pytest.fixture
def finish_a_rip(
    qapp: QApplication,
    process_until: _Pump,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Callable[..., _Rip]]:
    """Finish a rip whose archive does ``answer``; the checks after it are off."""
    monkeypatch.setattr(main_window_cover_again, "_POLL_MS", 5)
    windows: list[MainWindow] = []

    def finish(answer: Callable[[str], bytes] = _down, **settings: object) -> _Rip:
        chosen: dict[str, object] = dict(
            host_setup_prompted=True,
            ctdb_verify_after_rip=False,
            verify_flac_after_rip=False,
            hdcd_check_after_rip=False,
            save_additional_art=False,
            output_dir=str(tmp_path / "out"),
        )
        chosen.update(settings)
        window = _make_window(qapp, config=Config(**chosen))  # type: ignore[arg-type]  # each test names real fields
        windows.append(window)
        folder = tmp_path / "out" / "Artist" / "Album"
        folder.mkdir(parents=True)
        for number in (1, 2):
            write_track(folder, number)
        log_file = folder / "Album.log"
        log_file.write_text(
            _cyanrip_log(_TRACKS, folder="Artist/Album"), encoding="utf-8"
        )
        rip = _Rip(window, process_until, folder, answer)
        window._metaflac = rip.metaflac
        window._cover_art_fetcher = lambda url: rip.answer(url)
        window._current_release_id = "12345678"
        window._active_rip_params = RipParameters(
            drive="/dev/sr0",
            release_id="12345678",
            output_dir=tmp_path / "out",
            track_template="%A/%d/%t - %n",
            unknown=False,
        )
        window._on_rip_finished(True, str(log_file))
        return rip

    yield finish
    for window in windows:
        stop_window_threads(window)
        window.deleteLater()


# --- the offer ----------------------------------------------------------------------


def test_a_rip_with_no_answer_from_the_archive_is_offered_its_cover(
    finish_a_rip: Callable[..., _Rip],
) -> None:
    rip = finish_a_rip()
    assert not rip.offered()  # not while its own work is still going on
    assert rip.pump(rip.offered)
    assert rip.said() == (
        "ⓘ This rip has no cover: the Cover Art Archive could not be reached."
    )
    assert rip.pictures() == [0, 0]


def _no_such_release(url: str) -> bytes:
    import urllib.error

    raise urllib.error.HTTPError(url, 404, "", None, None)  # type: ignore[arg-type]  # the fields nothing here reads


@pytest.mark.parametrize("answer", [_up, _no_such_release, lambda _url: b"<html>"])
def test_a_rip_the_archive_answered_is_offered_nothing(
    finish_a_rip: Callable[..., _Rip], answer: Callable[[str], bytes]
) -> None:
    rip = finish_a_rip(answer)
    assert rip.never_offered()
    assert rip.window._post_rip_record(rip.generation).cover_art is not None
    assert rip.window._cover_again_timer is None


def test_nothing_is_offered_until_the_rips_own_work_is_over(
    finish_a_rip: Callable[..., _Rip],
) -> None:
    """Here a CTDB repair, which rewrites the FLACs; a check or a move is the same."""
    rip = finish_a_rip()
    rip.window._ctdb_repair_busy = True
    rip.window._drop_pending_evidence_bundle()  # it waits too, and would hide this
    assert not rip.pump(rip.offered, timeout=1.5)  # longer than the report's wait
    rip.window._ctdb_repair_busy = False
    assert rip.pump(rip.offered)


def test_the_rips_file_to_send_is_packed_before_the_offer(
    finish_a_rip: Callable[..., _Rip],
) -> None:
    """Packing it writes the report once more, and that belongs before the button:
    after a second try that failed, "nothing was changed" has to be true of it too."""
    rip = finish_a_rip()
    window = rip.window
    window._evidence_bundle_timer.stop()  # its own 500 ms poll, held back
    rip.settle()
    assert window._pending_evidence_bundle is not None
    assert not rip.pump(rip.offered, timeout=0.3)  # many of the offer's 5 ms ticks
    window._evidence_bundle_timer.start()
    assert rip.pump(rip.offered) and window._pending_evidence_bundle is None


def test_a_move_whose_answer_is_still_queued_is_waited_for(
    finish_a_rip: Callable[..., _Rip], tmp_path: Path
) -> None:
    """The mover's thread is over and the window has not yet heard where the album is.

    Seen once here as a rip in a library that was never offered its cover: the folder
    looked at was the one the album had just left.
    """
    rip = finish_a_rip()
    window = rip.window
    assert rip.pump(lambda: window._cover_again_timer is not None)
    timer = window._cover_again_timer
    assert timer is not None
    timer.start(60_000)  # this test is the clock from here
    rip.settle()
    assert rip.pump(lambda: window._pending_evidence_bundle is None)
    assert window._cover_again_look_thread is None
    rip.folder = tmp_path / "library" / "Album"
    mover = window._launch_post_rip_daemon(
        compute=lambda _newest: move_album_folder(
            tmp_path / "out" / "Artist" / "Album", tmp_path / "library"
        ),
        signal=window.library_move_done,
        thread_attr="_library_move_thread",
    )
    mover.join(timeout=10)
    assert rip.pictures() == [0, 0]  # moved, and the window not told yet
    window._poll_cover_again()
    assert timer.isActive() and window._cover_again_look_thread is None
    QApplication.processEvents()  # the move's answer, among others
    window._poll_cover_again()
    assert rip.pump(rip.offered)


def test_nothing_is_offered_once_a_newer_rip_has_started(
    finish_a_rip: Callable[..., _Rip],
) -> None:
    rip = finish_a_rip()
    rip.window._rip_generation += 1
    rip.window._open_post_rip_record()
    assert rip.never_offered()


def test_nothing_is_offered_when_the_album_got_a_cover_meanwhile(
    finish_a_rip: Callable[..., _Rip],
) -> None:
    """Looked up on the disk, because Picard may have added one."""
    rip = finish_a_rip()
    write_track(rip.folder, 1, picture=b"added by hand")
    assert rip.never_offered() and rip.window._cover_again_look_thread is not None


# --- the button ---------------------------------------------------------------------


def test_the_button_adds_the_cover_and_makes_the_rest_again(
    finish_a_rip: Callable[..., _Rip],
) -> None:
    """The whole way: the tracks, the checksums and the report, off this thread."""
    from platterpus.checksums import compute_digests

    rip = finish_a_rip()
    assert rip.pump(rip.offered)
    rip.settle()
    before = rip.report()
    asked_on: list[threading.Thread] = []

    def answer(url: str) -> bytes:
        asked_on.append(threading.current_thread())
        return JPEG

    rip.answer = answer
    rip.press()
    assert rip.said() == "ⓘ Getting the cover…" and not rip.offered()
    rip.settle()
    assert rip.said() == "✓ Cover added to 2 tracks." and not rip.offered()
    assert rip.pictures() == [1, 1]
    assert asked_on and threading.main_thread() not in asked_on

    assert rip.pump(
        lambda: rip.window._post_rip_record(rip.generation).checksums is not None
    )
    rip.settle()  # the debounced report write with them
    after = rip.report()
    assert before["cover_art"]["reason"] == "network"  # type: ignore[index]  # the report's JSON
    assert after["cover_art"]["reason"] == "ok"  # type: ignore[index]  # the report's JSON
    assert after["cover_art"]["embedded_count"] == 2  # type: ignore[index]  # the report's JSON
    # The sums on the record are of the files there now; the audio's are unchanged.
    assert after["checksums"] == compute_digests(rip.folder) != before["checksums"]
    assert after["audio_md5"] == before["audio_md5"]


def test_a_second_try_that_fails_changes_no_file_and_can_be_pressed_again(
    finish_a_rip: Callable[..., _Rip], monkeypatch: pytest.MonkeyPatch
) -> None:
    rip = finish_a_rip(cover_art="complete")
    assert rip.pump(rip.offered)
    rip.settle()
    before = contents(rip.folder)
    record = rip.window._post_rip_record(rip.generation).cover_art
    rip.press()
    rip.settle()
    assert rip.said() == (
        "⚠ Still no cover: the Cover Art Archive could not be reached "
        "(ConnectionResetError: reset by peer). Nothing was changed."
    )
    assert contents(rip.folder) == before  # the report too
    assert rip.window._post_rip_record(rip.generation).cover_art is record
    assert rip.offered()

    rip.answer = _up
    rip.press()
    rip.settle()
    assert rip.said() == "✓ Cover added to 2 tracks and saved as cover.jpg."


def test_the_album_is_found_where_the_library_move_put_it(
    finish_a_rip: Callable[..., _Rip], tmp_path: Path
) -> None:
    """A real move, by the app, between the rip and the button."""
    from platterpus.checksums import compute_digests

    rip = finish_a_rip(_down, library_dir=str(tmp_path / "library"))
    assert rip.pump(rip.offered)
    old, rip.folder = rip.folder, tmp_path / "library" / "Album"
    assert not old.exists() and rip.pictures() == [0, 0]
    rip.answer = _up
    rip.press()
    rip.settle()
    assert rip.said() == "✓ Cover added to 2 tracks." and rip.pictures() == [1, 1]
    assert not old.exists()
    # What is made again is made where the album is now, too.
    assert rip.report()["checksums"] == compute_digests(rip.folder) != {}


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ("newer rip", cover_again.NO_RECORD),
        ("answered", cover_again.NOT_NETWORK),
        ("no record", cover_again.NO_RECORD),
    ],
)
def test_it_is_checked_again_when_the_button_is_pressed(
    finish_a_rip: Callable[..., _Rip], change: str, why: str
) -> None:
    rip = finish_a_rip()
    assert rip.pump(rip.offered)
    rip.settle()
    before = contents(rip.folder)
    window = rip.window
    asked: list[str] = []
    rip.answer = lambda url: asked.append(url) or JPEG  # type: ignore[func-returns-value]  # append, then the picture
    if change == "newer rip":
        window._rip_generation += 1
        window._open_post_rip_record().cover_art = None
        record = window._post_rip_record(window._rip_generation)
        record.cover_art = no_answer()
    elif change == "answered":
        window._post_rip_record(rip.generation).cover_art.reason = "ok"
    else:
        window._post_rip_record(rip.generation).cover_art = None
    rip.press()
    assert window._cover_again_running is None and asked == []
    assert why in rip.said()  # a rip under way has no finished rip to ask for
    assert cover_again.NOTHING_CHANGED in rip.said() and not rip.offered()
    assert contents(rip.folder) == before


def test_pressed_while_a_check_still_reads_the_files_it_waits(
    finish_a_rip: Callable[..., _Rip],
) -> None:
    rip = finish_a_rip()
    assert rip.pump(rip.offered)
    rip.window._ctdb_repair_busy = True
    rip.press()
    assert cover_again.STILL_WORKING in rip.said() and rip.offered()
    assert rip.window._cover_again_running is None
    rip.window._ctdb_repair_busy = False


def test_a_rip_started_during_the_fetch_leaves_the_album_as_it_was(
    finish_a_rip: Callable[..., _Rip],
) -> None:
    """Checked where it lands: the new rip's window says nothing of the old one's."""
    rip = finish_a_rip()
    assert rip.pump(rip.offered)
    rip.settle()
    before = contents(rip.folder)
    asked, let_go = threading.Event(), threading.Event()

    def slow(url: str) -> bytes:
        asked.set()
        assert let_go.wait(10)
        return JPEG

    rip.answer = slow
    rip.press()
    assert rip.pump(asked.is_set)
    rip.window._rip_generation += 1
    rip.window._open_post_rip_record()
    rip.window._rip_progress.clear()
    let_go.set()
    rip.settle()
    assert contents(rip.folder) == before
    assert rip.said() == "" and rip.row.isHidden()  # type: ignore[attr-defined]  # the CoverAgainRow


def test_a_cover_landing_after_a_newer_rip_started_is_on_its_own_record(
    finish_a_rip: Callable[..., _Rip], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rename won by a moment: the files have it, so their own record says so."""
    rip = finish_a_rip()
    rip.settle()
    window, old = rip.window, rip.generation
    window._rip_progress.clear()  # as Start does
    window._post_rip_record(old).checksums = {"01 - Track.flac": "of the old file"}
    window._rip_generation += 1
    newer = window._open_post_rip_record()
    remade: list[int] = []
    monkeypatch.setattr(
        window, "_rerun_after_masters_changed", lambda *a: remade.append(1)
    )
    cover = no_answer()
    cover.found, cover.reason, cover.embedded_count = True, "ok", 2
    window._land_cover_again(
        old, Outcome("✓ …", "ok", cover, tracks_changed=True), closing=False
    )
    assert window._post_rip_record(old).cover_art is cover
    assert window._post_rip_record(old).checksums is None
    assert newer.cover_art is None and remade == [] and rip.said() == ""


# --- what is made again -------------------------------------------------------------


def test_the_copies_are_made_again_from_the_flac_with_its_cover(
    finish_a_rip: Callable[..., _Rip], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The format copy, the *Also make* copies, and the FLAC check, each once more."""
    rip = finish_a_rip()
    assert rip.pump(rip.offered)
    rip.settle()
    window, generation = rip.window, rip.generation
    import dataclasses

    plan = derived_extras.ExtrasPlan(deemphasised_copy=False, formats=("opus",))
    window._finished_rips = {
        generation: dataclasses.replace(
            window._finished_rips[generation],
            transcode_fmt="mp3",
            extras_plan=plan,
            flac_verify=True,
        )
    }
    made: list[str] = []

    def transcode(paths: list[Path], *, fmt: str, **_quality: object) -> object:
        # From the FLACs that HAVE the cover, or the copies would lack it.
        made.append(
            f"{fmt} from {[len(read_flac_metadata(p).pictures) for p in paths]}"
        )
        return TranscodeResult(transcoded=len(paths))

    def extras(plan: object, paths: list[Path], *_rest: object) -> object:
        made.append(
            f"extras from {[len(read_flac_metadata(p).pictures) for p in paths]}"
        )
        return derived_extras.ExtrasResult()

    monkeypatch.setattr(main_window_remake, "transcode_files", transcode)
    monkeypatch.setattr(derived_extras, "run_extras_guarded", extras)
    monkeypatch.setattr(
        window, "_start_derived_verify", lambda *a, **k: made.append("copies checked")
    )
    monkeypatch.setattr(
        window, "_start_flac_verify", lambda *a, **k: made.append("FLAC checked")
    )
    rip.answer = _up
    rip.press()
    rip.settle()
    assert sorted(made) == [
        "FLAC checked",
        "copies checked",
        "extras from [1, 1]",
        "mp3 from [1, 1]",
    ]
    log = window._rip_progress._log_view.toPlainText()
    assert "ⓘ Making the MP3 copies again from the FLAC with its cover…" in log


# --- closing ------------------------------------------------------------------------


def test_closing_ends_it_and_never_waits_for_the_request(
    finish_a_rip: Callable[..., _Rip], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A request that hangs takes half a minute to give up; it has touched nothing."""
    rip = finish_a_rip()
    assert rip.pump(rip.offered)
    rip.settle()
    before = contents(rip.folder)
    asked, let_go = threading.Event(), threading.Event()

    def slow(url: str) -> bytes:
        asked.set()
        assert let_go.wait(20)
        return JPEG

    rip.answer = slow
    rip.press()
    assert rip.pump(asked.is_set)
    thread = rip.window._post_rip_thread
    assert thread is not None
    waited: list[object] = []
    join = thread.join
    monkeypatch.setattr(thread, "join", lambda *a: waited.append(a))
    rip.window.closeEvent(QCloseEvent())
    assert waited == []
    let_go.set()
    join(timeout=10)
    assert not thread.is_alive() and rip.metaflac.written == []
    assert {
        k: v for k, v in contents(rip.folder).items() if k != "Album.platterpus.json"
    } == {k: v for k, v in before.items() if k != "Album.platterpus.json"}


def test_closing_waits_for_a_job_that_is_writing(
    finish_a_rip: Callable[..., _Rip],
) -> None:
    """Closed while the first copy is made: no track changed, and nothing left over."""
    rip = finish_a_rip()
    assert rip.pump(rip.offered)
    rip.settle()
    before = {k: v for k, v in contents(rip.folder).items() if k in _TRACKS}
    rip.metaflac._spoil = lambda _copy: time.sleep(0.4)  # a slow disk
    rip.answer = _up
    rip.press()
    assert rip.pump(lambda: rip.metaflac.written != [])
    thread = rip.window._post_rip_thread
    rip.window.closeEvent(QCloseEvent())
    assert thread is not None and not thread.is_alive()
    after = contents(rip.folder)
    assert {k: v for k, v in after.items() if k in _TRACKS} == before
    assert WORK_FOLDER not in after


def test_closing_records_what_was_done(
    finish_a_rip: Callable[..., _Rip],
) -> None:
    """The renames are done, the back cover is on its way, and the window closes."""
    rip = finish_a_rip(save_additional_art=True)
    assert rip.pump(rip.offered)
    rip.settle()
    listing, let_go = threading.Event(), threading.Event()

    def answer(url: str) -> bytes:
        if url.endswith("/front"):
            return JPEG
        listing.set()
        assert let_go.wait(20)
        raise ConnectionResetError("reset by peer")

    rip.answer = answer
    rip.press()
    assert rip.pump(listing.is_set)
    rip.window.closeEvent(QCloseEvent())
    let_go.set()
    report_writer.writer().flush()
    assert rip.pictures() == [1, 1]
    report = rip.report()
    assert report["cover_art"]["reason"] == "ok"  # type: ignore[index]  # the report's JSON
    assert not report.get("checksums")  # those were of the files without it


def test_close_event_stops_the_job_it_started(
    finish_a_rip: Callable[..., _Rip], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`cancel()` reaches the job, whose own tests prove it kills its command."""
    rip = finish_a_rip()
    rip.settle()
    cancelled: list[bool] = []
    job = SimpleNamespace(
        cancel=lambda: cancelled.append(True),
        writing=threading.Event(),
        outcome=None,
    )
    rip.window._cover_again_running = (rip.generation, job)  # type: ignore[assignment]  # what the close uses of a job
    rip.window.closeEvent(QCloseEvent())
    assert cancelled == [True] and rip.window._cover_again_running is None


# --- the row ------------------------------------------------------------------------


def test_the_row_can_be_read_and_reached_without_a_mouse_or_colour(
    finish_a_rip: Callable[..., _Rip],
) -> None:
    rip = finish_a_rip()
    assert rip.pump(rip.offered)
    row = rip.window._rip_progress.cover_again
    label, button = row.findChild(QLabel), row.findChild(QPushButton)
    assert isinstance(label, QLabel) and isinstance(button, QPushButton)
    assert label.textFormat() == Qt.TextFormat.PlainText and label.wordWrap()
    assert label.accessibleName() and button.accessibleName()
    assert button.text() == "&Get the cover"
    assert button.focusPolicy() & Qt.FocusPolicy.TabFocus
    rip.window._rip_progress.clear()
    assert row.isHidden() and not rip.offered()


def test_every_sentence_leads_with_its_mark(tmp_path: Path) -> None:
    """Status is never colour alone."""
    cover = no_answer()
    failed = finished_album(tmp_path).first
    sentences = [
        cover_again.OFFER,
        cover_again.WORKING,
        cover_again.not_added("a reason").text,
        cover_again.no_picture(failed).text,
        cover_again.added(cover, "", True).text,
        cover_again.added(cover, "but this", True).text,
    ]
    assert all(sentence[0] in "✓⚠ⓘ" for sentence in sentences)
