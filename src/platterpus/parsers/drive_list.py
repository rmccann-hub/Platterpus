"""Parse the legacy drive-list FORMAT into DriveDescriptor records.

This parses the drive-list output of the ripper older versions used (the
previous backend, before cyanrip — KDD-18); the current cyanrip backend
enumerates `/dev/sr*` itself instead, so this parser is kept for old paths
and test fixtures. That ripper emitted one drive per call to its `List`
command, with this shape (verified against its upstream master branch;
citation, kept because a source claim needs one: whipper-team/whipper,
command/drive.py):

    drive: /dev/sr0, vendor: PIONEER, model: BD-RW  BDR-209D, release: 1.51
           Configured read offset: 667
           Can defeat audio cache: True

Either of the indented properties may be absent (that ripper printed
"no read offset found..." or "unknown whether audio cache can be
defeated..." instead). Both absences leave the corresponding field as
None on the DriveDescriptor.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from platterpus.safe_int import int_or_none

# Each regex uses named groups so output drift in column order or
# whitespace doesn't break parsing (CLAUDE.md rule).
#
# The vendor and model cells start with a non-blank (`\S.*?`), or are one blank
# and nothing else (`[^\S\n]`, a blank that is not a newline). They read exactly
# what the earlier `\s*(?P<vendor>.+?)` read, but without its cost: there, the
# blanks before a cell could go to either `\s*` or the cell, so a line ending in
# a long run of blanks was tried once per way of splitting the run, and the time
# grew with the square of its length. Now the blanks can only go to `\s*`
# (TASKS R329; `tests/test_regex_rewrites_read_the_same.py` keeps the old form
# and holds this one to it). A cell may still contain commas, which is why it
# stays lazy and stops at the first `, model:` or `, release:` that fits.
_DRIVE_LINE = re.compile(
    r"^drive:\s*(?P<device>\S+),\s*"
    r"vendor:\s*(?P<vendor>\S.*?|[^\S\n]),\s*"
    r"model:\s*(?P<model>\S.*?|[^\S\n]),\s*"
    r"release:\s*(?P<release>\S+)\s*$"
)
_READ_OFFSET = re.compile(r"^\s*Configured read offset:\s*(?P<offset>-?\d+)\s*$")
_CACHE_DEFEAT = re.compile(
    r"^\s*Can defeat audio cache:\s*(?P<value>True|False|Yes|No)\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class DriveDescriptor:
    """One drive detected by the backend.

    - `device`: kernel device node, e.g. "/dev/sr0".
    - `vendor` / `model` / `release`: as the backend reports them (cyanrip's
      drive scan reads them from sysfs). Drive name strings can carry
      internal runs of spaces (the previous backend reported Pioneer's
      model as "BD-RW  BDR-209D"); we preserve whatever was sent.
    - `read_offset`: integer sample offset, or None if not configured.
    - `cache_defeat`: True/False, or None if unknown.
    """

    device: str
    vendor: str
    model: str
    release: str
    read_offset: int | None = None
    cache_defeat: bool | None = None


def parse_drive_list(stdout: str) -> list[DriveDescriptor]:
    """Parse legacy-format drive-list stdout into descriptors.

    Returns an empty list if no `drive:` line is found (which is also
    what that ripper printed for a system with no drives — its actual
    message was "no drives found...").
    """
    drives: list[DriveDescriptor] = []
    pending_header: dict[str, str] | None = None
    pending_offset: int | None = None
    pending_cache: bool | None = None

    def _flush() -> None:
        """Commit the in-progress drive once we hit a new header or EOF."""
        nonlocal pending_header, pending_offset, pending_cache
        if pending_header is None:
            return
        drives.append(
            DriveDescriptor(
                device=pending_header["device"],
                vendor=pending_header["vendor"].strip(),
                model=pending_header["model"].strip(),
                release=pending_header["release"],
                read_offset=pending_offset,
                cache_defeat=pending_cache,
            )
        )
        pending_header = None
        pending_offset = None
        pending_cache = None

    for line in stdout.splitlines():
        match = _DRIVE_LINE.match(line)
        if match:
            _flush()
            pending_header = match.groupdict()
            continue

        # An indented property only matters if we've seen a header.
        if pending_header is None:
            continue

        match = _READ_OFFSET.match(line)
        if match:
            # None already means "this drive reports no configured offset", which
            # is the honest answer for a value we can't convert — the GUI then
            # falls back to its own stored offset rather than to a bogus one.
            pending_offset = int_or_none(
                match.group("offset"), field="drive-list read offset"
            )
            continue

        match = _CACHE_DEFEAT.match(line)
        if match:
            pending_cache = match.group("value").lower() in ("true", "yes")
            continue

    _flush()
    return drives
