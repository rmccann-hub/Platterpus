"""One run's ledger of discs and needs, and the summary a person reads (TASKS R388).

The catalogue and the classifier are ``uiscript/disc_roles.py``; this is the
state one run keeps with them: which disc filled which need, which needs were
declined and why, and which parts ran on each disc. The runner owns one
:class:`NeedLedger` per run (``uiscript/disc_need_verbs.py``), writes its
:meth:`NeedLedger.as_dict` into the run report each time it changes, and the
transcript renders :func:`render_summary` from that dict, so a run that stops
early still says which discs it had read.

**One disc fills every need it meets** (the owner's decision 2 of 2026-12-19),
and **no need is filled twice**: a need is assigned to the FIRST disc that meets
it while it is open, so the parts that need it run once.

Pure and Qt-free. Nothing here raises.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final

from platterpus.uiscript.disc_roles import (
    LOOP_NEEDS,
    NEED_SET,
    NEED_START,
    NEEDS,
    NEEDS_BY_KEY,
    DiscFacts,
    meets,
    same_set,
)

#: A need's states.
OPEN: Final[str] = "open"
FILLED: Final[str] = "filled"
DECLINED: Final[str] = "declined"

#: The ledger's label for the disc the run starts with.
START_LABEL: Final[str] = "start"

#: Each fact's name as a person reads it (``disc_roles.facts_of``'s keys).
FACT_WORDS: Final[dict[str, str]] = {
    "musicbrainz": "MusicBrainz",
    "cdr": "CD-R",
    "damaged": "damaged",
    "set": "a set",
}

#: What each need's part is called in the summary, so a person reads "the
#: unknown-album rips", not a section letter alone. ``rig`` is the sections
#: written for this rig's own discs (``if-disc is``).
PART_NAMES: Final[dict[str, str]] = {
    NEED_START: "the run's own sections",
    "unknown": "the unknown-album rips",
    "cdr": "the CD-R check",
    "damaged": "the damaged-disc reads",
    NEED_SET: "the disc-set check",
    "rig": "this rig's own sections",
}


@dataclass
class NeedState:
    """Where one need stands in this run."""

    key: str
    state: str = OPEN
    #: The labels of the disc(s) that filled it.
    by: tuple[str, ...] = ()
    why: str = ""

    def as_dict(self) -> dict[str, object]:
        need = NEEDS_BY_KEY.get(self.key)
        return {
            "need": self.key,
            "name": need.name if need else self.key,
            "required": bool(need and need.required),
            "state": self.state,
            "by": list(self.by),
            "why": self.why,
        }


@dataclass
class DiscEntry:
    """One disc the run read, and what it was used for."""

    label: str
    facts: DiscFacts
    #: The needs this disc fills (for the set, as one disc of a possible pair).
    fills: tuple[str, ...]
    #: Section letters that ran on it, and those declined on it, by part.
    ran: dict[str, list[str]] = field(default_factory=dict)
    declined: dict[str, list[str]] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "label": self.label,
            "disc": self.facts.as_dict(),
            "fills": list(self.fills),
            "ran": {k: list(v) for k, v in self.ran.items()},
            "declined": {k: list(v) for k, v in self.declined.items()},
        }


def label_words(label: str) -> str:
    """``"disc 2"`` for ``disc2``; "the disc you started with" for the start."""
    if label == START_LABEL:
        return "the disc you started with"
    stem = label.rstrip("0123456789")
    digits = label[len(stem) :]
    return f"{stem} {digits}" if digits and stem else label


@dataclass
class NeedLedger:
    """Which disc filled which need, in one run. Mutable; owned by the runner."""

    needs: dict[str, NeedState] = field(
        default_factory=lambda: {need.key: NeedState(need.key) for need in NEEDS}
    )
    discs: list[DiscEntry] = field(default_factory=list)
    #: The label of a disc of a set still waiting for its partner (the very
    #: next disc), or "".
    set_waiting: str = ""

    def open_needs(self, keys: Sequence[str] = LOOP_NEEDS) -> tuple[str, ...]:
        """The needs among ``keys`` nobody has filled or declined, in order."""
        return tuple(k for k in keys if k in self.needs and self.needs[k].state == OPEN)

    def entry(self, label: str) -> DiscEntry | None:
        return next((e for e in self.discs if e.label == label), None)

    @property
    def current(self) -> DiscEntry | None:
        """The disc classified last."""
        return self.discs[-1] if self.discs else None

    def register_start(self, facts: DiscFacts) -> tuple[bool, str]:
        """The disc the run starts with: does it fill the start need? Never raises."""
        ok, why = meets(NEED_START, facts)
        entry = DiscEntry(START_LABEL, facts, (NEED_START,) if ok else ())
        self.discs = [e for e in self.discs if e.label != START_LABEL]
        self.discs.insert(0, entry)
        state = self.needs[NEED_START]
        state.state = FILLED if ok else OPEN
        state.by = (START_LABEL,) if ok else ()
        state.why = why
        return ok, why

    def assign(self, label: str, facts: DiscFacts) -> DiscEntry:
        """Classify a disc of the loop: every OPEN need it meets is its own.

        The set: a disc of a multi-disc release is given the set need as the
        first of a possible pair; the very next disc, if it is another disc of
        the same release, fills it with it. Any other disc in between breaks
        the pair (the owner's "in a row").
        """
        fills: list[str] = []
        for key in self.open_needs():
            if key == NEED_SET:
                continue
            ok, why = meets(key, facts)
            if ok:
                fills.append(key)
                state = self.needs[key]
                state.state, state.by, state.why = FILLED, (label,), why
        if self.needs[NEED_SET].state == OPEN and meets(NEED_SET, facts)[0]:
            fills.append(NEED_SET)
            waiting = self.entry(self.set_waiting) if self.set_waiting else None
            if waiting is not None and same_set(waiting.facts, facts):
                state = self.needs[NEED_SET]
                state.state, state.by = FILLED, (waiting.label, label)
                state.why = (
                    f"discs {waiting.facts.disc_number} and {facts.disc_number} of "
                    f"{facts.title or facts.release_id}, one after the other"
                )
                self.set_waiting = ""
            else:
                self.set_waiting = label
        else:
            self.set_waiting = ""
        entry = DiscEntry(label, facts, tuple(fills))
        self.discs.append(entry)
        return entry

    def fills(self, label: str, key: str) -> bool:
        entry = self.entry(label)
        return entry is not None and key in entry.fills

    def note_part(self, label: str, part: str, section: str, ran: bool) -> None:
        """Record that ``section`` of ``part`` ran (or was declined) on a disc."""
        entry = self.entry(label)
        if entry is None:
            return
        book = entry.ran if ran else entry.declined
        letters = book.setdefault(part, [])
        if section and section not in letters:
            letters.append(section)

    def decline_open(self, why: str) -> list[str]:
        """Decline every OPEN optional need, saying why; the keys declined.

        A required need is never declined: it stays open, and
        :meth:`required_open` names it, so the run can fail it.
        """
        declined: list[str] = []
        for key in self.open_needs(tuple(self.needs)):
            if NEEDS_BY_KEY[key].required:
                continue
            state = self.needs[key]
            state.why = why
            if key == NEED_SET and self.set_waiting:
                waiting = self.entry(self.set_waiting)
                said = waiting.facts.described() if waiting else self.set_waiting
                state.why = (
                    f"{why}; one disc of a set was put in ({said}), and no other "
                    "disc of that set straight after it"
                )
            state.state = DECLINED
            declined.append(key)
        return declined

    def required_open(self) -> tuple[str, ...]:
        return tuple(
            k
            for k, s in self.needs.items()
            if s.state == OPEN and NEEDS_BY_KEY[k].required
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "needs": [self.needs[need.key].as_dict() for need in NEEDS],
            "discs": [entry.as_dict() for entry in self.discs],
        }


# --- What a person reads ----------------------------------------------------------


def still_wanted(open_keys: Sequence[str]) -> str:
    """The console's list of what the run still wants, in plain words."""
    named = [NEEDS_BY_KEY[k].request for k in open_keys if k in NEEDS_BY_KEY]
    if not named:
        return "Nothing more is needed; any other disc you put in is counted."
    return "Still wanted: " + " ".join(named) + " Any other disc is counted too."


def short_wanted(open_keys: Sequence[str]) -> str:
    """The countdown's few words: "another disc (still wanted: …)"."""
    names = [NEEDS_BY_KEY[k].name for k in open_keys if k in NEEDS_BY_KEY]
    if not names:
        return "another disc, to count it"
    return "another disc (still wanted: " + "; ".join(names) + ")"


def _mark(state: str, required: bool) -> str:
    """A text mark, never colour alone (WCAG 2.2 AA, `docs/ux-design-principles.md`)."""
    if state == FILLED:
        return "✓"
    if state == OPEN and required:
        return "⚠"
    return "ⓘ"


def _dicts(value: object) -> list[Mapping[str, object]]:
    """The mappings in a list, or ``[]``: the summary reads a stored dict."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, Mapping)]


def _disc_lines(disc: Mapping[str, object]) -> list[str]:
    """One disc's lines: what it is, how each fact is known, what it was used for."""
    label = str(disc.get("label", ""))
    about = disc.get("disc")
    about = about if isinstance(about, Mapping) else {}
    lines = [f"  {label_words(label)}: {about.get('described', '')}"]
    facts = about.get("facts")
    if isinstance(facts, Mapping):
        known = [
            f"{FACT_WORDS[name]}: {fact.get('said')} ({fact.get('how')})"
            for name, fact in facts.items()
            if isinstance(fact, Mapping) and name in ("cdr", "damaged", "set")
        ]
        if known:
            lines.append("      " + "; ".join(known))
    raw_fills = disc.get("fills")
    fills = [
        NEEDS_BY_KEY[k].name
        for k in (raw_fills if isinstance(raw_fills, list) else [])
        if isinstance(k, str) and k in NEEDS_BY_KEY
    ]
    lines.append(
        "      used as: "
        + ("; ".join(fills) if fills else "counted only (nothing still wanted)")
    )
    for book in ("ran", "declined"):
        parts = disc.get(book)
        if not isinstance(parts, Mapping) or not parts:
            continue
        listed = [
            f"{PART_NAMES.get(str(part), str(part))} "
            f"({', '.join(str(s) for s in letters)})"
            for part, letters in parts.items()
            if isinstance(letters, list)
        ]
        lines.append(f"      {book}: " + "; ".join(listed))
    return lines


def render_summary(data: Mapping[str, object]) -> list[str]:
    """The transcript's lines for :meth:`NeedLedger.as_dict`. Never raises.

    Which disc filled which need, which needs were declined and why, and which
    parts ran on each disc. ``[]`` for a run that read no disc this way.
    """
    if not isinstance(data, Mapping):
        return []
    discs = _dicts(data.get("discs"))
    if not discs:
        return []
    lines = ["Discs, and what each was used for:"]
    for disc in discs:
        lines += _disc_lines(disc)
    lines.append("What the run asked for:")
    for need in _dicts(data.get("needs")):
        state = str(need.get("state", ""))
        required = bool(need.get("required"))
        raw_by = need.get("by")
        by = [label_words(str(b)) for b in (raw_by if isinstance(raw_by, list) else [])]
        if state == FILLED:
            tail = "filled by " + " and ".join(by)
        elif state == DECLINED:
            tail = "declined, not failed"
        elif required:
            tail = "NOT FILLED (required)"
        else:
            tail = "not asked for: this run did not reach the disc loop"
        why = need.get("why")
        lines.append(
            f"  {_mark(state, required)} {need.get('name')}: {tail}"
            + (f" ({why})" if why else "")
        )
    return lines
