# SPDX-License-Identifier: GPL-3.0-only
"""Does the disc carry HDCD? Asked of the finished FLACs, never decoded into them.

**What HDCD is** (TASKS R202). A 1990s mastering scheme that hides control codes
in the least significant bit of a CD's samples: a decoder that sees them can
extend the peaks and undo a gain change, recovering a little more dynamic range.
A player without a decoder plays the 16-bit audio as it is, which is how the
disc was meant to be heard on ordinary players too. dBpoweramp, EZ CD, fre:ac
and CUETools say when a disc has it; cyanrip's ``-H`` *decodes* it.

**Why we never decode.** Decoding changes the samples, so the file would no longer
be the disc: AccurateRip and CTDB could not verify it, and the archival master
would hold audio no pressing holds. ``-H`` is never sent (the fork's round 44
S22 agreed detection is ours). So this module only ASKS: it runs ffmpeg's
``hdcd`` filter over each finished FLAC with the decoded output thrown away
(``-f null``), in the filter's analyse-only mode (``analyze_mode=pe``, which
replaces the audio with a test tone in any case), and reads the one summary line
the filter logs when it is torn down (``af_hdcd.c``, read off the library on
ffmpeg 6.1.1)::

    HDCD detected: no
    HDCD detected: yes, peak_extend: enabled intermittently, max_gain_adj: -6.0 dB,
        transient_filter: not detected, detectable errors: 0

(one line; wrapped here). ffmpeg 6 builds the filter graph twice and each copy
logs its line on teardown, so a run can print more than one; a ``yes`` on any
of them is the answer, since a copy that saw no audio can only say ``no``.

**Tri-state** per track: ``detected``, ``not_detected``, or ``not_determined``
(ffmpeg missing, failed, or printed no line we recognise), with ffmpeg's own
words kept. The disc is ``detected`` when any track is; ``not_detected`` only
when every track was read and none was; otherwise ``not_determined``. Never a
negative for a track we could not read.

**Every ``line`` differs from the last one of the same file, and nothing else does.**
ffmpeg begins it with where the filter happened to sit in its memory
(``[Parsed_hdcd_1 @ 0x55ddbbb0f440]``), and the system places a program somewhere
else each time it starts. An outside review that asked several files at once found
"another value in one field" and suspected the asking at once; asking twice, one
file at a time, changes the same field in the same way (measured 2026-12-28, TASKS
R512). The line is kept as printed, since it is the evidence, and the answers are
read from the words after the address.

The parser never raises (property-tested); the run never raises either. Run on
the post-rip daemon, never on the GUI thread (a 5-minute track takes about a
second).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from platterpus.adapters.at_once import run_at_once
from platterpus.adapters.tool_run import (
    ToolRun,
    ToolRunner,
    make_runner,
    record_failed_run,
)
from platterpus.derived_extras_blocks import HdcdBlock, HdcdTrackBlock
from platterpus.safe_int import int_or_none
from platterpus.tool_paths import resolve_tool

log = logging.getLogger(__name__)

_FFMPEG_BINARY: str = resolve_tool("ffmpeg")
_TIMEOUT_S: float = 300.0
# It does not put a failure on the record: several files are asked at once, and
# `detect_hdcd` does it after, in the files' order (TASKS R512).
_TOOL: Final[str] = "ffmpeg"
_FAILED_CODE: Final[str] = "hdcd.check_failed"
_default_runner: ToolRunner = make_runner(
    timeout_s=_TIMEOUT_S, tool=_TOOL, code=_FAILED_CODE, record=False
)

DETECTED: Final[str] = "detected"
NOT_DETECTED: Final[str] = "not_detected"
NOT_DETERMINED: Final[str] = "not_determined"

#: The filter chain: the decoder wants 16-bit input and the filter's own
#: conversion is off by default, so it is allowed; ``analyze_mode=pe`` makes its
#: output a tone, never decoded audio, and ``-f null`` discards even that.
HDCD_FILTER: Final[str] = (
    "aformat=sample_fmts=s16,hdcd=disable_autoconvert=0:analyze_mode=pe"
)

# The summary line. Each field is bounded and the line is matched with .search
# from the fixed prefix, so nothing backtracks.
_LINE: Final[re.Pattern[str]] = re.compile(r"HDCD detected: (?P<answer>yes|no)\b")
_PEAK_EXTEND: Final[re.Pattern[str]] = re.compile(
    r"peak_extend: (?P<value>[a-z ]{1,40}?),"
)
_GAIN: Final[re.Pattern[str]] = re.compile(
    r"max_gain_adj: (?P<value>-?[0-9]{1,3}(?:\.[0-9]{1,3})?) dB"
)
_TRANSIENT: Final[re.Pattern[str]] = re.compile(
    r"transient_filter: (?P<value>[a-z ]{1,40}?),"
)
_ERRORS: Final[re.Pattern[str]] = re.compile(
    r"detectable errors: (?P<value>[0-9]{1,9})"
)


@dataclass(frozen=True)
class HdcdReading:
    """What ffmpeg's ``hdcd`` filter said about one file."""

    state: str = NOT_DETERMINED
    #: The ``yes`` line's details, as printed; empty when not detected.
    peak_extend: str = ""
    max_gain_adjustment_db: float | None = None
    transient_filter: str = ""
    detectable_errors: int | None = None
    #: The summary line exactly as read (the ``yes`` one when there is one).
    line: str = ""


