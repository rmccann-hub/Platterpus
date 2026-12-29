# SPDX-License-Identifier: GPL-3.0-only
"""Every ripped file is where Settings said it would be (TASKS R524).

Found by the step this added to the acceptance run, on its first try on a disc image
with ``.42``'s source: a disc of nine tracks or fewer got ``1 - Title.flac`` where every
promise says ``01 - Title``, and two tracks of one name were ripped into one file with
``Rip completed:  yes (2 of 2 tracks)``.

What stands in for the ripper here is ``ripper_path_names.path_names``, whose answers
are held to cyanrip's own compiled code by ``tests/fixtures/ripper_path_names.json``.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from platterpus import naming
from platterpus.adapters import cyanrip_backend, cyanrip_name_lengths
from platterpus.adapters.cyanrip_name_lengths import RipNaming
from platterpus.adapters.cyanrip_shared_names import (
    describe,
    shared_names,
    shared_names_for,
)
from platterpus.adapters.rip_backend import RipError, RipMetadata, TrackTag
from platterpus.config import Config
from platterpus.ripper_path_names import path_names
from platterpus.settings_validation import SEVERITY_WARNING, validate_config
from platterpus.uiscript import prebuilt
from platterpus.uiscript.file_name_verbs import grade_file_names, pattern_problem
from platterpus.uiscript.script import parse

#: Every code a pattern can hold, as the acceptance run's own section uses them.
_EVERY = "%A/%d %Y %y CD %N of %M/%t. %a - %n 100%%"


def _meta(*titles: str, **changed: Any) -> RipMetadata:
    fields: dict[str, Any] = {
        "album_artist": "The Police",
        "album_title": "Outlandos",
        "year": "1978-11-02",
        "tracks": tuple(
            TrackTag(number, title=title, artist="Sting")
            for number, title in enumerate(titles or ("Roxanne", "So Lonely"), 1)
        ),
    }
    return RipMetadata(**(fields | changed))


def _as_ripped(template: str, meta: RipMetadata, number: int, total: int) -> str:
    """The path the ripper gives this track, from the schemes and tags we send."""
    folder, file = cyanrip_backend._path_schemes(
        template, meta, cyanrip_backend._disc_position(meta), total
    )
    tags = dict(cyanrip_name_lengths.tags_of_ripped_tracks(meta, total, ()))[number]
    parts = [n.name for n in path_names(file or "", tags, extension="flac")]
    if folder is not None:
        album = cyanrip_backend._album_level_tags(meta)
        parts = [n.name for n in path_names(folder, album)] + parts
    return "/".join(parts)


# --- the preview and the ripper give one answer --------------------------------

_WORD = st.text(
    st.sampled_from("ab Z9.:<>|?*\\/'é世&-"), min_size=1, max_size=12
).filter(lambda s: s.strip(" ") not in ("", ".", ".."))
_PIECE = st.sampled_from(
    [
        "%A",
        "%a",
        "%d",
        "%n",
        "%t",
        "%y",
        "%Y",
        "%N",
        "%M",
        "%%",
        "x",
        " ",
        ": ",
        "{",
        "/x",
    ]
)


@given(
    pieces=st.lists(_PIECE, min_size=1, max_size=10),
    words=st.tuples(_WORD, _WORD, _WORD, _WORD),
    total=st.integers(1, 99),
    disc=st.sampled_from([(1, 1), (2, 3)]),
)
@example(["%A", "/x", "%t", " ", "%n"], ("A", "B", "C", "D"), 9, (1, 1))
@settings(max_examples=300, deadline=None)
def test_the_preview_is_the_file_the_ripper_makes(
    pieces: list[str],
    words: tuple[str, str, str, str],
    total: int,
    disc: tuple[int, int],
) -> None:
    template = "".join(pieces)
    if "//" in template or not template.strip(" /x") or template.startswith("/"):
        return
    album_artist, album, title, artist = words
    meta = _meta(
        album_artist=album_artist,
        album_title=album,
        tracks=(TrackTag(1, title=title, artist=artist),),
        disc_number=disc[0],
        total_discs=disc[1],
    )
    sample = naming.SampleTrack(
        album_artist=album_artist,
        track_artist=artist,
        album=album,
        title=title,
        track=1,
        track_total=total,
        date=meta.year,
        disc=disc[0],
        disc_total=disc[1],
    )
    preview = naming.render_preview(template, sample)
    if any(not part.strip(". ") for part in preview.removesuffix(".flac").split("/")):
        return  # a name of nothing but dots and spaces: `.28`'s own rules 4 and up
    assert preview == _as_ripped(template, meta, 1, total)


@pytest.mark.parametrize(
    ("total", "scheme"),
    [(1, "0{track}"), (9, "0{track}"), (10, "{track}"), (None, "{track}")],
)
def test_a_short_discs_numbers_get_the_zero_the_ripper_leaves_off(
    total: int | None, scheme: str
) -> None:
    """Not on a disc of ten, whose numbers cyanrip pads, nor on a count nobody knows:
    either would be ``001``."""
    folder, file = cyanrip_backend._path_schemes("%A/%t/%t - %n", _meta(), None, total)
    assert file == f"{scheme} - {{title}}"
    assert folder == "{album_artist}/{track}"


def test_the_rip_itself_is_sent_the_zero() -> None:
    backend = cyanrip_backend.CyanripImpl()
    argv = backend._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="none",
        max_retries=5,
        read_offset_override=0,
        track_template="%A/%d/%t - %n",
        metadata=_meta(),
        disc_track_total=2,
    )
    assert argv[argv.index("-F") + 1] == "0{track} - {title}"


# --- two tracks, one file ------------------------------------------------------


def test_two_tracks_of_one_name_are_refused_before_the_rip() -> None:
    meta = _meta("Intro", "So Lonely", "Intro")
    (shared,) = shared_names("%A/%d/%n", meta, disc_track_total=3)
    assert (shared.name, shared.tracks) == ("Intro.flac", (1, 3))
    assert "Tracks 1 and 3 would both be saved as “Intro.flac”" in shared.message()
    assert "%t" in shared.message()
    # A number in the name, or only one of the two being ripped, is no clash.
    assert shared_names("%A/%d/%t - %n", meta, disc_track_total=3) == ()
    assert shared_names("%A/%d/%n", meta, disc_track_total=3, only_tracks=(1, 2)) == ()


def test_names_that_become_one_on_disk_are_one_name() -> None:
    """``a:b`` and ``a∶b`` are two titles and one file; the spaces at an end go."""
    assert shared_names("%d/%n", _meta("a:b", "a∶b"))[0].tracks == (1, 2)
    assert shared_names("%d/%n", _meta("Intro", "Intro "))[0].tracks == (1, 2)
    assert shared_names("%d/%n", _meta("Intro", "INTRO")) == ()


def test_tracks_without_tags_share_a_name_too() -> None:
    """cyanrip names each *Unknown track*: no row, no title and no tags at all."""
    (shared,) = shared_names("%d/%n", _meta("Roxanne"), disc_track_total=3)
    assert (shared.name, shared.tracks) == ("Unknown track.flac", (2, 3))
    assert shared_names("%d/%n", _meta("", ""))[0].tracks == (1, 2)
    assert shared_names("%d/%n", None, disc_track_total=2)[0].tracks == (1, 2)
    assert shared_names("%d/%n", None, disc_track_total=1) == ()
    assert shared_names("%d/%t", None, disc_track_total=99) == ()


def test_every_shared_name_is_counted() -> None:
    found = shared_names("%d/%n", _meta("a", "a", "b", "b", "c", "c"))
    assert [s.tracks for s in found] == [(1, 2), (3, 4), (5, 6)]
    assert describe(found).endswith("2 more names are shared too.")
    assert describe(found[:2]).endswith("1 more name is shared too.")
    assert describe(()) == ""


def test_no_route_to_the_ripper_can_skip_the_refusal() -> None:
    backend = cyanrip_backend.CyanripImpl()
    with pytest.raises(RipError, match="Tracks 1 and 2 would both be saved"):
        backend._build_rip_argv(
            "/dev/sr0",
            unknown=False,
            cover_art="none",
            max_retries=5,
            read_offset_override=0,
            track_template="%A/%d/%n",
            metadata=_meta("Intro", "Intro"),
            disc_track_total=2,
        )


def test_the_track_table_says_it_before_start(qapp: Any) -> None:
    from test_ui_track_table import _detail

    from platterpus.ui.track_table import TrackTable

    table = TrackTable()
    table.set_release(_detail())
    clash = RipNaming("%A/%d/%n", _meta("Intro", "Intro"), disc_track_total=2)
    ok, message = table.validate(clash)
    assert not ok
    assert message == describe(shared_names_for(clash))
    fine = RipNaming("%A/%d/%t - %n", _meta("Intro", "Intro"), disc_track_total=2)
    assert table.validate(fine) == (True, "")


# --- what Settings says about a pattern ----------------------------------------


@pytest.mark.parametrize(
    ("template", "said"),
    [
        ("%A/%d/%t - %n", ""),
        ("%A/%d/%n", "no track number (%t) in the file name"),
        ("%A/%d %t/%n", "no track number (%t) in the file name"),
        ("%A/%n/%t", "writes “Unknown track” there"),
        ("%A/%t %n/%t", "%t and %n in a folder’s name"),
        ("%A/100%%t/%t", ""),
    ],
)
def test_settings_says_what_a_track_code_will_do(template: str, said: str) -> None:
    issues = [
        issue
        for issue in validate_config(Config(track_template=template))
        if issue.field == "track_template"
    ]
    assert all(issue.severity == SEVERITY_WARNING for issue in issues)
    assert (said in " ".join(issue.message for issue in issues)) if said else not issues


# --- the step's own rule -------------------------------------------------------


def _album(root: Path, template: str, meta: RipMetadata) -> list[tuple[int, Path]]:
    """The files a rip leaves, named by the ripper's rules, one byte each."""
    made = []
    for track in meta.tracks:
        path = root / _as_ripped(template, meta, track.number, len(meta.tracks))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        made.append((track.number, path))
    return made


