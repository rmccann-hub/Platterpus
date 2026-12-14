"""``record-accurate-stream``: what ``.38`` found when it READ the disc to see (R342).

**Why** (TASKS R342, the fork's HW-30, our P3). A drive's capabilities page
DECLARES whether it delivers an accurate stream (``Accurate stream:`` in every
cyanrip log); from ``.38`` cyanrip can MEASURE it under the long-only
``--measure-accurate-stream``: one 25-sector span of the longest audio track read
five times from different starts, each after reading past the span so the
drive's cache cannot answer, and compared byte for byte
(``accurate_stream_measured.py`` has the wording, read from the fork's source).
Our cell in the shared commands table promises one drive step in the Full
acceptance run that sends it, to a build that lists it (``docs/seam-commands.md``).

**The route** is the one the rip argv chokepoint allows: the step is a ``cyanrip
… -I (measure-accurate-stream) …`` line, whose placeholder expands only for a
build in ``fork_source.BUILD_TAGS_ACCEPTING_MEASURE_ACCURATE_STREAM``
(``uiscript/gated_flags.py``), and whose argv then passes the same sanitiser and
chokepoint every scripted argv passes. The app's own rips never send it
(``drive_flags_args.assert_no_measure_accurate_stream``).

**This verb reads what that step printed**, so it never touches the drive: the
previous ``cyanrip`` step's argv (was the flag sent?) and its captured output
(the ``Accurate stream measured:`` line). INFO for every answer cyanrip gives,
the wording kept when we do not know it; FAIL only when the flag WAS sent and no
such line came back, since ``.38``'s contract says the line is printed whenever
the flag is given (`CLAUDE.md`: can this check be satisfied by finding nothing?).
A build that does not list the flag is said, as INFO: nothing was measured,
which is not "the drive failed the measurement". Pure reads on the GUI thread.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from platterpus import accurate_stream_measured as asm
from platterpus.adapters.drive_flags_args import MEASURE_ACCURATE_STREAM_FLAG
from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)


def measured_line(output: str) -> tuple[bool, asm.AccurateStreamMeasured]:
    """``(found, reading)`` for the first ``Accurate stream measured:`` line.

    ``output`` is a ``cyanrip`` step's captured output. A line is matched by the
    parser's own pattern, so this and the rip log's reader cannot disagree about
    what the line is. Never raises.
    """
    try:
        for raw in str(output or "").splitlines():
            match = asm.LINE.match(raw.rstrip())
            if match is not None:
                return True, asm.read_measured(match.group("value"))
    except Exception:  # noqa: BLE001 — a reader of external output never raises
        log.exception("could not read the Accurate stream measured: line")
    return False, asm.AccurateStreamMeasured()


def grade(argv: list[str], output: str) -> tuple[Outcome, str]:
    """``record-accurate-stream``'s outcome and detail. Pure; never raises.

    ``argv`` is the previous ``cyanrip`` step's argv as spawned (empty when none
    ran) and ``output`` what it printed.
    """
    if not argv:
        return Outcome.ERROR, (
            "no `cyanrip` step ran before this one, so there is nothing to read; put "
            "a `cyanrip -N -d (device) -I (measure-accurate-stream) ...` line first"
        )
    sent = MEASURE_ACCURATE_STREAM_FLAG in argv
    found, reading = measured_line(output)
    if not sent:
        if found:  # cannot happen without the flag; said rather than graded
            return Outcome.INFO, (
                f"the step before sent no {MEASURE_ACCURATE_STREAM_FLAG}, yet printed "
                f"the line: {reading.state}. {asm.report_block(reading)['sentence']}"
            )
        return Outcome.INFO, (
            f"not measured: the step before sent no {MEASURE_ACCURATE_STREAM_FLAG} "
            "(the installed ripper does not list it, so its placeholder expanded to "
            "nothing; the step's note says so). Nothing was read, which is not a "
            "finding about the drive"
        )
    if not found:
        return Outcome.FAIL, (
            f"the step before was sent {MEASURE_ACCURATE_STREAM_FLAG} and printed no "
            "`Accurate stream measured:` line, which the build's provider contract "
            "prints whenever the flag is given; its output is in that step's row"
        )
    sentence = asm.report_block(reading)["sentence"]
    return Outcome.INFO, f"{reading.state}: {sentence}"


class AccurateStreamVerbsMixin:
    """``record-accurate-stream <label>``."""

    if TYPE_CHECKING:
        _last_cyanrip_argv: list[str]
        _last_cyanrip_output: str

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

    def _do_record_accurate_stream(self, step: Step) -> None:
        label = step.args[0]
        outcome, detail = grade(
            list(getattr(self, "_last_cyanrip_argv", []) or []),
            str(getattr(self, "_last_cyanrip_output", "") or ""),
        )
        log.info("ui script L%s: accurate stream %s: %s", step.line_no, label, detail)
        self._record(step, outcome, f"{label}: {detail}")
