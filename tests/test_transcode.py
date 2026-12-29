# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the post-rip FLAC→MP3/WavPack/WAV transcode adapter.

The `ffmpeg` subprocess is injected (a fake runner), so these run with no real
binary. Contract (mirrors flac_verify): never raise; distinguish "couldn't
run at all" (error) from "a file failed" (failures); the source FLAC is always
kept; the output is written atomically (sibling temp → os.replace).
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import pytest

from platterpus.adapters import transcode
from platterpus.adapters.tool_run import ToolRun
from platterpus.adapters.transcode import (
    SUPPORTED_FORMATS,
    TranscodeResult,
    transcode_files,
)


def _make_flac(path: Path, content: bytes = b"FLACdata") -> Path:
    path.write_bytes(content)
    return path


def test_mp3_transcode_writes_sibling_and_keeps_flac(tmp_path: Path) -> None:
    a = _make_flac(tmp_path / "01 - A.flac")
    b = _make_flac(tmp_path / "02 - B.flac")
    seen: list[list[str]] = []

    def runner(argv: list[str]) -> ToolRun:
        seen.append(argv)
        Path(argv[-1]).write_bytes(b"mp3data")  # argv[-1] is the temp output
        return ToolRun.of(0)

    result = transcode_files(
        [a, b], fmt="mp3", mp3_vbr_quality=0, binary="ffmpeg", runner=runner
    )

    assert result.ok and result.ran
    assert result.transcoded == 2
    assert result.failures == ()
    # Sibling .mp3 written; the FLAC master is untouched; no temp left behind.
    assert (tmp_path / "01 - A.mp3").read_bytes() == b"mp3data"
    assert (tmp_path / "02 - B.mp3").read_bytes() == b"mp3data"
    assert a.read_bytes() == b"FLACdata"  # FLAC kept
    assert not (tmp_path / "01 - A.mp3.transcode.tmp").exists()
    # The MP3 argv uses libmp3lame VBR and carries metadata + cover art. Found by
    # its input: files are made several at once (R469), so either may start first.
    (argv,) = [argv for argv in seen if str(a) in argv]
    assert "libmp3lame" in argv
    assert argv[argv.index("-q:a") + 1] == "0"  # VBR quality passthrough
    assert "-map_metadata" in argv and "-c:v" in argv  # tags + cover
    assert argv[-1].endswith(".transcode.tmp")  # writes temp, not final name
    assert argv[argv.index("-i") + 1] == str(a)  # input is the FLAC


def test_mp3_vbr_quality_is_passed_through(tmp_path: Path) -> None:
    a = _make_flac(tmp_path / "01.flac")
    seen: list[list[str]] = []

    def runner(argv: list[str]) -> ToolRun:
        seen.append(argv)
        Path(argv[-1]).write_bytes(b"x")
        return ToolRun.of(0)

    transcode_files([a], fmt="mp3", mp3_vbr_quality=2, runner=runner)
    assert seen[0][seen[0].index("-q:a") + 1] == "2"


def test_the_result_records_the_argv_that_encoded(tmp_path: Path) -> None:
    """Review C4 (2026-11-03): the quality must be provable from what RAN, so the
    result keeps the argv as the runner spawned it; a file that failed is not it."""
    a = _make_flac(tmp_path / "01.flac")
    b = _make_flac(tmp_path / "02.flac")

    def runner(argv: list[str]) -> ToolRun:
        if str(a) in argv:
            return ToolRun.of(1, "Error while opening encoder\n", tuple(argv))
        Path(argv[-1]).write_bytes(b"x")
        return ToolRun.of(0, "", ("as", "spawned", "-q:a", "2"))

    result = transcode_files([a, b], fmt="mp3", mp3_vbr_quality=2, runner=runner)
    assert result.encoder_argv == ("as", "spawned", "-q:a", "2")
    # A runner that reports no argv: ours, as built.
    plain = transcode_files(
        [b], fmt="wav", runner=lambda argv: _writes(argv), binary="ffmpeg"
    )
    assert plain.encoder_argv[0] == "ffmpeg" and "pcm_s16le" in plain.encoder_argv
    assert transcode_files([], fmt="mp3", runner=runner).encoder_argv == ()


def _writes(argv: list[str]) -> ToolRun:
    Path(argv[-1]).write_bytes(b"x")
    return ToolRun.of(0)


