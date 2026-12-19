"""TASKS R334, D13 A: a cancelled rip's kept tracks and their checksums, in the JSON report.

D13 A (the maintainer, 2026-09-25): cyanrip's log of a cancelled rip is signed
and stays exact; *which tracks were kept, and their checksums* go in the JSON
report only. Read against a filed report on 2026-12-19 (the Full acceptance run
of 2026-12-18, `cancel me … .platterpus.json`: tracks 1 to 3 asked for, the
cancel during track 2), the report held track 1 in ``tracks[]`` with cyanrip's
CRC32 and ``rip.interrupted_at: "track 2, mid-read"``, and ``checksums`` and
``audio_md5`` were ``null``: the SHA-256 step ran only after a rip that
succeeded. These tests hold the build: the block itself (pure), the report
carrying it beside the digests it is built from, and the window running the
checksum step after a cancel and writing the kept file's real SHA-256.

The log below is shaped like that run's own (cyanrip `.39`), cut to the lines
the parser reads for these fields.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from hypothesis import given, settings
from hypothesis import strategies as st
from PySide6.QtWidgets import QApplication
from test_ui_main_window import _make_window

from platterpus import kept_tracks, rip_report
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.parsers.rip_log import RipLog

_TRACK_1_FILE = "Platterpus Acceptance/cancel me/01 - Roxanne.flac"

#: A cancelled `-l 1,2,3` rip, as `.39` writes it: track 1 whole, track 2 stopped
#: mid-read, its partial file named by the footer and never by a track block.
_CANCELLED_LOG = f"""cyanrip 0.9.4-rc3+platterpus.39 (platterpus-fork-gb01dfff)
System device:  /dev/sr0
Tracks to rip:  1, 2, 3
Album:          cancel me
Album artist:   Platterpus Acceptance

Tracks:
Track 1 read with no error reported.
  Properties:
    Duration:    03:13.12
    Extraction speed:  2.6x

  EAC CRC32:     B0D122E7
  Secure re-read:  not attempted

  File(s):
    {_TRACK_1_FILE}


Stopping, ripping incomplete!
Tracks ripped accurately: 1/3

Ripping errors: 0
Encoder errors: none; 1 track encoded
Partial files:  1 track (2), read not completed; encoder failures: none
Rip completed:  no (interrupted by SIGTERM, 1 of 14 tracks)
Interrupted at: track 2, mid-read
Ripping finished at 2026-12-18T13:40:38-05:00
"""

_SHA = "a" * 64
_MD5 = "b" * 32


def _log() -> RipLog:
    parsed = parse_cyanrip_log(_CANCELLED_LOG)
    # The premises the block is built on: the parser reads both fields.
    assert [t.number for t in parsed.tracks] == [1], parsed.tracks
    assert parsed.tracks[0].filename == _TRACK_1_FILE
    assert parsed.interrupted_at == "track 2, mid-read"
    return parsed


def test_a_cancelled_rip_names_its_kept_tracks_and_their_checksums() -> None:
    """The regression guard for D13 A: the kept track, its file, cyanrip's CRC32,
    and the file's SHA-256 and audio MD5, keyed by the path under the album."""
    block = kept_tracks.block(
        _log(), "cancelled", {"01 - Roxanne.flac": _SHA}, {"01 - Roxanne.flac": _MD5}
    )
    assert block is not None
    assert block["state"] == kept_tracks.STATE_READ
    assert block["tracks"] == [
        {
            "number": 1,
            "file": _TRACK_1_FILE,
            "crc32": "B0D122E7",
            "sha256": _SHA,
            "audio_md5": _MD5,
        }
    ]
    assert block["interrupted_at"] == "track 2, mid-read"
    assert block["partial_track"] == 2
    assert block["checksums"] == kept_tracks.CHECKSUMS_RECORDED
    assert "Kept: track(s) 1" in block["sentence"]
    assert "Track 2's read was stopped" in block["sentence"]
    assert "SHA-256 recorded for 1 of 1 kept file(s)" in block["sentence"]


@pytest.mark.parametrize("status", ["success", "failed", "", "partial"])
def test_only_a_cancelled_rip_carries_the_block(status: str) -> None:
    assert kept_tracks.block(_log(), status, {"01 - Roxanne.flac": _SHA}, None) is None


def test_before_the_checksum_step_answers_a_digest_is_null_and_said_so() -> None:
    """The first write after a cancel comes before the step: never a guess."""
    nothing: tuple[dict[str, str] | None, ...] = (None, {})
    for checksums in nothing:
        block = kept_tracks.block(_log(), "cancelled", checksums, None)
        assert block is not None
        assert block["tracks"][0]["sha256"] is None
        assert block["tracks"][0]["audio_md5"] is None
        assert block["checksums"] == kept_tracks.CHECKSUMS_NOT_RECORDED
        assert "SHA-256 not recorded" in block["sentence"]


def test_a_digest_is_matched_by_the_whole_path_under_the_album() -> None:
    """The longest key that ends the name wins; a same-named file in another
    folder of the album is not taken for the kept one."""
    block = kept_tracks.block(
        _log(),
        "cancelled",
        {
            "Roxanne.flac": "c" * 64,
            "01 - Roxanne.flac": _SHA,
            "x/01 - Roxanne.flac": "",
        },
        None,
    )
    assert block is not None and block["tracks"][0]["sha256"] == _SHA


def test_a_cancel_between_tracks_names_no_partial_track() -> None:
    parsed = parse_cyanrip_log(
        _CANCELLED_LOG.replace(
            "Interrupted at: track 2, mid-read",
            "Interrupted at: between tracks, no read in progress",
        )
    )
    block = kept_tracks.block(parsed, "cancelled", None, None)
    assert block is not None
    assert block["partial_track"] is None
    assert block["interrupted_at"] == "between tracks, no read in progress"
    assert "partial file" not in block["sentence"]


