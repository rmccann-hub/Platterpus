"""The whole-disc image's single-file cue (TASKS R201, ``disc_image_cue``).

The witness is not our own arithmetic: the committed cyanrip cue of the reference
disc, moved to one file with each file's length taken from the cyanrip log of the
same rip, must put every track where EAC's own log of that disc puts it (EAC's
"TOC of the extracted CD" table). Two programs, two reads, one disc.
"""

from __future__ import annotations

import re
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from platterpus import disc_image_cue
from platterpus.disc_image_cue import ImageFile, frames_to_time, single_file_cue

_ROOT = Path(__file__).resolve().parent.parent
_REF = _ROOT / "output_reference"
_CYANRIP_CUE = _REF / "cyanrip_fork_flac" / "cyanrip_fork_police_classics.cue"
_CYANRIP_LOG = _REF / "cyanrip_fork_flac" / "cyanrip_fork_police_classics.log"
_EAC_LOG = _REF / "EAC_flac" / "eac_baseline_police_classics.log"


def _reference_files() -> tuple[str, list[ImageFile]]:
    """The reference cue, and each FILE's length from the cyanrip log's LSNs."""
    cue = _CYANRIP_CUE.read_text(encoding="utf-8")
    names = re.findall(r'^FILE "(.+)" WAVE$', cue, flags=re.M)
    log = _CYANRIP_LOG.read_text(encoding="utf-8")
    starts = [int(n) for n in re.findall(r"^\s+Start LSN:\s+(\d+)", log, flags=re.M)]
    ends = [int(n) for n in re.findall(r"^\s+End LSN:\s+(\d+)", log, flags=re.M)]
    assert len(names) == len(starts) == len(ends) == 14  # floor: the whole disc
    files = [
        ImageFile(name, (end - start + 1) * disc_image_cue.SAMPLES_PER_FRAME)
        for name, start, end in zip(names, starts, ends, strict=True)
    ]
    return cue, files


def _eac_toc_starts() -> dict[int, int]:
    """EAC's own TOC of the same disc: track -> start sector."""
    text = _EAC_LOG.read_text(encoding="utf-16")
    rows = re.findall(
        r"^\s+(\d+)\s+\|\s+[\d:.]+\s+\|\s+[\d:.]+\s+\|\s+(\d+)\s+\|", text, flags=re.M
    )
    toc = {int(track): int(start) for track, start in rows}
    assert len(toc) == 14
    return toc


def test_every_track_starts_where_eac_s_toc_puts_it() -> None:
    cue_text, files = _reference_files()
    made = single_file_cue(cue_text, files, "Every Breath.flac")
    assert made.ok, made.reason
    assert dict(made.index01) == _eac_toc_starts()
    # One FILE line, naming the image, and no other.
    assert re.findall(r"^FILE .*$", made.text, flags=re.M) == [
        'FILE "Every Breath.flac" WAVE'
    ]


def test_the_pregap_lands_where_cyanrip_s_log_measured_it() -> None:
    """Track 2's INDEX 00 sits in track 1's file at 03:11:02; in the image it is
    absolute, and cyanrip's log says that pre-gap begins at LSN 14327."""
    cue_text, files = _reference_files()
    made = single_file_cue(cue_text, files, "image.flac")
    block = made.text.split("TRACK 02 AUDIO", 1)[1].split("TRACK 03", 1)[0]
    assert f"INDEX 00 {frames_to_time(14327)}" in block
    assert f"INDEX 01 {frames_to_time(14487)}" in block


def test_every_line_but_file_and_index_is_kept_byte_for_byte() -> None:
    cue_text, files = _reference_files()
    made = single_file_cue(cue_text, files, "image.flac")
    kept = [
        line
        for line in cue_text.splitlines()
        if not line.lstrip().startswith(("FILE ", "INDEX "))
    ]
    out = [
        line
        for line in made.text.splitlines()
        if not line.lstrip().startswith(("FILE ", "INDEX "))
    ]
    assert out == kept
    assert len(kept) > 40  # floor: REM, TITLE, PERFORMER and ISRC lines were there


