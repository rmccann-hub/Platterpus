"""Output of the ripper we did not recognise: in the report, and recorded once per rip.

**Why this exists (TASKS R405, ``PLANNING.md`` KDD-53, the audit of 2026-12-21).**
The owner's word that day: *"we cant know what we don't know, like other drives,
what we can do is make the code and error reporting robust so we can learn."* A
drive we have never seen may make cyanrip print a line we do not read. The parser
counted such lines into a DEBUG log line only, which a normal rip's app log does
not keep, so the audit's two inserted drive-style lines changed nothing a person
could see. ``ripper.parse_degraded`` was in ``diagnostics.KNOWN_CODES`` and never
recorded.

**Two surfaces, one count** (``RipLog.unrecognised_lines_total``, counted by
``parsers/cyanrip_unclaimed.py``):

* :func:`report_fields` puts the count and the sample in the rip report's
  ``log_parse`` block (schema v57), so a reader of the ``.platterpus.json`` sees
  it without the debug log. ``None`` when the log's parser does not count (a
  legacy-format log): *not counted* is never *none*.
* :func:`record` records ``ripper.parse_degraded`` at **info**: a measurement,
  never a failure. The rip's audio and checksums do not depend on a line nobody
  read; what may be missing is a fact on that line, and the sentence says so. The
  finish handler calls it once per rip, where the rip's own log is parsed
  (``main_window_rip._on_rip_finished``), and not from the re-parses a test
  script's grading makes, so one rip records one item.

Pure except :func:`record`, which records on the process-wide collector (and so
logs). Never raises.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final, TypedDict

from platterpus import diagnostics
from platterpus.parsers.cyanrip_unclaimed import SAMPLE_HEAD

#: The diagnostic's stable key (``diagnostics.KNOWN_CODES``).
CODE: Final[str] = "ripper.parse_degraded"


class UnrecognisedFields(TypedDict):
    """The two keys :func:`report_fields` adds to the report's ``log_parse``."""

    #: Lines of the ripper's log no rule read: at column 0, and from schema v62 the
    #: rows of a track's block we do not know. None when not counted.
    unrecognised_lines: int | None
    #: Those lines, head and tail kept, each bounded and screened, with a
    #: counted elision mark between the two halves when lines were left out.
    unrecognised_sample: list[str]


def _total(rip_log: object) -> int | None:
    value = getattr(rip_log, "unrecognised_lines_total", None)
    # bool is an int; a parser that set True would not have counted anything.
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _kept_lines(rip_log: object) -> list[str]:
    """The lines the parser kept, as strings; ``[]`` for any other shape."""
    try:
        return [str(line) for line in getattr(rip_log, "unrecognised_lines", ())]
    except TypeError:
        return []


def sample_with_elision(rip_log: object) -> list[str]:
    """The kept lines, with ``… [N line(s) omitted] …`` where the middle went.

    The parser keeps the first lines and the last; when it counted more than it
    kept, the mark sits between the halves and names how many, so a short list
    never reads as the whole set. Never raises.
    """
    lines = _kept_lines(rip_log)
    omitted = (_total(rip_log) or 0) - len(lines)
    if omitted <= 0:
        return lines
    # The parser fills its head first, so the head is the first SAMPLE_HEAD.
    head = min(SAMPLE_HEAD, len(lines))
    return [*lines[:head], f"… [{omitted} line(s) omitted] …", *lines[head:]]


def report_fields(rip_log: object) -> UnrecognisedFields:
    """``log_parse``'s two keys for this log. Pure; never raises."""
    total = _total(rip_log)
    return {
        "unrecognised_lines": total,
        "unrecognised_sample": sample_with_elision(rip_log) if total else [],
    }


def sentence(total: int) -> str:
    """What the diagnostic says, for a person who has never read a ripper log."""
    return (
        f"cyanrip's log has {total} line(s) Platterpus did not recognise, so any "
        "fact on them was not read. This is a measurement, not a rip failure: the "
        "audio and its checksums do not depend on it. Sending the report bundle "
        "lets the parser learn them."
    )


def record(
    rip_log: object, *, log_path: Path | str = ""
) -> diagnostics.Diagnostic | None:
    """Record ``ripper.parse_degraded`` at info when the log had such lines.

    Returns the recorded item, or None when there was nothing to record (none
    counted, or a parser that does not count). Never raises: the collector does
    not, and the rest is arithmetic on values already bounded.
    """
    total = _total(rip_log)
    if not total:
        return None
    detail = "\n".join(
        [
            f"log: {log_path or '(path not given)'}",
            f"lines not recognised: {total}, of which kept: "
            f"{len(_kept_lines(rip_log))} (the first and the last)",
            *(f"  {line}" for line in sample_with_elision(rip_log)),
        ]
    )
    return diagnostics.info(
        CODE,
        sentence(total),
        subsystem="ripper",
        tool="cyanrip",
        detail=detail,
        where="unrecognised_output.record",
    )
