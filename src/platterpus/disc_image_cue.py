# SPDX-License-Identifier: GPL-3.0-only
"""The single-file cue sheet of a whole-disc image, made from the rip's own cue.

**What a whole-disc image is** (TASKS R201). One FLAC holding the whole disc's
audio end to end, with a cue sheet that says where each track starts inside it.
EAC calls this "Single WAV file"; CUETools, dBpoweramp, XLD and the rest offer
it too. It is the archive layout many people keep, and it is DERIVED: the kept
per-track FLACs, joined sample for sample, are the image (Critical rule #4).
There is no second read of the disc.

**Why the cue is made from cyanrip's cue, not written from scratch.** cyanrip
already writes a per-track cue for the rip, in the *gaps appended* layout (EAC's
"noncompliant" style): track N+1's pre-gap is the end of track N's file, so its
``INDEX 00`` sits inside track N's ``FILE``. That cue already carries every fact
the image's cue needs and that we would otherwise have to re-derive and could
get wrong: the disc's ``REM`` lines, ``CATALOG``, ``PERFORMER``/``TITLE``,
each track's ``ISRC``, ``FLAGS PRE``, ``INDEX 00``/``INDEX 01`` and the fork's
``REM PREGAP_UNDECIDED`` (``cyanrip@platterpus-fork:src/cue_writer.c``,
``cyanrip_cue_start`` and ``cyanrip_cue_track``). Because the gaps are already
*inside* the files, joining the files in order puts every index exactly where
the cue says, once each index is moved by the length of the files before it.

So the conversion is mechanical, the one CUETools does between cue styles:

* every ``FILE`` line goes, and one ``FILE "<image>" WAVE`` takes the first
  one's place;
* every ``INDEX`` time becomes its time inside its own file **plus the frames of
  every file before that one**;
* every other line is kept byte for byte.

**Sample-exact, or refused.** A cue counts in CD frames (1/75 s, 588 samples), so
every file must be a whole number of frames; one that is not cannot be placed
exactly and the cue is refused with that reason, never rounded. The same for an
``INDEX`` that falls outside its own file, a ``FILE`` the image does not hold, a
non-audio ``FILE`` (an Enhanced CD's data track: not built yet, said plainly),
and indexes that go backwards.

**The cue style the user chooses** (Settings, off by default): the image with a
separate ``.cue`` beside it, the cue sheet inside the image (the ``CUESHEET``
tag foobar2000, CUETools and most players read), or both. The per-track cue
cyanrip wrote stays in the album folder either way. See :data:`CUE_STYLES`.

Pure: text and numbers in, text out. No filesystem, no subprocess, no Qt.
**Never raises** (a cue is external input; property-tested).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from platterpus.safe_int import int_or_none

#: CD frames per second and samples per frame (Red Book): a cue's unit.
FRAMES_PER_SECOND: Final[int] = 75
SAMPLES_PER_FRAME: Final[int] = 588

#: The Settings value meaning "no image" (the default). A word, not an empty
#: string, so a test script can `set disc_image off` (a script cannot write "").
STYLE_OFF: Final[str] = "off"
#: A separate ``.cue`` beside the image.
STYLE_SEPARATE: Final[str] = "separate"
#: The cue sheet inside the image, as its ``CUESHEET`` tag.
STYLE_EMBEDDED: Final[str] = "embedded"
#: Both: the separate file and the tag.
STYLE_BOTH: Final[str] = "both"
#: Every value ``Config.disc_image`` may hold, the off value first.
CUE_STYLES: Final[tuple[str, ...]] = (
    STYLE_OFF,
    STYLE_SEPARATE,
    STYLE_EMBEDDED,
    STYLE_BOTH,
)

# One line each, every quantifier bounded by the line itself and anchored, so
# none can backtrack (tests/test_regex_bounded_time.py times them).
# FILE "<name>" <TYPE>: the name is every character up to the LAST quote.
_FILE: Final[re.Pattern[str]] = re.compile(
    r'^[ \t]*FILE[ \t]+"(?P<name>[^"\r\n]*)"[ \t]+(?P<type>[A-Za-z0-9]{1,16})[ \t]*$'
)
# INDEX nn MM:SS:FF, keeping the indent so the rewritten line reads the same.
_INDEX: Final[re.Pattern[str]] = re.compile(
    r"^(?P<indent>[ \t]*)INDEX[ \t]+(?P<number>[0-9]{1,2})[ \t]+"
    r"(?P<mm>[0-9]{1,4}):(?P<ss>[0-9]{2}):(?P<ff>[0-9]{2})[ \t]*$"
)
_TRACK: Final[re.Pattern[str]] = re.compile(
    r"^[ \t]*TRACK[ \t]+(?P<number>[0-9]{1,2})[ \t]+(?P<type>[A-Za-z0-9/]{1,16})"
)


@dataclass(frozen=True)
class ImageFile:
    """One kept track file as the image holds it: its name and its frames."""

    #: The name exactly as cyanrip's cue writes it (the file's own name).
    name: str
    #: Its length in samples per channel, as the FLAC says.
    samples: int


@dataclass(frozen=True)
class SingleFileCue:
    """A single-file cue for the image, or why one could not be made."""

    #: The cue sheet's text; ``""`` when :attr:`reason` says why not.
    text: str = ""
    #: Why no cue was made, in a sentence; ``""`` when :attr:`text` is set.
    reason: str = ""
    #: Each track's ``INDEX 01`` in image frames, by track number.
    index01: tuple[tuple[int, int], ...] = ()
    #: The image's whole length in frames.
    total_frames: int = 0

    @property
    def ok(self) -> bool:
        return bool(self.text) and not self.reason


def frames_to_time(frames: int) -> str:
    """CD frames as a cue's ``MM:SS:FF``; minutes unbounded (an image may pass 99)."""
    frames = max(0, frames)
    seconds, ff = divmod(frames, FRAMES_PER_SECOND)
    minutes, ss = divmod(seconds, 60)
    return f"{minutes:02d}:{ss:02d}:{ff:02d}"


