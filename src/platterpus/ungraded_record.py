"""What went wrong during a test run that no step graded: ``UNGRADED.txt`` (TASKS R363).

**Why** (the owner, 2026-12-16: *"errors that may be there but you dont expext
to see, lets make sure these are recorded"*). Every step of a run grades its
own check, and a reader of its bundle reads those grades. What no step grades
was found only by searching by hand: in the Full acceptance run of 2026-12-14,
two SATA link resets (``ata2: hard resetting link`` at 08:07:36Z and 08:26:03Z)
sat in the session's ``kernel*.txt`` captures and nowhere else, because they
fell during ``cyanrip`` script steps, which no rip report covers
(``kernel_link`` reads only an APP rip's own window); the notice window taking
the keyboard twelve times was only INFO lines in the app log (R346, R353); and
the app log's warnings and errors are graded by nothing at all.

**What it says**, over the run's own window (its start to the moment the
bundle is packed): how the run ended; the kernel's link errors about the drive,
each placed against the script step running at that moment and its section;
the app log's warnings and errors, grouped by logger and message shape with a
count and the first and last time, each group placed the same way at its first
line (R365, and its section since the run of 2026-12-18); the windows that came forward; and the rips
that left no log (``rip_log_tally.rips_without_log``). A part that could not
be read says *not determined* and why, never *none* (`CLAUDE.md`: an absence
in a log is a fact about the logger before it is a fact about the subject).

**Bounded, and says so**: each list keeps its head and its tail with a counted
elision mark between (`CLAUDE.md`, diagnostic completeness: a silent
truncation reads as completeness). The script's own step lines in the app log
(``ui script L…``) are left out and counted: they ARE the grades.

Pure: :func:`render` builds the text from plain values the caller gathered
(``run_bundle_records.gather_ungraded`` reads the files). It and the parsers
here never raise.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from platterpus.kernel_link import LINK_ERROR
from platterpus.kernel_log import KernelLine
from platterpus.uiscript.step_label import without_label

log = logging.getLogger(__name__)

#: The record's name in the archive's root (ASCII, filed as ``ungraded.txt``).
RECORD_NAME: Final[str] = "UNGRADED.txt"

#: One app-log line (``logging_setup._OffsetFormatter``):
#: ``2026-12-14 20:25:44,100-0500 WARNING platterpus.x: message``. The offset
#: arrived with R168 (2026-11-25); a line without one cannot be placed in UTC.
_APP_LINE: Final[re.Pattern[str]] = re.compile(
    r"^(?P<stamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d{3}(?P<tz>[+-]\d{4})?"
    r" (?P<level>DEBUG|INFO|WARNING|ERROR|CRITICAL) (?P<logger>\S+): (?P<message>.*)$"
)

#: Levels graded here: what the app itself called a problem.
_PROBLEM_LEVELS: Final[frozenset[str]] = frozenset({"WARNING", "ERROR", "CRITICAL"})

#: What ``front_events.record_front_event`` logs for every window that came forward
#: while it must not (TASKS R346): ``<what> <class> <title repr>``.
FRONT_MARK: Final[str] = "window to the front while it must not be (R346): "
_FRONT: Final[re.Pattern[str]] = re.compile(
    r"^(?P<what>\S+) (?P<cls>\S+) (?P<title>.*)$"
)

#: The script runner's own line for each step that did not pass
#: (``uiscript.applog_verbs.RUNNER_ECHO``): a grade, so not ungraded.
RUNNER_ECHO: Final[str] = "ui script L"

#: A section's heading in the run: a ``log --- Y1. Drive speed C ---`` step.
#: Its closing dashes are taken off in code (:func:`_section_title`), so no
#: lazy repeat backtracks over a run of blanks before them.
_SECTION: Final[re.Pattern[str]] = re.compile(r"^log\s+---(?P<rest>.*)$")

#: A link error this close to the last one belongs to the same incident.
_INCIDENT_GAP_S: Final[float] = 10.0

#: A line in the kernel's words that says the drive's link was reset.
_RESET: Final[re.Pattern[str]] = re.compile(r"resetting link", re.IGNORECASE)

#: The kernel's words for the link coming back, with the speed it came back at
#: (``ata2: SATA link up 1.5 Gbps``): a step-down shows here (TASKS R254).
_RECOVERED: Final[re.Pattern[str]] = re.compile(r"link up", re.IGNORECASE)

#: Head and tail kept of each list, with the count between.
LIST_HEAD: Final[int] = 20
LIST_TAIL: Final[int] = 8

#: Longest message or step quoted on one line.
_QUOTE_CHARS: Final[int] = 240
_STEP_CHARS: Final[int] = 110


@dataclass(frozen=True)
class AppLine:
    """One app-log line: when (UTC, or None without an offset), level, logger, words."""

    at: datetime | None
    level: str
    logger: str
    message: str


def parse_app_line(line: str) -> AppLine | None:
    """An app-log line, or None for anything else (a traceback's body). Never raises."""
    try:
        match = _APP_LINE.match(line.rstrip("\r\n"))
        if match is None:
            return None
        at: datetime | None = None
        if match.group("tz"):
            at = datetime.strptime(
                match.group("stamp") + match.group("tz"), "%Y-%m-%d %H:%M:%S%z"
            ).astimezone(UTC)
        return AppLine(
            at, match.group("level"), match.group("logger"), match.group("message")
        )
    except (ValueError, OverflowError):
        return None


def worth_keeping(line: str) -> bool:
    """A cheap test the reader applies before keeping a raw line in memory."""
    return (
        " WARNING " in line
        or " ERROR " in line
        or " CRITICAL " in line
        or FRONT_MARK in line
    )


def parse_kernel_capture(text: str) -> tuple[list[KernelLine], str]:
    """A ``record-kernel-log`` capture's lines, and its stated problem. Never raises.

    The file is ``# argv`` / ``# exit: N`` / ``# problem: X`` and then one
    ``<UTC ISO> <message>`` line each (``drive_state_verbs._do_record_kernel_log``);
    a line that starts with white space continues the message above it.
    """
    lines: list[KernelLine] = []
    problem = ""
    try:
        for raw in text.splitlines():
            if raw.startswith("# problem:"):
                said = raw.removeprefix("# problem:").strip()
                problem = "" if said == "none" else said
                continue
            if raw.startswith("#") or not raw.strip():
                continue
            if raw[:1].isspace():
                if lines:
                    last = lines[-1]
                    lines[-1] = KernelLine(last.at, f"{last.message} {raw.strip()}")
                continue
            at, _sep, message = raw.partition(" ")
            lines.append(KernelLine(at, message.strip()))
    except Exception:  # noqa: BLE001 — a parser of our own capture never raises
        log.exception("could not read a kernel capture")
    return lines, problem


def _utc(text: object) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.astimezone(UTC) if moment.tzinfo is not None else None


def _z(moment: datetime | None) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ") if moment is not None else "?"


def _quote(text: str, limit: int = _QUOTE_CHARS) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _bounded(rows: list[list[str]], what: str) -> list[str]:
    """Rows (each a block of lines) cut to head and tail, the elision counted."""
    if len(rows) <= LIST_HEAD + LIST_TAIL:
        return [line for row in rows for line in row]
    hidden = len(rows) - LIST_HEAD - LIST_TAIL
    return (
        [line for row in rows[:LIST_HEAD] for line in row]
        + [f"   [{hidden} more {what} not shown here]"]
        + [line for row in rows[-LIST_TAIL:] for line in row]
    )


#: What a message's shape replaces: quoted text, paths, hex, then numbers.
_SHAPES: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    (re.compile(r"'[^']*'|\"[^\"]*\""), "'…'"),
    (re.compile(r"(?<![\w.])(?:~|/)[^\s,;'\"()]+"), "<path>"),
    (re.compile(r"0x[0-9a-fA-F]+"), "N"),
    (re.compile(r"\d+(?:[.,:]\d+)*"), "N"),
)


