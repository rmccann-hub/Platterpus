# SPDX-License-Identifier: GPL-3.0-only
"""The log of problems: warnings, errors and crashes alone.

The owner, 2026-12-27: *"keep a log of application crashes and isues in the correct
standard location, and copy it to the other output folder, so we have both and the
downloads folder, if it gets deleted, doesnt lose it all"* (TASKS R462).

It is `paths.PROBLEM_LOG_PATH`, ``problems.txt`` in the folder the XDG Base Directory
Specification gives to logs, beside ``log.txt``. `log_copies` puts a copy of both in the
one folder of files Platterpus makes, and takes them back from there when the originals
are gone (TASKS R508). Until then this module wrote each record to both places itself.

``log.txt`` still holds everything, these records too. This one is short enough to
read, and it reaches back much further, because the ordinary lines cannot push the
problems out of it.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Final

from platterpus.log_files import FOLDER_MODE, LogFile

#: What counts as a problem.
LEVEL: Final[int] = logging.WARNING

#: One MiB is some seven thousand warnings. Four files at the most.
MAX_BYTES: Final[int] = 1_048_576
BACKUPS: Final[int] = 3


def open_log(
    path: Path, copy: Path, *, banner: str, formatter: logging.Formatter
) -> tuple[logging.Handler | None, str]:
    """The handler, and what to say once there is a log to say it in.

    ``None`` when it cannot be opened: that must not keep the app from starting.
    ``copy`` is where its contents come back from if it is deleted while in use.
    """
    try:
        handler = LogFile(
            path,
            banner=banner,
            max_bytes=MAX_BYTES,
            backups=BACKUPS,
            banner_first=False,
            restore_from=copy,
            folder_mode=FOLDER_MODE,
        )
    except OSError as exc:
        return None, f"no problem log at {path}: it could not be opened ({exc})"
    handler.setLevel(LEVEL)
    handler.setFormatter(formatter)
    return handler, ""
