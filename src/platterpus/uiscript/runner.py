"""The executor: one step per event-loop tick, driving the real widgets.

**Why a timer and not a loop.** This runs on the GUI thread. A
``for step in steps: do(step)`` would freeze the window for the whole batch —
``CLAUDE.md``'s never-block rule, which this project has paid for three times —
and it would *deadlock outright* the first time a step opened a modal, because
``exec()`` does not return until the dialog closes and the loop would never reach
the step that closes it.

A ``QTimer`` inverts that. Each tick executes exactly one step and returns to the
event loop. Qt keeps delivering timer events **inside a modal dialog's nested
event loop**, so the runner can open a modal on one tick and dismiss it on a
later one. That property is the entire reason this design can test the release
picker — the case that prompted the feature, where the maintainer could not tell
a waiting modal from a hung app.

It also makes the run *human-paced* rather than instantaneous, which is what the
maintainer asked for ("do all commands human like"): each step is separated by at
least one event-loop turn, so repaints happen and a screenshot shows what a
person would have seen.

**Failure policy.** A failing step is recorded and the batch continues. Only
``abort``, ``abort-if-failed`` on a failure in its section, a ``wait-for-rip``
that runs out with the rip still reading, a drive that has gone and does not come
back (``drive_gone_stop``), a stop from the console, or the window
disappearing ends a run early — and in every one of those cases ``ended_reason``
is set, because a transcript that stops without a verdict reads exactly like one
that passed. A run that ends early cancels the rip it started.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QAbstractButton, QApplication, QDialog, QWidget

from platterpus import (
    __version__,
    build_info,
    c2_result,
    inbound_text,
    rip_pass_exit,
)
from platterpus.c2_result import C2Result
from platterpus.cancel_cause import (
    BY_RUN_ENDED,
    BY_SCRIPT_STEP,
    BY_TIME_LIMIT,
    CancelCause,
)
from platterpus.ui.dialogs.open_windows import newest, newest_modal
from platterpus.uiscript import run_sizes
from platterpus.uiscript.accuracy_verbs import AccuracyVerbsMixin
from platterpus.uiscript.accurate_stream_verbs import AccurateStreamVerbsMixin
from platterpus.uiscript.alongside_verbs import AlongsideVerbsMixin
from platterpus.uiscript.applog_verbs import AppLogVerbsMixin
from platterpus.uiscript.artifact_verbs import ArtifactVerbsMixin
from platterpus.uiscript.block_verbs import BlockVerbsMixin
from platterpus.uiscript.burst_verbs import BurstVerbsMixin
from platterpus.uiscript.control_verbs import ControlVerbsMixin
from platterpus.uiscript.ctdb_submission_verbs import CtdbSubmissionVerbsMixin
from platterpus.uiscript.damaged_read_verbs import DamagedReadVerbsMixin
from platterpus.uiscript.deemphasis_verbs import DeemphasisVerbsMixin
from platterpus.uiscript.dependency_verbs import DependencyVerbsMixin
from platterpus.uiscript.disc_loop_verbs import DiscLoopVerbsMixin
from platterpus.uiscript.disc_need_verbs import DiscNeedVerbsMixin
from platterpus.uiscript.disc_part_verbs import DiscPartVerbsMixin
from platterpus.uiscript.disc_swap_verbs import DiscSwapVerbsMixin
from platterpus.uiscript.drive_declared_verbs import DriveDeclaredVerbsMixin
from platterpus.uiscript.drive_free_verbs import DriveFreeVerbsMixin
from platterpus.uiscript.drive_gone_stop import DriveGoneStopMixin
from platterpus.uiscript.drive_speed_verbs import DriveSpeedVerbsMixin
from platterpus.uiscript.drive_state_verbs import DriveStateVerbsMixin
from platterpus.uiscript.estimate_verbs import (
    EstimateVerbsMixin,
    estimate_and_figure_for_window,
)
from platterpus.uiscript.file_name_verbs import FileNameVerbsMixin
from platterpus.uiscript.folder_files_verbs import FolderFilesVerbsMixin
from platterpus.uiscript.folder_moves import EVIDENCE, moved_places
from platterpus.uiscript.force_stop_verbs import ForceStopVerbsMixin
from platterpus.uiscript.health_verbs import HealthVerbsMixin
from platterpus.uiscript.install_verbs import InstallVerbsMixin
from platterpus.uiscript.locked_eject_verbs import LockedEjectVerbsMixin
from platterpus.uiscript.offset_grading import drive_in_offset_list, selected_device
from platterpus.uiscript.offset_verbs import OffsetVerbsMixin
from platterpus.uiscript.open_close_verbs import OpenCloseVerbsMixin
from platterpus.uiscript.permutation_verbs import PermutationVerbsMixin
from platterpus.uiscript.pregap_verbs import PregapVerbsMixin
from platterpus.uiscript.probe_verbs import ProbeVerbsMixin
from platterpus.uiscript.read_paths import resolve_read_paths
from platterpus.uiscript.record_verbs import RecordVerbsMixin
from platterpus.uiscript.report import (
    CONCEPT,
    VERDICTS,
    Outcome,
    RunReport,
    StepRecord,
    render,
)
from platterpus.uiscript.ripper_build_verbs import RipperBuildVerbsMixin
from platterpus.uiscript.run_folder_watch import RunFolderWatchMixin
from platterpus.uiscript.run_notice import RunNoticeMixin
from platterpus.uiscript.scan_verbs import ScanVerbsMixin, superseded_picker
from platterpus.uiscript.script import (
    DEVICE_PLACEHOLDER,
    LAST_TRACK_PLACEHOLDER,
    OFFSET_PLACEHOLDER,
    Step,
    args_as_preflight_sees_them,
    device_problem,
    expand_device,
    expand_identity,
    expand_last_track,
    expand_offset,
    sanitise_cyanrip_args,
)
from platterpus.uiscript.script_values import (
    coerce_setting as _coerce_setting,
)
from platterpus.uiscript.script_values import (
    parse_offset as _offset_argument,
)
from platterpus.uiscript.script_values import (
    parse_track_spec as _parse_track_spec,
)
from platterpus.uiscript.scripted_rip_dirs import (
    MAX_RIP_DIRS,
    bundle_extra_dirs,
    rip_output_dir,
    run_album_roots,
    run_albums_and_records,
    started_posix,
)
from platterpus.uiscript.search_eject import PRESS_VERB
from platterpus.uiscript.search_eject_verbs import SearchEjectVerbsMixin
from platterpus.uiscript.speed_check_verbs import SpeedCheckVerbsMixin
from platterpus.uiscript.step_label import verb_of
from platterpus.uiscript.stop_track_verbs import StopTrackVerbsMixin
from platterpus.uiscript.tiers import PruneLedger, is_sweep, parse_tier
from platterpus.uiscript.timing_verbs import TimingVerbsMixin
from platterpus.uiscript.transcript_so_far import TRANSCRIPT_NAME, TranscriptSoFarMixin
from platterpus.uiscript.two_rips_verbs import TwoRipsVerbsMixin
from platterpus.uiscript.unanswered_dialog_guard import UnansweredDialogGuardMixin
from platterpus.uiscript.unknown_disc_verbs import UnknownDiscVerbsMixin
from platterpus.uiscript.verbs import VERBS
from platterpus.uiscript.walkthrough_verbs import WalkthroughVerbsMixin

if TYPE_CHECKING:  # pragma: no cover — types only
    # Imported for annotations only. The runtime imports stay lazy and
    # inside the handlers, keeping the ui-script layer free of a hard
    # dependency on the parsers while still giving mypy a real type.
    from platterpus.deps.ripper_manifest import RipperManifest
    from platterpus.deps.ripper_wrapper_probe import WrapperReport
    from platterpus.parsers.rip_log import RipLog
    from platterpus.uiscript.accuracy_grading import AccuracyRecord
    from platterpus.uiscript.timing_grading import TimingRecord

#: Verbs that declare the run's SHAPE rather than testing anything. They are
#: exempt from pruning — pruning them would erase the record of what the pruned
#: block even was — and exempt from tier 4's INFO coercion, because a block header
#: is not a step "contained in" the block it opens. One constant rather than two
#: inline sets: the two rules must agree about what structural means, and two
#: literals that must agree are two literals that eventually do not.
_STRUCTURAL_VERBS: frozenset[str] = frozenset({"tier", "needs", "run-size"})


log = logging.getLogger(__name__)

#: Gap between steps. Long enough that Qt repaints and a screenshot shows a
#: settled frame, short enough that a 60-step batch is not a coffee break.
TICK_MS: int = 120

#: Hard ceiling on a single `wait`. A pasted typo of `wait 100000` must not
#: strand an unattended run for a day.
MAX_WAIT_S: float = 600.0

#: Hard ceiling on `wait-for-rip`. Bounded so an unattended batch cannot be
#: stranded by a wedged rip that never finishes.
#:
#: **SIX HOURS, RAISED FROM THREE ON 2026-08-29, AND THE OLD VALUE WAS SET
#: AGAINST THE WRONG OPERATION.** Its note read *"a full disc is ~50-70 minutes
#: on this hardware; three hours is generous"* — true of an ordinary rip and not
#: of the longest wait the suite actually performs. `fullacceptance.txt` §N is a
#: whole-disc **uniform secure re-read**, which this project's own rig sheet puts
#: at **2 to 2.5 hours**, and that section asks for `wait-for-rip 21600` — six
#: hours, because its author meant *"wait a long time"*. So the cap sat barely
#: above the expected duration of the very step most likely to exceed it.
#:
#: What the clamp then does is honest — it logs, it marks the outcome `[CLAMPED
#: …]`, and it waits the cap rather than skipping the wait — but honesty is not
#: safety here. **Past the cap the batch continues while the rip is still
#: running**, and §N is followed by `rig-check` (which would read a half-written
#: album) and then §P's `cyanrip -x -I` (which touches the drive the ripper still
#: holds). Every step after the timeout measures a machine state the script does
#: not think it is in — the same failure `abort-if-failed`'s docstring describes
#: for a wrong ripper: not partially useful, but *evidence about a different
#: subject*.
#:
#: The rule that replaces the guess: **the cap is at least as large as the
#: longest wait any committed script asks for**, which
#: `tests/test_rig_scripts.py` now enforces by deriving both sides. A cap chosen
#: from a remembered duration is a number nobody re-checks when the suite grows a
#: slower step; a cap checked against the scripts fails in CI the day it does.
#:
#: **TEN HOURS, AND NOW A CEILING RATHER THAN THE WAIT ITSELF** (the owner,
#: 2026-12-01, TASKS R253 option A: *"A, with a 10 hour ceiling"*). A script's
#: `wait-for-rip <seconds>` used to be the wait: past it, the run cancelled a rip
#: that was still within its own limits. On 2026-11-30 that cut the damaged
#: disc's securing pass off on track 18, 12,632 s into the 13,379 s its own
#: budget allowed, and blocked 518 steps; it was the third such run on that
#: disc. Now the script's number is the time it EXPECTS, the wait follows the
#: rip past it (the rip's own limits end a rip: retries, the per-track re-read
#: time limit, the chase budget), and only this ceiling cancels one.
MAX_RIP_WAIT_S: float = 10 * 60 * 60

#: **SIXTEEN HOURS, FOR ONE KIND OF STEP ONLY: ``wait-for-rip <s> overnight``**
#: (the owner, 2026-12-14, TASKS R356: *"Reorder, longer wait (Recommended)"*).
#: The global ceiling above stays ten hours, and every other wait keeps it. It
#: was made for the damaged disc's whole-disc secure re-read (N3): on 2026-12-13
#: the ten-hour ceiling cancelled it at 96 % of track 18's pass 4 (evidence
#: ``6c8bb8a2``, L3093), and on 2026-12-15 sixteen hours ran out too, track 18
#: alone taking 11 h 39 min a re-read round (``f83d4637``, L3428).
#: **NO PRE-BUILT TEST ASKS FOR IT SINCE TASKS R360** (the owner, 2026-12-16,
#: *"Tracks 1-17 only (Recommended)"*): N3 rips tracks 1 to 17, about an hour,
#: under the ordinary ceiling. The word stays for a person's own script.
#:
#: **Why a word on the step and not a higher global cap.** A higher cap would let
#: EVERY wait in every script run six more hours past a real hang before the run
#: stopped, and a wedged rip early in the night would then hold the drive for a
#: whole day. So the allowance is named where it is used, on one step someone
#: chose, and ``tests/test_rig_scripts.py`` holds every committed script to NOT
#: using it: a pre-built test that needs it again is a decision to argue for, as
#: R356's was, never a word to add. R356's case rested on nothing waiting
#: behind N3 but Z9, a fact about where the step sat in the run: read where a
#: step sits now before asking for sixteen hours on it again.
MAX_OVERNIGHT_RIP_WAIT_S: float = 16 * 60 * 60

#: The word after ``wait-for-rip``'s seconds that asks for the overnight ceiling.
OVERNIGHT_WORD: Final[str] = "overnight"


def rip_wait_ceiling(words: Sequence[str]) -> tuple[float, str]:
    """``(ceiling seconds, problem)`` for the words after ``wait-for-rip``'s number.

    No word: the ordinary ceiling, :data:`MAX_RIP_WAIT_S`. ``overnight``: the
    overnight one, :data:`MAX_OVERNIGHT_RIP_WAIT_S`. Anything else is a problem,
    said, and the ordinary ceiling beside it. Read at call time, so a test that
    shortens a ceiling shortens what the step waits. Pure; never raises.
    """
    if not words:
        return MAX_RIP_WAIT_S, ""
    if len(words) == 1 and str(words[0]).casefold() == OVERNIGHT_WORD:
        return MAX_OVERNIGHT_RIP_WAIT_S, ""
    return MAX_RIP_WAIT_S, (
        f"wait-for-rip takes its seconds and, only for an overnight rip, the word "
        f"{OVERNIGHT_WORD!r}; {' '.join(str(w) for w in words)!r} is neither"
    )


#: Sentinel for "no `rip` step has run yet in this batch".
#:
#: `None` cannot serve: it is a legitimate value of `window._last_rip_log` — the
#: state a fresh window is in — so a `None` marker could not tell "no rip was
#: requested" from "a rip was requested while no log existed". Two facts, and
#: giving them one slot is the defect this project keeps paying for.
_NO_RIP_REQUESTED: Final[object] = object()

#: A MusicBrainz identifier is a UUID. Used by ``expect-identified`` to tell a
#: MALFORMED release id from an ABSENT one — two different findings, and
#: reporting the second as the first would send a reader to the wrong subsystem.
_MBID_RE: Final[re.Pattern[str]] = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

#: Timeout for a scripted `cyanrip` invocation. Generous enough for a cold
#: container exec (measured at 3.45 s) and a `-x` cache probe, bounded so an
#: unattended batch cannot be stranded by a wedged drive.
CYANRIP_VERB_TIMEOUT_S: float = 300.0

#: What a script run's own folder in `paths.TESTS_DIR` is called, before its time.
RUN_DIR_PREFIX: Final[str] = "scriptrun"

#: Cap on captured tool output carried into a single transcript record. It holds a
#: whole ``cyanrip -I`` of a 16-track disc (23 KB). At 8,000 the middle was cut, and
#: with it the one line the test of 2026-12-28 was made for (TASKS R471).
MAX_TOOL_OUTPUT_CHARS: int = 32_000

#: Grace on top of `CYANRIP_VERB_TIMEOUT_S` before the runner stops waiting for
#: its own helper thread. `run_capture` enforces the timeout itself and kills the
#: child, so this only fires when the child is **unreapable** — wedged in a drive
#: ioctl, where even SIGKILL does not land (`CLAUDE.md`, Qt threading rules). The
#: runner then reports an unreapable child and moves on rather than waiting
#: forever, which is the whole difference between a bounded run and a hung one.
CYANRIP_VERB_GRACE_S: float = 20.0

#: Outer bound on the `rig-check` verb. Its two ripper probes are each bounded at
#: `platterpus.rig_check.PROBE_TIMEOUT_S`, so this only fires when one of them is
#: unreapable — same case, same reasoning, as `CYANRIP_VERB_GRACE_S`. Generous
#: enough to cover both probes plus a cold container exec, and still finite.
RIG_CHECK_VERB_TIMEOUT_S: float = 360.0

#: Outer bound on the `probe-ripper-wrapper` verb. Its four invocations are each
#: bounded inside `deps.ripper_wrapper_probe` (12 s, the first with 8 s of
#: cold-container grace, each with 3 s after a kill), so about 70 s is its worst
#: case. This fires only when a child is unreapable, and the batch then continues.
WRAPPER_PROBE_VERB_TIMEOUT_S: float = 180.0


def _coerce_script_input(field: str, current: object, raw: str) -> tuple[object, str]:
    """:func:`_coerce_setting` for a value a script is trying to WRITE, logged if refused.

    A script's ``set read_offset abc`` is invalid input refused at the boundary
    exactly as ``set read_offset 99999`` is — one by the coercer, one by the
    validator — and CLAUDE.md requires both to reach the log. The validator's
    refusals are logged by ``settings_validation.field_error``; this logs the
    coercer's, through the same :func:`~platterpus.settings_validation.log_refusal`
    so the two read as one kind of line (2026-09-28, the round-28 Full run, whose
    five scripted refusals wrote nothing to the log).

    Used by ``set`` and ``expect-refused`` — the verbs whose value is an input to
    a setting. NOT by ``expect``: its value is an assertion operand, and a typo
    there is a broken script step, recorded as an ERROR in the transcript.
    """
    from platterpus.settings_validation import log_refusal

    coerced, problem = _coerce_setting(current, raw)
    if problem:
        log_refusal(field, raw, problem)
    return coerced, problem


def _validation_error_for(candidate: object, field: str) -> str:
    """The validator's own complaint about ``field``, or ``""`` if it has none.

    Delegates to :func:`settings_validation.field_error` rather than re-checking
    anything: a second copy of a safety check is a second thing to drift, and the
    same function answers for every control that saves one setting at a time.
    """
    from platterpus.config import Config
    from platterpus.settings_validation import field_error

    if not isinstance(candidate, Config):
        return "not a settings object"
    return field_error(candidate, field)


#: The MusicBrainz release picker's window title, used to point a blocked `rip`
#: at the verb that actually answers it.
#:
#: **A second description of one fact, which is only safe because a test ties
#: them**: `tests/test_uiscript_runner.py` asserts this equals the title
#: `ui.release_picker.ReleasePicker` really sets. Read here rather than imported
#: because `rip`'s guard runs on every rip step and must not pull a widget module
#: in to compare a string.
_RELEASE_PICKER_TITLE: Final[str] = "Pick a MusicBrainz release"


@dataclass
class _CyanripJob:
    """A `cyanrip` verb running on a helper thread, watched by the tick.

    **Why a thread at all.** ``run_capture`` can take up to five minutes, and
    ``CLAUDE.md``'s never-block rule has no case exemption: five minutes of a
    dead window is exactly the "Not Responding" the maintainer reports on sight.
    The first version of this verb ran it inline and justified it in a comment —
    the shape this project has an explicit rule against (*a comment where a check
    belongs is not a fix*).

    **Why not a QThread.** Nothing here needs a Qt event loop; a daemon thread
    reporting back through a value the tick polls is the lighter of the two
    options ``CLAUDE.md`` permits, and it carries none of the ownership
    obligations a ``QThread`` slot would (``tests/test_qthread_ownership.py``).

    **Publication.** The worker writes ``result``/``error`` and *then* sets
    ``done``; the tick reads them only after seeing ``done``. That ordering is
    the whole synchronisation — no lock, and no field read before it is written.
    """

    step: Step
    argv: list[str]
    started: float
    done: threading.Event
    result: tuple[int, str] | None = None
    error: str = ""
    #: The folder the ripper ran in, recorded beside the argv: a relative `-D`
    #: in the argv means nothing without it. ``None`` only for a job a test builds.
    cwd: Path | None = None
    #: What a placeholder could not send (`expand_identity`), recorded with the argv.
    note: str = ""
    #: The kill bound this job was started under (`cyanrip-timeout`), kept with
    #: the job so the tick's unreapable-child check waits the same bound.
    timeout_s: float = CYANRIP_VERB_TIMEOUT_S
    #: Started by `cyanrip-alongside` while an app rip reads (the fork's Q): its
    #: drive is the app rip's, so a kill of this job never frees the drive.
    alongside: bool = False
    #: `cyanrip-timeout N planned` came before it: its kill is the test (R313,
    #: R390), so `run_capture` records the kill as info and the step as info.
    kill_planned: bool = False
    #: A file the step told the ripper to read is not there, so it was not started.
    never_ran: bool = False
    #: What a `--read-c2` command learned about the drive (R322), read off the GUI
    #: thread with the result. ``None`` when it did not ask.
    c2: C2Result | None = None
    #: The ripper's lines as they came, kept only for a step that must know how far
    #: it has got (`press-eject-in-search`, R507). Appended on a reading thread.
    heard: list[str] = field(default_factory=list)


@dataclass
class _RigCheckJob:
    """A `rig-check` verb running on a helper thread, watched by the tick.

    Same shape and same reasoning as :class:`_CyanripJob` — the seam check runs
    the ripper twice (``-v``, then a ``-j`` probe), so it is subprocess work and
    the never-block rule applies with no case exemption.

    It is a *separate* job type rather than a reuse of ``_CyanripJob`` because
    the two carry different results: a cyanrip call yields ``(exit, output)``
    that ``expect-cyanrip`` / ``expect-exit`` then assert against, and letting a
    rig check overwrite ``_last_cyanrip_exit`` would silently change what a
    following assertion was talking about.
    """

    step: Step
    out_dir: Path
    album_dir: Path | None
    started: float
    done: threading.Event
    #: Exit code of the check: 0 when nothing FAILed. ``None`` means the worker
    #: died before producing one — tri-state, never written as 0.
    code: int | None = None
    lines: list[str] = field(default_factory=list)
    error: str = ""


@dataclass
class _WrapperProbeJob:
    """A `probe-ripper-wrapper` verb running on a helper thread, watched by the tick.

    Same reasoning as :class:`_RigCheckJob`. The probe spawns the host wrapper up
    to four times, each bounded, so it is subprocess work and the never-block rule
    applies. **It used to run straight from the tick, and the tick runs on the GUI
    thread**, because the runner's ``QTimer`` lives there: up to about seventy
    seconds of a frozen window during an acceptance run, under a docstring that
    said it ran on the runner's own thread (found 2026-09-25 by the TASKS triage).
    """

    step: Step
    started: float
    done: threading.Event
    report: WrapperReport | None = None
    error: str = ""


def _preflight(steps: list[Step]) -> list[str]:
    """Every step that cannot run as written, found before step 1 runs.

    Two kinds, and both were learned the same way — from a long hardware batch
    discovering at step N what the file already said at parse time.

    **`cyanrip` steps the sanitiser will refuse.** Reruns the **real** sanitiser
    rather than a summary of its rules — a second description of what is refused
    would drift from the guard the first time either changed, and the wrong copy
    is the one the operator would be reading. Found while validating the cyanrip
    fork's returned round-8 script: three of their six ripper tests would have
    been refused, and nothing would have said so until each one's turn came round.

    **Verbs with no handler.** Added 2026-08-24. The verb table can mark a verb
    unimplemented and the generated reference prints `NOT IMPLEMENTED`, but that
    is only read by whoever reads it: the full-acceptance script used
    `expect-status` and found out at **step 179 of 288, 1h 49m in**, because the
    handler lookup happens at dispatch. The check that fixes it was already here,
    one function wide, doing the identical job for a different verb — the same
    shape as `docs/testing.md` §5.o (enforce a rule across the surface, not at the
    place it was learned) and as the `-V` half-contract lesson, where the evidence
    sat in a committed file for a full round. The principle: *an unattended run
    that dies two-thirds through is worse than one that never started.*

    Does **not** filter or reorder the run. Those steps still execute and still
    record their own failures in place; this only moves the *notice* earlier — the
    file's contract is that a bad step never stops the batch.
    """
    problems: list[str] = []
    for step in steps:
        if not step.ok:
            continue
        verb = VERBS.get(step.verb)
        if verb is not None and not verb.implemented:
            problems.append(
                f"L{step.line_no}: {step.source} — '{step.verb}' is in the verb "
                "table with no handler, so this step will ERROR. See the "
                "'NOT IMPLEMENTED' rows in docs/script-language.md"
            )
            continue
        if step.verb not in ("cyanrip", "cyanrip-alongside"):
            continue
        refusal = sanitise_cyanrip_args(args_as_preflight_sees_them(list(step.args)))
        if refusal is not None:
            problems.append(f"L{step.line_no}: {step.source} — {refusal}")
    return problems


class ScriptRunner(
    ArtifactVerbsMixin,
    FileNameVerbsMixin,
    BlockVerbsMixin,
    ProbeVerbsMixin,
    PermutationVerbsMixin,
    PregapVerbsMixin,
    OffsetVerbsMixin,
    UnknownDiscVerbsMixin,
    AppLogVerbsMixin,
    HealthVerbsMixin,
    DriveSpeedVerbsMixin,
    SpeedCheckVerbsMixin,
    DriveDeclaredVerbsMixin,
    DriveFreeVerbsMixin,
    DriveStateVerbsMixin,
    AccurateStreamVerbsMixin,
    DamagedReadVerbsMixin,
    CtdbSubmissionVerbsMixin,
    AlongsideVerbsMixin,
    FolderFilesVerbsMixin,
    LockedEjectVerbsMixin,
    SearchEjectVerbsMixin,
    ForceStopVerbsMixin,
    TwoRipsVerbsMixin,
    EstimateVerbsMixin,
    WalkthroughVerbsMixin,
    BurstVerbsMixin,
    InstallVerbsMixin,
    RipperBuildVerbsMixin,
    TimingVerbsMixin,
    AccuracyVerbsMixin,
    ScanVerbsMixin,
    OpenCloseVerbsMixin,
    DeemphasisVerbsMixin,
    ControlVerbsMixin,
    RecordVerbsMixin,
    UnansweredDialogGuardMixin,
    DependencyVerbsMixin,
    DiscSwapVerbsMixin,
    DiscNeedVerbsMixin,
    DiscLoopVerbsMixin,
    DiscPartVerbsMixin,
    StopTrackVerbsMixin,
    DriveGoneStopMixin,
    RunFolderWatchMixin,
    RunNoticeMixin,
    TranscriptSoFarMixin,
    QObject,
):
    """Runs parsed steps against a live MainWindow, one per event-loop tick.

    The window is passed in rather than discovered, so tests can drive a real
    ``MainWindow`` built by the existing fixture and nothing has to guess which
    top-level is "the app".
    """

    #: Emitted after each step with its :class:`StepRecord`. Payload is typed
    #: `object` because Qt's queued connections force it (CLAUDE.md typing rule).
    step_recorded = Signal(object)  # StepRecord
    #: A line for the console now, mid-step: `swap-disc`'s instruction (R260).
    announced = Signal(str)
    #: Emitted once, with the finished :class:`RunReport`.
    finished = Signal(object)  # RunReport

    def __init__(self, window: QWidget, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._window: QWidget = window
        self._steps: list[Step] = []
        self._index: int = 0
        self._report: RunReport = RunReport(started_at="", app_version=__version__)
        # TIER / PRUNE STATE (round 18's procedure, scaffolding). Declared here and
        # annotated rather than sprung into existence by a handler, so a reader sees
        # the runner's whole state in one place — and so `mypy` sees it too.
        #: Tier of the block currently being executed; `None` until a `tier` verb.
        self._tier: int | None = None
        #: Label of that block. `needs` refers to these.
        self._tier_label: str = ""
        #: What the current block depends on, from the last `needs` verb.
        self._needs: tuple[str, ...] = ()
        #: Which labelled blocks have failed, so dependents can be pruned.
        self._prune: PruneLedger = PruneLedger()
        #: The run size chosen for this run (`set_run_size`), and the size the
        #: current section declared with `run-size`. ``None`` before any
        #: declaration, which every size runs.
        self._run_size: str = run_sizes.DEFAULT
        self._declared_size: str | None = None
        #: The read offset `set-drive-offset` set in this run, for
        #: `expect-drive-offset` and the `(offset)` placeholder. ``None`` until set.
        self._drive_offset: int | None = None
        #: `record-timing` results by label, and why the current section's
        #: steps are not run once `skip-if-same-build` found one build (""
        #: while they run). Both are `timing_verbs.py`'s; `start` resets them.
        self._timings: dict[str, TimingRecord] = {}
        self._same_build_skip: str = ""
        #: `record-accuracy` results by label (`accuracy_verbs.py`, section P6);
        #: `start` resets them, as it does the timings.
        self._accuracies: dict[str, AccuracyRecord] = {}
        #: The values `keep` recorded, by setting, for `expect-kept` (TASKS R189).
        self._kept: dict[str, object] = {}
        #: The test this run is and its blocks (`name_test`), the blocks its
        #: `run-block` lines expanded, and each label's run count (TASKS R188).
        self._test_name: str = ""
        self._test_blocks: tuple[str, ...] = ()
        self._expanded_blocks: tuple[str, ...] = ()
        self._repeat_runs: dict[str, int] = {}
        self._artifact_dir: Path | None = None
        #: Set by :meth:`contain_in`: the folder this run writes into instead of
        #: its own stamped one, and whether it still builds a bundle of its own.
        self._contained_dir: Path | None = None
        self._builds_own_bundle: bool = True
        #: The script file's name, for the word this run's own bundle carries
        #: (`evidence_bundle.bundle_kind`, TASKS R270); "" for a pasted batch.
        self._script_file_name: str = ""
        #: The daemon thread building this run's single-file evidence bundle, kept
        #: so the unattended-quit helper can WAIT for it. Retained rather than
        #: fire-and-forget: `_write_run_bundle` archives the app log (megabytes,
        #: with rotations) plus every screenshot the run took, and the quit helper
        #: ticks once a second — measured at **215 ms for 169 files** on the
        #: 2026-08-24 overnight run, i.e. it finished with under a second to spare
        #: on a run whose bundle is the entire deliverable. A plain `threading`
        #: thread, not a QThread, so retaining it carries none of the `~QThread()`
        #: hazard and abandoning it at exit is safe.
        self._bundle_thread: threading.Thread | None = None
        #: The drive of each `cyanrip` call this run stopped while it read ("" for
        #: one that named none), whose in-container reader is stopped in the
        #: background: the bundle waits for each to let go before packing (R258).
        self._readers_to_release: list[str] = []
        #: Set while a `wait`-family step is pending; the tick returns early
        #: until the deadline passes. This is what keeps waiting non-blocking.
        self._deadline: float | None = None
        self._deadline_step: Step | None = None
        self._deadline_started: float = 0.0
        self._deadline_predicate: Callable[[], bool] | None = None
        #: Set by a predicate that does real work (today: `pick-release`) so the
        #: transcript records *what it did* rather than a bare "ok". Cleared when
        #: the deadline is armed, so one verb's result can never be reported
        #: against the next.
        self._deadline_outcome: Outcome = Outcome.PASS
        self._deadline_detail: str = ""
        #: Replaces the generic "still not finished after Ns" when a verb can say
        #: something more useful about having run out of time.
        self._deadline_timeout_detail: str = ""
        #: How to stop what a waiting verb started, when the wait ends without
        #: its answer: the run is stopped, or the deadline passes. A verb that
        #: spawns a child sets it after arming (today: `cache-probe`, whose
        #: `cd-paranoia -A` would otherwise go on reading the drive for up to ten
        #: minutes after the step was recorded). CLAUDE.md rule 9: abandoning a
        #: helper thread is safe only when the child it waits on is killed.
        #: Cleared on arming, like the fields above.
        self._deadline_cancel: Callable[[], None] | None = None
        #: `pick-release` phase 2: `(mbid, title, row, of_total)` once a release
        #: has been chosen and the verb is waiting for the track table to fill.
        #: `None` means no choice has been made on this arming yet. Cleared in
        #: `_arm_deadline` for the same reason the two fields above are — one
        #: verb's half-finished state must never grade the next one.
        self._picked_release: tuple[str, str, int, int] | None = None
        #: The last `cyanrip` invocation, so `expect-cyanrip` / `expect-exit`
        #: assert against what actually ran rather than re-running it.
        # Whether the most recent `rip` step pressed Start; `cancel-rip` stops
        # only such a rip (see `_do_rip`), and a run that stops early cancels it
        # (`_cancel_own_rip`). `_last_rip_step` is that step, for the record.
        self._last_rip_step_started: bool = False
        self._last_rip_step: Step | None = None
        # The window's parsed log when this run last asked for a rip (`_do_rip`).
        self._rip_log_when_requested: object = _NO_RIP_REQUESTED
        # Set by `wait-for-rip`: a wait that times out with the rip still reading
        # ends the run (`_service_deadline`).
        self._deadline_ends_run_on_timeout: bool = False
        # `wait-for-rip`'s own number: the time the script expected the rip to
        # take, past which the wait goes on to the ceiling (R253). None for every
        # other wait.
        self._deadline_expected_s: float | None = None
        self._deadline_overran_logged: bool = False
        self._last_cyanrip_exit: int | None = None
        self._last_cyanrip_output: str = ""
        self._last_cyanrip_argv: list[str] = []
        #: True only inside `cyanrip-alongside`'s call of `_do_cyanrip` (Q).
        self._cyanrip_alongside: bool = False
        #: The installed ripper's build tag, LATCHED — set the first time any
        #: `cyanrip` verb's output yields one, updated if a later one yields a
        #: different one, and **never cleared**. `(ripper)` reads this and not
        #: `_last_cyanrip_output`, which is deliberately invalidated by the very
        #: next `cyanrip` step (a refusal, a timeout, or just a different
        #: command) so that `expect-cyanrip`/`expect-exit` can never grade a
        #: subject two commands old. Those are opposite requirements on one
        #: field, and in 0.6.17 the assertion half won: the section-C cache-probe
        #: timeout wrote `job.error` into the slot, so both `album … (ripper)`
        #: steps in section A's own script failed with "no build tag has been
        #: captured yet" — while the banner they needed had been captured 20
        #: minutes earlier and thrown away. The rip then used the default album
        #: title, which is how a cancelled rip's two FLACs landed in the real
        #: album folder and produced an overwrite prompt nobody expected.
        #: Identity is a property of the *installed binary*, not of the last
        #: command; it gets its own field so no assertion's bookkeeping can
        #: reach it.
        self._ripper_build_tag: str = ""
        #: The fork's own number for that build (41 for ``.41``), latched with it.
        self._ripper_build_number: int | None = None
        #: The `cyanrip` verb currently running on a helper thread, if any. While
        #: this is set the tick services it instead of advancing, which is what
        #: keeps a five-minute ripper call off the GUI thread.
        self._pending_cyanrip: _CyanripJob | None = None
        #: How long a `cyanrip` step may run before it is killed; the
        #: `cyanrip-timeout` verb sets it for the rest of a run (TASKS R123).
        self._cyanrip_timeout_s: float = CYANRIP_VERB_TIMEOUT_S
        #: The next `cyanrip` step's kill is the test (``cyanrip-timeout N
        #: planned``, X4; TASKS R313). Consumed by that step when it starts,
        #: whatever its end, and carried on its job (R390).
        self._cyanrip_kill_planned: bool = False
        #: The fork's release manifest D3 (`expect-newest-pair`) read this run, so a
        #: later grade can place the build under review (TASKS R389).
        self._fork_manifest_read: RipperManifest | None = None
        #: The folders this run's `cyanrip -D` steps wrote, in order, so the run's
        #: bundle carries each rip's own log, cue and record
        #: (`uiscript/scripted_rip_dirs.py`, 2026-11-04).
        self._scripted_rip_dirs: list[Path] = []
        self._pending_rig_check: _RigCheckJob | None = None
        self._pending_wrapper_probe: _WrapperProbeJob | None = None
        self._timer: QTimer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)

    # --- Public surface ------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    @property
    def cyanrip_in_flight(self) -> bool:
        """Whether a ``cyanrip`` verb's child is running (it may hold a drive)."""
        return self._pending_cyanrip is not None

    @property
    def estimate(self) -> str:
        """The estimate the current run started with; "" before any run."""
        return self._report.estimate

    def start(
        self,
        steps: list[Step],
        *,
        source: str = "",
    ) -> None:
        """Begin a run.

        ``source`` is the script exactly as pasted. It is carried into the report
        so a failure is reproducible by whoever reads it — recording *which* step
        failed without recording *what was asked of it* is half a bug report.
        """
        if self.running:
            log.warning("script runner asked to start while already running; ignored")
            return
        # `run-block` lines become the steps they run (TASKS R188), first, so the
        # preflight, the estimate and the run sizes below all see those steps.
        self._steps = self._expand_blocks(steps)
        self._index = 0
        self._artifact_dir = None
        self._deadline = None
        self._opened_target = ""
        self._pending_cyanrip = None
        self._cyanrip_timeout_s = CYANRIP_VERB_TIMEOUT_S
        self._cyanrip_kill_planned = False
        self._fork_manifest_read = None
        self._scripted_rip_dirs = []
        self._readers_to_release = []
        # A new run starts with no tier, no dependency and an empty ledger. Reset
        # explicitly: a ledger surviving into the next run would prune steps on the
        # strength of a failure in a different script, and report it as a
        # prerequisite the reader cannot find.
        self._tier = None
        self._tier_label = ""
        self._needs = ()
        self._prune = PruneLedger()
        # The CHOSEN size survives into the run (it was set before `start`); the
        # DECLARED one does not, or a new run would begin inside the last run's
        # final section.
        self._declared_size = None
        self._drive_offset = None
        self._timings = {}
        self._drive_speed_probes = []
        self._declared_snapshots = {}
        self._folder_snapshots = {}
        self._last_ctdb_dry_run = None  # R43: the dry run expect-ctdb-submission reads
        self._reset_search_press()
        self._same_build_skip = ""
        self._accuracies = {}
        self._reset_swap_state()
        self._reset_drive_gone()
        self._reset_run_folders()
        self._reset_transcript()
        # TASKS R388: every need open, no disc read, no set disc's rip kept.
        self._reset_disc_needs()
        self._reset_disc_parts()
        self._kept = {}
        self._report = RunReport(
            started_at=datetime.now(UTC).isoformat(timespec="seconds"),
            app_version=__version__,
            script_source=source,
            preflight=_preflight(self._steps),
            run_size=self._run_size,
            test_name=self._test_name,
            blocks=self._test_blocks + self._expanded_blocks,
        )
        log.info("ui script run starting: %d step(s)", len(self._steps))
        # D6: how long it should take, before step 1, in the log and the record.
        self._report.estimate, figure = estimate_and_figure_for_window(
            self._window,
            self._steps,
            run_size=self._run_size,
            tick_s=TICK_MS / 1000,
            wait_cap_s=MAX_WAIT_S,
        )
        # Kept for the console's running "Section 7 of 33" line, and recorded
        # as numbers per section for the comparison with the time taken (R263).
        self._begin_progress(figure)
        self._record_estimate(figure, line=0, sentence=self._report.estimate)
        log.info("ui script %s", self._report.estimate)
        for problem in self._report.preflight:
            # WARNING, not debug: this is a finding about the batch about to run,
            # and it must be in the log file a bug report carries.
            log.warning("ui script preflight: %s", problem)
        # Windows quiet and the unanswered-dialog guard armed for the run's
        # length (`unanswered_dialog_guard.py`); every way out puts it back.
        self._begin_quiet_run()
        self._timer.start()

    def stop(
        self, reason: str = "stopped by the user", *, cancel_by: str = BY_RUN_ENDED
    ) -> None:
        """End the run now, marking every unreached step as skipped.

        The remaining steps are recorded rather than dropped: "we never got
        there" and "it passed" must not look the same in the transcript. A rip
        this run started and is still reading is cancelled
        (:meth:`_cancel_own_rip`), naming ``cancel_by`` as who (R62).
        """
        if not self.running:
            return
        self._timer.stop()
        self._reset_drive_gone()
        self._cancel_own_rip(reason, cancel_by)
        # A ripper call still in flight must be KILLED, not merely forgotten: a
        # `cancel()` that only drops a reference is the false promise CLAUDE.md
        # names. The helper thread is a daemon, so once its child dies the thread
        # ends; if the child is unreapable the thread is abandoned deliberately,
        # which is safe precisely because it is not a QThread.
        if self._pending_cyanrip is not None:
            from platterpus.adapters.rip_backend import cancel_script_ripper_step

            log.info("ui script stopping with a cyanrip call in flight; killing it")
            cancel_script_ripper_step()  # the step's own slot (TASKS R371)
            self._free_reader(
                self._pending_cyanrip, "ui script stopped with a cyanrip call in flight"
            )
            self._report.steps.append(
                StepRecord(
                    self._pending_cyanrip.step.line_no,
                    self._pending_cyanrip.step.source,
                    Outcome.ERROR,
                    "stopped while this command was still running; the child was "
                    "sent a kill. Its exit code is null, not 0.",
                    time.monotonic() - self._pending_cyanrip.started,
                )
            )
            self._pending_cyanrip = None
        # A seam check in flight is recorded as stopped rather than dropped. Its
        # probes are bounded and its thread is a daemon, so abandoning it is safe;
        # what is NOT safe is letting the transcript end with no row for a step
        # that started, because a run that stopped mid-check and a run that never
        # reached the check read identically.
        if self._pending_rig_check is not None:
            job = self._pending_rig_check
            log.info("ui script stopping with a rig check in flight; abandoning it")
            self._report.steps.append(
                StepRecord(
                    job.step.line_no,
                    job.step.source,
                    Outcome.ERROR,
                    "stopped while the seam check was still running; its exit code "
                    f"is null, not 0. Partial output is under {job.out_dir}.",
                    time.monotonic() - job.started,
                )
            )
            self._pending_rig_check = None
        # The wrapper probe likewise: bounded children, a daemon thread, and a row
        # in the transcript so a stop mid-probe does not read as a probe never run.
        if self._pending_wrapper_probe is not None:
            probe_job = self._pending_wrapper_probe
            log.info("ui script stopping with a wrapper probe in flight; abandoning it")
            self._report.steps.append(
                StepRecord(
                    probe_job.step.line_no,
                    probe_job.step.source,
                    Outcome.INFO,
                    "stopped while the wrapper probe was still running; recorded as "
                    "not determined, which is not a pass",
                    time.monotonic() - probe_job.started,
                )
            )
            self._pending_wrapper_probe = None
        # A step WAITING when the run stopped (`wait-for-rip`, `answer-dialog`,
        # `open dependencies`, …) has left the queue, so the loop below cannot
        # see it, and before 2026-09-28 it ended the transcript with no row at
        # all: a run stopped mid-wait read like a run that never reached the
        # step. It began and was prevented from finishing, which is BLOCKED.
        if self._deadline_step is not None:
            waited = time.monotonic() - self._deadline_started
            self._cancel_deadline_work()
            self._report.steps.append(
                StepRecord(
                    self._deadline_step.line_no,
                    self._deadline_step.source,
                    Outcome.BLOCKED,
                    f"stopped after {waited:.0f}s while this step was still waiting; "
                    "what it waited for was never seen, which is not a pass",
                    waited,
                )
            )
            self._deadline = None
            self._deadline_predicate = None
            self._deadline_step = None
        for step in self._steps[self._index :]:
            self._report.steps.append(
                # PREVENTED: the batch aborted, so this step wanted to run and
                # could not. Round 18's agreed token for that is BLOCKED.
                StepRecord(step.line_no, step.source, Outcome.BLOCKED)
            )
        self._report.ended_reason = reason
        log.info("ui script run ended: %s", reason)
        self._end_quiet_run()
        self._persist()
        self.finished.emit(self._report)

    def _free_reader(self, job: _CyanripJob, why: str) -> None:
        """Free a killed call's drive, and keep it so the bundle waits (R258)."""
        if job.alongside:
            # The drive is the app rip's: freeing it would stop THAT reader, the
            # rip whose result `cyanrip-alongside` measures. Its own kill stands.
            log.warning("%s beside a rip: the drive is the rip's, not freed", why)
            return
        device = _free_the_jobs_drive(job, selected_device(self._window) or "", why)
        if device is not None and device not in self._readers_to_release:
            self._readers_to_release.append(device)

    def readers_to_release(self) -> tuple[str, ...]:
        """The drives of the `cyanrip` calls this run stopped mid-read, for
        whoever packs its bundle (this runner, or the acceptance session)."""
        return tuple(self._readers_to_release)

    def _own_rip_running(self) -> bool:
        """Whether a rip is running that this script's last `rip` step started.

        One predicate for both callers that may stop a rip: `cancel-rip`, and a
        run that ends early. A rip an earlier step started, or one this script
        did not start at all, is not this run's to stop.
        """
        return (
            self._last_rip_step_started
            and getattr(self._window, "_rip_worker", None) is not None
        )

    def _cancel_own_rip(self, reason: str, by: str = BY_RUN_ENDED) -> None:
        """A rip this run started does not outlive the run. Never raises.

        Decided 2026-10-05 for the operator's runs. On 2026-10-04 the run was
        stopped from the console while section N's rip was still reading; the
        session restored the user's settings and packed its bundle in the same
        second, around a log still being written, and the rip read on with
        nobody's settings and nothing left to record it. The cancel goes through
        the window's own Cancel, as `cancel-rip` does, so the rescue and the
        wait for the log are the ones every cancel gets; the session waits for
        the rip to stop before it packs (`_on_acceptance_run_finished`).
        """
        if not self._own_rip_running():
            return
        window = self._window
        if getattr(window, "_rip_cancelled", False):
            return  # already being cancelled: a second Cancel adds nothing
        handler = getattr(window, "_on_rip_cancel", None)
        step = self._last_rip_step
        if handler is None or step is None:
            log.warning(
                "ui script run ended with its rip still reading and no way to "
                "cancel it: %s",
                reason,
            )
            return
        log.info("ui script run ended with its rip still reading; cancelling it")
        self._report.steps.append(
            StepRecord(
                step.line_no,
                step.source,
                Outcome.INFO,
                "the run ended while the rip this step started was still reading "
                f"({reason}); it was cancelled, so it does not outlive the run",
            )
        )
        try:
            handler(CancelCause(by, reason))  # who, not "the user" (TASKS R62)
        except Exception:  # noqa: BLE001 — ending a run must not raise into Qt
            log.exception("ui script: cancelling the run's rip failed")

    # --- The tick ------------------------------------------------------------

    def _tick(self) -> None:
        """Execute at most one step, then return to the event loop.

        Never raises: an exception escaping a timer slot crosses into Qt's C++
        frame, where PySide6's behaviour is version-dependent and at worst
        aborts. Any failure becomes an ERROR record instead.
        """
        try:
            self._look_at_run_folders()  # every tick, whatever step waits (R436)
            # Before anything else, every tick: a dialog nobody answers must not
            # hold the run, whatever step is waiting (`unanswered_dialog_guard`).
            self._close_dialog_nobody_answered()
            # An in-flight ripper call outranks everything: it holds this step
            # open, and advancing past it would record the NEXT step's outcome
            # against a command that had not finished.
            if self._pending_cyanrip is not None:
                self._service_cyanrip()
                return
            if self._pending_rig_check is not None:
                self._service_rig_check()
                return
            if self._pending_wrapper_probe is not None:
                self._service_wrapper_probe()
                return
            if self._deadline is not None:
                self._service_deadline()
                return
            if self._index >= len(self._steps):
                self._timer.stop()
                log.info("ui script run finished: %s", self._report.counts())
                self._end_quiet_run()
                self._persist()
                self.finished.emit(self._report)
                return
            if self._drive_gone_holds():
                return  # its drive has gone: wait for it, or the run has stopped
            step = self._steps[self._index]
            self._index += 1
            self._execute(step)
        except Exception as exc:  # noqa: BLE001 — a runner fault must not abort Qt
            log.exception("ui script runner fault")
            self._record(
                self._steps[max(self._index - 1, 0)],
                Outcome.ERROR,
                f"runner fault: {exc!r}",
            )

    def _service_deadline(self) -> None:
        """Handle a pending `wait` / `wait-for-rip` without blocking."""
        assert self._deadline is not None  # noqa: S101 — narrows for mypy; the tick calls this only while a deadline is set
        step = self._deadline_step
        assert step is not None  # noqa: S101 — narrows for mypy; set together with the deadline
        now = time.monotonic()
        # A predicate that RAISES must end the step, not be retried every tick.
        # On the rig one `AttributeError` inside `pick-release` was re-recorded
        # **25 times** for a single line, because `_tick`'s catch-all logged it
        # and returned with the deadline still armed — so the next tick called
        # the same broken predicate again, and the only thing that stopped it
        # was a human clicking the dialog. A transcript with 25 identical ERROR
        # rows for one step also buries every other finding in the run.
        try:
            satisfied = (
                self._deadline_predicate is not None and self._deadline_predicate()
            )
        except Exception as exc:  # noqa: BLE001 — a faulty predicate ends its step
            log.exception("ui script deadline predicate faulted")
            elapsed = now - self._deadline_started
            self._cancel_deadline_work()
            self._deadline = None
            self._deadline_predicate = None
            self._deadline_step = None
            self._record(
                step,
                Outcome.ERROR,
                f"the wait's own check faulted and the step was ended rather "
                f"than retried: {exc!r}",
                elapsed=elapsed,
            )
            return
        expected = self._deadline_expected_s
        if (
            not satisfied
            and expected is not None
            and not self._deadline_overran_logged
            and now - self._deadline_started > expected
        ):
            # Said once, as it happens, so a person reading the live log at 5 am
            # sees why the run has not moved on: the rip is past what the script
            # expected and is still within what it is allowed (R253).
            self._deadline_overran_logged = True
            log.info(
                "ui script L%s: the rip is still reading past the %.0fs this step "
                "expected; waiting on, as its own limits allow, up to the %.0fs "
                "ceiling",
                step.line_no,
                expected,
                self._deadline - self._deadline_started,
            )
        if satisfied or now >= self._deadline:
            elapsed = now - self._deadline_started
            timed_out = not satisfied and self._deadline_predicate is not None
            if satisfied and expected is not None and elapsed > expected:
                self._deadline_detail = (
                    f"{self._deadline_detail} [the rip took {elapsed:.0f}s, past the "
                    f"{expected:.0f}s this step expected; the wait followed it, as "
                    "its own limits allowed, within the "
                    f"{self._deadline - self._deadline_started:.0f}s ceiling]"
                ).strip()
            ends_run = timed_out and self._deadline_ends_run_on_timeout
            self._deadline = None
            self._deadline_predicate = None
            self._deadline_step = None
            if timed_out:
                self._cancel_deadline_work()
                self._record(
                    step,
                    Outcome.FAIL,
                    self._deadline_timeout_detail
                    or f"still not finished after {elapsed:.0f}s",
                    elapsed=elapsed,
                )
                if ends_run:
                    # The rip is still reading, so every step after this one runs
                    # against a live drive and grades the wrong rip. On 2026-10-04
                    # section F's six-hour wait ran out, and H and I then failed
                    # against F's rip; I's `cancel-rip` stopped it. Nothing after
                    # F was evidence. A finding does not stop a run; a run that
                    # can no longer measure what its steps claim does.
                    self.stop(
                        f"`{step.source}` (L{step.line_no}) ran out with the rip "
                        "still reading, so no later step could be graded against a "
                        "finished rip; the run ends here",
                        cancel_by=BY_TIME_LIMIT,
                    )
            else:
                self._record(
                    step,
                    self._deadline_outcome,
                    self._deadline_detail,
                    elapsed=elapsed,
                )

    def _cancel_deadline_work(self) -> None:
        """Stop what the waiting verb started, if it said how. Never raises."""
        cancel, self._deadline_cancel = self._deadline_cancel, None
        if cancel is None:
            return
        try:
            cancel()
        except Exception:  # noqa: BLE001 — a failed kill must not end the run
            log.exception("ui script: stopping a waiting step's work failed")

    def _arm_deadline(
        self,
        step: Step,
        seconds: float,
        predicate: Callable[[], bool] | None = None,
    ) -> None:
        self._deadline_started = time.monotonic()
        self._deadline = self._deadline_started + seconds
        self._deadline_step = step
        self._deadline_predicate = predicate
        # Reset per arming, so a previous verb's result can never be reported
        # against this one — the same defect class as the stale `cyanrip`
        # invocation that graded a step two lines earlier (0.6.12b2).
        self._deadline_outcome = Outcome.PASS
        self._deadline_detail = ""
        self._deadline_timeout_detail = ""
        self._deadline_cancel = None
        self._deadline_ends_run_on_timeout = False
        self._deadline_expected_s = None
        self._deadline_overran_logged = False
        self._picked_release = None

    def _record(
        self,
        step: Step,
        outcome: Outcome,
        detail: str = "",
        *,
        elapsed: float = 0.0,
        artifact: str = "",
        declined_by_size: bool = False,
    ) -> None:
        structural = step.verb in _STRUCTURAL_VERBS
        # Before a sweep turns its failures into observations: the drive is just
        # as gone (`drive_gone_stop`, TASKS R419).
        self._step_may_have_met_a_gone_drive(step, outcome)
        # TIER 4 ASSERTS NOTHING, AND THE ENGINE GUARANTEES THAT — not the script
        # author. Round 19 lap 1 §5.1: *"`tier 4 sweep` runs, records, and asserts
        # NOTHING. Every step it contains reports `INFO`, whatever happens. It has
        # no `PASS` and no `FAIL`."* A sweep exists to characterise behaviour the
        # run is not yet entitled to have an opinion about, so its verdicts are
        # converted to observations here, at the one chokepoint every outcome
        # passes through. Doing it per-verb would be N places to forget.
        #
        # THE ORIGINAL OUTCOME IS KEPT IN THE DETAIL, never dropped: a sweep row
        # that merely says "info" has thrown away the most interesting thing it
        # learned, and this project's rule is that a deliberate drop is counted
        # and marked rather than silent. The row reads `[ info ] ... would have
        # been assertion-failed: <detail>`, which is the sentence the next round
        # actually wants.
        # ONLY VERDICTS ARE CONVERTED. A sweep step that was pruned, declined or
        # unreachable never ran, and reporting *that* as `INFO` would claim data
        # was gathered from a step that produced none — the skipped-reads-like-
        # passed defect, arriving through the fix for it. A sweep may not assert;
        # it must still be able to say it did not run, and why.
        if is_sweep(self._tier) and not structural and outcome in VERDICTS:
            detail = f"would have been {CONCEPT[outcome]}: {detail}".rstrip(": ")
            outcome = Outcome.INFO
        record = StepRecord(
            step.line_no, step.source, outcome, detail, elapsed, artifact
        )
        # On the clock, for each section's start and end (TASKS R263).
        record.ended_at = datetime.now(UTC).isoformat(timespec="seconds")
        # Which tier block produced this, carried on the record so a reader of the
        # JSON can group without re-parsing the script. Empty on a run that declares
        # no tiers, which is every script today — the field arrives before its users.
        record.structural = structural
        record.tier = self._tier
        record.tier_label = self._tier_label
        record.run_size = self._declared_size
        record.declined_by_size = declined_by_size
        # A FAIL or ERROR makes this block a broken prerequisite for anything that
        # `needs` it. Only these two: a BLOCKED block established nothing, and a
        # SKIPPED one was a decision — propagating from either turns one real
        # failure into a cascade whose reported cause is two removes from the
        # defect. Same rule, and the same reason, as `abort-if-failed`.
        #
        # A sweep block can never reach this: its outcomes are INFO by the time
        # they get here. That is the rule rather than an accident — §5.2, *"it
        # cannot prune anything, because it cannot FAIL"* — so nothing downstream
        # is ever blocked by a tier whose job is to look rather than to judge.
        if outcome in (Outcome.FAIL, Outcome.ERROR):
            self._prune.record_failure(self._tier_label)
        self._report.steps.append(record)
        if outcome is not Outcome.PASS:
            # WARNING, not DEBUG: a failing assertion in an unattended run is
            # exactly what a later bug report needs to carry.
            log.warning("ui script L%d %s: %s", step.line_no, outcome.value, detail)
        self._write_new_steps()  # so a crash leaves the steps before it (R510)
        self.step_recorded.emit(record)

    # --- Dispatch ------------------------------------------------------------

    def _execute(self, step: Step) -> None:
        if step.error:
            if verb_of(step.source) == "cyanrip":
                # A `cyanrip` line that did not parse ran nothing either (D7). A
                # parse error carries no verb, so the line's first word is read.
                self._forget_last_cyanrip_result()
            self._record(step, Outcome.ERROR, step.error)
            return
        # RUN SIZE: a step the chosen size does not include is DECLINED, recorded
        # and never dropped, so a Quick transcript still shows every section it
        # did not run. Checked before pruning and before the handler: a declined
        # step must not be reported as prevented, and must not act. Section
        # headers still run, so the transcript keeps its section boundaries, and
        # so do the structural verbs, which state the run's shape.
        if (
            step.verb not in _STRUCTURAL_VERBS
            and not _is_section_header(step)
            and not run_sizes.includes(self._run_size, self._declared_size)
        ):
            self._record(
                step,
                Outcome.SKIPPED,
                f"declined: this step is part of the {self._declared_size} run, "
                f"and this is a {self._run_size} run",
                declined_by_size=True,
            )
            return
        if self._held_back(step):
            return  # a disc swap or `skip-rest-if-failed` holds it (R260)
        if self._skip_for_same_build(step):
            return  # nothing to compare in this section; recorded N/A there
        handler = getattr(self, f"_do_{step.verb.replace('-', '_')}", None)
        if handler is None:
            self._record(step, Outcome.ERROR, f"'{step.verb}' is not implemented yet")
            return
        # PRUNING: a failure prunes its own dependents (round 18). The run keeps
        # going — halting on the first problem hides every problem behind it, and a
        # disc pass costs hours nobody gets back — but a step resting on something
        # already known broken must not report a result.
        #
        # BLOCKED, never SKIPPED, and the record NAMES the prerequisite. Round 18
        # spent its length establishing that *prevented* and *declined* are
        # different facts about a run; emitting "declined" here would claim someone
        # chose to leave this out, and would undo the round that produced the rule.
        #
        # `tier` and `needs` are exempt: they declare structure rather than test
        # anything, so pruning them would erase the record of what the pruned block
        # even was.
        if step.verb not in _STRUCTURAL_VERBS:
            blocker = self._prune.pruned_by(self._needs)
            if blocker is not None:
                self._record(
                    step,
                    Outcome.BLOCKED,
                    f"prevented: '{blocker}' failed, and this step needs it",
                )
                return
        handler(step)

    # --- Verbs: narration and pacing ----------------------------------------

    def _do_log(self, step: Step) -> None:
        # A `log --- X. title ---` line is how every committed script marks a
        # SECTION, and the severity table in `docs/testing.md` is keyed on those
        # section letters. Remember where the current one began, so
        # `abort-if-failed` can be scoped to it — see that handler for why an
        # unscoped guard inverts the acceptance-severity rule.
        message = step.joined()
        if message.startswith("--- "):
            self._section_start = len(self._report.steps)
            self._section_title = message.strip("- ").strip()
        self._record(step, Outcome.PASS, message)

    def _do_tier(self, step: Step) -> None:
        """Declare the tier and the label of the steps that follow.

        **Scaffolding for round 18's tiered procedure, and it stops short on
        purpose.** The tier number is range-checked and recorded; what tier 0
        through 4 *mean*, and which tier each section of `fullacceptance.txt`
        belongs to, are round 19's to settle with the fork. A procedure only one
        side has decided is not a procedure.

        The label is required rather than optional because it is what `needs`
        refers to: an unnamed block cannot be depended on, and a dependency
        mechanism whose targets are sometimes unnameable is one that silently
        stops applying.
        """
        tier = parse_tier(step.args[0])
        if isinstance(tier, str):
            self._record(step, Outcome.ERROR, tier)
            return
        label = " ".join(step.args[1:]).strip()
        if not label:
            self._record(step, Outcome.ERROR, "a tier block needs a label")
            return
        self._tier = tier
        self._tier_label = label
        # A NEW BLOCK INHERITS NOTHING. Without this, a block that declares no
        # `needs` silently carries the previous one's, and the case that breaks is
        # the one round 19 lap 1 §5.2 calls the only edge worth arguing about:
        # **tier 4 needs tier 0 and nothing else.** A sweep following a tier-2
        # block would inherit `needs short-rip`, so a tier-2 failure would prune
        # *the sweep whose whole purpose is to characterise that failure* — the
        # feature deleted, not by a wrong graph, but by our own leftover state.
        # The general form is this repo's own question: what else writes to the
        # field I am reading?
        self._needs = ()
        self._record(step, Outcome.PASS, f"tier {tier}: {label}")

    def _do_needs(self, step: Step) -> None:
        """Declare what the steps after this depend on.

        Recorded as PASS whether or not the prerequisite is broken — this verb
        *states* a relationship, it does not test one. The pruning happens per-step
        in the dispatch loop, so each dependent carries its own record naming the
        prerequisite, rather than one line standing in for twenty.
        """
        self._needs = tuple(a.strip() for a in step.args if a.strip())
        self._record(step, Outcome.PASS, "needs " + ", ".join(self._needs))

    def _do_run_size(self, step: Step) -> None:
        """Declare the run size of the section this line opens.

        Recorded as PASS: it states the section's size, it tests nothing. An
        unknown size is an ERROR against its own line rather than a silent
        default, because defaulting to Full would run a section the author meant
        to keep out of a Quick run, and defaulting to Quick the opposite.
        """
        size = run_sizes.parse_size(step.args[0])
        if size is None:
            self._record(
                step,
                Outcome.ERROR,
                f"'{step.args[0]}' is not a run size; use one of "
                + ", ".join(run_sizes.ORDER),
            )
            return
        self._declared_size = size
        self._record(step, Outcome.PASS, f"run size: {size} (and every larger run)")

    def _do_set_drive_offset(self, step: Step) -> None:
        """Set the read offset for the drive in this machine, and say where it came from.

        The order is the drive's own first. **The offset saved for the selected
        drive** (with offsets applied) is kept: the user or the drive wizard put it
        there, and on a drive the AccurateRip list does not carry it is the only
        value there is. **Else the AccurateRip drive list's**, the same lookup the
        app applies on a first rip. **Else FAIL**, naming the fix: a run with no
        known offset rips every track at the wrong one, and every accuracy check
        after it would fail for our reason. Read through the window's one answer
        for the selected drive (`_selected_drive_offset`) and written through the
        app's own offset writer (`_set_read_offset_override`), which validates the
        range and saves it for that drive — never another drive's value.
        """
        from platterpus.drive_profiles import OffsetSource

        window = self._window
        setter = getattr(window, "_set_read_offset_override", None)
        reader = getattr(window, "_selected_drive_offset", None)
        if not callable(setter) or not callable(reader):
            self._record(step, Outcome.ERROR, "no application window to set it on")
            return
        label, listed = drive_in_offset_list(window)
        own = getattr(reader(), "value", None)
        if isinstance(own, int):
            # Kept as it is, and NOT re-saved: writing the same value under
            # another source would read to the ledger as an independent second
            # source agreeing, and promote it to CONFIRMED on no evidence.
            source = "the offset saved for this drive"
            if listed is not None and listed != own:
                source += f" (the AccurateRip list says {listed:+d} for {label})"
            self._drive_offset = own
            self._record(step, Outcome.PASS, f"read offset {own:+d}, from {source}")
            return
        if listed is not None:
            value, source = listed, f"the AccurateRip drive list, for {label}"
        else:
            self._record(
                step,
                Outcome.FAIL,
                f"the read offset for this drive is not known: {label or 'no drive is selected'} "
                "is not in the AccurateRip drive list, and this drive has no "
                "offset saved. Set the drive up once with Settings → Set up drive…, "
                "then run again.",
            )
            return
        if not setter(value, OffsetSource.ACCURATERIP_LIST):
            self._record(step, Outcome.FAIL, f"the app refused read offset {value:+d}")
            return
        self._drive_offset = value
        self._record(step, Outcome.PASS, f"read offset {value:+d}, from {source}")

    def _do_expect_drive_offset(self, step: Step) -> None:
        """The selected drive still rips at the offset `set-drive-offset` set.

        Asked of the window's one answer for the selected drive
        (`_selected_drive_offset`), the value a Start hands cyanrip, so it fails
        if the drive was changed, its record replaced, or offsets switched off.
        With an argument it also fails unless that offset is the argument.
        """
        if self._drive_offset is None:
            self._record(
                step, Outcome.FAIL, "no set-drive-offset has run, so nothing to compare"
            )
            return
        reader = getattr(self._window, "_selected_drive_offset", None)
        if not callable(reader):
            self._record(step, Outcome.ERROR, "no application window to ask")
            return
        decision = reader()
        actual = getattr(decision, "value", None)
        # `expect-drive-offset 667`: a script written for ONE drive (the
        # over-read probe needs +667 to reach past the lead-out) names the number
        # and asks the drive's own answer, never `Config.read_offset`, which no
        # longer decides a rip's offset (`offset_config.py`, 0.7.124).
        wanted = _offset_argument(step.args[0]) if step.args else self._drive_offset
        if wanted is None:
            self._record(step, Outcome.ERROR, f"{step.args[0]!r} is not an offset")
            return
        if actual == self._drive_offset == wanted:
            self._record(step, Outcome.PASS, f"read offset {actual:+d}, applied")
            return
        self._record(
            step,
            Outcome.FAIL,
            f"the selected drive's read offset is {actual!r} "
            f"({getattr(decision, 'reason', '?')}); "
            f"set-drive-offset set {self._drive_offset:+d}"
            + (f"; this step wants {wanted:+d}" if step.args else ""),
        )

    def set_run_size(self, size: str) -> None:
        """Choose the run size for the NEXT run. Refuses a size it does not know.

        Called before :meth:`start`, like :meth:`contain_in`. A running batch is
        not resized: sections already judged would then mean a different size.
        """
        chosen = run_sizes.parse_size(size)
        if chosen is None:
            raise ValueError(f"unknown run size {size!r}")
        if self.running:
            raise RuntimeError("cannot change the run size of a running batch")
        self._run_size = chosen

    def _do_wait(self, step: Step) -> None:
        try:
            seconds = float(step.args[0])
        except ValueError:
            self._record(step, Outcome.ERROR, f"'{step.args[0]}' is not a number")
            return
        if seconds < 0:
            self._record(step, Outcome.ERROR, "a negative wait is not a wait")
            return
        # Same reasoning as `wait-for-rip` above, and fixed in the same change: the
        # comment "never a silent clamp" was right about the reporting and wrong
        # about the behaviour — it did not clamp at all, it *refused*, so the
        # script carried on immediately. A `wait` is almost always there to let
        # something settle before the next assertion, and skipping it entirely
        # turns the next step into a measurement of the wrong moment.
        capped = min(seconds, MAX_WAIT_S)
        self._arm_deadline(step, capped)
        if capped < seconds:
            note = (
                f"[CLAMPED: asked for {seconds:.0f}s, the cap is "
                f"{MAX_WAIT_S:.0f}s — waited the cap, not zero]"
            )
            log.warning("ui script L%s: wait %s", step.line_no, note)
            self._deadline_detail = note

    def _do_abort(self, step: Step) -> None:
        self._record(step, Outcome.PASS, step.joined() or "abort")
        reason = step.joined() or f"aborted at line {step.line_no}"
        # Everything after this is recorded as skipped by stop().
        self.stop(reason)

    def _do_abort_if_failed(self, step: Step) -> None:
        """Stop the batch, but ONLY if something has already failed.

        **A precondition and a finding are different things, and this file's rule
        that "a failing step does not stop the batch" is about findings.** That
        rule is right: a run that halts on the first problem hides every problem
        behind it, and a disc pass costs hours nobody gets back. It is the wrong
        rule for *"am I even testing the right binary?"* — a wrong ripper does not
        make the next six hours partially useful, it makes them **evidence about
        a different subject**, which is precisely what the handshake exists to
        prevent (`CLAUDE.md` rule 12: two artifacts from the same ripper under
        different app versions are not interchangeable evidence).

        Written because `fullacceptance.txt` **claimed** the identity section
        *"stops you in the first four seconds if you are not"* on the right build,
        and it did not — nothing but `abort` stops a batch, and the file never used
        it. A header promising a stop that cannot happen is worse than no promise:
        the cyanrip fork read that sentence and told the operator to run the file
        overnight partly on the strength of it (round 14 lap 11 §J7, which asked us
        to correct them if §A did not do what its header said — it did not).

        Counts **FAIL and ERROR, not BLOCKED** — a verb refused for want of a
        setting has not established that anything is wrong with the rig.
        """
        # SCOPED TO THE CURRENT SECTION, and that scope is the fix.
        #
        # This scanned the ENTIRE transcript, which inverts the rule the whole
        # acceptance run is graded by. `docs/testing.md`'s severity table exists
        # to say that a UX failure is recorded and **non-blocking** — and §D
        # ("dialogs open and close; annoying when wrong, not a claim about a
        # disc") is UX, sits before §E's guard, and contributes 20 steps. So one
        # dialog-plumbing FAIL in §D made the §E guard abort, skipping every
        # remaining ARCHIVAL section: six hours of drive time yielding no
        # archival evidence, on the strength of a failure the release bar says
        # to ignore.
        #
        # The scope matches what both call sites' own messages claim. L211 says
        # "the installed ripper is not the build the handshake record names";
        # L341 says "the disc was never identified". Each is a statement about
        # ITS OWN section's precondition, not about the run so far.
        #
        # Earlier failures are still COUNTED AND REPORTED, never dropped — an
        # elision that goes unmentioned reads as an absence. They just do not
        # abort.
        start = getattr(self, "_section_start", 0)
        section = self._report.steps[start:]
        failed = [r for r in section if r.outcome in (Outcome.FAIL, Outcome.ERROR)]
        earlier = [
            r
            for r in self._report.steps[:start]
            if r.outcome in (Outcome.FAIL, Outcome.ERROR)
        ]
        where = getattr(self, "_section_title", "") or "the run so far"
        earlier_note = (
            f" ({len(earlier)} earlier failure(s) outside this section are "
            "recorded and deliberately not grounds to abort — see the "
            "acceptance-severity rule)"
            if earlier
            else ""
        )
        if not failed:
            self._record(
                step,
                Outcome.PASS,
                f"no failures in the {len(section)} step(s) of {where!r} — "
                f"continuing{earlier_note}",
            )
            return
        first = failed[0]
        # The failed step's FIRST line only (`StepRecord.headline`): this sentence
        # becomes the run's `ended_reason`, which the transcript's ENDED EARLY line
        # and the closing dialog's "Why it stopped" both print under the step's
        # own full text (0.6.63's quick run printed a section-A failure 3 times).
        detail = (
            f"{len(failed)} step(s) have failed in {where!r}; the first was "
            f"L{first.line_no} ({first.source!r}: {first.headline()}). "
            + (step.joined() or "stopping rather than spending the run on it")
            + earlier_note
        )
        self._record(step, Outcome.PASS, detail)
        self.stop(detail)

    # --- Verbs: evidence -----------------------------------------------------

    def _do_screenshot(self, step: Step) -> None:
        """Render every top-level window, and record a manifest beside the PNGs.

        **The PNG is not the evidence. The manifest is.** Measured against
        PySide6 6.11.1: ``QWidget.grab()`` on a dialog that was *never shown*
        still returns a valid, non-null 59×36 pixmap, with ``isVisible()`` False
        and ``windowHandle()`` None. So a script that captured a picture and
        concluded "the dialog was on screen" would answer the maintainer's
        question **wrongly** — which is the exact class of bug this project keeps
        paying for, arriving through a new door.

        What actually distinguishes "on screen" from "constructed and never
        shown" is ``windowHandle()`` being non-None and ``isExposed()`` being
        true, plus the frame geometry lying inside a real screen. All of it is
        recorded per window, so a picker-absent verdict rests on facts rather
        than on a picture.

        Also worth stating plainly: this is *not* a desktop capture.
        ``QScreen.grabWindow()`` is unsupported on Wayland, which is the default
        on the Bazzite/Plasma 6 target, so per-widget rendering is the only thing
        that works there. The upside is that the same script runs headless in CI.

        **A picture is taken only of a window that is ON SCREEN** — and every
        window is still named in the manifest, with why it has no picture. Until
        2026-09-24 every top level was rendered, so each step of that day's run
        wrote 21-23 PNGs of which a dozen were 100-byte renders of 2x2 frames Qt
        never showed, and — worse — the step's headline ``<name>.png`` was a
        render of a HIDDEN release-picker dialog (the same 47,191 bytes at every
        step), because the list was in Qt's order and nothing was active while
        the operator was away. A render of a window nobody could see is not a
        picture of what happened; it is the "the dialog was on screen" answer
        this docstring opens by refusing, arriving through the file name.

        The headline is the main window when it is on screen (the one picture an
        operator opens), otherwise the first on-screen window.
        """
        directory = self._ensure_artifact_dir()
        if directory is None:
            self._record(step, Outcome.ERROR, "could not create the screenshot folder")
            return
        name = _safe_name(step.args[0])
        written: list[str] = []
        manifest: list[str] = []
        windows = _all_top_levels()
        shown = _photograph_order(
            [w for w in windows if _is_on_screen(w)], self._window
        )
        # THE DISPLAY WENT DARK, NOT THE APP (round 30 Full run, 2026-09-30).
        # After section F's 91-minute rip every window read `visible=True`, with
        # a platform window, and `exposed=False` — for the rest of the run, with
        # the screen-saver inhibit held throughout — so all seven post-rip steps
        # FAILED with nothing photographed. The pixels here were never a capture
        # of the screen (`grab()` renders the widget; Wayland allows nothing
        # else), so an OPEN window can still be rendered truthfully; what is lost
        # is only the proof that the display was showing it. Rendered, labelled,
        # and recorded as INFO rather than PASS, because it establishes less.
        # A window that was never shown still gets no picture (the refusal this
        # docstring opens with), and no open window at all is still a FAIL.
        unexposed = (
            []
            if shown
            else _photograph_order([w for w in windows if _is_open(w)], self._window)
        )
        shown = shown or unexposed
        # The walkthrough's numbered marks (`callout`), drawn on this picture
        # only; a mark whose window is not photographed is named below.
        callouts = self._take_callouts()
        drawn: set[int] = set()
        for index, widget in enumerate(shown):
            path = directory / (
                f"{name}.png" if index == 0 else f"{name}-{index}-{_slug(widget)}.png"
            )
            label = (
                " (RENDERED while the display was not showing it: what the app "
                "drew, not proof it was on screen)"
                if unexposed
                else ""
            )
            manifest.append(_window_manifest_line(widget) + f" -> {path.name}{label}")
            try:
                picture = self._render_with_callouts(widget, callouts, drawn)
                # Format from the ".png" suffix: QImage and QPixmap take it the same way.
                if picture.save(str(path)):
                    written.append(path.name)
            except Exception as exc:  # noqa: BLE001 — evidence is best-effort
                log.warning("screenshot of %r failed: %r", widget, exc)
                manifest.append(f"    (grab failed: {exc!r})")
        unshown = [w for w in windows if w not in shown]
        for widget in unshown:
            manifest.append(
                _window_manifest_line(widget) + " -> no picture: not on screen"
            )
        undrawn = [c for c in callouts if c.number not in drawn]
        manifest.extend(
            f"callout {c.number} ({c.wanted!r}) drawn"
            for c in callouts
            if c.number in drawn
        )
        manifest.extend(
            f"callout {c.number} ({c.wanted!r}) NOT DRAWN: its widget's window was "
            "not photographed, or the widget was hidden by then"
            for c in undrawn
        )
        # "examined 0 windows" is a distinct, recordable outcome — not a pass.
        if not manifest:
            self._record(step, Outcome.FAIL, "no top-level window existed to examine")
            return
        # The floor for the picture itself: a step that photographs nothing has
        # produced no screenshot, whatever it examined. The main window is on
        # screen for every step of a real run, so this is a finding, not noise.
        if not shown:
            self._record(
                step,
                Outcome.FAIL,
                "\n".join(
                    [
                        f"examined {len(manifest)} window(s) and none was on "
                        f"screen, so there was nothing to photograph"
                    ]
                    + manifest
                ),
            )
            return
        headline = (
            f"examined {len(windows)} window(s); NONE was on screen (the display "
            f"was not showing them), so the {len(shown)} open one(s) were rendered "
            f"instead, {len(written)} PNG(s) written — a picture of what the app "
            f"drew, not of the screen; {len(unshown)} not open, named below"
            if unexposed
            else f"examined {len(windows)} window(s); {len(shown)} on screen, "
            f"wrote {len(written)} PNG(s); {len(unshown)} not on screen, "
            f"named below without a picture"
        )
        self._record(
            step,
            # A picture missing the mark its step was given does not show what the
            # walkthrough says it shows.
            Outcome.FAIL if undrawn else (Outcome.INFO if unexposed else Outcome.PASS),
            "\n".join([headline] + manifest),
            artifact=str(directory / f"{name}.png") if written else "",
        )

    def _do_snapshot(self, step: Step) -> None:
        """Record the visible state as text — cheap, greppable, always embedded.

        **It has a FLOOR, and it did not until 2026-09-05.** Every `snapshot`
        recorded `PASS` unconditionally: 22 of them in `fullacceptance.txt`, none
        able to fail. *"Can this check be satisfied by finding nothing?"* — it
        could, and the answer looked identical to a snapshot that captured
        everything, which is the worst shape an evidence step can take. A run's
        transcript would show 22 green rows over an empty room.

        The floor is :func:`_panel_fields` returning something. It reads five
        labels off ``_disc_info_panel`` through ``getattr``, so an empty dict
        means either the window has no disc panel or every field vanished — both
        of which are findings, and neither of which is "the state was captured".
        Deliberately *not* asserting the fields' **contents**: a snapshot is
        evidence, not an assertion about what the evidence should say, and
        grading the values here would duplicate the `expect-*` verbs badly.
        """
        lines = [f"snapshot '{step.args[0]}':"]
        top = _active_dialog()
        lines.append(f"  dialog on top: {top.windowTitle() if top else '(none)'}")
        lines.append(f"  window title : {self._window.windowTitle()}")
        fields = _panel_fields(self._window)
        for label, value in fields.items():
            lines.append(f"  {label}: {value}")
        if not fields:
            lines.append(
                "  (NO PANEL FIELDS CAPTURED — this snapshot recorded nothing "
                "about the disc panel, so it is not evidence of the state it "
                "names)"
            )
            self._record(step, Outcome.FAIL, "\n".join(lines))
            return
        self._record(step, Outcome.PASS, "\n".join(lines))

    # --- Verbs: dialogs ------------------------------------------------------

    def _do_answer_dialog(self, step: Step) -> None:
        """Wait for a NAMED dialog, then answer it. The waiting is the point.

        `ok` and `cancel` answer whatever is on top at the instant they run, and
        fail when nothing is. That works for a dialog the script itself opened
        with `open`, which is synchronous. It does **not** work for a dialog
        raised as a consequence of an action, because the action only *requests*
        the work: `rip` returns as soon as the start is posted, and the
        "Album already ripped" confirmation appears a beat later. `rip` then `ok`
        is therefore a race, and it is the same defect as v0.6.17's
        `pick-release` — asserting a thing was REQUESTED when the claim needed is
        that it HAPPENED.

        Measured, 2026-08-20: section E of the cancel-path script did exactly
        this. `rip` recorded "start requested", `wait-for-rip` found no worker
        because the app was blocked on the confirmation, and **both** of that
        run's two failures followed from it — the second being `rig-check`
        grading the *cancelled* rip, since no second rip was ever produced. The
        failure message even advised adding `ok`, which would have raced.

        **Why the title is mandatory.** A bare accept in an unattended run will
        answer a dialog nobody predicted — a crash report, an overwrite prompt, a
        "disc has changed" — and there is no operator to notice it happened. So
        this verb refuses to answer anything but the dialog it was told to
        expect: a mismatching dialog is never touched, the wait continues, and
        the timeout names what was sitting there instead. That makes the step an
        assertion as well as an action, which is what stops "the script clicked
        OK on something" from being a silent outcome.

        **Three answers, not two.** ``ok``/``cancel`` call ``accept()``/
        ``reject()``, which is the whole vocabulary a two-button dialog needs. A
        dialog with three *named* choices cannot be answered that way at all —
        see the ``click=`` comment below for the measured reason — so
        ``click=<substring>`` names the button instead.
        """
        action = step.args[0].lower()
        # `click=<substring>` NAMES A BUTTON, and it exists because `ok` cannot
        # answer a multi-button dialog at all.
        #
        # `ok` calls `dialog.accept()`. On a QMessageBox built with `addButton`,
        # accept() closes the dialog but leaves `clickedButton()` as **None** — so
        # a caller written as
        #
        #     if clicked is replace_btn: ...
        #     if clicked is new_folder_btn: ...
        #     return None  # Cancel
        #
        # falls through to the CANCEL branch. `_confirm_known_overwrite` is exactly
        # that shape, so `answer-dialog ok` on "Album already ripped" would silently
        # CANCEL the rip while the transcript recorded "accepted". Found 2026-08-21
        # while writing a script that relied on it — before it shipped, and only
        # because the fall-through was read rather than assumed.
        #
        # A substring rather than a full label, so a script names the action by a
        # short stable word (`click=new`) rather than by a label's exact wording. (The
        # language does group a double-quoted value into one argument: `_tokenise`.)
        refusal = answer_dialog_action_error(step.args[0])
        if refusal is not None:
            self._record(step, Outcome.ERROR, refusal)
            return
        click_label = ""
        if action.startswith(ANSWER_DIALOG_CLICK_PREFIX):
            click_label = step.args[0][len(ANSWER_DIALOG_CLICK_PREFIX) :].strip()
        try:
            seconds = float(step.args[1])
        except ValueError:
            self._record(
                step,
                Outcome.ERROR,
                f"{step.args[1]!r} is not a number of seconds",
            )
            return
        if seconds <= 0:
            self._record(
                step,
                Outcome.ERROR,
                f"the timeout must be positive; got {seconds:g}. A zero wait is "
                "what `ok`/`cancel` already do, and it is the race this verb "
                "exists to remove.",
            )
            return
        wanted = " ".join(step.args[2:]).strip()
        if not wanted:
            self._record(
                step,
                Outcome.ERROR,
                "a title substring is required (see the verb's help)",
            )
            return
        capped = min(seconds, MAX_WAIT_S)
        accept = action == "ok"
        # Names the dialog that WAS there when time ran out. Without it a timeout
        # reads as "no dialog appeared", which is a different finding from "a
        # dialog appeared and it was not the one you named" — and only the second
        # tells you the app did something unexpected.
        seen: list[str] = []

        def answer_when_it_appears() -> bool:
            dialog = _active_dialog()
            if dialog is None:
                return False
            title = dialog.windowTitle()
            if wanted.casefold() not in title.casefold():
                # Deliberately NOT answered and deliberately not a failure yet:
                # the dialog we want may still be behind this one.
                if title not in seen:
                    seen.append(title)
                self._deadline_timeout_detail = (
                    f"waited {capped:.0f}s for a dialog matching {wanted!r} and "
                    f"never saw one; a dialog WAS open and was left untouched: "
                    f"{', '.join(repr(t) for t in seen)}. This verb refuses to "
                    f"answer a dialog it was not told to expect."
                )
                return False
            self._opened_target = ""  # answered here, so not by a later `cancel`
            if click_label:
                # The dialog we were told to expect IS on screen, so this is the
                # last chance to answer it — a refusal here ends the wait with a
                # FAIL rather than looping, because looping would just re-find
                # the same dialog and the same wrong button until the deadline,
                # then report the far less useful "never saw one".
                clicked, why = _click_named_button(dialog, click_label)
                if clicked is None:
                    self._deadline_outcome = Outcome.FAIL
                    self._deadline_detail = f"{title!r} was up but {why}"
                    return True
                self._deadline_outcome = Outcome.PASS
                self._deadline_detail = (
                    f"clicked {clicked!r} on {title!r} (matched {wanted!r})"
                )
                return True
            if accept:
                dialog.accept()
            else:
                dialog.reject()
            self._deadline_outcome = Outcome.PASS
            self._deadline_detail = (
                f"{'accepted' if accept else 'dismissed'} {title!r} "
                f"(matched {wanted!r})"
            )
            return True

        self._arm_deadline(step, capped, answer_when_it_appears)
        # `_arm_deadline` resets the timeout detail, so the no-dialog-at-all
        # message is set after it and is overwritten only if one does show up.
        self._deadline_timeout_detail = (
            f"waited {capped:.0f}s for a dialog matching {wanted!r} and no dialog "
            f"opened at all — so the action that was supposed to raise it either "
            f"did not run or did not need confirming"
        )

    def _do_expect_dialog(self, step: Step) -> None:
        wanted = step.args[0]
        dialog = _active_dialog()
        actual = dialog.windowTitle() if dialog else ""
        if wanted.lower() == "none":
            if dialog is None:
                self._record(step, Outcome.PASS, "no dialog, as expected")
            else:
                self._record(step, Outcome.FAIL, f"a dialog is open: {actual!r}")
            return
        if dialog is None:
            self._record(step, Outcome.FAIL, f"no dialog open; expected {wanted!r}")
        elif wanted.lower() in actual.lower():
            self._record(step, Outcome.PASS, f"dialog is {actual!r}")
        else:
            self._record(
                step, Outcome.FAIL, f"expected {wanted!r} but the dialog is {actual!r}"
            )

    # --- Verbs: cyanrip, for real --------------------------------------------

    def _forget_last_cyanrip_result(self) -> None:
        """No `cyanrip` command has a result until this step's own one runs.

        **Called FIRST by every `cyanrip` step, before anything can refuse it.** The
        round-8 fix cleared it at each refusal that existed then; a later one
        (`(offset)` unexpandable, 2026-09-24) and a malformed line did not, so the
        next `expect-exit` graded the command before them (TASKS row D7). Clearing
        first makes every early return safe, including the next one added.
        """
        self._last_cyanrip_argv = []
        self._last_cyanrip_output = ""
        self._last_cyanrip_exit = None

    def _do_cyanrip_timeout(self, step: Step) -> None:
        """``cyanrip-timeout <seconds>``: the kill bound of later `cyanrip` steps.

        A scripted rip of two tracks (``track3abba.txt``) can outlast the 300 s a
        probe needs, and being killed at 300 s would lose the measurement. Over
        the rip cap is clamped and said, as ``wait-for-rip`` does; a value that
        is not a whole number of seconds from 1 is refused at the boundary.
        """
        text = step.args[0]
        planned = len(step.args) > 1
        if planned and step.args[1] != "planned":
            self._record(
                step,
                Outcome.ERROR,
                f"{step.args[1]!r} is not `planned`, the one word this verb takes "
                f"after the seconds; the bound stays {self._cyanrip_timeout_s:.0f}s",
            )
            return
        if not text.isdigit() or int(text) < 1:
            self._record(
                step,
                Outcome.ERROR,
                f"{text!r} is not a number of seconds (a whole number from 1); "
                f"the bound stays {self._cyanrip_timeout_s:.0f}s",
            )
            return
        asked = float(int(text))
        self._cyanrip_timeout_s = min(asked, MAX_RIP_WAIT_S)
        self._cyanrip_kill_planned = planned
        clamp = (
            f" [CLAMPED: asked for {asked:.0f}s, the cap is {MAX_RIP_WAIT_S:.0f}s]"
            if asked > MAX_RIP_WAIT_S
            else ""
        )
        self._record(
            step,
            Outcome.INFO,
            f"each later cyanrip step may take {self._cyanrip_timeout_s:.0f}s "
            f"before it is killed{clamp}"
            + (
                "; the next one's kill is the test, recorded as info" if planned else ""
            ),
        )

    def _do_cyanrip(self, step: Step) -> None:
        """Start the host-exported ripper on a helper thread; the tick collects it.

        Deliberately :func:`~platterpus.adapters.rip_backend.run_capture` and not
        a fresh ``subprocess`` call: that is the seam the application's own
        probes use, so a script exercises the **real** path rather than a
        parallel one that could drift from it. It brings a killable child, a
        bounded timeout and diagnostics-on-failure with it.

        Records the exit code, the exact argv and the complete output, because
        that trio is what makes a ripper failure reproducible by hand
        (``CLAUDE.md`` — diagnostic completeness), and because the maintainer
        asked that inputs be recorded beside errors.

        **It does not block.** ``run_capture`` can take five minutes; running it
        on the GUI thread froze the window for exactly that long. The call is
        unchanged — the *same* function, the *same* arguments — it simply happens
        on a daemon thread while the tick keeps returning to the event loop. See
        :class:`_CyanripJob`.

        **It runs in the rips folder** — the one the app's own rips run in, so a
        relative ``-D`` lands beside them (see :func:`_ripper_workdir`).
        """
        from platterpus.adapters.rip_backend import RipError, run_capture
        from platterpus.paths import CYANRIP_BINARY_DEFAULT

        self._forget_last_cyanrip_result()
        # Taken now, whatever this step's end: a step refused below must not pass
        # the planned kill on to the next one, where a real timeout would read as
        # planned (R390).
        kill_planned, self._cyanrip_kill_planned = self._cyanrip_kill_planned, False
        args = list(step.args)
        # `(offset)` is the drive's read offset, the one `set-drive-offset` set:
        # a script that typed a number here would be right for one drive only.
        if any(OFFSET_PLACEHOLDER in arg for arg in args):
            if self._drive_offset is None:
                self._record(
                    step,
                    Outcome.FAIL,
                    f"{OFFSET_PLACEHOLDER} could not be expanded: no set-drive-offset "
                    "has run",
                )
                return
            args = expand_offset(args, self._drive_offset)
        # `(device)` is the selected drive, the one the app's rips pass as `-d`.
        if any(DEVICE_PLACEHOLDER in arg for arg in args):
            device = selected_device(self._window) or ""
            problem = device_problem(device) if device else "no drive is selected"
            if problem:
                self._record(
                    step,
                    Outcome.FAIL,
                    f"{DEVICE_PLACEHOLDER} could not be expanded: {problem}",
                )
                return
            args = expand_device(args, device)
        # `(lasttrack)` is the loaded disc's last track number, from the track
        # table the rip steps read; with no disc loaded there is nothing to name.
        if any(LAST_TRACK_PLACEHOLDER in arg for arg in args):
            last = _last_track_number(self._window)
            if last is None:
                self._record(
                    step,
                    Outcome.FAIL,
                    f"{LAST_TRACK_PLACEHOLDER} could not be expanded: no track "
                    "rows are loaded",
                )
                return
            args = expand_last_track(args, last)
        # `(consumer)` / `(diagnostics)`: the words an app rip sends, from the
        # functions its argv builder calls, gated on the build this run has seen.
        args, identity_notes = expand_identity(args, build_tag=self._ripper_build_tag)
        # NOT WHILE A RIP IS READING THE DISC.
        #
        # **Measured, 2026-08-24:** `cyanrip -N -x -I` opened /dev/sr0 **1.2
        # seconds** after a whole-disc rip started on the same device — two ripper
        # processes on one drive. The script's ordering was correct and assumed
        # `wait-for-rip` blocks; it did not (an over-cap request refused to wait,
        # fixed separately), and nothing else stood between a live rip and a step
        # that opens the drive. A cache probe is the worst possible thing to do to
        # a drive mid-read: it exists to defeat the readback cache.
        #
        # Two independent defects had to line up for that, which is exactly why
        # the guard belongs HERE rather than only in the wait: this verb knows it
        # touches the drive, and no ordering assumption elsewhere can be trusted
        # to hold on a run that has already gone sideways.
        #
        # Probe invocations are exempt — `--version` and `--help` print and exit
        # without opening the device, and the acceptance script's section A runs
        # one deliberately while nothing else is happening.
        from platterpus.uiscript.verbs import PROBE_FLAGS

        is_probe = bool(args) and all(arg in PROBE_FLAGS for arg in args)
        # The one exception is `cyanrip-alongside` (the fork's Q), which runs a
        # `-I` probe beside the rip ON PURPOSE, to measure exactly this.
        alongside = self._cyanrip_alongside
        rip_reading = getattr(self._window, "_rip_worker", None) is not None
        if not is_probe and rip_reading and not alongside:
            self._record(
                step,
                Outcome.FAIL,
                "refusing to run the ripper while a rip is READING THE DISC — "
                "two ripper processes on one drive. Put a `wait-for-rip` before "
                "this step, or move it after the rip finishes. (Only "
                f"{sorted(PROBE_FLAGS)} are exempt: they print and exit without "
                "opening the device.)",
            )
            return
        # SANITISE NEXT. This verb is a straight passthrough that bypasses
        # `assert_metadata_lookup_disabled`, the one chokepoint every rip argv
        # the application builds must pass. Re-establishing the guard here is
        # not belt-and-braces: without `-N` cyanrip runs its own MusicBrainz
        # lookup, which can block on an interactive prompt with no terminal
        # attached — an unattended batch would hang forever, which is precisely
        # the failure this whole feature exists to prevent.
        refusal = sanitise_cyanrip_args(args)
        if refusal is not None:
            # INVALIDATE THE LAST RESULT. A refused step ran nothing, so every
            # `expect-cyanrip` / `expect-exit` after it must have no subject —
            # not the subject two commands ago.
            #
            # On the rig this happened four times in one run: L316's *"expected
            # exit 1, got 0"* was grading C5's `-f` offset probe, not the C6
            # `--verify-log` line it followed. It failed, which was luck. **Had
            # `-f` exited 1, that assertion would have PASSED for a command that
            # never ran** — an assertion satisfied by the wrong thing, inside the
            # surface this project writes its tests in. Found by the cyanrip fork
            # reading their own transcript (round 8 lap 7 §0b, item 2). The clear
            # itself is `_forget_last_cyanrip_result`, at the top of this method.
            self._record(step, Outcome.FAIL, refusal)
            return
        # WHERE IT RUNS: the rips folder, read NOW, when the step runs (a `set
        # output_dir` earlier in the script counts). See `_ripper_workdir` for
        # the 2026-09-28 run whose `-D r16deemphon` landed outside the session.
        workdir, no_workdir = _ripper_workdir(self._window)
        if workdir is None:
            self._record(step, Outcome.ERROR, no_workdir)
            return
        argv = [str(CYANRIP_BINARY_DEFAULT), *args]
        self._last_cyanrip_argv = argv
        # Remember the folder this step writes, so the run's bundle carries the
        # rip's full log and not only the transcript's one-line summary of it.
        rip_dir = rip_output_dir(args, workdir)
        if rip_dir is not None and rip_dir not in self._scripted_rip_dirs:
            self._scripted_rip_dirs.append(rip_dir)
        job = _CyanripJob(
            step=step,
            argv=argv,
            started=time.monotonic(),
            done=threading.Event(),
            cwd=workdir,
            note="; ".join(identity_notes),
            timeout_s=self._cyanrip_timeout_s,
            alongside=self._cyanrip_alongside,
            kill_planned=kill_planned,
        )

        timeout_s = job.timeout_s
        on_line = job.heard.append if step.verb == PRESS_VERB else None

        def _work() -> None:
            # Everything this closure touches is either local or a field of
            # `job`; it never touches Qt, a widget, or the report. That is the
            # rule the GUI-thread boundary is made of.
            started_at = time.time()
            try:
                # Created HERE, off the GUI thread: the rips folder can be on a
                # network share, and a `mkdir` on a stalled mount blocks. Same
                # step as the app's own rip (`cyanrip_backend`), for the same
                # reason — a first run has no rips folder yet.
                workdir.mkdir(parents=True, exist_ok=True)
                # A file it is to READ, found by name, not by exact spelling (R338).
                found = resolve_read_paths(args, workdir)
                job.argv = [argv[0], *found.args]
                job.note = "; ".join(filter(None, (job.note, found.note)))
                if found.problem:
                    job.error, job.never_ran = found.problem, True
                    return
                job.result = run_capture(
                    "cyanrip",
                    str(CYANRIP_BINARY_DEFAULT),
                    list(found.args),
                    timeout=timeout_s,
                    stdin_devnull=True,  # cyanrip reads stdin; it must be closed
                    cwd=workdir,
                    slot="script",  # its own slot, never the disc probe's (R371)
                    kill_is_planned=job.kill_planned,
                    on_line=on_line,
                )
                job.c2 = c2_result.of_step(argv, workdir, started_at)
            except RipError as exc:
                job.error = str(exc)
            except OSError as exc:
                # The folder could not be made. Named as the folder, so the reader
                # does not go looking for a ripper fault.
                job.error = (
                    f"could not create the ripper's working folder {workdir}: {exc}"
                )
            except Exception as exc:  # noqa: BLE001 — a helper thread must not die silently
                job.error = f"unexpected {type(exc).__name__}: {exc}"
            finally:
                # LAST, always: the tick reads the fields above only after this.
                job.done.set()

        self._pending_cyanrip = job
        thread = threading.Thread(target=_work, name="uiscript-cyanrip", daemon=True)
        thread.start()

    def _service_cyanrip(self) -> None:
        """Poll the pending `cyanrip` job; record it once, when it finishes.

        Called from the tick instead of executing a step, so the batch pauses
        here without the event loop pausing with it.
        """
        job = self._pending_cyanrip
        assert job is not None  # noqa: S101 — narrows for mypy; the tick calls this only while the job is pending
        elapsed = time.monotonic() - job.started
        if not job.done.is_set():
            if elapsed <= job.timeout_s + CYANRIP_VERB_GRACE_S:
                return
            # `run_capture` enforces its own timeout and kills the child, so
            # reaching here means the child could not be reaped — the drive-ioctl
            # case where SIGKILL does not land. Ask for the kill anyway, report an
            # unreapable child (tri-state: the exit code is null, never 0), and
            # abandon the thread rather than waiting on it forever.
            from platterpus.adapters.rip_backend import cancel_script_ripper_step

            cancel_script_ripper_step()
            self._free_reader(job, "a cyanrip verb did not return after its kill")
            self._pending_cyanrip = None
            self._last_cyanrip_exit = None
            self._last_cyanrip_output = ""
            self._record(
                job.step,
                Outcome.ERROR,
                f"{_job_invocation(job)}\nexit: null (never reaped)\n"
                f"the ripper did not return after {elapsed:.0f}s and did not "
                "respond to a kill — the child is unreapable (a reader wedged in "
                "a drive ioctl is in uninterruptible sleep). The batch continues.",
                elapsed=elapsed,
            )
            return
        self._pending_cyanrip = None
        if job.never_ran:
            # Nothing ran, so the steps after it have nothing to grade: `expect-exit 1`
            # passing on a file that could not be opened is what this ends (R338).
            self._forget_last_cyanrip_result()
            self._record(
                job.step, Outcome.ERROR, f"{_job_invocation(job)}\n{job.error}"
            )
            return
        self._last_cyanrip_argv = job.argv  # with the file that was found
        planned = job.kill_planned
        if job.result is None and "timed out" in job.error:
            # `run_capture`'s timeout killed the HOST side only; the reader in
            # the container reads on unless its drive is freed.
            self._free_reader(job, "a cyanrip verb timed out")
            if planned:
                # X4 (TASKS R313): the kill is the test. What our step can see is
                # the host side, killed; the reader in the container stops in
                # order and records its own exit (143 and `interrupted_by` on the
                # owner's 2026-12-08 run, the fork's round 45 lap 3 S17), so the
                # line names that record instead of claiming an exit it never saw.
                self._last_cyanrip_exit = None
                self._last_cyanrip_output = job.error
                self._latch_ripper_identity(job.error)
                self._record(
                    job.step,
                    Outcome.INFO,
                    f"{_job_invocation(job)}\nexit: not seen here (the kill is the "
                    f"test): the host side was killed after {elapsed:.0f}s as "
                    "planned and the reader freed; the reader's own exit and how "
                    f"it stopped are in its --diagnostics record and log\n{job.error}",
                    elapsed=elapsed,
                )
                return
        if job.result is None:
            # Tri-state, always: nothing was reaped, so the exit code is None and
            # must never be written as 0.
            self._last_cyanrip_exit = None
            self._last_cyanrip_output = job.error
            self._latch_ripper_identity(job.error)
            self._record(
                job.step,
                Outcome.ERROR,
                f"{_job_invocation(job)}\nexit: null (never reaped)\n{job.error}",
                elapsed=elapsed,
            )
            return
        code, output = job.result
        self._last_cyanrip_exit = code
        self._last_cyanrip_output = output
        self._latch_ripper_identity(output)
        if job.c2 is not None:
            learn = getattr(self._window, "_learn_c2_result", None)
            if callable(learn):
                learn(_argv_device(job.argv), job.c2)
        self._record(
            job.step,
            Outcome.PASS,
            # Screened for the record a person reads (Critical rule #12, inbound).
            # `_last_cyanrip_output` above stays raw: the `expect-*` verbs match
            # what the ripper said, not our rendering of it.
            f"{_job_invocation(job)}\nexit: {code}\n"
            f"{_bounded_output(_screened(output))}",
            elapsed=elapsed,
        )

    def _latch_ripper_identity(self, text: str) -> None:
        """Remember the ripper's build tag if ``text`` carries one; never forget.

        Called from **every** place a `cyanrip` verb's output lands, so there is
        one absorber rather than one reader per consumer. It only ever *sets* the
        latch: output with no recognisable banner (a probe's error text, a rip's
        progress spew) leaves the previously captured tag alone.

        Latest-wins rather than first-wins, deliberately: the field answers
        "which binary is installed", and if a later banner disagrees with an
        earlier one then the later one is the current truth. Within a single
        script run the two are the same value, so the choice only matters if a
        script ever reinstalls the ripper mid-run — in which case naming the new
        build is the correct answer.
        """
        if not text:
            return
        from platterpus.ripper_identity import identify_from_banner, version_banner_in
        from platterpus.track_record_sources import fork_build_number

        # Only a banner line names a build (round 35 lap 17 S10).
        banner = version_banner_in(text)
        tag = identify_from_banner(banner).build_tag
        if tag:
            self._ripper_build_tag = tag
            self._ripper_build_number = fork_build_number(banner)

    def _do_rig_check(self, step: Step) -> None:
        """Run the cyanrip seam check on a helper thread; the tick collects it.

        **Why this verb exists at all.** The check is also a terminal flag
        (``--rig-check``), which the fork's own script calls so both projects'
        evidence lands in one ``MANIFEST.txt``. That is a machine-to-machine
        interface. This verb is the *person's* one: the script language is where
        this project's tests are written, and a capability the language cannot
        reach is a capability that lives somewhere the tests do not. Both call
        :func:`platterpus.rig_check.run_rig_check` — neither reimplements it, so
        the two surfaces cannot disagree about what the check found.

        **It is told which rip it grades** (TASKS R165). With no folder named it took
        the newest rip on the COMPUTER, and a rip that never started writes nothing:
        a cancelled section's check could grade the section before it, and say so
        only by a folder name among twenty lines. So: the folder the step names;
        else the rip this script asked for, by the rule every other step grades a
        rip by (`_rip_album_dir`), which records a FAIL when no rip has finished
        since. The rest of the check runs either way, its log checks as SKIP. Only a
        script that asked for no rip still gets the newest on the computer, and the
        check names it as that.
        """
        from platterpus.rig_check import run_rig_check

        directory = self._ensure_artifact_dir()
        if directory is None:
            self._record(step, Outcome.ERROR, "cannot create the artifact directory")
            return
        album: Path | None = None
        subject = ""
        if step.args:
            subject = "the folder this step names"
            album = Path(step.joined()).expanduser()
            if not album.is_dir():
                self._record(
                    step,
                    Outcome.FAIL,
                    f"album folder does not exist: {album}. Refusing rather than "
                    "running the log checks as SKIP — a folder named and missing "
                    "is a mistake, not an omission.",
                )
                return
        elif self._rip_log_when_requested is not _NO_RIP_REQUESTED:
            album = self._rip_album_dir(step)
            subject = "the rip this script made"
        job = _RigCheckJob(
            step=step,
            out_dir=directory / "rig-check",
            album_dir=album,
            started=time.monotonic(),
            done=threading.Event(),
        )

        def _work() -> None:
            # Same boundary rule as `_do_cyanrip`: this closure touches nothing
            # Qt, no widget and no report — only locals and fields of `job`.
            try:
                job.code = run_rig_check(
                    job.out_dir,
                    album_dir=job.album_dir,
                    sink=job.lines.append,
                    subject=subject,
                )
            except Exception as exc:  # noqa: BLE001 — a helper thread must not die silently
                job.error = f"unexpected {type(exc).__name__}: {exc}"
            finally:
                # LAST, always — the tick reads the fields above only after this.
                job.done.set()

        self._pending_rig_check = job
        thread = threading.Thread(target=_work, name="uiscript-rig-check", daemon=True)
        thread.start()

    def _service_rig_check(self) -> None:
        """Poll the pending `rig-check` job; record it once, when it finishes.

        The check runs the ripper twice, and each probe is bounded inside
        :mod:`platterpus.rig_check`; the outer bound here is the same shape as
        the cyanrip verb's, so a wedged drive ioctl cannot hold the batch open
        forever. An abandoned daemon thread is safe — it is not a ``QThread``.
        """
        job = self._pending_rig_check
        assert job is not None  # noqa: S101 — narrows for mypy; the tick calls this only while the job is pending
        elapsed = time.monotonic() - job.started
        if not job.done.is_set():
            if elapsed <= RIG_CHECK_VERB_TIMEOUT_S:
                return
            self._pending_rig_check = None
            self._record(
                job.step,
                Outcome.ERROR,
                f"the seam check did not return after {elapsed:.0f}s — a probe is "
                "wedged (a reader in a drive ioctl is in uninterruptible sleep). "
                f"Whatever it wrote is under {job.out_dir}. The batch continues.\n"
                + "\n".join(job.lines),
                elapsed=elapsed,
            )
            return
        self._pending_rig_check = None
        if job.code is None:
            # Tri-state: no exit code was produced, so it is null and never 0.
            self._record(
                job.step,
                Outcome.ERROR,
                f"exit: null (the check did not finish)\n{job.error}\n"
                + "\n".join(job.lines),
                elapsed=elapsed,
            )
            return
        body = f"exit: {job.code}\nmanifest under {job.out_dir}\n" + "\n".join(
            job.lines
        )
        # FAIL, not ERROR: a non-zero code means a check ran and found something
        # wrong, which is a result. ERROR is reserved for the check not running.
        outcome = Outcome.PASS if job.code == 0 else Outcome.FAIL
        self._record(job.step, outcome, body, elapsed=elapsed)

    def _do_expect_cyanrip(self, step: Step) -> None:
        # THE RAW TAIL, not the re-joined tokens. This verb matches against a
        # tool's own output, so every character the operator typed is meaningful
        # — including quotes, which tokenising eats because they are grouping
        # characters everywhere else in the language.
        #
        # cyanrip prints `Missing "=" in track metadata "1"`. Asserting that was
        # impossible until now: the quotes vanished before the comparison, so the
        # fork's C3 could only assert a weakened, quote-free substring and said so
        # (round 8 lap 7 §0b — *"a gap in the language, not in the test"*).
        # `joined()` stays for the verbs whose tokens really are just words.
        wanted = step.raw_tail or step.joined()
        if not self._last_cyanrip_argv:
            self._record(step, Outcome.ERROR, "no cyanrip command has run yet")
            return
        if wanted in self._last_cyanrip_output:
            self._record(step, Outcome.PASS, f"found {wanted!r}")
        else:
            self._record(
                step,
                Outcome.FAIL,
                f"{wanted!r} is not in the output of "
                f"{' '.join(self._last_cyanrip_argv)}\n"
                f"{_bounded_output(self._last_cyanrip_output)}",
            )

    def _do_expect_exit(self, step: Step) -> None:
        if not self._last_cyanrip_argv:
            self._record(step, Outcome.ERROR, "no cyanrip command has run yet")
            return
        raw = step.args[0]
        if raw.lower() == "refused":
            # A refusal's code depends on the build: 1 before `.25`, 64 from it.
            # Asked of the one function that knows, never restated here.
            from platterpus.ripper_exit import refusal_exit_code

            code = refusal_exit_code(self._ripper_build_tag)
            if code is None:
                self._record(
                    step,
                    Outcome.ERROR,
                    "which code a refusal exits with is not determined: the "
                    f"build {self._ripper_build_tag or '(none read)'!r} is not one "
                    "Platterpus can place",
                )
                return
            wanted: int | None = code
        elif raw.lower() in {"null", "none"}:
            wanted = None
        else:
            try:
                wanted = int(raw)
            except ValueError:
                self._record(step, Outcome.ERROR, f"{raw!r} is not an exit code")
                return
        if self._last_cyanrip_exit == wanted:
            self._record(step, Outcome.PASS, f"exit was {wanted}")
        else:
            self._record(
                step,
                Outcome.FAIL,
                f"expected exit {wanted}, got {self._last_cyanrip_exit} from "
                f"{' '.join(self._last_cyanrip_argv)}",
            )

    # --- Verbs: the disc and the rip -----------------------------------------
    #
    # **These drive the REAL widgets, not a parallel path.** Every verb below
    # reaches the same method a human's click reaches — `_on_drive_changed` for
    # Rescan, `RipControls._on_start` for Start, `_on_rip_cancel` for Cancel — so a
    # scripted run exercises the product rather than a simulation of it. That is the
    # same reasoning the `cyanrip` verb is a real passthrough for: a test harness
    # that is safer or simpler than the product makes the product's gap invisible
    # (`CLAUDE.md`, *what does my stand-in do that the real thing does not?*).
    #
    # They are also the verbs that make an unattended hardware session possible at
    # all. Until now the vocabulary could open dialogs and probe the ripper but could
    # not start a rip, so the one thing a rig session exists to do needed a person.

    # `rescan` and the scan waits `rip` and `pick-release` share live in
    # `scan_verbs.py` (run A on 0.7.112: all three raced the scan).

    def _do_album(self, step: Step) -> None:
        """Set the album title.

        The point for a repeat rip: the title decides the output folder, so giving
        each pass its own title is what stops the second rip landing on top of the
        first. A hardware session that overwrites its own evidence has destroyed the
        thing it was run to produce.
        """
        self._set_album_field(step, "_album_title_edit", "album title")

    def _do_album_artist(self, step: Step) -> None:
        """Set the album artist (and propagate it to the per-track artist column)."""
        self._set_album_field(step, "_album_artist_edit", "album artist")

    def _expand_ripper_placeholder(self, value: str) -> tuple[str, str]:
        """Expand ``(ripper)`` to the installed ripper's build tag.

        Returns ``(expanded, error)``; a non-empty error means the caller must
        FAIL the step rather than proceed.

        **Why this exists (0.6.17).** A two-pass hardware session rips the same
        disc on two ripper builds, and the album title is what decides the output
        folder — so with a fixed title the second pass lands on top of the first
        and destroys the evidence the session was run to produce. The workaround
        was telling the operator to `mv` two folders between passes, which is
        exactly the hand-work `CLAUDE.md` says never to hand back: *"every
        hand-edit and every 'now run this, then run that' in a written procedure
        is a thing the software was supposed to do."*

        The tag comes from the `cyanrip --version` banner the script has already
        captured, so it needs no new probe — but that means ORDER MATTERS, and
        an unresolved placeholder is not something to paper over: it would put
        the literal string `(ripper)` in both passes' titles and silently restore
        the collision. So it is a hard failure that names the cause.

        **It reads the LATCH, not the last output (fixed 0.6.18).** The first
        version read `_last_cyanrip_output`, which every subsequent `cyanrip`
        step overwrites on purpose — see `_ripper_build_tag` for the measured
        failure that cost a hardware session. The placeholder now only needs a
        `cyanrip` step to have run *at some point*, not to be the most recent
        one, which is the property a two-pass script actually depends on.

        Spelled `(ripper)` to match the `(track) - (title)` placeholder syntax
        this project already hands cyanrip in `-F`, rather than inventing a
        second convention for the same idea.
        """
        # `(run)` FIRST, and it never fails: it is a fact about this run, always
        # available, where `(ripper)` is a fact about a binary that may not have
        # been probed yet.
        #
        # **Why it exists.** Every album name in an acceptance script is a fixed
        # string plus `(ripper)`, so a second run against the same build produces
        # the same folders — and the app, correctly, raises "Album already ripped"
        # over each one. On the 2026-08-25 run that cost sixteen of seventeen
        # failures and the whole of T1: the script answers that prompt at exactly
        # one of its eight rips, so the other seven were refused behind an
        # unanswered modal. An acceptance script that only works on a machine that
        # has never run it is not an acceptance script.
        #
        # `answer-dialog` after every rip is the obvious repair and is WRONG: it
        # FAILS when the dialog does not appear, so it would break the first run on
        # a clean library — trading one broken case for the other. Making the names
        # unique removes the collision instead of answering it, and the deliberate
        # intra-run collision (§H rips the same album name twice on purpose, to
        # exercise the prompt) still works, because both steps expand to the same
        # value within one run.
        if "(run)" in value:
            # A COMPACT, FILESYSTEM-SAFE STAMP, not the raw ISO string.
            # `started_at` is `...isoformat(timespec="seconds")`, so it carries
            # `:` and `+` — and the album sanitiser would render those as `∶`
            # (U+2236) and friends, giving a folder named `22∶57∶21+00∶00`. That
            # is legal and horrible, and it drags a Unicode substitution into the
            # one string whose whole job is to be boringly unique. Digits and one
            # `t`, matching `CLAUDE.md`'s cross-machine artifact spelling.
            stamp = "".join(
                ch for ch in self._report.started_at.split("+")[0] if ch.isalnum()
            ).lower()
            value = value.replace("(run)", stamp)
        if "(ripper)" not in value:
            return value, ""
        tag = self._ripper_build_tag
        if not tag:
            return value, (
                "(ripper) could not be expanded: no cyanrip build tag has been "
                "captured yet — no `cyanrip` step in this script has produced a "
                "recognisable version banner. Put a `cyanrip --version` step "
                "before this one; the tag it captures is latched for the whole "
                "run, so any later step may follow it. Refusing rather than "
                "writing the literal text, which would give two passes the same "
                "album folder and overwrite the first pass's evidence."
            )
        return value.replace("(ripper)", tag), ""

    def _set_album_field(self, step: Step, widget_name: str, label: str) -> None:
        table = getattr(self._window, "_track_table", None)
        edit = getattr(table, widget_name, None) if table is not None else None
        if edit is None:
            self._record(step, Outcome.ERROR, f"no {label} field on the window")
            return
        value, placeholder_error = self._expand_ripper_placeholder(step.joined())
        if placeholder_error:
            self._record(step, Outcome.FAIL, placeholder_error)
            return
        edit.setText(value)
        # `editingFinished` is what propagates the artist down the track rows; a
        # bare setText does not emit it, so a scripted edit would behave differently
        # from a typed one. Emit it explicitly rather than leaving that difference.
        try:
            edit.editingFinished.emit()
        except (AttributeError, RuntimeError):  # not a QLineEdit, or already gone
            log.debug("could not emit editingFinished for %s", label, exc_info=True)
        self._record(step, Outcome.PASS, f"{label} set to {value!r}")

    def _do_expect_tracks(self, step: Step) -> None:
        """Assert how many track rows are loaded.

        The **floor** for everything after it: a script that rips without checking
        this can rip a disc it never identified, and a zero-track "success" reads
        the same as a real one in a transcript.

        Two forms — ``expect-tracks 14`` (exactly) and ``expect-tracks 3+`` (at
        least). **The at-least form exists because the exact form made a script
        lie** (0.6.18). ``rigcancelandoverread.txt`` opens by promising it needs no
        editing and works on any ordinary CD, and it then asserted
        ``expect-tracks 3`` — meaning "this disc has exactly three tracks" — while
        *intending* "at least the three I am about to select". On the rig disc (14
        tracks) it failed every run, twice per run, in a transcript whose purpose
        was proving the rip worked. Hardcoding ``14`` would have fixed the failure
        and broken the promise; there was no exact number that could satisfy both.

        A trailing ``+`` rather than a second argument or a new verb: the arity
        stays 1, every existing script keeps its meaning, and the reader needs no
        vocabulary they do not already have. `CLAUDE.md`: a capability the script
        language cannot reach is one the tests cannot reach — so the fix goes in
        the language, not into an operator's instructions.
        """
        raw = step.args[0]
        at_least = raw.endswith("+")
        try:
            wanted = int(raw[:-1] if at_least else raw)
        except ValueError:
            self._record(
                step,
                Outcome.ERROR,
                f"{raw!r} is not a count — use a number, or a number with a "
                "trailing '+' for 'at least this many'",
            )
            return
        table = getattr(self._window, "_track_table", None)
        if table is None:
            self._record(step, Outcome.ERROR, "no track table on the window")
            return
        actual = len(table.tracks())
        if at_least:
            if actual >= wanted:
                self._record(
                    step, Outcome.PASS, f"{actual} track rows (at least {wanted})"
                )
            else:
                self._record(
                    step,
                    Outcome.FAIL,
                    f"expected at least {wanted} track rows, found {actual}",
                )
            return
        if actual == wanted:
            self._record(step, Outcome.PASS, f"{actual} track rows, as expected")
        else:
            self._record(
                step, Outcome.FAIL, f"expected {wanted} track rows, found {actual}"
            )

    def _do_expect_status(self, step: Step) -> None:
        """Assert the rip status line contains some text.

        **The surface is named, not implied.** This verb spent its life
        unimplemented on the argument that there is no single "status line" — the
        rip pane has one, the disc panel has another — so any implementation would
        pick one and silently mean only that. The objection is about *silence*, not
        about ambiguity: the fix is to pick the surface and say which, here, in the
        help text, and in every message this emits. It reads
        `RipProgress.current_status()`, the label under the progress bar, which is
        also what the desktop notification reads — so the two cannot disagree about
        what the status is.

        The alternative was deleting the verb. It could not stay as it was: it is
        published in the generated `docs/script-language.md`, so the full-acceptance
        rig script used it and got an ERROR back (2026-08-23). A row kept as a
        marker of a known gap is, from a script author's side, indistinguishable
        from a capability.

        **Matching is case-insensitive and substring**, like `expect-dialog`: the
        line carries a `HH:MM:SS ·` stamp and a sentence assembled from several
        sources, so an exact match would be unusable and a case-sensitive one would
        fail on sentence capitalisation nobody can predict from a script.

        The whole rest of the line is reported on a failure. A status assertion that
        says only "no match" makes the reader re-run a two-hour rip to find out what
        it *did* say.
        """
        wanted = " ".join(step.args).strip()
        if not wanted:
            self._record(
                step, Outcome.ERROR, "expect-status needs some text to look for"
            )
            return
        progress = getattr(self._window, "_rip_progress", None)
        reader = getattr(progress, "current_status", None)
        if not callable(reader):
            self._record(
                step,
                Outcome.ERROR,
                "no rip-progress status line on the window to read",
            )
            return
        actual = str(reader() or "")
        if wanted.casefold() in actual.casefold():
            self._record(step, Outcome.PASS, f"status line contains {wanted!r}")
            return
        self._record(
            step,
            Outcome.FAIL,
            f"the rip status line does not contain {wanted!r} — it reads {actual!r}"
            if actual
            else f"the rip status line does not contain {wanted!r} — it is empty "
            "(no status has been set yet)",
        )

    def _do_expect_identified(self, step: Step) -> None:
        """Assert the disc was IDENTIFIED, not merely that rows exist.

        **Section E's gate could be satisfied by a disc nobody identified.** Its
        check was ``expect-tracks 2+``, and
        :meth:`~platterpus.ui.track_table.TrackTable.set_placeholder_tracks`
        fills the table for exactly the disc MusicBrainz *cannot* identify —
        ``"Track 01" … "Track NN"`` with ``"Unknown Artist"``, mirroring the tags
        an unknown-album rip writes. The count passed, the ``abort-if-failed``
        below it never fired, and every rip in the rest of the night would have
        been evidence about a release nobody chose. The section's own header has
        said *"if this fails, nothing after it can mean anything"* since the file
        was written; it was true and unenforced.

        **Keyed on the MBID, which is the fact rather than a symptom of it.**
        ``_current_release_id`` is set from ``detail.summary.mbid`` when a release
        is chosen and cleared to ``""`` on every placeholder path. Sniffing track
        titles for ``"Track 01"`` would be a heuristic standing in for that, and
        would also fail a real album genuinely titled *Unknown Album* — a guess
        where a fact is available, which is the shape
        ``known_album_folders`` already cost this project a finished rip over.

        The MBID is **validated, not merely non-empty**: a UUID shape, per
        `CLAUDE.md`'s rule that every value entering from outside is checked for
        format at its boundary. A malformed id and an absent one are reported as
        the different findings they are.
        """
        release_id = _held_release_id(self._window)
        table = getattr(self._window, "_track_table", None)
        rows = len(table.tracks()) if table is not None else 0

        if not release_id:
            self._record(
                step,
                Outcome.FAIL,
                "the disc was NOT identified: no MusicBrainz release id is held, "
                f"so the {rows} row(s) in the track table are placeholders "
                '("Track 01…", "Unknown Artist"). Everything after this point '
                "would be evidence about a release nobody chose.",
            )
            return
        if not _MBID_RE.match(release_id):
            self._record(
                step,
                Outcome.FAIL,
                f"a release id is held but is not a well-formed MBID: "
                f"{release_id!r}. A malformed id and an absent one are different "
                "findings; this is the malformed one.",
            )
            return
        if rows < 1:
            self._record(
                step,
                Outcome.FAIL,
                f"release {release_id} is held but the track table has no rows — "
                "the record disagrees with itself, and this check cannot pass by "
                "finding nothing.",
            )
            return
        self._record(
            step,
            Outcome.PASS,
            f"identified as release {release_id}; {rows} track row(s)",
        )

    def _do_expect_secure_rerip(self, step: Step) -> None:
        """Assert the secure re-read actually RAN — the graded form of §N's claim.

        **Section N declared its own pass criterion and nothing enforced it.**
        The script says T1 passes when ``rig-check``'s paranoia row reports
        *"secure re-read genuinely exercised: YES"* — and that row is ``INFO``,
        which never fails a run. So a rip in which ``-Z`` did nothing at all
        passed the ARCHIVAL section whose entire subject is that ``-Z`` worked.
        A stated criterion that nothing grades is a criterion in prose.

        **One predicate, two callers.** The count comes from
        :func:`~platterpus.parsers.rip_log.secure_rerip_tracks_scoped`, which is
        what the ``rig-check`` row renders from. Re-deriving it here from
        ``rip_count`` or ``secure_rerip_converged`` would give one question two
        keys, and two surfaces that can disagree about the same fact eventually
        do — with both their tests green.

        **What it does NOT grade: convergence.** Whether the re-reads *agreed* is
        a property of the disc; whether the re-read *ran* is a property of the
        rip. Only the second is ours to assert, and conflating them would fail
        the run on an ordinary scratched CD — the same mistake
        ``expect-status Done`` made in this very section.
        """
        from platterpus.parsers.rip_log import secure_rerip_tracks_scoped

        # READ THE ARTIFACT, not the window's parsed snapshot of it. The two
        # were different documents on the 2026-09-09 rig run; the guards and
        # the reasoning live in `_rip_log_from_disk`.
        parsed = self._rip_log_from_disk(step)
        if parsed is None:
            return
        if not parsed.tracks:
            self._record(
                step,
                Outcome.FAIL,
                "the log carries no track blocks, so there is nothing in which a "
                "re-read could have been exercised — this check cannot be "
                "satisfied by finding nothing.",
            )
            return

        scoped = secure_rerip_tracks_scoped(parsed)
        total = len(parsed.tracks)
        # Reported alongside, because "1 of 14" and "14 of 14" are different
        # facts about a disc and collapsing them to a bool discards the useful one.
        unstable = [
            t.number for t in parsed.tracks if t.secure_rerip_converged is False
        ]
        detail = f"Scope: line present on {scoped} of {total} track(s)"
        if unstable:
            detail += (
                f"; track(s) {', '.join(str(n) for n in unstable)} did not "
                "converge — a property of the DISC, reported and not graded here"
            )

        if scoped:
            self._record(step, Outcome.PASS, detail)
        else:
            self._record(
                step,
                Outcome.FAIL,
                "the secure re-read did NOT run: no track block carries "
                f"cyanrip's `Scope:` line ({detail}). The rip completed, so this "
                "is not a rip failure — it is this section's own criterion "
                "unmet, and until now it was reported as an INFO row that "
                "nothing graded.",
            )

    def _rip_log_from_disk(self, step: Step) -> RipLog | None:
        """The ripper's log AS IT IS ON DISK, or ``None`` having recorded a FAIL.

        **Why from disk and not from the window's parsed snapshot.** Three verbs
        grade the ripper's log, and all three used to read ``_last_rip_log`` — the
        `RipLog` the window parsed when the rip finished. That is a belief about
        the artifact, not the artifact, and on the 2026-09-09 rig run the two were
        different documents: the snapshot was parsed 6.1 s before the ripper wrote
        its completion footer, health line and end-of-rip summary, so
        ``expect-log-well-formed`` reported the record destroyed in the one
        ARCHIVAL section whose whole subject is whether a cancel destroys it. The
        log on disk was complete and correctly signed the entire time.

        ``CLAUDE.md`` already had the rule — *when a committed artifact can settle
        a question, the test should read the artifact* — and the acceptance script
        is where this project's tests are written, so it binds here.

        **It does NOT fall back to the snapshot.** A fallback would restore exactly
        the reading it exists to replace, and it would do so silently, on the runs
        where the two disagree — which are the only runs where any of this matters.
        An unreadable log is a FAIL that names the file and the error.

        The staleness and existence guards stay: reading the file the window last
        recorded is only *this* section's rip if a rip has finished since this
        section asked for one. Those two guards were duplicated across the three
        verbs; they live here now, so a fourth verb cannot be written without them.
        """
        from platterpus.parsers.rip_log import RipLog

        parsed = getattr(self._window, "_last_rip_log", None)
        if parsed is self._rip_log_when_requested:
            self._record(
                step,
                Outcome.FAIL,
                "no rip has finished since this section asked for one — the "
                "window still holds the SAME parsed log it held when `rip` ran, "
                "so grading it would report a previous section's rip as this "
                "one's. `rip` can be refused (no disc, Start disabled, a rip "
                "already running) and leave that field untouched.",
            )
            return None
        if not isinstance(parsed, RipLog):
            self._record(
                step,
                Outcome.FAIL,
                "no rip log has been parsed in this session, so there is no "
                "record to inspect — this step reports the state it found "
                "rather than passing on an empty room. Put it after a `rip` "
                "and its `wait-for-rip`.",
            )
            return None
        log_file = getattr(self._window, "_last_rip_log_file", None)
        if log_file is None:
            self._record(
                step,
                Outcome.FAIL,
                "the window holds a parsed rip log but not the path it came "
                "from, so the file on disk cannot be re-read — and grading the "
                "parsed copy instead is the stale-snapshot reading this step "
                "exists to avoid.",
            )
            return None
        reparse = getattr(self._window, "parse_rip_log_from_disk", None)
        if reparse is None:  # pragma: no cover — the window always has it
            self._record(
                step,
                Outcome.FAIL,
                "this window cannot re-read a rip log from disk, so the record "
                "cannot be graded against the artifact.",
            )
            return None
        try:
            fresh = reparse(log_file)
        except (OSError, ValueError) as exc:
            self._record(
                step,
                Outcome.FAIL,
                f"{log_file} could not be re-read and re-parsed, so the record "
                f"on disk cannot be graded: {exc!r}",
            )
            return None
        if not isinstance(fresh, RipLog):  # pragma: no cover — parser contract
            self._record(
                step,
                Outcome.FAIL,
                f"re-parsing {log_file} produced {type(fresh).__name__} rather "
                "than a rip log, so there is nothing to grade.",
            )
            return None
        # THE DIVERGENCE IS ITSELF A FINDING, and it is the one no reading of
        # either copy alone can express. If the file on disk says something the
        # window's snapshot does not, then the report and the EAC-compatible log
        # we already wrote from that snapshot are stale — which is the 2026-09-09
        # defect, and it was invisible because every surface agreed with the one
        # stale source. Reported (not graded) so it names the problem without
        # deciding, for every caller at once, whether it is fatal to their claim.
        if fresh.log_checksum.strip() != parsed.log_checksum.strip():
            # INFO, not FAIL: `Outcome.INFO` exists for a step that GATHERS rather
            # than asserts, and whether this divergence breaks a claim depends on
            # which claim — so it is stated for every caller and graded by none.
            self._record(
                step,
                Outcome.INFO,
                f"the log on disk and the window's parsed copy DISAGREE about the "
                f"`Log FUN512:` signature (disk: "
                f"{'present' if fresh.log_checksum.strip() else 'absent'}, window: "
                f"{'present' if parsed.log_checksum.strip() else 'absent'}) — the "
                f"report and EAC-compatible log were rendered from the window's "
                f"copy, so they describe a different document than "
                f"{log_file.name}",
            )
        return fresh

    def _rip_album_dir(self, step: Step) -> Path | None:
        """The folder this section's rip wrote into, or ``None`` having FAILed.

        **Delegates to :meth:`_rip_log_from_disk` rather than restating its
        guards**, which is the whole reason that method exists: *"those two guards
        were duplicated across the three verbs; they live here now, so a fourth
        verb cannot be written without them."* This is the fourth verb, and the
        first version of it walked straight to ``_last_rip_log_file.parent`` and
        skipped both.

        `tests/test_uiscript_log_from_disk.py` caught that, and it was not a
        substring collision: without the freshness guard, a `rip` that was
        REFUSED — no disc, Start disabled, a rip already running — leaves that
        attribute pointing at a **previous section's** album, and a verb whose
        whole job is counting files in a folder would then count the wrong
        folder and could pass on it. Exactly the defect `_rip_log_from_disk`'s
        docstring describes, arriving through the one verb that wants the
        directory rather than the document.
        """
        if self._rip_log_from_disk(step) is None:
            return None  # it recorded the FAIL and said why
        log_file = getattr(self._window, "_last_rip_log_file", None)
        if log_file is None:  # pragma: no cover — the reader above requires it
            self._record(
                step,
                Outcome.FAIL,
                "the window holds a parsed rip log but not the path it came "
                "from, so the album folder cannot be located.",
            )
            return None
        return Path(log_file).parent

    def _do_expect_derived_output(self, step: Step) -> None:
        """Assert the derived files the chosen output format calls for EXIST.

        **The assertion sections K1 and K2 did not have, in the sections graded
        ARCHIVAL for exactly this.** Between them they asserted that the setting
        round-tripped, that the rip finished, and `rig-check`. None of those can
        see a derived file: `expect-rip-complete` reads cyanrip's own log, and
        cyanrip is always invoked ``-o flac`` because FLAC is the archival master
        and every other format is derived from it afterwards (Critical rule #4) —
        so that log is identical whether the transcode ran or never happened.
        `rig_check.py` mentions no derived format at all.

        On the 2026-09-15 acceptance run both sections passed while **no `.mp3`
        and no `.wv` file was written**; each transcode was dropped about three
        seconds after its rip by the next section's Start.

        **It WAITS, because the transcode is asynchronous.** The post-rip daemon
        runs tagging, cover art and then the transcode, after
        `wait-for-rip` has already returned — so a step that looked once, straight
        after the rip, would be asserting that the work was *requested*. That is
        the distinction `CLAUDE.md` names (a `pick-release` step outran its own
        worker by 124 ms and failed eight steps), and it applies here with a much
        longer deferral: the whole post-rip chain.

        **Read from the folder, not from the app.** `_last_derived_verify_result`
        is the wrong witness twice over: it is a belief about the artifact rather
        than the artifact (the rule `_rip_log_from_disk` exists for), and it is
        itself `None` in precisely the case that produced this verb.

        **The format is the step's argument**, never read back from
        ``config.output_format`` — that would check a setting against itself,
        which is what the section already did on the line above.

        Floors, so this cannot pass by finding nothing: the folder must be
        readable, it must hold at least one FLAC master, and the derived count
        must **equal** the master count. "At least one" would pass a transcode
        that wrote one file of fourteen, which is the partial failure a count is
        for.
        """
        from platterpus.adapters.transcode import SUPPORTED_FORMATS, extension_for

        fmt = step.args[0].strip().lower()
        ext = extension_for(fmt)
        if ext is None:
            self._record(
                step,
                Outcome.ERROR,
                f"{fmt!r} is not a derived output format — this verb takes one of "
                f"{', '.join(sorted(SUPPORTED_FORMATS))}. FLAC is the master and "
                f"is never derived from anything, so `expect-derived-output flac` "
                f"would be a claim about nothing.",
            )
            return
        try:
            seconds = float(step.args[1]) if len(step.args) > 1 else 600.0
        except ValueError:
            self._record(
                step, Outcome.ERROR, f"{step.args[1]!r} is not a number of seconds"
            )
            return
        if seconds <= 0:
            self._record(step, Outcome.ERROR, "the timeout must be positive")
            return
        seconds = min(seconds, MAX_WAIT_S)

        folder = self._rip_album_dir(step)
        if folder is None:
            return  # the shared reader recorded the FAIL and named the reason
        try:
            masters = [
                p
                for p in folder.iterdir()
                if p.is_file() and p.suffix.lower() == ".flac"
            ]
        except OSError as exc:
            self._record(
                step,
                Outcome.FAIL,
                f"{folder} could not be read, so whether the derived files exist "
                f"is NOT DETERMINED — which is never a pass: {exc!r}",
            )
            return
        if not masters:
            self._record(
                step,
                Outcome.FAIL,
                f"{folder} holds no FLAC master, so there is nothing the derived "
                f"files could have been derived FROM. Every rip writes FLAC first "
                f"(Critical rule #4), so this is a broken rip rather than a "
                f"missing transcode.",
            )
            return
        wanted = len(masters)

        def _derived_are_all_there() -> bool:
            try:
                return (
                    sum(
                        1
                        for p in folder.iterdir()
                        if p.is_file() and p.suffix.lower() == f".{ext}"
                    )
                    >= wanted
                )
            except OSError:
                return False

        from platterpus.uiscript import artifact_grading

        def _derived_are_there_and_verified() -> bool:
            # The files first, then the report's derived gate once the report
            # settles: a set of files whose verification did not run is a FAIL
            # (run C, 2026-10-22), and the shared predicate says why.
            if not _derived_are_all_there():
                return False
            path = artifact_grading.report_path(folder)
            report = artifact_grading.read_report(path) if path else None
            if artifact_grading.settle_state(report) != artifact_grading.SETTLE_SETTLED:
                self._deadline_timeout_detail = (
                    f"all {wanted} .{ext} file(s) are in {folder.name}, but the "
                    f"rip's report never settled, so whether they were verified is "
                    f"NOT DETERMINED, which is never a pass."
                )
                return False
            refused = artifact_grading.derived_verification_refusal(report)
            if refused is not None:
                self._deadline_outcome = Outcome.FAIL
                self._deadline_detail = f"{wanted} .{ext} file(s) exist, but {refused}"
            return True

        self._arm_deadline(step, seconds, _derived_are_there_and_verified)
        self._deadline_outcome = Outcome.PASS
        self._deadline_detail = (
            f"{wanted} .{ext} file(s) beside {wanted} FLAC master(s) in "
            f"{folder.name} — one per master, as {fmt} calls for"
        )
        self._deadline_timeout_detail = (
            f"no complete set of .{ext} files appeared beside the {wanted} FLAC "
            f"master(s) in {folder.name} within {seconds:.0f}s. The rip was made "
            f"with {fmt} selected and the derived output is what the user actually "
            f"plays, so this is a missing library entry. Note that the ripper's "
            f"own log cannot show this either way — cyanrip is always invoked "
            f"`-o flac` and the transcode happens afterwards, in us."
        )

    def _do_expect_verification(self, step: Step) -> None:
        """Assert this rip's post-rip checks LEFT A RESULT, not just a setting.

        **The assertion section F did not have, in the section the whole run is
        named for.** F is ARCHIVAL, titled *"every post-rip check on"*, and
        switches on `ctdb_verify_after_rip` and `verify_flac_after_rip`. What it
        then asserts is that those two settings round-tripped — which is a
        setting checked against itself, the exact vacuity K4 was demoted to UX
        for — and nothing asks whether the checks produced anything.

        On the 2026-09-22 run they did not. Section G is one 0.7s `rig-check`
        and a snapshot, then H starts a rip; CTDB over 14 tracks and a FLAC
        integrity pass over 14 files had about a second before the generation
        guard dropped them. F's own record says so plainly —
        ``gates.ctdb: "superseded — a newer rip started before this finished"``
        beside ``ctdb: null``, with the issue text *"an absent result is not a
        passed one"* — and the run reported 247 of 247 because no step reads it.
        Three of eight rips were in that state.

        **Delegates to the report's own backstop.** `rip_report` already compares
        what each gate CLAIMS against what its block CONTAINS and files
        `verification_superseded` / `verification_result_missing`; this reads
        those codes rather than recomputing the comparison. That backstop was
        written to need no cooperation from whatever dropped the work, and a
        second copy of its logic here would be a second thing to drift.

        **It waits**, because the post-rip chain runs after `wait-for-rip`
        returns — the same deferral `expect-derived-output` documents, and the
        reason K1-K3 survived the 2026-09-22 run at all: that verb's wait gave
        them 8.0s, 4.4s and 3.6s of grace nothing had promised them.

        Floor, so it cannot pass by finding nothing: **at least one gate must
        say its check ran** (``"ran"``, ``"ran — passed"`` or ``"ran — failed"``,
        `verification_gates.gate_claims_ran`). A rip with every check turned off carries no gate that
        could be superseded, and would otherwise satisfy "nothing was dropped"
        by having had nothing to drop.

        **A rip that did not finish ends the wait at once, as a FAIL.** The
        post-rip chain starts only after a successful rip, so on a failed or
        cancelled one there is nothing to wait for — and waiting is what the
        2026-09-24 run did: section F's rip was killed 95 s in and this step spent
        its full 600 s polling for results that could never arrive, then blamed
        "still running, or superseded", neither of which was true. It FAILs rather
        than passing or skipping: the section turned the checks on, and a run in
        which they never ran has not tested them.
        """
        from platterpus.uiscript import artifact_grading, record_grading

        try:
            seconds = float(step.args[0]) if step.args else 600.0
        except ValueError:
            self._record(
                step, Outcome.ERROR, f"{step.args[0]!r} is not a number of seconds"
            )
            return
        if seconds <= 0:
            self._record(step, Outcome.ERROR, "the timeout must be positive")
            return
        seconds = min(seconds, MAX_WAIT_S)

        folder = self._rip_album_dir(step)
        if folder is None:
            return  # the shared reader recorded the FAIL and named the reason

        def _report() -> dict[str, Any] | None:
            """This rip's report, or None while it is absent/unreadable/partial.

            Re-read on every poll rather than cached: the report is rewritten as
            each check lands, so a cached copy would answer about the moment the
            rip finished — which is the state this verb exists to refuse. Which
            file is "this rip's report" is `artifact_grading.report_path`'s
            answer, shared with the artifact verbs.
            """
            path = artifact_grading.report_path(folder)
            return artifact_grading.read_report(path) if path is not None else None

        def _every_gate_left_a_result() -> bool:
            # WHEN the record is final is `artifact_grading.settle_state`'s answer,
            # shared with every artifact verb so they cannot disagree about it.
            # What is left here is this verb's own question: the floor.
            report = _report()
            state = artifact_grading.settle_state(report)
            if state == artifact_grading.SETTLE_UNFINISHED:
                outcome = report.get("outcome") if report is not None else None
                status = outcome.get("status") if isinstance(outcome, dict) else None
                # Which pass each exit is (schema v31), phrased once for every
                # reader; an older report keeps "ripper exit N".
                exits = rip_pass_exit.PassExits.from_outcome(outcome).phrase()
                self._deadline_outcome = Outcome.FAIL
                self._deadline_detail = (
                    f"the rip for {folder.name} did not finish (outcome "
                    f"{status!r}, {exits}), so no post-rip check "
                    f"ran — there was nothing to wait for. This section's checks "
                    f"are UNTESTED by this run; the rip's own failure is the "
                    f"finding, and the report's `outcome.failure_hint` says why."
                )
                return True
            if state != artifact_grading.SETTLE_SETTLED or report is None:
                return False
            refused = record_grading.verification_refusal(report)
            if refused is not None:  # run C, 2026-10-22; C1, a failed gate, 2026-11-03
                self._deadline_outcome = Outcome.FAIL
                self._deadline_detail = f"for {folder.name}, {refused}"
                return True
            verification = report.get("verification")
            gates = (
                verification.get("gates") if isinstance(verification, dict) else None
            )
            # The floor: nothing ran, so nothing is being claimed. Asked through
            # `gate_claims_ran`, not `== "ran"`: since schema v39 a gate with a
            # result says "ran — passed" or "ran — failed", and a bare equality
            # would read every finished check as one that never ran.
            from platterpus.verification_gates import gate_claims_ran

            return isinstance(gates, dict) and any(
                gate_claims_ran(gate) for gate in gates.values()
            )

        self._arm_deadline(step, seconds, _every_gate_left_a_result)
        self._deadline_outcome = Outcome.PASS
        self._deadline_detail = (
            f"every post-rip check this rip started left a result in "
            f"{folder.name} — no gate claims to have run over a missing block, "
            f"and none was dropped by a later rip"
        )
        self._deadline_timeout_detail = (
            f"the post-rip checks for {folder.name} did not all leave a result "
            f"within {seconds:.0f}s. Either they are still running, or a later "
            f"rip superseded them — read the report's `issues` for "
            f"`verification_superseded` / `verification_result_missing`, which "
            f"name which check and why. An absent result is not a passed one, "
            f"and a section that turns a check ON has not tested it by reading "
            f"the setting back."
        )

    def _do_expect_log_well_formed(self, step: Step) -> None:
        """Assert the ripper's log is an INTACT, ATTESTED record — either verdict.

        **Section I is ARCHIVAL for the log's completion footer and nothing
        asserted the footer.** Its only graded step was ``expect-status
        cancelled``, a substring match on a widget label — the same defect as the
        ``expect-status Done`` that cost §N a run, sitting in the one section
        whose entire subject is whether the record survived a cancel (round 14
        lap 10: a cancel destroyed it).

        **Neither existing verb states §I's claim, and this is measured rather
        than reasoned.** In the 2026-09-03 bundle the cancelled rip's log reads
        ``rip_completed=True, 3 of 14, interrupted_at=None`` — cyanrip signs off
        a cancelled rip with a *completed* footer. So :meth:`_do_expect_rip_complete`
        would **pass** on it while saying nothing about §I, and an inverse
        "expect-interrupted" would **fail** on real data. The proposition §I needs
        is a third one: *the record is well-formed, whatever the rip's verdict.*

        What is graded:

        * **the completion footer is present** — tri-state, absent is NOT
          DETERMINED and never a pass, and **either verdict passes** because §I is
          about the record and not about the outcome;
        * **the log is not truncated**;
        * **the FUN512 signature is present and the right shape.** This is the
          load-bearing one: cyanrip writes it at the end of its normal path,
          which a first SIGTERM still reaches (its ``atexit`` only unlocks the
          tray), so a rip killed hard, or sent a second signal inside a read
          (TASKS R357), leaves an *unattested* log — precisely the failure §I is
          named for.
          A missing signature and a malformed one are reported as the different
          things they are, via
          :func:`~platterpus.parsers.cyanrip_log.fun512_signature_is_malformed`,
          because "the rip was killed" and "the digest is wrong" send a reader in
          opposite directions.

        What is deliberately **not** graded: whether the rip finished — that is
        :meth:`_do_expect_rip_complete`'s proposition, and asserting it here would
        make this verb unusable in the section it was written for. An incomplete
        last track block is graded **only** when the footer claims completion, in
        which case the record contradicts itself; after a cancel it is expected,
        and is reported rather than graded.

        Floors, so this cannot pass by finding nothing: a log must exist, it must
        be *this* section's rip, its completion footer must be present (tri-state
        — absent is never a pass), and its ``Log FUN512:`` signature must be
        present and well-formed. An empty or truncated file fails those.

        **Track blocks are NOT among them, and that is deliberate.** The floor
        used to be "at least one track block", and on the 2026-09-11 rig run it
        failed a correct archival record: this section cancels during track 1, so
        zero completed blocks is the *expected* shape and the log was otherwise
        complete and signed. A count of track blocks is now graded only against
        the footer — a footer claiming completion over zero blocks is a record
        contradicting itself and still fails.
        """
        from platterpus.parsers.cyanrip_log import fun512_signature_is_malformed

        # READ THE ARTIFACT, not the window's parsed snapshot of it. The two
        # were different documents on the 2026-09-09 rig run; the guards and
        # the reasoning live in `_rip_log_from_disk`.
        parsed = self._rip_log_from_disk(step)
        if parsed is None:
            return

        problems: list[str] = []

        # THE FOOTER — present, either verdict. Tri-state.
        if parsed.rip_completed is None:
            problems.append(
                "the log carries NO completion footer, so whether the ripper "
                "signed off is NOT DETERMINED — which is never a pass, and is "
                "the exact loss this section exists to detect"
            )

        if parsed.log_truncated:
            problems.append("the log is truncated — the record itself is incomplete")

        # THE SIGNATURE — the part a hard kill destroys.
        signature = parsed.log_checksum.strip()
        if not signature:
            problems.append(
                "the log carries NO `Log FUN512:` signature — cyanrip writes it "
                "at the end of its normal path, which a first SIGTERM still "
                "reaches, so an unattested log means the process was killed or "
                "sent a second signal before it got there. The record cannot be "
                "verified"
            )
        else:
            malformed = fun512_signature_is_malformed(signature)
            if malformed:
                problems.append(
                    f"the `Log FUN512:` signature is present but malformed "
                    f"({malformed}) — a wrong digest and a missing one are "
                    "different findings and this is the wrong-digest one"
                )

        # FLOOR — CONDITIONED ON THE FOOTER, because this is the one verb whose
        # proposition holds for a rip that did NOT finish. It was unconditional
        # and failed a correct archival record on the 2026-09-11 rig run: §I
        # cancels during track 1, so zero completed blocks is the expected shape.
        # The docstring above carries the floors that remain; the reasoning and
        # the artifact are in `tests/test_uiscript_log_from_disk.py`.
        if not parsed.tracks and parsed.rip_completed:
            problems.append(
                "the footer claims the rip completed but the log carries no "
                "track blocks at all — the record disagrees with itself"
            )

        # SELF-CONSISTENCY, not a fixed expectation: an incomplete last block
        # contradicts a completed footer, and is ordinary after a cancel.
        if parsed.last_track_incomplete and parsed.rip_completed:
            problems.append(
                "the footer claims the rip completed but the last track's block "
                "is incomplete — the record disagrees with itself"
            )

        verdict = (
            "not determined"
            if parsed.rip_completed is None
            else ("completed" if parsed.rip_completed else "did not complete")
        )
        detail = (
            f"footer says {verdict}; "
            f"{len(parsed.tracks)} track block(s); "
            f"signature {'present' if signature else 'ABSENT'}"
        )
        if parsed.last_track_incomplete:
            detail += "; last track block incomplete (reported, not graded here)"
        if not parsed.tracks and parsed.rip_completed is False:
            detail += (
                "; zero blocks is expected here — the rip was stopped before it "
                "finished a track, and this verb grades the RECORD, not the rip"
            )
        if parsed.interrupted_at:
            detail += f"; interruption recorded at {parsed.interrupted_at!r}"

        if problems:
            self._record(step, Outcome.FAIL, "; ".join(problems) + f" [{detail}]")
        else:
            self._record(step, Outcome.PASS, detail)

    def _do_expect_rip_complete(self, step: Step) -> None:
        """Assert the last rip FINISHED, read from the ripper's own log.

        **The assertion `expect-status Done` should always have been.** On
        2026-09-03 section N — ARCHIVAL, *"the accuracy claim itself"* — failed
        while its rip was fine: 14 of 14 tracks written, ``Ripping errors: 0``,
        completion footer intact, ``secure re-read genuinely exercised: YES``.
        The step failed because the status line read *"Read stability: tracks 3,
        4, 5 still didn't read identically even after an automatic re-rip"*, and
        that sentence does not contain the word "Done".

        The product is right and the assertion was wrong.
        :mod:`platterpus.ui.rip_progress` deliberately overwrites the completion
        line with the stability summary, because a 2026-07-28 audit found the
        unattended user being told *"all tracks ripped cleanly"* while the window
        said a track never read reproducibly. `expect-status Done` therefore
        conflates **finished** with **finished clean**, and on a disc holding one
        track that will not converge it can only ever report the second.

        **The fix is not a looser match.** A loosened assertion with a confident
        comment is worse than no assertion — so this does not accept "Done or a
        warning"; it asserts a different and stronger proposition, against the
        artifact rather than the display: the *ripper's own* completion record.
        That is `CLAUDE.md`'s *assert against the source artifact* applied to the
        acceptance script, and it makes the check disc-independent, which
        `expect-status Done` could never be.

        **Every answer here is tri-state.** A log with no completion footer
        reports NOT DETERMINED and FAILS: an absence is a fact about the capture
        before it is a fact about the rip, and it is never a pass.

        **What it deliberately does NOT grade: read instability.** A track whose
        re-reads disagree is a fact about the *disc*, already surfaced three other
        ways (the status line, `rig-check`'s paranoia row, and the per-track
        verdict in the EAC-compatible log, which since 0.6.35 no longer stamps
        such a track ``Copy OK``). Grading it here would make the acceptance run
        fail on an ordinary CD, which the script's own header promises it accepts.
        It is *counted and reported* in the detail either way, because a fact
        dropped silently reads as a fact absent.

        Floors, so this cannot pass by finding nothing: a log must exist, it must
        carry at least one track, and its own tally must agree with itself.
        """
        # READ THE ARTIFACT, not the window's parsed snapshot of it. The two
        # were different documents on the 2026-09-09 rig run; the guards and
        # the reasoning live in `_rip_log_from_disk`.
        parsed = self._rip_log_from_disk(step)
        if parsed is None:
            return

        problems: list[str] = []

        completed = parsed.rip_completed
        if completed is None:
            problems.append(
                "the log carries no completion footer, so whether the rip "
                "finished is NOT DETERMINED — which is never a pass"
            )
        elif not completed:
            reason = parsed.rip_completed_reason.strip()
            problems.append(
                "the log says the rip did not complete"
                + (f" ({reason})" if reason else " and gives no reason")
            )

        if parsed.interrupted_at:
            problems.append(
                f"the ripper recorded an interruption at {parsed.interrupted_at!r}"
            )
        if parsed.log_truncated:
            problems.append("the log is truncated — the record itself is incomplete")
        if parsed.last_track_incomplete:
            problems.append("the last track's block is incomplete in the log")

        # FLOORS. A completion footer on a log with no tracks is not a rip.
        if not parsed.tracks:
            problems.append("the log carries no track blocks at all")
        # THE DENOMINATOR IS THE DISC, NOT THE SELECTION — measured, from seven
        # real rips in the 2026-09-03 bundle. cyanrip's footer reads
        # ``Rip completed:  yes (2 of 14 tracks)`` for a two-track selection off
        # a fourteen-track disc, so ``tracks == total`` is TRUE ONLY for a
        # whole-disc rip. The first version of this handler asserted exactly
        # that, which would have failed all five partial-rip sites it was added
        # to — turning five passing ARCHIVAL sections into five failures, worse
        # than the defect it was written for.
        #
        # The invariant that actually holds, on all seven of those rips, is that
        # the footer's completed count equals the number of track blocks the log
        # carries: the record agrees with itself. That is disc-independent AND
        # selection-independent, which is the property this verb exists to have.
        done, total = parsed.rip_completed_tracks, parsed.rip_completed_total
        if total is not None and total < 1:
            problems.append(f"the log's own disc total is {total}")
        if done is not None and done < 1:
            problems.append(f"the log says {done} tracks completed")
        if done is not None and done != len(parsed.tracks):
            problems.append(
                f"the log claims {done} track(s) completed but carries "
                f"{len(parsed.tracks)} track block(s) — the record disagrees "
                "with itself"
            )
        if done is not None and total is not None and done > total:
            problems.append(f"the log tallies {done} completed of a {total}-track disc")

        # The disc-quality census: reported, never graded. Tri-state per track,
        # so "we did not measure convergence" cannot render as "it converged".
        unstable = [
            t.number for t in parsed.tracks if t.secure_rerip_converged is False
        ]
        unmeasured = sum(1 for t in parsed.tracks if t.secure_rerip_converged is None)
        census = f"{len(parsed.tracks)} track(s) in the log"
        if unstable:
            census += (
                f"; read stability: track(s) {', '.join(str(n) for n in unstable)} "
                "did NOT converge — a property of the disc, reported here and "
                "deliberately not graded by this step"
            )
        elif unmeasured == len(parsed.tracks):
            census += "; convergence not measured (no secure re-read in this rip)"
        else:
            census += "; every measured track converged"

        if problems:
            self._record(step, Outcome.FAIL, "; ".join(problems) + f" [{census}]")
            return
        self._record(
            step,
            Outcome.PASS,
            f"the ripper's own log records the rip as complete — {census}",
        )

    def _do_rip(self, step: Step) -> None:
        """Press Start.

        Routed through `RipControls._on_start`, which is the slot the button is
        connected to: it builds the real `RipParameters` from the real UI state and
        emits `rip_requested`. Constructing parameters here instead would be a second
        description of what a rip *is*, and it would drift the first time a control
        was added.

        Refuses when the controls themselves say they cannot start, and says which —
        an unstarted rip that reports PASS is the worst outcome available here.

        **Why an open dialog is one of those refusals (0.6.18).** The two guards
        below it — "a rip is already running" and `can_start()` — are both read on
        the GUI thread and **both pass while a modal is up**, because the window
        opens the overwrite confirmation *before* it creates the worker and the
        controls are still enabled behind it. Qt delivers this runner's timer
        events inside a modal's nested event loop (the property that lets a
        script dismiss a modal at all), so the batch keeps advancing: a second
        `rip` step reaches here, both guards say yes, and answering the first
        dialog then launches **two concurrent cyanrip processes against one
        drive**. `CLAUDE.md`'s recurring trap, in the harness rather than the
        product — *did I check the preconditions where the thing HAPPENS, or
        where it was scheduled?*
        """
        # REMEMBER WHICH LOG WAS CURRENT WHEN THIS SECTION ASKED FOR A RIP —
        # TAKEN HERE, AHEAD OF EVERY REFUSAL PATH, AND THAT PLACEMENT IS THE FIX.
        #
        # The log-grading verbs read the file on disk (`_rip_log_from_disk`), and
        # WHICH file that is comes from `window._last_rip_log_file` — which, like
        # `_last_rip_log` beside it, is SESSION-scoped: both hold the previous
        # section's rip until a new one finishes and replaces them. Without a
        # freshness key a verb reports a green completion for a rip that never
        # started — the previous section's, in a transcript claiming this one's.
        # That is the "satisfied by the WRONG thing" shape, and strictly worse
        # than the `expect-status Done` it replaced.
        #
        # So this key stays a fact about the WINDOW's state even though the
        # grading moved to the artifact, and it has to: the file on disk has not
        # changed at the moment a refused `rip` returns, so nothing about it could
        # tell the two apart.
        #
        # The first version of this marker sat on the SUCCESS path, one line
        # above `QTimer.singleShot`. That is precisely backwards: the case the
        # guard exists for is a rip that was REFUSED — no disc, Start disabled,
        # a rip already running — and on every one of those paths the marker was
        # never taken, so the guard could not fire. Caught by the test written
        # for it, which is the only reason it is not in the release.
        #
        # Keyed on OBJECT IDENTITY rather than a bool: "has a rip finished since
        # I asked for one" is a fact about a specific log, and a flag scoped to
        # the runner would need resetting at a moment no call site owns — the
        # `_signalled` defect `CLAUDE.md` records under *when a flag needs a
        # reset, ask whether it wanted to be an identity comparison*.
        self._rip_log_when_requested = getattr(self._window, "_last_rip_log", None)
        # Which rip `cancel-rip` may stop: only one this step started. Set here,
        # ahead of every refusal, and made True only on the path that presses
        # Start. On the 2026-10-04 rig run section I's `rip` was refused because
        # section F's seven-hour rip was still running, and its `cancel-rip` then
        # cancelled F's rip.
        self._last_rip_step_started = False
        controls = getattr(self._window, "_rip_controls", None)
        if controls is None:
            self._record(step, Outcome.ERROR, "no rip controls on the window")
            return
        refusal = self._start_refusal()
        if refusal:
            self._record(step, Outcome.FAIL, refusal)
            return
        # A scan in flight disables Start for a few seconds; run A's `rip` was
        # refused by exactly that. Wait for it, then decide as below.
        if self._wait_for_scan_then(step, lambda: self._press_start(step, controls)):
            return
        self._record(step, *self._press_start(step, controls))

    def _start_refusal(self) -> str:
        """Why Start must not be pressed now (a dialog, a rip running), or ``""``."""
        blocking = _active_dialog()
        if blocking is not None:
            title = blocking.windowTitle()
            # **NAME THE VERB THAT ANSWERS *THIS* DIALOG.** The generic advice was
            # `ok` / `cancel`, which is wrong for the release picker: `answer-dialog`
            # presses a button, and the picker needs a ROW CHOSEN, which only
            # `pick-release` does. An operator who followed the message would press
            # Ok on a picker with no selection. Reported from the rig on 2026-08-26,
            # where this exact message sent someone to the wrong verb — a diagnosis
            # that is accurate about the problem and wrong about the remedy is the
            # shape `CLAUDE.md` warns about (every word true, the message wrong).
            fix = (
                "Answer it in the script with `pick-release <mbid|N>` — "
                "`answer-dialog` presses a button and this dialog needs a row "
                "selected, so Ok alone would not resolve it."
                if title == _RELEASE_PICKER_TITLE
                else "Answer it in the script (`ok` / `cancel`) before ripping."
            )
            return (
                f"a dialog is waiting for an answer: {title!r}. Refusing to press "
                "Start behind it — the previous step's rip may not have been "
                "created yet, and starting a second one would put two ripper "
                f"processes on one drive. {fix}"
            )
        if getattr(self._window, "_rip_worker", None) is not None:
            return "a rip is already running"
        return ""

    def _press_start(self, step: Step, controls: object) -> tuple[Outcome, str]:
        """Press Start if everything still allows it, read at the press itself."""
        refusal = self._start_refusal()
        if refusal:
            return Outcome.FAIL, refusal
        can_start = getattr(controls, "can_start", None)
        if callable(can_start) and not can_start():
            return Outcome.FAIL, (
                "the Start button is not enabled — no disc identified, no drive "
                "selected, or a rip/scan is already active"
            )
        start = getattr(controls, "_on_start", None)
        if start is None:
            return Outcome.ERROR, "the rip controls have no _on_start()"
        self._last_rip_step_started = True
        self._last_rip_step = step
        QTimer.singleShot(0, start)
        return Outcome.PASS, "start requested"

    def _do_pick_release(self, step: Step) -> None:
        """Answer the MusicBrainz release picker without a person.

        **Why this is a verb and not an app setting.** A disc with more than one
        MusicBrainz candidate opens a modal picker and waits, which is correct
        behaviour for a person and fatal for an unattended batch — the rig disc
        (*Every Breath You Take — The Classics*) returns **four**. Auto-choosing
        one *in the product* would silently pick the tags for every ambiguous
        disc a user ever rips, which is a real archival decision and not ours to
        make on their behalf. In a **script** it is exactly right: the choice is
        written down, it is in the transcript, and it applies only to this run.
        `CLAUDE.md`: a new testing capability is a script verb.

        Usage — ``pick-release <mbid|prefix|N>``. An MBID (or an unambiguous
        prefix of one) is preferred over a row number, because MusicBrainz
        ordering is not stable and ``pick-release 2`` would silently mean a
        different release next month.

        Non-blocking, like `wait-for-rip`: it arms the deadline with a predicate
        the tick polls, so the GUI keeps running while the scan finishes. Qt
        delivers timer events inside a modal's nested event loop, which is the
        whole reason a script can dismiss a modal at all.

        **A picker that never appears is a PASS, and that needs justifying** —
        it is exactly the "satisfied by finding nothing" shape. It is only
        accepted alongside *positive* evidence: tracks are loaded, so the disc
        identified unambiguously and there was genuinely nothing to pick. Waiting
        with an empty track table keeps waiting until the timeout.
        """
        # `args[0]`, never `joined()`: with the optional timeout present,
        # `joined()` returns "d14a7546… 60" and the MBID would match nothing.
        # Caught by a test that passes the timeout, which the first version
        # of this verb did not have.
        #
        # TASKS R388: `<a> or <b>` tries each in turn (the rig's own release
        # where the disc offers it, else the first row, so the owner's runs
        # stay comparable and anyone else's disc is picked too), and `started`
        # is the release `start-disc` read: the disc the run started with.
        wanted, rest, problem = _pick_alternatives(
            step.args, getattr(self, "_start_release", "")
        )
        if problem:
            self._record(step, Outcome.ERROR, problem)
            return
        try:
            seconds = float(rest[0]) if rest else 120.0
        except ValueError:
            self._record(step, Outcome.ERROR, f"{rest[0]!r} is not a number of seconds")
            return
        if seconds <= 0:
            self._record(step, Outcome.ERROR, "the timeout must be positive")
            return
        seconds = min(seconds, MAX_WAIT_S)
        self._arm_deadline(step, seconds, lambda: self._try_pick_release(wanted))
        self._deadline_timeout_detail = (
            f"no release picker appeared within {seconds:.0f}s and no tracks "
            "loaded either — the disc scan did not finish, so nothing was chosen"
        )

    def _note_first_release(self, mbid: str) -> None:
        """The release ``pick-release started`` picks, when no ``start-disc`` ran.

        TASKS R388: the Full and one-disc runs set it at E (``start-disc``); a
        bundle that sets up the disc with its own ``pick-release`` (the Drive
        tests bundle, Close the console mid-rip) has the first release this run
        picked instead, so its later ``pick-release started`` means the disc it
        began with too. Never overrides ``start-disc``'s.
        """
        if not getattr(self, "_start_release", "") and _MBID_RE.match(mbid or ""):
            self._start_release = mbid

    def _loaded_track_count(self) -> int:
        """How many track rows the window is showing right now.

        One reader, used by both phases of `pick-release`, so "are the tracks
        there yet" cannot be answered two different ways by the same verb.
        """
        table = getattr(self._window, "_track_table", None)
        if table is None:
            return 0
        tracks = getattr(table, "tracks", None)
        return len(tracks()) if callable(tracks) else 0

    def _try_pick_release(self, wanted: tuple[str, ...]) -> bool:
        """One poll: choose in the picker if it is up, then wait for the tracks.

        Returns True when the wait is over. Sets `_deadline_outcome` /
        `_deadline_detail` so the transcript records *which* release was taken,
        out of how many, rather than a bare "ok".

        **Two phases, and the second one is the bug fix (0.6.17).** Accepting the
        dialog is not the end of the work: `MainWindow._fetch_release_detail`
        *emits* to the MusicBrainz worker thread rather than calling it, so when
        `dialog.accept()` returns, the release detail has not been fetched, the
        tags are not applied and the track table is still empty. The first
        version of this verb returned True right there, so every step after it
        raced a network round-trip it never waited for — and lost, every time.
        Measured on the rig (2026-08-18, app 0.6.16): the picker was accepted at
        `20:08:25,436` and `expect-tracks 3` failed with "found 0" at
        `20:08:25,560` — **124 ms** later, three times in one run across two
        sections. The tracks did arrive; nothing was watching for them. Eight of
        that run's eight failures descend from this one line.

        So after choosing we keep polling until the track table is non-empty.
        That also makes the two arms of this verb symmetric, which is the deeper
        point: the "no picker appeared" arm already refused to pass on an empty
        table (see the docstring above — *satisfied by finding nothing*), while
        the "picker appeared" arm passed on one. A verb that demands positive
        evidence on one branch and not the other has not applied the rule; it
        has applied it where it was first noticed.
        """
        # Phase 2: a release was chosen on an earlier tick — wait for it to land.
        if self._picked_release is not None:
            mbid, title, row, total = self._picked_release
            loaded = self._loaded_track_count()
            if loaded == 0:
                # Re-point the timeout message at where we actually are. The one
                # set at arming time ("no release picker appeared") would now be
                # a false statement — the picker appeared and was answered, and
                # a report that says otherwise sends the next reader looking in
                # the wrong subsystem.
                # `LOG_POINTER` names the log FILE, rather than saying "the log"
                # and leaving the reader to find it — the rule
                # `tests/test_failure_surfaces.py` enforces, and a transcript
                # read on another machine is exactly where a bare "check the
                # log" has no referent.
                from platterpus.ui.failure_text import LOG_POINTER

                self._deadline_timeout_detail = (
                    f"chose {mbid} ({title}) — row {row} of {total} — but no "
                    "tracks ever loaded. The release detail fetch (MusicBrainz) "
                    f"did not finish or returned nothing. {LOG_POINTER}"
                )
                return False  # the MB detail fetch is still in flight
            self._deadline_detail = (
                f"chose {mbid} ({title}) — row {row} of {total}; "
                f"{loaded} track(s) loaded"
            )
            self._note_first_release(mbid)
            return True

        dialog = _release_picker()
        if dialog is None:
            loaded = self._loaded_track_count()
            # Loaded rows alone do not mean identified: a disc MusicBrainz does
            # not know loads placeholder rows and opens "Rip as unknown album".
            # On the 2026-10-04 rig runs this arm said "the disc identified
            # unambiguously" with that dialog on screen and no release held,
            # and only `expect-identified` caught it. So it passes on a held
            # release, fails on the unknown-album dialog, and otherwise waits:
            # the lookup may still be running.
            if _unknown_album_dialog() is not None:
                self._deadline_outcome = Outcome.FAIL
                self._deadline_detail = (
                    f"no picker appeared: MusicBrainz does not know this disc, and "
                    f"'Rip as unknown album' is open over {loaded} placeholder "
                    "row(s). Nothing to pick, and nothing identified: put in a disc "
                    "MusicBrainz knows."
                )
                return True
            # The same fact `expect-identified` keys on, read the same way: a
            # well-formed release id, not the rows it would explain.
            release_id = _held_release_id(self._window)
            if loaded > 0 and _MBID_RE.match(release_id):
                self._deadline_detail = (
                    f"no picker appeared and {loaded} track(s) are loaded for "
                    f"release {release_id} — the disc identified "
                    "unambiguously, so there was nothing to pick"
                )
                self._note_first_release(release_id)
                return True
            if loaded > 0:
                # Rows, but no release: the arming message ("no tracks loaded")
                # would now be false if the wait runs out here.
                self._deadline_timeout_detail = (
                    f"no release picker appeared, and {loaded} row(s) loaded but no "
                    "release was identified before the wait ran out: the "
                    "MusicBrainz lookup did not finish, so nothing was chosen"
                )
            return False  # scan or lookup still running; keep waiting

        stale = superseded_picker(self._window, dialog)
        if stale:
            self._deadline_timeout_detail = f"nothing chosen: {stale}"
            return False
        releases = list(getattr(dialog, "_releases", []))
        index = next(
            (
                found
                for one in wanted
                if (found := _match_release(releases, one)) is not None
            ),
            None,
        )
        if index is None:
            offered = ", ".join(getattr(r, "mbid", "?") for r in releases) or "none"
            asked = " or ".join(repr(one) for one in wanted)
            self._deadline_outcome = Outcome.FAIL
            self._deadline_detail = (
                f"{asked} is not among the {len(releases)} release(s) offered: "
                f"{offered}. Leaving the picker open rather than choosing something "
                "else — a rip tagged from the wrong release is worse than a failed step."
            )
            return True

        chosen = releases[index]
        problem = _accept_release_row(dialog, index)
        if problem:
            self._deadline_outcome = Outcome.ERROR
            self._deadline_detail = problem
            return True
        mbid = getattr(chosen, "mbid", "?")
        title = getattr(chosen, "title", "") or "?"
        # Hand off to phase 2 rather than declaring victory: the window has only
        # just *asked* for the release detail. See this method's docstring.
        self._picked_release = (mbid, title, index + 1, len(releases))
        return False

    def _do_wait_for_rip(self, step: Step) -> None:
        """Wait for the rip to finish, up to a timeout.

        Non-blocking: it arms the runner's own deadline with a predicate, so the GUI
        thread keeps running its event loop while a rip that takes 25 minutes
        proceeds. A `time.sleep` here would freeze the window for the whole rip and
        break the very thing being measured.

        The predicate is "the window no longer holds a rip worker", which is what
        `_on_rip_finished` clears — the same fact the UI uses to re-enable its
        controls, rather than a second notion of doneness that could disagree.
        """
        try:
            seconds = float(step.args[0])
        except ValueError:
            self._record(step, Outcome.ERROR, f"{step.args[0]!r} is not a number")
            return
        if seconds <= 0:
            self._record(step, Outcome.ERROR, "a rip needs a positive timeout")
            return
        # THE CEILING THIS STEP MAY USE: ten hours, or sixteen for a step that
        # says `overnight` (R356; why one step and not the global cap is beside
        # `MAX_OVERNIGHT_RIP_WAIT_S`). Any other second word is a typing mistake,
        # refused rather than read as the ordinary ceiling.
        ceiling, problem = rip_wait_ceiling(step.args[1:])
        if problem:
            self._record(step, Outcome.ERROR, problem)
            return
        # A BOUND THAT IS TOO GENEROUS MUST NOT BECOME NO BOUND AT ALL.
        #
        # **This cost a night of drive time on 2026-08-24.** The old code recorded
        # FAIL and `return`ed on an over-cap request, so `wait-for-rip 21600` — six
        # hours, against a three-hour cap — waited **zero seconds**. The very next
        # step then graded a rip that had started 0.4 s earlier, the remaining
        # sections ran against a live drive, a `-x -I` cache probe opened the same
        # device 1.2 s later, and the unattended-quit helper declared the batch
        # finished and killed the reader at 1.48% of track 1. The whole-disc secure
        # re-read that section existed for produced no evidence at all.
        #
        # The author's intent in an over-long timeout is unambiguously *"wait a
        # long time"*. Refusing to wait is the one reading that cannot be what they
        # meant, and it is the dangerous one: every later step silently becomes a
        # measurement of a different machine state. So the request is CLAMPED and
        # the wait happens.
        #
        # The clamp is still reported — loudly, in the outcome's detail either way
        # — because a script asking for more than the cap is a script whose author
        # believes something false about the harness, and silence would leave them
        # believing it. Reported and honoured, rather than reported and refused.
        #
        # (`CLAUDE.md`: *"fail-safe" is defined against the thing being protected*.
        # The thing protected here is the disc pass, not the harness's tidiness.)
        capped = min(seconds, ceiling)
        clamp_note = ""
        if capped < seconds:
            clamp_note = (
                f" [CLAMPED: asked for {seconds:.0f}s, the cap is "
                f"{ceiling:.0f}s — waiting the cap, not skipping the wait]"
            )
            log.warning(
                "ui script L%s: wait-for-rip asked for %.0fs; clamping to the "
                "%.0fs cap and waiting it",
                step.line_no,
                seconds,
                ceiling,
            )
        window = self._window
        # NOTHING RUNNING IS A FAILURE, NOT AN INSTANT PASS.
        #
        # The predicate below is "no rip worker exists", which is true both when a
        # rip has finished and when one never started. On the 2026-08-12 rig run
        # `rip` had just failed — Start was disabled because the disc never
        # identified — and this step then reported **ok immediately**, in SECTION
        # D, in a transcript whose whole purpose was proving the rip happened.
        # The fork logged it as a vacuous pass and they were right: a wait that
        # succeeds by finding nothing is the shape this script's own header
        # forbids in point 3.
        if getattr(window, "_rip_worker", None) is None:
            # NAME THE MODAL IF THERE IS ONE. "No rip is running" is true and
            # useless when the reason is that the app is holding a confirmation
            # up and waiting for a person: the rip was requested, the worker just
            # does not exist yet. On the rig that read as an unexplained failure
            # (0.6.18) — the diagnosis was in the app, on screen, and not in the
            # transcript.
            blocking = _active_dialog()
            detail = (
                "no rip is running, so there is nothing to wait for — this step "
                "reports the state it found rather than passing on an empty room"
            )
            if blocking is not None:
                title = blocking.windowTitle()
                # SAME CORRECTION AS `rip`'s GUARD, APPLIED HERE TOO. Both sites
                # named `answer-dialog` unconditionally, and for the release picker
                # that is the wrong verb: `answer-dialog` presses a button and the
                # picker needs a ROW SELECTED, so Ok alone resolves nothing. Fixed
                # in both places at once rather than at the one an operator
                # happened to hit — `CLAUDE.md` / `docs/testing.md` §5.o: a rule
                # enforced at the place it was learned is not enforced.
                if title == _RELEASE_PICKER_TITLE:
                    remedy = (
                        "Put `pick-release <mbid|N> 120` BEFORE `rip`, not after: "
                        "this dialog opens from the disc scan rather than from the "
                        "rip, and it needs a row chosen — `answer-dialog ok` "
                        "presses a button and would leave it unresolved."
                    )
                else:
                    remedy = (
                        f"Put `answer-dialog ok 30 {title}` between `rip` and this "
                        "step. NOT a bare `ok`: the confirmation appears a beat "
                        "after `rip` returns, so `ok` would race it and fail with "
                        "'no dialog is open' about half the time."
                    )
                detail += (
                    f". A dialog is waiting for an answer: {title!r} — the rip was "
                    "requested but the app is blocked on it, so no worker exists "
                    f"yet. {remedy}"
                )
            # The clamp travels here too. It is already in the app log, but the
            # TRANSCRIPT is what the other project reads and what a person greps
            # at 6am — `CLAUDE.md`: a diagnosis captured and never surfaced is the
            # same bug from the reader's side.
            self._record(step, Outcome.FAIL, (detail + clamp_note).strip())
            return
        # THE SCRIPT'S NUMBER IS WHAT IT EXPECTS; THE CEILING IS WHAT CANCELS
        # (R253, the owner's option A of 2026-12-01). Armed for the ceiling, so a
        # rip still within its own limits is never cut off at the script's guess;
        # `_service_deadline` says so when a rip runs past what was expected.
        self._arm_deadline(
            step, ceiling, lambda: getattr(window, "_rip_worker", None) is None
        )
        self._deadline_expected_s = capped
        self._deadline_ends_run_on_timeout = True
        self._deadline_timeout_detail = (
            f"the rip was still running at the {ceiling:.0f}s ceiling, "
            f"{ceiling - capped:.0f}s past the {capped:.0f}s this step expected"
        )
        # AFTER arming, which resets both detail fields. Carried into whichever
        # outcome the wait produces, so the clamp is visible in the transcript on
        # the success path too — a script that asked for six hours and got three
        # needs to know that on the run where it did not matter, not only on the
        # run where it did.
        if clamp_note:
            self._deadline_detail = (self._deadline_detail + clamp_note).strip()
            self._deadline_timeout_detail = (
                f"the rip was still running when the {capped:.0f}s cap "
                f"expired{clamp_note}"
            )

    def _do_cancel_rip(self, step: Step) -> None:
        """Cancel a rip in progress, through the window's own Cancel handler.

        Only a rip this script's most recent `rip` step started. A rip still
        running from an earlier step is another section's evidence, and stopping
        it fails that section after the fact, in a transcript that cannot show it.
        """
        if getattr(self._window, "_rip_worker", None) is None:
            self._record(step, Outcome.FAIL, "no rip is running")
            return
        if not self._own_rip_running():
            self._record(
                step,
                Outcome.FAIL,
                "the rip running now was not started by this script's last `rip` "
                "step (that step was refused, or none ran), so it belongs to an "
                "earlier step; refusing to cancel it",
            )
            return
        handler = getattr(self._window, "_on_rip_cancel", None)
        if handler is None:
            self._record(step, Outcome.ERROR, "the window has no _on_rip_cancel()")
            return
        self._record(step, Outcome.PASS, "cancel requested")
        cause = CancelCause(BY_SCRIPT_STEP, f"`{step.source}` (L{step.line_no})")
        QTimer.singleShot(0, lambda: handler(cause))

    # --- Verbs: Settings, by config field name --------------------------------
    #
    # **Field names, not row labels**, and that is a deliberate change from the
    # vocabulary's first draft. A row label is display text: it is translated,
    # re-worded, and re-ordered, so a script keyed on it breaks for reasons that have
    # nothing to do with the setting. The `Config` field name is the same string the
    # TOML file uses, the validator names in its errors, and a bug report quotes —
    # one identifier all the way down.
    #
    # **Every scripted set goes through the real validator.** `settings_validation`
    # is the source of truth for what a field may hold (`CLAUDE.md`: validation lives
    # in a pure, testable function, and the widget's own range is a convenience, not
    # the check). A script bypassing it could persist a value the dialog would have
    # refused, and the next launch would silently reset it — a config file that
    # disagrees with the run that wrote it.

    def _do_set(self, step: Step) -> None:
        """``set <config-field> <value>`` — change a setting and persist it."""
        field = step.args[0]
        raw = " ".join(step.args[1:])
        current = getattr(self._window, "_config", None)
        if current is None:
            self._record(step, Outcome.ERROR, "the window has no config")
            return
        if not hasattr(current, field):
            self._record(
                step,
                Outcome.ERROR,
                f"no setting called {field!r} — use the config.toml field name",
            )
            return

        coerced, problem = _coerce_script_input(field, getattr(current, field), raw)
        if problem:
            self._record(step, Outcome.ERROR, f"{field}: {problem}")
            return

        import dataclasses

        candidate = dataclasses.replace(current, **{field: coerced})
        # `rip_goal` IS NOT A SETTING; IT IS A NAME FOR A SET OF THEM.
        #
        # In Settings, choosing a goal calls `apply_preset`, which writes every
        # field the preset defines. Writing the field alone produced a config no
        # dialog could ever create: `rip_goal="archival"` beside fast-verified
        # values, which `detect_goal` then reports as `custom` — the label and the
        # settings disagreeing, in the one surface this project writes its tests
        # in. A script could therefore "select the archival goal" and rip with
        # exactly the settings it was trying not to use.
        #
        # Delegated to the real `apply_preset`, never restated here, so the script
        # surface and the dialog cannot answer "what does this goal mean?"
        # differently (`CLAUDE.md`: two surfaces, one question, one key).
        if field == "rip_goal":
            from platterpus.goal_presets import GOAL_CUSTOM, apply_preset

            if coerced != GOAL_CUSTOM:
                candidate = apply_preset(current, str(coerced))
        rejection = _validation_error_for(candidate, field)
        if rejection:
            # Refused, and the validator's own sentence is what the transcript
            # carries — a script must not be able to write a value the dialog
            # would have rejected.
            self._record(step, Outcome.FAIL, f"{field} rejected: {rejection}")
            return
        # `read_offset` BELONGS TO A DRIVE (2026-11-12). The config field alone
        # reaches no rip, so on the real window the value goes to the offset
        # writer, which saves it for the SELECTED drive as a hand entry and
        # switches offsets on, exactly as Save offset in the drive wizard does.
        setter = getattr(self._window, "_set_read_offset_override", None)
        if field == "read_offset" and callable(setter) and isinstance(coerced, int):
            if setter(coerced):
                self._record(step, Outcome.PASS, f"{field} = {coerced!r}, this drive's")
            else:
                self._record(step, Outcome.FAIL, f"{field} {coerced:+d} was refused")
            return

        # `setattr` rather than a direct assignment, and NOT a `# type: ignore`.
        # The runner's window is typed `QWidget` on purpose — it is the widest thing
        # this module needs and it keeps `uiscript` from importing `MainWindow` (an
        # import cycle, since the window constructs the runner). Every other window
        # access here already goes through `getattr` with a None fallback for the
        # same reason; the assignment was the one place that reached for a concrete
        # attribute and it is what mypy flagged. Silencing the checker would have
        # hidden a real inconsistency rather than resolved it.
        setattr(self._window, "_config", candidate)  # noqa: B010 — see above
        controls = getattr(self._window, "_rip_controls", None)
        if controls is not None:
            # The same push the Settings dialog does on Accept, so the next rip
            # reflects the edit instead of the config the controls were built with.
            controls.set_config(candidate)
        saver = getattr(self._window, "_save_config", None)
        saved = ""
        if saver is not None:
            try:
                saver(candidate)
            except OSError as exc:
                saved = f" (in effect for this session; not saved to disk: {exc})"
        # And every open window that SHOWS a setting re-renders from the new
        # config — About's Setup lines, Run tests' and the console's own script
        # options. Without this they kept showing the value the script had just
        # replaced until reopened (found 2026-09-24). The window's one refresh,
        # called rather than restated, so a new view is added in one place.
        refresh = getattr(self._window, "_refresh_setting_views", None)
        if callable(refresh):
            refresh()
        self._record(step, Outcome.PASS, f"{field} = {coerced!r}{saved}")

    def _do_expect_ripper_under_test(self, step: Step) -> None:
        """``expect-ripper-under-test`` — the installed build is the round's subject.

        **Reads the constant, never a literal in the script.** The acceptance
        script used to assert an exact build tag, and the cyanrip fork published
        three betas in two days on the channel our own installer resolves — so
        three times an operator who followed our instructions installed the build
        we sent them to and was told by our own section A that it was the wrong
        one. Their lap 4 §C named the shape: *a hardcoded build tag in a committed
        script is a second copy of a fact that lives in `release-manifest.json`,
        and only one copy has a checker.*

        `PIN_UNDER_REVIEW` is derived by ``tests/test_handshake_pin_under_review.py``
        from the newest inbound handshake lap, or from a newer filed release
        manifest when no lap names its build (``_choose_source``). So this reads
        one key, not a copy of one, and a pin move fails in CI, not on a rig.

        Matches against the previous ``cyanrip`` step's output, exactly as
        ``expect-cyanrip`` does — the banner is the only statement of identity
        derivable from the binary itself.
        """
        from platterpus.deps import fork_source

        # **THE AGREED TEST PIN COUNTS, AND OMITTING IT WOULD HAVE KILLED THE
        # ROUND-16 SESSION AT ITS FIRST ASSERTION.** Protocol §6a's sequence is
        # *agree a test pin → both install it → run the session*, and round 16 did
        # exactly that: the reviewed pin is `a9aedf0`, the agreed test pin is
        # `ddc1e8c`, and the rig installs the latter. Matching only
        # `PIN_UNDER_REVIEW` would have told an operator who followed both projects'
        # written instructions that they had the wrong build — section A, hours
        # from anyone noticing, with a disc in the drive.
        #
        # That is the defect this verb's own docstring is about, arriving for a new
        # reason: it was written when a *production* pin moved under us, and a test
        # pin is a second legitimate answer to "which build should be installed"
        # that the check did not know about.
        #
        # **Both are accepted and the message says WHICH**, because the artifact's
        # provenance depends on it: a test-pin log carries `NOT a released build`
        # and a different `Handshake:` line, and a reader must be able to tell the
        # two apart without re-deriving it.
        # **WHICH BUILDS COUNT IS ASKED, NOT DERIVED HERE.** This block used to
        # compute the answer from the raw test-pin constants, and on 2026-09-24 it
        # refused the build round 26 reviews because it accepted only round 21's
        # test pin, five rounds stale. `accepted_rig_builds` reads the same
        # predicate as the install instruction below, so the build we tell the
        # operator to install is always one this step accepts. The history of
        # why "either pin" is conditional lives on that function.
        reviewed = f"{fork_source.FORK_BRANCH}-g{fork_source.PIN_UNDER_REVIEW}"
        accepted = fork_source.accepted_rig_builds()
        expected = fork_source.expected_rig_build_text()
        if not self._last_cyanrip_argv:
            self._record(
                step,
                Outcome.ERROR,
                "no cyanrip command has run yet — put `cyanrip --version` above "
                "this step so there is a banner to read",
            )
            return
        for tag, role in accepted.items():
            if tag in self._last_cyanrip_output:
                self._record(
                    step,
                    Outcome.PASS,
                    f"installed build is {tag} — {role}"
                    + (
                        f" ({fork_source.pin_under_review_reason()})"
                        if tag == reviewed
                        else ""
                    ),
                )
                return
        # **NAME THE COMMAND, AND DO NOT CLAIM A ROUND IS OPEN WHEN NONE IS.**
        # This said "the build the open handshake round is reviewing" and pointed at
        # "Settings -> the ripper beta channel, then take the offer". Both went wrong
        # on 2026-08-27, minutes apart, in the one message an operator reads at 2am:
        #
        #   * round 14 had CLOSED, so no round was reviewing anything — the sentence
        #     was false, and it is the kind of false that misdirects, because it
        #     implies the operator is behind rather than ahead;
        #   * the remedy named a GUI path when a one-line command exists. `CLAUDE.md`
        #     is explicit that a procedure handed back in prose is work handed back;
        #     an operator who can paste one command should be given one command.
        #
        # The run itself was fine — it aborted in two seconds rather than spending a
        # night on the wrong binary, which is the abort machinery working. What cost
        # the attempt was advice that did not match the assertion.
        #
        # And the invocation comes from `build_info.self_invocation()` rather than
        # the literal `platterpus`: there is no such command on PATH for an AppImage
        # install, which is this project's PRIMARY channel. The first draft of this
        # message hardcoded both spellings joined by an "or", and
        # `tests/test_self_invocation_sweep.py` refused it — correctly, and for a
        # second reason it does not state: handing an operator a choice of two
        # commands, one of which will fail, is the "work handed back" shape again.
        # **WHICH BUILD TO NAME, AND IT IS NOT ALWAYS THE REVIEWED ONE.** This
        # message hardcoded `PIN_UNDER_REVIEW`, and on 2026-09-08 a real rig run
        # aborted here and was told to install `a9aedf0` — while both projects'
        # records say the round-16 session installs the TEST PIN `ddc1e8c`. Same
        # defect as `ripper_choices`' menu and `target_for_commit`'s version, both
        # fixed hours earlier the same day; this is the third surface, and the one
        # an operator actually reads *at the moment of failure*.
        #
        # `docs/testing.md` §5.o, in the form that stings: a sweep was claimed in a
        # commit message for the two surfaces that were found, and this one was
        # not looked for. Derived now, so a closing round fixes it automatically.
        wanted = fork_source.pin_the_rig_should_install()
        # **AND THE IN-APP ROUTE CANNOT SERVE A TEST PIN.** The ripper check reads
        # the fork's RELEASE MANIFEST, so it can only offer builds the fork has
        # published, and a test pin is by definition not a release. Leading with
        # the fork's published list (Settings -> Change cyanrip build...) sends an operator to a dialog
        # whose most honest answer is "your build is current" — which ends the
        # night here, again. The acceptance script's own header spends four
        # paragraphs on exactly this; the failure message contradicted it.
        if fork_source.rig_installs_the_test_pin():
            how = (
                f"FIX IT WITH ONE COMMAND — the in-app check CANNOT offer this "
                f"build, because {wanted} is a trial build and not a release:\n"
                f"    {build_info.self_invocation()} --install-ripper {wanted}\n"
                f"then start the acceptance test again.\n"
            )
        else:
            how = (
                f"FIX IT WITHOUT LEAVING THE APP:\n"
                f"    Settings -> Change cyanrip build... -> Install\n"
                f"    (the build it needs is already selected)\n"
                f"then start the acceptance test again.\n"
                f"(Or, if you prefer a terminal: "
                f"{build_info.self_invocation()} --install-ripper {wanted})\n"
            )
        self._record(
            step,
            Outcome.FAIL,
            f"the installed cyanrip is NOT {expected} — {_pin_role_phrase()}. "
            f"Every later section would be evidence about a different binary.\n"
            + how
            + f"{_bounded_output(self._last_cyanrip_output)}",
        )

    def _do_probe_ripper_wrapper(self, step: Step) -> None:
        """``probe-ripper-wrapper`` — which link in the chain fails to exit.

        **The fork's round-15 §2 ask, absorbed.** Two consecutive rig mornings
        produced zero rip artifacts because a probe of
        ``~/.local/bin/cyanrip --version`` printed its banner and then never
        returned. Their lap established three independent ways the hang is not in
        cyanrip and asked the maintainer to run three shell commands. `CLAUDE.md`
        forbids handing that back: *every "now run this, then run that" in a
        written procedure is a thing the software was supposed to do.*

        **It never records FAIL, and that is deliberate rather than lenient.** A
        wrapper that hangs from an interactive shell does not affect the app,
        which pipes its I/O — so the only thing a FAIL would achieve is aborting
        a multi-hour pass over a condition that changes no rip. What matters is
        that the verdict reaches the transcript, because the transcript is the
        one file the operator uploads.

        **Runs on a helper thread, watched by the tick** (:class:`_WrapperProbeJob`).
        The probe spawns processes and bounds them, and the tick runs on the GUI
        thread. Until 2026-09-25 this docstring said the opposite and the probe ran
        inline, freezing the window for as long as the probes took.
        """
        job = _WrapperProbeJob(
            step=step, started=time.monotonic(), done=threading.Event()
        )

        def _work() -> None:
            # The boundary rule of `_do_cyanrip`: nothing Qt, no widget, no report.
            from platterpus.deps import ripper_wrapper_probe

            try:
                job.report = ripper_wrapper_probe.probe()
            except Exception as exc:  # noqa: BLE001 — a helper thread must not die silently
                job.error = repr(exc)
            finally:
                job.done.set()  # LAST, always: the tick reads the fields after this

        self._pending_wrapper_probe = job
        threading.Thread(
            target=_work, name="uiscript-wrapper-probe", daemon=True
        ).start()

    def _service_wrapper_probe(self) -> None:
        """Poll the pending wrapper probe; record it once, when it finishes.

        It never records FAIL (see :meth:`_do_probe_ripper_wrapper`): a probe that
        could not run, or ran out of time, is INFO and "not determined".
        """
        from platterpus.deps import ripper_wrapper_probe

        job = self._pending_wrapper_probe
        assert job is not None  # noqa: S101 — narrows for mypy; the tick calls this only while the job is pending
        elapsed = time.monotonic() - job.started
        if not job.done.is_set():
            if elapsed <= WRAPPER_PROBE_VERB_TIMEOUT_S:
                return
            self._pending_wrapper_probe = None
            self._record(
                job.step,
                Outcome.INFO,
                f"the wrapper probe did not return after {elapsed:.0f}s (a child is "
                "unreapable); recorded as not determined, which is not a pass",
                elapsed=elapsed,
            )
            return
        self._pending_wrapper_probe = None
        if job.report is None:
            log.error("probe-ripper-wrapper: the probe itself failed: %s", job.error)
            self._record(
                job.step,
                Outcome.INFO,
                f"the wrapper probe could not run: {job.error} — recorded as "
                f"not determined, which is not a pass",
                elapsed=elapsed,
            )
            return
        # The whole rendered record, not just the verdict: a diagnosis we captured
        # and did not surface is the same bug from the reader's side.
        self._record(
            job.step,
            Outcome.INFO,
            f"{job.report.verdict.value}: {job.report.summary}\n"
            f"{ripper_wrapper_probe.render(job.report)}",
            elapsed=elapsed,
        )

    def _do_expect_refused(self, step: Step) -> None:
        """``expect-refused <field> <value>`` — assert the validator refuses it.

        **The inverse of :meth:`_do_set`, and the only shape in which a script can
        test that a guard fired.** `set` records FAIL on a refusal, which is the
        right report for an accidental bad value and the wrong one for a
        deliberate probe — so before this verb existed, the acceptance suite
        exercised none of the input validation `CLAUDE.md` calls institutional.

        **Both halves are asserted.** A refusal that still writes the value is
        worse than no guard at all, because the log says the input was rejected
        while the setting reaches cyanrip's argv anyway. Checking only the
        refusal cannot see that, and *"can this check be satisfied by the wrong
        thing?"* is the question this project keeps paying for.

        Delegates to the same `_coerce_script_input` + `_validation_error_for` pair
        `_do_set` uses, never a second copy — so a deliberate probe's refusal is
        logged exactly as an accidental one is: a validator a test calls differently
        from the product is a validator two things can disagree about.
        """
        field = step.args[0]
        raw = " ".join(step.args[1:])
        current = getattr(self._window, "_config", None)
        if current is None:
            self._record(step, Outcome.ERROR, "the window has no config")
            return
        if not hasattr(current, field):
            self._record(
                step,
                Outcome.ERROR,
                f"no setting called {field!r} — use the config.toml field name",
            )
            return
        before = getattr(current, field)

        coerced, problem = _coerce_script_input(field, before, raw)
        if problem:
            # A value the COERCER rejects never reaches the validator, and that is
            # still a refusal at the boundary — which is what this verb asserts.
            # Named separately so the transcript says which layer caught it.
            self._record(
                step,
                Outcome.PASS,
                f"refused at type coercion: {problem}; {field} is still {before!r}",
            )
            return

        import dataclasses

        candidate = dataclasses.replace(current, **{field: coerced})
        rejection = _validation_error_for(candidate, field)
        if rejection:
            # The value is NOT written — `candidate` is a local and nothing above
            # assigned it to the window. Asserted rather than assumed, because the
            # whole point of the verb is the pair.
            still = getattr(getattr(self._window, "_config"), field)  # noqa: B009
            if still != before:
                self._record(
                    step,
                    Outcome.FAIL,
                    f"the validator refused {raw!r} — {rejection} — but {field} "
                    f"CHANGED from {before!r} to {still!r}. A refusal that writes "
                    f"the value anyway is worse than no guard: the log says the "
                    f"input was rejected while the setting still reaches the rip.",
                )
                return
            self._record(
                step,
                Outcome.PASS,
                f"refused, and {field} is still {before!r} — {rejection}",
            )
            return
        self._record(
            step,
            Outcome.FAIL,
            f"expected {field}={raw!r} to be REFUSED and it was ACCEPTED. The "
            f"validator is the source of truth for this input and it let it "
            f"through; a widget range is a convenience, not the validation.",
        )

    def _do_keep(self, step: Step) -> None:
        """``keep <config-field>`` — leave a setting as it is, and record its value.

        A decision, stated where it is made, so a run's baseline covers every
        setting: each one is either set to a known value or kept on purpose.
        The value is recorded because a kept setting is still an input to every
        rip after it, and an input the transcript does not name cannot be
        reproduced. Only USER settings can be kept; the app's own bookkeeping is
        not the operator's to decide.
        """
        from platterpus.user_settings import user_setting_names

        field = step.args[0]
        config = getattr(self._window, "_config", None)
        if field not in user_setting_names() or config is None:
            self._record(step, Outcome.ERROR, f"no user setting called {field!r}")
            return
        value = getattr(config, field)
        # Remembered for `expect-kept` (TASKS R189): a step that checks a setting
        # was put back compares with what was HERE, never with a typed value.
        self._kept[field] = value
        self._record(step, Outcome.PASS, f"kept: {field} = {value!r}")

    def _do_expect(self, step: Step) -> None:
        """``expect <config-field> <value>`` — assert a setting equals a value."""
        self._compare_setting(step, contains=False)

    def _do_expect_contains(self, step: Step) -> None:
        """``expect-contains <config-field> <text>`` — assert a setting contains text."""
        self._compare_setting(step, contains=True)

    def _compare_setting(self, step: Step, *, contains: bool) -> None:
        field = step.args[0]
        wanted = " ".join(step.args[1:])
        config = getattr(self._window, "_config", None)
        if config is None or not hasattr(config, field):
            self._record(step, Outcome.ERROR, f"no setting called {field!r}")
            return
        actual = getattr(config, field)
        if contains:
            if wanted in str(actual):
                self._record(step, Outcome.PASS, f"{field} contains {wanted!r}")
            else:
                self._record(
                    step, Outcome.FAIL, f"{field} is {actual!r}, which lacks {wanted!r}"
                )
            return
        coerced, problem = _coerce_setting(actual, wanted)
        if problem:
            self._record(step, Outcome.ERROR, f"{field}: {problem}")
            return
        if actual == coerced:
            self._record(step, Outcome.PASS, f"{field} is {actual!r}")
        else:
            self._record(
                step, Outcome.FAIL, f"expected {field} == {coerced!r}, got {actual!r}"
            )

    def _do_select_tracks(self, step: Step) -> None:
        """``select-tracks <all|none|1,3,5-7>`` — choose which tracks the rip covers.

        The per-track half of the surface, and the one a person cannot do
        reproducibly: this is what reaches cyanrip's ``-l``. Ranges are accepted
        because a re-rip of "the tracks that failed last time" is the actual use, and
        spelling out 1-14 by hand is where a transcription error enters.

        Refuses a track number the disc does not have rather than silently ignoring
        it — a selection that quietly drops a number rips a different disc than the
        script says it does.
        """
        table = getattr(self._window, "_track_table", None)
        if table is None:
            self._record(step, Outcome.ERROR, "no track table on the window")
            return
        available = [t.number for t in table.tracks()]
        if not available:
            self._record(step, Outcome.FAIL, "no tracks are loaded to select from")
            return

        spec = step.args[0].strip().lower()
        if spec == "all":
            table.set_all_selected(True)
            self._record(step, Outcome.PASS, f"all {len(available)} tracks selected")
            return
        if spec == "none":
            table.set_all_selected(False)
            self._record(step, Outcome.PASS, "no tracks selected")
            return

        wanted, problem = _parse_track_spec(spec)
        if problem:
            self._record(step, Outcome.ERROR, problem)
            return
        missing = sorted(set(wanted) - set(available))
        if missing:
            self._record(
                step,
                Outcome.FAIL,
                f"the disc has no track(s) {missing} — it has "
                f"{min(available)}-{max(available)}",
            )
            return
        table.set_only_selected(wanted)
        self._record(
            step, Outcome.PASS, f"selected {len(wanted)} track(s): {sorted(wanted)}"
        )

    def _persist(self) -> None:
        """Write the finished run to disk beside its screenshots. Never raises.

        **Why the runner does this and not the console.** Until now the only way
        to get a transcript off the rig was the console's *Save transcript…*
        button — a human selecting text in a window and choosing a filename,
        after an unattended run whose entire purpose was to need no human. On the
        2026-08-12 rig pass the operator pasted it into a chat message instead,
        which is the same work wearing a different hat, and it is the shape
        `CLAUDE.md` names as a defect: *every hand-edit in a written procedure is
        a thing the software was supposed to do.* Now the run leaves a folder and
        the instruction is "upload this folder".

        Both forms, deliberately. ``transcript.txt`` is what a person reads and
        what goes into a handshake lap; ``report.json`` is the same run in the
        shape a parser takes, and the two must come from one render so they
        cannot disagree about what happened.

        Failure is logged and swallowed: a full disk at the end of an hour-long
        disc pass must not lose the run that is still sitting in the window. The
        console's Save button remains as the manual fallback for exactly that.
        """
        # Real section times for the next estimate (R355), whatever the folder.
        self._record_section_times()
        self._settle_run_folders()  # before the render, which says where they are
        directory = self._ensure_artifact_dir()
        if directory is None:
            return  # `_ensure_artifact_dir` already logged why
        self._transcript_open = False  # the whole one takes its place
        for name, text in (
            (TRANSCRIPT_NAME, render(self._report)),
            ("report.json", json.dumps(self._report.as_dict(), indent=2)),
        ):
            try:
                (directory / name).write_text(text, encoding="utf-8")
            except OSError as exc:
                log.error("could not write %s: %r", directory / name, exc)
        log.info("ui script run saved to %s", directory)
        if self._builds_own_bundle:
            self._write_run_bundle(directory)

    def bundle_in_progress(self) -> bool:
        """Whether this run's evidence bundle is still being written.

        Read by the unattended-quit helper. **The bundle is the deliverable of an
        overnight run** — one `.tar.gz` holding the transcript, the reports, the
        screenshots, the app log and the rig-check manifest — and it is built on a
        daemon thread, which interpreter shutdown kills mid-archive without a
        word. Quitting while it runs would leave the operator with a truncated
        file or none at all, after a six-hour disc pass.

        Never raises: a quit helper that can throw is a quit helper that can put a
        modal on screen (see `_arm_unattended_quit`).
        """
        thread = self._bundle_thread
        try:
            return thread is not None and thread.is_alive()
        except Exception:  # noqa: BLE001 — never block a quit on our own bug
            return False

    def _write_run_bundle(self, directory: Path) -> None:
        """Fold the whole run into one archive the operator can attach.

        **Why.** The instruction used to be *"upload this folder"*, and a folder
        is not a thing a chat client accepts — so the operator selected files,
        compressed them, and uploaded the result, which is three manual steps the
        software should have done. The maintainer said both halves of this out
        loud on 2026-08-19: *"why make me bundle it into one compressed file?"*
        and, of the screenshots, *"it is a lot"*. Neither is answered by taking
        fewer measurements; both are answered by there being one file.

        Screenshots go in. They are PNGs, admitted under the widened
        `EXTRA_DIR_SUFFIXES` because this directory holds pictures *this program
        took of its own window* — never an album folder, where the images are
        record-label artwork (Critical rule #8).

        Off the GUI thread: the archive includes the app log, routinely megabytes
        with its rotations, plus every screenshot the run took. Best-effort — the
        run is already saved to `directory`, so a failure here costs a
        convenience and never the evidence.

        A `cyanrip` step stopped mid-read is waited for first, on the same
        thread and bounded (`reader_release.await_readers_before_packing`, R258).
        """
        import threading

        from platterpus import __version__, build_info, evidence_bundle, paths
        from platterpus.deps import manager as dep_manager

        log_dir = paths.LOG_PATH.parent
        # EVERY BUNDLE GOES TO THE ONE FOLDER OF FILES TO SEND (the owner,
        # 2026-12-05, TASKS R270), named for the test it ran. It used to go under
        # the app's hidden data folder, where nobody looks without being told.
        send_dir = paths.SEND_DIR
        kind = self._bundle_kind()
        # WHAT A SESSION'S BUNDLE CARRIES, this one carries too (R270): the
        # settings file, every component's version and the diagnostics text.
        # Read here, on the GUI thread, so the daemon closes over plain values;
        # the diagnostics render is pure (no subprocess, no network).
        components = json.dumps(
            build_info.component_inventory(dep_manager.latest_report()), indent=2
        )
        try:
            from platterpus.ui.dialogs.diagnostics_dialog import build_diagnostics_text

            diagnostics = build_diagnostics_text()
        except Exception as exc:  # noqa: BLE001 — the bundle must survive this
            log.exception("could not render diagnostics for the run's bundle")
            diagnostics = f"(diagnostics could not be rendered: {exc!r})"
        counts = self._report.counts() if hasattr(self._report, "counts") else {}
        stamp = self._report.started_at
        from platterpus import run_bundle_records
        from platterpus.ui.dialogs.front_events import front_events_text

        config = getattr(self._window, "_config", None)
        # EVERY RECORD FROM THE ONE LIST BOTH BUNDLE PATHS BUILD FROM (TASKS
        # R363): this list and the session's drifted once (R361). Read here, on
        # the GUI thread (the windows record, R346, and the picker are its).
        run_records = run_bundle_records.gather(
            report=self._report,
            diagnostics=diagnostics,
            components=components,
            settings=run_bundle_records.console_settings(config),
            windows_to_front=front_events_text(),
            log_path=paths.LOG_PATH,
            config_path=paths.CONFIG_PATH,
            run_dir=directory,
            device=selected_device(self._window) or "",
            why_absent={"SETTINGS.json": "no window, so no settings to record"},
        )
        # EVERYTHING THE THREAD NEEDS IS READ HERE, on the GUI thread, and the
        # closure below captures only these plain values, never `self` (TASKS
        # R104, 2026-11-03). Capturing `self` made the thread an owner of this
        # QObject: when every other reference to the runner had already gone (a
        # test that made its runner as a temporary; in the product, a console
        # closed while the archive was still being written), the thread's final
        # `del self._target` dropped the LAST reference and ran `~QObject` on the
        # bundle thread. Destroying a QObject off its own thread is undefined in
        # Qt, and CI's py3.14 leg hung once with the bundle thread on exactly that
        # line and the GUI thread inside a `QLineEdit` constructor.
        steps = str(len(self._report.steps))
        # Read on the GUI thread, before the closure: the list is this runner's.
        extra_dirs, left_out = bundle_extra_dirs(directory, self._scripted_rip_dirs)
        for n, place in enumerate(moved_places(self._report, EVIDENCE), start=1):
            extra_dirs[f"scriptrunmoved{n}"] = place  # it left mid-run (TASKS R436)
        if left_out:
            log.warning(
                "bundle: %d scripted rip folder(s) past the %d carried are not in "
                "it, first %s",
                len(left_out),
                MAX_RIP_DIRS,
                left_out[0],
            )
        results = (
            ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "(not counted)"
        )
        # The album folders of the app rips this run made, found on disk as the
        # acceptance session finds them (TASKS R197); read off the window here,
        # the scan itself runs on the bundle thread.
        roots = run_album_roots(
            getattr(config, "output_dir", None), getattr(config, "library_dir", None)
        )
        since = started_posix(stamp)
        scripted = set(self._scripted_rip_dirs)
        readers = self.readers_to_release()
        # Each scripted rip folder and the prefix it went under, for RIPLOGS.txt.
        heads = [(k, f) for k, f in extra_dirs.items() if k != "scriptrun"]
        sources_head = run_bundle_records.script_run_sources_head(directory)

        def work() -> None:
            from platterpus import (
                diagnostics_record,
                log_copies,
                reader_release,
                session_marker,
            )

            # A stopped `cyanrip` step's reader may still be finishing its log:
            # pack only once it has let go, or the bound has run out (R258).
            waits = reader_release.await_readers_before_packing(readers)
            albums, records = run_albums_and_records(roots, since, scripted)
            result = evidence_bundle.build_bundle(
                dest_dir=send_dir,
                kind=kind,
                stamp=stamp,
                app_version=__version__,
                outcome="test script run",
                run_bundle=True,
                facts={
                    "steps": steps,
                    "results": results,
                    "run folder": str(directory),
                    reader_release.PACK_FACT_KEY: reader_release.pack_fact(waits),
                },
                log_dir=log_dir,
                extra_dirs=extra_dirs,
                album_dirs=albums,
                files={
                    **diagnostics_record.bundle_members(records),
                    "config.toml": paths.CONFIG_PATH,
                },
                extra_text=dict(run_records.texts),
                # SOURCES.txt's accounting, RIPLOGS.txt and UNGRADED.txt, by the
                # one function the session's bundle calls too (R363).
                late_text=lambda entries: run_bundle_records.late_records(
                    entries,
                    run_records,
                    sources_head=sources_head,
                    album_dirs=albums,
                    extra_heads=heads,
                    until=datetime.now(UTC),
                ),
            )
            log_copies.refresh()
            session_marker.ended(directory, result.path if result.ok else None)
            if result.ok and result.path is not None:
                log.info(
                    "SEND THIS ONE FILE: %s (%d file(s) in, %d excluded; no audio)",
                    result.path,
                    len(result.included),
                    len(result.skipped),
                )
            else:
                log.error(
                    "could not bundle the script run (the folder is still "
                    "complete at %s): %s",
                    directory,
                    result.error,
                )

        thread = threading.Thread(target=work, daemon=True, name="uiscript-bundle")
        self._bundle_thread = thread
        thread.start()

    def name_script_file(self, name: str) -> None:
        """The NEXT run's script file name, so its bundle says which test it was.

        Only the bundle's name reads it (``platterpusQuickcheck<stamp>.tar.gz``);
        the report's ``test_name`` stays the pre-built test's, which evidence
        reads (``name_test``).
        """
        self._script_file_name = name

    def contain_in(self, directory: Path, *, rips: Path | None = None) -> None:
        """Write this runner's transcript, report and screenshots into ``directory``,
        and build NO bundle of its own — the caller owns the one bundle.

        For the acceptance session, which keeps everything a run makes in one
        folder (maintainer, 2026-09-24: *"keep this all contained to 1 folder,
        build a bundle and screenshots from there"*). Without it the run wrote to
        the app's data directory and packed a second bundle there, and both it
        and the session logged *"SEND THIS ONE FILE"* about different files.
        ``rips`` is where the session's rips go, watched with it (TASKS R436).
        """
        self._contained_dir = directory
        self._contained_rips = rips
        self._builds_own_bundle = False

    def _ensure_artifact_dir(self) -> Path | None:
        if self._artifact_dir is not None:
            # Made once, but not there for good (TASKS R436): a folder that left
            # is made again here, so no step writes into nothing.
            self._look_at_run_folders(now=True)
            try:
                self._artifact_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                log.error("cannot make %s again: %r", self._artifact_dir, exc)
                return None
            return self._artifact_dir
        from platterpus.evidence_bundle import stamp_slug
        from platterpus.paths import TESTS_DIR

        # With the other test runs, in the folder a person can reach (TASKS R508).
        stamp = stamp_slug(self._report.started_at)
        directory = self._contained_dir or TESTS_DIR / f"{RUN_DIR_PREFIX}{stamp}"
        self._look_at_run_folders(now=True)  # before a new one takes its name
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            log.error("cannot create %s: %r", directory, exc)
            return None
        self._artifact_dir = directory
        self._report.artifact_dir = str(directory)
        if self._builds_own_bundle:  # a session's folder says so itself (R510)
            self._note_that_it_began(directory)
        self._watch_run_folder(EVIDENCE, directory)
        return directory


