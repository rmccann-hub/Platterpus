# SPDX-License-Identifier: GPL-3.0-only
"""TASKS R527: `.43` refuses two tracks whose files would have one name (its US-114).

We asked for it (round 48 lap 10 S18): up to `.42` the second track was written over
the first under a warning, and the rip said it was complete. The log is a real one, of
our own build of `cyanrip@af55cdef` reading a disc image with two tracks called *Intro*;
the second form, met only where the name needs the ISRC a track's own read gives, is
the line of another such log, with a neutral folder.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PySide6.QtWidgets import QApplication
from test_rip_worker import _FakeBackend, _FakeHandle, _params

from platterpus.parsers.cyanrip_log import is_ripper_error_line, parse_cyanrip_log
from platterpus.ripper_exit_class import (
    LINKED_NAME_REFUSED_SENTENCE,
    OVERWRITE_REFUSED_SENTENCE,
    SHARED_NAME_REFUSED_SENTENCE,
    explain_failed_exit,
)
from platterpus.ripper_line_wordings import (
    is_linked_name_refusal,
    is_shared_name_refusal,
    overwrite_refusal,
)
from platterpus.workers.rip_worker import RipWorker

#: A placed build with classed exits: `.43` has no commit of its own to name yet.
_BUILD: Final[str] = "platterpus-fork-g5f1d036"
_LOG: Final[str] = (
    Path(__file__).parent / "fixtures" / "cyanrip_fork_dot43_one_name.log"
).read_text(encoding="utf-8")
_BEFORE: Final[str] = next(
    line for line in _LOG.splitlines() if line.startswith("Tracks 1 and 2 would")
)
_LATER: Final[str] = (
    "/tmp/discs/out/GBAYE0000001.flac is the file of a track ripped before this one; "
    "the rip stops at this track. Put {track} in the naming scheme with -F, so that "
    "each has a name of its own."
)


#: `cyanrip@0f99de9d:src/cyanrip_encode.c:2031`, the third form (round 49 lap 1 S19).
_LINKED: Final[str] = (
    "/tmp/discs/out/2.flac is the file of a track ripped before this one, by a link; "
    "the rip stops at this track. Remove the link, or choose another folder with -D."
)


@pytest.mark.parametrize("line", [_BEFORE, _LATER])
def test_both_forms_are_read_and_are_the_exits_own_reason(line: str) -> None:
    assert is_shared_name_refusal(line) and is_shared_name_refusal(line + "\n")
    assert is_ripper_error_line(line) is True
    assert overwrite_refusal(line) is None
    # Indented (an echoed copy) and a reworded tail are not this line.
    assert not is_shared_name_refusal("  " + line)
    assert not is_shared_name_refusal(line.replace("name of its own", "name"))


@pytest.mark.parametrize("line", [_BEFORE, _LATER])
def test_the_person_is_told_what_to_do_in_our_words(
    qapp: QApplication, tmp_path: Path, line: str
) -> None:
    del qapp
    handle = _FakeHandle(lines=[line], exit_code=64, build_tag=_BUILD)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    hint = worker.failure_hint
    assert hint.startswith(line), hint
    assert SHARED_NAME_REFUSED_SENTENCE in hint
    assert "refused an argument" not in hint
    assert OVERWRITE_REFUSED_SENTENCE not in hint


def test_a_file_that_is_anothers_by_a_link_has_its_own_advice(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Changing a title, the other form's advice, would end nothing here."""
    del qapp
    assert is_linked_name_refusal(_LINKED + "\n")
    assert is_ripper_error_line(_LINKED) is True
    assert not is_shared_name_refusal(_LINKED)
    assert not any(is_linked_name_refusal(x) for x in (_BEFORE, _LATER, " " + _LINKED))
    handle = _FakeHandle(lines=[_LINKED], exit_code=64, build_tag=_BUILD)
    worker = RipWorker(_FakeBackend(handle=handle), _params(tmp_path))
    worker.start_rip()
    assert worker.failure_hint.startswith(_LINKED)
    assert LINKED_NAME_REFUSED_SENTENCE in worker.failure_hint
    assert SHARED_NAME_REFUSED_SENTENCE not in worker.failure_hint
    log = parse_cyanrip_log(_LOG.replace(_BEFORE, _LINKED))
    assert not any("by a link" in str(u) for u in log.unrecognised_lines)


def test_a_real_log_of_the_link_refusal_keeps_its_first_track() -> None:
    """Our own build of `cyanrip@0f99de9d`, its own test's two files joined by a hard
    link: track 1 is whole, and the refusal is a line we know."""
    text = (
        Path(__file__).parent / "fixtures" / "cyanrip_fork_dot43_linked_name.log"
    ).read_text(encoding="utf-8")
    said = [line for line in text.splitlines() if is_linked_name_refusal(line)]
    assert len(said) == 1 and said[0].startswith("/rips/joined/2.flac is the file")
    log = parse_cyanrip_log(text)
    assert [track.number for track in log.tracks] == [1]
    assert log.tracks[0].copy_crc == "77C2791A"
    assert not log.unrecognised_lines


def test_the_sentence_needs_both_the_class_and_the_line() -> None:
    def said(code: int, *, shared: bool) -> str:
        return explain_failed_exit(
            code, _BUILD, we_stopped_it=False, shared_name_refused=shared
        )

    assert said(64, shared=True) == SHARED_NAME_REFUSED_SENTENCE
    assert "refused an argument" in said(64, shared=False)
    assert "disc or the drive failed" in said(74, shared=True)


def test_the_log_of_such_a_rip_has_no_track_and_nothing_unread() -> None:
    result = parse_cyanrip_log(_LOG)
    assert not result.tracks
    assert not any("would both be written" in str(u) for u in result.unrecognised_lines)


@given(st.text(max_size=300))
def test_the_reader_never_raises(text: str) -> None:
    is_shared_name_refusal(text)
    is_linked_name_refusal(f"{text} is the file of a track ripped before this one, by ")
    is_shared_name_refusal(f"Tracks 1 and 2 would both be written to {text}")
