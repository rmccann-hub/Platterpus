"""`open dependencies`: start the app's own dependency check, then wait for it.

A mixin of `ScriptRunner`, split out of `runner.py` (past five thousand lines)
when the wait learned that a result held behind another dialog has not landed
(TASKS R195, 2026-11-24). It reads the runner's `_window`, `_record`,
`_arm_deadline` and the deadline's detail fields, and nothing else.

Since 2026-12-14 (TASKS R337) it also holds the judgment of what that check
showed, `dependency_findings`, which `expect-installed dependencies`
(`health_verbs.py`) records: a pure function of the report, beside the step that
makes the report land, so the two halves of "open it, then assert it" are read
together.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Final

from PySide6.QtWidgets import QWidget

from platterpus import install_health
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.script import Step

if TYPE_CHECKING:
    from platterpus.deps.manager import DependencyReport
    from platterpus.deps.registry import DependencySpec

#: How long past the dependency check's own deadline `open dependencies` waits for
#: it to land. The check stops itself at `deps.manager.CHECK_DEADLINE_S` and kills
#: the probe in flight; this covers the kill, the reap and the queued hand-back to
#: the GUI thread. A check still out after that is reported, not waited on.
_DEPENDENCY_LANDING_GRACE_S: Final[float] = 30.0


#: Dependencies no step of a run uses, so a missing one is reported, not graded.
#: Every pre-built script sets `auto_launch_picard off` before its unknown-disc rip,
#: so no run starts Picard (and `expect-unidentified` asserts it is not set to
#: launch). Every OTHER dependency fails the step when missing,
#: optional ones included: the registry's `optional` means "a rip runs without
#: it", and a run tests the features they serve (`flac` the verification leg,
#: `ffmpeg` the derived formats, `cd-paranoia` the cache probe, `numpy` CTDB's
#: localisation). A container without `flac` is how a night of drive time once
#: ended with the verification leg failed 14 times (the fork's round 23 lap 1 §H3).
NOT_USED_BY_A_RUN: Final[frozenset[str]] = frozenset({"picard"})


def _version_text(version: tuple[int, ...] | None) -> str:
    """``1.5.0``, or say that no version was read."""
    return ".".join(str(n) for n in version) if version else "no version read"


def dependency_findings(
    report: DependencyReport | None, checked: Sequence[DependencySpec]
) -> list[install_health.Finding]:
    """What the dependency dialog showed, judged (TASKS R337). Never raises.

    ``report`` is the window's last dependency report, the one its summary
    dialog was built from; ``checked`` is every dependency the app checks
    (`deps.registry.SPECS`), so a report that leaves one out fails rather than
    passing by naming fewer. Findings, in the report's order: each present one
    held, each missing one failed (reported instead for `NOT_USED_BY_A_RUN`),
    each the check never reached failed with the check's own reason.
    """
    if report is None:
        return [
            install_health.Finding(
                False,
                "no dependency check has finished in this launch, so the dialog "
                "had nothing to show (`open dependencies` runs one and waits)",
            )
        ]
    found: list[install_health.Finding] = []
    answered: set[str] = set()
    for spec in report.ok:
        answered.add(spec.dep_id)
        version = _version_text(report.ok_versions.get(spec.dep_id))
        found.append(
            install_health.Finding(True, f"{spec.display_name}: present, {version}")
        )
    for item in report.missing:
        spec = item.spec
        answered.add(spec.dep_id)
        if item.probe.present:
            why = (
                f"found ({_version_text(item.probe.version)}), but not at its "
                f"minimum {_version_text(spec.min_version)}"
            )
        else:
            why = "not found"
        if spec.dep_id in NOT_USED_BY_A_RUN:
            found.append(
                install_health.Finding(
                    None, f"{spec.display_name}: {why}; no step of a run uses it"
                )
            )
        else:
            found.append(install_health.Finding(False, f"{spec.display_name}: {why}"))
    reason = report.unchecked_reason or "the check stopped before it reached it"
    for spec in report.unchecked:
        answered.add(spec.dep_id)
        found.append(
            install_health.Finding(
                False, f"{spec.display_name}: not checked, because {reason}"
            )
        )
    for spec in checked:
        if spec.dep_id not in answered:
            found.append(
                install_health.Finding(
                    False, f"{spec.display_name}: the check's report does not name it"
                )
            )
    return found


class DependencyVerbsMixin:
    """`open dependencies`, which waits until its own result is on screen."""

    if TYPE_CHECKING:
        _window: QWidget
        _deadline_detail: str
        _deadline_timeout_detail: str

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

        def _arm_deadline(
            self,
            step: Step,
            seconds: float,
            predicate: Callable[[], bool] | None = None,
        ) -> None: ...

    def _open_dependency_check(self, step: Step, start: Callable[[], None]) -> None:
        """`open dependencies`: start the app's own check, then WAIT for it to land.

        **This used to freeze the window** (fixed 2026-09-28). The target named
        `run_dependency_check`, the synchronous form kept for tests, so a script's
        `open dependencies` ran every probe on the GUI thread — the ripping
        container's cold start included — and the window showed "Not Responding"
        for as long as that took. The scripts never noticed, because they did not
        need to: `open dependencies` → `screenshot` → `cancel` found the summary
        up only because the freeze had held every later step back until it was.

        Now the target is the Check dependencies item's own entry point, which
        probes on a worker and shows its summary when it lands, and the waiting
        the freeze used to do by accident is done here on purpose: the step holds
        until the check it started (or the one already running, which it adopts)
        has landed, so the next step still finds its result on screen. It is
        bounded by the check's own deadline plus a grace, and a check that has not
        landed by then is reported as a FAIL rather than waited on.
        """
        from platterpus.deps import manager as dep_manager
        from platterpus.uiscript.runner import _active_dialog

        window = self._window
        start()  # returns at once: the probing happens on a worker thread
        worker = getattr(window, "_dep_check_worker", None)
        if worker is None:
            self._record(
                step,
                Outcome.ERROR,
                "the dependency check did not start, so there is no result to wait for",
            )
            return
        seconds = dep_manager.CHECK_DEADLINE_S + _DEPENDENCY_LANDING_GRACE_S

        def landed() -> bool:
            # Identity, not "is there a worker": a check started after ours (by the
            # next step, or by the user) must not keep this one waiting, and ours
            # being replaced means it has already landed.
            if getattr(window, "_dep_check_worker", None) is worker:
                return False
            # The deferral is asked FIRST: while the result is held, the dialog
            # on top is the one holding it, and reading that as "the result is
            # up" is exactly the mistake below.
            if getattr(window, "_dep_resolve_deferrals", 0):
                # NOT LANDED: the result is held behind another dialog, so the
                # next step (`screenshot`, then `cancel`) would act on THAT one.
                # On 2026-11-23 it did: `cancel` closed a release picker that had
                # opened by itself, and the result box came up afterwards with
                # no step left to close it, holding the run 3m29s until the
                # owner clicked OK. So wait for the result to come up; the
                # unanswered-dialog guard closes the one in the way if nobody
                # does (`unanswered_dialog_guard.py`).
                held_by = _active_dialog()
                self._deadline_timeout_detail = (
                    "the dependency check finished, but its result was still "
                    f"waiting for another dialog to close after {seconds:.0f}s"
                    + (f" ({held_by.windowTitle()!r})" if held_by is not None else "")
                )
                return False
            dialog = _active_dialog()
            if dialog is not None:
                self._deadline_detail = (
                    f"the dependency check finished; {dialog.windowTitle()!r} is up"
                )
            else:
                self._deadline_detail = (
                    "the dependency check finished with no dialog left on screen"
                )
            return True

        self._arm_deadline(step, seconds, landed)
        # After arming, which resets it.
        self._deadline_timeout_detail = (
            f"the dependency check had not finished after {seconds:.0f}s, past its "
            f"own {dep_manager.CHECK_DEADLINE_S:.0f}s deadline; a probe is not "
            f"honouring it"
        )
