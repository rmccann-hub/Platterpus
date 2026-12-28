"""Every record a test run's bundle must carry: ONE list, both bundle paths (TASKS R363).

**Why** (the owner, 2026-12-16: *"some effort goes into finding logs or files
you expect but cannot find ... lets make sure these are recorded and fixed on
both ends"*). A test run is packed by one of two paths: the acceptance session
(Tools → Run tests, ``main_window_provision`` → ``test_session.finish_session``)
and the script console's own bundle (``uiscript.runner._write_run_bundle`` →
``evidence_bundle.build_bundle``). Each kept its own hand-written list of the
records it embeds, and the lists drifted: R346's ``WINDOWS-TO-FRONT.txt`` was
added to the console's list only, so the Full acceptance run of 2026-12-14,
started from Run tests, sent no record of the windows that came forward (R361),
and the test that guarded it read the runner's SOURCE TEXT, which cannot see
the other path (`docs/testing.md` §5.ap: asking for a thing is not having it).

**So both paths build from here.** :data:`RECORDS` names every record a run's
bundle must carry: the texts written from memory, the records written from the
bundle's own verdicts, and the files on disk. :func:`gather` takes one keyword
per in-memory record, all required, so a record added to the list without
both callers handing it fails at the call (mypy, and ``TypeError``) rather than
drifting; :func:`late_records` writes ``RIPLOGS.txt``, ``UNGRADED.txt`` and the
accounting at the foot of ``SOURCES.txt`` for both.

**And each bundle says what it carries** (:func:`records_section`): every
record of the list, present (with its size), present but empty, refused by the
bundle (with the bundle's reason) or absent (with why), in ``SOURCES.txt``,
the record that already said what became of every path a session asked for.

Qt-free. :func:`records_section` is pure; :func:`gather_ungraded` reads the
app log, the run's kernel captures and (when a drive is named) the kernel's
journal, on the bundle's own thread. None of it raises.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from platterpus import (
    chase_log_tally,
    drive_speed_chart,
    rip_log_tally,
    ungraded_record,
)
from platterpus.diagnostics import bounded_chars
from platterpus.drive_speed_compare import HISTORY_FILE_NAME
from platterpus.kernel_log import KernelLine
from platterpus.rip_log_tally import RipCount
from platterpus.uiscript.section_history import HISTORY_FILE_NAME as SECTION_TIMES

log = logging.getLogger(__name__)

#: The record of what a bundle asked for and what became of it.
SOURCES_NAME: Final[str] = "SOURCES.txt"


@dataclass(frozen=True)
class Record:
    """One record a run's bundle must carry: its name, and what it holds."""

    name: str
    holds: str


#: Written from memory, gathered on the GUI thread (:func:`gather`).
TEXT_RECORDS: Final[tuple[Record, ...]] = (
    Record("DIAGNOSTICS.txt", "the version pair, the environment, the dependencies"),
    Record("COMPONENTS.json", "every component and its version, as About shows"),
    Record("SETTINGS.json", "every setting the run ran under, and before it"),
    Record("WINDOWS-TO-FRONT.txt", "windows of ours that came forward, R346"),
)

#: Written once the bundle has judged every file, from its verdicts.
LATE_RECORDS: Final[tuple[Record, ...]] = (
    Record(rip_log_tally.RECORD_NAME, "rips made against rip logs carried, R355"),
    Record(ungraded_record.RECORD_NAME, "what went wrong that no step graded"),
    Record(
        drive_speed_chart.CHART_FILE_NAME, "the drive-speed history as a chart, R315"
    ),
    Record(SOURCES_NAME, "this accounting, and every path asked for"),
)

#: Files on disk, found in the bundle by their own name wherever a path put
#: them (``session/run/report.json``, ``scriptrun/report.json``).
FILE_RECORDS: Final[tuple[Record, ...]] = (
    Record("log.txt", "the app log"),
    Record("config.toml", "your settings file, as it stands at packing"),
    Record("report.json", "the run's report: every step and its grade"),
    Record("transcript.txt", "the run's transcript"),
    Record(HISTORY_FILE_NAME, "every drive-speed probe, across runs"),
    Record(SECTION_TIMES, "real section times the estimate learns from"),
)

