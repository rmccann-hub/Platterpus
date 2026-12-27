# SPDX-License-Identifier: GPL-3.0-only
"""The log of problems: warnings, errors and crashes alone, kept in two places.

The owner, 2026-12-27: *"keep a log of application crashes and isues in the correct
standard location, and copy it to the other output folder, so we have both and the
downloads folder, if it gets deleted, doesnt lose it all"* (TASKS R462).

* **The standard place** is `paths.PROBLEM_LOG_PATH`, ``problems.txt`` in the folder
  the XDG Base Directory Specification gives to logs (``~/.local/state``). Nobody
  empties it by hand, so it survives an emptied Downloads folder.
* **The copy** is `paths.PROBLEM_LOG_COPY_PATH`, beside ``log.txt`` in the one folder
  of files Platterpus makes, where a person can find it and every bundle picks it up.

Each record at WARNING and above is written to both as it happens. When either file is
missing, at the start or while the app runs, it is made again from the other.

``log.txt`` still holds everything, these records too. This one is short enough to
read, and it reaches back much further, because the ordinary lines cannot push the
problems out of it.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Final

from platterpus.log_files import LogFile, bring_back

#: What counts as a problem.
LEVEL: Final[int] = logging.WARNING

#: One MiB is some seven thousand warnings. Four files at the most, in each place.
MAX_BYTES: Final[int] = 1_048_576
BACKUPS: Final[int] = 3

#: The specification asks for a missing folder to be made for its owner alone.
_FOLDER_MODE: Final[int] = 0o700


def _rotation(path: Path, number: int) -> Path:
    return path.with_name(f"{path.name}.{number}")


def restore_missing(standard: Path, copy: Path) -> list[str]:
    """Make whichever of the two is missing again from the other. Never raises.

    The rotated backups come with it, but only when the file itself was missing:
    that is what a deleted folder looks like. A backup removed on its own was removed
    on purpose, and would otherwise be back at every start.
    """
    done: list[str] = []
    for missing, source in ((copy, standard), (standard, copy)):
        if not bring_back(missing, source):
            continue
        for number in range(1, BACKUPS + 1):
            bring_back(_rotation(missing, number), _rotation(source, number))
        done.append(f"the problem log {missing} was missing; made again from {source}")
    return done


def open_logs(
    standard: Path, copy: Path, *, banner: str, formatter: logging.Formatter
) -> tuple[list[logging.Handler], list[str]]:
    """Both handlers, and what to say about them once there is a log to say it in.

    One that cannot be opened leaves the other: neither may keep the app from
    starting. **The copy is first in the list on purpose.** Each record goes to the
    handlers in order, so a copy that was deleted is made again from a file that does
    not hold the record yet, and the record is then in it once.
    """
    said = restore_missing(standard, copy)
    handlers: list[logging.Handler] = []
    for path, other, mode in ((copy, standard, 0o777), (standard, copy, _FOLDER_MODE)):
        try:
            handler = LogFile(
                path,
                banner=banner,
                max_bytes=MAX_BYTES,
                backups=BACKUPS,
                banner_first=False,
                restore_from=other,
                folder_mode=mode,
            )
        except OSError as exc:
            said.append(f"no problem log at {path}: it could not be opened ({exc})")
            continue
        handler.setLevel(LEVEL)
        handler.setFormatter(formatter)
        handlers.append(handler)
    return handlers, said
