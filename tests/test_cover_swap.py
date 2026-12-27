"""A cover put into a finished album: every track or none, the audio untouched (R427).

The tracks here are a few hundred bytes written by :func:`write_track`: a real FLAC
header, tags, and bytes standing for the audio, so the file rules can be tested where
no ``flac`` is installed. One test uses the real tools on a tone it makes itself.
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import wave
from collections.abc import Callable
from pathlib import Path

import pytest
from test_flac_metadata import _block, picture_payload, vorbis_payload

from platterpus import cover_swap
from platterpus.adapters.metaflac import MetaflacAdapter, MetaflacError
from platterpus.cover_swap import WORK_FOLDER, CoverNotAdded, embed_in_album
from platterpus.ctdb import repair_commit
from platterpus.flac_metadata import read_flac_metadata
from platterpus.killable import KillableJob

#: Enough of a JPEG for `image_extension` to know it.
JPEG = b"\xff\xd8\xff\xe0" + b"picture" * 20


def track_bytes(
    number: int, *, md5: bytes | None = None, picture: bytes | None = None
) -> bytes:
    """A small track: header, one tag, perhaps a picture, and its "audio"."""
    checksum = bytes([number]) * 16 if md5 is None else md5
    head = b"fLaC" + _block(0, bytes(18) + checksum, last=False)
    if picture is not None:
        head += _block(6, picture_payload(data=picture), last=False)
    return (
        head
        + _block(4, vorbis_payload([f"TITLE=Track {number}"]), last=True)
        + (f"audio of track {number} ".encode() * 40)
    )


def write_track(folder: Path, number: int, *, picture: bytes | None = None) -> Path:
    """Write :func:`track_bytes` as ``NN - Track.flac`` in ``folder``."""
    path = folder / f"{number:02d} - Track.flac"
    path.write_bytes(track_bytes(number, picture=picture))
    return path


def contents(folder: Path) -> dict[str, bytes]:
    """Everything in ``folder`` and each file's bytes: what "nothing changed" means.

    A folder is there by name, so a work folder left behind is a difference too.
    """
    return {
        path.name: path.read_bytes() if path.is_file() else b"(a folder)"
        for path in sorted(folder.iterdir())
    }


class FakeMetaflac(MetaflacAdapter):
    """Embeds as ``metaflac`` does, in Python: a picture block before the tags.

    ``spoil`` is called with each copy once the picture is in it, to do what a
    fault would do to it.
    """

    def __init__(self, spoil: Callable[[Path], None] | None = None) -> None:
        super().__init__()
        self.written: list[Path] = []
        self._spoil = spoil

    def killed_by(self, job: KillableJob) -> MetaflacAdapter:
        return self

    def embed_picture(self, flac_path: Path, image_path: Path) -> None:
        raw = flac_path.read_bytes()
        after_header = 4 + 4 + 34
        flac_path.write_bytes(
            raw[:after_header]
            + _block(6, picture_payload(data=image_path.read_bytes()), last=False)
            + raw[after_header:]
        )
        self.written.append(flac_path)
        if self._spoil is not None:
            self._spoil(flac_path)


def _album(tmp_path: Path) -> tuple[Path, list[Path], Path]:
    """An album folder with three tracks, and a picture kept outside it."""
    folder = tmp_path / "Album"
    folder.mkdir()
    tracks = [write_track(folder, number) for number in (1, 2, 3)]
    picture = tmp_path / "cover.jpg"
    picture.write_bytes(JPEG)
    return folder, tracks, picture


def _may() -> str:
    """Nothing speaks against it."""
    return ""


def test_every_track_gets_the_cover_and_nothing_else_changes(tmp_path: Path) -> None:
    folder, tracks, picture = _album(tmp_path)
    tracks[0].chmod(0o640)
    before = {track: track.read_bytes() for track in tracks}
    metaflac = FakeMetaflac()
    embed_in_album(folder, tracks, picture, metaflac, _may)
    for track in tracks:
        held = read_flac_metadata(track)
        assert [p.data_bytes for p in held.pictures] == [len(JPEG)]
        was = read_flac_metadata(_restore(tmp_path / "was.flac", before[track]))
        assert held.comments == was.comments and held.comments
        assert held.audio_start is not None and was.audio_start is not None
        audio = track.read_bytes()[held.audio_start :]
        assert audio == before[track][was.audio_start :] and audio
    assert tracks[0].stat().st_mode & 0o777 == 0o640
    # metaflac was never given a finished track, and nothing of ours is left.
    assert not set(metaflac.written) & set(tracks) and len(metaflac.written) == 3
    assert sorted(contents(folder)) == [track.name for track in tracks]
    assert not (folder / WORK_FOLDER).exists()


def _restore(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


def _fails(path: Path) -> None:
    raise MetaflacError("metaflac exited 1: no space left")


def _flips_audio(path: Path) -> None:
    raw = bytearray(path.read_bytes())
    raw[-1] ^= 1
    path.write_bytes(bytes(raw))


def _cuts_short(path: Path) -> None:
    path.write_bytes(path.read_bytes()[:-200])


def _changes_md5(path: Path) -> None:
    raw = bytearray(path.read_bytes())
    raw[4 + 4 + 18] ^= 1
    path.write_bytes(bytes(raw))


def _loses_the_tag(path: Path) -> None:
    path.write_bytes(path.read_bytes().replace(b"TITLE=", b"TITLX="))


def _adds_no_picture(path: Path) -> None:
    path.write_bytes(track_bytes(2))


@pytest.mark.parametrize(
    ("spoil", "said"),
    [
        (_fails, "it could not be put in 02 - Track.flac (metaflac exited 1"),
        (_flips_audio, "the audio was not the same"),
        (_cuts_short, "the audio was not the same"),
        (_changes_md5, "the audio checksum was not the same"),
        (_loses_the_tag, "the tags were not the same"),
        (_adds_no_picture, "there were 0 pictures instead of one"),
    ],
)
def test_a_fault_on_one_track_leaves_the_whole_album_as_it_was(
    tmp_path: Path, spoil: Callable[[Path], None], said: str
) -> None:
    """The SECOND track goes wrong, after the first one's copy was already good."""
    folder, tracks, picture = _album(tmp_path)
    before = contents(folder)

    def on_the_second(copy: Path) -> None:
        if copy.name.startswith("002"):
            spoil(copy)

    with pytest.raises(CoverNotAdded) as refused:
        embed_in_album(folder, tracks, picture, FakeMetaflac(on_the_second), _may)
    assert said in refused.value.reason and refused.value.changed == ()
    assert contents(folder) == before
    assert not (folder / WORK_FOLDER).exists()


