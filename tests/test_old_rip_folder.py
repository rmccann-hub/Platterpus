"""The picked folder's input check, the cue reader, the geometry and the disc ID (R204).

``old_rip/folder.plan_folder`` is the boundary validation for Tools → Check an
old rip…: pure, so every refusal is tested here with a listing built by hand,
and each refusal's sentence must name what was wrong. The cue reader is a parser
of external text and gets a hypothesis "never raises" property. The AccurateRip
disc ID is held to a REAL one: the reference disc's TOC rebuilt from a committed
cyanrip log's ``Start LSN`` rows must give the ``AccurateRip ID`` that log printed.
"""

from __future__ import annotations

import re
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.ctdb.toc import DiscToc
from platterpus.old_rip.cue import parse_cue
from platterpus.old_rip.disc_id import accuraterip_disc_id, cddb_id
from platterpus.old_rip.folder import (
    FolderListing,
    FolderPlan,
    FolderProblem,
    TrackPlace,
    order_by_names,
    plan_folder,
    read_folder,
)
from platterpus.old_rip.geometry import DiscGeometry, build_geometry

FOLDER = Path("/music/Some Album")
REFERENCE_LOG = Path(__file__).parent / (
    "fixtures/evidence/docs/handshake/artifactsround37/round37full1103awholedisc.log"
)


def listing(*names: str, cues: dict[str, str] | None = None) -> FolderListing:
    return FolderListing(FOLDER, True, True, tuple(sorted(names)), cues or {})


def plan_of(*names: str, cues: dict[str, str] | None = None) -> FolderPlan:
    plan = plan_folder(listing(*names, cues=cues))
    assert isinstance(plan, FolderPlan), plan
    return plan


def problem_of(*names: str, cues: dict[str, str] | None = None) -> str:
    plan = plan_folder(listing(*names, cues=cues))
    assert isinstance(plan, FolderProblem), plan
    return plan.message


# --- the folder ----------------------------------------------------------------


def test_numbered_files_are_put_in_track_order() -> None:
    plan = plan_of(
        "10 Ten.flac",
        "02 Two.flac",
        "01 One.flac",
        *(f"{n:02d} x.flac" for n in range(3, 10)),
    )
    assert plan.files[:3] == ("01 One.flac", "02 Two.flac", "03 x.flac")
    assert plan.files[-1] == "10 Ten.flac"
    assert plan.tracks == tuple(TrackPlace(i) for i in range(10))


def test_the_other_common_names_give_the_order_too() -> None:
    assert order_by_names(("1-02 b.flac", "1-01 a.flac")) == (
        "1-01 a.flac",
        "1-02 b.flac",
    )
    assert order_by_names(("Band - 02 - B.flac", "Band - 01 - A.flac")) == (
        "Band - 01 - A.flac",
        "Band - 02 - B.flac",
    )
    assert order_by_names(("01. a.flac", "02. b.flac")) == ("01. a.flac", "02. b.flac")


def test_a_gap_in_the_numbers_is_refused_with_the_names() -> None:
    message = problem_of("01 a.flac", "03 c.flac")
    assert "track order cannot be told" in message
    assert "01 a.flac" in message


def test_no_flac_names_the_audio_that_is_there() -> None:
    assert ".mp3" in problem_of("01 a.mp3", "02 b.mp3")
    assert "holds no FLAC files" in problem_of("notes.txt")


def test_a_missing_folder_and_a_file_are_refused() -> None:
    gone = plan_folder(FolderListing(FOLDER, False, False))
    assert isinstance(gone, FolderProblem) and "does not exist" in gone.message
    file = plan_folder(FolderListing(FOLDER, True, False))
    assert isinstance(file, FolderProblem) and "is a file, not a folder" in file.message


def test_one_flac_without_a_cue_is_refused() -> None:
    assert "whole-disc image" in problem_of("album.flac")


def test_covers_are_found_and_hidden_files_are_not_listed(tmp_path: Path) -> None:
    (tmp_path / "01 a.flac").write_bytes(b"x")
    (tmp_path / "02 b.flac").write_bytes(b"x")
    (tmp_path / ".02 b.flac.candidate").write_bytes(b"x")
    (tmp_path / "front.jpg").write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    plan = plan_folder(read_folder(tmp_path))
    assert isinstance(plan, FolderPlan)
    assert plan.files == ("01 a.flac", "02 b.flac")
    assert plan.covers == ("front.jpg",)


IMAGE_CUE = """REM a whole-disc image
FILE "Album.wav" WAVE
  TRACK 01 AUDIO
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    INDEX 00 03:20:00
    INDEX 01 03:22:10
"""


def test_an_image_and_its_cue_make_two_tracks_in_one_file() -> None:
    plan = plan_of("Album.flac", "Album.cue", cues={"Album.cue": IMAGE_CUE})
    assert plan.files == ("Album.flac",)
    assert plan.tracks == (TrackPlace(0, 0), TrackPlace(0, (3 * 60 + 22) * 75 + 10))
    assert plan.cue_name == "Album.cue"