# --- Small helpers, kept module-level so they are testable without a runner ---


def _last_track_number(window: object) -> int | None:
    """The highest track number the window's track table holds, or ``None``."""
    table = getattr(window, "_track_table", None)
    if table is None:
        return None
    numbers = [getattr(row, "number", None) for row in table.tracks()]
    valid = [n for n in numbers if isinstance(n, int) and n > 0]
    return max(valid) if valid else None


def _ripper_workdir(window: object) -> tuple[Path | None, str]:
    """The folder the `cyanrip` verb runs the ripper in, or ``None`` and why not.

    **Why it matters.** cyanrip resolves a relative ``-D``, ``-F`` or ``-j``
    against the folder it runs in, and this verb used to give it none: on the
    2026-09-28 Full run, P3's ``-D r16deemphon`` wrote a commercial track, its log
    and its cue into whichever folder the app had been launched from — outside
    the session folder, and missing from the bundle.

    **The rips folder — the window's own output directory.** Not a second
    setting: the app's own rip spawns cyanrip with ``cwd=output_dir``
    (``adapters.cyanrip_backend``), so a script's relative ``-D`` lands exactly
    where the app's rips do, and the two cannot disagree about where that is.

    * **In an acceptance session** that is the session's ``rips`` folder (the
      session points ``output_dir`` there for the run and restores it after), so
      the verb's folders sit with the run's rips, where the album scan finds them.
    * **Anywhere else** (the script console, ``--run-script``) it is the rips
      folder in Settings, ``~/Music/rips`` unless moved: the documented default,
      because it is where this user's rips already go. **Never the folder the app
      was started from** — from a source checkout that is the public repository
      (Critical rule #8).

    **Refuses rather than guesses** when there are no settings or ``output_dir``
    is not absolute: a relative one resolves against the process's folder again.
    A refusal costs one step; a wrong guess costs a commercial track written
    somewhere nobody looks. The value was validated where it entered
    (`settings_validation`); this checks only the property the verb depends on.

    PURE: reads two attributes, touches no disk. Creating the folder is the
    helper thread's job, because a `mkdir` on an unmounted share can block.
    """
    config = getattr(window, "_config", None)
    if config is None:
        return None, (
            "refusing to run the ripper: there are no application settings to "
            "say where the rips folder is, and cyanrip writes its -D/-F/-j paths "
            "relative to the folder it runs in"
        )
    raw = getattr(config, "output_dir", None)
    if not isinstance(raw, str) or not raw or not Path(raw).is_absolute():
        return None, (
            f"refusing to run the ripper: the rips folder (output_dir) is {raw!r}, "
            "not an absolute path, so a relative -D would land in whatever folder "
            "the app was started from. Set the output directory in Settings."
        )
    return Path(raw), ""


