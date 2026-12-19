"""What two of the disc loop's parts check of their rips (TASKS R388).

* ``expect-recordable-disc``: the CD-R part. The last rip's report says
  the drive read a recordable disc (``rip.recordable`` is ``cdr`` or ``cdrw``,
  the fork's ``Recordable:`` line since ``.26``) and carries the
  ``recordable_disc`` note a reader weighing a "not in database" result needs.
  Neither had ever met a real CD-R in an acceptance run (`docs/eac-parity.md`
  E6, *Not covered*).
* ``expect-disc-set``: the new set part (the owner's decision 4 of 2026-12-19,
  *"2 disks in a set, in a row"*). After each set disc's one-track rip it reads
  that FLAC's own tags (``DISCNUMBER``, ``TOTALDISCS`` or ``DISCTOTAL``,
  ``ALBUM``) and keeps them; on the second disc of the pair it grades both:
  each disc's number is its own position in the release, the two differ, both
  carry the release's total, and both carry one album name. On the first disc
  it records what it read and says the next disc completes the check (info).

The graders are pure (:func:`grade_recordable`, :func:`grade_disc_set`); the
handlers wait for the rip's report to settle through the runner's one wait
(``ArtifactVerbsMixin._grade_when_settled``), so nothing blocks the GUI thread.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from platterpus.flac_metadata import read_flac_metadata
from platterpus.parsers.rip_log import RECORDABLE_DISC_STATES
from platterpus.uiscript.artifact_grading import Grade
from platterpus.uiscript.disc_ledger import FILLED, NeedLedger, label_words
from platterpus.uiscript.disc_roles import NEED_SET
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.tag_grading import ripped_masters

if TYPE_CHECKING:
    from platterpus.uiscript.script import Step

#: The report's note a recordable disc raises (`rip_report`, schema v39).
RECORDABLE_NOTE: Final[str] = "recordable_disc"


def grade_recordable(report: Mapping[str, Any]) -> Grade:
    """The rip's report says the drive read a CD-R or CD-RW, and notes it. Pure."""
    rip = report.get("rip")
    state = rip.get("recordable") if isinstance(rip, dict) else None
    issues = report.get("issues")
    noted = any(
        isinstance(issue, dict) and issue.get("code") == RECORDABLE_NOTE
        for issue in (issues if isinstance(issues, list) else [])
    )
    if state not in RECORDABLE_DISC_STATES:
        return Grade(
            False,
            f"the report records `recordable: {state!r}`, not a CD-R or CD-RW, "
            "although the probe of this disc said it was one",
        )
    if not noted:
        return Grade(
            False,
            f"the report records `recordable: {state}` but carries no "
            f"`{RECORDABLE_NOTE}` note for a reader weighing its database results",
        )
    return Grade(
        True,
        f"the report records `recordable: {state}` and its `{RECORDABLE_NOTE}` note",
    )


@dataclass(frozen=True)
class SetRip:
    """One set disc's rip: what MusicBrainz says it is, and what its file says."""

    label: str
    disc_id: str
    #: MusicBrainz's: this disc's position and the release's disc count.
    position: int | None
    total: int | None
    #: The FLAC's own tags ("" when absent).
    album: str
    disc_tag: str
    total_tag: str
    #: Why the tags could not be read, or "".
    problem: str = ""


def read_set_rip(
    label: str,
    disc_id: str,
    position: int | None,
    total: int | None,
    flac: Path | None,
) -> SetRip:
    """Read the tags of one set disc's ripped FLAC. Never raises."""
    if flac is None:
        return SetRip(label, disc_id, position, total, "", "", "", "no FLAC ripped")
    meta = read_flac_metadata(flac)
    if not meta.is_flac or meta.problem:
        why = meta.problem or "not a FLAC file"
        return SetRip(label, disc_id, position, total, "", "", "", why)

    def first(*keys: str) -> str:
        for key in keys:
            values = meta.values(key)
            if values:
                return values[0].strip()
        return ""

    return SetRip(
        label,
        disc_id,
        position,
        total,
        first("ALBUM"),
        first("DISCNUMBER"),
        first("TOTALDISCS", "DISCTOTAL"),
    )


def _number(text: str) -> int | None:
    """``2`` from ``"2"`` or ``"2/4"``; ``None`` when it is no number."""
    head = text.split("/", 1)[0].strip()
    return int(head) if head.isdigit() else None