def test_a_track_with_no_checksum_of_its_audio_is_left_alone(tmp_path: Path) -> None:
    """Not being able to tell is not a pass."""
    folder, tracks, picture = _album(tmp_path)
    tracks[2].write_bytes(track_bytes(3, md5=bytes(16)))
    before = contents(folder)
    with pytest.raises(CoverNotAdded, match="audio checksum"):
        embed_in_album(folder, tracks, picture, FakeMetaflac(), _may)
    assert contents(folder) == before


def test_it_asks_again_just_before_the_tracks_are_replaced(tmp_path: Path) -> None:
    """A rip started while the last copy was made: three yeses, then a no."""
    folder, tracks, picture = _album(tmp_path)
    before = contents(folder)
    answers = ["", "", "", "a newer rip was started"]
    metaflac = FakeMetaflac()
    with pytest.raises(CoverNotAdded, match="a newer rip was started"):
        embed_in_album(folder, tracks, picture, metaflac, lambda: answers.pop(0))
    assert len(metaflac.written) == 3 and contents(folder) == before


def test_a_track_changed_meanwhile_is_not_overwritten(tmp_path: Path) -> None:
    """Another program retagged track 1 while track 3 was being copied."""
    folder, tracks, picture = _album(tmp_path)

    def edit_track_one(copy: Path) -> None:
        if copy.name.startswith("003"):
            tracks[0].write_bytes(track_bytes(1).replace(b"TITLE=T", b"TITLE=t"))

    with pytest.raises(CoverNotAdded, match="changed by another program"):
        embed_in_album(folder, tracks, picture, FakeMetaflac(edit_track_one), _may)
    assert b"TITLE=track 1" in tracks[0].read_bytes()
    assert tracks[1].read_bytes() == track_bytes(2)


