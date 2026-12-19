"""The steps a disc swap or ``skip-rest-if-failed`` holds back (TASKS R260).

A run over more than one disc (``uiscript/disc_swap_verbs.py``) needs three ways
to leave steps unrun, each RECORDED, never dropped:

* a REQUIRED swap that ran out: every step up to the next ``swap-disc`` is
  PREVENTED (BLOCKED), because each of them needs the disc that never came;
* a census (``swap-disc until-none``) that ended: the rest of its ``run-block``
  (the steps that share the block's line number) is SKIPPED, declined by the
  person, who chose how many discs to count, so ``RunReport.ok`` forgives them
  as it forgives a size's declined step (``StepRecord.declined_by_census``);
* an ``optional`` swap the person skipped (TASKS R277), or an ``if-disc`` gate
  whose disc is not the one its section is for (TASKS R388): the rest of the
  SECTION (an optional swap: inside a run-block, the rest of the run-block, as
  for a census), each step SKIPPED and declined, never failed
  (``_section_declined``);
* ``skip-rest-if-failed [reason]``, ``abort-if-failed``'s smaller sibling for a
  block inside a long run: when a step of this section has failed, the rest of
  the SECTION is prevented and the run carries on at the next section. The Full
  run's over-read reads use it, so a build that does not bound ``-O`` loses
  those reads and not the hours of tests after them.

The runner asks :meth:`StepHoldsMixin._held_back` of every step before running it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from platterpus.uiscript.report import RunReport
    from platterpus.uiscript.script import Step


def _is_section_header(step: Step) -> bool:
    return step.verb == "log" and step.joined().startswith("--- ")


class StepHoldsMixin:
    """The state of what is held back, ``_held_back``, and ``skip-rest-if-failed``."""

    if TYPE_CHECKING:
        _report: RunReport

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

    #: Every disc this run's swaps have met (taken out or put in), in order.
    _swap_seen: list[str]
    #: Set when a required swap ran out: why each step to the next swap is held.
    _swap_missing: str
    #: Set when a census ended: the ``run-block`` line whose later steps are skipped.
    _swap_done_line: int | None
    _swap_done_why: str
    #: Set by ``skip-rest-if-failed``: why the rest of this section is held.
    _section_held: str
    #: Set by an optional swap skipped (TASKS R277) or an ``if-disc`` gate (TASKS
    #: R388): why the rest of this section is declined.
    _section_declined: str
    #: A swap has run in this run, and the disc its first one took out, which
    #: ``swap-disc back`` asks for (TASKS R277).
    _swap_started: bool
    _swap_first: str
    _swap_census_last: str

    def _reset_swap_state(self) -> None:
        """A new run starts with no disc met and nothing held back."""
        self._swap_seen = []
        self._swap_missing = ""
        self._swap_done_line = None
        self._swap_done_why = ""
        self._section_held = ""
        self._section_declined = ""
        self._swap_started = False
        self._swap_first = ""
        self._swap_census_last = ""

    def _held_back(self, step: Step) -> bool:
        """Record ``step`` as not run, and say so, if a swap or a guard holds it."""
        if not hasattr(self, "_swap_seen"):
            self._reset_swap_state()
        if self._section_held:
            if _is_section_header(step):
                self._section_held = ""
            else:
                self._record(step, Outcome.BLOCKED, f"prevented: {self._section_held}")
                return True
        if self._swap_done_line is not None:
            if step.line_no == self._swap_done_line:
                self._record(step, Outcome.SKIPPED, f"not run: {self._swap_done_why}")
                # Declined by the person, who chose how many discs to count:
                # forgiven by `RunReport.ok` like a size's declined step.
                self._report.steps[-1].declined_by_census = True
                return True
            self._swap_done_line = None
        if self._section_declined:
            if _is_section_header(step):
                self._section_declined = ""
            else:
                self._record(
                    step, Outcome.SKIPPED, f"not run: {self._section_declined}"
                )
                self._report.steps[-1].declined_by_census = True
                return True
        if self._swap_missing and step.verb != "swap-disc":
            self._record(step, Outcome.BLOCKED, f"prevented: {self._swap_missing}")
            return True
        return False

    def _do_skip_rest_if_failed(self, step: Step) -> None:
        start = getattr(self, "_section_start", 0)
        section = self._report.steps[start:]
        failed = [r for r in section if r.outcome in (Outcome.FAIL, Outcome.ERROR)]
        where = getattr(self, "_section_title", "") or "this section"
        if not failed:
            self._record(
                step, Outcome.PASS, f"no failures in {where!r}: carrying on with it"
            )
            return
        first = failed[0]
        reason = step.joined() or "a precondition of this section failed"
        self._section_held = (
            f"{reason} (L{first.line_no} {first.source!r} failed in {where!r}); "
            "the run carries on at the next section"
        )
        self._record(
            step,
            Outcome.PASS,
            f"{len(failed)} step(s) failed in {where!r}, the first L{first.line_no}: "
            f"the rest of this section is held back, not the run. {reason}",
        )
