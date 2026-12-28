# SPDX-License-Identifier: GPL-3.0-only
"""A track rebuilt from its wrong reads, inside a rip (TASKS R448).

``tests/test_rebuild_from_reads.py`` holds the arithmetic. This holds what a rip does
with it: the reads a chase makes are kept and asked after each one, the file that
replaces the album's is the disc's own audio with the album's tags, nothing is
replaced when any of the checks fails, and every record says what the file is.

No disc's audio: noise made here. A "FLAC" is its bare samples except in the one test
with the real tools.
"""

from __future__ import annotations

import dataclasses
import inspect
import json
import shutil
import subprocess
import zlib
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication
from test_ctdb_repair import _FakeRewriter
from test_ctdb_repair_auto import repair_window  # noqa: F401  # a fixture
from test_rebuild_from_reads import _audio, _spoil
from test_rip_worker import _FakeBackend, _FakeHandle, _params

from platterpus.accuraterip_crc import accuraterip_crcs
from platterpus.adapters.accuraterip_db import (
    AccurateRipDbClient,
    AccurateRipDiscId,
    DbarLookup,
    LookupState,
)
from platterpus.adapters.flac_rewrite import FlacRewriter
from platterpus.chase_words import chase_sentence
from platterpus.config import Config
from platterpus.eac_log_export import render_eac_style_log
from platterpus.eac_track_verdict import REBUILT_VERDICT
from platterpus.parsers.accuraterip_dbar import DbarResponse, DbarTrack
from platterpus.parsers.rip_log import AccurateRipResult, RipLog, TrackResult
from platterpus.read_choice import read_choices
from platterpus.rebuilt_record import rebuilt_record
from platterpus.rebuilt_track import (
    RebuiltFrom,
    RebuiltSecond,
    rebuilt_words,
    seconds_text,
)
from platterpus.track_proof import PROOF_VERIFIED_REREAD, track_proof
from platterpus.track_record import RECORD_REBUILT, track_record
from platterpus.verified_read_chase import (
    CHASE_KEPT_REBUILT,
    CHASE_KEPT_VERIFIED,
    CHASE_NONE_VERIFIED,
    CHASE_STOPPED,
    ChaseDecision,
    copy_chase_block,
)
from platterpus.workers.rebuild_tools import TrackRebuilder
from platterpus.workers.rip_worker import RipWorker
from platterpus.workers.track_rebuild import (
    TrackRebuild,
)
from platterpus.workers.verified_read_run import SingleRead, run_chase

_NAME = "Artist/Album/02 - B.flac"
_ID = "00000672-0000130b-14000603"
#: The disc's own audio of track 2 of 3; every read below differs from it.
_RIGHT = _audio(5.5)


def _crcs(pcm: bytes, place: int = 2, total: int = 3) -> tuple[str, str]:
    crcs = accuraterip_crcs(pcm, place, total)
    assert crcs is not None
    return crcs.v1_hex, crcs.v2_hex


def _read(pcm: bytes, *, matched: bool = False, number: int = 2) -> TrackResult:
    """The record cyanrip's log of a read gives: its CRCs, and AccurateRip's answer."""
    v1, v2 = _crcs(pcm)
    result = "accurately ripped, confidence 9" if matched else "not found"
    return TrackResult(
        number=number,
        filename=_NAME,
        copy_crc=f"{zlib.crc32(pcm):08X}",
        accuraterip_v1=AccurateRipResult(1, result, 9 if matched else None, v1),
        accuraterip_v2=AccurateRipResult(2, result, 9 if matched else None, v2),
        status="ripped successfully",
        extraction_speed=4.0,
        paranoia_counts={"READ": 7, "SKIP": 3},
    )