def _free_the_jobs_drive(
    job: _CyanripJob, fallback_device: str, why: str
) -> str | None:
    """Stop the in-container reader a killed ``cyanrip`` verb left on its drive.

    Killing the verb's child kills our host process group (the wrapper and the
    ``podman exec`` client), not the ``cyanrip`` inside the container, which
    reads on: on the owner's rig (2026-11-05) a rip stopped from the console was
    still reading ``/dev/sr0`` after the app had closed. So every path that
    kills the verb's child also frees its drive, through the same exit-work stop
    (``exit_work.free_drive_after_cancel``), graceful because the verb may be a
    rip whose log needs its footer. The drive is the argv's own ``-d``, else the
    selected one. A call that opens no device frees nothing, since a free there
    could only hit a drive it never touched: a probe (``-N --version``,
    ``--help``; ``-N`` only switches the lookup off) or a log check
    (``--verify-log <file>``).

    Returns the drive freed ("" when there was none to name, which the bundle
    then reports as not determined), or None for a call that opens no device.
    """
    from platterpus import exit_work
    from platterpus.uiscript.verbs import FILE_ONLY_FLAGS, PROBE_FLAGS

    args = job.argv[1:]
    words = [arg for arg in args if arg != "-N"]
    if words and all(arg in PROBE_FLAGS for arg in words):
        return None
    if len(words) == 2 and words[0] in FILE_ONLY_FLAGS:
        return None
    device = _argv_device(args) or fallback_device
    exit_work.free_drive_after_cancel(device, writes_log=True, why=why)
    return device


