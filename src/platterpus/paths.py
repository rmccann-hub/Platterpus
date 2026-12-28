"""Filesystem paths used across the GUI.

Single source of truth for user config, the one folder of files Platterpus
makes, and the paths the Distrobox container shares with the GUI. Honors
`XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_STATE_HOME` when set, falling back to
`~/.config`, `~/.local/share` and `~/.local/state` per the freedesktop.org Base
Directory spec.

One small file is read here, once: the desktop's ``user-dirs.dirs``, which says
where Downloads is (`user_dirs`). Nothing is ever written; every constant is just
a `pathlib.Path`. The modules that consume them (`config.py`,
`logging_setup.py`, `evidence_bundle.py`) are responsible for creating parent
directories on first write.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

from platterpus import user_dirs

# XDG base dirs with conventional fallbacks. We resolve once at import
# time; if the user's HOME or XDG_* changes mid-process, restart.
_XDG_CONFIG_HOME: Path = Path(
    os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
)
_XDG_DATA_HOME: Path = Path(
    os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
)
_XDG_STATE_HOME: Path = Path(
    os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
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
# JSON, not the hand-editable TOML config). Since 2026-11-13 it is also where a
# rip's read offset comes from: the selected drive's own record, decided by
# `offset_config.offset_for_drive` (PLANNING.md KDD-23, as amended).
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

# WHERE THE APP KEEPS WHAT IT NEEDS: its log, the log of problems, its small histories
# (drive speeds, setup runs, a run's section times), each drive's setup record and
# cyanrip's record of each rip. The state folder is the Base Directory Specification's
# own place for logs and history, and nobody empties it by hand (the owner, 2026-12-28:
# *"keep the master copy somewhere that makes sense near the app"*; TASKS R508,
# PLANNING.md KDD-54). Each run's own small file, where a crash writes its trace
# (`crash_trace.py`), is in it too.
STATE_DIR: Path = _XDG_STATE_HOME / APP_NAME
LOG_DIR: Path = STATE_DIR
LOG_PATH: Path = LOG_DIR / "log.txt"
# Warnings, errors and crashes alone (`problem_log.py`, TASKS R462).
PROBLEM_LOG_NAME: Final[str] = "problems.txt"
PROBLEM_LOG_PATH: Path = LOG_DIR / PROBLEM_LOG_NAME

# THE ONE FOLDER OF FILES PLATTERPUS MAKES FOR A PERSON (the owner, 2026-12-26:
# *"bundles, logs, etc, should all be in 1 location"*; TASKS R442, PLANNING.md KDD-54).
# The files to send, every test run and copies of the logs are in here and nowhere
# else, so there is one place to look, one place to clean (Tools → Clean up old files…)
# and one place the cyanrip fork's own tools write to as well. **Output only**: the app
# never needs anything in it, so all of it can be deleted at any time (TASKS R508).
#
# Why Downloads: it is visible in every file manager and in every "attach a file"
# window, and it is where people expect files that come and go. ASCII letters, digits
# and one hyphen, so the path can be typed.
#
# **What is NOT here, on purpose** (the owner, 2026-12-26): the settings, the app,
# its dependencies and the music, each in its usual place or the one the person chose.
DOWNLOADS_DIR: Path = user_dirs.downloads_folder(_XDG_CONFIG_HOME, Path.home())
OUTPUT_DIR_NAME: Final[str] = "output-platterpus"
OUTPUT_DIR: Path = DOWNLOADS_DIR / OUTPUT_DIR_NAME

#: How the folder is written in help and other prose, where no real path is at hand.
#: A window that names it shows the real path instead.
OUTPUT_DIR_DISPLAY: Final[str] = f"~/Downloads/{OUTPUT_DIR_NAME}"

# The copies of the logs and histories in it (`log_copies.py`). 0.7.143 kept the
# masters here; the first start of a later version takes them back.
LOG_COPIES_DIR_NAME: Final[str] = "logs"
LOG_COPIES_DIR: Path = OUTPUT_DIR / LOG_COPIES_DIR_NAME

# Where versions before 0.7.143 kept the log. `old_places` moves its files at the first
# start; the clean-up window and the uninstaller remove what is left.
OLD_LOG_DIR: Path = _XDG_DATA_HOME / APP_NAME
OLD_RIG_DIR_NAME: Final[str] = "platterpus-rig"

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
# answer whichever test, rip or route made it. "bundles" is the glossary's own word
# for what is in it (test bundle, report bundle).
SEND_DIR_NAME: Final[str] = "bundles"

# Beside it, one folder per test run: the run's rips, transcript and screenshots.
TESTS_DIR_NAME: Final[str] = "tests"


def send_dir(output: Path) -> Path:
    """The folder of files to send, in the one folder ``output``. PURE.

    A function of ``output`` so a test can point it at a temporary folder; the app
    uses :data:`SEND_DIR`, which is this for the real one.
    """
    return output / SEND_DIR_NAME


def tests_dir(output: Path) -> Path:
    """The folder of test runs, in the one folder ``output``. PURE."""
    return output / TESTS_DIR_NAME


# The folders themselves, for this user. Read once at import, like every path here.
SEND_DIR: Path = send_dir(OUTPUT_DIR)
TESTS_DIR: Path = tests_dir(OUTPUT_DIR)