@pytest.mark.parametrize("template", [_EVERY, "%t - %n", "%A/%d/%t"])
def test_files_where_settings_said_pass(tmp_path: Path, template: str) -> None:
    grade = grade_file_names(_album(tmp_path, template, _meta()), template, _meta())
    assert grade.passed, grade.detail
    assert "2 file(s) where Settings said" in grade.detail


def test_a_file_anywhere_else_fails(tmp_path: Path) -> None:
    files = _album(tmp_path, _EVERY, _meta())
    # The name it has with another pattern, and the right name in another folder.
    for template, meta in (
        ("%A/%d/%t - %n", _meta()),
        (_EVERY, _meta(album_artist="Someone Else")),
    ):
        grade = grade_file_names(files, template, meta)
        assert not grade.passed and not grade.blocked
        assert "Settings promised" in grade.detail
    files[1][1].unlink()
    grade = grade_file_names(files, _EVERY, _meta())
    assert not grade.passed and "track 2 is not on disk" in grade.detail


def test_no_files_and_no_tags_are_failures_not_passes(tmp_path: Path) -> None:
    assert not grade_file_names([], _EVERY, _meta()).passed
    files = _album(tmp_path, _EVERY, _meta())
    grade = grade_file_names(files, _EVERY, _meta(tracks=()))
    assert not grade.passed and "no tags to name it by" in grade.detail


