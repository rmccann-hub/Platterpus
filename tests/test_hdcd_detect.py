"""HDCD asked of the finished FLACs, never decoded into them (TASKS R202).

The ``yes`` wording is ffmpeg's own format string, read off libavfilter 6.1.1
(``strings libavfilter.so.9``): ``HDCD detected: yes, peak_extend: %s,
max_gain_adj: %0.1f dB, transient_filter: %s, detectable errors: %d%s%s``. No
HDCD-encoded audio can be made here without an HDCD encoder, so the ``yes`` path
is tested on that wording and the ``no`` path on a real ffmpeg run over
synthetic noise.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus.adapters import hdcd_detect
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