def parse_hdcd_output(text: str) -> HdcdReading:
    """Read ffmpeg's output for the ``hdcd`` summary. Never raises."""
    try:
        lines = str(text).splitlines()
    except (TypeError, ValueError):
        return HdcdReading()
    said_no = ""
    for raw in lines:
        line = raw[:1000]  # a log line is short; a bounded slice keeps it so
        match = _LINE.search(line)
        if match is None:
            continue
        if match["answer"] == "no":
            said_no = said_no or line.strip()
            continue
        gain = _GAIN.search(line)
        errors = _ERRORS.search(line)
        peak = _PEAK_EXTEND.search(line)
        transient = _TRANSIENT.search(line)
        try:
            gain_db = float(gain["value"]) if gain else None
        except ValueError:
            gain_db = None
        return HdcdReading(
            state=DETECTED,
            peak_extend=peak["value"].strip() if peak else "",
            max_gain_adjustment_db=gain_db,
            transient_filter=transient["value"].strip() if transient else "",
            detectable_errors=(
                int_or_none(errors["value"], field="hdcd errors") if errors else None
            ),
            line=line.strip(),
        )
    if said_no:
        return HdcdReading(state=NOT_DETECTED, line=said_no)
    return HdcdReading()


@dataclass(frozen=True)
class TrackHdcd:
    """One file's answer, with the run that gave it."""

    path: Path
    reading: HdcdReading
    #: Why there is no answer (ffmpeg missing or failed); "" when there is one.
    reason: str = ""
    run: ToolRun | None = None

    def to_json(self) -> HdcdTrackBlock:
        return {
            "file": self.path.name,
            "state": self.reading.state,
            "peak_extend": self.reading.peak_extend or None,
            "max_gain_adjustment_db": self.reading.max_gain_adjustment_db,
            "transient_filter": self.reading.transient_filter or None,
            "detectable_errors": self.reading.detectable_errors,
            "line": self.reading.line or None,
            "reason": self.reason or None,
            # The whole run only when there is no answer: it is the evidence.
            "run": (
                self.run.to_json()
                if self.run is not None and self.reading.state == NOT_DETERMINED
                else None
            ),
        }


