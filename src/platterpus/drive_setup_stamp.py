"""What a drive's measurements were taken with, and whether that still holds.

**Why this exists (TASKS R310).** The owner, 2026-12-05: *"make sure a new
install, a reinstall, an update, everything where there is a change, makes a new
drive setup and reivew, and chache testinging and all the rest."* Set up drive
measures a drive once and saves the result to its profile (the owner's rule of
2026-11-12: *test the drive once, up front*). Until this module the profile did
not say what those measurements were taken WITH, so after the owner's uninstall,
reinstall and switch to cyanrip `.37` on 2026-12-05, Set up drive measured again
only because the uninstall had deleted the settings; with the settings kept it
would have trusted measurements taken by another program on another build.

**What is recorded (a `SetupStamp`).** Five things that can change what a
measurement says, each read where it is already known, none by a new process:

* the Platterpus version (``platterpus.__version__``);
* the installed ripper's own version line, ``cyanrip -V``'s banner as the
  dependency check captured it (`deps.build_notes.ripper_banner`): it names the
  build and, for the fork, the commit (`ripper_identity`);
* the ripping container's ID (`deps.container_identity`, carried on the same
  dependency report), which a reinstall or a container rebuild changes;
* the drive's firmware revision (the drive list's ``release``);
* the kernel release (``os.uname``), whose SCSI and CD drivers sit between the
  ripper and the drive.

**When the stamp is stale.** :func:`compare_stamps` compares a field only when
BOTH sides know it. An unknown on either side is "not compared", never "changed":
the safe direction here protects the user from a multi-minute disc read started
on the strength of a field we could not read (the same reasoning as
``cache_check_plan.verdict_state`` for a verdict recorded before its firmware
field existed). A profile that holds measurements but no stamp at all was
measured before this module existed, and IS stale: we know nothing about what
it was measured with, and the owner's word is that a change re-checks the
drive, which includes the update that brings this module.

Everything here is pure and never raises; the stored stamp is validated at the
boundary by :func:`validate_stamp` (CLAUDE.md: inputs are validated by a pure,
testable function, with a log line).
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

log = logging.getLogger(__name__)

# --- The stamp ----------------------------------------------------------------

#: The longest text kept in any stamp field. A banner line is under 100
#: characters; anything longer is not a value we wrote.
MAX_FIELD_CHARS: Final[int] = 200

#: Printable text only: no control characters, so a stored value can never
#: break a log line or a status-bar sentence.
_PRINTABLE_RE: Final[re.Pattern[str]] = re.compile(r"[^\x00-\x1f\x7f]*")


@dataclass(frozen=True)
class SetupStamp:
    """What one drive's measurements were taken with. ``""`` = not known."""

    app_version: str = ""
    #: The ripper's ``-V`` banner line, e.g.
    #: ``cyanrip 0.9.4-rc2+platterpus.37 (platterpus-fork-gabc1234)``.
    ripper: str = ""
    container_id: str = ""
    container_created: str = ""
    firmware: str = ""
    kernel: str = ""
    #: When the measurements this stamp describes were saved, ISO-8601 UTC.
    taken_at: str = ""


#: The fields that decide staleness, each with the words a person reads, in
#: the order they are said. ``container_created`` and ``taken_at`` are record
#: only: the container's ID already changes when it is rebuilt.
COMPARED_FIELDS: Final[tuple[tuple[str, str], ...]] = (
    ("app_version", "Platterpus"),
    ("ripper", "the cyanrip build"),
    ("container_id", "the ripping container"),
    ("firmware", "the drive's firmware"),
    ("kernel", "the Linux kernel"),
)

_FIELD_NAMES: Final[tuple[str, ...]] = (
    "app_version",
    "ripper",
    "container_id",
    "container_created",
    "firmware",
    "kernel",
    "taken_at",
)


def clean_field(value: object) -> str:
    """``value`` as a stored stamp field: printable, stripped, bounded, else ""."""
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    if len(text) > MAX_FIELD_CHARS or not _PRINTABLE_RE.fullmatch(text):
        return ""
    return text


def validate_stamp(raw: object) -> SetupStamp | None:
    """The stamp stored in a drive profile, validated. Pure; never raises.

    ``None`` when ``raw`` is not a JSON object (absent, or written by hand as
    something else). A field of the wrong type, too long, or with control
    characters is dropped to "" (not known) and logged, rather than trusted:
    the profile file is ours, but it is a file on disk anyone can edit.
    """
    if not isinstance(raw, Mapping):
        if raw is not None:
            log.warning(
                "drive setup stamp is not an object (%s); ignored", type(raw).__name__
            )
        return None
    values: dict[str, str] = {}
    for name in _FIELD_NAMES:
        given = raw.get(name, "")
        cleaned = clean_field(given)
        if given not in ("", None) and not cleaned:
            log.warning("drive setup stamp field %s is not usable text; ignored", name)
        values[name] = cleaned
    return SetupStamp(**values)