def test_a_cancel_before_any_whole_read_keeps_no_track() -> None:
    """The round 32 shape: stopped during track 1, nothing kept, said so."""
    parsed = parse_cyanrip_log(
        _CANCELLED_LOG.split("Tracks:\n", 1)[0]
        + "Tracks:\n\nStopping, ripping incomplete!\n"
        + "Rip completed:  no (interrupted by SIGTERM, 0 of 14 tracks)\n"
        + "Interrupted at: track 1, mid-read\n"
    )
    block = kept_tracks.block(parsed, "cancelled", None, None)
    assert block is not None
    assert block["tracks"] == [] and block["partial_track"] == 1
    assert block["sentence"].startswith("Kept: no track"), block["sentence"]


def test_a_log_that_cannot_be_read_is_not_determined_never_none_kept() -> None:
    class _Broken:
        @property
        def tracks(self) -> object:
            raise RuntimeError("a parser bug")

    block = kept_tracks.block(_Broken(), "cancelled", None, None)
    assert block is not None, "None would read as: this rip was not cancelled"
    assert block["state"] == kept_tracks.STATE_NOT_DETERMINED
    assert "not determined" in block["sentence"]


@settings(max_examples=200, deadline=None)
@given(
    status=st.sampled_from(["cancelled", "success", "failed"]),
    checksums=st.one_of(
        st.none(), st.dictionaries(st.text(max_size=20), st.text(max_size=70))
    ),
    interrupted=st.one_of(st.none(), st.text(max_size=40)),
)
def test_the_block_never_raises(
    status: str, checksums: dict[str, str] | None, interrupted: str | None
) -> None:
    class _Log:
        tracks = _log().tracks
        interrupted_at = interrupted

    kept_tracks.block(_Log(), status, checksums, checksums)


# --- the report carries it, beside the digests it is built from ------------------


def test_the_report_carries_the_kept_tracks_beside_the_same_digests() -> None:
    report = rip_report.build_report(
        _log(),
        outcome={"status": "cancelled"},
        checksums={"01 - Roxanne.flac": _SHA},
        audio_md5={"01 - Roxanne.flac": _MD5},
    )
    assert report["schema_version"] >= 56
    kept = report["kept_tracks"]
    assert kept["tracks"][0]["sha256"] == report["checksums"]["01 - Roxanne.flac"]
    assert kept["tracks"][0]["audio_md5"] == report["audio_md5"]["01 - Roxanne.flac"]
    finished = rip_report.build_report(
        _log(), outcome={"status": "success"}, checksums={"01 - Roxanne.flac": _SHA}
    )
    assert finished["kept_tracks"] is None


# --- the window: a cancelled rip's checksum step runs, and its report says so ----


@pytest.fixture()
def teardown_threads(qapp: QApplication) -> Iterator[Any]:
    """Windows made by the test, their threads joined before the next test."""
    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        window = _make_window(qapp, **kwargs)
        created.append(window)
        return window

    yield factory
    for window in created:
        stop_window_threads(window)
        window.deleteLater()


def test_a_cancelled_rip_writes_its_kept_files_sha256_into_its_report(
    teardown_threads: Any,
    tmp_path: Path,
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The work, not the request: after the real finish handler sees a cancel,
    the report on disk holds the SHA-256 of the kept file as it is on disk.
    Before R334 the checksum step ran only after a rip that succeeded, so this
    report said ``checksums: null`` and named no digest for the kept track."""
    from platterpus import report_writer
    from platterpus.workers.rip_worker import RipParameters

    album = tmp_path / "rips" / "Platterpus Acceptance" / "cancel me"
    album.mkdir(parents=True)
    # Not audio: the digest is of the bytes, and rule #8 keeps audio out of tests.
    kept_bytes = b"not audio: a stand-in for the kept track's file"
    (album / "01 - Roxanne.flac").write_bytes(kept_bytes)
    log_file = album / "cancel me.log"
    log_file.write_text(_CANCELLED_LOG, encoding="utf-8")

    window = teardown_threads()
    # Nothing but the checksum step may touch a cancelled rip's files.
    touched: list[str] = []
    for name in (
        "_start_post_rip_processing",
        "_start_flac_verify",
        "_start_ctdb_verify",
    ):
        monkeypatch.setattr(window, name, lambda *a, _n=name, **k: touched.append(_n))
    window._open_post_rip_record()
    window._active_rip_params = RipParameters(
        drive="/dev/sr0",
        release_id="",
        output_dir=tmp_path / "rips",
        track_template="",
        disc_template="",
        unknown=True,
    )
    window._rip_cancelled = True
    window._force_stop_timer.stop()

    window._on_rip_finished(False, str(log_file))
    thread = window._checksums_thread
    assert thread is not None, "a cancelled rip with a log started no checksum step"
    thread.join(timeout=10)
    assert not thread.is_alive()
    qapp.processEvents()  # deliver checksums_done, which re-writes the report
    window._flush_rip_report(wait=True)  # the debounced write, submitted now
    assert report_writer.writer().flush(30.0)

    report = json.loads(
        (album / "cancel me.platterpus.json").read_text(encoding="utf-8")
    )
    want = hashlib.sha256(kept_bytes).hexdigest()
    assert report["outcome"]["status"] == "cancelled"
    assert report["checksums"] == {"01 - Roxanne.flac": want}
    kept = report["kept_tracks"]
    assert kept["tracks"][0]["number"] == 1
    assert kept["tracks"][0]["sha256"] == want, kept
    assert kept["partial_track"] == 2
    assert touched == [], f"a cancelled rip's files were touched by {touched}"
