"""Filesystem paths used across the GUI.

Single source of truth for user config, user log, and the paths the
Distrobox container shares with the GUI. Honors `XDG_CONFIG_HOME` and
`XDG_DATA_HOME` when set, falling back to `~/.config` and
`~/.local/share` per the freedesktop.org Base Directory spec.

No I/O happens here — every constant is just a `pathlib.Path`, and `send_dir`
only builds one. The modules that consume these constants (`config.py`,
`logging_setup.py`, `evidence_bundle.py`) are responsible for creating parent
directories on first write.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

# XDG base dirs with conventional fallbacks. We resolve once at import
# time; if the user's HOME or XDG_* changes mid-process, restart.
_XDG_CONFIG_HOME: Path = Path(
    os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
)
_XDG_DATA_HOME: Path = Path(
    os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
)

# Application slot under each XDG base dir (config/cache/log dir name + the
# CLI/console-script name). Lower-case, hyphen-free slug.
APP_NAME: str = "platterpus"

# Reverse-DNS freedesktop application id — used for the .desktop filename, the
# AppStream metainfo <id>, and the bundled icon name. The hyphen in the GitHub
# handle (rmccann-hub) becomes an underscore because app-id components can't
# contain hyphens. Distinct from APP_NAME (which is the CLI/config slug).
APP_ID: str = "io.github.rmccann_hub.Platterpus"

# What Platterpus is, in one line: `platterpus --help`, the menu entry's
# Comment (all four .desktop files we write or ship), the AppStream <summary>
# and `pyproject.toml`'s description all say exactly this, and
# `tests/test_build_harness.py` holds every copy outside Python equal to it.
# Short on purpose: AppStream asks for a summary under about 35 characters
# (Flathub's quality guidelines call 10 to 25 ideal), so the nine output
# formats are in the long descriptions, not here. Until 2026-12-21 it named
# four of them, "(FLAC, WAV, WavPack, MP3)", which went stale as five more
# were added (TASKS R399).
APP_SUMMARY: str = "Rip and verify audio CDs"

# Where our own settings live.
CONFIG_DIR: Path = _XDG_CONFIG_HOME / APP_NAME
CONFIG_PATH: Path = CONFIG_DIR / "config.toml"

# Per-drive profile ledger (drive_profiles.py): a machine-managed record of the
# stable hardware fingerprint + the provenance/confidence of each drive's
# learned read offset and cache behaviour. Deliberately a SEPARATE file from
# config.toml — it's a keyed collection of hardware facts with a different
# lifecycle than the user's flat preferences, and it is never hand-edited (so
# JSON, not the hand-editable TOML config). It is a TRUST LEDGER only: it never
# decides which offset a rip uses — the config's read offset, passed to cyanrip
# as `-s`, stays the only authority (PLANNING.md KDD-23).
DRIVE_PROFILES_PATH: Path = CONFIG_DIR / "drive_profiles.json"

# The random ID a CTDB submission carries (TASKS R43, the owner's answer of
# 2026-12-16: "Random, made once per install"). Its own file, made once by
# `ctdb_user_id.load_or_create`; never derived from the machine. Inside the config
# folder, so the uninstaller's settings entry removes it with config.toml.
CTDB_USER_ID_PATH: Path = CONFIG_DIR / "ctdb_user_id"

# Where rips go when the settings name no folder (`config.Config.output_dir`'s
# default). Here rather than in `config` so the command-line uninstaller can read
# it without the TOML writer `config` imports.
DEFAULT_OUTPUT_DIR: Path = Path.home() / "Music" / "rips"

# Where our log file lives (rotated by logging_setup.py).
LOG_DIR: Path = _XDG_DATA_HOME / APP_NAME
LOG_PATH: Path = LOG_DIR / "log.txt"

# LEFTOVERS FROM OLDER VERSIONS, named for what they are rather than for the
# program that made them. Before cyanrip became the only ripper (KDD-18,
# 2026-06-30) Platterpus drove another one, which kept a config folder here and
# was exported to ~/.local/bin under its own name. Nothing reads or writes
# either any more; the uninstaller removes them if they are still on disk. The
# paths are the real names on disk, so they are spelled exactly.
LEGACY_RIPPER_CONFIG_DIR: Path = _XDG_CONFIG_HOME / "whipper"
LEGACY_RIPPER_WRAPPER_PATH: Path = Path.home() / ".local" / "bin" / "whipper"

# Default location of the host-exported cyanrip binary (the sole backend,
# KDD-18): the host-setup wizard runs `distrobox-export` inside the `ripping`
# container, which drops a wrapper here.
CYANRIP_BINARY_DEFAULT: Path = Path.home() / ".local" / "bin" / "cyanrip"

# Default location of the host-exported `flac` decoder. The setup wizard
# installs the `flac` package in the container (for metaflac too) and is
# supposed to export this so `flac --test` can verify rips that the backend
# didn't self-verify (cyanrip) and the CTDB audio cross-check can decode.
# Same `distrobox-export` route as cyanrip.
FLAC_BINARY_DEFAULT: Path = Path.home() / ".local" / "bin" / "flac"

# Default location of the host-exported `cd-paranoia` binary (libcdio's, NOT
# Xiph's cdparanoia — it shares the libcdio-paranoia engine cyanrip reads with,
# so its cache self-test speaks for cyanrip's own reads). Used only by the
# optional cache-defeat probe (`cd-paranoia -A`, KDD-25/KDD-29): it measures
# whether this drive returns cached audio on a re-read, so the EAC-layout log's
# "Defeat audio cache" line can carry a *measured* Yes/No instead of "(unknown)".
# Same `distrobox-export` route as cyanrip/flac — it touches the drive, so it
# runs inside the `ripping` container against the mapped device (Critical Rule #3).
CDPARANOIA_BINARY_DEFAULT: Path = Path.home() / ".local" / "bin" / "cd-paranoia"

# THE ONE FOLDER OF FILES TO SEND (the owner, 2026-12-05: *"make it so
# everything, all logs and files are all in the same locatoin to get here, i dont
# want to need to look around"*; TASKS R270). Every test bundle and every report
# bundle is written HERE and nowhere else, so "where is the file to send?" has one
# answer whichever test, rip or route made it.
#
# Why this folder:
# * It is inside `~/platterpus-rig/`, the one folder of ours in the home folder
#   (the owner, 2026-09-11: "stop polluting my home directory"), beside the test
#   sessions' working folders, so everything a test leaves is under one parent.
# * No part of it is hidden: a file manager shows it without "show hidden files",
#   which `~/.local/share/...` (where report bundles used to go) is not.
# * ASCII letters only, no spaces, so it can be typed and pasted safely (CLAUDE.md,
#   "Artifact filenames that cross machines"); "bundles" is the glossary's own word
#   for what is in it (test bundle, report bundle).
#
# `RIG_PARENT_NAME` lives here too, because the folder is defined against it;
# `test_session.RIG_PARENT_NAME` is this constant.
RIG_PARENT_NAME: Final[str] = "platterpus-rig"
SEND_DIR_NAME: Final[str] = "bundles"


def send_dir(home: Path) -> Path:
    """The folder of files to send, under ``home``. PURE: no disk access.

    A function of ``home`` so a test can point it at a temporary folder; the app
    uses :data:`SEND_DIR`, which is this for the real home folder.
    """
    return home / RIG_PARENT_NAME / SEND_DIR_NAME


# The folder itself, for this user. Read once at import, like every path here.
SEND_DIR: Path = send_dir(Path.home())