def stamp_to_dict(stamp: SetupStamp) -> dict[str, str]:
    """The stamp as it is stored (every field, so the file says what was known)."""
    return {name: str(getattr(stamp, name)) for name in _FIELD_NAMES}


def kernel_release() -> str:
    """The running kernel's release, e.g. ``6.17.7-ba14.fc43.x86_64``. Never raises.

    ``os.uname`` reads it from the kernel, with no process and no file.
    """
    try:
        return clean_field(os.uname().release)
    except (AttributeError, OSError):  # not a POSIX system
        return ""


def current_stamp(
    *,
    app_version: str,
    ripper_banner: str | None,
    container_id: str,
    container_created: str,
    firmware: str,
    kernel: str,
    taken_at: str = "",
) -> SetupStamp:
    """The stamp for what is installed now, each field cleaned. Pure."""
    return SetupStamp(
        app_version=clean_field(app_version),
        ripper=clean_field(ripper_banner or ""),
        container_id=clean_field(container_id),
        container_created=clean_field(container_created),
        firmware=clean_field(firmware),
        kernel=clean_field(kernel),
        taken_at=clean_field(taken_at),
    )


# --- Comparing ------------------------------------------------------------------

#: The profile's measurements were taken with what is installed now.
CURRENT: Final[str] = "current"
#: At least one compared field differs: re-check the drive.
STALE: Final[str] = "stale"
#: The profile holds measurements and no stamp: measured before stamps existed.
NOT_STAMPED: Final[str] = "not_stamped"
#: Nothing in the profile was measured (no declarations, no cache verdict, no
#: offset measured on a disc), so there is nothing to be stale: drive setup's
#: own first-time checks cover it.
NOTHING_MEASURED: Final[str] = "nothing_measured"


@dataclass(frozen=True)
class Change:
    """One compared field that differs."""

    field: str
    label: str
    before: str
    now: str

    def sentence(self) -> str:
        """``"the cyanrip build cyanrip 0.9.4 (.36) → cyanrip 0.9.4 (.37)"``."""
        return f"{self.label} {self.before} → {self.now}"


@dataclass(frozen=True)
class Staleness:
    """Whether a profile's measurements still hold, and why not."""

    state: str
    changes: tuple[Change, ...] = ()
    #: The labels of fields one side did not know, so not compared.
    uncompared: tuple[str, ...] = ()

    @property
    def stale(self) -> bool:
        """True when drive setup should re-check the drive."""
        return self.state in (STALE, NOT_STAMPED)

    def reasons(self) -> tuple[str, ...]:
        """What changed, one clause each, for the review and the log."""
        if self.state == NOT_STAMPED:
            return (
                "the measurements were saved before Platterpus recorded what they were taken with",
            )
        return tuple(change.sentence() for change in self.changes)


def compare_stamps(
    saved: SetupStamp | None, now: SetupStamp, *, measured: bool
) -> Staleness:
    """Compare the profile's stamp with what is installed now. Pure; never raises.

    ``measured`` is whether the profile holds anything drive setup measured
    (:func:`profile_has_measurements`).
    """
    if not measured:
        return Staleness(NOTHING_MEASURED)
    if saved is None:
        return Staleness(NOT_STAMPED)
    changes: list[Change] = []
    uncompared: list[str] = []
    for name, label in COMPARED_FIELDS:
        before = getattr(saved, name)
        current = getattr(now, name)
        if not before or not current:
            uncompared.append(label)
        elif before != current:
            changes.append(Change(name, label, before, current))
    return Staleness(STALE if changes else CURRENT, tuple(changes), tuple(uncompared))


def profile_has_measurements(
    *, declared: bool, cache_verdict: bool, offset_measured_on_disc: bool
) -> bool:
    """Whether a profile holds anything drive setup measured. Pure.

    An offset from the AccurateRip list or typed by hand is not a measurement of
    this drive, so it alone does not make a profile stale.
    """
    return declared or cache_verdict or offset_measured_on_disc


def stale_sentence(staleness: Staleness, label: str) -> str:
    """The plain sentence for the status area and About's Setup section, or ""."""
    name = label or "This drive"
    if staleness.state == STALE:
        what = "; ".join(change.sentence() for change in staleness.changes)
        return (
            f"⚠ {name}'s drive setup was measured with an older setup ({what}). "
            "Drive setup will re-check the drive the next time an audio CD is in "
            "and nothing else is reading it."
        )
    if staleness.state == NOT_STAMPED:
        return (
            f"⚠ {name}'s drive setup was measured before Platterpus recorded what "
            "it was measured with, so drive setup will re-check the drive the next "
            "time an audio CD is in and nothing else is reading it."
        )
    return ""
