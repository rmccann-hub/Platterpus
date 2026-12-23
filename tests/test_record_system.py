# SPDX-License-Identifier: GPL-3.0-only
"""The `-j` record's `system` (`cyanrip-diagnostics/18`), read into the report.

The fork's round 47 lap 1 S8: which system and which libcdio read the drive, in a
record from a run that failed before its log had a header. `.40`'s own golden record
is the fixture, byte for byte (`cyanrip@9559c6fd:docs/golden-reference.diagnostics.json`);
`.37`'s, which has no `system`, is the other form.
"""

from __future__ import annotations

import json
import platform
from pathlib import Path
from typing import Final

from hypothesis import given
from hypothesis import strategies as st

from platterpus import isrc_provenance, record_drive_declared, record_system
from platterpus.record_system import RipperSystem, describe, parse_system, report_block
from platterpus.rip_report import build_report

_FIXTURES: Final[Path] = Path(__file__).parent / "fixtures"
_DOT40: Final[Path] = _FIXTURES / "cyanrip_fork_diagnostics18_golden_dot40.json"
_DOT37: Final[Path] = _FIXTURES / "cyanrip_fork_diagnostics15_golden_dot37.json"


def test_dot40_s_own_record_is_read() -> None:
    data = json.loads(_DOT40.read_text(encoding="utf-8"))
    assert data["schema"] == "cyanrip-diagnostics/18"  # floor: the right fixture
    system = parse_system(data)
    assert system == RipperSystem(
        record_system.READ,
        "Linux",
        "6.18.44-fc-v5705",
        "x86_64",
        "2.1.0 x86_64-pc-linux-gnu",
        "10.2+2.0.0 x86_64-pc-linux-gnu",
    )
    assert describe(system).startswith("Linux 6.18.44-fc-v5705 x86_64, libcdio 2.1.0")


def test_an_older_record_is_not_present_never_a_system_that_said_nothing() -> None:
    reading = isrc_provenance.parse_isrcs(_DOT37.read_text(encoding="utf-8"))
    block = report_block(reading)
    assert block["state"] == "read"
    assert block["system_state"] == record_system.NOT_PRESENT
    assert block["os"] is None and block["libcdio"] is None
    assert report_block(None)["system_state"] is None


def test_a_failed_starts_record_gives_the_report_the_drive_and_the_system() -> None:
    """`rip` is null and the log has no header; both blocks still answer."""
    text = json.dumps(
        {
            "schema": "cyanrip-diagnostics/18",
            "exit_code": 1,
            "rip": None,
            "system": {
                "os": "Linux",
                "release": None,
                "machine": "x86_64",
                "libcdio": "2.1.0",
                "libcdio_paranoia": None,
            },
            "drive_declared": {
                "inquiry": {
                    "asked": True,
                    "answered": True,
                    "length": 2,
                    "truncated": False,
                    "bytes": "0580",
                }
            },
        }
    )
    reading = isrc_provenance.parse_isrcs(text)
    report = build_report(
        None,
        disc={
            "drive_declared": record_drive_declared.report_block(reading),
            "ripper_system": report_block(reading),
        },
    )
    assert report["disc"]["ripper_system"]["system_state"] == record_system.READ
    assert report["disc"]["ripper_system"]["release"] is None
    assert report["disc"]["ripper_system"]["libcdio"] == "2.1.0"
    assert report["disc"]["drive_declared"]["declared_state"] == "read"
    assert report["disc"]["drive_declared"]["inquiry"]["bytes"] == "0580"


def test_it_widens_nothing_a_report_already_says() -> None:
    """The kernel release and machine are in `environment.platform` already, and
    the fork leaves the machine's NAME out of `system`."""
    said = str(build_report(None)["environment"]["platform"])
    assert platform.release() in said and platform.machine() in said
    data = json.loads(_DOT40.read_text(encoding="utf-8"))
    assert set(data["system"]) == {
        "os",
        "release",
        "machine",
        "libcdio",
        "libcdio_paranoia",
    }


def test_a_shape_we_do_not_know_is_unrecognised_with_what_was_text_kept() -> None:
    assert parse_system({"system": None}).state == record_system.UNRECOGNISED
    odd = parse_system({"system": {"os": 3, "release": "6.1"}})
    assert odd.state == record_system.UNRECOGNISED
    assert odd.os is None and odd.release == "6.1"
    long = parse_system(
        {
            "system": dict.fromkeys(
                ("os", "release", "machine", "libcdio", "libcdio_paranoia"),
                "x\x1b" + "y" * 5000,
            )
        }
    )
    assert long.release is not None and len(long.release) < 400
    assert "\x1b" not in long.release and "omitted" in long.release


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=30),
    lambda kids: (
        st.lists(kids, max_size=4)
        | st.dictionaries(
            st.sampled_from(["system", "os", "release", "machine", "libcdio", "x"]),
            kids,
            max_size=6,
        )
    ),
    max_leaves=20,
)


@given(_JSON)
def test_the_reader_never_raises(data: object) -> None:
    system = parse_system(data)
    assert system.state in {
        record_system.READ,
        record_system.NOT_PRESENT,
        record_system.UNRECOGNISED,
    }
    describe(system)