def _database(pcm: bytes = _RIGHT, place: int = 2) -> DbarLookup:
    """Two responses, as the real file has one for v1 and one for v2."""
    crcs = accuraterip_crcs(pcm, place, 3)
    assert crcs is not None
    responses = tuple(
        DbarResponse(
            3,
            1,
            2,
            3,
            tuple(
                DbarTrack(confidence, crc if n == place else 0xDEAD0000 + n, 0)
                for n in (1, 2, 3)
            ),
        )
        for confidence, crc in ((40, crcs.v1), (150, crcs.v2))
    )
    return DbarLookup(LookupState.FOUND, responses=responses, complete=True)


class _Client(AccurateRipDbClient):
    def __init__(self, *answers: DbarLookup) -> None:
        self.answers: list[DbarLookup] = list(answers)
        self.asked: list[int] = []

    def lookup(self, disc: AccurateRipDiscId, track_count: int) -> DbarLookup:
        assert disc.text == _ID
        self.asked.append(track_count)
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def _rebuilder(
    client: AccurateRipDbClient | None = None, writer: FlacRewriter | None = None
) -> TrackRebuilder:
    return TrackRebuilder(
        client or _Client(_database()),
        decoder=lambda path: path.read_bytes(),
        writer=writer or _FakeRewriter(),
    )


def _album_log(*numbers: int) -> RipLog:
    return RipLog(
        accuraterip_disc_id=_ID,
        tracks=[TrackResult(number=n) for n in numbers or (1, 2, 3)],
    )


class _Album:
    """The album's folder, one chase of its track 2, and what each step did."""

    def __init__(self, tmp_path: Path, held: bytes) -> None:
        self.root = tmp_path / "album"
        self.file = self.root / _NAME
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(held)
        self.held = _read(held)
        self.folders: list[Path] = []
        self.stop = False
        self.swap_works = True

    def swap_in(self, track: object, folder: Path) -> bool:
        if self.swap_works:
            shutil.copy(folder / str(getattr(track, "filename", "")), self.file)
        return self.swap_works

    def rebuild(
        self,
        rebuilder: TrackRebuilder | None = None,
        others: tuple[tuple[str, object, Path], ...] = (),
        log: object | None = None,
        disc_tracks: int | None = None,
    ) -> TrackRebuild:
        rebuild = TrackRebuild(
            rebuilder or _rebuilder(),
            2,
            album_log=log or _album_log(),
            kept=self.held,
            album_file=self.file,
            disc_tracks=disc_tracks,
        )
        rebuild.begin(others)
        return rebuild

    def chase(
        self,
        rebuild: TrackRebuild | None,
        *reads: tuple[bytes, TrackResult],
        exit_code: int = 0,
        on_read: Callable[[int], None] = lambda _n: None,
    ) -> Any:
        def read_once(_number: int, folder: Path) -> SingleRead:
            pcm, _record = reads[len(self.folders)]
            self.folders.append(folder)
            (folder / _NAME).parent.mkdir(parents=True)
            (folder / _NAME).write_bytes(pcm)
            on_read(len(self.folders))
            return SingleRead(exit_code == 0, str(len(self.folders)), exit_code)

        return run_chase(
            2,
            ChaseDecision(True, max(len(reads), 1), 2),
            kept=self.held,
            read_once=read_once,
            parse_log=lambda path: SimpleNamespace(tracks=[reads[int(path) - 1][1]]),
            swap_in=self.swap_in,
            cancelled=lambda: self.stop,
            rebuild=rebuild,
        )


def _wrong(*seconds: int, by: int = 1) -> tuple[bytes, TrackResult]:
    pcm = _spoil(_RIGHT, *seconds, by=by)
    return pcm, _read(pcm)


# --- the reads make the track ------------------------------------------------------


