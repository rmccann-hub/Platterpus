# SPDX-License-Identifier: GPL-3.0-only
"""TASKS R527: a file is found by its real name, whatever its log writes for it.

From `.43` cyanrip's log writes the nine characters that change the order text is shown
in as codes (`cyanrip@af55cdef:src/log_escape.c`), so that a title cannot make a line of
the log read as something else. The file on the disk keeps the character.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import inbound_text
from platterpus.inbound_text import ripper_name
from platterpus.parsers.cyanrip_final_tags import (
    FinalTags,
    read_final_tags_failure,
    read_final_tags_left,
)
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.written_whole import paths_of

_LOG: Final[str] = (
    Path(__file__).parent / "fixtures" / "cyanrip_fork_dot43_filled_in.log"
).read_text(encoding="utf-8")
_FILE: Final[str] = "/tmp/discs/out_places_168/2.pcm"


@pytest.mark.parametrize(
    "code",
    [0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069],
)
def test_each_of_the_nine_is_read_back(code: int) -> None:
    assert ripper_name(f"a <U+{code:04X}>b.flac") == f"a {chr(code)}b.flac"


@pytest.mark.parametrize(
    "printed",
    [
        "a<U+000A>b.flac",  # a line break: never put back into a name of ours
        "a<U+0085>b.flac",
        "a<U+2028>b.flac",
        "a<U+200F>b.flac",  # the plain right-to-left mark, which cyanrip leaves alone
        "a<0x85>b.flac",
        "a<U+202F>b.flac",
        "a<U+202b>b.flac",
        "a <b> c.flac",
    ],
)
def test_nothing_else_in_brackets_is_touched(printed: str) -> None:
    assert ripper_name(printed) == printed


@given(st.text(max_size=200))
def test_a_name_never_gains_a_line_and_the_reader_never_raises(name: str) -> None:
    assert len(ripper_name(name).splitlines()) == len(name.splitlines())


@pytest.mark.parametrize("read", [read_final_tags_failure, read_final_tags_left])
def test_a_file_whose_tags_failed_is_named_as_it_is_on_the_disk(
    read: Callable[[object], FinalTags],
) -> None:
    """`.43`'s two lines about a finished file's tags, `src/cyanrip_encode.c`."""
    failed = read is read_final_tags_failure
    line = (
        "Unable to write /m/<U+202E>2.flac again with its final tags: No space left "
        "on device; it may not be whole"
        if failed
        else "Not written again with its final tags: /m/<U+202E>2.flac (no longer there)"
    )
    tags = read(line)
    (row,) = tags.failures if failed else tags.left
    assert row.path == inbound_text.screen_line("/m/\u202e2.flac").text
    assert "<U+" not in row.path


def test_the_tracks_file_and_its_failure_are_one_name() -> None:
    """The two are compared, to say which track a damaged file belongs to."""
    coded, real = (
        "/tmp/discs/<U+202B>שלום<U+202C>.pcm",
        "/tmp/discs/\u202bשלום\u202c.pcm",
    )
    text = _LOG.replace(_FILE, coded)
    assert coded in text, "floor"
    text = text.replace(
        "Output folder:  /tmp/discs/", "Output folder:  /tmp/<U+202B>d/"
    )
    before, footer, after = text.partition("Encoder errors:")
    line, _, rest = after.partition("\n")
    text = f"{before}{footer}{line}\n    not written whole: {coded}\n{rest}"
    result = parse_cyanrip_log(text)
    assert [track.filename for track in result.tracks] == [real]
    assert paths_of(result) == (real,)
    assert result.output_folders == ("/tmp/\u202bd/out_places_168",)