def _argv_device(args: list[str]) -> str:
    """The value of the ripper's ``-d`` in ``args``, or "" when it names none."""
    for flag, value in zip(args, args[1:], strict=False):
        if flag == "-d":
            return value
    return ""


def _job_invocation(job: _CyanripJob) -> str:
    """The argv AND the folder it ran in, as the transcript records them.

    A relative ``-D r16deemphon`` says nothing about where the folder is, so
    reproducing the command by hand needs the ``cwd`` too (``CLAUDE.md`` —
    diagnostic completeness). An unrecorded folder is said, never left blank.
    """
    where = str(job.cwd) if job.cwd is not None else "(not recorded)"
    note = f"\nnote: {job.note}" if job.note else ""
    return f"argv: {' '.join(job.argv)}\ncwd: {where}{note}"


def _is_section_header(step: Step) -> bool:
    """A ``log --- X. title ---`` line: how every committed script marks a section."""
    return step.verb == "log" and step.joined().startswith("--- ")


def _visible_top_levels() -> list[QWidget]:
    """Every *visible* top-level window, the active one first.

    Order matters: the first grab becomes ``<name>.png``, and the thing a reader
    wants first is whatever currently has focus.
    """
    widgets = [w for w in QApplication.topLevelWidgets() if w.isVisible()]
    active = QApplication.activeWindow()
    if active in widgets:
        widgets.remove(active)
        widgets.insert(0, active)
    return widgets