def _own_breaks(rip: SetRip) -> list[str]:
    """What is wrong with one set disc's own tags, each named with its disc."""
    who = label_words(rip.label)
    if rip.problem:
        return [f"{who}: its tags could not be read ({rip.problem})"]
    broken: list[str] = []
    number = _number(rip.disc_tag)
    if number is None or number != rip.position:
        broken.append(
            f"{who}: DISCNUMBER is {rip.disc_tag!r}, and MusicBrainz says it is "
            f"disc {rip.position}"
        )
    total = _number(rip.total_tag)
    if total is None or total != rip.total:
        broken.append(
            f"{who}: the total is {rip.total_tag!r}, and the release has "
            f"{rip.total} discs"
        )
    if not rip.album:
        broken.append(f"{who}: no ALBUM tag")
    return broken


def grade_set_disc_alone(rip: SetRip) -> Grade:
    """The first disc of a possible pair: its own number, total and album. Pure."""
    said = (
        f"{label_words(rip.label)} is disc {rip.disc_tag or '?'} of "
        f"{rip.total_tag or '?'} ({rip.album or 'no ALBUM tag'!r})"
    )
    broken = _own_breaks(rip)
    if broken:
        return Grade(False, said + "\n" + "\n".join(f"  {b}" for b in broken))
    return Grade(
        True,
        said + ", as MusicBrainz has it; the next disc, if it is another disc of "
        "this set, completes the check",
    )


def grade_disc_set(first: SetRip, second: SetRip) -> Grade:
    """Two discs of one set, as their files carry them. Pure; never raises.

    Each disc's number is its own position in the release and the two differ;
    both carry the release's total; both carry one album name. Every break is
    named with its disc.
    """
    broken = _own_breaks(first) + _own_breaks(second)
    if _number(first.disc_tag) is not None and first.disc_tag == second.disc_tag:
        broken.append(f"both discs carry DISCNUMBER {first.disc_tag!r}")
    if first.album and second.album and first.album != second.album:
        broken.append(f"the album names differ: {first.album!r} and {second.album!r}")
    said = (
        f"{label_words(first.label)} and {label_words(second.label)}: discs "
        f"{first.disc_tag or '?'} and {second.disc_tag or '?'} of "
        f"{first.total_tag or '?'}, album {first.album or second.album or '?'!r}"
    )
    if broken:
        return Grade(False, said + "\n" + "\n".join(f"  {b}" for b in broken))
    return Grade(True, said + ": each disc's number, the total and the album agree")


class DiscPartVerbsMixin:
    """``expect-recordable-disc`` and ``expect-disc-set``."""

    if TYPE_CHECKING:
        _disc_label: str
        _deadline_outcome: Outcome
        _deadline_detail: str

        def _needs_ledger(self) -> NeedLedger: ...

        def _publish_needs(self) -> None: ...

        def _record(
            self,
            step: Step,
            outcome: Outcome,
            detail: str = "",
            *,
            elapsed: float = 0.0,
            artifact: str = "",
            declined_by_size: bool = False,
        ) -> None: ...

        def _rip_album_dir(self, step: Step) -> Path | None: ...

        def _grade_when_settled(
            self,
            step: Step,
            folder: Path,
            grade: Callable[[Path, dict[str, Any]], Grade],
            *,
            grade_unfinished: bool = False,
        ) -> None: ...

    #: Each set disc's rip this run, by its loop label.
    _set_rips: dict[str, SetRip] | None = None

    def _reset_disc_parts(self) -> None:
        """A new run has recorded no set disc's rip."""
        self._set_rips = {}

    def _do_expect_recordable_disc(self, step: Step) -> None:
        folder = self._rip_album_dir(step)
        if folder is None:
            return  # the shared reader recorded the FAIL and said why
        self._grade_when_settled(
            step, folder, lambda _path, report: grade_recordable(report)
        )

    def _do_expect_disc_set(self, step: Step) -> None:
        folder = self._rip_album_dir(step)
        if folder is None:
            return
        ledger = self._needs_ledger()
        label = self._disc_label
        entry = ledger.entry(label) if label else None
        if entry is None or NEED_SET not in entry.fills:
            self._record(
                step,
                Outcome.ERROR,
                "no disc of a set was classified before this step, so there is "
                "nothing to record (`classify-disc` runs first)",
            )
            return
        if self._set_rips is None:
            self._set_rips = {}
        rips = self._set_rips
        facts = entry.facts

        def grade(_path: Path, report: dict[str, Any]) -> Grade:
            masters = ripped_masters(report, folder)
            flac = masters[0][1] if masters else None
            rip = read_set_rip(
                label, facts.disc_id, facts.disc_number, facts.total_discs, flac
            )
            rips[label] = rip
            state = ledger.needs[NEED_SET]
            if state.state == FILLED and state.by[-1:] == (label,):
                partner = rips.get(state.by[0])
                if partner is None:
                    return Grade(
                        False,
                        f"{label_words(state.by[0])} was the first disc of this "
                        "set, and its rip's tags were never recorded",
                    )
                return grade_disc_set(partner, rip)
            return grade_set_disc_alone(rip)

        self._grade_when_settled(step, folder, grade)
