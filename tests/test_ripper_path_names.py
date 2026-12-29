# SPDX-License-Identifier: GPL-3.0-only
"""The album folder we predict is the one cyanrip makes, long names included (TASKS R88).

**What goes wrong without it.** The question *Album already ripped* is asked only when
the folder we PREDICT holds a rip. cyanrip cuts a name over 255 bytes (from `.28`), so
an uncut prediction looks for a folder that cannot exist, finds nothing and asks
nothing, and the rip goes into the finished album.

**The oracle is cyanrip's own C code, not our reading of it.** `fixtures/
ripper_path_names.json` holds what `cyanrip@9559c6fd:src/naming.c` answered, compiled
unchanged and asked on 2026-12-28 (its own `tests/naming.c` passed on that build): the
examples of that test, and random ones picked for being cut. 60,000 more random cases
were compared the same day and none differed; the file is a sample small enough to keep.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_ui_main_window import (
    _known_params,
    _make_window,
    _record_dialog,
    _set_album,
    stop_window_threads,
)

from platterpus import naming
from platterpus.adapters import cyanrip_backend
from platterpus.adapters.cyanrip_name_lengths import overlong_names
from platterpus.adapters.rip_backend import RipError, RipMetadata, TrackTag
from platterpus.deps import manager as dep_manager
from platterpus.ripper_path_names import PathName, cuts_long_names, path_names
from platterpus.ui.main_window_helpers import (
    free_album_folder_template,
    known_album_folders,
    resolve_sanitised_paths,
)

_CASES: Final[list[dict[str, Any]]] = json.loads(
    (Path(__file__).parent / "fixtures" / "ripper_path_names.json").read_text("utf-8")
)["cases"]

_DOT27: Final[str] = "cyanrip 0.9.4-rc2+platterpus.27 (platterpus-fork-g5aeefc4)"
_DOT28: Final[str] = "cyanrip 0.9.4-rc3+platterpus.28 (platterpus-fork-g3f288fb)"
_DOT40: Final[str] = "cyanrip 0.9.4-rc3+platterpus.40 (platterpus-fork-g9559c6f)"
_STOCK: Final[str] = "cyanrip 0.9.3.1 (release)"

#: Which of two quotes cyanrip writes for a `"`, and that a `:` typed in the template
#: is swapped too, are left to the reader of the disk (`resolve_sanitised_paths`), so
#: both sides are compared with them undone. Their sizes are compared as they are.
_AS_TYPED: Final[dict[int, str]] = str.maketrans({"“": '"', "”": '"', "∶": ":"})


def _ours(case: dict[str, Any]) -> tuple[PathName, ...]:
    width = 3 if case["tracks"] > 99 else 2 if case["tracks"] > 9 else 1
    track = {**case["track"], "track": case["track"]["track"].zfill(width)}
    return path_names(case["folder"], case["album"]) + path_names(
        case["file"], track, extension="flac"
    )


def test_every_name_is_the_one_cyanrips_own_code_gave() -> None:
    cut = whole = 0
    for case in _CASES:
        ours = _ours(case)
        theirs: list[str] = case["path"].split("/")
        assert "/".join(n.name for n in ours).translate(_AS_TYPED) == case[
            "path"
        ].translate(_AS_TYPED), case
        assert [n.byte_count for n in ours] == [len(t.encode()) for t in theirs], case
        cut += any(n.rendered_bytes > 255 and n.fits for n in ours)
        whole += any(not n.fits for n in ours)
    # The floors: the fixture is about names that are cut, and some no cut can help.
    assert len(_CASES) >= 60 and cut >= 40 and whole >= 5, (cut, whole)


def test_the_folder_cyanrip_made_is_found_on_the_disk(tmp_path: Path) -> None:
    """The guard's own step: with cyanrip's folder there, the prediction leads to it."""
    looked = long_ones = 0
    for number, case in enumerate(_CASES):
        ours = path_names(case["folder"], case["album"])
        folders = case["path"].split("/")[: len(ours)]
        if {"", "..", "."} & set(folders) or any(
            len(f.encode()) > 255 for f in folders
        ):
            continue  # not a folder a rip of ours is started for
        root = tmp_path / str(number)
        made = root.joinpath(*folders)
        made.mkdir(parents=True)
        predicted = Path("/".join(n.name for n in ours))
        assert made in resolve_sanitised_paths(root, predicted), case
        looked += 1
        long_ones += any(len(f.encode()) > 250 for f in folders)
    assert looked >= 40 and long_ones >= 20, (looked, long_ones)


@pytest.mark.parametrize(
    ("banner", "cuts"),
    [
        (_DOT28, True),
        (_DOT40, True),
        (_DOT27, False),
        (_STOCK, False),
        ("cyanrip", False),
        ("", False),
    ],
)
def test_only_a_build_known_to_cut_is_said_to(banner: str, cuts: bool) -> None:
    assert cuts_long_names(banner) is cuts


@given(
    scheme=st.text(alphabet=st.sampled_from(list("{}ab/ .:")), max_size=40),
    tags=st.dictionaries(st.text(max_size=5), st.text(max_size=300), max_size=4),
    extension=st.sampled_from(["", "flac"]),
    rules=st.booleans(),
)
def test_it_never_raises(
    scheme: str, tags: dict[str, str], extension: str, rules: bool
) -> None:
    for item in path_names(scheme, tags, extension=extension, rules=rules):
        assert item.byte_count == naming.name_bytes_on_disk(item.name)


@given(
    artist=st.text(alphabet=st.sampled_from(list('aé日😀 ."')), max_size=200),
    album=st.text(alphabet=st.sampled_from(list('bé日😀 ."')), max_size=200),
)
def test_a_name_with_a_tag_to_cut_always_fits_and_keeps_our_own_text(
    artist: str, album: str
) -> None:
    """With the ` (2)` of *Rip to a new folder*: a cut that took it would send the
    new rip back into the folder the person chose not to use."""
    (item,) = path_names(
        "{album_artist} - {album} (2)", {"album_artist": artist, "album": album}
    )
    assert item.fits, item
    assert item.name.endswith("(2)")
    assert item.name.encode()  # no half of a character


# --- What is still refused before Start --------------------------------------

_LONG_ARTIST: Final[str] = "Ensemble and Soloists, " * 14  # 322 bytes


def _album(artist: str = "Art", album: str = "Alb", title: str = "One") -> RipMetadata:
    return RipMetadata(
        album_artist=artist, album_title=album, tracks=(TrackTag(1, title=title),)
    )


def _kinds(template: str, meta: RipMetadata, *, cuts: bool) -> list[tuple[str, bool]]:
    found = overlong_names(template, meta, disc_track_total=9, ripper_cuts_names=cuts)
    return [(item.kind, bool(item.fields)) for item in found]


def test_a_long_folder_name_is_refused_only_for_a_ripper_that_does_not_cut() -> None:
    meta = _album(artist=_LONG_ARTIST)
    assert _kinds("%A/%d/%t - %n", meta, cuts=False) == [("folder", True)]
    assert _kinds("%A/%d/%t - %n", meta, cuts=True) == []


def test_a_name_no_cut_can_help_is_refused_and_no_tag_is_blamed() -> None:
    """The template's own text is over 255 bytes: shortening a title cannot help."""
    template = f"{'x' * 256} %A/%t - %n"
    assert _kinds(template, _album(), cuts=True) == [("folder", False)]
    (found,) = overlong_names(template, _album(), ripper_cuts_names=True)
    assert "shorten the file naming scheme in Settings" in found.message()


