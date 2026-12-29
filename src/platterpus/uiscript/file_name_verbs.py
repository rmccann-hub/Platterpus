# SPDX-License-Identifier: GPL-3.0-only
"""``expect-file-names``: is each ripped file where Settings said it would be? (R524)

**The gap.** Every rip a test run made was named by the shipped naming pattern. The one
step about patterns set the pattern it already had, which cannot fail. So no drive had
shown that a pattern of a person's own puts the files where the preview in Settings says.

**What is compared.** The preview (:func:`platterpus.naming.render_preview`) with the
tags the rip was handed, against the folders and the name each file really has. The
ripper makes the real names, from a scheme we translate the pattern into, so the two
answers are made by different code and either can be wrong.

The rule is :func:`grade_file_names`, which is pure but for asking whether a file is
there. The verb finds the rip, as the other ``expect-`` steps do.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from platterpus import naming
from platterpus.inbound_text import screen_line
from platterpus.uiscript import tag_grading
from platterpus.uiscript.artifact_grading import Grade
from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.adapters.rip_backend import RipMetadata, TrackTag
    from platterpus.ui.post_rip_record import PostRipRecord
    from platterpus.uiscript.script import Step

#: The two look-alikes the ripper writes for a ``"``. Which one cannot be predicted
#: (`naming._VALUE_SANITISE`), so both read as the character that was typed.
_QUOTES: Final[dict[int, str]] = {0x201C: '"', 0x201D: '"'}


def _sample(metadata: RipMetadata, track: TrackTag) -> naming.SampleTrack:
    """This track, in the shape the preview takes."""
    return naming.SampleTrack(
        album_artist=metadata.album_artist,
        track_artist=track.artist,
        album=metadata.album_title,
        title=track.title,
        track=track.number,
        track_total=len(metadata.tracks),
        date=metadata.year,
        disc=metadata.disc_number,
        disc_total=metadata.total_discs,
    )


def grade_file_names(
    masters: Sequence[tuple[int, Path]], template: str, metadata: RipMetadata
) -> Grade:
    """Every file in ``masters`` is where ``template``'s preview puts it.

    The file's own folders are compared too, as many as the pattern makes: an album put
    under the wrong artist has files with the right names. ``blocked`` where the preview
    promises nothing: a tag the pattern uses is empty (the ripper then writes the tag's
    name), or a name is over 255 bytes (the ripper cuts it, TASKS R88). Never raises.
    """
    if not masters:
        return Grade(False, "the rip's record names no file, so there is none to find")
    tracks: Mapping[int, TrackTag] = {track.number: track for track in metadata.tracks}
    problems: list[str] = []
    example = ""
    for number, path in masters:
        track = tracks.get(number)
        if track is None:
            problems.append(f"track {number} was ripped and has no tags to name it by")
            continue
        sample = _sample(metadata, track)
        for token in naming.template_tokens(template):
            if token in "AadntyYNM" and not sample.value_for(token):
                return Grade(
                    False,
                    f"track {number} has nothing for %{token}, which this naming "
                    "pattern uses, so there is no promised name to compare",
                    blocked=True,
                )
        promised = naming.render_preview(template, sample).split("/")
        if any(naming.name_bytes_on_disk(p) > naming.NAME_MAX_BYTES for p in promised):
            return Grade(
                False,
                f"track {number}'s name is over {naming.NAME_MAX_BYTES} bytes, which "
                "the ripper cuts, so there is no promised name to compare",
                blocked=True,
            )
        made = list(path.parts[-len(promised) :])
        if not _is_file(path):
            problems.append(f"track {number} is not on disk as {_said(made)}")
        elif [_folded(p) for p in made] != [_folded(p) for p in promised]:
            problems.append(
                f"track {number} is at {_said(made)}, and Settings promised "
                f"{_said(promised)}"
            )
        example = example or _said(made)
    if problems:
        return Grade(False, "; ".join(problems))
    return Grade(True, f"{len(masters)} file(s) where Settings said, such as {example}")


def pattern_problem(used: str, chosen: str) -> str:
    """Why the pattern a rip was started with is not the one in Settings; "" if it is.

    Both as the rip's record kept them at Start (``PostRipRecord``). *Rip to a new
    folder* adds `` (2)`` to the album's folder, and that is still the person's choice.
    """
    from platterpus.ui.main_window_helpers import suffix_album_folder_template

    if not chosen or not used:
        return "the rip's record does not say which naming pattern it was started with"
    if used == chosen or any(
        used == suffix_album_folder_template(chosen, n) for n in range(2, 1000)
    ):
        return ""
    return (
        f"the rip was started with the naming pattern {screen_line(used).text}, and "
        f"Settings had {screen_line(chosen).text}"
    )


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def _folded(name: str) -> str:
    return name.translate(_QUOTES)


def _said(parts: Sequence[str]) -> str:
    """A path for the transcript, with nothing in it that could start a line."""
    return screen_line("/".join(parts)).text


class FileNameVerbsMixin:
    """The one verb. What it finds the rip with is ``ArtifactVerbsMixin``'s."""

    if TYPE_CHECKING:
        _window: QWidget

        def _record(self, step: Step, outcome: Outcome, detail: str = "") -> None: ...

        def _rip_album_dir(self, step: Step) -> Path | None: ...

        def _record_of(self, folder: Path) -> PostRipRecord | None: ...

        def _grade_when_settled(
            self,
            step: Step,
            folder: Path,
            grade: Callable[[Path, dict[str, Any]], Grade],
        ) -> None: ...

    def _do_expect_file_names(self, step: Step) -> None:
        """Each ripped FLAC is in the folders, and has the name, its pattern promises."""
        folder = self._rip_album_dir(step)
        if folder is None:
            return  # the shared reader recorded the FAIL and said why
        record = self._record_of(folder)
        metadata = record.metadata if record is not None else None
        if record is None or metadata is None:
            self._record(
                step,
                Outcome.ERROR,
                f"no record of the tags the rip in {folder.name} was handed, so there "
                "is no name to expect",
            )
            return
        used = record.track_template
        wrong = pattern_problem(used, record.chosen_template)

        def grade(_path: Path, report: dict[str, Any]) -> Grade:
            if wrong:
                return Grade(False, wrong)
            masters = tag_grading.ripped_masters(report, folder)
            return grade_file_names(masters, used, metadata)

        self._grade_when_settled(step, folder, grade)