def test_the_reads_of_a_chase_make_the_track_none_of_them_was(tmp_path: Path) -> None:
    album = _Album(tmp_path, _spoil(_RIGHT, 1, 3))
    run = album.chase(
        album.rebuild(), _wrong(3, 4, by=2), _wrong(1, 4, by=3), _wrong(0)
    )
    assert album.file.read_bytes() == _RIGHT, "the album holds the disc's own audio"
    assert len(album.folders) == 2, "the drive read on after the track was made"
    assert not any(folder.exists() for folder in album.folders)
    block = run.block
    assert block["outcome"] == CHASE_KEPT_REBUILT and block["kept_attempt"] == 2
    assert block["stopped_reason"] is None
    # No attempt's own file was kept, and the record does not say one was.
    assert [a["kept"] for a in block["attempts"]] == [False, False]
    rebuild = block["rebuild"]
    assert rebuild["found"] is True and rebuild["reason"] == ""
    assert (rebuild["reads"], rebuild["mixes"]) == (3, 3 * 3 * 3)
    assert rebuild["seconds"] == [
        {"second": 1, "ways": 3, "reads": ["single read 1"]},
        {"second": 3, "ways": 3, "reads": ["single read 2"]},
        {"second": 4, "ways": 3, "reads": ["the album's read"]},
    ]
    assert (rebuild["accuraterip_v1"], rebuild["accuraterip_v2"]) == _crcs(_RIGHT)
    said = chase_sentence(2, block)
    assert "rebuilt from 3 reads that differ in 3 seconds" in said, said


def test_the_new_record_says_only_what_is_true_of_the_new_file(tmp_path: Path) -> None:
    album = _Album(tmp_path, _spoil(_RIGHT, 1))
    kept = album.chase(album.rebuild(), _wrong(2)).kept_track
    assert isinstance(kept, TrackResult)
    assert kept.copy_crc == f"{zlib.crc32(_RIGHT):08X}" and kept.test_crc == ""
    v1, v2 = kept.accuraterip_v1, kept.accuraterip_v2
    assert v1 is not None and v2 is not None
    assert ((v1.local_crc or ""), (v2.local_crc or "")) == _crcs(_RIGHT)
    assert (v1.confidence, v2.confidence) == (40, 150)
    assert kept.number == 2 and kept.filename == _NAME
    # What describes a read describes none of these: this is not one.
    assert kept.extraction_speed is None and kept.paranoia_counts == {}
    samples = memoryview(_RIGHT).cast("h")
    assert kept.peak_level == max(map(abs, samples)) / 32768
    assert kept.rebuilt is not None and kept.rebuilt.reads == 2


#: What a rebuilt track keeps of the album's record: what is said of the TRACK and the
#: disc (where it lies, what precedes it, its silence, its ISRC), of the files (their
#: name, their ReplayGain and cover, which are copied with the tags), and AccurateRip's
#: row about the disc. Every other field is said of a READ, and is set or cleared.
_CARRIED: frozenset[str] = frozenset(
    """
    number filename status pre_emphasis filtered ripper_cover_art replaygain
    accuraterip_lookup first_pass_reread kept_read_pass session_gap
    start_sector end_sector read_start_sector
    pregap_sectors pregap_start_lsn pregap_state pregap_unknown_reason
    pregap_length_frames pregap_source pregap_search_frames pregap_search
    pregap_reread pregap_undecided_frames pregap_peak
    appended_silence_frames appended_silence_samples
    prepended_silence_frames prepended_silence_samples
    beyond_disc_frames beyond_disc_frames_refused
    disc_isrc disc_isrc_state disc_isrc_reason data_crc32 data_sector_edc
    """.split()
)


def test_every_field_of_a_track_is_kept_or_cleared_on_purpose() -> None:
    """A field added later is judged here: is it said of the track, or of a read?"""
    names = {field.name for field in dataclasses.fields(TrackResult)}
    written = {n for n in names if f" {n}=" in inspect.getsource(rebuilt_record)}
    assert len(written) >= 20, "floor"
    assert names - written == _CARRIED, sorted((names - written) ^ _CARRIED)


def test_the_reads_already_made_are_asked_before_the_drive(tmp_path: Path) -> None:
    """The securing pass's read was not kept, and with the album's it is enough."""
    album = _Album(tmp_path, _spoil(_RIGHT, 1))
    other = tmp_path / "securing.flac"
    pcm, record = _wrong(4)
    other.write_bytes(pcm)
    run = album.chase(
        album.rebuild(others=(("the securing pass's read", record, other),)), _wrong(0)
    )
    assert album.folders == [], "the drive was asked for a read nothing needed"
    assert album.file.read_bytes() == _RIGHT
    assert run.block["outcome"] == CHASE_KEPT_REBUILT
    assert run.block["kept_attempt"] == 0 and run.block["attempts"] == []


