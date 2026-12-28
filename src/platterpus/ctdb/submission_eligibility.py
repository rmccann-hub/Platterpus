# SPDX-License-Identifier: GPL-3.0-only
"""Which rips may be sent to CTDB, and in plain words why one may not (TASKS R43).

**The rules** (the owner's acceptance of 2026-12-16, step 2): only a whole disc;
every audio track verified by AccurateRip and none it rejects; never after a CTDB
repair; no read errors; and a CTDB lookup that answered. One more since the owner's
word of 2026-12-28 (TASKS R472): no read that a database chose. Each has a reason:

* **Whole disc, finished.** CTDB keys a disc by its whole table of contents, so a
  partial rip describes a disc that does not exist (``ctdb/verify.py``'s
  ``NOT_WHOLE_DISC``), and a rip that stopped part-way is not the disc either.
* **Every track AccurateRip-verified, none rejected.** A submission is a claim
  that this is the disc's audio, and CTDB counts it toward the entry others are
  judged by. EAC's plugin submitted the reference disc with track 5 read wrong
  (``output_reference/EAC_flac/eac_baseline_police_classics.log:258``, *has been
  submitted*, while AccurateRip had not verified that track), which is the
  mistake this rule exists not to repeat. AccurateRip is the independent
  witness; CTDB cannot vouch for a value we are about to add to it.
* **Never after a repair.** A repaired track's audio came FROM CTDB, so sending
  it back would count CTDB's own data as a second witness. CUETools never
  submits a repair: its repair path does not contact the database
  (``gchudov/cuetools.net@f2ec33486c23:CUETools.Processor/CUESheet.cs:2769-2773``).
* **No read a database chose** (``read_choice.py``, KDD-55). A track read again until
  AccurateRip matched it is right, and it is not one more reading of the disc: the
  answer was known before it was kept. Such a rip was marked fit to send on
  2026-12-27, its track 5 the eleventh re-read. A re-read kept because its reads
  agreed is still a reading, and counts.
* **No read errors.** cdparanoia's ``SKIP`` (gave up on a sector and kept what it
  had) and ``READERR`` (the drive reported an error) mean the read was not sure
  of every sample, whatever AccurateRip said of the track; CUERipper lowers its
  quality figure for each failed sector (``submission_names.quality``).
* **CTDB answered.** The submission's ``maxid`` is the newest entry the lookup
  returned, and the server refuses a client that has not seen the newest
  (``submit2.php:168-171``), so a lookup that failed leaves nothing to build on.
  "Not in the database" is an answer: that disc gets a new entry.

**Read from the rip report, never from a second source.** Every fact here is
already in the report the rip wrote (``rip_report.py``), so the rule reads the
same record a person reads, and the dry run, the report's ``ctdb.submission``
and a sender cannot disagree. A field the report does not carry is "not
determined" and REFUSES: a missing fact is never a pass.

Pure; never raises (property-tested in ``tests/test_ctdb_submission_eligibility.py``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from platterpus.read_choice import read_choices

#: The CTDB verdicts that mean the lookup answered (``ctdb.verify.Verdict``'s values).
ANSWERED: Final[frozenset[str]] = frozenset({"match", "no_match", "not_in_db"})

#: The refusal codes, one per rule, and one for a fact the report does not carry.
NOT_FINISHED: Final[str] = "rip_not_finished"
NOT_WHOLE_DISC: Final[str] = "not_whole_disc"
NO_CTDB_ANSWER: Final[str] = "no_ctdb_answer"
NOT_VERIFIED: Final[str] = "not_accuraterip_verified"
REJECTED: Final[str] = "accuraterip_rejected"
REPAIRED: Final[str] = "repaired_from_ctdb"
READ_ERRORS: Final[str] = "read_errors"
NOT_DETERMINED: Final[str] = "not_determined"
CHOSEN_BY_DATABASE: Final[str] = "read_chosen_by_a_database"
#: Its own code, not ``NOT_DETERMINED``: that one says the rip may not be a finished
#: whole disc, and stops the dry run from building it even for comparison.
CHOICE_NOT_DETERMINED: Final[str] = "read_choice_not_determined"

#: cdparanoia's counters that are errors, not corrections (``SKIP``, ``READERR``).
ERROR_COUNTERS: Final[tuple[str, ...]] = ("SKIP", "READERR")


@dataclass(frozen=True)
class Refusal:
    """One rule a rip fails: its code and the sentence a person reads."""

    code: str
    sentence: str


@dataclass(frozen=True)
class Eligibility:
    """The verdict: eligible when nothing refuses it."""

    refusals: tuple[Refusal, ...]
    failed_sectors: int = 0

    @property
    def eligible(self) -> bool:
        return not self.refusals

    @property
    def reason(self) -> str:
        """One sentence: why not, every rule it fails, or that every rule holds."""
        if not self.refusals:
            return (
                "eligible: a finished whole-disc rip, every track verified by "
                "AccurateRip and none rejected, no read errors, not repaired from "
                "CTDB, no read chosen because a database matched it, and CTDB answered "
                "the lookup"
            )
        return "not eligible: " + "; ".join(r.sentence for r in self.refusals)


def _map(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _count(value: object) -> int:
    return (
        value
        if isinstance(value, int) and not isinstance(value, bool) and value > 0
        else 0
    )


def _tracks_list(numbers: Sequence[int]) -> str:
    listed = ", ".join(str(n) for n in numbers)
    return f"track {listed}" if len(numbers) == 1 else f"tracks {listed}"


def _errors(counts: object) -> int:
    """cdparanoia's skips and read errors in one counter block."""
    block = _map(counts)
    return sum(_count(block.get(name)) for name in ERROR_COUNTERS)