def test_wav_transcode_uses_pcm_and_no_metadata(tmp_path: Path) -> None:
    a = _make_flac(tmp_path / "01.flac")
    seen: list[list[str]] = []

    def runner(argv: list[str]) -> ToolRun:
        seen.append(argv)
        Path(argv[-1]).write_bytes(b"RIFF....WAVE")
        return ToolRun.of(0)

    result = transcode_files([a], fmt="wav", runner=runner)

    assert result.ok
    assert (tmp_path / "01.wav").read_bytes() == b"RIFF....WAVE"
    argv = seen[0]
    assert "pcm_s16le" in argv  # CD-format PCM
    # Audio-only: explicitly excludes any embedded cover (RIFF can't hold it),
    # so a FLAC with art still transcodes cleanly.
    assert argv[argv.index("-map") + 1] == "0:a"
    assert "-map_metadata" not in argv  # WAV/RIFF can't carry the tags
    assert "libmp3lame" not in argv


def test_wavpack_writes_wv_sibling_lossless_with_tags(tmp_path: Path) -> None:
    a = _make_flac(tmp_path / "01 - A.flac")
    seen: list[list[str]] = []

    def runner(argv: list[str]) -> ToolRun:
        seen.append(argv)
        Path(argv[-1]).write_bytes(b"wvpk....")
        return ToolRun.of(0)

    result = transcode_files([a], fmt="wavpack", runner=runner)

    assert result.ok
    # The extension is ".wv", NOT ".wavpack" — derived from the format→ext map.
    assert (tmp_path / "01 - A.wv").read_bytes() == b"wvpk...."
    assert not (tmp_path / "01 - A.wavpack").exists()
    assert a.read_bytes() == b"FLACdata"  # FLAC master kept
    argv = seen[0]
    assert argv[argv.index("-c:a") + 1] == "wavpack"  # the lossless encoder
    assert "libmp3lame" not in argv and "pcm_s16le" not in argv
    # The MUXER is `wv`, not `wavpack` (that's the encoder). Passing the wrong
    # `-f` makes the real ffmpeg abort and write nothing — a bug the stubbed
    # runner can't catch, so pin the exact format string here.
    assert argv[argv.index("-f") + 1] == "wv"
    # Text tags carry over (APEv2), but the cover stream is dropped: ffmpeg's
    # WavPack muxer only accepts a single stream, so we map audio only.
    assert "-map_metadata" in argv
    assert argv[argv.index("-map") + 1] == "0:a"
    assert "-c:v" not in argv  # no attached-picture copy (muxer rejects it)


def test_supported_formats_are_the_transcode_targets() -> None:
    # FLAC is the native rip format (no transcode); these are the derived ones.
    # ALAC, AIFF, Opus and Vorbis joined on the owner's word (TASKS R217, KDD-48).
    # AAC joined under the same approval (TASKS R318, 2026-12-16).
    assert SUPPORTED_FORMATS == {
        "mp3", "wavpack", "wav", "alac", "aiff", "opus", "vorbis", "aac",
    }  # fmt: skip
    assert "flac" not in SUPPORTED_FORMATS


@pytest.mark.parametrize(
    ("fmt", "ext", "codec", "muxer"),
    [
        ("alac", "m4a", "alac", "ipod"),
        ("aiff", "aiff", "pcm_s16be", "aiff"),
        ("opus", "opus", "libopus", "opus"),
        ("vorbis", "ogg", "libvorbis", "ogg"),
        # TASKS R318: ffmpeg's own AAC encoder (never libfdk), in ALAC's muxer.
        ("aac", "m4a", "aac", "ipod"),
    ],
)
def test_the_new_formats_encode_with_ffmpegs_own_encoders(
    tmp_path: Path, fmt: str, ext: str, codec: str, muxer: str
) -> None:
    """TASKS R217: each new format gets its sibling, its encoder and its muxer.

    The master stays; the cover rides along only where the container holds one
    (ALAC, AIFF); the lossy pair drops the master's loudness figures, as MP3 does.
    """
    master = _make_flac(tmp_path / "01 - A.flac")
    seen: list[list[str]] = []

    def runner(argv: list[str]) -> ToolRun:
        seen.append(argv)
        Path(argv[-1]).write_bytes(b"encoded")
        return ToolRun.of(0)

    result = transcode_files([master], fmt=fmt, binary="ffmpeg", runner=runner)

    assert result.ok and result.transcoded == 1
    assert (tmp_path / f"01 - A.{ext}").read_bytes() == b"encoded"
    assert master.read_bytes() == b"FLACdata"
    assert transcode.extension_for(fmt) == ext
    argv = seen[0]
    assert argv[argv.index("-c:a") + 1] == codec
    assert argv[argv.index("-f") + 1] == muxer
    assert argv[argv.index("-map_metadata") + 1] == "0"
    carries_cover = "0:v?" in argv
    assert carries_cover == (fmt in transcode.EMBEDS_COVER_ART)
    drops_loudness = "REPLAYGAIN_TRACK_GAIN=" in argv
    assert drops_loudness == (fmt in ("opus", "vorbis"))
    assert (fmt in transcode.LOSSLESS_FORMATS) == (fmt in ("alac", "aiff"))


