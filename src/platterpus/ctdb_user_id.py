# SPDX-License-Identifier: GPL-3.0-only
"""The random ID a CTDB submission carries: made once per install, never from the machine.

**Why (TASKS R43, the owner's answer of 2026-12-16, *"Random, made once per install
(Recommended)"*).** CTDB stores, with every submission, the sender's IP address, a
user ID and the drive's name (the server's ``submit2.php:100-107``), and refuses a
second submission of one entry by the same user ID with the same drive
(``:175-177``). CUETools makes that ID by hashing the machine's own identifiers:
its name, and on .NET 4.7 the processor ID and the motherboard's serial number
(``gchudov/cuetools.net@f2ec33486c23:CUETools.CTDB/CUEToolsDB.cs:282-308``). We do
not: an ID derived from the machine is the machine, to anyone who can reproduce
the hash. Ours is 32 random bytes from the operating system's secure source
(``secrets.token_urlsafe``), written once to :data:`platterpus.paths.
CTDB_USER_ID_PATH`, and read back every time after, so the server's same-user
rule still works across rips. Its shape, 43 characters of base64url without
padding, is the shape of CUETools' own newer ID (a SHA-256 in base64url), so the
server sees nothing unusual.

**What is validated, and where.** :func:`valid_user_id` is the one predicate, pure;
a stored value that fails it is never sent. A file that holds anything else is kept
beside as ``ctdb_user_id.bad`` and a new ID made, logged at WARNING: the old value
was not an ID, so there is nothing of the person's to keep.

I/O only in :func:`load_or_create`, which reads :data:`paths.CTDB_USER_ID_PATH`
when CALLED, not at import (the test suite redirects it per test, as it does the
drive-profile ledger). Called on a worker thread, never the GUI thread. Never
raises: a folder that cannot be written gives no ID and the reason, and a
submission without an ID is not built.
"""

from __future__ import annotations

import logging
import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus import paths

log = logging.getLogger(__name__)

#: 43 base64url characters: 32 random bytes, no padding (``token_urlsafe(32)``).
USER_ID_LENGTH: Final[int] = 43
_USER_ID: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)


def valid_user_id(value: object) -> bool:
    """True for exactly 43 base64url characters, the only ID ever sent. Pure."""
    return isinstance(value, str) and _USER_ID.fullmatch(value) is not None


def new_user_id() -> str:
    """A fresh random ID: 32 bytes from the OS's secure source. Nothing of the machine."""
    return secrets.token_urlsafe(32)


@dataclass(frozen=True)
class UserId:
    """The install's ID, or why there is none. ``created`` says this call made it."""

    value: str | None
    created: bool = False
    problem: str = ""


def load_or_create(path: Path | None = None) -> UserId:
    """The install's ID, made and stored the first time it is asked for.

    ``path`` defaults to :data:`paths.CTDB_USER_ID_PATH`, read at call time. A new
    file is created exclusively, readable by its owner only, so two callers at
    once cannot each store a different ID. Never raises.
    """
    target = path if path is not None else paths.CTDB_USER_ID_PATH
    try:
        text = target.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        text = None
    except UnicodeDecodeError:
        text = ""  # bytes that are not text are not an ID: kept aside below
    except OSError as exc:
        # Unreadable is not invalid: a file we cannot read may hold the real ID,
        # so it is never replaced; no ID, and the reason, until it can be read.
        log.warning("the CTDB user ID at %s could not be read (%s)", target, exc)
        return UserId(None, problem=f"the stored ID could not be read ({exc})")
    if text is not None and valid_user_id(text):
        return UserId(text)
    if text is not None:
        log.warning(
            "the CTDB user ID at %s is not a valid ID; making a new one", target
        )
        try:
            target.replace(target.with_name(target.name + ".bad"))
        except OSError as exc:
            return UserId(
                None,
                problem=f"the stored ID is not valid and could not be moved aside ({exc})",
            )
    value = new_user_id()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as handle:
            handle.write(value + "\n")
    except FileExistsError:
        # Another caller made it between our read and our create: use theirs.
        return (
            load_or_create(target)
            if target.exists()
            else UserId(None, problem="the ID file vanished")
        )
    except OSError as exc:
        return UserId(None, problem=f"the ID could not be stored at {target} ({exc})")
    log.info("made this install's random CTDB user ID at %s", target)
    return UserId(value, created=True)
