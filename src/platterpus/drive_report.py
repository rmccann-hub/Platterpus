# SPDX-License-Identifier: GPL-3.0-only
"""The drive report: what each drive declared and what was measured on it (R137).

**Why this exists** (the owner, 2026-11-05: *"shouldn't we keep testing,
reporting, etc open to as many drives as we can? In case a user is testing our
app with a way different drive and needs to report or add something?"*). EAC's
*Detect Read Features* reports a drive's cache, accurate stream and C2 for any
drive. Ours is built from what drive setup saved in the drive profile (the
owner's rule of 2026-11-12: test the drive once, up front, save it per drive),
so it costs no disc read and can be shown anywhere. One text, three places:

* ``platterpus --doctor`` prints it (:func:`check_drive_report`, R137 part 2);
* every report bundle carries it as :data:`REPORT_FILE_NAME` (part 2);
* Help → *Report this drive* copies it for the user to paste (part 3), and
  nothing leaves the machine unless they send it.

**What it leaves out on purpose:** serial numbers, WWNs and the fingerprint that
can carry them, home folders and host names. It names a drive by vendor, model
and firmware, and its device path (``/dev/sr0``); drive setup's kept raw record
by file name and the menu that opens its folder, never a path (KDD-53, R404).

Pure apart from loading the saved profiles, a small local read that never raises.
Deterministic: no clock is read, so a bundle of the same inputs is the same bytes.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Final

from platterpus import c2_result, drive_setup_record, inbound_text, speed_answer
from platterpus.c2_declaration import (
    C2_DECLARED_SUPPORTED,
    C2_NOT_DECLARED,
    C2_UNKNOWN,
)
from platterpus.drive_profiles import DriveProfile, describe_source
from platterpus.parsers.rip_log import (
    ACCURATE_STREAM_DECLARED_SUPPORTED,
    ACCURATE_STREAM_DECLARED_UNSUPPORTED,
    ACCURATE_STREAM_UNKNOWN,
    DRIVE_FACT_NOT_PRESENT,
)

if TYPE_CHECKING:
    from platterpus.drive_declarations import DriveDeclarations
    from platterpus.preflight import CheckResult

log = logging.getLogger(__name__)

#: The bundle member's name.
REPORT_FILE_NAME: Final[str] = "drive-report.txt"

#: Said when no drive has anything saved yet.
NOTHING_SAVED: Final[str] = (
    "No drive has been set up yet. Open Settings → Set up drive… "
    "with an audio CD in the drive: it reads what the drive declares and measures "
    "its audio cache, once, and saves both for that drive."
)


def _clean(text: str) -> str:
    """A drive's own text (sysfs, the ripper), screened for control characters."""
    return inbound_text.screen_line(text.strip()).text


def _when(iso: str) -> str:
    """``2026-12-03T02:24:14+00:00`` → ``2026-12-03 02:24 UTC``; ``""`` stays."""
    text = (iso or "").strip()
    if len(text) >= 16 and text[10] == "T":
        return f"{text[:10]} {text[11:16]} UTC"
    return _clean(text)


def cache_defeat_provenance(profile: DriveProfile | None) -> str:
    """``cd-paranoia -A on 2026-12-03 02:24 UTC``, or ``""`` when not recorded.

    The EAC-layout log's *Defeat audio cache* row names it (R163); a verdict saved
    before the probe was recorded gives ``""``, and the row keeps its old words.
    """
    if (
        profile is None
        or profile.cache_defeat is None
        or not profile.cache_defeat_probe
    ):
        return ""
    when = _when(profile.cache_defeat_at)
    probe = _clean(profile.cache_defeat_probe)
    return f"{probe} on {when}" if when else probe


def _accurate_stream(declared: DriveDeclarations) -> str:
    reason = (
        f" ({_clean(declared.accurate_stream_reason)})"
        if declared.accurate_stream_reason
        else ""
    )
    words = {
        ACCURATE_STREAM_DECLARED_SUPPORTED: "declared supported",
        ACCURATE_STREAM_DECLARED_UNSUPPORTED: "declared unsupported",
        ACCURATE_STREAM_UNKNOWN: "unknown",
        DRIVE_FACT_NOT_PRESENT: "not read (this cyanrip does not print it)",
    }
    return words.get(declared.accurate_stream, "unrecognised wording") + reason