def message_shape(message: str) -> str:
    """A message with its particulars taken out, so like lines group together."""
    shape = message
    for pattern, stand_in in _SHAPES:
        shape = pattern.sub(stand_in, shape)
    return _quote(shape, 160)


def _section_title(source: str) -> str | None:
    """The title of a ``log --- … ---`` heading step, or None for any other step."""
    heading = _SECTION.match(without_label(source))
    if heading is None:
        return None
    title = heading.group("rest").strip()
    if not title.endswith("---"):
        return None
    return title.removesuffix("---").strip() or None


def _step_at(
    steps: Sequence[object], moment: datetime
) -> tuple[object | None, str, datetime | None]:
    """The step running at ``moment``: the first to end at or after it.

    Returns the step, the section it ran in (the last ``log --- … ---`` heading
    before it) and when it ended. ``(None, section, last end)`` when every
    recorded step had ended before ``moment``.
    """
    section = ""
    last: datetime | None = None
    for step in steps:
        source = getattr(step, "source", "")
        source = source if isinstance(source, str) else ""
        heading = _section_title(source)
        if heading is not None:
            section = heading
        ended = _utc(getattr(step, "ended_at", ""))
        if ended is None:
            continue
        last = ended
        if ended >= moment:
            return step, section, ended
    return None, section, last