#: The whole list, in the order the accounting prints it.
RECORDS: Final[tuple[Record, ...]] = TEXT_RECORDS + LATE_RECORDS + FILE_RECORDS

#: The kept app-log lines a bundle reads at most (``ungraded_record.worth_keeping``).
MAX_KEPT_APP_LINES: Final[int] = 200_000


@dataclass(frozen=True)
class RunRecords:
    """One run's records, as plain values gathered on the GUI thread.

    ``texts`` holds every in-memory record that has something in it; ``absent``
    every one that has not, with why. The two together always name exactly
    :data:`TEXT_RECORDS`. The rest is what the late records read.
    """

    texts: Mapping[str, str]
    absent: Mapping[str, str]
    steps: tuple[object, ...] = ()
    started_at: str = ""
    #: The report's: "" when it reached its last step, None when not determined.
    ended_reason: str | None = None
    rips: RipCount | None = None
    log_path: Path | None = None
    run_dir: Path | None = None
    #: The drive the run read (``/dev/sr0``), for the journal read; "" for none.
    device: str = ""
    #: Where each file record was looked for, to say why an absent one is absent.
    file_paths: Mapping[str, Path] = field(default_factory=dict)


def gather(
    *,
    report: object,
    diagnostics: str,
    components: str,
    settings: str,
    windows_to_front: str,
    log_path: Path | None,
    config_path: Path | None,
    run_dir: Path | None,
    device: str,
    why_absent: Mapping[str, str] | None = None,
) -> RunRecords:
    """Gather one run's records for either bundle path. Never raises.

    One keyword per record of :data:`TEXT_RECORDS`, every one required: that is
    what holds the two callers to one list. An empty text is not carried; it is
    named absent with ``why_absent[name]`` or a plain default. ``report`` is the
    run's ``RunReport`` (or anything without ``steps``, read as not determined).
    """
    given = {
        "DIAGNOSTICS.txt": diagnostics,
        "COMPONENTS.json": components,
        "SETTINGS.json": settings,
        "WINDOWS-TO-FRONT.txt": windows_to_front,
    }
    texts = {name: text for name, text in given.items() if text}
    absent = {
        name: (why_absent or {}).get(name, "its caller had nothing to put in it")
        for name, text in given.items()
        if not text
    }
    try:
        return _with_run(texts, absent, report, log_path, config_path, run_dir, device)
    except Exception:  # noqa: BLE001 — called on the GUI thread: it must not raise
        log.exception("could not read the run's record for its bundle")
        return RunRecords(texts=texts, absent=absent, device=device)


def _with_run(
    texts: dict[str, str],
    absent: dict[str, str],
    report: object,
    log_path: Path | None,
    config_path: Path | None,
    run_dir: Path | None,
    device: str,
) -> RunRecords:
    """The records with what the run's report and paths say about it."""
    steps_raw = getattr(report, "steps", None)
    steps = tuple(steps_raw) if isinstance(steps_raw, (list, tuple)) else ()
    started = getattr(report, "started_at", "")
    ended = getattr(report, "ended_reason", None)
    files: dict[str, Path] = {}
    if log_path is not None:
        files["log.txt"] = log_path
        files[HISTORY_FILE_NAME] = log_path.parent / HISTORY_FILE_NAME
        files[SECTION_TIMES] = log_path.parent / SECTION_TIMES
    if config_path is not None:
        files["config.toml"] = config_path
    if run_dir is not None:
        files["report.json"] = run_dir / "report.json"
        files["transcript.txt"] = run_dir / "transcript.txt"
    return RunRecords(
        texts=texts,
        absent=absent,
        steps=steps,
        started_at=started if isinstance(started, str) else "",
        ended_reason=ended
        if isinstance(ended, str) and steps_raw is not None
        else None,
        rips=rip_log_tally.rips_made(list(steps)) if steps_raw is not None else None,
        log_path=log_path,
        run_dir=run_dir,
        device=device,
        file_paths=files,
    )


def console_settings(config: object | None) -> str:
    """``SETTINGS.json`` for a run the script console packed. Never raises.

    That run set nothing aside to restore, so ``before_run`` is null, which the
    record says rather than filling it in; "" (named absent) with no window.
    """
    if config is None:
        return ""
    try:
        from platterpus.user_settings import settings_record_text

        return settings_record_text(None, config)
    except Exception:  # noqa: BLE001 — a record for a bundle never raises
        log.exception("could not record the run's settings for its bundle")
        return ""