def _finished(report: Mapping[str, object]) -> list[Refusal]:
    outcome = _map(report.get("outcome")).get("status")
    rip = _map(report.get("rip"))
    if outcome is None or rip.get("rip_completed") is None:
        return [
            Refusal(NOT_DETERMINED, "the report does not say whether the rip finished")
        ]
    if outcome != "success" or rip.get("rip_completed") is not True:
        return [Refusal(NOT_FINISHED, f"the rip did not finish ({outcome})")]
    done, total = rip.get("rip_completed_tracks"), rip.get("rip_completed_total")
    if isinstance(done, int) and isinstance(total, int) and done < total:
        return [
            Refusal(NOT_WHOLE_DISC, f"the rip read {done} of the disc's {total} tracks")
        ]
    return []


def _ctdb(report: Mapping[str, object]) -> list[Refusal]:
    block = report.get("ctdb")
    if not isinstance(block, Mapping):
        return [Refusal(NO_CTDB_ANSWER, "the CTDB check did not run on this rip")]
    verdict = block.get("verdict")
    refusals: list[Refusal] = []
    if verdict == "not_whole_disc":
        refusals.append(
            Refusal(NOT_WHOLE_DISC, "CTDB checks whole discs, and this rip is not one")
        )
    elif verdict not in ANSWERED:
        refusals.append(
            Refusal(NO_CTDB_ANSWER, f"the CTDB lookup gave no answer ({verdict})")
        )
    repair = _map(block.get("repair"))
    if repair.get("status") == "repaired" or block.get("after_repair") is not None:
        refusals.append(
            Refusal(
                REPAIRED,
                "a track was repaired from CTDB, and CTDB's own data is never sent back",
            )
        )
    return refusals


def _tracks(report: Mapping[str, object]) -> tuple[list[Refusal], int]:
    tracks = report.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        return [Refusal(NOT_DETERMINED, "the report lists no tracks")], 0
    unverified: list[int] = []
    rejected: list[int] = []
    erroring: list[int] = []
    repaired: list[int] = []
    failed = 0
    for index, entry in enumerate(tracks, start=1):
        track = _map(entry)
        raw = track.get("number")
        number = raw if isinstance(raw, int) and not isinstance(raw, bool) else index
        if track.get("data_crc32") is not None:
            continue  # a data track: AccurateRip and CTDB judge audio only
        if track.get("accuraterip_verified") is not True:
            unverified.append(number)
        if track.get("accuraterip_contradiction"):
            rejected.append(number)
        errors = _errors(track.get("paranoia_counts"))
        if errors or track.get("unreadable_on_this_drive") is not None:
            erroring.append(number)
            failed += errors
        if _map(track.get("record")).get("repaired") is True:
            repaired.append(number)
    refusals: list[Refusal] = []
    if rejected:
        refusals.append(
            Refusal(REJECTED, f"AccurateRip rejects {_tracks_list(rejected)}")
        )
    rest = [n for n in unverified if n not in rejected]
    if rest:
        refusals.append(
            Refusal(NOT_VERIFIED, f"AccurateRip has not verified {_tracks_list(rest)}")
        )
    if erroring:
        refusals.append(
            Refusal(
                READ_ERRORS,
                f"cdparanoia counted skips or read errors on {_tracks_list(erroring)}",
            )
        )
    if repaired:
        refusals.append(
            Refusal(REPAIRED, f"{_tracks_list(repaired)} repaired from CTDB")
        )
    return refusals, failed


def _choices(report: Mapping[str, object]) -> list[Refusal]:
    """Reads a database chose, and reads the report does not say it of."""
    choices = read_choices(report)
    refusals: list[Refusal] = []
    if choices.chosen:
        refusals.append(
            Refusal(
                CHOSEN_BY_DATABASE,
                f"the read of {_tracks_list(choices.chosen)} was kept because a "
                "database matched it, so it is no new evidence for one",
            )
        )
    if choices.unknown:
        refusals.append(
            Refusal(
                CHOICE_NOT_DETERMINED,
                f"the report does not say how the read of {_tracks_list(choices.unknown)}"
                " was chosen",
            )
        )
    return refusals


def submission_eligibility(report: object) -> Eligibility:
    """Whether the rip ``report`` describes may be sent to CTDB, and why not.

    ``report`` is the rip report as a mapping (``rip_report.build_report``'s
    value, or the JSON read back). Never raises: anything that is not a report is
    "not determined", and refused.
    """
    try:
        if not isinstance(report, Mapping):
            return Eligibility(
                (Refusal(NOT_DETERMINED, "there is no rip report to read"),)
            )
        refusals = _finished(report) + _ctdb(report)
        per_track, failed = _tracks(report)
        refusals += per_track + _choices(report)
        disc_errors = _errors(report.get("paranoia_counts"))
        securing = _errors(
            _map(report.get("outcome")).get("securing_pass_paranoia_counts")
        )
        if (disc_errors or securing) and not any(
            r.code == READ_ERRORS for r in refusals
        ):
            refusals.append(
                Refusal(
                    READ_ERRORS,
                    "cdparanoia counted skips or read errors during the rip",
                )
            )
        failed = max(failed, disc_errors)
        unique: list[Refusal] = []
        for refusal in refusals:
            if refusal not in unique and not (
                refusal.code == REPAIRED and any(u.code == REPAIRED for u in unique)
            ):
                unique.append(refusal)
        return Eligibility(tuple(unique), failed_sectors=failed)
    except Exception:  # noqa: BLE001 — a rule that cannot be read refuses, never raises
        return Eligibility((Refusal(NOT_DETERMINED, "the report could not be read"),))