def _failing_replace(
    monkeypatch: pytest.MonkeyPatch, fails: Callable[[Path, Path], bool]
) -> None:
    """Make the renames ``fails`` picks raise, as a full or failing disk would."""
    real = os.replace

    def replace(source: Path, target: Path) -> None:
        if fails(Path(source), Path(target)):
            raise OSError(5, "Input/output error")
        real(source, target)

    monkeypatch.setattr(repair_commit.os, "replace", replace)


def test_a_rename_that_fails_part_way_is_undone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, tracks, picture = _album(tmp_path)
    before = contents(folder)
    _failing_replace(monkeypatch, lambda source, _target: source.name == "002.new")
    with pytest.raises(CoverNotAdded, match="Input/output error") as refused:
        embed_in_album(folder, tracks, picture, FakeMetaflac(), _may)
    assert refused.value.changed == ()
    assert contents(folder) == before


def test_when_undoing_fails_too_it_says_which_tracks_have_the_cover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ "Nothing was changed" would be false here, so the caller must be able to tell."""
    folder, tracks, picture = _album(tmp_path)
    _failing_replace(
        monkeypatch,
        lambda source, _target: source.name in ("002.new", "001.kept"),
    )
    with pytest.raises(CoverNotAdded) as refused:
        embed_in_album(folder, tracks, picture, FakeMetaflac(), _may)
    assert refused.value.changed == (tracks[0],)
    assert len(read_flac_metadata(tracks[0]).pictures) == 1
    assert tracks[1].read_bytes() == track_bytes(2)


def test_what_a_crash_left_is_cleared_first(tmp_path: Path) -> None:
    folder, tracks, picture = _album(tmp_path)
    (folder / WORK_FOLDER).mkdir()
    (folder / WORK_FOLDER / "001.kept").write_bytes(b"left by a power cut")
    embed_in_album(folder, tracks, picture, FakeMetaflac(), _may)
    assert len(read_flac_metadata(tracks[0]).pictures) == 1
    assert not (folder / WORK_FOLDER).exists()


def test_a_folder_that_cannot_be_written_to_is_a_plain_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Made to fail by hand: the suite may run as root, whom no permission stops."""
    folder, tracks, picture = _album(tmp_path)
    before = contents(folder)

    def full(_source: Path, _target: Path) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(cover_swap.shutil, "copy2", full)
    with pytest.raises(CoverNotAdded) as refused:
        embed_in_album(folder, tracks, picture, FakeMetaflac(), _may)
    assert refused.value.reason == "No space left on device"
    assert contents(folder) == before


@pytest.mark.skipif(
    shutil.which("flac") is None or shutil.which("metaflac") is None,
    reason="needs the real flac and metaflac",
)
def test_with_the_real_tools_the_audio_decodes_to_the_same_checksum(
    tmp_path: Path,
) -> None:
    """The fake above embeds as we THINK metaflac does; this is metaflac."""
    folder = tmp_path / "Album"
    folder.mkdir()
    tone = tmp_path / "tone.wav"
    with wave.open(str(tone), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(44100)
        for n in range(44100 // 4):  # a quarter of a second of a square wave
            out.writeframesraw(
                struct.pack("<hh", *([6000 if n % 100 < 50 else -6000] * 2))
            )
    track = folder / "01 - Tone.flac"
    subprocess.run(
        ["flac", "--silent", "--no-padding", "-T", "TITLE=Tone", "-o", track, tone],
        check=True,
    )
    picture = tmp_path / "cover.png"
    # A 1x1 PNG: metaflac reads the picture's size from it, so it must be a real one.
    picture.write_bytes(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
            "1f15c4890000000d49444154789c6360000002000001e221bc330000"
            "000049454e44ae426082"
        )
    )

    def md5() -> str:
        return subprocess.run(
            ["metaflac", "--show-md5sum", track],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    was = md5()
    embed_in_album(folder, [track], picture, MetaflacAdapter(), _may)
    held = read_flac_metadata(track)
    assert len(held.pictures) == 1 and held.values("TITLE") == ["Tone"]
    assert md5() == was
    # Decoded and compared with that checksum by flac itself.
    subprocess.run(["flac", "--silent", "--test", track], check=True)
