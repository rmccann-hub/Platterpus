# SPDX-License-Identifier: GPL-3.0-only
"""Where the desktop says a person's own folders are (Desktop, Downloads).

A desktop names these folders in one small file, ``user-dirs.dirs``, and they can
be called anything: a German one has ``Schreibtisch``, and Downloads can sit on
another disk. ``xdg-user-dir`` reads that file; so does this, so that no program
has to be run for it.

Split out of ``deps/user_locations.py`` on 2026-12-26, when `paths` began to ask
where Downloads is (TASKS R442). It imports nothing of ours, so `paths` can.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Final

#: The file, inside ``$XDG_CONFIG_HOME``.
USER_DIRS_FILE: Final[str] = "user-dirs.dirs"

#: One ``XDG_<NAME>_DIR="value"`` line of it.
_FOLDER_LINE: Final[re.Pattern[str]] = re.compile(
    r'^[^\S\n]*XDG_(?P<name>[A-Z]+)_DIR\s*=\s*"(?P<value>[^"\n]*)"\s*$', re.MULTILINE
)


def read_user_dirs(config_home: Path) -> str:
    """The text of ``user-dirs.dirs``, or ``""``. Never raises."""
    try:
        return (config_home / USER_DIRS_FILE).read_text(
            encoding="utf-8", errors="replace"
        )
    except OSError:
        return ""


def folder_from_user_dirs(text: str, name: str, home: Path, default: str) -> Path:
    """The folder ``user-dirs.dirs`` calls ``name``, or ``home/default``. Pure.

    ``name`` is the middle of the line's key: ``DESKTOP``, ``DOWNLOAD``. A value
    that is not under ``$HOME`` or ``/`` is ignored, as ``xdg-user-dir`` ignores
    it. So is plain ``"$HOME/"``, which is how the file says a folder is switched
    off: files meant for Downloads must not land loose in the home folder.
    """
    for match in _FOLDER_LINE.finditer(text):
        if match["name"] != name:
            continue
        value = match["value"]
        if value.startswith("$HOME/") and value.strip("/") != "$HOME":
            return home / value.removeprefix("$HOME/").strip("/")
        if value.startswith("/") and value.strip("/"):
            return Path(value)
    return home / default


def downloads_folder(config_home: Path, home: Path) -> Path:
    """This person's Downloads folder, or home when it cannot be one. Never raises.

    A folder not made yet is still the answer (it is made when something is
    written). One that exists and is NOT a folder is not: a plain file with that
    name, or a link to a disk that is not plugged in. Nothing could be written
    there, the app's own log first of all.
    """
    folder = folder_from_user_dirs(
        read_user_dirs(config_home), "DOWNLOAD", home, "Downloads"
    )
    if os.path.lexists(folder) and not folder.is_dir():
        return home
    return folder
