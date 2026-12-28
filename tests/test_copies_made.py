"""Which copies a finished rip has, by name (TASKS R492).

Reviewing 0.7.144 before its release, a reviewer ran a rip with the default settings
and was told that the album's de-emphasised copy was out of date. There was none: the
setting is on for everybody, and it makes something on a disc with pre-emphasis only.
The family is **a list built from what was asked for, read as what was made**.
"""

from __future__ import annotations

import ast
import dataclasses
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import cue_emphasis, derived_extras, disc_image
from platterpus.adapters.transcode import (
    EMBEDS_COVER_ART,
    DerivedFile,
    TranscodeResult,
)
from platterpus.config import Config
from platterpus.copies_made import DEEMPHASISED, IMAGE, copies_of
from platterpus.derived_extras import DeemphasisResult, ExtrasPlan, ExtrasResult
from platterpus.disc_image import DiscImageResult
from platterpus.extra_formats import FORMAT_NAMES, ExtraFormatResult

_PACKAGE = Path(__file__).resolve().parents[1] / "src" / "platterpus"


def _log(*flags: bool | None) -> SimpleNamespace:
    return SimpleNamespace(tracks=[SimpleNamespace(pre_emphasis=f) for f in flags])


_PLAIN = _log(False, False)
_OLD = _log(False, True)
_UNSAID = _log(None)
_KEPT = cue_emphasis.KEPT


def _plan(handling: str = _KEPT, **settings: Any) -> ExtrasPlan:
    """What the real settings plan, so a default that changes is met here."""
    return derived_extras.plan_from_config(Config(**settings), handling)


def test_a_rip_with_the_default_settings_has_no_copies() -> None:
    plan = _plan()
    assert plan.deemphasised_copy, "floor: it is asked for by default"
    assert copies_of("", plan, _PLAIN) == ()


@pytest.mark.parametrize(
    ("handling", "log", "made"),
    [
        (_KEPT, _OLD, (DEEMPHASISED,)),
        (_KEPT, _UNSAID, ()),
        (cue_emphasis.REMOVED, _OLD, ()),
        (cue_emphasis.NOT_DETERMINED, _OLD, ()),
        (_KEPT, None, ()),
    ],
)
def test_before_the_step_has_run_the_disc_decides(
    handling: str, log: object, made: tuple[str, ...]
) -> None:
    assert copies_of("", _plan(handling), log) == made


def _extra(fmt: str, written: int) -> ExtraFormatResult:
    return ExtraFormatResult(fmt, TranscodeResult(transcoded=written))


_ALL_ASKED = dataclasses.replace(_plan(), disc_image="noncompliant", formats=("opus",))


_MADE = TranscodeResult(transcoded=1)
_NO_FFMPEG = TranscodeResult(error="ffmpeg is missing")
_NONE_MADE = TranscodeResult()
_NOTHING_ASKED = ExtrasResult()
_ALL_FAILED = ExtrasResult(
    deemphasis=DeemphasisResult(derived_extras.DEEMPH_FAILED),
    disc_image=DiscImageResult("noncompliant", "refused"),
    formats=(_extra("opus", 0),),
)
_ALL_MADE = ExtrasResult(
    deemphasis=DeemphasisResult(derived_extras.DEEMPH_MADE),
    disc_image=DiscImageResult("noncompliant", disc_image.BUILT),
    formats=(_extra("opus", 2),),
)
#: One track of the de-emphasised copy could not be made, and the other was.
_PART_MADE = ExtrasResult(
    deemphasis=DeemphasisResult(
        derived_extras.DEEMPH_FAILED,
        files=(
            DerivedFile(Path("01.flac"), error="no room"),
            DerivedFile(Path("02.flac")),
        ),
    )
)


@pytest.mark.parametrize(
    ("transcoded", "extras", "names"),
    [
        (None, None, ("MP3", "Opus", IMAGE, DEEMPHASISED)),
        (_NO_FFMPEG, None, ("Opus", IMAGE, DEEMPHASISED)),
        (_MADE, _NOTHING_ASKED, ("MP3",)),
        (_MADE, _ALL_FAILED, ("MP3",)),
        (_NONE_MADE, _ALL_MADE, ("Opus", IMAGE, DEEMPHASISED)),
        (_NONE_MADE, _PART_MADE, (DEEMPHASISED,)),
    ],
)
def test_once_it_has_run_only_what_was_made_counts(
    transcoded: object, extras: object, names: tuple[str, ...]
) -> None:
    """A copy that was refused or failed is not one that is out of date."""
    said = copies_of("mp3", _ALL_ASKED, _OLD, transcoded=transcoded, extras=extras)
    assert said == names


def test_a_copy_that_cannot_hold_a_cover_is_not_old_without_one() -> None:
    """A WAV was called out of date for a cover it could never have (R503). Every
    format is asked, so a new one has to be on one side or the other."""
    plan = dataclasses.replace(_ALL_ASKED, formats=tuple(FORMAT_NAMES))
    every = copies_of("", plan, _OLD)
    assert len(every) == len(FORMAT_NAMES) + 2, "floor: all of them, and the two others"
    kept = copies_of("", plan, _OLD, with_cover=True)
    embeds = [FORMAT_NAMES[fmt] for fmt in FORMAT_NAMES if fmt in EMBEDS_COVER_ART]
    assert kept == (*embeds, DEEMPHASISED) and 0 < len(embeds) < len(FORMAT_NAMES)
    assert copies_of("wav", _plan(), _PLAIN, with_cover=True) == ()


def test_a_format_made_twice_is_named_once() -> None:
    plan = dataclasses.replace(_plan(), formats=("mp3", "aiff"))
    assert copies_of("mp3", plan, _PLAIN) == ("MP3", "AIFF")


@given(
    fmt=st.sampled_from(["", "mp3", "wavpack", "a new one"]),
    formats=st.lists(st.sampled_from(["mp3", "opus", "x"]), max_size=3),
    image=st.sampled_from(["", "noncompliant"]),
    deemphasised=st.booleans(),
    flags=st.lists(st.sampled_from([True, False, None]), max_size=4),
    written=st.none() | st.integers(0, 3),
    ran=st.booleans(),
)
def test_nothing_is_named_that_was_neither_asked_for_nor_made(
    fmt: str,
    formats: list[str],
    image: str,
    deemphasised: bool,
    flags: list[bool | None],
    written: int | None,
    ran: bool,
) -> None:
    plan = ExtrasPlan(
        deemphasised_copy=deemphasised,
        disc_image=image,
        emphasis_handling=_KEPT,
        formats=tuple(formats),
    )
    names = copies_of(
        fmt,
        plan,
        _log(*flags),
        transcoded=None if written is None else TranscodeResult(transcoded=written),
        extras=ExtrasResult() if ran else None,
    )
    assert len(names) == len(set(names))
    if ran:
        assert len(names) == (1 if fmt and written != 0 else 0)
    assert image or IMAGE not in names
    assert (deemphasised and True in flags) or DEEMPHASISED not in names


def test_only_the_step_that_makes_the_copies_reads_what_was_asked() -> None:
    """The sweep: a second place in the window naming copies from the settings a rip
    had would say again what R492 was. ``copies_of`` is the one that may."""
    readers = set()
    for path in sorted((_PACKAGE / "ui").glob("main_window*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.FunctionDef) and any(
                isinstance(inner, ast.Attribute)
                and inner.attr == "deemphasised_copy"
                and isinstance(inner.ctx, ast.Load)
                for inner in ast.walk(node)
            ):
                readers.add(node.name)
    assert readers == {"_start_reextras"}