def test_a_track_or_log_name_with_no_room_for_our_endings_is_still_refused() -> None:
    """Cut to 255 bytes, `<track>.flac` leaves none for `.platterpus-refix.tmp`."""
    assert _kinds("%A/%d/%t - %n", _album(title="n" * 300), cuts=True) == [
        ("track", True)
    ]
    assert _kinds("%A/%d/%t - %n", _album(album="d" * 300), cuts=True) == [
        ("log", True)
    ]


class _FakeProcess:
    args: list[str] = []
    stdout = None
    stderr = None
    returncode = 0

    def poll(self) -> int:
        return 0

    def wait(self, timeout: float | None = None) -> int:
        return 0


@pytest.mark.parametrize(
    ("banner", "starts"),
    [(_DOT40, True), (_DOT27, False), (_STOCK, False), ("", False)],
)
def test_the_last_check_before_the_ripper_goes_by_the_ripper_that_answers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, banner: str, starts: bool
) -> None:
    """Through the real `rip()`: the builder's safe default is worth nothing if no
    caller passes the answer (`--consumer` was never sent for exactly that)."""
    started: list[list[str]] = []

    def popen(argv: list[str], *_a: object, **_k: object) -> _FakeProcess:
        started.append(argv)
        return _FakeProcess()

    monkeypatch.setattr(cyanrip_backend.subprocess, "Popen", popen)
    ripper = cyanrip_backend.CyanripImpl(binary_path="cyanrip")
    monkeypatch.setattr(ripper, "version", lambda: banner)

    def rip() -> None:
        ripper.rip(
            "/dev/sr0",
            "",
            tmp_path,
            "%A/%d/%t - %n",
            metadata=_album(artist=_LONG_ARTIST),
            disc_track_total=1,
        )

    if starts:
        rip()
    else:
        with pytest.raises(RipError, match="shorten the album artist"):
            rip()
    assert len(started) == int(starts)


