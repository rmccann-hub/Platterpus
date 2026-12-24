"""Every tag a rip will write, and after it every tag the file holds (TASKS R351).

The owner, 2026-12-12: *"Right-click: every tag that will be written, and after
the rip, every tag that was"*. Before the rip, from the edited release: what the
ripper is handed, read back off the rip's own arguments, under the names the FLAC
carries. After it, read back from each file with ``metaflac`` through its
adapter, off the GUI thread, so a tag the encoder dropped shows by its absence.
Read-only, copyable, plain text.

No audio here (Critical rule #8): the file reads use a stand-in ``read``
function, and the adapter's parsing is fed metaflac-shaped text.
"""

from __future__ import annotations

import threading
from collections.abc import Generator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtWidgets import QApplication, QPlainTextEdit
from test_ui_main_window import _detail, _make_window

from platterpus import tag_preview
from platterpus.adapters.metaflac import MetaflacAdapter, MetaflacError
from platterpus.adapters.rip_backend import RipMetadata, TrackTag
from platterpus.parsers.metaflac_tags import parse_exported_tags
from platterpus.ui.dialogs.tag_view_dialog import (
    NO_RIP_YET,
    READING,
    TagViewDialog,
    render_files,
)
from platterpus.ui.main_window_tags import ALBUM_TAGS_TEXT


def _metadata() -> RipMetadata:
    return RipMetadata(
        album_artist="The Band",
        album_title="Songs: The Album",
        year="1995",
        genre="Rock",
        disc_number=1,
        total_discs=2,
        catalog_number="CAT 1",
        barcode="0123",
        label="Label",
        tracks=(
            TrackTag(number=1, title="First", artist="Guest", isrc="AAAAA0000001"),
            TrackTag(number=2, title="Second = Two"),
        ),
    )


# --- Will be written: off the rip's own arguments -----------------------------


def test_every_tag_the_rip_is_handed_is_listed_under_its_flac_name() -> None:
    """REGRESSION (R351): nothing said which tags a rip writes, before it ran."""
    plan = tag_preview.planned_tags(_metadata(), "release-id", 2)
    album = dict(plan.album)
    assert album == {
        "ALBUM": "Songs: The Album",  # the escaped colon comes back whole
        "ALBUMARTIST": "The Band",
        "DATE": "1995",
        "GENRE": "Rock",
        "CATALOGNUMBER": "CAT 1",
        "BARCODE": "0123",
        "LABEL": "Label",
        "MUSICBRAINZ_ALBUMID": "release-id",
        "DISCNUMBER": "1",
        "TOTALDISCS": "2",
        "DISCTOTAL": "2",
    }
    one = dict(plan.tracks[1])
    assert one == {
        "TITLE": "First",
        "ARTIST": "Guest",
        "ISRC": "AAAAA0000001",
        "TRACKNUMBER": "1",
    }
    two = dict(plan.tracks[2])
    # An escaped "=" comes back whole; no artist of its own takes the album's,
    # as cyanrip fills it.
    assert two == {"TITLE": "Second = Two", "ARTIST": "The Band", "TRACKNUMBER": "2"}


def test_a_track_the_disc_does_not_have_is_left_out_as_the_rip_leaves_it() -> None:
    meta = _metadata()
    plan = tag_preview.planned_tags(meta, "", 1)
    assert "TITLE" not in dict(plan.tracks.get(2, ()))
    assert "MUSICBRAINZ_ALBUMID" not in dict(plan.album)


def test_tags_the_rip_would_refuse_are_said_not_listed() -> None:
    meta = RipMetadata(album_title="..", tracks=(TrackTag(number=1, title="x"),))
    plan = tag_preview.planned_tags(meta, "", 1)
    assert plan.refusal.startswith("⚠") and not plan.album
    assert tag_preview.render_plan(plan, [1]) == plan.refusal


def test_the_names_follow_cyanrip_and_ffmpeg() -> None:
    assert tag_preview.flac_name("album_artist") == "ALBUMARTIST"
    assert tag_preview.flac_name("track") == "TRACKNUMBER"
    assert tag_preview.flac_name("disc") == "DISCNUMBER"
    assert tag_preview.flac_name("comment") == "DESCRIPTION"
    assert tag_preview.flac_name("musicbrainz_albumid") == "MUSICBRAINZ_ALBUMID"