def _c2(declared: DriveDeclarations) -> str:
    words = {
        # Not "on the capabilities page": from `.41` it may be the CD Read feature,
        # and the reason after it says which (TASKS R452).
        C2_DECLARED_SUPPORTED: "declared supported",
        C2_NOT_DECLARED: (
            "not declared on the capabilities page (a declaration, not a "
            "measurement: a drive may return C2 pointers anyway)"
        ),
        C2_UNKNOWN: "unknown (the capabilities query failed)",
        DRIVE_FACT_NOT_PRESENT: "not read",
    }
    reason = f" ({_clean(declared.c2_reason)})" if declared.c2_reason else ""
    return words.get(declared.c2, "unrecognised wording") + reason


def _yes_no(value: bool | None) -> str:
    return "not read" if value is None else ("yes" if value else "no")


def declaration_lines(declared: DriveDeclarations) -> list[str]:
    """The declarations, one fact a line, tri-state ("not read", never "no")."""
    cap = declared.cap_x()
    current = (
        f", current {declared.current_read_kb / 176.4:.1f}x"
        if declared.current_read_kb
        else ""
    )
    lines = [
        f"Accurate stream: {_accurate_stream(declared)}",
        f"C2 error pointers: {_c2(declared)}",
        "Read-speed cap: "
        + (f"{cap:.1f}x{current} (page 2Ah)" if cap is not None else "not read"),
        f"Tray lock: can lock {_yes_no(declared.lock_supported)}, locked now "
        f"{_yes_no(declared.lock_state)} (page 2Ah byte 6)",
    ]
    if declared.pureread:
        lines.append(f"PureRead: {_clean(declared.pureread)}")
    if declared.note:
        lines.append(f"Record: {_clean(declared.note)}")
    return lines


def _offset_line(profile: DriveProfile) -> str:
    record = profile.offset
    if record is None:
        return "Read offset: none saved"
    discs = ""
    if record.disc_id:
        discs = f"; measured on AccurateRip disc {_clean(record.disc_id)}"
        if record.confirmed_by_disc:
            discs += f", confirmed by disc {_clean(record.confirmed_by_disc)}"
    saved = f", saved {_when(record.detected_at)}" if record.detected_at else ""
    level = record.confidence.value
    return (
        f"Read offset: {record.value:+d} samples ({describe_source(record.source)}, "
        f"{level} confidence{saved}{discs})"
    )


def _cache_line(profile: DriveProfile) -> str:
    if profile.cache_defeat is None:
        return "Audio cache: not measured"
    verdict = (
        "re-reads reach the disc (cache defeated)"
        if profile.cache_defeat
        else "re-reads may return cached audio (cache not defeated)"
    )
    how = cache_defeat_provenance(profile) or "probe and time not recorded"
    firmware = (
        f", firmware {_clean(profile.cache_defeat_release)}"
        if profile.cache_defeat_release
        else ""
    )
    return f"Audio cache: {verdict}; measured with {how}{firmware}"


def _speed_words(profile: DriveProfile) -> str:
    """The speed check's answer as it was measured (R457), its firmware beside it: like
    the cache line, since which firmware a drive that is not connected has is unknown."""
    answer = profile.speed_answer
    if answer is None:
        return speed_answer.words(None)
    firmware = f"firmware {answer.release}" if answer.release else ""
    how = [p for p in (_when(answer.measured_at), answer.ripper, firmware) if p]
    return speed_answer.words(answer) + (f" ({', '.join(how)})" if how else "")