def script_run_sources_head(run_folder: Path) -> str:
    """``SOURCES.txt``'s opening for a bundle the script console packed itself.

    That path hands the bundle whole folders (``evidence_bundle``'s own sweep of
    the app log's folder, the run folder, each scripted rip folder) rather than
    a list of paths, so MANIFEST.txt is its per-file account; this file then
    carries the accounting of the records every run's bundle must carry.
    """
    return "\n".join(
        [
            "PLATTERPUS SCRIPT RUN — SOURCES",
            "===============================",
            "",
            f"run folder         {run_folder}",
            "",
            "Packed by the script console: the app log's folder (applog/), the run",
            "folder (scriptrun/), each scripted rip folder (scriptrips/) and each",
            "app rip's album folder (album/) went in whole. MANIFEST.txt names",
            "every file in them and what became of it.",
            "",
        ]
    )


def without_run(texts: Mapping[str, str], rips: RipCount | None) -> RunRecords:
    """The records of a bundle whose caller handed no run (a test, a script).

    Every in-memory record the caller did not hand is named absent, and the
    late records say *not determined* for what needs the run.
    """
    return RunRecords(
        texts={k: v for k, v in texts.items() if v},
        absent={
            r.name: "its caller did not hand it to the bundle"
            for r in TEXT_RECORDS
            if not texts.get(r.name)
        },
        rips=rips,
    )


def _size(text: str) -> int:
    return len(text.encode("utf-8", errors="replace"))


def records_section(
    entries: Sequence[object],
    records: RunRecords,
    late: Mapping[str, str],
    on_disk: Mapping[str, bool] | None = None,
) -> str:
    """The accounting: every record of :data:`RECORDS` and what became of it. Pure.

    ``entries`` are the bundle's verdicts on its files (``BundleEntry``),
    ``late`` the late records written beside this one, and ``on_disk`` whether
    each file record's own path (:attr:`RunRecords.file_paths`) existed at
    packing. Sizes are of the text as handed in, before home folders are
    replaced (MANIFEST.txt has each member's written size). Never raises.
    """
    try:
        rows: list[str] = []
        counts = {"present": 0, "empty": 0, "refused": 0, "absent": 0}
        width = max(len(r.name) for r in RECORDS) + 2
        for record in RECORDS:
            said = _record_state(record, entries, records, late, on_disk or {}, counts)
            rows.append(f"  {record.name:<{width}}{said}")
            rows.append(f"  {'':<{width}}({record.holds})")
        return "\n".join(
            [
                "RECORDS THIS BUNDLE WAS MEANT TO CARRY (TASKS R363)",
                "---------------------------------------------------",
                "Every record a test run's bundle must carry, from the one list both",
                "bundle paths build from (run_bundle_records.RECORDS), and what became",
                "of each here.",
                "",
                f"meant to carry {len(RECORDS)}: {counts['present']} present, "
                f"{counts['empty']} present but empty, {counts['refused']} refused "
                f"by the bundle, {counts['absent']} absent",
                "",
                *rows,
                "",
            ]
        )
    except Exception as exc:  # noqa: BLE001 — a record for a bundle never raises
        log.exception("could not account for the bundle's records")
        return f"RECORDS THIS BUNDLE WAS MEANT TO CARRY: not determined ({exc!r}).\n"