def test_the_rendered_plan_lists_the_tracks_asked_for_and_what_the_ripper_adds() -> (
    None
):
    plan = tag_preview.planned_tags(_metadata(), "rid", 2)
    text = tag_preview.render_plan(plan, [2], cover="A cover sentence.")
    assert "Track 2:" in text and "Track 1:" not in text
    assert "  ALBUM=Songs: The Album" in text
    for name in ("TRACKTOTAL", "REPLAYGAIN_TRACK_GAIN", "MUSICBRAINZ_DISCID"):
        assert name in text
    assert text.endswith("A cover sentence.")


def test_an_unknown_albums_own_tags_come_from_the_function_that_writes_them(
    tmp_path: Path,
) -> None:
    """The preview and `apply_track_tags` share one function, so they agree."""
    from platterpus.ui.track_table import AlbumMetadata
    from platterpus.ui.unknown_album import apply_track_tags

    written: dict[str, dict[str, str]] = {}

    class _Recorder(MetaflacAdapter):
        def write_tags(self, flac_path: Path, tags: dict[str, str]) -> None:
            written[flac_path.name] = dict(tags)

    album = AlbumMetadata(artist="", title="Mine", year="2001")
    track = SimpleNamespace(number=3, title="", artist_credit="")
    apply_track_tags(_Recorder(), [tmp_path / "03 - x.flac"], album, [track])  # type: ignore[list-item]  # a stand-in row
    assert written["03 - x.flac"] == tag_preview.unknown_album_tags(
        "", "Mine", "2001", 3, "", ""
    )
    assert written["03 - x.flac"]["TITLE"] == "Track 03"


def test_an_unknown_albums_blanks_are_filled_as_its_tags_are() -> None:
    """The names come from what the ripper is handed (TASKS R430), so a blank is
    filled before the rip, by the function that fills it in the tags after."""
    typed = RipMetadata(
        album_artist=" ",
        album_title="My Mix",
        year=" 1994 ",
        tracks=(TrackTag(1, title=" 7 Years "), TrackTag(2, artist="Me")),
    )
    filled = tag_preview.unknown_album_metadata(typed, 2)
    assert (filled.album_artist, filled.album_title) == ("Unknown Artist", "My Mix")
    assert filled.year == "1994"
    assert [(t.title, t.artist) for t in filled.tracks] == [
        ("7 Years", "Unknown Artist"),
        ("Track 02", "Me"),
    ]
    for track in typed.tracks:
        tags = tag_preview.unknown_album_tags(
            typed.album_artist,
            typed.album_title,
            typed.year,
            track.number,
            track.title,
            track.artist,
        )
        named = filled.tracks[track.number - 1]
        assert (tags["TITLE"], tags["ARTIST"]) == (named.title, named.artist)


def test_an_unknown_disc_with_no_rows_is_filled_from_its_track_count() -> None:
    filled = tag_preview.unknown_album_metadata(RipMetadata(), 3)
    assert [t.title for t in filled.tracks] == ["Track 01", "Track 02", "Track 03"]
    assert tag_preview.unknown_album_metadata(RipMetadata()).tracks == ()


def test_a_rip_logs_file_names_stay_inside_the_album_folder(tmp_path: Path) -> None:
    rip_log = SimpleNamespace(
        tracks=[
            SimpleNamespace(number=1, filename="Artist/Album/01 - One.flac"),
            SimpleNamespace(number=2, filename="../../etc/02.flac"),
            SimpleNamespace(number=3, filename="03.wav"),
            SimpleNamespace(number="4", filename="04.flac"),
        ]
    )
    found = tag_preview.ripped_files_by_track(rip_log, tmp_path)
    assert found == {1: tmp_path / "01 - One.flac", 2: tmp_path / "02.flac"}


# --- In the file: metaflac's export, kept whole -------------------------------


