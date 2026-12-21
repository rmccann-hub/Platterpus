"""Text a person copies to paste in public, redacted the way the report bundle is.

**Why this exists (TASKS R405, ``PLANNING.md`` KDD-53, the audit of 2026-12-21).**
Every error box ends on ``help_content.REPORT_NEXT_STEP``: *choose Help → Report a
problem → Copy diagnostics, then open an issue … and paste what was copied*. The
issue tracker is public. The report bundle replaced home folders, hostnames and the
owner's names before it was written (``export_redaction``, ``export_identity``);
the copied diagnostics replaced nothing: the audit's test text, built with
``/home/alice`` in its argv, details and paths, put 751 copies of it on the
clipboard, and with it the user name.

**One replacement, not a second one.** This calls
:func:`platterpus.export_redaction.redact_all` with this machine's homes
(:func:`~platterpus.export_redaction.this_machines_homes`), its hostname
(:func:`~platterpus.export_identity.this_machines_hostnames`) and the names list
kept outside the repository (:func:`~platterpus.export_identity.local_names`), the
same three the bundle uses, so the two cannot disagree about what is private.
Home folders become ``~``, hostnames ``host``, names ``the owner``, each counted.
A drive's serial number becomes ``*`` of the same length (TASKS R407, the owner's
word of 2026-12-21), the ones a GET CONFIGURATION reply in the text declares and
this machine's drive profiles hold, as the bundle does (``drive_serial``).

**Said, not implied.** :func:`privacy_lines` states what was replaced and how many,
and that names were not checked when there is no list: *not checked* and *none
found* are different claims (``export_identity``).

**Which failure the safe direction avoids.** The protected thing is the person's
privacy in a public paste. Redaction is pure and cannot fail by construction; if
it ever did, the text is returned unreplaced with a section saying so, rather
than withheld, because a diagnostics view that shows nothing is the failure this
whole subsystem exists to end, and a reader warned at the top can still decide
what to paste. Never raises. Qt-free.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus.drive_serial import this_machines_drive_serials
from platterpus.export_identity import (
    local_names,
    names_status,
    this_machines_hostnames,
)
from platterpus.export_redaction import redact_all, this_machines_homes

log = logging.getLogger(__name__)

#: The heading of the section that says what was replaced.
PRIVACY_HEADING: Final[str] = "--- Before you paste this ---"


@dataclass(frozen=True)
class PasteText:
    """What :func:`redact_for_paste` did to one text."""

    text: str
    homes: int = 0
    hosts: int = 0
    names: int = 0
    #: False when there is no names list outside the repository to check against.
    names_checked: bool = False
    #: False only when redaction itself failed and ``text`` is unreplaced.
    redacted: bool = True
    #: Drive serial numbers masked with ``*`` (R407).
    serials: int = 0


def redact_for_paste(
    text: str,
    *,
    homes: Sequence[str] | None = None,
    hosts: Sequence[str] | None = None,
    names_list: Path | None = None,
    serials: Sequence[str] | None = None,
) -> PasteText:
    """``text`` with home folders, hostnames, names and drive serials replaced.

    ``homes``, ``hosts`` and ``serials`` default to this machine's, and
    ``names_list`` to the list outside the repository, exactly as
    ``evidence_bundle.build_bundle`` reads them; a test passes its own so it never
    depends on the machine running it.
    """
    try:
        names = local_names(names_list)
        done = redact_all(
            text,
            homes=this_machines_homes() if homes is None else list(homes),
            hosts=this_machines_hostnames() if hosts is None else list(hosts),
            names=names,
            serials=this_machines_drive_serials() if serials is None else serials,
        )
        return PasteText(
            done.text,
            done.homes,
            done.hosts,
            done.names,
            names is not None,
            serials=done.serials,
        )
    except Exception:  # noqa: BLE001 — a diagnostics view must still open
        log.exception("could not replace home folders and host names for a paste")
        return PasteText(text, redacted=False)


def privacy_lines(done: PasteText) -> list[str]:
    """The section saying what was replaced, for the end of the pasted text."""
    if not done.redacted:
        return [
            "",
            PRIVACY_HEADING,
            "⚠ Home folders, this computer's name and drive serial numbers could "
            "NOT be replaced in this text (the replacement failed; the app log "
            "says why). Read it before you paste it anywhere public.",
        ]
    return [
        "",
        PRIVACY_HEADING,
        "Replaced the way the report bundle replaces them: "
        f"{done.homes} home-folder path(s) with ~, "
        f"{done.hosts} mention(s) of this computer's name with `host`, "
        f"{done.serials} drive serial number(s) with *, and "
        f"{names_status(None if not done.names_checked else (), done.names)}.",
    ]
