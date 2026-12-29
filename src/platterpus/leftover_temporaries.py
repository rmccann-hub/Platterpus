# SPDX-License-Identifier: GPL-3.0-only
"""Remove our own half-made files from an album's folder.

A copy is written under a temporary name and then given its own (``sibling_names``), and
whoever made the temporary removes it when the work fails. Nobody does when the app is
killed or the power goes, so they are looked for once more when the next rip into that
folder has ended (TASKS R522).

**Only names that no one else uses, and only old ones.** The endings are ours alone. A
file changed in the last :data:`OLD_AFTER_S` seconds is left, because two rips can go
into one folder (a set of discs) and the first one's copies may still be being made:
``ffmpeg`` writes all the time, so a file at rest that long is nobody's.
"""

from __future__ import annotations

import logging
import os
import stat
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Final

from platterpus import sibling_names

log = logging.getLogger(__name__)

#: How long a temporary must have been left alone before it is taken for a leftover.
OLD_AFTER_S: Final[float] = 600.0

#: The endings of files that hold nothing the album does not. A CTDB repair's candidate
#: and the original it kept are not here: the repair looks after its own.
_ENDINGS: Final[tuple[str, ...]] = (
    sibling_names.TRANSCODE_TEMP_SUFFIX,
    sibling_names.REPLAYGAIN_TEMP_SUFFIX,
    sibling_names.LYRICS_TEMP_SUFFIX,
    sibling_names.REFIX_TEMP_SUFFIX,
)


def remove_from(folders: Iterable[Path], now: float | None = None) -> tuple[Path, ...]:
    """Remove the leftovers directly in each of ``folders``; what was removed.

    Never raises: a folder that cannot be read or a file that will not go is logged and
    left. ``now`` is for tests.
    """
    moment = time.time() if now is None else now
    removed: list[Path] = []
    for folder in sorted(set(folders)):
        try:
            with os.scandir(folder) as entries:
                found = [e for e in entries if e.name.endswith(_ENDINGS)]
        except OSError as exc:
            log.info("could not look for leftovers in %s: %s", folder, exc)
            continue
        for entry in found:
            path = Path(entry.path)
            try:
                facts = entry.stat(follow_symlinks=False)
                if not stat.S_ISREG(facts.st_mode):
                    continue  # a link or a folder of that name is not one of ours
                # `st_ctime`, which no one can set: a re-read track is copied with its
                # first file's date, and so is born looking old.
                if moment - max(facts.st_mtime, facts.st_ctime) < OLD_AFTER_S:
                    continue
                path.unlink()
            except OSError as exc:
                log.warning("could not remove the leftover %s: %s", path, exc)
                continue
            log.info("removed a half-made file an earlier run left: %s", path)
            removed.append(path)
    return tuple(removed)


def remove_beside(files: Iterable[Path]) -> tuple[Path, ...]:
    """:func:`remove_from`, for the folders these files are in."""
    return remove_from(path.parent for path in files)


__all__ = ["OLD_AFTER_S", "remove_beside", "remove_from"]
