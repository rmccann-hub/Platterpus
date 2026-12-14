"""How many rips a test run made, against how many rip logs its bundle carries.

**Why** (TASKS R355, the owner's list for 0.7.137: *"every rip's log in the
bundle"*, and the fork's round 45 lap 1 S29, our lap 2 S27). The Full
acceptance run of 2026-12-13 made over eighty rip folders, and the session's
album-folder scan kept the newest forty: the app log said *"the album-folder
scan found 80 rip folder(s) and the cap of 40 kept the newest 40"*, and the
bundle carried half the run's rip logs while looking complete. The cap is
raised (``test_session.ALBUM_FOLDER_LIMIT``) and every folder's logs now go in
before any report (``evidence_bundle._collect``); this module is the CHECK that
says whether that held, so a shortfall is a counted line in the bundle and not
something a reader discovers by counting.

**Two independent counts, on purpose** (`CLAUDE.md`: two surfaces answer this
question; do they use the same key?):

* the rips the run MADE, from its own record (:func:`rips_made`): every ``rip``
  step that started an app rip, and every ``cyanrip`` step that ran with a
  ``-D`` folder (a scripted rip), counted by invocation and by folder;
* the rip folders found on disk and the ones whose log the bundle CARRIES
  (:func:`tally_text`, read from the bundle's own verdict on each member).

Neither is derived from the other, so a rip that wrote nothing, a folder the
scan dropped and a log the budget refused each show as a difference. Pure; no
Qt; never raises.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

log = logging.getLogger(__name__)

#: The record's name in the archive's root.
RECORD_NAME: Final[str] = "RIPLOGS.txt"

#: The fact the manifest carries, before the bundle is packed.
FACT_KEY: Final[str] = "rips made by this run (its own record)"

#: A step's source may start with its run-block label: ``[census3] cyanrip …``.
_LABEL: Final[re.Pattern[str]] = re.compile(r"^\[[^\]]{1,64}\]\s+")

#: What a `cyanrip` step's detail holds once it RAN (`runner._job_invocation`):
#: a refused step ran nothing and has no argv line.
_RAN_MARK: Final[str] = "argv: "


@dataclass(frozen=True)
class RipCount:
    """The rips a run made, by its own record."""

    #: ``rip`` steps that started an app rip (each writes one album folder).
    app_rips: int = 0
    #: ``cyanrip`` steps that ran with a ``-D`` folder (scripted rips).
    cyanrip_rips: int = 0
    #: The distinct ``-D`` folders those wrote into.
    cyanrip_folders: int = 0

    @property
    def total(self) -> int:
        """Every rip the run made."""
        return self.app_rips + self.cyanrip_rips

    @property
    def folders(self) -> int:
        """The rip folders those rips should have left: one per app rip, one per
        ``-D`` folder."""
        return self.app_rips + self.cyanrip_folders

    def sentence(self) -> str:
        """``"126 rips: 41 app rips and 85 cyanrip rips into 83 folders"``."""
        return (
            f"{self.total} rip(s): {self.app_rips} app rip(s) and "
            f"{self.cyanrip_rips} cyanrip rip(s) into {self.cyanrip_folders} "
            "folder(s)"
        )


def _verb_and_words(source: str) -> tuple[str, list[str]]:
    """A step's verb and its words, its run-block label taken off."""
    words = _LABEL.sub("", source.strip(), count=1).split()
    return (words[0].lower(), words[1:]) if words else ("", [])


def rips_made(steps: Sequence[object]) -> RipCount:
    """The rips a run's recorded steps made. Never raises.

    ``steps`` are the report's :class:`~platterpus.uiscript.report.StepRecord`
    objects (or anything with ``source``, ``outcome`` and ``detail``). An app
    rip counts when its ``rip`` step PASSED (Start was pressed and a rip began);
    a scripted rip counts when its ``cyanrip`` step ran (its detail carries the
    argv as spawned) with a ``-D`` folder and was not an ``-I`` probe.
    """
    app = scripted = 0
    folders: set[str] = set()
    try:
        for step in steps:
            source = getattr(step, "source", "")
            if not isinstance(source, str):
                continue
            verb, words = _verb_and_words(source)
            outcome = getattr(getattr(step, "outcome", None), "value", "")
            if verb == "rip" and outcome == "pass":
                app += 1
                continue
            if verb != "cyanrip" or "-D" not in words or "-I" in words:
                continue
            detail = getattr(step, "detail", "")
            if not (isinstance(detail, str) and _RAN_MARK in detail):
                continue
            at = words.index("-D")
            if at + 1 >= len(words):
                continue
            scripted += 1
            folders.add(words[at + 1])
    except Exception:  # noqa: BLE001 — a count for a bundle must never raise
        log.exception("could not count the run's rips")
    return RipCount(app, scripted, len(folders))


def _carried(entry_names: Sequence[tuple[str, bool]], head: str) -> bool:
    """Whether a log of the folder archived under ``head`` went in."""
    return any(
        included and name.startswith(head + "/") and name.lower().endswith(".log")
        for name, included in entry_names
    )


def tally_text(
    entries: Sequence[object],
    album_dirs: Sequence[Path],
    rips: RipCount | None,
    *,
    dropped_by_scan: int | None = None,
) -> str:
    """The record: rips made, rip folders found, and the logs carried. Never raises.

    ``entries`` are the bundle's verdicts on every member
    (``evidence_bundle.BundleEntry``: ``name`` and ``included``); ``album_dirs``
    the rip folders the scan passed it, in order. ``rips`` is ``None`` when the
    caller could not read the run's record, which is said, never a zero.
    """
    try:
        from platterpus.evidence_bundle import album_prefixes

        names = [
            (str(getattr(e, "name", "")), bool(getattr(e, "included", False)))
            for e in entries
        ]
        heads = [
            (f"album/{prefix}" if prefix else "album", folder)
            for prefix, folder in album_prefixes(album_dirs)
        ]
        without = [folder for head, folder in heads if not _carried(names, head)]
        carried = len(heads) - len(without)
        lines = [
            "RIP LOGS IN THIS BUNDLE (TASKS R355: every rip's log, counted)",
            "",
            (
                f"Rips this run made, by its own record: {rips.sentence()}; so about "
                f"{rips.folders} rip folder(s) to carry."
                if rips is not None
                else "Rips this run made: NOT DETERMINED (the run's record could "
                "not be read), so there is nothing to count the logs against."
            ),
            f"Rip folders this session's scan found: {len(heads)}"
            + (
                f" ({dropped_by_scan} more dropped by the scan's cap)"
                if dropped_by_scan
                else ""
            )
            + ".",
            f"Of those, carried here with their log: {carried}.",
        ]
        if without:
            lines.append("Found, and carried WITHOUT a log (named in MANIFEST.txt):")
            lines += [f"  {folder}" for folder in without]
        if rips is not None:
            short = rips.folders - carried
            if short > 0:
                lines.append(
                    f"SHORT BY {short}: the run's record names {rips.folders} rip "
                    f"folder(s) and {carried} log(s) are carried. A rip that "
                    "wrote no log, a folder the scan did not find, or a log the "
                    "budget refused each shows here; MANIFEST.txt names every "
                    "member refused and why."
                )
            else:
                lines.append(
                    f"Every rip folder the run's record names has its log here "
                    f"({carried} carried for {rips.folders})."
                )
        return "\n".join(lines) + "\n"
    except Exception as exc:  # noqa: BLE001 — a record for a bundle never raises
        log.exception("could not tally the bundle's rip logs")
        return f"RIP LOGS IN THIS BUNDLE: not determined ({type(exc).__name__}).\n"