@pytest.mark.parametrize("changed", [{"year": ""}, {"album_title": "x" * 300}])
def test_a_name_nobody_promised_is_blocked_never_a_pass(
    tmp_path: Path, changed: dict[str, Any]
) -> None:
    path = tmp_path / "a.flac"
    path.write_bytes(b"x")
    grade = grade_file_names([(1, path)], _EVERY, _meta(**changed))
    assert grade.blocked and not grade.passed


def test_either_quote_the_ripper_picks_is_the_typed_one(tmp_path: Path) -> None:
    path = tmp_path / "01 say “hi”.flac"
    path.write_bytes(b"x")
    assert grade_file_names([(1, path)], "%t %n", _meta('say "hi"', "b")).passed


@given(
    template=st.text(max_size=30),
    title=st.text(max_size=20),
    number=st.integers(-5, 200),
    where=st.text(max_size=20),
)
@settings(max_examples=200, deadline=None)
def test_the_rule_never_raises(
    template: str, title: str, number: int, where: str
) -> None:
    grade = grade_file_names([(number, Path(where))], template, _meta(title, title))
    assert not grade.passed and grade.detail


# --- the step in a run ---------------------------------------------------------


@pytest.mark.parametrize(
    ("fault", "said"),
    [
        ("", "where Settings said"),
        ("moved", "track 2 is not on disk as 02 - "),
        ("another pattern", "Settings had %A/%t"),
    ],
)
def test_the_step_grades_the_rip_from_its_own_record(
    qapp: Any, process_until: Any, tmp_path: Path, fault: str, said: str
) -> None:
    from test_uiscript_artifact_verbs import _load, _rip, _run

    from platterpus.uiscript.report import Outcome

    win = _rip(tmp_path, _load("overwrite"))
    folder = win._last_rip_log_file.parent
    record = win._post_rip_records[1]
    record.track_template = "%t - %n"
    record.chosen_template = "%t - %n"
    for number, path in enumerate(sorted(folder.glob("*.flac")), 1):
        title = dict((t.number, t.title) for t in record.metadata.tracks)[number]
        path.rename(folder / f"{number:02d} - {title}.flac")
    if fault == "moved":
        next(folder.glob("02*")).rename(folder / "2.flac")
    elif fault:
        record.chosen_template = "%A/%t"
    step = _run(win, qapp, process_until, "expect-file-names")
    assert step.outcome is (Outcome.FAIL if fault else Outcome.PASS), step.detail
    assert said in step.detail