def _describe_step(step: object) -> str:
    line = getattr(step, "line_no", None)
    source = getattr(step, "source", "")
    where = f"L{line}" if isinstance(line, int) else "(no line)"
    return f"{where} `{_quote(source if isinstance(source, str) else '', _STEP_CHARS)}`"


def _kernel_part(
    kernel: Sequence[KernelLine] | None,
    note: str,
    steps: Sequence[object],
    start: datetime | None,
    until: datetime | None,
) -> list[str]:
    out = ["2. THE KERNEL: LINK ERRORS ABOUT THE DRIVE, AGAINST THE STEP RUNNING THEN"]
    out.append(f"   read: {note}")
    if kernel is None:
        out.append("   not determined: the kernel's lines could not be read (above).")
        return out
    seen: set[tuple[str, str]] = set()
    timed: list[tuple[datetime, KernelLine]] = []
    for line in kernel:
        if (line.at, line.message) in seen:
            continue  # each capture repeats the run's earlier lines
        seen.add((line.at, line.message))
        at = _utc(line.at)
        if at is None or (start is not None and at < start):
            continue
        if until is not None and at > until:
            continue
        timed.append((at, line))
    timed.sort(key=lambda pair: pair[0])
    errors = [(at, line) for at, line in timed if LINK_ERROR.search(line.message)]
    if not errors:
        out.append(
            f"   none: {len(timed)} kernel line(s) about the drive in the run's "
            "window, and none is a link error."
        )
        return out
    incidents: list[list[tuple[datetime, KernelLine]]] = []
    for at, line in errors:
        if incidents and (at - incidents[-1][-1][0]).total_seconds() <= _INCIDENT_GAP_S:
            incidents[-1].append((at, line))
        else:
            incidents.append([(at, line)])
    out.append(
        f"   {len(incidents)} incident(s), {len(errors)} link-error line(s) "
        "(kernel_link.LINK_ERROR, the words a rip's own report reads):"
    )
    rows: list[list[str]] = []
    for incident in incidents:
        first_at, first = incident[0]
        end_at = incident[-1][0]
        reset = any(_RESET.search(line.message) for _a, line in incident)
        after = next(
            (
                line
                for at, line in timed
                if end_at <= at
                and (at - end_at).total_seconds() <= _INCIDENT_GAP_S
                and _RECOVERED.search(line.message)
            ),
            None,
        )
        head = f"   {_z(first_at)}  {'a link RESET' if reset else 'a link error'}"
        head += f" ({len(incident)} line(s))"
        if after is not None:
            head += f"; then: {_quote(after.message, 120)}"
        step, section, ended = _step_at(steps, first_at)
        if step is not None:
            where = f"       during {_describe_step(step)}, which ended {_z(ended)}"
        elif ended is not None:
            where = f"       after the run's last recorded step ended ({_z(ended)})"
        else:
            where = "       the step running then is not determined (no step times)"
        block = [head, where]
        if section:
            block.append(f"       in section {section!r}")
        block.append(f"       first: {_quote(first.message)}")
        rows.append(block)
    return out + _bounded(rows, "incident(s)")