def _all_top_levels() -> list[QWidget]:
    """Every top-level, **visible or not**, the active one first.

    Deliberately unfiltered. A dialog that was constructed and never shown is the
    single most interesting object in a "nothing happened that I can see"
    investigation, and filtering on ``isVisible()`` would discard exactly the
    evidence that answers it.
    """
    widgets = list(QApplication.topLevelWidgets())
    active = QApplication.activeWindow()
    if active in widgets:
        widgets.remove(active)
        widgets.insert(0, active)
    return widgets


def _is_on_screen(widget: QWidget) -> bool:
    """Whether a top level is actually showing: visible, with a platform window
    that the windowing system reports as exposed.

    The same three facts the manifest line prints, combined — so "on screen"
    here and in the transcript cannot mean two things.
    """
    handle = widget.windowHandle()
    return widget.isVisible() and handle is not None and handle.isExposed()


def _is_open(widget: QWidget) -> bool:
    """Whether a top level was SHOWN and is still open: visible, with a platform
    window, whatever the windowing system says about exposure. The weaker fact
    `_do_screenshot` falls back to when the display stops showing every window."""
    return widget.isVisible() and widget.windowHandle() is not None


def _photograph_order(shown: list[QWidget], main: QWidget) -> list[QWidget]:
    """On-screen windows, the runner's own window first.

    The first entry becomes the step's headline ``<name>.png``, the picture an
    operator actually opens, so it must be the main window whenever that is up.
    The runner is handed that window, so it is compared by identity: an earlier
    version matched the class name, and in the full suite a leftover window of the
    same class from another test took the headline.
    """
    first = [w for w in shown if w is main]
    return first + [w for w in shown if w is not main]


