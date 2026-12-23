# SPDX-License-Identifier: GPL-3.0-only
"""The system cyanrip ran on, from the fork's ``cyanrip-diagnostics/18`` record.

**Why this exists.** The fork's ``.40`` (``cyanrip@9559c6fd``, their round 47 lap 1
S8 and S13) read its failure path the way a stranger with an untested drive meets it.
A run that ends before the log's header is printed had nowhere to say which
operating system and which libcdio had read the drive: the ``Read libraries:`` row is
in a header that never came. So the ``-j`` record gains a top-level ``system``
(``cyanrip@9559c6fd:src/diagnostics.c:1466-1492``)::

    "system": {
      "os": "Linux", "release": "6.17.7-...", "machine": "x86_64",
      "libcdio": "2.1.0 x86_64-pc-linux-gnu",
      "libcdio_paranoia": "10.2+2.0.0 x86_64-pc-linux-gnu"
    }

each a string or ``null``. ``os``, ``release`` and ``machine`` are ``uname``'s; the
machine's own NAME (``nodename``) is left out by the fork, on purpose, because it is
a person's. **Nothing a person sends is widened by reading it**: the report's
``environment.platform`` has carried the same three since long before (Python's
``platform.platform()``), and the record itself is embedded whole in the report.

**What it is, in the ripper's container.** cyanrip runs in Distrobox, which shares
the host's kernel, so ``release`` is the host's kernel and the two libraries are the
container's.

Tri-state: a record before ``/18`` has no ``system`` (``not_present``), which is not a
system that answered nothing. A value of the wrong type is ``None`` and the block is
``unrecognised``; text is bounded and screened, never cut silently. Pure, never
raises (``tests/test_record_system.py``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, TypedDict

from platterpus import diagnostics, inbound_text
from platterpus.ripper_ending import DESCRIBES, STATE_NOT_READ, STATE_READ

if TYPE_CHECKING:
    from platterpus.isrc_provenance import IsrcReading

#: The record's key, spelled once.
SYSTEM_KEY: Final[str] = "system"

READ: Final[str] = "read"
#: The record has no ``system``: written by a build before ``/18``.
NOT_PRESENT: Final[str] = "not_present"
#: ``system`` is not an object, or one of its values is neither a string nor null.
UNRECOGNISED: Final[str] = "unrecognised"

_KEEP_HEAD: Final[int] = 120
_KEEP_TAIL: Final[int] = 60


@dataclass(frozen=True)
class RipperSystem:
    """The record's ``system``, read. Every field is None unless it was a string."""

    state: str = NOT_PRESENT
    os: str | None = None
    release: str | None = None
    machine: str | None = None
    libcdio: str | None = None
    libcdio_paranoia: str | None = None


class RipperSystemBlock(TypedDict):
    """``disc.ripper_system`` (schema 58), from the album pass's ``-j`` record."""

    #: Which pass's record this is.
    describes: str
    #: How the record itself read (``ripper_ending``'s states) and why, if it did not.
    state: str
    detail: str | None
    #: ``read``, ``not_present`` or ``unrecognised``; null for a record not read.
    system_state: str | None
    os: str | None
    release: str | None
    machine: str | None
    libcdio: str | None
    libcdio_paranoia: str | None


def _text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    bounded = diagnostics.bounded_chars(value, head=_KEEP_HEAD, tail=_KEEP_TAIL)
    return inbound_text.screen_line(bounded).text


def parse_system(data: object) -> RipperSystem:
    """The record's top-level ``system``. Pure; never raises."""
    if not isinstance(data, Mapping) or SYSTEM_KEY not in data:
        return RipperSystem()
    system = data.get(SYSTEM_KEY)
    if not isinstance(system, Mapping):
        return RipperSystem(state=UNRECOGNISED)
    keys = ("os", "release", "machine", "libcdio", "libcdio_paranoia")
    values = {key: system.get(key) for key in keys}
    # A key missing or of another type is a shape we do not know; null is the
    # fork's own "not known", and is read.
    known = all(
        key in system and (value is None or isinstance(value, str))
        for key, value in values.items()
    )
    return RipperSystem(
        state=READ if known else UNRECOGNISED,
        os=_text(values["os"]),
        release=_text(values["release"]),
        machine=_text(values["machine"]),
        libcdio=_text(values["libcdio"]),
        libcdio_paranoia=_text(values["libcdio_paranoia"]),
    )


def describe(system: RipperSystem) -> str:
    """``Linux 6.17.7 x86_64, libcdio 2.1.0 ..., libcdio-paranoia ...``, or ``""``."""
    kernel = " ".join(v for v in (system.os, system.release, system.machine) if v)
    parts = [
        kernel,
        f"libcdio {system.libcdio}" if system.libcdio else "",
        f"libcdio-paranoia {system.libcdio_paranoia}"
        if system.libcdio_paranoia
        else "",
    ]
    return ", ".join(part for part in parts if part)


def report_block(reading: IsrcReading | None) -> RipperSystemBlock:
    """The report's ``disc.ripper_system``. Pure; never raises.

    ``reading`` is the album pass's record as :mod:`platterpus.isrc_provenance`
    read it, the same reading ``disc.drive_declared`` comes from.
    """
    state = reading.state if reading is not None else STATE_NOT_READ
    detail = reading.detail if reading is not None else ""
    system = reading.system if reading is not None else RipperSystem()
    return {
        "describes": DESCRIBES,
        "state": state,
        "detail": detail or None,
        "system_state": system.state if state == STATE_READ else None,
        "os": system.os,
        "release": system.release,
        "machine": system.machine,
        "libcdio": system.libcdio,
        "libcdio_paranoia": system.libcdio_paranoia,
    }