@dataclass(frozen=True)
class HdcdReport:
    """The disc's answer and each track's (report ``derived_extras.hdcd``)."""

    tracks: tuple[TrackHdcd, ...] = field(default=())
    #: Set when the check could not run at all (no files, ffmpeg missing).
    error: str = ""

    @property
    def state(self) -> str:
        states = {t.reading.state for t in self.tracks}
        if DETECTED in states:
            return DETECTED
        if self.tracks and states == {NOT_DETECTED} and not self.error:
            return NOT_DETECTED
        return NOT_DETERMINED

    @property
    def detected_tracks(self) -> tuple[str, ...]:
        return tuple(t.path.name for t in self.tracks if t.reading.state == DETECTED)

    def sentence(self) -> str:
        """The line the rip's log view shows; status by symbol and word."""
        state = self.state
        if state == DETECTED:
            count = len(self.detected_tracks)
            return (
                f"ⓘ HDCD: detected in {count} of {len(self.tracks)} track(s). The "
                "FLACs keep the disc's audio as it is (not decoded), so they still "
                "verify; an HDCD-aware player can decode them."
            )
        if state == NOT_DETECTED:
            return f"✓ HDCD: not detected in any of the {len(self.tracks)} track(s)."
        why = self.error or next((t.reason for t in self.tracks if t.reason), "")
        return f"⚠ HDCD: not determined ({why or 'no answer from ffmpeg'})."

    def to_json(self) -> HdcdBlock:
        return {
            "state": self.state,
            "decoded": False,  # never: the master keeps the disc's samples
            "detected_tracks": list(self.detected_tracks),
            "error": self.error or None,
            "tracks": [t.to_json() for t in self.tracks],
        }


def hdcd_argv(path: Path, binary: str = _FFMPEG_BINARY) -> list[str]:
    """The ffmpeg argv that asks ``path`` for HDCD and writes nothing."""
    return [
        binary, "-nostdin", "-hide_banner", "-nostats", "-i", str(path),
        "-map", "0:a", "-af", HDCD_FILTER, "-f", "null", "-",
    ]  # fmt: skip


def detect_hdcd(
    paths: Sequence[Path],
    *,
    binary: str = _FFMPEG_BINARY,
    runner: ToolRunner | None = None,
) -> HdcdReport:
    """Ask each finished FLAC whether it carries HDCD. Never raises.

    A few files at a time (:func:`run_at_once`, TASKS R512), so ``runner`` is
    called from several threads; the answers are in the files' order.
    """
    if not paths:
        return HdcdReport(error="no FLAC files to check")
    run_cmd = runner or _default_runner
    tracks: list[TrackHdcd] = []
    runs = run_at_once(
        lambda path: run_cmd(hdcd_argv(path, binary)),
        paths,
        stop_after=lambda run: run.ends_the_pass,
    )
    for path, run in zip(paths, runs, strict=True):
        if run is None:  # never begun, because ffmpeg could not start
            break
        record_failed_run(
            run,
            tool=_TOOL,
            code=_FAILED_CODE,
            where="adapters.hdcd_detect.detect_hdcd",
        )
        if run.ends_the_pass:
            # Not `started`: a wrapper that found no ffmpeg did start, and exits 127.
            log.log(
                run.failure_level, "HDCD check could not run ffmpeg: %s", run.summary
            )
            return HdcdReport(tracks=tuple(tracks), error=f"ffmpeg: {run.summary}")
        reading = parse_hdcd_output(run.output)
        reason = "" if run.ok else run.summary
        if run.ok and reading.state == NOT_DETERMINED:
            reason = "ffmpeg printed no HDCD summary"
        if reason:
            log.warning("HDCD check on %s: %s", path.name, reason)
            # A failed run's "no" (from the copy of the graph that saw nothing)
            # is not an answer about the file; a "yes" is: the codes were seen.
            if not run.ok and reading.state != DETECTED:
                reading = HdcdReading(line=reading.line)
        tracks.append(TrackHdcd(path=path, reading=reading, reason=reason, run=run))
    report = HdcdReport(tracks=tuple(tracks))
    log.info("HDCD check: %s", report.state)
    return report
