# SPDX-License-Identifier: GPL-3.0-only
"""One ``-j`` record's drive declarations, decoded, and what changed between two (R265).

The decoding of each reply is ``drive_declared_pages``; this module reads a whole
record's ``drive_declared`` into one :class:`DeclaredSnapshot` and compares two
of them, for ``record-drive-declared`` and ``compare-drive-declared``
(``uiscript/drive_declared_verbs.py``): did the drive's firmware revision, a
feature, or a mode page change between a cold start and a heat soak, or between
the start of a long run and its end?

**Only what both readings read is compared.** A page or a reply one of them did
not get is said as answered in only one reading, never as a change, because a
drive that declined to answer once has not changed a setting (`CLAUDE.md`: an
absence in a log is a fact about the logger first). Pure, Qt-free, never raises.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

from platterpus.drive_declared_pages import (
    NOT_READ,
    PAGE_CONTROLS,
    READ,
    DriveSettings,
    Feature,
    Identity,
    features,
    hex_bytes,
    inquiry_identity,
    mode_pages,
    settings_from_pages,
)

#: How many differing byte positions a difference names before it counts the rest.
MAX_POSITIONS_NAMED: Final[int] = 6


@dataclass(frozen=True)
class DeclaredSnapshot:
    """What one ``-j`` record's ``drive_declared`` says, decoded."""

    #: ``read``, or why not, in words.
    state: str = NOT_READ
    identity: Identity | None = None
    features: tuple[Feature, ...] = ()
    settings: DriveSettings = field(default_factory=DriveSettings)
    #: ``{page control: {page key: page bytes}}``.
    pages: dict[str, dict[int, bytes]] = field(default_factory=dict)

    def describe(self) -> str:
        if self.state != READ:
            return f"the drive's declarations: {self.state}"
        who = self.identity.describe() if self.identity else "INQUIRY not read"
        current = sum(1 for f in self.features if f.current)
        counts = ", ".join(
            f"{control} {len(self.pages[control])}"
            for control in PAGE_CONTROLS
            if control in self.pages
        )
        return (
            f"{who}; {len(self.features)} feature(s), {current} current; "
            f"mode pages ({counts or 'none answered'}); {self.settings.describe()}"
        )


def _reply_bytes(value: object) -> bytes | None:
    if not isinstance(value, Mapping) or not value.get("answered"):
        return None
    return hex_bytes(value.get("bytes"))


def snapshot_from_record(record: object) -> DeclaredSnapshot:
    """A parsed ``-j`` record's declarations, decoded. Never raises."""
    try:
        if not isinstance(record, Mapping):
            return DeclaredSnapshot(state="the record is not a JSON object")
        if "drive_declared" not in record:
            return DeclaredSnapshot(state="the record has no drive_declared")
        declared = record.get("drive_declared")
        if not isinstance(declared, Mapping):
            return DeclaredSnapshot(
                state="drive_declared is null (a disc image, or no drive opened)"
            )
        pages: dict[str, dict[int, bytes]] = {}
        listed = declared.get("mode_sense_all_pages")
        if isinstance(listed, list):
            for reply in listed[: len(PAGE_CONTROLS) * 2]:
                if not isinstance(reply, Mapping):
                    continue
                control = reply.get("page_control")
                raw = _reply_bytes(reply)
                if isinstance(control, str) and control in PAGE_CONTROLS and raw:
                    pages.setdefault(control, mode_pages(raw))
        return DeclaredSnapshot(
            state=READ,
            identity=inquiry_identity(_reply_bytes(declared.get("inquiry"))),
            features=features(_reply_bytes(declared.get("configuration"))),
            settings=settings_from_pages(pages.get("current", {})),
            pages=pages,
        )
    except Exception:  # noqa: BLE001 — a parser of external output never raises
        return DeclaredSnapshot(state="the record could not be decoded")


def _positions(old: bytes, new: bytes) -> str:
    """The byte positions where two pages differ, the first few named."""
    differ = [
        i for i in range(max(len(old), len(new))) if old[i : i + 1] != new[i : i + 1]
    ]
    named = ", ".join(str(i) for i in differ[:MAX_POSITIONS_NAMED])
    more = len(differ) - MAX_POSITIONS_NAMED
    return f"byte(s) {named}" + (f" and {more} more" if more > 0 else "")


def page_name(key: int) -> str:
    """``"2Ah"``, or ``"2Ah/01h"`` for a subpage key."""
    if key > 0xFF:
        return f"{key >> 8:02X}h/{key & 0xFF:02X}h"
    return f"{key:02X}h"


def digest(page: bytes) -> str:
    """A short fingerprint of a page's bytes, to name it in a line."""
    return hashlib.sha256(page).hexdigest()[:8]


def differences(before: DeclaredSnapshot, after: DeclaredSnapshot) -> list[str]:
    """What changed between two snapshots, one line each; empty when nothing did.

    Compares only what both read: a page or feature one snapshot did not read is
    named as not comparable, never as changed.
    """
    lines: list[str] = []
    if before.state != READ or after.state != READ:
        return lines
    if before.identity and after.identity and before.identity != after.identity:
        lines.append(
            f"identity changed: {before.identity.describe()} → "
            f"{after.identity.describe()}"
        )
    old_features = {f.code: f.current for f in before.features}
    new_features = {f.code: f.current for f in after.features}
    if old_features and new_features:
        gone = sorted(set(old_features) - set(new_features))
        came = sorted(set(new_features) - set(old_features))
        flipped = sorted(
            c
            for c in set(old_features) & set(new_features)
            if old_features[c] != new_features[c]
        )
        for words, codes in (
            ("feature(s) no longer listed", gone),
            ("feature(s) newly listed", came),
            ("feature(s) whose current bit changed", flipped),
        ):
            if codes:
                lines.append(words + ": " + ", ".join(f"{c:04X}h" for c in codes))
    for control in PAGE_CONTROLS:
        old_pages = before.pages.get(control)
        new_pages = after.pages.get(control)
        if old_pages is None or new_pages is None:
            continue
        for key in sorted(set(old_pages) | set(new_pages)):
            old, new = old_pages.get(key), new_pages.get(key)
            if old is None or new is None:
                lines.append(
                    f"page {page_name(key)} ({control}) answered in only one reading"
                )
            elif old != new:
                lines.append(
                    f"page {page_name(key)} ({control}) changed at "
                    f"{_positions(old, new)} ({digest(old)} → {digest(new)})"
                )
    return lines