def _window_manifest_line(widget: QWidget) -> str:
    """One window's identity and on-screen status, as a transcript line.

    This is the part that settles whether a dialog reached the screen —
    ``windowHandle()`` is None until Qt creates a platform window, and
    ``isExposed()`` is false while it is mapped but not actually showing. A
    geometry that lies outside every screen is the other real explanation for
    "nothing happened", and it is invisible in a PNG.
    """
    handle = widget.windowHandle()
    geometry = widget.frameGeometry()
    screen = widget.screen()
    on_a_screen = screen is not None and screen.availableGeometry().intersects(geometry)
    return (
        f"  {type(widget).__name__} {widget.windowTitle()!r} "
        f"visible={widget.isVisible()} "
        f"platform_window={'yes' if handle is not None else 'NO (never shown)'} "
        f"exposed={handle.isExposed() if handle is not None else 'n/a'} "
        f"modal={widget.isModal()} "
        f"geom={geometry.x()},{geometry.y()} {geometry.width()}x{geometry.height()} "
        f"on_a_screen={on_a_screen}"
    )


def _release_picker() -> QDialog | None:
    """The MusicBrainz release picker, if it is on screen.

    Matched by class name for the same reason as `_is_the_harness`: importing
    the dialog here would be circular. Unlike `_active_dialog` this looks at
    *every* top level rather than the active one, because the picker can be up
    while a `QMessageBox` sits in front of it.
    """
    for widget in QApplication.topLevelWidgets():
        if type(widget).__name__ == "ReleasePickerDialog" and widget.isVisible():
            return widget if isinstance(widget, QDialog) else None
    return None