def cue_safe_name(name: str) -> str:
    """``name`` as a cue ``FILE`` value: a cue cannot escape a quote or a newline.

    The same substitution cyanrip's ``cue_str`` makes (a ``"`` becomes ``'``,
    a line break a space), so the line stays one quoted value.
    """
    return name.replace('"', "'").replace("\r", " ").replace("\n", " ")


def _refuse(reason: str) -> SingleFileCue:
    return SingleFileCue(reason=reason)


def single_file_cue(
    cue_text: str, files: Sequence[ImageFile], image_name: str
) -> SingleFileCue:
    """The single-file cue of the image made of ``files`` joined in order.

    ``cue_text`` is cyanrip's per-track cue for the rip; ``files`` the kept FLACs
    in the order the image joins them, which must be the order the cue names
    them. Never raises; every refusal names its reason.
    """
    try:
        return _convert(cue_text, files, image_name)
    except (TypeError, ValueError, AttributeError) as exc:  # a malformed input
        return _refuse(f"the cue could not be read ({type(exc).__name__})")


def _file_offsets(files: Sequence[ImageFile]) -> dict[str, tuple[int, int]] | str:
    """Each file's (first frame in the image, length in frames), or a refusal."""
    offsets: dict[str, tuple[int, int]] = {}
    position = 0
    for item in files:
        if item.samples <= 0:
            return f"{item.name} holds no audio"
        frames, spare = divmod(item.samples, SAMPLES_PER_FRAME)
        if spare:
            return (
                f"{item.name} is not a whole number of CD frames ({item.samples} "
                f"samples, {spare} past frame {frames}), so the cue cannot place "
                "the tracks after it exactly"
            )
        if item.name in offsets:
            return f"{item.name} is named twice"
        offsets[item.name] = (position, frames)
        position += frames
    return offsets


