# SPDX-License-Identifier: GPL-3.0-only
"""Move cyanrip's loose records out of the music folder, once a rip is done with them.

cyanrip writes one ``cyanrip-diagnostics-<UTC stamp>.json`` per pass in the folder it
runs in, which is the top of the music folder (`diagnostics_record` says why). The
rip's report holds them whole since schema 49 and its report bundle carries copies,
so after the bundle is written nothing reads the loose files again. They stayed in
the music folder for good, a few more with every rip.

They now go to :data:`RIP_RECORDS_DIR` in the one folder of files Platterpus makes
(the owner, 2026-12-26: *"bundles, logs, etc, should all be in 1 location"*, TASKS
R442). **Moved and not deleted**: if a report could not embed one, the loose file is
the only copy. *Clean up old files* clears old ones.

**Not while a test or a script runs.** Those find the records on the disc of the rips
folder when they pack their own bundle; the caller asks, on the GUI thread, before it
hands the list over.

Never raises, and never overwrites: a rip that succeeded must not fail over tidying.
"""

from __future__ import annotations

import logging
import os
import shutil
from collections.abc import Iterable
from pathlib import Path
from typing import Final

from platterpus import paths

log = logging.getLogger(__name__)

#: Where they go, inside the log folder.
RIP_RECORDS_DIR_NAME: Final[str] = "riprecords"


def rip_records_dir() -> Path:
    """The folder, read at call time so a test that moves ``LOG_DIR`` is obeyed."""
    return paths.LOG_DIR / RIP_RECORDS_DIR_NAME


def file_away(records: Iterable[Path], folder: Path | None = None) -> list[Path]:
    """Move each record into ``folder``; the new paths. Never raises."""
    folder = rip_records_dir() if folder is None else folder
    filed: list[Path] = []
    for record in records:
        target = folder / record.name
        try:
            if not record.is_file():
                continue
            if os.path.lexists(target):
                log.info("%s is already in %s; left where it is", record, folder)
                continue
            folder.mkdir(parents=True, exist_ok=True)
            shutil.move(record, target)
        except OSError as exc:
            log.warning("could not move cyanrip's record %s: %s", record, exc)
            continue
        filed.append(target)
    if filed:
        log.info("moved %d cyanrip record(s) to %s", len(filed), folder)
    return filed
