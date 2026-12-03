"""The step after the format copy: the disc image and the de-emphasised copy.

TASKS R201 and R203. Every test makes its own audio: seeded noise from ffmpeg's
``anoisesrc`` in a tmp dir, never a recording (Critical rule #8). The real-ffmpeg
tests prove the two things that matter and that a stub cannot: the image holds
the tracks' samples exactly, and neither step writes a master.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from platterpus import cue_emphasis, derived_extras, disc_image, disc_image_cue
from platterpus.adapters import derived_verify, transcode
from platterpus.adapters.tool_run import ToolRun

_FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(_FFMPEG is None, reason="needs ffmpeg")

#: Frames per synthetic track (588 samples each): short, and not round numbers.
_FRAMES = (100, 77, 230)


def _make_tracks(folder: Path) -> list[Path]:
    paths = []
    for number, frames in enumerate(_FRAMES, start=1):
        path = folder / f"{number:02d} - Track.flac"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
             f"anoisesrc=d=10:c=pink:r=44100:a=0.3:seed={number}", "-ac", "2",
             "-af", f"atrim=end_sample={frames * 588}", "-sample_fmt", "s16",
             "-metadata", f"TITLE=Track {number}", "-metadata", "ALBUM=Album",
             str(path)],
            check=True,
        )  # fmt: skip
        paths.append(path)
    return paths


def _cue_for(paths: list[Path]) -> str:
    """A gaps-appended cue as cyanrip writes one: track 2's pre-gap in file 1."""
    return (
        'PERFORMER "A"\nTITLE "Album"\n'
        f'FILE "{paths[0].name}" WAVE\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n'
        "  TRACK 02 AUDIO\n    INDEX 00 00:01:10\n"
        f'FILE "{paths[1].name}" WAVE\n    INDEX 01 00:00:00\n'
        f'FILE "{paths[2].name}" WAVE\n  TRACK 03 AUDIO\n    INDEX 01 00:00:00\n'
    )


def _rip_log(paths: list[Path], **extra: object) -> SimpleNamespace:
    starts, position = [], 0
    for frames in _FRAMES:
        starts.append(position)
        position += frames
    tracks = [
        SimpleNamespace(
            number=n, filename=f"/x/{p.name}", start_sector=s, pre_emphasis=False
        )
        # Fewer paths than `_FRAMES` in the tests that encode nothing.
        for n, (p, s) in enumerate(zip(paths, starts, strict=False), start=1)
    ]
    fields: dict[str, object] = {
        "rip_completed": True,
        "tracks_to_rip_numbers": None,
        "tracks": tracks,
    }
    fields.update(extra)
    return SimpleNamespace(**fields)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@needs_ffmpeg
@pytest.mark.parametrize("style", ["separate", "embedded", "both"])
def test_the_image_holds_the_tracks_samples_exactly(tmp_path: Path, style: str) -> None:
    paths = _make_tracks(tmp_path)
    log_file = tmp_path / "Album.log"
    log_file.with_suffix(".cue").write_text(_cue_for(paths), encoding="utf-8")
    masters_before = {p.name: _sha(p) for p in paths}

    result = disc_image.build_disc_image(paths, _rip_log(paths), log_file, style=style)

    assert result.outcome == disc_image.BUILT, result.to_json()
    assert result.pcm_matches_tracks is True
    assert result.image == tmp_path / "Disc image" / "Album.flac"
    # Independently of the module's own check: decode both sides here.
    image_pcm = derived_verify.pcm_digest_of_files([result.image])
    assert image_pcm == derived_verify.pcm_digest_of_files(paths)
    assert {p.name: _sha(p) for p in paths} == masters_before  # masters untouched
    assert result.tracks == 3 and result.total_frames == sum(_FRAMES)
    separate = tmp_path / "Disc image" / "Album.cue"
    assert separate.exists() is (style in ("separate", "both"))
    tags = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags", str(result.image)],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    assert ("CUESHEET" in tags) is (style in ("embedded", "both"))
    assert "TITLE=" not in tags.upper().replace("CUESHEET", "")  # track 1's gone
    assert "ALBUM=Album" in tags


