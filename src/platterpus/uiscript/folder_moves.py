# SPDX-License-Identifier: GPL-3.0-only
"""The record of a test's folder that left its place while the test ran (R436).

Pure words and lookups: `run_folder_watch` notices and re-creates the folder,
the report carries these records, and both bundle paths ask :func:`moved_places`
where else the run's files are, so one file to send still holds all of them.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final

from platterpus.folder_watch import DELETED, MOVED

#: The run's own folder: pictures, kernel captures, the transcript, the report.
EVIDENCE: Final[str] = "evidence"
#: Where the run's rips go.
RIPS: Final[str] = "rips"

_NAMES: Final[dict[str, str]] = {
    EVIDENCE: "the folder of this test's pictures and captures",
    RIPS: "the folder of this test's rips",
}


@dataclass
class FolderMove:
    """One folder of a run that was found gone from its place."""

    what: str
    path: str
    state: str
    #: Where it is now, for a folder that was moved; "" otherwise.
    where: str
    noticed_at: str

    @property
    def lost(self) -> bool:
        """Whether what it held is not known to exist any more."""
        return self.state != MOVED

    def sentence(self) -> str:
        """What happened and what it means for the run, in one sentence."""
        name = _NAMES.get(self.what, "a folder of this test")
        if self.state == MOVED:
            return (
                f"{name} was moved while the test ran, from {self.path} to "
                f"{self.where}; the test goes on in a new folder, and the file to "
                "send takes what is in both, so leave it where it is"
            )
        what = (
            "was deleted while the test ran"
            if self.state == DELETED
            else "disappeared while the test ran, and where it went is not determined"
        )
        return (
            f"{name}, {self.path}, {what}; the test goes on in a new folder, and "
            "what the old one held is not in the file to send"
        )

    def as_dict(self) -> dict[str, object]:
        """The shape carried in ``report.json``."""
        return {**asdict(self), "lost": self.lost}


def moved_places(report: object, what: str) -> list[Path]:
    """Where the run's moved folders of kind ``what`` are now, each once.

    Read through ``getattr``: a report that is not one has no moved folder, and
    packing a finished run must never fail over this.
    """
    places: list[Path] = []
    for move in getattr(report, "folder_moves", None) or ():
        where = getattr(move, "where", "")
        if getattr(move, "what", "") == what and where and Path(where) not in places:
            places.append(Path(where))
    return places