def test_every_format_that_loses_something_says_what() -> None:
    """The Settings warning's words exist for every format that cannot keep all."""
    assert set(transcode.FORMAT_LOSSES) <= SUPPORTED_FORMATS
    assert {"wav", "alac", "opus", "vorbis", "aac"} <= set(transcode.FORMAT_LOSSES)
    for fmt in ("mp3", "aiff"):  # each keeps every tag and embeds the cover
        assert fmt not in transcode.FORMAT_LOSSES


def test_custom_binary_path_is_used(tmp_path: Path) -> None:
    a = _make_flac(tmp_path / "01.flac")
    seen: list[list[str]] = []

    def runner(argv: list[str]) -> ToolRun:
        seen.append(argv)
        Path(argv[-1]).write_bytes(b"x")
        return ToolRun.of(0)

    transcode_files([a], fmt="mp3", binary="/opt/ffmpeg/bin/ffmpeg", runner=runner)
    assert seen[0][0] == "/opt/ffmpeg/bin/ffmpeg"


def test_unsupported_format_is_a_clean_noop(tmp_path: Path) -> None:
    a = _make_flac(tmp_path / "01.flac")
    calls: list[list[str]] = []

    # "flac" (and anything we don't transcode) → nothing run, no error.
    result = transcode_files(
        [a], fmt="flac", runner=lambda argv: calls.append(argv) or ToolRun.of(0)
    )
    assert result.ran and result.ok
    assert result.transcoded == 0
    assert calls == []  # runner never invoked


def test_nonzero_rc_leaves_no_output_and_marks_failure(tmp_path: Path) -> None:
    a = _make_flac(tmp_path / "01.flac")

    def runner(argv: list[str]) -> ToolRun:
        Path(argv[-1]).write_bytes(b"partial")  # ffmpeg wrote then failed
        return ToolRun.of(1, "Error while opening encoder\n", tuple(argv))

    result = transcode_files([a], fmt="mp3", runner=runner)

    assert result.ran and not result.ok
    assert result.transcoded == 0
    assert result.failures == (a,)
    assert not (tmp_path / "01.mp3").exists()  # no half-written output
    assert not (tmp_path / "01.mp3.transcode.tmp").exists()  # temp cleaned
    assert a.read_bytes() == b"FLACdata"  # FLAC untouched


def test_missing_temp_output_is_a_failure(tmp_path: Path) -> None:
    a = _make_flac(tmp_path / "01.flac")
    # Runner claims success but never wrote the temp.
    result = transcode_files([a], fmt="mp3", runner=lambda argv: ToolRun.of(0))
    assert result.failures == (a,)
    assert not (tmp_path / "01.mp3").exists()


