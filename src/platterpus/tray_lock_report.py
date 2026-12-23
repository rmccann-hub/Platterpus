# SPDX-License-Identifier: GPL-3.0-only
"""The report's ``rip.tray_lock`` and ``rip.lock_at_exit``: was the tray held shut?

**Why it is in the report (our R223, EAC's tray lock; our round 44 lap 4 S10).**
Every app rip asks cyanrip ``.37`` for ``--lock-tray``
(``adapters/drive_flags_args.py``), and cyanrip says in its log header whether the
drive held it (``Tray lock:``, read by ``parsers/cyanrip_run_notes.py``). The
report carries that row, so "was the tray locked?" is answered from the record of
the rip, not from what we asked for.

**A refusal is a measurement, never a failure.** The lock keeps the tray from
being opened mid-read; it changes nothing about how a sector is read. So a drive
that refuses it (sense data, a libcdio message, or a disc image, which has no
tray) is said as information (issue ``tray_lock_not_held``), in the drive's own
words, and the rip's verdict is untouched. No row at all (an older build, or a rip
that did not ask) is ``not_present``: nothing was asked, which is not "not held".

**And at the end (``.40``, the fork's round 47 lap 1 S5): ``rip.lock_at_exit``.**
``Tray lock:`` is the lock as cyanrip took it; on 2026-12-19 the drive's own button
opened the tray under a held one. From ``.40`` the log also says what the DRIVE's
lock state read just before cyanrip let its lock go (``Lock at exit:``). It is the
drive's state, not whose lock it is: a host that locks the tray itself reads held
too. ``not_held`` is information (issue ``lock_not_held_at_exit``): something let
the lock go during the run, which does not say the tray moved, or by whose hand.

Pure, Qt-free, never raises: ``tests/test_tray_lock_report.py``.
"""

from __future__ import annotations

from typing import Final, TypedDict

from platterpus.parsers.cyanrip_run_notes import (
    LOCK_AT_EXIT_HELD,
    LOCK_AT_EXIT_NOT_HELD,
    LOCK_AT_EXIT_NOT_PRESENT,
    LOCK_AT_EXIT_NOT_READ,
    LOCK_AT_EXIT_STATES,
    LOCK_AT_EXIT_UNRECOGNISED,
    TRAY_LOCK_HELD,
    TRAY_LOCK_NOT_HELD,
    TRAY_LOCK_NOT_PRESENT,
    TRAY_LOCK_STATES,
    TRAY_LOCK_UNRECOGNISED,
)

#: The issue code for a lock the drive did not hold, or a row we could not read.
TRAY_LOCK_NOT_HELD_ISSUE: Final[str] = "tray_lock_not_held"
#: The issue code for a lock the drive no longer held at the end, or a row we
#: could not read.
LOCK_NOT_HELD_AT_EXIT_ISSUE: Final[str] = "lock_not_held_at_exit"


class LockAtExitBlock(TypedDict):
    """``rip.lock_at_exit`` (schema v58, an addition)."""

    #: ``held``, ``not_held``, ``not_read``, ``unrecognised`` or ``not_present``
    #: (``cyanrip_run_notes.LOCK_AT_EXIT_STATES``).
    state: str
    #: cyanrip's reason for ``not read``, or the unrecognised value; else null.
    reason: str | None
    #: One plain sentence saying what the row means.
    sentence: str


class TrayLockBlock(TypedDict):
    """``rip.tray_lock`` (schema v49, an addition)."""

    #: ``held``, ``not_held``, ``unrecognised`` or ``not_present``
    #: (``cyanrip_run_notes.TRAY_LOCK_STATES``).
    state: str
    #: cyanrip's reason after ``not held:``, or the unrecognised value; else null.
    reason: str | None
    #: The drive's sense key, ASC and ASCQ, where the reason gives SPC's form.
    sense_key: int | None
    asc: int | None
    ascq: int | None
    #: One plain sentence saying what the row means.
    sentence: str