def test_the_pattern_is_the_one_settings_had_for_this_disc() -> None:
    assert pattern_problem("%A/%d/%t", "%A/%d/%t") == ""
    # "Rip to a new folder" numbers the album's folder, and nothing else may differ.
    assert pattern_problem("%A/%d (3)/%t", "%A/%d/%t") == ""
    assert "Settings had %A/%d/%t" in pattern_problem("%d/%t %n", "%A/%d/%t")
    assert "Settings had %A/%d/%t" in pattern_problem("%A (2)/%d/%t", "%A/%d/%t")
    assert "does not say" in pattern_problem("", "%t")
    assert "does not say" in pattern_problem("%t", "")


class _Seen(Exception):
    """Raised where the worker would start: everything recorded is recorded by then."""


@pytest.mark.parametrize("unknown", [False, True])
def test_a_rip_records_the_pattern_it_is_started_with(
    qapp: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unknown: bool
) -> None:
    from test_ui_main_window import _make_window, stop_window_threads

    from platterpus.workers.rip_worker import RipParameters

    win = _make_window(qapp)
    win._config.track_template = "%A/%d/%n"
    win._config.track_template_unknown = "%d/%t"
    record = win._open_post_rip_record()
    monkeypatch.setattr(win, "_rip_metadata_for", lambda _params: _meta("Roxanne"))
    monkeypatch.setattr(
        win._rip_controls, "set_rip_active", lambda _on: (_ for _ in ()).throw(_Seen)
    )
    params = RipParameters(
        drive="/dev/sr0",
        release_id="",
        unknown=unknown,
        output_dir=tmp_path,
        track_template="%A/%d/%n",
    )
    try:
        with pytest.raises(_Seen):
            win._start_rip_worker(params)
    finally:
        stop_window_threads(win)
        win.deleteLater()
    assert record.track_template == "%A/%d/%n"
    assert record.chosen_template == ("%d/%t" if unknown else "%A/%d/%n")


def test_with_no_record_of_the_tags_there_is_nothing_to_expect(
    qapp: Any, process_until: Any, tmp_path: Path
) -> None:
    from test_uiscript_artifact_verbs import _load, _rip, _run

    from platterpus.uiscript.report import Outcome

    win = _rip(tmp_path, _load("overwrite"))
    win._post_rip_records = {}
    step = _run(win, qapp, process_until, "expect-file-names")
    assert step.outcome is Outcome.ERROR and "no record of the tags" in step.detail


# --- the run it is part of -----------------------------------------------------


def _section(letter: str) -> list[Any]:
    text, problem = prebuilt.PREBUILT_BY_NAME["full"].text()
    assert not problem, problem
    assert text.count(f"log --- {letter}. ") == 1
    body = text.split(f"log --- {letter}. ", 1)[1].split("\nlog --- ", 1)[0]
    return [step for step in parse("log " + body) if step.verb]


def _patterns(steps: list[Any]) -> list[str]:
    return [
        " ".join(step.args[1:])
        for step in steps
        if step.verb == "set" and step.args[0] == "track_template"
    ]


def test_one_rip_of_the_run_uses_a_pattern_with_every_code_there_is() -> None:
    steps = _section("H2")
    first, last = _patterns(steps)
    assert set(naming.template_tokens(first)) == set("AadntyYNM") and "%%" in first
    assert last == Config().track_template
    verbs = [step.verb for step in steps]
    # Set before the first rip, graded after each finished one, put back at the end.
    assert verbs.index("set") < verbs.index("rip")
    assert verbs.count("expect-file-names") == verbs.count("expect-rip-complete") == 2
    assert max(i for i, v in enumerate(verbs) if v == "set") > max(
        i for i, v in enumerate(verbs) if v == "expect-file-names"
    )


def test_section_m_can_fail() -> None:
    """It set the shipped pattern over itself, which passes with a ``set`` that does
    nothing."""
    steps = _section("M")
    first, last = _patterns(steps)
    assert first != Config().track_template == last
    assert [s.verb for s in steps].count("expect-refused") == 1


def test_a_folder_that_asks_for_a_title_is_looked_for_where_it_is_made() -> None:
    """The question before an overwrite looked in ``…/title``, which is never made."""
    made: Mapping[str, str] = {
        "%A/%n/%t": "The Police/Unknown track",
        "%A/%t/%n": "The Police/track",
    }
    for template, folder in made.items():
        assert cyanrip_backend.predicted_album_folder(template, _meta()) == folder