def _first_step_lines(steps: Sequence[object], moment: datetime | None) -> list[str]:
    """Where a group's first line fell: the step running then (TASKS R365), and
    the section it ran in (TASKS R363, read on the run of 2026-12-18).

    The run of 2026-12-14 left an ERROR, *cyanrip timed out after 30s and was
    killed*, that read as a fault until the app log showed the step: L2783 had
    just said *the next one's kill is the test*. Placed, the reader sees that at
    once, as the kernel's link errors already were (part 2).

    **The section too, as part 2 gives it.** On the run of 2026-12-18 the same
    ERROR was placed at L2595 (`cyanrip … -D dckilled`), and the step alone did
    not say the kill was meant; its section's own title did (*X4. Read-speed cap
    F: a rip of track 5 killed 30 s in, then the cap*), and only part 2 named
    sections. One placement rule for both parts.
    """
    if moment is None:
        return [
            "            the step running then is not determined (the line has no time)"
        ]
    step, section, ended = _step_at(steps, moment)
    if step is not None:
        out = [
            f"            first during {_describe_step(step)}, which ended {_z(ended)}"
        ]
        if section:
            out.append(f"            in section {section!r}")
        return out
    if ended is not None:
        return [
            f"            first after the run's last recorded step ended ({_z(ended)})"
        ]
    return ["            the step running then is not determined (no step times)"]


def _app_part(
    app_log: Sequence[str] | None,
    note: str,
    start: datetime | None,
    until: datetime | None,
    steps: Sequence[object] = (),
) -> tuple[list[str], list[AppLine]]:
    out = ["3. THE APP LOG: WARNINGS AND ERRORS, GROUPED BY LOGGER AND MESSAGE SHAPE"]
    out.append(f"   read: {note}")
    if app_log is None:
        out.append("   not determined: the app log could not be read (above).")
        return out, []
    in_window: list[AppLine] = []
    unplaced = echoes = 0
    for raw in app_log:
        line = parse_app_line(raw)
        if line is None:
            continue
        if line.at is None:
            unplaced += 1
            continue
        if (start is not None and line.at < start) or (
            until is not None and line.at > until
        ):
            continue
        in_window.append(line)
    problems: list[AppLine] = []
    for line in in_window:
        if line.level not in _PROBLEM_LEVELS:
            continue
        if line.message.startswith(RUNNER_ECHO):
            echoes += 1
            continue
        problems.append(line)
    out.append(
        f"   {len(problems)} warning or error line(s) in the run's window; "
        f"{echoes} of the script's own step lines ({RUNNER_ECHO}…) left out, "
        "since those ARE the grades"
        + (
            f"; {unplaced} line(s) with no UTC offset could not be placed"
            if unplaced
            else ""
        )
        + "."
    )
    if not problems:
        out.append("   none in the run's window.")
        return out, in_window
    groups: dict[tuple[str, str, str], list[AppLine]] = {}
    for line in problems:
        key = (line.level, line.logger, message_shape(line.message))
        groups.setdefault(key, []).append(line)
    severity = {"CRITICAL": 0, "ERROR": 1, "WARNING": 2}
    ordered = sorted(
        groups.items(), key=lambda kv: (severity.get(kv[0][0], 3), -len(kv[1]))
    )
    rows: list[list[str]] = []
    for (level, logger, _shape), lines in ordered:
        when = (
            f"at {_z(lines[0].at)}"
            if len(lines) == 1
            else f"first {_z(lines[0].at)}, last {_z(lines[-1].at)}"
        )
        rows.append(
            [
                f"   {level:<8} {logger}  {len(lines)} line(s), {when}",
                f"            {_quote(lines[0].message)}",
                *_first_step_lines(steps, lines[0].at),
            ]
        )
    out.append(f"   {len(groups)} group(s), most severe first, then the most often:")
    return out + _bounded(rows, "group(s)"), in_window