def _int_or_none(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _sentence(state: str, reason: str) -> str:
    if state == TRAY_LOCK_HELD:
        return "cyanrip held the drive's tray shut for this rip (--lock-tray)."
    if state == TRAY_LOCK_NOT_HELD:
        return (
            f"The drive did not hold its tray shut for this rip ({reason}). A "
            "measurement of the drive, not a failure: the lock changes nothing "
            "about how the audio is read."
        )
    if state == TRAY_LOCK_UNRECOGNISED:
        return (
            f"cyanrip's Tray lock: row reads {reason!r}, a wording this release "
            "does not know; whether the tray was held is not determined."
        )
    return (
        "No Tray lock: row: the ripper build did not lock the tray, or was not "
        "asked to."
    )


def report_block(tray_lock: object) -> TrayLockBlock:
    """``rip.tray_lock`` from the parsed log's ``tray_lock``. Never raises."""
    state = getattr(tray_lock, "state", TRAY_LOCK_NOT_PRESENT)
    if state not in TRAY_LOCK_STATES:
        state = TRAY_LOCK_NOT_PRESENT
    raw_reason = getattr(tray_lock, "reason", "")
    reason = raw_reason if isinstance(raw_reason, str) else ""
    return {
        "state": state,
        "reason": reason or None,
        "sense_key": _int_or_none(getattr(tray_lock, "sense_key", None)),
        "asc": _int_or_none(getattr(tray_lock, "asc", None)),
        "ascq": _int_or_none(getattr(tray_lock, "ascq", None)),
        "sentence": _sentence(state, reason),
    }


def _exit_sentence(state: str, reason: str) -> str:
    if state == LOCK_AT_EXIT_HELD:
        return (
            "The drive's lock state read held at the end of the run, just before "
            "cyanrip released its own lock. It is the drive's state, not whose lock "
            "it is."
        )
    if state == LOCK_AT_EXIT_NOT_HELD:
        return (
            "The drive's lock state read NOT held at the end of the run, just before "
            "cyanrip released its own lock: something let the lock go while the run "
            "still asked for it, so the tray could be opened. The line does not say "
            "what let it go, nor that the tray moved, and the audio is judged by its "
            "own checks."
        )
    if state == LOCK_AT_EXIT_NOT_READ:
        return (
            "Whether the drive still held its lock at the end of the run was not "
            f"read ({reason or 'cyanrip gave no reason'})."
        )
    if state == LOCK_AT_EXIT_UNRECOGNISED:
        return (
            f"cyanrip's Lock at exit: row reads {reason!r}, a wording this release "
            "does not know; whether the lock still held is not determined."
        )
    return (
        "No Lock at exit: row: the lock was not held when the drive opened, was not "
        "asked for, or the ripper build is older than the row."
    )


def lock_at_exit_block(lock_at_exit: object) -> LockAtExitBlock:
    """``rip.lock_at_exit`` from the parsed log's ``lock_at_exit``. Never raises."""
    state = getattr(lock_at_exit, "state", LOCK_AT_EXIT_NOT_PRESENT)
    if not isinstance(state, str) or state not in LOCK_AT_EXIT_STATES:
        state = LOCK_AT_EXIT_NOT_PRESENT
    raw_reason = getattr(lock_at_exit, "reason", "")
    reason = raw_reason if isinstance(raw_reason, str) else ""
    return {
        "state": state,
        "reason": reason or None,
        "sentence": _exit_sentence(state, reason),
    }


def lock_at_exit_findings(block: object) -> list[tuple[str, str]]:
    """``(issue code, sentence)`` for a lock gone by the end. Never raises.

    Information only, like :func:`findings`: held, not read and no row say nothing.
    """
    if not isinstance(block, dict):
        return []
    if block.get("state") not in (LOCK_AT_EXIT_NOT_HELD, LOCK_AT_EXIT_UNRECOGNISED):
        return []
    sentence = block.get("sentence")
    return [
        (LOCK_NOT_HELD_AT_EXIT_ISSUE, sentence if isinstance(sentence, str) else "")
    ]


def findings(block: object) -> list[tuple[str, str]]:
    """``(issue code, sentence)`` when the lock was asked and not held. Never raises.

    Information only (the caller files it at ``info``): a held lock and no row say
    nothing, a refusal or an unreadable row say so in one sentence.
    """
    if not isinstance(block, dict):
        return []
    if block.get("state") not in (TRAY_LOCK_NOT_HELD, TRAY_LOCK_UNRECOGNISED):
        return []
    sentence = block.get("sentence")
    return [(TRAY_LOCK_NOT_HELD_ISSUE, sentence if isinstance(sentence, str) else "")]
