# SPDX-License-Identifier: GPL-3.0-only
"""The fork's T4 and T3 (round 45 lap 1 S28; our lap 2 S25): R3 and R4.

R3 runs P's cache probe again straight after the heat soak; R4 gives the drive
an hour awake with nothing reading, opened by one `cyanrip -I` that sends
`--stop-disc-at-exit` where a build lists it (`.38`, the fork's S11), then the
cap and tracks 3 and 5 again. The flag reaches a build only through the
`(stop-disc-at-exit)` placeholder, and never an app rip.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import pytest
from test_argv_surface_agreement import contract_flags

from platterpus.adapters.cyanrip_backend import assert_metadata_lookup_disabled
from platterpus.adapters.drive_flags_args import (
    STOP_DISC_AT_EXIT_FLAG,
    assert_no_stop_disc_at_exit,
    stop_disc_at_exit_args_for_build,
)
from platterpus.adapters.rip_backend import RipError
from platterpus.deps import fork_source
from platterpus.uiscript.find_script import packaged_scripts_dir
from platterpus.uiscript.run_block import expand_run_blocks
from platterpus.uiscript.script import expand_identity, parse, sanitise_cyanrip_args

_ARTIFACTS: Final[Path] = (
    Path(__file__).resolve().parent.parent / "docs/handshake/inbound/artifacts"
)
_TAG_38: Final[str] = "platterpus-fork-g6366c07"
_TAG_39: Final[str] = "platterpus-fork-gb01dfff"
_TAG_40: Final[str] = "platterpus-fork-g9559c6f"
#: `.41`, round 48's build, approved by it, and `FORK_PIN` from its close.
_TAG_41: Final[str] = "platterpus-fork-g178ed48"
#: `.42`, round 49's build under review, released after round 48 closed.
_TAG_42: Final[str] = "platterpus-fork-g132256a"
#: Every filed provider contract we hold a gate against, by build tag.
_CONTRACTS: Final[dict[str, str]] = {
    "platterpus-fork-g1280aa4": "round-42-lap-01-provider-contract-g11c2d91.md",
    "platterpus-fork-ged95bf2": "round-43-lap-05-provider-contract-g93422c9.md",
    "platterpus-fork-ga815ed3": "round-44-lap-05-provider-contract-g01fbb78.md",
    _TAG_38: "round-45-lap-09-provider-contract-g43349d5.md",
    _TAG_39: "round-46-lap-03-provider-contract-g8e710b4.md",
    _TAG_40: "round-47-lap-01-provider-contract-g4a7b8a6.md",
    _TAG_41: "round-48-lap-01-provider-contract-gb5be292.md",
    _TAG_42: "round-48-lap-09-provider-contract-g153d790.md",
}


def test_the_set_is_the_builds_whose_contract_lists_the_flag() -> None:
    """The gate is held to the fork's own filed contracts, never typed from memory."""
    for tag, contract in _CONTRACTS.items():
        listed = STOP_DISC_AT_EXIT_FLAG in contract_flags(_ARTIFACTS / contract)
        assert fork_source.accepts_stop_disc_at_exit(tag) is listed, tag
    assert fork_source.BUILD_TAGS_ACCEPTING_STOP_DISC_AT_EXIT == {
        _TAG_38,
        _TAG_39,
        _TAG_40,
        _TAG_41,
        _TAG_42,
    }


def test_the_placeholder_sends_the_flag_only_to_a_build_that_lists_it() -> None:
    probe = ["-N", "-d", "/dev/sr0", "-I", "(stop-disc-at-exit)"]
    sent, notes = expand_identity(probe, build_tag=_TAG_38)
    assert STOP_DISC_AT_EXIT_FLAG in sent and not notes
    assert sanitise_cyanrip_args(sent) is None
    held, notes = expand_identity(probe, build_tag="platterpus-fork-ga815ed3")
    assert STOP_DISC_AT_EXIT_FLAG not in held
    assert any("does not list --stop-disc-at-exit" in note for note in notes)
    assert stop_disc_at_exit_args_for_build("") == []


def test_an_app_rip_never_sends_it() -> None:
    with pytest.raises(RipError, match="do not stop the disc"):
        assert_no_stop_disc_at_exit(["-N", STOP_DISC_AT_EXIT_FLAG])
    assert_no_stop_disc_at_exit(["-N", "-I"])  # nothing to refuse
    # And the chokepoint every scripted argv passes still holds on such a line.
    assert_metadata_lookup_disabled(["cyanrip", "-N", "-I", STOP_DISC_AT_EXIT_FLAG])


def test_the_app_rip_argv_builder_calls_the_refusal() -> None:
    """Read the builder's own source: a refusal nobody calls protects nothing."""
    source = (
        Path(__file__).resolve().parent.parent
        / "src/platterpus/adapters/cyanrip_backend.py"
    ).read_text(encoding="utf-8")
    assert "assert_no_stop_disc_at_exit(argv)" in source


def test_the_full_run_cools_the_drive_after_the_heat_then_reads_again() -> None:
    text = (packaged_scripts_dir() / "fullacceptance.txt").read_text(encoding="utf-8")
    steps = list(expand_run_blocks(parse(text)).steps)
    lines = [" ".join([s.verb, *s.args]) for s in steps]
    sends = [i for i, line in enumerate(lines) if "(stop-disc-at-exit)" in line]
    assert len(sends) == 1, "one step, the hour's start line"
    at = sends[0]
    assert lines[at].startswith("cyanrip -N -d (device) -I ")
    hour = lines[at : at + 12]
    assert sum(1 for line in hour if line == "wait 600") == 6, hour
    after = lines[at : at + 40]
    for want in (
        "record-drive-speed cooled",
        "record-accuracy cooledthree thcooledthree",
        "record-accuracy cooledfive thcooledfive",
        "compare-conditions 3 coldthree heatthree cooledthree",
        "compare-drive-declared heat cooled",
    ):
        assert want in after, want
    # T4: the cache probe straight after R2's last step, before the hour.
    r2_end = lines.index("record-kernel-log thermal")
    probe = next(
        i for i, line in enumerate(lines) if i > r2_end and "--cache-probe" in line
    )
    assert r2_end < probe < at
    # No other script sends it, typed or by placeholder.
    folder = packaged_scripts_dir()
    scripts = [*folder.glob("*.txt"), *(folder / "blocks").glob("*.txt")]
    assert len(scripts) > 40, "floor: the scripts and their blocks were found"
    for path in scripts:
        body = [
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")
        ]
        typed = [line for line in body if STOP_DISC_AT_EXIT_FLAG in line]
        assert not typed, (path.name, typed)