def test_a_read_that_is_right_is_kept_as_it_is(tmp_path: Path) -> None:
    album = _Album(tmp_path, _spoil(_RIGHT, 1, 2))
    right = (_RIGHT, _read(_RIGHT, matched=True))
    run = album.chase(album.rebuild(), _wrong(1, by=2), right)
    assert run.block["outcome"] == CHASE_KEPT_VERIFIED
    assert run.block["kept_attempt"] == 2 and run.block["attempts"][1]["kept"] is True
    assert run.block["rebuild"]["found"] is False
    assert getattr(run.kept_track, "rebuilt", "missing") is None


@pytest.mark.skipif(
    shutil.which("flac") is None or shutil.which("metaflac") is None,
    reason="flac and metaflac are not on PATH",
)
def test_with_the_real_tools_the_tags_and_the_picture_stay(tmp_path: Path) -> None:
    held = _spoil(_RIGHT, 1)
    album = _Album(tmp_path, held)
    writer = FlacRewriter()

    def flac(pcm: bytes, path: Path) -> Path:
        path.unlink(missing_ok=True)
        assert writer.encode(pcm, path) is None
        return path

    flac(held, album.file)
    subprocess.run(
        ["metaflac", "--set-tag=TITLE=Our own", "--set-tag=DISCID=x", album.file],
        check=True,
    )

    def tags() -> bytes:
        return subprocess.run(
            ["metaflac", "--export-tags-to=-", album.file],
            capture_output=True,
            check=True,
        ).stdout

    before = tags()
    assert b"TITLE=Our own" in before, "floor"
    pcm, record = _wrong(3)
    other = flac(pcm, tmp_path / "other.flac")
    rebuild = album.rebuild(
        TrackRebuilder(_Client(_database())), others=(("another read", record, other),)
    )
    run = album.chase(rebuild, _wrong(0))
    assert run.block["outcome"] == CHASE_KEPT_REBUILT, run.block
    from platterpus.ctdb.decode import decode_flac_to_pcm

    assert decode_flac_to_pcm(album.file) == _RIGHT
    assert tags() == before


# --- and when anything is not right, the album keeps the file it had ---------------


def _unchanged(album: _Album, run: Any, held: bytes) -> str:
    assert album.file.read_bytes() == held
    assert run.kept_track is None
    assert run.block["outcome"] != CHASE_KEPT_REBUILT
    assert run.block["rebuild"]["found"] is False
    reason: str = run.block["rebuild"]["reason"]
    assert reason, "the record does not say why"
    return reason


def test_a_second_no_read_had_right_keeps_the_old_file(tmp_path: Path) -> None:
    held = _spoil(_RIGHT, 1)
    album = _Album(tmp_path, held)
    run = album.chase(album.rebuild(), _wrong(1, by=2), _wrong(1, 3, by=3))
    assert len(album.folders) == 2, "every read is still made"
    assert run.block["outcome"] == CHASE_NONE_VERIFIED
    _unchanged(album, run, held)
    assert run.block["rebuild"]["reads"] == 3


def test_a_read_that_is_not_the_one_its_log_describes_is_left_out(
    tmp_path: Path,
) -> None:
    held = _spoil(_RIGHT, 1)
    album = _Album(tmp_path, held)
    pcm, _record = _wrong(3)
    run = album.chase(album.rebuild(), (pcm, _read(_spoil(_RIGHT, 4))))
    _unchanged(album, run, held)
    (line,) = run.block["rebuild"]["left_out"]
    assert line.startswith("single read 1: its file does not have the AccurateRip")


