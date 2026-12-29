"""HDCD asked of the finished FLACs, never decoded into them (TASKS R202).

The ``yes`` wording is ffmpeg's own format string, read off libavfilter 6.1.1
(``strings libavfilter.so.9``): ``HDCD detected: yes, peak_extend: %s,
max_gain_adj: %0.1f dB, transient_filter: %s, detectable errors: %d%s%s``. The
reading is tested on that wording, and both answers on a real ffmpeg run: over
synthetic noise, and over the same noise with HDCD's control codes written into its
lowest bits (:func:`_with_control_codes`, 2026-12-28).
"""

from __future__ import annotations

import array
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import diagnostics
from platterpus.adapters import at_once, hdcd_detect
from platterpus.adapters.hdcd_detect import (
    DETECTED,
    NOT_DETECTED,
    NOT_DETERMINED,
    detect_hdcd,
    parse_hdcd_output,
)
from platterpus.adapters.tool_run import ToolRun

_YES = (
    "[Parsed_hdcd_1 @ 0x55] HDCD detected: yes, peak_extend: enabled "
    "intermittently, max_gain_adj: -6.0 dB, transient_filter: not detected, "
    "detectable errors: 2 (try -v verbose)"
)
_NO = "[Parsed_hdcd_1 @ 0x56] HDCD detected: no"


def test_a_yes_line_is_read_field_by_field() -> None:
    reading = parse_hdcd_output(f"{_NO}\nsize=N/A\n{_YES}\n")
    assert reading.state == DETECTED
    assert reading.peak_extend == "enabled intermittently"
    assert reading.max_gain_adjustment_db == -6.0
    assert reading.transient_filter == "not detected"
    assert reading.detectable_errors == 2


def test_a_no_on_one_graph_copy_does_not_hide_a_yes_on_the_other() -> None:
    """ffmpeg 6 builds the graph twice; the copy that saw nothing says no."""
    assert parse_hdcd_output(f"{_YES}\n{_NO}\n").state == DETECTED


def test_no_line_at_all_is_not_determined_never_no() -> None:
    assert parse_hdcd_output("size=0kB\n").state == NOT_DETERMINED
    assert parse_hdcd_output(f"{_NO}\n").state == NOT_DETECTED


def test_the_argv_writes_nothing_and_decodes_nothing() -> None:
    argv = hdcd_detect.hdcd_argv(Path("01.flac"), "ffmpeg")
    assert argv[-3:] == ["-f", "null", "-"]
    assert "analyze_mode=pe" in argv[argv.index("-af") + 1]


def _with_control_codes(pcm: bytes) -> bytes:
    """Self-made 16-bit stereo PCM, carrying HDCD control codes in its lowest bits.

    A code is 32 bits that say "here is one" and 8 that say what (0x14: peak extend,
    and some gain). ffmpeg reads the lowest bits through a register in which each bit
    is mixed with the ones 5 and 23 places earlier, so each is written mixed the same
    way (libavfilter's ``af_hdcd.c``, ``hdcd_integrate``). One code a quarter second.
    """
    samples = array.array("h", pcm)
    code = (0x7E0FA005 << 8) | 0x14
    wanted = [(code >> bit) & 1 for bit in range(39, -1, -1)]
    for start in range(2000, len(samples) // 2 - 64, 11025):
        for channel in (0, 1):
            low = [samples[2 * (start - 23 + n) + channel] & 1 for n in range(23)]
            for bit in wanted:
                low.append(bit ^ low[-5] ^ low[-23])
            for n, bit in enumerate(low[23:]):
                at = 2 * (start + n) + channel
                samples[at] = (samples[at] & ~1) | bit
    return samples.tobytes()


def _noise_flacs(folder: Path, seconds: list[float], hdcd: set[int]) -> list[Path]:
    """One FLAC of generated noise per length; the numbers in ``hdcd`` carry codes."""
    flacs: list[Path] = []
    for number, length in enumerate(seconds, start=1):
        pcm = subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
             f"anoisesrc=d={length}:c=pink:r=44100:a=0.3:seed={number}",
             "-ac", "2", "-f", "s16le", "-"],
            check=True, capture_output=True,
        ).stdout  # fmt: skip
        flac = folder / f"{number:02d}.flac"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "s16le", "-ar", "44100", "-ac", "2",
             "-i", "-", str(flac)],
            input=_with_control_codes(pcm) if number in hdcd else pcm,
            check=True,
        )  # fmt: skip
        flacs.append(flac)
    return flacs