def _held_release_id(window: object) -> str:
    """The MusicBrainz release id the window holds, stripped; ``""`` when none.

    One reader for the two steps that ask whether the disc was identified
    (`pick-release`, `expect-identified`), so they cannot answer it two ways.
    """
    return str(getattr(window, "_current_release_id", "") or "").strip()


def _unknown_album_dialog() -> QDialog | None:
    """The "Rip as unknown album" confirmation, if it is on screen.

    Matched by class name, as `_release_picker` is, and for the same reason.
    """
    for widget in QApplication.topLevelWidgets():
        if type(widget).__name__ == "UnknownAlbumDialog" and widget.isVisible():
            return widget if isinstance(widget, QDialog) else None
    return None


def _pick_alternatives(
    args: Sequence[str], started: str
) -> tuple[tuple[str, ...], list[str], str]:
    """``(releases to try, the rest, problem)`` for ``pick-release``'s words.

    ``<mbid|prefix|N> [or <mbid|prefix|N>]… [seconds]`` (TASKS R388): each
    alternative is tried in order, so ``pick-release <the rig's release> or 1``
    picks the rig's own release where the disc offers it and the first row on
    anyone else's. ``started`` stands for the release ``start-disc`` read (the
    disc the run started with), or else the first release this run picked
    (:meth:`ScriptRunner._note_first_release`); with none read it is refused,
    not guessed.
    Never raises.
    """
    words = [str(word).strip() for word in args]
    wanted: list[str] = []
    while words:
        one = words.pop(0)
        if not one:
            return (), [], "pick-release needs an MBID or a row number"
        if one.lower() == "started":
            if not started:
                return (
                    (),
                    [],
                    (
                        "'started' names the release of the disc the run started with, "
                        "and neither a start-disc step nor an earlier "
                        "pick-release has read one in this run"
                    ),
                )
            one = started
        wanted.append(one)
        if len(words) >= 2 and words[0].lower() == "or":
            words.pop(0)
            continue
        break
    if not wanted:
        return (), [], "pick-release needs an MBID or a row number"
    if len(words) > 1:
        return (
            (),
            [],
            (
                "write it as: pick-release <mbid|prefix|N> [or <mbid|prefix|N>]… "
                "[seconds]"
            ),
        )
    return tuple(wanted), words, ""