def test_missing_temp_output_is_logged_with_the_reason(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Regression (2026-07-31): "ffmpeg said OK but wrote nothing" was recorded as
    a failure with NO log line at all, so a rip that silently produced no MP3s left
    nothing behind to diagnose. The log must name the file, the format, and the
    *specific* oddity (rc=0 yet no output) — not just "a file failed".
    """
    a = _make_flac(tmp_path / "01.flac")

    with caplog.at_level(logging.WARNING, logger="platterpus.adapters.transcode"):
        result = transcode_files([a], fmt="mp3", runner=lambda argv: ToolRun.of(0))

    assert result.failures == (a,)
    assert "01.flac" in caplog.text  # which file
    assert "mp3" in caplog.text  # which target format
    assert "exit 0" in caplog.text  # the specific oddity: success with no output
    assert "wrote no output" in caplog.text


def test_nonzero_rc_failure_is_logged_with_the_exit_code(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The sibling case must read differently: ffmpeg *said* it failed, so the log
    quotes its exit code and its own words rather than a generic sentence."""
    a = _make_flac(tmp_path / "01.flac")

    def runner(argv: list[str]) -> ToolRun:
        return ToolRun.of(3, "Unknown encoder 'wavpack'\n", tuple(argv))

    with caplog.at_level(logging.WARNING, logger="platterpus.adapters.transcode"):
        result = transcode_files([a], fmt="wavpack", runner=runner)

    assert result.failures == (a,)
    assert "exit 3" in caplog.text
    assert "01.flac" in caplog.text
    assert "wavpack" in caplog.text
    assert "wrote no output" not in caplog.text  # a different failure, worded so
    # THE REGRESSION: ffmpeg's own sentence must reach the log AND the result.
    assert "Unknown encoder" in caplog.text
    assert "Unknown encoder" in result.failure_details[0].reason


def test_missing_binary_is_an_error_not_a_failure(tmp_path: Path) -> None:
    a = _make_flac(tmp_path / "01.flac")

    def runner(argv: list[str]) -> ToolRun:
        return ToolRun.failed_to_run("'ffmpeg' not found", tuple(argv))

    result = transcode_files([a], fmt="mp3", runner=runner)
    assert not result.ran
    assert not result.ok
    assert result.failures == ()
    assert "not found" in result.error


def test_timeout_marks_file_failed_and_continues(tmp_path: Path) -> None:
    a = _make_flac(tmp_path / "01.flac")
    b = _make_flac(tmp_path / "02.flac")

    def runner(argv: list[str]) -> ToolRun:
        if argv[argv.index("-i") + 1].endswith("01.flac"):
            Path(argv[-1]).write_bytes(b"partial")
            return ToolRun.timed_out(
                "timed out after 300s (child killed, never reaped)", argv=tuple(argv)
            )
        Path(argv[-1]).write_bytes(b"ok")
        return ToolRun.of(0)

    result = transcode_files([a, b], fmt="mp3", runner=runner)

    assert result.ran  # a timeout is a per-file failure, not a hard abort
    assert result.transcoded == 1  # the second file still succeeded
    assert result.failures == (a,)
    assert not (tmp_path / "01.mp3.transcode.tmp").exists()  # partial cleaned
    # The duration is NAMED, and a killed child has NO exit code (never 0).
    assert "300s" in result.failure_details[0].reason
    assert result.failure_details[0].run is not None
    assert result.failure_details[0].run.exit_code is None


def test_a_run_that_never_started_aborts_the_pass(tmp_path: Path) -> None:
    a = _make_flac(tmp_path / "01.flac")

    def runner(argv: list[str]) -> ToolRun:
        return ToolRun.failed_to_run("could not run ffmpeg: permission denied")

    result = transcode_files([a], fmt="mp3", runner=runner)
    assert not result.ran
    assert "could not run" in result.error


def test_a_wrapper_that_finds_no_ffmpeg_blames_no_file(tmp_path: Path) -> None:
    """REGRESSION (2026-12-28): it did start, and exits 127, so each track read as
    one that could not be converted."""
    masters = [_make_flac(tmp_path / f"{n:02d}.flac") for n in range(1, 4)]

    def runner(argv: list[str]) -> ToolRun:
        return ToolRun(
            exit_code=127, output="ffmpeg: not found", argv=tuple(argv), started=True
        )

    result = transcode_files(masters, fmt="mp3", runner=runner)
    assert not result.ran and result.failures == ()
    assert "ffmpeg: not found" in result.error


def test_failed_atomic_move_marks_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = _make_flac(tmp_path / "01.flac")

    def runner(argv: list[str]) -> ToolRun:
        Path(argv[-1]).write_bytes(b"ok")
        return ToolRun.of(0)

    def boom(_src: object, _dst: object) -> None:
        raise OSError("EXDEV")

    monkeypatch.setattr(transcode.os, "replace", boom)

    result = transcode_files([a], fmt="mp3", runner=runner)
    assert result.ran and not result.ok
    assert result.failures == (a,)
    assert not (tmp_path / "01.mp3.transcode.tmp").exists()  # temp cleaned up
    # Blame the STAGE, not ffmpeg: it succeeded and the move is what failed.
    assert "move into place failed" in result.failure_details[0].reason
    assert "EXDEV" in result.failure_details[0].reason


def test_empty_input_is_a_clean_noop() -> None:
    result = transcode_files([], fmt="mp3", runner=lambda argv: ToolRun.of(0))
    assert result.ran and result.ok
    assert result.transcoded == 0


def test_result_properties() -> None:
    assert TranscodeResult().ran and TranscodeResult().ok
    assert TranscodeResult(transcoded=3).ok
    assert not TranscodeResult(failures=(Path("x"),)).ok
    assert TranscodeResult(failures=(Path("x"),)).ran  # ran, just had a failure
    assert not TranscodeResult(error="boom").ran
    assert not TranscodeResult(error="boom").ok


# --- Real-binary integration (the stubbed runner can't catch a bad ffmpeg
# argv — e.g. the wrong `-f` muxer name). Skipped when ffmpeg/flac are absent;
# runs locally and on any CI image that has them. Self-generated audio only
# (CLAUDE.md Rule #8). Regression for the `-f wavpack` (should be `-f wv`) bug.

import hashlib  # noqa: E402
import shutil  # noqa: E402

_HAVE_FFMPEG = shutil.which("ffmpeg") is not None
_HAVE_FLAC = shutil.which("flac") is not None
_real_only = pytest.mark.skipif(
    not (_HAVE_FFMPEG and _HAVE_FLAC), reason="needs real ffmpeg + flac"
)


def _pcm_md5(path: Path) -> str:
    """MD5 of the decoded 16-bit PCM (format-independent lossless fingerprint)."""
    out = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path),
            "-map",
            "0:a",
            "-f",
            "s16le",
            "-c:a",
            "pcm_s16le",
            "-",
        ],
        check=True,
        capture_output=True,
    ).stdout
    return hashlib.md5(out).hexdigest()  # noqa: S324 — compares two decodes within the test; no security role