def test_a_read_that_did_not_finish_is_not_taken_in(tmp_path: Path) -> None:
    held = _spoil(_RIGHT, 1)
    album = _Album(tmp_path, held)
    run = album.chase(album.rebuild(), _wrong(3), exit_code=1)
    assert album.file.read_bytes() == held and run.kept_track is None
    assert run.block["rebuild"]["reads"] == 1


@pytest.mark.parametrize(
    ("state", "reason", "words"),
    [
        ("NOT_IN_DATABASE", "no entry", "no entry"),
        ("FAILED", "no route to host", "no route"),
        ("FOUND", "", "no checksum"),
    ],
)
def test_without_the_databases_checksums_nothing_is_tried(
    tmp_path: Path, state: str, reason: str, words: str
) -> None:
    found = LookupState[state]
    lookup = DbarLookup(found, reason=reason, complete=found is LookupState.FOUND)
    held = _spoil(_RIGHT, 1)
    album = _Album(tmp_path, held)
    run = album.chase(album.rebuild(_rebuilder(_Client(lookup))), _wrong(3))
    assert len(album.folders) == 1, "the chase itself goes on"
    assert words in _unchanged(album, run, held)


@pytest.mark.parametrize(
    ("spoiler", "words"),
    [
        ("mangled", "does not decode to the rebuilt audio"),
        ("no metadata", "the tags could not be copied"),
        ("no tools", "not found on the host"),
        ("the shape", "not CD audio"),
        ("a crash", "it failed"),
    ],
)
def test_a_file_that_cannot_be_made_right_replaces_nothing(
    tmp_path: Path, spoiler: str, words: str
) -> None:
    held = _spoil(_RIGHT, 1)
    album = _Album(tmp_path, held)
    writer = _FakeRewriter()
    if spoiler == "mangled":
        writer = _FakeRewriter(lambda pcm: pcm[:-4] + b"\1\2\3\4")
    elif spoiler == "no metadata":
        writer.copy_problem = "the tags could not be copied"
    elif spoiler == "no tools":
        writer.flac = None
    elif spoiler == "the shape":
        writer.stream_shape = lambda _path: (48000, 24, 2)  # type: ignore[method-assign]  # a stand-in answer
    else:

        def crash(_pcm: bytes, _dest: Path) -> str | None:
            raise RuntimeError("a tool that breaks its contract")

        writer.encode = crash  # type: ignore[method-assign]  # a stand-in that raises
    run = album.chase(album.rebuild(_rebuilder(writer=writer)), _wrong(3), _wrong(4))
    assert len(album.folders) == 2, "the chase itself goes on"
    assert words in _unchanged(album, run, held)


def test_a_swap_that_fails_is_not_called_a_rebuilt_track(tmp_path: Path) -> None:
    held = _spoil(_RIGHT, 1)
    album = _Album(tmp_path, held)
    album.swap_works = False
    run = album.chase(album.rebuild(), _wrong(3))
    assert "could not replace the file" in _unchanged(album, run, held)


# --- stopping it -------------------------------------------------------------------


def test_a_cancel_during_the_read_makes_nothing(tmp_path: Path) -> None:
    held = _spoil(_RIGHT, 1)
    album = _Album(tmp_path, held)

    def stop(_number: int) -> None:
        album.stop = True

    run = album.chase(album.rebuild(), _wrong(3), on_read=stop)
    assert run.block["outcome"] == CHASE_STOPPED
    assert album.file.read_bytes() == held


def test_a_cancel_while_it_is_made_replaces_nothing(tmp_path: Path) -> None:
    """The stop lands after the new file is whole and before the swap."""
    held = _spoil(_RIGHT, 1)
    album = _Album(tmp_path, held)
    writer = _FakeRewriter()

    def copied(_source: Path, _dest: Path) -> str | None:
        album.stop = True
        return None

    writer.copy_metadata = copied  # type: ignore[method-assign]  # a stand-in that stops the rip
    run = album.chase(album.rebuild(_rebuilder(writer=writer)), _wrong(3))
    assert "could not replace the file" in _unchanged(album, run, held)


