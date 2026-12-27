"""Where this user's folders are, and which one holds the music.

Split out of ``deps/install_footprint.py`` so the list of what Platterpus
creates stays one readable list. Everything here is pure except two small
reads the caller asks for: ``user-dirs.dirs`` (what the desktop calls its Desktop
and Downloads folders, `user_dirs`) and ``config.toml``'s ``output_dir`` (the
music folder, which nothing may remove).
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from platterpus import user_dirs
from platterpus.paths import APP_NAME, DEFAULT_OUTPUT_DIR


@dataclass(frozen=True)
class Locations:
    """Where this user's folders are. Built once from the environment."""

    home: Path
    config_home: Path
    data_home: Path
    state_home: Path
    desktop_folder: Path
    downloads_folder: Path

    @classmethod
    def from_environment(
        cls, env: Mapping[str, str] | None = None, home: Path | None = None
    ) -> Locations:
        """The real locations, honouring ``XDG_*`` and the desktop's folder names."""
        env = os.environ if env is None else env
        home = Path.home() if home is None else home
        config_home = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
        data_home = Path(env.get("XDG_DATA_HOME") or home / ".local" / "share")
        state_home = Path(env.get("XDG_STATE_HOME") or home / ".local" / "state")
        names = user_dirs.read_user_dirs(config_home)
        return cls(
            home,
            config_home,
            data_home,
            state_home,
            desktop_folder_from_user_dirs(names, home),
            user_dirs.downloads_folder(config_home, home),
        )


def desktop_folder_from_user_dirs(text: str, home: Path) -> Path:
    """The Desktop folder named in ``user-dirs.dirs``, or ``home/Desktop``.

    A German desktop's ``"$HOME/Schreibtisch"`` is where the shortcut was put,
    and plain ``~/Desktop`` would miss it.
    """
    return user_dirs.folder_from_user_dirs(text, "DESKTOP", home, "Desktop")


def rips_setting(config_path: Path) -> str:
    """The rips folder the settings name (``output_dir``), as written.

    Read with ``tomllib`` alone, so the command-line uninstaller needs nothing
    else. A missing or unreadable file means the default folder, which is where
    rips go when nothing was ever set.
    """
    try:
        with config_path.open("rb") as handle:
            value = tomllib.load(handle).get("output_dir")
    except (OSError, tomllib.TOMLDecodeError):
        value = None
    return value if isinstance(value, str) else str(DEFAULT_OUTPUT_DIR)


def music_folder(raw: str) -> Path | None:
    """The folder the settings keep the music in, or ``None`` when they name none.

    **Read so that it is never removed** (the owner, 2026-12-26: *"music files
    should not be removed by an uninstall or cleanup"*, TASKS R445). Until then the
    uninstaller offered to delete it. Now nothing does, and a folder that is this
    one, or holds it, is left in place whole (:func:`would_take_music`).
    """
    text = raw.strip()
    if not text:
        return None
    path = Path(text).expanduser()
    return Path(os.path.normpath(path)) if path.is_absolute() else None


def would_take_music(path: Path, music: Path | None) -> bool:
    """Whether removing ``path`` would remove the music folder, or part of it.

    True for the folder itself, for any folder that contains it, and for a folder
    inside it. Links are followed on both sides, so a folder reached by two names
    is one folder.
    """
    if music is None:
        return False
    ours = Path(os.path.realpath(path))
    theirs = Path(os.path.realpath(music))
    return theirs.is_relative_to(ours) or ours.is_relative_to(theirs)


def dev_checkout_venv(prefix: Path) -> Path | None:
    """The ``.venv`` this process runs from, when it is a source checkout's.

    ``prefix`` is ``sys.prefix``. Only a ``.venv`` beside a ``pyproject.toml``
    and ``src/platterpus`` counts, so a pipx or system install never does.
    """
    if prefix.name != ".venv":
        return None
    root = prefix.parent
    if (root / "pyproject.toml").is_file() and (root / "src" / APP_NAME).is_dir():
        return prefix
    return None