def _without_addresses(report: hdcd_detect.HdcdReport) -> str:
    """The report as JSON, with where ffmpeg's filter sat in memory taken out.

    Nothing else may be: that address is new at every start of a program, with one
    file at a time too, and it is all that the outside review of TASKS R512 saw
    change when it asked several files at once.
    """
    return re.sub(r"@ 0x[0-9a-f]+\]", "@ ADDRESS]", json.dumps(report.to_json()))


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_real_ffmpeg_asked_at_once_answers_as_one_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every field of every track, in order: a yes, noes, a tiny track, a broken file."""
    flacs = _noise_flacs(tmp_path, [3, 2, 0.02, 3, 1], hdcd={2, 4})
    broken = tmp_path / "06.flac"
    broken.write_bytes(b"not a FLAC file")
    answers: dict[int, tuple[str, list[str]]] = {}
    for at_a_time in (1, 2, 4):
        monkeypatch.setattr(at_once, "files_at_once", lambda n=at_a_time: n)
        diagnostics.default_log().clear()
        report = detect_hdcd([*flacs, broken])
        assert report.detected_tracks == ("02.flac", "04.flac"), report.to_json()
        on_record = [str(item.argv) for item in diagnostics.default_log().items()]
        answers[at_a_time] = (_without_addresses(report), on_record)
    assert answers[1] == answers[2] == answers[4]
    assert len(answers[1][1]) == 1, "the broken file, and it alone, on the record"


@pytest.mark.parametrize("at_a_time", [1, 2, 4])
def test_ffmpeg_gone_half_way_keeps_the_tracks_before_it(
    monkeypatch: pytest.MonkeyPatch, at_a_time: int
) -> None:
    """However many were in hand: the answers before it, one reason, one record."""
    monkeypatch.setattr(at_once, "files_at_once", lambda: at_a_time)
    diagnostics.default_log().clear()

    def runner(argv: list[str]) -> ToolRun:
        number = int(Path(argv[argv.index("-i") + 1]).stem)
        return ToolRun.of(0, _NO) if number < 3 else ToolRun.failed_to_run("gone")

    report = detect_hdcd([Path(f"{n}.flac") for n in range(1, 13)], runner=runner)
    assert [t.path.name for t in report.tracks] == ["1.flac", "2.flac"]
    assert "gone" in report.error
    assert len(diagnostics.default_log().items()) == 1


def _fake(outputs: dict[str, ToolRun]):
    def run(argv: list[str]) -> ToolRun:
        return outputs[Path(argv[argv.index("-i") + 1]).name]

    return run


def test_the_disc_is_detected_when_any_track_is() -> None:
    report = detect_hdcd(
        [Path("1.flac"), Path("2.flac")],
        runner=_fake({"1.flac": ToolRun.of(0, _NO), "2.flac": ToolRun.of(0, _YES)}),
    )
    assert report.state == DETECTED
    assert report.detected_tracks == ("2.flac",)
    assert "detected in 1 of 2" in report.sentence()
    assert report.to_json()["decoded"] is False


def test_a_failed_track_makes_the_disc_not_determined_not_clean() -> None:
    report = detect_hdcd(
        [Path("1.flac"), Path("2.flac")],
        runner=_fake({"1.flac": ToolRun.of(0, _NO), "2.flac": ToolRun.of(1, _NO)}),
    )
    assert report.state == NOT_DETERMINED
    block = report.to_json()["tracks"][1]
    assert block["state"] == NOT_DETERMINED and block["run"] is not None
    assert report.sentence().startswith("⚠")


def test_ffmpeg_missing_stops_the_pass_and_says_so() -> None:
    report = detect_hdcd(
        [Path("1.flac")], runner=lambda argv: ToolRun.failed_to_run("not found")
    )
    assert report.state == NOT_DETERMINED and "not found" in report.error


def test_a_wrapper_that_finds_no_ffmpeg_stops_the_pass_too() -> None:
    """REGRESSION (2026-12-28): it did start, and exits 127, so every track was asked
    in turn and each read as a track that could not be judged."""
    asked: list[str] = []

    def runner(argv: list[str]) -> ToolRun:
        asked.append(argv[-1])
        return ToolRun(
            exit_code=127, output="ffmpeg: not found", argv=tuple(argv), started=True
        )

    report = detect_hdcd([Path(f"{n:02d}.flac") for n in range(1, 21)], runner=runner)
    assert "ffmpeg: not found" in report.error and report.tracks == ()
    assert len(asked) < 20  # those begun together may finish; the rest never start


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_real_ffmpeg_finds_no_hdcd_in_synthetic_noise(tmp_path: Path) -> None:
    flac = tmp_path / "01.flac"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "anoisesrc=d=3:c=pink:r=44100:a=0.3:seed=7", "-ac", "2",
         "-sample_fmt", "s16", str(flac)],
        check=True,
    )  # fmt: skip
    before = flac.read_bytes()
    report = detect_hdcd([flac])
    assert report.state == NOT_DETECTED, report.to_json()
    assert flac.read_bytes() == before  # asked, never written
    assert list(tmp_path.iterdir()) == [flac]  # and nothing else made


@given(st.text(max_size=600))
def test_parse_never_raises(text: str) -> None:
    assert parse_hdcd_output(text).state in (DETECTED, NOT_DETECTED, NOT_DETERMINED)


@given(st.text(max_size=200))
def test_parse_never_raises_on_a_mangled_yes_line(tail: str) -> None:
    parse_hdcd_output("HDCD detected: yes, " + tail)