def drive_lines(
    profile: DriveProfile, kept: Mapping[str, Sequence[str]] | None = None
) -> list[str]:
    """One drive's block: its name, then each saved fact, indented.

    ``kept`` is drive setup's kept raw records by drive key
    (``drive_setup_record.kept_by_drive``); ``None`` leaves them out.
    """
    name = _clean(f"{profile.vendor} {profile.model}") or "an unnamed drive"
    firmware = f", firmware {_clean(profile.release)}" if profile.release else ""
    seen = (
        f" (last seen as {_clean(profile.last_seen_device)})"
        if profile.last_seen_device
        else ""
    )
    lines = [
        f"{name}{firmware}{seen}",
        f"  {_offset_line(profile)}",
        f"  {_cache_line(profile)}",
        f"  Slower when asked: {_speed_words(profile)}",
    ]
    declared = profile.declared
    if declared is None:
        lines.append(
            "  Declarations: not read yet (Set up drive reads them with an audio CD in)"
        )
    else:
        lines.append(
            f"  Declarations ({_clean(declared.probe) or 'probe not named'}, read "
            f"{_when(declared.read_at) or 'at an unrecorded time'}):"
        )
        lines.extend(f"    {line}" for line in declaration_lines(declared))
    lines.append(f"  C2 pointers when asked: {c2_result.words(profile.c2_result)}")
    if kept is not None:
        key = drive_setup_record.drive_key(f"{profile.vendor} {profile.model}")
        lines.append(f"  {drive_setup_record.report_line(kept.get(key, ()))}")
    rate = profile.read_rate
    if rate is not None and rate.multiple:
        lines.append(
            f"  Reading speed: {1 / rate.multiple:.1f}x ({rate.source}; "
            f"{rate.rips} rip(s) learned from)"
        )
    return lines


def render(
    profiles: Sequence[DriveProfile],
    *,
    app_version: str,
    kept: Mapping[str, Sequence[str]] | None = None,
) -> str:
    """The whole report. Pure; never raises; no clock read. ``kept``: :func:`drive_lines`."""
    head = [
        f"Platterpus {app_version} drive report",
        "What each drive declared and what was measured on it, as saved at drive "
        "setup. No serial numbers, WWNs, host names or home folders are included.",
        "",
    ]
    if not profiles:
        return "\n".join([*head, NOTHING_SAVED, ""])
    body: list[str] = []
    for number, profile in enumerate(
        sorted(profiles, key=lambda p: (p.vendor, p.model, p.release)), 1
    ):
        block = drive_lines(profile, kept)
        body.append(f"Drive {number}: {block[0]}")
        body.extend(block[1:])
        body.append("")
    return "\n".join([*head, *body])


def saved_report(app_version: str) -> str:
    """:func:`render` over the saved profiles. Never raises."""
    from platterpus.drive_profile_store import DriveProfileStore

    try:
        return render(
            DriveProfileStore.load().all(),
            app_version=app_version,
            kept=drive_setup_record.kept_in_logs(),
        )
    except Exception:  # noqa: BLE001 — a report must never break what carries it
        log.exception("could not build the drive report")
        return f"Platterpus {app_version} drive report\n\nThe saved drives could not be read.\n"


def check_drive_report(
    *, app_version: str, profiles: Sequence[DriveProfile] | None = None
) -> CheckResult:
    """``--doctor``'s *Drive report* row, its detail always shown. Never raises.

    WARN when no saved drive has its declarations read, since setup has not run
    for any drive with a disc in; OK otherwise. Never a blocker.
    """
    from platterpus.drive_profile_store import DriveProfileStore
    from platterpus.preflight import CheckResult, Status

    try:
        saved = (
            list(profiles) if profiles is not None else DriveProfileStore.load().all()
        )
    except Exception as exc:  # noqa: BLE001 — never crash the diagnostic
        return CheckResult(
            "Drive report", Status.WARN, "could not read the saved drives", str(exc)
        )
    # Kept raw records only beside the real saved drives, not a caller's own.
    kept = drive_setup_record.kept_in_logs() if profiles is None else None
    text = render(saved, app_version=app_version, kept=kept)
    read = sum(1 for p in saved if p.declared is not None)
    if read == 0:
        return CheckResult(
            "Drive report",
            Status.WARN,
            "no drive's declarations have been read yet",
            detail=text,
            hint="Run Set up drive with an audio CD in; it reads them once and saves them.",
            always_show_detail=True,
        )
    return CheckResult(
        "Drive report",
        Status.OK,
        f"{read} of {len(saved)} saved drive(s) with declarations read",
        detail=text,
        always_show_detail=True,
    )