def _convert(
    cue_text: str, files: Sequence[ImageFile], image_name: str
) -> SingleFileCue:
    if not files:
        return _refuse("no track files to join")
    if not cue_text.strip():
        return _refuse("the rip's cue sheet is empty")
    offsets = _file_offsets(files)
    if isinstance(offsets, str):
        return _refuse(offsets)
    expected_order = [item.name for item in files]
    seen_order: list[str] = []
    out: list[str] = []
    current: tuple[int, int] | None = None
    track: int | None = None
    index01: dict[int, int] = {}
    last_index = -1
    for line in cue_text.splitlines():
        file_match = _FILE.match(line)
        if file_match:
            name = file_match["name"]
            if file_match["type"].upper() != "WAVE":
                return _refuse(
                    f"the disc has a non-audio track ({name}, {file_match['type']}); "
                    "an image of an Enhanced CD's audio is not built yet"
                )
            if name not in offsets:
                return _refuse(f"the cue names {name}, which the image does not hold")
            position = len(seen_order)
            if position >= len(expected_order) or expected_order[position] != name:
                return _refuse(
                    f"the cue names {name} in a different order from the image's files"
                )
            if not seen_order:
                out.append(f'FILE "{cue_safe_name(image_name)}" WAVE')
            seen_order.append(name)
            current = offsets[name]
            continue
        track_match = _TRACK.match(line)
        if track_match:
            track = int_or_none(track_match["number"], field="image cue TRACK")
        index_match = _INDEX.match(line)
        if index_match:
            if current is None:
                return _refuse("the cue has an INDEX before any FILE")
            first, length = current
            mm = int_or_none(index_match["mm"], field="image cue INDEX minutes")
            ss = int_or_none(index_match["ss"], field="image cue INDEX seconds")
            ff = int_or_none(index_match["ff"], field="image cue INDEX frames")
            if mm is None or ss is None or ff is None or ss >= 60:
                return _refuse(f"the cue has an unreadable INDEX: {line.strip()}")
            if ff >= FRAMES_PER_SECOND:
                return _refuse(f"the cue has an unreadable INDEX: {line.strip()}")
            inside = (mm * 60 + ss) * FRAMES_PER_SECOND + ff
            number = int_or_none(index_match["number"], field="image cue INDEX")
            # An INDEX 00 AT its file's end is a zero-length pre-gap: earlier
            # builds wrote one (cue_writer.c's own comment on the invariant), and
            # in the image it is the next file's first frame, which exists.
            # Anything further is not in the file at all.
            if inside > length or (inside == length and number != 0):
                return _refuse(
                    f"an INDEX ({line.strip()}) falls past the end of its file "
                    f"({length} frames)"
                )
            absolute = first + inside
            if absolute < last_index:
                return _refuse(f"the cue's indexes go backwards at {line.strip()}")
            last_index = absolute
            if number == 1 and track is not None:
                index01[track] = absolute
            out.append(
                f"{index_match['indent']}INDEX {index_match['number']} "
                f"{frames_to_time(absolute)}"
            )
            continue
        out.append(line)
    if seen_order != expected_order:
        return _refuse(
            "the cue names the files in a different order or set from the "
            f"image ({len(seen_order)} named, {len(expected_order)} joined)"
        )
    if not index01:
        return _refuse("the cue has no track starts (INDEX 01)")
    total = sum(length for _first, length in offsets.values())
    return SingleFileCue(
        text="\n".join(out) + "\n",
        index01=tuple(sorted(index01.items())),
        total_frames=total,
    )


def disagreements_with_log(
    index01: Sequence[tuple[int, int]], start_sectors: Sequence[tuple[int, int]]
) -> tuple[int, ...]:
    """Tracks whose image start is not where the rip log's TOC puts it.

    ``start_sectors`` is each track's ``Start LSN`` from the rip log. The image
    puts track N at the frames of the files before it; on a gaps-appended rip
    that is ``Start LSN(N) - Start LSN(first)``. A track the log gives no start
    for is not compared (never a disagreement for something unread).
    """
    starts = dict(start_sectors)
    if not index01 or not starts:
        return ()
    first_track, first_frame = index01[0]
    base = starts.get(first_track)
    if base is None:
        return ()
    return tuple(
        track
        for track, frame in index01
        if track in starts and (starts[track] - base) != (frame - first_frame)
    )