def test_a_cancelled_rip_asks_nobody_and_runs_nothing(tmp_path: Path) -> None:
    client = _Client(_database())
    rebuilder = _rebuilder(client)
    rebuilder.cancel()
    album = _Album(tmp_path, _spoil(_RIGHT, 1))
    rebuild = album.rebuild(rebuilder)
    assert client.asked == []
    assert rebuild.block["reason"] == "the rip was stopped"
    assert rebuild.build(tmp_path) is None


# --- one disc, one question --------------------------------------------------------


def test_the_database_is_asked_once_a_rip_and_again_only_after_a_failure(
    tmp_path: Path,
) -> None:
    client = _Client(DbarLookup(LookupState.FAILED, reason="timed out"), _database())
    rebuilder = _rebuilder(client)
    album = _Album(tmp_path, _spoil(_RIGHT, 1))
    assert "timed out" in album.rebuild(rebuilder).block["reason"]
    for _ in range(3):
        assert album.rebuild(rebuilder).block["reads"] == 1
    assert client.asked == [3, 3]


@pytest.mark.parametrize(
    ("in_the_log", "disc_tracks", "asked"),
    [
        ((1, 2, 3), None, 3),
        ((1, 2, 3), 3, 3),
        ((1, 2, 3), 4, 3),  # a data track after the audio, which has no entry
        ((2,), 3, 3),  # only this track was asked for
        ((1, 2), 9, 9),
        ((2,), None, None),
        ((1, 3), 3, None),  # the log does not name the track at all
    ],
)
def test_the_disc_is_asked_about_by_its_own_count_of_tracks(
    tmp_path: Path,
    in_the_log: tuple[int, ...],
    disc_tracks: int | None,
    asked: int | None,
) -> None:
    client = _Client(_database())
    album = _Album(tmp_path, _spoil(_RIGHT, 1))
    rebuild = album.rebuild(
        _rebuilder(client), log=_album_log(*in_the_log), disc_tracks=disc_tracks
    )
    assert client.asked == ([] if asked is None else [asked])
    assert bool(rebuild.block["reason"]) is (asked is None)


@pytest.mark.parametrize("name", ["none", "a number", "text", "a log of junk"])
def test_it_never_raises_on_junk(tmp_path: Path, name: str) -> None:
    kinds = {
        "none": None,
        "a number": 7,
        "text": "x",
        "a log of junk": SimpleNamespace(tracks=[None, 5]),
    }
    junk: object = kinds[name]
    rebuild = TrackRebuild(
        _rebuilder(), 2, album_log=junk, kept=junk, album_file=tmp_path / "none.flac"
    )
    assert rebuild.begin([("x", junk, tmp_path)]) is False
    rebuild.offer("y", junk, tmp_path / "none.flac")
    assert rebuild.build(tmp_path) is None
    json.dumps(rebuild.block)


# --- what each record says ---------------------------------------------------------

_SOURCE = RebuiltFrom(
    4,
    16,
    (
        RebuiltSecond(245, 2, ("single read 1",)),
        RebuiltSecond(251, 4, ("the album's read", "single read 3")),
        RebuiltSecond(252, 2, ("single read 2",)),
    ),
)


def _rebuilt_track() -> TrackResult:
    v1, v2 = (
        AccurateRipResult(n, "accurately ripped, confidence 9", 9, crc, crc)
        for n, crc in enumerate(_crcs(_RIGHT), 1)
    )
    return rebuilt_record(_read(_RIGHT), _RIGHT, v1=v1, v2=v2, source=_SOURCE)


def test_the_seconds_are_named_as_a_player_shows_them() -> None:
    assert seconds_text(_SOURCE.seconds) == "245 (4:05), 251 (4:11) and 252 (4:12)"
    many = tuple(RebuiltSecond(n, 2, ()) for n in range(12))
    assert seconds_text(many).endswith("7 (0:07) and 4 more")
    assert seconds_text(many[:1]) == "0 (0:00)" and seconds_text(()) == ""