@needs_ffmpeg
def test_an_image_whose_audio_differs_is_deleted(tmp_path: Path) -> None:
    paths = _make_tracks(tmp_path)
    log_file = tmp_path / "Album.log"
    log_file.with_suffix(".cue").write_text(_cue_for(paths), encoding="utf-8")
    digests = iter(["image", "tracks"])
    result = disc_image.build_disc_image(
        paths,
        _rip_log(paths),
        log_file,
        style="both",
        digest_of=lambda files: next(digests),
    )
    assert result.outcome == disc_image.MISMATCH
    assert not (tmp_path / "Disc image" / "Album.flac").exists()
    assert not (tmp_path / "Disc image" / "Album.cue").exists()
    assert "NOT kept" in result.sentence()


@pytest.mark.parametrize(
    ("extra", "words"),
    [
        ({"rip_completed": None}, "did not finish"),
        ({"rip_completed": False}, "did not finish"),
        ({"tracks_to_rip_numbers": (1, 2)}, "only some tracks"),
    ],
)
def test_no_image_of_less_than_a_whole_disc(
    tmp_path: Path, extra: dict[str, object], words: str
) -> None:
    paths = [tmp_path / "01.flac"]
    calls: list[list[str]] = []
    result = disc_image.build_disc_image(
        paths,
        _rip_log(paths, **extra),
        tmp_path / "A.log",
        style="separate",
        runner=lambda argv: calls.append(argv) or ToolRun.of(0),  # type: ignore[func-returns-value]
    )
    assert result.outcome == disc_image.REFUSED and words in result.reason
    assert calls == []  # nothing was encoded


def test_the_track_starts_are_checked_against_the_log(tmp_path: Path) -> None:
    """The image follows the files; a TOC that disagrees is said, by track."""
    paths = [tmp_path / f"{n:02d} - Track.flac" for n in (1, 2, 3)]
    for path in paths:
        path.write_bytes(b"")
    log_file = tmp_path / "Album.log"
    log_file.with_suffix(".cue").write_text(_cue_for(paths), encoding="utf-8")
    rip_log = _rip_log(paths)
    rip_log.tracks[2].start_sector += 5

    def fake_encode(argv: list[str]) -> ToolRun:
        Path(argv[-1]).write_bytes(b"x")
        return ToolRun.of(0)

    result = disc_image.build_disc_image(
        paths,
        rip_log,
        log_file,
        style="separate",
        runner=fake_encode,
        samples_of=lambda p: _FRAMES[paths.index(p)] * 588,
        digest_of=lambda files: "same",
    )
    assert result.outcome == disc_image.BUILT
    assert result.log_disagrees == (3,)
    assert result.notes and "3" in result.notes[0]


def _flagged_log(paths: list[Path], flags: list[bool | None]) -> SimpleNamespace:
    log = _rip_log(paths)
    for track, flag in zip(log.tracks, flags, strict=True):
        track.pre_emphasis = flag
    return log


@needs_ffmpeg
def test_a_pre_emphasised_track_gets_a_de_emphasised_copy(tmp_path: Path) -> None:
    paths = _make_tracks(tmp_path)
    before = {p.name: _sha(p) for p in paths}
    result = derived_extras.make_deemphasised_copy(
        paths, _flagged_log(paths, [True, False, None]), cue_emphasis.KEPT
    )
    assert result.outcome == derived_extras.DEEMPH_MADE, result.to_json()
    folder = tmp_path / "De-emphasised"
    assert sorted(p.name for p in folder.iterdir()) == sorted(p.name for p in paths)
    assert {p.name: _sha(p) for p in paths} == before  # masters untouched
    # The unflagged and the unstated tracks are copied byte for byte ...
    assert _sha(folder / paths[1].name) == before[paths[1].name]
    assert _sha(folder / paths[2].name) == before[paths[2].name]
    assert result.not_stated == (paths[2].name,)
    # ... and the flagged one is filtered: same length, different, less treble.
    copy = folder / paths[0].name
    assert derived_verify.pcm_digest_of_files([copy]) != (
        derived_verify.pcm_digest_of_files([paths[0]])
    )
    assert _treble_energy(copy) < _treble_energy(paths[0]) / 2
    assert "PLATTERPUS_DERIVED" in subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags", str(copy)],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip


def _treble_energy(path: Path) -> float:
    """Mean volume above 10 kHz, as a power ratio, measured by ffmpeg."""
    out = subprocess.run(
        ["ffmpeg", "-nostdin", "-i", str(path), "-af",
         "highpass=f=10000,volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    ).stderr  # fmt: skip
    mean_db = float(out.split("mean_volume:")[1].split("dB")[0])
    return float(10 ** (mean_db / 10))


@pytest.mark.parametrize(
    ("handling", "outcome"),
    [
        (cue_emphasis.REMOVED, derived_extras.DEEMPH_MASTER_ALREADY),
        (cue_emphasis.NOT_DETERMINED, derived_extras.DEEMPH_NOT_DETERMINED),
    ],
)
def test_no_copy_when_it_could_de_emphasise_twice(
    tmp_path: Path, handling: str, outcome: str
) -> None:
    paths = [tmp_path / "01 - Track.flac", tmp_path / "02 - Track.flac"]
    calls: list[list[str]] = []
    result = derived_extras.make_deemphasised_copy(
        paths,
        _flagged_log(paths, [True, False]),
        handling,
        runner=lambda argv: calls.append(argv) or ToolRun.of(0),  # type: ignore[func-returns-value]
    )
    assert result.outcome == outcome and calls == []
    assert not (tmp_path / "De-emphasised").exists()
    assert result.sentence().startswith("⚠")


def test_no_flagged_track_makes_no_copy_and_no_line(tmp_path: Path) -> None:
    paths = [tmp_path / "01 - Track.flac"]
    result = derived_extras.make_deemphasised_copy(
        paths, _flagged_log(paths, [False]), cue_emphasis.KEPT
    )
    assert result.outcome == derived_extras.DEEMPH_NO_PREEMPHASIS
    assert result.sentence() == ""
    assert not (tmp_path / "De-emphasised").exists()


def test_the_plan_follows_settings() -> None:
    config = SimpleNamespace(
        disc_image="both", deemphasised_copy=False, hdcd_check_after_rip=True
    )
    plan = derived_extras.plan_from_config(config, cue_emphasis.KEPT)
    assert plan.disc_image == "both" and not plan.deemphasised_copy and plan.hdcd
    off = derived_extras.plan_from_config(
        SimpleNamespace(
            disc_image="off", deemphasised_copy=False, hdcd_check_after_rip=False
        ),
        cue_emphasis.KEPT,
    )
    assert not off.any
    assert disc_image_cue.CUE_STYLES[0] == "off" and plan.any


def test_a_defect_in_the_step_becomes_a_result(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: object, **_k: object) -> derived_extras.ExtrasResult:
        raise RuntimeError("bug")

    monkeypatch.setattr(derived_extras, "run_extras", boom)
    result = derived_extras.run_extras_guarded(
        derived_extras.ExtrasPlan(), [], None, None
    )
    assert result.failed == "RuntimeError: bug"
    assert result.lines()[0].startswith("⚠") and result.to_json()["failed"]


def test_the_transcode_adapter_refuses_an_excerpt_out_of_range(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def runner(argv: list[str]) -> ToolRun:
        calls.append(argv)
        return ToolRun.of(0)

    for start, seconds in ((-1.0, 2.0), (1.0, 0.0), (1.0, 61.0), (7000.0, 2.0)):
        made = transcode.derive_excerpt(
            tmp_path / "a.flac",
            tmp_path / "x.wav",
            start_seconds=start,
            seconds=seconds,
            runner=runner,
        )
        assert not made.ok and "out of range" in made.error
    assert calls == []


def test_the_result_reaches_the_report_as_its_own_block() -> None:
    """``derived_extras`` (schema 49): written from the result, null without one."""
    from platterpus.parsers.rip_log import RipLog
    from platterpus.rip_report import build_report

    result = derived_extras.ExtrasResult(
        deemphasis=derived_extras.DeemphasisResult(
            derived_extras.DEEMPH_MADE, flagged=("01.flac",)
        )
    )
    report = build_report(RipLog(), derived_extras_result=result)
    block = report["derived_extras"]
    assert block["deemphasis"]["outcome"] == "made"
    assert block["deemphasis"]["flagged"] == ["01.flac"]
    assert block["hdcd"] is None and block["disc_image"] is None
    assert build_report(RipLog())["derived_extras"] is None