def _front_part(in_window: Sequence[AppLine], read: bool) -> list[str]:
    out = ["4. WINDOWS OF OURS THAT CAME FORWARD WHILE THEY MUST NOT (R346)"]
    if not read:
        out.append("   not determined: the app log could not be read (part 3).")
        return out
    groups: dict[tuple[str, str, str], list[AppLine]] = {}
    for line in in_window:
        if not line.message.startswith(FRONT_MARK):
            continue
        match = _FRONT.match(line.message.removeprefix(FRONT_MARK))
        if match is None:
            continue
        key = (match.group("what"), match.group("cls"), match.group("title"))
        groups.setdefault(key, []).append(line)
    total = sum(len(lines) for lines in groups.values())
    out.append(
        "   counted from the app log's R346 lines (every one is logged); "
        "WINDOWS-TO-FRONT.txt lists each with its time."
    )
    if not groups:
        out.append("   none in the run's window.")
        return out
    kinds: dict[str, int] = {}
    for (what, _c, _t), lines in groups.items():
        kinds[what] = kinds.get(what, 0) + len(lines)
    out.append(
        f"   {total} event(s): "
        + ", ".join(f"{count} {what}" for what, count in sorted(kinds.items()))
        + " ('activated': it took the keyboard from another program, with no click "
        "or key in it first; 'refocused': Platterpus already had it. Before 0.7.141 "
        "the two were not told apart)."
    )
    rows = [
        [
            f"   {what:<9} {cls}: {_quote(title, 80)}  {len(lines)} time(s), "
            f"first {_z(lines[0].at)}, last {_z(lines[-1].at)}"
        ]
        for (what, cls, title), lines in sorted(
            groups.items(), key=lambda kv: (-len(kv[1]), kv[0])
        )
    ]
    return out + _bounded(rows, "window(s)")


def render(
    *,
    started_at: str,
    until: str,
    ended_reason: str | None,
    steps: Sequence[object],
    app_log: Sequence[str] | None,
    app_log_note: str,
    kernel: Sequence[KernelLine] | None,
    kernel_note: str,
    rips_without_log: Sequence[str] | None,
) -> str:
    """The record's text, from plain values. Pure; never raises.

    ``started_at`` and ``until`` bound the run's window (UTC ISO). ``ended_reason``
    is the report's (``""``: it reached its last step; ``None``: not
    determined). ``app_log`` is the raw lines kept (:func:`worth_keeping`),
    ``kernel`` every kernel line about the drive; each is ``None`` when it could
    not be read, and its note says what was read or why not.
    """
    try:
        start, end = _utc(started_at), _utc(until)
        out = [
            "WHAT WENT WRONG IN THIS RUN THAT NO STEP GRADED (TASKS R363)",
            "=" * 60,
            "",
            "Each step of the run graded its own check (the transcript, report.json).",
            "This record is what the run's own records hold that no step graded. A",
            "part that could not be read says 'not determined', never 'none'.",
            "",
            f"Run window: {_z(start)} to {_z(end)} (UTC)."
            + (
                ""
                if start is not None
                else " Its start is not determined, so nothing below is cut at it."
            ),
            "",
            "1. HOW THE RUN ENDED",
        ]
        if ended_reason is None:
            out.append("   not determined: the run's report could not be read.")
        elif ended_reason:
            out.append(f"   ENDED EARLY: {_quote(ended_reason, 600)}")
        else:
            out.append("   it reached its last step.")
        out.append("")
        out += _kernel_part(kernel, kernel_note, steps, start, end)
        out.append("")
        app, in_window = _app_part(app_log, app_log_note, start, end, steps)
        out += app
        out.append("")
        out += _front_part(in_window, app_log is not None)
        out += [
            "",
            "5. RIPS THAT LEFT NO LOG OF THEIR OWN (RIPLOGS.txt has the counts)",
        ]
        if rips_without_log is None:
            out.append("   not determined: the run's record could not be read.")
        elif rips_without_log:
            out += _bounded([[f"   {line}"] for line in rips_without_log], "rip(s)")
        else:
            out.append("   none: every rip of the run's record has its log here.")
        return "\n".join(out) + "\n"
    except Exception as exc:  # noqa: BLE001 — a record for a bundle never raises
        log.exception("could not write the record of what no step graded")
        return (
            "WHAT WENT WRONG IN THIS RUN THAT NO STEP GRADED (TASKS R363): not "
            f"determined ({type(exc).__name__}: the record could not be written).\n"
        )