def test_the_log_and_the_report_say_what_the_file_is() -> None:
    track = _rebuilt_track()
    words = (
        "put together from 4 reads, none of which AccurateRip matched: they differ in "
        "3 seconds, 245 (4:05), 251 (4:11) and 252 (4:12), and of the 16 mixes of "
        "those seconds one alone has both AccurateRip checksums"
    )
    assert rebuilt_words(_SOURCE) == words
    proof = track_proof(track, verified_reread=True)
    assert proof.kind == PROOF_VERIFIED_REREAD
    assert proof.line == (
        "put together from 4 reads, none of which matched, and verified by AccurateRip "
        "(v1 at confidence 9 and v2 at confidence 9); see Record below"
    )
    record = track_record(track, chased=True, chase_attempt=3)
    assert record.kind == RECORD_REBUILT and words in record.line
    assert record.line.count("put together") == 1
    assert "chase attempt" not in record.line and "single read kept" not in record.line


def test_the_eac_layout_log_never_speaks_of_a_read_that_was_kept() -> None:
    log = RipLog(tracks=[_rebuilt_track()])
    text = render_eac_style_log(log, secure_rerip={"verified_rereads": [2]})
    block = text[text.index("Track  2") :]
    rows = [line.strip() for line in block.splitlines() if line.strip()]
    assert REBUILT_VERDICT in rows and "Copy OK" not in block
    (speed,) = [row for row in rows if row.startswith("Extraction speed")]
    assert speed.endswith("(put together from several reads; see Record below)")
    assert any(row.startswith("Record: put together from 4 reads") for row in rows)
    for claim in ("read kept", "single read kept", "chase attempt"):
        assert claim not in block, claim


def test_the_window_says_the_same_as_the_log(qapp: QApplication) -> None:
    from platterpus.ui.track_results import eac_cell

    text, tip = eac_cell(_rebuilt_track())
    assert "✓" in text and REBUILT_VERDICT in tip and "read kept" not in tip


def test_a_rebuilt_track_is_never_offered_to_a_database() -> None:
    """Chosen because the database matched it, so it is no evidence for one (R472)."""
    record = {"kind": RECORD_REBUILT, "repaired": False}
    choices = read_choices({"tracks": [{"number": 2, "record": record}]})
    assert choices.chosen == (2,)


def test_a_copy_of_the_block_shares_nothing_with_it(tmp_path: Path) -> None:
    album = _Album(tmp_path, _spoil(_RIGHT, 1))
    block = album.chase(album.rebuild(), _wrong(3)).block
    copied = copy_chase_block(block)
    assert copied == block and copied is not None
    copied["rebuild"]["seconds"][0]["reads"].append("another")
    copied["rebuild"]["left_out"].append("another")
    assert block["rebuild"]["left_out"] == []
    assert "another" not in block["rebuild"]["seconds"][0]["reads"]


# --- in the worker, and in the window ----------------------------------------------


def _log(pcm: bytes, *, reread: bool = False) -> str:
    """A cyanrip log of a one-track disc, whose CRCs are ``pcm``'s own."""
    v1, v2 = _crcs(pcm, 1, 1)
    no = "not found, either a new pressing, or bad rip"
    other = f"{zlib.crc32(_spoil(pcm, 0)):08X}"
    ours = f"{zlib.crc32(pcm):08X}"
    loop = (
        f"Repeating ripping (0 out of 2 matches for current checksum {other})\n"
        f"Repeating ripping (0 out of 2 matches for current checksum {ours})\n"
        "Done; (repeat limit of 3 reads reached; at most 2 reads agreed)\n"
        if reread
        else ""
    )
    return (
        "cyanrip 0.9.3 (release)\n"
        "Disc tracks:    1\n"
        f"AccurateRip ID: {_ID}\n"
        "AccurateRip:    found\n"
        f"{loop}"
        "Track 1 ripped and encoded successfully!\n"
        f"  EAC CRC32:     {ours}\n"
        "  Accurip:       disc found in database (max confidence: 200)\n"
        f"    Accurip v1:  {v1} ({no})\n"
        f"    Accurip v2:  {v2} ({no})\n"
        "  File(s):\n"
        "    Artist/Album/01 - A.flac\n"
        "Ripping errors: 0\n"
    )


