"""The disc-need verbs: the Full run asks for discs by what they are (TASKS R388).

What each need is, how a disc is classified, and the grammar of ``if-disc`` are
pure (``uiscript/disc_roles.py``, ``disc_ledger.py``, ``disc_gates.py``); this
mixin is the part that reads the window. The verbs:

* ``start-disc``: the disc the run starts with, read and identified (section
  E): does it fill the one required need (MusicBrainz knows it, at least 5
  tracks)? Its release is the one ``pick-release started`` picks again later.
* ``next-disc [minutes]``, the disc loop's ask, is ``uiscript/disc_loop_verbs.py``
  (the one part that waits for a person); this module holds the state it
  shares with it: the ledger, the disc classified last, the damaged mark.
* ``classify-disc <label>``: after the loop's probe of the disc, which every
  open need it fills (one disc fills every need it meets), each fact said with
  how it is known.
* ``if-disc …``: a section's gate: it declines the rest of the section unless
  the disc in the drive is the one the section is for.
* ``disc-needs``: after the loop: every need, filled by which disc or declined
  and why; a required need still open is a FAIL.

The two graders of what the parts ripped, ``expect-recordable-disc`` and
``expect-disc-set``, are ``uiscript/disc_part_verbs.py``.

**Never on the GUI thread for long, never a dialog that waits on a person.**
Every handler reads what the window already concluded (the media poll, the disc
ID, the release detail, the probe's output this run already captured), and the
only waiting is ``next-disc``'s, through the runner's own deadline.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from platterpus.uiscript import disc_gates, disc_ledger, disc_roles
from platterpus.uiscript.disc_ledger import START_LABEL, NeedLedger
from platterpus.uiscript.disc_roles import (
    MB_KNOWN,
    MB_NOT_CHOSEN,
    MB_NOT_DETERMINED,
    MB_UNKNOWN,
    DiscFacts,
)
from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.report import RunReport
    from platterpus.uiscript.script import Step


#: A section header's letter: ``Z11`` of ``Z11. Unknown-disc acceptance E: …``.
_LETTER: Final[re.Pattern[str]] = re.compile(r"^(?P<letter>[A-Z][0-9]*)\.\s")


class DiscNeedVerbsMixin:
    """``start-disc``, ``classify-disc``, ``if-disc``, ``disc-needs``; the state."""

    if TYPE_CHECKING:
        _window: QWidget
        _report: RunReport
        _section_declined: str
        _loop_asking: bool
        _last_cyanrip_output: str
        _last_cyanrip_argv: list[str]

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

    #: This run's ledger of discs and needs (`disc_ledger.NeedLedger`).
    _ledger: NeedLedger | None = None
    #: The loop label of the disc classified last ("disc2"), or "".
    _disc_label: str = ""
    #: What MusicBrainz said of the disc `next-disc` took (`disc_roles.MB_*`).
    _loop_musicbrainz: str = MB_NOT_DETERMINED
    #: The person clicked "This disc is damaged" while this ask waited.
    _offered_damaged: bool = False
    #: The release `start-disc` read, for `pick-release started`.
    _start_release: str = ""
    #: Why the loop ended (the person's answer), for `disc-needs`.
    _loop_end_why: str = ""

    # --- State ----------------------------------------------------------------

    def _reset_disc_needs(self) -> None:
        """A new run starts with every need open and no disc read."""
        self._ledger = NeedLedger()
        self._disc_label = ""
        self._loop_musicbrainz = MB_NOT_DETERMINED
        self._offered_damaged = False
        self._start_release = ""
        self._loop_end_why = ""
        self._loop_asking = False

    def _needs_ledger(self) -> NeedLedger:
        if self._ledger is None:
            self._ledger = NeedLedger()
        return self._ledger

    def _publish_needs(self) -> None:
        """Put the ledger in the report now, so a run stopped early still has it."""
        self._report.discs = self._needs_ledger().as_dict()

    # --- What the window concluded about the disc ------------------------------

    def _facts_now(self, musicbrainz: str, recordable: str) -> DiscFacts:
        """The disc in the drive, as the window has it. GUI thread; never raises."""
        window = self._window
        detail = getattr(window, "_current_release_detail", None)
        summary = getattr(detail, "summary", None)
        release = str(getattr(window, "_current_release_id", "") or "").strip()
        held = getattr(summary, "mbid", "") == release and bool(release)

        def number(name: str) -> int | None:
            value = getattr(summary, name, None) if held else None
            return value if isinstance(value, int) and value > 0 else None

        return DiscFacts(
            str(getattr(window, "_current_disc_id", "") or ""),
            int(getattr(window, "_current_num_tracks", 0) or 0),
            musicbrainz,
            release if musicbrainz == MB_KNOWN else "",
            str(getattr(summary, "title", "") or "") if held else "",
            number("disc_number"),
            number("total_discs"),
            recordable,
            self._offered_damaged,
        )

    def _musicbrainz_now(self) -> str:
        """Known (a release held), unknown (unknown-album mode or offer), listed with
        none chosen, or neither. The run of 2026-12-25 said *"MusicBrainz gave no
        answer in time"* of a disc it had answered about twice (TASKS R434)."""
        from platterpus.uiscript.runner import _held_release_id, _unknown_album_dialog

        if _held_release_id(self._window):
            return MB_KNOWN
        controls = getattr(self._window, "_rip_controls", None)
        unknown = getattr(controls, "is_unknown_mode", None)
        if (callable(unknown) and unknown()) or _unknown_album_dialog() is not None:
            return MB_UNKNOWN
        disc = str(getattr(self._window, "_current_disc_id", "") or "")
        answered_for, offered = getattr(self._window, "_last_mb_answer", ("", 0))
        if disc and answered_for == disc and offered:
            return MB_NOT_CHOSEN
        return MB_NOT_DETERMINED

    def _label_in_drive(self) -> str:
        """The ledger label of the disc in the drive now, or ""."""
        ledger = self._needs_ledger()
        disc = str(getattr(self._window, "_current_disc_id", "") or "")
        if not disc:
            return ""
        for entry in reversed(ledger.discs):
            if entry.facts.disc_id == disc:
                return entry.label
        return ""

    # --- start-disc --------------------------------------------------------------

    def _do_start_disc(self, step: Step) -> None:
        """The disc the run starts with: is it one the run can start on?"""
        ledger = self._needs_ledger()
        facts = self._facts_now(self._musicbrainz_now(), "")
        ok, why = ledger.register_start(facts)
        self._start_release = facts.release_id if ok else ""
        self._publish_needs()
        rig = disc_roles.rig_disc(facts.disc_id)
        whose = (
            f"It is {rig.role}, so the sections written for it run too."
            if rig is not None
            else "It is not one of this rig's own discs, so the sections "
            "written for those are declined on it, not failed."
        )
        said = f"the disc you started with: {facts.described()}"
        if ok:
            self._record(step, Outcome.PASS, f"{said}. {why}. {whose}")
            return
        need = disc_roles.NEEDS_BY_KEY[disc_roles.NEED_START]
        self._record(
            step,
            Outcome.FAIL,
            f"{said}: {why}. The run needs {need.request[0].lower()}{need.request[1:]}",
        )

    # --- classify-disc -------------------------------------------------------------

    def _do_classify_disc(self, step: Step) -> None:
        """Which open needs the disc in the drive fills, each fact with its how."""
        label = step.args[0]
        argv = list(getattr(self, "_last_cyanrip_argv", []) or [])
        output = str(getattr(self, "_last_cyanrip_output", "") or "")
        recordable = disc_roles.recordable_from_probe(output) if "-I" in argv else ""
        facts = self._facts_now(self._loop_musicbrainz, recordable)
        entry = self._needs_ledger().assign(label, facts)
        self._disc_label = label
        self._publish_needs()
        lines = [f"{disc_ledger.label_words(label)}: {facts.described()}"]
        lines += [
            f"  {disc_ledger.FACT_WORDS.get(name, name)}: {fact.said} ({fact.how})"
            for name, fact in disc_roles.facts_of(facts).items()
        ]
        if entry.fills:
            names = "; ".join(disc_roles.NEEDS_BY_KEY[k].name for k in entry.fills)
            lines.append(f"  used as: {names}")
        else:
            lines.append("  used as: counted only (it fills nothing still wanted)")
        self._record(step, Outcome.INFO, "\n".join(lines))

    # --- if-disc -----------------------------------------------------------------

    def _do_if_disc(self, step: Step) -> None:
        """Decline the rest of the section unless this disc is the one it is for."""
        gate, problem = disc_gates.parse_gate(step.args)
        if gate is None:
            self._record(step, Outcome.ERROR, problem)
            return
        ledger = self._needs_ledger()
        disc = str(getattr(self._window, "_current_disc_id", "") or "")
        filled_here = False
        if gate.form == disc_gates.FILLS:
            entry = ledger.entry(self._disc_label) if self._disc_label else None
            filled_here = bool(
                entry is not None
                and gate.need in entry.fills
                and entry.facts.disc_id == disc
            )
        runs, words = disc_gates.decide(gate, disc, filled_here)
        title = str(getattr(self, "_section_title", "") or "")
        match = _LETTER.match(title)
        label = self._disc_label if gate.form == disc_gates.FILLS else ""
        ledger.note_part(
            label or self._label_in_drive() or START_LABEL,
            gate.part,
            match.group("letter") if match else title[:20],
            runs,
        )
        self._publish_needs()
        reason = f" ({gate.reason})" if gate.reason else ""
        if runs:
            self._record(step, Outcome.PASS, f"{words}{reason}")
            return
        self._section_declined = f"declined: {words}{reason}"
        self._record(
            step,
            Outcome.INFO,
            f"declined: {words}{reason}. The rest of this section is declined, "
            "not failed.",
        )

    # --- disc-needs ---------------------------------------------------------------

    def _do_disc_needs(self, step: Step) -> None:
        """Every need, filled or declined and why; a required one open FAILs."""
        ledger = self._needs_ledger()
        why = self._loop_end_why or "the run asked for no more discs"
        ledger.decline_open(f"declined when {why}")
        self._publish_needs()
        lines = disc_ledger.render_summary(ledger.as_dict())
        missing = ledger.required_open()
        if missing:
            named = "; ".join(disc_roles.NEEDS_BY_KEY[k].name for k in missing)
            self._record(
                step,
                Outcome.FAIL,
                f"required and not filled: {named}\n" + "\n".join(lines),
            )
            return
        self._record(step, Outcome.INFO, "\n".join(lines) or "no disc was read")