def test_a_files_track_is_the_logs_word_then_the_patterns(tmp_path: Path) -> None:
    """TASKS R430: "7 Years.flac" is track 1 when the log says so. With no log, a
    name is trusted (None) only where the pattern opens with the track number."""
    seven = tmp_path / "7 Years.flac"
    named = SimpleNamespace(
        tracks=[SimpleNamespace(number=1, filename="Me/Mix/7 Years.flac")]
    )

    def ask(rip_log: object, pattern: str, *files: Path) -> dict[Path, int] | None:
        return tag_preview.track_of_each_file(rip_log, tmp_path, files, pattern)

    for pattern in ("%A/%d/%n", "%A/%d/%t - %n"):
        assert ask(named, pattern, seven) == {seven: 1}, pattern
        # A file the log does not name stays unknown beside one it does.
        assert ask(named, pattern, seven, tmp_path / "02.flac") == {seven: 1}
    # No log, or one that names none of these files, which `rip_files` answers
    # with whatever the folder holds.
    for rip_log, files in ((None, [seven]), (named, [tmp_path / "02.flac"])):
        for pattern in ("%A/%d/%t - %n", "%t", "x/ %t. %n"):
            assert ask(rip_log, pattern, *files) is None, pattern
        # "%t%n" makes track 1 of "7 Years" the file "017 Years".
        for pattern in ("%A/%d/%n", "%t/%n", "%n (%t)", "%t%n", "%t7", ""):
            assert ask(rip_log, pattern, *files) == {}, pattern


def test_the_export_keeps_order_duplicates_and_a_line_break() -> None:
    text = "TITLE=One\nARTIST=A\nARTIST=B\nCOMMENT=line one\nline two\n"
    assert parse_exported_tags(text) == (
        ("TITLE", "One"),
        ("ARTIST", "A"),
        ("ARTIST", "B"),
        ("COMMENT", "line one\nline two"),
    )
    assert parse_exported_tags("no tags here\n") == ()