def test_a_cue_with_a_data_track_is_refused() -> None:
    cue = IMAGE_CUE + "  TRACK 03 MODE1/2352\n    INDEX 01 40:00:00\n"
    assert "data track" in problem_of(
        "Album.flac", "Album.cue", cues={"Album.cue": cue}
    )


def test_a_hidden_track_before_track_one_is_refused() -> None:
    cue = 'FILE "Album.flac" WAVE\n  TRACK 01 AUDIO\n    INDEX 01 00:30:00\n'
    assert "track 1 starts after" in problem_of(
        "Album.flac", "a.cue", cues={"a.cue": cue}
    )
    gap = 'FILE "01.flac" WAVE\n  TRACK 01 AUDIO\n    PREGAP 00:02:00\n    INDEX 01 00:00:00\n'
    assert "track 1 starts after" in problem_of("01.flac", "a.cue", cues={"a.cue": gap})


def test_a_cue_naming_a_file_that_is_not_there_is_refused() -> None:
    cue = 'FILE "Other.flac" WAVE\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n'
    assert "'Other.flac'" in problem_of("Album.flac", "a.cue", cues={"a.cue": cue})


def test_two_cues_fall_back_to_the_names_and_say_so() -> None:
    plan = plan_of(
        "01 a.flac",
        "02 b.flac",
        "x.cue",
        "y.cue",
        cues={"x.cue": IMAGE_CUE, "y.cue": IMAGE_CUE},
    )
    assert plan.files == ("01 a.flac", "02 b.flac")
    assert any("2 cue sheets" in note for note in plan.notes)


# --- the cue reader -------------------------------------------------------------


def test_the_cue_reader_reads_files_tracks_indexes_and_pregaps() -> None:
    cue = parse_cue(
        IMAGE_CUE + "  TRACK 03 AUDIO\n    PREGAP 00:01:00\n    INDEX 01 05:00:00\n"
    )
    assert cue.files == ("Album.wav",)
    assert [t.number for t in cue.tracks] == [1, 2, 3]
    assert cue.tracks[1].index01 == (3 * 60 + 22) * 75 + 10
    assert cue.tracks[2].pregap == 75
    assert not cue.has_data_track


def test_an_impossible_time_is_left_unset_not_guessed() -> None:
    cue = parse_cue("FILE a.flac WAVE\n  TRACK 01 AUDIO\n    INDEX 01 00:61:80\n")
    assert cue.files == ("a.flac",)
    assert cue.tracks[0].index01 is None


@settings(max_examples=200, deadline=None)
@given(
    st.text(max_size=400) | st.binary(max_size=40).map(lambda b: b.decode("latin-1"))
)
def test_the_cue_reader_never_raises(text: str) -> None:
    parse_cue(text)
    parse_cue("FILE x WAVE\nTRACK 01 AUDIO\n" + text)


def test_a_cue_that_is_not_text_reads_as_empty() -> None:
    assert parse_cue(None).tracks == ()


# --- the geometry and the disc ID -------------------------------------------------


def test_the_geometry_adds_the_files_and_the_cue_positions() -> None:
    plan = FolderPlan(FOLDER, ("a.flac", "b.flac"), (TrackPlace(0), TrackPlace(1, 2)))
    geometry = build_geometry(plan, [10 * 588, 20 * 588])
    assert isinstance(geometry, DiscGeometry)
    assert geometry.track_starts == (0, 12 * 588)
    assert geometry.total_frames == 30 * 588
    assert geometry.toc == DiscToc((150, 162), 180)
    # The second file is split where track 2 starts inside it.
    assert [(s.file_index, s.skip, s.until) for s in geometry.segments] == [
        (0, 0, 5880),
        (1, 0, 1176),
        (1, 1176, 11760),
    ]
    assert geometry.track_frames(1) == 12 * 588


def test_a_file_that_is_not_whole_sectors_is_refused_by_name() -> None:
    plan = FolderPlan(FOLDER, ("a.flac", "b.flac"), (TrackPlace(0), TrackPlace(1)))
    why = build_geometry(plan, [588, 589])
    assert isinstance(why, str) and "b.flac" in why and "588" in why


def test_the_disc_id_is_the_one_cyanrip_printed_for_the_reference_disc() -> None:
    """The witness: a real cyanrip log's TOC and its own ``AccurateRip ID`` line."""
    text = REFERENCE_LOG.read_text(encoding="utf-8")
    starts = [int(m) for m in re.findall(r"^\s+Start LSN:\s+(\d+)", text, re.MULTILINE)]
    ends = [int(m) for m in re.findall(r"^\s+End LSN:\s+(\d+)", text, re.MULTILINE)]
    printed = re.search(r"^AccurateRip ID: (\S+)$", text, re.MULTILINE)
    cddb = re.search(r"^CDDB ID:\s+(\S+)$", text, re.MULTILINE)
    assert len(starts) == 14 and printed and cddb
    toc = DiscToc(tuple(150 + s for s in starts), 150 + ends[-1] + 1)
    assert (
        accuraterip_disc_id(toc).text
        == printed.group(1)
        == "001d420f-013bb370-e20dfe0e"
    )
    assert f"{cddb_id(toc):08X}" == cddb.group(1)