def _accept_release_row(dialog: QDialog, index: int) -> str:
    """Choose row ``index`` in the release picker and accept it; why not, or ""."""
    # `getattr`, not `dialog._table`: mypy types this as a bare `QDialog`
    # (the module is imported *by* the picker, so the real class cannot be
    # imported here without a cycle) and a private attribute on it is an
    # `attr-defined` error. It is also the honest shape — the attribute is
    # reached duck-typed, so a rename should be a legible failure rather
    # than an AttributeError inside an unattended batch.
    table = getattr(dialog, "_table", None)
    # `setCurrentCell(row, 0)`, NOT `setCurrentRow`. The picker's table is a
    # `QTableWidget`, which has no `setCurrentRow` — that is `QListWidget`'s
    # API. Shipped in 0.6.12b4 and raised `AttributeError` on the rig 25
    # times in one step (2026-08-13). Checked against the real class here
    # rather than written from memory a second time.
    select = getattr(table, "setCurrentCell", None) if table is not None else None
    if select is None:
        return (
            "the release picker's table has no `setCurrentCell` — its "
            "internals changed and this verb needs updating; refusing rather "
            "than guessing"
        )
    select(index, 0)
    dialog.accept()
    return ""


def _match_release(releases: list[object], wanted: str) -> int | None:
    """Index of the release `wanted` names, or None.

    Accepts a full MBID, an unambiguous **prefix** of one (so a script can carry
    the readable first block of a UUID), or a 1-based row number. A prefix that
    matches more than one release returns None rather than the first hit —
    guessing here would tag a rip from the wrong release, which is the kind of
    error that survives into an archive.
    """
    if wanted.isdigit():
        row = int(wanted) - 1
        return row if 0 <= row < len(releases) else None
    key = wanted.casefold()
    ids = [str(getattr(r, "mbid", "")).casefold() for r in releases]
    if key in ids:
        return ids.index(key)
    hits = [i for i, mbid in enumerate(ids) if mbid.startswith(key)]
    return hits[0] if len(hits) == 1 else None


#: The two whole-dialog answers `answer-dialog` accepts, and the prefix of its
#: third, named-button form.
ANSWER_DIALOG_ACTIONS: Final[tuple[str, str]] = ("ok", "cancel")
ANSWER_DIALOG_CLICK_PREFIX: Final[str] = "click="


def answer_dialog_action_error(arg: str) -> str | None:
    """``None`` if `arg` is a usable `answer-dialog` first argument, else why not.

    **Split out so the shipped-script gate can check the real vocabulary rather
    than a restatement of it.** ``tests/test_rig_check.py`` runs every script
    under ``rig_scripts/`` through this function, because the script
    *parser* cannot catch a bad value here — arity is all it knows, so
    ``answer-dialog maybe 60 …`` parses perfectly and fails at run time, which on
    a rig script means it fails an hour into a hardware session with a disc in
    the drive. Same reasoning as the `cyanrip` argv sanitiser being shared with
    that gate instead of re-implemented beside it.
    """
    if arg.lower().startswith(ANSWER_DIALOG_CLICK_PREFIX):
        if not arg[len(ANSWER_DIALOG_CLICK_PREFIX) :].strip():
            return (
                f"{ANSWER_DIALOG_CLICK_PREFIX} needs a substring of the button's "
                f"label, e.g. {ANSWER_DIALOG_CLICK_PREFIX}new"
            )
        return None
    if arg.lower() in ANSWER_DIALOG_ACTIONS:
        return None
    return (
        f"the first argument must be "
        f"{' or '.join(repr(a) for a in ANSWER_DIALOG_ACTIONS)} or "
        f"'{ANSWER_DIALOG_CLICK_PREFIX}<substring>', not {arg!r}"
    )


def _plain_label(text: str) -> str:
    """A button's label as a *person* reads it, with Qt's mnemonic markup gone.

    Qt spells a keyboard accelerator with an ampersand — ``&Replace`` underlines
    the R — and a literal ampersand as ``&&``. A script author reads the button
    on screen, not the markup behind it, so ``click=replace`` has to match
    ``&Replace``. Restoring ``&&`` afterwards matters for a label like
    ``Save && Close``: dropping every ampersand blindly would turn it into
    ``Save  Close`` and a substring of ``&`` would then match nothing.
    """
    return text.replace("&&", "\x00").replace("&", "").replace("\x00", "&")


def _dialog_buttons(dialog: QDialog) -> list[QAbstractButton]:
    """Every clickable button in a dialog — message box or hand-built.

    **One sweep, not a special case for QMessageBox.** The first version of this
    branched on ``isinstance(dialog, QMessageBox)`` to use its own ``buttons()``,
    on the stated grounds that a ``findChildren`` sweep would additionally find
    the box's internal "Show Details…" toggle. That reason is **false, and was
    measured false rather than reasoned about**: on PySide6 6.9.1
    ``buttons()`` returns ``['Cancel', 'Replace it', 'Show Details...']`` and the
    sweep returns the same three. The branch distinguished nothing, and the
    revert-proof said so — reverting it left every test passing, which is the
    result worth reporting rather than explaining away.

    So the special case is gone. ``findChildren`` is also the *more* correct of
    the two for the general case, because it recurses: a hand-built dialog can
    nest its buttons inside a layout widget, and ``buttons()`` does not exist
    there at all.
    """
    return [w for w in dialog.findChildren(QAbstractButton)]


def _match_button_label(labels: Sequence[str], needle: str) -> tuple[int | None, str]:
    """Index of the ONE button whose label contains `needle`, or why not.

    Pure — labels in, index out — so the matching rule is testable without a
    live modal on screen, which is the only way to get coverage of the refusal
    branches. ``(None, reason)`` on every refusal, and the reason **names every
    label the dialog actually had**: a bare "no match" leaves the script author
    guessing at the very text they needed to see.

    An ambiguous substring is a **refusal, not a pick**, the same call
    ``uiscript/find_script.py`` makes for two files matching one name. Guessing
    would silently answer a question with the wrong answer, and this verb exists
    precisely because answering the wrong way was indistinguishable from
    answering the right way (see :meth:`Runner._do_answer_dialog`).
    """
    folded = needle.casefold()
    hits = [i for i, label in enumerate(labels) if folded in label.casefold()]
    if not hits:
        if not labels:
            return None, (
                f"nothing matches {needle!r}: the dialog has no buttons at all, "
                f"so only 'ok' or 'cancel' can answer it"
            )
        return None, (
            f"no button matches {needle!r}; this dialog's buttons are "
            f"{', '.join(repr(label) for label in labels)}"
        )
    if len(hits) > 1:
        return None, (
            f"{needle!r} matches {len(hits)} buttons — "
            f"{', '.join(repr(labels[i]) for i in hits)} — and this verb refuses "
            f"to guess which one was meant; lengthen the substring"
        )
    return hits[0], ""


def _click_named_button(dialog: QDialog, needle: str) -> tuple[str | None, str]:
    """Click the one button whose label contains `needle`; return its label.

    Returns ``(None, reason)`` and clicks **nothing** on any refusal, including
    the one a caller would never think of: a button that matched but is
    *disabled*. ``QAbstractButton.click()`` on a disabled button is a no-op that
    raises nothing and returns nothing, so without this check the step would
    record a confident PASS for a dialog still sitting on screen — and the next
    step's failure would be blamed on the next step.
    """
    buttons = _dialog_buttons(dialog)
    labels = [_plain_label(button.text()) for button in buttons]
    index, why = _match_button_label(labels, needle)
    if index is None:
        return None, why
    button = buttons[index]
    if not button.isEnabled():
        return None, (
            f"the button matching {needle!r} is {labels[index]!r}, and it is "
            f"DISABLED — clicking it would have done nothing at all, silently"
        )
    button.click()
    return labels[index], ""


def _is_the_harness(widget: QWidget) -> bool:
    """True for the script console itself — the thing *running* the script.

    Compared by class name rather than by importing `ScriptConsoleDialog`,
    because this module is imported *by* the console: a real import would be
    circular. The name is pinned by a test that instantiates the real class, so
    a rename cannot quietly turn this back into `False` for everything.
    """
    return type(widget).__name__ == "ScriptConsoleDialog"


def _active_dialog() -> QDialog | None:
    """The dialog on top, if any — **excluding the script console itself.**

    Prefers the modal one, because that is the thing blocking the app and
    therefore the thing a script means when it says "cancel".

    **Why the console is excluded** (2026-08-13, found on the rig). The console
    is a `QDialog`, and it is by definition open whenever a script is running, so
    without this it always answered "yes, a dialog is open". Three consequences,
    the first of which shipped:

    * ``expect-dialog none`` could **never pass** — including in
      :data:`~platterpus.ui.dialogs.script_console.STARTER_SCRIPT`, the sample a
      first-time reader is told to press Run on to prove the feature works. It
      has always reported ``FAIL … a dialog is open: 'Run test script'`` (the
      console's title until TASKS R262; it is "Edit script" now).
    * ``cancel`` with no application dialog open would have found the console and
      **rejected it**, closing the window hosting the runner's own timer, mid-run.
    * ``expect-dialog`` for a real dialog could match the console's title first.

    The console is the harness, not the application under test. A script that
    says "no dialog is open" plainly means *no dialog of the app's* — nobody
    writes an assertion about the window they are typing into.

    **The newest, by the order they were shown** (TASKS R432, `ui/dialogs/
    open_windows.py`). Until 2026-12-25 this took Qt's word for the modal one and
    then the first dialog Qt listed. A scripted run shows its windows without
    taking focus, Qt does not count those as modal, and Qt's list is in no order,
    so `cancel` closed the release picker instead of the window just opened.

    **Only a VISIBLE dialog counts** (2026-09-26). Qt's active window can still
    name a dialog after it is hidden: in the parallel suite a closed Setup &
    Updates made `rip` refuse *"a dialog is waiting for an answer"* with nothing on
    screen. A dialog nobody can see cannot be answered, waited on or cancelled.
    """
    modal = newest_modal()
    if isinstance(modal, QDialog) and modal.isVisible() and not _is_the_harness(modal):
        return modal
    active = QApplication.activeWindow()
    if (
        isinstance(active, QDialog)
        and active.isVisible()
        and not _is_the_harness(active)
    ):
        return active
    return newest(_visible_dialogs())


def _visible_dialogs() -> list[QDialog]:
    """Every dialog of the app's on screen, the harness left out."""
    return [
        widget
        for widget in _visible_top_levels()
        if isinstance(widget, QDialog) and not _is_the_harness(widget)
    ]


def _panel_fields(window: QWidget) -> dict[str, str]:
    """Whatever the disc panel is currently showing, best-effort.

    Reads through ``getattr`` rather than importing the panel, so a snapshot of a
    window shape this module does not know about degrades to fewer lines instead
    of raising.
    """
    fields: dict[str, str] = {}
    panel = getattr(window, "_disc_info_panel", None)
    if panel is None:
        return fields
    for attr, label in (
        ("_drive_value", "drive"),
        ("_mb_match_value", "musicbrainz"),
        ("_accuraterip_value", "accuraterip"),
        ("_offset_value", "read offset"),
        ("_cache_value", "cache defeat"),
        ("_speed_value", "slower when asked"),
    ):
        widget = getattr(panel, attr, None)
        text = getattr(widget, "text", None)
        if callable(text):
            fields[label] = text()
    return fields


def _pin_role_phrase() -> str:
    """What `PIN_UNDER_REVIEW` *is* right now, in words that are true either way.

    **A thin delegate, deliberately.** The first version of this function
    computed the answer itself — and `fork_source.UNDER_REVIEW_TARGET` carried a
    third copy of the same sentence, hard-coded, which had already gone stale.
    Three surfaces answering *"is a round open?"* with three implementations is
    the shape `CLAUDE.md` names; two of them were wrong within the same hour on
    2026-08-27. So the predicate lives in `fork_source` beside the pins it reads,
    and this exists only so the call site stays readable.

    Imported locally because `fork_source` reaches the network stack for release
    metadata and this module is imported by the script parser, which must not.
    """
    from platterpus.deps import fork_source

    return fork_source.pin_under_review_role()


def _bounded_output(text: str) -> str:
    """Head AND tail, with the elision counted.

    A tool's fatal message is the *last* thing it prints, so a head-only cap
    drops precisely the line that explains the failure — and a silent truncation
    reads as completeness (`CLAUDE.md`). Progress redraws are folded first,
    counted and marked (``inbound_text.fold_progress``): 898 KB of them cut a
    one-track rip's result out of the 2026-11-03 Full run's transcript.
    """
    text = inbound_text.fold_progress(text).text
    if len(text) <= MAX_TOOL_OUTPUT_CHARS:
        return text
    half = MAX_TOOL_OUTPUT_CHARS // 2
    dropped = len(text) - 2 * half
    return f"{text[:half]}\n… [{dropped} characters omitted] …\n{text[-half:]}"


def _screened(output: str) -> str:
    """Ripper output as the transcript stores it: redraws folded, then screened.

    Folded BEFORE screening, which would show a raw ``\r`` as an escape rather
    than as the redraw it is (``inbound_text.fold_progress``).
    """
    return inbound_text.screen_text(inbound_text.fold_progress(output).text).text


def _safe_name(raw: str) -> str:
    """A filename-safe screenshot name. Never empty."""
    cleaned = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in raw)
    return cleaned.strip("-.") or "screenshot"


def _slug(widget: QWidget) -> str:
    return _safe_name(widget.windowTitle() or type(widget).__name__)[:40]