def test_a_whole_rip_ends_with_the_track_its_reads_make(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Album pass, a securing pass that settles nothing, then one single read."""
    crcs = accuraterip_crcs(_RIGHT, 1, 1)
    assert crcs is not None
    database = DbarLookup(
        LookupState.FOUND,
        responses=tuple(
            DbarResponse(1, 1, 2, 3, (DbarTrack(150, crc, 0),))
            for crc in (crcs.v1, crcs.v2)
        ),
        complete=True,
    )
    reads = [
        _spoil(_RIGHT, 1, 3),
        _spoil(_RIGHT, 1, 4, by=2),
        _spoil(_RIGHT, 3, 4, by=3),
    ]
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=0))

    def side_effect(call: dict[str, Any]) -> None:
        index = len(backend.rip_calls) - 1
        rel = call["output_dir"] / "Artist" / "Album"
        rel.mkdir(parents=True, exist_ok=True)
        text = _log(reads[index], reread=index == 1)
        (rel / f"rip{index or ''}.log").write_text(text, encoding="utf-8")
        (rel / "01 - A.flac").write_bytes(reads[index])

    backend.rip_side_effect = side_effect
    worker = RipWorker(
        backend,
        _params(
            tmp_path,
            read_speed_mode="auto_ladder",
            secure_rerip_matches=2,
            secure_rerip_dynamic=True,
            max_retries=5,
        ),
        rebuilder=_rebuilder(_Client(database)),
    )
    said: list[str] = []
    worker.log_line.connect(said.append)
    worker.start_rip()

    assert len(backend.rip_calls) == 3, "the drive read on, or never read alone"
    album = tmp_path / "Artist" / "Album"
    assert (album / "01 - A.flac").read_bytes() == _RIGHT
    (entry,) = worker.retried_tracks
    chase = entry.get("verified_read_chase")
    assert chase is not None and chase["outcome"] == CHASE_KEPT_REBUILT, chase
    assert chase["kept_attempt"] == 1
    rebuild = chase["rebuild"]
    assert rebuild["reads"] == 3 and rebuild["left_out"] == []
    assert entry["replaced"] is True and worker.unstable_tracks == []
    shipped = worker.swapped_track_records[1]
    assert getattr(shipped, "copy_crc", "") == f"{zlib.crc32(_RIGHT):08X}"
    addendum = (album / "rip.platterpus-addendum.txt").read_text()
    assert "put together from 3 reads" in addendum
    assert "a single read with no -Z" not in addendum
    assert any("rebuilt from 3 reads" in line for line in said)
    # Nothing of the making is left beside the album.
    assert not list(tmp_path.rglob("*.rebuilt"))


def test_cancel_reaches_the_rebuild(qapp: QApplication, tmp_path: Path) -> None:
    rebuilder = _rebuilder()
    worker = RipWorker(_FakeBackend(), _params(tmp_path), rebuilder=rebuilder)
    assert not rebuilder.cancelled
    worker.cancel()
    assert rebuilder.cancelled


def test_the_window_gives_every_rip_its_own_rebuilder(
    repair_window: Any,  # noqa: F811  # the fixture imported above
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    given: list[object] = []

    class _Stop(Exception):
        pass

    def worker(*_args: Any, **kwargs: Any) -> None:
        given.append(kwargs["rebuilder"])
        raise _Stop

    monkeypatch.setattr("platterpus.ui.main_window_rip.RipWorker", worker)
    window = repair_window(Config())
    for _ in range(2):
        with pytest.raises(_Stop):
            window._start_rip_worker(_params(tmp_path))
    window._repaint_timer.stop()
    assert all(isinstance(one, TrackRebuilder) for one in given)
    assert len(given) == 2 and given[0] is not given[1], "a cancelled one is spent"
