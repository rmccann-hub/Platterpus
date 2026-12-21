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
scan dropped and a log the budget refused each show as a difference.

**And a count names its rips** (TASKS R363, the owner, 2026-12-16: *"some
effort goes into finding logs or files you expect but cannot find"*). The Full
acceptance run of 2026-12-14 said *"SHORT BY 2"* and nothing else, so finding
WHICH two rips took a reader an hour with the report and the folder list. A
count nobody can act on is a finding withheld. :func:`rips_without_log` now
names each rip that left no log of its own, by script line, with the album
title or ``-D`` folder the step used and what is known: no folder found on
disk, a folder found without a log, or a log the bundle refused.

**And a rip owes what the overwrite prompt's answer left it** (TASKS R401):
a Cancel no folder, a Replace into an earlier rip's folder none of its own,
read from the run's record by ``overwrite_answers.py`` and named as by design.

Pure; no Qt; never raises.
"""

from __future__ import annotations

import ast
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Final

from platterpus import chase_log_tally, overwrite_answers
from platterpus.chase_log_tally import ChaseCount
from platterpus.naming import SUBSTITUTION_SOURCES
from platterpus.overwrite_answers import CANCELLED, REPLACED
from platterpus.sibling_names import SECURING_PASS_LOG_SUFFIX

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

#: What the ``album`` verb records when it sets the title
#: (``runner._set_album_field``: ``f"{label} set to {value!r}"``). The value is
#: a Python ``repr``, read back with ``ast.literal_eval``.
_TITLE_SET: Final[re.Pattern[str]] = re.compile(r"^album title set to (?P<q>.+)$")

#: Verbs after which the title on screen is no longer the one the last
#: ``album`` step set: each loads a release (and its own title) afresh.
_TITLE_RESET_VERBS: Final[frozenset[str]] = frozenset({"pick-release", "swap-disc"})

#: The suffix a "Rip to a new folder" answer adds to the folder's name
#: (``main_window_helpers``: ``"title (2)"``), taken off before matching.
_COPY_SUFFIX: Final[re.Pattern[str]] = re.compile(r"\s\(\d{1,3}\)$")

#: Characters a folder name may carry in place of the title's own (cyanrip's
#: look-alikes, `naming.SUBSTITUTION_SOURCES`, plus the curly quotes it picks
#: for ``"``): dropped from both sides before a title is matched to a folder.
_FOLDED_OUT: Final[frozenset[str]] = SUBSTITUTION_SOURCES | frozenset('"“”')

#: How much of a refusal's reason a named line quotes (MANIFEST.txt has it all).
_REASON_CHARS: Final[int] = 160

#: The rips RIPLOGS.txt does not count, and why (the fork's round 46 lap 1 S16).
_NOT_COUNTED: Final[str] = (
    "NOT COUNTED HERE: a securing pass, whose log is carried beside its album's "
    f"as '<album>{SECURING_PASS_LOG_SUFFIX}'; and a `cyanrip -I` probe, which "
    "writes no log."
)

#: Kinds of rip, as :class:`MadeRip` records them.
APP: Final[str] = "app"
CYANRIP: Final[str] = "cyanrip"


@dataclass(frozen=True)
class MadeRip:
    """One rip the run made, as its own record names it (TASKS R363)."""

    #: The script line of the step that made it, or None when the record has none.
    line: int | None
    #: :data:`APP` (a ``rip`` step) or :data:`CYANRIP` (``cyanrip … -D <folder>``).
    kind: str
    #: The album title the step used (app) or its ``-D`` folder (cyanrip); ""
    #: when the run's record does not say.
    name: str
    #: The line of the ``album`` step that set that title (app only).
    named_at: int | None = None
    #: What the overwrite prompt's answer did to it (R401,
    #: ``overwrite_answers.effect``), and the line whose folder a Replace used.
    answer: str = ""
    into: int | None = None

    def where(self) -> str:
        """``L1020``, or ``(no line)`` for a record without one."""
        return f"L{self.line}" if self.line is not None else "(no line)"


@dataclass(frozen=True)
class RipCount:
    """The rips a run made, by its own record."""

    #: ``rip`` steps that started an app rip (each writes one album folder but
    #: an :attr:`app_replaced` one; a cancelled one started none).
    app_rips: int = 0
    #: ``cyanrip`` steps that ran with a ``-D`` folder (scripted rips).
    cyanrip_rips: int = 0
    #: The distinct ``-D`` folders those wrote into.
    cyanrip_folders: int = 0
    #: ``rip`` steps the overwrite prompt's Cancel stopped, and app rips its
    #: Replace sent into an earlier step's folder (R401).
    app_cancelled: int = 0
    app_replaced: int = 0
    #: Each of those rips, in run order (R363). Left out of equality: the counts
    #: are the record's claim, this is the detail that names them.
    made: tuple[MadeRip, ...] = field(default=(), compare=False)

    @property
    def total(self) -> int:
        """Every rip the run made."""
        return self.app_rips + self.cyanrip_rips

    @property
    def folders(self) -> int:
        """The rip folders those rips should have left: one per app rip that did
        not replace an earlier step's folder, one per ``-D`` folder."""
        return self.app_rips - self.app_replaced + self.cyanrip_folders

    def sentence(self) -> str:
        """``"126 rips: 41 app rips and 85 cyanrip rips into 83 folders"``, and
        the overwrite prompt's answers when the run had any (R401)."""
        return (
            f"{self.total} rip(s): {self.app_rips} app rip(s) and "
            f"{self.cyanrip_rips} cyanrip rip(s) into {self.cyanrip_folders} "
            "folder(s)"
        ) + overwrite_answers.summary(self.app_cancelled, self.app_replaced)


def _verb_and_words(source: str) -> tuple[str, list[str]]:
    """A step's verb and its words, its run-block label taken off."""
    words = _LABEL.sub("", source.strip(), count=1).split()
    return (words[0].lower(), words[1:]) if words else ("", [])


def _title_from(detail: str) -> str | None:
    """The title an ``album`` step set, read back from its detail, or None."""
    match = _TITLE_SET.match(detail.strip())
    if match is None:
        return None
    try:
        value = ast.literal_eval(match.group("q"))
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        return None
    return value if isinstance(value, str) else None


def _answered(made: list[MadeRip], answer: str) -> MadeRip:
    """The last rip of ``made`` with what the overwrite prompt's ``answer`` did
    to it (R401). A Replace's folder is the first rip of the same title in the
    run that owes one; an untitled rip names none."""
    rip = made[-1]
    key = _title_key(rip.name)
    owner = next(
        (
            m
            for m in made[:-1]
            if m.kind == APP
            and not m.answer
            and m.name
            and rip.name
            and _title_key(m.name) == key
        ),
        None,
    )
    done = overwrite_answers.effect(answer, earlier_rip_of_title=owner is not None)
    into = owner.line if owner is not None and done == REPLACED else None
    return replace(rip, answer=done, into=into) if done else rip


def _line_of(step: object) -> int | None:
    line = getattr(step, "line_no", None)
    return line if isinstance(line, int) and not isinstance(line, bool) else None


def rips_made(steps: Sequence[object]) -> RipCount:
    """The rips a run's recorded steps made. Never raises.

    ``steps`` are the report's :class:`~platterpus.uiscript.report.StepRecord`
    objects (or anything with ``source``, ``outcome`` and ``detail``). An app
    rip counts when its ``rip`` step PASSED (Start was pressed and a rip began);
    a scripted rip counts when its ``cyanrip`` step ran (its detail carries the
    argv as spawned) with a ``-D`` folder and was not an ``-I`` probe. Each is
    also kept as a :class:`MadeRip`, an app rip with the title the last
    ``album`` step set (none once a release is loaded afresh).

    An ``answer-dialog`` step that PASSED on the overwrite prompt after an app
    rip records that rip's answer (R401, :func:`_answered`): a Cancel is no rip
    at all, and a Replace into an earlier step's folder is a rip that leaves no
    folder of its own.
    """
    folders: set[str] = set()
    made: list[MadeRip] = []
    title: str = ""
    title_line: int | None = None
    # True while the last rip is an app rip the overwrite prompt may still
    # answer: one answer per rip, and none for a scripted rip.
    open_to_answer = False
    try:
        for step in steps:
            source = getattr(step, "source", "")
            if not isinstance(source, str):
                continue
            verb, words = _verb_and_words(source)
            outcome = getattr(getattr(step, "outcome", None), "value", "")
            detail = getattr(step, "detail", "")
            if not isinstance(detail, str):
                detail = ""
            if verb == "album" and outcome == "pass":
                found = _title_from(detail)
                title, title_line = (found, _line_of(step)) if found else ("", None)
                continue
            if verb in _TITLE_RESET_VERBS and outcome == "pass":
                title, title_line = "", None
                continue
            if verb == "rip" and outcome == "pass":
                made.append(MadeRip(_line_of(step), APP, title, title_line))
                open_to_answer = True
                continue
            if verb == "answer-dialog" and outcome == "pass" and open_to_answer:
                answer = overwrite_answers.prompt_answer(detail)
                if answer is not None:
                    made[-1] = _answered(made, answer)
                    open_to_answer = False
                continue
            if verb != "cyanrip" or "-D" not in words or "-I" in words:
                continue
            if _RAN_MARK not in detail:
                continue
            at = words.index("-D")
            if at + 1 >= len(words):
                continue
            folders.add(words[at + 1])
            made.append(MadeRip(_line_of(step), CYANRIP, words[at + 1]))
            open_to_answer = False
    except Exception:  # noqa: BLE001 — a count for a bundle must never raise
        log.exception("could not count the run's rips")
    apps = [m for m in made if m.kind == APP]
    return RipCount(
        app_rips=sum(1 for m in apps if m.answer != CANCELLED),
        cyanrip_rips=len(made) - len(apps),
        cyanrip_folders=len(folders),
        app_cancelled=sum(1 for m in apps if m.answer == CANCELLED),
        app_replaced=sum(1 for m in apps if m.answer == REPLACED),
        made=tuple(made),
    )


def by_design_lines(rips: RipCount | None) -> list[str]:
    """RIPLOGS.txt's part naming each ``rip`` step the overwrite prompt's answer
    left owing no folder of its own (R401), by script line; [] for none."""
    lines = (
        overwrite_answers.by_design_line(m.where(), m.name, m.answer, m.into)
        for m in (rips.made if rips is not None else ())
    )
    named = [f"  {line}" for line in lines if line]
    return [overwrite_answers.BY_DESIGN_HEADING, *named] if named else []


def _carried(entry_names: Sequence[tuple[str, bool, str]], head: str) -> bool:
    """Whether a log of the folder archived under ``head`` went in."""
    return any(
        included and name.startswith(head + "/") and name.lower().endswith(".log")
        for name, included, _reason in entry_names
    )


def _without_log_reason(entry_names: Sequence[tuple[str, bool, str]], head: str) -> str:
    """What is known about a found folder whose log is not carried."""
    refused = [
        reason
        for name, included, reason in entry_names
        if not included
        and name.startswith(head + "/")
        and name.lower().endswith(".log")
    ]
    if refused:
        said = " ".join(refused[0].split())
        cut = said[:_REASON_CHARS] + ("…" if len(said) > _REASON_CHARS else "")
        return f"its log was refused by the bundle: {cut}"
    if any(name.startswith(head + "/") for name, _inc, _r in entry_names):
        return "the folder was found and has no log in it"
    return (
        "the folder was found, and the bundle has nothing of it (MANIFEST.txt "
        "names why)"
    )


def _title_key(text: str) -> str:
    """A title or folder name folded so a title matches the folder it named."""
    kept = "".join(ch for ch in text if ch not in _FOLDED_OUT)
    return " ".join(kept.casefold().split())


def _folder_key(folder: Path) -> str:
    return _title_key(_COPY_SUFFIX.sub("", folder.name))


def _lines_of(rips: Sequence[MadeRip]) -> str:
    return ", ".join(rip.where() for rip in rips)


def rips_without_log(
    entries: Sequence[object],
    heads: Sequence[tuple[str, Path]],
    rips: RipCount | None,
) -> list[str] | None:
    """Each rip of the run's record that left no log the bundle carries (R363).

    ``heads`` are the rip folders handed to the bundle and the archive prefix
    each went under (``album/<prefix>``, ``scriptrips/<name>``). A scripted rip
    is matched to its folder by the ``-D`` name; an app rip by its album title
    (cyanrip's look-alike characters and a ``" (2)"`` copy suffix folded out),
    so several steps that named one title share the folders found for it. One
    line per title or folder, naming its steps by script line. ``None`` when
    the run's record could not be read. Never raises.
    """
    if rips is None:
        return None
    try:
        names = [
            (
                str(getattr(e, "name", "")),
                bool(getattr(e, "included", False)),
                str(getattr(e, "reason", "")),
            )
            for e in entries
        ]
        out: list[str] = []
        by_folder: dict[str, list[MadeRip]] = {}
        by_title: dict[str, list[MadeRip]] = {}
        untitled: list[MadeRip] = []
        # A Cancel owes no folder; a Replace is named with the rip whose folder
        # it used, since its log went there (R401).
        replaced: dict[str, list[MadeRip]] = {}
        for rip in rips.made:
            if rip.answer == CANCELLED:
                continue
            if rip.answer == REPLACED:
                replaced.setdefault(_title_key(rip.name), []).append(rip)
                continue
            if rip.kind == CYANRIP:
                by_folder.setdefault(Path(rip.name).name, []).append(rip)
            elif rip.name:
                by_title.setdefault(_title_key(rip.name), []).append(rip)
            else:
                untitled.append(rip)
        claimed: set[str] = set()
        for folder_name, group in by_folder.items():
            found = [(h, f) for h, f in heads if f.name == folder_name]
            claimed.update(h for h, _f in found)
            if any(_carried(names, h) for h, _f in found):
                continue
            said = (
                _without_log_reason(names, found[0][0])
                if found
                else "no folder of that name was found on disk"
            )
            out.append(f"{_lines_of(group)}: cyanrip -D {folder_name}: {said}")
        # Each remaining folder to the longest title it can be (exact first), so
        # "secure reread …" never takes "damaged secure reread …"'s folder.
        owner: dict[str, str] = {}
        for head, folder in heads:
            if head in claimed:
                continue
            key = _folder_key(folder)
            fits = [t for t in by_title if key == t or key.startswith(t + " ")]
            if fits:
                owner[head] = max(fits, key=len)
        for key, group in by_title.items():
            found = [(h, f) for h, f in heads if owner.get(h) == key]
            carried = [h for h, _f in found if _carried(names, h)]
            title = group[0].name
            set_at = group[0].named_at
            what = f"app rip(s) of {title!r}" + (
                f" (title set at L{set_at})" if set_at is not None else ""
            )
            if key in replaced:
                what += (
                    f", and {_lines_of(replaced[key])}, which the overwrite "
                    "prompt's Replace sent into that rip's folder"
                )
            for head, folder in found:
                if head not in carried:
                    out.append(
                        f"{_lines_of(group)}: {what}: folder {folder.name!r}: "
                        f"{_without_log_reason(names, head)}"
                    )
            if len(group) > len(found):
                spare = len(group) - len(found)
                if found:
                    said = (
                        f"{len(group)} rip step(s) and {len(found)} folder(s) "
                        f"found for this title ({len(carried)} with its log "
                        f"carried), so {spare} of these steps left no folder of "
                        "their own, and the run's record has no overwrite answer "
                        "for them (R401): a rip that wrote nothing, a folder the "
                        "scan did not find, or an answer the record does not "
                        "name (`answer-dialog ok`)"
                    )
                else:
                    said = (
                        "no folder named for this title was found on disk (an "
                        "app rip's folder is matched by its album title; a naming "
                        "scheme that adds to the title defeats the match)"
                    )
                out.append(f"{_lines_of(group)}: {what}: {said}")
        if untitled:
            out.append(
                f"{_lines_of(untitled)}: app rip(s) whose album title the run's "
                "record does not name (no `album` step since the release was "
                "loaded), so their folders cannot be told apart by name"
            )
        return out
    except Exception:  # noqa: BLE001 — a record for a bundle never raises
        log.exception("could not name the rips without a log")
        return None


def every_rip_without_log(
    entries: Sequence[object],
    heads: Sequence[tuple[str, Path]],
    rips: RipCount | None,
    chases: ChaseCount,
) -> list[str] | None:
    """:func:`rips_without_log`, then each rip whose chase re-reads' logs fall
    short (R375), so RIPLOGS.txt and UNGRADED.txt name the same rips."""
    named = rips_without_log(entries, heads, rips)
    return None if named is None else named + chases.short_lines()


def album_heads(
    album_dirs: Sequence[Path], extra_heads: Sequence[tuple[str, Path]] = ()
) -> list[tuple[str, Path]]:
    """Every rip folder and the archive prefix the bundle put it under."""
    from platterpus.evidence_bundle import album_prefixes

    heads = [
        (f"album/{prefix}" if prefix else "album", folder)
        for prefix, folder in album_prefixes(album_dirs)
    ]
    return heads + list(extra_heads)


def tally_text(
    entries: Sequence[object],
    album_dirs: Sequence[Path],
    rips: RipCount | None,
    *,
    dropped_by_scan: int | None = None,
    extra_heads: Sequence[tuple[str, Path]] = (),
    chases: ChaseCount | None = None,
) -> str:
    """The record: rips made, rip folders found, and the logs carried. Never raises.

    ``entries`` are the bundle's verdicts on every member
    (``evidence_bundle.BundleEntry``: ``name``, ``included`` and ``reason``);
    ``album_dirs`` the rip folders the scan passed it, in order, and
    ``extra_heads`` any carried by another route (a script console's
    ``scriptrips/<name>``). ``rips`` is ``None`` when the caller could not read
    the run's record, which is said, never a zero. ``chases`` is the bundle's
    chase re-reads (``chase_log_tally.count``), counted here when not given.
    """
    try:
        names = [
            (
                str(getattr(e, "name", "")),
                bool(getattr(e, "included", False)),
                str(getattr(e, "reason", "")),
            )
            for e in entries
        ]
        heads = album_heads(album_dirs, extra_heads)
        if chases is None:
            chases = chase_log_tally.count(entries, heads)
        without = [folder for head, folder in heads if not _carried(names, head)]
        carried = len(heads) - len(without)
        lines = [
            "RIP LOGS IN THIS BUNDLE (TASKS R355, R375): each kind of rip counted",
            "apart, each count saying what it counts",
            "",
            "RIPS WITH A FOLDER OF THEIR OWN (an app rip's album folder, a scripted",
            "`cyanrip -D` rip's folder), which holds the rip's log:",
            (
                f"Rips this run made, by its own record: {rips.sentence()}; so about "
                f"{rips.folders} rip folder(s) to carry."
                if rips is not None
                else "Rips this run made: NOT DETERMINED (the run's record could "
                "not be read), so there is nothing to count the logs against."
            ),
            *by_design_lines(rips),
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
        lines += ["", *chases.section(), "", _NOT_COUNTED]
        named = every_rip_without_log(entries, heads, rips, chases)
        lines += ["", "WHICH RIPS LEFT NO LOG HERE, by script line (TASKS R363):"]
        if named is None:
            lines.append(
                "  not determined: the run's record could not be read, so no rip "
                "can be named."
            )
        elif named:
            lines += [f"  {line}" for line in named]
        else:
            lines.append(
                "  none: every rip of the run's record has its folder's log here."
            )
        return "\n".join(lines) + "\n"
    except Exception as exc:  # noqa: BLE001 — a record for a bundle never raises
        log.exception("could not tally the bundle's rip logs")
        return f"RIP LOGS IN THIS BUNDLE: not determined ({type(exc).__name__}).\n"