def _make_real_flac(dir_: Path) -> Path:
    """A real, tagged FLAC with an embedded cover, generated from a sine wave."""
    wav = dir_ / "s.wav"
    png = dir_ / "c.png"
    flac = dir_ / "01 - Song.flac"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-ac",
            "2",
            "-ar",
            "44100",
            "-c:a",
            "pcm_s16le",
            str(wav),
        ],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=32x32:d=1",
            "-frames:v",
            "1",
            str(png),
        ],
        check=True,
    )
    subprocess.run(
        [
            "flac",
            "--silent",
            "-f",
            "-o",
            str(flac),
            "-T",
            "TITLE=Song",
            "-T",
            "ARTIST=Artist",
            "-T",
            "ALBUM=Album",
            f"--picture=3||||{png}",
            str(wav),
        ],
        check=True,
    )
    return flac


@_real_only
@pytest.mark.parametrize(
    "fmt,ext", [("wavpack", "wv"), ("wav", "wav"), ("alac", "m4a"), ("aiff", "aiff")]
)
def test_real_lossless_transcode_is_bit_identical(
    tmp_path: Path, fmt: str, ext: str
) -> None:
    """The lossless targets really decode back to the FLAC's exact PCM, through
    the SHIPPED adapter + real ffmpeg (no stub). Catches a wrong codec/muxer."""
    flac = _make_real_flac(tmp_path)
    src_md5 = _pcm_md5(flac)

    result = transcode_files([flac], fmt=fmt)

    out = tmp_path / f"01 - Song.{ext}"
    assert result.ok, f"{fmt} transcode failed: {result}"
    assert out.exists(), f"{fmt} wrote no output"
    assert flac.exists()  # FLAC master kept
    assert _pcm_md5(out) == src_md5  # provably lossless


@_real_only
def test_real_mp3_transcode_carries_tags_and_cover(tmp_path: Path) -> None:
    """MP3 (lossy) really carries tags + an embedded cover, through the shipped
    adapter + real ffmpeg."""
    flac = _make_real_flac(tmp_path)

    result = transcode_files([flac], fmt="mp3")

    out = tmp_path / "01 - Song.mp3"
    assert result.ok and out.exists()
    tags = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format_tags=title,artist,album",
            "-of",
            "default=nw=1",
            str(out),
        ],
        capture_output=True,
        text=True,
    ).stdout
    assert "Song" in tags and "Artist" in tags
    cover = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "default=nw=1",
            str(out),
        ],
        capture_output=True,
        text=True,
    ).stdout
    assert "video" in cover  # the embedded cover (APIC) is present


