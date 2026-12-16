# SPDX-License-Identifier: GPL-3.0-only
"""cyanrip ``.39``'s new lines, read in both forms (the fork's round 46 lap 1 S6 to S9).

The fork asks (S10) that 0.7.138 read each new wording of ``.39`` as it stands
and the ``.38`` line it replaces, since the app and the ripper update apart. The
wordings below are copied from the lap, which quotes them in full, and from the
fork's source at ``cyanrip@598772e6`` where each is cited.

* S6: a repeated SIGTERM or SIGHUP while the first stop runs prints a notice on
  standard output and the stop goes on to its footer (exit 143), where ``.38``
  died of the signal. The notice is never a failure.
* S7/S8: ``Recordable:`` answers from the disc's ATIP in four forms; ``.38``'s
  ``no, CD-ROM (drive's current profile)`` is kept for a disc with no ATIP.
* S9: ``Read libraries:``, below ``Encoder:``, carried into the EAC-layout log's
  ``Used interface`` row; a log without it keeps the row it had.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Final

import pytest

from platterpus.eac_log_export import render_eac_style_log
from platterpus.parsers.cyanrip_log import (
    is_ripper_error_line,
    parse_cyanrip_log,
    recordable_state,
)
from platterpus.ripper_line_wordings import (
    KIND_STOP_NOTICE,
    QUIT_NOTICES,
    REPEATED_STOP_NOTICE,
    is_quit_notice,
    kind_of,
)

_REFERENCE: Final[Path] = (
    Path(__file__).resolve().parents[1]
    / "output_reference"
    / "cyanrip_fork_flac"
    / "cyanrip_fork_police_classics.log"
)

#: S9's line, as the fork's golden reference prints it (lap 1 S9).
_READ_LIBRARIES: Final[str] = (
    "Read libraries: libcdio 2.1.0 x86_64-pc-linux-gnu; "
    "libcdio-paranoia 10.2+2.0.0 x86_64-pc-linux-gnu"
)


def _dot39_log() -> str:
    """The reference rip's log with ``.39``'s ``Read libraries:`` below ``Encoder:``."""
    lines = _REFERENCE.read_text(encoding="utf-8").split("\n")
    at = next(i for i, line in enumerate(lines) if line.startswith("Encoder:"))
    lines.insert(at + 1, _READ_LIBRARIES)
    return "\n".join(lines)


# --- S6: the repeated stop signal ------------------------------------------------


def test_the_repeated_stop_notice_is_its_lap_wording_and_never_a_failure() -> None:
    assert REPEATED_STOP_NOTICE == (
        "Still stopping after this read: a repeated stop signal asks the same; "
        "only a second Ctrl-C quits at once."
    )
    assert kind_of(REPEATED_STOP_NOTICE) == KIND_STOP_NOTICE
    assert not is_ripper_error_line(REPEATED_STOP_NOTICE)


def test_the_first_stop_notice_stays_the_one_quoted() -> None:
    """The cancel hint quotes the FIRST notice, the one the person's stop
    caused; the repeated one is not taken for it."""
    assert not is_quit_notice(REPEATED_STOP_NOTICE)
    assert all(is_quit_notice(notice) for notice in QUIT_NOTICES)


# --- S7/S8: Recordable: from the disc's ATIP --------------------------------------


@pytest.mark.parametrize(
    ("value", "state", "reason"),
    [
        (
            "yes, CD-R (drive's current profile and the disc's ATIP)",
            "cdr",
            "drive's current profile and the disc's ATIP",
        ),
        (
            "yes, CD-R (the disc's ATIP; the drive's current profile says CD-ROM)",
            "cdr",
            "the disc's ATIP; the drive's current profile says CD-ROM",
        ),
        (
            "yes, CD-RW (the disc's ATIP; the drive's current profile was not readable)",
            "cdrw",
            "the disc's ATIP; the drive's current profile was not readable",
        ),
        (
            "yes, CD-R (the disc's ATIP; the drive's current profile 0x0010 is not a "
            "CD profile)",
            "cdr",
            "the disc's ATIP; the drive's current profile 0x0010 is not a CD profile",
        ),
        ("no, CD-ROM (drive's current profile)", "cdrom", "drive's current profile"),
    ],
)
def test_each_recordable_form_reads_its_state_and_keeps_where_it_came_from(
    value: str, state: str, reason: str
) -> None:
    """S7's four forms and ``.38``'s, the census's disc 4 among them: on
    2026-12-14 it printed ``no, CD-ROM``, and ``.39`` prints form (2)."""
    assert recordable_state(value) == (state, reason)


# --- S9: Read libraries: ------------------------------------------------------------


def test_read_libraries_is_read_and_named_in_the_used_interface_row() -> None:
    parsed = parse_cyanrip_log(_dot39_log())
    assert parsed.ripping_info.read_libraries == (
        "libcdio 2.1.0 x86_64-pc-linux-gnu; "
        "libcdio-paranoia 10.2+2.0.0 x86_64-pc-linux-gnu"
    )
    rows = [
        line
        for line in render_eac_style_log(parsed).splitlines()
        if line.startswith("Used interface")
    ]
    assert rows == [
        "Used interface                              : Native Linux SCSI/MMC "
        "(libcdio 2.1.0 x86_64-pc-linux-gnu; libcdio-paranoia 10.2+2.0.0 "
        "x86_64-pc-linux-gnu)"
    ]


def test_a_log_before_dot39_keeps_its_used_interface_row() -> None:
    parsed = parse_cyanrip_log(_REFERENCE.read_text(encoding="utf-8"))
    assert parsed.ripping_info.read_libraries == ""
    rows = [
        line
        for line in render_eac_style_log(parsed).splitlines()
        if line.startswith("Used interface")
    ]
    assert rows == [
        "Used interface                              : Native Linux SCSI/MMC "
        "(libcdio-paranoia)"
    ]


def test_the_new_line_is_claimed_not_reported_as_unrecognised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Before 0.7.138 no rule claimed the line, so the parser logged it as an
    unrecognised top-level line and read nothing from it: the fork's S9, *"your
    completeness sweep fails on any disc line it does not know"*."""
    with caplog.at_level(logging.DEBUG, logger="platterpus.parsers.cyanrip_log"):
        parse_cyanrip_log(_dot39_log())
    unrecognised = [
        record.getMessage()
        for record in caplog.records
        if "unrecognised top-level line" in record.getMessage()
    ]
    assert not any("Read libraries" in message for message in unrecognised), (
        unrecognised
    )