# --- The question before a rip is written over --------------------------------


@pytest.fixture
def make_window(qapp: object) -> Iterator[Callable[..., Any]]:
    made: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        window = _make_window(qapp, **kwargs)  # type: ignore[arg-type]  # the qapp
        made.append(window)
        return window

    yield factory
    for window in made:
        stop_window_threads(window)
        window.deleteLater()


# The folders below are what cyanrip `.42` (`cyanrip@1cac8a8a`, built here) made when it
# ripped a disc image with our own argv for such tags on 2026-12-28; `Art/CON` is what a
# build before `.28` made, and that rip is as real as a new one.
@pytest.mark.parametrize(
    ("artist", "album", "folder"),
    [
        ("x" * 300, "Alb", "x" * 255 + "/Alb"),
        ("日本" * 60, "Alb", "日本" * 42 + "日/Alb"),
        ("Art", "CON", "Art/CON_"),
        ("Art", "CON", "Art/CON"),
    ],
)
def test_the_window_asks_before_a_rip_in_a_changed_folder_is_written_over(
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    artist: str,
    album: str,
    folder: str,
) -> None:
    window = make_window()
    _set_album(window, artist, album)
    made = tmp_path / folder
    made.mkdir(parents=True)
    (made / "01 - One.flac").write_bytes(b"not really audio")
    seen = _record_dialog(monkeypatch, "Cancel")
    assert window._confirm_known_overwrite(_known_params(tmp_path)) is None
    assert [box["title"] for box in seen] == ["Album already ripped"], seen
    assert str(made) in str(seen[0]["text"])


def test_spaces_round_a_title_do_not_hide_the_album_from_the_question(
    tmp_path: Path,
) -> None:
    """cyanrip reads `Alb ` as `Alb`, so `%d (%Y)` is `Alb (1999)` with one space. We
    predicted two, for an album whose title was typed or pasted with one after it."""
    made = tmp_path / "Art" / "Alb (1999)"
    made.mkdir(parents=True)
    meta = RipMetadata(album_artist=" Art", album_title="Alb ", year="1999")
    assert known_album_folders(tmp_path, "%A/%d (%Y)/%t - %n", meta) == (made,)


def test_a_new_numbered_folder_is_a_different_folder_when_the_name_is_cut(
    tmp_path: Path,
) -> None:
    """The ` (2)` survives the cut, and a full ` (2)` leads to ` (3)`."""
    template = "%A - %d/%t - %n"
    meta = _album(artist="y" * 300)
    for name in ("y" * 249 + " - Alb", "y" * 245 + " - Alb (2)"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "01.flac").write_bytes(b"x")
        assert len(name) == 255
    free = free_album_folder_template(tmp_path, template, meta)
    assert free == "%A - %d (3)/%t - %n"


@pytest.mark.parametrize(
    ("banner", "allowed"), [(_DOT40, True), (_DOT27, False), (None, False)]
)
def test_start_goes_by_the_installed_ripper(
    make_window: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    banner: str | None,
    allowed: bool,
) -> None:
    probes = {"cyanrip": SimpleNamespace(raw_output=f"{banner}\n")}
    report = SimpleNamespace(ok_probes=probes) if banner else None
    monkeypatch.setattr(dep_manager, "latest_report", lambda: report)
    window = make_window()
    _set_album(window, _LONG_ARTIST, "Alb")
    names = window._rip_naming_for(_known_params(tmp_path))
    assert names.ripper_cuts_names is allowed
    ok, message = window._track_table.validate(names, blanks_are_filled=True)
    assert ok is allowed, message
    assert ("album folder’s name would be" in message) is not allowed