def _probe(path: Path, *entries: str) -> str:
    """What ffprobe says about ``path``: the entries asked for, one per line."""
    return subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", ":".join(entries),
         "-of", "default=nw=1", str(path)],
        capture_output=True, text=True, check=False,
    ).stdout  # fmt: skip


@_real_only
@pytest.mark.parametrize(
    ("fmt", "ext", "embeds"),
    [("alac", "m4a", True), ("aiff", "aiff", True), ("opus", "opus", False),
     ("vorbis", "ogg", False), ("aac", "m4a", True)],
)  # fmt: skip
def test_real_new_formats_carry_tags_and_the_cover_where_they_can(
    tmp_path: Path, fmt: str, ext: str, embeds: bool
) -> None:
    """TASKS R217 through the shipped argv and a real ffmpeg: tags in every new
    format, the cover inside exactly those whose container holds it."""
    flac = _make_real_flac(tmp_path)

    result = transcode_files([flac], fmt=fmt)

    out = tmp_path / f"01 - Song.{ext}"
    assert result.ok and out.exists(), result
    tags = _probe(out, "format_tags=title,artist,album", "stream_tags=title,artist")
    assert "Song" in tags and "Artist" in tags, tags
    streams = _probe(out, "stream=codec_type")
    assert ("video" in streams) is embeds, streams


def test_every_derived_extension_is_an_audio_file_to_the_rip_and_its_manifest() -> None:
    """A format the adapter writes must be found as this rip's audio (the
    checksum manifest, the album audit): each extension in both suffix lists."""
    from platterpus import checksums, rip_files

    for fmt in SUPPORTED_FORMATS:
        suffix = f".{transcode.extension_for(fmt)}"
        assert suffix in rip_files.AUDIO_SUFFIXES, fmt
        assert suffix in checksums._AUDIO_SUFFIXES, fmt


def test_opus_bitrate_and_vorbis_quality_reach_the_argv(tmp_path: Path) -> None:
    """The owner's "Do all" of 2026-12-05: the two settings are what encodes."""
    master = _make_flac(tmp_path / "01 - A.flac")
    seen: list[list[str]] = []

    def runner(argv: list[str]) -> ToolRun:
        seen.append(argv)
        if "null" not in argv:
            Path(argv[-1]).write_bytes(b"encoded")
        return ToolRun.of(0)

    transcode_files([master], fmt="opus", opus_bitrate_kbps=96, runner=runner)
    transcode_files([master], fmt="vorbis", vorbis_quality=3, runner=runner)
    opus = next(a for a in seen if "libopus" in a)
    vorbis = next(a for a in seen if "libvorbis" in a)
    assert opus[opus.index("-b:a") + 1] == "96k"
    assert vorbis[vorbis.index("-q:a") + 1] == "3"


@pytest.mark.parametrize(
    ("fmt", "setting", "value"),
    [
        ("opus", "opus_bitrate_kbps", 32),
        ("opus", "opus_bitrate_kbps", 300),
        ("vorbis", "vorbis_quality", 11),
        ("vorbis", "vorbis_quality", -1),
        ("mp3", "mp3_vbr_quality", 10),
        ("aac", "aac_bitrate_kbps", 64),
        ("aac", "aac_bitrate_kbps", 400),
    ],
)
def test_an_out_of_range_encoder_setting_is_refused_at_the_argv(
    tmp_path: Path, fmt: str, setting: str, value: int
) -> None:
    """The chokepoint refuses before ffmpeg runs, whatever the caller checked."""
    master = _make_flac(tmp_path / "01 - A.flac")
    calls: list[list[str]] = []

    def runner(argv: list[str]) -> ToolRun:
        calls.append(argv)
        return ToolRun.of(0)

    settings = {
        "mp3_vbr_quality": 0, "opus_bitrate_kbps": 160, "vorbis_quality": 6,
        "aac_bitrate_kbps": 256,
    }  # fmt: skip
    settings[setting] = value
    result = transcode_files(
        [master],
        fmt=fmt,
        runner=runner,
        mp3_vbr_quality=settings["mp3_vbr_quality"],
        opus_bitrate_kbps=settings["opus_bitrate_kbps"],
        vorbis_quality=settings["vorbis_quality"],
        aac_bitrate_kbps=settings["aac_bitrate_kbps"],
    )
    assert calls == [] and not result.ran and "outside" in result.error
    assert transcode.quality_problem("wavpack", 99, 999, 99) == ""