def test_the_adapter_reads_every_tag_through_metaflac(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`export_tags` asks metaflac for the export and keeps both ARTISTs, which
    `read_tags` folds into one."""
    adapter = MetaflacAdapter()
    asked: list[list[str]] = []

    def run(args: list[str]) -> str:
        asked.append(args)
        return "ARTIST=A\nARTIST=B\n"

    monkeypatch.setattr(adapter, "_run", run)
    assert adapter.export_tags(Path("/x/01.flac")) == (("ARTIST", "A"), ("ARTIST", "B"))
    assert asked == [["--export-tags-to=-", "/x/01.flac"]]
    assert adapter.read_tags(Path("/x/01.flac")) == {"ARTIST": "B"}


# --- The view -----------------------------------------------------------------


def test_the_view_reads_the_files_off_the_gui_thread_and_shows_every_tag(
    qapp: QApplication, process_until: Any
) -> None:
    threads: list[threading.Thread] = []

    def read(path: Path) -> tuple[tuple[str, str], ...]:
        threads.append(threading.current_thread())
        if path.name == "02.flac":
            raise MetaflacError("metaflac exited 1: 02.flac: ERROR: not a FLAC file")
        return (("TITLE", "One"), ("ARTIST", "A\x07B"))

    files = {1: Path("/r/01.flac"), 2: Path("/r/02.flac")}
    view = TagViewDialog("Tags", "PLANNED TEXT", files, read)
    assert READING in view.text() and "PLANNED TEXT" in view.text()
    assert not view.isModal()
    assert process_until(lambda: READING not in view.text())
    assert threads and all(t is not threading.main_thread() for t in threads)
    text = view.text()
    assert "Track 1: 01.flac" in text and "TITLE=One" in text
    # A control character in a tag is shown as an escape, never acted on.
    assert "\x07" not in text and "\\x07" in text
    # The dependency's own sentence, shown as it said it.
    assert "not a FLAC file" in text and "⚠ Could not read it" in text
    assert isinstance(view.findChild(QPlainTextEdit), QPlainTextEdit)
    assert view.findChild(QPlainTextEdit).isReadOnly()
    view.copy_all()
    assert QApplication.clipboard().text() == text
    view.close()


def test_with_no_rip_the_view_says_what_it_will_show(qapp: QApplication) -> None:
    view = TagViewDialog("Tags", "P", {}, lambda _p: ())
    assert NO_RIP_YET in view.text() and view.reading_thread() is None
    view.close()


def test_a_file_with_no_tags_says_so() -> None:
    from platterpus.ui.dialogs.tag_view_dialog import FileTags

    text = render_files([FileTags(1, Path("/r/01.flac"))])
    assert "holds no tags at all" in text


# --- The window: both doors, and only this disc's files -----------------------


@pytest.fixture()
def window(qapp: QApplication) -> Generator[Any]:
    made = _make_window(qapp)
    yield made
    view = getattr(made, "_tag_view", None)
    stop_window_threads(made)
    if view is not None:
        view.close()
    made.deleteLater()


def test_both_right_click_menus_open_the_tag_view(window: Any) -> None:
    window._current_disc_id = "disc-1"
    window._on_mb_release_detail("disc-1", _detail())
    panel_menu = window._disc_info_panel.album_menu()
    texts = [a.text() for a in panel_menu.actions()]
    panel_menu.deleteLater()
    assert ALBUM_TAGS_TEXT in texts
    window._track_table.tags_requested.emit([2])
    view = window._tag_view
    assert view is not None and view.isVisible()
    assert "Track 2:" in view.text() and "Track 1:" not in view.text()
    assert "TITLE=Two" in view.text() and "GENRE=Rock" in view.text()
    assert NO_RIP_YET in view.text()


def test_a_second_request_replaces_the_open_view_not_stacks_another(
    window: Any, qapp: QApplication
) -> None:
    """The owner's window rule (TASKS R348): one of each reading window. Asking
    for other tracks' tags while a view is open closes it and shows the new one,
    so the view on screen is always the one asked for last."""
    from platterpus.ui.dialogs.tag_view_dialog import TagViewDialog

    window._current_disc_id = "disc-1"
    window._on_mb_release_detail("disc-1", _detail())
    window._track_table.tags_requested.emit([1])
    first = window._tag_view
    window._track_table.tags_requested.emit([2])
    qapp.processEvents()
    shown = [
        w
        for w in qapp.topLevelWidgets() + window.findChildren(TagViewDialog)
        if isinstance(w, TagViewDialog) and w.isVisible()
    ]
    assert len({id(w) for w in shown}) == 1, shown
    assert window._tag_view is not first
    assert "Track 2:" in window._tag_view.text()


def test_the_track_lists_menu_has_the_tags_item(qapp: QApplication) -> None:
    """Right-click a row: *Show the tags…* asks for the highlighted tracks, or
    every track when none is highlighted."""
    from platterpus.ui.track_table import TAGS_MENU_TEXT, TrackTable

    table = TrackTable()
    table.set_release(_detail())
    asked: list[object] = []
    table.tags_requested.connect(asked.append)

    def press_tags() -> None:
        menu = table.track_menu()
        assert menu is not None
        items = [a for a in menu.actions() if a.text() == TAGS_MENU_TEXT]
        assert len(items) == 1, [a.text() for a in menu.actions()]
        items[0].trigger()
        menu.deleteLater()

    press_tags()
    assert asked == [[1, 2]]
    table._view.selectRow(1)
    press_tags()
    assert asked[-1] == [2]
    table.deleteLater()


def test_after_a_rip_of_this_disc_its_files_are_read_not_another_discs(
    window: Any, monkeypatch: pytest.MonkeyPatch, process_until: Any, tmp_path: Path
) -> None:
    read: list[Path] = []

    def export(path: Path) -> tuple[tuple[str, str], ...]:
        read.append(path)
        return (("TITLE", "One"),)

    monkeypatch.setattr(window._metaflac, "export_tags", export)
    window._current_disc_id = "disc-1"
    window._on_mb_release_detail("disc-1", _detail())
    window._last_rip_log = SimpleNamespace(
        disc_id="disc-1",
        tracks=[SimpleNamespace(number=1, filename="01 - One.flac")],
    )
    window._last_rip_log_file = tmp_path / "Album.log"
    view = window.open_tag_view([1])
    assert process_until(lambda: READING not in view.text())
    assert read == [tmp_path / "01 - One.flac"]
    assert "Track 1: 01 - One.flac" in view.text()
    view.close()
    # The last rip was of ANOTHER disc: its files are not this disc's tags.
    window._last_rip_log = SimpleNamespace(
        disc_id="disc-OTHER",
        tracks=[SimpleNamespace(number=1, filename="01 - One.flac")],
    )
    other = window.open_tag_view([1])
    assert NO_RIP_YET in other.text() and len(read) == 1


# --- Classical work and movement tags (TASKS R213) ----------------------------


def test_the_classical_tags_are_listed_as_the_flac_will_carry_them() -> None:
    """The tag view lists WORK, MOVEMENTNAME, MOVEMENT, MOVEMENTTOTAL and
    COMPOSER, read off the rip's own `-t`, under Picard's names."""
    from platterpus.classical_tags import ClassicalTags

    tags = ClassicalTags(
        work="Symphony no. 5 in C minor, op. 67",
        movement_name="Allegro con brio",
        movement_number=1,
        movement_total=4,
        composer="Ludwig van Beethoven",
    )
    meta = RipMetadata(tracks=(TrackTag(number=1, title="I", classical=tags),))
    one = dict(tag_preview.planned_tags(meta, "", 1).tracks[1])
    assert {k: one[k] for k in ("WORK", "MOVEMENTNAME", "MOVEMENT", "MOVEMENTTOTAL",
                                "COMPOSER")} == {
        "WORK": "Symphony no. 5 in C minor, op. 67",
        "MOVEMENTNAME": "Allegro con brio",
        "MOVEMENT": "1",
        "MOVEMENTTOTAL": "4",
        "COMPOSER": "Ludwig van Beethoven",
    }  # fmt: skip


def test_the_window_hands_the_releases_work_tags_to_the_rip_and_the_view(
    window: Any,
) -> None:
    """From the stored release to the rip's metadata and the tag view: the work
    tags are MusicBrainz's passthrough, as the ISRC is."""
    from dataclasses import replace

    from platterpus.classical_tags import ClassicalTags

    detail = _detail()
    work = ClassicalTags(
        work="Symphony no. 7 in A major, op. 92",
        movement_name="Allegretto",
        movement_number=2,
        movement_total=4,
        composer="Ludwig van Beethoven",
    )
    detail = replace(
        detail, tracks=(detail.tracks[0], replace(detail.tracks[1], classical=work))
    )
    window._current_disc_id = "disc-1"
    window._on_mb_release_detail("disc-1", detail)
    window._track_table.tags_requested.emit([2])
    text = window._tag_view.text()
    assert "WORK=Symphony no. 7 in A major, op. 92" in text, text
    assert "MOVEMENTNAME=Allegretto" in text and "MOVEMENT=2" in text
    assert "MOVEMENTTOTAL=4" in text and "COMPOSER=Ludwig van Beethoven" in text


def test_the_view_says_whether_lyrics_will_be_looked_up(window: Any) -> None:
    """TASKS R352, viewable via R351: before the rip the view says what the
    Lyrics setting will do; after it, the file's own LYRICS is read back."""
    from dataclasses import replace

    from platterpus import lyrics

    window._current_disc_id = "disc-1"
    window._on_mb_release_detail("disc-1", _detail())
    window._track_table.tags_requested.emit([1])
    assert lyrics.plan_sentence(False, "x") in window._tag_view.text()

    window._config = replace(window._config, fetch_lyrics=True)
    window._track_table.tags_requested.emit([1])
    text = window._tag_view.text()
    assert window._current_release_id  # the floor: the disc is identified
    assert lyrics.plan_sentence(True, window._current_release_id) in text
    assert "LYRICS" in text and "SYNCEDLYRICS" in text


def test_the_lyrics_sentence_follows_the_cover_sentence() -> None:
    plan = tag_preview.TagPlan(album=(("ALBUM", "A"),), tracks={1: (("TITLE", "T"),)})
    text = tag_preview.render_plan(plan, [1], cover="Cover.", lyrics="Lyrics.")
    assert text.endswith("Cover.\n\nLyrics.")
    assert tag_preview.render_plan(plan, [1]).count("Lyrics.") == 0
