"""An M3U playlist beside the rip (TASKS R218): ``playlist.py`` and its wiring.

Held here: the extended M3U text (the header, one ``#EXTINF`` and one relative
name per track, in track order); a playlist per format made, each naming that
format's files and never a file that is not there; a tag's line break never
starting a new entry; the name falling back when the folder's would be too
long; the masters only read; off by default; and the line and report block.
Audio is generated here or is a stand-in file, never a recording (rule #8).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from platterpus import cue_emphasis, derived_extras, playlist
from platterpus.config import Config
from platterpus.flac_metadata import FlacMetadata

_HAVE_FFMPEG = shutil.which("ffmpeg") is not None


def _album(tmp_path: Path, name: str = "Album (1995)") -> list[Path]:
    folder = tmp_path / "Artist" / name
    folder.mkdir(parents=True)
    masters = []
    for number in (1, 2):
        path = folder / f"{number:02d} - Song {number}.flac"
        path.write_bytes(b"not decoded here")
        masters.append(path)
    return masters


def _fake_reads(monkeypatch: pytest.MonkeyPatch, title: str = "Song") -> None:
    """Tags and lengths as the FLACs' own headers would give them."""
    monkeypatch.setattr(playlist, "flac_total_samples", lambda _p: 44_100 * 61)
    monkeypatch.setattr(
        playlist,
        "read_flac_metadata",
        lambda _p: FlacMetadata(
            is_flac=True, comments=(("ARTIST", "Band"), ("TITLE", title))
        ),
    )


def test_the_text_is_extended_m3u_in_track_order() -> None:
    entries = [
        playlist.PlaylistEntry("01 - A.flac", 61, "Band - A"),
        playlist.PlaylistEntry("02 - B.flac", -1, "02 - B"),
    ]
    assert playlist.playlist_text(entries) == (
        "#EXTM3U\n#EXTINF:61,Band - A\n01 - A.flac\n#EXTINF:-1,02 - B\n02 - B.flac\n"
    )


def test_a_name_that_begins_with_a_hash_is_not_a_comment() -> None:
    """A player skips a line that begins with ``#``, so the track was left out."""
    lines = playlist.playlist_text(
        [
            playlist.PlaylistEntry("#1 Crush.flac", 200, "A - #1 Crush"),
            playlist.PlaylistEntry("01 - #41.flac", 300, "A - #41"),
        ]
    ).splitlines()
    names = [line for line in lines if not line.startswith("#")]
    assert names == ["./#1 Crush.flac", "01 - #41.flac"]


def test_one_playlist_per_format_each_naming_its_own_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_reads(monkeypatch)
    masters = _album(tmp_path)
    before = [m.read_bytes() for m in masters]
    masters[0].with_suffix(".mp3").write_bytes(b"mp3")  # track 2's MP3 failed

    result = playlist.write_playlists(masters, ["flac", "mp3"])

    folder = masters[0].parent
    flac_list = (folder / "Album (1995).m3u").read_text(encoding="utf-8")
    mp3_list = (folder / "Album (1995) (MP3).m3u").read_text(encoding="utf-8")
    assert flac_list.splitlines() == [
        "#EXTM3U",
        "#EXTINF:61,Band - Song",
        "01 - Song 1.flac",
        "#EXTINF:61,Band - Song",
        "02 - Song 2.flac",
    ]
    # Only the MP3 that exists is listed, and the missing one is said.
    assert "01 - Song 1.mp3" in mp3_list and "02 - Song 2.mp3" not in mp3_list
    flac_file, mp3_file = result.files
    assert flac_file.entries == 2 and not flac_file.missing
    assert mp3_file.missing == ("02 - Song 2.mp3",)
    assert result.sentence().startswith("⚠ Playlist:")
    assert [m.read_bytes() for m in masters] == before  # masters only read
    assert result.to_json()[1]["format"] == "mp3"


def test_a_tag_line_break_never_starts_a_new_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_reads(monkeypatch, title="Line one\nhttp://elsewhere/x.flac")
    masters = _album(tmp_path)
    playlist.write_playlists(masters, ["flac"])
    text = (masters[0].parent / "Album (1995).m3u").read_text(encoding="utf-8")
    lines = text.splitlines()
    assert len(lines) == 5 and lines[2] == "01 - Song 1.flac"
    assert "Line one http://elsewhere/x.flac" in lines[1]


def test_unreadable_tags_and_length_fall_back_honestly(tmp_path: Path) -> None:
    """A file that is not a real FLAC: length unknown (-1), its name shown."""
    masters = _album(tmp_path)
    entry = playlist.entry_for(masters[0], masters[0].name)
    assert entry.seconds == -1 and entry.display == "01 - Song 1"


def test_a_long_folder_name_falls_back_to_playlist(tmp_path: Path) -> None:
    long_name = "x" * 250
    assert playlist.playlist_name(tmp_path / long_name, "opus") == "playlist (Opus).m3u"
    assert playlist.playlist_name(tmp_path / "Album", "flac") == "Album.m3u"


def test_no_master_writes_nothing() -> None:
    assert playlist.write_playlists([], ["flac"]).files == ()
    assert playlist.PlaylistResult().sentence() == ""


def test_off_by_default_and_the_plan_lists_every_format_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert Config().m3u_playlist is False
    off = derived_extras.plan_from_config(Config(), cue_emphasis.KEPT)
    assert off.playlist is False
    config = SimpleNamespace(
        disc_image="off",
        deemphasised_copy=False,
        hdcd_check_after_rip=False,
        output_format="mp3",
        extra_output_formats="",
        mp3_vbr_quality=0,
        m3u_playlist=True,
    )
    plan = derived_extras.plan_from_config(config, cue_emphasis.KEPT)
    assert plan.playlist and plan.primary_format == "mp3" and plan.any
    _fake_reads(monkeypatch)
    masters = _album(tmp_path)
    for master in masters:
        master.with_suffix(".mp3").write_bytes(b"mp3")
    result = derived_extras.run_extras(plan, masters, None, None)
    assert result.playlists is not None
    assert [f.fmt for f in result.playlists.files] == ["flac", "mp3"]
    assert result.to_json()["playlists"][0]["entries"] == 2
    assert any(line.startswith("✓ Playlist:") for line in result.lines())


def test_the_settings_box_round_trips(qapp: object) -> None:
    from platterpus.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(Config())
    assert not dialog._m3u_playlist_check.isChecked()
    dialog._m3u_playlist_check.setChecked(True)
    assert dialog.to_config().m3u_playlist is True
    assert "&" not in dialog._m3u_playlist_check.text()


@pytest.mark.skipif(not _HAVE_FFMPEG, reason="needs ffmpeg")
def test_real_flacs_give_their_real_length_and_tags(tmp_path: Path) -> None:
    folder = tmp_path / "Album"
    folder.mkdir()
    master = folder / "01 - Tone.flac"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "sine=frequency=330:duration=3", "-ac", "2", "-ar", "44100",
         "-sample_fmt", "s16", "-metadata", "TITLE=Tone", "-metadata",
         "ARTIST=Band", str(master)],
        check=True,
    )  # fmt: skip
    playlist.write_playlists([master], ["flac"])
    lines = (folder / "Album.m3u").read_text(encoding="utf-8").splitlines()
    assert lines == ["#EXTM3U", "#EXTINF:3,Band - Tone", "01 - Tone.flac"]