def _record_state(
    record: Record,
    entries: Sequence[object],
    records: RunRecords,
    late: Mapping[str, str],
    on_disk: Mapping[str, bool],
    counts: dict[str, int],
) -> str:
    """One record's line: present, empty, refused or absent, and the detail."""
    name = record.name
    if name == SOURCES_NAME:
        counts["present"] += 1
        return "present: this file"
    text = records.texts.get(name, late.get(name))
    if text is not None or name in records.absent:
        if text is None:
            counts["absent"] += 1
            return f"ABSENT: {records.absent[name]}"
        if not text.strip():
            counts["empty"] += 1
            return "present but EMPTY"
        counts["present"] += 1
        return f"present, {_size(text):,} bytes"
    if any(r.name == name for r in TEXT_RECORDS + LATE_RECORDS):
        counts["absent"] += 1
        return "ABSENT: it was not written (not handed to the bundle)"
    found = [
        e for e in entries if str(getattr(e, "name", "")).rsplit("/", 1)[-1] == name
    ]
    carried = [e for e in found if getattr(e, "included", False)]
    if carried:
        sizes = [int(getattr(e, "bytes_written", 0) or 0) for e in carried]
        if not any(sizes):
            counts["empty"] += 1
            return "present but EMPTY as " + ", ".join(
                str(getattr(e, "name", "")) for e in carried
            )
        counts["present"] += 1
        return "present as " + "; ".join(
            f"{getattr(e, 'name', '')}, {size:,} bytes"
            for e, size in zip(carried, sizes, strict=True)
        )
    if found:
        counts["refused"] += 1
        first = found[0]
        why = bounded_chars(
            " ".join(str(getattr(first, "reason", "")).split()), head=200, tail=100
        )
        return f"REFUSED as {getattr(first, 'name', '')}: {why}"
    counts["absent"] += 1
    path = records.file_paths.get(name)
    if path is None:
        return (
            "ABSENT: no file of that name reached the bundle, and none was looked for"
        )
    there = on_disk.get(name)
    if there is False:
        return f"ABSENT: not on disk where this run looks for it ({path})"
    if there is True:
        return (
            f"ABSENT: on disk at {path}, and no member of that name reached the bundle"
        )
    return f"ABSENT: looked for at {path}; whether it was on disk is not determined"


def _read_app_log(
    log_path: Path | None, start: datetime | None
) -> tuple[list[str] | None, str]:
    """The app log's lines worth keeping, oldest file first, and what was read."""
    if log_path is None:
        return None, "not read: no app log was named"
    files: list[Path] = []
    try:
        rotations = [
            p
            for p in log_path.parent.glob(f"{log_path.name}.*")
            if p.is_file() and p.name[len(log_path.name) + 1 :].isdigit()
        ]
        rotations.sort(key=lambda p: int(p.name.rsplit(".", 1)[-1]), reverse=True)
        for candidate in [*rotations, log_path]:
            if not candidate.is_file():
                continue
            if start is not None and candidate is not log_path:
                written = datetime.fromtimestamp(candidate.stat().st_mtime, tz=UTC)
                if written < start:
                    continue  # last written before the run: none of its lines
            files.append(candidate)
    except (OSError, OverflowError, ValueError) as exc:
        return None, f"not read: the app log's folder could not be listed ({exc})"
    if not files:
        return None, f"not read: no app log at {log_path}"
    kept: list[str] = []
    problems: list[str] = []
    dropped = 0
    for path in files:
        try:
            with path.open(encoding="utf-8", errors="replace") as handle:
                for raw in handle:
                    if not ungraded_record.worth_keeping(raw):
                        continue
                    if len(kept) >= MAX_KEPT_APP_LINES:
                        dropped += 1
                        continue
                    kept.append(raw.rstrip("\n"))
        except OSError as exc:
            problems.append(f"{path.name} could not be read ({exc})")
    note = f"{', '.join(p.name for p in files)} ({len(files)} file(s) from the run)"
    if dropped:
        note += f"; {dropped} line(s) past the first {MAX_KEPT_APP_LINES} not read"
    if problems:
        note += "; " + "; ".join(problems)
    return kept, note


