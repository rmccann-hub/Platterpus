# SPDX-License-Identifier: GPL-3.0-only
"""Pack the tests that were cut short, the next time the app starts.

A test ends with one file to send, made when its last step is done or its Stop is
pressed. Closing the window in the middle, a crash or a power cut ended it with no
file, and the person was left with a folder (the owner's run of 2026-12-28, TASKS
R510: *"make sure bundles have everything they need, like logs and the conversation
text if automated"*). A closing window has a few seconds, and a crash has none, so the
packing is done at the next start, off the window's thread.

Which ones: the folders whose note (`session_marker`) says that the run began, that no
file was made and that no Platterpus is running it. A folder of an older version has no
note and is left as it is.

What goes in is what a finished test sends: the transcript as far as it got (the
runner writes it step by step), the screenshots, the logs, the settings and the text of
the rips. Never raises.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from platterpus import paths, session_marker
from platterpus.evidence_bundle import BundleResult, build_bundle
from platterpus.session_marker import Note

log = logging.getLogger(__name__)

#: A test that cannot be packed is tried at this many starts and then left alone.
MOST_TRIES: Final[int] = 3

#: The outcome and the facts that the file to send opens with. They say when the file
#: was made and leave how far the test got to the transcript: the packing can be cut
#: short after a test that did reach its end.
OUTCOME: Final[str] = "test packed at a later start"
_FACTS: Final[Mapping[str, str]] = {
    "run verdict": "not determined here: the transcript says how far the test got",
    "run ended": "before its file to send was made: a closed window, a crash or a "
    "power cut. The next start of Platterpus made this one from what was there",
}


@dataclass(frozen=True)
class Unfinished:
    """One run that began and has no file to send."""

    folder: Path
    note: Note


def find(output: Path) -> list[Unfinished]:
    """The runs in ``output`` to pack now, oldest first."""
    try:
        folders = sorted(p for p in paths.tests_dir(output).iterdir() if p.is_dir())
    except OSError:
        return []
    found: list[Unfinished] = []
    for folder in folders:
        note = session_marker.read(folder)
        if (
            note is not None
            and note.stamp
            and not note.packed
            and not note.over
            and note.tries < MOST_TRIES
            and not session_marker.is_running(folder)
        ):
            found.append(Unfinished(folder, note))
    return sorted(found, key=lambda run: run.note.started)


def pack(
    run: Unfinished,
    *,
    output: Path,
    texts: Mapping[str, str],
    music_folders: Sequence[Path] = (),
) -> BundleResult:
    """Make ``run``'s file to send, and say in its note that there is one.

    ``texts`` are the records only the app can make, such as the diagnostics.
    ``music_folders`` are where a script's own rips landed; a test of *Run tests…* has
    them in its folder.
    """
    session_marker.tried(run.folder)
    try:
        made = (
            _pack_session(run, output, texts)
            if run.note.session
            else _pack_script_run(run, output, texts, music_folders)
        )
    except Exception as exc:  # noqa: BLE001 — a start of the app must not fail on it
        log.exception("could not pack the unfinished test in %s", run.folder)
        return BundleResult(error=f"{type(exc).__name__}: {exc}")
    if made.path is not None and not made.error:
        session_marker.packed(run.folder, made.path.name)
        log.info("a test cut short is packed. SEND THIS ONE FILE: %s", made.path)
    else:
        log.warning("could not pack the test in %s: %s", run.folder, made.error)
    return made


def _pack_session(
    run: Unfinished, output: Path, texts: Mapping[str, str]
) -> BundleResult:
    from platterpus import test_session

    layout = test_session.session_in(
        run.folder, output=output, stamp=run.note.stamp, kind=run.note.kind
    )
    if not layout.transcript.exists() and (layout.run_dir / "transcript.txt").exists():
        text = (layout.run_dir / "transcript.txt").read_text("utf-8", errors="replace")
        layout.transcript.write_text(text, encoding="utf-8")
    records, dropped = test_session.session_diagnostics_records(
        [layout.rips], since=run.note.started
    )
    return test_session.finish_session(
        layout,
        sources=test_session.session_sources(
            layout, log_path=paths.LOG_PATH, extra=[paths.CONFIG_PATH, layout.run_dir]
        ),
        embedded_text=texts,
        outcome=OUTCOME,
        facts={**_FACTS, "run by": f"Platterpus {run.note.version}"},
        album_dirs=test_session.session_album_dirs(
            [layout.rips], since=run.note.started
        ),
        record_files=records,
        records_dropped=dropped,
    )


def _pack_script_run(
    run: Unfinished,
    output: Path,
    texts: Mapping[str, str],
    music_folders: Sequence[Path],
) -> BundleResult:
    from platterpus import diagnostics_record, run_bundle_records
    from platterpus.uiscript.scripted_rip_dirs import run_albums_and_records

    albums, records = run_albums_and_records(music_folders, run.note.started, set())
    without = run_bundle_records.without_run(texts, None)
    return build_bundle(
        dest_dir=paths.send_dir(output),
        kind=run.note.kind,
        stamp=run.note.stamp,
        app_version=run.note.version,
        outcome=OUTCOME,
        run_bundle=True,
        facts={**_FACTS, "run folder": str(run.folder)},
        log_dir=paths.LOG_DIR,
        extra_dirs={"scriptrun": run.folder},
        album_dirs=albums,
        files={
            **diagnostics_record.bundle_members(records),
            "config.toml": paths.CONFIG_PATH,
        },
        extra_text=dict(without.texts),
        late_text=lambda entries: run_bundle_records.late_records(
            entries,
            without,
            sources_head=run_bundle_records.script_run_sources_head(run.folder),
            album_dirs=albums,
            until=datetime.now(UTC),
        ),
    )