_SMALL = """REM DISCID "X"
CATALOG 0000000000017
PERFORMER "A"
TITLE "B"
FILE "1.flac" WAVE
  TRACK 01 AUDIO
    ISRC GBAAM0201086
    FLAGS PRE
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    REM PREGAP_UNDECIDED "160 or 161 frames"
    INDEX 00 00:01:10
FILE "2.flac" WAVE
    INDEX 01 00:00:00
"""


def _two(first: int = 100, second: int = 50) -> list[ImageFile]:
    return [ImageFile("1.flac", first * 588), ImageFile("2.flac", second * 588)]


def test_a_small_cue_moves_to_one_file() -> None:
    made = single_file_cue(_SMALL, _two(), "img.flac")
    assert made.ok
    assert made.index01 == ((1, 0), (2, 100))
    assert made.total_frames == 150
    assert "    INDEX 00 00:01:10" in made.text  # 85 frames, inside file 1
    assert "    INDEX 01 00:01:25" in made.text  # 100 frames
    assert "FLAGS PRE" in made.text and "CATALOG 0000000000017" in made.text
    assert 'REM PREGAP_UNDECIDED "160 or 161 frames"' in made.text


def test_a_file_that_is_not_whole_frames_is_refused() -> None:
    files = [ImageFile("1.flac", 100 * 588 + 7), ImageFile("2.flac", 50 * 588)]
    made = single_file_cue(_SMALL, files, "img.flac")
    assert not made.ok and "whole number of CD frames" in made.reason


def test_an_index_past_its_file_is_refused() -> None:
    made = single_file_cue(_SMALL, _two(first=80), "img.flac")
    assert not made.ok and "past the end" in made.reason


def test_a_file_the_image_does_not_hold_is_refused() -> None:
    made = single_file_cue(_SMALL, [ImageFile("1.flac", 100 * 588)], "img.flac")
    assert not made.ok and "2.flac" in made.reason


def test_files_in_another_order_are_refused() -> None:
    made = single_file_cue(_SMALL, list(reversed(_two())), "img.flac")
    assert not made.ok and "order" in made.reason


def test_a_data_track_is_refused_by_name() -> None:
    cue = _SMALL + 'FILE "3.bin" BINARY\n  TRACK 03 MODE1/2352\n    INDEX 01 00:00:00\n'
    made = single_file_cue(cue, [*_two(), ImageFile("3.bin", 588)], "img.flac")
    assert not made.ok and "non-audio" in made.reason


def test_a_quote_in_the_image_name_cannot_break_the_file_line() -> None:
    made = single_file_cue(_SMALL, _two(), 'say "hi"\n.flac')
    assert made.ok
    assert "FILE \"say 'hi' .flac\" WAVE" in made.text


def test_disagreements_with_the_log_name_the_tracks() -> None:
    index01 = ((1, 0), (2, 100), (3, 200))
    assert disc_image_cue.disagreements_with_log(index01, ((1, 0), (2, 100))) == ()
    assert disc_image_cue.disagreements_with_log(
        index01, ((1, 33), (2, 133), (3, 234))
    ) == (3,)
    assert disc_image_cue.disagreements_with_log(index01, ()) == ()


def test_frames_to_time_passes_99_minutes() -> None:
    assert frames_to_time(0) == "00:00:00"
    assert frames_to_time(75 * 60 * 100 + 74) == "100:00:74"


@given(st.text(max_size=400), st.lists(st.integers(-5, 10**7), max_size=4))
def test_single_file_cue_never_raises(text: str, sizes: list[int]) -> None:
    files = [ImageFile(f"{n}.flac", size) for n, size in enumerate(sizes)]
    made = single_file_cue(text, files, "x.flac")
    assert made.ok or made.reason