def _read_kernel(
    run_dir: Path | None, device: str, start: datetime | None
) -> tuple[list[KernelLine] | None, str]:
    """The kernel's lines about the drive: the run's captures, and the journal."""
    lines: list[KernelLine] = []
    notes: list[str] = []
    answered = False
    captures: list[Path] = []
    if run_dir is not None:
        try:
            captures = sorted(run_dir.glob("kernel*.txt"))
        except OSError as exc:
            notes.append(f"the run folder could not be listed ({exc})")
    for path in captures:
        try:
            found, problem = ungraded_record.parse_kernel_capture(
                path.read_text(encoding="utf-8", errors="replace")
            )
        except OSError as exc:
            notes.append(f"{path.name} could not be read ({exc})")
            continue
        lines += found
        if problem and not found:
            notes.append(f"{path.name}: not read by the run ({problem})")
        else:
            answered = True
    if captures:
        notes.insert(0, f"{len(captures)} capture(s) of record-kernel-log")
    else:
        notes.insert(0, "this run made no kernel capture (record-kernel-log)")
    if device and start is not None:
        from platterpus import drive_speed_state, kernel_log

        try:
            port = drive_speed_state.link_state(device).port
            read = kernel_log.read_journal(start.timestamp(), port, device)
        except Exception as exc:  # noqa: BLE001 — a read for a record never raises
            log.exception("could not read the kernel's journal for the bundle")
            notes.append(f"the journal could not be read at packing ({exc!r})")
        else:
            if read.problem and not read.lines:
                notes.append(f"the journal was not read at packing ({read.problem})")
            else:
                answered = True
                lines += read.lines
                notes.append(
                    f"the journal at packing: {len(read.lines)} line(s) about "
                    f"{port or device}"
                )
    else:
        notes.append("the journal was not read at packing (no drive named)")
    return (lines if answered else None), "; ".join(notes)


def gather_ungraded(
    records: RunRecords, named: Sequence[str] | None, until: datetime
) -> str:
    """``UNGRADED.txt``: read the run's sources, then render. Never raises."""
    try:
        start = None
        if records.started_at:
            try:
                parsed = datetime.fromisoformat(
                    records.started_at.replace("Z", "+00:00")
                )
                start = parsed.astimezone(UTC) if parsed.tzinfo is not None else None
            except ValueError:
                start = None
        app_log, app_note = _read_app_log(records.log_path, start)
        kernel, kernel_note = _read_kernel(records.run_dir, records.device, start)
        return ungraded_record.render(
            started_at=records.started_at,
            until=until.astimezone(UTC).isoformat(timespec="seconds"),
            ended_reason=records.ended_reason,
            steps=records.steps,
            app_log=app_log,
            app_log_note=app_note,
            kernel=kernel,
            kernel_note=kernel_note,
            rips_without_log=named,
        )
    except Exception as exc:  # noqa: BLE001 — a record for a bundle never raises
        log.exception("could not gather the record of what no step graded")
        return f"WHAT WENT WRONG THAT NO STEP GRADED: not determined ({exc!r}).\n"


def late_records(
    entries: Sequence[object],
    records: RunRecords,
    *,
    sources_head: str,
    album_dirs: Sequence[Path],
    extra_heads: Sequence[tuple[str, Path]] = (),
    dropped_by_scan: int | None = None,
    until: datetime,
) -> dict[str, str]:
    """Every late record, for either path: ``RIPLOGS.txt``, ``UNGRADED.txt``, the
    drive-speed chart (R315: the history this bundle carries, drawn; its numbers
    are the history file itself) and ``SOURCES.txt`` (``sources_head`` with the
    accounting at its foot).

    Runs inside ``build_bundle``, on the bundle's thread, once every file has
    been judged. Never raises.
    """
    # The chase re-reads counted once (R375), so both records name the same rips.
    heads = rip_log_tally.album_heads(album_dirs, extra_heads)
    chases = chase_log_tally.count(entries, heads)
    riplogs = rip_log_tally.tally_text(
        entries,
        album_dirs,
        records.rips,
        dropped_by_scan=dropped_by_scan,
        extra_heads=extra_heads,
        chases=chases,
    )
    named = rip_log_tally.every_rip_without_log(entries, heads, records.rips, chases)
    history = records.file_paths.get(HISTORY_FILE_NAME)
    probes, why = (
        drive_speed_chart.saved_probes(history.parent)
        if history is not None
        else ([], "no app log folder was named, so the history was not looked for")
    )
    late = {
        rip_log_tally.RECORD_NAME: riplogs,
        ungraded_record.RECORD_NAME: gather_ungraded(records, named, until),
        drive_speed_chart.CHART_FILE_NAME: drive_speed_chart.chart_svg(probes, why),
    }
    on_disk: dict[str, bool] = {}
    for name, path in records.file_paths.items():
        try:
            on_disk[name] = path.is_file()
        except OSError:
            continue  # unknown: the line says "on disk", the weaker claim
    sources = (
        sources_head.rstrip("\n")
        + "\n\n"
        + records_section(entries, records, late, on_disk)
    )
    return {SOURCES_NAME: sources, **late}