# --- AAC (TASKS R318) ---------------------------------------------------------


def test_the_aac_bitrate_reaches_the_argv(tmp_path: Path) -> None:
    """Settings' AAC bitrate is what encodes, as `-b:a`, never `-q:a`.

    A bitrate means the same on every ffmpeg; the native encoder's quality
    scale changed meaning with its newer default coder.
    """
    master = _make_flac(tmp_path / "01 - A.flac")
    seen: list[list[str]] = []

    def runner(argv: list[str]) -> ToolRun:
        seen.append(argv)
        Path(argv[-1]).write_bytes(b"encoded")
        return ToolRun.of(0)

    result = transcode_files([master], fmt="aac", aac_bitrate_kbps=192, runner=runner)

    assert result.ok and result.encoder_argv == tuple(seen[0])
    argv = seen[0]
    assert argv[argv.index("-c:a") + 1] == "aac"
    assert argv[argv.index("-b:a") + 1] == "192k" and "-q:a" not in argv
    assert result.replaygain is None  # the ipod muxer holds no loudness tag


def test_extension_clash_names_the_format_whose_files_would_be_overwritten() -> None:
    """ALAC and AAC share `.m4a`; nothing else shares an extension."""
    assert transcode.extension_clash("aac", ["flac", "alac"]) == "alac"
    assert transcode.extension_clash("alac", ["aac"]) == "aac"
    assert transcode.extension_clash("aac", ["aac"]) == ""  # the same format
    assert transcode.extension_clash("aac", ["opus", "mp3"]) == ""
    assert transcode.extension_clash("flac", ["alac"]) == ""  # not a derived one
    extensions = [transcode.extension_for(f) for f in SUPPORTED_FORMATS]
    shared = {e for e in extensions if extensions.count(e) > 1}
    assert shared == {"m4a"}


def test_a_format_that_would_overwrite_another_is_not_encoded(tmp_path: Path) -> None:
    """The adapter refuses where the files are written, whatever the caller
    checked: the second `.m4a` format is not encoded and the first's files stay."""
    master = _make_flac(tmp_path / "01 - A.flac")
    alac = tmp_path / "01 - A.m4a"
    alac.write_bytes(b"alac copy")
    calls: list[list[str]] = []

    def runner(argv: list[str]) -> ToolRun:
        calls.append(argv)
        Path(argv[-1]).write_bytes(b"encoded")
        return ToolRun.of(0)

    results = dict(
        transcode.transcode_formats(
            [master], fmts=("aac", "opus"), already_made=("alac",), runner=runner
        )
    )

    assert not results["aac"].ran and "alac" in results["aac"].error
    assert ".m4a" in results["aac"].error
    assert results["opus"].ok  # the other formats are still made
    assert alac.read_bytes() == b"alac copy"
    assert all("aac" not in argv for argv in calls)
    # Within one call too: the earlier format in the list is the one made.
    within = dict(
        transcode.transcode_formats([master], fmts=("alac", "aac"), runner=runner)
    )
    assert within["alac"].ok and not within["aac"].ran


@_real_only
def test_real_aac_decodes_whole_at_the_bitrate_asked(tmp_path: Path) -> None:
    """Through the shipped argv and a real ffmpeg: an AAC stream in an MP4 that
    decodes whole, with the master kept."""
    flac = _make_real_flac(tmp_path)

    result = transcode_files([flac], fmt="aac", aac_bitrate_kbps=128)

    out = tmp_path / "01 - Song.m4a"
    assert result.ok and out.exists() and flac.exists(), result
    codec = _probe(out, "stream=codec_name")
    assert "codec_name=aac" in codec, codec
    decoded = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(out), "-f", "null", "-"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert decoded.returncode == 0 and not decoded.stderr.strip(), decoded.stderr
